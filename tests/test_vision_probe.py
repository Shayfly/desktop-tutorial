"""The live vision probe (omni_prod.vision_probe) before it is run against paid providers: the pictures are what they
claim (decoded pixel by pixel), a blind model that guesses one fixed answer cannot pass, a provider error is a failed
probe and not a crash, the run is bounded, and a model routed for images that fails ends the run non-zero."""
from __future__ import annotations

import io
import json
import unittest
import zlib
from contextlib import redirect_stdout
from types import SimpleNamespace

from omni_prod import vision_probe as vp
from omni_prod.model_gateway import _image_mime


def pixels(png: bytes):
    assert png.startswith(b'\x89PNG\r\n\x1a\n')
    pos, idat, size = 8, b'', None
    while pos < len(png):
        n = int.from_bytes(png[pos:pos + 4], 'big'); kind = png[pos + 4:pos + 8]; data = png[pos + 8:pos + 8 + n]
        if kind == b'IHDR':
            size = int.from_bytes(data[:4], 'big')
        if kind == b'IDAT':
            idat += data
        pos += 12 + n
    raw, row = zlib.decompress(idat), 1 + 3 * size
    return size, lambda x, y: tuple(raw[y * row + 1 + 3 * x: y * row + 4 + 3 * x])


class Seeing:
    """Answers from the pixels it is sent -- a model that really looks."""
    def complete(self, *, images, **kw):
        size, px = pixels(images[0])
        colour = 'red' if px(size // 2, size // 2)[0] > 200 else 'blue'
        shape = 'triangle' if px(int(size * 0.2), int(size * 0.75)) != (255, 255, 255) and \
            px(size // 2, int(size * 0.88)) == (255, 255, 255) else 'circle'
        return json.dumps({'shape': shape, 'color': colour})


class Blind:
    def complete(self, **kw):
        return 'Here you go: {"shape": "circle", "color": "red"}'


class Down:
    def complete(self, **kw):
        raise TimeoutError('provider timed out')


def catalog(*names):
    return [SimpleNamespace(endpoint=SimpleNamespace(model=n, name=n)) for n in names]


class VisionProbe(unittest.TestCase):
    def test_the_pictures_are_real_pngs_of_what_they_claim(self):
        for name, (shape, colour) in vp.PICTURES.items():
            png = vp.picture(name)
            self.assertEqual(_image_mime(png), 'image/png')
            size, px = pixels(png)
            self.assertEqual(size, vp.SIZE)
            self.assertEqual(px(size // 2, size // 2), vp._RGB[colour])     # the shape covers the centre
            self.assertEqual(px(2, 2), (255, 255, 255))                     # white background
        self.assertNotEqual(vp.picture('red circle'), vp.picture('blue triangle'))

    def test_a_model_that_sees_passes_and_a_fixed_guess_cannot(self):
        results = vp.run(catalog('seer', 'blind', 'down'),
                         lambda ep: {'seer': Seeing(), 'blind': Blind(), 'down': Down()}[ep.model])
        by = {r['model']: r for r in results}
        self.assertTrue(by['seer']['passed'], by['seer'])
        self.assertFalse(by['blind']['passed'])
        self.assertEqual([a['ok'] for a in by['blind']['answers']], [True, False])
        self.assertFalse(by['down']['passed'])
        self.assertIn('TimeoutError', by['down']['answers'][0]['error'])

    def test_a_routed_model_that_fails_ends_the_run_non_zero_and_says_so(self):
        results = vp.run(catalog('seer', 'blind'), lambda ep: Seeing() if ep.model == 'seer' else Blind())
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(vp.report(results, {'seer'}), 0)
            self.assertEqual(vp.report(results, {'seer', 'blind'}), 1)
        self.assertIn('::error title=vision probe calibration::blind is routed for images', out.getvalue())
        self.assertIn('::notice title=vision probe blind::FAIL (not routed for images)', out.getvalue())

    def test_pending_entries_do_not_consume_the_probe_bound(self):
        pending = [SimpleNamespace(endpoint=None)] * vp.MAX_MODELS
        result = vp.run(pending + catalog("seer"), lambda ep: Seeing())
        self.assertEqual([r["model"] for r in result], ["seer"])

    def test_the_run_is_bounded_and_never_empty(self):
        with self.assertRaises(SystemExit):
            vp.run([], lambda ep: Seeing())
        with self.assertRaises(SystemExit):
            vp.run(catalog(*[f'm{i}' for i in range(vp.MAX_MODELS + 1)]), lambda ep: Seeing())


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
