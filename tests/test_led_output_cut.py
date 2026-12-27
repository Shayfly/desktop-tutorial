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
        self.last_service = svc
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

    # The owner, 2026-12-17: "תמיד המודל צריך להיות פעיל". A call that gave nothing usable is NOT answered with a ready-made text: the model is asked again,
    # silently, with a higher allowance each time; only when every attempt failed does the customer hear one true sentence.
    NOTHING_WHOLE = '{"reply": "הבנתי את הבקשה: אתר למסעדה בית הזית עם תפריט ושע'                # cut inside the reply string: nothing whole
    WHOLE = {'reply': 'הבנתי: אתר למסעדה בית הזית. איזה סגנון תרצו?', 'proposals': [], 'asks': [], 'ready': False, 'changes': []}

    def _costs(self, sup):
        msgs = [m for m in sup.store.messages_for(L.PROJECT, limit=20) if m['role'] == 'assistant']
        return [(m['interpretation'] or {}).get('fc_call') for m in msgs]

    def test_o_a_cut_with_nothing_whole_is_answered_by_the_model_asked_again_with_a_higher_allowance(self):
        with self.assertLogs('omni_prod', 'WARNING') as logs:
            turns, sup = self._turns([self.NOTHING_WHOLE, self.WHOLE], [L.SITE])
        self.assertEqual(turns[0].reply, self.WHOLE['reply'])                         # the model's own words, not a text of the platform
        self.assertTrue(any('LED_RETRY' in x and 'max_tokens=8000' in x for x in logs.output), logs.output)
        record = self._costs(sup)[0]
        self.assertEqual((record['calls'], record['cost'], record['state']), (2, '0.0374', 'made'))      # both calls are counted, at their settled cost

    def test_p_two_cuts_then_a_whole_answer_use_three_calls_with_allowances_4000_8000_16000(self):
        with self.assertLogs('omni_prod', 'WARNING'):
            turns, sup = self._turns([self.NOTHING_WHOLE, self.NOTHING_WHOLE, self.WHOLE], [L.SITE])
        self.assertEqual(turns[0].reply, self.WHOLE['reply'])
        self.assertEqual([r['payload']['max_tokens'] for r in self.last_service.reserved], [4000, 8000, 16000])
        self.assertEqual(self._costs(sup)[0]['calls'], 3)

    def test_q_when_every_attempt_failed_the_customer_hears_one_true_sentence_and_no_summary_made_of_rules(self):
        with self.assertLogs('omni_prod', 'WARNING') as logs:
            turns, sup = self._turns([self.NOTHING_WHOLE], [L.SITE])
        self.assertEqual(turns[0].reply, ML.NO_ANSWER['he'][0])
        self.assertFalse(any(a['type'] == 'approve_spec' for a in turns[0].actions), turns[0].actions)      # no summary, price or button in place of the model
        for word in ('מכללים', 'העומס', 'ספק', 'מצב שאלון', 'נחתכה'):
            self.assertNotIn(word, turns[0].reply)
        self.assertEqual(len(self.last_service.reserved), 3)                            # the first call and two silent retries, never a fourth
        self.assertEqual(self._costs(sup)[0]['calls'], 3)
        self.assertTrue(any('INTAKE_MODEL_FALLBACK' in x and 'attempts=3' in x for x in logs.output), logs.output)

    def test_r_a_retry_is_not_made_when_the_bound_of_the_conversation_would_be_passed(self):
        from omni_prod.conversation import supervisor as S
        svc = self.CutService([self.NOTHING_WHOLE])
        self.last_service = svc
        with T_env(self.ENV):
            base = L.R._Supervisor(L.H.ScriptedModel())
            sup = S.ConversationSupervisor(briefs=base.briefs, store=base.store, reservations=svc, enqueue=lambda rid: None)
            for n in range(ML.LED_MAX_CALLS - 1):                                       # one call left in the conversation: the first call is the last
                sup.store.add_message(project_id=L.PROJECT, account_id=L.OWNER_ACCOUNT_ID, role='assistant', content=f'קודם {n}',
                                      interpretation={'fc_call': {'cost': '0', 'state': 'made', 'mode': 'led'}})
            svc.last_message = L.SITE
            with self.assertLogs('omni_prod', 'ERROR') as logs:
                turn = sup.turn(project_id=L.PROJECT, account_id=L.OWNER_ACCOUNT_ID, message=L.SITE, lang='he', request_key='rk-last')
        self.assertEqual(len(svc.reserved), 1)
        self.assertTrue(any('LED_RETRY_BOUND' in x for x in logs.output), logs.output)
        self.assertEqual(turn.reply, ML.NO_ANSWER['he'][0])

    def test_s_the_flag_owner_is_not_a_led_turn_and_never_retries(self):
        from omni_prod.conversation import supervisor as S
        svc = self.CutService([self.NOTHING_WHOLE])
        self.last_service = svc
        with L.T._env('owner', **L.ENV, **self.ENV):
            base = L.R._Supervisor(L.H.ScriptedModel())
            sup = S.ConversationSupervisor(briefs=base.briefs, store=base.store, reservations=svc, enqueue=lambda rid: None)
            svc.last_message = L.SITE
            sup.turn(project_id=L.PROJECT, account_id=L.OWNER_ACCOUNT_ID, message=L.SITE, lang='he', request_key='rk-owner')
        self.assertTrue(svc.reserved)
        self.assertFalse(any(':retry' in r['idempotency_key'] for r in svc.reserved), [r['idempotency_key'] for r in svc.reserved])      # no silent retry outside the led conversation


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

    def test_g_the_flag_off_still_says_what_it_said_for_the_same_failure(self):
        from omni_prod.conversation import supervisor as S
        interp = I.DeterministicInterpreter().interpret('x')
        interp.dropped.append(self.NOTE)
        self.assertEqual(S._model_failure(interp)[0], 'unavailable')               # the flag-off classification is untouched


class C_TheOutputIsAskedToBeShort(unittest.TestCase):
    def test_h_the_led_rules_state_the_output_budget_and_the_version_moved(self):
        self.assertIn('450 tokens', ML.LED_SYSTEM)
        self.assertIn('350 characters', ML.LED_SYSTEM)
        self.assertEqual(ML.LED_PROMPT_VERSION, 'intake-prompt/9-led-d')       # rule 11 (release by meaning), 2026-12-25; rule 10 was 9-led-c
        self.assertEqual(ML.LED_MAX_TOKENS, 4000)                                  # raised on the owner's word of 2026-12-17 (test_led_owner_no_caps)


if __name__ == '__main__':
    unittest.main()
