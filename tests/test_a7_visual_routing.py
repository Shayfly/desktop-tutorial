"""A7 uses its own measured vision route, with the existing plan review cap."""
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod.design_review import DesignCritic
from omni_prod.g_apple import reviewers
from omni_prod.model_gateway import ModelGatewayError
from omni_prod import vision_models
from tests.test_vision_route_guard import gateway, IMAGE


class A7Routing(unittest.TestCase):
    def test_flag_off_keeps_both_existing_review_call_sites(self):
        self.check_call_sites('0', 'review')

    def test_flag_on_separates_both_visual_review_call_sites(self):
        self.check_call_sites('1', 'visual_review')

    def check_call_sites(self, flag, expected):
        gw = mock.Mock(accepts_task_tag=True, last_usage=None)
        gw.complete_json.return_value = {'score': 90, 'findings': [], 'category_marks': ['test']}
        with mock.patch.dict('os.environ', {'OMNI_VISUAL_REVIEW_GEMINI': flag}):
            critic = DesignCritic(gw)
            self.assertEqual(critic.review(spec=SimpleNamespace(), shots={'desktop': IMAGE[0]})['status'], 'REVIEWED')
            self.assertEqual(reviewers.review(gw, 'brand_category', {'desktop': IMAGE[0]})['status'], 'REVIEWED')
        self.assertEqual([c.kwargs['task'] for c in gw.complete_json.call_args_list], [expected, expected])
        self.assertTrue(all(c.kwargs['images'] == IMAGE for c in gw.complete_json.call_args_list))

    def test_untagged_gateway_is_not_contacted_when_a7_is_enabled(self):
        gw = mock.Mock(accepts_task_tag=False)
        with mock.patch.dict('os.environ', {'OMNI_VISUAL_REVIEW_GEMINI': '1'}):
            self.assertEqual(DesignCritic(gw).review(spec=SimpleNamespace(), shots={'desktop': IMAGE[0]})['status'],
                             'NOT_RUN')
            self.assertEqual(reviewers.review(gw, 'brand_category', {'desktop': IMAGE[0]})['status'], 'NOT_RUN')
        gw.complete_json.assert_not_called()

    def test_real_gateway_routes_a7_only_to_measured_gemini_and_preserves_a6(self):
        gw, contacted = gateway()
        kw = dict(system='s', user='u', max_tokens=1000)
        self.assertEqual(gw.ranked_routes(kw, 'review')[0][0].endpoint.model, 'gpt-6.1-sol')
        self.assertEqual(gw.complete_json(**kw, task='visual_review', images=IMAGE), {'ok': 'gemini-3.8-flash'})
        self.assertEqual(contacted, [('gemini-3.8-flash', True)])
        self.assertEqual(gw.recorder.records[-1].task_type, 'visual_review')
        self.assertEqual(gw.ranked_routes(kw, 'review')[0][0].endpoint.model, 'gpt-6.1-sol')

    def test_no_screenshot_or_vision_evidence_never_contacts_provider(self):
        gw, contacted = gateway()
        kw = dict(system='s', user='u', max_tokens=1000, task='visual_review')
        with self.assertRaises(ModelGatewayError):
            gw.complete_json(**kw)
        with mock.patch.dict(vision_models.VISION_MODELS):
            del vision_models.VISION_MODELS['gemini-3.8-flash']
            with self.assertRaises(ModelGatewayError):
                gw.complete_json(**kw, images=IMAGE)
        self.assertEqual(contacted, [])

    def test_failed_gemini_does_not_fall_back_to_an_unapproved_provider(self):
        gw, contacted = gateway(failing=['gemini-3.8-flash'])
        with self.assertRaises(ModelGatewayError):
            gw.complete_json(system='s', user='u', max_tokens=1000, task='visual_review', images=IMAGE)
        self.assertEqual(contacted, [('gemini-3.8-flash', True)])


class TheRecorderKnowsTheA7Agent(unittest.TestCase):
    """The shared A6+A7 review budget is tested on the real AgentRuntime (tests/test_plan_driven_execution.py, PostgreSQL,
    run by the intake-budget-pg job): a Mock in place of the runtime proved nothing at the money boundary (AGENTS.md
    rule 2). Here, without a database: the runtime's own permission engine accepts every agent the recorder names."""

    def test_every_model_task_maps_to_an_agent_the_runtime_knows(self):
        from omni_prod.agent_os.recorder import MODEL_TASK_AGENT
        from omni_prod.agent_os.runtime import PermissionEngine
        for task, (agent, skills) in MODEL_TASK_AGENT.items():
            with self.subTest(task=task):
                PermissionEngine.check(agent, skills)                 # raises RuntimeViolation for an unknown agent
        self.assertEqual(MODEL_TASK_AGENT['visual_review'][0], MODEL_TASK_AGENT['review'][0])


if __name__ == '__main__':
    unittest.main()
