"""The stage background's fit in a real Chromium: art.js `backdrop` covers the screen and is anchored to the BOTTOM, so the walkway band the request asks for (GA.WALK_TOP..WALK_BOTTOM
of the picture's height) stays in view on a screen wider than the picture. The draw calls are recorded on a fake 2D context: nothing is guessed from the source.
Browser-only: listed in the 'Free game tests' step of browser-python's `game-free` job (.github/workflows/browser-python.yml), where a skip fails the job; its controls WF3, WF9-WF14, WF22 and WF23 run in that job's controls step (NC_ENV=browser). v24-ci has no browser and skips it. Mutations: tests/negative_controls/game_free_world_fit.json (browser)."""
from __future__ import annotations

import unittest
from unittest import mock

from omni_prod import game_studio_art as GA
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER

ART_JS = open('omni_prod/game_free/art.js', encoding='utf-8').read()
CALLS = """() => { var out = [], c = { save() {}, restore() {}, drawImage() { out.push([].slice.call(arguments)); } };
  var img = { naturalWidth: 1600, naturalHeight: 900 };
  return [[960, 540], [1500, 540], [720, 700], [720, 1500]].map(function (wh) { out.length = 0; var g = { W: wh[0], H: wh[1], cam: { x: 0 } };
    window.StudioArt.backdrop(c, g, img); var a = out[0]; return { W: wh[0], H: wh[1], x: a[1], y: a[2], w: a[3], h: a[4] }; }); }"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheBackdropFit(unittest.TestCase):
    def test_the_walkway_band_stays_in_view_on_every_screen_and_the_picture_covers_the_screen(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = P._launch(p)
            try:
                page = b.new_page()
                page.set_content('<html><body></body></html>')
                page.add_script_tag(content=ART_JS)
                rows = page.evaluate(CALLS)
            finally:
                b.close()
        self.assertEqual(len(rows), 4)
        for r in rows:
            self.assertGreaterEqual(r['w'], r['W'] - 0.01, r)                       # covers the width
            self.assertGreaterEqual(r['h'], r['H'] - 0.01, r)                       # covers the height
            self.assertAlmostEqual(r['y'] + r['h'], r['H'], places=6, msg=r)        # the bottom of the picture is the bottom of the screen
            top, bottom = r['y'] + GA.WALK_TOP * r['h'], r['y'] + GA.WALK_BOTTOM * r['h']
            self.assertGreaterEqual(top, 0, r)
            self.assertLessEqual(bottom, r['H'], r)                                 # the whole band is on the screen: the ultrawide case cut it before

    def test_the_picture_covers_the_screen_wherever_the_camera_is(self):
        from playwright.sync_api import sync_playwright
        code = declared(game("g.cam.x = window.__walk || 0; var im = document.createElement('canvas'); im.width = 320; im.height = 180; var k = im.getContext('2d'); "
                             "k.fillStyle = '#00ff00'; k.fillRect(0, 0, 320, 180); Studio.art.backdrop(c, g, im, { parallax: 1 });")).replace('input.dx || 0', 'input.pointer.dx')
        look = """() => { var cv = document.getElementById('game'), c = cv.getContext('2d'), out = []; for (var i = 1; i < 20; i++) {
          var d = c.getImageData(Math.floor(cv.width * i / 20), Math.floor(cv.height * 0.45), 1, 1).data; out.push(d[1] > 200 && d[0] < 60 && d[2] < 60); } return out; }"""
        with sync_playwright() as p:
            b = P._launch(p)
            try:
                page = b.new_page(viewport={'width': 390, 'height': 760})
                with mock.patch.object(assemble, 'check_code', lambda code: []):         # the test's own game reads the page: its picture and how far the camera walked
                    html = assemble.build_page(code, title='t', lang='en', art=None)
                page.set_content(html)
                page.wait_for_function('() => window.__studio !== undefined', timeout=10000)
                for walked in (0, 150, 700, 2300):
                    page.evaluate('(x) => { window.__walk = x; }', walked)
                    page.wait_for_timeout(250)
                    self.assertEqual(page.evaluate(look), [True] * 19, f'the camera walked {walked}')
            finally:
                b.close()

    def test_the_same_view_comes_back_only_after_twice_the_picture_and_the_edges_meet(self):
        from playwright.sync_api import sync_playwright
        calls = """(walked) => { var out = [], m = [1, 0], st = [], c = { save() { st.push(m.slice()); }, restore() { m = st.pop(); }, translate(x) { m[1] += m[0] * x; }, scale(x) { m[0] *= x; },
            drawImage(im, x, y, w) { var a = m[1] + m[0] * x, b = m[1] + m[0] * (x + w); out.push([a, b]); } };       // where the picture's left and right edge land
          window.StudioArt.backdrop(c, { W: 400, H: 900, cam: { x: walked } }, { naturalWidth: 1600, naturalHeight: 900 }, { parallax: 1 }); return out; }"""
        with sync_playwright() as p:
            b = P._launch(p)
            try:
                page = b.new_page()
                page.set_content('<html><body></body></html>')
                page.add_script_tag(content=ART_JS)
                at = {x: page.evaluate(calls, x) for x in (100, 1400, 1700, 3000, 3300, -100)}
            finally:
                b.close()
        self.assertEqual(at[100], [[-100, 1500]])
        self.assertEqual(at[1400], [[-1400, 200], [1800, 200]])                # the right edge meets the mirror's right edge
        self.assertEqual(at[1700], [[1500, -100]])                             # one picture on: the mirror, not the same view
        self.assertEqual(at[3000], [[200, -1400], [200, 1800]])                # and its left edge meets the picture's left edge
        self.assertEqual(at[3300], at[100])
        self.assertEqual(at[-100], [[100, -1500], [100, 1700]])                # walking back past the start

    def test_a_floating_score_keeps_its_sign_and_the_word_after_it_stays_after_it(self):
        from playwright.sync_api import sync_playwright
        code = declared(game("if (!g.state.said) { g.state.said = 1; ['+10', '+1 \u05d7\u05d9\u05d9\u05dd', '-5', 'ok'].forEach(function (t) { g.floatText(100, 100, t, { life: 999 }); }); }")).replace('input.dx || 0', 'input.pointer.dx')
        with sync_playwright() as p:
            b = P._launch(p)
            try:
                page = b.new_page()
                with mock.patch.object(assemble, 'check_code', lambda code: []):
                    html = assemble.build_page(code, title='t', lang='he', art=None)
                page.set_content(html)
                page.wait_for_function('() => window.__studio !== undefined', timeout=10000)
                page.evaluate("() => { window.__said = {}; var c = document.getElementById('game').getContext('2d'), f = c.fillText; c.fillText = function (t) { window.__said[t] = 1; return f.apply(this, arguments); }; }")
                page.evaluate('() => window.__studio.start()')
                page.wait_for_timeout(400)
                said = page.evaluate('() => Object.keys(window.__said)')
            finally:
                b.close()
        for want in ('\u2066+10\u2069', '\u2066+1\u2069 \u05d7\u05d9\u05d9\u05dd', '\u2066-5\u2069', 'ok'):
            self.assertIn(want, said)


# ---- the role without a picture: nothing is drawn for it while generated art is on, and the probe says which kinds are a gameplay bug
from omni_prod.game_free import assemble                                    # noqa: E402
from tests.test_game_free_art_browser import ART, FILES, USING, game, kinds   # noqa: E402
from tests.test_game_free_browser import declared                           # noqa: E402


def asks_for(role, *, ran=''):
    return (f"{USING} g.drawSprite(c, '{role}', g.W / 2, g.H * 0.8, 90, {{ face: 1 }}, function (c) {{ {ran} c.fillStyle = '#ff00ff'; c.fillRect(0, 0, g.W, g.H); }});")


def probe(draw, kinds_map):
    code = declared(game(draw)).replace('input.dx || 0', 'input.pointer.dx')
    return P.probe_html(assemble.build_page(code, title='t', lang='en', art={**ART, 'kinds': kinds_map}), files=FILES, passes=('computer',))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheRoleWithoutAPicture(unittest.TestCase):
    def ran(self, art):
        from playwright.sync_api import sync_playwright
        code = declared(game(asks_for('goalie'))).replace('input.dx || 0', 'input.pointer.dx')
        html = assemble.build_page(code, title='t', lang='en', art=art)
        with sync_playwright() as p:
            b = P._launch(p)
            try:
                page = b.new_page()
                page.set_content(html)
                page.wait_for_function('() => window.__studio !== undefined', timeout=10000)
                page.wait_for_timeout(600)
                return page.evaluate("() => { var cv = document.getElementById('game'), d = cv.getContext('2d').getImageData(Math.floor(cv.width / 2), Math.floor(cv.height / 2), 1, 1).data; return d[0] > 200 && d[1] < 60 && d[2] > 200; }")      # the fallback fills the canvas magenta
            finally:
                b.close()

    def test_with_generated_art_on_the_code_never_draws_a_role_that_has_no_picture(self):
        self.assertFalse(self.ran({**ART, 'kinds': {'goalie': 'enemy'}}))

    def test_with_no_generated_art_the_fallback_still_runs_as_before(self):
        self.assertTrue(self.ran(None))

    def test_a_critical_role_without_a_picture_is_a_blocking_finding_named_with_its_role(self):
        for kind in ('hero', 'enemy', 'boss', 'collectible', 'powerup', 'obstacle'):
            r = probe(asks_for('goalie'), {'goalie': kind})
            self.assertIn('art_role_missing', kinds(r), (kind, r['findings']))
            self.assertIn('goalie', ' '.join(f['message'] for f in r['findings'] if f['kind'] == 'art_role_missing'))

    def test_a_minor_role_without_a_picture_is_only_a_warning(self):
        for kind in ('prop', 'npc', 'projectile', 'pose'):
            r = probe(asks_for('goalie'), {'goalie': kind})
            self.assertNotIn('art_role_missing', kinds(r), (kind, r['findings']))
            self.assertTrue(any(w.startswith('art_role_missing') for w in r['measures']['computer'].get('art_warnings', [])), (kind, r['measures']['computer']))

    def test_a_role_nobody_decided_is_a_warning_not_a_finding(self):
        r = probe(asks_for('goalie'), {})
        self.assertNotIn('art_role_missing', kinds(r))
        self.assertEqual(r['measures']['computer']['art_unknown_roles'], ['goalie'])         # what the road of a change after the build blocks on (builder._report, probe.unknown_art_roles)

    def test_a_role_with_a_kind_is_not_listed_as_unknown(self):
        r = probe(asks_for('goalie'), {'goalie': 'prop'})
        self.assertEqual(r['measures']['computer']['art_unknown_roles'], [])
