"""The file server of a platform-written game must name the picture types itself (the owner's football game, 2026-12-21).

`PREVIEW-SMOKE GET /assets/148ai-stage-1.webp answered Content-Type 'application/octet-stream', not image/webp`, five repair rounds in a row: the
platform writes app.py (the model cannot change it) and Python 3.11 on `python:3.11-slim` has no /etc/mime.types and no .webp of its own.

The seam rule: these tests run the REAL `omni_prod.preview_smoke` against the REAL app.py the real builders write, in a process that is made to
know nothing about the system's types (`_NO_SYSTEM_TYPES`), with a real webp header. The smoke's gate is not touched: a server that answers
octet-stream is still refused (`test_the_smoke_still_refuses_a_wrong_content_type`).
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

from omni_prod import game_serve
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.game_free import builder as FREE
from omni_prod.game_free import probe as FREE_PROBE
from omni_prod.game_kit import art as ART
from omni_prod.game_kit import builder as KIT
from omni_prod.game_kit import probe as KIT_PROBE
from omni_prod.preview_smoke import PREVIEW_FAILURE_ID, PreviewReadyExecutor

# python:3.11-slim as far as file types go: no /etc/mime.types, and Python 3.11's built-in table has no .webp (3.13 has it).
# `mimetypes.init(files=[])` is NOT enough: init() reads `knownfiles + files`, so the system's files are still read. knownfiles itself is emptied first
# (the nit of the review of #865; `test_the_bootstrap_really_knows_no_system_types` shows it works).
_BOOT = ('import mimetypes\n'
         'mimetypes.knownfiles = []\n'
         'mimetypes.init()\n'
         "for t in (mimetypes.types_map, mimetypes.common_types):\n    t.pop('.webp', None)\n")
_NO_SYSTEM_TYPES = _BOOT + ('import runpy\n'
                            "runpy.run_path('app.py', run_name='__main__')\n")
CODE = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, "
        "init: function (g) {}, update: function (g, dt, i) {}, draw: function (g, c) {} });")
WEBP = 'RIFF\x1e\x00\x00\x00WEBPVP8 ' + 'x' * 22        # a webp header the smoke accepts (RIFF....WEBP); ASCII so a text repository carries it
STAGE = 'assets/148ai-stage-1.webp'
JPG, PNG = 'assets/148ai-hero.jpg', 'assets/148ai-hero.png'


def _address_in_use(output):
    return any(text in output for text in ('Address already in use', 'address already in use', 'EADDRINUSE', 'Errno 98', 'Errno 48'))


def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _Sandbox:
    """execute() passes; _run() really runs argv in a temp copy of the repository (the smoke's script is the real one)."""
    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'ok')

    def _run(self, repository, argv, build_id):
        with tempfile.TemporaryDirectory() as d:
            for path, content in repository.items():
                full = os.path.join(d, path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, 'wb') as f:
                    f.write(content if isinstance(content, bytes) else content.encode('latin-1' if path.endswith(('.webp', '.png', '.jpg')) else 'utf-8'))
            p = subprocess.run(list(argv), cwd=d, capture_output=True, text=True, timeout=90)
            self.last_output = p.stdout + p.stderr           # kept so that a failure can say why the server did not come up
            return {'returncode': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr}


def _free_repo(extra=None, *, no_system_types=True):
    s = FREE.FreeState(build_id='b')
    s.title, s.lang, s.code = 't', 'en', CODE
    files = dict(FREE._files(s))
    return _prepare(files, extra, no_system_types)


def _prepare(files, extra, no_system_types):
    manifest = json.loads(files['.omni/project.json'])
    manifest['port'] = _free_port()
    if no_system_types:
        manifest['start'] = [sys.executable, '-I', '-c', _NO_SYSTEM_TYPES]
    else:
        manifest['start'] = [sys.executable, '-I', 'app.py']
    files['.omni/project.json'] = json.dumps(manifest)
    files.update(extra or {})
    return files


def _smoke(files, sandbox=None):
    """The real smoke on a repository. _free_port() binds port 0, closes the socket and hands the number over: another process
    can take it before the server does (the likely cause of a CI failure of 2026-12-21, not proven: the server's stderr was
    not in the log). Only "address already in use" is retried, at most 3 runs in all, each with a new port; any other failure
    is never retried, and the output of the last run is printed when the smoke fails."""
    sandbox = sandbox or _Sandbox()
    attempts = 0
    while True:
        attempts += 1
        ex = PreviewReadyExecutor(sandbox)
        report = ex.execute(repository=files, spec=None)
        if report.passed or attempts >= 3 or not _address_in_use(getattr(sandbox, 'last_output', '')):
            break
        manifest = json.loads(files['.omni/project.json'])
        manifest['port'] = _free_port()
        files = dict(files, **{'.omni/project.json': json.dumps(manifest)})
    if not report.passed:
        print('SMOKE-OUTPUT', getattr(sandbox, 'last_output', '')[-3000:])
    return report, ex, attempts


def _page_with(files, *names):
    """The game's own page, with the pictures it would show written in (the smoke resolves each reference the way a browser does)."""
    files = dict(files)
    files['index.html'] = files['index.html'].replace('</body>', ''.join(f'<img src="{n}" alt="">' for n in names) + '</body>', 1)
    return files


class TheServedGameKeepsItsPictureTypes(unittest.TestCase):
    def smoke(self, files):
        report, ex, _ = _smoke(files)
        return report, ex

    def test_the_real_smoke_passes_a_webp_stage_in_a_process_without_system_types(self):
        files = _page_with(_free_repo({STAGE: WEBP}), STAGE)
        report, ex = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])
        self.assertEqual(ex.last_smoke, {'status': 'PASS'})

    def test_every_picture_type_the_platform_carries_is_served_with_its_type(self):
        files = _page_with(_free_repo({STAGE: WEBP, JPG: '\xff\xd8\xff\xe0' + 'x' * 16, PNG: '\x89PNG\r\n\x1a\n' + 'x' * 16}), STAGE, JPG, PNG)
        report, _ = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])

    def test_a_game_with_more_than_fifty_pictures_keeps_every_background(self):
        """The owner's game of 2026-12-23: 'references assets/148ai-stage-4.webp but assets/148ai-stage-4.webp is not in the work directory'. The file was there; the smoke
        listed only the first 50 names. A background that really is missing is still refused, and so is a bad file whose name comes after the 50th."""
        stages = [f'assets/148ai-stage-{n}.webp' for n in range(1, 6)]
        many = {f'assets/148ai-motion-role{n:02d}-walk.webp': WEBP for n in range(60)}
        full = _page_with(_free_repo({**many, **{s: WEBP for s in stages}}), *stages)
        report, _ = self.smoke(full)
        self.assertTrue(report.passed, [f.message for f in report.failures])
        missing = {k: v for k, v in full.items() if k != stages[3]}
        report, _ = self.smoke(missing)
        self.assertFalse(report.passed)
        self.assertIn('assets/148ai-stage-4.webp is not in the work directory', report.failures[0].message)
        report, _ = self.smoke({**full, stages[4]: 'not a picture'})
        self.assertFalse(report.passed)
        self.assertIn('assets/148ai-stage-5.webp is not a image/webp file', report.failures[0].message)

    def test_the_smoke_still_refuses_a_wrong_content_type(self):
        # The gate is right and stays as it is: an app that serves the picture as octet-stream is a real defect, not a fixture to wave through.
        files = _page_with(_free_repo({STAGE: WEBP}), STAGE)
        files['app.py'] = ('import http.server, os\n\n\nclass H(http.server.SimpleHTTPRequestHandler):\n    def log_message(self, *a):\n        pass\n\n\n'
                           "os.chdir(os.path.dirname(os.path.abspath(__file__)))\n"
                           "http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), H).serve_forever()\n")
        report, _ = self.smoke(files)
        self.assertFalse(report.passed)
        self.assertEqual(report.failures[0].acceptance_id, PREVIEW_FAILURE_ID)
        self.assertIn("answered Content-Type 'application/octet-stream', not image/webp", report.failures[0].message)

    def test_the_game_kit_writes_the_same_server(self):
        files = KIT._files(KIT_SAMPLE, {}, ART.ArtReport())
        self.assertEqual(files['app.py'], game_serve.SERVER_APP)
        self.assertEqual(_free_repo()['app.py'], game_serve.SERVER_APP)

    def test_the_game_kit_server_serves_a_webp_in_a_process_without_system_types(self):
        files = _page_with(_prepare(dict(KIT._files(KIT_SAMPLE, {}, ART.ArtReport())), {STAGE: WEBP}, True), STAGE)
        report, _ = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])


class TheProbesServeThePicturesTheSameWay(unittest.TestCase):
    """The probes play the game on a server of their own; a picture it served as octet-stream would be a different game from the one deployed."""
    def served_type(self, serve, name):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'assets'))
            open(os.path.join(d, 'index.html'), 'w').write('<html></html>')
            open(os.path.join(d, name), 'wb').write(WEBP.encode('latin-1'))
            server, url = serve(d)
            try:
                with urllib.request.urlopen(url.rsplit('/', 1)[0] + '/' + name, timeout=5) as r:
                    return r.headers.get('Content-Type')
            finally:
                server.shutdown()
                server.server_close()

    def test_both_probes_answer_webp_as_image_webp_without_system_types(self):
        import mimetypes
        names = ('knownfiles', 'suffix_map', 'types_map', 'encodings_map', 'common_types', 'inited', '_db')   # everything init() rebinds (review of #873: `_db` leaked)
        saved = {n: getattr(mimetypes, n) for n in names}
        db_before = mimetypes._db                  # checked on its own below, so a name dropped from `names` cannot hide a leak
        try:
            exec(_BOOT, {})            # the same bootstrap as the app.py process and the sandbox-script driver, so one mutation of it is caught everywhere
            for serve in (FREE_PROBE.serve_dir, KIT_PROBE.serve_game):
                with self.subTest(serve=serve.__module__):
                    self.assertEqual(self.served_type(serve, STAGE), 'image/webp')
        finally:
            for n, v in saved.items():
                setattr(mimetypes, n, v)
        for n, v in saved.items():
            self.assertIs(getattr(mimetypes, n), v, f'mimetypes.{n} was not restored')
        self.assertIs(mimetypes._db, db_before, 'mimetypes._db was not restored')

    def test_the_probes_ship_to_the_sandbox_as_one_file_with_no_package_import(self):
        # 2026-12-21 (PR #865, CI game-kit): probe.py is copied into the browser sandbox alone and run as a script, so `from ..game_serve import ...`
        # died there with "attempted relative import with no known parent package". The table is a copy; this keeps it equal to the module's.
        for probe in (FREE_PROBE, KIT_PROBE):
            with self.subTest(probe=probe.__name__):
                src = probe.sandbox_script()
                self.assertNotRegex(src, r'(?m)^\s*from \.')
                compile(src, 'probe', 'exec')
                self.assertEqual(probe.IMAGE_TYPES, game_serve.IMAGE_TYPES)

    def test_the_bootstrap_really_knows_no_system_types(self):
        # the nit of the review of #865: the first bootstrap, `mimetypes.init(files=[])`, still read /etc/mime.types. A type that only the system files
        # (or the default init) know must be unknown here, and so must .webp.
        probe = 'import mimetypes\nprint(mimetypes.guess_type("a.webp")[0], mimetypes.guess_type("a.mkv")[0])\n'
        plain = subprocess.run([sys.executable, '-I', '-c', 'import mimetypes\nprint(mimetypes.guess_type("a.mkv")[0])'], capture_output=True, text=True)
        bare = subprocess.run([sys.executable, '-I', '-c', _BOOT + probe], capture_output=True, text=True)
        self.assertEqual(bare.stdout.split(), ['None', 'None'], bare.stderr[-500:])
        self.assertNotEqual(plain.stdout.strip(), 'None', 'the check is only meaningful where a plain interpreter knows .mkv')

    def test_each_probe_script_runs_on_its_own_and_serves_a_webp_as_image_webp(self):
        """The sandbox runs sandbox_script() as ONE file with no package around it, and CI's browser jobs are the only place that ran it before
        (they failed on 1d821465 with a relative import). Here the script's text is run exactly so, in a fresh interpreter with no system
        type files and no .webp, without a browser: its server must start and answer a webp as image/webp."""
        driver = (_BOOT + 'import runpy, sys, urllib.request\n'
                  'ns = runpy.run_path(sys.argv[1], run_name="staged_probe")\n'
                  "serve = ns.get('serve_dir') or ns['serve_game']\n"
                  'server, url = serve(sys.argv[2])\n'
                  "print('TYPE', urllib.request.urlopen(url.rsplit('/', 1)[0] + '/assets/148ai-stage-1.webp', timeout=5).headers['Content-Type'])\n"
                  'server.shutdown()\n')
        for probe in (FREE_PROBE, KIT_PROBE):
            with self.subTest(probe=probe.__name__), tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as own:
                os.makedirs(os.path.join(d, 'assets'))
                open(os.path.join(d, 'index.html'), 'w').write('<html></html>')
                open(os.path.join(d, STAGE), 'wb').write(WEBP.encode('latin-1'))
                script = os.path.join(own, 'staged_probe.py')
                open(script, 'w', encoding='utf-8').write(probe.sandbox_script())
                p = subprocess.run([sys.executable, '-I', '-c', driver, script, d], capture_output=True, text=True, timeout=60, cwd=own)
                self.assertIn('TYPE image/webp', p.stdout, p.stderr[-1500:])

    def test_the_picture_types_are_exactly_the_ones_the_smoke_demands(self):
        self.assertEqual(game_serve.IMAGE_TYPES, {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'})
        for ext, mime in game_serve.IMAGE_TYPES.items():
            self.assertIn(f"'{ext}': '{mime}'", game_serve.SERVER_APP)


def _kit_sample():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / 'omni_prod/game_kit/samples'
    return json.loads((root / 'catch.json').read_text(encoding='utf-8')) if (root / 'catch.json').exists() else \
        json.loads(next(root.glob('*.json')).read_text(encoding='utf-8'))


KIT_SAMPLE = _kit_sample()

class TheRetryIsOnlyForAPortTakenByAnotherProcess(unittest.TestCase):
    class _Taken(_Sandbox):
        def __init__(self, outputs):
            self.outputs, self.runs, self.ports = list(outputs), 0, []

        def _run(self, repository, argv, build_id):
            self.runs += 1
            self.ports.append(json.loads(repository['.omni/project.json'])['port'])
            self.last_output = self.outputs.pop(0) if self.outputs else 'OSError: [Errno 98] Address already in use'
            return {'returncode': 1, 'stdout': '', 'stderr': self.last_output}

    def test_a_taken_port_is_retried_with_a_new_port_and_at_most_three_runs(self):
        box = self._Taken([])
        report, _, attempts = _smoke(_free_repo(), box)
        self.assertFalse(report.passed)
        self.assertEqual(attempts, 3)
        self.assertEqual(len(set(box.ports)), 3, box.ports)

    def test_any_other_failure_is_not_retried(self):
        box = self._Taken(['Traceback: NameError: nothing to do with a port'])
        report, _, attempts = _smoke(_free_repo(), box)
        self.assertFalse(report.passed)
        self.assertEqual((attempts, box.runs), (1, 1))


if __name__ == '__main__':
    unittest.main()
