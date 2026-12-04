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


def code_of(text):
    """The layer without its comments and strings: a word in a comment is not a name in the code."""
    import re
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)
    text = re.sub(r'//[^\n]*', ' ', text)
    return re.sub(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"", "''", text)


class TheLayersAreSealed(unittest.TestCase):
    """Game plan G0, binding architecture (the owner 2026-12-04): a layer cannot change the simulation because it cannot reach it."""

    def test_there_are_layer_files_to_scan(self):
        self.assertGreaterEqual(len(LAYERS), 2)

    def test_no_layer_names_the_simulation(self):
        import re
        for f in LAYERS:
            code = code_of(f.read_text(encoding='utf-8'))
            for pattern in FORBIDDEN:
                m = re.search(pattern, code)
                if m:
                    self.fail(f'{f.name}: a layer names {m.group(0)!r} ({pattern}): it must not reach the simulation')

    def test_the_scan_sees_the_reviewers_mutation(self):
        import re
        bad = code_of('api.addLayer({ drawWorld: function () { G.world.p.x += 0.5; } });')
        self.assertTrue(any(re.search(p, bad) for p in FORBIDDEN))
        ok = code_of('// the game input and G.world are not touched\nvar s = "seed";')
        self.assertFalse(any(re.search(p, ok) for p in FORBIDDEN))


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
            finally:
                browser.close()

    def test_no_event_was_refused(self):
        for name, r in self.runs.items():
            self.assertNotIn('error', r, name)

    def test_every_rider_event_is_counted(self):
        c = self.runs['sound']['counts']
        for t in ('item', 'trick', 'crash', 'respawn', 'jump', 'land'):
            self.assertGreater(c[t], 0, t)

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


if __name__ == '__main__':
    unittest.main()
