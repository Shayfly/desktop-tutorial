"""Studio.team (omni_prod/game_free/physics.js): football players seen from above, over Studio.actor. The real physics.js in node: two teams play whole matches. Mutations: tests/negative_controls/game_team.json."""
from __future__ import annotations

import unittest

from omni_prod.game_free import prompt as PR
from omni_prod.game_free.guard import ALLOWED_HANDLES
from tests.test_game_actor import ROOT, node

PITCH = """const P = { x: 60, y: 60, w: 1160, h: 600 }, T = 90, S = window.StudioPhysics;
function men(g, dir) { return [[0.04, .5], [.25, .3], [.25, .7], [.42, .35], [.42, .65]].map(([x, y], i) => A(g, 'p' + i, { x: dir > 0 ? P.x + P.w * x : P.x + P.w * (1 - x), y: P.y + P.h * y, face: dir, tall: T, walk: 150, run: 230, sport: true, above: true, left: P.x, right: P.x + P.w, top: P.y, bottom: P.y + P.h })); }
const far = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
"""
MATCH = PITCH + """function match(seed, secs) { let r = seed * 7919 + 1; const g = world(M); g.rand = () => (r = (r * 16807) % 2147483647) / 2147483647; const sides = [men(g, 1), men(g, -1)], t = [1, -1].map(dir => S.team(g, { dir, pitch: P, goal: 200 })), b = { x: 640, y: 360, vx: 0, vy: 0, r: 12 };
  const l = { goals: [0, 0], own: 0, kicks: 0, missed: 0, close: 0, pairs: 0, stuck: 0, keeper: 0 }; let by = 0, still = 0, last = { x: 0, y: 0 };
  for (let i = 0; i < secs * 60; i++) { g.time += DT; t.forEach((q, k) => q.step(DT, sides[k], b, sides[1 - k])); sides.forEach((q, k) => { q.forEach(a => { if (a.update(DT).contact) { if (t[k].kick(a, b)) { l.kicks++; by = k; } else l.missed++; } }); l.keeper = Math.max(l.keeper, Math.abs(q[0].x - (k ? P.x + P.w : P.x)));
      for (let x = 1; x < 5; x++) for (let y = x + 1; y < 5; y++) { l.pairs++; if (far(q[x], q[y]) < T * 0.6) l.close++; } });
    const goal = t[0].roll(DT, b); if (goal) { const k = goal > 0 ? 0 : 1; l.goals[k]++; if (by !== k) l.own++; b.x = 640; b.y = 360; b.vx = b.vy = 0; }
    if (far(b, last) < 30) still++; else { still = 0; last = { x: b.x, y: b.y }; } if (still === 300) l.stuck++; } return l; } """


class TheyPlayFootball(unittest.TestCase):
    def test_whole_matches(self):
        r = node(MATCH + "out.m = [1, 2, 3, 4, 5, 6].map(s => match(s, 120));")['m']
        for m in r:
            self.assertGreater(m['kicks'], 60, m)                                   # there is a game
            self.assertGreater(m['kicks'] / (m['kicks'] + m['missed']), 0.8, m)     # a leg that swings meets the ball
            self.assertLess(m['close'] / m['pairs'], 0.03, m)                       # not all of them on the ball
            self.assertEqual((m['own'], m['stuck']), (0, 0), m)
            self.assertLess(m['keeper'], 150, m)
        goals = [sum(m['goals'][k] for m in r) for k in (0, 1)]
        self.assertGreater(min(goals), 5, goals)                                    # nobody wins by being stepped second

    def test_only_the_nearest_goes_and_the_others_keep_their_shape(self):
        r = node(PITCH + """const g = world(M); g.rand = () => 0.5; const q = men(g, 1), t = S.team(g, { dir: 1, pitch: P, goal: 200 }), b = { x: 640, y: 200, vx: 0, vy: 0, r: 12 }, at = q.map(a => far(a, b)); for (let i = 0; i < 40; i++) { g.time += DT; t.step(DT, q, b, []); q.forEach(a => a.update(DT)); } out.near = q.map((a, i) => far(a, b) < at[i] - 60);""")
        self.assertEqual(r['near'], [False, False, False, True, False])

    def test_the_ball_is_his_who_is_nearest_and_it_goes_the_way_he_runs(self):
        r = node(PITCH + """const g = world(M), q = men(g, 1), t = S.team(g, { dir: 1, pitch: P, goal: 200 }), a = q[1], o = q[2], b = { x: 0, y: 0, vx: 0, vy: 0, r: 12 }; for (let i = 0; i < 20; i++) { g.time += DT; a.go(0, 1); a.update(DT); } b.x = a.x; b.y = a.y + 25; o.place(b.x, b.y + 10); out.his = t.touch(a, b, [o]); o.place(b.x, b.y + 60); out.mine = t.touch(a, b, [o]); out.way = [Math.abs(b.vx) < 1, b.vy > 150]; b.y += 200; out.far = t.touch(a, b, []);""")
        self.assertEqual(r, {'his': False, 'mine': True, 'way': [True, True], 'far': False})

    def test_who_is_on_the_wrong_side_of_the_ball_goes_round_it(self):
        r = node(PITCH + """const g = world(M); g.rand = () => 0.5; out.r = [0, 20, -20].map(dy => { const q = [0, 3].map(i => men(g, 1)[i]), t = S.team(g, { dir: 1, pitch: P, goal: 200 }), a = q[1], b = { x: 500, y: 360, vx: 0, vy: 0, r: 12 }; a.place(600, 360 + dy); let low = 500, closest = 999, behind = 0;
          for (let i = 0; i < 150; i++) { g.time += DT; t.step(DT, q, b, []); if (!behind) closest = Math.min(closest, far(a, b)); if (a.x < b.x) behind = 1; q.forEach(z => z.update(DT)); t.roll(DT, b); low = Math.min(low, b.x); } return [low > 495, closest > 25, b.x > 520]; });""")
        self.assertEqual(r['r'], [[True, True, True]] * 3)

    def test_the_ball_comes_back_from_the_lines_and_not_from_the_goal(self):
        r = node(PITCH + """const t = S.team(world(M), { dir: 1, pitch: P, goal: 200 }); const go = (y, vx, vy) => { const b = { x: 640, y, vx, vy, r: 12 }; let v = 0, in_ = true; for (let i = 0; i < 240 && !v; i++) { v = t.roll(DT, b); in_ = in_ && b.y > 60 && b.y < 660 && (v !== 0 || b.x > 40 && b.x < 1240); } return [v, in_]; }; out.right = go(360, 1500, 0); out.left = go(360, -1500, 0); out.wide = go(120, 1500, 0); out.side = go(360, 0, 1500);""")
        self.assertEqual(r, {'right': [1, True], 'left': [-1, True], 'wide': [0, True], 'side': [0, True]})

    def test_what_is_wrong_is_said_at_once(self):
        r = node(PITCH + """const g = world(M), bad = f => { try { f(); return ''; } catch (e) { return e.message; } }, t = S.team(g, { pitch: P, goal: 200 }), b = { x: 1, y: 1, vx: 0, vy: 0, r: 9 }, side = A(g, 'x', { x: 1, y: 1, tall: 90 });
          out.e = [() => S.team(g, { goal: 200 }), () => S.team(g, { pitch: P }), () => S.team(g, { pitch: P, goal: 9, speed: 1 }), () => S.team(g, { pitch: P, goal: 9, dir: 0 }), () => t.step(DT, [side], b, []), () => t.step(DT, men(g, 1), { x: 1 }, []), () => t.step(DT, men(g, 1), b), () => t.kick(side, b)].map(bad);""")
        self.assertTrue(all(e.startswith('Studio.team: ') for e in r['e']), r)

    def test_the_kit_the_guard_and_the_prompt_have_it(self):
        self.assertIn('team: window.StudioPhysics.team', (ROOT / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8'))
        self.assertIn('team', ALLOWED_HANDLES)
        self.assertIn('FOOTBALL SEEN FROM ABOVE', PR.SYSTEM)


if __name__ == '__main__':
    unittest.main()
