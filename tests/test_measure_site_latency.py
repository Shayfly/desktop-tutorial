"""Warehouse 100: the latency probe reports real timings from a real HTTP exchange and fails loud, never averaging
over a failure (CLAUDE.md section 3: no silent defaults)."""
import contextlib
import http.server
import importlib.util
import threading
import time
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('measure_site_latency', Path(__file__).resolve().parents[1] / 'scripts' / 'measure_site_latency.py')
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == '/slow-first':
            _Handler.hits += 1
            if _Handler.hits == 1:
                time.sleep(0.25)
        status = 503 if self.path == '/down' else 200
        self.send_response(status)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'ok')

    def log_message(self, *a):
        pass

    hits = 0


@contextlib.contextmanager
def _server():
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{srv.server_address[1]}'
    finally:
        srv.shutdown()
        srv.server_close()


class TheProbeMeasuresAndFailsLoud(unittest.TestCase):
    def test_the_first_sample_carries_the_cold_start_and_the_summary_shows_it(self):
        _Handler.hits = 0
        with _server() as base:
            result = probe.measure(base + '/slow-first', samples=4, timeout=5)
        self.assertEqual([r['kind'] for r in result['samples']], ['first', 'later', 'later', 'later'])
        self.assertGreaterEqual(result['first_ttfb_ms'], 200)
        self.assertGreater(result['cold_penalty_ms'], 150)

    def test_a_failing_page_is_an_error_not_a_number(self):
        with _server() as base:
            with self.assertRaises(RuntimeError):
                probe.measure(base + '/down', samples=2, timeout=5)
            self.assertEqual(probe.main([base + '/down', '--samples', '2']), 1)

    def test_a_refused_connection_exits_one(self):
        self.assertEqual(probe.main(['http://127.0.0.1:1/', '--samples', '1', '--timeout', '2']), 1)

    def test_an_unsupported_url_and_zero_samples_are_refused(self):
        with self.assertRaises(ValueError):
            probe.sample('ftp://example.com/', 1)
        with self.assertRaises(ValueError):
            probe.measure('http://127.0.0.1:1/', 0, 1)


if __name__ == '__main__':
    unittest.main()
