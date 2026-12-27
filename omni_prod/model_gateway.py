from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
import logging
import re
import time
from typing import Any, Callable
from urllib import request, error

from . import output_continuation as _OC
from .provider_usage import parse_openai_compatible_usage

_LOG = logging.getLogger(__name__)

class ModelGatewayError(RuntimeError):
    pass


class ModelStreamDeadline(ModelGatewayError):
    """A streaming answer ran out of the time bound of its call, not out of the provider's patience.

    bld_00440f6f (2026-12-09) and bld_32051f17 (2026-12-10), the owner's builds: Fable wrote the spec in 480 s, the code
    call to Opus started 720-731 s into a build whose hard stop is 1020 s (queueing.BUILD_STOP_AT_SECONDS), so each read
    of the stream was bounded by the 289 s and 300 s left (review of #645, S2), not by the 300 s idle timeout. When the
    stop time came the socket raised "The read operation timed out", the router read it as a provider failure and sent
    the code to Fable with 1 s left (2.9 s, 5.80 USD authorized). `build_stop` says the bound was the build's stop time;
    the router then ends the build as build_timeout and contacts no other model (routed_gateway)."""

    def __init__(self, message: str, *, build_stop: bool):
        super().__init__(message)
        self.build_stop = build_stop
        self.served = True                  # after HTTP 200: output may have been generated and billed


class ModelJSONRejected(ModelGatewayError):
    """T3 (founder 2026-10-21): the answer was not exactly one JSON object in a known envelope. The raw answer and the
    diagnosis travel with the error, so nothing the model said is thrown away unexplained."""

    def __init__(self, message: str, *, raw: str, diagnostic: dict):
        super().__init__(message)
        self.raw = raw
        self.diagnostic = diagnostic


class ModelOutputExhausted(ModelGatewayError):
    """The model spent its whole output allowance (stop_reason=max_tokens) and returned no text at all: with adaptive
    thinking that is thinking that used the cap (bld_21b7922e, 2026-12-13: Opus 5.5 and Fable 5.2, 128000 output tokens
    each, no text; the cause is a hypothesis, not proved against the provider). The answer is not "load" and not a
    broken format, so the build says so (worker_tasks.failure_code: model_output_exhausted)."""


class ModelSchemaEnforcementFailed(ModelGatewayError):
    """HTTP 200 with stop_reason=schema_enforcement_failed (the 5.6 models): the answer does not match the JSON Schema of the
    request and may be unfinished. It is billed and it is not an answer: it is discarded whole, never parsed, never continued
    and never retried on the same model. The router's next route is the one bounded retry."""


# Provider answers that mean "temporarily unable, nothing was done": the
# request may be retried. Golden E2E #1 on Preview (2026-10-07) failed on
# Gemini HTTP 503 "This model is currently experiencing high demand".
TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})


class ModelHTTPError(ModelGatewayError):
    """HTTP error from the provider, with the status and Retry-After hint.

    `served` is True when the error came inside a response the provider had already accepted (an `error` event of a
    streaming answer after HTTP 200): output may have been generated and billed, so the router must not release the
    attempt's reservation as "refused, not charged" (review of #645, S-1)."""

    def __init__(self, message: str, *, status: int, retry_after_seconds: float | None = None, served: bool = False):
        super().__init__(message)
        self.status = status
        self.retry_after_seconds = retry_after_seconds
        self.served = served

    @property
    def transient(self) -> bool:
        return self.status in TRANSIENT_HTTP_STATUSES


def _http_error_detail(exc) -> str:
    """Provider's own error message, short. Never echoes request headers."""
    try:
        raw = exc.read()[:2000].decode('utf-8', errors='replace')
    except Exception:
        return str(getattr(exc, 'reason', '') or '')[:200]
    try:
        body = json.loads(raw)
        item = body[0] if isinstance(body, list) and body else body
        err = item.get('error', item) if isinstance(item, dict) else {}
        message = err.get('message') if isinstance(err, dict) else None
        if isinstance(message, str) and message.strip():
            return ' '.join(message.split())[:300]
    except (ValueError, AttributeError, TypeError):
        pass
    return ' '.join(raw.split())[:200]


def _retry_after(exc) -> float | None:
    headers = getattr(exc, 'headers', None)
    value = headers.get('Retry-After') if headers is not None else None
    try:
        return max(0.0, float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None

def _b64(data: bytes) -> str:
    import base64
    return base64.b64encode(bytes(data)).decode('ascii')


def _image_mime(data: bytes) -> str:
    """The real type of an image sent to a vision model (2026-11-14: every image was labelled image/jpeg; a generated
    PNG sent as JPEG is refused or misread by a provider that checks the label)."""
    head = bytes(data[:12])
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp'
    if head[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    raise ValueError('not a PNG, JPEG, WebP or GIF image; refusing to send it to a vision model under a wrong type')


API_STYLES = frozenset({'openai', 'openai_reasoning', 'anthropic'})
ANTHROPIC_VERSION = '2023-06-01'
# Review of #645 (S3). A non-streaming Messages request sends nothing until the whole answer is written, so the socket
# timeout (the catalog's timeout_seconds, 300 s) bounds the whole generation: Opus and Fable at a 128000-token maximum
# (and the stage plan's 32000-token codegen floor) need longer than that. Anthropic's SDKs refuse such a request without
# streaming (their estimate: 128000 output tokens per hour, so over ~21333 tokens passes 10 minutes). A catalog entry with
# "stream": true is called with `stream: true`; the socket timeout then bounds only the silence between two events (the
# API sends pings), and the whole call is bounded here, explicitly: 3600 s, the SDKs' own estimate for 128000 tokens.
ANTHROPIC_STREAM_WALL_SECONDS = 3600.0
_STREAM_ERROR_STATUS = {'overloaded_error': 529, 'rate_limit_error': 429, 'api_error': 500, 'timeout_error': 504}


def stream_wall_seconds(time_left: Callable[[], float] | None) -> float:
    """The bound of one streaming call: ANTHROPIC_STREAM_WALL_SECONDS, or the time left until the build's stop time when
    that is shorter (never below 1 s: a build already out of time was stopped by before_call, this only keeps the bound
    positive)."""
    if time_left is None:
        return ANTHROPIC_STREAM_WALL_SECONDS
    return min(ANTHROPIC_STREAM_WALL_SECONDS, max(1.0, float(time_left())))


def _socket_of(resp):
    """The socket under an http.client response (urlopen's), or None for anything else (a test's BytesIO)."""
    return getattr(getattr(getattr(resp, 'fp', None), 'raw', None), '_sock', None)


def _read_anthropic_stream(resp, *, wall_seconds: float = None, clock=time.monotonic, idle_seconds: float | None = None,
                           on_read_budget: Callable[[float], None] | None = None, build_stop: bool = False,
                           on_progress: Callable[[], None] | None = None) -> dict:
    """The response document a non-streaming request would have returned (model, id, content text blocks, stop_reason,
    usage), assembled from the server-sent events of a streaming Messages request. An `error` event raises (HTTP-like
    status where the API names one), a stream that ends before `message_stop` or passes the wall-clock bound raises:
    a partial answer is never returned as a whole one.

    A read that times out says which bound ended it: the provider's silence (idle_seconds with no byte) is a
    ModelGatewayError that names the idle timeout; the call's own bound (`wall_seconds`; `build_stop`: it is the build's
    stop time) is a ModelStreamDeadline, never reported as the provider's failure (bld_00440f6f, bld_32051f17)."""
    wall = ANTHROPIC_STREAM_WALL_SECONDS if wall_seconds is None else wall_seconds
    where = "the build's stop time" if build_stop else 'the stream bound'
    started = clock()
    doc: dict = {'content': [], 'usage': {}}
    blocks: dict = {}
    stopped = False
    while True:
        if clock() - started > wall:
            raise ModelStreamDeadline(f'model stream passed its {wall:.0f} s bound ({where}) while the model was still '
                                      'answering', build_stop=build_stop)
        budget, bounded_by_wall = None, False
        if on_read_budget is not None:
            # Review of #645 (S2): one read may block for the whole socket timeout; it never outlives the stream bound.
            left = max(wall - (clock() - started), 0.001)
            budget = left if idle_seconds is None else min(idle_seconds, left)
            bounded_by_wall = idle_seconds is None or left < idle_seconds
            on_read_budget(budget)
        try:
            raw = resp.readline()
        except TimeoutError as exc:          # socket.timeout and ssl's "The read operation timed out" are TimeoutError
            waited = clock() - started
            if bounded_by_wall:
                raise ModelStreamDeadline(
                    f'model stream reached {where} ({wall:.0f} s) after {waited:.0f} s while the model was still '
                    f'answering; the last read had {budget:.1f} s, less than the {idle_seconds} s idle timeout, so this '
                    'is not a provider timeout', build_stop=build_stop) from exc
            silence = f'{budget:g} s (the idle timeout)' if budget is not None else 'the socket timeout'
            raise ModelGatewayError(f'model stream sent nothing for {silence} after {waited:.0f} s of streaming: '
                                    f'{exc}') from exc
        if not raw:
            break
        if on_progress is not None:
            on_progress()                  # a byte arrived (a ping too): the model is still answering
        line = raw.decode('utf-8').rstrip('\r\n')
        if not line.startswith('data:'):
            continue                       # `event:` names repeat the data's own type; blank lines end an event
        event = json.loads(line[5:].strip())
        kind = event.get('type') if isinstance(event, dict) else None
        if kind == 'message_start':
            message = event.get('message') or {}
            doc.update({k: message[k] for k in ('id', 'model') if message.get(k)})
            doc['usage'].update(message.get('usage') or {})
        elif kind == 'content_block_start':
            block = dict(event.get('content_block') or {})
            blocks[event.get('index')] = block
            doc['content'].append(block)
        elif kind == 'content_block_delta':
            delta = event.get('delta') or {}
            block = blocks.get(event.get('index'))
            if block is None:
                raise ModelGatewayError('model stream sent a delta for a block it never opened')
            if delta.get('type') == 'text_delta':
                block['text'] = block.get('text', '') + str(delta.get('text', ''))
        elif kind == 'message_delta':
            doc['stop_reason'] = (event.get('delta') or {}).get('stop_reason', doc.get('stop_reason'))
            doc['usage'].update(event.get('usage') or {})
        elif kind == 'message_stop':
            stopped = True
            break
        elif kind == 'error':
            err = event.get('error') or {}
            message = f"model stream error: {err.get('type')}: {str(err.get('message', ''))[:300]}"
            status = _STREAM_ERROR_STATUS.get(err.get('type'))
            # after HTTP 200: the request was served, so the error says so (the reservation is kept, never released)
            raise ModelHTTPError(message, status=status, served=True) if status else ModelGatewayError(message)
    if not stopped:
        raise ModelGatewayError('model stream ended before message_stop (the answer is incomplete)')
    return doc
# Models whose default is adaptive thinking and whose documented "thinking off" is between_tools ("disabled" is a 400).
ANTHROPIC_NO_UPFRONT_THINKING = frozenset({'claude-sonnet-5-5'})
# `output_config.effort` (the only documented lever for adaptive thinking that can not be turned off): the levels the
# Messages API takes, and the models this gateway may send it to. A model outside the set is never sent an effort:
# Sonnet 5.5 is held on thinking between_tools above, and an effort there would change what that route does.
ANTHROPIC_EFFORT_LEVELS = ('low', 'medium', 'high', 'xhigh', 'max')
# On Opus 5.6 and Sonnet 5.6 thinking can not be turned off at all: "disabled", "between_tools" and budget_tokens are a 400,
# so they are never in ANTHROPIC_NO_UPFRONT_THINKING and effort is their only lever.
ANTHROPIC_EFFORT_MODELS = frozenset({'claude-opus-5-5', 'claude-fable-5-2', 'claude-opus-5-6', 'claude-sonnet-5-6'})
# An answer that is ALL thinking (stop_reason=max_tokens, no text: ModelOutputExhausted) is retried once at this effort,
# the one documented lever that makes adaptive thinking spend less. Only for a model that takes an effort.
EXHAUSTED_RETRY_EFFORT = 'low'


def validate_effort(effort, *, api_style: str, model: str) -> None:
    """Raise unless `effort` is a known level AND the model takes it. No silent default and no silent drop."""
    if effort not in ANTHROPIC_EFFORT_LEVELS:
        raise ValueError(f'effort must be one of {list(ANTHROPIC_EFFORT_LEVELS)}, not {effort!r}')
    if api_style != 'anthropic' or str(model) not in ANTHROPIC_EFFORT_MODELS:
        raise ValueError(f'effort is not supported for {model!r} (api {api_style}); '
                         f'supported: {sorted(ANTHROPIC_EFFORT_MODELS)}')


ANTHROPIC_JSON_ONLY_RULE = ('\n\nOUTPUT FORMAT (mandatory): your whole reply is ONE JSON object in the requested schema. '
                            'The first character of the reply is { and the last is }. No explanation, summary, '
                            'heading or markdown before or after it; put any notes inside the JSON fields the schema has. '
                            'Every file "content" is the exact file text: keep every newline (\\n) and every leading space of '
                            'indentation -- never flatten, minify or abbreviate code.')


def quota_exhausted(exc) -> bool:
    """HTTP answer meaning this route cannot serve the rest of the build:
    a spent quota (Gemini/OpenAI "exceeded your current quota", insufficient
    balance) or a rejected key. Retrying it within seconds is pointless
    (bld_ccd38bd0, 2026-10-08: ten 429 quota answers in a row)."""
    status = getattr(exc, 'status', None)
    if status in (401, 402, 403):
        return True
    text = str(exc).lower()
    if status == 400:
        # Anthropic answers an empty prepaid balance with HTTP 400 (model probe 2026-10-08).
        return 'credit balance' in text
    if status != 429:
        return False
    return any(k in text for k in ('quota', 'billing', 'insufficient', 'credit balance', 'resource_exhausted'))


def provider_quota_depleted(exc) -> bool:
    """Provider explicitly reported exhausted quota/credits, not generic 401 or rate-limit.

    A quota signal is not a verified account balance; only the provider's own
    billing API can provide that. For 148AI user-facing notices, do not infer
    that invalid credentials or a transient throttle mean money ran out.
    """
    status = getattr(exc, 'status', None)
    message = str(exc).lower()
    if status == 402:
        return True
    signals = ('credit balance', 'insufficient_quota', 'insufficient quota',
               'exceeded your current quota', 'quota exhausted', 'quota exceeded',
               'no credits remaining', 'out of credits', 'billing hard limit',
               'resource_exhausted')
    return status in (400, 403, 429) and any(s in message for s in signals)


# Prompt caching (2026-12-01). Production, 14 days to 2026-12-01 (task_attempts, read only): 182 repair calls to
# claude-sonnet-5-5 carried 17,919 input tokens on average and 0 cached tokens, and were the largest cost line of the
# builds ($7.09 of about $15.4). A repair round is up to ten calls that repeat the same system prompt, spec and
# failures and add one step each, so most of every prompt was sent, and paid for in full, again and again.
#   OMNI_PROMPT_CACHE = off | on     (default off; any other value raises)
# With `on`, a native Anthropic request whose caller gave `cache_breaks` sends the user text as blocks cut at those
# offsets, with a cache breakpoint on the first block and on the last block before the tail (cache_blocks). The text
# the model reads is the same characters in the same order. Off, the request is byte-identical to before. The flag is
# off by default because the request shape was not run against the live API from here (no paid call was made).
PROMPT_CACHE_FLAG = 'OMNI_PROMPT_CACHE'
PROMPT_CACHE_MODES = ('off', 'on')
CACHE_CONTROL = {'type': 'ephemeral'}       # the 5-minute cache; a write is billed at 1.25 x input, a read at <= 0.1 x
MAX_CACHE_BLOCKS = 16                       # Anthropic finds an earlier entry at most 20 blocks back from a breakpoint


def prompt_cache_on() -> bool:
    """The validated OMNI_PROMPT_CACHE; an unknown value raises, never read as off or on."""
    import os
    mode = (os.getenv(PROMPT_CACHE_FLAG) or 'off').strip().lower()
    if mode not in PROMPT_CACHE_MODES:
        raise ValueError(f'{PROMPT_CACHE_FLAG} must be one of {list(PROMPT_CACHE_MODES)}, not {mode!r}')
    return mode == 'on'


def cache_blocks(user: str, cache_breaks) -> list[dict]:
    """The user text as Anthropic text blocks cut at `cache_breaks` (strictly increasing character offsets inside the
    text). Joined, the blocks are exactly `user`. The caller's contract: the text before the FIRST break is the same
    for every call of the build's task (the spec), the text before the LAST break is the same at the start of the
    caller's next call (the conversation so far), and the breaks between them are where earlier calls ended, so the
    entry an earlier call wrote sits on a block boundary of this one. Breakpoints go on the first block and on the last
    block before the tail: two of the four the API allows. Offsets that are not strictly increasing inside the text
    raise; more than MAX_CACHE_BLOCKS breaks keep the first and the newest (the oldest inner boundaries are merged)."""
    breaks = [int(b) for b in cache_breaks]
    if not breaks or any(b <= 0 or b >= len(user) for b in breaks) or any(b <= a for a, b in zip(breaks, breaks[1:])):
        raise ValueError(f'cache_breaks must be strictly increasing offsets inside the text, not {breaks[:8]}')
    if len(breaks) > MAX_CACHE_BLOCKS:
        breaks = [breaks[0], *breaks[-(MAX_CACHE_BLOCKS - 1):]]
    blocks, start = [], 0
    for end in breaks:
        blocks.append({'type': 'text', 'text': user[start:end]})
        start = end
    blocks[0]['cache_control'] = dict(CACHE_CONTROL)
    blocks[-1]['cache_control'] = dict(CACHE_CONTROL)
    blocks.append({'type': 'text', 'text': user[start:]})
    return blocks


class ProviderQuotaUnavailable(ModelGatewayError):
    """Provider(s) reported quota/credit exhaustion and no fallback succeeded."""
    def __init__(self, providers):
        names = tuple(sorted(set(str(p)[:64] for p in providers if p)))
        self.providers = names
        super().__init__('AI provider quota/credits unavailable: ' + ', '.join(names) +
                         '; no eligible model fallback completed')


@dataclass(frozen=True)
class ModelEndpoint:
    name: str
    base_url: str
    model: str
    api_key: str | None = None
    timeout_seconds: float = 120.0
    external: bool = False
    # Request dialect: 'openai' (chat/completions with max_tokens + temperature),
    # 'openai_reasoning' (chat/completions; GPT-6-class models reject max_tokens
    # and a non-default temperature, so max_completion_tokens and no temperature),
    # 'anthropic' (native Messages API; Anthropic documents its OpenAI layer as
    # not intended for production, and Sonnet 5.5 rejects a non-default temperature).
    api_style: str = 'openai'
    # Extra top-level request fields from the catalog (e.g. reasoning effort),
    # as a tuple of (key, json-text) pairs so the endpoint stays hashable.
    extra_body: tuple = ()
    # Review of #645 (S3): call with `stream: true` (Anthropic Messages only; ANTHROPIC_STREAM_WALL_SECONDS).
    stream: bool = False
    # output_config.effort for this endpoint (stage_routing sets it for the owner's codegen stage); None = not sent.
    effort: str | None = None

    def __post_init__(self):
        if not self.name or not self.base_url or not self.model:
            raise ValueError('name, base_url and model are required')
        if self.effort is not None:
            validate_effort(self.effort, api_style=self.api_style, model=self.model)
        if not isinstance(self.stream, bool) or (self.stream and self.api_style != 'anthropic'):
            raise ValueError('stream must be true or false, and true only for the anthropic api style')
        if self.api_style not in API_STYLES:
            raise ValueError(f'api_style must be one of {sorted(API_STYLES)}')
        if self.timeout_seconds <= 0:
            raise ValueError('timeout_seconds must be positive')
        if self.external and not self.api_key:
            raise ValueError('external endpoint requires api_key')

def _sum_usage(first, more):
    """One usage for a call that took several requests (a cut answer and its continuations), so a caller that reads only
    `last_usage` still meters all of them. Tokens and cost add up; an unreported part makes that total None (unknown),
    never a silent zero."""
    if first is None or more is None:
        return first if more is None else more
    import dataclasses

    def add(a, b):
        return None if a is None or b is None else a + b
    return dataclasses.replace(
        first, input_tokens=add(first.input_tokens, more.input_tokens),
        output_tokens=add(first.output_tokens, more.output_tokens),
        cached_tokens=add(first.cached_tokens, more.cached_tokens),
        provider_reported_cost_usd=add(first.provider_reported_cost_usd, more.provider_reported_cost_usd),
        usage_reported=bool(first.usage_reported and more.usage_reported))


class OpenAICompatibleGateway:
    def __init__(self, endpoint: ModelEndpoint, *, urlopen: Callable[..., Any] | None = None):
        self.endpoint = endpoint
        self._urlopen = urlopen or request.urlopen
        # Review of #645 (S2): seconds before the build's hard stop (BuildControl.time_left), set by the router; a streaming
        # call never outlives it (the queue's job timeout must never be what ends a build).
        self.build_time_left: Callable[[], float] | None = None
        # The owner 2026-12-12: called on every line the stream delivers (a ping included), so his staged build's
        # progress window (BuildControl.progress) sees a model that is still answering. Set by the router.
        self.on_stream_progress: Callable[[], None] | None = None
        # M5 Task 8: provider-reported usage of the most recent call (None until a
        # response body is received). Captured before content validation, because
        # a call that returns an unusable body is still a billed call.
        self.last_usage = None
        # Exact model/version string the provider says it served, if reported.
        self.last_response_model = None
        self.last_idempotency_key = None

    accepts_cache_breaks = True

    def _request_once(self, *, system: str, user: str, temperature: float = 0.1,
                      max_tokens: int = 4096, idempotency_key: str | None = None, images: tuple = (),
                      output_schema: dict | None = None, so_far: str | None = None,
                      cache_breaks: tuple = (), effort_override: str | None = None) -> str:
        """ONE provider request. `so_far` = the answer already received: the request then carries it as the assistant's
        turn plus the continue instruction (output_continuation.CONTINUE_USER) -- a continuation of a cut answer.
        `effort_override`: the retry of an answer that was all thinking (complete(), EXHAUSTED_RETRY_EFFORT)."""
        if not 0 <= temperature <= 2:
            raise ValueError('temperature out of range')
        if max_tokens < 1:
            raise ValueError('max_tokens must be positive')
        style = self.endpoint.api_style
        turns = [] if not so_far else [{'role': 'assistant', 'content': so_far},
                                       {'role': 'user', 'content': _OC.CONTINUE_USER}]
        headers = {'Content-Type': 'application/json', 'User-Agent': '148AI-model-gateway/1.0'}
        # G5: one stable key per *logical* call. A retry after a lost response
        # reuses the key, so a provider that honours it bills once. Providers
        # that ignore the header are unaffected; the key is still kept so a
        # double charge is provable from the provider's own bill.
        if idempotency_key and str(idempotency_key).strip():
            headers['Idempotency-Key'] = str(idempotency_key).strip()[:255]
        if style == 'anthropic':
            # Prompt caching: only with the flag on AND breaks from the caller; otherwise the request is as it was. The
            # other styles never read `cache_breaks`: OpenAI and Gemini cache a repeated prefix by themselves.
            text_blocks = cache_blocks(user, cache_breaks) if cache_breaks and prompt_cache_on() else None
            content = (text_blocks or user) if not images else [
                *({'type': 'image', 'source': {'type': 'base64', 'media_type': _image_mime(img),
                                               'data': _b64(img)}} for img in images),
                *(text_blocks or [{'type': 'text', 'text': user}])]
            body = {'model': self.endpoint.model, 'system': system,
                    'messages': [{'role': 'user', 'content': content}, *turns], 'max_tokens': max_tokens}
            url = self.endpoint.base_url.rstrip('/') + '/messages'
            if self.endpoint.api_key:
                headers['x-api-key'] = self.endpoint.api_key
            headers['anthropic-version'] = ANTHROPIC_VERSION
            if self.endpoint.stream:
                body['stream'] = True
                _LOG.info('MODEL_STREAM model=%s max_tokens=%s idle_timeout_s=%s wall_s=%s', self.endpoint.model,
                          max_tokens, self.endpoint.timeout_seconds, stream_wall_seconds(self.build_time_left))
            if output_schema is not None and not so_far:
                # Repair JSON (production, 14 days to 2026-11-22): 99 of 310 Sonnet repair answers were rejected, every
                # one for prose before the JSON ("I need to see the project config..."), although the system prompt
                # forbids it. A grammar is the API's guarantee, not a request: the answer is decoded against the schema.
                body['output_config'] = {'format': {'type': 'json_schema', 'schema': output_schema}}
        else:
            body = {
                'model': self.endpoint.model,
                'messages': [
                    {'role': 'system', 'content': system},
                    {'role': 'user', 'content': user if not images else [
                        {'type': 'text', 'text': user},
                        *({'type': 'image_url', 'image_url': {'url': f'data:{_image_mime(img)};base64,' + _b64(img)}}
                          for img in images)]},
                    *turns,
                ],
            }
            if style == 'openai_reasoning':
                body['max_completion_tokens'] = max_tokens
            else:
                body['temperature'] = temperature
                body['max_tokens'] = max_tokens
            url = self.endpoint.base_url.rstrip('/') + '/chat/completions'
            # Some providers sit behind bot filters that reject the default
            # Python-urllib agent; identify the platform explicitly.
            if self.endpoint.api_key:
                headers['Authorization'] = f'Bearer {self.endpoint.api_key}'
        for key, raw in self.endpoint.extra_body:
            body.setdefault(key, json.loads(raw))
        if style == 'anthropic' and str(self.endpoint.model) in ANTHROPIC_NO_UPFRONT_THINKING:
            # Founder build bld_ca727ba7 (2026-11-08): with the default adaptive thinking at high effort Sonnet 5.5
            # spent the whole 16,384-token cap thinking and returned no text. Holds even when the deployed catalog
            # (OMNI_MODEL_CATALOG_JSON) predates the catalog's extra_body.
            body.setdefault('thinking', {'type': 'between_tools'})
        if self.endpoint.effort is not None:
            # merged into output_config, never replacing it: the JSON-schema format (repair) keeps its place beside effort
            body['output_config'] = {**(body.get('output_config') or {}), 'effort': self.endpoint.effort}
        if effort_override is not None:
            body['output_config'] = {**(body.get('output_config') or {}), 'effort': effort_override}
        req = request.Request(url, data=json.dumps(body).encode('utf-8'), headers=headers, method='POST')
        self.last_usage = None
        self.last_finish_reason = None
        self.last_idempotency_key = headers.get('Idempotency-Key')
        try:
            with self._urlopen(req, timeout=self.endpoint.timeout_seconds) as resp:
                response_headers = getattr(resp, 'headers', None)
                if body.get('stream') is True:
                    try:
                        sock = _socket_of(resp)
                        wall = stream_wall_seconds(self.build_time_left)
                        payload = _read_anthropic_stream(
                            resp, wall_seconds=wall, idle_seconds=self.endpoint.timeout_seconds,
                            on_read_budget=None if sock is None else sock.settimeout,
                            # the bound is the build's stop time when that comes before the stream's own bound
                            build_stop=self.build_time_left is not None and wall < ANTHROPIC_STREAM_WALL_SECONDS,
                            on_progress=self.on_stream_progress)
                    except Exception as stream_exc:
                        # Review of #645 (S1): HTTP 200 was answered, so whatever fails from here (an error event, a cut
                        # stream, the wall bound, a dropped socket) failed AFTER the provider accepted the request: output
                        # may be billed. The router reads this and records the attempt as possibly spent.
                        if getattr(stream_exc, 'served', None) is None:     # an explicit served=False is kept
                            stream_exc.served = True
                        raise
                else:
                    payload = json.loads(resp.read().decode('utf-8'))
        except error.HTTPError as exc:
            raise ModelHTTPError(f'model request failed: HTTP {exc.code}: {_http_error_detail(exc)}',
                                 status=exc.code, retry_after_seconds=_retry_after(exc)) from exc
        except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ModelGatewayError(f'model request failed: {exc}') from exc
        served = payload.get('model') if isinstance(payload, dict) else None
        self.last_response_model = served.strip()[:200] if isinstance(served, str) and served.strip() else None
        self.last_usage = parse_openai_compatible_usage(
            payload, response_headers, provider=self.endpoint.name, model=self.endpoint.model,
            external=self.endpoint.external,
        )
        if style == 'anthropic':
            blocks = payload.get('content') if isinstance(payload, dict) else None
            if not isinstance(blocks, list):
                raise ModelGatewayError('invalid model response shape')
            # Adaptive thinking may put thinking blocks first; only text is the answer.
            content = ''.join(b.get('text', '') for b in blocks
                              if isinstance(b, dict) and b.get('type') == 'text')
            if payload.get('stop_reason') == 'refusal':
                # Review of #645 (B-1): a refusal can come after part of the answer was streamed. The partial text is
                # not an answer; it fails as the non-streaming refusal does. last_usage is already set: it is metered.
                raise ModelGatewayError(f"model refused (stop_reason=refusal) after {len(content)} characters; "
                                        "the partial answer is not used")
            if payload.get('stop_reason') == 'schema_enforcement_failed':
                # Before the text is looked at: cut JSON here would otherwise read as "unfinished" and be sent to be
                # continued, and the stitched answer used. last_usage is already set: it is metered.
                raise ModelSchemaEnforcementFailed('the answer did not match the requested JSON schema '
                                                   f'(stop_reason=schema_enforcement_failed) after {len(content)} characters; '
                                                   'it is discarded')
            if not content.strip():
                message = f"empty model response (stop_reason={payload.get('stop_reason')})"
                raise (ModelOutputExhausted if payload.get('stop_reason') == 'max_tokens' else ModelGatewayError)(message)
            self.last_finish_reason = payload.get('stop_reason')
            return content
        # bld_78e26994 (2026-10-08): gemini-3.8-flash answered after 71 s with
        # "invalid model response shape" and nothing else; say why (finish
        # reason, which keys came back) so the cause is visible in evidence.
        choice = None
        try:
            choice = payload['choices'][0]
            content = choice['message']['content']
        except (KeyError, IndexError, TypeError) as exc:
            finish = choice.get('finish_reason') if isinstance(choice, dict) else None
            keys = sorted(payload)[:8] if isinstance(payload, dict) else type(payload).__name__
            raise ModelGatewayError(f'invalid model response shape (finish_reason={finish}, keys={keys})') from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelGatewayError(f"empty model response (finish_reason={choice.get('finish_reason')})")
        self.last_finish_reason = choice.get('finish_reason')
        return content

    last_finish_reason = None
    last_continuations = 0
    # None: output_continuation.max_continuations() (8 unless configured). A caller with a fixed, owner-approved cost
    # sets its own bound; 0 = never continue, a cut answer is returned cut and logged MODEL_OUTPUT_TRUNCATED_FINAL
    # (review of #639, F3: the vision probe documents "2 calls per model").
    continuation_bound: int | None = None
    # Set by the routed gateway: authorizes and records each continuation request (routed_gateway._ContinuationLedger).
    continuation_ledger = None
    _expect_json = False

    def _continuation_bound(self) -> int:
        bound = self.continuation_bound
        if bound is None:
            return _OC.max_continuations()
        if isinstance(bound, bool) or not isinstance(bound, int) or bound < 0:
            raise ValueError(f'continuation_bound must be None or an integer >= 0, got {bound!r}')
        return bound

    def complete(self, *, system: str, user: str, temperature: float = 0.1,
                 max_tokens: int = 4096, idempotency_key: str | None = None, images: tuple = (),
                 output_schema: dict | None = None, cache_breaks: tuple = ()) -> str:
        """The whole answer. An answer cut at the output limit (finish_reason length / max_tokens, or a JSON document
        left open) is CONTINUED with further requests, at most output_continuation.max_continuations() of them, and
        returned whole (owner order 2026-11-29: no output limit stops an agent). Each continuation is its own provider
        request: with a continuation_ledger (the router's) it is authorized against the build budget and written to the
        attempt ledger; without one its usage is added into last_usage so no cost goes unmeasured."""
        kw = dict(system=system, user=user, temperature=temperature, max_tokens=max_tokens, images=images,
                  output_schema=output_schema, cache_breaks=cache_breaks)
        bound = self._continuation_bound()          # a bad bound raises before any paid request
        exhausted = None
        try:
            text = self._request_once(idempotency_key=idempotency_key, **kw)
        except ModelOutputExhausted as exc:
            # The whole allowance went to thinking: there is no text to continue from, so the only recovery is the
            # same request again with less thinking, as continuation #1 (same bound, same budget authorization, same
            # ledger). Nothing to retry with (bound 0, a model that takes no effort, already at that effort): as before.
            if bound < 1 or self.endpoint.api_style != 'anthropic' or str(self.endpoint.model) not in ANTHROPIC_EFFORT_MODELS \
                    or self.endpoint.effort == EXHAUSTED_RETRY_EFFORT:
                raise
            exhausted, text = exc, ''
            self.last_finish_reason = 'max_tokens'
        first_usage, reason = self.last_usage, self.last_finish_reason
        self.last_continuations = 0
        model, why = self.endpoint.model, ''
        total_usage = first_usage
        while True:
            cut = _OC.is_truncated_reason(reason) or (self._expect_json and _OC.json_is_unfinished(text))
            if not cut:
                break
            n = self.last_continuations + 1
            if n > bound:
                why = f'the continuation bound of {bound} is spent'
                break
            ticket = None
            try:
                if self.continuation_ledger is not None:
                    ticket = self.continuation_ledger.begin(
                        n, system=system, user=user, so_far=text, max_tokens=max_tokens, images=images,
                        # what is actually sent is what the attempt row records (the endpoint's own effort may differ)
                        **({'effort': EXHAUSTED_RETRY_EFFORT} if not text else {}))
            except _OC.ContinuationRefused as refusal:
                why = f'continuation {n} refused: {refusal}'
                break
            except BaseException:
                # Review of #639 (F1): a stop or deadline raised by the router's hook. last_usage still held the previous
                # continuation's usage, which end() had already recorded; the router then recorded it a second time and
                # the original request's usage was lost. It is the original request's usage again, as on return.
                self.last_usage = first_usage if self.continuation_ledger is not None else total_usage
                self.last_finish_reason = reason
                raise
            _OC.log_continued(model, n, bound, len(text), reason)
            started = time.monotonic()
            try:
                more = self._request_once(
                    idempotency_key=(f'{idempotency_key}:cont{n}' if idempotency_key else None), so_far=text,
                    **({'effort_override': EXHAUSTED_RETRY_EFFORT} if not text else {}), **kw)
            except Exception as exc:
                if ticket is not None:
                    self.continuation_ledger.end(ticket, self.last_usage, self.last_finish_reason,
                                                 time.monotonic() - started, exc)
                why = f'continuation {n} failed: {type(exc).__name__}: {str(exc)[:200]}'
                reason = self.last_finish_reason
                break
            self.last_continuations = n
            text = _OC.stitch(text, more)
            reason = self.last_finish_reason
            if ticket is not None:
                self.continuation_ledger.end(ticket, self.last_usage, reason, time.monotonic() - started, None)
            else:
                total_usage = _sum_usage(total_usage, self.last_usage)
        if why:
            _OC.log_truncated_final(model, self.last_continuations, bound, len(text), reason, why)
        self.last_usage = first_usage if self.continuation_ledger is not None else total_usage
        self.last_finish_reason = reason
        if exhausted is not None and not text:
            # the low-effort retry did not give text either (or was refused): the failure stays loud and keeps its type,
            # so the router moves to the next route and the build says model_output_exhausted
            raise ModelOutputExhausted(f'{exhausted} (retry at effort {EXHAUSTED_RETRY_EFFORT} gave no text: {why})') from exhausted
        return text

    def complete_json(self, *, system: str, user: str, max_tokens: int = 4096, images: tuple = (),
                      schema: dict | None = None, cache_breaks: tuple = ()) -> dict:
        """`schema`: the answer's JSON Schema. The native Anthropic API enforces it (structured outputs); other styles
        ignore it and the answer is checked by parse_model_json as before. `cache_breaks`: see cache_blocks."""
        extra = {'cache_breaks': tuple(cache_breaks)} if cache_breaks else {}
        if self.endpoint.api_style == 'anthropic':
            if schema is not None:
                extra['output_schema'] = schema
            # Founder build bld_ca727ba7 (2026-11-08): the Sonnet repair answer opened with "The six setup errors came
            # from ..." and T3 rejects leading prose. Prefill is a 400 on Claude 4.6+ and generic structured outputs
            # cannot express an open object, so the rule is stated where the model weighs it most: last in system.
            system = (system or '') + ANTHROPIC_JSON_ONLY_RULE
        self._expect_json = True
        try:
            raw = self.complete(system=system, user=user, temperature=0, max_tokens=max_tokens,
                                **({'images': tuple(images)} if images else {}), **extra)
        finally:
            self._expect_json = False
        self.last_raw_response = raw                       # T3: the raw answer is kept, accepted or not
        obj, diag = parse_model_json(raw)
        diag['finish_reason'] = getattr(self, 'last_finish_reason', None)
        self.last_json_diagnostic = diag
        if obj is None:
            # Paid builds bld_2e55113c (2026-10-09): name the reason in the evidence.
            from .evidence_export import redact as _export_redact   # the excerpt lands in route events / attempt rows
            from .secret_redaction import redact as _layer_redact
            _redact = lambda t: _export_redact(_layer_redact(t))  # noqa: E731
            raise ModelJSONRejected(f"model did not return valid JSON ({diag['reason']}; "
                                    f"finish_reason={diag['finish_reason']}; starts {_redact(diag['starts'])!r}). "
                                    'Return one JSON object only, using the requested schema. '
                                    'Do not add text before the JSON. Preserve the requested content language.',
                                    raw=raw, diagnostic=diag)
        if not isinstance(obj, dict):
            diag.update(verdict='rejected', reason='JSON root must be an object')
            raise ModelJSONRejected('model JSON root must be object', raw=raw, diagnostic=diag)
        return obj

    last_raw_response = None
    last_json_diagnostic = None


_FENCE_OPEN = re.compile(r'\A```(?:json|JSON)?[ \t]*\n')
_FENCE_CLOSE = re.compile(r'\n[ \t]*```[ \t]*\Z')


def strip_envelope(raw: str) -> tuple[str, str]:
    """(text, envelope). The ONLY deterministic cleanup (T3): surrounding whitespace / BOM, and one complete markdown
    code fence (```json ... ``` or ``` ... ```) around the whole answer. Anything else is left as it is."""
    text = (raw or '').lstrip('\ufeff').strip()
    if _FENCE_OPEN.match(text) and _FENCE_CLOSE.search(text):
        inner = _FENCE_CLOSE.sub('', _FENCE_OPEN.sub('', text, count=1), count=1)
        return inner.strip(), 'markdown_fence'
    return text, 'none'


def parse_model_json(raw: str) -> tuple[object | None, dict]:
    """Decode a JSON value at the start of the known envelope; classify its tail.

    Leading prose (including "Here is the JSON:" / "הנה ה-JSON:") is rejected:
    searching for braces inside arbitrary prose can adopt an unrelated example.
    Tail prose follows an already decoded value and remains accepted by #131.
    Classification uses JSON syntax, never an alphabet or a natural-language allowlist.
    """
    text, envelope = strip_envelope(raw)
    diag = {'raw_chars': len(raw or ''), 'envelope': envelope, 'repairs': [],
            'leading_chars': 0, 'trailing_chars': 0, 'starts': text[:60],
            'verdict': 'rejected', 'reason': '', 'source_span': None, 'tail_class': 'benign'}
    obj, exc = _parse_json_object(text, diag)
    if exc is None:
        if obj is None or obj == {}:
            diag['reason'] = 'empty JSON value is not a successful answer'
            return None, diag
        start = (raw or '').find(text)
        if start < 0: start = 0
        local_span = diag.pop('_local_span')
        diag['source_span'] = [start + local_span[0], start + local_span[1]]
        diag['verdict'] = 'accepted'
        return obj, diag
    diag['reason'] = f'{exc.msg} at char {exc.pos} of {len(text)}'
    diag['error_pos'] = (raw or '').find(text) + exc.pos
    if envelope == 'none' and text.startswith(chr(96)*3):
        diag['reason'] = 'a markdown fence that does not close at the end of the answer (content after it, or truncated)'
    return None, diag

def _parse_json_object(text: str, diag: dict | None = None):
    diag = {} if diag is None else diag
    lead = len(text) - len(text.lstrip())
    body = text.lstrip()
    if not body or body[0] not in '{[':
        brace = body.find('{')
        diag['leading_chars'] = brace if brace > 0 else len(body)
        return None, json.JSONDecodeError('content before the JSON value (not a known envelope)', text, lead)
    first = None
    for candidate, repair in _json_candidates(body):
        for strict in (True, False):
            try: obj, end = json.JSONDecoder(strict=strict).raw_decode(candidate)
            except json.JSONDecodeError as exc:
                first = first or exc
                continue
            if len(candidate) != len(body):
                # Map the raw_decode end back to the original (unrepaired) text.
                # The only length-changing repair inserts a backslash at known
                # positions. Never confuse a repaired-string offset with source.
                inserts = [m.start() + len(m.group(1)) for m in _BAD_ESCAPE.finditer(body)]
                raw_end = end
                for pos in inserts:
                    if pos < raw_end:
                        raw_end -= 1
                if raw_end < 0 or raw_end > len(body):
                    return None, json.JSONDecodeError('invalid repaired JSON span', text, lead)
            else:
                raw_end = end
            rest = body[raw_end:]
            tail = rest.strip()
            diag['trailing_chars'] = len(tail)
            diag['trailing_starts'] = tail[:80]
            diag['tail'] = rest
            diag['repairs'] = [r for r in (repair, None if strict else 'raw_control_characters') if r]
            diag['_local_span'] = (lead, lead + raw_end)
            # Preserve the suffix as UTF-8 evidence, except credentials: Base64
            # is reversible and must never be used to bypass secret redaction.
            import base64
            from .evidence_export import redact as export_redact
            from .secret_redaction import redact as layer_redact
            safe_rest = export_redact(layer_redact(rest))
            diag['tail_raw_utf8_b64'] = base64.b64encode(safe_rest.encode('utf-8')).decode('ascii')
            diag['tail_raw_redacted'] = safe_rest != rest
            diag['tail_start'] = lead + raw_end
            if not tail or re.fullmatch(r'[,}\]\s]+', tail):
                diag['tail_class'] = 'benign'
                return obj, None
            if tail[0] in '{[':
                try: second, second_end = json.JSONDecoder().raw_decode(tail)
                except json.JSONDecodeError as exc:
                    diag['tail_class'] = 'malformed'
                    return None, json.JSONDecodeError('malformed trailing JSON', text, lead+end+len(rest)-len(rest.lstrip())+exc.pos)
                if tail[second_end:].strip():
                    diag['tail_class'] = 'malformed'
                    return None, json.JSONDecodeError('extra trailing JSON data', text, lead+end+len(rest)-len(rest.lstrip())+second_end)
                if second != obj:
                    diag['tail_class'] = 'conflict'
                    return None, json.JSONDecodeError('conflicting second JSON value', text, lead+end+len(rest)-len(rest.lstrip()))
                diag['tail_class'] = 'benign'
                return obj, None
            if tail.startswith(chr(96)*3):
                if tail == chr(96)*3:
                    diag['tail_class'] = 'benign'
                    return obj, None
                diag['tail_class'] = 'malformed'
                return None, json.JSONDecodeError('malformed trailing markdown fence', text, lead+end)
            diag['tail_class'] = 'prose'
            return obj, None
    return None, first

_BAD_ESCAPE = re.compile(r'(?<!\\)((?:\\\\)*)\\(?=[^"\\/bfnrtu])')


def _json_candidates(text: str):
    """(candidate, repair). The text itself, then the same with invalid backslash escapes doubled. A backslash before
    any other character is invalid JSON; models write them for regexes/paths in code ("\\d+"). Doubling only those
    cannot change the meaning of valid JSON and recovers the literal the model wrote. No extraction of a {...} out of
    surrounding text (T3)."""
    yield text, None
    fixed = _BAD_ESCAPE.sub(lambda m: m.group(1) + '\\\\', text)
    if fixed != text:
        yield fixed, 'invalid_escapes_doubled'


def idempotency_key_for(*, build_id: str, task: str, attempt: int = 0, call_index: int = 0) -> str:
    """Stable key for one logical provider call.

    Deterministic, so a retry of the same logical call reuses it (provider can
    dedupe); distinct per attempt and call index, so two *different* calls
    never collapse into one.
    """
    raw = f'{build_id}\x00{task}\x00{attempt}\x00{call_index}'
    return 'g5-' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:40]
