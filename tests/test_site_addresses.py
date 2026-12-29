"""A link is the customer's when its host and path are one he wrote (not a piece of a longer one), and the hours read from his
text never start with the last letter of the word before them. No network, no paid call."""
from __future__ import annotations

import unittest

from omni_prod.site_content import facts as Fx
from omni_prod.site_content import full_page as FP

FILL = ('סטודיו קטן לצילום עם אנשים שאוהבים לעבוד לכל מי שמגיע אלינו מקרוב ומרחוק ונשאר עוד קצת אחרי הצילום ' * 2)
SHELL = ('<!doctype html><html lang="he" dir="rtl"><head><meta name="viewport" content="width=device-width, initial-scale=1">'
         f'<title>ט</title></head><body><main><p>{FILL}</p>%s</main></body></html>')
SAID = 'אתר לסטודיו. אינסטגרם: https://instagram.com/studio_x/ . טלפון 03-5551234.'


def refused(href: str) -> bool:
    canon = FP.canon_of(SAID, wa=None, year='2026', domain=None)
    return any(f.startswith('a link to an address') for f in FP.page_findings(SHELL % f'<a href="{href}">עקבו</a>', canon))


class Addresses(unittest.TestCase):
    def test_the_address_he_wrote_passes_in_its_usual_forms(self):
        for href in ('https://www.instagram.com/studio_x/', 'https://instagram.com/studio_x', 'HTTPS://Instagram.com/studio_x'):
            self.assertFalse(refused(href), href)

    def test_a_piece_of_it_or_another_path_is_not_his(self):
        for href in ('https://instagram.com/studio', 'https://instagram.com', 'https://instagram.com/studio_x/shop',
                     'https://instagram.com.evil.example/studio_x', 'https://evil.example/https://instagram.com/studio_x'):
            self.assertTrue(refused(href), href)


class Hours(unittest.TestCase):
    def test_the_last_letter_of_a_word_is_not_a_day(self):
        self.assertEqual(Fx.fact_sheet('אתר למסעדה. פתוח 12:00-23:00 כל יום. טלפון 03-5551234').hours, ['12:00-23:00'])

    def test_a_day_letter_of_its_own_is_kept(self):
        self.assertEqual(Fx.fact_sheet('אתר למסעדה. ו\' 9:00-14:00. טלפון 03-5551234').hours, ['ו\' 9:00-14:00'])


if __name__ == '__main__':
    unittest.main()
