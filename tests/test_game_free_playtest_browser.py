"""The playtest pass in a real Chromium (omni_prod/game_free/probe.py `playtest`, OMNI_GAME_PLAYTEST): a new task to upgrade what the
customer sees. The game is turned sideways while it plays, tapped fast and pinched on a phone. Browser-only: runs in browser-python's
`game-free-playtest` job, where a skip fails. What is found is INFORMATION: measures['playtest']['info'], never `findings`.

 - the reference games (the ski slalom and the hero game) come through the whole pass with nothing to report, and the pass says what it measured;
 - a page a finger can pinch-zoom (the meta tag's maximum-scale and touch-action taken out) is reported as zoomed;
 - a declared object that is outside the world after the phone turned is reported;
 - a page with no Studio game is NOT_RUN with its reason, never a pass.
Not covered, said plainly: the zoom that iOS Safari does on quick taps. Chromium does not do it, so rapid_taps passes here whatever Safari does.
Mutations: tests/negative_controls/game_free_playtest.json (browser)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright  # noqa: F401
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {n: (ROOT / f'omni_prod/game_free/samples/{n}.js').read_text(encoding='utf-8') for n in ('ski', 'hero')}
OUTSIDE = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'tap to play', win: 'w', lose: 'l' }, theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' },"
           " init: function (g) { g.state.p = { x: g.W + 100, y: 300 }; g.track(g.state.p); g.play = { x: 0, y: 0, w: g.W, h: g.H }; },"
           " update: function (g, dt, input) { g.play = { x: 0, y: 0, w: g.W, h: g.H }; },"
           " draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); c.fillStyle = '#fc0'; c.fillRect(g.state.p.x - 10, g.state.p.y - 10, 20, 20); } });")


# the kit asks a phone to fit the screen no more (landscape only, the owner 2026-12-24); the pass still answers a page that does, so one is planted: the button shows after the first resize (a touch page fires one as it loads)
ASKS = ("<script>window.addEventListener('resize', function once() { window.removeEventListener('resize', once); setTimeout(function () { "
        "var old = document.getElementById('screen-fit'); if (old) old.id = 'screen-fit-kit'; var b = document.createElement('button'); b.id = 'screen-fit'; "
        "b.style.cssText = 'position:absolute;left:40px;top:40px;width:120px;height:60px;z-index:999'; b.onclick = function () { b.remove(); }; document.body.appendChild(b); }, 100); });</script>")


def played(html: str) -> dict:
    return P.probe_html(html, passes=('phone',), bot=False, play=True)


def kinds(result: dict) -> list[str]:
    return [i['kind'] for i in result['measures']['playtest']['info']]


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePlaytestOnRealGames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {n: assemble.build_page(c, title=n, lang='en') for n, c in SAMPLES.items()}
        cls.results = {n: P.probe_html(h, passes=('phone',), bot=False, play=True) for n, h in cls.pages.items()}

    def test_the_reference_games_have_nothing_to_report_and_the_pass_says_what_it_measured(self):
        for n, r in self.results.items():
            pt = r['measures']['playtest']
            self.assertEqual(pt['status'], 'done', n)
            self.assertEqual(pt['info'], [], n)
            self.assertEqual(sorted(set(pt['measures']) - {'turn_notice'}), ['after_pinch', 'after_taps', 'before', 'sideways', 'upright_again'], n)
            self.assertNotIn('turn_notice', pt['measures'], n)          # landscape only (the owner 2026-12-24): a play on a phone is the same wide world both ways, so nothing is asked of the player
            self.assertEqual(pt['measures']['sideways']['cw'], 844, n)
            self.assertEqual(pt['measures']['upright_again']['cw'], 390, n)
            self.assertEqual(pt['measures']['after_pinch']['scale'], 1, n)
        # a page that asks to fit the screen is answered: the pass taps the button once
        planted = self.pages['ski'].replace('</body>', ASKS + '</body>')
        self.assertNotEqual(planted, self.pages['ski'])
        self.assertEqual(played(planted)['measures']['playtest']['measures'].get('turn_notice'), ['sideways'])

    def test_the_pass_is_not_run_unless_asked_for(self):
        r = P.probe_html(self.pages['ski'], passes=('phone',), bot=False)
        self.assertNotIn('playtest', r['measures'])


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePicturesAreTaken(unittest.TestCase):
    """PR3: three small JPEGs of the screen as the player has it (open, sideways, after the fast taps), kept as evidence of the build."""

    def test_the_pass_takes_three_small_jpegs_that_fit_a_line_of_the_sandbox(self):
        import base64
        r = played(assemble.build_page(SAMPLES['ski'], title='ski', lang='en'))
        shots = r['measures']['playtest']['shots']
        self.assertEqual(sorted(shots), sorted(P.PLAYTEST_SHOTS))
        for name, text in shots.items():
            self.assertLessEqual(len(text), P.PLAYTEST_SHOT_CHARS, name)
            self.assertEqual(base64.b64decode(text)[:3], b'\xff\xd8\xff', name)
        self.assertNotIn('shots_skipped', r['measures']['playtest']['measures'])

    def test_the_staged_script_prints_each_picture_on_its_own_line_before_one_whole_result_line(self):
        import os
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'index.html').write_text(assemble.build_page(SAMPLES['ski'], title='ski', lang='en'), encoding='utf-8')
            (Path(d) / 'probe_main.py').write_text(P.sandbox_script(), encoding='utf-8')
            done = subprocess.run([sys.executable, 'probe_main.py', 'playtest'], cwd=d, capture_output=True, text=True, timeout=600, env=dict(os.environ))
        lines = done.stdout.splitlines()
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        shot_lines = [i for i, line in enumerate(lines) if line.startswith(P.SHOT_PREFIX)]
        result_lines = [i for i, line in enumerate(lines) if line.startswith(P.RESULT_PREFIX)]
        pass_line = [i for i, line in enumerate(lines) if line.startswith(P.PLAYTEST_PREFIX)]
        started = [i for i, line in enumerate(lines) if line == P.PLAYTEST_START]
        self.assertEqual(len(shot_lines), 3)
        self.assertEqual(len(result_lines), 2)                      # the measurement's line, printed before the pass starts, and again last
        self.assertEqual((len(pass_line), len(started)), (1, 1))
        self.assertLess(result_lines[0], started[0])
        self.assertLess(started[0], min(shot_lines))
        self.assertLess(max(shot_lines), pass_line[0])
        self.assertLess(pass_line[0], result_lines[1])
        self.assertEqual(sorted(P.parse_shots(done.stdout)), sorted(P.PLAYTEST_SHOTS))
        parsed = P.parse_result(done.stdout)
        self.assertNotIn('playtest', parsed['measures'])
        pt = P.parse_playtest(done.stdout)
        self.assertEqual(pt['status'], 'done')
        self.assertNotIn('shots', pt)
        self.assertLess(len(lines[result_lines[1]]), 20_000)
        tail = done.stdout[-100_000:]                              # what the sandbox keeps
        self.assertIsNotNone(P.parse_result(tail))
        self.assertIsNotNone(P.parse_playtest(tail))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePlantedFaultsAreInformation(unittest.TestCase):
    def test_a_page_a_finger_can_zoom_is_reported_and_refuses_nothing(self):
        loose = assemble.build_page(SAMPLES['ski'], title='ski', lang='en').replace(',maximum-scale=1', '').replace('touch-action:none', 'touch-action:auto')
        loose = loose.replace('function resetZoom() {', 'function resetZoom() { return;').replace('if (e.touches && e.touches.length > 1) e.preventDefault();', '').replace('user-scalable=no', 'user-scalable=yes')          # and the kit's own refusal of a second finger and its undoing of a zoom (2026-12-21) taken out: the fault the pass looks for
        r = played(loose)
        self.assertIn('zoomed_after_pinch', kinds(r))
        self.assertGreater(r['measures']['playtest']['measures']['after_pinch']['scale'], P.PLAYTEST_ZOOM_TOLERANCE)
        self.assertTrue(r['ok'])
        self.assertEqual(r['findings'], [])

    def test_something_declared_that_is_outside_the_world_after_the_turn_is_reported_and_refuses_nothing(self):
        r = played(assemble.build_page(OUTSIDE, title='t', lang='en'))
        self.assertIn('tracked_outside_after_turn', kinds(r))
        plain = P.probe_html(assemble.build_page(OUTSIDE, title='t', lang='en'), passes=('phone',), bot=False)
        self.assertEqual(r['findings'], plain['findings'])          # the pass adds nothing to what fails a build
        self.assertEqual(r['ok'], plain['ok'])

    def test_a_page_with_no_game_is_not_run_with_its_reason(self):
        r = played('<!doctype html><html><body><p>no game here</p></body></html>')
        pt = r['measures']['playtest']
        self.assertEqual(pt['status'], 'NOT_RUN')
        self.assertIn('no running Studio game', pt['reason'])
        self.assertEqual(pt['info'], [])


def png(w: int, h: int, rgb=(40, 120, 60)) -> bytes:
    """A solid PNG of the given size, from the standard library alone."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b''.join(b'\x00' + bytes(rgb) * w for _ in range(h))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')


def with_floor(feet_of_height: float) -> dict:
    """A game with generated art: its stage picture is drawn by the kit's backdrop and one character picture is drawn at `feet_of_height` of the world's height."""
    import json
    code = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Press space or tap to play this test game', win: 'w', lose: 'l' }, theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' }, controls: { pointer: 'drag' },"
            " init: function (g) { g.state.p = { x: 200, y: 200 }; g.track(g.state.p); g.play = { x: 0, y: 0, w: g.W, h: g.H }; },"
            " update: function (g, dt, input) { g.play = { x: 0, y: 0, w: g.W, h: g.H }; },"
            " draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); Studio.art.backdrop(c, g, g.stage(0), { parallax: 0 });"
            " Studio.art.sprite(c, g.hero(), g.W / 2, g.H * %s, g.H * 0.2, { face: 1 }); } });" % feet_of_height)
    art = {'hero': 'assets/148ai-hero-1.png', 'stages': ['assets/148ai-stage-1.png']}
    declared = {'schema': '148ai.free-game-art/1', 'roles': [], 'stages': [{'path': 'assets/148ai-stage-1.png', 'walk_top': 0.67, 'walk_bottom': 0.95,
                                                                          'walk_basis': 'declared by the request to Google, not measured'}]}
    return {'html': assemble.build_page(code, title='t', lang='en', art=art),
            'files': {'assets/148ai-stage-1.png': png(320, 180), 'assets/148ai-hero-1.png': png(60, 120, (200, 60, 60)), '.omni/art.json': json.dumps(declared).encode()}}


def floor_played(feet: float) -> dict:
    g = with_floor(feet)
    return P.probe_html(g['html'], files=g['files'], passes=('phone',), bot=False, play=True)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheFeetAgainstTheDeclaredFloor(unittest.TestCase):
    """The owner's soccer build (2026-12-21): the characters stood at the height of the balconies. Measured against the band the request to Google declared."""

    def test_feet_above_the_declared_band_are_reported_with_their_basis_and_refuse_nothing(self):
        r = floor_played(0.40)
        floor = r['measures']['playtest']['measures']['floor']
        self.assertEqual(floor['open']['status'], 'measured', floor)
        self.assertEqual((floor['open']['above'], floor['open']['below']), (1, 0))
        self.assertIn('not measured', floor['open']['basis'])
        self.assertIn('feet_outside_floor_band', kinds(r))
        self.assertIn('sideways', floor)
        g = with_floor(0.40)
        plain = P.probe_html(g['html'], files=g['files'], passes=('phone',), bot=False)
        self.assertEqual(r['findings'], plain['findings'])           # the pass adds nothing to what fails a build

    def test_feet_on_the_band_report_nothing(self):
        r = floor_played(0.80)
        floor = r['measures']['playtest']['measures']['floor']
        self.assertEqual((floor['open']['status'], floor['open']['above'], floor['open']['below']), ('measured', 0, 0), floor)
        self.assertNotIn('feet_outside_floor_band', kinds(r))

    def test_feet_below_the_band_are_reported_too(self):
        r = floor_played(1.0)
        self.assertEqual(r['measures']['playtest']['measures']['floor']['open']['below'], 1)

    def test_a_game_without_generated_stages_is_not_hooked_and_has_no_floor_measure(self):
        r = played(assemble.build_page(SAMPLES['ski'], title='ski', lang='en'))
        self.assertNotIn('floor', r['measures']['playtest']['measures'])


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePassThatBreaksIsNotAFailureOfTheGame(unittest.TestCase):
    def played(self, patch):
        from unittest import mock
        html = assemble.build_page(SAMPLES['ski'], title='ski', lang='en')
        plain = P.probe_html(html, passes=('phone',), bot=False)
        with mock.patch.object(P, 'playtest', patch):
            asked = P.probe_html(html, passes=('phone',), bot=False, play=True)
        return plain, asked

    def test_a_context_that_cannot_be_opened_leaves_the_verdict_of_the_probe_as_it_was(self):
        def no_context(browser, url, art=None):
            browser.new_context = None                                   # the next call on the real browser then raises, as a browser that cannot open a context does
            return P.playtest_original(browser, url, art)
        P.playtest_original = P.playtest
        try:
            plain, asked = self.played(no_context)
        finally:
            del P.playtest_original
        self.assertEqual((asked['ok'], asked['findings']), (plain['ok'], plain['findings']))
        self.assertEqual(asked['measures']['playtest']['status'], 'NOT_RUN')
        self.assertEqual(asked['measures']['playtest']['info'][0]['kind'], 'playtest_error')

    # 2026-12-22: a game that locks up once the pass taps the turn's notice (after the screen was turned) used to cost the whole sandbox step: exit 124 with no result
    # line, three attempts, a failed build. The measurement's line is printed before the pass starts, and the pass has its own clock.
    def test_a_game_that_locks_up_during_the_pass_ends_by_itself_with_the_measurement_and_a_pass_that_is_not_run(self):
        import os
        import subprocess
        import sys
        import tempfile
        import time
        page = assemble.build_page(SAMPLES['ski'], title='ski', lang='en')
        stuck = ("<script>['pointerdown', 'touchstart', 'click'].forEach(function (n) { document.addEventListener(n, function (e) { "
                 "if (e.target && e.target.closest && e.target.closest('#screen-fit')) { for (;;) {} } }, true); });</script></body>")      # the game locks up when the turn's notice is tapped
        page = page.replace('</body>', ASKS + stuck)
        self.assertIn('for (;;)', page)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'index.html').write_text(page, encoding='utf-8')
            (Path(d) / 'probe_main.py').write_text(P.sandbox_script(), encoding='utf-8')
            began = time.monotonic()
            done = subprocess.run([sys.executable, 'probe_main.py', 'playtest', 'budget=60'], cwd=d, capture_output=True, text=True, timeout=300, env=dict(os.environ))
            took = time.monotonic() - began
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        self.assertLess(took, P.SANDBOX_STEP_SECONDS - 20, took)                 # well inside the 150 s of the step
        result = P.parse_result(done.stdout)
        self.assertIsNotNone(result, done.stdout[-500:])
        self.assertTrue(result['ok'], result['findings'])
        self.assertNotIn('playtest', result['measures'])
        pt = P.parse_playtest(done.stdout)
        self.assertIsNotNone(pt)
        self.assertEqual(pt['status'], 'NOT_RUN')
        self.assertIn('did not finish', pt['reason'])          # the lock-up was reached: not a pass skipped for lack of time
        self.assertTrue(P.playtest_started(done.stdout))

    def test_the_measurement_handed_over_before_the_pass_says_a_failing_game_failed(self):
        # The line printed before the pass is the only one left when the pass dies: a failing game must not be ok in it (review of #895, S1).
        import tempfile
        page = assemble.build_page(SAMPLES['ski'], title='ski', lang='en').replace('</body>', "<script>throw new Error('planted');</script></body>")
        handed = []
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'index.html').write_text(page, encoding='utf-8')
            final = P.probe_dir(d, passes=('phone',), bot=False, play=True, on_measured=lambda r: handed.append(json.loads(json.dumps(r))) or 'the test needs no pass')
        self.assertFalse(final['ok'])
        self.assertEqual(len(handed), 1)
        self.assertEqual((handed[0]['ok'], handed[0]['findings']), (False, final['findings']))
        self.assertEqual(final['measures']['playtest']['status'], 'NOT_RUN')


if __name__ == '__main__':
    unittest.main()
