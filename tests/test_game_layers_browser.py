"""The depth layers in a real Chromium (E10's acceptance conditions): the three layers of a stage move by three different distances, the near one never covers what the game drew, and a
layer that does not load leaves the stage as it is without layers. Measured in the PIXELS of the canvas, not in what the kit says about itself. NOT measured: a real phone, a real drawing.
Browser-only: runs in browser-python's `game-clips` job. Mutations: tests/negative_controls/game_layers.json."""
from __future__ import annotations

import unittest
from unittest import mock

from PIL import Image, ImageDraw

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER, declared
from tests.test_game_layers import png

VW, VH = 960, 540
FAR, MID, NEAR, PLAYER = (255, 255, 0), (0, 0, 255), (0, 200, 0), (255, 0, 0)
FILES = {'stage-1.png': ((90, 90, 90), FAR, (0, 0, 40, 540), (960, 540)), 'layer-1-mid.webp': (None, MID, (300, 0, 340, 200), (960, 200)),
         'layer-1-near.webp': (None, NEAR, (0, 0, 960, 160), (960, 160))}
ART = {'stages': ['assets/148ai-stage-1.png'], 'walk': [{'walk_top': 0.67, 'walk_bottom': 0.95}],
       'layers': [{'mid': {'path': 'assets/148ai-layer-1-mid.webp', 'h': 200 / 540}, 'near': {'path': 'assets/148ai-layer-1-near.webp', 'h': 160 / 540}}]}
GAME = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play', win: 'won', lose: 'lost' }, theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, "
        "controls: { pointer: 'drag' }, init: function (g) { g.state.x = 0; }, update: function (g, dt, input) { g.state.x += input.pointer.dx || 0; g.cam.x = window.__walk || 0; }, draw: function (g, c) { "
        "Studio.art.backdrop(c, g, g.stage(0)); var y = window.__feet || g.H * 0.8; c.fillStyle = '#ff0000'; "
        "if (window.__code) { window.__code(g, c, y); return; } if (window.__round) { c.beginPath(); c.arc(g.cam.x + g.W / 2, y - 20, 20, 0, 7); c.fill(); } else c.fillRect(g.cam.x + g.W / 2 - 20, y - 60, 40, 60); } });")
SCAN = """([rgb, y]) => { var cv = document.getElementById('game'), d = cv.getContext('2d').getImageData(0, Math.floor(cv.height * y), cv.width, 1).data;
  for (var x = 0; x < cv.width; x++) if (Math.abs(d[x*4] - rgb[0]) + Math.abs(d[x*4+1] - rgb[1]) + Math.abs(d[x*4+2] - rgb[2]) < 60) return x * 960 / cv.width; return null; }"""
COUNT = """(rgb) => { var cv = document.getElementById('game'), d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data, n = 0, top = null;
  for (var i = 0; i < d.length; i += 4) if (Math.abs(d[i] - rgb[0]) + Math.abs(d[i+1] - rgb[1]) + Math.abs(d[i+2] - rgb[2]) < 60) { n++; if (top === null) top = Math.floor(i / 4 / cv.width); }
  return { share: n / (cv.width * cv.height), top: top === null ? null : top / cv.height }; }"""


def picture(name):
    bg, colour, box, size = FILES[name]
    im = Image.new('RGBA', size, (*bg, 255) if bg else (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=(*colour, 255))
    if name == 'layer-1-near.webp':
        ImageDraw.Draw(im).rectangle((400, 0, 439, 160), fill=(255, 0, 255, 255))          # the mark whose place is measured
    return png(im)          # a browser reads the picture by its bytes, not by its name


class Page:
    def __init__(self, missing=(), art=ART):
        self.missing, self.art = missing, art

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self.p = sync_playwright().start()
        self.b = P._launch(self.p)
        page = self.b.new_page(viewport={'width': VW, 'height': VH})
        with mock.patch.object(assemble, 'check_code', lambda code: []):          # the test's own game reads the window: where the camera and the player are
            html = assemble.build_page(declared(GAME), title='t', lang='en', art=self.art)

        def serve(route):
            name = route.request.url.rsplit('148ai-', 1)[-1]
            if route.request.url.endswith('/'):
                route.fulfill(body=html, content_type='text/html')
            elif name in FILES and name not in self.missing:
                route.fulfill(body=picture(name), content_type='image/png')
            else:
                route.fulfill(status=404, body='')
        page.route('**/*', serve)
        page.goto('http://game.test/')
        page.wait_for_function('() => window.__studio && window.__studio.stats().art.stages.loaded === 1', timeout=10000)
        page.wait_for_timeout(300)
        page.evaluate('() => { window.__studio.freeze(true); window.__studio.start(); }')
        self.page = page
        return self

    def __exit__(self, *a):
        self.b.close()
        self.p.stop()

    def at(self, walk=0, feet=None, steps=1, round_=False):
        self.page.evaluate('([w, f, r]) => { window.__walk = w; window.__feet = f; window.__round = r; }', [walk, feet, round_])
        self.page.evaluate('(n) => window.__studio.run(n, [])', steps)

    def find(self, rgb, y):
        return self.page.evaluate(SCAN, [list(rgb), y])

    def count(self, rgb):
        return self.page.evaluate(COUNT, list(rgb))

    def world_h(self):
        return self.page.evaluate('() => window.__studio.stats().H')


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheDepthLayers(unittest.TestCase):
    def test_between_two_places_of_the_camera_the_three_layers_move_by_three_distances(self):
        with Page() as p:
            def places():
                return {'far': p.find(FAR, 0.2), 'mid': p.find(MID, 0.5), 'near': p.find((255, 0, 255), 0.95)}
            p.at(0)
            before = places()
            p.at(100)
            after = places()
        self.assertNotIn(None, [*before.values(), after['mid'], after['near']], (before, after))
        far_after = after['far'] if after['far'] is not None else -20          # its stripe is at the left edge: 20 of its 40 units are still seen
        moved = {k: before[k] - after[k] for k in ('mid', 'near')}
        self.assertGreater(moved['mid'], 20 + 15, (before, after, far_after))          # the picture itself moves 20 for a camera that moved 100
        self.assertLess(moved['mid'], 85)
        self.assertGreater(moved['near'], 100 + 15, (before, after))                      # faster than the world

    def test_the_far_picture_keeps_the_speed_it_has_today(self):
        with Page() as p:
            p.at(0)
            wide = self.edge(p)
            p.at(100)
            self.assertAlmostEqual(wide - self.edge(p), 20, delta=3)

    def edge(self, p):          # where the far picture's stripe ends
        return p.page.evaluate("""() => { var cv = document.getElementById('game'), d = cv.getContext('2d').getImageData(0, Math.floor(cv.height * 0.2), cv.width, 1).data, last = -1;
          for (var x = 0; x < cv.width / 2; x++) if (d[x*4] > 200 && d[x*4+1] > 200 && d[x*4+2] < 60) last = x; return last * 960 / cv.width; }""")

    def test_the_near_layer_never_covers_the_player_wherever_he_stands(self):
        with Page() as p:
            h = p.world_h()
            p.at(0, feet=h * 0.5)
            whole = p.count(PLAYER)['share']
            self.assertGreater(whole, 0.001)
            self.assertGreater(p.count(NEAR)['share'], 0.05)          # the layer is really there
            for share in (0.78, 0.86, 0.94, 0.99):
                p.at(0, feet=h * share)
                self.assertGreater(p.count(PLAYER)['share'], whole * 0.98, f'the player stands at {share}')
                near = p.count(NEAR)
                if near['top'] is not None:
                    self.assertGreaterEqual(near['top'], share - 0.01)
            p.at(0, feet=h * 0.6, round_=True)
            ball = p.count(PLAYER)['share']
            p.at(0, feet=h * 0.97, round_=True)
            self.assertGreater(p.count(PLAYER)['share'], ball * 0.97)          # a circle drawn in code counts as well

    def test_whatever_the_game_draws_low_is_not_covered_a_picture_a_text_a_button_or_a_panel(self):
        ways = {'a picture': "var p = window.__pic = window.__pic || (function () { var k = document.createElement('canvas'); k.width = k.height = 60; var q = k.getContext('2d'); q.fillStyle = '#ff0000'; q.fillRect(0, 0, 60, 60); return k; })(); c.drawImage(p, g.cam.x + 300, y - 60, 60, 60);",
                'a text': "c.fillStyle = '#ff0000'; c.textBaseline = 'middle'; c.font = '60px sans-serif'; c.fillText('HHHH', g.cam.x + 300, y - 26);",
                'a button': "c.fillStyle = '#ff0000'; g.gfx.rrect(c, g.cam.x + 300, y - 50, 200, 50, 12); c.fill();",
                'a line': "c.strokeStyle = '#ff0000'; c.lineWidth = 20; c.beginPath(); c.moveTo(g.cam.x + 300, y - 10); c.lineTo(g.cam.x + 600, y - 10); c.stroke();",
                'an outline': "c.strokeStyle = '#ff0000'; c.lineWidth = 30; c.strokeRect(g.cam.x + 300, y - 80, 200, 65);",
                'a turned line': "c.save(); c.translate(g.cam.x + 400, y - 20); c.rotate(Math.PI / 2); c.strokeStyle = '#ff0000'; c.lineWidth = 40; c.beginPath(); c.moveTo(0, -100); c.lineTo(0, 100); c.stroke(); c.restore();",
                'a panel': "c.fillStyle = '#ff0000'; c.fillRect(g.cam.x + g.W * 0.1, y - 90, g.W * 0.8, 90);",
                'a Path2D': "var q = new Path2D(); q.rect(g.cam.x + 300, y - 50, 90, 50); c.fillStyle = '#ff0000'; c.fill(q);"}
        with Page() as p:
            h = p.world_h()
            for name, code in ways.items():
                p.page.evaluate("(s) => { window.__code = new Function('g', 'c', 'y', s); }", code)
                p.at(100, feet=h * 0.5, steps=2)
                p.at(100, feet=h * 0.5, steps=400)
                whole = p.count(PLAYER)['share']
                self.assertGreater(whole, 0.001, name)
                p.at(100, feet=h * 0.97, steps=2)
                self.assertGreater(p.count(PLAYER)['share'], whole * 0.9, name)          # the edge rows fall between two pixels

    def test_a_wash_of_colour_over_the_whole_screen_does_not_take_the_layer_away(self):
        with Page() as p:
            p.page.evaluate("() => { window.__code = function (g, c) { c.fillStyle = 'rgba(0,0,0,0.02)'; c.fillRect(g.cam.x, 0, g.W, g.H); }; }")
            p.at(0)
            self.assertGreater(p.count(NEAR)['share'], 0.05)

    def test_a_panel_near_the_edges_and_a_ground_are_not_taken_for_a_wash(self):
        with Page() as p:
            for name, box in (('a panel', 'g.cam.x + g.W * 0.04, g.H * 0.04, g.W * 0.92, g.H * 0.92'), ('a ground', 'g.cam.x, g.H * 0.8, g.W, g.H * 0.2')):
                p.page.evaluate("(s) => { window.__code = new Function('g', 'c', s); window.__studio.start(); }", f"c.fillStyle = '#ff0000'; c.fillRect({box});")
                p.at(0)
                self.assertGreater(p.count(PLAYER)['share'], {'a panel': 0.92 * 0.92, 'a ground': 0.2}[name] * 0.97, name)
            p.page.evaluate("() => { window.__code = function (g, c) { c.fillStyle = 'rgba(255,0,0,0.5)'; c.fillRect(g.cam.x + g.W * 0.04, g.H * 0.04, g.W * 0.92, g.H * 0.92); }; window.__studio.start(); }")
            p.at(0)
            self.assertGreaterEqual(p.count(NEAR)['top'] or 1, 0.96 - 0.01)          # see-through, and still a panel: it does not reach the edges

    def covered(self, p, ways):          # each way draws red at the feet: low on the screen it is as much red as higher up
        h = p.world_h()
        for name, code in ways.items():
            p.page.evaluate("(s) => { window.__code = new Function('g', 'c', 'y', s); window.__studio.start(); }", code)
            p.at(100, feet=h * 0.5, steps=2)
            whole = p.count(PLAYER)['share']
            self.assertGreater(whole, 0.001, name)
            p.page.evaluate('() => window.__studio.start()')
            p.at(100, feet=h * 0.97, steps=2)
            self.assertGreater(p.count(PLAYER)['share'], whole * 0.9, name)

    def test_pixels_put_low_on_the_screen_are_not_covered(self):
        red = ("var m = c.getTransform(), d = c.createImageData(120, %d); for (var i = 0; i < d.data.length; i += 4) { d.data[i] = 255; d.data[i + 3] = 255; } "
               "var px = m.a * (g.cam.x + 300) + m.e, py = m.d * y + m.f - 60; ")
        with Page() as p:
            self.covered(p, {'pixels': red % 60 + 'c.putImageData(d, px, py);',
                             'a dirty rectangle': red % 300 + 'c.putImageData(d, px, py - 240, 0, 240, 120, 60);',
                             'a dirty rectangle given backwards': red % 300 + 'c.putImageData(d, px, py - 240, 120, 300, -120, -60);'})
            p.page.evaluate("(s) => { window.__code = new Function('g', 'c', 'y', s); window.__studio.start(); }", red % 540 + 'c.putImageData(d, px, 0, 0, 0, 120, 100);')
            p.at(0)
            self.assertGreater(p.count(NEAR)['share'], 0.05)          # only what was put counts, not the whole of the data

    def test_an_opaque_panel_over_the_whole_screen_after_the_backdrop_is_not_painted_over(self):
        full = 'g.cam.x, 0, g.W, g.H'
        ways = {'a rectangle': f"c.fillStyle = '#ff0000'; c.fillRect({full});",
                'a path': f"c.fillStyle = '#ff0000'; c.beginPath(); c.rect({full}); c.fill();",
                'a gradient': f"var q = c.createLinearGradient(0, 0, 0, g.H); q.addColorStop(0, '#ff0000'); q.addColorStop(1, '#ff0000'); c.fillStyle = q; c.fillRect({full});"}
        with Page() as p:
            for name, code in ways.items():
                p.page.evaluate("(s) => { window.__code = new Function('g', 'c', 'y', s); window.__studio.start(); }", code)
                p.at(0)
                self.assertGreater(p.count(PLAYER)['share'], 0.98, name)

    def test_a_clear_before_the_backdrop_and_a_dark_vignette_do_not_take_the_layer_away(self):
        backdrop = 'Studio.art.backdrop(c, g, g.stage(0));'
        for name, new in (('a clear before the backdrop', "c.fillStyle = '#000000'; c.fillRect(g.cam.x, 0, g.W, g.H); " + backdrop),
                          ('a dark vignette', backdrop + ' Studio.art.vignette(c, g, 0.9);')):
            with mock.patch(__name__ + '.GAME', GAME.replace(backdrop, new)), Page() as p:
                p.at(0, feet=p.world_h() * 0.5)
                self.assertIsNotNone(p.count(NEAR)['top'], name)
                self.assertTrue(p.page.evaluate('() => window.__studio.stats().depth.last.shown'), name)

    def test_the_shadow_of_a_drawing_is_not_covered(self):
        cast = "var m = c.getTransform(); c.shadowColor = '#ff0000'; c.fillStyle = '#ffffff'; "
        ways = {'a shadow cast down': cast + "c.shadowOffsetY = m.d * (y - g.H * 0.2); c.fillRect(g.cam.x + 300, g.H * 0.2 - 60, 120, 60); c.shadowColor = 'transparent';",
                'a thing above the screen': cast + "c.shadowOffsetY = m.d * (y + 200); c.fillRect(g.cam.x + 300, -260, 120, 60); c.shadowColor = 'transparent';",
                'a thing beside the screen': cast + "c.shadowOffsetX = m.a * 2000; c.fillRect(g.cam.x - 1700, y - 60, 120, 60); c.shadowColor = 'transparent';",
                'a path': cast + "c.shadowOffsetY = m.d * (y - g.H * 0.2); c.beginPath(); c.rect(g.cam.x + 300, g.H * 0.2 - 60, 120, 60); c.fill(); c.shadowColor = 'transparent';"}
        with Page() as p:
            self.covered(p, ways)
            h = p.world_h()
            p.page.evaluate("(s) => { window.__code = new Function('g', 'c', 'y', s); window.__studio.start(); }",
                            "c.shadowColor = '#000000'; c.shadowBlur = 30 * c.getTransform().d; c.fillStyle = '#ff0000'; c.fillRect(g.cam.x + 300, g.H * 0.84 - 40, 120, 40); c.shadowColor = 'transparent';")
            p.at(0)
            self.assertGreaterEqual(p.count(NEAR)['top'], 0.84 + 30 / h - 0.01)          # the blur reaches under the thing
            p.page.evaluate("(s) => { window.__code = new Function('g', 'c', 'y', s); window.__studio.start(); }",
                            "c.shadowOffsetY = 500; c.fillStyle = '#ff0000'; c.fillRect(g.cam.x + 300, g.H * 0.4, 120, 40);")
            p.at(0)
            self.assertGreater(p.count(NEAR)['share'], 0.05)          # a shadow with no colour is not a shadow

    def test_the_layer_never_rises_over_the_walkway(self):
        tall = {**ART, 'layers': [{'mid': ART['layers'][0]['mid'], 'near': {**ART['layers'][0]['near'], 'h': 0.3}}]}
        with Page(art=tall) as p:
            p.page.evaluate("() => { window.__code = function () {}; }")
            p.at(0)
            self.assertGreaterEqual(p.count(NEAR)['top'], (0.67 + 0.95) / 2 - 0.02)

    def test_the_layers_keep_their_order_when_the_game_locks_or_slows_the_picture_itself(self):
        for how in ('{ parallax: 1 }', '{ camX: g.cam.x * 0.2, parallax: 1 }', '{ parallax: 0.95 }'):
            with mock.patch(__name__ + '.GAME', GAME.replace('backdrop(c, g, g.stage(0))', f'backdrop(c, g, g.stage(0), {how})')), Page() as p:
                p.at(100, steps=2)
                last = p.page.evaluate('() => window.__studio.stats().depth.last')
            self.assertLessEqual(last['far'], last['mid'], how)
            self.assertLessEqual(last['mid'], 100, how)
            self.assertGreater(last['near'], 100, how)

    def test_the_screen_where_a_fighter_is_chosen_is_never_covered(self):
        from tests import test_game_roster_browser as R
        art, files = {**R.ART, 'layers': []}, dict(R.FILES)
        for n in range(1, len(R.ART['stages']) + 1):
            art['layers'].append({k: {'path': f'assets/148ai-layer-{n}-{k}.webp', 'h': h} for k, h in (('mid', 0.37), ('near', 0.29))})
            files.update({f'assets/148ai-layer-{n}-{k}.webp': picture(f'layer-1-{k}.webp') for k in ('mid', 'near')})
        with R.opened(R.page_of(art=art), files, size=(1280, 720), phone=False) as (page, _err, _asked):
            page.wait_for_function('() => window.__studio.stats().depth.loaded > 0', timeout=10000)
            page.evaluate('() => window.__studio.start()')
            page.wait_for_function("() => window.__studio.roster().screen.phase === 'choose'", timeout=10000)
            page.wait_for_timeout(500)
            self.assertEqual(page.evaluate(COUNT, list(NEAR))['share'], 0)

    def test_the_layer_goes_down_at_once_and_comes_back_slowly(self):
        with Page() as p:
            h = p.world_h()
            p.at(0, feet=h * 0.99)
            low = p.count(NEAR)['top'] or 1
            p.at(0, feet=h * 0.5)
            self.assertGreater(p.count(NEAR)['top'] or 1, 0.9)
            p.at(0, feet=h * 0.5, steps=60)
            self.assertGreater(p.count(NEAR)['top'] or 1, 0.9)          # it waits first: a thing that falls every second does not make it bob
            p.at(0, feet=h * 0.5, steps=120)
            self.assertLess(p.count(NEAR)['top'], 0.85)
            self.assertGreater(low, 0.95)

    def test_a_layer_that_does_not_load_leaves_the_stage_as_it_is_without_layers(self):
        with Page(missing=('layer-1-near.webp',)) as p:
            p.at(100)
            self.assertEqual((p.count(MID)['share'], p.count(NEAR)['share']), (0, 0))
            stats = p.page.evaluate('() => window.__studio.stats().depth')
            self.assertEqual((stats['declared'], stats['loaded']), (1, 0))
            broken = p.page.evaluate('() => window.__studio.hash()')
        with Page(art={k: v for k, v in ART.items() if k != 'layers'}) as p:
            p.at(100)
            self.assertEqual(p.page.evaluate('() => window.__studio.hash()'), broken)

    def test_a_stage_with_one_layer_draws_that_one(self):
        both = ART['layers'][0]
        for has, lacks in (('mid', 'near'), ('near', 'mid')):
            with Page(art={**ART, 'layers': [{has: both[has]}]}) as p:
                p.at(100, feet=p.world_h() * 0.5)
                colour = {'mid': MID, 'near': NEAR}
                self.assertGreater(p.count(colour[has])['share'], 0, has)
                self.assertEqual(p.count(colour[lacks])['share'], 0, has)
                stats = p.page.evaluate('() => window.__studio.stats().depth')
                self.assertEqual((stats['declared'], stats['loaded']), (1, 1), has)

    def test_the_same_play_gives_the_same_picture(self):
        with Page() as p:
            seen = []
            low, high = p.world_h() * 0.99, p.world_h() * 0.6
            for frames in (False, True):          # with and without the page's own frames between the start and the first step
                p.page.evaluate('''([low, high, frames]) => { var go = function () { window.__walk = 40; window.__feet = high; window.__studio.run(7, []); };
                  window.__walk = 0; window.__feet = low; window.__studio.start(); if (!frames) return go(); return new Promise(function (r) { setTimeout(function () { go(); r(); }, 200); }); }''', [low, high, frames])
                seen.append(p.page.evaluate('() => window.__studio.hash()'))
        self.assertEqual(*seen)

    def test_the_probe_says_when_a_layer_did_not_load_and_refuses_nothing_for_it(self):
        code = declared(GAME.replace('window.__walk || 0', '0').replace('window.__feet || ', '').replace('window.__round', 'false').replace('if (window.__code) { window.__code(g, c, y); return; } ', ''))
        files = {f'assets/148ai-{n}': picture(n) for n in FILES if n != 'layer-1-near.webp'}
        r = P.probe_html(assemble.build_page(code, title='t', lang='en', art=ART), files=files, passes=('computer',))
        self.assertTrue(any(w.startswith('depth_layer_not_loaded: 1 of 1') for w in r['measures']['computer'].get('art_warnings') or []), r['measures']['computer'].get('art_warnings'))
        self.assertNotIn('art_not_loaded', {f['kind'] for f in r['findings']})

    def test_the_probe_says_when_the_layers_are_loaded_and_never_seen(self):
        code = GAME.replace('window.__walk || 0', '0').replace('window.__feet || ', '').replace('window.__round', 'false').replace('if (window.__code) { window.__code(g, c, y); return; } ', '')
        files = {f'assets/148ai-{n}': picture(n) for n in FILES}
        for old, new, said in (('Studio.art.backdrop(c, g, g.stage(0));', 'c.drawImage(g.stage(0), 0, 0, g.W, g.H);', 'depth_not_drawn'), ('g.H * 0.8;', 'g.H * 0.98;', 'depth_near_hidden')):
            self.assertIn(old, code)
            r = P.probe_html(assemble.build_page(declared(code.replace(old, new)), title='t', lang='en', art=ART), files=files, passes=('computer',))
            self.assertTrue(any(w.startswith(said) for w in r['measures']['computer'].get('depth_info') or []), (said, r['measures']['computer']))
            self.assertFalse([w for w in r['measures']['computer'].get('art_warnings') or [] if w.startswith('depth')])

    def test_the_probe_blames_nobody_when_only_a_later_stage_has_depth(self):
        code = GAME.replace('window.__walk || 0', '0').replace('window.__feet || ', '').replace('window.__round', 'false').replace('if (window.__code) { window.__code(g, c, y); return; } ', '')
        two = {k: {'path': v['path'].replace('layer-1', 'layer-2'), 'h': v['h']} for k, v in ART['layers'][0].items()}
        art = {'stages': ['assets/148ai-stage-1.png', 'assets/148ai-stage-2.png'], 'walk': ART['walk'] * 2, 'layers': [None, two]}
        files = {f"assets/148ai-{n.replace('-1', at)}": picture(n) for n in FILES for at in ('-1', '-2')}
        r = P.probe_html(assemble.build_page(declared(code), title='t', lang='en', art=art), files=files, passes=('computer',))
        self.assertIsNone(r['measures']['computer'].get('depth_info'))


if __name__ == '__main__':
    unittest.main()
