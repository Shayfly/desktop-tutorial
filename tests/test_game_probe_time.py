"""The game probe's sandbox path: the build's clock gates every attempt (a probe never starts when the hard stop is nearer than
its own 150 s limit) and the game's art is staged with the page. Helpers: tests/test_game_probe_sandbox.py (the real request
policy and the real builder). Mutations: negative_controls/game_probe_sandbox.json NC11 to NC13; it has its own file so that the
host-browser mutation NC7 (which makes every test of the sandbox file fail) does not have to list these."""
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from tests.test_game_probe_sandbox import executor_over, game_repository, remote, runner, spec


class TheGamesArtGoesToTheSandboxWithTheGame(unittest.TestCase):
    """builder._play_in_sandbox stages the definition's images beside the page: without them the browser plays a game with no art."""

    def test_every_image_the_definition_names_is_in_the_request_with_its_bytes(self):
        requests = []
        ok = {'returncode': 0, 'stdout': 'OMNI_GAME_PROBE ' + json.dumps({'ok': True, 'findings': [], 'measures': {}}), 'stderr': ''}
        repo, _ = game_repository()
        paths = list((json.loads(repo['game.json']).get('art') or {}).values())    # the definition the build wrote, with its art paths
        self.assertTrue(paths, 'the sample build has no art: the test would prove nothing')
        executor_over(runner(requests, answer=lambda p: ok)).execute(repository=repo, spec=spec())
        sent = requests[0]['repository']
        for path in paths:
            self.assertIn(path, sent)
            self.assertEqual(sent[path], repo[path])


class AProbeNeverStartsWithoutTheTimeItNeeds(unittest.TestCase):
    """builder._play_in_sandbox runs up to 3 browser attempts of up to 150 s: none may start when the build's hard stop is nearer."""

    def _executor(self, requests, *, time_left=None, out_of_time=None):
        ex = executor_over(runner(requests, answer=lambda p: {'returncode': 1, 'stdout': '', 'stderr': 'no result'}))
        ex.core = mock.Mock(spec=[])
        if time_left is not None:
            ex.core.time_left = time_left
        if out_of_time is not None:
            ex.core.out_of_time = out_of_time
        return ex

    def test_with_less_time_than_a_probe_needs_nothing_is_run_and_it_says_why(self):
        requests = []
        repo, _ = game_repository()
        report = self._executor(requests, time_left=lambda: 149.0).execute(repository=repo, spec=spec())
        self.assertEqual(requests, [])
        self.assertFalse(report.passed)
        self.assertIn('NOT_RUN', report.failures[0].message)
        self.assertIn('less than 150 s remain', report.failures[0].message)

    def test_a_spent_time_budget_runs_nothing(self):
        requests = []
        repo, _ = game_repository()
        report = self._executor(requests, out_of_time=lambda: True).execute(repository=repo, spec=spec())
        self.assertEqual(requests, [])
        self.assertIn("time budget is used up", report.failures[0].message)

    def test_time_running_out_between_attempts_stops_the_retries(self):
        requests, left = [], iter([400.0, 100.0, 100.0])
        repo, _ = game_repository()
        with mock.patch('time.sleep'):
            report = self._executor(requests, time_left=lambda: next(left)).execute(repository=repo, spec=spec())
        self.assertEqual(len(requests), 1)
        self.assertIn('NOT_RUN', report.failures[0].message)
        self.assertIn('attempt 2/3 not started', report.failures[0].message)

    def test_enough_time_runs_the_attempts_as_before(self):
        requests = []
        repo, _ = game_repository()
        with mock.patch('time.sleep'):
            self._executor(requests, time_left=lambda: 900.0).execute(repository=repo, spec=spec())
        self.assertEqual(len(requests), 3)

    def test_the_real_build_control_installs_the_clock_the_game_probe_reads(self):
        from omni_prod.build_control import BuildControl, install
        from omni_prod.game_kit.builder import game_engine
        requests = []
        engine = game_engine(mock.Mock(), build_id='bld_x', sandbox=remote(runner(requests, answer=lambda p: {'returncode': 1, 'stdout': '', 'stderr': ''})),
                             verification=lambda stage: stage(object()))     # the probe alone: this test is about its clock
        inner = engine.executor
        now = [0.0]
        install(engine, mock.Mock(), BuildControl(mock.Mock(), 'bld_x', repair_until_seconds=950, stop_at_seconds=1000, clock=lambda: now[0]))
        now[0] = 900.0                                   # 100 s to the hard stop
        repo, _ = game_repository()
        report = inner.execute(repository=repo, spec=spec())
        self.assertEqual(requests, [])
        self.assertIn('less than 150 s remain', report.failures[0].message)

    def test_the_constant_is_the_sandbox_browser_profiles_timeout(self):
        from omni_prod.game_kit.builder import BROWSER_PROBE_SECONDS
        src = (Path(__file__).resolve().parents[1] / 'omni_prod' / 'sandbox_service.py').read_text()
        m = re.search(r"'browser':\s*SandboxLimits\([^)]*timeout_seconds=(\d+)", src)
        self.assertIsNotNone(m)
        self.assertEqual(BROWSER_PROBE_SECONDS, int(m.group(1)))


if __name__ == '__main__':
    unittest.main()
