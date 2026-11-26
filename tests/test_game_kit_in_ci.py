"""Warehouse 134's browser checks stay where a skip fails (2026-11-23): tests/test_game_kit.py plays the games and
plants game_probe's faults only with a browser, and v24-ci has none. browser-python's `game-kit` job runs the tests,
fails on a skip, and runs the game kit's browser-only controls; its steps fit inside its own cap."""
from __future__ import annotations

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
JOB = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))['jobs']['game-kit']
STEPS = {s.get('name'): s for s in JOB['steps']}


class TheGamesArePlayedInCI(unittest.TestCase):
    def test_the_job_runs_the_game_tests_and_a_skip_fails_it(self):
        self.assertIn('tests/test_game_kit.py', STEPS['Game tests']['run'].split())
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('games.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_browser_controls_run_there(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        lines = step['run'].strip().splitlines()
        self.assertEqual(lines, ['python scripts/run_negative_controls.py game_kit; a=$?',
                                 'NC_SCOPE=declared python scripts/run_negative_controls.py game_profile; b=$?',
                                 'exit $(( a | b ))'])

    def test_the_game_profiles_browser_controls_run_there_and_its_others_in_v24_ci(self):
        import json
        spec = json.loads((ROOT / 'tests' / 'negative_controls' / 'game_profile.json').read_text(encoding='utf-8'))
        browser = [c['id'] for c in spec['controls'] if 'browser' in (c.get('envs') or ())]
        self.assertEqual(browser, ['NC2', 'NC3', 'NC4', 'NC5', 'NC27'])
        for c in spec['controls']:
            if c['id'] in browser:      # a browser control targets only the browser tests this job runs
                self.assertTrue(all(t.startswith('tests/test_game_kit.py::TheGamesPlay') for t in c['targets']), c['id'])

    def test_the_steps_fit_inside_the_job(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])


if __name__ == '__main__':
    unittest.main()
