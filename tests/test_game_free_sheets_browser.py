"""The animation sheets in a real Chromium (step 1 of the animation, owner 2026-12-21): g.drawSprite plays the frames of a role's walk BY ITSELF, from the way the role moves between frames,
in a game that has never heard of any animation call; a role that stands still shows its idle picture; a role without a sheet draws exactly as before. The frames here are flat
colours so the canvas shows which one is on: the idle picture is red, the four frames cyan, yellow, magenta and orange. The probe says (info only) a role that has a sheet and was drawn
without a frame of it ever being played. Browser-only: runs in browser-python's `game-free` job. Mutations: tests/negative_controls/game_free_sheets.json (browser)."""
from __future__ import annotations

import functools
import http.server
import io
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER, declared, kinds

COLORS = [(0, 255, 255), (255, 255, 0), (255, 0, 255), (255, 128, 0)]
IDLE = (255, 0, 0)


def png(color, size=(128, 128)) -> bytes:
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((16, 16, size[0] - 16, size[1] - 16), fill=color + (255,))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


WALK = [f'assets/148ai-sheet-walker-walk-{i}.png' for i in range(4)]
SPRITE = 'assets/148ai-sprite-walker.png'
FILES = {SPRITE: png(IDLE), **{p: png(c) for p, c in zip(WALK, COLORS)}}
ART = {'sprites': {'walker': SPRITE}, 'sheets': {'walker': {'walk': WALK}}}
NO_SHEET = {'sprites': {'walker': SPRITE}}


def game(moves: bool, draw="g.drawSprite(c, 'walker', g.state.x, g.H * 0.8, g.H * 0.3, { shadow: false, face: __FACE__ }, null);", face='undefined'):
    update = "g.state.x = g.W * 0.2 + (g.steps * 3 % (g.W * 0.6));" if moves else "g.state.x = g.W * 0.5;"
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
            "theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' }, init: function (g) { g.state.x = g.W * 0.5; }, "
            "update: function (g, dt, input) { " + update + " }, "
            "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); " + draw.replace('__FACE__', face) + " } });")


def page(code, art=ART):
    return assemble.build_page(declared(code), title='t', lang='en', art=art)


_SAMPLE = """(colors) => new Promise(res => { const cv = document.getElementById('game'), x = cv.getContext('2d'), seen = {}; let n = 0;
  const t = setInterval(() => { const w = cv.width, h = cv.height, d = x.getImageData(0, 0, w, h).data, c = {};
    for (let i = 0; i < d.length; i += 4) for (let k = 0; k < colors.length; k++) { const q = colors[k]; if (Math.abs(d[i] - q[0]) < 30 && Math.abs(d[i + 1] - q[1]) < 30 && Math.abs(d[i + 2] - q[2]) < 30 && d[i + 3] > 200) c[k] = (c[k] || 0) + 1; }
    Object.keys(c).forEach(k => { if (c[k] > 400) seen[k] = (seen[k] || 0) + 1; });
    if (++n >= 28) { clearInterval(t); res(seen); } }, 55); })"""


def two_halves(left, right, size=(128, 128)) -> bytes:
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((16, 16, size[0] // 2 - 1, size[1] - 16), fill=left + (255,))
    d.rectangle((size[0] // 2, 16, size[0] - 16, size[1] - 16), fill=right + (255,))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


_SIDES = """() => new Promise(res => { const cv = document.getElementById('game'), x = cv.getContext('2d'); setTimeout(() => {
  const w = cv.width, h = cv.height, d = x.getImageData(0, 0, w, h).data; let r = 0, rx = 0, b = 0, bx = 0;
  for (let i = 0; i < d.length; i += 4) { const px = (i / 4) % w; if (d[i] > 200 && d[i + 1] < 40 && d[i + 2] < 40) { r++; rx += px; } else if (d[i + 2] > 200 && d[i] < 40 && d[i + 1] < 40) { b++; bx += px; } }
  res({ red: r ? rx / r : null, blue: b ? bx / b : null }); }, 400); })"""


def sides(html, files):
    """Where the red half and the blue half of the sprite are on the canvas (their mean x) while the role walks LEFT: red left of blue = not flipped."""
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'index.html').write_text(html, encoding='utf-8')
        for name, data in files.items():
            (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(d) / name).write_bytes(data)
        handler = functools.partial(type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None}), directory=d)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = P._launch(p)
        try:
            pg = browser.new_page(viewport={'width': 1200, 'height': 700})
            pg.goto(f'http://127.0.0.1:{server.server_address[1]}/index.html')
            pg.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
            pg.wait_for_timeout(300)
            pg.click('#screen-btn')
            return pg.evaluate(_SIDES)
        finally:
            browser.close()
            server.shutdown()


LEFTWARD = "update: function (g, dt, input) { g.state.x = g.W * 0.8 - (g.steps * 3 % (g.W * 0.6)); }"


def watch(html, files=FILES, width=1200):
    """Which of [idle, frame 0..3] were on the canvas during 1.5 s of play (a count of the samples each was seen in), and the kit's per-role counters at the end."""
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'index.html').write_text(html, encoding='utf-8')
        for name, data in files.items():
            (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(d) / name).write_bytes(data)
        handler = functools.partial(type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None}), directory=d)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = P._launch(p)
        try:
            pg = browser.new_page(viewport={'width': width, 'height': 700})
            pg.goto(f'http://127.0.0.1:{server.server_address[1]}/index.html')
            pg.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
            pg.wait_for_timeout(300)
            pg.click('#screen-btn')
            seen = pg.evaluate(_SAMPLE, [list(IDLE)] + [list(c) for c in COLORS])
            return {int(k): v for k, v in seen.items()}, pg.evaluate('() => window.__studio.stats().art.sprites.roles.walker')
        finally:
            browser.close()
            server.shutdown()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheEnginePlaysTheFramesByItself(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.moving, cls.moving_stats = watch(page(game(True)))
        cls.standing, cls.standing_stats = watch(page(game(False)))
        cls.plain, cls.plain_stats = watch(page(game(True), art=NO_SHEET))

    def test_a_role_that_moves_shows_the_frames_of_its_walk_one_after_the_other(self):
        self.assertGreaterEqual(len([k for k in self.moving if k >= 1]), 3, self.moving)            # at least three of the four frames were on the screen
        self.assertGreater(self.moving_stats['animated'], 10, self.moving_stats)
        self.assertEqual(self.moving_stats['sheets'], ['walk'])
        self.assertGreater(self.moving_stats['draws'], 10, self.moving_stats)                    # the frames count as the role's own draws (the probe's art_unused would otherwise fire)

    def test_a_role_that_stands_still_shows_its_idle_picture_and_no_frame(self):
        self.assertEqual([k for k in self.standing if k >= 1], [], self.standing)
        self.assertGreater(self.standing.get(0, 0), 10, self.standing)
        self.assertEqual(self.standing_stats['animated'], 0, self.standing_stats)

    def test_a_role_without_a_sheet_draws_exactly_as_before(self):
        self.assertEqual([k for k in self.plain if k >= 1], [], self.plain)
        self.assertGreater(self.plain.get(0, 0), 10, self.plain)
        self.assertEqual(self.plain_stats['animated'], 0)
        self.assertEqual(self.plain_stats['sheets'], [])


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheDirectionIsFollowedOnlyWhereThereIsASheet(unittest.TestCase):
    ASYMMETRIC = {SPRITE: two_halves((255, 0, 0), (0, 0, 255)), **{p: two_halves((255, 0, 0), (0, 0, 255)) for p in WALK}}

    def left_game(self):
        return game(True).replace("update: function (g, dt, input) { g.state.x = g.W * 0.2 + (g.steps * 3 % (g.W * 0.6)); }", self.LEFT)

    LEFT = LEFTWARD

    def test_a_role_without_a_sheet_is_never_turned_by_the_engine(self):
        s = sides(page(self.left_game(), art=NO_SHEET), self.ASYMMETRIC)
        self.assertLess(s['red'], s['blue'], s)                          # walking left, no sheet, no face option: drawn as it always was (red half on the left)

    def test_a_role_with_a_sheet_that_walks_left_is_turned_to_face_left(self):
        s = sides(page(self.left_game()), self.ASYMMETRIC)
        self.assertGreater(s['red'], s['blue'], s)                       # turned: the red half is now on the right

    def test_the_game_may_still_say_which_way_it_faces(self):
        s = sides(page(self.left_game().replace('face: undefined', 'face: 1')), self.ASYMMETRIC)
        self.assertLess(s['red'], s['blue'], s)                          # face: 1 given by the game wins over the way the role moved


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheProbeNamesASheetThatNeverPlayed(unittest.TestCase):
    def info(self, code, art=ART):
        r = P.probe_html(page(code, art=art), files=FILES, passes=('computer',))
        return r, r['measures']['computer'].get('art_info', [])

    def test_a_walker_that_moves_is_not_listed(self):
        r, info = self.info(game(True))
        self.assertEqual(info, [], r['findings'])

    def test_a_walker_that_stood_still_all_the_play_is_listed_as_information_and_not_as_a_finding(self):
        r, info = self.info(game(False))
        self.assertEqual(len(info), 1, info)
        self.assertIn('sheet_not_played: walker', info[0])
        self.assertNotIn('sheet_not_played', kinds(r))

    def test_a_game_that_draws_the_picture_itself_is_listed_too(self):
        r, info = self.info(game(True, draw="c.drawImage(g.sprite('walker'), g.state.x, g.H * 0.5, g.H * 0.3, g.H * 0.3);"))
        self.assertEqual(len(info), 1, (info, r['findings']))
        self.assertIn('walker', info[0])
