"""How the kit's on-screen controls LOOK and where they sit, measured in a real Chromium (omni_prod/game_free/assemble.py CSS). Browser-only: runs in
browser-python's `game-free` job, where a skip fails.

The owner, 2026-12-21, about a football game built on his account: "it still looks like code". Two of the four faults were the controls: the arrows were text glyphs
(a different picture on every phone) on thick white-ringed discs, and the pad was loud. The tests measure the page, not a screenshot alone:
 1. every control is at least 44 px, inside the screen, and no two controls overlap, and none overlaps the kit's HUD box or the pause and sound buttons,
    on a phone upright (390x844), sideways (844x390) and a small phone (360x640);
 2. a direction button shows a DRAWN chevron (a pseudo-element, clipped to a shape), never a text glyph, and the four chevrons point four ways;
 3. the pad is quiet at rest: the buttons are translucent, with a thin ring.
Mutations: tests/negative_controls/game_free_controls_look.json (browser)."""
from __future__ import annotations

import contextlib
import io
import unittest
from unittest import mock

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from PIL import Image
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

SIZES = ((390, 844), (844, 390), (360, 640))      # a phone upright, sideways, and a small one
MIN_TARGET = 44                                   # the probe's MIN_TARGET_PX
DPAD = "{ move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'a' }, { name: 'action2', label: 'B', aria: 'b' }] }"
STICK = "{ move: 'stick', buttons: [{ name: 'action2', label: 'T', aria: 'turbo' }] }"


def game(controls):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'go', win: 'w', lose: 'l' }, lives: 3, controls: " + controls + ", "
            "init: function (g) { g.state.p = { x: 100, y: 200 }; g.track(g.state.p); }, "
            "update: function (g, dt, input) { g.state.p.x += input.x; g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom }; }, "
            "draw: function (g, c) { c.fillStyle = '#1a3a1a'; c.fillRect(0, 0, g.W, g.H); c.fillStyle = '#fff'; c.fillRect(g.state.p.x, g.state.p.y, 30, 30); } });")


@contextlib.contextmanager
def opened(controls, size):
    code = game(controls)
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page_html = assemble.build_page(code, title='t', lang='en')
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            ctx = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True, device_scale_factor=2)
            page = ctx.new_page()
            page.set_content(page_html)
            page.wait_for_function('() => window.__studio')
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(400)
            yield page
        finally:
            browser.close()


_RECTS = """() => {
  const vis = e => !e.closest('[hidden]') && getComputedStyle(e).display !== 'none';
  const box = e => { const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  const controls = [...document.querySelectorAll('#touch .tb, .stick')].filter(vis).map(e => ({ name: e.getAttribute('aria-label') || e.className, ...box(e) }));
  const chips = ['mute', 'pausebtn'].map(id => ({ name: id, ...box(document.getElementById(id)) }));
  const hud = window.__studio.stats().hud.box;
  return { controls, chips, hud, vw: innerWidth, vh: innerHeight };
}"""
_DIRS = """() => [...document.querySelectorAll('#touch .tb.dir')].map(e => { const s = getComputedStyle(e), b = getComputedStyle(e, '::before');
  return { name: e.getAttribute('aria-label'), text: e.textContent, fontSize: s.fontSize, content: b.content, clip: b.clipPath, transform: b.transform, w: b.width, h: b.height }; })"""


def overlap(a, b):
    return min(a['r'], b['r']) - max(a['l'], b['l']) > 0.5 and min(a['b'], b['b']) - max(a['t'], b['t']) > 0.5


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheControlsFitAndDoNotCollide(unittest.TestCase):
    def test_every_control_is_big_enough_inside_the_screen_and_clear_of_the_others_and_of_the_hud(self):
        for controls in (DPAD, STICK):
            for size in SIZES:
                with self.subTest(controls=controls[:18], size=size), opened(controls, size) as page:
                    m = page.evaluate(_RECTS)
                    self.assertGreaterEqual(len(m['controls']), 2, m)
                    hud = {'l': m['hud']['x'], 't': m['hud']['y'], 'r': m['hud']['x'] + m['hud']['w'], 'b': m['hud']['y'] + m['hud']['h']}
                    for c in m['controls']:
                        self.assertGreaterEqual(min(c['w'], c['h']), MIN_TARGET, c)
                        self.assertTrue(c['l'] >= -0.5 and c['t'] >= -0.5 and c['r'] <= m['vw'] + 0.5 and c['b'] <= m['vh'] + 0.5, ('outside the screen', c, m['vw'], m['vh']))
                        self.assertFalse(overlap(c, hud), ('a control on the HUD', c, hud))
                        for chip in m['chips']:
                            self.assertFalse(overlap(c, chip), ('a control on a button', c, chip))
                    for i, a in enumerate(m['controls']):
                        for b in m['controls'][i + 1:]:
                            self.assertFalse(overlap(a, b), ('two controls overlap', a, b))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheArrowsAreDrawnNotTyped(unittest.TestCase):
    def test_a_direction_button_has_a_drawn_chevron_and_no_visible_glyph(self):
        with opened(DPAD, SIZES[0]) as page:
            dirs = page.evaluate(_DIRS)
            self.assertEqual(len(dirs), 4, dirs)
            for d in dirs:
                self.assertEqual(d['fontSize'], '0px', ('the glyph is hidden', d))
                self.assertNotEqual(d['content'], 'none', ('a chevron is drawn', d))
                self.assertIn('polygon', d['clip'], ('and it has a shape', d))
            self.assertEqual(len({d['transform'] for d in dirs}), 4, ('four arrows point four ways', dirs))

    def test_the_chevron_is_really_painted_in_the_pixels(self):
        """The computed style can say anything: look at the pixels. The centre of the left button holds white that the same button does not have outside the chevron."""
        with opened(DPAD, SIZES[0]) as page:
            for name in ('left', 'right', 'up', 'down'):
                el = page.query_selector(f'#touch .tb[aria-label="{name}"]')
                im = Image.open(io.BytesIO(el.screenshot())).convert('RGB')
                w, h = im.size
                px = im.load()
                bright = sum(1 for x in range(w // 4, 3 * w // 4) for y in range(h // 4, 3 * h // 4) if min(px[x, y]) > 215)
                corner = sum(1 for x in range(0, w // 6) for y in range(0, h // 6) if min(px[x, y]) > 215)
                self.assertGreater(bright, 60, (name, 'a white chevron in the middle', bright))
                self.assertEqual(corner, 0, (name, 'and none in the corner', corner))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePadIsQuiet(unittest.TestCase):
    def test_the_buttons_are_translucent_with_a_thin_ring_not_a_loud_disc(self):
        with opened(DPAD, SIZES[0]) as page:
            got = page.evaluate("""() => [...document.querySelectorAll('#touch .tb')].map(e => { const s = getComputedStyle(e); return { name: e.getAttribute('aria-label'), opacity: +s.opacity, border: parseFloat(s.borderTopWidth), ring: s.borderTopColor, bg: s.backgroundImage }; })""")
            self.assertEqual(len(got), 6, got)
            for b in got:
                self.assertLess(b['opacity'], 1.0, b)
                self.assertLessEqual(b['border'], 1.5, ('a thin ring', b))
                self.assertIn('gradient', b['bg'], ('a glass surface, not a flat disc', b))
            a = [float(x) for x in got[0]['ring'].replace('rgba(', '').replace('rgb(', '').rstrip(')').split(',')]
            self.assertTrue(len(a) == 4 and a[3] <= 0.4, ('the ring is faint', got[0]['ring']))


if __name__ == '__main__':
    unittest.main()
