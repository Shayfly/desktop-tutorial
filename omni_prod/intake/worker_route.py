"""Real-model intake interpretation routed through the worker, with a durable
budget reservation before any provider contact (Issue #12).

    API (Vercel)                                  worker host (intake-worker)
    ReservedWorkerInterpreter.interpret()
      QUOTE   worst case of the bounded call
      RESERVE reservation + outbox row (1 txn)  ->  RQ 'omni-intake', job id = reservation id
      enqueue (fast path; relay is the backstop)    reservation_worker.execute_reservation():
      wait <= OMNI_INTAKE_WAIT_SECONDS                claim -> EXECUTING -> one call -> settle
      validate the stored result AGAIN against
      the message; deterministic fallback otherwise

The worker holds the provider key; nothing is copied to Vercel. There is no
unreserved path: the legacy message-only job refuses to run.
"""
from __future__ import annotations

import logging
import re

import hashlib
import os
import time
import uuid

from . import budget as B
from .interpreter import (MAX_MESSAGE_CHARS, MAX_OUTPUT_TOKENS, PROMPT_VERSION, SYSTEM, DeterministicInterpreter,
                          Interpretation, merge, validate_model_output, contextual_user, max_tokens_for, prompt_version_for,
                          system_for, _led_on)

INTAKE_QUEUE = 'omni-intake'
JOB = 'omni_prod.intake.reservation_worker.rq_execute'
LEGACY_JOB = 'omni_prod.worker_tasks.execute_intake_interpretation'


def execute(message: str, **_ignored) -> dict:
    """Legacy unreserved job (Wave A2). Refuses: every paid call needs a reservation."""
    return {'ok': False, 'error': 'unreserved intake model calls are disabled (Issue #12); use reservations'}

# A led turn's call that nobody has taken for this long, with NO live worker, is taken back and the customer is told (2026-12-25): there is nothing to
# wait the whole turn for, and a call that was not taken costs nothing. A worker that is alive and busy with another customer's call is waited for, within
# the turn's own wait: it is asked about again every few seconds, since it may stop meanwhile. The two numbers of the wait are estimates.
NOT_TAKEN_SECONDS, WORKER_CHECK_EVERY_SECONDS = 30.0, 10.0
# a working RQ worker beats every 30 s (its job monitor) and at the start and the end of each job; an idle one beats less often, but takes a waiting
# call at once, so a call that is still waiting and an older beat mean that nobody is there
WORKER_BEAT_MAX_AGE_SECONDS = 75.0
NOT_TAKEN = 'not taken by the worker in time'


class ReservedWorkerInterpreter:
    name = 'model-via-worker'

    def __init__(self, service: B.ReservationService, enqueue, *, account_id: str, project_id: str,
                 request_key: str | None, caps: B.Caps, lane: str = B.PRODUCTION, campaign_id: str | None = None,
                 wait_seconds: float | None = None, sleep=time.sleep, clock=time.monotonic,
                 task: str = 'conversation', venice_profile: dict | None = None, max_quote_usd=None):
        self.svc, self.enqueue = service, enqueue
        # a led turn (owner_led): the most ONE call may be quoted at, computed by the caller from the conversation's own cap; a quote above it
        # is refused BEFORE anything is reserved (None = no bound of its own, as for every other turn)
        self.max_quote_usd = max_quote_usd
        self.led_max_tokens = None      # a silent retry of a led call (supervisor._led_retry) asks for a higher output allowance than the first
        self.venice_profile = venice_profile   # the conversation agent's Sonnet profile (owner 2026-11-18), or None
        self.task = task          # 'conversation' or the escalated 'conversation_complex' (lanes.choose)
        self.account_id, self.project_id, self.request_key = account_id, project_id, request_key
        self.caps, self.lane, self.campaign_id = caps, lane, campaign_id
        self.wait = float(os.getenv('OMNI_INTAKE_WAIT_SECONDS', '8')) if wait_seconds is None else wait_seconds
        self.wait_until = None          # a led turn: the time (of `clock`) until which its calls may be waited for, in place of `wait` for each call
        self.sleep, self.clock = sleep, clock
        self.fallback = DeterministicInterpreter()

    def _nobody_there(self):
        """The rule of `wait_until_final` for a led turn: give up on a call that still waits in the queue when no worker is alive to take it. Not being
        able to tell (no way to ask, Redis did not answer) is no reason to give up: the turn's own wait still ends it."""
        due = NOT_TAKEN_SECONDS

        def give_up(row, waited) -> bool:
            nonlocal due
            if row.state != B.RESERVED or waited < due:
                return False
            due = waited + WORKER_CHECK_EVERY_SECONDS
            alive = getattr(self.enqueue, 'worker_alive', None)
            try:
                return alive is not None and not alive()
            except Exception as exc:
                logging.getLogger(__name__).warning('INTAKE_WORKER_UNKNOWN reservation=%s: %s', row.id, type(exc).__name__)
                return False
        return give_up

    def _key(self, message: str) -> str:
        digest = hashlib.sha256(message.encode('utf-8')).hexdigest()[:24]
        tail = self.request_key or uuid.uuid4().hex
        return f'intake:{self.account_id}:{self.project_id}:{tail}:{digest}'[:300]

    def interpret(self, message: str, brief=None) -> Interpretation:
        base = self.fallback.interpret(message, brief)
        user = contextual_user(message, brief, getattr(self, 'history', ()), getattr(self, 'platform', None), getattr(self, 'led', None))
        system, max_tokens, version = system_for(brief, message), max_tokens_for(), prompt_version_for(brief, message)      # the reading prompt; a led turn adds its rules
        if self.led_max_tokens and _led_on():
            max_tokens = max(max_tokens, int(self.led_max_tokens))         # only inside a led turn of the owner's account
        try:
            quote = B.quote(system=system, user=user, max_tokens=max_tokens, task=self.task,
                            venice_profile=self.venice_profile)
        except B.QuoteUnavailable as exc:
            base.dropped.append(f'model not used: {exc}')
            return base
        if self.max_quote_usd is not None and quote.amount_usd > self.max_quote_usd:
            base.dropped.append(f'model not used: quote {quote.amount_usd} is above the bound {self.max_quote_usd}')
            logging.getLogger(__name__).error('LED_QUOTE_ABOVE_BOUND quote=%s bound=%s', quote.amount_usd, self.max_quote_usd)
            return base
        try:
            r = self.svc.reserve(idempotency_key=self._key(message), account_id=self.account_id,
                                 project_id=self.project_id, quote_=quote, caps=self.caps, lane=self.lane,
                                 campaign_id=self.campaign_id,
                                 payload={'system': system, 'user': user, 'max_tokens': max_tokens,
                                          'task': self.task,
                                          'prompt_version': version})
        except B.BudgetExceeded as exc:
            base.dropped.append(f'model not used: budget {exc.scope.split(":")[0]} exhausted')
            # a typed outcome, not only a string: the supervisor ends the conversation gracefully on it (owner
            # 2026-11-18). The amounts are logged here and never sent to the browser.
            base.limit = exc.public()
            logging.getLogger(__name__).info('INTAKE_LIMIT kind=%s scope=%s counted=%s quote=%s cap=%s', exc.kind,
                                             exc.scope.split(':')[0], exc.counted, exc.quote, exc.cap)
            return base
        except B.TurnCapReached as exc:         # the agent's turn cap (owner 2026-11-18)
            base.dropped.append(f'model not used: {exc.kind} (turn cap {exc.max_turns})')
            base.limit = exc.public()
            logging.getLogger(__name__).info('INTAKE_LIMIT kind=%s used=%s inflight=%s max_turns=%s', exc.kind,
                                             exc.used, exc.inflight, exc.max_turns)
            return base
        except Exception as exc:   # BudgetError, ValueError, schema/DB errors: fail closed, no paid call
            base.dropped.append(f'model not used: {type(exc).__name__}')
            return base
        if r.state == B.RESERVED:
            try:
                try:
                    self.enqueue(r.id)
                except Exception as first:   # one retry on a fresh connection: the failures were intermittent
                    logging.getLogger(__name__).warning('intake enqueue retry for %s after %s', r.id,
                                                        type(first).__name__)
                    self.enqueue(r.id)       # same job id: a duplicate Redis job is harmless (claim is atomic)
                self.svc.mark_enqueued(r.id)
            except Exception as exc:    # queue down: nothing was sent, so give the money back now
                # 2026-11-08: 6 of 13 releases read only 'enqueue failed: ValueError'. Keep the message (credentials
                # in a redis URL are masked) so the cause is visible in the reservation and the function log.
                detail = re.sub(r'(rediss?://)[^@\s]*@', r'\1***@', str(exc))[:200]
                logging.getLogger(__name__).warning('intake enqueue failed for %s: %s: %s',
                                                    r.id, type(exc).__name__, detail)
                self.svc.release(r.id, reason=f'enqueue failed: {type(exc).__name__}: {detail}')
                base.dropped.append('model not used: intake queue unavailable')
                base.reservation_id = r.id
                return base
        started = self.clock()
        seconds = self.wait if self.wait_until is None else max(0.0, self.wait_until - self.clock())
        current = B.wait_until_final(self.svc, r.id, account_id=self.account_id, seconds=seconds, sleep=self.sleep, clock=self.clock,
                                     give_up=None if self.wait_until is None else self._nobody_there())
        base.reservation_id = r.id
        if self.wait_until is not None and current is not None and current.state in (B.RESERVED, B.CLAIMED):
            if self.svc.release(r.id, reason=NOT_TAKEN):
                # nobody will read this answer: a call the provider has not seen is taken back, so it is not paid for beside the customer's next one
                logging.getLogger(__name__).error('INTAKE_REPLY_NOT_IN_TIME reservation=%s state=RELEASED waited_s=%.1f', r.id, self.clock() - started)
                base.dropped.append('model not used: ' + NOT_TAKEN)
                return base
            # the worker took it at that very moment: it is being paid for, so it is waited for like any other
            current = B.wait_until_final(self.svc, r.id, account_id=self.account_id, seconds=max(0.0, self.wait_until - self.clock()),
                                         sleep=self.sleep, clock=self.clock)
        if current is None or current.state not in (B.SETTLED, B.UNKNOWN, B.RELEASED):
            logging.getLogger(__name__).error('INTAKE_REPLY_NOT_IN_TIME reservation=%s state=%s waited_s=%.1f', r.id,
                                              None if current is None else current.state, seconds)
            base.dropped.append('model reply not available in time; cost settles on the reservation')
            base.cost_usd, base.cost_state = None, 'PENDING'
            return base
        if current.state == B.RELEASED:
            base.dropped.append('model not used: ' + (current.failure_reason or 'released'))
            return base
        cost = None if current.actual_usd is None else str(current.actual_usd)
        result = current.result or {}
        if current.state == B.UNKNOWN or not result.get('ok'):
            base.dropped.append('model reply not available: ' + str(result.get('error') or current.failure_reason)[:200])
            base.cost_usd, base.cost_state = cost, current.cost_state
            return base
        if isinstance(result.get('raw'), dict) and result['raw'].get('_cut'):            # the answer was cut at its output allowance: what was whole is used, and the log says so
            base.dropped.append('model output cut at max_tokens; the complete fields were used')
        model, why = validate_model_output(result.get('raw'), message)
        if model is None:
            base.dropped.append('model output malformed; deterministic result used' + (f' ({why[-1]})' if why else ''))
            base.cost_usd, base.cost_state = cost, current.cost_state
            return base
        return merge(base, model, interpreter=f'model:{current.model or "?"}+deterministic', cost_usd=current.actual_usd,
                     cost_state=current.cost_state, reservation_id=r.id)


def intake_worker_alive(redis_url: str, *, now=None) -> bool:
    """Has a worker registered for the intake queue beaten lately? (WORKER_BEAT_MAX_AGE_SECONDS)

    Read from RQ's own set of the queue's workers and from their beats, not through `Worker.all`: after a long cut from Redis a live worker's record comes
    back with its beat alone, without its queues, and it would read as dead until its next restart. At most one second for each read and no retries, so
    that a Redis that hangs cannot carry the turn past the end of its request."""
    from datetime import datetime, timezone
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry
    from rq.utils import utcparse
    from rq.worker_registration import WORKERS_BY_QUEUE_KEY
    now = now or datetime.now(timezone.utc)
    with Redis.from_url(redis_url, socket_timeout=1.0, socket_connect_timeout=1.0, retry=Retry(NoBackoff(), 0)) as conn:
        workers = list(conn.smembers(WORKERS_BY_QUEUE_KEY % INTAKE_QUEUE))
        with conn.pipeline(transaction=False) as pipe:
            for key in workers:
                pipe.hget(key, 'last_heartbeat')
            beats = pipe.execute()
    for raw in filter(None, beats):
        beat = utcparse(raw.decode())
        beat = beat if beat.tzinfo else beat.replace(tzinfo=timezone.utc)
        if (now - beat).total_seconds() <= WORKER_BEAT_MAX_AGE_SECONDS:
            return True
    return False


def rq_enqueue(redis_url: str):
    from ..queueing import enqueue_build

    def enqueue(reservation_id: str):
        enqueue_build(redis_url, JOB, reservation_id, job_id=reservation_id, queue_name=INTAKE_QUEUE, timeout=120)
    enqueue.worker_alive = lambda: intake_worker_alive(redis_url)
    return enqueue
