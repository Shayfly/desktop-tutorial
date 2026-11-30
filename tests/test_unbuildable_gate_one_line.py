"""The owner's live test, 2026-11-30: a game item was named "יכולת נוספת", the reply had a stray "את", it said "cannot be built
as it is" with no way on, and it came back every turn. At the FIRST mention: one line saying WHAT cannot be built and WHY,
and two one-tap ways on that both start the build now. Once declined it never blocks and never repeats."""
from __future__ import annotations

import unittest

from omni_prod import build_readiness as R
from omni_prod import discovery as d
from omni_prod.conversation.supervisor import ConversationSupervisor
from tests.test_conversation_os import MemoryBriefs, MemoryConversationStore
from tests.test_unpriced_capability import BARBER, unknown

GAME_KEYS = ('target.game.3d', 'media.3d.mesh.generate', 'media.3d.texture')


class Names(unittest.TestCase):
    def test_game_and_3d_have_customer_names_and_can_be_declined(self):
        for k in GAME_KEYS + ('target.game.2d',):
            self.assertNotEqual(R.display_name(k, 'he'), 'יכולת נוספת', k)
            self.assertNotEqual(R.display_name(k, 'en'), 'an extra capability', k)
            self.assertTrue(R.excludable(k), k)

    def test_infrastructure_still_cannot_be_declined(self):
        self.assertFalse(R.excludable('database'))
        self.assertFalse(R.excludable('target.web'))


class Flow(unittest.TestCase):
    def setUp(self):
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.blocked_always = False        # the admission keeps listing the keys even after the customer declined

        def admission(pid, row, lang):
            if d.customer_exclusions(row.brief) and not self.blocked_always:
                return {'can_build': True}
            return unknown(*GAME_KEYS)
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {},
                                          admission=admission)

    def to_complete(self):
        s = self.sup
        s.turn(project_id='p1', account_id='a1', message=BARBER)
        s.turn(project_id='p1', account_id='a1', answers={'personal_data': 'yes'}, lang='he')
        s.turn(project_id='p1', account_id='a1', answers={'access_scope': 'internal_link'}, lang='he')
        return s.turn(project_id='p1', account_id='a1', message='תחליט אתה')

    def test_first_mention_says_what_why_and_offers_two_ways_on(self):
        t = self.to_complete()
        self.assertEqual([q.id for q in t.questions], ['unavailable'])
        self.assertEqual([o.value for o in t.questions[0].options], ['build_without', 'add_later'])
        self.assertIn('משחק תלת־ממדי, אלמנטים תלת־ממדיים: עדיין אי אפשר לבנות אצלנו, כי זה חלק שעוד לא קיים במערכת.', t.reply)
        self.assertNotIn('יכולת נוספת', t.reply)
        self.assertNotIn('את משחק', t.reply)
        self.assertNotIn('אי אפשר לבנות את הבקשה', t.reply)       # no dead end
        self.assertNotIn('approve_spec', [a['type'] for a in t.actions])

    def test_both_answers_start_the_build_and_the_summary_says_it(self):
        for answer, said in (('build_without', 'ייבנה בלעדיו.'), ('add_later', 'ונוסיף אותו בנפרד אחר כך')):
            with self.subTest(answer=answer):
                self.setUp()
                self.to_complete()
                t = self.sup.turn(project_id='p1', account_id='a1', answers={'unavailable': answer}, lang='he')
                self.assertIn('approve_spec', [a['type'] for a in t.actions])
                self.assertIn(said, t.reply)

    def test_declining_in_chat_reaches_the_summary_with_no_repeat(self):
        for words, said in (('בלי זה, תבנו עכשיו', 'ייבנה בלעדיו'), ('תבנו בלי, ונוסיף אחר כך', 'ונוסיף אותו בנפרד אחר כך')):
            with self.subTest(words=words):
                self.setUp()
                self.to_complete()
                self.blocked_always = False
                t = self.sup.turn(project_id='p1', account_id='a1', message=words, lang='he')
                self.assertIn('approve_spec', [a['type'] for a in t.actions])
                self.assertIn(said, t.reply)
                self.assertIn('Customer exclusions v1', d.requirements_text(t.brief_row.brief))
                self.assertNotIn('unavailable', [q.id for q in t.questions])
                self.assertNotIn('עדיין אי אפשר לבנות', t.reply.replace('עדיין אי אפשר לבנות, ולכן', ''))

    def test_a_decline_with_nothing_pending_is_not_taken_as_an_answer(self):
        self.sup.admission = lambda pid, row, lang: {'can_build': False, 'blockers': [{'code': 'spec_not_approved'}]}
        self.to_complete()
        t = self.sup.turn(project_id='p1', account_id='a1', message='בלי התחברות', lang='he')
        self.assertNotIn('Customer exclusions v1', d.requirements_text(t.brief_row.brief))
        self.assertNotIn('unavailable', t.brief_row.brief.fields)
        self.assertNotEqual(t.intent, 'answer')            # the message stays a message: it is read as a requirement

    def test_declined_never_blocks_or_repeats(self):
        self.to_complete()
        self.blocked_always = True
        self.sup.turn(project_id='p1', account_id='a1', answers={'unavailable': 'build_without'}, lang='he')
        t = self.sup.turn(project_id='p1', account_id='a1', message='תודה', lang='he')
        self.assertNotIn('unavailable', [q.id for q in t.questions])
        self.assertNotIn('עדיין אי אפשר לבנות', t.reply)


if __name__ == '__main__':
    unittest.main()
