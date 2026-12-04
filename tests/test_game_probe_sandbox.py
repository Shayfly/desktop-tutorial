"""The worker host has no browser, so the game is played in the sandbox runner's BROWSER profile -- the road the site's browser probe
takes (omni_prod.sandbox_script.staged_script + RemoteSandboxRepositoryExecutor._run), not a parallel system (law 9).

The seam is the real one: the real request policy validates the request. Here the runner's HTTP endpoint answers with canned
results (the executor's reading of them); the staged script is really executed in a Chromium by a stand-in for that endpoint in
tests/test_game_kit.py (TheGameIsPlayedInTheBrowserSandbox), the file the browser job runs without skips, which uses the helpers
below. Mutations: negative_controls/game_probe_sandbox.json (and game_kit.json NC14, NC15 for the browser tests)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from omni_prod.pricing import OWNER_ACCOUNT_ID

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = json.loads((ROOT / 'omni_prod/game_kit/samples/runner.json').read_text(encoding='utf-8'))


def env(**kw):
    base = {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_OUTPUT_', 'OMNI_GAME_', 'OMNI_SANDBOX'))}
    base.update(kw)
    return mock.patch.dict(os.environ, base, clear=True)


class _Response:
    def __init__(self, data):
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return self._data


def runner(requests, *, execute=True, answer=None):
    """A stand-in for the sandbox runner's HTTP endpoint. It records the request; with `execute` it does what the runner does
    (writes the snapshot, runs the argv in it) in a temporary directory with this machine's Python and Chromium."""
    from omni_prod.repository_assets import file_bytes

    def urlopen(req, timeout=None):
        payload = json.loads(req.data.decode())
        requests.append(payload)
        if answer is not None:
            return _Response(json.dumps(answer(payload)).encode())
        with tempfile.TemporaryDirectory() as d:
            for rel, content in payload['repository'].items():
                p = Path(d) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(file_bytes(rel, content))
            r = subprocess.run([sys.executable, *payload['argv'][1:]], cwd=d, capture_output=True, text=True, timeout=240,
                               env={k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME')})
        return _Response(json.dumps({'returncode': r.returncode, 'stdout': r.stdout, 'stderr': r.stderr}).encode())
    return urlopen


def remote(urlopen):
    from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
    return RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://sandbox-runner:8010', 's' * 40), urlopen=urlopen)


def game_repository():
    """What the engine's generator hands the executor: game.json, index.html and the images (procedural art), from the real builder."""
    from omni_prod.game_kit.builder import GameState, _definition_from_model, _patch
    state = GameState(build_id='bld_probe')

    class Gateway:
        def complete_json(self, **kw):
            return {'definition': SAMPLE, 'art_theme': 'a desert'}
    defn, theme = _definition_from_model(Gateway(), state, {'customer_request': 'a runner'})
    patch = _patch(state, defn, theme)
    return {f.path: f.content for f in patch}, defn


def executor_over(urlopen):
    from omni_prod.game_kit.builder import GameProbeExecutor
    return GameProbeExecutor(sandbox=remote(urlopen))


def spec():
    from omni_prod.game_kit.builder import GameArchitect, GameState
    return GameArchitect(GameState(build_id='bld_probe')).create_spec('a runner game')


class TheGameIsPlayedInTheBrowserSandbox(unittest.TestCase):
    def test_the_request_is_a_browser_profile_script_run_the_real_policy_accepts(self):
        requests = []
        ok = {'returncode': 0, 'stdout': 'OMNI_GAME_PROBE ' + json.dumps({'ok': True, 'findings': [], 'measures': {'computer': {}, 'phone': {}}}), 'stderr': ''}
        repo, _ = game_repository()
        report = executor_over(runner(requests, answer=lambda p: ok)).execute(repository=repo, spec=spec())
        self.assertTrue(report.passed, report.build_log)
        self.assertEqual(len(requests), 1)
        sent = requests[0]
        self.assertEqual(sent['profile'], 'browser')
        self.assertEqual(sent['argv'], ['python', '.omni/_sandbox/game_probe.py'])          # one line: the J2 policy refuses newlines
        script = sent['repository']['.omni/_sandbox/game_probe.py']
        compile(script, 'game_probe.py', 'exec')                                              # the staged text is a program
        self.assertIn('def probe_dir(', script)
        self.assertNotRegex(script, r'(?m)^from __future__')            # the stager's prelude comes first, so none may follow
        self.assertIn('index.html', sent['repository'])
        self.assertIn('game.json', sent['repository'])

    def test_a_result_that_says_it_failed_comes_back_as_the_probes_findings(self):
        findings = [{'kind': 'input_ignored', 'where': 'computer', 'message': 'a key did not change the game'},
                    {'kind': 'no_touch_controls', 'where': 'phone', 'message': '0 usable'}]
        out = {'returncode': 0, 'stdout': 'OMNI_GAME_PROBE ' + json.dumps({'ok': False, 'findings': findings, 'measures': {}}), 'stderr': ''}
        repo, _ = game_repository()
        report = executor_over(runner([], answer=lambda p: out)).execute(repository=repo, spec=spec())
        self.assertFalse(report.passed)
        self.assertEqual([(f.acceptance_id, f.message.split(' ')[0]) for f in report.failures],
                         [('BEHAVIOR', 'input_ignored'), ('BEHAVIOR', 'no_touch_controls')])

    def test_no_result_is_not_run_and_a_failure_never_a_pass(self):
        requests = []
        repo, _ = game_repository()
        with mock.patch('time.sleep'):
            report = executor_over(runner(requests, answer=lambda p: {'returncode': 1, 'stdout': '', 'stderr': 'chromium missing'})
                                   ).execute(repository=repo, spec=spec())
        self.assertFalse(report.passed)
        self.assertIn('NOT_RUN', report.failures[0].message)
        self.assertEqual(len(requests), 3)                                                    # PROBE_ATTEMPTS, as on the site path

    def test_a_result_line_does_not_override_a_failed_process(self):
        ok = 'OMNI_GAME_PROBE ' + json.dumps({'ok': True, 'findings': [], 'measures': {}})
        repo, _ = game_repository()
        report = executor_over(runner([], answer=lambda p: {'returncode': 137, 'stdout': ok, 'stderr': ''})
                               ).execute(repository=repo, spec=spec())
        self.assertFalse(report.passed)
        # the exit code is named: without it a machine with no browser also answers NOT_RUN and the test cannot tell the sandbox path
        self.assertIn('NOT_RUN', report.failures[0].message)
        self.assertIn('exited 137', report.failures[0].message)

    def test_a_runner_that_cannot_be_reached_is_not_run(self):
        def down(req, timeout=None):
            from urllib import error
            raise error.URLError('refused')
        repo, _ = game_repository()
        report = executor_over(down).execute(repository=repo, spec=spec())
        self.assertFalse(report.passed)
        self.assertIn('NOT_RUN', report.failures[0].message)
        self.assertIn('browser sandbox', report.failures[0].message)    # not the host-browser message of a machine with no browser


class TheWorkerHandsTheGameTheSandboxRunner(unittest.TestCase):
    def engine(self, **e):
        from omni_prod.worker_tasks import game_engine_for

        class Jobs:
            def get_request(self, build_id):
                return {'user_id': OWNER_ACCOUNT_ID, 'build_contract': {'output_family': 'game'}}
        with env(OMNI_OUTPUT_GAME='owner', **e):
            return game_engine_for(Jobs(), 'bld_1', object(), gateway=None)

    def test_with_a_runner_url_the_probe_runs_in_the_sandbox(self):
        from omni_prod.remote_sandbox import RemoteSandboxRepositoryExecutor
        engine = self.engine(OMNI_SANDBOX_RUNNER_URL='http://sandbox-runner:8010', OMNI_SANDBOX_SHARED_SECRET='s' * 40)
        self.assertIsInstance(engine.executor._sandbox, RemoteSandboxRepositoryExecutor)

    def test_without_one_the_probe_is_the_local_browser_as_before(self):
        self.assertIsNone(self.engine().executor._sandbox)


if __name__ == '__main__':
    unittest.main()
