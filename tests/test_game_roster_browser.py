"""A fighting game with a roster in a real Chromium (the owner 2026-12-23): the kit's choosing screen by keyboard and by finger, the ladder up to the champion, and what a phone holds in memory.
The pictures and the strips are flat shapes made here (no Google call, no money); the game below is written as the note to the model (game_roster.note) tells it to. NOT tested here: real Google
pictures, a real phone. Browser-only. Mutations: tests/negative_controls/game_roster.json (browser)."""
from __future__ import annotations

import contextlib
import functools
import http.server
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from omni_prod import game_roster as R
from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from omni_prod.game_serve import SERVER_APP
from tests.test_game_free_browser import HAVE_BROWSER

ROLES = [f'fighter-{n}' for n in range(1, 9)]
NAMES = ['Kai', 'Mara', 'Bruno', 'Yuki', 'Omar', 'Lena', 'Diego', 'Titan']
COLORS = [(220, 60, 60), (60, 160, 230), (240, 170, 40), (150, 90, 220), (60, 190, 110), (240, 110, 180), (120, 130, 150), (250, 220, 70)]
FRAMES, FW, FH = 8, 200, 256          # a frame of a real strip is at most 256 pixels tall (game_motion.FRAME_MAX_SIDE)


def body(d, x, w, h, color, lean=0):
    d.ellipse((x + w * .36, h * .04, x + w * .64, h * .26), fill=color)
    d.rounded_rectangle((x + w * .3 + lean, h * .27, x + w * .7 + lean, h * .68), 14, fill=color)
    d.rectangle((x + w * .33, h * .66, x + w * .46, h * .99), fill=color)
    d.rectangle((x + w * .54, h * .66, x + w * .67, h * .99), fill=color)


def picture(color) -> bytes:
    im = Image.new('RGBA', (220, 340), (0, 0, 0, 0))
    body(ImageDraw.Draw(im), 0, 220, 340, color + (255,))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def strip(color, motion) -> bytes:
    im = Image.new('RGBA', (FW * FRAMES, FH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i in range(FRAMES):
        body(d, i * FW, FW, FH, color + (255,), lean=(i % 4) * 4)
        if motion in ('strike-a', 'strike-b', 'special'):
            d.rectangle((i * FW + FW * .6, FH * .35, i * FW + FW * (.6 + .05 * min(i, 7)), FH * .43), fill=(255, 255, 255, 255))
    out = io.BytesIO()
    im.save(out, format='WEBP', quality=80)
    return out.getvalue()


def arena(n) -> bytes:
    im = Image.new('RGB', (1280, 720), (30 + 20 * n, 40, 90 - 10 * n))
    ImageDraw.Draw(im).rectangle((0, 560, 1280, 720), fill=(90, 70, 50 + 20 * n))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def make_art(roles=ROLES, arenas=5):
    files, motions = {}, {}
    for role, color in zip(roles, COLORS):
        files[f'assets/148ai-sprite-{role}.png'] = picture(color)
        motions[role] = {}
        for m in R.fight_motions(7):
            path = f'assets/148ai-motion-{role}-{m}.webp'
            files[path] = strip(color, m)
            motions[role][m] = {'path': path, 'frames': FRAMES, 'fw': FW, 'fh': FH, 'fps': 16, 'loop': m in ('idle', 'walk'), 'src_h': 100, **({'hit': 4} if m in ('strike-a', 'strike-b', 'special') else {})}
    stages = [f'assets/148ai-stage-{n + 1}.png' for n in range(arenas)]
    files.update({p: arena(n) for n, p in enumerate(stages)})
    art = {'sprites': {r: f'assets/148ai-sprite-{r}.png' for r in roles}, 'kinds': {r: 'hero' for r in roles}, 'stages': stages, 'motions': motions, 'live': [], 'video_on': True, 'roster': list(roles)}
    return art, files


ART, FILES = make_art()

# The game as the note asks for it. EASY true: the opponent stands still (the tests of the ladder).
GAME = """Studio.game({ title: 'Eight', lang: 'en', texts: { start: 'Choose a fighter and beat all the others', win: 'You are the champion', lose: 'Knocked out' },
  theme: { bg: '#0b1020', text: '#ffffff', accent: '#ffcc00' }, controls: { move: 'lr', buttons: [{ name: 'action', label: 'Punch' }, { name: 'action2', label: 'Kick' }] },
  init: function (g) {
    var s = g.state;
    s.me = { x: 0, y: 0, hp: 100, st: 'idle', t0: 0, hit: true }; s.foe = { x: 0, y: 0, hp: 100, st: 'idle', t0: 0, hit: true }; g.track(s.me);
    s.roster = g.roster(ROSTER, { onFight: function (m) {
      s.m = m; s.over = 0; s.pause = 1;
      s.me = Object.assign(s.me, { role: m.player, x: g.W * 0.3, hp: 100, st: 'idle', t0: g.time, hit: true });
      s.foe = Object.assign(s.foe, { role: m.rival, x: g.W * 0.7, hp: 40 + 10 * m.number, st: 'idle', t0: g.time, hit: true }); } }); },
  update: function (g, dt, input) {
    var s = g.state; if (s.roster.update(dt, input)) return;
    g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom };
    var me = s.me, foe = s.foe;
    function set(f, st) { f.st = st; f.t0 = g.time; f.hit = false; }
    function done(f) { return g.time - f.t0 > g.motionInfo(f.role, f.st).seconds; }
    function act(f, o, power) {
      if (f.st === 'fall') return;
      if (f.st === 'strike-a' || f.st === 'strike-b' || f.st === 'special') {
        if (!f.hit && g.time - f.t0 >= (g.motionInfo(f.role, f.st).hitAt || 0.25)) { f.hit = true;
          if (Math.abs(f.x - o.x) < g.W * 0.24 && o.st !== 'fall') { o.hp -= power; set(o, o.hp <= 0 ? 'fall' : 'hit'); g.sound.play('hit'); } } }
      if ((f.st !== 'idle' && f.st !== 'walk') && done(f)) set(f, 'idle'); }
    act(me, foe, 14); act(foe, me, 3 + s.m.number);
    var free = me.st === 'idle' || me.st === 'walk';
    if (free) { var dir = (input.right ? 1 : 0) - (input.left ? 1 : 0); me.x = Math.max(g.W * 0.08, Math.min(foe.x - g.W * 0.16, me.x + dir * g.W * 0.35 * dt));
      if (dir && me.st !== 'walk') set(me, 'walk'); if (!dir && me.st === 'walk') set(me, 'idle');
      if (input.pressed('action')) set(me, 'strike-a'); else if (input.pressed('action2')) set(me, 'strike-b'); }
    if ((foe.st === 'idle' || foe.st === 'walk') && me.st !== 'fall' && !EASY) {
      if (foe.x - me.x > g.W * 0.2) { foe.x -= g.W * 0.12 * dt; if (foe.st !== 'walk') set(foe, 'walk'); } else if (g.rand() < 0.02) set(foe, 'strike-a'); else if (foe.st === 'walk') set(foe, 'idle'); }
    if (foe.st === 'fall' && g.time - foe.t0 > 1) { g.addScore(100); s.roster.won(); return; }
    if (me.st === 'fall' && g.time - me.t0 > 1) g.lose(); },
  draw: function (g, c) {
    var s = g.state; if (s.roster.draw(c)) return;
    var im = g.stage(s.m.arena); Studio.art.backdrop(c, g, im, {});
    var y = g.H * 0.9, h = g.H * 0.5;
    g.drawSprite(c, g.poseRole(s.me.role, s.me.st, g.time), s.me.x, y, h, { face: 1, since: s.me.t0 }, null);
    g.drawSprite(c, g.poseRole(s.foe.role, s.foe.st, g.time), s.foe.x, y, h, { face: -1, since: s.foe.t0 }, null); } });"""


def code(rows=None, game=GAME, easy=False):
    return game.replace('EASY', 'true' if easy else 'false').replace('ROSTER', json.dumps(rows or [{'role': r, 'name': n} for r, n in zip(ROLES, NAMES)]), 1)


def page_of(js=None, art=ART, lang='en'):
    return assemble.build_page(js or code(), title='t', lang=lang, art=art)


def _live_server(d):
    """(process, port): the game's own server (game_serve.SERVER_APP) over the directory. It answers a byte range, as the preview does; a server that does not
    leaves Chromium unable to seek a video, and on a slow runner the kit then drops a clip it has to set to the game's clock."""
    (Path(d) / 'app.py').write_text(SERVER_APP, encoding='utf-8')
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    process = subprocess.Popen([sys.executable, str(Path(d) / 'app.py')], env={**os.environ, 'PORT': str(port)})
    for _ in range(100):
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    return process, port


@contextlib.contextmanager
def opened(html, files=FILES, *, size=(1280, 720), phone=False, live=False):
    """(page, errors, requests): the game served over HTTP in Chromium, its pictures loaded, not yet started."""
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'index.html').write_text(html, encoding='utf-8')
        for name, data in files.items():
            (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(d) / name).write_bytes(data)
        handler = functools.partial(type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None}), directory=d)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        process, port = _live_server(d) if live else (None, server.server_address[1])
        browser = P._launch(p)
        errors, asked = [], []
        try:
            pg = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=phone, is_mobile=phone).new_page()
            pg.on('pageerror', lambda e: errors.append(str(e)))
            pg.on('request', lambda r: asked.append(r.url.rpartition('/')[2]))
            pg.goto(f'http://127.0.0.1:{port}/index.html')
            pg.wait_for_function("() => window.__studio && (s => s.loaded === s.declared)(window.__studio.stats().art.sprites)")
            yield pg, errors, asked
        finally:
            browser.close()
            if process:
                process.terminate()
                process.wait()
            server.shutdown()


def state(pg):
    return pg.evaluate('() => window.__studio.roster()')


def until(pg, phase, timeout=15000):
    pg.wait_for_function('(p) => window.__studio.roster().screen.phase === p', arg=phase, timeout=timeout)


def press(pg, key):
    pg.keyboard.down(key)
    pg.wait_for_timeout(70)
    pg.keyboard.up(key)
    pg.wait_for_timeout(70)


def beat(pg):
    """The player walks to a rival who stands still and punches until the rival is down and the next screen comes."""
    pg.keyboard.down('ArrowRight')
    pg.wait_for_timeout(1100)
    pg.keyboard.up('ArrowRight')
    before = state(pg)['screen']['match']['number']
    for _ in range(60):
        now = pg.evaluate('() => ({ s: window.__studio.stats().status, r: window.__studio.roster().screen })')
        if now['s'] != 'playing' or now['r']['phase'] != 'fight' or now['r']['match']['number'] != before:
            return
        pg.keyboard.press('Space', delay=40)
        pg.wait_for_timeout(330)
    raise AssertionError(f'the rival of fight {before} never went down')


# A game whose fights are won by themselves after a moment: the ladder, not the fight, is what is tested with it.
QUICK = """Studio.game({ title: 'Quick', lang: 'en', texts: { start: 'Choose a fighter and beat all the others', win: 'You are the champion', lose: 'Knocked out' }, theme: { bg: '#0b1020', text: '#ffffff', accent: '#ffcc00' },
  controls: { move: 'dpad', buttons: [{ name: 'action', label: 'A' }] },
  init: function (g) { var s = g.state; s.met = []; s.p = { x: 0, y: 0 }; g.track(s.p); s.roster = g.roster(ROSTER, { onFight: function (m) { s.m = m; s.t0 = g.time; s.met.push(m.rival); g.hud.line('met', m.number + ' ' + m.rivalName + ' ' + m.arena + (m.champion ? ' C' : '')); } }); },
  update: function (g, dt, input) { var s = g.state; if (s.roster.update(dt, input)) return; g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top }; if (g.time - s.t0 > HOLD) s.roster.won(); },
  draw: function (g, c) { var s = g.state; if (s.roster.draw(c)) return; Studio.art.backdrop(c, g, g.stage(s.m.arena), {});
    g.drawSprite(c, g.poseRole(s.m.player, 'idle', g.time), g.W * 0.3, g.H * 0.9, g.H * 0.4, {}, null); g.drawSprite(c, g.poseRole(s.m.rival, 'idle', g.time), g.W * 0.7, g.H * 0.9, g.H * 0.4, { face: -1 }, null); } });"""


def quick(rows=None, hold=0.3):
    return code(rows, QUICK).replace('HOLD', str(hold))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheChoosingScreen(unittest.TestCase):
    def test_the_keyboard_moves_over_all_eight_and_space_starts_the_fight_and_only_two_fighters_are_held(self):
        with opened(page_of(code(easy=True))) as (pg, errors, asked):
            self.assertLessEqual([a for a in asked if 'motion' in a], ['148ai-motion-fighter-1-idle.webp'])       # nothing of the other seven is downloaded with the page
            pg.click('#screen-btn')
            until(pg, 'choose')
            seen = [state(pg)['screen']['at']]
            for key in ('ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp', 'ArrowLeft'):
                press(pg, key)
                seen.append(state(pg)['screen']['at'])
            self.assertEqual(seen, ['fighter-1', 'fighter-2', 'fighter-6', 'fighter-5', 'fighter-1', 'fighter-8'])
            pg.wait_for_timeout(900)
            held = state(pg)
            self.assertLessEqual(len(held['held']), 2)
            self.assertIn('fighter-8', held['held'])
            press(pg, 'Space')
            until(pg, 'fight')
            pg.wait_for_timeout(900)
            now = state(pg)
            self.assertEqual((sorted(now['held']), now['strips']), (['fighter-1', 'fighter-8'], 14))
            self.assertEqual(now['bytes'], 14 * FW * FRAMES * FH * 4)
            m = now['screen']['match']
            self.assertEqual((m['player'], m['rival'], m['rivalName'], m['number'], m['total'], m['champion']), ('fighter-8', 'fighter-1', 'Kai', 1, 7, False))
            beat(pg)                                                                     # a real fight, by the keys, against a rival who stands still
            until(pg, 'fight')
            pg.wait_for_timeout(900)
            now = state(pg)
            self.assertEqual((sorted(now['held']), now['strips'], now['screen']['match']['number']), (['fighter-2', 'fighter-8'], 14, 2))         # the beaten one gave his strips back
            self.assertEqual(errors, [])

    def test_a_name_that_is_too_long_is_cut_on_its_card_and_the_game_runs(self):
        rows = [{'role': r, 'name': n} for r, n in zip(ROLES, ['The Iron Monk of the North', 'fourteen chars'] + NAMES[2:])]
        with opened(page_of(code(rows, easy=True))) as (pg, errors, asked):
            pg.click('#screen-btn')
            until(pg, 'choose')
            press(pg, 'ArrowRight')
            press(pg, 'Space')
            until(pg, 'fight')
            m = state(pg)['screen']['match']
            self.assertEqual((m['playerName'], m['rivalName'], errors), ('fourteen chars', 'The Iron Monk\u2026', []))

    def test_a_finger_on_a_phone_picks_a_card_and_the_button_starts(self):
        with opened(page_of(code(easy=True)), size=(390, 844), phone=True) as (pg, errors, asked):
            pg.tap('#screen-btn')
            until(pg, 'choose')
            pg.wait_for_timeout(500)
            pg.touchscreen.tap(169, 619)                                                 # the card of the seventh fighter, second row (the play is turned: a point (x, y) of the page is at (390 - y, x))
            pg.wait_for_timeout(200)
            self.assertEqual((state(pg)['screen']['phase'], state(pg)['screen']['at']), ('choose', 'fighter-7'))
            pg.touchscreen.tap(152, 131)                                                 # the button
            pg.wait_for_timeout(200)
            self.assertEqual((state(pg)['screen']['phase'], state(pg)['screen']['match']['player']), ('versus', 'fighter-7'))
            self.assertEqual(errors, [])

    def test_a_second_tap_on_the_same_card_starts_too(self):
        with opened(page_of(code(easy=True)), size=(390, 844), phone=True) as (pg, errors, asked):
            pg.tap('#screen-btn')
            until(pg, 'choose')
            pg.wait_for_timeout(500)
            for _ in range(2):
                pg.touchscreen.tap(169, 474)
                pg.wait_for_timeout(200)
            self.assertEqual((state(pg)['screen']['phase'], state(pg)['screen']['match']['player']), ('versus', 'fighter-6'))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheLadder(unittest.TestCase):
    def test_every_other_fighter_once_the_last_one_is_the_champion_and_the_win_comes_after_him(self):
        with opened(page_of(quick())) as (pg, errors, asked):
            pg.evaluate('() => { window.__studio.start(); window.__studio.freeze(true); window.__studio.start(); window.__studio.run(20, [[2, "right", true], [6, "right", false], [10, "action", true], [14, "action", false]]); }')
            met, status = [], 'playing'
            for _ in range(200):
                status = pg.evaluate('() => window.__studio.run(10, [])')
                if status != 'playing':
                    break
                s = state(pg)['screen']
                if s['phase'] == 'fight' and (not met or met[-1]['rival'] != s['match']['rival']):
                    met.append(s['match'])
            self.assertEqual(status, 'won')
            self.assertEqual({m['player'] for m in met}, {'fighter-2'})
            self.assertEqual([m['rival'] for m in met], ['fighter-1'] + ROLES[2:])
            self.assertEqual([m['champion'] for m in met], [False] * 6 + [True])
            self.assertEqual([m['arena'] for m in met], [0, 0, 1, 2, 2, 3, 4])             # the arenas in order, the last one for the champion
            self.assertEqual(errors, [])

    def test_two_fighters_the_number_a_customer_may_ask_are_one_fight_and_it_is_the_champions(self):
        art, files = make_art(ROLES[:2])
        with opened(page_of(quick([{'role': r, 'name': n} for r, n in zip(ROLES[:2], NAMES)][:2]), art=art), files) as (pg, errors, asked):
            pg.click('#screen-btn')
            until(pg, 'choose')
            press(pg, 'ArrowDown')                                                       # one row: nothing to move to
            self.assertEqual(state(pg)['screen']['at'], 'fighter-1')
            press(pg, 'Space')
            m = state(pg)['screen']['match']
            self.assertEqual((m['rival'], m['number'], m['total'], m['champion']), ('fighter-2', 1, 1, True))
            pg.wait_for_function('() => window.__studio.stats().status === "won"', timeout=15000)
            self.assertEqual(errors, [])

    def test_only_the_arena_of_the_fight_holds_its_video(self):
        live = [f'assets/148ai-live-{n}.mp4' for n in range(5)]
        clip = (Path(__file__).parent / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes()
        with opened(page_of(quick(hold=0.8), art={**ART, 'live': live}), {**FILES, **{p: clip for p in live}}) as (pg, errors, asked):
            pg.click('#screen-btn')
            until(pg, 'choose')
            press(pg, 'Space')
            pg.wait_for_function('() => { const m = window.__studio.roster().screen.match; return m && m.arena === 1; }', timeout=20000)
            pg.wait_for_timeout(400)
            self.assertEqual(state(pg)['arenas'], 1)
            self.assertEqual(pg.evaluate('() => [...document.querySelectorAll("video")].filter(v => v.getAttribute("src")).length'), 1)
            self.assertIn('148ai-live-1.mp4', asked)
            self.assertNotIn('148ai-live-3.mp4', asked)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class WhatStopsAndWhatDoesNot(unittest.TestCase):
    def test_a_strip_that_does_not_load_does_not_hold_the_fight(self):
        files = {k: v for k, v in FILES.items() if k != 'assets/148ai-motion-fighter-2-walk.webp'}
        with opened(page_of(code(easy=True)), files) as (pg, errors, asked):
            pg.click('#screen-btn')
            until(pg, 'choose')
            press(pg, 'Space')
            until(pg, 'fight', timeout=5000)                                             # not the 8 seconds a slow network may take

    def test_a_list_that_leaves_a_fighter_out_is_refused_by_name(self):
        rows = [{'role': r, 'name': n} for r, n in zip(ROLES, NAMES)][:7]
        with opened(page_of(code(rows))) as (pg, errors, asked):
            self.assertTrue(any('missing: fighter-8' in e for e in errors), errors)

    def test_a_fighter_without_a_picture_is_no_card_and_no_opponent(self):
        """The game's code names eight and one picture never came (assemble: roster_gone): seven cards, six opponents, no error."""
        art, files = make_art()
        files = {k: v for k, v in files.items() if 'fighter-2' not in k}
        art = {**art, 'sprites': {r: p for r, p in art['sprites'].items() if r != 'fighter-2'}, 'motions': {r: v for r, v in art['motions'].items() if r != 'fighter-2'},
               'roster': [r for r in ROLES if r != 'fighter-2'], 'roster_gone': ['fighter-2']}
        with opened(page_of(quick(), art=art), files) as (pg, errors, asked):
            pg.click('#screen-btn')
            until(pg, 'choose')
            press(pg, 'ArrowRight')
            self.assertEqual((state(pg)['screen']['fighters'], state(pg)['screen']['at']), (7, 'fighter-3'))
            press(pg, 'Space')
            until(pg, 'fight')
            self.assertEqual(state(pg)['screen']['match']['total'], 6)
            self.assertEqual(errors, [])

    def test_a_game_that_never_shows_the_screen_is_refused(self):
        with opened(page_of(code(easy=True).replace('if (s.roster.update(dt, input)) return;', 'if (true) return;'))) as (pg, errors, asked):
            pg.click('#screen-btn')
            pg.wait_for_timeout(1000)
            self.assertTrue(any('opens on the choosing screen' in e for e in errors), errors)

    def test_the_customer_of_the_photo_stands_on_the_screen_and_fights_with_the_picture_of_g_hero(self):
        """'hero' has motions and no sprite: its standing picture is g.hero(). With its strips missing the picture itself is what must be drawn."""
        art, files = make_art()
        motions = {('hero' if r == 'fighter-8' else r): v for r, v in art['motions'].items() if r != 'fighter-8'}
        files['assets/148ai-hero-1.png'] = files.pop('assets/148ai-sprite-fighter-8.png')
        art = {**art, 'motions': motions, 'hero': 'assets/148ai-hero-1.png', 'sprites': {r: p for r, p in art['sprites'].items() if r != 'fighter-8'}, 'kinds': {r: 'hero' for r in ROLES[:7]}, 'roster': ['hero'] + ROLES[:7]}
        files = {k: v for k, v in files.items() if 'motion-fighter-8' not in k}
        rows = [{'role': 'hero', 'name': 'Me'}] + [{'role': r, 'name': n} for r, n in zip(ROLES[:7], NAMES)]
        with opened(page_of(code(rows, easy=True), art=art), files) as (pg, errors, asked):
            pg.click('#screen-btn')
            until(pg, 'choose')
            pg.wait_for_timeout(300)
            big = pg.evaluate("""() => { const cv = document.getElementById('game'), d = cv.getContext('2d').getImageData(0, 0, Math.floor(cv.width * 0.3), cv.height).data; let n = 0;
              for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - 250) < 12 && Math.abs(d[i + 1] - 220) < 12 && Math.abs(d[i + 2] - 70) < 12) n++; return n; }""")
            self.assertGreater(big, 5000)                                                # the big figure beside the cards, in the colour of the customer's cartoon
            self.assertEqual(errors, [])

    def test_the_probe_of_every_build_finds_nothing_in_a_game_written_as_the_note_says(self):
        r = P.probe_html(page_of(), files=FILES)
        self.assertEqual(r['findings'], [])

    def test_the_screen_speaks_hebrew(self):
        he = code(easy=True).replace("lang: 'en'", "lang: 'he'")
        with opened(page_of(he, lang='he'), size=(390, 844), phone=True) as (pg, errors, asked):
            pg.tap('#screen-btn')
            until(pg, 'choose')
            words = pg.evaluate("""() => new Promise(res => { const c = document.getElementById('game').getContext('2d'), was = c.fillText, seen = new Set();
              c.fillText = function (t) { seen.add(String(t)); return was.apply(this, arguments); }; setTimeout(() => { c.fillText = was; res([...seen]); }, 300); })""")
            self.assertTrue({'בחרו לוחם', 'לקרב!', 'Kai', 'Titan'} <= set(words), words)
            self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
