"""Three and four action buttons in a real Chromium (OMNI_GAME_BUTTONS; studio.js ACTION_NAMES, assemble.py `.padside.right.many`, physics.js OTHER_STRIKE, probe.py button_actions). Browser-only.

The owner, 2026-12-28: "I asked a game for 3 action buttons, got 2, and both were only a punch". Not tested, and not testable here: a real thumb, Safari on an iPhone.
Mutations: tests/negative_controls/game_buttons_browser.json."""
from __future__ import annotations

import contextlib
import functools
import http.server
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from omni_prod.game_free import assemble
from omni_prod.game_free import buttons as BT
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

PHONE, SIDEWAYS, SMALL = (390, 844), (844, 390), (360, 640)
LABEL = {'action': 'P', 'action2': 'K', 'action3': 'J', 'action4': 'S'}
BODY = ("if (input.pressed('action')) a.act('punch'); if (input.pressed('action2')) a.act('kick'); if (input.pressed('action3')) a.jump(); if (input.pressed('action4')) a.act('special'); "
        "if (input.action3) g.meter('action3', 0.5);")
GAME = ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'dpad', ways: ['left', 'right'], buttons: [BUTTONS] }, "
        "init: function (g) { g.state.a = Studio.actor(g, 'hero', { x: 200, y: 300 }); g.track(g.state.a, ['x']); window.__g = g; window.__held = {}; }, "
        "update: function (g, dt, input) { var a = g.state.a; g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom }; a.x += input.x * 240 * dt; BODY a.update(dt); "
        "['action', 'action2', 'action3', 'action4'].forEach(function (n) { if (input[n]) window.__held[n] = true; }); if (a.busy) window.__pose = a.pose().state; }, "
        "draw: function (g, c) { var a = g.state.a; for (var r = 0; r < 12; r++) { c.fillStyle = 'rgb(' + r * 14 + ',60,' + (200 - r * 12) + ')'; c.fillRect(g.cam.x, g.H * r / 12, g.W, g.H / 12 + 1); } c.fillStyle = '#fff'; c.fillRect(a.x, g.H * 0.55, 40, 80); } });")


def code(n, body=BODY):
    names = list(BT.NAMES[:n])
    return GAME.replace('BUTTONS', ', '.join(f"{{ name: '{x}', label: '{LABEL[x]}', aria: '{x}' }}" for x in names)).replace('BODY', body)


def page_of(source, buttons=True, phone=True, art=None):
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        return assemble.build_page(source, title='t', lang='en', phone=phone, buttons=buttons, art=art)


@contextlib.contextmanager
def opened(html, size=SIDEWAYS):
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            page = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True, device_scale_factor=1).new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.set_content(html)
            page.wait_for_function('() => window.__studio')
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(300)
            yield page
            assert not errors, errors
        finally:
            browser.close()


RECTS = """() => [...document.querySelectorAll('#touch .tb, .stick')].filter(e => !e.hidden).map(e => { const r = e.getBoundingClientRect();
  return { act: e.classList.contains('act'), x0: r.left, y0: r.top, x1: r.right, y1: r.bottom }; })"""


def apart(a, b):
    return a['x1'] <= b['x0'] or b['x1'] <= a['x0'] or a['y1'] <= b['y0'] or b['y1'] <= a['y0']


@contextlib.contextmanager
def served(directory):
    handler = functools.partial(type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None}), directory=directory)
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    served.port = server.server_address[1]
    try:
        yield
    finally:
        server.shutdown()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheLayout(unittest.TestCase):
    def test_three_and_four_buttons_fit_a_thumb_and_cover_nothing(self):
        for n in (3, 4):
            for phone in (True, False):
                for size in (PHONE, SIDEWAYS, SMALL):
                    with self.subTest(n=n, phone=phone, size=size), opened(page_of(code(n), phone=phone), size) as page:
                        rects = page.evaluate(RECTS)
                        self.assertEqual(sum(r['act'] for r in rects), n)
                        for i, a in enumerate(rects):
                            self.assertTrue(a['x0'] >= -0.5 and a['y0'] >= -0.5 and a['x1'] <= size[0] + 0.5 and a['y1'] <= size[1] + 0.5, a)
                            self.assertTrue(min(a['x1'] - a['x0'], a['y1'] - a['y0']) >= P.MIN_TARGET_PX, a)
                            for b in rects[i + 1:]:
                                self.assertTrue(apart(a, b), (a, b))

    def test_one_and_two_buttons_are_where_they_were(self):
        for n in (1, 2):
            for size in (PHONE, SIDEWAYS):
                with self.subTest(n=n, size=size):
                    got = []
                    for flag in (False, True):
                        with opened(page_of(code(n), buttons=flag), size) as page:
                            got.append(page.evaluate(RECTS))
                    self.assertEqual(got[0], got[1])
                    with opened(page_of(code(n)), size) as page:
                        self.assertEqual(page.evaluate("() => [document.querySelector('.padside.right').className, ...[...document.querySelectorAll('#touch .act')].map(b => b.offsetWidth)]"), ['padside right'] + [60] * n)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePress(unittest.TestCase):
    def test_the_keys_c_and_v_hold_the_third_and_fourth_buttons(self):
        with opened(page_of(code(4))) as page:
            for key in ('KeyC', 'KeyV'):
                page.keyboard.down(key)
                page.wait_for_timeout(200)
                page.keyboard.up(key)
            self.assertEqual(sorted(page.evaluate('() => window.__held')), ['action3', 'action4'])

    def test_c_and_v_stay_the_browsers_with_a_modifier_and_on_a_page_without_those_buttons(self):
        watch = "() => { window.__eaten = []; window.addEventListener('keydown', e => window.__eaten.push([e.code, e.ctrlKey, e.defaultPrevented])); }"
        for n, ctrl, eaten in ((4, False, True), (4, True, False), (2, False, False)):
            for buttons in (True,) if n == 4 else (True, False):
                with self.subTest(n=n, ctrl=ctrl, buttons=buttons), opened(page_of(code(n), buttons=buttons)) as page:
                    page.evaluate(watch)
                    if ctrl:
                        page.keyboard.down('Control')
                    for key in ('KeyC', 'KeyV', 'KeyL', 'Semicolon'):
                        page.keyboard.press(key)
                    got = page.evaluate("() => window.__eaten.filter(x => !x[0].startsWith('Control'))")
                    self.assertEqual([x[2] for x in got], [eaten] * 4, got)

    def test_the_probe_reads_what_each_finger_asked_of_the_player(self):
        for n, want in ((3, ['punch', 'kick', 'jump']), (4, ['punch', 'kick', 'jump', 'special'])):
            with self.subTest(n):
                got = P.probe_html(page_of(code(n)))
                self.assertTrue(got['ok'], got['findings'])
                presses = BT.presses(got['measures'])
                self.assertEqual([b['button'] for b in presses['buttons']], list(BT.NAMES[:n]))
                self.assertEqual([sorted(BT._words_of(b['asked'], set())) for b in presses['buttons']], [[w] for w in want])
                self.assertEqual(BT.findings(got['measures'], code(n), {'count': n, 'kinds': []}), [])

    def test_two_buttons_with_one_motion_are_found(self):
        source = code(2, "if (input.pressed('action') || input.pressed('action2')) a.act('punch');")
        got = P.probe_html(page_of(source))
        self.assertEqual([f['kind'] for f in BT.findings(got['measures'], source, {'count': 3, 'kinds': []})], ['button_count', 'buttons_same_motion'])

    def test_without_the_mark_nothing_more_is_played(self):
        got = P.probe_html(page_of(code(2), buttons=False))
        self.assertIsNone(BT.presses(got['measures']))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class NoStrikeForAnother(unittest.TestCase):
    """A hero with the video of a punch (strike-a) and none of a kick."""

    def shown(self, buttons):
        from tests.test_game_free_motion_browser import IDLE, SPRITE, WALK, entry, still, strip
        art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'motions': {'hero': {'strike-a': entry('strike-a', 4, False)}}}
        files = {SPRITE: still(IDLE), 'assets/148ai-motion-hero-strike-a.webp': strip(WALK)}
        with tempfile.TemporaryDirectory() as d, served(d), sync_playwright() as p:
            (Path(d) / 'index.html').write_text(page_of(code(2), buttons=buttons, art=art), encoding='utf-8')
            for name, data in files.items():
                (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / name).write_bytes(data)
            browser = P._launch(p)
            try:
                page = browser.new_page(viewport={'width': 1200, 'height': 700})
                page.goto(f'http://127.0.0.1:{served.port}/index.html')
                page.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
                page.evaluate('() => window.__studio.start()')
                page.wait_for_timeout(400)
                page.keyboard.down('KeyX')
                page.wait_for_timeout(120)
                page.keyboard.up('KeyX')
                return page.evaluate('() => window.__pose')
            finally:
                browser.close()

    def measured(self, first, second, videos, sport=False):
        """The findings of a real play of two buttons, a hero with the videos named."""
        from tests.test_game_free_motion_browser import IDLE, SPRITE, WALK, entry, still, strip
        body = f"if (input.pressed('action')) a.act('{first}'); if (input.pressed('action2')) a.act('{second}');"
        source = code(2, body)
        if sport:
            source = source.replace("{ x: 200, y: 300 }", "{ x: 200, y: 300, sport: true }")
        art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'motions': {'hero': {m: entry(m, 4, False) for m in videos}}}
        files = {SPRITE: still(IDLE), **{f'assets/148ai-motion-hero-{m}.webp': strip(WALK) for m in videos}}
        with tempfile.TemporaryDirectory() as d, served(d), sync_playwright() as p:
            (Path(d) / 'index.html').write_text(page_of(source, art=art), encoding='utf-8')
            for name, data in files.items():
                (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / name).write_bytes(data)
            browser = P._launch(p)
            try:
                page = browser.new_page(viewport={'width': 1200, 'height': 700})
                page.goto(f'http://127.0.0.1:{served.port}/index.html')
                page.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
                rows = []
                for button, key in (('action', 'KeyZ'), ('action2', 'KeyX')):
                    page.evaluate('() => window.__studio.start()')
                    page.wait_for_timeout(400)
                    page.keyboard.down(key)
                    page.wait_for_timeout(150)
                    page.keyboard.up(key)
                    page.wait_for_timeout(100)
                    rows.append({'button': button, 'asked': page.evaluate('() => window.__studio.motionsAsked()')})
            finally:
                browser.close()
        return [f['kind'] for f in BT.findings({'computer': {'button_actions': {'idle': [], 'buttons': rows}}}, source, None)]

    def test_two_buttons_that_play_one_clip_are_found_in_the_page(self):
        for first, second, videos, sport, want in (('punch', 'attack', ['strike-a'], False, ['buttons_same_motion']), ('kick', 'throw', ['strike-b'], False, ['buttons_same_motion']),
                                                   ('punch', 'kick', ['strike-a'], True, [])):          # a ball game: a shared motion is never a finding
            with self.subTest((first, second, sport)):
                self.assertEqual(self.measured(first, second, videos, sport), want)

    def test_an_attack_with_no_punch_clip_is_not_the_kick(self):
        self.assertEqual(self.measured('attack', 'kick', ['strike-b']), [])

    def test_a_kick_without_its_clip_does_not_punch(self):
        self.assertEqual(self.shown(False), 'strike-a', 'a game of before plays what it played')
        self.assertEqual(self.shown(True), 'idle')


if __name__ == '__main__':
    unittest.main()
