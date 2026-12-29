"""The screen of saved characters (the owner, 2026-12-28) in real Chromium: a phone (touch, Hebrew) and a desktop (English, Arabic).

The real app (uvicorn in this process), the real app.js and app.css, the real routes and libraries; the object store is the real S3ArtifactStore over the
in-memory bucket of tests/test_saved_characters.py, which is also how a store that does not answer, or that refuses a deletion, is made. The signed-up
account is made the owner's (the gate that offers the screen). browser-python's saved-characters job runs it and fails on a skip.
SAVED_CHARACTERS_SHOTS=<dir> saves the screenshots."""
from __future__ import annotations

import io
import os
import socket
import threading
import time
import unittest
import uuid
from pathlib import Path

import pytest

try:
    from playwright import sync_api
except ImportError:          # v24-ci installs no Python playwright; unittest and pytest both read SkipTest as a skip
    raise unittest.SkipTest('needs Python playwright')

from PIL import Image, ImageDraw

from omni_prod import investor_app as IA
from omni_prod import pricing
from omni_prod.game_motion_library import Characters, Library
from tests.test_saved_characters import Bucket, real_store

SHOTS = os.environ.get('SAVED_CHARACTERS_SHOTS', '')


def figure(body, head) -> bytes:
    im = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((78, 96, 178, 210), radius=30, fill=body)
    d.ellipse((74, 20, 182, 128), fill=head)
    d.ellipse((102, 60, 120, 78), fill=(20, 20, 40))
    d.ellipse((136, 60, 154, 78), fill=(20, 20, 40))
    d.rectangle((92, 200, 118, 240), fill=body)
    d.rectangle((138, 200, 164, 240), fill=body)
    out = io.BytesIO()
    im.save(out, 'PNG')
    return out.getvalue()


def seed(store, account):
    """Three characters, the first two with saved motions, written by the libraries a build writes with."""
    drawings, motions = Characters(store, account_id=account), Library(store, account_id=account)
    for n, (name, kind, colour, moves) in enumerate((('טייסת החלל', 'hero', (230, 120, 30, 255), ('idle', 'walk', 'jump', 'win')),
                                                       ('רחפן אדום', 'enemy', (200, 40, 40, 255), ('idle', 'attack')),
                                                       ('מלך הסלעים', 'boss', (90, 90, 160, 255), ()))):
        data = figure(colour, (250, 205, 160, 255))
        drawings.save(drawings.key(kind=kind, name=name, description=name, style=None), data, {'role': name, 'kind': kind, 'mime': 'image/png'})
        for motion in moves:
            motions.keep(data, name, name, motion, '480p', motion, f'clip {n} {motion}'.encode(), {})


@pytest.fixture(scope='module')
def server():
    import uvicorn
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(IA.app, host='127.0.0.1', port=port, log_level='warning'))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.1)
    assert srv.started
    yield f'http://127.0.0.1:{port}'
    srv.should_exit = True
    thread.join(20)


@pytest.fixture(scope='module')
def browser():
    with sync_api.sync_playwright() as p:
        exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
        if not exe and Path('/opt/pw-browsers/chromium').exists():
            exe = '/opt/pw-browsers/chromium'
        b = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'], **({'executable_path': exe} if exe else {}))
        yield b
        b.close()


PHONE = dict(viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True, device_scale_factor=2)
DESKTOP = dict(viewport={'width': 1280, 'height': 800})


class Screen:
    def __init__(self, browser, base, monkeypatch, device, *, seeded=True, owner=True):
        monkeypatch.setenv('OMNI_GAME_VIDEO', 'owner')
        self.bucket = Bucket()
        store = real_store(self.bucket)
        monkeypatch.setattr(IA._v28.engine.workspace, 'storage', store, raising=False)
        self.context = browser.new_context(base_url=base, **device)
        self.page = page = self.context.new_page()
        self.phone = device is PHONE
        page.set_default_timeout(15000)
        self.errors = []
        page.on('pageerror', lambda e: self.errors.append(str(e)))
        email = f'chars-{uuid.uuid4().hex[:10]}@example.test'
        got = page.request.post(base + '/api/v28/auth/register', data={'email': email, 'password': uuid.uuid4().hex}, headers={'Origin': base})
        assert got.ok, got.text()
        account = got.json()['user']['id']
        if owner:
            monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', account)
        if seeded:
            seed(store, account)
        page.goto('/')
        page.locator('#workspaceView').wait_for()

    def press(self, locator):
        locator.tap() if self.phone else locator.click()

    def open(self):
        if self.phone:
            self.press(self.page.locator('#mobileMenuBtn'))
        self.press(self.page.locator('#sbCharacters'))
        self.page.locator('#characterList').wait_for(state='attached')
        self.page.locator('#characterLoading').wait_for(state='hidden')

    def cards(self):
        return self.page.locator('#characterList .characterCard strong').all_text_contents()

    def delete(self, name, answer):
        self.press(self.page.locator('#characterList .characterCard', has_text=name).locator('button'))
        assert self.page.evaluate('() => document.activeElement.id') == 'characterKeep'          # the safe choice first
        self.press(self.page.locator(f'#{answer}'))

    def said(self, text):
        self.page.wait_for_function('s => document.getElementById("characterStatus").textContent.includes(s)', arg=text)

    def pictures_drawn(self):
        self.page.wait_for_function('() => [...document.querySelectorAll("#characterList img")].every(i => i.complete && i.naturalWidth > 0)')

    def fits(self):
        assert not self.page.evaluate('() => document.documentElement.scrollWidth > innerWidth || [...document.querySelectorAll("dialog[open]")].some(d => d.scrollWidth > d.clientWidth)')

    def shot(self, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(Path(SHOTS) / f'{name}.png'))


@pytest.fixture
def screen(browser, server, monkeypatch):
    made = []

    def make(device, **kw):
        made.append(Screen(browser, server, monkeypatch, device, **kw))
        return made[-1]
    yield make
    for s in made:
        assert s.errors == []
        s.context.close()


def test_on_a_phone_in_hebrew_the_characters_are_seen_and_one_is_deleted_after_one_confirmation(screen):
    s = screen(PHONE)
    page = s.page
    s.open()
    assert page.evaluate('() => [document.documentElement.dir, document.documentElement.lang]') == ['rtl', 'he']
    assert sorted(s.cards()) == sorted(['טייסת החלל', 'רחפן אדום', 'מלך הסלעים'])
    s.pictures_drawn()
    pilot = page.locator('#characterList .characterCard', has_text='טייסת החלל')
    said = pilot.inner_text()
    assert 'גיבור' in said and 'נשמרה ב־' in said and all(w in said for w in ('תנועות שמורות:', 'עמידה', 'הליכה', 'קפיצה', 'ניצחון'))
    assert 'אין תנועות שמורות' in page.locator('#characterList .characterCard', has_text='מלך הסלעים').inner_text()
    assert page.evaluate('() => [...document.querySelectorAll("#characterList button")].every(b => b.getBoundingClientRect().height >= 44)')
    s.fits()
    s.shot('phone-grid-he')
    s.press(pilot.locator('button'))
    assert 'טייסת החלל' in page.locator('#characterDeleteTitle').inner_text()
    assert 'משחקים שכבר נבנו ממשיכים לעבוד' in page.locator('#characterDeleteBody').inner_text()
    assert 'המשך של משחק קודם שהשתמש בדמות הזו עלול לשמור אותה שוב' in page.locator('#characterDeleteBody').inner_text()
    s.fits()
    s.shot('phone-confirm-he')
    held = dict(s.bucket.o)
    s.press(page.locator('#characterKeep'))
    assert len(s.cards()) == 3 and s.bucket.o == held
    s.delete('טייסת החלל', 'characterDeleteYes')
    s.said('הדמות נמחקה.')
    assert sorted(s.cards()) == sorted(['רחפן אדום', 'מלך הסלעים'])
    assert not [v for v in s.bucket.o.values() if 'טייסת'.encode() in v[0]]
    s.shot('phone-deleted-he')


def test_a_partial_deletion_is_said_and_the_card_stays_until_it_is_finished(screen):
    s = screen(PHONE)
    s.open()
    s.bucket.fail = ('motion-library/v1/clips/',)
    s.delete('רחפן אדום', 'characterDeleteYes')
    s.said('הדמות לא נמחקה עד הסוף')
    s.page.locator('#characterLoading').wait_for(state='hidden')
    assert 'רחפן אדום' in s.cards() and s.page.locator('#characterStatus.msg').is_visible()
    s.shot('phone-partial-he')
    s.bucket.fail = ()
    s.delete('רחפן אדום', 'characterDeleteYes')
    s.said('הדמות נמחקה.')
    assert 'רחפן אדום' not in s.cards()


def test_a_failure_that_arrives_after_the_screen_was_closed_is_said_when_it_is_opened_again(screen):
    s = screen(DESKTOP)
    page = s.page
    s.open()
    held = []
    page.route('**/api/v28/me/characters/*', lambda route: held.append(route) if route.request.method == 'DELETE' else route.continue_())
    s.delete('רחפן אדום', 'characterDeleteYes')
    s.said('מוחק')
    page.keyboard.press('Escape')
    page.locator('#workspaceDialog').wait_for(state='hidden')
    s.bucket.fail = ('motion-library/v1/picture/',)          # the server's own "partly deleted" answer
    held[0].continue_()
    page.wait_for_function('() => characterFailure !== null')
    s.open()
    s.said('לא נמחקה עד הסוף')
    assert 'רחפן אדום' in s.cards()


def test_loading_a_store_that_does_not_answer_and_the_empty_state(screen):
    s = screen(PHONE, seeded=False)
    page = s.page
    held = []
    page.route('**/api/v28/me/characters', lambda route: held.append(route))
    s.press(page.locator('#mobileMenuBtn'))
    s.press(page.locator('#sbCharacters'))
    page.locator('#characterLoading').wait_for()
    assert not page.locator('#characterEmpty').is_visible()
    s.bucket.down = True
    page.wait_for_timeout(100)
    held[0].continue_()
    page.unroute('**/api/v28/me/characters')
    s.said('אי אפשר לגשת כרגע לדמויות השמורות')
    assert page.locator('#characterRetry').is_visible() and not page.locator('#characterEmpty').is_visible()
    s.shot('phone-error-he')
    s.bucket.down = False
    s.press(page.locator('#characterRetry'))
    page.locator('#characterEmpty').wait_for()
    assert s.cards() == [] and not page.locator('#characterRetry').is_visible()
    s.fits()
    s.shot('phone-empty-he')


def test_on_a_desktop_in_english_and_arabic(screen):
    s = screen(DESKTOP)
    page = s.page
    for code, direction, title, moves in (('en', 'ltr', 'My characters', 'Saved motions:'), ('ar', 'rtl', 'شخصياتي', 'الحركات المحفوظة:')):
        if not page.locator('#langBtn2').is_visible():
            page.locator('#sbSettings summary').click()
        page.locator('#langBtn2').select_option(code)
        s.open()
        assert page.evaluate('() => document.documentElement.dir') == direction
        assert page.locator('#workspaceDialogTitle').inner_text() == title
        assert moves in page.locator('#characterList').inner_text() and len(s.cards()) == 3
        s.pictures_drawn()
        s.fits()
        s.shot(f'desktop-grid-{code}')
        page.keyboard.press('Escape')


def test_the_screen_is_not_offered_to_an_account_without_the_library(screen):
    s = screen(DESKTOP, owner=False, seeded=False)
    assert not s.page.locator('#sbCharacters').is_visible()


# ---- the side menu of a phone (the owner, 2026-12-28: he could not find "my characters", the menu looked as if it ended above it) ----
SMALL_PHONE = dict(PHONE, viewport={'width': 390, 'height': 740})
SEEN = '''id => { const n = document.getElementById(id), r = n.getBoundingClientRect(), at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return r.height > 0 && (at === n || n.contains(at) || (n.disabled && at === n.parentNode)); }'''


def test_on_a_small_phone_my_characters_is_seen_first_and_the_menu_says_that_it_goes_on(screen):
    s = screen(SMALL_PHONE)
    page = s.page
    s.phone = True
    for n in range(5):          # the way the app itself starts a project
        assert page.evaluate('async t => Boolean(await api("/api/v28/projects", { method: "POST", body: { title: t } }))', f'project number {n}')
    page.reload()
    page.locator('#workspaceView').wait_for()
    page.locator('#mobileMenuBtn').tap()
    page.wait_for_function('() => document.querySelectorAll("#sbProjects li").length === 5 && !document.getElementById("sbCharacters").hidden')
    page.wait_for_function('() => Math.abs(document.getElementById("sidebar").getBoundingClientRect().right - innerWidth) < 2')
    links = ['sbCharacters', 'sbAll', 'sbTemplates', 'sbDomains', 'projectMenuBtn']
    assert page.evaluate('() => [...document.querySelectorAll(".sbLinks button")].map(b => b.id)') == links
    assert page.evaluate(SEEN, 'sbCharacters')          # without scrolling
    arrow = '() => getComputedStyle(document.querySelector("#sidebar .sbFoot"), "::before").content'
    hidden = [i for i in links if not page.evaluate(SEEN, i)]
    assert hidden, 'this size no longer hides a link: the cue is not exercised'
    page.wait_for_function('() => document.getElementById("sidebar").classList.contains("more")')
    assert page.evaluate(arrow) == '"▾"'
    s.shot('phone-menu-he')
    for i in links:          # every link is reached by scrolling the menu as a whole
        page.evaluate('id => document.getElementById(id).scrollIntoView({ block: "center" })', i)
        assert page.evaluate(SEEN, i), i
    page.evaluate('() => { const n = document.getElementById("sidebar"); n.scrollTop = n.scrollHeight; }')
    page.wait_for_function('() => !document.getElementById("sidebar").classList.contains("more")')
    assert page.evaluate(arrow) == 'none'
