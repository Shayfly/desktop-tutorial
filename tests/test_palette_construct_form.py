"""The construct form of a catalogue word lends its category's palette (2026-12-25, the orchestrator, from the review of #999: "מסעדת דגים" named
no category, so the owner's fish restaurant took the neutral palette, the lawyers' look). A rule, not a word list: the final ה of a one-word
feminine catalogue word read as ת (vertical_palettes.construct_form), followed by the noun it binds. It lends the PALETTE, as a near word does, and
never names the business (identify()['category'] is main's for every text): a construct form can be a verb ("היא מספרת ש...") or a gerund
("הובלת צוותים"), and a named business brings its domain's questions and required sections (the separate review of 2026-12-25).
Mutations: tests/negative_controls/palette_construct_form.json."""
from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import vertical_palettes as VP

ROOT = Path(__file__).resolve().parent.parent

# (business, palette_category before this change, palette_category now) of "אתר ל<business> בתל אביב". The lawyers' palette is the neutral one
# (VP.NO_SIGNAL): the brief names nothing the catalogue knows. The business itself (identify()['category']) is the same before and after for every row.
TABLE = [
    ('מסעדת דגים', 'lawyers', 'restaurants'),
    ('מסעדת שף', 'lawyers', 'restaurants'),
    ('מסעדת בשרים', 'lawyers', 'restaurants'),
    ('מאפיית לחם', 'lawyers', 'bakeries'),
    ('קונדיטוריית בוטיק', 'bakeries', 'bakeries'),
    ('מעדניית גבינות', 'delis', 'delis'),
    ('מספרת גברים', 'lawyers', 'hair_salons'),
    ('קליניקת פיזיותרפיה', 'clinics_physio', 'clinics_physio'),
    ('הובלת דירות', 'lawyers', 'lawyers'),
    ('קוסמטיקת פנים', 'cosmetics', 'cosmetics'),
    ('סוכנות נסיעות', 'lawyers', 'lawyers'),
    ('מוסך', 'renovation', 'renovation'),
    ('חנות פרחים', 'furniture_interior', 'furniture_interior'),
    ('משתלה', 'lawyers', 'lawyers'),
    ('גן ילדים', 'lawyers', 'lawyers'),
    ('צהרון', 'lawyers', 'lawyers'),
    ('בית ספר לנהיגה', 'lawyers', 'lawyers'),
    ('מורה נהיגה', 'lawyers', 'lawyers'),
    ('מכון יופי', 'cosmetics', 'cosmetics'),
    ('סלון כלות', 'lawyers', 'lawyers'),
    ('חנות צעצועים', 'lawyers', 'lawyers'),
    ('חנות אופניים', 'lawyers', 'lawyers'),
    ('חנות טלפונים', 'lawyers', 'lawyers'),
    ('מעבדת מחשבים', 'lawyers', 'lawyers'),
    ('טכנאי מחשבים', 'lawyers', 'lawyers'),
    ('שמאי רכב', 'lawyers', 'lawyers'),
    ('סוכן ביטוח', 'accountants', 'accountants'),
    ('יועץ משכנתאות', 'lawyers', 'lawyers'),
    ('יועצת שינה', 'lawyers', 'lawyers'),
    ('דולה', 'lawyers', 'lawyers'),
    ('מדריכת הנקה', 'lawyers', 'lawyers'),
    ('פסיכולוגית', 'clinics_physio', 'clinics_physio'),
    ('קלינאית תקשורת', 'clinics_physio', 'clinics_physio'),
    ('מורה פרטי', 'lawyers', 'lawyers'),
    ('שיעורי פסנתר', 'lawyers', 'lawyers'),
    ('סטודיו ליוגה', 'personal_training', 'personal_training'),
    ('פילאטיס', 'personal_training', 'personal_training'),
    ('בית כנסת', 'lawyers', 'lawyers'),
    ('גלריה לאמנות', 'design_branding', 'design_branding'),
    ('חנות ספרים', 'lawyers', 'lawyers'),
    ('אופטיקה', 'lawyers', 'lawyers'),
    ('מכבסה', 'lawyers', 'lawyers'),
    ('ניקיון משרדים', 'renovation', 'renovation'),
    ('גנן', 'renovation', 'renovation'),
    ('הדברה', 'renovation', 'renovation'),
    ('שליחויות', 'lawyers', 'lawyers'),
    ('חנות חיות', 'lawyers', 'lawyers'),
    ('מספרת כלבים', 'vets', 'vets'),
    ('פיצרייה', 'lawyers', 'lawyers'),
    ('גלידרייה', 'lawyers', 'lawyers'),
    ('שווארמה', 'restaurants', 'restaurants'),
    ('פלאפל', 'restaurants', 'restaurants'),
    ('חומוסייה', 'restaurants', 'restaurants'),
    ('בר יין', 'lawyers', 'lawyers'),
    ('פאב', 'lawyers', 'lawyers')
]

# Briefs where the construct form is a verb, a narrator, a gerund or an abstract noun: the palette is main's (the separate review's probes)
NOT_A_BUSINESS = ('אתר לסופרת ילדים שמספרת סיפורים', 'מטפלת רגשית שמספרת סיפור אישי', 'המספרת הראשית של ההצגה', 'היא מספרת לך הכל',
                  'היא מספרת גם על', 'היא מספרת עם חיוך', 'היא מספרת שיש לה ניסיון', 'היא מספרת כמה', 'היא מספרת לא מעט', 'היא מספרת שהעסק פתוח',
                  'היא מספרת על העסק', 'הלקוחה מספרת לנו', 'מספרת.', 'החברה גורמת לשינוי', 'ייעוץ ארגוני: הובלת שינוי ותהליכים בחברות',
                  'אתר למאמנת מנהלים, הובלת צוותים וניהול', 'מורת דרך: הובלת טיולים בגליל', 'מסעדת 2000', 'מספרתגברים')


def brief(business: str) -> str:
    return f'אתר ל{business} בתל אביב'


def main_identify(text: str) -> dict:
    """identify() as main has it: no construct form."""
    with mock.patch.object(VP, 'construct_category', lambda text: None):
        return VP.identify(text)


class TheRule(unittest.TestCase):
    def test_the_final_he_of_a_feminine_word_reads_as_tav(self):
        self.assertEqual(VP.construct_form('מסעדה'), 'מסעדת')
        self.assertEqual(VP.construct_form('מספרה'), 'מספרת')
        self.assertEqual(VP.construct_form('מאפייה'), 'מאפיית')
        self.assertEqual(VP.construct_form('קונדיטוריה'), 'קונדיטוריית')     # a final יה after a consonant doubles the yod
        self.assertEqual(VP.construct_form('מאפיה'), 'מאפיית')

    def test_no_construct_for_a_masculine_word_a_gerund_an_abstract_noun_a_phrase_or_a_word_not_ending_in_he(self):
        for word in ('קפה', 'גורמה', 'הובלה', 'אסתטיקה', 'מרפאה וטרינרית', 'אטליז', 'restaurant', 'مطعم', 'בה'):
            with self.subTest(word):
                self.assertIsNone(VP.construct_form(word))

    def test_only_words_the_catalogue_has(self):
        for slug, entry in VP.load()['categories'].items():
            for word in VP.construct_words(entry):
                self.assertIn(word, [VP.construct_form(w) for w in entry['words']], slug)
                self.assertNotIn(word, entry['words'], slug)

    def test_a_construct_form_lends_its_palette_and_names_no_business(self):
        for text, slug in (('מסעדת דגים ביפו', 'restaurants'), ('אתר למסעדת שף בתל אביב', 'restaurants'), ('ובמסעדת בשרים', 'restaurants'),
                           ('מסעדת "הדג"', 'restaurants'), ('מסעדת ״הדג״', 'restaurants'), ('מסעדת «הדג»', 'restaurants'),
                           ('מסעדת־דגים', 'restaurants'), ('מסעדת-דגים', 'restaurants'), ('מאפיית לחם', 'bakeries'),
                           ('קונדיטוריית בוטיק', 'bakeries'), ('במספרת הכפר', 'hair_salons'), ('מסעדת שמן זית', 'restaurants')):
            with self.subTest(text):
                got = VP.identify(text)
                self.assertEqual((got['category'], got['palette_category'], got['found']), (None, slug, 'nearest'))
                self.assertEqual(VP.construct_category(text), slug)

    def test_a_verb_a_narrator_or_a_gerund_lends_nothing(self):
        for text in NOT_A_BUSINESS:
            with self.subTest(text):
                self.assertIsNone(VP.construct_category(text))
                self.assertEqual(VP.identify(text), main_identify(text))

    def test_a_declared_near_phrase_beats_the_construct_form(self):
        got = VP.identify(brief('מספרת כלבים'))                                 # vertical_palettes.json near.vets: a dog groomer
        self.assertEqual((got['category'], got['palette_category']), (None, 'vets'))

    def test_a_category_the_brief_names_beats_the_construct_form(self):
        self.assertEqual(VP.identify('קליניקת שיניים')['category'], 'dental')
        self.assertEqual(VP.identify('מסעדת דגים ליד המספרה')['palette_category'], 'hair_salons')    # a named word wins wherever it stands


class TheTable(unittest.TestCase):
    def test_every_business_of_the_table_takes_the_palette_the_table_says(self):
        # a row the construct form decides takes its palette; any other row is what the rest of identify() says, construct form or not (the
        # near words may grow: tests/test_palette_near_families.py)
        for business, _before, now in TABLE:
            with self.subTest(business):
                if VP.construct_category(brief(business)) and main_identify(brief(business))['found'] == 'none':
                    self.assertEqual(VP.identify(brief(business))['palette_category'], now)
                else:
                    got, main = VP.identify(brief(business)), main_identify(brief(business))
                    self.assertEqual((got['category'], got['palette_category']), (main['category'], main['palette_category']))

    def test_without_the_construct_form_the_table_is_main_s(self):
        for business, before, _now in TABLE:
            if VP.construct_category(brief(business)):
                with self.subTest(business):
                    self.assertEqual(main_identify(brief(business))['palette_category'], before)

    def test_the_construct_forms_fix_the_restaurants_bakeries_and_salons_that_took_the_neutral_look(self):
        fixed = sorted(b for b, before, _now in TABLE if before == VP.NO_SIGNAL and VP.construct_category(brief(b))
                       and VP.identify(brief(b))['palette_category'] != VP.NO_SIGNAL)
        self.assertEqual(fixed, sorted(['מסעדת דגים', 'מסעדת שף', 'מסעדת בשרים', 'מאפיית לחם', 'מספרת גברים']))

    def test_no_business_of_the_table_is_named_differently(self):
        for business, _before, _now in TABLE:
            with self.subTest(business):
                self.assertEqual(VP.identify(brief(business))['category'], main_identify(brief(business))['category'])


def corpus() -> list:
    """Every Hebrew string of 30 characters or more in the tests and their fixtures: the briefs, pages and texts the test set holds."""
    texts = set()
    for f in sorted((ROOT / 'tests').glob('*.py')):
        try:
            tree = ast.parse(f.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) >= 30 and re.search('[\u05d0-\u05ea]', n.value):
                texts.add(n.value)

    def walk(o):
        if isinstance(o, str):
            if len(o) >= 30 and re.search('[\u05d0-\u05ea]', o):
                texts.add(o)
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for f in sorted((ROOT / 'tests' / 'fixtures').rglob('*.json')):
        try:
            walk(json.loads(f.read_text(encoding='utf-8')))
        except (ValueError, UnicodeDecodeError):
            continue
    return sorted(texts)


class TheTestSet(unittest.TestCase):
    def test_no_text_of_the_test_set_changes_its_business_and_a_palette_changes_only_to_its_construct_form(self):
        texts = corpus()
        self.assertGreater(len(texts), 2000)
        named = changed = 0
        for t in texts:
            got, main = VP.identify(t), main_identify(t)
            self.assertEqual(got['category'], main['category'], t[:80])         # the business is never named by a construct form
            named += bool(main['category'])
            if got['palette_category'] != main['palette_category']:
                changed += 1
                self.assertEqual(got['palette_category'], VP.construct_category(t), t[:80])
                self.assertEqual(main['found'], 'none', t[:80])                 # only a brief that took the neutral look changes
        self.assertGreater(named, 400)
        self.assertLess(changed, 40, changed)


if __name__ == '__main__':
    unittest.main()
