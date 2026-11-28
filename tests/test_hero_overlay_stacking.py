"""Visual plan S0 (a): the hero photo's colour overlay is painted ABOVE the photo and UNDER the text.

Claude's bug: library.css gave `.panel--photo::before` z-index 0 and left the <img> at auto; the image is the panel's
last child in the markup, so it painted over the overlay and the panel's facts sat on the raw photo (the lawyer page
with a pure green photo read (0, 255, 0) at the panel's bottom edge, where the overlay is 94% primary).

This is the real path: section_library.page() with a solid green photo, rendered in Chromium, one page per art
direction, on a desktop and a phone viewport. Where the overlay is 94% primary the pixel must be the overlay mixed over
the photo, within 8 per channel -- not the photo's own colour."""
import base64
import copy
import io
import re
import unittest

from omni_prod import section_library as L
from omni_prod.section_library import demo_law_firm as D
from tests.test_section_library_conformance import contract_for

GREEN = (0, 255, 0)
SAMPLE = {'formal': 'counsel', 'warm': 'hearth', 'bold': 'trade', 'elegant': 'blush'}
VIEWPORTS = {'desktop': (1440, 900), 'phone': (390, 800)}
TOLERANCE = 8


def photo_page(direction, palette, photo=GREEN):
    """The demo page in `direction` with a solid-colour hero photo (photo=None: no photo, the panel keeps its own look)."""
    from PIL import Image
    content = copy.deepcopy(D.CONTENT)
    content['direction'] = direction
    if photo is not None:
        buf = io.BytesIO()
        Image.new('RGB', (1200, 900), photo).save(buf, 'PNG')
        src = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
        content['hero']['image'] = {'src': src, 'alt': 'תמונה', 'width': 1200, 'height': 900}
    else:
        content['hero'].pop('image', None)
    contract = contract_for(palette)
    doc, _ = L.page(content, contract)
    return re.sub(r'<link[^>]+fonts\.g[^>]+>', '', doc), contract


def hex_rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def luminance(c):
    lin = lambda v: v / 255 / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# every text node of the hero panel: its colour, size and weight, and its box (page coordinates)
PANEL_TEXT = """() => [...document.querySelectorAll('.panel p, .panel dt, .panel dd, .panel a')]
  .filter(e => e.textContent.trim() && e.getBoundingClientRect().width > 0)
  .map(e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return {tag: e.tagName.toLowerCase() + (e.className ? '.' + e.className : ''), text: e.textContent.trim().slice(0, 24),
            color: cs.color, size: parseFloat(cs.fontSize), weight: parseInt(cs.fontWeight, 10),
            x: r.x + scrollX, y: r.y + scrollY, w: r.width, h: r.height}; })"""


def rgb_of(css_color):
    return tuple(int(x) for x in re.match(r'rgba?\((\d+), (\d+), (\d+)', css_color).groups())


def panel_text_contrasts(page, doc, width):
    """(tag, text, contrast, needed) per text node of the panel: the text colour against the WORST pixel under its box,
    sampled from a screenshot taken with the panel's text made transparent (so the pixels are the overlay over the photo)."""
    from PIL import Image
    page.set_viewport_size({'width': width, 'height': 900})
    page.set_content(doc)
    page.wait_for_timeout(500)
    page.locator('.panel').scroll_into_view_if_needed()
    items = page.evaluate(PANEL_TEXT)
    page.add_style_tag(content='.panel *{color:transparent !important}')
    page.wait_for_timeout(100)
    shot = Image.open(io.BytesIO(page.screenshot(full_page=True))).convert('RGB')
    out = []
    for it in items:
        box = (int(it['x']), int(it['y']), int(it['x'] + it['w']) + 1, int(it['y'] + it['h']) + 1)
        under = set(shot.crop(box).getdata())
        large = it['size'] >= 24 or (it['size'] >= 18.66 and it['weight'] >= 700)   # WCAG large text
        out.append((it['tag'], it['text'], min(contrast(rgb_of(it['color']), px) for px in under), 3.0 if large else 4.5))
    return out


class HeroOverlayStacking(unittest.TestCase):
    def test_the_overlay_is_above_the_photo_in_every_direction_and_viewport(self):
        try:
            from playwright.sync_api import sync_playwright
            from PIL import Image
        except ImportError:  # pragma: no cover
            self.skipTest('playwright and pillow are required to render the page')
        seen = {}
        with sync_playwright() as p:
            b = p.chromium.launch()
            for direction, palette in SAMPLE.items():
                doc, contract = photo_page(direction, palette)
                primary = hex_rgb(contract['tokens']['--color-primary'])
                # the gradient's bottom stop is 94% primary over what is under it: the photo, if the overlay is above it
                expected = tuple(round(0.94 * c + 0.06 * g) for c, g in zip(primary, GREEN))
                for name, (w, h) in VIEWPORTS.items():
                    pg = b.new_page(viewport={'width': w, 'height': h})
                    pg.set_content(doc)
                    pg.wait_for_timeout(600)
                    panel = pg.locator('.panel--photo')
                    self.assertEqual(panel.count(), 1, f'{direction}/{name}: the hero photo panel is not on the page')
                    panel.scroll_into_view_if_needed()
                    box = panel.bounding_box()
                    shot = Image.open(io.BytesIO(pg.screenshot(clip=box))).convert('RGB')
                    sw, sh = shot.size
                    got = [shot.getpixel((x, sh - 6)) for x in (6, sw // 2, sw - 6)]
                    seen[f'{direction}/{name}'] = (expected, got)
                    for px in got:
                        self.assertTrue(all(abs(a - e) <= TOLERANCE for a, e in zip(px, expected)),
                                        f'{direction}/{name}: the panel edge reads {px}, the overlay should give {expected} '
                                        f'(the photo itself is {GREEN}): the photo is painted over the overlay')
                    pg.close()
            b.close()
        self.assertEqual(len(seen), len(SAMPLE) * len(VIEWPORTS))

    def test_every_text_of_a_photo_panel_is_readable_in_every_direction_palette_and_viewport(self):
        """Claude's bug, found by the pre-merge review of #558: with the overlay now above the photo, the warm and elegant
        panels kept their dark ink and primary-coloured numbers, so dark text sat on a dark overlay (1.03-2.75:1)."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:  # pragma: no cover
            self.skipTest('playwright and pillow are required to render the page')
        palettes = L.DIRECTIONS['palettes']
        self.assertEqual({v['direction'] for v in palettes.values()}, set(SAMPLE), 'a direction has no palette to test')
        checked = 0
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            for palette, info in palettes.items():
                for photo in (GREEN, (255, 255, 255)):     # a bright photo is the worst case for light text
                    doc, _ = photo_page(info['direction'], palette, photo)
                    for name, (w, _h) in VIEWPORTS.items():
                        rows = panel_text_contrasts(page, doc, w)
                        self.assertGreaterEqual(len(rows), 4, f'{palette}/{name}: the panel has too little text to prove anything')
                        for tag, text, got, need in rows:
                            checked += 1
                            self.assertGreaterEqual(got, need, f'{info["direction"]}/{palette}/{name}/photo {photo}: {tag} '
                                                    f'"{text}" has contrast {got:.2f}:1 on its panel, needs {need}:1')
            b.close()
        self.assertGreater(checked, 200)

    def test_a_panel_without_a_photo_keeps_its_directions_own_colours(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:  # pragma: no cover
            self.skipTest('playwright and pillow are required to render the page')
        own = {  # direction -> (panel text, dt) as tokens: the photo rule must not reach a panel with no photo
            'formal': ('--color-on-primary', '--color-on-primary'), 'bold': ('--color-on-primary', '--color-on-primary'),
            'warm': ('--color-text', '--color-muted'), 'elegant': ('--color-text', '--color-muted')}
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(viewport={'width': 1440, 'height': 900})
            for direction, palette in SAMPLE.items():
                doc, contract = photo_page(direction, palette, None)
                page.set_content(doc)
                page.wait_for_timeout(300)
                self.assertEqual(page.locator('.panel--photo').count(), 0)
                self.assertGreater(page.locator('.panel').count(), 0, f'{direction}: the demo page has no hero panel')
                tok = lambda name: hex_rgb(contract['tokens'][name])
                got = page.evaluate("() => [getComputedStyle(document.querySelector('.panel')).color,"
                                    "getComputedStyle(document.querySelector('.panel dt')).color]")
                self.assertEqual((rgb_of(got[0]), rgb_of(got[1])), (tok(own[direction][0]), tok(own[direction][1])),
                                 f'{direction}: a panel with no photo lost its own colours')
                if direction == 'elegant':
                    dd = page.evaluate("() => { const e = document.querySelector('.panel-stats dd'); return e && getComputedStyle(e).color; }")
                    self.assertEqual(rgb_of(dd), tok('--color-primary'), 'the elegant panel number is no longer the primary colour')
            b.close()

    def test_the_stacking_is_photo_then_overlay_then_text(self):
        css = (L.HERE / 'library.css').read_text(encoding='utf-8')
        z = lambda sel: int(re.search(re.escape(sel) + r'\s*\{[^}]*?z-index:\s*(\d+)', css).group(1))
        photo, overlay, text = z('.panel-photo'), z('.panel--photo::before'), z('.panel--photo > :not(img)')
        self.assertLess(photo, overlay)
        self.assertLess(overlay, text)


if __name__ == '__main__':
    unittest.main()
