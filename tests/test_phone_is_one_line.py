"""A phone is written on one line (warehouse 122, found by tests/test_name_asked_once.py on the P2a change).

Root: fact_canon._PHONE allowed any white space, line breaks included, between the digits of a phone. The customer's phone line
"טלפון 03-5550000" followed by a line that starts with a digit ("1 רק הטלפון שלי מופיע באתר", a numbered answer) was read as ONE
12-digit span that parse_phone refused, so a phone the customer had stated was reported missing and asked again.
"""
import unittest

from omni_prod import fact_canon as F
from omni_prod import page_requirements as PR


class APhoneIsOneLine(unittest.TestCase):
    TEXT = 'למספרה שלי, "תספורת טובה" בחולון, טלפון 03-5550000\n1 רק הטלפון שלי מופיע באתר'

    def test_a_number_on_the_next_line_is_not_part_of_the_phone(self):
        self.assertEqual([m.group(0).strip() for m in F._PHONE.finditer(self.TEXT)], ['03-5550000'])

    def test_the_stated_phone_is_read_so_it_is_not_asked_again(self):
        self.assertEqual(PR._fact_has(self.TEXT, 'phone'), '03-5550000')

    def test_a_phone_written_with_spaces_or_dashes_on_one_line_is_still_read(self):
        for text in ('טלפון 03 555 0000', 'טלפון 03-555-0000', 'טלפון\u00a003-5550000', 'call 054 123 4567'):
            with self.subTest(text):
                self.assertTrue(PR._fact_has(text, 'phone'), text)


    def test_any_unicode_space_inside_a_phone_is_a_space_but_a_line_break_is_not(self):
        for gap in ('\u2009', '\u200a', '\u202f', '\u3000', '\u2003'):
            with self.subTest(gap=gap.encode('unicode_escape')):
                self.assertTrue(PR._fact_has(f'טלפון 03{gap}555{gap}0000', 'phone'))
        for brk in ('\u2028', '\r', '\x0b'):
            with self.subTest(brk=brk.encode('unicode_escape')):
                self.assertEqual([m.group(0) for m in F._PHONE.finditer(f'טלפון 03-5550000{brk}1 רק')], ['03-5550000'])


if __name__ == '__main__':
    unittest.main()
