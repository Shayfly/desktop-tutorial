"""The free-form games' browser checks stay where a skip fails: tests/test_game_free_browser.py plays the games in Chromium and skips
without Python playwright, which v24-ci does not install. browser-python's `game-free` job runs it, fails on a skip, and runs the
browser-only controls; its steps fit inside its own cap, and browser-python's own cap is not raised for it."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['game-free']
STEPS = {s.get('name'): s for s in JOB['steps']}
SPEC = ROOT / 'tests' / 'negative_controls' / 'game_free.json'


class TheFreeGamesArePlayedInCI(unittest.TestCase):
    def test_the_job_runs_the_browser_tests_and_a_skip_fails_it(self):
        self.assertIn('tests/test_game_free_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_free_art_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_hero_preview_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_free_sprites_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_free_hud_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_free_controls_look_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_free_hud_line_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_free_world_fit_browser.py', STEPS['Free game tests']['run'].split())
        self.assertIn('tests/test_game_free_sheets_browser.py', STEPS['Free game tests']['run'].split())          # the animation step (#888): without this its browser tests run in no job
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('free.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_browser_controls_run_there_and_only_the_declared_ones(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertEqual(step['env']['NC_SCOPE'], 'declared')
        self.assertEqual(step['run'].strip(), 'python scripts/run_negative_controls.py game_free.json')          # exactly this spec; the art specs have their own step and budget
        art = STEPS['Negative controls (browser, generated art)']
        self.assertEqual((art['env']['NC_ENV'], art['env']['NC_SCOPE']), ('browser', 'declared'))
        self.assertEqual(art['run'].strip(), 'python scripts/run_negative_controls.py game_free_art game_free_rights game_free_sprites game_free_world_fit game_free_sheets')          # + game_free_world_fit (#883): its browser controls run here
        browser = [c['id'] for c in json.loads(SPEC.read_text(encoding='utf-8'))['controls'] if 'browser' in c.get('envs', ())]
        self.assertEqual(browser, ['NCB1', 'NCB2', 'NCB3', 'NCB4', 'NCB5', 'NCB6', 'NCB7', 'NCB8', 'NCB9', 'NCB10', 'NCB11', 'NCB12', 'NCB13', 'NCB14', 'NCB15', 'NCB16', 'NCB17', 'NCB18', 'NCB19', 'NCB20', 'NCB21', 'NCB22', 'NCB23', 'NCB24', 'NCB25', 'NCB26', 'NCB27', 'NCB28', 'NCB29', 'NCB30', 'NCB31', 'NCB32', 'NCB33', 'NCB34', 'NCB35', 'NCB36', 'NCB37', 'NCB38', 'NCB39', 'NCB40', 'NCB41', 'NCB42', 'NCB43', 'NCB44', 'NCB45', 'NCB46', 'NCB47'])

    def test_the_hud_layer_controls_run_in_their_own_step(self):
        step = STEPS['Negative controls (browser, HUD layer)']
        self.assertEqual((step['env']['NC_ENV'], step['env']['NC_SCOPE'], step['if']), ('browser', 'declared', 'always()'))
        self.assertEqual(step['run'].strip(), 'python scripts/run_negative_controls.py game_free_hud game_free_controls_look game_free_hud_line game_free_rotate_zoom')
        spec = json.loads((ROOT / 'tests' / 'negative_controls' / 'game_free_hud.json').read_text(encoding='utf-8'))
        self.assertEqual([c['id'] for c in spec['controls'] if c.get('envs') == ['browser']], [f'NCH{i}' for i in range(1, 29) if i != 24] + ['NCH30', 'NCH31', 'NCH32', 'NCH33', 'NCH34', 'NCH35', 'NCH36', 'NCH37', 'NCH38', 'NCH39', 'NCH40', 'NCH41'])      # NCH24 removed in the third review: MIN_USABLE changed no verdict

    def test_the_generated_art_browser_controls_are_the_declared_ones(self):
        spec = json.loads((ROOT / 'tests' / 'negative_controls' / 'game_free_art.json').read_text(encoding='utf-8'))
        self.assertEqual([c['id'] for c in spec['controls'] if 'browser' in c.get('envs', ())], ['AB1', 'AB2', 'AB3', 'AB4', 'AB5'])

    def test_the_fighting_game_has_a_job_of_its_own(self):
        job = WORKFLOW['jobs']['game-roster']
        steps = {s.get('name'): s for s in job['steps']}
        self.assertEqual(steps['Fighting game tests']['run'].split()[-1], 'tests/test_game_roster_browser.py')
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', steps['No test may be skipped']['run'])
        controls = steps['Negative controls (browser, fighting game)']
        self.assertEqual((controls['env']['NC_ENV'], controls['env']['NC_SCOPE'], controls['run'].strip()), ('browser', 'declared', 'python scripts/run_negative_controls.py game_roster'))
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])

    def test_the_playtest_has_a_job_of_its_own_and_game_frees_cap_is_unchanged(self):
        job = WORKFLOW['jobs']['game-free-playtest']
        steps = {s.get('name'): s for s in job['steps']}
        self.assertIn('tests/test_game_free_playtest_browser.py', steps['Playtest tests']['run'].split())
        self.assertIn('tests/test_game_free_playtest.py', steps['Playtest tests']['run'].split())
        self.assertIn('tests/test_game_free_playtest_review.py', steps['Playtest tests']['run'].split())
        self.assertIn("ET.parse('playtest.xml')", steps['No test may be skipped']['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', steps['No test may be skipped']['run'])
        control = steps['Negative controls (browser, playtest)']
        self.assertEqual((control['env']['NC_ENV'], control['env']['NC_SCOPE']), ('browser', 'declared'))
        self.assertEqual(control['run'].strip(), 'python scripts/run_negative_controls.py game_free_playtest game_free_playtest_shots game_free_playtest_review')
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])
        self.assertEqual(JOB['timeout-minutes'], 85)           # the playtest did not raise game-free's cap

    def test_the_steps_fit_inside_the_job_and_browser_pythons_cap_is_unchanged(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])
        self.assertEqual(WORKFLOW['jobs']['browser-python']['timeout-minutes'], 34)


if __name__ == '__main__':
    unittest.main()
