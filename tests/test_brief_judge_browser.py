"""The brief judge's measurements without a model in a real Chromium (omni_prod/game_free/play_judge.py, OMNI_BRIEF_JUDGE): a real touch on a real built page.
Browser-only: runs in browser-python's `game-free-playtest` job, where a skip fails. No model is asked: whether a picture "looks like a kick" is not tested anywhere here.
Mutations: tests/negative_controls/game_free_playtest_judge.json (browser)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from omni_prod.game_free import assemble, play_judge as PJ
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright  # noqa: F401
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

# action ("kick") moves a leg three steps after the press; action2 ("jump") is wired to nothing.
GAME = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'tap to play', win: 'w', lose: 'l' }, theme: { bg: '#123456', text: '#ffffff', accent: '#ffcc00' },"
        " controls: { move: 'stick', buttons: [{ name: 'action', label: 'kick', aria: 'kick' }, { name: 'action2', label: 'jump', aria: 'jump' }] },"
        " init: function (g) { g.state = { x: 100, y: 200, t: 0 }; g.track(g.state); g.play = { x: 0, y: 0, w: g.W, h: g.H }; },"
        " update: function (g, dt, input) { g.play = { x: 0, y: 0, w: g.W, h: g.H }; g.state.x += input.x * 4; if (input.pressed('action')) g.state.t = 20; if (g.state.t > 0) g.state.t -= 1; },"
        " draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); c.fillStyle = '#fc0'; c.fillRect(g.state.x, g.H / 2, 40, 80);"
        "   if (g.state.t > 0 && g.state.t < 18) c.fillRect(g.state.x + 40, g.H / 2 + 50, 60, 20); } });")


@unittest.skipUnless(HAVE_BROWSER or os.environ.get('CI_BRIEF_JUDGE_BROWSER'), 'no browser on this machine')
class TheJudgesRunWithoutAModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = assemble.build_page(GAME, title='t', lang='en', phone=True)
        cls.result = cls.play(cls.page)

    @staticmethod
    def play(page):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'index.html').write_text(page, encoding='utf-8')
            return PJ.judge_dir(d, P)

    def test_a_real_touch_is_timed_to_the_first_changed_picture_and_a_dead_button_has_none(self):
        self.assertEqual(self.result['status'], 'done', self.result)
        rows = {r['control']: r for r in self.result['response']}
        self.assertEqual(sorted(rows), ['jump', 'kick', 'stick'])
        self.assertTrue(1 <= rows['kick']['steps'] <= 6, rows)
        self.assertEqual(rows['kick']['ms'], round(rows['kick']['steps'] * 1000 / 60))
        self.assertIsNone(rows['jump']['steps'], rows)
        self.assertIsNotNone(rows['stick']['steps'], rows)

    def test_each_declared_button_is_pictured_by_its_own_name_and_label(self):
        self.assertEqual([(b['button'], b['label'], b['changed']) for b in self.result['buttons']], [('action', 'kick', True), ('action2', 'jump', False)])
        self.assertEqual(sorted(self.result['strips']), ['action', 'action2'])
        for b64 in self.result['strips'].values():
            self.assertLessEqual(len(b64), PJ.JUDGE_STRIP_CHARS)

    def test_the_pause_button_opens_and_returns_to_play(self):
        self.assertEqual(self.result['pause'], {'opens': True, 'returns': True}, self.result)

    def test_a_pause_button_that_does_nothing_is_seen(self):
        broken = self.page.replace("pauseBtn.addEventListener('click', function () { togglePause(); });", '')
        self.assertNotEqual(broken, self.page)
        self.assertEqual(self.play(broken)['pause'], {'opens': False})

    def test_a_pause_screen_that_does_not_return_is_seen(self):
        broken = self.page.replace("if (g.status === 'paused') togglePause(); else begin();", "if (g.status !== 'paused') begin();")
        self.assertNotEqual(broken, self.page)
        self.assertEqual(self.play(broken)['pause'], {'opens': True, 'returns': False})

    def test_the_script_the_sandbox_gets_runs_on_its_own_and_its_lines_are_read(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'index.html').write_text(self.page, encoding='utf-8')
            (Path(d) / 'judge.py').write_text(PJ.sandbox_script(P), encoding='utf-8')
            done = subprocess.run([sys.executable, 'judge.py'], cwd=d, capture_output=True, text=True, timeout=120)
        got = PJ.parse(done.stdout)
        self.assertIsNotNone(got, done.stderr[-1500:])
        self.assertEqual((got['status'], sorted(got['strips'])), ('done', ['action', 'action2']))
        self.assertLess(len(done.stdout), 100_000, 'the sandbox keeps the last 100,000 characters')


if __name__ == '__main__':
    unittest.main()
