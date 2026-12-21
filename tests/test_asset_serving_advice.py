"""The website advice about serving images (ASSET_SERVING) must give a way that works on python:3.11-slim (the owner's football game, 2026-12-21).

The advice used to end "e.g. mimetypes.guess_type". On the sandbox runtime there is no /etc/mime.types and Python 3.11's strict type table has no .webp,
so a server that followed it answered `application/octet-stream` for a .webp and the preview smoke refused it. Review of #871: the first fix indexed the
map hard, which raised KeyError for css, js, svg and every other file under assets/ (the smoke checks only the carried images, so a customer would have
had an unstyled page). The advice is now `ASSET_TYPES.get(ext) or mimetypes.guess_type(name)[0] or 'application/octet-stream'`.

These tests read the REAL text the model receives (generated_images.prompt_block and uploaded_assets.install_main_image, not a copy of the sentence),
take the map, the LOOKUP EXPRESSION and the binary-mode instruction out of that text, put them into a server, and run the REAL omni_prod.preview_smoke
and real requests against it in a process with no system type files and no .webp (tests.test_game_serve._NO_SYSTEM_TYPES). NOTHING here was tested
against a real build: no model wrote a server from this advice, and the shape of the model's own files under /assets/ in real builds is unknown.
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

from omni_prod import generated_images as G
from omni_prod.capabilities import CapabilityPlan
from omni_prod.preview_smoke import PreviewReadyExecutor
from tests import test_game_serve as S
from tests.test_contract_prompt_readers import PHOTO_SHA, PROD_SHA, contract, engine_for, worker_install
from tests.test_generated_images_in_page import CAFE, evidence_for, image_req, png
from tests.test_m495_capability_executor import MemoryStore

PAGE = ("<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Shop</title></head><body><h1>Football shop</h1><p>"
        + 'Boots, balls and kits for every pitch, shipped fast. ' * 8
        + "</p><img src='assets/148ai-stage-1.webp' alt='the pitch'><form><input name='q'><button>Search</button></form></body></html>")
EXTRA = {'assets/style.css': 'body { color: #123456; }\n', 'assets/app.js': 'console.log(1);\n',
         'assets/icon.svg': '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"></svg>\n'}
EXTRA_TYPES = {'style.css': 'text/css', 'app.js': ('text/javascript', 'application/javascript'), 'icon.svg': 'image/svg+xml'}


def generated_prompt_block() -> str:
    store = MemoryStore()
    ev = evidence_for(store, [('cap-media-image-generate', 'VERIFIED', [png(64, 48)])])
    return G.prompt_block(G.collect(plan=CapabilityPlan((image_req(),), ()), evidence=ev, store=store, prompt=CAFE))


def uploaded_prompt() -> str:
    out, _ = worker_install(engine_for('x'), contract().prompt.replace(PROD_SHA, PHOTO_SHA))
    return out


def map_in(text: str) -> dict:
    m = re.search(r"`ASSET_TYPES = (\{[^}]*\})`", text)
    assert m, 'the advice carries no ASSET_TYPES map'
    return ast.literal_eval(m.group(1))


def lookup_in(text: str) -> str:
    """The expression the advice tells the model to assign to `kind`, exactly as written."""
    m = re.search(r"`kind = ([^`]+)`", text)
    assert m, 'the advice carries no `kind = ...` lookup'
    return m.group(1)


def server_from_advice(text: str) -> str:
    """The server a model writes when it follows the advice to the letter: the map, the lookup expression and the file mode all come from the text."""
    mode = "'rb'" if 'binary mode' in text else "'r'"
    return SERVER % {'types': repr(map_in(text)), 'lookup': lookup_in(text), 'mode': mode, 'page': repr(PAGE)}


SERVER = '''import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ASSET_TYPES = %(types)s
PAGE = %(page)s


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/assets/'):
            name = os.path.basename(self.path)
            body = open(os.path.join('assets', name), %(mode)s).read()
            kind = %(lookup)s
            if isinstance(body, str):
                body = body.encode('latin-1', 'replace')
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

GUESS_SERVER = SERVER % {'types': '{}', 'lookup': "mimetypes.guess_type(name)[0] or 'application/octet-stream'", 'mode': "'rb'", 'page': repr(PAGE)}


def repo(app: str, extra: dict | None = None) -> dict:
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': [sys.executable, '-I', '-c', S._NO_SYSTEM_TYPES], 'port': S._free_port(),
                'health_path': '/', 'build': [], 'verify': [{'name': 't', 'argv': ['true'], 'acceptance_ids': ['A1']}]}
    return {'.omni/project.json': json.dumps(manifest), 'app.py': app, S.STAGE: S.WEBP, **(extra or {})}


def smoke(files):
    return PreviewReadyExecutor(S._Sandbox()).execute(repository=files, spec=None)


def served_types(app: str) -> dict:
    """Start the server in the no-system-types process and ask it for every file a site has under assets/: {name: Content-Type or the failure}."""
    port = S._free_port()
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'assets'))
        open(os.path.join(d, 'app.py'), 'w', encoding='utf-8').write(app)
        files = {'148ai-stage-1.webp': S.WEBP, 'photo.JPG': '\xff\xd8\xff\xe0' + 'x' * 16, **{k.split('/')[1]: v for k, v in EXTRA.items()}}
        for name, content in files.items():
            open(os.path.join(d, 'assets', name), 'wb').write(content.encode('latin-1'))
        proc = subprocess.Popen([sys.executable, '-I', '-c', S._NO_SYSTEM_TYPES], cwd=d, env=dict(os.environ, PORT=str(port)),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            out = {}
            for name in files:
                for _ in range(40):
                    try:
                        with urllib.request.urlopen(f'http://127.0.0.1:{port}/assets/{name}', timeout=3) as r:
                            out[name] = r.headers.get('Content-Type')
                        break
                    except OSError as e:
                        out[name] = f'no answer: {e}'
                        time.sleep(0.25)
            return out
        finally:
            proc.terminate()
            proc.wait(timeout=5)


class TheAdviceTheModelReceives(unittest.TestCase):
    def test_both_prompts_carry_the_same_advice_with_a_map_that_names_webp(self):
        for name, text in (('generated', generated_prompt_block()), ('uploaded', uploaded_prompt())):
            with self.subTest(prompt=name):
                self.assertIn(G.ASSET_SERVING, text)
                self.assertEqual(map_in(text), {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'})

    def test_the_lookup_is_the_map_first_then_guess_type_then_octet_stream(self):
        for text in (generated_prompt_block(), uploaded_prompt()):
            expr = lookup_in(text)
            self.assertIn('ASSET_TYPES.get(', expr)             # not a hard index: a KeyError answers nothing for css, js and svg
            self.assertNotIn('ASSET_TYPES[', expr)
            self.assertIn('.lower()', expr)                      # a .JPG is a .jpg
            self.assertLess(expr.index('ASSET_TYPES.get('), expr.index('mimetypes.guess_type('))   # the map wins for webp, jpg, jpeg, png
            self.assertTrue(expr.rstrip().endswith("or 'application/octet-stream'"))
            self.assertNotIn('extensions_map', text)             # the handler's own table is not a source of types for these files
            self.assertNotRegex(text, r'e\.g\. mimetypes\.guess_type')

    def test_the_advice_says_why_the_map_comes_first_and_asks_for_binary_mode(self):
        for text in (generated_prompt_block(), uploaded_prompt()):
            self.assertIn('binary mode', text)
            self.assertIn("Python 3.11's strict type table", text)       # the exact reason: the non-strict table has .webp, the default does not
            self.assertIn('has no .webp', text)

    def test_a_server_that_follows_the_advice_passes_the_real_smoke_without_system_types(self):
        report = smoke(repo(server_from_advice(generated_prompt_block())))
        self.assertTrue(report.passed, [f.message for f in report.failures])

    def test_a_server_that_follows_the_advice_serves_every_file_under_assets_with_its_type(self):
        got = served_types(server_from_advice(generated_prompt_block()))
        self.assertEqual(got['148ai-stage-1.webp'], 'image/webp')
        self.assertEqual(got['photo.JPG'], 'image/jpeg')
        for name, want in EXTRA_TYPES.items():
            self.assertIn(got[name], want if isinstance(want, tuple) else (want,), f'{name}: {got[name]}')

    def test_the_old_advice_was_a_real_fault_the_same_smoke_refuses_it(self):
        report = smoke(repo(GUESS_SERVER))
        self.assertFalse(report.passed)
        self.assertIn("answered Content-Type 'application/octet-stream', not image/webp", report.failures[0].message)


if __name__ == '__main__':
    unittest.main()
