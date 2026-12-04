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
