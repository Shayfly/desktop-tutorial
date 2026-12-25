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
global.window = {}; require(process.argv[1]); const A = window.StudioPhysics.actor, DT = 1 / 60, out = {};
const KIT = ['idle', 'walk', 'jump', 'action', 'strike-a', 'strike-b', 'hit', 'win', 'attack', 'special', 'fall', 'block', 'run', 'crouch', 'get-up'];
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


def node(body: str, motions: dict | None = None) -> dict:
    r = subprocess.run(['node', '-e', HARNESS % (json.dumps(MOTIONS if motions is None else motions), body), str(ROOT / 'omni_prod/game_free/physics.js')], capture_output=True, text=True, timeout=60)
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
        self.assertEqual(node(body, {**MOTIONS, 'run': [12, 12, True, None]}), {'walk': 'walk walk', 'run': 'run run', 'again': 'walk walk'})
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
      for (let i = 0; i < 80; i++) { const ev = i ? step(g, a) : a.update(DT); if (ev.began || ev.contact || ev.ended) out.log.push([ev.began, ev.contact, ev.ended, +(g.time - t0).toFixed(3), frame(g, a, M), a.pose().state]); }"""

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

    def test_an_opponent_may_be_given_a_longer_windup_and_a_short_clip_is_never_stretched(self):
        slow = node(self.PRESS % ('punch', ', { windup: 0.5 }'))['log']
        self.assertAlmostEqual(slow[1][3], 0.5, delta=0.02)
        self.assertEqual(slow[1][4], 9)
        short = node(self.PRESS % ('punch', ', { windup: 5 }'))['log']
        self.assertAlmostEqual(short[1][3], 0.9, delta=0.02)                  # the clip's own time to the contact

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
        short = node("""const g = world(M), a = A(g, 'hero', { x: 300, y: 0 }); a.act('punch'); step(g, a); a.act('kick'); a.hurt({ stun: 0.05 }); out.log = []; for (let i = 0; i < 60; i++) { const ev = step(g, a); if (ev.began || ev.contact) out.log.push(ev); } out.after = a.state;""")
        self.assertEqual(short, {'log': [], 'after': 'idle'})

    def test_he_falls_lies_gets_up_and_cannot_be_hit_meanwhile(self):
        body = """const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); a.hurt({ dir: 1, down: true%s }); out.seen = []; out.hits = 0; for (let i = 0; i < 400; i++) { step(g, a); if (i < 60 && a.hurt({})) out.hits += 1; const s = a.state + ' ' + a.pose().state; if (out.seen[out.seen.length - 1] !== s) out.seen.push(s); if (!a.down && !out.up) out.up = g.time; }
          out.act = a.act('punch');"""
        with_video = node(body % '', {**MOTIONS, 'get-up': [24, 8, False, None]})
        self.assertEqual((with_video['seen'], with_video['hits'], with_video['act']), (['down fall', 'up get-up', 'idle idle'], 0, True))
        self.assertAlmostEqual(with_video['up'], 1.6 + 0.6 + 1.2, delta=0.05)
        self.assertEqual(node(body % '')['seen'], ['down fall', 'up idle', 'idle idle'])          # no video of getting up: he stands, he is not left on the ground
        out = node(body % ', out: true')
        self.assertEqual((out['seen'], out['act']), (['down fall'], False))

    def test_a_new_round_starts_from_nothing(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }); a.hurt({ out: true }); step(g, a); a.place(500, 10, -1); const ev = step(g, a); out.a = [a.x, a.y, a.face, a.state, a.down, a.busy, ev.ended]; out.act = a.act('punch');""")
        self.assertEqual(r, {'a': [500, 10, -1, 'idle', False, False, None], 'act': True})


class TheWordsAreHeld(unittest.TestCase):
    def test_a_guard_lasts_while_it_is_held_and_stops_him(self):
        r = node("""const g = world(Object.assign({ block: [8, 8, false, null], jump: [8, 8, false, null] }, M)), a = A(g, 'hero', { x: 0, y: 0 }); step(g, a); for (let i = 0; i < 20; i++) step(g, a, b => { b.hold('block'); b.go(1); }); out.x = a.x; out.held = [a.state, a.pose().state, a.pose().since < 0.05];
          step(g, a); out.after = a.state; a.air = true; step(g, a); out.air = a.pose().state; a.air = false; step(g, a); out.down = a.state;""")
        self.assertEqual(r, {'x': 0, 'held': ['block', 'block', True], 'after': 'idle', 'air': 'jump', 'down': 'idle'})

    def test_a_wrong_word_option_or_number_is_an_error_at_once(self):
        for call in ("a.act('dance')", "a.hold('dance')", "a.act('punch', { wind: 1 })", "a.act('punch', { windup: -1 })", 'a.go(NaN)', 'a.hurt({ dir: 2 })', 'a.hurt({ power: 3 })', "A(g, 'hero', { x: 1 })",
                     "A(g, 'hero', { x: 1, y: 1, speed: 3 })", "A(g, '', { x: 1, y: 1 })", "a.act('constructor')"):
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

    def test_a_guard_stops_what_comes_from_the_front_only(self):
        r = node(self.TWO + """step(g, b, z => z.hold('block')); out.front = a.hits(b, { word: 'punch' }).blocked; a.place(440, 500, -1); step(g, b, z => z.hold('block')); out.back = a.hits(b, { word: 'punch' }).blocked;""")
        self.assertEqual(r, {'front': True, 'back': False})

    def test_a_foot_reaches_a_ball_and_a_box(self):
        r = node(self.TWO + """const ball = (x, y) => a.hits({ x, y, r: 12 }, { word: 'kick' }) !== null; out.ball = [ball(400, 488), ball(431, 488), ball(433, 488), ball(400, 300)]; out.box = a.hits({ x: 390, y: 420, w: 40, h: 80 }, { word: 'kick' });
          out.sword = a.hits({ x: 500, y: 300, w: 40, h: 200 }, { word: 'punch', reach: 220 }) !== null;""")
        self.assertEqual(r, {'ball': [True, True, False, False], 'box': {'x': 390, 'y': 460, 'blocked': False}, 'sword': True})

    def test_a_missing_height_and_a_wrong_target_are_errors_at_once(self):
        r = node("""const g = world(M), a = A(g, 'hero', { x: 0, y: 0 }), b = A(g, 'hero', { x: 0, y: 0, tall: 100 }); out.threw = [() => a.hits(b, { word: 'punch' }), () => b.hits(a, { word: 'punch' }), () => b.hits({ x: 1 }, { word: 'punch' }), () => b.hits(null, { word: 'punch' }),
          () => b.hits({ x: 0, y: 0, r: 1 }, { word: 'punch', far: 3 }), () => b.hits({ x: 0, y: 0, r: 1 }, { word: 'punch', low: 90, high: 10 })].map(f => { try { f(); return false; } catch (e) { return /^Studio.actor: /.test(e.message); } });""")
        self.assertEqual(r['threw'], [True] * 6)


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


if __name__ == '__main__':
    unittest.main()
