"""The owner's bug of 2026-11-30 (production, a bakery's long brief): the agent's reply could not be understood by a
non-technical person. Root cause, in omni_prod/conversation/supervisor.py:

1. `_conflict_lines` said "יש שאלה אחת שחייבים לענות עליה (לגבי X)" once per unconfirmed sensitive field: two fields, two
   lead-ins, while the reply asked ONE question (the list was withheld whenever `res.conflicts` was non-empty, and the
   in-words path asks only `turn.questions[0]`), so the second question was recorded as asked and never shown.
2. The defaults were told as "field: value" from the internal catalogue ("תאריכים: ...", "כפילויות: לאפשר"), cut to three,
   and the rest hidden behind "ועוד N דברים קטנים".

Real path: the production ConversationSupervisor with the agent on; only the model's proposals are a double."""
import json
import os
import re
import unittest
from unittest import mock

from omni_prod import customer_words as W
from omni_prod import discovery as d
from omni_prod.conversation import supervisor as S
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake.interpreter import DeterministicInterpreter, Proposal
from tests.test_conversation_os import MemoryBriefs
from tests.test_friend_questions import ENV

BAKERY = ('אתר למאפייה "הלחם של דוד" בתל אביב. מציגים את התפריט והמחירים, עם תמונות של הלחמים והעוגות. '
          'לקוחות משאירים הודעה בטופס יצירת קשר והיא מגיעה אלי בוואטסאפ. אין חשבונות משתמשים. טלפון 03-5551234.')


class BakeryModel:
    """The live model of that night: it proposes the two sensitive values from the brief's own words."""

    def interpret(self, message, brief=None):
        base = DeterministicInterpreter().interpret(message, brief)
        base.interpreter, base.reply = 'model:fake', 'מובן, תודה.'
        base.proposals = list(base.proposals) + [
            Proposal('personal_data', 'yes', 'high', 'לקוחות משאירים הודעה בטופס יצירת קשר', 'model'),
            Proposal('login', 'simple', 'high', 'אין חשבונות משתמשים', 'model')]
        return base


def bakery_reply():
    with mock.patch.dict(os.environ, ENV):
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), worker_interpreter=BakeryModel())
        t = sup.turn(project_id='p', account_id='a', message=BAKERY, lang='he')
        return t, sup


class TheBakeryReply(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.turn, cls.sup = bakery_reply()
        cls.reply = cls.turn.reply
        cls.numbered = re.findall(r'^(\d+)\. (.+)$', cls.reply, re.M)

    def test_every_question_asked_is_in_one_numbered_list(self):
        self.assertEqual([n for n, _ in self.numbered], [str(i) for i in range(1, len(self.numbered) + 1)], self.reply)
        recorded = (self.sup.store.messages_for('p')[-1].get('interpretation') or {}).get('asked') or []
        self.assertGreaterEqual(len(recorded), 2)
        for qid in recorded:                     # nothing is recorded as asked unless its question is in the message
            self.assertIn(d.BY_ID[qid].he.split('?')[0][:25], self.reply, qid)
        self.assertEqual(len(self.numbered), len(recorded))
        self.assertEqual(self.reply.count('אני צריך ממך רק כמה דברים'), 1)

    def test_no_announcement_of_a_question_per_category(self):
        for bad in ('(לגבי', 'שחייבים לענות עליה', 'תשובה אחת קטנה'):
            self.assertNotIn(bad, self.reply)

    def test_the_choices_are_whole_sentences_and_none_is_hidden(self):
        self.assertNotIn('ועוד', self.reply.split('בחרתי')[-1])
        self.assertIsNone(re.search(r'\d+ דברים', self.reply))
        block = self.reply.split('אפשר לשנות בכל רגע:')[1]
        bullets = [x for x in block.split('\n') if x.startswith('• ')]
        self.assertGreaterEqual(len(bullets), 1)
        for b in bullets:
            self.assertNotIn(': ', b)
        # ALL that can be said plainly is said: language, look, logo (the brief names none of them)
        for sentence in ('האתר יהיה בעברית', 'העיצוב יהיה נקי ומודרני'):
            self.assertIn(sentence, block)

    def test_technical_defaults_are_applied_but_never_told(self):
        for word in ('תאריכ', 'כפילויות', 'גופן', 'Heebo', 'שנה קדימה'):
            self.assertNotIn(word, self.reply)

    def test_no_internal_word_reaches_the_customer(self):
        self.assertEqual(W.machine_terms(self.reply), [], self.reply)

    def test_the_sensitive_values_stay_unset_until_confirmed(self):
        fields = self.sup.briefs.latest('p').brief.fields
        self.assertNotIn(fields.get('personal_data', {}).get('source'), ('message', 'answer', 'model'))
        self.assertNotEqual((fields.get('login') or {}).get('value'), 'simple')


class TwoQuestionsAndNothingElseOpen(unittest.TestCase):
    """The same bakery once the site is said not to be content-only: the two sensitive questions are ALL that is open. The reply
    used to put one in words and record both as asked (the second never reached the customer)."""

    def test_both_questions_are_in_the_numbered_list(self):
        with mock.patch.dict(os.environ, ENV):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), worker_interpreter=BakeryModel())
            t = sup.turn(project_id='p', account_id='a', lang='he',
                         message=BAKERY.replace('טלפון 03', 'זה לא אתר תוכן בלבד, יש נתונים שנשמרים. טלפון 03'))
        recorded = (sup.store.messages_for('p')[-1].get('interpretation') or {}).get('asked') or []
        numbered = re.findall(r'^(\d+)\. ', t.reply, re.M)
        self.assertEqual(len(numbered), len(recorded), t.reply)
        self.assertGreaterEqual(len(numbered), 2, t.reply)
        self.assertNotIn('תשובה אחת קטנה', t.reply)


class TheLogoOptionIsInTheCustomersWords(unittest.TestCase):
    """The summary of 2026-11-30 said "לוגו טקסטואלי עם שם המוצר" for a bakery: a business has a name, not a product name."""

    def test_the_text_logo_option_names_the_business_in_plain_words(self):
        option = next(o for o in d.BY_ID['logo'].options if o.value == 'text')
        self.assertNotIn('המוצר', option.he)
        self.assertNotIn('טקסטואלי', option.he)
        self.assertIn('שם העסק', option.he)

    def test_the_old_words_still_choose_it(self):
        from omni_prod.intake import conversation_agent as A
        self.assertEqual(A.typed_choice(d.BY_ID['logo'], 'לוגו טקסטואלי'), 'text')
        self.assertEqual(A.typed_choice(d.BY_ID['logo'], 'שם העסק בכתב יפה'), 'text')


class ThePlainTable(unittest.TestCase):
    def test_every_sentence_names_a_real_option_and_is_plain(self):
        for lang, table in S.PLAIN_CHOICE.items():
            for field, values in table.items():
                options = {o.value for o in d.BY_ID[field].options}
                for value, sentence in values.items():
                    self.assertIn(value, options, (field, value))
                    self.assertNotIn(':', sentence)
                    self.assertEqual(W.machine_terms(sentence), [], sentence)
        self.assertEqual(set(S.PLAIN_CHOICE['he']), set(S.PLAIN_CHOICE['en']))

    def test_a_decision_the_customer_must_make_is_never_listed_as_chosen(self):
        for lang in ('he', 'en'):
            self.assertFalse({'login', 'personal_data', 'access_scope'} & set(S.PLAIN_CHOICE[lang]))
        got = S._chosen_lines([{'field': 'login', 'value': 'none'}, {'field': 'personal_data', 'value': 'yes'},
                               {'field': 'dates', 'value': 'future_year'}, {'field': 'duplicates', 'value': 'allow'},
                               {'field': 'font', 'value': 'heebo'}, {'field': 'languages', 'value': 'he'}], 'he')
        self.assertEqual(got, ['האתר יהיה בעברית'])

    def test_a_decision_the_customer_handed_over_is_told_in_a_plain_sentence(self):
        got = S._chosen_lines([{'field': 'personal_data', 'value': 'no', 'source': 'delegated'},
                               {'field': 'login', 'value': 'none', 'source': 'default'}], 'he')
        self.assertEqual(got, ['האתר לא ישמור פרטים של אנשים'])
        got = S._chosen_lines([{'field': 'content_only', 'value': 'yes', 'source': 'delegated'},
                               {'field': 'content_only', 'value': 'no', 'source': 'default'}], 'he')
        self.assertEqual(got, ['האתר רק מציג מידע ולא שומר כלום מהמבקרים'])

    def test_a_choice_without_a_plain_sentence_is_not_shown(self):
        self.assertEqual(S._chosen_block([{'field': 'dates', 'value': 'future_year'}], 'he', S._TXT['he']), '')

    def test_the_words_the_owner_found_are_forbidden(self):
        self.assertIn('(לגבי', W.machine_terms('שאלה (לגבי פרטים אישיים)'))
        for lang in ('he', 'en'):
            for key, text in S._TXT[lang].items():
                if isinstance(text, str):
                    self.assertNotIn('(לגבי', text, key)
                    self.assertNotIn('(about ', text, key)


OWNER_ANSWER = 'לא צריך התחברות, האתר פתוח לכולם. לא שומרים פרטים אישיים באתר, הטופס רק שולח את הפרטים לוואטסאפ שלי.'


class NoModelProposals:
    def interpret(self, message, brief=None):
        base = DeterministicInterpreter().interpret(message, brief)
        base.interpreter, base.reply = 'model:fake', 'מובן, תודה.'
        return base


class TheOwnersAnswerAboutPersonalDetails(unittest.TestCase):
    """Production 2026-11-30 10:58: "לא שומרים פרטים אישיים" was a clear NO about personal details, but the "לא צריך התחברות" in
    the same message (the sign-in answer) counted as a negator and stopped every proposal; the agent said it did not understand."""

    def setUp(self):
        p = mock.patch.dict(os.environ, ENV)
        p.start()
        self.addCleanup(p.stop)
        self.sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), worker_interpreter=BakeryModel())
        self.sup.turn(project_id='p', account_id='a', message=BAKERY, lang='he')
        self.sup.worker_interpreter = NoModelProposals()

    def fields(self):
        return {k: v.get('value') for k, v in self.sup.briefs.latest('p').brief.fields.items()}

    def test_the_answer_is_said_back_as_one_plain_question_not_misunderstood(self):
        t = self.sup.turn(project_id='p', account_id='a', message=OWNER_ANSWER, lang='he')
        self.assertNotIn('לא בטוח שהבנתי', t.reply)
        self.assertNotIn('(לגבי', t.reply)
        self.assertIn('האתר אנונימי לגמרי', t.reply)           # positive since 2026-11-30: yes means the stated fact
        self.assertEqual(t.reply.count('?'), 1, t.reply)
        confirm = (self.sup.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm')
        # warehouse 122 (fourth review): the same sentence also reads as content_only = yes ("לא שומרים פרטים"); that is never recorded
        # straight from free text, so it is said back in the same one question, with the one yes
        self.assertEqual(confirm, {'field': 'personal_data', 'value': 'no', 'also': [{'field': 'content_only', 'value': 'yes'}]})

    def test_only_a_whole_yes_sets_it(self):
        self.sup.turn(project_id='p', account_id='a', message=OWNER_ANSWER, lang='he')
        self.assertNotEqual(self.fields().get('personal_data'), 'no')            # said back, not set by the long sentence
        self.sup.turn(project_id='p', account_id='a', message='כן', lang='he')
        self.assertEqual(self.fields().get('personal_data'), 'no')

    def test_an_alternative_to_the_password_is_no_answer_about_sign_in(self):
        from omni_prod.intake import conversation_agent as A
        for text in ('לא צריך סיסמה אלא קוד חד פעמי למנהל', 'לא צריך סיסמה, רק למנהל'):
            self.assertFalse(A.may_propose(text), text)
        self.assertTrue(A.may_propose('לא צריך סיסמה'))

    def test_a_doubtful_sentence_still_proposes_nothing(self):
        self.sup.turn(project_id='p', account_id='a', message='לא צריך התחברות. לא שומרים פרטים אישיים, אבל לא בטוח', lang='he')
        confirm = (self.sup.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm')
        self.assertIsNone(confirm)


class TheStatedPhoneIsNotAskedAgain(unittest.TestCase):
    """Production 2026-11-30 11:01: a brief that said "טלפון 03-9654127. וואטסאפ 052-7418529" in its eighth section was asked
    "what is the phone". The model sees the request only as its first 2,000 characters on later turns, and the domain checklist
    always carries "Phone -- ask"."""

    LONG = BAKERY.replace(' טלפון 03-5551234.', '') + ' ' + ('פרטים נוספים על המאפייה והלחמים. ' * 90) + 'טלפון 03-9654127. וואטסאפ 052-7418529'

    def context(self):
        from omni_prod.intake.interpreter import contextual_user
        with mock.patch.dict(os.environ, ENV):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), worker_interpreter=NoModelProposals())
            sup.turn(project_id='p', account_id='a', message=self.LONG, lang='he')
            brief = sup.briefs.latest('p').brief
            text = contextual_user('כן', brief, history=())
        return brief, json.loads(text.split('\n', 1)[1].rsplit('\nCurrent customer message:', 1)[0])

    def test_the_phone_is_beyond_what_the_model_sees_of_the_request(self):
        brief, _ = self.context()
        from omni_prod.intake.interpreter import GOAL_CHARS
        self.assertGreater(brief.prompt.index('03-9654127'), GOAL_CHARS)

    def test_the_landline_is_confirmed_and_the_whatsapp_mobile_is_not_the_phone(self):
        _, ctx = self.context()
        self.assertEqual(ctx['confirmed']['phone'], '03-9654127')

    def test_no_checklist_item_asks_for_the_phone(self):
        _, ctx = self.context()
        self.assertFalse([x for x in ctx['expert_checklist'] if x.lower().startswith('phone -- ask')], ctx['expert_checklist'])

    def test_a_number_that_is_not_a_phone_to_offer_is_not_confirmed_as_one(self):
        from omni_prod.intake.interpreter import stated_facts
        for text in ('אין לנו טלפון, רק וואטסאפ 052-7418529', 'וואטסאפ 052-7418529', 'פקס 03-9654127',
                     'אל תציגו את הטלפון 03-9654127', 'בלי להציג 03-9654127'):
            self.assertNotIn('phone', stated_facts(text), text)
        self.assertEqual(stated_facts('טלפון 03-9654127'), {'phone': '03-9654127'})

    def test_a_phone_that_was_never_said_is_still_asked(self):
        from omni_prod.intake.interpreter import stated_facts
        self.assertEqual(stated_facts('אתר למאפייה בתל אביב'), {})


class NoVoiceNobodyAskedFor(unittest.TestCase):
    """Production 2026-11-30 11:02: "הקראה קולית עדיין לא זמין" -- the brief never asked for a voice. The creative planner matched
    'קול' and 'voice' inside other words ("קולינרי", "invoice")."""

    def kinds(self, text):
        from omni_prod.media_pipeline import AssetKind, CreativeDirector
        return {r.kind for r in CreativeDirector().plan(text, targets=('web',)).requests}

    def test_a_word_that_only_contains_the_letters_plans_no_voice(self):
        from omni_prod.media_pipeline import AssetKind
        for text in ('אתר למאפייה קולינרית עם קולקציית עוגות אקולוגית', 'a bakery site with an invoice page', 'אלרגנים: אגוזים ושומשום'):
            self.assertNotIn(AssetKind.VOICE, self.kinds(text), text)

    def test_words_that_merely_start_with_the_letters_stay_out(self):
        from omni_prod.media_pipeline import AssetKind
        for text in ('קולינרי', 'קולקציית קיץ', 'אקולוגי', 'invoice', 'מאפייה קולינרית אקולוגית'):
            self.assertNotIn(AssetKind.VOICE, self.kinds(text), text)

    def test_a_voice_the_customer_asked_for_is_still_planned(self):
        from omni_prod.media_pipeline import AssetKind
        for text in ('אתר עם קריינות', 'אני רוצה הקראה קולית של התפריט', 'a site with a voice-over', 'narration please',
                     'שהאתר יקריא והקול יהיה נעים', 'עם קולות של הצוות', 'קולו של המנהל באתר', 'קולם של הלקוחות', 'add voices to it',
                     'ובקול רגוע'):
            self.assertIn(AssetKind.VOICE, self.kinds(text), text)


class TheBlockingQuestionStandsAlone(unittest.TestCase):
    """The same night: the model's allergen question and the gate's "build without it?" came in ONE unnumbered message, so a bare
    "כן" answered neither. The blocking question is asked alone; the sentence has no זמין/זמינה to disagree with its noun."""

    def test_one_question_and_no_gender_word(self):
        from omni_prod.conversation.store import MemoryConversationStore as Store
        unknown = {'can_build': False, 'status': 'READY', 'blockers': [
            {'code': 'spec_not_approved'}, {'code': 'cost_quote_unknown', 'capability_keys': ['media.audio.tts']}]}

        class AsksToo(NoModelProposals):
            def interpret(self, message, brief=None):
                base = super().interpret(message, brief)
                base.reply = 'מה תרצו שנכתוב על אלרגנים, ויש מוצרים שכדאי לסמן?'
                return base
        barber = 'אני רוצה מערכת לניהול תורים למספרה שלי, בלי התחברות, הלקוחות ישאירו טלפון'
        with mock.patch.dict(os.environ, ENV):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=Store(), worker_interpreter=AsksToo(), credits=10,
                                         context=lambda p: {}, admission=lambda pid, row, lang: unknown)
            sup.turn(project_id='p', account_id='a', message=barber, lang='he')
            sup.turn(project_id='p', account_id='a', answers={'personal_data': 'yes'}, lang='he')
            sup.turn(project_id='p', account_id='a', answers={'access_scope': 'internal_link'}, lang='he')
            t = sup.turn(project_id='p', account_id='a', message='תחליט אתה', lang='he')
        self.assertEqual(t.reply.count('?'), 1, t.reply)
        self.assertNotIn('אלרגנים', t.reply)
        self.assertNotIn('עדיין לא זמין', t.reply)
        self.assertIn('אי אפשר לבנות אצלנו', t.reply)


if __name__ == '__main__':
    unittest.main()
