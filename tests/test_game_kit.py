"""Warehouse 134, stage 1: the game runtime, the definition schema, the assembler and game_probe.

The schema tests run everywhere. The browser tests play every sample game in a real Chromium at a computer's width
and at a phone's width, and plant the faults game_probe exists to catch: each planted fault must be reported, or the
probe is the bug. They run in browser-python (tests/test_game_kit_in_ci.py keeps them there), where a skip fails.
"""
from __future__ import annotations

import copy
import json
import os
import unittest
from pathlib import Path

from omni_prod.game_kit import InvalidGame, KINDS, build_html, validate
from omni_prod.game_kit import assemble

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {k: json.loads((ROOT / 'omni_prod/game_kit/samples' / f'{k}.json').read_text(encoding='utf-8')) for k in KINDS}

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
        self.assertIn(f'var LAYERS_EXPECTED = {len(files)};', html)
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

    def test_a_runtime_without_the_marker_or_with_two_is_refused(self):
        ok = {'10-a.js': 'addLayer({name: "a"});'}
        self.refused('x', ok, 'exactly once, found 0')
        self.refused(assemble.LAYER_MARK * 2, ok, 'exactly once, found 2')

    def test_a_layer_file_named_otherwise_is_refused(self):
        self.refused(assemble.LAYER_MARK, {'effects.js': 'addLayer({name: "a"});'}, 'named NN-name.js')

    def test_an_empty_layer_or_one_that_could_close_the_script_is_refused(self):
        self.refused(assemble.LAYER_MARK, {'10-a.js': '  \n'}, 'is empty')
        self.refused(assemble.LAYER_MARK, {'10-a.js': 'var s = "</SCRIPT>";'}, 'closing script tag')
        self.refused(assemble.LAYER_MARK, {}, 'no layer files')

    def test_the_effects_do_not_draw_from_the_games_random_source(self):
        text = (assemble.LAYERS_DIR / '10-effects.js').read_text(encoding='utf-8')
        self.assertIsNone(__import__('re').search(r'(?<![A-Za-z])rnd\(', text))


@unittest.skipUnless(HAVE_BROWSER, 'playwright is required to play the games')
class TheTrajectoryIsDeterministic(unittest.TestCase):
    """Game plan G0. The same definition and the same input script give the same state hash: through the real frame loop
    (requestAnimationFrame, Enter pressed on the keyboard) and through fastForward, twice; with twice the sparks the hash
    does not move; and the hash is the recorded one (tests/fixtures/game_g0_trajectories.json), so a change to the rules
    of a game (gravity, speed, a score) is seen even when it is deterministic. The hash covers what the simulation owns:
    status, score, lives, time, level, steps, the game's random state, the held input and the whole world -- not a spark."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from omni_prod.game_kit.probe import _chromium, _launch
        cls.runs, cls.errors = {}, []
        with tempfile.TemporaryDirectory() as tmp, _chromium()() as p:
            browser = _launch(p)
            try:
                pages = {}
                for kind in KINDS:
                    f = Path(tmp) / f'{kind}.html'
                    f.write_text(build_html(SAMPLES[kind]), encoding='utf-8')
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
                    page.wait_for_function('() => window.__game.replayed() !== null', timeout=180000)
                    cls.runs[(kind, run)] = page.evaluate(
                        '() => { var g = window.__game, e = g.events();'
                        ' return { replayed: g.replayed(), counts: e.counts, layers: g.layers(), frames: g.state().frames,'
                        '   frozen: e.log.every(function (x) { return Object.isFrozen(x) && Object.isFrozen(x.data); }),'
                        '   types: e.log.map(function (x) { return x.type; }), steps: e.log.map(function (x) { return x.step; }) }; }')
            finally:
                browser.close()

    def test_no_page_error(self):
        self.assertEqual(self.errors, [])

    def test_the_frame_loop_and_fast_forward_reach_the_same_state(self):
        for kind in KINDS:
            frames, ff, again = (self.runs[(kind, r)] for r in ('frames', 'ff1', 'ff1-again'))
            self.assertGreater(frames['frames'], 30, f'{kind}: the real loop did not run')
            self.assertEqual(frames['replayed'], ff['replayed'], kind)
            self.assertEqual(ff['replayed'], again['replayed'], kind)

    def test_twice_the_sparks_leave_the_game_unchanged(self):
        for kind in KINDS:
            one, two = self.runs[(kind, 'ff1')], self.runs[(kind, 'ff2')]
            self.assertGreater(one['layers']['effects']['spawned'], 0, f'{kind}: no spark was thrown, the test proves nothing')
            self.assertEqual(two['layers']['effects']['spawned'], 2 * one['layers']['effects']['spawned'], kind)
            self.assertEqual(one['replayed'], two['replayed'], f'{kind}: the number of sparks changed the game')

    def test_the_simulation_tells_what_happened_through_frozen_events(self):
        for kind in KINDS:
            r = self.runs[(kind, 'ff1')]
            self.assertTrue(r['frozen'], kind)
            self.assertEqual(r['types'][0], 'start', kind)
            self.assertEqual(r['counts']['start'], 1, kind)
            self.assertGreater(r['counts']['score'], 0, kind)
            self.assertGreater(r['replayed']['counts']['score'], 0, f'{kind}: nothing scored before the hashed step')
            self.assertEqual(r['steps'], sorted(r['steps']), kind)
            self.assertEqual(set(r['layers']), {'effects', 'sound'}, kind)
        self.assertGreater(self.runs[('platformer', 'ff1')]['counts']['jump'], 0)
        self.assertGreater(self.runs[('platformer', 'ff1')]['counts']['land'], 0)
        self.assertGreater(self.runs[('shooter', 'ff1')]['counts']['fire'], 0)
        self.assertGreater(self.runs[('match', 'ff1')]['counts']['clear'], 0)

    def test_the_trajectories_are_the_recorded_ones(self):
        recorded = json.loads(TRAJECTORIES.read_text(encoding='utf-8'))['trajectories']
        got = {kind: self.runs[(kind, 'ff1')]['replayed'] for kind in KINDS}
        self.assertEqual(got, recorded)


if __name__ == '__main__':
    unittest.main()
