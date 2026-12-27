"""A request body the preview router did not read must never be run as the next request.

The router speaks HTTP/1.1 with kept-alive connections. When it answered without reading a request's body (404, 401, 413,
the link-token redirect), the bytes of that body stayed on the connection and were parsed as a new request, which could
reach a preview. These tests send real bytes on one socket to the real router and record what the app receives.
"""
from __future__ import annotations

import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from omni_prod.preview_access import QUERY_PARAM
from omni_prod.preview_inspector import INSPECTOR_PATH, make_inspecting_handler
from omni_prod.preview_router import RouteTable, make_handler
from omni_prod.preview_runtime import preview_host_label

SUFFIX = 'preview.example.test'
PID, GONE = 'prv_' + 'a' * 16, 'prv_' + 'f' * 16


class _App(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    seen: list = []

    def log_message(self, *a):
        pass

    def _any(self):
        self.rfile.read(int(self.headers.get('Content-Length') or 0))
        type(self).seen.append((self.command, self.path))
        self.send_response(200)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'ok')

    do_GET = do_POST = _any


class _Access:
    def allows(self, pid, token):
        return token == 'good'

    def record_denied(self, pid):
        pass


def _serve(handler):
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class _Base(unittest.TestCase):
    ACCESS = None

    @classmethod
    def handler(cls, routes):
        return make_handler(routes, SUFFIX, access=cls.ACCESS)

    @classmethod
    def setUpClass(cls):
        cls.app = _serve(_App)
        routes = RouteTable(lambda pid: ('h', cls.app.server_address[1]) if pid == PID else None, 'h')
        cls.router = _serve(cls.handler(routes))

    @classmethod
    def tearDownClass(cls):
        for server in (cls.router, cls.app):
            server.shutdown()
            server.server_close()

    def setUp(self):
        _App.seen.clear()

    @staticmethod
    def request(method='GET', path='/', pid=PID, body=b'', headers=()):
        lines = [f'{method} {path} HTTP/1.1', f'Host: {preview_host_label(pid)}.{SUFFIX}', *headers]
        if body and not any(h.startswith('Transfer-Encoding') for h in headers):
            lines.append(f'Content-Length: {len(body)}')
        return ('\r\n'.join(lines) + '\r\n\r\n').encode() + body

    def send(self, data):
        """Everything the router answers on one connection, until it closes it or falls silent."""
        with socket.create_connection(('127.0.0.1', self.router.server_address[1]), timeout=10) as sock:
            sock.sendall(data)
            sock.settimeout(1.5)
            got = b''
            try:
                while chunk := sock.recv(65536):
                    got += chunk
            except (TimeoutError, ConnectionResetError):
                pass
        return got

    def smuggle(self, *, cookie=True):
        return self.request(path='/smuggled', headers=('Cookie: omni_prv=good',) if cookie else ())

    def assert_one_answer_and_nothing_smuggled(self, answer, status):
        self.assertEqual(answer.count(b'HTTP/1.1 '), 1, answer[:600])
        self.assertIn(b'HTTP/1.1 %d' % status, answer[:20])
        self.assertIn(b'\r\nConnection: close\r\n', answer)
        self.assertNotIn(('GET', '/smuggled'), _App.seen)


class Refusals(_Base):
    ACCESS = _Access()

    def test_the_body_of_a_post_to_a_preview_that_is_not_running(self):
        answer = self.send(self.request('POST', '/x', pid=GONE, body=self.smuggle()))
        self.assert_one_answer_and_nothing_smuggled(answer, 404)

    def test_the_body_of_a_post_refused_by_access_control(self):
        answer = self.send(self.request('POST', '/x', body=self.smuggle()))
        self.assert_one_answer_and_nothing_smuggled(answer, 401)

    def test_the_body_of_a_request_that_is_too_large(self):
        smuggled = self.smuggle()
        answer = self.send(self.request('POST', '/x', headers=('Cookie: omni_prv=good', f'Content-Length: {11 * 1024 * 1024}')) + smuggled)
        self.assert_one_answer_and_nothing_smuggled(answer, 413)

    def test_the_body_of_a_link_visit_that_is_redirected(self):
        answer = self.send(self.request('GET', f'/?{QUERY_PARAM}=good', body=self.smuggle()))
        self.assert_one_answer_and_nothing_smuggled(answer, 302)

    def test_a_chunked_body_is_not_run_as_a_request(self):
        answer = self.send(self.request('POST', '/api', headers=('Cookie: omni_prv=good', 'Transfer-Encoding: chunked'),
                                        body=self.smuggle()))
        self.assert_one_answer_and_nothing_smuggled(answer, 200)


class TheInspectorsOwnAnswer(_Base):
    @classmethod
    def handler(cls, routes):
        return make_inspecting_handler(routes, SUFFIX, enabled=True, origins=['https://workspace.example.test'])

    def test_the_body_of_a_request_for_the_script(self):
        answer = self.send(self.request('GET', INSPECTOR_PATH, body=self.smuggle()))
        self.assert_one_answer_and_nothing_smuggled(answer, 200)


class ConnectionsStayOpenWhenNothingIsLeft(_Base):
    ACCESS = _Access()
    COOKIE = ('Cookie: omni_prv=good',)

    def test_a_read_body_and_two_plain_requests_share_one_connection(self):
        answer = self.send(self.request('POST', '/a', body=b'hello', headers=self.COOKIE)
                           + self.request(path='/b', headers=self.COOKIE) + self.request(path='/c', pid=GONE))
        self.assertEqual(answer.count(b'HTTP/1.1 '), 3, answer[:600])
        self.assertEqual(_App.seen, [('POST', '/a'), ('GET', '/b')])
        self.assertNotIn(b'Connection: close', answer)


if __name__ == '__main__':
    unittest.main()
