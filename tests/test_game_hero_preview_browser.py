"""Owner 2026-12-18: the hero preview card is EXECUTED in a real browser. The shipped index.html and app.js load in Chromium (the API is answered from
fixtures, the page's own boot runs); under a message that carries one picture the owner sees the card, asks for the character, sees the picture and the quoted
price, and approves it. For any other account (the server says `enabled: false`) nothing is drawn, and a failed preview is said on the page.
Runs in browser-python's `Free game tests` step, where a skip fails; v24-ci has no Python playwright and skips it."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python does
    HAVE_BROWSER = False

from omni_prod import photo_consent as PC

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'omni_prod' / 'assets'
SHOT = os.environ.get('OMNI_SHOT_DIR')


def _hero_png() -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new('RGB', (192, 256), (0, 255, 0))
    ImageDraw.Draw(im).ellipse((46, 20, 146, 120), fill=(240, 190, 150))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


HERO = _hero_png()
SHOWN = {'hero_sha256': hashlib.sha256(HERO).hexdigest(), 'photo_sha256': 'a' * 64, 'quote_usd': '0.15', 'reused': False,
         'note': "the only picture was taken as the person (its role is 'other', not a product or a place); reject it if it is not", 'image_base64': base64.b64encode(HERO).decode()}


def _launch(p):
    exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
    if not exe:
        guess = p.chromium.executable_path
        exe = guess if guess and Path(guess).exists() else None
    kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
    if exe:
        kw['executable_path'] = exe
    return p.chromium.launch(**kw)


def _open(browser, *, enabled=True, preview_status=200, choice='video', lang='en', width=1100, refuse=None, stopped=None):
    page = browser.new_page(viewport={'width': width, 'height': 900}, device_scale_factor=2 if SHOT else 1)
    page.set_default_timeout(10_000)          # everything here is served by the test itself: a wait that needs longer is a failure, and the mutations wait for it
    page.add_init_script(f"try {{ localStorage.setItem('148ai_lang', '{lang}'); }} catch (e) {{}}")
    seen = {'preview': 0, 'approve': [], 'reject': [], 'consent': [], 'choice': choice}

    def answer(route):
        path = '/' + route.request.url.split('?')[0].split('//', 1)[1].split('/', 1)[1]
        j = lambda body, status=200: route.fulfill(status=status, content_type='application/json', body=json.dumps(body))   # noqa: E731
        if path == '/fixture':
            return route.fulfill(content_type='text/html', body=(ASSETS / 'index.html').read_text(encoding='utf-8'))
        if path.startswith('/assets/'):
            f = ASSETS / path[len('/assets/'):]
            ctype = 'application/javascript' if f.suffix == '.js' else 'text/css' if f.suffix == '.css' else None
            return route.fulfill(path=str(f), **({'content_type': ctype} if ctype else {}))
        if path == '/api/v28/me':
            return j({'email': 'owner@example.test', 'is_founder': True})
        if path == '/api/v28/m5/status':
            return j({'blockers': []})
        if path == '/api/v28/projects':
            return j({'projects': [{'id': 'p1', 'title': 'Game'}]})
        if path.endswith('/conversation'):
            return j({'messages': [{'role': 'customer', 'content': 'create me a game from this', 'attachments': [{'id': 'att_' + '1' * 32}]}], 'turn': {'actions': []}})
        if path.endswith('/builds/latest'):
            return j({'build': None})
        if path.endswith('/game-hero-preview') and route.request.method == 'GET':
            return j({'enabled': True, 'question': PC.question(), 'choice': seen['choice'], 'final': False} if enabled else {'enabled': False})
        if path.endswith('/game-hero-preview/consent'):
            sent = json.loads(route.request.post_data)
            seen['consent'].append(sent)
            if refuse:
                return j({'detail': {'error': 'photo_consent_refused', 'message': refuse}}, 409)
            seen['choice'] = sent['choice']
            return j({'choice': sent['choice'], 'version': PC.VERSION, 'build': stopped})
        if path.endswith('/game-hero-preview') and route.request.method == 'POST':
            seen['preview'] += 1
            return j(SHOWN, 200) if preview_status == 200 else j({'detail': {'error': 'hero_preview_failed', 'message': 'the provider ended hero as FAILED'}}, preview_status)
        if path.endswith('/game-hero-preview/reject'):
            seen['reject'].append(json.loads(route.request.post_data))
            return j({'rejected': True})
        if path.endswith('/game-hero-preview/approve'):
            seen['approve'].append(json.loads(route.request.post_data))
            return j({'approved': True})
        if '/attachments/' in path:
            return route.fulfill(content_type='image/png', body=HERO)
        if path.startswith('/api/'):
            return j({})
        return route.fulfill(status=404, body='')

    page.route('**/*', answer)
    page.goto('http://platform.test/fixture#project=p1')
    page.wait_for_function('() => typeof S === "object" && S.signedIn && S.chat && S.me')
    return page, seen


@unittest.skipUnless(HAVE_BROWSER, 'Python playwright is required')
class TheHeroCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = _launch(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def test_the_owner_asks_sees_the_picture_and_the_price_and_approves(self):
        page, seen = _open(self.browser)
        page.get_by_role('button', name='Show the cartoon character').click()
        img = page.locator('.heroCard img.heroPreview')
        img.wait_for()
        page.wait_for_function('() => { const i = document.querySelector(".heroCard img.heroPreview"); return i && i.complete && i.naturalWidth === 192; }')
        card = page.locator('.heroCard').inner_text()
        self.assertIn('0.15 USD', card)
        self.assertIn('taken as the person', card)
        self.assertEqual(seen['preview'], 1)
        if SHOT:
            page.locator('.heroCard').screenshot(path=str(Path(SHOT) / 'hero-card.png'))
        page.get_by_role('button', name='Approve the character').click()
        page.get_by_text('Approved. The build uses it and does not pay for it again.').wait_for()
        self.assertEqual(seen['approve'], [{'photo_sha256': 'a' * 64, 'hero_sha256': SHOWN['hero_sha256']}])
        self.assertEqual(page.get_by_role('button', name='Approve the character').count(), 0)
        page.close()

    def test_rejecting_approves_nothing(self):
        page, seen = _open(self.browser)
        page.get_by_role('button', name='Show the cartoon character').click()
        page.locator('.heroCard img.heroPreview').wait_for()
        page.get_by_role('button', name='Not right, no character from this photo').click()
        page.get_by_text('Rejected. The build will make no character from this photo.').wait_for()
        self.assertEqual(seen['approve'], [])
        self.assertEqual(seen['reject'], [{'photo_sha256': 'a' * 64}])
        page.close()

    def test_a_failed_preview_is_said_on_the_page_and_no_picture_is_drawn(self):
        page, seen = _open(self.browser, preview_status=422)
        page.get_by_role('button', name='Show the cartoon character').click()
        page.get_by_text('No character was made:').wait_for()
        self.assertIn('FAILED', page.locator('.heroCard').inner_text())
        self.assertEqual(page.locator('.heroCard img.heroPreview').count(), 0)
        page.close()

    def test_for_any_other_account_nothing_is_drawn(self):
        page, seen = _open(self.browser, enabled=False)
        page.wait_for_selector('.bubble.customer')
        page.wait_for_timeout(500)
        self.assertEqual(page.locator('.heroCard').count(), 0)
        self.assertEqual(seen['preview'], 0)
        page.close()

    # ---- the question about the photo (omni_prod/photo_consent.py, 2026-12-27) ----
    def test_the_question_comes_first_the_box_starts_empty_and_only_a_refusal_needs_no_tick(self):
        page, seen = _open(self.browser, choice=None)
        card = page.locator('.heroCard')
        page.get_by_role('button', name='Show the cartoon character').click()          # the question opens when the character is asked for
        card.locator('.photoQuestion').wait_for()
        self.assertEqual(seen['preview'], 0)
        for line in PC.QUESTION['en']['lines']:
            self.assertIn(line, card.inner_text())
        self.assertEqual(page.get_by_role('button', name='Show the cartoon character').count(), 0)
        box = card.locator('input[type=checkbox]')
        self.assertFalse(box.is_checked())
        off = lambda: [card.locator(f'[data-choice={c}]').is_disabled() for c in ('video', 'draw', 'none')]          # noqa: E731
        self.assertEqual(off(), [True, True, False])
        box.check()
        self.assertEqual(off(), [False, False, False])
        page.evaluate('() => renderChat()')                       # the conversation is drawn again while the owner reads: his tick stays
        self.assertTrue(card.locator('input[type=checkbox]').is_checked())
        self.assertEqual(off(), [False, False, False])
        if SHOT:
            card.screenshot(path=str(Path(SHOT) / 'question-en.png'))
        card.locator('[data-choice=draw]').click()
        page.get_by_role('button', name='Show the cartoon character').wait_for()
        self.assertEqual(seen['consent'], [{'attachment_id': 'att_' + '1' * 32, 'choice': 'draw', 'confirmed': True, 'version': PC.VERSION, 'lang': 'en'}])
        self.assertIn('Your answer about the photo: Drawing only', card.inner_text())
        self.assertEqual(seen['preview'], 0)                      # the answer itself sends no photo
        page.close()

    def test_a_refusal_is_said_and_can_be_changed_and_the_tick_is_asked_again(self):
        page, seen = _open(self.browser, choice='video')
        card = page.locator('.heroCard')
        page.get_by_role('button', name='Change the answer').click()
        card.locator('[data-choice=none]').click()
        page.get_by_text('The photo and everything drawn from it stay out of the game.').wait_for()
        self.assertEqual(page.get_by_role('button', name='Show the cartoon character').count(), 0)
        self.assertEqual([(x['choice'], x['confirmed']) for x in seen['consent']], [('none', False)])
        page.get_by_role('button', name='Change the answer').click()
        self.assertFalse(card.locator('input[type=checkbox]').is_checked())
        self.assertTrue(card.locator('[data-choice=video]').is_disabled())
        page.close()

    def test_an_answer_the_server_did_not_take_is_said_and_the_question_stays(self):
        page, seen = _open(self.browser, choice=None, refuse='the words changed')
        card = page.locator('.heroCard')
        page.get_by_role('button', name='Show the cartoon character').click()
        card.locator('input[type=checkbox]').check()
        card.locator('[data-choice=video]').click()
        card.locator('[role=alert]').wait_for()
        self.assertEqual(card.locator('.photoQuestion').count(), 1)
        self.assertEqual(page.get_by_role('button', name='Show the cartoon character').count(), 0)
        page.close()

    def test_the_question_fits_a_phone_in_hebrew_and_arabic(self):
        for lang in ('he', 'ar'):
            page, _seen = _open(self.browser, choice=None, lang=lang, width=390)
            card = page.locator('.heroCard')
            card.locator('button').click()
            card.locator('.photoQuestion').wait_for()
            self.assertIn(PC.QUESTION[lang]['box'], card.inner_text())
            self.assertTrue(page.evaluate("() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('.photoQuestion button')].every(b => { const r = b.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.height >= 40; })"))
            if SHOT:
                card.screenshot(path=str(Path(SHOT) / f'question-{lang}.png'))
            page.close()

    def _stopped_build(self, page, earlier):
        """The owner presses the approval; the server stops it for the question. `earlier`: the build that is on the screen already (None: none)."""
        page.locator('.heroCard').wait_for()
        page.evaluate("""async ([needed, earlier]) => {
            S.build = earlier;
            S.plan = { can_build: true, build_contract_id: 'c1', blockers: [], capabilities: [], infrastructure: [], product: { title: 'Game', summary: 's', user_roles: [], data_requirements: [], required_integrations: [] }, dismissed_capabilities: [], clarification_questions: [], phases: [], requirements: [], unavailable_requirements: [] };
            const real = api; window.requestBriefPlan = async () => {};
            api = async (path, o) => { if (path.endsWith('/builds') && o && o.method === 'POST') { window.sent = (window.sent || 0) + 1;
                if (window.sent === 1) throw new ApiError(409, { error: 'photo_consent_needed', attachment_id: 'att_' + '1'.repeat(32), messages: needed }); throw new ApiError(400, { error: 'x', message: 'later' }); } return real(path, o); };
            await startBuild();
        }""", [PC.NEEDED, earlier])
        plan = page.locator('#planPanel .heroCard')
        plan.wait_for()
        self.assertEqual(page.evaluate('() => S.buildAdmissionError'), PC.NEEDED['en'])
        self.assertIn('After you answer, press the build approval again.', plan.inner_text())
        return plan

    def test_a_build_the_server_stopped_for_the_answer_shows_the_question_beside_the_approval(self):
        for earlier in (None, {'id': 'b0', 'status': 'failed', 'evidence': {}}, {'id': 'b0', 'status': 'ready', 'evidence': {}}):          # also with an earlier build on the screen
            with self.subTest(earlier=earlier):
                page, seen = _open(self.browser, choice=None)
                plan = self._stopped_build(page, earlier)
                plan.locator('input[type=checkbox]').check()
                plan.locator('[data-choice=video]').click()
                page.wait_for_function('() => S.photoWaiting === null')
                self.assertEqual(page.evaluate('() => S.buildAdmissionError'), '')
                self.assertEqual(page.locator('#planPanel .heroCard').count(), 0)
                self.assertEqual([x['choice'] for x in seen['consent']], ['video'])
                page.close()

    def test_an_answer_under_the_message_also_takes_the_question_away_from_the_approval(self):
        page, _seen = _open(self.browser, choice=None)
        self._stopped_build(page, None)
        chat = page.locator('#chat .heroCard') if page.locator('#chat .heroCard').count() else page.locator('.heroCard').first
        page.evaluate("() => { heroState['att_' + '1'.repeat(32)].asking = true; renderChat(); openTab('chat'); }")
        chat.locator('[data-choice=none]').evaluate('b => b.click()')
        page.wait_for_function('() => S.photoWaiting === null')
        self.assertEqual(page.locator('#planPanel .heroCard').count(), 0)
        page.close()

    def test_a_build_that_was_stopped_by_the_answer_is_said(self):
        for stopped, line in (('cancel_requested', 'is being stopped'), ('not_stopped', 'could not be stopped')):
            page, _seen = _open(self.browser, choice='video', stopped=stopped)
            page.locator('.heroCard').wait_for()
            page.evaluate("() => { S.build = { id: 'b1', status: 'running', evidence: {} }; }")
            page.get_by_role('button', name='Change the answer').click()
            page.get_by_text('A build is running now.').wait_for()
            page.locator('.heroCard [data-choice=none]').click()
            page.locator('.heroCard [role=alert]', has_text=line).wait_for()
            page.evaluate("() => { S.build = null; S.plan = { can_build: true, build_contract_id: 'c' }; startBuild().catch(() => {}); renderChat(); }")
            self.assertEqual(page.locator('.heroCard [role=alert]').count(), 0)          # the next build is another one
            page.close()

    def test_a_question_that_could_not_be_read_is_silent_for_everybody_and_said_with_a_retry_to_the_owner(self):
        for owner in (False, True):
            page, _seen = _open(self.browser, enabled=False)
            page.wait_for_selector('.bubble.customer')
            page.evaluate("""(owner) => { heroOwner = owner; for (const k of Object.keys(heroState)) delete heroState[k];
                const real = api; window.left = 1; api = async (path, o) => { if (path.includes('/game-hero-preview?') && window.left-- > 0) throw new ApiError(500, { message: 'broken' }); return real(path, o); }; renderChat(); }""", owner)
            page.wait_for_function("() => Object.values(heroState).some(s => s.status === 'unread')")
            page.wait_for_timeout(200)
            self.assertEqual(page.locator('.heroCard').count(), 1 if owner else 0)
            if owner:
                page.locator('.heroCard button').click()
                page.wait_for_function("() => Object.values(heroState).some(s => s.status === 'off')")          # asked again, and this server says: not for this account
            page.close()


if __name__ == '__main__':
    unittest.main()
