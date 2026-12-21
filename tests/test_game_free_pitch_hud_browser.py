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


PLAY = "g.play = { x: 8, y: g.safe.top + 6, w: g.W - 16, h: g.H - g.safe.top - g.safe.bottom - 12 };"


def football(*, scale=1.1, lines="g.hud.line('half', 'מחצית 1'); g.hud.line('clock', '12:34');", own_text='', bg=MAGENTA, init='', limit='', scores=True, update=''):
    """A football game built from the kit: a pitch from Studio.art.pitch in g.play, two characters, a ball, the HUD words through g.hud.line."""
    return ("Studio.game({ title: 'כדורגל', lang: 'he', texts: { start: 'go', win: 'w', lose: 'l' }, lives: 3, " + limit + "controls: " + STICK + ", "
            "init: function (g) { g.state.p = { x: 200, y: 400 }; g.track(g.state.p); " + PLAY + " " + init + " }, "
            "update: function (g, dt, input) { " + PLAY + " " + lines + " g.state.p.x += input.x; " + ("if (g.steps % 20 === 5) g.addScore(10, g.W / 2, g.H / 2); " if scores else "") + update + " }, "
            "draw: function (g, c) { c.fillStyle = '" + bg + "'; c.fillRect(0, 0, g.W, g.H); var A = Studio.art, P = A.pitch(c, g.play); window.__P = P; "
            "A.character(c, P.field.x + P.field.w * 0.35, P.field.y + P.field.h * 0.6, { pose: 'idle', scale: (window.__scale || " + str(scale) + ") }); "
            "A.character(c, P.field.x + P.field.w * 0.65, P.field.y + P.field.h * 0.4, { pose: 'run', scale: (window.__scale || " + str(scale) + "), face: -1, shirt: '#2a6df4' }); "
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
                self.assertEqual(horiz, play['w'] >= play['h'], (size, pit))
                scr, whole = screen_of(page, fld), screen_of(page, pit['rect'])      # the pitch as drawn (capped in length, in the middle of g.play)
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
                # 3. the centre circle, at the place and size the function reports: most of eight points of its ring are white (a player or the ball may stand on one or two of them)
                circ = pit['circle']
                self.assertTrue(0.08 * min(fld['w'], fld['h']) <= circ['r'] <= 0.2 * min(fld['w'], fld['h']), (size, 'a centre circle is that size', circ))
                import math
                ring = 0
                for a in range(8):
                    x, y = circ['x'] + circ['r'] * math.cos(a * math.pi / 4), circ['y'] + circ['r'] * math.sin(a * math.pi / 4)
                    wx = page.evaluate('() => window.__studio.world()')
                    sx, sy = wx['vox'] + x * wx['s'], wx['voy'] + y * wx['s']
                    ring += any(min(px[min(max(int(sx) + dx, 0), size[0] - 1), min(max(int(sy) + dy, 0), size[1] - 1)]) > 185 for dx in range(-3, 4) for dy in range(-3, 4))
                self.assertGreaterEqual(ring, 6, (size, 'the ring of the centre circle', ring))
                # 4. a goal at each end of the LENGTH, each with white posts in its mouth's box
                self.assertEqual(len(pit['goals']), 2)
                centres = []
                for gl in pit['goals']:
                    s = screen_of(page, gl)
                    whites = sum(1 for x in range(int(s['x0']), int(s['x1']) + 1) for y in range(int(s['y0']), int(s['y1']) + 1) if min(px[min(x, size[0] - 1), min(y, size[1] - 1)]) > 185)
                    self.assertGreater(whites, 10, (size, 'a goal has white posts', whites))
                    centres.append(((s['x0'] + s['x1']) / 2, (s['y0'] + s['y1']) / 2))
                along = abs(centres[0][0] - centres[1][0]) if horiz else abs(centres[0][1] - centres[1][1])
                self.assertGreater(along, 0.8 * ((scr['x1'] - scr['x0']) if horiz else (scr['y1'] - scr['y0'])), (size, 'the goals are at the two ends of the length', along))


    def test_touchlines_both_penalty_and_goal_areas_their_spots_and_arcs_are_drawn(self):
        """Every mark of the pitch is looked for in the pixels, at the places the function itself reports (world units -> screen pixels)."""
        def near_white(px, x, y, size, r=3):
            # a line two pixels thick on a small phone is anti-aliased to about (210, 223, 212): 'white' here is a channel minimum above 185, which no grass, net or player's shirt reaches at these places
            return any(min(px[min(max(int(x) + dx, 0), size[0] - 1), min(max(int(y) + dy, 0), size[1] - 1)]) > 185 for dx in range(-r, r + 1) for dy in range(-r, r + 1))
        for size in SIZES:
            with self.subTest(size=size), opened(football(), size) as page:
                _, px = shot(page)
                pit = page.evaluate('() => window.__P')
                w = page.evaluate('() => window.__studio.world()')
                def at(x, y):
                    return w['vox'] + x * w['s'], w['voy'] + y * w['s']
                f = pit['field']
                # a quarter of the way along each touchline and a tenth of the way along each goal line (outside the halfway line, the circle, the areas and the goal mouth: only the touchline is there)
                for name, (x, y) in {'top touchline': (f['x'] + f['w'] * 0.25, f['y']), 'bottom touchline': (f['x'] + f['w'] * 0.75, f['y'] + f['h']),
                                     'left goal line': (f['x'], f['y'] + f['h'] * 0.08), 'right goal line': (f['x'] + f['w'], f['y'] + f['h'] * 0.92)}.items():
                    self.assertTrue(near_white(px, *at(x, y), size), (size, name))
                horiz = pit['horizontal']
                cx, cy = f['x'] + f['w'] / 2, f['y'] + f['h'] / 2
                self.assertEqual(len(pit['areas']), 2)
                for a in pit['areas']:
                    for kind in ('pen', 'box'):
                        r = a[kind]
                        # the edge of the area that is nearer to the middle of the pitch: its middle is a white line
                        if horiz:
                            ex = r['x'] + r['w'] if r['x'] + r['w'] / 2 < cx else r['x']
                            ex, ey = ex, r['y'] + r['h'] / 2
                        else:
                            ey = r['y'] + r['h'] if r['y'] + r['h'] / 2 < cy else r['y']
                            ex, ey = r['x'] + r['w'] / 2, ey
                        self.assertTrue(near_white(px, *at(ex, ey), size), (size, kind, 'area edge', ex, ey))
                    self.assertTrue(near_white(px, *at(a['spot']['x'], a['spot']['y']), size, 4), (size, 'penalty spot'))
                self.assertEqual(len(pit['arcs']), 2, (size, 'the D of each penalty area'))
                for arc in pit['arcs']:
                    self.assertTrue(near_white(px, *at(arc['x'], arc['y']), size), (size, 'the tip of a penalty arc', arc))

    def test_a_very_long_strip_is_drawn_as_a_pitch_of_a_real_shape_in_the_middle_of_it(self):
        """The sideways phone leaves a strip about five times as long as it is wide: the pitch is capped (2.6 to 1), centred in g.play, and its arcs are still drawn."""
        with opened(football(), SIZES[1]) as page:
            pit = page.evaluate('() => window.__P')
            play = page.evaluate('() => window.__studio.declared().play')
            self.assertGreater(play['w'] / play['h'], 4, ('the fixture is a strip', play))
            r = pit['rect']
            self.assertLessEqual(r['w'] / r['h'], 2.61, ('a pitch is not longer than 2.6 times its width', r))
            self.assertAlmostEqual(r['x'] + r['w'] / 2, play['x'] + play['w'] / 2, delta=1.5, msg='in the middle of g.play')
            self.assertEqual(len(pit['arcs']), 2)

    def test_pitch_refuses_what_it_cannot_draw_and_an_option_it_does_not_accept(self):
        calls = ["null", "undefined", "{x: 0, y: 0, w: 0, h: 0}", "{x: 0, y: 0, w: 10, h: 10}", "{x: 0, y: 0, w: -5, h: 100}", "{x: NaN, y: 0, w: 100, h: 100}", "{x: 'a', y: 0, w: 100, h: 100}", "{y: 0, w: 100, h: 100}",
                 "{x: 0, y: 0, w: 100, h: 100}, {grass: 'red'}", "{x: 0, y: 0, w: 100, h: 100}, {stripes: 'lots'}", "{x: 0, y: 0, w: 100, h: 100}, {stripes: 3.5}", "{x: 0, y: 0, w: 100, h: 100}, {stripes: 3}",
                 "{x: 0, y: 0, w: 100, h: 100}, {line: 12345}", "{x: 0, y: 0, w: 100, h: 100}, {color: '#ffffff'}", "{x: 0, y: 0, w: 100, h: 100}, 5"]
        with opened(football(), UPRIGHT) as page:
            got = page.evaluate("""(calls) => calls.map(a => { try { const c = document.createElement('canvas').getContext('2d'); new Function('c', 'A', 'A.pitch(c, ' + a + ')')(c, Studio.art); return [a, 'no error']; } catch (e) { return [a, e.message]; } })""", calls)
            for a, msg in got:
                self.assertTrue(msg.startswith('Studio.art.pitch(c, p, o):'), (a, msg))
            ok = page.evaluate("""() => { const c = document.createElement('canvas').getContext('2d'); return Object.keys(Studio.art.pitch(c, {x: 0, y: 0, w: 120, h: 300}, {stripes: 6, grass: '#228833', line: '#ffffff'})); }""")
            self.assertIn('field', ok)

    def test_the_pitch_is_built_once_and_drawn_from_the_cache_until_something_changes(self):
        with opened(football(), UPRIGHT) as page:
            page.wait_for_timeout(600)
            frames, builds = page.evaluate('() => [window.__studio.stats().frames, Studio.art.pitch.builds]')
            self.assertGreater(frames, 20, frames)
            self.assertLessEqual(builds, 3, ('one build, not one per frame', builds, frames))
            page.set_viewport_size({'width': 360, 'height': 640})
            page.wait_for_timeout(500)
            after = page.evaluate('() => Studio.art.pitch.builds')
            self.assertGreater(after, builds, 'a new size builds it again')
            self.assertLessEqual(after - builds, 3)


    CTX = """(() => { const cv = document.createElement('canvas'); cv.width = 260; cv.height = 640; return cv; })()"""

    def test_a_change_of_option_or_of_pixel_scale_builds_the_pitch_again_and_the_picture_is_whole(self):
        """The cache is keyed on the size, the options and the pixel scale: a stale pitch after any of them changes would show the old colours, the old stripes or a blurred picture."""
        with opened(football(), UPRIGHT) as page:
            got = page.evaluate("""() => {
              const A = Studio.art, mk = (k) => { const cv = document.createElement('canvas'); cv.width = 130 * k; cv.height = 320 * k; const c = cv.getContext('2d'); c.scale(k, k); return [cv, c]; };
              const px = (cv, x, y) => Array.from(cv.getContext('2d').getImageData(x, y, 1, 1).data);
              const p = { x: 0, y: 0, w: 130, h: 320 }, out = {}; let [cv, c] = mk(1);
              const b0 = A.pitch.builds; A.pitch(c, p); out.first = A.pitch.builds - b0;
              A.pitch(c, p); out.again = A.pitch.builds - b0;
              A.pitch(c, p, { stripes: 6 }); out.stripes = A.pitch.builds - b0;
              A.pitch(c, p, { stripes: 12 }); out.stripes2 = A.pitch.builds - b0;
              [cv, c] = mk(1); A.pitch(c, p, { grass: '#2f9a3f' }); const green = px(cv, 8, 100);
              [cv, c] = mk(1); A.pitch(c, p, { grass: '#aa3333' }); out.grassBuilds = A.pitch.builds - b0; const red = px(cv, 8, 100);
              A.pitch(c, p, { grass: '#aa3333', line: '#ffee00' }); out.lineBuilds = A.pitch.builds - b0;
              const before = A.pitch.builds; [cv, c] = mk(2); A.pitch(c, p, { grass: '#aa3333', line: '#ffee00' }); out.scaleBuilds = A.pitch.builds - before;
              // the whole pitch is in the picture: the far corner, inside the outline, is opaque at scale 2
              A.pitch(c, p); out.corner = px(cv, 130 * 2 - 9, 320 * 2 - 9); out.near = px(cv, 9, 9);
              out.green = green; out.red = red; return out; }""")
            self.assertEqual((got['first'], got['again']), (1, 1), ('the same call is drawn from the cache', got))
            self.assertEqual((got['stripes'], got['stripes2']), (2, 3), ('another number of stripes is another pitch', got))
            self.assertGreater(got['red'][0], got['red'][1] + 20, ('the new grass colour is on the canvas, not the old one', got['red']))
            self.assertGreater(got['green'][1], got['green'][0] + 15, got['green'])
            self.assertEqual(got['lineBuilds'] - got['grassBuilds'], 1, ('another line colour is another pitch', got))
            self.assertEqual(got['scaleBuilds'], 1, ('another pixel scale is another pitch', got))
            self.assertEqual((got['corner'][3], got['near'][3]), (255, 255), ('the offscreen picture is as big as the pitch: both corners are opaque', got))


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


    LONG = ("g.hud.line('a', 'מחצית ראשונה של המשחק בליגת הכוכבים 1234'); g.hud.line('b', 'לחצו על הכפתור כדי לבעוט לשער'); "
            "g.hud.line('c', 'Press the button to shoot at goal'); g.hud.line('d', 'א'.repeat(40));")

    def test_a_long_line_is_wrapped_inside_the_room_the_buttons_leave_and_never_runs_off_the_screen(self):
        """Four lines of up to 40 characters, one of them a single 40-letter word, on three phones: the HUD box stays on the screen and touches neither the pause nor the sound button."""
        for size in SIZES:
            with self.subTest(size=size), opened(football(lines=self.LONG), size) as page:
                st = page.evaluate('() => window.__studio.stats()')
                box = st['hud']['box']
                chips = page.evaluate("() => ['mute', 'pausebtn'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return { x0: r.left, y0: r.top, x1: r.right, y1: r.bottom }; })")
                self.assertGreaterEqual(box['x'], 0, ('off the left of the screen', box))
                self.assertLessEqual(box['x'] + box['w'], size[0] + 0.5, ('off the right of the screen', box))
                for c in chips:
                    self.assertFalse(min(box['x'] + box['w'], c['x1']) - max(box['x'], c['x0']) > 0 and min(box['y'] + box['h'], c['y1']) - max(box['y'], c['y0']) > 0, ('the HUD under a button', box, c))
                if size == SIZES[2]:      # the narrowest phone: the 40-letter word is wider than the room, the long sentences take more than one row
                    self.assertTrue(any('\u2026' in t for t in st['hud']['rendered']), ('a word wider than the room is cut with an ellipsis', st['hud']['rendered']))
                    self.assertGreater(len(st['hud']['rendered']), 4, ('the long lines were wrapped into more rows', st['hud']['rendered']))
                self.assertGreaterEqual(st['safe']['top'] * st['scale'] + 0.5, box['y'] + box['h'], 'and the band still covers it')

    def test_keys_are_plain_keys_the_order_is_the_order_set_and_bad_text_is_refused(self):
        code = ("window.__r = []; var T = function (f) { try { f(); window.__r.push('ok'); } catch (e) { window.__r.push('error'); } }; "
                "g.hud.line('z', 'Z'); g.hud.line('2', 'TWO'); g.hud.line('1', 'ONE'); g.hud.line('z', 'Z2'); window.__order = g.hud.line && null; "
                "T(function () { g.hud.line('k', NaN); }); T(function () { g.hud.line('k', Infinity); }); T(function () { g.hud.line('k', true); });")
        with opened(football(lines='', init=code), UPRIGHT) as page:
            self.assertEqual(page.evaluate('() => window.__r'), ['error', 'error', 'error'])
            self.assertEqual(page.evaluate('() => window.__studio.stats().hud.lines'), ['Z2', 'TWO', 'ONE'], 'the order the keys were first set, a number-like key does not jump ahead')
        names = "constructor toString __proto__ valueOf hasOwnProperty".split()
        code = "window.__cap = []; " + " ".join("try { g.hud.line('%s', '%s'); window.__cap.push('ok'); } catch (e) { window.__cap.push('error'); }" % (n, n) for n in names)
        with opened(football(lines='', init=code), UPRIGHT) as page:
            self.assertEqual(page.evaluate('() => window.__cap'), ['ok'] * 4 + ['error'], 'four lines of any name, the fifth is refused')
            self.assertEqual(page.evaluate('() => window.__studio.stats().hud.lines'), names[:4])
            self.assertTrue(all(any(n in t for t in page.evaluate('() => window.__studio.stats().hud.rendered')) for n in names[:4]), 'and all four are shown')

    def test_each_line_is_its_own_isolate_so_an_english_line_on_a_hebrew_page_keeps_its_punctuation(self):
        with opened(football(lines="g.hud.line('a', 'Go team!');"), UPRIGHT) as page:
            rendered = page.evaluate('() => window.__studio.stats().hud.rendered')
            self.assertTrue(any('\u2068' in t and 'Go team!' in t and '\u2069' in t for t in rendered), rendered)

    def test_removing_a_line_with_an_empty_text_removes_it(self):
        with opened(football(lines="if (g.steps === 3) { g.hud.line('a', 'one'); g.hud.line('b', 'two'); } if (g.steps === 8) g.hud.line('a', '');"), UPRIGHT) as page:
            page.wait_for_timeout(400)
            self.assertEqual(page.evaluate('() => window.__studio.stats().hud.lines'), ['two'])

    def test_text_boxes_follow_the_transform_and_the_floating_numbers_are_not_the_games(self):
        own = ("g.gfx.text(c, 'שחקן', 150, 400, { size: 20 }); c.save(); c.scale(2, 2); g.gfx.text(c, 'גדול', 75, 300, { size: 20 }); c.restore();")
        with opened(football(own_text=own), UPRIGHT) as page:
            page.wait_for_timeout(500)
            st = page.evaluate('() => window.__studio.stats()')
            rects = {r['t']: r for r in st['textRects']}
            small, big = rects['שחקן'], rects['גדול']
            ratio = (big['y1'] - big['y0']) / (small['y1'] - small['y0'])
            self.assertTrue(1.8 <= ratio <= 2.2, ('a text drawn under scale(2, 2) has a box twice as tall', ratio, small, big))
            self.assertEqual([r['t'] for r in st['textRects'] if r['t'].startswith('+')], [], 'the "+10" of a goal floats through the kit and is not the game\'s text')
            self.assertGreater(page.evaluate('() => window.__studio.stats().score'), 0, 'the fixture does score')

    def test_figures_are_counted_per_play_and_a_sprite_without_a_picture_is_not_a_figure(self):
        with opened(football(), UPRIGHT) as page:
            first = page.evaluate('() => window.__studio.stats().figures')
            self.assertGreater(first['count'], 0)
            page.evaluate('() => { window.__scale = 0.3; window.__studio.start(); }')
            page.wait_for_timeout(400)
            second = page.evaluate('() => window.__studio.stats().figures')
            self.assertLess(second['maxPx'], first['maxPx'] * 0.5, ('the tallest figure of the new play, not of the last one', first, second))
        draw = "var cv = document.createElement('canvas'); cv.width = 10; cv.height = 10; A.sprite(c, cv, 100, 300, 90); A.sprite(c, null, 100, 300, 500);"
        with opened(football(own_text=draw, scale=0.01), UPRIGHT) as page:
            page.wait_for_timeout(300)
            fig = page.evaluate('() => window.__studio.stats().figures')
            w = page.evaluate('() => window.__studio.world()')
            self.assertAlmostEqual(fig['maxPx'], 90 * w['s'], delta=2, msg=('a sprite is a figure of its drawn height; a call with no picture is nothing', fig))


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
        self.assertLessEqual({f['kind'] for f in r['findings']}, {'input_ignored'}, ('the probe refuses nothing else on this game', r['findings']))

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
        chip = {'x0': 120, 'y0': 5, 'x1': 170, 'y1': 55}
        st['textRects'] = [{'t': 'x', 'x0': 130, 'y0': 12, 'x1': 160, 'y1': 30}]
        self.assertEqual(len(P.hud_overlap_advice(st, [chip], w)), 1, 'a game text over the pause or sound button')
        two = [{'t': 'שלב', 'x0': 300, 'y0': 20, 'x1': 360, 'y1': 44}, {'t': 'זמן', 'x0': 320, 'y0': 24, 'x1': 380, 'y1': 48}]
        st['textRects'] = two
        self.assertEqual(len(P.hud_overlap_advice(st, [], w)), 1, 'two different texts of the game over each other near the top')
        st['textRects'] = [two[0], dict(two[0], x0=302)]
        self.assertEqual(P.hud_overlap_advice(st, [], w), [], 'the same string twice (a shadow) is one text')
        far = [{'t': 'a', 'x0': 300, 'y0': 250, 'x1': 360, 'y1': 280}, {'t': 'b', 'x0': 320, 'y0': 255, 'x1': 380, 'y1': 285}]
        st['textRects'] = far
        self.assertEqual(P.hud_overlap_advice(st, [], w), [], 'two names in the middle of the pitch may overlap: only the top is a HUD')
        st['textRects'] = [{'t': 'x', 'x0': 100, 'y0': 12, 'x1': 150, 'y1': 30}]
        self.assertEqual(P.player_too_small_advice(st, {'h': 300}, w), [], 'only a phone held upright is measured')
        self.assertEqual(len(P.player_too_small_advice(st, {'h': 300}, {'W': 400, 'H': 800, 's': 1.0})), 1)
        self.assertEqual(P.PLAYER_MIN_SHARE, 0.08)


class ThePromptSaysWhereThePitchBelongs(unittest.TestCase):
    def test_the_pitch_is_for_a_game_seen_from_above_and_a_side_view_game_keeps_its_own_ground(self):
        from omni_prod.game_free import prompt
        text = ' '.join(prompt.API.split())
        self.assertIn('SEEN FROM ABOVE', text)
        self.assertIn('Use it ONLY for a game seen from above', text)
        self.assertIn('A side-view game', text)
        self.assertIn('never calls A.pitch', text)
        self.assertIn('A.pitch throws when g.play is null', text)
        self.assertIn('stripes is a whole number from four to twenty', text)
        self.assertIn('a colour written #rrggbb', text)
        self.assertIn('a name such as green or a short #fff is refused', text)
        self.assertNotIn('a court', text, 'a pitch with football markings is not offered for a tennis or a basketball court')


if __name__ == '__main__':
    unittest.main()
