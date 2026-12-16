"""The production writer of the free-conversation agent (OMNI_INTAKE_CONVERSATION=owner): ONE model call per customer turn, made through the
existing intake route and nothing new. The owner, 2026-12-16: "תחבר" (a model that words every reply of the intake conversation, owner
account only, off by default, with a per-conversation cost cap).

    quote (budget.quote: the worst case of the bounded call, the same catalog and Venice profile as the conversation's own interpretation)
    -> refused when the quote is above the bound the caller computed from the conversation's cap (free_conversation.writer_bound)
    -> reserve (a durable `intake_reservations` row and its outbox row, one transaction: tokens and cost are recorded by the worker's own
       settle, exactly as for every interpretation call; no new booking type, no schema)
    -> enqueue (the same RQ job as the interpretation) -> wait (OMNI_INTAKE_WAIT_SECONDS) -> read the settled result.

It returns (the model's JSON as text, the settled cost in USD) and RAISES on everything else: a quote it cannot make, a bound, a budget
refusal, a queue that is down, a reservation that did not settle in time (its cost is still counted by the caller, at the worst case),
a released one, an unknown cost, a failed call. The caller (free_conversation.compose_reply) records every raise at the worst case and
uses the fixed words: this module never falls back to a guess and never has a deterministic answer of its own.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from decimal import Decimal

from . import budget as B
from . import free_conversation as FC

PROMPT_VERSION = 'free-writer-1'
_LOG = logging.getLogger(__name__)


class WriterRefused(Exception):
    """The call was not made, or its result cannot be used. The caller counts the call at its worst case either way."""


class ReservedFreeWriter:
    name = 'free-writer-via-worker'

    def __init__(self, service: B.ReservationService, enqueue, *, account_id: str, project_id: str, request_key: str | None, caps: B.Caps,
                 venice_profile: dict | None = None, lane: str = B.PRODUCTION, wait_seconds: float | None = None,
                 sleep=time.sleep, clock=time.monotonic):
        self.svc, self.enqueue = service, enqueue
        self.account_id, self.project_id, self.request_key = account_id, project_id, request_key
        self.caps, self.venice_profile, self.lane = caps, venice_profile, lane
        self.wait = float(os.getenv('OMNI_INTAKE_WAIT_SECONDS', '8')) if wait_seconds is None else wait_seconds
        self.sleep, self.clock = sleep, clock
        self.last_reservation_id: str | None = None

    def _key(self, user: str) -> str:
        # the turn's own request_key (the client sends the same key again when a request is dropped): the same turn is ONE reservation, so
        # a retry reuses it and makes no second paid call, whatever the state it was worded from (review of #778, BL-2). No key (a direct
        # caller): a key of its own that no other call shares.
        if self.request_key:
            return f'intake:{self.account_id}:{self.project_id}:fw:{self.request_key}:writer'[:300]
        digest = hashlib.sha256(user.encode('utf-8')).hexdigest()[:24]
        return f'intake:{self.account_id}:{self.project_id}:fw:{hashlib.sha256(os.urandom(8)).hexdigest()[:16]}:{digest}'[:300]

    def __call__(self, system: str, user: str, max_cost: Decimal) -> tuple[str, str]:
        self.last_reservation_id = None
        try:
            quote = B.quote(system=system, user=user, max_tokens=FC.WRITER_MAX_TOKENS, task='conversation', venice_profile=self.venice_profile)
        except B.QuoteUnavailable as exc:
            raise WriterRefused(f'no quote: {exc}') from None
        if quote.amount_usd > max_cost:       # the conversation's cap decides, not the catalog: never a call above what is left
            raise WriterRefused(f'quote {quote.amount_usd} is above the bound {max_cost}')
        try:
            r = self.svc.reserve(idempotency_key=self._key(user), account_id=self.account_id, project_id=self.project_id, quote_=quote,
                                 caps=self.caps, lane=self.lane,
                                 payload={'system': system, 'user': user, 'max_tokens': FC.WRITER_MAX_TOKENS, 'task': 'conversation',
                                          'prompt_version': PROMPT_VERSION})
        except (B.BudgetExceeded, B.TurnCapReached) as exc:
            raise WriterRefused(f'reservation refused: {type(exc).__name__}') from None
        except Exception as exc:              # BudgetError, ValueError, schema/DB errors: fail closed, no paid call
            raise WriterRefused(f'reservation failed: {type(exc).__name__}') from None
        self.last_reservation_id = r.id
        if r.state == B.RESERVED:
            try:
                try:
                    self.enqueue(r.id)
                except Exception:               # one retry on a fresh connection, as the interpretation does (same job id: harmless)
                    self.enqueue(r.id)
                self.svc.mark_enqueued(r.id)
            except Exception as exc:            # queue down: nothing was sent, so the money goes back now
                detail = re.sub(r'(rediss?://)[^@\s]*@', r'\1***@', str(exc))[:200]
                _LOG.warning('free writer enqueue failed for %s: %s: %s', r.id, type(exc).__name__, detail)
                self.svc.release(r.id, reason=f'enqueue failed: {type(exc).__name__}: {detail}')
                raise WriterRefused('queue unavailable') from None
        deadline = self.clock() + self.wait
        current = self.svc.get(r.id, account_id=self.account_id)
        while current is not None and current.state not in (B.SETTLED, B.UNKNOWN, B.RELEASED) and self.clock() < deadline:
            self.sleep(0.3)
            current = self.svc.get(r.id, account_id=self.account_id)
        if current is None or current.state not in (B.SETTLED, B.UNKNOWN, B.RELEASED):
            raise WriterRefused('reply not settled in time; the cost settles on the reservation')
        if current.state == B.RELEASED:
            raise WriterRefused('released: ' + str(current.failure_reason or '')[:120])
        result = current.result or {}
        if current.state == B.UNKNOWN or not result.get('ok') or not isinstance(result.get('raw'), dict):
            raise WriterRefused('no usable reply: ' + str(result.get('error') or current.failure_reason)[:120])
        if current.actual_usd is None:
            raise WriterRefused('the cost of the call is unknown')
        return json.dumps(result['raw'], ensure_ascii=False), str(current.actual_usd)
