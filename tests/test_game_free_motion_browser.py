"""Google's videos in a real Chromium: g.drawSprite plays the strip of the motion the GAME names (g.poseRole), draws a role with a motion by its frames only (no tilt, no bob, no scale from the
code), holds the last frame of a motion that plays once, and a live background that cannot play leaves the stage picture. The frames are flat colours so the canvas shows which one is on.
Browser-only (browser-python's `game-free` job). Mutations: tests/negative_controls/game_free_motion.json (browser)."""
from __future__ import annotations

import functools
import http.server
import io
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from omni_prod import game_motion as GM
from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER, declared

IDLE = (255, 0, 0)
WALK = [(0, 255, 255), (255, 255, 0), (255, 0, 255), (255, 128, 0)]
HIT = [(0, 0, 255), (0, 255, 0)]
FW = FH = 64


def strip(colors) -> bytes:
    im = Image.new('RGBA', (FW * len(colors), FH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, c in enumerate(colors):
        d.rectangle((i * FW + 8, 8, i * FW + FW - 8, FH - 1), fill=c + (255,))
    out = io.BytesIO()
    im.save(out, format='WEBP', lossless=True)
    return out.getvalue()


def still(color, size=(128, 128)) -> bytes:
    im = Image.new('RGBA', size, color + (255,))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def entry(motion, n, loop):
    return {'path': f'assets/148ai-motion-hero-{motion}.webp', 'frames': n, 'fw': FW, 'fh': FH, 'fps': 10, 'loop': loop, 'src_h': 100}


SPRITE = 'assets/148ai-sprite-hero.png'
FILES = {SPRITE: still(IDLE), 'assets/148ai-motion-hero-walk.webp': strip(WALK), 'assets/148ai-motion-hero-hit.webp': strip(HIT)}
ART = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'motions': {'hero': {'walk': entry('walk', 4, True), 'hit': entry('hit', 2, False)}}}
NO_MOTION = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}}


def game(state, extra=''):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, "
            "controls: { pointer: 'drag' }, init: function (g) {}, update: function (g, dt, input) {}, draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); "
            f"g.drawSprite(c, g.poseRole('hero', '{state}', g.time), g.W * 0.5, g.H * 0.8, g.H * 0.3, {{ shadow: false {extra} }}, null); }} }});")


def page(code, art=ART):
    return assemble.build_page(declared(code), title='t', lang='en', art=art)


_SAMPLE = """(colors) => new Promise(res => { const cv = document.getElementById('game'), x = cv.getContext('2d'), seen = {}; let n = 0;
  const t = setInterval(() => { const w = cv.width, h = cv.height, d = x.getImageData(0, 0, w, h).data, c = {};
    for (let i = 0; i < d.length; i += 4) for (let k = 0; k < colors.length; k++) { const q = colors[k]; if (Math.abs(d[i] - q[0]) < 30 && Math.abs(d[i + 1] - q[1]) < 30 && Math.abs(d[i + 2] - q[2]) < 30 && d[i + 3] > 20) c[k] = (c[k] || 0) + 1; }
    Object.keys(c).forEach(k => { if (c[k] > 300) seen[k] = (seen[k] || 0) + 1; });
    if (++n >= 30) { clearInterval(t); res(seen); } }, 55); })"""


def run(html, files, colors, seconds_before=0, js=None):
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
        errors = []
        try:
            pg = browser.new_page(viewport={'width': 1200, 'height': 700})
            pg.on('pageerror', lambda e: errors.append(str(e)))
            pg.goto(f'http://127.0.0.1:{server.server_address[1]}/index.html')
            pg.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
            pg.wait_for_timeout(500)
            pg.click('#screen-btn')
            if seconds_before:
                pg.wait_for_timeout(int(seconds_before * 1000))
            seen = pg.evaluate(js or _SAMPLE, [list(c) for c in colors])
            if js:
                return seen
            return {int(k): v for k, v in seen.items()}, pg.evaluate('() => window.__studio.stats().art.sprites.roles.hero'), errors
        finally:
            browser.close()
            server.shutdown()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheEnginePlaysTheMotionOfTheState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.walk = run(page(game('walk')), FILES, [IDLE] + WALK)
        cls.idle = run(page(game('idle')), FILES, [IDLE] + WALK)                      # no idle video: the standing picture
        cls.hit = run(page(game('hit')), FILES, [IDLE] + HIT, seconds_before=0.6)    # plays once, then holds its last frame
        cls.plain = run(page(game('walk'), art=NO_MOTION), FILES, [IDLE] + WALK)
        cls.tilt = run(page(game('walk', ', rot: 0.7, sy: 0.4, bob: 9')), FILES, [IDLE] + WALK)

    def test_the_walk_state_plays_the_frames_of_the_walk_video_one_after_the_other(self):
        seen, stats, errors = self.walk
        self.assertGreaterEqual(len([k for k in seen if k >= 1]), 3, seen)
        self.assertEqual(errors, [])
        self.assertGreater(stats['animated'], 10, stats)

    def test_a_state_with_no_video_shows_the_standing_picture_and_no_frame(self):
        seen, stats, _ = self.idle
        self.assertEqual([k for k in seen if k >= 1], [], seen)
        self.assertGreater(seen.get(0, 0), 10, seen)

    def test_a_motion_that_plays_once_holds_its_last_frame(self):
        seen, _, _ = self.hit
        self.assertGreater(seen.get(2, 0), 20, seen)           # the last frame (green) is on in nearly every sample
        self.assertEqual(seen.get(0, 0), 0, seen)

    def test_a_role_with_no_motion_draws_exactly_as_before(self):
        seen, _, _ = self.plain
        self.assertEqual([k for k in seen if k >= 1], [], seen)
        self.assertGreater(seen.get(0, 0), 10, seen)

    def test_the_code_adds_no_tilt_scale_or_bob_to_a_role_that_has_a_motion(self):
        a, b = self.walk[0], self.tilt[0]
        self.assertEqual(sorted(k for k in a if k >= 1), sorted(k for k in b if k >= 1))

    def test_a_rival_a_boss_and_a_non_player_character_that_stand_play_their_standing_video(self):
        """The owner 2026-12-23: it plays when the game says "idle", when the game says nothing and the character does not move, and for a state with no video of its own."""
        for kind in ('enemy', 'boss', 'npc'):
            art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': kind}, 'video_on': True, 'motions': {'hero': {'idle': entry('idle', 4, True)}}}
            files = {SPRITE: still(IDLE), 'assets/148ai-motion-hero-idle.webp': strip(WALK)}
            for code in (game('idle'), game('idle').replace("g.poseRole('hero', 'idle', g.time)", "'hero'"), game('jump')):
                seen, stats, errors = run(page(code, art=art), files, [IDLE] + WALK)
                self.assertEqual(errors, [], (kind, errors))
                self.assertGreaterEqual(len([k for k in seen if k >= 1]), 3, (kind, seen))
                self.assertEqual(seen.get(0, 0), 0, (kind, seen))


_BOX = """() => { const cv = document.getElementById('game'), x = cv.getContext('2d'), w = cv.width, h = cv.height, d = x.getImageData(0, 0, w, h).data; let x0 = w, x1 = 0, y0 = h, y1 = 0;
  for (let i = 0; i < d.length; i += 4) { if (d[i] > 40 || d[i + 1] > 40 || d[i + 2] > 40) { const px = (i / 4) % w, py = Math.floor(i / 4 / w); if (px < x0) x0 = px; if (px > x1) x1 = px; if (py < y0) y0 = py; if (py > y1) y1 = py; } }
  return [x0, y0, x1, y1]; }"""


def box(html, files):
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
            pg.wait_for_timeout(500)
            pg.click('#screen-btn')
            pg.wait_for_timeout(300)
            return pg.evaluate(_BOX)
        finally:
            browser.close()
            server.shutdown()


def halves(n=1, size=(64, 64)) -> Image.Image:
    """A figure whose left half is cyan and right half is yellow: the way it is drawn shows."""
    im = Image.new('RGBA', (size[0] * n, size[1]), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i in range(n):
        d.rectangle((i * size[0] + 8, 8, i * size[0] + size[0] // 2, size[1] - 1), fill=WALK[0] + (255,))
        d.rectangle((i * size[0] + size[0] // 2, 8, i * size[0] + size[0] - 8, size[1] - 1), fill=WALK[1] + (255,))
    return im


def encoded(im, kind) -> bytes:
    out = io.BytesIO()
    im.save(out, format=kind, **({'lossless': True} if kind == 'WEBP' else {}))
    return out.getvalue()


_SIDES = """(colors) => { const cv = document.getElementById('game'), d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
  return colors.map(q => { let sum = 0, n = 0; for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - q[0]) < 30 && Math.abs(d[i + 1] - q[1]) < 30 && Math.abs(d[i + 2] - q[2]) < 30) { sum += (i / 4) % cv.width; n += 1; } return n ? sum / n : null; }); }"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ARoleNamedInMirrorIsDrawnFlipped(unittest.TestCase):
    """The owner 2026-12-28: a picture that faces the wrong way is corrected in a game that exists, by one line of the definition."""

    def sides(self, state, mirror):
        files = {SPRITE: encoded(halves(size=(128, 128)), 'PNG'), 'assets/148ai-motion-hero-walk.webp': encoded(halves(4), 'WEBP')}
        code = game(state)
        if mirror:
            code = code.replace("controls: { pointer: 'drag' },", "controls: { pointer: 'drag' }, mirror: ['hero'],")
        cyan, yellow = run(page(code, art={**ART, 'motions': {'hero': {'walk': ART['motions']['hero']['walk']}}}), files, WALK[:2], js=_SIDES, seconds_before=1.0)          # a second: the first frames after the press are not drawn yet on a busy machine
        return yellow - cyan

    def test_the_video_frames_and_the_standing_picture_are_both_flipped(self):
        for state in ('walk', 'idle'):          # idle has no video here: the standing picture
            with self.subTest(state=state):
                self.assertGreater(self.sides(state, False), 10)
                self.assertLess(self.sides(state, True), -10)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ACharacterWhoseMotionsAllFailedStandsInsteadOfBreakingTheGame(unittest.TestCase):
    """The model is told the states strike-a, hit, win...: with Google's video on, a role none of whose motions came back (all refused, or the cap ended before it) is drawn standing, never an error (review of #905, B2)."""
    ART = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'video_on': True, 'motions': {}}

    def test_a_state_of_the_motions_with_no_motion_draws_the_standing_picture(self):
        for state in ('strike-a', 'hit', 'win', 'attack'):
            seen, _, errors = run(page(game(state), art=self.ART), FILES, [IDLE])
            self.assertEqual(errors, [], (state, errors))
            self.assertGreater(seen.get(0, 0), 10, (state, seen))

    def test_a_move_that_was_refused_or_dropped_is_drawn_standing(self):
        seen, _, errors = run(page(game('dive'), art=self.ART), FILES, [IDLE])
        self.assertEqual(errors, [])
        self.assertGreater(seen.get(0, 0), 10, seen)

    def test_a_hit_named_once_gives_way_to_the_walk(self):
        """A hit named once while the character keeps walking shows briefly and the walk takes over: it does not slide in the hit pose."""
        art = {**ART, 'video_on': True, 'motions': {'hero': {'walk': entry('walk', 4, True), 'hit': {**entry('hit', 2, False), 'fps': 1}}}}
        moving = pressed("g.state.n ? (g.state.n++, 'walk') : (g.state.n = 1, 'hit')").replace('g.W * 0.5, g.H * 0.8', 'g.W * 0.2 + (g.state.n || 0), g.H * 0.8')
        seen, _, errors = run(page(moving, art=art), FILES, HIT, seconds_before=0.6)
        self.assertEqual(errors, [])
        self.assertLess(sum(seen.values()), 5, seen)

    def test_without_video_a_state_that_is_not_a_pose_is_still_an_error(self):
        _, _, errors = run(page(game('strike-a'), art=NO_MOTION), FILES, [IDLE])
        self.assertTrue(any('state must be idle, walk, jump or action' in e for e in errors), errors)

    def test_punch_named_once_is_played_to_its_end_although_the_game_walks_at_once(self):
        """The owner 2026-12-24: a punch that shows nothing. The strike is one second long (2 frames at 2 a second) and the game names it on ONE step only, then walks."""
        seen, _, errors = run(page(pressed("g.state.n ? (g.state.n++, 'walk') : (g.state.n = 1, 'punch')"), art=P_ART), P_FILES, PUNCH)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(seen.get(0, 0) + seen.get(1, 0), 5, seen)

    def test_run_with_no_run_video_walks_and_a_move_with_no_video_is_not_an_error(self):
        seen, _, errors = run(page(pressed("'run'"), art=P_ART), P_FILES, WALK)
        self.assertEqual(errors, [])
        self.assertGreater(sum(seen.values()), 10, seen)
        for state in ('dive', 'crouch', 'get-up', 'kick'):
            _, _, errors = run(page(pressed(f"'{state}'"), art=P_ART), P_FILES, [IDLE])
            self.assertEqual(errors, [], (state, errors))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class NoCodeAnimationOnACharacterWithAMotion(unittest.TestCase):
    def test_the_drawn_box_is_the_same_with_and_without_rot_sy_and_bob_from_the_game(self):
        flat = box(page(game('hit')), FILES)
        tilted = box(page(game('hit', ', rot: 0.7, sy: 0.4, bob: 9')), FILES)
        self.assertEqual(flat, tilted)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ALiveBackgroundThatCannotPlayLeavesThePicture(unittest.TestCase):
    def test_the_stage_picture_is_drawn_when_the_video_is_not_a_video(self):
        art = {'stages': ['assets/148ai-stage-0.png'], 'live': ['assets/148ai-live-0.mp4'], 'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}}
        files = {SPRITE: still(IDLE, (8, 8)), 'assets/148ai-stage-0.png': still((0, 128, 255), (320, 180)), 'assets/148ai-live-0.mp4': b'not a video at all'}
        html = page("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, init: function (g) {}, update: function (g, dt, i) {}, "
                    "draw: function (g, c) { var im = g.stage(0); if (im) c.drawImage(im, 0, 0, im.naturalWidth, im.naturalHeight, 0, 0, g.W, g.H); } });", art)
        seen, _, errors = run(html, files, [(0, 128, 255)])
        self.assertGreater(seen.get(0, 0), 10, seen)
        self.assertEqual(errors, [])


def _loop_mp4() -> bytes:
    from tests.test_game_motion import mp4_of
    frames = [Image.new('RGB', (320, 180), (255, 0, 0)) for _ in range(48)]
    return GM.platform_mp4(mp4_of(frames, 24), seconds=2.0, label='test')


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ALiveBackgroundThatPlaysIsDrawnInPlaceOfThePicture(unittest.TestCase):
    ART = {'stages': ['assets/148ai-stage-0.png'], 'live': ['assets/148ai-live-0.mp4'], 'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}}
    CODE = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, init: function (g) {}, update: function (g, dt, i) {}, "
            "draw: function (g, c) { var im = g.stage(0); if (im) c.drawImage(im, 0, 0, im.naturalWidth, im.naturalHeight, 0, 0, g.W, g.H); } });")

    def test_the_playing_video_replaces_the_picture_on_the_canvas_and_the_ground_line_is_the_pictures(self):
        files = {SPRITE: still(IDLE, (8, 8)), 'assets/148ai-stage-0.png': still((0, 128, 255), (320, 180)), 'assets/148ai-live-0.mp4': _loop_mp4()}
        seen, _, errors = run(page(self.CODE, self.ART), files, [(0, 128, 255), (255, 0, 0)], seconds_before=1.0)
        self.assertGreater(seen.get(1, 0), 10, seen)           # the red video is on the canvas
        self.assertEqual(errors, [])


def _moving_loop_mp4() -> bytes:
    from tests.test_game_motion import mp4_of
    n = 48
    frames = []
    for i in range(n):
        im = Image.new('RGB', (320, 180), (0, 60, 160))
        ImageDraw.Draw(im).rectangle((int(260 * abs(((i / n) * 2) % 2 - 1)), 20, int(260 * abs(((i / n) * 2) % 2 - 1)) + 50, 90), fill=(250, 220, 0))
        frames.append(im)
    return GM.platform_mp4(mp4_of(frames + [frames[0]], 24), seconds=2.0, label='test')


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AMovingLiveBackgroundDoesNotMakeTheProbeSeeAGameThatChangesByItself(unittest.TestCase):
    """The probe replays a play twice and compares the canvas (free_probe: nondeterministic, input_ignored); a playing background must not be in the compared canvas (review of #905, blocker 1)."""
    def test_two_replays_of_a_game_with_a_moving_live_background_give_the_same_picture(self):
        from tests import test_game_free_browser as FB
        code = FB.declared(FB.game(update='g.state.x += input.x * 3;', extra='controls: { pointer: "drag", move: "lr" },',
                                    draw="var im = g.stage(0); if (im) c.drawImage(im, 0, 0, im.naturalWidth, im.naturalHeight, 0, 0, g.W, g.H); c.fillStyle = g.theme.accent; c.fillRect(g.state.x, 100, 80, 80);"))
        live = [] if __import__('os').environ.get('GV_NOLIVE') else ['assets/148ai-live-0.mp4']
        art = {'stages': ['assets/148ai-stage-1.png'], 'live': live} if live else {'stages': ['assets/148ai-stage-1.png']}
        files = {'assets/148ai-stage-1.png': still((0, 60, 160), (320, 180)), 'assets/148ai-live-0.mp4': _moving_loop_mp4()}
        r = P.probe_html(assemble.build_page(code, title='t', lang='en', art=art), files=files, passes=('computer',), bot=False)
        kinds = {f['kind'] for f in r['findings']}
        self.assertFalse({'nondeterministic', 'input_ignored'} & kinds, r['findings'])


_EXTENT = """(colors) => new Promise(res => { const cv = document.getElementById('game'), x = cv.getContext('2d'); setTimeout(() => {
  const w = cv.width, h = cv.height, d = x.getImageData(0, 0, w, h).data, q = colors[0]; let lo = w, hi = -1;
  for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) { const k = (j * w + i) * 4; if (Math.abs(d[k] - q[0]) < 30 && Math.abs(d[k + 1] - q[1]) < 30 && Math.abs(d[k + 2] - q[2]) < 30 && d[k + 3] > 20) { if (i < lo) lo = i; if (i > hi) hi = i; } }
  res({ lo: lo, hi: hi, w: w }); }, 400); })"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheBodyAnchorOfAMotionIsWhereTheCharacterStands(unittest.TestCase):
    def test_the_frame_is_drawn_with_its_body_point_at_the_characters_x(self):
        def at(ax):
            e = dict(entry('hit', 2, False), **({'ax': ax} if ax is not None else {}))
            art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'motions': {'hero': {'hit': e}}}
            r = run(page(game('hit'), art=art), FILES, [HIT[1]], seconds_before=0.6, js=_EXTENT)
            return (r['lo'] + r['hi']) / 2 / r['w']
        body_at_the_left, mid, body_at_the_right = at(0.0), at(None), at(1.0)          # the body at the left of the frame: the frame lies to the right of the character
        self.assertGreater(body_at_the_left, mid + 0.02, (body_at_the_left, mid, body_at_the_right))
        self.assertLess(body_at_the_right, mid - 0.02, (body_at_the_left, mid, body_at_the_right))
        self.assertAlmostEqual(mid, 0.5, delta=0.06)           # without an anchor the frame is centred as before


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AGameCanTimeItselfByAMotionAndStartItAgain(unittest.TestCase):
    def test_motion_info_says_how_long_a_strike_is_and_when_it_lands(self):
        hit = dict(entry('hit', 2, False), hit=1, fps=10)
        art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'motions': {'hero': {'hit': hit}}}
        check = ("var mi = g.motionInfo('hero', 'hit'); if (mi && mi.frames === 2 && mi.fps === 10 && mi.hit === 1 && Math.abs(mi.hitAt - 0.1) < 1e-9 && Math.abs(mi.seconds - 0.2) < 1e-9 && mi.loop === false && mi.own === true) "
                 "{ c.fillStyle = '#ff0080'; c.fillRect(0, 0, g.W, g.H); } ")
        code = game('hit').replace("c.fillRect(-10, -10, g.W + 20, g.H + 20);", "c.fillRect(-10, -10, g.W + 20, g.H + 20); " + check)
        seen, _, errors = run(page(code, art=art), FILES, [(255, 0, 128)], seconds_before=0.3)
        self.assertEqual(errors, [])
        self.assertGreater(seen.get(0, 0), 10, seen)

    def test_a_motion_started_again_with_since_plays_from_its_first_frame(self):
        art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'motions': {'hero': {'hit': entry('hit', 2, False)}}}
        again, _, _ = run(page(game('hit', extra=', since: g.time'), art=art), FILES, [HIT[0], HIT[1]], seconds_before=0.6)          # started again every frame: never past the first
        once, _, _ = run(page(game('hit'), art=art), FILES, [HIT[0], HIT[1]], seconds_before=0.6)
        self.assertEqual(again.get(1, 0), 0, again)
        self.assertGreater(again.get(0, 0), 10, again)
        self.assertGreater(once.get(1, 0), 10, once)           # without since it plays once and holds its last frame

    # Studio.actor on the real kit, in a page of build_page, with strips (tests/test_game_actor.py has its rules)
    def test_the_step_of_the_contact_shows_googles_frame_of_contact_and_the_press_is_answered_at_once(self):
        steps = stepped([['action']] + [[]] * 40)
        colors, scores = [s['color'] for s in steps], [s['score'] for s in steps]
        self.assertEqual((colors[0], scores[0]), (5, 0))                      # the very step of the press: the wind-up is on the screen
        at = scores.index(1)
        self.assertLessEqual(at, 11)                                          # 0.18 s after the press, not the 0.9 s of the clip
        self.assertEqual(colors[at], 6)                                       # and the picture of that step is the frame of the contact
        self.assertNotIn(6, colors[:at])
        self.assertEqual((scores[-1], colors[-1]), (1, 0))                    # it lands once and he stands again

    def test_he_never_moves_in_his_standing_picture(self):
        steps = stepped([['right']] * 30 + [[]] * 20)
        moved = [(a['at'] != b['at'], b['color']) for a, b in zip(steps, steps[1:])]
        self.assertGreater(sum(m for m, _ in moved), 25)
        self.assertEqual([c for m, c in moved if m and not 1 <= c <= 4], [])
        self.assertEqual(steps[-1]['color'], 0)

    def test_two_plays_of_the_same_presses_are_the_same_pictures(self):
        one, two = ([s['hash'] for s in stepped([['action']] + [[]] * 40)] for _ in range(2))
        self.assertEqual(one, two)

    def test_a_duel_of_the_parts_together_on_the_real_kit(self):
        """Studio.actor, its hits and Studio.foes in one game: the player stands and strikes when the opponent is there; the opponent comes, strikes and steps back. Blows of both land, and the same presses are the same fight."""
        script = [['action'] if i % 45 == 0 else [] for i in range(900)]
        one, two = (stepped(script, DUEL) for _ in range(2))
        ours, theirs = one[-1]['score'] % 100, one[-1]['score'] // 100
        self.assertGreaterEqual(theirs, 2, 'the opponent never reached the player')
        self.assertGreaterEqual(ours, 1, 'the player never reached the opponent')
        self.assertEqual([s['hash'] for s in one], [s['hash'] for s in two])


WINDUP, CONTACT, AFTER = (0, 0, 255), (0, 255, 0), (255, 255, 255)
ACTOR_FILES = {SPRITE: still(IDLE), 'assets/148ai-motion-hero-idle.webp': strip([IDLE] * 2), 'assets/148ai-motion-hero-walk.webp': strip(WALK),
               'assets/148ai-motion-hero-strike-a.webp': strip([WINDUP] * 9 + [CONTACT] + [AFTER] * 6)}
ACTOR_ART = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'video_on': True, 'motions': {'hero': {
    'idle': entry('idle', 2, True), 'walk': entry('walk', 4, True), 'strike-a': dict(entry('strike-a', 16, False), hit=9)}}}          # the fist arrives 0.9 s into the clip, as in a clip of Google's
ACTOR_GAME = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, "
              "controls: { move: 'lr', buttons: [{ name: 'action', label: 'P', aria: 'punch' }] }, "
              "init: function (g) { g.state.p = Studio.actor(g, 'hero', { x: g.W * 0.3, y: g.H * 0.8 }); g.track(g.state.p); }, "
              "update: function (g, dt, input) { var p = g.state.p; p.go(input.x); if (input.pressed('action')) p.act('punch'); if (p.update(dt).contact === 'punch') g.addScore(1); }, "
              "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); g.state.p.draw(c, g.H * 0.3, { shadow: false }); } });")
# the score says who was reached: 1 for each blow of the player, 100 for each of the opponent
DUEL = ACTOR_GAME.replace("{ x: g.W * 0.3, y: g.H * 0.8 }); g.track(g.state.p);", "{ x: g.W * 0.3, y: g.H * 0.8, tall: g.H * 0.3 }); g.track(g.state.p); g.state.foes = [Studio.actor(g, 'hero', { x: g.W * 0.8, y: g.H * 0.8, face: -1, tall: g.H * 0.3, id: 'foe' })]; "
                          "g.state.gang = Studio.foes(g, { guard: 0 });").replace("if (p.update(dt).contact === 'punch') g.addScore(1);", "g.state.gang.step(dt, g.state.foes, p); "
                          "if (p.update(dt).contact && p.hits(g.state.foes[0]) && g.state.foes[0].hurt({ dir: p.face })) g.addScore(1); "
                          "g.state.foes.forEach(function (f) { if (f.update(dt).contact && f.hits(p) && p.hurt({ dir: f.face, push: 0, stun: 0.2 })) g.addScore(100); });").replace(
                          "g.state.p.draw(c, g.H * 0.3, { shadow: false });", "g.state.foes.concat(g.state.p).forEach(function (a) { a.draw(c, g.H * 0.3, { shadow: false }); });")
# the kit stepped one step at a time: per step the score, the actor's x, and the colour that fills the figure
_STEPS = """([script, colors]) => { const S = window.__studio, cv = document.getElementById('game'), x = cv.getContext('2d'), out = []; S.freeze(true); S.start(); S.run(30, []);
  for (const keys of script) { S.run(1, keys.map(k => [0, k, true])); const d = x.getImageData(0, 0, cv.width, cv.height).data, n = colors.map(() => 0);
    for (let i = 0; i < d.length; i += 16) for (let k = 0; k < colors.length; k++) { const q = colors[k]; if (Math.abs(d[i] - q[0]) < 12 && Math.abs(d[i + 1] - q[1]) < 12 && Math.abs(d[i + 2] - q[2]) < 12) n[k]++; }
    const s = S.stats(), t = S.declared().tracked; out.push({ score: s.score, at: JSON.stringify(t), color: n.indexOf(Math.max(...n)), hash: S.hash() }); }
  S.freeze(false); return out; }"""


def stepped(script, game=ACTOR_GAME):
    colors = [IDLE, *WALK, WINDUP, CONTACT, AFTER]
    return run(page(game, art=ACTOR_ART), ACTOR_FILES, colors, js=f'(colors) => ({_STEPS})([{script!r}, colors])')


# Games plan 2א (2026-12-30): the planted foot of a walk on the ground. A synthetic strip whose foot goes back by one stride (STRIDE of studio.js: 0.9 of the drawn height) over its
# 12 frames, as a real foot does while the body passes over it; the kit stepped one step at a time; per frame the foot's place on the ground.
FOOT, LEGS = (255, 0, 255), (0, 200, 120)


def foot_strip(n=12, stride=0.9) -> bytes:
    im = Image.new('RGBA', (64 * n, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i in range(n):
        d.rectangle((i * 64 + 24, 8, i * 64 + 39, 55), fill=LEGS + (255,))
        fx = round(57 - i * stride * 56 / n)          # 56 px: the figure's height, drawn as the character's
        d.rectangle((i * 64 + fx - 3, 56, i * 64 + fx + 3, 63), fill=FOOT + (255,))
    return encoded(im, 'WEBP')


_FEET = """([n, foot, body]) => { const S = window.__studio, cv = document.getElementById('game'), x = cv.getContext('2d'), out = []; S.freeze(true); S.start(); S.run(5, []);
  const near = (d, i, q) => Math.abs(d[i] - q[0]) < 40 && Math.abs(d[i + 1] - q[1]) < 40 && Math.abs(d[i + 2] - q[2]) < 40 && d[i + 3] > 200;
  for (let k = 0; k < n; k++) { S.run(1, []); const w = cv.width, d = x.getImageData(0, 0, w, cv.height).data; let fx = 0, fc = 0, bx = 0, bc = 0, y0 = 1e9, y1 = -1;
    for (let i = 0; i < d.length; i += 4) { const f = near(d, i, foot), b = !f && near(d, i, body); if (f) { fx += (i / 4) % w; fc++; } if (b) { bx += (i / 4) % w; bc++; }
      if (f || b) { const y = Math.floor(i / 4 / w); if (y < y0) y0 = y; if (y > y1) y1 = y; } }
    out.push([bc ? bx / bc : null, fc ? fx / fc : null, y1 - y0 + 1]); }
  S.freeze(false); return out; }"""


def walked(speed, steps=None, stride=0.9, declared=None):
    """[(body x, foot x, figure height)] in canvas pixels, one per step, of a character the game moves at `speed` units a second in its walk."""
    code = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, "
            "controls: { pointer: 'drag' }, init: function (g) { g.state.x = 60; }, update: function (g, dt, input) { g.state.x += " + str(speed) + " * dt; }, "
            "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); "
            "g.drawSprite(c, g.poseRole('hero', 'walk', g.time), g.state.x, g.H * 0.8, g.H * 0.3, { shadow: false, id: 1 }, null); } });")
    art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'video_on': True, 'motions': {'hero': {'walk': dict(entry('walk', 12, True), src_h=64, ref_h=56, fps=12, **({'stride': declared} if declared else {}))}}}
    n = steps or min(240, int(900 / (speed / 60)))          # the character stays on the screen: a figure cut by its edge would move its middle
    return run(page(code, art=art), {SPRITE: still(IDLE), 'assets/148ai-motion-hero-walk.webp': foot_strip(stride=stride)}, [], js=f'() => ({_FEET})([{n}, {list(FOOT)}, {list(LEGS)}])')


def foot_drift(samples) -> float:
    """The most the planted foot moves on the ground over one cycle, as a share of the figure's height. While one frame is shown the foot and the body move together (their offset is
    the frame's); its place on the ground is that offset from the body at the middle of the frame's time (its bounds halfway between samples); per cycle (the offsets falling frame after
    frame) the least-squares slope of those places, over the cycle's 11 frame changes."""
    h = sorted(s[2] for s in samples)[len(samples) // 2]
    groups, cur = [], None
    for bx, fx, _h in samples:
        if bx is None or fx is None:
            continue
        off = round(fx - bx)
        if cur and abs(off - cur[0]) <= 1:
            cur[1].append(bx)
        else:
            cur = [off, [bx]]
            groups.append(cur)
    places = [(g[0], g[0] + ((a[1][-1] + g[1][0]) / 2 + (g[1][-1] + b[1][0]) / 2) / 2) for a, g, b in zip(groups, groups[1:], groups[2:])]
    cycles, c = [], [places[0]]
    for a, b in zip(places, places[1:]):
        if b[0] > a[0]:
            cycles.append(c)
            c = []
        c.append(b)
    worst = 0.0
    for cy in [x for x in cycles[1:] if len(x) >= 4]:
        n, my = len(cy), sum(p for _o, p in cy) / len(cy)
        slope = sum((k - (n - 1) / 2) * (p - my) for k, (_o, p) in enumerate(cy)) / sum((k - (n - 1) / 2) ** 2 for k in range(n))
        worst = max(worst, abs(slope) * 11 / h)
    return worst


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ABreathPlaysForwardAndBack(unittest.TestCase):
    def test_the_planted_foot_of_a_walk_stays_on_the_ground_at_half_the_same_and_twice_the_speed(self):
        """Games plan 2א: at most 3% of the height over a cycle (the plan's target). Measured on main 9313e88 with the frame by the clock: 0.35, 0.17 and 1.16."""
        for speed in (95, 190, 380):
            with self.subTest(speed=speed):
                self.assertLessEqual(foot_drift(walked(speed)), 0.03)

    def test_a_walk_with_a_stride_of_its_own_keeps_its_foot_on_the_ground(self):
        """Games plan 2ב: a strip whose cycle covers 0.6 of the height, with the stride game_motion measured on it. Without it the game's default (0.9) slides the foot."""
        self.assertLessEqual(foot_drift(walked(190, stride=0.6, declared=0.6)), 0.03)
        self.assertGreater(foot_drift(walked(190, stride=0.6)), 0.1)

    def test_a_character_shown_walking_where_it_stands_still_walks(self):
        """A runner whose world scrolls: the game names the walk and does not move the character. Its frames go on by the clock."""
        offsets = {round(f - b) for b, f, _h in walked(0.0001, steps=60) if b is not None and f is not None}
        self.assertGreaterEqual(len(offsets), 6, offsets)

    def test_a_ping_pong_strip_shows_its_middle_frames_twice_as_often_as_its_ends(self):
        art = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'motions': {'hero': {'walk': dict(entry('walk', 4, True), pp=True)}}}
        seen, _, errors = run(page(game('walk'), art=art), FILES, WALK, seconds_before=0)
        self.assertEqual(errors, [])
        ends, middle = seen.get(0, 0) + seen.get(3, 0), seen.get(1, 0) + seen.get(2, 0)
        self.assertGreater(middle, 1.4 * ends, seen)


PUNCH = [(0, 140, 90), (140, 90, 220)]          # far from every walk colour: a walk frame must never count as the punch
P_ART = {'sprites': {'hero': SPRITE}, 'kinds': {'hero': 'hero'}, 'video_on': True, 'moves': ['dive'],
         'motions': {'hero': {'walk': entry('walk', 4, True), 'strike-a': {**entry('strike-a', 2, False), 'fps': 2}}}}
P_FILES = {**FILES, 'assets/148ai-motion-hero-strike-a.webp': strip(PUNCH)}


def pressed(state_of_step):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, "
            "controls: { pointer: 'drag' }, init: function (g) {}, update: function (g, dt, input) {}, draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); "
            f"g.drawSprite(c, g.poseRole('hero', {state_of_step}, g.time), g.W * 0.5, g.H * 0.8, g.H * 0.3, {{ shadow: false, id: 7 }}, null); }} }});")
