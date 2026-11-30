"""The owner's order of 2026-11-30: the agent talks to the customer like a friend, in plain words, and asks everything that
is missing in ONE numbered message; the customer answers in any form, and an answer closes the question it answers.

The owner's own conversation (physio clinic) showed the opposite, six ways:
1. "לא" typed about the sign-in was recorded on the personal-details question, and "personal details: no, or yes?" came back
   every turn; a plain "כן" did not close it.
2. "לא צריך התחברות" -- a clear answer inside a sentence -- was not read as the sign-in answer.
3. The access question was asked four times, the last after he answered it in full (only three fixed phrases could answer it).
4. "זה נושא רגיש (גישה)..." was glued above an unrelated question (which items get images).
5. The customer read "נושא רגיש", "שדה", "דרישה", "סתירה" and "עוד 6 החלטות כאלה במסך דרישות".
6. The plan panel kept "יש שאלה פתוחה: לאילו פריטים לשים תמונה?" after he answered it in the chat.

Real path: the production ConversationSupervisor with the agent on; only the model is a double (the proposals a model
makes), and the in-memory stores stand in for SQL."""
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import customer_words as W
from omni_prod import discovery as d
from omni_prod.conversation import supervisor as S
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import conversation_agent as A
from omni_prod.intake.interpreter import DeterministicInterpreter, Proposal
from tests.test_conversation_os import MemoryBriefs

ENV = {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1',
       'OMNI_INTAKE_MODEL_BUDGET_USD': '0.05', 'OMNI_INTAKE_DAILY_BUDGET_USD': '0.50',
       'OMNI_INTAKE_CALL_BUDGET_USD': '0.005'}
BRIEF = ('אתר למרפאת פיזיותרפיה "פיזיו פלוס" בחיפה עם תמונות של השירותים, של הצוות ושל המרפאה. '
         'מטופלים קובעים תור, משאירים שם וטלפון. טלפון 03-5551234.')
NO_LOGIN = 'לא צריך התחברות, כל אחד יכול להיכנס'
ACCESS_FINAL = ('גישה: האתר פתוח לכולם לצפייה, בלי התחברות. הפניות מהטופס נשמרות במערכת ורק אני רואה אותן. '
                'זו תשובה סופית.')
IMAGES = 'תמונה לכל אחד מאלה: תמונת פתיחה, 6 השירותים, 4 אנשי הצוות, ו-6 תמונות גלריה של המרפאה.'
FORBIDDEN = ('נושא רגיש', 'שדה', 'דרישה', 'סתירה', 'רגיש (', 'במסך "דרישות"')


class RestatingModel:
    """The live model of that night: on EVERY turn it re-proposes what the first message said (patients leave a name and a
    phone, so personal details are stored; the public uses the site), quoting those first words -- not new facts."""

    def interpret(self, message, brief=None):
        base = DeterministicInterpreter().interpret(message, brief)
        base.interpreter, base.reply = 'model:fake', 'מובן, תודה.'
        base.proposals = list(base.proposals) + [
            Proposal('personal_data', 'yes', 'high', 'מטופלים קובעים תור, משאירים שם וטלפון', 'model'),
            Proposal('audience', 'public', 'high', 'מטופלים', 'model')]
        return base


class Chat(unittest.TestCase):
    model = RestatingModel

    def setUp(self):
        p = mock.patch.dict(os.environ, ENV)
        p.start()
        self.addCleanup(p.stop)
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, worker_interpreter=self.model())
        self.turns = []

    def say(self, text):
        t = self.sup.turn(project_id='p', account_id='a', message=text, lang='he')
        self.turns.append(t)
        return t

    def asked(self):
        return (self.store.messages_for('p')[-1].get('interpretation') or {}).get('asked') or []

    def field(self, name):
        f = self.briefs.latest('p').brief.fields.get(name) or {}
        return f.get('value'), f.get('source')


class TheOwnersConversationReplay(Chat):
    def replay(self):
        for text in (BRIEF, NO_LOGIN, 'לא', 'כן', 'פרטים אישיים: כן, יישמרו שם וטלפון של מטופלים', IMAGES, ACCESS_FINAL, 'כן'):
            self.say(text)           # ... and the "כן" answers the ONE confirmation the agent says back

    def test_a_no_about_the_sign_in_is_not_an_answer_about_personal_details(self):
        self.say(BRIEF)
        self.say(NO_LOGIN)
        self.assertEqual(self.field('login'), ('none', 'message'))          # the sentence answered the sign-in
        self.assertNotEqual(self.field('personal_data')[0], 'no')           # ... and never the personal-details question

    def test_no_reply_repeats_and_no_internal_word_reaches_the_customer(self):
        self.replay()
        replies = [t.reply for t in self.turns]
        for before, after in zip(replies, replies[1:]):
            self.assertNotEqual(before, after)
        for reply in replies:
            for word in FORBIDDEN:
                self.assertNotIn(word, reply)
            self.assertEqual(W.machine_terms(reply), [], reply)

    def test_the_access_question_is_answered_once_and_never_returns(self):
        self.replay()
        # his words: a PUBLIC site, no visitor sign-in, the form's inquiries seen by him alone = "a sign-in for the manager,
        # the public only fills a form" -- never "an internal tool" (review of #615)
        self.assertEqual(self.field('access_scope'), ('add_login', 'answer'))
        self.assertEqual(self.field('personal_data'), ('yes', 'answer'))                # the safe default never undid it
        # fail-closed: the sensitive value came from ONE confirmation, said back in plain words, not from his sentence
        confirmations = [m for m in self.store.messages_for('p') if (m.get('interpretation') or {}).get('confirm')]
        self.assertEqual(len(confirmations), 1)
        self.assertEqual(confirmations[0]['interpretation']['confirm'], {'field': 'access_scope', 'value': 'add_login'})
        history = [(m.get('interpretation') or {}).get('asked') or [] for m in self.store.messages_for('p')
                   if m.get('role') == 'assistant']
        self.assertEqual(history[-1], [])                                   # the final answer closes it: nothing is asked
        self.assertEqual(sum('access_scope' in a for a in history), 5, history)   # and it never came back after the answer
        self.assertIn('התחברות', self.turns[-1].reply)                       # the platform's honest limit, said once

    def test_the_safe_default_never_undoes_an_answer_the_customer_gave(self):
        # review of #615: after three shows the access question took "do not store personal details" -- for a customer who
        # had just answered "personal details: yes". A list they replied to (even in part) is not an ignored show.
        for text in (BRIEF, NO_LOGIN, 'לא', 'כן', 'פרטים אישיים: כן, יישמרו שם וטלפון של מטופלים'):
            t = self.say(text)
        self.assertEqual(self.field('personal_data'), ('yes', 'message'))      # his words do not turn into an answer
        self.assertNotEqual(self.field('access_scope')[1], 'default')
        self.assertNotIn('ברירת מחדל', t.reply)
        self.assertIn('access_scope', self.asked())                           # still asked, in words, not decided for them
        # the same answer given before the third show: the count starts again
        shown = self.sup._cards_shown('p', 'access_scope')
        self.assertLess(shown, 4)

    def test_a_safe_default_is_never_chosen_against_a_button_answer(self):
        # personal details answered "yes" with the button; the access question then stays unanswered through three shows
        self.say(BRIEF)
        self.sup.turn(project_id='p', account_id='a', answers={'personal_data': 'yes'}, lang='he')
        self.say(NO_LOGIN)
        for text in ('לא', 'כן', 'כן, תודה', 'ודאי', 'לא'):
            t = self.say(text)
        self.assertEqual(self.field('personal_data'), ('yes', 'answer'))
        self.assertNotEqual(self.field('access_scope'), ('no_personal', 'default'))
        self.assertNotIn('ברירת מחדל', t.reply)

    def test_the_pictures_list_is_read_after_a_confirmation_turn_too(self):
        # the confirmation asks nothing else, so the turn before the pictures answer did not ask the pictures question
        self.say(BRIEF)
        self.say(NO_LOGIN)
        self.say(ACCESS_FINAL)                                                # -> one confirmation
        self.assertTrue((self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm'))
        self.say(IMAGES)
        self.assertEqual([q.id for q in self.sup._contract_open(self.briefs.latest('p')) if q.id in d.PICTURE_QUESTIONS], [])

    def test_a_non_answer_is_asked_again_in_other_words_not_the_same_sentence(self):
        self.say(BRIEF)
        first = self.say(NO_LOGIN)
        self.assertIn('access_scope', self.asked())
        again = self.say('כן')                                              # names no option
        self.assertIn('access_scope', self.asked())
        self.assertNotEqual(again.reply, first.reply)
        self.assertIn('לא בטוח שהבנתי', again.reply)

    def test_the_images_answer_in_the_chat_closes_the_question_the_plan_would_show(self):
        self.replay()
        brief = self.briefs.latest('p')
        self.assertEqual([q.id for q in self.sup._contract_open(brief) if q.id in d.PICTURE_QUESTIONS], [])
        # the sign-in for the manager is a capability the platform does not offer yet: said honestly, nothing is asked again
        self.assertNotIn('כמה דברים', self.turns[-1].reply)
        self.assertEqual(self.asked(), [])
        self.assertIn('6 השירותים', brief.brief.assets['pictures']['image_items']['answer'])

    def test_every_open_question_that_blocks_the_build_is_in_one_numbered_message(self):
        self.say(BRIEF)
        t = self.say(NO_LOGIN)
        self.assertIn('כמה דברים', t.reply)
        self.assertEqual(self.asked(), ['access_scope', 'image_items'])      # the access question AND the pictures' items
        self.assertIn('לאילו פריטים לשים תמונה', t.reply)
        self.assertEqual(len(re.findall(r'(?m)^\d\. ', t.reply)), 2)
        self.assertNotIn('במסך', t.reply)


class FreeFormAnswersToTheList(Chat):
    def test_numbered_answers_close_both_lines_of_the_list(self):
        self.say(BRIEF)
        self.say(NO_LOGIN)
        t = self.say('1 רק אנחנו, זה כלי פנימי, 2 שירותים, צוות, גלריה')
        self.assertEqual([q.id for q in self.sup._contract_open(self.briefs.latest('p')) if q.id in d.PICTURE_QUESTIONS], [])
        self.assertNotIn('כמה דברים', t.reply)                               # nothing of it is asked again
        # the pictures line is closed; the access line is only PROPOSED, said back as one question, then set by the "yes"
        self.assertIsNone(self.briefs.latest('p').brief.fields.get('access_scope'))
        self.assertEqual((self.store.messages_for('p')[-1]['interpretation']).get('confirm'),
                         {'field': 'access_scope', 'value': 'internal_link'})
        self.say('כן')
        self.assertEqual(self.field('access_scope'), ('internal_link', 'answer'))

    def test_the_one_question_left_is_put_in_words_not_only_recorded(self):
        self.say(BRIEF)
        self.say(NO_LOGIN)
        t = self.say('2 שירותים, צוות, גלריה')                                # answers the items; the access line is left
        self.assertEqual(self.asked(), ['access_scope'])
        self.assertIn(d.BY_ID['access_scope'].he[:25], t.reply)
        self.assertNotIn('כמה דברים', t.reply)                               # one thing left: asked as one question

    def test_the_words_of_one_answer_are_mapped_to_the_right_questions(self):
        qs = [d.BY_ID['audience'], d.BY_ID['goal'], d.BY_ID['logo']]
        self.assertEqual(A.read_answers(qs, '1 כל אחד, 2 למייל, אין לוגו'),
                         {'audience': 'public', 'goal': 'למייל', 'logo': 'none'})
        self.assertEqual(A.numbered_segments('תמונה ל-6 השירותים, 4 אנשי הצוות'), {})     # counts are not answers
        self.assertEqual(A.read_answers([d.BY_ID['access_scope']], '2'), {'access_scope': 'add_login'})

    def test_a_bare_yes_belongs_to_one_question_only(self):
        qs = [d.BY_ID['login'], d.BY_ID['personal_data']]
        self.assertEqual(A.read_answers(qs, 'לא'), {})                       # a bare no to a LIST belongs to no line
        self.assertEqual(A.read_answers(qs, 'כן'), {})
        # nor does a sentence that only STARTS with one: it needs its line's number (second review of #615)
        self.assertEqual(A.read_answers(qs, 'לא אני משנה את האתר דרך כאן בעתיד'), {})
        self.assertEqual(A.read_answers(qs, '1 לא אני משנה את האתר דרך כאן בעתיד'), {'login': 'none'})
        self.assertEqual(A.read_answers([d.BY_ID['personal_data']], 'לא'), {'personal_data': 'no'})   # the only open question

    def test_a_generic_assent_names_no_line_of_a_list(self):
        qs = [d.BY_ID['login'], d.BY_ID['personal_data'], d.BY_ID['access_scope']]
        for text in ('כן', 'לא', 'כן, תודה', 'לא, תודה', 'בטח', 'ודאי', 'כמובן', 'yes', 'no thanks'):
            with self.subTest(text):
                self.assertEqual(A.read_answers(qs, text), {})
        self.assertEqual(A.read_answers([d.BY_ID['personal_data']], 'כן, תודה'), {'personal_data': 'yes'})   # one question
        self.assertEqual(A.read_answers(qs, '1 לא, 2 כן'), {'login': 'none', 'personal_data': 'yes'})        # numbered

    def test_an_answer_inside_a_sentence_counts(self):
        self.assertIsNone(A.typed_choice(d.BY_ID['personal_data'], NO_LOGIN))
        self.assertEqual(A.typed_choice(d.BY_ID['login'], NO_LOGIN), 'none')
        self.assertEqual(A.typed_choice(d.BY_ID['access_scope'], ACCESS_FINAL), 'add_login')
        self.assertEqual(A.typed_choice(d.BY_ID['access_scope'], 'אני נכנס עם סיסמה והמבקרים רק ממלאים טופס'), 'add_login')
        self.assertEqual(A.typed_choice(d.BY_ID['access_scope'], 'לא לשמור פרטים בכלל'), 'no_personal')
        self.assertEqual(A.labelled_answers(ACCESS_FINAL), {'access_scope': 'add_login'})

    def test_a_contradictory_or_negated_phrase_decides_nothing_and_is_asked_again(self):
        q = d.BY_ID['access_scope']
        for text in ('בלי סיסמה, רק אני רואה', 'לא צריך סיסמה, והפניות מהטופס רק אני רואה', 'לא צריך סיסמה',
                     'כלי פנימי ורק אני רואה אחרי כניסה עם סיסמה'):
            with self.subTest(text):
                self.assertIsNone(A.typed_choice(q, text))
        # a negation that governs the thing named decides nothing either (second review of #615)
        for text in ('זה לא כלי פנימי', 'לא רוצה שום כלי פנימי', 'אני לא נכנס עם סיסמה, ורק אני רואה',
                     'לא צריך שרק אני אראה את הפניות מהטופס'):
            with self.subTest(text):
                self.assertIsNone(A.typed_choice(q, text))
        # but "בלי התחברות" for the visitors is not a negation of what follows it
        self.assertEqual(A.typed_choice(q, 'בלי התחברות ורק אני רואה את הפניות מהטופס'), 'add_login')
        # a password for HIM is a password for him, whatever the visitors need
        self.assertEqual(A.typed_choice(q, 'בלי התחברות לגולשים, ורק אני רואה אחרי כניסה עם סיסמה'), 'add_login')
        self.assertEqual(A.typed_choice(q, 'כלי פנימי, רק אנחנו'), 'internal_link')


class TheRealSupervisorAsksAgain(unittest.TestCase):
    """Second review of #615, on the production supervisor: a negated or generic reply to a list sets no sensitive field."""
    REQUEST = 'אתר תדמית לחברת דלתות "148 דלתות" באשקלון, טלפון 050-345-6723. התקנת דלתות ממד ודלתות פנים.'

    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {})

    def fields(self):
        return self.briefs.latest('p').brief.fields

    def test_generic_assent_to_a_list_sets_nothing(self):
        for text in ('כן, תודה', 'לא, תודה', 'בטח', 'ודאי'):
            with self.subTest(text):
                self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
                self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, credits=10, context=lambda p: {})
                self.sup.turn(project_id='p', account_id='a', message=self.REQUEST, lang='he')
                asked = (self.store.messages_for('p')[-1].get('interpretation') or {}).get('asked') or []
                self.assertGreaterEqual(len(asked), 2, asked)               # a list: personal details and content only
                self.sup.turn(project_id='p', account_id='a', message=text, lang='he')
                self.assertFalse(any(f.get('source') == 'answer' for k, f in self.fields().items() if k in asked), text)


class TheAccessAnswerAskedBackInTheRealSupervisor(Chat):
    def test_a_negated_phrase_records_nothing_and_asks_again(self):
        for text in ('זה לא כלי פנימי', 'אני לא נכנס עם סיסמה, ורק אני רואה', 'לא צריך שרק אני אראה את הפניות מהטופס'):
            with self.subTest(text):
                self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()      # a fresh conversation each
                self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, worker_interpreter=self.model())
                self.say(BRIEF)
                self.say(NO_LOGIN)
                t = self.say(text)
                self.assertIsNone(self.briefs.latest('p').brief.fields.get('access_scope'), t.reply)
                self.assertIn('access_scope', self.asked())


class ModelProposesAccess(RestatingModel):
    """A model that proposes the access value (high, with a quote from the message) whenever the message names one."""

    def interpret(self, message, brief=None):
        base = super().interpret(message, brief)
        if 'כלי פנימי' in message:
            base.proposals.append(Proposal('access_scope', 'internal_link', 'high', 'כלי פנימי', 'model'))
        return base


# every phrasing the three reviews of #615 found (and the coordinator's), to the ONE access line of the numbered list
NEGATED_OR_CONTRADICTORY = (
    'בלי סיסמה, רק אני רואה', 'לא צריך סיסמה, והפניות מהטופס רק אני רואה', 'לא צריך סיסמה',
    'כלי פנימי ורק אני רואה אחרי כניסה עם סיסמה',
    'זה לא כלי פנימי', 'לא רוצה שום כלי פנימי', 'אני לא נכנס עם סיסמה, ורק אני רואה',
    'לא צריך שרק אני אראה את הפניות מהטופס',
    'אל תבנו כלי פנימי', 'זה אינו כלי פנימי', 'אנחנו איננו כלי פנימי', 'ולא כלי פנימי', 'ובלי סיסמה, רק אני רואה',
    'מה פתאום כלי פנימי', 'כלי פנימי? לא', 'רק אנחנו? לא!', 'it is not an internal tool', "don't build an internal tool",
    'אין', 'בלי', 'אין לוגו', 'not sure', 'כן', 'לא', 'כן, תודה', 'ודאי')


class FailClosedForSensitiveValues(Chat):
    """Third review of #615: a word list is never complete, so a sensitive value (what is kept, who signs in, who sees what
    people leave) is never SET by free text. Words only propose; the agent says the proposal back as one question; only an
    explicit yes (or the button) sets it. Every phrasing the reviews found sets nothing."""

    def fresh(self, model=None):
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, worker_interpreter=(model or self.model)())
        self.say(BRIEF)
        self.say(NO_LOGIN)                                                 # the numbered message: access + the pictures

    def confirm(self):
        return (self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm')

    def test_no_phrasing_found_by_the_reviews_sets_the_access_value(self):
        for text in NEGATED_OR_CONTRADICTORY:
            for model in (RestatingModel, ModelProposesAccess):
                with self.subTest(text=text, model=model.__name__):
                    self.fresh(model)
                    self.say(text)
                    self.assertIsNone(self.briefs.latest('p').brief.fields.get('access_scope'))
                    if model is RestatingModel:                               # the reader proposes nothing: it is asked again
                        self.assertIsNone(self.confirm())
                    # a MODEL may propose a value for it; then it is said back as one question and still not set

    def test_a_clean_phrase_is_proposed_said_back_and_set_only_by_the_yes(self):
        for text, value in ((ACCESS_FINAL, 'add_login'), ('כלי פנימי, רק אנחנו', 'internal_link'),
                            ('לא לשמור פרטים בכלל', 'no_personal'),
                            ('only I can see the form submissions, the site is open to everyone without a sign-in', 'add_login')):
            for model in (RestatingModel, ModelProposesAccess):
                with self.subTest(text=text, model=model.__name__):
                    self.fresh(model)
                    self.say(text)
                    self.assertIsNone(self.briefs.latest('p').brief.fields.get('access_scope'))
                    self.assertEqual(self.confirm(), {'field': 'access_scope', 'value': value})
                    self.say('כן')
                    if value == 'no_personal':       # "keep nothing" makes the access question moot: the answer lands on both
                        self.assertEqual(self.field('personal_data'), ('no', 'answer'))
                    else:
                        self.assertEqual(self.field('access_scope'), (value, 'answer'))

    def test_a_no_to_the_confirmation_asks_the_original_question_again(self):
        self.fresh()
        self.say(ACCESS_FINAL)
        self.assertTrue(self.confirm())
        t = self.say('לא')
        self.assertIsNone(self.briefs.latest('p').brief.fields.get('access_scope'))
        self.assertIn('access_scope', self.asked())
        self.assertNotIn('נכון? (כן / לא)', t.reply)

    def test_only_a_whole_yes_confirms(self):
        for answer in ('כן אבל בלי סיסמה', 'כן, ורק אני רואה', 'אולי', 'לא בטוח'):
            with self.subTest(answer):
                self.fresh()
                self.say(ACCESS_FINAL)
                self.say(answer)
                self.assertNotEqual(self.field('access_scope')[1], 'answer')

    def test_a_proposal_and_its_confirmation_are_the_only_extra_question(self):
        # the whole owner sequence: at most ONE confirmation for access + personal details, then the platform's honest message
        for text in (BRIEF, NO_LOGIN, 'לא', 'כן', 'פרטים אישיים: כן, יישמרו שם וטלפון של מטופלים', IMAGES, ACCESS_FINAL, 'כן'):
            self.say(text)
        confirmations = [m for m in self.store.messages_for('p') if (m.get('interpretation') or {}).get('confirm')]
        self.assertEqual(len(confirmations), 1)


class FailClosedOnTheOtherSensitiveLines(unittest.TestCase):
    """The same on a list of yes/no lines (what is kept about people, content only): a bare or negated word names none."""
    REQUEST = TheRealSupervisorAsksAgain.REQUEST

    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)

    def test_words_that_are_not_a_whole_yes_or_no_set_no_sensitive_line(self):
        for text in ('אין', 'בלי', 'אין לוגו', 'not sure', 'לא, תודה', 'כן, תודה', 'ודאי', 'בטח', 'שניהם', 'both'):
            with self.subTest(text):
                briefs, store = MemoryBriefs(), MemoryConversationStore()
                sup = ConversationSupervisor(briefs=briefs, store=store, credits=10, context=lambda p: {})
                sup.turn(project_id='p', account_id='a', message=self.REQUEST, lang='he')
                asked = (store.messages_for('p')[-1].get('interpretation') or {}).get('asked') or []
                self.assertGreaterEqual(len(asked), 2, asked)
                sup.turn(project_id='p', account_id='a', message=text, lang='he')
                fields = briefs.latest('p').brief.fields
                for qid in ('personal_data', 'login', 'access_scope', 'audience'):
                    self.assertNotEqual((fields.get(qid) or {}).get('source'), 'answer', (text, qid))

    def test_a_numbered_yes_or_no_is_a_proposal_said_back(self):
        briefs, store = MemoryBriefs(), MemoryConversationStore()
        sup = ConversationSupervisor(briefs=briefs, store=store, credits=10, context=lambda p: {})
        sup.turn(project_id='p', account_id='a', message=self.REQUEST, lang='he')
        asked = (store.messages_for('p')[-1].get('interpretation') or {}).get('asked') or []
        line = asked.index('personal_data') + 1
        sup.turn(project_id='p', account_id='a', message=f'{line} לא', lang='he')
        self.assertEqual((store.messages_for('p')[-1].get('interpretation') or {}).get('confirm'),
                         {'field': 'personal_data', 'value': 'no'})
        self.assertNotEqual((briefs.latest('p').brief.fields.get('personal_data') or {}).get('source'), 'answer')
        sup.turn(project_id='p', account_id='a', message='כן', lang='he')
        self.assertEqual((briefs.latest('p').brief.fields.get('personal_data') or {}).get('source'), 'answer')


class ModelProposesWhateverYouSay(RestatingModel):
    """A model that proposes access_scope=internal_link quoting the customer's own message, whatever it is."""

    def interpret(self, message, brief=None):
        base = super().interpret(message, brief)
        base.proposals.append(Proposal('access_scope', 'internal_link', 'high', message.strip(), 'model'))
        return base


class FourthReviewOfTheDirectPath(Chat):
    """A bare yes or no sets a sensitive value directly ONLY when the one line shown is itself a yes/no question; a model's
    proposal for a three-answer line (access, sign-in), or a line of a list, goes through the confirmation like the rest."""

    def test_a_model_proposal_for_the_access_line_is_not_set_by_a_bare_yes(self):
        for word in ('כן', 'לא', 'בטח', 'נכון', 'ודאי'):
            with self.subTest(word):
                self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
                self.sup = ConversationSupervisor(briefs=self.briefs, store=self.store, worker_interpreter=ModelProposesWhateverYouSay())
                self.say(BRIEF)
                self.say(NO_LOGIN)
                self.say(IMAGES)                                            # the access line is now the only one left
                self.assertEqual(self.asked(), ['access_scope'])
                self.say(word)
                self.assertNotEqual(self.field('access_scope')[1], 'answer')

    def test_a_bare_answer_to_the_login_line_is_a_proposal_said_back(self):
        from omni_prod.conversation.supervisor import ConversationSupervisor as S
        login = d.BY_ID['login']
        for word in ('כן', 'לא', 'בטח'):
            direct, proposal = S._propose_sensitive({'login': 'simple'}, [login], word, 1)
            self.assertEqual((direct, proposal), ({}, ('login', 'simple')), word)
        direct, proposal = S._propose_sensitive({'personal_data': 'no'}, [d.BY_ID['personal_data']], 'לא', 1)
        self.assertEqual((direct, proposal), ({'personal_data': 'no'}, None))   # a real yes/no question: explicit is enough
        # ... but only a WHOLE yes or no: a sentence with a negator sets nothing and proposes nothing
        direct, proposal = S._propose_sensitive({'personal_data': 'no'}, [d.BY_ID['personal_data']], 'לא, רק הטלפון שלי', 1)
        self.assertEqual((direct, proposal), ({}, None))

    def test_a_line_of_a_list_never_takes_a_bare_yes_even_when_the_others_are_not_choices(self):
        from omni_prod.conversation.supervisor import ConversationSupervisor as S
        pd = d.BY_ID['personal_data']
        # personal details + the pictures' items: two lines shown, only one of them a choice question
        self.assertEqual(A.read_answers([pd], 'לא', lines=2), {})
        self.assertEqual(A.read_answers([pd], 'לא', lines=1), {'personal_data': 'no'})
        direct, proposal = S._propose_sensitive({'personal_data': 'no'}, [pd], 'לא', 2)
        self.assertEqual((direct, proposal), ({}, ('personal_data', 'no')))

    def test_the_evidence_of_a_model_proposal_must_stand_in_the_message(self):
        q = d.BY_ID['access_scope']
        interp = type('I', (), {'proposals': [Proposal('access_scope', 'internal_link', 'high', 'כלי פנימי', 'model')]})()
        self.assertEqual(A.model_choice(q, interp, 'זה כלי פנימי של העסק'), 'internal_link')
        self.assertIsNone(A.model_choice(q, interp, 'כן'))

    def test_a_yes_that_is_a_question_back_does_not_confirm(self):
        for text in ('כן?', 'כן ?', 'נכון?', 'yes?'):
            self.assertIsNone(A.explicit_yesno(text), text)
        self.fresh_owner = True
        self.say(BRIEF)
        self.say(NO_LOGIN)
        self.say(ACCESS_FINAL)
        self.assertTrue((self.store.messages_for('p')[-1].get('interpretation') or {}).get('confirm'))
        self.say('כן?')
        self.assertNotEqual(self.field('access_scope')[1], 'answer')

    def test_the_internal_tool_confirmation_says_that_people_details_are_kept(self):
        for lang in ('he', 'en'):
            text = A.confirm_question('access_scope', 'internal_link', lang)
            self.assertTrue('פרטים של אנשים' in text or "People's details" in text, text)


class QuotingModel:
    """A model double for the end-to-end wiring tests: `proposes` is the value it proposes for personal details when the
    customer's whole message is a bare yes/no (quoting that message), `fake_quote` makes it quote words that are NOT in the
    message for the access line."""

    def __init__(self, proposes=None, fake_quote=False):
        self.proposes, self.fake_quote = proposes, fake_quote

    def interpret(self, message, brief=None):
        # the fake-quote variant is the physio conversation (the model that restates the request), so the access line is asked
        base = (RestatingModel() if self.fake_quote else DeterministicInterpreter()).interpret(message, brief)
        base.interpreter, base.reply = 'model:fake', 'מובן.'
        if self.proposes and message.strip() in ('כן', 'לא'):
            base.proposals.append(Proposal('personal_data', self.proposes, 'high', message.strip(), 'model'))
        if self.fake_quote:
            base.proposals.append(Proposal('access_scope', 'internal_link', 'high', 'ציטוט שלא נאמר מעולם', 'model'))
        return base


class TheSupervisorWiringEndToEnd(unittest.TestCase):
    """Fifth review of #615 (CLAUDE.md section 3): the lines of the real supervisor that pass `lines` (how many were shown)
    and `message` (for the model's quote) to the readers have a test and a control of their own."""
    RESTAURANT = ('תבנה לי אתר למסעדה שלי "השף הקטן" עם תמונות של המנות. אתר תוכן בלבד, לא שומרים כלום. '
                  'טלפון 03-5551234')

    def setUp(self):
        p = mock.patch.dict(os.environ, ENV)
        p.start()
        self.addCleanup(p.stop)

    def sup(self, model):
        self.briefs, self.store = MemoryBriefs(), MemoryConversationStore()
        return ConversationSupervisor(briefs=self.briefs, store=self.store, worker_interpreter=model)

    def meta(self):
        return self.store.messages_for('p')[-1].get('interpretation') or {}

    def personal(self):
        return (self.briefs.latest('p').brief.fields.get('personal_data') or {}).get('source')

    def two_lines(self, sup):
        """personal details + the pictures' items: two lines shown, only ONE of them a choice question."""
        sup.turn(project_id='p', account_id='a', message=self.RESTAURANT, lang='he')
        sup.turn(project_id='p', account_id='a', answers={'content_only': 'yes'}, lang='he')
        sup.turn(project_id='p', account_id='a', message='שלום', lang='he')
        self.assertEqual(self.meta().get('asked'), ['personal_data', 'image_items'])

    def test_a_bare_yes_or_no_to_two_lines_names_neither(self):
        for word in ('כן', 'לא'):
            with self.subTest(word):
                sup = self.sup(QuotingModel())
                self.two_lines(sup)
                sup.turn(project_id='p', account_id='a', message=word, lang='he')
                self.assertIsNone(self.meta().get('confirm'))              # not even a proposal
                self.assertIsNone(self.briefs.latest('p').brief.fields.get('personal_data'))

    def test_a_model_proposal_for_one_of_two_lines_is_said_back_not_set(self):
        for word, value in (('לא', 'no'), ('כן', 'yes')):
            with self.subTest(word):
                sup = self.sup(QuotingModel(proposes=value))
                self.two_lines(sup)
                sup.turn(project_id='p', account_id='a', message=word, lang='he')
                self.assertEqual(self.meta().get('confirm'), {'field': 'personal_data', 'value': value})
                self.assertNotEqual(self.personal(), 'answer')

    def test_a_model_quote_that_is_not_in_the_message_makes_no_proposal(self):
        sup = self.sup(QuotingModel(fake_quote=True))
        sup.turn(project_id='p', account_id='a', message=BRIEF, lang='he')
        sup.turn(project_id='p', account_id='a', message=NO_LOGIN, lang='he')            # the access line is asked
        self.assertIn('access_scope', self.meta().get('asked'))
        sup.turn(project_id='p', account_id='a', message='תודה רבה, אני בודק', lang='he')
        self.assertIsNone(self.meta().get('confirm'))
        self.assertIsNone(self.briefs.latest('p').brief.fields.get('access_scope'))


class TheseTestsLeaveNoGlobalStateBehind(unittest.TestCase):
    """The acceptance run W runs every module in forked workers that each run MANY modules one after another (#606): a test
    that leaves os.environ, logging, the signal handlers or sys.modules changed breaks whichever module follows it. The
    conversation classes of this file (the heaviest users of the supervisor) are run in-process and the state compared."""

    def snapshot(self):
        import logging
        import signal
        return {'environ': dict(os.environ), 'disable': logging.root.manager.disable,
                'root_level': logging.root.level, 'root_handlers': list(logging.root.handlers),
                'logger_levels': {n: lg.level for n, lg in logging.root.manager.loggerDict.items()
                                  if n.startswith('omni_prod') and hasattr(lg, 'level')},
                'signals': {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)},
                'omni_modules': {k for k in __import__('sys').modules if k.startswith('omni_prod')} - {
                    k for k in __import__('sys').modules if k.startswith('omni_prod.conversation')}}

    def test_running_the_conversation_classes_changes_nothing_global(self):
        loader = unittest.defaultTestLoader
        suite = unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in (
            TheSupervisorWiringEndToEnd, FailClosedForSensitiveValues, OneYesOrNoClosesACheck))
        import io
        before = self.snapshot()
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        after = self.snapshot()
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        for key in before:
            if key == 'omni_modules':
                self.assertLessEqual(before[key] - after[key], set(), 'a module dropped from sys.modules')
            else:
                self.assertEqual(before[key], after[key], key)


class OneYesOrNoClosesACheck(Chat):
    """The customer ANSWERED a question; the model keeps restating the request's old words (no new fact) -- that never
    reopens it. The model quoting the customer's NEW words is asked back once, as a yes/no question that means what it
    says; "כן" closes it, and the model's later restatements do not reopen it."""

    class Model:
        def interpret(self, message, brief=None):
            base = DeterministicInterpreter().interpret(message, brief)
            base.interpreter, base.reply = 'model:fake', 'מובן, תודה.'
            base.proposals = [p for p in base.proposals if p.field != 'personal_data']
            if 'נשמור גם שם וטלפון' in message:                      # a NEW fact, quoted from this very message
                base.proposals.append(Proposal('personal_data', 'yes', 'high', 'נשמור גם שם וטלפון', 'model'))
            elif message.startswith('תודה'):                          # later: the model restates 'no' from old words
                base.proposals.append(Proposal('personal_data', 'no', 'high', 'אתר למרפאה', 'model'))
            else:                                                     # restates what the request said, every turn
                base.proposals.append(Proposal('personal_data', 'yes', 'high', 'משאירים שם וטלפון', 'model'))
            return base

    model = Model

    def answered(self, value):
        """The customer answers the personal-details question with its button (the other way to set a sensitive value)."""
        self.sup.turn(project_id='p', account_id='a', answers={'personal_data': value}, lang='he')

    def test_a_restatement_never_reopens_an_answer(self):
        self.say('אתר למרפאה "פיזיו" בחיפה, מטופלים משאירים שם וטלפון. טלפון 03-5551234')
        self.answered('no')
        self.assertEqual(self.field('personal_data'), ('no', 'answer'))
        for text in ('יש עוד משהו', 'עוד משהו קטן'):
            t = self.say(text)
            self.assertEqual((t.interpretation or {}).get('conflicts'), [], t.reply)
            self.assertNotIn('רק לוודא לפני שאני משנה', t.reply)
            self.assertEqual(self.field('personal_data'), ('no', 'answer'))

    def test_the_check_is_yes_or_no_and_a_yes_closes_it_for_good(self):
        self.say('אתר למרפאה "פיזיו" בחיפה, מטופלים משאירים שם וטלפון. טלפון 03-5551234')
        self.answered('no')
        t = self.say('נשמור גם שם וטלפון של מטופלים')
        self.assertIn('כן או לא', t.reply)
        self.assertIn('personal_data', self.asked())
        self.assertEqual(self.field('personal_data'), ('no', 'answer'))      # nothing changed before the customer says
        self.say('כן')
        self.assertEqual(self.field('personal_data'), ('yes', 'answer'))
        for _ in range(2):                                                  # the model now says "no", quoting old words
            t = self.say('תודה')
            self.assertNotIn('רק לוודא לפני שאני משנה', t.reply)
            self.assertEqual((t.interpretation or {}).get('conflicts'), [])
            self.assertEqual(self.field('personal_data'), ('yes', 'answer'))


class TheLeadInBelongsToItsQuestion(unittest.TestCase):
    T = S._TXT['he']

    def lines(self, conflicts, asked):
        return S.ConversationSupervisor._conflict_lines(
            conflicts, [d.BY_ID[a] for a in asked], self.T, 'he', True)

    def test_the_lead_in_is_said_only_over_its_own_question(self):
        c = [{'field': 'access_scope', 'current': None, 'proposed': 'internal_link'}]
        # 2026-11-30 (a bakery): in words, an unconfirmed value has no lead-in -- the question itself is what is read
        self.assertEqual(self.lines(c, ['access_scope']), [])
        card = S.ConversationSupervisor._conflict_lines(c, [d.BY_ID['access_scope']], self.T, 'he', False)
        self.assertEqual(len(card), 1)                                       # a card has one plain line, no category
        self.assertNotIn('(', card[0])
        self.assertEqual(self.lines(c, ['image_kind']), [])

    def test_a_yes_no_field_asks_its_own_question(self):
        c = [{'field': 'personal_data', 'current': 'no', 'proposed': 'yes'}]
        line = self.lines(c, ['personal_data'])[0]
        self.assertIn('האם יישמרו פרטים אישיים', line)
        self.assertTrue(line.rstrip().endswith('כן או לא?'))

    def test_the_texts_are_plain_words(self):
        for lang in ('he', 'en'):
            for key, text in S._TXT[lang].items():
                if isinstance(text, str):
                    for word in ('נושא רגיש', 'שדה', 'סתירה', 'sensitive', 'contradiction'):
                        self.assertNotIn(word, text, (lang, key))
                    if lang == 'he':
                        self.assertNotIn('במסך', text.replace('במסך זה', ''), key)


class ThePrincipleIsInTheAgentsInstructions(unittest.TestCase):
    def test_the_agent_is_told_to_talk_like_a_friend_and_to_ask_in_one_list(self):
        from omni_prod.intake.interpreter import SYSTEM
        self.assertIn('FRIEND RULE', SYSTEM)
        self.assertIn('אני צריך ממך רק כמה דברים', SYSTEM)
        for term in ('נושא רגיש', 'רגיש (', 'שדה', 'דרישה', 'סתירה', 'sensitive topic', 'field', 'requirement', 'contradiction'):
            self.assertIn(f'"{term}"', SYSTEM)


if __name__ == '__main__':
    unittest.main()
