"""What the owner's `polish` flag changes on the screen, played in a real Chromium (audit docs/work/game-quality-audit.md, findings 1 and 4).

 - held upright, a phone shows the 960x540 world at 0.41x, so the 22-unit HUD was 8.9 px tall. With `polish` the HUD plate and its words
   are drawn so the words are at least 14 physical px; without it nothing changes.
 - the runner's obstacle and ground images were made and never drawn (`__game.art().drawn` said 0 and 0). With `polish` they are drawn.
Drawing only: the simulation, its hash and the solver do not read either. Mutations: tests/negative_controls/game_quality.json (browser).
Runs in browser-python's `game-kit` job, where a skip fails (v24-ci has no Chromium).
"""
from __future__ import annotations

import functools
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path

from omni_prod.game_kit import art as ART
from omni_prod.game_kit.assemble import build_html

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover
    HAVE_BROWSER = False

ROOT = Path(__file__).resolve().parents[1]
RUNNER = json.loads((ROOT / 'omni_prod/game_kit/samples/runner.json').read_text(encoding='utf-8'))
PHONE_UPRIGHT = {'width': 390, 'height': 844}


def site(polish: bool):
    """The runner with its procedural art written as files next to its page, as the builder's repository has them, served from
    127.0.0.1 (a file:// page taints its canvas, and the test reads pixels). Returns (url, server)."""
    d, images, _ = ART.attach(json.loads(json.dumps(RUNNER)))
    if polish:
        d['polish'] = True
    root = Path(tempfile.mkdtemp(prefix='gq-'))
    (root / 'assets').mkdir()
    for path, (data, _mime) in images.items():
        (root / path).write_bytes(data)
    (root / 'index.html').write_text(build_html(d), encoding='utf-8')

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{server.server_address[1]}/index.html', server


@unittest.skipUnless(HAVE_BROWSER, 'no browser on this machine')
class ThePolishedGameOnAPhoneHeldUpright(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def play(self, polish: bool, viewport, wait_ms=0):
        ctx = self.browser.new_context(viewport=viewport, has_touch=True, is_mobile=True, device_scale_factor=1)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        url, server = site(polish)
        page.goto(url)
        page.click('#screen-btn')
        page.wait_for_timeout(wait_ms or 300)
        got = page.evaluate("""() => { const g = window.__game, c = document.getElementById('game'), s = Math.min(innerWidth / 960, innerHeight / 540);
            const oy = (innerHeight - 540 * s) / 2, ox = (innerWidth - 960 * s) / 2, ctx = c.getContext('2d');
            const lum = y => { const d = ctx.getImageData(Math.round(ox + 40 * s), Math.round(oy + y * s), 1, 1).data; return d[0] + d[1] + d[2]; };
            return { k: g.hudScale(), s: s, art: g.art(), inside: lum(65), below: lum(85), status: g.state().status }; }""")
        ctx.close()
        server.shutdown()
        self.assertEqual(errors, [])
        return got

    def test_the_hud_words_are_at_least_14_px_on_a_phone_held_upright(self):
        got = self.play(True, PHONE_UPRIGHT)
        self.assertGreaterEqual(got['k'] * 22 * got['s'], 13.99)
        self.assertLessEqual(got['k'], 2)

    def test_the_hud_plate_is_really_drawn_taller_not_only_reported(self):
        on, off = self.play(True, PHONE_UPRIGHT), self.play(False, PHONE_UPRIGHT)
        self.assertGreater(on['below'] - on['inside'], 20, 'at y=65 the polished plate is still there: the pixel is darker than the sky below it')
        self.assertLess(abs(off['below'] - off['inside']), 12, 'without polish the plate has ended by y=65')

    def test_without_polish_the_hud_is_what_it_was(self):
        got = self.play(False, PHONE_UPRIGHT)
        self.assertEqual(got['k'], 1)

    def test_a_computer_and_a_phone_on_its_side_are_unchanged_by_polish(self):
        for vp in ({'width': 1280, 'height': 800}, {'width': 844, 'height': 390}):
            self.assertEqual(self.play(True, vp)['k'], 1, vp)

    def test_the_runner_draws_its_own_obstacle_and_ground_images(self):
        on = self.play(True, {'width': 1280, 'height': 800}, wait_ms=3500)
        self.assertEqual(on['status'], 'playing')
        self.assertGreater(on['art']['drawn']['enemy'], 0, on['art'])
        self.assertGreater(on['art']['drawn']['ground'], 0, on['art'])

    def test_without_polish_the_runner_draws_neither_as_before(self):
        off = self.play(False, {'width': 1280, 'height': 800}, wait_ms=3500)
        self.assertEqual(off['art']['drawn']['enemy'], 0)
        self.assertEqual(off['art']['drawn']['ground'], 0)


if __name__ == '__main__':
    unittest.main()
