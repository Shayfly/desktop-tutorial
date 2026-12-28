"""The free-form games' browser checks stay where a skip fails: tests/test_game_free_browser.py plays the games in Chromium and skips
without Python playwright, which v24-ci does not install. browser-python's `game-free` was one job of 52 minutes that set the time of every
pull request (2026-12-22); it is now four jobs that run side by side (game-free-tests-a, -tests-b, -controls-a, -controls-b) and a job of the old
name, `game-free`, that is red unless all four succeeded. Every test file and every control spec of the old job runs in EXACTLY ONE part (the lists
of the old job are pinned below), each part that runs tests fails on a skip, and each part's steps fit inside its own cap."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
PARTS = ['game-free-tests-a', 'game-free-tests-b', 'game-free-controls-a', 'game-free-controls-b']
TEST_PARTS = ['game-free-tests-a', 'game-free-tests-b']
JOBS = {name: WORKFLOW['jobs'][name] for name in PARTS}
# one dict of steps by name over the parts, for the assertions that do not care which part runs a step (a name is in one part only, or is the same step)
STEPS = {}
for _job in JOBS.values():
    for _s in _job['steps']:
        STEPS.setdefault(_s.get('name'), _s)
# the lists of the old single job (main 0f6181a3) plus the poses file and its spec (2026-12-22: they ran in no job), pinned: the split may move them between parts, never drop one
OLD_TEST_FILES = ['tests/test_game_free_browser.py', 'tests/test_game_free_art_browser.py', 'tests/test_game_hero_preview_browser.py', 'tests/test_game_free_hud_browser.py',
                  'tests/test_game_free_sprites_browser.py', 'tests/test_game_free_controls_look_browser.py', 'tests/test_game_free_hud_line_browser.py', 'tests/test_game_free_poses_browser.py',
                  'tests/test_game_free_rotate_zoom_browser.py', 'tests/test_game_free_world_fit_browser.py', 'tests/test_game_free_sheets_browser.py']
OLD_CONTROL_RUNS = ['game_free.json', 'game_free_art game_free_rights game_free_sprites game_free_world_fit game_free_sheets', 'game_free_real_controls',
                    'game_free_hud game_free_controls_look game_free_hud_line game_free_rotate_zoom game_free_poses']
# the game's video animation (2026-12-23, PR #905): a browser file and a spec with browser controls, both in the lighter part
OLD_TEST_FILES += ['tests/test_game_free_motion_browser.py']
OLD_CONTROL_RUNS += ['game_free_motion']
# phone play (OMNI_GAME_PHONE_PLAY, 2026-12-23): its browser file and its browser controls
OLD_TEST_FILES += ['tests/test_game_phone_play_browser.py']
OLD_CONTROL_RUNS += ['game_phone_play']
# the HUD in the empty bar above the world (#1005, 2026-12-27)
OLD_TEST_FILES += ['tests/test_game_free_hud_above_browser.py']
# three and four action buttons (OMNI_GAME_BUTTONS, 2026-12-28)
OLD_TEST_FILES += ['tests/test_game_buttons_browser.py']
OLD_CONTROL_RUNS += ['game_buttons_browser']
SPEC = ROOT / 'tests' / 'negative_controls' / 'game_free.json'


def _pytest_files(job):
    out = []
    for step in job['steps']:
        run = step.get('run', '')
        if 'pytest' in run and step.get('name') == 'Free game tests':
            out += [t for t in run.split() if t.startswith('tests/')]
    return out


FREE_TESTS = [t for name in TEST_PARTS for t in _pytest_files(JOBS[name])]


def _control_runs(job):
    return [step['run'].split('run_negative_controls.py', 1)[1].split('#')[0].strip() for step in job['steps']
            if 'run_negative_controls.py' in step.get('run', '')]


class TheFreeGamesArePlayedInCI(unittest.TestCase):
    def test_every_test_file_and_every_control_spec_of_the_old_job_runs_in_exactly_one_part(self):
        files = [f for name in TEST_PARTS for f in _pytest_files(JOBS[name])]
        self.assertEqual(sorted(files), sorted(OLD_TEST_FILES))                 # none dropped, none twice
        self.assertEqual(len(files), len(set(files)))
        runs = [r for name in PARTS for r in _control_runs(JOBS[name])]
        self.assertEqual(sorted(runs), sorted(OLD_CONTROL_RUNS))                # the same four control steps, each once
        for name in PARTS:
            with self.subTest(part=name):
                steps = JOBS[name]['steps']
                self.assertTrue(any('playwright install' in s.get('run', '') for s in steps))   # each part installs Chromium itself
                self.assertNotIn('if', JOBS[name])
        for name in ('game-free-controls-a', 'game-free-controls-b'):
            self.assertEqual(_pytest_files(JOBS[name]), [])

    def test_a_part_that_runs_tests_fails_on_a_skip_with_its_own_junit_file(self):
        for name in TEST_PARTS:
            with self.subTest(part=name):
                job = JOBS[name]
                xml = [t.split('=', 1)[1] for step in job['steps'] for t in step.get('run', '').split() if t.startswith('--junitxml=')]
                self.assertEqual(len(xml), 1)
                guard = [s for s in job['steps'] if s.get('name') == 'No test may be skipped']
                self.assertEqual(len(guard), 1)
                self.assertEqual(guard[0]['if'], 'always()')
                self.assertIn(f"ET.parse('{xml[0]}')", guard[0]['run'])
                self.assertIn("c.find('skipped') is not None", guard[0]['run'])
                self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard[0]['run'])
        self.assertEqual(len({t.split('=', 1)[1] for name in TEST_PARTS for step in JOBS[name]['steps'] for t in step.get('run', '').split()
                              if t.startswith('--junitxml=')}), 2)

    def test_the_summary_script_exits_1_for_every_result_but_four_successes(self):
        """The text of the summary step is not the proof: its bash is run here with the results GitHub would give it."""
        import subprocess
        run = next(s['run'] for s in WORKFLOW['jobs']['game-free']['steps'] if 'RESULTS' in s.get('env', {}))

        def code(results):
            return subprocess.run(['bash', '-c', run], env={'RESULTS': results, 'PATH': '/usr/bin:/bin'}, capture_output=True, text=True).returncode
        self.assertEqual(code('success success success success'), 0)
        for bad in ('failure success success success', 'success cancelled success success', 'success success skipped success',
                    'success success success', '', 'success success success success success', 'success success success success failure',
                    'success success success ', 'cancelled cancelled cancelled cancelled', 'Success success success success'):
            with self.subTest(results=bad):
                self.assertEqual(code(bad), 1)

    def test_the_poses_browser_tests_and_controls_run_in_a_job(self):
        # 2026-12-22: tests/test_game_free_poses_browser.py and its four browser controls (PB1-PB4) ran in no job since #861
        self.assertIn('tests/test_game_free_poses_browser.py', FREE_TESTS)
        self.assertIn('game_free_poses', [t for name in PARTS for r in _control_runs(JOBS[name]) for t in r.split()])
        spec = json.loads((ROOT / 'tests' / 'negative_controls' / 'game_free_poses.json').read_text(encoding='utf-8'))
        self.assertEqual([c['id'] for c in spec['controls'] if 'browser' in c.get('envs', ())], ['PB1', 'PB2', 'PB3', 'PB4', 'PB-NS1'])

    def test_the_job_of_the_old_name_is_red_unless_every_part_succeeded(self):
        job = WORKFLOW['jobs']['game-free']
        self.assertEqual(job['if'], '${{ !cancelled() }}')                                 # it runs when a part failed, so it can say so
        self.assertEqual(sorted(job['needs']), sorted(PARTS))
        run = ' '.join(s.get('run', '') for s in job['steps'])
        self.assertIn('join(needs.*.result', str(job['steps']))
        self.assertIn('!= "success"', run)                                        # failure, cancelled and skipped all fail it
        self.assertIn('-ne 4', run)                                               # fewer results than parts fails it too
        self.assertNotIn('|| true', run)
        self.assertFalse(any(s.get('continue-on-error') for s in job['steps']))

    def test_the_job_runs_the_browser_tests_and_a_skip_fails_it(self):
        self.assertIn('tests/test_game_free_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_free_art_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_hero_preview_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_free_sprites_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_free_hud_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_free_controls_look_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_free_hud_line_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_free_world_fit_browser.py', FREE_TESTS)
        self.assertIn('tests/test_game_free_sheets_browser.py', FREE_TESTS)          # the animation step (#888): without this its browser tests run in no job
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('free-", guard['run'])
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
        self.assertEqual(step['run'].strip(), 'python scripts/run_negative_controls.py game_free_hud game_free_controls_look game_free_hud_line game_free_rotate_zoom game_free_poses')
        spec = json.loads((ROOT / 'tests' / 'negative_controls' / 'game_free_hud.json').read_text(encoding='utf-8'))
        self.assertEqual([c['id'] for c in spec['controls'] if c.get('envs') == ['browser']], [f'NCH{i}' for i in range(1, 29) if i != 24] + ['NCH30', 'NCH31', 'NCH32', 'NCH33', 'NCH34', 'NCH35', 'NCH36', 'NCH37', 'NCH38', 'NCH39', 'NCH40', 'NCH41', 'NCH50', 'NCH51', 'NCH52'])      # NCH24 removed in the third review: MIN_USABLE changed no verdict

    def test_the_generated_art_browser_controls_are_the_declared_ones(self):
        spec = json.loads((ROOT / 'tests' / 'negative_controls' / 'game_free_art.json').read_text(encoding='utf-8'))
        self.assertEqual([c['id'] for c in spec['controls'] if 'browser' in c.get('envs', ())], ['AB1', 'AB2', 'AB3', 'AB4', 'AB5', 'WC1', 'WC2', 'WC3', 'WC4', 'WC5', 'WC6', 'WC7'])

    def test_the_fighting_game_has_a_job_of_its_own(self):
        job = WORKFLOW['jobs']['game-roster']
        steps = {s.get('name'): s for s in job['steps']}
        self.assertEqual(steps['Fighting game tests']['run'].split()[-1], 'tests/test_game_roster_browser.py')
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', steps['No test may be skipped']['run'])
        controls = steps['Negative controls (browser, fighting game)']
        self.assertEqual((controls['env']['NC_ENV'], controls['env']['NC_SCOPE'], controls['run'].strip()), ('browser', 'declared', 'python scripts/run_negative_controls.py game_roster'))
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])

    def test_what_is_drawn_with_code_has_a_job_of_its_own(self):
        job = WORKFLOW['jobs']['game-drawn']
        steps = {s.get('name'): s for s in job['steps']}
        self.assertEqual(steps['Drawn in code tests']['run'].split()[-1], 'tests/test_game_free_drawn_browser.py')
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', steps['No test may be skipped']['run'])
        controls = steps['Negative controls (browser, drawn in code)']
        self.assertEqual((controls['env']['NC_ENV'], controls['env']['NC_SCOPE'], controls['run'].strip()), ('browser', 'declared', 'python scripts/run_negative_controls.py game_free_drawn'))
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])

    def test_the_frames_have_a_job_of_their_own(self):
        job = WORKFLOW['jobs']['game-frames']
        steps = {s.get('name'): s for s in job['steps']}
        self.assertEqual(steps['Frame tests']['run'].split()[-1], 'tests/test_game_free_frames_browser.py')
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', steps['No test may be skipped']['run'])
        controls = steps['Negative controls (browser, frames)']
        self.assertEqual((controls['env']['NC_ENV'], controls['env']['NC_SCOPE'], controls['run'].strip()), ('browser', 'declared', 'python scripts/run_negative_controls.py game_free_frames'))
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
        self.assertLessEqual(max(j['timeout-minutes'] for j in JOBS.values()), 40)      # no part may take more than 40 minutes (the old job's cap was 85)

    def test_the_steps_fit_inside_the_job_and_browser_pythons_cap_is_unchanged(self):
        for name, job in JOBS.items():
            with self.subTest(part=name):
                self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])
        self.assertEqual(WORKFLOW['jobs']['browser-python']['timeout-minutes'], 34)


if __name__ == '__main__':
    unittest.main()
