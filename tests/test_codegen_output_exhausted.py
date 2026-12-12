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

import io
import json
import os
import unittest
from urllib import error
from decimal import Decimal
from pathlib import Path
from unittest import mock

from omni_prod import stage_routing as S
from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_gateway import ModelGatewayError, ModelOutputExhausted, OpenAICompatibleGateway
from omni_prod.model_router import estimated_cost
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.worker_tasks import failure_code
from tests.test_error_codes_tell_the_real_cause import APP, ui_messages
from tests.test_stage_routing import OWNER, _Ctx, _stream, _StreamWire

CATALOG = (Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
EMPTY_OPUS = lambda: _stream([], stop='max_tokens', model='claude-opus-5-5', out_tokens=32000)
EMPTY_FABLE = lambda: _stream([], stop='max_tokens', model='claude-fable-5-2', out_tokens=32000)


class _Wire(_StreamWire):
    """_StreamWire whose answers may also be an HTTP error (an int status and a body) or a callable run before the answer."""

    def urlopen(self, req, timeout=None):
        nxt = self.answers[0]
        if isinstance(nxt, tuple):
            self.answers.pop(0)
            self.bodies.append(json.loads(req.data.decode()))
            status, message = nxt
            raise error.HTTPError(req.full_url, status, message, {}, io.BytesIO(json.dumps({'error': {'message': message}}).encode()))
        return super().urlopen(req, timeout)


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
        gw = gateway(wire, '3.5')         # twice the worst case at 128000 tokens does not fit: the call starts at the floor
        self.assertEqual(gw.complete_json(system='s', user='u', task='codegen'), {'ok': True})
        self.assertEqual([(b['model'], b['max_tokens']) for b in wire.bodies],
                         [('claude-opus-5-5', 32000), ('claude-opus-5-5', 64000)])
        first, second = gw.recorder.records
        self.assertIn('empty model response (stop_reason=max_tokens)', first.failure_reason)
        self.assertEqual(second.outcome, 'ok')
        reasons = [e.reason for e in gw.events]
        self.assertTrue(any('retry 1 with 64000 tokens' in r for r in reasons), reasons)

    def test_the_retry_is_bounded_by_two_retries(self):
        wire = _StreamWire(*[EMPTY_OPUS() for _ in range(6)], *[EMPTY_FABLE() for _ in range(6)])
        # a model whose maximum (512000) is far above what the retries reach, and a budget that still lets the third doubling
        # (256000 tokens, worst case 5.12 at twice) fit: only the limit of two retries stops the third
        gw = gateway(wire, '15', opus_maximum=512000)
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        opus = [b['max_tokens'] for b in wire.bodies if b['model'] == 'claude-opus-5-5']
        self.assertEqual(opus, [32000, 64000, 128000])      # two retries, no third
        self.assertEqual(failure_code(ctx.exception), 'model_output_exhausted')

    def test_a_retry_obeys_the_half_of_the_remaining_budget_rule_of_the_first_call(self):
        # 128000 tokens of Opus are 2.56 worst case. After the first (32000, 0.64) call 1.9 is left: the retry would book
        # 1.28 (64000 tokens), and twice that, 2.56, is above what is left. The first call was held to the same rule.
        wire = _StreamWire(EMPTY_OPUS(), EMPTY_FABLE(), EMPTY_FABLE())
        gw = gateway(wire, '2.5')
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        opus = [b['max_tokens'] for b in wire.bodies if b['model'] == 'claude-opus-5-5']
        self.assertEqual(opus, [32000])
        left = gw.policy.external_budget_usd - gw.state.external_spend_usd
        self.assertGreaterEqual(left, 0)
        self.assertEqual(failure_code(ctx.exception), 'model_output_exhausted')

    def test_the_retry_is_authorized_at_the_cost_of_the_enlarged_allowance(self):
        wire = _StreamWire(EMPTY_OPUS(), _stream(['{"ok": true}'], model='claude-opus-5-5'))
        gw = gateway(wire, '3.5')
        gw.complete_json(system='s', user='u', task='codegen')
        opus = next(m for m in gw.stage_models.values() if m.endpoint.model == 'claude-opus-5-5')
        first, second = gw.recorder.records
        self.assertEqual(first.authorized_cost_usd, estimated_cost(opus.option, input_tokens=66, output_tokens=32000))
        self.assertEqual(second.authorized_cost_usd, estimated_cost(opus.option, input_tokens=66, output_tokens=64000))
        self.assertGreater(second.authorized_cost_usd, first.authorized_cost_usd)

    def test_the_retry_cap_is_never_asked_above_the_models_maximum(self):
        # the build budget is raised (bind_budget) while the first call runs: the retry is asked for the model's own
        # maximum (48000), not for twice the first allowance (64000)
        wire = _Wire(EMPTY_OPUS(), EMPTY_OPUS(), EMPTY_FABLE(), EMPTY_FABLE(), EMPTY_FABLE())
        gw = gateway(wire, '1.5', opus_maximum=48000)
        real = wire.urlopen
        wire.urlopen = lambda req, timeout=None: (gw.bind_budget(Decimal('9')), real(req, timeout))[1]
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

    def test_one_route_out_of_output_and_one_unavailable_is_not_told_as_the_size_of_the_request(self):
        wire = _StreamWire(EMPTY_OPUS(), EMPTY_OPUS(), _stream([], stop='end_turn', model='claude-fable-5-2'))
        gw = gateway(wire, '3.5')
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        self.assertEqual(failure_code(ctx.exception), 'model_unavailable')

    def test_an_empty_answer_for_another_reason_is_not_retried_and_stays_unavailable(self):
        wire = _StreamWire(_stream([], stop='end_turn', model='claude-opus-5-5'),
                           _stream([], stop='end_turn', model='claude-fable-5-2'))
        gw = gateway(wire, '3')
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        self.assertEqual(len(wire.bodies), 2)
        self.assertEqual(failure_code(ctx.exception), 'model_unavailable')


class AFailureOfTheRetryIsHandledAsAFailureOfAnAttempt(unittest.TestCase):
    CREDIT = 'Your credit balance is too low to access the API'

    def test_an_insufficient_credit_answer_on_the_retry_closes_the_route_and_raises_the_alert(self):
        wire = _Wire(EMPTY_OPUS(), (429, self.CREDIT), (429, self.CREDIT))
        gw = gateway(wire, '3.5')
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        self.assertEqual(type(ctx.exception).__name__, 'ProviderQuotaUnavailable')
        self.assertEqual(failure_code(ctx.exception), 'provider_quota_exhausted')
        opus = next(m.endpoint.name for m in gw.stage_models.values() if m.endpoint.model == 'claude-opus-5-5')
        self.assertIn(opus, gw.depleted_routes)
        self.assertTrue(any(e.reason.startswith('credit_alert') for e in gw.events), [e.reason for e in gw.events])
        self.assertFalse(gw.health.admit(opus)[0])

    def test_another_failure_of_the_retry_ends_the_retries(self):
        wire = _Wire(EMPTY_OPUS(), (400, 'bad request'), EMPTY_OPUS(), EMPTY_FABLE(), EMPTY_FABLE())
        gw = gateway(wire, '15', opus_maximum=512000)
        with self.assertRaises(ModelGatewayError):
            gw.complete_json(system='s', user='u', task='codegen')
        opus = [b['max_tokens'] for b in wire.bodies if b['model'] == 'claude-opus-5-5']
        self.assertEqual(opus, [32000, 64000])


class AnOpenAIStyleEmptyAnswerAtTheCapIsNamed(unittest.TestCase):
    def test_finish_reason_length_with_no_text_raises_output_exhausted(self):
        gw = gateway(_StreamWire(), '3')
        endpoint = next(m.endpoint for m in gw.ranked if m.endpoint.api_style == 'openai')
        body = json.dumps({'model': 'm', 'choices': [{'message': {'content': ''}, 'finish_reason': 'length'}],
                           'usage': {'prompt_tokens': 10, 'completion_tokens': 100}}).encode()

        class W:
            def urlopen(self, req, timeout=None):
                resp = io.BytesIO(body)
                resp.headers = {}
                return _Ctx(resp)
        with self.assertRaises(ModelOutputExhausted):
            OpenAICompatibleGateway(endpoint, urlopen=W().urlopen).complete(system='s', user='u', max_tokens=100)


class TheCustomerIsToldWhatHappened(unittest.TestCase):
    def test_the_message_names_the_size_of_the_request_not_load_in_every_language(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang):
                text = ui_messages(lang)['model_output_exhausted']
                self.assertNotEqual(text, ui_messages(lang)['model_unavailable'])
        self.assertNotIn('יש עומס', ui_messages('he')['model_output_exhausted'])
        self.assertIn('not caused by high demand', ui_messages('en')['model_output_exhausted'])

    def test_the_message_does_not_claim_that_more_room_was_made(self):
        # the failure is told also when nothing was enlarged (the cap already the model's maximum, or the larger allowance
        # did not fit the budget): the text names what is true in every case
        for lang, claim in (('he', 'גם אחרי'), ('en', 'even after'), ('ar', 'حتى بعد')):
            with self.subTest(lang):
                self.assertNotIn(claim, ui_messages(lang)['model_output_exhausted'])

    def test_it_is_placed_on_the_generation_step_and_says_no_check_ran(self):
        source = APP.read_text(encoding='utf-8')
        self.assertRegex(source, r"FAIL_STEP = \{[^}]*model_output_exhausted: 3")
        self.assertRegex(source, r"backendStep\('stepGenerate', 3, \[[^\]]*'model_output_exhausted'")
        self.assertRegex(source, r"NO_REPORT_BEFORE_CHECKS = \[[^\]]*'model_output_exhausted'")


if __name__ == '__main__':
    unittest.main()
