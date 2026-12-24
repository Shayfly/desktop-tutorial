"""The hero's pose series in a real Chromium (2D, owner's account): g.poseRole picks the picture of a state and g.drawSprite draws it. The walk alternates its two
pictures over time, a jump shows the jump picture, and a pose that has no picture shows the standing hero (never nothing). Read from the kit's per-role counters
as the probe reads them. Browser-only: runs in browser-python's `game-free` job. Mutations: tests/negative_controls/game_free_poses.json (browser)."""
from __future__ import annotations

import functools
import http.server
import tempfile
import threading
import unittest
from pathlib import Path

from tests.test_game_free_browser import BROWSER_ONLY
from omni_prod.game_free import probe as P
from tests.test_game_free_sprites_browser import game, page, pixels, sprite_png

ROLES = ('hero', 'hero-walk-a', 'hero-walk-b', 'hero-jump')           # hero-action has no picture: it fell back
FILES = {f'assets/148ai-sprite-{r}.png': sprite_png(color=(255, 0, 0, 255)) for r in ROLES}
ART = {'sprites': {r: f'assets/148ai-sprite-{r}.png' for r in ROLES}}
DRAW = ("var t = g.time; var fb = function (c) {}; "
        "g.drawSprite(c, g.poseRole('hero', 'walk', t), g.W * 0.2, g.H * 0.7, g.H * 0.3, { shadow: false }, fb); "
        "g.drawSprite(c, g.poseRole('hero', 'jump', t), g.W * 0.5, g.H * 0.7, g.H * 0.3, { shadow: false }, fb); "
        "g.drawSprite(c, g.poseRole('hero', 'action', t), g.W * 0.8, g.H * 0.7, g.H * 0.3, { shadow: false }, fb);")


@BROWSER_ONLY
class ThePoseSeriesIsDrawn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.counts, cls.stats = pixels(page(game(DRAW), art=ART), files=FILES)

    def test_the_walk_alternates_its_two_pictures(self):
        r = self.stats['roles']
        self.assertGreater(r['hero-walk-a']['draws'], 0, r)
        self.assertGreater(r['hero-walk-b']['draws'], 0, r)

    def test_a_jump_shows_the_jump_picture(self):
        self.assertGreater(self.stats['roles']['hero-jump']['draws'], 0, self.stats['roles'])

    def test_a_pose_with_no_picture_shows_the_standing_hero_and_never_nothing(self):
        r = self.stats['roles']
        self.assertGreater(r['hero']['draws'], 0, r)                    # the action state drew the idle hero
        self.assertNotIn('hero-action', r)                              # and never asked for a picture that does not exist
        self.assertGreater(self.counts['right']['red'], 500, self.counts)

    def test_every_picture_that_was_declared_was_drawn(self):
        self.assertEqual((self.stats['declared'], self.stats['loaded'], self.stats['drawn']), (4, 4, 4), self.stats)


def stats_after(html, files, wait_ms=1500):
    """The kit's per-role counters after the page ran for a moment; does NOT wait for every picture to load (one of them is broken on purpose)."""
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
            pg.wait_for_function("() => window.__studio")
            pg.click('#screen-btn')
            pg.wait_for_timeout(wait_ms)
            return pg.evaluate('() => window.__studio.stats().art.sprites')
        finally:
            browser.close()
            server.shutdown()


@BROWSER_ONLY
class APoseThatDidNotLoadShowsTheStandingHero(unittest.TestCase):
    def test_a_pose_picture_that_is_broken_gives_the_standing_hero_not_the_code_fallback(self):
        files = {**FILES, 'assets/148ai-sprite-hero-action.png': b'not an image'}
        art = {'sprites': {**ART['sprites'], 'hero-action': 'assets/148ai-sprite-hero-action.png'}}
        stats = stats_after(page(game(DRAW), art=art), files)
        r = stats['roles']
        self.assertGreater(r['hero']['draws'], 0, r)                                 # the action state drew the standing hero
        self.assertEqual(r.get('hero-action', {}).get('fallback', 0) + r.get('hero-action', {}).get('loading', 0), 0, r)


@BROWSER_ONLY
class APoseOfThePhotoHeroWithNoPictureStandsAsTheCartoon(unittest.TestCase):
    """The hero of the customer's photo is the role 'hero' of a pose series and has no sprite of its own: a pose that was dropped or fell back shows the cartoon."""

    def test_the_cartoon_is_drawn_where_the_pose_has_no_picture(self):
        import io
        from PIL import Image, ImageDraw
        im = Image.new('RGB', (300, 400), (0, 255, 0))
        ImageDraw.Draw(im).rectangle((90, 40, 210, 370), fill=(255, 0, 0))
        out = io.BytesIO()
        im.save(out, format='PNG')
        files = {'assets/148ai-hero-1.png': out.getvalue()}
        draw = ("g.drawSprite(c, g.poseRole('hero', 'jump', g.time), g.W * 0.8, g.H * 0.7, g.H * 0.3, { shadow: false });")
        counts, stats = pixels(page(game(draw), art={'hero': 'assets/148ai-hero-1.png'}), files=files)
        self.assertGreater(counts['right']['red'], 500, counts)
        self.assertEqual(stats['roles'].get('hero', {}).get('fallback', 0), 0, stats)
