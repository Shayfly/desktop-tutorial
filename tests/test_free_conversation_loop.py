"""The loop in the owner's live free conversation (2026-12-16 ~20:02 UTC, flag `owner`, a football-league mobile game): the same fixed question
"הבקשה עכשיו כוללת משהו ששומר מידע. האם האתר שומר מידע?" came back five times or more whatever he answered, and the summary never appeared.

ROOT CAUSE (code, reproduced on main with every flag off, `docs/evidence/free_conversation/owner_loop_replay.txt`): discovery.requirements_text writes the
platform's own decision line "stores nothing" for a game (canvas_game_v1 is one page; progress stays on the device). The brief said
"התקדמות העונה נשמרת במכשיר": the cues "נשמרת"/"נשמר" were read as a storing capability, so persistence.resolve turned the platform's decision STALE and
the build contract asked "האם האתר שומר מידע?". For a game that question has no card (`content_only` is web-only and is dropped on save), no field and
no reader of a typed answer: nothing the customer wrote could ever settle it. Nothing counted it either: it is a contract question in words
(`contract_asked`), outside the `asked` ids the never-twice rule reads, so the layer asked it for ever. The model's words said "now I show you the
summary" because the writer was never told, and was not stopped from promising, what the layer does this turn.

  L  the loop: a game brief with progress on the device reaches the summary and the price, flag off and on
  B  a contract question in words that nothing can answer is recorded as asked, so its second ask closes loudly (the bound)
  S  a question the customer's own words already answered ("אין התחברות") is not asked by the model
  P  the model never promises a summary or a build the layer is not doing this turn
"""
from __future__ import annotations

import logging
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402
import test_free_conversation as T  # noqa: E402
import test_free_conversation_writer as W  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod import discovery as d  # noqa: E402
from omni_prod.intake import free_conversation as FC  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

GAME = (T.GAME + ' התקדמות העונה נשמרת במכשיר. מה אין במשחק: אין תשלומים, אין התחברות או חשבון, אין איסוף מידע אישי.')
QUESTION = 'האם האתר שומר מידע?'


def play(lines, *, flag, writer=None, lead=False):
    env = {**T.GAME_ENV, **({'OMNI_INTAKE_LEAD': 'owner'} if lead else {})}
    return W.drive(lines, writer=writer, flag=flag, **env)


class L_TheLoop(unittest.TestCase):
    ANSWERS = ['שוער וכדור באצטדיון בלילה', 'כן', 'לא', 'כן, זה נכון', 'לא', 'כן']

    def check(self, turns, metas):
        for t, m in zip(turns, metas):
            self.assertNotIn(QUESTION, t.reply, t.reply)
            self.assertNotIn(m.get('contract_asked'), ('persistence', 'persistence_stale'), m)
            self.assertFalse(set(m.get('gate1_held') or ()) & set(('persistence', 'persistence_stale')), m)
        summary = [t for t in turns if t.gate == 'spec' and any(a['type'] == 'approve_spec' for a in t.actions)]
        self.assertTrue(summary, [t.reply[-80:] for t in turns])
        self.assertIn('הערכה: הבנייה תוריד', summary[0].reply)             # the summary carries the price range

    def test_l_a_game_with_progress_on_the_device_reaches_the_summary_flag_off(self):
        turns, _sup, metas = play([GAME] + self.ANSWERS, flag=None)
        self.check(turns, metas)

    def test_l_and_with_the_flag_on_the_lead_reader_and_the_writer(self):
        model = W.FakeModel(W.natural)
        turns, _sup, metas = play([GAME] + self.ANSWERS, flag='owner', writer=model, lead=True)
        self.check(turns, metas)
        self.assertEqual(len(turns), len(self.ANSWERS) + 1)

    def test_l_the_build_contract_asks_no_persistence_question_for_a_game_but_still_asks_a_site(self):
        from omni_prod.product_architect import ProductArchitect
        os.environ.update(T.GAME_ENV)
        try:
            game = d.start(GAME, d.GUIDED)
            self.assertTrue(d.is_game(game))
            ids = [q.id for q in ProductArchitect().compile(d.build_prompt(game)[0], project_id='x', contract_version=1).unresolved_questions]
            self.assertNotIn('persistence_stale', ids)
            self.assertNotIn('persistence', ids)
            site = d.start('אתר לעסק שלי. הלקוחות מזמינים והזמנות נשמרות ברשימה.', d.GUIDED)
            for field_, value in (('content_only', 'yes'), ('personal_data', 'no'), ('login', 'none')):      # "stores nothing" answered, then it stores
                site.fields[field_] = {'value': value, 'source': 'answer'}
            sids = [q.id for q in ProductArchitect().compile(d.build_prompt(site)[0], project_id='x', contract_version=1).unresolved_questions]
            self.assertIn('persistence_stale', sids)                       # a site that stores still asks (the rule is unchanged for it)
        finally:
            for k in T.GAME_ENV:
                os.environ.pop(k, None)


class B_TheBound(unittest.TestCase):
    def finish(self, previous_asked, *, contract='persistence_stale'):
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            t0 = sup.turn(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אתר לעסק שלי', lang='he')
            if previous_asked:
                sup.store.add_message(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='שאלה',
                                      interpretation={'asked': [previous_asked]})
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'שאלה אחת לפני שממשיכים: ' + QUESTION, None, [])
                turn.brief_row = t0.brief_row
                turn.interpretation = {'contract_asked': contract}
                with self.assertLogs('omni_prod', 'ERROR') as logs:
                    logging.getLogger('omni_prod').error('probe')
                    sup._fc_finish(W.PROJECT, turn, 'he', 'לא', None, None)
            finally:
                FC.leave(token)
        return turn, '\n'.join(logs.output)

    def test_b_the_first_ask_is_recorded_and_not_closed(self):
        turn, log = self.finish(None)
        self.assertEqual(list(turn.asked_in_words), ['persistence_stale'])
        self.assertNotIn('FC_REPEAT_CLOSED', log)

    def test_b_the_second_ask_closes_loudly_with_the_way_on(self):
        turn, log = self.finish('persistence_stale')
        self.assertIn('FC_REPEAT_CLOSED', log)
        self.assertEqual(turn.reply, FC.closed_words('he'))
        self.assertTrue(any(a['type'] == 'edit_requirements' for a in turn.actions))

    def test_b_another_contract_question_is_untouched(self):
        turn, log = self.finish('image_subject', contract='image_subject')
        self.assertNotIn('FC_REPEAT_CLOSED', log)
        self.assertEqual(list(getattr(turn, 'asked_in_words', None) or ()), [])


class S_ASettledQuestion(unittest.TestCase):
    def finish(self, customer, question):
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            t0 = sup.turn(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, message=customer, lang='he')
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'שלום! הבנתי את הבקשה. ' + question, None, [])
                turn.brief_row = t0.brief_row
                turn.fc_model_words = True
                sup._fc_finish(W.PROJECT, turn, 'he', customer, None, None)
            finally:
                FC.leave(token)
        return turn

    def test_s_a_question_about_what_the_customer_excluded_is_not_asked(self):
        turn = self.finish('אני רוצה משחק. אין התחברות או חשבון, אין תשלומים, אין איסוף מידע אישי.', 'האם צריך התחברות עם סיסמה?')
        self.assertNotIn('התחברות', turn.reply)
        self.assertNotIn('סיסמה', turn.reply)
        self.assertTrue((turn.interpretation or {}).get('fc', {}).get('dropped_settled_question'))

    def test_s_a_question_about_something_the_customer_did_not_settle_stays(self):
        turn = self.finish('אני רוצה אתר לעסק שלי עם התחברות ללקוחות.', 'האם צריך התחברות עם סיסמה?')
        self.assertIn('התחברות', turn.reply)
        self.assertEqual(FC.question_count(turn.reply), 1)

    def test_s_the_excluded_topics_are_read_from_the_customers_negations_only(self):
        self.assertEqual(FC.excluded_topics('אין התחברות או חשבון, אין תשלומים, אין איסוף מידע אישי'), {'login', 'payment', 'personal'})
        self.assertEqual(FC.excluded_topics('אני רוצה התחברות ותשלום'), set())


class P_NoPromise(unittest.TestCase):
    def test_p_a_promise_of_a_summary_or_a_build_is_refused_unless_the_layer_shows_it(self):
        for text in ('מעולה, זה סגור. עכשיו אני מציג לך סיכום של מה שהבנתי. כתבו לי מה לשנות.', 'הבנתי, נתחיל לבנות עוד רגע. כתבו לי מה לשנות.'):
            refused = FC.check_words(W.env_json(text), lang='he', mode='reply', ask_id=None)
            self.assertIsNone(refused.text, text)
            self.assertEqual(FC.refusal_class(refused.problems[0]), 'promise')
            self.assertIsNotNone(FC.check_words(W.env_json(text), lang='he', mode='reply', ask_id=None, summary_due=True, has_button=True).text)
        self.assertIsNotNone(FC.check_words(W.env_json('הבנתי, תודה. כתבו לי מה לשנות.'), lang='he', mode='reply', ask_id=None).text)


BRIEF = open(os.path.join(os.path.dirname(__file__), 'fixtures', 'stars_league_game_brief_2026-12-16.txt'), encoding='utf-8').read().strip()
GAME_ANSWER = '1 מודרני וצבעוני, 2 מנצחים כשמסיימים עם יותר שערים מהיריב ומפסידים אם היריב הבקיע יותר, 3 שלוש רמות קושי: קל, בינוני וקשה'


FOUR_REAL_APPS = ('משחק כדורגל שכונתי: אפליקציה לניהול הקבוצה, רישום שחקנים, טבלת ליגה ותשלומי דמי חבר',
                  'game: a dashboard to track my team stats and league table with logins for coaches',
                  'משחק — מועדון כדורגל שכונתי: אתר עם לוח משחקים, טבלת ליגה והרשמה לשחקנים',
                  'משחק, תשבץ יומי: מערכת למנויים עם התחברות ותשלום חודשי')
WIN = 'מנצחים כשמסיימים עם יותר שערים מהיריב ומפסידים אם היריב הבקיע יותר'
OWNER_ENV = {**T.GAME_ENV, 'OMNI_INTAKE_LEAD': 'owner'}


def in_the_flag():
    """The free-conversation flag on for the owner's account, as inside a flagged turn."""
    import contextlib

    @contextlib.contextmanager
    def ctx():
        with T._env('owner'):
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                yield
            finally:
                FC.leave(token)
    return ctx()


class R_TheOwnersRealBrief(unittest.TestCase):
    """The owner's brief itself (tests/fixtures/stars_league_game_brief_2026-12-16.txt, pasted by him as is). Review of #783: it OPENS with "משחק:" and names a
    live league table; "טבלה" is an app cue, so the family rules said web_app and the chat asked a SITE's questions first (personal data, sign-in).
    Decision of the review: the opening-word rule is ON ONLY inside the free-conversation flag; every other account and the flag off stay as main."""

    def test_r_inside_the_flag_the_brief_is_a_game_after_a_greeting_a_label_or_quotes_too(self):
        from omni_prod.intake.families import classify_family
        with in_the_flag():
            for prefix in ('', 'היי, ', 'בריף: ', 'שלום! הנה הבריף.\n', '"', '  \n'):
                self.assertEqual(classify_family(prefix + BRIEF), 'game', repr(prefix))
            self.assertEqual(classify_family('משחקי לוח: אפליקציה לניהול טבלה וניקוד'), 'web_app')

    def test_r_with_the_flag_off_and_for_any_other_account_the_classification_is_main_s(self):
        from omni_prod.intake.families import classify_family
        self.assertEqual(classify_family(BRIEF), 'web_app')             # the flag off: byte for byte as before (the open item of the review)
        for text in FOUR_REAL_APPS:
            self.assertEqual(classify_family(text), 'web_app', text)
        with T._env('owner'):                                            # the flag on, another account
            token = FC.enter('usr_someone_else')
            try:
                for text in FOUR_REAL_APPS + (BRIEF,):
                    self.assertEqual(classify_family(text), 'web_app', text)
            finally:
                FC.leave(token)

    def test_r_in_the_flag_the_brief_asks_none_of_a_sites_questions_and_reaches_the_summary_in_six_turns(self):
        for answers in ([WIN, WIN, WIN, 'שלוש רמות קושי: קל, בינוני וקשה'], [WIN, 'כן', 'לא', 'תבנה']):
            lines = [BRIEF, 'מודרני וצבעוני'] + answers
            turns, _sup, metas = play(lines, flag='owner', writer=W.FakeModel(W.natural), lead=True)
            asked = [x for m in metas for x in (m.get('asked') or ())]
            self.assertFalse({'personal_data', 'login', 'content_only', 'access_scope'} & set(asked), asked)
            at = next((i for i, t in enumerate(turns, 1) if t.gate == 'spec'), None)
            self.assertIsNotNone(at, [t.reply[-90:] for t in turns])
            self.assertLessEqual(at, 6, answers)
            self.assertIn('הערכה: הבנייה תוריד', turns[at - 1].reply)
            self.assertIn('עדיין לא נבנתה', turns[at - 1].reply)          # what the kit cannot keep is said, not asked

    def test_r_a_game_question_left_unanswered_is_closed_with_a_declared_default_and_said(self):
        turns, _sup, _metas = play([BRIEF, 'מודרני וצבעוני', WIN, 'כן', 'לא'], flag='owner', writer=W.FakeModel(W.natural), lead=True)
        summary = next(t for t in turns if t.gate == 'spec')
        self.assertIn('לא ענית על "כמה שלבים ואיך הקושי עולה"', summary.reply)
        self.assertIn('ייקבעו לפי התיאור שכתבתם', summary.reply)
        self.assertTrue(any(a['type'] == 'approve_spec' for a in summary.actions))     # the real approve action exists

    def test_r_the_family_decided_in_the_turn_is_kept_for_every_reader_outside_it(self):
        """Review of #783, B-1: the approval and build path reads the brief outside the turn's scope; it must still say game (never a site, silently)."""
        from omni_prod import investor_app as IA
        from omni_prod.intake import contract as C
        from omni_prod.intake.families import brief_family, read_output_type
        from omni_prod.product_architect import ProductArchitect
        from unittest import mock
        from omni_prod.intake import lanes
        with mock.patch.object(lanes, 'MODEL_LANES', ()):      # the rules decide: no model read the family (the reviewer's DeterministicInterpreter run)
            turns, _sup, _metas = play([BRIEF], flag='owner', writer=W.FakeModel(W.natural), lead=True)
        row = turns[0].brief_row
        self.assertNotIn('model', str(getattr(turns[0], 'interpretation', {}).get('interpreter', '')))
        with T._env(None, **OWNER_ENV):                       # no flag scope, as the HTTP approval and build path
            self.assertFalse(FC.scoped())
            self.assertEqual(brief_family(row.brief), 'game')
            prompt = d.build_prompt(row.brief)[0]
            self.assertEqual(read_output_type(prompt), 'game')
            self.assertEqual(C.build(row.brief).product_family, 'game')
            contract = ProductArchitect().compile(prompt, project_id='p', contract_version=1)
            self.assertEqual(getattr(contract, 'output_family', ''), 'game')
            IA._require_output_family(row, contract)           # no 409: the contract carries what the brief classifies to

    def test_r_a_typed_answer_to_the_game_question_is_that_answer(self):
        turns, _sup, _metas = play([BRIEF, 'מודרני וצבעוני', WIN], flag='owner', writer=W.FakeModel(W.natural), lead=True)
        rec = turns[-1].brief_row.brief.fields.get('game_play') or {}
        self.assertIn('מנצחים', str(rec.get('value')))                      # the customer's own typed answer is stored as the answer
        self.assertEqual(rec.get('source'), 'answer')
        for q, yes in (('game_play', WIN), ('game_levels', 'שלוש רמות קושי: קל, בינוני וקשה'), ('game_controls', "ג'ויסטיק בצד שמאל ושלושה כפתורים")):
            self.assertTrue(FC.reads_as_a_game_answer(q, yes), q)
        for q in ('game_play', 'game_levels', 'game_controls'):
            for no in ('כן', 'לא', 'תבנה כבר', 'מה זאת אומרת שלבים?'):
                self.assertFalse(FC.reads_as_a_game_answer(q, no), (q, no))

    def test_r_a_list_under_any_product_noun_is_the_customers_negation(self):
        from omni_prod.intake import lead
        for head in ('מה אין במשחק:', 'מה אין באתר, ובכוונה:', 'מה לא יהיה באפליקציה:', 'מה אין בחנות:'):
            found = lead.explicit_exclusions(head + '\n- אין תשלומים ואין רכישות בתוך המשחק\n- אין התחברות ואין חשבון משתמש')
            self.assertEqual(set(found), {'payments', 'signin', 'accounts'}, head)
        self.assertEqual(lead.explicit_exclusions('מה אין בעולם:\n- אין תשלומים'), {})


class B1_AGameThatAsksForAServerIsToldItIsNotBuilt(unittest.TestCase):
    def test_b1_a_shared_table_or_an_account_is_said_not_built_never_silent(self):
        for extra in ('יש טבלת שיאים אונליין משותפת לכל השחקנים, והניקוד נשמר בשרת',
                      'כל שחקן נרשם עם מייל, וההתקדמות שלו נשמרת בחשבון שלו כדי שימשיך ממכשיר אחר'):
            for flag in (None, 'owner'):
                turns, _sup, metas = play([T.GAME + ' ' + extra, '1 מודרני, 2 מנצחים בשלוש בעיטות מחמש, 3 שלושה שלבים'], flag=flag,
                                          writer=W.FakeModel(W.natural) if flag else None)
                last = turns[-1]
                self.assertEqual(last.gate, 'spec', (flag, extra, last.reply[-120:]))
                self.assertIn('עדיין לא נבנתה', last.reply)
                self.assertNotIn(QUESTION, last.reply)

    def test_b1_a_game_that_asks_for_no_saving_gets_no_such_line(self):
        turns, _sup, _metas = play([T.GAME, '1 מודרני, 2 מנצחים בשלוש בעיטות מחמש, 3 שלושה שלבים'], flag=None)
        self.assertEqual(turns[-1].gate, 'spec')
        self.assertNotIn('שמירה של עונה', turns[-1].reply)

    def test_b1_the_note_also_covers_what_is_asked_without_a_word_of_saving_and_never_what_was_excluded(self):
        from unittest import mock
        from omni_prod.conversation.supervisor import _game_storage_note
        for text in ('משחק כדורגל. טבלת שיאים עולמית אונליין', 'משחק עם כניסה עם פרופיל', 'משחק מרובה משתתפים אונליין'):
            with mock.patch.object(d, 'is_game', return_value=True), mock.patch.object(d, 'customer_text', return_value=text):
                self.assertTrue(_game_storage_note(object(), 'he'), text)
        with mock.patch.object(d, 'is_game', return_value=True), \
                mock.patch.object(d, 'customer_text', return_value='משחק פשוט. אין שחקנים מרובים באינטרנט ואין התחברות'):
            self.assertEqual(_game_storage_note(object(), 'he'), [])

    def test_b1_the_note_holds_no_platform_word_in_any_language(self):
        from omni_prod.conversation.supervisor import _GAME_STORAGE_NOTE
        for lang, text in _GAME_STORAGE_NOTE.items():
            for word in ('שרת', 'server', 'خادم', 'מסד', 'database'):
                self.assertNotIn(word, text.lower() if lang == 'en' else text, (lang, word))


class S2_UncertaintyIsNoExclusion(unittest.TestCase):
    def test_s2_only_an_explicit_negation_of_the_thing_itself_excludes_it(self):
        for text in ('אני לא בטוח אם צריך התחברות', 'עוד לא החלטתי לגבי התחברות', 'אין לי מושג לגבי תשלומים',
                     'הלקוחות לא צריכים התחברות, אבל אני כמנהל צריך להתחבר', 'maybe no sign-in, I am not sure'):
            self.assertEqual(FC.excluded_topics(text), set(), text)
        self.assertEqual(FC.excluded_topics('אין התחברות ואין חשבון'), {'login'})

    def test_s3_a_brief_that_excluded_a_thing_in_turn_one_and_a_question_about_it_in_a_later_turn(self):
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.turn(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה משחק כדורגל. אין התחברות ואין חשבון.', lang='he')
            t1 = sup.turn(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, message='שוער וכדור', lang='he')
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'הבנתי. האם צריך התחברות עם סיסמה?', None, [])
                turn.brief_row, turn.fc_model_words = t1.brief_row, True
                sup._fc_finish(W.PROJECT, turn, 'he', 'כן', None, None)
            finally:
                FC.leave(token)
        self.assertNotIn('סיסמה', turn.reply)


class P2_HarmlessWordsAreNotAPromise(unittest.TestCase):
    def test_p2_words_that_only_look_like_one_pass(self):
        for text in ('הבנתי, זה בנושא העסק שלכם. כתבו לי מה עוד.', 'עכשיו אני מתחיל להבין את הרעיון. כתבו לי מה עוד.',
                     'כשנסיים אציג לכם סיכום. כתבו לי מה עוד תרצו להוסיף.'):
            out = FC.check_words(W.env_json(text), lang='he', mode='reply', ask_id=None)
            self.assertIsNotNone(out.text, (text, out.problems))


class R2_ReviewRoundTwo(unittest.TestCase):
    """Review of #783 at 46582319: B-2 an approve with no summary is no loop, B-3 a correction replaces a declared default, S-1 a multiplayer request is said,
    S-2 the two guards of a typed game answer, and the words of a game brief."""

    def drive(self, lines, writer=None):
        return play(lines, flag='owner', writer=writer, lead=True)

    def test_b2_an_approve_before_any_summary_reaches_the_summary_in_four_turns_without_repeating_a_text(self):
        for lines in ([BRIEF, 'תבנה', 'תבנה', 'תבנה'], [BRIEF, 'קדימה תתחיל לבנות', 'קדימה תתחיל לבנות', 'תבנה'],
                      [BRIEF, 'מודרני וצבעוני', 'תבנה', 'תבנה']):
            turns, _sup, _metas = self.drive(lines)
            at = next((i for i, t in enumerate(turns, 1) if t.gate == 'spec'), None)
            self.assertIsNotNone(at, [t.reply[:60] for t in turns])
            self.assertLessEqual(at, 4, lines)
            replies = [t.reply for t in turns]
            self.assertEqual(len(replies), len(set(replies)), 'the same text twice')
            self.assertNotIn('יש משהו שביקשתם שאי אפשר לבנות כרגע', ' '.join(replies))      # a claim that names nothing is not said

    def test_b3_a_correction_after_a_declared_default_replaces_it_and_the_lie_is_gone(self):
        for fix in ('שלוש רמות קושי: קל, בינוני וקשה', 'תתקן: בשלבים יש שלוש רמות קושי', 'לגבי השלבים: קל, בינוני וקשה'):
            for writer in (None, W.FakeModel(W.natural)):
                turns, _sup, _metas = self.drive([BRIEF, 'תבנה', 'תבנה', 'תבנה', fix], writer=writer)
                last = turns[-1]
                rec = last.brief_row.brief.fields.get('game_levels') or {}
                self.assertEqual(rec.get('source'), 'answer', (fix, rec))
                self.assertNotIn('לא זיהיתי שינוי', last.reply)
                self.assertNotIn('לא ענית על "כמה שלבים', last.reply)
                self.assertEqual(last.gate, 'spec')

    def test_s1_a_multiplayer_request_is_said_not_built_and_an_exclusion_is_not_a_request(self):
        from unittest import mock
        from omni_prod.conversation.supervisor import _GAME_MULTI_NOTE, _game_storage_note
        for text in ('חובה משחק מרובה משתתפים אונליין נגד חברים בזמן אמת', 'משחק מרובה משתתפים', 'a real-time multiplayer game'):
            with mock.patch.object(d, 'is_game', return_value=True), mock.patch.object(d, 'customer_text', return_value=text):
                self.assertIn(_GAME_MULTI_NOTE['en' if text.startswith('a ') else 'he'], _game_storage_note(object(), 'en' if text.startswith('a ') else 'he'), text)
        with mock.patch.object(d, 'is_game', return_value=True), mock.patch.object(d, 'customer_text', return_value='משחק לשחקן אחד. אין שחקנים מרובים באינטרנט'):
            self.assertEqual(_game_storage_note(object(), 'he'), [])

    def test_s2_the_two_guards_of_a_typed_game_answer(self):
        self.assertFalse(FC.reads_as_a_game_answer('game_play', 'מנצחים כשיש יותר שערים, נכון?'))     # a question is no answer, whatever words it holds
        self.assertFalse(FC.reads_as_a_game_answer('game_play', 'מנצחים בשערים'))                      # fewer than three words is none
        self.assertTrue(FC.reads_as_a_game_answer('game_play', 'מנצח מי שמבקיע'))                     # three words with the word of the answer is one

    def test_n1_a_game_brief_is_told_about_the_game_not_the_site_and_the_default_quotes_nothing(self):
        turns, _sup, _metas = self.drive([BRIEF])
        self.assertNotIn('האתר פתוח לכל מי שנכנס אליו', turns[0].reply)
        self.assertIn('המשחק פתוח לכל מי שנכנס אליו', turns[0].reply)
        turns, _sup, _metas = self.drive([BRIEF, 'תבנה', 'תבנה', 'תבנה'])
        summary = next(t for t in turns if t.gate == 'spec')
        self.assertIn('לפי התיאור שכתבתם בהודעה הראשונה', summary.reply)
        self.assertNotIn('הליגה: 1"', summary.reply)          # no cut quote of the first message in the default sentence


class T_TryToGetStuck(unittest.TestCase):
    """The owner's brief through the real supervisor with fixed series of answers that do not help (review of #783, the stuck test): in every series the
    summary, its price and the approve button come within six turns, and no text is sent twice before the summary. The SITE brief is NOT in this
    test: its flow asks six or seven questions one at a time and a closed required question (the phone, the address) keeps the brief incomplete, so
    it reaches no summary on non-answers; that is recorded in STATUS as open (the model-led design)."""
    SERIES = {'yes': ['כן'] * 6, 'build': ['תבנה', 'קדימה תתחיל לבנות', 'תבנה', 'תבנה', 'תבנה'], 'dont_know': ['לא יודע'] * 5, 'dot': ['.'] * 5,
              'unrelated': ['איזה יום היום?', 'מה מזג האוויר?', 'כן', 'לא', 'כן'], 'mixed': ['כן', 'תבנה', 'לא יודע', '.', 'תשובה לא קשורה'],
              'asks_again': ['מה זאת אומרת?', 'מה זאת אומרת?', 'מה זאת אומרת?', 'כן', 'כן']}

    def test_t_every_series_ends_in_a_summary_with_a_price_and_a_button_within_six_turns(self):
        for name, series in self.SERIES.items():
            with self.subTest(series=name):
                turns, _sup, _metas = play([BRIEF] + series, flag='owner', writer=W.FakeModel(W.natural), lead=True)
                at = next((i for i, t in enumerate(turns, 1) if t.gate == 'spec'), None)
                self.assertIsNotNone(at, [t.reply[:50] for t in turns])
                self.assertLessEqual(at, 6)
                self.assertTrue(any(a['type'] == 'approve_spec' for a in turns[at - 1].actions))
                self.assertIn('הערכה: הבנייה תוריד', turns[at - 1].reply)
                before = [t.reply for t in turns[:at]]
                self.assertEqual(len(before), len(set(before)), 'a text was sent twice before the summary')


class P3_AnnouncedBuilding(unittest.TestCase):
    def test_p3_i_start_building_after_this_question_is_a_promise_of_this_turn(self):
        for text in ('הבנתי. אחרי השאלה הזאת אני מתחיל לבנות. כתבו לי מה עוד.', 'עוד רגע אני מתחיל לבנות את זה. כתבו לי מה עוד.'):
            out = FC.check_words(W.env_json(text), lang='he', mode='reply', ask_id=None)
            self.assertIsNone(out.text, text)


if __name__ == '__main__':
    unittest.main()
