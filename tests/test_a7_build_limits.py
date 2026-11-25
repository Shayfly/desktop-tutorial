"""Turning A7 on never costs a build a review it gets today, and G-APPLE never fails a build on the budget (2026-11-25).

Review of the A7 port: with OMNI_VISUAL_REVIEW_GEMINI on, a LIGHT build (Free, Amateur) has no visual_review route --
gemini-3.8-flash ($3.75/M output) is above the class ceiling ($1.50/M) -- and an ADVANCED build's code is written by
gemini-3.8-flash, the only model at the codegen floor under its $8.00/M ceiling, so independence leaves nothing. Both
lost the G-APPLE reviews they get with the flag off. And with under ~1.2 cents left, the reviewer re-raised the budget
stop, so a build whose every check passed ended model_budget_exhausted at an advisory gate.

Now the router serves such a call exactly as with the flag off (task 'review') and records why, naming the class and
its ceiling; and a G-APPLE reviewer with no route that fits the budget is NOT_RUN with the reason.

Real path: the production worker job (worker_tasks._run_live_build_job, m495 harness: fake jobs, platform and engine)
binds the quote's cost class and budget to the worker's RoutedModelGateway over infra/worker-host/model-catalog.json
(bind_model_budget_to_reservation -> bind_budget, restrict_to_cost_class) and installs G-APPLE with the production
wrapper. Inside engine.build the generator's call writes the code through the production tagging, then the installed
AppleGateExecutor.check runs both real reviewers on screenshots, as verification does. Only urllib.request.urlopen is
replaced. The quote's class and budget, and the screenshots, are fixtures (said here).
Mutations: tests/negative_controls/a7_port.json (NC-E1..NC-E6)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.models import BuildStatus
from tests.a7_provider_http import GEMINI_HOST, IMAGE, ProviderHttp, a7_flag, production_gateway

CAFE = ('אתר לבית קפה שכונתי בתל אביב בשם קפה נחמה: תפריט עם מחירים, הסיפור שלנו, שעות פתיחה 07:00 עד 19:00, '
        'טלפון 03-5551234, כתובת אבן גבירול 100 תל אביב')
SHOTS = {'desktop': IMAGE, 'mobile': IMAGE}
PAGE = {'index.html': '<!doctype html><html lang="he" dir="rtl"><head><title>קפה נחמה</title></head>'
                      '<body><h1>קפה נחמה</h1></body></html>'}
CEILING = {'light': '$1.50/M', 'standard': '$5.00/M', 'advanced': '$8.00/M', 'heavy': 'none'}


def run_build(cost_class, flag, *, budget='1.00', author=True):
    """One customer build through the worker job; returns (final transition, the G-APPLE result, gateway, calls)."""
    from omni_prod import rehearsal, worker_tasks
    from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
    from tests.test_m495_worker_capabilities import FakeJobs, passing_engine, platform_for
    plan = CapabilityPlan((CapabilityRequirement('cap-plan', 'software.plan', 'plan', True),), ())
    jobs = FakeJobs(plan)
    components = {'llm_maximum_usd': budget, **({'cost_class': cost_class} if cost_class else {})}
    jobs.request.update(prompt=rehearsal.approved_prompt(CAFE, {'content_only': 'yes', 'personal_data': 'no',
                                                                'login': 'none'}),
                        economics_quote={'components': components})
    routed = production_gateway()
    engine = passing_engine()
    finish, seen = engine.build, {}

    def build(prompt):
        if author:   # the generator writes the code: its route is decided by the build's class, like any call
            TaskTaggedGateway(routed, 'codegen').complete_json(system='s', user='u', max_tokens=1000)
        gate = engine.apple_gate
        gate._inner.last_shots = SHOTS          # what visual QA leaves for G-APPLE
        seen['before'] = len(http.calls)
        seen['apple'] = gate.check(PAGE)
        return finish(prompt)
    engine.build = build
    workspace = MagicMock()
    workspace.commit.return_value = SimpleNamespace(id='v1', artifact_key='a.zip')
    with ProviderHttp().serving() as http, a7_flag(flag):
        worker_tasks._run_live_build_job(
            'bld_a7', jobs=jobs, platform=platform_for(plan), workspace=workspace,
            components_factory=lambda: (engine, routed),
            quality_fn=lambda **kw: SimpleNamespace(passed=True, score=100, minimum_score=80, blockers=(),
                                                    to_dict=lambda: {}),
            security_fn=lambda repo: SimpleNamespace(passed=True, findings=(), to_dict=lambda: {}))
    return jobs.transitions[-1], seen.get('apple'), routed, http.calls[seen.get('before', 0):]


def review_tasks(routed):
    return [r.task_type for r in routed.recorder.records if r.task_type != 'codegen']


class EveryClassKeepsItsReviews(unittest.TestCase):
    def build(self, cost_class, flag):
        final, apple, routed, calls = run_build(cost_class, flag)
        self.assertEqual(final['target'], BuildStatus.READY, final.get('error_code'))
        self.assertEqual([r['status'] for r in apple['reviewers']], ['REVIEWED', 'REVIEWED'], apple['reviewers'])
        return apple, routed, calls

    def check(self, cost_class, *, a7_served: bool):
        off, routed_off, calls_off = self.build(cost_class, None)
        on, routed_on, calls_on = self.build(cost_class, '1')
        self.assertEqual(review_tasks(routed_off), ['review', 'review'])
        self.assertFalse(any('route_fallback' in r for r in off['reviewers']))
        if a7_served:
            self.assertEqual(review_tasks(routed_on), ['visual_review', 'visual_review'])
            self.assertEqual({(host, model) for host, model, _ in calls_on}, {(GEMINI_HOST, 'gemini-3.8-flash')})
            self.assertEqual(routed_on.visual_review_fallbacks, [])
        else:
            # exactly the flag-off route: the same task, the same models, and the reason in the review and the events
            self.assertEqual(review_tasks(routed_on), ['review', 'review'])
            self.assertEqual(calls_on, calls_off)
            for review in on['reviewers']:
                self.assertIn(f'cost class {cost_class} (output ceiling {CEILING[cost_class]}', review['route_fallback'])
                self.assertIn('served by the review route', review['route_fallback'])
            self.assertEqual(len(routed_on.visual_review_fallbacks), 2)
            events = [e for e in routed_on.events if e.reason == 'visual review served by the review route']
            self.assertEqual(len(events), 2)
        return on, calls_on

    def test_light_class_falls_back_to_the_review_route_and_says_the_ceiling(self):
        on, calls = self.check('light', a7_served=False)
        self.assertEqual({model for _, model, _ in calls}, {'claude-sonnet-5-5'})
        self.assertIn('the cost class excludes gemini-3-8-flash (gemini-3.8-flash, $3.75/M output tokens)',
                      on['reviewers'][0]['route_fallback'])

    def test_advanced_class_whose_code_gemini_wrote_falls_back_to_the_review_route(self):
        on, calls = self.check('advanced', a7_served=False)
        self.assertIn('every visual_review model wrote code in this build', on['reviewers'][0]['route_fallback'])

    def test_standard_class_is_reviewed_by_gemini_as_a7(self):
        self.check('standard', a7_served=True)

    def test_heavy_class_is_reviewed_by_gemini_as_a7(self):
        self.check('heavy', a7_served=True)


class TheBudgetNeverFailsABuildAtGApple(unittest.TestCase):
    def test_no_route_fits_the_budget_the_reviewers_are_not_run_and_the_build_is_ready(self):
        for flag in (None, '1'):
            with self.subTest(flag=flag):
                final, apple, routed, calls = run_build(None, flag, budget='0.0005', author=False)
                self.assertEqual(final['target'], BuildStatus.READY, final.get('error_code'))
                self.assertEqual([r['status'] for r in apple['reviewers']], ['NOT_RUN', 'NOT_RUN'])
                for review in apple['reviewers']:
                    self.assertTrue(review['reason'].startswith('RouteBudgetExhausted: external model budget exceeded'))
                    # flag on: A7 did not fit, the flag-off route did not fit either, and both are said
                    self.assertEqual('route_fallback' in review, flag == '1')
                self.assertEqual(calls, [])

    def test_a7_that_does_not_fit_the_budget_is_served_by_the_flag_off_route(self):
        off = run_build(None, None, budget='0.005', author=False)
        on = run_build(None, '1', budget='0.005', author=False)
        for final, apple, routed, calls in (off, on):
            self.assertEqual(final['target'], BuildStatus.READY)
            self.assertEqual([r['status'] for r in apple['reviewers']], ['REVIEWED', 'REVIEWED'])
        self.assertEqual(on[3], off[3])                       # the same requests: gpt-6-luna fits, as with the flag off
        self.assertEqual({model for _, model, _ in on[3]}, {'gpt-6-luna'})
        for review in on[1]['reviewers']:
            self.assertIn('does not fit the remaining budget; cost class not bound', review['route_fallback'])


class NoRouteIsNotCalledNoVision(unittest.TestCase):
    def test_a_call_with_images_and_no_route_at_all_says_no_eligible_route(self):
        from omni_prod.routed_gateway import NoEligibleRoute
        routed = production_gateway()
        routed.restrict_to_cost_class('zero')                 # ceiling $0: no catalog model is left
        with ProviderHttp().serving() as http:
            with self.assertRaises(NoEligibleRoute) as caught:
                routed.complete_json(system='s', user='u', max_tokens=100, task='review', images=(IMAGE,))
        self.assertIn('no eligible model route', str(caught.exception))
        self.assertNotIn('vision', str(caught.exception))
        self.assertEqual(http.calls, [])


if __name__ == '__main__':
    unittest.main()
