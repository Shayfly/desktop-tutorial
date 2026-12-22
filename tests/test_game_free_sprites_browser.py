"""Google's sprites in a real Chromium (owner 2026-12-20, "גוגל יצייר את הכול"): g.drawSprite draws the generated picture of a role, and the game's
code-drawn fallback appears ONLY for a role that fell back. Proved twice: by the kit's own per-role counters (as the probe reads them) and by the pixels of
the canvas (a red sprite where the picture is, the blue fallback only where the role has no picture). Browser-only: runs in browser-python's `game-free` job.
Mutations: tests/negative_controls/game_free_sprites.json (browser)."""
from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER, declared, kinds


def sprite_png(color=(255, 0, 0, 255), size=(128, 128)) -> bytes:
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((16, 16, size[0] - 16, size[1] - 16), fill=color)
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


BAT = 'assets/148ai-sprite-bat.png'
FILES = {BAT: sprite_png()}
ART = {'sprites': {'bat': BAT}}           # 'rock' fell back: it has no picture


def game(draw):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
            "theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' }, init: function (g) { g.state.x = 50; }, "
            "update: function (g, dt, input) { g.state.x += input.pointer.dx; }, "
            "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); " + draw + " } });")


FALLBACK = "function (c) { c.fillStyle = '#0000ff'; c.fillRect(%s - g.H * 0.1, g.H * 0.4, g.H * 0.2, g.H * 0.2); }"
BOTH = ("g.drawSprite(c, 'bat', g.W * 0.25, g.H * 0.7, g.H * 0.3, { shadow: false }, " + FALLBACK % 'g.W * 0.25' + "); "
        "g.drawSprite(c, 'rock', g.W * 0.75, g.H * 0.7, g.H * 0.3, { shadow: false }, " + FALLBACK % 'g.W * 0.75' + ");")


def page(code, art=ART):
    return assemble.build_page(declared(code), title='t', lang='en', art=art)


_COUNT = """() => { const cv = document.getElementById('game'), x = cv.getContext('2d'), w = cv.width, h = cv.height, d = x.getImageData(0, 0, w, h).data;
  const out = { left: { red: 0, blue: 0 }, right: { red: 0, blue: 0 } };
  for (let i = 0; i < d.length; i += 4) { const side = ((i / 4) % w) < w / 2 ? out.left : out.right;
    if (d[i] > 200 && d[i + 1] < 40 && d[i + 2] < 40) side.red += 1; else if (d[i + 2] > 200 && d[i] < 40 && d[i + 1] < 40) side.blue += 1; }
  return out; }"""


def pixels(html, files=FILES):
    """The red and blue pixels of each half of the canvas, after the game has started and drawn for a moment."""
    import functools
    import http.server
    import threading
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'index.html').write_text(html, encoding='utf-8')
        for name, data in files.items():
            (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(d) / name).write_bytes(data)
        # served over http from one origin, as the game is: a file:// page taints its canvas and its pixels cannot be read
        handler = functools.partial(type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None}), directory=d)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = P._launch(p)
        try:
            pg = browser.new_page(viewport={'width': 1200, 'height': 700})
            pg.goto(f'http://127.0.0.1:{server.server_address[1]}/index.html')
            pg.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
            pg.click('#screen-btn')
            pg.wait_for_timeout(800)
            return pg.evaluate(_COUNT), pg.evaluate('() => window.__studio.stats().art.sprites')
        finally:
            browser.close()
            server.shutdown()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class GoogleDrawsTheSprites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.counts, cls.stats = pixels(page(game(BOTH)))

    def test_the_canvas_shows_the_generated_picture_of_a_role_and_never_its_fallback(self):
        self.assertGreater(self.counts['left']['red'], 500, self.counts)
        self.assertEqual(self.counts['left']['blue'], 0, self.counts)
        bat = self.stats['roles']['bat']
        self.assertTrue(bat['declared'] and bat['loaded'], bat)
        self.assertGreater(bat['draws'], 0, bat)
        self.assertEqual(bat['fallback'], 0, bat)

    def test_nothing_is_drawn_for_the_role_that_fell_back_while_generated_art_is_on(self):
        self.assertEqual(self.counts['right']['blue'], 0, self.counts)          # the game's fallback (a blue square) is not run: generated art is on, no drawing in code (the owner 2026-12-21)
        self.assertEqual(self.counts['right']['red'], 0, self.counts)
        rock = self.stats['roles']['rock']
        self.assertFalse(rock['declared'])
        self.assertEqual(rock['draws'], 0, rock)
        self.assertGreater(rock['fallback'], 0, rock)
        self.assertEqual((self.stats['declared'], self.stats['loaded'], self.stats['drawn']), (1, 1, 1))

    def test_with_no_picture_at_all_both_roles_are_drawn_by_the_code(self):
        counts, stats = pixels(page(game(BOTH), art=None), files={})
        self.assertGreater(counts['left']['blue'], 500, counts)
        self.assertEqual(counts['left']['red'] + counts['right']['red'], 0, counts)
        self.assertEqual(stats['declared'], 0)


def run(code, files=FILES, art=ART):
    return P.probe_html(page(code, art=art), files=files, passes=('computer', 'phone'))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheProbeReadsTheSprites(unittest.TestCase):
    def test_a_game_that_draws_its_sprites_has_no_art_finding_and_the_measures_name_each_role(self):
        r = run(game(BOTH))
        self.assertFalse({'art_not_loaded', 'art_unused'} & kinds(r), r['findings'])
        roles = r['measures']['computer']['art']['sprites']['roles']
        self.assertGreater(roles['bat']['draws'], 0, roles)
        self.assertGreater(roles['rock']['fallback'], 0, roles)

    def test_a_game_that_never_draws_a_generated_sprite_is_reported(self):
        self.assertIn('art_unused', kinds(run(game("c.fillStyle = '#ffcc00'; c.fillRect(g.state.x, 100, 60, 60);"))))

    def test_a_sprite_that_does_not_load_is_reported(self):
        self.assertIn('art_not_loaded', kinds(run(game(BOTH), files={BAT: b'not an image'})))
