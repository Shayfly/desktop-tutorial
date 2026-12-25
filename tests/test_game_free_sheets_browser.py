"""The animation sheets in a real Chromium (step 1 of the animation, owner 2026-12-21): g.drawSprite plays the frames of a role's walk BY ITSELF, from the way the role moves between frames,
in a game that has never heard of any animation call; a role that stands still shows its idle picture; a role without a sheet draws exactly as before. The frames here are flat
colours so the canvas shows which one is on: the idle picture is red, the four frames cyan, yellow, magenta and orange. The probe says (info only) a role that has a sheet and was drawn
without a frame of it ever being played. Browser-only: runs in browser-python's `game-free` job. Mutations: tests/negative_controls/game_free_sheets.json (browser)."""
from __future__ import annotations

import functools
import http.server
import io
import os
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER, declared, kinds
from tests.test_game_free_browser import SAMPLES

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

    def test_a_walker_the_game_moves_itself_is_said_as_information_and_an_actor_is_not(self):
        """omni_prod/game_free/probe._outside_kit on the real kit: tests/test_game_kit_check.py has the rules."""
        art = {**ART, 'kinds': {'walker': 'enemy'}}
        own, _ = self.info(game(True), art)
        actor = (game(True).replace("g.state.x = g.W * 0.5; }", "g.state.p = Studio.actor(g, 'walker', { x: g.W * 0.5, y: g.H * 0.8, left: 100, right: g.W - 100 }); g.state.way = 1; g.state.x = 0; }")
                 .replace("g.state.x = g.W * 0.2 + (g.steps * 3 % (g.W * 0.6));", "var p = g.state.p; if (p.x > g.W - 120) g.state.way = -1; if (p.x < 120) g.state.way = 1; p.go(g.state.way); p.update(dt); g.state.x = p.x;")
                 .replace("g.drawSprite(c, 'walker', g.state.x, g.H * 0.8, g.H * 0.3, { shadow: false, face: undefined }, null);", "g.state.p.draw(c, g.H * 0.3);"))
        kit, _ = self.info(actor, art)
        said = own['measures']['computer'].get('kit_info')
        self.assertEqual(len(said or []), 1, own['measures']['computer'])
        self.assertIn('character_outside_kit: walker', said[0])
        self.assertNotIn('character_outside_kit', kinds(own))
        self.assertEqual((kit['findings'], kit['measures']['computer'].get('kit_info')), (own['findings'], None))

    def test_a_hero_that_moves_only_on_a_key_is_not_listed_either(self):
        r, info = self.info(SMALL.replace('__FACE__', ''))               # it stands until the probe presses a key: only a play that draws while it moves shows the walk
        self.assertEqual(info, [], r['findings'])

    def test_a_hero_stuck_at_the_left_wall_whose_left_key_changes_the_picture_is_not_listed(self):
        wall = (SMALL.replace('__FACE__', '').replace("g.state.x = g.W * 0.5;", "g.state.x = 0;")
                .replace("c.fillStyle = '#000000'; c.fillRect(", "c.fillStyle = g.state.dir < 0 ? '#202020' : '#000000'; c.fillRect("))       # left changes the picture and moves nothing
        r, info = self.info(wall)
        self.assertIn('left', r['measures']['computer']['inputs_that_change_the_picture'])
        self.assertEqual(info, [], r['findings'])

    def test_a_game_that_draws_the_picture_itself_is_listed_too(self):
        r, info = self.info(game(True, draw="c.drawImage(g.sprite('walker'), g.state.x, g.H * 0.5, g.H * 0.3, g.H * 0.3);"))
        self.assertEqual(len(info), 1, (info, r['findings']))
        self.assertIn('walker', info[0])


SMALL = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
         "theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, controls: { move: 'lr' }, init: function (g) { g.state.x = g.W * 0.5; g.state.dir = 1; }, "
         "update: function (g, dt, input) { g.state.x = Math.max(0, Math.min(g.W, g.state.x + input.x * 240 * dt)); if (input.x) g.state.dir = input.x < 0 ? -1 : 1; }, "
         "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); "
         "g.drawSprite(c, 'walker', g.state.x, g.H * 0.8, g.H * 0.3, { shadow: false__FACE__ }, null); } });")
_HERO_CALL = "A.character(c, p.x + p.w / 2, p.y + p.h,"


def hero_game(face: bool) -> str:
    """The hero sample with its code-drawn character replaced by the sheet role: the same level, the same physics, drawn by g.drawSprite with or without a face option."""
    code = SAMPLES['hero']
    i = code.index(_HERO_CALL)
    j = code.index('});', i) + 3
    return code[:i] + "g.drawSprite(c, 'walker', p.x + p.w / 2, p.y + p.h, 56, { shadow: false" + (', face: p.face' if face else '') + " }, null);" + code[j:]


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheSameGameGivesTheSamePictureTwice(unittest.TestCase):
    """The frame and the direction of a walker are a function of the game's state, not of the screen's refresh: the probe plays a game twice from the same seed with the same input and compares
    the pictures, and the animation loop keeps drawing between its calls. With the sheets on, the walk frame used to depend on that timing (tracks that lived outside the game, a call counter reset by
    g.frames): a deterministic game failed as 'nondeterministic' and sometimes 'input_ignored', on a machine of one core most of the time. Every pass of the probe, a game with and without the
    face option and a game of the hero's own level, with the sheets on and off, on ONE core (sched_setaffinity, the sandbox's 1.5 cores), REPEATS probes each."""
    REPEATS = 1           # a probe on one core takes ~20 s: one each in CI (the game-free step has a 22 minute limit); the check of 2026-12-22 ran six in every cell, with the sheets on and off (see the pull request)
    CELLS = {'small-no-face': SMALL.replace('__FACE__', ''), 'small-face': SMALL.replace('__FACE__', ', face: g.state.dir'),
             'hero-no-face': hero_game(False)}

    @classmethod
    def setUpClass(cls):
        cls.cpus = os.sched_getaffinity(0)
        os.sched_setaffinity(0, {min(cls.cpus)})

    @classmethod
    def tearDownClass(cls):
        os.sched_setaffinity(0, cls.cpus)

    def check(self, name, art, repeats=None):
        html = page(self.CELLS[name], art=art)
        for i in range(repeats or self.REPEATS):
            r = P.probe_html(html, files=FILES)
            bad = [f for f in r['findings'] if f.get('kind') in ('nondeterministic', 'input_ignored', 'page_error')]
            self.assertEqual(bad, [], (name, i, bad))

    def test_small_game_without_a_face_option_with_sheets(self):
        self.check('small-no-face', ART)

    def test_small_game_with_a_face_option_with_sheets(self):
        self.check('small-face', ART)

    def test_the_hero_level_without_a_face_option_with_sheets(self):
        self.check('hero-no-face', ART)

    def test_the_same_games_without_sheets(self):
        self.check('small-no-face', NO_SHEET, repeats=1)


_PLAYS = """async () => { const S = window.__studio, rafs = n => new Promise(res => { let k = 0; const f = () => (++k >= n ? res() : requestAnimationFrame(f)); requestAnimationFrame(f); });
  S.freeze(true); S.persist(false);
  const play = async wait => { S.start(); if (wait) await rafs(3); const out = S.sample(60, 3).map(x => x.h); return out; };
  const n0 = S.stats().art.sprites.roles.walker.animated, a = await play(false), n1 = S.stats().art.sprites.roles.walker.animated, b = await play(true), c = await play(false), d = await play(true);
  return { a, b, c, d, animated: n1 - n0 }; }"""

_WOBBLE = """async () => { const S = window.__studio, rafs = n => new Promise(res => { let k = 0; const f = () => (++k >= n ? res() : requestAnimationFrame(f)); requestAnimationFrame(f); });
  S.freeze(true); S.persist(false); S.start(); S.run(3, []); S.advance(1); const before = S.stats().art.sprites.roles.walker.animated; await rafs(1); S.advance(0);
  return { before, after: S.stats().art.sprites.roles.walker.animated }; }"""


_FRESH = """() => { const S = window.__studio; S.freeze(true); S.persist(false); S.start(); const before = S.stats().art.sprites.roles.walker.animated; S.advance(0);
  return { before, after: S.stats().art.sprites.roles.walker.animated }; }"""


def run_in_page(html, files, script):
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
            pg.click('#screen-btn')
            pg.wait_for_timeout(200)
            return pg.evaluate(script)
        finally:
            browser.close()
            server.shutdown()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheWalkFollowsTheGameAndNotTheRefresh(unittest.TestCase):
    """Deterministic checks of the same fact (the class above is the end-to-end proof, and a race): the pictures of a replay are the same whether or not the animation loop drew between the
    calls of the probe, a replay starts from clean tracks, the animation is still seen by a replay that draws more than once, and a second draw in the same step changes nothing."""

    @classmethod
    def setUpClass(cls):
        cls.plays = run_in_page(page(game(True)), FILES, _PLAYS)

    def test_a_replay_gives_the_same_pictures_whether_or_not_the_animation_loop_drew_in_between(self):
        r = self.plays
        self.assertEqual(r['a'], r['b'], 'the animation loop drew between start() and the first picture of the second play')
        self.assertEqual(r['a'], r['c'], 'a play after another play (the tracks of the first were still there)')
        self.assertEqual(r['a'], r['d'])

    def test_a_replay_that_draws_more_than_once_still_shows_the_frames_of_the_walk(self):
        self.assertGreater(self.plays['animated'], 10, self.plays)          # the frames drawn by the 20 pictures of ONE play (sample(60, 3)), counted by the engine

    def test_a_new_play_starts_from_clean_tracks(self):
        r = run_in_page(page(game(True)), FILES, _FRESH)         # the page played live for a while (its tracks hold the places of that play); start(), then the first draw of the new play
        self.assertEqual(r['after'], r['before'], r)              # the first draw of a play is a role that has not moved yet: its idle picture, not a frame

    def test_a_draw_in_the_same_step_does_not_count_as_a_move(self):
        r = run_in_page(page(game(True, draw="g.drawSprite(c, 'walker', g.state.x + (g.frames % 2) * 10, g.H * 0.8, g.H * 0.3, { shadow: false }, null);").replace(
            "g.state.x = g.W * 0.2 + (g.steps * 3 % (g.W * 0.6));", "g.state.x = g.W * 0.5;")), FILES, _WOBBLE)
        self.assertEqual(r['after'], r['before'], r)            # the picture moved by 10 px between two draws of the SAME step (the refresh, not the game): that is not a step of the walk


POSE_FILES = {'assets/148ai-sprite-hero.png': png(IDLE), 'assets/148ai-sprite-hero-walk-a.png': png((0, 100, 0)), 'assets/148ai-sprite-hero-walk-b.png': png((0, 0, 120)),
              'assets/148ai-sprite-hero-jump.png': png((255, 255, 255)), 'assets/148ai-sprite-hero-action.png': png((128, 128, 128))}
ACTION_COLORS = [(0, 128, 255), (128, 255, 0), (255, 0, 128), (128, 0, 255)]
HERO_WALK = [f'assets/148ai-sheet-hero-walk-{i}.png' for i in range(4)]
HERO_ACTION = [f'assets/148ai-sheet-hero-action-{i}.png' for i in range(4)]
HERO_SHEETS = {**{p: png(c) for p, c in zip(HERO_WALK, COLORS)}, **{p: png(c) for p, c in zip(HERO_ACTION, ACTION_COLORS)}}
POSE_SPRITES = {'hero': 'assets/148ai-sprite-hero.png', 'hero-walk-a': 'assets/148ai-sprite-hero-walk-a.png', 'hero-walk-b': 'assets/148ai-sprite-hero-walk-b.png',
                'hero-jump': 'assets/148ai-sprite-hero-jump.png', 'hero-action': 'assets/148ai-sprite-hero-action.png'}
POSE_ART = {'sprites': POSE_SPRITES, 'sheets': {'hero': {'walk': HERO_WALK, 'action': HERO_ACTION}}}
POSE_ART_NO_SHEETS = {'sprites': POSE_SPRITES}
# The hero as the model writes it (builder.py: g.drawSprite(c, g.poseRole(hero, state, t), x, feetY, h, {face}, fallback)): 50 steps each walking right, standing, acting, jumping (still
# moving right) and acting again.
_ST_DEFAULT = "['walk', 'idle', 'action', 'jump', 'action'][Math.floor(n / 50) % 5]"


def pose_game(state=_ST_DEFAULT, nest=False, move=True):
    """The hero as the model writes it, its state given by the expression `state` of the step n (and g.state.x moves right in walk and jump)."""
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
            "theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' }, init: function (g) { g.state.x = g.W * 0.2; g.state.n = 0; g.state.st = 'walk'; }, "
            "update: function (g, dt, input) { var n = g.state.n++; g.state.st = " + state + "; if (" + ("g.state.st === 'walk' || g.state.st === 'jump'" if move else 'false') + ") g.state.x += 3; }, "
            "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); "
            "g.drawSprite(c, " + ("g.poseRole(g.poseRole('hero', 'idle', g.time), g.state.st, g.time)" if nest else "g.poseRole('hero', g.state.st, g.time)") + ", g.state.x, g.H * 0.8, g.H * 0.3, { shadow: false }, null); } });")


POSE_GAME = pose_game()
_CLASSES = [('idle', IDLE), ('walk-a', (0, 100, 0)), ('walk-b', (0, 0, 120)), ('jump', (255, 255, 255)), ('action-pose', (128, 128, 128)),
            *[(f'walk-sheet-{i}', c) for i, c in enumerate(COLORS)], *[(f'action-sheet-{i}', c) for i, c in enumerate(ACTION_COLORS)]]
_POSE_RUN = """([classes, step, total]) => { const S = window.__studio, cv = document.getElementById('game'), x = cv.getContext('2d'), out = [];
  S.freeze(true); S.persist(false); S.start();
  for (let i = 0; i < total; i += step) { S.advance(step); const d = x.getImageData(0, 0, cv.width, cv.height).data, n = classes.map(() => 0);
    for (let p = 0; p < d.length; p += 4) for (let k = 0; k < classes.length; k++) { const q = classes[k][1]; if (Math.abs(d[p] - q[0]) < 30 && Math.abs(d[p + 1] - q[1]) < 30 && Math.abs(d[p + 2] - q[2]) < 30 && d[p + 3] > 200) n[k]++; }
    let best = -1, top = 400; n.forEach((v, k) => { if (v > top) { top = v; best = k; } }); out.push(best < 0 ? 'none' : classes[best][0]); }
  return out; }"""


def poses(art, files=None, game=None, step=1, total=250, classes=None, base=None, script=None, viewport=(480, 300), init=None):
    files = {**(POSE_FILES if base is None else base), **(HERO_SHEETS if files is None else files)}
    from playwright.sync_api import sync_playwright
    html = page(game or POSE_GAME, art=art)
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
            pg = browser.new_page(viewport={'width': viewport[0], 'height': viewport[1]})
            if init:
                pg.add_init_script(init)
            pg.goto(f'http://127.0.0.1:{server.server_address[1]}/index.html')
            pg.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
            pg.click('#screen-btn')
            pg.wait_for_timeout(500)
            return pg.evaluate(script or _POSE_RUN, [[[n, list(c)] for n, c in (classes or _CLASSES)], step, total])
        finally:
            browser.close()
            server.shutdown()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheHeroOfThePosesPlaysItsSheets(unittest.TestCase):
    """A hero drawn the way the model is told to draw it (g.poseRole, then g.drawSprite): with its sheets loaded, walk plays the walk sheet, action the action sheet from its first frame,
    idle and jump never show a frame of a walk; without a sheet, or when its pictures did not load, every state draws the picture poseRole gave before the sheets."""

    @classmethod
    def setUpClass(cls):
        cls.sheets = poses(POSE_ART)
        cls.plain = poses(POSE_ART_NO_SHEETS, files={})
        cls.broken = poses(POSE_ART, files={})                  # the sheets are declared and their files are not there
        cls.nojump = poses({'sprites': {k: v for k, v in POSE_SPRITES.items() if k != 'hero-jump'}, 'sheets': POSE_ART['sheets']}, files={**HERO_SHEETS})     # no jump picture: the standing hero is drawn

    def phase(self, run, n):
        return run[n * 50: (n + 1) * 50]

    def test_walking_plays_the_walk_sheet_and_never_a_pose_picture(self):
        walk = self.phase(self.sheets, 0)
        self.assertTrue(all(c.startswith('walk-sheet-') for c in walk), walk)
        self.assertGreaterEqual(len({c for c in walk}), 3, walk)

    def test_stopping_shows_the_standing_picture_at_once(self):
        self.assertEqual(set(self.phase(self.sheets, 1)), {'idle'}, self.phase(self.sheets, 1))

    def test_an_action_plays_its_sheet_from_the_first_frame(self):
        act = self.phase(self.sheets, 2)
        self.assertEqual(act[0], 'action-sheet-0', act)
        self.assertTrue(all(c.startswith('action-sheet-') for c in act), act)
        self.assertGreaterEqual(len({c for c in act}), 3, act)

    def test_a_jump_shows_the_jump_picture_and_no_walk(self):
        self.assertEqual(set(self.phase(self.sheets, 3)), {'jump'}, self.phase(self.sheets, 3))

    def test_a_second_action_plays_from_its_first_frame_again(self):
        again = self.phase(self.sheets, 4)
        self.assertEqual(again[0], 'action-sheet-0', again)

    def test_a_jump_with_no_jump_picture_shows_the_standing_hero_and_not_a_walk_in_the_air(self):
        self.assertEqual(set(self.phase(self.nojump, 3)), {'idle'}, self.phase(self.nojump, 3))      # it keeps moving right while it jumps

    def test_without_a_sheet_every_state_draws_the_picture_it_always_did(self):
        self.assertTrue(all(c in ('walk-a', 'walk-b') for c in self.phase(self.plain, 0)), self.phase(self.plain, 0))
        self.assertEqual(set(self.phase(self.plain, 1)), {'idle'})
        self.assertEqual(set(self.phase(self.plain, 2)), {'action-pose'})
        self.assertEqual(set(self.phase(self.plain, 3)), {'jump'})

    def test_a_sheet_whose_pictures_did_not_load_changes_nothing(self):
        self.assertEqual(self.broken, self.plain)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TwoCharactersOfOneRoleKeepTheirOwnTrack(unittest.TestCase):
    """One role drawn twice in a frame, one walking and one standing: the one that stands never shows a frame of a walk (a track per draw, not per role)."""

    def test_the_one_that_stands_stays_idle(self):
        two = ("g.drawSprite(c, 'walker', g.state.x, g.H * 0.8, g.H * 0.3, { shadow: false }, null); "
               "g.drawSprite(c, 'walker', g.W * 0.9, g.H * 0.8, g.H * 0.3, { shadow: false }, null);")
        got = run_in_page(page(game(True, draw=two)), FILES, _STANDER)
        self.assertEqual(got['seen'], [0], got)                  # at the right edge only the idle picture (class 0) is ever on the canvas, whatever the walker beside it does
        self.assertGreater(got['walkerFrames'], 5, got)


_STANDER = """() => { const S = window.__studio, cv = document.getElementById('game'), x = cv.getContext('2d'); S.freeze(true); S.persist(false); S.start();
  const seen = new Set(); let frames = 0;
  for (let i = 0; i < 80; i++) { S.advance(1); const w = cv.width, h = cv.height, d = x.getImageData(Math.floor(w * 0.8), 0, w - Math.floor(w * 0.8), h).data;
    const hit = [[255, 0, 0], [0, 255, 255], [255, 255, 0], [255, 0, 255], [255, 128, 0]].map(q => { let n = 0; for (let p = 0; p < d.length; p += 4) if (Math.abs(d[p] - q[0]) < 30 && Math.abs(d[p + 1] - q[1]) < 30 && Math.abs(d[p + 2] - q[2]) < 30 && d[p + 3] > 200) n++; return n; });
    hit.forEach((n, k) => { if (n > 400) seen.add(k); }); }
  frames = S.stats().art.sprites.roles.walker.animated; return { seen: Array.from(seen).sort(), walkerFrames: frames }; }"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheActionPlaysWhateverTheRateOfDraws(unittest.TestCase):
    """The probe's sample() draws every 3rd step and a slow phone every 2nd: the action goes on from where it was, and starts again only when it is a new action."""

    def frames(self, state, step, total):
        return poses(POSE_ART, game=pose_game(state), step=step, total=total)

    def test_a_long_action_plays_all_its_frames_at_every_rate_of_draws(self):
        for step in (1, 2, 3):
            got = self.frames("'action'", step, 60)
            seen = {c for c in got if c.startswith('action-sheet-')}
            self.assertGreaterEqual(len(seen), 3, (step, got))                      # not stuck on the first frame

    def test_a_new_action_after_one_step_of_something_else_starts_from_its_first_frame(self):
        got = self.frames("n < 26 ? 'action' : n === 26 ? 'idle' : 'action'", 1, 50)
        self.assertEqual(got[26], 'idle', got)
        self.assertEqual(got[27], 'action-sheet-0', got)
        self.assertNotEqual(got[25], 'action-sheet-0', got)                          # the first action had gone on (an action that went on would be at its 4th frame here, not its first)

    def test_a_new_action_after_a_jump_with_its_own_picture_starts_from_its_first_frame(self):
        got = self.frames("n < 26 ? 'action' : n === 26 ? 'jump' : 'action'", 1, 50)
        self.assertEqual(got[26], 'jump', got)
        self.assertEqual(got[27], 'action-sheet-0', got)
        self.assertNotEqual(got[25], 'action-sheet-0', got)

    def test_the_pictures_are_measured_when_they_are_in_and_not_in_the_middle_of_the_game(self):
        n = poses(BODY_ART, files=BODY_FILES, base={}, game=pose_game("'idle'", move=False), total=1,
                  script="() => window.__gid", init="window.__gid = 0; const o = CanvasRenderingContext2D.prototype.getImageData; CanvasRenderingContext2D.prototype.getImageData = function (...a) { window.__gid++; return o.apply(this, a); };")
        self.assertGreaterEqual(n, 10, n)          # the standing picture, 4 + 4 sheet frames and the jump picture, all before the first jump or strike

    def test_an_action_not_drawn_for_more_than_a_dozen_steps_starts_again(self):
        got = self.frames("'action'", 20, 100)
        self.assertEqual(set(got), {'action-sheet-0'}, got)

    def test_the_strike_shows_by_the_fourth_step_of_an_action(self):
        got = self.frames("n < 20 ? 'idle' : 'action'", 1, 40)
        self.assertEqual(got[20], 'action-sheet-0', got)
        self.assertIn('action-sheet-1', got[20:25], got)

    def test_the_answer_of_poseRole_given_to_poseRole_again_still_plays_the_walk(self):
        got = poses(POSE_ART, game=pose_game("'walk'", nest=True), total=40)
        self.assertTrue(all(c.startswith('walk-sheet-') for c in got), got)


def figure(size, boxes) -> bytes:
    """A synthetic character: a transparent picture of `size` with the coloured rectangles `boxes` [(x0, y0, x1, y1, colour)]."""
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for x0, y0, x1, y1, colour in boxes:
        d.rectangle((x0, y0, x1 - 1, y1 - 1), fill=colour + (255,))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


TORSO, ARM, FOOT = (255, 0, 0), (0, 255, 0), (0, 0, 255)
# One body (a torso 60 x 120, an arm 20 x 60 hanging beside it, a foot 30 x 10 that sticks out in two walk frames, the same arm raised above the head in the action frames), drawn by Google at a
# different size in each picture (the walk sheet at 85%, the action sheet at 115% of the standing picture): the standing picture keeps a margin of 10% all round, the frames of a sheet are cut
# to the union of their figures.
def _body(f, arm, foot=False, wide=False, sword=False):
    t = (round(60 * f), round(120 * f)); a = (round(20 * f), round(60 * f)); ft = (round(30 * f), round(10 * f))
    if arm == 'raised':
        boxes = [(0, a[1], t[0], a[1] + t[1], TORSO), (round(20 * f), 0, round(20 * f) + a[0], a[1], ARM)]
        if sword:          # a blade out to the right of the torso, as a kick or a sword is: it widens the box on one side only
            boxes.append((t[0], a[1] + round(40 * f), t[0] + round(40 * f), a[1] + round(40 * f) + round(8 * f), FOOT))
        return (t[0] + (round(40 * f) if sword else 0), a[1] + t[1]), boxes
    ax = a[0]
    boxes = [(ax, 0, ax + t[0], t[1], TORSO), (0, round(10 * f), ax, round(10 * f) + a[1], ARM)]
    size = (ax + t[0] + (ft[0] if (foot or wide) else 0), t[1])
    if foot:
        boxes.append((ax + t[0], t[1] - ft[1], ax + t[0] + ft[0], t[1], FOOT))
    return size, boxes


def _pad(size, boxes, share):      # a margin of `share` of the figure's size on every side
    mx, my = round(size[0] * share), round(size[1] * share)
    return (size[0] + 2 * mx, size[1] + 2 * my), [(x0 + mx, y0 + my, x1 + mx, y1 + my, c) for x0, y0, x1, y1, c in boxes]


BODY_FILES = {
    'assets/148ai-sprite-hero.png': figure(*_pad(*_body(1.0, 'down'), 0.10)),
    **{f'assets/148ai-sheet-hero-walk-{i}.png': figure(*_body(0.85, 'down', foot=(i % 2 == 0), wide=True)) for i in range(4)},
    **{f'assets/148ai-sheet-hero-action-{i}.png': figure(*_body(1.15, 'raised', sword=(i % 2 == 1))) for i in range(4)},
    'assets/148ai-sprite-hero-jump.png': figure(*_pad(*_body(0.7, 'down'), 0.25))}      # the jump picture: smaller and with a wider margin than the standing one
BODY_ART = {'sprites': {'hero': 'assets/148ai-sprite-hero.png', 'hero-jump': 'assets/148ai-sprite-hero-jump.png'}, 'sheets': {'hero': {'walk': [f'assets/148ai-sheet-hero-walk-{i}.png' for i in range(4)],
                                                                                     'action': [f'assets/148ai-sheet-hero-action-{i}.png' for i in range(4)]}}}
_BODY_RUN = """([classes, step, total]) => { const S = window.__studio, cv = document.getElementById('game'), x = cv.getContext('2d'), out = [];
  S.freeze(true); S.persist(false); S.start();
  for (let i = 0; i < total; i += step) { S.advance(step); const w = cv.width, h = cv.height, d = x.getImageData(0, 0, w, h).data; let top = -1, bottom = -1;
    let sx = 0, an = 0;
    for (let y = 0; y < h; y++) { let n = 0; for (let X = 0; X < w; X++) { const p = (y * w + X) * 4; if (d[p] > 200 && d[p + 1] < 60 && d[p + 2] < 60) n++; if (Math.max(d[p], d[p + 1], d[p + 2]) > 200) { sx += X; an++; } } if (n > 3) { if (top < 0) top = y; bottom = y; } }
    out.push([top, bottom, an ? sx / an : -1]); }
  return out; }"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheBodyKeepsItsSizeFromOneStateToTheNext(unittest.TestCase):
    """The standing picture has a margin, a walk frame a foot out, an action frame a hand raised above the head: the body (the torso here) is drawn as tall in all three and its feet
    are on the same row, whatever the box of each picture."""

    @classmethod
    def setUpClass(cls):
        got = poses(BODY_ART, files=BODY_FILES, base={}, game=pose_game("n < 40 ? 'walk' : n < 80 ? 'idle' : n < 120 ? 'action' : 'jump'", move=False), total=160, script=_BODY_RUN, viewport=(1200, 700))
        cls.states = {name: [g for g in got[a:b] if g[0] >= 0] for name, (a, b) in {'walk': (5, 40), 'idle': (45, 80), 'action': (85, 120), 'jump': (125, 160)}.items()}

    def height(self, name):
        return sorted(g[1] - g[0] + 1 for g in self.states[name])[len(self.states[name]) // 2]

    def test_the_body_is_as_tall_in_walk_idle_action_and_jump_within_three_percent(self):
        hs = {n: self.height(n) for n in self.states}
        self.assertTrue(all(h > 100 for h in hs.values()), hs)
        self.assertLessEqual((max(hs.values()) - min(hs.values())) / max(hs.values()), 0.03, hs)

    def test_the_feet_are_on_the_same_row_in_all_four(self):
        feet = {n: sorted(g[1] for g in self.states[n])[len(self.states[n]) // 2] for n in self.states}
        self.assertLessEqual(max(feet.values()) - min(feet.values()), 2, feet)

    def test_the_jump_picture_is_drawn_at_the_size_of_the_standing_one(self):
        hs = {n: self.height(n) for n in ('idle', 'jump')}
        self.assertLessEqual(abs(hs['idle'] - hs['jump']) / hs['idle'], 0.03, hs)          # it was 20% smaller: its box kept its margin

    def test_a_blade_on_one_side_does_not_slide_the_body(self):
        mid = {n: sorted(g[2] for g in self.states[n])[len(self.states[n]) // 2] for n in self.states}
        self.assertLessEqual(max(mid.values()) - min(mid.values()), 4, mid)          # the middle of the figure on the screen: without the symmetric box the action's blade moved it by 20 px
