"""Review 3 of #647 (2026-12-04), SF-3/SF-4 and a nit: the sample-handle rule is ONE rule.

handle_slots, sample_handles and the brief's line were three rules; a bracketed sample is a sample in every form
(@x, x after a social word, instagram.com/x with or without a slash or ?igsh=), the customer's own handle (any form,
any case) outside the brackets ends it, and a handle sent in a LATER message counts (the brief's line tells the customer
to send it in a message). page_shows_handle reads visible text and href only."""
import unittest

from omni_prod import discovery as d
from omni_prod.fact_canon import (HANDLE_SLOTS_LINE, gate_view, handle_slots, own_handle_spans, page_shows_handle,
                                  sample_handles)
from omni_prod.skills_runtime import _invented_contact

PAGE = '<html><body><h1>קפה</h1>{}</body></html>'

HREQ = 'דף לקפה קלה ביפו. אינסטגרם {slot}. טלפון 052-7654321.'
FORMS = ('[@kala.jaffa]', '[kala.jaffa]', '[instagram.com/kala.jaffa]', '[https://www.instagram.com/kala.jaffa/]',
         '[https://instagram.com/kala.jaffa/?igsh=abc123]', '[ @Kala.Jaffa ]')


class ASampleHandleIsOneRule(unittest.TestCase):
    def test_every_bracketed_form_is_a_sample(self):
        for slot in FORMS:
            req = HREQ.format(slot=slot)
            self.assertEqual([h.lower() for h in sample_handles(req)], ['kala.jaffa'], slot)
            self.assertEqual(len(handle_slots(req)), 1, slot)

    def test_the_three_readers_agree(self):
        for slot in FORMS:
            for own in ('', ' האינסטגרם שלי @kala.jaffa', ' https://www.instagram.com/kala.jaffa/', ' kala.jaffa',
                        ' @KALA.JAFFA', ' instagram.com/kala.jaffa?igsh=1'):
                req = HREQ.format(slot=slot) + own
                slots, names = handle_slots(req), sample_handles(req)
                lines = ' '.join(gate_view(req, customer_text=req)['lines'])
                self.assertEqual(bool(slots), bool(names), (slot, own))
                self.assertEqual(bool(slots), 'נשארו בבקשה דוגמאות מתבנית' in lines, (slot, own))
                self.assertEqual(bool(slots), not own, (slot, own))

    def test_other_brackets_are_not_handles(self):
        for t in ('אינסטגרם [הזמנות]', 'טלפון [050-0000000]', 'שעות [8:00-17:00]', '[note]', 'אינסטגרם [x]'):
            self.assertEqual(sample_handles(t), [], t)

    def test_the_page_check_follows_the_same_rule(self):
        link = '<a href="https://www.instagram.com/kala.jaffa/">אינסטגרם @kala.jaffa</a>'
        for slot in FORMS:
            req = HREQ.format(slot=slot)
            found = [f for f in _invented_contact({'index.html': PAGE.format(link)}, {'request': req})
                     if 'template sample' in f.problem]
            self.assertEqual(len(found), 1, slot)
            own = [f for f in _invented_contact({'index.html': PAGE.format(link)}, {'request': req + ' שלי @Kala.Jaffa'})
                   if 'template sample' in f.problem]
            self.assertEqual(own, [], slot)

    def test_the_page_reads_text_and_href_only(self):
        n = 'kala.jaffa'
        for html in ('<div class="kala.jaffa">x</div>', '<img src="a.png" alt="kala.jaffa">',
                     '<p>mail kala.jaffa@gmail.com</p>', '<a href="mailto:kala.jaffa@gmail.com">m</a>',
                     '<div data-x="kala.jaffa">x</div>', '<script>var a="kala.jaffa"</script>'):
            self.assertFalse(page_shows_handle(html, n), html)
        for html in ('<p>@kala.jaffa</p>', '<a href="https://instagram.com/kala.jaffa?igsh=1">i</a>',
                     "<a href='https://instagram.com/kala.jaffa'>i</a>", '<p>kala.jaffa</p>'):
            self.assertTrue(page_shows_handle(html, n), html)


class AHandleSentInALaterMessage(unittest.TestCase):
    FIRST = 'דף לקפה קלה ביפו. אינסטגרם [@kala.jaffa]. טלפון [052-7654321]. כפתור חיוג.'

    def brief(self, *later):
        b = d.start(self.FIRST)
        d.note_customer_texts(b, [self.FIRST, *later])
        return b

    def test_before_the_message_the_sample_is_listed(self):
        b = self.brief()
        self.assertIn(HANDLE_SLOTS_LINE + '[@kala.jaffa].', d.requirements_text(b))

    def test_the_message_clears_it_in_the_brief_and_the_gate(self):
        for msg in ('האינסטגרם שלי @kala.jaffa', 'https://www.instagram.com/Kala.Jaffa/?igsh=x'):
            b = self.brief(msg)
            self.assertNotIn(HANDLE_SLOTS_LINE, d.requirements_text(b), msg)
            view = gate_view(b.prompt + d.requirements_text(b), customer_text=d.customer_text(b))
            self.assertNotIn('נשארו בבקשה דוגמאות מתבנית', ' '.join(view['lines']), msg)
            self.assertEqual(handle_slots(d.customer_text(b)), [], msg)

    def test_the_brief_may_then_show_it(self):
        b = self.brief('האינסטגרם שלי @kala.jaffa')
        request = b.prompt + '\n' + d.requirements_text(b)
        link = '<a href="https://www.instagram.com/kala.jaffa/">@kala.jaffa</a>'
        found = [f for f in _invented_contact({'index.html': PAGE.format(link)}, {'request': request})
                 if 'template sample' in f.problem]
        self.assertEqual(found, [])

    def test_without_the_message_the_page_is_blocked(self):
        b = self.brief()
        request = b.prompt + '\n' + d.requirements_text(b)
        link = '<a href="https://www.instagram.com/kala.jaffa/">@kala.jaffa</a>'
        found = [f for f in _invented_contact({'index.html': PAGE.format(link)}, {'request': request})
                 if 'template sample' in f.problem]
        self.assertEqual(len(found), 1)

    def test_an_email_is_not_a_handle_and_a_message_is_idempotent(self):
        self.assertEqual(own_handle_spans('כתבו ל kala@gmail.com או @kala.jaffa'), ['@kala.jaffa'])
        self.assertEqual(own_handle_spans('[@kala.jaffa]'), [])
        b = self.brief('@kala.jaffa')
        self.assertFalse(d.note_customer_texts(b, ['@kala.jaffa']))


if __name__ == '__main__':
    unittest.main()
