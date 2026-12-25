"""A visitor's first click on a menu link lands on its section (2026-12-25, found while reviewing the restaurant page: with the motion scripts on,
the first click before any scroll moved the page 2 px and stopped, on every account's content-route site). vendor/motion.js armed the reveal on
the first scroll event and called ScrollTrigger.refresh() at once, which cancelled the smooth scroll in progress; it now refreshes when the scroll
has ended (scrollend, or 200 ms of quiet where the browser has no scrollend: Safari before 26.2).

The library's own page with motion, served as a site (index.html beside its vendored files, opened by file URL), in a real Chromium at 390 and
1280 px: the first action is a menu link; an address with a hash on load; the back button after a link; and the same first click with scrollend
taken away (the fallback). Runs in browser-python's visual-motion job, which fails on any skip. Mutations: tests/negative_controls/visual_motion.json
(NC35-NC37)."""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from omni_prod.section_library import open_resources as OR
from tests.test_open_resources import render_page

TARGET = 'contact'
WHERE = """(id) => { const s = document.getElementById(id).getBoundingClientRect(), h = document.querySelector('.site-header').getBoundingClientRect();
  return {y: scrollY, top: s.top, header: h.bottom, vh: innerHeight, opacity: +getComputedStyle(document.getElementById(id)).opacity}; }"""


def site(tmp: str) -> str:
    html, _contract, _skipped = render_page(motion='scroll')
    assert 'assets/motion.js' in html and f'href="#{TARGET}"' in html
    root = Path(tmp)
    for path, text in {'public/index.html': html, **OR.site_files(html)}.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding='utf-8')
    return (root / 'public' / 'index.html').as_uri()


def chromium():
    if os.environ.get('OMNI_TESTS_NO_BROWSER') == '1':
        return None
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    path = os.environ.get('OMNI_CHROMIUM') or ('/opt/pw-browsers/chromium' if os.path.exists('/opt/pw-browsers/chromium') else None)
    return sync_playwright, path


NO_SCROLLEND = """delete Window.prototype.onscrollend; delete window.onscrollend;
  if ('onscrollend' in window) throw new Error('scrollend is still there');"""


@unittest.skipIf(chromium() is None, 'NOT_RUN: no Python Playwright or OMNI_TESTS_NO_BROWSER=1 (the visual-motion job runs it and fails on a skip)')
class TheFirstClick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sync_playwright, path = chromium()
        cls._tmp = tempfile.TemporaryDirectory()
        cls.url = site(cls._tmp.name)
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch(**({'executable_path': path} if path else {}))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls._pw.stop()
        cls._tmp.cleanup()

    def page(self, width, height, *, scrollend=True):
        ctx = self.browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='no-preference')
        self.addCleanup(ctx.close)
        if not scrollend:
            ctx.add_init_script(NO_SCROLLEND)
        return ctx.new_page()

    def settle(self, page):
        """The smooth scroll ends: two reads 150 ms apart agree (at most 6 s)."""
        last = None
        for _ in range(40):
            page.wait_for_timeout(150)
            now = page.evaluate(WHERE, TARGET)
            if last is not None and abs(now['y'] - last['y']) < 0.5:
                return now
            last = now
        return last

    def click_menu_link(self, page, width):
        if width < 900:
            page.locator('details.menu > summary').click()
            page.wait_for_timeout(400)
            page.locator(f'#site-menu a[href="#{TARGET}"]').click()
        else:
            page.locator(f'.site-header .nav a[href="#{TARGET}"]').click()

    @staticmethod
    def spy(page):
        """Record each ScrollTrigger.refresh() call and the scroll position at that moment (the page has loaded: the plugin is there)."""
        page.evaluate("""() => { const S = window.ScrollTrigger, real = S.refresh.bind(S); window.__refreshes = [];
          S.refresh = function () { window.__refreshes.push(scrollY); return real.apply(null, arguments); }; }""")

    def refreshed_when_still(self, page, m):
        calls = page.evaluate('window.__refreshes')
        self.assertTrue(calls, 'the refresh after the first scroll never ran')
        self.assertLess(abs(calls[0] - m['y']), 2, (calls, m))                               # it ran where the scroll ended, not on its way

    def landed(self, m, width):
        self.assertGreater(m['y'], 300, (width, m))                                         # it moved, not 2 px
        self.assertGreaterEqual(m['top'], m['header'] - 1, (width, m))                     # the section is below the header
        self.assertLess(m['top'], m['vh'] / 2, (width, m))                                   # and at the top of the screen

    def test_the_first_action_is_a_menu_link_and_the_page_lands_on_its_section(self):
        for width, height in ((390, 844), (1280, 800)):
            with self.subTest(width=width):
                page = self.page(width, height)
                page.goto(self.url, wait_until='load')
                self.assertEqual(page.evaluate('scrollY'), 0)
                self.spy(page)
                self.click_menu_link(page, width)
                m = self.settle(page)
                self.landed(m, width)
                page.wait_for_timeout(400)
                self.refreshed_when_still(page, m)
                page.wait_for_timeout(1200)                                                    # the reveal plays once the scroll has ended
                self.assertEqual(page.evaluate(WHERE, TARGET)['opacity'], 1)

    def test_without_scrollend_the_quiet_time_keeps_the_first_click(self):
        # Safari before 26.2 has no scrollend: the refresh waits for 200 ms without a scroll event
        for width, height in ((390, 844), (1280, 800)):
            with self.subTest(width=width):
                page = self.page(width, height, scrollend=False)
                page.goto(self.url, wait_until='load')
                self.assertFalse(page.evaluate("'onscrollend' in window"))
                self.spy(page)
                self.click_menu_link(page, width)
                m = self.settle(page)
                self.landed(m, width)
                page.wait_for_timeout(400)
                self.refreshed_when_still(page, m)
                page.wait_for_timeout(1200)
                self.assertEqual(page.evaluate(WHERE, TARGET)['opacity'], 1)

    def test_an_address_with_a_hash_opens_at_its_section_and_stays(self):
        for width, height in ((390, 844), (1280, 800)):
            with self.subTest(width=width):
                page = self.page(width, height)
                page.goto(f'{self.url}#{TARGET}', wait_until='load')
                m = self.settle(page)
                self.landed(m, width)
                page.wait_for_timeout(1200)
                again = page.evaluate(WHERE, TARGET)
                self.assertLess(abs(again['y'] - m['y']), 2, (m, again))                     # the refresh after it does not move the page
                self.assertEqual(again['opacity'], 1)

    def test_the_back_button_after_a_link_returns_to_the_top(self):
        for width, height in ((390, 844), (1280, 800)):
            with self.subTest(width=width):
                page = self.page(width, height)
                page.goto(self.url, wait_until='load')
                self.click_menu_link(page, width)
                self.landed(self.settle(page), width)
                page.go_back()
                back = self.settle(page)
                self.assertFalse(re.search(r'#', page.url), page.url)
                self.assertLess(back['y'], 50, back)
                hero = page.evaluate("+getComputedStyle(document.querySelector('.hero, section')).opacity")
                self.assertEqual(hero, 1)                                                     # what is on the screen is shown


if __name__ == '__main__':
    unittest.main()
