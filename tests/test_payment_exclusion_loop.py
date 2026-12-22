"""A declined payment integration must not block the owner's intake conversation.

The production brief said "payment at the studio; do not build payment on the
site". Its validated not_required decision survived every brief revision, but
the feasibility check still reported an unavailable payment integration.
"""
import unittest

from omni_prod import discovery
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake.contract import build as build_requirements
from omni_prod.planning.feasibility import assess
from omni_prod.semantic_capabilities import overrides
from tests.test_conversation_os import MemoryBriefs, MemoryConversationStore
from tests.test_unpriced_capability import BARBER


class PaymentExclusionLoop(unittest.TestCase):
    @staticmethod
    def _brief(prompt, evidence):
        brief = discovery.start(prompt)
        brief.semantic_decisions = [{
            'key': 'integration.payment', 'decision': 'not_required',
            'evidence': evidence, 'reason': 'The customer excluded online payment',
        }]
        return brief

    def test_payment_at_the_studio_is_not_a_payment_integration(self):
        sentence = 'התשלום בסטודיו. אל תבנה תשלום באתר.'
        brief = self._brief('אתר לסטודיו עם מחירון שיעורים. ' + sentence, sentence)
        self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt),
                         {'integration.payment': 'not_required'})
        contract = build_requirements(brief)
        self.assertNotIn('payments', {item['kind'] for item in contract.integrations})
        self.assertNotIn('integration: payments', {item.item for item in assess(contract).findings})

    def test_a_real_online_payment_request_cannot_be_silently_removed(self):
        brief = self._brief('אתר לסטודיו. צריך תשלום באשראי באתר.', 'צריך תשלום באשראי באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {})
        self.assertIn('payments', {item['kind'] for item in build_requirements(brief).integrations})

    def test_a_positive_request_after_a_negative_clause_still_counts(self):
        prompt = 'אתר לסטודיו. בלי תשלום באתר, אבל כן צריך סליקה באשראי באתר.'
        brief = self._brief(prompt, 'בלי תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})
        self.assertIn('payments', {item['kind'] for item in build_requirements(brief).integrations})

    def test_not_only_payment_is_still_an_explicit_request(self):
        prompt = 'אני רוצה לא רק תשלום באתר אלא גם הזמנות.'
        brief = self._brief(prompt, 'לא רק תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})

    def test_refusing_to_give_up_payment_keeps_the_request(self):
        prompt = 'אני לא מתכוון לוותר על תשלום באתר.'
        brief = self._brief(prompt, 'לא מתכוון לוותר על תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})

    def test_double_negation_keeps_the_payment_request(self):
        prompt = 'לא בלי תשלום באתר.'
        brief = self._brief(prompt, 'לא בלי תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})

    def test_no_need_for_payment_is_an_exclusion(self):
        prompt = 'המחירון מוצג באתר. אין צורך בתשלום באתר.'
        brief = self._brief(prompt, 'אין צורך בתשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt),
                         {'integration.payment': 'not_required'})

    def test_do_not_build_any_payment_is_an_exclusion(self):
        prompt = 'המחירון מוצג באתר. אל תבנה שום תשלום באתר.'
        brief = self._brief(prompt, 'אל תבנה שום תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt),
                         {'integration.payment': 'not_required'})


    def test_the_other_ways_people_say_no_payment_end_the_loop(self):
        for sentence in ('לא לחבר תשלום באשראי.', 'לא לשים תשלום באתר.', 'אל תחבר סליקה באתר.', 'האתר לא יכלול תשלום באשראי.',
                         'אל תשים דף תשלום באתר.', 'לא מעוניין בתשלום באתר.', 'תוריד את התשלום באתר.', 'בלי סליקה.', 'no online payment.'):
            with self.subTest(sentence=sentence):
                brief = self._brief('אתר לסטודיו עם מחירון שיעורים. ' + sentence, sentence)
                self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {'integration.payment': 'not_required'})
                contract = build_requirements(brief)
                self.assertNotIn('payments', {item['kind'] for item in contract.integrations})
                self.assertNotIn('integration: payments', {item.item for item in assess(contract).findings})

    def test_a_denied_opt_out_is_a_payment_request(self):
        for sentence in ('אי אפשר בלי תשלום באתר.', 'אל תוריד את התשלום באתר.', 'לא להסיר את התשלום באתר.',
                         'You cannot sell here without online payment.', 'תוריד את הטלפון ותוסיף תשלום באתר.', 'אין בעיה, תוסיף תשלום באתר.'):
            with self.subTest(sentence=sentence):
                brief = self._brief('אתר לסטודיו. ' + sentence, sentence)
                self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {})


    def test_a_refusal_with_more_to_it_is_never_a_dropped_payment(self):
        for sentence in ('תוריד את הסליקה לתחתית העמוד.', 'לא להוסיף תשלום באתר בעמוד הבית, רק בסל.', 'אל תבנה סליקה בעצמך, תחבר טרנזילה.',
                         'אל תוסיף תשלום באתר, רק בעגלה.', 'אל תבנה סליקה, תחבר טרנזילה.',
                         "Don't build checkout yourself, use a ready one.", 'אל תבנה תשלום באתר דרך פייפאל אלא בביט.',
                         'אני לא רוצה אתר בלי תשלום באתר.', 'אי-אפשר בלי תשלום באתר.', "I don't want a site without online payment."):
            with self.subTest(sentence=sentence):
                brief = self._brief('אתר לסטודיו. ' + sentence, sentence)
                self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {})

    def test_two_refusals_in_one_clause_are_two_refusals(self):
        for sentence in ('לא צריך הרשמה ולא צריך תשלום באתר.', 'בלי הרשמה ובלי תשלום באתר.', 'שלא יהיה תשלום באתר.', "I don't want online payment."):
            with self.subTest(sentence=sentence):
                brief = self._brief('אתר לסטודיו. ' + sentence, sentence)
                self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {'integration.payment': 'not_required'})

    def test_the_approved_contract_reads_the_customers_words_not_our_note(self):
        from omni_prod.product_architect import ProductArchitect
        sentence = 'אל תבנה תשלום באתר.'
        brief = self._brief('אתר תדמית לסטודיו עם מחירון שיעורים, בלי התחברות. ' + sentence, sentence)
        self.assertEqual(brief.semantic_decisions[0]['reason'], 'The customer excluded online payment')     # our note holds the words of a request
        contract = ProductArchitect().compile(discovery.build_prompt(brief)[0], project_id='p1', contract_version=1)
        self.assertNotIn('payments', contract.required_integrations)


class TheAnswerIsFinal(unittest.TestCase):
    """The check says "payments are not available yet; write to me if you want it built without". Until #753 no answer to it was recorded."""

    def setUp(self):
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {}, admission=lambda *a: {'can_build': True})

    def say(self, **turn):
        return self.sup.turn(project_id='p1', account_id='a1', lang='he', **turn)

    def blocked_on_payment(self):
        self.setUp()
        self.say(message=BARBER + ' צריך תשלום באשראי באתר.')
        self.say(answers={'personal_data': 'yes'})
        self.say(answers={'access_scope': 'internal_link'})
        turn = self.say(message='תחליט אתה')
        self.assertEqual(turn.blocked, ['integration: payments'])

    def left_out(self):
        return discovery.customer_exclusions(self.briefs.latest('p1').brief)

    def test_every_plain_answer_ends_the_question_for_good(self):
        for answer in ('תבנה בלי', 'כן', 'בלי זה', 'טוב, בלי זה', 'אני לא צריך תשלום באתר', 'כבר אמרתי, בלי תשלום באתר', 'without it'):
            with self.subTest(answer=answer):
                self.blocked_on_payment()
                turn = self.say(message=answer)
                self.assertEqual(self.left_out(), ['integration.payment'])
                self.assertFalse(getattr(turn, 'blocked', None))
                self.assertNotIn('תשלומים וסליקה עדיין לא זמין', turn.reply)
                again = self.say(message='הצבע המרכזי כחול')
                self.assertFalse(getattr(again, 'blocked', None))

    def test_wanting_the_payment_is_not_an_answer_to_build_without_it(self):
        for message in ('אי אפשר בלי תשלום באתר', 'לא, אני חייב תשלום באתר', 'אל תוותר על התשלום', 'מה הצבע של האתר?', 'הצבע המרכזי כחול',
                        'לא בלי תשלום', 'בלי תשלום במזומן, רק באשראי'):
            with self.subTest(message=message):
                self.blocked_on_payment()
                self.say(message=message)
                self.assertEqual(self.left_out(), [])

    def test_a_yes_counts_only_right_after_the_sentence_that_asked(self):
        self.blocked_on_payment()
        self.say(message='אי אפשר בלי תשלום באתר')
        self.store.messages_for('p1', limit=6)[-1]['interpretation'].pop('blocked', None)
        self.say(message='כן')
        self.assertEqual(self.left_out(), [])


    def test_with_the_apps_own_plan_the_older_removal_goes_first_and_the_payment_answer_ends_it(self):
        """The real supervisor of the app with its real plan and price check (tests/capability_dismissal_harness.py): a game blocked by matchmaking
        AND by payment. "build without" takes out what the plan screen may remove; "no payment", the next answer, ends the payment question too."""
        from unittest.mock import patch
        from omni_prod import capability_dismissal, investor_app
        from tests.capability_dismissal_harness import Harness, WEB_HE
        store = MemoryConversationStore()
        with Harness() as h, patch.object(investor_app, '_conversation_store', return_value=store), \
                patch.object(investor_app, '_project_context', return_value=lambda pid: {}):
            sup = lambda: investor_app._supervisor('tenant', 'usr_1')
            say = lambda text: sup().turn(project_id='prj_1', account_id='usr_1', message=text, lang='he')
            h.chat_start(sup, WEB_HE + ' התשלום על ההזמנה באשראי.', 'he')
            first = say('תבנה בלי')
            self.assertEqual(capability_dismissal.dismissed_keys(h.repo.latest('prj_1').brief), ['game.matchmaking'])
            self.assertIn('עדיין חסומה', first.reply)
            second = say('בלי תשלום')
            self.assertEqual(discovery.customer_exclusions(h.repo.latest('prj_1').brief), ['integration.payment'])
            self.assertFalse(getattr(second, 'blocked', None))
            h.complete()
            self.assertTrue(h.plan()['can_build'])


if __name__ == '__main__':
    unittest.main()
