"""The preview proxy keeps the platform's records of a GAME, also for a game built before its server did.

A game stored before omni_prod.game_serve refused them keeps its old app.py, so its preview still served the request text.
These tests go through the real proxy route (preview_router.make_handler) to the server such a game really has
(tests/fixtures/game_app_before_private_records.py: SERVER_APP as it was), and to a content site with its own /docs/ page,
which must stay reachable. The owner's download does not pass through this route.
"""
from __future__ import annotations

import http.client
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from test_game_serve import ART, KIT, KIT_SAMPLE                   # noqa: E402
from test_game_serve_private import OLD_ASSET_RECORDS, MARK, _repository  # noqa: E402

from omni_prod.game_serve import records_address               # noqa: E402
from omni_prod.preview_router import RouteTable, make_handler     # noqa: E402
from omni_prod.preview_runtime import preview_host_label          # noqa: E402

SUFFIX = 'preview.example.test'
HOST = 'oracle-worker-01'
OLD_APP = (Path(__file__).parent / 'fixtures' / 'game_app_before_private_records.py').read_text(encoding='utf-8')
SITE = {'app.py': OLD_APP, 'index.html': '<p>site</p>', 'docs/index.html': '<p>the site docs</p>', 'docs/guide.html': '<p>guide</p>',
        'rights/index.html': '<p>the rights page</p>', 'game.json': 'not a game'}


class _Proxied(unittest.TestCase):
    PID = ''

    @classmethod
    def files(cls) -> dict[str, str]:
        raise NotImplementedError

    @classmethod
    def setUpClass(cls):
        cls.repo = cls.files()
        cls.tmp = tempfile.TemporaryDirectory()
        for path, content in cls.repo.items():
            full = Path(cls.tmp.name, path)
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(content, encoding='utf-8')
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        sock.close()
        cls.app = subprocess.Popen([sys.executable, 'app.py'], cwd=cls.tmp.name, env={**os.environ, 'PORT': str(port)},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        routes = RouteTable(lambda pid: (HOST, port) if pid == cls.PID else None, HOST)
        cls.router = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(routes, SUFFIX))
        threading.Thread(target=cls.router.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.router.shutdown()
        cls.router.server_close()
        cls.app.terminate()
        cls.app.wait(timeout=10)
        cls.tmp.cleanup()

    def get(self, path: str, method: str = 'GET'):
        c = http.client.HTTPConnection('127.0.0.1', self.router.server_address[1], timeout=20)
        try:
            c.request(method, path, headers={'Host': f'{preview_host_label(self.PID)}.{SUFFIX}'})
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()


class AFreeGameBuiltBeforeTheRepair(_Proxied):
    PID = 'prv_' + 'a' * 16

    @classmethod
    def files(cls):
        return {**_repository(), 'app.py': OLD_APP}

    def test_its_records_answer_404_through_the_proxy(self):
        records = [p for p in self.repo if p.startswith(('docs/', 'rights/', '.148ai/', '.omni/'))] + list(OLD_ASSET_RECORDS)
        for path in records:
            with self.subTest(path=path):
                status, body = self.get('/' + path)
                self.assertEqual(status, 404)
                self.assertNotIn(MARK.encode(), body)
                self.assertEqual(self.get('/' + path, 'HEAD')[0], 404)

    def test_no_spelling_of_the_address_reaches_a_record(self):
        for path in ('/docs%2Fcreative%2F148ai-asset-manifest.json', '/%64ocs/creative/148ai-asset-manifest.json',
                     '/assets/../docs/creative/148ai-asset-manifest.json', '/assets/%2E%2E/rights/rights-manifest.json',
                     '//docs/creative/148ai-asset-manifest.json', '/./rights/rights-manifest.json?x=1', '/%2e148ai/provenance.json'):
            with self.subTest(path=path):
                status, body = self.get(path)
                self.assertNotIn(MARK.encode(), body)
                self.assertEqual(status, 404)

    def test_no_folder_lists_its_files(self):
        for path in ('/assets/', '/docs/', '/docs/creative/', '/public/', '/.omni/', '/assets/./'):
            with self.subTest(path=path):
                status, body = self.get(path)
                self.assertEqual(status, 404)
                self.assertNotIn(b'manifest', body)

    def test_the_proxy_rule_names_what_the_new_server_refuses(self):
        for path in [p for p in self.repo if p.startswith(('docs/', 'rights/', '.148ai/', '.omni/'))] + list(OLD_ASSET_RECORDS):
            with self.subTest(path=path):
                self.assertTrue(records_address('/' + path))
        for path in ('/', '/index.html', '/game.js', '/app.py', '/public/148ai-badge.svg', '/assets/148ai-photo-1.svg'):
            with self.subTest(path=path):
                self.assertFalse(records_address(path))

    def test_the_game_itself_still_passes(self):
        for path in ('/', '/index.html', '/game.js', '/public/148ai-badge.svg', '/assets/148ai-photo-1.svg'):
            with self.subTest(path=path):
                self.assertEqual(self.get(path)[0], 200)


class AKitGameBuiltBeforeTheRepair(_Proxied):
    PID = 'prv_' + 'b' * 16

    @classmethod
    def files(cls):
        report = ART.ArtReport()
        return {**KIT._files(KIT_SAMPLE, {}, report), 'app.py': OLD_APP,
                'rights/rights-manifest.json': '{"request": "%s"}' % MARK}

    def test_its_records_answer_404_and_the_game_passes(self):
        for path in ('/rights/rights-manifest.json', '/.omni/project.json'):
            with self.subTest(path=path):
                self.assertEqual(self.get(path)[0], 404)
        self.assertEqual(self.get('/index.html')[0], 200)


class ASiteWithItsOwnDocsPage(_Proxied):
    PID = 'prv_' + 'c' * 16

    @classmethod
    def files(cls):
        return dict(SITE)

    def test_the_pages_of_a_site_are_not_touched(self):
        for path, text in (('/docs/', b'the site docs'), ('/docs/guide.html', b'guide'), ('/rights/', b'the rights page')):
            with self.subTest(path=path):
                status, body = self.get(path)
                self.assertEqual(status, 200)
                self.assertIn(text, body)


if __name__ == '__main__':
    unittest.main()
