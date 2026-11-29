"""The real PROBE process, real Playwright, real Chromium: a probe that cannot launch Chromium says so on stderr, and the
executor's retry turns a transient launch failure into a result (the unit half is tests/test_browser_probe_no_result.py;
CI 2026-11-29: BROWSER_UNVERIFIED, empty log tail)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from omni_prod.autonomous_core import ExecutionReport
from omni_prod.browser_fixtures import fixture_repository
from omni_prod.browser_probe import PROBE, BrowserFlowExecutor


def _have_playwright():
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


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


@unittest.skipUnless(_have_playwright() and _chromium(), 'needs Playwright and Chromium')
class TheRealProbeProcessNamesItsCrash(unittest.TestCase):
    """The real PROBE source, as a real process, with a Chromium that cannot start: it exits non-zero and its stderr names
    the phase, the error and what the product's server said."""

    def _write(self, d, port):
        for rel, content in fixture_repository(port=port).items():
            p = Path(d) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding='utf-8')
        manifest = json.loads((Path(d) / '.omni/project.json').read_text())
        manifest['start'] = [sys.executable, 'app.py']
        (Path(d) / '.omni/project.json').write_text(json.dumps(manifest))

    def test_a_chromium_that_cannot_launch_leaves_a_crash_line_on_stderr(self):
        with tempfile.TemporaryDirectory() as d:
            self._write(d, 8841)
            r = subprocess.run([sys.executable, '-c', PROBE], cwd=d, capture_output=True, text=True, timeout=120,
                               env={**os.environ, 'OMNI_CHROMIUM': '/nonexistent/chromium'})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('OMNI_PROBE_CRASH phase=launch', r.stderr)
        self.assertIn('server_exit=', r.stderr)
        self.assertNotIn('OMNI_BROWSER_PROBE', r.stdout)

    def test_the_first_launch_fails_the_second_works_through_the_real_probe(self):
        chromium = _chromium()
        inner_calls = []

        class Runner:
            def __init__(self, directory):
                self.d = directory

            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), 'earlier')

            def _run(self, repository, argv, build_id, profile='default'):
                inner_calls.append(1)
                browser = '/nonexistent/chromium' if len(inner_calls) == 1 else chromium
                r = subprocess.run([sys.executable, '-c', PROBE], cwd=self.d, capture_output=True, text=True, timeout=120,
                                   env={**os.environ, 'OMNI_CHROMIUM': browser})
                return {'returncode': r.returncode, 'stdout': r.stdout, 'stderr': r.stderr}

        with tempfile.TemporaryDirectory() as d:
            self._write(d, 8842)
            ex = BrowserFlowExecutor(Runner(d), sleep=lambda s: None)
            report = ex.execute(repository={}, spec=None)
        self.assertTrue(report.passed, report.build_log[-1500:])
        self.assertEqual(len(inner_calls), 2)
        self.assertIn('OMNI_PROBE_CRASH phase=launch', report.build_log)
        self.assertIn('attempt 1/3 produced no result', report.build_log)


if __name__ == '__main__':
    unittest.main()
