"""The game-build job runs the sandbox runner the way production runs it (review of #646, B1, 2026-12-04).

A game goes through the production verification chain (investor_app._verification_executor), whose stages run in the sandbox
runner. browser-python's `game-build` job therefore builds the two sandbox images and the runner and starts the runner with the
host's docker socket, and the game tests reach it over HTTP with a per-run secret. These tests keep the job equal to
infra/worker-host/docker-compose.yml (contexts, image tags, environment, volumes), so the job cannot drift into a runner that
production does not have, and keep a run without a runner loud: the test file reports NOT_RUN (a skip), which fails the job.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
JOB = yaml.safe_load((ROOT / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))['jobs']['game-build']
STEPS = {s.get('name'): s for s in JOB['steps']}
COMPOSE = yaml.safe_load((ROOT / 'infra/worker-host/docker-compose.yml').read_text(encoding='utf-8'))['services']
START = STEPS['Build the sandbox images and start the sandbox runner']['run']


class TheJobRunsTheProductionRunner(unittest.TestCase):
    def test_the_images_are_built_from_the_composes_contexts_with_its_tags(self):
        for service in ('sandbox-image', 'browser-sandbox-image'):
            spec = COMPOSE[service]
            context = os.path.normpath(os.path.join('infra/worker-host', spec['build']['context']))
            self.assertIn(f"docker build -t {spec['image']} {context}\n", START, service)
        self.assertEqual(COMPOSE['sandbox-runner']['build']['dockerfile'], 'infra/sandbox-runner/Dockerfile')
        self.assertIn('docker build -f infra/sandbox-runner/Dockerfile -t omni-sandbox-runner:ci .\n', START)

    def test_the_runner_gets_the_composes_environment_and_volumes(self):
        runner = COMPOSE['sandbox-runner']
        self.assertEqual(set(runner['environment']), {'OMNI_SANDBOX_SHARED_SECRET', 'TMPDIR', 'OMNI_SANDBOX_PARALLEL_RUNS'})
        self.assertEqual(runner['environment']['OMNI_SANDBOX_PARALLEL_RUNS'], '${OMNI_SANDBOX_PARALLEL_RUNS:-1}')   # unset here: one, the same
        self.assertIn('-e OMNI_SANDBOX_SHARED_SECRET ', START)
        self.assertIn(f"-e TMPDIR={runner['environment']['TMPDIR']} ", START)
        for volume in runner['volumes']:
            self.assertIn(f'-v {volume}', START)
        self.assertIn('/health', START)
        self.assertIn('exit 1', START)                    # a runner that never answers fails the step

    def test_the_secret_is_made_per_run_masked_and_never_printed(self):
        self.assertIn("secrets.token_hex(32)", START)      # the runner refuses a secret shorter than 32 characters
        self.assertIn('echo "::add-mask::$secret"', START)
        self.assertLess(START.index('::add-mask::'), START.index('$GITHUB_ENV'))
        for line in START.splitlines():
            if '$secret' in line and 'add-mask' not in line:
                self.assertTrue('>> "$GITHUB_ENV"' in line or 'OMNI_SANDBOX_SHARED_SECRET="$secret" docker run' in line, line)

    def test_the_tests_run_after_the_runner_and_a_skip_fails_the_job(self):
        names = [s.get('name') for s in JOB['steps']]
        self.assertLess(names.index('Build the sandbox images and start the sandbox runner'), names.index('Game build tests'))
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_steps_fit_inside_the_job(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])


class AGameBuildWithoutARunnerIsLoud(unittest.TestCase):
    def test_the_game_tests_say_not_run_without_a_runner(self):
        from tests import test_game_build_pg as T
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_SANDBOX_RUNNER_URL', None)
            self.assertIn('NOT_RUN: needs the sandbox runner', T._runner_problem() or '')
        with mock.patch.dict(os.environ, {'OMNI_SANDBOX_RUNNER_URL': 'http://127.0.0.1:1', 'OMNI_SANDBOX_SHARED_SECRET': 's' * 40}), \
                mock.patch('time.sleep'):
            self.assertIn('unreachable', T._runner_problem() or '')       # a runner that does not answer is NOT_RUN, never a pass

    def test_the_chain_without_a_runner_and_without_docker_raises(self):
        from omni_prod import investor_app
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch('shutil.which', return_value=None):
            os.environ.pop('OMNI_SANDBOX_RUNNER_URL', None)
            with self.assertRaises(RuntimeError):
                investor_app._verification_executor(None, game_stage=lambda preview: preview)


if __name__ == '__main__':
    unittest.main()
