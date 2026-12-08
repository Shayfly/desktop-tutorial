"""Warehouse 122 (P2a): what the customer's brief already answers is not asked (the owner, 2026-12-06, inbox/013).

Production symptom, reproduced on the real supervisor with the agent on and no model: a customer who pastes a COMPLETE brief
(business, phone, address, hours, "a content-only site, no form, no orders", "no personal details are kept", "no sign-in") was
asked the same things again, over three turns and two approval gates; and the detector proposed `content_only: no` for a
brief that said, in words, the opposite.

Roots (design B, section 1):
  1. the readers of the customer's words were applied only to an AWAITED question, never to the first message;
  2. the cue matcher of the gap detector had no negation check: "אין צורך בהתחברות" hit the cue "התחברות", "بدون نموذج"
     hit the cue "نموذج";
  3. English and Arabic phrases that decide `content_only` / `personal_data` were missing;
  4. every sensitive proposal was a question of its own;
  5. the model's reply that asked for something else marked the required field as asked.

The path is the real one: the production ConversationSupervisor (agent on, no model), the real readers, the real stored turns.
The three briefs are stored here in he / en / ar. Not covered here (P2b): the English and Arabic address and hours readers and
the page type named by a category, which this PR does not change.
"""
import os
import re
import unittest
from unittest import mock

from omni_prod import conversation_rehearsal as R
from omni_prod import discovery as d
from omni_prod import page_requirements as PR
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import conversation_agent as A
from omni_prod.intake.gaps import Spec
from tests.test_conversation_limit import LimitFrom
from tests.test_conversation_os import MemoryBriefs

HE = '''בריף לאתר: מאפיית "התנור של השכונה".
שם העסק: התנור של השכונה.
סוג העסק: מאפייה שכונתית בחיפה, מוכרים לחם מחמצת, מאפים ועוגות.
קהל היעד: תושבי השכונה ולקוחות מזדמנים.
טלפון: 04-8123456. כתובת: רחוב הנביאים 12, חיפה.
שעות פתיחה: א׳–ה׳ 07:00–19:00, ו׳ 07:00–14:00, שבת סגור.
האתר הוא אתר תוכן בלבד: רק מציג מידע, בלי טופס ובלי הזמנות באתר.
האתר לא שומר שום פרטים אישיים של מבקרים. אין צורך בהתחברות.
צבעים: חום חם וקרם. סגנון: חם וביתי.
עמודים: בית, המוצרים שלנו, עלינו, צור קשר.'''
EN = '''Website brief for my bakery "Corner Oven".
Business name: Corner Oven. A neighbourhood bakery in Haifa selling sourdough bread, pastries and cakes.
Audience: local residents. Phone: 04-8123456. Address: 12 HaNeviim Street, Haifa.
Opening hours: Sun-Thu 07:00-19:00, Fri 07:00-14:00, closed Saturday.
It is a content-only site: it only shows information, no forms, no online orders.
The site stores no personal details of visitors. No sign-in is needed.
Colours: warm brown and cream. Style: warm and homely.'''
AR = '''موجز لموقع مخبز "فرن الحارة".
اسم المصلحة: فرن الحارة. مخبز في حيفا يبيع الخبز والمعجنات والكعك.
الجمهور: سكان الحي. الهاتف: 04-8123456. العنوان: شارع الأنبياء 12، حيفا.
ساعات العمل: الأحد-الخميس 07:00-19:00، الجمعة 07:00-14:00، السبت مغلق.
الموقع للعرض فقط: يعرض معلومات فقط، بدون نموذج وبدون طلبات.
الموقع لا يحفظ أي بيانات شخصية للزوار. لا حاجة لتسجيل الدخول.
الألوان: بني دافئ وكريمي.'''

HE_NO_PHONE = HE.replace('טלפון: 04-8123456. ', '')
HE_NO_PHONE_HOURS = HE_NO_PHONE.replace('שעות פתיחה: א׳–ה׳ 07:00–19:00, ו׳ 07:00–14:00, שבת סגור.\n', '')

PAIR = [('personal_data', 'no'), ('content_only', 'yes')]
_NEGATORS_HE = re.compile(r'(?<![א-ת])(?:לא|אין|בלי|ללא|אל|שלא|אף)(?![א-ת])')
_NEGATORS_EN = re.compile(r"\b(?:not|no|never|without|nobody|none|nothing|don'?t|doesn'?t|isn'?t|won'?t)\b", re.I)


def qs(*ids):
    return [d.BY_ID[i] for i in ids]


class Conversation(unittest.TestCase):
    """The production supervisor on memory stores, agent on, no model."""

    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {})

    def say(self, message=None, **kw):
        return self.sup.turn(project_id='p', account_id='a', message=message, **kw)

    def brief(self):
        return self.briefs.latest('p').brief

    def field(self, name):
        return self.brief().fields.get(name) or {}


class TheReaderIsNegationSafe(unittest.TestCase):
    def test_the_three_briefs_state_their_sensitive_fields_and_the_quote_is_the_customers_own_words(self):
        for name, text in (('he', HE), ('en', EN), ('ar', AR)):
            got = A.volunteered(qs('personal_data', 'content_only', 'login'), text)
            with self.subTest(name):
                self.assertEqual({k: v[0] for k, v in got.items()}, {'personal_data': 'no', 'content_only': 'yes'}, got)
                for value, quote in got.values():
                    self.assertIn(quote, ' '.join(text.split()).replace('\n', ' ') + ' ' + text, quote)

    def test_a_cue_under_a_negator_is_not_that_cue_in_arabic_and_hebrew(self):
        # the Arabic probe of the design: "بدون نموذج" (no form) was read as the cue "نموذج" = records are kept = no
        self.assertEqual(A.volunteered(qs('content_only'), 'الموقع بدون نموذج'), {'content_only': ('yes', 'الموقع بدون نموذج')})
        self.assertEqual(A.volunteered(qs('content_only'), 'האתר בלי טופס'), {'content_only': ('yes', 'האתר בלי טופס')})
        self.assertEqual(A.volunteered(qs('content_only'), 'לא צריך טופס'), {})      # a negated "need a form" is not "there is a form"
        self.assertEqual(A.volunteered(qs('personal_data'), "we don't store personal data"),
                         {'personal_data': ('no', "we don't store personal data")})

    def test_the_detector_cue_stands_under_the_same_rule(self):
        # the root of `content_only: no` for a brief that says "אין צורך בהתחברות": the cue "התחברות" under "אין צורך"
        for text in ('אין צורך בהתחברות', 'האתר בלי התחברות ובלי טופס', 'الموقع بدون نموذج'):
            spec = Spec('website', [text])
            with self.subTest(text):
                self.assertIsNone(spec._cue(r'התחברות|טופס|نموذج') if 'התחברות' in text or 'טופס' in text else spec._cue(r'نموذج'))
        self.assertEqual(Spec('website', ['צריך התחברות']).detect()['proposed'].get('content_only'), 'no')
        self.assertNotIn('content_only', Spec('website', ['אין צורך בהתחברות']).detect()['proposed'])

    def test_a_cue_with_its_own_negation_still_counts(self):
        self.assertEqual(Spec('website', ['דף לעסק, בלי הזמנות באתר'])._cue(r'בלי הזמנות באתר'), 'בלי הזמנות באתר')

    def test_two_clauses_that_disagree_read_nothing(self):
        text = 'האתר בלי טופס. אבל יש גם טופס הזמנה שנשמר'
        self.assertEqual(A.volunteered(qs('content_only'), text), {})

    def test_a_bare_yes_or_no_states_nothing(self):
        for text in ('כן', 'לא', 'yes', 'نعم', 'כן, בטח', 'no'):
            with self.subTest(text):
                self.assertEqual(A.volunteered(qs('personal_data', 'content_only'), text), {})

    def test_keeping_the_sabbath_is_not_keeping_records(self):
        self.assertEqual(A.volunteered(qs('content_only'), 'מסעדה שומרת כשרות ושבת'), {})

    def test_a_field_the_reader_does_not_own_is_never_read(self):
        self.assertEqual(A.volunteered(qs('login', 'audience', 'access_scope'), HE), {})


class TheCombinedConfirmationIsOnePositiveQuestion(unittest.TestCase):
    def test_one_pair_is_exactly_the_existing_confirmation(self):
        for lang in ('he', 'en', 'ar'):
            self.assertEqual(A.confirm_questions([PAIR[0]], lang), A.confirm_question('personal_data', 'no', lang))

    def test_several_are_one_message_with_one_opening_and_one_tail_and_no_negator(self):
        for lang in ('he', 'en', 'ar'):
            text = A.confirm_questions(PAIR, lang)
            with self.subTest(lang):
                self.assertEqual(text.count(A._CONFIRM_OPEN[lang]), 1)
                self.assertEqual(text.count(A._CONFIRM_TAIL[lang]), 1)
                self.assertTrue(text.endswith(A._CONFIRM_TAIL[lang]))
                for field, value in PAIR:                                # EVERY proposal is in it, not the first alone
                    one = A.confirm_question(field, value, lang)
                    self.assertIn(one[len(A._CONFIRM_OPEN[lang]):-len(A._CONFIRM_TAIL[lang])].strip().lower(), text.lower())
                if lang != 'ar':
                    body = text[len(A._CONFIRM_OPEN[lang]):-len(A._CONFIRM_TAIL[lang])]
                    self.assertEqual(_NEGATORS_HE.findall(body) + _NEGATORS_EN.findall(body), [], body)

    def test_the_content_only_statement_is_written_in_every_language(self):
        for value in ('yes', 'no'):
            for lang in ('he', 'en', 'ar'):
                self.assertTrue(A.confirm_question('content_only', value, lang).strip())


class ThePastedBriefIsNotAskedAgain(Conversation):
    def test_hebrew_complete_brief_asks_nothing_it_states_and_is_confirmed_once(self):
        t0 = self.say(HE)
        self.assertEqual(t0.reply, A.confirm_questions(PAIR, 'he'))           # ONE positive message, the readings said back
        self.assertEqual(t0.asked_in_words, [])
        for key in ('phone', 'address', 'hours'):
            self.assertNotIn(PR.TEXT[key]['he'][1], t0.reply)
        self.assertNotEqual((t0.gaps or {}).get('proposed', {}).get('content_only'), 'no')   # the opposite of what was written
        # FAIL-CLOSED: nothing sensitive is stored as the customer's until they say yes
        self.assertNotIn(self.field('personal_data').get('source'), ('message', 'answer'))
        self.assertNotIn(self.field('content_only').get('source'), ('message', 'answer'))

    def test_a_doubt_in_the_message_proposes_nothing(self):
        self.say('אתר למאפייה בחיפה')
        t = self.say('לא צריך התחברות. לא שומרים פרטים אישיים, אבל לא בטוח')
        self.assertIsNone(((self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm')))

    def test_a_turn_the_sensitive_path_already_asks_about_keeps_its_numbered_list(self):
        from tests.test_friend_message_plain import bakery_reply
        t, sup = bakery_reply()
        recorded = (sup.store.messages_for('p')[-1].get('interpretation') or {}).get('asked') or []
        self.assertGreaterEqual(len(recorded), 2, t.reply)
        self.assertIn('1.', t.reply)


    def test_hebrew_complete_brief_reaches_the_gate_one_customer_turn_after_the_brief(self):
        self.say(HE)
        t1 = self.say('כן')
        self.assertTrue(t1.gate, t1.reply)
        self.assertIn('approve_spec', [a['type'] for a in t1.actions])
        self.assertEqual((self.field('personal_data').get('value'), self.field('personal_data').get('source')), ('no', 'answer'))
        self.assertEqual((self.field('content_only').get('value'), self.field('content_only').get('source')), ('yes', 'answer'))
        self.assertEqual(len([m for m in self.store.messages_for('p', limit=50) if m['role'] == 'customer']), 2)

    def test_english_complete_brief_proposes_content_only_and_the_yes_sets_it(self):
        t0 = self.say(EN)
        self.assertEqual(t0.reply, A.confirm_question('content_only', 'yes', 'en'))
        self.assertNotIn(self.field('content_only').get('source'), ('message', 'answer'))
        self.say('yes')
        self.assertEqual((self.field('content_only').get('value'), self.field('content_only').get('source')), ('yes', 'answer'))

    def test_arabic_complete_brief_proposes_content_only_as_yes_never_no(self):
        t0 = self.say(AR)
        self.assertEqual(t0.reply, A.confirm_questions(PAIR, 'ar'))
        self.assertNotIn(A.CONFIRM_AR['content_only']['no'], t0.reply)
        self.assertNotEqual((t0.gaps or {}).get('proposed', {}).get('content_only'), 'no')
        self.say('نعم')
        self.assertEqual((self.field('content_only').get('value'), self.field('content_only').get('source')), ('yes', 'answer'))
        self.assertEqual((self.field('personal_data').get('value'), self.field('personal_data').get('source')), ('no', 'answer'))

    def test_a_brief_without_a_phone_asks_exactly_the_phone_as_one_plain_question(self):
        self.say(HE_NO_PHONE)
        t1 = self.say('כן')
        question = PR.TEXT['phone']['he'][1]
        self.assertIn(question, t1.reply)
        self.assertNotRegex(t1.reply, r'(?m)^\s*\d+[.)]')                     # one missing field: no numbering
        for key in ('hours', 'address'):
            self.assertNotIn(PR.TEXT[key]['he'][1], t1.reply)
        self.assertEqual((t1.gaps or {}).get('question', {}).get('field'), 'phone')

    def test_a_brief_without_two_facts_asks_one_numbered_message_with_exactly_those_two(self):
        self.say(HE_NO_PHONE_HOURS)
        t1 = self.say('כן')
        lines = re.findall(r'(?m)^\s*(\d+)\.\s', t1.reply)
        self.assertEqual(lines, ['1', '2'], t1.reply)
        self.assertIn(PR.TEXT['phone']['he'][1], t1.reply)
        self.assertIn(PR.TEXT['hours']['he'][1], t1.reply)
        self.assertNotIn(PR.TEXT['address']['he'][1], t1.reply)

    def test_a_fact_listed_and_not_given_is_left_off_the_page_not_asked_alone(self):
        self.say(HE_NO_PHONE_HOURS)
        self.say('כן')
        t2 = self.say('1. 04-8123456')                   # the phone only; the hours stay unanswered
        self.assertNotIn(PR.TEXT['hours']['he'][1], t2.reply)
        self.assertTrue(t2.gate, t2.reply)

    def test_both_facts_answered_in_one_numbered_reply_reach_the_gate(self):
        self.say(HE_NO_PHONE_HOURS)
        self.say('כן')
        t2 = self.say('1. 04-8123456\n2. א׳–ה׳ 07:00–19:00')
        self.assertTrue(t2.gate, t2.reply)

    def test_the_confirmation_does_not_mark_a_page_field_asked_that_it_never_asked(self):
        t0 = self.say(HE_NO_PHONE)
        self.assertNotIn('phone', d.page_asked(self.brief()))      # the confirmation replaced the phone question
        self.assertIsNone((t0.gaps or {}).get('question'))         # the stored turn does not say it was asked

    def test_a_contradicting_brief_is_asked_not_proposed(self):
        text = HE.replace('האתר הוא אתר תוכן בלבד: רק מציג מידע, בלי טופס ובלי הזמנות באתר.',
                          'האתר בלי טופס. טופס הזמנה שנשמר אצלנו.')
        t0 = self.say(text)
        confirm = (t0.interpretation or {}).get('confirm') or {}
        self.assertEqual((confirm.get('field'), confirm.get('also')), ('personal_data', None))   # only the clean one is said back
        self.assertNotIn(A.CONFIRM['content_only']['yes'][0], t0.reply)
        self.assertNotIn(A.CONFIRM['content_only']['no'][0], t0.reply)
        self.assertNotIn(self.field('content_only').get('source'), ('message', 'answer'))   # nothing stored from the contradiction

    def test_a_bare_yes_in_the_first_message_sets_nothing(self):
        self.say('כן')
        self.assertEqual(self.brief().fields.get('content_only'), None)
        self.assertEqual(self.brief().fields.get('personal_data'), None)

    def test_the_customers_answer_wins_over_a_later_reading(self):
        self.say('אתר למאפייה "התנור של השכונה" בחיפה')
        self.say(answers={'personal_data': 'yes'})               # the customer decides, by the button
        t2 = self.say(HE)                                         # a pasted brief that says the opposite
        self.assertEqual((self.field('personal_data').get('value'), self.field('personal_data').get('source')), ('yes', 'answer'))
        self.assertNotIn(A.CONFIRM['personal_data']['no'][0], t2.reply)
        self.assertNotIn('confirm', t2.interpretation or {})

    def test_at_a_limit_the_reply_says_the_limit_never_a_confirmation(self):
        sup = R._Supervisor(LimitFrom(start=1, kind='daily'))
        t = sup.turn(project_id='lim', account_id='a', message=HE, lang='he')
        self.assertTrue(t.reply.startswith('הסוכן הגיע לתקרת השימוש היומית'), t.reply)
        self.assertNotIn('confirm', t.interpretation or {})

    def test_a_no_to_the_confirmation_is_not_proposed_again(self):
        self.say(HE)
        t1 = self.say('לא')
        self.assertNotIn('confirm', t1.interpretation or {})
        t2 = self.say('שלום')
        self.assertNotIn('confirm', t2.interpretation or {})
        self.assertNotIn(self.field('content_only').get('source'), ('message', 'answer'))


class AReplyThatAsksSomethingElseHasNotAskedTheField(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)
        self.brief = d.start(HE_NO_PHONE, d.GUIDED)
        self.row = type('Row', (), {'brief': self.brief})()

    def note(self, reply):
        from omni_prod.intake.interpreter import required_question
        asked = required_question(self.brief, '')
        interp = type('I', (), {'interpreter': 'model:fake', 'reply': reply})()
        ConversationSupervisor._note_required_asked(self.row, '', interp)
        return asked['field'], d.page_asked(self.brief)

    def test_a_question_about_another_thing_leaves_the_field_unasked(self):
        field, marked = self.note('מעולה. איך קוראים לעסק?')
        self.assertEqual(field, 'phone')
        self.assertNotIn('phone', marked)

    def test_a_question_about_the_field_marks_it(self):
        field, marked = self.note('מה מספר הטלפון שלכם?')
        self.assertIn(field, marked)

    def test_the_stems_cover_every_question_the_page_asks_in_its_own_words(self):
        for key, texts in PR.TEXT.items():
            for lang in ('he', 'ar', 'en'):
                with self.subTest(key=key, lang=lang):
                    self.assertTrue(A.reply_asks(key, texts[lang][1]), texts[lang][1])


class TheReviewOf699(Conversation):
    """The independent review of #699: probes that the first version misread."""

    def choice(self, qid, text):
        return A.typed_choice(d.BY_ID[qid], text)

    def test_a_negated_deciding_phrase_is_not_the_phrase(self):
        self.assertNotEqual(self.choice('content_only', "It's not content only."), 'yes')
        self.assertNotEqual(self.choice('content_only', "We don't want online orders."), 'no')
        self.assertNotEqual(self.choice('personal_data', "We do not keep the customers' details."), 'yes')
        self.assertNotEqual(self.choice('personal_data', "no, we never collect visitors' details"), 'yes')

    def test_a_question_is_no_statement(self):
        self.assertNotEqual(self.choice('personal_data', 'שומרים פרטי לקוחות? לא'), 'yes')

    def test_the_english_customers_details_phrase_says_no_personal_data(self):
        self.assertEqual(self.choice('personal_data', "We do not keep the customers' details."), 'no')
        self.assertEqual(A.volunteered(qs('personal_data'), "We do not keep the customers' details."),
                         {'personal_data': ('no', "We do not keep the customers' details")})

    def test_a_double_negation_is_neither_a_yes_nor_a_no(self):
        for text in ('לא בלי טופס', "I'm not saying we store no personal data", 'not without a form'):
            with self.subTest(text):
                self.assertEqual(A.volunteered(qs('content_only', 'personal_data'), text), {})

    def _said(self):
        confirm = (self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm') or {}
        if not confirm:
            return set()
        return {(confirm.get('field'), confirm.get('value'))} | {(x['field'], x['value']) for x in confirm.get('also', [])}

    LATER = 'זה למאפייה בחיפה. האתר רק מציג מידע, בלי טופס ובלי הזמנות, ולא שומרים שום פרטים אישיים של מבקרים'

    def test_a_doubt_in_an_earlier_message_proposes_nothing_later(self):
        """Fourth review S2: the doubt is in message 1, the clean statements in message 2, and the volunteered block RUNS on it
        (the control below, without the doubt, proposes both from the same message): with the doubt it proposes nothing."""
        self.say('אני רוצה אתר, לא בטוח לגבי טופס')
        self.say(self.LATER)
        self.assertEqual(self._said(), set())
        self.assertNotEqual(self.field('personal_data').get('source'), 'message')
        self.assertNotEqual(self.field('content_only').get('source'), 'message')

    def test_the_same_message_without_the_doubt_does_propose_both(self):
        self.say('אני רוצה אתר')
        self.say(self.LATER)
        self.assertEqual(self._said(), {('personal_data', 'no'), ('content_only', 'yes')})

    def test_maybe_is_a_doubt(self):
        self.assertTrue(A.doubts('maybe a booking form'))
        self.assertTrue(A.doubts('אולי טופס'))

    def test_content_only_and_stored_visitor_details_contradict_so_neither_is_proposed(self):
        t = self.say('אתר למאפייה בחיפה. רק להציג מידע. אוספים פרטי לקוחות.')
        confirm = (self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm') or {}
        said = {(confirm.get('field'), confirm.get('value'))} | {(x['field'], x['value']) for x in confirm.get('also', [])}
        self.assertFalse({('content_only', 'yes'), ('personal_data', 'yes')} <= said, (said, t.reply))

    def test_the_content_only_confirmation_says_what_visitors_do(self):
        for lang, phrase in (('he', 'נשאר אצלם'), ('en', 'stays with them'), ('ar', 'يبقى عندهم')):
            with self.subTest(lang):
                self.assertIn(phrase, A.confirm_question('content_only', 'yes', lang))


class TheSecondReviewOf699(Conversation):
    """The re-review of #699: a leading no beside a phrase that says the opposite, the bounds of a skipped line, a cue under
    a negator in the answer reader, a doubt about a fact."""

    def choice(self, qid, text, **kw):
        return A.typed_choice(d.BY_ID[qid], text, **kw)

    def test_a_leading_no_beside_a_phrase_that_says_the_opposite_is_asked_again(self):
        for text in ('לא, בלי טופס', 'no, no booking form', 'no, without bookings', 'לא, בלי הזמנות', 'לא. בלי טופס'):
            with self.subTest(text):
                self.assertIsNone(self.choice('content_only', text))

    def test_a_leading_yes_beside_the_same_phrase_is_still_a_yes(self):
        self.assertEqual(self.choice('content_only', 'כן, בלי טופס'), 'yes')
        self.assertEqual(self.choice('content_only', 'לא'), 'no')

    def test_a_numbered_line_with_a_leading_no_is_not_recorded_as_a_yes(self):
        for text in ('2 לא, בלי טופס', '1 no 2 no, no booking form'):
            with self.subTest(text):
                segs = A.numbered_segments(text, 2)
                self.assertTrue(segs, text)
                self.assertIsNone(self.choice('content_only', segs[max(segs)]))

    def test_a_number_that_is_not_a_line_is_text(self):
        self.assertEqual(A.numbered_part('1 א, 2 ב, 4 שקשוקה, 12 סוגי סלטים ופלאפל', 4, 4), 'שקשוקה, 12 סוגי סלטים ופלאפל')
        self.assertEqual(A.numbered_part('2 רחוב הרצל\n4 5 סוגי פיצה', 4, 4), '5 סוגי פיצה')

    def test_a_cue_under_a_negator_is_not_the_cue_when_a_bare_no_is_stripped(self):
        self.assertNotEqual(self.choice('content_only', 'זה לא אתר תוכן בלבד', bare=False), 'yes')
        self.assertIsNone(self.choice('content_only', 'האתר לא מקבל הזמנות', bare=False))
        self.assertIsNone(self.choice('content_only', 'الموقع لا يحفظ', bare=False))      # a cue verb under a negator: no cue noun to catch it first

    def test_there_is_no_form_means_content_only(self):
        self.assertEqual(self.choice('content_only', 'אין טופס'), 'yes')

    def test_a_question_answered_with_a_no_turns_the_phrase_round(self):
        self.assertEqual(self.choice('content_only', 'יש טופס? לא'), 'yes')
        self.assertEqual(self.choice('personal_data', 'שומרים פרטי לקוחות? לא'), 'no')

    def test_a_doubt_about_a_fact_does_not_stop_the_sensitive_proposals(self):
        self.assertFalse(A.doubts('שעות פתיחה: לא יודע'))
        t = self.say('אתר למאפייה בחיפה. רק להציג מידע. שעות פתיחה: לא יודע')
        self.assertEqual((self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm', {}).get('field'),
                         'content_only', t.reply)


class TheThirdReviewOf699(Conversation):
    """The third review of #699: a numbered line with a leading no does not fall back to the whole message, a no that is the
    negator of the phrase itself is not a bare no, a doubt is judged per clause."""

    SHORT = {'he': 'אתר למאפייה "התנור" בחיפה, טלפון 04-8123456',
             'en': 'Website for my bakery "Corner Oven" in Haifa, phone 04-8123456',
             'ar': 'موقع لمخبزي "الفرن" في حيفا، هاتف 04-8123456'}
    MIXED = {'he': ('2 לא, בלי טופס', '1 לא 2 לא, בלי טופס'),
             'en': ('2 no, no booking form', '1 no 2 no, no booking form'),
             'ar': ('2 لا، بدون نموذج', '1 لا 2 لا، بدون نموذج')}

    def choice(self, qid, text, **kw):
        return A.typed_choice(d.BY_ID[qid], text, **kw)

    def test_a_numbered_line_with_a_leading_no_is_not_read_from_the_whole_message(self):
        for text in ('2 לא, בלי טופס', '1 לא 2 לא, בלי טופס', '1 no 2 no, no booking form', '1 לא 2 لا، بدون نموذج',
                     '1 لا 2 لا، بدون نموذج'):
            with self.subTest(text):
                self.assertNotIn('content_only', A.read_answers(qs('personal_data', 'content_only'), text, lines=2))

    def test_a_mixed_reply_to_the_numbered_list_records_nothing_in_a_full_turn(self):
        for lang, replies in self.MIXED.items():
            for reply in replies:
                with self.subTest(lang=lang, reply=reply):
                    self.setUp()
                    self.say(self.SHORT[lang], lang=lang)
                    self.say(reply, lang=lang)
                    self.assertEqual(self.field('content_only'), {}, self.brief().fields)

    def test_a_no_that_belongs_to_the_phrase_is_not_a_bare_no(self):
        for text in ('לא שומרים כלום', 'לא שומר כלום', 'לא שומרים נתונים', 'no forms', 'no online orders', 'no booking form',
                     'no problem, no forms', 'لا مشكلة، بدون نماذج', 'לא בעיה, בלי טופס', 'no worries — content only'):
            with self.subTest(text):
                self.assertEqual(self.choice('content_only', text), 'yes')
                self.assertEqual(A.read_answers(qs('content_only'), text, lines=1), {'content_only': 'yes'})

    def test_the_rehearsal_phrase_of_2026_11_17_answers_content_only_end_to_end(self):
        self.say(self.SHORT['he'])
        self.say('1 לא')
        self.say('כן')
        self.say('לא שומרים כלום')
        self.assertEqual((self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm', {}).get('field'), 'content_only')
        self.assertEqual(self.brief().fields['content_only'].get('value') if 'content_only' in self.brief().fields else None, None)
        self.say('כן')
        self.assertEqual(self.field('content_only').get('value'), 'yes')

    def test_a_bare_no_before_a_clause_break_beside_a_phrase_that_says_yes_is_asked_again_also_on_a_list(self):
        for text in ('לא, בלי טופס', 'no, no forms', 'nope, no forms', 'لا، بدون نموذج', 'לא. אין טופס'):
            with self.subTest(text):
                self.assertIsNone(self.choice('content_only', text))
                self.assertIsNone(self.choice('content_only', text, bare=False))

    def test_there_is_no_form_in_arabic_means_content_only(self):
        self.assertEqual(self.choice('content_only', 'لا يوجد نموذج'), 'yes')

    def test_a_doubt_in_another_clause_than_a_fact_stops_the_proposals(self):
        for text in ('טלפון 04-8123456, אולי שומרים פרטי לקוחות', 'phone 04-8123456, maybe we store customer details',
                     'שעות: לא יודע, אולי נשמור פרטי לקוחות'):
            with self.subTest(text):
                self.assertTrue(A.doubts(text))
        for text in ('שעות פתיחה, לא יודע', 'שעות פתיחה: לא יודע', 'כתובת: אולי רחוב הרצל. שומרים פרטי לקוחות'):
            with self.subTest(text):
                self.assertFalse(A.doubts(text))

    def test_a_brief_with_a_doubt_after_a_phone_proposes_nothing_in_a_full_turn(self):
        self.say('אתר למאפייה "התנור" בחיפה. טלפון 04-8123456, אולי שומרים פרטי לקוחות')
        self.assertIsNone((self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm'))


class TheOneRuleOfASensitiveField(Conversation):
    """Owner decision on the third review: on a sensitive or volunteered field (content_only, personal_data) any mixed signal
    records nothing and asks again. One function, `mixed_signal`, for typed_choice (so read_answers) and volunteered."""

    def choice(self, qid, text, **kw):
        return A.typed_choice(d.BY_ID[qid], text, **kw)

    def test_the_function_says_what_is_mixed_and_what_is_not(self):
        mixed = [('content_only', 'לא, בלי טופס'), ('content_only', 'no, no booking form'), ('content_only', 'לא בלי טופס'),
                 ('content_only', 'לא צריך טופס'), ('content_only', 'בלי טופס, אולי שומרים הזמנות'),
                 ('personal_data', 'לא שומרים פרטים, לא בטוח'), ('content_only', 'בלי טופס. יש טופס הזמנה'),
                 ('personal_data', 'לא שומרים פרטים. שומרים פרטי לקוחות'), ('content_only', 'לא בלי טופס'),
                 ('personal_data', 'לא בלי לשמור פרטים'), ('personal_data', 'we dont not store data'), ('personal_data', 'לא לא לשמור')]
        clean = [('content_only', 'לא שומרים כלום'), ('content_only', 'no forms'), ('content_only', 'בלי טופס'),
                 ('personal_data', 'לא שומרים פרטים'), ('personal_data', 'לא, לא שומרים'), ('content_only', 'כן, בלי טופס'),
                 ('content_only', 'שעות פתיחה, לא יודע'), ('login', 'לא, בלי טופס')]
        for qid, text in mixed:
            with self.subTest(mixed=text):
                self.assertTrue(A.mixed_signal(qid, text))
        for qid, text in clean:
            with self.subTest(clean=text):
                self.assertFalse(A.mixed_signal(qid, text))

    def test_every_reader_records_nothing_on_a_mixed_signal(self):
        for qid, text in (('content_only', 'לא, בלי טופס'), ('content_only', 'לא בלי טופס'), ('personal_data', 'לא שומרים פרטים, אולי')):
            with self.subTest(text):
                self.assertIsNone(self.choice(qid, text))
                self.assertIsNone(self.choice(qid, text, bare=False))
                self.assertNotIn(qid, A.read_answers(qs(qid), text, lines=1))
        self.assertEqual(A.volunteered(qs('personal_data', 'content_only'), 'טלפון 04-8123456, אולי שומרים פרטי לקוחות. בלי טופס'), {})

    def test_a_phrase_of_the_other_field_is_not_this_fields_bare_no(self):
        # the leftover "בלי" of "בלי טופס" answered personal_data
        for text in ('2 לא, בלי טופס', 'לא, בלי טופס'):
            with self.subTest(text):
                self.assertEqual(A.read_answers(qs('personal_data', 'content_only'), text, lines=2), {})
        self.assertIsNone(self.choice('personal_data', 'לא. אין טופס'))

    def test_a_numbered_message_does_not_read_a_sensitive_line_that_has_no_number(self):
        got = A.read_answers(qs('personal_data', 'content_only'), '2 לא שומרים כלום', lines=2)
        self.assertEqual(got, {'content_only': 'yes'})

    def test_a_clean_numbered_reply_still_answers_both(self):
        self.assertEqual(A.read_answers(qs('personal_data', 'content_only'), '1 לא 2 לא שומרים כלום', lines=2),
                         {'personal_data': 'no', 'content_only': 'yes'})


class TheFourthReviewOf699(Conversation):
    """The fourth review of #699. BLOCKER: a phrase that carries its own negation was recorded as content_only = yes against
    the customer's meaning ("אי אפשר בלי טופס", "no forms except a contact form", "none today, we want to add them"). The
    design: content_only = yes is NEVER recorded straight from free text, whichever reader found it; it is said back and
    recorded only after the customer's clean yes. S1: a negator AFTER the noun is mixed. N1: the doubt words are the same in
    every language."""

    OPPOSITE = ['אי אפשר בלי טופס', "we can't do without forms", 'لا يمكن بدون نموذج', 'no forms except a contact form',
                'בלי הזמנות, רק טופס פניות', 'היום אין הזמנות ורוצים להוסיף', 'Currently no forms - we want to add them']

    def _recorded(self, name='content_only'):
        return self.field(name).get('value')

    def test_content_only_yes_is_said_back_and_never_recorded_from_free_text_on_the_awaited_path(self):
        for text in self.OPPOSITE:
            with self.subTest(text):
                self.setUp()
                self.say('אתר למאפייה בחיפה')
                self.say('שעות פתיחה 7 עד 7')                 # the two questions are now shown, and awaited
                self.say(text)
                self.assertIsNone(self._recorded(), (text, self.field('content_only')))
                self.assertNotIn(self.field('content_only').get('source'), ('message', 'answer'))

    def test_content_only_yes_is_said_back_and_never_recorded_from_free_text_on_the_volunteered_path(self):
        for text in self.OPPOSITE:
            with self.subTest(text):
                self.setUp()
                self.say('אני רוצה אתר')                      # nothing about the two questions asked yet
                self.say('זה למאפייה בחיפה. ' + text)
                self.assertIsNone(self._recorded(), (text, self.field('content_only')))

    def test_a_yes_that_was_held_is_recorded_after_the_customers_clean_yes(self):
        self.say('אתר למאפייה בחיפה')
        self.say('שעות פתיחה 7 עד 7')
        self.say('היום אין הזמנות באתר')
        self.assertEqual(self._said(), {('content_only', 'yes')})
        self.assertIsNone(self._recorded())
        self.say('כן')
        self.assertEqual(self._recorded(), 'yes')

    def test_a_held_yes_the_customer_denies_is_not_recorded(self):
        self.say('אתר למאפייה בחיפה')
        self.say('שעות פתיחה 7 עד 7')
        self.say('היום אין הזמנות ורוצים להוסיף')
        self.say('לא')
        self.assertNotEqual(self._recorded(), 'yes')

    def test_the_customers_own_clean_yes_is_still_direct(self):
        self.say('אתר למאפייה בחיפה')
        self.say('שעות פתיחה 7 עד 7')                           # the two questions are shown
        self.say('1.לא 2.כן')
        self.assertEqual(self._recorded(), 'yes')

    def test_a_yes_that_names_a_booking_form_is_not_a_clean_yes(self):
        self.assertFalse(A.clean_leading_yes('content_only', 'yes, there is a booking form'))
        self.assertFalse(A.clean_leading_yes('content_only', 'כן, יש טופס הזמנה'))
        self.assertFalse(A.clean_leading_yes('content_only', 'כן, אתר תוכן בלבד, ויש גם טופס'))      # a stated yes, and a form besides
        self.assertTrue(A.clean_leading_yes('content_only', 'כן, אתר תוכן בלבד, לא שומרים כלום'))

    def test_the_numbered_reader_holds_the_yes_too(self):
        self.say('אתר למאפייה בחיפה')
        self.say('שעות פתיחה 7 עד 7')
        self.say('1 לא, 2 היום אין הזמנות ורוצים להוסיף')
        self.assertIsNone(self._recorded())

    def _said(self):
        confirm = (self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm') or {}
        if not confirm:
            return set()
        return {(confirm.get('field'), confirm.get('value'))} | {(x['field'], x['value']) for x in confirm.get('also', [])}

    def test_a_negator_after_the_noun_proposes_nothing(self):
        for qid, text in (('content_only', 'טופס לא צריך'), ('content_only', 'הזמנות לא יהיו'), ('content_only', 'אף טופס'),
                          ('content_only', 'ما في نموذج'), ('content_only', 'مش محتاجين نموذج'),
                          ('personal_data', 'כן, ושלא נשמור כלום מעבר לזה'), ('content_only', 'no forms except a contact form')):
            with self.subTest(text):
                self.assertTrue(A.mixed_signal(qid, text))
                self.assertEqual(A.volunteered(qs(qid), text), {})
                self.assertIsNone(A.typed_choice(d.BY_ID[qid], text))

    def test_a_clean_noun_or_phrase_is_not_made_mixed_by_the_new_checks(self):
        for qid, text in (('content_only', 'האתר מקבל הזמנות'), ('content_only', 'בלי טופס ובלי הזמנות'),
                          ('personal_data', 'לא שומרים פרטים אישיים'), ('content_only', 'כן, אתר תוכן בלבד, לא שומרים כלום')):
            with self.subTest(text):
                self.assertFalse(A.mixed_signal(qid, text))

    def test_the_doubt_words_are_the_same_in_every_language(self):
        for text in ('אולי טופס', 'כנראה טופס', 'maybe a form', 'probably a form', 'perhaps a form', 'ربما نموذج', 'قد يكون نموذج',
                     'לא בטוח', 'not sure', 'لست متأكدا'):
            with self.subTest(text):
                self.assertTrue(A.doubts(text))


if __name__ == '__main__':
    unittest.main()
