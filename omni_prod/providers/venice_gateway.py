"""Venice behind the intake conversation (C3, 2026-10-27).

`VeniceIntakeGateway` gives the reservation worker and `ModelInterpreter` the same surface the routed gateway gives
them -- `complete_json(system=, user=, max_tokens=, task=, call_id=)` plus a `recorder.records` write-ahead ledger,
each record carrying its call's id, that `reservation_worker.meter()` reads -- so the paid conversation path can run on Venice without touching the
reservation, budget or validation code:

  * a Venice-shaped quote (`OMNI_INTAKE_PROVIDER=venice` on the API; any other value but unset/routed raises) runs the chain
    direct -> Venice -> OpenAI (intake.provider_chain): Venice is one leg of it, not the only provider (owner 2026-12-07);
  * only the models in `OMNI_VENICE_ALLOWED_MODELS` (exact ids; private or anonymized) -- filtered here, at pricing,
    and again in venice.select_model; no list or no listed model offered -> an explicit error, never another model;
  * the key is `VENICE_API_KEY1`; a missing key fails when the gateway is BUILT, so the worker releases the
    reservation as "no model route" and the customer is never charged for a call that never happened;
  * the budget is the reservation's own quote (per call and aggregate), reserved at the worst case BEFORE contact:
    a call the quote cannot cover is refused without contacting Venice (no record -> CONFIRMED_ZERO);
  * no retries inside a reservation: a retry is a second paid call the quote did not price;
  * the answer must be ONE JSON object (a ```json fence is tolerated, any other text before or after is rejected),
    because `validate_model_output` and the evidence check are the only gate between the model and the brief;
  * every contact leaves a record: provider-reported cost.usd -> CONFIRMED; contact without usage -> COST_UNKNOWN,
    never silently free.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal

from .venice import (ALLOWED_ENV, NoAllowedModel, VeniceAuthError, VeniceBudget, VeniceBudgetExceeded, VeniceClient,
                     VeniceError, VeniceInsufficientCredit, VENICE_CONFIG, allowed_models)

PROVIDER_ENV = 'OMNI_INTAKE_PROVIDER'
# USD per 1M tokens, "input,output". The reservation is quoted at this ceiling (budget.quote, API side) and the
# worker only selects a Venice model priced at or under it, so the reserved worst case always covers the call.
# Configuration, never a price in code: Venice's own /models prices decide which model runs.
CEILING_ENV = 'OMNI_VENICE_PRICE_CEILING_USD_PER_M'


def price_ceiling(env=None) -> tuple[Decimal, Decimal]:
    raw = ((env if env is not None else os.environ).get(CEILING_ENV) or '').strip()
    try:
        cin, cout = (Decimal(x.strip()) for x in raw.split(','))
    except Exception:
        raise ValueError(f'{CEILING_ENV} must be "input,output" USD per 1M tokens (got {raw!r})') from None
    if not (cin.is_finite() and cout.is_finite() and cin > 0 and cout > 0):
        raise ValueError(f'{CEILING_ENV} must be two positive numbers')
    return cin, cout


class VeniceOutputInvalid(VeniceError):
    def __init__(self, message: str, text: str = ''):
        super().__init__(message)
        self.text = text           # what the model wrote. For diagnosis only: it is never shown to a customer (2026-11-29)


class VeniceOutputTruncated(VeniceOutputInvalid):
    """The provider stopped at max_tokens (finish_reason 'length') and the cut answer holds no complete JSON object."""


@dataclass
class Record:
    """One provider contact, in the fields reservation_worker.meter() reads."""
    provider: str
    model: str | None
    provider_reported_cost_usd: Decimal | None
    input_tokens: int | None
    output_tokens: int | None
    metered_cost_usd: Decimal | None
    outcome: str
    failure_reason: str | None
    provider_request_id: str
    kind: str = 'provider_call'
    call_id: str | None = None      # the logical call (meter() sums only the records carrying the id it is given)


class Recorder:
    def __init__(self):
        self.records: list[Record] = []


_FENCE = re.compile(r'\A```(?:json)?\s*\n(?P<body>.*?)\n?```\Z', re.S)


_THINK = re.compile(r'\A\s*<think>.*?</think>\s*', re.S)


# the keys of the conversation envelope: when a leaked preamble holds several objects, the one carrying these is the answer
ENVELOPE_KEYS = ('language', 'product_family', 'proposals', 'requirements', 'reply', 'semantic_decisions')


def is_envelope(obj) -> bool:
    """The conversation's answer: a text `reply`, or at least two of the envelope's keys. One key is a fragment."""
    return isinstance(obj, dict) and (isinstance(obj.get('reply'), str) or sum(k in obj for k in ENVELOPE_KEYS) >= 2)


def parse_json_object(text: str) -> dict:
    # 2026-11-08: reasoning models (DeepSeek V4 on Venice) may prefix their visible thinking; it is never the answer
    s = _THINK.sub('', (text or '')).strip()
    m = _FENCE.match(s)
    if m:
        s = m.group('body').strip()
    # 2026-11-29 (production, prj_YM5jpbT 18:07Z, "Venice answer is JSON but not an object"): gemini-3-5-flash-lite wrote
    # its checklist before the JSON ("1. ...", "* ...", a quoted word). The text BEGAN with a JSON value that is not an
    # object (the number 1), and that one value was taken as the whole answer. Every "{" is a candidate, not only the
    # first position; of the objects found, the first complete envelope is the answer (see below).
    found: list[tuple[int, dict]] = []
    whole = False
    decoder = json.JSONDecoder()
    start = s.find('{')
    while start != -1:
        try:
            obj, end = decoder.raw_decode(s[start:])
        except ValueError:
            start = s.find('{', start + 1)
            continue
        if isinstance(obj, dict):
            found.append((start, obj))
            whole = start == 0 and end == len(s)             # the text IS this one object
        start = s.find('{', start + max(end, 1))
    if not found:
        try:
            decoder.raw_decode(s)
        except ValueError as exc:
            raise VeniceOutputInvalid(f'Venice answer is not JSON: {exc.msg}', text=s) from None
        raise VeniceOutputInvalid('Venice answer is JSON but not an object', text=s)
    # text after the object (a closing remark) is ignored: the object is the answer. Of the objects found, the FIRST complete
    # envelope is the answer: a later object is taken only when the earlier ones are not envelopes. (A quoted object after
    # the real answer must never replace it -- the review of #608; and a stray object in a preamble, a one-key fragment of
    # the model's own notes, is not an envelope, so a cut answer after it stays cut.)
    for _, obj in found:
        if is_envelope(obj):
            return obj
    if whole and len(found) == 1:         # the whole answer is one object: the caller validates its keys
        return found[0][1]
    raise VeniceOutputInvalid('Venice answer holds no complete JSON envelope', text=s)


class VeniceIntakeGateway:
    provider = 'venice'
    accepts_call_id = True

    def __init__(self, quoted_usd: Decimal, *, ceiling: tuple[Decimal, Decimal] | None = None, env=None,
                 transport=None, conversation: str | None = None, allowed: tuple[str, ...] | None = None,
                 prefer_order: bool = False):
        quoted = Decimal(str(quoted_usd))
        budget = VeniceBudget(per_conversation_usd=quoted, total_usd=quoted)
        from .venice import _urllib_transport
        inner = transport or _urllib_transport
        self._chat_sent = False

        def tracked(method, url, headers, body, timeout):
            if method == 'POST' and url.endswith('/chat/completions'):
                self._chat_sent = True       # from here on money may have been spent
            return inner(method, url, headers, body, timeout)
        source = env if env is not None else os.environ
        self.client = VeniceClient(source, budget=budget, transport=tracked, retries=0)   # a missing key raises first
        # Fail closed (owner 2026-10-28): the intake conversation runs ONLY on a listed model -- the reservation's
        # own list, else OMNI_VENICE_ALLOWED_MODELS. No list -> refused when BUILT (the worker releases the
        # reservation as "no model route", nothing is sent, nothing is charged); never the cheapest private model.
        self.allowed = tuple(allowed) if allowed else allowed_models(source)
        if not self.allowed:
            raise NoAllowedModel(f'{ALLOWED_ENV} is not set: the intake conversation has no allowed Venice model')
        self.client.allowed = self.allowed                       # the selection (venice.select_model) filters ...
        self.client.prefer_order = bool(prefer_order)            # the agent profile: list order is the preference
        listed = self.client.models
        cin, cout = (None, None) if ceiling is None else (Decimal(str(x)) for x in ceiling)
        # ... and so does the pricing here: only listed models the reservation's quote can pay for are even seen
        self.client.models = lambda: [m for m in listed() if m.id in self.allowed
                                      and m.input_usd_per_m is not None and m.output_usd_per_m is not None
                                      and (cin is None or (m.input_usd_per_m <= cin and m.output_usd_per_m <= cout))]
        self.conversation = conversation or 'intake:' + uuid.uuid4().hex
        self.recorder = Recorder()
        self.last_usage = None

    def __repr__(self):
        return f'VeniceIntakeGateway(key_env={VENICE_CONFIG["key_env"]!r})'

    def complete_json(self, *, system: str, user: str, max_tokens: int, call_id: str,
                      task: str = 'conversation') -> dict:
        # The ledger keeps every call of this gateway's life; meter() prices ONE call by its id (owner 2026-11-18).
        # It used to be emptied here instead, which priced the call correctly only as long as nothing read it between
        # two calls -- the same cumulative-ledger trap the routed gateway fell into, hidden.
        if not call_id:
            raise ValueError('a Venice call without a call id cannot be priced per call')
        request_id = 'venice-' + uuid.uuid4().hex
        self._chat_sent = False
        try:
            out = self.client.chat(conversation=self.conversation, lang='same as the customer message',
                                   messages=[{'role': 'system', 'content': system},
                                             {'role': 'user', 'content': user}],
                                   max_tokens=int(max_tokens), idempotency_key=request_id,
                                   venice_parameters={'include_venice_system_prompt': False,
                                                      # reasoning models: answer directly, never the thinking
                                                      'strip_thinking_response': True,
                                                      'disable_thinking': True})
        except VeniceBudgetExceeded:
            raise                            # refused before contact: no record, nothing spent
        except (VeniceInsufficientCredit, VeniceAuthError):
            # 2026-11-19 (rehearsals 44445874611, 44453949615): Venice answered 402 "insufficient credit" -- it
            # refused the request, no tokens were processed and nothing was charged. It used to be recorded as a
            # contacted call with no usage, so its cost was UNKNOWN: held at the worst case, counted as a turn,
            # and four refusals closed a conversation at its $0.15 cap with no model answer at all. A 401/402 is a
            # refusal before any work: no record, so the call is metered as not contacted ($0, not a turn).
            raise
        except Exception as exc:
            if not self._chat_sent:          # model list / key / budget failure: Venice never saw the prompt
                raise
            self.recorder.records.append(Record('venice', None, None, None, None, None, 'error',
                                                f'{type(exc).__name__}: {str(exc)[:200]}', request_id,
                                                call_id=call_id))
            raise
        usage = out.get('usage') or {}
        cost = out.get('cost_usd')
        self.last_usage = usage
        self.recorder.records.append(Record(
            'venice', out.get('model'), None if cost is None else Decimal(str(cost)),
            usage.get('prompt_tokens'), usage.get('completion_tokens'), None, 'ok', None, request_id,
            call_id=call_id))
        try:
            return parse_json_object(out['text'])
        except VeniceOutputInvalid as exc:
            if out.get('finish_reason') == 'length' and not isinstance(exc, VeniceOutputTruncated):
                raise VeniceOutputTruncated(f'Venice answer was cut at max_tokens={int(max_tokens)} '
                                            f'(completion_tokens={usage.get("completion_tokens")}): {exc}',
                                            text=exc.text) from None
            raise


PROVIDER_MODES = ('routed', 'venice')


def provider_mode(env=None) -> str:
    """The value of OMNI_INTAKE_PROVIDER: 'routed' (unset, empty or 'routed': the catalog) or 'venice'. Any other value raises
    (owner 2026-12-07, CLAUDE.md section 3): a typo is never read as 'routed'. 'venice' no longer makes Venice the only provider:
    the quote is a Venice-shaped one and the worker runs the ordered chain direct -> Venice -> OpenAI (intake.provider_chain)."""
    raw = ((env if env is not None else os.environ).get(PROVIDER_ENV) or '').strip().lower()
    if raw in ('', 'routed'):
        return 'routed'
    if raw == 'venice':
        return 'venice'
    raise ValueError(f'{PROVIDER_ENV} must be one of {PROVIDER_MODES} (or unset), not {raw!r}')


def selected(env=None) -> bool:
    return provider_mode(env) == 'venice'
