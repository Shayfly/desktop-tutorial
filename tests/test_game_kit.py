"""Warehouse 134, stage 1: the game runtime, the definition schema, the assembler and game_probe.

The schema tests run everywhere. The browser tests play every sample game in a real Chromium at a computer's width
and at a phone's width, and plant the faults game_probe exists to catch: each planted fault must be reported, or the
probe is the bug. They run in browser-python (tests/test_game_kit_in_ci.py keeps them there), where a skip fails.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from omni_prod.game_kit import InvalidGame, KINDS, build_html, validate
from omni_prod.game_kit import assemble
from omni_prod.game_kit.probe import SOLVER_WALL_MS

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {k: json.loads((ROOT / 'omni_prod/game_kit/samples' / f'{k}.json').read_text(encoding='utf-8')) for k in KINDS}
# the rider (G4a) is a kind of its own: not in KINDS, with its own sample; the G0 seam covers it too
RIDER = json.loads((ROOT / 'omni_prod/game_kit/samples/rider.json').read_text(encoding='utf-8'))
GAMES = dict(SAMPLES, rider=RIDER)

try:
    import playwright  # noqa: F401
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python does
    HAVE_BROWSER = False


def broken(kind, change):
    d = copy.deepcopy(SAMPLES[kind])
    change(d)
    return d


class TheSchema(unittest.TestCase):
    def test_every_sample_is_valid_and_comes_back_unchanged(self):
        for kind, d in SAMPLES.items():
            before = copy.deepcopy(d)
            self.assertIs(validate(d), d, kind)
            self.assertEqual(d, before, f'{kind}: validate changed the definition')

    def problems(self, d):
        with self.assertRaises(InvalidGame) as e:
            validate(d)
        return ' | '.join(e.exception.problems)

    def test_an_unknown_key_is_refused_not_ignored(self):
        self.assertIn("unknown key 'gravity'", self.problems(broken('platformer', lambda d: d['player'].update(gravity=3))))
        self.assertIn("unknown key 'script'", self.problems(broken('runner', lambda d: d.update(script='alert(1)'))))

    def test_a_missing_key_is_refused_not_defaulted(self):
        self.assertIn("missing 'lives'", self.problems(broken('shooter', lambda d: d['player'].pop('lives'))))
        self.assertIn("missing 'lose'", self.problems(broken('match', lambda d: d['texts'].pop('lose'))))

    def test_out_of_range_and_wrong_types(self):
        self.assertIn('player.lives must be', self.problems(broken('runner', lambda d: d['player'].update(lives=9))))
        self.assertIn('time_limit_s must be', self.problems(broken('runner', lambda d: d.update(time_limit_s=True))))
        self.assertIn('palette.bg must be a colour', self.problems(broken('match', lambda d: d['palette'].update(bg='red'))))
        self.assertIn('kind must be one of', self.problems(broken('match', lambda d: d.update(kind='rpg'))))
        self.assertIn('lang must be one of', self.problems(broken('match', lambda d: d.update(lang='fr'))))

    def test_a_platformer_level_that_cannot_be_played_is_refused(self):
        rows = SAMPLES['platformer']['levels'][0]['rows']
        self.assertIn("exactly one start tile 'P', found 2",
                      self.problems(broken('platformer', lambda d: d['levels'][0].update(rows=[rows[0].replace('.', 'P', 1)] + rows[1:]))))
        self.assertIn("exactly one flag tile 'F', found 0",
                      self.problems(broken('platformer', lambda d: d['levels'][0].update(rows=[r.replace('F', '.') for r in rows]))))
        self.assertIn('different widths', self.problems(broken('platformer', lambda d: d['levels'][0].update(rows=rows[:-1] + [rows[-1] + '#']))))
        self.assertIn("unknown tiles ['X']", self.problems(broken('platformer', lambda d: d['levels'][0].update(rows=rows[:-1] + ['X' + rows[-1][1:]]))))
        r0 = next(i for i, r in enumerate(rows) if 'P' in r)
        c = rows[r0].index('P')
        no_floor = [r if i <= r0 else r[:c] + '.' + r[c + 1:] for i, r in enumerate(rows)]
        self.assertIn('no ground under the start tile', self.problems(broken('platformer', lambda d: d['levels'][0].update(rows=no_floor))))

    def test_a_run_longer_than_the_time_limit_is_refused(self):
        self.assertIn('can never be finished', self.problems(broken('runner', lambda d: d.update(time_limit_s=30))))


class TheAssembler(unittest.TestCase):
    def test_the_page_carries_the_tested_runtime_byte_for_byte(self):
        html = build_html(SAMPLES['match'])
        self.assertIn(assemble.RUNTIME, html)
        self.assertIn('<html lang="he" dir="rtl">', html)

    def test_an_invalid_definition_never_becomes_a_page(self):
        with self.assertRaises(InvalidGame):
            build_html(broken('match', lambda d: d.update(kind='rpg')))

    def test_text_cannot_close_the_script(self):
        d = broken('runner', lambda d: d.update(title='</script><script>alert(1)</script>'))
        html = build_html(d)
        self.assertEqual(html.count('</script>'), 2)
        self.assertIn('&lt;/script&gt;', html)

    HOSTILE = '<!--<script> a </script> <!-- <SCRIPT'

    def hostile(self):
        d = broken('runner', lambda d: d.update(title='<!--<script>'))
        d['texts'] = {k: f'{self.HOSTILE[:60]}' for k in d['texts']}
        return d

    def test_no_less_than_sign_survives_in_the_definition_block_and_it_reads_back_unchanged(self):
        # '<!--' followed by '<script' inside a script block opens the HTML parser's "double escaped" state: the real
        # closing tag no longer ends the block and the page swallows itself. Escaping only '</' did not stop that (F5).
        d = self.hostile()
        html = build_html(d)
        head = '<script id="game-def" type="application/json">'
        block = html[html.index(head) + len(head):]
        block = block[:block.index('</script>')]
        self.assertNotIn('<', block)
        self.assertEqual(json.loads(block), dict(d, dir='ltr' if d['lang'] == 'en' else 'rtl'))
        self.assertEqual(html.count('<script'), 2)
        self.assertEqual(html.count('</script>'), 2)


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheGamesPlay(unittest.TestCase):
    """Every sample, at both widths, in a real Chromium. A failure prints what a player would meet."""

    def probe(self, kind, runtime=None):
        from omni_prod.game_kit.probe import probe_html
        saved = assemble.RUNTIME
        try:
            if runtime is not None:
                assemble.RUNTIME = runtime
            d = SAMPLES[kind]
            return probe_html(build_html(d), d)
        finally:
            assemble.RUNTIME = saved

    def test_every_sample_passes_the_probe_on_the_computer_and_the_phone(self):
        for kind in KINDS:
            r = self.probe(kind)
            self.assertTrue(r['ok'], f'{kind}: {r["findings"]}')
            for where in ('computer', 'phone'):
                m = r['measures'][where]
                self.assertGreater(m['score'], 0, f'{kind} {where}')
                self.assertIn(m['end'], ('won', 'lost'), f'{kind} {where}')
            solver = r['measures']['computer']['solver']        # warehouse 151: the win is proven, not hoped for
            self.assertEqual(solver['replay'], 'won', f'{kind}: {solver}')
            self.assertEqual(len(solver['levels']), len(SAMPLES[kind]['levels']), f'{kind}: {solver}')
            for lv in solver['levels']:
                self.assertTrue(lv['won_by_solver'], f'{kind}: {lv}')
                self.assertFalse(lv['idle_wins'], f'{kind}: {lv}')
                self.assertTrue(lv['loss_reachable'], f'{kind}: {lv}')
                self.assertGreater(lv['steps'], 0, f'{kind}: {lv}')
                self.assertIn('furthest', lv)
            self.assertLess(solver['wall_ms'], SOLVER_WALL_MS, f'{kind}: {solver}')
            self.assertNotIn('solver', r['measures']['phone'], 'the proof of play runs once, on the computer')

    def test_texts_that_open_a_comment_and_a_script_do_not_break_the_page(self):
        """Only what it is about: the page parsed and started, and the customer's words come back unchanged. It does not play
        the game, so a dead key or dead phone buttons (other controls' faults) cannot fail it."""
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        d = broken('runner', lambda d: d.update(title='<!--<script>'))
        d['texts'] = {k: '<!--<script> ' + k for k in d['texts']}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'index.html'
            path.write_text(build_html(d), encoding='utf-8')
            with _chromium()() as p:
                browser = _launch(p)
                try:
                    page, errors = browser.new_page(), []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.goto(path.as_uri())
                    page.wait_for_function('() => window.__game !== undefined', timeout=10000)
                    shown = page.evaluate("() => document.getElementById('screen-text').textContent")
                finally:
                    browser.close()
        self.assertEqual(errors, [])
        self.assertEqual(shown, d['texts']['start'])

    def plant(self, old, new):
        self.assertEqual(assemble.RUNTIME.count(old), 1, old)
        return assemble.RUNTIME.replace(old, new)

    def kinds_of(self, r):
        return {(f['kind'], f['where']) for f in r['findings']}

    def test_a_blank_canvas_is_caught(self):
        r = self.probe('runner', self.plant('    background();\n    if (G.world) KIND.draw();',
                                            '    if (false) { background(); KIND.draw(); }'))
        self.assertIn(('blank_canvas', 'computer'), self.kinds_of(r), r['findings'])

    def test_keys_that_do_nothing_are_caught(self):
        r = self.probe('platformer', self.plant("    press(k, true);\n  });", "  });"))
        self.assertIn(('input_ignored', 'computer'), self.kinds_of(r), r['findings'])

    def test_a_phone_with_no_buttons_is_caught(self):
        r = self.probe('shooter', self.plant('    pad.hidden = false;\n', ''))
        self.assertIn(('no_touch_controls', 'phone'), self.kinds_of(r), r['findings'])

    def test_a_board_too_small_for_a_finger_is_caught(self):
        r = self.probe('match', self.plant("  if (DEF.kind === 'match' && window.innerHeight > window.innerWidth) { W = 540; H = 960; }", ''))
        self.assertIn(('no_touch_controls', 'phone'), self.kinds_of(r), r['findings'])

    def test_a_page_error_is_caught(self):
        r = self.probe('match', self.plant('    G.frames += 1; render();', '    G.frames += 1; render(); if (G.frames === 30) undefinedName();'))
        self.assertIn(('page_error', 'computer'), self.kinds_of(r), r['findings'])

    def test_a_game_that_never_ends_is_caught(self):
        r = self.probe('match', self.plant("    if (G.status === 'playing' && G.time >= DEF.time_limit_s) end(DEF.kind === 'runner');", ''))
        self.assertIn(('never_ends', 'computer'), self.kinds_of(r), r['findings'])

    def test_a_runner_played_to_the_end_shows_the_win_screen(self):
        """The probe accepts a loss as an end; here the win itself is reached through real keys, and its words shown."""
        from playwright.sync_api import sync_playwright
        from omni_prod.game_kit.probe import _launch
        import tempfile
        d = SAMPLES['runner']
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            f = Path(tmp) / 'index.html'
            f.write_text(build_html(d), encoding='utf-8')
            b = _launch(p)
            page = b.new_page(viewport={'width': 1280, 'height': 720})
            page.goto(f.as_uri())
            page.wait_for_function('() => window.__game && window.__game.state().frames > 3')
            page.keyboard.press('Enter')
            status = 'playing'
            for _ in range(int(d['levels'][0]['length_s'] / 0.05) + 40):
                if page.evaluate('() => window.__game.sense()').get('obstacleAhead'):
                    page.keyboard.press('Space')
                status = page.evaluate('() => window.__game.fastForward(0.05)')
                if status != 'playing':
                    break
            text = page.locator('#screen').inner_text()
            b.close()
        self.assertEqual(status, 'won', f'the run ended {status!r}')
        self.assertIn(d['texts']['win'], text)

    # warehouse 151: the probe's solver on the real runtime. A level nobody can finish, a level finished by doing nothing
    # and a budget of zero each fail the build, with the level named.
    def probe_definition(self, d, **kw):
        from omni_prod.game_kit.probe import probe_html
        validate(d)
        return probe_html(build_html(d), d, **kw)

    def solver_findings(self, r):
        return [f for f in r['findings'] if f['kind'] in ('not_proven_winnable', 'idle_win', 'loss_unreachable')]

    def test_an_impassable_pit_on_the_second_level_is_not_proven_and_the_first_is(self):
        r = self.probe_definition(platformer_with(_EASY, _PIT))
        found = self.solver_findings(r)
        self.assertEqual([(f['kind'], f['where']) for f in found], [('not_proven_winnable', 'computer')], r['findings'])
        self.assertIn('level 2', found[0]['message'])
        levels = r['measures']['computer']['solver']['levels']
        self.assertEqual([lv['won_by_solver'] for lv in levels], [True, False], levels)
        self.assertLess(levels[1]['furthest']['x'], 480, 'the furthest point is before the far side of the pit')
        self.assertFalse(r['ok'])

    def test_a_level_won_by_a_player_who_presses_nothing_fails(self):
        r = self.probe_definition(platformer_with(_FALL_ON_FLAG))
        found = self.solver_findings(r)
        self.assertIn(('idle_win', 'computer'), [(f['kind'], f['where']) for f in found], r['findings'])
        self.assertTrue(r['measures']['computer']['solver']['levels'][0]['idle_wins'])
        self.assertFalse(r['ok'])

    def test_a_level_won_before_the_probe_looks_is_still_checked(self):
        """The solver starts from begin(), not from where the frame loop had got to in the 150 ms after the start key: a
        level that is won at its first step used to be level 2 when the solver looked, and level 1 was never checked."""
        r = self.probe_definition(platformer_with(_WON_AT_ONCE, _EASY))
        solver = r['measures']['computer']['solver']
        self.assertEqual([lv['level'] for lv in solver['levels']], [0, 1], solver)
        self.assertIn(('idle_win', 'computer'), [(f['kind'], f['where']) for f in self.solver_findings(r)], r['findings'])
        self.assertIn('level 1', next(f['message'] for f in r['findings'] if f['kind'] == 'idle_win'))

    def test_every_level_has_its_own_budget_not_a_shared_pool(self):
        """Review of #653 (S2): one pool of steps for every level starved the later ones (three sample levels need about 136,000
        steps each; a pool of 400,000 left the third 128,000 and it failed). Each level now has its allowance."""
        d = broken('platformer', lambda d: d.update(levels=[d['levels'][0]] * 3, time_limit_s=300))
        r = self.probe_definition(d, solver_budget=200_000)
        self.assertEqual(self.solver_findings(r), [], r['findings'])
        levels = r['measures']['computer']['solver']['levels']
        self.assertEqual([(lv['won_by_solver'], lv['budget']) for lv in levels], [(True, 200_000)] * 3, levels)
        self.assertGreater(sum(lv['steps'] for lv in levels), 200_000, 'the three levels together used more than one allowance')

    def test_a_wider_level_gets_a_budget_in_proportion(self):
        """A level three times as wide needs about three times the steps (measured: 136,000 for 60 columns, 442,000 for 180)."""
        rows = SAMPLES['platformer']['levels'][0]['rows']
        wide = [(r.replace('F', '.') + r.replace('P', '.').replace('F', '.') + r.replace('P', '.')) for r in rows]
        d = broken('platformer', lambda d: d.update(levels=[{'rows': wide}], time_limit_s=300))
        r = self.probe_definition(d, solver_budget=200_000)
        self.assertEqual(self.solver_findings(r), [], r['findings'])
        lv = r['measures']['computer']['solver']['levels'][0]
        self.assertEqual(lv['budget'], 600_000)
        self.assertGreater(lv['steps'], 200_000, 'it won with more steps than a sample level is allowed')

    def test_a_search_stopped_by_the_clock_says_so_and_is_not_a_spent_budget(self):
        """The wall-clock cap is reported on its own (`wall_capped`, `wall_cap_ms`), never as a budget that ran out."""
        from unittest import mock
        import omni_prod.game_kit.probe as P
        with mock.patch.object(P, 'SOLVER_WALL_MS', 50):
            r = self.probe_definition(SAMPLES['platformer'])
        found = self.solver_findings(r)
        self.assertEqual([f['kind'] for f in found], ['not_proven_winnable'], r['findings'])
        self.assertIn('wall-clock cap of 0.05 s', found[0]['message'])
        self.assertNotIn('budget ran out', found[0]['message'])
        solver = r['measures']['computer']['solver']
        self.assertEqual(solver['wall_cap_ms'], 50)
        lv = solver['levels'][0]
        self.assertTrue(lv['wall_capped'], lv)
        self.assertFalse(lv['budget_exhausted'], lv)
        self.assertLess(lv['steps'], lv['budget'], 'it stopped long before its steps were used')

    def test_a_budget_of_zero_proves_nothing(self):
        r = self.probe_definition(SAMPLES['runner'], solver_budget=0)
        found = self.solver_findings(r)
        self.assertEqual([f['kind'] for f in found], ['not_proven_winnable'], r['findings'])
        self.assertIn('the budget ran out', found[0]['message'])
        self.assertFalse(r['measures']['computer']['solver']['levels'][0]['won_by_solver'])

# ---- warehouse 151: a game is proven winnable (and losable, and not won by idling) before delivery ----
_EASY = ['................', '................', '................', '................', '................',
         '..P..........F..', '################', '################']
_PIT = ['................', '................', '................', '................', '................',
        '..P..........F..', '######......####', '######......####']      # 6 tiles: 240 px, the jump carries about 195
# the flag is touched at the first step: by the time the probe has pressed start and looked, the frame loop has won it
_WON_AT_ONCE = ['................'] * 4 + ['..P.............', '..F.............', '################']
# the fall to the flag takes about 0.6 s: the game must still be playing when the probe has started it (150 ms)
_FALL_ON_FLAG = ['..P.............'] + ['................'] * 9 + ['..F.............', '................', '################']


def platformer_with(*levels):
    return broken('platformer', lambda d: d.update(levels=[{'rows': list(rows)} for rows in levels]))


class TheSolversVerdict(unittest.TestCase):
    """probe._solver_findings: what the solver's report means for the build. Closed in every direction."""

    def report(self, **level):
        lv = dict({'level': 0, 'idle_end': 'lost', 'idle_wins': False, 'loss_reachable': True, 'won_by_solver': True,
                   'steps': 1200, 'furthest': {'x': 2300}}, **level)
        return {'levels': [lv], 'of_levels': 1, 'steps': 1200, 'budget_steps': 1000, 'replay': 'won', 'wall_ms': 5}

    def kinds(self, res):
        from omni_prod.game_kit.probe import _solver_findings
        return [k for k, _m in _solver_findings(res)]

    def test_a_proven_game_has_no_finding(self):
        self.assertEqual(self.kinds(self.report()), [])

    def test_a_spent_budget_is_not_proven_and_names_the_level_and_the_furthest_point(self):
        from omni_prod.game_kit.probe import _solver_findings
        out = _solver_findings(self.report(won_by_solver=False, budget_exhausted=True, furthest={'x': 482, 'of_x': 2400}))
        self.assertEqual([k for k, _m in out], ['not_proven_winnable'])
        self.assertIn('level 1', out[0][1])
        self.assertIn('the budget ran out', out[0][1])
        self.assertIn("'x': 482", out[0][1])

    def test_a_win_by_idling_fails(self):
        self.assertEqual(self.kinds(self.report(idle_wins=True, idle_end='won')), ['idle_win'])

    def test_a_game_that_cannot_be_lost_fails(self):
        self.assertEqual(self.kinds(self.report(loss_reachable=False, idle_end='won')), ['loss_unreachable'])

    def test_a_route_that_does_not_win_again_from_the_start_fails(self):
        res = self.report()
        res['replay'] = 'lost'
        self.assertEqual(self.kinds(res), ['not_proven_winnable'])

    def test_a_report_with_no_level_fails(self):
        res = self.report()
        res['levels'] = []
        self.assertEqual(self.kinds(res), ['not_proven_winnable'])

    def test_a_search_stopped_by_the_clock_is_not_called_a_spent_budget(self):
        from omni_prod.game_kit.probe import _solver_findings
        res = self.report(won_by_solver=False, budget_exhausted=False, wall_capped=True, budget=800000, furthest={'x': 482, 'of_x': 2400})
        res['wall_cap_ms'] = 45000
        out = _solver_findings(res)
        self.assertEqual([k for k, _m in out], ['not_proven_winnable'])
        self.assertIn('wall-clock cap of 45 s', out[0][1])
        self.assertNotIn('budget ran out', out[0][1])
        self.assertIn('800000 allowed for this level', out[0][1])

    def test_each_level_has_its_own_budget_in_proportion_to_its_size(self):
        from omni_prod.game_kit import probe as P
        plat = SAMPLES['platformer']
        self.assertEqual(P._level_weight(plat, 0), 1.0)
        wide = broken('platformer', lambda d: d['levels'].__setitem__(0, {'rows': [r * 3 for r in d['levels'][0]['rows']]}))
        self.assertEqual(P._level_weight(wide, 0), 3.0)
        self.assertEqual(P._level_weight(SAMPLES['match'], 0), 1.0)
        longer = broken('runner', lambda d: d.update(levels=[dict(d['levels'][0], length_s=90)], time_limit_s=100))
        self.assertEqual(P._level_weight(longer, 0), 2.0)

    # review of #653 (S1): the verdict's own docstring says a report that covers fewer levels than the game has fails
    def test_a_report_that_does_not_start_at_the_first_level_fails(self):
        res = self.report(level=1)
        res['of_levels'] = 2
        self.assertEqual(self.kinds(res), ['not_proven_winnable'], 'level 2 alone, won, replay won: the first level was never looked at')

    def test_a_report_that_stops_before_the_last_level_fails(self):
        res = self.report()
        res['of_levels'] = 2
        self.assertEqual(self.kinds(res), ['not_proven_winnable'], 'level 1 won, level 2 never searched')

    def test_a_report_of_every_level_in_order_is_enough(self):
        res = self.report()
        res['levels'] = [dict(res['levels'][0], level=n) for n in range(3)]
        res['of_levels'] = 3
        self.assertEqual(self.kinds(res), [])


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheGameIsPlayedInTheBrowserSandbox(unittest.TestCase):
    """Production has no browser on the worker host: the game is played by the same probe code inside the sandbox runner's
    browser profile (GameProbeExecutor._play_in_sandbox). Here the runner's HTTP endpoint is a stand-in that really runs the
    staged script in a Chromium; the request travels through the real RemoteSandboxRepositoryExecutor._run and its policy."""

    def run_through_sandbox(self, runtime=None):
        from tests.test_game_probe_sandbox import executor_over, game_repository, runner, spec
        requests = []
        saved = assemble.RUNTIME
        try:
            if runtime is not None:
                assemble.RUNTIME = runtime            # the engine's generator and the executor both assemble with it
            repo, _ = game_repository()
            return executor_over(runner(requests)).execute(repository=repo, spec=spec()), requests
        finally:
            assemble.RUNTIME = saved

    def test_the_staged_script_plays_the_game_with_its_art_to_the_end(self):
        report, requests = self.run_through_sandbox()
        self.assertTrue(report.passed, report.build_log)
        measures = json.loads(report.build_log)['game_probe']
        for where in ('computer', 'phone'):
            self.assertGreater(measures[where]['score'], 0, where)
            self.assertIn(measures[where]['end'], ('won', 'lost'), where)
        self.assertTrue(any(k.startswith('assets/') for k in requests[0]['repository']), 'the art travels with the game')

    def test_a_game_whose_keys_do_nothing_fails_in_the_sandbox_with_the_probes_own_finding(self):
        old = "    press(k, true);\n  });"
        self.assertEqual(assemble.RUNTIME.count(old), 1)
        report, _ = self.run_through_sandbox(assemble.RUNTIME.replace(old, "  });"))
        self.assertFalse(report.passed)
        self.assertTrue(any(f.message.startswith('input_ignored (computer)') for f in report.failures),
                        [f.message for f in report.failures])
        self.assertNotIn('NOT_RUN', ' '.join(f.message for f in report.failures))



# ===================== game plan G0 (2026-12-04): events, layers, a separate effects RNG, determinism =====================

TRAJECTORIES = ROOT / 'tests/fixtures/game_g0_trajectories.json'


def replay_script(kind):
    """A fixed input per kind, keyed by simulation step (not by wall time), and the step at which the state is hashed.
    Each one plays long enough to score and to throw sparks: the density test below requires sparks, so it cannot pass
    on a game where nothing happened."""
    s = []
    if kind == 'platformer':
        s.append([0, 'right', True])
        for t in range(20, 470, 45):
            s += [[t, 'jump', True], [t + 12, 'jump', False]]
        return s, 480
    if kind == 'runner':
        for t in range(30, 590, 50):
            s += [[t, 'jump', True], [t + 8, 'jump', False]]
        return s, 600
    if kind == 'shooter':
        s.append([0, 'fire', True])
        for i, t in enumerate(range(0, 600, 60)):
            k = 'left' if i % 2 else 'right'
            s += [[t, k, True], [t + 50, k, False]]
        return sorted(s, key=lambda e: e[0]), 600
    if kind == 'match':                    # walk the board: select a cell, step right, select again (a swap or a miss)
        keys, c0, r0 = [], 0, 0
        for r in range(SAMPLES['match']['levels'][0]['rows']):
            for c in range(SAMPLES['match']['levels'][0]['cols'] - 1):
                keys += ['left'] * max(0, c0 - c) + ['right'] * max(0, c - c0) + ['down'] * max(0, r - r0)
                keys += ['jump', 'right', 'jump']
                c0, r0 = c + 1, r
        return [[i * 3, k, True] for i, k in enumerate(keys)], len(keys) * 3 + 3
    if kind == 'rider':                    # gas held from the first step, a hop every 45 steps: it picks items, tricks and crashes
        s.append([0, 'right', True])
        for t in range(30, 600, 45):
            s += [[t, 'jump', True], [t + 10, 'jump', False]]
        return s, 600
    raise ValueError(f'no replay script for {kind}')


class TheLayersArePutIn(unittest.TestCase):
    """runtime.js holds one marker; assemble.py puts every layers/NN-name.js in there, in name order, each in a function of
    its own, plus the count the runtime checks. Anything unexpected raises: a page is never assembled from a part."""

    def test_every_layer_file_is_in_the_page_in_name_order_and_the_marker_is_gone(self):
        files = sorted(assemble.LAYERS_DIR.iterdir())
        self.assertEqual([f.name for f in files][:2], ['10-effects.js', '20-sound.js'])
        html = build_html(SAMPLES['runner'])
        at = [html.index(f.read_text(encoding='utf-8').rstrip()) for f in files]
        self.assertEqual(at, sorted(at))
        self.assertNotIn(assemble.LAYER_MARK, html)
        self.assertIn(f'window.__148aiLayers = {{ expected: {len(files)}, makers: [', html)
        self.assertEqual(html.count('make: function (api)'), len(files))
        self.assertEqual(assemble.RUNTIME_SOURCE.count(assemble.LAYER_MARK), 1)

    def layers(self, tmp, files):
        d = Path(tmp) / 'layers'
        d.mkdir()
        for name, text in files.items():
            (d / name).write_text(text, encoding='utf-8')
        return d

    def refused(self, source, files, words):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError) as e:
                assemble.assemble_runtime(source, self.layers(tmp, files))
        self.assertIn(words, str(e.exception))

    def test_a_runtime_without_the_marker_is_refused(self):
        self.refused('x', {'10-a.js': 'api.addLayer({name: "a"});'}, 'exactly once, found 0')

    def test_a_runtime_with_two_markers_is_refused(self):
        self.refused(assemble.LAYER_MARK * 2, {'10-a.js': 'api.addLayer({name: "a"});'}, 'exactly once, found 2')

    def test_a_layer_file_named_otherwise_is_refused(self):
        self.refused(assemble.LAYER_MARK, {'effects.js': 'api.addLayer({name: "a"});'}, 'named NN-name.js')

    def test_an_empty_layer_is_refused(self):
        self.refused(assemble.LAYER_MARK, {'10-a.js': '  \n'}, 'is empty')

    def test_a_layer_that_could_close_the_script_is_refused(self):
        self.refused(assemble.LAYER_MARK, {'10-a.js': 'var s = "</SCRIPT>";'}, 'closing script tag')

    def test_no_layer_files_is_refused(self):
        self.refused(assemble.LAYER_MARK, {}, 'no layer files')

    def test_the_layers_stand_before_the_runtimes_closure_not_in_it(self):
        text = assemble.RUNTIME
        self.assertLess(text.index('window.__148aiLayers ='), text.index("var DEF = JSON.parse"))
        self.assertLess(text.index('window.__148aiLayers ='), text.index("(function () {\n  'use strict';\n  var DEF"))


LAYERS = sorted(assemble.LAYERS_DIR.glob('*.js'))
# What a layer may not name: the game's state (G), its random source (rnd, seed), the held input (input, jumpBuffer), the
# definition (DEF), the engine's own window (__game) and any random or clock of the page. The runtime hands a layer a frozen api;
# the layers are defined outside the runtime's closure, so these names do not even resolve (the page test below proves it).
FORBIDDEN = [r'\brnd\s*\(', r'\bseed\b', r'\bG\b', r'\binput\b', r'\bjumpBuffer\b', r'\bDEF\b', r'__game', r'Math\.random', r'Date\.now']
# Searched in the RAW source, strings and comments included: a name written in a string ("window['__game']") is still a name,
# and so are the two other ways to the page's global object that a layer has no use for.
RAW_FORBIDDEN = [r'__game', r'defaultView', r'\bconstructor\s*\(', r"""\[\s*['"`]constructor['"`]\s*\]""", r'\bFunction\b']


def code_of(text):
    """The layer without its comments and strings: a word in a comment is not a name in the code."""
    import re
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)
    text = re.sub(r'//[^\n]*', ' ', text)
    return re.sub(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"", "''", text)


def layer_hits(text):
    """Every forbidden name a layer's source holds: the names in its code, and the raw-source words anywhere in it."""
    import re
    return [m.group(0) for p in FORBIDDEN for m in [re.search(p, code_of(text))] if m] + \
           [m.group(0) for p in RAW_FORBIDDEN for m in [re.search(p, text)] if m]


class TheLayersAreSealed(unittest.TestCase):
    """Game plan G0 (the owner 2026-12-04): OUR layers are checked not to name the simulation or the solver seam (__game, the
    global object's other doors). This is a check on our own code, not a sandbox: a hostile layer can still reach the page's
    global object (window['__game'] built from parts, or a Function constructor), and building a sandbox against one is out of
    scope here and tracked (STATUS.md)."""

    def test_there_are_layer_files_to_scan(self):
        self.assertGreaterEqual(len(LAYERS), 2)

    def test_no_layer_names_the_simulation(self):
        for f in LAYERS:
            hits = layer_hits(f.read_text(encoding='utf-8'))
            self.assertEqual(hits, [], f'{f.name}: a layer names {hits}: it must not reach the simulation')

    def test_the_scan_sees_the_reviewers_mutation(self):
        self.assertIn('G', layer_hits('api.addLayer({ drawWorld: function () { G.world.p.x += 0.5; } });'))
        self.assertEqual(layer_hits('// the game input and G.world are not touched\nvar s = "seed";'), [])

    def test_the_scan_sees_the_ways_to_the_solver_seam_that_a_string_hides(self):
        # review of #663 S-2: window['__game'] was invisible because strings were stripped before the search
        self.assertIn('__game', layer_hits("var g = window['__game'], k = 'G'; g.restore(g.save());"))
        self.assertIn('__game', layer_hits('var k = "__" + "g"; var j = window.__game;'))
        self.assertEqual(layer_hits('var k = "__" + "g";'), [], 'a name built from parts is NOT seen: the scan checks our own layers, it is not a sandbox')
        self.assertIn('defaultView', layer_hits('var w = api.ctx.canvas.ownerDocument.defaultView;'))
        self.assertIn('constructor(', layer_hits("api.addLayer.constructor('return this')();"))
        self.assertIn("['constructor']", layer_hits("api.addLayer['constructor']('return this')();"))
        self.assertIn('Function', layer_hits("new Function('return this')();"))

    def test_the_scan_does_not_blame_an_innocent_layer(self):
        self.assertEqual(layer_hits('var ctx = api.ctx; // sparks\nvar s = "spark"; ctx.fillRect(0, 0, 1, 1);'), [])


_PROBE_LAYER = r"""
var out = window.__probe = { names: {}, throws: {} };
out.names.G = typeof G; out.names.seed = typeof seed; out.names.rnd = typeof rnd; out.names.input = typeof input;
out.names.jumpBuffer = typeof jumpBuffer; out.names.DEF = typeof DEF; out.names.EV = typeof EV; out.names.KIND = typeof KIND;
function tries(k, f) { try { f(); out.throws[k] = 'no throw'; } catch (e) { out.throws[k] = e.name; } }
tries('api', function () { api.ctx = null; });
tries('api-new-key', function () { api.leak = 1; });
tries('palette', function () { api.palette.item = '#000000'; });
tries('snapshot', function () { api.snapshot().score = 999999; });
out.keys = Object.keys(api).sort();
var mine = { name: 'probe', event: function (ev) { tries('event', function () { ev.data.x = 1; }); tries('event-type', function () { ev.type = 'x'; });
  tries('layer', function () { mine.extra = 1; });          // a registered layer is frozen: nothing can be added to it, or taken from it
  out.seen = (out.seen || 0) + 1; } };
api.addLayer(mine);
out.snap = api.snapshot();
"""


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheLayersAreSealedInThePage(unittest.TestCase):
    """A layer the test writes itself (not one of the product's) is put in by the real assembler and played in Chromium: it
    reports what it can name and what it can change. It stands for any layer that tries."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / 'layers'
            d.mkdir()
            (d / '10-probe.js').write_text(_PROBE_LAYER, encoding='utf-8')
            saved = assemble.RUNTIME
            try:
                assemble.RUNTIME = assemble.assemble_runtime(assemble.RUNTIME_SOURCE, d)
                page_text = build_html(SAMPLES['platformer'])
                bad_count = page_text.replace('expected: 1,', 'expected: 2,')
            finally:
                assemble.RUNTIME = saved
            cls.errors, cls.count_errors = [], []
            with _chromium()() as p:
                browser = _launch(p)
                try:
                    for text, errs in ((page_text, cls.errors), (bad_count, cls.count_errors)):
                        f = Path(tmp) / f'p{len(errs)}{id(errs)}.html'
                        f.write_text(text, encoding='utf-8')
                        page = browser.new_page()
                        page.on('pageerror', lambda e, errs=errs: errs.append(str(e)))
                        page.goto(f.as_uri())
                        page.wait_for_timeout(600)
                        if errs is cls.errors:
                            page.evaluate('() => window.dispatchEvent(new KeyboardEvent("keydown", {code: "Enter"}))')
                            page.wait_for_function('() => window.__probe && window.__probe.seen > 0', timeout=20000)
                            cls.probe = page.evaluate('() => window.__probe')
                finally:
                    browser.close()

    def test_the_page_runs_and_the_probe_layer_was_called(self):
        self.assertEqual(self.errors, [])
        self.assertGreater(self.probe['seen'], 0)

    def test_the_games_names_do_not_resolve_in_a_layer(self):
        self.assertEqual(self.probe['names'], {k: 'undefined' for k in ('G', 'seed', 'rnd', 'input', 'jumpBuffer', 'DEF', 'EV', 'KIND')})

    def test_the_api_object_is_frozen(self):
        self.assertEqual((self.probe['throws']['api'], self.probe['throws']['api-new-key']), ('TypeError', 'TypeError'))

    def test_the_palette_is_a_frozen_copy(self):
        self.assertEqual(self.probe['throws']['palette'], 'TypeError')

    def test_the_snapshot_is_frozen_and_holds_numbers_and_words(self):
        self.assertEqual(self.probe['throws']['snapshot'], 'TypeError')
        self.assertEqual(set(self.probe['snap']), {'status', 'score', 'lives', 'level', 'steps', 'time', 'player'})

    def test_events_are_frozen(self):
        self.assertEqual((self.probe['throws']['event'], self.probe['throws']['event-type']), ('TypeError', 'TypeError'))

    def test_a_registered_layer_is_frozen(self):
        self.assertEqual(self.probe['throws']['layer'], 'TypeError')

    def test_the_api_holds_exactly_what_a_layer_is_promised(self):
        self.assertEqual(self.probe['keys'], ['addLayer', 'ctx', 'fxReset', 'fxRnd', 'palette', 'snapshot', 'soundOn'])

    def test_a_page_whose_layer_count_does_not_match_does_not_start(self):
        self.assertTrue(any('layers registered' in e for e in self.count_errors), self.count_errors)


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheTrajectoryIsDeterministic(unittest.TestCase):
    """Game plan G0. The same definition and the same input script give the same state hash: through the real frame loop
    (requestAnimationFrame, Enter pressed on the keyboard) and through fastForward, twice; with twice the sparks the hash
    does not move; and the hash is the recorded one (tests/fixtures/game_g0_trajectories.json), so a change to the rules
    of a game (gravity, speed, a score) is seen even when it is deterministic. The hash covers what the simulation owns:
    status, score, lives, time, level, steps, the game's random state, the held input and the whole world (the rider: its
    closure's state too, through its state() hook) -- not a spark. The match fixture is recorded on a LANDSCAPE window
    (1280x720): upright, the board is laid out for a phone (W and H swap) and the hash is another one."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        cls.runs, cls.errors = {}, []
        with tempfile.TemporaryDirectory() as tmp, _chromium()() as p:
            browser = _launch(p)
            try:
                pages = {}
                for kind in GAMES:
                    f = Path(tmp) / f'{kind}.html'
                    f.write_text(build_html(GAMES[kind]), encoding='utf-8')
                    for run in ('frames', 'ff1', 'ff1-again', 'ff2'):
                        page = browser.new_page(viewport={'width': 1280, 'height': 720})
                        page.on('pageerror', lambda e, k=kind, r=run: cls.errors.append(f'{k} {r}: {e}'))
                        page.goto(f.as_uri())
                        page.wait_for_function('() => window.__game && window.__game.state().frames > 3', timeout=20000)
                        script, until = replay_script(kind)
                        page.evaluate('(a) => { window.__game.setLayer("effects", {density: a[2]}); window.__game.replay(a[0], a[1]); }',
                                      [script, until, 2 if run == 'ff2' else 1])
                        if run == 'frames':
                            page.keyboard.press('Enter')        # the real loop steps it from here, frame by frame
                        else:
                            page.evaluate('(u) => { window.dispatchEvent(new KeyboardEvent("keydown", {code: "Enter"}));'
                                          ' return window.__game.fastForward(u / 60 + 1); }', until)
                        pages[(kind, run)] = page
                for (kind, run), page in pages.items():
                    try:
                        page.wait_for_function('() => window.__game.replayed() !== null', timeout=60000)
                    except Exception as e:                       # a page that never reached its hash: the tests below say so
                        cls.errors.append(f'{kind} {run}: the replay never reached its hash ({type(e).__name__})')
                        continue
                    cls.runs[(kind, run)] = page.evaluate(
                        '() => { var g = window.__game, e = g.events();'
                        ' return { replayed: g.replayed(), counts: e.counts, layers: g.layers(), frames: g.state().frames,'
                        '   frozen: e.log.every(function (x) { return Object.isFrozen(x) && Object.isFrozen(x.data); }),'
                        '   types: e.log.map(function (x) { return x.type; }), steps: e.log.map(function (x) { return x.step; }) }; }')
            finally:
                browser.close()

    @staticmethod
    def game_part(replayed):
        """What the simulation owns: the hash, the step, the status and the event counts -- not what a layer reports."""
        return {k: v for k, v in replayed.items() if k != 'layers'}

    def test_no_page_error(self):
        self.assertEqual(self.errors, [])

    def test_the_frame_loop_and_fast_forward_reach_the_same_state(self):
        for kind in GAMES:
            frames, ff, again = (self.runs[(kind, r)] for r in ('frames', 'ff1', 'ff1-again'))
            self.assertGreater(frames['frames'], 30, f'{kind}: the real loop did not run')
            # the whole of it, the layers' report taken at the same step (S2: not read later, when a loop may have run on)
            self.assertEqual(frames['replayed'], ff['replayed'], kind)
            self.assertEqual(ff['replayed'], again['replayed'], kind)

    def test_twice_the_sparks_leave_the_game_unchanged(self):
        for kind in KINDS:                   # the rider throws its own particles inside its closure, not the effects layer's
            one, two = self.runs[(kind, 'ff1')]['replayed'], self.runs[(kind, 'ff2')]['replayed']
            self.assertGreater(one['layers']['effects']['spawned'], 0, f'{kind}: no spark was thrown, the test proves nothing')
            self.assertEqual(two['layers']['effects']['spawned'], 2 * one['layers']['effects']['spawned'], kind)
            self.assertEqual(self.game_part(one), self.game_part(two), f'{kind}: the number of sparks changed the game')

    def test_the_spark_count_is_the_one_of_the_hashed_step(self):
        for kind in KINDS:       # the loop runs on after the hash: what layers() says later may be more, never less
            r = self.runs[(kind, 'ff1')]
            self.assertGreater(r['replayed']['layers']['effects']['spawned'], 0, kind)
            self.assertLessEqual(r['replayed']['layers']['effects']['spawned'], r['layers']['effects']['spawned'], kind)

    def test_the_simulation_tells_what_happened_through_frozen_events(self):
        for kind in GAMES:
            r = self.runs[(kind, 'ff1')]
            self.assertTrue(r['frozen'], kind)
            self.assertEqual(r['types'][0], 'start', kind)
            self.assertEqual(r['counts']['start'], 1, kind)
            self.assertEqual(r['steps'], sorted(r['steps']), kind)
            self.assertEqual(set(r['layers']), {'effects', 'sound'}, kind)
        for kind in KINDS:
            r = self.runs[(kind, 'ff1')]
            self.assertGreater(r['counts']['score'], 0, kind)
            self.assertGreater(r['replayed']['counts']['score'], 0, f'{kind}: nothing scored before the hashed step')
        self.assertGreater(self.runs[('platformer', 'ff1')]['counts']['jump'], 0)
        self.assertGreater(self.runs[('platformer', 'ff1')]['counts']['land'], 0)
        self.assertGreater(self.runs[('shooter', 'ff1')]['counts']['fire'], 0)
        self.assertGreater(self.runs[('match', 'ff1')]['counts']['clear'], 0)

    def test_the_trajectories_are_the_recorded_ones(self):
        recorded = json.loads(TRAJECTORIES.read_text(encoding='utf-8'))['trajectories']
        got = {kind: self.game_part(self.runs[(kind, 'ff1')]['replayed']) for kind in GAMES}
        self.assertEqual(got, recorded)


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheSeamIsStrict(unittest.TestCase):
    """What replay(), the events, setLayer() and the hash do at their edges: each refuses or reports, none hides."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cm = _chromium()()
        cls.p = cls.cm.__enter__()
        cls.browser = _launch(cls.p)
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.cm.__exit__(None, None, None)
        cls.tmp.cleanup()

    def page(self, defn):
        type(self).n += 1
        f = Path(self.tmp.name) / f'g{self.n}.html'
        f.write_text(build_html(defn), encoding='utf-8')
        page = self.browser.new_page(viewport={'width': 1280, 'height': 720})
        self.errors = []
        page.on('pageerror', lambda e: self.errors.append(str(e)))
        page.goto(f.as_uri())
        page.wait_for_function('() => window.__game && window.__game.state().frames > 3', timeout=20000)
        self.addCleanup(page.close)
        return page

    def attempt(self, page, js, arg=None):
        return page.evaluate('(a) => { try { return { ok: (' + js + ')(a) }; } catch (e) { return { error: e.message }; } }', arg)

    REPLAY = "function (a) { return window.__game.replay(a, 10); }"

    def test_a_key_the_kind_does_not_take_is_refused_up_front(self):
        page = self.page(SAMPLES['match'])
        r = self.attempt(page, self.REPLAY, [[0, 'fire', True]])
        self.assertIn('bad replay entry', r.get('error', ''))
        self.assertIn('a match takes', r['error'])
        self.assertIn('ok', self.attempt(page, self.REPLAY, [[0, 'jump', True]]))
        page.keyboard.press('Enter')
        page.wait_for_timeout(500)
        self.assertEqual(self.errors, [])
        self.assertEqual(page.evaluate('() => window.__game.state().status'), 'playing')

    def test_a_shooter_takes_fire_and_a_runner_does_not(self):
        self.assertIn('ok', self.attempt(self.page(SAMPLES['shooter']), self.REPLAY, [[0, 'fire', True]]))
        r = self.attempt(self.page(SAMPLES['runner']), self.REPLAY, [[0, 'fire', True]])
        self.assertIn('a runner takes', r.get('error', ''))

    def test_a_replay_is_refused_while_the_game_is_playing_or_paused(self):
        page = self.page(SAMPLES['platformer'])
        page.keyboard.press('Enter')
        page.evaluate('() => window.__game.fastForward(0.5)')
        r = self.attempt(page, self.REPLAY, [[3, 'right', True]])
        self.assertIn('before the game starts', r.get('error', ''), 'playing')
        page.keyboard.press('KeyP')
        self.assertEqual(page.evaluate('() => window.__game.state().status'), 'paused')
        r = self.attempt(page, self.REPLAY, [[3, 'right', True]])
        self.assertIn('before the game starts', r.get('error', ''), 'paused')

    def test_a_setting_that_answers_differently_the_second_time_is_checked_and_used_as_one_value(self):
        page = self.page(SAMPLES['platformer'])
        js = ("function () { var n = 0, o = {}; Object.defineProperty(o, 'density', { enumerable: true, "
              "get: function () { n += 1; return n < 2 ? 1 : 50; } }); window.__game.setLayer('effects', o);"
              " return window.__game.layers().effects.density; }")
        self.assertEqual(self.attempt(page, js), {'ok': 1})
        r = self.attempt(page, "function () { return window.__game.setLayer('effects', { density: 50 }); }")
        self.assertIn('density must be 0 to 4', r.get('error', ''))

    def test_a_new_game_starts_from_no_events(self):
        page = self.page(SAMPLES['shooter'])
        page.keyboard.press('Enter')
        page.evaluate('() => window.__game.fastForward(60)')
        self.assertIn(page.evaluate('() => window.__game.state().status'), ('lost', 'won'))
        self.assertGreater(page.evaluate('() => window.__game.events().counts.lose + window.__game.events().counts.win'), 0)
        page.keyboard.press('Enter')
        e = page.evaluate('() => window.__game.events()')
        self.assertEqual((e['counts']['start'], e['counts']['lose'] + e['counts']['win']), (1, 0))
        self.assertEqual([x['type'] for x in e['log']], ['start'])

    def test_the_reset_hook_clears_the_queue_the_log_and_the_counts(self):
        page = self.page(SAMPLES['platformer'])
        page.keyboard.press('Enter')
        page.evaluate('() => window.__game.fastForward(2)')
        self.assertGreater(page.evaluate('() => window.__game.events().log.length'), 1)
        page.evaluate('() => window.__game.resetEvents()')
        after = page.evaluate('() => { var e = window.__game.events(); return { n: e.log.length, '
                              'total: Object.keys(e.counts).reduce(function (a, k) { return a + e.counts[k]; }, 0) }; }')
        self.assertEqual(after, {'n': 0, 'total': 0})

    def test_restore_clears_the_events_of_the_branch_the_solver_searched(self):
        for defn in (SAMPLES['platformer'], RIDER):
            page = self.page(defn)
            page.keyboard.press('Enter')
            page.evaluate('() => window.__game.fastForward(0.3)')
            snap = page.evaluate('() => window.__game.save()')
            fired = page.evaluate('(a) => { var g = window.__game; g.play(["right", "jump"], 240); return g.events().log.length; }')
            self.assertGreater(fired, 0, defn['kind'])
            page.evaluate('(a) => window.__game.restore(a)', snap)
            after = page.evaluate('() => { var e = window.__game.events(); return { n: e.log.length, '
                                  'total: Object.keys(e.counts).reduce(function (a, k) { return a + e.counts[k]; }, 0) }; }')
            self.assertEqual(after, {'n': 0, 'total': 0}, defn['kind'])
            # and the next branch counts only its own events
            page.evaluate('() => window.__game.play(["right", "jump"], 240)')
            self.assertGreater(page.evaluate('() => window.__game.events().log.length'), 0)
            self.assertEqual(self.errors, [])

    def test_a_solver_pick_is_silent_now_and_on_the_frames_after(self):
        # review of #663 S-1: pick() queued clear/score/win with the sound off and the next frame played them with it on
        defn = copy.deepcopy(SAMPLES['match'])
        defn['sound'] = True
        page = self.page(defn)
        page.keyboard.press('Enter')
        page.wait_for_timeout(300)
        self.assertTrue(page.evaluate('() => window.__game.layers().sound.on'),
                        'the page has no working sound (no audio in this browser): the test would prove nothing')
        before = page.evaluate('() => window.__game.layers().sound.played')
        score0 = page.evaluate('() => window.__game.state().score')
        scored0 = page.evaluate('() => window.__game.events().counts.score')   # events delivered so far
        right_after = page.evaluate(
            '() => { var g = window.__game, h = g.hint(); g.pick(h[0], h[1]);'
            ' return { played: g.layers().sound.played, score: g.state().score, delivered: g.events().counts.score }; }')
        # the pick worked (read through the game's state, not through the event counter)
        self.assertGreater(right_after['score'], score0, 'the pick scored nothing: the test proves nothing')
        # its events were delivered inside pick(), while the sound was off (NC20 removes exactly that flush)
        self.assertGreater(right_after['delivered'], scored0, 'the pick left its events queued for the next frame')
        self.assertEqual(right_after['played'], before, 'pick() played a tone')
        page.wait_for_timeout(600)                       # a dozen frames
        self.assertEqual(page.evaluate('() => window.__game.layers().sound.played'), before, 'a frame after pick() played its tones')
        self.assertEqual(self.errors, [])

    def test_a_tap_that_ends_a_match_game_delivers_its_last_events(self):
        # review of #663 S-3a: step() returns early once the game is over, so only the between-frames flush delivers them
        defn = copy.deepcopy(SAMPLES['match'])
        defn['levels'][0]['target'] = 30                # the first move that clears three wins
        page = self.page(defn)
        page.keyboard.press('Enter')
        page.wait_for_timeout(300)
        h = page.evaluate('() => window.__game.hint()')
        for cell in h:
            c = page.evaluate('(a) => window.__game.cellCenter(a.c, a.r)', cell)
            page.mouse.click(c['x'], c['y'])
        page.wait_for_timeout(600)
        self.assertEqual(page.evaluate('() => window.__game.state().status'), 'won')
        counts = page.evaluate('() => window.__game.events().counts')
        self.assertGreaterEqual(counts['clear'], 3, counts)
        self.assertGreater(counts['score'], 0, counts)
        self.assertEqual(counts['win'], 1, counts)
        self.assertEqual(self.errors, [])

    def test_the_hash_tells_apart_what_json_blurs(self):
        page = self.page(SAMPLES['platformer'])
        h = page.evaluate("""() => { var f = window.__game.hashOf;
          return { nan: f(NaN), inf: f(Infinity), ninf: f(-Infinity), nul: f(null), negz: f(-0), zero: f(0), und: f([undefined]),
                   nulls: f([null]), same: [f({a: 1, b: undefined}), f({a: 1})] }; }""")
        self.assertEqual(len({h['nan'], h['inf'], h['ninf'], h['nul'], h['negz'], h['zero']}), 6, h)
        self.assertNotEqual(h['und'], h['nulls'])
        self.assertEqual(h['same'][0], h['same'][1])
        r = self.attempt(page, "function () { return window.__game.hashOf({ f: function () {} }); }")
        self.assertIn('cannot be hashed', r.get('error', ''))


_RIDER_TAPE = r"""
const core = require(process.argv[1]), def = JSON.parse(process.argv[2]);
const g = core.create(def); let tape = '', n = 0;
while (g.S.status === 'playing' && n < def.time_limit_s * 60) {
  const inp = process.argv[3] === 'gas' ? { gas: true } : core.bot(g, process.argv[3]); tape += core.encode(inp); g.step(inp); n++; }
console.log(JSON.stringify({ tape: tape, status: g.S.status }));
"""


def rider_tape(style):
    """The input tape of a whole rider run by rider.js's own pilot, played in node: 'tricks' reaches the finish, 'gas' (gas held,
    never a hop) crashes out of its lives. The page plays the same tape step for step (tests/test_game_rider.py proves that)."""
    out = subprocess.run(['node', '-e', _RIDER_TAPE, str(ROOT / 'omni_prod/game_kit/rider.js'), json.dumps(RIDER), style],
                         capture_output=True, text=True, timeout=120)
    if out.returncode:
        raise AssertionError(out.stderr[-2000:])
    return json.loads(out.stdout)


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheRiderJoinsTheSeam(unittest.TestCase):
    """Game plan G0 + G4a: the rider's events go through host.emit into the queue, its sound through host.tone into the sound
    layer (so the layer's mute and counts govern it), and its closure's state is in the state hash."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        cls.runs = {}
        script, until = replay_script('rider')
        with tempfile.TemporaryDirectory() as tmp, _chromium()() as p:
            browser = _launch(p)
            try:
                for name, sound in (('sound', True), ('muted', False)):
                    defn = copy.deepcopy(RIDER)
                    defn['sound'] = sound
                    f = Path(tmp) / f'{name}.html'
                    f.write_text(build_html(defn), encoding='utf-8')
                    page = browser.new_page(viewport={'width': 1280, 'height': 720})
                    page.goto(f.as_uri())
                    page.wait_for_function('() => window.__game && window.__game.state().frames > 3', timeout=20000)
                    cls.runs[name] = page.evaluate(
                        """(a) => { try { var g = window.__game; g.replay(a[0], a[1]);
                          window.dispatchEvent(new KeyboardEvent("keydown", {code: "Enter"})); g.fastForward(a[1] / 60 + 1);
                          return { replayed: g.replayed(), counts: g.events().counts, layers: g.layers() }; }
                          catch (e) { return { error: e.message }; } }""", [script, until])
                # the three events the replay never reaches (review of #663, S-3b): a whole run to the finish, and one that crashes out
                for name, style, status in (('finish', 'tricks', 'won'), ('lost', 'gas', 'lost')):
                    run = rider_tape(style)
                    assert run['status'] == status, (style, run['status'])
                    f = Path(tmp) / f'{name}.html'
                    f.write_text(build_html(copy.deepcopy(RIDER)), encoding='utf-8')
                    page = browser.new_page(viewport={'width': 1280, 'height': 720})
                    page.goto(f.as_uri())
                    page.wait_for_function('() => window.__game && window.__game.state().frames > 3', timeout=20000)
                    page.evaluate('(t) => window.__game.layer.tape(t)', run['tape'])
                    cls.runs[name] = page.evaluate(
                        """() => { try { var g = window.__game;
                          window.dispatchEvent(new KeyboardEvent("keydown", {code: "Enter"})); g.fastForward(200);
                          return { counts: g.events().counts, status: g.state().status, layers: g.layers() }; }
                          catch (e) { return { error: e.message }; } }""")
            finally:
                browser.close()

    def test_no_event_was_refused(self):
        for name, r in self.runs.items():
            self.assertNotIn('error', r, name)

    def test_every_rider_event_is_counted(self):
        c = self.runs['sound']['counts']
        for t in ('item', 'trick', 'crash', 'respawn', 'jump', 'land'):
            self.assertGreater(c[t], 0, t)
        # review of #663 S-3b: the rider's other three kinds reach the queue too, each in a real run that ends the way it says
        fin, lost = self.runs['finish'], self.runs['lost']
        self.assertEqual((fin['status'], lost['status']), ('won', 'lost'))
        self.assertEqual((fin['counts']['finish'], fin['counts']['win'], fin['counts']['lost']), (1, 1, 0), fin['counts'])
        self.assertEqual((lost['counts']['lost'], lost['counts']['lose'], lost['counts']['finish']), (1, 1, 0), lost['counts'])
        self.assertGreater(fin['counts']['checkpoint'] + lost['counts']['checkpoint'], 0, 'no run passed a checkpoint')

    def test_the_riders_sound_goes_through_the_sound_layer(self):
        r = self.runs['sound']
        c, played = r['counts'], r['layers']['sound']['played']
        # the layer's own tones (start, jump, win, lose) and the rider's three host.tone calls (item, trick, crash), nothing else
        self.assertEqual(played, c['start'] + c['jump'] + c['win'] + c['lose'] + c['item'] + c['trick'] + c['crash'])
        self.assertTrue(r['layers']['sound']['on'])

    def test_a_muted_game_is_silent_for_the_rider_too(self):
        self.assertEqual(self.runs['muted']['layers']['sound'], {'on': False, 'played': 0})

    def test_sound_is_not_simulation_the_hash_is_the_same_muted_or_not(self):
        self.assertEqual(self.runs['sound']['replayed']['hash'], self.runs['muted']['replayed']['hash'])

    def test_the_hash_includes_the_riders_closure_state(self):
        # the hash text covers game.S (events, items, crashes ...): far longer than the host's own world (x, y, score, lives)
        self.assertGreater(int(self.runs['sound']['replayed']['hash'].split(':')[1]), 5000)


@unittest.skipUnless(shutil.which('node'), 'node is required to run the sound layer on its own')
class TheSoundLayerObeysTheMuteAtEveryTone(unittest.TestCase):
    """A solver (the rider's, #653) mutes the game while it plays by clearing DEF.sound and puts it back. The layer asks
    api.soundOn() at each tone, so it obeys whichever order the two changes were merged in."""

    def test_a_flag_flipped_between_two_tones_is_obeyed_both_ways(self):
        harness = (
            "var text = require('fs').readFileSync(process.argv[1], 'utf8'); var on = true, layer = null, made = 0;\n"
            "var window = { AudioContext: function () { this.currentTime = 0; this.destination = {}; this.createOscillator = function () { made += 1;\n"
            "  return { frequency: {}, connect: function () {}, start: function () {}, stop: function () {} }; };\n"
            "  this.createGain = function () { return { gain: {}, connect: function () {} }; }; } };\n"
            "var api = { soundOn: function () { return on; }, addLayer: function (l) { layer = l; } };\n"
            "new Function('api', 'window', '\"use strict\";' + text)(api, window);\n"
            "var out = [];\n"
            "layer.tone(440, 0.1); out.push(made);\n"
            "on = false; layer.tone(440, 0.1); layer.event({ type: 'jump', data: {} }); out.push(made);\n"
            "on = true; layer.event({ type: 'jump', data: {} }); out.push(made);\n"
            "out.push(layer.info());\n"
            "console.log(JSON.stringify(out));\n")
        out = subprocess.run(['node', '-e', harness, str(assemble.LAYERS_DIR / '20-sound.js')], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), [1, 1, 2, {'on': True, 'played': 2}])


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to judge the game page')
class TheGamePageIsJudgedByTheVisualCheck(unittest.TestCase):
    """Review of #646 (S2): a game now goes through the production chain, whose visual check (omni_prod.visual_qa) runs after
    game_probe. Here the REAL visual_qa script judges the REAL builder output (game.json, index.html from build_html, the images,
    app.py, .omni/project.json) at a computer's width and at a phone's, in a real Chromium: the request travels through the
    real RemoteSandboxRepositoryExecutor._run and its policy to a stand-in for the runner's endpoint that runs the staged
    script with this machine's Python (tests/test_game_probe_sandbox.runner)."""

    def setUp(self):
        if not os.environ.get('OMNI_CHROMIUM'):          # the script launches OMNI_CHROMIUM (the browser image sets it)
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                exe = p.chromium.executable_path
            os.environ['OMNI_CHROMIUM'] = exe
            self.addCleanup(os.environ.pop, 'OMNI_CHROMIUM', None)

    def test_the_game_passes_on_a_computer_and_on_a_phone(self):
        from omni_prod.autonomous_core import ExecutionReport
        from omni_prod.visual_qa import VisualQAExecutor
        from tests.test_game_probe_sandbox import game_repository, remote, runner, spec
        import socket
        repo, defn = game_repository()
        self.assertIn('.omni/project.json', repo)
        with socket.socket() as probe:                       # the manifest says port 8000, where another server may be listening:
            probe.bind(('127.0.0.1', 0))                     # the measured page must be the game's own, never a foreign server's
            port = probe.getsockname()[1]
        manifest = json.loads(repo['.omni/project.json'])
        manifest['port'] = port
        repo['.omni/project.json'] = json.dumps(manifest)
        self.assertIn('id="game-def"', repo['index.html'])
        self.assertIn(f"<title>{defn['title']}</title>", repo['index.html'])
        requests, plain = [], runner([])

        def own_port_only(req, timeout=None):
            with socket.socket() as s:
                s.settimeout(2)
                if s.connect_ex(('127.0.0.1', port)) == 0:
                    raise AssertionError(f'a server is already listening on {port}: the measured page could be a foreign one')
            requests.append(json.loads(req.data.decode()))
            return plain(req, timeout)
        stage = VisualQAExecutor(remote(own_port_only))
        before = ExecutionReport(True, (), 'threshold passed', 1)
        after = stage.check(repository=repo, spec=spec(), report=before)
        visual = stage.last_visual
        self.assertIs(after, before, visual)                     # passed: the report it was given goes on unchanged
        self.assertEqual(sorted(visual['viewports']), ['desktop', 'mobile'])
        for name, entry in visual['viewports'].items():
            self.assertEqual(entry['status'], 'PASS', (name, entry))
            self.assertGreater(entry['screenshot_bytes'], 0, name)          # the page was really drawn
            self.assertGreater(int(entry['controls'] or 0) + int(entry['text_elements'] or 0), 0, name)
        self.assertEqual([r['profile'] for r in requests], ['browser', 'browser'])


if __name__ == '__main__':
    unittest.main()
