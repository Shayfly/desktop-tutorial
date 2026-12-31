"""The design critic's Chromium tests run where a skip fails (2026-12-31): v24-ci installs no Python playwright, and in
browser-python's 'Browser tests' step the file ran into the step's 12 minutes (run 52850834723). It has a job of its own,
`design-critic`; that job's limits fit inside it, and browser-python's own limits are not raised for it."""
from __future__ import annotations

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['design-critic']
STEPS = {s.get('name'): s for s in JOB['steps']}


class TheDesignCriticTestsAreExecutedInCI(unittest.TestCase):
    def test_the_job_runs_the_file_on_every_pull_request_and_a_skip_fails_it(self):
        self.assertIn('pull_request', WORKFLOW.get('on') or WORKFLOW.get(True))
        run = STEPS['Design critic tests']['run']
        self.assertEqual(run.split()[-1], 'tests/test_design_critic_scroll.py')
        self.assertIn('--junitxml=critic.xml', run)
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('critic.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])
        self.assertEqual({k for k in ('if', 'needs', 'continue-on-error') if k in JOB}, set())
        for step in JOB['steps']:
            self.assertNotIn('continue-on-error', step)

    def test_the_steps_fit_inside_the_job_and_the_file_has_room(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])
        self.assertLessEqual(JOB['timeout-minutes'], 25)
        self.assertGreaterEqual(STEPS['Design critic tests']['timeout-minutes'], 12)   # 228 s locally on 4 vCPU


if __name__ == '__main__':
    unittest.main()
