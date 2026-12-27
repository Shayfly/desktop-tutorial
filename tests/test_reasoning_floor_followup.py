"""Follow-ups of the independent review of #651 (the reasoning model's output floor, catalog `min_output_tokens`).

Real shipped catalog (infra/worker-host/model-catalog.json), real RoutedModelGateway, real OpenAICompatibleGateway request
body, real intake quote and real reservation gateway. Only the network (urlopen) and, for ordering and stage routing, the
catalog entries are doubles. The provider spends hidden reasoning out of max_completion_tokens like gpt-6-luna does.

S1 fit_to_budget never fits a model below its own floor; S2 the intake quote covers the floor; N1 stage routing applies
the floor; S-1 routes keep main's order (the floor is a ceiling for fitting only); N4 luna asks for reasoning_effort=low like gpt-6.1-sol.
"""
import json
import os
import pathlib
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.model_catalog import CatalogModel, floored_output_tokens, parse_model_catalog
from omni_prod.model_gateway import ModelEndpoint, OpenAICompatibleGateway
from omni_prod.model_policy import ModelPolicyViolation, ModelUsePolicy
from omni_prod.model_router import ModelOption, RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway

CATALOG = pathlib.Path(__file__).resolve().parents[1] / 'infra' / 'worker-host' / 'model-catalog.json'
KEYS = {'OPENAI_API_KEY': 'k', 'GEMINI_API_KEY': 'k', 'GOOGLE_API_KEY': 'k'}
REASONING = 600


class _Net:
    """urlopen double: gpt-6-luna spends REASONING tokens first (empty answer below that); every other model answers."""
    def __init__(self):
        self.sent = []

    def __call__(self, req, timeout):
        body = json.loads(req.data)
        allowance = body.get('max_completion_tokens', body.get('max_tokens'))
        self.sent.append((body['model'], allowance, body))
        ok = body['model'] != 'gpt-6-luna' or allowance > REASONING
        payload = {'choices': [{'message': {'content': 'words' if ok else ''}, 'finish_reason': 'stop' if ok else 'length'}],
                   'usage': {'prompt_tokens': 50, 'completion_tokens': min(allowance, REASONING + 10)}}

        class _R:
            headers = {}
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(payload).encode()
        return _R()

    def luna(self):
        return [a for m, a, _ in self.sent if m == 'gpt-6-luna']


def _real(budget, only=None):
    ranked = parse_model_catalog(CATALOG.read_text(encoding='utf-8'), KEYS)
    if only:
        ranked = tuple(m for m in ranked if m.option.model in only)
    net = _Net()
    gw = RoutedModelGateway(ranked=ranked, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                            policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                  external_budget_usd=Decimal(budget), max_external_calls_per_build=20),
                            gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=net))
    return gw, net


class FitToBudgetNeverGoesBelowTheFloor(unittest.TestCase):          # S1
    def test_a_budget_that_fits_luna_only_below_its_floor_sends_nothing_to_luna(self):
        for budget in ('0.0003', '0.0008'):       # 570 and 1,400 tokens would fit: both are below luna's 2,048
            gw, net = _real(budget, only={'gpt-6-luna'})
            with self.assertRaises(ModelPolicyViolation):
                gw.complete(system='s', user='translate this short line', max_tokens=200, task='general')
            self.assertEqual(net.sent, [], f'budget {budget}: a paid call below the floor was made')

    def test_the_router_moves_on_to_the_next_model_instead_of_paying_for_an_empty_answer(self):
        # B is cheapest and refuses (HTTP 400); A (floor 2,048) would only fit at ~1,500 tokens; C (below the review floor,
        # so it comes after A) answers.
        from omni_prod.model_gateway import ModelHTTPError
        catalog = (_model('a-floored', 'a', 95, '0.50', 16384, min_out=2048), _model('b-refuses', 'b', 95, '0.30', 2000),
                   _model('c-plain', 'c', 71, '3.00', 2000))   # C is below the review floor: it comes after A

        class _B(_Provider):
            def complete(self, **kw):
                _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
                if self.endpoint.name == 'b-refuses':
                    raise ModelHTTPError('model request failed: HTTP 400: nope', status=400)
                return 'words'
        gw = RoutedModelGateway(ranked=catalog, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                                policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                      external_budget_usd=Decimal('0.0008'), max_external_calls_per_build=20),
                                gateway_factory=_B, transient_retries=0, primary=None, fallback=())
        _Provider.calls = []
        self.assertEqual(gw.complete(system='s', user='u', max_tokens=200, task='review'), 'words')
        self.assertEqual([n for n, _ in _Provider.calls], ['b-refuses', 'c-plain'], _Provider.calls)

    def test_a_budget_that_covers_the_floor_still_calls_luna_at_the_floor(self):
        gw, net = _real('0.002', only={'gpt-6-luna'})
        self.assertEqual(gw.complete(system='s', user='translate this short line', max_tokens=200, task='general'), 'words')
        self.assertEqual(net.luna(), [2048])


class TheIntakeQuoteCoversTheFloor(unittest.TestCase):               # S2
    ENV = {'OMNI_INTAKE_ALLOWED_MODELS': 'gpt-6-luna', 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1',
           'OPENAI_API_KEY': 'k'}

    def test_a_luna_only_reservation_with_a_small_max_tokens_is_quoted_at_the_floor_and_answered(self):
        from omni_prod.intake import budget as B
        from omni_prod.intake import reservation_worker as W
        net = _Net()
        env = {**self.ENV, 'OMNI_MODEL_CATALOG_JSON': CATALOG.read_text(encoding='utf-8')}   # the shipped catalog, as the worker loads it
        with mock.patch.dict(os.environ, env), mock.patch('urllib.request.urlopen', net):
            q = B.quote(system='s', user='u' * 100, max_tokens=100, task='general', routed_only=True)
            self.assertEqual([m['output_tokens_bound'] for m in q.envelope['models']], [2048])
            gw = W.build_gateway(q.amount_usd, tuple(q.envelope['allowed_models']), quote=dict(q.envelope))
            self.assertEqual(gw.complete(system='s', user='u' * 100, max_tokens=100, task='general'), 'words')
        self.assertEqual(net.luna(), [2048])

    def test_the_quote_keeps_a_larger_ask_and_never_exceeds_the_models_maximum(self):
        self.assertEqual(floored_output_tokens(100, 2048, 16384), 2048)
        self.assertEqual(floored_output_tokens(5000, 2048, 16384), 5000)
        self.assertEqual(floored_output_tokens(99999, 2048, 16384), 16384)
        self.assertEqual(floored_output_tokens(100, 0, 16384), 100)


def _model(name, model, quality, out, max_out, min_out=0, style='openai'):
    return CatalogModel(endpoint=ModelEndpoint(name=name, base_url='https://x.invalid', model=model, api_key='k', external=True,
                                               api_style=style),
                        option=ModelOption('x', model, quality, 1000, Decimal('0.10'), Decimal(out)),
                        max_output_tokens=max_out, min_output_tokens=min_out, api_key_env='K')


class _Provider:
    calls: list = []

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'stop'

    def complete_json(self, **kw):
        _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
        return {'ok': True}

    def complete(self, **kw):
        _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
        return 'words'


def _gw(catalog, budget='50'):
    _Provider.calls = []
    return RoutedModelGateway(ranked=catalog, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                    external_budget_usd=Decimal(budget), max_external_calls_per_build=100),
                              gateway_factory=_Provider, transient_retries=0, primary=None, fallback=())


class RoutesKeepMainsOrderTheFloorIsOnlyACeilingForFitting(unittest.TestCase):       # S-1 (review of #655)
    """The floor is the allowance a call is sent at, not what it is expected to use: ordering by it made gpt-6-luna
    ($0.50/M out) lose to gemini-3.8-flash ($3.75/M out) on escalation, an undisclosed paid-route change. The order stays
    by the cost of what the call site asked, exactly as main e4535ebc orders (probe: ranked_routes({'max_tokens': 200}))."""
    MAIN_ORDER = {      # the first four models, real shipped catalog, as main e4535ebc orders them (both budgets)
        'general': ['gpt-6-luna', 'gemini-3.1-flash-lite', 'gemini-3.5-flash-lite', 'gemini-3.8-flash'],
        'image_prompt': ['gpt-6-luna', 'gemini-3.1-flash-lite', 'gemini-3.5-flash-lite', 'gemini-3.8-flash'],
        'conversation': ['claude-sonnet-5-5', 'gemini-3.8-flash', 'gpt-6.1-sol', 'gpt-6-luna'],
    }

    def test_the_real_catalog_is_ordered_as_main_orders_it(self):
        ranked = parse_model_catalog(CATALOG.read_text(encoding='utf-8'), {**KEYS, 'ANTHROPIC_API_KEY': 'k'})
        for budget in ('5', '0.002'):
            gw = RoutedModelGateway(ranked=ranked, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                                    policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                          external_budget_usd=Decimal(budget), max_external_calls_per_build=20))
            for task, expected in self.MAIN_ORDER.items():
                routes = gw.ranked_routes({'system': 's', 'user': 'translate this', 'max_tokens': 200}, task)
                self.assertEqual([r[0].endpoint.model for r in routes][:4], expected, f'budget {budget}, task {task}')

    def test_the_floor_still_governs_the_allowance_sent_to_the_model(self):
        gw, _ = _real('0.002', only={'gpt-6-luna'})
        (_, kw, _), = gw.ranked_routes({'system': 's', 'user': 'translate this', 'max_tokens': 200}, 'general')
        self.assertEqual(kw['max_tokens'], 2048)

    def test_a_refusal_for_the_floor_names_the_floor(self):               # N-1
        gw, net = _real('0.0003', only={'gpt-6-luna'})
        with self.assertRaises(ModelPolicyViolation) as cm:
            gw.complete(system='s', user='translate this short line', max_tokens=200, task='general')
        self.assertIn("below gpt-6-luna's output floor of 2048 tokens", str(cm.exception))
        self.assertEqual(net.sent, [])


class TheFloorLookupFindsStageOnlyModels(unittest.TestCase):          # N-2
    def test_a_stage_only_endpoint_has_its_catalog_floor(self):
        from omni_prod.routed_gateway import ProviderRoute
        stage_ep = ModelEndpoint(name='stage-only-x', base_url='https://x.invalid', model='sx', api_key='k', external=True)
        plain = _model('ranked-y', 'y', 80, '1.00', 32000)
        staged = CatalogModel(endpoint=ModelEndpoint(name='x', base_url='https://x.invalid', model='sx', api_key='k',
                                                     external=True),
                              option=ModelOption('x', 'sx', 80, 1000, Decimal('0.10'), Decimal('1.00')),
                              max_output_tokens=32000, min_output_tokens=3000, api_key_env='K', stage_endpoint=stage_ep)
        gw = _gw((plain, staged))
        self.assertNotIn('stage-only-x', [m.endpoint.name for m in gw.ranked])      # found only through stage_models
        self.assertIn('stage-only-x', gw.stage_models)
        self.assertEqual(gw._model_floor(ProviderRoute(stage_ep, Decimal("0"))), 3000)
        self.assertEqual(gw._model_floor(ProviderRoute(plain.endpoint, Decimal('0'))), 0)


class TheStagePlanAppliesTheModelFloor(unittest.TestCase):           # N1
    def test_a_staged_task_is_asked_for_at_least_the_planned_models_own_floor(self):
        from omni_prod import stage_routing as S
        sonnet, opus, fable = 'anthropic-claude-sonnet-5-5', 'anthropic-claude-opus-5-6', 'anthropic-claude-fable-5-2'

        def build(opus_floor):
            cat = (_model(sonnet, 'claude-sonnet-5-5', 92, '10', 64000, style='anthropic'),
                   _model(opus, 'claude-opus-5-6', 1, '20', 128000, min_out=opus_floor, style='anthropic'),
                   _model('anthropic-claude-opus-5-5', 'claude-opus-5-5', 1, '20', 128000, style='anthropic'),
                   _model('anthropic-claude-sonnet-5-6', 'claude-sonnet-5-6', 1, '10', 64000, style='anthropic'),
                   _model(fable, 'claude-fable-5-2', 1, '40', 64000, style='anthropic'),
                   _model('gemini-3-8-flash', 'gemini-3.8-flash', 1, '3.75', 32768))
            gw = _gw(cat, budget='5')
            with mock.patch.dict(os.environ, {'OMNI_STAGE_ROUTING': 'owner'}):
                S.bind(gw, 'usr_GCWlMxENgr9vpwph', {})
            return gw
        gw = build(0)
        gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        plan_floor = _Provider.calls[0][1]
        self.assertEqual(_Provider.calls[0][0], opus)
        gw = build(plan_floor + 5000)
        gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        self.assertEqual(_Provider.calls, [(opus, plan_floor + 5000)])


class LunaAsksForLowReasoningEffort(unittest.TestCase):              # N4
    def test_the_request_body_to_luna_carries_reasoning_effort_low_and_the_floor(self):
        gw, net = _real('0.01', only={'gpt-6-luna'})
        gw.complete(system='s', user='u', max_tokens=200, task='general')
        body = net.sent[0][2]
        self.assertEqual(body['reasoning_effort'], 'low')
        self.assertGreaterEqual(body['max_completion_tokens'], 2048)


if __name__ == '__main__':
    unittest.main()
