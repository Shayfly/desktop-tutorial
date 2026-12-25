"""The HUD in the empty bar above the world (2026-12-25): a window of another shape than the world (the workspace's phone preview) has room above it, and a HUD drawn there takes
nothing from the game. Where no such room is, or the screen's own inset takes it, the HUD stays on the world as before."""
from __future__ import annotations

import unittest

from tests.test_game_free_rotate_zoom_browser import HAVE_BROWSER, game, opened, world

HEAVY = game('lives: 3, timeLimit: 90, ').replace("update: function (g) { ", "update: function (g) { g.hud.line('a', 'stage 2 of 5'); g.hud.line('b', 'keys 1 of 3'); "
                                                  "g.hud.line('c', 'a long third line of the game'); g.hud.line('d', 'a long fourth line of the game'); g.goal(0.5, 'to the finish'); ")
LIGHT = game('lives: 3, ')
# the light pixels (words) on the canvas inside the HUD's own box
INK = """([x, y, w, h]) => { const c = document.getElementById('game'), k = c.width / c.getBoundingClientRect().width, d = c.getContext('2d').getImageData(x * k, y * k, w * k, h * k).data;
  let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] > 200 && d[i + 1] > 200 && d[i + 2] > 200) n++; return n; }"""


def hud(page):
    page.wait_for_timeout(400)
    st = page.evaluate('() => window.__studio.stats()')
    return world(page), st['hud']['box'], st['safe']


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheHudAboveTheWorld(unittest.TestCase):
    def test_in_a_tall_window_the_hud_is_drawn_above_the_world_and_takes_nothing_from_it(self):
        for size in ((390, 844), (390, 1000)):
            for code in (LIGHT, HEAVY):
                with self.subTest(size=size, heavy=code is HEAVY), opened(code, size, touch=False) as page:
                    w, box, safe = hud(page)
                    self.assertGreaterEqual(box['y'], 0, 'inside the window')
                    self.assertLessEqual(box['y'] + box['h'], w['voy'] + 1, 'above the world')
                    self.assertEqual(safe['top'], 0, 'nothing of the world is kept for it')
                    self.assertGreater(page.evaluate(INK, [box['x'], box['y'], box['w'], box['h']]), 40, 'and it is really drawn there')

    def test_the_screens_own_inset_is_not_drawn_under(self):
        with opened(LIGHT, (390, 844), touch=False) as page:
            page.add_style_tag(content='div[aria-hidden="true"]{padding-top:200px !important}')          # the kit's probe of env(safe-area-inset-top)
            w, box, safe = hud(page)
            self.assertGreaterEqual(box['y'], 200)
            self.assertLessEqual(box['y'] + box['h'], w['voy'] + 1)
            page.add_style_tag(content='div[aria-hidden="true"]{padding-top:300px !important}')          # no room is left above the world
            w, box, safe = hud(page)
            self.assertGreaterEqual(box['y'], w['voy'] - 1, 'back on the world, below what the game is told')
            self.assertGreaterEqual(w['voy'] + safe['top'] * w['s'] + 1, box['y'] + box['h'])

    def test_on_a_phone_with_no_bar_the_hud_stays_on_the_world(self):
        for size in ((390, 844), (844, 390)):
            with self.subTest(size=size), opened(HEAVY, size) as page:
                w, box, safe = hud(page)
                self.assertLess(w['voy'], 2)
                self.assertGreaterEqual(box['y'], w['voy'] - 1)
                self.assertGreaterEqual(w['voy'] + safe['top'] * w['s'] + 1, box['y'] + box['h'])


if __name__ == '__main__':
    unittest.main()
