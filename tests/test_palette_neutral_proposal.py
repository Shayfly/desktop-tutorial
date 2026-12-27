"""A truly neutral look for a business no family fits, PROPOSED and NOT switched on (2026-12-25, the orchestrator: "Propose a truly neutral
look ... Do not switch it on"; the look stays off until the owner says yes in their own words). Today such a business takes vertical_palettes.NO_SIGNAL,
the counsel palette of the lawyers (navy and gold). This file and omni_prod/palette_proposals.json are one commit on their own, so that the near
words of tests/test_palette_near_families.py can go in without it. Mutations: tests/negative_controls/palette_neutral_proposal.json."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from omni_prod import vertical_palettes as VP

ROOT = Path(__file__).resolve().parent.parent
PROPOSALS = json.loads((ROOT / 'omni_prod' / 'palette_proposals.json').read_text(encoding='utf-8'))


def hsl(colour: str) -> tuple:
    """(hue in degrees, saturation, lightness) of a #rrggbb colour."""
    import colorsys
    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, s, l


def is_navy(colour: str) -> bool:
    h, s, l = hsl(colour)
    return 195 <= h <= 250 and s >= 0.15 and l <= 0.65     # counsel's dark primary is a light slate blue (s 0.17, l 0.57)


def is_gold(colour: str) -> bool:
    h, s, l = hsl(colour)
    return 20 <= h <= 55 and s >= 0.5                       # counsel's dark accent is a softer gold (s 0.54)



class TheNeutralProposal(unittest.TestCase):
    def test_it_has_every_role_and_variant_and_passes_the_contrast_checks_of_every_palette(self):
        p = PROPOSALS['neutral']
        data = {'palettes': {'neutral': {k: v for k, v in p.items() if k != 'direction'}}, 'categories': {}}
        VP.check(data, [])                                                    # the shape, the variants and WCAG AA, as vertical_palettes.json
        self.assertEqual(VP.contrast_findings('neutral', p), {})

    def test_the_navy_and_gold_test_knows_counsel_in_every_variant(self):
        counsel = VP.load()['palettes']['counsel']
        for variant in (counsel, counsel['dark'], counsel['light']):
            with self.subTest(variant=variant['primary']):
                self.assertTrue(is_navy(variant['primary']))
                self.assertTrue(is_gold(variant['accent']))
        self.assertTrue(is_navy('#2c3e50'))                   # a slate navy (s 0.29) is navy too

    def test_no_colour_of_it_is_counsel_s_colour_in_the_same_variant(self):
        counsel, p = VP.load()['palettes']['counsel'], PROPOSALS['neutral']
        for mine, theirs in ((p, counsel), (p['dark'], counsel['dark']), (p['light'], counsel['light'])):
            for role in VP.ROLES:
                with self.subTest(role=role):
                    self.assertNotEqual(mine[role].lower(), theirs[role].lower())

    def test_it_is_no_navy_and_gold_in_any_variant(self):
        p = PROPOSALS['neutral']
        for variant in (p, p['dark'], p['light']):
            for role in VP.ROLES:
                with self.subTest(role=role, colour=variant[role]):
                    self.assertFalse(is_navy(variant[role]))
                    self.assertFalse(is_gold(variant[role]))

    def test_its_direction_has_every_key_a_palette_of_the_section_library_has(self):
        from omni_prod.section_library import DIRECTIONS
        keys = {frozenset(entry) for entry in DIRECTIONS['palettes'].values()}
        self.assertEqual(len(keys), 1)
        self.assertEqual(set(PROPOSALS['neutral']['direction']), set(next(iter(keys))))
        self.assertTrue(all(PROPOSALS['neutral']['direction'].values()))

    def test_it_is_not_switched_on(self):
        self.assertEqual(VP.NO_SIGNAL, 'lawyers')
        self.assertNotIn('neutral', VP.load()['palettes'])
        from omni_prod.section_library import DIRECTIONS
        self.assertNotIn('neutral', DIRECTIONS['palettes'])
        self.assertIn(PROPOSALS['neutral']['direction']['direction'], DIRECTIONS['directions'])


if __name__ == '__main__':
    unittest.main()
