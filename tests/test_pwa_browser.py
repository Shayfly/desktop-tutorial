"""Warehouse 135 in real Chromium: the app installs from the browser, and each way it can fail is caught.

The sandbox runner is local and nothing else is replaced: the real request policy (validate_snapshot,
validate_command), the repository written to a fresh directory the way the runner writes it (an image as its bytes,
repository_assets.materialize), the probe started as a file (sandbox_script.staged_script) in the browser profile, its
process group killed afterwards. The probe is omni_prod/pwa.PROBE itself: the app's own server, Playwright, a persistent
Chromium profile, CDP's Page.getAppManifest and Page.getInstallabilityErrors, the network switched off for a new tab.

  the good app passes: manifest, icons, an active worker that controls the page, no installability error, the home
  page in a new tab with no network, no API answer in the caches;
  each fault fails with its code: the manifest not linked or not served, the worker not registered or not served,
  offline returning an error, an API answer stored, an empty icon;
  the production preview smoke (preview_smoke._SMOKE) serves the icons like every carried image;
  the worker job, through the real engine and agents with a scripted model: the first answer's server does not serve
  the two files, the gate (block) fails the round with what to change, the repairer -- who never sees the platform's
  files -- adds the routes, and the build is READY with the check passed.

Without Python Playwright and a Chromium the cases are NOT_RUN (skipped, said); the browser-python workflow runs this
file where a skip fails the job. Mutations: tests/negative_controls/pwa_install.json (envs: browser).
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from omni_prod import pwa as P
from omni_prod.repository_assets import envelope, materialize
from omni_prod.sandbox_request_policy import validate_command, validate_snapshot
from omni_prod.sandbox_script import staged_script
from tests.test_pwa import app, png, plan_for, run_worker, _scripted_gateway

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / 'tests' / 'fixtures' / 'pwa_probe_measured.json'


def _browser() -> str | None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    path = os.environ.get('OMNI_CHROMIUM') or '/opt/pw-browsers/chromium'
    if Path(path).is_file():
        return path
    try:
        with sync_playwright() as p:
            path = p.chromium.executable_path
        return path if path and os.path.exists(path) else None
    except Exception:
        return None


BROWSER = _browser()


def free_port() -> int:
    import socket
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class LocalBrowserSandbox:
    """The sandbox runner's /run, locally (see the module docstring). execute() is the sandbox stage: it passed."""

    def __init__(self):
        self.runs = []

    def execute(self, *, repository, spec):
        from omni_prod.autonomous_core import ExecutionReport
        return ExecutionReport(True, (), 'sandbox ok', tests_executed=3)

    def _run(self, repository, argv, build_id, profile='default'):
        validate_snapshot(repository)                                   # the real request policy, unchanged
        validate_command(argv, build_id=build_id, profile=profile, repository=repository)
        self.runs.append((build_id, profile))
        # Each sandbox run has its own network namespace; locally, its own free port stands in for that (two controls
        # run in parallel, and other agents' browsers share this machine). Nothing else in the repository changes.
        repository = dict(repository, **{'.omni/project.json': json.dumps(
            dict(json.loads(repository['.omni/project.json']), port=free_port()))})
        with tempfile.TemporaryDirectory() as root:
            materialize(Path(root), repository)
            env = dict(os.environ, HOME=root, OMNI_SCRATCH_DIR=root, PYTHONDONTWRITEBYTECODE='1',
                       OMNI_CHROMIUM=BROWSER or '')
            proc = subprocess.Popen([sys.executable, *argv[1:]], cwd=root, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
            try:
                out, err = proc.communicate(timeout=P.WALL_SECONDS + 60)
                code = proc.returncode
            except subprocess.TimeoutExpired:
                out, err, code = '', 'local sandbox: timeout', 124
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        return {'returncode': code, 'stdout': out, 'stderr': err}


def measure(repo: dict) -> dict:
    staged, argv = staged_script(repo, 'pwa_probe', P.PROBE, json.dumps(P.shell_of(repo), separators=(',', ':')))
    result = LocalBrowserSandbox()._run(staged, argv, 'pwa-probe', profile='browser')
    measured = P.parse(result['stdout'])
    if measured is None:
        raise AssertionError(f"the probe printed no measurement: {(result['stdout'] + result['stderr'])[-1500:]}")
    return measured


def codes(repo: dict) -> list[str]:
    return sorted({f['code'] for f in P.judge(measure(repo))})


def good() -> dict:
    return P.ensure_pwa(app(), plan_for())


def with_worker(repo: dict, old: str, new: str) -> dict:
    sw = repo[P.SW_PATH]
    if sw.count(old) != 1:
        raise AssertionError(f'the worker does not hold {old!r} exactly once')
    return dict(repo, **{P.SW_PATH: sw.replace(old, new)})


def without(repo: dict, text: str) -> dict:
    if repo['app.py'].count(text) != 1:
        raise AssertionError(f'the page does not hold {text!r} exactly once')
    return dict(repo, **{'app.py': repo['app.py'].replace(text, '')})


OFFLINE_ERROR = ('.then((shell) => shell || Response.error())));', '.then(() => Response.error())));')
CACHES_API = ("if (url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;",
              "if (url.origin !== self.location.origin) return;\n"
              "  if (url.pathname.startsWith('/api/')) { event.respondWith(fetch(request).then((r) => caches.open(CACHE)"
              ".then((c) => c.put(request, r.clone())).then(() => r))); return; }")


@unittest.skipUnless(BROWSER, 'NOT_RUN: no Python Playwright and Chromium here (the browser-python workflow runs it)')
class TheAppInARealBrowser(unittest.TestCase):
    def test_the_good_app_installs_and_opens_without_network(self):
        plan = plan_for()
        out = P.ensure_pwa(app(), plan)
        gate = P.PwaExecutor(LocalBrowserSandbox(), 'block', plan)
        report = gate.execute(repository=out, spec=None)
        self.assertTrue(report.passed, [f.message for f in report.failures])
        last = gate.last
        self.assertEqual((last['status'], last['installable'], last['findings']), ('pass', True, []))
        m = last['measured']
        self.assertEqual(m['installability'], [])
        self.assertEqual((m['sw']['state'], m['sw']['controlled']), ('activated', True))
        self.assertEqual((m['offline']['status'], m['offline']['from_service_worker']), (200, True))
        self.assertEqual(m['offline']['snap']['h1'], 'מספרת הדר')
        self.assertEqual(m['manifest']['data']['name'], 'מספרת הדר')
        self.assertEqual(last['cached'], len(plan.last['shell']))       # the shell, and nothing the page asked for
        self.assertEqual(gate._inner.runs, [('pwa-probe', 'browser')])

    def test_a_manifest_the_page_does_not_link_fails(self):
        repo = without(good(), '<link rel="manifest" href="/manifest.webmanifest" data-148ai-pwa>')
        found = codes(repo)
        self.assertIn('PWA_MANIFEST_MISSING', found)
        self.assertIn('PWA_NOT_INSTALLABLE', found)                    # Chromium's own check says it too

    def test_a_server_that_does_not_serve_the_two_files_fails_with_what_the_browser_said(self):
        found = P.judge(measure(P.ensure_pwa(app(routes=False), plan_for())))
        by_code = {f['code']: f['why'] for f in found}
        self.assertIn('PWA_MANIFEST_NOT_SERVED', by_code)
        self.assertIn('not the manifest', by_code['PWA_MANIFEST_NOT_SERVED'])
        self.assertIn('PWA_SW_NOT_ACTIVE', by_code)
        self.assertIn('text/html', by_code['PWA_SW_NOT_ACTIVE'])

    def test_a_worker_that_is_not_registered_fails(self):
        self.assertIn('PWA_SW_NOT_ACTIVE', codes(without(good(), P.REGISTER)))

    def test_offline_that_returns_an_error_fails(self):
        self.assertEqual(codes(with_worker(good(), *OFFLINE_ERROR)), ['PWA_OFFLINE_FAILED'])

    def test_a_worker_that_stores_an_api_answer_fails(self):
        self.assertEqual(codes(with_worker(good(), *CACHES_API)), ['PWA_API_CACHED'])

    def test_an_empty_icon_fails_in_the_browser(self):
        repo = good()
        for size, path in zip(P.ICON_SIZES, P.ICON_PATHS):
            repo[path] = envelope(png((size, size), (190, 24, 93, 255)), 'image/png')
        self.assertEqual(codes(repo), ['PWA_ICON_EMPTY'])

    def test_the_production_preview_smoke_serves_the_icons_like_every_carried_image(self):
        from omni_prod import preview_smoke
        staged, argv = staged_script(good(), 'preview_smoke', preview_smoke._SMOKE)
        result = LocalBrowserSandbox()._run(staged, argv, 'preview-smoke')
        self.assertEqual(result['returncode'], 0, result['stdout'][-1500:])
        self.assertIn('PREVIEW-ASSETS ["148ai-icon-192.png", "148ai-icon-512.png"]', result['stdout'])


@unittest.skipUnless(BROWSER, 'NOT_RUN: no Python Playwright and Chromium here (the browser-python workflow runs it)')
class TheWorkerPathInARealBrowser(unittest.TestCase):
    def test_the_first_server_is_repaired_by_the_gates_words_and_the_build_is_ready_and_installable(self):
        sandbox = LocalBrowserSandbox()
        gateway = _scripted_gateway(app(routes=False), app(routes=True))
        status, final, committed, engine = run_worker(sandbox, gateway, {'OMNI_GATE_PWA': 'block',
                                                                          'OMNI_RELEASE_POLICY': 'shadow'})
        self.assertEqual(status, 'ready', final.get('error_message'))
        self.assertEqual(gateway.roles(), ['architect', 'generator', 'repair'])
        repair = json.loads(gateway.calls[2][1])
        said = ' '.join(f['message'] for f in repair['failures'])
        self.assertIn('PWA_MANIFEST_NOT_SERVED', said)
        self.assertIn(f'GET /{P.MANIFEST_PATH} with the bytes of the file {P.MANIFEST_PATH}', said)
        self.assertFalse({f['path'] for f in repair['repository']['files']} & set(P.PLATFORM_FILES))
        evidence = final['evidence_json']['pwa']
        self.assertEqual((evidence['mode'], evidence['last']['status'], evidence['last']['installable']),
                         ('block', 'pass', True))
        self.assertEqual(final['repair_rounds'], 1)
        self.assertIn(('pwa-probe', 'browser'), sandbox.runs)
        for path in P.PLATFORM_FILES:
            self.assertIn(path, committed)


def record() -> None:
    """Write tests/fixtures/pwa_probe_measured.json: the probe's measurement of the good app in this Chromium."""
    if not BROWSER:
        raise SystemExit('no Chromium and Playwright here')
    measured = measure(good())
    FIXTURE.write_text(json.dumps({
        '_source': ('printed by omni_prod/pwa.PROBE in real Chromium (playwright 1.63.0, chromium-1243) on the good app '
                    'of tests/test_pwa_browser.py, 2026-11-26; regenerate with python3 -m tests.test_pwa_browser '
                    '--record. tests/test_pwa.py TheJudge changes it in one place per case.'),
        'measured': measured}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    if sys.argv[1:] == ['--record']:
        record()
    else:
        unittest.main()
