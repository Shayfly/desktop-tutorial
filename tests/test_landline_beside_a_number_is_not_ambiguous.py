"""Warehouse 145 (rehearsal 46164574906, 2026-11-28): the customer's landline "03-5551234" was reported by the copy-quality
check as "number(s) that look like a phone but do not parse: 03-5551234 03 (LONG), 5551234 (AMBIGUOUS)".

Root cause: `fact_canon.page_phones` matches a span of digits and gaps, so "03-5551234" followed by a separate "03" (a
digit group on the page) is one 13-digit span, LONG. Its fallback tried only what follows each gap, never the landline
that comes before it; and the subscriber part "5551234" of the very number that parsed was reported as a second,
ambiguous number. `parse_phone("03-5551234")` itself was always right (landline +97235551234).

Real path: the real parse_phone and page_phones, which skills_runtime._invented_contact and site_content.validate call."""
import hashlib
import unittest

from omni_prod.fact_canon import page_phones, parse_phone

LANDLINE = '+97235551234'


class TheLandline(unittest.TestCase):
    def test_israeli_landline_prefixes_parse_as_landlines(self):
        for raw, e164 in (('03-5551234', LANDLINE), ('035551234', LANDLINE), ('+972-3-555-1234', LANDLINE),
                          ('02-6251234', '+97226251234'), ('04-8123456', '+97248123456'), ('08-9461234', '+97289461234'),
                          ('09-7721234', '+97297721234')):
            with self.subTest(raw=raw):
                got = parse_phone(raw)
                self.assertEqual((got.ok, got.e164, got.kind), (True, e164, 'landline'))

    def test_a_number_without_its_area_code_is_still_ambiguous_never_guessed(self):
        self.assertEqual(parse_phone('5551234').reason, 'AMBIGUOUS')


class ThePageShowingIt(unittest.TestCase):
    def test_a_landline_followed_by_a_digit_group_is_the_landline(self):
        for text in ('טלפון 03-5551234 03', 'סטודיו נשימה 03-5551234\n03', '03-5551234 03 5551234'):
            with self.subTest(text=text):
                shown, odd = page_phones(text)
                self.assertEqual((shown, odd), ({LANDLINE}, []))

    def test_the_subscriber_part_of_a_parsed_number_is_not_a_second_ambiguous_number(self):
        shown, odd = page_phones('03-5551234 | 5551234')
        self.assertEqual((shown, odd), ({LANDLINE}, []))

    def test_a_number_that_really_is_ambiguous_is_still_reported(self):
        shown, odd = page_phones('טלפון 5551234')
        self.assertEqual(shown, set())
        self.assertEqual(odd, ['5551234 (AMBIGUOUS)'])
        shown, odd = page_phones('03-5551234 וגם 7654321')                  # a different seven digits: not this number's tail
        self.assertEqual((shown, odd), ({LANDLINE}, ['7654321 (AMBIGUOUS)']))


class TwoNumbersInARow(unittest.TestCase):
    """Review of #719 (S3): the number after a parsed head is a number of its own and must reach the truth gate."""

    def test_a_second_phone_right_after_a_real_one_is_not_lost(self):
        for text, want in (('טלפון 03-5551234 04-5551234', {LANDLINE, '+97245551234'}),
                           ('054-1234567 03-5551234', {'+972541234567', LANDLINE}),
                           ('03-5551234 054-1234567 04-5551234', {LANDLINE, '+972541234567', '+97245551234'})):
            with self.subTest(text=text):
                self.assertEqual(page_phones(text), (want, []))

    def test_an_unreadable_number_after_a_real_one_is_still_reported(self):
        shown, odd = page_phones('03-5551234 7654321')
        self.assertEqual((shown, odd), ({LANDLINE}, ['7654321 (AMBIGUOUS)']))

    def test_arabic_indic_digits_of_the_same_subscriber_part_are_not_a_second_number(self):
        self.assertEqual(page_phones('03-5551234 | ٥٥٥١٢٣٤'), ({LANDLINE}, []))


class TheProductionRow(unittest.TestCase):
    """The advisory line the production rehearsal 46164574906 printed (read-only, from the job log of job 141039171250,
    2026-12-11); its fingerprint is pinned. Its two spans are what page_phones must now read."""
    LINE = ('advisory/static skill.copy_quality: number(s) that look like a phone but do not parse: '
            '03-5551234 03 (LONG), 5551234 (AMBIGUOUS)')
    FINGERPRINT = '2d0433a4c58fd9f22cb668e6d33015210621c4403304e4d5d8ac8b43af6bec72'

    def test_the_fingerprint_is_the_production_line(self):
        self.assertEqual(hashlib.sha256(self.LINE.encode()).hexdigest(), self.FINGERPRINT)

    def test_the_spans_the_production_run_could_not_parse_are_the_landline(self):
        spans = [part.rsplit(' (', 1)[0] for part in self.LINE.split('parse: ', 1)[1].split(', ')]
        self.assertEqual(spans, ['03-5551234 03', '5551234'])
        self.assertEqual(page_phones(' | '.join(spans)), ({LANDLINE}, []))
        self.assertEqual(page_phones(spans[0]), ({LANDLINE}, []))


if __name__ == '__main__':
    unittest.main()
