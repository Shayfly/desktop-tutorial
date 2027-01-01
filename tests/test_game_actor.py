"""Studio.actor (omni_prod/game_free/physics.js): one character's movement and the motions Google drew for it, kept together. The real physics.js runs in node, stepped at the kit's 60 Hz; `g` here
answers the two questions the actor asks of the kit (which motion a role has, what its name is for g.drawSprite) from a table of motions like the one a build writes. The same actor against the REAL kit,
in a page of build_page with real strips: tests/test_game_free_motion_browser.py. Mutations: tests/negative_controls/game_actor.json."""
from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

from omni_prod import game_studio_art as GA
from omni_prod.game_free import prompt as PR
from omni_prod.game_free.guard import check_code

ROOT = Path(__file__).resolve().parents[1]
# as long as Google's clips are: a punch whose fist arrives 0.9 s into the clip
MOTIONS = {'idle': [16, 8, True, None], 'walk': [12, 12, True, None], 'strike-a': [16, 10, False, 9], 'strike-b': [16, 10, False, 12], 'hit': [8, 8, False, None], 'fall': [16, 8, False, None]}
HARNESS = r"""
global.window = { __art: {} }; require(process.argv[1]); const A = window.StudioPhysics.actor, DT = 1 / 60, out = {};
const KIT = %s;          // MOTION_STATES of studio.js itself, plus what a test says a later kit knows
function world(motions) { const g = { time: 0, drawn: null,
  motionInfo(role, s) { const d = motions && (motions[s] || motions.idle); if (!d) return null; return { frames: d[0], fps: d[1], seconds: d[0] / d[1], loop: d[2], hitAt: d[3] == null ? null : d[3] / d[1], own: !!motions[s] }; },
  poseRole(role, s) { if (KIT.indexOf(s) < 0) throw new Error('g.poseRole: ' + s); return role + '@' + s; },
  drawSprite(c, role, x, y, h, o) { g.drawn = { role, x, y, h, o }; return true; } }; return g; }
// one step, as the kit does it: the clock first, then the game's update
function step(g, a, before) { g.time += DT; if (before) before(a); return a.update(DT); }
function frame(g, a, m) { const s = a.pose(), d = m[s.state]; return s.since === undefined ? null : Math.min(d[0] - 1, Math.floor((g.time - s.since) * d[1])); }
const M = %s; %s
console.log(JSON.stringify(out));
"""


def kit_states() -> list:
    line = re.search(r'MOTION_STATES = \{([^}]*)\}', (ROOT / 'omni_prod/game_free/studio.js').read_text(encoding='utf-8')).group(1)
    return [x.split(':')[0].strip().strip("'") for x in line.split(',')]


def node(body: str, motions: dict | None = None, later: tuple = ()) -> dict:
    r = subprocess.run(['node', '-e', HARNESS % (json.dumps(kit_states() + list(later)), json.dumps(MOTIONS if motions is None else motions), body), str(ROOT / 'omni_prod/game_free/physics.js')], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr[-1500:])
    return json.loads(r.stdout)


class TheMotionIsWhatHeReallyDoes(unittest.TestCase):
    def test_who_covers_ground_walks_and_who_stands_stands(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 100, y: 0 }); step(g, a); out.first = a.pose().state;
          for (let i = 0; i < 20; i++) { const x = a.x; step(g, a, b => b.go(1)); if (a.x - x > 0.25 && a.pose().state !== 'walk') out.slid = i; } out.x = a.x; out.face = a.face;
          for (let i = 0; i < 40; i++) step(g, a); out.stopped = a.pose().state; for (let i = 0; i < 5; i++) step(g, a, b => b.go(-1)); out.back = a.face;""")
        self.assertEqual((r['first'], r['stopped'], r['face'], r['back']), ('idle', 'idle', 1, -1))
        self.assertGreater(r['x'], 130)
        self.assertNotIn('slid', r)

    def test_who_is_stopped_by_an_edge_does_not_walk_on_the_spot(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 100, y: 0, right: 120 }); for (let i = 0; i < 60; i++) step(g, a, b => b.go(1)); out.x = a.x; out.state = a.state;""")
        self.assertEqual(r, {'x': 120, 'state': 'idle'})

    def test_he_runs_only_when_he_is_fast_and_a_role_with_no_run_video_walks(self):
        body = """const g = world(M), a = A(g, 'hero', { x: 0, y: 0, walk: 190, run: 330 }); const go = (n, run) => { for (let i = 0; i < n; i++) step(g, a, b => b.go(1, 0, run)); return a.state + ' ' + a.pose().state; };
          out.walk = go(30, false); out.run = go(30, true); out.again = go(30, false);"""
        self.assertEqual(node(body, {**MOTIONS, 'run': [12, 12, True, None]}, later=('run',)), {'walk': 'walk walk', 'run': 'run run', 'again': 'walk walk'})
        self.assertEqual(node(body)['run'], 'run walk')

    def test_a_character_the_game_moves_by_itself_walks_by_the_ground_he_covered(self):
        r = node("""const g = world(M), a = A(g, 'mate', { x: 0, y: 0 }); for (let i = 0; i < 10; i++) step(g, a, b => { b.x += 2; b.y += 1; }); out.moving = a.state; out.x = a.x;
          for (let i = 0; i < 10; i++) step(g, a); out.still = a.state; step(g, a, b => { b.x = 900; }); out.put = a.state;""")
        self.assertEqual(r, {'moving': 'walk', 'x': 20, 'still': 'idle', 'put': 'idle'})

    def test_two_who_face_each_other_keep_facing_when_one_steps_back(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 100, y: 0 }); out.faces = []; for (let i = 0; i < 20; i++) { step(g, a, b => { b.lookAt(300); b.go(-1); }); out.faces.push(a.face); } out.x = a.x; out.state = a.state;""")
        self.assertEqual(set(r['faces']), {1})
        self.assertLess(r['x'], 70)
        self.assertEqual(r['state'], 'walk')

    def test_a_loop_has_no_since_so_it_never_starts_again_in_the_middle(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0, id: 3 }); step(g, a, b => b.go(1)); a.draw({}, 120); out.o = Object.keys(g.drawn.o).sort(); out.role = g.drawn.role; out.h = g.drawn.h;""")
        self.assertEqual(r, {'o': ['face', 'id'], 'role': 'hero@walk', 'h': 120})


class AStrikeLandsWhenTheArmIsThere(unittest.TestCase):
    PRESS = """const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); step(g, a); const t0 = g.time; out.took = a.act('%s'%s); out.log = [];
      for (let i = 0; i < 130; i++) { const ev = i ? step(g, a) : a.update(DT); if (ev.began || ev.contact || ev.ended) out.log.push([ev.began, ev.contact, ev.ended, +(g.time - t0).toFixed(3), frame(g, a, M), a.pose().state]); }"""

    def test_a_press_is_answered_at_once_and_contact_is_said_once_on_googles_frame_of_contact(self):
        for word, state, hit in (('punch', 'strike-a', 9), ('kick', 'strike-b', 12)):
            with self.subTest(word=word):
                log = node(self.PRESS % (word, ''))['log']
                self.assertEqual([x[:3] for x in log], [[word, None, None], [None, word, None], [None, None, word]])
                began, contact, ended = log
                self.assertEqual((began[3], began[5]), (0, state))
                self.assertGreaterEqual(began[4], hit - 2)                       # the clip is entered shortly before the contact, not at its first frame 0.9 s away
                self.assertLess(began[4], hit)
                self.assertEqual((contact[4], contact[5]), (hit, state))         # the drawn frame of this very step is the frame of the hit
                self.assertAlmostEqual(contact[3], 0.16, delta=0.02)
                self.assertAlmostEqual(ended[3], 0.42, delta=0.02)
                self.assertEqual(ended[5], 'idle')

    def test_an_opponent_may_be_given_a_longer_windup_even_than_the_clips_own(self):
        slow = node(self.PRESS % ('punch', ', { windup: 0.5 }'))['log']
        self.assertAlmostEqual(slow[1][3], 0.5, delta=0.02)
        self.assertEqual(slow[1][4], 9)
        held = node(self.PRESS % ('punch', ', { windup: 1.5 }'))['log']               # the fist arrives 0.9 s into the clip: its first frame is held for 0.6 s, never a frame before it
        self.assertAlmostEqual(held[1][3], 1.5, delta=0.02)
        self.assertEqual((held[0][4], held[1][4]), (0, 9))

    def test_a_character_with_no_video_of_the_strike_still_lands_it(self):
        for motions, state in (({'idle': MOTIONS['idle']}, 'idle'), ({}, 'action'), ({'idle': MOTIONS['idle'], 'attack': [16, 10, False, None]}, 'attack')):
            with self.subTest(state=state):
                r = node("""const g = world(Object.keys(M).length ? M : null), a = A(g, 'rat', { x: 0, y: 0 }); a.act('punch'); out.state = a.pose().state; let n = 0; for (let i = 0; i < 60; i++) if (step(g, a).contact) { n += 1; out.at = g.time; } out.n = n;
                  out.free = !a.busy; a.draw({}, 1);""", motions)
                self.assertEqual((r['n'], r['free'], r['state']), (1, True, state))
                self.assertAlmostEqual(r['at'], 0.16, delta=0.02)

    def test_a_press_a_little_too_early_is_kept_and_a_much_too_early_one_is_not(self):
        log = """const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); a.act('punch'); out.began = []; for (let i = 0; i < 90; i++) { const ev = step(g, a, b => { if (i === %d) out.took = b.act('kick'); }); if (ev.began) out.began.push(ev.began); }"""
        self.assertEqual(node(log % 8), {'began': ['punch', 'kick'], 'took': False})
        self.assertEqual(node((log % 1).replace("a.act('punch')", "a.act('punch', { windup: 0.6 })")), {'began': ['punch'], 'took': False})

    def test_he_slows_down_in_a_strike_and_keeps_running_when_the_game_says_so(self):
        body = """const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); for (let i = 0; i < 20; i++) step(g, a, b => b.go(1)); a.act('kick'%s); for (let i = 0; i < 8; i++) step(g, a, b => b.go(1)); out.v = a.vx; out.state = a.state;"""
        self.assertLess(node(body % '')['v'], 60)
        self.assertEqual(node(body % ', { moving: 1 }'), {'v': 190, 'state': 'strike'})


class ABlowTaken(unittest.TestCase):
    def test_a_blow_stops_the_strike_and_what_had_not_landed_never_lands(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 300, y: 0 }); a.act('punch'); step(g, a); a.act('kick'); out.took = a.hurt({ dir: -1 }); out.state = a.pose().state; out.busy = a.busy; out.log = [];
          for (let i = 0; i < 60; i++) { const ev = step(g, a, b => b.go(1)); if (ev.began || ev.contact) out.log.push(ev); if (i === 20) out.x = a.x; } out.after = a.state;""")
        self.assertEqual((r['took'], r['state'], r['busy'], r['log'], r['after']), (True, 'hit', True, [], 'walk'))
        self.assertTrue(250 < r['x'] < 280, r)
        # a stun shorter than the time a press is kept (0.2 s): the press he made before the blow is gone too, he does not strike back out of his own hurt
        short = node("""const g = world(M), a = A(g, 'hero', { x: 300, y: 0 }); a.act('punch'); step(g, a); a.act('kick'); a.hurt({ stun: 0.05, push: 0 }); out.log = []; for (let i = 0; i < 60; i++) { const ev = step(g, a); if (ev.began || ev.contact) out.log.push(ev); } out.after = a.state;""")
        self.assertEqual(short, {'log': [], 'after': 'idle'})

    def test_he_falls_lies_gets_up_and_cannot_be_hit_meanwhile(self):
        body = """const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); a.hurt({ dir: 1, down: true%s }); out.seen = []; out.hits = 0; for (let i = 0; i < 400; i++) { step(g, a); if (i < 60 && a.hurt({})) out.hits += 1; const s = a.state + ' ' + a.pose().state; if (out.seen[out.seen.length - 1] !== s) out.seen.push(s); if (!a.down && !out.up) out.up = g.time; }
          out.act = a.act('punch');"""
        with_video = node(body % '', {**MOTIONS, 'get-up': [24, 8, False, None]}, later=('get-up',))
        self.assertEqual((with_video['seen'], with_video['hits'], with_video['act']), (['down fall', 'up get-up', 'idle idle'], 0, True))
        self.assertAlmostEqual(with_video['up'], 1.6 + 0.6 + 1.2, delta=0.05)
        self.assertEqual(node(body % '')['seen'], ['down fall', 'up idle', 'idle idle'])          # no video of getting up: he stands, he is not left on the ground
        out = node(body % ', out: true')
        self.assertEqual((out['seen'], out['act']), (['down fall'], False))

    def test_a_new_round_starts_from_nothing(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); a.hurt({ out: true }); step(g, a); a.place(500, 10, -1); const ev = step(g, a); out.a = [a.x, a.y, a.face, a.state, a.down, a.busy, ev.ended]; out.act = a.act('punch');""")
        self.assertEqual(r, {'a': [500, 10, -1, 'idle', False, False, None], 'act': True})


class WhatTheReviewFound(unittest.TestCase):
    """The separate review of 2026-12-25: what was wrong, and what no test would have noticed."""
    def test_who_is_pushed_back_is_not_shown_standing_while_he_still_moves(self):
        for blow in ("{ dir: 1, push: 900 }", "{ dir: 1, push: 300, stun: 0.1 }", "{ dir: -1, push: 600, stun: 0 }"):
            with self.subTest(blow=blow):
                r = node("const g = world(M), a = A(g, 'hero', { x: 500, y: 0 }); a.hurt(%s); out.slid = 0; for (let i = 0; i < 120; i++) { const x = a.x; step(g, a); if (Math.abs(a.x - x) > 0.05 && a.pose().state === 'idle') out.slid++; } out.x = a.x; out.free = !a.busy;" % blow)
                self.assertEqual((r['slid'], r['free']), (0, True))
                if 'push: 900' in blow:
                    self.assertAlmostEqual(r['x'], 500 + 900 ** 2 / 2400, delta=10)            # a push is seen to its end, not cut when the stun is over
                self.assertEqual(r['x'] > 500, 'dir: 1' in blow)                       # and he goes the way the blow pushes, whichever way he looks

    def test_a_push_stops_at_the_edge_and_so_does_a_walk_up_or_down(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 90, y: 50, right: 100, top: 40, bottom: 60 }); a.hurt({ dir: 1, push: 900 }); for (let i = 0; i < 90; i++) step(g, a); out.x = a.x;
          for (let i = 0; i < 60; i++) step(g, a, b => b.go(0, 1)); out.low = a.y; for (let i = 0; i < 60; i++) step(g, a, b => b.go(0, -1)); out.high = a.y;""")
        self.assertEqual(r, {'x': 100, 'low': 60, 'high': 40})

    def test_a_diagonal_is_not_faster_and_a_trembling_stick_moves_nobody(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); for (let i = 0; i < 30; i++) step(g, a, b => b.go(0.05, 0.05)); out.x = a.x; for (let i = 0; i < 60; i++) step(g, a, b => b.go(1, 1)); out.v = Math.round(Math.hypot(a.vx, a.vy));""")
        self.assertEqual(r, {'x': 0, 'v': 190})

    def test_between_a_walk_and_a_run_he_does_not_flicker(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0, walk: 200, run: 300 }); const at = v => { a.x += v * DT; step(g, a); return a.state; }; out.s = [240, 255, 240, 230, 220, 240].map(at);""")
        self.assertEqual(r['s'], ['walk', 'run', 'run', 'run', 'walk', 'walk'])

    def test_he_does_not_turn_in_the_middle_of_a_strike_and_a_strike_is_seen_over_a_held_word(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); a.act('punch', { follow: 0.8 }); for (let i = 0; i < 20; i++) step(g, a, b => { b.lookAt(-100); b.hold('block'); }); out.face = a.face; out.state = a.state; out.shown = a.pose().state;
          for (let i = 0; i < 30; i++) step(g, a); out.busy = a.busy; for (let i = 0; i < 12; i++) step(g, a); out.free = !a.busy;""")
        self.assertEqual(r, {'face': 1, 'state': 'strike', 'shown': 'strike-a', 'busy': True, 'free': True})          # free 0.8 s after it landed, not 0.26

    def test_after_a_strike_the_kit_is_given_another_track_so_no_old_clip_plays_on_under_his_walk(self):
        """The motions of #957 play a strike to its end when the game says idle or walk, by the track of the character's id: the actor's strike is over when it says so."""
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }), b = A(g, 'hero', { x: 9, y: 0 }); const id = z => { z.draw({}, 1); return g.drawn.o.id; }; out.two = id(a) !== id(b); const first = id(a); step(g, a); out.walks = id(a) === first; a.act('punch'); step(g, a); out.during = id(a) === first;
          for (let i = 0; i < 60; i++) step(g, a); out.after = id(a) !== first; const seen = new Set(); for (let n = 0; n < 40; n++) { a.act('punch'); for (let i = 0; i < 40; i++) step(g, a); seen.add(id(a)); } out.tracks = seen.size;""")
        self.assertEqual(r, {'two': True, 'walks': True, 'during': True, 'after': True, 'tracks': 8})

    def test_a_jump_rises_and_lands_on_the_ground_he_stood_on_and_he_may_strike_in_it(self):
        r = node("""const g = world(Object.assign({ jump: [8, 8, false, null] }, M)), a = A(g, 'hero', { x: 100, y: 300, top: 290 }); out.took = [a.jump(), a.jump()]; out.high = 0; out.n = 0; for (let i = 0; i < 90; i++) { step(g, a, b => b.go(1)); out.high = Math.max(out.high, a.lift); if (a.lift > 0) { out.n++; out.state = a.state; } if (i === 10) { a.draw({}, 1); out.drawn = g.drawn.y < 300 - 50; } }
          out.y = a.y; out.lift = a.lift; out.end = a.state; out.x = a.x > 200; a.jump(); step(g, a); a.act('kick'); out.kick = 0; for (let i = 0; i < 30; i++) { const ev = step(g, a); if (ev.contact && a.lift > 0) out.kick++; }""")
        self.assertAlmostEqual(r.pop('high'), 113, delta=4)
        self.assertAlmostEqual(r.pop('n'), 44, delta=2)
        self.assertEqual(r, {'took': [True, False], 'state': 'jump', 'drawn': True, 'y': 300, 'lift': 0, 'end': 'walk', 'x': True, 'kick': 1})

    def test_a_kick_in_a_ball_game_is_googles_kick(self):
        """Google is asked for the kick at the ball as strike-a in a ball game (game_motion.SPORT_STRIKES) and as strike-b in a fight."""
        from omni_prod import game_motion as GM
        self.assertIn('kicks the ball', GM.SPORT_STRIKES['strike-a'])
        self.assertIn('throws', GM.SPORT_STRIKES['strike-b'])
        r = node("""const g = world(M); for (const [n, o] of [['ball', { sport: true }], ['fight', {}]]) { out[n] = ['kick', 'throw'].map(w => { const a = A(g, 'hero', Object.assign({ x: 0, y: 0 }, o)); a.act(w); return a.pose().state; }); }""")
        self.assertEqual(r, {'ball': ['strike-a', 'strike-b'], 'fight': ['strike-b', 'strike-b']})

    def test_who_is_put_outside_walks_in_and_is_not_thrown_in(self):
        r = node("""const g = world(M), a = A(g, 'foe', { x: 900, y: 0, right: 760 }); step(g, a, b => b.go(1)); out.stays = a.x; step(g, a, b => b.go(-1)); out.first = a.x > 890; for (let i = 0; i < 120; i++) step(g, a, b => b.go(-1)); out.inside = a.x < 760; for (let i = 0; i < 200; i++) step(g, a, b => b.go(1)); out.edge = a.x;""")
        self.assertEqual(r, {'stays': 900, 'first': True, 'inside': True, 'edge': 760})

    def test_the_other_edges_and_a_push_leave_him_outside_too(self):
        r = node("""const g = world(M), at = (x, y, o) => A(g, 'foe', Object.assign({ x, y, left: 40, right: 760, top: 100, bottom: 400 }, o)); out.left = (a => (step(g, a, b => b.go(-1)), a.x))(at(-90, 200)); out.top = (a => (step(g, a, b => b.go(0, -1)), a.y))(at(200, 10));
          out.bottom = (a => (step(g, a, b => b.go(0, 1)), a.y))(at(200, 900)); const p = at(900, 200); p.hurt({ dir: 1, push: 300 }); for (let i = 0; i < 40; i++) step(g, p); out.out = p.x; const q = at(900, 200); q.hurt({ dir: -1, push: 300 }); step(g, q); out.in = q.x > 890 && q.x < 900;""")
        self.assertEqual(r, {'left': -90, 'top': 10, 'bottom': 900, 'out': 900, 'in': True})

    def test_a_new_round_in_the_middle_of_a_strike_does_not_play_it_on(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }), id = () => (a.draw(null, 100, {}, () => {}), g.drawn.o.id); a.act('punch'); for (let i = 0; i < 4; i++) step(g, a); const strike = id(); a.place(5, 0); step(g, a); out.other = id() !== strike; out.state = a.pose().state;""")
        self.assertEqual(r, {'other': True, 'state': 'idle'})

    def test_a_body_of_the_games_own_in_the_air_does_not_guard(self):
        r = node("""const g = world(Object.assign({ jump: [8, 8, false, null], block: [8, 8, false, null] }, M)), a = A(g, 'hero', { x: 0, y: 0 }); a.air = true; step(g, a, b => b.hold('block')); out.air = a.state; a.air = false; step(g, a, b => b.hold('block')); out.ground = a.state;""")
        self.assertEqual(r, {'air': 'jump', 'ground': 'block'})

    def test_nobody_crouches_in_the_air_and_a_jump_is_not_begun_in_a_strike_or_a_guard(self):
        r = node("""const g = world(Object.assign({ jump: [8, 8, false, null] }, M)), a = A(g, 'hero', { x: 0, y: 0 }); a.act('punch'); out.strike = a.jump(); for (let i = 0; i < 60; i++) step(g, a); a.hold('block'); out.guard = a.jump(); step(g, a); step(g, a); a.jump(); step(g, a, b => b.hold('crouch')); out.state = a.state; a.place(0, 0); out.lift = a.lift;""")
        self.assertEqual(r, {'strike': False, 'guard': False, 'state': 'jump', 'lift': 0})

    def test_a_body_of_the_games_own_that_lands_straight_down_does_not_walk(self):
        r = node("""const g = world(Object.assign({ jump: [8, 8, false, null] }, M)), a = A(g, 'hero', { x: 0, y: 100 }); const s = []; let y = 100, v = -500; step(g, a); for (let i = 0; i < 60; i++) { v += 1700 * DT; y = Math.min(100, y + v * DT); step(g, a, b => { b.y = y; b.air = y < 100; }); if (s[s.length - 1] !== a.state) s.push(a.state); } out.s = s;""")
        self.assertEqual(r['s'], ['jump', 'idle'])

    def test_a_blow_stops_his_own_walk_and_a_long_push_of_a_fall_is_seen_to_its_end(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); for (let i = 0; i < 30; i++) step(g, a, b => b.go(1)); a.hurt({ push: 0 }); const x = a.x; step(g, a); out.still = a.x === x; for (let i = 0; i < 60; i++) step(g, a);
          a.place(0, 0, 1); a.hurt({ dir: 1, push: 3600, down: true }); for (let i = 0; i < 170; i++) step(g, a); out.down = a.state; for (let i = 0; i < 60; i++) step(g, a); out.x = Math.round(a.x / 100);""")
        self.assertEqual(r, {'still': True, 'down': 'down', 'x': 54})

    def test_a_game_without_generated_pictures_must_say_how_he_is_drawn(self):
        r = node("""const g = world(null), a = A(g, 'hero', { x: 1, y: 2 }); delete window.__art; try { a.draw({}, 100); out.threw = false; } catch (e) { out.threw = /no generated pictures/.test(e.message); }
          g.drawSprite = (c, role, x, y, h, o, f) => { f(c); return false; }; a.draw({}, 100, {}, () => { out.drawn = true; }); out.told = true;""")
        self.assertEqual(r, {'threw': True, 'drawn': True, 'told': True})


class TheWordsAreHeld(unittest.TestCase):
    def test_a_guard_lasts_while_it_is_held_and_stops_him(self):
        r = node("""const g = world(Object.assign({ block: [8, 8, false, null], jump: [8, 8, false, null] }, M)), a = A(g, 'hero', { x: 0, y: 0 }); step(g, a); for (let i = 0; i < 20; i++) step(g, a, b => { b.hold('block'); b.go(1); }); out.x = a.x; out.held = [a.state, a.pose().state, a.pose().since < 0.05];
          step(g, a); out.after = a.state; a.air = true; step(g, a); out.air = a.pose().state; a.air = false; step(g, a); out.down = a.state;""")
        self.assertEqual(r, {'x': 0, 'held': ['block', 'block', True], 'after': 'idle', 'air': 'jump', 'down': 'idle'})

    def test_a_wrong_word_option_or_number_is_an_error_at_once(self):
        for call in ("a.act('dance')", "a.hold('dance')", "a.act('punch', { wind: 1 })", "a.act('punch', { windup: -1 })", 'a.go(NaN)', 'a.hurt({ dir: 2 })', 'a.hurt({ power: 3 })', "A(g, 'hero', { x: 1 })",
                     "A(g, 'hero', { x: 1, y: 1, speed: 3 })", "A(g, '', { x: 1, y: 1 })", "a.act('constructor')", "a.act('walk')", "a.hold('punch')", 'a.update()', "A(g, 'hero', { x: 1, y: 1, windup: -1 })", "A(g, 'hero', { x: 1, y: 1, left: 9, right: 3 })"):
            with self.subTest(call=call):
                self.assertTrue(node(f"const g = world(M), a = A(g, 'hero', {{ x: 0, y: 0 }}); try {{ {call}; out.threw = false; }} catch (e) {{ out.threw = true; }}")['threw'])


class AStrikeReachesOrItDoesNot(unittest.TestCase):
    """The option tall is 200 here, so a punch covers 100 units in front of him, from 110 to 176 above the ground, and a body is 60 wide."""
    TWO = "const g = world(Object.assign({ block: [8, 8, false, null], crouch: [8, 8, false, null] }, M)), a = A(g, 'hero', { x: 300, y: 500, tall: 200 }), b = A(g, 'foe', { x: 380, y: 500, face: -1, tall: 200 }); "

    def test_it_meets_the_near_side_of_the_body_and_only_within_its_reach(self):
        r = node(self.TWO + """const at = (x, word) => { b.place(x, 500, -1); return a.hits(b, { word }); }; out.near = at(380, 'punch'); out.edge = [at(429, 'punch') !== null, at(431, 'punch') !== null]; out.kick = at(445, 'kick') !== null;
          out.behind = at(250, 'punch'); a.place(300, 500, -1); out.left = at(220, 'punch');""")
        self.assertEqual(r['near'], {'x': 350, 'y': 357, 'blocked': False})
        self.assertEqual((r['edge'], r['kick'], r['behind']), ([True, False], True, None))
        self.assertEqual(r['left'], {'x': 250, 'y': 357, 'blocked': False})

    def test_the_word_is_the_strike_he_is_in_on_the_step_of_the_contact(self):
        r = node(self.TWO + """a.act('kick'); for (let i = 0; i < 30; i++) { const ev = step(g, a); if (ev.contact) { out.hit = a.hits(b); b.place(460, 500, -1); out.far = a.hits(b); } } try { a.hits(b); out.threw = false; } catch (e) { out.threw = true; }""")
        self.assertEqual(r, {'hit': {'x': 350, 'y': 430, 'blocked': False}, 'far': None, 'threw': True})

    def test_who_ducks_is_missed_by_a_punch_and_who_is_down_by_everything(self):
        r = node(self.TWO + """const hold = w => { step(g, b, z => z.hold(w)); return b.state; }; out.duck = hold('crouch'); out.punch = a.hits(b, { word: 'punch' }); out.kick = a.hits(b, { word: 'kick' }) !== null;
          b.hurt({ down: true }); out.down = a.hits(b, { word: 'kick' }); out.himself = a.hits(a, { word: 'kick' });""")
        self.assertEqual(r, {'duck': 'crouch', 'punch': None, 'kick': True, 'down': None, 'himself': None})

    def test_who_jumps_over_a_low_kick_is_not_hit(self):
        r = node(self.TWO + """const low = { word: 'kick', high: 60 }; out.ground = a.hits(b, low) !== null; b.jump(); for (let i = 0; i < 15; i++) step(g, b); out.lift = b.lift > 60; out.air = a.hits(b, low);""")
        self.assertEqual(r, {'ground': True, 'lift': True, 'air': None})

    def test_a_jump_goes_over_a_kick_and_a_punch_at_every_size(self):
        """The review of 2026-12-25: with the prompt's own size a jump avoided nothing."""
        r = node("""for (const tall of [60, 150, 220, 400]) { const g = world(M), a = A(g, 'hero', { x: 0, y: 0, tall }), b = A(g, 'foe', { x: tall * 0.4, y: 0, face: -1, tall }); const n = { air: 0, kick: 0, punch: 0 }; b.jump(); for (let i = 0; i < 90; i++) { step(g, b); if (b.lift > 0) { n.air++; for (const w of ['kick', 'punch']) if (!a.hits(b, { word: w })) n[w]++; } }
          out[tall] = [n.kick / n.air > 0.4, n.punch > 0, b.lift]; } const own = A(world(M), 'hero', { x: 0, y: 0, tall: 200, jump: 300 }); out.own = own.limits.jump;""")
        self.assertEqual(r, {**{str(t): [True, True, 0] for t in (60, 150, 220, 400)}, 'own': 300})

    ABOVE = """const g = world(M), a = A(g, 'hero', { x: 0, y: 0, tall: 80, sport: true, above: true }), ball = (x, y) => ({ x, y, r: 10 }), kick = (x, y) => a.hits(ball(x, y), { word: 'kick' }) !== null, run = (x, y) => { a.place(0, 0); step(g, a, b => b.go(x, y)); a.x = a.y = 0; }; """

    def test_seen_from_above_a_kick_reaches_the_ball_whichever_way_he_runs(self):
        """The review of 2026-12-25: a ball in front of a player who ran down the screen was missed."""
        r = node(self.ABOVE + """for (const [n, x, y] of [['down', 0, 1], ['up', 0, -1], ['left', -1, 0], ['slant', 1, 1]]) { run(x, y); const l = Math.hypot(x, y), at = d => kick(x / l * d, y / l * d); out[n] = [at(5), at(40), at(57), at(59), at(-15), at(-30), Math.abs(a.dir.x - x / l) + Math.abs(a.dir.y - y / l) < 1e-9]; }""")
        self.assertEqual(r, {n: [True, True, True, False, True, False, True] for n in ('down', 'up', 'left', 'slant')})

    def test_seen_from_above_a_man_a_box_a_guard_and_what_means_nothing_there(self):
        r = node(self.ABOVE + """const b = A(g, 'foe', { x: 0, y: 50, tall: 80, above: true }); run(0, 1); const p = () => a.hits(b, { word: 'kick' }); out.at = p(); b.place(0, 61); out.far = p(); b.place(0, 50); b.dir = { x: 0, y: -1 }; b.state = 'block'; out.front = p().blocked; b.dir = { x: 0, y: 1 }; out.back = p().blocked; b.hurt({ down: true }); out.down = p();
          out.box = [a.hits({ x: -20, y: 30, w: 40, h: 10 }, { word: 'kick' }), a.hits({ x: -20, y: 60, w: 40, h: 10 }, { word: 'kick' })]; try { a.hits(ball(0, 5), { word: 'kick', high: 9 }); out.threw = false; } catch (e) { out.threw = true; }""")
        self.assertEqual(r, {'at': {'x': 0, 'y': 38, 'blocked': False}, 'far': None, 'front': True, 'back': False, 'down': None, 'box': [{'x': 0, 'y': 30, 'blocked': False}, None], 'threw': True})

    def test_seen_from_above_what_is_beside_him_is_not_behind_him(self):
        r = node(self.ABOVE + "a.place(0, 0, 1); out.r = [1, 0, -1, -10].map(x => kick(x, 40)); out.behind = kick(-30, 0); const b = A(g, 'foe', { x: 0, y: 40, face: 1, tall: 80, above: true }); b.state = 'block'; out.guard = a.hits(b, { word: 'kick' }).blocked;")
        self.assertEqual(r, {'r': [True] * 4, 'behind': False, 'guard': True})

    def test_a_body_the_game_moves_and_one_who_looks_at_someone_head_that_way(self):
        r = node(self.ABOVE + """for (let i = 0; i < 5; i++) step(g, a, b => { b.y += 4; }); out.moved = [Math.round(a.dir.x), Math.round(a.dir.y)]; step(g, a, b => { b.lookAt(-90); b.go(0, 1); }); out.looks = a.dir; a.act('kick'); step(g, a, b => b.go(1, 0)); out.strike = a.dir; a.place(0, 0, 1); out.new = a.dir;""")
        self.assertEqual(r, {'moved': [0, 1], 'looks': {'x': -1, 'y': 0}, 'strike': {'x': -1, 'y': 0}, 'new': {'x': 1, 'y': 0}})

    def test_a_guard_stops_what_comes_from_the_front_only(self):
        r = node(self.TWO + """step(g, b, z => z.hold('block')); out.front = a.hits(b, { word: 'punch' }).blocked; a.place(440, 500, -1); step(g, b, z => z.hold('block')); out.back = a.hits(b, { word: 'punch' }).blocked;""")
        self.assertEqual(r, {'front': True, 'back': False})

    def test_a_foot_reaches_a_ball_and_a_box(self):
        r = node(self.TWO + """const ball = (x, y) => a.hits({ x, y, r: 12 }, { word: 'kick' }) !== null; out.ball = [ball(400, 488), ball(431, 488), ball(433, 488), ball(400, 300)]; out.box = a.hits({ x: 390, y: 420, w: 40, h: 80 }, { word: 'kick' });
          out.sword = a.hits({ x: 500, y: 300, w: 40, h: 200 }, { word: 'punch', reach: 220 }) !== null;""")
        self.assertEqual(r, {'ball': [True, True, False, False], 'box': {'x': 390, 'y': 460, 'blocked': False}, 'sword': True})

    def test_a_strike_from_the_air_passes_over_and_a_ball_behind_him_is_not_kicked(self):
        r = node(self.TWO + """const low = { word: 'kick', high: 60 }, ball = x => a.hits({ x, y: 488, r: 12 }, { word: 'kick' }) !== null; out.balls = [ball(400), ball(250)]; a.place(300, 500, -1); out.left = [ball(200), ball(350), a.hits({ x: 200, y: 488, r: 12 }, { word: 'kick' }).x];
          a.place(300, 500, 1); const crate = { x: 350, y: 440, w: 40, h: 60 }; out.ground = a.hits(crate, low) !== null; a.jump(); for (let i = 0; i < 20; i++) step(g, a); out.over = a.hits(crate, low);""")
        self.assertEqual(r, {'balls': [True, False], 'left': [True, False, 200], 'ground': True, 'over': None})

    def test_how_far_each_strike_reaches(self):
        r = node(self.TWO + """const far = w => { let x = 0; while (a.hits({ x: 300 + x, y: 300, w: 1, h: 200 }, { word: w })) x += 1; return x; }; ['punch', 'throw', 'kick', 'attack', 'special'].forEach(w => { out[w] = far(w); });""")
        self.assertEqual(r, {'punch': 100, 'throw': 100, 'kick': 120, 'attack': 120, 'special': 150})

    def test_a_missing_height_and_a_wrong_target_are_errors_at_once(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }), b = A(g, 'hero', { x: 0, y: 0, tall: 100 }); out.threw = [() => a.hits(b, { word: 'punch' }), () => b.hits(a, { word: 'punch' }), () => b.hits({ x: 1 }, { word: 'punch' }), () => b.hits(null, { word: 'punch' }),
          () => b.hits({ x: 0, y: 0, r: 1 }, { word: 'punch', far: 3 }), () => b.hits({ x: 0, y: 0, r: 1 }, { word: 'punch', low: 90, high: 10 }), () => b.hits({ x: 0, y: 0, r: 1 }, { word: 'idle' })].map(f => { try { f(); return false; } catch (e) { return /^Studio.actor: /.test(e.message); } });""")
        self.assertEqual(r['threw'], [True] * 7)


class TheModelIsTold(unittest.TestCase):
    PART = PR.API[PR.API.index('CHARACTERS THAT MOVE AND FIGHT'):PR.API.index("THE CUSTOMER'S OWN PICTURES")]

    def test_every_word_and_name_the_prompt_teaches_exists(self):
        names = set(re.findall(r'\bs\.p\.([a-z]\w*)', self.PART, re.I)) | set(re.findall(r'\bs\.r\.([a-z]\w*)', self.PART, re.I))
        r = node(f"const g = world(M), a = A(g, 'hero', {{ x: 0, y: 0 }}); out.missing = {json.dumps(sorted(names))}.filter(n => !(n in a)); out.ev = Object.keys(a.update(DT));")
        self.assertEqual(r, {'missing': [], 'ev': ['began', 'contact', 'ended']})
        self.assertLessEqual({'act', 'go', 'hold', 'hurt', 'lookAt', 'update', 'draw', 'place', 'limits', 'air', 'hits'}, names)

    def test_a_game_with_an_actor_passes_the_checker_and_its_role_is_a_role_the_game_draws(self):
        code = "Studio.game({ init: function (g) { g.state.p = Studio.actor(g, 'fighter-1', {x: 1, y: 2}); } });"
        self.assertEqual(check_code(code), [])
        self.assertEqual(GA.sprite_roles_in(code), {'fighter-1'})
        self.assertEqual(GA.sprite_roles_in("x = Studio.actor(this.g, 'foe', {}); actor('Dana Cohen');"), {'foe'})          # a function of the game's own that is called actor names no role


if __name__ == '__main__':
    unittest.main()


class ThePlayerIsFreeInTime(unittest.TestCase):
    """The owner, 2026-12-28: after a punch the stick was ignored for over a second. The player's own strike frees him within 0.5 s of the press (0.8 s for a special), whatever the game asks."""
    PLAYER = """const g = world(M); g.isPlayer = a => !a.foe && a.role === 'hero'; const a = A(g, '%s', { x: 0, y: 0%s }); step(g, a); const t0 = g.time; a.act('%s', %s); out.free = null;
      for (let i = 1; i < 200; i++) { step(g, a); if (out.free === null && !a.busy) out.free = +(g.time - t0).toFixed(2); }"""

    def test_a_long_follow_does_not_hold_the_player_and_holds_an_opponent_or_a_heavy_fighter(self):
        for role, option, word, most in (('hero', '', 'punch', 0.5), ('hero', '', 'special', 0.8), ('guard', '', 'punch', 1.66), ('hero', ', heavy: true', 'punch', 1.66)):
            with self.subTest(role=role, word=word, option=option):
                free = node(self.PLAYER % (role, option, word, '{ windup: 0.16, follow: 1.5 }'))['free']
                self.assertAlmostEqual(free, most, delta=0.03)

    def test_the_stick_ends_the_recovery_after_the_blow_landed_and_not_before(self):
        r = node("""const g = world(M); g.isPlayer = a => true; const a = A(g, 'hero', { x: 0, y: 0 }); a.act('punch', { follow: 0.34 }); const t0 = g.time;
          for (let i = 0; i < 60; i++) { const ev = step(g, a, b => b.go(1)); if (ev.contact) out.contact = +(g.time - t0).toFixed(2); if (ev.ended) out.ended = +(g.time - t0).toFixed(2); } out.x = a.x;""")
        self.assertAlmostEqual(r['contact'], 0.16, delta=0.02)
        self.assertAlmostEqual(r['ended'], 0.27, delta=0.02)

    def test_a_press_during_his_strike_is_kept_and_done_right_after_it(self):
        r = node("""const g = world(M); g.isPlayer = a => true; const a = A(g, 'hero', { x: 0, y: 0 }); a.act('punch', { windup: 0.4 }); out.began = []; for (let i = 0; i < 90; i++) { const ev = step(g, a, b => { if (i === 2) b.act('kick'); }); if (ev.began) out.began.push(ev.began); }""")
        self.assertEqual(r['began'], ['punch', 'kick'])


class AFighterStaysClearOfTheButtons(unittest.TestCase):
    def test_nobody_walks_or_is_pushed_past_the_range_and_who_is_outside_only_comes_in(self):
        r = node("""const g = world(M); g.keepIn = () => ({ left: 100, right: 500 }); const a = A(g, 'hero', { x: 300, y: 0 }); for (let i = 0; i < 200; i++) step(g, a, b => b.go(1)); out.right = a.x;
          a.hurt({ dir: -1, push: 2000 }); for (let i = 0; i < 100; i++) step(g, a); out.pushed = a.x; const f = A(g, 'guard', { x: 700, y: 0 }); step(g, f, b => b.go(1)); out.no = f.x; for (let i = 0; i < 100; i++) step(g, f, b => b.go(-1)); out.came = f.x < 500;""")
        self.assertEqual((r['right'], r['no'], r['came']), (500, 700, True))
        self.assertGreaterEqual(r['pushed'], 100)

    def test_an_opponent_who_stands_outside_walks_into_the_picture_before_he_fights(self):
        r = node("""const g = world(M); g.keepIn = () => ({ left: 100, right: 500 }); let noted = 0; g.noteFight = () => noted++; g.rand = () => 0.5; const F = window.StudioPhysics.foes(g), a = A(g, 'hero', { x: 460, y: 0, tall: 100 }),
          f = A(g, 'guard', { x: 420, y: 0, tall: 100 }), h = A(g, 'rat', { x: 800, y: 0, tall: 100 }); out.far = 0; for (let i = 0; i < 600; i++) { g.time += DT; F.step(DT, [f, h], a); f.update(DT); h.update(DT); a.update(DT); if (i >= 300) out.far = Math.max(out.far, h.x); }
          out.noted = noted > 0; out.foe = h.foe === true;""")
        self.assertTrue(r['far'] <= 501 and r['noted'] and r['foe'], r)


class ABlowLandsInOneStepOrNotAtAll(unittest.TestCase):
    """The games-quality plan of 2026-12-30, 5ג, the owner's answer of 2026-12-31 ("one action in the engine, only on a hit"): Studio.actor land(target) does the blow, the sound, the sparks,
    the stop and the shake, or the kicked ball, all on the one step of ev.contact, and nothing of it on a miss or at any other step. Mutation: tests/negative_controls/game_actor.json, GA-L1, GA-L2."""

    SETUP = """const g = world(Object.assign({ block: [8, 8, false, null] }, M)), log = []; g.sound = { play: n => log.push(['sound', n, g.time]) }; g.burst = (x, y, o) => log.push(['burst', Math.round(x), g.time, o.n]);
      g.hitstop = ms => log.push(['hitstop', ms, g.time]); g.shake = v => log.push(['shake', v, g.time]);
      const a = A(g, 'hero', { x: 300, y: 500, tall: 200 }), b = A(g, 'foe', { x: 380, y: 500, face: -1, tall: 200 }); const strike = (word, at, opts) => { const seen = []; a.act(word);
        for (let i = 0; i < 40; i++) { const ev = step(g, a); if (at) at(i); b.update(1 / 60); if (ev.contact) { const r = a.land(at && at.target || b, opts); seen.push([r, g.time, b.state]); } } return seen; }; """

    def test_on_a_hit_everything_happens_on_the_step_of_contact_and_on_a_miss_nothing_does(self):
        r = node(self.SETUP + """const hit = strike('punch'); out.hit = hit.map(x => x[0]); out.sameStep = log.every(e => e[2] === hit[0][1]); out.log = log.map(e => e.slice(0, 2)); out.state = hit[0][2]; out.blows = b.blows;
          log.length = 0; b.place(600, 500, -1); out.miss = strike('punch').map(x => x[0]); out.missLog = log.length; out.missState = b.blows;
          b.place(380, 500, -1); const gd = strike('punch', i => b.hold('block')); out.guard = gd.map(x => x[0]); out.guardLog = log.map(e => e.slice(0, 2));""")
        self.assertEqual(r['hit'], [{'x': 350, 'y': 357, 'blocked': False, 'landed': True}])
        self.assertTrue(r['sameStep'])
        self.assertEqual(r['log'], [['sound', 'hit'], ['burst', 350], ['hitstop', 70], ['shake', 0.2]])
        self.assertEqual((r['state'], r['blows']), ('hurt', 1))
        self.assertEqual((r['miss'], r['missLog'], r['missState']), ([None], 0, 1))          # no blow more than the first
        self.assertEqual(r['guard'][0]['blocked'], True)
        self.assertEqual(r['guardLog'], [['sound', 'land'], ['burst', 350]])

    def test_a_kicked_ball_moves_on_the_step_of_contact_and_a_missed_one_does_not_move(self):
        r = node(self.SETUP + """const ball = { x: 360, y: 450, r: 10, vx: 0, vy: 0 }, at = () => {}; at.target = ball; const k = strike('kick', at); out.k = [k.length, ball.vx, ball.vy, log.map(e => e[1])];
          log.length = 0; const far = { x: 900, y: 450, r: 10, vx: 0, vy: 0 }, at2 = () => {}; at2.target = far; strike('kick', at2); out.far = [far.vx, far.vy, log.length];""")
        self.assertEqual(r['k'], [1, 600, -200, ['kick', 360, 70, 0.2]])
        self.assertEqual(r['far'], [0, 0, 0])

    def test_land_at_the_press_or_a_step_late_is_an_error(self):
        r = node(self.SETUP + """const t = f => { try { f(); return false; } catch (e) { return /ev.contact/.test(e.message); } }; a.act('punch'); out.press = t(() => a.land(b));
          let late = null; for (let i = 0; i < 40; i++) { const ev = step(g, a); if (late === true) { out.late = t(() => a.land(b)); late = false; } if (ev.contact) late = true; } out.unknown = (() => { try { a.land(b, { damage: 3 }); } catch (e) { return true; } return false; })();""")
        self.assertEqual(r, {'press': True, 'late': True, 'unknown': True})

    def test_the_prompt_teaches_land_on_the_step_of_contact(self):
        part = PR.API[PR.API.index('CHARACTERS THAT MOVE AND FIGHT'):PR.API.index("THE CUSTOMER'S OWN PICTURES")]
        self.assertIn('var r = ev.contact && s.p.land(s.r);', part)
        self.assertIn('Never call it outside the step of ev.contact', part)

    def test_land_passes_on_the_push_the_fall_and_the_options_and_checks_them_first(self):
        """The review of #1088: the way of the push, a fall, hitstop 0, the burst and the sound reach the kit; a wrong option is an error before anything happens; the same target twice is an error."""
        r = node(self.SETUP + """let seen = null; const orig = b.hurt; b.hurt = q => { seen = q; return orig(q); };
          strike('punch', null, { down: true, push: 120, hitstop: 0, burst: { n: 3 }, sound: 'coin' }); out.hurt = seen; out.log = log.map(e => e.slice(0, 2).concat(e[0] === 'burst' ? [e[3]] : []));
          b.place(380, 500, -1); for (let i = 0; i < 120; i++) { step(g, a); b.update(1 / 60); } log.length = 0; const blows = b.blows; let bad = null, twice = null; a.act('punch');
          for (let i = 0; i < 40; i++) { const ev = step(g, a); b.update(1 / 60); if (ev.contact) { try { a.land(b, { hitstop: 'x' }); } catch (e) { bad = /hitstop/.test(e.message); } a.land(b); try { a.land(b); } catch (e) { twice = /already/.test(e.message); } } }
          out.bad = [bad, twice, b.blows - blows, log.filter(e => e[0] === 'sound').length];""")
        self.assertEqual(r['hurt'], {'dir': 1, 'push': 120, 'down': True, 'out': False})
        self.assertEqual(r['log'], [['sound', 'coin'], ['burst', 350, 3], ['shake', 0.2]])          # hitstop 0: no stop
        self.assertEqual(r['bad'], [True, True, 1, 1])          # the wrong option did nothing; the second land on him in that step did nothing

    def test_seen_from_above_a_kicked_ball_goes_the_way_he_runs(self):
        r = node("""const g = world(M), log = []; g.sound = { play: n => log.push(n) }; g.burst = () => {}; g.hitstop = () => {}; g.shake = () => {};
          const a = A(g, 'hero', { x: 0, y: 0, tall: 80, sport: true, above: true }); a.place(0, 0); step(g, a, p => p.go(0, 1)); a.x = a.y = 0; const ball = { x: 0, y: 20, r: 6, vx: 0, vy: 0 };
          a.act('kick'); for (let i = 0; i < 40; i++) { const ev = step(g, a); if (ev.contact) out.r = a.land(ball, { speed: 500 }); } out.v = [Math.round(ball.vx), Math.round(ball.vy)]; out.log = log;""")
        self.assertEqual((r['v'], r['log'], r['r']['landed']), ([0, 500], ['kick'], True))

    def test_a_sound_it_does_not_have_or_a_freeze_for_good_is_an_error_before_the_blow(self):
        """The second review of #1088: an unknown sound name hurt the target and only then threw (the kit's play fails on it), and hitstop Infinity froze the game for good."""
        r = node(self.SETUP + """g.sound.names = () => ['hit', 'kick', 'land', 'coin']; const out2 = {};
          for (const [k, o] of [['name', { sound: 'boot' }], ['frozen', { hitstop: Infinity }], ['long', { hitstop: 900 }]]) { let err = null; const blows = b.blows;
            try { strike('punch', null, o); } catch (e) { err = e.message; } out2[k] = [err && /no sound named boot|at most 500|number/.test(err), b.blows - blows]; }
          out.bad = out2; log.length = 0; strike('punch', null, { sound: false }); out.quiet = log.filter(e => e[0] === 'sound').length;""")
        self.assertEqual(r['bad'], {'name': [True, 0], 'frozen': [True, 0], 'long': [True, 0]})          # nothing landed
        self.assertEqual(r['quiet'], 0)          # sound: false is silence, for the game's own g.sound.tone

    def test_a_guarded_blow_is_small_and_stun_out_and_reach_reach_the_blow(self):
        """The second review of #1088: these options were honoured but nothing would have caught a change."""
        r = node(self.SETUP + """b.place(380, 500, -1); strike('punch', i => b.hold('block')); out.guard = log.filter(e => e[0] === 'burst').map(e => e[3]);
          b.place(380, 500, -1); for (let i = 0; i < 120; i++) { step(g, a); b.update(1 / 60); } let seen = null; const h = b.hurt; b.hurt = q => { seen = q; return h(q); };
          strike('punch', null, { stun: 0.9, out: true }); out.hurt = seen && [seen.stun, seen.out];
          const c = A(g, 'far', { x: 560, y: 500, face: -1, tall: 200 }); const t = i => {}; t.target = c; out.short = strike('punch', t).map(x => !!x[0]); out.long = strike('punch', t, { reach: 300 }).map(x => !!(x[0] && x[0].landed));""")
        self.assertEqual((r['guard'], r['hurt'], r['short'], r['long']), ([6], [0.9, True], [False], [True]))

    def test_every_bound_of_land_is_held_and_a_ball_may_be_sent_down(self):
        """The third review of #1088: only the bound of hitstop was pinned; push Infinity would have sent the target's x to NaN, and low and high could stop reaching hits. lift below 0 was refused,
        so no ball could be spiked down."""
        r = node(self.SETUP + """out.bad = {}; for (const [k, v] of [['push', 3001], ['push', Infinity], ['stun', 6], ['speed', 5001], ['lift', 5001], ['lift', -5001], ['shake', 3]]) { let e = null; const n = b.blows;
            try { strike('punch', null, { [k]: v }); } catch (x) { e = x.message; } out.bad[k + v] = [!!e && /at most|number/.test(e), b.blows - n]; }
          const ball = { x: 360, y: 450, r: 10, vx: 0, vy: 0 }; const t = i => {}; t.target = ball; strike('kick', t, { lift: -300 }); out.down = ball.vy;
          const seen = []; const h = a.hits; a.hits = (q, o) => { seen.push(o && [o.low, o.high]); return h(q, o); }; b.place(380, 500, -1); strike('punch', null, { low: 0.1, high: 0.9 }); out.lh = seen[0];""")
        self.assertTrue(all(v == [True, 0] for v in r['bad'].values()), r['bad'])
        self.assertEqual((r['down'], r['lh']), (300, [0.1, 0.9]))
