"""A game build's model calls are bounded (follow-up of #570, the reviewer's should-fix 3).

The gateway is the build's real RoutedModelGateway, bound the way the worker binds it (bind_model_budget_to_reservation). A probe that
never passes drives the repair loop; the loop must stop at the per-build call cap or at the reserved budget, not at the round count.
Mutations: negative_controls/game_build_bounds.json."""
import json
import unittest
from decimal import Decimal
from pathlib import Path

from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_policy import ModelPolicyViolation, ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.routed_gateway import RoutedModelGateway
from tests.test_game_owner_id import env

ROOT = Path(__file__).resolve().parents[1]
OTHER = 'usr_not_the_owner'
SAMPLE = json.loads((ROOT / 'omni_prod/game_kit/samples/runner.json').read_text(encoding='utf-8'))

CATALOG = [{'name': 'cheap', 'provider': 'p1', 'base_url': 'https://a.example/v1', 'model': 'm', 'api_key_env': 'KEY_ONE',
            'quality': 99, 'input_per_million': '1', 'output_per_million': '2'}]


class _Provider:
    calls = 0

    def __init__(self, endpoint):
        self.endpoint, self.last_usage, self.last_response_model = endpoint, None, None

    def complete_json(self, **kw):
        _Provider.calls += 1
        # a different game each call: an unchanged repository is the engine's own no-progress stop, not the bound under test
        return {'definition': dict(SAMPLE, texts=dict(SAMPLE['texts'], start=f'Go {_Provider.calls}')), 'art_theme': 'a desert'}


def gateway(*, calls, budget='5'):
    _Provider.calls = 0
    policy = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal(budget),
                            max_external_calls_per_build=calls)
    return RoutedModelGateway(ranked=parse_model_catalog(json.dumps(CATALOG), {'KEY_ONE': 'k'}),
                              routing_policy=RoutingPolicy(minimum_quality=70), policy=policy, gateway_factory=_Provider)


def never_passes(page, defn, files=None):
    """Every round a different finding, so the engine's no-progress stop (the same failure twice) does not end the loop early."""
    kinds = ('page_error', 'blank_canvas', 'input_ignored', 'score_never_rose', 'never_ends', 'no_end_screen', 'slow', 'page_error')
    kind = kinds[never_passes.n % len(kinds)]
    never_passes.n += 1
    return {'ok': False, 'findings': [{'kind': kind, 'where': 'computer', 'message': f'{kind} number {"x" * never_passes.n}'}],
            'measures': {}}


never_passes.n = 0


class AGameBuildsModelCallsAreBounded(unittest.TestCase):
    """A probe that never passes drives the repair loop (up to six rounds). The gateway is the build's real one, bound the way
    the worker binds it (bind_model_budget_to_reservation); the loop must stop at the bound, not at the round count."""

    def play(self, gw, request, rounds=6):
        from omni_prod.game_kit.builder import game_engine
        from omni_prod.worker_tasks import bind_model_budget_to_reservation
        binding = bind_model_budget_to_reservation(gw, request)
        return binding, game_engine(gw, build_id='bld_cap', probe=never_passes, max_repair_rounds=rounds).build('a runner game')

    @staticmethod
    def request(user, llm_max):
        return {'user_id': user, 'economics_quote': {'components': {'llm_maximum_usd': llm_max}}}

    def test_without_a_bound_the_loop_would_run_all_its_rounds(self):
        gw = gateway(calls=50)
        _, result = self.play(gw, self.request(OTHER, '5'))
        self.assertEqual(_Provider.calls, 7)             # one generation and six repairs: the baseline the bounds below cut
        self.assertEqual(result.status, 'failed')

    def test_the_per_build_call_cap_stops_the_game_build(self):
        gw = gateway(calls=3)
        with self.assertRaisesRegex(ModelPolicyViolation, 'call limit exceeded'):
            self.play(gw, self.request(OTHER, '5'))
        self.assertEqual(_Provider.calls, 3)             # the fourth call was refused before it reached the provider
        self.assertEqual(gw.policy.max_external_calls_per_build, 3)

    def test_the_reserved_budget_stops_the_game_build_before_the_call_cap(self):
        gw = gateway(calls=50, budget='5')
        with self.assertRaisesRegex(ModelPolicyViolation, 'budget exceeded'):
            self.play(gw, self.request(OTHER, '0.02'))
        self.assertEqual(gw.policy.external_budget_usd, Decimal('0.02'))       # the quote lowered the worker's $5
        self.assertLess(_Provider.calls, 7)
        self.assertGreaterEqual(_Provider.calls, 1)

    def test_the_owners_game_build_is_bounded_by_the_safety_bounds_not_unbounded(self):
        from omni_prod.pricing import FOUNDER_SAFETY_BUILD_USD, FOUNDER_SAFETY_CALLS_PER_BUILD
        gw = gateway(calls=3, budget='0.50')
        request = {'user_id': OWNER_ACCOUNT_ID, 'economics_quote': {'components': {'llm_maximum_usd': '100', 'founder_test': True}}}
        with env():
            binding, _ = self.play(gw, request)
        self.assertEqual(gw.policy.max_external_calls_per_build, FOUNDER_SAFETY_CALLS_PER_BUILD)
        self.assertEqual(gw.policy.external_budget_usd, FOUNDER_SAFETY_BUILD_USD)
        self.assertEqual(binding['safety_bounds']['external_calls'], FOUNDER_SAFETY_CALLS_PER_BUILD)


if __name__ == '__main__':
    unittest.main()
