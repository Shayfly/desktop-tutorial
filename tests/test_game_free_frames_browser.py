"""The health bars and the score in their drawn frames, in a real Chromium (omni_prod/game_free/studio.js `g.hud.bar`, `drawFrame`). The frames are cut by the game's own cutter from a sheet the test
makes (tests/game_parts_sheet.py), and what is asserted is read from the PIXELS of the canvas: the rim really is the picture, the fill really follows the value, and a game that carries no frame has no bar
at all, only words. Browser-only: runs in browser-python's `game-frames` job, where a skip fails. NOT tested here: a sheet Google drew, a real phone.
Mutations: tests/negative_controls/game_free_frames.json (browser)."""
from __future__ import annotations

import contextlib
import unittest
from unittest import mock

from omni_prod import game_parts as GP
from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P
from tests.game_parts_sheet import sheet_png

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

PARTS = GP.cut_parts(sheet_png())
UI = {n: {'path': f'assets/148ai-ui-{n}.png', **{k: v for k, v in PARTS[n].items() if k != 'png'}} for n in GP.FRAMES}
SIZES = ((844, 390), (667, 375), (1280, 720))          # games are played sideways: two phones and a computer
RIM, BLUE, GREENISH, RED, PALE, FIELD = (245, 190, 70), (46, 155, 255), (30, 160, 60), (255, 59, 59), (255, 233, 176), (74, 122, 90)
BARS = "g.hud.bar('me', { label: 'Dan', value: %s, color: '#2e9bff' }); g.hud.bar('foe', { label: 'Max', value: %s, color: '#1ea03c' });"


def game(init=BARS % (1, 1), update='', lang='en', move='stick'):
    return ("Studio.game({ title: 'T', lang: '" + lang + "', texts: { start: 'go', win: 'w', lose: 'l' }, controls: { move: '" + move + "', buttons: [{ name: 'action', label: 'A', aria: 'hit' }] }, "
            "init: function (g) { window.__g = g; g.track({ x: 1, y: 1 }); " + init + " }, update: function (g, dt, input) { " + update + " }, "
            "draw: function (g, c) { c.fillStyle = '#4a7a5a'; c.fillRect(0, 0, g.W, g.H); } });")


@contextlib.contextmanager
def playing(code, size=SIZES[0], *, ui=UI, lang='en', missing=(), touch=None):
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        html = assemble.build_page(code, title='t', lang=lang, art={'ui': ui} if ui else None)

    def answer(route):
        url = route.request.url
        if '148ai-ui-' not in url:
            return route.fulfill(body=html, content_type='text/html')
        name = url.split('148ai-ui-')[1][:-4]
        return route.fulfill(status=404) if name in missing else route.fulfill(body=PARTS[name]['png'], content_type='image/png')
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            phone = size[0] < 1000 if touch is None else touch
            page = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=phone, is_mobile=phone, device_scale_factor=1).new_page()
            page.route('**/*', answer)
            page.goto('http://game.test/')
            page.wait_for_function('() => window.__studio')
            page.wait_for_load_state('load')
            page.evaluate('() => window.__studio.start()')
            run(page, 5)
            yield page
        finally:
            browser.close()


def run(page, steps):
    page.evaluate('(n) => window.__studio.run(n, null, 1)', steps)


def hud(page):
    return page.evaluate('() => window.__studio.stats().hud')


def pixel(page, x, y):
    """The colour of the canvas at a point of the screen."""
    return tuple(page.evaluate("([x, y]) => { const c = document.getElementById('game'), r = c.getBoundingClientRect(), k = c.width / r.width; "
                               "return Array.from(c.getContext('2d').getImageData(Math.round((x - r.left) * k), Math.round((y - r.top) * k), 1, 1).data).slice(0, 3) }", [x, y]))


def like(a, b, by=40):
    return all(abs(x - y) <= by for x, y in zip(a, b))


def rim_above(page, box, at=0.7):
    """Whether the colour of the drawn rim is met in the few pixels over a bar or the score box."""
    return any(like(pixel(page, box['x'] + box['w'] * at, box['y'] - d), RIM) for d in range(1, 9))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheFramesAreThePicture(unittest.TestCase):
    def test_two_bars_and_the_score_stand_in_the_drawn_frame_and_the_fill_follows_the_value(self):
        for size in SIZES:
            with self.subTest(size=size), playing(game(BARS % (0.5, 0.5)), size) as page:
                h = hud(page)
                me, foe = h['bars']
                self.assertTrue(me['framed'] and foe['framed'], h)
                for box in (me, foe, h['box']):
                    self.assertTrue(rim_above(page, box), ('the rim of the picture is around it', box))
                mid = lambda b, f: pixel(page, b['x'] + b['w'] * f, b['y'] + b['h'] / 2)          # noqa: E731
                self.assertTrue(like(mid(me, 0.45), BLUE) and not like(mid(me, 0.6), BLUE), (mid(me, 0.45), mid(me, 0.6)))
                self.assertTrue(like(mid(foe, 0.55), GREENISH) and not like(mid(foe, 0.4), GREENISH), 'the second bar empties toward its own side')

    def test_the_bars_are_inside_the_screen_apart_under_the_score_and_the_buttons_and_the_band_is_reserved(self):
        for lang in ('en', 'he'):
            for size in SIZES:
                with self.subTest(size=size, lang=lang), playing(game(lang=lang), size, lang=lang) as page:
                    st = page.evaluate('() => window.__studio.stats()')
                    me, foe = st['hud']['bars']
                    chips = page.evaluate("() => ['mute', 'pausebtn'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return r.bottom })")
                    self.assertGreaterEqual(me['x'], 4)
                    self.assertLessEqual(foe['x'] + foe['w'], size[0] - 4)
                    self.assertLess(me['x'] + me['w'] + 20, foe['x'])
                    for b in (me, foe):
                        self.assertGreater(b['y'], max([st['hud']['box']['y'] + st['hud']['box']['h'], *chips]))
                        self.assertGreaterEqual(st['safe']['top'] * st['scale'], b['y'] + b['h'] + 3, 'g.safe.top is under the bars')
                    self.assertGreater(st['hud']['box']['x'], 1)

    def test_a_blow_leaves_a_pale_part_that_goes_and_a_low_bar_is_red(self):
        with playing(game()) as page:
            page.evaluate("() => window.__g.hud.bar('me', { label: 'Dan', value: 0.2, color: '#2e9bff' })")
            run(page, 3)
            me = hud(page)['bars'][0]
            at = lambda f: pixel(page, me['x'] + me['w'] * f, me['y'] + me['h'] / 2)          # noqa: E731
            self.assertTrue(like(at(0.6), PALE), at(0.6))
            self.assertTrue(like(at(0.17), RED), at(0.17))
            run(page, 60)
            self.assertFalse(like(at(0.6), PALE), at(0.6))
            self.assertAlmostEqual(hud(page)['bars'][0]['pale'], 0.2, places=3)

    def test_a_new_play_starts_without_the_bars_of_the_last_one_and_null_takes_one_away(self):
        with playing(game("if (!window.__second) { " + BARS % (1, 1) + " }")) as page:
            top = page.evaluate('() => window.__studio.stats().safe.top')
            page.evaluate("() => window.__g.hud.bar('foe', null)")
            run(page, 2)
            self.assertEqual([b['key'] for b in hud(page)['bars']], ['me'])
            page.evaluate('() => { window.__second = true; window.__studio.start(); }')
            run(page, 2)
            self.assertEqual(hud(page)['bars'], [])
            self.assertLess(page.evaluate('() => window.__studio.stats().safe.top'), top)

    def test_a_long_name_stays_inside_its_bar(self):
        wide = game("g.hud.bar('me', { label: 'WWWWWWWWWWWWWWWW', value: 0, color: '#2e9bff' });")
        # an upright touch screen is turned sideways (a wide world); a narrow world is a narrow window without touch
        for size, touch in ((SIZES[1], None), ((390, 844), None), ((390, 844), False)):
            with self.subTest(size=size, touch=touch), playing(wide, size, touch=touch) as page:
                bar = hud(page)['bars'][0]
                spans = page.evaluate("(y) => { const c = document.getElementById('game'), k = c.width / c.clientWidth, d = c.getContext('2d').getImageData(0, Math.round(y * k), c.width, 1).data, out = []; "
                                      "for (let i = 0; i < d.length / 4; i++) if (d[i * 4] > 235 && d[i * 4 + 1] > 235 && d[i * 4 + 2] > 235) out.push(i / k); return [Math.min(...out), Math.max(...out)]; }", bar['y'] + bar['h'] / 2)
                self.assertGreater(spans[0], bar['x'])
                self.assertLess(spans[1], bar['x'] + bar['w'])

    def test_a_wrong_call_is_an_error_that_says_what_is_wrong(self):
        with playing(game()) as page:
            for call, said in (("'x', { label: 'C', value: 1 }", 'at most 2 bars'), ("'me', { label: 'C' }", 'value is a number'), ("'me', { label: '', value: 1 }", 'label is a name'),
                               ("'me', { label: 'C', value: 1, colour: '#ffffff' }", 'colour is not one of'), ("'me', { label: 'C', value: 1, color: 'red' }", '#rrggbb')):
                got = page.evaluate("() => { try { window.__g.hud.bar(" + call + "); return ''; } catch (e) { return String(e.message || e); } }")
                self.assertIn(said, got)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class NothingIsDrawnInItsPlace(unittest.TestCase):
    def test_a_game_that_carries_no_frame_says_the_value_in_words_and_has_no_bar(self):
        with playing(game(BARS % (0.62, 0.2)), ui=None) as page:
            h = hud(page)
            self.assertEqual((h['bars'], h['frame']), ([], None))
            words = ' '.join(h['rendered'])
            self.assertTrue('Dan 62%' in words and 'Max 20%' in words, h['rendered'])

    def test_a_game_without_bars_and_without_frames_has_the_hud_main_draws(self):
        with playing(game(''), ui=None) as page:
            self.assertFalse(rim_above(page, hud(page)['box']))
            self.assertEqual(hud(page)['box']['pad'], hud(page)['box']['h'] and page.evaluate("() => { const s = window.__studio.stats(); return Math.max(22, 17 / s.scale) * 0.7 * 0.7 * s.scale }"))

    def test_a_frame_that_did_not_load_leaves_words(self):
        with playing(game(BARS % (0.62, 0.2)), missing=('bar',)) as page:
            h = hud(page)
            self.assertEqual(h['frame'], {'declared': 2, 'loaded': 1})
            me = h['bars'][0]
            self.assertFalse(me['framed'])
            self.assertTrue(like(pixel(page, me['x'] + me['w'] * 0.5, me['y'] + 2), FIELD), 'no fill and no bar without its frame')

    def test_the_probe_reports_a_frame_that_did_not_load(self):
        from tests.test_game_free_art_browser import declared, kinds
        from tests.test_game_free_art_browser import game as plain
        html = assemble.build_page(declared(plain('')).replace('input.dx || 0', 'input.pointer.dx'), title='t', lang='en', art={'ui': UI})
        good = {UI[n]['path']: PARTS[n]['png'] for n in UI}
        self.assertNotIn('art_not_loaded', kinds(P.probe_html(html, files=good, passes=('computer',))))
        self.assertIn('art_not_loaded', kinds(P.probe_html(html, files={**good, UI['bar']['path']: b'not an image'}, passes=('computer',))))


    def test_on_a_phone_held_upright_the_bars_are_in_the_turned_page_under_the_score_and_inside_the_band(self):
        """The page is drawn turned a quarter: x, y of the bars are the page's own, and its width is the screen's height."""
        lines = "g.hud.line('a', 'the first line of the game itself'); g.hud.line('b', 'the second line of the game itself'); g.hud.line('c', 'and a third one, as long');"
        for size in ((390, 844), (375, 667), (320, 568)):
            with self.subTest(size=size), playing(game(BARS % (0.5, 0.5) + lines), size) as page:
                st = page.evaluate('() => window.__studio.stats()')
                me, foe = st['hud']['bars']
                box, s = st['hud']['box'], st['scale']
                width, voy = size[1], (size[0] - st['H'] * s) / 2
                self.assertTrue(page.evaluate("() => document.body.classList.contains('rot')"))
                self.assertGreaterEqual(me['x'], 4)
                self.assertLessEqual(foe['x'] + foe['w'], width - 4)
                self.assertLess(me['x'] + me['w'] + 20, foe['x'])
                for b in (me, foe):
                    self.assertGreaterEqual(b['y'], box['y'] + box['h'], 'under the score')
                    self.assertGreaterEqual(voy + st['safe']['top'] * s, b['y'] + b['h'] + 3, ('g.safe.top is under the bars', st['safe'], b))
                self.assertGreaterEqual(st['H'] - st['safe']['bottom'] - st['safe']['top'], 119, 'the game keeps its room')

    # where the pause and sound buttons are, in the page's own coordinates (offsets ignore the quarter turn of the page)
    CHIPS = ("() => ['mute', 'pausebtn'].map(id => { let e = document.getElementById(id), x = 0, y = 0; const w = e.offsetWidth, h = e.offsetHeight; "
             "for (; e; e = e.offsetParent) { x += e.offsetLeft; y += e.offsetTop; } return { x: x, y: y, w: w, h: h }; })")

    def test_with_a_d_pad_on_a_short_phone_the_two_bars_stay_out_of_the_game(self):
        lines = ''.join(f"g.hud.line('{k}', 'a line of the game itself, {k}');" for k in 'ab')
        for lang in ('en', 'he'):
            for size in ((320, 568), (740, 300), (667, 375), (390, 844)):
                with self.subTest(size=size, lang=lang), playing(game(BARS % (0.5, 0.5) + lines, lang=lang, move='dpad'), size, lang=lang) as page:
                    st = page.evaluate('() => window.__studio.stats()')
                    me, foe = st['hud']['bars']
                    s, box = st['scale'], st['hud']['box']
                    wide, high = max(size), min(size)
                    voy = (high - st['H'] * s) / 2
                    for b in (me, foe):
                        self.assertLessEqual(b['y'] + b['h'], voy + st['safe']['top'] * s + 0.5, ('a bar over the game', st['safe'], b))
                        self.assertGreaterEqual(b['y'], box['y'] + box['h'], 'under the score')
                        self.assertTrue(0 <= b['x'] and b['x'] + b['w'] <= wide, b)
                        for c in page.evaluate(self.CHIPS):
                            self.assertFalse(b['x'] < c['x'] + c['w'] and c['x'] < b['x'] + b['w'] and b['y'] < c['y'] + c['h'] and c['y'] < b['y'] + b['h'], ('a bar over a button', b, c))
                    self.assertLess(me['x'] + me['w'], foe['x'])


if __name__ == '__main__':
    unittest.main()
