"""Round 4 review of #647 (2026-12-04), S-2 and N-1: a price, a date, a range or a company id is no phone.

S-2: the bracket branch of slot_needs asked for a phone when ANY digits sat in brackets ("מחירים [100-200 ₪]", "[1.12.2026]",
     "[2025-2026]", "ח.פ. [515555555]"): the customer was told "you wrote [100-200 ₪] instead of a phone". It now needs a
     phone that parses, or a sample number.
N-1: a lone 0 split from the rest ("0 - 20000000", "0 | 10000000" from a table, "0.5 - 10.000.000") was read as the 0 of a
     local number whose subscriber part is zeros, and the truth gate blocked a visitor counter as an invented contact."""
import unittest

from omni_prod.fact_canon import build_canon, gate_view, needs_in, page_dummy_phones, sample_phone_shape, slot_needs
from omni_prod.skills_runtime import _invented_contact

REQ = 'אתר תדמית לבית קפה ביפו. טלפון 03-5551234.'


def invented(body):
    return [f for f in _invented_contact({'index.html': '<html><body><h1>קפה</h1>' + body + '</body></html>'},
                                         {'request': REQ, 'canon': build_canon(REQ)})
            if f.severity == 'blocking' and '(invented)' in f.problem]


class ANumberInBracketsIsAPhoneNeedOnlyWhenItIsAPhone(unittest.TestCase):
    NOT_PHONES = ('אתר לסטודיו. מחירים [100-200 ₪] לשיעור.', 'אתר לאירוע [1.12.2026].', 'קולקציית חורף [2025-2026].',
                  'אתר לחנות. ח.פ. [515555555].', 'אתר. תקציב 0 - 10000000 צפיות.', 'אתר. טווח [0 - 20000000]')

    def test_no_phone_need_and_no_question(self):
        for t in self.NOT_PHONES:
            self.assertEqual(slot_needs(t), {}, t)
            self.assertNotIn('phone', needs_in(t), t)
            v = gate_view(t, customer_text=t)
            self.assertEqual(v['missing_needed'], [], t)
            self.assertNotIn('במקום מספר הטלפון', ' '.join(v['lines']), t)

    def test_a_phone_in_brackets_is_still_the_slot(self):
        self.assertEqual(slot_needs('טלפון: [052-7654321]'), {'phone': '[052-7654321]'})
        self.assertEqual(slot_needs('טלפון: [050-0000000]'), {'phone': '[050-0000000]'})
        self.assertEqual(slot_needs('טלפון: [+972-3-0000000]'), {'phone': '[+972-3-0000000]'})


class ALoneZeroIsNoTrunkPrefix(unittest.TestCase):
    ROWS = ('<table><tr><td>0</td><td>10000000</td></tr></table>', '<p>טווח צפיות: 0 - 20000000</p>',
            '<p>0 – 20 000 000 צפיות</p>', '<p>0.5 - 10.000.000 ₪</p>', '<p>מחיר 0 50000000</p>', '<p>ת.ז. 0 10000000</p>',
            '<p>0-3 0000000</p>')

    def test_the_truth_gate_does_not_block_them(self):
        for body in self.ROWS:
            self.assertEqual(invented(body), [], body)

    def test_the_shape(self):
        for raw in ('0 50000000', '0 - 20000000', '0  10000000', '0.5 - 10.000.000', '0-3 0000000'):
            self.assertFalse(sample_phone_shape(raw), raw)
            self.assertEqual(page_dummy_phones(raw), [], raw)

    def test_the_samples_still_block(self):
        for raw in ('050-0000000', '03-0000000', '(050) 000-0000', '050 0000 000', '+972 50 000 0000', '00 972 50 0000000'):
            self.assertTrue(sample_phone_shape(raw), raw)
        for body in ('<p>050&nbsp;0000000</p>', '<p>050​-0000000</p>', '<p>０５０-００００００</p>', '<p>0500000000</p>'):
            self.assertTrue(invented(body), body)


if __name__ == '__main__':
    unittest.main()
