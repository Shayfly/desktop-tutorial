"""Review 3 of #647 (2026-12-04): the sample-number block applies to a phone-shaped sample only.

B-1': "13:00 054-0000000" is ONE span to the phone pattern; page_dummy_phones looked at the whole span only, so a time
      before a sample number hid it (main blocks it: page_phones has retried after each gap since #335).
SF-1/SF-2: the DUMMY block fired on every all-zero run ("0.00 0.00", "00 00 00 00", ח.פ. 000000000) and on real
      repeated-digit numbers (055-5555555) that main lets through; slot_needs told the customer "you wrote 0.00 0.00
      instead of a phone". It now needs a phone shape whose subscriber part is seven zeros.
Nit: needs_customer_input sees a visible sample number (no tel: link)."""
import unittest

from omni_prod.fact_canon import (MISSING_PREFIX, gate_view, needs_customer_input, needs_in, page_dummy_phones,
                                  sample_phone_shape, slot_needs)
from omni_prod.skills_runtime import _invented_contact

REQ = 'אתר לבית קפה בתל אביב. טלפון 03-5551234. רוצים כפתור חיוג.'
PAGE = '<html><body><h1>קפה</h1><p>טלפון 03-5551234 עכשיו</p>{}</body></html>'
NUMBERS = (('050-0000000', '+972500000000'), ('052-0000000', '+972520000000'), ('054-0000000', '+972540000000'),
           ('03-0000000', '+97230000000'))


def invented(html, request=REQ):
    return [f for f in _invented_contact({'index.html': html}, {'request': request})
            if f.severity == 'blocking' and 'not in the approved request (invented)' in f.problem]


class ATimeBeforeASampleNumberDoesNotHideIt(unittest.TestCase):
    TEMPLATES = ('<p>פתוח עד 13:00 {n}</p>', '<li>א-ה 09:00-13:00</li><li>{n}</li>', '<p>13:00 - {n}</p>',
                 '<p>Open until 13:00 {n}</p>', '<p>Mon-Fri 09:00-17:00 {n}</p>', '<p>09:00 - 13:00 &nbsp; {n}</p>')

    def test_every_number_every_wording_blocks_through_the_truth_gate(self):
        for n, _ in NUMBERS:
            for t in self.TEMPLATES:
                self.assertTrue(invented(PAGE.format(t.format(n=n))), (n, t))

    def test_with_a_tel_link(self):
        for n, e164 in NUMBERS:
            self.assertTrue(invented(PAGE.format(f'<p>Open until 13:00</p><a href="tel:{e164}">call</a>')), e164)
            self.assertTrue(invented(PAGE.format(f'<p>13:00 {n}</p><a href="tel:{e164}">{n}</a>')), n)

    def test_the_span_is_reported_without_the_time(self):
        self.assertEqual(page_dummy_phones('פתוח עד 13:00 054-0000000'), ['054-0000000'])
        self.assertEqual(page_dummy_phones('13:00 - 054-0000000'), ['054-0000000'])

    def test_a_real_number_after_a_time_is_not_a_sample(self):
        self.assertEqual(page_dummy_phones('פתוח עד 13:00 052-7654321'), [])


class OnlyAPhoneShapedSampleIsABlock(unittest.TestCase):
    NOT_SAMPLES = {
        'real repeated 055': '<p>055-5555555</p>', 'real 03-3333333': '<p>03-3333333</p>',
        'tollfree 1-800-000-000': '<p>1-800-000-000</p>', 'tollfree 1-700-700-700': '<p>1-700-700-700</p>',
        'star *2345': '<p>*2345</p>', 'intl +1 212 000 0000': '<p>+1 212 000 0000</p>',
        'intl +44 20 0000 0000': '<p>+44 20 0000 0000</p>', 'price 1,000,000': '<p>₪1,000,000</p>',
        'price 1 000 000': '<p>1 000 000 ₪</p>', 'zeros cart 0.00 0.00': '<td>0.00</td><td>0.00</td>',
        'counters 0 0 0 0': '<div><span>0</span><span>0</span><span>0</span><span>0</span></div>',
        'hours 00.00-00.00': '<p>פתוח 00.00 - 00.00</p>', 'date 01.01.2000': '<p>01.01.2000</p>',
        'id 000000000': '<p>מספר עוסק 000000000</p>', 'company id': '<p>ח.פ. 510000000</p>',
        'url digits': '<a href="https://x.com/photo-0000000">x</a>', 'img src zeros': '<img src="/img/0000000.jpg">',
        'year range': '<p>2000 - 2000</p>', 'timer 00 00 00 00': '<p>00 00 00 00</p>', 'ip 0.0.0.0': '<p>0.0.0.0</p>',
        'timer 0:00:00:00': '<p>0:00:00:00</p>',
    }

    def test_a_real_looking_number_is_blocked_only_as_not_the_customers(self):
        # main's result: 052-2222222 parses, is not in the canon, and is blocked by page_phones, never as a sample
        for n in ('052-2222222', '054-4444444'):
            self.assertEqual(page_dummy_phones(n), [], n)
            self.assertEqual(len(invented(PAGE.format(f'<p>{n}</p>'))), 1, n)

    def test_none_is_blocked_as_an_invented_contact(self):
        for name, body in self.NOT_SAMPLES.items():
            self.assertEqual(invented(PAGE.format(body)), [], name)
            self.assertEqual(page_dummy_phones(body), [], name)

    def test_the_real_contacts_pass(self):
        for body in ('<a href="tel:+97235551234">התקשרו</a>', '<a href="https://wa.me/97235551234">wa</a>'):
            self.assertEqual(invented(PAGE.format(body)), [], body)

    def test_the_sample_numbers_still_block(self):
        for body in ('<p>054-0000000</p>', '<a href="tel:+972500000000">x</a>', '<p>03-0000000</p>',
                     '<p>+972-52-000-0000</p>'):
            self.assertTrue(invented(PAGE.format(body)), body)

    def test_the_shape(self):
        for raw in ('050-0000000', '0500000000', '+972500000000', '972500000000', '03-0000000', '+972-52-000-0000'):
            self.assertTrue(sample_phone_shape(raw), raw)
        for raw in ('0.00 0.00', '0 0 0 0', '00 00 00 00', '00.00 - 00.00', '000000000', '0.0.0.0', '055-5555555',
                    '03-3333333', '1-800-000-000', '*2345', '+1 212 000 0000', '1,000,000', '01.01.2000', '510000000',
                    '050-1234567'):
            self.assertFalse(sample_phone_shape(raw), raw)

    def test_the_customer_is_never_told_zeros_are_a_phone(self):
        for text in ('סכום 0.00 0.00 ש"ח', 'ספירה 0 0 0 0', 'טיימר 00 00 00 00', 'שעות 00.00 - 00.00',
                     'ח.פ. 000000000', 'מספר 055-5555555', 'כתובת IP 0.0.0.0'):
            self.assertEqual(slot_needs(text), {}, text)
            self.assertNotIn('phone', needs_in(text), text)
            lines = ' '.join(gate_view(text, customer_text=text)['lines'])
            self.assertNotIn('דוגמה מתבנית', lines, text)

    def test_a_sample_number_is_still_the_slot_need(self):
        self.assertEqual(slot_needs('טלפון 050-0000000'), {'phone': '050-0000000'})
        self.assertEqual(slot_needs('טלפון: 13:00 054-0000000'), {'phone': '054-0000000'})


class ANeedFromTheCustomerSeesAVisibleSample(unittest.TestCase):
    PROMPT = 'x ' + MISSING_PREFIX + 'phone.'

    def test_a_number_without_tel_link(self):
        msg = 'contact details not in the approved request (invented): 054-0000000'
        self.assertEqual(needs_customer_input([msg], self.PROMPT), ['phone'])

    def test_the_tel_link_form_still_counts(self):
        msg = 'contact details not in the approved request (invented): +972500000000'
        self.assertEqual(needs_customer_input([msg], self.PROMPT), ['phone'])

    def test_an_invented_address_is_not_a_phone_need(self):
        msg = 'contact details not in the approved request (invented): רחוב הרצל 5'
        self.assertEqual(needs_customer_input([msg], self.PROMPT), [])


if __name__ == '__main__':
    unittest.main()
