"""A7 reaches the router as 'visual_review' through the REAL production wrapper, at all three production sites.

#526 review finding 1: TaskTaggedGateway replaces its caller's task with its own (attempt_ledger.py), and every
production site wrapped the A7 reviewers with 'review' -- the design critic (design_review.install_design_critic),
G-APPLE in a customer's build (worker_tasks._run_live_build_job) and in the rehearsal (rehearsal.run). With the flag
on, A7 still routed as 'review'. #526's tests used a Mock gateway and never crossed the wrapper.

Real path: each production site itself builds the wrapper (visual_review_route.review_gateway) around the worker's own
RoutedModelGateway over infra/worker-host/model-catalog.json (tests/a7_provider_http.py); the real design critic and
G-APPLE reviewers call it; the real OpenAICompatibleGateway builds the request. Only urllib.request.urlopen is
replaced, and it records which model each request named. The worker job runs through the m495 harness (fake jobs,
platform and engine); the rehearsal with its components patched, as tests/test_rehearsal_installs_the_request.py does.
Mutations: tests/negative_controls/a7_port.json (NC-B1 design critic site, NC-B2 worker site, NC-B3 rehearsal site,
NC-B4 the guard against a gateway tagged with another task)."""
from __future__ import annotations

import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.g_apple import reviewers
from tests.a7_provider_http import GEMINI_HOST, IMAGE, ProviderHttp, a7_flag, production_gateway, task_types

SHOTS = {'desktop': IMAGE, 'mobile': IMAGE}
REQUEST = 'אתר לבית קפה שכונתי בשם קפה נחמה, תפריט עם מחירים, שעות פתיחה וטלפון 03-5551234'


class Stop(Exception):
    pass


def critic_site(routed):
    """design_review.install_design_critic on an engine wired as investor_app._live_components wires it."""
    from omni_prod.autonomous_agents import RepairAgent
    from omni_prod.design_review import install_design_critic
    from omni_prod.visual_qa import VisualQAExecutor
    engine = SimpleNamespace(executor=VisualQAExecutor(None), repairer=RepairAgent(TaskTaggedGateway(routed, 'repair')))
    with mock.patch.dict('os.environ', {'OMNI_DESIGN_REVIEW': 'all'}):
        assert install_design_critic(engine, {'user_id': 'usr_a7'}, REQUEST)
    critic = engine.executor.design_critic
    return lambda: critic.review(spec=SimpleNamespace(title='קפה נחמה'), shots=SHOTS)


def worker_site(routed):
    """The G-APPLE gateway the customer's build installs (worker_tasks._run_live_build_job)."""
    from omni_prod import worker_tasks
    from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
    from tests.test_m495_worker_capabilities import FakeJobs, passing_engine, platform_for
    plan = CapabilityPlan((CapabilityRequirement('cap-plan', 'software.plan', 'plan', True),), ())
    jobs = FakeJobs(plan)
    jobs.request.update(prompt=REQUEST, economics_quote={'components': {'llm_maximum_usd': '1.00'}})
    engine = passing_engine()
    workspace = MagicMock()
    workspace.commit.return_value = SimpleNamespace(id='v1', artifact_key='a.zip')
    worker_tasks._run_live_build_job(
        'bld_a7', jobs=jobs, platform=platform_for(plan), workspace=workspace,
        components_factory=lambda: (engine, routed),
        quality_fn=lambda **kw: SimpleNamespace(passed=True, score=100, minimum_score=80, blockers=(),
                                                to_dict=lambda: {}),
        security_fn=lambda repo: SimpleNamespace(passed=True, findings=(), to_dict=lambda: {}))
    gateway = engine.apple_gate.gateway
    return lambda: reviewers.review(gateway, 'brand_category', SHOTS, business=REQUEST)


def rehearsal_site(routed):
    """The G-APPLE gateway the rehearsal installs (rehearsal.run), right before its build."""
    from omni_prod import rehearsal

    class Inner:
        def execute(self, *, repository, spec):
            raise AssertionError('not reached')

    def build(prompt):
        raise Stop('the build itself is not part of this test')
    engine = SimpleNamespace(executor=Inner(), architect=None, build=build)
    with mock.patch('omni_prod.investor_app._live_components', return_value=(engine, routed)):
        report = rehearsal.run(REQUEST)
    assert 'g_apple_error' not in report, report.get('g_apple_error')
    gateway = engine.apple_gate.gateway
    return lambda: reviewers.review(gateway, 'typography_layout', SHOTS)


def run_site(site, flag):
    """Install at the production site and call its reviewer once; (review, routed gateway, provider HTTP)."""
    routed = production_gateway()
    with ProviderHttp().serving() as http, a7_flag(flag):
        call = site(routed)
        before = len(http.calls)
        review = call()
    return review, routed, http.calls[before:]


class EverySiteRoutesA7AsVisualReview(unittest.TestCase):
    def check_on(self, site):
        review, routed, calls = run_site(site, '1')
        self.assertEqual(review['status'], 'REVIEWED', review)
        self.assertEqual(task_types(routed)[-1:], ['visual_review'])
        self.assertEqual(calls, [(GEMINI_HOST, 'gemini-3.8-flash', True)])
        self.assertEqual(routed.events[-1].model, 'gemini-3.8-flash')
        self.assertTrue(routed.events[-1].ok)

    def check_off(self, site):
        review, routed, calls = run_site(site, None)
        self.assertEqual(review['status'], 'REVIEWED', review)
        self.assertEqual(task_types(routed)[-1:], ['review'])
        # the existing review route is unchanged: the QA station's first vision model
        self.assertEqual(calls, [('api.openai.com', 'gpt-6.1-sol', True)])

    def test_design_critic_site_flag_on(self):
        self.check_on(critic_site)

    def test_design_critic_site_flag_off(self):
        self.check_off(critic_site)

    def test_worker_g_apple_site_flag_on(self):
        self.check_on(worker_site)

    def test_worker_g_apple_site_flag_off(self):
        self.check_off(worker_site)

    def test_rehearsal_g_apple_site_flag_on(self):
        self.check_on(rehearsal_site)

    def test_rehearsal_g_apple_site_flag_off(self):
        self.check_off(rehearsal_site)


class AGatewayThatWouldSendAnotherTaskIsNotRun(unittest.TestCase):
    """The guard #526 meant: the wrapper answers accepts_task_tag for its inner gateway, so 'it takes a task tag' did
    not prove that the caller's task would reach the router."""

    def test_a_gateway_tagged_review_is_not_run_with_the_flag_on_and_nothing_is_contacted(self):
        from omni_prod.design_review import DesignCritic
        routed = production_gateway()
        with ProviderHttp().serving() as http, a7_flag('1'):
            tagged = TaskTaggedGateway(routed, 'review')
            critic = DesignCritic(tagged).review(spec=SimpleNamespace(), shots=SHOTS)
            apple = reviewers.review(tagged, 'brand_category', SHOTS, business=REQUEST)
        for result in (critic, apple):
            self.assertEqual(result['status'], 'NOT_RUN')
            self.assertIn("cannot enforce the visual review route (it sends the task 'review')", result['reason'])
        self.assertEqual(http.calls, [])
        self.assertEqual(routed.recorder.records, [])
        self.assertEqual(routed.state.external_spend_usd, Decimal('0'))

    def test_an_unknown_flag_value_stops_the_install(self):
        with self.assertRaisesRegex(ValueError, 'OMNI_VISUAL_REVIEW_GEMINI'):
            run_site(critic_site, 'maybe')


if __name__ == '__main__':
    unittest.main()
