"""The construct form of a catalogue word names its category (2026-12-25, the orchestrator, from the review of #999: "מסעדת דגים" named no
category, so the owner's fish restaurant took the neutral palette, the lawyers' look). A rule, not a word list: the final ה of a one-word feminine
catalogue word read as ת (vertical_palettes.construct_form), followed by the noun it binds; only words the catalogue has. Mutations:
tests/negative_controls/palette_construct_form.json."""
from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import vertical_palettes as VP

ROOT = Path(__file__).resolve().parent.parent

# (business, palette_category before this change (main d0b8c34a), palette_category now): "אתר ל<business> בתל אביב". The lawyers' palette is the
# neutral one (VP.NO_SIGNAL): a brief that names nothing the catalogue knows.
TABLE = [
    ('מסעדת דגים', 'lawyers', 'restaurants'),
    ('מסעדת שף', 'lawyers', 'restaurants'),
    ('מסעדת בשרים', 'lawyers', 'restaurants'),
    ('מאפיית לחם', 'lawyers', 'bakeries'),
    ('קונדיטוריית בוטיק', 'bakeries', 'bakeries'),
    ('מעדניית גבינות', 'delis', 'delis'),
    ('מספרת גברים', 'lawyers', 'hair_salons'),
    ('קליניקת פיזיותרפיה', 'clinics_physio', 'clinics_physio'),
    ('הובלת דירות', 'lawyers', 'moving'),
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
    ('מספרת כלבים', 'vets', 'hair_salons'),
    ('פיצרייה', 'lawyers', 'lawyers'),
    ('גלידרייה', 'lawyers', 'lawyers'),
    ('שווארמה', 'restaurants', 'restaurants'),
    ('פלאפל', 'restaurants', 'restaurants'),
    ('חומוסייה', 'restaurants', 'restaurants'),
    ('בר יין', 'lawyers', 'lawyers'),
    ('פאב', 'lawyers', 'lawyers')
]


def brief(business: str) -> str:
    return f'אתר ל{business} בתל אביב'


def without_construct(entry):
    return [(w, False) for w in entry['words']]


class TheRule(unittest.TestCase):
    def test_the_final_he_of_a_feminine_word_reads_as_tav(self):
        self.assertEqual(VP.construct_form('מסעדה'), 'מסעדת')
        self.assertEqual(VP.construct_form('מספרה'), 'מספרת')
        self.assertEqual(VP.construct_form('מאפייה'), 'מאפיית')
        self.assertEqual(VP.construct_form('קונדיטוריה'), 'קונדיטוריית')     # a final יה after a consonant doubles the yod
        self.assertEqual(VP.construct_form('מאפיה'), 'מאפיית')

    def test_no_construct_for_a_masculine_word_a_phrase_or_a_word_not_ending_in_he(self):
        for word in ('קפה', 'גורמה', 'מרפאה וטרינרית', 'אטליז', 'restaurant', 'مطعم', 'בה'):
            with self.subTest(word):
                self.assertIsNone(VP.construct_form(word))

    def test_only_words_the_catalogue_has(self):
        for slug, entry in VP.load()['categories'].items():
            for word, construct in VP.words_of(entry):
                if construct:
                    self.assertIn(word, [VP.construct_form(w) for w in entry['words']], slug)

    def test_a_construct_form_names_its_category_with_any_prefix_and_a_quoted_name(self):
        for text, slug in (('מסעדת דגים ביפו', 'restaurants'), ('אתר למסעדת שף בתל אביב', 'restaurants'), ('והמסעדת בשרים', 'restaurants'),
                           ('מסעדת "הדג"', 'restaurants'), ('מסעדת ״הדג״', 'restaurants'), ('מאפיית לחם', 'bakeries'),
                           ('קונדיטוריית בוטיק', 'bakeries'), ('במספרת הכפר', 'hair_salons'), ('הובלת דירות', 'moving'),
                           ('קליניקת שיניים', 'clinics_physio'), ('מסעדת שמן זית', 'restaurants')):
            with self.subTest(text):
                self.assertEqual(VP.category_of(text), slug)

    def test_a_verb_that_looks_like_a_construct_form_names_nothing(self):
        for text in ('היא מספרת שהעסק פתוח', 'היא מספרת שאנחנו', 'היא מספרת על העסק', 'מספרת.', 'החברה גורמת לשינוי', 'הלקוחה מספרת לנו'):
            with self.subTest(text):
                self.assertIsNone(VP.category_of(text))


class TheTable(unittest.TestCase):
    def test_every_business_of_the_table_takes_the_palette_the_table_says(self):
        for business, _before, now in TABLE:
            with self.subTest(business):
                self.assertEqual(VP.identify(brief(business))['palette_category'], now)

    def test_without_the_construct_form_the_table_is_main_s(self):
        with mock.patch.object(VP, 'words_of', without_construct):
            for business, before, _now in TABLE:
                with self.subTest(business):
                    self.assertEqual(VP.identify(brief(business))['palette_category'], before)

    def test_the_construct_forms_fix_the_restaurants_bakeries_salons_and_movers_that_took_the_neutral_look(self):
        fixed = sorted(b for b, before, _now in TABLE if before == VP.NO_SIGNAL and VP.identify(brief(b))['palette_category'] != VP.NO_SIGNAL)
        self.assertEqual(fixed, sorted(['מסעדת דגים', 'מסעדת שף', 'מסעדת בשרים', 'מאפיית לחם', 'מספרת גברים', 'הובלת דירות']))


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
    def test_no_text_of_the_test_set_that_names_a_category_today_changes_it(self):
        texts = corpus()
        with mock.patch.object(VP, 'words_of', without_construct):
            before = {t: VP.category_of(t) for t in texts}
        named = {t: c for t, c in before.items() if c}
        self.assertGreater(len(named), 400)                                       # the test set names hundreds of categories today
        changed = {t[:80]: (c, VP.category_of(t)) for t, c in named.items() if VP.category_of(t) != c}
        self.assertEqual(changed, {})


if __name__ == '__main__':
    unittest.main()
