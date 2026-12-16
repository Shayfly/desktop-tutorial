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
  M  the one extra model call per brief: at most one, at most EXTRA_COST_USD, and a count that cannot be read means no call
  K  what the platform builds: an offer stands on the code it names; "sound / music / 3D cannot be built" stays only when the
     feasibility gate found it
"""
from __future__ import annotations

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
        self.assertEqual(second.asked_in_words, [])
        self.assertNotIn(agent.SUBJECT_ID, metas[1].get('asked') or [])
        self.assertTrue(any('FC_REPEAT_CLOSED' in line and 'question=subject' in line for line in logs.output), logs.output)
        self.assertEqual(turns[2].reply, FC.closed_words('he'))                    # and it stays closed
        ids = asked(metas)
        self.assertEqual(ids.count(agent.SUBJECT_ID), 1)

    def test_r_once_closed_a_new_question_is_not_asked_either(self):
        from omni_prod.conversation.supervisor import Turn
        with _env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='x',
                                  interpretation={'fc': {'closed': agent.SUBJECT_ID}, 'asked': []})
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'האם זה אתר תוכן בלבד?')
                turn.asked_in_words = ['content_only']              # a NEW question, never asked before
                with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
                    sup._fc_finish(PROJECT, turn, 'he', 'x', None)
            finally:
                FC.leave(token)
        self.assertEqual(turn.reply, FC.closed_words('he'))      # the closing stands: nothing more is asked
        self.assertEqual(turn.asked_in_words, [])
        self.assertTrue(any('FC_REPEAT_CLOSED' in line and agent.SUBJECT_ID in line for line in logs.output))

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
                sup._fc_finish(PROJECT, turn, 'he', 'x', None)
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
        for whole in ('1. מה הטלפון? (יופיע בעמוד)\n2. מה הכתובת? (כדי להגיע)', 'חסר לי: האם זה אתר תוכן?; האם יישמרו פרטים?'):
            self.assertEqual(FC.keep_one_question(whole), whole)          # a list or a joined line is never cut into orphan words
        self.assertIn('האם תרצו טופס?', FC.keep_one_question(text, prefer='האם תרצו טופס?'))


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


class M_TheExtraCall(unittest.TestCase):
    GOOD = 'היי, שמח לעזור. מה תרצו ליצור ולמי זה מיועד?'

    def test_m_one_call_is_made_and_recorded(self):
        calls = []

        def writer(system, user):
            calls.append((system, user))
            return self.GOOD, '0.004'
        turns, _sup, metas = chat(['אני רוצה אתר לעסק שלי'], writer=writer)
        self.assertEqual(len(calls), 1)
        self.assertEqual(turns[0].reply, self.GOOD)
        self.assertEqual(metas[0]['fc_call'], {'cost': '0.004'})
        self.assertEqual(metas[0]['asked'], [agent.SUBJECT_ID])

    def test_m_the_second_call_of_a_brief_is_refused(self):
        stored = [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': '0.004'}}}]
        with self.assertRaises(FC.CallBoundExceeded):
            FC.check_call_bound(stored)
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR') as logs:
            self.assertIsNone(FC.compose_opening(lambda s, u: self.fail('a second call was made'), 'אתר', 'he', stored))
        self.assertTrue(any('FC_CALL_BOUND' in line for line in logs.output))

    def test_m_the_cost_bound_fails_closed(self):
        FC.check_call_bound([])
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR') as logs:
            self.assertIsNone(FC.compose_opening(lambda s, u: (self.GOOD, str(FC.EXTRA_COST_USD + Decimal('0.001'))), 'אתר', 'he', []))
        self.assertTrue(any('FC_COST_BOUND' in line for line in logs.output))
        self.assertIsNotNone(FC.compose_opening(lambda s, u: (self.GOOD, str(FC.EXTRA_COST_USD)), 'אתר', 'he', []))

    def test_m_a_count_that_cannot_be_read_means_no_call(self):
        for cost in ('NaN', '-5', 'Infinity'):
            with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR'):
                self.assertIsNone(FC.compose_opening(lambda s, u, c=cost: (self.GOOD, c), 'אתר', 'he', []), cost)
        for bad in (None, 5, [None], [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': 'not a number'}}}]):
            with self.assertRaises(FC.CallBoundExceeded, msg=repr(bad)):
                FC.check_call_bound(bad)

    def test_m_words_that_fail_a_check_are_not_used_and_the_fixed_words_are(self):
        for words in ('מה תרצו ליצור? ולמי זה מיועד?', 'Hello, what do you want to build?', 'x' * 500 + '?', 'אי אפשר לבנות סאונד. מה תרצו?', 7, ''):
            with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR'):
                self.assertIsNone(FC.compose_opening(lambda s, u, w=words: (w, '0.001'), 'אתר', 'he', []), repr(words)[:40])
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR'):
            turns, _sup, metas = chat(['אני רוצה אתר לעסק שלי'], writer=lambda s, u: ('שתי שאלות? באמת? כן?', '0.001'))
        self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']))
        self.assertNotIn('fc_call', metas[0])

    def test_m_a_failed_call_is_logged_and_never_breaks_the_turn(self):
        def boom(system, user):
            raise RuntimeError('provider down')
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR') as logs:
            turns, _sup, _metas = chat(['אני רוצה אתר לעסק שלי'], writer=boom)
        self.assertTrue(any('FC_WRITER_FAILED' in line for line in logs.output))
        self.assertIn(FC.OPEN_QUESTION['he'], turns[0].reply)

    def test_m_no_writer_no_call_and_the_bound_is_one(self):
        self.assertEqual(FC.EXTRA_CALLS_PER_BRIEF, 1)
        self.assertIsNone(FC.compose_opening(None, 'אתר', 'he', []))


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

    def test_k_the_free_game_studio_really_has_sound_and_music(self):
        root = H.FIXTURES.parent.parent / 'omni_prod' / 'game_free'
        prompt = (root / 'prompt.py').read_text(encoding='utf-8')
        self.assertIn('g.sound.play', prompt)
        self.assertIn('music:', prompt)
        self.assertIn('sound', (root / 'studio.js').read_text(encoding='utf-8'))

    def test_k_a_sentence_that_says_sound_cannot_be_built_is_dropped_unless_the_gate_found_it(self):
        for claim in ('אי אפשר לבנות סאונד במשחק.', 'לא ניתן להוסיף מוזיקה.', 'תלת מימד לא נתמך כרגע.', 'We cannot build sound or music yet.'):
            text = f'הבנתי את הרעיון. {claim} איזה סגנון מתאים לכם?'
            self.assertEqual(FC.false_claims(text), [claim], claim)
            kept, dropped = FC.drop_unfounded_claims(text, found=False)
            self.assertEqual(dropped, [claim])
            self.assertNotIn(claim, kept)
            self.assertIn('איזה סגנון מתאים לכם?', kept)
            self.assertEqual(FC.drop_unfounded_claims(text, found=True), (text, []))      # the gate's own finding is said
        for claim in ('אי אפשר להוסיף את הסאונד.', 'אי אפשר לבנות בתלת מימד.', 'מוזיקה אינה נתמכת.', 'המערכת לא תומכת במוזיקה.',
                      'אין תמיכה בתלת מימד.', 'Sound is not supported yet.', "We don't support music.", "We can't add sound."):
            self.assertEqual(FC.false_claims(claim), [claim], claim)
        self.assertEqual(FC.false_claims("I can't wait to hear the music you choose."), [])
        for fine in ('הסאונד והמוזיקה ייכללו במשחק.', 'אי אפשר להתחבר לאתר.', 'מוזיקת רקע עליזה.'):
            self.assertEqual(FC.false_claims(fine), [], fine)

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
