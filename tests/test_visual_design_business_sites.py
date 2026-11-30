"""skill.visual_design tells the legacy generator how to design a BUSINESS or CONTENT site, not only an app (the owner,
2026-11-30, "world-class business sites"). The diagnosis: the legacy path wrote sites with no nav menu, empty cards, a
card per menu item and a floating button over the content, because the only layout guidance was an app's ("a header bar",
"each list inside a card").

Real path: the text the generator and the repairer actually receive (skills_runtime.guidance_for), split at its two
labelled parts. Each of the eight requirements has its own test, so a removed clause names itself."""
import re
import unittest

from omni_prod import skills_runtime as SR

APP = 'FOR AN APP OR DASHBOARD'
SITE = 'FOR A BUSINESS OR CONTENT SITE'


def parts(role: str) -> dict:
    text = SR.guidance_for(role)
    start = text.index('Visual design.')
    block = text[start:text.index('do not flip.', start) + len('do not flip.')]     # this skill's own text only
    i, j = block.index(APP), block.index(SITE)
    return {'common': block[:i], 'app': block[i:j], 'site': block[j:], 'all': block}


class TheTwoKindsAreSeparate(unittest.TestCase):
    def test_the_generator_and_the_repairer_both_get_both_parts(self):
        for role in ('generator', 'repair'):
            with self.subTest(role):
                p = parts(role)
                self.assertTrue(p['app'].startswith(APP) and p['site'].startswith(SITE))

    def test_the_app_guidance_is_kept(self):
        app = parts('generator')['app']
        self.assertIn('a header bar with the product name', app)
        self.assertIn('each form and list inside a card', app)
        self.assertIn('Tables: full width', parts('generator')['all'])

    def test_the_site_part_says_the_app_layout_does_not_apply(self):
        self.assertRegex(parts('generator')['site'], r'app layout above .*does NOT apply')

    def test_the_model_is_told_to_decide_which_kind_it_builds(self):
        self.assertRegex(parts('generator')['common'], r'APP or DASHBOARD.*BUSINESS or CONTENT SITE')


class TheBusinessSiteRequirements(unittest.TestCase):
    def site(self) -> str:
        return parts('generator')['site']

    def test_1_a_sticky_header_nav_of_3_to_6_anchors_and_a_hamburger_with_aria_expanded(self):
        s = self.site()
        self.assertIn('sticky header (position: sticky; top: 0)', s)
        self.assertIn('3 to 6 anchor links', s)
        self.assertRegex(s, r'hamburger.*aria-expanded')

    def test_2_a_type_scale_with_h1_over_h2_of_1_4_h1_32px_and_no_italic_wordmark(self):
        s = self.site()
        self.assertIn('ratio of at least 1.4', s)
        self.assertIn('at least 32px on a phone', s)
        self.assertIn('never italic', s)

    def test_3_menu_and_price_items_are_compact_rows_never_a_card_each(self):
        s = self.site()
        self.assertIn('COMPACT ROWS', s)
        self.assertIn('never one big card per item', s)
        self.assertIn('empty card', s)

    def test_4_one_filled_primary_cta_and_an_outline_secondary(self):
        s = self.site()
        self.assertIn('exactly one filled primary CTA', s)
        self.assertIn('secondary CTA is an outline button', s)

    def test_5_a_floating_button_never_covers_content(self):
        s = self.site()
        self.assertIn('floating button', s)
        self.assertIn('never covers text, prices, forms or the footer', s)

    def test_6_section_rhythm_never_three_equal_backgrounds_in_a_row(self):
        self.assertIn('never three consecutive sections with the same background', self.site())

    def test_7_a_full_footer_with_nav_address_contact_and_copyright(self):
        s = self.site()
        for word in ('repeat of the nav links', 'the address', 'tel:', 'mailto:', 'copyright line'):
            self.assertIn(word, s)

    def test_8_latin_handles_and_emails_are_in_bdi_ltr(self):
        s = self.site()
        self.assertIn('<bdi dir="ltr">', s)
        self.assertRegex(s, r'@instagram handle, an e-mail address')

    def test_the_review_checklist_carries_the_same_requirements(self):
        checks = ' '.join(c for e in SR.checklist_for_review() if e['skill'] == 'skill.visual_design'
                          for c in e['checks'])
        for word in ('sticky header nav', 'aria-expanded', 'h1:h2', 'compact rows',
                     'one filled CTA', 'no three equal-background', 'full footer', '<bdi dir="ltr">'):
            self.assertIn(word, checks)


if __name__ == '__main__':
    unittest.main()
