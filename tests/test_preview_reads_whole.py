"""The preview check reads the whole page, script and stylesheet (2026-12-25).

It read the first 200000 bytes of each. The kit of a game grew, the page of a game passed that length, and a picture named after it was never
checked: a missing one passed. The real smoke runs here against the real server the game builder writes (the helpers of test_game_serve).
"""
import unittest

from omni_prod.preview_smoke import READ_BYTES
from tests.test_game_serve import STAGE, WEBP, _free_repo, _page_with, _smoke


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

    def test_a_server_that_never_stops_sending_is_left_and_the_evidence_says_so(self):
        files = _free_repo()
        files['app.py'] = ('import http.server, os\n\n\nclass H(http.server.BaseHTTPRequestHandler):\n    def log_message(self, *a):\n        pass\n\n'
                           "    def do_GET(self):\n        self.send_response(200)\n        self.send_header('Content-Type', 'text/html')\n        self.end_headers()\n"
                           "        try:\n            self.wfile.write(b'<!doctype html><html><body><button>go</button>')\n"
                           "            while True:\n                self.wfile.write(b'x' * 65536)\n        except OSError:\n            pass\n\n\n"
                           "http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), H).serve_forever()\n")
        report, ex = self.smoke(files)
        self.assertTrue(report.passed, [f.message for f in report.failures])          # its size alone stops no build
        self.assertEqual(ex.last_smoke, {'status': 'PASS', 'not_read_whole': [f'GET /: only the first {READ_BYTES} bytes were read and checked']})
        self.assertTrue(ex.last_pages['/'].startswith('<!doctype html>'))


if __name__ == '__main__':
    unittest.main()
