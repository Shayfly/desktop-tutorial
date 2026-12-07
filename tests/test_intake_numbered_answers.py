"""Owner 2026-12-06 (live production): "1.לא 2.כן" and "1.לא\n2.כן" answered the numbered list and were "not understood"
(\"לא בטוח שהבנתי\"). Root cause: the marker regex `_MARK` demanded white space after the number, so a number glued to its
answer by "." ":" "-" was no marker, and a marker right after a comma ("1.לא,2.כן") was not seen either.

Real path: the production ConversationSupervisor with the agent on and the real catalog questions."""
import os
import unittest
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import conversation_agent as A
from tests.test_conversation_os import MemoryBriefs

REQUEST = 'אתר תדמית לחברת דלתות "148 דלתות" באשקלון, טלפון 050-345-6723. התקנת דלתות ממד ודלתות פנים.'
FORMS = ['1.לא 2.כן', '1.לא\n2.כן', '1:לא\n2:כן', '1-לא 2-כן', '1.לא,2.כן', '1) לא 2) כן', '1 לא, 2 כן', '1. לא\n2. כן',
         '1 לא\n2 כן']
NOT_ANSWERS = ['תמונה ל-6 השירותים, 4 אנשי הצוות', '1.5 ₪ ו-2.5 ק״ג', 'נפתח ב-10:30 עד 2', 'בין 1-2 ימים', '1-on-1 coaching, 2-for-1 deals', '1-stop shop', 'חדר 1 בגובה 1,2 מטר', 'חדר 1-stop, 2-for-1 במחיר']


class NumberedFormsAreAnswers(unittest.TestCase):
    def test_every_way_of_numbering_is_read(self):
        qs = [d.BY_ID['personal_data'], d.BY_ID['content_only']]
        for form in FORMS:
            with self.subTest(form=form):
                self.assertEqual(A.numbered_segments(form, 2), {1: 'לא', 2: 'כן'})
                self.assertEqual(A.read_answers(qs, form, 2), {'personal_data': 'no', 'content_only': 'yes'})

    def test_arabic_indic_digits_are_markers_too(self):
        self.assertEqual(A.numbered_segments('١.لا ٢.نعم', 2), {1: 'لا', 2: 'نعم'})

    def test_a_number_inside_a_sentence_is_still_not_a_marker(self):
        for text in NOT_ANSWERS:
            with self.subTest(text=text):
                self.assertEqual(A.numbered_segments(text, 2), {})


class ADecimalCommaIsNotAMarker(unittest.TestCase):
    def test_the_digit_after_a_decimal_comma_does_not_start_answer_two(self):
        self.assertEqual(A.numbered_segments('1 חדר של 1,2 מטר'), {})
        self.assertEqual(A.numbered_segments('1.לא,2.כן', 2), {1: 'לא', 2: 'כן'})      # a comma after a WORD still separates


class TheSupervisorUnderstandsThem(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {})
        self.first = self.sup.turn(project_id='p', account_id='a', message=REQUEST, lang='he')

    def last(self):
        return self.store.messages_for('p')[-1].get('interpretation') or {}

    def test_the_owners_exact_reply_closes_both_lines(self):
        self.assertEqual(self.last()['asked'], ['personal_data', 'content_only'])
        t = self.sup.turn(project_id='p', account_id='a', message='1.לא 2.כן', lang='he')
        self.assertNotIn('לא בטוח שהבנתי', t.reply)
        # the sensitive line is said back for one yes (its rule); the other line is set from its numbered part
        self.assertEqual(self.last().get('confirm'), {'field': 'personal_data', 'value': 'no'})
        self.assertEqual((self.briefs.latest('p').brief.fields.get('content_only') or {}).get('value'), 'yes')
        self.assertNotIn('content_only', self.last().get('asked') or [])
