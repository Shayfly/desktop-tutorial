"""The camera with limits, g.camFollow(who, y, smoothing, {left, right, top, bottom}) (omni_prod/game_free/physics.js camera): the real physics.js in node. That studio.js hands g.camFollow to it is read
here from the source and played in tests/test_game_free_motion_browser.py. Mutations: tests/negative_controls/game_camera.json."""
from __future__ import annotations

import unittest

from omni_prod.game_free import prompt as PR
from tests.test_game_actor import ROOT, node

G = "const cam = window.StudioPhysics.camera, G = o => Object.assign({ W: 1000, H: 500, steps: 100, cam: { x: 0, y: 0, zoom: 1 } }, o), land = { left: 0, right: 3000 }, many = (g, n, f) => { for (let i = 0; i < n; i++) f(i); }; "


class TheCameraHasLimits(unittest.TestCase):
    def test_it_follows_and_never_shows_what_is_beyond_the_world(self):
        r = node(G + """const g = G(); let low = 0, high = 0; out.at = []; for (const x of [10, 1500, 2990]) { many(g, 200, () => { cam(g, x, 0, 0.12, land); low = Math.min(low, g.cam.x); high = Math.max(high, g.cam.x); }); out.at.push(Math.round(g.cam.x)); } out.beyond = [low, high <= 2000]; out.y = g.cam.y;""")
        self.assertEqual(r, {'at': [0, 1000, 2000], 'beyond': [0, True], 'y': 0})

    def test_a_world_smaller_than_the_screen_stands_in_the_middle_and_a_zoom_counts(self):
        r = node(G + """const g = G(); cam(g, 50, 0, 1, { left: 0, right: 600 }); out.small = g.cam.x; const z = G({ cam: { x: 0, y: 0, zoom: 2 } }); cam(z, 2990, 0, 1, land); out.zoom = z.cam.x;""")
        self.assertEqual(r, {'small': -200, 'zoom': 2500})

    def test_a_play_begins_with_the_camera_in_its_place_and_then_it_glides(self):
        r = node(G + "const g = G({ steps: 1 }); cam(g, 900, 0, 0.12, land); out.first = g.cam.x; g.steps = 2; cam(g, 1000, 0, 0.12, land); out.next = Math.round(g.cam.x);")
        self.assertEqual(r, {'first': 400, 'next': 412})

    def test_two_are_seen_together_and_when_they_are_too_far_apart_the_player_is(self):
        r = node(G + """const g = G(), p = { x: 1000, y: 0 }, f = { x: 1600, y: 0 }; many(g, 200, () => cam(g, [p, f], 0, 0.12, land)); out.both = Math.round(g.cam.x); f.x = 2900; many(g, 200, () => cam(g, [p, f], 0, 0.12, land)); out.far = Math.round(g.cam.x);
          p.x = 1860; cam(g, [p], 0, 0, land); out.seen = p.x > g.cam.x && p.x < g.cam.x + 950;""")
        self.assertEqual(r, {'both': 800, 'far': 880, 'seen': True})

    def test_the_first_follow_after_a_choosing_screen_and_a_new_place_do_not_glide(self):
        r = node(G + "const g = G({ steps: 400 }); cam(g, 1500, 0, 0.12, land); out.first = g.cam.x; g.steps++; cam(g, 1510, 0, 0.12, land); out.then = Math.round(g.cam.x); g.steps++; cam(g, 2900, 0, 0.12, land); out.put = g.cam.x;")
        self.assertEqual(r, {'first': 1000, 'then': 1001, 'put': 2000})

    def test_the_camera_does_not_leap_when_another_opponent_is_followed(self):
        r = node(G + "const g = G(), p = { x: 1500, y: 0 }; many(g, 200, () => { g.steps++; cam(g, [p, { x: 2900, y: 0 }], 0, 0.12, land); }); const from = g.cam.x; g.steps++; cam(g, [p, { x: 100, y: 0 }], 0, 0.12, land); out.leap = Math.abs(g.cam.x - from) < 150; many(g, 200, () => { g.steps++; cam(g, [p, { x: 100, y: 0 }], 0, 0.12, land); }); out.there = g.cam.x < from - 500;")
        self.assertEqual(r, {'leap': True, 'there': True})

    def test_a_new_play_forgets_where_the_camera_was(self):
        """begin() of studio.js sets g.camAt back; without it a first follow at step 90 after a play that ended at step 80 glided from the corner."""
        r = node(G + "const g = G({ steps: 90, camAt: undefined }); cam(g, 900, 0, 0.12, land); out.x = g.cam.x;")
        self.assertEqual(r['x'], 400)
        kit = (ROOT / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8')
        begin = kit[kit.index('    function begin() {'):]
        self.assertLess(begin.index('g.camAt = undefined;'), begin.index('runInit()'))

    def test_only_a_top_is_enough_and_a_near_camera_keeps_the_ground(self):
        r = node(G + "const g = G(); cam(g, 1500, 450, 1, { left: 0, right: 3000, top: -400 }); out.ground = g.cam.y; cam(g, 1500, -300, 1, { left: 0, right: 3000, top: -400 }); out.high = g.cam.y; const z = G({ cam: { x: 0, y: 0, zoom: 2 } }); cam(z, 1500, 0, 1, land); out.near = z.cam.y;")
        self.assertEqual(r, {'ground': 0, 'high': -400, 'near': 250})

    def test_an_opponent_who_is_gone_is_left_out(self):
        r = node(G + "const g = G(); cam(g, [{ x: 1500, y: 0 }, undefined], 0, 1, land); out.x = g.cam.x;")
        self.assertEqual(r['x'], 1000)

    def test_up_and_down_only_when_the_world_says_so(self):
        r = node(G + """const g = G(); many(g, 200, () => cam(g, 1500, 900, 0.12, { left: 0, right: 3000, top: 0, bottom: 1000 })); out.y = Math.round(g.cam.y); const h = G(); many(h, 200, () => cam(h, 1500, 900, 0.12, land)); out.flat = h.cam.y;""")
        self.assertEqual(r, {'y': 500, 'flat': 0})

    def test_what_is_wrong_is_said_at_once(self):
        r = node(G + """const g = G(), bad = f => { try { f(); return ''; } catch (e) { return e.message; } }; out.e = [() => cam(g, 'a', 0, 1, land), () => cam(g, [], 0, 1, land), () => cam(g, [{ x: 1 }], 0, 1, land), () => cam(g, 1, 0, 1, { width: 9 }), () => cam(g, 1, 0, 1, { left: 9, right: 3 }), () => cam(g, 1, 0, 'x', land), () => cam(g, 1, 0, 2, land), () => cam(g, [undefined, { x: 1, y: 1 }], 0, 1, land)].map(bad); out.x = g.cam.x;""")
        self.assertTrue(all(e.startswith('g.camFollow: ') for e in r['e']), r)
        self.assertEqual(r['x'], 0)

    def test_the_kit_and_the_prompt_have_it(self):
        kit = (ROOT / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8')
        self.assertIn('window.StudioPhysics.camera(g, x, y, k, world)', kit)
        self.assertIn('{left, right, top, bottom}): the last one is where the world ENDS', PR.SYSTEM)


if __name__ == '__main__':
    unittest.main()
