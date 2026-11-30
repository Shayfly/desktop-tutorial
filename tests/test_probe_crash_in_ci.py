"""The real probe process tests stay where a skip fails (#592, 2026-11-29): tests/test_browser_probe_crash_real.py skips
without Python playwright and Chromium, which v24-ci does not install. browser-python's `probe-crash` job runs it, fails on
a skip, and runs the probe's browser-only control NC6. It is a job of its own because the 'Browser tests' step of
browser-python was cut at its 4-minute limit when the file was added to it (job 141319100870, 253 s; 199 s and 211 s
without it); that job's step limits already fill its 34-minute cap and its limits are not raised for it."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['probe-crash']
STEPS = {s.get('name'): s for s in JOB['steps']}
SPEC = ROOT / 'tests' / 'negative_controls' / 'probe_no_result.json'


class TheProbeCrashTestsAreExecutedInCI(unittest.TestCase):
    def test_the_job_runs_the_real_process_tests_and_a_skip_fails_it(self):
        self.assertEqual(STEPS['Probe crash tests']['run'].split()[-1], 'tests/test_browser_probe_crash_real.py')
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('probe-crash.xml')", guard['run'])
        self.assertIn('--junitxml=probe-crash.xml', STEPS['Probe crash tests']['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', guard['run'])

    def test_the_browser_control_runs_there_and_only_the_declared_ones(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertEqual(step['env']['NC_SCOPE'], 'declared')
        self.assertEqual(step['run'].strip(), 'python scripts/run_negative_controls.py probe_no_result')
        browser = [c['id'] for c in json.loads(SPEC.read_text(encoding='utf-8'))['controls'] if 'browser' in c.get('envs', ())]
        self.assertEqual(browser, ['NC6'])

    def test_the_steps_fit_inside_the_job_and_browser_pythons_step_and_cap_are_unchanged(self):
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])
        main = {s.get('name'): s for s in WORKFLOW['jobs']['browser-python']['steps']}
        self.assertEqual(WORKFLOW['jobs']['browser-python']['timeout-minutes'], 34)
        self.assertEqual(main['Browser tests']['timeout-minutes'], 12)   # 2026-11-30: 4 until the 2-vCPU runners (#620 was cut at 4)
        self.assertNotIn('test_browser_probe_crash_real', main['Browser tests']['run'])


if __name__ == '__main__':
    unittest.main()
