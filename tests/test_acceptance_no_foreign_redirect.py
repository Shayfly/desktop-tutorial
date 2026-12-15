"""A preview that redirects the acceptance client to another origin must be refused, never followed or stored.

The client runs on the worker host; a generated product answering `302 Location: http://127.0.0.1:<port>/...`
would otherwise read another customer's PRIVATE preview or a host-only service, and a failed step stores the
first 500 chars of the body it reached. Real local HTTP servers, the real transport and the real runner."""
import threading
import unittest
from urllib import request as urlrequest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from omni_prod import preview_runtime
from omni_prod.product_spec import ProductSpec
from omni_prod.web_saas_acceptance import (
    ForeignRedirectRefused, SameOriginRedirectHandler, UrllibSessionTransport, WebSaaSAcceptanceRunner,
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

    def test_malformed_redirect_port_is_refused_by_name_not_a_value_error(self):
        base = self._attack(lambda p: 'http://127.0.0.1:A:V/')
        with self.assertRaises(ForeignRedirectRefused):
            UrllibSessionTransport().request(method='GET', url=base + '/')

    def test_refusing_a_redirect_closes_the_3xx_response(self):
        class _Fp:
            closed = False

            def close(self):
                self.closed = True
        fp = _Fp()
        req = urlrequest.Request('http://127.0.0.1:1/')
        with self.assertRaises(ForeignRedirectRefused):
            SameOriginRedirectHandler().redirect_request(req, fp, 302, 'Found', {}, 'http://127.0.0.1:2/')
        self.assertTrue(fp.closed)

    def test_health_probe_refuses_a_foreign_redirect_and_does_not_report_its_status(self):
        # preview_runtime._http_status runs on the worker host network; its failure text reaches the owner.
        base = self._attack(lambda p: f'http://127.0.0.1:{self.vport}/private')
        with self.assertRaises(ForeignRedirectRefused):
            preview_runtime._http_status(base + '/', 3)
        closed = self._attack(lambda p: 'http://127.0.0.1:1/')
        with self.assertRaises(ForeignRedirectRefused):    # not "Connection refused": no open/closed oracle
            preview_runtime._http_status(closed + '/', 3)
        health = preview_runtime.wait_until_healthy(
            url=base + '/', timeout_seconds=1, interval_seconds=0.2, is_alive=lambda: (True, 0))
        self.assertFalse(health.ok)
        self.assertIn('ForeignRedirectRefused', health.detail)
        self.assertNotIn('HTTP 200', health.detail)

    def test_health_probe_still_follows_a_same_origin_redirect(self):
        base = self._attack(lambda p: '/landing' if p == '/' else None)
        self.assertEqual(preview_runtime._http_status(base + '/', 3), 200)


if __name__ == '__main__':
    unittest.main()
