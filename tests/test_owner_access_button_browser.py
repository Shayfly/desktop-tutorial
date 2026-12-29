"""The owner's button in a real Chromium (2026-12-28): the shipped index.html and app.js, with the Content-Security-Policy
the app really sends, the API answered from fixtures and a stand-in product on a preview host of its own.

Runs in browser-python's `owner-access` job, where a skip fails; v24-ci has no Python playwright and skips it."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python does
    HAVE_BROWSER = False

from fastapi import FastAPI
from fastapi.testclient import TestClient

from omni_prod.owner_entry import MESSAGES
from omni_prod.web_security import configure_web_security

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'omni_prod' / 'assets'
PLATFORM = 'https://platform.148ai.test'
PREVIEW = 'https://prv-0123456789abcdef.preview.148ai.test'
TICKET = 'tkt-' + os.urandom(24).hex()
LINK = 'link-' + os.urandom(12).hex()
SHOT = os.environ.get('OMNI_SHOT_DIR')
BUTTON = {'he': 'כניסה כמנהל האתר', 'en': 'Sign in as site administrator', 'ar': 'الدخول كمدير الموقع'}
PREPARING = {'he': 'מכין כניסה…', 'en': 'Preparing your sign-in…', 'ar': 'جارٍ تجهيز الدخول…'}


def real_headers() -> dict:
    """The headers the app's own web security sends with the workspace page, the flag on."""
    app = FastAPI()
    app.get('/')(lambda: 'x')
    configure_web_security(app, raw_origins=PLATFORM, production=True)
    with mock.patch.dict(os.environ, {'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.preview.148ai.test',
                                      'OMNI_OWNER_ACCESS': 'owner'}):
        got = TestClient(app).get('/').headers
    return {k: got[k] for k in ('content-security-policy', 'cross-origin-opener-policy', 'referrer-policy')}


def _launch(p):
    exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
    if not exe:
        guess = p.chromium.executable_path
        exe = guess if guess and Path(guess).exists() else None
    kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
    if exe:
        kw['executable_path'] = exe
    return p.chromium.launch(**kw)


@unittest.skipUnless(HAVE_BROWSER, 'Python playwright is required')
class TheOwnerButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = _launch(cls.pw)
        cls.headers = real_headers()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, *, available=True, lang='he', offered_to_account=True):
        context = self.browser.new_context(viewport={'width': 390, 'height': 800}, service_workers='block')
        self.addCleanup(context.close)
        context.set_default_timeout(8_000)
        context.add_init_script(f"try {{ localStorage.setItem('148ai_lang', '{lang}'); }} catch (e) {{}}")
        self.seen = seen = {'posted': [], 'held': [], 'console': [], 'urls': []}

        def answer(route):
            url = route.request.url
            seen['urls'].append(url)
            origin, _, rest = url.partition('//')[2].partition('/')
            path = '/' + rest.split('?')[0].split('#')[0]
            j = lambda body, status=200: route.fulfill(status=status, content_type='application/json', body=json.dumps(body))   # noqa: E731
            if origin.startswith('prv-'):
                if route.request.method == 'POST':
                    seen['posted'].append((url, parse_qs(route.request.post_data), route.request.resource_type))
                return route.fulfill(content_type='text/html; charset=utf-8', body='<h1 id="product">product</h1>')
            if path == '/':
                return route.fulfill(content_type='text/html', headers=self.headers,
                                     body=(ASSETS / 'index.html').read_text(encoding='utf-8'))
            if path.startswith('/assets/'):
                f = ASSETS / path[len('/assets/'):]
                ctype = 'application/javascript' if f.suffix == '.js' else 'text/css' if f.suffix == '.css' else None
                return route.fulfill(path=str(f), **({'content_type': ctype} if ctype else {}))
            if path == '/api/v28/me':
                return j({'email': 'owner@example.test', **({'owner_entry': True} if offered_to_account else {})})
            if path == '/api/v28/m5/status':
                return j({'blockers': []})
            if path == '/api/v28/projects':
                return j({'projects': [{'id': 'p1', 'title': 'Clinic'}]})
            if path.endswith('/conversation'):
                return j({'messages': [], 'turn': {'actions': []}})
            if path.endswith('/builds/latest'):
                return j({'build': None})
            if path.endswith('/access'):
                return j({'url': PREVIEW + '/'})
            if path.endswith('/owner-entry') and route.request.method == 'GET':
                return j({'available': available})
            if path.endswith('/owner-entry'):
                return seen['held'].append(route)             # answered by the test, after it looks at the new tab
            if path.startswith('/api/'):
                return j({})
            return route.fulfill(status=404, body='')

        context.route('**/*', answer)
        page = context.new_page()
        context.on('console', lambda m: seen['console'].append(m.text))
        page.goto(PLATFORM + '/#project=p1')
        page.wait_for_function('() => typeof S === "object" && S.signedIn && S.chat && S.me')
        show = """(url) => { S.previewId = 'prv_1'; S.preview = { id: 'prv_1', status: 'RUNNING', preview_url: url,
                             version_id: 'v1' }; renderPreview(); VE.setPane('preview'); }"""
        if offered_to_account:
            with page.expect_response(lambda r: r.url.endswith('/owner-entry')):
                page.evaluate(show, PREVIEW)
        else:
            page.evaluate(show, PREVIEW)
        page.locator('#openPreviewLink').wait_for()                    # the preview's own bar is on the screen
        page.wait_for_timeout(300)
        if SHOT:
            page.screenshot(path=str(Path(SHOT) / f'owner-button-{lang}-{available}.png'))
        return page

    def tap(self, page):
        with page.context.expect_page() as opened:
            page.locator('#ownerEntryBtn').click()                    # a real tap: the popup rules are the user's
        tab = opened.value
        page.wait_for_timeout(100)
        return tab

    def test_the_tab_opens_on_the_tap_then_posts_the_ticket_to_the_product(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang=lang):
                page = self.open(lang=lang)
                button = page.locator('#ownerEntryBtn')
                self.assertEqual((button.is_hidden(), button.text_content()), (False, BUTTON[lang]))
                tab = self.tap(page)
                # the tab is already there while the server has not answered: opened on the tap itself
                self.assertEqual(tab.locator('#ownerEntryNote').text_content(), PREPARING[lang])
                self.seen['held'][0].fulfill(content_type='application/json', body=json.dumps(
                    {'claim_url': PREVIEW + '/owner/claim?__148ai_access=' + LINK, 'ticket': TICKET}))
                tab.wait_for_selector('#product')
                self.assertEqual(self.seen['posted'], [(PREVIEW + '/owner/claim?__148ai_access=' + LINK,
                                                        {'ticket': [TICKET]}, 'document')])
                self.assertEqual([u for u in self.seen['urls'] + [tab.url, page.url] if TICKET in u], [])
                stored = page.evaluate('() => JSON.stringify([{...localStorage}, {...sessionStorage}, document.cookie])')
                self.assertNotIn(TICKET, stored + ' '.join(self.seen['console']))

    def test_no_button_when_the_server_does_not_offer_it(self):
        page = self.open(available=False)
        self.assertTrue(page.locator('#ownerEntryBtn').is_hidden())

    def test_an_account_it_is_not_offered_to_asks_nothing_and_its_screen_is_as_before(self):
        wrap = "() => getComputedStyle(document.querySelector('#stage .chromeActions')).flexWrap"
        page = self.open(offered_to_account=False)                    # /me says nothing: the flag is off for this account
        self.assertTrue(page.locator('#ownerEntryBtn').is_hidden())
        self.assertEqual([u for u in self.seen['urls'] if u.endswith('/owner-entry')], [])
        self.assertEqual(page.evaluate(wrap), 'nowrap')
        self.assertEqual(self.open().evaluate(wrap), 'wrap')           # with the button, the bar wraps by buttons

    def test_an_error_is_said_in_the_tab_in_the_users_language(self):
        for lang in ('he', 'ar'):
            with self.subTest(lang=lang):
                page = self.open(lang=lang)
                tab = self.tap(page)
                self.seen['held'][0].fulfill(status=503, content_type='application/json', body=json.dumps(
                    {'detail': {'error': 'owner_access_busy', 'messages': MESSAGES['owner_access_busy']}}))
                tab.wait_for_function('(t) => document.getElementById("ownerEntryNote").textContent === t',
                                      arg=MESSAGES['owner_access_busy'][lang])
                self.assertEqual(self.seen['posted'], [])


if __name__ == '__main__':
    unittest.main()
