"""The logo or icon is a slot of the section library's header, not a reason to leave the route (the owner, 2026-11-30:
"world-class business sites"; production builds with reason uploaded_logo x2 and icon_image x2 in the last 30 went to
the legacy generator, which writes raw HTML with no gates).

Real path: the fact sheet, site_content.decide, the real render, every worker gate, the G-APPLE check, and the real
LogoExecutor reference check on the page after the real logo transform. The brief is the owner's law-firm brief
(a production row read read-only, tests/fixtures/site_content_bld_b0eb47a5.json)."""
import os
import re
import sys
import unittest
from unittest import mock

from omni_prod import site_content as SC
from omni_prod import uploaded_assets as UA
from omni_prod.g_apple import static
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import render as R
from omni_prod.skill_units.gate import WORKER_GATES
from omni_prod.skill_units.gate import check as gate_check

sys.path.insert(0, os.path.dirname(__file__))
import test_site_content_render as T  # noqa: E402

PROMPT = T.PROMPT
OWNER = {'user_id': 'usr_owner_test'}
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00'
       b'\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82')
import hashlib  # noqa: E402
DIGEST = hashlib.sha256(PNG).hexdigest()
LOGO_LINE = f'Uploaded logo attachment: att_{"a" * 32}; sha256={DIGEST}.'
ICON_SLOT = [{'place': 'icon', 'source': 'generated', 'index': 1, 'marker': '148ai-asset://image/1',
              'alt': 'סמל המשרד', 'sha256': 'x', 'bytes': 10, 'why': 'a generated icon belongs in the header'}]


def with_request(text: str) -> str:
    end = PROMPT.index('--- Approved project brief')
    return PROMPT[:end] + text + '\n' + PROMPT[end:]


def page(prompt, **sheet_kw):
    with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
        r = SC.decide(prompt, OWNER, year='2026')
    assert r.route == 'section_library', r.reason
    sheet = Fx.fact_sheet(prompt, **sheet_kw)
    html, _ = R.render(T.FIXTURE['scripted_content'], sheet, r.contract, expect_fp=r.contract['fingerprint'],
                       direction='formal', year='2026', outline_titles=T.TITLES, order=T.ORDER, windows=())
    return sheet, html, r


def header_of(html: str) -> str:
    return re.search(r'<header class="site-header.*?</header>', html, re.S).group(0)


class TheLogoOrIconKeepsTheBuildOnTheLibraryRoute(unittest.TestCase):
    def test_an_uploaded_logo_a_logo_request_and_a_generated_icon_take_the_route(self):
        for name, prompt in {'uploaded_logo': PROMPT + '\n' + LOGO_LINE,
                             'logo_words': with_request('אני רוצה גם לוגו למשרד.'),
                             'icon_words': with_request('אני רוצה אייקון למשרד.')}.items():
            with self.subTest(name), mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
                route = SC.decide(prompt, OWNER, year='2026')
                self.assertEqual((route.route, route.reason), ('section_library', 'all preconditions hold'))

    def test_the_uploaded_logo_is_the_headers_first_element_decorative_beside_the_name(self):
        sheet, html, _ = page(PROMPT + '\n' + LOGO_LINE)
        head = header_of(html)
        self.assertRegex(head, r'<a class="brand brand--logo" href="#top"><img class="brand-logo" '
                               r'src="148ai-asset://logo" alt="" aria-hidden="true" loading="eager" decoding="async">')
        self.assertIn('<b>כהן ושות׳</b>', head)

    def test_a_generated_icon_from_the_asset_plan_is_the_same_slot(self):
        _, html, _ = page(with_request('אני רוצה לוגו למשרד.'), asset_plan=ICON_SLOT,
                          images=[mock.Mock(marker='148ai-asset://image/1', width=256, height=256)])
        self.assertIn('<img class="brand-logo" src="148ai-asset://image/1" alt="סמל המשרד" width="256" '
                      'height="256" loading="eager"', header_of(html))

    def test_the_uploaded_logo_wins_over_a_generated_icon(self):
        sheet = Fx.fact_sheet(PROMPT + '\n' + LOGO_LINE, asset_plan=ICON_SLOT)
        self.assertEqual(sheet.images['icon']['src'], UA.MARKER)

    def test_without_a_logo_the_header_is_what_it_was(self):
        _, html, _ = page(PROMPT)
        self.assertNotIn('brand--logo', html)
        self.assertNotIn('brand-logo', html)
        self.assertRegex(header_of(html), r'<a class="brand" href="#top"><b>')

    def test_the_page_with_a_logo_passes_every_gate_that_judges_a_page(self):
        for prompt in (PROMPT + '\n' + LOGO_LINE,):
            sheet, html, r = page(prompt)
            failed = {g: gate_check(g, {R.PAGE: html}) for g in WORKER_GATES}
            self.assertEqual({g: v['failures'] for g, v in failed.items() if v['status'] != 'pass'}, {})
            self.assertEqual(static.check(html, r.contract), [])

    def test_the_real_logo_check_accepts_the_page_after_the_real_transform(self):
        _, html, _ = page(PROMPT + '\n' + LOGO_LINE)
        transform = UA.logo_transform(PNG, 'image/png', DIGEST)
        repository = transform({R.PAGE: html})
        checker = UA.LogoExecutor(mock.Mock(), transform.uri)
        self.assertTrue(checker._image_reference(R.PAGE, repository[R.PAGE]))
        self.assertNotIn(UA.MARKER, repository[R.PAGE])
        self.assertIn(transform.uri, header_of(repository[R.PAGE]))

    def test_the_stylesheet_lays_the_logo_beside_the_name(self):
        css = open(os.path.join(os.path.dirname(SC.__file__), '..', 'section_library', 'library.css'),
                   encoding='utf-8').read()
        self.assertRegex(css, r'\.brand--logo \{[^}]*flex-direction: row')
        self.assertRegex(css, r'\.brand-logo \{[^}]*height: 2\.5rem')


if __name__ == '__main__':
    unittest.main()
