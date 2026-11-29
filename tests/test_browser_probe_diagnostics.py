"""The browser probe leaves a diagnosable trace when it gives no result (2026-11-28).

Three PRs failed in one day with "browser check could not verify the product: the probe produced no result" and the
message carried the build's pytest log, not the probe's own output (kept only in `last_probe['tail']`, never in the
evidence). Root cause, reproduced here with a real Chromium: a page that links a third party (Google Fonts is a
render-blocking stylesheet) made `page.goto(wait_until="load")` wait for that host; a slow one timed goto out at 15 s,
the probe died on a traceback and printed no result line.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from omni_prod.autonomous_core import ExecutionReport
from omni_prod.browser_fixtures import fixture_repository
from omni_prod.browser_probe import PROBE, BrowserFlowExecutor, parse_probe_output

TRACEBACK = ''.join(f'  File "probe.py", line {n}, in step{n}\n' for n in range(1, 61)) + \
    'playwright._impl._errors.TimeoutError: Page.goto: Timeout 15000ms exceeded.\n'


class _Cfg:
    timeout_seconds = 150


class _Inner:
    config = _Cfg()

    def __init__(self, result):
        self.result = result

    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'PYTEST-LOG-OF-THE-BUILD')

    def _run(self, repository, argv, build_id, profile='default'):
        return dict(self.result)


def _run(result):
    ex = BrowserFlowExecutor(_Inner(result))
    report = ex.execute(repository={}, spec=None)
    return ex, report, report.failures[0]


class TheFailureCarriesTheProbesOwnOutput(unittest.TestCase):
    def test_no_result_names_the_exit_code_the_time_and_the_last_stderr_line(self):
        ex, report, f = _run({'returncode': 1, 'stdout': '', 'stderr': TRACEBACK})
        self.assertEqual(f.acceptance_id, 'BROWSER_UNVERIFIED')
        self.assertIn('the probe produced no result', f.message)
        self.assertIn('exit 1', f.message)
        self.assertIn('of 150s', f.message)
        self.assertIn('Page.goto: Timeout 15000ms exceeded', f.message)
        self.assertNotIn('PYTEST-LOG-OF-THE-BUILD', f.message)          # the message is about the probe, not the build

    def test_the_evidence_keeps_the_last_40_lines_of_stderr_and_of_stdout(self):
        stdout = ''.join(f'out line {n}\n' for n in range(1, 101))
        ex, report, f = _run({'returncode': 124, 'stdout': stdout, 'stderr': TRACEBACK})
        self.assertIn('probe exit code 124', f.evidence)
        self.assertIn('limit 150s', f.evidence)
        self.assertIn('Page.goto: Timeout 15000ms exceeded', f.evidence)
        self.assertIn('out line 100', f.evidence)
        self.assertIn('out line 61', f.evidence)
        self.assertNotIn('out line 60\n', f.evidence)                    # 40 lines, no more
        self.assertEqual(len(ex.last_probe['stdout_tail'].splitlines()), 40)
        self.assertEqual(ex.last_probe['stderr_tail'].splitlines()[-1].strip(),
                         'playwright._impl._errors.TimeoutError: Page.goto: Timeout 15000ms exceeded.')
        self.assertEqual((ex.last_probe['status'], ex.last_probe['returncode'], ex.last_probe['timeout_seconds']),
                         ('unavailable', 124, 150))
        self.assertIsInstance(ex.last_probe['seconds'], float)

    def test_the_tails_are_redacted_with_the_platform_layer(self):
        secret = 'AIza' + 'A' * 30
        err = f'token=hunter2hunter2\nGOOGLE {secret}\nAuthorization: Bearer abc.def.ghi\nlast\n'
        ex, report, f = _run({'returncode': 1, 'stdout': '', 'stderr': err})
        blob = json.dumps([f.message, f.evidence, ex.last_probe])
        for leaked in ('hunter2hunter2', secret, 'abc.def.ghi'):
            self.assertNotIn(leaked, blob)
        self.assertIn('[REDACTED]', blob)

    def test_a_failed_process_and_a_malformed_result_carry_it_too(self):
        good = 'OMNI_BROWSER_PROBE ' + json.dumps({'findings': [], 'forms': []})
        ex, report, f = _run({'returncode': 7, 'stdout': good, 'stderr': 'chromium crashed: SIGSEGV\n'})
        self.assertIn('the probe exited 7', f.message)
        self.assertIn('chromium crashed: SIGSEGV', f.message)
        self.assertIn('chromium crashed: SIGSEGV', f.evidence)
        ex, report, f = _run({'returncode': 0, 'stdout': 'OMNI_BROWSER_PROBE ' + json.dumps({'forms': 1}),
                              'stderr': 'warning: odd\n'})
        self.assertIn('malformed probe result', f.message)
        self.assertIn('warning: odd', f.evidence)
        self.assertEqual(ex.last_probe['status'], 'unavailable')

    def test_it_is_still_never_a_pass(self):
        for result in ({'returncode': 1, 'stdout': '', 'stderr': TRACEBACK}, {'returncode': 0, 'stdout': 'x', 'stderr': ''}):
            ex, report, f = _run(result)
            self.assertFalse(report.passed)
            self.assertEqual(f.acceptance_id, 'BROWSER_UNVERIFIED')


def _chromium():
    for path in (os.environ.get('OMNI_CHROMIUM', ''), '/opt/pw-browsers/chromium', '/usr/bin/chromium'):
        if path and Path(path).exists():
            return path
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            path = p.chromium.executable_path
        return path if path and os.path.exists(path) else None
    except Exception:
        return None


CHROMIUM = _chromium()


class _BlackHole:
    """A third party that accepts the connection and never answers (a stalled CDN)."""

    def __init__(self, ports=(0,)):
        self.ports = ports

    def __enter__(self):
        for port in self.ports:
            self.sock = socket.socket()
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                self.sock.bind(('127.0.0.1', port))
                break
            except OSError:
                self.sock.close()
        else:
            raise OSError(f'no free port in {list(self.ports)[:3]}... for the stalled third party')
        self.sock.listen(50)
        self.port = self.sock.getsockname()[1]
        self.held = []
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def _accept(self):
        while True:
            try:
                self.held.append(self.sock.accept()[0])
            except OSError:
                return

    def __exit__(self, *exc):
        self.sock.close()
        for c in self.held:
            c.close()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _is_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def _listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(('127.0.0.1', port)) == 0


def _prefix_pair():
    """(product port P, hole ports): the hole's decimal text starts with P ("http://127.0.0.1:5003" is a prefix of
    "http://127.0.0.1:50030"), the case a text-prefix origin check gets wrong."""
    for p in range(5001, 5010):
        holes = [h for h in range(p * 10, p * 10 + 10) if _is_free(h)]
        if not _listening(p) and _is_free(p) and holes:
            return p, holes
    raise OSError('no free pair of ports for the prefix case')


@unittest.skipUnless(CHROMIUM, 'needs Chromium and Playwright')
class TheProbeDoesNotWaitForAThirdParty(unittest.TestCase):
    """The real PROBE, in a real Chromium, against a product that links a stalled third-party stylesheet."""

    def _run_probe(self, probe_source, app_edit, port, *, start=None, chromium=None):
        with tempfile.TemporaryDirectory() as d:
            for rel, content in fixture_repository(port=port).items():
                p = Path(d) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(app_edit(content) if rel == 'app.py' else content, encoding='utf-8')
            manifest = json.loads((Path(d) / '.omni/project.json').read_text())
            manifest['start'] = start or [sys.executable, 'app.py']
            (Path(d) / '.omni/project.json').write_text(json.dumps(manifest))
            return subprocess.run([sys.executable, '-c', probe_source], cwd=d, capture_output=True, text=True,
                                  timeout=120, env={**os.environ, 'OMNI_CHROMIUM': chromium or CHROMIUM})

    def test_a_stalled_third_party_stylesheet_does_not_cost_the_result(self):
        with _BlackHole() as hole:
            def edit(app):
                tag = f'<link rel="stylesheet" href="http://127.0.0.1:{hole.port}/fonts.css">'
                self.assertIn('<title>Items</title>', app)
                return app.replace('<title>Items</title>', '<title>Items</title>' + tag)
            r = self._run_probe(PROBE, edit, _free_port())
        out = parse_probe_output(r.stdout)
        self.assertIsNotNone(out, f'exit {r.returncode}: ' + r.stderr[-1500:])
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertEqual([x['kind'] for x in out['findings']], [])

    def test_a_third_party_on_a_port_that_starts_like_the_products_is_still_blocked(self):
        port, holes = _prefix_pair()      # e.g. the product on 5001 and a stalled host on 50010: same text prefix
        with _BlackHole(ports=holes) as hole:
            def edit(app):
                tag = f'<link rel="stylesheet" href="http://127.0.0.1:{hole.port}/fonts.css">'
                return app.replace('<title>Items</title>', '<title>Items</title>' + tag)
            r = self._run_probe(PROBE, edit, port)
        out = parse_probe_output(r.stdout)
        self.assertIsNotNone(out, f'exit {r.returncode}: ' + r.stderr[-1500:])
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])

    def test_a_product_that_never_answers_says_so_and_exits_3(self):
        quick = PROBE.replace('range(60)', 'range(2)')
        self.assertNotEqual(quick, PROBE)
        port = _free_port()
        r = self._run_probe(quick, lambda app: app, port, start=[sys.executable, '-c', 'import sys; sys.exit(9)'])
        self.assertEqual(r.returncode, 3, r.stderr[-800:])
        self.assertIn(f'the product did not answer on http://127.0.0.1:{port}', r.stderr)
        self.assertIn('server exit code: 9', r.stderr)
        self.assertIsNone(parse_probe_output(r.stdout))

    def test_a_probe_that_dies_does_not_leave_the_product_listening(self):
        # the browser cannot start: the probe dies on an exception after it started the product. An orphan on that port
        # answered the next probe on it (a stale page, a green result for a product that was never started).
        port = _free_port()
        r = self._run_probe(PROBE, lambda app: app, port, chromium='/nonexistent/chromium')
        self.assertNotEqual(r.returncode, 0)
        self.assertIsNone(parse_probe_output(r.stdout))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and _listening(port):
            time.sleep(0.2)
        self.assertFalse(_listening(port), f'the product still listens on {port} after the probe died: {r.stderr[-400:]}')


if __name__ == '__main__':
    unittest.main()
