"""The preview check reads the whole page, script and stylesheet (2026-12-25).

It read the first 200000 bytes of each. The kit of a game grew, the page of a game passed that length, and a picture named after it was never
checked: a missing one passed. The real smoke runs here against the real server the game builder writes (the helpers of test_game_serve).
"""
import time
import unittest
from unittest import mock

from omni_prod import preview_smoke
from omni_prod.preview_smoke import READ_BYTES
from tests.test_game_serve import JPG, STAGE, WEBP, _free_repo, _page_with, _smoke


class ThePreviewReadsTheWholePage(unittest.TestCase):
    def smoke(self, files):
        report, ex, _ = _smoke(files)
        return report, ex

    def test_a_missing_picture_is_found_wherever_the_page_names_it(self):
        """2026-12-25: the smoke read the first 200000 bytes of the page. A game's page had grown to 205786, and a picture named after them was
        never checked."""
        for at in (200_000, 400_000, 1_000_000):
            files = _free_repo({STAGE: WEBP})
            files['index.html'] = files['index.html'].replace('</body>', '<!--' + 'x' * at + '--></body>', 1)
            files = _page_with(files, STAGE, 'assets/148ai-stage-2.webp')
            with self.subTest(at=at):
                self.assertGreater(files['index.html'].index(STAGE), at)
                report, _ = self.smoke(files)
                self.assertFalse(report.passed)
                self.assertIn('assets/148ai-stage-2.webp is not in the work directory', report.failures[0].message)
                report, ex = self.smoke({**files, 'assets/148ai-stage-2.webp': WEBP})
                self.assertTrue(report.passed, [f.message for f in report.failures])
                self.assertEqual(ex.last_smoke, {'status': 'PASS'})

    def test_a_missing_picture_is_found_wherever_a_stylesheet_names_it(self):
        for at in (200_000, 400_000):
            files = _free_repo({STAGE: WEBP, 'look.css': '/*' + 'x' * at + '*/ body { background: url(assets/148ai-stage-2.webp) }'})
            files['index.html'] = files['index.html'].replace('</head>', '<link rel="stylesheet" href="look.css"></head>', 1)
            with self.subTest(at=at):
                self.assertIn('href="look.css"', files['index.html'])
                report, _ = self.smoke(files)
                self.assertFalse(report.passed)
                self.assertIn('assets/148ai-stage-2.webp is not in the work directory', report.failures[0].message)
                report, _ = self.smoke({**files, 'assets/148ai-stage-2.webp': WEBP})
                self.assertTrue(report.passed, [f.message for f in report.failures])

    def test_every_picture_a_page_names_is_checked_not_the_first_fifty(self):
        names = [f'assets/148ai-prop-{n}.webp' for n in range(1, 61)]
        files = _page_with(_free_repo({n: WEBP for n in names[:-1]}), *names)
        report, _ = self.smoke(files)
        self.assertFalse(report.passed)
        self.assertIn('assets/148ai-prop-60.webp is not in the work directory', report.failures[0].message)

    def test_a_long_script_that_makes_the_controls_at_its_end_is_not_a_placeholder(self):
        files = _free_repo({'app.js': '/*' + 'x' * 250_000 + "*/ document.body.appendChild(document.createElement('button'));"})
        files['index.html'] = '<!doctype html><html><head><title>t</title></head><body><script src="app.js"></script></body></html>'
        report, _ = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])

    def served_by(self, page, then, files=None):
        """A game's repository whose server sends `page` and then does `then` (python, with `send(bytes)`); every other path is a file."""
        repo = _free_repo(files)
        repo['app.py'] = ('import http.server, os, time\n\n\nclass H(http.server.SimpleHTTPRequestHandler):\n    def log_message(self, *a):\n        pass\n\n'
                          "    def do_GET(self):\n"
                          "        if self.path == '/no-length.js':\n            self.send_response(200)\n            self.end_headers()\n            self.wfile.write(b'var a;')\n            return\n"
                          "        if self.path != '/':\n            return super().do_GET()\n"
                          "        self.send_response(200)\n        self.send_header('Content-Type', 'text/html')\n        self.end_headers()\n"
                          "        def send(data):\n            self.wfile.write(data)\n            self.wfile.flush()\n"
                          f"        try:\n            send({page!r})\n            {then}\n        except OSError:\n            pass\n\n\n"
                          "http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), H).serve_forever()\n")
        return repo

    LONG = b'<!doctype html><html><body><button>go</button>' + b'x' * 205_000

    def test_a_server_that_never_stops_sending_is_left_and_the_evidence_says_so(self):
        report, ex = self.smoke(self.served_by(self.LONG, "while True: send(b'x' * 65536)"))
        self.assertTrue(report.passed, [f.message for f in report.failures])          # its size alone stops no build
        (note,) = ex.last_smoke['not_read_whole']
        self.assertRegex(note, r'^GET /: only the first \d+ bytes were read and checked \(it did not end\)$')
        read = int(note.split('first ')[1].split()[0])
        self.assertTrue(READ_BYTES <= read < READ_BYTES + 300_000, read)
        self.assertTrue(ex.last_pages['/'].startswith('<!doctype html>'))

    def test_the_script_of_a_page_that_never_ends_is_still_read(self):
        page = b'<!doctype html><html><body><script src="app.js"></script>'
        report, ex = self.smoke(self.served_by(page, "while True: send(b'x' * 65536)", {'app.js': "document.createElement('button');"}))
        self.assertTrue(report.passed, [f.message for f in report.failures])
        self.assertEqual(len(ex.last_smoke['not_read_whole']), 1)

    def test_a_page_that_goes_silent_after_it_was_sent_is_checked_as_it_came(self):
        report, ex = self.smoke(self.served_by(self.LONG, 'time.sleep(60)'))
        self.assertTrue(report.passed, [f.message for f in report.failures])
        self.assertEqual(ex.last_smoke['not_read_whole'], [f'GET /: only the first {len(self.LONG)} bytes were read and checked (timed out)'])

    def test_a_page_that_drips_is_left_after_the_time_of_the_check(self):
        with mock.patch.object(preview_smoke, '_SMOKE', preview_smoke._SMOKE.replace(f'"seconds": {preview_smoke.SMOKE_SECONDS}}}', '"seconds": 2}', 1)):
            self.assertIn('"seconds": 2}', preview_smoke._SMOKE)
            page = self.LONG.replace(b'<body>', b'<body><script src="app.js"></script>')
            report, ex = self.smoke(self.served_by(page, "for _ in range(12): send(b'x'); time.sleep(1)", {'app.js': '/*' + 'x' * 250_000 + '*/'}))
        self.assertTrue(report.passed, [f.message for f in report.failures])
        page_note, script_note = ex.last_smoke['not_read_whole']
        self.assertRegex(page_note, r'^GET /: .*\(it was sent too slowly\)$')
        self.assertEqual(script_note, 'app.js: only the first 200000 bytes were read and checked (it was sent too slowly)')       # one time for all of them

    def test_a_short_script_read_after_the_time_was_spent_was_read_whole(self):
        page = self.LONG.replace(b'<body>', b'<body><script src="no-length.js"></script>')
        with mock.patch.object(preview_smoke, '_SMOKE', preview_smoke._SMOKE.replace(f'"seconds": {preview_smoke.SMOKE_SECONDS}}}', '"seconds": 1}', 1)):
            _, ex = self.smoke(self.served_by(page, "for _ in range(12): send(b'x'); time.sleep(1)"))
        self.assertEqual([n.split(':')[0] for n in ex.last_smoke['not_read_whole']], ['GET /'])

    def test_the_verdict_stays_first_when_the_server_talks_and_a_note_is_added(self):
        page = self.LONG.replace(b'<body>', b'<body><img src="assets/148ai-stage-2.webp">')
        files = self.served_by(page, "print('noise ' * 2000, flush=True); time.sleep(60)", {JPG: '\xff\xd8\xff\xe0' + 'x' * 16})
        report, _ = self.smoke(files)
        self.assertFalse(report.passed)
        self.assertIn('assets/148ai-stage-2.webp is not in the work directory', report.failures[0].message)
        self.assertIn('PREVIEW-CUT GET /', report.build_log)

    def test_a_page_whose_script_stands_in_a_comment_is_still_a_page(self):
        """The text that counts as visible is counted as it was: this page passed before 2026-12-25."""
        files = _free_repo()
        files['index.html'] = '<!doctype html><html><body><h1>Hi</h1><p>short</p><!-- <script>' + 'var a = 1; ' * 60 + '</script> --></body></html>'
        report, _ = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])

    LINKS = ''.join(f'<link rel="preload" href="font{n}.woff2">' for n in range(6))

    def test_a_missing_picture_is_found_in_the_last_of_many_stylesheets(self):
        for head in (''.join(f'<link rel="stylesheet" href="s{n}.css">' for n in range(1, 10)), self.LINKS + '<link rel="stylesheet" href="s9.css">'):
            files = _free_repo({STAGE: WEBP, **{f's{n}.css': 'p { margin: 0 }' for n in range(1, 9)}, 's9.css': 'body { background: url(assets/148ai-stage-2.webp) }'})
            files['index.html'] = files['index.html'].replace('</head>', head + '</head>', 1)
            with self.subTest(head=head[:40]):
                report, _ = self.smoke(files)
                self.assertFalse(report.passed)
                self.assertIn('assets/148ai-stage-2.webp is not in the work directory', report.failures[0].message)
                report, _ = self.smoke({**files, 'assets/148ai-stage-2.webp': WEBP})
                self.assertTrue(report.passed, [f.message for f in report.failures])

    def test_a_page_whose_controls_are_made_by_its_seventh_file_is_not_a_placeholder(self):
        files = _free_repo({'app.js': "document.body.appendChild(document.createElement('button')); // " + 'x' * 400})
        files['index.html'] = f'<!doctype html><html><head>{self.LINKS}</head><body><script src="app.js"></script></body></html>'
        report, ex = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])
        self.assertEqual(ex.last_pages['assets'], '')            # what the reviewers are given stays the first six files

    def test_the_files_after_the_sixth_are_left_when_the_time_is_spent_and_the_evidence_says_so(self):
        page = self.LONG.replace(b'<body>', b'<body>' + self.LINKS.encode() + b'<script src="a.js"></script><script src="b.js"></script>')
        with mock.patch.object(preview_smoke, '_SMOKE', preview_smoke._SMOKE.replace(f'"seconds": {preview_smoke.SMOKE_SECONDS}}}', '"seconds": 1}', 1)):
            report, ex = self.smoke(self.served_by(page, "for _ in range(12): send(b'x'); time.sleep(1)", {'a.js': '1', 'b.js': '2'}))
        self.assertTrue(report.passed, [f.message for f in report.failures])
        self.assertEqual(ex.last_smoke['not_read_whole'][1:], ['a.js and the scripts and stylesheets after it were not read (the time or the size of the check was spent)'])

    def test_late_files_that_come_slowly_take_the_time_of_the_check_and_no_more(self):
        """2026-12-26: a page of twenty slow scripts, or whose seventh script drips, passed before every file was read; it must still pass, in time."""
        slow = """
class Slow(H):
    def do_GET(self):
        if self.path.startswith('/slow'):
            time.sleep(1)
        if self.path == '/drip.js':
            self.send_response(200); self.end_headers()
            try:
                for _ in range(25):
                    self.wfile.write(b'x'); self.wfile.flush(); time.sleep(1)
            except OSError:
                pass
            return
        super().do_GET()


http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), Slow).serve_forever()
"""
        for refs, left in ((''.join(f'<script src="slow{n}.js"></script>' for n in range(20)), 'slow'), ('<script src="drip.js"></script><script src="b.js"></script>', 'b.js')):
            page = b'<!doctype html><html><body><button>go</button>' + (self.LINKS + refs).encode() + b'x' * 400
            files = self.served_by(page, 'pass', {**{f'slow{n}.js': '1' for n in range(20)}, 'b.js': '2'})
            files['app.py'] = files['app.py'].split('http.server.ThreadingHTTPServer')[0].rstrip() + '\n\n' + slow
            with self.subTest(left=left), mock.patch.object(preview_smoke, '_SMOKE', preview_smoke._SMOKE.replace(f'"seconds": {preview_smoke.SMOKE_SECONDS}}}', '"seconds": 3}', 1)):
                began = time.monotonic()
                report, ex = self.smoke(files)
                self.assertLess(time.monotonic() - began, 14)
                self.assertTrue(report.passed, [f.message for f in report.failures])
                self.assertRegex(ex.last_smoke['not_read_whole'][-1], '^' + left + r'.* after it were not read ')

    def test_a_server_that_writes_a_line_for_each_of_many_files_still_answers(self):
        """The server's output went to a pipe that nobody read: after 64 KB of it the server stopped, and a picture was said to be missing."""
        page = '<!doctype html><html><body><button>go</button><img src="' + STAGE + '">' + ''.join(f'<script src="missing{n}.js"></script>' for n in range(400)) + 'x' * 400
        files = self.served_by(page.encode(), 'pass', {STAGE: WEBP})
        quiet = 'def log_message(self, *a):\n        pass\n'
        self.assertIn(quiet, files['app.py'])
        files['app.py'] = files['app.py'].replace(quiet, "extensions_map = {'.webp': 'image/webp', '': 'text/plain'}\n\n    def log_message(self, *a):\n        print('x' * 400, flush=True)\n", 1)
        report, _ = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])

    def test_a_server_that_never_stops_writing_is_checked_as_any_other(self):
        flood = ("import sys, threading\n\n\ndef flood():\n    while True:\n        sys.stdout.write('x' * 1000000)\n\n\n"
                 "threading.Thread(target=flood, daemon=True).start()\nhttp.server.ThreadingHTTPServer")
        files = self.served_by(self.LONG, 'time.sleep(1)')
        files['app.py'] = files['app.py'].replace('http.server.ThreadingHTTPServer', flood, 1)
        report, ex = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])
        self.assertTrue(ex.last_pages['/'].startswith('<!doctype html>'))


if __name__ == '__main__':
    unittest.main()
