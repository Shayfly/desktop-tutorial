#!/usr/bin/env python3
"""One-image live smoke test of the Google image provider (owner approval of the 0.0336 USD price, 2026-12-13).

It runs the REAL `omni_prod.providers.google_image.GoogleImageProvider` (submit then collect: the path the worker
uses) once, with a fixed tiny prompt, to verify the request shape and the model id that #734 left unverified.

Bounds, stated:
  * exactly ONE paid call: the provider is asked for one image (quantity 1). After the first HTTP 2xx answer any further
    request raises TOO_MANY_CALLS. The only repeat is the provider's OWN bounded 429 backoff (<= 4 tries, 60 s; a 429 is
    refused before anything is created, so it is not a paid call). No loop of ours, no retry on 5xx or timeout.
  * fail closed with a named error (`::error title=google-image-smoke::<NAME>: ...`, exit 1) on anything that is not a
    verified PNG/JPEG/WebP of the expected size.
  * prints ONLY: model id, HTTP outcome class, byte size, image type (and dimensions), usageMetadata token counts and the
    cost computed from the configured price. Never the key, a header or a response body. Nothing is saved to disk except
    the optional small JSON at GOOGLE_IMAGE_SMOKE_EVIDENCE (no key, no image bytes), redacted by secret_redaction.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
from urllib import error, request

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from omni_prod.capabilities import CapabilityRequirement  # noqa: E402
from omni_prod.providers.image_provider import MemorySubmissionJournal  # noqa: E402
from omni_prod.secret_redaction import redact  # noqa: E402

TITLE = 'google-image-smoke'
PROMPT = 'a single croissant on a plain table, photo'
DEFAULT_MODEL = 'gemini-nano-banana-2.1'
MIN_BYTES = 1024
MAX_BYTES = 16 * 1024 * 1024


class SmokeFailure(Exception):
    def __init__(self, name: str, detail: str) -> None:
        super().__init__(name + ': ' + detail)
        self.name, self.detail = name, detail


class _Journal(MemorySubmissionJournal):
    durable = True      # process-local on purpose: this run keeps nothing


class _Store:
    def __init__(self) -> None:
        self._d: dict[str, bytes] = {}

    def get_bytes(self, key):
        return self._d[key]

    def put_bytes(self, key, value):
        self._d[key] = value


def _counting(inner, state):
    """Wraps the provider's own transport: counts calls and records the HTTP outcome class; adds no HTTP of its own."""
    def send(req, **kwargs):
        if state['ok']:
            raise SmokeFailure('TOO_MANY_CALLS', 'a second request after a successful answer was refused')
        state['calls'] += 1
        try:
            response = inner(req, **kwargs)
        except error.HTTPError as exc:
            state['outcome'] = str(exc.code // 100) + 'xx'
            raise
        status = int(getattr(response, 'status', 200) or 200)
        state['outcome'] = str(status // 100) + 'xx'
        if 200 <= status < 300:
            state['ok'] = True
        return response
    return send


def _webp_dimensions(data: bytes):
    """(width, height) from a WebP header (VP8 lossy, VP8L lossless, VP8X extended), or (None, None)."""
    try:
        kind = data[12:16]
        if kind == b'VP8 ' and data[23:26] == b'\x9d\x01\x2a':
            return int.from_bytes(data[26:28], 'little') & 0x3FFF, int.from_bytes(data[28:30], 'little') & 0x3FFF
        if kind == b'VP8L' and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], 'little')
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if kind == b'VP8X' and len(data) >= 30:
            return int.from_bytes(data[24:27], 'little') + 1, int.from_bytes(data[27:30], 'little') + 1
    except IndexError:
        pass
    return None, None


def run(env, *, urlopen=None) -> dict:
    """Returns the evidence dict, or raises SmokeFailure."""
    key = str(env.get('GEMINI_API_KEY', '')).strip()
    if not key:
        raise SmokeFailure('MISSING_KEY', 'GEMINI_API_KEY is not set')
    cfg = {'GEMINI_API_KEY': key,
           'OMNI_GOOGLE_IMAGE_MODEL': str(env.get('OMNI_GOOGLE_IMAGE_MODEL') or DEFAULT_MODEL).strip(),
           'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': env.get('OMNI_GOOGLE_IMAGE_MAXIMUM_USD', ''),
           'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': env.get('OMNI_GOOGLE_IMAGE_PRICE_SOURCE', ''),
           # the explicit, in-process opt-in of THIS one smoke call; the worker's own env is not touched
           'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
    from omni_prod.providers import google_image as gi
    if gi.readiness(cfg)['status'] != 'PARTIAL':
        raise SmokeFailure('NOT_CONFIGURED', gi.readiness(cfg)['reason'])
    maximum = gi.price(cfg)
    if maximum is None:
        raise SmokeFailure('NOT_CONFIGURED', 'a positive OMNI_GOOGLE_IMAGE_MAXIMUM_USD with an https price source is required')
    if urlopen is None:
        from omni_prod.model_discovery import NoRedirect
        urlopen = request.build_opener(NoRedirect()).open
    state = {'calls': 0, 'ok': False, 'outcome': 'none'}
    provider = gi.GoogleImageProvider(cfg, journal=_Journal(), artifact_store=_Store(), urlopen=_counting(urlopen, state))
    requirement = CapabilityRequirement('smoke', 'media.image.generate', 'smoke', True, quantity=1,
                                        constraints={'prompt': PROMPT})
    try:
        handle = provider.submit(requirement, idempotency_key='google-image-smoke')
        result = provider.collect(handle)
    except SmokeFailure:
        raise
    except Exception as exc:
        from omni_prod.providers.image_provider import ProviderRateLimited
        name = ('RATE_LIMITED' if isinstance(exc, ProviderRateLimited)
                else 'OUTCOME_UNKNOWN' if type(exc).__name__ == 'CapabilityOutcomeUnknown'
                else 'REFUSED' if type(exc).__name__ == 'CapabilityProviderFailure' else 'PROVIDER_ERROR')
        raise SmokeFailure(name, redact(type(exc).__name__ + ': ' + str(exc))) from None
    if len(result.payloads) != 1:
        raise SmokeFailure('NOT_AN_IMAGE', 'expected exactly one image payload, got ' + str(len(result.payloads)))
    data = result.payloads[0].data
    from omni_prod.providers.image_provider import sniff_image
    try:
        mime, width, height = sniff_image(data)
    except ValueError:
        raise SmokeFailure('NOT_AN_IMAGE', 'the bytes are not a PNG, JPEG or WebP image') from None
    if not MIN_BYTES <= len(data) <= MAX_BYTES:
        raise SmokeFailure('NOT_AN_IMAGE', 'the image is ' + str(len(data)) + ' bytes, outside ' + str(MIN_BYTES) + '..' + str(MAX_BYTES))
    if width is None or height is None:
        width, height = _webp_dimensions(data) if mime == 'image/webp' else (None, None)
    if width is None or height is None:
        raise SmokeFailure('NOT_AN_IMAGE', 'the ' + mime + ' header carries no readable dimensions')
    if width < 64 or height < 64:
        raise SmokeFailure('NOT_AN_IMAGE', 'the image is only ' + str(width) + 'x' + str(height))
    responses = result.usage.get('responses') if isinstance(result.usage, dict) else None
    usage = responses[0] if isinstance(responses, list) and responses else {}
    if not isinstance(usage, dict):
        raise SmokeFailure('BAD_USAGE_METADATA', 'usageMetadata is a ' + type(usage).__name__ + ', not an object (an image was returned and may have been charged)')
    tokens = {k: usage.get(k) for k in ('promptTokenCount', 'candidatesTokenCount', 'totalTokenCount')
              if isinstance(usage.get(k), int)}
    return {'model': provider.model, 'http_outcome': state['outcome'], 'http_calls': state['calls'],
            'bytes': len(data), 'image_type': mime, 'width': width, 'height': height, 'usage_tokens': tokens,
            'cost_usd': str(maximum), 'price_source': provider.price_source}


def _line(title_suffix: str, text: str) -> str:
    return '::notice title=' + TITLE + title_suffix + '::' + redact(' '.join(text.split()))


def main(env=None, *, urlopen=None, out=print) -> int:
    env = os.environ if env is None else env
    try:
        ev = run(env, urlopen=urlopen)
    except SmokeFailure as exc:
        out('::error title=' + TITLE + '::' + redact(' '.join((exc.name + ': ' + exc.detail).split())))
        return 1
    out(_line('-model', 'model=' + ev['model']))
    out(_line('-http', 'outcome=' + ev['http_outcome'] + ' calls=' + str(ev['http_calls'])))
    out(_line('-image', 'type=' + ev['image_type'] + ' bytes=' + str(ev['bytes']) + ' size=' + str(ev['width']) + 'x' + str(ev['height'])))
    out(_line('-usage', 'usageMetadata=' + json.dumps(ev['usage_tokens'], sort_keys=True)))
    out(_line('-cost', 'cost_usd=' + ev['cost_usd'] + ' (configured price, not a billed amount)'))
    path = str(env.get('GOOGLE_IMAGE_SMOKE_EVIDENCE', '')).strip()
    if path:
        pathlib.Path(path).write_text(redact(json.dumps(ev, indent=1, sort_keys=True)) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
