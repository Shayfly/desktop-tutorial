"""The led conversation when the model's JSON is cut at its output allowance (production, 2026-12-17, the owner's first led turn, the "בית הזית" brief):

    INTAKE_MODEL_FALLBACK led=1 kind=unavailable note=ModelGatewayError: all model routes failed: claude-sonnet-5-5: model did not return valid JSON
    (Unterminated string starting at char 1267 of 1362; finish_reason=max_tokens)   -- 700 output tokens, 0.0187 USD settled

The customer was told "the model provider is busy" and never reached the summary. Root cause: the 700-token allowance (set to keep the worst-case quote under
the 0.05 per-call bound) was too small for a Hebrew JSON, and the router's aggregate error threw away the cut answer. Every test below drives the real
code on the path; the model is the only stand-in, and nothing leaves the process.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_led_conversation as L  # noqa: E402

from omni_prod import discovery as d  # noqa: E402
from omni_prod.intake import interpreter as I  # noqa: E402
from omni_prod.intake import model_led as ML  # noqa: E402
from omni_prod.intake import reservation_worker as RW  # noqa: E402
from contextlib import contextmanager  # noqa: E402


@contextmanager
def T_env(extra):
    with L.T._env('owner_led', **L.ENV, **extra):
        yield

# the shape of the production answer: the reply and the first proposal are whole, the next proposal is cut in the middle of a Hebrew string
CUT = ('{"reply": "הבנתי: אתר למסעדה בית הזית עם תפריט, שעות פתיחה והזמנת שולחן. אסכם בהמשך את מה שייבנה ואת מה שלא.", "ready": false, '
       '"asks": ["address"], "changes": [], "proposals": [{"field": "goal", "value": "אתר למסעדה", "confidence": "high", "evidence": "אתר למסעדה"}, '
       '{"field": "style", "value": "warm", "confidence": "high", "evidence": "אווירה ביתית וחמ')


class A_TheCutAnswerIsKept(unittest.TestCase):
    def test_a_the_whole_members_of_a_cut_object_are_kept_and_the_unfinished_one_is_not(self):
        got = RW.complete_members(CUT)
        self.assertEqual(list(got), ['reply', 'ready', 'asks', 'changes', 'proposals'])
        self.assertEqual(len(got['proposals']), 1)                       # the second proposal was cut: it is not repaired and not invented
        self.assertEqual(got['asks'], ['address'])
        self.assertEqual(RW.complete_members('{"reply": "נחתך באמצע מחרוזת'), {})

    def test_b_the_cut_answer_of_the_routers_error_gives_a_reply_with_its_whole_proposals(self):
        exc = type('Err', (RuntimeError,), {})('all model routes failed: x: model did not return valid JSON (Unterminated string; finish_reason=max_tokens)')
        exc.last_raw, exc.last_diagnostic = CUT, {'finish_reason': 'max_tokens'}
        raw = RW.raw_from_failed_output(exc, 'res_1', 'אתר למסעדה', led=True)
        self.assertIsNotNone(raw)
        self.assertIn('בית הזית', raw['reply'])
        self.assertEqual([p['field'] for p in raw['proposals']], ['goal'])
        self.assertEqual(raw['asks'], ['address'])
        self.assertTrue(raw['_cut'])

    def test_c_an_answer_that_is_not_json_is_never_a_reply(self):
        exc = type('Err', (RuntimeError,), {})('all model routes failed')
        exc.last_raw, exc.last_diagnostic = 'ONLY JSON? Yes. Generating JSON.', {'finish_reason': 'max_tokens'}
        self.assertIsNone(RW.raw_from_failed_output(exc, 'res_2', 'שלום', led=True))

    def test_d_the_router_keeps_the_cut_answer_on_its_aggregate_error(self):
        from omni_prod.model_catalog import CatalogModel
        from omni_prod.model_gateway import ModelEndpoint, ModelGatewayError, ModelJSONRejected
        from omni_prod.model_policy import ModelUsePolicy
        from omni_prod.model_router import ModelOption, RoutingPolicy
        from omni_prod.routed_gateway import RoutedModelGateway
        route = CatalogModel(endpoint=ModelEndpoint(name='only', base_url='https://x.invalid', model='only', api_key='k', external=True),
                             option=ModelOption('p', 'only', 90, 1000, Decimal('1'), Decimal('1')), max_output_tokens=4000, api_key_env='K')
        gw = RoutedModelGateway(ranked=(route,), routing_policy=RoutingPolicy(minimum_quality=0, prefer_cost=True),
                                policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('10'),
                                                      max_external_calls_per_build=10))
        rejected = ModelJSONRejected('model did not return valid JSON (Unterminated string; finish_reason=max_tokens)', raw=CUT,
                                     diagnostic={'finish_reason': 'max_tokens'})
        with mock.patch.object(gw, '_attempt', side_effect=rejected):
            with self.assertRaises(ModelGatewayError) as ctx:
                gw.complete_json(system='s', user='u', max_tokens=100, task='conversation')
        self.assertEqual(ctx.exception.last_raw, CUT)


def _exc(raw, finish='max_tokens'):
    exc = type('Err', (RuntimeError,), {})('all model routes failed: x: model did not return valid JSON (finish_reason=%s)' % finish)
    exc.last_raw, exc.last_diagnostic = raw, {'finish_reason': finish}
    return exc


class D_NothingHalfWrittenIsUsed(unittest.TestCase):
    """Round 11 (the separate review of 925801b9)."""
    REPLY = '"reply": "שיניתי: הצבע כחול, והוספתי עמוד מחירון מפורט לאתר שלכם.", '

    def test_i_a_changes_list_cut_in_its_second_string_is_not_half_used_and_its_reply_is_not_used(self):          # B-1
        text = '{' + self.REPLY + '"ready": false, "asks": [], "changes": ["תשנו את הצבע לכחול", "ותוסיפו עמוד מחירון מפו'
        self.assertIsNone(RW.raw_from_failed_output(_exc(text), 'r', 'תשנו את הצבע לכחול ותוסיפו עמוד מחירון מפורט', led=True))
        self.assertEqual(RW.complete_members_ex(text)[1], 'changes')
        self.assertNotIn('changes', RW.complete_members(text))

    def test_j_an_asks_list_cut_is_not_used_either(self):
        text = '{' + self.REPLY + '"asks": ["address", "ho'
        self.assertIsNone(RW.raw_from_failed_output(_exc(text), 'r', 'שלום, אתר למסעדה', led=True))

    def test_k_a_reply_with_no_changes_list_at_all_is_not_used_when_the_message_asks_for_a_change(self):
        text = '{' + self.REPLY + '"ready": false'
        self.assertIsNone(RW.raw_from_failed_output(_exc(text), 'r', 'תוסיפו עמוד מחירון', led=True))
        self.assertIsNotNone(RW.raw_from_failed_output(_exc('{' + self.REPLY + '"ready": false, "changes": [], "proposals": [{"field": "g'), 'r', 'אתר למסעדה', led=True))  # a closed empty list: whole

    def test_l_only_a_cut_at_max_tokens_is_used_and_only_in_the_led_conversation(self):                          # S-1
        text = '{' + self.REPLY + '"changes": [], "proposals": [{"field": "goal", "value": "x", "evi'
        self.assertIsNotNone(RW.raw_from_failed_output(_exc(text), 'r', 'אתר למסעדה', led=True))
        self.assertIsNone(RW.raw_from_failed_output(_exc(text), 'r', 'אתר למסעדה', led=False))                   # flag off / owner: the answer stays rejected
        self.assertIsNone(RW.raw_from_failed_output(_exc(text, finish='end_turn'), 'r', 'אתר למסעדה', led=True))   # T3's rejection of a malformed answer stands
        two = '{' + self.REPLY + '"changes": []}{"reply": "אובייקט שני סותר שנדחה בכוונה", "ready": true}'
        self.assertIsNone(RW.raw_from_failed_output(_exc(two, finish='end_turn'), 'r', 'אתר למסעדה', led=True))

    def test_m_a_number_cut_at_the_end_is_not_a_number(self):                                                     # N-1
        body = '{"reply": "' + 'א' * 30 + '", "score": -3'
        members, unfinished = RW.complete_members_ex(body)
        self.assertNotIn('score', members)
        self.assertEqual(unfinished, 'score')
        self.assertEqual(RW.complete_members(body + ', "x": 1}')['score'], -3)
        self.assertNotIn('ready', RW.complete_members('{"reply": "' + 'א' * 30 + '", "ready": tr'))


    def test_n_every_cut_point_of_an_answer_gives_nothing_or_a_whole_reply_with_a_whole_changes_list(self):          # round 12, B-1
        reply = 'שיניתי: הצבע כחול, והוספתי עמוד מחירון מפורט לאתר שלכם.'
        full = ('{"reply": "' + reply + '", "ready": true, "asks": [], "changes": ["וגם עמוד מחירון מפורט", "ובצבע כחול"], '
                '"proposals": [{"field": "goal", "value": "אתר", "confidence": "high", "evidence": "אתר למסעדה"}]}')
        messages = ('וגם עמוד מחירון מפורט, ובצבע כחול', 'וגם עמוד מחירון', 'אפשר גם עמוד צור קשר?', 'ובצבע כחול', 'שם העסק דנה', 'כן')
        used = 0
        for message in messages:
            for i in range(1, len(full)):
                got = RW.raw_from_failed_output(_exc(full[:i]), 'r', message, led=True)
                if got is None:
                    continue
                used += 1
                # whatever is used came with the WHOLE reply and the WHOLE changes list: never a sentence cut in a word, never a half list
                self.assertEqual(got['reply'], reply, (i, message))
                self.assertEqual(got['changes'], ['וגם עמוד מחירון מפורט', 'ובצבע כחול'], (i, message))
        self.assertGreater(used, 0)                                                   # the rule is not "never": after the list is whole the answer is used


class E_AFullLedTurnThroughARealCut(unittest.TestCase):
    """N-3: the real router (its error carries the cut answer), the real `raw_from_failed_output`, the real reservation reading of `ReservedWorkerInterpreter`
    and the real supervisor. The stand-ins are the provider's HTTP answer and the table behind the reservation (the same ones as H_TheMoney)."""
    ENV = L.H_TheMoney.MODEL_ON

    class CutService(L.LedService):
        def __init__(self, raws):
            super().__init__([])
            self.cut_raws = raws

        def get(self, rid, account_id=None):
            from omni_prod.intake import budget as B
            from omni_prod.model_catalog import CatalogModel
            from omni_prod.model_gateway import ModelEndpoint, ModelGatewayError, ModelJSONRejected
            from omni_prod.model_policy import ModelUsePolicy
            from omni_prod.model_router import ModelOption, RoutingPolicy
            from omni_prod.routed_gateway import RoutedModelGateway
            n = int(rid.replace('irs_led', ''))
            raw_text = self.cut_raws[min(n, len(self.cut_raws) - 1)]
            if isinstance(raw_text, dict):                  # an ordinary whole answer of the model (the turn is not cut)
                return L._settled_as(rid, '0.0187', raw_text)
            route = CatalogModel(endpoint=ModelEndpoint(name='only', base_url='https://x.invalid', model='claude-sonnet-5-5', api_key='k', external=True),
                                 option=ModelOption('p', 'only', 90, 1000, Decimal('1'), Decimal('1')), max_output_tokens=4000, api_key_env='K')
            gw = RoutedModelGateway(ranked=(route,), routing_policy=RoutingPolicy(minimum_quality=0, prefer_cost=True),
                                    policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('10'),
                                                          max_external_calls_per_build=10))
            rejected = ModelJSONRejected('model did not return valid JSON (Unterminated string; finish_reason=max_tokens)', raw=raw_text,
                                         diagnostic={'finish_reason': 'max_tokens'})
            error = None
            with mock.patch.object(gw, '_attempt', side_effect=rejected):
                try:
                    gw.complete_json(system='s', user='u', max_tokens=700, task='conversation')
                except ModelGatewayError as exc:
                    error, raw = f'{type(exc).__name__}: {str(exc)[:300]}', RW.raw_from_failed_output(exc, rid, self.last_message, led=True)
            ok = raw is not None
            return B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'), B.SETTLED, B.ESTIMATED, Decimal('0.0187'), None, None, 'anthropic',
                                 'claude-sonnet-5-5', {'ok': ok, 'raw': raw if ok else None, 'error': None if ok else error})

    def _turns(self, raws, messages):
        from omni_prod.conversation import supervisor as S
        svc = self.CutService(raws)
        with T_env(self.ENV):
            base = L.R._Supervisor(L.H.ScriptedModel())
            sup = S.ConversationSupervisor(briefs=base.briefs, store=base.store, reservations=svc, enqueue=lambda rid: None)
            out = []
            for i, m in enumerate(messages):
                svc.last_message = m
                out.append(sup.turn(project_id=L.PROJECT, account_id=L.OWNER_ACCOUNT_ID, message=m, lang='he', request_key=f'rk{i}'))
        return out, sup

    def test_n_a_reply_whole_before_the_cut_stands_and_its_whole_facts_are_used(self):
        with self.assertLogs('omni_prod', 'ERROR') as logs:
            turns, _s = self._turns([CUT], [L.SITE])
        self.assertIn('בית הזית', turns[0].reply)
        self.assertNotIn('העומס', turns[0].reply)
        self.assertTrue(any('INTAKE_MODEL_OUTPUT_CUT' in x for x in logs.output), logs.output)

    def test_o_a_cut_in_the_changes_list_says_the_message_was_not_taken_in_and_never_the_claim_of_the_reply(self):
        text = '{' + D_NothingHalfWrittenIsUsed.REPLY + '"ready": false, "changes": ["תשנו את הצבע לכחול", "ותוסיפו עמוד מחירון מפו'
        with self.assertLogs('omni_prod', 'ERROR') as logs:
            turns, _s = self._turns([text], [L.SITE])
        self.assertTrue(turns[0].reply.startswith(ML.CUT_SAID['he']), turns[0].reply)
        self.assertNotIn('מחירון', turns[0].reply)
        self.assertFalse(any('LED_CAPPED' in x for x in logs.output), logs.output)      # N-2: a cut is not the cost cap

    def test_p_cuts_in_a_row_never_say_the_same_text_never_promise_everything_was_taken_in_and_never_say_nothing_changed(self):     # S-2
        text = '{"reply": "' + 'א' * 5      # nothing whole at all
        with self.assertLogs('omni_prod', 'ERROR'):
            turns, sup = self._turns([text], [L.SITE, 'תוסיפו גלריה', 'תוסיפו פינת ילדים', 'תוסיפו מפה'])
        texts = [ML.normal(t.reply) for t in turns]
        self.assertEqual(len(set(texts)), len(texts), texts)
        for t in turns[1:]:
            self.assertNotIn('לא זיהיתי שינוי', t.reply)
            self.assertNotIn('אפשר לאשר', t.reply)
            self.assertTrue(any(w in t.reply for w in ('לא נקלט', 'לא הצלחתי לקלוט')), t.reply)
        metas = [m.get('interpretation') or {} for m in sup.store.messages_for(L.PROJECT, limit=50) if m['role'] == 'assistant']
        self.assertTrue(all(m['led'].get('cut') and not m['led'].get('capped') for m in metas), metas)      # N-2: recorded as a cut, not as the cap


    def test_q_a_cut_turn_that_took_something_from_the_message_does_not_say_it_was_not_taken_in(self):          # round 12, S-3
        text = '{"reply": "' + 'א' * 5
        with self.assertLogs('omni_prod', 'ERROR'):
            turns, _s = self._turns([text], [L.SITE, 'הכתובת שלנו רחוב הרצל 5 תל אביב'])
        self.assertTrue(any(turns[1].reply.startswith(t) for t in ML.CUT_PARTLY['he']), turns[1].reply)
        self.assertNotIn('לא נקלט', turns[1].reply)

    def test_r_a_cut_before_any_summary_was_shown_never_says_what_was_agreed_earlier(self):                       # round 12, nit
        text = '{"reply": "' + 'א' * 5
        with self.assertLogs('omni_prod', 'ERROR'):
            turns, _s = self._turns([text], ['שלום', L.SITE])
        self.assertEqual(turns[0].reply, ML.CUT_NO_SUMMARY['he'])
        self.assertTrue(any(turns[1].reply.startswith(t) for t in ML.CUT_PARTLY['he']), turns[1].reply)      # the request itself was read from this message: partly taken in
        self.assertNotIn('סוכם קודם', turns[1].reply)


    def test_s_a_cut_on_the_second_turn_before_any_summary_does_not_invite_the_customer_to_approve(self):          # round 13, B-2 (a)
        whole = {'reply': 'הבנתי, מסעדה. איזה סגנון תרצו?', 'proposals': [], 'asks': [], 'ready': False, 'changes': []}
        cut = '{"reply": "' + 'א' * 5
        with self.assertLogs('omni_prod', 'ERROR'):
            turns, _s = self._turns([whole, cut], [L.SITE, 'בעצם תוסיפו עמוד מחירון מפורט'])
        reply = turns[1].reply
        self.assertFalse(reply.startswith(ML.CUT_SAID['he']), reply)
        self.assertNotIn('אפשר לאשר', reply)
        self.assertNotIn('סוכם קודם', reply)
        self.assertTrue(any(reply.startswith(t) for t in (*ML.CUT_LATER_FIRST['he'], *ML.CUT_PARTLY['he'])), reply)      # "not taken in" / "partly"

    def test_t_a_typed_access_answer_on_a_cut_turn_is_said_not_to_have_been_taken_in(self):                      # round 13, B-2 (b)
        from omni_prod import discovery as disc
        whole = {'reply': 'הבנתי. ' + disc.BY_ID['access_scope'].he, 'proposals': [], 'asks': [], 'ready': False, 'changes': []}
        cut = '{"reply": "' + 'א' * 5
        with self.assertLogs('omni_prod', 'ERROR'):
            turns, sup = self._turns([whole, cut], [L.SITE, '1'])
        reply = turns[1].reply
        self.assertFalse(reply.startswith(ML.CUT_SAID['he']), reply)
        self.assertNotIn('אפשר לאשר', reply)
        self.assertTrue(any(reply.startswith(t) for t in (*ML.CUT_LATER_FIRST['he'], *ML.CUT_PARTLY['he'])), reply)
        held = sup.briefs.latest(L.PROJECT).brief.fields.get('access_scope') or {}
        self.assertNotEqual(held.get('value'), 'internal_link')                       # the answer was not applied, and the text does not pretend it was


    B1 = 'אתר למספרה בשם "גל" בחיפה עם גלריה ומחירים. אין התחברות ואין טופס.'
    B2 = 'אתר למספרה בשם "גל" בחיפה, פתוח לכל הציבור, לקוחות נרשמים לתור עם שם וטלפון.'

    def _kind(self, reply):
        for name, table in (('partly', ML.CUT_PARTLY), ('later', ML.CUT_LATER), ('first', ML.CUT_LATER_FIRST)):
            if any(reply.startswith(t) for t in table['he']):
                return name
        return '?'

    def test_u_a_cut_turn_on_which_nothing_was_taken_says_so_even_when_the_platforms_own_record_moved(self):        # round 14, S-1
        text = '{"reply": "' + 'א' * 5
        for message in ('כן', '1', 'בלי גלריה', 'תשנו את השם ל"דנה"'):
            with self.subTest(message=message), self.assertLogs('omni_prod', 'ERROR'):
                turns, _s = self._turns([text], [self.B1, message])
            self.assertEqual(self._kind(turns[1].reply), 'later', (message, turns[1].reply))

    def test_v_a_cut_turn_that_took_a_fact_from_the_message_says_partly(self):
        text = '{"reply": "' + 'א' * 5
        for message in ('הטלפון שלנו 03-1234567', 'בצבע כחול', 'הכתובת רחוב הרצל 5 תל אביב'):
            with self.subTest(message=message), self.assertLogs('omni_prod', 'ERROR'):
                turns, _s = self._turns([text], [self.B1, message])
            self.assertEqual(self._kind(turns[1].reply), 'partly', (message, turns[1].reply))

    def test_w_the_text_never_denies_a_message_the_summary_shows(self):                                         # round 14, S-2
        text = '{"reply": "' + 'א' * 5
        message = 'בעצם תוסיפו עמוד מחירון מפורט'
        with self.assertLogs('omni_prod', 'ERROR'):
            turns, sup = self._turns([text], [self.B2, message, message, message])
        held = (sup.briefs.latest(L.PROJECT).brief.fields.get('content') or {}).get('value')
        self.assertEqual(held, message)                                  # the reader wrote the sentence into the request, as it always did
        for t in turns[1:]:
            self.assertEqual(self._kind(t.reply), 'partly', t.reply)   # so the text never says that it was not taken in


class B_TheCustomerNeverHearsThatTheProviderIsBusy(unittest.TestCase):
    NOTE = ('model reply not available: ModelGatewayError: all model routes failed: claude-sonnet-5-5: model did not return valid JSON '
            '(Unterminated string starting at char 1267 of 1362; finish_reason=max_tokens; starts \'{"reply"\')')

    def _drive(self, lines):
        class Cut:
            name = 'cut'

            def __init__(self):
                self.gateway = type('G', (), {'task': 'conversation'})()
                self.inner = I.DeterministicInterpreter()

            def interpret(self, message, brief=None):
                base = self.inner.interpret(message, brief)
                base.dropped.append(B_TheCustomerNeverHearsThatTheProviderIsBusy.NOTE)
                return base
        return L.drive(lines, None, model=Cut())

    def test_e_a_cut_turn_with_a_named_subject_shows_the_summary_the_price_and_the_button_with_one_true_sentence(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            turns, _sup, _m, _x = self._drive([L.SITE])
        reply = turns[0].reply
        self.assertTrue(reply.startswith(ML.CUT_SAID['he']), reply)
        self.assertNotIn('העומס', reply)
        self.assertNotIn('ספק', reply)
        self.assertTrue(any(a['type'] == 'approve_spec' for a in turns[0].actions), reply)      # the button is there
        self.assertTrue(any('LED_OUTPUT_CUT' in x for x in logs.output), logs.output)

    def test_f_a_cut_turn_with_nothing_understood_says_so_and_asks_for_the_request_again(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR'):
            turns, _sup, _m, _x = self._drive(['שלום'])
        self.assertEqual(turns[0].reply, ML.CUT_NO_SUMMARY['he'])
        self.assertFalse(any(a['type'] == 'approve_spec' for a in turns[0].actions))

    def test_g_the_flag_off_still_says_what_it_said_for_the_same_failure(self):
        from omni_prod.conversation import supervisor as S
        interp = I.DeterministicInterpreter().interpret('x')
        interp.dropped.append(self.NOTE)
        self.assertEqual(S._model_failure(interp)[0], 'unavailable')               # the flag-off classification is untouched


class C_TheOutputIsAskedToBeShort(unittest.TestCase):
    def test_h_the_led_rules_state_the_output_budget_and_the_version_moved(self):
        self.assertIn('450 tokens', ML.LED_SYSTEM)
        self.assertIn('350 characters', ML.LED_SYSTEM)
        self.assertEqual(ML.LED_PROMPT_VERSION, 'intake-prompt/9-led-b')
        self.assertEqual(ML.LED_MAX_TOKENS, 4000)                                  # raised on the owner's word of 2026-12-17 (test_led_owner_no_caps)


if __name__ == '__main__':
    unittest.main()
