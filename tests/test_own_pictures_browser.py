"""The customer's picture in a real Chromium: shown at its place, with its alt, on a phone and a desktop, before and after
a swap. The pages are changed by the real platform code (own_pictures_page.apply); the picture files are served from the
repository's own bytes. Skipped where Chromium or Playwright is missing, unless A2_REQUIRE_BROWSER=1.
OMNI_SHOTS=<folder> saves screenshots."""
from __future__ import annotations

import io
import os
import unittest
from pathlib import Path

from omni_prod import own_pictures_change as OC
from omni_prod import own_pictures_page as PG
from omni_prod import repository_assets as RA
from tests.own_pictures_support import RESTAURANT, attachment, repo

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

REQUIRED = os.environ.get('A2_REQUIRE_BROWSER') == '1'
CSS = (Path(__file__).resolve().parents[1] / 'omni_prod/section_library/library.css').read_text(encoding='utf-8')


def plate(colour, label: str) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new('RGB', (900, 700), (238, 230, 214))
    d = ImageDraw.Draw(im)
    d.ellipse((150, 60, 750, 640), fill=(250, 250, 248), outline=(180, 170, 150), width=14)
    d.ellipse((250, 160, 650, 540), fill=colour)
    d.text((30, 30), label, fill=(40, 30, 20), font_size=56)
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def chromium():
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception:
        pw.stop()
        if REQUIRED:
            raise
        raise unittest.SkipTest('no Chromium')


class ThePictureIsOnTheScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            if REQUIRED:
                raise AssertionError('Playwright is required')
            raise unittest.SkipTest('no Playwright')
        cls.pw, cls.browser = chromium()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def change(self, repository, words, picture, n):
        att = attachment(n, picture)
        planned = OC.plan(repository, words, [att], choose=None)
        self.assertEqual(planned['status'], 'ok', planned)
        items = OC.pictures({'project': 'p', 'items': planned['items']},
                            lambda project, i: (picture, {**att, 'mime': 'image/png'}))
        after, missing = PG.apply(repository, items)
        self.assertEqual(missing, [])
        return after, items

    def seen(self, repository, item, shot: str):
        """The picture, on both screens: loaded, visible, sized, inside the entry named like its place."""
        for width, height in ((390, 844), (1280, 800)):
            ctx = self.browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=2)
            page = ctx.new_page()

            def serve(route):
                path = route.request.url.split('//site.test/', 1)[1]
                if path == '':
                    html = repository['public/index.html'].replace('</head>', f'<style>{CSS}</style></head>')
                    return route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)
                key = next((p for p in (path, 'public/' + path) if p in repository), None)
                if key is None:
                    return route.fulfill(status=404, body='missing')
                return route.fulfill(status=200, content_type=item['mime'], body=RA.decode(key, repository[key]))
            page.route('**/*', serve)
            try:
                page.goto('http://site.test/')
                img = page.locator(f'li:has(h4:text-is("{item["place"]}")) img[alt="{item["alt"]}"]')
                self.assertEqual(img.count(), 1, width)
                img.scroll_into_view_if_needed()
                page.wait_for_function('() => [...document.images].every(i => i.complete)')
                self.assertGreater(img.evaluate('i => i.naturalWidth'), 0, width)
                self.assertEqual(img.get_attribute('data-148-own'), item['mark'])
                box = img.bounding_box()
                self.assertGreater(min(box['width'], box['height']), 60, (width, box))
                self.assertLessEqual(box['x'] + box['width'], width + 1)
                self.assertGreaterEqual(box['x'], -1)
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width + 1)
                if os.environ.get('OMNI_SHOTS'):
                    page.locator(f'li:has(h4:text-is("{item["place"]}"))').evaluate('e => e.scrollIntoView({block: "center"})')
                    page.screenshot(path=os.path.join(os.environ['OMNI_SHOTS'], f'{shot}-{width}.png'))
            finally:
                ctx.close()

    def test_the_dish_shows_the_picture_before_and_after_a_swap(self):
        first, items = self.change(repo(RESTAURANT), 'התמונה הזאת זה ספגטי אליו אוליו', plate((214, 176, 74), 'PHOTO 1'), 1)
        self.seen(first, items[0], 'dish-before-swap')
        second, again = self.change(first, 'תחליף את התמונה של ספגטי אליו אוליו בזאת', plate((150, 40, 30), 'PHOTO 2'), 2)
        self.assertNotEqual(again[0]['mark'], items[0]['mark'])
        self.seen(second, again[0], 'dish-after-swap')


if __name__ == '__main__':
    unittest.main()
