"""The chat's "תבנה בלי" is the plan screen's "I did not ask for this" button (owner, 2026-12-21), on the REAL chat path: the real
investor_app._supervisor (ConversationSupervisor with the app's own admission = _plan_admission), the real planner and cost quote.
Offline: no database, no model, no paid call (tests/capability_dismissal_harness.py says what is replaced).

Before: the sentence was one more line of the request. supervisor._chat_declines took a decline only after the "unavailable" question
was asked and only for a capability build_readiness.excludable() lists; matchmaking is not one, so nothing was removed and the planner
read the same words again."""
import json
import unittest
from unittest.mock import patch

from omni_prod import investor_app
from tests.capability_dismissal_harness import CHAT_ANSWERS, GAME_ANSWERS, Harness, WEB_HE, WEB_EN, blocker_codes, capability_keys

from omni_prod import capability_dismissal as CD
from omni_prod import discovery as d
from omni_prod.conversation import chat_removal as CR
from omni_prod.conversation.store import MemoryConversationStore

GAME = {'game.matchmaking', 'game.multiplayer'}
WITH_MAP = WEB_HE + ' ומפה אינטראקטיבית של הסביבה.'
WITH_PAYMENT = WEB_HE + ' התשלום על ההזמנה באשראי.'
WITH_NEWSLETTER = WEB_HE + ' הרשמה לניוזלטר שבועי.'      # a sending service: blocked, and no part of the plan the customer can remove


class ChatRemoval(unittest.TestCase):
    def setUp(self):
        self.h = Harness().__enter__()
        self.addCleanup(self.h.__exit__, None, None, None)
        self.store = MemoryConversationStore()
        self.h.enter_context(patch.object(investor_app, '_conversation_store', return_value=self.store))
        self.h.enter_context(patch.object(investor_app, '_project_context', return_value=lambda pid: {}))

    def say(self, text, lang='he'):
        return self._sup().turn(project_id='prj_1', account_id='usr_1', message=text, lang=lang)

    def _sup(self):
        return investor_app._supervisor('tenant', 'usr_1')

    def start(self, text, lang='he'):
        """The first message, through the real chat, and what it asks, until the summary is ready."""
        return self.h.chat_start(self._sup, text, lang)

    def dismissed(self):
        return CD.dismissed_keys(self.h.repo.latest('prj_1').brief)

    def gone(self):
        """Everything the customer gave up: by the removal, and by the answer to "it is not available yet; build without it?" (#753)."""
        brief = self.h.repo.latest('prj_1').brief
        return sorted(set(CD.dismissed_keys(brief)) | set(d.customer_exclusions(brief)))

    def test_build_without_it_removes_what_blocks_and_the_price_appears(self):
        self.start(WEB_HE)
        before = self.h.plan()
        self.assertFalse(before['can_build'])
        rev = self.h.revision()
        turn = self.say('תבנה בלי')
        self.assertEqual(self.dismissed(), ['game.matchmaking'])
        self.assertGreater(self.h.revision(), rev)
        self.assertIn('הסרתי מהתוכנית: שידוך שחקנים', turn.reply)
        self.assertIn('המחיר עודכן', turn.reply)
        self.assertIn('צריך לאשר את התוכנית שוב', turn.reply)
        self.assertIn('approve_spec', [a['type'] for a in turn.actions], 'a one-tap approval follows the sentence')
        self.h.complete()
        after = self.h.plan()
        self.assertFalse(GAME & set(capability_keys(after)))
        self.assertTrue(after['can_build'])
        self.assertEqual(after['build_authorization'], 'PRICED')
        # the owner's check: re-plan on the same words -> the removal stays
        self.assertEqual(self.h.plan()['dismissed_capabilities'][0]['key'], 'game.matchmaking')
        print(json.dumps({'chat_reply_he': turn.reply, 'before': before['blockers'][1:] or blocker_codes(before),
                          'after_can_build': after['can_build'], 'after_authorization': after['build_authorization']}, ensure_ascii=False))

    def test_the_same_in_english_and_latin_script(self):
        self.start(WEB_EN, 'en')
        turn = self.say('build without it', 'en')
        self.assertEqual(self.dismissed(), ['game.matchmaking'])
        self.assertIn('I removed from the plan: player matchmaking', turn.reply)
        self.h.complete()
        self.assertTrue(self.h.plan()['can_build'])

    def test_a_named_removal_removes_only_that_capability(self):
        self.assertEqual([q.id for q in self.start(WITH_MAP).questions], ['unavailable'])
        turn = self.say('בלי לובי')
        self.assertEqual(self.gone(), ['game.matchmaking'])
        self.assertEqual(d.pending_unavailable(self.h.repo.latest('prj_1').brief), ['integration.maps'])      # the map is still there, and still asked about
        self.assertEqual([q.id for q in turn.questions], ['unavailable'])
        self.assertIn('עדיין חסומה', turn.reply)
        self.assertNotIn('לאשר את התוכנית שוב', turn.reply)                 # no approval is promised while the map is open
        self.say('בלי מפה')
        self.assertEqual(self.gone(), ['game.matchmaking', 'integration.maps'])
        self.h.complete()
        after = self.h.plan()
        self.assertFalse((GAME | {'integration.maps'}) & set(capability_keys(after)))
        self.assertTrue(after['can_build'])

    def test_without_a_name_it_removes_exactly_what_blocks_now(self):
        self.start(WITH_MAP)
        turn = self.say('תבנו בלי')
        self.assertEqual(self.gone(), ['game.matchmaking', 'integration.maps'])
        self.assertEqual(turn.questions, [])
        self.assertIn('approve_spec', [a['type'] for a in turn.actions])
        self.h.complete()
        self.assertTrue(self.h.plan()['can_build'])

    def test_when_nothing_blocks_and_no_name_is_given_nothing_is_removed(self):
        self.start(WEB_HE)
        self.h.dismiss('game.matchmaking')
        turn = self.say('תבנה בלי')
        self.assertIn('אין כרגע מה להסיר', turn.reply)
        self.assertEqual(self.dismissed(), ['game.matchmaking'])

    def test_what_must_stay_while_it_works_goes_while_it_blocks_and_the_chat_names_it(self):
        # the owner, 2026-12-24: "אם יש לו בעיה בבנייה שאנחנו עדיין לא בונים אותה ואנחנו רושמים לו לבנות בלי, הוא מבטל בלי אותה הבעיה".
        # Until then the sending stayed, the plan stayed blocked and no sentence could open it.
        self.start(WITH_NEWSLETTER)
        turn = self.say('תבנה בלי')
        self.assertEqual(sorted(self.dismissed()), ['game.matchmaking', 'outbound'])
        self.assertIn('הסרתי מהתוכנית', turn.reply)
        self.assertIn('שליחה החוצה', turn.reply)                            # what the product is built without is named
        self.assertNotIn('עדיין חסומה', turn.reply)
        self.assertIn('לאשר את התוכנית שוב', turn.reply)                    # nothing blocks any more: the approval is offered
        self.assertTrue(self.h.plan()['can_build'])

    def test_what_is_not_a_feature_is_never_removed_and_the_chat_says_so(self):
        blocked = ['game.matchmaking', 'software.build']
        for text in ('תבנה בלי', 'תשחרר', 'build without it'):
            reading = CR.read(text, plan_keys=blocked, blocked=blocked, dismissed=[])
            self.assertEqual((reading.action, reading.keys, reading.left), ('remove', ['game.matchmaking'], ['software.build']), text)
            self.assertIn('לא הסרתי', CR.say(reading, 'he'), text)
            self.assertIn('עדיין חסומה', CR.say(reading, 'he'), text)
            self.assertNotIn('לאשר את התוכנית שוב', CR.say(reading, 'he'), text)      # no approval is promised (review of #878, S5)

    def test_a_payment_is_given_up_by_the_answer_to_its_own_question_never_by_the_removal(self):
        self.assertEqual([q.id for q in self.start(WITH_PAYMENT).questions], ['unavailable'])
        turn = self.say('תבנה בלי')
        self.assertEqual(self.dismissed(), ['game.matchmaking'])            # the removal record never holds a payment
        self.assertEqual(d.customer_exclusions(self.h.repo.latest('prj_1').brief), ['integration.payment'])
        self.assertNotIn('חייב להישאר', turn.reply)
        self.assertEqual(turn.questions, [])
        self.h.complete()
        self.assertTrue(self.h.plan()['can_build'])

    def test_the_plan_offers_its_removal_button_for_a_payment_that_blocks_and_never_for_a_build_step(self):
        investor_app.v28_discovery_start('prj_2', investor_app.V28DiscoveryStart(prompt=WITH_PAYMENT, mode='recommend'), self.h.req)      # no chat: the payment is a row of the plan
        for _ in range(6):
            row = self.h.repo.latest('prj_2')
            if row.complete:
                break
            said = {q['id']: {**CHAT_ANSWERS, **GAME_ANSWERS}.get(q['id'], d.DELEGATE) for q in d.missing(row.brief)['pending']}
            investor_app.v28_discovery_answer('prj_2', investor_app.V28DiscoveryAnswers(revision=row.revision, answers=said), self.h.req)
        rows = {c['key']: c['can_dismiss'] for c in self.h.plan('prj_2')['capabilities']}
        self.assertEqual((rows['integration.payment'], rows['game.matchmaking']), (True, True))      # the payment blocks here (no price): it has the button
        self.assertNotIn(True, [c['can_dismiss'] for c in self.h.plan('prj_2')['capabilities'] if c['key'] in CD.not_releasable()])

    def test_before_the_summary_exists_there_is_no_plan_so_nothing_is_removed(self):
        self.say(WEB_HE)                                # the first message only: the chat still asks its questions
        row = self.h.repo.latest('prj_1')
        self.assertFalse(row.complete)
        self.say('תבנה בלי')
        self.assertEqual(self.dismissed(), [])
        self.say('בלי לובי')                            # a part by its name too: a pointing form alone is read only with a stored list
        self.assertEqual(self.dismissed(), [])

    def test_a_message_with_more_in_it_is_not_swallowed(self):
        self.start(WEB_HE)
        for text in ('תבנה בלי ותוסיף גלריה', 'בלי לובי ותוסיף גלריה', 'תבנה בלי, ואחר כך נוסיף כפתור הזמנה'):
            self.say(text)
            self.assertEqual(self.dismissed(), [], text)          # it goes the normal way, as one more line of the request

    def test_a_weak_cue_with_nothing_to_remove_is_not_answered_by_the_removal(self):
        self.start(WEB_HE)
        self.h.dismiss('game.matchmaking')                          # nothing blocks any more
        self.h.complete()
        for text in ('לא צריך', 'skip', 'remove', 'תוריד את זה', 'no need for it'):
            turn = self.say(text)
            self.assertNotIn('אין כרגע מה להסיר', turn.reply, text)
            self.assertNotIn('nothing to remove', turn.reply, text)
            self.assertEqual(self.dismissed(), ['game.matchmaking'], text)

    def test_a_question_is_never_a_removal(self):
        self.start(WEB_HE)
        for text in ('בלי לובי, נכון?', 'תבנה בלי?', 'without the lobby, right?'):
            self.say(text)
            self.assertEqual(self.dismissed(), [], text)

    def test_the_way_back_brings_back_only_what_was_named(self):
        self.start(WITH_MAP)
        self.say('תבנו בלי')
        self.assertEqual(self.gone(), ['game.matchmaking', 'integration.maps'])
        self.say('תחזיר את המפה')
        self.assertEqual(self.gone(), ['game.matchmaking'])      # the lobby stays removed

    def test_the_way_back_of_one_of_two_removed_by_the_button_leaves_the_other_removed(self):
        self.start(WEB_HE)
        for key in ('media.image.generate', 'game.matchmaking'):
            self.h.dismiss(key)
        self.assertEqual(sorted(self.dismissed()), ['game.matchmaking', 'media.image.generate'])
        self.say('תחזיר את הלובי')
        self.assertEqual(self.dismissed(), ['media.image.generate'])

    def test_a_part_that_must_stay_while_it_works_is_removed_while_it_blocks(self):
        blocked = ['game.matchmaking', 'integration.payment']
        for text in ('תבנה בלי', 'build without it'):
            reading = CR.read(text, plan_keys=blocked, blocked=blocked, dismissed=[])
            self.assertEqual((reading.action, sorted(reading.keys), reading.left), ('remove', blocked, []), text)
            self.assertIn('תשלום', CR.say(reading, 'he'), text)
        named = CR.read('בלי לובי', plan_keys=blocked, blocked=blocked, dismissed=[])      # a name removes what it names, nothing more
        self.assertEqual((named.keys, named.left, named.still), (['game.matchmaking'], [], ['integration.payment']))
        self.assertNotIn('לאשר את התוכנית שוב', CR.say(named, 'he'))
        working = CR.read('בלי תשלום', plan_keys=blocked, blocked=['game.matchmaking'], dismissed=[])      # it works: it stays
        self.assertNotIn('integration.payment', (working.keys if working else []))

    def test_a_question_about_the_way_back_does_not_bring_anything_back(self):
        self.start(WITH_MAP)
        self.say('תבנו בלי')
        for text in ('תחזיר את הלובי?', 'תחזיר את המפה?', 'bring back the map?'):
            self.say(text)
            self.assertEqual(self.gone(), ['game.matchmaking', 'integration.maps'], text)

    def test_what_goes_with_a_removable_item_is_not_reported_as_one_that_must_stay(self):
        # the hotel with a map and a lobby: "without the map" leaves the lobby (removable); its multiplayer goes with it
        for text in ('בלי מפה', 'לא צריך את המפה', 'without maps'):
            self.setUp()
            self.start(WITH_MAP)
            turn = self.say(text)
            self.assertNotIn('חייב להישאר', turn.reply, text)
            self.assertNotIn('must stay', turn.reply, text)
            self.assertEqual(self.gone(), ['integration.maps'], text)       # the lobby was not named: it stays
            blocked = ['integration.maps', 'game.matchmaking', 'game.multiplayer']
            reading = CR.read(text, plan_keys=blocked, blocked=blocked, dismissed=[])
            self.assertEqual((reading.keys, reading.left, reading.still), (['integration.maps'], [], ['game.matchmaking']), text)
            self.assertNotIn('מרובה משתתפים', CR.say(reading, 'he'), text)

    def test_an_ordinary_message_computes_no_plan_for_the_removal_check(self):
        self.start(WEB_HE)
        sup = self._sup()
        row = self.h.repo.latest('prj_1')
        calls = []
        real = sup.admission
        sup.admission = lambda *a, **k: calls.append(a) or real(*a, **k)
        for text in ('תוסיפו גלריית תמונות של החדרים', 'שנו את הצבע לירוק', 'מה המחיר', 'כן'):
            self.assertIsNone(sup._chat_removal('prj_1', 'usr_1', row, text, 'he'), text)
        self.assertEqual(calls, [], 'a plan was computed for a sentence that cannot be a removal')
        self.assertIsNotNone(sup._chat_removal('prj_1', 'usr_1', row, 'תבנה בלי', 'he'))
        self.assertEqual(len(calls), 2)       # the plan, and once more to check that the approval the answer promises is really open

    def test_what_was_removed_is_listed_among_what_is_not_built(self):
        self.start(WEB_HE)
        self.say('תבנה בלי')
        excluded = d.summary(self.h.repo.latest('prj_1').brief, 'he')['excluded']
        self.assertIn('שידוך שחקנים', excluded)

    def test_a_message_about_something_else_is_not_a_removal(self):
        self.start(WEB_HE)
        for text in ('שנו את הצבע לירוק, בלי כחול', 'תורידו את הכותרת הגדולה', 'בלי לשכוח את הטלפון', 'אל תבנו בלי הלובי',
                     'המשחק בלי לובי הוא משעמם, תוסיפו לובי?', 'remove the footer'):
            self.say(text)
            self.assertEqual(self.dismissed(), [], text)

    def test_a_later_edit_in_the_chat_keeps_what_was_removed_and_the_spec_says_it(self):
        self.start(WEB_HE)
        self.say('תבנה בלי')
        for text in ('תוסיפו גם גלריית תמונות של החדרים', 'שנו את הצבע לירוק'):       # edits of the request, in the real chat
            turn = self.say(text)
            self.assertEqual(self.dismissed(), ['game.matchmaking'], text)
        self.assertIn('שידוך שחקנים הסרתם מהתוכנית', turn.reply)           # the summary the customer approves says what is not built

    def test_the_way_back_in_the_chat(self):
        self.start(WEB_HE)
        self.say('תבנה בלי')
        turn = self.say('תחזיר את הלובי')
        self.assertEqual(self.dismissed(), [])
        self.assertIn('החזרתי לתוכנית', turn.reply)
        self.h.complete()
        self.assertTrue(GAME <= set(capability_keys(self.h.plan())))

    def test_chat_and_button_share_one_record_and_one_way_back(self):
        self.start(WEB_HE)
        self.say('תבנה בלי')                                              # the chat removes ...
        self.h.complete()
        back = self.h.dismiss('game.matchmaking', 'restore')              # ... the screen brings it back
        self.assertTrue(GAME <= set(capability_keys(back)))
        self.h.dismiss('game.matchmaking')                                # the screen removes ...
        self.say('תחזיר את שידוך שחקנים')                                 # ... the chat brings it back
        self.assertEqual(self.dismissed(), [])

    def test_chat_and_button_write_exactly_the_same_record(self):
        self.start(WEB_HE)
        self.say('תבנה בלי')
        by_chat = self.h.repo.latest('prj_1').brief
        self.h.complete()
        self.h.dismiss('game.matchmaking', 'restore')
        self.h.dismiss('game.matchmaking')                                 # the same removal, by the screen's button
        by_button = self.h.repo.latest('prj_1').brief
        self.assertEqual(by_chat.hints.get('dismissed'), by_button.hints.get('dismissed'))
        self.assertEqual(CD.prompt_line(by_chat), CD.prompt_line(by_button))
        self.assertTrue(by_button.hints.get('dismissed'))


if __name__ == '__main__':
    unittest.main()
