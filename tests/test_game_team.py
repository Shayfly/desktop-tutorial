"""Studio.team (omni_prod/game_free/physics.js): football players seen from above, over Studio.actor. The real physics.js in node: two teams play whole matches. Mutations: tests/negative_controls/game_team.json."""
from __future__ import annotations

import json
import unittest

from omni_prod.game_free import prompt as PR
from omni_prod.game_free.guard import ALLOWED_HANDLES
from tests.test_game_actor import ROOT, node

PITCHES = {'wide': [40, 90, 987, 490], 'phone': [30, 60, 1217, 300], 'near': [60, 60, 900, 600]}          # the pitches of a computer, a phone held sideways and a nearly square one
SETUP = """const S = window.StudioPhysics, far = (a, b) => Math.hypot(a.x - b.x, a.y - b.y), SHAPE = { 5: [[.04, .5], [.25, .3], [.25, .7], [.42, .35], [.42, .65]], 3: [[.04, .5], [.3, .35], [.38, .65]], 2: [[.04, .5], [.38, .5]] };
Math.random = () => { throw new Error('Math.random breaks replay'); };
const one = (g, P, T, dir, x, y, id) => A(g, 'p', { x: dir > 0 ? P.x + P.w * x : P.x + P.w * (1 - x), y: P.y + P.h * y, face: dir, tall: T, walk: P.w * 0.13, run: P.w * 0.2, sport: true, above: true, left: P.x, right: P.x + P.w, top: P.y, bottom: P.y + P.h, id });
const side = (g, P, T, dir, n) => SHAPE[n || 5].map(([x, y], i) => one(g, P, T, dir, x, y, 'p' + dir + i)), pitch = a => ({ x: a[0], y: a[1], w: a[2], h: a[3] });
const start = (P, T, o) => { const g = world(M); g.rand = () => 0.5; return { g, P, T, t: S.team(g, Object.assign({ dir: 1, pitch: P, goal: P.h / 3 }, o)), b: { x: P.x + P.w / 2, y: P.y + P.h / 2, vx: 0, vy: 0, r: T * 0.13 } }; };
"""
RULES = SETUP + "const P = pitch([40, 90, 987, 490]), man = (s, dir, x, y, id) => A(s.g, 'p', { x: P.x + P.w * x, y: P.y + P.h * y, face: dir, tall: 70, walk: P.w * 0.13, run: P.w * 0.2, sport: true, above: true, left: P.x, right: P.x + P.w, top: P.y, bottom: P.y + P.h, id }), turn = (s, q, z) => { s.g.time += DT; s.t.step(DT, q, s.b, z); q.forEach(a => { if (a.update(DT).contact) s.t.kick(a, s.b); }); };\n"          # one rule at a time
# two sides over the kit exactly as the prompt has it. bot: a person on the left side who stands ('idle') or runs with the ball and shoots ('run'); rev: the right side is stepped first
MATCH = SETUP + """function match(o) { let r = o.seed * 7919 + 1; const g = world(M); g.rand = () => (r = (r * 16807) % 2147483647) / 2147483647; const P = pitch(o.p), T = P.h * (o.tall || 0.15), q = [side(g, P, T, 1, o.n), side(g, P, T, -1, o.n)], t = [1, -1].map(dir => S.team(g, Object.assign({ dir, pitch: P, goal: P.h / 3 }, o.opt, dir < 0 ? o.them : null))), me = o.bot ? q[0].pop() : null, home = me && [me.x, me.y], b = { x: 0, y: 0, vx: 0, vy: 0, r: T * 0.13 }; (o.slow || []).forEach((k, i) => q[i].forEach(a => { a.limits.walk *= k; a.limits.run *= k; }));
  const l = { goals: [0, 0], kicks: 0, missed: 0, stuck: 0, own: 0, close: 0, at: [], left: 0, mine: 0, air: 0 }; let first = 0, still = 0, last = [0, 0], by = 0; const again = () => { t[0].kickoff(q[0], b, first === 0); t[1].kickoff(q[1], b, first === 1); if (me) me.place(home[0], home[1], 1); }; again();
  for (let i = 0; i < o.secs * 60; i++) { g.time += DT; const order = o.rev ? [1, 0] : [0, 1], mine = me ? q[0].concat(me) : q[0];
    if (me && o.bot === 'run') { const d = far(b, me), gx = P.x + P.w - me.x, gy = P.y + P.h / 2 - me.y, n = Math.hypot(gx, gy) || 1; if (d < T * 0.5) { me.go(gx / n, gy / n, true); if (n < P.w * 0.3 && !me.busy && i % 25 === 0) me.act('kick'); } else me.go((b.x - me.x) / d, (b.y - me.y) / d, true); }
    order.forEach(k => k ? t[1].step(DT, q[1], b, mine) : t[0].step(DT, q[0], b, q[1], me)); if (me) { t[0].touch(me, b, q[1]); if (me.update(DT).contact) t[0].kick(me, b) ? l.mine++ : l.air++; }
    order.forEach(k => q[k].forEach(a => { if (a.update(DT).contact) { if (t[k].kick(a, b)) { l.kicks++; by = k; } else l.missed++; } })); if (q[0].concat(q[1]).filter(a => far(a, b) < T * 0.8).length > 4) l.close++;
    const s = t[0].roll(DT, b); if (s) { const k = s > 0 ? 0 : 1; l.goals[k]++; if (by !== k) l.own++; first = 1 - k; again(); } if (b.x < P.x - T || b.x > P.x + P.w + T || b.y < P.y || b.y > P.y + P.h) l.left++;
    if (Math.hypot(b.x - last[0], b.y - last[1]) < T * 0.3) { if (++still === 300) l.stuck++; } else { still = 0; last = [b.x, b.y]; } if (i % 600 === 0) l.at.push(b.x, b.y); } return l; }
const total = (o, n) => { const z = { goals: [0, 0], kicks: 0, missed: 0, stuck: 0, close: 0, left: 0, mine: 0, air: 0 }; for (let s = 1; s <= n; s++) { const l = match(Object.assign({ seed: s, secs: 90 }, o)); for (const k in z) if (k === 'goals') { z.goals[0] += l.goals[0]; z.goals[1] += l.goals[1]; } else z[k] += l[k]; } return z; };
"""


class TheyPlayFootball(unittest.TestCase):
    def test_whole_matches_on_every_pitch(self):
        r = node(MATCH + f"const p = {json.dumps(PITCHES)}; for (const n in p) out[n] = total({{ p: p[n] }}, 6);")
        for name, m in r.items():
            with self.subTest(pitch=name):
                self.assertGreater(m['kicks'], 150, m)
                self.assertGreater(m['kicks'] / (m['kicks'] + m['missed']), 0.6, m)          # the rest are balls a rival took while the leg went back
                self.assertEqual((m['stuck'], m['left']), (0, 0), m)
                self.assertLess(m['close'] / (6 * 5400), 0.1, m)
                self.assertTrue(2 <= sum(m['goals']) <= 6 * 1.5 * 6, m)                      # goals fall, and not every few seconds

    def test_nobody_wins_by_being_stepped_first_or_second(self):
        r = node(MATCH + "out.r = [2, 3, 5].map(n => [false, true].map(rev => total({ p: [40, 90, 987, 490], n, rev }, 12).goals));")
        for n, both in zip((2, 3, 5), r['r']):
            for left, right in both:
                self.assertLess(abs(left - right), 0.5 * (left + right) + 4, (n, both))

    def test_the_ordinary_level_is_won_by_playing_and_the_hard_one_is_not_a_gift(self):
        """The level of the prompt. The review of 2026-12-25: with slower rivals alone, who never touched a key won 38 of 40. The person here only runs at the goal and shoots; no real person was measured."""
        r = node(MATCH + f"const p = {json.dumps(PITCHES)}; const net = (bot, o) => {{ const z = [0, 0]; for (const n in p) {{ const g = total(Object.assign({{ p: p[n], bot }}, o), 16).goals; z[0] += g[0]; z[1] += g[1]; }} return z; }}; const easy = {{ slow: [0.7, 0.7], them: {{ miss: 0.6, rest: 0.9, keeper: 0.3 }} }};"
                 + "out.play = net('run', easy); out.idle = net('idle', easy); out.hard = net('idle', {});")
        self.assertGreater(r['play'][0], 1.3 * r['play'][1], r)
        self.assertGreater(r['play'][0] - r['play'][1], r['idle'][0] - r['idle'][1], r)
        self.assertLess(r['idle'][0], 1.25 * r['idle'][1], r)          # who stands does not win by himself
        self.assertLess(r['hard'][0], r['hard'][1], r)
        self.assertLessEqual(r['play'][0], 3 * 16 * 1.5 * 3, r)          # and not at will: at most three a minute

    def test_a_man_beside_a_resting_ball_goes_to_it(self):
        """The review of 2026-12-25: half a height behind it he stood for ever, and a match did not begin."""
        r = node(SETUP + """out.never = 0; for (let dx = -60; dx <= 60; dx += 6) for (let dy = -60; dy <= 60; dy += 6) { const s = start(pitch([60, 60, 900, 600]), 90), q = [one(s.g, s.P, 90, 1, 0.04, 0.5, 'k'), one(s.g, s.P, 90, 1, 0.5, 0.5, 'a')]; s.t.step(0, q, s.b, []); q[1].place(s.b.x + dx, s.b.y + dy, 1); const x = s.b.x; let i = 0; for (; i < 180 && s.b.x === x; i++) { s.g.time += DT; s.t.step(DT, q, s.b, []); q.forEach(a => { if (a.update(DT).contact) s.t.kick(a, s.b); }); s.t.roll(DT, s.b); } if (i === 180) out.never++; }""")
        self.assertEqual(r['never'], 0)

    def test_nobody_kicks_the_ball_out_of_the_keepers_hands(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), k = one(s.g, s.P, 70, 1, 0.04, 0.5, 'k'), me = one(s.g, s.P, 70, -1, 0.5, 0.5, 'me'); s.t.kickoff([k], s.b, true); me.place(k.x + 40, k.y, -1); me.go(-1, 0); me.act('kick'); let mine = null, his = null; for (let i = 0; i < 60 && his === null; i++) { s.g.time += DT; const at = me.update(DT).contact; if (!at && mine === null) { s.b.x = me.x - 20; s.b.y = me.y; } if (mine === null) { if (at) { s.b.x = k.x + 20; s.b.y = k.y; s.b.vx = s.b.vy = 0; s.t.step(DT, [k], s.b, [me]); mine = [s.t.kick(me, s.b), s.b.vx]; } continue; } s.t.step(DT, [k], s.b, [me]); if (k.update(DT).contact) his = [s.t.kick(k, s.b), s.b.vx > 0]; } out.r = [mine, his];""")
        self.assertEqual(r['r'], [[False, 0], [True, True]])

    def test_a_fighter_who_turns_about_goes_on_running(self):
        r = node(SETUP + """out.r = [[190, 280], [190, 330], [190, 400], [128, 197]].map(([walk, run]) => { const g = world(M), a = A(g, 'p', { x: 100, y: 0, tall: 120, walk, run }); let s = new Set(); for (let i = 0; i < 140; i++) { g.time += DT; a.go(i < 60 ? 1 : -1, 0, true); a.update(DT); if (i > 58) s.add(a.state); } a.go(0, 0); for (let i = 0; i < 40; i++) { g.time += DT; a.go(-0.2, 0); a.update(DT); } const slow = a.state; for (let i = 0; i < 90; i++) { g.time += DT; a.go(-1, 0, true); a.update(DT); } for (let i = 0; i < 30; i++) { g.time += DT; a.go(-0.35, 0, true); a.update(DT); } return [[...s].join(), slow, a.state]; });""")
        self.assertEqual(r['r'], [['run', 'walk', 'walk']] * 4)          # and who really slows down walks within half a second

    def test_the_same_play_twice_is_the_same_match(self):
        r = node(MATCH + "const m = () => JSON.stringify(match({ seed: 5, secs: 60, p: [40, 90, 987, 490] })); out.same = m() === m();")
        self.assertTrue(r['same'])

    def test_the_persons_kick_meets_the_ball_he_runs_with(self):
        """The review of 2026-12-25: pressed while running, 0 to 35 kicks of 100 met the ball."""
        r = node(SETUP + """for (const T of [45, 70, 120]) { let hit = 0; for (let at = 60; at < 100; at++) { const { g, t, b } = start(pitch([0, 0, 4000, 600]), T), a = A(g, 'p', { x: 100, y: 300, tall: T, walk: 190, run: 330, sport: true, above: true }); b.x = 100 + T * 0.3; for (let i = 0; i < 180; i++) { g.time += DT; a.go(1, 0, true); if (i === at) a.act('kick'); t.touch(a, b, []); if (a.update(DT).contact && t.kick(a, b) && b.vx > 2000 && b.vy === 0) hit++; t.roll(DT, b); } } out[T] = hit; }""")
        self.assertEqual(r, {'45': 40, '70': 40, '120': 40})

    def test_the_keeper_stops_a_ball_that_reaches_him_and_runs_to_one_beside_him(self):
        r = node(SETUP + """const shot = (y, v, opt, far_ = 310) => { const s = start(pitch([40, 90, 987, 490]), 70, opt), q = side(s.g, s.P, s.T, 1); s.t.kickoff(q, s.b, true); s.b.x = 40 + far_; s.b.y = 335; const dy = y / far_ * v; for (let i = 0; i < 120; i++) { if (i === 10) { s.b.vx = -v; s.b.vy = dy; } s.g.time += DT; s.t.step(DT, [q[0]], s.b, []); if (q[0].update(DT).contact) s.t.kick(q[0], s.b); if (s.t.roll(DT, s.b)) return 'goal'; } return s.b.vx >= 0 ? 'saved' : 'on its way'; };
          out.at = [600, 1200, 2000].map(v => shot(0, v)); out.beside = [shot(55, 700, { keeper: 1 }), shot(-55, 700, { keeper: 1 })]; out.corner = [shot(68, 612, {}, 150), shot(68, 612, {}, 310)];""")
        self.assertEqual(r, {'at': ['saved'] * 3, 'beside': ['saved'] * 2, 'corner': ['goal', 'saved']})          # the speed of the kit's own shots: into the corner from near it is a goal, from far he is there in time

    def test_after_a_goal_everybody_is_back_and_the_side_that_conceded_begins(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), q = side(s.g, s.P, s.T, 1), at = q.map(a => [a.x, a.y]); s.t.kickoff(q, s.b, true); const run = first => { s.t.kickoff(q, s.b, first); out.home = q.every((a, i) => a.x === at[i][0] && a.y === at[i][1]); let d = 999; for (let i = 0; i < 50; i++) { s.g.time += DT; s.t.step(DT, q, s.b, []); q.forEach(a => a.update(DT)); d = Math.min(d, ...q.map(a => far(a, s.b))); } return d < 40; }; out.first = run(true); out.waits = run(false); out.back = out.home;""")
        self.assertEqual(r, {'home': True, 'first': True, 'waits': False, 'back': True})

    def test_the_one_with_the_ball_loses_it_to_who_stays_beside_him(self):
        """From behind, a man of the other side and the person's own player both, and not before the time is over."""
        r = node(SETUP + """const go = (tackle, who) => { const s = start(pitch([0, 90, 6000, 490]), 70, { dir: -1, tackle }), mk = (x, y, f) => A(s.g, 'p', { x, y, face: f, tall: 70, walk: 130, run: 200, sport: true, above: true }), him = mk(336, 335, 1), d = mk(300, 365, 1), k = mk(5900, 335, -1), q = who === 'person' ? [k] : [k, d]; s.b.x = 356; s.b.y = 335; let at = null;
          for (let i = 0; i < 150 && at === null; i++) { s.g.time += DT; him.go(1, 0, true); if (who === 'person') { const n = far(d, s.b) || 1; d.go((s.b.x - d.x) / n, (s.b.y - d.y) / n, true); } const v = [s.b.vx, s.b.vy]; s.t.step(DT, q, s.b, [him], who === 'person' ? d : undefined); if (Math.hypot(s.b.vx - v[0], s.b.vy - v[1]) > 300) at = i; s.t.touch(him, s.b, [d]); [him, d, k].forEach(a => a.update(DT)); s.t.roll(DT, s.b); } return at; };
          out.r = ['man', 'person'].map(w => { const a = go(0.2, w), b = go(0.6, w); return [a !== null, b !== null && b - a >= 15, go(99, w)]; });""")
        self.assertEqual(r['r'], [[True, True, None]] * 2)

    def test_who_has_the_ball_does_not_win_it_again(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70, { tackle: 0.1 }), k = one(s.g, s.P, s.T, 1, 0.04, 0.5, 'k'), me = one(s.g, s.P, s.T, 1, 0.5, 0.5, 'me'), foe = one(s.g, s.P, s.T, -1, 0.44, 0.5, 'f'); s.b.x = me.x + 12; let most = 0; for (let i = 0; i < 40; i++) { s.g.time += DT; s.t.step(DT, [k], s.b, [foe], me); k.update(DT); most = Math.max(most, Math.hypot(s.b.vx, s.b.vy)); } out.r = [far(foe, s.b) < 51, most];""")
        self.assertEqual(r['r'], [True, 0])

    def test_a_ball_a_rival_has_is_won_back_together(self):
        r = node(SETUP + """const go = rival => { const s = start(pitch([40, 90, 987, 490]), 70), q = side(s.g, s.P, s.T, 1).slice(0, 4), me = one(s.g, s.P, s.T, 1, 0.5, 0.75, 'me'), foe = one(s.g, s.P, s.T, -1, rival ? 0.46 : 0.05, 0.5, 'f'); const at = far(q[3], s.b); for (let i = 0; i < 20; i++) { s.g.time += DT; s.t.step(DT, q, s.b, [foe], me); q.forEach(a => a.update(DT)); s.b.vx = s.b.vy = 0; } return at - far(q[3], s.b) > 25; }; out.r = [go(true), go(false)];""")
        self.assertEqual(r['r'], [True, False])

    def test_his_mates_leave_the_ball_to_him_and_pass_to_him(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), q = side(s.g, s.P, s.T, 1).slice(0, 4), me = one(s.g, s.P, s.T, 1, 0.42, 0.65, 'me'); s.b.x = me.x + 20; s.b.y = me.y; let near = 999; for (let i = 0; i < 120; i++) { s.g.time += DT; me.go(0.5, 0); s.t.step(DT, q, s.b, [], me); s.t.touch(me, s.b, []); me.update(DT); q.forEach(a => a.update(DT)); s.t.roll(DT, s.b); near = Math.min(near, ...q.map(a => far(a, s.b))); } out.leave = near > 40 && far(me, s.b) < 45;
          const z = start(pitch([40, 90, 987, 490]), 70), k = [one(z.g, z.P, z.T, 1, 0.04, 0.5, 'k'), one(z.g, z.P, z.T, 1, 0.3, 0.5, 'm')], p = one(z.g, z.P, z.T, 1, 0.5, 0.95, 'me'), foe = one(z.g, z.P, z.T, -1, 0.62, 0.5, 'f'); z.b.x = k[1].x + 20; z.b.y = k[1].y; out.passed = false; for (let i = 0; i < 40; i++) { z.g.time += DT; z.t.step(DT, k, z.b, [foe], p); p.update(DT); k.forEach(a => { if (a.update(DT).contact && z.t.kick(a, z.b)) out.passed = z.b.vx > 100 && z.b.vy > 50; }); z.t.roll(DT, z.b); }""")
        self.assertEqual(r, {'leave': True, 'passed': True})

    def test_only_the_nearest_goes_and_the_others_keep_their_shape(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), q = side(s.g, s.P, s.T, 1); s.b.y = 200; const at = q.map(a => far(a, s.b)); for (let i = 0; i < 25; i++) { s.g.time += DT; s.t.step(DT, q, s.b, []); q.forEach(a => a.update(DT)); } out.near = q.map((a, i) => far(a, s.b) < at[i] - 45); s.b.x = 850; for (let i = 0; i < 90; i++) { s.g.time += DT; s.b.x = 850; s.b.y = 200; s.b.vx = s.b.vy = 0; s.t.step(DT, q, s.b, []); q.forEach(a => a.update(DT)); } out.with = q[1].x > 40 + 987 * 0.25 + 60;
          const away = q.filter((a, i) => i !== 2); q[2].place(900, 100); s.t.step(DT, q, s.b, []); s.b.x = 533; for (let i = 0; i < 400; i++) { s.g.time += DT; s.b.x = 533; s.b.y = 335; s.b.vx = s.b.vy = 0; s.t.step(DT, q, s.b, []); q.forEach(a => a.update(DT)); } out.home = far(q[2], { x: 40 + 987 * 0.25, y: 90 + 490 * 0.7 }) < 150;""")
        self.assertEqual(r, {'near': [False, False, False, True, False], 'with': True, 'home': True})

    def test_who_is_on_the_wrong_side_of_the_ball_goes_round_it(self):
        r = node(SETUP + """out.r = [0, 20, -20].map(dy => { const s = start(pitch([60, 60, 1160, 600]), 90), q = [one(s.g, s.P, 90, 1, 0.04, 0.5, 'k'), one(s.g, s.P, 90, 1, 0.42, 0.35, 'm')], a = q[1], b = s.b; s.t.step(0, q, b, []); b.x = 500; b.y = 360; a.place(600, 360 + dy); let low = 500, closest = 999, behind = 0;
          for (let i = 0; i < 150; i++) { s.g.time += DT; s.t.step(DT, q, b, []); if (!behind) closest = Math.min(closest, far(a, b)); if (a.x < b.x) behind = 1; q.forEach(z => z.update(DT)); s.t.roll(DT, b); low = Math.min(low, b.x); } return [low > 490, closest > 25, b.x > 520]; });""")
        self.assertEqual(r['r'], [[True, True, True]] * 3)

    def test_the_ball_is_his_who_is_nearest_and_it_goes_the_way_he_runs(self):
        r = node(SETUP + """const s = start(pitch([60, 60, 1160, 600]), 90), q = side(s.g, s.P, 90, 1), a = q[1], o = q[2], b = s.b, t = s.t; for (let i = 0; i < 20; i++) { s.g.time += DT; a.go(0, 1); a.update(DT); } b.x = a.x; b.y = a.y + 25; o.place(b.x, b.y + 10); out.his = t.touch(a, b, [o]); o.place(b.x, b.y + 60); out.mine = t.touch(a, b, [o]); out.way = [Math.abs(b.vx) < 1, b.vy > 150]; b.y += 200; out.far = t.touch(a, b, []);""")
        self.assertEqual(r, {'his': False, 'mine': True, 'way': [True, True], 'far': False})

    def test_an_easier_level_is_easier(self):
        """Every option of a level does something: miss spreads the shots, rest keeps who kicked away from the ball."""
        r = node(SETUP + """const P = pitch([40, 90, 987, 490]); const ys = miss => { const l = []; for (let k = 0; k < 40; k++) { let n = k * 7919 + 1; const g = world(M); g.rand = () => (n = (n * 16807) % 2147483647) / 2147483647; const t = S.team(g, { pitch: P, goal: 163, miss }), q = [one(g, P, 70, 1, 0.04, 0.5, 'k'), one(g, P, 70, 1, 0.8, 0.5, 's')], b = { x: P.x + P.w * 0.8 + 20, y: 335, vx: 0, vy: 0, r: 9 };
          for (let i = 0; i < 90; i++) { g.time += DT; t.step(DT, q, b, []); q[0].update(DT); if (q[1].update(DT).contact && t.kick(q[1], b)) { l.push(b.y + b.vy / b.vx * (P.x + P.w - b.x)); break; } t.roll(DT, b); } } return l; };
          const wide = l => l.filter(y => Math.abs(y - 335) > 81).length; const a = ys(0), z = ys(1.5); out.shots = [a.length, z.length]; out.exact = wide(a); out.wide = wide(z) > 8;
          const after = rest => { const s = start(P, 70, { rest }), q = [one(s.g, P, 70, 1, 0.04, 0.5, 'k'), one(s.g, P, 70, 1, 0.8, 0.5, 's')]; s.b.x = q[1].x + 20; let done = 0, went = 0; for (let i = 0; i < 100; i++) { s.g.time += DT; s.t.step(DT, q, s.b, []); q[0].update(DT); if (q[1].update(DT).contact) { s.t.kick(q[1], s.b); done = 1; s.b.x = q[1].x; s.b.y = q[1].y + 200; } if (done) { s.b.vx = s.b.vy = 0; if (++done === 30) went = q[1].y; } } return went; }; out.rest = after(3) < after(0) - 20;""")
        self.assertEqual(r, {'shots': [40, 40], 'exact': 0, 'wide': True, 'rest': True})

    def test_nobody_walks_the_ball_through_the_keeper(self):
        """The review of 2026-12-25: on a long, low pitch who only ran at the goal took the ball off the keeper's foot, 16 times of 16. What he has stopped is his until he has kicked it."""
        r = node(SETUP + f"const p = {json.dumps(PITCHES)};" + """out.goals = 0; out.cleared = 0; for (const n in p) for (const tall of [0.1, 0.15, 0.2]) for (let y = 0.1; y < 0.95; y += 0.1) { const P = pitch(p[n]), T = P.h * tall, s = start(P, T, { dir: -1 }), me = one(s.g, P, T, 1, 0.6, y, 'me'), k = one(s.g, P, T, -1, 0.05, 0.5, 'k'), b = s.b; s.t.kickoff([k], b, true); b.x = me.x + T * 0.3; b.y = me.y; const us = S.team(s.g, { pitch: P, goal: P.h / 3 });
          for (let i = 0, end = 0; i < 900 && !end; i++) { s.g.time += DT; const d = far(me, b), x = d < T * 0.5 ? P.x + P.w + 20 - me.x : b.x - me.x, w = d < T * 0.5 ? P.y + P.h / 2 - me.y : b.y - me.y, q = Math.hypot(x, w) || 1; me.go(x / q, w / q, true); us.step(DT, [], b, [k], me); s.t.step(DT, [k], b, [me]); us.touch(me, b, [k]); me.update(DT); if (k.update(DT).contact) s.t.kick(k, b); if (us.roll(DT, b)) end = ++out.goals; else if (b.vx < -P.w * 0.2) end = ++out.cleared; } }""")
        self.assertEqual(r, {'goals': 0, 'cleared': 3 * 3 * 9})

    def test_a_keeper_who_is_knocked_down_does_not_keep_the_ball(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), k = one(s.g, s.P, 70, 1, 0.04, 0.5, 'k'), me = one(s.g, s.P, 70, -1, 0.93, 0.5, 'me'); s.t.kickoff([k], s.b, true); s.b.x = k.x + 20; for (let i = 0; i < 20; i++) { s.g.time += DT; me.go(0.3, 0); me.update(DT); } me.place(s.b.x + 5, s.b.y, -1); const run = () => { s.g.time += DT; me.go(-1, 0, true); s.t.step(DT, [k], s.b, [me]); const t = s.t.touch(me, s.b, []); me.update(DT); k.update(DT); return t; };
          out.his = [run(), run(), run(), run()].some(t => t); k.hurt({ dir: -1, push: 0, down: true }); me.place(s.b.x + 5, s.b.y, -1); out.free = [run(), run(), run()].some(t => t);""")
        self.assertEqual(r, {'his': False, 'free': True})

    def test_a_keeper_who_was_replaced_lets_go_of_the_ball(self):
        r = node(RULES + """const s = start(P, 70), k = man(s, 1, 0.04, 0.5, 'k'), n = man(s, 1, 0.3, 0.2, 'n'); s.t.kickoff([k], s.b, true); s.b.x = k.x + 20; turn(s, [k], []); out.his = s.b.held === k; turn(s, [n], []); out.free = !s.b.held;""")
        self.assertEqual(r, {'his': True, 'free': True})

    def test_the_keeper_clears_to_a_free_mate_or_to_the_empty_side(self):
        """Where the ball goes from his foot: [to the right, up or down]. A mate up the pitch; the same with a rival between; a rival on the upper side; one on the lower side; and a rival who stands nearer to the ball than the keeper."""
        r = node(RULES + """const clear = (mates, rivals, after) => { const s = start(P, 70), k = man(s, 1, 0.04, 0.5, 'k'), q = [k].concat(mates.map(([x, y], i) => man(s, 1, x, y, 'm' + i))), z = rivals.map(([x, y], i) => man(s, 1, x, y, 'r' + i)); s.t.kickoff(q, s.b, true); s.b.x = k.x + 20; for (let i = 0; i < 60; i++) { s.g.time += DT; s.t.step(DT, q, s.b, z); if (i === 2 && after) after(s, z); if (i === 12 && after) out.foot = Math.abs(s.b.y - k.y) < 8; if (k.update(DT).contact) return s.t.kick(k, s.b) && [s.b.vx > 0, Math.round(s.b.vy / s.b.vx * 10) / 10]; s.t.roll(DT, s.b); } return null; };
          out.mate = clear([[0.4, 0.45]], []); out.lane = clear([[0.4, 0.45]], [[0.22, 0.475]]); out.up = clear([], [[0.45, 0.15]]); out.down = clear([], [[0.45, 0.85]]); out.near = clear([], [[0.6, 0.15]], (s, z) => { s.b.y += 25; z[0].place(s.b.x, s.b.y, -1); }); out.far = clear([[0.2, 0.2], [0.4, 0.8]], []);""")
        self.assertTrue(r['mate'][0] and abs(r['mate'][1]) < 0.2, r)
        self.assertGreater(abs(r['lane'][1]), 0.2, r)
        self.assertGreater(r['up'][1], 0.2, r)
        self.assertLess(r['down'][1], -0.2, r)
        self.assertGreater(r['far'][1], 0.2, r)          # of two who are free the one further on
        self.assertTrue(r['near'] and r['near'][0] and r['foot'], r)          # the ball comes back to his foot also then

    def test_the_keeper_runs_for_a_shot_and_a_weaker_one_misreads_it(self):
        r = node(RULES + """const shot = (keeper, read) => { const s = start(P, 70, { keeper }); s.g.rand = () => read; const k = man(s, 1, 0.04, 0.5, 'k'); s.t.kickoff([k], s.b, true); s.b.x = P.x + P.w * 0.6; s.b.y = k.y - 60; s.b.vx = -P.w * 0.6; let run = false; for (let i = 0; i < 40; i++) { s.g.time += DT; s.t.step(DT, [k], s.b, []); k.update(DT); run = run || k.state === 'run'; s.b.x += s.b.vx * DT; } return [Math.round(k.y - P.y - P.h / 2), run]; }; out.good = [shot(1, 0.5), shot(1, 0.9)]; out.weak = [shot(0, 0.5), shot(0, 0.9)];""")
        self.assertEqual(r['good'][0], r['good'][1], r)
        self.assertTrue(r['good'][0][1], r)
        self.assertNotEqual(r['weak'][0][0], r['weak'][1][0], r)

    def test_who_has_let_the_ball_go_runs_at_full_speed(self):
        r = node(RULES + """const s = start(P, 70), a = man(s, 1, 0.1, 0.5, 'a'), go = n => { for (let i = 0; i < n; i++) { s.g.time += DT; a.go(1, 0, true); s.t.touch(a, s.b, []); a.update(DT); s.b.x += s.b.vx * DT; } return a.vx / a.limits.run; }; s.b.x = a.x + 20; const withIt = go(40); s.b.y = P.y; s.b.vx = 0; out.r = [withIt < 0.9, go(40) > 0.99];""")
        self.assertEqual(r['r'], [True, True])

    def test_a_ball_beside_him_comes_back_in_front_of_him(self):
        r = node(RULES + """out.r = [-14, 14].map(y => { const s = start(P, 70), a = man(s, 1, 0.3, 0.5, 'a'); for (let i = 0; i < 30; i++) { s.g.time += DT; a.go(1, 0, true); a.update(DT); } s.b.x = a.x + 15; s.b.y = a.y + y; return [s.t.touch(a, s.b, []), Math.sign(s.b.vy)]; });""")
        self.assertEqual(r['r'], [[True, 1], [True, -1]])

    def test_nobody_takes_the_ball_from_one_who_is_kicking_it(self):
        r = node(RULES + """out.r = [false, true].map(kicks => { const s = start(P, 70, { tackle: 0.1 }), k = man(s, 1, 0.04, 0.5, 'k'), a = man(s, 1, 0.5, 0.5, 'a'), z = man(s, -1, 0.4, 0.5, 'z'); s.t.kickoff([k, a], s.b, true); s.b.x = z.x - 20; s.b.y = z.y; a.place(s.b.x - 30, s.b.y, 1); if (kicks) { z.act('kick', { windup: 1 }); s.g.time += DT; z.update(DT); } let won = false; for (let i = 0; i < 15; i++) { s.g.time += DT; s.t.step(DT, [k, a], s.b, [z]); won = won || Math.hypot(s.b.vx, s.b.vy) > 100; } return won; });""")
        self.assertEqual(r['r'], [True, False])

    def test_he_shoots_at_either_post_and_not_while_a_rival_has_the_ball(self):
        r = node(RULES + """const shoot = (rand, rival) => { const s = start(P, 70); s.g.rand = () => rand; const k = man(s, 1, 0.04, 0.5, 'k'), a = man(s, 1, 0.85, 0.5, 'a'), z = rival ? [man(s, 1, 0.85, 0.5, 'z')] : []; s.t.kickoff([k, a], s.b, true); s.b.x = a.x + 22; s.b.y = a.y; if (rival) z[0].place(s.b.x + 4, s.b.y, -1); for (let i = 0; i < 40; i++) { s.g.time += DT; s.t.step(DT, [k, a], s.b, z); if (rival && a.state === 'strike') return 'kicks'; if (a.update(DT).contact) return s.t.kick(a, s.b) && Math.sign(s.b.vy); if (rival) return a.state === 'strike' ? 'kicks' : 'waits'; s.t.roll(DT, s.b); } return null; }; out.r = [shoot(0.2), shoot(0.8), shoot(0.2, true)];""")
        self.assertEqual(r['r'], [-1, 1, 'waits'])

    def test_the_shape_moves_sideways_with_the_ball_and_the_goal_line_gives_it_back(self):
        r = node(RULES + """const stands = y => { const s = start(P, 70), q = [[0.04, 0.5], [0.25, 0.5], [0.45, 0.5]].map(([x, z], i) => man(s, 1, x, z, 'q' + i)); s.t.kickoff(q, s.b, true); for (let i = 0; i < 180; i++) { s.g.time += DT; s.b.x = P.x + P.w * 0.6; s.b.y = P.y + P.h * y; s.b.vx = s.b.vy = 0; s.t.step(DT, q, s.b, []); q.forEach(a => a.update(DT)); } return q[1].y; }; out.moved = stands(0.9) - stands(0.1);
          const s = start(P, 70), back = (x, vx) => { s.b.x = x; s.b.y = P.y + 30; s.b.vx = vx; s.b.vy = 0; const goal = s.t.roll(DT, s.b); return [goal, s.b.vx * vx < 0]; }; out.line = [back(P.x + 5, -400), back(P.x + P.w - 5, 400)];""")
        self.assertGreater(r['moved'], 50)
        self.assertEqual(r['line'], [[0, True], [0, True]])

    def test_their_motions_do_not_flicker(self):
        """How often a man goes from one motion to another and back within a fifth of a second. Before: 47 times a minute, the keeper 53."""
        r = node(MATCH.replace('if (a.update(DT).contact) {', 'const e = a.update(DT); note(a, i); if (e.contact) {') + """const seen = new Map(); let back = 0; function note(a, i) { const m = seen.get(a) || { at: -99, was: '', now: 'idle' }; seen.set(a, m); if (a.state === m.now) return; const gait = x => /idle|walk|run/.test(x); if (gait(a.state) && gait(m.now) && a.state === m.was && i - m.at <= 12) back++; m.was = m.now; m.now = a.state; m.at = i; }
          for (let n = 1; n <= 4; n++) { seen.clear(); match({ seed: n, secs: 60, p: [40, 90, 987, 490] }); } out.back = back / 40;""")
        self.assertTrue(0 < r['back'] < 18, r)

    def test_every_option_of_a_team_does_something(self):
        r = node(SETUP + """const P = pitch([40, 90, 987, 490]); const go = (o, x) => { const s = start(P, 70, o), k = one(s.g, P, 70, 1, 0.04, 0.5, 'k'), a = one(s.g, P, 70, 1, x, 0.5, 's'); s.b.x = a.x + 20; let began = null; for (let i = 0; i < 400; i++) { s.g.time += DT; s.t.step(DT, [k, a], s.b, []); if (began === null && a.busy) began = [i, (P.x + P.w - s.b.x) / P.w]; k.update(DT); if (a.update(DT).contact && s.t.kick(a, s.b)) return { from: began[1], wait: i - began[0], v: Math.hypot(s.b.vx, s.b.vy) / P.w }; s.t.roll(DT, s.b); } return {}; };
          out.shoot = +(go({ shoot: 0.35 }, 0.5).from - go({ shoot: 0.15 }, 0.5).from).toFixed(1); out.power = [0.4, 0.8].map(power => +go({ power }, 0.8).v.toFixed(2)); out.windup = go({ windup: 0.5 }, 0.8).wait - go({ windup: 0.1 }, 0.8).wait;
          const clear = windup => { const s = start(P, 70, { windup }), k = one(s.g, P, 70, 1, 0.04, 0.5, 'k'); s.b.x = k.x + 20; for (let i = 0; i < 90; i++) { s.g.time += DT; s.t.step(DT, [k], s.b, []); if (k.update(DT).contact) return i; } }; out.clears = clear(0.5) - clear(0.1);
          const saved = keeper => { let n = 0; for (let q = 1; q <= 60; q++) { let r = q * 7919 + 1; const g = world(M); g.rand = () => (r = (r * 16807) % 2147483647) / 2147483647; const t = S.team(g, { pitch: P, goal: 163, keeper }), k = one(g, P, 70, 1, 0.04, 0.5, 'k'), b = { x: 300, y: 335, vx: 0, vy: 0, r: 9 }; t.step(DT, [k], b, []); b.vx = -600; b.vy = (q % 2 ? 1 : -1) * 140; let v = 0; for (let i = 0; i < 60 && !v; i++) { g.time += DT; t.step(DT, [k], b, []); k.update(DT); v = t.roll(DT, b); } if (!v) n++; } return n; }; out.saves = [saved(0), saved(1)];""")
        self.assertEqual(r['shoot'], 0.2, r)          # he shoots on the next touch, so a little nearer than he was told; the two settings lie as far apart as they say
        self.assertEqual(r['power'], [0.4, 0.8])
        self.assertTrue(20 <= r['windup'] <= 28 and 20 <= r['clears'] <= 28, r)          # 0.4 seconds are 24 steps
        self.assertGreater(r['saves'][1], r['saves'][0] + 15, r)

    def test_who_does_not_reach_the_ball_does_not_kick_it(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), q = side(s.g, s.P, 70, 1), me = one(s.g, s.P, 70, 1, 0.5, 0.8, 'me'); s.t.kickoff(q, s.b, true); const strike = (a, x) => { a.go(1, 0); a.act('kick'); for (let i = 0; i < 60; i++) { s.g.time += DT; if (a.update(DT).contact) { s.b.x = a.x + x; s.b.y = a.y; s.b.vx = s.b.vy = 0; return [s.t.kick(a, s.b), s.b.vx > 0]; } } }; out.far = strike(me, 200); out.near = strike(me, 25); out.told = strike(q[2], 25);""")
        self.assertEqual(r, {'far': [False, False], 'near': [True, True], 'told': [False, False]})          # one of the men kicks only where the team sent it

    def test_the_kick_off_begins_from_nothing(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), q = side(s.g, s.P, 70, 1); s.b.vx = 400; s.b.vy = 90; s.b.held = q[0]; s.t.kickoff(q, s.b, false); out.still = [s.b.vx, s.b.vy, s.b.held]; const d = far(q[3], s.b); let i = 0; while (i < 400 && d - Math.min(far(q[3], s.b), far(q[4], s.b)) < 20) { i++; s.g.time += DT; s.b.x = 533; s.b.y = 335; s.t.step(DT, q, s.b, []); q.forEach(a => a.update(DT)); } out.wait = i;""")
        self.assertEqual(r['still'], [0, 0, None])
        self.assertTrue(72 <= r['wait'] <= 96, r)          # 1.2 seconds are 72 steps, then he sets out

    def test_the_keeper_goes_with_the_ball_and_stays_between_the_posts(self):
        r = node(SETUP + """out.y = [120, 335, 550].map(y => { const s = start(pitch([40, 90, 987, 490]), 70), k = one(s.g, s.P, 70, 1, 0.04, 0.5, 'k'); let most = 0; for (let i = 0; i < 200; i++) { s.g.time += DT; s.b.x = 300; s.b.y = y; s.t.step(DT, [k], s.b, []); k.update(DT); most = Math.max(most, Math.abs(k.y - 335)); } return [Math.sign(Math.round((k.y - 335) / 10)), most <= 490 / 6 + 1]; });""")
        self.assertEqual(r['y'], [[-1, True], [0, True], [1, True]])

    def test_who_is_down_does_not_go_for_the_ball_and_a_fast_one_is_not_caught(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), q = [one(s.g, s.P, 70, 1, 0.04, 0.5, 'k'), one(s.g, s.P, 70, 1, 0.45, 0.5, 'a'), one(s.g, s.P, 70, 1, 0.3, 0.5, 'b')], me = one(s.g, s.P, 70, 1, 0.5, 0.6, 'me'); const run = (n, person) => { const x = q[2].x; for (let i = 0; i < n; i++) { s.g.time += DT; s.b.x = 533; s.b.y = 335; s.b.vx = s.b.vy = 0; s.t.step(DT, q, s.b, [], person); q.concat(person || []).forEach(a => a.update(DT)); } return q[2].x - x; }; s.t.step(0, q, s.b, []);
          q[1].hurt({ dir: -1, push: 0, down: true }); out.other = run(30) > 40; q[2].place(336, 335, 1); me.hurt({ dir: 1, push: 0, down: true }); out.forHim = run(30, me) > 40;
          const z = start(pitch([40, 90, 987, 490]), 70), a = one(z.g, z.P, 70, 1, 0.5, 0.5, 'a'); for (let i = 0; i < 20; i++) { z.g.time += DT; a.go(1, 0); a.update(DT); } const at = v => { z.b.x = a.x + 10; z.b.y = a.y; z.b.vx = v; z.b.vy = 0; return z.t.touch(a, z.b, []); }; out.caught = [at(0), at(900)];""")
        self.assertEqual(r, {'other': True, 'forHim': True, 'caught': [True, False]})

    def test_who_strikes_as_he_turns_faces_the_way_he_strikes(self):
        r = node(SETUP + """const g = world(M), a = one(g, pitch([40, 90, 987, 490]), 70, 1, 0.5, 0.5, 'a'); for (let i = 0; i < 20; i++) { g.time += DT; a.go(1, 0, true); a.update(DT); } g.time += DT; a.go(-1, 0, true); a.act('kick'); a.update(DT); out.way = [a.state, a.dir.x, a.face];""")
        self.assertEqual(r['way'], ['strike', -1, -1])

    def test_two_at_the_same_distance_do_not_take_turns(self):
        r = node(SETUP + """const s = start(pitch([40, 90, 987, 490]), 70), q = [one(s.g, s.P, 70, 1, 0.04, 0.5, 'k'), one(s.g, s.P, 70, 1, 0.3, 0.2, 'a'), one(s.g, s.P, 70, 1, 0.3, 0.8, 'b')]; let who = null, turns = 0; for (let i = 0; i < 60; i++) { s.g.time += DT; s.b.x = 533; s.b.y = 335 + (i % 10 < 5 ? 12 : -12); s.b.vx = s.b.vy = 0; const d = q.map(a => far(a, s.b)); s.t.step(DT, q, s.b, []); q.forEach(a => a.update(DT)); const w = d[1] - far(q[1], s.b) > d[2] - far(q[2], s.b) ? 1 : 2; if (i > 20) { if (who !== null && w !== who) turns++; who = w; } } out.turns = turns;""")
        self.assertEqual(r['turns'], 0)

    def test_the_ball_comes_back_from_the_lines_and_not_from_the_goal(self):
        r = node(SETUP + """const go = (y, vx, vy) => { const { t, b } = start(pitch([60, 60, 1160, 600]), 90); Object.assign(b, { x: 640, y, vx, vy, r: 12 }); let v = 0, in_ = true, jump = 0; for (let i = 0; i < 240 && !v; i++) { const w = b.y; v = t.roll(DT, b); jump = Math.max(jump, Math.abs(b.y - w) - Math.abs(vy) * DT); in_ = in_ && b.y > 60 && b.y < 660 && (v !== 0 || b.x > 40 && b.x < 1240); } return [v, in_, jump < 18]; }; out.right = go(360, 1500, 0); out.left = go(360, -1500, 0); out.wide = go(120, 1500, 0); out.side = go(360, 0, 1500); out.slant = go(330, 1200, 200);""")
        self.assertEqual(r, {'right': [1, True, True], 'left': [-1, True, True], 'wide': [0, True, True], 'side': [0, True, True], 'slant': [1, True, True]})

    def test_what_is_wrong_is_said_at_once(self):
        r = node(SETUP + """const { g, P, t, b } = start(pitch([60, 60, 1160, 600]), 90), men = () => side(g, P, 90, 1), bad = f => { try { f(); return ''; } catch (e) { return e.message; } }, flat = A(g, 'x', { x: 1, y: 1, tall: 90 });
          out.e = [() => S.team(g, { goal: 200 }), () => S.team(g, { pitch: P }), () => S.team(g, { pitch: P, goal: 9, speed: 1 }), () => S.team(g, { pitch: P, goal: 9, dir: 0 }), () => S.team(g, { pitch: P, goal: 9, keeper: 2 }), () => t.step(DT, [flat], b, []), () => t.step(DT, men(), { x: 1 }, []), () => t.step(DT, men(), b), () => t.step(DT, men(), b, [], flat), () => t.kick(flat, b), () => t.kickoff(men(), b)].map(bad);""")
        self.assertTrue(all(e.startswith('Studio.team: ') for e in r['e']), r)

    def test_the_kit_the_guard_and_the_prompt_have_it(self):
        self.assertIn('team: window.StudioPhysics.team', (ROOT / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8'))
        self.assertIn('team', ALLOWED_HANDLES)
        self.assertIn('FOOTBALL SEEN FROM ABOVE', PR.SYSTEM)


if __name__ == '__main__':
    unittest.main()
