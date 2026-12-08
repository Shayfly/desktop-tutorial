"""Warehouse 122 (owner Q4, 2026-12-06): ONE numbered message, at most 5 lines. The build's open pictures question joins the
numbered message of missing facts as its last line, and its answer is read by that number.

Real path: the production ConversationSupervisor, agent on, no model; the brief is the restaurant of
tests/test_picture_questions_answered.py (it asks which items get a picture)."""
import os
import re
import unittest
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from tests.test_conversation_os import MemoryBriefs
from tests.test_picture_questions_answered import ITEMS_QUESTION, RESTAURANT

NO_PHONE = RESTAURANT.replace(' טלפון 03-5551234', '')


class ThePicturesQuestionIsALineOfTheFactsMessage(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {})

    def say(self, m):
        return self.sup.turn(project_id='p', account_id='a', message=m, lang='he')

    def facts_message(self, first=NO_PHONE):
        t = self.say(first)
        for _ in range(3):
            if re.search(r'(?m)^1\. ', t.reply):
                return t
            t = self.say('כן')
        return t

    def test_the_picture_line_is_in_the_one_numbered_message(self):
        t = self.facts_message()
        lines = re.findall(r'(?m)^(\d+)\. (.+)$', t.reply)
        self.assertEqual([n for n, _ in lines], [str(i) for i in range(1, len(lines) + 1)], t.reply)
        self.assertGreaterEqual(len(lines), 3, t.reply)
        self.assertLessEqual(len(lines), 5, t.reply)
        self.assertEqual(lines[-1][1], ITEMS_QUESTION, t.reply)
        self.assertEqual(t.reply.count(ITEMS_QUESTION), 1)
        self.assertEqual((t.interpretation or {}).get('contract_asked'), 'image_items')
        self.assertEqual(self.store.messages_for('p')[-1]['interpretation']['asked'][-1], 'image_items')

    def test_the_answer_by_number_is_read_as_the_items(self):
        t = self.facts_message()
        n = len(re.findall(r'(?m)^\d+\. ', t.reply))
        t2 = self.say(f'1 רחוב הרצל 5 חיפה, 2 א-ה 9:00-17:00, 3 03-5551234, {n} שקשוקה, חומוס ופלאפל')
        pictures = self.briefs.latest('p').brief.assets.get('pictures') or {}
        self.assertEqual(pictures.get('image_items', {}).get('answer'), 'שקשוקה, חומוס ופלאפל', (pictures, t2.reply))
        self.assertNotIn(ITEMS_QUESTION, t2.reply)

    def test_a_skipped_line_does_not_lose_the_picture_line(self):
        for reply in ('1 רחוב הרצל 5 חיפה, 2 א-ה 9:00-17:00, {n} שקשוקה, חומוס ופלאפל',
                      '2 א-ה 9:00-17:00\n{n} שקשוקה, חומוס ופלאפל'):
            with self.subTest(reply):
                self.setUp()
                t = self.facts_message()
                n = len(re.findall(r'(?m)^\d+\. ', t.reply))
                t2 = self.say(reply.format(n=n))
                pictures = self.briefs.latest('p').brief.assets.get('pictures') or {}
                self.assertEqual(pictures.get('image_items', {}).get('answer'), 'שקשוקה, חומוס ופלאפל', (pictures, t2.reply))
                self.assertNotIn('לא הצלחתי לקרוא מההודעה רשימת פריטים', t2.reply)

    def test_an_unanswered_pictures_line_is_asked_once_more_alone(self):
        self.facts_message()
        t2 = self.say('1 רחוב הרצל 5 חיפה, 2 א-ה 9:00-17:00, 3 03-5551234')
        self.assertIn(ITEMS_QUESTION, t2.reply)
        self.assertEqual(t2.reply.count(ITEMS_QUESTION), 1)


if __name__ == '__main__':
    unittest.main()
