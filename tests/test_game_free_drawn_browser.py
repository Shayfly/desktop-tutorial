"""What a game with Google's pictures still draws with code, measured in a real Chromium (omni_prod/game_free/drawn.py; the owner 2026-12-25: characters, arenas, pitches and worlds are
pictures, never code). A table of games: what must be seen, and, more important, what must not. The kit's own three sample games are real game code of three kinds.
NOT tested here: games a model wrote for a real customer, real Google pictures. Browser-only. Mutations: tests/negative_controls/game_free_drawn.json (browser)."""
from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from omni_prod.game_free import assemble
from omni_prod.game_free import drawn as D
from omni_prod.game_free import drawn_return as DR
from omni_prod.game_moves import PEOPLE_KINDS
from tests import test_game_roster_browser as RB
from tests.test_game_free_browser import HAVE_BROWSER

SAMPLES = Path(__file__).resolve().parent.parent / 'omni_prod' / 'game_free' / 'samples'
STAGE, MAN_PICTURE = 'assets/148ai-stage-1.png', 'assets/148ai-sprite-man.png'
ART = {'stages': [STAGE], 'sprites': {'man': MAN_PICTURE}}


def _png(im) -> bytes:
    out = io.BytesIO()
    im.save(out, 'PNG')
    return out.getvalue()


def files() -> dict:
    stage, man = Image.new('RGB', (1280, 720), (90, 140, 200)), Image.new('RGBA', (200, 300), (0, 0, 0, 0))
    ImageDraw.Draw(stage).rectangle((0, 480, 1280, 720), fill=(60, 130, 60))
    ImageDraw.Draw(man).ellipse((20, 10, 180, 290), fill=(200, 60, 60, 255))
    return {STAGE: _png(stage), MAN_PICTURE: _png(man)}


def put(directory, code, art=ART, pictures=None) -> None:
    (Path(directory) / 'index.html').write_text(assemble.build_page(code, title='t', lang='en', art=art), encoding='utf-8')
    for name, data in (files() if pictures is None else pictures).items():
        (Path(directory) / name).parent.mkdir(exist_ok=True)
        (Path(directory) / name).write_bytes(data)


def measured(code, art=ART, pictures=None) -> dict:
    with tempfile.TemporaryDirectory() as d:
        put(d, code, art, pictures)
        out = D.measure_dir(d)
    assert out['status'] == 'measured', out
    return out


def game(draw, ui='', update=''):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#000000', text: '#ffffff', accent: '#ffcc00' }, "
            "controls: { pointer: 'drag' }, init: function (g) { g.state.x = 300; g.state.t = 0; }, "
            "update: function (g, dt, input) { var s = g.state, W = g.W, H = g.H; g.play = { x: 0, y: 0, w: W, h: H }; s.t += dt; s.x += input.pointer.dx + (input.x || 0) * 200 * dt; " + update + " }, "
            "draw: function (g, c) { var s = g.state, W = g.W, H = g.H, A = Studio.art, x = s.x, y = H * 0.9; " + draw + " }, drawUI: function (g, c) { var W = g.W, H = g.H; " + ui + " } });")


STAGED = "A.backdrop(c, g, g.stage(0)); "
HERO = "g.drawSprite(c, 'man', s.x, H * 0.9, H * 0.3, {}); "
CLEAN = STAGED + HERO
MAN = ("[['#222', x - 14, y - 60, 12, 60], ['#222', x + 4, y - 60, 12, 60], ['#c33', x - 18, y - 130, 38, 72], ['#fc9', x - 30, y - 126, 12, 50], ['#fc9', x + 20, y - 126, 12, 50]]"
       ".forEach(function (r) { c.fillStyle = r[0]; c.fillRect(r[1], r[2], r[3], r[4]); }); c.fillStyle = '#fc9'; c.beginPath(); c.arc(x, y - 148, 20, 0, 7); c.fill(); ")
GRASS = "for (var i = 0; i < 40; i++) { c.fillStyle = i % 2 ? '#2a2' : '#292'; c.fillRect(i * W / 40, H * 0.89, W / 40 + 1, H * 0.11); } "
OFF_SCREEN = "s.cv = s.cv || new OffscreenCanvas(100, 100); var q = s.cv.getContext('2d'); q.fillStyle = '#484'; q.fillRect(0, 0, 100, 100); "

WORLDS = {          # what is drawn, and the share of the screen it covers
    'a floor as one path': (STAGED + "c.fillStyle = '#282'; c.beginPath(); c.moveTo(0, H); c.lineTo(0, H * 0.7); c.lineTo(W, H * 0.7); c.lineTo(W, H); c.fill();" + HERO, 0.3),
    'a sky as a gradient': (STAGED + "c.fillStyle = g.gfx.vgrad(c, 0, H * 0.5, [[0, '#0b1a3a'], [1, '#1d3b73']]); c.fillRect(0, 0, W, H * 0.5);", 0.5),
    'a pitch of six hundred tiles': (STAGED + "for (var i = 0; i < 60; i++) for (var j = 0; j < 10; j++) { c.fillStyle = (i + j) % 2 ? '#2a2' : '#292'; c.fillRect(i * W / 60, H * 0.7 + j * H * 0.03, W / 60 + 1, H * 0.03 + 1); }" + HERO, 0.3),
    'bushes of circles that meet': (STAGED + "for (var i = 0; i < 30; i++) { c.fillStyle = '#383'; c.beginPath(); c.arc(i * W / 28, H * 0.92, H * 0.09, 0, 7); c.fill(); }" + HERO, 0.168),
    'a floor made off the screen': (STAGED + OFF_SCREEN + "c.drawImage(s.cv, 0, H * 0.6, W, H * 0.4);" + HERO, 0.4),
    'a floor of a pattern made in code': (STAGED + OFF_SCREEN + "c.fillStyle = c.createPattern(s.cv, 'repeat'); c.fillRect(0, H * 0.7, W, H * 0.3);" + HERO, 0.3),
    'a picture cut above a floor in code': ("c.fillStyle = '#282'; c.fillRect(0, 0, W, H); c.save(); c.beginPath(); c.rect(0, 0, W, H * 0.6); c.clip(); " + STAGED + "c.restore();", 0.4),
    'a floor that moves with the camera': ("g.cam.x = s.x; " + STAGED + "c.fillStyle = '#282'; c.fillRect(g.cam.x, H * 0.75, W, H * 0.25); " + HERO, 0.25),
}
NOTHING = {
    'pictures only': CLEAN,
    'a colour under the picture': "c.fillStyle = '#282'; c.fillRect(0, 0, W, H); " + CLEAN,
    'night, a vignette and a glow': CLEAN + "c.fillStyle = 'rgba(0,0,40,0.5)'; c.fillRect(0, 0, W, H); A.vignette(c, g, 0.9); g.gfx.glow(c, W / 2, H / 2, 300, '#ffd', 0.9);",
    'light that is added': CLEAN + "c.save(); c.globalCompositeOperation = 'lighter'; c.fillStyle = '#334'; c.fillRect(0, 0, W, H); c.restore();",
    'the score, a question and a button': (CLEAN + "c.fillStyle = '#123'; c.fillRect(0, 0, W, H * 0.1); g.gfx.text(c, 'Score 12', W * 0.5, H * 0.05, { size: 24 }); c.fillStyle = '#345'; "
                                           "g.gfx.rrect(c, W * 0.25, H * 0.3, W * 0.5, H * 0.4, 20); c.fill(); g.gfx.text(c, 'What is 2 + 2?', W / 2, H * 0.5, { size: 30 });"),
    'two health bars': CLEAN + ("[0.05, 0.55].forEach(function (f) { c.fillStyle = '#222'; c.fillRect(W * f, 20, W * 0.4, 30); c.fillStyle = '#e33'; c.fillRect(W * f + 3, 23, W * 0.3, 24); c.fillStyle = '#f88'; "
                                "c.fillRect(W * f + 3, 23, W * 0.3, 6); c.fillStyle = '#fff'; c.fillRect(W * f, 48, W * 0.4, 2); c.strokeStyle = '#ff0'; c.strokeRect(W * f, 20, W * 0.4, 30); });"),
    'a flash now and then': CLEAN + "if (s.t % 3 < 0.3) { c.fillStyle = '#fff'; c.fillRect(0, 0, W, H); }",
    'an explosion now and then': CLEAN + "if (s.t % 3 < 0.5) ['#f00', '#fa0', '#ff0', '#fff', '#f55', '#fd8'].forEach(function (k, i) { c.fillStyle = k; g.gfx.circle(c, W * 0.6, H * 0.4, 90 - i * 12); c.fill(); });",
    'a hat on a character that is a picture': CLEAN + "['#111', '#a22', '#fd3', '#fff', '#22a', '#2a2'].forEach(function (k, i) { c.fillStyle = k; c.beginPath(); c.arc(x, H * 0.7 + i * 8, 40 - i * 3, 0, 7); c.fill(); });",
    'a cape of one path on a character that is a picture': CLEAN + "c.fillStyle = '#a22'; c.beginPath(); c.moveTo(x - 30, H * 0.65); [[30, 0.65], [34, 0.7], [38, 0.78], [40, 0.88], [0, 0.86], [-40, 0.88], [-34, 0.72]].forEach(function (p) { c.lineTo(x + p[0], H * p[1]); }); c.fill();",
    'a card of the kit': CLEAN + "c.fillStyle = '#357'; g.gfx.rrect(c, W * 0.7, H * 0.1, W * 0.16, H * 0.4, 10); c.fill();",
    'the lines of a pitch on the picture': CLEAN + "c.strokeStyle = '#fff'; c.lineWidth = 6; c.strokeRect(W * 0.1, H * 0.6, W * 0.8, H * 0.35); c.beginPath(); c.arc(W / 2, H * 0.78, 80, 0, 7); c.stroke();",
    'coins and a ball of the library': CLEAN + "for (var i = 0; i < 12; i++) A.coin(c, 60 + i * 90, H * 0.4, 14, g.time); A.ball(c, s.x + 90, H * 0.8, 40, g.time);",
    'a floor in drawUI': (CLEAN, "c.fillStyle = '#135'; c.fillRect(0, H * 0.7, W, H * 0.3);"),
    'bursts of the kit': (CLEAN, '', "if (Math.floor(s.t * 4) !== s.b) { s.b = Math.floor(s.t * 4); g.burst(W / 2, H / 2, { n: 60, color: ['#f00', '#ff0', '#fff'], size: 60, shape: 'square', life: 1 }); }"),
}




def fill(colour, x, y, w, h):
    return f"c.fillStyle = '{colour}'; c.fillRect({x}, {y}, {w}, {h}); "


def disc(colour, x, y, r):
    return f"c.fillStyle = '{colour}'; c.beginPath(); c.arc({x}, {y}, {r}, 0, 7); c.fill(); "


def words(text, x, y):
    return f"g.gfx.text(c, '{text}', {x}, {y}, {{ size: 24 }}); "


# found, and never sent back for a repair: what each is taken for ('world' or 'character'), always with sure=False
MAYBE = {
    'a bar of buttons at the bottom': ('world', STAGED + fill('#446', '0', 'H * 0.82', 'W', 'H * 0.18') + words('HP 80', 'W * 0.2', 'H * 0.9') + HERO),
    'a dialog': ('world', STAGED + fill('#446', 'W * 0.05', 'H * 0.7', 'W * 0.9', 'H * 0.26') + words('Hello traveller', 'W / 2', 'H * 0.8') + HERO),
    'a question a little larger than a panel': ('world', STAGED + fill('#446', 'W * 0.22', 'H * 0.2', 'W * 0.55', 'H * 0.5') + words('What is it?', 'W / 2', 'H * 0.4') + HERO),
    'a chess board under pictures': ('world', STAGED + "var q = H * 0.11; for (var i = 0; i < 64; i++) { c.fillStyle = (i + (i >> 3)) % 2 ? '#eed' : '#753'; c.fillRect(W / 2 - q * 4 + (i % 8) * q, H * 0.06 + (i >> 3) * q, q, q); } "
                                              "for (i = 0; i < 16; i++) g.drawSprite(c, 'man', W / 2 - q * 3.5 + (i % 8) * q, H * 0.06 + ((i >> 3) + 1) * q, q * 0.9, {});"),
    'a wall of gems from side to side': ('world', STAGED + "for (var i = 0; i < 80; i++) { c.fillStyle = ['#e55', '#5c5', '#55e', '#fc5'][i * 7 % 4]; c.fillRect((i % 16) * W / 16, H * 0.5 + (i >> 4) * H * 0.1, W / 16 + 1, H * 0.1 + 1); } " + HERO),
    'a well of falling blocks': ('world', STAGED + fill('#446', 'W * 0.35', '0', 'W * 0.3', 'H') + HERO),
    'a dark night': ('world', STAGED + fill('rgba(0,0,90,0.75)', '0', '0', 'W', 'H') + HERO),
    'a black cave with a lamp': ('world', STAGED + "c.fillStyle = '#000'; c.beginPath(); c.rect(0, 0, W, H); c.arc(s.x, H * 0.75, H * 0.35, 0, 7, true); c.fill('evenodd');" + HERO),
    'a thin floor': ('world', STAGED + fill('#282', '0', 'H * 0.88', 'W', 'H * 0.12') + HERO),
    'a band across the middle': ('world', STAGED + fill('#446', '0', 'H * 0.3', 'W', 'H * 0.2') + HERO),
    'a net of thick lines': ('world', STAGED + "c.strokeStyle = '#fff'; c.lineWidth = 9; for (var i = 0; i <= 20; i++) { c.beginPath(); c.moveTo(i * W / 20, 0); c.lineTo(i * W / 20, H); c.stroke(); } "
                                      "for (i = 0; i <= 11; i++) { c.beginPath(); c.moveTo(0, i * H / 11); c.lineTo(W, i * H / 11); c.stroke(); }" + HERO),
    'a target': ('character', STAGED + "['#fff', '#111', '#28f', '#e33', '#fd0'].forEach(function (k, i) { c.fillStyle = k; c.beginPath(); c.arc(W * 0.7, H * 0.4, H * (0.14 - i * 0.027), 0, 7); c.fill(); });"),
    'a trail of circles': ('character', STAGED + "for (var i = 0; i < 14; i++) { c.fillStyle = ['#fff', '#adf', '#5af'][i % 3]; c.beginPath(); c.arc(W * 0.7 + Math.sin(i * 0.15) * 30, H * 0.3 + i * 12, 16 - i, 0, 7); c.fill(); }"),
    'a car from above': ('character', STAGED + fill('#c22', 'W * 0.45', 'H * 0.7', '60', '110') + fill('#fff', 'W * 0.45 + 8', 'H * 0.72', '44', '20') + fill('#111', 'W * 0.45 - 6', 'H * 0.71', '8', '24')
                         + fill('#111', 'W * 0.45 + 58', 'H * 0.71', '8', '24') + fill('#fd0', 'W * 0.45 + 4', 'H * 0.7', '10', '6')),
    'a gauge that stands': ('character', STAGED + fill('#eee', 'W * 0.9', 'H * 0.3', '40', '200') + "['#e33', '#fa0', '#fd0', '#5c5'].forEach(function (k, i) { c.fillStyle = k; c.fillRect(W * 0.9 + 4, H * 0.3 + 4 + i * 48, 32, 46); });"),
    'a man of strokes in one colour': ('character', STAGED + "c.strokeStyle = '#111'; c.lineWidth = 9; c.beginPath(); c.arc(x, y - 150, 22, 0, 7); c.stroke(); [[0, -128, 0, -60], [0, -60, -24, 0], [0, -60, 24, 0], [0, -115, -30, -80], [0, -115, 30, -80]]"
                                                    ".forEach(function (l) { c.beginPath(); c.moveTo(x + l[0], y + l[1]); c.lineTo(x + l[2], y + l[3]); c.stroke(); });"),
    'an inventory with pictures over the game': ('world', CLEAN + fill('#446', '0', 'H * 0.8', 'W', 'H * 0.2') + "for (var i = 0; i < 4; i++) g.drawSprite(c, 'man', W * (0.2 + i * 0.2), H * 0.99, H * 0.17, {});"),
    'a quiz of a card on a zone': ('world', STAGED + fill('#446', '0', '0', 'W', 'H * 0.4') + fill('#fff', 'W * 0.2', 'H * 0.1', 'W * 0.6', 'H * 0.2') + words('What is it?', 'W / 2', 'H * 0.2')),
    'two halves to touch while nobody is on the screen': ('world', STAGED + fill('#46a', '0', 'H * 0.8', 'W * 0.5', 'H * 0.2') + fill('#a64', 'W * 0.5', 'H * 0.8', 'W * 0.5', 'H * 0.2')),
    'a man of shapes beside a hero that is a picture': ('character', STAGED + "g.drawSprite(c, 'man', W * 0.8, H * 0.9, H * 0.3, {}); " + MAN),
}


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheTable(unittest.TestCase):
    def test_a_world_drawn_with_code_is_seen_whatever_it_is_made_of(self):
        for name, (draw, share) in WORLDS.items():
            with self.subTest(name):
                out = measured(game(draw))
                self.assertIsNotNone(out['world'], out)
                self.assertAlmostEqual(out['world']['share'], share, delta=0.03)          # the character stands in front of a little of it
                self.assertTrue(out['world']['sure'], out)
                self.assertIsNone(out['character'])

    def test_where_it_is_on_the_screen(self):
        w = measured(game(WORLDS['a floor as one path'][0]))['world']
        self.assertEqual((w['x0'], w['x1'], w['y1']), (0, 1, 1))
        self.assertAlmostEqual(w['y0'], 0.7, delta=0.01)

    def test_what_is_no_world_and_no_character(self):
        for name, parts in NOTHING.items():
            with self.subTest(name):
                out = measured(game(*((parts,) if isinstance(parts, str) else parts)))
                self.assertEqual((out['world'], out['character'], out['scenery']), (None, None, []), out)

    def test_what_may_be_something_else_is_found_and_never_sure(self):
        for name, (kind, draw) in MAYBE.items():
            with self.subTest(name):
                out = measured(game(draw))
                self.assertEqual({k: (out[k] or {}).get('sure') for k in ('world', 'character')}, {'world': None, 'character': None, kind: False}, out)

    def test_a_fighter_that_fills_the_screen_is_a_character(self):
        out = measured(game(STAGED + "c.save(); c.translate(W * 0.3, H * 0.95); c.scale(2.85, 2.85); x = 0; y = 0; " + MAN + "c.restore();"))
        self.assertEqual((out['world'], out['character']['sure']), (None, True), out)

    def test_letters_on_a_background_of_code_do_not_hide_it(self):
        out = measured(game(fill('#48c', '0', '0', 'W', 'H') + words('Score 12', 'W / 2', 'H * 0.1') + "g.drawSprite(c, 'man', s.x, H * 0.9, H * 0.3, {});"))
        self.assertTrue(out['world']['sure'], out)

    def test_a_game_that_ends_at_once_is_not_measured(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, game(WORLDS['a floor as one path'][0], '', "if (s.t > 0.2) g.win();"))
            out = D.measure_dir(d)
        self.assertEqual(out['status'], 'NOT_RUN')
        self.assertIn('moments of play were seen', out['reason'])

    def test_a_character_of_shapes_and_of_the_library(self):
        for name, draw, library in (('shapes', STAGED + MAN, False), ('library', STAGED + "A.character(c, x, y, { scale: 1.5, t: g.time });", True), ('blob', STAGED + "A.blob(c, x, y, 60, g.time, '#8e5bd6', 1);", True)):
            with self.subTest(name):
                out = measured(game(draw))
                self.assertIsNone(out['world'])
                self.assertEqual(((out['character'] or {}).get('library'), (out['character'] or {}).get('sure')), (library, True), out)

    def test_one_shape_of_a_characters_size_is_said_and_is_not_called_a_character(self):
        body = "[[-20, 0], [-8, -70], [-34, -120], [-14, -130], [-16, -170], [16, -170], [14, -130], [34, -120], [8, -70], [20, 0]]"
        for name, draw, off in (
                ('a path', "c.fillStyle = '#c33'; c.beginPath(); " + body + ".forEach(function (p, i) { c[i ? 'lineTo' : 'moveTo'](x + p[0], y + p[1]); }); c.fill();", False),
                ('a Path2D', "var p2 = new Path2D(); " + body + ".forEach(function (p, i) { p2[i ? 'lineTo' : 'moveTo'](x + p[0], y + p[1]); }); c.fillStyle = '#c33'; c.fill(p2);", False),
                ('made off the screen', "s.cv = s.cv || new OffscreenCanvas(80, 180); var q = s.cv.getContext('2d'); q.fillStyle = '#c33'; q.fillRect(20, 40, 40, 140); q.fillStyle = '#fc9'; q.fillRect(25, 0, 30, 40); "
                 "c.drawImage(s.cv, x - 40, y - 180);", True)):
            with self.subTest(name):
                out = measured(game(STAGED + draw))
                self.assertEqual((out['world'], out['character']), (None, None), out)
                self.assertEqual((out['single'] or {}).get('off_screen'), off, out)
                self.assertAlmostEqual(out['single']['tall'], {'made off the screen': 180}.get(name, 170) / 540, delta=0.05)

    def test_a_ball_a_hat_letters_and_a_card_are_no_single_shape(self):
        for name in ('pictures only', 'the score, a question and a button', 'two health bars', 'a hat on a character that is a picture', 'a cape of one path on a character that is a picture', 'a card of the kit', 'the lines of a pitch on the picture', 'coins and a ball of the library', 'a floor in drawUI', 'bursts of the kit'):
            with self.subTest(name):
                parts = NOTHING[name]
                self.assertIsNone(measured(game(*((parts,) if isinstance(parts, str) else parts)))['single'])

    def test_a_world_made_off_the_screen_is_no_picture(self):
        """OffscreenCanvas stays a name a game may use: refusing it would refuse games that were delivered with it. What it draws is measured as what it is, the game's own drawing, also as an ImageBitmap."""
        for name, how in (('the canvas', 's.cv'), ('an ImageBitmap', 's.cv.transferToImageBitmap()')):
            with self.subTest(name):
                self.assertAlmostEqual(measured(game(STAGED + OFF_SCREEN + "c.drawImage(" + how + ", 0, H * 0.6, W, H * 0.4);"))['world']['share'], 0.4, delta=0.02)

    def test_a_character_that_stands_on_a_ground_of_code_is_seen_beside_it(self):
        out = measured(game(GRASS + MAN))
        self.assertEqual(out['character']['shapes'], 6)
        self.assertAlmostEqual(out['world']['share'], 0.11, delta=0.02)

    def test_every_figure_is_counted(self):
        """A repair of one is judged by how many are left: a count that stops at four hides it."""
        six = "for (var k = 0; k < 6; k++) { x = W * (0.1 + 0.15 * k); " + MAN + " }"
        self.assertEqual(measured(game(STAGED + six))['character']['count'], 6)

    def test_a_bar_is_told_from_a_floor(self):
        strip = STAGED + fill('#446', '0', 'H * 0.82', 'W', 'H * 0.18')
        self.assertEqual([measured(game(d))['world']['bar'] for d in (strip + HERO, strip + words('HP 80', 'W * 0.2', 'H * 0.9') + HERO, HERO + strip)], [False, True, True])

    def test_a_tree_of_the_library_is_scenery(self):
        self.assertEqual(measured(game(CLEAN + "A.tree(c, W * 0.7, H * 0.9, 3, 0, g.time);"))['scenery'], ['tree'])

    def test_separate_pieces_are_only_measured(self):
        out = measured(game(CLEAN + "for (var i = 0; i < 12; i++) { c.fillStyle = '#28c'; g.gfx.rrect(c, W * 0.2 + (i % 4) * W * 0.16, H * 0.15 + Math.floor(i / 4) * H * 0.25, W * 0.13, H * 0.21, 12); c.fill(); }"))
        self.assertEqual((out['world'], out['character']), (None, None))
        self.assertGreater(out['pieces'], 0.3)


FOE_PICTURE = 'assets/148ai-sprite-foe.png'
FOE = {'stages': [STAGE], 'sprites': {'man': MAN_PICTURE, 'foe': FOE_PICTURE}, 'kinds': {'man': 'hero', 'foe': 'enemy'}}
HERO_LEFT = "g.drawSprite(c, 'man', W * 0.2 + s.x * 0.05, H * 0.9, H * 0.3, {}); "
WALKS = "x = W * (0.6 + 0.25 * Math.sin(s.t)); " + MAN          # a man of shapes who walks to and fro beside the hero
SWORD = ("[['#222', 0, -30, 8, 40], ['#a62', -14, -36, 36, 8], ['#ccd', -4, -150, 16, 114], ['#eef', 0, -150, 6, 114], ['#fd0', 0, 10, 8, 8]].forEach(function (p) { c.fillStyle = p[0]; c.fillRect(x + p[1], y + p[2], p[3], p[4]); });")


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class BesideTheHero(unittest.TestCase):
    """A man of shapes beside a hero that is a picture: what is recorded, and by which signs."""
    def one(self, draw, update='', art=FOE):
        out = measured(game(STAGED + draw, '', update), art, {**files(), FOE_PICTURE: files()[MAN_PICTURE]})
        self.assertFalse((out['character'] or {}).get('sure'), out)          # never sure, so never sent back
        return DR.would_return(out), out

    def test_an_enemy_of_shapes_whose_picture_was_never_drawn(self):
        (row,), out = self.one(HERO_LEFT + WALKS)
        self.assertEqual((row['roles'], row['sent_back']), (['foe'], False))
        self.assertGreater(row['seconds'], 20, out)

    def test_each_sign_is_needed(self):
        cam = "g.cam.x = 150 * Math.sin(s.t); "
        for name, draw, update in (
                ('his picture is drawn too', HERO_LEFT + WALKS + "if (s.t > 20) g.drawSprite(c, 'foe', W * 0.5, H * 0.9, H * 0.3, {}); ", ''),
                ('he is there for a moment', HERO_LEFT + "if (s.t < 8) { " + WALKS + " }", ''),
                ('he is far smaller than the hero', "g.drawSprite(c, 'man', W * 0.2, H * 0.95, H * 0.6, {}); " + WALKS, ''),
                ('he stands still', HERO_LEFT + "x = W * 0.7; " + MAN, ''),
                ('a flag of the world while the camera follows the hero', "g.drawSprite(c, 'man', g.cam.x + W * 0.2, H * 0.9, H * 0.3, {}); " + "x = W * 0.7; " + MAN, cam),
                ('a button that stays on the screen while the camera moves', HERO_LEFT + "x = g.cam.x + W * 0.7; " + MAN, cam),
                ('a sword that goes with the hero', "var h = W * (0.5 + 0.3 * Math.sin(s.t)); g.drawSprite(c, 'man', h, H * 0.9, H * 0.3, {}); x = h + 70 + 20 * Math.sin(s.t * 5); " + SWORD, '')):
            with self.subTest(name):
                self.assertEqual(self.one(draw, update)[0], [])

    def test_a_camera_that_moves_hides_no_fighter(self):
        """At the edge of the world the kit draws a strip of the background, as high as the screen: it is not the hero."""
        (row,), out = self.one(HERO_LEFT + WALKS, "g.cam.x = 150 * Math.sin(s.t * 0.7); ")
        self.assertGreater(row['seconds'], 35, out)

    def test_known_missed_an_enemy_without_a_picture(self):
        rows, out = self.one(HERO_LEFT + WALKS, art={'stages': [STAGE], 'sprites': {'man': MAN_PICTURE}, 'kinds': {'man': 'hero'}})
        self.assertEqual((rows, out['never_drawn'], out['beside']['moves']), ([], [], True))

    def test_known_wrong_a_boss_who_comes_later_while_something_else_moves(self):
        """The reason this is recorded and not sent back: the boss has a picture, the play ends before he comes, and a thing of a man's size moves meanwhile."""
        boss = dict(FOE, kinds={'man': 'hero', 'foe': 'boss'})
        (row,), _ = self.one(HERO_LEFT + WALKS + "if (s.t > 100) g.drawSprite(c, 'foe', W * 0.5, H * 0.9, H * 0.3, {}); ", art=boss)
        self.assertEqual(row['roles'], ['foe'])

    def test_the_kinds_that_are_people_are_the_repositorys(self):
        self.assertEqual(D.PEOPLE, PEOPLE_KINDS)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class RealGames(unittest.TestCase):
    def test_three_sample_games_that_draw_everything_with_code(self):
        """A platform game, a penalty shoot-out and a ski run: the kit's own samples, written before the pictures."""
        for name, scenery, library in (('hero', ['hills', 'cloud', 'block'], True), ('penalty', [], True), ('ski', [], False)):
            with self.subTest(name):
                out = measured((SAMPLES / f'{name}.js').read_text(encoding='utf-8'))
                self.assertGreater(out['world']['share'], 0.95)
                self.assertEqual(out['scenery'], scenery)
                self.assertEqual(out['character']['library'], library)

    def test_a_fighting_game_of_pictures_with_the_kits_choosing_screen(self):
        nobody = "s.roster.update(dt, { pressed: function () { return false; }, pointer: { x: 0, y: 0 } })"          # nobody chooses: the choosing screen stays
        for name, code in (('the fights', RB.code()), ('the choosing screen', RB.code().replace('s.roster.update(dt, input)', nobody))):
            with self.subTest(name):
                out = measured(code, RB.ART, RB.FILES)
                self.assertEqual((out['world'], out['character'], out['scenery']), (None, None, []), out)

    def test_the_script_of_the_sandbox_says_the_same(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, game(WORLDS['a floor as one path'][0]))
            script = Path(d) / 'drawn_script.py'
            script.write_text(D.sandbox_script(), encoding='utf-8')
            done = subprocess.run([sys.executable, str(script)], cwd=d, capture_output=True, text=True, timeout=180)
        out = D.parse(done.stdout)
        self.assertEqual((out or {}).get('status'), 'measured', done.stderr[-500:])
        self.assertAlmostEqual(out['world']['share'], 0.3, delta=0.02)

    def test_a_game_that_throws_is_not_measured_and_nothing_is_raised(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, game('nope.nope();'))
            out = D.measure_dir(d)
        self.assertEqual(out['status'], 'NOT_RUN')
        self.assertTrue(re.search('nope', out['reason']), json.dumps(out))


if __name__ == '__main__':
    unittest.main()
