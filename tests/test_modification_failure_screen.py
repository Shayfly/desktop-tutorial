"""Warehouse 70, review of #574 (S3): the screen of a failed change request is EXECUTED in a real browser.

The words tests (tests/test_modification_failure_words.py) call app.js's functions in node. They cannot see what
renderMod puts on the page, and a source regex survives two real faults: showing the engine's raw message to every
customer, and showing the technical block to every customer. Here the shipped index.html and app.js load in Chromium
(the API is answered from fixtures, the page's own boot runs), the change panel is rendered with a failed change that
carries the engine's raw English, and what is on the page is read: a customer never reads the raw text or the technical
block; the owner's account (`is_founder === true`, from /api/v28/me) reads the block with the raw text.

Runs in browser-python's `modification-screen` job (tests/test_modification_failure_screen_in_ci.py keeps it there),
where a skip fails; v24-ci has no Python playwright and skips it.
"""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python does
    HAVE_BROWSER = False

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'omni_prod' / 'assets'
RAW = 'ModelGatewayError: all model routes failed: gemini-3.8-flash: quality score 61 below minimum 70 (no tests)'
REASON = 'category ambiguous: acceptance_ids A3, R7 conflict with system_bug'
TECH_LABEL = {'he': 'פרטים טכניים', 'en': 'Technical details', 'ar': 'تفاصيل تقنية'}
LEAKS = ('ModelGatewayError', 'gemini', 'quality score', 'routes failed', 'acceptance_ids', 'system_bug', 'ambiguous')


def _launch(p):
    exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
    if not exe:
        guess = p.chromium.executable_path     # playwright's own build; /opt/pw-browsers/chromium may not exist here
        exe = guess if guess and Path(guess).exists() else None
    kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
    if exe:
        kw['executable_path'] = exe
    return p.chromium.launch(**kw)


def _open(browser, lang, founder):
    page = browser.new_page(viewport={'width': 1280, 'height': 900})
    page.add_init_script(f"try {{ localStorage.setItem('148ai_lang', {json.dumps(lang)}); }} catch (e) {{}}")

    def answer(route):
        path = route.request.url.split('?')[0].split('//', 1)[1].split('/', 1)[1]
        path = '/' + path
        j = lambda body: route.fulfill(content_type='application/json', body=json.dumps(body))   # noqa: E731
        if path == '/fixture':
            return route.fulfill(content_type='text/html', body=(ASSETS / 'index.html').read_text(encoding='utf-8'))
        if path.startswith('/assets/'):
            f = ASSETS / path[len('/assets/'):]
            ctype = 'application/javascript' if f.suffix == '.js' else 'text/css' if f.suffix == '.css' else None
            return route.fulfill(path=str(f), **({'content_type': ctype} if ctype else {}))
        if path == '/api/v28/me':
            return j({'email': 'customer@example.test', 'is_founder': founder})
        if path == '/api/v28/m5/status':
            return j({'blockers': []})
        if path == '/api/v28/projects':
            return j({'projects': [{'id': 'p1', 'title': 'Site'}]})
        if path.endswith('/conversation'):
            return j({'messages': [], 'turn': {'actions': []}})
        if path.endswith('/builds/latest'):
            return j({'build': None})
        if path.startswith('/api/'):
            return j({})
        return route.fulfill(status=404, body='')

    page.route('**/*', answer)
    page.goto('http://platform.test/fixture#project=p1')   # sign-in opens no project (2026-11-29): the explicit link does
    page.wait_for_function('() => typeof S === "object" && S.signedIn && S.chat && S.me')
    return page


def _shown(page, change):
    page.evaluate('(m) => { S.versions = [{ id: "v1", created_at: "2026-11-28" }]; S.mod = m; renderMod(); }', change)
    return page.locator('#modifyState').inner_text()


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to execute the change screen')
class TheFailedChangeScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = _launch(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def screen(self, lang, founder, change):
        page = _open(self.browser, lang, founder)
        try:
            self.assertIs(page.evaluate('() => S.me.is_founder'), founder)
            return _shown(page, change)
        finally:
            page.close()

    def failed(self, code='quality'):
        return {'id': 'mod_1', 'status': 'FAILED', 'error_code': code, 'error_message': RAW, 'evidence': {}}

    def test_a_customer_never_reads_the_raw_text_or_the_technical_block_of_a_failed_change(self):
        for lang in ('he', 'en', 'ar'):
            for code in ('quality', 'rights', 'worker_lost', 'a_code_nobody_wrote_words_for'):
                with self.subTest(lang=lang, code=code):
                    text = self.screen(lang, False, self.failed(code))
                    for leak in (*LEAKS, code):
                        self.assertNotIn(leak, text)
                    self.assertNotIn(TECH_LABEL[lang], text)
                    self.assertIn('".', text)             # the next step names the button

    def test_the_customer_reads_the_changes_own_words_and_that_the_site_stayed_as_it_was(self):
        text = self.screen('en', False, self.failed('quality'))
        self.assertIn('the site did not come out good enough with it', text)
        self.assertIn('Your site stayed as it was, and nothing from this change was saved.', text)
        self.assertNotIn('The site was built', text)
        text = self.screen('he', False, self.failed('rights'))
        self.assertIn('האתר נשאר כמו שהיה', text)
        self.assertIn('שנו את הניסוח', text)               # a rights failure: edit the request, not resend it

    def test_the_owner_reads_the_technical_block_with_the_raw_text(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang=lang):
                text = self.screen(lang, True, self.failed('quality'))
                self.assertIn(TECH_LABEL[lang], text)
                self.assertIn('quality: ' + RAW, text)

    def test_a_clarification_and_a_conflict_show_fixed_words_to_a_customer_and_the_reason_to_the_owner(self):
        for status in ('NEEDS_CLARIFICATION', 'CONFLICT'):
            change = {'id': 'mod_1', 'status': status, 'classification_reason': REASON}
            with self.subTest(status=status):
                customer = self.screen('en', False, change)
                for leak in LEAKS:
                    self.assertNotIn(leak, customer)
                self.assertNotIn(TECH_LABEL['en'], customer)
                self.assertIn('Send change', customer)
                owner = self.screen('en', True, change)
                self.assertIn(TECH_LABEL['en'], owner)
                self.assertIn(REASON, owner)



PLAN_ONE_UNPRICED = {
    'capabilities': [], 'infrastructure': [], 'clarification_questions': [], 'credits_required': None, 'can_build': False,
    'build_authorization': 'BLOCKED', 'unavailable_requirements': [{'key': 'game.multiplayer', 'purpose': 'multiplayer gameplay'}],
    'blockers': [{'code': 'cost_quote_unknown', 'detail': ''}], 'product': {'required_integrations': []},
}


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to execute the plan screen')
class ThePlanScreenBlockers(unittest.TestCase):
    """2026-12-20 (the owner's phone): one missing price showed two near-identical red lines. Executed, counted."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = _launch(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def lines(self, lang, codes):
        page = _open(self.browser, lang, False)
        try:
            plan = dict(PLAN_ONE_UNPRICED, blockers=[{'code': c, 'detail': ''} for c in codes])
            page.evaluate('(p) => { S.plan = p; renderPlan(); }', plan)
            return page.locator('ul.blockers li').all_inner_texts()
        finally:
            page.close()

    def test_one_missing_price_is_one_red_line_in_every_language(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang=lang):
                self.assertEqual(len(self.lines(lang, ['cost_quote_unknown'])), 1, lang)

    def test_an_unavailable_quote_still_says_the_no_price_sentence_once(self):
        got = self.lines('en', ['cost_quote_unavailable'])
        self.assertEqual(len(got), 2, got)          # "No verified build quote" + the "no price yet" sentence: two different things
        self.assertEqual(len(set(got)), 2, got)



# ---- an approval a build already used (the owner, 2026-12-28: the chat of a built game still offered "approve and start building") -----------------------------------
USED = {'brief_revision': 2, 'brief_fingerprint': 'f' * 32, 'build_contract_id': 'bc1', 'build_id': 'bld_1'}


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to execute the screen')
class TheApprovalABuildAlreadyUsed(unittest.TestCase):
    """The server's record of the consumed approval is in tests/test_discovery_and_approval.py (PostgreSQL); here the shipped screen shows it."""
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = _launch(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def chat_buttons(self, used, status='ready', revision=2):
        page = self.browser.new_page(viewport={'width': 390, 'height': 740})

        def answer(route):
            path = '/' + route.request.url.split('?')[0].split('//', 1)[1].split('/', 1)[1]
            j = lambda body: route.fulfill(content_type='application/json', body=json.dumps(body))   # noqa: E731
            if path == '/fixture':
                return route.fulfill(content_type='text/html', body=(ASSETS / 'index.html').read_text(encoding='utf-8'))
            if path.startswith('/assets/'):
                f = ASSETS / path[len('/assets/'):]
                ctype = 'application/javascript' if f.suffix == '.js' else 'text/css' if f.suffix == '.css' else None
                return route.fulfill(path=str(f), **({'content_type': ctype} if ctype else {}))
            if path == '/api/v28/me':
                return j({'email': 'customer@example.test'})
            if path == '/api/v28/m5/status':
                return j({'blockers': []})
            if path == '/api/v28/projects':
                return j({'projects': [{'id': 'p1', 'title': 'Game'}]})
            if path.endswith('/conversation'):
                return j({'messages': [{'role': 'assistant', 'content': 'press approve', 'actions': [{'type': 'approve_build', 'brief_revision': revision}]}], 'turn': {'actions': []}})
            if path.endswith('/builds/latest'):
                return j({'build': {'build_id': 'bld_1', 'status': status}, 'used_approval': used})
            if path.endswith('/builds/bld_1'):
                return j({'build_id': 'bld_1', 'status': status, 'evidence': {}})
            if path.startswith('/api/'):
                return j({})
            return route.fulfill(status=404, body='')

        try:
            page.route('**/*', answer)
            page.goto('http://platform.test/fixture#project=p1')
            page.wait_for_function('() => typeof S === "object" && S.build && S.build.id === "bld_1" && S.chat && document.querySelector("#thread .bubble button")')
            page.wait_for_timeout(200)
            return page.evaluate('() => [...document.querySelectorAll("#thread .bubble button")].map(b => [b.textContent, b.disabled])')
        finally:
            page.close()

    def test_it_is_shown_as_done_and_a_new_or_failed_one_is_still_offered(self):
        done = self.chat_buttons(USED)
        self.assertEqual([(b[1], b[0].startswith('✓')) for b in done], [(True, True)])
        for offered in (self.chat_buttons(None), self.chat_buttons(USED, revision=3), self.chat_buttons(USED, status='failed')):
            self.assertEqual([(b[1], b[0].startswith('✓')) for b in offered], [(False, False)])

if __name__ == '__main__':
    unittest.main()
