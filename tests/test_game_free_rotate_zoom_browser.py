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
    """LANDSCAPE ONLY (the owner 2026-12-24): a touch phone never gets a portrait world, so the notice, "fit to screen" and relayout below are what a window WITHOUT touch does (touch=False)."""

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

    def test_a_running_play_keeps_its_world_when_the_screen_turns(self):
        with opened(game(), touch=False) as page:
            w0 = world(page)
            turn(page, SIDEWAYS)
            w1 = world(page)
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'paused', 'a turn in a play stops it and says so')
            self.assertFalse(page.evaluate("() => document.getElementById('screen-fit').hidden"))
            self.assertEqual((w1['W'], w1['H']), (w0['W'], w0['H']), 'the play began upright: its world stays that size')
            self.assertLess(w1['s'], w0['s'], 'the same world is drawn smaller on the shorter side, whole and centred')
            self.assertAlmostEqual(w1['vox'] + w1['W'] * w1['s'] / 2, 844 / 2, delta=1)
            # the fighter is where the game put it, at the same share of the world
            f = page.evaluate('() => window.__studio.declared().tracked[0]')
            self.assertAlmostEqual(f['x'] / w1['W'], 0.3, places=2)
            self.assertAlmostEqual(f['y'] / w1['H'], 0.8, places=2)

    def test_fit_to_screen_begins_again_in_the_new_shape_and_resume_goes_on_in_the_old(self):
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            page.click('#screen-fit')
            w = world(page)
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'playing')
            self.assertEqual((w['W'], w['H'] < w['W']), (page.evaluate('() => window.__studio.stats().W'), True))
            self.assertEqual(page.evaluate("() => document.getElementById('screen').hidden"), True)
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            page.click('#screen-btn')
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'playing')
            self.assertEqual(world(page)['H'], 974, 'resume goes on in the world the play began in')

    def _status(self, page):
        return page.evaluate('() => window.__studio.status()')

    def test_continue_holds_the_same_size_and_a_small_change_never_stops_the_play(self):
        """Review of #875, B1: after "continue", a resize event of the same size, or a toolbar's 20 px, must not stop the play again (that is the owner's fault: the game cannot be played on)."""
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            self.assertEqual(self._status(page), 'paused')
            page.click('#screen-btn')
            self.assertEqual(self._status(page), 'playing')
            page.evaluate("() => window.dispatchEvent(new Event('resize'))")
            page.wait_for_timeout(300)
            self.assertEqual(self._status(page), 'playing', 'a resize event of the same size')
            turn(page, (864, 410))
            self.assertEqual(self._status(page), 'playing', 'a few pixels more, the same way round')
            self.assertEqual(world(page)['H'], 974, 'the world is still the one the play began in')

    def test_a_small_change_the_same_way_round_never_stops_a_play_on_a_phone_or_a_computer(self):
        for size, bigger in ((PHONE, (410, 864)), ((1000, 600), (1020, 620))):
            with self.subTest(size=size), opened(game(), size) as page:
                before = world(page)
                turn(page, bigger)
                self.assertEqual(self._status(page), 'playing')
                self.assertEqual((world(page)['W'], world(page)['H']), (before['W'], before['H']))
                self.assertTrue(page.evaluate("() => document.getElementById('screen').hidden"))

    def test_a_pause_the_player_chose_offers_the_way_out_once_the_screen_is_turned(self):
        """S2: paused by hand, then turned (or turned, continued, then paused by hand): fit to screen is on the pause screen."""
        with opened(game(), touch=False) as page:
            page.click('#pausebtn')
            turn(page, SIDEWAYS)
            self.assertEqual(self._status(page), 'paused')
            self.assertFalse(page.evaluate("() => document.getElementById('screen-fit').hidden"))
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            page.click('#screen-btn')
            page.click('#pausebtn')
            self.assertFalse(page.evaluate("() => document.getElementById('screen-fit').hidden"))
        with opened(game(), touch=False) as page:
            page.click('#pausebtn')
            self.assertTrue(page.evaluate("() => document.getElementById('screen-fit').hidden"), 'an ordinary pause has no fit button')

    def test_turning_back_takes_the_notice_away_and_the_play_goes_on(self):
        """S3."""
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            self.assertEqual(self._status(page), 'paused')
            turn(page, PHONE)
            self.assertEqual(self._status(page), 'playing')
            self.assertTrue(page.evaluate("() => document.getElementById('screen').hidden"))
            self.assertTrue(page.evaluate("() => document.getElementById('screen-fit').hidden"))
            turn(page, SIDEWAYS)
            self.assertEqual(self._status(page), 'paused', 'turned again: a new notice')

    def test_turn_fit_to_screen_and_turn_back_shows_the_notice_again(self):
        """M9: fit to screen begins a new play with a new lock; turning back is a turn again, and the notice must come again."""
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            self.assertEqual(self._status(page), 'paused')
            page.click('#screen-fit')
            self.assertEqual(self._status(page), 'playing')
            turn(page, PHONE)
            self.assertEqual(self._status(page), 'paused', 'the new play began sideways: held upright it is turned, with a notice')
            self.assertFalse(page.evaluate("() => document.getElementById('screen').hidden"))

    def test_a_pause_chosen_after_a_turn_does_not_resume_by_itself_when_turned_back(self):
        """M10: turned, continued, paused by hand, turned back: still paused."""
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            page.click('#screen-btn')
            self.assertEqual(self._status(page), 'playing')
            page.click('#pausebtn')
            self.assertEqual(self._status(page), 'paused')
            turn(page, PHONE)
            self.assertEqual(self._status(page), 'paused', 'the player paused it; turning back is not a resume')
            self.assertFalse(page.evaluate("() => document.getElementById('screen').hidden"))

    def test_turning_back_while_the_page_is_hidden_does_not_run_the_play_unseen(self):
        """R14: the notice is up, the page goes to the background, the phone is turned back: the play waits on an ordinary pause."""
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            self.assertEqual(self._status(page), 'paused')
            page.evaluate("() => Object.defineProperty(document, 'hidden', { get: function () { return true; }, configurable: true })")
            turn(page, PHONE)
            self.assertEqual(self._status(page), 'paused')
            self.assertFalse(page.evaluate("() => document.getElementById('screen').hidden"))
            self.assertTrue(page.evaluate("() => document.getElementById('screen-fit').hidden"))
            self.assertEqual(page.evaluate("() => document.getElementById('screen-title').textContent"), 'Paused', 'the ordinary pause is shown, not the turned notice')
            self.assertNotIn('fit', page.evaluate("() => document.getElementById('screen-text').textContent").lower(), 'no words about a fit button that is gone')
            page.evaluate("() => { delete document.hidden; }")
            page.click('#screen-btn')
            self.assertEqual(self._status(page), 'playing')

    def test_the_end_screen_has_no_fit_button(self):
        code = game().replace("update: function (g) {", "update: function (g) { g.state.n = (g.state.n || 0) + 1; if (g.state.n > 90) g.lose();")
        with opened(code, touch=False) as page:
            turn(page, SIDEWAYS)
            page.click('#screen-btn')
            page.evaluate('() => window.__studio.advance(100)')
            page.wait_for_timeout(700)
            self.assertEqual(self._status(page), 'lost')
            self.assertFalse(page.evaluate("() => document.getElementById('screen').hidden"))
            self.assertTrue(page.evaluate("() => document.getElementById('screen-fit').hidden"))

    def test_a_new_play_lays_out_for_the_screen_as_it_is(self):
        with opened(game(), touch=False) as page:
            turn(page, SIDEWAYS)
            page.evaluate('() => window.__studio.start()')
            w = world(page)
            self.assertLess(w['H'], w['W'], 'a play begun sideways has a wide world')
            self.assertEqual(page.evaluate('() => window.__studio.stats().H'), 600)

    def test_relayout_is_called_once_with_the_old_size_and_the_world_takes_the_new_one(self):
        code = game("relayout: function (g, prev) { g.state.calls = (g.state.calls || 0) + 1; g.state.prev = prev; g.state.f.x = g.W * 0.3; g.state.f.y = g.H * 0.8; },")
        code = code.replace("g.track(g.state.f); }", "g.track(g.state.f); window.__probeG = g; }")
        with opened(code, touch=False) as page:
            turn(page, SIDEWAYS)
            r = page.evaluate('() => ({ calls: window.__probeG.state.calls, prev: window.__probeG.state.prev, W: window.__probeG.W, H: window.__probeG.H })')
            self.assertEqual(r['calls'], 1)
            self.assertEqual(r['prev']['H'], page.evaluate('() => window.__probeG.state.H0'))
            self.assertEqual(r['H'], 600)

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

    def test_after_a_fit_to_screen_the_line_follows_the_new_shape(self):
        with with_stage(GROUND_ART, PHONE, touch=False) as page:
            before = page.evaluate(GROUND, [0, 1, 7])['got']
            turn(page, SIDEWAYS)
            page.click('#screen-fit')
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
        with with_stage(DECLARED_BAND, (844, 390), two) as page:                       # the button line is above the far edge of the floor here: Math.min alone would float the feet, the max keeps them down
            r = page.evaluate(script)
            self.assertLess(r['line'], r['far'], 'the sideways phone has its button line above the floor')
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
