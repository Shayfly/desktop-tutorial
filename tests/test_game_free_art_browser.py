"""Generated art (hero cartoon, stage backgrounds) in a real Chromium: the kit keys the green out of the hero and draws the sprite and the
backdrop, and the probe reports art that does not load or is never drawn. Browser-only: runs in browser-python's `game-free` job."""
from __future__ import annotations

import io
import unittest

from PIL import Image

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.test_game_free_browser import HAVE_BROWSER, kinds
from tests.test_game_free_browser import declared


def png(bg, fg, size=(120, 160)):
    img = Image.new('RGB', size, bg)
    img.paste(fg, (30, 30, 90, 150))
    out = io.BytesIO()
    img.save(out, format='PNG')
    return out.getvalue()


HERO, STAGE = png((0, 255, 0), (200, 40, 40)), png((60, 120, 200), (250, 220, 90), (320, 180))
FILES = {'assets/148ai-hero-1.png': HERO, 'assets/148ai-stage-1.png': STAGE, 'assets/148ai-stage-2.png': STAGE}
ART = {'hero': 'assets/148ai-hero-1.png', 'stages': ['assets/148ai-stage-1.png', 'assets/148ai-stage-2.png']}


def game(draw):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
            "theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' }, init: function (g) { g.state.x = 50; }, "
            "update: function (g, dt, input) { g.state.x += input.dx || 0; }, "
            "draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); " + draw + " c.fillStyle = '#ffcc00'; c.fillRect(g.state.x, 100, 60, 60); } });")


USING = "Studio.art.backdrop(c, g, g.stage(0), { parallax: 0.2 }); Studio.art.sprite(c, g.hero(), g.W / 2, g.H * 0.8, g.H * 0.3, { face: 1 });"


def run(code, files=FILES, art=ART):
    code = declared(code).replace('input.dx || 0', 'input.pointer.dx')       # the fixture declares its playing area and moves with the finger, as a game written for the prompt does
    return P.probe_html(assemble.build_page(code, title='t', lang='en', art=art), files=files, passes=('computer', 'phone'))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheGeneratedArt(unittest.TestCase):
    def test_a_game_that_draws_its_hero_and_backdrop_has_no_art_finding(self):
        r = run(game(USING))
        self.assertFalse({'art_not_loaded', 'art_unused'} & kinds(r), r['findings'])
        art = r['measures']['computer']['art']
        self.assertTrue(art['hero']['loaded'] and art['hero']['draws'] > 0, art)
        self.assertEqual(art['stages']['loaded'], 2)
        self.assertGreater(art['stages']['draws'], 0)

    def test_a_world_filled_with_code_while_generated_art_is_on_is_warned_never_refused(self):
        """Owner 2026-12-21: with generated art on, a big fillRect in the game's own draw() (a floor, a wall, a backdrop) is warned as world_drawn_in_code."""
        r = run(game(USING + " c.fillStyle = '#884400'; c.fillRect(0, g.H * 0.7, g.W, g.H * 0.3);"))          # over the picture: the fill below it is covered, and nobody sees it
        warned = r['measures']['computer'].get('art_warnings') or []
        self.assertTrue(any(w.startswith('world_drawn_in_code') for w in warned), r['measures']['computer'])
        self.assertGreaterEqual(r['measures']['computer']['world_code']['big_rects'], 1)
        self.assertNotIn('world_drawn_in_code', kinds(r))          # a warning in the measures, not a finding: the build goes on

    def test_a_game_that_draws_only_pictures_has_no_world_warning(self):
        only_pictures = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
                         "theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' }, init: function (g) { g.state.x = 50; }, "
                         "update: function (g, dt, input) { g.state.x += input.dx || 0; }, "
                         "draw: function (g, c) { " + USING + " c.fillStyle = '#ffcc00'; c.fillRect(g.state.x, 100, 60, 60); } });")
        r = run(only_pictures)
        self.assertFalse(r['measures']['computer'].get('art_warnings'), r['measures']['computer'])
        self.assertEqual(r['measures']['computer']['world_code']['big_rects'], 0)

    def world(self, *draws, **kw):
        """Is a game warned that draws exactly this? One page a case, on the computer's screen."""
        out = []
        for draw in draws:
            code = game('').replace("c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); ", draw).replace('input.dx || 0', 'input.pointer.dx')
            m = P.probe_html(assemble.build_page(declared(code), title='t', lang='en', art=kw.get('art', ART)), files=kw.get('files', FILES), passes=('computer',))['measures']['computer']
            out.append(any(w.startswith('world_drawn_in_code') for w in m.get('art_warnings') or []))
        return out

    FILL = "c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); "
    PICTURE = "Studio.art.backdrop(c, g, g.stage(0), { parallax: 0.2 }); "

    def test_a_fill_that_a_picture_covers_at_once_is_not_a_world_drawn_in_code(self):
        """2026-12-25: all seven false alarms measured by E03 were this one: a safety fill, then the picture over all of it."""
        self.assertEqual(self.world(self.FILL + self.PICTURE, self.FILL + "var s = g.stage(0); if (s) c.drawImage(s, 0, 0, g.W, g.H); "), [False, False])

    def test_a_see_through_fill_over_a_picture_leaves_it_a_picture(self):
        """A.vignette, which the prompt recommends, warned in a game of nothing but pictures."""
        self.assertEqual(self.world(self.PICTURE + "Studio.art.vignette(c, g, 0.6); ", self.PICTURE + "c.fillStyle = 'rgba(0, 0, 40, 0.4)'; c.fillRect(0, 0, g.W, g.H); ",
                                    self.PICTURE + "c.save(); c.globalAlpha = 0.3; c.fillStyle = '#000000'; c.fillRect(0, 0, g.W, g.H); c.restore(); "), [False, False, False])

    def test_what_the_player_sees_drawn_in_code_still_warns(self):
        self.assertEqual(self.world(self.FILL, self.PICTURE + self.FILL, self.PICTURE + "c.fillStyle = '#884400'; c.fillRect(0, g.H * 0.6, g.W, g.H * 0.085); ",
                                    self.FILL + "var s = g.stage(0); if (s) c.drawImage(s, 0, 0, 4, 4); ", self.FILL + "c.save(); c.globalAlpha = 0.2; " + self.PICTURE + "c.restore(); ",
                                    "c.fillStyle = 'rgba(0, 80, 120, 0.5)'; c.fillRect(0, 0, g.W, g.H); ", "Studio.art.sky(c, g, 'day', g.time); "), [True] * 7)

    def test_a_picture_that_does_not_load_or_has_holes_covers_nothing(self):
        holes = Image.new('RGBA', (320, 180), (60, 120, 200, 255))
        holes.paste((0, 0, 0, 0), (0, 0, 160, 180))
        out = io.BytesIO()
        holes.save(out, format='PNG')
        broken, seen_through = dict(FILES), dict(FILES)
        broken['assets/148ai-stage-1.png'] = b'not a picture'
        seen_through['assets/148ai-stage-1.png'] = out.getvalue()
        self.assertEqual(self.world(self.FILL + "if (g.stage(0)) { " + self.PICTURE + "} ", files=broken) + self.world(self.FILL + self.PICTURE, files=seen_through), [True, True])

    def test_a_game_with_no_generated_art_gets_no_world_warning(self):
        r = P.probe_html(assemble.build_page(declared(game('')).replace('input.dx || 0', 'input.pointer.dx'), title='t', lang='en'), passes=('computer',))
        self.assertFalse(r['measures']['computer'].get('art_warnings'))

    def test_a_game_with_no_generated_art_is_not_wrapped_even_when_it_fills_the_whole_canvas(self):
        """A game without generated art is the same game as before this task: its canvas fillRect is the browser's own (no own property), and a game with art has the wrapper."""
        from playwright.sync_api import sync_playwright
        big = declared(game("c.fillStyle = '#336699'; c.fillRect(0, 0, 960, 540);")).replace('input.dx || 0', 'input.pointer.dx')
        out = {}
        for name, art in (('plain', None), ('art', ART)):
            html = assemble.build_page(big, title='t', lang='en', art=art) if art else assemble.build_page(big, title='t', lang='en')
            with sync_playwright() as p:
                b = P._launch(p)
                try:
                    page = b.new_page()
                    page.set_content(html)
                    page.wait_for_function('() => window.__studio !== undefined', timeout=10000)
                    out[name] = page.evaluate("() => Object.prototype.hasOwnProperty.call(document.getElementById('game').getContext('2d'), 'fillRect')")
                finally:
                    b.close()
        self.assertEqual(out, {'plain': False, 'art': True})

    def test_a_game_that_never_draws_the_generated_art_is_reported(self):
        self.assertIn('art_unused', kinds(run(game(''))))

    def test_art_that_does_not_load_is_reported(self):
        self.assertIn('art_not_loaded', kinds(run(game(USING), files={**FILES, 'assets/148ai-hero-1.png': b'not an image'})))

    def test_a_hero_drawn_one_unit_tall_far_off_the_canvas_does_not_count_as_used(self):
        """What is enforced: the hero's draw counts only when its centre is on the canvas and it is at least 5% of the canvas height; a backdrop at least half the width.
        What is NOT: that the hero is the player or fits the story; that stays for the visual reviewer."""
        r = run(game("Studio.art.backdrop(c, g, g.stage(0), { parallax: 0.2 }); Studio.art.sprite(c, g.hero(), -5000, -5000, 1, { face: 1 });"))
        self.assertIn('art_unused', kinds(r), r['findings'])

    def test_a_tiny_backdrop_does_not_count_as_used_and_a_real_one_does(self):
        r = run(game("c.drawImage(g.stage(0), 0, 0, 4, 4); Studio.art.sprite(c, g.hero(), g.W / 2, g.H * 0.8, g.H * 0.3, { face: 1 });"))
        self.assertIn('art_unused', kinds(r), r['findings'])
        self.assertNotIn('art_unused', kinds(run(game(USING))))
