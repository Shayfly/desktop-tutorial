"""The free-conversation agent (OMNI_INTAKE_CONVERSATION; the owner, 2026-12-16: "מאשר לך להתחיל את הסוכן של השיחה החופשית").

Every conversation test drives the REAL ConversationSupervisor.turn (real registries, feasibility, creator plan and its price at
gate 2); only the model is replaced (tests/intake_lead_cases.ScriptedModel: the deterministic reading reported as a model's, and a
scripted writer for the one extra call). No database, no network, no paid call.

  A  "אני רוצה אתר לעסק שלי": one greeting and ONE open question, then at most one question per reply, in order, no list
  B  a full brief (the owner's studio brief; a game brief with its win/lose, levels, controls, art style and sound): the summary and
     the exact price with 0 or 1 question, what the request states marked "מתוך הבקשה שלכם", no sentence that sound is not built
  C  "כניסה למנהל בלבד": no sign-in question, and no question (or blocker) is put twice
  R  a question is never asked twice: the second time it would come, the conversation is closed, loudly, and stays closed
  F  the flag: off or unset -> the existing intake byte for byte; `owner` with another account -> the same; an unknown value raises
  M  the writer's model call (one per customer turn): bounded before it is made, recorded whatever came of it, a cap per conversation
  K  what the platform builds: an offer stands on the code it names; "sound / music / 3D cannot be built" stays only when the
     feasibility gate found it
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import unittest
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod.intake import conversation_agent as agent  # noqa: E402
from omni_prod.intake import free_conversation as FC  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

OFEK = (H.FIXTURES / 'ofek_studio_brief_owner_2026-12-15.txt').read_text(encoding='utf-8')
ADMIN = OFEK.replace('בלי כניסה ובלי חשבון משתמש.', 'כניסה למנהל בלבד, הלקוחות לא מתחברים.')
GAME = ('אני רוצה משחק כדורגל בדפדפן: בועטים פנדלים לפינות מול שוער. מנצחים כשמבקיעים לפחות 3 מתוך 5 בעיטות, ומפסידים אם השוער מציל '
        '3 בעיטות. יש 3 שלבים והשוער מהיר יותר בכל שלב. שליטה: חצים לכוון ורווח לבעוט, ובנייד מגע על המסך. סגנון גרפי: קריקטורה '
        'צבעונית, אצטדיון בלילה עם קהל. סאונד ומוזיקה: צפצוף בעיטה, שאגת קהל ומוזיקת רקע עליזה. ניקוד בסוף.')
GAME_ENV = {'OMNI_OUTPUT_GAME': 'all', 'OMNI_GAME_FREE': 'owner'}
PROJECT = 'prj_fc'


def _env(flag='owner', **extra):
    """os.environ with the conversation flag set to `flag` (None unsets it), the lead flag unset, and `extra`."""
    values = {k: v for k, v in os.environ.items() if k not in (FC.FLAG, 'OMNI_INTAKE_LEAD', 'OMNI_INTAKE_AGENT')}
    if flag is not None:
        values[FC.FLAG] = flag
    values.update(extra)
    return mock.patch.dict(os.environ, values, clear=True)


def chat(lines, *, account=OWNER_ACCOUNT_ID, flag='owner', writer=None, **extra):
    """The customer's lines, one turn each, through the real supervisor. Returns (turns, supervisor, the stored assistant metas)."""
    with _env(flag, **extra):
        sup = R._Supervisor(H.ScriptedModel())
        sup.free_writer = writer
        turns = [sup.turn(project_id=PROJECT, account_id=account, message=m, lang='he') for m in lines]
    metas = [m.get('interpretation') or {} for m in sup.store.messages_for(PROJECT, limit=500) if m['role'] == 'assistant']
    return turns, sup, metas


def asked(metas):
    return [x for m in metas for x in (m.get('asked') or ())]


def has_list(reply: str) -> bool:
    return bool(re.search(r'(?m)^\s*\d+[.)]\s', reply))


def converse(text, *, flag='owner', typed=None, turns=6, approve=True, **extra):
    with _env(flag, OMNI_INTAKE_AGENT='1', **extra):
        run = R.converse([text], H.ScriptedModel(), project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, typed=typed or {}, max_turns=turns,
                         approve=approve)
    run['metas'] = [m.get('interpretation') or {} for m in run['supervisor'].store.messages_for(PROJECT, limit=500) if m['role'] == 'assistant']
    return run


class A_TheOpening(unittest.TestCase):
    LINES = ['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא', 'תחליטו אתם']

    def test_a_one_greeting_and_one_open_question_then_one_question_a_turn(self):
        turns, _sup, metas = chat(self.LINES)
        first = turns[0].reply
        self.assertTrue(first.startswith(FC.GREETING['he']), first)
        self.assertEqual(FC.question_count(first), 1, first)
        self.assertEqual(metas[0]['asked'], [agent.SUBJECT_ID])
        self.assertIn(FC.OPEN_QUESTION['he'], first)
        for t in turns:
            self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)
            self.assertFalse(has_list(t.reply), t.reply)                 # no questionnaire dump
            self.assertEqual(t.questions, [])                            # and no card
        for m in metas:
            self.assertLessEqual(len(m.get('asked') or ()), 1, m)
        ids = asked(metas)
        self.assertEqual(len(ids), len(set(ids)), ids)                   # in order, and none twice
        self.assertGreaterEqual(len(ids), 3, ids)                        # it did go on asking, one at a time

    def test_a_the_existing_intake_dumps_the_list_on_the_same_lines(self):
        """The red 'before' of the same lines: with the flag off the second reply is the numbered questionnaire."""
        turns, _sup, _metas = chat(self.LINES, flag=None, OMNI_INTAKE_AGENT='1')
        self.assertTrue(any(has_list(t.reply) for t in turns), [t.reply for t in turns])
        self.assertFalse(turns[0].reply.startswith(FC.GREETING['he']))

    def test_a_two_questions_in_one_reply_are_recorded_as_one_the_first_in_the_catalogs_order(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import Turn
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'איזה סגנון מתאים? מי הקהל?', None, [d.BY_ID['style'], d.BY_ID['personal_data']])
                turn.asked_in_words = [d.BY_ID['audience'].id]
                sup._fc_finish(PROJECT, turn, 'he', 'x', None)
            finally:
                FC.leave(token)
        recorded = [q.id for q in turn.questions] + turn.asked_in_words
        order = [q.id for q in d.QUESTIONS]
        first = min(('style', 'personal_data', 'audience'), key=order.index)
        self.assertEqual(recorded, [first], recorded)                      # the first in the catalog's own order, and only it
        self.assertEqual(FC.question_count(turn.reply), 1, turn.reply)

    def test_a_the_missing_facts_come_one_at_a_time_never_as_a_numbered_list(self):
        for lines in (['מספרה בחיפה'], ['אתר למספרה בחיפה'], ['אני רוצה אתר', 'מספרה בחיפה']):
            turns, _sup, metas = chat(lines, OMNI_INTAKE_AGENT='1')
            for t in turns:
                self.assertFalse(has_list(t.reply), t.reply)
                self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)
            off, _s, _m = chat(lines, flag=None, OMNI_INTAKE_AGENT='1')
            self.assertTrue(any(has_list(t.reply) for t in off), lines)             # the red 'before': the existing intake lists them

    def test_a_every_reply_ends_with_a_next_step(self):
        turns, _sup, _metas = chat(self.LINES)
        for t in turns:
            self.assertTrue(FC.ends_with_a_step(t.reply, asks=FC.question_count(t.reply) > 0, has_button=bool(t.actions)), t.reply)

    def test_a_a_reply_without_a_question_or_a_button_gets_one_clear_step(self):
        self.assertFalse(FC.ends_with_a_step('הבנתי.', asks=False, has_button=False))
        self.assertTrue(FC.ends_with_a_step('הבנתי. כתבו לי מה לשנות.', asks=False, has_button=False))
        self.assertTrue(FC.ends_with_a_step('הבנתי.', asks=False, has_button=True))


class B_AFullBrief(unittest.TestCase):
    def test_b_the_studio_brief_reaches_the_summary_and_the_price_with_no_question(self):
        run = converse(OFEK)
        first = run['turns'][0]
        self.assertEqual(len(run['turns']), 1)
        self.assertEqual(first.gate, 'spec')
        self.assertEqual(asked(run['metas']), [])
        self.assertIn('מתוך הבקשה שלכם', first.reply)
        self.assertNotIn(FC.GREETING['he'], first.reply)                 # a brief that says it all is not greeted with a question
        self.assertIsNotNone(run['approved'])
        self.assertIn('המחיר המדויק', run['approved'].reply)

    def test_b_a_game_brief_gets_one_question_at_most_the_summary_and_the_price(self):
        run = converse(GAME, typed={'image_subject': 'שוער וכדור באצטדיון בלילה'}, **GAME_ENV)
        ids = asked(run['metas'])
        self.assertLessEqual(len(ids), 1, ids)
        self.assertEqual(len(ids), len(set(ids)))
        spec = run['turns'][-1]
        self.assertEqual(spec.gate, 'spec', [t.reply[:80] for t in run['turns']])
        for item, quote in (('מה השחקן עושה', 'מנצחים כשמבקיעים לפחות 3 מתוך 5 בעיטות'), ('השלבים והקושי', 'יש 3 שלבים'),
                            ('השליטה', 'חצים לכוון ורווח לבעוט'), ('הסגנון הגרפי', 'קריקטורה צבעונית'),
                            ('הסאונד והמוזיקה', 'מוזיקת רקע עליזה')):
            self.assertIn(f'מתוך הבקשה שלכם: {item}', spec.reply)
            self.assertIn(quote, spec.reply)
        self.assertIsNotNone(run['approved'])
        self.assertIn('המחיר המדויק', run['approved'].reply)
        for t in run['turns'] + [run['approved']]:
            self.assertEqual(FC.false_claims(t.reply), [], t.reply)      # sound and music are built: nothing says they are not

    def test_b_the_game_lines_are_only_the_customers_own_words(self):
        from omni_prod import discovery as d
        brief = d.start('אני רוצה משחק. בלי שום פרט נוסף.', d.GUIDED)
        self.assertEqual(FC.game_statements(brief), {})                  # nothing stated, nothing marked
        brief = d.start('משחק כדורגל. סאונד ומוזיקה: מוזיקת רקע עליזה.', d.GUIDED)
        self.assertEqual(list(FC.game_statements(brief)), ['sound'])
        self.assertIn('מוזיקת רקע עליזה', FC.game_statements(brief)['sound'])

    def test_b_other_accounts_get_no_marked_lines(self):
        with _env('owner', OMNI_INTAKE_AGENT='1', **GAME_ENV):
            sup = R._Supervisor(H.ScriptedModel())
            sup.turn(project_id=PROJECT, account_id='usr_not_the_owner', message=GAME, lang='he')
            t = sup.turn(project_id=PROJECT, account_id='usr_not_the_owner', message='שוער וכדור באצטדיון', lang='he')
        self.assertNotIn('מתוך הבקשה שלכם', t.reply)


class C_AdminOnlyLogin(unittest.TestCase):
    def test_c_no_login_question_and_nothing_is_put_twice(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _sup, metas = chat([ADMIN, 'תחליטו אתם על השאר', 'ועכשיו?', 'ועכשיו?', 'ועכשיו?'], OMNI_INTAKE_AGENT='1')
        ids = asked(metas)
        self.assertNotIn('login', ids)
        self.assertNotIn('access_scope', ids)
        self.assertEqual(len(ids), len(set(ids)), ids)
        blocked = [tuple(m.get('blocked') or ()) for m in metas]
        self.assertEqual(blocked[0], ('sign-in (simple)',), blocked)
        self.assertTrue(any('FC_REPEAT_CLOSED' in line for line in logs.output))   # said a third time with nothing changed: closed, loudly
        self.assertTrue(any(t.reply == FC.closed_words('he', blocker=True) for t in turns), [t.reply[:50] for t in turns])
        self.assertLessEqual(sum(1 for t in turns if 'אינן זמינות' in t.reply), 2)  # its full words are said twice at most, never a third time


class R_NeverTwice(unittest.TestCase):
    def test_r_a_question_that_would_come_back_closes_the_conversation_loudly(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _sup, metas = chat(['אתר', 'אתר', 'אתר'])
        self.assertEqual(metas[0]['asked'], [agent.SUBJECT_ID])
        second = turns[1]
        self.assertEqual(second.reply, FC.closed_words('he'))
        self.assertEqual(metas[1].get('fc'), {'closed': agent.SUBJECT_ID})
        self.assertEqual(second.asked_in_words, [agent.SUBJECT_ID])      # still the question last asked: the next typed words are read against it
        self.assertTrue(any('FC_REPEAT_CLOSED' in line and 'question=subject' in line for line in logs.output), logs.output)
        self.assertEqual(turns[2].reply, FC.closed_words('he'))                    # and it stays closed
        shown = [m for m in metas if agent.SUBJECT_ID in (m.get('asked') or ()) and not m.get('fc')]
        self.assertEqual(len(shown), 1)                                              # said once; the rest are closings

    def test_r_a_closing_does_not_end_the_chat_the_customers_next_words_are_read(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
            turns, _sup, metas = chat(['אתר', 'אתר', 'מספרה בחיפה'])
        self.assertEqual(turns[1].reply, FC.closed_words('he'))
        self.assertNotEqual(turns[2].reply, FC.closed_words('he'))       # "מספרה בחיפה" answers the open question: the chat goes on
        self.assertEqual(asked(metas).count(agent.SUBJECT_ID), 2)        # (the closing recorded it as the one last asked)
        self.assertEqual(FC.question_count(turns[2].reply), 1, turns[2].reply)     # and it is one question, never the list of facts

    def test_r_an_access_question_is_not_asked_again_after_its_declared_default(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            _turns, _sup, metas = chat(['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'מה זאת אומרת?', 'כן', 'לא', 'תחליטו אתם', 'לא יודע'],
                                       OMNI_INTAKE_AGENT='1')
        ids = asked(metas)
        self.assertLessEqual(ids.count('access_scope'), 1, ids)
        self.assertFalse(any('FC_REPEAT_CLOSED' in line and 'access_scope' in line for line in logs.output), logs.output)

    def test_r_a_declared_default_settles_the_question_only_inside_the_flags_turn(self):
        from omni_prod import discovery as d
        from omni_prod.intake import lead
        brief = d.start('אתר לעסק שלי', d.GUIDED)
        brief.fields['access_scope'] = {'value': lead.ACCESS_DEFAULT, 'source': 'default', 'question_id': 'access_scope',
                                        'confidence': 'declared_default', 'explicit': lead.ACCESS_DEFAULT_EN}
        q = d.BY_ID['access_scope']
        self.assertTrue(d.needs_customer(q, brief))                            # the existing intake: still asked (the reviewer's BL-1 loop)
        with _env('owner'):
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                self.assertFalse(d.needs_customer(q, brief))
            finally:
                FC.leave(token)

    def test_r_a_request_to_explain_is_explained_not_closed(self):
        with self.assertNoLogs('omni_prod.conversation.supervisor', 'ERROR'):
            turns, _sup, _metas = chat(['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'מה זאת אומרת?'])
        self.assertNotEqual(turns[2].reply, FC.closed_words('he'))

    def _finish(self, turn, stored, brief=None):
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            for meta in stored:
                sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='x', interpretation=meta)
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                if brief is not None:
                    turn.brief_row = type('Row', (), {'brief': brief, 'revision': 1})()
                sup._fc_finish(PROJECT, turn, 'he', 'x', None)
            finally:
                FC.leave(token)

    def test_r_a_clarification_is_explained_once_and_a_second_time_closes(self):
        from omni_prod.conversation.supervisor import Turn
        turn = Turn('requirements', 'he', 'האם זה אתר תוכן בלבד?')
        turn.asked_in_words, turn.explained = ['content_only'], True
        with self.assertNoLogs('omni_prod.conversation.supervisor', 'ERROR'):
            self._finish(turn, [{'asked': ['content_only']}])
        self.assertNotEqual(turn.reply, FC.closed_words('he'))                 # asked once, explained: not closed
        self.assertEqual(turn.asked_in_words, ['content_only'])
        turn = Turn('requirements', 'he', 'האם זה אתר תוכן בלבד?')
        turn.asked_in_words, turn.explained = ['content_only'], True
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
            self._finish(turn, [{'asked': ['content_only']}, {'asked': ['content_only']}])
        self.assertEqual(turn.reply, FC.closed_words('he'))                    # asked twice already: closed even with an explanation

    def test_r_a_question_the_brief_closed_is_never_asked_again(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import Turn
        from omni_prod.intake import lead
        brief = d.start('אתר לעסק שלי', d.GUIDED)
        brief.assets[lead.KEY] = {'closed': {'personal_data': 1}}
        turn = Turn('requirements', 'he', 'האם יישמרו פרטים אישיים?')
        turn.asked_in_words = ['personal_data']
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            self._finish(turn, [], brief)                                      # never shown before: the brief's own closing decides
        self.assertEqual(turn.reply, FC.closed_words('he'))
        self.assertTrue(any('personal_data' in line for line in logs.output))

    def test_r_a_question_answered_and_reopened_by_a_change_is_not_a_loop(self):
        from omni_prod.conversation.supervisor import Turn
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='a', interpretation={'asked': ['personal_data']})
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='b', interpretation={'asked': ['content_only']})
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'האם יישמרו פרטים אישיים?')
                turn.asked_in_words = ['personal_data']              # asked, answered, and re-opened by a changed answer
                from omni_prod import discovery as d
                brief = d.start('אתר לעסק שלי', d.GUIDED)
                brief.fields['content_only'] = {'value': 'no', 'source': 'message'}
                turn.brief_row = type('Row', (), {'brief': brief, 'revision': 2})()      # the customer's words changed what they stated
                sup._fc_finish(PROJECT, turn, 'he', 'בעצם אנשים יירשמו', 1, {})
                self.assertEqual(turn.asked_in_words, ['personal_data'])
                listing = Turn('missing', 'he', 'חסר לי: האם יישמרו פרטים אישיים?')
                listing.asked_in_words = ['content_only']            # the "what is missing?" list repeats nothing
                sup._fc_finish(PROJECT, listing, 'he', 'מה חסר?', None)
                self.assertEqual(listing.asked_in_words, ['content_only'])
            finally:
                FC.leave(token)

    def test_r_the_closing_leads_to_the_specification(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
            turns, _sup, _metas = chat(['אתר', 'אתר'])
        self.assertIn('פתחו את המפרט', turns[1].reply)
        self.assertTrue(any(a['type'] == 'edit_requirements' for a in turns[1].actions), turns[1].actions)

    def test_r_a_question_the_brief_holds_open_is_closed_once_it_was_asked(self):
        """The brief's own questions: asked once, the second time closes with the declared default (who sees the list) or none."""
        from omni_prod import discovery as d
        from omni_prod.intake import lead
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                brief = d.start('אתר לעסק שלי', d.GUIDED)
                res = type('Res', (), {'asked': [d.BY_ID['access_scope'], d.BY_ID['audience']]})()
                with mock.patch.object(type(sup), '_times_asked', lambda self, p, q: 1 if q == 'access_scope' else 0):
                    with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
                        changed = sup._lead_bound('prj_x', brief, res)
            finally:
                FC.leave(token)
        self.assertTrue(changed)
        self.assertEqual(brief.fields['access_scope']['value'], lead.ACCESS_DEFAULT)
        self.assertEqual(brief.assets[lead.KEY]['closed'], {'access_scope': FC.SHOW_LIMIT})
        self.assertTrue(any('FC_QUESTION_CLOSED' in line for line in logs.output))
        from omni_prod.conversation.supervisor import _lead_lines
        with _env('owner'):
            self.assertTrue(any('נשאלה פעם אחת ולא נענתה' in line for line in _lead_lines(brief, 'he')))

    def test_r_one_question_per_reply_is_cut_to_the_last(self):
        text = 'האם תרצו טופס? ספרו לי עוד. איזה צבע מתאים? כתבו לי.'
        self.assertEqual(FC.question_count(text), 2)
        cut = FC.keep_one_question(text)
        self.assertEqual(FC.question_count(cut), 1)
        self.assertIn('איזה צבע מתאים?', cut)
        self.assertIn('ספרו לי עוד.', cut)                                     # every sentence that is not a question stays
        self.assertEqual(FC.keep_one_question(text, prefer='האם תרצו טופס?').count('?'), 1)
        for whole, kept in (('1. מה הטלפון? (יופיע בעמוד)\n2. מה הכתובת? (כדי להגיע)', '2. מה הכתובת? (כדי להגיע)'),
                            ('חסר לי: האם זה אתר תוכן?; האם יישמרו פרטים?', 'האם יישמרו פרטים?'),
                            ('שמח לעזור.\nאיזה סוג עסק זה? ומה הכתובת שלכם?', 'שמח לעזור.\nומה הכתובת שלכם?'),
                            ('מה הכתובת? (כי כדי להגיע.) מה הטלפון? (כדי להתקשר.) תודה.', 'מה הטלפון? (כדי להתקשר.) תודה.')):
            self.assertEqual(FC.keep_one_question(whole), kept)           # whatever the line breaks and semicolons: one question, no orphan words
            self.assertEqual(FC.question_count(FC.keep_one_question(whole)), 1)
        self.assertIsNotNone(FC.model_question_id('איזה צבע אתם אוהבים?'))
        self.assertEqual(FC.model_question_id('איזה צבע אתם אוהבים?'), FC.model_question_id('איזה  צבע אתם אוהבים??'))
        self.assertIsNone(FC.model_question_id('שמח לעזור.'))
        self.assertIn('האם תרצו טופס?', FC.keep_one_question(text, prefer='האם תרצו טופס?'))


class S_Round2(unittest.TestCase):
    """The second review of #775 (head f395e036): BL-2, BL-1 in general, SF-2, SF-B, the claims, the next step."""

    def _finish(self, turn, stored, *, message='x', brief_revision=None, before=None, stated=None, stated_before=None):
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            for meta in stored:
                sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='x', interpretation=meta)
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                if brief_revision is not None:
                    from omni_prod import discovery as d
                    brief = d.start('אתר לעסק שלי', d.GUIDED)
                    for k, v in (stated or {}).items():
                        brief.fields[k] = {'value': v, 'source': 'message'}
                    turn.brief_row = type('Row', (), {'brief': brief, 'revision': brief_revision})()
                sup._fc_finish(PROJECT, turn, 'he', message, before, stated_before)
            finally:
                FC.leave(token)
        return turn

    def test_bl2_a_model_reply_with_two_questions_is_one_question_on_the_real_route(self):
        import dataclasses

        class Asking(H.ScriptedModel):
            def interpret(self, message, brief=None):
                out = super().interpret(message, brief)
                return dataclasses.replace(out, reply='שמח לעזור.\nאיזה סוג עסק זה? ומה הכתובת שלכם?')
        with _env('owner', OMNI_INTAKE_AGENT='1', OMNI_INTAKE_MODEL='1'):
            sup = R._Supervisor(Asking())
            turns = [sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he')
                     for m in ('אני רוצה אתר לעסק שלי', 'מספרה בחיפה')]
        metas = [m.get('interpretation') or {} for m in sup.store.messages_for(PROJECT, limit=50) if m['role'] == 'assistant']
        for t in turns:
            self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)
        self.assertTrue(metas[1].get('asked'), metas[1])               # whatever it asked is recorded, so the bound can see it

    def test_bl2_a_question_in_the_models_own_words_is_recorded_and_never_asked_twice(self):
        from omni_prod.conversation.supervisor import Turn
        mid = FC.model_question_id('איזה צבע אתם אוהבים?')
        turn = Turn('requirements', 'he', 'שמח לעזור.\nאיזה צבע אתם אוהבים?')
        turn.fc_model_words = True
        self._finish(turn, [])
        self.assertEqual(turn.asked_in_words, [mid])
        turn = Turn('requirements', 'he', 'שמח לעזור.\nאיזה צבע אתם אוהבים?')
        turn.fc_model_words = True
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            self._finish(turn, [{'asked': ['style']}, {'asked': [mid]}])
        self.assertEqual(turn.reply, FC.closed_words('he'))
        self.assertTrue(any('FC_REPEAT_CLOSED' in line for line in logs.output))

    def test_bl1_any_earlier_ask_is_a_repeat_not_only_the_previous_reply(self):
        from omni_prod.conversation.supervisor import Turn
        stored = [{'asked': ['business_name']}, {'asked': []}, {'asked': ['style']}, {'asked': []}]
        turn = Turn('requirements', 'he', 'איך קוראים לעסק?')
        turn.asked_in_words = ['business_name']
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
            self._finish(turn, stored, brief_revision=3, before=3, stated_before={})    # nothing the customer stated changed: closed, though not consecutive
        self.assertEqual(turn.reply, FC.closed_words('he'))
        turn = Turn('requirements', 'he', 'האם זה אתר תוכן בלבד?')
        turn.asked_in_words = ['content_only']
        with self.assertNoLogs('omni_prod.conversation.supervisor', 'ERROR'):
            self._finish(turn, [{'asked': ['content_only']}], brief_revision=4, before=3, stated={'personal_data': 'yes'}, stated_before={})
        self.assertNotEqual(turn.reply, FC.closed_words('he'))      # a field the question depends on changed: a new ask

    def test_sfc_an_unrelated_answer_does_not_exempt_a_repeat(self):
        from omni_prod.conversation.supervisor import Turn
        turn = Turn('requirements', 'he', 'האם יישמרו פרטים אישיים?')
        turn.asked_in_words = ['personal_data']
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
            self._finish(turn, [{'asked': ['personal_data']}, {'asked': ['style']}], brief_revision=4, before=3,
                         stated={'style': 'modern'}, stated_before={})        # the customer answered only the style
        self.assertEqual(turn.reply, FC.closed_words('he'))
        self.assertEqual(FC.related_fields('style'), frozenset({'style'}))
        self.assertIn('content_only', FC.related_fields('personal_data'))

    def test_sfd_the_what_is_missing_list_repeats_nothing(self):
        from omni_prod.conversation.supervisor import Turn
        turn = Turn('missing', 'he', 'חסר לי: האם יישמרו פרטים אישיים?')
        turn.asked_in_words = ['personal_data']
        with self.assertNoLogs('omni_prod.conversation.supervisor', 'ERROR'):
            self._finish(turn, [{'asked': ['personal_data']}], brief_revision=3, before=3, stated_before={})
        self.assertNotEqual(turn.reply, FC.closed_words('he'))

    def test_bl3_the_summary_never_says_a_default_for_a_question_answered_since(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import _lead_lines
        from omni_prod.intake import agent as intake_agent, lead
        brief = d.start('אתר לעסק שלי', d.GUIDED)
        brief.assets[lead.KEY] = {'closed': {'personal_data': FC.SHOW_LIMIT}, 'closed_names': {'personal_data': {'he': 'פרטים אישיים', 'en': 'personal details'}}}
        brief = intake_agent.answer_question(brief, 'personal_data', 'yes')
        with _env('owner'):
            lines = _lead_lines(brief, 'he')
        self.assertFalse(any('לא יישמרו פרטים אישיים' in x or 'נסגרה בלי תשובה' in x for x in lines), lines)

    def test_bl2b_a_same_line_lead_in_and_question(self):
        for text in ('שמח לעזור. איזה צבע אתם אוהבים?', 'Great. What colour do you like?', 'מעולה! מה שם העסק?'):
            self.assertIsNotNone(FC.model_question_id(text), text)
            self.assertEqual(FC.keep_one_question(text), text)
        cut = FC.keep_one_question('שמח לעזור. איזה סוג עסק זה? ומה הכתובת שלכם? ספרו לי.')
        self.assertEqual(cut, 'שמח לעזור. ומה הכתובת שלכם? ספרו לי.')        # the first question goes whole; the two are never merged
        self.assertEqual(FC.question_count(cut), 1)

    def test_sf2_one_reply_closes_one_question_never_two(self):
        from omni_prod import discovery as d
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                brief = d.start('אתר לעסק שלי', d.GUIDED)
                res = type('Res', (), {'asked': [d.BY_ID['personal_data'], d.BY_ID['content_only']]})()
                with mock.patch.object(type(sup), '_times_asked', lambda self, p, q: 1), mock.patch('logging.Logger.error'):
                    sup._lead_bound('prj_x', brief, res, 'לא')
            finally:
                FC.leave(token)
        from omni_prod.intake import lead
        self.assertEqual(len(brief.assets[lead.KEY]['closed']), 1, brief.assets[lead.KEY]['closed'])

    def test_sf2_an_explain_request_is_explained_then_the_same_question_is_asked(self):
        brief = 'אתר למספרה "שיער ופלא" בחיפה. טלפון 04-111-2222, הנביאים 5, שעות א-ה 9:00-18:00'
        with self.assertNoLogs('omni_prod.conversation.supervisor', 'ERROR'):
            turns, _sup, metas = chat([brief, 'מה זאת אומרת?'])
        self.assertEqual(metas[0]['asked'], ['personal_data'])
        self.assertEqual(metas[1]['asked'], ['personal_data'], metas[1])                 # explained, and the same question once more
        self.assertEqual(metas[1].get('fc'), {'explained': 'personal_data'})
        self.assertIn('פרטים אישיים מחייבים לחשוב מי רשאי לראות אותם', turns[1].reply)    # the question's own reason
        self.assertEqual(FC.question_count(turns[1].reply), 1)

    def _model_turn(self, reply, **kw):
        from omni_prod.conversation.supervisor import Turn
        turn = Turn('requirements', 'he', reply)
        turn.fc_model_words = kw.pop('model', True)
        for k, v in kw.items():
            setattr(turn, k, v)
        return turn

    def test_bl4_a_summary_never_records_its_line_as_a_model_question_and_keeps_its_buttons(self):
        for _ in range(2):          # shown twice: the second time must not close it
            turn = self._model_turn('זה מה שהבנתי. מה מספר הטלפון? כתבו אותו. לחצו על "כן, זה נכון".', gate='spec')
            turn.actions = [{'type': 'approve_spec', 'brief_fingerprint': 'x'}]
            self._finish(turn, [{'asked': [FC.model_question_id('מה מספר הטלפון?')]}])
            self.assertEqual([a['type'] for a in turn.actions], ['approve_spec'])
            self.assertNotEqual(turn.reply, FC.closed_words('he'))
            self.assertEqual(getattr(turn, 'asked_in_words', []) or [], [])

    def test_bl4_the_platforms_own_fixed_texts_are_not_model_questions(self):
        no_change = 'לא זיהיתי שינוי מההודעה הקודמת. כתבו מה תרצו לשנות או להוסיף, או שאלו "מה חסר?".'
        mid = FC.model_question_id(no_change)
        for _ in range(2):
            turn = self._model_turn(no_change, model=False)
            self._finish(turn, [{'asked': [mid] if mid else []}])
            self.assertNotEqual(turn.reply, FC.closed_words('he'))
            self.assertEqual(getattr(turn, 'asked_in_words', []) or [], [])
        turn = self._model_turn('שמח לעזור.', model=True)
        self._finish(turn, [])
        self.assertEqual(getattr(turn, 'asked_in_words', []) or [], [])

    def test_bl4_a_model_question_is_still_recorded_and_a_repeat_closes(self):
        mid = FC.model_question_id('איזה צבע אתם אוהבים?')
        turn = self._model_turn('שמח לעזור. איזה צבע אתם אוהבים?')
        self._finish(turn, [])
        self.assertEqual(turn.asked_in_words, [mid])
        turn = self._model_turn('שמח לעזור. איזה צבע אתם אוהבים?')
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
            self._finish(turn, [{'asked': [mid]}])
        self.assertEqual(turn.reply, FC.closed_words('he'))

    def test_bl4_a_blocker_that_offers_the_buttons_is_never_closed(self):
        turn = self._model_turn('הכול ברור.', model=False, blocked=['sign-in (simple)'], gate='spec')
        turn.actions = [{'type': 'approve_spec', 'brief_fingerprint': 'x'}]
        self._finish(turn, [{'blocked': ['sign-in (simple)']}, {'blocked': ['sign-in (simple)']}], brief_revision=2, before=2, stated_before={})
        self.assertEqual([a['type'] for a in turn.actions], ['approve_spec'])

    def test_sfe_answered_since_covers_the_customers_words_too(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import _lead_lines
        from omni_prod.intake import lead
        brief = d.start('אתר לעסק שלי', d.GUIDED)
        brief.assets[lead.KEY] = {'closed': {'personal_data': FC.SHOW_LIMIT}, 'closed_names': {'personal_data': {'he': 'פרטים אישיים', 'en': 'x'}}}
        brief.fields['personal_data'] = {'value': 'yes', 'source': 'message', 'question_id': 'personal_data'}
        with _env('owner'):
            self.assertEqual([x for x in _lead_lines(brief, 'he') if 'פרטים אישיים' in x], [])

    def test_sfe_a_third_explain_request_is_not_explained_again(self):
        from omni_prod.conversation.supervisor import Turn
        from omni_prod import discovery as d
        turn = Turn('requirements', 'he', 'איזה סגנון מתאים לכם?')
        turn.asked_in_words = ['style']
        self._finish(turn, [{'asked': ['personal_data']}, {'asked': ['personal_data']}], message='מה זאת אומרת?')
        self.assertNotIn(d.BY_ID['personal_data'].why('he'), turn.reply)          # asked twice already: no third explanation

    def test_sfe_the_reask_after_an_explain_request_happens_once(self):
        from omni_prod.conversation.supervisor import Turn
        from omni_prod import discovery as d
        for stored, explained in (([{'asked': ['personal_data']}], True), ([{'asked': ['personal_data']}, {'asked': ['personal_data']}], False)):
            turn = Turn('requirements', 'he', 'מה הכתובת המלאה של העסק?')
            self._finish(turn, stored, message='מה זאת אומרת?')
            self.assertEqual(d.BY_ID['personal_data'].why('he') in turn.reply, explained, stored)

    def test_sf2_when_the_layer_moves_on_the_question_just_asked_is_explained_first(self):
        from omni_prod.conversation.supervisor import Turn
        from omni_prod import discovery as d
        turn = Turn('requirements', 'he', 'איזה סגנון מתאים לכם?')
        turn.asked_in_words = ['style']
        self._finish(turn, [{'asked': ['personal_data']}], message='מה זאת אומרת?')
        self.assertTrue(turn.reply.startswith(d.BY_ID['personal_data'].why('he')), turn.reply)
        self.assertIn('איזה סגנון מתאים לכם?', turn.reply)

    def test_sfe_a_question_mark_inside_a_parenthesis_does_not_make_a_unit_a_question(self):
        text = 'שלום (מה?) להתראות. מה הכתובת?'
        self.assertEqual(FC.keep_one_question(text), text)

    def test_the_claims_third_round(self):
        for claim in ('לצערי, מוזיקה לא תהיה במשחק.', 'מוזיקה, לצערי, לא נכללת.', 'Music: not supported.', 'We can only build 2D games, not 3D.'):
            self.assertEqual(FC.false_claims(claim), [claim], claim)
        self.assertEqual(FC.false_claims('לא יהיה קשה להוסיף סאונד.'), [])

    def test_sf2_a_request_to_explain_does_not_close_a_question_in_the_bound(self):
        from omni_prod import discovery as d
        from omni_prod.intake import lead
        for message, closes in (('מה זאת אומרת?', False), ('למה אתם שואלים את זה?', False), ('לא יודע', True), ('תחליטו אתם', True)):
            with _env('owner', OMNI_INTAKE_AGENT='1'):
                sup = R._Supervisor(H.ScriptedModel())
                token = FC.enter(OWNER_ACCOUNT_ID)
                try:
                    brief = d.start('אתר לעסק שלי', d.GUIDED)
                    res = type('Res', (), {'asked': [d.BY_ID['content_only']]})()
                    with mock.patch.object(type(sup), '_times_asked', lambda self, p, q: 1), \
                            mock.patch('logging.Logger.error'):
                        changed = sup._lead_bound('prj_x', brief, res, message)
                finally:
                    FC.leave(token)
            self.assertEqual(changed, closes, message)
        self.assertTrue(FC.asks_to_explain('מה זאת אומרת?'))
        self.assertFalse(FC.asks_to_explain('לא יודע'))

    def test_sfb_the_summary_says_what_is_built_for_a_closed_question(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import _lead_lines
        from omni_prod.intake import lead
        brief = d.start('אתר לעסק שלי', d.GUIDED)
        brief.assets[lead.KEY] = {'closed': {'personal_data': FC.SHOW_LIMIT}, 'closed_names': {'personal_data': {'he': 'פרטים אישיים', 'en': 'personal details'}}}
        with _env('owner'):
            lines = _lead_lines(brief, 'he')
        self.assertTrue(any('נשאלה פעם אחת ולא נענתה' in x for x in lines), lines)
        self.assertTrue(any('לא יישמרו פרטים אישיים' in x for x in lines), lines)       # the default that will be built, said

    def test_the_claims_second_round(self):
        for claim in ('אין סאונד במשחקים שלנו.', 'המערכת לא מייצרת מוזיקה.', '3D is out of scope.', "Music won't be included."):
            self.assertEqual(FC.false_claims(claim), [claim], claim)
        for fine in ('לצערי לא הבנתי, אבל המשחק יכלול סאונד.', 'אין לי תמונה, והמשחק כולל מוזיקה.'):
            self.assertEqual(FC.false_claims(fine), [], fine)       # a limit word in one clause and a topic in another say nothing

    def test_the_next_step_is_the_last_sentence(self):
        self.assertFalse(FC.ends_with_a_step('פתחו את הדלת. הבנתי את הרעיון.', asks=False, has_button=False))
        self.assertTrue(FC.ends_with_a_step('הבנתי את הרעיון. פתחו את המפרט.', asks=False, has_button=False))


class F_TheFlag(unittest.TestCase):
    CASES = (['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא'], [OFEK], [ADMIN, 'תחליטו אתם על השאר'])

    @staticmethod
    def _digest(lines, *, flag, account):
        with _env(flag, OMNI_INTAKE_AGENT='1'):
            return H.snapshot(list(lines), H.ScriptedModel(), account_id=account, max_turns=len(lines) + 1)['digest']

    def test_f_off_unset_and_another_account_get_the_existing_intake_byte_for_byte(self):
        for lines in self.CASES:
            same = self._digest(lines, flag=None, account=OWNER_ACCOUNT_ID)
            self.assertEqual(self._digest(lines, flag='off', account=OWNER_ACCOUNT_ID), same, lines[0][:30])
            self.assertEqual(self._digest(lines, flag='owner', account=H.OTHER), self._digest(lines, flag=None, account=H.OTHER),
                             lines[0][:30])
            self.assertNotEqual(self._digest(lines, flag='owner', account=OWNER_ACCOUNT_ID), same, lines[0][:30])   # and on, it differs

    def test_f_the_flag_is_checked_on_every_turn_and_an_unknown_value_raises(self):
        for bad in ('1', 'on', 'all', '', ' ', 'Owner', 'accounts'):
            with _env(bad):
                for account in (OWNER_ACCOUNT_ID, H.OTHER):
                    sup = R._Supervisor(H.ScriptedModel())
                    with self.assertRaises(ValueError, msg=repr(bad)):
                        sup.turn(project_id=PROJECT, account_id=account, message='אתר לעסק', lang='he')
                    self.assertEqual(sup.store.messages_for(PROJECT, limit=10), [])     # before anything is stored
        with _env(None):
            self.assertEqual(FC.mode(), 'off')
        with _env(' owner '):
            self.assertEqual(FC.mode(), 'owner')

    def test_f_only_the_owners_account_is_in_scope(self):
        with _env('owner'):
            self.assertTrue(FC.active(OWNER_ACCOUNT_ID))
            self.assertFalse(FC.active(H.OTHER))
            self.assertFalse(FC.active(None))
            self.assertFalse(FC.active(OWNER_ACCOUNT_ID + 'x'))                       # compared exactly
        with _env('off'):
            self.assertFalse(FC.active(OWNER_ACCOUNT_ID))
        with _env(None):
            self.assertFalse(FC.active(OWNER_ACCOUNT_ID))

    def test_f_the_scope_does_not_leak_out_of_a_turn(self):
        chat(['אני רוצה אתר לעסק שלי'])
        self.assertFalse(FC.scoped())
        from omni_prod.intake import lead
        self.assertFalse(lead.scoped())


class M_TheWriterCall(unittest.TestCase):
    """The model writer's call (one per customer turn): quoted bound told to the writer, recorded whatever came of it, cap per conversation,
    every refusal logged and the fixed words used. The scenarios and the misbehaving models are in tests/test_free_conversation_writer.py."""
    GOOD = json.dumps({'reply': 'היי, שמח לעזור. מה תרצו ליצור ולמי זה מיועד?', 'asks': agent.SUBJECT_ID}, ensure_ascii=False)

    def test_m_one_call_a_turn_is_made_and_recorded(self):
        calls = []

        def writer(system, user, max_cost):
            calls.append((system, user, max_cost))
            return self.GOOD, '0.004'
        turns, _sup, metas = chat(['אני רוצה אתר לעסק שלי'], writer=writer)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], FC.WRITER_CALL_MAX_USD)       # the writer is told the most it may cost
        self.assertEqual(calls[0][0], FC.WRITER_SYSTEM)
        self.assertEqual(turns[0].reply, 'היי, שמח לעזור. מה תרצו ליצור ולמי זה מיועד?')
        self.assertEqual(metas[0]['fc_call'], {'cost': '0.004', 'state': 'made', 'mode': 'reply'})
        self.assertEqual(metas[0]['asked'], [agent.SUBJECT_ID])

    def test_m_the_cap_of_the_conversation_is_checked_before_the_call_and_fails_closed(self):
        FC.writer_bound([])
        spent = [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': str(FC.WRITER_CONVERSATION_CAP_USD)}}}]
        with self.assertRaises(FC.CallBoundExceeded):
            FC.writer_bound(spent)
        left = [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': str(FC.WRITER_CONVERSATION_CAP_USD - Decimal('0.01'))}}}]
        self.assertEqual(FC.writer_bound(left), Decimal('0.01'))       # what is left, when less than one call's bound
        many = [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': '0'}}}] * FC.WRITER_MAX_CALLS
        with self.assertRaises(FC.CallBoundExceeded):
            FC.writer_bound(many)
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR') as logs:
            done = FC.compose_reply(lambda s, u, m: self.fail('a call above the cap was made'), {'mode': 'reply'}, spent)
        self.assertEqual((done.words, done.call), (None, None))
        self.assertTrue(any('FC_CALL_BOUND' in line for line in logs.output))

    def test_m_the_cost_bound_fails_closed(self):
        limit = FC.WRITER_CALL_MAX_USD
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR') as logs:
            done = FC.compose_reply(lambda s, u, m: (self.GOOD, str(limit + Decimal('0.001'))), {'mode': 'reply'}, [], lang='he', ask_id=None)
        self.assertIsNone(done.words)
        self.assertEqual(done.call['state'], 'made')                  # a call over the bound was made: it is counted
        self.assertTrue(any('FC_COST_BOUND' in line for line in logs.output))

    def test_m_a_cost_that_cannot_be_read_counts_the_worst_case_and_a_stored_count_that_cannot_be_read_means_no_call(self):
        for cost in ('NaN', '-5', 'Infinity'):
            with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR'):
                done = FC.compose_reply(lambda s, u, m, c=cost: (self.GOOD, c), {'mode': 'reply'}, [], lang='he', ask_id=None)
            self.assertIsNone(done.words, cost)
            self.assertEqual(done.call, {'cost': str(FC.WRITER_CALL_MAX_USD), 'state': 'attempted', 'mode': 'reply'}, cost)
        for bad in (None, 5, [None], [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': 'not a number'}}}],
                    [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': '-1'}}}]):
            with self.assertRaises(FC.CallBoundExceeded, msg=repr(bad)):
                FC.writer_bound(bad)

    def test_m_words_that_fail_a_check_are_not_used_and_the_fixed_words_are(self):
        for words in ('מה תרצו ליצור? ולמי זה מיועד?', 'plain prose, not an envelope', '{"reply": 7}', '{"reply": ""}',
                      json.dumps({'reply': 'Hello, what do you want to build?', 'asks': agent.SUBJECT_ID}),
                      json.dumps({'reply': 'x' * 700 + '?', 'asks': agent.SUBJECT_ID})):
            with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR'):
                turns, _sup, metas = chat(['אני רוצה אתר לעסק שלי'], writer=lambda s, u, m, w=words: (w, '0.001'))
            self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']), (words[:40], turns[0].reply))
            self.assertEqual(metas[0]['fc_call']['state'], 'made')     # refused words, but the call was paid: counted

    def test_m_a_failed_call_is_logged_and_never_breaks_the_turn(self):
        def boom(system, user, max_cost):
            raise RuntimeError('provider down')
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR') as logs:
            turns, _sup, metas = chat(['אני רוצה אתר לעסק שלי'], writer=boom)
        self.assertTrue(any('FC_WRITER_FAILED' in line for line in logs.output))
        self.assertEqual(metas[0]['fc_call'], {'cost': str(FC.WRITER_CALL_MAX_USD), 'state': 'attempted', 'mode': 'reply'})   # worst case
        self.assertIn(FC.OPEN_QUESTION['he'], turns[0].reply)

    def test_m_no_writer_no_call(self):
        self.assertEqual((FC.compose_reply(None, {'mode': 'reply'}, []).words, FC.compose_reply(None, {'mode': 'reply'}, []).call), (None, None))
        turns, _sup, metas = chat(['אני רוצה אתר לעסק שלי'])
        self.assertNotIn('fc_call', metas[0])


class K_WhatThePlatformBuilds(unittest.TestCase):
    def test_k_the_logo_offer_stands_on_the_option_the_catalog_has(self):
        entry = FC.OFFERS['logo']
        source = (H.FIXTURES.parent.parent / entry['stands_on'][0]).read_text(encoding='utf-8')
        self.assertIn(entry['stands_on'][1], source)
        for lang in ('he', 'en'):
            self.assertEqual(FC.question_count(FC.offer_for('logo', lang)), 1)        # an offer is ONE question
        for lang in ('he', 'en'):
            self.assertEqual(FC.false_claims(FC.offer_for('logo', lang)), [])
        self.assertIn('שם העסק בכתב יפה', FC.offer_for('logo', 'he'))
        self.assertNotRegex(FC.offer_for('logo', 'he'), r'תלת|אנימציה|מקצועי')     # it promises only what the catalog's option is
        self.assertIsNone(FC.offer_for('style', 'he'))
        self.assertEqual(sorted(FC.OFFERS), ['logo'])

    def test_k_a_plain_yes_or_no_answers_the_offer_only_inside_the_flagged_turn(self):
        from omni_prod import discovery as d
        q = d.BY_ID['logo']
        with _env('owner'):
            self.assertIsNone(agent.typed_choice(q, 'כן'))                          # outside a turn: the existing reading
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                self.assertEqual(agent.typed_choice(q, 'כן'), 'text')
                self.assertEqual(agent.typed_choice(q, 'לא'), 'none')
                self.assertEqual(agent.typed_choice(q, 'בלי לוגו'), 'none')            # the words still answer
                self.assertIsNone(agent.typed_choice(q, 'אולי'))                       # a doubt answers nothing
            finally:
                FC.leave(token)
        self.assertIsNone(agent.typed_choice(q, 'כן'))

    def test_k_the_logo_offer_is_what_the_customer_reads_when_the_logo_question_is_asked(self):
        from omni_prod import discovery as d
        from omni_prod.conversation import supervisor as S

        def logo_asked(self, project_id, account_id, turn, lang, T, request_key):
            turn.questions = [d.BY_ID['logo']]          # the turn ends with the logo question to put (the card limit's own seam)
            turn.reply = ''
        with _env('owner', OMNI_INTAKE_AGENT='1'), mock.patch.object(S.ConversationSupervisor, '_card_limit', logo_asked):
            sup = R._Supervisor(H.ScriptedModel())
            sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, lang='he', message='אני רוצה אתר לעסק שלי')
            t = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, lang='he', message='מספרה "שיער ופלא" בחיפה. טלפון 04-111-2222')
        self.assertIn(FC.offer_for('logo', 'he'), t.reply)
        self.assertEqual(t.asked_in_words, ['logo'])

    def test_k_gate_two_reads_the_same_scope_as_the_turn(self):
        seen = []
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())

            def spy(project_id, account_id, row):
                seen.append(FC.scoped())
                return None
            with mock.patch.object(type(sup), '_collected', lambda self, p, a, r: spy(p, a, r)):
                sup.approve_spec(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, brief_fingerprint='x', lang='he')
        self.assertEqual(seen, [True])
        with _env('bogus'):
            with self.assertRaises(ValueError):
                R._Supervisor(H.ScriptedModel()).approve_spec(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, brief_fingerprint='x', lang='he')

    def test_k_a_bad_agent_value_raises_inside_the_flags_scope_too(self):
        with _env('owner', OMNI_INTAKE_AGENT='garbage'):
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                with self.assertRaises(ValueError):
                    agent.enabled()
            finally:
                FC.leave(token)

    def test_k_the_free_game_studio_really_has_sound_and_music(self):
        root = H.FIXTURES.parent.parent / 'omni_prod' / 'game_free'
        prompt = (root / 'prompt.py').read_text(encoding='utf-8')
        self.assertIn('g.sound.play', prompt)
        self.assertIn('music:', prompt)
        self.assertIn('sound', (root / 'studio.js').read_text(encoding='utf-8'))

    def test_k_a_sentence_that_says_sound_cannot_be_built_is_dropped_unless_the_gate_found_it(self):
        self.assertEqual(FC.topics_found(['sound: not available', 'sign-in (simple)']), ('sound',))
        self.assertEqual(FC.topics_found(['sign-in (simple)', None, '']), ())
        for claim in ('אי אפשר לבנות סאונד במשחק.', 'לא ניתן להוסיף מוזיקה.', 'תלת מימד לא נתמך כרגע.', 'We cannot build sound or music yet.'):
            text = f'הבנתי את הרעיון. {claim} איזה סגנון מתאים לכם?'
            self.assertEqual(FC.false_claims(text), [claim], claim)
            kept, dropped = FC.drop_unfounded_claims(text)
            self.assertEqual(dropped, [claim])
            self.assertNotIn(claim, kept)
            self.assertIn('איזה סגנון מתאים לכם?', kept)
            self.assertEqual(FC.drop_unfounded_claims(text, found=FC.topics_found([claim]))[1], [])   # the gate's own finding is said
            self.assertEqual(FC.drop_unfounded_claims(text, found=FC.topics_found(['integration: maps']))[1], [claim])   # another topic's is not
        for claim in ('אי אפשר להוסיף את הסאונד.', 'אי אפשר לבנות בתלת מימד.', 'מוזיקה אינה נתמכת.', 'המערכת לא תומכת במוזיקה.',
                      'אין תמיכה בתלת מימד.', 'Sound is not supported yet.', "We don't support music.", "We can't add sound."):
            self.assertEqual(FC.false_claims(claim), [claim], claim)
        for claim in ('לצערי מוזיקה לא כלולה.', 'אנחנו לא בונים משחקי תלת מימד.', "Unfortunately we don't do 3D games.",
                      'Sound is not something we offer.'):
            self.assertEqual(FC.false_claims(claim), [claim], claim)
        self.assertEqual(FC.false_claims("I can't wait to hear the music you choose."), [])
        for fine in ('הסאונד והמוזיקה ייכללו במשחק.', 'אי אפשר להתחבר לאתר.', 'מוזיקת רקע עליזה.'):
            self.assertEqual(FC.false_claims(fine), [], fine)
        from omni_prod.conversation.supervisor import Turn
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                summary = Turn('requirements', 'he', 'לפי מה שביקשתם הסאונד לא כלול. לחצו על "כן, זה נכון".')
                summary.gate = 'spec'
                sup._fc_finish(PROJECT, summary, 'he', 'x', None)
            finally:
                FC.leave(token)
        self.assertIn('הסאונד לא כלול', summary.reply)                     # a summary says what the customer left out: never cut

    def test_k_a_model_that_asks_two_things_is_cut_to_one_question_on_the_real_route(self):
        import dataclasses

        class Asking(H.ScriptedModel):
            def interpret(self, message, brief=None):
                out = super().interpret(message, brief)
                return dataclasses.replace(out, reply='שמח לעזור. איזה סוג עסק זה? ומה הכתובת שלכם? ספרו לי.')
        with _env('owner', OMNI_INTAKE_AGENT='1', OMNI_INTAKE_MODEL='1'):
            sup = R._Supervisor(Asking())
            t = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אתר לעסק שלי', lang='he')
        self.assertEqual(FC.question_count(t.reply), 1, t.reply)
        self.assertIn(FC.OPEN_QUESTION['he'], t.reply)           # the one the layer asks; the model's two are not said
        self.assertNotIn('איזה סוג עסק זה?', t.reply)

    def test_k_the_model_saying_3d_cannot_be_built_never_reaches_the_customer(self):
        """The real route: a model whose reply claims sound is not built, on a turn with no finding of the gate."""
        import dataclasses

        class Claiming(H.ScriptedModel):
            def interpret(self, message, brief=None):
                out = super().interpret(message, brief)
                return dataclasses.replace(out, reply='הרעיון ברור. אי אפשר לבנות סאונד ומוזיקה במשחק. ספרו לי עוד על האתר.')
        with _env('owner', OMNI_INTAKE_AGENT='1', OMNI_INTAKE_MODEL='1'):
            sup = R._Supervisor(Claiming())
            with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
                t = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אתר לעסק שלי', lang='he')
        self.assertEqual(FC.false_claims(t.reply), [], t.reply)
        self.assertTrue(any('FC_CLAIM_DROPPED' in line for line in logs.output), logs.output)


if __name__ == '__main__':
    unittest.main()
