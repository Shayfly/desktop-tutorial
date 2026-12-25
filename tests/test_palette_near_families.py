"""Near words for common Israeli businesses that took the lawyers' look (2026-12-25, the orchestrator, from the table of #1006: about 35 of 55
common businesses took vertical_palettes.NO_SIGNAL, the lawyers' palette, by the name of neutral). The existing "near" mechanism and nothing new: a
near word LENDS its family's palette and never names the business (identify()['category'] is main's for every row), its questions or its sections.
A business no family fits stays neutral; for them a truly neutral look is proposed in omni_prod/palette_proposals.json and NOT switched on.
After the review of #1007: no word that lends the counsel palette (mortgage), no word with a second sense (pub, bare אופטיקה, כלות, couriers), and
the first in the brief decides between a near word and a construct form.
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
    ('יועץ משכנתאות', 'lawyers', 'lawyers', 'lawyers'),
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
    ('אופטיקה', 'lawyers', 'lawyers', 'lawyers'),
    ('מכבסה', 'lawyers', 'lawyers', 'renovation'),
    ('ניקיון משרדים', 'renovation', 'renovation', 'renovation'),
    ('גנן', 'renovation', 'renovation', 'renovation'),
    ('הדברה', 'renovation', 'renovation', 'renovation'),
    ('שליחויות', 'lawyers', 'lawyers', 'lawyers'),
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
             'מעבדת מחשבים', 'טכנאי מחשבים', 'שמאי רכב', 'מורה פרטי', 'שיעורי פסנתר', 'בית כנסת', 'חנות ספרים', 'שליחויות')
# the near words this change adds, by family (the review of #1007: none lends the counsel palette, which a business takes with no word at all)
ADDED = {'alcohol': ('בר יין', 'פאב', 'פאבים', 'בר קוקטיילים', 'wine bar'), 'restaurants': ('פיצרייה', 'פיצריות'),
         'cafes': ('גלידרייה', 'גלידריות'),
         'clinics_physio': ('חנות אופטיקה', 'אופטיקאי', 'דולה', 'יועצת הנקה', 'מדריכת הנקה', 'יועצת שינה'),
         'vets': ('חנות חיות', 'מזון לחיות'), 'renovation': ('מכבסה', 'ניקוי יבש'), 'fashion': ('סלון כלות', 'bridal'),
         'furniture_interior': ('משתלה', 'משתלות', 'עציצים')}
# briefs that only mention a near word's letters or a sense of it that is no business of its family: none may lend that family
NOT_THE_FAMILY = (('בלוג על שברים בעצמות', 'alcohol'), ('אתר לחברים של הקהילה', 'alcohol'), ('אולם לבר מצווה', 'alcohol'),
                  ('מערכת pub sub לשרתים', 'alcohol'), ('קורס אופטיקה לסטודנטים לפיזיקה', 'clinics_physio'),
                  ('אתר לחברת שליחויות', 'moving'), ('בלוג על כלות וחמות', 'fashion'), ('יועץ משכנתאות עצמאי', 'accountants'),
                  ('אתר על ציפורים בחנות חיה', 'vets'))
# (brief, palette_category): the first in the brief decides, a near word or a construct form; at the same place the longer wins
FIRST_DECIDES = (('אתר למסעדת דגים ובר יין', 'restaurants'), ('אתר לבר יין ומסעדת דגים', 'alcohol'),
                 ('אתר למספרת כלות', 'hair_salons'), ('אתר למספרת כלבים', 'vets'), ('אתר לפיצרייה ומסעדת דגים', 'restaurants'))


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
                                 ('סלון כלות', 'fashion'), ('משתלה', 'furniture_interior'), ('חנות חיות', 'vets'), ('חנות אופטיקה', 'clinics_physio'),
                                 ('דולה', 'clinics_physio'), ('מדריכת הנקה', 'clinics_physio'), ('יועצת שינה', 'clinics_physio'),
                                 ('מכבסה', 'renovation')):
            with self.subTest(business):
                self.assertEqual(VP.identify(brief(business))['palette_category'], family)

    def test_a_business_no_family_fits_stays_neutral(self):
        for business in NO_FAMILY:
            with self.subTest(business):
                self.assertEqual(VP.identify(brief(business))['palette_category'], VP.NO_SIGNAL)

    def test_a_near_word_inside_another_word_or_in_another_sense_lends_nothing(self):
        # "ברים" (bars) was left out: with the ש prefix it is "שברים" (fractures); a bar mitzvah is no bar; "pub" is also pub/sub;
        # bare "אופטיקה" is also the physics; couriers are no movers; "כלות" are also brides and daughters-in-law
        for text, family in NOT_THE_FAMILY:
            with self.subTest(text):
                self.assertNotEqual(VP.identify(text)['palette_category'], family)

    def test_the_first_in_the_brief_decides_between_a_near_word_and_a_construct_form(self):
        for text, family in FIRST_DECIDES:
            with self.subTest(text):
                got = VP.identify(text)
                self.assertEqual((got['category'], got['palette_category']), (None, family))

    def test_every_added_word_is_declared_once_and_lends_a_palette_other_than_counsel(self):
        near, categories = VP.load()['near'], VP.load()['categories']
        every = [w for words in near.values() for w in words]
        for family, words in ADDED.items():
            for word in words:
                with self.subTest(word):
                    self.assertIn(word, near[family])
                    self.assertEqual(every.count(word), 1)
                    self.assertNotEqual(categories[family]['palette'], categories[VP.NO_SIGNAL]['palette'])
                    self.assertEqual(VP.identify(f'אתר ל{word}')['palette_category'], family)

    def test_counsel_look_counts_before_and_now(self):
        palette = lambda category: VP.load()['categories'][category]['palette']     # noqa: E731
        counsel = palette(VP.NO_SIGNAL)
        self.assertEqual(sum(1 for r in TABLE if r[1] == VP.NO_SIGNAL), 35)
        self.assertEqual(sum(1 for r in TABLE if palette(r[1]) == counsel), 36)
        self.assertEqual(sum(1 for b, *_ in TABLE if VP.identify(brief(b))['palette_category'] == VP.NO_SIGNAL), 19)
        self.assertEqual(sum(1 for b, *_ in TABLE if palette(VP.identify(brief(b))['palette_category']) == counsel), 20)


def hsl(colour: str) -> tuple:
    """(hue in degrees, saturation, lightness) of a #rrggbb colour."""
    import colorsys
    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, s, l


def is_navy(colour: str) -> bool:
    h, s, l = hsl(colour)
    return 195 <= h <= 250 and s >= 0.3 and l <= 0.45


def is_gold(colour: str) -> bool:
    h, s, l = hsl(colour)
    return 20 <= h <= 55 and s >= 0.55


class TheNeutralProposal(unittest.TestCase):
    def test_it_has_every_role_and_variant_and_passes_the_contrast_checks_of_every_palette(self):
        p = PROPOSALS['neutral']
        data = {'palettes': {'neutral': {k: v for k, v in p.items() if k != 'direction'}}, 'categories': {}}
        VP.check(data, [])                                                    # the shape, the variants and WCAG AA, as vertical_palettes.json
        self.assertEqual(VP.contrast_findings('neutral', p), {})

    def test_the_navy_and_gold_test_knows_counsel(self):
        counsel = VP.load()['palettes']['counsel']
        self.assertTrue(is_navy(counsel['primary']))
        self.assertTrue(is_gold(counsel['accent']))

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
