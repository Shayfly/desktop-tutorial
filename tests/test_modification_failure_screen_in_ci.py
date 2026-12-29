"""The change screen's browser checks stay where a skip fails (warehouse 70, review of #574, S3):
tests/test_modification_failure_screen.py executes renderMod in Chromium and skips without Python playwright, which v24-ci
does not install. browser-python's `modification-screen` job runs it, fails on a skip, and runs the screen's browser-only
controls; its steps fit inside its own cap, and browser-python's own cap is not raised for it."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['modification-screen']
STEPS = {s.get('name'): s for s in JOB['steps']}
SPEC = ROOT / 'tests' / 'negative_controls' / 'wh70_modification_failure_words.json'


class TheChangeScreenIsExecutedInCI(unittest.TestCase):
    def test_the_job_runs_the_screen_tests_and_a_skip_fails_it(self):
        self.assertIn('tests/test_modification_failure_screen.py', STEPS['Change screen tests']['run'].split())
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('modscreen.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_browser_controls_run_there_and_only_the_declared_ones(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertEqual(step['env']['NC_SCOPE'], 'declared')
        self.assertEqual(step['run'].strip(), 'python scripts/run_negative_controls.py wh70_modification_failure_words')
        browser = [c['id'] for c in json.loads(SPEC.read_text(encoding='utf-8'))['controls'] if 'browser' in c.get('envs', ())]
        self.assertEqual(browser, ['NCB1', 'NCB2', 'NCB3', 'NCB-PS1', 'APPROVAL-USED'])

    def test_the_steps_fit_inside_the_job_and_browser_pythons_cap_is_unchanged(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])
        self.assertEqual(WORKFLOW['jobs']['browser-python']['timeout-minutes'], 34)


if __name__ == '__main__':
    unittest.main()
