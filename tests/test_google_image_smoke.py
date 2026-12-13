"""scripts/google_image_smoke.py: the real GoogleImageProvider runs; only the HTTP transport (urlopen) is doubled."""
import base64
import io
import json
import pathlib
import struct
import sys
import zlib
from urllib import error

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import google_image_smoke as smoke  # noqa: E402

KEY = 'AIzaSyA-fake-key-0123456789abcdefghijklmnop'
ENV = {'GEMINI_API_KEY': KEY, 'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1',
       'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336',
       'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/gemini-api/docs/pricing'}


def png(w=128, h=128):
    def chunk(t, d):
        c = struct.pack('>I', len(d)) + t + d
        return c + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    import hashlib
    raw = b''.join(b'\x00' + hashlib.sha256(bytes([r % 256])).digest() * (3 * w // 32 + 1) for r in range(h))
    raw = b''.join(raw[i * (3 * w + 1):(i + 1) * (3 * w + 1)].ljust(3 * w + 1, b'\x07') for i in range(h))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


class Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ok_body(data, mime='image/png'):
    return json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
        'mimeType': mime, 'data': base64.b64encode(data).decode()}}]}}],
        'usageMetadata': {'promptTokenCount': 9, 'candidatesTokenCount': 1290, 'totalTokenCount': 1299}}).encode()


def transport(calls, body=None, http_error=None):
    def send(req, **kw):
        calls.append(req)
        if http_error is not None:
            raise error.HTTPError(req.full_url, http_error, 'x', {}, io.BytesIO(b'{"error":"' + KEY.encode() + b'"}'))
        return Resp(body)
    return send


def run_main(env, urlopen):
    lines = []
    rc = smoke.main(env, urlopen=urlopen, out=lines.append)
    return rc, lines


def test_one_image_ok_prints_only_the_summary():
    calls = []
    rc, lines = run_main(ENV, transport(calls, ok_body(png())))
    text = '\n'.join(lines)
    assert rc == 0 and len(calls) == 1
    assert calls[0].full_url.endswith('/models/gemini-nano-banana-2.1:generateContent')
    for needle in ('model=gemini-nano-banana-2.1', 'outcome=2xx calls=1', 'type=image/png', 'size=128x128',
                   '"totalTokenCount": 1299', 'cost_usd=0.0336'):
        assert needle in text
    assert all(line.startswith('::notice title=google-image-smoke') for line in lines)
    assert KEY not in text and 'x-goog-api-key' not in text.lower() and 'base64' not in text


def test_the_key_is_never_printed_even_when_a_failure_carries_it():
    rc, lines = run_main(ENV, transport([], http_error=400))
    text = '\n'.join(lines)
    assert rc == 1 and KEY not in text and 'REFUSED' in text


def test_exactly_one_call_and_a_second_request_after_success_is_refused():
    calls = []
    inner = transport(calls, ok_body(png()))
    state = {'calls': 0, 'ok': False, 'outcome': 'none'}
    send = smoke._counting(inner, state)
    send(object())
    with pytest.raises(smoke.SmokeFailure) as exc:
        send(object())
    assert exc.value.name == 'TOO_MANY_CALLS' and len(calls) == 1


def test_non_image_bytes_are_a_named_failure():
    calls = []
    rc, lines = run_main(ENV, transport(calls, ok_body(b'<html>not an image at all</html>' * 100)))
    assert rc == 1 and len(calls) == 1
    assert lines[0].startswith('::error title=google-image-smoke::') and ('NOT_AN_IMAGE' in lines[0] or 'OUTCOME_UNKNOWN' in lines[0])


def test_tiny_image_is_rejected():
    rc, lines = run_main(ENV, transport([], ok_body(png(1, 1))))
    assert rc == 1 and 'NOT_AN_IMAGE' in lines[0]


def test_429_is_the_providers_own_bounded_backoff_then_named():
    calls = []
    import omni_prod.providers.google_image as gi
    orig = gi.GoogleImageProvider.__init__

    def fast(self, *a, **k):
        orig(self, *a, **{**k, 'sleep': lambda s: None})
    gi.GoogleImageProvider.__init__ = fast
    try:
        rc, lines = run_main(ENV, transport(calls, http_error=429))
    finally:
        gi.GoogleImageProvider.__init__ = orig
    assert rc == 1 and 'RATE_LIMITED' in lines[0]
    assert len(calls) == 4          # the provider's RATE_LIMIT_ATTEMPTS, not a loop of ours


def test_safety_block_is_a_named_refusal():
    body = json.dumps({'promptFeedback': {'blockReason': 'SAFETY'}}).encode()
    rc, lines = run_main(ENV, transport([], body))
    assert rc == 1 and 'REFUSED' in lines[0] and 'safety' in lines[0].lower()


def test_5xx_is_not_retried_and_is_outcome_unknown():
    calls = []
    rc, lines = run_main(ENV, transport(calls, http_error=503))
    assert rc == 1 and len(calls) == 1 and 'OUTCOME_UNKNOWN' in lines[0]


def test_missing_key_is_named_and_makes_no_call():
    calls = []
    rc, lines = run_main({**ENV, 'GEMINI_API_KEY': ''}, transport(calls, ok_body(png())))
    assert rc == 1 and not calls and 'MISSING_KEY' in lines[0]


def test_missing_price_is_named_and_makes_no_call():
    calls = []
    rc, lines = run_main({**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': ''}, transport(calls, ok_body(png())))
    assert rc == 1 and not calls and 'NOT_CONFIGURED' in lines[0]


def test_evidence_json_has_no_key_and_no_image_bytes(tmp_path):
    path = tmp_path / 'e.json'
    rc, _ = run_main({**ENV, 'GOOGLE_IMAGE_SMOKE_EVIDENCE': str(path)}, transport([], ok_body(png())))
    text = path.read_text()
    assert rc == 0 and KEY not in text and 'iVBOR' not in text
    assert json.loads(text)['bytes'] == len(png())


# ---- the workflow -----------------------------------------------------------------------------------------------
import yaml  # noqa: E402

WF_PATH = ROOT / '.github' / 'workflows' / 'google-image-smoke.yml'


def _wf():
    wf = yaml.safe_load(WF_PATH.read_text())
    return wf, wf.get(True, wf.get('on'))


def test_workflow_is_dispatch_only_read_only_and_main_only():
    wf, on = _wf()
    assert list(on) == ['workflow_dispatch']
    assert wf['permissions'] == {'contents': 'read'}
    job = wf['jobs']['smoke']
    assert job['if'] == "github.ref == 'refs/heads/main'"
    assert job['runs-on'] == 'ubuntu-latest' and 'self-hosted' not in WF_PATH.read_text()
    checkout = [s for s in job['steps'] if str(s.get('uses', '')).startswith('actions/checkout')][0]
    assert checkout['with']['persist-credentials'] is False


def test_workflow_hands_the_key_only_to_the_one_step_and_never_echoes_it():
    wf, _ = _wf()
    job = wf['jobs']['smoke']
    text = WF_PATH.read_text()
    assert 'env' not in job and 'env' not in wf
    holders = [s for s in job['steps'] if 'secrets.' in json.dumps(s)]
    assert len(holders) == 1 and holders[0]['run'].strip() == 'python scripts/google_image_smoke.py'
    assert holders[0]['env']['GEMINI_API_KEY'] == '${{ secrets.GEMINI_API_KEY }}'
    assert text.count('secrets.') == 1
    assert 'set -x' not in text and 'echo' not in text and 'GITHUB_ENV' not in text and 'upload-artifact' not in text
