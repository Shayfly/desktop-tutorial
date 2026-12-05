"""Review 2 of #647 (2026-12-04): a template's sample is never a fact, and never on the page.

B-1: parse_phone calls "054-0000000" DUMMY, page_phones skips DUMMY, so the truth gate (_invented_contact) stopped
     blocking a page that shows a template's sample number (main blocked it as an invented phone).
S-3: hours written in square brackets ("שעות פתיחה: [א'–ה' 8:00–17:00]") were still canon; the PR's own rule is that a
     value in brackets is never a fact, so it is a slot need and is not required on the page.
S-4: a handle the customer left as "[@kala.jaffa]" was kept off the page by a prompt line only; the page is now checked.
N-a: a real-looking phone in brackets is not called "a template sample"."""
import json
import unittest
from pathlib import Path

from omni_prod.fact_canon import (build_canon, fact_spans, gate_view, missing_needed, needs_in, page_dummy_phones,
                                  sample_handles, slot_needs)
from omni_prod.skills_runtime import _invented_contact

REQ = 'אתר לבית קפה בתל אביב. רוצים כפתור חיוג.'
PAGE = '<html><body><h1>קפה</h1>{}</body></html>'


def blocking(html, request=REQ):
    return [f for f in _invented_contact({'index.html': html}, {'request': request}) if f.severity == 'blocking']


class ASampleNumberOnThePageIsInvented(unittest.TestCase):
    ROWS = ('<p>התקשרו: 054-0000000</p>', '<p>טלפון 03-0000000</p>', '<a href="tel:+972500000000">התקשרו</a>',
            '<p>050-0000000</p>')

    def test_all_four_rows_block(self):
        for body in self.ROWS:
            found = blocking(PAGE.format(body))
            self.assertTrue(any('not in the approved request (invented)' in f.problem for f in found), body)

    def test_the_spans_are_reported_as_written(self):
        self.assertEqual(page_dummy_phones('התקשרו: 054-0000000 או 03-0000000'), ['054-0000000', '03-0000000'])

    def test_a_real_number_and_a_time_before_it_are_not_samples(self):
        self.assertEqual(page_dummy_phones('13:00    04-9999999 וגם 052-7654321'), [])

    def test_the_customers_real_number_still_passes(self):
        req = REQ + ' טלפון 052-7654321'
        found = blocking(PAGE.format('<a href="tel:+972527654321">052-7654321</a>'), req)
        self.assertFalse([f for f in found if 'invented' in f.problem])


class BracketedHoursAreASlotNotAFact(unittest.TestCase):
    TEXT = "בית קפה בתל אביב. שעות פתיחה: [א'–ה' 8:00–17:00]. כפתור חיוג."

    def test_no_canon_hours_and_no_span(self):
        canon = build_canon(self.TEXT)
        self.assertEqual((canon.values('hours'), canon.values('hours_day')), (set(), set()))
        self.assertEqual(fact_spans(self.TEXT), [])

    def test_it_is_a_slot_need(self):
        self.assertEqual(slot_needs(self.TEXT), {'hours': "[א'–ה' 8:00–17:00]"})
        self.assertIn('hours', needs_in(self.TEXT))
        self.assertIn('hours', missing_needed(self.TEXT, build_canon(self.TEXT)))

    def test_the_customer_is_asked_for_the_real_hours(self):
        lines = ' '.join(gate_view(self.TEXT, customer_text=self.TEXT)['lines'])
        self.assertIn("במקום שעות הפתיחה כתבתם [א'–ה' 8:00–17:00]", lines)

    def test_a_page_is_not_required_to_show_them(self):
        found = blocking(PAGE.format('<p>קפה טוב</p>'), self.TEXT)
        self.assertFalse([f for f in found if 'hours' in f.problem], found)

    def test_the_same_hours_outside_brackets_are_the_customers(self):
        text = "שעות פתיחה: א'–ה' 8:00–17:00"
        self.assertTrue(build_canon(text).values('hours'))
        self.assertTrue(build_canon(text).values('hours_day'))
        self.assertEqual(slot_needs(text), {})


class ASampleHandleOnThePageIsBlocked(unittest.TestCase):
    REQUEST = 'דף לקפה קלה ביפו. אינסטגרם [@kala.jaffa]. טלפון 052-7654321.'
    HANDLE_LINK = '<a href="https://www.instagram.com/kala.jaffa/">אינסטגרם @kala.jaffa</a><p>052-7654321</p>'

    def test_the_handles_only_in_brackets(self):
        self.assertEqual(sample_handles(self.REQUEST), ['kala.jaffa'])
        self.assertEqual(sample_handles(self.REQUEST + ' האינסטגרם שלי @kala.jaffa'), [])

    def test_a_page_that_links_or_shows_it_is_blocked(self):
        for body in (self.HANDLE_LINK, '<p>עקבו אחרינו @kala.jaffa</p>',
                     '<a href="https://instagram.com/kala.jaffa">IG</a>'):
            found = [f for f in blocking(PAGE.format(body), self.REQUEST) if 'template sample' in f.problem]
            self.assertEqual(len(found), 1, body)
            self.assertIn('@kala.jaffa', found[0].problem)

    def test_a_page_without_it_passes(self):
        found = [f for f in blocking(PAGE.format('<p>052-7654321</p>'), self.REQUEST) if 'template sample' in f.problem]
        self.assertEqual(found, [])

    def test_a_handle_the_customer_also_wrote_outside_brackets_is_theirs(self):
        request = self.REQUEST + ' האינסטגרם שלי @kala.jaffa'
        found = [f for f in blocking(PAGE.format(self.HANDLE_LINK), request) if 'template sample' in f.problem]
        self.assertEqual(found, [])

    def test_the_production_row(self):
        fx = json.loads((Path(__file__).parent / 'fixtures' / 'template_slots_2026_12_02.json').read_text('utf-8'))
        req = fx['builds'][0]['prompt']
        found = [f for f in blocking(PAGE.format(self.HANDLE_LINK), req) if 'template sample' in f.problem]
        self.assertEqual(len(found), 1)


class ARealLookingPhoneInBracketsIsNotCalledASample(unittest.TestCase):
    def test_wording(self):
        t = 'כפתור חיוג. טלפון: [052-7654321]'
        lines = ' '.join(gate_view(t, customer_text=t)['lines'])
        self.assertIn('בסוגריים מרובעים: [052-7654321]', lines)
        self.assertNotIn('וזו דוגמה מתבנית', lines)

    def test_a_sample_number_keeps_the_sample_wording(self):
        t = 'כפתור חיוג. טלפון: [050-0000000]'
        self.assertIn('וזו דוגמה מתבנית', ' '.join(gate_view(t, customer_text=t)['lines']))


if __name__ == '__main__':
    unittest.main()
