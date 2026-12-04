"""Since #639 (owner 2026-11-29) a route is asked for its model's own maximum -- unless the worst case at that maximum is
more than half of the budget left; then the call keeps the allowance its call site asked for (200 here). That is the path
that still failed. gpt-6-luna answered the image-prompt translation (max_tokens=200, task general) with an empty body and
finish_reason=length in 6 of 11 production builds 2026-12-01..03 (build_jobs.evidence_json: 'empty model response
(finish_reason=length)', model gpt-6-luna). Root cause: luna is an openai_reasoning model with no reasoning_effort; hidden
reasoning is paid out of max_completion_tokens, so a 200 cap is spent before the first visible token. The fix is the
model's own output floor in the shipped catalog (infra/worker-host/model-catalog.json, `min_output_tokens`), applied by
the router to every call. This drives the REAL catalog file, the REAL router and the REAL OpenAICompatibleGateway request
body; only the network is replaced by a provider that spends REASONING_TOKENS on reasoning first."""
import json
import pathlib
import unittest
from decimal import Decimal

from omni_prod.image_prompt import gateway_translator
from omni_prod.model_catalog import ModelCatalogError, parse_model_catalog
from omni_prod.model_gateway import OpenAICompatibleGateway
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway

CATALOG = pathlib.Path(__file__).resolve().parents[1] / 'infra' / 'worker-host' / 'model-catalog.json'
REASONING_TOKENS = 600          # what a default-effort reasoning model spends on a one-line translation
# luna at its 16,384 maximum costs about $0.0082; with $0.01 left twice that does not fit, so the call keeps the call site's cap.
POLICY = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                        external_budget_usd=Decimal('0.01'), max_external_calls_per_build=20)


class _Provider:
    """Stands in for api.openai.com: reasoning is paid from max_completion_tokens before any visible token."""
    def __init__(self):
        self.sent = []

    def __call__(self, req, timeout):
        body = json.loads(req.data)
        self.sent.append(body)
        allowance = body.get('max_completion_tokens', body.get('max_tokens'))
        done = allowance > REASONING_TOKENS
        payload = {'choices': [{'message': {'content': 'a bakery shopfront at dawn' if done else ''},
                                'finish_reason': 'stop' if done else 'length'}],
                   'usage': {'prompt_tokens': 50, 'completion_tokens': min(allowance, REASONING_TOKENS + 10)}}

        class _Resp:
            headers = {}
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(payload).encode()
        return _Resp()


def _gateway(provider):
    ranked = parse_model_catalog(CATALOG.read_text(encoding='utf-8'), {'OPENAI_API_KEY': 'k'})
    return RoutedModelGateway(ranked=ranked, routing_policy=RoutingPolicy(minimum_quality=70), policy=POLICY,
                              gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=provider))


class ReasoningModelOutputFloorTests(unittest.TestCase):
    def test_image_prompt_translation_on_luna_is_answered_on_the_first_call(self):
        provider = _Provider()
        translate = gateway_translator(_gateway(provider))
        self.assertEqual(translate('חנות מאפים עם אור של בוקר'), 'a bakery shopfront at dawn')
        self.assertEqual(len(provider.sent), 1, 'no escalation to a second model was needed')
        self.assertEqual(provider.sent[0]['model'], 'gpt-6-luna')
        self.assertGreater(provider.sent[0]['max_completion_tokens'], REASONING_TOKENS)

    def test_the_floor_is_the_models_own_and_never_above_its_maximum(self):
        luna = next(m for m in parse_model_catalog(CATALOG.read_text(encoding='utf-8'), {'OPENAI_API_KEY': 'k'})
                    if m.option.model == 'gpt-6-luna')
        self.assertGreaterEqual(luna.min_output_tokens, 1024)
        self.assertLessEqual(luna.min_output_tokens, luna.max_output_tokens)
        # a caller that asks for more than the floor keeps what it asked for
        provider = _Provider()
        _gateway(provider).complete(system='s', user='u', max_tokens=5000, task='general')
        self.assertEqual(provider.sent[0]['max_completion_tokens'], 5000)

    def test_a_floor_above_the_maximum_is_refused(self):
        bad = [{'name': 'x-m', 'provider': 'x', 'base_url': 'https://x.example/v1', 'model': 'm', 'api_key_env': 'X_KEY',
                'quality': 80, 'input_per_million': '1', 'output_per_million': '1', 'max_output_tokens': 100,
                'min_output_tokens': 200}]
        with self.assertRaises(ModelCatalogError) as ctx:
            parse_model_catalog(json.dumps(bad), {'X_KEY': 'k'})
        self.assertIn('min_output_tokens', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
