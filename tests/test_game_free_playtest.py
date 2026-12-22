"""OMNI_GAME_PLAYTEST: the playtest pass of the free game's probe (omni_prod/game_free/probe.py `playtest`), without a browser.

A new task to upgrade what the customer sees: the owner's game turned sideways mid-play, tapped fast and pinched on a phone is
looked at in a real Chromium (tests/test_game_free_playtest_browser.py plays it). Here: the flag (an unknown value raises, the
owner's account only), the wiring (the probe is asked for it only when it is on, in the sandbox through the argv), and the rule
that what it finds is INFORMATION: it is in measures['playtest'] and never in the findings that fail a build.
Mutations: tests/negative_controls/game_free_playtest.json."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from omni_prod.game_free import builder as B
from omni_prod.game_free import flag as F
from omni_prod.game_free import probe as P

MINIMAL = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'tap to play', win: 'w', lose: 'l' }, theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, "
           "controls: { pointer: 'drag' }, init: function (g) { g.state.x = 50; }, update: function (g, dt, input) {}, "
           "draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); } });")
OK = {'ok': True, 'findings': [], 'measures': {}}


class TheFlag(unittest.TestCase):
    def test_off_by_default_and_owner_is_the_only_other_value(self):
        self.assertEqual(F.playtest_mode({}), 'off')
        self.assertEqual(F.playtest_mode({'OMNI_GAME_PLAYTEST': ' Owner '}), 'owner')
        self.assertEqual(F.PLAYTEST_MODES, ('off', 'owner'))

    def test_an_unknown_value_raises_and_is_never_read_as_off(self):
        for bad in ('on', 'true', '1', 'all', 'ownerr'):
            with self.assertRaises(ValueError, msg=bad):
                F.playtest_mode({'OMNI_GAME_PLAYTEST': bad})
            with self.assertRaises(ValueError, msg=bad):
                F.playtest_enabled(True, {'OMNI_GAME_PLAYTEST': bad})

    def test_it_is_on_only_for_the_owners_build(self):
        on = {'OMNI_GAME_PLAYTEST': 'owner'}
        self.assertTrue(F.playtest_enabled(True, on))
        self.assertFalse(F.playtest_enabled(False, on))
        self.assertFalse(F.playtest_enabled(True, {}))
        self.assertFalse(F.playtest_enabled(True, {'OMNI_GAME_PLAYTEST': 'off'}))


class TheWiring(unittest.TestCase):
    def repo(self):
        s = B.FreeState(build_id='b')
        s.request = 'x'
        return {f.path: f.content for f in B._patch(s, ('t', 'en', 'n', MINIMAL))}

    def stage(self, owner: bool, probe):
        stage = B.FreeProbeExecutor(probe)
        stage.state = B.FreeState(build_id='b', owner=owner)
        return stage

    def with_flag(self, value):
        import os
        from unittest import mock
        return mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': value})

    def test_the_probe_is_asked_for_the_playtest_only_for_the_owner_with_the_flag_on(self):
        asked = []

        def probe(page, files=None, **kw):
            asked.append(kw)
            return OK
        for value, owner, expect in (('owner', True, [{'play': True}]), ('owner', False, [{}]), ('off', True, [{}])):
            asked.clear()
            with self.with_flag(value):
                self.assertTrue(self.stage(owner, probe).execute(repository=self.repo(), spec=None).passed, (value, owner))
            self.assertEqual(asked, expect, (value, owner))

    def test_a_bad_flag_value_fails_the_probe_step_out_loud_and_says_which(self):
        with self.with_flag('maybe'):
            report = self.stage(True, lambda page, files=None, **kw: self.fail('must not run')).execute(repository=self.repo(), spec=None)
        self.assertFalse(report.passed)
        self.assertIn('OMNI_GAME_PLAYTEST', report.failures[0].message)

    def test_what_the_playtest_finds_is_information_and_fails_nothing(self):
        info = {'status': 'done', 'info': [{'kind': 'zoomed_after_pinch', 'message': 'zoomed'}], 'measures': {}}
        result = dict(OK, measures={'phone': {}, 'playtest': info})
        with self.with_flag('owner'):
            stage = self.stage(True, lambda page, files=None, **kw: result)
            report = stage.execute(repository=self.repo(), spec=None)
        self.assertTrue(report.passed)
        self.assertEqual(stage.last_probe['status'], 'passed')
        self.assertEqual(stage.last_probe['measures']['playtest']['info'][0]['kind'], 'zoomed_after_pinch')

    def test_the_art_file_travels_to_the_probe_on_both_roads_so_the_floor_can_be_measured(self):
        with self.with_flag('owner'):
            repo = dict(self.repo(), **{B.ART_FILE: '{"stages": [], "roles": []}'})
            seen = {}

            def probe(page, files=None, **kw):
                seen['local'] = sorted(files or {})
                return OK
            self.assertTrue(self.stage(True, probe).execute(repository=repo, spec=None).passed)
            self.assertIn(B.ART_FILE, seen['local'])

            class Sandbox:
                def _run(self, files, argv, name, profile=None):
                    seen['sandbox'] = sorted(files)
                    return {'returncode': 0, 'stdout': P.RESULT_PREFIX + json.dumps(OK)}
            stage = B.FreeProbeExecutor(None, Sandbox())
            stage.state = B.FreeState(build_id='b', owner=True)
            self.assertTrue(stage.execute(repository=repo, spec=None).passed)
            self.assertTrue(any(B.ART_FILE in name for name in seen['sandbox']), seen['sandbox'])
            seen.clear()
            self.assertTrue(self.stage(True, probe).execute(repository=self.repo(), spec=None).passed)
            self.assertNotIn(B.ART_FILE, seen['local'])                    # a game without generated art sends nothing new

    def test_the_art_file_travels_only_when_the_playtest_is_on(self):
        repo = dict(self.repo(), **{B.ART_FILE: '{"stages": [], "roles": []}'})
        for value, owner, expect in (('owner', True, True), ('owner', False, False), ('off', True, False)):
            seen = {}

            def probe(page, files=None, **kw):
                seen['files'] = sorted(files or {})
                return OK
            with self.with_flag(value):
                self.assertTrue(self.stage(owner, probe).execute(repository=repo, spec=None).passed, (value, owner))
            self.assertEqual(B.ART_FILE in seen['files'], expect, (value, owner))

            class Sandbox:
                def _run(self, files, argv, name, profile=None):
                    seen['sandbox'] = sorted(files)
                    return {'returncode': 0, 'stdout': P.RESULT_PREFIX + json.dumps(OK)}
            stage = B.FreeProbeExecutor(None, Sandbox())
            stage.state = B.FreeState(build_id='b', owner=owner)
            with self.with_flag(value):
                self.assertTrue(stage.execute(repository=repo, spec=None).passed, (value, owner))
            self.assertEqual(any(B.ART_FILE in name for name in seen['sandbox']), expect, ('sandbox', value, owner))

    def test_the_sandbox_run_gets_the_word_playtest_in_its_argv_only_when_it_is_on(self):
        class Sandbox:
            def __init__(self):
                self.argv = None

            def _run(self, files, argv, name, profile=None):
                self.argv = argv
                return {'returncode': 0, 'stdout': P.RESULT_PREFIX + json.dumps(OK)}
        for value, owner, expect in (('owner', True, True), ('owner', False, False), ('off', True, False)):
            sandbox = Sandbox()
            stage = B.FreeProbeExecutor(None, sandbox)
            stage.state = B.FreeState(build_id='b', owner=owner)
            with self.with_flag(value):
                stage.execute(repository=self.repo(), spec=None)
            self.assertEqual('playtest' in sandbox.argv, expect, (value, owner, sandbox.argv))

    def test_the_staged_probe_reads_the_word_from_its_argv(self):
        src = P.sandbox_script()
        self.assertIn("probe_dir('.', play=True) if 'playtest' in _sys.argv[1:] else probe_dir('.')", src)
        compile(src, 'staged_probe', 'exec')


class ThePlaytestPass(unittest.TestCase):
    def test_a_probe_without_the_word_never_runs_the_pass(self):
        called = []
        original = P.playtest
        P.playtest = lambda browser, url, *art: called.append(url) or {}
        try:
            class Browser:
                def close(self):
                    pass
            import contextlib

            class Playwright(contextlib.AbstractContextManager):
                def __exit__(self, *a):
                    return False
            seen = []
            orig_chromium, orig_run = P._chromium, P._run
            P._chromium = lambda: Playwright
            P._run = lambda browser, url, **kw: ([], {}) if seen.append(kw['where']) is None else None
            try:
                with __import__('tempfile').TemporaryDirectory() as d:
                    open(d + '/index.html', 'w').write('x')
                    off = P.probe_dir(d, launch=lambda p: Browser(), bot=False)
                    on = P.probe_dir(d, launch=lambda p: Browser(), bot=False, play=True)
            finally:
                P._chromium, P._run = orig_chromium, orig_run
        finally:
            P.playtest = original
        self.assertNotIn('playtest', off['measures'])
        self.assertIn('playtest', on['measures'])
        self.assertEqual(len(called), 1)
        self.assertEqual(on['findings'], [])
        self.assertTrue(on['ok'])


JPEG = b'\xff\xd8\xff\xe0' + b'x' * 40


class TheShots(unittest.TestCase):
    """PR3: the playtest's pictures are evidence of the build (0 USD, no model): they travel on lines of their own before the result line and are kept through visual QA's sink."""

    def line(self, name, data=JPEG, **kw):
        import base64
        return P.SHOT_PREFIX + json.dumps({'name': name, 'b64': base64.b64encode(data).decode(), **kw})

    def test_a_picture_line_is_read_back_and_nothing_else_is(self):
        text = '\n'.join([self.line('open'), self.line('sideways'), 'noise',
                          self.line('other'),                                  # a name the pass never takes
                          self.line('after_taps', b'not a jpeg'),              # not a JPEG
                          P.SHOT_PREFIX + '{"name": "open", "b64": "AAAA',     # a line the sandbox cut
                          P.SHOT_PREFIX + 'not json',
                          self.line('open', JPEG + b'later')])                 # a second one of a name: the first stays
        got = P.parse_shots(text)
        self.assertEqual(sorted(got), ['open', 'sideways'])
        self.assertEqual(got['open'], JPEG)

    def test_a_picture_over_the_size_limit_is_left_out(self):
        big = JPEG + b'y' * P.PLAYTEST_SHOT_CHARS
        self.assertEqual(P.parse_shots(self.line('open', big)), {})

    def test_the_result_line_does_not_carry_the_pictures_and_still_parses(self):
        result = {'ok': True, 'findings': [], 'measures': {'playtest': {'status': 'done', 'info': [], 'measures': {}}}}
        out = '\n'.join([self.line('open'), P.RESULT_PREFIX + json.dumps(result)])
        self.assertEqual(P.parse_result(out), result)
        self.assertEqual(list(P.parse_shots(out)), ['open'])

    def stage(self, sink):
        from omni_prod.visual_qa import VisualQAExecutor

        class Core:
            pass
        stage = B.FreeProbeExecutor(None)
        visual = VisualQAExecutor(stage)
        visual.screenshot_sink = sink
        core = Core()
        core.executor = visual
        stage.core = core
        return stage

    def result(self):
        import base64
        return {'ok': True, 'findings': [], 'measures': {'playtest': {'status': 'done', 'info': [], 'measures': {}, 'shots': {'open': base64.b64encode(JPEG).decode()}}}}

    def test_the_pictures_are_kept_through_visual_qas_sink_and_only_keys_stay_in_the_evidence(self):
        kept = []
        stage = self.stage(lambda name, data: kept.append((name, data)) or f'key/{name}')
        stage._kept_shots = {'sideways': JPEG}
        report = stage._report(self.result())
        self.assertTrue(report.passed)
        self.assertEqual(sorted(n for n, _ in kept), ['playtest-open', 'playtest-sideways'])
        rows = stage.last_probe['measures']['playtest']['shots']
        self.assertEqual(rows['open']['key'], 'key/playtest-open')
        self.assertEqual(rows['open']['bytes'], len(JPEG))
        self.assertNotIn('b64', json.dumps(stage.last_probe))
        self.assertNotIn('\\xff', json.dumps(stage.last_probe))
        self.assertIsNone(stage._kept_shots)

    def test_a_storage_error_or_no_sink_is_written_down_and_changes_no_verdict(self):
        def broken(name, data):
            raise OSError('storage down')
        stage = self.stage(broken)
        self.assertTrue(stage._report(self.result()).passed)
        self.assertEqual(stage.last_probe['measures']['playtest']['shots']['open']['error'], 'OSError')
        stage = self.stage(None)
        self.assertTrue(stage._report(self.result()).passed)
        self.assertIn('no screenshot sink', stage.last_probe['measures']['playtest']['shots_error'])
        bare = B.FreeProbeExecutor(None)                               # no engine at all
        self.assertTrue(bare._report(self.result()).passed)
        self.assertIn('no screenshot sink', bare.last_probe['measures']['playtest']['shots_error'])


class TheFloorMeasure(unittest.TestCase):
    """probe.floor_report: where the feet of the drawn characters are against the band .omni/art.json declares for the stage picture (pure: no browser)."""
    ART = {'stages': [{'path': 'assets/148ai-stage-1.png', 'walk_top': 0.67, 'walk_bottom': 0.95, 'walk_basis': 'declared by the request to Google, not measured'}]}

    def stage(self, **kw):
        return {'assets/148ai-stage-1.png': dict({'x': 0, 'y': 0, 'w': 800, 'h': 400, 'sy': 0, 'sh': 180, 'nh': 180, 'ch': 400, 'age': 10}, **kw)}

    def hero(self, feet, **kw):
        return {'canvas:60x120': dict({'x': 100, 'y': feet - 60, 'w': 30, 'h': 60, 'sy': 0, 'sh': 120, 'nh': 120, 'ch': 400, 'age': 10}, **kw)}

    def test_feet_above_in_and_below_the_band(self):
        for feet, where in ((160, 'above'), (320, 'in'), (399, 'below')):         # the band is rows 268..380 of a 400 row canvas
            rep = P.floor_report({**self.stage(), **self.hero(feet)}, self.ART)
            self.assertEqual((rep['status'], rep['rows'][0]['where']), ('measured', where), (feet, rep))
        rep = P.floor_report({**self.stage(), **self.hero(160)}, self.ART)
        self.assertEqual((rep['above'], rep['below'], rep['band_of_canvas']), (1, 0, [0.67, 0.95]))
        self.assertIn('not measured', rep['basis'])

    def test_a_cropped_stage_picture_moves_the_band_with_the_crop(self):
        # the game draws only the lower half of the picture (rows 90..180) over the whole canvas: the band 0.67..0.95 of the picture is rows 120.6..171, so on screen 0.34..0.9 of 400
        rep = P.floor_report({**self.stage(sy=90, sh=90), **self.hero(300)}, self.ART)
        self.assertEqual(rep['band_of_canvas'], [round(((0.67 * 180 - 90) / 90 * 400) / 400, 3), round(((0.95 * 180 - 90) / 90 * 400) / 400, 3)])

    def test_a_tolerance_of_a_tenth_of_the_band_and_no_more(self):
        band_top, height = 268.0, 112.0
        self.assertEqual(P.floor_report({**self.stage(), **self.hero(band_top - 0.09 * height)}, self.ART)['rows'][0]['where'], 'in')
        self.assertEqual(P.floor_report({**self.stage(), **self.hero(band_top - 0.11 * height)}, self.ART)['rows'][0]['where'], 'above')

    def test_what_could_not_be_measured_is_said_and_never_a_pass(self):
        self.assertEqual(P.floor_report({}, None)['status'], 'no_art')
        self.assertEqual(P.floor_report({}, {'stages': []})['status'], 'no_art')
        self.assertEqual(P.floor_report(self.hero(300), self.ART)['status'], 'no_stage_drawn')
        self.assertEqual(P.floor_report({**self.stage(age=5000), **self.hero(300)}, self.ART)['status'], 'no_stage_drawn')        # drawn long ago: not on the screen now
        bad = {'stages': [{'path': 'assets/148ai-stage-1.png'}]}
        self.assertEqual(P.floor_report({**self.stage(), **self.hero(300)}, bad)['status'], 'no_band')
        self.assertEqual(P.floor_report({**self.stage(), **self.hero(300)}, {'stages': [dict(self.ART['stages'][0], walk_top=0.9, walk_bottom=0.5)]})['status'], 'no_band')

    def test_only_character_sized_pictures_count_and_a_stale_one_does_not(self):
        draws = {**self.stage(), **self.hero(160), 'canvas:4x4': {'x': 0, 'y': 0, 'w': 4, 'h': 4, 'sy': 0, 'sh': 4, 'nh': 4, 'ch': 400, 'age': 1},
                 'canvas:big': {'x': 0, 'y': 0, 'w': 800, 'h': 380, 'sy': 0, 'sh': 380, 'nh': 380, 'ch': 400, 'age': 1}, 'old': {'x': 0, 'y': 0, 'w': 30, 'h': 60, 'sy': 0, 'sh': 60, 'nh': 60, 'ch': 400, 'age': 9999}}
        self.assertEqual(P.floor_report(draws, self.ART)['characters'], 1)

    def test_the_hook_is_installed_only_for_a_game_with_stages_and_reads_the_art_file(self):
        src = open(P.__file__, encoding='utf-8').read()
        self.assertIn("if has_art:\n        page.add_init_script(_DRAW_HOOK)", src)
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(P._read_art(d))
            (Path(d) / '.omni').mkdir()
            (Path(d) / '.omni' / 'art.json').write_text('{"stages": []}', encoding='utf-8')
            self.assertEqual(P._read_art(d), {'stages': []})
            (Path(d) / '.omni' / 'art.json').write_text('not json', encoding='utf-8')
            self.assertIsNone(P._read_art(d))


class ThePassNeverBreaksTheProbe(unittest.TestCase):
    """The pass is information only: what it raises is one information line, and the probe returns what it would have without the pass."""

    def test_a_pass_that_raises_is_one_information_line_and_not_run(self):
        def broken(browser, url, art=None):
            raise RuntimeError('cannot open a context')
        import unittest.mock as mock
        with mock.patch.object(P, 'playtest', broken):
            out = P._playtest_safely(object(), 'http://x', None)
        self.assertEqual(out['status'], 'NOT_RUN')
        self.assertEqual([i['kind'] for i in out['info']], ['playtest_error'])
        self.assertIn('RuntimeError: cannot open a context', out['reason'])

    def test_a_pass_that_works_is_returned_as_it_is(self):
        import unittest.mock as mock
        done = {'status': 'done', 'info': [], 'measures': {}}
        with mock.patch.object(P, 'playtest', lambda browser, url, art=None: done):
            self.assertIs(P._playtest_safely(object(), 'http://x', None), done)


if __name__ == '__main__':
    unittest.main()
