"""The shell's browser checks stay in CI and keep their teeth (the owner's phone screenshots, 2026-11-25 and 2026-11-26).

tests/workspace_review_fixes_browser.cjs runs the menu's row scenarios M1 and M5-M9, each also with its line of app.js or
app.css put back. tests/platform_shell_local.cjs runs S1-S10 against the development server -- the menu's account row,
pins, settings (language, look, text size), the greeting, "+", dictation, sign-out, the data download, the account
screens and WCAG 2.2 AA -- each also with its fault. tests/workspace_sidebar_local.cjs plants two faults of the menu's
colours (search_edge, hint_grey). This file fails when one of them is dropped, or when the browser job stops running a file."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
FIXES = (ROOT / 'tests' / 'workspace_review_fixes_browser.cjs').read_text(encoding='utf-8')
SHELL = (ROOT / 'tests' / 'platform_shell_local.cjs').read_text(encoding='utf-8')
SIDEBAR = (ROOT / 'tests' / 'workspace_sidebar_local.cjs').read_text(encoding='utf-8')
MENU_ROWS = ('M1', 'M5', 'M6', 'M7', 'M8', 'M9')
SHELL_SCENARIOS = tuple(f'S{n}' for n in range(1, 15))


def keys(block: str, text: str) -> set[str]:
    body = re.search(r'const ' + block + r' = \{\n(.*?)\n\};', text, re.S).group(1)
    return set(re.findall(r'^  ([A-Z]\d+): ', body, re.M))


class TheMenuRowsRun(unittest.TestCase):
    def test_every_menu_scenario_is_there_with_its_old_line(self):
        for sid in MENU_ROWS:
            with self.subTest(scenario=sid):
                self.assertIn(f'  async {sid}(browser, fix)', FIXES)
        self.assertTrue(set(MENU_ROWS) <= keys('OLD', FIXES) | keys('OLD_CSS', FIXES))
        self.assertIn('also passes with its fix taken out: it proves nothing', FIXES)

    def test_the_two_colour_faults_are_planted(self):
        self.assertIn("  search_edge: '#sidebar .sbSearch input { border-color: #666055 }',", SIDEBAR)
        self.assertIn("  hint_grey: ':is(.sidebar,.workspaceDialog) .sbList .hint { color: var(--slate) }',", SIDEBAR)
        self.assertIn('appearance.searchEdge >= 3', SIDEBAR)
        self.assertIn('emptyHint.contrast >= 4.5', SIDEBAR)


class TheShellScenariosRun(unittest.TestCase):
    def test_every_shell_scenario_is_there_with_its_fault(self):
        for sid in SHELL_SCENARIOS:
            with self.subTest(scenario=sid):
                self.assertIn(f'  async {sid}(browser, fault)', SHELL)
        self.assertEqual(keys('FAULTS', SHELL), set(SHELL_SCENARIOS))
        self.assertIn('also passes with its fault: it proves nothing', SHELL)
        self.assertIn('mutation anchor missing', SHELL)            # a fault whose line is gone is not counted as caught

    def test_the_shell_measures_its_budget_on_a_throttled_phone(self):
        self.assertIn("await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });", SHELL)
        self.assertIn('const BUDGET = { firstPaint: 3000, signInToFirstScreen: 4000, layoutShift: 0.1, openMenu: 400, openSettings: 400, openPlus: 300 };', SHELL)

    def test_the_shell_checks_wcag_in_three_languages_and_both_looks(self):
        self.assertIn("['he', 'light', 390], ['en', 'dark', 390], ['ar', 'light', 1440], ['he', 'dark', 1440]", SHELL)
        self.assertIn("'wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'", SHELL)


class TheBrowserJobRunsThem(unittest.TestCase):
    def test_each_file_is_parsed_and_run(self):
        self.assertRegex(CI, r'\n      - run: node tests/workspace_review_fixes_browser\.cjs\n')
        self.assertIn('node --check tests/platform_shell_local.cjs', CI)
        self.assertRegex(CI, r'\n\s+node tests/platform_shell_local\.cjs\n')
        self.assertIn('for m in $(WORKSPACE_LIST_MUTATIONS=1 node tests/workspace_sidebar_local.cjs)', CI)

    def test_the_shell_runs_on_the_development_server_and_cannot_fail_quietly(self):
        job = yaml.safe_load(CI)['jobs']['browser-tests']
        steps = [s for s in job['steps'] if 'node tests/platform_shell_local.cjs' in s.get('run', '')]
        self.assertEqual(len(steps), 1)
        run = steps[0]['run']
        self.assertIn('OMNI_CREATOR_PERSISTENCE=memory', run)
        self.assertLess(run.index('uvicorn omni_prod.investor_app:app'), run.index('node tests/platform_shell_local.cjs'))
        self.assertNotIn('continue-on-error', steps[0])
        self.assertNotRegex(run, r'platform_shell_local\.cjs[^\n]*(\|\|\s*true|\|\|\s*:)')


if __name__ == '__main__':
    unittest.main()
