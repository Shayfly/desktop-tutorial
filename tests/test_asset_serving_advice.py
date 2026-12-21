"""The website advice about serving images (ASSET_SERVING) must give a way that works on python:3.11-slim (the owner's football game, 2026-12-21).

The advice used to end "e.g. mimetypes.guess_type". On the sandbox runtime there is no /etc/mime.types and Python 3.11 has no .webp of its own, so a
server that followed it answered `application/octet-stream` for a .webp and the preview smoke refused it. These tests read the REAL text the model
receives (generated_images.prompt_block and uploaded_assets.install_main_image, not a copy of the sentence), take the map out of that text, write the
server the advice describes, and run the REAL omni_prod.preview_smoke against it in a process that knows no system types. NOTHING here was tested
against a real build: no model wrote a server from this advice.
"""
import ast
import json
import re
import sys
import unittest

from omni_prod import generated_images as G
from omni_prod.preview_smoke import PreviewReadyExecutor
from tests import test_game_serve as S
from tests.test_contract_prompt_readers import PHOTO_SHA, PROD_SHA, contract, engine_for, worker_install
from tests.test_generated_images_in_page import CAFE, evidence_for, image_req, png
from tests.test_m495_capability_executor import MemoryStore
from omni_prod.capabilities import CapabilityPlan

PAGE = ("<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Shop</title></head><body><h1>Football shop</h1><p>" + 'Boots, balls and kits for every pitch, shipped fast. ' * 8 + "</p>"
        "<img src='assets/148ai-stage-1.webp' alt='the pitch'><form><input name='q'><button>Search</button></form></body></html>")


def generated_prompt_block() -> str:
    store = MemoryStore()
    ev = evidence_for(store, [('cap-media-image-generate', 'VERIFIED', [png(64, 48)])])
    return G.prompt_block(G.collect(plan=CapabilityPlan((image_req(),), ()), evidence=ev, store=store, prompt=CAFE))


def uploaded_prompt() -> str:
    out, _ = worker_install(engine_for('x'), contract().prompt.replace(PROD_SHA, PHOTO_SHA))
    return out


def map_in(text: str) -> dict:
    m = re.search(r"ASSET_TYPES = (\{[^}]*\})", text)
    assert m, 'the advice carries no ASSET_TYPES map'
    return ast.literal_eval(m.group(1))


def server_from_advice(types: dict) -> str:
    """The small server a model writes when it follows the advice: a fixed map, looked up by the lower-cased extension."""
    return (SERVER % {'types': repr(types), 'page': repr(PAGE)})


SERVER = '''import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ASSET_TYPES = %(types)s
PAGE = %(page)s


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/assets/'):
            name = os.path.basename(self.path)
            body, kind = open(os.path.join('assets', name), 'rb').read(), ASSET_TYPES[os.path.splitext(name)[1].lower()]
        else:
            body, kind = PAGE.encode(), 'text/html; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


os.chdir(os.path.dirname(os.path.abspath(__file__)))
ThreadingHTTPServer(('0.0.0.0', int(os.environ['PORT'])), H).serve_forever()
'''


GUESS_SERVER = ('import os, mimetypes\nfrom http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n'
                f'PAGE = {PAGE!r}\n'
                'class H(BaseHTTPRequestHandler):\n'
                '    def do_GET(self):\n'
                "        if self.path.startswith('/assets/'):\n"
                "            name = os.path.basename(self.path)\n"
                "            body, kind = open(os.path.join('assets', name), 'rb').read(), mimetypes.guess_type(name)[0] or 'application/octet-stream'\n"
                '        else:\n'
                "            body, kind = PAGE.encode(), 'text/html; charset=utf-8'\n"
                '        self.send_response(200); self.send_header("Content-Type", kind); self.end_headers(); self.wfile.write(body)\n'
                '    def log_message(self, *a): pass\n'
                "os.chdir(os.path.dirname(os.path.abspath(__file__)))\n"
                "ThreadingHTTPServer(('0.0.0.0', int(os.environ['PORT'])), H).serve_forever()\n")


def repo(app: str) -> dict:
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, '-I', '-c', S._NO_SYSTEM_TYPES], 'port': S._free_port(),
                'health_path': '/', 'build': [], 'verify': [{'name': 't', 'argv': ['true'], 'acceptance_ids': ['A1']}]}
    return {'.omni/project.json': json.dumps(manifest), 'app.py': app, S.STAGE: S.WEBP}


def smoke(files):
    ex = PreviewReadyExecutor(S._Sandbox())
    return ex.execute(repository=files, spec=None)


class TheAdviceTheModelReceives(unittest.TestCase):
    def test_both_prompts_carry_the_same_advice_with_a_map_that_names_webp(self):
        for name, text in (('generated', generated_prompt_block()), ('uploaded', uploaded_prompt())):
            with self.subTest(prompt=name):
                self.assertIn(G.ASSET_SERVING, text)
                self.assertEqual(map_in(text), {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'})

    def test_the_advice_no_longer_recommends_the_system_type_table(self):
        for text in (generated_prompt_block(), uploaded_prompt()):
            self.assertNotRegex(text, r'e\.g\. mimetypes\.guess_type')
            self.assertRegex(text, r'(?i)(do not|never) .{0,40}mimetypes\.guess_type')
            self.assertIn('application/octet-stream', text)

    def test_a_server_that_follows_the_advice_passes_the_real_smoke_without_system_types(self):
        types = map_in(generated_prompt_block())
        report = smoke(repo(server_from_advice(types)))
        self.assertTrue(report.passed, [f.message for f in report.failures])

    def test_the_old_advice_was_a_real_fault_the_same_smoke_refuses_it(self):
        report = smoke(repo(GUESS_SERVER))
        self.assertFalse(report.passed)
        self.assertIn("answered Content-Type 'application/octet-stream', not image/webp", report.failures[0].message)


if __name__ == '__main__':
    unittest.main()
