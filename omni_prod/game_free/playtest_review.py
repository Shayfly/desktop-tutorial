"""A look at the playtest's three pictures (the owner, 2026-12-21: "מאשר אפשרות א").

The playtest (probe.playtest, OMNI_GAME_PLAYTEST=owner) takes three small pictures of a free-form game: `open` (the game just started, upright), `sideways` (the
phone turned) and `after_taps` (after twelve fast taps). Until now nobody looked at them: a free-form game is built with gateway=None, so there is no model
reviewer in its verification chain at all (investor_app._verification_executor adds ProductReviewExecutor only when it has a gateway), and its repairer reads text.
This module sends the three pictures to ONE vision call and writes what the model saw in the build's evidence.

What it is, exactly (the owner's terms):
  * the owner's account only and only with the flag on (the caller, builder.FreeProbeExecutor, asks `_playtest_on()` before it builds one; a build that is not the
    owner's has no gateway to review with at all);
  * the model of the task `game_playtest` (task_policy.GAME_PLAYTEST_MODELS: Google's flash, the one model the owner approved, priced in intelligence/prices.py);
    the gateway's own vision filter (vision_models) still applies;
  * the cap: REVIEW_CAP_USD a build, checked BEFORE every call against the running total, as site_art checks its own. A stop is written in the evidence and stops the
    reviewer's calls ONLY: the build goes on;
  * INFORMATION ONLY: what the model says goes to measures['playtest']['review']. It is never an AcceptanceFailure, never a finding of the probe, never a repair
    round (stage B, a failure on clear items, is not built). An answer that is not sure goes in `not_sure`, not in `findings`;
  * the prompt and the answer, shortened and redacted, stay in the evidence so that the rate of false findings can be measured later.
Nothing here decides whether a game is accepted."""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import date
from decimal import Decimal

from . import probe as P
from ..intelligence.task_policy import GAME_PLAYTEST_TASK as TASK
from ..verification_verdict import reraise_control


def reraise_control_but_budget(exc: BaseException) -> None:
    """reraise_control, except a ModelPolicyViolation (the build's model budget or policy refused the call): for the information-only review that is "the review
    could not run", not a reason to fail a game that passed (review of #900, F1: with the review on, a build whose model budget ran out FAILED with
    model_budget_exhausted; without it the build passed). The owner's stop, the build's time limit, the job timeout and a ledger failure still go up."""
    from ..model_policy import ModelPolicyViolation
    if isinstance(exc, ModelPolicyViolation):
        return
    reraise_control(exc)

# The owner, 2026-12-21 ("מאשר אפשרות א": a cap of 30 cents a build). The only cost knob of this module. pricing.FOUNDER_SAFETY_BUILD_USD / _CALLS_PER_BUILD are
# a different layer and are not touched.
REVIEW_CAP_USD = Decimal('0.30')
# (The estimate of ONE call, CALL_ESTIMATE_USD, and the number of call slots of a build, MAX_SLOTS, are computed below SYSTEM: they rest on its length.)
MAX_TOKENS = 1500
# The owner's 0.30 USD is a cap of the BUILD, and a build can run more than once (the janitor requeues a worker that stopped answering: maintenance.MAX_RECOVERY, and a
# repair round is another look at new pictures), so the running total in memory is not enough: it restarts from 0 after a crash. The durable record is the submission
# journal that site_art uses (providers.image_provider, table media_provider_submissions): one row per CALL, written BEFORE the call, with the key
# `<build>:playtest-review:<n>`. A row that exists counts as paid (a crash between the call and its result leaves it), whatever the call returned. The slots of a build are
# floor(cap / the worst case of ONE call), see MAX_SLOTS below, so the worst cases of the rows can never pass the cap. No journal, a journal that is not durable or one that cannot be read or written: no call.
JOURNAL_PROVIDER = 'playtest-review'
REQUEST_CHARS = 1500              # the customer's request in the prompt: cut here, after the redaction (the ceiling of output_continuation.customer_text is 60,000)
REQUEST_SECONDS = 60              # one request, from sending to answer: past it the call is given up (it stays counted) and the build goes on
MIN_BUILD_SECONDS_LEFT = 300      # the review is not started when the build has less time than this left
MAX_PICTURE_BYTES = 600_000       # a picture larger than this is not sent
MAX_CALLS = 2                     # the call and the ONE correction of an answer that is not what was asked for
MAX_FINDINGS = 6
EVIDENCE_CHARS = 1500             # the prompt and the answer, shortened, in the evidence (the false-finding rate is measured from them later)

KINDS = ('cut_off_character', 'ui_covers_game', 'looks_like_code', 'blank_screen', 'not_on_floor')
CERTAINTY = ('sure', 'likely')

SYSTEM = (
    'You look at three small pictures of a game that a program built, taken on a phone, and you report what a player would see wrong. The pictures are named in the user '
    'message: "open" (the game just started, phone upright: the play is shown turned a quarter on purpose, never a fault), "sideways" (the same game after the phone was turned on its side) and "after_taps" (after twelve fast taps on '
    'the buttons). Check ONLY these five things:\n'
    '1. cut_off_character: a character, a ball or an object is cut off by the edge of the screen or of the play area, or is mostly outside it.\n'
    '2. ui_covers_game: buttons, a score bar, text or a menu cover part of the play area so that the player cannot see what is happening.\n'
    '3. looks_like_code: part of the picture looks like code, a raw box, a plain rectangle or placeholder shapes standing where a picture of a floor, a wall, a pole or a '
    'character should be (a scene drawn with flat grey or single-colour boxes counts).\n'
    '4. blank_screen: the picture is empty, one flat colour or only a start button, with no game to play.\n'
    '5. not_on_floor: a character that should stand on the ground seems to float in the air above the drawn floor. This one is cautious information: say it only when '
    'the floor and the character are both clearly visible.\n'
    'Judge only what you can see. Do not judge taste, colours or style. When you are not sure, do NOT put it in "findings": put it in "not_sure". A picture with nothing '
    'wrong gets no entry.\n'
    'Answer ONE JSON object and nothing else: {"findings": [{"kind": "<one of the five names above>", "picture": "open|sideways|after_taps", "problem": "<what the '
    'player sees, one sentence>", "certainty": "sure|likely"}], "not_sure": [{"kind": "<one of the five names>", "picture": "open|sideways|after_taps", "note": '
    '"<what you could not tell>"}]}. At most 6 entries in findings. Empty lists when you see nothing wrong.')

CORRECTION = ('Your last answer was not what was asked for: {why}. Answer again with ONE JSON object of exactly this shape, and nothing else: {{"findings": [{{"kind": '
              '"cut_off_character|ui_covers_game|looks_like_code|blank_screen|not_on_floor", "picture": "open|sideways|after_taps", "problem": "...", "certainty": '
              '"sure|likely"}}], "not_sure": [{{"kind": "...", "picture": "...", "note": "..."}}]}}.')


# The worst cost of ONE call, and so the number of calls a build may make (the review of #900, 2026-12-22: "floor(0.30 / this)"). Worst case on every axis:
#   * the price of 2027-01-01 (the announced doubling, intelligence/prices.py) and not today's;
#   * the input at its ceiling: SYSTEM, the user message (the request cut at REQUEST_CHARS, the picture names, the correction with the reason of the first answer: at most
#     USER_CHARS characters, counted at one token a character) and three pictures at PICTURE_TOKENS each (the gateway's own upper bound for a picture, routed_gateway.py);
#   * the output at MAX_TOKENS, which the call enforces (exact_cap=True: the gateway keeps the cap it was asked for, it does not raise it to the model's maximum);
#   * ONE request: the gateway never continues a cut answer, repeats a failed request or tries a second route for this task (task_policy.SINGLE_REQUEST_TASKS).
# A model whose price cannot be read counts at FALLBACK_ESTIMATE_USD, never at zero.
WORST_PRICE_DATE = date(2027, 1, 1)
PICTURE_TOKENS = 3000        # the gateway's own bound for one picture (routed_gateway.py: `3000 * len(images)`), the number its authorization uses
USER_CHARS = REQUEST_CHARS + 500 + len(CORRECTION) + 400
FALLBACK_ESTIMATE_USD = Decimal('0.05')


def worst_call_usd(on=WORST_PRICE_DATE) -> Decimal:
    try:
        from ..intelligence.prices import price_at
        row = price_at(GAME_MODEL, on)
        if row is not None and row.input_per_million is not None and row.output_per_million is not None:
            tokens_in = len(SYSTEM) + USER_CHARS + 3 * PICTURE_TOKENS
            cost = (Decimal(tokens_in) * row.input_per_million + Decimal(MAX_TOKENS) * row.output_per_million) / Decimal(1_000_000)
            return cost.quantize(Decimal('0.001'), rounding='ROUND_UP')
    except Exception:       # noqa: BLE001 -- an unreadable price is the fallback, never zero
        pass
    return FALLBACK_ESTIMATE_USD


GAME_MODEL = 'gemini-3.8-flash'
CALL_ESTIMATE_USD = worst_call_usd()
MAX_SLOTS = max(1, int(REVIEW_CAP_USD // CALL_ESTIMATE_USD))


def _redacted(text) -> str:
    from ..secret_redaction import redact
    return redact(str(text))


def _cut(text, n=EVIDENCE_CHARS) -> str:
    text = _redacted(text)
    return text if len(text) <= n else text[:n] + f'...[{len(text) - n} more characters]'


def _check(data, names: tuple, kinds: tuple = KINDS) -> tuple[dict | None, str]:
    """The answer, cleaned, or (None, why) when it is not the shape asked for. An unknown kind, an unknown picture or a missing field is a wrong shape: nothing is
    guessed into a finding."""
    if not isinstance(data, dict):
        return None, 'it is not a JSON object'
    out = {}
    for key, fields in (('findings', ('kind', 'picture', 'problem', 'certainty')), ('not_sure', ('kind', 'picture', 'note'))):
        rows = data.get(key)
        if not isinstance(rows, list):
            return None, f'"{key}" is not a list'
        clean = []
        for row in rows[:MAX_FINDINGS]:
            if not isinstance(row, dict) or any(not isinstance(row.get(f), str) or not row.get(f).strip() for f in fields):
                return None, f'an entry of "{key}" is missing one of {list(fields)}'
            if row['kind'] not in kinds:
                return None, f'"{row["kind"][:40]}" is not one of {list(kinds)}'
            if row['picture'] not in names:
                return None, f'"{row["picture"][:40]}" is not one of the pictures {list(names)}'
            if key == 'findings' and row['certainty'] not in CERTAINTY:
                return None, f'"certainty" must be one of {list(CERTAINTY)}'
            clean.append({f: _redacted(row[f])[:300] for f in fields})         # what the model wrote goes to the evidence: redacted like the prompt and the answer
        out[key] = clean
    return out, ''


def _spent(usage, today) -> tuple[Decimal, str]:
    """What a metered call cost when the gateway has no ledger: tokens x the price schedule's row of that model on that day. Not metered (no usage, no tokens, no price
    row) is never zero: the estimate stands, and the basis says so."""
    try:
        from ..intelligence.prices import price_at
        row = price_at(getattr(usage, 'model', None) or '', today)
        tin, tout = getattr(usage, 'input_tokens', None), getattr(usage, 'output_tokens', None)
        if row is not None and row.input_per_million is not None and row.output_per_million is not None and tin is not None and tout is not None:
            million = Decimal(1_000_000)
            return (Decimal(tin) * row.input_per_million + Decimal(tout) * row.output_per_million) / million, 'metered: tokens x the price schedule'
    except Exception:       # noqa: BLE001 -- a price that cannot be read is not a reason to lose the review: the estimate stands
        pass
    return CALL_ESTIMATE_USD, 'estimate: the call could not be metered'


def _ledger_cost(gateway, call_id: str) -> tuple[Decimal, str] | None:
    """What the attempt ledger holds for ONE call: every attempt that carries its call id (the request, and any continuation the gateway made), at its metered cost, else at
    its authorized worst case (an attempt whose outcome is not known counts as paid). None when the gateway keeps no ledger or holds no attempt of this call."""
    recorder = getattr(gateway, 'recorder', None)
    rows = [r for r in getattr(recorder, 'records', ()) if call_id and getattr(r, 'call_id', '') == call_id]
    if not rows:
        return None
    total = Decimal('0')
    for r in rows:
        cost = r.metered_cost_usd if r.metered_cost_usd is not None else r.authorized_cost_usd
        total += Decimal(str(cost)) if cost is not None else CALL_ESTIMATE_USD
    return total, f'ledger: {len(rows)} attempt(s) of this call, metered else authorized'


class PlaytestReviewer:
    """One per build (it lives on the free executor), so `spent` is the running total of the whole build, repair rounds included."""

    last_slot = 0                                    # the number of the journal slot taken last: the calls of earlier attempts of this build are in it
    system, correction = SYSTEM, CORRECTION          # what is asked: picture_returns.ReturnsReviewer asks for more kinds; the model, the cap, the slots and the journal are these

    def __init__(self, gateway, *, request_text: str = '', cap: Decimal = REVIEW_CAP_USD, today=None, journal=None, build_id: str = '', time_left=None):
        self.gateway, self.cap, self._today = gateway, Decimal(cap), today
        self.journal, self.build_id, self.time_left = journal, str(build_id or ''), time_left
        redacted = _redacted(request_text or '')                    # redacted BEFORE it is sent, not only in the evidence (the review of #900, S5)
        self.request_text, self.request_text_cut = redacted[:REQUEST_CHARS], len(redacted) > REQUEST_CHARS
        self.spent, self.calls, self.reviews = Decimal('0'), 0, []

    def _day(self):
        return self._today or date.today()

    def _affordable(self) -> bool:
        return self.spent + CALL_ESTIMATE_USD <= self.cap

    def _reserve(self) -> str:
        """Take the next free call slot of this build in the durable journal, BEFORE the call. '' when taken, else the reason no call may be made."""
        j = self.journal
        if j is None or not getattr(j, 'durable', False) or not self.build_id:
            return 'no durable record of the calls of this build (no journal, or one that does not survive a crash): no call is made'
        try:
            from ..providers.image_provider import SubmissionCapReached
            prefix = f'{self.build_id}:{JOURNAL_PROVIDER}:'
            for n in range(1, MAX_SLOTS + 1):
                try:
                    row = j.begin_capped(f'{prefix}{n}', provider=JOURNAL_PROVIDER, prefix=prefix, cap=MAX_SLOTS)
                except SubmissionCapReached:
                    break
                if not getattr(row, 'preexisting', True):        # a new row: this slot is ours; an old one is a call of an earlier attempt, paid or not
                    self.last_slot = n
                    return ''
        except Exception as exc:        # noqa: BLE001 -- an unreadable record counts as paid: nothing is sent
            reraise_control(exc)
            return f'the durable record could not be read or written ({type(exc).__name__}): no call is made'
        return f'the {MAX_SLOTS} calls of this build ({self.cap} USD at the worst case of {CALL_ESTIMATE_USD} USD) are all in the durable record, earlier attempts included'

    def _time_short(self) -> str:
        try:
            left = self.time_left() if callable(self.time_left) else None
        except Exception as exc:        # noqa: BLE001 -- a clock that cannot be read: no call (fail closed)
            reraise_control(exc)
            return f'the time left of the build could not be read ({type(exc).__name__}): no call is made'
        if left is not None and left < MIN_BUILD_SECONDS_LEFT:
            return f'the build has {int(left)} s left, under the {MIN_BUILD_SECONDS_LEFT} s the review needs: no call is made'
        return ''

    def _ask(self, kwargs: dict):
        """ONE request, given up after REQUEST_SECONDS (the answer, if it comes later, is thrown away: the slot stays counted)."""
        box: dict = {}
        call = self.gateway.complete_json

        def run():
            try:
                box['value'] = call(**kwargs)
            except BaseException as exc:        # noqa: BLE001 -- handed to the caller's thread, control exceptions included
                box['error'] = exc
        worker = threading.Thread(target=run, name='playtest-review', daemon=True)
        worker.start()
        worker.join(REQUEST_SECONDS)
        if worker.is_alive():
            raise TimeoutError(f'no answer within {REQUEST_SECONDS} s')
        if 'error' in box:
            raise box['error']
        return box['value']

    def review(self, shots: dict) -> dict:
        """The three pictures ({name: JPEG bytes}) in, one record out. Never raises: whatever goes wrong is the record's status (a stop or a time limit of the build is
        not "whatever": it passes through)."""
        names = self._names(shots)
        if not names:
            return self._record({'status': 'NOT_RUN', 'reason': 'no pictures'})
        if not self._affordable():
            return self._record({'status': 'STOPPED', 'reason': f'the cap of this build ({self.cap} USD) would be passed: {self.spent} USD spent so far and a call is '
                                                              f'assumed to cost up to {CALL_ESTIMATE_USD} USD'})
        payload = {'customer_request': self.request_text, 'pictures': list(names)}
        user = json.dumps(payload, ensure_ascii=False)
        images = tuple(shots[n] for n in names)
        record = {'prompt': {'sha256': hashlib.sha256(self.system.encode()).hexdigest()[:16], 'system_chars': len(self.system), 'user': _cut(user)}, 'answers': [], 'calls': []}
        why = ''
        for attempt in range(1, MAX_CALLS + 1):
            if not self._affordable():
                record.update(status='STOPPED', reason=f'the cap of this build ({self.cap} USD) would be passed before call {attempt}: {self.spent} USD spent so far')
                return self._record(record)
            short = self._time_short()
            if short:
                record.update(status='STOPPED', reason=short[:300])
                return self._record(record)
            blocked = self._reserve()
            if blocked:
                record.update(status='STOPPED', reason=blocked[:300])
                return self._record(record)
            ask = user if attempt == 1 else user + '\n' + self.correction.format(why=why)
            call_id = ''
            try:
                kwargs = dict(system=self.system, user=ask, max_tokens=MAX_TOKENS, images=images)
                if getattr(self.gateway, 'accepts_task_tag', False):
                    kwargs['task'] = TASK
                if getattr(self.gateway, 'accepts_call_id', False):
                    from ..attempt_ledger import new_call_id
                    call_id = kwargs['call_id'] = new_call_id()                   # the ledger prices THIS call, continuations and failed attempts included
                    kwargs['exact_cap'] = True                                      # the cap asked for is the cap kept (not the model's maximum of 32,768 tokens)
                data = self._ask(kwargs)
            except Exception as exc:        # noqa: BLE001 -- the build goes on: a review that could not run is a reason in the evidence
                reraise_control_but_budget(exc)
                self.calls += 1
                self._pay(record, attempt, None, call_id)
                record.update(status='NOT_RUN', reason=_redacted(f'{type(exc).__name__}: {exc}')[:300])
                return self._record(record)
            self.calls += 1
            usage = getattr(self.gateway, 'last_usage', None)
            self._pay(record, attempt, usage, call_id)
            record['answers'].append(_cut(json.dumps(data, ensure_ascii=False, default=str)))
            clean, why = self._read(data, names)
            if clean is not None:
                record.update(status='REVIEWED', model=getattr(usage, 'model', None), findings=clean['findings'], not_sure=clean['not_sure'], corrected=attempt > 1)
                return self._record(record)
        record.update(status='INVALID_ANSWER', reason=_redacted(f'after one correction the answer is still not the shape asked for: {why}')[:300])
        return self._record(record)

    def _names(self, shots: dict) -> tuple:
        return tuple(n for n in P.PLAYTEST_SHOTS if shots.get(n) and len(shots[n]) <= MAX_PICTURE_BYTES)

    def _read(self, data, names: tuple) -> tuple[dict | None, str]:
        return _check(data, names)

    def _pay(self, record: dict, attempt: int, usage, call_id: str = '') -> None:
        priced = _ledger_cost(self.gateway, call_id)
        cost, basis = priced if priced is not None else _spent(usage, self._day())
        self.spent += cost
        record['calls'].append({'n': attempt, 'usd': str(cost), 'basis': basis, 'model': getattr(usage, 'model', None)})

    def _record(self, record: dict) -> dict:
        record['round'] = len(self.reviews) + 1
        record['spent_usd'], record['cap_usd'], record['information_only'] = str(self.spent), str(self.cap), True
        self.reviews.append(record)
        return record
