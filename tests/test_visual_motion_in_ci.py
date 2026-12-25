"""visual_qa.motion's browser checks run where a skip fails (PR-1 of the visual plan, 2026-12-04).

tests/test_visual_motion.py walks two real sites in Chromium; without playwright and a Chromium its browser class is SKIPPED,
with the reason, so the required `test` job of v24-ci (no Chromium) shows it as skipped. browser-python's `visual-motion` job
installs one, runs the file and FAILS on a skipped, failed or missing browser test; it also runs the spec's browser-only
controls (NC_SCOPE=declared), one at a time. Its steps fit inside its own cap; browser-python's own cap is not raised."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['visual-motion']
STEPS = {s.get('name'): s for s in JOB['steps']}
SPEC = json.loads((ROOT / 'tests' / 'negative_controls' / 'visual_motion.json').read_text(encoding='utf-8'))
TESTS = (ROOT / 'tests' / 'test_visual_motion.py').read_text(encoding='utf-8')


class TheMotionChecksRunWhereASkipFails(unittest.TestCase):
    def test_the_job_runs_the_tests_on_every_pull_request_and_a_skip_fails_it(self):
        self.assertIn('pull_request', WORKFLOW.get('on') or WORKFLOW.get(True))
        self.assertIn('tests/test_visual_motion.py', STEPS['Motion tests']['run'].split())
        self.assertIn('tests/test_motion_first_click.py', STEPS['Motion tests']['run'].split())       # 2026-12-25: the first menu click
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('motion.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or missing or not cases else 0)', guard['run'])
        for name in ('test_after_scrolling_to_the_end_no_content_stays_hidden', 'test_the_hero_photo_moves_with_the_scroll',
                     'test_with_reduced_motion_nothing_animates_and_nothing_is_hidden',
                     'test_a_tween_of_half_a_second_that_ignores_reduced_motion_is_caught',
                     'test_a_tween_that_runs_between_two_samples_is_caught_by_the_per_frame_watcher'):
            self.assertIn(name, guard['run'])
            self.assertIn(f'def {name}(', TESTS)
        first = (ROOT / 'tests' / 'test_motion_first_click.py').read_text(encoding='utf-8')
        for name in ('test_the_first_action_is_a_menu_link_and_the_page_lands_on_its_section', 'test_without_scrollend_the_quiet_time_keeps_the_first_click',
                     'test_an_address_with_a_hash_opens_at_its_section_and_stays', 'test_the_back_button_after_a_link_returns_to_the_top'):
            self.assertIn(name, guard['run'])
            self.assertIn(f'def {name}(', first)

    def test_the_browser_controls_run_there_one_at_a_time(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['if'], 'always()')
        self.assertEqual((step['env']['NC_ENV'], step['env']['NC_JOBS']), ('browser', '1'))
        self.assertEqual(step['run'].strip(), 'NC_SCOPE=declared python scripts/run_negative_controls.py visual_motion')
        browser = [c['id'] for c in SPEC['controls'] if c.get('envs') == ['browser']]
        self.assertEqual(browser, ['NC1', 'NC2', 'NC3', 'NC4', 'NC25', 'NC27', 'NC35', 'NC36', 'NC37'])
        for c in SPEC['controls']:
            # the browser controls run the file this job runs; NC19 guards the modification worker's own test
            if c['id'] in ('NC35', 'NC36', 'NC37'):      # the first menu click (2026-12-25): its own browser file, which this job runs too
                self.assertTrue(all(t.startswith('tests/test_motion_first_click.py::') for t in c['targets']), c['id'])
                continue
            self.assertEqual(c['targets'], ['tests/test_change_measurement.py'] if c['id'] == 'NC19'
                             else ['tests/test_visual_motion.py'], c['id'])
            self.assertTrue(c['expect_failed'], c['id'])

    def test_the_job_is_small_and_its_steps_fit_inside_it(self):
        self.assertLessEqual(JOB['timeout-minutes'], 26)
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])
        self.assertTrue(STEPS['Install Chromium (bounded attempts, retried)']['run'].rstrip().endswith('exit 1'))

    def test_browser_python_keeps_its_cap(self):
        self.assertLessEqual(WORKFLOW['jobs']['browser-python']['timeout-minutes'], 34)


if __name__ == '__main__':
    unittest.main()
