"""Warehouse 144 (found 2026-11-28): a required page field is marked "asked" in the turn whose model call failed.

Root cause: `ConversationSupervisor._gaps` marks the field the detector chose as asked (`discovery.note_page_asked`, each
required field is put to the customer at most once, warehouse 122) BEFORE the turn's reply is known. When the model call
fails, the reply is the failure message ("the assistant could not answer"), so the customer never saw the question, and
the field was never offered again: the page was built without a fact the customer was never asked for.

Real path: the real ConversationSupervisor with its in-memory stores and the committed required_fields.json; only the
model interpreter is replaced by one that fails the way `ModelInterpreter` does (`deterministic (model call failed)`)."""
import os
import unittest
from unittest import mock

from omni_prod import discovery as d
from omni_prod import page_requirements as PR
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake.interpreter import DeterministicInterpreter
from tests.test_conversation_os import MemoryBriefs

BUTCHER = 'אני רוצה אתר לאטליז "בשר השכונה" בחיפה. אתר תוכן בלבד, לא שומרים כלום. טלפון 04-8123456'
FAILED_NOTE = 'model unavailable: TimeoutError'


class Failing(DeterministicInterpreter):
    """What ModelInterpreter returns when the provider call raised after contact: deterministic words, no reply."""
    name = 'failing'

    def interpret(self, message, brief=None):
        out = super().interpret(message, brief)
        out.interpreter, out.reply = 'deterministic (model call failed)', ''
        out.dropped.append(FAILED_NOTE)
        return out


class Answering(DeterministicInterpreter):
    """What ModelInterpreter returns when the model answered: the model's own reply (it carries the question)."""
    name = 'answering'

    def interpret(self, message, brief=None):
        out = super().interpret(message, brief)
        out.interpreter, out.reply = 'model+deterministic', 'הבנתי. נמשיך עוד קצת.'
        return out


class RequiredFieldAfterModelFailure(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.s = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
        self.model_up = False

    def turn(self, message):
        interpreter = Answering() if self.model_up else Failing()
        with mock.patch.object(ConversationSupervisor, '_interpreter', lambda *a, **k: interpreter):
            return self.s.turn(project_id='p', account_id='a', lang='he', message=message)

    def brief(self):
        return self.s.briefs.latest('p').brief

    def reach_a_page_question(self):
        """Turns with a working model until the detector puts a required page field to the customer (card questions first)."""
        self.model_up = True
        t = self.turn(BUTCHER)
        for _ in range(10):
            if ((t.gaps or {}).get('question') or {}).get('field') in PR.TEXT:
                return t
            t = self.turn('כן')
        self.fail('the detector never reached a required page field')

    def test_a_field_whose_question_was_replaced_by_the_failure_message_is_not_marked_asked(self):
        first = self.reach_a_page_question()
        asked_before = d.page_asked(self.brief())
        self.assertIn(((first.gaps or {}).get('question') or {})['field'], asked_before)      # said, so asked
        self.model_up = False
        t = self.turn('כן')
        self.assertIn('לא הספיק לענות', t.reply)                      # the customer got the failure message, no question
        self.assertEqual(d.page_asked(self.brief()), asked_before)    # ... so no further field was put to them
        self.assertEqual(d.page_asked(self.s.briefs.latest('p').brief), asked_before)       # not in the stored brief either
        self.assertFalse((t.gaps or {}).get('question'))              # nor does the stored turn say a question was asked

    def test_the_field_is_put_to_the_customer_on_the_next_turn_once_the_model_answers(self):
        self.reach_a_page_question()
        asked_before = d.page_asked(self.brief())
        self.model_up = False
        self.turn('כן')
        self.model_up = True
        second = self.turn('כן')
        asked_now = (second.gaps or {}).get('question') or {}
        self.assertIn(asked_now.get('field'), PR.TEXT)
        self.assertNotIn(asked_now['field'], asked_before)            # the next required field, the one the failed turn skipped
        self.assertEqual(d.page_asked(self.brief()), asked_before + [asked_now['field']])       # now it was said: it counts
        self.assertEqual(asked_now['field'], [f for f in ('phone', 'address', 'hours', 'kashrut', 'delivery')
                                              if f not in asked_before and f != 'phone'][0])

    def test_a_field_the_customer_already_saw_stays_asked_when_a_later_turn_fails(self):
        # the guard of `page_marked`: only a mark made in THIS turn is undone. The detector is made to offer the field
        # the customer was already asked (the Questioner is the one replaced seam); the model then fails.
        from omni_prod.intake import gaps
        first = self.reach_a_page_question()
        field = ((first.gaps or {}).get('question') or {})['field']
        asked_before = d.page_asked(self.brief())
        self.assertIn(field, asked_before)
        again = gaps.Question(field=field, text='שאלה', language='he', source='fallback')
        self.model_up = False
        with mock.patch.object(gaps.Questioner, 'next', lambda *a, **k: again):
            self.turn('כן')
        self.assertIn(field, d.page_asked(self.brief()))                  # seen once, so it stays asked
        self.assertEqual(d.page_asked(self.s.briefs.latest('p').brief), asked_before)


if __name__ == '__main__':
    unittest.main()
