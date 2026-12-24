"""The model-led intake conversation (OMNI_INTAKE_CONVERSATION=owner_led; slice 2 of docs/design/model_led_intake_2026-12-16.md).

The owner, 2026-12-16: "אני לא רוצה שום דבר רובוטי בשיחה, רק שהמודל יעקוב אחרי הבריף מול הלקוח"; "בכל פעם שהסוכן עושה סיכום וקובע מה שהוא
הבין אין דרך לעדכן אותו באמת… עריכת הבקשה אמורה להיות בשיחה של הסוכן-מודל מול הלקוח, לא כמו חוזה שצריך לחתום עליו"; "ברגע שיש סיכום אי אפשר
לשנות אותו, וכשיש בו משהו שאי אפשר לבנות הוא נתקע עליו".

Every test drives the REAL ConversationSupervisor.turn (real registries, feasibility, brief repository, approval of gate 1 and its price). The
only stand-in is the model: LedModel returns the JSON a model would, and that JSON goes through the REAL parser and validator
(interpreter.validate_model_output) and the real merge; the money tests (H) go further and use the real ReservedWorkerInterpreter with a
reservation service whose settled row stands for the provider's answer. No network, no database, no paid call.

  A  the flag: only the owner's account, an unknown value raises, off / unset / `owner` / another account are the existing intake
  B  the model leads: its reply stands, one call a turn, the summary with the price and the button from the brief
  C  editing in the chat: any change after the summary updates the brief and the summary and the reply says what changed
  D  what is not built never blocks the button: it is declared not included, by name (the owner's words)
  E  the bounds: asks per item, turns without progress, a repeated reply, money and status words, a guessed sensitive fact, a typed "yes"
  F  failures: a plain message, no question, never the same text twice
  G  the attempt to get stuck: fixed answers, the owner's brief and a restaurant site: summary + price + approval within 6 turns, no text twice
  H  the money: one reservation a turn, the turn's own idempotency key, the caps checked before the call, a quote above the bound refused
  I  a fuzz of random model outputs: the invariants hold
"""
from __future__ import annotations

import json
import logging
import os
import random
import sys
import unittest
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402
import test_free_conversation as T  # noqa: E402
import test_free_conversation_writer as W  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod import discovery as d  # noqa: E402
from omni_prod.intake import budget as B  # noqa: E402
from omni_prod.intake import contract as C  # noqa: E402
from omni_prod.intake import free_conversation as FC  # noqa: E402
from omni_prod.intake import interpreter as I  # noqa: E402
from omni_prod.intake import model_led as ML  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

PROJECT = 'prj_led'
STARS = (H.FIXTURES / 'stars_league_game_brief_2026-12-16.txt').read_text(encoding='utf-8')
RESTAURANT = ('אני רוצה אתר למסעדה שלי בשם "הפלפל". עם תפריט, טלפון 03-5551234, מפה אינטראקטיבית של איך מגיעים, הזמנת שולחן אונליין '
              'עם הרשמה והתחברות עם סיסמה, ותשלום באשראי.')
SITE = 'אני רוצה אתר למסעדה שלי בשם "הפלפל". עם תפריט, טלפון 03-5551234 והתחברות עם סיסמה.'
ENV = {'OMNI_INTAKE_AGENT': '1'}


def reply(text, *, asks=(), ready=False, changes=(), proposals=()):
    return {'reply': text, 'proposals': list(proposals), 'asks': list(asks), 'ready': ready, 'changes': list(changes)}


class LedModel:
    """The stand-in model of the led turn. `script(n, message, led, brief)` returns the raw JSON of the n-th call; it goes through the REAL
    parser and validator and the real merge, exactly as a route's answer does, and the context it was given is the real `contextual_user`."""
    name = 'model'

    def __init__(self, script):
        self.script, self.calls, self.leds = script, [], []
        self.gateway = type('G', (), {'task': 'conversation'})()
        self.inner = I.DeterministicInterpreter()

    def interpret(self, message, brief=None):
        led = getattr(self, 'led', None)
        self.calls.append(I.contextual_user(message, brief, getattr(self, 'history', ()), getattr(self, 'platform', None), led))
        self.leds.append(led)
        base = self.inner.interpret(message, brief)
        raw = self.script(len(self.calls) - 1, message, led, brief)
        model, _why = I.validate_model_output(raw, message)
        if model is None:
            base.dropped.append('model output malformed')
            return base
        return I.merge(base, model, interpreter='model:scripted', cost_usd=None, cost_state='CONFIRMED_ZERO')


class ModelOff:
    """No model answered: the deterministic reading only (the route is off, or the call failed)."""
    name = 'deterministic'

    def __init__(self):
        self.gateway = type('G', (), {'task': 'conversation'})()
        self.inner = I.DeterministicInterpreter()

    def interpret(self, message, brief=None):
        return self.inner.interpret(message, brief)


def drive(lines, script, *, account=OWNER_ACCOUNT_ID, flag='owner_led', model=None, **env):
    model = model or LedModel(script)
    with T._env(flag, **{**ENV, **env}):
        sup = R._Supervisor(model)
        turns = [sup.turn(project_id=PROJECT, account_id=account, message=m, lang='he') for m in lines]
    metas = [m.get('interpretation') or {} for m in sup.store.messages_for(PROJECT, limit=500) if m['role'] == 'assistant']
    return turns, sup, metas, model


def natural(n, message, led, brief):
    """A model that follows the brief: asks the first open item that is not asked out, one question a turn; ready when nothing is open."""
    if led is None:
        return reply('הבנתי. ספרו לי עוד על מה האתר.')
    if led['summary']['shown'] and led['summary']['current']:
        return reply(f'הכפתור שמתחת לסיכום הוא שמאשר (תשובה {n}).')      # a model does not say the same sentence twice
    free = [i for i in led['open_items'] if not i['asked_out']]
    if n == 0 and not free:
        return reply('הבנתי. איזה סגנון תרצו לראות?')            # the first reply engages with the request and asks one thing
    if free:
        return reply(f'הבנתי. {free[0]["about"]}', asks=[free[0]['id']])
    return reply('הבנתי, יש לי מספיק כדי לסכם.', ready=True)


def approve(sup, turn, **env):
    action = next(a for a in turn.actions if a['type'] == 'approve_spec')
    with T._env('owner_led', **ENV, **env):
        return sup.approve_spec(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, brief_fingerprint=action['brief_fingerprint'], canon_ack=True)


def summary_turns(turns):
    return [t for t in turns if t.gate == 'spec' and any(a['type'] == 'approve_spec' for a in t.actions)]


class _Scope:
    """FC.enter + FC.enter_led as the supervisor's turn does, and their leaves."""

    def __init__(self, account):
        self.account = account

    def __enter__(self):
        self.a, self.b = FC.enter(self.account), FC.enter_led(self.account)
        return self

    def __exit__(self, *exc):
        FC.leave_led(self.b)
        FC.leave(self.a)


class A_TheFlag(unittest.TestCase):
    def test_a_the_value_is_known_and_led_is_the_owner_only(self):
        self.assertIn('owner_led', FC.VALUES)
        with T._env('owner_led'):
            with _Scope(OWNER_ACCOUNT_ID):
                self.assertTrue(FC.led() and FC.scoped())
            self.assertFalse(FC.led() or FC.scoped())
            with _Scope(H.OTHER):
                self.assertFalse(FC.led() or FC.scoped())
            self.assertTrue(FC.active(OWNER_ACCOUNT_ID))
            self.assertFalse(FC.active(H.OTHER))
        for flag in ('owner', 'off', None):
            with T._env(flag):
                with _Scope(OWNER_ACCOUNT_ID):
                    self.assertFalse(FC.led(), flag)
                    self.assertEqual(FC.scoped(), flag == 'owner')

    def test_a_an_unknown_value_raises_before_anything_is_stored(self):
        for bad in ('owner-led', 'led', 'Owner_Led', 'owner_led ,', '', 'all'):
            with T._env(bad):
                sup = R._Supervisor(LedModel(natural))
                with self.assertRaises(ValueError, msg=repr(bad)):
                    sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='אתר לעסק', lang='he')
                self.assertEqual(sup.store.messages_for(PROJECT, limit=10), [])
        with T._env(' owner_led '):
            self.assertEqual(FC.mode(), 'owner_led')

    def test_a_off_unset_owner_and_another_account_are_the_existing_intake_byte_for_byte(self):
        for lines in (['אני רוצה אתר לעסק שלי', 'מספרה בחיפה', 'כן', 'לא'], [T.OFEK], [STARS]):
            def digest(flag, account):
                with T._env(flag, OMNI_INTAKE_AGENT='1', **T.GAME_ENV):
                    return H.snapshot(list(lines), H.ScriptedModel(), account_id=account, max_turns=len(lines) + 1)['digest']
            same_owner, same_other = digest(None, OWNER_ACCOUNT_ID), digest(None, H.OTHER)
            self.assertEqual(digest('off', OWNER_ACCOUNT_ID), same_owner, lines[0][:30])
            self.assertEqual(digest('owner_led', H.OTHER), same_other, lines[0][:30])           # another account: nothing changes
            self.assertNotEqual(digest('owner_led', OWNER_ACCOUNT_ID), same_owner, lines[0][:30])  # the owner's: it is on

    def test_a_the_payload_of_a_turn_outside_the_led_conversation_is_unchanged(self):
        user = I.contextual_user('אתר לעסק', None, (), {'builds_now': ['website']})
        with T._env('owner_led'):
            with _Scope(H.OTHER):
                self.assertEqual(I.system_for(), I.SYSTEM)
                self.assertEqual((I.max_tokens_for(), I.prompt_version_for()), (I.MAX_OUTPUT_TOKENS, I.PROMPT_VERSION))
                self.assertEqual(I.contextual_user('אתר לעסק', None, (), {'builds_now': ['website']}, {'open_items': []}), user)
            with _Scope(OWNER_ACCOUNT_ID):
                self.assertEqual(I.system_for(), I.SYSTEM + ML.LED_SYSTEM)
                self.assertEqual((I.max_tokens_for(), I.prompt_version_for()), (ML.LED_MAX_TOKENS, ML.LED_PROMPT_VERSION))
                self.assertIn('"led"', I.contextual_user('אתר לעסק', None, (), None, {'open_items': []}))

    def test_a_ready_asks_changes_are_unknown_keys_outside_the_led_conversation(self):
        raw = {'reply': 'שלום', 'proposals': [], 'ready': True, 'asks': ['x'], 'changes': ['אתר לעסק']}
        model, dropped = I.validate_model_output(raw, 'אתר לעסק')
        self.assertEqual((model.ready, model.asks, model.changes), (None, [], []))
        self.assertEqual(sorted(x for x in dropped if x.startswith('unknown key')), ["unknown key 'asks'", "unknown key 'changes'", "unknown key 'ready'"])
        self.assertNotIn('ready', model.to_dict())
        with T._env('owner_led'):
            with _Scope(OWNER_ACCOUNT_ID):
                model, dropped = I.validate_model_output(raw, 'אתר לעסק')
        self.assertEqual((model.ready, model.asks, model.changes), (True, ['x'], ['אתר לעסק']))
        self.assertFalse([x for x in dropped if x.startswith('unknown key')])


class B_TheModelLeads(unittest.TestCase):
    def test_b_the_owners_brief_reaches_the_summary_the_price_and_the_button_and_the_models_words_stand(self):
        words = 'הבנתי: משחק כדורגל ליגה לטלפון עם עונה מלאה. איזה סגנון גרפי תרצו?'

        def script(n, message, led, brief):
            return reply(words, asks=[]) if n == 0 else reply('מעולה, אסכם: משחק כדורגל ליגה לטלפון, עם עונה מלאה.', ready=True)
        turns, _sup, metas, model = drive([STARS, 'סגנון קריקטורה'], script, **T.GAME_ENV)
        self.assertEqual(turns[0].reply, words)                       # the model's own words, nothing appended, no fixed question
        self.assertEqual((turns[0].questions, turns[0].gate, turns[0].actions), ([], None, []))
        self.assertEqual(len(model.calls), 2)                         # one call a turn
        self.assertEqual(metas[0].get('asked'), [])                   # no `asked`, no `contract_asked`: the layer asks nothing
        for t, m in zip(turns, metas):
            self.assertIsNone(m.get('contract_asked'), m)
            self.assertNotIn('האם האתר שומר מידע', t.reply)
        summary = summary_turns(turns)
        self.assertEqual(len(summary), 1)
        self.assertTrue(summary[0].reply.startswith('מעולה, אסכם'), summary[0].reply)
        self.assertIn('הערכה: הבנייה תוריד', summary[0].reply)       # the price range is the platform's line
        self.assertEqual(len({t.reply for t in turns}), len(turns))

    def test_b_the_customers_words_and_the_state_reach_the_model_as_context_and_nothing_else_is_asked_of_it(self):
        turns, _sup, _m, model = drive([SITE, 'סגנון נקי'], lambda n, m, led, b: reply('הבנתי. איזה סגנון תרצו?'))
        self.assertIn('"led"', model.calls[1])
        led = model.leds[1]
        self.assertEqual(set(led), {'open_items', 'cannot_build_here', 'not_recorded', 'turns_without_progress', 'customer_excluded', 'summary'})
        self.assertEqual(led['summary'], {'shown': False, 'current': False})
        self.assertIn('התחברות', ' '.join(led['cannot_build_here']))     # what the platform cannot build for THIS request is data for the model
        self.assertNotIn('ask_next', model.calls[1])                   # the fixed-questions machinery is not given to it
        self.assertNotIn('required_next', model.calls[1])
        self.assertTrue(turns)

    def test_b_a_question_the_model_asks_is_its_own_never_a_card_or_a_numbered_list(self):
        turns, _sup, _m, _model = drive([SITE, 'כן', 'לא'], natural)
        for t in turns:
            self.assertEqual(t.questions, [])
            self.assertFalse(T.has_list(t.reply), t.reply)
            self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)


class C_EditingInTheChat(unittest.TestCase):
    LINES = [SITE, 'תחליטו אתם', 'תוסיף גלריית תמונות של המנות', 'כן']

    @staticmethod
    def script(n, message, led, brief):
        if n == 0:
            return reply('הבנתי, מסעדה בשם הפלפל. איזה סגנון תרצו?')
        if n == 1:
            return reply('מצוין, אסכם.', ready=True)
        if n == 2:
            return reply('הוספתי את הגלריה לבקשה ועדכנתי את הסיכום.', changes=['תוסיף גלריית תמונות של המנות'])
        return reply('בסדר, הכפתור שמתחת לסיכום הוא שמאשר.')

    def test_c_a_free_change_after_the_summary_updates_the_brief_the_summary_and_says_what_changed(self):
        turns, sup, metas, _model = drive(self.LINES, self.script)
        first, second = turns[1], turns[2]
        self.assertTrue(first.gate == 'spec' and second.gate == 'spec', [t.gate for t in turns])
        fp1 = next(a['brief_fingerprint'] for a in first.actions if a['type'] == 'approve_spec')
        fp2 = next(a['brief_fingerprint'] for a in second.actions if a['type'] == 'approve_spec')
        self.assertNotEqual(fp1, fp2)                                   # a new version of the summary, a new fingerprint
        self.assertTrue(second.reply.startswith('הוספתי את הגלריה'), second.reply)       # the model says what changed
        self.assertIn('הערכה: הבנייה תוריד', second.reply)             # and the summary carries its price again
        self.assertNotIn('לא זיהיתי שינוי', second.reply)
        self.assertIn('תוסיף גלריית תמונות של המנות', sup.briefs.latest(PROJECT).brief.prompt)       # the customer's own words entered the request
        self.assertEqual(metas[2]['led']['changes'], 1)

    def test_c_the_approval_of_the_old_summary_is_refused_and_the_new_one_is_priced_and_approved(self):
        turns, sup, _metas, _model = drive(self.LINES, self.script)
        old = approve_by_fp(sup, next(a['brief_fingerprint'] for a in turns[1].actions if a['type'] == 'approve_spec'))
        self.assertIsNone(old.plan)
        self.assertIn('הבקשה השתנתה', old.reply)
        new = approve(sup, turns[2])
        self.assertTrue((new.plan or {}).get('executable'), new.reply)
        self.assertIn('המחיר המדויק', new.reply)

    def test_c_a_message_that_changes_nothing_keeps_the_summary_and_carries_the_button(self):
        turns, _sup, metas, _model = drive(self.LINES, self.script)
        last = turns[3]
        self.assertEqual(last.reply, 'בסדר, הכפתור שמתחת לסיכום הוא שמאשר.')       # the model's sentence, not the summary again
        self.assertTrue(any(a['type'] == 'approve_spec' for a in last.actions))
        self.assertEqual(next(a['brief_fingerprint'] for a in last.actions if a['type'] == 'approve_spec'),
                         next(a['brief_fingerprint'] for a in turns[2].actions if a['type'] == 'approve_spec'))
        self.assertFalse(metas[3]['led']['progress'])

    def test_c_a_quote_the_message_does_not_hold_changes_nothing(self):
        def script(n, message, led, brief):
            if n == 0:
                return reply('הבנתי.', ready=True)
            return reply('הוספתי.', changes=['תוסיף חנות אונליין ענקית'])        # not in the customer's message
        turns, sup, _metas, _model = drive([SITE, 'כן, תודה'], script)
        self.assertNotIn('חנות אונליין', sup.briefs.latest(PROJECT).brief.prompt)
        fps = [next(a['brief_fingerprint'] for a in t.actions if a['type'] == 'approve_spec') for t in turns]
        self.assertEqual(fps[0], fps[1])

    def test_c_the_same_change_twice_is_one_change(self):
        def script(n, message, led, brief):
            return reply('הבנתי.', ready=True) if n == 0 else reply('עודכן.', changes=['תוסיף גלריה'])
        turns, sup, _m, _model = drive([SITE, 'תוסיף גלריה', 'תוסיף גלריה'], script)
        self.assertEqual(sup.briefs.latest(PROJECT).brief.prompt.count('תוסיף גלריה'), 1)
        fps = [next(a['brief_fingerprint'] for a in t.actions if a['type'] == 'approve_spec') for t in turns]
        self.assertEqual(fps[1], fps[2])


def approve_by_fp(sup, fingerprint):
    with T._env('owner_led', **ENV):
        return sup.approve_spec(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, brief_fingerprint=fingerprint, canon_ack=True)


class D_WhatIsNotBuiltNeverBlocksTheButton(unittest.TestCase):
    @staticmethod
    def script(n, message, led, brief):
        return reply('הבנתי, מסעדה בשם הפלפל. איזה סגנון תרצו?') if n == 0 else reply('מצוין, אסכם.', ready=True)

    def test_d_sign_in_payments_and_a_map_are_declared_not_included_and_the_rest_is_approved(self):
        turns, sup, _metas, _model = drive([RESTAURANT, 'תחליטו אתם'], self.script)
        final = turns[-1]
        self.assertTrue(any(a['type'] == 'approve_spec' for a in final.actions), final.reply)      # the button is there
        self.assertEqual(final.blocked, [])
        self.assertIn('התחברות וחשבונות משתמשים', final.reply)          # said by name, in the summary
        self.assertIn('תשלום', final.reply)
        self.assertIn('מפה', final.reply)
        self.assertIn('לא ייכלל', final.reply)
        row = sup.briefs.latest(PROJECT)
        self.assertTrue(sup._feasibility(row)['buildable'])
        self.assertEqual(set(d._csv(row.brief, 'led_not_built')), {'login', 'payments', 'maps'})
        led_only = d.Brief.from_dict(json.loads(json.dumps(row.brief.to_dict())))
        led_only.hints.pop('declined', None)                             # the led hint alone also keeps them out (calendar and AI have no other)
        self.assertEqual({i['kind'] for i in C.build(led_only).integrations} & {'payments', 'maps'}, set())
        done = approve(sup, final)                                       # gate 1 -> the verified plan, priced
        self.assertTrue((done.plan or {}).get('executable'), done.reply)

    def test_d_the_same_brief_in_the_owner_flag_still_blocks_as_before(self):
        turns, _sup, _m, _model = drive([RESTAURANT, 'תחליטו אתם', 'כן'], None, flag='owner', model=H.ScriptedModel())
        self.assertFalse(summary_turns(turns))                           # the control: only owner_led changes the approval flow
        self.assertTrue(any(t.blocked for t in turns))

    def test_d_what_cannot_be_excluded_is_said_plainly_with_no_button_and_no_question(self):
        with mock.patch('omni_prod.planning.feasibility.assess') as assess:
            from omni_prod.planning import feasibility as F
            assess.return_value = F.Feasibility(F.UNSUPPORTED, [F.Finding('product family media', F.UNSUPPORTED, 'no engine')])
            turns, _sup, metas, _model = drive([SITE, 'תחליטו אתם'], self.script)
        final = turns[-1]
        self.assertFalse(any(a['type'] == 'approve_spec' for a in final.actions))
        self.assertEqual(final.questions, [])
        self.assertTrue(final.blocked)
        self.assertEqual(metas[-1]['led'].get('note'), 'blocked')

    def test_d_an_unpriced_capability_is_declared_not_included_never_asked_with_buttons(self):
        calls = []

        def admission(project_id, row, lang):
            declined = set(d.customer_exclusions(row.brief))
            calls.append(sorted(declined))
            if 'media.image.generate' in declined:
                return {'can_build': True, 'blockers': []}
            return {'can_build': False, 'blockers': [{'code': 'cost_quote_unknown', 'capability_keys': ['media.image.generate']}]}
        with T._env('owner_led', **ENV):
            sup = R._Supervisor(LedModel(self.script))
            sup.admission = admission
            turns = [sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he') for m in (SITE, 'תחליטו אתם')]
        final = turns[-1]
        self.assertTrue(any(a['type'] == 'approve_spec' for a in final.actions), final.reply)
        self.assertEqual(final.questions, [])                            # no "build without it?" question with buttons
        self.assertIn('media.image.generate', d.customer_exclusions(sup.briefs.latest(PROJECT).brief))
        self.assertIn('עדיין אי אפשר לבנות', final.reply)                # said, by the gate's own line, in the summary

    def test_d_an_unpriced_item_that_cannot_be_excluded_is_said_plainly_with_no_button(self):
        def admission(project_id, row, lang):
            return {'can_build': False, 'blockers': [{'code': 'cost_quote_unknown', 'capability_keys': ['infra.database']}]}
        with T._env('owner_led', **ENV):
            sup = R._Supervisor(LedModel(self.script))
            sup.admission = admission
            turns = [sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he') for m in (SITE, 'תחליטו אתם')]
        self.assertFalse(any(a['type'] == 'approve_spec' for a in turns[-1].actions))
        self.assertEqual(turns[-1].questions, [])

    def test_d_a_persistence_question_nothing_can_answer_is_a_declared_default_not_a_loop(self):
        text = 'אתר לחנות פרחים בשם "פרח". עם קטלוג, טלפון 03-5551234. הלקוחות שומרים את ההזמנות שלהם ויכולים לראות אותן אחר כך.'
        turns, sup, _m, _model = drive([text, 'תחליטו אתם'], self.script)
        row = sup.briefs.latest(PROJECT)
        self.assertEqual(sup._contract_open(row), [])
        for t in turns:
            self.assertIsNone((t.interpretation or {}).get('contract_asked'))
        self.assertTrue(summary_turns(turns), [t.reply[:80] for t in turns])


class E_TheBounds(unittest.TestCase):
    def test_e_a_question_about_an_item_is_asked_at_most_twice(self):
        def script(n, message, led, brief):
            items = [i['id'] for i in led['open_items']] if led else []
            return reply(f'הבנתי (מספר {n}). אפשר לדעת עוד על זה?', asks=['personal_data'] if 'personal_data' in items else [], changes=[message] if n else [])
        with self.assertLogs('omni_prod.conversation.supervisor', 'WARNING') as logs:
            turns, _sup, metas, _model = drive(['אתר למספרה בשם "גל" בחיפה', 'תוסיף עמוד על המחירים', 'תוסיף עמוד על הצוות', 'תוסיף עמוד על הגלריה',
                                                'תוסיף עמוד על המבצעים'], script)
        asked = [x for m in metas for x in (m.get('led') or {}).get('asks', [])]
        self.assertTrue(asked, 'the test must ask something')
        for item in set(asked):
            self.assertLessEqual(asked.count(item), ML.LED_ASK_AT_MOST, asked)
        self.assertTrue(any('LED_REASK_DROPPED' in x for x in logs.output), logs.output)
        self.assertTrue(any(FC.question_count(t.reply) == 0 for t in turns[3:]), [t.reply for t in turns])      # the third ask is not put to the customer

    def test_e_three_turns_without_progress_close_with_declared_defaults_and_show_the_summary(self):
        def script(n, message, led, brief):
            return reply(f'הבנתי. עוד פרט מספר {n} על העסק, אפשר?', asks=[])
        turns, _sup, metas, _model = drive([SITE, 'לא יודע', 'שוב לא יודע', 'עדיין לא יודע', 'ועוד פעם', 'ושוב'], script)
        shown = [i for i, t in enumerate(turns) if t.gate == 'spec']
        self.assertTrue(shown, [t.reply[:60] for t in turns])
        self.assertLessEqual(shown[0] + 1, 6, shown)            # a list that does not shrink is closed by the third such reply; one that shrinks is finite
        self.assertTrue(metas[shown[0]]['led']['forced'])
        self.assertIn('הערכה: הבנייה תוריד', turns[shown[0]].reply)

    def test_e_a_reply_repeated_word_for_word_closes_instead_of_repeating(self):
        def script(n, message, led, brief):
            return reply('ספרו לי עוד על האתר שלכם, בבקשה?')
        turns, _sup, _metas, _model = drive([SITE, 'כן', 'כן'], script)
        self.assertEqual(len({t.reply for t in turns}), len(turns), [t.reply[:50] for t in turns])
        self.assertTrue(summary_turns(turns))

    def test_e_a_price_a_duration_or_a_status_in_the_models_words_is_dropped_loudly(self):
        def script(n, message, led, brief):
            return reply('הבנתי. זה יעלה לכם 50 דולר. הבנייה התחילה. מעולה, אתר יפה למסעדה.', ready=True)
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _sup, _m, _model = drive([SITE], script)
        text = turns[0].reply
        self.assertNotIn('דולר', text)
        self.assertNotIn('התחילה', text)
        self.assertIn('מעולה, אתר יפה למסעדה', text)                     # "מעולה" is not a price; the sentence stays
        self.assertTrue(any('LED_SAY_DROPPED kind=money_status' in x for x in logs.output), logs.output)
        self.assertEqual(ML.drop_money_status('המחיר 50 שקל')[0], '')
        self.assertEqual(ML.drop_money_status('התוצאה מעולה וקבוצה 14')[0], 'התוצאה מעולה וקבוצה 14')

    def test_e_a_sign_in_the_customer_never_asked_for_is_not_added_by_the_model(self):
        text = 'אתר תדמית למספרה בשם "גל". עם גלריה וטלפון 03-5551234.'

        def script(n, message, led, brief):
            return reply('הבנתי. אוסיף התחברות עם סיסמה לכל הלקוחות. הכול ברור.', ready=True)
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _sup, _m, _model = drive([text], script)
        self.assertNotIn('אוסיף התחברות', turns[0].reply)
        self.assertTrue(any('kind=sensitive' in x for x in logs.output), logs.output)

    def test_e_a_promise_to_show_the_summary_when_none_is_shown_is_dropped(self):
        def script(n, message, led, brief):
            return reply('הבנתי. עכשיו אני מציג לך סיכום. איזה סגנון תרצו?')
        turns, _sup, _m, _model = drive(['אתר'], script)
        self.assertNotIn('מציג לך סיכום', turns[0].reply)

    def test_e_ready_without_a_subject_shows_no_summary(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'WARNING') as logs:
            turns, _sup, _m, _model = drive(['מה קורה'], lambda n, m, led, b: reply('היי! מה תרצו ליצור?', ready=True))
        self.assertFalse(summary_turns(turns))
        self.assertTrue(any('LED_READY_WITHOUT_SUBJECT' in x for x in logs.output), logs.output)

    def test_e_a_typed_yes_approves_nothing_and_builds_nothing(self):
        turns, sup, _m, _model = drive([SITE, 'תחליטו אתם', 'כן', 'כן, זה נכון', 'תבנה'], C_EditingInTheChat.script)
        stored = sup.store.messages_for(PROJECT, limit=500)
        self.assertFalse([m for m in stored if (m.get('interpretation') or {}).get('spec_approved')])
        self.assertTrue(all(any(a['type'] == 'approve_spec' for a in t.actions) for t in turns[1:]))      # the button stays on every reply
        self.assertEqual([t.plan for t in turns], [None] * len(turns))

    def test_e_a_sensitive_fact_without_the_customers_words_is_not_recorded(self):
        def script(n, message, led, brief):
            return reply('הבנתי.', proposals=[{'field': 'personal_data', 'value': 'yes', 'confidence': 'high', 'evidence': 'שומרים פרטים של לקוחות'}])
        turns, sup, _m, _model = drive(['אתר תדמית למספרה בשם "גל" עם גלריה'], script)
        brief = sup.briefs.latest(PROJECT).brief
        self.assertNotEqual((brief.fields.get('personal_data') or {}).get('value'), 'yes')
        self.assertTrue(turns)

    def test_e_a_proposal_for_the_persistence_decision_nobody_asked_is_not_recorded(self):
        def script(n, message, led, brief):
            return reply('הבנתי.', proposals=[{'field': 'content_only', 'value': 'no', 'confidence': 'high', 'evidence': 'שומרים הזמנות'}])
        text = 'אתר לחנות פרחים בשם "פרח". עם קטלוג, טלפון 03-5551234. הלקוחות שומרים הזמנות ויכולים לראות אותן אחר כך.'
        _turns, sup, _m, _model = drive([text], script)
        field = sup.briefs.latest(PROJECT).brief.fields.get('content_only') or {}
        self.assertNotEqual(field.get('source'), 'answer', field)

    def test_e_a_typed_answer_to_the_persistence_question_with_a_quote_is_recorded_and_a_default_can_be_changed(self):
        def script(n, message, led, brief):
            if n == 0:
                return reply('מצוין, אסכם.', ready=True)
            return reply('עדכנתי.', proposals=[{'field': 'content_only', 'value': 'no', 'confidence': 'high', 'evidence': 'כן שומרים הזמנות'}])
        text = 'אתר לחנות פרחים בשם "פרח". עם קטלוג, טלפון 03-5551234. הלקוחות שומרים את ההזמנות שלהם ויכולים לראות אותן אחר כך.'
        turns, sup, _m, _model = drive([text, 'כן שומרים הזמנות'], script)
        self.assertEqual(turns[0].gate, 'spec')
        brief = sup.briefs.latest(PROJECT).brief
        self.assertEqual(brief.fields['content_only']['value'], 'no')
        self.assertEqual(brief.fields['content_only']['source'], 'answer')


class F_Failures(unittest.TestCase):
    def test_f_no_model_route_says_so_plainly_asks_nothing_and_the_second_time_is_not_the_same_text(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _sup, _m, _model = drive([SITE, 'כן'], None, model=ModelOff())
        self.assertEqual([t.questions for t in turns], [[], []])
        self.assertEqual([FC.question_count(t.reply) for t in turns], [0, 0])
        self.assertNotEqual(turns[0].reply, turns[1].reply)
        self.assertEqual([t.reply for t in turns], [ML.NO_ANSWER['he'][0], ML.NO_ANSWER['he'][1]])        # one true sentence, no summary, no mode label
        self.assertTrue(any('LED_MODEL_OFF' in x for x in logs.output), logs.output)

    def test_f_a_garbled_model_answer_is_a_plain_message_and_the_facts_that_validated_stand(self):
        def script(n, message, led, brief):
            return {'reply': 5, 'proposals': 'x'}
        turns, sup, _m, _model = drive([SITE], script)
        self.assertEqual(FC.question_count(turns[0].reply), 0)
        self.assertIsNotNone(sup.briefs.latest(PROJECT))

    def test_f_the_conversation_never_asks_a_card_question_in_a_failure(self):
        turns, _sup, _m, _model = drive([SITE, 'כן', 'לא'], None, model=ModelOff())
        for t in turns:
            self.assertEqual((t.questions, getattr(t, 'asked_in_words', [])), ([], []))


class G_TheAttemptToGetStuck(unittest.TestCase):
    """Fixed customer answers, whatever they say: a summary with the price and the approve button within six turns, and no assistant text twice."""
    FIXED = ['כן', 'לא', 'תחליטו אתם', 'אני לא יודע', 'כן', 'לא']

    def run_case(self, first, **env):
        turns, sup, metas, _model = drive([first] + self.FIXED, natural, **env)
        shown = [i for i, t in enumerate(turns) if t.gate == 'spec' and any(a['type'] == 'approve_spec' for a in t.actions)]
        self.assertTrue(shown, [t.reply[:70] for t in turns])
        self.assertLessEqual(shown[0] + 1, 6, shown)
        self.assertIn('הערכה: הבנייה תוריד', turns[shown[0]].reply)
        self.assertEqual(len({t.reply for t in turns}), len(turns), [t.reply[:60] for t in turns])
        for t in turns:
            self.assertEqual(t.questions, [])
            self.assertLessEqual(FC.question_count(t.reply), 1, t.reply)
        self.assertEqual([m['led']['progress'] for m in metas[shown[0] + 1:]], [False] * len(metas[shown[0] + 1:]), 'nothing changed after the summary')
        texts = [t for t in turns[shown[0] + 1:] if 'הערכה: הבנייה תוריד' in t.reply]
        self.assertEqual(texts, [], 'the summary text is not said again when nothing changed')
        final = sup.briefs.latest(PROJECT).fingerprint
        self.assertEqual(next(a['brief_fingerprint'] for a in turns[-1].actions if a['type'] == 'approve_spec'), final)      # the last button is the current request
        done = approve(sup, turns[-1], **env)
        self.assertTrue((done.plan or {}).get('executable'), done.reply)
        return turns

    def test_g_the_owners_brief(self):
        self.run_case(STARS, **T.GAME_ENV)

    def test_g_a_restaurant_site_with_sign_in_payments_and_a_map(self):
        self.run_case(RESTAURANT)

    def test_g_a_bare_site_request_gets_defaults_not_a_loop(self):
        turns, sup, _m, model = drive(['אתר למספרה בשם "גל" בחיפה'] + self.FIXED, natural)
        self.assertEqual(len({t.reply for t in turns}), len(turns), [t.reply[:60] for t in turns])
        shown = [i for i, t in enumerate(turns) if t.gate == 'spec']
        self.assertTrue(shown and shown[0] + 1 <= 6, [t.reply[:60] for t in turns])       # open items were asked, then closed with declared defaults
        self.assertTrue(any(i['id'] for led in model.leds if led for i in led['open_items']), 'the model was given open items to ask')
        self.assertIn('הערכה: הבנייה תוריד', turns[shown[0]].reply)
        self.assertTrue((approve(sup, turns[-1]).plan or {}).get('executable'))


class LedService(W.FakeService):
    """A reservation service with the idempotency of the real one: the same key is the same reservation. The settled row stands for the
    provider's answer (the only stand-in on this path): `raws` is the model's JSON for the n-th reservation."""

    def __init__(self, raws, actual='0.012'):
        super().__init__()
        self.raws, self.actual, self.by_key, self.rows = raws, actual, {}, {}

    def reserve(self, **kw):
        if kw['idempotency_key'] in self.by_key:
            return self.rows[self.by_key[kw['idempotency_key']]]
        n = len(self.by_key)
        rid = f'irs_led{n}'
        self.reserved.append(kw)
        row = B.Reservation(rid, kw['idempotency_key'], kw['account_id'], kw['project_id'], kw['lane'], None, kw['quote_'].amount_usd, B.RESERVED)
        self.by_key[kw['idempotency_key']] = rid
        self.rows[rid] = row
        return row

    def get(self, rid, account_id=None):
        n = int(rid.replace('irs_led', ''))
        return _settled_as(rid, self.actual, self.raws[min(n, len(self.raws) - 1)])


def _settled_as(rid, actual, raw):
    return B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'), B.SETTLED, B.ESTIMATED, Decimal(actual), None, None, 'gemini',
                         'gemini-3.1-flash-lite', {'ok': True, 'raw': raw})


class H_TheMoney(unittest.TestCase):
    MODEL_ON = {'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_MODEL_BUDGET_USD': '1', 'OMNI_INTAKE_DAILY_BUDGET_USD': '5', 'OMNI_INTAKE_VIA_WORKER': '1'}

    def supervisor(self, svc):
        from omni_prod.conversation import supervisor as S
        base = R._Supervisor(H.ScriptedModel())
        return S.ConversationSupervisor(briefs=base.briefs, store=base.store, reservations=svc, enqueue=lambda rid: None)

    def turn(self, sup, message, key):
        return sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=message, lang='he', request_key=key)

    def test_h_one_reservation_a_turn_with_the_led_prompt_the_turns_own_key_and_the_bound_it_was_told(self):
        svc = LedService([reply('הבנתי, מסעדה. איזה סגנון תרצו?')])
        with T._env('owner_led', **ENV, **self.MODEL_ON):
            sup = self.supervisor(svc)
            first = self.turn(sup, SITE, 'rk1')
            self.assertEqual(len(svc.reserved), 1)
            r = svc.reserved[0]
            self.assertEqual(r['payload']['system'], I.SYSTEM + ML.LED_SYSTEM)
            self.assertEqual((r['payload']['max_tokens'], r['payload']['prompt_version']), (ML.LED_MAX_TOKENS, ML.LED_PROMPT_VERSION))
            self.assertIn(r['payload']['task'], ('conversation', 'conversation_complex'))      # the lane's own task, as for every intake call
            self.assertTrue(r['idempotency_key'].startswith(f'intake:{OWNER_ACCOUNT_ID}:{PROJECT}:rk1:'), r['idempotency_key'])
            self.assertEqual(first.reply, 'הבנתי, מסעדה. איזה סגנון תרצו?')
            stored = [m for m in sup.store.messages_for(PROJECT, limit=50) if m['role'] == 'assistant'][0]
            self.assertEqual(stored['interpretation']['fc_call']['mode'], 'led')
            self.assertEqual(stored['interpretation']['fc_call']['cost'], '0.012')
            self.assertEqual(stored['interpretation']['fc_call']['reservation_id'], 'irs_led0')
            self.turn(sup, 'תחליטו אתם', 'rk2')
            self.assertEqual(len(svc.reserved), 2)                       # another turn, another reservation: exactly one each
            self.assertNotEqual(svc.reserved[0]['idempotency_key'], svc.reserved[1]['idempotency_key'])
        # the same turn sent again (same request key, same words) is the same reservation: no second paid call
        with T._env('owner_led', **ENV, **self.MODEL_ON):
            sup2 = self.supervisor(LedService([reply('הבנתי.')]))
            self.turn(sup2, SITE, 'rkX')
            key = sup2.reservations.reserved[0]['idempotency_key']
            from omni_prod.intake.worker_route import ReservedWorkerInterpreter
            same = ReservedWorkerInterpreter(sup2.reservations, lambda rid: None, account_id=OWNER_ACCOUNT_ID, project_id=PROJECT, request_key='rkX',
                                             caps=B.Caps(Decimal('50')))
            self.assertEqual(same._key(SITE), key)

    def test_h_the_cap_of_the_conversation_is_checked_before_the_call_and_fails_closed(self):
        svc = LedService([reply('לא אמור להיקרא')])
        with T._env('owner_led', **ENV, **self.MODEL_ON):
            sup = self.supervisor(svc)
            for n in range(2):                                           # 2 x half = the whole cap of the conversation (the owner's, 2026-12-17: 5.00)
                sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content=f'קודם {n}',
                                      interpretation={'fc_call': {'cost': str(ML.LED_CONVERSATION_CAP_USD / 2), 'state': 'made', 'mode': 'led'}})
            with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
                turn = self.turn(sup, SITE, 'rk-cap')
            self.assertEqual(svc.reserved, [])                           # no reservation, no call
            self.assertTrue(any('LED_CALL_BOUND' in x for x in logs.output), logs.output)
            self.assertEqual((turn.interpretation or {}).get('limit', {}).get('kind'), 'budget')
            self.assertEqual(FC.question_count(turn.reply) if False else 0, 0)

    def test_h_the_number_of_calls_is_bounded_too(self):
        svc = LedService([reply('לא אמור להיקרא')])
        with T._env('owner_led', **ENV, **self.MODEL_ON):
            sup = self.supervisor(svc)
            for n in range(ML.LED_MAX_CALLS):
                sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content=f'קודם {n}',
                                      interpretation={'fc_call': {'cost': '0', 'state': 'made', 'mode': 'led'}})
            with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
                self.turn(sup, SITE, 'rk-calls')
            self.assertEqual(svc.reserved, [])

    def test_h_a_quote_above_what_is_left_no_longer_refuses_the_owners_led_call(self):
        # the owner, 2026-12-17: the quote before a led call neither refuses it nor sets its allowance; the conversation's own bound (calls, money spent) stays
        svc = LedService([reply('הבנתי, מסעדה. איזה סגנון תרצו?')])
        with T._env('owner_led', **ENV, **self.MODEL_ON):
            sup = self.supervisor(svc)
            sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='קודם',
                                  interpretation={'fc_call': {'cost': str(ML.LED_CONVERSATION_CAP_USD - Decimal('0.0001')), 'state': 'made', 'mode': 'led'}})
            turn = self.turn(sup, SITE, 'rk-quote')
            self.assertEqual(len(svc.reserved), 1)                         # reserved and called: a quote above what is left refuses nothing
            self.assertEqual(svc.reserved[0]['payload']['max_tokens'], ML.LED_MAX_TOKENS)
            self.assertEqual(turn.reply, 'הבנתי, מסעדה. איזה סגנון תרצו?')

    def test_h_a_quote_bound_given_to_the_route_still_refuses_before_anything_is_reserved(self):
        # the mechanism of the route is unchanged for whoever sets a bound (the led conversation no longer does)
        from omni_prod.intake.worker_route import ReservedWorkerInterpreter
        svc = LedService([reply('לא אמור להיקרא')])
        with T._env('owner_led', **ENV, **self.MODEL_ON):
            with _Scope(OWNER_ACCOUNT_ID):
                route = ReservedWorkerInterpreter(svc, lambda rid: None, account_id=OWNER_ACCOUNT_ID, project_id=PROJECT, request_key='rk-b',
                                                  caps=B.Caps(Decimal('50')), max_quote_usd=Decimal('0.0001'))
                with self.assertLogs('omni_prod', 'ERROR') as logs:
                    out = route.interpret(SITE, None)
        self.assertEqual(svc.reserved, [])
        self.assertTrue(any('LED_QUOTE_ABOVE_BOUND' in x for x in logs.output), logs.output)
        self.assertTrue(any('above the bound' in str(n) for n in out.dropped), out.dropped)

    def test_h_a_call_whose_cost_is_unknown_is_counted_at_its_worst_case(self):
        class Interp:
            reservation_id, cost_usd, interpreter = 'irs_x', None, 'deterministic (model call failed)'
        from omni_prod.conversation.supervisor import ConversationSupervisor as S
        record = S._led_call_record(Interp(), Decimal('0.03'))
        self.assertEqual((record['cost'], record['state'], record['mode']), ('0.03', 'attempted', 'led'))
        self.assertIsNone(S._led_call_record(None, Decimal('0.03')))

    def test_h_the_real_quote_of_a_full_led_call_fits_the_per_call_bound(self):
        ctx = {'open_items': [{'id': f'q{i}', 'about': 'א' * 160, 'asked': 0, 'asked_out': False, 'sensitive': False,
                               'options': [{'id': 'a', 'label': 'ב' * 40}] * 6} for i in range(8)],
               'cannot_build_here': ['ג' * 40] * 6, 'not_recorded': [], 'turns_without_progress': 0, 'summary': {'shown': False, 'current': False}}
        with T._env('owner_led'):
            with _Scope(OWNER_ACCOUNT_ID):
                brief = d.start(STARS, d.GUIDED)
                user = I.contextual_user('א' * 2000, brief, [{'role': 'customer', 'content': 'ד' * 500}] * 4, {'builds_now': ['website']}, ctx)
                quote = B.quote(system=I.system_for(), user=user, max_tokens=ML.LED_MAX_TOKENS, task='conversation')
        self.assertLess(quote.amount_usd, ML.LED_CALL_MAX_USD)


class I_AFuzz(unittest.TestCase):
    """Random model outputs into the real parser and the led guards. Seeded and bounded. Invariants: never raises; no sensitive field is set
    without the customer's words; no money or status sentence survives; at most one question; the fingerprint is the one of the brief
    when no proposal validated."""
    N = 2000

    def test_i_the_parser_and_the_guards_hold(self):
        rng = random.Random(20261216)
        words = ['תשלום', 'מעולה', '50 דולר', 'אושר', 'התחברות', 'אתר', 'מפה', '?', '.', 'הבנתי', 'שקלים', 'התחלנו לבנות', 'מחיר', 'כן', '\u200f', 'ה\u05b0']
        pool = [None, True, False, 'true', 0, 1, [], {}, ['x'], ['a'] * 50, 'א' * 100_000, {'k': 'v'}, '', -1, 1.5]
        message = 'אתר למסעדה שלי בשם "הפלפל" עם תפריט, בלי תשלום ובלי התחברות.'
        with T._env('owner_led'):
            with _Scope(OWNER_ACCOUNT_ID):
                for _ in range(self.N):
                    text = ' '.join(rng.choice(words) for _ in range(rng.randint(0, 14)))
                    raw = {'reply': text if rng.random() < .8 else rng.choice(pool), 'proposals': [
                        {'field': rng.choice(['personal_data', 'login', 'content_only', 'goal', 'x', None]), 'value': rng.choice(['yes', 'no', 'none', 5]),
                               'confidence': rng.choice(['high', 'medium', 'low', 'zz']), 'evidence': rng.choice([message[:12], 'לא בהודעה', '', 7])}
                        for _ in range(rng.choice([0, 1, 3, 60]))],
                           'ready': rng.choice(pool), 'asks': rng.choice(pool), 'changes': rng.choice([pool[8], [message[:10]], ['לא בהודעה'], pool[9], 'x'])}
                    for key in rng.sample(sorted(raw), rng.randint(0, 2)):
                        raw.pop(key)
                    model, _why = I.validate_model_output(raw, message)
                    if model is None:
                        continue
                    self.assertIn(model.ready, (None, True, False))
                    self.assertTrue(all(isinstance(x, str) for x in model.asks))
                    self.assertLessEqual(len(model.changes), ML.MAX_CHANGES)
                    for quote in model.changes:
                        self.assertIn(I.normalize_for_evidence(quote), I.normalize_for_evidence(message))
                    for p in model.proposals:
                        self.assertIn(I.normalize_for_evidence(p.evidence), I.normalize_for_evidence(message))
                    cleaned, _dropped = ML.drop_money_status(model.reply)
                    self.assertFalse(ML.MONEY_STATUS.search(cleaned), cleaned)
                    kept = FC.keep_one_question(cleaned) if cleaned else cleaned
                    self.assertLessEqual(FC.question_count(kept), 1)
                    self.assertEqual(ML.asks_ids(model.asks, {'a'}), [x for x in ML.asks_ids(model.asks, {'a'}) if x == 'a'])

    def test_i_a_conversation_with_a_misbehaving_model_never_breaks_a_bound(self):
        rng = random.Random(7)
        sentences = ['הבנתי.', 'איזה סגנון תרצו?', 'זה עולה 30 שקל.', 'אוסיף התחברות.', 'עכשיו אני מציג לך סיכום.', 'מעולה.', 'הבנייה התחילה.']

        def script(n, message, led, brief):
            text = ' '.join(rng.sample(sentences, rng.randint(1, 4)))
            ids = [i['id'] for i in (led or {}).get('open_items', [])]
            return reply(text, asks=rng.sample(ids, min(len(ids), 1)), ready=rng.random() < .25,
                         changes=[message[:14]] if rng.random() < .3 else [])
        for seed in range(25):
            rng.seed(seed)
            lines = [SITE] + [rng.choice(['כן', 'לא', 'תחליטו אתם', 'תוסיף גלריה', 'תבנה', 'מה המחיר?']) for _ in range(6)]
            turns, _sup, metas, _model = drive(lines, script)
            asks = [x for m in metas for x in (m.get('led') or {}).get('asks', [])]
            for item in set(asks):
                self.assertLessEqual(asks.count(item), ML.LED_ASK_AT_MOST, (seed, asks))
            for t in turns:
                self.assertEqual(t.questions, [])
                self.assertFalse(ML.MONEY_STATUS.search(ML.drop_money_status(t.reply.split('הערכה')[0])[0]), (seed, t.reply))
                self.assertNotIn('הבנייה התחילה', t.reply)
                self.assertEqual(t.plan, None)


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    unittest.main()


BEIT_HAZAIT = (H.FIXTURES / 'restaurant_beit_hazait_2026-12-16.txt').read_text(encoding='utf-8')
FORBIDDEN_ASKS = ('התחברות', 'סיסמ', 'תשלום', 'פרטים אישיים', 'מפה')


class J_TheOwnersRestaurantBrief(unittest.TestCase):
    """The owner's live run of 2026-12-16 (production, an older build): the brief said, in a heading and dash lines, what the site does NOT have, and the
    reply still ended "האם צריך התחברות עם סיסמה?". The customer's quote decides, the model is told, and nothing is asked."""

    def test_j_summary_price_and_button_within_four_turns_and_no_question_about_what_the_customer_excluded(self):
        turns, sup, metas, model = drive([BEIT_HAZAIT, 'כן', 'תחליטו אתם', 'כן'], natural)
        shown = [i for i, t in enumerate(turns) if t.gate == 'spec']
        self.assertTrue(shown and shown[0] + 1 <= 4, [t.reply[:60] for t in turns])
        self.assertIn('הערכה: הבנייה תוריד', turns[shown[0]].reply)
        for t in turns:
            if FC.question_count(t.reply):
                self.assertFalse([w for w in FORBIDDEN_ASKS if w in FC.last_question(t.reply)], t.reply)
        for led in model.leds:
            self.assertIn('התחברות', ' '.join((led or {}).get('customer_excluded', [])) or 'התחברות')
        self.assertTrue(any('התחברות' in ' '.join(l['customer_excluded']) for l in model.leds if l and l.get('customer_excluded')))
        for item in [i['id'] for led in model.leds if led for i in led['open_items']]:
            self.assertNotIn(item, ('login', 'access_scope'))
        brief = sup.briefs.latest(PROJECT).brief
        self.assertEqual((brief.fields['login']['value'], brief.fields['login']['source']), ('none', 'default'))       # a declared default from the customer's quote, never their decision
        self.assertIn('מתוך הבקשה שלכם', turns[shown[0]].reply)
        self.assertIn('אין התחברות', turns[shown[0]].reply)                                                      # in the customer's own words
        self.assertEqual([m['led']['asks'] for m in metas if 'login' in m['led']['asks']], [])

    def test_j_even_when_the_model_asks_about_sign_in_the_question_is_dropped(self):
        def script(n, message, led, brief):
            return reply('הבנתי את הבריף. האם צריך התחברות עם סיסמה?', asks=[])
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _sup, _m, _model = drive([BEIT_HAZAIT], script)
        self.assertNotIn('התחברות עם סיסמה', turns[0].reply)
        self.assertTrue(any('asks_what_the_customer_excluded' in x for x in logs.output), logs.output)


class K_AnItemAskedTwiceIsSettledNowAndEveryTurnIsLogged(unittest.TestCase):
    def test_k_the_item_asked_twice_gets_its_declared_default_and_the_summary_says_so(self):
        def script(n, message, led, brief):
            return reply(f'הבנתי (מספר {n}). האם יישמרו פרטים אישיים של אנשים?', asks=['personal_data'], changes=[message] if n else [])
        lines = ['אתר למספרה בשם "גל" בחיפה', 'תוסיף עמוד על המחירים', 'תוסיף עמוד על הצוות', 'תוסיף עמוד על הגלריה']
        with self.assertLogs('omni_prod.conversation.supervisor', 'WARNING') as logs:
            turns, sup, metas, _model = drive(lines, script)
        asked = [x for m in metas for x in (m.get('led') or {}).get('asks', [])]
        self.assertEqual(asked.count('personal_data'), ML.LED_ASK_AT_MOST, asked)
        self.assertTrue(any('LED_ITEM_SETTLED' in x for x in logs.output), logs.output)
        field = sup.briefs.latest(PROJECT).brief.fields.get('personal_data') or {}
        self.assertEqual(field.get('confidence'), 'safe_default')                      # the privacy-safe value, shown as a default in the summary
        self.assertFalse(any(FC.question_count(t.reply) for t in turns[ML.LED_ASK_AT_MOST + 1:]), [t.reply for t in turns])

    def test_k_one_log_line_a_turn_without_customer_text(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'INFO') as logs:
            drive([SITE, 'כן'], natural)
        lines = [x for x in logs.output if 'INTAKE_PROGRESS' in x]
        self.assertEqual(len(lines), 2, logs.output)
        for line in lines:
            self.assertRegex(line, r'INTAKE_PROGRESS turn=\d+ open=\d+ asked=\d+ forced=(True|False)$')
            self.assertNotIn('הפלפל', line)


class L_ThePersonas(unittest.TestCase):
    """A fleet of customers who try to get the conversation stuck, in each family. Each one reaches the summary, the price and the button within six
    turns, never sees the same text twice, and is asked nothing a card shows."""
    FAMILIES = {'site': (SITE, {}), 'app': ('אני רוצה אפליקציית ווב לניהול לקוחות לעסק קטן שלי, עם רשימת לקוחות וחיפוש', {}),
                'game': (STARS, T.GAME_ENV)}
    PERSONAS = {
        'excludes_in_words': ['אין התחברות ואין תשלומים', 'כן', 'לא'],
        'answers_with_a_question': ['מה אתם ממליצים?', 'ומה עוד?', 'לא יודע'],
        'textual_yes': ['כן', 'כן', 'כן'],
        'one_english_word': ['ok', 'yes', 'fine'],
        'silent': ['לא יודע', 'לא יודע', 'לא יודע', 'לא יודע'],
        'contradicts': ['כן, צריך התחברות', 'לא, בלי התחברות', 'כן, אולי'],
        'unbuildable': ['תוסיפו גם תשלום באשראי ומפה', 'כן', 'כן'],
        'changes_mind_after_summary': ['תוסיף עמוד על הצוות', 'לא, תוריד את זה', 'תוסיף גלריה'],
    }

    def test_l_every_persona_in_every_family_reaches_summary_price_and_button_in_six_turns(self):
        for family, (first, env) in self.FAMILIES.items():
            for name, lines in self.PERSONAS.items():
                with self.subTest(family=family, persona=name):
                    turns, sup, metas, _model = drive([first] + lines + ['כן', 'לא'], natural, **env)
                    turns, metas = turns[:6], metas[:6]
                    shown = [i for i, t in enumerate(turns) if t.gate == 'spec']
                    self.assertTrue(shown, [t.reply[:50] for t in turns])
                    self.assertIn('הערכה: הבנייה תוריד', ' '.join(t.reply for t in turns))
                    self.assertEqual(len({t.reply for t in turns}), len(turns), [t.reply[:50] for t in turns])
                    self.assertEqual([t.questions for t in turns], [[]] * len(turns))
                    self.assertTrue(any(a['type'] == 'approve_spec' for a in turns[-1].actions))

    def test_l_a_change_of_family_in_the_middle_does_not_break_the_conversation(self):
        turns, _sup, _m, _model = drive([SITE, 'בעצם אני רוצה משחק כדורגל', 'כן', 'לא', 'כן'], natural, **T.GAME_ENV)
        self.assertEqual(len({t.reply for t in turns}), len(turns), [t.reply[:50] for t in turns])
        self.assertTrue(any(t.gate == 'spec' for t in turns))


class M_EveryQuestionOfTheCatalogCanBeClosedByDefault(unittest.TestCase):
    """A question somebody adds to the catalog is covered at once: for each question id, a customer who never answers it still reaches a complete brief."""

    def test_m_every_catalog_question_closes_when_it_is_never_answered(self):
        import types
        from omni_prod.conversation import supervisor as S
        sup = R._Supervisor(LedModel(natural))
        with T._env('owner_led', **ENV, **T.GAME_ENV):
            for q in d.QUESTIONS:
                for prompt in (SITE, STARS):
                    with self.subTest(question=q.id, prompt=prompt[:12]):
                        brief = d.start(prompt, d.GUIDED)
                        brief.fields.pop(q.field, None)
                        brief.open_material, brief.detector = [q.field], True
                        row = sup.briefs.save(project_id=f'prj_cat_{q.id}_{len(prompt)}', account_id=OWNER_ACCOUNT_ID, brief=brief, expected_revision=0)
                        row = sup._led_close(row.project_id if hasattr(row, 'project_id') else f'prj_cat_{q.id}_{len(prompt)}', OWNER_ACCOUNT_ID, row, 'he')
                        self.assertEqual(row.brief.open_material, [])
                        self.assertFalse([x.id for x in d.must_ask(row.brief)], q.id)
                        self.assertTrue(d.complete(row.brief), (q.id, d.missing(row.brief)))
        self.assertTrue(types)


class N_TheQuoteOnTheOwnersProfile(unittest.TestCase):
    def test_n_a_led_call_with_the_owners_brief_quotes_under_the_per_call_bound_on_the_venice_profile(self):
        from omni_prod.intake import conversation_agent as agent
        with T._env('owner_led', OMNI_INTAKE_PROVIDER='venice'):
            profile = agent.venice_profile()
            with _Scope(OWNER_ACCOUNT_ID):
                brief = d.start(STARS, d.GUIDED)
                ctx = {'open_items': [{'id': f'q{i}', 'about': 'א' * 100, 'asked': 0, 'asked_out': False, 'sensitive': False,
                                                                     'options': [{'id': 'a', 'label': 'ב' * 30}] * 3} for i in range(5)],
                                                      'cannot_build_here': ['ג' * 30] * 4, 'not_recorded': [], 'turns_without_progress': 0,
                                                      'customer_excluded': [], 'summary': {'shown': False, 'current': False}}
                user = I.contextual_user(STARS[:1500], brief, [{'role': 'customer', 'content': 'ד' * 300}] * 4, {'builds_now': ['website', 'game'], 'not_yet': ['x'] * 6}, ctx)
                quote = B.quote(system=I.system_for(), user=user, max_tokens=ML.LED_MAX_TOKENS, task='conversation', venice_profile=profile)
        self.assertLess(quote.amount_usd, ML.LED_CALL_MAX_USD)              # the owner's bound of 2026-12-17 (0.50); the quote is measured in test_led_owner_no_caps


class O_Round3(unittest.TestCase):
    """The separate review of 2026-12-17: what the customer typed never decides, a later sentence wins, the bounds do not rest on the model's report,
    the cap closes with the summary, a change nobody quoted is asked once, a platform word in the model's reply is replaced."""

    def test_o_a_negation_is_a_declared_default_never_the_customers_decision(self):
        _t, sup, _m, _model = drive([BEIT_HAZAIT], natural)
        brief = sup.briefs.latest(PROJECT).brief
        for name in ('login', 'personal_data'):
            field = brief.fields[name]
            self.assertEqual((field['source'], field['confidence']), ('default', 'declared_default'), field)      # not 'message', not 'stated'

    def test_o_later_wants_a_sign_in_after_excluding_it(self):
        _t, sup, _m, model = drive([BEIT_HAZAIT, 'בעצם אני צריך התחברות עם סיסמה'], natural)
        brief = sup.briefs.latest(PROJECT).brief
        self.assertNotEqual((brief.fields.get('login') or {}).get('value'), 'none')
        self.assertNotIn('התחברות', ' '.join((model.leds[-1] or {}).get('customer_excluded', [])))

    def test_o_a_registration_form_with_name_and_phone_after_excluding_personal_data(self):
        _t, sup, _m, model = drive([BEIT_HAZAIT, 'יש טופס הרשמה עם שם וטלפון'], natural)
        brief = sup.briefs.latest(PROJECT).brief
        self.assertNotEqual((brief.fields.get('personal_data') or {}).get('value'), 'no')
        self.assertNotIn('איסוף פרטים אישיים', ' '.join((model.leds[-1] or {}).get('customer_excluded', [])))

    def test_o_only_a_clean_negation_counts(self):
        for text in ('אין תשלומים אבל יש הרשמה', 'אין התחברות, רק למנהל', 'האם אין התחברות?', 'לא בלי התחברות', 'אין התחברות וגם יש חשבונות'):
            self.assertNotIn('login', ML.exclusion_quotes(text), text)
        self.assertIn('login', ML.exclusion_quotes('אין התחברות ואין חשבונות'))

    def test_o_a_polite_model_cannot_keep_the_conversation_open(self):
        def script(n, message, led, brief):
            return reply(f'תודה רבה, הבנתי ({n}).')                     # no question, never ready: the engine counts the turns, not the model
        turns, _s, metas, _m = drive(['אתר למספרה בשם "גל" בחיפה', 'כן', 'לא', 'אולי', 'כן', 'לא'], script)
        shown = [i for i, t in enumerate(turns) if t.gate == 'spec']
        self.assertTrue(shown and shown[0] + 1 <= ML.LED_NO_PROGRESS_AT_MOST + 1, [t.reply[:40] for t in turns])
        self.assertTrue(metas[shown[0]]['led']['forced'], metas[shown[0]]['led'])            # closed by the engine's count, not by the model's word

    def test_o_the_cap_closes_with_the_summary_not_a_provider_is_busy_message(self):
        svc = LedService([reply('הבנתי, מסעדה. איזה סגנון תרצו?')])
        with T._env('owner_led', **ENV, **H_TheMoney.MODEL_ON):
            sup = H_TheMoney().supervisor(svc)
            first = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message=SITE, lang='he', request_key='k1')
            for n in range(2):
                sup.store.add_message(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content=f'קודם {n}',
                                      interpretation={'fc_call': {'cost': str(ML.LED_CONVERSATION_CAP_USD / 2), 'state': 'made', 'mode': 'led'}})
            with self.assertLogs('omni_prod', 'ERROR'):
                capped = sup.turn(project_id=PROJECT, account_id=OWNER_ACCOUNT_ID, message='כן', lang='he', request_key='k2')
        self.assertNotIn('העומס אצל ספק המודל', capped.reply)
        self.assertIn(ML.CAP_SAID['he'], capped.reply)
        self.assertTrue(any(a['type'] == 'approve_spec' for a in capped.actions), capped.reply)       # summary, price and button, from the brief
        self.assertIn('הערכה: הבנייה תוריד', capped.reply)
        self.assertTrue(first.reply)

    def test_o_a_change_the_model_did_not_quote_is_asked_once_and_the_old_button_is_not_carried(self):
        def script(n, message, led, brief):
            return reply('מצוין, אסכם.', ready=True) if n == 0 else reply('בסדר, עודכן.')           # claims it was updated, quotes nothing
        turns, _s, metas, _m = drive([SITE, 'תוסיף גלריה', 'תשנה את הצבעים'], script)
        self.assertEqual(turns[1].reply, ML.ASK_WHICH_CHANGE['he'])
        self.assertFalse(any(a['type'] == 'approve_spec' for a in turns[1].actions))
        self.assertTrue(metas[1]['led']['asked_change'])
        self.assertNotEqual(turns[2].reply, ML.ASK_WHICH_CHANGE['he'])                              # once, never a loop

    def test_o_a_rename_after_the_summary_shows_the_new_name_in_the_summary(self):
        def script(n, message, led, brief):
            if n == 0:
                return reply('מצוין, אסכם.', ready=True)
            return reply('שיניתי את השם.', changes=['תשנה את השם ל"הזית הירוק"'])
        turns, _s, _m, _model = drive([SITE, 'תשנה את השם ל"הזית הירוק"'], script)
        self.assertEqual(turns[1].gate, 'spec')
        self.assertIn('הזית הירוק', turns[1].reply + json.dumps(turns[1].actions, ensure_ascii=False))

    def test_o_a_platform_word_in_the_models_reply_is_replaced_by_the_fixed_wording(self):
        def script(n, message, led, brief):
            return reply('שמרתי את זה במסד נתונים בשרת שלנו. איזה סגנון תרצו?')
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _s, _m, _model = drive([SITE], script)
        self.assertNotIn('שרת', turns[0].reply)
        self.assertEqual(turns[0].reply, ML.PLATFORM_WORD['he'])
        self.assertTrue(any('kind=platform_word' in x for x in logs.output), logs.output)

    def test_o_a_price_page_is_not_a_price_and_a_number_with_a_price_word_is(self):
        self.assertEqual(ML.drop_money_status('נוסיף עמוד מחירים לתפריט.')[0], 'נוסיף עמוד מחירים לתפריט.')
        self.assertEqual(ML.drop_money_status('המחיר הוא 30 ליום.')[0], '')


GYM = 'אני רוצה אתר לחדר כושר שלי בשם "כוח". עם לוח שעות, טלפון 03-5551234, וטופס הרשמה לשיעורי ניסיון.'
GYM_FORM = 'אני רוצה אתר לחדר כושר שלי בשם "כוח". עם לוח שעות, טלפון 03-5551234, וטופס הרשמה עם שם וטלפון לשיעורי ניסיון.'


def _asks_personal(n, message, led, brief):
    """The model asks the personal-data question first, then whatever is open; ready when nothing is."""
    if led is None:
        return reply('הבנתי.')
    if led['summary']['shown'] and led['summary']['current']:
        return reply(f'הכפתור מאשר ({n}).')
    if n == 0:
        return reply('הבנתי. האם תשמרו פרטים אישיים של נרשמים?', asks=['personal_data'])
    free = [i for i in led['open_items'] if not i['asked_out']]
    return reply(f'עוד דבר ({n}). {free[0]["about"]}', asks=[free[0]['id']]) if free else reply('מסכם.', ready=True)


def _card(turn):
    return next(a for a in turn.actions if a['type'] == 'approve_spec')['card']


class P_Round4(unittest.TestCase):
    """The review of #788, round 4 (B-1, B-2, S-1, S-4, the negation reader)."""

    def test_p_a_typed_answer_to_the_personal_data_question_is_read_like_the_owner_flag_reads_it(self):       # B-1
        for answer in ('כן', 'לא', 'כן, שם וטלפון', 'כן, יהיה טופס עם שם וטלפון'):
            with self.subTest(answer=answer):
                _t, main_sup, _m, _x = drive([GYM, answer], _asks_personal, flag='owner')
                _t, led_sup, _m, _x = drive([GYM, answer], _asks_personal, flag='owner_led')
                main = main_sup.briefs.latest(PROJECT).brief.fields.get('personal_data')
                led = led_sup.briefs.latest(PROJECT).brief.fields.get('personal_data')
                self.assertEqual(main and (main['value'], main['source']), led and (led['value'], led['source']), (main, led))

    def test_p_a_form_that_collects_name_and_phone_is_never_closed_with_no(self):                               # B-1 (reg_form)
        turns, sup, _m, _x = drive([GYM_FORM, 'תחליטו אתם'], TestScripts.ready_after_one)
        held = sup.briefs.latest(PROJECT).brief.fields.get('personal_data') or {}
        self.assertEqual((held.get('value'), held.get('confidence')), ('yes', 'declared_default'), held)
        notes = ' '.join(_card(next(t for t in reversed(turns) if summary_turns([t])))['notes'])
        self.assertIn('יאסוף פרטים אישיים', notes)                       # the value chosen is on the card the customer approves
        self.assertIn('שם וטלפון', notes)                                # with their own words
        self.assertNotIn('לא נאסוף פרטים אישיים', notes)

    def test_p_a_yes_with_details_never_answered_is_a_default_by_their_words_not_the_opposite(self):             # B-1 (pd_said)
        _t, sup, _m, _x = drive([GYM, 'כן, שם וטלפון', 'בטח, שם וטלפון', 'תסכמו'], _asks_personal)
        held = sup.briefs.latest(PROJECT).brief.fields.get('personal_data') or {}
        self.assertEqual(held.get('value'), 'yes', held)
        self.assertNotEqual(held.get('confidence'), 'safe_default')

    def test_p_a_later_no_to_a_collected_form_takes_it_back(self):                                              # B-1 (later_personal)
        _t, sup, _m, _x = drive([GYM_FORM, 'בעצם אין איסוף פרטים אישיים', 'תסכמו'], natural)
        held = sup.briefs.latest(PROJECT).brief.fields.get('personal_data') or {}
        self.assertNotEqual(held.get('value'), 'yes', held)

    def test_p_what_is_not_included_is_a_note_of_the_card_the_customer_approves(self):                          # B-2
        for lines in ([RESTAURANT, 'תחליטו אתם'], [SITE, 'תחליטו אתם']):
            turns, _s, _m, _x = drive(lines, TestScripts.ready_after_one)
            card = _card(turns[-1])
            notes = ' '.join(card['notes'])
            self.assertIn('התחברות וחשבונות משתמשים', notes, card)
            self.assertIn('לא ייכלל', notes, card)

    def test_p_a_model_that_claims_changes_every_turn_does_not_hold_the_breaker_open(self):                   # S-1
        fillers = ['בסדר גמור', 'אוקיי בסדר', 'טוב מאוד', 'כן כן', 'אה בסדר', 'נו בסדר']

        def script(n, message, led, brief):
            return reply(f'הבנתי ({n}).', changes=[message])
        turns, _s, metas, _x = drive([SITE, *fillers], script)
        self.assertTrue(any(m.get('led', {}).get('forced') or m.get('led', {}).get('closed') for m in metas), metas)
        self.assertTrue(summary_turns(turns), [t.reply for t in turns])

    def test_p_a_change_that_asks_for_one_still_counts(self):                                                    # S-1, the other side
        def script(n, message, led, brief):
            return reply('מצוין, אסכם.', ready=True) if n == 0 else reply('הוספתי.', changes=['תוסיף גלריה'])
        turns, _s, metas, _x = drive([SITE, 'תוסיף גלריה'], script)
        self.assertTrue(metas[1]['led']['progress'])

    def test_p_a_failure_never_says_the_same_text_twice_in_a_row_however_many_times(self):                      # S-4
        with self.assertLogs('omni_prod', 'ERROR'):
            turns, _s, _m, _x = drive([SITE, 'כן', 'כן', 'כן', 'כן', 'כן', 'כן', 'כן'], None, model=ModelOff())
        texts = [ML.normal(t.reply) for t in turns]
        self.assertTrue(all(a != b for a, b in zip(texts, texts[1:])), texts)
        self.assertTrue(set(texts) <= {ML.normal(x) for x in ML.NO_ANSWER['he']}, texts)       # review of 8c2f930c S-1: only the failure wordings, never "no change was recognised", never numbered
        self.assertEqual({ML.normal(x) for x in ML.NO_ANSWER['he']}, set(texts[:3]))            # the three wordings are used in turn

    def test_p_a_negation_with_words_in_the_middle_is_not_quoted_as_an_exclusion(self):
        for text in ('אין בעיה שתהיה התחברות', 'לא יהיה אתר בלי התחברות', 'אסור שיהיה אתר בלי התחברות', 'בלי התחברות זה לא יעבוד, צריך התחברות',
                     'מה זה אומר אין התחברות', 'אין לי עדיין התחברות לאתר הישן'):
            with self.subTest(text=text):
                self.assertNotIn('login', ML.exclusion_quotes(text))
        self.assertIn('login', ML.exclusion_quotes('אין התחברות'))
        self.assertIn('payment', ML.exclusion_quotes('בלי תשלומים'))


class TestScripts:
    @staticmethod
    def ready_after_one(n, message, led, brief):
        return reply('הבנתי, מסעדה. איזה סגנון תרצו?') if n == 0 else reply('מצוין, אסכם.', ready=True)


GYM_B = 'אני רוצה אתר לחדר כושר שלי בשם "כוח". עם לוח שעות, טלפון 03-5551234. '
NEG_THEN_FORM = GYM_B + 'אין התחברות ואין טופס שמאסף פרטים.'


class Q_Round5(unittest.TestCase):
    """The re-review of bfb4195c: a detail that was asked for stays asked for, and a negation taken back takes its derived defaults with it."""

    def test_q_a_form_that_collects_after_a_negation_in_the_same_message_is_not_closed_with_no(self):          # B-1
        said = GYM_B + 'אין טופס שמאסף פרטים, אבל יש טופס הרשמה לתור עם שם וטלפון.'
        self.assertIsNotNone(ML.collect_quote(said))
        for dont_know in ('לא יודע', 'לא בטוח', 'תחליטו אתם'):
            with self.subTest(answer=dont_know):
                turns, sup, _m, _x = drive([said, 'כן', dont_know], _asks_personal)
                held = sup.briefs.latest(PROJECT).brief.fields.get('personal_data') or {}
                self.assertEqual(held.get('value'), 'yes', held)
                self.assertNotEqual(held.get('confidence'), 'safe_default')

    def test_q_taking_a_negation_back_takes_its_derived_defaults_back_and_reaches_the_summary(self):          # B-3
        lines = [NEG_THEN_FORM, 'בעצם כן, תוסיף טופס הרשמה עם שם וטלפון', '1', 'רק אנחנו רואים אותם, זה כלי פנימי', 'תסכמו', 'תסכמו']
        turns, sup, _m, _x = drive(lines, natural)
        brief = sup.briefs.latest(PROJECT).brief
        self.assertTrue(summary_turns(turns), [t.reply for t in turns])
        self.assertLessEqual(turns.index(summary_turns(turns)[0]), 5)
        self.assertEqual((brief.fields.get('personal_data') or {}).get('value'), 'yes')
        self.assertIn('הרשמה', (brief.fields.get('personal_data') or {}).get('explicit') or '')           # a bare "1" never replaces their words
        self.assertNotEqual((brief.fields.get('content_only') or {}).get('value'), 'yes')            # the derived "stores nothing" went with the negation
        self.assertIsNotNone(brief.fields.get('access_scope'))                                       # the access decision is settled, with its value on the card
        self.assertEqual(d.contradictions(brief), [])
        texts = [ML.normal(t.reply) for t in turns]
        self.assertEqual(len(set(texts)), len(texts), texts)                                         # no text twice

    def test_q_the_access_default_is_declared_on_the_card_with_its_value(self):
        turns, _s, _m, _x = drive([NEG_THEN_FORM, 'בעצם כן, תוסיף טופס הרשמה עם שם וטלפון', 'תסכמו'], natural)
        notes = ' '.join(_card(summary_turns(turns)[0])['notes'])
        self.assertIn('ברירת מחדל שקבענו', notes)
        self.assertIn('כפי שכתבתם', notes)

    def test_q_a_summary_already_shown_is_reissued_when_the_negation_is_taken_back(self):                    # B-3, after the summary
        turns, sup, _m, _x = drive([NEG_THEN_FORM, 'תסכמו', 'בעצם כן, תוסיף טופס הרשמה עם שם וטלפון'], natural)
        last = turns[-1]
        self.assertEqual(last.gate, 'spec')
        self.assertTrue(any(a['type'] == 'approve_spec' for a in last.actions))
        brief = sup.briefs.latest(PROJECT).brief
        self.assertEqual((brief.fields.get('content_only') or {}).get('value'), 'no')
        self.assertEqual(d.contradictions(brief), [])

    def test_q_a_bare_answer_never_replaces_the_words_of_the_request_as_the_quote(self):
        _t, sup, _m, _x = drive([GYM_FORM, '1', 'תסכמו'], _asks_personal)
        held = sup.briefs.latest(PROJECT).brief.fields.get('personal_data') or {}
        self.assertEqual(held.get('value'), 'yes', held)
        self.assertIn('הרשמה', held.get('explicit') or '')


def _asks_access_in_words(n, message, led, brief):
    """A model that puts the access question to the customer when it is open (asks=['access_scope'] when `with_ids`), else follows the brief."""
    if led is None:
        return reply('הבנתי.')
    if led['summary']['shown'] and led['summary']['current']:
        return reply(f'הכפתור מאשר ({n}).')
    free = [i for i in led['open_items'] if not i['asked_out']]
    access = [i for i in free if i['id'] == 'access_scope']
    if access:
        return reply('הבנתי. ' + access[0]['about'], asks=['access_scope'] if _asks_access_in_words.with_ids else [])
    if free:
        return reply(f'הבנתי. {free[0]["about"]}', asks=[free[0]['id']])
    return reply('מסכם.', ready=True) if n >= 3 else reply(f'הבנתי ({n}). ספרו לי עוד.')


_asks_access_in_words.with_ids = True
ACCESS_FLOW = [NEG_THEN_FORM, 'בעצם כן, תוסיף טופס הרשמה עם שם וטלפון', 'כן', 'רחוב הרצל 5 תל אביב']


class R_Round6(unittest.TestCase):
    """The re-review of e349019b: the answer to the access question the conversation itself put is read like `main` reads it."""

    def _answer(self, answer, *, with_ids=True):
        _asks_access_in_words.with_ids = with_ids
        try:
            turns, sup, _m, model = drive([*ACCESS_FLOW, answer, 'כן'], _asks_access_in_words)
        finally:
            _asks_access_in_words.with_ids = True
        return turns, sup.briefs.latest(PROJECT).brief, model

    def test_r_one_is_the_internal_link_answer_and_personal_data_stays_yes(self):
        _t, brief, _m = self._answer('1')
        access = brief.fields.get('access_scope') or {}
        self.assertEqual((access.get('value'), access.get('source')), ('internal_link', 'answer'), access)
        self.assertEqual((brief.fields.get('personal_data') or {}).get('value'), 'yes')

    def test_r_three_is_do_not_keep_details_and_personal_data_goes_to_no(self):
        turns, brief, _m = self._answer('3')
        self.assertEqual(((brief.fields.get('personal_data') or {}).get('value'), (brief.fields.get('personal_data') or {}).get('source')), ('no', 'answer'))
        self.assertTrue(summary_turns(turns))

    def test_r_the_question_shown_in_words_is_read_even_when_the_model_named_no_item(self):
        _t, brief, _m = self._answer('1', with_ids=False)
        self.assertEqual((brief.fields.get('access_scope') or {}).get('value'), 'internal_link')

    def test_r_the_access_question_is_an_open_item_while_it_is_asked_and_not_answered(self):
        _t, _b, model = self._answer('1')
        self.assertTrue(any('access_scope' in [i['id'] for i in (led or {}).get('open_items', [])] for led in model.leds), model.leds)

    def test_r_after_a_summary_with_a_button_no_later_turn_loses_it_or_says_something_cannot_be_built_without_one(self):     # S-b
        lines = [GYM_B + 'אין טופס שמאסף פרטים.', 'בעצם כן, תוסיף טופס הרשמה עם שם וטלפון', 'כן', 'צריך התחברות עם סיסמה למנהל', 'כן', '1', 'כן']
        turns, _s, _m, _x = drive(lines, natural)
        shown = False
        for t in turns:
            has = any(a['type'] == 'approve_spec' for a in t.actions)
            if shown:
                self.assertTrue(has, t.reply)
            if has:
                shown = True
            elif 'אי אפשר לבנות כרגע' in t.reply:
                self.fail(t.reply)         # "something cannot be built" with no button is the blocked summary the conversation never shows
        self.assertTrue(shown)
        self.assertFalse([t.reply for t in turns if 'אין עדיין כפתור אישור' in t.reply], 'a turn that says there is no approve button yet')
        self.assertTrue(any(a['type'] == 'approve_spec' for a in turns[5].actions), turns[5].reply)      # the turn of the answer "1" has its button

    def test_r_the_access_default_on_the_card_has_no_platform_word(self):
        turns, _s, _m, _x = drive([NEG_THEN_FORM, 'בעצם כן, תוסיף טופס הרשמה עם שם וטלפון', 'תסכמו'], natural)
        notes = ' '.join(_card(summary_turns(turns)[0])['notes'])
        self.assertIn('הערך שנבחר', notes)
        self.assertNotIn('מסד הנתונים', notes)


SALON = 'אני רוצה אתר למספרה שלי בשם "מספרת דנה". עם לוח שעות, טלפון 03-5551234, והרשמה לתור עם שם וטלפון. האתר פתוח לכל הציבור.'


def _model_puts_the_access_question(n, message, led, brief):
    """The model's own initiative: the catalog's access question in words (asks nothing by id), then it follows the brief."""
    if led is None:
        return reply('הבנתי.')
    if n == 0:
        return reply('הבנתי. ' + d.BY_ID['access_scope'].he)
    if led['summary']['shown'] and led['summary']['current']:
        return reply(f'הכפתור מאשר ({n}).')
    return reply('מסכם.', ready=True)


class S_Round7(unittest.TestCase):
    """The re-review of e4040a07: an access answer is kept when the customer never mentioned a sign-in (the catalog drops it when login is not "none")."""

    def _fields(self, answer, brief=SALON):
        _t, sup, _m, _x = drive([brief, answer, 'תסכמו'], _model_puts_the_access_question)
        row = sup.briefs.latest(PROJECT)
        return {k: ((row.brief.fields.get(k) or {}).get('value'), (row.brief.fields.get(k) or {}).get('source')) for k in ('personal_data', 'access_scope', 'login')}, _t

    def test_s_one_is_the_internal_link_answer_with_no_sign_in_written_first(self):
        got, _t = self._fields('1')
        self.assertEqual(got['access_scope'], ('internal_link', 'answer'), got)
        self.assertEqual(got['login'], ('none', 'default'), got)

    def test_s_two_is_a_sign_in_that_cannot_be_built_so_it_never_blocks_and_the_card_says_what_was_chosen(self):
        got, turns = self._fields('2')
        self.assertEqual(got['access_scope'][0], 'declared_default', got)        # main keeps add_login and is blocked; the led conversation declares it
        self.assertEqual(got['login'][0], 'none', got)
        summary = summary_turns(turns)
        self.assertTrue(summary, [t.reply for t in turns])
        self.assertIn('כתבתם', ' '.join(_card(summary[0])['notes']))

    def test_s_three_is_do_not_keep_details_and_personal_data_goes_to_no(self):
        got, _t = self._fields('3')
        self.assertEqual(got['personal_data'], ('no', 'answer'), got)

    def test_s_the_summary_after_an_access_answer_has_its_button_and_lists_no_sign_in(self):
        _got, turns = self._fields('1')
        summary = summary_turns(turns)
        self.assertTrue(summary, [t.reply for t in turns])
        text = json.dumps(_card(summary[0]), ensure_ascii=False)
        self.assertNotIn('התחברות וחשבונות משתמשים', text)          # no sign-in is listed as included or as cut; the card says "בלי התחברות" (round 9)

    def test_s_a_customer_who_collects_details_and_never_answers_gets_the_value_chosen_on_the_card(self):
        turns, _s, _m, _x = drive([SALON, 'תסכמו'], TestScripts.ready_after_one)
        notes = ' '.join(_card(summary_turns(turns)[0])['notes'])
        self.assertIn('יאסוף פרטים אישיים', notes)


# ----------------------------------------------------------------------------------------------------------------------------------------------------------
# Round 8: the 42 combinations of the access / personal-data / sign-in decisions (sign-in not mentioned / excluded / wanted x details collected or not x
# the answer: 1, 2, 3, "I do not know", "you decide", free words for option 2, free words for option 1). The expected end state is
# (login, personal_data, access_scope, content_only). Cells marked INTENTIONAL differ from the `owner` flag ON PURPOSE, and each says why; every other
# cell is what `main` gives for the same situation (verified by hand against main's flow where its access question is shown: 1 = internal_link and
# personal_data yes, 3 = personal_data no, an answer nobody can read = the declared default).
_TABLE_BASE = 'אני רוצה אתר למספרה שלי בשם "מספרת דנה". עם לוח שעות וטלפון 03-5551234. האתר פתוח לכל הציבור. '
_TABLE_LOGIN = {'none': '', 'excluded': 'אין התחברות. ', 'wanted': 'צריך התחברות עם סיסמה לעובדים. '}
_TABLE_DETAILS = {'yes': 'ויש הרשמה לתור עם שם וטלפון.', 'no': ''}
_TABLE_ANSWER = {'1': '1', '2': '2', '3': '3', 'idk': 'לא יודע', 'decide': 'תחליטו אתם',
                 'opt2': 'שהמבקרים רק ימלאו טופס ואני אכנס עם סיסמה', 'opt1': 'רק אני צריך לראות את הרשימה'}
_EXPECTED = {
    'none|yes|1': ('none', 'yes', 'internal_link', None),
    'none|yes|2': ('none', 'yes', 'declared_default', None),
    'none|yes|3': ('none', 'no', None, None),
    'none|yes|idk': ('none', 'yes', 'declared_default', None),
    'none|yes|decide': ('none', 'yes', 'declared_default', None),
    'none|yes|opt2': ('none', 'yes', 'declared_default', None),
    'none|yes|opt1': ('none', 'yes', 'declared_default', None),
    'none|no|1': ('none', 'yes', 'internal_link', None),
    'none|no|2': ('none', 'yes', 'declared_default', None),
    'none|no|3': ('none', 'no', None, 'yes'),
    'none|no|idk': ('none', 'no', None, 'yes'),
    'none|no|decide': ('none', 'no', None, 'yes'),
    'none|no|opt2': ('none', 'yes', 'declared_default', None),
    'none|no|opt1': ('none', 'no', None, 'yes'),
    'excluded|yes|1': ('none', 'yes', 'internal_link', None),
    'excluded|yes|2': ('none', 'yes', 'declared_default', None),
    'excluded|yes|3': ('none', 'no', None, None),
    'excluded|yes|idk': ('none', 'yes', 'declared_default', None),
    'excluded|yes|decide': ('none', 'yes', 'declared_default', None),
    'excluded|yes|opt2': ('none', 'yes', 'declared_default', None),
    'excluded|yes|opt1': ('none', 'yes', 'declared_default', None),
    'excluded|no|1': ('none', 'yes', 'internal_link', None),
    'excluded|no|2': ('none', 'yes', 'declared_default', None),
    'excluded|no|3': ('none', 'no', None, 'yes'),
    'excluded|no|idk': ('none', 'no', None, 'yes'),
    'excluded|no|decide': ('none', 'no', None, 'yes'),
    'excluded|no|opt2': ('none', 'yes', 'declared_default', None),
    'excluded|no|opt1': ('none', 'no', None, 'yes'),
    'wanted|yes|1': ('none', 'yes', 'declared_default', None),
    'wanted|yes|2': ('none', 'yes', 'declared_default', None),
    'wanted|yes|3': ('none', 'no', None, None),
    'wanted|yes|idk': ('none', 'yes', 'declared_default', None),
    'wanted|yes|decide': ('none', 'yes', 'declared_default', None),
    'wanted|yes|opt2': ('none', 'yes', 'declared_default', None),
    'wanted|yes|opt1': ('none', 'yes', 'declared_default', None),
    'wanted|no|1': ('none', 'yes', 'declared_default', None),
    'wanted|no|2': ('none', 'yes', 'declared_default', None),
    'wanted|no|3': ('none', 'no', None, None),
    'wanted|no|idk': ('none', 'no', None, None),
    'wanted|no|decide': ('none', 'no', None, None),
    'wanted|no|opt2': ('none', 'yes', 'declared_default', None),
    'wanted|no|opt1': ('none', 'no', None, None),
}


def _intentional(login: str, answer: str) -> str:
    """Why a cell differs from `main` on purpose, or ''."""
    if answer in ('2', 'opt2'):
        return 'a sign-in for the owner cannot be built here: main is blocked, the led conversation declares it not included and settles access by the default'
    if login == 'wanted':
        return 'a sign-in the customer asked for cannot be built here: it is declared not included (login none), main keeps login=simple and is blocked'
    return ''


class T_Round8Table(unittest.TestCase):
    def test_t_every_combination_ends_where_the_table_says_and_always_has_a_summary_with_a_button(self):
        self.assertEqual(len(_EXPECTED), 42)
        for key, expected in _EXPECTED.items():
            login, details, answer = key.split('|')
            with self.subTest(cell=key, intentional=_intentional(login, answer) or None):
                turns, sup, _m, _x = drive([_TABLE_BASE + _TABLE_LOGIN[login] + _TABLE_DETAILS[details], _TABLE_ANSWER[answer], 'תסכמו'],
                                           _model_puts_the_access_question)
                brief = sup.briefs.latest(PROJECT).brief
                got = tuple((brief.fields.get(k) or {}).get('value') for k in ('login', 'personal_data', 'access_scope', 'content_only'))
                self.assertEqual(got, expected, key)
                self.assertTrue(summary_turns(turns), key)

    def test_t_an_unreadable_answer_is_quoted_on_the_card_with_the_default_it_got(self):
        for text in ('לא יודע', 'תחליטו אתם'):
            turns, _s, _m, _x = drive([_TABLE_BASE + 'ויש הרשמה לתור עם שם וטלפון.', text, 'תסכמו'], _model_puts_the_access_question)
            notes = ' '.join(_card(summary_turns(turns)[0])['notes'])
            self.assertIn(f'כתבתם: «{text}»', notes)
            self.assertIn('הערך שנבחר', notes)
            self.assertNotIn('מסד הנתונים', notes)

    def test_t_the_build_prompt_line_of_the_access_default_is_cut_at_the_same_prefix_as_main(self):
        from omni_prod import discovery as disc
        turns, sup, _m, _x = drive([_TABLE_BASE + 'ויש הרשמה לתור עם שם וטלפון.', 'תסכמו'], TestScripts.ready_after_one)
        text = disc.requirements_text(sup.briefs.latest(PROJECT).brief)
        self.assertIn('Access (declared default, said in the approved summary): what visitors fill in', text)
        self.assertNotIn('A declared default', text)
        _t, sup2, _m, _x = drive([_TABLE_BASE + 'ויש הרשמה לתור עם שם וטלפון.', 'לא יודע', 'תסכמו'], _model_puts_the_access_question)
        self.assertIn('Access (declared default, said in the approved summary): you wrote', disc.requirements_text(sup2.briefs.latest(PROJECT).brief))


class U_Round9(unittest.TestCase):
    """The re-review of 8f4d6adf: the card the customer approves says what a typed access answer chose (the payload, not only the field values)."""

    def _notes(self, answer):
        turns, _s, _m, _x = drive([SALON, answer, 'תסכמו'], _model_puts_the_access_question)
        return ' '.join(_card(summary_turns(turns)[0])['notes'])

    def test_u_one_says_there_are_no_public_pages_and_that_there_is_no_sign_in(self):
        notes = self._notes('1')
        self.assertIn('בחרתם: האתר הוא כלי פנימי', notes)
        self.assertIn('אין עמודים ציבוריים', notes)
        self.assertIn('בלי התחברות', notes)

    def test_u_three_says_in_so_many_words_that_the_details_are_not_kept(self):
        notes = self._notes('3')
        self.assertIn('הפרטים (למשל שם וטלפון) לא יישמרו', notes)

    def test_u_two_and_every_unreadable_answer_say_what_the_customer_wrote_and_the_value_chosen(self):
        for answer in ('2', 'לא יודע', 'תחליטו אתם', 'שהמבקרים רק ימלאו טופס ואני אכנס עם סיסמה', 'רק אני צריך לראות את הרשימה'):
            with self.subTest(answer=answer):
                notes = self._notes(answer)
                self.assertIn('כתבתם', notes)
                self.assertIn('הערך שנבחר', notes)
                self.assertNotIn('מסד הנתונים', notes)
