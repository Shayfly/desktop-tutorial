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
        r = run(game(USING))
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
