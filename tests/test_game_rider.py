"""Game plan G4a: the `rider` kind -- its schema (148ai.game/3), its engine (omni_prod/game_kit/rider.js) and its page.

TheRiderSchema runs everywhere. TheRiderEngine runs the real rider.js under node, the same file the page carries (its
RiderCore part has no page in it). TheRiderPlays plays the assembled page in a real Chromium: game_probe on a computer, a
phone and a 1024x600 tablet with touch; the trace hash of the real frame loop, of fastForward and of node compared on one
input tape; and "+300" inside right-to-left text. browser-python's game-kit job runs this file, where a skip fails.
Mutations: tests/negative_controls/game_rider.json.
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from omni_prod.game_kit import InvalidGame, build_html, validate
from omni_prod.game_kit import assemble

ROOT = Path(__file__).resolve().parents[1]
RIDER_JS = ROOT / 'omni_prod/game_kit/rider.js'
SAMPLE = json.loads((ROOT / 'omni_prod/game_kit/samples/rider.json').read_text(encoding='utf-8'))

try:
    import playwright  # noqa: F401
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python does
    HAVE_BROWSER = False


def broken(change):
    d = copy.deepcopy(SAMPLE)
    change(d)
    return d


def problems(d):
    with unittest.TestCase().assertRaises(InvalidGame) as e:
        validate(d)
    return ' | '.join(e.exception.problems)


class TheRiderSchema(unittest.TestCase):
    def test_the_sample_is_valid_and_comes_back_unchanged(self):
        before = copy.deepcopy(SAMPLE)
        self.assertIs(validate(SAMPLE), SAMPLE)
        self.assertEqual(SAMPLE, before)

    def test_an_unknown_key_is_refused_not_ignored(self):
        self.assertIn("unknown key 'script'", problems(broken(lambda d: d.update(script='alert(1)'))))
        self.assertIn("track[0] has an unknown key 'speed'", problems(broken(lambda d: d['track'][0].update(speed=9))))
        self.assertIn("player has an unknown key 'gravity'", problems(broken(lambda d: d['player'].update(gravity=3))))

    def test_collectibles_are_never_placed_by_the_definition(self):
        self.assertIn("items has an unknown key 'positions'",
                      problems(broken(lambda d: d['items'].update(positions=[[100, 200]]))))

    def test_an_unknown_ground_piece_is_refused(self):
        loop = problems(broken(lambda d: d['track'].__setitem__(3, {'piece': 'loop', 'len': 10})))
        self.assertIn("track[3].piece must be one of", loop)
        self.assertIn("got 'loop'", loop)

    def test_an_out_of_range_or_too_steep_slope_is_refused(self):
        i = next(i for i, p in enumerate(SAMPLE['track']) if p['piece'] == 'slope')
        self.assertIn(f'track[{i}].h must be a whole number from -4 to 4, got 9',
                      problems(broken(lambda d: d['track'][i].update(h=9))))
        self.assertIn(f'track[{i}] is too steep', problems(broken(lambda d: d['track'][i].update(len=4, h=-3))))
        self.assertIn(f'track[{i}].h must not be 0', problems(broken(lambda d: d['track'][i].update(h=0))))
        self.assertIn(f'track[{i}].h must be a whole number', problems(broken(lambda d: d['track'][i].update(h=1.5))))

    def test_a_gap_without_a_run_up_or_a_landing_is_refused(self):
        i = next(i for i, p in enumerate(SAMPLE['track']) if p['piece'] == 'gap')
        self.assertIn('needs a flat piece of at least 4 tiles before it',
                      problems(broken(lambda d: d['track'].__setitem__(i - 1, {'piece': 'bumps', 'len': 6}))))
        self.assertIn('needs a flat piece of at least 6 tiles after it',
                      problems(broken(lambda d: d['track'].__setitem__(i + 1, {'piece': 'flat', 'len': 3}))))

    def test_a_track_must_start_and_end_on_flat_ground(self):
        self.assertIn('the start of the track must be a flat piece',
                      problems(broken(lambda d: d['track'].insert(0, {'piece': 'hill', 'len': 6, 'h': 2}))))

    def test_tricks_and_numbers_come_from_closed_lists(self):
        self.assertIn("tricks[0].id must be one of", problems(broken(lambda d: d['tricks'][0].update(id='loop_the_loop'))))
        self.assertIn('tricks[0].points must be', problems(broken(lambda d: d['tricks'][0].update(points=99999))))
        self.assertIn('player.power must be', problems(broken(lambda d: d['player'].update(power=11))))
        self.assertIn("is listed twice", problems(broken(lambda d: d['tricks'][1].update(id=d['tricks'][0]['id']))))

    def test_the_kind_and_the_schema_version_go_together(self):
        self.assertIn("game has an unknown key 'track'", problems(broken(lambda d: d.update(schema='148ai.game/1'))))
        self.assertIn("kind must be 'rider'", problems(broken(lambda d: d.update(kind='runner'))))

    def test_the_page_carries_the_rider_layer_before_the_runtime(self):
        html = build_html(SAMPLE)
        self.assertIn(assemble.LAYERS['rider'], html)
        self.assertLess(html.index(assemble.LAYERS['rider']), html.index(assemble.RUNTIME))
        self.assertEqual(html.count('</script>'), 3)
        self.assertNotIn(assemble.LAYERS['rider'], build_html(json.loads(
            (ROOT / 'omni_prod/game_kit/samples/runner.json').read_text(encoding='utf-8'))))


_HARNESS = r"""
const core = require(process.argv[1]), def = JSON.parse(process.argv[2]), out = {};
function play(style, items) {
  const g = core.create(JSON.parse(JSON.stringify(def)), items ? { items } : undefined); let n = 0, tape = '';
  while (g.S.status === 'playing' && n < def.time_limit_s * 60) {
    const inp = style === 'gas' ? { gas: true } : style === 'idle' ? {} : core.bot(g, style);
    tape += core.encode(inp); g.step(inp); n++; }
  const ev = g.S.events;
  return { status: g.S.status, steps: n, x: g.S.x, score: g.S.score, lives: g.S.lives, hash: g.S.hash, tape,
           items: g.S.items.length, got: g.S.items.filter(i => i.got).length, flights: g.S.flights.length,
           types: ev.map(e => e.type), crash_lives: ev.filter(e => e.type === 'crash').map(e => e.data.lives),
           shape: ev.every(e => Object.keys(e).sort().join() === 'data,step,type'),
           points: ev.reduce((t, e) => t + (e.data.points || 0), 0),
           tricks: ev.filter(e => e.type === 'trick').map(e => e.data.id) };
}
out.steady = play('steady'); out.tricks = play('tricks'); out.tricks2 = play('tricks'); out.gas = play('gas');
const idle = core.create(def); for (let i = 0; i < 120; i++) idle.step({});
out.rest = { crashes: idle.S.crashes, sag: idle.T.at(idle.S.x) - (idle.S.y + idle.P.drop + idle.P.r), a: idle.S.a };
try { core.create(Object.assign({}, def, { track: [{ piece: 'loop', len: 4 }] }), { items: [] }); out.unknown = 'accepted'; }
catch (e) { out.unknown = String(e.message); }
console.log(JSON.stringify(out));
"""


def run_node(defn=SAMPLE):
    out = subprocess.run(['node', '-e', _HARNESS, str(RIDER_JS), json.dumps(defn)], capture_output=True, text=True, timeout=120)
    if out.returncode:
        raise AssertionError(out.stderr[-2000:])
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which('node'), 'node is required to run rider.js')
class TheRiderEngine(unittest.TestCase):
    """The real rider.js, under node: the file the page carries, its RiderCore part."""

    @classmethod
    def setUpClass(cls):
        cls.r = run_node()
        cls.g6 = run_node_g6()      # G6 (warehouse 151): the same file, a second harness (save/restore, hop farming, head crash)

    def test_the_pilot_wins_and_holding_gas_alone_does_not(self):
        self.assertEqual(self.r['steady']['status'], 'won', self.r['steady']['types'][-6:])
        self.assertEqual(self.r['tricks']['status'], 'won')
        self.assertIn('backflip', self.r['tricks']['tricks'])
        gas = self.r['gas']
        self.assertEqual(gas['status'], 'lost', 'holding gas alone must not win: the gaps need a jump')
        self.assertLess(gas['x'], self.r['steady']['x'])

    def test_every_crash_costs_one_life_and_the_last_one_ends_the_game(self):
        gas = self.r['gas']
        lives = SAMPLE['player']['lives']
        self.assertEqual(gas['crash_lives'], list(range(lives - 1, -1, -1)))
        self.assertEqual(gas['lives'], 0)
        self.assertEqual(gas['types'].count('respawn'), lives - 1)
        self.assertEqual(gas['types'][-1], 'lost')

    def test_the_wheel_springs_carry_the_rider(self):
        rest = self.r['rest']
        self.assertEqual(rest['crashes'], 0)
        self.assertGreater(rest['sag'], -8, f'the wheels sink {-rest["sag"]:.1f} px into the ground at rest')
        self.assertLess(abs(rest['a']), 0.05)

    def test_the_same_inputs_give_the_same_run(self):
        self.assertEqual(self.r['tricks']['hash'], self.r['tricks2']['hash'])
        self.assertEqual(self.r['tricks']['tape'], self.r['tricks2']['tape'])

    def test_the_engine_places_the_collectibles_on_the_jump_arcs(self):
        steady = self.r['steady']
        self.assertEqual(steady['items'], SAMPLE['items']['per_jump'] * steady['flights'])
        self.assertGreater(steady['items'], 0)
        self.assertEqual(steady['got'], steady['items'], 'the pilot that flew the arcs collects every item on them')

    def test_the_score_is_the_sum_of_the_events_and_events_have_one_shape(self):
        for style in ('steady', 'tricks', 'gas'):
            self.assertEqual(self.r[style]['score'], self.r[style]['points'], style)
            self.assertTrue(self.r[style]['shape'], f'{style}: an event is not {{type, step, data}}')

    def test_the_engine_refuses_an_unknown_ground_piece(self):
        self.assertIn('unknown ground piece loop', self.r['unknown'])

    def test_a_run_replayed_from_a_saved_step_is_the_same_run(self):
        names = {(x['style'], x['name']) for x in self.g6['replays']}
        for want in (('tricks', 'flip'), ('tricks', 'item'), ('tricks', 'cool'), ('tricks', 'trick'), ('gas', 'crash')):
            self.assertIn(want, names, f'the run has no step of this kind to save at: {self.g6["cuts"]}')
        for x in self.g6['replays']:
            self.assertTrue(x['equal'], f'{x["style"]} saved at step {x["cut"]} ({x["name"]}): {x["first"]} then {x["again"]}')

    def test_the_saved_run_is_not_a_run_that_stood_still(self):
        for x in self.g6['replays']:
            self.assertGreater(x['again']['steps'], x['cut'], x)
            self.assertGreater(x['again']['x'], 100, x)

    def test_repeated_hops_on_flat_ground_score_once(self):
        hop = self.g6['hop']
        self.assertGreater(hop['jumps'], 8, f'the hopper must really hop many times: {hop}')
        self.assertEqual(hop['air_time'], 1, hop)
        self.assertEqual(hop['score'], SAMPLE['tricks'][2]['points'], hop)
        self.assertGreater(hop['repeats'], 5, hop)

    def test_a_rider_whose_head_touches_the_ground_crashes(self):
        for k, h in self.g6['head'].items():
            self.assertIn('head', h['why'], f'{k}: {h}')
            self.assertEqual(h['status'], 'lost', f'{k}: {h}')
            self.assertEqual(h['lives'], 0, f'{k}: {h}')


_HARNESS_G6 = r"""
const core = require(process.argv[1]), def = JSON.parse(process.argv[2]), out = {};
const clone = d => JSON.parse(JSON.stringify(d));
function runTape(g, tape, from, n) { for (let i = 0; i < n && g.S.status === 'playing'; i++) g.step(core.decode(tape.charAt(from + i) || '0')); }
function view(g) { const S = g.S; return { hash: S.hash, steps: S.steps, x: S.x, y: S.y, a: S.a, vx: S.vx, w: S.w, score: S.score, lives: S.lives,
  status: S.status, combo: S.combo, checkpoint: S.checkpoint, got: S.items.filter(i => i.got).length, paid: S.paid.length }; }
// the tape of a full run by the pilot that flips, and of one that only holds gas (it crashes: a respawn, a checkpoint)
function tapeOf(style) { const g = core.create(clone(def)); let t = '', n = 0;
  while (g.S.status === 'playing' && n < def.time_limit_s * 60) { const inp = style === 'gas' ? { gas: true } : core.bot(g, style); t += core.encode(inp); g.step(inp); n++; }
  return t; }
const tapes = { tricks: tapeOf('tricks'), gas: tapeOf('gas') };
// cut points: a flip in progress in the air, just after a crash (invulnerable, respawned), after the first item, a step with the jump cooling down
function cuts(style) {
  const g = core.create(clone(def)), t = tapes[style], found = {}; let n = 0;
  for (; n < t.length && g.S.status === 'playing'; n++) {
    g.step(core.decode(t.charAt(n))); const S = g.S;
    if (!found.flip && S.air > 0.3 && Math.abs(S.rot) > 1.5) found.flip = n + 1;
    if (!found.crash && S.crashes === 1 && S.inv > 0.5) found.crash = n + 1;
    if (!found.item && S.items.some(i => i.got)) found.item = n + 1;
    if (!found.cool && S.jumpCool > 0.2) found.cool = n + 1;
    if (!found.trick && S.paid.length === 1) found.trick = n + 1;
  }
  return found;
}
out.cuts = { tricks: cuts('tricks'), gas: cuts('gas') };
out.replays = [];
for (const style of ['tricks', 'gas']) for (const [name, cut] of Object.entries(out.cuts[style])) {
  const t = tapes[style], g = core.create(clone(def));
  runTape(g, t, 0, cut);
  const snap = JSON.parse(JSON.stringify(g.save()));           // as the page does: through JSON
  runTape(g, t, cut, 300); const first = view(g);
  runTape(g, t, cut + 300, 400);                                // the game goes on: the state is no longer the saved one
  g.restore(JSON.parse(JSON.stringify(snap)));
  runTape(g, t, cut, 300); const again = view(g);
  out.replays.push({ style, name, cut, equal: JSON.stringify(first) === JSON.stringify(again), first, again });
}
// a rider that only presses jump, over and over, on a long flat track
const flat = clone(def); flat.track = [{ piece: 'flat', len: 200 }];
const hop = core.create(flat, { items: [] }); let hn = 0;
while (hop.S.status === 'playing' && hn < 3600) { hop.step({ gas: true, jump: true }); hn++; }
out.hop = { status: hop.S.status, jumps: hop.S.events.filter(e => e.type === 'jump').length,
            air_time: hop.S.events.filter(e => e.type === 'trick').length, score: hop.S.score,
            repeats: hop.S.events.filter(e => e.type === 'land' && e.data.repeat).length };
// a rider that holds gas and leans back: the wheelie goes over
out.head = {};
for (const [k, inp] of Object.entries({ back: { gas: true, back: true }, fwd: { gas: true, fwd: true } })) {
  const g = core.create(clone(def), { items: [] }); let n = 0;
  while (g.S.status === 'playing' && n < 1500) { g.step(inp); n++; }
  out.head[k] = { status: g.S.status, why: g.S.events.filter(e => e.type === 'crash').map(e => e.data.why), lives: g.S.lives };
}
console.log(JSON.stringify(out));
"""


def run_node_g6():
    out = subprocess.run(['node', '-e', _HARNESS_G6, str(RIDER_JS), json.dumps(SAMPLE)], capture_output=True, text=True, timeout=180)
    if out.returncode:
        raise AssertionError(out.stderr[-2000:])
    return json.loads(out.stdout)


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheRiderPlays(unittest.TestCase):
    """The assembled page in a real Chromium."""

    def test_the_probe_passes_on_the_computer_the_phone_and_the_tablet(self):
        from omni_prod.game_kit.probe import probe_html
        r = probe_html(build_html(SAMPLE), SAMPLE)
        self.assertTrue(r['ok'], r['findings'])
        self.assertEqual(sorted(r['measures']), ['computer', 'phone', 'tablet'])
        for where in ('computer', 'phone', 'tablet'):
            m = r['measures'][where]
            self.assertGreater(m['score'], 0, where)
            self.assertIn(m['end'], ('won', 'lost'), where)
        self.assertEqual(r['measures']['tablet']['buttons'], 4)

    def test_the_frame_loop_and_fast_forward_play_the_same_run_as_node(self):
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        ref = run_node()['tricks']
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'index.html'
            path.write_text(build_html(SAMPLE), encoding='utf-8')
            with _chromium()() as p:
                browser = _launch(p)
                try:
                    runs = {}
                    for mode in ('frames', 'fast'):
                        page = browser.new_page(viewport={'width': 960, 'height': 540})
                        errors = []
                        page.on('pageerror', lambda e: errors.append(str(e)))
                        page.goto(path.as_uri())
                        page.wait_for_function('() => window.__game && window.__game.state().frames > 2')
                        page.evaluate('(t) => window.__game.layer.tape(t)', ref['tape'])
                        page.keyboard.press('Enter')
                        if mode == 'fast':
                            page.evaluate('() => window.__game.fastForward(200)')
                        else:
                            page.wait_for_function("() => window.__game.state().status !== 'playing'", timeout=180000, polling=250)
                        st = page.evaluate('() => window.__game.state()')
                        runs[mode] = {'hash': page.evaluate('() => window.__game.layer.hash()'), 'status': st['status'],
                                      'steps': st['steps'], 'frames': st['frames'], 'errors': errors}
                        page.close()
                finally:
                    browser.close()
        print('rider trace hash: node', ref['hash'], 'steps', ref['steps'], '| frame loop', runs['frames'], '| fastForward', runs['fast'])
        self.assertEqual(runs['frames']['errors'] + runs['fast']['errors'], [])
        self.assertEqual(runs['frames']['status'], 'won')
        self.assertEqual((runs['frames']['hash'], runs['frames']['steps']), (ref['hash'], ref['steps']))
        self.assertEqual((runs['fast']['hash'], runs['fast']['steps']), (ref['hash'], ref['steps']))

    def open_page(self, browser, tmp, **context):
        path = Path(tmp) / 'index.html'
        path.write_text(build_html(SAMPLE), encoding='utf-8')
        page = browser.new_context(viewport={'width': 960, 'height': 540}, **context).new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(path.as_uri())
        page.wait_for_function('() => window.__game && window.__game.state().frames > 2')
        return page, errors

    def test_the_rider_state_saved_in_the_page_comes_back_exactly(self):
        """G6: window.__game.save()/restore() carry the rider's state, which lives in rider.js's closure and not in G. The same
        inputs after restore() are the same run (as the seed is for the other kinds)."""
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        js = """() => { const g = window.__game, L = g.layer, out = {};
          const view = () => { const s = L.snapshot(); delete s.events; return JSON.stringify([L.hash(), s, g.state().score, g.state().time]); };
          g.begin(); g.play(['right'], 200); g.play(['right', 'jump'], 12);       // in the air, the jump cooling down
          const snap = g.save(); out.saved = view();
          const run = () => { g.play(['right', 'left'], 50); g.play(['right'], 120); g.play(['right', 'jump'], 30); g.play(['right', 'down'], 90); return view(); };
          out.a = run(); g.play(['right'], 400); out.moved_on = view();            // the game goes on: no longer the saved state
          out.restored = (g.restore(snap), view()); out.b = run();
          g.restore(snap); out.c = run(); return out; }"""
        with tempfile.TemporaryDirectory() as tmp, _chromium()() as p:
            browser = _launch(p)
            try:
                page, errors = self.open_page(browser, tmp)
                r = page.evaluate(js)
            finally:
                browser.close()
        self.assertEqual(errors, [])
        self.assertEqual(r['restored'], r['saved'], 'restore() must put the rider back where it was saved')
        self.assertNotEqual(r['moved_on'], r['saved'])
        self.assertNotEqual(r['a'], r['saved'])
        self.assertEqual(r['a'], r['b'], 'the same inputs after restore() are a different run')
        self.assertEqual(r['a'], r['c'])

    def test_the_solver_proves_the_rider_sample_and_reports_how_far_it_got(self):
        from omni_prod.game_kit.probe import probe_html, SOLVER_WALL_MS
        r = probe_html(build_html(SAMPLE), SAMPLE)
        solver = r['measures']['computer']['solver']
        self.assertTrue(r['ok'], r['findings'])
        self.assertEqual([lv['level'] for lv in solver['levels']], [0], solver)
        self.assertTrue(solver['levels'][0]['won_by_solver'], solver)
        self.assertEqual(solver['replay'], 'won', solver)
        self.assertEqual(solver['levels'][0]['furthest']['of_x'], sum(p['len'] for p in SAMPLE['track']) * 40 - 60)
        self.assertLess(solver['wall_ms'], SOLVER_WALL_MS)
        self.assertNotIn('solver', r['measures']['tablet'], 'the proof of play runs once, on the computer')

    def test_a_track_the_rider_cannot_finish_in_the_time_is_not_proven_winnable(self):
        """The track is 524 tiles (37 s at the fastest speed) and the time limit the shortest the schema allows, 20 s: no input sequence reaches the flag in time. The probe fails the game
        and names the furthest point; the builder never delivers it."""
        from omni_prod.game_kit.probe import probe_html
        unit = [{'piece': 'ramp', 'len': 12, 'h': 4}, {'piece': 'flat', 'len': 30}, {'piece': 'gap', 'len': 4}, {'piece': 'flat', 'len': 30},
                {'piece': 'hill', 'len': 20, 'h': 4}, {'piece': 'flat', 'len': 30}, {'piece': 'bumps', 'len': 16}, {'piece': 'flat', 'len': 30}]
        d = broken(lambda d: d.update(track=[{'piece': 'flat', 'len': 8}] + unit * 3, time_limit_s=20))   # 524 tiles: 37 s at top speed
        validate(d)
        r = probe_html(build_html(d), d)
        found = [f for f in r['findings'] if f['kind'] == 'not_proven_winnable']
        self.assertEqual(len(found), 1, r['findings'])
        self.assertIn('level 1', found[0]['message'])
        self.assertIn('of_x', found[0]['message'])
        self.assertFalse(r['ok'])
        self.assertFalse(r['measures']['computer']['solver']['levels'][0]['won_by_solver'])

    def test_no_camera_shake_under_reduced_motion(self):
        """prefers-reduced-motion: the camera shakes on a trick, a landing and a crash; for a player who asked for less motion it
        never moves. The same run shakes with no preference."""
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        js = """() => { const g = window.__game; g.begin(); let top = 0, crashed = false;
          // holding only gas: the first gap is a crash, and the run goes on to land and crash again
          for (let i = 0; i < 400 && g.state().status === 'playing'; i++) { g.play(['right'], 3); top = Math.max(top, g.layer.shake());
            if (g.layer.snapshot().crashes > 0) crashed = true; }
          return { top: top, crashed: crashed }; }"""
        out = {}
        with tempfile.TemporaryDirectory() as tmp, _chromium()() as p:
            browser = _launch(p)
            try:
                for mode in ('reduce', 'no-preference'):
                    page, errors = self.open_page(browser, tmp, reduced_motion=mode)
                    out[mode] = page.evaluate(js)
                    self.assertEqual(errors, [])
            finally:
                browser.close()
        self.assertTrue(out['no-preference']['crashed'], out)
        self.assertGreaterEqual(out['no-preference']['top'], 7, 'the test cannot tell: with no preference the camera must shake')
        self.assertEqual(out['reduce']['top'], 0, out)

    def test_points_stay_plus_then_number_inside_right_to_left_text(self):
        """The floating "+300" drawn under dir=rtl looks exactly like "+300" drawn left to right (it was "300+")."""
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        js = """() => { const f = window.__game.layer.pointsText;
          function img(text, dir) { const c = document.createElement('canvas'); c.width = 200; c.height = 60;
            const x = c.getContext('2d'); x.font = '900 40px sans-serif'; x.direction = dir; x.textAlign = 'center';
            x.textBaseline = 'middle'; x.fillStyle = '#000'; x.fillText(text, 100, 30); return Array.from(x.getImageData(0, 0, 200, 60).data).join(); }
          const want = img('+300', 'ltr');
          return { fixed: img(f(300), 'rtl') === want, naive: img('+300', 'rtl') === want }; }"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'index.html'
            path.write_text(build_html(SAMPLE), encoding='utf-8')
            with _chromium()() as p:
                browser = _launch(p)
                try:
                    page = browser.new_page()
                    page.goto(path.as_uri())
                    page.wait_for_function('() => window.__game && window.__game.layer')
                    r = page.evaluate(js)
                finally:
                    browser.close()
        self.assertFalse(r['naive'], 'the test cannot tell: plain "+300" already renders the same under rtl')
        self.assertTrue(r['fixed'], 'the points text renders differently from "+300" under rtl')


if __name__ == '__main__':
    unittest.main()
