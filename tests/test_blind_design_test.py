"""scripts/blind_design_test.py: the real catalog, the real model_gateway.OpenAICompatibleGateway and the real crew
constants; only the HTTP transport (urlopen) is doubled. No model is called and no money is spent."""
import io
import datetime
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


def test_dry_run_prints_the_worst_case_as_information_and_spends_nothing(tmp_path, monkeypatch):
    def no_http(*a, **k):
        raise AssertionError('a request was sent')
    monkeypatch.setattr('urllib.request.urlopen', no_http)
    monkeypatch.chdir(tmp_path)
    # the worst case below is that of one day's price rows (Gemini 3.8 Flash doubled on 2027-01-01)
    from omni_prod.intelligence import prices
    real = prices._day
    monkeypatch.setattr(prices, '_day', lambda when: real(datetime.date(2026, 12, 31) if when is None else when))
    lines = []
    rc = bdt.main(['--mode', 'dry-run'], env={}, out=lines.append)
    text = '\n'.join(lines)
    assert rc == 0 and list(tmp_path.iterdir()) == []                  # no call, no file: $0 spent
    assert 'plan run total worst_case=$24.4800 cap=$12.0000' in text
    assert 'dry run: no call made, $0 spent' in text and 'the cap is on ACTUAL spend' in text


def test_the_cap_is_a_constant_and_an_unknown_value_is_an_error():
    assert bdt.TOTAL_CAP_USD == Decimal('12.00')
    for bad in (Decimal('12.01'), 12, '12.00', 12.0, Decimal('0'), Decimal('-1'), Decimal('NaN'), Decimal('Infinity'), None):
        with pytest.raises(bdt.HarnessError) as exc:
            bdt.Ledger(bad)
        assert exc.value.name == 'BAD_CAP', bad
    assert bdt.Ledger(Decimal('12.00')).cap == Decimal('12.00')
    for name in ('BLIND_DESIGN_TEST_CAP_USD', 'blind_design_test_cap', 'BLIND_DESIGN_TEST_ANYTHING'):
        lines = []
        assert bdt.main(['--mode', 'dry-run'], env={name: '100'}, out=lines.append) == 1
        assert any('UNKNOWN_SETTING' in line and 'nothing is called' in line for line in lines)


def test_ledger_refuses_a_call_past_the_cap_and_settles_at_the_actual_cost():
    ledger = bdt.Ledger(Decimal('1.00'))
    r = ledger.reserve(Decimal('0.60'))
    with pytest.raises(bdt.CapExceeded) as exc:
        ledger.reserve(Decimal('0.50'))
    assert exc.value.spent == Decimal('0') and exc.value.limit == Decimal('1.00')
    assert ledger.settle(r, None) == Decimal('0.60')         # no usage reported: the reservation is charged, never 0
    with pytest.raises(bdt.CapExceeded):
        ledger.reserve(Decimal('0.41'))
    assert ledger.stopped['error'] == 'CAP_EXCEEDED'
    r = ledger.reserve(Decimal('0.40'))                       # exactly the cap is allowed
    assert ledger.settle(r, Decimal('0.01')) == Decimal('0.01') and ledger.spent == Decimal('0.61')


def test_a_call_whose_worst_case_passes_the_cap_is_not_sent():
    calls = []
    gw, ledger = armed('openai-gpt-6-1-sol', role='developer', urlopen=transport(calls, openai_body('gpt-6.1-sol')),
                       cap=Decimal('0.01'))
    with pytest.raises(bdt.CapExceeded):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert calls == [] and ledger.spent == 0


def seeded(tmp_path, spent, pending='0'):
    path = tmp_path / 'spend-ledger.json'
    path.write_text(json.dumps({'schema': bdt.LEDGER_SCHEMA, 'cap_usd': '12.00', 'spent_usd': str(spent),
                                'pending_usd': str(pending), 'calls': 3, 'stopped': None}), encoding='utf-8')
    return path


def armed_on(path, urlopen, name='openai-gpt-6-1-sol', role='developer'):
    pinned = bdt.pins(KEYS)
    plan = next(p for p in bdt.role_plans(pinned)['chatgpt'] if p.role == role)
    ledger = bdt.Ledger(bdt.TOTAL_CAP_USD, path=path)
    return bdt.PinnedGateway(pinned[name], role=role, ledger=ledger, plan=plan, urlopen=urlopen), ledger, plan


def test_the_stop_is_exactly_at_the_boundary(tmp_path):
    plan = next(p for p in bdt.role_plans(bdt.pins(KEYS))['chatgpt'] if p.role == 'developer')
    worst = plan.call_worst_usd()
    calls = []
    # spent + worst == the cap: the call is allowed (the cap is a ceiling, not a wall one cent below it)
    gw, ledger, _ = armed_on(seeded(tmp_path, bdt.TOTAL_CAP_USD - worst), transport(calls, openai_body('gpt-6.1-sol')))
    assert gw.complete_json(system='s', user='u', max_tokens=6000) == {'ok': True} and len(calls) == 1
    assert ledger.spent == bdt.TOTAL_CAP_USD - worst + Decimal('0.007')
    # one millionth of a dollar more spent: the call is refused before it is sent
    calls2 = []
    sub = tmp_path / 'b'
    sub.mkdir()
    gw, ledger, _ = armed_on(seeded(sub, bdt.TOTAL_CAP_USD - worst + Decimal('0.000001')),
                             transport(calls2, openai_body('gpt-6.1-sol')))
    with pytest.raises(bdt.CapExceeded) as exc:
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert calls2 == [] and exc.value.name == 'CAP_EXCEEDED' and exc.value.limit == Decimal('12.00')
    assert ledger.spent == bdt.TOTAL_CAP_USD - worst + Decimal('0.000001')


def test_worst_case_rule_a_call_that_would_cost_little_is_still_refused_when_it_could_cost_too_much(tmp_path):
    """The next call really costs $0.007, and spent + $0.007 fits; its WORST case does not, so it is not sent."""
    calls = []
    gw, ledger, plan = armed_on(seeded(tmp_path, bdt.TOTAL_CAP_USD - Decimal('0.10')),
                                transport(calls, openai_body('gpt-6.1-sol')))
    assert plan.call_worst_usd() > Decimal('0.10')
    with pytest.raises(bdt.CapExceeded):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert calls == []


def test_the_stop_reads_actual_cost_not_the_estimate(tmp_path):
    """Two real calls cost $0.014 together; their worst cases are $0.252 each. The cap allows the second call because the
    first one's spend is its metered cost: an estimate (the reservation) would have left no room for it."""
    plan = next(p for p in bdt.role_plans(bdt.pins(KEYS))['chatgpt'] if p.role == 'developer')
    worst = plan.call_worst_usd()
    calls = []
    gw, ledger, _ = armed_on(seeded(tmp_path, bdt.TOTAL_CAP_USD - 2 * worst + Decimal('0.01')),
                             transport(calls, openai_body('gpt-6.1-sol')))
    gw.complete_json(system='s', user='u', max_tokens=6000)
    assert ledger.spent == bdt.TOTAL_CAP_USD - 2 * worst + Decimal('0.01') + Decimal('0.007')
    gw.complete_json(system='s', user='u', max_tokens=6000)
    assert len(calls) == 2 and Decimal(gw.records[1]['cost_usd']) == Decimal('0.007') and gw.records[1]['cost_metered']


def test_a_failed_call_still_counts_what_it_cost(tmp_path):
    # the provider answered with usage and the answer is not JSON: the call fails and its metered cost is spent
    calls = []
    gw, ledger, _ = armed_on(tmp_path / 'a.json', transport(calls, openai_body('gpt-6.1-sol', content='not json at all')))
    with pytest.raises(Exception):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert len(calls) == 1 and ledger.spent == Decimal('0.007') and gw.records[0]['error']
    assert json.loads((tmp_path / 'a.json').read_text())['spent_usd'] == '0.007'
    # no usage came back at all: unknown is not zero, the worst case is counted
    gw, ledger, plan = armed_on(tmp_path / 'b.json', transport([], http_error=500))
    with pytest.raises(Exception):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert ledger.spent == plan.call_worst_usd() and gw.records[0]['cost_metered'] is False


def test_a_restart_reads_the_persisted_spend_and_does_not_reset_it(tmp_path):
    path = tmp_path / 'sealed' / 'spend-ledger.json'
    gw, ledger, _ = armed_on(path, transport([], openai_body('gpt-6.1-sol')))
    gw.complete_json(system='s', user='u', max_tokens=6000)
    gw.complete_json(system='s', user='u', max_tokens=6000)
    assert ledger.spent == Decimal('0.014')
    again = bdt.Ledger(bdt.TOTAL_CAP_USD, path=path)                     # a new process, the same file
    assert again.spent == Decimal('0.014') and again.calls == 2 and again.reserved == 0
    # a call sent and never settled (the process died): counted at its worst case, not forgotten
    crashed = seeded(tmp_path, '5.00', pending='0.252')
    assert bdt.Ledger(bdt.TOTAL_CAP_USD, path=crashed).spent == Decimal('5.252')
    assert bdt.Ledger(bdt.TOTAL_CAP_USD, path=crashed).spent == Decimal('5.252')   # and it stays after the next load
    # the pending reservation is on disk while the call is in flight
    seen = []

    def during(req, **kw):
        seen.append(json.loads((tmp_path / 'sealed' / 'spend-ledger.json').read_text())['pending_usd'])
        return Resp(openai_body('gpt-6.1-sol'))
    gw, ledger, plan = armed_on(path, during)
    gw.complete_json(system='s', user='u', max_tokens=6000)
    assert Decimal(seen[0]) == plan.call_worst_usd()


@pytest.mark.parametrize('text', ['{not json', '{"schema": "other"}', '{"schema": "148ai.blind_design_test.spend/1", '
                                  '"spent_usd": "x", "pending_usd": "0", "calls": 1}',
                                  '{"schema": "148ai.blind_design_test.spend/1", "spent_usd": "-1", "pending_usd": "0", '
                                  '"calls": 1}'])
def test_an_unreadable_ledger_is_an_error_not_a_fresh_start(tmp_path, text):
    path = tmp_path / 'spend-ledger.json'
    path.write_text(text, encoding='utf-8')
    with pytest.raises(bdt.HarnessError) as exc:
        bdt.Ledger(bdt.TOTAL_CAP_USD, path=path)
    assert exc.value.name == 'LEDGER_UNREADABLE'
    (tmp_path / 'sealed').mkdir()
    (tmp_path / 'sealed' / 'spend-ledger.json').write_text(text, encoding='utf-8')
    lines = []
    monkey = bdt.run_label
    try:
        bdt.run_label = lambda *a, **k: pytest.fail('a label started on an unreadable ledger')
        assert bdt.run('p', '2026', bdt.pins(KEYS), bdt.role_plans(bdt.pins(KEYS)), tmp_path, KEYS, lines.append) == 1
    finally:
        bdt.run_label = monkey
    assert any('LEDGER_UNREADABLE' in line for line in lines)


def fake_label_calling(urlopen, calls_per_label=2):
    """A stand-in for the crew that makes REAL gateway calls (real Ledger, real PinnedGateway, doubled transport)."""
    def label(prompt, year, pinned, endpoint, plans, ledger):
        plan = next(p for p in plans if p.role == 'developer')
        gw = bdt.PinnedGateway(pinned['openai-gpt-6-1-sol'], role='developer', ledger=ledger, plan=plan, urlopen=urlopen)
        try:
            for _ in range(calls_per_label):
                gw.calls = 0
                gw.complete_json(system='s', user='u', max_tokens=6000)
        except Exception as exc:
            exc.records = gw.records
            raise
        return '<html><body>page</body></html>', gw.records, {}
    return label


def run_it(tmp_path, monkeypatch, label):
    monkeypatch.setattr(bdt, 'run_label', label)
    monkeypatch.setattr(bdt, 'screenshot', lambda page, out, lab: [out / f'{lab}-desktop-1440.png'])
    lines = []
    pinned = bdt.pins(KEYS)
    rc = bdt.run('p', '2026', pinned, bdt.role_plans(pinned), tmp_path, KEYS, lines.append)
    return rc, lines, json.loads((tmp_path / 'public' / 'summary.json').read_text())


def test_a_run_stops_loudly_at_the_cap_and_records_it(tmp_path, monkeypatch):
    plan = next(p for p in bdt.role_plans(bdt.pins(KEYS))['chatgpt'] if p.role == 'developer')
    # three calls fit (each really costs 0.007), the fourth's worst case does not: label A makes 2 calls, label B's second is refused
    (tmp_path / 'sealed').mkdir()
    seeded(tmp_path / 'sealed', bdt.TOTAL_CAP_USD - plan.call_worst_usd() - Decimal('0.017'))
    calls = []
    rc, lines, summary = run_it(tmp_path, monkeypatch, fake_label_calling(transport(calls, openai_body('gpt-6.1-sol'))))
    assert rc == 1 and len(calls) == 3                                  # the fourth call was never sent
    assert summary['run_status'] == 'STOPPED' and summary['cap_usd'] == '12.00'
    assert summary['stopped']['error'] == 'CAP_EXCEEDED' and summary['stopped']['limit_usd'] == '12.00'
    assert Decimal(summary['stopped']['spent_usd']) == Decimal(summary['total_cost_usd'])
    assert sorted(summary['labels'].values()) == ['NOT_RUN', 'OK', 'STOPPED']
    text = '\n'.join(lines)
    assert '::error title=blind-design-test::STOPPED at the cap' in text and 'CAP_EXCEEDED' in text
    ledger_file = json.loads((tmp_path / 'sealed' / 'spend-ledger.json').read_text())
    assert ledger_file['stopped']['error'] == 'CAP_EXCEEDED' and ledger_file['spent_usd'] == summary['total_cost_usd']
    for word in MODEL_WORDS:
        assert word not in text.lower() and word not in json.dumps(summary).lower() and word not in json.dumps(ledger_file).lower()


def test_a_stop_the_crew_absorbs_still_stops_the_run(tmp_path, monkeypatch):
    (tmp_path / 'sealed').mkdir()
    seeded(tmp_path / 'sealed', bdt.TOTAL_CAP_USD)

    def absorbing(prompt, year, pinned, endpoint, plans, ledger):
        try:
            ledger.reserve(Decimal('0.01'))
        except bdt.CapExceeded:
            pass                                                       # the crew's own handler swallows it
        return '<html><body>a degraded page</body></html>', [], {}
    rc, lines, summary = run_it(tmp_path, monkeypatch, absorbing)
    assert rc == 1 and summary['run_status'] == 'STOPPED' and 'STOPPED' in summary['labels'].values()
    assert 'OK' not in summary['labels'].values()


def test_the_zero_spend_path_is_unchanged(tmp_path, monkeypatch):
    calls = []
    rc, lines, summary = run_it(tmp_path, monkeypatch, lambda *a, **k: ('<html>x</html>', [], {}))
    assert rc == 0 and summary['run_status'] == 'COMPLETE' and summary['total_cost_usd'] == '0' and summary['stopped'] is None
    assert set(summary['labels'].values()) == {'OK'} and calls == []
    assert 'total cost $0.0000 of the cap $12.0000' in '\n'.join(lines)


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


# ---- review of #749 (S1, S2, S3, N1, N2, N5) ------------------------------------------------------------------------
def _public_text(root, lines):
    return '\n'.join(lines) + ''.join(p.read_text(encoding='utf-8', errors='ignore') for p in (root / 'public').rglob('*')
                                      if p.is_file())


@pytest.mark.parametrize('who', [who for who, _ in bdt.CONTESTANTS])
def test_no_per_model_price_reaches_public_output_on_a_stop_or_a_death_mid_call(tmp_path, monkeypatch, who):
    """S1. The art director's worst case per call, and the pending reservation of a call that died, are prices of the
    contestant's model (real catalog prices): they may sit in sealed/ only, never in public/ or in the printed lines."""
    pinned = bdt.pins(KEYS)
    plans = bdt.role_plans(pinned)
    ad = next(p for p in plans[who] if p.role == 'art_director')
    prices = {str(ad.call_worst_usd()), str(ad.worst_usd()), str(ad.input_per_million), str(ad.output_per_million)}
    prices |= {bdt.usd(ad.call_worst_usd())[1:]}
    assert len(prices) == 5 and Decimal(str(ad.call_worst_usd())) > 0
    (tmp_path / 'sealed').mkdir()
    seeded(tmp_path / 'sealed', bdt.TOTAL_CAP_USD - Decimal('0.0001'))

    def label(prompt, year, pinned_, endpoint, plans_, ledger):
        ledger.reserve(ad.call_worst_usd())                                  # refused: CAP_EXCEEDED, stopped dict written
        raise AssertionError('not reached')
    rc, lines, summary = run_it(tmp_path, monkeypatch, label)
    assert rc == 1 and summary['stopped']['error'] == 'CAP_EXCEEDED' and 'call_worst_usd' not in summary['stopped']
    text = _public_text(tmp_path, lines)
    assert not (tmp_path / 'public' / 'spend-ledger.json').exists()
    assert json.loads((tmp_path / 'sealed' / 'spend-ledger.json').read_text())['stopped']['call_worst_usd'] == str(ad.call_worst_usd())
    import re
    for price in prices:                                                     # as a whole number, not inside another one
        assert not re.search(r'(?<![\d.])' + re.escape(price) + r'(?![\d])', text), price
    # a run that dies with a call reserved and not settled
    other = tmp_path / 'dead'
    dead_ledger = bdt.Ledger(bdt.TOTAL_CAP_USD, path=other / 'sealed' / 'spend-ledger.json')
    dead_ledger.reserve(ad.call_worst_usd())
    assert not list(other.rglob('public'))
    assert str(ad.call_worst_usd()) in (other / 'sealed' / 'spend-ledger.json').read_text()


def test_the_ledger_prices_differ_between_the_contestants_so_the_guard_above_is_not_vacuous():
    plans = bdt.role_plans(bdt.pins(KEYS))
    worst = {who: next(p for p in plans[who] if p.role == 'art_director').call_worst_usd() for who, _ in bdt.CONTESTANTS}
    assert len(set(worst.values())) == 3


def test_a_run_with_no_paid_call_leaves_a_ledger_the_next_run_accepts(tmp_path, monkeypatch):
    """S2. Every label failing before its first call used to leave no spend-ledger.json, and the restore step then refused
    every later dispatch."""
    def failing(*a, **k):
        raise bdt.HarnessError('BAD_BRIEF', 'fails before any call')
    rc, lines, summary = run_it(tmp_path, monkeypatch, failing)
    assert rc == 1 and set(summary['labels'].values()) == {'FAILED'}
    path = tmp_path / 'sealed' / 'spend-ledger.json'
    assert path.is_file()
    again = bdt.Ledger(bdt.TOTAL_CAP_USD, path=path)
    assert again.spent == 0 and again.calls == 0 and again.reserved == 0


def test_a_ledger_whose_only_fault_is_the_schema_is_refused(tmp_path):
    """N2. The schema string is what a restored file is checked against."""
    path = seeded(tmp_path, '1.00')
    assert bdt.Ledger(bdt.TOTAL_CAP_USD, path=path).spent == Decimal('1.00')
    state = json.loads(path.read_text())
    assert set(state) == {'schema', 'cap_usd', 'spent_usd', 'pending_usd', 'calls', 'stopped'}
    state['schema'] = '148ai.blind_design_test.spend/2'
    path.write_text(json.dumps(state), encoding='utf-8')
    with pytest.raises(bdt.HarnessError) as exc:
        bdt.Ledger(bdt.TOTAL_CAP_USD, path=path)
    assert exc.value.name == 'LEDGER_UNREADABLE'


@pytest.mark.parametrize('name,body', [
    ('openai-gpt-6-1-sol', json.dumps({'model': 'gpt-6.1-sol', 'choices': [{'message': {'content': '{"ok": tru'},
                                                                          'finish_reason': 'length'}],
                                       'usage': {'prompt_tokens': 1000, 'completion_tokens': 500}}).encode()),
    ('anthropic-claude-sonnet-5-5', json.dumps({'model': 'claude-sonnet-5-5', 'content': [{'type': 'text', 'text': '{"ok": tru'}],
                                                'stop_reason': 'max_tokens',
                                                'usage': {'input_tokens': 1000, 'output_tokens': 500}}).encode())], ids=['openai', 'anthropic'])
def test_a_cut_answer_is_one_provider_request_per_reservation(name, body):
    """S3. One reservation covers one provider request: the gateway must not continue a cut answer (each continuation would
    be an unreserved paid request)."""
    calls = []
    gw, ledger = armed(name, urlopen=transport(calls, body))
    with pytest.raises(Exception):
        gw.complete_json(system='s', user='u', max_tokens=6000)
    assert len(calls) == 1 and gw.calls == 1 and ledger.calls == 1 and ledger.reserved == 0


def test_the_per_role_call_count_is_bounded():
    """N1. The role's planned number of calls is a bound of its own, apart from the cap."""
    calls = []
    gw, ledger = armed('openai-gpt-6-1-sol', urlopen=transport(calls, openai_body('gpt-6.1-sol')))
    plan = gw.plan
    for _ in range(plan.max_calls):
        gw.complete_json(system='s', user='u', max_tokens=10)
    with pytest.raises(bdt.RoleBoundExceeded):
        gw.complete_json(system='s', user='u', max_tokens=10)
    assert len(calls) == plan.max_calls and ledger.calls == plan.max_calls


def test_the_workflow_is_dispatch_only_main_only_and_restores_the_sealed_ledger():
    """N5. Structure the money rules lean on: no trigger but a manual one, only on main, keys in the one step that runs the
    paid mode, the ledger restored (from the sealed artifact) before that step, retention set on both artifacts."""
    import re
    text = (pathlib.Path(__file__).resolve().parents[1] / '.github' / 'workflows' / 'blind-design-test.yml').read_text('utf-8')
    on = re.search(r'^on:\n((?:  .*\n)+)', text, re.M).group(1)
    assert on.strip() == 'workflow_dispatch:'
    assert "if: github.ref == 'refs/heads/main'" in text and 'ref: main' in text
    steps = re.split(r'^      - ', text, flags=re.M)[1:]
    keyed = [s for s in steps if '_API_KEY' in s.split('run:')[0] and 'secrets.' in s]
    assert len(keyed) == 1 and '--mode run' in keyed[0] and 'name: Blind run' in keyed[0]
    names = [s.split('\n')[0] for s in steps]
    restore = next(i for i, n in enumerate(names) if 'Restore the spend ledger' in n)
    assert restore < names.index(next(n for n in names if 'Blind run' in n))
    assert 'blind-design-test-SEALED' in steps[restore] and 'sealed/spend-ledger.json' in steps[restore]
    assert 'blind-design-test-pages' not in steps[restore]
    assert text.count('retention-days: 90') == 2
