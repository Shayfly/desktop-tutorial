"""The brief pack's instrument (benchmarks/README.md): the format, the scoring, the known failures, the proof.

Nothing here asserts how the product scores on a brief. The pack measures; a product change that scores lower is
reported by scripts/run_planning_benchmark.py and never fails this file (the owner decides on any gate)."""
import copy
import hashlib
import json
import os
import pathlib
import shutil

import pytest

from omni_prod import benchmark_suite as B

ROOT = pathlib.Path(__file__).resolve().parents[1]
OWNER_BRIEF = '2a165330ac5d29533b53ce78a8edc4125ad7d629f7e79135a42cb9ad0228850f'
LOBBY = {'unwanted': ['game.multiplayer', 'game.matchmaking']}


@pytest.fixture(scope='module')
def pack():
    return {c['id']: c for c in B.load_pack()}


def right_facts(case):
    """Facts that satisfy every check of the case (a list fact holds everything asked and nothing refused)."""
    facts = {f: [] for f in B.FACTS}
    for c in case['planning']['checks']:
        if c['op'] == 'equals':
            facts[c['fact']] = c['value']
        elif c['op'] == 'includes':
            facts[c['fact']] = [*facts[c['fact']], *c['value']]
    return facts


def recorded(pack):
    """The arena case with a known failure on its second check, `single-player`. A case loses its record when the product is
    fixed (#946 fixed "שילובי" read as "לובי"), so the tests of the instrument bring their own."""
    case = copy.deepcopy(pack['arena-of-champions'])
    case['planning']['checks'][1]['known_failure'] = {'observed': LOBBY, 'recorded_on': '4ea58453', 'cause': 'the letters of a lobby'}
    return case


def rows(case, facts):
    return {r['id']: r for r in B.score_case(case, facts)['checks']}


def edited(tmp_path, case_id, edit):
    shutil.copytree(ROOT / 'benchmarks', tmp_path / 'b')
    path = tmp_path / 'b' / 'cases' / f'{case_id}.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    edit(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def test_the_owners_brief_is_word_for_word():
    assert hashlib.sha256((B.PACK / 'briefs' / 'arena-of-champions.he.md').read_bytes()).hexdigest() == OWNER_BRIEF


def test_every_brief_has_a_case(pack):
    assert {c['brief'] for c in pack.values()} == {p.name for p in (B.PACK / 'briefs').iterdir()}


def test_every_check_can_pass_and_can_fail(pack):
    for case in pack.values():
        good = right_facts(case)
        assert {r['status'] for r in rows(case, good).values()} == {'pass'}
        for c in case['planning']['checks']:
            bad = {'equals': 'something else', 'includes': [], 'excludes': c['value']}[c['op']]
            assert B.wrong(c, {**good, c['fact']: bad}), f'{case["id"]}/{c["id"]} cannot fail'


@pytest.mark.parametrize('why, edit', [
    ('not the text this case was written for', lambda d: d.update(brief_sha256='0' * 64)),
    ('no counter-brief proves', lambda d: d['planning']['counter_briefs'].pop()),
    ('mandatory requirements and planning checks do not match', lambda d: d['mandatory'].pop(0)),
    ('only the owner runs it', lambda d: d['build'].update(status='passed')),
    ('names its evidence', lambda d: d['build']['checks'][0].pop('evidence')),
    ('is not complete', lambda d: d['planning']['checks'][0].update(fact='beauty')),
    ('the known failure is not complete', lambda d: d['planning']['checks'][1].update(known_failure={'observed': LOBBY, 'recorded_on': 'x'})),
], ids=('edited-brief', 'unproved-check', 'uncovered-check', 'build-claimed', 'no-evidence', 'unknown-fact', 'no-cause'))
def test_a_case_that_breaks_the_format_is_refused(tmp_path, why, edit):
    with pytest.raises(B.PackError, match=why):
        B.load_case(edited(tmp_path, 'arena-of-champions', edit))


def test_a_known_failure_is_a_failure_in_the_score_and_never_a_pass(pack):
    case = recorded(pack)
    case['planning']['pass_score'] = 0.5
    got = B.score_case(case, {**right_facts(case), 'capabilities': LOBBY['unwanted']})
    assert (got['outcome'], got['score'], got['label']) == ('known_failure', 0.9167, 'planning check')


def test_only_exactly_the_recorded_failure_is_excused(pack):
    case = recorded(pack)
    got = B.score_case(case, {**right_facts(case), 'capabilities': ['game.multiplayer']})
    assert got['outcome'] == 'fail'


def test_the_excuse_ends_when_the_fix_is_in_the_product(pack):
    case = recorded(pack)
    known, facts = case['planning']['checks'][1]['known_failure'], {**right_facts(case), 'capabilities': LOBBY['unwanted']}
    for call, returns, outcome in (('omni_prod.intent_terms:not_there_yet', True, 'known_failure'), ('omni_prod.no_such_module:x', True, 'known_failure'),
                                   ('omni_prod.intent_terms:has_term', False, 'known_failure'),      # the name is there, the behaviour is not
                                   ('omni_prod.intent_terms:has_term', True, 'fail')):
        known['until'] = {'call': call, 'args': ['a lobby', 'lobby'], 'returns': returns}
        assert B.score_case(case, facts)['outcome'] == outcome


def test_a_new_failure_is_not_lost_beside_a_known_one(pack):
    case = recorded(pack)
    facts = {**right_facts(case), 'capabilities': LOBBY['unwanted']}
    assert B.score_case(case, {**facts, 'fighters': 6})['outcome'] == 'fail'
    assert B.score_case(case, {**facts, 'status': 'NEEDS_CLARIFICATION'})['outcome'] == 'fail'      # not a must, but below the threshold


def test_a_failure_that_stopped_is_said(pack):
    case = recorded(pack)
    row = rows(case, right_facts(case))['single-player']
    assert row['status'] == 'pass' and 'remove the record' in row['note']


def test_a_check_that_no_counter_brief_moves_is_dead(pack):
    case = pack['restaurant-site']
    good = right_facts(case)
    assert {p['state'] for p in B.prove_checks(case, good, facts_of=lambda text: good)} == {'dead'}
    failing = {**good, 'capabilities': ['integration.payment']}
    states = {p['check']: p['state'] for p in B.prove_checks(case, failing, facts_of=lambda text: good)}
    assert states['no-payment'] == 'dead'                       # failing on the brief itself is no proof of its counter-brief


def test_the_layer_runs_every_brief_through_the_products_compile(pack, monkeypatch):
    """The real path, watched and not replaced. No score is asserted."""
    from omni_prod.product_architect import ProductArchitect
    real, seen = ProductArchitect.compile, []

    def watched(self, prompt, **kw):
        seen.append((prompt, os.environ['OMNI_OUTPUT_GAME'], self.architect_agent))
        return real(self, prompt, **kw)

    monkeypatch.setattr(ProductArchitect, 'compile', watched)
    monkeypatch.setenv('OMNI_OUTPUT_GAME', 'off')
    out = B.run_planning_check(list(pack.values()), prove=False)
    assert os.environ['OMNI_OUTPUT_GAME'] == 'off'              # the flag is put back
    assert len(seen) == 2 * len(pack) == 2 * out['cases'] == 2 * len(out['results'])
    for case, (through, *_), (raw, *_) in zip(pack.values(), seen[::2], seen[1::2]):
        assert through.startswith(case['text'].strip()[:200]) and 'binding; fingerprint' in through and raw == case['text']
    assert {(flag, model) for _, flag, model in seen} == {('owner', None)}
    assert out['label'] == 'planning check' and 'not a build result' in out['note']


def test_a_brief_that_cannot_be_planned_is_a_row(pack, monkeypatch):
    def broken(text):
        raise RuntimeError('no plan')
    monkeypatch.setattr(B, 'planning_facts', broken)
    out = B.run_planning_check([pack['restaurant-site']])
    assert out['outcomes'] == {'pass': 0, 'known_failure': 0, 'fail': 0, 'error': 1}
    assert out['results'][0]['error'] == 'RuntimeError: no plan'
