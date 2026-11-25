"""#455 T6: the reduced-output answer is validated like every other answer.

When a route's worst case does not fit the remaining budget, the router re-runs the SAME model once with the largest
output allowance that fits (routed_gateway.fit_to_budget). The normal path checks every answer with the caller's
`validate` (an unusable answer moves on to the next route); the fitted answer was returned unchecked, so a repair whose
code had lost its indentation reached the build whenever it came from a fitted call.

Real path: the production repair agent (autonomous_agents.RepairAgent, with its real validate, _code_shape_guard)
through the production TaskTaggedGateway and the worker's RoutedModelGateway over infra/worker-host/model-catalog.json
(tests/a7_provider_http.py), its budget bound with the real bind_budget, as the worker binds it. Only
urllib.request.urlopen is replaced; it answers per model. The budget is computed from this very request and the
catalog's Sonnet price: Sonnet's worst case (32k output) does not fit, 7,000 output tokens do (the repair minimum is
6,000), so the first route is a fitted call.
Mutations: tests/negative_controls/fitted_answer_validated.json."""
from __future__ import annotations

import unittest

from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_agents import RepairAgent
from omni_prod.model_router import estimated_cost
from omni_prod.product_spec import ProductSpec
from tests.a7_provider_http import ProviderHttp, production_gateway, task_types

SPEC = ProductSpec.from_dict({
    'title': 'Counter', 'summary': 'a counter page', 'stack': ['python'],
    'requirements': [{'id': 'R1', 'text': 'GET / answers 200', 'kind': 'functional', 'mandatory': True}],
    'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'GET / returns 200'}]})
FAILURES = [{'acceptance_id': 'A1', 'message': 'GET / returned 500', 'evidence': 'NameError: name x is not defined'}]
REPO = {'file_count': 1, 'total_chars': 30, 'files': [{'path': 'app.py', 'content': 'def home():\n    return x\n'}]}
LOST = {'files': [{'path': 'app.py', 'content': 'def home():\nreturn 1\n'}]}          # the indentation is gone
GOOD = {'files': [{'path': 'app.py', 'content': 'def home():\n    return 1\n'}]}
SONNET = 'anthropic-claude-sonnet-5-5'


def request_input_tokens() -> int:
    """The router's input bound for this repair request (UTF-8 bytes of system + user, + 64)."""
    seen = {}

    class Capture:
        def complete_json(self, **kw):
            seen.update(kw)
            return GOOD
    RepairAgent(Capture()).repair(spec=SPEC, repo_summary=REPO, failures=FAILURES)
    return len(f"{seen['system']}{seen['user']}".encode('utf-8')) + 64


def repair(answers):
    routed = production_gateway()
    sonnet = next(m.option for m in routed.ranked if m.endpoint.name == SONNET)
    routed.bind_budget(estimated_cost(sonnet, input_tokens=request_input_tokens(), output_tokens=7000))
    with ProviderHttp(answers=answers).serving() as http:
        patches = RepairAgent(TaskTaggedGateway(routed, 'repair')).repair(spec=SPEC, repo_summary=REPO,
                                                                          failures=FAILURES)
    return patches, routed, http


class TheFittedAnswerIsValidated(unittest.TestCase):
    def test_an_unusable_fitted_answer_moves_on_to_the_next_route(self):
        patches, routed, http = repair({'claude-sonnet-5-5': LOST, 'gemini-3.8-flash': GOOD})
        self.assertEqual([(p.path, p.content) for p in patches], [('app.py', 'def home():\n    return 1\n')])
        self.assertEqual(http.models, ['claude-sonnet-5-5', 'gemini-3.8-flash'])
        first = routed.recorder.records[0]
        self.assertEqual((first.provider, first.outcome), (SONNET, 'ok'))     # it answered; validate rejected it
        self.assertIn('output allowance cut to', first.selection_reason)        # and it was the fitted call
        self.assertEqual(task_types(routed), ['repair', 'repair'])

    def test_a_usable_fitted_answer_is_returned(self):
        patches, routed, http = repair({'claude-sonnet-5-5': GOOD})
        self.assertEqual([(p.path, p.content) for p in patches], [('app.py', 'def home():\n    return 1\n')])
        self.assertEqual(http.models, ['claude-sonnet-5-5'])
        self.assertIn('output allowance cut to', routed.recorder.records[0].selection_reason)


if __name__ == '__main__':
    unittest.main()
