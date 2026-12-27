"""A game's own server must not hand out the platform's records.

The server a platform-written game ships with (omni_prod.game_serve.SERVER_APP) serves the folder the whole version lives
in, so anyone holding the game's address could read the asset manifests (the request text, model costs), the rights
manifest, the brand records and the build notes. These tests run the REAL server on a repository the REAL free-game builder
and the REAL platform record writers made (CLAUDE.md seam rule). The downloaded zip is the owner's and keeps everything.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from test_game_free import _Gateway, answer                      # noqa: E402

from omni_prod.branding import BrandingEngine                    # noqa: E402
from omni_prod.game_free import builder as FREE                  # noqa: E402
from omni_prod.media_pipeline import CreativeDirector            # noqa: E402
from omni_prod.rights_ip import RightsEngine                     # noqa: E402

MARK = 'SECRETPROMPTMARK'
OLD_ASSET_RECORDS = ('assets/148ai-asset-manifest.json', 'assets/omni-asset-manifest.json', 'assets/README.md')


def _repository() -> dict[str, str]:
    prompt = 'a football game ' + MARK
    state = FREE.FreeState(build_id='b1')
    state.request = prompt
    repo = {f.path: f.content for f in FREE.FreeGenerator(_Gateway(answer()), state).generate(None)}
    director = CreativeDirector()
    repo.update(director.repository_files(director.plan(prompt), capability_evidence={}))
    rights = RightsEngine()
    repo.update(rights.repository_files(rights.assess(prompt, target_markets=('IL',)), original_prompt=prompt))
    repo = BrandingEngine().decorate_repository(repo, plan='free', project_id='p1')
    # a game stored before the records left assets/ still has them there
    repo.update({path: '{"request": "%s"}' % MARK for path in OLD_ASSET_RECORDS})
    repo['assets/148ai-photo-1.svg'] = '<svg xmlns="http://www.w3.org/2000/svg"/>'
    return repo


class TheServerKeepsTheRecords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = _repository()
        cls.tmp = tempfile.TemporaryDirectory()
        for path, content in cls.repo.items():
            full = Path(cls.tmp.name, path)
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(content, encoding='utf-8')
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        cls.port = sock.getsockname()[1]
        sock.close()
        cls.server = subprocess.Popen([sys.executable, 'app.py'], cwd=cls.tmp.name, env={**os.environ, 'PORT': str(cls.port)},
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', cls.port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(timeout=10)
        cls.tmp.cleanup()

    def fetch(self, path: str, method: str = 'GET', headers: dict | None = None):
        request = urllib.request.Request(f'http://127.0.0.1:{self.port}/{path}', method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def records(self):
        found = [p for p in self.repo if p.startswith(('docs/', 'rights/', '.148ai/', '.omni/'))]
        return sorted(found + list(OLD_ASSET_RECORDS))

    def test_the_fixture_really_holds_records_with_the_request_text(self):
        with_text = [p for p in self.records() if MARK in self.repo[p]]
        self.assertIn('docs/creative/148ai-asset-manifest.json', with_text)
        self.assertIn('rights/rights-manifest.json', with_text)

    def test_every_record_answers_404_to_get_head_and_range(self):
        for path in self.records():
            with self.subTest(path=path):
                self.assertEqual(self.fetch(path)[0], 404)
                self.assertEqual(self.fetch(path, 'HEAD')[0], 404)
                self.assertEqual(self.fetch(path, headers={'Range': 'bytes=0-9'})[0], 404)

    def test_no_spelling_of_the_address_reaches_a_record(self):
        for path in ('docs/creative/148ai-asset-manifest.json?x=1', 'docs%2Fcreative%2F148ai-asset-manifest.json',
                     '%64ocs/creative/148ai-asset-manifest.json', './docs/creative/148ai-asset-manifest.json',
                     'assets/../docs/creative/148ai-asset-manifest.json', '/docs/creative/148ai-asset-manifest.json',
                     'assets/%2E%2E/rights/rights-manifest.json', '%2e148ai/provenance.json', 'assets//omni-asset-manifest.json'):
            with self.subTest(path=path):
                status, body = self.fetch(path)
                self.assertEqual(status, 404)
                self.assertNotIn(MARK.encode(), body)

    def test_no_folder_lists_its_files(self):
        for path in ('assets/', 'public/', 'docs/', 'docs/creative/', 'rights/', '.148ai/', '.omni/'):
            with self.subTest(path=path):
                status, body = self.fetch(path)
                self.assertEqual(status, 404)
                self.assertNotIn(b'manifest', body)

    def test_the_game_itself_is_still_served(self):
        for path in ('', 'index.html', 'game.js', 'public/148ai-badge.svg', 'assets/148ai-photo-1.svg'):
            with self.subTest(path=path):
                self.assertEqual(self.fetch(path)[0], 200)
        self.assertEqual(self.fetch('index.html', headers={'Range': 'bytes=0-9'})[0], 206)


if __name__ == '__main__':
    unittest.main()
