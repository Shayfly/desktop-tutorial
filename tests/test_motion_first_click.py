"""A visitor's first click on a menu link lands on its section (2026-12-25, found while reviewing the restaurant page: with the motion scripts on,
the first click before any scroll moved the page 2 px and stopped, on every account's content-route site). vendor/motion.js armed the reveal on
the first scroll event and called ScrollTrigger.refresh() at once, which cancelled the smooth scroll in progress; it now refreshes when the scroll
has ended (scrollend, or 200 ms of quiet where the browser has no scrollend: Safari before 26.2).

The library's own page with motion, served as a site (index.html beside its vendored files, opened by file URL), in a real Chromium at 390 and
1280 px: the first action is a menu link; an address with a hash on load; the back button after a link; and the same first click with scrollend
taken away (the fallback); and a click before the window's load event on a page with a parallax hero (a slow photo served over
HTTP). Runs in browser-python's visual-motion job, which fails on any skip. Mutations: tests/negative_controls/motion_first_click.json
(MF1-MF3, browser-python's motion-first-click-controls job)."""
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


class SlowHero:
    """The page served over HTTP from a thread; its hero photo (img/p0.jpg) is held until release(): the window's load event comes when the
    test says, so it can fall in the middle of a scroll (at most 20 s). GET /release opens it too: RELEASE_ON_SCROLL asks for it from the page
    itself at its first scroll event, with no round trip through the test."""

    def __init__(self, root: str):
        import functools
        import http.server
        import threading
        self.gate = gate = threading.Event()

        class Handler(http.server.SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/release':
                    gate.set()
                    self.send_response(204)
                    return self.end_headers()
                if self.path.startswith('/img/p0.jpg'):
                    gate.wait(20)
                return super().do_GET()

            def log_message(self, *args):
                pass
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=root))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/index.html'

    def release(self):
        self.gate.set()

    def close(self):
        self.gate.set()
        self.server.shutdown()
        self.server.server_close()


def parallax_site(tmp: str) -> str:
    """The library's page with the hero photo across the page (data-parallax: a ScrollTrigger exists from the start) and a real hero file."""
    import io
    from PIL import Image
    html, _contract, _skipped = render_page(motion='scroll', placement='full')
    assert 'data-parallax' in html and 'assets/motion.js' in html and f'href="#{TARGET}"' in html
    root = Path(tmp) / 'public'
    for path, text in {'public/index.html': html, **OR.site_files(html)}.items():
        (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
        (Path(tmp) / path).write_text(text, encoding='utf-8')
    (root / 'img').mkdir(exist_ok=True)
    out = io.BytesIO()
    Image.new('RGB', (1600, 900), (40, 70, 90)).save(out, 'JPEG')
    (root / 'img' / 'p0.jpg').write_bytes(out.getvalue())
    return str(root)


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


RELEASE_ON_SCROLL = """window.__seen = [];
  addEventListener('scroll', () => { __seen.push('scroll'); fetch('/release'); }, {once: true, passive: true});
  addEventListener('scrollend', () => __seen.push('scrollend'), {once: true}); addEventListener('load', () => __seen.push('load'), {once: true});"""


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
                page.wait_for_timeout(400)                                                    # the motion has started (load, then 200 ms still)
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
                page.wait_for_timeout(400)                                                    # the motion has started (load, then 200 ms still)
                self.spy(page)
                self.click_menu_link(page, width)
                m = self.settle(page)
                self.landed(m, width)
                page.wait_for_timeout(400)
                self.refreshed_when_still(page, m)
                page.wait_for_timeout(1200)
                self.assertEqual(page.evaluate(WHERE, TARGET)['opacity'], 1)

    def test_a_click_before_the_page_has_loaded_lands_on_a_parallax_page(self):
        # the review of 2026-12-25: ScrollTrigger refreshes itself on the window's load event, which cancelled a scroll in progress; the hero
        # photo here is held, the menu link is clicked, and the photo is let through while the page is scrolling (the scripts are deferred: the menu works before load)
        for width, height in ((390, 844), (1280, 800)):
            with self.subTest(width=width), tempfile.TemporaryDirectory() as tmp:
                server = SlowHero(parallax_site(tmp))
                self.addCleanup(server.close)
                page = self.page(width, height)
                page.goto(server.url, wait_until='domcontentloaded')
                self.assertNotEqual(page.evaluate('document.readyState'), 'complete')
                self.click_menu_link(page, width)
                page.wait_for_timeout(120)                                                    # the smooth scroll is on its way
                self.assertGreater(page.evaluate('scrollY'), 0)
                server.release()                                                              # the photo arrives: load fires mid-scroll
                page.wait_for_function('document.readyState === "complete"', timeout=15000)
                m = self.settle(page)
                self.assertEqual(page.evaluate('document.readyState'), 'complete')
                self.landed(m, width)
                page.wait_for_timeout(1200)
                self.assertEqual(page.evaluate(WHERE, TARGET)['opacity'], 1)

    def test_an_address_with_a_hash_opens_at_its_section_and_stays(self):
        # 2026-12-26: opened by file URL, the load event sometimes came before the first scroll, where a refresh harms nothing, so MF2 was not
        # caught in one CI run (#1021). The photo is now let through by the page's own first scroll, and the order is checked.
        for width, height in ((390, 844), (1280, 800)):
            with self.subTest(width=width):
                server = SlowHero(str(Path(self._tmp.name) / 'public'))
                self.addCleanup(server.close)
                page = self.page(width, height)
                page.add_init_script(RELEASE_ON_SCROLL)
                page.goto(f'{server.url}#{TARGET}', wait_until='load')
                m = self.settle(page)
                self.assertEqual(page.evaluate('window.__seen.slice(0, 2)'), ['scroll', 'load'])     # the load came while the page was scrolling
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
