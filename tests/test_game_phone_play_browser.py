"""Phone play in a real Chromium (OMNI_GAME_PHONE_PLAY; omni_prod/game_free/studio.js PHONE, assemble.py PHONE_BLOCK, probe.py). Browser-only.

The owner's words of 2026-12-23 on his own fighting game: always a stick at the left, smaller buttons, a punch that is seen, no control that does nothing, played sideways and neither too far nor too near.
Played sideways on an upright phone means the kit turns the page (the owner 2026-12-24/25, #965): there is no request to turn the phone and no "play upright".
Not tested, and not testable here: Safari on an iPhone (its toolbar, its screen lock). Mutations: tests/negative_controls/game_phone_play.json (browser)."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

PHONE, SIDEWAYS = (390, 844), (844, 390)
STATUS = '() => window.__studio.status()'


def game(move='dpad', update='', size='g.ofPlay(0.3)', extra='', ways=None, label='A'):
    return ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: " + (f"'{move}'" if move else 'null') + (f', ways: {ways}' if ways else '') + ", pointer: " + ("null" if move else "'tap'") +
            ", buttons: [{ name: 'action', label: '" + label + "', aria: 'hit' }, { name: 'action2', label: 'B', aria: 'kick' }] }, " + extra +
            " init: function (g) { g.state.p = { x: 300, y: 0, duck: 0 }; g.state.hit = 0; g.track(g.state.p, ['x', 'y']); }, "
            "update: function (g, dt, input) { var p = g.state.p; g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom }; p.x += input.x * 240 * dt; "
            "if (input.pressed('action') || input.pressed('action2')) g.state.hit = g.time; " + update + " }, "
            "draw: function (g, c) { var p = g.state.p, k = " + size + " / 100; for (var r = 0; r < 12; r++) { c.fillStyle = 'rgb(' + r * 14 + ',60,' + (200 - r * 12) + ')'; c.fillRect(g.cam.x, g.H * r / 12, g.W, g.H / 12 + 1); } for (var i = 0; i < 40; i++) { c.fillStyle = i % 2 ? '#246' : '#357'; c.fillRect(i * 90, 100, 50, 90); } "
            "c.save(); c.translate(p.x, g.H - g.safe.bottom - p.y); c.scale(1, 1 - 0.3 * p.duck); Studio.art.character(c, 0, 0, { scale: k }); c.restore(); "
            "c.fillStyle = '#fff'; if (g.state.hit) c.fillRect(p.x + 30, g.H * 0.6, 20, 20); } });")


DUCK_AND_JUMP = "p.duck = input.down ? 1 : 0; p.y = input.up ? 60 : 0; "


def page_of(code, phone=True):
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        return assemble.build_page(code, title='t', lang='en', phone=phone)


@contextlib.contextmanager
def opened(code, size=SIDEWAYS, phone=True, start=True):
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            page = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True, device_scale_factor=1).new_page()
            page.set_content(page_of(code, phone))
            page.wait_for_function('() => window.__studio')
            if start:
                page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(200)
            yield page
        finally:
            browser.close()


def turn(page, size):
    page.set_viewport_size({'width': size[0], 'height': size[1]})
    page.wait_for_timeout(900)


def world(page):
    return page.evaluate('() => window.__studio.world()')


def controls(page):
    return page.evaluate("""() => { const s = document.querySelector('.stick'), r = s && s.getBoundingClientRect();
      return { arrows: document.querySelectorAll('#touch .dir').length, stick: r && { x0: r.left, x1: r.right, w: r.width, h: r.height },
               buttons: [...document.querySelectorAll('#touch .act')].map(b => { const q = b.getBoundingClientRect(); return { x: q.left, w: q.width, h: q.height, name: b.getAttribute('aria-label') }; }) }; }""")


# Games plan 4ב (2026-12-30): from the press to the frame that shows it, the CPU slowed 4 times (CDP), as a mid-range phone. The press is the
# event's own timeStamp; the frame is the first animation frame in which what the game tracks has changed (it is drawn in that frame).
_LATENCY = """() => { window.__lat = []; window.__t0 = undefined; let was = null; const S = window.__studio, now = () => JSON.stringify(S.declared().tracked[0]);
  window.__arm = () => { window.__t0 = null; };
  const take = e => { if (window.__t0 === null && !e.repeat) { window.__t0 = e.timeStamp; was = now(); } };
  addEventListener('keydown', take, true); addEventListener('pointermove', take, true);
  const loop = () => { if (window.__t0 != null && now() !== was) { window.__lat.push(performance.now() - window.__t0); window.__t0 = undefined; } requestAnimationFrame(loop); };
  requestAnimationFrame(loop); }"""


def p95(values):
    values = sorted(values)
    return values[min(len(values) - 1, int(0.95 * len(values)))]


def sample_latency(name, presses=20, rate=4):
    """The two sample games (a platformer, a penalty kick) with the arrows, in a page of build_page as a build writes it."""
    code = (Path(assemble.__file__).parent / 'samples' / f'{name}.js').read_text(encoding='utf-8')
    with sync_playwright() as pw:
        browser = P._launch(pw)
        try:
            pg = browser.new_page(viewport={'width': 844, 'height': 390})
            pg.set_content(assemble.build_page(code, title='t', lang='en'))
            pg.wait_for_function('() => window.__studio')
            pg.click('#screen-btn')
            pg.wait_for_timeout(800)
            pg.context.new_cdp_session(pg).send('Emulation.setCPUThrottlingRate', {'rate': rate})
            pg.evaluate(_LATENCY)
            for i in range(presses):
                key = ('ArrowRight', 'ArrowLeft')[i % 2]
                pg.evaluate('() => window.__arm()')
                pg.keyboard.down(key)
                pg.wait_for_timeout(250)
                pg.keyboard.up(key)
                pg.wait_for_timeout(250)
            return pg.evaluate('() => window.__lat')
        finally:
            browser.close()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheControls(unittest.TestCase):
    def test_a_press_is_on_the_screen_within_100_ms_on_a_slow_phone(self):
        """Games plan 4ב: the 95th percentile at most 100 ms (the plan's target), CPU 4x slower. Measured on main 9313e88: platformer 40.5 ms, penalty
        51 ms, the stick 52.7 ms (and 62.1, 53.2 and 53.6 ms at 6x). Every press is seen: none is left without a frame."""
        for name in ('hero', 'penalty'):
            with self.subTest(game=name):
                lat = sample_latency(name)
                self.assertEqual(len(lat), 20, lat)
                self.assertLessEqual(p95(lat), 100, sorted(lat))
        with self.subTest(game='stick'), opened(game(move='stick')) as pg:
            cdp = pg.context.new_cdp_session(pg)
            cdp.send('Emulation.setCPUThrottlingRate', {'rate': 4})
            pg.evaluate(_LATENCY)
            st = pg.evaluate(P._STICK_RECT)
            for i in range(20):
                P._touch(pg, cdp, 'touchStart', [(st['x'], st['y'])])
                pg.evaluate('() => window.__arm()')
                P._touch(pg, cdp, 'touchMove', [(st['x'] + (1 if i % 2 == 0 else -1) * 48, st['y'])])
                pg.wait_for_timeout(250)
                P._touch(pg, cdp, 'touchEnd', [])
                pg.wait_for_timeout(250)
            lat = pg.evaluate('() => window.__lat')
            self.assertEqual(len(lat), 20, lat)
            self.assertLessEqual(p95(lat), 100, sorted(lat))

    def test_every_game_with_movement_has_a_stick_at_the_left_and_never_arrows(self):
        for move in ('lr', 'dpad', 'stick'):
            with self.subTest(move=move), opened(game(move)) as page:
                c = controls(page)
                self.assertEqual(c['arrows'], 0)
                self.assertLess(c['stick']['x1'], 844 / 3)

    def test_a_push_of_the_stick_is_one_press_like_a_tap_on_an_arrow(self):
        with opened(game('dpad', "g.state.n = (g.state.n || 0) + (input.pressed('left') ? 1 : 0); p.x = 300; p.y = g.state.n; ")) as page:
            st = page.evaluate(P._STICK_RECT)
            cdp = page.context.new_cdp_session(page)
            presses = lambda: page.evaluate('() => window.__studio.declared().tracked[0].y')
            for n in (1, 2):
                P._touch(page, cdp, 'touchStart', [(st['x'], st['y'])])
                P._touch(page, cdp, 'touchMove', [(st['x'] - 48, st['y'])])
                page.wait_for_timeout(300)
                self.assertEqual(presses(), n, 'held is one press')
                P._touch(page, cdp, 'touchEnd', [])
                page.wait_for_timeout(100)

    def test_a_trembling_thumb_a_key_under_it_and_a_push_in_a_hits_pause_are_the_presses_that_were_made(self):
        with opened(game('dpad', "g.state.n = (g.state.n || 0) + (input.pressed('right') ? 1 : 0); p.x = 300; p.y = g.state.n; window.g_ = g; ")) as page:
            st = page.evaluate(P._STICK_RECT)
            cdp = page.context.new_cdp_session(page)
            presses = lambda: page.evaluate('() => window.__studio.declared().tracked[0].y')
            P._touch(page, cdp, 'touchStart', [(st['x'], st['y'])])
            for dx in (24, 19, 20, 19, 21, 18, 24):          # the threshold is 0.35 of 56 pixels: 19.6
                P._touch(page, cdp, 'touchMove', [(st['x'] + dx, st['y'])])
                page.wait_for_timeout(60)
            self.assertEqual(presses(), 1, 'a tremble is not a press')
            page.keyboard.press('ArrowRight', delay=80)
            page.wait_for_timeout(100)
            self.assertEqual(presses(), 2, 'the key is a press, letting it go is not')
            P._touch(page, cdp, 'touchEnd', [])
            page.wait_for_timeout(60)
            page.evaluate('() => window.g_.hitstop(900)')
            P._touch(page, cdp, 'touchStart', [(st['x'], st['y'])])
            P._touch(page, cdp, 'touchMove', [(st['x'] + 40, st['y'])])
            page.wait_for_timeout(120)
            P._touch(page, cdp, 'touchEnd', [])
            page.wait_for_function('() => window.__studio.declared().tracked[0].y === 3', timeout=5000)

    def test_the_action_buttons_are_at_the_right_smaller_and_still_big_enough_for_a_finger(self):
        with opened(game()) as page:
            for b in controls(page)['buttons']:
                self.assertGreater(b['x'], 844 / 2)
                self.assertTrue(48 <= b['w'] <= 64 and 48 <= b['h'] <= 64, b)
                self.assertTrue(b['name'])

    def test_a_left_and_right_game_has_a_stick_that_only_slides_sideways(self):
        with opened(game('lr', "g.state.p.y = input.y * 50; ")) as page:
            st = page.evaluate(P._STICK_RECT)
            cdp = page.context.new_cdp_session(page)
            P._touch(page, cdp, 'touchStart', [(st['x'], st['y'])])
            P._touch(page, cdp, 'touchMove', [(st['x'] + 30, st['y'] + 40)])
            page.wait_for_timeout(200)
            row = page.evaluate('() => window.__studio.declared().tracked[0]')
            self.assertEqual(row['y'], 0)
            self.assertGreater(row['x'], 300)

    def test_a_fighting_game_with_a_roster_shows_no_down_of_its_own(self):
        html = page_of(game('stick')).replace("<script>window.__phone = true;</script>", "<script>window.__phone = true; window.__art = { roster: ['fighter-a'] };</script>")
        with mock.patch.dict(globals(), {'page_of': lambda code, phone: html}), opened(game('stick')) as page:
            self.assertEqual(page.evaluate('() => window.__studio.stats().phone.ways'), ['left', 'right'])

    def test_a_word_stays_inside_its_small_button(self):
        with opened(game(label='Punch')) as page:
            wide = page.evaluate("""() => { const b = document.querySelector('#touch .act'), r = document.createRange(); r.selectNodeContents(b); return [r.getBoundingClientRect().width, r.getBoundingClientRect().height, b.clientWidth]; }""")
            self.assertLessEqual(wide[0], 50)
            self.assertLess(wide[1], 30, 'one line')

    def test_without_the_flag_the_same_game_is_as_before(self):
        with opened(game(), phone=False) as page:
            c = controls(page)
            self.assertEqual((c['arrows'], c['stick'], round(c['buttons'][0]['w'])), (4, None, 88))
            self.assertEqual(world(page)['H'], 600)
            turn(page, PHONE)          # #965: turned in a play, the page turns itself and the play goes on
            self.assertEqual((page.evaluate(STATUS), world(page)['rot'], world(page)['H']), ('playing', True, 600))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class PlayedSideways(unittest.TestCase):
    def test_held_upright_the_page_is_turned_and_the_play_starts_at_once(self):
        with opened(game(), size=PHONE, start=False) as page:
            page.locator('#screen-btn').tap()
            page.wait_for_timeout(400)
            w = world(page)
            self.assertEqual((page.evaluate(STATUS), w['rot'], w['H']), ('playing', True, 420))
            self.assertGreater(w['W'] * w['s'] * w['H'] * w['s'] / (844 * 390), 0.97, 'the world fills the screen')
            self.assertIsNone(page.evaluate("() => document.getElementById('turn')"), 'no request to turn the phone')

    def test_turned_in_the_middle_of_a_play_the_same_play_goes_on(self):
        with opened(game()) as page:
            page.wait_for_timeout(300)
            before = world(page)
            steps = page.evaluate('() => window.__studio.stats().steps')
            for size, rot in ((PHONE, True), (SIDEWAYS, False)):
                turn(page, size)
                self.assertEqual((page.evaluate(STATUS), world(page)['rot']), ('playing', rot), 'no button to press')
                self.assertEqual((world(page)['W'], world(page)['H']), (before['W'], before['H']), 'nothing got smaller')
                now = page.evaluate('() => window.__studio.stats().steps')
                self.assertGreater(now, steps, 'the same play, not a new one')
                steps = now

    def test_a_camera_told_to_keep_its_height_keeps_it_with_the_flag_off_too(self):
        with opened(game('stick', 'g.camFollow(p.x, null); p.y = g.cam.y; '), phone=False) as page:
            page.wait_for_timeout(400)
            self.assertEqual(page.evaluate('() => window.__studio.declared().tracked[0].y'), 0)

    def test_a_game_played_with_the_finger_alone_is_turned_and_keeps_the_far_view(self):
        with opened(game(None), size=PHONE, start=False) as page:
            page.locator('#screen-btn').tap()
            page.wait_for_timeout(300)
            self.assertEqual((page.evaluate(STATUS), world(page)['rot'], world(page)['H']), ('playing', True, 600))

    def test_the_view_is_nearer_and_the_controls_leave_the_floor_free(self):
        with opened(game()) as page:
            st, c = page.evaluate('() => window.__studio.stats()'), controls(page)
            self.assertEqual(st['H'], 420)
            self.assertLess(st['safe']['bottom'] * st['scale'], 40)
            self.assertGreaterEqual(st['phone']['safe']['left'] * st['scale'], c['stick']['x1'])
            self.assertLessEqual(844 - st['phone']['safe']['right'] * st['scale'], c['buttons'][0]['x'])
            self.assertGreaterEqual(st['figures']['maxPx'], 80, 'g.ofPlay(0.3) was 31 px at g.ofPlay(0.18) in the old layout')

    def test_the_camera_shows_what_is_ahead_of_the_player(self):
        for size, way, low, high in ((SIDEWAYS, 'right', 0.2, 0.42), (SIDEWAYS, 'left', 0.58, 0.8), (PHONE, 'right', 0.2, 0.42), (PHONE, 'left', 0.58, 0.8)):
            with self.subTest(way=way, size=size), opened(game('stick', 'g.camFollow(p.x, null); '), size=size) as page:
                page.evaluate("() => window.__studio.freeze(true)")
                page.evaluate("(w) => { window.__studio.start(); window.__studio.run(240, [[0, w, true]]); }", way)
                share = page.evaluate('() => { const s = window.__studio.stats(); return (window.__studio.declared().tracked[0].x - s.phone.camX) / s.W; }')
                self.assertTrue(low <= share <= high, (share, way, size))

    # The upright phone itself (390x844, touch): the kit turns the page (#965) and the stick, the buttons, the corners and the probe's directions work there as they do sideways.
    # The fingers below are placed in SCREEN pixels where it says so: on a turned page x of the game runs down the screen, and y of the game runs from the right edge to the left.
    def test_the_stick_is_read_the_turned_way(self):
        for move in ('dpad', 'lr'):
            with self.subTest(move=move), opened(game(move, "p.x = 300; p.y = 0; g.state.q = (input.right ? 1 : 0) + (input.left ? 2 : 0) + (input.up ? 4 : 0) + (input.down ? 8 : 0); p.y = g.state.q; "), size=PHONE) as page:
                st = page.evaluate("() => { const r = document.querySelector('.stick').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }")
                self.assertLess(st['y'], 844 / 3, 'the left of the game is the top of the screen')
                cdp = page.context.new_cdp_session(page)
                for (dx, dy), want in (((0, 48), 1), ((0, -48), 2), ((48, 0), 4 if move == 'dpad' else 0), ((-48, 0), 8 if move == 'dpad' else 0)):
                    cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': st['x'], 'y': st['y'], 'id': 1}]})
                    cdp.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': st['x'] + dx, 'y': st['y'] + dy, 'id': 1}]})
                    page.wait_for_timeout(200)
                    self.assertEqual(page.evaluate('() => window.__studio.declared().tracked[0].y'), want, (dx, dy))
                    cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
                    page.wait_for_timeout(100)

    def test_the_corners_the_controls_take_are_the_same_as_on_a_phone_held_sideways(self):
        for move in ('dpad', 'lr'):
            got = []
            for size in (SIDEWAYS, PHONE):
                with opened(game(move), size=size) as page:
                    page.wait_for_timeout(300)
                    st = page.evaluate('() => window.__studio.stats()')
                    c = page.evaluate("""() => { """ + P.PAGE_VIEW + """ return { stick: box(document.querySelector('.stick')).right,
                      act: Math.min(...[...document.querySelectorAll('#touch .act')].map((e) => box(e).left)), sizes: [...document.querySelectorAll('#touch .act')].map((e) => Math.round(box(e).width)) }; }""")
                    self.assertEqual(st['H'], 420)
                    self.assertGreaterEqual(st['phone']['safe']['left'] * st['scale'], c['stick'])
                    self.assertLessEqual(844 - st['phone']['safe']['right'] * st['scale'], c['act'])
                    self.assertEqual(c['sizes'], [60, 60])
                    got.append((st['safe'], st['phone']['safe']))
            with self.subTest(move=move):
                self.assertEqual(got[0], got[1])

    def test_a_finger_on_each_button_is_read(self):
        with opened(game('lr', "if (input.pressed('action')) p.y += 1; if (input.pressed('action2')) p.y += 10; "), size=PHONE) as page:
            for x, y in page.evaluate("() => [...document.querySelectorAll('#touch .act')].map((e) => { const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })"):
                self.assertGreater(y, 844 / 2, 'the right of the game is the bottom of the screen')
                page.touchscreen.tap(x, y)
                page.wait_for_timeout(200)
            self.assertEqual(page.evaluate('() => window.__studio.declared().tracked[0].y'), 11)

    def test_the_probe_judges_the_directions_through_the_turned_page(self):
        for update, dead in (('p.y = input.up ? 60 : 0; ', ['stick down']), (DUCK_AND_JUMP, [])):
            with self.subTest(dead=dead), opened(game('dpad', update), size=PHONE) as page:
                page.evaluate('() => window.__studio.freeze(true)')
                found, w = [], world(page)
                self.assertTrue(w['rot'])
                P._real_controls(page, page.context, {'width': 844, 'height': 390}, page.evaluate('() => window.__studio.stats().controls'), w['W'], w['H'], lambda kind, *a: found.append((kind, a[0])), {})
                self.assertEqual([k for k, _ in found], ['direction_dead'] * len(dead), found)
                for name in dead:
                    self.assertIn(name + ' changes nothing', found[0][1])

    def test_the_upright_pass_of_the_probe_does_not_judge_the_directions_a_second_time(self):
        with mock.patch.object(assemble, 'check_code', lambda c: []):
            result = P.probe_html(page_of(game('dpad', 'p.y = input.up ? 60 : 0; ')), passes=('phone', 'phone_sideways'), bot=False)
        self.assertEqual([(f['kind'], f['where']) for f in result['findings']], [('direction_dead', 'phone_sideways')])


def picture(size, box=None):
    im = Image.new('RGBA', size, (0, 0, 0, 0) if box else (40, 90, 40, 255))
    if box:
        im.paste((255, 0, 0, 255), box)
    out = io.BytesIO()
    im.save(out, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode()


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheChoosingScreenOfFighters(unittest.TestCase):
    def test_the_cards_stand_between_the_stick_and_the_buttons_and_a_finger_reaches_each(self):
        from tests import test_game_roster_browser as RT
        for n in (8, 12):
            roles = [f'fighter-{i + 1}' for i in range(n)]
            with mock.patch.object(RT, 'COLORS', RT.COLORS + RT.COLORS[:4]):
                art, files = RT.make_art(roles)
            js = RT.code([{'role': r, 'name': f'F {i + 1}'} for i, r in enumerate(roles)], easy=True)
            for size in ((844, 390), (667, 375), (568, 320), (390, 844), (375, 667), (320, 568)):
                with self.subTest(fighters=n, size=size), RT.opened(assemble.build_page(js, title='t', lang='en', art=art, phone=True), files, size=size, phone=True) as (page, errors, _asked):
                    page.tap('#screen-btn')
                    RT.until(page, 'choose')
                    page.wait_for_timeout(450)
                    self.assertEqual(world(page)['rot'], size[1] > size[0])
                    boxes, controls_ = page.evaluate("""() => { """ + P.PAGE_VIEW + """ const k = window.__studio.stats().scale;
                      return [window.__studio.roster().screen.boxes.map((b) => ({ x: b.x * k, y: b.y * k, w: b.w * k, h: b.h * k })),
                              [...document.querySelectorAll('#touch .tb.act, .stick')].map((e) => { const b = box(e); return { x: b.left, y: b.top, w: b.width, h: b.height }; })]; }""")
                    self.assertEqual((len(boxes), len(controls_)), (n + 1, 3))
                    for b in boxes:
                        self.assertGreaterEqual(round(min(b["w"], b["h"]), 1), 48)
                        for t in controls_:
                            self.assertFalse(b['x'] < t['x'] + t['w'] and t['x'] < b['x'] + b['w'] and b['y'] < t['y'] + t['h'] and t['y'] < b['y'] + b['h'], (b, t))
                    last = boxes[n - 1]
                    page.touchscreen.tap(*P._to_screen(page, [(last['x'] + last['w'] / 2, last['y'] + last['h'] / 2)])[0])
                    page.wait_for_timeout(200)
                    self.assertEqual((RT.state(page)['screen']['at'], errors), (roles[-1], []))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AFightingGameWithARoster(unittest.TestCase):
    """The checks of a phone judge the FIGHT of a game that opens on the choosing screen, and its screens do not move with the camera of the last fight."""

    def made(self, n=8, height='0.5', move='stick', jump=False, more=''):
        from tests import test_game_roster_browser as RT
        roles = RT.ROLES[:n]
        art, files = RT.make_art(roles)
        if jump:
            for r in roles:
                path = f'assets/148ai-motion-{r}-jump.webp'
                art['motions'][r]['jump'], files[path] = dict(art['motions'][r]['hit'], path=path), files[art['motions'][r]['hit']['path']]
        js = RT.code([{'role': r, 'name': f'F {i + 1}'} for i, r in enumerate(roles)], easy=True)
        for old, new in (("move: 'lr'", f"move: '{move}'"), ('h = g.H * 0.5', f'h = g.H * {height}'), ('act(me, foe, 14);', more + ' act(me, foe, 14);')):
            self.assertEqual(js.count(old), 1, old)
            js = js.replace(old, new)
        return RT, assemble.build_page(js, title='t', lang='en', art=art, phone=True), files

    def judged(self, **k):
        """What the probe says of the controls sideways, and the hero's height it reads."""
        RT, html, files = self.made(**k)
        with RT.opened(html, files, size=(844, 390), phone=True) as (page, errors, _asked):
            page.evaluate('() => { window.__studio.freeze(true); window.__studio.start(); }')
            found, world = [], page.evaluate('() => window.__studio.world()')
            P._real_controls(page, page.context, {'width': 844, 'height': 390}, page.evaluate('() => window.__studio.stats().controls'), world['W'], world['H'], lambda kind, *a: found.append((kind, a[0])), {})
            page.evaluate('() => { window.__studio.start(); window.__studio.advance(5); }')          # the choosing screen was drawn last
            return found, page.evaluate('() => window.__studio.stats().phone.ways'), P._hero_px(page)

    def test_the_directions_and_the_size_are_judged_in_the_fight(self):
        found, ways, px = self.judged(n=4, height='0.05')
        self.assertEqual([k for k, _ in found if k == 'direction_dead'], [], 'one row of cards does not make "up" dead')
        self.assertEqual(ways, ['left', 'right'], 'no jump motion: up is not offered')
        self.assertGreater(px, 0)
        self.assertLess(px, 390 * P.HERO_MIN_SHARE, 'the fighter of the fight, not the big one of the choosing screen')
        found, ways, px = self.judged(jump=True)
        self.assertEqual(ways, ['left', 'right', 'up'])
        self.assertTrue(any(k == 'direction_dead' and 'up' in m for k, m in found), 'the choosing screen moves with "up", the fight does not')

    def test_the_versus_screen_is_not_where_the_last_fight_scrolled_to(self):
        RT, html, files = self.made(more='g.camFollow(3000, null, 1); if (g.time > 4) { s.roster.won(); return; }')
        with RT.opened(html, files, size=(844, 390), phone=True) as (page, errors, _asked):
            page.evaluate('() => { window.__studio.freeze(true); window.__studio.toTheFight(true); window.__studio.start(); window.__studio.advance(60); }')
            self.assertGreater(page.evaluate('() => window.__studio.stats().phone.camX'), 500)
            page.evaluate('() => window.__studio.advance(200)')
            self.assertEqual((RT.state(page)['screen']['phase'], page.evaluate('() => window.__studio.stats().phone.camX')), ('versus', 0))

    def test_a_left_and_right_stick_still_says_down_for_the_special(self):
        RT, html, files = self.made(move='lr', more="g.hud.line('d', input.down ? 'DOWN' : '-');")
        with RT.opened(html, files, size=(844, 390), phone=True) as (page, errors, _asked):
            page.evaluate('() => { window.__studio.toTheFight(true); window.__studio.start(); }')
            page.wait_for_function("() => window.__studio.roster().screen.phase === 'fight'")
            st, cdp = page.evaluate(P._STICK_RECT), page.context.new_cdp_session(page)
            P._touch(page, cdp, 'touchStart', [(st['x'], st['y'])])
            P._touch(page, cdp, 'touchMove', [(st['x'], st['y'] + 50)])
            page.wait_for_function("() => window.__studio.stats().hud.lines.includes('DOWN')", timeout=4000)

    def test_a_trembling_thumb_moves_the_choice_once(self):
        RT, html, files = self.made()
        with RT.opened(html, files, size=(844, 390), phone=True) as (page, errors, _asked):
            page.tap('#screen-btn')
            RT.until(page, 'choose')
            st, cdp = page.evaluate(P._STICK_RECT), page.context.new_cdp_session(page)
            P._touch(page, cdp, 'touchStart', [(st['x'], st['y'])])
            for dx in (24, 19, 21, 18, 24):
                P._touch(page, cdp, 'touchMove', [(st['x'] + dx, st['y'])])
                page.wait_for_timeout(60)
            self.assertEqual(RT.state(page)['screen']['at'], 'fighter-2')


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TurnedOnTheChoosingScreen(unittest.TestCase):
    def turned(self, *, n=8, size=(844, 390), phone=True):
        from tests import test_game_roster_browser as RT
        roles = [f'fighter-{i + 1}' for i in range(n)]
        with mock.patch.object(RT, 'COLORS', RT.COLORS + RT.COLORS[:4]):
            art, files = RT.make_art(roles)
        js = RT.code([{'role': r, 'name': f'F {i + 1}'} for i, r in enumerate(roles)], easy=True)
        with RT.opened(assemble.build_page(js, title='t', lang='en', art=art, phone=phone), files, size=size, phone=True) as (page, errors, _asked):
            page.tap('#screen-btn')
            RT.until(page, 'choose')
            page.wait_for_timeout(300)
            page.set_viewport_size({'width': size[1], 'height': size[0]})
            page.wait_for_timeout(700)
            page.set_viewport_size({'width': size[0], 'height': size[1]})
            page.wait_for_timeout(500)
            before = page.evaluate('() => window.__studio.stats()')
            page.wait_for_timeout(400)
            after = page.evaluate('() => window.__studio.stats()')
            box, k = RT.state(page)['screen']['boxes'][n - 1], after['scale']
            at = page.evaluate('() => { const w = window.__studio.world(); return [w.vox, w.voy]; }')
            page.touchscreen.tap(at[0] + (box['x'] + box['w'] / 2) * k, at[1] + (box['y'] + box['h'] / 2) * k)
            page.wait_for_timeout(300)
            return errors, after['status'], after['frames'] - before['frames'], after['steps'] - before['steps'], RT.state(page)['screen']['at'], roles[-1]

    def test_the_game_goes_on_after_a_turn_upright_and_back(self):
        for n, size, phone in ((8, (844, 390), True), (8, (667, 375), True), (12, (568, 320), True), (8, (844, 390), False)):
            with self.subTest(fighters=n, size=size, phone=phone):
                errors, status, frames, steps, at, last = self.turned(n=n, size=size, phone=phone)
                self.assertEqual((errors, status, at), ([], 'playing', last))
                self.assertGreater(min(frames, steps), 2)
        # A turned page keeps a wide world, so only a very short screen still leaves the cards less than no height (flag off: the controls take a band). The game must go on there too; a finger is not asked
        # to reach the last card (on so short a screen it lies under the controls, known and not fixed here).
        errors, status, frames, steps, _at, _last = self.turned(n=12, size=(480, 120), phone=False)
        self.assertEqual((errors, status), ([], 'playing'))
        self.assertGreater(min(frames, steps), 2)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class OneBadPicture(unittest.TestCase):
    def test_an_error_while_drawing_is_reported_and_the_game_goes_on(self):
        for phone in (True, False):
            code = game().replace('draw: function (g, c) {', "draw: function (g, c) { if (g.steps > 5 && g.steps < 12) throw new Error('one bad picture');", 1)
            self.assertIn('one bad picture', code)
            with self.subTest(phone=phone), opened(code, phone=phone, start=False) as page:
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.evaluate('() => window.__studio.start()')
                page.wait_for_function('() => window.__studio.stats().steps > 60', timeout=6000)
                self.assertTrue(errors and all('one bad picture' in e for e in errors), 'the probe reads it as page_error')

    def test_a_game_that_always_fails_does_not_spin(self):
        code = game().replace('draw: function (g, c) {', "draw: function (g, c) { if (g.status === 'playing') throw new Error('always');", 1)
        with opened(code, start=False) as page:
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(2500)
            self.assertTrue(10 <= len(errors) <= 18, len(errors))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class StandingOnTheGround(unittest.TestCase):
    """The owner's recording of 2026-12-24: the hero stood above the path. A stage picture asks for its path from 67% to 95% of its height; a still picture of 100 x 200 has 40 empty rows under and 40 above the figure."""

    @contextlib.contextmanager
    def world(self, draw, phone=True):
        code = ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'hit' }] }, "
                "init: function (g) { g.state.p = { x: 1, y: 1 }; g.track(g.state.p); window.g_ = g; }, update: function () {}, draw: function (g, c) { " + draw + " } });")
        art = json.dumps({'stages': [picture((1600, 900))], 'walk': [{'walk_top': 0.67, 'walk_bottom': 0.95}], 'kinds': {'orc': 'enemy', 'ledge': 'obstacle', 'log': 'obstacle', 'arrow': 'projectile'},
                          'sprites': {'orc': picture((100, 200), (20, 40, 80, 160)), 'ledge': picture((100, 200), (20, 40, 80, 160)),
                                      'log': picture((200, 200), (20, 80, 180, 130)), 'arrow': picture((200, 200), (20, 80, 180, 120)), 'old': picture((100, 200), (20, 40, 80, 160))}})
        html = page_of(code, phone).replace('<script', f'<script>window.__art = {art};</script><script', 1)
        with mock.patch.dict(globals(), {'page_of': lambda c, p: html}), opened(code, phone=phone) as page:
            yield page

    def red_rows(self, page):
        return page.evaluate("""() => { const c = document.getElementById('game'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data, s = window.__studio.stats().scale; let a = -1, b = -1;
          for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x += 2) { const i = (y * c.width + x) * 4; if (d[i] > 200 && d[i + 1] < 60 && d[i + 2] < 60) { if (a < 0) a = y; b = y; } } return [a / s, (b + 1) / s]; }""")

    def test_a_character_stands_with_its_feet_on_the_line_and_keeps_its_size(self):
        draw = "g.drawSprite(c, 'orc', g.W / 2, 300, 200, {});"
        with self.world(draw) as page:
            top, feet = self.red_rows(page)
            self.assertAlmostEqual(feet, 300, delta=4)
            self.assertAlmostEqual(feet - top, 120, delta=5)
        with self.world(draw, phone=False) as page:
            self.assertAlmostEqual(self.red_rows(page)[1], 260, delta=4, msg='as before: 40 units above the line')

    def test_the_shadow_a_squash_and_the_playtest_have_the_feet_where_they_are(self):
        with self.world("g.drawSprite(c, 'orc', g.W / 2, 300, 200, { sy: 0.5 });") as page:
            self.assertAlmostEqual(self.red_rows(page)[1], 300, delta=4, msg='squashed on its feet, not under the ground')
        with self.world("window.r_ = []; var d = c.drawImage, e = c.arc; c.drawImage = function (im) { var m = c.getTransform(); r_.push((m.f + (arguments[6] + arguments[8]) * m.d) / window.__studio.stats().scale); return d.apply(c, arguments); }; "
                        "c.arc = function (x, y) { var m = c.getTransform(); r_.push((m.f + y * m.d) / window.__studio.stats().scale); return e.apply(c, arguments); }; "
                        "g.drawSprite(c, 'orc', g.W / 2, 300, 200, {}); delete c.drawImage; delete c.arc;") as page:
            shadow, bottom = page.evaluate('() => window.r_')
            self.assertAlmostEqual(shadow, 300, delta=2)
            self.assertAlmostEqual(bottom, 300, delta=2, msg='the playtest reads the feet from the bottom of the drawn rectangle')

    def test_what_does_not_stand_is_drawn_as_before_and_a_flat_log_does_not_grow(self):
        for role, h, want in (('arrow', 100, (240, 260)), ('old', 100, (220, 280)), ('log', 100, (275, 300))):          # 'old' has no kind
            with self.subTest(role=role), self.world(f"g.drawSprite(c, '{role}', g.W / 2, 300, {h}, {{}});") as page:
                got = self.red_rows(page)
                self.assertAlmostEqual(got[0], want[0], delta=3)
                self.assertAlmostEqual(got[1], want[1], delta=3)

    def test_the_top_of_a_platform_is_where_the_game_thinks_it_is(self):
        with self.world("g.drawSprite(c, 'ledge', g.W / 2, 300, 100, {});") as page:
            top, bottom = self.red_rows(page)
            self.assertAlmostEqual(top, 200, delta=4)
            self.assertAlmostEqual(bottom, 300, delta=4)

    def test_on_a_phone_held_sideways_the_feet_are_on_the_path_and_not_at_its_far_edge(self):
        share = "() => { const g = window.g_, far = g.groundY(0, 0, 1), near = g.groundY(0, 1, 1); return (Math.max(far, Math.min(near, g.H - g.safe.bottom)) - far) / (near - far); }"
        with self.world('') as page:
            self.assertGreater(page.evaluate(share), 0.6)
        with self.world('', phone=False) as page:
            self.assertLess(page.evaluate(share), 0.05, 'as before: the band of the buttons pushed the feet up to the far edge')


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AHitIsSeen(unittest.TestCase):
    def test_without_phone_play_an_impact_moves_the_world_and_never_the_hud(self):
        ui = "drawUI: function (g, c) { window.ui = c.getTransform().a; },"
        with opened(game('stick', "if (window.go) { window.go = 0; g.impact(p.x + 30, g.H * 0.6, { power: 1 }); } window.world = 1; ", extra=ui), phone=False) as page:
            page.evaluate('() => { window.__studio.freeze(true); window.__studio.advance(1); }')
            still = page.evaluate('() => window.ui')
            hit = page.evaluate("""() => { const x = document.getElementById('game').getContext('2d'), fill = x.fillRect; let zoomed = 0;
              x.fillRect = function () { zoomed = Math.max(zoomed, x.getTransform().a); return fill.apply(x, arguments); };
              window.go = 1; window.__studio.advance(1); x.fillRect = fill; return [window.ui, zoomed]; }""")
            self.assertGreater(hit[1], still * 1.05, 'the hit moved the view in')
            self.assertAlmostEqual(hit[0], still, places=6, msg='the HUD is drawn as before the hit')

    def test_an_impact_holds_the_frame_moves_the_view_in_and_ends_on_a_turned_page_too(self):
        for size in (SIDEWAYS, PHONE):
            with self.subTest(size=size):
                self.impact(size)

    def impact(self, size):
        with opened(game('stick', "if (g.steps === 20) g.impact(p.x + 30, g.H * 0.6, { power: 1 }); "), size=size) as page:
            page.evaluate('() => window.__studio.freeze(true)')
            run = '(n) => { window.__studio.start(); window.__studio.run(n, []); return [window.__studio.stats().phone.zoom, window.__studio.stats().steps]; }'
            self.assertEqual(page.evaluate(run, 19)[0], 1)
            zoom, steps = page.evaluate(run, 24)
            self.assertGreater(zoom, 1.1)
            self.assertEqual(steps, 20, 'the frame is held on the contact')
            self.assertEqual(page.evaluate(run, 60)[0], 1)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheProbe(unittest.TestCase):
    def kinds(self, code, phone=True):
        with mock.patch.object(assemble, 'check_code', lambda c: []):
            result = P.probe_html(page_of(code, phone), passes=('phone_sideways',), bot=False)
        return {f['kind']: f['message'] for f in result['findings']}, result

    def test_a_direction_that_does_nothing_is_a_finding_and_names_the_direction(self):
        found, _ = self.kinds(game('dpad', 'p.y = input.up ? 60 : 0; '))
        self.assertEqual(list(found), ['direction_dead'])
        self.assertIn('stick down changes nothing', found['direction_dead'])

    def test_a_direction_the_game_leaves_out_is_not_shown_and_not_judged_but_is_still_read(self):
        code = game('stick', 'p.y = input.up ? 60 : input.down && input.action ? 90 : 0; ', ways=['left', 'right', 'up'])
        self.assertEqual(self.kinds(code)[0], {})
        with opened(code) as page:
            self.assertEqual(page.evaluate("() => document.querySelector('.stick').className"), 'stick rest axis-xy no-down')
            page.evaluate('() => { window.__studio.freeze(true); window.__studio.start(); }')
            st, hit = page.evaluate(P._STICK_RECT), page.evaluate(P._CONTROL_RECTS)[0]
            run = P._touch_run(page, page.context.new_cdp_session(page), [[(st['x'], st['y']), (st['x'], st['y'] + 48)], [(hit['x'], hit['y'])]])
            self.assertIn(90, [row[0]['y'] for step, row in run.items() if step != 'pictures'], 'down together with a button still reaches the game')

    def test_a_game_that_jumps_and_ducks_passes_and_so_does_a_sideways_only_one(self):
        self.assertEqual(self.kinds(game('dpad', DUCK_AND_JUMP))[0], {})
        self.assertEqual(self.kinds(game('lr'))[0], {})

    def test_directions_that_mean_something_only_in_a_situation_are_not_dead(self):
        snake = ("var d = p.d = p.d || [1, 0]; if (input.pressed('left') && !d[0]) p.d = [-1, 0]; if (input.pressed('right') && !d[0]) p.d = [1, 0]; "
                 "if (input.pressed('up') && !d[1]) p.d = [0, 1]; if (input.pressed('down') && !d[1]) p.d = [0, -1]; p.x += p.d[0] * 60 * dt - input.x * 240 * dt; p.y += p.d[1] * 60 * dt; ")
        car = "p.v = (p.v || 0) * 0.98 + (input.up ? 4 : input.down ? -4 : 0); p.y = p.v / 8; p.x += input.x * dt * (Math.abs(p.v) - 240); "
        late = "p.x -= input.x * 240 * dt; if (g.time > 3) { p.y = clampY(p.y + (input.up ? 90 : input.down ? -90 : 0) * dt); p.x += input.x * 200 * dt; } function clampY(y) { return Math.max(0, Math.min(200, y)); } "
        for name, update in (('snake', snake), ('car', car), ('countdown', late)):
            with self.subTest(name):
                self.assertNotIn('direction_dead', self.kinds(game('dpad', update))[0])

    def test_a_hero_at_the_edge_is_not_a_dead_direction(self):
        self.assertEqual(self.kinds(game('dpad', DUCK_AND_JUMP + 'p.x = Math.max(300, Math.min(700, p.x)); '))[0], {})

    def test_a_tiny_hero_and_a_huge_one_are_findings(self):
        self.assertEqual(list(self.kinds(game('lr', size='40'))[0]), ['hero_too_small'])
        self.assertEqual(list(self.kinds(game('lr', size='300'))[0]), ['hero_too_big'])

    def test_without_the_flag_the_checks_are_the_old_ones(self):
        self.assertEqual(self.kinds(game('dpad', 'p.y = input.up ? 60 : 0; ', size='40'), phone=False)[0], {})

    def test_a_player_held_after_an_action_is_a_finding_and_a_short_one_is_not(self):
        held = "if (input.pressed('action')) p.until = g.time + %s; if (g.time < (p.until || 0)) p.x -= input.x * 240 * dt; "
        found, result = self.kinds(game('lr', held % '1.2'))
        self.assertEqual(list(found), ['input_locked'], result['measures']['phone_sideways'].get('after_a_tap'))
        self.assertIn('the stick is ignored for', found['input_locked'])
        self.assertEqual(self.kinds(game('lr', held % '0.4'))[0], {})

    def test_the_kits_own_fighter_is_free_in_time_and_stays_clear_of_the_controls(self):
        punch = FIGHT.replace("if (input.pressed('action')) {", "if (input.pressed('action')) { s.p.act('punch', { follow: 1.5 });")
        found, result = self.kinds(punch)
        self.assertNotIn('input_locked', found, result['measures']['phone_sideways'].get('after_a_tap'))
        self.assertNotIn('fighter_under_controls', found)
        self.assertEqual({r['struck'] for r in result['measures']['phone_sideways']['after_a_tap']}, {'punch'})
        # the same fight with nothing that keeps him in: he walks under the buttons
        hand = punch.replace('s.p.go(input.x); ', 's.p.x = Math.max(40, Math.min(g.W - 40, s.p.x + input.x * 240 * dt)); ')
        found, _ = self.kinds(hand)
        self.assertIn('fighter_under_controls', found)
        # the same walk when no opponent is in the fight any more: nothing keeps him in there, and it is no finding
        found, _ = self.kinds(hand.replace('s.fight = true;', 's.fight = false;'))
        self.assertNotIn('fighter_under_controls', found)

    def test_the_playtest_of_a_phone_game_plays_it_turned_and_finds_nothing(self):
        result = P.probe_html(page_of(game('dpad', DUCK_AND_JUMP)), passes=('phone_sideways',), bot=False, play=True)
        pt = result['measures']['playtest']
        self.assertEqual(pt['status'], 'done', pt)
        self.assertEqual(pt['measures']['before']['H'], 420)
        self.assertEqual([i['kind'] for i in pt['info']], [])


# ---- the owner's fighting game of 2026-12-28: a zoomed iPhone, words stacked on each other, fighters under the buttons, a score panel over the play ------------------------------------------

FIGHT = ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'lr', pointer: null, buttons: [{ name: 'action', label: 'A', aria: 'hit' }] }, "
         "init: function (g) { var s = g.state; s.p = Studio.actor(g, 'hero', { x: 400, y: 380, tall: 160, left: -4000, right: 4000 }); g.track(s.p); s.e = Studio.actor(g, 'enemy', { x: 1400, y: 380, tall: 160 }); s.foes = Studio.foes(g); s.fight = true; }, "
         "update: function (g, dt, input) { var s = g.state; s.p.go(input.x); if (s.fight) { s.foes.step(dt, [s.e], s.p); s.e.update(dt); } s.p.update(dt); if (input.pressed('action')) { g.floatText(400, 200, 'not yet'); g.floatText(400, 160, '+10'); } }, "
         "draw: function (g, c) { c.fillStyle = '#000'; c.fillRect(0, 0, g.W, g.H); } });")


def held(page, way, seconds):
    st = page.evaluate(P._STICK_RECT)
    cdp = page.context.new_cdp_session(page)
    P._touch(page, cdp, 'touchStart', [(st['x'], st['y'])])
    P._touch(page, cdp, 'touchMove', [(st['x'] + way * 48, st['y'])])
    page.wait_for_timeout(int(seconds * 1000))


def where(page):
    return page.evaluate("() => ({ x: window.__studio.declared().tracked[0].x, safe: window.__studio.stats().phone.safe, W: window.__studio.world().W, camX: window.__studio.stats().phone.camX })")


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class AFightOnAPhone(unittest.TestCase):
    def test_the_player_is_never_walked_under_the_buttons_while_a_fight_is_on(self):
        for way in (1, -1):
            with self.subTest(way=way), opened(FIGHT) as page:
                held(page, way, 5)
                w = where(page)
                self.assertGreater(w['safe']['left'], 0)
                self.assertGreaterEqual(w['x'] - w['camX'], w['safe']['left'], w)
                self.assertLessEqual(w['x'] - w['camX'], w['W'] - w['safe']['right'], w)

    def test_with_no_opponent_left_the_whole_screen_is_his(self):
        with opened(FIGHT.replace('s.fight = true;', 's.fight = false;')) as page:
            held(page, 1, 5)
            w = where(page)
            self.assertGreater(w['x'] - w['camX'], w['W'] - w['safe']['right'], w)

    def test_the_same_words_still_on_the_screen_are_written_once_and_numbers_each_time(self):
        with opened(FIGHT) as page:
            page.evaluate("""() => { const cx = document.getElementById('game').getContext('2d'), own = cx.fillText; window.__said = {};
              cx.fillText = function (t) { window.__said[t] = (window.__said[t] || 0) + 1; return own.apply(this, arguments); }; }""")
            for _ in range(4):
                page.tap('#touch .act')
                page.wait_for_timeout(80)
            seen = page.evaluate("""() => new Promise(res => requestAnimationFrame(() => { window.__said = {}; requestAnimationFrame(() => res(window.__said)); }))""")
            self.assertEqual(seen.get('not yet'), 1, seen)
            self.assertEqual(sum(n for t, n in seen.items() if '+10' in t), 4, seen)

    def test_a_touch_on_the_play_or_a_game_button_is_refused_to_the_browser_and_the_pause_button_still_works(self):
        with opened(FIGHT) as page:
            page.evaluate("() => { window.__refused = []; document.addEventListener('touchstart', e => window.__refused.push(e.defaultPrevented), { passive: true }); }")
            cdp = page.context.new_cdp_session(page)
            button = page.evaluate(P._CONTROL_RECTS)[0]
            for point in ((420, 200), (button['x'], button['y'])):
                P._touch(page, cdp, 'touchStart', [point])
                P._touch(page, cdp, 'touchEnd', [])
                page.wait_for_timeout(500)
            page.tap('#pausebtn')
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate('() => window.__refused'), [True, True, False])
            self.assertEqual(page.evaluate(STATUS), 'paused')
            self.assertEqual(page.evaluate("() => getComputedStyle(document.getElementById('game')).position"), 'fixed')

    def test_a_zoom_asked_to_be_undone_twice_in_a_moment_is_undone_the_second_time_too(self):
        with opened(FIGHT) as page:
            n = page.evaluate("""() => new Promise(res => { let n = 0; const meta = document.querySelector('meta[name=viewport]');
              new MutationObserver(ms => ms.forEach(() => { if (meta.content.indexOf('maximum-scale=1.01') >= 0) n += 1; })).observe(meta, { attributes: true });
              Object.defineProperty(window.visualViewport, 'scale', { configurable: true, get: () => 2 });
              window.visualViewport.dispatchEvent(new Event('resize'));
              setTimeout(() => window.visualViewport.dispatchEvent(new Event('resize')), 100);
              setTimeout(() => res(n), 800); })""")
            self.assertEqual(n, 2)

    def test_the_score_panel_on_a_phone_is_two_lines_at_most(self):
        code = FIGHT.replace("init: function (g) { var s = g.state;", "init: function (g) { var s = g.state; g.hud.line('a', 'Round one of the great city tournament'); g.hud.line('b', 'Beat every guard before the boss'); "
                             "g.hud.line('c', 'Special move charges with every hit'); g.hud.line('d', 'Three hits make a double score');")
        with opened(code) as page:
            page.wait_for_timeout(400)
            self.assertLessEqual(page.evaluate('() => window.__studio.stats().hud.box.rows'), 2)


if __name__ == '__main__':
    unittest.main()
