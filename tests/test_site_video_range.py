"""The published site answers a byte range (the live hero video, WAREHOUSE 137/153): an iPhone plays a video only if the server answers `Range: bytes=0-1`
with a 206 and a Content-Range. These tests go through the product's own sites app (omni_prod/sites_app.py, the real FastAPI application and the real
serve()), with a real release manifest and an object store of bytes; no network."""
from __future__ import annotations

import hashlib
import http.client
import json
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

from fastapi.testclient import TestClient

from omni_prod import sites_app
from omni_prod import preview_router as PR, repository_assets as RA
from omni_prod.site_content import render as R
from omni_prod.site_publish import serve as SV
from omni_prod.site_publish.store import Release, Site

VIDEO = bytes(range(256)) * 40                    # 10,240 bytes: a file with no repeated 100-byte window
HOST = {'host': 'shop.sites.example.net'}


class Bucket:
    def __init__(self):
        self.objects = {}

    def get_bytes(self, key, **_):
        return self.objects[key]


def published():
    bucket = Bucket()
    sha = hashlib.sha256(VIDEO).hexdigest()
    bucket.objects[f'sites/files/{sha}'] = VIDEO
    manifest = json.dumps({'files': [{'path': '/assets/148ai-video-1.mp4', 'sha256': sha, 'content_type': 'video/mp4'}]}).encode()
    bucket.objects['sites/manifest/rel_x'] = manifest
    site = Site(id='site_x', project_id='p', owner_project_id='prj_x', account_id='a', name='shop', state='published', live_release_id='rel_x', tier='content')
    release = Release(id='rel_x', site_id='site_x', version_id='v', repository_sha256='r', manifest_key='sites/manifest/rel_x',
                      manifest_sha256=hashlib.sha256(manifest).hexdigest(), gates=[], status='LIVE', reason=None, requested_by='u',
                      idempotency_key='k', went_live_at=None, retired_at=None, live_check=None)

    class Store:
        def site_for_serving(self, name):
            return (site, False) if name == 'shop' else (None, False)

        def release(self, _id):
            return release
    return Store(), bucket


class TheSiteAnswersAByteRange(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        sites_app._state.clear()
        store, bucket = published()
        sites_app._state.update(store=store, objects=bucket, domain='sites.example.net')
        self.client = TestClient(sites_app.app, raise_server_exceptions=True)
        self.url = '/assets/148ai-video-1.mp4'

    def tearDown(self):
        sites_app._state.clear()
        os.environ.clear()
        os.environ.update(self.saved)

    def get(self, rng=None, method='GET'):
        headers = dict(HOST) if rng is None else {**HOST, 'Range': rng}
        return self.client.request(method, self.url, headers=headers)

    def test_without_a_range_the_whole_file_is_sent_and_ranges_are_offered(self):
        r = self.get()
        self.assertEqual((r.status_code, r.content, r.headers['accept-ranges']), (200, VIDEO, 'bytes'))

    def test_the_first_bytes_are_a_206_with_a_content_range(self):
        r = self.get('bytes=0-1')
        self.assertEqual((r.status_code, r.content, r.headers['content-range'], r.headers['content-length']), (206, VIDEO[:2], f'bytes 0-1/{len(VIDEO)}', '2'))
        self.assertEqual(r.headers['content-type'], 'video/mp4')

    def test_an_open_range_and_a_suffix_range(self):
        r = self.get('bytes=10000-')
        self.assertEqual((r.status_code, r.content, r.headers['content-range']), (206, VIDEO[10000:], f'bytes 10000-{len(VIDEO) - 1}/{len(VIDEO)}'))
        r = self.get('bytes=-100')
        self.assertEqual((r.status_code, r.content), (206, VIDEO[-100:]))
        r = self.get('bytes=5-999999999')                               # an end past the file is the end of the file
        self.assertEqual((r.status_code, r.content), (206, VIDEO[5:]))

    def test_a_range_outside_the_file_is_a_416_and_a_range_that_is_not_one_is_the_whole_file(self):
        for bad in (f'bytes={len(VIDEO)}-', 'bytes=9-3', 'bytes=-0'):
            r = self.get(bad)
            self.assertEqual((r.status_code, r.headers['content-range']), (416, f'bytes */{len(VIDEO)}'), bad)
        for odd in ('bytes=0-1,5-9', 'items=0-1', 'bytes=-', 'bytes=a-b', 'bytes=1-2-3'):
            r = self.get(odd)
            self.assertEqual((r.status_code, r.content), (200, VIDEO), odd)

    def test_a_head_request_for_a_range_has_the_headers_and_no_body(self):
        r = self.get('bytes=0-99', method='HEAD')
        self.assertEqual((r.status_code, r.content, r.headers['content-range']), (206, b'', f'bytes 0-99/{len(VIDEO)}'))

    def test_the_range_reader_alone(self):
        self.assertIsNone(SV._byte_range(None, 10))
        self.assertEqual(SV._byte_range('bytes=2-4', 10), (2, 4))
        self.assertEqual(SV._byte_range('bytes=-3', 10), (7, 9))
        self.assertEqual(SV._byte_range('bytes=-30', 10), (0, 9))
        self.assertEqual(SV._byte_range('bytes=10-', 10), 'unsatisfiable')


OK = (Path(__file__).resolve().parent / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class TheGeneratedSiteServerAndThePreviewRouter(unittest.TestCase):
    """The preview the owner opens on an iPhone: the site's OWN generated app.py (a real process, written by render.APP_PY) behind the preview router (the real
    handler of omni_prod/preview_router.py, over a real socket). Range goes through both, and 206 with Content-Range comes back."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        RA.materialize(Path(cls.tmp.name), {'app.py': R.APP_PY, 'public/index.html': '<!doctype html><title>x</title>',
                                            'assets/148ai-video-1.mp4': RA.envelope(OK, 'video/mp4')})
        cls.app_port, cls.router_port = free_port(), free_port()
        cls.proc = subprocess.Popen([sys.executable, str(Path(cls.tmp.name) / 'app.py')], env={**os.environ, 'PORT': str(cls.app_port)},
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', cls.app_port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        cls.suffix = 'preview.example.net'
        routes = PR.RouteTable(lambda pid: ('host-1', cls.app_port), 'host-1')
        cls.router = ThreadingHTTPServer(('127.0.0.1', cls.router_port), PR.make_handler(routes, cls.suffix))
        threading.Thread(target=cls.router.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.router.shutdown()
        cls.proc.terminate()
        cls.proc.wait(10)
        cls.tmp.cleanup()

    def ask(self, port, rng=None, method='GET', host=None):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        headers = {'Host': host} if host else {}
        if rng:
            headers['Range'] = rng
        conn.request(method, '/assets/148ai-video-1.mp4', headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data

    def both(self):
        """The site's own server, and the same file through the preview router."""
        yield 'server', self.app_port, None
        yield 'router', self.router_port, f'prv-0123abcd.{self.suffix}'

    def test_the_server_and_the_router_answer_a_range_with_a_206(self):
        for name, port, host in self.both():
            status, h, data = self.ask(port, 'bytes=0-1', host=host)
            self.assertEqual((status, data, h['content-range'], h['content-length']), (206, OK[:2], f'bytes 0-1/{len(OK)}', '2'), name)
            self.assertEqual(h['content-type'], 'video/mp4', name)
            status, h, data = self.ask(port, f'bytes={len(OK) - 10}-', host=host)
            self.assertEqual((status, data), (206, OK[-10:]), name)
            status, h, data = self.ask(port, 'bytes=-5', host=host)
            self.assertEqual((status, data), (206, OK[-5:]), name)

    def test_without_a_range_the_whole_file_and_a_range_outside_is_a_416(self):
        for name, port, host in self.both():
            status, h, data = self.ask(port, host=host)
            self.assertEqual((status, data, h['accept-ranges']), (200, OK, 'bytes'), name)
            status, h, _ = self.ask(port, f'bytes={len(OK)}-', host=host)
            self.assertEqual((status, h['content-range']), (416, f'bytes */{len(OK)}'), name)
            status, _, data = self.ask(port, 'bytes=0-1,5-9', host=host)
            self.assertEqual((status, data), (200, OK), name)

    def test_a_head_request_has_the_headers_and_no_body(self):
        for name, port, host in self.both():
            status, h, data = self.ask(port, 'bytes=0-9', method='HEAD', host=host)
            self.assertEqual((status, data, h['content-range']), (206, b'', f'bytes 0-9/{len(OK)}'), name)


if __name__ == '__main__':
    unittest.main()
