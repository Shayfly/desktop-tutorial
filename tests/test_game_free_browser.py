"""The free-form game kit and its probe, in a real Chromium (omni_prod/game_free). Browser-only: runs in browser-python's `game-free` job,
where a skip fails (v24-ci has no Chromium).

 - both reference games (a ski slalom and a penalty shoot-out: two different games written against the kit) pass the probe on a computer, a
   phone and a phone sideways, and fill the screen both ways round;
 - every fault the probe exists to catch is planted in a page and must be reported: a game that reads the clock, one that ignores every
   input, one that draws nothing, one that throws, one with no way to play on a phone, one that is too slow, a page with no game at all.
Mutations: tests/negative_controls/game_free.json (browser)."""
from __future__ import annotations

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
        # the cost is in draw(), which runs once per frame and not once per replayed step: software rasterising 260 large shadowed rectangles is ~16 fps
        heavy = ("c.shadowColor = '#ffffff'; c.shadowBlur = 40; for (var i = 0; i < 260; i++) { c.fillStyle = i % 2 ? g.theme.accent : '#ff3366'; "
                 "c.fillRect(20 + (i % 9) * 40 + g.state.x, 40 + (i % 7) * 50, 520, 360); } c.shadowBlur = 0;")
        r = self.probe(game(update='g.state.x = 5 + (g.steps % 7); input.x;', draw=heavy))
        self.assertIn('slow', kinds(r))

    def test_a_picture_the_game_never_draws_is_photo_unused(self):
        page = raw(game()).replace('<div id="touch" hidden></div>', '<div id="touch" hidden></div>\n<script>window.__photos = ["assets/148ai-photo-1.png"];</script>')
        self.assertIn('photo_unused', kinds(P.probe_html(page, files={'assets/148ai-photo-1.png': PHOTO}, passes=('computer',), bot=False)))

    def test_a_picture_that_is_not_an_image_is_photo_not_loaded(self):
        page = raw(game()).replace('<div id="touch" hidden></div>', '<div id="touch" hidden></div>\n<script>window.__photos = ["assets/148ai-photo-1.png"];</script>')
        self.assertIn('photo_not_loaded', kinds(P.probe_html(page, files={'assets/148ai-photo-1.png': b'not an image'}, passes=('computer',), bot=False)))

    def test_a_page_with_no_game_is_no_studio(self):
        r = self.probe(game().replace('Studio.game(', 'var unused = (').replace('});', '});'))
        self.assertIn('no_studio', kinds(r))


if __name__ == '__main__':
    unittest.main()
