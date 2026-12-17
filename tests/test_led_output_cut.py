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
        exc.last_raw = CUT
        raw = RW.raw_from_failed_output(exc, 'res_1', 'אתר למסעדה')
        self.assertIsNotNone(raw)
        self.assertIn('בית הזית', raw['reply'])
        self.assertEqual([p['field'] for p in raw['proposals']], ['goal'])
        self.assertEqual(raw['asks'], ['address'])
        self.assertTrue(raw['_cut'])

    def test_c_an_answer_that_is_not_json_is_never_a_reply(self):
        exc = type('Err', (RuntimeError,), {})('all model routes failed')
        exc.last_raw = 'ONLY JSON? Yes. Generating JSON.'
        self.assertIsNone(RW.raw_from_failed_output(exc, 'res_2', 'שלום'))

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
        self.assertEqual(ML.LED_MAX_TOKENS, 700)                                   # not raised: the per-call bound is the owner's money decision


if __name__ == '__main__':
    unittest.main()
