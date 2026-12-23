"""The project's ZIP leaves the server in pieces: Vercel refuses a response of more than 4.5 MB that is sent whole (vercel.com/docs/functions/limitations), and a project with many pictures is larger.
The requests go through app.app, the entry point Vercel runs, with all of its middleware; the client is an ASGI double that keeps every message it is sent. Not tested here: Vercel itself.
Mutations: tests/negative_controls/project_zip_in_pieces.json."""
from __future__ import annotations

import asyncio
import io
import os
import unittest
import uuid
import zipfile
from unittest import mock

from fastapi.testclient import TestClient
from starlette.responses import StreamingResponse

from app import app
from live_core import runtime_bridge
from omni_prod import investor_app as I
from omni_prod.repository_assets import envelope

VERCEL_WHOLE_RESPONSE = 4_500_000


def picture(size: int) -> bytes:
    """A real picture of about `size` bytes: noise does not compress."""
    from PIL import Image
    side, out = int((size / 3) ** 0.5), io.BytesIO()
    Image.frombytes('RGB', (side, side), os.urandom(side * side * 3)).save(out, format='PNG', compress_level=1)
    return out.getvalue()


def ask(headers: dict, path: str) -> list[dict]:
    """GET `path` as a client that stays connected; every message the application sends, in order."""
    sent, asked = [], []

    async def receive():
        if not asked:
            asked.append(True)
            return {'type': 'http.request', 'body': b'', 'more_body': False}
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)
    scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'}, 'http_version': '1.1', 'method': 'GET', 'scheme': 'https', 'path': path, 'raw_path': path.encode(),
             'query_string': b'', 'root_path': '', 'headers': [(b'host', b'localhost')] + [(k.lower().encode(), v.encode()) for k, v in headers.items()],
             'client': ('127.0.0.1', 1), 'server': ('localhost', 443)}
    asyncio.run(asyncio.wait_for(app(scope, receive, send), 60))
    return sent


class TheDownload(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.owner = self.account()
        self.project = self.client.post('/api/v28/projects', headers=self.owner, json={'title': 'Many pictures'}).json()['id']
        self.path = f'/api/v28/projects/{self.project}/export'

    def account(self) -> dict:
        body = {'email': f'zip-{uuid.uuid4().hex[:12]}@example.com', 'password': 'StrongPass123!'}
        return {'Authorization': 'Bearer ' + self.client.post('/api/v28/auth/register', json=body).json()['token']}

    def commit(self, pictures: dict) -> None:
        _, key = I._v28._key(token=self.owner['Authorization'][7:], project_id=self.project)
        I._v28.engine.workspace.commit(project_id=key, repository={'index.html': '<h1>hi</h1>'} | {p: envelope(d, 'image/png') for p, d in pictures.items()}, message='v1')

    def test_a_zip_over_vercels_limit_is_sent_in_pieces_and_is_the_same_file(self):
        pictures = {f'assets/p{i}.png': picture(350_000) for i in range(15)}
        self.commit(pictures)
        made, export = [], I._v28.export
        with mock.patch.object(I._v28, 'export', side_effect=lambda **k: made.append(export(**k)) or made[-1]):          # the ZIP of this very request: each one is stamped with its own time
            start, *bodies = ask(self.owner, self.path)
        whole, = made
        self.assertGreater(len(whole), VERCEL_WHOLE_RESPONSE)
        headers = dict(start['headers'])
        self.assertEqual((start['status'], headers[b'content-type'], headers[b'content-disposition']),
                         (200, b'application/zip', f'attachment; filename="{self.project}-148ai.zip"'.encode()))
        self.assertNotIn(b'content-length', headers)
        pieces = [m['body'] for m in bodies if m.get('body')]
        self.assertEqual((max(map(len, pieces)), len(pieces)), (I.EXPORT_PIECE_BYTES, -(-len(whole) // I.EXPORT_PIECE_BYTES)))
        self.assertTrue(b''.join(pieces) == whole, 'the pieces are not the same file')
        with zipfile.ZipFile(io.BytesIO(b''.join(pieces))) as z:
            self.assertEqual({n: z.read(n) for n in z.namelist() if n.startswith('assets/')}, pictures)

    def test_who_may_download_did_not_change(self):
        self.commit({})
        self.assertEqual([ask(who, self.path)[0]['status'] for who in (self.owner, {}, self.account())], [200, 401, 403])


class TheCallerInsideTheProcess(unittest.TestCase):
    """live_core asks for the same ZIP without a network (runtime_bridge). It said "the client left" right after the request, which stops an answer in pieces."""

    def test_an_answer_in_pieces_arrives_whole(self):
        async def slow():
            for piece in (b'one ', b'two ', b'three'):
                await asyncio.sleep(0.02)
                yield piece
        with mock.patch.object(runtime_bridge, '_loaded_app', StreamingResponse(slow())):
            self.assertEqual(runtime_bridge.runtime_request('GET', '/x').content, b'one two three')

    def test_the_live_builder_gets_its_zip(self):
        with mock.patch.object(runtime_bridge, '_loaded_app', app):          # as in the server, where this application is the one already loaded
            data = runtime_bridge.generate_export('Build an original booking app', 'Bookings', ['US'])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertIn('.148ai/provenance.json', z.namelist())


if __name__ == '__main__':
    unittest.main()
