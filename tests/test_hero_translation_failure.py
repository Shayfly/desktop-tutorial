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
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path
from urllib import error

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_game_hero_preview import BODY, URL, _client  # noqa: E402

CATALOG = (Path(__file__).resolve().parents[1] / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
HEBREW = {**BODY, 'description': 'ילד מחייך שמחזיק עפיפון אדום'}      # English text is used as typed and is never translated
WHY = {'refusal': 'model refused', 'empty': 'empty model response (stop_reason=max_tokens)', 'down': 'connection refused', 'http400': 'HTTP 400'}
NOSPACE = 'ילדבןששבשםדניאלמחייךומחזיקעפיפוןאדום'      # 36 letters without a separator: its encoding is one unbroken run


def _hex_upper(text):
    return re.sub(r'\\u([0-9a-f]{4})', lambda m: '\\u' + m.group(1).upper(), json.dumps(text)[1:-1])


# what the customer wrote, and how a provider (or the log line) may hand it back
DESCRIBED = {
    'whitespace': 'ילד בן שש בשם דניאל\nמחייך  ומחזיק עפיפון\tאדום',
    'upper': 'ילד בשם Daniel Cohen-Levy גר ברחוב herzl street 12',
    'nfd': 'ילד בשם García Núñez גר בעיר רחוקה מאוד',
    'hex_upper': 'ילד בן שש בשם דניאל מחייך ומחזיק עפיפון',
    'hex_lower': 'ילד בן שש בשם דניאל מחייך ומחזיק עפיפון',
    'percent_upper': 'ילד בן שש בשם דניאל מחייך ומחזיק עפיפון',
    'percent_lower': 'ילד בן שש בשם דניאל מחייך ומחזיק עפיפון',
    'underscore': 'ילד בן שש בשם דניאל מחייך ומחזיק עפיפון',
    'percent_plus': 'ילד בן שש בשם דניאל מחייך ומחזיק עפיפון',
    'percent_cut': NOSPACE,
}
ECHO = {
    'whitespace': lambda t: t,                              # the log line collapses the white space, the source keeps it
    'upper': str.upper,
    'nfd': lambda t: unicodedata.normalize('NFD', t),
    'hex_upper': lambda t: _hex_upper(t),                   # a literal \\u05D9 in the provider's message
    'hex_lower': lambda t: json.dumps(t)[1:-1],
    'percent_upper': lambda t: urllib.parse.quote(t),
    'percent_lower': lambda t: urllib.parse.quote(t).lower(),
    'underscore': lambda t: t.replace(' ', '_'),
    'percent_plus': lambda t: urllib.parse.quote_plus(t),
    'percent_cut': lambda t: urllib.parse.quote(t)[:-3],      # cut in the middle of a letter, as the 200-character cut of the provider's body does
}
LEAKS = {'whitespace': ['דניאל', 'עפיפון'], 'upper': ['COHEN', 'HERZL', 'DANIEL'], 'nfd': ['GARC'],
         'hex_upper': ['05D3', '05E9'], 'hex_lower': ['05d3', '05e9'], 'percent_upper': ['%D7%93'], 'percent_lower': ['%d7%93'],
         'underscore': ['דניאל', 'עפיפון'], 'percent_plus': ['%D7%93'], 'percent_cut': ['%D7%93']}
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
        if mode == 'echo400':       # a provider whose 400 body repeats what the customer wrote, raw and JSON-escaped
            said = HEBREW['description']
            raise error.HTTPError(req.full_url, 400, 'bad', {}, io.BytesIO(json.dumps({'error': {'message': f'Input rejected: "{said}"'}}).encode()))
        if mode.startswith('echo:'):         # the customer's description echoed back in a changed form
            body = json.dumps({'error': {'message': 'Input rejected: ' + ECHO[mode[5:]](DESCRIBED[mode[5:]])}}, ensure_ascii=False)
            raise error.HTTPError(req.full_url, 400, 'bad', {}, io.BytesIO(body.encode()))
        if mode == 'echo400raw':
            raise error.HTTPError(req.full_url, 400, 'bad', {}, io.BytesIO(json.dumps({'error': {'message': f'Input rejected: "{HEBREW["description"]}"'}}, ensure_ascii=False).encode()))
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


SAID = {'he': 'שלב תרגום התיאור לא הצליח. לא חויבתם. אפשר לנסות שוב, ואם זה חוזר נבדוק את זה.',
        'en': 'The step that translates the description did not succeed. You were not charged. You can try again, and if it keeps happening we will look into it.',
        'ar': 'لم تنجح خطوة ترجمة الوصف. لم يتم خصم أي مبلغ. يمكنكم المحاولة مرة أخرى، وإذا تكرر ذلك سنفحص الأمر.'}


@pytest.mark.parametrize('mode', ['http400', 'down', 'refusal', 'empty'])
def test_a_failed_translation_is_logged_with_its_real_cause_and_said_in_hebrew(monkeypatch, caplog, mode):
    client, store, t, seen = _real_gateway_client(monkeypatch, mode)
    with caplog.at_level(logging.ERROR):
        r = client.post(URL, json=HEBREW)
    assert r.status_code == 422, r.text[:300]
    detail = r.json()['detail']
    assert detail['error'] == 'hero_preview_failed' and 'ModelGatewayError' in detail['message']
    assert detail['messages'] == SAID                                    # the whole sentence, in each language, exactly
    assert 'ModelGatewayError' not in detail['messages']['he']
    assert 'לא חויבתם' in detail['messages']['he'] and 'You were not charged' in detail['messages']['en']
    ar = detail['messages']['ar']
    assert any('\u0621' <= ch <= '\u064a' for ch in ar) and not any(ch.isascii() and ch.isalpha() for ch in ar)   # Arabic letters, no English
    for said in SAID.values():                                           # nothing here promises that trying again will help or says the service "did not answer"
        assert 'did not answer' not in said and 'לא ענה' not in said and 'בעוד רגע' not in said
    lines = [rec.getMessage() for rec in caplog.records if 'IMAGE_PROMPT_TRANSLATION_FAILED' in rec.getMessage()]
    assert len(lines) >= 2 and all(len(x.split('FAILED ', 1)[1]) <= 200 for x in lines)
    assert not [rec for rec in caplog.records if 'game hero preview: translation failed' in rec.getMessage()]    # logged ONCE, at the translation point
    sonnet = [x for x in lines if 'claude-sonnet-5-5' in x]
    assert len(sonnet) == 1 and WHY[mode] in sonnet[0], lines                 # the real reason of the model that answers the owner's chat
    assert LEAK not in ' '.join(rec.getMessage() for rec in caplog.records) and LEAK not in r.text
    assert t.bodies == [] and [k for k in store.objects if '/consent-' not in k] == []                       # no image request and nothing stored after a failed translation
    assert seen and all(m for m, _ in seen)                              # the real router did contact (fake) routes


@pytest.mark.parametrize('mode', ['echo400', 'echo400raw'])
def test_the_customers_own_words_never_reach_the_log_but_the_providers_reason_does(monkeypatch, caplog, mode):
    client, store, t, seen = _real_gateway_client(monkeypatch, mode)
    with caplog.at_level(logging.ERROR):
        r = client.post(URL, json=HEBREW)
    assert r.status_code == 422
    logged = ' '.join(rec.getMessage() for rec in caplog.records)
    said = HEBREW['description']
    assert said not in logged and said[:12] not in logged and said[-12:] not in logged
    assert json.dumps(said)[1:-1] not in logged and '\\u05d9\\u05dc\\u05d3' not in logged            # nor its JSON-escaped form
    assert '[INPUT]' in logged and 'HTTP 400' in logged and 'Input rejected' in logged and 'claude-sonnet-5-5' in logged


@pytest.mark.parametrize('variant', sorted(ECHO))
def test_the_customers_words_are_masked_however_the_provider_hands_them_back(monkeypatch, caplog, variant):
    client, store, t, seen = _real_gateway_client(monkeypatch, 'echo:' + variant)
    with caplog.at_level(logging.ERROR):
        r = client.post(URL, json={**BODY, 'description': DESCRIBED[variant]})
    assert r.status_code == 422, r.text[:200]
    logged = ' '.join(rec.getMessage() for rec in caplog.records)
    assert '[INPUT]' in logged and 'HTTP 400' in logged and 'claude-sonnet-5-5' in logged, logged[:400]
    for word in LEAKS[variant]:
        assert word.upper() not in logged.upper(), (variant, word, logged[:600])
    if variant == 'nfd':                    # no accent written as a separate mark may remain: that is the customer's name in pieces
        assert not any(unicodedata.combining(ch) for ch in logged), logged[:600]


def test_a_translation_failure_message_is_added_only_when_the_model_call_failed(monkeypatch):
    client, store, t, seen = _real_gateway_client(monkeypatch, 'ok')
    t.fail_on = {1}                                                      # the translation is fine; the IMAGE provider fails
    r = client.post(URL, json=HEBREW)
    assert r.status_code == 422 and r.json()['detail']['error'] == 'hero_preview_failed' and 'messages' not in r.json()['detail']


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


@pytest.mark.parametrize('key', ['sk-ant-api03-' + 'A' * 40, 'AIza' + 'B' * 35])
def test_the_secret_is_redacted_before_the_cut_so_a_key_across_the_200_limit_leaves_no_fragment(key):
    from omni_prod.image_prompt import failure_details
    (d,) = failure_details(RuntimeError('x' * 180 + ' ' + key))        # 'RuntimeError: ' + 181 characters, so the key starts 5 characters before the cut
    assert len(d) <= 200 and key[:5] not in d and 'sk-an' not in d and 'AIza' not in d


def test_a_customer_text_shorter_than_twelve_characters_is_kept_a_longer_run_is_masked_after_redaction():
    from omni_prod.image_prompt import MIN_INPUT_RUN, failure_details
    assert MIN_INPUT_RUN == 12
    (kept,) = failure_details(RuntimeError('temperature not supported'), 'temperature')      # 11 characters: diagnostic, kept
    assert kept == 'RuntimeError: temperature not supported'
    (masked,) = failure_details(RuntimeError('bad input: temperature n here'), 'temperature n')     # 13 characters
    assert masked == 'RuntimeError: bad input: [INPUT] here'


def test_a_cause_that_cannot_be_formatted_still_ends_in_the_loud_translation_error(caplog):
    from omni_prod.image_prompt import ImagePromptError, gateway_translator

    class Unprintable(Exception):
        def __str__(self):
            raise ValueError('no text')

    class Gateway:
        def complete(self, **kw):
            raise Unprintable()
    with caplog.at_level(logging.ERROR):
        with pytest.raises(ImagePromptError) as got:
            gateway_translator(Gateway())('ילד מחייך')
    assert got.value.translation_failed and got.value.details == ('Unprintable',)
    assert any('could not be formatted' in rec.getMessage() and 'Unprintable' in rec.getMessage() for rec in caplog.records)


HEX = 'ילד בן שש בשם דניאל מחייך'


@pytest.mark.parametrize('echo', [_hex_upper(HEX), json.dumps(HEX)[1:-1], urllib.parse.quote(HEX), urllib.parse.quote(HEX).lower()])
def test_escaped_echoes_are_masked_by_the_function_itself_in_either_hex_case(echo):
    from omni_prod.image_prompt import failure_details
    (d,) = failure_details(RuntimeError('rejected: ' + echo + ' (temperature)'), HEX)
    assert d == 'RuntimeError: rejected: [INPUT] (temperature)'


def test_the_diagnostic_text_of_a_provider_stays_readable_beside_a_long_customer_text():
    from omni_prod.image_prompt import failure_details
    said = 'ילד בן שש בשם דניאל מחייך ומחזיק עפיפון אדום'
    for why in ('temperature may only be set to 1 when thinking is enabled', 'max_tokens: 200 is below the minimum', 'model refused (stop_reason=refusal)',
                'empty model response (stop_reason=max_tokens)', 'Connection reset by peer', 'HTTP 429: rate limited', 'remaining budget is too small'):
        (d,) = failure_details(RuntimeError(f'{why}: "{said}"'), said)
        assert d == f'RuntimeError: {why}: "[INPUT]"', d


def test_the_mask_is_fast_for_a_long_source():
    import time
    from omni_prod.image_prompt import failure_details
    source = ('ילד בן שש בשם דניאל מחייך ומחזיק עפיפון אדום ' * 3000)[:100000]
    began = time.perf_counter()
    for _ in range(5):
        failure_details(RuntimeError('x' * 100 + ' ילד בן שש בשם דניאל מחייך ומחזיק עפיפון אדום ' * 5 + 'y' * 100), source)
    assert (time.perf_counter() - began) / 5 < 0.25            # a bound with room for a slow CI machine; measured: about 15 ms


def test_the_mask_comes_before_the_cut_so_a_customer_fragment_at_the_limit_disappears():
    from omni_prod.image_prompt import failure_details
    said = 'ABCDEFGHIJKLMNOP'
    (d,) = failure_details(RuntimeError('x' * 175 + said), said)          # 14 + 175 characters, then 11 of the customer's 16 before the cut
    assert 'ABCDE' not in d and len(d) <= 200


def test_the_redaction_comes_before_the_mask_so_a_key_that_overlaps_the_customers_text_is_redacted_whole():
    from omni_prod.image_prompt import failure_details
    key = 'sk-ant-api03-' + 'A' * 40
    (d,) = failure_details(RuntimeError(f'rejected {key}'), 'A' * 20)    # the customer wrote a run that sits inside the key
    assert d == 'RuntimeError: rejected [REDACTED]' and 'sk-ant' not in d


def test_a_source_with_new_lines_double_spaces_and_tabs_is_matched_by_its_collapsed_echo():
    from omni_prod.image_prompt import failure_details
    source = 'ילד בן שש בשם דניאל\nמחייך  ומחזיק עפיפון\tאדום\n\nבקשה נוספת מהלקוח'
    (d,) = failure_details(RuntimeError('rejected: ' + ' '.join(source.split()) + ' (max_tokens)'), source)
    assert d == 'RuntimeError: rejected: [INPUT] (max_tokens)'


@pytest.mark.parametrize('cut', [0, 1, 2, 3, 4, 5])
def test_a_percent_echo_cut_in_the_middle_of_a_letter_is_still_masked(cut):
    from omni_prod.image_prompt import failure_details
    encoded = urllib.parse.quote(NOSPACE)
    echo = encoded[:len(encoded) - cut] if cut else encoded
    (d,) = failure_details(RuntimeError('bad url q=' + echo), NOSPACE)
    assert d.startswith('RuntimeError: bad url q=[INPUT]') and not re.search(r'%[0-9A-Fa-f]{2}', d), d


def test_a_form_encoded_echo_with_plus_for_space_is_masked_but_a_plain_plus_is_kept():
    from omni_prod.image_prompt import failure_details
    said = 'ילד בן שש בשם דניאל מחייך'
    (d,) = failure_details(RuntimeError('bad url q=' + urllib.parse.quote_plus(said) + ' end'), said)
    assert d == 'RuntimeError: bad url q=[INPUT] end'
    (kept,) = failure_details(RuntimeError('temperature+top_p may not be set together'), said)
    assert kept == 'RuntimeError: temperature+top_p may not be set together'
