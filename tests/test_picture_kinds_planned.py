"""Each kind of picture (hero, icon, gallery) is its own requirement with its own A4 count (production bld_28fdcdc4, 2026-11-30).

capability_planner.add() merged every image purpose under one capability key and kept the FIRST purpose, so a request with a
logo, a main picture and "גלריה של 6 תמונות" counted one icon: no hero, no gallery. Real path: the real OmniUniversalBrain plan
and ProductArchitect.compile; nothing is doubled."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import a4
from omni_prod.product_architect import ProductArchitect
from omni_prod.universal_brain import OmniUniversalBrain

IMAGE = 'media.image.generate'
ALL_THREE = ('אתר לגלידריה. לוגו של גלידריה, תמונה ראשית גדולה של גביעי גלידה צבעוניים. '
             'גלריה של 6 תמונות של טעמי הגלידה.')


def image_rows(prompt):
    return [(r.id, r.purpose, r.required, (r.constraints or {}).get('subject'))
            for r in OmniUniversalBrain().decide(prompt).capabilities.requirements if r.key == IMAGE]


class EachKindOfPictureHasItsOwnRequirement(unittest.TestCase):
    def test_the_logo_the_hero_and_the_gallery_are_three_asks_not_one_icon(self):
        rows = image_rows(ALL_THREE)
        purposes = [(rid, purpose) for rid, purpose, *_ in rows]
        self.assertIn(('cap-media-image-generate', 'hero/brand visual'), purposes)        # the main picture keeps its id
        self.assertIn(('cap-media-image-generate-icon', 'product icon'), purposes)
        gallery = [rid for rid, purpose in purposes if purpose == a4.GALLERY_PURPOSE]
        self.assertEqual(gallery, [f'cap-media-image-generate-gallery-{n}' for n in range(1, 7)])
        self.assertEqual(len(rows), 8)                      # 1 hero + 1 icon + 6 gallery pictures

    def test_each_has_its_own_subject_from_its_own_clause(self):
        subjects = {purpose: subject for _, purpose, _, subject in image_rows(ALL_THREE)}
        self.assertIn('גביעי גלידה', subjects['hero/brand visual'])
        self.assertIn('גלריה של 6 תמונות', subjects[a4.GALLERY_PURPOSE])
        self.assertIn('לוגו', subjects['product icon'])

    def test_the_icon_asked_first_no_longer_swallows_the_hero(self):
        """The bug: the icon was added first, so the one merged requirement kept 'product icon' and counted 1."""
        prompt = 'אתר לגלידריה עם לוגו ותמונה ראשית של גלידה'
        self.assertEqual(sorted(p for _, p, *_ in image_rows(prompt)), ['hero/brand visual', 'product icon'])

    def test_a_gallery_request_reaches_a4_pictures(self):
        with mock.patch.object(a4, 'pictures', side_effect=a4.pictures) as spy:
            rows = image_rows('אתר לגלידריה עם גלריה של 4 תמונות של הטעמים')
        self.assertTrue(spy.called)
        self.assertEqual([p for _, p, *_ in rows], [a4.GALLERY_PURPOSE] * 4)

    def test_the_hero_is_one_picture_when_the_gallery_has_its_own_count(self):
        hero = [rid for rid, purpose, *_ in image_rows(ALL_THREE) if purpose == 'hero/brand visual']
        self.assertEqual(hero, ['cap-media-image-generate'])

    def test_pictures_without_a_gallery_are_still_the_heros_count(self):
        rows = image_rows('אתר למסעדה עם תמונה ראשית ועוד, סך הכל 3 תמונות של המנות')
        self.assertEqual([rid for rid, *_ in rows],
                         ['cap-media-image-generate', 'cap-media-image-generate-2', 'cap-media-image-generate-3'])

    def test_the_word_gallery_alone_generates_nothing(self):
        self.assertFalse(a4.gallery_asked('אתר עם גלריה של עבודות קודמות'))
        self.assertEqual(image_rows('אתר לקבלן עם גלריה של עבודות קודמות'), [])
        self.assertTrue(a4.gallery_asked('a gallery of five images of the shop'))

    def test_a_gallery_picture_is_placed_in_the_gallery_never_as_the_hero(self):
        img = SimpleNamespace(purpose=a4.GALLERY_PURPOSE, index=1, marker='148ai-asset://image/1', alt='x', sha256='a',
                              data=b'')
        self.assertEqual([s['place'] for s in a4.plan(generated=[img])], ['gallery'])

    def test_the_real_contract_plan_carries_all_three(self):
        plan = ProductArchitect().compile(ALL_THREE, project_id='prj_x', contract_version=1).capability_plan
        self.assertEqual(sum(1 for r in plan.requirements if r.key == IMAGE), 8)


if __name__ == '__main__':
    unittest.main()
