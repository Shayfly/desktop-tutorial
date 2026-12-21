"""The free-form game kit and its probe, in a real Chromium (omni_prod/game_free). Browser-only: runs in browser-python's `game-free` job,
where a skip fails (v24-ci has no Chromium).

 - both reference games (a ski slalom and a penalty shoot-out: two different games written against the kit) pass the probe on a computer, a
   phone and a phone sideways, and fill the screen both ways round;
 - every fault the probe exists to catch is planted in a page and must be reported: a game that reads the clock, one that ignores every
   input, one that draws nothing, one that throws, one with no way to play on a phone, one that is too slow, a page with no game at all.
Mutations: tests/negative_controls/game_free.json (browser)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright  # noqa: F401
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {n: (ROOT / f'omni_prod/game_free/samples/{n}.js').read_text(encoding='utf-8') for n in ('ski', 'penalty', 'hero')}
TITLES = {'ski': 'מורד הקרח', 'penalty': 'דו-קרב פנדלים', 'hero': 'סופר גיבור'}
PHOTO = b'\x89PNG\r\n\x1a\n' + bytes.fromhex('0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5f645400000000049454e44ae426082')   # a 1x1 PNG


def game(update='', draw="c.fillStyle = g.theme.accent; c.fillRect(g.state.x, 100, 80, 80);", extra='controls: { pointer: "drag" },', init='g.state.x = 50;'):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, "
            + extra + " init: function (g) { " + init + " }, update: function (g, dt, input) { " + update + " }, draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); " + draw + " } });")


def raw(code):
    """The page of `code` with the guard bypassed: the probe must catch these even when the guard did not."""
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        return assemble.build_page(code, title='t', lang='en')


DECLARES = ("g.play = { x: 0, y: 0, w: g.W, h: g.H }; if (g.state && typeof g.state.x === 'number') g.track(g.state, ['x']); ")


def declared(code):
    """Test scaffolding: most fixture games below are about something else (the clock, the save, the end screen), so they declare the whole canvas as their playing area and `g.state.x` as
    what moves, as a game written for the prompt does (omni_prod/game_free/prompt.py THE PLAYING AREA). A fixture that declares its own g.play is left as it is."""
    if 'g.play' in code or 'update: function (g, dt, input) {' not in code:
        return code
    return code.replace('update: function (g, dt, input) {', 'update: function (g, dt, input) { ' + DECLARES, 1)


_raw_undeclared = raw


def raw(code, declare=True):          # noqa: F811  -- the same page, with the declarations of the scaffolding above unless declare=False
    return _raw_undeclared(declared(code) if declare else code)


def kinds(result):
    broken = [f for f in result['findings'] if f['message'].startswith(P.PROBE_FAILED)]
    assert not broken, f'the probe itself failed, which proves nothing about the game: {broken}'
    return {f['kind'] for f in result['findings']}


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheReferenceGamesPassTheProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {n: P.probe_html(assemble.build_page(c, title=TITLES[n], lang='he')) for n, c in SAMPLES.items()}
        cls.hero_photo = P.probe_html(assemble.build_page(SAMPLES['hero'], title='h', lang='he', photos=('assets/148ai-photo-1.png',)), files={'assets/148ai-photo-1.png': PHOTO})

    def test_both_pass_with_no_finding(self):
        for n, r in self.results.items():
            self.assertEqual(r['findings'], [], n)
            self.assertTrue(r['ok'], n)

    def test_each_fills_the_screen_in_every_orientation_and_reads_on_a_phone(self):
        for n, r in self.results.items():
            for where, m in r['measures'].items():
                self.assertGreaterEqual(m['area'], 0.99, (n, where))
                self.assertGreaterEqual(m['stats']['hudPx'], 14, (n, where))
                self.assertGreaterEqual(m['fps'], 30, (n, where))

    def test_input_changes_the_picture_and_the_games_differ_in_how_they_are_played(self):
        got = {n: tuple(r['measures']['computer']['inputs_that_change_the_picture']) for n, r in self.results.items()}
        self.assertTrue(all(got.values()), got)
        self.assertGreaterEqual(len(set(got.values())), 2, 'different games answer different inputs')

    def test_the_hero_game_with_a_customers_picture_passes_and_draws_it(self):
        self.assertEqual(self.hero_photo['findings'], [])
        ph = self.hero_photo['measures']['computer']['photos']
        self.assertEqual((ph['declared'], ph['loaded']), (1, 1))
        self.assertGreater(ph['draws'], 0)

    def test_a_game_that_ends_under_a_simple_bot_shows_its_end_screen(self):
        ended = 0
        for n, r in self.results.items():
            bot = r['measures']['computer']['bot']          # a measure, not a promise: a long level need not end under a bot that knows nothing
            self.assertIn(bot['status'], ('won', 'lost', 'playing'), n)
            if bot['status'] != 'playing':
                ended += 1
                self.assertTrue(bot['end_screen'], n)
        self.assertGreaterEqual(ended, 2, 'the ski and the penalty games end under the bot')


def pitch_game(*, controls, update, play='g.play = { x: 0, y: 0, w: g.W, h: g.H };', track='g.track(g.state.p);', draw_ui='', draw_extra=''):
    """A game for the real-controls checks: one player (g.state.p) that `update` moves, a playing area, controls. Nothing is declared unless the arguments say so."""
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, "
            "controls: " + controls + ", init: function (g) { g.state.p = { x: 100, y: 100 }; " + track + " }, "
            "update: function (g, dt, input) { " + play + " var p = g.state.p; " + update + " }, "
            "draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); c.fillStyle = '#ffcc00'; c.fillRect(g.state.p.x - 20, g.state.p.y - 20, 40, 40); " + draw_extra + " }, "
            "drawUI: function (g, c) { " + draw_ui + " } });")


MOVES = 'p.x += input.x * 3; p.y += input.y * 3;'
STICK = "{ move: 'stick', buttons: [{ name: 'action', label: 'A', aria: 'jump' }] }"
DPAD = "{ move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'jump' }] }"
UPRIGHT_AND_SIDEWAYS = ('phone', 'phone_sideways')
REAL_KINDS = {'play_not_declared', 'play_area_small', 'player_not_tracked', 'controls_dead', 'controls_overlap', 'fake_controls'}


BROWSER_ONLY = unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')        # the same condition as the classes above, named once for this class


@BROWSER_ONLY
class TheRealControlsAndTheRealPlayAreaAreChecked(unittest.TestCase):
    """The owner built a football game and got a pitch a sixth of the screen wide and a joystick that did nothing, after "all checks passed": the probe checked the kit, not what the
    model drew. The playing area is DECLARED (g.play) and measured; a real finger touches the stick, every button and the game, and what the game declared it moves (g.track) must move."""

    def probe(self, code, passes=UPRIGHT_AND_SIDEWAYS):
        r = P.probe_html(raw(code, declare=False), passes=passes, bot=False)
        kinds(r)
        return r

    def real(self, r):
        return [f for f in r['findings'] if f['kind'] in REAL_KINDS]

    def test_a_game_whose_stick_and_button_move_what_it_declared_passes_with_a_real_finger(self):
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;'), passes=('computer',) + UPRIGHT_AND_SIDEWAYS)
        self.assertEqual(self.real(r), [])
        touched = {row['control'] for row in r['measures']['phone']['real_touch']}
        self.assertEqual(touched, {'stick', 'button jump'}, 'the stick and the button were both touched')
        self.assertTrue(all(row['moved'] for row in r['measures']['phone']['real_touch']))

    def test_the_action_button_is_not_on_top_of_the_joystick(self):
        # found by the real touch: with a stick and a button the button used to sit at the LEFT, on the joystick, and a thumb on the stick pressed it ("the joystick does nothing")
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;'), passes=UPRIGHT_AND_SIDEWAYS)
        self.assertNotIn('controls_overlap', kinds(r))
        page = raw(pitch_game(controls=STICK, update=MOVES), declare=False)
        covered = page.replace('.padside.right{margin-left:auto}', '')
        self.assertNotEqual(page, covered, 'the rule being removed exists')
        bad = [f for f in P.probe_html(covered, passes=('phone',), bot=False)['findings'] if f['kind'] == 'controls_overlap']
        self.assertTrue(bad)
        self.assertIn('הג\'ויסטיק', bad[0]['customer'])

    def test_a_modifier_button_is_judged_held_together_with_a_move(self):
        update = MOVES.replace('* 3', '* (input.action2 ? 6 : 3)')
        r = self.probe(pitch_game(controls="{ move: 'lr', buttons: [{ name: 'action2', label: 'R', aria: 'run' }] }", update=update))
        self.assertEqual(self.real(r), [])

    def test_a_stick_that_moves_nothing_is_controls_dead_and_the_customer_is_told_plainly(self):
        r = self.probe(pitch_game(controls=STICK, update='p.x += 0.5;'))
        dead = [f for f in r['findings'] if f['kind'] == 'controls_dead']
        self.assertTrue(dead)
        self.assertIn('stick', dead[0]['message'])
        self.assertIn('המשחק לא מגיב לשליטה', dead[0]['customer'])
        self.assertNotRegex(dead[0]['customer'], r'[A-Za-z]', 'plain Hebrew, no jargon')

    def test_direction_buttons_that_are_not_read_are_controls_dead(self):
        r = self.probe(pitch_game(controls="{ move: 'dpad' }", update=''), passes=('phone',))
        self.assertIn('controls_dead', kinds(r))
        self.assertIn('direction buttons left', [f for f in r['findings'] if f['kind'] == 'controls_dead'][0]['message'])

    def test_an_action_button_with_no_reaction_at_the_start_is_a_warning_not_a_refusal(self):
        # the coordinator's rule (review 3 of #817): a kick that works only near the ball is a working button; the evidence carries the warning, the build is not refused
        r = self.probe(pitch_game(controls=STICK, update=MOVES), passes=('phone',))
        self.assertEqual(self.real(r), [])
        self.assertIn('button jump', r['measures']['phone']['control_warnings'][0])

    def test_a_game_that_declares_nothing_it_moves_is_player_not_tracked(self):
        r = self.probe(pitch_game(controls=STICK, update=MOVES, track=''), passes=('phone',))
        self.assertIn('player_not_tracked', kinds(r))
        self.assertNotIn('controls_dead', kinds(r), 'no judgement of a control the probe cannot see the effect of')

    def test_a_pitch_a_third_of_the_size_is_play_area_small_on_every_screen(self):
        small = 'g.play = { x: 10, y: 10, w: 160, h: 100 };'
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play=small), passes=('computer',) + UPRIGHT_AND_SIDEWAYS)
        where = {f['where'] for f in r['findings'] if f['kind'] == 'play_area_small'}
        self.assertEqual(where, {'computer', 'phone', 'phone_sideways'})
        self.assertIn('המגרש', [f for f in r['findings'] if f['kind'] == 'play_area_small'][0]['customer'])

    def test_a_pitch_that_fills_the_screen_from_g_w_and_g_h_passes_on_every_screen(self):
        pitch = 'g.play = { x: 0, y: 0, w: g.W, h: g.H - g.safe.bottom };'
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play=pitch), passes=('computer',) + UPRIGHT_AND_SIDEWAYS)
        self.assertEqual(self.real(r), [])
        for where, m in r['measures'].items():
            self.assertGreaterEqual(m['play']['share'], P.MIN_PLAY_AREA, where)

    def test_a_pitch_that_sticks_out_of_the_canvas_does_not_count(self):
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play='g.play = { x: -g.W, y: 0, w: g.W * 3, h: g.H };'), passes=('computer',))
        self.assertIn('play_area_small', kinds(r))

    def test_a_game_that_never_declares_the_playing_area_is_play_not_declared(self):
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play=''), passes=('computer',))
        self.assertIn('play_not_declared', kinds(r))

    def test_the_model_is_told_what_to_add_with_an_example_through_the_real_repair_path(self):
        # the real probe's finding, through the executor's own report and the repairer's own message to the model: the declarations are required, so a model that forgot them must be told exactly what to write
        from omni_prod.game_free import builder as B
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play='', track=''), passes=('phone',))
        report = B.FreeProbeExecutor._report(object.__new__(B.FreeProbeExecutor), dict(r, ok=False))
        by_kind = {f.message.split(' ')[0]: f.message for f in report.failures}
        self.assertIn('g.play = { x: 0, y: 0, w: g.W, h: g.H - g.safe.bottom };', by_kind['play_not_declared'])
        self.assertIn('g.track(g.state.player);', by_kind['player_not_tracked'])
        for message in by_kind.values():
            self.assertLess(len(message), 700, 'the repairer cuts a message at 700 characters: the example must survive')

    # ---- the second review of #817: the same game must get the same verdict every time, a strip is not a board, a board under the HUD is
    SHOOTER = ('var B = g.state.bul = g.state.bul || []; ' + MOVES + ' if (input.pressed("action")) B.push({ x: p.x, y: p.y }); B.forEach(function (b) { b.y -= 40; }); '
               'g.state.bul = B.filter(function (b) { return b.y > -20; });')
    SHOTS = 'c.fillStyle = "#f00"; (g.state.bul || []).forEach(function (b) { c.fillRect(b.x, b.y, 6, 16); });'

    def test_a_shot_that_has_left_the_screen_by_the_end_still_counts_and_the_verdict_is_the_same_six_times(self):
        # the review found a shooter refused in 4 runs of 6 sideways: the shot was gone before the end of the hold, and the end was all that was compared
        code = pitch_game(controls="{ move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'fire' }] }", update=self.SHOOTER, draw_extra=self.SHOTS)
        for n in range(6):
            r = self.probe(code, passes=('phone_sideways',))
            self.assertEqual(self.real(r), [], f'run {n + 1}')
            self.assertNotIn('control_warnings', r['measures']['phone_sideways'], f'run {n + 1}: the shot was seen, so the button is not even warned about')

    def test_a_button_with_no_reaction_is_warned_about_every_time_and_never_refused(self):
        for n in range(6):
            r = self.probe(pitch_game(controls=STICK, update=MOVES), passes=('phone',))
            self.assertEqual(self.real(r), [], f'run {n + 1}')
            self.assertIn('button jump', r['measures']['phone']['control_warnings'][0], f'run {n + 1}')

    def test_a_strip_across_the_screen_is_not_a_board(self):
        strip = 'g.play = { x: 0, y: g.H * 0.5, w: g.W, h: g.H * 0.26 };'
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play=strip), passes=('phone',))
        self.assertIn('play_area_small', kinds(r))

    def test_a_square_board_that_takes_most_of_the_height_under_the_hud_is_not_refused(self):
        board = 'var side = Math.min(g.W * 0.92, g.H * 0.8); g.play = { x: (g.W - side) / 2, y: g.H * 0.15, w: side, h: side };'
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play=board), passes=('computer',) + UPRIGHT_AND_SIDEWAYS)
        self.assertEqual(self.real(r), [])

    # ---- what a game that works must never be refused for (the review of #817 found five of six good games refused)
    def test_an_action_that_changes_only_what_nobody_tracks_is_alive_because_the_picture_changed(self):
        shots = pitch_game(controls=STICK, update=MOVES + ' if (input.action) g.state.n = (g.state.n || 0) + 1;', draw_extra='c.fillStyle = "#f00"; c.fillRect(10, 10, 4 * (g.state.n || 0), 20);')
        r = self.probe(shots, passes=('phone',))
        self.assertEqual(self.real(r), [])
        self.assertNotIn('control_warnings', r['measures']['phone'], 'the picture changed: not even a warning')

    def test_a_platformer_whose_down_button_does_nothing_is_not_refused_for_it(self):
        r = self.probe(pitch_game(controls="{ move: 'dpad' }", update='p.x += input.x * 3; if (input.up) p.y -= 3;'), passes=('phone',))
        self.assertEqual(self.real(r), [])

    def test_a_square_board_that_spans_the_screen_is_not_refused_for_its_area(self):
        # 0.8 of the short side (2026-12-20, #839): measured between the kit's bands a board of 0.92 meets the 45% on its own; 0.8 needs the square-board rule (38% of a computer's
        # screen, 30% of a phone's upright, 30% of a phone's sideways, where it needs the floor's own square-board rule)
        board = 'var side = Math.min(g.W, g.H) * 0.8; g.play = { x: (g.W - side) / 2, y: (g.H - side) / 2, w: side, h: side };'
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;', play=board), passes=('computer',) + UPRIGHT_AND_SIDEWAYS)
        self.assertEqual(self.real(r), [])

    def test_two_circles_that_move_are_a_wheel_not_a_joystick(self):
        wheel = "var x = 60 + (g.steps % 50); c.strokeStyle = '#fff'; c.beginPath(); c.arc(x, g.H - 150, 50, 0, 7); c.stroke(); c.beginPath(); c.arc(x, g.H - 150, 22, 0, 7); c.stroke();"
        r = self.probe(pitch_game(controls="{ pointer: 'tap' }", update='if (input.pointer.justDown && input.pointer.y < g.H * 0.5) p.x += 2;', draw_ui=wheel), passes=('phone',))
        self.assertEqual(self.real(r), [])

    def test_a_game_that_starts_after_a_countdown_is_given_the_time_before_a_control_is_called_dead(self):
        update = 'if (g.time > 1.5) { ' + MOVES + ' if (input.action) p.y -= 2; }'
        self.assertEqual(self.real(self.probe(pitch_game(controls=STICK, update=update), passes=('phone',))), [])

    def test_a_stick_that_moves_the_player_by_a_hair_is_still_controls_dead(self):
        r = self.probe(pitch_game(controls=STICK, update='p.x += input.x * 0.01; p.y += input.y * 0.01; if (input.action) p.y -= 2;'), passes=('phone',))
        self.assertIn('stick', [f for f in r['findings'] if f['kind'] == 'controls_dead'][0]['message'])

    def test_a_fake_control_is_named_with_its_place_on_the_screen(self):
        arrows = "var t = g.gfx.text; t(c, '◀', 60, g.H - 130, { size: 40 });"
        r = self.probe(pitch_game(controls="{ pointer: 'tap' }", update='', draw_ui=arrows), passes=('phone',))
        self.assertRegex([f for f in r['findings'] if f['kind'] == 'fake_controls'][0]['message'], r'at \(\d+, \d+\) px')

    def test_a_joystick_drawn_on_the_canvas_with_no_controls_move_is_fake_controls(self):
        stick = "c.strokeStyle = '#fff'; c.beginPath(); c.arc(90, g.H - 160, 52, 0, 7); c.stroke(); c.fillStyle = '#fff'; c.beginPath(); c.arc(90, g.H - 160, 22, 0, 7); c.fill();"
        r = self.probe(pitch_game(controls="{ pointer: 'tap' }", update='', draw_ui=stick), passes=('phone',))
        fake = [f for f in r['findings'] if f['kind'] == 'fake_controls']
        self.assertTrue(fake)
        self.assertIn('drawn stick', fake[0]['message'])
        self.assertIn('מצוירים', fake[0]['customer'])

    def test_arrows_drawn_on_the_canvas_that_nothing_reads_are_fake_controls(self):
        arrows = "gfx_t = g.gfx.text; gfx_t(c, '◀', 60, g.H - 130, { size: 40 }); gfx_t(c, '▶', 160, g.H - 130, { size: 40 });".replace('gfx_t = ', 'var gfx_t = ')
        r = self.probe(pitch_game(controls="{ pointer: 'tap' }", update='', draw_ui=arrows), passes=('phone',))
        self.assertIn('fake_controls', kinds(r))

    def test_a_joystick_drawn_and_read_through_the_pointer_is_a_real_control(self):
        stick = "c.strokeStyle = '#fff'; c.beginPath(); c.arc(90, g.H - 160, 52, 0, 7); c.stroke(); c.fillStyle = '#fff'; c.beginPath(); c.arc(90, g.H - 160, 22, 0, 7); c.fill();"
        own = 'if (input.pointer.down) { p.x += (input.pointer.x - 90) * 0.05; p.y += (input.pointer.y - (g.H - 160)) * 0.05; }'
        r = self.probe(pitch_game(controls="{ pointer: 'drag' }", update=own, draw_ui=stick), passes=('phone',))
        self.assertEqual(self.real(r), [])

    # ---- two fingers at once: the thumb that steers and the one that presses (controls_not_simultaneous, a warning only) -------------------------------------------------------------------
    def simultaneous(self, r, where='phone'):
        return [w for w in r['measures'][where].get('control_warnings', []) if w.startswith('controls_not_simultaneous')]

    def test_a_press_that_does_not_stop_the_steering_is_not_warned_about(self):
        r = self.probe(pitch_game(controls=STICK, update=MOVES + ' if (input.action) p.y -= 2;'), passes=('phone',))
        self.assertEqual(self.simultaneous(r), [])
        self.assertEqual(self.real(r), [])
        held = r['measures']['phone'].get('simultaneous')
        self.assertTrue(held and held[0]['moved'] >= held[0]['needs'], held)

    def test_a_press_that_stops_the_steering_is_a_warning_and_never_a_refusal(self):
        r = self.probe(pitch_game(controls=STICK, update='if (!input.action) { ' + MOVES + ' } else { p.y -= 0.0001; }'), passes=('phone',))
        warned = self.simultaneous(r)
        self.assertEqual(len(warned), 1, warned)
        self.assertIn('button jump', warned[0])
        self.assertIn('stopped the movement', warned[0])
        self.assertEqual(self.real(r), [], 'a warning only: no finding of the real-controls kinds, so no refusal and no repair round')
        self.assertNotIn('controls_not_simultaneous', kinds(r), 'never a finding of its own: a warning is evidence, not a refusal')

    # ---- direction buttons with an action button: the d-pad's thumb and the one that presses -------------------------------------------------------------------------------------------
    def test_a_dpad_and_an_action_button_both_fit_on_a_phone_held_upright(self):
        # found by #823: the kit laid the d-pad as a row of four 72 px buttons, and the action button after it ended at 434 px on a 390 px phone (no_touch_controls: outside the screen)
        r = self.probe(pitch_game(controls=DPAD, update=MOVES + ' if (input.action) p.y -= 2;'), passes=UPRIGHT_AND_SIDEWAYS)
        self.assertNotIn('no_touch_controls', kinds(r), r['findings'])
        self.assertEqual(self.real(r), [])

    def test_a_dpad_game_whose_button_jumps_while_moving_is_not_warned_about(self):
        r = self.probe(pitch_game(controls=DPAD, update=MOVES + ' if (input.action) p.y -= 2;'), passes=('phone',))
        self.assertEqual(self.simultaneous(r), [])
        self.assertEqual(self.real(r), [])
        held = r['measures']['phone'].get('simultaneous')
        self.assertTrue(held and held[0]['control'].startswith('direction button ') and held[0]['moved'] >= held[0]['needs'], held)
        self.assertNotIn('simultaneous_skipped', r['measures']['phone'])

    def test_a_dpad_game_whose_button_stops_the_movement_is_a_warning_and_never_a_refusal(self):
        r = self.probe(pitch_game(controls=DPAD, update='if (!input.action) { ' + MOVES + ' } else { p.y -= 0.0001; }'), passes=('phone',))
        warned = self.simultaneous(r)
        self.assertEqual(len(warned), 1, warned)
        self.assertIn('button jump together with direction button', warned[0])
        self.assertIn('stopped the movement', warned[0])
        self.assertEqual(self.real(r), [], 'a warning only: no finding of the real-controls kinds, so no refusal and no repair round')
        self.assertNotIn('controls_not_simultaneous', kinds(r), 'never a finding of its own: a warning is evidence, not a refusal')

    def test_a_dead_dpad_is_controls_dead_and_is_not_also_blamed_on_the_button(self):
        r = self.probe(pitch_game(controls=DPAD, update='p.x += 0.5; if (input.action) p.y -= 2;'), passes=('phone',))
        dead = [f for f in r['findings'] if f['kind'] == 'controls_dead']
        self.assertEqual(len(dead), 1, r['findings'])
        self.assertIn('direction buttons', dead[0]['message'])
        self.assertNotIn('button jump', dead[0]['message'], 'the action button works: only the d-pad is dead')
        self.assertEqual(self.simultaneous(r), [])
        self.assertIn('direction button', r['measures']['phone']['simultaneous_skipped'])
        self.assertIn('under twice the threshold', r['measures']['phone']['simultaneous_skipped'])

    def test_the_direction_button_held_is_the_one_that_moved_not_the_first(self):
        # only "down" moves the player: the finger that steers must be the button that moved the most, not the first of the row (left)
        r = self.probe(pitch_game(controls=DPAD, update='p.y += Math.max(0, input.y) * 3; if (input.action) p.x -= 2;'), passes=('phone',))
        held = r['measures']['phone'].get('simultaneous')
        self.assertTrue(held, r['measures']['phone'].get('simultaneous_skipped'))
        self.assertTrue(held[0]['control'].startswith('direction button down with button jump'), held)

    def test_a_game_played_by_pointer_only_is_not_tried_with_two_fingers(self):
        r = self.probe(pitch_game(controls="{ pointer: 'drag', buttons: [{ name: 'action', label: 'A', aria: 'jump' }] }", update='if (input.pointer && input.pointer.down) { p.x = input.pointer.x; p.y = input.pointer.y; } if (input.action) p.y -= 2;'), passes=('phone',))
        self.assertEqual(self.simultaneous(r), [])
        self.assertIn('no stick and no direction button', r['measures']['phone']['simultaneous_skipped'])

    # ---- the safe line: the kit promises g.safe.bottom, whatever the game keeps above it is not under an on-screen control. Found by the review of #832: the d-pad's cross rose 168 px
    # while g.safe.bottom was a fixed 124 px; now it is measured from the controls' own top edges. Every layout, upright and sideways, keeps every control on the screen and under the line.
    def test_every_control_is_on_the_screen_and_under_the_safe_line(self):
        for name, controls in LAYOUTS.items():
            for w, h in SCREENS:
                with self.subTest(layout=name, screen=f'{w}x{h}'):
                    code = pitch_game(controls=controls, update=MOVES)
                    with phone_page(w, h, code) as page:
                        got = page.evaluate(_UNDER_SAFE)
                    self.assertTrue(got['controls'], 'no control was shown')
                    for c in got['controls']:
                        self.assertGreaterEqual(c['top'], got['line'] - 0.5, f"{c['name']} rises above the safe line: {got}")
                        self.assertTrue(c['left'] >= 0 and c['right'] <= w and c['bottom'] <= h, f"{c['name']} is outside the {w}x{h} screen: {c}")

    def test_a_game_with_no_action_button_has_nothing_to_hold_together(self):
        r = self.probe(pitch_game(controls="{ move: 'stick' }", update=MOVES), passes=('phone',))
        self.assertEqual(self.simultaneous(r), [])
        self.assertNotIn('simultaneous', r['measures']['phone'])
        self.assertIn('no action button', r['measures']['phone']['simultaneous_skipped'])

    def test_a_stick_that_moves_nothing_is_not_also_blamed_on_the_button(self):
        r = self.probe(pitch_game(controls=STICK, update='p.x += 0.5;'), passes=('phone',))
        self.assertIn('controls_dead', kinds(r))
        self.assertEqual(self.simultaneous(r), [])
        self.assertIn('under twice the threshold', r['measures']['phone']['simultaneous_skipped'])


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePlantedFaultsAreAllCaught(unittest.TestCase):
    def probe(self, code, passes=('computer',), **kw):
        return P.probe_html(raw(code), passes=passes, bot=False, **kw)

    def test_a_game_that_reads_the_clock_is_not_deterministic(self):
        r = self.probe(game(update='g.state.x = 50 + Math.random() * 100; input.x;'))
        self.assertIn('nondeterministic', kinds(r))

    def test_a_game_that_ignores_every_input_is_input_ignored(self):
        r = self.probe(game(update='g.state.x = 50 + Math.sin(g.time) * 40;'))
        self.assertIn('input_ignored', kinds(r))
        self.assertNotIn('nondeterministic', kinds(r))

    def test_a_game_that_draws_nothing_is_blank(self):
        r = self.probe(game(draw='').replace("c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H);", ''))
        self.assertIn('blank_canvas', kinds(r))

    def test_a_game_that_throws_is_a_page_error(self):
        r = self.probe(game(update='if (g.steps > 20) throw new Error("boom");'))
        self.assertIn('page_error', kinds(r))
        self.assertTrue(any('boom' in f['message'] for f in r['findings']))

    def test_a_game_with_no_way_to_play_on_a_phone_is_refused_there_only(self):
        r = self.probe(game(update='g.state.x += input.x * 3;', extra=''), passes=('computer', 'phone', 'phone_sideways'))
        bad = [f for f in r['findings'] if f['kind'] == 'no_touch_controls']
        self.assertTrue(bad)
        self.assertEqual({f['where'] for f in bad}, {'phone', 'phone_sideways'})

    def test_a_keyboard_only_game_that_declares_a_pointer_does_not_pass_the_phone(self):
        # review of the free studio: on a phone only what a finger can do counts, not the keys the game reads
        code = game(update='g.state.x += input.x * 3;', extra='controls: { pointer: "tap" },')
        self.assertNotIn('input_ignored', kinds(self.probe(code)))
        r = self.probe(code, passes=('phone',))
        self.assertIn('input_ignored', kinds(r))

    def test_a_game_with_too_small_buttons_is_refused(self):
        code = game(update='g.state.x += input.x * 3;', extra='controls: { buttons: [{ name: "action", label: "x" }] },')
        self.assertNotIn('no_touch_controls', kinds(self.probe(code, passes=('phone',))))
        small = raw(code).replace('.tb.act{width:88px;height:88px', '.tb.act{width:30px;height:30px')
        self.assertIn('no_touch_controls', kinds(P.probe_html(small, passes=('phone',))))

    def test_a_slow_game_is_slow(self):
        # the cost is in draw(), which runs once per frame: each draw takes 60 ms of wall-clock time whatever the machine (a fixed amount of rasterising was
        # ~16 fps here and over 30 fps on a faster CI runner, 2026-12-15, run 49601322511), so at most ~16 frames a second
        heavy = "var t0 = performance.now(); while (performance.now() - t0 < 60) {} c.fillRect(0, 0, 10, 10);"
        r = self.probe(game(update='g.state.x = 5 + (g.steps % 7); input.x;', draw=heavy))
        self.assertIn('slow', kinds(r))

    def test_a_picture_the_game_never_draws_is_photo_unused(self):
        page = raw(game()).replace('<div id="touch" hidden></div>', '<div id="touch" hidden></div>\n<script>window.__photos = ["assets/148ai-photo-1.png"];</script>')
        self.assertIn('photo_unused', kinds(P.probe_html(page, files={'assets/148ai-photo-1.png': PHOTO}, passes=('computer',), bot=False)))

    def test_a_picture_that_is_not_an_image_is_photo_not_loaded(self):
        page = raw(game()).replace('<div id="touch" hidden></div>', '<div id="touch" hidden></div>\n<script>window.__photos = ["assets/148ai-photo-1.png"];</script>')
        self.assertIn('photo_not_loaded', kinds(P.probe_html(page, files={'assets/148ai-photo-1.png': b'not an image'}, passes=('computer',), bot=False)))

    def test_whatever_the_game_asks_the_hills_stay_in_the_upper_part_of_the_screen(self):
        for name, m in hills_seen().items():
            if m['first'] is None:
                continue                                                    # nothing drawn: the next test says so
            self.assertGreaterEqual(m['first'], 0.10, (name, m))            # never a wall from the top edge
            self.assertLessEqual(m['last'], 0.62, (name, m))                # nothing opaque in the lower part, where the player plays

    def test_the_hills_are_really_drawn_and_never_a_wall(self):
        for name, m in hills_seen().items():
            if name in ('flat', 'sunk', 'stacked'):
                continue                                                    # these only prove the fade (the flat-layer test); a flat strip is thin by design
            self.assertGreater(m['share'], 0.03, (name, 'the layer is drawn'))
            if name == 'sunken':
                self.assertLess(m['first'], 0.35, (name, 'a sunken ask is lifted into the upper part of the screen'))
                self.assertGreater(m['share'], 0.06, (name, 'and keeps a body'))
            if name == 'towering':
                self.assertGreater(m['share'], 0.10, (name, 'a towering ask is capped to a hill with a real body, not a thin sliver'))
                self.assertLess(m['first'], 0.25, (name, 'and it stays in the upper part of the screen'))
            self.assertLess(m['share'], 0.30, (name, 'and it is not a wall'))

    def test_an_end_card_that_says_stage_3_of_2_is_found(self):
        r = ending_probe('שלב 3 / 2')
        self.assertIn('counter_out_of_range', kinds(r))
        self.assertEqual(r['measures']['computer']['bot']['status'], 'lost')

    def test_an_honest_counter_is_not_a_finding(self):
        self.assertNotIn('counter_out_of_range', kinds(ending_probe('שלב 2 / 3')))

    def test_a_hebrew_end_card_shows_the_counter_left_to_right(self):
        """Inside right-to-left text a spaced slash flips the two numbers ("2 / 3" shows as "3 / 2"): the kit isolates every counter, and the probe reads what is shown."""
        for text, expect_left in (('שלב 2 / 3', '2'), ('שלב 3 / 2', '3'), ('גל 1 / 5', '1')):
            rows = ending_rows(text)
            self.assertEqual(len(rows), 1, (text, rows))
            left = rows[0]['a'] if rows[0]['left_first'] else rows[0]['b']
            self.assertEqual(left, expect_left, (text, rows))

    def test_a_counter_drawn_on_the_canvas_is_isolated_and_checked(self):
        honest = canvas_probe("c.fillText('גל 1 / 5', 40, 40);")
        self.assertNotIn('counter_out_of_range', kinds(honest))
        self.assertTrue(any('\u2066' in t for t in honest['measures']['computer']['counters']), honest['measures']['computer'])
        self.assertIn('counter_out_of_range', kinds(canvas_probe("c.fillText('wave 5 / 1', 40, 40);")))
        self.assertNotIn('counter_out_of_range', kinds(canvas_probe("c.fillText('Score 150/100', 40, 40);")))

    def test_a_counter_before_a_full_stop_is_isolated_and_judged_as_shown(self):
        """The full stop after the counter ("הגעת לשלב 2 / 3.") used to keep it from being isolated: it showed as "3 / 2" and the honest card was flagged."""
        rows = ending_rows('הגעת לשלב 2 / 3.')
        self.assertEqual(len(rows), 1, rows)
        self.assertTrue(rows[0]['left_first'], rows)
        self.assertNotIn('counter_out_of_range', kinds(ending_probe('הגעת לשלב 2 / 3.')))
        self.assertIn('counter_out_of_range', kinds(ending_probe('הגעת לשלב 3 / 2.')))
        self.assertNotIn('counter_out_of_range', kinds(canvas_probe("c.fillText('גל 1 / 5.', 40, 40);")))
        self.assertIn('counter_out_of_range', kinds(canvas_probe("c.fillText('wave 5 / 1.', 40, 40);")))

    def test_what_is_shown_decides_when_the_kit_could_not_isolate_the_counter(self):
        """A right-to-left mark between the number and the slash defeats the kit's isolate: the logical text says "2 / 3" and the screen shows "3 / 2"; the probe judges the screen."""
        rows = ending_rows('שלב 2\u200f / 3')
        self.assertEqual(len(rows), 1, rows)
        self.assertFalse(rows[0]['left_first'], rows)
        self.assertIn('counter_out_of_range', kinds(ending_probe('שלב 2\u200f / 3')))

    def test_the_stat_boxes_of_the_end_card_show_a_counter_left_to_right(self):
        rows = ending_rows('lost', stat="g.stat('x', '2 / 3');")
        self.assertEqual([r['a'] for r in rows if r['left_first']], ['2'], rows)

    def test_a_counter_drawn_with_strokeText_alone_is_isolated_and_recorded(self):
        r = canvas_probe("c.strokeText('גל 1 / 5', 40, 40);")
        self.assertTrue(any('\u2066' in t for t in r['measures']['computer']['counters']), r['measures']['computer'])

    def test_many_counters_are_never_dropped_silently(self):
        coins = canvas_probe("for (var i = 0; i < 70; i++) c.fillText('coins ' + i + ' / 100', 40, 40 + i); c.fillText('wave 5 / 1', 40, 20);")
        self.assertIn('counter_out_of_range', kinds(coins))                      # 70 other counters (no step word) do not hide the wrong one
        many = canvas_probe("for (var i = 0; i < 70; i++) c.fillText('wave ' + (i % 5 + 1) + ' of ' + i + ' / ' + (i + 100), 40, 40 + i);")
        self.assertIn('counter_unchecked', kinds(many))

    def test_word_counters_on_the_canvas_are_checked_too(self):
        for text in ('גל 5 מתוך 1', 'wave 5 of 1'):
            self.assertIn('counter_out_of_range', kinds(canvas_probe(f"c.fillText('{text}', 40, 40);")), text)
        self.assertNotIn('counter_out_of_range', kinds(canvas_probe("c.fillText('גל 1 מתוך 5', 40, 40);")))

    def test_a_joystick_is_visible_at_rest_on_a_phone_and_floats_under_the_finger(self):
        for w, h in ((844, 390), (390, 844)):
            with phone_page(w, h, STICK_GAME) as page:
                rest = page.evaluate(P._STICK_VISIBLE)
                self.assertTrue(rest, (w, h, 'the joystick is shown before any touch'))
                before = page.evaluate("() => { const r = document.querySelector('.stick').getBoundingClientRect(); return [r.left, r.top]; }")
                page.touchscreen.tap(60, 60)               # a tap under the thumb zone keeps it visible
                page.evaluate("() => document.getElementById('game').dispatchEvent(new PointerEvent('pointerdown', { clientX: 90, clientY: 120, pointerId: 7, bubbles: true }))")
                moved = page.evaluate("() => { const r = document.querySelector('.stick').getBoundingClientRect(); return [r.left, r.top]; }")
                self.assertNotEqual(before, moved, (w, h, 'it floats under the finger'))
                page.evaluate("() => document.getElementById('game').dispatchEvent(new PointerEvent('pointerup', { clientX: 90, clientY: 120, pointerId: 7, bubbles: true }))")
                self.assertTrue(page.evaluate(P._STICK_VISIBLE), (w, h, 'and comes back to rest when it is let go'))

    def test_a_stick_only_game_keeps_the_world_clear_of_the_joystick_at_rest(self):
        """With no buttons the kit used to reserve nothing at the bottom, and the joystick now shown at rest (112 px plus its margin) covered the game."""
        for w, h in ((844, 390), (390, 844)):
            with phone_page(w, h, STICK_GAME) as page:
                st = page.evaluate('() => window.__studio.stats()')
                self.assertGreaterEqual(st['safe']['bottom'] * st['scale'], 140, (w, h, st['safe'], st['scale']))
                # a phone with a home bar: the joystick at rest stands above the bottom inset, so the world reserves that inset as well
                page.evaluate("() => { document.getElementById('studio-safe-probe').style.paddingBottom = '34px'; window.dispatchEvent(new Event('resize')); }")
                st = page.evaluate('() => window.__studio.stats()')
                self.assertGreaterEqual(st['safe']['bottom'] * st['scale'], 34 + 132 - 1, (w, h, 'with a 34 px inset', st['safe'], st['scale']))

    def test_the_canvas_covers_the_window_on_a_phone_both_ways_and_after_a_turn_with_no_resize_event(self):
        for w, h in ((844, 390), (390, 844)):
            with phone_page(w, h, STICK_GAME) as page:
                box = page.evaluate(P._CANVAS_BOX)
                self.assertGreaterEqual(box['cw'] * box['ch'] / (box['vw'] * box['vh']), 0.97, (w, h, box))
        with phone_page(390, 844, STICK_GAME) as page:
            # the phone turned, the page was not told (no resize event yet, or a stale size): the next frame must fit it
            page.evaluate("() => { Object.defineProperty(window, 'innerWidth', { get: () => 844, configurable: true }); Object.defineProperty(window, 'innerHeight', { get: () => 390, configurable: true }); }")
            page.wait_for_timeout(400)
            self.assertEqual(page.evaluate("() => document.getElementById('game').style.width"), '844px')
            self.assertEqual(page.evaluate("() => document.getElementById('game').style.height"), '390px')

    def test_a_canvas_that_covers_half_of_the_window_is_a_small_play_area(self):
        """What the player sees is measured, not only the world the kit declares: a canvas drawn at half the window's height is a strip."""
        with mock.patch.object(assemble, 'check_code', lambda c: []):
            page_html = assemble.build_page(STICK_GAME, title='t', lang='he')
        broken = page_html.replace("canvas.style.height = ch + 'px';", "canvas.style.height = (ch / 2) + 'px';")
        self.assertNotEqual(broken, page_html)
        r = P.probe_html(broken, passes=('computer',), bot=False)
        self.assertIn('play_area_small', kinds(r), r['findings'])
        self.assertLess(r['measures']['computer']['canvas_cover'], 0.6)
        self.assertNotIn('play_area_small', kinds(P.probe_html(page_html, passes=('computer',), bot=False)))

    def test_studio_counter_is_the_left_to_right_text(self):
        self.assertEqual(canvas_value('Studio.counter(2, 3)'), '\u20662 / 3\u2069')

    def test_flat_and_stacked_hills_fade_out_before_the_play_area(self):
        for name in ('flat', 'sunk', 'stacked'):
            m = hills_seen()[name]
            self.assertLessEqual(m['last'], 0.62, (name, m))

    def test_the_floor_is_painted_with_depth_and_stays_inside_its_band(self):
        """Studio.art.floor on a pure green screen (an owner's build, 2026-12-21: the ground was one flat blue band with thin diagonals): the band holds many
        distinct colours, gets darker toward the viewer, and nothing outside it is touched."""
        m = floor_seen()
        self.assertEqual(m['above'], 0, m)
        self.assertEqual(m['below'], 0, m)
        self.assertGreater(m['colours'], 60, m)
        self.assertGreater(m['darkening'], 25, m)

    def test_the_lamp_is_drawn_with_an_outline_and_a_glow_not_as_a_bare_bar(self):
        m = lamp_seen()
        self.assertGreater(m['ink'], 40, m)
        self.assertGreater(m['glow'], 3000, m)

    def test_a_page_with_no_game_is_no_studio(self):
        r = self.probe(game().replace('Studio.game(', 'var unused = (').replace('});', '});'))
        self.assertIn('no_studio', kinds(r))


FLOOR_JS = """() => { const cv = document.getElementById('game'), c = cv.getContext('2d'), w = cv.width, h = cv.height, d = c.getImageData(0, 0, w, h).data, top = Math.round(h * 0.5), bot = Math.round(h * 0.9);
  const green = (i) => d[i] === 0 && d[i + 1] === 255 && d[i + 2] === 0; let above = 0, below = 0, seen = new Set(); const lum = (y) => { let s = 0, n = 0; for (let x = 0; x < w; x += 4) { const i = (y * w + x) * 4; s += d[i] + d[i + 1] + d[i + 2]; n++; } return s / n / 3; };
  for (let y = 0; y < h; y++) for (let x = Math.round(w * 0.15); x < w * 0.85; x += 2) { const i = (y * w + x) * 4; if (y < h * 0.2 || y > h * 0.97) continue; if (y < top - 1 || y > bot + 1) { if (!green(i)) { if (y < top) above++; else below++; } } else seen.add((d[i] >> 3) * 1024 + (d[i + 1] >> 3) * 32 + (d[i + 2] >> 3)); }
  return { above, below, colours: seen.size, darkening: lum(top + Math.round((bot - top) * 0.2)) - lum(bot - 2) }; }"""

LAMP_JS = """() => { const cv = document.getElementById('game'), c = cv.getContext('2d'), w = cv.width, h = cv.height, d = c.getImageData(0, 0, w, h).data; let ink = 0, glow = 0;
  for (let i = 0; i < d.length; i += 4) { if (d[i] === 0 && d[i + 1] === 255 && d[i + 2] === 0) continue; if (Math.abs(d[i] - 27) < 12 && Math.abs(d[i + 1] - 23) < 12 && Math.abs(d[i + 2] - 55) < 14) ink++; else if (d[i + 1] > 200 && d[i] > 25) glow++; }
  return { ink, glow }; }"""


def one_page_seen(draw, js):
    from playwright.sync_api import sync_playwright
    code = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, init: function (g) {}, "
            "update: function (g, dt, input) {}, draw: function (g, c) { c.fillStyle = '#00ff00'; c.fillRect(0, 0, g.W, g.H); " + draw + " } });")
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            page = browser.new_page(viewport={'width': 960, 'height': 540})
            page.set_content(raw(code))
            page.wait_for_function('() => window.__studio')
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(300)
            return page.evaluate(js)
        finally:
            browser.close()


_FLOOR_SEEN: dict = {}


def floor_seen():
    if not _FLOOR_SEEN:
        _FLOOR_SEEN.update(one_page_seen("Studio.art.floor(c, g, g.H * 0.5, g.H * 0.9, { kind: 'asphalt' });", FLOOR_JS))
    return _FLOOR_SEEN


def lamp_seen():
    return one_page_seen("Studio.art.lamp(c, g.W / 2, g.H * 0.8, g.H * 0.5, 0);", LAMP_JS)


HILLS_JS = """() => { const cv = document.getElementById('game'), c = cv.getContext('2d'), w = cv.width, h = cv.height, d = c.getImageData(0, 0, w, h).data; let rows = [];
  for (let y = 0; y < h; y++) { let r = 0; for (let x = 0; x < w; x += 8) { const i = (y * w + x) * 4; if (d[i] > 150 && d[i + 1] < 100) r++; } rows.push(r); }
  const first = rows.findIndex(v => v > 0), last = rows.length - 1 - [...rows].reverse().findIndex(v => v > 0);
  return { first: first < 0 ? null : first / h, last: first < 0 ? null : last / h, share: rows.reduce((a, b) => a + b, 0) / (Math.ceil(w / 8) * h) }; }"""


def hills_page(base, amp, layers=1):
    """A pure green screen with ONE red hill layer drawn by the kit with the asked crest and amplitude (an owner's first build, 2026-12-15: stage 2's mountain
    layers covered the play area): what the screen shows is read back, so the test sees what a player sees."""
    return raw("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, init: function (g) {}, "
               "update: function (g, dt, input) {}, draw: function (g, c) { c.fillStyle = '#00ff00'; c.fillRect(0, 0, g.W, g.H); "
               f"for (var k = 0; k < {layers}; k++) Studio.art.hills(c, g, 1 + k, '#ff0000', {base}, {amp}, 0, g.time); }} }});")




_HILLS_SEEN: dict = {}


def hills_seen():
    """What a player sees of one red hill layer on a green screen, for three hostile asks (cached: one browser, three pages)."""
    if not _HILLS_SEEN:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = P._launch(p)
            page = browser.new_page(viewport={'width': 960, 'height': 540})
            for name, base, amp in (('towering', 'g.H * 0.05', 'g.H * 0.9'), ('sunken', 'g.H * 0.95', 'g.H * 0.9'), ('gentle', 'g.H * 0.4', 'g.H * 0.05'),
                                    ('flat', 'g.H * 0.58', '0'), ('sunk', 'g.H * 0.58', '-40'), ('stacked', 'g.H * 0.58', '0')):
                page.set_content(hills_page(base, amp, 4 if name == 'stacked' else 1))
                page.wait_for_function('() => window.__studio')
                page.evaluate('() => window.__studio.start()')
                page.wait_for_timeout(300)
                _HILLS_SEEN[name] = page.evaluate(HILLS_JS)
            browser.close()
    return _HILLS_SEEN


_VISUAL = P._VISUAL_COUNTERS


def ending_rows(lose_text, stat=''):
    """The "n / m" pairs of the end card as a player sees them (the rectangles of the two numbers in Chromium)."""
    code = ("Studio.game({ title: 't', lang: 'he', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: " + repr(lose_text) + " }, "
            "init: function (g) {}, update: function (g, dt, input) { if (g.steps > 40) { " + stat + " g.lose(); } }, draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); } });")
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page_html = assemble.build_page(code, title='t', lang='he')
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = P._launch(p)
        page = browser.new_page(viewport={'width': 960, 'height': 540})
        page.set_content(page_html)
        page.wait_for_function('() => window.__studio')
        page.evaluate('() => window.__studio.start()')
        page.evaluate('() => window.__studio.run(120, [])')
        page.wait_for_timeout(1000)
        rows = page.evaluate(_VISUAL)
        browser.close()
    return rows


def canvas_probe(draw):
    code = ("Studio.game({ title: 't', lang: 'he', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
            "init: function (g) {}, update: function (g, dt, input) {}, draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); " + draw + " } });")
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page = assemble.build_page(code, title='t', lang='he')
    return P.probe_html(page, passes=('computer',))


def canvas_value(expr):
    code = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, "
            "init: function (g) {}, update: function (g, dt, input) {}, draw: function (g, c) {} });")
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page_html = assemble.build_page(code, title='t', lang='en')
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = P._launch(p)
        page = browser.new_page()
        page.set_content(page_html)
        page.wait_for_function('() => window.__studio')
        value = page.evaluate('() => ' + expr)
        browser.close()
    return value


STICK_GAME = ("Studio.game({ title: 't', lang: 'he', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: 'lost' }, controls: { move: 'stick' }, "
              "init: function (g) { g.state.x = 50; }, update: function (g, dt, input) { g.state.x += input.x * 3; }, draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); "
              "c.fillStyle = '#ffcc00'; c.fillRect(g.state.x, 100, 60, 60); } });")




import contextlib


@contextlib.contextmanager
def phone_page(width, height, code):
    """The kit's page in a touch phone context of the given size (CSS pixels), started."""
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page_html = assemble.build_page(code, title='t', lang='he')
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = P._launch(p)
        ctx = browser.new_context(viewport={'width': width, 'height': height}, has_touch=True, is_mobile=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_content(page_html)
        page.wait_for_function('() => window.__studio')
        page.evaluate('() => window.__studio.start()')
        page.wait_for_timeout(500)
        try:
            yield page
        finally:
            browser.close()


def ending_probe(lose_text):
    code = ("Studio.game({ title: 't', lang: 'he', texts: { start: 'Press space or tap to play this test game', win: 'won', lose: " + repr(lose_text) + " }, "
            "init: function (g) {}, update: function (g, dt, input) { if (g.steps > 40) g.lose(); }, draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); } });")
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page = assemble.build_page(code, title='t', lang='he')
    return P.probe_html(page, passes=('computer',))


# ---- progress on the device (omni_prod/game_free/save.js + the probe's round trip), in a real Chromium on the real kit path
COLOURS = "c.fillStyle = '#c0392b'; c.fillRect(0, 300, g.W, 60); c.fillStyle = '#27ae60'; c.fillRect(0, 360, g.W, 60); c.fillStyle = '#8e44ad'; c.fillRect(0, 420, g.W, 60); "


def season_game(init="g.state.season = g.load('season', { round: 1 }); window.__g = g;", update="if (g.steps % 120 === 1) { g.state.season.round += 1; g.save('season', g.state.season); }"):
    """A season: the round number is loaded in init, drawn, and saved every time it changes. Input moves the box (the probe needs an input that changes the picture)."""
    return game(init=init + ' g.state.x = 50;', update="if (input.pointer.down) g.state.x = input.pointer.x; g.state.x += input.x * 3; " + update,
                draw=COLOURS + "c.fillStyle = g.theme.accent; c.fillRect(g.state.x % 400, 100, 80, 80); g.gfx.text(c, 'R' + g.state.season.round, 60, 60, { size: 30, color: '#fff' });",
                extra="controls: { move: 'lr', pointer: 'drag' },")


@contextlib.contextmanager
def served_page(code, init_script=None, wait=True):
    """The game's page served over HTTP (a real origin, so localStorage and a reload mean what they mean for a player), a desktop context, started."""
    import tempfile
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        page_html = assemble.build_page(code, title='t', lang='en')
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'index.html').write_text(page_html, encoding='utf-8')
        server, url = P.serve_dir(d)
        browser = P._launch(p)
        try:
            ctx = browser.new_context(viewport={'width': 1000, 'height': 600})
            if init_script:
                ctx.add_init_script(init_script)
            page = ctx.new_page()
            page.errors = []
            page.on('pageerror', lambda e: page.errors.append(str(e)))
            page.goto(url, wait_until='load')
            if wait:
                page.wait_for_function('() => window.__studio')
            yield page
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheSavedProgressSurvivesAReload(unittest.TestCase):
    def probe(self, code, **kw):
        return P.probe_html(raw(code), passes=('computer',), **kw)

    def test_a_season_that_loads_and_saves_passes_and_the_round_trip_is_proven_on_the_real_kit(self):
        r = self.probe(season_game())
        self.assertEqual(kinds(r), set(), r['findings'])
        sv = r['measures']['computer']['save']
        self.assertEqual(sv['round_trip'], 'proven')
        self.assertEqual(sv['kit_round_trip'], 'restored')
        self.assertEqual(sv['keys_saved'], ['season'])
        self.assertEqual(sv['keys_after_reload'], ['season'])
        self.assertGreater(sv['calls_after_reload']['hits'], 0, 'after the reload the game\'s own g.load found what it saved')
        self.assertGreater(sv['calls_in_play']['saves'], 0)

    def test_the_value_comes_back_after_a_reload_in_the_page_itself(self):
        with served_page(season_game()) as page:
            page.evaluate('() => window.__studio.start()')
            page.evaluate('() => window.__studio.run(600, [])')
            before = page.evaluate('() => window.__g.state.season.round')
            stored = page.evaluate("() => localStorage.getItem('studio-save-t')")
            page.reload(wait_until='load')
            page.wait_for_function('() => window.__studio')
            after = page.evaluate('() => window.__g.state.season.round')
            self.assertGreater(before, 3)
            self.assertEqual(after, before, 'the loaded round is the round that was saved')
            self.assertEqual(json.loads(stored)['season'], json.dumps({'round': before}, separators=(',', ':')))

    def test_a_game_that_never_touches_save_is_played_as_before(self):
        r = self.probe(game(update='if (input.pointer.down) g.state.x = input.pointer.x; g.state.x += input.x * 3;', extra="controls: { move: 'lr', pointer: 'drag' },",
                            draw=COLOURS + "c.fillStyle = g.theme.accent; c.fillRect(g.state.x % 400, 100, 80, 80);"))
        self.assertEqual(kinds(r), set(), r['findings'])
        self.assertEqual(r['measures']['computer']['save']['round_trip'], 'not_needed')
        self.assertEqual(r['measures']['computer']['save']['calls'], {'saves': 0, 'loads': 0, 'hits': 0, 'rejected': 0})

    def test_a_game_that_saves_and_never_loads_is_found(self):
        r = self.probe(season_game(init="g.state.season = { round: 1 };"))
        self.assertIn('save_never_loaded', kinds(r))
        self.assertTrue(any('never called g.load' in f['message'] for f in r['findings']), r['findings'])

    def test_a_game_that_loads_another_key_than_it_saved_is_not_restored(self):
        r = self.probe(season_game(init="g.state.season = g.load('seazon', { round: 1 });"))
        self.assertIn('save_not_restored', kinds(r))
        self.assertTrue(any('none of its g.load calls found a saved value' in f['message'] for f in r['findings']), r['findings'])       # this branch's own sentence, not another finding

    def test_a_save_over_64_kb_is_a_finding_and_the_game_is_not_cut_off(self):
        r = self.probe(season_game(update="if (g.steps === 5) g.save('big', 'x'.repeat(70000));"))
        self.assertIn('save_rejected', kinds(r))
        self.assertTrue(any('64 KB' in f['message'] for f in r['findings']), r['findings'])

    def test_a_browser_that_drops_what_the_kit_writes_is_found_by_the_kits_own_round_trip(self):
        class Dropping:
            def __init__(self, browser):
                self._b = browser

            def new_context(self, **kw):
                ctx = self._b.new_context(**kw)
                ctx.add_init_script('Storage.prototype.setItem = function () {};')            # a write that is accepted and kept nowhere
                return ctx

            def close(self):
                self._b.close()
        r = self.probe(season_game(update=''), launch=lambda p: Dropping(P._launch(p)))             # a game that only loads: the finding can come from the kit's own round trip alone
        self.assertEqual([f['kind'] for f in r['findings']], ['save_not_restored'])
        self.assertIn('the kit saved a value', r['findings'][0]['message'])
        self.assertEqual(r['measures']['computer']['save']['kit_round_trip'], 'lost')

    def test_a_game_that_throws_away_what_it_loaded_is_found(self):
        r = self.probe(season_game(init="g.state.season = g.load('season', { round: 1 }); g.state.season = { round: 1 }; window.__g = g;"))
        self.assertIn('save_not_restored', kinds(r))
        self.assertTrue(any('throws the loaded state away' in f['message'] for f in r['findings']), r['findings'])

    def test_a_season_that_shows_what_it_loaded_is_not_that(self):
        r = self.probe(season_game())
        self.assertTrue(r['measures']['computer']['save']['start_differs_on_saved_state'])
        self.assertFalse(any('throws the loaded state away' in f['message'] for f in r['findings']), r['findings'])

    def test_an_updated_game_starts_on_the_save_of_its_older_shape(self):
        old_save = "localStorage.setItem('studio-save-t', JSON.stringify({ season: JSON.stringify({ round: 7 }) }));"          # what version 1 saved: no table
        v2 = season_game(init="g.state.season = g.load('season', { round: 1, table: [] }); g.state.rows = g.state.season.table.map(function (x) { return x; }); window.__g = g;")
        with served_page(v2, init_script=old_save) as page:
            self.assertTrue(page.evaluate('() => !!window.__studio'), 'version 2 starts on version 1\'s save')
            self.assertEqual(page.evaluate('() => window.__g.state.season'), {'round': 7, 'table': []}, 'the old value is kept and the new key comes from the fallback')
            self.assertEqual(page.evaluate('() => window.__studio.stats().save.recovered'), 0)

    def test_an_init_that_still_throws_on_what_it_loaded_starts_again_from_defaults_and_the_device_keeps_the_save(self):
        seed_entry = json.dumps({'season': json.dumps({'round': 7})})
        seeded = "localStorage.setItem('studio-save-t', " + json.dumps(seed_entry) + ");"
        game_code = season_game(init="var s = g.load('season', { round: 1 }); if (s.round > 5) throw new Error('boom'); g.state.season = s; window.__g = g;")
        with served_page(game_code, init_script=seeded) as page:
            self.assertEqual(page.evaluate('() => window.__g.state.season'), {'round': 1}, 'the game starts from its own defaults')
            self.assertEqual(page.evaluate('() => window.__studio.stats().save.recovered'), 1)
            self.assertIn('boom', page.evaluate('() => window.__studio.stats().save.init_error'))
            self.assertEqual(page.evaluate("() => localStorage.getItem('studio-save-t')"), seed_entry, 'the player\'s saved entry is still on the device')
            page.evaluate('() => window.__studio.freeze(true)')
            page.evaluate('() => window.__studio.start()')
            page.evaluate('() => window.__studio.run(0, [])')
            self.assertEqual(page.evaluate("() => localStorage.getItem('studio-save-t')"), seed_entry, 'starting again does not touch it')
            page.evaluate('() => window.__studio.run(300, [])')
            self.assertNotEqual(page.evaluate("() => localStorage.getItem('studio-save-t')"), seed_entry, 'it is replaced only when the player really plays and the game saves')
        always = season_game(init="g.load('season', { round: 1 }); throw new Error('always');")
        with served_page(always, init_script=seeded, wait=False) as page:
            page.wait_for_timeout(600)
            self.assertTrue(any('init failed before the start screen: always' in e for e in page.errors), page.errors)         # a second throw is the game's own and is not hidden

    def test_a_fixed_version_reads_the_season_a_failing_version_left_on_the_device(self):
        seed_entry = json.dumps({'season': json.dumps({'round': 7, 'table': [{'name': 'a'}]})})
        seeded = "localStorage.setItem('studio-save-t', " + json.dumps(seed_entry) + ");"
        v2 = season_game(init="var s = g.load('season', { round: 1, table: [] }); g.state.rows = s.table.map(function (r) { return r.gd.toFixed(1); }); g.state.season = s; window.__g = g;")      # a row without gd throws
        v3 = season_game(init="var s = g.load('season', { round: 1, table: [{ name: '', gd: 0 }] }); g.state.rows = s.table.map(function (r) { return r.gd.toFixed(1); }); g.state.season = s; window.__g = g;")
        with served_page(v2, init_script=seeded) as page:
            self.assertEqual(page.evaluate('() => window.__studio.stats().save.recovered'), 1, 'version 2 throws on the old rows and starts again')
            self.assertEqual(page.evaluate("() => localStorage.getItem('studio-save-t')"), seed_entry)
        with served_page(v3, init_script=seeded) as page:
            self.assertEqual(page.evaluate('() => window.__studio.stats().save.recovered'), 0)
            self.assertEqual(page.evaluate('() => window.__g.state.season'), {'round': 7, 'table': [{'name': 'a', 'gd': 0}]}, 'the corrected version completes the rows and the original season survived')

    def test_an_init_that_throws_on_the_saved_state_is_a_finding_with_the_errors_own_words(self):
        r = self.probe(season_game(init="var s = g.load('season', { round: 1 }); if (s.round > 1) { g.undefinedHelper(); } g.state.season = s; window.__g = g;"))
        self.assertIn('save_init_failed', kinds(r))
        found = [f for f in r['findings'] if f['kind'] == 'save_init_failed']
        self.assertTrue(any('undefinedHelper' in f['message'] for f in found), found)
        self.assertEqual(r['measures']['computer']['save']['round_trip'], 'failed')

    def test_a_game_whose_saved_state_is_what_it_saves_on_a_blank_device_is_not_judged(self):
        # the round only advances after a long play, so what the bot leaves on the device is what a blank start saves: the two starts cannot be told apart
        flat = season_game(update="if (g.steps === 1) g.save('season', g.state.season);")
        r = self.probe(flat)
        self.assertEqual(kinds(r), set(), r['findings'])
        self.assertEqual(r['measures']['computer']['save']['round_trip'], 'not_distinguishable')

    def test_a_game_that_starts_again_at_round_one_on_every_visit_is_found_before_it_can_pass_as_not_distinguishable(self):
        # opening the page rewrites the device to what a blank start saves: the player loses the season on every visit
        again = season_game(init="var old = g.load('season', { round: 1 }); g.state.season = { round: 1 }; g.save('season', g.state.season); window.__g = g;")
        r = self.probe(again)
        self.assertTrue(any('overwrote the saved progress when the page opened' in f['message'] for f in r['findings']), r['findings'])
        self.assertEqual(r['measures']['computer']['save']['round_trip'], 'failed')
        reset = season_game(init="g.state.season = g.load('season', { round: 1 }); if (g.state.season.round > 1) { g.state.season = { round: 1 }; } g.save('season', g.state.season); window.__g = g;")
        r = self.probe(reset)
        self.assertTrue(any('overwrote the saved progress when the page opened' in f['message'] for f in r['findings']), r['findings'])

    def test_a_game_that_resets_the_season_right_after_it_started_is_found(self):
        first_step = season_game(update="if (g.steps === 1) { g.state.season = { round: 1 }; g.save('season', g.state.season); } else if (g.steps % 120 === 1) { g.state.season.round += 1; g.save('season', g.state.season); }")
        r = self.probe(first_step)
        self.assertTrue(any('overwrote the saved progress right after it started' in f['message'] for f in r['findings']), r['findings'])
        self.assertEqual(r['measures']['computer']['save']['round_trip'], 'failed')
        timer = season_game(init="g.state.season = g.load('season', { round: 1 }); g.after(1, function () { g.state.season = { round: 1 }; g.save('season', g.state.season); }); window.__g = g;")
        r = self.probe(timer)
        self.assertTrue(any('overwrote the saved progress right after it started' in f['message'] for f in r['findings']), r['findings'])

    def test_a_game_that_saves_a_higher_value_after_it_started_is_not_judged_for_it(self):
        r = self.probe(season_game())          # the round advances and is saved in the first step: higher than what was loaded
        self.assertFalse(any('overwrote' in f['message'] for f in r['findings']), r['findings'])
        self.assertEqual(kinds(r), set(), r['findings'])

    def test_a_game_that_saves_the_same_value_again_when_the_page_opens_is_not_judged_for_it(self):
        r = self.probe(season_game(init="g.state.season = g.load('season', { round: 1 }); g.save('season', g.state.season); window.__g = g;"))
        self.assertFalse(any('overwrote' in f['message'] for f in r['findings']), r['findings'])
        self.assertEqual(kinds(r), set(), r['findings'])

    def test_the_first_restart_keeps_a_backup_of_the_older_save_that_the_players_next_save_does_not_replace(self):
        seed_entry = json.dumps({'season': json.dumps({'round': 9})})
        seeded = "if (localStorage.getItem('studio-backup-t') === null && !window.name) { localStorage.setItem('studio-save-t', " + json.dumps(seed_entry) + "); }"
        buggy = season_game(init="var s = g.load('season', { round: 1 }); if (s.round > 5) { g.undefinedHelper(); } g.state.season = s; window.__g = g;")
        with served_page(buggy, init_script=seeded) as page:
            self.assertEqual(page.evaluate('() => window.__studio.stats().save.recovered'), 1)
            self.assertEqual(page.evaluate("() => localStorage.getItem('studio-backup-t')"), seed_entry, 'the older save is copied before anything is written')
            page.evaluate('() => window.__studio.freeze(true)')
            page.evaluate('() => window.__studio.start()')
            page.evaluate('() => window.__studio.run(300, [])')
            self.assertNotEqual(page.evaluate("() => localStorage.getItem('studio-save-t')"), seed_entry, 'the player played and saved: the entry changed')
            self.assertEqual(page.evaluate("() => localStorage.getItem('studio-backup-t')"), seed_entry, 'the copy still holds round 9')

    def test_a_game_that_throws_away_what_it_loaded_does_not_report_a_proven_round_trip(self):
        r = self.probe(season_game(init="g.state.season = g.load('season', { round: 1 }); g.state.season = { round: 1 }; window.__g = g;"))
        self.assertIn('save_not_restored', kinds(r))
        self.assertEqual(r['measures']['computer']['save']['round_trip'], 'failed')

    def test_the_page_holds_no_save_module_for_a_game_to_wrap(self):
        with served_page(season_game()) as page:
            self.assertEqual(page.evaluate('() => [typeof StudioSave, typeof window.StudioSave]'), ['undefined', 'undefined'])
            self.assertTrue(page.evaluate("() => window.__g.save('k', 1)"), 'the kit itself still saves')

    def test_saved_keys_that_are_gone_after_a_reload_are_found(self):
        class Forgetting:
            def __init__(self, browser):
                self._b = browser

            def new_context(self, **kw):
                ctx = self._b.new_context(**kw)
                ctx.add_init_script("if (window.name === 'seen') { localStorage.clear(); } window.name = 'seen';")       # the second load of the page finds nothing
                return ctx

            def close(self):
                self._b.close()
        r = self.probe(season_game(), launch=lambda p: Forgetting(P._launch(p)))
        self.assertTrue(any('these saved keys were gone: season' in f['message'] for f in r['findings']), r['findings'])

    def test_in_private_mode_the_flag_is_false_the_game_runs_and_nothing_throws(self):
        deny = "Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('denied', 'SecurityError'); } });"
        with served_page(season_game(), init_script=deny) as page:
            self.assertFalse(page.evaluate('() => window.__g.saveOk'))
            self.assertFalse(page.evaluate("() => window.__g.save('k', 1)"))
            self.assertEqual(page.evaluate("() => window.__g.load('k', 0)"), 1, 'from memory, for this visit')
            self.assertTrue(page.evaluate('() => window.__g.saveNote.length > 5'))
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(500)
            self.assertGreater(page.evaluate('() => window.__studio.stats().frames'), 10, 'the game keeps running')
        with served_page(season_game()) as page:
            self.assertTrue(page.evaluate('() => window.__g.saveOk'))

    def test_a_game_saved_by_another_title_is_not_read(self):
        with served_page(season_game()) as page:
            page.evaluate("() => localStorage.setItem('studio-save-other game', JSON.stringify({ season: '{\"round\":99}' }))")
            page.reload(wait_until='load')
            page.wait_for_function('() => window.__studio')
            self.assertEqual(page.evaluate('() => window.__g.state.season.round'), 1)


LAYOUTS = {      # every kind of on-screen control the kit lays out, with one or two action buttons
    'dpad, one button': "{ move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'jump' }] }",
    'dpad, two buttons': "{ move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'jump' }, { name: 'action2', label: 'B', aria: 'shoot' }] }",
    'left-right, two buttons': "{ move: 'lr', buttons: [{ name: 'action', label: 'A', aria: 'jump' }, { name: 'action2', label: 'B', aria: 'shoot' }] }",
    'stick, one button': "{ move: 'stick', buttons: [{ name: 'action', label: 'A', aria: 'jump' }] }",
    'stick, two buttons': "{ move: 'stick', buttons: [{ name: 'action', label: 'A', aria: 'jump' }, { name: 'action2', label: 'B', aria: 'shoot' }] }",
}
SCREENS = [(390, 844), (360, 780), (844, 390), (640, 360)]
_UNDER_SAFE = """() => { const st = window.__studio.stats(), s = st.scale, ch = innerHeight, line = (ch + st.H * s) / 2 - st.safe.bottom * s;
  const els = [...document.querySelectorAll('#touch .tb'), ...document.querySelectorAll('.stick.rest')];
  return { line, controls: els.map(e => { const r = e.getBoundingClientRect(); return { name: e.getAttribute('aria-label') || e.className, top: r.top, left: r.left, right: r.right, bottom: r.bottom }; }) }; }"""


if __name__ == '__main__':
    unittest.main()
