"""The browser-probe tests need BOTH a Chromium binary and the playwright module, and a job that has both runs them (#587).

CI `validate` has /usr/bin/chromium and no playwright module: the guard checked the binary only, so two tests of
tests/test_browser_probe_diagnostics.py failed there with ModuleNotFoundError instead of skipping. And no job with
playwright ran the file, so a skip anywhere was a skip everywhere.
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
JOBS = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))['jobs']


class TheGuardChecksTheModuleToo(unittest.TestCase):
    def test_a_chromium_binary_without_the_playwright_module_skips_the_browser_classes(self):
        code = ("import sys; sys.modules['playwright'] = None; sys.path.insert(0, 'tests')\n"
                "import test_browser_probe_diagnostics as m; print('CHROMIUM=%r' % (m.CHROMIUM,))")
        r = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True,
                           env={**os.environ, 'OMNI_CHROMIUM': sys.executable})   # a file that exists, standing for the binary
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        self.assertIn('CHROMIUM=None', r.stdout)


class TheJobThatHasPlaywrightRunsThem(unittest.TestCase):
    def _steps(self):
        steps = {s.get('name', ''): s for s in JOBS['browser-probe']['steps']}
        return steps

    def test_the_tests_run_in_a_job_that_installs_playwright_and_fails_on_a_skip(self):
        steps = self._steps()
        self.assertIn('tests/test_browser_probe_diagnostics.py', steps['Browser probe tests']['run'])
        installed = ' '.join(str(s.get('run', '')) for s in JOBS['browser-probe']['steps'])
        self.assertIn('playwright', installed)
        self.assertIn('skipped', steps['No test may be skipped']['run'])

    def test_the_browser_only_controls_run_there(self):
        step = self._steps()['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertIn('run_negative_controls.py browser_probe_tail', step['run'])

    def test_the_same_origin_controls_run_there_too(self):
        step = self._steps()['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertIn('run_negative_controls.py browser_probe_same_origin', step['run'])
        self.assertIn('exit $(( a | b ))', step['run'])      # both specs decide the step, neither hides the other


if __name__ == '__main__':
    unittest.main()
