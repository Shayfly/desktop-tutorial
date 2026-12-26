"""Turning the phone and fast taps, in a real Chromium (omni_prod/game_free/studio.js, assemble.py). Browser-only.

The owner's fighting game (2026-12-21, iPhone, Safari): after a turn the fighters were small, in a corner, off the ground; and fast taps on the buttons zoomed the page so the game could not go on.
 1. a play that is running keeps the world it began in when the screen turns: what the game stored stays where it was, in proportion (the world is drawn whole, centred);
 2. a game that defines relayout(g, prev) gets it once per change, with the old size, and the world takes the new one;
 3. a new play (start, again) lays out for the screen as it is;
 4. the page refuses the iOS gesture events, a double click and a second finger moving; the viewport meta forbids scaling;
 5. g.ofPlay(frac) is a share of the declared playing area.
Not tested, and not testable here: Safari on an iPhone. The zoom is only proven by the owner's own build.
Mutations: tests/negative_controls/game_free_rotate_zoom.json (browser)."""
from __future__ import annotations

import contextlib
import unittest
from pathlib import Path
from unittest import mock

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

PHONE, SIDEWAYS = (390, 844), (844, 390)


def game(extra=''):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'a' }] }, " + extra +
            " init: function (g) { g.state.f = { x: g.W * 0.3, y: g.H * 0.8 }; g.state.W0 = g.W; g.state.H0 = g.H; g.track(g.state.f); }, "
            "update: function (g) { g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom }; }, "
            "draw: function (g, c) { c.fillStyle = '#123'; c.fillRect(0, 0, g.W, g.H); c.fillStyle = '#fc4'; c.fillRect(g.state.f.x - 20, g.state.f.y - 60, 40, 60); } });")


@contextlib.contextmanager
def opened(code, size=PHONE, touch=True):
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            page = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=touch, is_mobile=touch, device_scale_factor=1).new_page()
            with mock.patch.object(assemble, 'check_code', lambda c: []):
                page.set_content(assemble.build_page(code, title='t', lang='en'))
            page.wait_for_function('() => window.__studio')
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(300)
            yield page
        finally:
            browser.close()


def turn(page, size):
    page.set_viewport_size({'width': size[0], 'height': size[1]})
    page.evaluate("() => { window.dispatchEvent(new Event('orientationchange')); }")
    page.wait_for_timeout(700)


def world(page):
    return page.evaluate('() => window.__studio.world()')


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TurningThePhone(unittest.TestCase):
    """LANDSCAPE ONLY (the owner 2026-12-24): no screen gets a portrait world. A phone held upright is turned; a tall window that is not turned shows the wide world fitted and centred."""

    def test_a_phone_held_upright_plays_a_wide_world_turned_and_turning_it_changes_nothing(self):
        with opened(game()) as page:
            w0 = world(page)
            self.assertGreater(w0['W'], w0['H'])
            self.assertEqual(page.evaluate("() => document.body.style.transform"), 'rotate(90deg)')
            box = page.evaluate("() => { const r = document.getElementById('game').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
            self.assertEqual([round(v) for v in box], [0, 0, 390, 844], 'the turned canvas fills the upright screen')
            turn(page, SIDEWAYS)
            w1 = world(page)
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'playing', 'no notice: nothing changed for the game')
            self.assertEqual(page.evaluate("() => document.body.style.transform"), '')
            self.assertEqual((w1['W'], w1['H'], w1['s']), (w0['W'], w0['H'], w0['s']))
            turn(page, PHONE)
            self.assertEqual(world(page), w0)

    def test_init_behind_the_start_screen_sees_the_layout_of_the_play_on_an_upright_phone(self):
        code = game().replace("init: function (g) {", "init: function (g) { window.__first = window.__first || [g.H - g.safe.top - g.safe.bottom, g.W]; new Array(Math.floor((g.H - g.safe.top - g.safe.bottom) / 60));", 1)
        with sync_playwright() as p:
            browser = P._launch(p)
            try:
                page = browser.new_context(viewport={'width': PHONE[0], 'height': PHONE[1]}, has_touch=True, is_mobile=True).new_page()
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
                with mock.patch.object(assemble, 'check_code', lambda c: []):
                    page.set_content(assemble.build_page(code, title='t', lang='en'))
                page.wait_for_function('() => window.__studio')
                page.wait_for_timeout(200)
                between, width = page.evaluate('() => window.__first')
                self.assertEqual(errors, [])
                self.assertGreater(between, 120, 'there is room between the HUD and the controls')
                self.assertEqual(width, round(600 * PHONE[1] / PHONE[0]), 'the start screen is turned too: the world is as wide as the phone is long')
                page.evaluate('() => window.__studio.start()')
                self.assertEqual(page.evaluate('() => window.__studio.stats().W'), width, 'and it is the width of the play')
            finally:
                browser.close()

    def test_a_touch_lands_where_it_is_seen_on_the_turned_page(self):
        code = game().replace("update: function (g) { ", "update: function (g) { if (g.input.pointer.down) { g.state.f.x = g.input.pointer.x; g.state.f.y = g.input.pointer.y; } ")
        with opened(code) as page:
            w = world(page)
            # three quarters along the world and 0.4 down it, as the upright screen shows it turned: x runs down the screen, y from its right edge
            lx, ly = w['vox'] + 0.75 * w['W'] * w['s'], w['voy'] + 0.4 * w['H'] * w['s']
            page.mouse.move(390 - ly, lx)
            page.mouse.down()
            page.wait_for_timeout(300)
            f = page.evaluate('() => window.__studio.declared().tracked[0]')
            page.mouse.up()
            self.assertAlmostEqual(f['x'] / w['W'], 0.75, places=2)
            self.assertAlmostEqual(f['y'] / w['H'], 0.4, places=2)

    def test_a_laptop_with_a_touch_screen_is_not_turned_in_a_tall_window(self):
        with sync_playwright() as p:
            browser = P._launch(p)
            try:
                page = browser.new_context(viewport={'width': 900, 'height': 1000}).new_page()
                page.add_init_script("Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 10 }); window.ontouchstart = null;")
                page.goto('about:blank')          # an init script runs on a navigation, not on set_content
                with mock.patch.object(assemble, 'check_code', lambda c: []):
                    page.set_content(assemble.build_page(game(), title='t', lang='en'))
                page.wait_for_function('() => window.__studio')
                self.assertEqual(page.evaluate("() => [navigator.maxTouchPoints > 0, matchMedia('(pointer: coarse)').matches]"), [True, False])
                self.assertEqual(page.evaluate("() => document.body.style.transform"), '')
            finally:
                browser.close()

    def test_a_tall_window_without_touch_shows_the_wide_world_fitted_and_centred(self):
        """Never a tall world (the owner: games are built and drawn for landscape only): the workspace's phone preview on a computer is such a window."""
        with opened(game(), touch=False) as page:
            w = world(page)
            self.assertEqual((w['H'], w['W']), (600, round(600 * 16 / 9)), 'the whole 16:9 world, not a longer and smaller strip')
            self.assertAlmostEqual(w['s'], 390 / w['W'], places=4)
            self.assertAlmostEqual(w['vox'], 0, delta=1)
            self.assertAlmostEqual(w['voy'], (844 - 600 * w['s']) / 2, delta=1)
            self.assertEqual(page.evaluate("() => document.body.style.transform"), '')

    def test_turning_a_window_without_touch_never_stops_the_play_or_changes_the_world(self):
        with opened(game(), touch=False) as page:
            w0 = world(page)
            turn(page, SIDEWAYS)
            w1 = world(page)
            self.assertEqual(self._status(page), 'playing')
            self.assertEqual((w1['W'], w1['H']), (w0['W'], w0['H']))
            self.assertTrue(page.evaluate("() => document.getElementById('screen').hidden"))

    def _nothing_is_cut(self, page, say):
        got = page.evaluate("""() => { const w = window.__studio.world(), rot = document.body.style.transform !== '', vw = innerWidth, vh = innerHeight;
          const r = document.getElementById('game').getBoundingClientRect();
          const cut = [].slice.call(document.querySelectorAll('button')).filter(b => b.offsetParent !== null && !b.closest('[hidden]')).map(b => [b.id || b.className, b.getBoundingClientRect()])
            .filter(([n, q]) => q.width > 0 && (q.left < -1 || q.top < -1 || q.right > vw + 1 || q.bottom > vh + 1)).map(([n]) => n);
          return { w, cw: rot ? vh : vw, ch: rot ? vw : vh, canvas: [r.left, r.top, r.width, r.height], vw, vh, cut }; }""")
        w = got['w']
        self.assertGreater(w['W'], w['H'], (say, 'a wide world'))
        self.assertGreaterEqual(w['vox'], -0.5, say)
        self.assertGreaterEqual(w['voy'], -0.5, say)
        self.assertLessEqual(w['vox'] + w['W'] * w['s'], got['cw'] + 0.5, (say, 'the whole world is inside the screen'))
        self.assertLessEqual(w['voy'] + w['H'] * w['s'], got['ch'] + 0.5, (say, 'the whole world is inside the screen'))
        self.assertEqual([round(v) for v in got['canvas']], [0, 0, got['vw'], got['vh']], say)
        self.assertEqual(got['cut'], [], (say, 'no button is cut'))

    def test_a_play_in_a_page_that_goes_to_the_background_waits_paused(self):
        with opened(game()) as page:
            page.evaluate("() => { Object.defineProperty(document, 'hidden', { get: function () { return true; }, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }")
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'paused', 'nobody sees it: it does not run on')
            page.evaluate("() => { delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); }")
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'paused', 'and it waits for the player')

    def test_turning_a_page_in_the_background_does_not_run_the_play_unseen_and_the_score_stays(self):
        code = game().replace("update: function (g) { ", "update: function (g) { if (!g.state.paid) { g.state.paid = true; g.addScore(7); } ")
        with opened(code) as page:
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate('() => window.__studio.stats().score'), 7)
            page.evaluate("() => { Object.defineProperty(document, 'hidden', { get: function () { return true; }, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }")
            for size in (SIDEWAYS, PHONE):
                turn(page, size)
                self.assertEqual(page.evaluate('() => window.__studio.status()'), 'paused', size)
                self.assertFalse(page.evaluate("() => document.getElementById('screen').hidden"), size)
                self.assertEqual(page.evaluate('() => window.__studio.stats().score'), 7, (size, 'a turn keeps the score'))

    def test_the_floor_of_a_stage_meets_the_buttons_and_nobody_stands_behind_them(self):
        code = game().replace("move: 'lr'", "move: 'dpad'").replace("c.fillStyle = '#fc4';", "Studio.art.backdrop(c, g, g.stage(0)); c.fillStyle = '#fc4';")
        read = """() => { const g = window.__probeG, w = window.__studio.world(), rot = document.body.style.transform !== '';
          const top = Math.min(...[...document.querySelectorAll('#touch .tb')].map(e => e.getBoundingClientRect()).filter(b => b.width).map(b => ((rot ? innerWidth - b.right : b.top) - w.voy) / w.s));
          return { feet: g.groundY(0, 0, 7), top: top, ground: g.ground, line: g.H - g.safe.bottom, lift: g.stageLift(g.stage(0)), H: g.H }; }"""
        for size in ((360, 640), (640, 360), (390, 664), (390, 844)):
            with self.subTest(size=size), with_stage(DECLARED_BAND, size, code) as page:
                r = page.evaluate(read)
                self.assertLessEqual(r['feet'], r['top'] + 0.5, 'the far edge of the floor is not below the top of the buttons')
                self.assertAlmostEqual(r['ground'], r['line'], places=3)
                self.assertGreater(r['lift'], 0)
                page.wait_for_timeout(200)
                under = page.evaluate("() => { const c = document.getElementById('game'), d = c.getContext('2d').getImageData(c.width >> 1, c.height >> 1, 1, 1).data; return [d[0], d[1], d[2]]; }")
                self.assertNotEqual(under, [17, 34, 51])
                bare = page.evaluate("""() => { const g = window.__probeG, c = document.createElement('canvas'); c.width = g.W; c.height = g.H; const x = c.getContext('2d');
                  Studio.art.backdrop(x, { H: g.H, W: g.W, cam: g.cam, stageRaise: g.stageRaise }, g.stage(0)); return x.getImageData(g.W >> 1, g.H - 2, 1, 1).data[3]; }""")
                self.assertEqual(bare, 255, 'the picture that went up leaves no gap under it')
        with self.subTest('a mouse'), with_stage(DECLARED_BAND, (1280, 800), code, touch=False) as page:
            self.assertEqual(page.evaluate('() => window.__probeG.stageLift(window.__probeG.stage(0))'), 0)
        own = code.replace('Studio.art.backdrop(c, g, g.stage(0));', 'Studio.art.backdrop(c, g, g.stage(0)); if (g.stage(0)) c.drawImage(g.stage(0), 0, 0, g.W, g.H);')
        with self.subTest('a game that draws its stage itself'), with_stage(DECLARED_BAND, (390, 664), own) as page:
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate('() => window.__probeG.stageLift(window.__probeG.stage(0))'), 0)
        with self.subTest('its own ground line'), with_stage(DECLARED_BAND, (390, 664), code.replace("init: function (g) { ", "init: function (g) { g.ground = 123; ")) as page:
            self.assertEqual(page.evaluate('() => window.__probeG.ground'), 123)

    def test_a_stage_painted_without_the_kit_is_not_raised_under_the_ground_line(self):
        base = game().replace("move: 'lr'", "move: 'dpad'")
        forms = {'a pattern': "if (g.stage(0)) { c.fillStyle = c.createPattern(g.stage(0), 'repeat'); c.fillRect(0, 0, g.W, g.H); } ",
                 'a copy on another canvas': "if (g.stage(0)) { const o = document.createElement('canvas'); o.width = g.W; o.height = g.H; o.getContext('2d').drawImage(g.stage(0), 0, 0, g.W, g.H); c.drawImage(o, 0, 0); } ",
                 'backdrop with an object of its own': "Studio.art.backdrop(c, { W: g.W, H: g.H, cam: g.cam }, g.stage(0)); "}
        for name, paint in forms.items():
            with self.subTest(name), with_stage(DECLARED_BAND, (390, 664), base.replace("c.fillStyle = '#fc4';", paint + "c.fillStyle = '#fc4';")) as page:
                page.wait_for_timeout(300)
                r = page.evaluate("() => { const g = window.__probeG; return { lift: g.stageLift(g.stage(0)), far: g.groundY(0, 0, 7), want: g.H * (1 - (1 - 0.67) * Math.max(g.H / 100, g.W / 200) * 100 / g.H) }; }")
                self.assertEqual(r['lift'], 0)
                self.assertAlmostEqual(r['far'], r['want'], places=3, msg='the line is where the picture is drawn')

    def test_a_character_put_on_the_line_in_every_update_is_on_it_after_a_turn_and_one_put_there_once_is_not(self):
        """The line is live: it moves with the screen. A game that stores it once keeps the old number (the limit, said to the model: call it every update)."""
        code = game().replace("move: 'lr'", "move: 'dpad'").replace("c.fillStyle = '#fc4';", "Studio.art.backdrop(c, g, g.stage(0)); c.fillStyle = '#fc4';")
        code = code.replace("update: function (g) { ", "update: function (g) { if (g.stage(0)) { g.state.f.y = g.groundY(0, 0, 7); if (g.time > 0.3 && g.state.once === undefined) g.state.once = g.state.f.y; } ")
        read = "() => { const g = window.__probeG; return { live: g.state.f.y, once: g.state.once, far: g.groundY(0, 0, 7) }; }"
        with with_stage(DECLARED_BAND, (390, 664), code) as page:
            page.wait_for_timeout(700)
            turn(page, (932, 430))                  # sideways and taller (the browser's bars went away): the buttons take less of the world
            page.wait_for_timeout(300)
            r = page.evaluate(read)
            self.assertAlmostEqual(r['live'], r['far'], places=3)
            self.assertGreater(abs(r['once'] - r['far']), 5, 'a stored number does not follow')

    def test_a_rival_put_on_the_line_in_every_update_stands_on_it_across_a_turn(self):
        """An actor keeps the y it was last given (the kit's fighters and Studio.foes, where it exists, only walk him along it), so the game gives him the line in every update."""
        code = game().replace("move: 'lr'", "move: 'dpad'").replace("c.fillStyle = '#fc4';", "Studio.art.backdrop(c, g, g.stage(0)); c.fillStyle = '#fc4';")
        code = code.replace("g.track(g.state.f); }", "const more = Studio.foes ? { tall: 150 } : {}; g.state.hero = Studio.actor(g, 'hero', Object.assign({ x: 300, y: 300 }, more)); g.state.foe = Studio.actor(g, 'foe', Object.assign({ x: 600, y: 300, face: -1 }, more)); "
                            "g.state.gang = Studio.foes ? Studio.foes(g, {}) : null; g.track(g.state.f); }")
        code = code.replace("update: function (g) { ", "update: function (g, dt) { const S = g.state; if (g.stage(0)) S.hero.y = S.foe.y = g.groundY(0, 0, 300); if (S.gang) S.gang.step(dt, [S.foe], S.hero); S.hero.update(dt); S.foe.update(dt); ")
        read = "() => { const g = window.__probeG; return { hero: g.state.hero.y, foe: g.state.foe.y, far: g.groundY(0, 0, 7) }; }"
        with with_stage(DECLARED_BAND, (390, 664), code) as page:
            page.wait_for_timeout(700)
            before = page.evaluate(read)
            turn(page, (932, 430))
            page.wait_for_timeout(300)
            after = page.evaluate(read)
            self.assertGreater(abs(after['far'] - before['far']), 5, 'the line moved: the test is not vacuous')
            for r in (before, after):
                self.assertAlmostEqual(r['hero'], r['far'], places=3)
                self.assertAlmostEqual(r['foe'], r['far'], places=3)

    def test_the_hero_samples_bursts_and_numbers_come_where_the_hero_is_drawn(self):
        """The level is drawn lower (on the ground line) and moved by the sample's own camera; the kit's bursts and numbers are in screen units."""
        code = "(function () { const G = Studio.game; Studio.game = function (d) { const init = d.init; d.init = function (g) { init(g); window.__probeG = g; const b = g.burst; g.burst = function (x, y, o) { window.__burst = [x, y]; return b.apply(g, arguments); }; }; return G.call(Studio, d); }; })();\n" + (Path(assemble.__file__).parent / 'samples' / 'hero.js').read_text(encoding='utf-8')
        with with_stage(DECLARED_BAND, (750, 342), code) as page:
            page.wait_for_timeout(400)
            page.evaluate("() => { const s = window.__probeG.state; s.p.x = 1400; s.p.y = 11 * 40 - 4; s.p.vy = 0; }")
            page.wait_for_timeout(1500)
            page.evaluate("() => { window.__burst = null; const g = window.__probeG, s = g.state; const p = s.p; s.coins.push({ x: p.x + p.w / 2, y: p.y + p.h / 2 }); }")
            page.wait_for_function('() => window.__burst')
            r = page.evaluate("() => { const g = window.__probeG, s = g.state; return { burst: window.__burst, hero: [s.p.x + s.p.w / 2 - s.cam, s.p.y + s.p.h / 2 + Math.min(g.H - 15 * 40, g.ground - 13 * 40)], cam: s.cam, W: g.W }; }")
            self.assertGreater(r['cam'], 100, 'the camera moved: the test is not vacuous')
            self.assertAlmostEqual(r['burst'][0], r['hero'][0], delta=30)
            self.assertAlmostEqual(r['burst'][1], r['hero'][1], delta=30)

    def test_the_hero_sample_stands_above_the_buttons(self):
        code = (Path(assemble.__file__).parent / 'samples' / 'hero.js').read_text(encoding='utf-8')
        self.assertIn('g.track(s.p);', code)
        code = code.replace('g.track(s.p);', 'g.track(s.p); window.__probeG = g;')
        code = "(function () { const b = Studio.art.block; Studio.art.block = function (c, x, y, s, k) { if (typeof k !== 'string') window.__badKind = k; return b.apply(this, arguments); }; })();\n" + code
        code = "(function () { const t = CanvasRenderingContext2D.prototype.translate; CanvasRenderingContext2D.prototype.translate = function (x, y) { if (x === 0 && y < 0) window.__oy = y; return t.apply(this, arguments); }; })();\n" + code
        with with_stage(GROUND_ART, (390, 664), code) as page:
            page.wait_for_timeout(600)
            r = page.evaluate("""() => { const g = window.__probeG, w = window.__studio.world(), p = g.state.p;
              const top = Math.min(...[...document.querySelectorAll('#touch .tb')].map(e => e.getBoundingClientRect()).filter(b => b.width).map(b => (innerWidth - b.right - w.voy) / w.s));
              return { feet: window.__oy + p.y + p.h, top: top }; }""")
            self.assertLessEqual(r['feet'], r['top'] + 1)
            self.assertIsNone(page.evaluate('() => window.__badKind || null'), 'every block is given its kind where a kind goes')

    def test_a_long_header_on_a_small_turned_phone_never_lies_over_the_play(self):
        lines = ''.join(f"g.hud.line('{k}', 'a line of the game that is long, forty.'); " for k in 'abcd')
        code = game('lives: 3, timeLimit: 90, ').replace("update: function (g) { ", "update: function (g) { " + lines + "g.goal(0.5, 'to the finish'); ")
        code = code.replace("controls: { move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'a' }] }", "controls: { move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'a' }, { name: 'action2', label: 'B', aria: 'b' }] }")
        for size in ((320, 568), (360, 640), (375, 667)):
            with self.subTest(size=size), opened(code, size) as page:
                page.wait_for_timeout(600)
                w, st = world(page), page.evaluate('() => window.__studio.stats()')
                self.assertLessEqual(st['hud']['box']['y'] + st['hud']['box']['h'], w['voy'] + st['safe']['top'] * w['s'] + 1, 'the header stays in its band')
                self.assertGreaterEqual(w['H'] - st['safe']['top'] - st['safe']['bottom'], 120)
                self.assertEqual(st['hud']['box']['rows'], 1)
                self.assertIn('\u2665\u2665\u2665', st['hud']['rendered'][0], 'the lives are still read')
                self.assertRegex(st['hud']['rendered'][0], r'^\W*Score 0\b.*Time \d+.*\u2665', 'the score, then the time, then the hearts')
        with self.subTest('thirty lives'), opened(code.replace('lives: 3,', 'lives: 30,'), (320, 568)) as page:
            page.wait_for_timeout(600)
            self.assertRegex(page.evaluate('() => window.__studio.stats().hud.rendered[0]'), r'Score 0\b.*Time \d+', 'the hearts are cut, never the score or the time')

    def test_no_screen_needs_a_fit_button_the_whole_game_is_seen_on_every_shape(self):
        """"Fit to screen" began a play again in the screen's shape. With a world that is always wide nothing is ever cut, on a screen met at the start or changed in a play."""
        for touch, sizes in ((False, ((450, 974), (500, 1400), (974, 450), (450, 974))), (True, ((820, 1180), (1180, 820), (820, 1180))),
                             (True, (PHONE, (390, 420), (420, 390), SIDEWAYS, PHONE)), (True, ((390, 380), (320, 700)))):
            with self.subTest(touch=touch, sizes=sizes), opened(game(), sizes[0], touch=touch) as page:
                for size in sizes:
                    turn(page, size)
                    self._nothing_is_cut(page, size)
                    self.assertEqual(self._status(page), 'playing', size)

    def test_a_stick_on_the_left_and_a_button_on_the_right_answer_a_finger_on_a_phone_held_both_ways(self):
        code = game().replace("controls: { move: 'lr',", "controls: { move: 'stick',").replace("g.track(g.state.f); }", "g.track(g.state.f); window.__probeG = g; }")
        for size in (PHONE, SIDEWAYS):
            with self.subTest(size=size), sync_playwright() as p:
                browser = P._launch(p)
                try:
                    context = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True)
                    page = context.new_page()
                    with mock.patch.object(assemble, 'check_code', lambda c: []):
                        page.set_content(assemble.build_page(code, title='t', lang='en'))
                    page.wait_for_function('() => window.__studio')
                    finger = context.new_cdp_session(page)
                    def touch(kind, at=None):
                        finger.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [] if at is None else [{'x': at[0], 'y': at[1]}]})
                        page.wait_for_timeout(200)
                    centre = lambda sel: page.evaluate("s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }", sel)
                    turned = size == PHONE
                    local = lambda q: (q[1], size[0] - q[0]) if turned else (q[0], q[1])          # the page's own coordinates of a point of the screen
                    width = max(size)
                    page.touchscreen.tap(*centre('#screen-btn'))
                    page.wait_for_timeout(500)
                    self.assertEqual(self._status(page), 'playing', 'the start screen answers a finger')
                    stick, action = centre('.stick'), centre('#touch .padside.right .tb')
                    self.assertLess(local(stick)[0], width / 2, 'the stick is on the left of the game')
                    self.assertGreater(local(action)[0], width / 2, 'the button is on the right of the game')
                    touch('touchStart', action)
                    self.assertTrue(page.evaluate('() => window.__probeG.input.action'))
                    touch('touchEnd')
                    for name, (dx, dy) in (('right', (60, 0)), ('left', (-60, 0)), ('up', (0, -60))):
                        to = (stick[0] - dy, stick[1] + dx) if turned else (stick[0] + dx, stick[1] + dy)          # a drag in the game's direction, as the screen shows it
                        touch('touchStart', stick)
                        touch('touchMove', to)
                        got = page.evaluate('() => { const i = window.__probeG.input; return ["left", "right", "up", "down"].filter(k => i[k]); }')
                        self.assertEqual(got, [name], (size, name))
                        touch('touchEnd')
                finally:
                    browser.close()

    def test_a_pause_the_player_chose_stays_a_pause_however_the_screen_turns(self):
        with opened(game()) as page:          # a phone, so the turned page is really turned
            page.click('#pausebtn')
            for size in (SIDEWAYS, PHONE):
                turn(page, size)
                self.assertEqual(self._status(page), 'paused', size)
                self.assertFalse(page.evaluate("() => document.getElementById('screen').hidden"), size)
            page.click('#screen-btn')
            self.assertEqual(self._status(page), 'playing')

    def test_the_end_screen_stays_when_the_screen_turns(self):
        code = game().replace("update: function (g) {", "update: function (g) { g.state.n = (g.state.n || 0) + 1; if (g.state.n > 90) g.lose();")
        with opened(code) as page:
            page.evaluate('() => window.__studio.advance(100)')
            page.wait_for_timeout(700)
            turn(page, SIDEWAYS)
            self.assertEqual(self._status(page), 'lost')
            self.assertFalse(page.evaluate("() => document.getElementById('screen').hidden"))

    def test_room_for_the_buttons_is_kept_only_where_they_lie_over_the_world(self):
        for size, over in (((450, 974), False), ((974, 450), True)):
            with self.subTest(size=size), opened(game(), size, touch=False) as page:
                w, st = world(page), page.evaluate('() => window.__studio.stats()')
                buttons = page.evaluate("() => Math.max(...['mute', 'pausebtn'].map(id => document.getElementById(id).getBoundingClientRect().bottom))")
                hud = st['hud']['box']['y'] + st['hud']['box']['h'] - w['voy']          # the score's own lines, inside the world
                reserve = st['safe']['top'] * w['s']
                if over:
                    self.assertGreaterEqual(w['voy'] + reserve + 0.5, buttons, 'the buttons lie over the world: their room stays')
                else:
                    self.assertLessEqual(buttons, w['voy'], 'the buttons sit in the bar above the world')
                    self.assertLessEqual(reserve, hud * 1.2, 'nothing is kept for them: only the score')
                    self.assertGreaterEqual(reserve + 0.5, hud)

    def test_two_buttons_beside_a_cross_stay_on_a_small_split_screen(self):
        code = game().replace("controls: { move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'a' }] }", "controls: { move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'a' }, { name: 'action2', label: 'B', aria: 'b' }] }")
        for size in ((390, 400), (390, 440), PHONE):
            with self.subTest(size=size), opened(code, size) as page:
                self._nothing_is_cut(page, size)

    def test_a_hud_at_its_limit_never_takes_the_room_under_the_floor(self):
        lines = ''.join(f"g.hud.line('{k}', 'a line of the game that is long, forty.'); " for k in 'abcd')
        code = game('lives: 3, timeLimit: 90, ').replace("update: function (g) { ", "update: function (g) { " + lines + "g.goal(0.5, 'to the finish'); "
                                                        "window.__room = Math.min(window.__room === undefined ? 1e9 : window.__room, g.H - g.safe.top - g.safe.bottom); new Array(Math.floor((g.H - g.safe.top - g.safe.bottom) / 60)); ")
        for size, touch in ((PHONE, False), ((390, 400), True)):
            with self.subTest(size=size, touch=touch), opened(code, size, touch=touch) as page:
                page.wait_for_timeout(600)
                self.assertGreaterEqual(page.evaluate('() => window.__room'), 120)
                self.assertGreater(page.evaluate('() => window.__studio.stats().frames'), 10, 'the game goes on')

    def test_two_buttons_beside_two_arrows_stay_in_one_row_on_a_small_split_screen(self):
        code = game().replace("buttons: [{ name: 'action', label: 'A', aria: 'a' }] }", "buttons: [{ name: 'action', label: 'A', aria: 'a' }, { name: 'action2', label: 'B', aria: 'b' }] }")
        with opened(code, (390, 400)) as page:
            self._nothing_is_cut(page, (390, 400))
            lefts = page.evaluate("() => [...document.querySelectorAll('#touch .padside.right .tb')].map(b => b.getBoundingClientRect().left)")          # on the turned page a row runs down the screen: the same screen x
            self.assertEqual(len(lefts), 2)
            self.assertLess(abs(lefts[0] - lefts[1]), 20, 'side by side, not stacked')

    def test_the_room_for_the_controls_is_not_kept_twice_where_a_bar_lies_under_the_world(self):
        with opened(game(), (390, 400)) as page:          # a split screen: the turned world is letterboxed, the controls partly lie in the bar
            w, st = world(page), page.evaluate('() => window.__studio.stats()')
            top_of_controls = page.evaluate("() => Math.min(...[...document.querySelectorAll('#touch .tb')].map(b => 390 - b.getBoundingClientRect().right))")
            covered = w['voy'] + w['H'] * w['s'] - top_of_controls + 8
            bar = (390 - w['H'] * w['s']) / 2
            self.assertGreater(bar, 20)
            self.assertLessEqual(st['safe']['bottom'] * w['s'], max(124 - bar, covered, 0) + 1.5)
            self.assertGreaterEqual(st['safe']['bottom'] * w['s'] + 0.5, covered, 'what the controls cover stays reserved')

    def test_a_running_play_keeps_its_world_when_the_window_changes_shape(self):
        with opened(game(), (1200, 600), touch=False) as page:
            w0 = world(page)
            turn(page, (800, 600))
            w1 = world(page)
            self.assertEqual(self._status(page), 'playing')
            self.assertEqual((w1['W'], w1['H']), (w0['W'], w0['H']))
            self.assertAlmostEqual(w1['s'], 800 / w0['W'], places=4)
            f = page.evaluate('() => window.__studio.declared().tracked[0]')
            self.assertAlmostEqual(f['x'] / w1['W'], 0.3, places=2)
            self.assertAlmostEqual(f['y'] / w1['H'], 0.8, places=2)

    def _status(self, page):
        return page.evaluate('() => window.__studio.status()')

    def test_a_small_change_the_same_way_round_never_stops_a_play_on_a_phone_or_a_computer(self):
        for size, bigger in ((PHONE, (410, 864)), ((1000, 600), (1020, 620))):
            with self.subTest(size=size), opened(game(), size) as page:
                before = world(page)
                turn(page, bigger)
                self.assertEqual(self._status(page), 'playing')
                self.assertEqual((world(page)['W'], world(page)['H']), (before['W'], before['H']))
                self.assertTrue(page.evaluate("() => document.getElementById('screen').hidden"))

    def test_a_new_play_lays_out_for_the_screen_as_it_is(self):
        with opened(game(), (1200, 600), touch=False) as page:
            self.assertEqual(world(page)['W'], 1200)
            turn(page, (800, 600))
            self.assertEqual(world(page)['W'], 1200, 'the play that runs keeps its world')
            page.evaluate('() => window.__studio.start()')
            w = world(page)
            self.assertEqual((w['W'], w['H']), (800, 600))

    def test_relayout_is_called_once_with_the_old_size_and_the_world_takes_the_new_one(self):
        code = game("relayout: function (g, prev) { g.state.calls = (g.state.calls || 0) + 1; g.state.prev = prev; g.state.f.x = g.W * 0.3; g.state.f.y = g.H * 0.8; },")
        code = code.replace("g.track(g.state.f); }", "g.track(g.state.f); window.__probeG = g; }")
        with opened(code, (1200, 600), touch=False) as page:
            turn(page, (800, 600))
            r = page.evaluate('() => ({ calls: window.__probeG.state.calls, prev: window.__probeG.state.prev, W: window.__probeG.W, H: window.__probeG.H })')
            self.assertEqual(r['calls'], 1)
            self.assertEqual(r['prev']['H'], page.evaluate('() => window.__probeG.state.H0'))
            self.assertEqual((r['W'], r['H'], r['prev']['W']), (800, 600, 1200))

    def test_of_play_is_a_share_of_the_playing_area(self):
        code = game().replace("g.track(g.state.f); }", "g.track(g.state.f); window.__probeG = g; }")
        with opened(code) as page:
            page.evaluate('() => window.__studio.advance(2)')
            self.assertAlmostEqual(page.evaluate('() => window.__probeG.ofPlay(0.25)'), page.evaluate('() => window.__probeG.play.h * 0.25'), places=3)



    def test_the_line_follows_the_picture_upright_and_sideways(self):
        for size in (PHONE, SIDEWAYS):
            with self.subTest(size=size), with_stage(GROUND_ART, size) as page:
                for frac in (0, 0.5, 1):
                    r = page.evaluate(GROUND, [0, frac, 7])
                    self.assertAlmostEqual(r['got'], r['want'], places=3)
                    self.assertGreater(r['got'], 0)
                self.assertNotEqual(page.evaluate(GROUND, [0, 1, 7])['got'], 7)

    def test_after_a_new_play_in_another_shape_the_line_follows_it(self):
        with with_stage(GROUND_ART, (800, 600), touch=False) as page:
            before = page.evaluate(GROUND, [0, 1, 7])['got']
            turn(page, (1500, 600))          # wider than the picture: it is taller than the world, so where it is anchored shows
            page.evaluate('() => window.__studio.start()')
            r = page.evaluate(GROUND, [0, 1, 7])
            self.assertAlmostEqual(r['got'], r['want'], places=3)
            self.assertNotAlmostEqual(r['got'], before, places=1, msg='another shape of the world, another line')

    def test_the_far_edge_is_above_the_near_edge_and_a_frac_outside_the_band_is_held_on_it(self):
        with with_stage(GROUND_ART, PHONE) as page:
            far, near = page.evaluate(GROUND, [0, 0, 7])['got'], page.evaluate(GROUND, [0, 1, 7])['got']
            self.assertLess(far, near)
            self.assertAlmostEqual(page.evaluate(GROUND, [0, 5, 7])['got'], near, places=3)
            self.assertAlmostEqual(page.evaluate(GROUND, [0, -3, 7])['got'], far, places=3)

    def test_without_the_declaration_the_games_own_line_stands(self):
        for art in ({'stages': ['assets/148ai-stage-1.png']}, {'stages': ['assets/148ai-stage-1.png'], 'walk': [None]}):
            with with_stage(art, PHONE) as page:
                self.assertEqual(page.evaluate(GROUND, [0, 1, 7])['got'], 7)
                self.assertIsNone(page.evaluate(GROUND, [0, 1, None])['got'])

    def test_a_frac_that_is_not_a_number_or_a_stage_that_is_not_there_gives_the_fallback(self):
        with with_stage(GROUND_ART, PHONE) as page:
            self.assertEqual(page.evaluate("() => window.__probeG.groundY(0, 'x', 7)"), 7)
            self.assertEqual(page.evaluate("() => window.__probeG.groundY(0, NaN, 7)"), 7)
            self.assertEqual(page.evaluate("() => window.__probeG.groundY(3, 1, 7)"), 7)

    def test_every_stage_has_its_own_band(self):
        art = {'stages': ['assets/148ai-stage-1.png', 'assets/148ai-stage-2.png'], 'walk': [{'walk_top': 0.5, 'walk_bottom': 0.9}, {'walk_top': 0.2, 'walk_bottom': 0.4}]}
        with with_stage(art, PHONE) as page:
            r = page.evaluate("""() => { const g = window.__probeG, h = 100 * Math.max(g.H / 100, g.W / 200);
              return { a: g.groundY(0, 0, 7), b: g.groundY(1, 0, 7), wantA: g.H - h + h * 0.5, wantB: g.H - h + h * 0.2, b1: g.groundY(1, 1, 7), wantB1: g.H - h + h * 0.4 }; }""")
            self.assertAlmostEqual(r['a'], r['wantA'], places=3)
            self.assertAlmostEqual(r['b'], r['wantB'], places=3)
            self.assertAlmostEqual(r['b1'], r['wantB1'], places=3)

    def test_a_missing_frac_means_the_near_edge(self):
        with with_stage(GROUND_ART, PHONE) as page:
            self.assertAlmostEqual(page.evaluate("() => window.__probeG.groundY(0, undefined, 7)"), page.evaluate("() => window.__probeG.groundY(0, 1, 7)"), places=3)
            self.assertNotEqual(page.evaluate("() => window.__probeG.groundY(0, undefined, 7)"), page.evaluate("() => window.__probeG.groundY(0, 0, 7)"))

    def test_a_number_in_a_string_and_a_fallback_that_is_not_a_number_are_not_taken(self):
        with with_stage(GROUND_ART, PHONE) as page:
            self.assertEqual(page.evaluate("() => window.__probeG.groundY(0, '0.5', 7)"), 7)
            self.assertIsNone(page.evaluate("() => window.__probeG.groundY(3, 1, 'x')"))
            self.assertIsNone(page.evaluate("() => window.__probeG.groundY(3, 1)"))

    def test_the_kit_does_not_trust_a_band_the_page_was_not_built_with(self):
        with with_stage(GROUND_ART, PHONE) as page:
            for bad in ({'walk_top': 0.9, 'walk_bottom': 0.5}, {'walk_top': -1, 'walk_bottom': 0.5}, {'walk_top': 0.1, 'walk_bottom': 2}, {'walk_top': '0.1', 'walk_bottom': 0.5}):
                page.evaluate('(w) => { window.__art.walk[0] = w; }', bad)
                self.assertEqual(page.evaluate("() => window.__probeG.groundY(0, 1, 7)"), 7, bad)

    def test_the_formula_written_for_the_model_keeps_the_feet_on_the_floor_on_a_phone_held_sideways(self):
        from omni_prod.game_free import builder as B
        two = game().replace("move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'a' }]", "move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'a' }, { name: 'action2', label: 'B', aria: 'b' }]")
        script = "() => { const g = window.__probeG, i = 0, yourLine = 7; return { got: %s, far: g.groundY(0, 0, 7), near: g.groundY(0, 1, 7), line: g.H - g.safe.bottom, bottom: g.safe.bottom }; }" % B.GROUND_FORMULA
        for size in ((844, 390), (568, 320), (667, 375), (740, 360), PHONE, (800, 600), (1024, 768)):      # the last two: tablets, where the button line lies ON the floor
            with self.subTest(size=size), with_stage(DECLARED_BAND, size, two) as page:
                r = page.evaluate(script)
                self.assertGreater(r['bottom'], 0, 'the buttons are on the screen: the test is not vacuous')
                self.assertGreaterEqual(r['got'], r['far'] - 1e-6, 'never above the floor')
                self.assertLessEqual(r['got'], r['near'] + 1e-6, 'never below the near edge')
                self.assertAlmostEqual(r['got'], max(r['far'], min(r['near'], r['line'])), places=3)
        kit = two.replace("c.fillStyle = '#fc4';", "Studio.art.backdrop(c, g, g.stage(0)); c.fillStyle = '#fc4';")
        with with_stage(DECLARED_BAND, (844, 390), kit) as page:                       # the buttons reach higher than the floor would here: the picture is raised to meet them
            page.wait_for_timeout(300)
            r = page.evaluate(script)
            self.assertAlmostEqual(r['line'], r['far'], places=3, msg='the floor meets the buttons')
            self.assertAlmostEqual(r['got'], r['far'], places=3)
        own = two.replace("c.fillStyle = '#fc4';", "if (g.stage(0)) c.drawImage(g.stage(0), 0, 0, g.W, g.H); c.fillStyle = '#fc4';")
        with with_stage(DECLARED_BAND, (844, 390), own) as page:                       # a game that draws its stage itself is not raised: there Math.min alone would float the feet, the max keeps them down
            page.wait_for_timeout(300)
            r = page.evaluate(script)
            self.assertLess(r['line'], r['far'], 'the button line is above the floor')
            self.assertAlmostEqual(r['got'], r['far'], places=3)

    def test_a_picture_that_has_not_loaded_gives_the_fallback_and_not_a_line_from_nothing(self):
        art = {'stages': ['assets/148ai-stage-1.png', 'assets/148ai-stage-2.png', 'assets/148ai-stage-3.png'], 'walk': [GROUND_ART['walk'][0]] * 3}
        with with_stage(art, PHONE) as page:                    # stage 3 is declared but its file is not served: it never loads
            self.assertIsNone(page.evaluate("() => window.__probeG.stage(2)"))
            self.assertEqual(page.evaluate("() => window.__probeG.groundY(2, 1, 7)"), 7)
            self.assertIsNotNone(page.evaluate("() => window.__probeG.groundY(0, 1, 7)"))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class NoZoom(unittest.TestCase):
    def test_the_page_refuses_gestures_double_clicks_and_two_fingers(self):
        with opened(game()) as page:
            r = page.evaluate("""() => { const out = {};
              ['gesturestart', 'gesturechange', 'gestureend', 'dblclick'].forEach(n => { const e = new Event(n, { cancelable: true, bubbles: true }); (document.getElementById('game')).dispatchEvent(e); out[n] = e.defaultPrevented; });
              const t = (i) => new Touch({ identifier: i, target: document.getElementById('game'), clientX: 50 + i * 40, clientY: 300 });
              const m2 = new TouchEvent('touchmove', { cancelable: true, bubbles: true, touches: [t(1), t(2)], targetTouches: [t(1), t(2)] }); document.getElementById('game').dispatchEvent(m2); out.twoFingers = m2.defaultPrevented;
              const m1 = new TouchEvent('touchmove', { cancelable: true, bubbles: true, touches: [t(1)], targetTouches: [t(1)] }); document.getElementById('game').dispatchEvent(m1); out.oneFinger = m1.defaultPrevented;
              return out; }""")
            for k in ('gesturestart', 'gesturechange', 'gestureend', 'dblclick', 'twoFingers'):
                self.assertTrue(r[k], k)
            self.assertFalse(r['oneFinger'], 'one finger dragging is the game')

    def test_a_second_touchend_within_350_ms_is_stopped_on_the_canvas_and_the_controls(self):
        with opened(game()) as page:
            pair = """(sel) => { const el = document.querySelector(sel), a = new Event('touchend', { cancelable: true, bubbles: true }), b = new Event('touchend', { cancelable: true, bubbles: true });
                el.dispatchEvent(a); el.dispatchEvent(b); return [a.defaultPrevented, b.defaultPrevented]; }"""
            r = []
            for sel in ('#game', '.tb'):
                r.append(page.evaluate(pair, sel))
                page.wait_for_timeout(450)
            for first, second in r:
                self.assertFalse(first)
                self.assertTrue(second)
            late = page.evaluate("""() => { const el = document.getElementById('game'), a = new Event('touchend', { cancelable: true, bubbles: true }); el.dispatchEvent(a); return a.defaultPrevented; }""")
            self.assertFalse(late, 'a tap after the pause is a tap')

    def test_a_zoomed_page_is_not_laid_out_from_its_zoomed_window_and_the_zoom_is_undone(self):
        with opened(game()) as page:
            page.evaluate("() => { window.__metas = []; new MutationObserver(() => window.__metas.push(document.querySelector('meta[name=viewport]').content)).observe(document.querySelector('meta[name=viewport]'), { attributes: true }); }")
            page.evaluate("() => { Object.defineProperty(window.visualViewport, 'scale', { get: () => 2, configurable: true }); }")
            before = page.evaluate("() => document.getElementById('game').style.width")
            page.set_viewport_size({'width': 300, 'height': 600})
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("() => document.getElementById('game').style.width"), before, 'the layout is kept while zoomed')
            metas = page.evaluate('() => window.__metas')
            self.assertTrue(any('maximum-scale=1.01' in m for m in metas), ('the reset has begun', metas))
            self.assertIn('user-scalable=no', metas[-1], 'and ends with the viewport that forbids scaling')

    def test_the_visual_viewport_events_start_the_reset(self):
        with opened(game()) as page:
            page.evaluate("() => { window.__metas = []; new MutationObserver(() => window.__metas.push(document.querySelector('meta[name=viewport]').content)).observe(document.querySelector('meta[name=viewport]'), { attributes: true }); }")
            page.evaluate("() => { Object.defineProperty(window.visualViewport, 'scale', { get: () => 2, configurable: true }); window.visualViewport.dispatchEvent(new Event('resize')); }")
            page.wait_for_timeout(150)
            self.assertTrue(any('maximum-scale=1.01' in m for m in page.evaluate('() => window.__metas')))
        with opened(game()) as page:
            page.evaluate("() => { window.__metas = []; new MutationObserver(() => window.__metas.push(document.querySelector('meta[name=viewport]').content)).observe(document.querySelector('meta[name=viewport]'), { attributes: true }); }")
            page.evaluate("() => { Object.defineProperty(window.visualViewport, 'scale', { get: () => 2, configurable: true }); window.visualViewport.dispatchEvent(new Event('scroll')); }")
            page.wait_for_timeout(150)
            self.assertTrue(any('maximum-scale=1.01' in m for m in page.evaluate('() => window.__metas')))

    def test_the_viewport_forbids_scaling(self):
        with opened(game()) as page:
            m = page.evaluate("() => document.querySelector('meta[name=viewport]').content")
            for part in ('initial-scale=1', 'minimum-scale=1', 'maximum-scale=1', 'user-scalable=no'):
                self.assertIn(part, m)
            self.assertEqual(page.evaluate("() => getComputedStyle(document.getElementById('game')).touchAction"), 'none')
            self.assertEqual(page.evaluate("() => getComputedStyle(document.getElementById('screen-btn')).touchAction"), 'none')



# ---- the ground: g.groundY follows the drawn floor (bottom-anchored cover fit, as Studio.art.backdrop draws it) --------------------------------------------------
def _png(w, h):
    import struct, zlib
    raw = b''.join(b'\x00' + b'\x30\x60\x90' * w for _ in range(h))
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw)) + ch(b'IEND', b'')


@contextlib.contextmanager
def with_stage(art, size, code=None, touch=True):
    """The page over HTTP with one stage picture (200 x 100) and the given art manifest, started, in a phone of `size`."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'assets').mkdir()
        for n in (1, 2):                                        # stage 3 and up are declared by some tests and never served: they never load
            (Path(d) / 'assets' / f'148ai-stage-{n}.png').write_bytes(_png(200, 100))
        with mock.patch.object(assemble, 'check_code', lambda c: []):
            (Path(d) / 'index.html').write_text(assemble.build_page((code or game()).replace("g.track(g.state.f); }", "g.track(g.state.f); window.__probeG = g; }"), title='t', lang='en', art=art), encoding='utf-8')
        server, url = P.serve_dir(d)
        browser = P._launch(p)
        try:
            page = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=touch, is_mobile=touch).new_page()
            page.goto(url, wait_until='load')
            page.wait_for_function('() => window.__studio && window.__probeG')
            page.wait_for_function("() => window.__probeG.stage(0) !== null")
            page.evaluate('() => window.__studio.start()')
            yield page
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


GROUND = """([i, frac, fb]) => { const g = window.__probeG, ih = 100, iw = 200, s = Math.max(g.H / ih, g.W / iw), h = ih * s, y0 = g.H - h;
  return { got: g.groundY(i, frac, fb), want: y0 + h * (0.5 + frac * 0.4), H: g.H }; }"""


GROUND_ART = {'stages': ['assets/148ai-stage-1.png'], 'walk': [{'walk_top': 0.5, 'walk_bottom': 0.9}]}
DECLARED_BAND = {'stages': ['assets/148ai-stage-1.png'], 'walk': [{'walk_top': 0.67, 'walk_bottom': 0.95}]}       # what game_studio_art declares


if __name__ == '__main__':
    unittest.main()
