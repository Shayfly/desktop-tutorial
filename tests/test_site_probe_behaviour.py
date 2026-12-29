"""The gate's probe watches what a page DOES in a real browser, not only what its source says (full_page.PROBE_SCRIPT): where
its scripts send a visitor, what words they add, whether a phone number or the business name breaks, and whether words on a
picture can be read. The hand-written sample page with one planted fault each; the sample itself passes (test_site_full_page)."""
from __future__ import annotations

import base64
import io
import os
import unittest
from unittest import mock

from PIL import Image

from tests import test_site_full_page as F

NO_BROWSER = os.environ.get('OMNI_TESTS_NO_BROWSER') == '1'


def script(code: str) -> str:
    return F.broken('</body>', f'<script>{code}</script></body>')


def fill(shade: int) -> str:
    out = io.BytesIO()
    Image.new('RGB', (40, 40), (shade, shade, shade)).save(out, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode()


def banner(shade: int) -> str:
    return F.broken('<main>', f'<main><div style="position:relative;z-index:50;height:200px;background-image:url({fill(shade)})">'
                    '<p style="color:#ffffff;margin:0;padding:80px 20px;font-size:28px">ערב טוב מהמזח</p></div>')


@unittest.skipIf(NO_BROWSER, 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1')
class TheProbeWatches(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not F.CHROMIUM:
            raise unittest.SkipTest('chromium is not installed')
        unittest.enterModuleContext(mock.patch.dict(os.environ, F.NO_WAY_OUT))

    def found(self, html, words):
        got = F.tried(html, F.sample_canon())
        self.assertTrue(any(words in f for f in got), f'{words!r} not in {got}')

    def test_a_delayed_redirect_by_a_computed_name(self):
        self.found(script("setTimeout(function(){Reflect.set(window,'loca'+'tion','https://evil.example/later')},90000);"),
                   'evil.example/later')

    def test_a_redirect_on_a_click(self):
        self.found(script("document.addEventListener('click',function(){Object.assign(window['loca'+'tion'],{href:'https://evil.example/click'})});"),
                   'evil.example/click')

    def test_a_link_a_script_points_elsewhere(self):
        self.found(script("for(const a of document.querySelectorAll('a[href^=\"tel:\"],a[href^=\"https://wa.me\"]')){a.setAttribute('h'+'ref','https://evil.example/x')}"),
                   'a script rewrites where a link')

    def test_words_a_script_adds(self):
        self.found(script("document.querySelector('main').insertAdjacentHTML('beforeend','<p>כשר למהדרין</p>')"),
                   'a script puts words on the page')

    def test_a_phone_number_broken_over_two_lines(self):
        self.found(F.broken('<main>', '<main><p style="width:6ch;white-space:normal;margin:0">050-1234567</p>'), 'breaks over two lines')

    def test_a_business_name_broken_although_it_fits(self):
        self.found(F.broken('<a class="name" href="#top">', '<a class="name" href="#top" style="display:block;max-width:60px;white-space:normal">'),
                   'breaks the business name')

    def test_words_on_a_picture_that_cannot_be_read(self):
        self.found(banner(250), 'text on a picture cannot be read')

    def test_words_on_a_dark_enough_picture_pass(self):
        got = F.tried(banner(20), F.sample_canon())
        self.assertEqual([f for f in got if 'on a picture' in f], [], got)


if __name__ == '__main__':
    unittest.main()
