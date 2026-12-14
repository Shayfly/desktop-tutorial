"""scripts/blind_design_test.py: the real catalog, the real model_gateway.OpenAICompatibleGateway and the real crew
constants; only the HTTP transport (urlopen) is doubled. No model is called and no money is spent."""
import io
import json
import pathlib
import random
import sys
from decimal import Decimal
from urllib import error

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import blind_design_test as bdt  # noqa: E402

KEYS = {'ANTHROPIC_API_KEY': 'sk-ant-api03-fakefakefake0123456789abcdefghij',
        'OPENAI_API_KEY': 'sk-proj-fakefakefake0123456789abcdefghijkl',
        'GEMINI_API_KEY': 'AIzaSyA-fake-key-0123456789abcdefghijklmnop'}
MODEL_WORDS = ('claude', 'opus', 'sonnet', 'gpt', 'openai', 'chatgpt', 'gemini', 'anthropic')


class Resp(io.BytesIO):
    status = 200
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def openai_body(model, content='{"ok": true}'):
    return json.dumps({'model': model, 'choices': [{'message': {'content': content}, 'finish_reason': 'stop'}],
                       'usage': {'prompt_tokens': 1000, 'completion_tokens': 500}}).encode()


def anthropic_body(model, content='{"ok": true}'):
    return json.dumps({'model': model, 'content': [{'type': 'text', 'text': content}], 'stop_reason': 'end_turn',
                       'usage': {'input_tokens': 1000, 'output_tokens': 500}}).encode()


def transport(calls, body=None, http_error=None):
    def send(req, **kw):
        calls.append(req)
        if http_error is not None:
            raise error.HTTPError(req.full_url, http_error, 'x', {},
                                  io.BytesIO(b'{"error": "bad key ' + KEYS['OPENAI_API_KEY'].encode() + b'"}'))
        return Resp(body)
    return send


def armed(name, role='developer', urlopen=None, cap=Decimal('8.00')):
    pinned = bdt.pins(KEYS)
    plans = bdt.role_plans(pinned)
    who = 'chatgpt'
    plan = next(p for p in plans[who] if p.role == role)
    if role == 'art_director':
        plan = bdt.RolePlan(role, name, plan.max_calls, plan.max_tokens, plan.input_bytes,
                            pinned[name].option.input_per_million, pinned[name].option.output_per_million)
    ledger = bdt.Ledger(cap)
    return bdt.PinnedGateway(pinned[name], role=role, ledger=ledger, plan=plan, urlopen=urlopen), ledger


# ---- blinding --------------------------------------------------------------------------------------------------------
def test_blinding_is_a_sealed_permutation():
    seen = set()
    for seed in range(40):
        mapping, sealed, digest = bdt.blind(random.Random(seed))
        assert sorted(mapping) == ['A', 'B', 'C']
        assert sorted(m['endpoint'] for m in mapping.values()) == sorted(n for _, n in bdt.CONTESTANTS)
        assert bdt.verify_commitment(sealed, digest) == mapping
        seen.add(tuple(mapping[label]['contestant'] for label in 'ABC'))
    assert len(seen) == 6                      # every order occurs: the labels are not a fixed order
    # the nonce: the same mapping hashes differently each time, so the six mappings cannot be hashed to find it
    a = bdt.blind(random.Random(1))
    b = bdt.blind(random.Random(1))
    assert a[0] == b[0] and a[2] != b[2]
    with pytest.raises(bdt.HarnessError) as exc:
        bdt.verify_commitment(a[1].replace(b'"A"', b'"Z"'), a[2])
    assert exc.value.name == 'COMMITMENT'


def test_public_output_names_no_model(tmp_path, monkeypatch):
    """The run's stdout and public/ carry labels, statuses and the total only; the model of each label is sealed."""
    pinned = bdt.pins(KEYS)
    plans = bdt.role_plans(pinned)

    def fake_label(prompt, year, pinned_, endpoint, plans_, ledger):
        record = {'role': 'art_director', 'pinned': endpoint, 'served_model': pinned_[endpoint].model, 'cost_usd': '0.01'}
        if endpoint == 'gemini-3-8-flash':
            raise bdt.PinnedModelSubstituted(f'art_director: pinned {pinned_[endpoint].model}, served other')
        return '<html><body>page</body></html>', [record], {'crew': {'model': pinned_[endpoint].model}}

    monkeypatch.setattr(bdt, 'run_label', fake_label)
    monkeypatch.setattr(bdt, 'screenshot', lambda page, out, label: [out / f'{label}-desktop-1440.png'])
    lines = []
    rc = bdt.run('prompt', '2026', pinned, plans, tmp_path, KEYS, lines.append)
    assert rc == 1                                           # one label is INVALID
    public_text = '\n'.join(lines) + ''.join(p.read_text(encoding='utf-8') for p in (tmp_path / 'public').rglob('*')
                                             if p.is_file())
    for word in MODEL_WORDS:
        assert word not in public_text.lower(), word
    assert 'INVALID' in public_text and 'PINNED_MODEL_SUBSTITUTED' in public_text
    sealed = json.loads((tmp_path / 'sealed' / 'records.json').read_text(encoding='utf-8'))
    mapping = json.loads((tmp_path / 'sealed' / 'mapping.json').read_text(encoding='utf-8'))['mapping']
    bad = next(label for label, m in mapping.items() if m['endpoint'] == 'gemini-3-8-flash')
    assert sealed[bad]['status'] == 'INVALID'
    commitment = (tmp_path / 'public' / 'commitment.txt').read_text(encoding='utf-8').split()[1]
    assert bdt.verify_commitment((tmp_path / 'sealed' / 'mapping.json').read_bytes(), commitment) == mapping


# ---- the cap ---------------------------------------------------------------------------------------------------------
def test_plan_reads_the_crew_constants_and_prices():
    from omni_prod.site_content import agents as A
    from omni_prod.site_content import art_director as AD
    from omni_prod.site_content import page_developer as PD
    plans = bdt.role_plans(bdt.pins({}))
    roles = {p.role: p for p in plans['claude']}
    assert roles['art_director'].max_calls == 1 + AD.MAX_CORRECTIONS and roles['art_director'].max_tokens == AD.MAX_TOKENS
    assert roles['copywriter'].max_calls == 1 + A.MAX_CORRECTIONS and roles['copywriter'].max_tokens == 64000
    assert roles['developer'].max_calls == PD.MAX_CALLS
    assert roles['art_director'].output_per_million == Decimal('20')        # Opus 5.5 list price, from the catalog
    assert roles['art_director'].worst_usd() == 2 * (Decimal(16000) * 20 + Decimal(96000) * 4) / Decimal(1_000_000)


def test_dry_run_refuses_a_worst_case_above_the_cap():
    lines = []
    rc = bdt.main(['--mode', 'dry-run'], env={}, out=lines.append)
    text = '\n'.join(lines)
    assert rc == 1
    assert '::error title=blind-design-test::CAP_EXCEEDED' in text and 'nothing is called' in text
    assert 'plan run total worst_case=$24.4800 cap=$8.0000' in text


def test_run_refuses_above_the_cap_before_any_call(monkeypatch):
    def no_http(*a, **k):
        raise AssertionError('a request was sent')
    monkeypatch.setattr('urllib.request.urlopen', no_http)
    monkeypatch.setattr(bdt, 'run', lambda *a, **k: pytest.fail('the run started above the cap'))
    lines = []
    assert bdt.main(['--mode', 'run', '--out', '/nonexistent'], env=KEYS, out=lines.append) == 1
    assert any('CAP_EXCEEDED' in line for line in lines)


def test_within_the_cap_the_check_passes_and_the_ledger_refuses_a_call_past_it():
    plans = bdt.role_plans(bdt.pins({}))
    assert bdt.check_cap(plans, cap=Decimal('100')) == bdt.worst_case(plans)
    ledger = bdt.Ledger(Decimal('1.00'))
    r = ledger.reserve(Decimal('0.60'))
    with pytest.raises(bdt.CapExceeded):
        ledger.reserve(Decimal('0.50'))
    assert ledger.settle(r, None) == Decimal('0.60')         # no usage reported: the reservation is charged, never 0
    with pytest.raises(bdt.CapExceeded):
        ledger.reserve(Decimal('0.41'))


def test_a_call_whose_worst_case_passes_the_cap_is_not_sent():
    calls = []
    gw, ledger = armed('openai-gpt-6-1-sol', role='developer', urlopen=transport(calls, openai_body('gpt-6.1-sol')),
                       cap=Decimal('0.01'))
    with pytest.raises(bdt.CapExceeded):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert calls == [] and ledger.spent == 0


def test_unknown_mode_is_refused():
    with pytest.raises(SystemExit):
        bdt.main(['--mode', 'maybe'], env={}, out=lambda line: None)


# ---- the pin ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('pinned,served,ok', [
    ('gpt-6.1-sol', 'gpt-6.1-sol', True),
    ('gpt-6.1-sol', 'gpt-6.1-sol-2026-11-20', True),
    ('claude-opus-5-5', 'claude-opus-5-5-20261101', True),
    ('gemini-3.8-flash', 'models/gemini-3.8-flash', True),
    ('gpt-6.1-sol', 'gpt-6-luna', False),
    ('claude-opus-5-5', 'claude-sonnet-5-5', False),
    ('gemini-3.8-flash', 'gemini-3.8-flash-lite', False),
    ('gpt-6.1-sol', 'gpt-6.1-sol-mini', False),
    ('gpt-6.1-sol', None, False),
    ('gpt-6.1-sol', '', False),
])
def test_served_matches(pinned, served, ok):
    assert bdt.served_matches(pinned, served) is ok


def test_pinned_call_returns_and_records_on_the_served_model():
    calls = []
    gw, ledger = armed('openai-gpt-6-1-sol', urlopen=transport(calls, openai_body('gpt-6.1-sol-2026-11-20')))
    assert gw.complete_json(system='s', user='u', max_tokens=6000) == {'ok': True}
    assert len(calls) == 1 and calls[0].full_url == 'https://api.openai.com/v1/chat/completions'
    assert json.loads(calls[0].data)['model'] == 'gpt-6.1-sol'
    rec = gw.records[0]
    assert rec['served_model'] == 'gpt-6.1-sol-2026-11-20' and rec['retries'] == 0 and rec['escalations'] == 0
    assert (rec['input_tokens'], rec['output_tokens']) == (1000, 500)
    assert Decimal(rec['cost_usd']) == (1000 * Decimal('2') + 500 * Decimal('10')) / Decimal(1_000_000)
    assert ledger.spent == Decimal(rec['cost_usd']) and ledger.reserved == 0 and rec['latency_s'] >= 0


def test_substituted_model_is_detected_loudly():
    calls = []
    gw, ledger = armed('openai-gpt-6-1-sol', urlopen=transport(calls, openai_body('gpt-6-luna')))
    with pytest.raises(bdt.PinnedModelSubstituted) as exc:
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert exc.value.name == 'PINNED_MODEL_SUBSTITUTED' and "'gpt-6-luna'" in exc.value.detail
    assert gw.records[0]['substituted'] is True and ledger.spent > 0    # the call is still paid for


def test_substitution_on_the_anthropic_dialect_and_an_unreported_model():
    calls = []
    gw, _ = armed('anthropic-claude-sonnet-5-5', urlopen=transport(calls, anthropic_body('claude-haiku-5-5')))
    with pytest.raises(bdt.PinnedModelSubstituted):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert calls[0].full_url == 'https://api.anthropic.com/v1/messages'
    body = json.dumps({'choices': [{'message': {'content': '{"ok": 1}'}, 'finish_reason': 'stop'}],
                       'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}).encode()
    gw, _ = armed('openai-gpt-6-1-sol', urlopen=transport([], body))
    with pytest.raises(bdt.PinnedModelSubstituted):                     # no model reported: unverifiable is not a pass
        gw.complete_json(system='s', user='u', max_tokens=6000)


def test_role_bounds_are_enforced_before_sending():
    calls = []
    gw, _ = armed('openai-gpt-6-1-sol', urlopen=transport(calls, openai_body('gpt-6.1-sol')))
    with pytest.raises(bdt.RoleBoundExceeded):
        gw.complete_json(system='s', user='u', max_tokens=6001)
    with pytest.raises(bdt.RoleBoundExceeded):
        gw.complete_json(system='s', user='x' * (bdt.INPUT_BYTES['developer'] + 1), max_tokens=10)
    with pytest.raises(bdt.HarnessError):
        gw.complete_json(system='s', user='u', max_tokens=10, validate=lambda d: None)
    assert calls == []


# ---- redaction -------------------------------------------------------------------------------------------------------
def test_key_text_is_redacted_in_records_and_output():
    calls = []
    gw, ledger = armed('openai-gpt-6-1-sol', urlopen=transport(calls, http_error=401))
    with pytest.raises(Exception):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    rec = json.dumps(gw.records)
    assert KEYS['OPENAI_API_KEY'] not in rec and '[REDACTED]' in rec
    assert ledger.spent == gw.plan.call_worst_usd()            # no usage reported: the reservation is charged
    for value in KEYS.values():
        assert value not in bdt.scrub(f'header x-api-key {value} tail', KEYS)
    lines = []
    bdt.main(['--mode', 'dry-run'], env=KEYS, out=lines.append)
    assert not any(v in line for v in KEYS.values() for line in lines)
    # a key that has no recognisable shape is still removed when it is one of the run's keys
    odd = {'OPENAI_API_KEY': 'plainvalue123456'}
    assert 'plainvalue123456' not in bdt.scrub('echo plainvalue123456', odd)
