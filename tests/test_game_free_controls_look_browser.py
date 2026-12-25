"""How the kit's on-screen controls LOOK and where they sit, measured in a real Chromium (omni_prod/game_free/assemble.py CSS). Browser-only: runs in
browser-python's `game-free` job, where a skip fails.

The owner, 2026-12-21, about a football game built on his account: "it still looks like code". Two of the four faults were the controls: the arrows were text glyphs
(a different picture on every phone) on thick white-ringed discs, and the pad was loud. The tests measure the page, not a screenshot alone:
 1. every control is at least 44 px, inside the screen, and no two controls overlap, and none overlaps the kit's HUD box or the pause and sound buttons,
    on a phone upright (390x844), sideways (844x390) and a small phone (360x640);
 2. a direction button shows a DRAWN chevron (a pseudo-element, clipped to a shape), never a text glyph, and each chevron POINTS the way its aria-label says,
    read from the pixels, on the 'dpad' (four arrows) and on the 'lr' pad (two arrows, which has no d-left / d-right class), in Hebrew and in English;
 3. the pad can be seen on a LIGHT background (white, sky blue, green): disc against background, arrow against disc and the joystick at rest each at least 3:1 (WCAG 1.4.11),
    measured in the browser; and a thin ring on glass, not a thick disc;
 4. the pad sits at the bottom of the screen and takes the finger (the element under a control's centre is the control).
Not measured: iOS Safari (Chromium only), and the contrast at a device scale factor of 1 only in the reviewer's run; here 2.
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


LR = "{ move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'a' }] }"
LIGHT = (('white', '#ffffff'), ('sky', '#87ceeb'), ('green', '#4caf50'))


def game(controls, bg='#1a3a1a', lang='en'):
    return ("Studio.game({ title: 't', lang: '" + lang + "', texts: { start: 'go', win: 'w', lose: 'l' }, lives: 3, controls: " + controls + ", "
            "init: function (g) { g.state.p = { x: 100, y: 200 }; g.track(g.state.p); }, "
            "update: function (g, dt, input) { g.state.p.x += input.x; g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom }; }, "
            "draw: function (g, c) { c.fillStyle = '" + bg + "'; c.fillRect(0, 0, g.W, g.H); c.fillStyle = '#fff'; c.fillRect(g.state.p.x, g.state.p.y, 30, 30); } });")


@contextlib.contextmanager
def opened(controls, size, *, bg='#1a3a1a', lang='en'):
    code = game(controls, bg, lang)
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page_html = assemble.build_page(code, title='t', lang=lang)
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


_RECTS = """() => { """ + P.PAGE_VIEW + """
  const vis = e => !e.closest('[hidden]') && getComputedStyle(e).display !== 'none';
  const at = e => { const r = box(e); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  const controls = [...document.querySelectorAll('#touch .tb, .stick')].filter(vis).map(e => ({ name: e.getAttribute('aria-label') || e.className, ...at(e) }));
  const chips = ['mute', 'pausebtn'].map(id => ({ name: id, ...at(document.getElementById(id)) }));
  const hud = window.__studio.stats().hud.box;
  return { controls, chips, hud, vw: IW, vh: IH };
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
                    low = max(c['b'] for c in m['controls'])
                    self.assertGreaterEqual(low, m['vh'] - 90, ('the pad floats away from the bottom of the screen', low, m['vh']))
                    self.assertGreaterEqual(min(c['t'] for c in m['controls']), m['vh'] * 0.4, ('and does not climb into the upper part', m['vh']))

    def test_a_finger_on_a_control_reaches_it(self):
        """pointer-events: the element under the centre of each control is the control (a pad that is drawn and takes no finger is dead)."""
        for controls in (DPAD, STICK, LR):
            with self.subTest(controls=controls[:18]), opened(controls, SIZES[0]) as page:
                got = page.evaluate("""() => [...document.querySelectorAll('#touch .tb')].map(e => { const r = e.getBoundingClientRect(), t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return [e.getAttribute('aria-label'), t === e || e.contains(t)]; })""")
                self.assertTrue(got and all(ok for _, ok in got), got)


def pixels(page, selector):
    el = page.query_selector(selector)
    im = Image.open(io.BytesIO(el.screenshot())).convert('RGB')
    if page.evaluate(P._TURN) is not None:      # a turned page: undo the quarter turn, so the picture is read as the page draws it
        im = im.rotate(90, expand=True)
    return im, im.load()


def lum(rgb):
    def f(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2])


def contrast(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def pointing(page, name):
    """Which way the white chevron on the button `name` points, read from its pixels: the tip is the one side of the shape's box that the centre line of the shape touches."""
    im, px = pixels(page, f'#touch .tb[aria-label="{name}"]')
    w, h = im.size
    pts = [(x, y) for x in range(w // 5, 4 * w // 5) for y in range(h // 5, 4 * h // 5) if min(px[x, y]) > 215]
    assert len(pts) > 60, (name, 'no chevron in the pixels', len(pts))
    x0, x1, y0, y1 = min(p[0] for p in pts), max(p[0] for p in pts), min(p[1] for p in pts), max(p[1] for p in pts)
    cx, cy, tol = (x0 + x1) / 2, (y0 + y1) / 2, 3
    row = [x for x, y in pts if abs(y - cy) <= tol]
    col = [y for x, y in pts if abs(x - cx) <= tol]
    if min(row, default=x1) <= x0 + tol < max(row, default=x0) - 3 * tol:
        return 'left'
    if max(row, default=x0) >= x1 - tol > min(row, default=x1) + 3 * tol:
        return 'right'
    if min(col, default=y1) <= y0 + tol < max(col, default=y0) - 3 * tol:
        return 'up'
    if max(col, default=y0) >= y1 - tol > min(col, default=y1) + 3 * tol:
        return 'down'
    return 'unclear'


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheArrowsAreDrawnNotTyped(unittest.TestCase):
    def test_a_direction_button_has_a_drawn_chevron_and_no_visible_glyph(self):
        for controls, n in ((DPAD, 4), (LR, 2)):
            with self.subTest(controls=controls[:18]), opened(controls, SIZES[0]) as page:
                dirs = page.evaluate(_DIRS)
                self.assertEqual(len(dirs), n, dirs)
                for d in dirs:
                    self.assertEqual(d['fontSize'], '0px', ('the glyph is hidden', d))
                    self.assertNotEqual(d['content'], 'none', ('a chevron is drawn', d))
                    self.assertIn('polygon', d['clip'], ('and it has a shape', d))
                self.assertEqual(len({d['transform'] for d in dirs}), n, ('every arrow has its own turn', dirs))

    def test_every_chevron_points_the_way_its_label_says_in_both_pads_and_both_directions_of_writing(self):
        """Read from the pixels. The 'lr' pad's buttons have the class dir and nothing else (no d-left, d-right), and the page may be right to left: the label is what counts."""
        for controls, names in ((DPAD, ('left', 'right', 'up', 'down')), (LR, ('left', 'right'))):
            for lang in ('he', 'en'):
                with self.subTest(controls=controls[:18], lang=lang), opened(controls, SIZES[0], lang=lang) as page:
                    for name in names:
                        self.assertEqual(pointing(page, name), name, (controls[:18], lang, name))

    def test_the_chevron_is_really_painted_in_the_pixels(self):
        """The computed style can say anything: look at the pixels. The centre of each button holds white that the same button does not have in its corner."""
        with opened(DPAD, SIZES[0]) as page:
            for name in ('left', 'right', 'up', 'down'):
                im, px = pixels(page, f'#touch .tb[aria-label="{name}"]')
                w, h = im.size
                bright = sum(1 for x in range(w // 4, 3 * w // 4) for y in range(h // 4, 3 * h // 4) if min(px[x, y]) > 215)
                corner = sum(1 for x in range(0, w // 6) for y in range(0, h // 6) if min(px[x, y]) > 215)
                self.assertGreater(bright, 60, (name, 'a white chevron in the middle', bright))
                self.assertEqual(corner, 0)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePadCanBeSeenOnALightBackground(unittest.TestCase):
    MIN = 3.0          # WCAG 1.4.11, non-text contrast

    def test_disc_arrow_and_resting_joystick_have_three_to_one_on_white_sky_and_green(self):
        for bgname, bg in LIGHT:
            with opened(DPAD, SIZES[0], bg=bg) as page:
                im, px = pixels(page, '#touch .tb[aria-label="left"]')
                w, h = im.size
                back, disc = px[1, 1], px[w // 2, int(h * 0.86)]
                arrow = max((px[x, y] for x in range(w // 3, 2 * w // 3) for y in range(h // 3, 2 * h // 3)), key=lum)
                self.assertGreaterEqual(contrast(disc, back), self.MIN, (bgname, 'the disc against the background', disc, back))
                self.assertGreaterEqual(contrast(arrow, disc), self.MIN, (bgname, 'the arrow against the disc', arrow, disc))
            with opened(STICK, SIZES[0], bg=bg) as page:
                im, px = pixels(page, '.stick')
                w, h = im.size
                back, fill = px[1, 1], px[w // 2, int(h * 0.12)]
                self.assertGreaterEqual(contrast(fill, back), self.MIN, (bgname, 'the joystick at rest against the background', fill, back))

    def test_on_a_dark_background_the_arrow_stays_readable(self):
        with opened(DPAD, SIZES[0], bg='#0a1030') as page:
            im, px = pixels(page, '#touch .tb[aria-label="left"]')
            w, h = im.size
            arrow = max((px[x, y] for x in range(w // 3, 2 * w // 3) for y in range(h // 3, 2 * h // 3)), key=lum)
            self.assertGreaterEqual(contrast(arrow, px[w // 2, int(h * 0.86)]), 7.0)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePadIsQuiet(unittest.TestCase):
    def test_the_buttons_are_a_thin_ring_on_glass_not_a_thick_disc(self):
        with opened(DPAD, SIZES[0]) as page:
            got = page.evaluate("""() => [...document.querySelectorAll('#touch .tb')].map(e => { const s = getComputedStyle(e); return { name: e.getAttribute('aria-label'), border: parseFloat(s.borderTopWidth), ring: s.borderTopColor, bg: s.backgroundImage }; })""")
            self.assertEqual(len(got), 6, got)
            for b in got:
                self.assertLessEqual(b['border'], 1.5, ('a thin ring', b))
                self.assertIn('gradient', b['bg'], ('a glass surface, not a flat disc', b))
            a = [float(x) for x in got[0]['ring'].replace('rgba(', '').replace('rgb(', '').rstrip(')').split(',')]
            self.assertTrue(len(a) == 4 and a[3] <= 0.4, ('the ring is faint', got[0]['ring']))


if __name__ == '__main__':
    unittest.main()
