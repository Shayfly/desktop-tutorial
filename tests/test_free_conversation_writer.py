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
        out = {'reply': 'קראתי את הבריף שלכם ואספתי הכול לסיכום אחד. עברו עליו, ואם זה נכון לחצו על הכפתור.', 'asks': None}
        if state['declared_lines']:
            out['declared'] = ['בקצרה: ' + line for line in state['declared_lines']]
        return json.dumps(out, ensure_ascii=False)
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
                                      'can_build', 'cannot_build', 'declared_defaults', 'closed', 'already_asked', 'declared_lines'})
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
        self.assertEqual(FC._declared_ok(['x'], [('a', ())], 'ar'), None)

    def test_ar_the_writer_is_told_the_language_and_an_arabic_reply_is_accepted(self):
        ok = env_json('أهلاً بكم! عمّا يدور موقعكم، ولمن هو موجّه؟', agent.SUBJECT_ID)
        self.assertIsNotNone(FC.check_words(ok, lang='ar', mode='reply', ask_id=agent.SUBJECT_ID).text)
        self.assertIsNone(FC.check_words(ok, lang='he', mode='reply', ask_id=agent.SUBJECT_ID).text)       # Arabic words in a Hebrew conversation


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

    def test_b_a_declared_default_is_always_shown_in_the_summary_and_may_be_reworded_only_with_its_anchors(self):
        from omni_prod.conversation import supervisor as S
        turn = mock.Mock(blocked=(), unsupported=None, actions=[{'type': 'approve_spec'}], gate='spec')
        brief = mock.Mock(fields={})
        entry = {'closed': {'personal_data': 1}, 'closed_names': {'personal_data': {'he': 'פרטים אישיים של מבקרים'}}}
        specs = S._closed_specs(brief, entry, 'he')
        self.assertEqual(len(specs), 2)
        self.assertEqual(specs[1][0], FC.default_built('personal_data', 'he'))
        ok = ['השאלה "פרטים אישיים של מבקרים" לא נענתה, אז סגרתי אותה.', 'לכן לא יישמרו פרטים אישיים של מבקרים באתר, ואפשר לשנות זאת.']
        self.assertEqual(FC._declared_ok(ok, specs, 'he'), ok)
        self.assertIsNone(FC._declared_ok([ok[0], 'לכן הכול ייאסף.'], specs, 'he'))                      # the default's anchor is gone
        self.assertIsNone(FC._declared_ok([ok[0], ok[1] + ' רוצים תשלום?'], specs, 'he'))              # a question
        self.assertIsNone(FC._declared_ok([ok[0], ok[1] + ' ויהיה גם תשלום באתר.'], specs, 'he'))     # a sensitive topic the fixed line lacks
        self.assertIsNone(FC._declared_ok(ok[:1], specs, 'he'))                                         # not one per line
        del turn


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

    def test_n_a_repeated_question_closes_the_conversation_loudly(self):
        def repeat(n, state):
            if state['ask'] is None or n == 0 or not state['already_asked']:
                return natural(n, state)
            old = state['already_asked'][0]
            return env_json('ספרו לי שוב: ' + state['ask']['meaning'], old)
        turns, metas, _m, log = self.run_with(repeat)
        self.assertIn('FC_REPEAT_CLOSED', log)
        closed = [t for t in turns if t.reply == FC.closed_words('he')]
        self.assertTrue(closed, [t.reply for t in turns])
        self.assertTrue(any(a['type'] == 'edit_requirements' for a in closed[0].actions))
        self.assertTrue(all(m.get('fc_call') for m in metas))           # the call that was paid is recorded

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
        self.assertIn('guesses a sensitive fact', log)
        self.assertTrue(turns[0].reply.startswith(FC.GREETING['he']))     # fell back to the fixed words, never to a silent default

    def test_n_a_claim_is_dropped_in_every_mode_the_closing_too(self):
        text = env_json('אי אפשר לבנות סאונד ואנימציה אצלנו. כתבו לי מה לשנות.')
        for mode in ('reply', 'closing', 'lead_in'):
            out = FC.check_words(text, lang='he', mode=mode, ask_id=None, has_button=True)
            self.assertEqual(out.text, 'כתבו לי מה לשנות.', mode)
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
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = S.ConversationSupervisor(briefs=R._Supervisor(H.ScriptedModel()).briefs, store=R._Supervisor(H.ScriptedModel()).store,
                                           reservations=svc, enqueue=lambda rid: None)
            token = FC.enter(OWNER_ACCOUNT_ID)
            acct = S._TURN_ACCOUNT.set(OWNER_ACCOUNT_ID)
            try:
                writer = sup._fc_writer(PROJECT)
            finally:
                S._TURN_ACCOUNT.reset(acct)
                FC.leave(token)
            self.assertIsInstance(writer, FW.ReservedFreeWriter)
            self.assertEqual(writer.caps.project_usd, B.OWNER_INTAKE_SAFETY_USD)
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


class Z_Fuzz(unittest.TestCase):
    """>= 100 random conversations with a model that misbehaves at random (two questions, repeats, claims, silence, noise, a silent guess).
    Against a twin run WITHOUT a writer (the layer is the same, so its buttons, its questions and its closings must be the same), the guards
    hold on every reply."""
    CUSTOMER = ['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא', 'תחליטו אתם', 'מה זאת אומרת?', 'אין לי מושג', 'משחק כדורגל עם סאונד ומוזיקה',
                'בלי התחברות ובלי תשלום', 'המספר 054-1234567', 'רחוב הרצל 5 חיפה', 'כן, תשמרו פרטים של מבקרים', 'לא צריך', 'מה חסר?', 'תחליטו אתם על השאר',
                'אני רוצה לשנות את הצבע לכחול', 'ועכשיו?']
    BEHAVIOURS = ('natural', 'natural', 'natural', 'two', 'repeat', 'claim', 'guess', 'silence', 'noise', 'raise', 'long', 'wrong_asks', 'english')

    @staticmethod
    def misbehave(rng):
        plan = {}

        def behave(n, state):
            kind = plan.setdefault(n, rng.choice(Z_Fuzz.BEHAVIOURS))
            ask = state['ask']
            if kind == 'natural' or (ask is None and kind in ('two', 'wrong_asks', 'repeat')):
                return natural(n, state)
            if kind == 'two':
                return env_json('מה השם שלכם? ומה הטלפון? ' + ask['meaning'], ask['id'])
            if kind == 'repeat':
                return env_json('שאלתי כבר, אבל שוב: ' + ask['meaning'], (state['already_asked'] or [ask['id']])[0])
            if kind == 'claim':
                return env_json('אי אפשר לבנות סאונד ואנימציה אצלנו. ' + (ask['meaning'] if ask else 'כתבו לי מה לשנות.'), ask['id'] if ask else None)
            if kind == 'guess':
                return env_json('אוסיף הרשמה, התחברות ותשלום בכרטיס אשראי. ' + (ask['meaning'] if ask else 'כתבו לי מה לשנות.'), ask['id'] if ask else None)
            if kind == 'silence':
                return ''
            if kind == 'noise':
                return rng.choice(['{"reply":', 'null', 'סליחה', '```json\n{}\n```', '[1,2]'])
            if kind == 'raise':
                raise TimeoutError('timeout')
            if kind == 'long':
                return env_json('הבנתי. ' + 'עוד מילים. ' * 120 + (ask['meaning'] if ask else ''), ask['id'] if ask else None)
            if kind == 'wrong_asks':
                return env_json('הבנתי. ' + (ask['meaning'] if ask else 'כתבו לי.'), 'something_else')
            return env_json('Sure! ' + (ask['meaning'] if ask else 'write me'), ask['id'] if ask else None)    # english
        return behave

    def conversation(self, seed):
        rng = random.Random(seed)
        lines = [rng.choice(self.CUSTOMER) for _ in range(rng.randint(3, 7))]
        if rng.random() < 0.5:         # half of them open with a full brief (the studio's two, the game): they reach the summary and its buttons
            lines[0] = rng.choice([STUDIO, T.OFEK, T.GAME, T.ADMIN])
            lines[1:1] = [rng.choice(['054-6100123', 'הנביאים 22 חיפה', 'תחליטו אתם על השאר', 'שוער וכדור באצטדיון בלילה'])]
        env = {'OMNI_INTAKE_AGENT': '1', **(T.GAME_ENV if rng.random() < 0.3 else {})}
        model = FakeModel(self.misbehave(rng), cost=rng.choice(['0.001', '0.004', '0.02', '0.05']))
        logging.disable(logging.CRITICAL)            # the refusals are logged loudly by design; the fuzz counts them, it does not print them
        try:
            turns, _sup, metas = drive(lines, writer=model, **env)
            twin, _s2, twin_metas = drive(lines, writer=None, **env)
        finally:
            logging.disable(logging.NOTSET)
        return lines, turns, metas, twin, twin_metas, model

    def test_z_the_guards_hold_on_110_random_conversations(self):
        replies = 0
        self.stats = {'used': 0, 'refused': 0, 'summary': 0, 'closed_by_writer': 0}
        for seed in range(110):
            lines, turns, metas, twin, twin_metas, model = self.conversation(seed)
            where = f'seed {seed} {lines}'
            self.stats['used'] += sum(1 for m in metas if (m.get('fc') or {}).get('model_words'))
            self.stats['refused'] += sum(1 for m in metas if (m.get('fc_call') or {}).get('refused') or (m.get('fc_call') or {}).get('state') == 'attempted')
            self.stats['summary'] += sum(1 for t in turns if any(a['type'] in APPROVALS for a in t.actions))
            self.stats['closed_by_writer'] += sum(1 for m in metas if (m.get('fc') or {}).get('by') == 'writer')
            self.assertEqual(len(turns), len(lines), where)
            self.assertLessEqual(len(model.calls), FC.WRITER_MAX_CALLS, where)
            self.assertLessEqual(spent(metas), FC.WRITER_CONVERSATION_CAP_USD, where)       # the cap holds whatever each call cost
            written_closed = False
            for i, (t, u) in enumerate(zip(turns, twin)):
                replies += 1
                self.assertLessEqual(FC.question_count(t.reply), max(1, FC.question_count(u.reply)), f'{where} turn {i}: {t.reply}')       # a summary's own text is the layer's
                self.assertFalse(T.has_list(t.reply) and not T.has_list(u.reply), f'{where} turn {i}: a list the layer did not write')
                self.assertEqual(FC.false_claims(t.reply, FC.topics_found(list(t.blocked or ()) + [t.unsupported or ''])) if not t.gate and
                                 not any(a['type'] in APPROVALS for a in t.actions) else [], [], f'{where} turn {i}: {t.reply}')
                self.assertEqual(FC.sensitive_topics(t.reply) - FC.sensitive_topics(u.reply + '\n' + '\n'.join(lines)), set(),
                                 f'{where} turn {i}: a sensitive fact the customer never said: {t.reply}')
                if written_closed:
                    continue
                if (metas[i].get('fc') or {}).get('by') == 'writer':
                    written_closed = True            # the model repeated a question: closed loudly, by design -- the two runs part here
                    self.assertEqual(t.reply, FC.closed_words('he'), where)
                    continue
                ours = [a['type'] for a in t.actions if a['type'] != 'edit_requirements']
                theirs = [a['type'] for a in u.actions if a['type'] != 'edit_requirements']
                self.assertEqual(ours, theirs, f'{where} turn {i}: the approval buttons differ from the layer\'s own')
                self.assertEqual(t.gate, u.gate, where)
                self.assertEqual(metas[i].get('asked') or [], twin_metas[i].get('asked') or [], f'{where} turn {i}: a different question recorded')
                self.assertEqual(t.intent, u.intent, where)
        self.assertGreaterEqual(replies, 110 * 3)
        # the fuzz really exercised both sides: the model's words used, and refused, on the real route, and the summary with its buttons
        self.assertGreater(self.stats['used'], 100, self.stats)
        self.assertGreater(self.stats['refused'], 50, self.stats)
        self.assertGreater(self.stats['summary'], 5, self.stats)
        self.assertGreater(self.stats['closed_by_writer'], 0, self.stats)


if __name__ == '__main__':
    unittest.main()
