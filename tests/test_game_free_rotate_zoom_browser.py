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
def opened(code, size=PHONE):
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            page = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True, device_scale_factor=1).new_page()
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
    def test_a_running_play_keeps_its_world_when_the_screen_turns(self):
        with opened(game()) as page:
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
        with opened(game()) as page:
            turn(page, SIDEWAYS)
            page.click('#screen-fit')
            w = world(page)
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'playing')
            self.assertEqual((w['W'], w['H'] < w['W']), (page.evaluate('() => window.__studio.stats().W'), True))
            self.assertEqual(page.evaluate("() => document.getElementById('screen').hidden"), True)
        with opened(game()) as page:
            turn(page, SIDEWAYS)
            page.click('#screen-btn')
            self.assertEqual(page.evaluate('() => window.__studio.status()'), 'playing')
            self.assertEqual(world(page)['H'], 974, 'resume goes on in the world the play began in')

    def test_a_new_play_lays_out_for_the_screen_as_it_is(self):
        with opened(game()) as page:
            turn(page, SIDEWAYS)
            page.evaluate('() => window.__studio.start()')
            w = world(page)
            self.assertLess(w['H'], w['W'], 'a play begun sideways has a wide world')
            self.assertEqual(page.evaluate('() => window.__studio.stats().H'), 600)

    def test_relayout_is_called_once_with_the_old_size_and_the_world_takes_the_new_one(self):
        code = game("relayout: function (g, prev) { g.state.calls = (g.state.calls || 0) + 1; g.state.prev = prev; g.state.f.x = g.W * 0.3; g.state.f.y = g.H * 0.8; },")
        code = code.replace("g.track(g.state.f); }", "g.track(g.state.f); window.__probeG = g; }")
        with opened(code) as page:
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


def _png(w, h):
    import struct, zlib
    raw = b''.join(b'\x00' + b'\x30\x60\x90' * w for _ in range(h))
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw)) + ch(b'IEND', b'')


@contextlib.contextmanager
def with_stage(art, size):
    """The page over HTTP with one stage picture (200 x 100) and the given art manifest, started, in a phone of `size`."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'assets').mkdir()
        (Path(d) / 'assets' / '148ai-stage-1.png').write_bytes(_png(200, 100))
        with mock.patch.object(assemble, 'check_code', lambda c: []):
            (Path(d) / 'index.html').write_text(assemble.build_page(game().replace("g.track(g.state.f); }", "g.track(g.state.f); window.__probeG = g; }"), title='t', lang='en', art=art), encoding='utf-8')
        server, url = P.serve_dir(d)
        browser = P._launch(p)
        try:
            page = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True).new_page()
            page.goto(url, wait_until='load')
            page.wait_for_function('() => window.__studio && window.__probeG')
            page.wait_for_timeout(300)
            page.evaluate('() => window.__studio.start()')
            yield page
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


GROUND = """([i, frac, fb]) => { const g = window.__probeG, ih = 100, iw = 200, s = Math.max(g.H / ih, g.W / iw), h = ih * s, y0 = (g.H - h) / 2;
  return { got: g.groundY(i, frac, fb), want: y0 + h * (0.5 + frac * 0.4), H: g.H }; }"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheGroundIsTheDrawnFloor(unittest.TestCase):
    ART = {'stages': ['assets/148ai-stage-1.png'], 'walk': [{'walk_top': 0.5, 'walk_bottom': 0.9}]}

    def test_the_line_follows_the_picture_upright_and_sideways(self):
        for size in (PHONE, SIDEWAYS):
            with self.subTest(size=size), with_stage(self.ART, size) as page:
                for frac in (0, 0.5, 1):
                    r = page.evaluate(GROUND, [0, frac, 7])
                    self.assertAlmostEqual(r['got'], r['want'], places=3)
                    self.assertGreater(r['got'], 0)
                self.assertNotEqual(page.evaluate(GROUND, [0, 1, 7])['got'], 7)

    def test_without_the_declaration_the_games_own_line_stands(self):
        for art in ({'stages': ['assets/148ai-stage-1.png']}, {'stages': ['assets/148ai-stage-1.png'], 'walk': [None]}):
            with with_stage(art, PHONE) as page:
                self.assertEqual(page.evaluate(GROUND, [0, 1, 7])['got'], 7)
                self.assertIsNone(page.evaluate(GROUND, [0, 1, None])['got'])

    def test_a_bad_declaration_is_refused_loudly(self):
        for walk in ([{'walk_top': 0.9, 'walk_bottom': 0.5}], [{'walk_top': 0.1}], [{'walk_top': 0, 'walk_bottom': 2}], 'x', [None, None]):
            with self.assertRaises(ValueError, msg=walk), mock.patch.object(assemble, 'check_code', lambda c: []):
                assemble.build_page(game(), title='t', lang='en', art={'stages': ['assets/148ai-stage-1.png'], 'walk': walk})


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

    def test_the_viewport_forbids_scaling(self):
        with opened(game()) as page:
            m = page.evaluate("() => document.querySelector('meta[name=viewport]').content")
            for part in ('initial-scale=1', 'minimum-scale=1', 'maximum-scale=1', 'user-scalable=no'):
                self.assertIn(part, m)
            self.assertEqual(page.evaluate("() => getComputedStyle(document.getElementById('game')).touchAction"), 'none')
            self.assertEqual(page.evaluate("() => getComputedStyle(document.getElementById('screen-btn')).touchAction"), 'none')


if __name__ == '__main__':
    unittest.main()
