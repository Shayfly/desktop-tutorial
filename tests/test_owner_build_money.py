"""The owner, 2026-12-12: "גם שלא יהיה הגבלה של בנייה בכסף. אני לא רוצה שבנייה גם של $5 ושל $10 לא תפריע פה."

What production binds today (SELECT-only, project aged-tree-68103298, his five latest builds bld_32051f17, bld_750e5a41,
bld_00440f6f, bld_0ba310e2, bld_67fda598): llm_budget_basis `founder_safety_bound`, llm_maximum_usd 25, safety_bounds
{llm_usd 25, external_calls 400}. The $2 founder cap holds only with OMNI_FOUNDER_NO_BUILD_LIMIT=0 or for a nightly
self-test build. So his only per-build money stop is the runaway backstop pricing.FOUNDER_SAFETY_BUILD_USD.

Real path: the real admission binding (worker_tasks.bind_model_budget_to_reservation) on the real RoutedModelGateway
with its real budget check and metering; only the provider's answer is scripted (each call reports 1,000 input and
30,000 output tokens at $5/$25 per million: $0.755 a call). Mutations: tests/negative_controls/owner_build_money.json.
"""
from __future__ import annotations

import json
import unittest
from decimal import Decimal

from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_policy import ModelPolicyViolation, ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.pricing import FOUNDER_SAFETY_BUILD_USD
from omni_prod.provider_usage import ProviderUsage
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.worker_tasks import bind_model_budget_to_reservation

OWNER = 'usr_GCWlMxENgr9vpwph'
CATALOG = [{'name': 'big', 'provider': 'p1', 'base_url': 'https://a.example/v1', 'model': 'm', 'api_key_env': 'KEY_ONE',
            'quality': 80, 'input_per_million': '5', 'output_per_million': '25', 'max_output_tokens': 32000}]
PER_CALL = Decimal('0.755')


class _Provider:
    def __init__(self, endpoint):
        self.endpoint, self.last_usage, self.last_response_model = endpoint, None, None

    def complete(self, **kw):
        self.last_usage = ProviderUsage(provider='p1', model='m', external=True, request_id=None, request_id_source=None,
                                        response_id=None, input_tokens=1000, output_tokens=30000, cached_tokens=None,
                                        provider_reported_cost_usd=None, usage_reported=True)
        return 'ok'


def _bound(user_id, llm_max, **components):
    policy = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('0.5'),
                            max_external_calls_per_build=150)
    gw = RoutedModelGateway(ranked=parse_model_catalog(json.dumps(CATALOG), {'KEY_ONE': 'k'}),
                            routing_policy=RoutingPolicy(minimum_quality=70), policy=policy, gateway_factory=_Provider)
    bind_model_budget_to_reservation(gw, {'user_id': user_id, 'economics_quote': {'components': {
        'llm_maximum_usd': llm_max, **components}}})
    return gw


def _spend(gw, usd: Decimal) -> Decimal:
    """Make calls until `usd` is metered; a budget stop propagates."""
    while gw.state.external_spend_usd < usd:
        gw.complete(system='s', user='u', max_tokens=32000, task='general')
    return gw.state.external_spend_usd


class OwnerBuildMoney(unittest.TestCase):
    def test_an_owner_build_that_costs_8_usd_completes(self):
        gw = _bound(OWNER, '25', founder_test=True)
        self.assertGreaterEqual(_spend(gw, Decimal('8')), Decimal('8'))
        self.assertGreaterEqual(_spend(gw, Decimal('10')), Decimal('10'))      # "$5 and $10 must not get in the way"

    def test_the_runaway_backstop_stops_his_build_at_25_usd(self):
        self.assertEqual(FOUNDER_SAFETY_BUILD_USD, Decimal('25'))
        gw = _bound(OWNER, '900', founder_test=True)                            # an admitted 900 is cut to the backstop
        with self.assertRaises(ModelPolicyViolation) as caught:
            _spend(gw, Decimal('30'))
        self.assertIn('external model budget exceeded', str(caught.exception))
        self.assertLessEqual(gw.state.external_spend_usd, FOUNDER_SAFETY_BUILD_USD)
        self.assertGreater(gw.state.external_spend_usd, FOUNDER_SAFETY_BUILD_USD - PER_CALL)

    def test_another_account_still_stops_at_its_admitted_budget(self):
        gw = _bound('usr_someone_else', '2.00', founder_test=True)
        with self.assertRaises(ModelPolicyViolation):
            _spend(gw, Decimal('8'))
        self.assertLessEqual(gw.state.external_spend_usd, Decimal('2.00'))


if __name__ == '__main__':
    unittest.main()
