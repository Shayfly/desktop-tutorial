"""Warehouse 155's browser checks stay where a skip fails (2026-11-28): tests/test_channels_browser.py draws every channel in
a real Chromium only with a browser, and v24-ci has none. browser-python's `channels` job (a job of its own, shaped like
`game-kit`; the `browser-python` job's cap is unchanged) runs them, fails on a skip, and runs the browser-only controls."""
from __future__ import annotations

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
JOBS = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))['jobs']
JOB = JOBS['channels']
STEPS = {s.get('name'): s for s in JOB['steps']}


class TheChannelsAreDrawnInCI(unittest.TestCase):
    def test_the_job_runs_the_browser_tests_and_a_skip_fails_it(self):
        self.assertIn('tests/test_channels_browser.py', STEPS['Channel tests']['run'].split())
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('channels.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_browser_controls_run_there(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertIn('run_negative_controls.py channel_links', step['run'])

    def test_the_steps_fit_inside_the_job(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])

    def test_the_browser_python_job_cap_is_not_raised(self):
        self.assertEqual(JOBS['browser-python']['timeout-minutes'], 34)


if __name__ == '__main__':
    unittest.main()
