"""Worker side of a reserved intake model call (Issue #12).

    claim (atomic) -> build bounded gateway -> mark EXECUTING (committed)
    -> ONE provider call, no DB transaction open -> meter -> settle

* A duplicate Redis delivery finds the reservation already claimed: no-op.
* The gateway is bound to the reservation: external budget = quoted amount,
  exactly one external call, no transient retry, allowed models only. A route
  whose worst case exceeds the quote is refused by the gateway before any
  contact.
* Metering never turns "no usage reported" into $0: an HTTP error, timeout or
  missing usage after the provider was contacted is UNKNOWN (actual NULL, the
  quote stays held). Provider-reported cost -> CONFIRMED; reported tokens x
  source-backed price -> ESTIMATED; provider never contacted (write-ahead
  ledger has no attempt) -> CONFIRMED_ZERO.
"""
from __future__ import annotations

import logging
import os
import re
import socket
from decimal import Decimal

from . import budget as B

RQ_JOB = 'omni_prod.intake.reservation_worker.rq_execute'
INTAKE_QUEUE = 'omni-intake'



RESERVED_TASKS = ('conversation', 'conversation_complex', 'direction_sketch', 'screenshot_fix', 'image_reading')   # S6.3; warehouse 124; 2026-12-17
RESERVED_TASKS = RESERVED_TASKS + ('voice_transcribe',)   # 2026-12-24: the microphone (intake/voice.py)
IMAGE_TASKS = ('screenshot_fix', 'image_reading')      # the tasks that carry the one image they were quoted for


def _reserved_task(payload: dict, quote: dict) -> str:
    """The task the reservation was QUOTED for -- never a different (pricier) one."""
    task = (quote or {}).get('task') or 'conversation'
    if task not in RESERVED_TASKS or payload.get('task', task) != task:
        raise ValueError(f'reserved task mismatch: quote {task!r}, payload {payload.get("task")!r}')
    return task

def build_gateway(quoted_usd: Decimal, models: tuple[str, ...], quote: dict | None = None):
    # C32 (2026-10-20): the intake honours the same kill switches as builds, read exactly as
    # model_runtime_config.py reads them. Refusing HERE means no gateway, so execute_reservation releases the
    # reservation before mark_executing and before any provider contact. FIRST, before any provider branch: on
    # 2026-11-12 the Venice branch (#162, added after #93 was written) returned before this check and slipped past
    # the switches; tests/test_venice_in_conversation.py::test_the_kill_switch_also_stops_a_venice_reservation.
    from ..model_policy import SPEND_DISABLED, ModelPolicyViolation, external_spend_enabled
    if not external_spend_enabled():
        raise ModelPolicyViolation(SPEND_DISABLED)
    # C3: the provider is the one the reservation was QUOTED for, never chosen by the worker afterwards. A Venice-shaped quote
    # (OMNI_INTAKE_PROVIDER=venice on the API) no longer means Venice ALONE: since 2026-12-07 (the owner) it runs the ordered
    # chain direct Claude -> Venice -> OpenAI (provider_chain), because Venice's 402 of that day ended every customer turn.
    if (quote or {}).get('provider') == 'venice':
        from . import provider_chain   # a leg with no key is left out; no leg at all raises here -> "no model route", no charge
        return provider_chain.build_chain(quoted_usd, quote)
    from ..model_policy import ModelUsePolicy
    from ..model_router import RoutingPolicy
    from ..model_runtime_config import ModelRuntimeConfig
    from ..routed_gateway import RoutedModelGateway
    cfg = ModelRuntimeConfig.from_env()
    ranked = tuple(m for m in cfg.catalog if m.option.model in models)
    policy = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=quoted_usd,
                            max_external_calls_per_build=1)
    return RoutedModelGateway(ranked=ranked, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=policy, transient_retries=0)


class MeterError(ValueError):
    """The cost of a call cannot be attributed to it. Raised, never priced as $0."""


def ledger_mark(gateway):
    """Where the gateway's attempt ledger stands before a call: (the ledger, its length). Passed to meter(before=), it
    makes every attempt written during the call prove it carries the call's id -- a layer that dropped the id on the
    way would otherwise leave the paid attempt under an id the gateway made up, and the call would read as 'not
    contacted', $0 (review of #451, 2026-11-18)."""
    ledger = getattr(getattr(gateway, 'recorder', None), 'records', None)
    return (ledger, len(ledger)) if isinstance(ledger, list) else (None, 0)


def meter(gateway, quote: dict, *, call_id: str, before=None) -> dict:
    """Cost state of ONE call: the attempts in the gateway's write-ahead ledger that carry `call_id`, and no other.

    Owner 2026-11-18: the routed gateway's ledger keeps every attempt of its life (a build, a whole rehearsal), and
    this used to sum all of it, so on a gateway shared by many turns turn k paid for turns 1..k (the routed rehearsal
    runs 44126201300, 44141955553 and 44263232985; their costs are invalid). Loud, never $0: no id, no ledger, or a
    provider attempt that carries no call id (its cost could belong to any call)."""
    if not call_id or not isinstance(call_id, str):
        raise MeterError('meter() needs the id of the call it prices')
    ledger = getattr(getattr(gateway, 'recorder', None), 'records', None)
    if not isinstance(ledger, list):
        raise MeterError(f'{type(gateway).__name__} keeps no attempt ledger: the cost of call {call_id} is unknowable')
    calls = [r for r in ledger if getattr(r, 'kind', 'provider_call') == 'provider_call']
    untagged = [r for r in calls if not getattr(r, 'call_id', None)]
    if untagged:
        raise MeterError(f'{len(untagged)} provider attempt(s) in the ledger carry no call id '
                         f'({untagged[0].provider}/{untagged[0].model}): they cannot be attributed to a call')
    if before is not None:
        old, start = before
        fresh = ledger[start:] if ledger is old else ledger     # a gateway built for the call has a new ledger
        foreign = [r for r in fresh if getattr(r, 'kind', 'provider_call') == 'provider_call'
                   and getattr(r, 'call_id', None) != call_id]
        if foreign:
            raise MeterError(f'{len(foreign)} attempt(s) written during call {call_id} carry another id '
                             f'({getattr(foreign[0], "call_id", None)}): the id was lost on the way to the gateway')
    records = [r for r in calls if r.call_id == call_id]
    if not records:
        return {'contacted': False, 'cost_state': B.CONFIRMED_ZERO, 'actual_usd': Decimal('0'),
                'reason': 'provider not contacted (no write-ahead attempt)'}
    bound = int(quote.get('max_tokens') or 0)
    states, total, overrun, why = [], Decimal('0'), False, []
    last = records[-1]
    for r in records:
        if r.provider_reported_cost_usd is not None:
            states.append(B.CONFIRMED_ZERO if r.provider_reported_cost_usd == 0 and r.input_tokens is not None
                          else B.CONFIRMED)
            total += Decimal(str(r.provider_reported_cost_usd))
        elif r.input_tokens is not None and r.output_tokens is not None and r.metered_cost_usd is not None:
            states.append(B.ESTIMATED)
            total += Decimal(str(r.metered_cost_usd))
        else:
            states.append(B.COST_UNKNOWN)
            why.append(f'{r.provider}/{r.model}: outcome {r.outcome}, no usage reported'
                       + (f' ({r.failure_reason[:200]})' if r.failure_reason else ''))
        if r.output_tokens is not None and bound and r.output_tokens > bound:
            overrun = True
    info = {'contacted': True, 'call_id': call_id, 'attempts': len(records), 'provider': last.provider,
            'model': last.model,
            'provider_request_id': last.provider_request_id, 'input_tokens': last.input_tokens,
            'output_tokens': last.output_tokens, 'output_overrun': overrun}
    if B.COST_UNKNOWN in states:
        return {**info, 'cost_state': B.COST_UNKNOWN, 'actual_usd': None, 'reason': '; '.join(why)}
    if B.ESTIMATED in states:
        return {**info, 'cost_state': B.ESTIMATED, 'actual_usd': total}
    if all(s == B.CONFIRMED_ZERO for s in states):
        return {**info, 'cost_state': B.CONFIRMED_ZERO, 'actual_usd': Decimal('0')}
    return {**info, 'cost_state': B.CONFIRMED, 'actual_usd': total}


class _ImageCall:
    """The gateway of a screenshot reservation (warehouse 124): the same gateway, whose one complete_json call also carries the image
    the reservation was quoted for. Everything else (the attempt ledger the meter reads, the policy) is the gateway's own."""

    def __init__(self, gateway, images):
        self._gateway, self._images = gateway, images

    def __getattr__(self, name):
        return getattr(self._gateway, name)

    def complete_json(self, **kwargs):
        return self._gateway.complete_json(**kwargs, images=self._images)


def execute_reservation(pool, reservation_id: str, *, worker_id: str | None = None, gateway_factory=None,
                        lease_seconds: int = 90, max_age_seconds: int = 120) -> dict:
    svc = B.ReservationService(pool)
    worker_id = worker_id or f'{socket.gethostname()}:{os.getpid()}'
    r = svc.claim(reservation_id, worker_id=worker_id, lease_seconds=lease_seconds, max_age_seconds=max_age_seconds)
    if r is None:
        current = svc.get(reservation_id)
        return {'ok': False, 'skipped': True, 'state': getattr(current, 'state', None)}
    payload = svc.payload(r.id)
    models = tuple(r.quote.get('allowed_models') or B.allowed_models())
    try:
        task = _reserved_task(payload, r.quote)
    except ValueError as exc:   # never call a task the quote did not price
        svc.release(r.id, reason=str(exc)[:200])
        return {'ok': False, 'error': 'reserved task mismatch', 'state': B.RELEASED}
    if task == 'voice_transcribe':         # audio in, words out: its own call and its own delivery, the same reservation
        from . import voice
        return voice.execute(svc, r, payload)
    if task == 'screenshot_fix':
        # I-b (review of 51591f5): the API may be on while this host is off; a read that this host's own change worker could not
        # apply is not paid for. The reason's prefix is what the reader maps to "not connected" (shot_fix.ReservedShotReader).
        from .. import shot_fix as SF
        try:
            switched_off = SF.mode() == 'off'
        except ValueError as exc:      # an unknown value of the flag is loud, and the money is given back first
            svc.release(r.id, reason=f'blocked by policy: {exc}'[:200])
            raise
        if switched_off:
            svc.release(r.id, reason='blocked by policy: OMNI_SHOT_FIX is off on this host')
            return {'ok': False, 'error': 'screenshot fix is switched off on this host', 'state': B.RELEASED}
    if task == 'image_reading':
        # the same rule for the owner's picture: this host's flag is read here, the money is given back first, and a value of the
        # flag that is not known is loud (image_reading.mode raises; nothing was sent)
        from .. import image_reading as IR
        try:
            reading_off = IR.mode() == 'off'
        except ValueError as exc:
            svc.release(r.id, reason=f'blocked by policy: {exc}'[:200])
            raise
        if reading_off:
            svc.release(r.id, reason='blocked by policy: OMNI_IMAGE_READING is off on this host')
            return {'ok': False, 'error': 'image reading is switched off on this host', 'state': B.RELEASED}
    if task == 'image_reading' and not payload.get('images_b64'):
        # a reading with no picture would be the model describing nothing, in words that read as a description: never sent
        svc.release(r.id, reason='an image reading carries no image')
        return {'ok': False, 'error': 'image missing', 'state': B.RELEASED}
    images = None
    if payload.get('images_b64'):       # warehouse 124: only the screenshot task carries images, and only what it was quoted for
        # checked BEFORE the reservation is marked EXECUTING: release() does nothing once it is (second review of 15309a4)
        import base64
        if task not in IMAGE_TASKS or not isinstance(payload['images_b64'], list) or len(payload['images_b64']) != 1:
            svc.release(r.id, reason='images on a task that was not quoted for them')
            return {'ok': False, 'error': 'images not quoted', 'state': B.RELEASED}
        try:
            images = (base64.b64decode(payload['images_b64'][0], validate=True),)
        except Exception:
            svc.release(r.id, reason='the image of the reservation cannot be decoded')
            return {'ok': False, 'error': 'image not decodable', 'state': B.RELEASED}
    try:   # building the gateway never contacts a provider
        gateway = gateway_factory(r.quoted_usd, models) if gateway_factory else \
            build_gateway(r.quoted_usd, models, quote=r.quote)
    except Exception as exc:
        from ..model_policy import ModelPolicyViolation
        if isinstance(exc, ModelPolicyViolation):     # a kill switch, not a missing route: say which
            svc.release(r.id, reason=f'blocked by policy: {exc}'[:200])
            return {'ok': False, 'error': 'external model spend disabled', 'state': B.RELEASED}
        svc.release(r.id, reason=f'no model route: {type(exc).__name__}')
        return {'ok': False, 'error': 'no model route', 'state': B.RELEASED}
    if not svc.mark_executing(r, lease_seconds=lease_seconds):
        return {'ok': False, 'error': 'lease lost before execution'}
    raw, error = None, None
    mark = ledger_mark(gateway)
    if images is not None:
        gateway = _ImageCall(gateway, images)
    try:   # no database transaction is open here
        raw = gateway.complete_json(system=payload['system'], user=payload['user'],
                                    max_tokens=int(payload['max_tokens']),
                                    task=task, call_id=r.id)   # the reservation IS the call
    except Exception as exc:
        error = f'{type(exc).__name__}: {str(exc)[:300]}'
        # 2026-11-29 (production, prj_YM5jpbT, 18:08Z): the rule of 2026-11-08 "plain text IS the reply" put gemini-3-5-flash-lite's
        # own checklist ("ONLY JSON? Yes. * No markdown outside JSON? Yes ... Generating JSON.{") in the customer's chat bubble.
        # Text that is not a parsed reply is never shown: a failed turn carries its true cause (error) and nothing else.
        exc.led_conversation = '-led' in str(payload.get('prompt_version') or '')      # the led conversation's prompt version says whose call this was
        raw = raw_from_failed_output(exc, r.id, customer_message_of(payload.get('user') or ''))
        if raw is not None:
            error = None
    try:
        m = meter(gateway, r.quote, call_id=r.id, before=mark)
    except MeterError as exc:   # unattributable cost: held at the quote as UNKNOWN, never settled as $0
        m = {'contacted': True, 'call_id': r.id, 'cost_state': B.COST_UNKNOWN, 'actual_usd': None,
             'reason': f'meter: {exc}'[:300]}
    if m['cost_state'] == B.COST_UNKNOWN:
        reason = m.get('reason') or error or 'usage not reported'
    else:
        reason = None
    ok = error is None and isinstance(raw, dict)
    settled = svc.settle(r, cost_state=m['cost_state'], actual_usd=m['actual_usd'], failure_reason=reason,
                         provider=m.get('provider'), model=m.get('model'),
                         provider_request_id=m.get('provider_request_id'),
                         result={'ok': ok, 'raw': raw if ok else None, 'error': error,
                                 'prompt_version': payload.get('prompt_version')},
                         metering={k: v for k, v in m.items() if k not in ('actual_usd',)})
    return {'ok': ok, 'state': settled.state, 'cost_state': settled.cost_state,
            'actual_usd': None if settled.actual_usd is None else str(settled.actual_usd), 'model': settled.model}


def rq_execute(reservation_id: str) -> dict:
    """RQ entrypoint on the 'omni-intake' queue. Needs OMNI_DATABASE_URL."""
    if os.getenv('OMNI_INTAKE_MODEL') != '1':
        return {'ok': False, 'error': 'intake model disabled on the worker'}
    from ..db import DatabasePool
    pool = DatabasePool(os.environ['OMNI_DATABASE_URL'])
    try:
        return execute_reservation(pool, reservation_id)
    finally:
        pool.close()


class _StopFlag:
    """A stop flag that a signal handler may set at any point of the main thread, including inside `wait`.

    `threading.Event` cannot be used here: its set() and wait() take the same non-reentrant lock. CPython runs a Python
    signal handler between two bytecodes of the main thread, and one such point is inside `Event.wait`, right after it
    took that lock (`with self._cond:`). The handler's `stop.set()` then asks for the lock the interrupted main thread
    holds and waits for itself forever: the process neither exits nor answers, `docker compose stop` runs to its
    deadline and SIGKILLs it (exit 137). Seen 2026-12-04 as 3 of 600 SIGTERMs on Python 3.12.3 (faulthandler dump of the
    hung child: threading.py:623 set <- _on_term <- threading.py:300 __enter__ <- threading.py:652 wait) and as the
    35 s TimeoutExpired of tests/test_reservation_worker_sigterm.py in the CI run of #652 (job 145194193795).
    This flag takes no lock: set() stores a bool and writes one byte to a pipe; wait() selects on the pipe, so a signal
    that lands before or during the wait is still seen (the byte stays in the pipe).

    The second window is the one between the Python-level check and the select() system call: the C signal handler has
    recorded the signal, the Python handler has not run yet, and select() sleeps through the whole interval (seen once in
    800 stress runs on the first version of this flag, hung in select, nothing pending). `signal.set_wakeup_fd` closes it:
    the C handler itself writes the signal number to the pipe, so select() returns whatever the Python handler is doing.
    Any byte on the pipe therefore means "stop" (only SIGTERM and SIGINT have a Python handler in this process)."""

    def __init__(self):
        self._r, self._w = os.pipe()
        os.set_blocking(self._r, False)
        os.set_blocking(self._w, False)
        self._set = False

    def set(self) -> None:
        self._set = True
        try:
            os.write(self._w, b'x')
        except OSError:                          # pipe full: it is already readable
            pass

    def is_set(self) -> bool:
        return self._set

    def wait(self, timeout: float) -> bool:
        import select
        if not self._set:
            ready, _, _ = select.select([self._r], [], [], timeout)
            if ready:
                try:
                    os.read(self._r, 64)
                except OSError:
                    pass
                self._set = True
        return self._set

    def close(self) -> None:
        for fd in (self._r, self._w):
            try:
                os.close(fd)
            except OSError:
                pass


def relay_main(argv: list[str] | None = None) -> int:
    """python -m omni_prod.intake.reservation_worker {relay|reconcile|maintain} [--loop SECONDS]
    maintain = relay pending outbox rows, then reconcile expired leases (one pass each loop)."""
    import argparse
    import sys
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('relay', 'reconcile', 'maintain'))
    ap.add_argument('--loop', type=float, default=0.0)
    args = ap.parse_args(argv)
    db, redis_url = os.getenv('OMNI_DATABASE_URL', '').strip(), os.getenv('OMNI_REDIS_URL', '').strip()
    if not db or (args.cmd in ('relay', 'maintain') and not redis_url):
        print('OMNI_DATABASE_URL (and OMNI_REDIS_URL for relay) required', file=sys.stderr)
        return 2
    from ..db import DatabasePool
    pool = DatabasePool(db)
    svc = B.ReservationService(pool)

    def enqueue(rid):
        from ..queueing import enqueue_build
        enqueue_build(redis_url, RQ_JOB, rid, job_id=rid, queue_name=INTAKE_QUEUE, timeout=120)

    # SIGTERM = graceful stop (2026-10-19). As PID 1 in its container Python gets no default SIGTERM action, so
    # without this `docker compose stop` waited the whole drain deadline and then SIGKILLed it (exit 137). The
    # current pass is never interrupted: the flag is checked between passes and wakes the sleep immediately.
    import signal
    stop = _StopFlag()

    def _on_term(signum, _frame):
        stop.set()
    previous = {}
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            previous[sig] = signal.signal(sig, _on_term)
        except ValueError:   # not the main thread (embedded use): keep the default handling
            pass
    wakeup_installed, previous_wakeup = False, -1
    try:
        previous_wakeup = signal.set_wakeup_fd(stop._w, warn_on_full_buffer=False)
        wakeup_installed = True
    except ValueError:       # not the main thread
        pass
    try:
        from .. import idle_gate
        gate = idle_gate.SweepGate(redis_url, tick_seconds=args.loop, idle=idle_gate.idle_seconds() if args.loop else 0)
        while not stop.is_set():
            if not gate.due():
                stop.wait(gate.wait_seconds())
                continue
            try:
                out = {}
                if args.cmd in ('relay', 'maintain'):
                    out['relayed'] = svc.relay_once(enqueue)
                if args.cmd in ('reconcile', 'maintain'):
                    out['reconciled'] = svc.reconcile()
                print(f'intake {args.cmd}: {out}', flush=True)
                gate.ran(busy=bool(out.get('relayed')) or any((out.get('reconciled') or {}).values()))
            except Exception as exc:
                gate.ran(busy=True)
                print(f'intake {args.cmd} failed: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
                if not args.loop:
                    return 1
            if not args.loop:
                return 0
            stop.wait(gate.wait_seconds())
        print(f'intake {args.cmd}: stop signal received, exiting', flush=True)
        return 0
    finally:
        pool.close()
        if wakeup_installed:
            signal.set_wakeup_fd(previous_wakeup)
        for sig, old in previous.items():             # a late signal must not write to a closed (maybe reused) descriptor
            signal.signal(sig, old if old is not None else signal.SIG_DFL)
        stop.close()


if __name__ == '__main__':
    raise SystemExit(relay_main())


def customer_message_of(user: str) -> str:
    """The customer's current message inside the text the model was sent (interpreter.contextual_user ends with it)."""
    marker = 'Current customer message:\n'
    return user.rsplit(marker, 1)[1] if marker in (user or '') else ''


def raw_from_failed_output(exc, reservation_id: str = '?', message: str = '', led: bool = False) -> dict | None:
    """What a failed model output still gives: the reply of a JSON envelope that was cut after a complete "reply" (2026-11-09:
    a long brief filled the output budget), else None. The text of an answer that is not such an envelope is never a
    reply (2026-11-29, production prj_YM5jpbT 18:08Z: the model's checklist, "ONLY JSON? Yes. ... Generating JSON.{", was
    shown to the customer under the rule "plain text IS the reply"). A failure with no reply is logged with its true cause."""
    cut_text = (getattr(exc, 'last_raw', None) or '').strip()
    if (led or getattr(exc, 'led_conversation', False)) and cut_text.startswith('{') and (getattr(exc, 'last_diagnostic', None) or {}).get('finish_reason') == 'max_tokens':
        # ONLY the led conversation, ONLY an answer the provider itself cut at its output allowance (2026-12-17, production, the owner's first led turn:
        # finish_reason=max_tokens at 700 tokens). Any other format failure stays rejected, as T3 intends, for every flag.
        partial, unfinished = complete_members_ex(cut_text)
        from .interpreter import reply_problem
        # the reply is used ONLY when it is a closed string AND the list of what the customer changed is whole: no regex on the customer's message
        # decides what "a change" is (round 12, B-1: a message such as "וגם עמוד מחירון" is a change no verb list recognises). A cut `asks` / `ready`
        # is not used either, and a cut inside the reply is never shown (a sentence cut in the middle of a word)
        list_lost = unfinished is not None and unfinished != 'proposals' and unfinished != 'requirements' or 'changes' not in partial
        reply = None if list_lost or not isinstance(partial.get('reply'), str) else partial['reply']
        if reply and len(reply.strip()) >= 20 and not reply_problem(reply.strip(), 'he' if re.search('[\u05d0-\u05ea]', reply) else 'en', message):
            keep = {k: v for k, v in partial.items() if k in ('proposals', 'requirements', 'asks', 'ready', 'changes')}
            logging.getLogger(__name__).error('INTAKE_MODEL_OUTPUT_CUT reservation=%s kept=%s output_chars=%s', reservation_id, ','.join(sorted(keep)), len(cut_text))
            return {**{'proposals': [], 'requirements': []}, **keep, 'reply': reply.strip()[:1200], '_cut': True}
    prose = (getattr(exc, 'text', '') or '').strip()
    if prose.startswith('{'):
        salvaged = salvage_reply(prose, message)
        if salvaged:
            return {'reply': salvaged, 'proposals': [], 'requirements': []}
    logging.getLogger(__name__).error(
        'INTAKE_MODEL_OUTPUT_FAILED reservation=%s kind=%s error=%s output_chars=%s starts_with=%s',
        reservation_id, failure_kind(exc), f'{type(exc).__name__}: {str(exc)[:160]}', len(prose),
        'json' if prose.startswith('{') else 'text')
    return None


def complete_members_ex(text: str) -> tuple[dict, str | None]:
    """(the COMPLETE top-level members of a JSON object that was cut off, the key of the member that was not whole or None).
    A string, an object or an array is whole only when it is closed; a number or a literal only when something follows it (a cut "-3e2" must not read as -3);
    only `proposals` and `requirements` keep the whole elements of an array that was cut, because a fact with its own evidence stands alone: a cut
    `changes` or `asks` is NOT used, a half list of what the customer changed would read as the whole list. Nothing is repaired or invented."""
    import json
    dec, n = json.JSONDecoder(), len(text or '')
    i = (text or '').find('{')
    if i < 0:
        return {}, None

    def skip(p, extra=''):
        while p < n and (text[p].isspace() or text[p] in extra):
            p += 1
        return p
    out, pos = {}, i + 1
    while True:
        pos = skip(pos, ',')
        if pos >= n or text[pos] == '}':
            return out, None
        try:
            key, end = dec.raw_decode(text, pos)
        except ValueError:
            return out, None                # the cut is inside a key: no member is unfinished
        pos = skip(end)
        if not isinstance(key, str) or pos >= n or text[pos] != ':':
            return out, None
        pos = skip(pos + 1)
        if pos >= n:
            return out, key
        try:
            value, end = dec.raw_decode(text, pos)
        except ValueError:
            if text[pos] == '[' and key in ('proposals', 'requirements'):
                items, p = [], pos + 1
                while True:
                    p = skip(p, ',')
                    if p >= n or text[p] == ']':
                        break
                    try:
                        item, p = dec.raw_decode(text, p)
                    except ValueError:
                        break
                    items.append(item)
                out[key] = items
            return out, key
        if end >= n and not isinstance(value, (str, list, dict)):
            return out, key                 # a number or literal at the very end of the text may be cut ("-3e2" read as -3)
        out[key], pos = value, end


def complete_members(text: str) -> dict:
    return complete_members_ex(text)[0]


def salvage_reply(text: str, message: str = '') -> str | None:
    """The "reply" string of a JSON object that was cut off later in the answer, or None."""
    import json
    m = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)("?)', text or '', re.S)
    if not m:
        return None
    body = m.group(1)
    if not m.group(2):                       # the reply itself was cut: end at the last full sentence
        cut = max(body.rfind('. '), body.rfind('? '), body.rfind('! '), body.rfind('\\n'))
        body = body[:cut + 1] if cut > 40 else body
        body = body.rstrip('\\')
    try:
        reply = json.loads('"' + body + '"')
    except ValueError:
        return None
    reply = reply.strip()
    from .interpreter import reply_problem
    if reply_problem(reply, 'he' if re.search('[\u05d0-\u05ea]', reply) else 'en', message):
        return None                       # the one guard of a customer's reply (interpreter.reply_problem) holds here too
    return reply[:1200] if len(reply) >= 20 else None


def failure_kind(exc) -> str:
    """The true cause of a failed model output, as one word for the log and for the customer's message."""
    name = type(exc).__name__
    if name == 'VeniceOutputTruncated':
        return 'cut_at_max_tokens'
    if name == 'VeniceOutputInvalid':
        return 'not_parseable'
    return 'provider_error'


