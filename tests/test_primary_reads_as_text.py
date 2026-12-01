"""The primary colour is also a TEXT colour (`.btn-secondary`, links, eyebrows, prices): the contract must give it AA
against the page, keeping the customer's hue and recording the move. Production 2026-12-01: ice-cream site, cream /
powder pink / mint / gold, `.btn-secondary` #ec4899 on #fffdd0 = 3.4:1, gate-G3-a11y_contrast CONTRAST_LOW."""
import colorsys
import unittest
from pathlib import Path

from omni_prod.g_apple import contract as C
from omni_prod.skill_units.a11y_contrast import probe as P

LIB = (Path(__file__).resolve().parent.parent / 'omni_prod' / 'section_library' / 'library.css').read_text()


def brief(primary, bg, text='#1c1917'):
    return ("--- Approved project brief\nDesign: style clean; primary colour %s; palette %s, #d4af37, %s, %s "
            "(primary, accent, background, text: x); font 'Heebo', sans-serif (load it from Google Fonts)\n"
            % (primary, primary, bg, text))


def page(contract):
    return (f'<html><head><style>{contract["css"]}\n{LIB}</style></head><body>'
            '<a class="btn btn-primary">a</a><a class="btn btn-secondary">b</a></body></html>')


def hs(h):
    r, g, b = (v / 255 for v in C._rgb(h))
    hh, _, s = colorsys.rgb_to_hls(r, g, b)
    return hh, s


class PrimaryAsText(unittest.TestCase):
    def test_the_production_colours_pass_the_real_gate_on_the_real_library_css(self):
        self.assertEqual(round(C.contrast('#ec4899', '#fffdd0'), 1), 3.4)       # the failing production pair
        c = C.build(brief('#ec4899', '#fffdd0'))
        html = page(c)
        self.assertEqual(P.probe(html), {'status': 'pass'})
        self.assertGreater(P.judged(html), 0)
        t = c['tokens']
        self.assertGreaterEqual(C.contrast(t['--color-primary'], t['--color-bg']), 4.5)
        self.assertGreaterEqual(c['contrast']['primary on bg'], 4.5)
        self.assertGreaterEqual(c['contrast']['on-primary on primary'], 4.5)

    def test_the_customers_hue_is_kept_and_the_move_is_recorded(self):
        c = C.build(brief('#ec4899', '#fffdd0'))
        new = c['tokens']['--color-primary']
        self.assertNotEqual(new, '#ec4899')
        self.assertLess(abs(hs(new)[0] - hs('#ec4899')[0]), 0.02)
        (rec,) = c['adjusted']
        self.assertEqual((rec['role'], rec['from'], rec['to']), ('primary', '#ec4899', new))
        self.assertEqual((rec['before'], rec['after'] >= 4.5), (3.4, True))

    def test_a_primary_that_already_reads_is_untouched_and_not_recorded(self):
        c = C.build(brief('#6b4226', '#fffdd0'))
        self.assertEqual(c['tokens']['--color-primary'], '#6b4226')
        self.assertNotIn('adjusted', c)

    def test_a_dark_page_lightens_the_primary(self):
        c = C.build(brief('#7c3aed', '#0b0b14', text='#f5f5f5'))
        self.assertGreaterEqual(C.contrast(c['tokens']['--color-primary'], '#0b0b14'), 4.5)
        self.assertGreater(C.luminance(c['tokens']['--color-primary']), C.luminance('#7c3aed'))
        self.assertEqual(P.probe(page(c)), {'status': 'pass'})

    def test_many_stated_primaries_on_light_and_dark_pages_all_pass_the_gate(self):
        for bg, text in (('#fffdd0', '#1c1917'), ('#ffffff', '#111111'), ('#fdf2f8', '#1c1917'), ('#111111', '#f5f5f5')):
            for p in ('#ec4899', '#facc15', '#22c55e', '#06b6d4', '#f97316', '#a855f7', '#d4af37', '#98ff98'):
                c = C.build(brief(p, bg, text))
                self.assertEqual(P.probe(page(c)), {'status': 'pass'}, (p, bg))


if __name__ == '__main__':
    unittest.main()
