"""Five varied good pages pass the gate in round 0, ten bad ones do not (review of 63228cb1f, M4). The whole gate is run: the
words (page_findings) and the controls pressed and measured in a real browser (tried). The pages are variants of the
hand-written sample; no model, no network, no paid call."""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))

from test_site_full_page import CHROMIUM, FP, SAMPLE, broken, sample_canon, stored, tried  # noqa: E402

AT = '<div class="hero-shade"></div>'      # inside the hero; the blocks below are put at the end of <main>


def added(html: str) -> str:
    return broken('</main>', f'<section id="extra" style="background:#ffffff;color:#1a1a1a;padding:24px">{html}</section></main>')


GOOD = {
    'brand and dish names in Latin': added('<p>Tel Aviv Dock Kitchen</p><p>פילה Sea Bass טרי מהבוקר</p>'),
    'gray text that can be read': added('<p style="color:#767676">פתוחים גם בחגים, כדאי לשאול אותנו לפני שמגיעים</p>'),
    'disabled arrows and the chosen tab': added(
        '<button type="button" disabled>הקודם</button><button type="button" aria-disabled="true">הבא</button>'
        '<button type="button" aria-selected="true">צהריים</button><button type="button" aria-pressed="true">ערב</button>'),
    'a summary that opens': added('<details><summary>מה עוד כדאי לדעת</summary><p>יש מקום גם בפנים</p></details>'),
    'a picture with its caption': added('<figure><img src="assets/x.png" alt="המזח" width="2" height="2"><p>ככה נראה אצלנו בערב</p><figcaption>המזח בערב</figcaption></figure>'),
}
BAD_WORDS = {
    'an English section': (added('<h2>Our Services</h2><p>Welcome to our amazing place, we deliver excellence every day.</p>'),
                           'another language'),
    'an Arabic paragraph': (added('<p>نحن نرحب بكم في مطعمنا كل يوم من الصباح</p>'), 'another language'),
    'signed praise with no quotation marks': (added(
        '<figure><p>ישבנו מול הים ולא רצינו ללכת, האוכל היה נפלא</p><figcaption>רונית ש., אורחת קבועה</figcaption></figure>'),
        'signed words'),
    'praise signed with cite': (added('<figure><p>הדג הכי טוב שאכלנו בחיים, נחזור שוב ושוב</p><cite>משפחת לוי</cite></figure>'),
                                'signed words'),
}
BAD_SEEN = {
    'almost white on white': (added('<p style="color:#f4f4f4">הטקסט הזה כתוב באפור כמעט לבן על רקע לבן</p>'), 'cannot be read'),
    'pale gray on white': (added('<p style="color:#b4b4b4">שעות הפתיחה משתנות בחגים ובמועדים</p>'), 'cannot be read'),
    'a button that only names a hidden panel': (added(
        '<button type="button" aria-controls="deadpanel">מנות נוספות</button><div id="deadpanel" style="visibility:hidden">x</div>'),
        'dead button'),
    'a div that says it is a button': (added('<div role="button" tabindex="0">תפריט הקינוחים</div>'), 'dead button'),
    'a second button of one drawer that does nothing': (added(
        '<button type="button" class="unwired" aria-controls="reserve" aria-expanded="false">לשמור מקום</button>').replace(
        "querySelectorAll('button[aria-controls]')", "querySelectorAll('button[aria-controls]:not(.unwired)')"), 'does not open'),
    'a heading wider than the phone': (added('<h2 style="white-space:nowrap;font-size:90px">דגים ישר מהסירה אל השולחן שלכם</h2>'),
                                       'cut by the edge'),
}


def words(html: str) -> list[str]:
    canon = sample_canon()
    return FP.page_findings(stored(html, canon), canon)


class TheWords(unittest.TestCase):
    def test_bad_words_are_refused(self):
        for name, (html, said) in BAD_WORDS.items():
            with self.subTest(name):
                self.assertTrue(any(said in f for f in words(html)), words(html))

    def test_good_pages_hold_no_such_finding(self):
        for name, html in GOOD.items():
            with self.subTest(name):
                self.assertEqual([f for f in words(html) if 'another language' in f or 'signed words' in f], [])


@unittest.skipUnless(CHROMIUM, 'chromium is not installed')
class TheBrowser(unittest.TestCase):
    def test_five_good_pages_pass_in_round_0(self):
        self.assertEqual(len(GOOD), 5)
        for name, html in GOOD.items():
            with self.subTest(name):
                self.assertEqual(words(html) + tried(html, sample_canon()), [])

    def refused(self, name):
        html, said = BAD_SEEN[name]
        self.assertEqual(len(BAD_WORDS) + len(BAD_SEEN), 10)
        found = tried(html, sample_canon())
        self.assertTrue(any(said in f for f in found), found)

    def test_text_almost_the_colour_of_its_background_is_refused(self):
        self.refused('almost white on white')

    def test_pale_text_under_three_to_one_is_refused(self):
        self.refused('pale gray on white')

    def test_a_button_whose_panel_never_appears_is_refused(self):
        self.refused('a button that only names a hidden panel')

    def test_an_element_that_says_button_and_does_nothing_is_refused(self):
        self.refused('a div that says it is a button')

    def test_a_second_button_that_does_not_open_its_drawer_is_refused(self):
        self.refused('a second button of one drawer that does nothing')

    def test_a_heading_wider_than_the_phone_is_refused(self):
        self.refused('a heading wider than the phone')

    def test_controls_that_rightly_do_nothing_are_not_dead(self):
        self.assertEqual(tried(GOOD['disabled arrows and the chosen tab'], sample_canon()), [])

if __name__ == '__main__':
    unittest.main()
