"""The business name without the quotes that wrap it (2026-12-25, the orchestrator's review of the restaurant screenshots: the header said
"מלח ורשת" with its quotes). Only one pair around the WHOLE name goes; quotes inside a name stay. Through the real canon and the real fact
sheet. Mutations: tests/negative_controls/fact_canon_name_quotes.json."""
import unittest

from omni_prod import fact_canon as F
from omni_prod.site_content import facts as Fx


def sheet_name(declared: str) -> str:
    return Fx.fact_sheet(f'אתר תדמית למסעדה ביפו. שם העסק: {declared}. טלפון: 03-9000000.\n').name


class TheDeclaredName(unittest.TestCase):
    def test_quotes_around_the_whole_name_are_not_part_of_it(self):
        for declared in ('"מלח ורשת"', '״מלח ורשת״', '“מלח ורשת”', "'מלח ורשת'"):
            with self.subTest(declared):
                self.assertEqual(sheet_name(declared), 'מלח ורשת')
                self.assertEqual(sorted(F.build_canon(f'שם העסק: {declared}. טלפון: 03-9000000').values('name')), ['מלח ורשת'])

    def test_quotes_inside_a_name_stay(self):
        self.assertEqual(sheet_name('מסעדת "הדג"'), 'מסעדת "הדג"')
        self.assertEqual(sheet_name('"הדג" של יפו'), '"הדג" של יפו')

    def test_quotes_that_open_and_close_two_names_are_not_one_pair(self):
        self.assertEqual(F.unwrap_name('"א" ו"ב"'), '"א" ו"ב"')
        self.assertEqual(F.unwrap_name('""'), '""')
        self.assertEqual(F.unwrap_name('"מלח ורשת'), '"מלח ורשת')

    def test_a_name_with_no_quotes_is_as_it_was(self):
        self.assertEqual(sheet_name('מלח ורשת'), 'מלח ורשת')


if __name__ == '__main__':
    unittest.main()
