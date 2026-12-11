"""The welcome and the menu, v2 (the owner, 2026-11-30, phone screenshots of 148aiv28.vercel.app).

What the owner objected to, and what each test holds:

1. Six example tiles and a stale paragraph ("games, video and music are not yet") on the welcome. The welcome is now the
   chat's own first message (an assistant bubble) and a few chips. The chips are NOT marketing text: the client offers only
   what GET /api/v28/me says the account may have (`output_types` = output_profile.executable_for, `page_types` = the
   website profile's). A game is offered only to an account the games rollout admits.
2. A header button "אפשרויות" that did nothing clear. It is gone; rename and archive moved into the menu.
3. A menu with no order, faint status labels and only a language setting. Now: new project, search, the projects, the
   links, then settings (language, text size, light or dark) and sign-out. Status pills are green, red or neutral with
   text of at least 4.5:1 against the pill (WCAG AA).

The behaviour is proved in a real browser by tests/welcome_on_signin_browser.cjs (W10 to W14). This file reads what a Python
run can read from the code the browser runs (app.js, app.css, index.html on disk) and runs the one server function that
decides the offer (`_me_outputs`, and /api/v28/me itself). It never imports a copy of the client.
"""
from __future__ import annotations

import os
import re
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
CSS = (ROOT / 'omni_prod' / 'assets' / 'app.css').read_text(encoding='utf-8')
HTML = (ROOT / 'omni_prod' / 'assets' / 'index.html').read_text(encoding='utf-8')

SIX_TILES = ('אתר לעסק שלי', 'קביעת תורים', 'הזמנה לאירוע', 'תיק עבודות', 'קטלוג מוצרים', 'דף למבצע')
STALE_HE = 'משחקים, וידאו ומוזיקה עוד לא'


def body(name: str) -> str:
    match = re.search(r'\n(?:async )?function ' + name + r'\(.*?\n}\n', APP, re.S)
    assert match, f'{name} is in app.js'
    return match.group(0)


def lang_block(lang: str) -> str:
    """The last `Object.assign(T.<lang>, {...});` of app.js: the table that wins."""
    start = APP.rindex(f'Object.assign(T.{lang}, {{')
    return APP[start:APP.index('\n});', start)]


def luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip('#')
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class TilesAndStaleParagraphAreGone(unittest.TestCase):
    def test_the_six_example_tiles_are_not_in_the_client_any_more(self):
        self.assertNotIn('workspaceExamples', APP)
        self.assertNotIn('workspaceExamples', CSS)
        # the six labels also name entries of the "templates" dialog (workspaceTemplateList), so the browser test
        # (W10) is what proves none of them is on the welcome; here the tile table and its renderer are gone
        self.assertNotIn("class: 'workspaceExamples'", body('renderChat'))

    def test_the_stale_paragraph_is_nowhere_in_any_language_or_page(self):
        for source, name in ((APP, 'app.js'), (HTML, 'index.html')):
            self.assertNotIn(STALE_HE, source, name)
            self.assertNotIn('data-i18n="scope"', source, name)
            self.assertNotIn('welcomeScope', source, name)
        self.assertNotIn("t('scope')", APP)
        self.assertEqual(len(re.findall(r'^\s*scope\s*:', APP, re.M)), 0, 'no scope sentence is kept in any table')
        self.assertNotIn('games, video and music are not available yet', APP)

    def test_the_plan_hint_stays_as_the_small_line_under_the_input(self):
        self.assertIn('class="hint composerHint" data-i18n="planHint"', HTML)
        self.assertIn('שום בנייה ושום חיוב לא מתחילים לפני שתאשרו סיכום ועלות.', APP)


class TheOfferIsWhatTheServerSays(unittest.TestCase):
    def test_every_chip_is_gated_on_the_servers_answer_and_a_game_on_the_game_output_alone(self):
        chips = body('welcomeChips')
        self.assertIn("if (!S.me || !Array.isArray(S.me.output_types)) return [];", chips)
        self.assertIn("business: () => outputs.has('website') && pages.has('business'),", chips)
        self.assertIn("landing: () => outputs.has('website') && pages.has('landing'),", chips)
        self.assertIn("game: () => outputs.has('game'),", chips)
        self.assertIn("app: () => outputs.has('web_app'),", chips)
        self.assertIn("t('welcomeChips').filter(c => open[c.id] && open[c.id]())", chips)

    def test_the_sentence_lists_exactly_the_chips_that_are_shown(self):
        bubble = body('welcomeBubble')
        self.assertIn("t('welcomeCan')(listOf(chips.map(c => c.label)))", bubble)
        self.assertIn('if (chips.length)', bubble)
        self.assertIn('const chips = welcomeChips();', body('renderChat'))

    def test_no_combination_is_offered_the_platform_has_no_such_output(self):
        # "לשלב ביניהם" (the owner's example sentence) is left out: output_profile has no combined output type
        from omni_prod.output_profile import PROFILES
        self.assertEqual(sorted(PROFILES), ['game', 'web_app', 'website'])
        for word in ('לשלב', 'combine them', 'الجمع'):
            self.assertNotIn(word, APP)

    def test_each_language_has_the_same_chips_and_arabic_has_no_game_chip_the_classifier_cannot_route(self):
        for lang, ids in (('he', ['business', 'landing', 'game', 'app']), ('en', ['business', 'landing', 'game', 'app']),
                          ('ar', ['business', 'landing', 'app'])):
            found = re.findall(r"\{ id: '(\w+)', label: '", lang_block(lang))
            self.assertEqual(found, ids, lang)

    def test_a_chips_prompt_is_classified_by_the_server_as_the_family_the_chip_offers(self):
        from omni_prod.intake.families import classify_family
        want = {'business': 'website', 'landing': 'website', 'game': 'game', 'app': 'web_app'}
        with mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all'}):
            for lang in ('he', 'en'):
                chips = re.findall(r"\{ id: '(\w+)', label: '[^']*', prompt: '([^']*)' \}", lang_block(lang))
                self.assertEqual(len(chips), 4, lang)
                for cid, prompt in chips:
                    self.assertEqual(classify_family(prompt), want[cid], f'{lang}/{cid}: {prompt}')

    def test_the_new_words_exist_in_every_language(self):
        for key in ('welcomeHello', 'welcomeCan', 'welcomeChipsLabel', 'welcomeChips', 'renameArchive', 'settingLanguage',
                    'settingTheme', 'themeOptions'):
            for lang in ('he', 'en', 'ar'):
                self.assertEqual(len(re.findall(r'\b' + key + r':', lang_block(lang))), 1, f'{lang}.{key}')
        for lang in ('he', 'en', 'ar'):
            self.assertRegex(lang_block(lang), r'themeOptions: \{ auto: [^}]*light: [^}]*dark: [^}]*\}')


class TheServerDecidesWhoMayHaveAGame(unittest.TestCase):
    def outputs(self, env, account):
        from omni_prod import investor_app
        base = {k: v for k, v in os.environ.items() if k != 'OMNI_OUTPUT_GAME'}
        base.update(env)
        with mock.patch.dict(os.environ, base, clear=True):
            return investor_app._me_outputs(account)

    def test_the_default_is_a_website_and_a_web_app_and_no_game(self):
        got = self.outputs({}, 'usr_someone')
        self.assertEqual(got['output_types'], ['web_app', 'website'])
        self.assertIn('landing', got['page_types'])
        self.assertIn('business', got['page_types'])

    def test_all_gives_every_account_the_game_and_owner_only_the_owner(self):
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        self.assertIn('game', self.outputs({'OMNI_OUTPUT_GAME': 'all'}, 'usr_someone')['output_types'])
        self.assertNotIn('game', self.outputs({'OMNI_OUTPUT_GAME': 'owner'}, 'usr_someone')['output_types'])
        self.assertIn('game', self.outputs({'OMNI_OUTPUT_GAME': 'owner'}, OWNER_ACCOUNT_ID)['output_types'])
        self.assertNotIn('game', self.outputs({'OMNI_OUTPUT_GAME': 'off'}, OWNER_ACCOUNT_ID)['output_types'])

    def test_a_mistyped_rollout_never_opens_the_game_and_never_breaks_sign_in(self):
        from omni_prod import investor_app
        investor_app._ME_ROLLOUT_LOGGED.clear()
        with self.assertLogs('omni_prod.investor_app', level='ERROR') as logs:
            got = self.outputs({'OMNI_OUTPUT_GAME': 'yes please'}, 'usr_someone')
            self.outputs({'OMNI_OUTPUT_GAME': 'yes please'}, 'usr_someone_else')
        self.assertEqual(got['output_types'], ['web_app', 'website'])
        self.assertEqual(len(logs.records), 1, 'the mistake is logged once, not on every /me call')
        self.assertIsNone(logs.records[0].exc_info, 'one line, not a traceback')

    def test_me_carries_the_offer_for_the_signed_in_account(self):
        from fastapi.testclient import TestClient
        from omni_prod import investor_app
        client = TestClient(investor_app.app)
        registered = client.post('/api/v28/auth/register',
                                 json={'email': f'offer-{uuid.uuid4().hex[:10]}@example.com', 'password': 'correct-horse-battery'})
        self.assertEqual(registered.status_code, 200, registered.text)
        auth = {'Authorization': 'Bearer ' + registered.json()['token']}
        with mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'off'}):
            me = client.get('/api/v28/me', headers=auth).json()
        self.assertEqual(me['output_types'], ['web_app', 'website'])
        with mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all'}):
            me = client.get('/api/v28/me', headers=auth).json()
        self.assertEqual(me['output_types'], ['game', 'web_app', 'website'])


class TheWelcomeIsTheChatsFirstMessage(unittest.TestCase):
    def test_it_is_an_assistant_bubble_and_the_input_is_the_main_thing(self):
        self.assertIn("class: 'bubble assistant welcomeBubble'", body('welcomeBubble'))
        self.assertIn("$('chatForm').classList.toggle('composerHero', welcome);", body('renderChat'))
        self.assertRegex(CSS, r'\.composer\.composerHero #chatInput\{min-height:5\.5rem;font-size:1\.1875rem')
        self.assertIn('id="chatExpand"', HTML)
        self.assertIn("form.classList.toggle('composerExpanded'", APP)
        self.assertIn("el.style.height = '100%'", APP)
        self.assertIn('form.setAttribute(\'aria-modal\', \'true\')', APP)
        self.assertIn("form.setAttribute('aria-label', t('writingDialog'))", APP)

    def test_the_name_goes_in_as_text_never_as_markup(self):
        self.assertNotIn('innerHTML', body('welcomeBubble'))


class TheHeaderHasNoVagueButton(unittest.TestCase):
    def test_the_options_button_is_not_in_the_header_and_rename_archive_is_in_the_menu(self):
        head = HTML[HTML.index('<header class="mobileWorkspaceHead">'):HTML.index('</header>', HTML.index('mobileWorkspaceHead'))]
        self.assertNotIn('projectMenuBtn', head)
        self.assertNotIn('data-i18n="manage"', HTML)
        side = HTML[HTML.index('<aside class="sidebar"'):HTML.index('</aside>')]
        self.assertIn('id="projectMenuBtn"', side)
        self.assertIn('data-i18n="renameArchive"', side)


class TheMenuHasAnOrderAndSettings(unittest.TestCase):
    def test_new_project_then_search_then_projects_then_links_then_settings_then_sign_out(self):
        side = HTML[HTML.index('<aside class="sidebar"'):HTML.index('</aside>')]
        order = [side.index(x) for x in ('id="newProjectTopBtn"', 'id="sbSearch"', 'id="sbProjects"', 'id="sbAll"',
                                         'id="sbSettings"', 'id="logoutBtn2"')]
        self.assertEqual(order, sorted(order), order)

    def test_the_disabled_rename_button_says_why_on_the_welcome(self):
        side = HTML[HTML.index('<aside class="sidebar"'):HTML.index('</aside>')]
        self.assertIn('aria-describedby="renameHint"', side)
        self.assertIn('id="renameHint"', side)
        self.assertIn("$('renameHint').hidden = Boolean(S.projectId);", body('renderProjects'))
        for lang in ('he', 'en', 'ar'):
            self.assertEqual(len(re.findall(r'\brenameNeedsProject:', lang_block(lang))), 1, lang)

    def test_the_text_size_row_is_labelled_once(self):
        size = body('applyTextSize')
        self.assertIn("$('textSizeBtn2').textContent = t('textSizes')[currentTextSize];", size)

    def test_opening_the_settings_pushes_the_menu_and_the_list_keeps_its_height(self):
        self.assertIn(".sidebar .sbScroll{flex:1 0 auto;min-height:16rem;overflow:visible;", CSS)
        self.assertIn(".sidebar .sbFoot:not(:has(#sbSettings[open])){position:sticky;bottom:0;", CSS)
        self.assertIn("$('sbSettings').scrollIntoView({ block: 'end' })", APP)

    def test_settings_hold_language_text_size_and_theme(self):
        side = HTML[HTML.index('<aside class="sidebar"'):HTML.index('</aside>')]
        settings = side[side.index('<details id="sbSettings">'):side.index('</details>', side.index('<details id="sbSettings">'))]
        for ident in ('id="langBtn2"', 'id="textSizeBtn2"', 'id="themePick"'):
            self.assertIn(ident, settings)
        self.assertNotIn('textSizeBtn2', side[:side.index('<details id="sbSettings">')])
        self.assertNotIn('id="logoutBtn2"', settings)          # sign-out is always visible, not hidden in a fold

    def test_no_profile_or_billing_link_is_invented(self):
        side = HTML[HTML.index('<aside class="sidebar"'):HTML.index('</aside>')]
        # 2026-12-04 (#605, migration 054): the profile form in the settings is real, not an invented link: it saves through
        # PUT /api/v28/me/profile and holds no link. Only that form is set aside; any other profile/billing word still fails.
        start = side.index('<form class="profileForm" id="profileForm"')
        form = side[start:side.index('</form>', start) + len('</form>')]
        self.assertNotIn('<a ', form)
        self.assertIn("api('/api/v28/me/profile', { method: 'PUT'", APP)
        side = side.replace(form, '')
        for word in ('profile', 'billing', 'checkout', 'pricing'):
            self.assertNotIn(word, side.lower())

    def test_the_theme_is_kept_on_the_device_inside_try_catch_and_an_unknown_value_raises(self):
        self.assertIn("const THEMES = ['auto', 'light', 'dark'];", APP)
        self.assertIn("try { localStorage.setItem('148ai_theme', currentTheme); } catch { /* see above */ }", body('chooseTheme'))
        self.assertIn("if (!THEMES.includes(value)) throw new Error(`unknown theme: ${value}`);", body('chooseTheme'))
        self.assertIn("document.documentElement.dataset.theme = currentTheme", body('applyTheme'))
        self.assertIn("$('themePick').addEventListener('change', e => chooseTheme(e.target.value));", APP)

    def test_the_css_pins_both_themes_over_the_device_setting(self):
        for theme in ('light', 'dark'):
            self.assertRegex(CSS, r':root\[data-theme="' + theme + r'"\]\{\s*--paper:')
        self.assertIn('color-scheme:dark}', CSS[CSS.index(':root[data-theme="dark"]'):])


class StatusPillsAreReadable(unittest.TestCase):
    PILL_ON_THE_RAIL = ('ready', 'failed', 'none')

    def pill(self, state):
        match = re.search(r'\.sbStatus\.is-' + state + r'[^{]*\{--pill-bg:(#[0-9a-fA-F]{6});--pill-fg:(#[0-9a-fA-F]{6})\}', CSS)
        self.assertIsNotNone(match, f'no pill colours for {state}')
        return match.group(1), match.group(2)

    def test_ready_is_green_failed_is_red_draft_is_neutral(self):
        for state, hue in (('ready', 'g'), ('failed', 'r'), ('none', 'n')):
            bg, fg = self.pill(state)
            r, g, b = (int(bg[i:i + 2], 16) for i in (1, 3, 5))
            if hue == 'g':
                self.assertTrue(g > r and g > b, f'{state} is not green: {bg}')
            elif hue == 'r':
                self.assertTrue(r > g and r > b, f'{state} is not red: {bg}')
            else:
                self.assertTrue(max(r, g, b) - min(r, g, b) <= 16, f'{state} is not neutral: {bg}')

    def test_every_pill_text_is_at_least_4_5_to_1_against_its_pill_and_the_default_too(self):
        default = re.search(r'--pill-bg:(#[0-9a-fA-F]{6});--pill-fg:(#[0-9a-fA-F]{6});background:var\(--pill-bg\)', CSS)
        self.assertIsNotNone(default)
        pairs = {'default': (default.group(1), default.group(2))}
        for state in ('ready', 'failed', 'building', 'none'):
            pairs[state] = self.pill(state)
        for name, (bg, fg) in pairs.items():
            self.assertGreaterEqual(contrast(fg, bg), 4.5, f'{name}: {fg} on {bg} is {contrast(fg, bg):.2f}:1')

    def test_the_headings_of_the_menu_are_white_and_bold_on_the_dark_rail(self):
        self.assertRegex(CSS, r'\.sidebar h3\{color:#fff;font-weight:700')
        rail = re.search(r'--v-rail:(#[0-9a-fA-F]{6})', CSS).group(1)
        self.assertGreaterEqual(contrast('#ffffff', rail), 7)

    def test_the_status_is_written_in_the_pill_and_a_long_name_ellipsizes(self):
        rows = body('showProjectRows')
        self.assertIn("h('span', { class: `sbStatus is-${status}` }, t('workspaceStates')[status])", rows)
        self.assertRegex(CSS, r'\.sbList \.ttl\{flex:1 1 auto;min-width:0;width:auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap')


class MessagesKeepTheirDirection(unittest.TestCase):
    """The owner, 2026-11-30 (phone): a Hebrew numbered list in a bubble had its numbers on the wrong side. Proved in a real
    browser by W15; here, the rules the browser run stands on."""

    def test_every_message_is_one_block_per_line_each_with_its_own_direction(self):
        self.assertIn('messageBody(m.content)', body('renderChat'))
        message = body('messageBody')
        self.assertIn("h('p', { class: 'msgLine msgItem', dir: 'auto' }", message)
        self.assertIn("h('p', { class: 'msgLine', dir: 'auto' }, withLtrRuns(line))", message)
        self.assertNotIn('innerHTML', message)
        self.assertIn(r'const NUMBERED_ITEM = /^\s*(\d{1,3}[.)])\s+(.*)$/;', APP)

    def test_phone_numbers_times_and_prices_are_left_to_right_runs_that_do_not_break(self):
        self.assertIn("h('bdi', { dir: 'ltr', class: 'ltrRun' }, m[0])", body('withLtrRuns'))
        self.assertIn('withLtrRuns(item[2])', body('messageBody'))
        self.assertIn('withLtrRuns(line)', body('messageBody'))
        self.assertIn('.bubble .ltrRun{white-space:nowrap;unicode-bidi:isolate}', CSS)

    def test_the_run_pattern_takes_the_owners_numbers_whole(self):
        # the same pattern, read from app.js and run by the Python regex engine (the syntax used is common to both)
        pattern = re.search(r'const LTR_RUN = /(.*)/g;', APP).group(1)
        rx = re.compile(pattern)
        for text in ('03-5551234', '052-1234567', '052-123-4567', '0521234567', '+972-52-123-4567', '16 ₪', '₪16', '$5', '12:00-23:00', '9:30'):
            self.assertEqual(rx.search(f'התקשרו {text} בכל יום').group(0), text, text)
        self.assertIsNone(rx.search('1. מה שם העסק'))              # the list number is not a phone number
        for rng in ('100-200 ₪', '100 - 200 ₪', '₪100-200', '16-18 $'):
            self.assertEqual(rx.search(f'המחיר בין {rng} לחודש').group(0), rng, rng)         # a range is one run, not two

    def test_the_run_pattern_is_bounded_so_a_long_digit_line_renders_in_linear_time(self):
        # review 2026-11-30: `\d[\d,.]*` made a 20000-digit message take a second (60000: six). Every number is bounded.
        pattern = re.search(r'const LTR_RUN = /(.*)/g;', APP).group(1)
        self.assertNotIn('*', pattern)
        self.assertNotIn('+', pattern.replace('\\+', ''))
        self.assertEqual(pattern.count('{0,15}'), 4)

    def test_the_css_gives_each_line_its_bidi_and_puts_the_number_at_the_start(self):
        self.assertIn('.bubble .msgLine{margin:0;white-space:pre-wrap;unicode-bidi:plaintext;text-align:start;', CSS)
        self.assertIn('.bubble .msgItem{display:grid;grid-template-columns:auto minmax(0,1fr);', CSS)
        self.assertIn('.bubble .msgNum{direction:ltr;unicode-bidi:isolate;', CSS)


if __name__ == '__main__':
    unittest.main()
