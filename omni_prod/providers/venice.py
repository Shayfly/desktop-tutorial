"""Venice -- the model provider behind agent.venice (owner brief 2026-10-26).

OpenAI-compatible API at VENICE_CONFIG['base_url']. The key is CONFIGURATION: its variable name lives here
(VENICE_CONFIG['key_env'] = 'VENICE_API_KEY1', as it is stored in Vercel), never the key itself. A missing or empty
key is a loud error that names that exact variable; there is no second name and no fallback.

Model choice is by TRAIT from the provider's own /models answer, never by a model name in code:
  * when OMNI_VENICE_ALLOWED_MODELS is set (configuration, not code): ONLY the listed ids, private or anonymized,
    cheapest first; no listed model offered -> NoAllowedModel, never a fallback to another model;
  * otherwise only models whose model_spec.privacy == "private";
  * when the call needs no tools, prefer capabilities.supportsE2EE (the raw idea is the most sensitive input);
    with tools, only models that support function calling;
  * then the cheapest by the provider's own pricing (USD per 1M tokens), so prices are never hard-coded.
The truth tag reports the SELECTED model's traits. It never claims more: `end_to_end_encrypted` is False because this
client does not perform Venice's client-side E2EE handshake -- an E2EE-capable model reached over plain TLS is not an
end-to-end encrypted conversation, and the tag says so.

Every call: bounded retries (429/5xx/timeouts only), an idempotency key, a cancellation event, a timeout, and a
budget reserved at the worst case before the call and settled to the provider-reported cost.usd after it. 401, 402,
an exhausted budget or a provider that stays down is an explicit error -- never a silent demo answer labelled as AI.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

VENICE_CONFIG = {'provider': 'venice', 'base_url': 'https://api.venice.ai/api/v1', 'key_env': 'VENICE_API_KEY1'}


class VeniceError(RuntimeError):
    """Base: every Venice failure is explicit."""


class VeniceKeyMissing(VeniceError):
    pass


class VeniceAuthError(VeniceError):       # 401
    pass


class VeniceInsufficientCredit(VeniceError):   # 402
    pass


class VeniceUnavailable(VeniceError):     # 5xx / 429 / timeouts after the bounded retries
    pass


class VeniceBudgetExceeded(VeniceError):
    pass


class VeniceCancelled(VeniceError):
    pass


class NoPrivateModel(VeniceError):
    pass


class NoAllowedModel(NoPrivateModel):
    """The allowlist is set and no listed model is offered (with prices, under the ceiling): fail closed."""


# OMNI_VENICE_ALLOWED_MODELS (owner 2026-10-28): exact Venice model ids, comma separated, e.g. "gemini-3-8-flash".
# When it is set, ONLY those ids may be selected, and a listed id may be "private" OR "anonymized" (Venice proxies an
# anonymized model to its vendor without identifying us). Nothing outside the list is ever chosen -- not even a
# cheaper private model -- and an empty match is an error, never a fallback. Unset = the trait rule below.
ALLOWED_ENV = 'OMNI_VENICE_ALLOWED_MODELS'
ALLOWED_PRIVACY = ('private', 'anonymized')


def allowed_models(env) -> tuple[str, ...] | None:
    raw = (env.get(ALLOWED_ENV) or '').strip()
    if not raw:
        return None
    ids = tuple(dict.fromkeys(x.strip() for x in raw.split(',') if x.strip()))
    if not ids or any('*' in x or ' ' in x for x in ids):
        raise ValueError(f'{ALLOWED_ENV} must be exact Venice model ids, comma separated (got {raw!r})')
    return ids


def api_key(env) -> str:
    name = VENICE_CONFIG['key_env']
    value = (env.get(name) or '').strip()
    if not value:
        raise VeniceKeyMissing(f'{name} is missing or empty: set it in the deployment environment '
                               f'(see SECRETS_AND_ENVIRONMENT.md); there is no fallback')
    return value


# ---------------------------------------------------------------- models by trait

@dataclass(frozen=True)
class VeniceModel:
    id: str
    privacy: str
    e2ee: bool
    tools: bool
    input_usd_per_m: Decimal | None
    output_usd_per_m: Decimal | None

    @classmethod
    def from_api(cls, item: dict) -> 'VeniceModel':
        spec = item.get('model_spec') or {}
        caps = spec.get('capabilities') or item.get('capabilities') or {}
        price = spec.get('pricing') or item.get('pricing') or {}

        def usd(side):
            v = (price.get(side) or {}).get('usd')
            return None if v is None else Decimal(str(v))
        return cls(str(item.get('id')), str(spec.get('privacy') or item.get('privacy') or ''),
                   bool(caps.get('supportsE2EE')), bool(caps.get('supportsFunctionCalling')), usd('input'), usd('output'))


def select_model(models: list[VeniceModel], *, needs_tools: bool = False, prefer_e2ee: bool = True,
                 allowed: tuple[str, ...] | None = None, prefer_order: bool = False) -> VeniceModel:
    priced = [m for m in models if m.input_usd_per_m is not None and m.output_usd_per_m is not None]
    if allowed is not None:                        # the allowlist decides; privacy may be private or anonymized
        pool = [m for m in priced if m.id in set(allowed) and m.privacy in ALLOWED_PRIVACY
                and (m.tools or not needs_tools)]
        if not pool:
            raise NoAllowedModel(f'none of {ALLOWED_ENV}={",".join(allowed)} is offered by Venice (with prices'
                                 + (' and tools' if needs_tools else '') + ' and within the price ceiling)')
        if prefer_order:
            # the conversation agent's profile (owner 2026-11-18, decision 10): the first listed model Venice offers
            # within the ceiling wins -- Sonnet, and Haiku only when Sonnet is not offered -- chosen before any request
            by_id = {m.id: m for m in pool}
            chosen = next(by_id[i] for i in allowed if i in by_id)
            if chosen.id != allowed[0]:
                # D10 review: never silent -- the first choice is not offered within the ceiling (a price change, or
                # Venice stopped listing it), so the next one answers; the reason is in the log, the model on the call
                import logging
                listed = {m.id: m for m in priced}.get(allowed[0])
                why = ('not offered with a price within the ceiling' if listed is None else
                       f'offered at {listed.input_usd_per_m},{listed.output_usd_per_m} per M, privacy {listed.privacy}')
                logging.getLogger(__name__).warning('VENICE_PREFERRED_MODEL_UNAVAILABLE preferred=%s chosen=%s reason=%s',
                                                    allowed[0], chosen.id, why)
            return chosen
        return min(pool, key=lambda m: (m.input_usd_per_m + m.output_usd_per_m, m.id))
    private = [m for m in priced if m.privacy == 'private']
    if needs_tools:
        private = [m for m in private if m.tools]
    if not private:
        raise NoPrivateModel('no private Venice model (with prices' + (' and tools' if needs_tools else '') + ') is offered')
    pool = [m for m in private if m.e2ee] if (prefer_e2ee and not needs_tools) else []
    pool = pool or private
    return min(pool, key=lambda m: (m.input_usd_per_m + m.output_usd_per_m, m.id))


def truth_tag(model: VeniceModel) -> dict:
    """What the customer-facing label may say, derived from the selected model only."""
    return {'provider': 'venice', 'model_private': model.privacy == 'private', 'privacy': model.privacy or 'unknown',
            'model_supports_e2ee': model.e2ee, 'end_to_end_encrypted': False}


def text_direction(lang: str) -> str:
    return 'rtl' if lang in ('he', 'ar', 'fa', 'ur') else 'ltr'


# ---------------------------------------------------------------- budget

@dataclass
class VeniceBudget:
    """Per-conversation and aggregate caps (USD). Reserve the worst case, settle to the reported cost."""
    per_conversation_usd: Decimal
    total_usd: Decimal
    spent: dict = field(default_factory=dict)
    reserved: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def _total(self):
        return sum(self.spent.values(), Decimal('0')) + sum(self.reserved.values(), Decimal('0'))

    def reserve(self, conversation: str, worst: Decimal) -> None:
        with self.lock:
            mine = self.spent.get(conversation, Decimal('0')) + self.reserved.get(conversation, Decimal('0'))
            if mine + worst > self.per_conversation_usd:
                raise VeniceBudgetExceeded(f'conversation cap {self.per_conversation_usd} USD reached')
            if self._total() + worst > self.total_usd:
                raise VeniceBudgetExceeded(f'aggregate cap {self.total_usd} USD reached')
            self.reserved[conversation] = self.reserved.get(conversation, Decimal('0')) + worst

    def settle(self, conversation: str, worst: Decimal, actual: Decimal | None) -> None:
        with self.lock:
            self.reserved[conversation] = self.reserved.get(conversation, Decimal('0')) - worst
            # unknown actual cost stays at the worst case: never counted as free
            self.spent[conversation] = self.spent.get(conversation, Decimal('0')) + (worst if actual is None else actual)


# ---------------------------------------------------------------- client

def _urllib_transport(method, url, headers, body, timeout):
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    req = Request(url, data=None if body is None else json.dumps(body).encode(), method=method, headers=headers)
    try:
        with urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        try:
            return e.code, json.load(e)
        except Exception:
            return e.code, {}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None          # the key is never carried to another address


MAX_MEDIA_BYTES = 128 * 1024 * 1024


def media_transport(method, url, headers, body, timeout, *, urlopen=None):
    """(status, answer) of ONE exchange of a media job: the parsed JSON object, or the raw bytes of a video answer: a `video/*` type, or MP4 bytes (the `ftyp` box) under any other one."""
    req = Request(url, data=None if body is None else json.dumps(body).encode(), method=method, headers=headers)
    if urlopen is None:
        urlopen = build_opener(_NoRedirect()).open if 'Authorization' in headers else build_opener().open
    try:
        with urlopen(req, timeout=timeout) as r:
            status, kind, raw = r.status, str(r.headers.get('Content-Type') or ''), r.read(MAX_MEDIA_BYTES + 1)
    except HTTPError as e:
        status, kind, raw = e.code, '', e.read(64 * 1024)
    if status < 300 and (kind.lower().startswith('video/') or raw[4:8] == b'ftyp'):          # a delivery link may say binary/octet-stream: the clip is paid, its bytes say what it is
        if len(raw) > MAX_MEDIA_BYTES:
            raise OSError(f'the answer is over {MAX_MEDIA_BYTES} bytes')
        return status, raw
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    return status, data if isinstance(data, dict) else {}


class VeniceClient:
    RETRYABLE = (429, 500, 502, 503, 504)

    def __init__(self, env, *, budget: VeniceBudget, transport=None, timeout: float = 60.0, retries: int = 2,
                 sleep=time.sleep, allowed: tuple[str, ...] | None = None):
        self._key = api_key(env)                      # loud now, not at the first customer message
        self.budget, self.timeout, self.retries, self.sleep = budget, timeout, retries, sleep
        # the caller's list (e.g. the one a reservation was quoted with) wins over the environment's
        self.allowed = tuple(allowed) if allowed is not None else allowed_models(env)
        self.prefer_order = False         # set by the intake gateway for the agent profile (list order = preference)
        self.transport = transport or _urllib_transport

    def __repr__(self):                                # the key never appears in a repr, a log line or an export
        return f'VeniceClient(base_url={VENICE_CONFIG["base_url"]!r}, key_env={VENICE_CONFIG["key_env"]!r})'

    def _headers(self, idem: str | None = None):
        h = {'Authorization': 'Bearer ' + self._key, 'Content-Type': 'application/json', 'Accept': 'application/json'}
        if idem:
            h['Idempotency-Key'] = idem
        return h

    def _request(self, method, path, body=None, *, idem=None, cancel: threading.Event | None = None):
        last = None
        for attempt in range(self.retries + 1):
            if cancel is not None and cancel.is_set():
                raise VeniceCancelled('cancelled before the provider was contacted' if attempt == 0 else 'cancelled')
            try:
                status, data = self.transport(method, VENICE_CONFIG['base_url'] + path, self._headers(idem), body, self.timeout)
            except (TimeoutError, OSError) as exc:
                status, data, last = None, {}, type(exc).__name__
            if status == 401:
                raise VeniceAuthError(f'Venice refused the key in {VENICE_CONFIG["key_env"]} (401)')
            if status == 402:
                raise VeniceInsufficientCredit('Venice: insufficient credit (402)')
            if status is not None and status < 400:
                return data
            if status is not None and status not in self.RETRYABLE:
                raise VeniceError(f'Venice answered HTTP {status}')
            last = last or f'HTTP {status}'
            if attempt < self.retries:
                self.sleep(min(2 ** attempt, 8))
        raise VeniceUnavailable(f'Venice unavailable after {self.retries + 1} attempts ({last})')

    def media(self, method: str, url: str, body=None, *, timeout: float, urlopen=None, auth: bool = True):
        """ONE exchange of a video job, never repeated here (a repeated queue request is paid again): (status, JSON object or
        video bytes). `url` is a path of the API, or with `auth=False` the https address a job handed out. A transport failure
        raises OSError: whether the request arrived is then unknown."""
        if not auth and not url.startswith('https://'):
            raise VeniceError('a delivery address of Venice must be https')
        headers = self._headers() if auth else {}
        return media_transport(method, VENICE_CONFIG['base_url'] + url if auth else url, headers, body, timeout, urlopen=urlopen)

    def models(self) -> list[VeniceModel]:
        data = self._request('GET', '/models?type=text')
        return [VeniceModel.from_api(m) for m in (data.get('data') or []) if isinstance(m, dict)]

    def chat(self, *, conversation: str, messages: list[dict], lang: str, max_tokens: int = 800,
             needs_tools: bool = False, cancel: threading.Event | None = None, idempotency_key: str | None = None,
             venice_parameters: dict | None = None) -> dict:
        model = select_model(self.models(), needs_tools=needs_tools, allowed=self.allowed,
                             prefer_order=self.prefer_order)
        prompt_chars = sum(len(str(m.get('content', ''))) for m in messages)
        worst = (model.input_usd_per_m * Decimal(prompt_chars + 64) + model.output_usd_per_m * Decimal(max_tokens)) / Decimal(1_000_000)
        self.budget.reserve(conversation, worst)
        actual = None
        try:
            system = {'role': 'system', 'content': f'Reply in the customer\'s language ({lang}).'}
            body = {'model': model.id, 'messages': [system] + messages, 'max_tokens': max_tokens}
            if venice_parameters:
                body['venice_parameters'] = dict(venice_parameters)
            data = self._request('POST', '/chat/completions', body, idem=idempotency_key or uuid.uuid4().hex, cancel=cancel)
            cost = (data.get('cost') or {}).get('usd')
            actual = None if cost is None else Decimal(str(cost))
            choice = (data.get('choices') or [{}])[0]
            text = ((choice.get('message') or {}).get('content') or '')
            if not text.strip():
                raise VeniceError('Venice returned an empty answer')
            # 2026-11-29: whether the answer was cut at max_tokens ('length') is the fact the caller needs to tell a cut
            # answer from a malformed one (production, project prj_YM5jpbT, 18:07Z).
            return {'text': text, 'dir': text_direction(lang), 'model': model.id, 'tag': truth_tag(model),
                    'usage': data.get('usage'), 'cost_usd': None if actual is None else str(actual),
                    'finish_reason': choice.get('finish_reason')}
        finally:
            self.budget.settle(conversation, worst, actual)
