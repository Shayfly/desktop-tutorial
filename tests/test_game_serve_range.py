"""A phone plays a video only through byte ranges (iOS Safari asks `Range: bytes=0-1` first and plays nothing without a 206): the REAL app.py the platform writes
(omni_prod.game_serve.SERVER_APP) answers 206 / 416, and the REAL preview router carries the Range header in and the 206 out. A request with no Range is answered as before."""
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

from omni_prod import game_serve
from omni_prod.preview_router import RouteTable, make_handler
from omni_prod.preview_runtime import preview_host_label

DATA = bytes(range(256)) * 40            # 10,240 bytes, every offset distinguishable by value
PID = 'prv_0123456789abcdef0123456789abcdef'
SUFFIX = '151-145-89-132.sslip.io'


def _port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class RangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        with open(os.path.join(cls.dir.name, 'app.py'), 'w') as f:
            f.write(game_serve.SERVER_APP)
        with open(os.path.join(cls.dir.name, 'loop.mp4'), 'wb') as f:
            f.write(DATA)
        with open(os.path.join(cls.dir.name, 'index.html'), 'w') as f:
            f.write('<p>hi</p>')
        cls.port = _port()
        cls.proc = subprocess.Popen([sys.executable, 'app.py'], cwd=cls.dir.name, env={**os.environ, 'PORT': str(cls.port)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', cls.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        routes = RouteTable(lambda pid: ('oracle-worker-01', cls.port) if pid == PID else None, 'oracle-worker-01')
        cls.router = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(routes, SUFFIX))
        threading.Thread(target=cls.router.serve_forever, daemon=True).start()
        cls.host = f'{preview_host_label(PID)}.{SUFFIX}'

    @classmethod
    def tearDownClass(cls):
        cls.router.shutdown()
        cls.proc.terminate()
        cls.proc.wait(5)
        cls.dir.cleanup()

    def get(self, headers=None, via_router=False):
        c = http.client.HTTPConnection('127.0.0.1', self.router.server_address[1] if via_router else self.port, timeout=5)
        c.request('GET', '/loop.mp4', headers={**({'Host': self.host} if via_router else {}), **(headers or {})})
        r = c.getresponse()
        out = (r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read())
        c.close()
        return out

    def test_a_request_without_a_range_is_answered_as_before(self):
        status, h, body = self.get()
        self.assertEqual((status, body), (200, DATA))
        self.assertNotIn('content-range', h)
        self.assertEqual(h['content-type'], 'video/mp4')

    def test_a_byte_range_is_a_206_with_its_content_range(self):
        for rng, (a, b) in (('bytes=0-1', (0, 1)), ('bytes=100-199', (100, 199)), ('bytes=10000-', (10000, 10239)), ('bytes=-40', (10200, 10239)), ('bytes=10200-99999', (10200, 10239))):
            status, h, body = self.get({'Range': rng})
            self.assertEqual(status, 206, rng)
            self.assertEqual(h['content-range'], f'bytes {a}-{b}/10240', rng)
            self.assertEqual((h['accept-ranges'], h['content-length'], h['content-type']), ('bytes', str(b - a + 1), 'video/mp4'))
            self.assertEqual(body, DATA[a:b + 1], rng)

    def test_a_range_outside_the_file_is_a_416_with_the_size(self):
        for rng in ('bytes=10240-', 'bytes=20000-30000', 'bytes=-0', 'bytes=50-10', 'bytes=' + '9' * 5000 + '-'):          # a number of 5,000 digits is past the end, not a dropped connection
            status, h, body = self.get({'Range': rng})
            self.assertEqual((status, h['content-range'], body), (416, 'bytes */10240', b''), rng)

    def test_a_range_number_of_thousands_of_digits_does_not_drop_the_connection(self):
        status, h, body = self.get({'Range': 'bytes=0-' + '9' * 5000})
        self.assertEqual((status, h['content-range'], body), (206, 'bytes 0-10239/10240', DATA))
        status, h, body = self.get({'Range': 'bytes=-' + '9' * 5000})
        self.assertEqual((status, body), (206, DATA))

    def test_a_range_that_is_not_one_single_bytes_range_is_ignored_as_before(self):
        for rng in ('bytes=0-1,5-6', 'items=0-1', 'bytes=abc', 'bytes=-'):
            status, _h, body = self.get({'Range': rng})
            self.assertEqual((status, body), (200, DATA), rng)

    def test_the_router_carries_the_range_in_and_the_206_out(self):
        status, h, body = self.get({'Range': 'bytes=100-199'}, via_router=True)
        self.assertEqual((status, h['content-range'], h['content-length'], body), (206, 'bytes 100-199/10240', '100', DATA[100:200]))
        status, h, body = self.get({'Range': 'bytes=99999-'}, via_router=True)
        self.assertEqual((status, h['content-range']), (416, 'bytes */10240'))
        self.assertEqual(self.get(via_router=True)[0::2], (200, DATA))

    def test_a_range_sends_exactly_its_bytes_and_not_one_more(self):
        # read to the end of the connection: a byte past Content-Length would corrupt the next request on a kept-alive connection
        s = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        s.sendall(b'GET /loop.mp4 HTTP/1.1\r\nHost: x\r\nRange: bytes=100-199\r\nConnection: close\r\n\r\n')
        raw = b''
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            raw += chunk
        s.close()
        head, _, body = raw.partition(b'\r\n\r\n')
        self.assertIn(b'206', head.split(b'\r\n')[0])
        self.assertEqual(body, DATA[100:200])

    def test_the_page_itself_is_still_served(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('GET', '/')
        r = c.getresponse()
        self.assertEqual((r.status, r.read()), (200, b'<p>hi</p>'))


if __name__ == '__main__':
    unittest.main()
