"""Near words for common Israeli businesses that took the lawyers' look (2026-12-25, the orchestrator, from the table of #1006: about 35 of 55
common businesses took vertical_palettes.NO_SIGNAL, the lawyers' palette, by the name of neutral). The existing "near" mechanism and nothing new: a
near word LENDS its family's palette and never names the business (identify()['category'] is main's for every row), its questions or its sections.
A business no family fits stays neutral; for them a truly neutral look is proposed in omni_prod/palette_proposals.json and NOT switched on.
Mutations: tests/negative_controls/palette_near_families.json."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from omni_prod import vertical_palettes as VP

ROOT = Path(__file__).resolve().parent.parent
PROPOSALS = json.loads((ROOT / 'omni_prod' / 'palette_proposals.json').read_text(encoding='utf-8'))

# (business, palette_category on main, with #1006's construct form, now) of "אתר ל<business> בתל אביב"
TABLE = [
    ('מסעדת דגים', 'lawyers', 'restaurants', 'restaurants'),
    ('מסעדת שף', 'lawyers', 'restaurants', 'restaurants'),
    ('מסעדת בשרים', 'lawyers', 'restaurants', 'restaurants'),
    ('מאפיית לחם', 'lawyers', 'bakeries', 'bakeries'),
    ('קונדיטוריית בוטיק', 'bakeries', 'bakeries', 'bakeries'),
    ('מעדניית גבינות', 'delis', 'delis', 'delis'),
    ('מספרת גברים', 'lawyers', 'hair_salons', 'hair_salons'),
    ('קליניקת פיזיותרפיה', 'clinics_physio', 'clinics_physio', 'clinics_physio'),
    ('הובלת דירות', 'lawyers', 'lawyers', 'lawyers'),
    ('קוסמטיקת פנים', 'cosmetics', 'cosmetics', 'cosmetics'),
    ('סוכנות נסיעות', 'lawyers', 'lawyers', 'lawyers'),
    ('מוסך', 'renovation', 'renovation', 'renovation'),
    ('חנות פרחים', 'furniture_interior', 'furniture_interior', 'furniture_interior'),
    ('משתלה', 'lawyers', 'lawyers', 'furniture_interior'),
    ('גן ילדים', 'lawyers', 'lawyers', 'lawyers'),
    ('צהרון', 'lawyers', 'lawyers', 'lawyers'),
    ('בית ספר לנהיגה', 'lawyers', 'lawyers', 'lawyers'),
    ('מורה נהיגה', 'lawyers', 'lawyers', 'lawyers'),
    ('מכון יופי', 'cosmetics', 'cosmetics', 'cosmetics'),
    ('סלון כלות', 'lawyers', 'lawyers', 'fashion'),
    ('חנות צעצועים', 'lawyers', 'lawyers', 'lawyers'),
    ('חנות אופניים', 'lawyers', 'lawyers', 'lawyers'),
    ('חנות טלפונים', 'lawyers', 'lawyers', 'lawyers'),
    ('מעבדת מחשבים', 'lawyers', 'lawyers', 'lawyers'),
    ('טכנאי מחשבים', 'lawyers', 'lawyers', 'lawyers'),
    ('שמאי רכב', 'lawyers', 'lawyers', 'lawyers'),
    ('סוכן ביטוח', 'accountants', 'accountants', 'accountants'),
    ('יועץ משכנתאות', 'lawyers', 'lawyers', 'accountants'),
    ('יועצת שינה', 'lawyers', 'lawyers', 'clinics_physio'),
    ('דולה', 'lawyers', 'lawyers', 'clinics_physio'),
    ('מדריכת הנקה', 'lawyers', 'lawyers', 'clinics_physio'),
    ('פסיכולוגית', 'clinics_physio', 'clinics_physio', 'clinics_physio'),
    ('קלינאית תקשורת', 'clinics_physio', 'clinics_physio', 'clinics_physio'),
    ('מורה פרטי', 'lawyers', 'lawyers', 'lawyers'),
    ('שיעורי פסנתר', 'lawyers', 'lawyers', 'lawyers'),
    ('סטודיו ליוגה', 'personal_training', 'personal_training', 'personal_training'),
    ('פילאטיס', 'personal_training', 'personal_training', 'personal_training'),
    ('בית כנסת', 'lawyers', 'lawyers', 'lawyers'),
    ('גלריה לאמנות', 'design_branding', 'design_branding', 'design_branding'),
    ('חנות ספרים', 'lawyers', 'lawyers', 'lawyers'),
    ('אופטיקה', 'lawyers', 'lawyers', 'clinics_physio'),
    ('מכבסה', 'lawyers', 'lawyers', 'renovation'),
    ('ניקיון משרדים', 'renovation', 'renovation', 'renovation'),
    ('גנן', 'renovation', 'renovation', 'renovation'),
    ('הדברה', 'renovation', 'renovation', 'renovation'),
    ('שליחויות', 'lawyers', 'lawyers', 'moving'),
    ('חנות חיות', 'lawyers', 'lawyers', 'vets'),
    ('מספרת כלבים', 'vets', 'vets', 'vets'),
    ('פיצרייה', 'lawyers', 'lawyers', 'restaurants'),
    ('גלידרייה', 'lawyers', 'lawyers', 'cafes'),
    ('שווארמה', 'restaurants', 'restaurants', 'restaurants'),
    ('פלאפל', 'restaurants', 'restaurants', 'restaurants'),
    ('חומוסייה', 'restaurants', 'restaurants', 'restaurants'),
    ('בר יין', 'lawyers', 'lawyers', 'alcohol'),
    ('פאב', 'lawyers', 'lawyers', 'alcohol')
]
# no existing family fits these: they stay neutral (the proposal is for them); never forced into a family that is not theirs
NO_FAMILY = ('סוכנות נסיעות', 'גן ילדים', 'צהרון', 'בית ספר לנהיגה', 'מורה נהיגה', 'חנות צעצועים', 'חנות אופניים', 'חנות טלפונים',
             'מעבדת מחשבים', 'טכנאי מחשבים', 'שמאי רכב', 'מורה פרטי', 'שיעורי פסנתר', 'בית כנסת', 'חנות ספרים')


def brief(business: str) -> str:
    return f'אתר ל{business} בתל אביב'


class TheNearFamilies(unittest.TestCase):
    def test_every_business_of_the_table_takes_the_palette_the_table_says(self):
        for business, _main, _construct, now in TABLE:
            with self.subTest(business):
                self.assertEqual(VP.identify(brief(business))['palette_category'], now)

    def test_a_near_word_lends_the_palette_and_names_no_business(self):
        for business, main, _construct, now in TABLE:
            if now != main:
                with self.subTest(business):
                    got = VP.identify(brief(business))
                    self.assertEqual((got['category'], got['found']), (None, 'nearest'))

    def test_the_common_ones_that_took_the_lawyers_look_have_their_family_now(self):
        for business, family in (('פיצרייה', 'restaurants'), ('גלידרייה', 'cafes'), ('בר יין', 'alcohol'), ('פאב', 'alcohol'),
                                 ('סלון כלות', 'fashion'), ('משתלה', 'furniture_interior'), ('חנות חיות', 'vets'), ('אופטיקה', 'clinics_physio'),
                                 ('דולה', 'clinics_physio'), ('מדריכת הנקה', 'clinics_physio'), ('יועצת שינה', 'clinics_physio'),
                                 ('יועץ משכנתאות', 'accountants'), ('מכבסה', 'renovation'), ('שליחויות', 'moving')):
            with self.subTest(business):
                self.assertEqual(VP.identify(brief(business))['palette_category'], family)

    def test_a_business_no_family_fits_stays_neutral(self):
        for business in NO_FAMILY:
            with self.subTest(business):
                self.assertEqual(VP.identify(brief(business))['palette_category'], VP.NO_SIGNAL)

    def test_a_near_word_inside_another_word_lends_nothing(self):
        # "ברים" (bars) was left out: with the ש prefix it is "שברים" (fractures); a bar mitzvah is no bar
        for text in ('בלוג על שברים בעצמות', 'אתר לחברים של הקהילה', 'אולם לבר מצווה'):
            with self.subTest(text):
                self.assertNotEqual(VP.identify(text)['palette_category'], 'alcohol')

    def test_lawyers_look_counts_before_and_now(self):
        self.assertEqual(sum(1 for r in TABLE if r[1] == VP.NO_SIGNAL), 35)
        self.assertEqual(sum(1 for b, *_ in TABLE if VP.identify(brief(b))['palette_category'] == VP.NO_SIGNAL), 16)


class TheNeutralProposal(unittest.TestCase):
    def test_it_has_every_role_and_variant_and_passes_the_contrast_checks_of_every_palette(self):
        p = PROPOSALS['neutral']
        data = {'palettes': {'neutral': {k: v for k, v in p.items() if k != 'direction'}}, 'categories': {}}
        VP.check(data, [])                                                    # the shape, the variants and WCAG AA, as vertical_palettes.json
        self.assertEqual(VP.contrast_findings('neutral', p), {})

    def test_it_is_no_navy_and_gold(self):
        counsel = VP.load()['palettes']['counsel']
        for role in VP.ROLES:
            self.assertNotEqual(PROPOSALS['neutral'][role], counsel[role])

    def test_it_is_not_switched_on(self):
        self.assertEqual(VP.NO_SIGNAL, 'lawyers')
        self.assertNotIn('neutral', VP.load()['palettes'])
        from omni_prod.section_library import DIRECTIONS
        self.assertNotIn('neutral', DIRECTIONS['palettes'])
        self.assertIn(PROPOSALS['neutral']['direction']['direction'], DIRECTIONS['directions'])


if __name__ == '__main__':
    unittest.main()
