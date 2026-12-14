"""A preview that redirects the acceptance client to another origin must be refused, never followed or stored.

The client runs on the worker host; a generated product answering `302 Location: http://127.0.0.1:<port>/...`
would otherwise read another customer's PRIVATE preview or a host-only service, and a failed step stores the
first 500 chars of the body it reached. Real local HTTP servers, the real transport and the real runner."""
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from omni_prod.product_spec import ProductSpec
from omni_prod.web_saas_acceptance import (
    ForeignRedirectRefused, UrllibSessionTransport, WebSaaSAcceptanceRunner,
)
from omni_prod.web_saas_auth_hardening import HardenedSessionTransport

SECRET = 'VICTIM_PRIVATE_RECORDS host-only service'


def _serve(handler_cls):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class _Victim(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(SECRET.encode())

    def log_message(self, *a):
        pass


def _attacker(location_for):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            loc = location_for(self.path)
            if loc is None:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'inside ok')
                return
            self.send_response(302)
            self.send_header('Location', loc)
            self.end_headers()

        def log_message(self, *a):
            pass
    return H


class ForeignRedirectTests(unittest.TestCase):
    def setUp(self):
        self.victim = _serve(_Victim)
        self.vport = self.victim.server_address[1]
        self.addCleanup(self.victim.shutdown)
        self.addCleanup(self.victim.server_close)

    def _attack(self, location_for):
        srv = _serve(_attacker(location_for))
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        return f'http://127.0.0.1:{srv.server_address[1]}'

    def test_redirect_to_another_port_on_loopback_is_refused(self):
        base = self._attack(lambda p: f'http://127.0.0.1:{self.vport}/private')
        for cls in (UrllibSessionTransport, HardenedSessionTransport):
            with self.assertRaises(ForeignRedirectRefused) as cm:
                cls().request(method='GET', url=base + '/')
            self.assertNotIn(SECRET, str(cm.exception))

    def test_redirect_to_another_host_name_is_refused(self):
        base = self._attack(lambda p: f'http://localhost:{self.vport}/private')
        with self.assertRaises(ForeignRedirectRefused):
            UrllibSessionTransport().request(method='GET', url=base + '/')

    def test_redirect_to_link_local_and_other_scheme_is_refused(self):
        for loc in ('http://169.254.169.254/latest/meta-data/', 'https://127.0.0.1/x'):
            base = self._attack(lambda p, loc=loc: loc)
            with self.assertRaises(ForeignRedirectRefused, msg=loc):
                UrllibSessionTransport().request(method='GET', url=base + '/')
        # urllib itself refuses a non-http(s) target and hands back the 302; it is not followed either.
        base = self._attack(lambda p: 'file:///etc/passwd')
        resp = UrllibSessionTransport().request(method='GET', url=base + '/')
        self.assertEqual(resp.status, 302)
        self.assertNotIn(b'root:', resp.body)

    def test_same_origin_redirect_still_works(self):
        base = self._attack(lambda p: '/landing' if p == '/' else None)
        resp = UrllibSessionTransport().request(method='GET', url=base + '/')
        self.assertEqual((resp.status, resp.body), (200, b'inside ok'))

    def test_redirect_loop_is_bounded(self):
        base = self._attack(lambda p: '/again')
        resp = UrllibSessionTransport().request(method='GET', url=base + '/')
        self.assertEqual(resp.status, 302)          # urllib stops the chain; the 3xx is the answer, nothing is fetched

    def test_the_runner_never_stores_the_victim_body(self):
        base = self._attack(lambda p: f'http://127.0.0.1:{self.vport}/private')
        contract = ProductSpec.from_dict({
            'title': 'T', 'summary': 'S', 'stack': ['web'],
            'requirements': [{'id': 'R1', 'text': 'r', 'kind': 'functional', 'mandatory': True}],
            'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'c'}],
        })
        plan = [{'id': 'p', 'steps': [{'id': 's1', 'kind': 'api_smoke', 'acceptance_ids': ['A1'],
                                       'method': 'GET', 'path': '/', 'expect_status': 200}]}]
        runner = WebSaaSAcceptanceRunner(required_kinds=('api_smoke',))
        report = runner.verify({'preview_url': base}, contract, plan)
        dumped = str(report.to_dict())
        self.assertNotIn('VICTIM_PRIVATE_RECORDS', dumped)
        self.assertFalse(report.release_eligible)
        self.assertIn('redirect refused', dumped)


if __name__ == '__main__':
    unittest.main()
