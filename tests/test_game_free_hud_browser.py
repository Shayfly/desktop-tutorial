"""The kit's own layer over a free-form game, in a real Chromium (omni_prod/game_free/studio.js, assemble.py). Browser-only: runs in
browser-python's `game-free` job, where a skip fails.

The owner's game of 2026-12-20 ("שליח הכוכבים": a ship, a joystick, a turbo button, asteroids, stars, five levels) showed seven faults on a
phone, and each came from the kit or from what the prompt let the model do, so every game had them:
 1. a line "saved progress: stage 0 | stars: 5" under the title all through the play: saved progress is shown on the start screen only
    (g.progress), and only when a save was really loaded;
 2. stars and asteroids over the score, the best score and the pause button: the HUD is its own top layer, drawn after everything the game
    draws, on a backdrop, and wrapped clear of the pause and sound buttons; the band is reserved as g.safe.top;
 3. a turbo meter drawn in the middle of the playfield: g.meter puts it on the button as a ring (in the HUD without touch);
 4. an unlabelled progress bar on the right edge: g.goal draws it in the HUD with its label;
 5. "(or the arrows)" and "(or space)" on a phone: keyboard hints are shown only where there is no touch (texts.keys);
 6. the pause and sound buttons as emoji: the kit draws them as line icons;
 7. asteroids under the joystick and the turbo button: g.safe.bottom covers every on-screen control as measured in the page, and the probe
    warns when the declared playing area runs under them.
Mutations: tests/negative_controls/game_free_hud.json (browser)."""
from __future__ import annotations

import contextlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from omni_prod.game_free import assemble
from omni_prod.game_free import probe as P

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

ROOT = Path(__file__).resolve().parents[1]
PHONE, PHONE_SIDEWAYS, DESKTOP = (390, 844), (844, 390), (1000, 600)

# the owner's start text, word for word as the game wrote it (the screenshot of 2026-12-20), and the keyboard line where it belongs
OWNER_START = "הזיזו את החללית עם הג'ויסטיק (או החצים) ולחצו טורבו (או רווח) כדי להאיץ. אספו כוכבים!"
OWNER_KEYS = 'במקלדת: חצים לנווט, רווח לטורבו.'
KEY_HINT = re.compile(r'החצים|חצים|רווח|מקלדת|\bspace\b|\barrows?\b|\bkeys?\b|\benter\b', re.I)

# a game that ignores the HUD band: white and yellow sprites over the whole top of the screen, in draw AND in drawUI (the game's own layer over the world)
CROWDED_TOP = ("for (var i = 0; i < 60; i++) { c.fillStyle = i % 2 ? '#ffffff' : '#ffee55'; c.fillRect((i * 37) % g.W - 10, (i * 13) % (g.H * 0.2), 70, 70); }")


# the playing field: asteroids of a few colours across the whole screen, as a real game has (a field of one colour is blank_canvas to the probe)
FIELD = (" for (var j = 0; j < 48; j++) { c.fillStyle = ['#8a5a3c', '#c9905e', '#5d6b8a', '#e0d27a'][j % 4]; c.beginPath(); c.arc((j * 131) % g.W, (j * 89) % g.H, 18 + j % 3 * 8, 0, 7); c.fill(); }")


def ship_game(*, lang='he', start=OWNER_START, keys=OWNER_KEYS, controls="{ move: 'stick', buttons: [{ name: 'action2', label: 'T', aria: 'טורבו' }] }",
              init='', update='', draw_ui=CROWDED_TOP, play='g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom };'):
    texts = {'start': start, 'win': 'ניצחון', 'lose': 'הפסד'}
    if keys is not None:
        texts['keys'] = keys
    return ("Studio.game({ title: 'שליח הכוכבים', lang: '" + lang + "', texts: " + json.dumps(texts, ensure_ascii=False) + ", lives: 3, controls: " + controls + ", "
            "init: function (g) { g.state.p = { x: 200, y: 300 }; g.track(g.state.p); " + init + " }, "
            "update: function (g, dt, input) { " + play + " g.state.p.x += input.x * 3; g.state.p.y += input.y * 3; g.score = 120; g.best = 50; " + update + " }, "
            "draw: function (g, c) { c.fillStyle = '#0a1030'; c.fillRect(0, 0, g.W, g.H); " + CROWDED_TOP + FIELD + " c.fillStyle = '#7bd'; c.fillRect(g.state.p.x - 20, g.state.p.y - 20, 40, 40); }, "
            "drawUI: function (g, c) { " + draw_ui + " } });")


def page_of(code, lang='he'):
    with mock.patch.object(assemble, 'check_code', lambda c: []):
        return assemble.build_page(code, title='t', lang=lang)


@contextlib.contextmanager
def opened(code, size, *, touch, start=True, lang='he'):
    """The kit's page in a context of `size` (CSS px): a phone with touch, or a computer with a mouse; started unless start=False."""
    with sync_playwright() as p:
        browser = P._launch(p)
        try:
            ctx = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=touch, is_mobile=touch, device_scale_factor=2)
            page = ctx.new_page()
            page.set_content(page_of(code, lang))
            page.wait_for_function('() => window.__studio')
            page.wait_for_timeout(200)
            if start:
                page.evaluate('() => window.__studio.start()')
                page.wait_for_timeout(500)
            yield page
        finally:
            browser.close()


@contextlib.contextmanager
def served(code):
    """The page over HTTP on a computer (a real origin, so a save survives a reload), not started."""
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        (Path(d) / 'index.html').write_text(page_of(code, 'en'), encoding='utf-8')
        server, url = P.serve_dir(d)
        browser = P._launch(p)
        try:
            page = browser.new_context(viewport={'width': 1000, 'height': 600}).new_page()
            page.goto(url, wait_until='load')
            page.wait_for_function('() => window.__studio')
            yield page
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


# the luminance of a CSS pixel of the canvas (device pixels read at dpr)
_LUM = """([x, y]) => { """ + P.PAGE_VIEW + """ const c = document.getElementById('game'), k = c.width / IW, d = c.getContext('2d').getImageData(Math.round(x * k), Math.round(y * k), 1, 1).data;
  return 0.2126 * d[0] + 0.7152 * d[1] + 0.0722 * d[2]; }"""
_MAX_LUM_IN = """([x0, y0, x1, y1]) => { """ + P.PAGE_VIEW + """ const c = document.getElementById('game'), k = c.width / IW, x = c.getContext('2d');
  const d = x.getImageData(Math.round(x0 * k), Math.round(y0 * k), Math.max(1, Math.round((x1 - x0) * k)), Math.max(1, Math.round((y1 - y0) * k))).data; let m = 0;
  for (let i = 0; i < d.length; i += 4) m = Math.max(m, 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]); return m; }"""
_CHIPS = """() => { """ + P.PAGE_VIEW + """ return ['mute', 'pausebtn'].map(id => { const b = document.getElementById(id), r = box(b), s = b.getBoundingClientRect(), hit = document.elementFromPoint(s.left + s.width / 2, s.top + s.height / 2);
  const bg = getComputedStyle(b).backgroundColor.match(/[\\d.]+/g).map(Number);
  return { id, rect: [r.left, r.top, r.right, r.bottom], onTop: !!hit && (hit === b || b.contains(hit)), alpha: bg.length > 3 ? bg[3] : 1,
           svg: !!b.querySelector('svg'), text: b.textContent, emoji: /\\p{Extended_Pictographic}/u.test(b.textContent) }; }); }"""
_CONTROLS_TOP = """() => { """ + P.PAGE_VIEW + """ const r = [...document.querySelectorAll('#touch .tb, .stick')].filter(e => !e.closest('[hidden]') && getComputedStyle(e).display !== 'none').map(e => box(e).top);
  return r.length ? Math.min(...r) : null; }"""


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheHudIsItsOwnLayer(unittest.TestCase):
    def test_the_hud_is_never_overdrawn_by_what_the_game_draws(self):
        """Fault 2: the game paints the whole top of the screen white and yellow, in draw and in drawUI. The HUD's backdrop must still be dark there and its words
        bright, on a phone held both ways and on a computer; the band it takes, with the pause and sound buttons, is reserved as g.safe.top."""
        # the whole top band is painted white as well: the sprites alone leave gaps, and on a wide screen they may miss the backdrop's padding (which gap depends on the fonts)
        band_white = CROWDED_TOP + " c.fillStyle = '#ffffff'; c.fillRect(0, 0, g.W, g.H * 0.2);"
        for size, touch in ((PHONE, True), (PHONE, False), (PHONE_SIDEWAYS, True), (DESKTOP, False)):
            with self.subTest(size=size, touch=touch), opened(ship_game(draw_ui=band_white), size, touch=touch) as page:
                st = page.evaluate('() => window.__studio.stats()')
                box = st['hud']['box']
                self.assertIsNotNone(box, 'the HUD was drawn')
                mid = box['y'] + box['h'] / 2
                inside = [box['x'] + box['pad'] * 0.5, mid], [box['x'] + box['w'] - box['pad'] * 0.5, mid]
                for pt in inside:            # the backdrop's own padding, where no letter is: dark although the game painted it white
                    self.assertLess(page.evaluate(_LUM, pt), 130, (size, pt, 'the backdrop is drawn over the game, under the words'))
                self.assertGreater(page.evaluate(_MAX_LUM_IN, [box['x'], box['y'], box['x'] + box['w'], box['y'] + box['h']]), 200, 'the words are drawn on it')
                chips = page.evaluate(_CHIPS)
                for c in chips:      # the HUD never runs under the pause and sound buttons
                    self.assertTrue(c['rect'][2] <= box['x'] or c['rect'][0] >= box['x'] + box['w'], (size, c['id'], c['rect'], box))
                band = page.evaluate('() => window.__studio.world().voy') + st['safe']['top'] * st['scale']          # where the reserved band ends on the screen
                self.assertGreaterEqual(band + 0.5, box['y'] + box['h'], (size, 'g.safe.top covers the HUD', st['safe']))
                self.assertGreaterEqual(band + 0.5, max(c['rect'][3] for c in chips), (size, 'and the pause and sound buttons', st['safe']))

    def test_a_long_hud_wraps_and_is_still_reserved(self):
        """On a 390 px window the score, three hearts, the time and the best score do not fit beside the two buttons: the HUD takes a second line and g.safe.top grows with it.
        A window without touch: a touch phone held upright now plays turned, 844 px wide (the owner 2026-12-24, landscape only)."""
        code = ship_game().replace('lives: 3,', 'lives: 3, timeLimit: 90,')
        with opened(code, PHONE, touch=False) as page:
            page.add_style_tag(content='div[aria-hidden="true"]{padding-top:300px !important}')          # the screen's inset takes the bar above the world: the HUD stays on the world
            page.wait_for_timeout(400)
            st = page.evaluate('() => window.__studio.stats()')
            self.assertGreaterEqual(st['hud']['box']['rows'], 2, st['hud'])
            voy = page.evaluate('() => window.__studio.world().voy')          # a wide world in a tall window: it begins below the top of the screen
            self.assertGreaterEqual(voy + st['safe']['top'] * st['scale'] + 0.5, st['hud']['box']['y'] + st['hud']['box']['h'])

    def test_the_kits_buttons_stay_on_top_and_their_backdrop_is_solid_enough_to_read(self):
        for size, touch in ((PHONE, True), (DESKTOP, False)):
            with self.subTest(size=size), opened(ship_game(), size, touch=touch) as page:
                for c in page.evaluate(_CHIPS):
                    self.assertTrue(c['onTop'], c)
                    self.assertGreaterEqual(c['alpha'], 0.6, c)


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class NoKeyboardHintOnATouchDevice(unittest.TestCase):
    def screen_text(self, code, size, touch):
        with opened(code, size, touch=touch, start=False) as page:
            return page.evaluate("() => document.getElementById('screen-text').innerText")

    def test_the_owners_start_text_on_a_phone_has_no_keyboard_hint_and_still_says_how_to_play(self):
        for size in (PHONE, PHONE_SIDEWAYS):
            text = self.screen_text(ship_game(), size, True)
            self.assertNotRegex(text, KEY_HINT, (size, text))
            self.assertIn("הג'ויסטיק", text)
            self.assertIn('טורבו', text)

    # (lang, game text that names a key and must stay whole, a sentence that begins with a keyboard marker and goes). The kit's stripping is a narrow backup: a key word
    # alone, a bracket that is not an alternative, or a hint written another way is never touched (texts.keys is where a keyboard line belongs).
    STAYS = (
        ('he', 'גם עם חצים אפשר לנצח את הדרקון. אספו את האוצר (5 מקשים קסומים). המפתח פותח את השער. במקלדתו של המלך יש כתר. במקלדת הקסומה יש שבעה צלילים.', 'במקלדת: חצים לכוון, רווח לקפוץ.'),
        ('ar', 'المفتاح الذهبي يفتح باب القلعة. تجنّب الأسهم المتطايرة.', 'بلوحة المفاتيح: الأسهم للتوجيه.'),
        ('en', 'Fly through space and collect the keys. Dodge the arrows, or the arrows hit you. Grab the space bar of chocolate! With the keyboard warrior gone, the city is quiet. On the keyboard of the old piano a cat sleeps. Keyboard-Cat is back! Keyboard-smashing goblins attack the city. From the keyboard, a melody rises.', 'On a keyboard, press space to jump.'),
    )

    def test_game_text_that_names_a_key_stays_and_only_the_keyboard_sentence_goes_in_every_language(self):
        for lang, stays, hint in self.STAYS:
            with self.subTest(lang=lang):
                text = self.screen_text(ship_game(lang=lang, start=stays + ' ' + hint, keys=None), PHONE, True)
                self.assertEqual(text, stays, (lang, 'the game text stays whole and the keyboard sentence goes'))
                self.assertEqual(self.screen_text(ship_game(lang=lang, start=stays + ' ' + hint, keys=None), DESKTOP, False), stays + ' ' + hint, 'a computer shows it all')

    # the common shapes of a keyboard line, each after a game sentence that must stay (follow-up of #839): the marker, then ':', ',', '?' or a dash
    MARKERS = (
        ('en', 'Fly fast.', ('Keyboard: arrows to steer.', 'On your keyboard, press space.', 'On keyboard, arrows steer.', 'Using a keyboard? Arrows steer.', 'On a keyboard \u2014 arrows steer.', 'Keyboard - arrows steer.')),
        ('he', 'טוסו מהר.', ('מקלדת: חצים לנווט.', 'עם המקלדת: חצים לנווט.', 'במקלדת: רווח לטורבו.', 'ובמקלדת: חצים לנווט.', 'ובמקלדת - חצים לנווט.', 'ועם המקלדת: חצים לנווט.')),
        ('ar', 'طِر بسرعة.', ('لوحة المفاتيح: الأسهم.', 'باستخدام لوحة المفاتيح: الأسهم للتوجيه.')),
    )

    def test_every_common_keyboard_line_goes_on_a_phone_and_a_question_takes_its_answer(self):
        for lang, game, hints in self.MARKERS:
            for hint in hints:
                with self.subTest(lang=lang, hint=hint):
                    self.assertEqual(self.screen_text(ship_game(lang=lang, start=game + ' ' + hint, keys=None), PHONE, True), game)

    def test_only_a_bare_keyboard_question_takes_the_next_sentence(self):
        """A bare keyboard question ('Using a keyboard?') goes together with its answer when the answer names a key ('Arrows steer.'); when the answer names
        no key ('Press W to jump.', 'Never heard of it.') both stay, since an answer without its question would be a hint with no subject. When the answer is itself a
        keyboard line ('On a keyboard, press W to jump.', 'Keyboard: press W.', another 'Keyboard?') the question goes with it. A keyboard line that asks something else
        ('Keyboard: ready to play?') goes alone, and a bare question with nothing after it goes too: it is what is left of a hint."""
        for lang, text, shown in (('en', 'Fly fast. Keyboard: ready to play? The dragon awaits!', 'Fly fast. The dragon awaits!'),
                                  ('he', 'טוסו מהר. מקלדת: מוכנים? יאללה, לדרך!', 'טוסו מהר. יאללה, לדרך!'),
                                  ('en', 'Fly fast. Keyboard? Arrows steer.', 'Fly fast.'),
                                  ('he', 'טוסו מהר. במקלדת? חצים לנווט.', 'טוסו מהר.'),
                                  ('ar', 'طِر بسرعة. بلوحة المفاتيح؟ الأسهم للتوجيه.', 'طِر بسرعة.'),
                                  ('en', 'Keyboard? Never heard of it. Tap to fly!', 'Keyboard? Never heard of it. Tap to fly!'),
                                  ('en', 'Using a keyboard? Press W to jump.', 'Using a keyboard? Press W to jump.'),
                                  ('he', 'טוסו מהר. במקלדת? לחצו W כדי לקפוץ.', 'טוסו מהר. במקלדת? לחצו W כדי לקפוץ.'),
                                  ('ar', 'طِر بسرعة. بلوحة المفاتيح؟ اضغط W للقفز.', 'طِر بسرعة. بلوحة المفاتيح؟ اضغط W للقفز.'),
                                  ('en', 'Fly fast. Using a keyboard?', 'Fly fast.'),
                                  ('en', 'Fly fast. Using a keyboard? ', 'Fly fast.'),
                                  ('en', 'Fly fast. Keyboard?\n', 'Fly fast.'),
                                  ('he', 'טוסו מהר. במקלדת?   ', 'טוסו מהר.'),
                                  ('ar', 'طِر بسرعة. بلوحة المفاتيح؟ ', 'طِر بسرعة.'),
                                  ('en', 'Fly fast. Using a keyboard? On a keyboard, press W to jump.', 'Fly fast.'),
                                  ('en', 'Fly fast. Using a keyboard? Keyboard: press W.', 'Fly fast.'),
                                  ('en', 'Fly fast. Keyboard? Keyboard? Arrows steer.', 'Fly fast.'),
                                  ('he', 'טוסו מהר. במקלדת? במקלדת: לחצו W.', 'טוסו מהר.'),
                                  ('en', 'Fly fast. Keyboard: ready to play? Dodge the arrows!', 'Fly fast. Dodge the arrows!')):      # not a bare question: the next sentence is not its answer
            with self.subTest(text=text):
                self.assertEqual(self.screen_text(ship_game(lang=lang, start=text, keys=None), PHONE, True), shown)

    def test_a_start_text_that_is_only_a_hint_is_shown_as_written_never_empty(self):
        self.assertEqual(self.screen_text(ship_game(lang='en', start='On a keyboard, press space to jump.', keys=None), PHONE, True), 'On a keyboard, press space to jump.')

    def test_on_a_computer_the_keys_are_shown(self):
        text = self.screen_text(ship_game(), DESKTOP, False)
        self.assertIn(OWNER_KEYS, text)
        self.assertIn('(או החצים)', text)

    def test_the_reference_games_show_no_keyboard_hint_on_a_phone(self):
        for name in ('ski', 'penalty', 'hero'):
            code = (ROOT / f'omni_prod/game_free/samples/{name}.js').read_text(encoding='utf-8')
            text = self.screen_text(code, PHONE, True)
            self.assertNotRegex(text, KEY_HINT, (name, text))
            self.assertGreater(len(text), 20, (name, 'the touch instructions are still there'))


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheKitsIconsAreDrawnNotEmoji(unittest.TestCase):
    def test_pause_and_sound_are_line_icons_before_and_after_a_press(self):
        with opened(ship_game(), PHONE, touch=True) as page:
            before = page.evaluate(_CHIPS)
            for c in before:
                self.assertTrue(c['svg'], c)
                self.assertFalse(c['emoji'], c)
                self.assertEqual(c['text'].strip(), '', c)
            sound_on = page.evaluate("() => document.getElementById('mute').innerHTML")
            page.evaluate("() => document.getElementById('mute').click()")
            after = page.evaluate(_CHIPS)
            self.assertTrue(after[0]['svg'] and not after[0]['emoji'], after[0])
            self.assertNotEqual(page.evaluate("() => document.getElementById('mute').innerHTML"), sound_on, 'muted shows another icon')
            self.assertEqual(page.evaluate("() => document.getElementById('mute').getAttribute('aria-pressed')"), 'true')
        page_html = page_of(ship_game())
        self.assertNotRegex(page_html.split('<script>')[0], '[\U0001F300-\U0001FAFF\u23e9-\u23fa\u2600-\u26ff]', 'no emoji in the page the kit writes')


SEASON = ("Studio.game({ title: 'season', lang: 'en', texts: { start: 'Tap to fly to the next station.', win: 'won', lose: 'lost' }, controls: { pointer: 'tap' }, "
          "init: function (g) { g.state.s = g.load('season', { stage: 1, stars: 0 }); g.progress('Stage ' + g.state.s.stage + ', ' + g.state.s.stars + ' stars'); g.state.x = 50; g.track(g.state, ['x']); }, "
          "update: function (g, dt, input) { g.play = { x: 0, y: 0, w: g.W, h: g.H }; g.state.x += input.pointer.down ? 3 : 0; if (g.steps === 30) { g.state.s.stage += 1; g.state.s.stars += 5; g.save('season', g.state.s); } }, "
          "draw: function (g, c) { c.fillStyle = '#204060'; c.fillRect(0, 0, g.W, g.H); c.fillStyle = '#ffcc00'; c.fillRect(g.state.x, 200, 60, 60); } });")


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class SavedProgressIsOnTheStartScreenOnly(unittest.TestCase):
    def progress(self, page):
        return page.evaluate("() => { const e = document.getElementById('screen-progress'); return { shown: !e.hidden && !document.getElementById('screen').hidden && getComputedStyle(e).display !== 'none', text: e.textContent }; }")

    def test_a_first_visit_shows_no_progress_a_return_shows_it_and_a_play_never_does(self):
        with served(SEASON) as page:
            self.assertFalse(self.progress(page)['shown'], 'nothing saved yet: no "stage 0", no line at all')
            page.evaluate('() => window.__studio.start()')
            page.evaluate('() => window.__studio.freeze(true)')
            page.evaluate('() => window.__studio.run(40, [])')
            self.assertFalse(self.progress(page)['shown'])
            self.assertFalse(page.evaluate('() => window.__studio.stats().progress.shown'), 'never during a play')
            page.reload(wait_until='load')
            page.wait_for_function('() => window.__studio')
            got = self.progress(page)
            self.assertTrue(got['shown'], 'the player came back: the start screen says where they are')
            self.assertIn('Stage 2, 5 stars', got['text'])
            page.evaluate('() => window.__studio.start()')
            page.wait_for_timeout(300)
            self.assertFalse(self.progress(page)['shown'])
            self.assertFalse(page.evaluate('() => window.__studio.stats().progress.shown'))

    def test_a_game_that_shows_what_it_loaded_only_on_the_start_screen_passes_the_save_check(self):
        """The probe compares a start on the saved state with a start on a blank device; the start screen's progress line counts as showing it, so the prompt's way passes."""
        r = P.probe_html(page_of(SEASON, 'en'), passes=('computer',), bot=False)
        kinds = {f['kind'] for f in r['findings']}
        self.assertFalse(kinds & {'save_not_restored', 'save_never_loaded', 'save_init_failed'}, r['findings'])
        self.assertEqual(r['measures']['computer']['save']['round_trip'], 'proven', r['measures']['computer']['save'])


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class MetersAndGoalsBelongToTheHud(unittest.TestCase):
    def test_a_turbo_meter_is_a_ring_on_its_button_on_a_phone(self):
        with opened(ship_game(update="g.meter('action2', 0.4);"), PHONE, touch=True) as page:
            got = page.evaluate("""() => { const b = [...document.querySelectorAll('#touch .tb')].find(e => e.getAttribute('aria-label') === 'טורבו'), f = b && b.querySelector('svg.ring .fill');
              return { meter: b && b.getAttribute('data-meter'), dash: f && f.getAttribute('stroke-dasharray'), shown: !!f && f.getBoundingClientRect().width > 0 }; }""")
            self.assertEqual((got['meter'], got['dash'], got['shown']), ('0.40', '40.0 100', True), got)
            rows = page.evaluate('() => window.__studio.stats().hud.box.rows')
        with opened(ship_game(), PHONE, touch=True) as page:
            self.assertEqual(rows, page.evaluate('() => window.__studio.stats().hud.box.rows'), 'on a phone the meter is on the button, not one more row of the HUD')

    def rows(self, update, size, touch):
        with opened(ship_game(update=update), size, touch=touch) as page:
            st = page.evaluate('() => window.__studio.stats()')
            self.assertGreaterEqual(st['safe']['top'] * st['scale'] + 0.5, st['hud']['box']['y'] + st['hud']['box']['h'], 'g.safe.top covers every row')
            return st['hud']['box']['rows'], st

    def test_without_touch_the_meter_and_the_goal_are_each_a_labelled_bar_in_the_hud(self):
        """Each one alone adds its row to the HUD of the same game (a computer: the HUD line fits on one row)."""
        base, _ = self.rows('', DESKTOP, False)
        goal, st = self.rows("g.goal(0.3, 'תחנה');", DESKTOP, False)
        self.assertEqual((base, goal), (1, 2), 'the goal is a row of its own')
        self.assertEqual(st['goal'], {'v': 0.3, 'label': 'תחנה'})
        meter, st = self.rows("g.meter('action2', 0.4);", DESKTOP, False)
        self.assertEqual(meter, 2, 'the meter is a row of the HUD without touch')
        self.assertEqual(st['meters']['action2']['label'], 'טורבו', 'labelled with the button it belongs to')
        both, _ = self.rows("g.meter('action2', 0.4); g.goal(0.3, 'תחנה');", DESKTOP, False)
        self.assertEqual(both, 2, 'side by side when they fit')

    def test_a_new_play_starts_with_no_meter_from_the_last_one(self):
        code = ship_game(init='window.__g = g;')
        with opened(code, PHONE, touch=True) as page:
            page.evaluate("() => { window.__g.meter('action2', 0.5); window.__studio.freeze(true); window.__studio.run(1, []); }")
            ring = "() => { const b = document.querySelector('#touch .tb.act'); return [b.getAttribute('data-meter'), !!b.querySelector('svg.ring')]; }"
            self.assertEqual(page.evaluate(ring), ['0.50', True])
            page.evaluate('() => { window.__studio.start(); window.__studio.run(1, []); }')
            self.assertEqual(page.evaluate(ring), [None, False], 'the ring of the last play is gone')
            self.assertEqual(page.evaluate('() => window.__studio.stats().meters'), {})
        with opened(code, DESKTOP, touch=False) as page:
            page.evaluate("() => { window.__g.meter('action2', 0.5); window.__studio.freeze(true); window.__studio.run(1, []); }")
            self.assertEqual(page.evaluate('() => window.__studio.stats().hud.box.rows'), 2)
            page.evaluate('() => { window.__studio.start(); window.__studio.run(1, []); }')
            self.assertEqual(page.evaluate('() => window.__studio.stats().hud.box.rows'), 1, 'no meter row left from the last play')

    def test_the_goal_is_in_the_hud_on_a_phone_too(self):
        base, _ = self.rows('', PHONE, True)
        goal, st = self.rows("g.goal(0.6, 'תחנה');", PHONE, True)
        self.assertEqual(goal, base + 1, (base, goal))
        self.assertEqual(st['goal'], {'v': 0.6, 'label': 'תחנה'})


CONTROL_SETS = {
    'stick and turbo': "{ move: 'stick', buttons: [{ name: 'action2', label: 'T', aria: 'turbo' }] }",
    'stick alone': "{ move: 'stick' }",
    'left right and jump': "{ move: 'lr', buttons: [{ name: 'action', label: 'J', aria: 'jump' }] }",
    'dpad and action': "{ move: 'dpad', buttons: [{ name: 'action', label: 'A', aria: 'act' }] }",
}


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class TheGameKeepsClearOfTheControls(unittest.TestCase):
    def test_g_safe_bottom_covers_every_on_screen_control_as_the_page_lays_it_out(self):
        """Fault 7: what the game keeps above g.H - g.safe.bottom is never under a thumb. Measured against the real rectangles of the controls, not the kit's own numbers."""
        for name, controls in CONTROL_SETS.items():
            for size in (PHONE, PHONE_SIDEWAYS):
                with self.subTest(controls=name, size=size), opened(ship_game(controls=controls), size, touch=True) as page:
                    top = page.evaluate(_CONTROLS_TOP)
                    st = page.evaluate('() => window.__studio.stats()')
                    world = page.evaluate('() => window.__studio.world()')
                    line = world['voy'] + (st['H'] - st['safe']['bottom']) * st['scale']       # g.H - g.safe.bottom, in CSS px
                    self.assertIsNotNone(top)
                    self.assertLessEqual(line, top + 0.5, (name, size, 'a control starts above the line the game keeps clear', top, line, st['safe']))

    def test_a_game_laid_out_between_the_two_bands_passes_the_probe_with_no_finding_on_a_phone_both_ways(self):
        """The layout the prompt asks for (g.play from g.safe.top to g.H - g.safe.bottom) must pass: on a phone held sideways the HUD band and the controls band take a
        large part of 390 px, and the playing area's 45% is measured against the screen between them (a stick and turbo game read 44.5% of the whole screen)."""
        both = ('phone', 'phone_sideways')        # the d-pad is #832's cross: it fits an upright phone with its action button
        for name, passes in (('stick and turbo', both), ('left right and jump', both), ('dpad and action', both)):
            with self.subTest(controls=name):
                r = P.probe_html(page_of(ship_game(controls=CONTROL_SETS[name])), passes=passes, bot=False)
                self.assertEqual(r['findings'], [], (name, r['findings']))
                for where in passes:
                    self.assertGreaterEqual(r['measures'][where]['play']['share'], P.MIN_PLAY_AREA, (name, where, r['measures'][where]['play']))
                    self.assertGreaterEqual(r['measures'][where]['play']['whole'], P.MIN_SCREEN_SHARE, (name, where, r['measures'][where]['play']))

    def test_a_strip_and_an_area_under_30_percent_of_the_screen_are_refused_whatever_the_bands_take(self):
        """The other direction: the 45% of the usable screen is not the whole bar. A fifth-width strip is refused, and so is an area that is half of the usable screen but
        under 30% of the whole one (a d-pad held sideways: the two bands take about half of 390 px)."""
        strip = 'g.play = { x: 0, y: g.safe.top, w: g.W / 5, h: g.H - g.safe.top - g.safe.bottom };'
        r = P.probe_html(page_of(ship_game(play=strip)), passes=('phone', 'phone_sideways'), bot=False)
        self.assertEqual({f['where'] for f in r['findings'] if f['kind'] == 'play_area_small'}, {'phone', 'phone_sideways'}, r['findings'])
        half = 'g.play = { x: 0, y: g.safe.top, w: g.W * 0.5, h: g.H - g.safe.top - g.safe.bottom };'
        r = P.probe_html(page_of(ship_game(play=half, controls=CONTROL_SETS['dpad and action'])), passes=('phone_sideways',), bot=False)
        pm = r['measures']['phone_sideways']['play']
        self.assertGreaterEqual(pm['share'], P.MIN_PLAY_AREA, ('it passes the usable-area rule', pm))
        self.assertLess(pm['whole'], P.MIN_SCREEN_SHARE, ('and is under the absolute floor', pm))
        self.assertIn('play_area_small', {f['kind'] for f in r['findings']}, (pm, r['findings']))

    def test_the_probe_measures_the_kits_bands_not_the_g_safe_a_game_can_write(self):
        """A game that writes g.safe (g.safe.bottom = g.H, or a new g.safe object) changes what it reads, not what the probe measures: a playing area 35% of a computer's
        screen is still refused (the kit's bands leave about 86% of it usable)."""
        small = 'g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H * 0.35 };'
        for cheat in ('g.safe.bottom = g.H;', 'g.safe = { top: 0, bottom: g.H, left: 0, right: 0 };'):
            with self.subTest(cheat=cheat):
                r = P.probe_html(page_of(ship_game(play=cheat + ' ' + small)), passes=('computer',), bot=False)
                self.assertIn('play_area_small', {f['kind'] for f in r['findings']}, (cheat, r['measures']['computer'].get('play')))
        # g.onResize runs inside the kit's own layout: a game that writes g.safe there, and asks for a layout with a resize event, still changes only its own view
        resize = "g.onResize(function (g) { g.safe = { top: 0, bottom: g.H, left: 0, right: 0 }; });"
        again = "if (g.steps === 2) window.dispatchEvent(new Event('resize')); "
        r = P.probe_html(page_of(ship_game(init=resize, play=again + small)), passes=('computer',), bot=False)
        self.assertIn('play_area_small', {f['kind'] for f in r['findings']}, ('onResize', r['measures']['computer'].get('play')))
        self.assertGreater(r['measures']['computer']['play']['usable'], 0.6, r['measures']['computer']['play'])
        with opened(ship_game(play='g.safe.bottom = g.H;'), PHONE, touch=True) as page:
            st = page.evaluate('() => window.__studio.stats()')
            self.assertLess(st['bands']['bottom'], st['H'] * 0.5, ('the kit kept its own band', st['bands'], st['H']))
            self.assertGreater(st['bands']['bottom'], 0)

    def test_a_play_area_under_the_controls_is_warned_about_and_never_refused(self):
        full = 'g.play = { x: 0, y: 0, w: g.W, h: g.H };'
        r = P.probe_html(page_of(ship_game(play=full)), passes=('phone',), bot=False)
        warned = r['measures']['phone'].get('layout_warnings') or []
        self.assertTrue(any(w.startswith('play_under_controls') for w in warned), r['measures']['phone'])
        self.assertNotIn('play_under_controls', {f['kind'] for f in r['findings']}, 'a warning, not a finding')
        clear = P.probe_html(page_of(ship_game()), passes=('phone',), bot=False)
        self.assertFalse(clear['measures']['phone'].get('layout_warnings'), clear['measures']['phone'])


if __name__ == '__main__':
    unittest.main()
