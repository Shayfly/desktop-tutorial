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
    ex = BrowserFlowExecutor(_Inner(result), sleep=lambda s: None)
    report = ex.execute(repository={}, spec=None)
    return ex, report, report.failures[0]


class TheFailureCarriesTheProbesOwnOutput(unittest.TestCase):
    def test_no_result_names_the_exit_code_the_time_and_the_last_stderr_line(self):
        ex, report, f = _run({'returncode': 1, 'stdout': '', 'stderr': TRACEBACK})
        self.assertEqual(f.acceptance_id, 'BROWSER_UNVERIFIED')
        self.assertIn('the probe produced no result', f.message)
        self.assertIn('exit 1', f.message)
        self.assertIn('limit 150s', f.message)
        # the last stderr line is in the evidence, not in the message: the message is part of the failure signature and must
        # be equal across runs of the same failure (tests/test_browser_probe_no_result.py, main's rule; merge of 2026-11-29)
        self.assertIn('Page.goto: Timeout 15000ms exceeded', f.evidence)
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
        # moved from the message to the evidence (review of #587): the message is part of the failure signature
        self.assertNotIn('chromium crashed', f.message)
        self.assertIn('chromium crashed: SIGSEGV', f.evidence)
        ex, report, f = _run({'returncode': 0, 'stdout': 'OMNI_BROWSER_PROBE ' + json.dumps({'forms': 1}),
                              'stderr': 'warning: odd\n'})
        self.assertIn('malformed probe result', f.message)
        self.assertNotIn('warning: odd', f.message)
        self.assertIn('warning: odd', f.evidence)
        self.assertEqual(ex.last_probe['status'], 'unavailable')

    def test_the_signature_is_equal_across_runs_with_different_stderr(self):
        # review of #587: the tail in the message made every run a new failure signature, so build incidents never grouped
        from omni_prod.autonomous_core import AutonomousProductEngine
        failure_signature = AutonomousProductEngine.failure_signature
        good = 'OMNI_BROWSER_PROBE ' + json.dumps({'findings': [], 'forms': []})
        bad = 'OMNI_BROWSER_PROBE ' + json.dumps({'forms': 1})
        for first, second in (({'returncode': 7, 'stdout': good, 'stderr': 'pid 111\n'},
                               {'returncode': 7, 'stdout': good, 'stderr': 'pid 222\n'}),
                              ({'returncode': 0, 'stdout': bad, 'stderr': 'pid 111\n'},
                               {'returncode': 0, 'stdout': bad, 'stderr': 'pid 222\n'})):
            _, r1, f1 = _run(first)
            _, r2, f2 = _run(second)
            self.assertEqual(failure_signature(r1), failure_signature(r2))
            self.assertIn('pid 111', f1.evidence)
            self.assertIn('pid 222', f2.evidence)

    def test_it_is_still_never_a_pass(self):
        for result in ({'returncode': 1, 'stdout': '', 'stderr': TRACEBACK}, {'returncode': 0, 'stdout': 'x', 'stderr': ''}):
            ex, report, f = _run(result)
            self.assertFalse(report.passed)
            self.assertEqual(f.acceptance_id, 'BROWSER_UNVERIFIED')


class TheTailIsCappedBeforeRedaction(unittest.TestCase):
    """Review of #587: the redaction patterns are regexes; a megabyte of probe output is a ReDoS input."""

    def test_redaction_never_sees_more_than_the_cap(self):
        from unittest import mock
        import omni_prod.secret_redaction as sr
        seen = []
        real = sr.redact
        with mock.patch.object(sr, 'redact', lambda t, *a, **k: (seen.append(len(t)), real(t, *a, **k))[1]):
            ex, report, f = _run({'returncode': 1, 'stdout': 'x' * 1_000_000, 'stderr': 'e' * 1_000_000 + '\nlast line\n'})
        self.assertTrue(seen, 'redact was not called')
        self.assertLessEqual(max(seen), 8192)
        self.assertIn('last line', f.evidence)              # the end, which is what the tail is for, survives the cap


class TheEvidenceSurfacesWhatWasBlocked(unittest.TestCase):
    def _probe(self, **extra):
        payload = {'findings': [], 'forms': [], 'page_errors': [], 'server_errors': [], **extra}
        return _run({'returncode': 0, 'stdout': 'OMNI_BROWSER_PROBE ' + json.dumps(payload), 'stderr': ''})

    def test_blocked_requests_reach_last_probe_on_a_pass(self):
        blocked = {'count': 7, 'first': ['http://fonts.example/a.css']}
        ex = BrowserFlowExecutor(_Inner({'returncode': 0, 'stderr': '', 'stdout': 'OMNI_BROWSER_PROBE ' + json.dumps(
            {'findings': [], 'forms': [], 'page_errors': [], 'server_errors': [], 'blocked': blocked})}))
        report = ex.execute(repository={}, spec=None)
        self.assertTrue(report.passed)
        self.assertEqual(ex.last_probe['status'], 'passed')
        self.assertEqual(ex.last_probe['blocked'], blocked)

    def test_a_blocked_call_is_named_but_does_not_by_itself_fail(self):
        finding = {'kind': 'foreign_call_blocked', 'message': 'POST http://x/y'}
        ex = BrowserFlowExecutor(_Inner({'returncode': 0, 'stderr': '', 'stdout': 'OMNI_BROWSER_PROBE ' + json.dumps(
            {'findings': [finding], 'forms': [], 'page_errors': [], 'server_errors': []})}))
        self.assertTrue(ex.execute(repository={}, spec=None).passed)
        self.assertEqual(ex.last_probe['findings'], [finding])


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


def _has_playwright():
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


# a Chromium binary alone is not enough: the probe runs `from playwright.sync_api import ...` (the `validate` job has
# /usr/bin/chromium and no playwright module, and failed these classes with ModuleNotFoundError)
CHROMIUM = _chromium() if _has_playwright() else None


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


def _own_app(body: str, p2: int = 0) -> str:
    """A whole product, for the cases the fixture cannot make: PORT is the product, P2 a second origin."""
    return ('import os, threading\nfrom http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer\n'
            f'P2 = {p2}\n' + body)


@unittest.skipUnless(CHROMIUM, 'needs Chromium and Playwright')
class TheProbeJudgesTheProductItself(unittest.TestCase):
    """Review of #587, findings 1-3, against the real PROBE in a real Chromium."""
    _run_probe = TheProbeDoesNotWaitForAThirdParty._run_probe

    SECOND = (
        'class H2(BaseHTTPRequestHandler):\n'
        '    def log_message(self, *a): pass\n'
        '    def do_GET(self):\n'
        '        b = b"<html><body>other origin<script>undefinedThing()</script></body></html>"\n'
        '        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b)))\n'
        '        self.end_headers(); self.wfile.write(b)\n'
        'threading.Thread(target=lambda: HTTPServer(("127.0.0.1", P2), H2).serve_forever(), daemon=True).start()\n')
    HANDLER = (
        'class H(BaseHTTPRequestHandler):\n'
        '    def log_message(self, *a): pass\n'
        '    def _send(self, code, body, extra=()):\n'
        '        b = body.encode(); self.send_response(code); self.send_header("Content-Type", "text/html")\n'
        '        self.send_header("Content-Length", str(len(b)))\n'
        '        for k, v in extra: self.send_header(k, v)\n'
        '        self.end_headers(); self.wfile.write(b)\n'
        '    def do_POST(self): self._send(201, "{}")\n'
        '    def do_OPTIONS(self): self._send(204, "", [("Access-Control-Allow-Origin", "*"), ("Access-Control-Allow-Headers", "*"), ("Access-Control-Allow-Methods", "*")])\n')
    SERVE = 'ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()\n'

    def _go(self, get_body, *, second=False, probe=PROBE):
        port, p2 = _free_port(), _free_port()
        src = _own_app((self.SECOND if second else '') + self.HANDLER + get_body + self.SERVE, p2)
        r = self._run_probe(probe, lambda app: src, port)
        return r, parse_probe_output(r.stdout), port, p2

    def test_a_redirect_from_root_to_another_origin_fails_and_is_named(self):
        r, out, port, p2 = self._go(
            '    def do_GET(self): self._send(302, "", [("Location", "http://127.0.0.1:%d/" % P2)])\n', second=True)
        self.assertEqual(r.returncode, 4, r.stderr[-800:])
        self.assertIn("left the product's origin", r.stderr)
        self.assertIn(f'http://127.0.0.1:{p2}/', r.stderr)
        self.assertEqual([x['kind'] for x in out['findings']], ['left_origin'])

    def test_a_probe_that_dies_before_its_try_block_does_not_leave_the_product_listening(self):
        # the playwright import sits between the product's start and the probe's try block: an exception there reaches
        # neither the crash handler's srv.terminate() nor exit 4's, so only the atexit hook stops the product
        broken = PROBE.replace('from playwright.sync_api import sync_playwright', 'raise ImportError("no playwright")', 1)
        self.assertNotEqual(broken, PROBE)
        port = _free_port()
        r = TheProbeDoesNotWaitForAThirdParty._run_probe(self, broken, lambda app: app, port)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('no playwright', r.stderr)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and _listening(port):
            time.sleep(0.2)
        self.assertFalse(_listening(port), f'the product still listens on {port} after the probe died: {r.stderr[-400:]}')

    ROOT_PAGE = '<html><body><p>home</p></body></html>'

    def _redirect(self, location, second=False):
        body = ('    def do_GET(self):\n'
                '        if self.path == "/": self._send(302, "", [("Location", %s)])\n'
                '        else: self._send(200, %r)\n') % (location, self.ROOT_PAGE)
        return self._go(body, second=second)

    def test_a_redirect_to_the_same_host_with_a_path_and_a_trailing_slash(self):
        r, out, port, p2 = self._redirect('"http://127.0.0.1:%d/home/?a=1" % int(os.environ["PORT"])')
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertNotIn('left_origin', [x['kind'] for x in out['findings']])

    def test_a_redirect_to_localhost_on_the_products_port(self):
        r, out, port, p2 = self._redirect('"http://localhost:%d/home" % int(os.environ["PORT"])')
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertNotIn('left_origin', [x['kind'] for x in out['findings']])

    def test_a_redirect_to_localhost_on_another_port_is_a_real_leave(self):
        r, out, port, p2 = self._redirect('"http://localhost:%d/" % P2', second=True)
        self.assertEqual(r.returncode, 4, r.stderr[-800:])
        self.assertEqual([x['kind'] for x in out['findings']], ['left_origin'])

    def test_a_redirect_to_about_blank_or_data_is_not_leaving(self):
        for target in ('"about:blank"', '"data:text/html,hi"'):
            r, out, port, p2 = self._redirect(target)
            self.assertNotEqual(r.returncode, 4, (target, r.stderr[-800:]))
            if out:
                self.assertNotIn('left_origin', [x['kind'] for x in out['findings']], target)

    def test_a_submit_that_navigates_to_another_origin_after_load_is_a_named_call_not_exit_4(self):
        """#587 CI (browser-python 141201328305): an order form that hands off to wa.me after the page loaded."""
        r, out, port, p2 = self._go(
            '    def do_GET(self): self._send(200, \'<html><body><form id="f" onsubmit="location.href=\\\'http://127.0.0.1:%d/x\\\'; return false">'
            '<input name="n" value="a"><button>go</button></form></body></html>\' % P2)\n', second=True)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        kinds = [x['kind'] for x in out['findings']]
        self.assertNotIn('left_origin', kinds)
        self.assertIn('foreign_call_blocked', kinds)

    def test_same_origin_variants_and_non_http_schemes_never_count_as_leaving(self):
        page = ('<html><body><iframe src="about:blank"></iframe><iframe srcdoc="<b>x</b>"></iframe>'
                '<iframe src="data:text/html,hi"></iframe><a href="mailto:a@b.c">m</a>'
                '<script>history.replaceState(null,"","/?q=1#h"); location.hash="y"; location.replace("about:blank");</script></body></html>')
        r, out, port, p2 = self._go('    def do_GET(self): self._send(200, %r)\n' % page)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertNotIn('left_origin', [x['kind'] for x in out['findings']])

    def test_a_foreign_iframe_is_not_a_main_frame_navigation(self):
        r, out, port, p2 = self._go(
            '    def do_GET(self): self._send(200, \'<html><body><iframe src="http://127.0.0.1:%d/"></iframe></body></html>\' % P2)\n',
            second=True)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertNotIn('left_origin', [x['kind'] for x in out['findings']])

    def test_the_executor_turns_that_exit_into_a_named_unverified_failure(self):
        r, out, port, p2 = self._go(
            '    def do_GET(self): self._send(302, "", [("Location", "http://127.0.0.1:%d/" % P2)])\n', second=True)
        ex, report, f = _run({'returncode': r.returncode, 'stdout': r.stdout, 'stderr': r.stderr})
        self.assertFalse(report.passed)
        self.assertIn("left the product's origin", f.message + f.evidence)

    def test_blocked_requests_are_counted_and_a_blocked_call_is_a_named_finding(self):
        page = ('<html><body>' + ''.join(f'<img src="http://127.0.0.1:{{p2}}/i{n}.png">' for n in range(7)) +
                '<script>fetch("http://127.0.0.1:{p2}/track", {method: "POST", body: "x"}).catch(() => {});</script></body></html>')
        r, out, port, p2 = self._go(
            '    def do_GET(self): self._send(200, %r.replace("{p2}", str(P2)))\n' % page)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertGreaterEqual(out['blocked']['count'], 8)
        self.assertEqual(len(out['blocked']['first']), 5)
        self.assertEqual([x['kind'] for x in out['findings']], ['foreign_call_blocked'])
        self.assertIn(f'POST http://127.0.0.1:{p2}/track', out['findings'][0]['message'])

    def test_blocked_images_alone_leave_a_count_and_no_finding(self):
        r, out, port, p2 = self._go(
            '    def do_GET(self): self._send(200, "<html><body><img src=\\"http://127.0.0.1:%d/a.png\\"></body></html>" % P2)\n')
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertEqual(out['blocked']['count'], 1)
        self.assertEqual(out['findings'], [])

    def test_a_root_that_answers_500_is_reported_as_a_server_error_not_as_silence(self):
        quick = PROBE.replace('range(60)', 'range(2)')       # a 500 must end the wait at once, not after 30 s
        r, out, port, p2 = self._go('    def do_GET(self): self._send(500, "<html><body>boom</body></html>")\n', probe=quick)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertNotIn('did not answer', r.stderr)
        self.assertIn('server_error', [x['kind'] for x in out['findings']])


from omni_prod.browser_probe import same_origin  # noqa: E402


class SameOriginRule(unittest.TestCase):
    """#587: the new `left_origin` check made real builds exit 4. Only a navigation to a different http(s) origin leaves."""
    BASE = 'http://127.0.0.1:5001'

    def test_what_is_the_product_itself_never_leaves(self):
        for u in ('http://127.0.0.1:5001', 'http://127.0.0.1:5001/', 'http://127.0.0.1:5001/a/b/?q=1#h',
                  'HTTP://127.0.0.1:5001/x', 'http://user:pw@127.0.0.1:5001/', 'http://localhost:5001/',
                  'http://LOCALHOST:5001/index.html', 'http://[::1]:5001/', 'http://localhost.:5001/',
                  'about:blank', 'data:text/html,hi', 'blob:http://evil.example/uuid', 'mailto:a@b.c', 'tel:+972501234567',
                  'chrome-error://chromewebdata/', 'javascript:void(0)'):
            self.assertTrue(same_origin(self.BASE, u), u)

    def test_a_default_port_base_equals_its_explicit_form(self):
        self.assertTrue(same_origin('http://127.0.0.1', 'http://127.0.0.1:80/'))
        self.assertTrue(same_origin('http://127.0.0.1:80', 'http://127.0.0.1/x'))

    def test_a_different_origin_leaves(self):
        for u in ('http://127.0.0.1:5002/', 'http://127.0.0.1:50010/', 'http://127.0.0.1/', 'https://127.0.0.1:5001/',
                  'http://localhost:5002/', 'https://wa.me/972501234567', 'http://example.com:5001/',
                  'http://127.0.0.1.example.com:5001/', 'http://127.0.0.1:5001@evil.example/'):
            self.assertFalse(same_origin(self.BASE, u), u)

    def test_an_unparsable_url_is_not_the_products(self):
        self.assertFalse(same_origin(self.BASE, 'http://[::1/'))


if __name__ == '__main__':
    unittest.main()
