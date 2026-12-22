"""A declined payment integration must not block the owner's intake conversation.

The production brief said "payment at the studio; do not build payment on the
site". Its validated not_required decision survived every brief revision, but
the feasibility check still reported an unavailable payment integration.
"""
import time
import unittest
from unittest.mock import patch

from omni_prod import capability_dismissal, discovery, investor_app, product_architect, semantic_capabilities
from omni_prod.capability_dismissal import with_dismissed
from omni_prod.conversation import chat_removal, supervisor
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake.contract import build as build_requirements
from omni_prod.planning.feasibility import assess
from omni_prod.semantic_capabilities import overrides
from tests.capability_dismissal_harness import CHAT_ANSWERS, Harness, WEB_HE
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
                         'אל תוסיף תשלום באתר, רק בעגלה.', 'אל תבנה סליקה, תחבר טרנזילה.', 'בלי תשלום באתר. רק בסל.',
                         "Don't build checkout yourself, use a ready one.", 'אל תבנה תשלום באתר דרך פייפאל אלא בביט.',
                         'אני לא רוצה אתר בלי תשלום באתר.', 'אי-אפשר בלי תשלום באתר.', "I don't want a site without online payment.",
                         'אסור שלא יהיה תשלום באתר.', 'לא הגיוני שאין תשלום באתר.', "It's not that I don't want online payment.",
                         'תוריד את התשלום באתר, תעביר אותו לסוף הטופס.', 'אל תבנו סליקה, יש לנו כבר חשבון בטרנזילה, תתחברו אליו.',
                         'בלי תשלום באתר אין לי עסק.', 'חבל שאין תשלום באתר.', 'בלי הרשמה ועם תשלום באתר.', 'no login, with online payment.',
                         'אי אפשר, בלי תשלום באתר.', 'זה לא יעבוד, בלי תשלום באתר.', "It will not work, without online payment.",
                         'אל תבנו סליקה. החשבון שלנו בטרנזילה.', 'האתר הקודם היה בלי תשלום באתר.', 'מה יקרה בלי תשלום באתר?'):
            with self.subTest(sentence=sentence):
                brief = self._brief('אתר לסטודיו. ' + sentence, sentence)
                self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {})

    def test_the_guard_reads_a_very_long_request_quickly(self):
        for text in ('בלי תשלום באתר, ' * 3500, 'לא צריך ' * 7000 + 'תשלום באתר', 'no online payment and ' * 2300):
            start = time.monotonic()
            overrides([{'key': 'integration.payment', 'decision': 'not_required'}], prompt=text)
            self.assertLess(time.monotonic() - start, 2)

    def test_what_the_plan_screen_removed_is_not_asked_about_again(self):
        brief = discovery.start('אתר לסטודיו עם מפה אינטראקטיבית.')
        self.assertIn('maps', {i['kind'] for i in build_requirements(brief).integrations})
        self.assertNotIn('maps', {i['kind'] for i in build_requirements(with_dismissed(brief, ['integration.maps'])).integrations})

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


PAYMENT = 'integration.payment'


class TheAnswerIsFinal(unittest.TestCase):
    """The check says "payments are not available yet; build without them?". Until #753 no answer to it was recorded, and it came back for ever."""

    def setUp(self):
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {}, admission=lambda *a: {'can_build': True})

    def say(self, message='', **turn):
        return self.sup.turn(project_id='p1', account_id='a1', lang='he', message=message, **turn)

    def blocked_on_payment(self):
        self.setUp()
        self.say(BARBER + ' צריך תשלום באשראי באתר.')
        self.say(answers={'personal_data': 'yes'})
        self.say(answers={'access_scope': 'internal_link'})
        self.asked_with_buttons(self.say('תחליט אתה'))

    def asked_with_buttons(self, turn):
        self.assertEqual(turn.blocked, ['integration: payments'])
        self.assertEqual([q.id for q in turn.questions], ['unavailable'])
        self.assertEqual([o.value for o in turn.questions[0].options], ['build_without', 'add_later'])

    def left_out(self):
        return discovery.customer_exclusions(self.briefs.latest('p1').brief)

    def test_every_plain_answer_ends_the_question_for_good(self):
        for answer in ('תבנה בלי', 'כן', 'בלי זה', 'טוב, בלי זה', 'אני לא צריך תשלום באתר', 'כבר אמרתי, בלי תשלום באתר', 'without it', 'בלי תשלום',
                       'לא צריך תשלום באתר, תודה', 'אין צורך בתשלום באתר', 'בלי תשלום באתר ובלי הרשמה', "I don't need payments", 'אוקיי תמשיך'):
            with self.subTest(answer=answer):
                self.blocked_on_payment()
                turn = self.say(answer)
                self.assertEqual(self.left_out(), [PAYMENT])
                self.assertFalse(turn.blocked)
                self.assertNotIn('תשלומים וסליקה עדיין לא זמין', turn.reply)
                self.assertFalse(self.say('הצבע המרכזי כחול').blocked)

    def test_the_button_ends_it_too(self):
        self.blocked_on_payment()
        self.assertFalse(self.say(answers={'unavailable': 'build_without'}).blocked)
        self.assertEqual(self.left_out(), [PAYMENT])

    def test_wanting_the_payment_is_not_an_answer_to_build_without_it(self):
        for message in ('אי אפשר בלי תשלום באתר', 'לא, אני חייב תשלום באתר', 'אל תוותר על התשלום', 'מה הצבע של האתר?', 'הצבע המרכזי כחול',
                        'לא בלי תשלום', 'בלי תשלום במזומן, רק באשראי', 'לא אני רוצה תשלום באתר', 'No I want payments', 'אל תשכח את התשלום',
                        'אל תבטל את התשלום', 'אני לא מוותר על תשלום באתר', 'בלי הרשמה ועם תשלום באתר', 'תוריד את המפה ותשאיר תשלום',
                        'אין לי תשלום באתר ואני רוצה', 'בלי תשלום אין לי עסק', 'לא רוצה תשלום במזומן, רוצה באשראי', 'אני לא בטוח שצריך תשלום',
                        "don't forget payments", 'תבנה בלי ותוסיפו תשלום', 'בלי זה, נוסיף תשלום', 'כן, עם תשלום'):
            with self.subTest(message=message):
                self.blocked_on_payment()
                self.say(message)
                self.assertEqual(self.left_out(), [])

    def test_a_doubt_is_asked_again_with_the_buttons_however_often(self):
        """A question shown twice used to lose its buttons and send the customer to another tab: the loop, by another door."""
        self.blocked_on_payment()
        for message in ('הצבע המרכזי כחול', 'אל תשכח את התשלום', 'לא אני רוצה תשלום באתר', 'אי אפשר בלי תשלום באתר', 'אל תשכח את התשלום'):
            self.asked_with_buttons(self.say(message))
        self.say('בלי תשלום')
        self.assertEqual(self.left_out(), [PAYMENT])

    def test_a_change_of_mind_brings_the_payment_back(self):
        for message in ('התחרטתי, אני כן רוצה תשלום באשראי באתר', 'אני חייב תשלום באתר', 'תחזיר את התשלום', 'I do want online payments', 'אי אפשר בלי תשלום באתר'):
            with self.subTest(message=message):
                self.blocked_on_payment()
                self.say('בלי תשלום')
                self.asked_with_buttons(self.say(message))
                self.assertEqual(self.left_out(), [])
        for message in ('לא צריך תשלום באתר', 'הצבע המרכזי כחול', 'למה אין תשלום?'):
            with self.subTest(message=message):
                self.blocked_on_payment()
                self.say('בלי תשלום')
                self.assertFalse(self.say(message).blocked)
                self.assertEqual(self.left_out(), [PAYMENT])

    def test_a_yes_counts_only_right_after_the_sentence_that_asked(self):
        self.blocked_on_payment()
        self.store.messages_for('p1', limit=6)[-1]['interpretation'].update(asked=['unavailable', 'color'])
        self.say('כן')
        self.assertEqual(self.left_out(), [])


class WithTheAppsOwnPlan(unittest.TestCase):
    """The real supervisor of the app with its real plan and price check: a site blocked by matchmaking (removed on the plan screen) AND by payment."""

    def chat(self, h, wish, *answers):
        with patch.object(investor_app, '_conversation_store', return_value=MemoryConversationStore()), \
                patch.object(investor_app, '_project_context', return_value=lambda pid: {}):
            say = lambda text='', **kw: investor_app._supervisor('tenant', 'usr_1').turn(project_id='prj_1', account_id='usr_1', message=text, lang='he', **kw)
            turn = say(WEB_HE + ' ' + wish)
            for _ in range(10):
                if turn.blocked:
                    break
                turn = say(answers={q.id: CHAT_ANSWERS.get(q.id, discovery.DELEGATE) for q in turn.questions})
            self.assertEqual([q.id for q in turn.questions], ['unavailable'])
            for answer in answers:
                turn = say(answer)
                while turn.questions and turn.questions[0].id != 'unavailable':       # what the chat still asks about the site itself
                    turn = say(answers={q.id: CHAT_ANSWERS.get(q.id, discovery.DELEGATE) for q in turn.questions})
            return turn, h.repo.latest('prj_1').brief

    def test_a_named_refusal_leaves_out_only_what_it_names(self):
        """Payment is asked about first; matchmaking, blocked by its price, is not named by the customer, so it stays until they say so."""
        with Harness() as h:
            _turn, brief = self.chat(h, 'התשלום על ההזמנה באשראי.', 'אני לא צריך תשלום באתר')
            self.assertEqual(discovery.customer_exclusions(brief), [PAYMENT])
            self.assertEqual(capability_dismissal.dismissed_keys(brief), [])
        with Harness() as h:
            self._everything_is_gone(h, *self.chat(h, 'התשלום על ההזמנה באשראי.', 'אני לא צריך תשלום באתר', 'תבנה בלי'))

    def test_build_without_it_leaves_out_everything_that_blocks_at_once(self):
        """The owner, 2026-12-21: "in an ordinary chat I tell it to build without, and that is it"."""
        for said in ('תבנה בלי', 'תבנו בלי זה', 'build without it'):
            with self.subTest(said=said), Harness() as h:
                self._everything_is_gone(h, *self.chat(h, 'התשלום על ההזמנה באשראי.', said))

    def _everything_is_gone(self, h, turn, brief):
        self.assertEqual(discovery.customer_exclusions(brief), [PAYMENT])
        self.assertEqual(capability_dismissal.dismissed_keys(brief), ['game.matchmaking'])
        self.assertIn('הסרתי מהתוכנית: שידוך שחקנים', turn.reply)
        self.assertNotIn('חסומה', turn.reply)
        h.complete()
        self.assertTrue(h.plan()['can_build'])

    def test_sending_that_the_customer_gave_up_does_not_come_back_as_a_service_that_must_stay(self):
        for wish, said, key in (('שליחת מייל אישור אוטומטי לאורח.', 'בלי מיילים', 'integration.email'),
                                ('לשלוח לאורח הודעת sms לפני ההגעה.', 'תבנה בלי', 'integration.messaging')):
            with self.subTest(wish=wish), Harness() as h:
                _turn, brief = self.chat(h, wish, said)
                self.assertEqual(discovery.customer_exclusions(brief), [key])
                if not capability_dismissal.dismissed_keys(brief):
                    h.dismiss('game.matchmaking')
                h.complete()
                plan = h.plan()
                self.assertTrue(plan['can_build'], plan['blockers'])

    def test_giving_up_the_mail_does_not_give_up_another_way_of_sending(self):
        text = 'שליחת מייל אישור לאורח, וגם לשלוח לו הודעת sms.'
        kinds = lambda declined: {r.kind for r in product_architect._infer_infrastructure(text, (), no_login=True, declined=declined)}
        self.assertIn('outbound', kinds(()))
        self.assertIn('outbound', kinds(('integration.email',)))
        self.assertNotIn('outbound', kinds(('integration.email', 'integration.messaging')))

    MAP, MAIL = 'integration.maps', 'integration.email'

    def _after(self, wish, *said):
        with Harness() as h:
            turn, brief = self.chat(h, wish, *said)
            return discovery.customer_exclusions(brief), list(turn.blocked or [])

    def test_insisting_on_a_map_or_on_mail_never_drops_it(self):
        """The third review of #753: "I cannot do without the map" left the map out, the opposite of what was written."""
        for wish, item, said in (
                *(('צריך מפה אינטראקטיבית.', 'integration: maps', s) for s in (
                    'אי אפשר בלי המפה', 'בלי מפה, אין לי עסק', 'תוריד את המפה, תשים אותה בסוף', 'אין מצב בלי מפה', 'impossible without the map',
                    'drop the map and use a bigger one', 'תבנה בלי ותוסיפו מפה', 'בלי זה, נוסיף מפה', 'אי אפשר בלי המפה, אחר כך נדבר')),
                ('שליחת מייל אישור ללקוח.', 'integration: email', 'אי אפשר בלי שליחת מיילים')):
            with self.subTest(said=said):
                self.assertEqual(self._after(wish, said), ([], [item]))

    def test_what_follows_build_without_it_can_take_it_back(self):
        wish = 'צריך מפה אינטראקטיבית. התשלום על ההזמנה באשראי.'
        for said in ('בלי זה תודה רבה אבל לא מתאים לי', 'without it now the site is useless'):
            with self.subTest(said=said):
                self.assertEqual(self._after(wish, said)[0], [])
        for said in ('תבנה בלי', 'בלי זה, תודה רבה', 'תבנה בלי ותמשיך', 'תבנו בלי, ונוסיף אחר כך'):
            with self.subTest(said=said):
                self.assertEqual(set(self._after(wish, said)[0]), {self.MAP, PAYMENT})

    def test_a_plain_no_to_the_map_still_ends_the_question(self):
        for said in ('בלי מפה', 'בלי המפה, תודה', 'לא צריך מפה', 'without the map', 'תוריד את המפה', 'תבנו בלי המפה, ונוסיף אחר כך', 'כן'):
            with self.subTest(said=said):
                self.assertEqual(self._after('צריך מפה אינטראקטיבית.', said), ([self.MAP], []))

    def test_giving_up_mail_asks_about_the_message_they_also_wanted(self):
        """Without the mail words nothing said "send", so the WhatsApp message was built without and never mentioned."""
        for other in ('לשלוח ללקוח גם הודעת וואטסאפ.', 'לשלוח ללקוח גם הודעת טקסט.'):
            with self.subTest(other=other):
                wish = 'שליחת מייל אישור ללקוח. ' + other
                self.assertEqual(self._after(wish, 'בלי מיילים'), ([self.MAIL], ['integration: sms']))
                self.assertEqual(self._after(wish, 'בלי מיילים', 'כן')[0], [self.MAIL, 'integration.messaging'])
        self.assertEqual(self._after('שליחת מייל אישור ללקוח. כפתור וואטסאפ בתחתית העמוד.', 'בלי מיילים'), ([self.MAIL], []))     # a link sends nothing

    def test_a_contact_on_whatsapp_beside_mail_sends_nothing(self):
        """The fourth review of #753: a WhatsApp number beside the mail blocked the build once mail was given up."""
        for link in ('וואטסאפ: 050-1234567.', 'יצירת קשר בוואטסאפ 050-1234567.', 'הזמנת תור דרך וואטסאפ.', 'טלפון, מייל ווואטסאפ בעמוד צור קשר.', 'אייקון וואטסאפ בפוטר.',
                     'שיתוף בוואטסאפ.', 'Contact us on WhatsApp.', 'שלחו לנו הודעת וואטסאפ.', 'כפתור ירוק של וואטסאפ.', 'אייקון וואטסאפ בכל העמודים.', 'הזמנות דרך וואטסאפ.', 'Contact us via WhatsApp.'):
            with self.subTest(link=link):
                self.assertEqual(self._after('שליחת מייל אישור ללקוח. ' + link, 'בלי מיילים'), ([self.MAIL], []))
        with Harness() as h:               # and the plan the build reads is not blocked by the link either
            _turn, brief = self.chat(h, 'שליחת מייל אישור ללקוח. וואטסאפ: 050-1234567.', 'בלי מיילים')
            if not capability_dismissal.dismissed_keys(brief):
                h.dismiss('game.matchmaking')
            h.complete()
            self.assertTrue(h.plan()['can_build'], h.plan()['blockers'])

    def test_later_does_not_excuse_what_they_cannot_do_without(self):
        for wish, item, said in (('התשלום על ההזמנה באשראי.', 'integration: payments', 'בלי תשלום באתר, אין לי עסק, נדבר אחר כך'),
                                 ('צריך מפה אינטראקטיבית.', 'integration: maps', 'בלי המפה, אין טעם, אחר כך נדבר'),
                                 ('צריך מפה אינטראקטיבית.', 'integration: maps', 'בלי זה, אחר כך נדבר, אי אפשר לעבוד'),
                                 ('שליחת מייל אישור ללקוח. ניוזלטר שבועי.', 'integration: email', 'אי אפשר בלי ניוזלטר')):
            with self.subTest(said=said):
                self.assertEqual(self._after(wish, said), ([], [item]))

    def test_thanks_and_later_may_stand_beside_a_refusal(self):
        for said in ('לא צריך את המפה הזאת', 'בלי זה תודה רבה ושיהיה לך יום טוב', 'תבנה בלי ואין בעיה', 'without it now, no problem', 'תבנה בלי, נוסיף מפה אחר כך',
                     'בלי המפה, אחר כך נוסיף אותה', 'without the map, we will add it later', 'بدون هذا، شكرا', 'نعم بدون هذا', 'بدون خريطة'):
            with self.subTest(said=said):
                self.assertEqual(self._after('צריך מפה אינטראקטיבית.', said), ([self.MAP], []))

    def test_a_second_wish_beside_the_refusal_drops_nothing(self):
        """The fifth review of #753: a reader that accepted a refusal with its reason dropped the payment asked for in the same sentence."""
        for said in ('לא רוצה סליקה, רוצה שהלקוחות ישלמו באתר', 'לא צריך stripe, יש לנו PayMe', 'בלי paypal אבל עם אשראי', 'without stripe but with visa',
                     'בלי תשלום באתר, אין טעם', 'without payments, no business', 'no payments, no users', 'בלי סליקה, שישלמו ישירות בכרטיס אשראי', 'לא צריך סליקה, תוסיף תשלום באשראי במקום', 'לא רוצה סליקה, רוצה שיקנו בחנות',
                     'בלי תשלום באתר, הלקוחות חייבים לשלם במזומן וזה לא טוב', 'no checkout, customers pay directly in the form', 'בלי תשלום באתר, לא צריך אתר', 'תוריד את התשלום כי הוא מופיע פעמיים', 'לא צריך תשלום באתר, רק בסל', 'בלי סליקה, תוסיפו תשלום באתר בנפרד', 'בלי paypal'):
            with self.subTest(said=said):
                self.assertEqual(self._after('התשלום על ההזמנה באשראי.', said), ([], ['integration: payments']))
        for said in ('לא צריך מפה, אותה תשים בסוף', 'לא רוצה מפה, אני רוצה שתי מפות', 'בלי מפה, האתר חסר ערך', 'לא צריך מפה, יש לנו קישור לוויז'):
            with self.subTest(said=said):
                self.assertEqual(self._after('צריך מפה אינטראקטיבית.', said), ([], ['integration: maps']))
                self.assertEqual(self._after('צריך מפה אינטראקטיבית.', said, 'בלי מפה'), ([self.MAP], []))      # and a plain no ends it at once

    def test_a_brand_alone_refuses_no_payment_in_the_first_message(self):
        decided = [{'key': PAYMENT, 'decision': 'not_required', 'reason': 'x'}]
        for wish in ('Build without paypal. Customers use checkout.', 'בלי paypal. הלקוחות משלמים באשראי.', 'בלי סליקה, תוסיפו תשלום באתר בנפרד.', "Don't add paypal, we will add checkout separately.", 'לא צריך paypal.'):
            with self.subTest(wish=wish):
                self.assertNotIn(PAYMENT, semantic_capabilities.overrides(decided, prompt=wish))
        self.assertIn(PAYMENT, semantic_capabilities.overrides(decided, prompt='אתר למספרה, בלי תשלום באתר.'))

    def test_the_price_of_the_refusal_or_the_next_sentence_can_take_it_back(self):
        decided = [{'key': PAYMENT, 'decision': 'not_required', 'reason': 'x'}]
        for wish in ('אני בעל חנות, בלי תשלום באתר, אין מכירות.', 'בלי סליקה, אין עסק.', 'Without online payment, no business.', 'No checkout. Customers pay by card on each page.',
                     'No checkout. Customers pay by card at the end of the form.', 'בלי סליקה. הלקוחות משלמים באשראי באתר או במקום.', 'בלי סליקה, הלקוחות משלמים באתר או במקום.',
                     'בלי סליקה. הלקוח קונה כרטיסייה באתר.', 'No checkout. Let customers buy class passes online.',
                     'בלי סליקה, הלקוחות קונים בחנות המקוונת.', 'בלי סליקה. שישלמו ישירות בטופס.', 'בלי סליקה. למכור כרטיסיות אונליין.'):
            with self.subTest(wish=wish):
                self.assertNotIn(PAYMENT, semantic_capabilities.overrides(decided, prompt=wish))
        for wish in ('לא צריך הרשמה ולא צריך תשלום באתר.', 'בלי תשלום באתר. הלקוחות משלמים במקום.', 'בלי תשלום באתר ובלי גלריה.', 'בלי משתמשים ובלי תשלום באתר.',
                     'No checkout. Free of charge.', 'No online payment. Clients pay the instructor directly.', 'אין צורך בתשלום באתר, התשלום במקום.', 'בלי תשלום באתר. לקוחות משלמים באשראי במקום.'):
            with self.subTest(wish=wish):
                self.assertIn(PAYMENT, semantic_capabilities.overrides(decided, prompt=wish))

    def test_a_message_the_product_sends_is_asked_about(self):
        for wish in ('לשלוח לי הודעת וואטסאפ על כל הזמנה.', 'הודעת וואטסאפ אוטומטית ללקוח אחרי הזמנה.', 'לשלוח ללקוח אישור במייל, בוואטסאפ.', 'לעדכן את הלקוח בוואטסאפ.',
                     'Notify the customer on WhatsApp.', 'סמס ללקוח יום לפני התור.', 'שלחו לנו הודעת וואטסאפ על כל הזמנה חדשה.', 'Text us on WhatsApp when an order arrives.', 'לשלוח ללקוח אישור דרך וואטסאפ.', 'Send a confirmation via WhatsApp.', "Send a WhatsApp to the customer's phone.",
                     'לשלוח לנו את ההזמנה בוואטסאפ.', 'לשתף את הלקוח בסטטוס ההזמנה בוואטסאפ.', 'להעביר לי את הפניות מהאתר דרך וואטסאפ.', 'הפניות מהאתר נכנסות דרך וואטסאפ.', 'Verification code by SMS to the phone.',
                     'הזמנת תור עם אימות בסמס.', 'הזמנה חדשה מהאתר נכנסת לוואטסאפ של העובדים.', 'כפתור שמעביר את הפנייה לוואטסאפ של המנהל.'):
            with self.subTest(wish=wish):
                self.assertEqual(self._after('שליחת מייל אישור ללקוח. ' + wish, 'בלי מיילים'), ([self.MAIL], ['integration: sms']))

    def test_a_newsletter_goes_with_the_mail(self):
        for said in ('בלי מיילים', 'תבנה בלי'):
            with self.subTest(said=said), Harness() as h:
                _turn, brief = self.chat(h, 'שליחת מייל אישור ללקוח וגם ניוזלטר שבועי.', said)
                self.assertEqual(discovery.customer_exclusions(brief), [self.MAIL])
                if not capability_dismissal.dismissed_keys(brief):
                    h.dismiss('game.matchmaking')
                h.complete()
                self.assertTrue(h.plan()['can_build'], h.plan()['blockers'])

    def test_the_arabic_words_we_ask_for_are_read(self):
        for said in ('بدون هذا', 'نعم', 'بدون دفع', 'لا أريد دفع'):
            with self.subTest(said=said):
                self.assertEqual(supervisor._blocked_declines(said, [PAYMENT], alone=True), ([PAYMENT], False))
        self.assertEqual(supervisor._blocked_declines('أريد الدفع', [PAYMENT], alone=True), ([], False))

    def test_paying_at_the_studio_does_not_ask_for_online_payment_again(self):
        for said, back in (('תוסיף משפט: התשלום במזומן בסטודיו', []), ('אני רוצה שהתשלום יהיה בסטודיו', []), ('בלי תשלום באתר', []),
                           ('שיהיה תשלום באתר', [PAYMENT]), ('עם תשלום באתר', [PAYMENT]), ('we would like online payment', [PAYMENT]),
                           ('אני רוצה תשלום באתר במקום בסטודיו', [PAYMENT]), ('אני רוצה להסיר את התשלום', []), ('אני רוצה שכל מה שקשור לתשלום ימחק', [])):
            with self.subTest(said=said):
                self.assertEqual(supervisor._asks_back(said, [PAYMENT]), back)

    def test_an_infrastructure_need_among_the_blocked_never_crashes_the_removal(self):
        """On main "no emails" ended the customer's turn with KeyError: unknown capability key: outbound."""
        for message in ('לא צריך מיילים', 'בלי הודעות', 'תבנה בלי'):
            with self.subTest(message=message):
                reading = chat_removal.read(message, plan_keys=['game.matchmaking', 'integration.email'], blocked=['outbound'], dismissed=[])
                if reading is not None:
                    self.assertTrue(chat_removal.say(reading, 'he'))

    def test_no_emails_is_an_answer_and_not_a_crash(self):
        with Harness() as h:
            turn, brief = self.chat(h, 'שליחת אימייל אוטומטי ללקוח אחרי ההזמנה.', 'לא צריך מיילים')
            self.assertEqual(discovery.customer_exclusions(brief), ['integration.email'])
            self.assertFalse(turn.blocked)


if __name__ == '__main__':
    unittest.main()
