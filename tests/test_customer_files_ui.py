"""The attach button with the customer's PDF (2026-12-28), in a real Chromium on the real app: its HTML, scripts, headers
and file routes, with an in-memory bucket. Runs in browser-python, where a skip fails (v24-ci installs no Python playwright,
so there only the words are checked)."""
import os
import re
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import investor_app as IA
from omni_prod import pricing
from tests.customer_files_support import bucket, pdf

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

ROOT = Path(__file__).resolve().parents[1]
PICTURES = 'image/png,image/jpeg,image/webp'


class TheWords(unittest.TestCase):
    def test_every_word_is_in_hebrew_english_and_arabic(self):
        source = (ROOT / 'omni_prod' / 'assets' / 'visual-edit.js').read_text(encoding='utf-8')
        keys = {}
        for lang in ('he', 'en', 'ar'):
            start = source.index(f'Object.assign(T.{lang}, {{\n  cfAttach')
            keys[lang] = set(re.findall(r'\b(cf[A-Za-z]+|[a-z]+_[a-z_]+|encrypted):', source[start:source.index('\n});', start)]))
        self.assertIn('encrypted', keys['he'])
        self.assertEqual(keys['he'], keys['en'])
        self.assertEqual(keys['he'], keys['ar'])


@unittest.skipUnless(HAVE_BROWSER, 'needs Python playwright (browser-python)')
class TheAttachButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import uvicorn
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        cls.server = uvicorn.Server(uvicorn.Config(IA.app, host='127.0.0.1', port=port, log_level='error'))
        threading.Thread(target=cls.server.run, daemon=True).start()
        deadline = time.time() + 30
        while not cls.server.started:
            assert time.time() < deadline, 'the app did not start'
            time.sleep(0.05)
        cls.base = f'http://localhost:{port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True

    def open(self, p, flag):
        """A signed-in owner on a phone, on a project of theirs; (page, requests seen, temporary folder, store)."""
        store = bucket()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.dict(os.environ, {'OMNI_CUSTOMER_FILES': flag}),
                      mock.patch.object(IA._v28.engine.workspace, 'storage', store, create=True),
                      mock.patch.object(pricing, 'OWNER_ACCOUNT_ID', pricing.OWNER_ACCOUNT_ID)):
            patch.start()
            self.addCleanup(patch.stop)
        kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
        if os.environ.get('CHROMIUM_PATH'):
            kw['executable_path'] = os.environ['CHROMIUM_PATH']
        browser = p.chromium.launch(**kw)
        page = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True,
                                   service_workers='block').new_page()
        page.set_default_timeout(20000)
        seen = []
        page.on('request', lambda r: seen.append(r.url))
        page.goto(self.base)
        made = page.evaluate("""async ([email, password]) => (await fetch('/api/v28/auth/register', {method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({email, password})})).json()""",
                             [f'ui{time.time_ns()}@example.com', f'Cf-{time.time_ns()}!'])
        pricing.OWNER_ACCOUNT_ID = IA._v28.account(made['token']).id
        project = page.evaluate("""async () => (await fetch('/api/v28/projects', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify({title: 'מסעדה'})})).json()""")
        with page.expect_response(lambda r: r.url.endswith('/api/v28/me')):
            page.goto(f"{self.base}/?open=1#project={project.get('id') or project['project']['id']}")
        page.wait_for_load_state('networkidle')
        return page, seen, Path(tmp.name), store

    def attach(self, page, path):
        with page.expect_file_chooser() as chooser:
            page.click('#attachBtn')
        chooser.value.set_files(str(path))

    def keys(self, store):
        return sorted(k for k in store.client.objects if 'customer-files/' in str(k))

    def test_upload_approve_and_delete(self):
        with sync_playwright() as p:
            page, _, tmp, store = self.open(p, 'owner')
            (tmp / 'menu.pdf').write_bytes(pdf())
            self.attach(page, tmp / 'menu.pdf')
            self.assertIn('application/pdf', page.get_attribute('#attachInput', 'accept'))
            card = page.locator('.fileCard', has_text='menu.pdf')
            card.locator('.fileButtons').wait_for()
            self.assertFalse(card.locator('.fileRead').is_visible())      # nothing is read into the site unasked
            card.get_by_role('checkbox').nth(1).check()
            self.assertTrue(card.locator('textarea').input_value().strip())
            card.locator('.fileButtons button').first.click()
            card.get_by_text('נשמר').wait_for()
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth - innerWidth'), 0)
            card.locator('.fileButtons button').nth(1).click()
            card.wait_for(state='detached')
            self.assertEqual(self.keys(store), [])

    def test_a_locked_pdf_is_said_in_the_customers_language(self):
        with sync_playwright() as p:
            page, _, tmp, store = self.open(p, 'owner')
            (tmp / 'locked.pdf').write_bytes(pdf(password='x'))
            self.attach(page, tmp / 'locked.pdf')
            page.get_by_text('ה-PDF מוגן בסיסמה').wait_for()
            self.assertEqual(self.keys(store), [])

    def test_cancel_stops_the_upload_and_removes_what_arrived(self):
        with sync_playwright() as p:
            page, _, tmp, store = self.open(p, 'owner')
            (tmp / 'menu.pdf').write_bytes(pdf())
            held = []
            page.route('**/parts/*', lambda route: held.append(route))
            self.attach(page, tmp / 'menu.pdf')
            card = page.locator('.fileCard', has_text='menu.pdf')
            card.locator('progress').wait_for()
            with page.expect_response(lambda r: r.request.method == 'DELETE'):
                card.locator('button').click()
            self.assertEqual(page.locator('.fileCard').count(), 0)
            self.assertEqual(self.keys(store), [])

    def test_a_waiting_file_card_does_not_take_the_next_message(self):
        with sync_playwright() as p:
            page, _, tmp, store = self.open(p, 'owner')
            (tmp / 'menu.pdf').write_bytes(pdf())
            sent = []
            page.on('request', lambda r: sent.append(r.post_data or '') if r.method == 'POST' else None)
            self.attach(page, tmp / 'menu.pdf')
            page.locator('.fileCard .fileButtons').wait_for()
            for words in ('תוסיף גם שעות פתיחה', 'Make the title green', 'أضف رقم الهاتف'):
                page.fill('#chatInput', words)
                with page.expect_request(lambda r: r.method == 'POST' and words in (r.post_data_json or {}).values()):
                    page.locator('#chatForm button[type=submit]').click()
                page.wait_for_function("() => !document.querySelector('#chatForm button[type=submit]').disabled")
            self.assertEqual(page.locator('.fileCard').count(), 1)
            self.assertFalse(any('use' in body for body in sent))

    def test_a_phone_video_over_the_limit_is_said_before_a_byte_is_sent(self):
        with sync_playwright() as p:
            page, _, tmp, store = self.open(p, 'owner')
            with open(tmp / 'phone.mp4', 'wb') as f:
                f.truncate(48 * 1024 * 1024)
            posted = []
            page.on('request', lambda r: posted.append(r.url) if r.method == 'POST' else None)
            self.attach(page, tmp / 'phone.mp4')
            page.get_by_text('הקובץ גדול מדי').wait_for()
            self.assertEqual(posted, [])                  # not even the upload was opened
            self.assertEqual(self.keys(store), [])

    def test_after_the_site_exists_the_card_says_so_and_one_button_puts_the_file_in(self):
        with sync_playwright() as p:
            page, _, tmp, _ = self.open(p, 'owner')
            (tmp / 'menu.pdf').write_bytes(pdf())
            sent = []

            def answer(route):
                if route.request.method == 'POST':
                    sent.append(route.request.post_data_json)
                    return route.fulfill(status=202, json={'status': 'queued', 'modification_id': 'mod_1'})
                return route.fulfill(json={'modification_id': 'mod_1', 'status': 'QUEUED'})

            page.route('**/modifications**', answer)
            page.route('**/files?version_id=*', lambda r: r.fulfill(json={'files': [], 'site_outdated': True}))
            page.evaluate("() => { S.versions = [{id: 'v_1'}]; }")
            self.attach(page, tmp / 'menu.pdf')
            card = page.locator('.fileCard', has_text='menu.pdf')
            card.locator('.fileButtons').wait_for()
            card.get_by_role('checkbox').first.check()
            card.locator('.fileButtons button').first.click()
            bar = page.locator('#fileSite')
            bar.get_by_text('האתר עוד לא מציג את מה שבחרתם.').wait_for()
            bar.get_by_text('בלי בינה מלאכותית ובלי חיוב').wait_for()
            self.assertEqual(sent, [])                                    # nothing changes the site unasked
            self.assertEqual(bar.locator('button').inner_text(), 'להוריד מהאתר עכשיו')   # nothing is chosen: it takes out
            bar.locator('button').click()
            bar.wait_for(state='detached')
            self.assertEqual([(b['customer_files'], bool(b['followup'])) for b in sent], [(True, True)])

    def test_a_game_project_keeps_the_button_as_it_was(self):
        with mock.patch.object(IA, '_project_is_game', lambda project_id: True), sync_playwright() as p:
            page, _, tmp, _ = self.open(p, 'owner')
            with page.expect_file_chooser():
                page.click('#attachBtn')
            self.assertEqual(page.get_attribute('#attachInput', 'accept'), PICTURES)
            self.assertEqual(page.locator('.fileCard').count(), 0)
            self.assertNotIn('files_for', page.inner_text('body'))

    def test_off_the_button_takes_pictures_only_and_asks_nothing_about_files(self):
        with sync_playwright() as p:
            page, seen, tmp, _ = self.open(p, 'off')
            with page.expect_file_chooser():
                page.click('#attachBtn')
            self.assertEqual(page.get_attribute('#attachInput', 'accept'), PICTURES)
            self.assertEqual([u for u in seen if '/files' in u], [])
            self.assertEqual(page.locator('#fileCards').count(), 0)


if __name__ == '__main__':
    unittest.main()
