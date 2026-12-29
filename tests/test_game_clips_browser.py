"""Motion clips in a real Chromium, served by the game's own server (game_serve.SERVER_APP, byte ranges and all): the walk loops, a strike starts at once, plays once and gives way again,
the green is keyed out on the page, two characters play at the same time, and a video that cannot play leaves the strip and says so. The clips are made by ffmpeg through the platform's own
writer (game_motion.platform_mp4) in flat colours, so the canvas shows which video is on. NOT iPhone Safari. Mutations: tests/negative_controls/game_clips.json."""
from __future__ import annotations

import functools
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from omni_prod import game_motion as GM
from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from omni_prod.game_serve import SERVER_APP
from tests.test_game_free_browser import HAVE_BROWSER, declared
from tests.test_game_free_motion_browser import IDLE, still, strip
from tests.test_game_motion import mp4_of, walking

YELLOW, BLUE, ORANGE, MAGENTA = (230, 220, 40), (40, 80, 230), (240, 130, 20), (230, 40, 230)
GREEN = (16, 240, 16)


def film(color, seconds=1.0):
    frames = []
    for i in range(24):
        im = Image.new('RGB', (128, 128), GREEN)
        s = abs((i % 12) - 6) * 3
        ImageDraw.Draw(im).rectangle((34 - s // 2, 16, 94 + s // 2, 127), fill=color)
        frames.append(im)
    return GM.platform_mp4(mp4_of(frames, fps=24 / seconds), seconds=seconds, max_bytes=300_000)


def motion(role, name, loop, clip_s=1.0):
    return {'path': f'assets/148ai-motion-{role}-{name}.webp', 'frames': 2, 'fw': 64, 'fh': 64, 'fps': 2, 'loop': loop, 'src_h': 100,
            'clip': {'path': f'assets/148ai-clip-{role}-{name}.mp4', 'box': [0, 0, 1, 1], 's': clip_s}}


def files_of(motions, films):
    out = {}
    for role, by in motions.items():
        out[f'assets/148ai-sprite-{role}.png'] = still(IDLE)
        for name, d in by.items():
            out[d['path']] = strip([MAGENTA, MAGENTA])
            out[d['clip']['path']] = films[(role, name)]
    return out


def art(motions):
    return {'sprites': {r: f'assets/148ai-sprite-{r}.png' for r in motions}, 'kinds': {r: 'hero' if r == 'hero' else 'enemy' for r in motions}, 'motions': motions, 'video_on': True}


GAME = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, "
        "controls: { pointer: 'drag' }, init: function (g) { g.state.hit = -9; }, update: function (g, dt, input) { if (input.pointer.justDown) g.state.hit = g.time; }, "
        "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); "
        "var s = g.time - g.state.hit < 1.0 ? 'strike-a' : 'walk'; g.drawSprite(c, g.poseRole('hero', s, g.time), g.W * 0.3, g.H * 0.8, g.H * 0.3, { shadow: false }, null); %s } });")
FOE = "g.drawSprite(c, g.poseRole('foe', 'walk', g.time), g.W * 0.7, g.H * 0.8, g.H * 0.3, { shadow: false }, null);"

_COUNT = """(colors) => { const cv = document.getElementById('game'), d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data, n = colors.map(() => 0);
  for (let i = 0; i < d.length; i += 4) for (let k = 0; k < colors.length; k++) { const q = colors[k]; if (Math.abs(d[i] - q[0]) < 55 && Math.abs(d[i + 1] - q[1]) < 55 && Math.abs(d[i + 2] - q[2]) < 55) n[k]++; }
  return n; }"""


def counts(pg):
    return dict(zip(('yellow', 'blue', 'orange', 'magenta', 'green'), pg.evaluate(_COUNT, [list(c) for c in (YELLOW, BLUE, ORANGE, MAGENTA, GREEN)])))


class Served:
    """The page on the game's own app.py, in a phone-sized page."""

    def __init__(self, motions, films, game_code, init_script=None):
        self.motions, self.films, self.code, self.init_script = motions, films, game_code, init_script

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        (d / 'index.html').write_text(assemble.build_page(declared(self.code), title='t', lang='en', art=art(self.motions)), encoding='utf-8')
        (d / 'app.py').write_text(SERVER_APP, encoding='utf-8')
        for name, data in files_of(self.motions, self.films).items():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_bytes(data)
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        self.server = subprocess.Popen([sys.executable, str(d / 'app.py')], env={**os.environ, 'PORT': str(port)})
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        self.pw = sync_playwright().start()
        self.browser = P._launch(self.pw)
        self.errors = []
        pg = self.browser.new_page(viewport={'width': 844, 'height': 390}, has_touch=True)
        if self.init_script:
            pg.add_init_script(self.init_script)
        pg.on('pageerror', lambda e: self.errors.append(str(e)))
        pg.goto(f'http://127.0.0.1:{port}/index.html')
        pg.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
        return pg

    def __exit__(self, *exc):
        self.browser.close()
        self.pw.stop()
        self.server.terminate()
        self.server.wait()
        self.dir.cleanup()


def start(pg):
    pg.wait_for_function("() => (c => c.total > 0 && c.ready === c.total)(window.__studio.clips())", timeout=15000)
    pg.click('#screen-btn')
    pg.wait_for_timeout(600)


TWO = {'hero': {'walk': motion('hero', 'walk', True), 'strike-a': motion('hero', 'strike-a', False)}, 'foe': {'walk': motion('foe', 'walk', True)}}


def films():
    return {('hero', 'walk'): film(YELLOW), ('hero', 'strike-a'): film(BLUE), ('foe', 'walk'): film(ORANGE)}


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class EveryMotionPlaysAsItsOwnVideo(unittest.TestCase):
    def test_the_walk_loops_the_strike_starts_at_once_plays_once_and_both_fighters_play_together_with_the_green_gone(self):
        with Served(TWO, films(), GAME % FOE) as pg:
            start(pg)
            seen = counts(pg)
            self.assertGreater(seen['yellow'], 500, seen)          # the hero's walk VIDEO, not its strip
            self.assertGreater(seen['orange'], 500, seen)          # the second fighter at the same time
            self.assertLess(seen['magenta'], 50, seen)
            self.assertLess(seen['green'], 50, seen)               # the video's ground is keyed out on the page
            playing = pg.evaluate('() => window.__studio.clips().playing')
            self.assertEqual(sorted(p['src'] for p in playing), ['assets/148ai-clip-foe-walk.mp4', 'assets/148ai-clip-hero-walk.mp4'])
            pg.wait_for_timeout(1300)                              # past the clip's length: it loops
            self.assertGreater(counts(pg)['yellow'], 500)
            # a press: how long until the strike's video is on the screen, measured in the page, frame by frame
            delay = pg.evaluate("""(q) => new Promise(res => { const cv = document.getElementById('game'), x = cv.getContext('2d'); const r = cv.getBoundingClientRect(); let t0 = null;
              const blue = () => { const d = x.getImageData(0, 0, cv.width, cv.height).data; let n = 0; for (let i = 0; i < d.length; i += 16) if (Math.abs(d[i] - q[0]) < 55 && Math.abs(d[i+1] - q[1]) < 55 && Math.abs(d[i+2] - q[2]) < 55) n++; return n > 100; };
              const look = () => { if (blue()) res(performance.now() - t0); else if (performance.now() - t0 > 2000) res(-1); else requestAnimationFrame(look); };
              t0 = performance.now(); cv.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerId: 1, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 })); requestAnimationFrame(look); })""", list(BLUE))
            self.assertTrue(0 <= delay < 150, f'the strike took {delay} ms to show')          # an estimate of "no visible delay" on this machine; a phone is not measured
            pg.wait_for_timeout(200)                               # the strike is on: the walk nobody draws is stopped, not running hidden behind it
            self.assertEqual(sorted(p['src'] for p in pg.evaluate('() => window.__studio.clips().playing')), ['assets/148ai-clip-foe-walk.mp4', 'assets/148ai-clip-hero-strike-a.mp4'])
            pg.wait_for_timeout(1500)
            after = counts(pg)
            self.assertLess(after['blue'], 50, after)              # once, not again
            self.assertGreater(after['yellow'], 500, after)        # and the walk is back

    def test_without_webgl_the_green_is_still_keyed_out(self):
        no_gl = "(() => { const g = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (t, o) { return /webgl/.test(t) ? null : g.call(this, t, o); }; })()"
        with Served(TWO, films(), GAME % FOE, init_script=no_gl) as pg:
            start(pg)
            seen = counts(pg)
            self.assertGreater(seen['yellow'], 500, seen)
            self.assertLess(seen['green'], 50, seen)

    def test_a_video_that_cannot_play_leaves_the_strip_and_the_screen_says_so(self):
        broken = {**films(), ('hero', 'walk'): b'not a video at all'}
        with Served(TWO, broken, GAME % FOE) as pg:
            pg.click('#screen-btn')
            pg.wait_for_selector('#clipnote', timeout=8000)
            pg.wait_for_timeout(400)
            seen = counts(pg)
            self.assertGreater(seen['magenta'], 500, seen)         # the strip of the broken one
            self.assertGreater(seen['orange'], 500, seen)          # the others still play their videos
            self.assertEqual(pg.evaluate('() => window.__studio.clips().failed'), 1)

    def test_the_probes_frozen_game_draws_the_strip(self):
        with Served(TWO, films(), GAME % FOE) as pg:
            start(pg)
            pg.evaluate('() => { window.__studio.freeze(true); window.__studio.advance(1); }')
            seen = counts(pg)
            self.assertGreater(seen['magenta'], 500, seen)
            self.assertLess(seen['yellow'], 50, seen)


    def test_with_phone_play_a_movement_game_has_its_stick_and_its_videos(self):
        """The owner's builds have both flags on (review of #942, N3)."""
        moving = GAME.replace("controls: { pointer: 'drag' }", "controls: { move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'hit' }] }").replace('input.pointer.justDown', "input.pressed('action')")
        with mock.patch.object(assemble, 'build_page', functools.partial(assemble.build_page, phone=True)), Served(TWO, films(), moving % FOE) as pg:
            start(pg)
            self.assertIsNotNone(pg.query_selector('.stick'))
            self.assertGreater(counts(pg)['yellow'], 500)
            pg.tap('#touch .act')
            pg.wait_for_function("() => window.__studio.clips().playing.some(p => p.src.endsWith('hero-strike-a.mp4'))", timeout=3000)
            pg.wait_for_timeout(200)
            self.assertNotIn('assets/148ai-clip-hero-walk.mp4', [p['src'] for p in pg.evaluate('() => window.__studio.clips().playing')])
            self.assertGreater(counts(pg)['blue'], 500)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AClipCutFromGooglesFramesPlaysOnThePage(unittest.TestCase):
    """The whole road: an MP4 on green -> make_motion(clip=True) -> the page."""

    def test_the_figure_of_a_cut_clip_is_on_the_screen_and_its_ground_is_not(self):
        made = GM.make_motion(mp4_of(walking()), role='hero', motion='walk', clip=True)
        entry = {'path': 'assets/148ai-motion-hero-walk.webp', 'frames': made.frames, 'fw': made.fw, 'fh': made.fh, 'fps': made.fps, 'loop': True, 'src_h': made.src_h, 'ax': made.ax, 'ref_h': made.ref_h,
                 'clip': {'path': 'assets/148ai-clip-hero-walk.mp4', 'box': list(made.clip_box), 's': made.clip_s}}
        motions = {'hero': {'walk': entry}}
        with Served(motions, {('hero', 'walk'): made.clip}, GAME % '') as pg:
            start(pg)
            red = pg.evaluate(_COUNT, [[200, 40, 40], list(GREEN), [0, 255, 0]])
            self.assertGreater(red[0], 500, red)
            self.assertLess(red[1] + red[2], 50, red)
            self.assertEqual(len(pg.evaluate('() => window.__studio.clips().playing')), 1)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class APhoneThatRefusesToStartAVideoByItself(unittest.TestCase):
    """Low power mode: play() is refused until a touch. The strip is shown, and the next touch starts the videos."""

    def test_the_strip_until_the_touch_and_the_video_after_it(self):
        refuse = ("(() => { const p = HTMLMediaElement.prototype.play; window.__allow = false; HTMLMediaElement.prototype.play = function () { "
                  "return window.__allow ? p.call(this) : Promise.reject(new DOMException('no', 'NotAllowedError')); }; })()")
        with Served(TWO, films(), GAME % FOE, init_script=refuse) as pg:
            start(pg)
            seen = counts(pg)
            self.assertGreater(seen['magenta'], 500, seen)
            self.assertEqual(pg.evaluate('() => window.__studio.clips().failed'), 0)          # refused is not broken
            pg.evaluate('() => { window.__allow = true; }')
            pg.mouse.click(700, 120)
            pg.wait_for_timeout(1800)                                                          # the press is also a strike of a second
            seen = counts(pg)
            self.assertGreater(seen['yellow'], 500, seen)
            self.assertLess(seen['magenta'], 50, seen)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AFightingGameHoldsOnlyTheClipsOfTheTwoWhoFight(unittest.TestCase):
    def test_the_videos_of_the_two_who_fight_play_and_the_rest_are_not_loaded(self):
        from tests.test_game_roster_browser import make_art, code, opened, page_of, press, state, until
        art, files = make_art()
        clip = film(YELLOW)
        for role, by in art['motions'].items():
            for m, d in by.items():
                d['clip'] = {'path': f'assets/148ai-clip-{role}-{m}.mp4', 'box': [0, 0, 1, 1], 's': 1.0}
                files[d['clip']['path']] = clip
        with opened(page_of(code(easy=True), art=art), files, size=(844, 390), phone=True, live=True) as (pg, errors, asked):
            self.assertLessEqual(pg.evaluate('() => window.__studio.clips().total'), 1)          # nothing of the other seven with the page: at most the idle of the fighter under the cursor
            pg.click('#screen-btn')
            until(pg, 'choose')
            press(pg, 'Space')
            until(pg, 'fight')
            pg.wait_for_function("() => window.__studio.clips().playing.length === 2", timeout=8000)
            pg.wait_for_timeout(1500)
            held, clips = state(pg), pg.evaluate('() => window.__studio.clips()')
            self.assertEqual(clips['total'], 14, clips)                                      # seven motions each of the two
            self.assertEqual(len(held['held']), 2)
            self.assertEqual(clips['failed'], 0)
            self.assertEqual(errors, [])

    def test_the_blow_is_seen_in_the_video_a_moment_after_the_press_every_time(self):
        """Studio.actor: the fist of this clip arrives 0.9 s into it (blue before, orange after). A press shows the orange within half a second, from the VIDEO, and the video is not given up."""
        frames = [Image.new('RGB', (128, 128), GREEN) for _ in range(38)]
        for i, im in enumerate(frames):
            ImageDraw.Draw(im).rectangle((30 + i % 2, 16, 94, 127), fill=BLUE if i < 21 else ORANGE)          # 24 frames a second: the 21st is at 0.9 s
        punch = GM.platform_mp4(mp4_of(frames, fps=24), seconds=38 / 24, max_bytes=300_000)
        strike = dict(motion('hero', 'strike-a', False, clip_s=1.6), frames=16, fps=10, hit=9)
        motions = {'hero': {'idle': motion('hero', 'idle', True), 'strike-a': strike}}
        made = {('hero', 'idle'): film(YELLOW), ('hero', 'strike-a'): punch}
        with Served(motions, made, ACTED) as pg:
            start(pg)
            for n in (1, 2, 3):
                seen = pg.evaluate(_WATCH, [[list(c) for c in (YELLOW, BLUE, ORANGE, MAGENTA, GREEN)], _COUNT])
                orange = [t for t, _, c in seen if c[2] > 500]
                self.assertTrue(orange, f'press {n}: the blow was never seen')
                self.assertLess(orange[0], 0.5, f'press {n}')
                self.assertEqual(seen[-1][1], n)                       # it landed, once
                self.assertGreater(seen[-1][2][0], 500, seen[-1])      # and he stands again in his standing video
            self.assertEqual(pg.evaluate('() => window.__studio.clips().failed'), 0)
        with Served(motions, made, ACTED.replace('follow: 0.5', 'windup: 1.2, follow: 0.5').replace('y: g.H * 0.8 }', 'y: g.H * 0.8, heavy: true }')) as pg:          # a warning longer than the clip's own (a game that asks for slow heavy strikes: heavy): the wind-up is on the screen all the time before the blow
            start(pg)
            seen = pg.evaluate(_WATCH, [[list(c) for c in (YELLOW, BLUE, ORANGE, MAGENTA, GREEN)], _COUNT])
            orange, blue = [t for t, _, c in seen if c[2] > 500], [t for t, _, c in seen if c[1] > 500]
            self.assertTrue(orange and orange[0] > 1.0, orange[:1])
            self.assertTrue(blue and blue[0] < 0.4, blue[:1])
            self.assertEqual(pg.evaluate('() => window.__studio.clips().failed'), 0)


# a video that does not go on, three ways: its clock stands; play() is refused as interrupted for ever; every seek takes 200 ms and lands behind
STANDS = "Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', { configurable: true, get: function () { return 0.1; }, set: function () {} });"
ABORTS = "HTMLMediaElement.prototype.play = function () { return Promise.reject(new DOMException('interrupted', 'AbortError')); };"
# The position this video says is the last one it was sought to, 3 s behind, going on with the wall clock from that seek. Until 2026-12-25
# it was the REAL position less 0.4 s: on a slow machine the game's clock fell behind the real video, the 0.4 s shrank inside the drift the
# page allows (CLIP_DRIFT 0.25), the page rightly kept the video and this test timed out (game-clips, run 51627217937). The clip is
# declared 9 s long below, so that 3 s behind is never near the game's clock across the loop. 200 ms a seek: several seeks end inside
# the 0.75 s the page waits for progress, so a page that took its own seek for progress would keep the video (control GCB7). It goes on
# by itself, so a page that never pulls it back to the game's clock keeps it (control GCB8).
SEEKS = ("(() => { const d = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'currentTime'); "
         "Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', { configurable: true, get: function () { const on = this.__until ? (performance.now() - this.__until + 200) / 1000 : 0; "
         "return (((this.__at || 0) - 3 + on) % 9 + 9) % 9; }, "
         "set: function (v) { this.__at = v; this.__until = performance.now() + 200; d.set.call(this, v % 1); } }); "
         "Object.defineProperty(HTMLMediaElement.prototype, 'seeking', { configurable: true, get: function () { return performance.now() < (this.__until || 0); } }); })()")
LONG_CLIPS = {r: {m: motion(r, m, d['loop'], clip_s=9.0) for m, d in by.items()} for r, by in TWO.items()}
# a phone that says it has a frame and draws nothing
BLANK = ("(() => { const d = CanvasRenderingContext2D.prototype.drawImage; CanvasRenderingContext2D.prototype.drawImage = function (im) { if (im instanceof HTMLVideoElement) return; return d.apply(this, arguments); }; })()")


ACTED = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, "
         "controls: { pointer: 'drag' }, init: function (g) { g.state.p = Studio.actor(g, 'hero', { x: g.W * 0.3, y: g.H * 0.8 }); }, "
         "update: function (g, dt, input) { var p = g.state.p; if (input.pointer.justDown) p.act('punch', { follow: 0.5 }); if (p.update(dt).contact) g.addScore(1); }, "
         "draw: function (g, c) { c.fillStyle = '#000000'; c.fillRect(-10, -10, g.W + 20, g.H + 20); g.state.p.draw(c, g.H * 0.3, { shadow: false }); } });")
# every frame of the page after a press: the game's clock since the press, the score, and how much of each colour is on the canvas
_WATCH = """([colors, count]) => new Promise(done => { const S = window.__studio, read = eval(count), out = [], t0 = S.stats().time; const cv = document.getElementById('game');
  cv.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerId: 1, clientX: 400, clientY: 200 })); cv.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerId: 1, clientX: 400, clientY: 200 }));
  const look = () => { const s = S.stats(); out.push([s.time - t0, s.score, read(colors)]); if (s.time - t0 > 1.5) done(out); else requestAnimationFrame(look); }; requestAnimationFrame(look); })"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AVideoThatStopsGivesWayToTheStrip(unittest.TestCase):
    def gives_way(self, init_script, motions=TWO):
        with Served(motions, films(), GAME % FOE, init_script=init_script) as pg:
            pg.click('#screen-btn')
            pg.wait_for_function('() => window.__studio.clips().failed === 2', timeout=15000)          # the walk of each of the two
            pg.wait_for_selector('#clipnote', timeout=2000)
            pg.wait_for_timeout(300)
            seen = counts(pg)
            self.assertGreater(seen['magenta'], 500, seen)
            self.assertLess(seen['yellow'], 50, seen)

    def test_a_clock_that_stands(self):
        self.gives_way(STANDS)

    def test_a_play_that_is_interrupted_for_ever(self):
        self.gives_way(ABORTS)

    def test_seeks_that_never_catch_up(self):
        self.gives_way(SEEKS, LONG_CLIPS)

    def test_a_frame_that_draws_nothing_is_never_shown(self):
        self.gives_way(BLANK)


if __name__ == '__main__':
    unittest.main()
