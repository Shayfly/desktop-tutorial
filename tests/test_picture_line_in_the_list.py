"""Warehouse 122 (owner Q4): the pictures question has two ways into the numbered message. With missing facts it is the last
line of the facts message (tests/test_picture_in_facts_message.py). Without them it is a line of the generic list of open
questions (`turn.questions`), and there too a line of the list counts toward the two asks of the question
(friend_questions NC21 guards that line; the two older tests of NC21 no longer reach it since the picture joins the facts
message). Real path: the production ConversationSupervisor, agent on, no model."""
import os
import unittest
from unittest import mock

from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from tests.test_conversation_os import MemoryBriefs
from tests.test_picture_questions_answered import ITEMS_QUESTION

# every required fact is given, so no facts message is built; two catalogue questions and the pictures question are open
COMPLETE = ('תבנה לי אתר למסעדה שלי "השף הקטן" בחיפה עם תמונות של המנות. כתובת: רחוב הנביאים 12, חיפה. '
            'שעות פתיחה: א-ה 9:00-17:00. טלפון 03-5551234')


class ALineOfTheGenericListCountsTowardTheTwoAsks(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)
        self.sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10,
                                          context=lambda p: {})

    def say(self, m):
        return self.sup.turn(project_id='p', account_id='a', message=m, lang='he')

    def test_the_list_line_is_the_first_ask_and_the_unread_answer_is_asked_once_more_then_defaulted(self):
        t0 = self.say(COMPLETE)
        self.assertIn(ITEMS_QUESTION, t0.reply)
        self.assertIn('3. ' + ITEMS_QUESTION, t0.reply)                       # a line of the generic list
        self.assertEqual((t0.interpretation or {}).get('contract_asked'), 'image_items')
        t1 = self.say('1 לא, 2 כן, 3 מה אתם ממליצים?')                          # the other lines answered, this one is not
        while (t1.interpretation or {}).get('confirm'):                        # a sensitive value is said back: yes
            t1 = self.say('כן')
        self.assertIn('לא הצלחתי לקרוא מההודעה רשימת פריטים', t1.reply)           # the list line counted as the first ask
        for _ in range(3):                                                     # a bounded loop: the default is taken
            t2 = self.say('.')
            if self.sup.briefs.latest('p').brief.assets.get('pictures'):
                break
        self.assertEqual(self.sup.briefs.latest('p').brief.assets.get('pictures'), {'image_items': {'default': True}}, t2.reply)


if __name__ == '__main__':
    unittest.main()
