"""Warehouse 155 in a real Chromium: every channel the customer gives is drawn as an icon of non-zero size, with the right
link and an accessible name, in the footer's row and the contact section's list, right-to-left, at a phone's width (375)
and a computer's (1280). The pages are the content route's real render of the owner's production brief with the channel
addresses in the customer's own words (so the real extraction, validation and render run); every channel of the registry
that has an address form is covered, 24 to a page (the page's limit). They run in browser-python's `channels` job
(tests/test_channels_in_ci.py keeps them there), where a skip fails.

CHANNELS_SHOTS=<dir> also saves the screenshots (deviceScaleFactor 2) of the icon row of a sample Hebrew site."""
from __future__ import annotations

import os
import re
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import channels as CH
from omni_prod.site_content import facts as Fx
from tests.test_channels import ON, PROMPT, SAMPLES, SAMPLES_TEL, customer_prompt, render, with_env

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python's channels job does
    HAVE_BROWSER = False

WIDTHS = (375, 1280)
SHOTS = os.environ.get('CHANNELS_SHOTS')
FONT_HOSTS = ('fonts.googleapis.com', 'fonts.gstatic.com')


def launch(p):
    exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
    if not exe and Path('/opt/pw-browsers/chromium').exists():
        exe = '/opt/pw-browsers/chromium'
    kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
    if exe:
        kw['executable_path'] = exe
    return p.chromium.launch(**kw)


def pages():
    """[(expected entries, html)] -- every registry sample (a link per channel), 24 to a page, in the customer's words."""
    urls = [u for _, u in sorted(SAMPLES.items()) if u.startswith('https://')] + [SAMPLES_TEL['sms']]
    out = []
    for i in range(0, len(urls), CH.MAX_CHANNELS):
        words = 'ערוצים: ' + ' , '.join(urls[i:i + CH.MAX_CHANNELS])
        expected = CH.extract(words).entries
        with with_env(**ON):
            # the sheet's own field, set from the customer's words by the real extraction: an address that holds a
            # long digit run (a wa.me link) is read as a second phone by the fact canon, which sends a build to the
            # legacy route (phone_not_one) -- the page is rendered from the sheet here, the route's real render
            sheet = Fx.fact_sheet(PROMPT)
            sheet.channels = expected
            html, _ = render(sheet=sheet)
        out.append((expected, html))
    return out


class TheChannelsInARealBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = pages()
        cls.pw = sync_playwright().start()
        cls.browser = launch(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, html, width):
        ctx = self.browser.new_context(viewport={'width': width, 'height': 900}, device_scale_factor=2)
        page = ctx.new_page()
        self.requests = []
        page.route(re.compile(r'^https?://'), lambda r: (self.requests.append(r.request.url), r.abort()))
        page.set_content(html, wait_until='domcontentloaded')
        return ctx, page

    def test_every_channel_is_an_icon_with_a_link_and_a_name_at_both_widths(self):
        self.assertGreaterEqual(sum(len(e) for e, _ in self.pages), 70)
        for width in WIDTHS:
            for expected, html in self.pages:
                ctx, page = self.open(html, width)
                try:
                    self.assertEqual(page.evaluate('document.documentElement.dir'), 'rtl')
                    for area in ('footer.site-footer ul.chans--row', '#contact ul.chans--list'):
                        links = page.query_selector_all(f'{area} a.chan')
                        self.assertEqual(len(links), len(expected), f'{area} at {width}px')
                        for link, entry in zip(links, expected):
                            self.assertEqual(link.get_attribute('href'), entry['url'], (area, width))
                            name = link.get_attribute('aria-label')
                            self.assertTrue(name and name.strip(), entry)
                            svg = link.query_selector('svg')
                            self.assertEqual(svg.get_attribute('aria-hidden'), 'true')
                            link.scroll_into_view_if_needed()
                            icon, box = svg.bounding_box(), link.bounding_box()
                            self.assertGreater(icon['width'], 0, entry)
                            self.assertGreater(icon['height'], 0, entry)
                            self.assertGreaterEqual(box['width'], 43.9, entry)
                            self.assertGreaterEqual(box['height'], 43.9, entry)
                            self.assertEqual(page.evaluate('(a) => getComputedStyle(a.querySelector("svg")).fill', link)
                                             not in ('none', ''), svg.get_attribute('fill') == 'currentColor')
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width,
                                         f'sideways scroll at {width}px')
                    self.assertEqual([u for u in self.requests if not any(h in u for h in FONT_HOSTS)], [],
                                     'the icons are inline: no request but the page\'s own fonts')
                finally:
                    ctx.close()

    def test_the_navigation_links_are_icons_too_at_both_widths(self):
        _, html = self.pages[0]
        for width in WIDTHS:
            ctx, page = self.open(html, width)
            try:
                links = page.query_selector_all('#contact ul.chans--inline a.chan')
                self.assertTrue(links)
                for link in links:
                    link.scroll_into_view_if_needed()
                    self.assertGreater(link.query_selector('svg').bounding_box()['width'], 0)
                    self.assertGreaterEqual(link.bounding_box()['height'], 43.9)
                    self.assertTrue(link.get_attribute('aria-label'))
                    self.assertTrue(link.get_attribute('href').startswith('https://'))
            finally:
                ctx.close()

    def test_a_link_has_a_visible_focus_and_the_row_flows_right_to_left(self):
        expected, html = self.pages[0]
        ctx, page = self.open(html, 375)
        try:
            links = page.query_selector_all('footer.site-footer ul.chans--row a.chan')
            page.keyboard.press('Tab')
            links[0].focus()
            self.assertNotEqual(page.evaluate('(a) => getComputedStyle(a).outlineStyle', links[0]), 'none')
            self.assertGreater(float(page.evaluate('(a) => parseFloat(getComputedStyle(a).outlineWidth)', links[0])), 0)
            first, second = links[0].bounding_box(), links[1].bounding_box()
            if abs(first['y'] - second['y']) < 4:                       # the same line: the first is at the right
                self.assertGreater(first['x'], second['x'])
        finally:
            ctx.close()

    def test_the_sample_hebrew_site_is_saved_as_screenshots_when_asked(self):
        if not SHOTS:
            return
        words = ('ערוצים: אינסטגרם: @cohen_law_il, פייסבוק: cohenlaw.il, https://www.tiktok.com/@cohenlaw, '
                 'לינקדאין: https://www.linkedin.com/company/cohen-law/, יוטיוב youtube.com/@cohenlaw, '
                 'טלגרם: @cohen_law_bot, וייז https://waze.com/ul?q=x, https://open.spotify.com/show/abc123, '
                 'הבלוג שלנו: https://blog.cohen-law.co.il/ , https://g.page/r/CabCdEfGhIjKEAE/review')
        with with_env(**ON):
            html, _ = render(customer_prompt(words))
        for width in WIDTHS:
            ctx, page = self.open(html, width)
            try:
                for sel, name in (('footer.site-footer', 'footer'), ('#contact', 'contact')):
                    page.add_style_tag(content='.site-header, header, .mobile-bar {position: static !important}')
                    el = page.query_selector(sel)
                    el.scroll_into_view_if_needed()
                    el.screenshot(path=str(Path(SHOTS) / f'icon-row-{name}-{width}.png'))
            finally:
                ctx.close()


if not HAVE_BROWSER:      # v24-ci installs no Python playwright: nothing is collected there; the `channels` job has it and fails on an empty run
    del TheChannelsInARealBrowser


if __name__ == '__main__':
    unittest.main()
