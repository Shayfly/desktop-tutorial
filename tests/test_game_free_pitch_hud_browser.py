"""A football pitch and the game's own HUD words, rendered and measured in a real Chromium (omni_prod/game_free/art.js `pitch`, studio.js `g.hud.line` and the text boxes,
probe.py `hud_overlap` and `player_too_small`). Browser-only: runs in browser-python's `game-free` job, where a skip fails.

The owner, 2026-12-21, about a football game built on his account: "it still looks like code". Two of the four faults:
 1. the pitch was a flat, half-transparent green rectangle with white lines that the model drew over the painted background: `Studio.art.pitch(c, g.play)` now draws a pitch
    (mown stripes, lines, centre circle and spot, penalty areas, a goal with a net at each end), opaque, on a phone upright, sideways and a small one;
 2. the game's own words (the stage, the half, a timer) were drawn on the canvas over the kit's HUD, the score and the pause button: `g.hud.line(key, text)` writes them inside
    the kit's HUD, and the kit measures the box of every string the game draws itself.
What is measured here is the render: the pixels of the canvas and the boxes of the texts, never the source of the game.
Two probe findings are ADVISORY (measures.layout_warnings, never a finding that refuses a build): hud_overlap and player_too_small (its 8% floor is an ESTIMATE, not measured on a real game).
Mutations: tests/negative_controls/game_free_pitch_hud.json (browser)."""
from __future__ import annotations

import contextlib
import io
import unittest
from unittest import mock

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from PIL import Image
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

SIZES = ((390, 844), (844, 390), (360, 640))      # a phone upright, sideways, and a small one
UPRIGHT = (390, 844)
STICK = "{ move: 'stick', buttons: [{ name: 'action2', label: 'T', aria: 'turbo' }] }"
MAGENTA = '#ff00ff'      # what the painter drew behind the pitch: a pitch that lets it show through is not a pitch


def football(*, scale=1.1, lines="g.hud.line('half', 'מחצית 1'); g.hud.line('clock', '12:34');", own_text='', bg=MAGENTA, init='', limit=''):
    """A football game built from the kit: a pitch from Studio.art.pitch in g.play, two characters, a ball, the HUD words through g.hud.line."""
    return ("Studio.game({ title: 'כדורגל', lang: 'he', texts: { start: 'go', win: 'w', lose: 'l' }, lives: 3, " + limit + "controls: " + STICK + ", "
            "init: function (g) { g.state.p = { x: 200, y: 400 }; g.track(g.state.p); " + init + " }, "
            "update: function (g, dt, input) { g.play = { x: 8, y: g.safe.top + 6, w: g.W - 16, h: g.H - g.safe.top - g.safe.bottom - 12 }; " + lines + " g.state.p.x += input.x; }, "
            "draw: function (g, c) { c.fillStyle = '" + bg + "'; c.fillRect(0, 0, g.W, g.H); var A = Studio.art, P = A.pitch(c, g.play); window.__P = P; "
            "A.character(c, P.field.x + P.field.w * 0.35, P.field.y + P.field.h * 0.6, { pose: 'idle', scale: " + str(scale) + " }); "
            "A.character(c, P.field.x + P.field.w * 0.65, P.field.y + P.field.h * 0.4, { pose: 'run', scale: " + str(scale) + ", face: -1, shirt: '#2a6df4' }); "
            "A.ball(c, P.field.x + P.field.w / 2 + 40, P.field.y + P.field.h / 2 + 30, 10, 0, 'soccer'); " + own_text + " } });")


def page_of(code, lang='he'):
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        return assemble.build_page(code, title='t', lang=lang)


@contextlib.contextmanager
def opened(code, size):
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            ctx = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True, device_scale_factor=1)
            page = ctx.new_page()
            page.set_content(page_of(code))
            page.wait_for_function('() => window.__studio')
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(700)
            yield page
        finally:
            browser.close()


def shot(page):
    im = Image.open(io.BytesIO(page.screenshot())).convert('RGB')
    return im, im.load()


def screen_of(page, rect):
    """A world-units rectangle {x, y, w, h} as screen pixels."""
    w = page.evaluate('() => window.__studio.world()')
    return {'x0': w['vox'] + rect['x'] * w['s'], 'y0': w['voy'] + rect['y'] * w['s'], 'x1': w['vox'] + (rect['x'] + rect['w']) * w['s'], 'y1': w['voy'] + (rect['y'] + rect['h']) * w['s']}


def lum(p):
    return 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]


def white(p):
    return min(p) > 225


def green(p):
    return p[1] > p[0] + 15 and p[1] > p[2] + 15


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePitchIsARealPitch(unittest.TestCase):
    def test_stripes_lines_centre_circle_and_two_goals_on_opaque_grass_on_three_phones(self):
        for size in SIZES:
            with self.subTest(size=size), opened(football(), size) as page:
                _, px = shot(page)
                pit = page.evaluate('() => window.__P')
                play = page.evaluate('() => window.__studio.declared().play')
                fld, horiz = pit['field'], pit['horizontal']
                self.assertEqual(horiz, size[0] >= size[1] or play['w'] >= play['h'], (size, pit))
                scr, whole = screen_of(page, fld), screen_of(page, play)
                # 1. mown stripes: along the length, ten bands, grass in every one, alternating light and dark; and the magenta behind it nowhere in the grass
                n, lums = 10, []
                for i in range(n):
                    t = (i + 0.5) / n
                    # sampled in the strip of grass between the pitch's edge and its touchline (no line, no player, no goal there): 2% of the short side from the edge
                    if horiz:
                        x, y = whole['x0'] + (whole['x1'] - whole['x0']) * t, whole['y0'] + (whole['y1'] - whole['y0']) * 0.02
                    else:
                        x, y = whole['x0'] + (whole['x1'] - whole['x0']) * 0.02, whole['y0'] + (whole['y1'] - whole['y0']) * t
                    p = px[int(x), int(y)]
                    self.assertTrue(green(p), (size, 'band', i, 'is not opaque grass', p))
                    lums.append(lum(p))
                diffs = [lums[i] - lums[i + 1] for i in range(n - 1)]
                self.assertTrue(all(abs(d) > 8 for d in diffs), (size, 'neighbouring stripes differ', [round(d, 1) for d in diffs]))
                self.assertTrue(all(diffs[i] * diffs[i + 1] < 0 for i in range(n - 2)), (size, 'and alternate', [round(d, 1) for d in diffs]))
                # 2. the centre spot, on the halfway line
                cx, cy = (scr['x0'] + scr['x1']) / 2, (scr['y0'] + scr['y1']) / 2
                self.assertTrue(white(px[int(cx), int(cy)]), (size, 'the centre spot', px[int(cx), int(cy)]))
                # 3. the centre circle: going from the centre ALONG the length (the halfway line runs across it) the first white after the spot is the circle's edge
                across = (scr['y1'] - scr['y0']) if horiz else (scr['x1'] - scr['x0'])
                edge = None
                for d in range(10, int(across / 2)):
                    q = px[int(cx - d), int(cy)] if horiz else px[int(cx), int(cy - d)]
                    if white(q):
                        edge = d
                        break
                self.assertIsNotNone(edge, (size, 'no centre circle'))
                self.assertTrue(0.08 * across <= edge <= 0.2 * across, (size, 'the circle is the size of a centre circle', edge, across))
                # 4. a goal at each end of the LENGTH, each with white posts in its mouth's box
                self.assertEqual(len(pit['goals']), 2)
                centres = []
                for gl in pit['goals']:
                    s = screen_of(page, gl)
                    whites = sum(1 for x in range(int(s['x0']), int(s['x1']) + 1) for y in range(int(s['y0']), int(s['y1']) + 1) if white(px[min(x, size[0] - 1), min(y, size[1] - 1)]))
                    self.assertGreater(whites, 15, (size, 'a goal has white posts', whites))
                    centres.append(((s['x0'] + s['x1']) / 2, (s['y0'] + s['y1']) / 2))
                along = abs(centres[0][0] - centres[1][0]) if horiz else abs(centres[0][1] - centres[1][1])
                self.assertGreater(along, 0.8 * ((scr['x1'] - scr['x0']) if horiz else (scr['y1'] - scr['y0'])), (size, 'the goals are at the two ends of the length', along))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheGamesWordsLiveInsideTheHud(unittest.TestCase):
    OWN = "g.gfx.text(c, 'שחקן 1', P.field.x + P.field.w * 0.35, P.field.y + P.field.h * 0.6 - 120, { size: 22 });"

    def test_hud_lines_are_written_by_the_kit_and_no_game_text_lies_over_the_hud_or_the_buttons(self):
        for size in SIZES:
            with self.subTest(size=size), opened(football(own_text=self.OWN, limit='timeLimit: 90, '), size) as page:
                st = page.evaluate('() => window.__studio.stats()')
                self.assertEqual(st['hud']['lines'], ['מחצית 1', '12:34'], st['hud'])
                self.assertTrue(any('מחצית 1' in t for t in st['hud']['rendered']), ('the kit drew the line inside its HUD', st['hud']))
                box = st['hud']['box']
                chips = page.evaluate("() => ['mute', 'pausebtn'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return { x0: r.left, y0: r.top, x1: r.right, y1: r.bottom }; })")
                targets = [{'x0': box['x'], 'y0': box['y'], 'x1': box['x'] + box['w'], 'y1': box['y'] + box['h']}] + chips
                self.assertTrue(st['textRects'], 'the game drew a text of its own and the kit measured it')
                for r in st['textRects']:
                    for t in targets:
                        self.assertFalse(min(r['x1'], t['x1']) - max(r['x0'], t['x0']) > 4 and min(r['y1'], t['y1']) - max(r['y0'], t['y0']) > 4, ('a game text over the HUD or a button', r, t))
                self.assertGreaterEqual(st['safe']['top'] * st['scale'] + 0.5, box['y'] + box['h'], 'and the band is reserved')

    def test_the_kits_own_hud_words_and_floating_numbers_are_not_counted_as_the_games(self):
        with opened(football(), UPRIGHT) as page:
            page.evaluate('() => window.__studio.stats()')
            st = page.evaluate('() => window.__studio.stats()')
            self.assertEqual(st['textRects'], [], ('the game drew no text, the HUD is the kit\'s', st['textRects']))

    def test_the_line_api_refuses_what_it_cannot_show_and_a_new_play_starts_with_none(self):
        once = "if (!window.__once) { window.__once = 1; g.hud.line('stale', 'old'); }"
        with opened(football(lines=once), UPRIGHT) as page:
            self.assertEqual(page.evaluate('() => window.__studio.stats().hud.lines'), ['old'])
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate('() => window.__studio.stats().hud.lines'), [], 'a new play does not inherit the last one\'s HUD words')
        tries = "window.__errs = []; [function () { g.hud.line('a b', 'x'); }, function () { g.hud.line('k', 'x'.repeat(41)); }, function () { g.hud.line('k', {}); }, " \
                "function () { for (var i = 0; i < 5; i++) g.hud.line('k' + i, 'x'); }].forEach(function (f) { try { f(); window.__errs.push('no error'); } catch (e) { window.__errs.push(e.message); } }); g.hud.line('k0', ''); g.hud.line('k1', '');"
        with opened(football(lines='', init=tries), UPRIGHT) as page:
            errs = page.evaluate('() => window.__errs')
            self.assertEqual(len(errs), 4, errs)
            self.assertTrue(all('g.hud.line' in e for e in errs), ('every bad call is refused with a message that names the call', errs))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheNewFindingsAreAdvice(unittest.TestCase):
    CROWDED = "g.gfx.text(c, 'שלב 5/1', 70, 30, { size: 26 }); g.gfx.text(c, '0:45', g.W - 60, 28, { size: 26 });"

    def probe(self, code):
        return P.probe_html(page_of(code), passes=('phone',), bot=False)

    def test_a_game_that_draws_its_own_stage_text_in_the_hud_band_is_told_so_and_never_refused(self):
        r = self.probe(football(own_text=self.CROWDED, lines=''))
        warned = r['measures']['phone'].get('layout_warnings') or []
        self.assertTrue(any(w.startswith('hud_overlap') for w in warned), r['measures']['phone'])
        self.assertNotIn('hud_overlap', {f['kind'] for f in r['findings']}, 'information, never a finding that refuses a build')

    def test_a_game_that_uses_the_kits_pitch_and_hud_line_gets_no_advice(self):
        r = self.probe(football())
        self.assertFalse(r['measures']['phone'].get('layout_warnings'), r['measures']['phone'])
        self.assertEqual([f['kind'] for f in r['findings'] if f['kind'] in ('hud_overlap', 'player_too_small')], [])

    def test_characters_a_third_of_the_floor_get_player_too_small_as_advice_and_normal_ones_do_not(self):
        small = self.probe(football(scale=0.3))
        warned = small['measures']['phone'].get('layout_warnings') or []
        self.assertTrue(any(w.startswith('player_too_small') for w in warned), small['measures']['phone'])
        self.assertIn('estimate', ' '.join(warned))
        self.assertNotIn('player_too_small', {f['kind'] for f in small['findings']}, 'advice, not a finding')

    def test_the_advice_functions_ignore_an_edge_that_only_touches_and_a_sideways_phone(self):
        w = {'W': 800, 'H': 400, 's': 1.0, 'voy': 0}
        st = {'hud': {'box': {'x': 10, 'y': 10, 'w': 100, 'h': 40}}, 'textRects': [{'t': 'x', 'x0': 110, 'y0': 12, 'x1': 150, 'y1': 30}], 'figures': {'count': 3, 'maxPx': 5}}
        self.assertEqual(P.hud_overlap_advice(st, [], w), [], 'a text that starts where the HUD ends is not over it')
        st['textRects'] = [{'t': 'x', 'x0': 100, 'y0': 12, 'x1': 150, 'y1': 30}]
        self.assertEqual(len(P.hud_overlap_advice(st, [], w)), 1)
        self.assertEqual(P.player_too_small_advice(st, {'h': 300}, w), [], 'only a phone held upright is measured')
        self.assertEqual(len(P.player_too_small_advice(st, {'h': 300}, {'W': 400, 'H': 800, 's': 1.0})), 1)
        self.assertEqual(P.PLAYER_MIN_SHARE, 0.08)


if __name__ == '__main__':
    unittest.main()
