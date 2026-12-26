from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    '148ai-intake-gates.yml',
    'intake-budget-pg.yml',
    'v11-overlay-ci.yml',
    'v24-ci.yml',
    'neon-bootstrap-ci.yml',
)


class WorkflowConcurrencyTests(unittest.TestCase):
    def test_full_ci_has_disjoint_feature_push_and_pr_triggers(self):
        for name in WORKFLOWS:
            with self.subTest(workflow=name):
                workflow = yaml.safe_load((ROOT / '.github' / 'workflows' / name).read_text(encoding='utf-8'))
                events = workflow.get('on') or workflow.get(True)
                self.assertIn('push', events)
                self.assertIn('pull_request', events)
                self.assertIsInstance(events, dict)
                self.assertEqual(events['push']['branches'], ['main', 'milestone/pre-staging-2026-10-05'])
                self.assertIn('workflow_dispatch', events)
                group = workflow['concurrency']['group']
                self.assertIn('github.workflow', group)
                self.assertIn('github.event.pull_request.number', group)
                self.assertNotIn('head.sha', group)
                self.assertEqual(workflow['concurrency']['cancel-in-progress'], "${{ github.event_name == 'pull_request' }}")

    def test_heavy_jobs_are_gated_but_security_suite_is_always_present(self):
        def read(name):
            return yaml.safe_load((ROOT / '.github/workflows' / name).read_text(encoding='utf-8'))
        jobs = read('v24-ci.yml')['jobs']
        # 2026-11-28: `test` (required) now waits for the pytest shards, so it runs `if: always()` and its first step fails
        # unless every shard succeeded: a skipped required check reads as passing, so it must never be skipped.
        self.assertEqual(jobs['test']['if'], 'always()')
        self.assertEqual(jobs['test']['needs'], 'tests-shard')
        # 2026-11-16: `light` runs on every push and blocks a deleted line with no signed declaration (the owner).
        # `test` is never skipped: a skipped required check reads as passing (an independent review found that a
        # re-run of a draft-era run would report it skipped on a ready head, so the draft skip was not carried).
        self.assertNotIn('if', jobs['light'])
        runs = [s.get('run', '') for s in jobs['light']['steps']]
        self.assertIn('scripts/test_fast.sh', runs)
        [declared] = [r for r in runs if 'deletions_declared.py "$anchor"' in r]
        self.assertTrue(declared.rstrip().endswith('python3 scripts/deletions_declared.py "$anchor"'))   # its exit code decides
        self.assertNotIn('ready_for_review', str(read('v24-ci.yml')[True]['pull_request']))
        # browser-tests decides by itself since 2026-12-26 (tests/test_browser_job_decides_itself.py)
        pg_jobs = read('intake-budget-pg.yml')['jobs']
        pg = pg_jobs['pg-tests']
        self.assertIn("needs.changes.outputs.heavy == 'true'", pg['if'])
        commands = '\n'.join(s.get('run', '') for j in ('test', 'tests-shard') for s in jobs[j]['steps'])
        for gate in ('python -m pytest -q', 'meta regression', 'agent_os.audit', 'run_hostile_static_suite.py', 'run_international_gate.py'):
            self.assertIn(gate, commands)
        self.assertTrue(any(s.get('name') == 'No test may be skipped' for s in pg['steps']))
        for gate, heavy_job in ((jobs['customer-ui'], 'browser-tests'), (pg_jobs['pg'], 'pg-tests')):
            self.assertEqual(gate['if'], '${{ !cancelled() }}')   # 2026-12-25: a cancelled run ends (GateJobsOfACancelledRun)
            self.assertEqual(gate['needs'], ['changes', heavy_job])
            step = gate['steps'][-1]
            self.assertEqual(step['run'], 'python scripts/ci_scope.py ' + ('--verify-job-gate' if heavy_job == 'browser-tests' else '--verify-gate'))
            self.assertEqual(step['env']['SCOPE_RESULT'], '${{ needs.changes.result }}')
            self.assertEqual(step['env']['TEST_RESULT'], '${{ needs.' + heavy_job + '.result }}')

    def test_changed_jobs_have_time_limits(self):
        for name in WORKFLOWS:
            d = yaml.safe_load((ROOT / '.github/workflows' / name).read_text(encoding='utf-8'))
            for job in d['jobs'].values():
                with self.subTest(workflow=name):
                    self.assertGreater(job.get('timeout-minutes', 0), 0)
                    self.assertLessEqual(job['timeout-minutes'], 25)     # 20 until 2026-12-06: validate was cancelled at 15 min (runs 12-13 min green)

    def test_fast_push_checks_cover_feature_branches(self):
        d = yaml.safe_load((ROOT / '.github/workflows/ci-fast.yml').read_text(encoding='utf-8'))
        events = d.get('on', d.get(True))
        self.assertEqual(events['push']['branches-ignore'], ['main', 'milestone/pre-staging-2026-10-05'])
        self.assertNotIn('pull_request', events)

    def test_merge_gate_cancels_stale_commit_pair(self):
        d = yaml.safe_load((ROOT / '.github/workflows/148ai-merge-candidate-review.yml').read_text(encoding='utf-8'))
        group = d['concurrency']['group']
        self.assertIn('pull_request.number', group)
        self.assertNotIn('head.sha', group)
        self.assertNotIn('base.sha', group)

    def test_stateful_operations_remain_non_cancellable(self):
        for name in ('deploy-worker.yml', 'backup-restore.yml', 'postdeploy-checks.yml', 'golden-rehearsal.yml', '148ai-registry-refresh.yml', 'registry-snapshot-review.yml'):
            d = yaml.safe_load((ROOT / '.github/workflows' / name).read_text(encoding='utf-8'))
            self.assertFalse(d['concurrency']['cancel-in-progress'], name)


class GateJobsOfACancelledRun(unittest.TestCase):
    """2026-12-25: in the 9 cancelled pull request runs of intake-budget-pg that were read, `pg` (`if: always()`) ended 18 to 108
    minutes after the last other job (51694357561: 03:31, then 04:34), and the concurrency group held the new head back."""
    REQUIRED = {('v24-ci.yml', 'test'), ('v11-overlay-ci.yml', 'validate')}   # a skipped required check reads as passing: never risked

    def jobs(self):
        for path in sorted((ROOT / '.github/workflows').glob('*.yml')):
            d = yaml.safe_load(path.read_text(encoding='utf-8'))
            events = d.get('on', d.get(True))
            if 'pull_request' in events and 'cancel-in-progress' in (d.get('concurrency') or {}):
                for name, job in d['jobs'].items():
                    yield path.name, name, job

    def test_only_the_required_gates_outlive_a_cancelled_pull_request_run(self):
        alive = {(f, n) for f, n, job in self.jobs() if 'always()' in str(job.get('if', ''))
                 and "github.event_name == 'push'" not in job['if']}
        self.assertEqual(alive, self.REQUIRED)

    def test_the_other_gates_still_run_and_decide_when_a_job_they_need_failed(self):
        """A job with `needs` and no status function in its `if` is skipped when a needed job failed: !cancelled() must stay."""
        gates = {(f, n): job for f, n, job in self.jobs() if 'cancelled()' in str(job.get('if', ''))}
        self.assertEqual(set(gates), {('v24-ci.yml', 'customer-ui'), ('intake-budget-pg.yml', 'pg'), ('browser-python.yml', 'game-free')})
        for key, job in gates.items():
            self.assertEqual(job['if'], '${{ !cancelled() }}', key)
            self.assertNotIn('continue-on-error', job, key)
            for step in job['steps']:
                self.assertFalse({'if', 'continue-on-error'} & set(step), key)


if __name__ == '__main__':
    unittest.main()
