"""Findings of the security review of PR #594 (2026-11-30), one class per finding. Nothing here spends money or calls a
model. Mutations: tests/negative_controls/nightly_selftest_review.json."""
import os
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

import yaml

from omni_prod import nightly_selftest as N

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'golden-rehearsal.yml'
WF = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
NIGHTLY = WF['jobs']['nightly-selftest']
OWNER = 'usr_GCWlMxENgr9vpwph'


def nightly_script() -> str:
    return next(s['run'] for s in NIGHTLY['steps'] if s.get('run') and 'platform-build' in s['run'])


class S2WorkerFollowsTheQuote(unittest.TestCase):
    """The nightly API runs with OMNI_FOUNDER_NO_BUILD_LIMIT=0 but the worker, a separate long-running process, keeps
    the flag on: it lifted the capability ceiling to 25 and the call limit to 400 for the $2 build."""

    @staticmethod
    def admitted(flag: str) -> dict:
        from omni_prod import investor_app
        from omni_prod.pricing import PLAN_CATALOG, PlanCode
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': flag}):
            _quote, components = investor_app._m5_build_economics_quote(
                PLAN_CATALOG[PlanCode.BASIC], credits=60, with_components=True, founder=True)
        return {'user_id': OWNER, 'economics_quote': {'components': components}}

    def test_a_quote_admitted_with_the_flag_at_zero_stays_limited_on_a_worker_whose_flag_is_on(self):
        from omni_prod.worker_tasks import bind_model_budget_to_reservation, capability_ceiling_for
        from tests.test_worker_budget_binding import _gw
        request = self.admitted('0')
        self.assertNotIn('founder_no_build_limit', request['economics_quote']['components'])
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '1'}):        # the worker process
            ceiling = capability_ceiling_for(request)
            gateway = _gw('0.5')
            evidence = bind_model_budget_to_reservation(gateway, request)
        self.assertEqual(ceiling, Decimal('0'), 'the capability ceiling is the quoted slice, not the safety bound of 25')
        self.assertEqual(evidence['effective_budget_usd'], '2.00')
        self.assertEqual(gateway.policy.max_external_calls_per_build, 50, 'the call limit is not lifted to 400')
        self.assertNotIn('founder_no_build_limit', evidence)

    def test_a_quote_admitted_with_the_flag_on_keeps_the_owners_safety_bounds(self):
        from omni_prod.pricing import FOUNDER_SAFETY_BUILD_USD, FOUNDER_SAFETY_CALLS_PER_BUILD
        from omni_prod.worker_tasks import bind_model_budget_to_reservation, capability_ceiling_for
        from tests.test_worker_budget_binding import _gw
        request = self.admitted('1')
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '1'}):
            ceiling = capability_ceiling_for(request)
            gateway = _gw('0.5')
            evidence = bind_model_budget_to_reservation(gateway, request)
        self.assertEqual(ceiling, FOUNDER_SAFETY_BUILD_USD)
        self.assertEqual(gateway.policy.max_external_calls_per_build, FOUNDER_SAFETY_CALLS_PER_BUILD)
        self.assertTrue(evidence['founder_no_build_limit'])

    def test_the_worker_flag_at_zero_still_limits_a_marked_quote(self):
        from omni_prod.worker_tasks import capability_ceiling_for
        request = self.admitted('1')
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '0'}):
            self.assertEqual(capability_ceiling_for(request), Decimal('0'))

    def test_the_marker_alone_grants_nothing_to_another_account(self):
        from omni_prod.worker_tasks import capability_ceiling_for
        request = self.admitted('1')
        request['user_id'] = 'usr_someone_else'
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '1'}):
            self.assertEqual(capability_ceiling_for(request), Decimal('0'))

    def test_the_workflow_sets_the_flag_to_zero_on_the_build_container_and_says_what_it_does(self):
        script = nightly_script()
        line = next(l for l in script.splitlines() if 'platform-build' in l or '"$BUILD_TIMEOUT_SECONDS"' in l)
        self.assertIn('-e OMNI_FOUNDER_NO_BUILD_LIMIT=0', line)
        self.assertIn('quote_owner_unlimited', script)           # the comment names the code that makes the worker follow the quote
        self.assertNotIn('applies the per-build cap to this', script)


if __name__ == '__main__':
    unittest.main()
