"""Warehouse 137 in a real Chromium: the hero's background video plays where it should, and is never fetched where it
should not be.

The real path: section_library.page() renders the demo law-firm page with ok.mp4 (tests/test_hero_video.py says what the
fixture is); repository_assets.materialize() writes the built repository, carried files as their bytes; the repository's
own fixed server (site_content.render.APP_PY) serves it on 127.0.0.1; Chromium opens it at deviceScaleFactor 1. Every
request the page makes is counted, so "no video on a phone" is a count of zero requests for an .mp4, not a look at the
markup.

  1440 x 900                 the video plays (currentTime advances); the button pauses it (click and keyboard) and plays it
  390 x 844 (a phone)        the poster only: no .mp4 request, no source, no button
  1440, reduced motion       the poster only: no .mp4 request
  1440, Save-Data            the poster only: no .mp4 request

HERO_VIDEO_SHOTS=<dir> also saves the screenshots (deviceScaleFactor 1) as evidence. Runs in browser-python's `site-video`
job, where a skip or an empty run fails."""
from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path

from omni_prod import repository_assets as RA
from omni_prod import section_library as L
from omni_prod.section_library import hero_video as HV
from tests.test_hero_video import CUT, FIX, GOOD, OK, crafted_sps, facts, sample_of, site, video_content

try:
    from playwright.sync_api import sync_playwright
    HAVE_BROWSER = True
except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python's site-video job does
    HAVE_BROWSER = False

SHOTS = os.environ.get('HERO_VIDEO_SHOTS')
STATE = """() => { const v = document.querySelector('video[data-hero-video]'), b = document.querySelector('.hero-video-toggle');
  const r = b.getBoundingClientRect(), h = document.getElementById('top').getBoundingClientRect();
  return {time: v.currentTime, paused: v.paused, src: v.currentSrc, ready: v.readyState, hidden: b.hidden,
          shown: r.width > 0 && r.height > 0 && getComputedStyle(b).display !== 'none', label: b.getAttribute('aria-label'),
          button_x: r.left + r.width / 2, hero_x: h.left + h.width / 2, w: r.width, h: r.height,
          poster: document.querySelector('.hero-img').naturalWidth}; }"""

LOOP = 4.0                   # ok.mp4's length: the video loops, so 3.9 s -> 0.4 s is an advance of 0.5 s


def advanced(before: float, after: float) -> float:
    """Seconds the looping video moved forward between two readings less than one loop apart."""
    return (after - before) % LOOP


def junk_slices() -> bytes:
    """A canonical 1280x720 container (the platform's layout, accepted by the gate) whose samples are slice NAL units of junk: it
    opens, and the decoder cannot decode a frame of it."""
    junk = sample_of(b'\x65\x88' + bytes(range(256)) * 4)       # 0x88: first_mb_in_slice 0, slice_type 7 (I): a slice the gate can read
    data = HV.write(facts(24, sps=crafted_sps(mbs=(80, 45)), sizes=[len(junk)] * 24, payload=junk * 24))
    HV.check(data)
    return data


def launch(p):
    exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
    if not exe and Path('/opt/pw-browsers/chromium').exists():
        exe = '/opt/pw-browsers/chromium'
    kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
    if exe:
        kw['executable_path'] = exe
    return p.chromium.launch(**kw)


class TheVideoInARealBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        c, contract, carried, poster = video_content()
        cls.html, _ = L.page(c, contract)
        cls.tmp = tempfile.TemporaryDirectory()
        RA.materialize(Path(cls.tmp.name), site(cls.html, carried, poster))
        import importlib.util
        spec = importlib.util.spec_from_file_location('site_app_video_browser', Path(cls.tmp.name) / 'app.py')
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        cls.server = app.make_server(0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}/'
        cls.pw = sync_playwright().start()
        cls.browser = launch(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def open(self, width: int, height: int, *, reduced: bool = False, save_data: bool = False, settle_ms: int = 1500,
             broken: bool = False):
        """(page, context, the .mp4 requests): the site opened at this size, waited on until the network is idle."""
        ctx = self.browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=1,
                                       reduced_motion='reduce' if reduced else 'no-preference')
        # the fonts are Google's: the test runs without the network, so they are answered empty, never waited for
        ctx.route('**/fonts.g*/**', lambda route: route.fulfill(status=200, body=''))
        if broken:       # the server's file is answered with a file the gate accepts (its layout) whose slices no decoder can read
            ctx.route('**/*.mp4', lambda route: route.fulfill(status=200, content_type='video/mp4', body=junk_slices()))
        if save_data:
            ctx.add_init_script("Object.defineProperty(navigator, 'connection', {value: {saveData: true}, configurable: true});")
        mp4 = []
        page = ctx.new_page()
        page.on('request', lambda r: mp4.append(r.url) if '.mp4' in r.url else None)
        page.goto(self.base, wait_until='load')
        page.wait_for_timeout(settle_ms)
        return page, ctx, mp4

    def shot(self, page, name: str) -> None:
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(SHOTS) / f'{name}.png'))

    def test_the_page_stays_inside_the_cut(self):
        self.assertLess(len(self.html), CUT)

    def test_on_a_desktop_the_video_plays_and_the_button_pauses_and_plays_it_by_mouse_and_keyboard(self):
        page, ctx, mp4 = self.open(1440, 900)
        try:
            page.wait_for_function("() => document.querySelector('video[data-hero-video]').currentTime > 0.3", timeout=10_000)
            first = page.evaluate(STATE)
            page.wait_for_timeout(700)
            later = page.evaluate(STATE)
            self.assertGreater(advanced(first['time'], later['time']), 0.2, 'the video does not advance')
            self.assertFalse(later['paused'])
            self.assertTrue(later['src'].endswith('/assets/148ai-video-1.mp4'), later['src'])
            self.assertGreaterEqual(len(mp4), 1)
            # the gate's numbers are the player's: Chromium measures the file the gate measured (the whole point of a canonical layout)
            facts_of_file = HV.probe(OK)
            media = page.evaluate("() => { const v = document.querySelector('video[data-hero-video]'); "
                                  "return {duration: v.duration, w: v.videoWidth, h: v.videoHeight}; }")
            self.assertAlmostEqual(media['duration'], facts_of_file['seconds'], delta=0.01, msg=media)
            self.assertEqual((media['w'], media['h']), (facts_of_file['width'], facts_of_file['height']), media)
            self.assertTrue(later['shown'] and not later['hidden'], later)
            self.assertGreaterEqual(min(later['w'], later['h']), 44)                  # a 44px target
            self.assertEqual(later['label'], HV.LABELS['he']['pause'])
            self.assertLess(later['button_x'], later['hero_x'], 'right-to-left: the inline end is the left')
            self.shot(page, 'desktop-1440-playing')
            page.click('.hero-video-toggle')                                          # the mouse
            stopped = page.evaluate(STATE)
            self.assertTrue(stopped['paused'])
            self.assertEqual(stopped['label'], HV.LABELS['he']['play'])
            page.wait_for_timeout(500)
            self.assertEqual(page.evaluate(STATE)['time'], stopped['time'], 'paused, yet the video moved')
            self.shot(page, 'desktop-1440-paused')
            page.focus('.hero-video-toggle')                                          # the keyboard
            page.keyboard.press('Enter')
            page.wait_for_timeout(500)
            again = page.evaluate(STATE)
            self.assertFalse(again['paused'])
            self.assertGreater(advanced(stopped['time'], again['time']), 0.2, 'resumed, yet the video did not move')
            self.assertEqual(again['label'], HV.LABELS['he']['pause'])
            page.keyboard.press('Space')
            self.assertTrue(page.evaluate(STATE)['paused'])
            outline = page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle")
            self.assertNotEqual(outline, 'none', 'the focused button shows no focus ring')
        finally:
            ctx.close()

    def assertPosterOnly(self, page, mp4, what: str):
        state = page.evaluate(STATE)
        self.assertEqual(mp4, [], f'{what}: the video was requested')
        self.assertEqual(state['src'], '', what)
        self.assertEqual(state['time'], 0, what)
        self.assertTrue(state['hidden'] and not state['shown'], f'{what}: a button for a video that is not there')
        self.assertGreater(state['poster'], 0, f'{what}: the poster picture did not load')

    def test_on_a_390_phone_only_the_poster_is_shown_and_no_video_is_fetched(self):
        page, ctx, mp4 = self.open(390, 844)
        try:
            self.assertPosterOnly(page, mp4, 'phone 390')
            self.shot(page, 'phone-390-poster')
        finally:
            ctx.close()

    def test_with_reduced_motion_only_the_poster_is_shown_and_no_video_is_fetched(self):
        page, ctx, mp4 = self.open(1440, 900, reduced=True)
        try:
            self.assertPosterOnly(page, mp4, 'reduced motion')
            self.shot(page, 'desktop-1440-reduced-motion-poster')
        finally:
            ctx.close()

    def test_with_save_data_only_the_poster_is_shown_and_no_video_is_fetched(self):
        page, ctx, mp4 = self.open(1440, 900, save_data=True)
        try:
            self.assertPosterOnly(page, mp4, 'Save-Data')
        finally:
            ctx.close()

    def test_a_visitor_who_switches_to_reduced_motion_while_it_plays_stops_the_video(self):
        """Review 2 (S-C): the page's matchMedia change listener. The video plays at 1440; the visitor then asks for reduced
        motion (emulate_media, as the operating system's switch does): the video is paused, its time stops, the button says
        "play". Switching back does not restart it by itself: the visitor's button does."""
        page, ctx, mp4 = self.open(1440, 900)
        try:
            page.wait_for_function("() => document.querySelector('video[data-hero-video]').currentTime > 0.3", timeout=10_000)
            self.assertFalse(page.evaluate(STATE)['paused'])
            page.emulate_media(reduced_motion='reduce')
            page.wait_for_function("() => document.querySelector('video[data-hero-video]').paused", timeout=5_000)
            stopped = page.evaluate(STATE)
            self.assertEqual(stopped['label'], HV.LABELS['he']['play'])
            page.wait_for_timeout(600)
            self.assertEqual(page.evaluate(STATE)['time'], stopped['time'], 'asked for reduced motion, yet the video moved')
            page.emulate_media(reduced_motion='no-preference')
            page.wait_for_timeout(400)
            self.assertTrue(page.evaluate(STATE)['paused'], 'switching back restarted it without the visitor')
        finally:
            ctx.close()

    def test_every_accepted_fixture_is_drawn_at_the_size_the_gate_reports(self):
        # round 6 (F1): the gate's width and height are Chromium's videoWidth and videoHeight for every file the gate accepts,
        # the cropped ones included (a coded 336x192 picture cropped to 322x182, a coded 1280x720 one to 1278x718)
        ctx = self.browser.new_context(viewport={'width': 800, 'height': 600})
        files = {f'/{name}.mp4': (FIX / f'{name}.mp4').read_bytes() for name in GOOD}
        ctx.route('http://hv.test/**', lambda route: route.fulfill(
            status=200, content_type='video/mp4' if route.request.url.endswith('.mp4') else 'text/html',
            body=files.get(route.request.url.removeprefix('http://hv.test'), b'<!doctype html><title>v</title>')))
        try:
            page = ctx.new_page()
            page.goto('http://hv.test/')
            for name in GOOD:
                meta = HV.probe(files[f'/{name}.mp4'])
                got = page.evaluate("""(src) => new Promise(res => { const v = document.createElement('video'); v.muted = true;
                    v.onloadedmetadata = () => res({w: v.videoWidth, h: v.videoHeight, d: v.duration});
                    v.onerror = () => res({error: String(v.error && v.error.message)}); v.src = src; document.body.appendChild(v);
                    setTimeout(() => res({error: 'timeout'}), 8000); })""", f'/{name}.mp4')
                with self.subTest(name):
                    self.assertNotIn('error', got, got)
                    self.assertEqual((got['w'], got['h']), (meta['width'], meta['height']), got)
                    self.assertAlmostEqual(got['d'], meta['seconds'], delta=0.01, msg=got)
        finally:
            ctx.close()

    def test_a_file_the_browser_cannot_play_hides_the_button_and_leaves_the_poster(self):
        """Review 3 (N2): the page's error listeners (on the video, in the capture phase, and on its source). The script
        showed the button before the video had loaded; a file that fails to load must not leave a button for nothing."""
        page, ctx, mp4 = self.open(1440, 900, broken=True)
        try:
            state = page.evaluate(STATE)
            self.assertGreaterEqual(len(mp4), 1, 'the video was not even requested')
            self.assertTrue(state['hidden'] and not state['shown'], f'a button for a video that did not load: {state}')
            self.assertEqual(state['time'], 0, 'a file that did not load moved')
            self.assertGreater(state['poster'], 0, 'the poster is not there')
        finally:
            ctx.close()


if not HAVE_BROWSER:      # v24-ci installs no Python playwright: nothing is collected there; `site-video` has it and fails on an empty run
    del TheVideoInARealBrowser

if __name__ == '__main__':
    unittest.main()
