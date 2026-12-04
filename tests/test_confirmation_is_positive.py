"""A confirmation question states its fact positively, so "yes" means the fact (production 2026-11-30 22:11Z, prj_1OUkjJ1E02UHlQ).

The owner had said that nothing is saved. The conversation said it back: "רק לוודא: האתר לא ישמור שום פרטים של אנשים. נכון?
(כן / לא)". He answered "לא", meaning "no, nothing is saved". The sentence itself says "not", so "לא" read as "not correct": the
conversation asked the personal-details question again and he was stuck in a loop (the next reply: "האם יישמרו פרטים אישיים של
אנשים?", his answer: "נכון לא ישמר כלום\\nלא", and again).

Root cause: the confirmation (conversation_agent.CONFIRM) was a negative statement followed by "נכון? (כן / לא)": a double negative.
The reader of the answer (explicit_yesno) is right to take "לא" as "not correct". The fix is in the sentence: it says the fact
positively ("האתר אנונימי לגמרי ... כל פרט שלהם נשאר אצלם"), so "כן" is the fact and "לא" is its opposite.

Real path: the production ConversationSupervisor with the agent on; only the model is a double (the proposals a model makes).
"""
import os
import re
import unittest
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import conversation_agent as A
from omni_prod.intake.interpreter import DeterministicInterpreter, Proposal
from tests.test_conversation_os import MemoryBriefs

ENV = {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1',
       'OMNI_INTAKE_MODEL_BUDGET_USD': '0.05', 'OMNI_INTAKE_DAILY_BUDGET_USD': '0.50',
       'OMNI_INTAKE_CALL_BUDGET_USD': '0.005'}
# the sentence the owner was asked tonight, word for word
TONIGHT = 'רק לוודא: האתר לא שומר שום פרטים של אנשים. נכון? (כן / לא)'
TONIGHT_ANSWERS = ('1 לא, 2 כן. אין שמירת נתונים, רק משחק.', 'לא', 'נכון לא ישמר כלום \nלא')
RESTAURANT = ('תבנה לי אתר למסעדה שלי "השף הקטן" עם תמונות של המנות. אתר תוכן בלבד, לא שומרים כלום. '
              'טלפון 03-5551234')

# a statement that says "not" cannot be confirmed with a yes/no: these words, before the question, are the double negative
_NEGATORS_HE = re.compile(r'(?<![א-ת])(?:לא|אין|בלי|ללא|אל|שלא|אף)(?![א-ת])')
_NEGATORS_EN = re.compile(r"\b(?:not|no|never|without|nobody|none|nothing|don'?t|doesn'?t|isn'?t|won'?t)\b", re.I)
_QUESTION_TAIL = re.compile(r'\s*(?:נכון\?|Right\?)\s*\((?:כן / לא|yes / no)\)\s*$')


def statement_of(sentence: str) -> str:
    """The sentence without its "just to check" opening and its "right? (yes / no)" tail: the fact that is confirmed."""
    body = _QUESTION_TAIL.sub('', sentence)
    return re.sub(r'^(?:רק לוודא|Just to check):\s*', '', body)


def negators(sentence: str) -> list[str]:
    statement = statement_of(sentence)
    return _NEGATORS_HE.findall(statement) + _NEGATORS_EN.findall(statement)


class TheSentencesAreFreeOfDoubleNegatives(unittest.TestCase):
    def test_the_checker_flags_the_sentence_of_tonight(self):
        self.assertEqual(negators(TONIGHT), ['לא'])          # positive control: the sentence that looped the owner

    def test_every_confirmation_in_both_languages_states_its_fact_without_a_negator(self):
        seen = 0
        for field, values in A.CONFIRM.items():
            for value, pair in values.items():
                for text in pair:
                    seen += 1
                    self.assertTrue(_QUESTION_TAIL.search(text), text)       # still a yes/no question
                    self.assertEqual(negators(text), [], (field, value, text))
        self.assertGreaterEqual(seen, 16)

    def test_the_fact_the_owner_meant_is_said_as_an_affirmation(self):
        for field, value in (('personal_data', 'no'), ('access_scope', 'no_personal')):
            text = A.confirm_question(field, value, 'he')
            self.assertIn('אנונימי', text)
            self.assertNotIn(TONIGHT, text)

    def test_a_sentence_with_a_hebrew_prefix_is_not_a_false_alarm(self):
        # "לאנשים", "אלה" are not the word "לא" / "אל"
        self.assertEqual(negators('רק לוודא: האתר פתוח לאנשים ולאלה שמחפשים. נכון? (כן / לא)'), [])


class AnsweringTheConfirmation(unittest.TestCase):
    """The same flow as production: two lines asked, the customer's bare "לא" is only PROPOSED for the sensitive field, the
    conversation says it back as one question, and only an explicit yes to THAT question sets it."""

    class Proposes:
        def interpret(self, message, brief=None):
            base = DeterministicInterpreter().interpret(message, brief)
            base.interpreter, base.reply = 'model:fake', 'מובן.'
            if message.strip() in ('כן', 'לא'):
                base.proposals.append(Proposal('personal_data', 'no', 'high', message.strip(), 'model'))
            return base

    def setUp(self):
        p = mock.patch.dict(os.environ, ENV)
        p.start()
        self.addCleanup(p.stop)
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, worker_interpreter=self.Proposes())
        self.say(RESTAURANT)
        self.sup.turn(project_id='p', account_id='a', answers={'content_only': 'yes'}, lang='he')
        self.say('שלום')
        self.said_back = self.say('לא')            # the owner's "לא" to "will personal details be kept?"

    def say(self, message):
        return self.sup.turn(project_id='p', account_id='a', message=message, lang='he')

    def personal(self):
        return self.briefs.latest('p').brief.fields.get('personal_data') or {}

    def test_the_conversation_says_the_fact_back_positively_and_sets_nothing_yet(self):
        self.assertEqual(self.said_back.reply, A.confirm_question('personal_data', 'no', 'he'))
        self.assertEqual(negators(self.said_back.reply), [])
        self.assertNotIn('לא שומר', self.said_back.reply)
        self.assertNotEqual(self.personal().get('source'), 'answer')

    def test_yes_means_the_stated_fact_nothing_is_kept(self):
        self.say('כן')
        self.assertEqual((self.personal().get('value'), self.personal().get('source')), ('no', 'answer'))

    def test_no_means_the_opposite_and_is_never_read_as_the_fact(self):
        self.say('לא')
        self.assertNotEqual(self.personal().get('source'), 'answer')      # not confirmed: only an explicit yes to the fact sets it

    def test_the_answers_of_tonight_never_loop_back_to_the_same_negative_sentence(self):
        for message in TONIGHT_ANSWERS:
            reply = self.say(message).reply
            self.assertNotIn(TONIGHT, reply, message)
            self.assertEqual(negators(statement_of(reply)) if reply.startswith('רק לוודא') else [], [], message)


if __name__ == '__main__':
    unittest.main()
