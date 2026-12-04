"""A game build runs the production verification chain (production 2026-12-02, bld_9f402362).

Found in the stored build: its engine's executor was game_probe ALONE (worker_tasks.game_engine_for dropped the chain that
investor_app._verification_executor builds). So the consistency gate, the dependency gate, the sandbox build and verify, the
preview start and the visual check never ran, the release policy read preview_starts, behavioural_acceptance and
visual_layout as NOT_RUN, and the build failed at the quality gate with the design contract (a web page's) held in its spec
and untraced by any game check (traceability 66%).

Real path: worker_tasks.game_engine_for builds the engine as the worker does; the sandbox runner's HTTP endpoint is the only
stand-in (the real request policy validates every request, helpers of tests/test_game_probe_sandbox.py); the report is
worker_tasks.release_quality_report, the production function. Mutations: negative_controls/game_verification_chain.json."""
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.release_policy import NOT_RUN, PASS
from tests.test_game_probe_sandbox import _Response, env, game_repository, runner, spec

OK_PLAY = 'OMNI_GAME_PROBE ' + json.dumps({'ok': True, 'findings': [], 'measures': {'computer': {}, 'phone': {}}})
OK_VISUAL = 'OMNI_VISUAL_QA ' + json.dumps({'findings': [], 'controls': 6, 'text_elements': 9})
RUNNER = dict(OMNI_OUTPUT_GAME='owner', OMNI_SANDBOX_RUNNER_URL='http://sandbox-runner:8010', OMNI_SANDBOX_SHARED_SECRET='s' * 40)


class Jobs:
    def get_request(self, build_id):
        return {'user_id': OWNER_ACCOUNT_ID, 'build_contract': {'output_family': 'game'}}


def answering(stdout_of, seen):
    """The runner's endpoint: what each staged script prints is `stdout_of(script name)`; every request is recorded."""
    really = runner([])          # the manifest's own verify command (python -m unittest test_game) is really run, on the repository sent

    def urlopen(req, timeout=None):
        payload = json.loads(req.data.decode())
        script = next((a for a in payload['argv'] if a.startswith('.omni/_sandbox/')), None)
        if script is None:
            seen.append(payload['argv'][-1])
            return really(req, timeout)
        seen.append(script.rsplit('/', 1)[-1])
        return _Response(json.dumps({'returncode': 0, 'stdout': stdout_of(script.rsplit('/', 1)[-1]), 'stderr': ''}).encode())
    return urlopen


def all_pass(name):
    return {'game_probe.py': OK_PLAY, 'visual_qa.py': OK_VISUAL}.get(name, '')


def built_engine(urlopen):
    from omni_prod.worker_tasks import game_engine_for
    with env(**RUNNER), mock.patch('omni_prod.remote_sandbox.request.urlopen', urlopen):
        return game_engine_for(Jobs(), 'bld_1', object(), gateway=None)


def report_of(engine, played, repo):
    """The release policy's report of what the chain recorded, built by the production function."""
    from omni_prod.worker_tasks import release_quality_report
    ok = SimpleNamespace(passed=True, score=90, minimum_score=80)
    result = SimpleNamespace(status='ready' if played.passed else 'failed', spec=spec(), repository=repo, report=played)
    return release_quality_report('bld_1', engine, None, result, ok, ok, SimpleNamespace(publish_allowed=True))


class TheGameGoesThroughTheProductionChain(unittest.TestCase):
    def test_every_stage_of_the_chain_is_in_the_game_engines_executor(self):
        from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
        from omni_prod.browser_probe import BrowserFlowExecutor
        from omni_prod.consistency_gate import ConsistencyGateExecutor
        from omni_prod.dependency_policy import DependencyGateExecutor
        from omni_prod.game_kit.builder import GameProbeExecutor
        from omni_prod.preview_smoke import PreviewReadyExecutor
        from omni_prod.verification_group import VerificationGroup
        from omni_prod.visual_qa import VisualQAExecutor
        engine = built_engine(answering(all_pass, []))
        chain = find_in_chain(engine.executor, VerificationGroup) or engine.executor._inner
        self.assertIsInstance(chain, VerificationGroup)
        self.assertEqual([type(s) for s in chain._stages], [PreviewReadyExecutor, GameProbeExecutor, VisualQAExecutor])
        for cls in (ConsistencyGateExecutor, DependencyGateExecutor, PreviewReadyExecutor, GameProbeExecutor, VisualQAExecutor):
            self.assertIsNotNone(find_in_chain(engine.executor, cls), f'{cls.__name__} is not in the game build\'s chain')
        for cls in (BehaviorAcceptanceExecutor, BrowserFlowExecutor):    # a site's HTTP plan and form click-through: game_probe plays instead
            self.assertIsNone(find_in_chain(engine.executor, cls))

    def test_a_played_game_runs_every_stage_and_the_report_has_no_stage_not_run(self):
        seen = []
        engine = built_engine(answering(all_pass, seen))
        repo, _ = game_repository()
        played = engine.executor.execute(repository=repo, spec=spec())
        self.assertTrue(played.passed, [f.message for f in played.failures])
        self.assertEqual([s for s in dict.fromkeys(seen) if s.endswith('.py')], ['preview_smoke.py', 'game_probe.py', 'visual_qa.py'])
        self.assertEqual(seen[0], 'test_game')    # the manifest's verify command ran first: the sandbox threshold
        report = report_of(engine, played, repo)
        rows = {c.check: c.status for c in report.checks}
        for check in ('cross_file_consistency', 'dependency_allowlist', 'sandbox_build_and_tests', 'preview_starts', 'behavioural_acceptance', 'browser_flow',
                      'visual_layout_desktop_mobile'):
            self.assertEqual(rows[check], PASS, f'{check}: {rows[check]}')
        self.assertEqual([c['check'] for c in report.to_dict()['not_run']], ['qa_review'])      # the only one: no model review of a game

    def test_a_game_the_probe_could_not_play_is_not_run_by_name_never_passed(self):
        engine = built_engine(answering(lambda name: OK_VISUAL if name == 'visual_qa.py' else '', []))   # the probe prints no result
        repo, _ = game_repository()
        with mock.patch('time.sleep'):
            played = engine.executor.execute(repository=repo, spec=spec())
        self.assertFalse(played.passed)
        self.assertIn('NOT_RUN', played.failures[0].message)
        rows = {c.check: c.status for c in report_of(engine, played, repo).checks}
        self.assertEqual((rows['behavioural_acceptance'], rows['browser_flow']), (NOT_RUN, NOT_RUN))

    def test_a_game_that_fails_a_probe_finding_fails_the_chain(self):
        bad = 'OMNI_GAME_PROBE ' + json.dumps({'ok': False, 'findings': [{'kind': 'never_scores', 'where': 'computer', 'message': 'no score'}], 'measures': {}})
        engine = built_engine(answering(lambda name: {'game_probe.py': bad, 'visual_qa.py': OK_VISUAL}.get(name, ''), []))
        repo, _ = game_repository()
        played = engine.executor.execute(repository=repo, spec=spec())
        self.assertFalse(played.passed)
        self.assertIn('never_scores', ' '.join(f.message for f in played.failures))
        rows = {c.check: c.status for c in report_of(engine, played, repo).checks}
        self.assertEqual(rows['behavioural_acceptance'], 'FAIL')

    def test_a_visual_check_that_cannot_run_is_named_in_the_same_round(self):
        engine = built_engine(answering(lambda name: OK_PLAY if name == 'game_probe.py' else '', []))   # the visual script prints nothing
        repo, _ = game_repository()
        played = engine.executor.execute(repository=repo, spec=spec())
        self.assertFalse(played.passed)
        self.assertIn('VISUAL', ' '.join(f.acceptance_id for f in played.failures) + ' '.join(f.message for f in played.failures))
        rows = {c.check: c.status for c in report_of(engine, played, repo).checks}
        self.assertEqual(rows['visual_layout_desktop_mobile'], NOT_RUN)
        self.assertEqual(rows['behavioural_acceptance'], PASS)     # the stages report together: the game was still played


class AGameWithASandboxAndNoChainIsRefused(unittest.TestCase):
    def test_game_engine_raises_instead_of_leaving_the_stages_out(self):
        from omni_prod.game_kit.builder import game_engine
        with self.assertRaises(ValueError) as caught:
            game_engine(mock.Mock(), build_id='bld_x', sandbox=object())
        self.assertIn('verification chain', str(caught.exception))


class TheWebDesignContractIsNotAGamesCriterion(unittest.TestCase):
    """The worker installs G-APPLE on every build; its contract adds DESIGN-CONTRACT to the spec ("GET / contains
    --color-primary"), a criterion no game check traces (bld_9f402362: traceability 66%, score 72 of 80)."""

    def run_job(self, *, game):
        """The production job through the BuildHarness. Whether a stored contract says `game` is is_game_build's own business
        (tests/test_game_planner_rollout.py compiles and verifies a real game contract); here it is the worker's answer."""
        from tests.test_m3_preview_logic import BuildHarness
        h = BuildHarness()
        with mock.patch('omni_prod.game_kit.builder.is_game_build', return_value=game):
            h.run()
        return h

    def test_a_game_build_says_the_gate_is_not_applicable_and_installs_no_contract(self):
        from omni_prod.g_apple import ContractArchitect
        h = self.run_job(game=True)
        self.assertEqual(h.final['evidence_json']['g_apple']['mode'], 'not_applicable')
        self.assertNotIsInstance(h.engine.architect, ContractArchitect)

    def given_to_the_generator(self, **install_kw):
        """The real build loop with the real install: the spec the generator is given."""
        from omni_prod import g_apple as A
        from omni_prod.autonomous_core import AutonomousProductEngine
        from tests.test_g_apple_contract_carried import PROMPT, Architect, Executor, Generator
        generator = Generator()
        engine = AutonomousProductEngine(architect=Architect(), generator=generator, executor=Executor(), repairer=None,
                                         max_repair_rounds=0)
        with mock.patch.dict('os.environ', {}, clear=False):
            __import__('os').environ.pop('OMNI_GATE_APPLE', None)
            engine.build(A.install(engine, prompt=PROMPT, **install_kw))
        return generator.specs[0], A.report(engine)

    def test_the_spec_a_games_generator_is_given_has_no_design_contract_criterion(self):
        from omni_prod import g_apple as A
        spec_given, report = self.given_to_the_generator(applicable=False)
        self.assertNotIn(A.CONTRACT_REQUIREMENT, [a.id for a in spec_given.acceptance])
        self.assertEqual(report['mode'], 'not_applicable')

    def test_the_same_install_on_a_site_adds_it(self):          # the control that makes the test above mean something
        from omni_prod import g_apple as A
        spec_given, _ = self.given_to_the_generator()
        self.assertIn(A.CONTRACT_REQUIREMENT, [a.id for a in spec_given.acceptance])

    def test_a_site_build_keeps_the_gate(self):
        h = self.run_job(game=False)
        self.assertNotEqual(h.final['evidence_json']['g_apple']['mode'], 'not_applicable')


if __name__ == '__main__':
    unittest.main()
