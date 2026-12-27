"""The local stand-in for the sandbox (tests/test_site_content_engine.py local_urlopen) gives every run a port of its own: the real preview
smoke script starts a real app while port 8000 is taken, and two runs side by side both pass. No browser is needed."""
import json
import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

from omni_prod.preview_smoke import _SMOKE
from omni_prod.sandbox_script import staged_script
from tests.test_site_content_engine import local_urlopen

APP = """import os
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><html><body><h1>the app of this test</h1>" + b"<p>A page with enough text to be a page.</p>" * 20 + b"</body></html>"
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("0.0.0.0", int(os.environ["PORT"])), H).serve_forever()
"""
MANIFEST = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'}


def smoke(manifest=MANIFEST, name='the app of this test'):
    repository, argv = staged_script({'app.py': APP.replace('the app of this test', name), '.omni/project.json': json.dumps(manifest)}, 'preview_smoke', _SMOKE)
    request = SimpleNamespace(data=json.dumps({'repository': repository, 'argv': list(argv)}).encode())
    with local_urlopen(request) as response:
        return json.loads(response.read())


class EveryRunHasItsOwnPort(unittest.TestCase):
    def test_an_app_starts_while_port_8000_is_taken(self):
        with closing(socket.socket()) as holder:
            holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                holder.bind(('0.0.0.0', 8000))
                holder.listen()
            except OSError:
                pass                                     # another program holds it: taken all the same
            result = smoke()
        self.assertEqual(result['returncode'], 0, result)

    def test_runs_side_by_side_do_not_meet(self):
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(lambda n: smoke(name=f'the app of run {n}'), range(3)))
        self.assertEqual([r['returncode'] for r in results], [0, 0, 0], results)
        for n, result in enumerate(results):         # a run whose port is taken is answered by its neighbour's app, and passes
            self.assertIn(f'the app of run {n}', result['stdout'])

    def test_a_missing_or_impossible_port_is_left_alone(self):
        self.assertNotEqual(smoke({k: v for k, v in MANIFEST.items() if k != 'port'})['returncode'], 0)
        for port in (70000, 'abc', None):
            with self.subTest(port):
                self.assertNotEqual(smoke(dict(MANIFEST, port=port))['returncode'], 0)     # the script's own refusal


if __name__ == '__main__':
    unittest.main()
