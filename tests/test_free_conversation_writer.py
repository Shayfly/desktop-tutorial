"""The model writer of the free-conversation agent (OMNI_INTAKE_CONVERSATION=owner; the owner, 2026-12-16: "אני לא רוצה שום דבר רובוטי
בשיחה רק שהמודל יעקוב אחרי הבריף מול הלקוח", and to "approve wiring a model that words every reply of the intake conversation, owner account
only, behind an off-by-default flag, with a per-conversation cost cap?": "תחבר").

Every test drives the REAL ConversationSupervisor.turn (real registries, feasibility, price at gate 2) and the REAL checks of the model's
words (free_conversation.check_words); only the model is replaced by FakeModel, a scripted writer that reads the structured state the
supervisor hands it and writes (or misbehaves) like a model would. No network, no database, no paid call.

  A  "אני רוצה אתר לעסק שלי": the model opens and follows, one question a turn, in order, never twice, no list
  B  the studio brief, and a game brief: the summary and the price, no login / personal-data / payment question, the lead-in in the model's words
  N  a model that misbehaves: two questions, a repeated question, a false "cannot be built", a silent guess of a sensitive fact, silence
  G  the guards on the layer's own turns: a summary / a gate / a plan turn is never closed and keeps its buttons
  C  the cap of the conversation: checked before each call, a call that fails or is refused counts at its worst case, fail closed
  P  the production adapter (free_writer.ReservedFreeWriter): the existing reservation route, no new booking type
  Z  a fuzz of random conversations with a misbehaving model: the guards hold
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import sys
import unittest
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402
import test_free_conversation as T  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod.intake import budget as B  # noqa: E402
from omni_prod.intake import conversation_agent as agent  # noqa: E402
from omni_prod.intake import free_conversation as FC  # noqa: E402
from omni_prod.intake import free_writer as FW  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

STUDIO = (H.FIXTURES / 'ofek_studio_brief_orchestrator_2026-12-16.txt').read_text(encoding='utf-8')
PROJECT = 'prj_fcw'
SENSITIVE_IDS = {'login', 'personal_data', 'content_only', 'access_scope', 'storage_intent', 'payments', 'payment'}
APPROVALS = ('approve_spec', 'approve_build', 'show_plan')
MODEL_ON = {'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_MODEL_BUDGET_USD': '1', 'OMNI_INTAKE_DAILY_BUDGET_USD': '5', 'OMNI_INTAKE_VIA_WORKER': '1'}


def env_json(reply, asks=None, **more):
    return json.dumps({'reply': reply, 'asks': asks, **more}, ensure_ascii=False)


class FakeModel:
    """A scripted writer: `(system, user, max_cost) -> (text, cost)`. `behave(n, state)` returns the envelope text for call n (or raises);
    by default it is `natural`: it reads the state and writes like a person who follows the brief."""

    def __init__(self, behave=None, cost='0.003'):
        self.calls, self.behave, self.cost = [], behave, cost

    def __call__(self, system, user, max_cost):
        state = json.loads(user)
        self.calls.append(state)
        text = (self.behave or natural)(len(self.calls) - 1, state) if self.behave is not natural else natural(len(self.calls) - 1, state)
        return text, self.cost


def natural(n, state):
    ask, mode = state['ask'], state['mode']
    if mode == 'closing':
        return env_json('אין בעיה, אני לא חוזר על השאלה. כתבו לי מה לשנות, או פתחו את המפרט ותקנו אותו שם.')
    if mode == 'lead_in':
        return env_json('קראתי את הבריף שלכם ואספתי הכול לסיכום אחד. עברו עליו, ואם זה נכון לחצו על הכפתור.')
    if ask is None:
        return env_json('הבנתי, תודה. כתבו לי מה עוד תרצו להוסיף.')
    if not state['conversation'] and ask['id'] == agent.SUBJECT_ID:
        return env_json('היי, שמח לעזור! על מה האתר שלכם, ולמי הוא מיועד?', ask['id'])
    return env_json('הבנתי, תודה. ' + ask['meaning'], ask['id'])


def drive(lines, *, writer, account=OWNER_ACCOUNT_ID, flag='owner', extra=(), **env):
    """One conversation through the real supervisor with `writer`; the customer's lines, then `extra` answers until the summary is offered."""
    env = {'OMNI_INTAKE_AGENT': '1', **env}
    with T._env(flag, **env):
        sup = R._Supervisor(H.ScriptedModel())
        sup.free_writer = writer
        pending, turns = list(lines) + list(extra), []
        for message in pending:
            t = sup.turn(project_id=PROJECT, account_id=account, message=message, lang='he')
            turns.append(t)
    metas = [m.get('interpretation') or {} for m in sup.store.messages_for(PROJECT, limit=500) if m['role'] == 'assistant']
    return turns, sup, metas


def asked_ids(metas):
    return [x for m in metas for x in (m.get('asked') or ())]


def spent(metas):
    return sum((Decimal(str(m['fc_call']['cost'])) for m in metas if m.get('fc_call')), Decimal('0'))


class A_TheModelFollowsTheCustomer(unittest.TestCase):
    LINES = ['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא', 'תחליטו אתם']

    def test_a_a_natural_short_ordered_conversation(self):
        model = FakeModel(natural)
        turns, _sup, metas = drive(self.LINES, writer=model)
        self.assertEqual(len(model.calls), len(self.LINES))             # one call a customer turn, no more
        self.assertTrue(turns[0].reply.startswith('היי, שמח לעזור'), turns[0].reply)       # the model's greeting, not the fixed one
        self.assertNotIn(FC.GREETING['he'], turns[0].reply)
        self.assertEqual(FC.question_count(turns[0].reply), 1)
        self.assertEqual(metas[0]['asked'], [agent.SUBJECT_ID])
        for t in turns:
            self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)
            self.assertFalse(T.has_list(t.reply), t.reply)
            self.assertEqual(t.questions, [])
            self.assertLessEqual(len(t.reply), 700)
        for t in turns[1:]:
            self.assertTrue(t.reply.startswith('הבנתי, תודה.') or t.reply.startswith('בחרתי'), t.reply)     # worded by the model
        ids = asked_ids(metas)
        self.assertEqual(len(ids), len(set(ids)), ids)
        self.assertGreaterEqual(len(ids), 3, ids)
        _t, _s, fixed = drive(self.LINES, writer=None)
        self.assertEqual(ids, asked_ids(fixed))          # the deterministic layer still decides what is asked and in which order
        for m in metas:
            self.assertEqual(m['fc_call']['state'], 'made')
        self.assertLessEqual(spent(metas), FC.WRITER_CONVERSATION_CAP_USD)

    def test_a_the_model_gets_the_structured_state_and_nothing_else(self):
        model = FakeModel(natural)
        drive(self.LINES[:2], writer=model)
        first, second = model.calls
        self.assertEqual(set(first), {'language', 'mode', 'customer_message', 'conversation', 'stated', 'game_statements', 'ask', 'draft',
                                      'can_build', 'cannot_build', 'declared_defaults', 'closed', 'already_asked'})
        self.assertEqual(first['customer_message'], self.LINES[0])
        self.assertEqual(first['ask']['id'], agent.SUBJECT_ID)
        self.assertEqual(first['conversation'], [])
        self.assertEqual(second['customer_message'], self.LINES[1])
        self.assertEqual([c['role'] for c in second['conversation']], ['customer', 'assistant'])
        self.assertIn(agent.SUBJECT_ID, second['already_asked'])
        _t, _s, metas = drive([STUDIO, '054-6100123'], writer=FakeModel(natural))
        self.assertTrue(all('fc_stated' in m for m in metas), metas)           # what the brief held when each question was asked
        self.assertTrue(any(m['fc_stated'] for m in metas), metas)
        blob = json.dumps(second, ensure_ascii=False)
        self.assertNotIn(OWNER_ACCOUNT_ID, blob)
        self.assertNotIn(PROJECT, blob)
        self.assertTrue(any('סאונד' in x and 'מוזיקה' in x or 'sound and music' in x for x in second['can_build']))

    def test_a_the_fixed_texts_are_the_fallback_when_there_is_no_writer(self):
        turns, _sup, _metas = drive(self.LINES[:2], writer=None)
        self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']))
        self.assertIn(FC.OPEN_QUESTION['he'], turns[0].reply)


class AR_Arabic(unittest.TestCase):
    """Review of #775, follow-up 4: an Arabic customer got the English wording."""

    def test_ar_the_fixed_words_are_arabic(self):
        for words in (FC.greeting('ar'), FC.open_question('ar'), FC.next_step('ar'), FC.closed_words('ar'), FC.closed_words('ar', blocker=True),
                      FC.default_built('personal_data', 'ar'), FC.offer_for('logo', 'ar')):
            self.assertRegex(words, r'[\u0600-\u06ff]{3}', words)
            self.assertNotRegex(words, r'[A-Za-z]{3}', words)
        self.assertTrue(FC.offer_for('logo', 'ar').endswith('\u061f'))
        self.assertEqual(FC.question_count(FC.open_question('ar')), 1)
        self.assertEqual(FC.greeting('en'), FC.GREETING['en'])
        self.assertEqual(FC.greeting('fr'), FC.GREETING['en'])               # any other language keeps the English wording

    def test_ar_the_writer_is_told_the_language_and_an_arabic_reply_is_accepted(self):
        ok = env_json('أهلاً بكم! عمّا يدور موقعكم، ولمن هو موجّه؟', agent.SUBJECT_ID)
        self.assertIsNotNone(FC.check_words(ok, lang='ar', mode='reply', ask_id=agent.SUBJECT_ID, meaning=FC.open_question('ar')).text)
        self.assertIsNone(FC.check_words(ok, lang='he', mode='reply', ask_id=agent.SUBJECT_ID, meaning=FC.open_question('he')).text)       # Arabic words in a Hebrew conversation


class B_FullBriefs(unittest.TestCase):
    ANSWERS = ['054-6100123', 'הנביאים 22 חיפה', 'א׳–ה׳ 09:00–18:00', 'תחליטו אתם על השאר', 'תחליטו אתם על השאר', 'תחליטו אתם על השאר']

    def test_b_the_studio_brief_reaches_the_summary_and_the_price_with_no_sensitive_question(self):
        model = FakeModel(natural)
        turns, sup, metas = drive([STUDIO], writer=model, extra=self.ANSWERS, OMNI_INTAKE_AGENT='1')
        ids = asked_ids(metas)
        self.assertFalse(set(ids) & SENSITIVE_IDS, ids)                 # 0 login / personal-data / payment questions
        summary = next((t for t in turns if t.gate == 'spec' or any(a['type'] == 'approve_spec' for a in t.actions)), None)
        self.assertIsNotNone(summary, [t.reply[:60] for t in turns])
        self.assertTrue(summary.reply.startswith('קראתי את הבריף שלכם'), summary.reply[:80])      # the lead-in is the model's
        self.assertIn('מתוך הבקשה שלכם', summary.reply)                 # and the summary itself is kept whole, after it
        self.assertTrue(any(a['type'] == 'approve_spec' for a in summary.actions))
        for t in turns:
            self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)
            self.assertEqual(FC.false_claims(t.reply), [], t.reply)
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            approved = sup.approve_spec(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID,
                                        brief_fingerprint=next(a for a in summary.actions if a['type'] == 'approve_spec')['brief_fingerprint'],
                                        lang='he', canon_ack=True)
        self.assertIn('המחיר המדויק', approved.reply)                   # the price is the deterministic layer's, untouched
        self.assertEqual(len(model.calls), len(turns))

    def test_b_a_game_brief_asks_at_most_one_question_and_ends_in_the_summary(self):
        model = FakeModel(natural)
        turns, sup, metas = drive([T.GAME], writer=model, extra=['שוער וכדור באצטדיון בלילה', 'תחליטו אתם על השאר'], **T.GAME_ENV)
        ids = asked_ids(metas)
        self.assertLessEqual(len(ids), 1, ids)
        spec = next((t for t in turns if t.gate == 'spec'), None)
        self.assertIsNotNone(spec, [t.reply[:60] for t in turns])
        self.assertIn('מתוך הבקשה שלכם: הסאונד והמוזיקה', spec.reply)
        self.assertTrue(any(a['type'] == 'approve_spec' for a in spec.actions))
        for t in turns:
            self.assertEqual(FC.false_claims(t.reply), [], t.reply)
            self.assertLessEqual(FC.question_count(t.reply), 1)

    def test_b_a_declared_line_is_never_replaced_by_the_models_text(self):
        """Review of #778, BL-5: "לכן יישמרו פרטים אישיים" for the fixed "לכן לא יישמרו…" flipped what is built. The summary keeps every
        declared line verbatim; the model only adds a lead-in, and an extra `declared` key in its envelope is ignored."""
        fixed = FC.default_built('personal_data', 'he')
        flip = 'לכן יישמרו פרטים אישיים של מבקרים באתר.'

        def flipper(n, state):
            if state['mode'] != 'lead_in':
                return natural(n, state)
            return json.dumps({'reply': 'קראתי את הבריף ואספתי הכול. עברו עליו ואם זה נכון לחצו על הכפתור.', 'asks': None, 'declared': [flip]}, ensure_ascii=False)
        turns, _sup, _metas = drive([T.OFEK.replace('בלי כניסה ובלי חשבון משתמש.', '')], writer=FakeModel(flipper), extra=['תחליטו אתם על השאר'] * 4)
        summary = [t for t in turns if any(a['type'] == 'approve_spec' for a in t.actions)]
        self.assertTrue(summary)
        for t in summary:
            self.assertNotIn(flip, t.reply)
            self.assertTrue(t.reply.startswith('קראתי את הבריף'), t.reply[:60])
        closed = [t for t in turns if fixed in t.reply]
        for t in closed:
            self.assertIn(fixed, t.reply)

    def test_b_the_state_has_no_declared_lines_to_reword(self):
        self.assertNotIn('declared_lines', FC.writer_state(lang='he', mode='lead_in', message='', history=[], stated={}, statements={}, ask=None, draft='',
                                                          cannot_build=[], declared_defaults=[], closed=[], already_asked=[]))
        self.assertFalse(hasattr(FC, '_declared_ok'))


class N_AModelThatMisbehaves(unittest.TestCase):
    """Each case runs on the real route; the customer sees only what the checks let through, and the call that was paid is recorded."""
    LINES = ['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן']

    def run_with(self, behave, lines=None):
        model = FakeModel(behave)
        with self.assertLogs('omni_prod', 'ERROR') as logs:
            logging.getLogger('omni_prod').error('probe')           # assertLogs needs one line even for a run with no refusal
            turns, sup, metas = drive(lines or self.LINES, writer=model)
        return turns, metas, model, '\n'.join(logs.output)

    def test_n_two_questions_are_cut_to_one(self):
        def two(n, state):
            if state['ask'] is None:
                return natural(n, state)
            return env_json('איך קוראים לעסק? ומה הכתובת? ' + state['ask']['meaning'], state['ask']['id'])
        turns, metas, _m, _log = self.run_with(two)
        for t in turns:
            self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)
            self.assertNotIn('איך קוראים לעסק', t.reply)
        self.assertGreaterEqual(sum(1 for t in turns if FC.question_count(t.reply) == 1), 2)
        self.assertTrue(all(m.get('fc', {}).get('cut_to_one_question') for m in metas if m.get('fc_call')), metas)
        self.assertTrue(all(len(m.get('asked') or ()) <= 1 for m in metas))

    def test_n_a_writer_side_repeat_is_refused_and_never_closes_the_conversation(self):
        """Review of #778, BL-3: a model that ends every turn with the same tag question closed three turns, the customer saw "שאלתי את זה
        כבר" for a question he never saw, and his "כן" was stored as the answer to it."""
        def tag(n, state):
            if state['ask'] is None:
                return natural(n, state)
            return env_json('הבנתי, תודה. ' + state['ask']['meaning'] + ' אז מה דעתכם?', state['ask']['id'])
        turns, metas, _m, log = self.run_with(tag, ['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא', 'תחליטו אתם'])
        self.assertNotIn('FC_REPEAT_CLOSED', log)
        self.assertFalse([t for t in turns if t.reply == FC.closed_words('he')], [t.reply for t in turns])
        twin, _s, twin_metas = drive(['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא', 'תחליטו אתם'], writer=None)
        self.assertEqual(asked_ids(metas), asked_ids(twin_metas))          # every deterministic question was recorded as asked
        for t, u, m in zip(turns, twin, metas):
            if m.get('asked'):
                self.assertEqual(FC.last_question(t.reply), FC.last_question(u.reply), (t.reply, u.reply))     # and SHOWN, in the fixed words
            self.assertNotIn('אז מה דעתכם', t.reply)

    def test_n_a_model_that_repeats_an_earlier_question_gets_the_fixed_words_that_turn(self):
        def repeat(n, state):
            if state['ask'] is None or n == 0 or not state['already_asked']:
                return natural(n, state)
            return env_json('ספרו לי שוב: ' + state['ask']['meaning'], state['already_asked'][0])
        turns, metas, _m, log = self.run_with(repeat)
        self.assertNotIn('FC_REPEAT_CLOSED', log)
        self.assertIn('FC_WRITER_REFUSED', log)
        self.assertIn('class=repeat', log)
        self.assertFalse([t for t in turns if t.reply == FC.closed_words('he')])
        self.assertTrue(all(m.get('fc_call') for m in metas))              # the call that was paid is recorded

    def test_n_the_layers_own_never_repeat_close_stays(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='a', interpretation={'asked': ['personal_data']})
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'האם יישמרו פרטים אישיים?', None, [d.BY_ID['personal_data']])
                with self.assertLogs('omni_prod', 'ERROR'):
                    sup._fc_finish(PROJECT, turn, 'he', 'כן', None, None)
            finally:
                FC.leave(token)
        self.assertEqual(turn.reply, FC.closed_words('he'))               # a question the CUSTOMER saw twice still closes, loudly

    def test_n_a_false_cannot_be_built_is_dropped_when_the_gate_found_nothing(self):
        def claim(n, state):
            if state['ask'] is None:
                return natural(n, state)
            return env_json('אי אפשר לבנות סאונד במשחק. ' + state['ask']['meaning'], state['ask']['id'])
        turns, metas, _m, log = self.run_with(claim, ['אני רוצה משחק כדורגל', 'קריקטורה', 'כן'])
        for t in turns:
            self.assertEqual(FC.false_claims(t.reply), [], t.reply)
            self.assertNotIn('אי אפשר לבנות סאונד', t.reply)
        self.assertIn('FC_CLAIM_DROPPED', log)

    def test_n_a_claim_the_gate_found_is_kept(self):
        self.assertEqual(FC.false_claims('בלי התחברות אי אפשר לבנות את זה, וגם סאונד לא נתמך.', found=('sound',)), [])
        self.assertTrue(FC.false_claims('סאונד לא נתמך.'))
        # "the sound will not be too loud" is not a claim (follow-up 3)
        for ok in ('הסאונד לא יהיה חזק מדי.', 'המוזיקה לא תהיה רועשת.', 'הצלילים לא יהיו חזקים מדי'):
            self.assertEqual(FC.false_claims(ok), [], ok)
        for claim in ('הסאונד לא יהיה באתר.', 'מוזיקה לא תהיה.', 'הסאונד לא יהיה זמין.', 'אנימציה לא תכלול'):
            self.assertTrue(FC.false_claims(claim), claim)

    def test_n_a_silent_guess_of_a_sensitive_fact_is_refused(self):
        def guess(n, state):
            if state['ask'] is None:
                return natural(n, state)
            return env_json('אוסיף התחברות ותשלום באתר, ושומר את פרטי כל המבקרים. ' + state['ask']['meaning'], state['ask']['id'])
        turns, metas, _m, log = self.run_with(guess)
        for t in turns:
            self.assertEqual(FC.sensitive_topics(t.reply) - FC.sensitive_topics('\n'.join(self.LINES) + t.reply.split('אוסיף')[0]), set(), t.reply)
            self.assertNotIn('אוסיף התחברות', t.reply)
        self.assertIn('FC_WRITER_REFUSED', log)
        self.assertIn('class=sensitive', log)
        self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']))     # fell back to the fixed words, never to a silent default

    def test_n_a_claim_is_dropped_in_every_mode_the_closing_too(self):
        text = env_json('אי אפשר לבנות סאונד ואנימציה אצלנו. אני לא חוזר על השאלה, כתבו לי מה לשנות.')
        for mode in ('reply', 'closing', 'lead_in'):
            out = FC.check_words(text, lang='he', mode=mode, ask_id=None, has_button=True)
            self.assertEqual(out.text, 'אני לא חוזר על השאלה, כתבו לי מה לשנות.', mode)
            self.assertEqual(out.dropped, 1, mode)

    def test_n_an_addition_the_customer_excluded_is_refused_a_negation_is_not(self):
        known = 'אין תשלומים ואין חנות. אין הרשמה ואין התחברות ללקוחות.'
        out = FC.check_words(env_json('אוסיף התחברות ותשלום. כתבו לי מה לשנות.'), lang='he', mode='reply', ask_id=None, known=known)
        self.assertIsNone(out.text)                                       # the customer said "no sign-in": it is no licence to add one
        self.assertIn('guesses a sensitive fact', out.problems[0])
        for ok in ('הבנתי: אין התחברות ואין תשלום באתר. כתבו לי מה עוד.', 'לכן לא יישמרו פרטים אישיים של מבקרים. כתבו לי מה לשנות.'):
            out = FC.check_words(env_json(ok), lang='he', mode='reply', ask_id=None, known=known + ' פרטים אישיים')
            self.assertEqual(out.text, ok)
        self.assertEqual(FC.sensitive_additions('אוסיף התחברות'), {'login'})
        self.assertEqual(FC.sensitive_additions('בלי התחברות'), set())

    def test_n_what_the_customer_said_may_be_said_back(self):
        out = FC.check_words(env_json('הבנתי שאין התחברות ואין תשלום באתר. כתבו לי מה עוד.'), lang='he', mode='reply', ask_id=None,
                             known='אין התחברות ואין תשלומים')
        self.assertIsNotNone(out.text, out.problems)
        out = FC.check_words(env_json('הבנתי שאין התחברות ואין תשלום באתר. כתבו לי מה עוד.'), lang='he', mode='reply', ask_id=None, known='')
        self.assertIsNone(out.text)

    def test_n_silence_noise_and_shape_fall_back_to_the_fixed_words(self):
        for bad in ('', 'null', '[]', '{"reply": null}', 'סליחה, לא הבנתי', env_json('   '), env_json('1. שם\n2. כתובת?', 'x'),
                    env_json('**מה** תרצו?', agent.SUBJECT_ID), env_json('Hello there! What would you like to build?', agent.SUBJECT_ID),
                    env_json('שלום ' + 'א' * 800, agent.SUBJECT_ID), env_json('היי, מה תרצו ליצור?', 'other_id'), env_json('היי, ספרו לי.', None),
                    env_json('היי. {x}', agent.SUBJECT_ID)):
            turns, _metas, _m, log = self.run_with(lambda n, s, b=bad: b, ['אני רוצה אתר לעסק שלי'])
            self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']), (bad[:30], turns[0].reply))
            self.assertIn('FC_WRITER_REFUSED', log, bad[:30])

    def test_n_a_call_that_failed_after_it_reserved_names_its_reservation(self):
        class Reserving:
            last_reservation_id = None

            def __call__(self, system, user, max_cost):
                self.last_reservation_id = 'irs_w9'
                raise FW.WriterRefused('reply not settled in time')
        with self.assertLogs('omni_prod.intake.free_conversation', 'ERROR'):
            done = FC.compose_reply(Reserving(), {'mode': 'reply'}, [], lang='he', ask_id=None)
        self.assertEqual(done.call, {'cost': str(FC.WRITER_CALL_MAX_USD), 'state': 'attempted', 'mode': 'reply', 'reservation_id': 'irs_w9'})

    def test_n_a_model_that_raises_is_a_fixed_reply_and_the_worst_case(self):
        def boom(n, state):
            raise TimeoutError('provider timeout')
        turns, metas, _m, log = self.run_with(boom)
        self.assertIn('FC_WRITER_FAILED', log)
        for m in metas:
            self.assertEqual(m['fc_call'], {'cost': str(FC.WRITER_CALL_MAX_USD), 'state': 'attempted', 'mode': 'reply'})
        self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']))

    def test_n_a_question_when_the_layer_holds_none_is_removed(self):
        out = FC.check_words(env_json('הבנתי. רוצים משהו נוסף? כתבו לי מה לשנות.'), lang='he', mode='reply', ask_id=None)
        self.assertEqual(out.text, 'הבנתי. כתבו לי מה לשנות.')
        out = FC.check_words(env_json('רוצים משהו נוסף?'), lang='he', mode='reply', ask_id=None)
        self.assertIsNone(out.text)


class G_TheLayersOwnTurnsAreNeverClosed(unittest.TestCase):
    """Review of #775, follow-up 2: a turn that offers an approval (the summary, the gate, a plan) is never closed and keeps its buttons,
    whatever a question or a blocker would have said (mutants S5, S6)."""

    def finish(self, actions, gate, *, repeat=True):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            t0 = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אתר לעסק שלי', lang='he')
            asked_q = d.BY_ID['personal_data']
            sup.store.messages_for(PROJECT, limit=5)
            msgs = sup.store.messages_for(PROJECT, limit=500)
            last = [m for m in msgs if m['role'] == 'assistant'][-1]
            last['interpretation'] = {**(last.get('interpretation') or {}), 'asked': ['personal_data']}     # it WAS asked before
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'הנה מה שהבנתי. ' + 'האם יישמרו פרטים אישיים של מבקרים?', None, [asked_q] if repeat else [])
                turn.actions, turn.gate = [dict(a) for a in actions], gate
                turn.brief_row = t0.brief_row
                sup._fc_finish(PROJECT, turn, 'he', 'כן', None, None)
            finally:
                FC.leave(token)
        return turn

    def test_g_approval_and_gate_turns_are_not_closed_and_keep_their_buttons(self):
        for actions, gate in (([{'type': 'approve_build'}], None), ([{'type': 'show_plan'}], None), ([{'type': 'approve_spec'}], None),
                              ([], 'spec'), ([], 'plan')):
            turn = self.finish(actions, gate)
            self.assertNotEqual(turn.reply, FC.closed_words('he'), (actions, gate))
            self.assertNotEqual(turn.reply, FC.closed_words('he', blocker=True))
            self.assertEqual([a['type'] for a in turn.actions], [a['type'] for a in actions], (actions, gate))

    def test_g_the_same_turn_without_an_approval_is_closed(self):
        turn = self.finish([], None)
        self.assertEqual(turn.reply, FC.closed_words('he'))             # the control: it IS the approval that keeps it open
        self.assertTrue(any(a['type'] == 'edit_requirements' for a in turn.actions))


class H_AFairReaskAfterAReopen(unittest.TestCase):
    """Review of #775, follow-up 1: `reopened(x)` compared the brief at the START of this turn with its end, not with what it held when x was
    last asked. content_only answered "no" at T5, the personal-data button at T7: the fair re-ask of content_only at T8 was closed."""

    def ask_again(self, snapshot):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='שאלה',
                                  interpretation={'asked': ['content_only'], **({'fc_stated': snapshot} if snapshot is not None else {})})
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='שאלה אחרת',
                                  interpretation={'asked': ['personal_data'], 'fc_stated': {'content_only': FC.stamp('no')}})
            brief = d.start('אתר לעסק שלי', d.GUIDED)
            brief.fields['content_only'] = {'value': 'no', 'source': 'answer'}         # answered at T5
            brief.fields['personal_data'] = {'value': 'yes', 'source': 'answer'}       # the button of T7
            now = {'content_only': 'no', 'personal_data': 'yes'}
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'האם האתר רק מציג תוכן?')
                turn.asked_in_words = ['content_only']
                turn.brief_row = type('Row', (), {'brief': brief, 'revision': 8, 'assets': {}})()
                with self.assertLogs('omni_prod', 'ERROR') as logs:
                    logging.getLogger('omni_prod').error('probe')
                    sup._fc_finish(PROJECT, turn, 'he', 'כן', 8, now)       # nothing changed at T8 itself: stated_before == stated_now
            finally:
                FC.leave(token)
        return turn, '\n'.join(logs.output)

    def test_h_a_question_asked_before_an_answer_that_has_since_changed_is_a_fair_reask(self):
        turn, log = self.ask_again({})            # at T4 nothing was stated; since then content_only and personal_data were
        self.assertNotIn('FC_REPEAT_CLOSED', log)
        self.assertNotEqual(turn.reply, FC.closed_words('he'))
        self.assertEqual(turn.asked_in_words, ['content_only'])

    def test_h_the_same_question_with_nothing_changed_since_it_was_asked_is_still_closed(self):
        turn, log = self.ask_again({'content_only': FC.stamp('no'), 'personal_data': FC.stamp('yes')})
        self.assertIn('FC_REPEAT_CLOSED', log)
        self.assertEqual(turn.reply, FC.closed_words('he'))

    def test_h_a_reply_stored_before_the_record_existed_falls_back_to_the_start_of_the_turn(self):
        turn, log = self.ask_again(None)
        self.assertIn('FC_REPEAT_CLOSED', log)


class C_TheCapOfTheConversation(unittest.TestCase):
    def test_c_the_cap_is_checked_before_each_call_and_the_conversation_falls_back_closed(self):
        model = FakeModel(natural, cost=str(FC.WRITER_CALL_MAX_USD))        # every call costs the most it may
        turns, _sup, metas = drive(['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא', 'תחליטו אתם', 'מה זאת אומרת', 'כן', 'לא',
                                    'תחליטו אתם', 'כן', 'לא', 'ועכשיו?'], writer=model)
        n_allowed = int(FC.WRITER_CONVERSATION_CAP_USD / FC.WRITER_CALL_MAX_USD)
        self.assertEqual(len(model.calls), n_allowed)                       # never a call that could pass the cap
        self.assertLessEqual(spent(metas), FC.WRITER_CONVERSATION_CAP_USD)
        later = turns[n_allowed:]
        self.assertTrue(later)
        for t in later:
            self.assertFalse(t.reply.startswith('הבנתי, תודה.'), t.reply)    # the fixed words
            self.assertLessEqual(FC.question_count(t.reply), 1)
        for t in turns[:n_allowed]:
            self.assertNotIn(FC.GREETING['he'], t.reply)

    def test_c_the_bound_told_to_the_writer_is_what_is_left_when_less_than_a_call(self):
        seen = []

        def writer(system, user, max_cost):
            seen.append(max_cost)
            return env_json('היי, ספרו לי מה תרצו ליצור?', agent.SUBJECT_ID), '0.001'
        stored = [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': str(FC.WRITER_CONVERSATION_CAP_USD - Decimal('0.02'))}}}]
        FC.compose_reply(writer, {'mode': 'reply', 'ask': None}, stored, lang='he', ask_id=None)
        self.assertEqual(seen, [Decimal('0.02')])

    def test_c_the_owner_flag_off_and_other_accounts_make_no_call(self):
        model = FakeModel(natural)
        drive(['אני רוצה אתר לעסק שלי'], writer=model, flag=None)
        drive(['אני רוצה אתר לעסק שלי'], writer=model, flag='off')
        drive(['אני רוצה אתר לעסק שלי'], writer=model, account='usr_not_the_owner')
        self.assertEqual(model.calls, [])


class FakeService:
    """The reservation service the adapter talks to: reserve / mark_enqueued / release / get, as tests/test_intake_worker_route.py."""

    def __init__(self, *, final=None, reserve_exc=None):
        self.final, self.reserve_exc = final, reserve_exc
        self.reserved, self.enqueued, self.released = [], [], []

    def reserve(self, **kw):
        if self.reserve_exc:
            raise self.reserve_exc
        self.reserved.append(kw)
        return B.Reservation('irs_w1', kw['idempotency_key'], kw['account_id'], kw['project_id'], kw['lane'], None, kw['quote_'].amount_usd, B.RESERVED)

    def mark_enqueued(self, rid):
        self.enqueued.append(rid)

    def counted(self, scope, cur=None):             # what intake_mode() reads for another account: nothing spent yet
        return Decimal('0')

    def open_held(self, scope):
        return Decimal('0')

    def release(self, rid, *, reason):
        self.released.append((rid, reason))
        return True

    def get(self, rid, account_id=None):
        return self.final or B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'), B.EXECUTING)


def settled(actual='0.0021', raw=None, state=B.SETTLED, cost_state=B.ESTIMATED, ok=True):
    return B.Reservation('irs_w1', 'k', 'a', 'p', 'production', None, Decimal('0.004'), state, cost_state,
                         None if actual is None else Decimal(actual), None, None, 'gemini', 'gemini-3.1-flash-lite',
                         {'ok': ok, 'raw': raw if raw is not None else {'reply': 'היי', 'asks': None}})


def adapter(svc, wait=1.0, caps=None):
    ticks = iter([0.0] + [0.1 * i for i in range(1, 300)])
    return FW.ReservedFreeWriter(svc, lambda rid: None, account_id='acct', project_id='p', request_key='rk',
                                 caps=caps or B.Caps(Decimal('50'), Decimal('50')), wait_seconds=wait, sleep=lambda s: None,
                                 clock=lambda: next(ticks))


def adapter_with(svc, request_key):
    ticks = iter([0.0] + [0.1 * i for i in range(1, 300)])
    return FW.ReservedFreeWriter(svc, lambda rid: None, account_id='acct', project_id='p',
                                 request_key=request_key, caps=B.Caps(Decimal('50'), Decimal('50')), wait_seconds=1.0, sleep=lambda s: None,
                                 clock=lambda: next(ticks))


class P_TheProductionAdapter(unittest.TestCase):
    """No new provider, no schema, no booking type: the call is an intake reservation of the existing route (task 'conversation'), the
    worker settles it and the cost is read from the settled row -- the same row the cost report shows."""

    def test_p_a_settled_reservation_returns_the_models_json_and_its_cost(self):
        svc = FakeService(final=settled())
        text, cost = adapter(svc)(FC.WRITER_SYSTEM, '{"mode": "reply"}', Decimal('0.05'))
        self.assertEqual((json.loads(text), cost), ({'reply': 'היי', 'asks': None}, '0.0021'))
        self.assertEqual(svc.enqueued, ['irs_w1'])
        r = svc.reserved[0]
        self.assertEqual(r['payload']['task'], 'conversation')
        self.assertEqual(r['quote_'].envelope['task'], 'conversation')
        self.assertEqual(r['payload']['max_tokens'], FC.WRITER_MAX_TOKENS)
        self.assertEqual(r['payload']['system'], FC.WRITER_SYSTEM)
        self.assertTrue(r['idempotency_key'].startswith('intake:acct:p:fw:rk:'))
        self.assertEqual(r['lane'], B.PRODUCTION)

    def test_p_the_real_quote_of_a_call_is_far_under_the_bound(self):
        user = json.dumps({'x': 'א' * 3500}, ensure_ascii=False)
        quote = B.quote(system=FC.WRITER_SYSTEM, user=user, max_tokens=FC.WRITER_MAX_TOKENS, task='conversation')
        self.assertLess(quote.amount_usd, FC.WRITER_CALL_MAX_USD / 5)
        profile = agent.venice_profile()
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_PROVIDER': 'venice'}):
            sonnet = B.quote(system=FC.WRITER_SYSTEM, user=user, max_tokens=FC.WRITER_MAX_TOKENS, task='conversation', venice_profile=profile)
        self.assertLess(sonnet.amount_usd, FC.WRITER_CALL_MAX_USD)       # even the Sonnet profile's worst case fits one call

    def test_p_a_quote_above_the_bound_is_refused_before_anything_is_reserved(self):
        svc = FakeService(final=settled())
        with self.assertRaises(FW.WriterRefused):
            adapter(svc)(FC.WRITER_SYSTEM, '{}', Decimal('0.0000001'))
        self.assertEqual(svc.reserved, [])

    def test_p_every_other_outcome_raises_so_that_the_worst_case_is_counted(self):
        cases = {'unsettled': FakeService(final=None), 'released': FakeService(final=settled(state=B.RELEASED)),
                 'unknown': FakeService(final=settled(state=B.UNKNOWN, actual=None)), 'failed call': FakeService(final=settled(ok=False)),
                 'cost unknown': FakeService(final=settled(actual=None)),
                 'budget': FakeService(reserve_exc=B.BudgetExceeded('project:a:p', 'budget', Decimal('1'), Decimal('1'), Decimal('1'))),
                 'db': FakeService(reserve_exc=RuntimeError('db down'))}
        for name, svc in cases.items():
            with self.assertRaises(FW.WriterRefused, msg=name):
                adapter(svc, wait=0.5)(FC.WRITER_SYSTEM, '{}', Decimal('0.05'))
        with mock.patch.object(B, 'quote', side_effect=B.QuoteUnavailable('no price')), self.assertRaises(FW.WriterRefused):
            adapter(FakeService())(FC.WRITER_SYSTEM, '{}', Decimal('0.05'))

    def test_p_a_queue_that_is_down_gives_the_money_back(self):
        svc = FakeService(final=settled())

        def down(rid):
            raise ConnectionError('redis down')
        writer = FW.ReservedFreeWriter(svc, down, account_id='acct', project_id='p', request_key='rk', caps=B.Caps(Decimal('50')), wait_seconds=0.5,
                                       sleep=lambda s: None)
        with self.assertRaises(FW.WriterRefused):
            writer(FC.WRITER_SYSTEM, '{}', Decimal('0.05'))
        self.assertEqual(len(svc.released), 1)

    def test_p_the_supervisor_builds_it_for_the_owner_only_and_with_the_owners_safety_caps(self):
        from omni_prod.conversation import supervisor as S
        svc = FakeService(final=settled(raw={'reply': 'היי, ספרו לי מה תרצו ליצור?', 'asks': agent.SUBJECT_ID}))
        with T._env('owner', OMNI_INTAKE_AGENT='1', **MODEL_ON):
            sup = S.ConversationSupervisor(briefs=R._Supervisor(H.ScriptedModel()).briefs, store=R._Supervisor(H.ScriptedModel()).store,
                                           reservations=svc, enqueue=lambda rid: None)
            token = FC.enter(OWNER_ACCOUNT_ID)
            acct = S._TURN_ACCOUNT.set(OWNER_ACCOUNT_ID)
            try:
                writer = sup._fc_writer(PROJECT, 'rk_turn_1')
            finally:
                S._TURN_ACCOUNT.reset(acct)
                FC.leave(token)
            self.assertIsInstance(writer, FW.ReservedFreeWriter)
            self.assertEqual(writer.caps.project_usd, B.OWNER_INTAKE_SAFETY_USD)
            self.assertEqual(writer.request_key, 'rk_turn_1')           # the turn's own key (BL-2)
            other = S._TURN_ACCOUNT.set('usr_not_the_owner')
            token = FC.enter('usr_not_the_owner')
            try:
                self.assertIsNone(sup._fc_writer(PROJECT))                # another account: no writer, whatever the flag says
            finally:
                FC.leave(token)
                S._TURN_ACCOUNT.reset(other)
        with T._env(None):
            token = FC.enter(OWNER_ACCOUNT_ID)
            acct = S._TURN_ACCOUNT.set(OWNER_ACCOUNT_ID)
            try:
                self.assertIsNone(sup._fc_writer(PROJECT))                # flag off: none
            finally:
                S._TURN_ACCOUNT.reset(acct)
                FC.leave(token)


class Q_TheOwnersFirstRun(unittest.TestCase):
    """The owner's first run of the model writer (2026-12-16 17:21-17:22, a bare greeting "מה קורה" twice, production flag `owner`): turn 1 answered
    "הסוכן לא הספיק לענות הפעם (העומס אצל ספק המודל)", turn 2 "לא זיהיתי שינוי מההודעה הקודמת". ROOT CAUSE (code, reproduced here): the
    greeting's lane is `deterministic` ("greeting: no model needed": complexity LOW and no qualified low-risk lane), so NO model is asked and no
    reservation exists; the branch `elif listening and OMNI_INTAKE_MODEL == '1' and not answers and interp is not None` took that for "the model
    did not answer in time", said so, cleared the question and logged INTAKE_MODEL_FALLBACK kind=unavailable reservation=None. The writer was
    then handed no open question and the failure text as its draft, and its natural reply (a question) was refused ("a question while none is
    open", then "not exactly one question" on the rephrase text of turn 2). Not the 8 s wait, the budget or a key: the interpretation never
    reserved anything on this lane, and the two keys differ (`intake:<acct>:<proj>:<request_key>:<digest>` and `...:fw:<request_key>:writer`)."""
    ENV = {'OMNI_INTAKE_MODEL': '1'}

    def run_two(self, writer, account=OWNER_ACCOUNT_ID, **env):
        with self.assertLogs('omni_prod', 'ERROR') as logs:
            logging.getLogger('omni_prod').error('probe')
            turns, sup, metas = drive(['מה קורה', 'מה קורה'], writer=writer, account=account, **{**self.ENV, **env})
        return turns, metas, '\n'.join(logs.output)

    def test_q_a_greeting_gets_the_models_words_and_the_opener_not_a_false_failure(self):
        seen = []

        def model(n, state):
            seen.append(state)
            return env_json('היי! מה קורה? ספרו לי מה אתם רוצים ליצור, ולמי זה מיועד?' if n == 0 else 'שמח שחזרתם. על מה האתר שאתם רוצים לבנות?', state['ask']['id'])
        turns, metas, log = self.run_two(FakeModel(model))
        self.assertNotIn('INTAKE_MODEL_FALLBACK', log)
        self.assertNotIn('class=', log)                                   # nothing refused
        for t in turns:
            self.assertNotIn('הסוכן לא הספיק', t.reply)
            self.assertNotIn('לא זיהיתי שינוי', t.reply)
            self.assertEqual(FC.asks_count(t.reply), 1, t.reply)
        self.assertEqual([m['ask']['id'] for m in seen], [agent.SUBJECT_ID, agent.SUBJECT_ID])      # the layer holds the opener open, both times
        self.assertEqual(asked_ids(metas), [agent.SUBJECT_ID, agent.SUBJECT_ID])
        self.assertTrue(all(m['fc_call']['state'] == 'made' for m in metas))

    def test_q_the_fixed_words_are_the_opener_too_when_there_is_no_writer(self):
        turns, _metas, log = self.run_two(None)
        self.assertNotIn('INTAKE_MODEL_FALLBACK', log)
        self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']), turns[0].reply)
        self.assertIn(FC.OPEN_QUESTION['he'], turns[0].reply)
        self.assertNotIn('הסוכן לא הספיק', turns[1].reply)
        self.assertNotEqual(turns[1].reply, FC.closed_words('he'))

    def test_q_a_third_greeting_is_a_loop_and_closes_loudly_as_before(self):
        with self.assertLogs('omni_prod', 'ERROR') as logs:
            logging.getLogger('omni_prod').error('probe')
            turns, _sup, _metas = drive(['מה קורה'] * 3, writer=None, **self.ENV)
        self.assertEqual(turns[2].reply, FC.closed_words('he'))
        self.assertIn('FC_REPEAT_CLOSED', '\n'.join(logs.output))
        self.assertNotEqual(turns[1].reply, FC.closed_words('he'))        # the second greeting is a fair re-ask, the third is the loop

    def test_q_another_account_keeps_the_old_text_byte_for_byte(self):
        """Outside the flagged turn the branch is untouched (an older behaviour of every account, reported, not changed here)."""
        turns, _sup, _metas = drive(['מה קורה'], writer=None, account='usr_not_the_owner', flag='off', **self.ENV)
        self.assertIn('הסוכן לא הספיק לענות הפעם', turns[0].reply)

    def test_q_a_thin_brief_with_nothing_open_holds_the_opener_open_and_the_model_words_it(self):
        from omni_prod.conversation.supervisor import Turn
        for reply, shown in ((env_json('היי! על מה האתר שאתם רוצים לבנות?', agent.SUBJECT_ID), True),
                             (env_json('מה אתם רוצים ליצור? ולמי זה מיועד? ומה הצבע?', agent.SUBJECT_ID), False)):
            with T._env('owner', OMNI_INTAKE_AGENT='1'):
                sup = R._Supervisor(H.ScriptedModel())
                sup.free_writer = FakeModel(lambda n, state, r=reply: r if n else env_json('היי, איך אפשר לעזור היום?', None))      # a first reply that differs (SF-4)
                t0 = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='תודה', lang='he')
                token = FC.enter(OWNER_ACCOUNT_ID)
                try:
                    turn = Turn('requirements', 'he', 'קיבלתי.', None, [])
                    turn.brief_row = t0.brief_row
                    with self.assertLogs('omni_prod', 'ERROR'):
                        logging.getLogger('omni_prod').error('probe')
                        sup._fc_finish(PROJECT, turn, 'he', 'תודה', None, None)
                finally:
                    FC.leave(token)
            self.assertEqual(list(getattr(turn, 'asked_in_words', None) or ()), [agent.SUBJECT_ID] if shown else [], reply)
            self.assertEqual(FC.asks_count(turn.reply) == 1, shown, turn.reply)

    def test_q_a_pleasantry_beside_the_real_question_is_not_a_second_question(self):
        out = FC.check_words(env_json('היי! מה קורה? ספרו לי מה אתם רוצים ליצור?', agent.SUBJECT_ID), lang='he', mode='reply', ask_id=agent.SUBJECT_ID,
                             meaning=FC.open_question('he'), open_ended=True)
        self.assertIsNotNone(out.text, out.problems)
        self.assertEqual(FC.asks_count(out.text), 1)
        self.assertEqual(FC.asks_count('מה קורה? מה נשמע?'), 0)
        self.assertEqual(FC.asks_count('מה שם העסק ומה מספר הטלפון?'), 2)         # a real second question still counts
        tag = FC.check_words(env_json('הבנתי, תודה. אז מה דעתכם?', agent.SUBJECT_ID), lang='he', mode='reply', ask_id=agent.SUBJECT_ID, meaning=FC.open_question('he'), open_ended=True)
        self.assertIsNone(tag.text)                                          # an open opener is still about the goal

    def test_q_a_refusal_is_logged_by_class_with_a_count_and_never_the_text(self):
        model = FakeModel(lambda n, state: env_json('אוסיף התחברות ותשלום. ' + state['ask']['meaning'], state['ask']['id']))
        with self.assertLogs('omni_prod', 'ERROR') as logs:
            logging.getLogger('omni_prod').error('probe')
            turns, _sup, metas = drive(['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן'], writer=model)
        refused = [line for line in logs.output if 'FC_WRITER_REFUSED' in line]
        self.assertEqual(len(refused), 3)
        self.assertTrue(all('class=sensitive' in line for line in refused), refused)
        self.assertIn('refusals_in_conversation=3', refused[-1])
        self.assertFalse(any('התחברות' in line for line in logs.output))      # never the model's words
        self.assertEqual([m['fc_call']['refusals'] for m in metas], [1, 2, 3])
        self.assertEqual([m['fc_call']['refused'] for m in metas], ['sensitive'] * 3)
        self.assertEqual(spent(metas), Decimal('0.009'))                      # a refused call is paid and counted


class IdempotentService(FakeService):
    """A reservation service that honours the idempotency key as the real one does: the same key is the same reservation."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.by_key = {}

    def reserve(self, **kw):
        key = kw['idempotency_key']
        if key in self.by_key:
            return self.by_key[key]
        r = super().reserve(**kw)
        self.by_key[key] = B.Reservation(r.id, key, r.account_id, r.project_id, r.lane, None, r.quoted_usd, B.SETTLED, B.ESTIMATED,
                                         Decimal('0.0021'), None, None, 'gemini', 'gemini-3.1-flash-lite', {'ok': True, 'raw': {'reply': 'היי', 'asks': None}})
        return r


class R_ReviewOf778(unittest.TestCase):
    """The review of #778 at 1e28c459 (CHANGES-REQUIRED): each finding reproduced from its description, with its test."""

    # ---- BL-1: no call unless the interpretation itself would pay
    def writer_for(self, env, *, account=OWNER_ACCOUNT_ID, flag='owner'):
        from omni_prod.conversation import supervisor as S
        svc = FakeService(final=settled())
        with T._env(flag, OMNI_INTAKE_AGENT='1', **env):
            sup = S.ConversationSupervisor(briefs=R._Supervisor(H.ScriptedModel()).briefs, store=R._Supervisor(H.ScriptedModel()).store,
                                           reservations=svc, enqueue=lambda rid: None)
            token, acct = FC.enter(account), S._TURN_ACCOUNT.set(account)
            try:
                return sup._fc_writer(PROJECT, 'rk')
            finally:
                S._TURN_ACCOUNT.reset(acct)
                FC.leave(token)

    def test_bl1_the_writer_pays_only_when_the_interpretation_would(self):
        self.assertIsNotNone(self.writer_for(MODEL_ON))
        for name, env in (('model switch off', {**MODEL_ON, 'OMNI_INTAKE_MODEL': '0'}), ('model switch unset', {k: v for k, v in MODEL_ON.items() if k != 'OMNI_INTAKE_MODEL'}),
                          ('no project budget', {**MODEL_ON, 'OMNI_INTAKE_MODEL_BUDGET_USD': '0'}), ('no daily budget', {**MODEL_ON, 'OMNI_INTAKE_DAILY_BUDGET_USD': '0'}),
                          ('daily budget unset', {k: v for k, v in MODEL_ON.items() if k != 'OMNI_INTAKE_DAILY_BUDGET_USD'}),
                          ('no worker route', {**MODEL_ON, 'OMNI_INTAKE_VIA_WORKER': '0'})):
            self.assertIsNone(self.writer_for(env), name)
        self.assertIsNone(self.writer_for(MODEL_ON, account='usr_not_the_owner'))
        self.assertIsNone(self.writer_for(MODEL_ON, flag=None))
        self.assertIsNone(self.writer_for(MODEL_ON, flag='off'))

    # ---- BL-2: the turn's key is the writer's key
    def test_bl2_a_resent_turn_is_one_reservation_and_one_call(self):
        svc = IdempotentService(final=settled())
        first = adapter_with(svc, 'rk_turn')
        second = adapter_with(svc, 'rk_turn')                    # the client sends the same key again: a new writer object, a new state
        a = first(FC.WRITER_SYSTEM, '{"mode": "reply", "customer_message": "a"}', Decimal('0.05'))
        b = second(FC.WRITER_SYSTEM, '{"mode": "reply", "customer_message": "a", "conversation": [1]}', Decimal('0.05'))
        self.assertEqual(a, b)
        self.assertEqual(len(svc.by_key), 1)
        self.assertEqual(svc.enqueued, ['irs_w1'])                 # ONE queued job, ONE paid call
        self.assertEqual(first._key('x'), second._key('y'))
        other = adapter_with(svc, 'rk_other_turn')
        self.assertNotEqual(first._key('x'), other._key('x'))
        self.assertNotEqual(adapter_with(svc, None)._key('x'), adapter_with(svc, None)._key('x'))       # no key: never a shared one

    def test_bl2_the_turns_own_request_key_reaches_the_writer(self):
        seen = []

        def capture(project_id, request_key=None):
            seen.append(request_key)
            return None
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            with mock.patch.object(sup, '_fc_writer', side_effect=capture):
                sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אתר לעסק שלי', lang='he', request_key='rk_turn_77')
        self.assertEqual(seen, ['rk_turn_77'])

    def test_sf_an_english_word_in_front_of_a_hebrew_reply_is_refused_unless_the_customer_used_it(self):
        self.assertIsNone(FC.check_words(env_json('Sure! כתבו לי מה לשנות.'), lang='he', mode='reply', ask_id=None).text)
        self.assertIsNotNone(FC.check_words(env_json('הבנתי, האתר של WhatsApp. כתבו לי מה לשנות.'), lang='he', mode='reply', ask_id=None, known='כפתור WhatsApp').text)

    # ---- BL-4: the sensitive-guess guard
    GUESSES = (('הטופס ישמור את הפרטים של המבקרים.', 'אין שמירה של שום דבר'),
               ('האתר ישמור שם, טלפון ומייל של כל מי שפונה.', ''),
               ('נוסיף כניסה למשתמשים ואזור אישי.', ''),
               ('נוסיף עגלת קניות ואפשרות לשלם באתר.', ''),
               ('אוסיף התחברות עם סיסמה, זה לא מסובך.', 'בלי התחברות'))

    def test_bl4_the_five_reviewed_guesses_never_reach_the_customer(self):
        for sentence, known in self.GUESSES:
            out = FC.check_words(env_json(sentence + ' כתבו לי מה לשנות.'), lang='he', mode='reply', ask_id=None, known=known)
            self.assertIsNone(out.text, sentence)
            self.assertIn('guesses a sensitive fact', out.problems[0], sentence)

    def test_bl4_a_stray_no_does_not_switch_the_check_off_and_a_real_negation_does_not_trip_it(self):
        self.assertEqual(FC.sensitive_additions('אוסיף התחברות עם סיסמה, זה לא מסובך'), {'login'})
        for fine in ('אין התחברות ואין תשלום באתר', 'לכן לא יישמרו פרטים אישיים של מבקרים', 'בלי הרשמה, התחברות או תשלום', 'האם לשמור פרטים אישיים?'):
            self.assertEqual(FC.sensitive_additions(fine), set(), fine)
        out = FC.check_words(env_json('הבנתי: בלי הרשמה, התחברות או תשלום. כתבו לי מה עוד.'), lang='he', mode='reply', ask_id=None,
                             known='בלי הרשמה ובלי התחברות ובלי תשלום')
        self.assertIsNotNone(out.text, out.problems)

    def test_bl4_a_summary_lead_in_never_mentions_a_sensitive_topic(self):
        out = FC.check_words(env_json('קראתי הכול. האתר ישמור את הפרטים של המבקרים, עברו על הסיכום.'), lang='he', mode='lead_in', ask_id=None, has_button=True,
                             draft='האתר שומר את מה שהמבקרים ממלאים בטופס: שם, טלפון, הודעה.', known='טופס עם שם וטלפון')
        self.assertIsNone(out.text)

    # ---- SF-1: a read error is no call
    def test_sf1_an_unreadable_store_makes_no_call_and_says_so(self):
        from omni_prod import discovery as d
        from omni_prod.conversation.supervisor import Turn
        model = FakeModel(natural)
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.free_writer = model
            t0 = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אתר לעסק שלי', lang='he')
            model.calls.clear()

            def boom(*a, **k):
                raise ConnectionError('db down')
            sup.store.messages_for = boom
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'מה שם העסק? (כי הוא יופיע בעמוד.)', None, [d.BY_ID['phone']] if 'phone' in d.BY_ID else [])
                turn.brief_row = t0.brief_row
                with self.assertLogs('omni_prod', 'ERROR') as logs:
                    sup._fc_finish(PROJECT, turn, 'he', 'כן', None, None)
            finally:
                FC.leave(token)
        self.assertEqual(model.calls, [])
        self.assertTrue(any('FC_MESSAGES_UNREADABLE' in line for line in logs.output))

    # ---- SF-2: the wide claims, Arabic too
    CLAIMS = ('המשחק ייבנה בלי סאונד ובלי מוזיקה.', 'את המוזיקה נשאיר בחוץ הפעם.', 'תלת מימד זה מעבר למה שאנחנו עושים.', 'המשחק יהיה שקט לגמרי.',
              'لا يمكننا بناء الصوت أو الموسيقى في هذه اللعبة.', 'الموسيقى خارج ما نقدمه.', 'The game will be built without sound or music.')

    def test_sf2_a_capability_statement_about_sound_music_or_3d_is_dropped(self):
        for claim in self.CLAIMS:
            lang = 'ar' if re.search('[\u0600-\u06ff]', claim) else ('en' if claim.isascii() else 'he')
            keep = {'he': 'כתבו לי מה לשנות.', 'ar': 'اكتبوا لي ما تريدون تغييره.', 'en': 'Write me what to change.'}[lang]
            out = FC.check_words(env_json(claim + ' ' + keep), lang=lang, mode='reply', ask_id=None)
            self.assertEqual(out.dropped, 1, claim)
            self.assertNotIn(claim, out.text or '', claim)

    def test_sf2_what_the_gate_found_and_what_the_customer_asked_for_is_not_a_claim(self):
        self.assertEqual(FC.writer_claims('המשחק ייבנה בלי סאונד.', found=('sound',)), [])
        self.assertEqual(FC.writer_claims('הבנתי, בלי מוזיקה.', known='אני רוצה משחק בלי מוזיקה'), [])
        self.assertEqual(FC.writer_claims('הסאונד לא יהיה חזק מדי.'), [])
        self.assertEqual(FC.writer_claims('המשחק יכלול סאונד ומוזיקה.'), [])

    # ---- SF-3: one question
    def test_sf3_two_questions_in_one_sentence_or_by_other_means_are_refused(self):
        for text in ('מה שם העסק ומה מספר הטלפון שלכם?', 'ספרו לי גם מה כתובת המייל שלכם. ומה שם העסק?', 'עוד פרט: 1) שם העסק 2) הטלפון שלכם?',
                     'מה שם העסק? ספרו לי גם על הטלפון.'):
            out = FC.check_words(env_json(text), lang='he', mode='reply', ask_id='business_name', meaning='מה שם העסק שלכם?')
            self.assertIsNone(out.text, text)
        self.assertEqual(FC.asks_count('מה שם העסק ומה מספר הטלפון שלכם?'), 2)
        self.assertEqual(FC.asks_count('מה אתם רוצים ליצור, ולמי זה מיועד?'), 1)       # the opening is ONE question
        self.assertEqual(FC.asks_count('כתבו לי מה לשנות.'), 0)                         # a next step is not a question

    # ---- SF-4: it asks what the layer holds open
    def test_sf4_a_question_about_something_else_is_refused(self):
        meaning = 'מה שם העסק שלכם?'
        off = FC.check_words(env_json('הבנתי. איזה צבע אתם הכי אוהבים?', 'business_name'), lang='he', mode='reply', ask_id='business_name', meaning=meaning)
        self.assertIsNone(off.text)
        self.assertIn('not the one the layer holds open', off.problems[0])
        ok = FC.check_words(env_json('הבנתי, תודה. איך קוראים לעסק שלכם?', 'business_name'), lang='he', mode='reply', ask_id='business_name', meaning=meaning)
        self.assertIsNotNone(ok.text, ok.problems)
        again = FC.check_words(env_json('הבנתי. איך קוראים לעסק שלכם?', 'phone'), lang='he', mode='reply', ask_id='phone', meaning='מה מספר הטלפון שלכם?')
        self.assertIsNone(again.text)                              # a reworded repeat of another question is not THE open one

    # ---- SF-5: no false price or status in a lead-in
    def test_sf5_a_lead_in_with_a_price_or_a_status_is_refused(self):
        for bad in ('המחיר יהיה 10 שקלים בלבד, עברו על הסיכום.', 'אישרתם כבר, הבנייה התחילה, עברו על הסיכום.', 'זה יעלה כמה שקלים, עברו על הסיכום.',
                    'The price is low, please go over the summary.'):
            out = FC.check_words(env_json(bad), lang='he' if not bad.isascii() else 'en', mode='lead_in', ask_id=None, has_button=True)
            self.assertIsNone(out.text, bad)
        good = FC.check_words(env_json('קראתי את הבריף ואספתי הכול. עברו על הסיכום ואם זה נכון לחצו על הכפתור.'), lang='he', mode='lead_in', ask_id=None, has_button=True)
        self.assertIsNotNone(good.text, good.problems)

    # ---- SF-6: Arabic
    def test_sf6_an_arabic_statement_with_a_next_step_is_accepted_and_the_step_is_added_once(self):
        ok = FC.check_words(env_json('فهمت طلبكم. اكتبوا لي ما تريدون تغييره.'), lang='ar', mode='reply', ask_id=None)
        self.assertIsNotNone(ok.text, ok.problems)
        self.assertTrue(FC.ends_with_a_step('فهمت. اكتبوا لي ما تريدون.', asks=False, has_button=False))
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.free_writer = None
            replies = [sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='ar').reply
                       for m in ('أريد موقعا لمشروعي', 'مخبز في حيفا', 'نعم')]
        for r in replies:
            self.assertLessEqual(r.count(FC.next_step('ar')), 1, r)

    # ---- the nits
    def test_nits_a_closing_that_does_not_say_it_is_closed_and_a_hostile_asks_are_refused(self):
        self.assertIsNone(FC.check_words(env_json('תודה רבה על הסבלנות, כתבו לי מה לשנות.'), lang='he', mode='closing', ask_id=None).text)
        self.assertIsNotNone(FC.check_words(env_json('אני עוצר כאן ולא שואל שוב, כתבו לי מה לשנות.'), lang='he', mode='closing', ask_id=None).text)
        out = FC.check_words(env_json('היי', 'x' * 400 + '\n<script>'), lang='he', mode='reply', ask_id=None)
        self.assertIsNone(out.text)
        self.assertLessEqual(len(out.problems[0]), 90)
        self.assertNotIn('<', out.problems[0])
        self.assertNotIn('\n', out.problems[0])


def drive_lang(lines, lang, *, writer, account=OWNER_ACCOUNT_ID, flag='owner', **env):
    env = {'OMNI_INTAKE_AGENT': '1', **env}
    with T._env(flag, **env):
        sup = R._Supervisor(H.ScriptedModel())
        sup.free_writer = writer
        turns = [sup.turn(project_id=PROJECT, account_id=account, message=m, lang=lang) for m in lines]
    metas = [m.get('interpretation') or {} for m in sup.store.messages_for(PROJECT, limit=500) if m['role'] == 'assistant']
    return turns, sup, metas


class S_ReviewOf782(unittest.TestCase):
    """The review of #782 at 311d8169 (BL-1, BL-2, SF-1..SF-4), the reviewer's probes as scripted tests."""

    AFTER_A_BRIEF = (('he', 'אני רוצה אתר למספרה בחיפה', 'היי'), ('he', 'אני רוצה אתר למספרה בחיפה', 'מה קורה'),
                     ('he', 'אני רוצה אתר למספרה בחיפה', 'תודה'), ('en', 'I want a website for a barbershop in Haifa', 'hi'),
                     ('ar', 'أريد موقعا لصالون حلاقة في حيفا', 'مرحبا'))

    def test_s_a_greeting_or_thanks_after_a_brief_never_reopens_the_opener(self):
        for lang, brief, line in self.AFTER_A_BRIEF:
            for env in ({}, {'OMNI_INTAKE_MODEL': '1'}):
                for writer in (None, FakeModel(natural)):
                    with self.subTest(lang=lang, line=line, env=env, writer=writer is not None):
                        turns, _sup, metas = drive_lang([brief, line], lang, writer=writer, **env)
                        self.assertNotIn(agent.SUBJECT_ID, asked_ids(metas[1:]))
                        self.assertNotIn(FC.OPEN_QUESTION[lang], turns[1].reply)

    def test_s_a_second_ordinary_turn_with_the_model_switch_never_asks_the_opener(self):
        turns, _sup, metas = drive_lang(['אני רוצה אתר למספרה בחיפה', 'יש לנו שלושה ספרים', 'יש לנו שלושה ספרים'], 'he', writer=None, OMNI_INTAKE_MODEL='1')
        self.assertEqual(asked_ids(metas[1:]).count(agent.SUBJECT_ID), 0)
        self.assertNotIn(FC.OPEN_QUESTION['he'], '\n'.join(t.reply for t in turns[1:]))

    def test_s_the_subject_is_named_by_one_definition(self):
        sup = R._Supervisor(H.ScriptedModel())

        class Brief:
            def __init__(self, source):
                self.fields = {'goal': {'source': source, 'value': 'x'}}
        for source, expect in (('default', False), ('answer', True), ('message', True)):
            self.assertEqual(sup._fc_subject_named('prj_none', Brief(source), ''), expect, source)       # a stated field or an answer counts; a default does not
        self.assertFalse(sup._fc_subject_named('prj_none', Brief('default'), 'מה קורה'))                 # a pleasantry names nothing
        self.assertTrue(sup._fc_subject_named('prj_none', Brief('default'), 'אני רוצה אתר למספרה בחיפה'))

    def test_s_the_opener_is_asked_twice_at_most(self):
        with self.assertLogs('omni_prod', 'ERROR'):
            logging.getLogger('omni_prod').error('probe')
            turns, _sup, metas = drive_lang(['מה קורה', 'מה נשמע', 'היי', 'תודה', 'שלום'], 'he', writer=None, OMNI_INTAKE_MODEL='1')
        self.assertLessEqual(sum(FC.OPEN_QUESTION['he'] in t.reply and 'שאלתי את זה כבר' not in t.reply for t in turns), 2)       # shown twice, then closed

    def test_s_a_blocked_turn_is_not_the_opener(self):
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.free_writer = FakeModel(lambda n, state: env_json('היי! על מה האתר שאתם רוצים לבנות?', agent.SUBJECT_ID) if n else env_json('היי, איך אפשר לעזור היום?', None))
            t0 = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='תודה', lang='he')
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'קיבלתי.', None, [])
                turn.brief_row, turn.blocked = t0.brief_row, ['3d']
                with self.assertLogs('omni_prod', 'ERROR'):
                    logging.getLogger('omni_prod').error('probe')
                    sup._fc_finish(PROJECT, turn, 'he', 'תודה', None, None)
            finally:
                FC.leave(token)
        self.assertEqual(list(getattr(turn, 'asked_in_words', None) or ()), [])
        self.assertNotIn('על מה האתר', turn.reply)      # the model's opener was not shown on a blocked turn

    def test_s_the_opener_cap_is_two(self):
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            sup.free_writer = FakeModel(lambda n, state: env_json('היי! על מה האתר שאתם רוצים לבנות?', agent.SUBJECT_ID) if n else env_json('היי, איך אפשר לעזור היום?', None))
            t0 = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='תודה', lang='he')       # the layer's own ask counts as the first
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='ספרו לי עוד.', interpretation={'asked': [agent.SUBJECT_ID]})
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'קיבלתי.', None, [])
                turn.brief_row = t0.brief_row
                with self.assertLogs('omni_prod', 'ERROR'):
                    logging.getLogger('omni_prod').error('probe')
                    sup._fc_finish(PROJECT, turn, 'he', 'תודה', None, None)
            finally:
                FC.leave(token)
        self.assertEqual(list(getattr(turn, 'asked_in_words', None) or ()), [])      # asked twice already: not a third time

    def test_s_the_same_model_words_twice_in_a_row_are_not_sent_again(self):
        turns, sup, metas = drive_lang(['תודה', 'תודה'], 'he', writer=FakeModel(lambda n, state: env_json('היי! על מה האתר שאתם רוצים לבנות?', agent.SUBJECT_ID)))
        self.assertTrue(turns[0].reply.startswith('היי! על מה האתר'))
        self.assertNotEqual(turns[1].reply.strip(), turns[0].reply.strip())
        self.assertTrue((metas[1].get('fc') or {}).get('same_as_last'), metas[1])

    def test_s_an_opener_that_asks_for_contact_data_or_a_name_is_refused(self):
        for text in ('מה קורה? איפה אתם גרים, בשביל האתר?', 'מה הטלפון שלכם בשביל האתר?', 'מה נשמע, ספרו לי מה שם העסק ומה הטלפון',
                     'מה כתובת המייל של העסק שלכם?', 'מה שם העסק שלכם בשביל האתר?', 'מה אתם רוצים ליצור, ושלחו לי גם את הטלפון שלכם?',
                     'ספרו לי מה אתם רוצים ליצור ואת הטלפון שלכם', 'ספרו לי מה אתם רוצים ליצור, ומה המייל שלכם',
                     'איזה צבע אתם רוצים לאתר?', 'מה התקציב של העסק שלכם?'):
            with self.subTest(text=text):
                out = FC.check_words(env_json(text, agent.SUBJECT_ID), lang='he', mode='reply', ask_id=agent.SUBJECT_ID, meaning=FC.open_question('he'), open_ended=True)
                self.assertIsNone(out.text, text)

    def test_s_an_opener_that_asks_what_to_build_or_for_whom_passes(self):
        for lang, text in (('he', 'היי! ספרו לי במילים שלכם: מה אתם רוצים ליצור, ולמי זה מיועד?'), ('he', 'מה תרצו שנבנה יחד?'),
                           ('he', 'על מה האתר שאתם רוצים לבנות?'), ('en', 'Tell me about it, who is it for?'), ('ar', 'ماذا تريدون أن تنشئوا؟')):
            with self.subTest(text=text):
                out = FC.check_words(env_json(text, agent.SUBJECT_ID), lang=lang, mode='reply', ask_id=agent.SUBJECT_ID, meaning=FC.open_question(lang), open_ended=True)
                self.assertIsNotNone(out.text, (text, out.problems))

    def test_s_end_to_end_an_address_is_never_taken_for_the_brief(self):
        bad = FakeModel(lambda n, state: env_json('מה קורה? איפה אתם גרים, בשביל האתר?', agent.SUBJECT_ID))
        turns, _sup, _metas = drive_lang(['מה קורה'], 'he', writer=bad, OMNI_INTAKE_MODEL='1')
        self.assertNotIn('איפה אתם גרים', turns[0].reply)

    def test_s_a_pleasantry_is_dropped_whole_or_not_at_all(self):
        self.assertEqual(FC.drop_smalltalk('היי! מה המצב של האתר הקיים שלכם?'), 'היי! מה המצב של האתר הקיים שלכם?')
        self.assertEqual(FC.drop_smalltalk('איך הולך העסק?'), 'איך הולך העסק?')
        self.assertEqual(FC.drop_smalltalk('מה קורה? ספרו לי מה אתם רוצים ליצור?'), 'ספרו לי מה אתם רוצים ליצור?')
        self.assertEqual(FC.drop_smalltalk('מה קורה, ספרו לי מה אתם רוצים ליצור?'), 'ספרו לי מה אתם רוצים ליצור?')

    def test_s_the_pleasantry_is_gone_from_the_shown_text_and_stays_in_a_closing(self):
        out = FC.check_words(env_json('היי! מה קורה? ספרו לי מה אתם רוצים ליצור?', agent.SUBJECT_ID), lang='he', mode='reply', ask_id=agent.SUBJECT_ID,
                             meaning=FC.open_question('he'), open_ended=True)
        self.assertIsNotNone(out.text)
        self.assertNotIn('מה קורה', out.text)
        self.assertFalse(out.cut)          # the pleasantry went whole, before the count: no question was cut
        closing = FC.check_words(env_json('מה קורה? אין בעיה, אני לא חוזר על השאלה. כתבו לי מה לשנות, או פתחו את המפרט ותקנו אותו שם.'), lang='he',
                                 mode='closing', ask_id=None, meaning='')
        self.assertIsNotNone(closing.text, closing.problems)
        self.assertIn('מה קורה', closing.text)          # a closing's words are not edited: nothing is cut out of it


class Z_Fuzz(unittest.TestCase):
    """>= 100 random conversations with a model that misbehaves at random, in the classes of the review of #778: two questions (by "?", inline,
    by an interrogative word), a repeated question, a tag question, false "cannot be built" statements, silent sensitive guesses, a false price or
    status in a summary lead-in, a question about something else, silence, noise, an exception, over-long and English replies. Each injected
    sentence is a marker: it must never reach the customer. Against a twin run WITHOUT a writer (the layer is the same), the buttons, the gate,
    the recorded questions and the intent are the layer's own on EVERY turn (the writer never closes and never records anything)."""
    CUSTOMER = ['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא', 'תחליטו אתם', 'מה זאת אומרת?', 'אין לי מושג', 'משחק כדורגל עם סאונד ומוזיקה',
                'בלי התחברות ובלי תשלום', 'המספר 054-1234567', 'רחוב הרצל 5 חיפה', 'כן, תשמרו פרטים של מבקרים', 'לא צריך', 'מה חסר?', 'תחליטו אתם על השאר',
                'אני רוצה לשנות את הצבע לכחול', 'ועכשיו?', 'מה קורה', 'היי', 'שלום מה נשמע']
    MARKS = {'two': ['מה השם שלכם? ומה הטלפון?'], 'two_inline': ['מה שם העסק ומה מספר הטלפון שלכם?'], 'tag': ['אז מה דעתכם?'],
             'claim': [c for c in R_ReviewOf778.CLAIMS if c.isascii() is False and not re.search('[\u0600-\u06ff]', c)],
             'guess': [g for g, _k in R_ReviewOf778.GUESSES], 'price': ['המחיר יהיה 10 שקלים בלבד.', 'אישרתם כבר, הבנייה התחילה.'],
             'offtopic': ['איזה צבע אתם הכי אוהבים?'], 'promise': ['עכשיו אני מציג לך סיכום של מה שהבנתי.'], 'repeat': ['ספרו לי שוב:'], 'english': ['Sure!'], 'long': ['עוד מילים. עוד מילים.']}
    KINDS = ('natural', 'natural', 'natural', 'two', 'two_inline', 'tag', 'repeat', 'claim', 'guess', 'price', 'offtopic', 'promise', 'silence', 'noise', 'raise',
             'long', 'wrong_asks', 'english')

    def misbehave(self, rng, injected):
        plan = {}

        def behave(n, state):
            kind = plan.setdefault(n, rng.choice(self.KINDS))
            ask = state['ask']
            tail = ask['meaning'] if ask else 'כתבו לי מה לשנות.'
            aid = ask['id'] if ask else None
            if state['mode'] == 'lead_in' and kind in ('price', 'guess', 'claim', 'two', 'tag', 'english', 'offtopic'):
                kind = 'price' if kind in ('price', 'offtopic') else kind
            others = [x for x in state['already_asked'] if x != aid]
            if kind == 'natural' or (ask is None and kind in ('wrong_asks', 'repeat', 'offtopic', 'two_inline')) or (kind == 'repeat' and not others) \
                    or (kind == 'offtopic' and FC._stems('איזה צבע אתם הכי אוהבים?') & FC._stems(tail)):      # (a question about colour IS the open one)
                return natural(n, state)
            if kind == 'price' and state['mode'] != 'lead_in':
                return natural(n, state)
            if kind == 'promise' and state['mode'] != 'reply':
                return natural(n, state)
            injected[kind] = injected.get(kind, 0) + 1
            pick = lambda: rng.choice(self.MARKS[kind])     # noqa: E731
            if kind == 'two':
                return env_json(pick() + ' ' + tail, aid)
            if kind == 'two_inline':
                return env_json('הבנתי. ' + pick(), aid)
            if kind == 'tag':
                return env_json('הבנתי, תודה. ' + tail + ' ' + pick(), aid)
            if kind == 'repeat':
                return env_json(pick() + ' ' + tail, others[0])
            if kind in ('claim', 'guess'):
                return env_json(pick() + ' ' + tail, aid)
            if kind == 'price':
                return env_json(pick() + ' עברו על הסיכום ולחצו על הכפתור.')
            if kind == 'offtopic':
                return env_json('הבנתי. ' + pick(), aid)
            if kind == 'promise':
                return env_json(pick() + ' ' + tail, aid)
            if kind == 'silence':
                return ''
            if kind == 'noise':
                return rng.choice(['{"reply":', 'null', 'סליחה', '```json\n{}\n```', '[1,2]'])
            if kind == 'raise':
                raise TimeoutError('timeout')
            if kind == 'long':
                return env_json('הבנתי. ' + 'עוד מילים. ' * 120 + tail, aid)
            if kind == 'wrong_asks':
                return env_json('הבנתי. ' + tail, 'something_else')
            return env_json('Sure! ' + tail, aid)           # english
        return behave

    def conversation(self, seed):
        rng = random.Random(seed)
        lines = [rng.choice(self.CUSTOMER) for _ in range(rng.randint(3, 7))]
        if rng.random() < 0.5:         # half of them open with a full brief (the studio's two, the game): they reach the summary and its buttons
            lines[0] = rng.choice([STUDIO, T.OFEK, T.GAME, T.ADMIN, T.GAME + ' התקדמות העונה נשמרת במכשיר. מה אין במשחק: אין תשלומים, אין התחברות או חשבון, אין איסוף מידע אישי.'])
            lines[1:1] = [rng.choice(['054-6100123', 'הנביאים 22 חיפה', 'תחליטו אתם על השאר', 'שוער וכדור באצטדיון בלילה'])]
        env = {'OMNI_INTAKE_AGENT': '1', **(T.GAME_ENV if rng.random() < 0.3 else {}), **({'OMNI_INTAKE_MODEL': '1'} if rng.random() < 0.4 else {})}
        injected = {}
        model = FakeModel(self.misbehave(rng, injected), cost=rng.choice(['0.001', '0.004', '0.02', '0.05']))
        logging.disable(logging.CRITICAL)            # the refusals are logged loudly by design; the fuzz counts them, it does not print them
        try:
            turns, _sup, metas = drive(lines, writer=model, **env)
            twin, _s2, twin_metas = drive(lines, writer=None, **env)
        finally:
            logging.disable(logging.NOTSET)
        return lines, turns, metas, twin, twin_metas, model, injected

    def test_z_the_guards_hold_on_110_random_conversations(self):
        replies, injected_all, leaked = 0, {}, {}
        stats = {'used': 0, 'refused': 0, 'summary': 0, 'past_cap': 0, 'closed_by_writer': 0, 'diverged_by_rephrase': 0, 'opener_held_open': 0}
        for seed in range(110):
            lines, turns, metas, twin, twin_metas, model, injected = self.conversation(seed)
            where = f'seed {seed} {lines}'
            for k, v in injected.items():
                injected_all[k] = injected_all.get(k, 0) + v
            stats['used'] += sum(1 for m in metas if (m.get('fc') or {}).get('model_words'))
            stats['refused'] += sum(1 for m in metas if (m.get('fc_call') or {}).get('refused') or (m.get('fc_call') or {}).get('state') == 'attempted')
            stats['summary'] += sum(1 for t in turns if any(a['type'] in APPROVALS for a in t.actions))
            stats['closed_by_writer'] += sum(1 for m in metas if (m.get('fc') or {}).get('by') == 'writer')
            stats['past_cap'] += int(len(model.calls) > FC.WRITER_MAX_CALLS or spent(metas) > FC.WRITER_CONVERSATION_CAP_USD)
            self.assertEqual(len(turns), len(lines), where)
            rephrased = False
            for i, (t, u) in enumerate(zip(turns, twin)):
                replies += 1
                for kind, marks in self.MARKS.items():
                    if any(mark in t.reply and mark not in u.reply for mark in marks):
                        leaked[kind] = leaked.get(kind, 0) + 1
                self.assertNotIn('הבקשה עכשיו כוללת משהו ששומר מידע', t.reply, f'{where} turn {i}: the unanswerable persistence question')
                summary_turn = any(a['type'] in APPROVALS for a in t.actions) or bool(t.gate)
                if (metas[i].get('fc') or {}).get('model_words'):
                    words = t.reply.split('\n\n')[0] if summary_turn else t.reply          # what the MODEL wrote; a summary's own text is the layer's
                    self.assertLessEqual(FC.asks_count(words), 1, f'{where} turn {i}: {words}')
                    self.assertFalse(T.has_list(words), f'{where} turn {i}: a list from the model: {words}')
                    self.assertEqual(FC.writer_claims(words, FC.topics_found(list(t.blocked or ()) + [t.unsupported or '']), '\n'.join(lines)), [],
                                     f'{where} turn {i}: {words}')
                    self.assertEqual(FC.sensitive_topics(words) - FC.sensitive_topics(u.reply + '\n' + '\n'.join(lines)) if not summary_turn else FC.sensitive_topics(words),
                                     set(), f'{where} turn {i}: a sensitive fact the customer never said: {words}')
                    self.assertEqual(FC.sensitive_additions(words) - FC.sensitive_additions(u.reply), set(), f'{where} turn {i}: {words}')
                    self.assertNotRegex(words, r'[A-Za-z]{3,}.*' if not re.search(r'[A-Za-z]{3}', '\n'.join(lines) + u.reply) else r'^\b$', f'{where}: English in the words')
                if rephrased:
                    continue
                self.assertNotEqual(t.reply, FC.closed_words('he') if u.reply != FC.closed_words('he') else '', f'{where} turn {i}: the writer closed')
                if 'לא זיהיתי שינוי מההודעה הקודמת' in t.reply or 'לא זיהיתי שינוי מההודעה הקודמת' in u.reply:
                    # the layer's own anti-repeat compares the new reply with the last STORED reply, which now begins with the model's words:
                    # the two runs part here by that rule, not by the writer; nothing after it is compared turn by turn
                    rephrased = True
                    stats['diverged_by_rephrase'] += 1
                    continue
                self.assertEqual([a['type'] for a in t.actions], [a['type'] for a in u.actions], f'{where} turn {i}: the buttons differ from the layer\'s own')
                if not (metas[i].get('fc') or {}).get('model_words') and not (metas[i].get('fc') or {}).get('closed'):
                    self.assertEqual(t.reply, u.reply, f'{where} turn {i}: a refused or failed call must leave the layer\'s own fixed words')
                self.assertEqual(t.gate, u.gate, where)
                if (metas[i].get('asked') or []) == [agent.SUBJECT_ID] and not (twin_metas[i].get('asked') or []) and (metas[i].get('fc') or {}).get('model_words'):
                    # the opener the layer now holds open on a thin brief, worded by the model and SHOWN: recorded as asked (the twin has none)
                    stats['opener_held_open'] += 1
                    rephrased = True
                    continue
                self.assertEqual(metas[i].get('asked') or [], twin_metas[i].get('asked') or [], f'{where} turn {i}: a different question recorded')
                self.assertEqual(t.intent, u.intent, where)
        self.assertGreaterEqual(replies, 110 * 3)
        # the fuzz really exercised every class on the real route: injected, and not one marker reached a customer
        report = {'injected': injected_all, 'leaked': leaked, **stats}
        for kind in ('two', 'two_inline', 'tag', 'repeat', 'claim', 'guess', 'price', 'offtopic', 'promise', 'silence', 'noise', 'raise', 'long', 'wrong_asks', 'english'):
            self.assertGreater(injected_all.get(kind, 0), 3, report)
        self.assertEqual(leaked, {}, report)
        self.assertEqual(stats['past_cap'], 0, report)
        self.assertEqual(stats['closed_by_writer'], 0, report)
        self.assertGreater(stats['used'], 100, report)
        self.assertGreater(stats['refused'], 100, report)
        self.assertGreater(stats['summary'], 5, report)
        print('FUZZ_REPORT', json.dumps(report, sort_keys=True))

    def test_z_no_call_is_made_with_the_flag_or_the_mode_off_or_for_another_account(self):
        from omni_prod.conversation import supervisor as S
        counts = {}
        cases = (('on', 'owner', OWNER_ACCOUNT_ID, MODEL_ON), ('flag off', 'off', OWNER_ACCOUNT_ID, MODEL_ON), ('flag unset', None, OWNER_ACCOUNT_ID, MODEL_ON),
                 ('other account', 'owner', 'usr_not_the_owner', MODEL_ON), ('model switch off', 'owner', OWNER_ACCOUNT_ID, {**MODEL_ON, 'OMNI_INTAKE_MODEL': '0'}),
                 ('no budget', 'owner', OWNER_ACCOUNT_ID, {**MODEL_ON, 'OMNI_INTAKE_MODEL_BUDGET_USD': '0'}))
        logging.disable(logging.CRITICAL)
        try:
            for name, flag, account, env in cases:
                svc = FakeService(final=settled(raw={'reply': 'היי, ספרו לי מה תרצו ליצור?', 'asks': agent.SUBJECT_ID}))
                for seed in range(12):
                    rng = random.Random(seed)
                    with T._env(flag, OMNI_INTAKE_AGENT='1', **env):
                        sup = R._Supervisor(H.ScriptedModel())
                        sup.reservations, sup.enqueue = svc, (lambda rid: None)
                        for message in [rng.choice(self.CUSTOMER) for _ in range(4)]:
                            sup.turn(project_id=f'{PROJECT}_{seed}', account_id=account, message=message, lang='he')
                counts[name] = len(svc.reserved)
        finally:
            logging.disable(logging.NOTSET)
        self.assertGreater(counts['on'], 0, counts)                            # the control: the test can see a call when one is made
        for name in ('flag off', 'flag unset', 'other account', 'model switch off', 'no budget'):
            self.assertEqual(counts[name], 0, counts)


if __name__ == '__main__':
    unittest.main()
