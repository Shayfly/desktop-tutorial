"""The model answered EMPTY because it stopped at max_tokens (founder builds bld_0ba310e2, bld_67fda598, bld_5527e684, 2026-12-09:
"all model routes failed: claude-opus-5-5: empty model response (stop_reason=max_tokens)", shown to the customer as "load").

Root cause (proved from the builds' evidence): the request carried a cap of 16000 (architecture, Fable) or 40000 (codegen, Opus)
and the usage record shows output_tokens == that cap with no text: the thinking model spent the whole allowance before the first
character. The cap is raised to the model's maximum only when twice the worst case fits the remaining budget, so a build with
a small budget, or a request that needs more, stayed at the floor and failed.

Real RoutedModelGateway, the real catalog (infra/worker-host/model-catalog.json), the real OpenAICompatibleGateway reading a real
streamed answer, the real `failure_code`. Only the HTTP transport is a double (AGENTS.md seam rule).
"""
from __future__ import annotations

import json
import os
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from omni_prod import stage_routing as S
from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_gateway import ModelGatewayError, ModelOutputExhausted, OpenAICompatibleGateway
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.worker_tasks import failure_code
from tests.test_error_codes_tell_the_real_cause import APP, ui_messages
from tests.test_stage_routing import OWNER, _stream, _StreamWire

CATALOG = (Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
EMPTY_OPUS = lambda: _stream([], stop='max_tokens', model='claude-opus-5-5', out_tokens=32000)
EMPTY_FABLE = lambda: _stream([], stop='max_tokens', model='claude-fable-5-2', out_tokens=32000)


def gateway(wire, budget, opus_maximum=None):
    raw = json.loads(CATALOG)
    for m in raw:
        if opus_maximum and m['model'] == 'claude-opus-5-5':
            m['max_output_tokens'] = opus_maximum
    catalog = parse_model_catalog(json.dumps(raw), {m['api_key_env']: 'k' for m in raw})
    gw = RoutedModelGateway(
        ranked=catalog, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
        policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                              external_budget_usd=Decimal(budget), max_external_calls_per_build=400),
        gateway_factory=lambda endpoint: OpenAICompatibleGateway(endpoint, urlopen=wire.urlopen),
        primary=None, fallback=(), transient_retries=0)
    with mock.patch.dict(os.environ, {'OMNI_STAGE_ROUTING': 'owner'}):
        S.bind(gw, OWNER, {})
    return gw


class TheEmptyAnswerAtTheCapIsRetriedLarger(unittest.TestCase):
    def test_the_real_gateway_names_an_empty_answer_at_the_cap(self):
        wire = _StreamWire(EMPTY_OPUS())
        gw = gateway(wire, '3')
        endpoint = next(m.endpoint for m in gw.stage_models.values() if m.endpoint.model == 'claude-opus-5-5')
        with self.assertRaises(ModelOutputExhausted):
            OpenAICompatibleGateway(endpoint, urlopen=wire.urlopen).complete(system='s', user='u', max_tokens=100)

    def test_codegen_empty_at_the_floor_is_retried_on_the_same_model_with_twice_the_allowance(self):
        wire = _StreamWire(EMPTY_OPUS(), _stream(['{"ok": true}'], model='claude-opus-5-5'))
        gw = gateway(wire, '3')           # twice the worst case at 128000 tokens does not fit: the call starts at the floor
        self.assertEqual(gw.complete_json(system='s', user='u', task='codegen'), {'ok': True})
        self.assertEqual([(b['model'], b['max_tokens']) for b in wire.bodies],
                         [('claude-opus-5-5', 32000), ('claude-opus-5-5', 64000)])
        first, second = gw.recorder.records
        self.assertIn('empty model response (stop_reason=max_tokens)', first.failure_reason)
        self.assertEqual(second.outcome, 'ok')
        reasons = [e.reason for e in gw.events]
        self.assertTrue(any('retry 1 with 64000 tokens' in r for r in reasons), reasons)

    def test_the_retry_is_bounded_by_the_models_maximum_and_by_two_retries(self):
        wire = _StreamWire(*[EMPTY_OPUS() for _ in range(3)], *[EMPTY_FABLE() for _ in range(3)])
        gw = gateway(wire, '5.1')         # below twice the worst case at 128000 tokens: starts at the floor
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        opus = [b['max_tokens'] for b in wire.bodies if b['model'] == 'claude-opus-5-5']
        self.assertEqual(opus, [32000, 64000, 128000])      # two retries, the last at the model's own maximum, no third
        self.assertEqual(failure_code(ctx.exception), 'model_output_exhausted')

    def test_a_model_is_never_asked_for_more_than_its_own_maximum(self):
        wire = _StreamWire(EMPTY_OPUS(), EMPTY_OPUS(), EMPTY_FABLE(), EMPTY_FABLE(), EMPTY_FABLE())
        gw = gateway(wire, '1.9', opus_maximum=48000)
        with self.assertRaises(ModelGatewayError):
            gw.complete_json(system='s', user='u', task='codegen')
        opus = [b['max_tokens'] for b in wire.bodies if b['model'] == 'claude-opus-5-5']
        self.assertEqual(opus, [32000, 48000])

    def test_a_retry_that_does_not_fit_the_budget_is_not_sent_and_the_cause_is_still_the_output(self):
        wire = _StreamWire(EMPTY_OPUS(), EMPTY_FABLE())
        gw = gateway(wire, '1')           # 32000 tokens of Opus fit (0.64 + input); 64000 (1.28) does not
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        self.assertTrue(all(b['max_tokens'] <= 32000 for b in wire.bodies), [b['max_tokens'] for b in wire.bodies])
        self.assertEqual(failure_code(ctx.exception), 'model_output_exhausted')

    def test_an_empty_answer_for_another_reason_is_not_retried_and_stays_unavailable(self):
        wire = _StreamWire(_stream([], stop='end_turn', model='claude-opus-5-5'),
                           _stream([], stop='end_turn', model='claude-fable-5-2'))
        gw = gateway(wire, '3')
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        self.assertEqual(len(wire.bodies), 2)
        self.assertEqual(failure_code(ctx.exception), 'model_unavailable')


class TheCustomerIsToldWhatHappened(unittest.TestCase):
    def test_the_message_names_the_size_of_the_request_not_load_in_every_language(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang):
                text = ui_messages(lang)['model_output_exhausted']
                self.assertNotEqual(text, ui_messages(lang)['model_unavailable'])
        self.assertNotIn('יש עומס', ui_messages('he')['model_output_exhausted'])
        self.assertIn('not caused by high demand', ui_messages('en')['model_output_exhausted'])

    def test_it_is_placed_on_the_generation_step_and_says_no_check_ran(self):
        source = APP.read_text(encoding='utf-8')
        self.assertRegex(source, r"FAIL_STEP = \{[^}]*model_output_exhausted: 3")
        self.assertRegex(source, r"backendStep\('stepGenerate', 3, \[[^\]]*'model_output_exhausted'")
        self.assertRegex(source, r"NO_REPORT_BEFORE_CHECKS = \[[^\]]*'model_output_exhausted'")


if __name__ == '__main__':
    unittest.main()
