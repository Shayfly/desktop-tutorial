"""Signing in lands on the welcome, not on the last project (the owner, 2026-11-29).

The behaviour itself is proved in a real browser by tests/welcome_on_signin_browser.cjs (CI job browser-tests: five
scenarios, and four of them fail when the old line is put back). This file holds what a Python run can read from the
code the browser runs: app.js on disk, and the CI step that runs the browser test. It reads the files and never
imports a copy of them.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
CI = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')


def body(name: str) -> str:
    match = re.search(r'\n(?:async )?function ' + name + r'\(.*?\n}\n', APP, re.S)
    assert match, f'{name} is in app.js'
    return match.group(0)


class EntryOpensNoProject(unittest.TestCase):
    def test_entering_selects_only_an_explicit_link_and_never_the_first_project(self):
        load = body('loadProjects')
        self.assertIn('if (entering) S.projectId = linkedProject();', load)
        self.assertIn("S.projectId = entering ? '' : (S.projects[0] ? S.projects[0].id : '')", load)

    def test_sign_in_enters_as_entering(self):
        self.assertIn('await loadProjects({ entering: true });', body('enterWorkspace'))

    def test_the_last_project_is_remembered_nowhere(self):
        self.assertNotIn("getItem('148ai_project')", APP)
        self.assertNotIn("setItem('148ai_project'", APP)
        self.assertIn("S.projectId = id || ''; writeProjectLink(S.projectId);", body('selectProject'))

    def test_the_link_is_one_project_id_in_the_address_and_sign_out_clears_it(self):
        self.assertRegex(body('linkedProject'), r'#project=\(\[\\w\.-\]\{1,128\}\)\$')
        self.assertIn("S.projectId = ''; writeProjectLink('');", body('signOutLocal'))


class GreetingByName(unittest.TestCase):
    def test_the_name_is_the_accounts_own_display_name_and_never_guessed_from_the_email(self):
        name = body('firstName')
        self.assertIn('S.me?.display_name', name)
        self.assertNotIn('email', name)
        self.assertNotIn('split(\'@\')', name)
        hi = body('welcomeGreeting')
        self.assertIn("name ? `${t('welcomeHi')}, ${name}` : t('welcomeHi')", hi)

    def test_the_welcome_shows_the_greeting_the_running_build_and_the_title(self):
        chat = body('renderChat')
        self.assertIn('welcomeGreeting()', chat)
        self.assertIn('welcomeRunningBuild()', chat)
        self.assertIn("h('h2', {}, t('chatHelloTitle'))", chat)

    def test_every_language_has_the_welcome_words_once_in_the_table_that_wins(self):
        for key in ('welcomeHi', 'welcomeBuildRunning', 'welcomeBuildOpen'):
            self.assertEqual(len(re.findall(r'\b' + key + r':', APP)), 3, key)
        self.assertIn("chatHelloTitle: 'מה תרצה לבנות היום?'", APP)
        self.assertIn("chatHelloTitle: 'What would you like to build today?'", APP)
        self.assertIn("chatHelloTitle: 'ماذا تريد أن تبني اليوم؟'", APP)

    def test_the_offers_are_the_examples_of_what_is_built_and_the_scope_says_what_is_not(self):
        # no game, app or video offer: the scope line of the same tables says those are not available yet
        self.assertIn("h('p', { class: 'hint welcomeScope', dir: 'auto' }, t('scope'))", body('renderChat'))
        for label in ('אתר לעסק שלי', 'קביעת תורים', 'קטלוג מוצרים'):
            self.assertIn(label, APP)


class TheBrowserTestRunsInCI(unittest.TestCase):
    def test_the_syntax_check_and_the_run_are_steps_of_the_browser_job(self):
        self.assertIn('node --check tests/welcome_on_signin_browser.cjs', CI)
        self.assertRegex(CI, r'- run: node tests/welcome_on_signin_browser\.cjs\n\s+timeout-minutes: \d+\n')

    def test_the_browser_test_keeps_its_four_old_lines(self):
        src = (ROOT / 'tests' / 'welcome_on_signin_browser.cjs').read_text(encoding='utf-8')
        for scenario in ('W1', 'W3', 'W4', 'W5'):
            self.assertRegex(src, r'\n  ' + scenario + r': \[')


class SkipLinkAndArchive(unittest.TestCase):
    def test_the_skip_link_does_not_replace_the_project_in_the_address(self):
        self.assertIn("e.preventDefault(); const m = $('main');", APP)

    def test_archiving_the_open_project_lands_on_the_welcome_not_on_another_project(self):
        self.assertIn("S.projectId = ''; writeProjectLink('');                 // an archived project hands over to the welcome", APP)
        self.assertIn("await loadProjects({ entering: true });          // the link is cleared", APP)

    def test_the_browser_test_has_the_four_new_scenarios(self):
        src = (ROOT / 'tests' / 'welcome_on_signin_browser.cjs').read_text(encoding='utf-8')
        for scenario in ('W6', 'W7', 'W8', 'W9'):
            self.assertRegex(src, r'\n  ' + scenario + r': \[')


if __name__ == '__main__':
    unittest.main()
