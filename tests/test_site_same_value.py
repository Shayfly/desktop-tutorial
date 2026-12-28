"""The page may write the customer's own date or price another way, and may count its own pictures; a different value stays refused
(site_content/same_value.py, through the gate's page_findings). No network, no paid call."""
from __future__ import annotations

import unittest

from omni_prod.site_content import full_page as FP
from omni_prod.site_content import same_value as SV

FILL = ('מסעדה קטנה עם אוכל טוב ואנשים שאוהבים לבשל לכל מי שמגיע אלינו מקרוב ומרחוק ונשאר עוד קצת אחרי הקינוח ' * 2)
SHELL = ('<!doctype html><html lang="he" dir="rtl"><head><meta name="viewport" content="width=device-width, initial-scale=1">'
         f'<title>ט</title></head><body><main><p>{FILL}</p>%s</main></body></html>')

SAID = 'אתר לכנס הנדסה. הכנס ב-14.5.2027, מחיר כרטיס 250 ₪, חומוס 38 שח, לברק 118 ש"ח. מ-3/6/2027 עד 5/6/2027.'
SAME = ['14/05/2027', '14 במאי 2027', 'ב-14 במאי', '14.05.27', '2027-05-14', 'May 14, 2027', '3 עד 5 ביוני', '3–5 ביוני 2027',
        '250 שקלים', '250 ש״ח', '₪250', '38 ₪', '38 ש״ח', '118 ₪']
OTHER = ['15.5.2027', '14 ביוני 2027', '14 במאי 2028', '3 עד 6 ביוני', '251 ₪', '39 שח', '250 $', '14 ₪']


def canon(said=SAID):
    return FP.canon_of(said, wa=None, year='2026', domain=None)


def claims(body: str) -> list[str]:
    return [f for f in FP.page_findings(SHELL % body, canon()) if f.startswith('the page says')]


class TheSameValueInAnotherForm(unittest.TestCase):
    def test_the_customers_dates_and_prices_pass_however_they_are_written(self):
        for value in SAME:
            with self.subTest(value=value):
                self.assertEqual(claims(f'<p>פרטי הכנס: {value}</p>'), [])

    def test_a_different_date_or_price_is_refused(self):
        for value in OTHER:
            with self.subTest(value=value):
                left = SV.mask(f'פרטי הכנס: {value}', SAID)
                self.assertIn(value.split()[0].lstrip('₪'), left)
        for value in ('251 ₪', '15.5.2027', '14 ביוני 2027'):
            with self.subTest(gate=value):
                self.assertTrue(claims(f'<p>פרטי הכנס: {value}</p>'), value)

    def test_a_page_counting_its_own_pictures_is_no_claim_and_a_percentage_is(self):
        self.assertEqual(claims('<p>תמונה 2 מתוך 4</p>'), [])
        self.assertEqual(claims('<div data-slide="3"><p>תמונה</p></div>'), [])
        self.assertEqual(claims('<script>var a = "-100%"; var b = "50% 50%";</script>'), [])
        self.assertTrue(claims('<script>var a = "30%";</script>'))
        self.assertTrue(claims('<p>30% הנחה</p>'))


if __name__ == '__main__':
    unittest.main()
