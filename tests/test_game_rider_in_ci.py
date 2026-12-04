"""The rider kind's browser checks stay where a skip fails (game plan G4a): tests/test_game_rider.py plays the rider page in
Chromium and skips without Python playwright, which v24-ci does not install. browser-python's `game-rider` job runs it,
fails on a skip, and runs the rider's browser-only controls; its steps fit inside its own cap, and browser-python's own cap
is not raised for it."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['game-rider']
STEPS = {s.get('name'): s for s in JOB['steps']}
SPEC = ROOT / 'tests' / 'negative_controls' / 'game_rider.json'


class TheRiderIsPlayedInCI(unittest.TestCase):
    def test_the_job_runs_the_rider_tests_and_a_skip_fails_it(self):
        self.assertIn('tests/test_game_rider.py', STEPS['Rider tests']['run'].split())
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('rider.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_browser_controls_run_there_and_only_the_declared_ones(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertEqual(step['env']['NC_SCOPE'], 'declared')
        self.assertEqual(step['run'].strip(), 'python scripts/run_negative_controls.py game_rider')
        browser = [c['id'] for c in json.loads(SPEC.read_text(encoding='utf-8'))['controls'] if 'browser' in c.get('envs', ())]
        self.assertEqual(browser, ['NCB1', 'NCB2', 'NCB3', 'NCB4', 'NCB5', 'NCB6', 'NCB7', 'NCB8'])

    def test_the_steps_fit_inside_the_job_and_browser_pythons_cap_is_unchanged(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])
        self.assertEqual(WORKFLOW['jobs']['browser-python']['timeout-minutes'], 34)


if __name__ == '__main__':
    unittest.main()
