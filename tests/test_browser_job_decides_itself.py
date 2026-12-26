"""browser-tests (v24-ci) decides by itself whether there is anything to run (the coordinator, 2026-12-26).

It used to wait for the job `changes`, so it entered the runner queue after every other job: in eight full runs it waited 11 to 22 minutes
and ended the CI. Now it is never skipped, so its result alone no longer says that the browser tests ran. These tests hold what replaced
the skip: the same rule as `changes`, one condition on every step, a mark written only by the last step, and a gate that asks for it."""
import importlib.util
import itertools
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
JOBS = yaml.safe_load((ROOT / '.github/workflows/v24-ci.yml').read_text(encoding='utf-8'))['jobs']
JOB, GATE = JOBS['browser-tests'], JOBS['customer-ui']
RUN, NOTHING = "steps.scope.outputs.heavy == 'true'", "steps.scope.outputs.heavy == 'false'"


def load_scope():
    spec = importlib.util.spec_from_file_location('ci_scope', ROOT / 'scripts/ci_scope.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TheJob(unittest.TestCase):
    def test_it_waits_for_no_job_and_is_never_skipped(self):
        self.assertEqual({'needs', 'if', 'continue-on-error', 'strategy', 'env', 'defaults'} & set(JOB), set())

    def test_it_reads_the_diff_by_the_same_rule_as_changes(self):
        checkout, scope = JOB['steps'][:2]
        theirs = {s.get('id') or s.get('uses'): s for s in JOBS['changes']['steps']}
        self.assertEqual(checkout, theirs['actions/checkout@v5'])
        self.assertEqual(scope['env'], theirs['scope']['env'])
        self.assertEqual(scope['run'], 'python3 scripts/ci_scope.py')
        self.assertEqual(theirs['scope']['run'], 'python scripts/ci_scope.py')
        self.assertEqual(set(scope), {'name', 'id', 'env', 'run'})
        self.assertEqual(scope['id'], 'scope')

    def test_every_step_runs_when_there_is_something_to_run(self):
        nothing, *rest = JOB['steps'][2:]
        self.assertEqual(nothing['if'], NOTHING)
        self.assertIn('::notice title=browser-tests::NOT RUN', nothing['run'])       # a run with nothing to do says so on the run's page
        self.assertGreater(len(rest), 30)
        for step in rest:
            with self.subTest(step.get('name') or step.get('uses') or step['run'][:60]):
                self.assertEqual(step.get('if'), RUN)
                self.assertNotIn('continue-on-error', step)

    def test_only_the_last_step_says_that_the_tests_ran(self):
        last = JOB['steps'][-1]
        self.assertEqual((last['id'], last['run']), ('ran', 'echo "ran=true" >> "$GITHUB_OUTPUT"'))
        self.assertEqual([s for s in JOB['steps'][:-1] if 'GITHUB_OUTPUT' in s.get('run', '') or s.get('id') == 'ran'], [])
        self.assertEqual(JOB['outputs'], {'heavy': '${{ steps.scope.outputs.heavy }}', 'ran': '${{ steps.ran.outputs.ran }}'})


class TheGate(unittest.TestCase):
    def test_it_asks_both_jobs_and_the_mark(self):
        step = GATE['steps'][-1]
        self.assertEqual(step['run'], 'python scripts/ci_scope.py --verify-job-gate')
        self.assertEqual(step['env'], {
            'SCOPE_RESULT': '${{ needs.changes.result }}', 'HEAVY': '${{ needs.changes.outputs.heavy }}',
            'TEST_RESULT': '${{ needs.browser-tests.result }}', 'TEST_HEAVY': '${{ needs.browser-tests.outputs.heavy }}',
            'TEST_RAN': '${{ needs.browser-tests.outputs.ran }}'})

    def test_two_answers_pass_and_every_other_one_fails(self):
        results, answers = ('success', 'failure', 'cancelled', 'skipped', '', None), ('true', 'false', '', None)
        passed = {c for c in itertools.product(results, answers, results, answers, answers) if load_scope().job_gate_passes(*c)}
        self.assertEqual(passed, {('success', 'true', 'success', 'true', 'true'),
                                  ('success', 'false', 'success', 'false', ''), ('success', 'false', 'success', 'false', None)})

    def test_the_real_script_from_the_diff_to_the_gate(self):
        """A repository with one commit after its base; the job's classification, then the gate, as the workflow runs them."""
        for path, ran, code in (('docs/a.md', '', 0), ('docs/a.md', 'true', 1), ('tests/a_browser.cjs', 'true', 0), ('tests/a_browser.cjs', '', 1)):
            with self.subTest(path=path, ran=ran), tempfile.TemporaryDirectory() as d:
                def git(*a):
                    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *a], cwd=d, check=True,
                                          capture_output=True, text=True).stdout.strip()
                git('init', '-q')
                git('commit', '-q', '--allow-empty', '-m', 'base')
                base, out = git('rev-parse', 'HEAD'), Path(d) / 'output'
                (Path(d) / path).parent.mkdir()
                (Path(d) / path).write_text('x\n')
                git('add', path)
                git('commit', '-q', '-m', 'change')
                script, env = [sys.executable, str(ROOT / 'scripts/ci_scope.py')], {k: v for k, v in os.environ.items() if not k.startswith('CI_')}
                subprocess.run(script, cwd=d, check=True, capture_output=True,
                               env=dict(env, CI_EVENT='pull_request', CI_BASE_SHA=base, CI_HEAD_SHA='HEAD', GITHUB_OUTPUT=str(out)))
                heavy = out.read_text().strip().removeprefix('heavy=')
                gate = subprocess.run([*script, '--verify-job-gate'], capture_output=True, text=True, env=dict(
                    env, SCOPE_RESULT='success', HEAVY=heavy, TEST_RESULT='success', TEST_HEAVY=heavy, TEST_RAN=ran))
                self.assertEqual(gate.returncode, code, gate.stdout + gate.stderr)


if __name__ == '__main__':
    unittest.main()
