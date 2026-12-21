"""2026-12-21, the owner's card "הדמות שלך, לפני הבנייה": "the image prompt could not be translated: ModelGatewayError".

The class name hid the real cause (`all model routes failed: <model>: <why>; ...`) and nothing was logged. These tests run the REAL
`gateway_translator`, the REAL `_routed_gateway()` (catalog routes, router, policy) and the REAL hero-preview endpoint; only the
HTTP transport (urlopen) is a fake, so no provider is contacted. They check: the real reason is logged (redacted, one line,
at most 200 characters), the owner's card gets a sentence in his language (not a class name), no image request is sent after a
failed translation, and a good translation still reaches the image provider in English."""
import io
import json
import logging
import os
import sys
from pathlib import Path
from urllib import error

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_game_hero_preview import BODY, URL, _client  # noqa: E402

CATALOG = (Path(__file__).resolve().parents[1] / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
HEBREW = {**BODY, 'description': 'ילד מחייך שמחזיק עפיפון אדום'}      # English text is used as typed and is never translated
WHY = {'refusal': 'model refused', 'empty': 'empty model response (stop_reason=max_tokens)', 'down': 'connection refused', 'http400': 'HTTP 400'}
LEAK = 'Bearer abcdef0123456789abcdef0123456789'


class _Resp(io.BytesIO):
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _transport(mode, seen):
    def urlopen(req, timeout=None):
        body = json.loads(req.data)
        seen.append((body.get('model'), body.get('max_tokens')))
        if mode == 'http400':
            raise error.HTTPError(req.full_url, 400, 'bad', {}, io.BytesIO(('{"error":"nope Authorization: ' + LEAK + '"}').encode()))
        if mode == 'down':
            raise error.URLError('connection refused')
        if mode == 'refusal':
            doc = {'content': [], 'stop_reason': 'refusal', 'usage': {}}
        elif mode == 'empty':
            doc = {'content': [{'type': 'thinking', 'thinking': 'x'}], 'stop_reason': 'max_tokens', 'usage': {}}
        else:
            doc = {'model': body.get('model'), 'content': [{'type': 'text', 'text': 'a smiling child holding a red kite'}],
                   'choices': [{'message': {'content': 'a smiling child holding a red kite'}, 'finish_reason': 'stop'}],
                   'stop_reason': 'end_turn', 'usage': {'input_tokens': 5, 'output_tokens': 5}}
        return _Resp(json.dumps(doc).encode())
    return urlopen


def _real_gateway_client(monkeypatch, mode):
    from omni_prod import investor_app as IA
    client, store, t = _client(monkeypatch)
    monkeypatch.setattr(IA, '_routed_gateway', _REAL)
    seen = []
    monkeypatch.setenv('OMNI_MODEL_CATALOG_JSON', CATALOG)
    for k, v in {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_EXTERNAL_BUDGET_USD': '0.50',
                 'OMNI_EXTERNAL_CALLS_PER_BUILD': '20'}.items():
        monkeypatch.setenv(k, v)
    for item in json.loads(CATALOG):
        monkeypatch.setenv(item['api_key_env'], 'test-placeholder-not-a-key')
    monkeypatch.setattr('urllib.request.urlopen', _transport(mode, seen))
    return client, store, t, seen


from omni_prod import investor_app as _IA  # noqa: E402
_REAL = _IA._routed_gateway                 # captured at import, before `_client` replaces it with a one-line fake


@pytest.mark.parametrize('mode', ['http400', 'down', 'refusal', 'empty'])
def test_a_failed_translation_is_logged_with_its_real_cause_and_said_in_hebrew(monkeypatch, caplog, mode):
    client, store, t, seen = _real_gateway_client(monkeypatch, mode)
    with caplog.at_level(logging.ERROR):
        r = client.post(URL, json=HEBREW)
    assert r.status_code == 422, r.text[:300]
    detail = r.json()['detail']
    assert detail['error'] == 'hero_preview_failed' and 'ModelGatewayError' in detail['message']
    assert 'שירות התרגום' in detail['messages']['he'] and set(detail['messages']) == {'he', 'en', 'ar'}
    assert 'ModelGatewayError' not in detail['messages']['he']
    lines = [rec.getMessage() for rec in caplog.records if 'IMAGE_PROMPT_TRANSLATION_FAILED' in rec.getMessage()]
    endpoint = [rec.getMessage() for rec in caplog.records if 'game hero preview: translation failed' in rec.getMessage()]
    assert len(lines) == len(endpoint) >= 2 and all(len(x.split('FAILED ', 1)[1]) <= 200 for x in lines)
    sonnet = [x for x in lines if 'claude-sonnet-5-5' in x]
    assert len(sonnet) == 1 and WHY[mode] in sonnet[0], lines                 # the real reason of the model that answers the owner's chat
    assert LEAK not in ' '.join(rec.getMessage() for rec in caplog.records) and LEAK not in r.text
    assert t.bodies == [] and store.objects == {}                       # no image request and nothing stored after a failed translation
    assert seen and all(m for m, _ in seen)                              # the real router did contact (fake) routes


def test_a_good_translation_still_reaches_the_image_provider_in_english(monkeypatch):
    client, store, t, seen = _real_gateway_client(monkeypatch, 'ok')
    r = client.post(URL, json=HEBREW)
    assert r.status_code == 200, r.text[:300]
    assert len(t.bodies) == 1 and 'smiling child' in json.dumps(t.bodies[0]) and not any('\u05d0' <= ch <= '\u05ea' for ch in json.dumps(t.bodies[0], ensure_ascii=False))


def test_the_failure_details_are_redacted_lines_of_at_most_200_characters():
    from omni_prod.image_prompt import failure_details
    (d,) = failure_details(RuntimeError('line one\nline two Authorization: ' + LEAK + ' ' + 'x' * 500))
    assert '\n' not in d and len(d) <= 200 and LEAK not in d and d.startswith('RuntimeError: line one line two')
    two = failure_details(RuntimeError('all model routes failed: a: x; b: y'))
    assert two == ('RuntimeError: a: x', 'RuntimeError: b: y')
