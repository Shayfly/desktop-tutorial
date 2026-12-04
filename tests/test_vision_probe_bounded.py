"""Review of #639, finding F3: the vision probe's documented bound (2 calls per model, owner-approved cost) holds on the
real model client, which since #609 continues a cut answer. Kept apart from tests/test_vision_probe.py so that file's
controls (tests/negative_controls/vision_probe.json) keep their exact expected failures."""
from __future__ import annotations

import io
import json
import unittest

from omni_prod import vision_probe as vp


class _Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class CutWire:
    """A provider that always stops at the output limit, in the middle of the JSON answer; records every request."""

    def __init__(self):
        self.bodies = []

    def urlopen(self, req, timeout=None):
        self.bodies.append(json.loads(req.data.decode()))
        return _Resp(json.dumps({'id': f'r{len(self.bodies)}', 'model': 'm-one',
                                 'choices': [{'message': {'content': '{"shape": "circ'}, 'finish_reason': 'length'}],
                                 'usage': {'prompt_tokens': 900, 'completion_tokens': vp.MAX_TOKENS}}).encode())


class BoundedOnTheRealClient(unittest.TestCase):
    """Review of #639, F3: the module promises 2 calls per model (owner-approved cost). On the real client a cut answer
    was continued up to 8 more times per picture. The REAL path: run() -> OpenAICompatibleGateway -> request.Request."""

    def test_a_cut_answer_is_not_continued_and_is_reported_as_cut(self):
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_gateway import OpenAICompatibleGateway
        entry = {'name': 'm1', 'provider': 'p', 'base_url': 'https://p.example/v1', 'model': 'm-one',
                 'api_key_env': 'PROV_API_KEY', 'quality': 90, 'input_per_million': '1', 'output_per_million': '2',
                 'max_output_tokens': 2000}
        wire = CutWire()
        with self.assertLogs('omni_prod.output_continuation', 'WARNING') as logs:
            results = vp.run(parse_model_catalog(json.dumps([entry]), {'PROV_API_KEY': 'k'}),
                             lambda ep: OpenAICompatibleGateway(ep, urlopen=wire.urlopen))
        self.assertEqual(len(wire.bodies), 2)                         # one request per picture, never more
        (result,) = results
        self.assertFalse(result['passed'])
        for answer in result['answers']:
            self.assertIn('answer cut at the output limit', answer['error'])
            self.assertIn('finish_reason=length', answer['error'])
        self.assertEqual(sum('MODEL_OUTPUT_TRUNCATED_FINAL' in line for line in logs.output), 2)

    def test_an_invalid_bound_raises(self):
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_gateway import OpenAICompatibleGateway
        entry = {'name': 'm1', 'provider': 'p', 'base_url': 'https://p.example/v1', 'model': 'm-one',
                 'api_key_env': 'PROV_API_KEY', 'quality': 90, 'input_per_million': '1', 'output_per_million': '2',
                 'max_output_tokens': 2000}
        (model,) = parse_model_catalog(json.dumps([entry]), {'PROV_API_KEY': 'k'})
        wire = CutWire()
        client = OpenAICompatibleGateway(model.endpoint, urlopen=wire.urlopen)
        for bad in (-1, '0', True):
            client.continuation_bound = bad
            with self.assertRaises(ValueError):
                client.complete(system='s', user='u')
        self.assertEqual(wire.bodies, [])                             # raised before any paid request


if __name__ == '__main__':
    unittest.main()
