"""The photo card and the logo card in the chat (the owner, 2026-11-30): what can be checked without a browser, and the browser
test's place in CI. tests/logo_photos_browser.cjs is the behaviour proof in real Chromium on the real app; this file keeps the
static facts it relies on: the three languages, the native controls (fieldset, legend, radio inputs, buttons that never submit),
no inline style (the app's CSP refuses it), the cards' bounds, the CSP's one new host for images only, the CI lines."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
CSS = (ROOT / 'omni_prod' / 'assets' / 'app.css').read_text(encoding='utf-8')
CI = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
SECURITY = (ROOT / 'omni_prod' / 'web_security.py').read_text(encoding='utf-8')
KEYS = ('pkPhotosTitle', 'pkPhotosIntro', 'pkSearchLabel', 'pkSearchBtn', 'pkSearchAgain', 'pkSearching', 'pkNone', 'pkPhotoLegend',
        'pkPhotoUse', 'pkPhotoSkip', 'pkPhotoChosen', 'pkPhotoGenerate', 'pkPhotoChange', 'pkLogoTitle', 'pkLogoIntro',
        'pkLogoOffer', 'pkLogoDecline', 'pkLogoMaking', 'pkLogoMakingOne', 'pkLogoFinishing', 'pkLogoLoading', 'pkLogoLegend',
        'pkLogoUse', 'pkLogoChangeLabel', 'pkLogoChangeBtn', 'pkLogoChangeEmpty', 'pkLogoNoMore', 'pkLogoLeft', 'pkLogoChosen',
        'pkLogoReconfirm', 'pkLogoAnother', 'pkLogoKeep', 'pkLogoDeclined', 'pkLogoReopen', 'pkLogoChosenAlt', 'pkDir_minimal',
        'pkDir_illustrated', 'pkDir_classic', 'pkOptionAlt')


def block(name: str) -> str:
    """The source of one top-level function of app.js."""
    for head in (f'function {name}(', f'async function {name}('):
        if head in APP:
            start = APP.index(head)
            return APP[start:APP.index('\n}\n', start) + 3]
    raise AssertionError(f'no function {name} in app.js')


def strings(lang: str) -> str:
    start = APP.index(f'Object.assign(T.{lang}, {{\n  pkPhotosTitle')
    return APP[start:APP.index('\n});', start)]


class TheWordsAreInThreeLanguages(unittest.TestCase):
    def test_every_key_is_in_hebrew_english_and_arabic(self):
        for lang in ('he', 'en', 'ar'):
            text = strings(lang)
            for key in KEYS:
                self.assertRegex(text, rf'\b{key}:', f'{key} is missing in {lang}')

    def test_the_hebrew_and_arabic_words_are_not_english(self):
        he, ar = strings('he'), strings('ar')
        for key in ('pkLogoTitle', 'pkPhotoUse', 'pkLogoOffer'):
            self.assertRegex(re.search(rf'{key}: ([^\n]+)', he).group(1), r'[֐-׿]')
            self.assertRegex(re.search(rf'{key}: ([^\n]+)', ar).group(1), r'[؀-ۿ]')

    def test_the_hebrew_never_says_a_platform_word(self):
        # the owner's dictionary (omni_prod/customer_words.py): the customer never hears these
        for word in ('קרדיט', 'API', 'SVG', 'vtracer', 'Replicate', 'flux', 'ledger', 'ספק'):
            self.assertNotIn(word, strings('he'))


class TheControlsAreNative(unittest.TestCase):
    def test_a_choice_is_a_fieldset_with_a_legend_of_radio_inputs(self):
        for name in ('photoSlot', 'logoCard'):
            src = block(name)
            self.assertIn("h('fieldset'", src)
            self.assertIn("h('legend'", src)
            self.assertIn("type: 'radio'", src)

    def test_every_button_of_the_cards_is_type_button_so_it_never_submits_the_composer(self):
        src = block('photoSlot') + block('logoCard') + block('photoCard')
        for tag in re.findall(r"h\('button', \{([^}]*)\}", src):
            self.assertIn("type: 'button'", tag, tag[:80])

    def test_a_choice_button_starts_disabled_until_something_is_chosen(self):
        self.assertIn("disabled: st.selected && !st.busy ? null : true", block('photoSlot'))
        self.assertIn("disabled: st.selected && !st.busy ? null : true", block('logoCard'))

    def test_no_inline_style_attribute_the_apps_policy_refuses_it(self):
        src = block('photoSlot') + block('logoCard') + block('photoCard')
        self.assertNotRegex(src, r"\bstyle:|setAttribute\('style'|\.style\.")
        for tag in ("'img'", "'figure'"):
            self.assertNotIn(f"h({tag}, {{ style", src)

    def test_a_photo_credit_is_always_English_with_both_links_and_rel_noopener(self):
        src = APP[APP.index('const creditLine'):APP.index('/* -- photos -- */')]
        self.assertIn("lang: 'en', dir: 'ltr'", src)
        self.assertEqual(src.count("rel: 'noopener noreferrer'"), 2)
        self.assertEqual(src.count("tabindex: inGrid ? '-1' : null"), 2)          # nine photos must not put 18 stops before the button
        self.assertIn('utm_source=148ai&utm_medium=referral', src)

    def test_the_images_say_what_they_are(self):
        self.assertIn("alt: t('pkOptionAlt')(", block('logoCard'))
        self.assertIn("alt: c.alt || `${c.photographer}`", block('photoSlot'))
        self.assertIn('alt: `${t(\'pkLogoChosenAlt\')}: ${lg.name', block('logoCard'))


class TheCardsAreBounded(unittest.TestCase):
    def test_nothing_is_asked_for_by_looking_at_a_card(self):
        # the only calls of the two cards are on a button, on a keypress of the search box, or the one read of the stored options
        src = block('photoSlot') + block('photoSearch') + block('logoCard') + block('logoLoad')
        self.assertEqual(len(re.findall(r"api\(", src)), 2)                     # the search, and the read of the stored options
        # the read runs once per state of the card: after a failure it is not asked again on the next render (2026-12-20: it
        # was, a request every few milliseconds); only "try again" asks once more
        self.assertIn('if (!st.grid && !st.loading && !failed) logoLoad();', src)
        self.assertIn("st.failedFor = S.disc && S.disc.logo ? logoLoadKey(S.disc.logo) : '';", block('logoLoad'))
        self.assertNotIn('if (!st.grid && !st.loading) logoLoad();', src)
        self.assertIn("st.grid = out; st.svg = out.logo_svg || st.svg;\n    st.msg = '';", block('logoLoad'))   # no stale failure line
        self.assertIn('if (st.loading || st.grid) return;', block('logoLoad'))

    def test_a_second_tap_while_a_call_runs_is_ignored(self):
        self.assertIn('if (st.busy) return;', block('pickCall'))
        self.assertIn('if (st.busy) return;', block('photoSearch'))

    def test_a_logo_is_not_offered_where_it_cannot_be_made(self):
        self.assertIn("if (lg.state === 'available' && !lg.configured) return null;", block('logoCard'))
        self.assertIn('if (!configured) return null;', block('photoSlot'))

    def test_the_cards_show_only_while_no_build_runs_and_a_project_is_open(self):
        chat = block('renderChat')
        self.assertIn('S.projectId && S.disc && !(S.build && !isTerminal(S.build.status))', chat)
        self.assertIn('[photoCard(), logoCard()]', chat)

    def test_the_cards_are_forgotten_with_the_project(self):
        self.assertIn('S.pick = null; S.disc = null;', APP)

    def test_a_stale_tab_reads_the_brief_again(self):
        self.assertIn('e.status === 409) restoreConversation()', block('pickCall'))

    def test_the_customers_place_is_found_again_after_the_card_is_rebuilt(self):
        chat = block('renderChat')
        self.assertIn('const pickKey = pickFocusKey();', chat)
        self.assertIn('pickRestoreFocus(box, pickKey);', chat)


class TheLayoutIsForAPhone(unittest.TestCase):
    def test_three_columns_of_photos_two_under_360_and_one_logo_under_the_other_on_a_phone(self):
        self.assertIn('.photoGrid{grid-template-columns:repeat(3,minmax(0,1fr))}', CSS)
        self.assertIn('@media(max-width:359px){.photoGrid{grid-template-columns:repeat(2,minmax(0,1fr))}}', CSS)
        self.assertIn('@media(max-width:559px){.logoGrid{grid-template-columns:minmax(0,1fr)}}', CSS)

    def test_a_control_is_44_pixels_and_the_focus_ring_is_drawn(self):
        self.assertIn('.pickCard button{min-height:44px}', CSS)
        self.assertIn('.pickOpt:has(input:focus-visible){outline:3px solid var(--signal);outline-offset:2px}', CSS)
        self.assertIn('.pickOpt:has(input:checked)', CSS)

    def test_the_card_logic_is_direction_neutral(self):
        # logical properties only: the same CSS reads right-to-left in Hebrew and Arabic
        block_css = CSS[CSS.index('photos and logo chosen in the chat'):]
        self.assertNotRegex(block_css, r'(?<![-\w])(?:margin|padding)-(?:left|right)\b|(?<![-\w])(?:left|right):')


class TheSecurityPolicy(unittest.TestCase):
    def test_images_unsplash_com_is_allowed_for_images_and_for_nothing_else(self):
        self.assertIn("img-src 'self' blob: data: https://images.unsplash.com;", SECURITY)
        csp = SECURITY[SECURITY.index('csp = ('):SECURITY.index('if frame:')].replace('"', '')
        for directive in csp.split(';'):
            if 'img-src' not in directive:
                self.assertNotIn('unsplash', directive)


class TheBrowserTestIsInCi(unittest.TestCase):
    def test_the_browser_job_parse_checks_and_runs_it(self):
        self.assertIn('node --check tests/logo_photos_browser.cjs', CI)
        self.assertIn('run: node tests/logo_photos_browser.cjs', CI)

    def test_the_browser_test_serves_the_real_app_not_a_copy(self):
        server = (ROOT / 'tests' / 'logo_photos_server.py').read_text(encoding='utf-8')
        self.assertIn('from omni_prod import investor_app as app', server)
        self.assertIn('TestClient(app.app', server)
        browser = (ROOT / 'tests' / 'logo_photos_browser.cjs').read_text(encoding='utf-8')
        self.assertIn("spawn('python3', [path.join(__dirname, 'logo_photos_server.py')]", browser)


if __name__ == '__main__':
    unittest.main()
