"""Studio.foes (omni_prod/game_free/physics.js): opponents that come near, strike in turns and step back. The real physics.js in node with real actors, stepped at the kit's 60 Hz (the harness of
tests/test_game_actor.py). Mutations: tests/negative_controls/game_foes.json."""
from __future__ import annotations

import unittest

from omni_prod.game_free import prompt as PR
from omni_prod.game_free.guard import check_code
from tests.test_game_actor import node

# n opponents from the right, the hero stands at 400; per step who strikes, where each one is, and every blow that reached him. A random number of the test's own, the same in every run
FIGHT = """function fight(n, opt, secs, hook) { const g = world(Object.assign({ block: [8, 8, false, null] }, M)); let r = opt.seed || 7; delete opt.seed; g.rand = () => (r = (r * 16807) % 2147483647) / 2147483647;
  const p = A(g, 'hero', { x: 400, y: 500, tall: 200 }), list = []; for (let i = 0; i < n; i++) list.push(A(g, 'foe', { x: opt.around && i % 2 ? 60 - 40 * i : 900 + 80 * i, y: 500, face: -1, tall: 200, left: 0, right: 1280 })); delete opt.around;
  const gang = window.StudioPhysics.foes(g, opt), log = { most: 0, by: list.map(() => 0), hits: 0, misses: 0, hero: () => p.x, moves: [], xs: [], tells: [] }; let began = list.map(() => 0);
  for (let i = 0; i < secs * 60; i++) { g.time += DT; if (hook) hook(i, p, list, g); gang.step(DT, list, p); let now = 0; p.update(DT);
    list.forEach((f, k) => { const ev = f.update(DT); if (f.state === 'strike') now++; if (ev.began) { log.by[k]++; began[k] = g.time; } if (ev.contact) { log.tells.push(g.time - began[k]); f.hits(p) ? log.hits++ : log.misses++; } });
    log.most = Math.max(log.most, now); log.xs.push(list.map(f => f.x)); log.moves.push(list.map(f => f.state)); } return log; } """


class TheyFightInTurns(unittest.TestCase):
    def test_one_at_a_time_strikes_and_each_gets_his_turn(self):
        r = node(FIGHT + 'const l = fight(3, { around: true }, 30); out.most = l.most; out.by = l.by; out.hits = l.hits; out.misses = l.misses;')
        self.assertEqual((r['most'], r['misses']), (1, 0))
        self.assertGreaterEqual(min(r['by']), 3, r)
        self.assertLessEqual(max(r['by']) - min(r['by']), 1, r)

    def test_two_at_once_come_from_his_two_sides(self):
        r = node(FIGHT + """for (const around of [true, false]) { const l = fight(4, { turns: 2, rest: 0.1, around }, 30); out[around] = l.most; if (around) out.inside = l.moves.filter((m, i) => { const at = l.xs[i].filter((x, k) => m[k] === 'strike'); return at.length === 2 && Math.abs(at[0] - at[1]) < 100; }).length; }""")
        self.assertEqual(r, {'true': 2, 'inside': 0, 'false': 1})

    def test_a_player_who_never_stops_pressing_does_not_freeze_a_guarding_opponent(self):
        """The review of 2026-12-25: the chance was asked once for a whole chain of strikes, and one who guarded stood still for ever."""
        r = node(FIGHT + """out.least = 99; out.held = 0; for (let seed = 1; seed <= 12; seed++) for (const every of [8, 12, 25]) { const l = fight(1, { seed }, 30, (i, p) => { if (i % every === 0) p.act('punch'); }); out.least = Math.min(out.least, l.by[0]); let run = 0;
          l.moves.forEach(m => { run = m[0] === 'block' ? run + 1 : 0; out.held = Math.max(out.held, run); }); }""")
        self.assertGreaterEqual(r['least'], 5, r)
        self.assertLess(r['held'], 60 * 5, r)

    def test_a_role_with_no_guard_motion_does_not_stand_still_instead(self):
        r = node(FIGHT.replace('block: [8, 8, false, null]', '') + "const l = fight(1, { rest: 100, hold: 0.6, guard: 1 }, 10, (i, p) => { if (i > 200 && i % 60 === 0) p.act('punch'); }); out.guarded = l.moves.some(m => m[0] === 'block');")
        self.assertEqual(r, {'guarded': False})

    # the player taps every `every` steps and walks on without a stop; every blow that reaches throws the other one back, as the prompt says
    MASH = FIGHT + """function mash(every, secs, opt, foe, wall) { const g = world(Object.assign({}, M, foe)); let r = opt.seed || 7; delete opt.seed; g.rand = () => (r = (r * 16807) % 2147483647) / 2147483647;
      const o = { left: 40, right: wall || 920, tall: 150 }, p = A(g, 'hero', Object.assign({ x: 300, y: 0 }, o)), f = A(g, 'foe', Object.assign({ x: 640, y: 0, face: -1 }, o)), gang = window.StudioPhysics.foes(g, opt), l = { player: 0, foe: 0, began: 0, near: 999, block: 0, missed: 0 };
      for (let i = 0; i < secs * 60; i++) { g.time += DT; p.lookAt(f.x); p.go(1); if (i % every === 0) p.act('punch'); gang.step(DT, [f], p); l.near = Math.min(l.near, Math.abs(p.x - f.x)); let ev = p.update(DT); if (ev.contact && p.hits(f) && f.hurt({ dir: p.face, push: 300 })) l.player++;
        ev = f.update(DT); if (ev.began) l.began++; if (ev.contact) { if (!f.hits(p)) l.missed++; else if (p.hurt({ dir: f.face, push: 300 })) l.foe++; } if (f.state === 'block') l.block++; } return l; } """

    def test_who_only_walks_on_and_presses_is_struck_back(self):
        """The review of 2026-12-25: every blow took his turn from him, and the plainest play won untouched."""
        r = node(self.MASH + "out.r = []; for (const every of [10, 12, 20, 30, 45]) for (let seed = 1; seed <= 4; seed++) { const l = mash(every, 30, { seed }); out.r.push([l.foe, l.missed, l.near > 20]); } out.never = mash(30, 30, { answer: 0 }).foe;")
        for foe, missed, apart in r['r']:
            self.assertGreaterEqual(foe, 6, r)
            self.assertLessEqual(missed, 2, r)
            self.assertTrue(apart, r)
        self.assertLessEqual(r['never'], 1, r)

    def test_a_blow_does_not_stop_the_strike_that_answers_and_a_fall_does(self):
        r = node("""const g = world(M), a = A(g, 'foe', { x: 0, y: 0 }); const run = p => { a.place(0, 0); a.hurt({ push: 300 }); step(g, a); out.took = a.act('punch', { windup: 0.4, firm: true }); let c = 0, x = a.x; for (let i = 0; i < 60; i++) { if (i === 10) out.felt = a.hurt(Object.assign({ push: 300 }, p)); if (step(g, a).contact) c++; if (i === 10) out.state = a.state; } return [c, out.took, out.felt, out.state, Math.abs(a.x - x) < 1]; };
          out.plain = run({}); out.down = run({ down: true }).slice(0, 4); a.place(0, 0); a.hurt({}); out.waits = a.act('punch');""")
        self.assertEqual((r['plain'], r['down'], r['waits']), ([1, True, True, 'strike', True], [0, True, True, 'down'], False))

    def test_nobody_stands_inside_the_one_he_fights_and_a_jump_goes_over(self):
        r = node("""const g = world(M); g.rand = () => 0.5; const o = { y: 0, tall: 100, left: 0, right: 500 }, p = A(g, 'hero', Object.assign({ x: 100 }, o)), f = A(g, 'foe', Object.assign({ x: 300, face: -1 }, o)), gang = window.StudioPhysics.foes(g, { rest: 100, hold: 0 }); let near = 999;
          const go = (n, jump) => { for (let i = 0; i < n; i++) { g.time += DT; p.go(1); if (jump && i === 0) p.jump(); gang.step(DT, [f], p); p.update(DT); f.update(DT); if (!p.lift) near = Math.min(near, Math.abs(p.x - f.x)); } }; go(400); out.wall = [Math.round(f.x), Math.round(p.x)]; out.near = near > 20;
          f.place(300, 0); p.place(240, 0); go(50, true); out.over = p.x > f.x; f.hurt({ down: true }); p.place(f.x - 40, 0); go(30); out.fallen = p.x > f.x;""")
        self.assertAlmostEqual(r['wall'][0], 500, delta=4)
        self.assertAlmostEqual(r['wall'][1], 470, delta=4)
        self.assertEqual((r['near'], r['over'], r['fallen']), (True, True, True))

    def test_nobody_strikes_from_where_he_is_not_seen(self):
        r = node("""const g = world(M); g.rand = () => 0.5; const p = A(g, 'hero', { x: 760, y: 0, tall: 220, left: 40, right: 760 }), f = A(g, 'foe', { x: 900, y: 0, face: -1, tall: 220, left: 40, right: 760 }), gang = window.StudioPhysics.foes(g, {}); out.outside = 0; out.hits = 0;
          for (let i = 0; i < 1200; i++) { g.time += DT; gang.step(DT, [f], p); p.update(DT); const ev = f.update(DT); if (ev.began && f.x > 760) out.outside++; if (ev.contact && f.hits(p)) out.hits++; }""")
        self.assertEqual(r['outside'], 0)
        self.assertGreater(r['hits'], 3)

    def test_an_enemy_with_no_guard_motion_shows_none(self):
        """An enemy with walk, attack and hit only: the kit answers null for his guard, and a guard nobody sees is an opponent who stands still. One whose video was refused is the same."""
        own = "{ idle: undefined, 'strike-a': undefined, 'strike-b': undefined, attack: [16, 10, false, 5] }"
        r = node(self.MASH + "out.enemy = mash(40, 20, { guard: 1 }, " + own + ").block; out.guards = mash(40, 20, { guard: 1 }, { block: [8, 8, false, null] }).block > 0;")
        self.assertEqual(r, {'enemy': 0, 'guards': True})

    def test_who_is_down_is_not_come_for_and_a_far_strike_is_not_guarded(self):
        r = node(FIGHT + """const l = fight(2, {}, 12, (i, p) => { p.hurt({ down: true, push: 0 }); }); out.struck = l.by[0] + l.by[1]; const m = fight(1, { guard: 1, rest: 100, hold: 2 }, 8, (i, p) => { if (i % 30 === 0) p.act('punch'); }); out.far = m.moves.slice(300).some(s => s[0] === 'block');""")
        self.assertEqual(r, {'struck': 0, 'far': False})

    # a gang on one side of a player who walks on and taps, as in a street fight
    GANG = """function gang(n, opt, secs, both) { let r = 7; const g = world(M); g.rand = () => (r = (r * 16807) % 2147483647) / 2147483647; const o = { y: 0, left: 40, right: 2000, tall: 150 }, p = A(g, 'hero', Object.assign({ x: 300 }, o)), q = Array.from({ length: n }, (_, i) => A(g, 'foe', Object.assign({ x: both ? 230 + 140 * i : 600 + 90 * i, face: -1 }, o))), t = window.StudioPhysics.foes(g, opt); const l = { most: 0, side: 0, foe: 0 };
      for (let i = 0; i < secs * 60; i++) { g.time += DT; p.lookAt(q[0].x); p.go(both ? 0 : 1); if (i % 16 === 0) p.act('punch'); t.step(DT, q, p); if (p.update(DT).contact) q.forEach(f => { if (both || p.hits(f)) f.hurt({ dir: p.face, push: both ? 0 : 120 }); });
        q.forEach(f => { if (f.update(DT).contact && f.hits(p)) l.foe++; }); const on = q.filter(f => f.state === 'strike'); l.most = Math.max(l.most, on.length); if (on.length > 1 && on.every(f => (f.x >= p.x) === (on[0].x >= p.x))) l.side++; } return l; } """

    def test_the_answer_keeps_the_turns_and_the_sides(self):
        """The fourth review of 2026-12-25: with two turns the answer put two strikers on one side, one inside the other."""
        r = node(self.GANG + "out.one = gang(3, { turns: 1 }, 60); out.two = gang(3, { turns: 2 }, 60); out.both = gang(2, { turns: 1 }, 60, true);")
        self.assertEqual((r['one']['most'], r['one']['side'], r['two']['side'], r['both']['most']), (1, 0, 0, 1), r)
        self.assertGreater(r['one']['foe'], 5, r)

    def test_a_knockout_ends_the_strike_that_answers_and_after_it_landed_a_blow_does_too(self):
        r = node("""const g = world(M), a = A(g, 'foe', { x: 0, y: 0 }); a.act('punch', { firm: true }); step(g, a); a.hurt({ out: true }); let c = 0; for (let i = 0; i < 60; i++) if (step(g, a).contact) c++; out.out = [a.down, c];
          a.place(0, 0); a.act('punch', { firm: true }); let done = false; for (let i = 0; i < 60 && !done; i++) done = !!step(g, a).contact; a.hurt({}); out.after = a.state;""")
        self.assertEqual(r, {'out': [True, 0], 'after': 'hurt'})

    def test_nobody_answers_one_who_is_down_and_who_is_too_far_comes_nearer(self):
        r = node("""const go = down => { const g = world(M); g.rand = () => 0.5; const o = { y: 0, tall: 150, left: 0, right: 2000 }, p = A(g, 'hero', Object.assign({ x: 300 }, o)), f = A(g, 'foe', Object.assign({ x: 500, face: -1 }, o)), t = window.StudioPhysics.foes(g, { rest: 100 }); let s = 0; t.step(0, [], p);
            for (let i = 0; i < 240; i++) { g.time += DT; if (down) p.hurt({ down: true, push: 0 }); if (i < 80 && i % 20 === 0) f.hurt({ push: 0 }); t.step(DT, [f], p); p.update(DT); if (f.update(DT).began) s++; } return s; }; out.down = go(true); out.far = go(false) > 0;""")
        self.assertEqual(r, {'down': 0, 'far': True})

    def test_who_is_pushed_aside_keeps_his_limits_and_is_not_moved_in_one_leap(self):
        r = node("""const g = world(M); g.rand = () => 0.5; const p = A(g, 'hero', { x: 100, y: 0, tall: 200, left: 90, right: 900 }), f = A(g, 'foe', { x: 100, y: 0, face: -1, tall: 200, left: 100, right: 105 }), t = window.StudioPhysics.foes(g, { rest: 100, hold: 0.3 }); let leap = 0, low = 999, high = 0;
          for (let i = 0; i < 60; i++) { g.time += DT; const x = [p.x, f.x]; t.step(DT, [f], p); leap = Math.max(leap, Math.abs(p.x - x[0]), Math.abs(f.x - x[1])); p.update(DT); f.update(DT); low = Math.min(low, p.x); high = Math.max(high, f.x); } out.r = [leap <= 15.01, low >= 90, high <= 105]; p.place(400, 0); const h = A(g, 'foe', { x: 401, y: 0, face: -1, tall: 200 }); leap = 0; for (let i = 0; i < 30; i++) { g.time += DT; const x = h.x; t.step(DT, [h], p); leap = Math.max(leap, Math.abs(h.x - x)); p.update(DT); h.update(DT); } out.r.push(leap <= 15.01, h.x - p.x >= 59);""")
        self.assertEqual(r['r'], [True] * 5)

    def test_who_walks_against_an_opponent_at_the_wall_stands(self):
        r = node("""const g = world(M); g.rand = () => 0.5; const o = { y: 0, tall: 100, left: 0, right: 500 }, p = A(g, 'hero', Object.assign({ x: 400 }, o)), f = A(g, 'foe', Object.assign({ x: 480, face: -1 }, o)), t = window.StudioPhysics.foes(g, { rest: 100, hold: 0.3 }); let walked = 0; for (let i = 0; i < 180; i++) { g.time += DT; p.go(1); t.step(DT, [f], p); p.update(DT); f.update(DT); if (i > 90 && p.state === 'walk') walked++; } out.walked = walked; for (let i = 0; i < 30; i++) { g.time += DT; p.go(-1); t.step(DT, [f], p); p.update(DT); f.update(DT); } out.free = p.x < 440;""")
        self.assertEqual(r, {'walked': 0, 'free': True})

    def test_the_answer_waits_for_who_gets_up(self):
        r = node("""const g = world(M); g.rand = () => 0.5; const o = { y: 0, tall: 150, left: 0, right: 2000 }, p = A(g, 'hero', Object.assign({ x: 300 }, o)), f = A(g, 'foe', Object.assign({ x: 400, face: -1 }, o)), t = window.StudioPhysics.foes(g, { rest: 4 }); let up = null, s = null; t.step(0, [f], p);
          for (let i = 0; i < 400 && s === null; i++) { g.time += DT; if (i < 60 && i % 20 === 0) f.hurt({ push: 0 }); if (i === 45) p.hurt({ down: true, push: 0 }); if (i > 50 && up === null && !p.down) up = i; t.step(DT, [f], p); p.update(DT); if (f.update(DT).began && up !== null) s = i - up; } out.soon = s !== null && s < 60;""")
        self.assertTrue(r['soon'])

    def test_the_wall_is_forgotten_and_who_strikes_holds_his_ground(self):
        r = node("""const g = world(M); g.rand = () => 0.5; const o = { y: 0, tall: 100, left: 0, right: 900 }, p = A(g, 'hero', Object.assign({ x: 440 }, o)), f = A(g, 'foe', Object.assign({ x: 480, face: -1, right: 480 }, o, { right: 480 })), t = window.StudioPhysics.foes(g, { rest: 100, hold: 0.3 }); for (let i = 0; i < 60; i++) { g.time += DT; p.go(1); t.step(DT, [f], p); p.update(DT); f.update(DT); } const x = p.x; for (let i = 0; i < 30; i++) { g.time += DT; p.go(1); p.update(DT); } out.on = p.x > x + 40;
          const q = A(g, 'hero', Object.assign({ x: 300 }, o)), h = A(g, 'foe', Object.assign({ x: 340, face: -1 }, o)), u = window.StudioPhysics.foes(g, { rest: 100, hold: 0.3 }); u.step(0, [h], q); h.act('kick', { windup: 1 }); const at = h.x; let walked = 0; for (let i = 0; i < 50; i++) { g.time += DT; q.go(1); u.step(DT, [h], q); q.update(DT); h.update(DT); if (i > 20 && q.state === 'walk') walked++; } out.stands = h.x === at; out.apart = h.x - q.x >= 25; out.walked = walked;""")
        self.assertEqual(r, {'on': True, 'stands': True, 'apart': True, 'walked': 0})

    def test_he_uses_every_strike_he_was_given_and_looks_at_the_player(self):
        r = node(FIGHT.replace("if (ev.began) { ", "if (ev.began) { (log.words = log.words || {})[ev.began] = 1; if (f.face !== (p.x > f.x ? 1 : -1)) log.away = true; ") + "const l = fight(2, { words: ['punch', 'kick', 'special'], around: true }, 40); out.words = Object.keys(l.words).sort(); out.away = !!l.away;")
        self.assertEqual(r, {'words': ['kick', 'punch', 'special'], 'away': False})

    def test_who_waits_too_near_steps_away(self):
        r = node(FIGHT + "const l = fight(1, { rest: 100 }, 6, (i, p, list) => { if (i === 1) list[0].place(420, 500, -1); }); out.off = Math.round(l.xs[l.xs.length - 1][0] - 400);")
        self.assertGreater(r['off'], 180)

    def test_the_player_sees_a_strike_coming(self):
        r = node(FIGHT + 'const l = fight(1, { windup: 0.5 }, 12); out.n = l.tells.length; out.least = Math.min(...l.tells);')
        self.assertGreater(r['n'], 3)
        self.assertGreater(r['least'], 0.45)

    def test_after_a_strike_he_steps_back_out_of_reach(self):
        r = node(FIGHT + "const l = fight(1, {}, 12); const e = l.moves.findIndex((m, i) => i && l.moves[i - 1][0] === 'strike' && m[0] !== 'strike'); out.at = l.xs[e][0] - 400; out.later = l.xs[e + 30][0] - 400;")
        self.assertLess(r['at'], 130)
        self.assertGreater(r['later'], r['at'] + 50)

    def test_who_waits_stands_apart_and_out_of_reach(self):
        r = node(FIGHT + "const l = fight(3, { rest: 100 }, 8); out.off = l.xs[l.xs.length - 1].map(x => Math.round(x - 400)).sort((a, b) => a - b); out.still = l.moves.slice(-60).every(m => m.every(s => s === 'idle'));")
        self.assertGreater(r['off'][0], 150)
        self.assertGreater(min(b - a for a, b in zip(r['off'], r['off'][1:])), 40, r)
        self.assertTrue(r['still'])                                     # and they do not shuffle on the spot

    def test_nobody_strikes_or_stands_over_one_who_is_on_the_ground(self):
        r = node(FIGHT + "const l = fight(2, { rest: 0.1 }, 12, (i, p) => { if (i === 200) p.hurt({ out: true }); }); out.after = l.moves.slice(260).some(m => m.includes('strike')); out.before = l.moves.slice(0, 200).some(m => m.includes('strike')); out.near = Math.min(...l.xs.slice(400).flat().map(x => Math.abs(x - l.hero())));")
        self.assertEqual((r['after'], r['before']), (False, True))
        self.assertGreater(r['near'], 150)                              # nor do they stand over him

    def test_who_is_hit_loses_his_turn_and_the_next_one_comes(self):
        r = node(FIGHT + "const l = fight(2, { rest: 0.2 }, 20, (i, p, list) => { if (list[0].state === 'strike') list[0].hurt({ dir: 1, down: true }); }); out.by = l.by; out.hits = l.hits;")
        self.assertGreaterEqual(r['by'][1], 3, r)

    def test_who_cannot_reach_him_gives_the_turn_up(self):
        r = node(FIGHT + "const l = fight(2, { rest: 0.2 }, 20, (i, p, list) => { list[0].limits.left = 850; }); out.by = l.by;")
        self.assertEqual(r['by'][0], 0)
        self.assertGreaterEqual(r['by'][1], 2, r)

    def test_a_guard_is_raised_against_a_strike_by_its_chance(self):
        body = FIGHT + "const l = fight(1, { rest: 100, hold: 0.6, guard: GUARD }, 10, (i, p) => { if (i > 200 && i % 60 === 0) p.act('punch'); }); out.guarded = l.moves.some(m => m[0] === 'block'); out.end = l.moves[l.moves.length - 5][0];"
        self.assertEqual(node(body.replace('GUARD', '1')), {'guarded': True, 'end': 'idle'})
        self.assertFalse(node(body.replace('GUARD', '0'))['guarded'])

    def test_the_same_seed_is_the_same_fight(self):
        r = node(FIGHT + 'const f = seed => JSON.stringify(fight(3, { seed }, 15).xs); out.same = f(5) === f(5); out.other = f(5) === f(6);')
        self.assertEqual(r, {'same': True, 'other': False})

    def test_a_wrong_option_or_call_is_an_error_at_once(self):
        r = node("""const g = world(M), F = window.StudioPhysics.foes, p = A(g, 'hero', { x: 0, y: 0, tall: 100 }); g.rand = () => 0.5; out.threw = [() => F(g, { speed: 1 }), () => F(g, { turns: 0 }), () => F(g, { rest: -1 }), () => F(g, { words: [] }), () => F(g, { words: ['block'] }), () => F(g, { turns: 1.5 }), () => F(g, { hold: Infinity }), () => F(g).step(undefined, [], p), () => F({}),
          () => F(g).step(DT, p, p), () => F(g).step(DT, [{}], p), () => F(g).step(DT, [], {})].map(f => { try { f(); return false; } catch (e) { return /^Studio.foes: /.test(e.message); } });""")
        self.assertEqual(r['threw'], [True] * 12)


class TheModelIsTold(unittest.TestCase):
    def test_the_prompt_teaches_it_and_the_checker_allows_it(self):
        self.assertIn('Studio.foes(g, {turns: 1})', PR.API)
        self.assertEqual(check_code("Studio.game({ init: function (g) { g.state.gang = Studio.foes(g, {turns: 1}); } });"), [])


if __name__ == '__main__':
    unittest.main()
