"""Warehouse 150's browser checks stay where a skip fails (2026-11-28): tests/test_rtl_verify.py measures the section
library's pages and every planted fault in real Chromium and is SKIPPED without one, and v24-ci has none. browser-python's
`rtl-verify` job runs it, fails on a skip, and runs the spec's browser-only controls (NC_SCOPE=declared); its steps fit
inside its own cap, and browser-python's own cap is not raised for it."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['rtl-verify']
STEPS = {s.get('name'): s for s in JOB['steps']}
SPEC = json.loads((ROOT / 'tests' / 'negative_controls' / 'rtl_verify.json').read_text(encoding='utf-8'))


class TheRightToLeftChecksRunWhereASkipFails(unittest.TestCase):
    def test_the_job_runs_the_tests_on_every_pull_request_and_a_skip_fails_it(self):
        self.assertIn('pull_request', WORKFLOW.get('on') or WORKFLOW.get(True))
        self.assertIn('tests/test_rtl_verify.py', STEPS['Right-to-left tests']['run'].split())
        guard = STEPS['No test may be skipped']
        self.assertEqual(guard['if'], 'always()')
        self.assertIn("ET.parse('rtl.xml')", guard['run'])
        self.assertIn('sys.exit(1 if skipped or failed or missing or not cases else 0)', guard['run'])
        # the browser classes are not collected without Chromium, so the guard names three of them and fails when absent
        for name in ('test_every_page_of_the_section_library_in_hebrew_has_none', 'test_the_numbers', 'test_the_forms'):
            self.assertIn(name, guard['run'])
            self.assertIn(f'def {name}(', (ROOT / 'tests' / 'test_rtl_verify.py').read_text(encoding='utf-8'))

    def test_the_browser_controls_run_there_and_only_the_declared_ones(self):
        step = STEPS['Negative controls (browser)']
        self.assertEqual(step['env']['NC_ENV'], 'browser')
        self.assertEqual(step['run'].strip(), 'NC_SCOPE=declared python scripts/run_negative_controls.py rtl_verify')
        browser = [c for c in SPEC['controls'] if c.get('envs') == ['browser']]
        self.assertGreaterEqual(len(browser), 20)
        for c in browser:
            self.assertTrue(all(t.startswith('tests/test_rtl_verify.py') for t in c['targets']), c['id'])

    def test_the_job_is_small_and_its_steps_fit_inside_it(self):
        self.assertLessEqual(JOB['timeout-minutes'], 20)
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in JOB['steps']) + 1, JOB['timeout-minutes'])
        install = STEPS['Install Chromium (bounded attempts, retried)']
        self.assertTrue(install['run'].rstrip().endswith('exit 1'))

    def test_browser_python_keeps_its_cap(self):
        self.assertLessEqual(WORKFLOW['jobs']['browser-python']['timeout-minutes'], 34)


if __name__ == '__main__':
    unittest.main()
