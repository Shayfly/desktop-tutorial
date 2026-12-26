"""A change to a free-form game after it was built (omni_prod/game_free/edit.py, stage 1: no pictures). No browser, no model call, no database.
What is proved: the flag, the road's choice in the worker, the whole game code going to the model, the build's own guard and page assembler, the
build's own game stage as the verification, the pictures carried unchanged, "no change" is not a candidate, and the general road is untouched with the
flag off. Mutations: tests/negative_controls/game_free_edit.json. The failure was read from the code, not reproduced on a real game (stage 1 of the plan)."""
from __future__ import annotations

import json
import types
import unittest
from decimal import Decimal
from unittest import mock
from unittest.mock import MagicMock

from omni_prod import worker_tasks
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.game_free import builder as B
from omni_prod.game_free import edit as GE
from omni_prod.game_free.assemble import build_page
from omni_prod.game_free.flag import edit_enabled, edit_mode
from omni_prod.product_spec import ProductSpec

MINIMAL = "Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, draw: function (g, c) {} });"
CHANGED = MINIMAL.replace('Tap to play it now', 'Tap to jump over the bat')


def _png(color: str) -> str:
    import io
    from PIL import Image
    from omni_prod.repository_assets import envelope
    out = io.BytesIO()
    Image.new('RGB', (16, 16), color).save(out, format='PNG')
    return envelope(out.getvalue(), 'image/png')


HERO, BAT = _png('orange'), _png('purple')
SPEC = ProductSpec.from_dict({
    'title': 'bat game', 'summary': 'a game where a kid jumps over a bat', 'stack': ['html', 'canvas', 'javascript'],
    'requirements': [{'id': 'R1', 'text': 'a game', 'kind': 'functional'}],
    'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'plays'}]})
OK_PROBE = {'ok': True, 'findings': [], 'measures': {}}


def version(code=MINIMAL, owner=False) -> dict:
    """A version the free builder made, with generated art (a hero, one sprite), as the build writes it."""
    s = B.FreeState(build_id='bld_1', owner=owner)
    s.request = 'x'
    repo = {f.path: f.content for f in B._patch(s, ('t', 'en', 'old notes', code))}
    repo.update({'assets/148ai-hero-1.png': HERO, 'assets/148ai-sprite-bat.png': BAT,
                 B.ART_FILE: json.dumps({'schema': '148ai.free-game-art/1', 'roles': [{'role': 'bat', 'kind': 'enemy', 'source': 'google', 'path': 'assets/148ai-sprite-bat.png'}],
                                         'fallbacks': []})})
    page = build_page(code, title='t', lang='en', photos=(), art={'hero': 'assets/148ai-hero-1.png', 'stages': [], 'sprites': {'bat': 'assets/148ai-sprite-bat.png'}},
                     max_chars=B.limits_for(owner)[0])
    repo[B.PAGE_FILE] = page
    return repo


class Gateway:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def complete_json(self, **kw):
        self.calls.append(kw)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return a


def answer(code, title='t', lang='en'):
    return {'title': title, 'lang': lang, 'design_notes': 'a change', 'code': code}


class Q:
    passed, score, minimum_score, blockers = True, 90, 80, ()

    def to_dict(self):
        return {'passed': True}


class S:
    passed, findings = True, ()

    def to_dict(self):
        return {'passed': True}


class Rights:
    def assess(self, prompt, *, target_markets, evidence):
        return types.SimpleNamespace(publish_allowed=True, status='CLEAR', to_dict=lambda: {'publish_allowed': True})


def engine(gateway, probe, **kw):
    seen = kw.pop('seen', None)

    def verification(attach):
        return attach(types.SimpleNamespace())
    return GE.FreeGameEditEngine(gateway, modification_id='mod_1', verification=verification, probe=probe,
                                 quality_fn=lambda **k: Q(), security_fn=lambda repo: S(), rights_engine=Rights(), **kw)


def propose(gateway, probe=lambda page, files=None: OK_PROBE, repo=None, followup='make it say jump over the bat', **kw):
    e = engine(gateway, probe, **kw)
    return e, e.propose(spec=SPEC, repository=repo or version(), followup=followup)


class TheFlag(unittest.TestCase):
    def test_off_by_default_and_unknown_values_raise(self):
        self.assertEqual(edit_mode({}), 'off')
        self.assertFalse(edit_enabled('usr_x', {}))
        with self.assertRaises(ValueError):
            edit_mode({'OMNI_GAME_FREE_EDIT': 'all'})

    def test_owner_means_the_owners_account_only(self):
        with mock.patch('omni_prod.pricing.owner_account', side_effect=lambda a: a == 'usr_owner'):
            self.assertTrue(edit_enabled('usr_owner', {'OMNI_GAME_FREE_EDIT': 'owner'}))
            self.assertFalse(edit_enabled('usr_other', {'OMNI_GAME_FREE_EDIT': 'owner'}))
            self.assertFalse(edit_enabled('usr_owner', {'OMNI_GAME_FREE_EDIT': 'off'}))


class TheWorkersChoice(unittest.TestCase):
    def factory(self, repo, followup='x', env=None, owner=True):
        env = {'OMNI_GAME_FREE_EDIT': 'owner'} if env is None else env
        with mock.patch.dict('os.environ', env, clear=False), mock.patch('omni_prod.pricing.owner_account', return_value=owner):
            return worker_tasks.game_edit_engine_for(
                repository=repo, request={'user_id': 'u', 'followup': followup}, gateway=types.SimpleNamespace(), modification_id='mod_1', control=None,
                quality_fn=None, security_fn=None, rights_engine=None, min_quality=80)

    def test_a_free_game_with_the_flag_on_for_the_owner_gets_the_game_road(self):
        with mock.patch('omni_prod.investor_app._verification_executor'), mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', return_value=None):
            self.assertIsInstance(self.factory(version()), GE.FreeGameEditEngine)

    def test_flag_off_or_not_the_owner_or_not_a_game_is_the_general_road(self):
        self.assertIsNone(self.factory(version(), env={'OMNI_GAME_FREE_EDIT': 'off'}))
        self.assertIsNone(self.factory(version(), owner=False))
        self.assertIsNone(self.factory({'app.py': 'x'}))
        self.assertIsNone(self.factory({'app.py': 'x'}, env={'OMNI_GAME_FREE_EDIT': 'bogus'}), 'a site is never touched by the game flag, whatever its value')

    def wired(self, *, control=None, recorder=None):
        gw = types.SimpleNamespace(recorder=recorder) if recorder is not None else types.SimpleNamespace()
        with mock.patch.dict('os.environ', {'OMNI_GAME_FREE_EDIT': 'owner'}, clear=False), mock.patch('omni_prod.pricing.owner_account', return_value=True), \
                mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', return_value=None):
            return worker_tasks.game_edit_engine_for(
                repository=version(), request={'user_id': 'u', 'followup': 'x'}, gateway=gw, modification_id='mod_1', control=control,
                quality_fn=None, security_fn=None, rights_engine=None, min_quality=80)

    def test_the_real_chain_of_the_worker_has_the_games_own_stage_in_it(self):
        from omni_prod.behavior_acceptance import find_in_chain
        e = self.wired()
        probe = B.FreeProbeExecutor(None, None)
        chain = e.executor_wrapper(e.verification(probe.attach))
        self.assertIs(find_in_chain(chain, B.FreeProbeExecutor), probe, 'the page is played inside the verification chain: game_stage reaches _verification_executor')

    def test_the_stop_order_wraps_the_chain_outside_and_the_recorder_inside(self):
        from omni_prod.attempt_ledger import RecordingExecutor
        from omni_prod.build_control import ControlledExecutor
        e = self.wired(control=MagicMock(), recorder=MagicMock())
        chain = e.executor_wrapper(e.verification(B.FreeProbeExecutor(None, None).attach))
        self.assertIsInstance(chain, ControlledExecutor)
        self.assertIsInstance(chain._inner, RecordingExecutor)
        bare = self.wired().executor_wrapper(types.SimpleNamespace())
        self.assertNotIsInstance(bare, ControlledExecutor, 'no control, no wrapper')

    def test_the_owner_flag_and_three_repair_rounds_reach_the_engine(self):
        e = self.wired()
        self.assertTrue(e.owner, 'the owner\'s game is not cut at the 60,000 characters of every other account')
        self.assertEqual(e.max_repair_rounds, 3)

    def test_a_flag_value_nobody_knows_raises_for_a_game(self):
        with self.assertRaises(ValueError):
            self.factory(version(), env={'OMNI_GAME_FREE_EDIT': 'bogus'})

    def test_a_screenshot_fix_keeps_its_own_road(self):
        from omni_prod import shot_fix as SF
        self.assertIsNone(self.factory(version(), followup=f'{SF.REF_MARK}p:abc'))

    def test_a_site_is_not_a_free_game(self):
        self.assertFalse(GE.is_free_game({'app.py': 'x', 'index.html': '<html>'}))
        broken = version()
        broken[B.NOTES_FILE] = 'not json'
        self.assertFalse(GE.is_free_game(broken))
        self.assertTrue(GE.is_free_game(version()))


class TheChange(unittest.TestCase):
    def test_the_model_gets_the_whole_code_and_the_change(self):
        g = Gateway(answer(CHANGED))
        propose(g)
        user = json.loads(g.calls[0]['user'])
        self.assertEqual(user['current_code'], MINIMAL)
        self.assertEqual(user['change_request'], 'make it say jump over the bat')
        self.assertEqual(user['existing_art']['sprite_roles'], ['bat'])
        self.assertTrue(user['existing_art']['hero'])
        self.assertIn('raised, and only when the stage is drawn with Studio.art.backdrop(c, g, g.stage(i)) given g itself', user['existing_art']['use'])

    def test_a_good_change_is_a_candidate_with_the_page_made_by_code(self):
        e, out = propose(Gateway(answer(CHANGED)))
        self.assertEqual(out.status, 'ready_for_review')
        self.assertEqual(out.kind, 'game_edit')
        self.assertTrue(out.billable)
        cand = out.candidate_repository
        self.assertEqual(cand[B.CODE_FILE], CHANGED)
        self.assertEqual(cand[B.PAGE_FILE], build_page(CHANGED, title='t', lang='en', photos=(),
                                                       art={'hero': 'assets/148ai-hero-1.png', 'stages': [], 'sprites': {'bat': 'assets/148ai-sprite-bat.png'}, 'kinds': {'bat': 'enemy'}}))      # kinds: read from the base's art.json, as the probe's rebuild does (#883)
        self.assertIn('Tap to jump over the bat', cand[B.PAGE_FILE])
        self.assertIs(out.candidate_spec, SPEC)

    def test_every_picture_and_file_the_change_did_not_touch_is_carried_unchanged(self):
        old = version()
        _e, out = propose(Gateway(answer(CHANGED)), repo=old)
        cand = out.candidate_repository
        self.assertEqual(cand['assets/148ai-hero-1.png'], HERO)
        self.assertEqual(cand['assets/148ai-sprite-bat.png'], BAT)
        self.assertEqual({p for p in old if p not in cand}, set())
        self.assertEqual({p for p in cand if cand[p] != old.get(p)}, {B.CODE_FILE, B.PAGE_FILE, B.NOTES_FILE})

    def test_the_design_notes_a_change_replaces_are_kept(self):
        _e, out = propose(Gateway(answer(CHANGED)))
        notes = json.loads(out.candidate_repository[B.NOTES_FILE])
        self.assertEqual(notes['design_notes'], 'a change')
        self.assertEqual(notes['design_notes_history'], ['old notes'])

    def test_no_picture_is_asked_for_and_only_the_model_is_called(self):
        g = Gateway(answer(CHANGED))
        e, _out = propose(g)
        self.assertEqual(len(g.calls), 1)
        self.assertIsNone(e.state.art_plan)
        self.assertIsNone(e.state.art)

    def test_a_role_the_new_code_draws_is_listed_as_a_fallback_not_asked(self):
        code = CHANGED + "\ng.drawSprite(c, 'ghost', 1, 2, 3, {}, function () {});"
        _e, out = propose(Gateway(answer(code)))
        art = json.loads(out.candidate_repository[B.ART_FILE])
        self.assertEqual(art['fallbacks'], ['ghost'])
        self.assertEqual([r['role'] for r in art['roles']], ['bat', 'ghost'])
        self.assertNotIn('assets/148ai-sprite-ghost.png', out.candidate_repository)

    def test_the_same_code_is_no_candidate_and_not_billed(self):
        _e, out = propose(Gateway(answer(MINIMAL)))
        self.assertEqual(out.status, 'failed')
        self.assertTrue(out.gates.passed)
        self.assertFalse(out.billable)

    def test_code_the_guard_refuses_never_becomes_a_candidate(self):
        g = Gateway(answer(MINIMAL + "\nfetch('https://evil.example/');"))
        _e, out = propose(g)
        self.assertEqual((out.status, out.gates.blocking_gate), ('failed', 'verification'))
        self.assertFalse(out.billable)
        self.assertIn('network', ' '.join(f.message for f in out.report.failures))
        self.assertIn('refused-game', out.candidate_repository[B.PAGE_FILE], 'the page of refused code is the unplayable one, never a page that runs it')
        self.assertGreaterEqual(len(g.calls), 2, 'the model was told what was refused')

    def test_a_game_the_probe_fails_is_repaired_and_when_it_stays_failed_it_is_not_delivered(self):
        failing = {'ok': False, 'measures': {}, 'findings': [{'kind': 'page_error', 'where': 'computer', 'message': 'boom'}]}
        g = Gateway(answer(CHANGED))
        _e, out = propose(g, probe=lambda page, files=None: failing)
        self.assertEqual(out.status, 'failed')
        self.assertEqual(out.gates.blocking_gate, 'verification')
        self.assertFalse(out.billable)
        self.assertGreater(out.repair_rounds, 0)
        self.assertTrue(any('findings' in json.loads(c['user']) for c in g.calls[1:]))

    def test_a_probe_that_passes_after_one_repair_delivers(self):
        results = iter([{'ok': False, 'measures': {}, 'findings': [{'kind': 'page_error', 'where': 'computer', 'message': 'boom'}]}, OK_PROBE])
        _e, out = propose(Gateway(answer(CHANGED), answer(CHANGED.replace('jump', 'hop'))), probe=lambda page, files=None: next(results))
        self.assertEqual(out.status, 'ready_for_review')
        self.assertEqual(out.repair_rounds, 1)

    def test_the_quality_gate_of_the_modification_engine_blocks_a_change(self):
        e = engine(Gateway(answer(CHANGED)), lambda page, files=None: OK_PROBE)
        e.gates.quality_fn = lambda **k: types.SimpleNamespace(passed=False, score=10, minimum_score=80, blockers=('x',), to_dict=lambda: {})
        out = e.propose(spec=SPEC, repository=version(), followup='make it say jump over the bat')
        self.assertEqual((out.status, out.gates.blocking_gate), ('failed', 'quality'))

    def test_a_game_over_16000_characters_reaches_the_model_whole_in_every_round(self):
        big = MINIMAL + '\n' + '// padding of a real game\n' * 1500           # ~38,000 characters: the general road shows the model only files under 16,000
        self.assertGreater(len(big), 30000)
        failing = {'ok': False, 'measures': {}, 'findings': [{'kind': 'page_error', 'where': 'computer', 'message': 'boom'}]}
        results = iter([failing, OK_PROBE])
        g = Gateway(answer(big.replace('Tap to play it now', 'Tap to jump')), answer(big.replace('Tap to play it now', 'Tap to hop')))
        _e, out = propose(g, repo=version(big), probe=lambda page, files=None: next(results))
        self.assertEqual(out.status, 'ready_for_review')
        sent = [json.loads(c['user']) for c in g.calls]
        self.assertEqual(sent[0]['current_code'], big)
        self.assertEqual(sent[1]['current_code'], big.replace('Tap to play it now', 'Tap to jump'), 'the repair round gets the whole code of the round before, not a cut')

    def test_a_stale_art_row_of_an_earlier_round_does_not_survive_the_repair(self):
        ghost = CHANGED + "\ng.drawSprite(c, 'ghost', 1, 2, 3, {}, function () {});"
        results = iter([{'ok': False, 'measures': {}, 'findings': [{'kind': 'page_error', 'where': 'computer', 'message': 'boom'}]}, OK_PROBE])
        old = version()
        _e, out = propose(Gateway(answer(ghost), answer(CHANGED)), repo=old, probe=lambda page, files=None: next(results))
        self.assertEqual((out.status, out.repair_rounds), ('ready_for_review', 1))
        self.assertEqual(out.candidate_repository[B.ART_FILE], old[B.ART_FILE], 'round 2 draws no ghost: the file is the version\'s own again')

    def test_the_design_notes_history_is_bounded(self):
        repo = version()
        notes = json.loads(repo[B.NOTES_FILE])
        notes['design_notes_history'] = [f'n{i}' for i in range(GE.HISTORY_ENTRIES + 5)]
        notes['design_notes'] = 'x' * (GE.HISTORY_CHARS + 500)
        repo[B.NOTES_FILE] = json.dumps(notes)
        _e, out = propose(Gateway(answer(CHANGED)), repo=repo)
        kept = json.loads(out.candidate_repository[B.NOTES_FILE])['design_notes_history']
        self.assertEqual(len(kept), GE.HISTORY_ENTRIES)
        self.assertEqual(len(kept[-1]), GE.HISTORY_CHARS)
        self.assertEqual(kept[-2], f'n{GE.HISTORY_ENTRIES + 4}')

    def test_an_owner_game_over_60000_characters_passes_and_another_account_is_refused(self):
        big = MINIMAL + '\n' + '// padding of a real game\n' * 3000          # ~78,000: over the 60,000 of every other account
        self.assertGreater(len(big), 70000)
        _e, out = propose(Gateway(answer(big + '// x')), repo=version(big, owner=True), owner=True)
        self.assertEqual(out.status, 'ready_for_review')
        _e, out = propose(Gateway(answer(big + '// x')), repo=version(big, owner=True), owner=False)
        self.assertEqual(out.status, 'failed')

    def test_a_version_that_is_not_a_free_game_is_refused(self):
        with self.assertRaises(ValueError):
            propose(Gateway(answer(CHANGED)), repo={'app.py': 'x'})

    def test_an_empty_change_is_refused(self):
        with self.assertRaises(ValueError):
            propose(Gateway(answer(CHANGED)), followup='   ')


class FakeJobs:
    def __init__(self):
        self.request = {'project_id': 'p', 'user_id': 'u1', 'source_version_id': 'v1', 'followup': 'make it say jump over the bat', 'target_markets': ('US',), 'rights_evidence': []}
        self.done = []

    def get_request(self, _id):
        return self.request

    def transition_running(self, _id):
        return True

    def complete(self, _id, **kw):
        self.done.append(kw)
        return True


class TheWorkerRoad(unittest.TestCase):
    def run_job(self, factory, repo):
        jobs = FakeJobs()
        ws = MagicMock()
        ws.get.return_value = types.SimpleNamespace(repository=lambda: dict(repo))
        spec_repo = types.SimpleNamespace(get=lambda v, p: SPEC)
        general = []

        class Executor:
            def execute(self, *, repository, spec):
                general.append('executor')
                return ExecutionReport(True)

        class Evolver:
            def evolve(self, *, spec, repo_summary, followup):
                general.append('evolver')
                from omni_prod.repository_patch import parse_patch
                return spec, parse_patch({'files': [{'path': 'new.txt', 'content': 'x'}]})

        class Classifier:
            def classify(self, *, spec, followup):
                general.append('classifier')
                from omni_prod.change_policy import ChangeAssessment
                return ChangeAssessment('change_request', 'r', (), True)

        gateway = types.SimpleNamespace(state=types.SimpleNamespace(external_spend_usd=Decimal('0'), external_calls=0))
        status = worker_tasks._run_modification_job(
            'mod_1', jobs=jobs, spec_repo=spec_repo, workspace=ws, subscriptions=MagicMock(),
            components_factory=lambda: (Classifier(), None, Evolver(), Executor(), gateway),
            quality_fn=lambda **k: Q(), security_fn=lambda r: S(), rights_engine=Rights(), game_edit_factory=factory)
        return status, jobs, general

    def test_with_no_game_engine_the_general_road_runs_exactly_as_before(self):
        status, jobs, general = self.run_job(lambda **kw: None, version())
        self.assertEqual(status, 'READY_FOR_REVIEW')
        self.assertEqual(general[0], 'classifier')
        self.assertIn('evolver', general)
        self.assertNotIn('kind', jobs.done[-1]['evidence_json'])

    def test_without_a_factory_it_is_the_same(self):
        status, _jobs, general = self.run_job(None, version())
        self.assertEqual((status, general[0]), ('READY_FOR_REVIEW', 'classifier'))

    def test_a_game_engine_replaces_the_general_one_and_its_candidate_is_saved_for_review(self):
        e = engine(Gateway(answer(CHANGED)), lambda page, files=None: OK_PROBE)
        status, jobs, general = self.run_job(lambda **kw: e, version())
        self.assertEqual(status, 'READY_FOR_REVIEW')
        self.assertEqual(general, [], 'neither the classifier nor the evolver of the general road ran')
        final = jobs.done[-1]
        self.assertEqual(final['candidate_repository'][B.CODE_FILE], CHANGED)
        self.assertEqual(final['evidence_json']['kind'], 'game_edit')
        self.assertEqual(final['classification'], 'change_request')
        self.assertTrue(final['billable'])

    def test_the_motion_pass_gets_the_game_roads_own_chain(self):
        e = engine(Gateway(answer(CHANGED)), lambda page, files=None: OK_PROBE)
        with mock.patch('omni_prod.visual_qa.motion_after_saved_version', return_value={'ran': False}) as motion:
            self.run_job(lambda **kw: e, version())
        self.assertIs(motion.call_args[0][0], e.executor, 'the pass runs on the chain the game engine built, not on the general road\'s')
        self.assertIsNotNone(e.executor)

    def test_a_game_change_that_changed_nothing_ends_failed_with_the_no_change_code(self):
        e = engine(Gateway(answer(MINIMAL)), lambda page, files=None: OK_PROBE)
        status, jobs, _general = self.run_job(lambda **kw: e, version())
        self.assertEqual(status, 'FAILED')
        self.assertEqual(jobs.done[-1]['error_code'], worker_tasks.NO_CHANGE_PRODUCED)
        self.assertFalse(jobs.done[-1]['billable'])


if __name__ == '__main__':
    unittest.main()
