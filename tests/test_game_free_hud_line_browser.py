"""The game's own HUD words and the probe's two pieces of information, rendered and measured in a real Chromium (omni_prod/game_free/studio.js `g.hud.line` and the text boxes,
probe.py `hud_overlap` and `player_too_small`). Browser-only: runs in browser-python's `game-free` job, where a skip fails.

The owner, 2026-12-21, about a football game built on his account: "it still looks like code". The HUD part of it: the stage, the half and a timer that the game drew on the canvas
lay over the kit's HUD, the score and the pause button. `g.hud.line(key, text)` writes those words inside the kit's HUD, wrapped inside the room the buttons leave, and the kit
measures the box of every string the game draws itself, and the tallest art-library figure. (A pitch drawn by the kit was part of this change and was taken out on the owner's order
of the same day: "I do not want to see any picture or drawing built in code"; a pitch is to be drawn by Google, a separate task.)
What is measured here is the render: the boxes of the texts, never the source of the game.
Two probe findings are ADVISORY (measures.layout_warnings, never a finding that refuses a build): hud_overlap and player_too_small (its 8% floor is an ESTIMATE, not measured on a real game).
Mutations: tests/negative_controls/game_free_hud_line.json (browser)."""
from __future__ import annotations

import contextlib
import unittest
from unittest import mock

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

SIZES = ((390, 844), (844, 390), (360, 640))      # a phone upright, sideways, and a small one
UPRIGHT = (390, 844)
STICK = "{ move: 'stick', buttons: [{ name: 'action2', label: 'T', aria: 'turbo' }] }"
MAGENTA = '#ff00ff'      # the background of the fixture


PLAY = "g.play = { x: 8, y: g.safe.top + 6, w: g.W - 16, h: g.H - g.safe.top - g.safe.bottom - 12 };"


def football(*, scale=1.1, lines="g.hud.line('half', 'מחצית 1'); g.hud.line('clock', '12:34');", own_text='', bg=MAGENTA, init='', limit='', scores=True, update=''):
    """A football game built from the kit: a green field in g.play, two art-library characters, a ball, the HUD words through g.hud.line."""
    return ("Studio.game({ title: 'כדורגל', lang: 'he', texts: { start: 'go', win: 'w', lose: 'l' }, lives: 3, " + limit + "controls: " + STICK + ", "
            "init: function (g) { g.state.p = { x: 200, y: 400 }; g.track(g.state.p); " + PLAY + " " + init + " }, "
            "update: function (g, dt, input) { " + PLAY + " " + lines + " g.state.p.x += input.x; " + ("if (g.steps % 20 === 5) g.addScore(10, g.W / 2, g.H / 2); " if scores else "") + update + " }, "
            "draw: function (g, c) { c.fillStyle = '" + bg + "'; c.fillRect(0, 0, g.W, g.H); var A = Studio.art, F = { x: g.play.x + 20, y: g.play.y + 20, w: g.play.w - 40, h: g.play.h - 40 }; c.fillStyle = '#2f7a3a'; c.fillRect(g.play.x, g.play.y, g.play.w, g.play.h); "
            "A.character(c, F.x + F.w * 0.35, F.y + F.h * 0.6, { pose: 'idle', scale: (window.__scale || " + str(scale) + ") }); "
            "A.character(c, F.x + F.w * 0.65, F.y + F.h * 0.4, { pose: 'run', scale: (window.__scale || " + str(scale) + "), face: -1, shirt: '#2a6df4' }); "
            "A.ball(c, F.x + F.w / 2 + 40, F.y + F.h / 2 + 30, 10, 0, 'soccer'); " + own_text + " } });")


def page_of(code, lang='he'):
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        return assemble.build_page(code, title='t', lang=lang)


@contextlib.contextmanager
def opened(code, size, touch=True):
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            ctx = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=touch, is_mobile=touch, device_scale_factor=1)
            page = ctx.new_page()
            page.set_content(page_of(code))
            page.wait_for_function('() => window.__studio')
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(700)
            yield page
        finally:
            browser.close()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheGamesWordsLiveInsideTheHud(unittest.TestCase):
    OWN = "g.gfx.text(c, 'שחקן 1', F.x + F.w * 0.35, F.y + F.h * 0.6 - 120, { size: 22 });"

    def test_hud_lines_are_written_by_the_kit_and_no_game_text_lies_over_the_hud_or_the_buttons(self):
        for size in SIZES:
            with self.subTest(size=size), opened(football(own_text=self.OWN, limit='timeLimit: 90, '), size) as page:
                st = page.evaluate('() => window.__studio.stats()')
                self.assertEqual(st['hud']['lines'], ['מחצית 1', '12:34'], st['hud'])
                self.assertTrue(any('מחצית 1' in t for t in st['hud']['rendered']), ('the kit drew the line inside its HUD', st['hud']))
                box = st['hud']['box']
                chips = page.evaluate(P._CHIP_RECTS)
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
        # a touch phone held upright plays turned, so its page is wide (the owner 2026-12-24): the narrow room is a window without touch
        for size, touch in [(s, True) for s in SIZES] + [(SIZES[2], False)]:
            with self.subTest(size=size, touch=touch), opened(football(lines=self.LONG), size, touch) as page:
                st = page.evaluate('() => window.__studio.stats()')
                box = st['hud']['box']
                chips = page.evaluate(P._CHIP_RECTS)
                self.assertGreaterEqual(box['x'], 0, ('off the left of the screen', box))
                width = page.evaluate('() => { ' + P.PAGE_VIEW + ' return IW; }')      # the page's width: the long side when the phone is held upright (turned)
                self.assertLessEqual(box['x'] + box['w'], width + 0.5, ('off the right of the screen', box))
                for c in chips:
                    self.assertFalse(min(box['x'] + box['w'], c['x1']) - max(box['x'], c['x0']) > 0 and min(box['y'] + box['h'], c['y1']) - max(box['y'], c['y0']) > 0, ('the HUD under a button', box, c))
                if not touch:      # the narrowest window: the 40-letter word is wider than the room, the long sentences take more than one row
                    self.assertTrue(any('\u2026' in t for t in st['hud']['rendered']), ('a word wider than the room is cut with an ellipsis', st['hud']['rendered']))
                    self.assertGreater(len(st['hud']['rendered']), 4, ('the long lines were wrapped into more rows', st['hud']['rendered']))
                voy = page.evaluate('() => window.__studio.world().voy')          # a wide world in a tall window begins below the top of the screen
                w = page.evaluate('() => window.__studio.world()')
                floor = voy + (w['H'] - st['safe']['bottom'] - 120) * st['scale']          # the play room's floor: a window too small for the whole HUD keeps 120 units for the play
                if touch: self.assertLessEqual(box['y'] + box['h'], floor + 0.5, 'no phone reaches the floor')
                self.assertGreaterEqual(voy + st['safe']['top'] * st['scale'] + 0.5, min(box['y'] + box['h'], floor), 'and the band still covers it')

    def test_the_one_line_header_never_runs_under_the_buttons_whatever_the_length_of_its_first_parts(self):
        """The cut used to keep one letter and the mark even where they did not fit: at some lengths the box went under the pause button."""
        lines = "g.hud.line('a', g.state.a || 'x'); " + ' '.join(f"g.hud.line('{k}', 'W'.repeat(40));" for k in 'bcd')
        code = football(init='window.__g = g;', lines=lines).replace("move: 'stick'", "move: 'dpad'")
        script = """() => { const g = window.__g; let e = document.getElementById('pausebtn'), x = 0; const w = e.offsetWidth; for (; e; e = e.offsetParent) x += e.offsetLeft;
            let worst = null; for (const ch of ['i', '1', 'm', 'W']) for (let n = 1; n <= 40; n++) { g.state.a = ch.repeat(n); window.__studio.run(1, null, 1);
                const under = x + w - window.__studio.stats().hud.box.x;          // Hebrew: the buttons are at the left
                if (!worst || under > worst.under) worst = { ch: ch, n: n, under: under, rows: window.__studio.stats().hud.rendered.length }; }
            return worst; }"""
        for size in ((320, 568), (375, 667), (740, 300), (390, 844)):
            with self.subTest(size=size), opened(code, size) as page:
                worst = page.evaluate(script)
                self.assertLessEqual(worst['under'], 0, worst)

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

    def test_a_game_that_uses_hud_line_gets_no_advice(self):
        r = self.probe(football())
        self.assertFalse(r['measures']['phone'].get('layout_warnings'), r['measures']['phone'])
        self.assertEqual([f['kind'] for f in r['findings'] if f['kind'] in ('hud_overlap', 'player_too_small')], [])
        self.assertLessEqual({f['kind'] for f in r['findings']}, {'input_ignored'}, ('the probe refuses nothing else on this game', r['findings']))

    def test_characters_a_third_of_the_floor_get_player_too_small_as_advice_and_normal_ones_do_not(self):
        small = self.probe(football(scale=0.15))      # 0.3 was a third of the floor on the tall portrait pitch; the landscape pitch is under half as high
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


class ThePromptTeachesTheHudLineAndOffersNoDrawing(unittest.TestCase):
    def test_the_prompt_sends_the_games_hud_words_through_g_hud_line_and_offers_no_pitch_to_draw(self):
        from omni_prod.game_free import prompt
        text = ' '.join(prompt.API.split())
        self.assertIn('goes through g.hud.line(key, text)', text)
        self.assertIn('Never draw those words on the canvas yourself', text)
        self.assertIn('no second timer', text)
        self.assertNotIn('A.pitch', text, 'the kit offers no pitch drawn in code (the owner, 2026-12-21)')
        self.assertNotIn('pitch(', text)


if __name__ == '__main__':
    unittest.main()
