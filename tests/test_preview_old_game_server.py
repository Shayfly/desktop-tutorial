"""The preview of a game built before its server kept the platform's records gets the current server, in the preview's
temporary folder only.

These tests go through the real start code (DockerPreviewProvider.start); only the docker command itself is stood in
for, and the app.py that start() wrote into the work directory is then run for real.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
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
from test_game_serve_private import OLD_ASSET_RECORDS, MARK, _repository  # noqa: E402

from omni_prod import game_serve                                 # noqa: E402
from omni_prod.preview_runtime import DockerPreviewProvider      # noqa: E402
from omni_prod.repository_assets import envelope, materialize    # noqa: E402

FIXTURES = Path(__file__).parent / 'fixtures'
OLD_APP = (FIXTURES / 'game_app_before_private_records.py').read_text(encoding='utf-8')
CLIP = (FIXTURES / 'hero_video' / 'ok.mp4').read_bytes()
PIXEL = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000' + '1f15c489' +
                      '0000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082')


def _old_game(app: str = OLD_APP) -> dict[str, str]:
    repo = _repository()
    repo['app.py'] = app
    repo['assets/148ai-hero.png'] = envelope(PIXEL, 'image/png')
    repo['assets/148ai-clip.mp4'] = envelope(CLIP, 'video/mp4')
    return repo


def _docker(argv, **_kw):
    out = '0.0.0.0:41234\n' if argv[:2] == ['docker', 'port'] else 'c0ffee\n'
    return subprocess.CompletedProcess(argv, 0, stdout=out, stderr='')


class _Preview:
    """start() a repository, run the app.py of its work directory, fetch from it."""

    def __init__(self, repository):
        self.provider = DockerPreviewProvider(workspace=None, runner=_docker, data_root='')
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            self.started = self.provider.start(preview_id='prv_' + 'a' * 16, project_id='p1', version_id='v1',
                                               repository=repository, persistent=False)
        self.log = log.getvalue()
        self.work = Path(self.started.workdir)

    def __enter__(self):
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        self.port = sock.getsockname()[1]
        sock.close()
        self.app = subprocess.Popen([sys.executable, 'app.py'], cwd=self.work, env={**os.environ, 'PORT': str(self.port)},
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', self.port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        return self

    def __exit__(self, *exc):
        self.app.terminate()
        self.app.wait(timeout=10)
        self.provider.remove_workdir(str(self.work))

    def get(self, path, headers=None):
        request = urllib.request.Request(f'http://127.0.0.1:{self.port}/{path}', headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()


class AnOldGameStartsWithTheCurrentServer(unittest.TestCase):
    def test_records_are_refused_and_the_game_is_served(self):
        repo = _old_game()
        before = dict(repo)
        with _Preview(repo) as p:
            for path in [x for x in repo if x.startswith(('docs/', 'rights/', '.148ai/', '.omni/'))] + list(OLD_ASSET_RECORDS):
                with self.subTest(path=path):
                    status, body = p.get(path)
                    self.assertEqual(status, 404)
                    self.assertNotIn(MARK.encode(), body)
            self.assertEqual(p.get('')[0], 200)
            self.assertEqual(p.get('game.js')[0], 200)
            self.assertEqual(p.get('assets/148ai-hero.png'), (200, PIXEL))
            self.assertEqual(p.get('assets/148ai-clip.mp4', {'Range': 'bytes=0-99'}), (206, CLIP[:100]))
            self.assertIn('current game server', p.log)
        self.assertEqual(repo, before)                      # the stored version's files, and so the download, are as they were

    def test_nothing_else_in_the_folder_changes(self):
        repo = _old_game()

        def files(root):
            return {str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest()
                    for f in Path(root).rglob('*') if f.is_file()}
        with tempfile.TemporaryDirectory() as stored:
            materialize(Path(stored), repo)                 # what start() would have written from the stored version
            started = _Preview(repo)
            try:
                a, b = files(stored), files(started.work)
            finally:
                started.provider.remove_workdir(str(started.work))
        self.assertEqual(sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k)), ['app.py'])

    def test_every_server_text_the_platform_wrote_is_replaced(self):
        for digest in game_serve.PLATFORM_SERVERS:
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
        self.assertIn(hashlib.sha256(OLD_APP.encode()).hexdigest(), game_serve.PLATFORM_SERVERS)
        # a change of SERVER_APP must record the new text, or games built with it are never brought forward again
        self.assertIn(hashlib.sha256(game_serve.SERVER_APP.encode()).hexdigest(), game_serve.PLATFORM_SERVERS)
        self.assertEqual(len(game_serve.PLATFORM_SERVERS), 4)


class LeftAlone(unittest.TestCase):
    def test_a_server_changed_by_hand_stays_and_one_line_says_so(self):
        with _Preview(_old_game(OLD_APP + '# hand\n')) as p:
            self.assertEqual((p.work / 'app.py').read_text(encoding='utf-8'), OLD_APP + '# hand\n')
            self.assertEqual(len([x for x in p.log.splitlines() if 'left as it is' in x]), 1, p.log)

    def test_a_site_keeps_its_server_even_one_with_the_same_text(self):
        site = {'app.py': OLD_APP, 'index.html': '<p>site</p>', 'docs/index.html': '<p>docs</p>',
                '.omni/project.json': _old_game()['.omni/project.json']}
        with _Preview(site) as p:
            self.assertEqual((p.work / 'app.py').read_text(encoding='utf-8'), OLD_APP)
            self.assertEqual(p.get('docs/')[0], 200)
            self.assertEqual(p.log, '')

    def test_a_new_game_is_not_touched_and_nothing_is_said(self):
        with _Preview(_old_game(game_serve.SERVER_APP)) as p:
            self.assertEqual(p.log, '')


if __name__ == '__main__':
    unittest.main()
