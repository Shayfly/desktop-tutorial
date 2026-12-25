"""Speech to words for the chat box (the owner, 2026-12-24: he presses the microphone, speaks, and no words come).

The browser records; the audio travels to the API host, waits in Redis for the worker (which alone holds the OpenAI key), and comes back
as words. The money path is the existing one (reserve -> omni-intake -> claim -> one call -> settle; budget.py, reservation_worker.py).

The rules, each one a check in the code and a test:
  1. OMNI_VOICE_TRANSCRIBE is `off` (the default) or `owner`; any other value raises. `owner` is the owner's own account and no other.
  2. neither the audio nor the words are written to the database or to a log. The audio is in Redis, with an expiry from its first piece,
     and the worker deletes it when it is done, on failure too. The words are in Redis for TEXT_TTL seconds, so that a reply the phone lost
     is not paid for twice. The database holds the length of the text and the seconds, never the text.
  3. the same recording sent again is the same reservation while its words are kept or it is still running; only an attempt that ended
     without words is followed by a new one, MAX_ATTEMPTS that may have cost money and MAX_ROWS in all.
  4. the cost is the seconds the provider reports times the price table's rate; no seconds reported is an UNKNOWN cost, never $0. The one
     exception is a request OpenAI refused (REFUSED): nothing was transcribed, so it is $0, as a refusal of Venice is (2026-11-19)."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import uuid
from decimal import ROUND_CEILING, Decimal

from . import audio_length
from . import budget as B
from .media_reading import sniff_audio

_LOG = logging.getLogger(__name__)

TASK, PURPOSE, MODEL = 'voice_transcribe', 'voice', 'gpt-transcribe'
MODES = ('off', 'owner')
NO_PROJECT = 'new-conversation'         # words dictated before the project exists: a budget of their own, a new one every day (UTC), so that
                                        # it never closes for good. The amount and the rule wait for the owner's word (the PR's question)
MAX_BYTES = 4_000_000                   # a Vercel function takes a body of 4.5 MB
MAX_SECONDS = 600                       # ten minutes of speech: about 1,300 spoken words
MAX_CALLS = 2                           # with the language hint, and once without it when OpenAI refuses the hint
QUOTED_SECONDS = MAX_SECONDS + 60       # the recorder stops at the bound; a file a little longer is still covered
PROJECT_USD = Decimal('2')              # about seven hours of speech in one project
AUDIO_TTL, TEXT_TTL, PIECE = 300, 300, 512 * 1024
MAX_ATTEMPTS = 5                        # of those that may have cost money
MAX_ROWS = 40                           # with those that cost nothing: given back, or refused by OpenAI
REFUSED = (400, 401, 402, 403, 404, 413, 415, 422, 429)     # the request was turned away before any transcription
CALL_SECONDS = 70                       # the provider calls of one attempt, together; under the worker's lease of 90 s
WAIT_SECONDS = 100                      # the API's wait, from the start of the request; under the function's 120 s
LANGS = ('he', 'en', 'ar')
NAMES = {'audio/webm': 'speech.webm', 'audio/ogg': 'speech.ogg', 'audio/mpeg': 'speech.mp3', 'audio/wav': 'speech.wav',
         'audio/mp4': 'speech.mp4'}
URL = 'https://api.openai.com/v1/audio/transcriptions'
FAILURES = {'empty': 422, 'unsupported_type': 415, 'too_large': 413, 'not_connected': 503, 'cap': 402,
            'cap_daily': 402, 'busy': 503, 'late': 504, 'failed': 502}


class VoiceFailed(Exception):
    """No words. `code` is one of FAILURES; `detail` is for the log and never holds audio or words."""

    def __init__(self, code: str, detail: str = ''):
        if code not in FAILURES:
            raise ValueError(f'unknown voice failure {code!r}; one of {tuple(FAILURES)}')
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code, self.detail, self.status = code, detail, FAILURES[code]


def mode() -> str:
    value = os.environ.get('OMNI_VOICE_TRANSCRIBE', 'off').strip().lower()
    if value not in MODES:
        raise ValueError(f'OMNI_VOICE_TRANSCRIBE must be one of {MODES}, not {value!r}')
    return value


def allowed(account_id) -> bool:
    """The flag is read first, so an unknown value raises for everyone."""
    from ..pricing import owner_account
    return mode() == 'owner' and owner_account(account_id)


def screen(account_id) -> dict:
    """What GET /api/v28/me adds for an account whose recordings are transcribed here; nothing for every other one. A mistyped flag must
    not break sign-in, so here it is logged and nothing is offered; the route that transcribes raises on it."""
    try:
        on = allowed(account_id)
    except ValueError as exc:
        _LOG.error('VOICE_FLAG_INVALID %s', exc)
        return {}
    return {'voice': {'max_seconds': MAX_SECONDS, 'max_bytes': MAX_BYTES}} if on else {}


def cost(seconds) -> Decimal:
    from ..intelligence.prices import require_price
    rate = require_price(MODEL).per_transcription_minute
    if rate is None or rate <= 0:
        raise B.QuoteUnavailable(f'{MODEL}: no price per minute')
    return (Decimal(str(seconds)) / 60 * rate).quantize(B.Q, rounding=ROUND_CEILING)


def quote() -> B.Quote:
    try:
        amount = cost(QUOTED_SECONDS) * MAX_CALLS
    except LookupError as exc:
        raise B.QuoteUnavailable(str(exc)) from exc
    return B.Quote(amount, {'task': TASK, 'max_calls': MAX_CALLS, 'provider': 'openai', 'allowed_models': [MODEL],
                            'seconds_bound': QUOTED_SECONDS,
                            'ceiling_basis': 'the longest recording the screen makes; longer reported audio is recorded as an overrun'})


class Store:
    """The audio and the words, in Redis, each with an expiry from the moment it is written. The audio goes in pieces: a hosted Redis
    bounds the size of one request."""

    def __init__(self, redis):
        self.redis = redis

    @staticmethod
    def _audio(rid):
        return f'voice:audio:{rid}'

    @staticmethod
    def _text(rid):
        return f'voice:text:{rid}'

    def put_audio(self, rid: str, data: bytes) -> None:
        key, part = self._audio(rid), f'{self._audio(rid)}:{uuid.uuid4().hex}'
        for at in range(0, len(data), PIECE):
            pipe = self.redis.pipeline(transaction=True)       # the piece and the expiry together: no piece is ever without one
            pipe.rpush(part, data[at:at + PIECE])
            pipe.expire(part, AUDIO_TTL)
            pipe.execute()
        self.redis.rename(part, key)              # whole or not at all: the same recording sent again never empties what the worker is reading

    def audio(self, rid: str) -> bytes:
        """The whole recording, or b'' when any piece of it is gone."""
        key = self._audio(rid)
        pieces = [self.redis.lindex(key, i) for i in range(self.redis.llen(key))]
        return b'' if None in pieces else b''.join(pieces)

    def drop_audio(self, rid: str) -> None:
        self.redis.delete(self._audio(rid))

    def put_text(self, rid: str, text: str) -> None:
        self.redis.set(self._text(rid), text.encode('utf-8'), ex=TEXT_TTL)

    def text(self, rid: str) -> str | None:
        raw = self.redis.get(self._text(rid))
        return None if raw is None else raw.decode('utf-8')


# ------------------------------------------------------------------------------------------------------------------- the API host

def _drop(store: Store, rid: str) -> None:
    try:
        store.drop_audio(rid)
    except Exception as exc:                      # its expiry still removes it
        _LOG.warning('VOICE_AUDIO_LEFT_TO_EXPIRE %s %s', rid, type(exc).__name__)


def _today() -> str:
    return time.strftime('%Y-%m-%d', time.gmtime())


def transcribe(svc, store: Store, enqueue, *, account_id: str, project_id: str, data: bytes, lang: str, wait: float = WAIT_SECONDS,
               sleep=time.sleep, clock=time.monotonic) -> str:
    """The words of one recording, or VoiceFailed. '' means that the provider heard no words."""
    if not data:
        raise VoiceFailed('empty')
    if len(data) > MAX_BYTES:
        raise VoiceFailed('too_large', f'{len(data)} bytes')
    mime = sniff_audio(data)
    if mime is None:
        raise VoiceFailed('unsupported_type')
    length = audio_length.seconds(data, mime)
    if length is None:                            # said, not hidden: the browser's own bound and the size are what is left
        _LOG.warning('VOICE_LENGTH_UNREAD %s %d bytes', mime, len(data))
    elif length > QUOTED_SECONDS:
        raise VoiceFailed('too_large', f'{length:.0f} seconds')
    new = project_id == NO_PROJECT
    if new:
        project_id = f'{NO_PROJECT}-{_today()}'
    if wait <= 0:                                 # the upload took all the time there was: nothing is reserved
        raise VoiceFailed('late', 'the upload')
    deadline = clock() + wait
    lang = lang if lang in LANGS else 'he'
    caps = B.Caps(project_usd=PROJECT_USD, daily_usd=B.OWNER_INTAKE_SAFETY_USD)
    key = f'{TASK}:{account_id}:{project_id}:{hashlib.sha256(data).hexdigest()}'
    done = (B.SETTLED, B.UNKNOWN, B.RELEASED)
    tried = 0
    for attempt in range(MAX_ROWS):
        try:
            r = svc.reserve(idempotency_key=f'{key}:{attempt}', account_id=account_id, project_id=project_id, quote_=quote(), caps=caps,
                            purpose=PURPOSE, payload={'task': TASK, 'lang': lang})
        except B.BudgetExceeded as exc:
            raise VoiceFailed({'daily': 'cap_daily', 'busy': 'busy'}.get(exc.kind, 'cap_daily' if new else 'cap'), exc.scope.split(':')[0]) from exc
        except Exception as exc:
            raise VoiceFailed('not_connected', type(exc).__name__) from exc
        if r.state not in done:
            return _run(svc, store, enqueue, r, data, deadline, sleep, clock)
        kept = store.text(r.id)                   # the reply was lost on its way: the words are still here, and are not paid for again
        if kept is not None:
            return kept
        tried += r.state != B.RELEASED and r.cost_state != B.CONFIRMED_ZERO
        if tried == MAX_ATTEMPTS:
            break
    raise VoiceFailed('failed', f'{attempt + 1} attempts ended without words, {tried} of them may have cost money')


def _run(svc, store, enqueue, r, data, deadline, sleep, clock) -> str:
    if r.state == B.RESERVED:
        try:
            store.put_audio(r.id, data)
            enqueue(r.id)
            svc.mark_enqueued(r.id)
        except Exception as exc:                  # nothing was sent to the provider
            svc.release(r.id, reason=f'enqueue failed: {type(exc).__name__}')
            _drop(store, r.id)
            raise VoiceFailed('not_connected', f'queue: {type(exc).__name__}') from exc
    while True:
        now = svc.get(r.id, account_id=r.account_id)
        if now is None or now.state in (B.SETTLED, B.UNKNOWN, B.RELEASED):
            _drop(store, r.id)                    # a second request may have put it there after the worker had finished
            break
        if clock() >= deadline:
            # a call that never started is given back and will not start; one that is running settles by itself
            if svc.release(r.id, reason='the screen stopped waiting before the provider was contacted'):
                _drop(store, r.id)
            raise VoiceFailed('late', r.id)
        sleep(0.3)
    text = store.text(r.id)
    if text is not None:
        return text
    reason = str(getattr(now, 'failure_reason', None) or '')
    raise VoiceFailed('not_connected' if reason.startswith(('blocked by policy', 'no model route')) else 'failed', r.id)


# --------------------------------------------------------------------------------------------------------------------- the worker

def _post(url: str, headers: dict, body: bytes, timeout: float) -> tuple[int, dict]:
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    try:
        with urlopen(Request(url, data=body, headers=headers, method='POST'), timeout=timeout) as res:
            return res.status, json.load(res)
    except HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except ValueError:
            return exc.code, {}


def _within(seconds: float, ask, *args):
    """ask(*args), or TimeoutError after `seconds` in all: the timeout of urlopen bounds each read and write, not their sum."""
    box: dict = {}

    def run():
        try:
            box['answer'] = ask(*args)
        except Exception as exc:
            box['error'] = exc
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise TimeoutError(f'no answer in {seconds:.0f} s')
    if 'error' in box:
        raise box['error']
    return box['answer']


def _form(fields: list[tuple[str, str]], name: str, mime: str, data: bytes) -> tuple[str, bytes]:
    mark = uuid.uuid4().hex
    parts = [f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields]
    parts += [f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode(),
              data, f'\r\n--{mark}--\r\n'.encode()]
    return f'multipart/form-data; boundary={mark}', b''.join(parts)


def call(data: bytes, lang: str, api_key: str, *, post=None, clock=time.monotonic) -> dict:
    """One transcription: {'text', 'seconds'} or {'error', 'refused'}, and in both 'calls' and the 'hint' of the last one. The languages are
    a hint. OpenAI refuses a code it does not take, and whether it takes Hebrew could not be read from its documentation, so a refused hint
    is dropped and the request is made once without it."""
    post, end = post or _post, clock() + CALL_SECONDS
    mime = sniff_audio(data)
    hints = (tuple(dict.fromkeys((lang, 'en'))), ())            # a Hebrew brief is full of English names
    for calls, hint in enumerate(hints, 1):
        form = {'calls': calls, 'hint': ','.join(hint) or 'none'}
        fields = [('model', MODEL), ('response_format', 'json')] + [('languages[]', code) for code in hint]
        kind, body = _form(fields, NAMES[mime], mime, data)
        left = max(1.0, end - clock())
        status, answer = _within(left, post, URL, {'Authorization': f'Bearer {api_key}', 'Content-Type': kind}, body, left)
        answer = answer if isinstance(answer, dict) else {}
        if status == 200 and isinstance(answer.get('text'), str):
            usage = answer.get('usage') if isinstance(answer.get('usage'), dict) else {}
            seconds = usage.get('seconds') if usage.get('type') == 'duration' else None
            good = isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds >= 0
            return {'text': answer['text'].strip(), 'seconds': seconds if good else None, **form}
        error = answer.get('error') if isinstance(answer.get('error'), dict) else {}
        # the code and the parameter only: the provider's sentence could quote what it was given
        said = f'HTTP {status} {str(error.get("code"))[:60]} {str(error.get("param"))[:60]}'
        if not (hint and status == 400 and str(error.get('param')).startswith('language')):
            break
        _LOG.warning('VOICE_LANGUAGE_HINT_REFUSED %s', ','.join(hint))
    return {'error': said, 'refused': status in REFUSED, **form}


def execute(svc, r, payload: dict, *, store: Store | None = None, post=None) -> dict:
    """The worker's side of one claimed reservation. The audio is deleted whatever happens."""
    from ..model_policy import SPEND_DISABLED, external_spend_enabled

    def back(reason: str) -> dict:                # before mark_executing: the money returns, the provider was not contacted
        svc.release(r.id, reason=reason[:200])
        return {'ok': False, 'error': reason[:200], 'state': B.RELEASED}
    if store is None:
        from ..queueing import redis_connection
        store = Store(redis_connection(os.environ['OMNI_REDIS_URL']))
    try:
        try:
            on = allowed(r.account_id)
        except ValueError as exc:                 # loud, after the money is back
            back(f'blocked by policy: {exc}')
            raise
        if not on:
            return back('blocked by policy: OMNI_VOICE_TRANSCRIBE does not allow this account on this host')
        if not external_spend_enabled():
            return back(f'blocked by policy: {SPEND_DISABLED}')
        api_key = os.environ.get('OPENAI_API_KEY', '').strip()
        if not api_key:
            return back('no model route: OPENAI_API_KEY is not set')
        data = store.audio(r.id)
        if sniff_audio(data) is None:
            return back('the recording expired before the call')
        if not svc.mark_executing(r):
            return {'ok': False, 'error': 'lease lost before execution'}
        try:
            out = call(data, str(payload.get('lang') or 'he'), api_key, post=post)
        except Exception as exc:
            out = {'error': type(exc).__name__}
        error, seconds = out.get('error'), out.get('seconds')
        if error is None:
            try:
                store.put_text(r.id, out['text'])  # before the settlement: whoever sees SETTLED finds the words
            except Exception as exc:
                error = f'words not delivered: {type(exc).__name__}'
        known = seconds is not None
        state, amount = (B.CONFIRMED_ZERO, Decimal('0')) if out.get('refused') else (B.ESTIMATED, cost(seconds)) if known else (B.COST_UNKNOWN, None)
        settled = svc.settle(r, cost_state=state, actual_usd=amount,
                             failure_reason=error or (None if known else 'the provider reported no duration'),
                             provider='openai', model=MODEL,
                             result={'ok': error is None, 'error': error, 'chars': len(out.get('text') or '')},
                             metering={'contacted': True, 'call_id': r.id, 'seconds': seconds, 'bytes': len(data),
                                       'calls': out.get('calls'), 'hint': out.get('hint')})     # which form OpenAI took
        return {'ok': error is None, 'state': settled.state, 'cost_state': settled.cost_state}
    finally:
        _drop(store, r.id)
