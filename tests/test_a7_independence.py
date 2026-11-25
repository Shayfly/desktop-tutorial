"""The A7 critic is never the model that wrote the code (#526 review finding 2).

TaskClass.require_independent_of was only a soft sort key, for 'review' only (routed_gateway.ranked_routes), and
visual_review did not declare it. codegen's second station model is gemini-3-8-flash, so the Gemini critic could grade
a site Gemini wrote. Now visual_review declares codegen/repair/modification and the router ENFORCES it
(task_policy.ENFORCED_INDEPENDENCE): every candidate -- configured primary, ranked catalog model, configured fallback --
whose endpoint name or model id served one of those tasks in this build is dropped with an event, and with none left
the router's A7 step raises NoIndependentModel before any attempt or reservation. Since 2026-11-25 the router then
serves the call exactly as with the flag off (task 'review') and records why (tests/test_a7_build_limits.py): A7 itself
is never attempted on an author. 'review' is unchanged (owner decision pending).

Real path: the worker's RoutedModelGateway over infra/worker-host/model-catalog.json (tests/a7_provider_http.py); the
authoring call goes through the real TaskTaggedGateway and router, so the author is RECORDED by the router itself, not
set by the test; the A7 reviewers get the production wrapper (visual_review_route.review_gateway). Only
urllib.request.urlopen is replaced. A test that adds a catalog row or a configured route says so.
Mutations: tests/negative_controls/a7_port.json (NC-C1..NC-C8)."""
from __future__ import annotations

import json
import unittest
from decimal import Decimal
from types import SimpleNamespace

from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.design_review import DesignCritic
from omni_prod.g_apple import reviewers
from omni_prod.model_gateway import ModelEndpoint
from omni_prod.routed_gateway import ProviderRoute
from omni_prod.visual_review_route import review_gateway
from tests.a7_provider_http import (CATALOG_TEXT, GEMINI_HOST, IMAGE, ProviderHttp, a7_flag, production_gateway,
                                    task_types)

CALL = dict(system='s', user='u', max_tokens=1000)
SHOTS = {'desktop': IMAGE, 'mobile': IMAGE}
CATALOG_HOSTS = {'api.anthropic.com', GEMINI_HOST, 'api.openai.com'}
DIRECT = 'gemini-direct.example'           # a second endpoint serving the same model id (fixture host, never resolved)


def author(routed, task='codegen'):
    """One authoring call through the production tagging, as the build's agents make it."""
    return TaskTaggedGateway(routed, task).complete_json(**CALL)


class TheCriticIsNeverTheAuthor(unittest.TestCase):
    def assert_no_independent_model(self, routed, http):
        """A7 is never attempted on an author: no visual_review attempt (so no reservation for it); the call is served
        by the review route, as with the flag off, and the reason is the router's NoIndependentModel."""
        before = len(routed.recorder.records)
        with a7_flag('1'):
            routed.complete_json(**CALL, task='visual_review', images=(IMAGE,))
        new = routed.recorder.records[before:]
        self.assertTrue(new)
        self.assertEqual({r.task_type for r in new}, {'review'})
        self.assertTrue(routed.last_visual_fallback.startswith(
            'every visual_review model wrote code in this build (no model independent of the code authors for '
            'visual_review'), routed.last_visual_fallback)
        self.assertEqual([e.reason for e in routed.events].count('visual review served by the review route'), 1)
        return routed.last_visual_fallback

    def test_flash_wrote_the_code_so_a7_is_not_run_and_nothing_is_contacted(self):
        routed = production_gateway()
        with ProviderHttp(broken={'claude-sonnet-5-5'}).serving() as http:       # the code station's first model fails
            author(routed)
            self.assertEqual(routed.models_by_task['codegen'], {'gemini-3-8-flash'})
            self.assertEqual(routed.model_ids_by_task['codegen'], {'gemini-3.8-flash'})
            why = self.assert_no_independent_model(routed, http)
            self.assertIn('every eligible route (gemini-3.8-flash) served codegen/repair/modification', why)
            dropped = [e for e in routed.events if e.reason == 'reviewer independence']
            self.assertEqual([(e.provider, e.ok) for e in dropped], [('gemini-3-8-flash', False)])
            self.assertIn('must be independent of the authors', dropped[0].error)
            # both production call sites: never A7 on the author; served as with the flag off, and the reason recorded
            before = len(routed.recorder.records)
            with a7_flag('1'):
                critic = DesignCritic(review_gateway(routed)).review(spec=SimpleNamespace(), shots=SHOTS)
                apple = reviewers.review(review_gateway(routed), 'brand_category', SHOTS, business='קפה נחמה')
            self.assertEqual({r.task_type for r in routed.recorder.records[before:]}, {'review'})
        for result in (critic, apple):
            self.assertEqual(result['status'], 'REVIEWED', result)
            self.assertTrue(result['route_fallback'].startswith('every visual_review model wrote code in this build'))

    def test_sonnet_wrote_the_code_so_gemini_reviews(self):
        routed = production_gateway()
        with ProviderHttp().serving() as http:
            author(routed)
            self.assertEqual(routed.models_by_task['codegen'], {'anthropic-claude-sonnet-5-5'})
            with a7_flag('1'):
                review = reviewers.review(review_gateway(routed), 'typography_layout', SHOTS)
        self.assertEqual(review['status'], 'REVIEWED', review)
        self.assertEqual(http.calls[-1], (GEMINI_HOST, 'gemini-3.8-flash', True))
        self.assertEqual(task_types(routed), ['codegen', 'visual_review'])

    def test_every_a7_call_of_a_build_is_served_not_only_the_first(self):
        # a build makes several A7 calls on one gateway per round (both G-APPLE reviewers, the design critic) and more
        # in later rounds: serving visual_review does not make Gemini an author of the code
        routed = production_gateway()
        with ProviderHttp().serving() as http:
            author(routed)
            with a7_flag('1'):
                results = [reviewers.review(review_gateway(routed), name, SHOTS, business='קפה נחמה')
                           for name in reviewers.REVIEWERS * 2]
                results.append(DesignCritic(review_gateway(routed)).review(spec=SimpleNamespace(), shots=SHOTS))
        self.assertEqual([r['status'] for r in results], ['REVIEWED'] * 5)
        self.assertEqual(task_types(routed), ['codegen'] + ['visual_review'] * 5)
        self.assertEqual(http.models[1:], ['gemini-3.8-flash'] * 5)
        self.assertEqual(routed.visual_review_fallbacks, [])

    def test_the_same_model_under_another_catalog_name_is_excluded_by_its_model_id(self):
        # fixture: one more catalog row, the same model id behind another endpoint name and host
        row = dict(next(r for r in json.loads(CATALOG_TEXT) if r['name'] == 'gemini-3-8-flash'),
                   name='gemini-flash-direct', base_url=f'https://{DIRECT}/v1beta/openai')
        routed = production_gateway(extra_rows=[row])
        # Sonnet and the catalog's own gemini-3-8-flash fail, so the other name writes the code
        with ProviderHttp(broken={'claude-sonnet-5-5'}, broken_hosts={GEMINI_HOST}).serving() as http:
            author(routed)
            self.assertEqual(routed.models_by_task['codegen'], {'gemini-flash-direct'})
            self.assertNotIn('gemini-3-8-flash', routed.models_by_task['codegen'])
            self.assert_no_independent_model(routed, http)
        dropped = {e.provider for e in routed.events if e.reason == 'reviewer independence'}
        self.assertEqual(dropped, {'gemini-3-8-flash', 'gemini-flash-direct'})

    def test_a_configured_primary_that_wrote_the_code_is_excluded(self):
        # fixture: a configured local primary serving the same model id (OMNI_LOCAL_MODEL_URL in production)
        primary = ProviderRoute(ModelEndpoint('local-gemini', 'http://127.0.0.1:8001/v1', 'gemini-3.8-flash'))
        routed = production_gateway(primary=primary)
        with ProviderHttp().serving() as http:
            author(routed)                                   # the primary is tried first and writes the code
            self.assertEqual(http.calls[-1][0], '127.0.0.1')
            self.assertEqual(routed.models_by_task['codegen'], {'local-gemini'})
            self.assert_no_independent_model(routed, http)
        dropped = {e.provider for e in routed.events if e.reason == 'reviewer independence'}
        self.assertEqual(dropped, {'local-gemini', 'gemini-3-8-flash'})

    def test_a_configured_fallback_that_wrote_the_code_is_excluded(self):
        # fixture: a configured external fallback serving the same model id (OMNI_EXTERNAL_MODELS_JSON in production)
        fallback = ProviderRoute(ModelEndpoint('gemini-direct', f'https://{DIRECT}/v1beta/openai', 'gemini-3.8-flash',
                                               api_key='fixture-only', external=True), Decimal('0.25'))
        routed = production_gateway(fallback=[fallback])
        # every catalog host fails, so the configured fallback writes the repair
        with ProviderHttp(broken_hosts=CATALOG_HOSTS).serving() as http:
            author(routed, 'repair')
            self.assertEqual(routed.models_by_task['repair'], {'gemini-direct'})
            self.assertEqual(http.calls[-1][0], DIRECT)
            self.assert_no_independent_model(routed, http)
        dropped = {e.provider for e in routed.events if e.reason == 'reviewer independence'}
        self.assertEqual(dropped, {'gemini-direct', 'gemini-3-8-flash'})


class ReviewIsUnchanged(unittest.TestCase):
    """Not enforced for 'review' (owner decision pending): its author is still used, after every other model."""

    def test_review_still_reaches_the_author_when_nothing_else_answers(self):
        routed = production_gateway()
        with ProviderHttp(broken_hosts={'api.anthropic.com', 'api.openai.com'}).serving() as http:
            author(routed)
            self.assertEqual(routed.models_by_task['codegen'], {'gemini-3-8-flash'})
            before = len(http.calls)
            self.assertEqual(TaskTaggedGateway(routed, 'review').complete_json(**CALL)['score'], 90)
        # the soft sort key: the author is tried last, and still serves
        self.assertEqual(http.models[before:], ['gpt-6.1-sol', 'claude-sonnet-5-5', 'gemini-3.8-flash'])
        self.assertEqual(task_types(routed)[-1], 'review')
        self.assertFalse(any(e.reason == 'reviewer independence' for e in routed.events))


if __name__ == '__main__':
    unittest.main()
