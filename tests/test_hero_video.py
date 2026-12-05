"""Warehouse 137 (the owner, 2026-12-04, inbox/011 order 3): the hero's background video, without a browser.

The real path: section_library.page() renders the owner's law-firm demo content with the video that hero_video.carry made
from a real MP4 (tests/fixtures/hero_video, synthetic gradients made locally with ffmpeg 6.1.1: no third-party footage);
repository_assets carries the file and materialize() writes its bytes; the repository's own fixed server (render.APP_PY)
serves it; the blocking gates (G3, G4, G5), the G-APPLE static check and the 45,000-character cut judge the page. The
browser half (it plays, it pauses, a phone and reduced motion fetch nothing) is tests/test_hero_video_browser.py.

Fixture facts, measured with ffprobe 6.1.1 when they were made (2026-12-04):
  ok.mp4     h264 1280x720 4.000 s   64,456 bytes   (the page's video)
  long.mp4   h264  160x90 11.000 s                   (over 10 s)
  big.mp4    h264 1920x1080 1.000 s                  (over 720p)
  mpeg4.mp4  mpeg4 320x180 1.000 s                   (not H.264)
  poster.jpg the first frame of ok.mp4
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import re
import struct
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from omni_prod import repository_assets as RA
from omni_prod import section_library as L
from omni_prod.g_apple import contract as C
from omni_prod.g_apple import static
from omni_prod.section_library import demo_law_firm as D
from omni_prod.section_library import hero_video as HV
from omni_prod.site_content import render as R
from omni_prod.skill_units import gate as G

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / 'tests' / 'fixtures' / 'hero_video'
CUT = 45_000
OK = (FIX / 'ok.mp4').read_bytes()
POSTER = (FIX / 'poster.jpg').read_bytes()


def free_box(n: int) -> bytes:
    """A valid MP4 'free' box of n bytes (n >= 8): padding a file to an exact size keeps it a readable MP4."""
    return struct.pack('>I4s', n, b'free') + b'\x00' * (n - 8)


def video_content(script_dir: str = 'rtl', **extra) -> tuple[dict, dict, RA.CarriedImage, RA.CarriedImage]:
    """(content, contract, the video's carried file, the poster's carried file): the demo page with ok.mp4 behind its hero."""
    carried, video = HV.carry(OK)
    poster = RA.CarriedImage('148ai-asset://upload/1', RA.asset_path('upload', 1, 'image/jpeg'), POSTER, 'image/jpeg')
    c = copy.deepcopy(D.CONTENT)
    c['hero']['image'] = {'src': poster.path, 'alt': 'שיפוע של כחול וזהב', 'width': 1280, 'height': 720}
    c['hero']['video'] = video
    c.update(extra)
    return c, C.build(D.BRIEF_DESIGN), carried, poster


def site(html: str, *carried) -> dict:
    """The built repository: the fixed server, the page and the carried files (envelopes)."""
    repo = {'app.py': R.APP_PY, 'public/index.html': html}
    for f in carried:
        repo[f.path] = f.envelope
    return repo


class TheLimits(unittest.TestCase):
    def test_the_fixture_is_read_from_its_own_boxes_as_ffprobe_read_it(self):
        self.assertEqual(HV.probe(OK), {'seconds': 4.0, 'width': 1280, 'height': 720, 'codec': 'avc1'})
        self.assertEqual(HV.check(OK)['bytes'], 64_456)
        self.assertEqual(HV.check(OK)['sha256'], hashlib.sha256(OK).hexdigest())
        self.assertEqual(HV.probe((FIX / 'big.mp4').read_bytes())['width'], 1920)
        self.assertEqual(HV.probe((FIX / 'long.mp4').read_bytes())['seconds'], 11.0)
        self.assertEqual(HV.probe((FIX / 'mpeg4.mp4').read_bytes())['codec'], 'mp4v')

    def assertRefused(self, data: bytes, code: str):
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check(data)
        self.assertEqual(caught.exception.code, code)
        self.assertTrue(caught.exception.reason and caught.exception.reason_he)
        return caught.exception

    def test_a_file_over_2_mb_is_refused_and_one_of_exactly_2_mb_is_not(self):
        exact = OK + free_box(HV.MAX_BYTES - len(OK))
        self.assertEqual(len(exact), 2_000_000)
        self.assertEqual(HV.check(exact)['bytes'], 2_000_000)
        refused = self.assertRefused(exact + free_box(8), 'too_large')
        self.assertIn('2,000,008 bytes is over the limit of 2,000,000', refused.reason)
        self.assertIn('2 MB', refused.reason_he)
        meta = dict(HV.check(OK), bytes=2_000_001, src='assets/148ai-video-1.mp4')
        with self.assertRaises(HV.VideoRefused):
            HV.within(meta)            # the page's own facts are held to the same limit

    def test_a_video_over_10_seconds_is_refused_with_its_length(self):
        refused = self.assertRefused((FIX / 'long.mp4').read_bytes(), 'too_long')
        self.assertIn('11.0 s is over the limit of 10 s', refused.reason)

    def test_a_video_over_720p_is_refused_with_its_size(self):
        refused = self.assertRefused((FIX / 'big.mp4').read_bytes(), 'too_big_resolution')
        self.assertIn('1920x1080 is over 720p', refused.reason)

    def test_a_video_that_is_not_h264_is_refused(self):
        self.assertRefused((FIX / 'mpeg4.mp4').read_bytes(), 'not_h264')

    def test_a_file_that_is_not_an_mp4_or_cannot_be_read_is_refused_never_dropped(self):
        self.assertRefused(POSTER, 'not_mp4')
        self.assertRefused(b'', 'empty')
        self.assertRefused(OK[:200], 'unreadable')
        at = OK.index(b'moov') - 4                        # the moov box says it runs past the end of the file
        self.assertRefused(OK[:at] + struct.pack('>I', len(OK)) + OK[at + 4:], 'unreadable')


def _box_span(data: bytes, kind: bytes) -> tuple[int, int]:
    """(start, end) of the first box of that type in a file made of a few levels of boxes (found by its name)."""
    at = data.index(kind) - 4
    return at, at + struct.unpack('>I', data[at:at + 4])[0]


def with_box_body(data: bytes, kind: bytes, body: bytes) -> bytes:
    """The file with the first box of that type holding `body` instead, its own size and the moov's size following it."""
    a, b = _box_span(data, kind)
    new = struct.pack('>I4s', 8 + len(body), kind) + body
    out = data[:a] + new + data[b:]
    m, _ = _box_span(out, b'moov')
    return out[:m] + struct.pack('>I', struct.unpack('>I', out[m:m + 4])[0] + len(new) - (b - a)) + out[m + 4:]


def poke(data: bytes, kind: bytes, offset: int, value: bytes) -> bytes:
    """The file with `value` written at `offset` of the first box of that type's body."""
    a, _ = _box_span(data, kind)
    at = a + 8 + offset
    return data[:at] + value + data[at + len(value):]


class TheReader(unittest.TestCase):
    """Review of PR #660 (probes p1, p2, p3): the limits are read from every place the file states them, and a damaged box is
    VideoRefused('unreadable'), never another exception."""

    def refused(self, data: bytes, code: str) -> HV.VideoRefused:
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check(data)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_a_movie_header_that_is_empty_unknown_or_shorter_than_its_fields_is_unreadable(self):
        empty_at_eof = OK[:_box_span(OK, b'ftyp')[1]] + struct.pack('>I4s', 16, b'moov') + struct.pack('>I4s', 8, b'mvhd')
        for name, data in {
            'an empty mvhd that ends the file': empty_at_eof,
            'version 7': poke(OK, b'mvhd', 0, b'\x07'),
            'a version-0 body of 10 bytes': with_box_body(OK, b'mvhd', b'\x00' * 10),
            'a version-1 body of 20 bytes': with_box_body(OK, b'mvhd', b'\x01' + b'\x00' * 19),
        }.items():
            with self.subTest(name):
                reason = self.refused(data, 'unreadable').reason
                if name != 'an empty mvhd that ends the file':      # the others are refused FOR the mvhd, not for the chunk
                    self.assertIn('mvhd', reason)                    # offsets that a resized moov leaves behind
        self.refused(poke(OK, b'mdhd', 0, b'\x07'), 'unreadable')       # the track's header is held to the same rule

    def test_a_sample_description_with_no_entry_is_unreadable(self):
        self.assertEqual(struct.unpack('>I', OK[OK.index(b'stsd') + 8:OK.index(b'stsd') + 12])[0], 1)
        self.refused(poke(OK, b'stsd', 4, struct.pack('>I', 0)), 'unreadable')

    def test_the_resolution_is_the_larger_of_the_track_header_and_the_coded_size(self):
        entry = OK.index(b'stsd') + 4 + 8      # the first sample entry
        self.assertEqual(struct.unpack('>HH', OK[entry + 32:entry + 36]), (1280, 720))
        big = OK[:entry + 32] + struct.pack('>HH', 3840, 2160) + OK[entry + 36:]     # tkhd still says 1280x720
        self.assertEqual(HV.probe(big)['width'], 3840)
        self.assertIn('3840x2160 is over 720p', self.refused(big, 'too_big_resolution').reason)

    def test_the_duration_is_the_larger_of_the_movie_header_and_the_video_tracks_own(self):
        ts, du = struct.unpack('>II', OK[OK.index(b'mdhd') + 16:OK.index(b'mdhd') + 24])
        long = poke(OK, b'mdhd', 16, struct.pack('>I', ts * 60))                    # mvhd still says 4 s
        self.assertEqual(HV.probe(long)['seconds'], 60.0)
        self.assertIn('60.0 s is over the limit of 10 s', self.refused(long, 'too_long').reason)
        self.assertEqual(du / ts, 4.0)

    def test_a_cut_short_box_is_never_a_stray_exception(self):
        for end in range(12, len(OK), 97):                # the file cut at many points
            with self.subTest(end=end):
                try:
                    HV.check(OK[:end])
                except HV.VideoRefused:
                    pass


class TheFacts(unittest.TestCase):
    """within() judges a page's own content (data): a wrong type is refused, never an AttributeError or a TypeError."""
    GOOD = dict(HV.check(OK), src='assets/148ai-video-1.mp4')

    def test_the_good_facts_pass_and_every_wrong_type_is_a_video_refused(self):
        HV.within(self.GOOD)
        bad = [('codec', 5), ('codec', None), ('codec', b'avc1'), ('bytes', '1'), ('bytes', True), ('seconds', '4'),
               ('seconds', None), ('width', True), ('width', '1280'), ('height', [720]), ('sha256', 'x'), ('sha256', 7),
               ('sha256', 'A' * 64), ('sha256', 'g' * 64), ('sha256', 'a' * 63)]
        for key, value in bad:
            with self.subTest(key=key, value=value):
                with self.assertRaises(HV.VideoRefused) as caught:
                    HV.within(dict(self.GOOD, **{key: value}))
                self.assertEqual(caught.exception.code, 'bad_facts')
                self.assertIsInstance(caught.exception, ValueError)
        with self.assertRaises(HV.VideoRefused):
            HV.within({k: v for k, v in self.GOOD.items() if k != 'sha256'})
        with self.assertRaises(HV.VideoRefused):
            HV.page_video(dict(self.GOOD, codec=5))
        HV.within(dict(self.GOOD, width=1280.0, seconds=4))      # a float or an int is a number

    def test_the_card_text_that_sits_between_the_two_ends_is_not_ok(self):
        # grey #767676 keeps 4.5:1 against black and against white, yet over a mid-grey frame it is as dark as the frame
        self.assertFalse(HV.card_ok('#767676', '#ffffff', 0.0))
        self.assertTrue(HV.card_ok('#000000', '#ffffff', 1.0))


class TheMediaStoreSource(unittest.TestCase):
    def setUp(self):
        from omni_prod.media_store import TenantMediaStore
        from tests.test_media_store import Allow, real_store
        self.TenantMediaStore, self.Allow = TenantMediaStore, Allow
        self.s3, _ = real_store()

    def test_a_file_over_2_mb_by_its_stated_size_is_refused_before_a_single_byte_is_read(self):
        from omni_prod.media_store import MediaRef
        calls = []

        class Counting:
            def read(self, ref):
                calls.append('read')
                return b''

            def deliver(self, ref):
                calls.append('deliver')
                return b''
        ref = MediaRef(key='tenants/usr_a/projects/prj_1/media/' + 'a' * 64 + '.mp4', sha256='a' * 64,
                       size=HV.MAX_BYTES + 1, mime='video/mp4')
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.from_media_store(Counting(), ref)
        self.assertEqual(caught.exception.code, 'too_large')
        self.assertEqual(calls, [])
        with self.assertRaises(HV.VideoRefused):               # the exact limit is read (and then judged by its bytes)
            HV.from_media_store(Counting(), MediaRef(key=ref.key, sha256=ref.sha256, size=HV.MAX_BYTES, mime='video/mp4'))
        self.assertEqual(calls, ['deliver'])

    def test_a_real_store_is_not_asked_for_a_30_mb_file(self):
        alice = self.TenantMediaStore(self.s3, 'usr_alice', rights=self.Allow())
        ref = alice.put('prj_1', OK + free_box(30_000_000), 'video/mp4')
        read = []
        original = alice.read
        alice.read = lambda r: (read.append(r), original(r))[1]
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.from_media_store(alice, ref)
        self.assertEqual((caught.exception.code, read), ('too_large', []))

    def test_a_file_with_no_rights_record_is_refused_and_a_store_without_a_gate_cannot_deliver(self):
        from omni_prod.asset_rights import RightsMissing

        class Deny:
            def require(self, **_):
                raise RightsMissing('no rights record')
        carol = self.TenantMediaStore(self.s3, 'usr_carol', rights=Deny())
        ref = carol.put('prj_1', OK, 'video/mp4')
        self.assertEqual(carol.read(ref), OK)                  # the bytes are there: only the gate refuses
        with self.assertRaises(RightsMissing):
            HV.from_media_store(carol, ref)
        bare = self.TenantMediaStore(self.s3, 'usr_carol', rights=None)
        with self.assertRaises(RuntimeError):
            HV.from_media_store(bare, ref)
        allowed = self.TenantMediaStore(self.s3, 'usr_carol', rights=self.Allow())
        self.assertEqual(HV.from_media_store(allowed, ref)[1]['sha256'], ref.sha256)


class TheCarriedFile(unittest.TestCase):
    def test_the_video_is_a_file_of_the_site_at_its_own_path_with_its_exact_bytes(self):
        carried, video = HV.carry(OK)
        self.assertEqual(carried.path, 'assets/148ai-video-1.mp4')
        self.assertEqual(video['src'], carried.path)
        self.assertEqual(RA.decode(carried.path, carried.envelope), OK)
        with tempfile.TemporaryDirectory() as tmp:
            RA.materialize(Path(tmp), {carried.path: carried.envelope})
            self.assertEqual((Path(tmp) / carried.path).read_bytes(), OK)

    def test_an_envelope_that_says_mp4_over_other_bytes_or_sits_under_another_name_is_refused(self):
        with self.assertRaises(RA.AssetCarryError):
            RA.envelope(POSTER, 'video/mp4')
        carried, _ = HV.carry(OK)
        with self.assertRaises(RA.AssetCarryError):
            RA.decode('assets/148ai-video-1.webp', carried.envelope)
        with self.assertRaises(RA.AssetCarryError):
            RA.decode('public/148ai-video-1.mp4', carried.envelope)

    def test_a_file_over_a_limit_is_never_carried(self):
        with self.assertRaises(HV.VideoRefused):
            HV.carry((FIX / 'big.mp4').read_bytes())

    def test_the_customers_file_comes_from_their_own_media_store(self):
        from omni_prod.media_store import MediaNotFound, TenantMediaStore
        from tests.test_media_store import Allow, real_store
        s3, _ = real_store()
        alice, bob = TenantMediaStore(s3, 'usr_alice', rights=Allow()), TenantMediaStore(s3, 'usr_bob', rights=Allow())
        ref = alice.put('prj_1', OK, 'video/mp4')
        carried, video = HV.from_media_store(alice, ref)
        self.assertEqual(RA.decode(carried.path, carried.envelope), OK)
        self.assertEqual(video['sha256'], ref.sha256)
        with self.assertRaises(MediaNotFound):               # another account's file is not theirs
            HV.from_media_store(bob, ref)
        big = alice.put('prj_1', (FIX / 'big.mp4').read_bytes(), 'video/mp4')
        with self.assertRaises(HV.VideoRefused):             # stored, but over a limit: refused, not dropped
            HV.from_media_store(alice, big)

    def test_the_sites_own_server_serves_the_video_as_video_mp4(self):
        c, contract, carried, poster = video_content()
        html, _ = L.page(c, contract)
        with tempfile.TemporaryDirectory() as tmp:
            RA.materialize(Path(tmp), site(html, carried, poster))
            spec = importlib.util.spec_from_file_location('site_app_video', Path(tmp) / 'app.py')
            app = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(app)
            server = app.make_server(0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f'http://127.0.0.1:{server.server_address[1]}/{carried.path}'
                with urllib.request.urlopen(url, timeout=10) as r:
                    self.assertEqual((r.status, r.headers['Content-Type']), (200, 'video/mp4'))
                    self.assertEqual(r.read(), OK)
            finally:
                server.shutdown()
                server.server_close()


class ThePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c, cls.contract, cls.carried, cls.poster = video_content(motion='scroll')
        cls.html, cls.skipped = L.page(cls.c, cls.contract)

    def test_the_file_is_named_only_in_data_src_so_nothing_fetches_it_before_the_script_decides(self):
        tags = re.findall(r'<(?:video|source)\b[^>]*>', self.html)
        self.assertEqual(tags, [
            '<video class="hero-video" data-hero-video muted playsinline loop autoplay preload="metadata" '
            f'poster="{self.poster.path}" aria-hidden="true" tabindex="-1" width="1280" height="720">',
            '<source data-src="assets/148ai-video-1.mp4" type="video/mp4">'])
        self.assertEqual(self.html.count('148ai-video-1.mp4'), 1)
        self.assertNotRegex(self.html, r'(?<![-\w])src="[^"]*\.mp4')      # data-src only

    def test_the_script_loads_it_only_on_a_wide_screen_without_save_data_or_reduced_motion(self):
        self.assertIn(HV.SCRIPT, self.html)
        js = HV.SCRIPT
        gate = js.index('return;var s=')
        for cond in ('m("(min-width: 768px)")', 'm("(prefers-reduced-motion: reduce)")', 'c.saveData'):
            self.assertLess(js.index(cond), gate, cond)
        self.assertLess(gate, js.index('s.src='))
        self.assertLess(gate, js.index('b.hidden=false'))

    def test_the_button_is_a_real_button_named_in_the_pages_language_and_hidden_until_there_is_a_video(self):
        b = re.search(r'<button class="btn btn-secondary hero-video-toggle"[^>]*>', self.html).group(0)
        self.assertIn('type="button"', b)
        self.assertIn('aria-label="השהיית סרטון הרקע"', b)
        self.assertIn('data-play="הפעלת סרטון הרקע"', b)
        self.assertIn(' hidden>', b)
        self.assertEqual(HV.LABELS['en']['pause'], 'Pause the background video')
        bg, button = HV.markup(self.c['hero']['video'], self.c['hero']['image'], 'ar', L.ea)
        self.assertIn('aria-label="إيقاف فيديو الخلفية مؤقتًا"', button)
        with self.assertRaises(ValueError):
            HV.markup(self.c['hero']['video'], self.c['hero']['image'], 'ru', L.ea)

    def test_the_button_sits_at_the_inline_end_so_a_right_to_left_page_has_it_on_the_left(self):
        css = (ROOT / 'omni_prod' / 'section_library' / 'library.css').read_text(encoding='utf-8')
        rule = re.search(r'\.hero-video-toggle \{([^}]*)\}', css).group(1)
        self.assertIn('inset-inline-end', rule)
        self.assertNotRegex(rule, r'\b(left|right)\s*:')
        self.assertIn('dir="rtl"', self.html[:200])

    def test_the_poster_is_the_hero_picture_and_the_picture_stays_in_the_page(self):
        self.assertIn(f'<img class="hero-img" src="{self.poster.path}" alt="שיפוע של כחול וזהב"', self.html)
        self.assertIn('hero hero--full hero--video', self.html)

    def test_the_page_passes_the_blocking_gates_the_static_check_and_stays_inside_the_cut(self):
        repo = {'public/index.html': self.html}
        for gate in ('G3', 'G4', 'G5'):
            result = G.check(gate, repo)
            self.assertEqual(result['status'], 'pass', (gate, result))
        self.assertEqual(static.check(self.html, self.contract), [])
        self.assertLess(len(self.html), CUT)

    def test_a_hot_linked_or_unchecked_video_raises(self):
        for src in ('https://cdn.example.com/v.mp4', '//cdn.example.com/v.mp4', 'assets/../v.mp4', 'v.mp4',
                    'assets/148ai-video-1.webm', 'assets/other.mp4'):
            c = copy.deepcopy(self.c)
            c['hero']['video']['src'] = src
            with self.subTest(src=src), self.assertRaises(HV.VideoRefused) as caught:
                L.page(c, self.contract)
            self.assertEqual(caught.exception.code, 'not_local')
        for key, value, code in (('seconds', 10.5, 'too_long'), ('bytes', 2_000_001, 'too_large'),
                                 ('width', 1920, 'too_big_resolution'), ('codec', 'hvc1', 'not_h264')):
            c = copy.deepcopy(self.c)
            c['hero']['video'][key] = value
            with self.subTest(key=key), self.assertRaises(HV.VideoRefused) as caught:
                L.page(c, self.contract)
            self.assertEqual(caught.exception.code, code)
        c = copy.deepcopy(self.c)
        c['hero']['video'] = {'src': 'assets/148ai-video-1.mp4'}
        with self.assertRaises(ValueError):
            L.page(c, self.contract)

    def test_a_video_without_its_poster_picture_raises(self):
        c = copy.deepcopy(self.c)
        c['hero'].pop('image')
        with self.assertRaises(ValueError):
            L.page(c, self.contract)

    def test_a_page_without_a_video_is_what_it_was(self):
        c = copy.deepcopy(self.c)
        c['hero'].pop('video')
        html, _ = L.page(c, self.contract)
        for needle in ('hero-video', 'hero--video', 'hero-scrim', 'data-hero-video', '.mp4'):
            self.assertNotIn(needle, html)


class TheScrim(unittest.TestCase):
    def test_every_text_of_the_card_keeps_4_5_to_1_over_a_black_and_a_white_frame_in_every_palette(self):
        from tests.test_section_library_conformance import PALETTES, contract_for
        for name in sorted(PALETTES):
            tokens = contract_for(name)['tokens']
            pct = HV.scrim(tokens)
            with self.subTest(palette=name, scrim=pct):
                for key in HV.SCRIM_TEXTS:
                    self.assertTrue(HV.card_ok(tokens[key], tokens['--color-bg'], pct / 100), key)
                if pct > 1:                # the smallest such opacity: one percent less fails a text colour
                    self.assertFalse(all(HV.card_ok(tokens[k], tokens['--color-bg'], (pct - 1) / 100)
                                         for k in HV.SCRIM_TEXTS))

    def test_the_check_is_the_wcag_ratio_on_both_ends(self):
        self.assertTrue(HV.card_ok('#000000', '#ffffff', 1.0))
        self.assertFalse(HV.card_ok('#000000', '#ffffff', 0.0))            # over a black frame: black on black
        self.assertFalse(HV.card_ok('#777777', '#ffffff', 1.0))            # 4.48:1 on white
        self.assertTrue(HV.card_ok('#767676', '#ffffff', 1.0))             # 4.54:1 on white

    def test_the_card_carries_the_computed_opacity(self):
        c, contract, _, _ = video_content()
        html, _ = L.page(c, contract)
        pct = HV.scrim(contract['tokens'])
        self.assertIn(f'<div class="hero-copy"><span class="hero-scrim" style="opacity:{pct / 100:.2f}" aria-hidden="true">',
                      html)


class TheWorstOfEveryPlace(unittest.TestCase):
    """Review 2 of PR #660 (S-A): a file states its length and its size in more places than its headers. Crafted files
    (tests/fixtures/hero_video, made from ffmpeg 6.1.1 gradients; Chromium played the first two at their real length and
    size, 29.9 s and 1920x1080):
      long30_lie5.mp4       30 s of samples; mvhd and mdhd say 5 s
      big1080_lie360.mp4    a 1920x1080 SPS; tkhd and the coded size say 640x360
      two_tracks.mp4        a 320x240 first video track and a 1920x1080 second one
      frag.mp4              a fragmented MP4: an empty moov, the samples in moof boxes"""

    def refused(self, name: str, code: str) -> HV.VideoRefused:
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check((FIX / name).read_bytes())
        self.assertEqual(caught.exception.code, code, caught.exception)
        return caught.exception

    def test_the_length_is_read_from_the_sample_table_when_the_headers_say_less(self):
        data = (FIX / 'long30_lie5.mp4').read_bytes()
        ts, du = struct.unpack('>II', data[data.index(b'mdhd') + 16:data.index(b'mdhd') + 24])
        self.assertEqual(du / ts, 5.0)                                   # the header does say 5 s
        self.assertEqual(HV.probe(data)['seconds'], 30.0)
        self.assertIn('30.0 s is over the limit of 10 s', self.refused('long30_lie5.mp4', 'too_long').reason)

    def test_the_size_is_read_from_the_sps_when_the_headers_say_less(self):
        data = (FIX / 'big1080_lie360.mp4').read_bytes()
        self.assertEqual(struct.unpack('>HH', data[data.index(b'stsd') + 4 + 8 + 32:][:4]), (640, 360))   # the headers say 640x360
        self.assertEqual((HV.probe(data)['width'], HV.probe(data)['height']), (1920, 1080))
        self.assertIn('1920x1080 is over 720p', self.refused('big1080_lie360.mp4', 'too_big_resolution').reason)

    def test_every_video_track_counts_not_only_the_first(self):
        self.assertIn('1920x1080 is over 720p', self.refused('two_tracks.mp4', 'too_big_resolution').reason)

    def test_the_sps_is_read_with_its_cropping_for_sizes_that_are_not_a_multiple_of_16(self):
        # ffmpeg 6.1.1 files, 1 s each; ffprobe 6.1.1 reads the same sizes from them (2026-12-04); the SPS is in 16-pixel
        # macroblocks and the picture is its cropped part, and a mismatch with the headers would be refused
        for name, size in {'crop_322x182.mp4': (322, 182), 'crop_1278x718.mp4': (1278, 718),
                           'crop_444_642x362.mp4': (642, 362)}.items():      # the last: 4:4:4, High 4:4:4 Predictive
            with self.subTest(name):
                got = HV.check((FIX / name).read_bytes())
                self.assertEqual((got['width'], got['height']), size)

    def test_a_size_the_places_disagree_on_within_the_limits_is_refused(self):
        entry = OK.index(b'stsd') + 4 + 8                        # ok.mp4: 1280x720 everywhere; the coded size now says 1200x700
        lie = OK[:entry + 32] + struct.pack('>HH', 1200, 700) + OK[entry + 36:]
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check(lie)
        self.assertEqual(caught.exception.code, 'size_mismatch')

    def test_an_sps_that_cannot_be_read_is_refused(self):
        a = OK.index(b'avcC') + 4
        for name, data in {'no SPS in the avcC': OK[:a + 5] + b'\xe0' + OK[a + 6:],
                           'an SPS cut after its profile': OK[:a + 5] + b'\xe1\x00\x03\x67\x64\x00' + OK[a + 11:],
                           'a NAL that is not an SPS': OK[:a + 8] + b'\x68' + OK[a + 9:]}.items():
            with self.subTest(name), self.assertRaises(HV.VideoRefused) as caught:
                HV.check(data)
            self.assertEqual(caught.exception.code, 'unreadable')
        with self.assertRaises(HV.VideoRefused) as caught:       # an H.264 entry with no avcC at all
            HV.check(OK.replace(b'avcC', b'xxxx'))
        self.assertEqual(caught.exception.code, 'unreadable')

    def test_a_fragmented_mp4_is_refused_with_its_own_reason_not_as_0_seconds(self):
        refused = self.refused('frag.mp4', 'fragmented')
        self.assertNotIn('0.0 s', refused.reason)
        self.assertIn('fragmented', refused.reason)

    def test_the_good_files_still_pass_with_their_real_facts(self):
        self.assertEqual(HV.probe(OK), {'seconds': 4.0, 'width': 1280, 'height': 720, 'codec': 'avc1'})


class TheFactsAreNumbers(unittest.TestCase):
    """Review 2 (nit): within() refuses a negative or NaN count, a non-integer or zero size."""

    def test_negative_nan_infinite_fractional_and_zero_facts_are_refused(self):
        good = TheFacts.GOOD
        for key, value in [('bytes', -1), ('bytes', float('nan')), ('bytes', 1.5), ('seconds', float('nan')),
                           ('seconds', float('inf')), ('seconds', -3), ('width', 640.5), ('height', 360.25), ('width', 0),
                           ('height', 0), ('width', -1280), ('height', float('nan')), ('width', float('inf'))]:
            with self.subTest(key=key, value=value), self.assertRaises(HV.VideoRefused) as caught:
                HV.within(dict(good, **{key: value}))
            self.assertEqual(caught.exception.code, 'bad_facts')
        HV.within(dict(good, bytes=0))


class TheOneGateOfTheEnvelope(unittest.TestCase):
    """Review 2 (S-B): an assets/*.mp4 envelope is opened by hero_video.check and by nothing weaker. The crafted file is
    an ftyp box followed by shell text, 2,870,008 bytes: main refused it (not an image), the first draft of #660 opened it."""

    @staticmethod
    def shell() -> bytes:
        head = struct.pack('>I4s', 24, b'ftyp') + b'isom\x00\x00\x02\x00isomiso2'
        body = b'#!/bin/sh\necho not a video\n'
        return head + body * ((2_870_008 - len(head)) // len(body) + 1)

    def envelope_of(self, data: bytes) -> str:       # written by hand: RA.envelope would run the check we are testing
        return (f'148ai-binary:v1;mime=video/mp4;sha256={hashlib.sha256(data).hexdigest()};base64,'
                + __import__('base64').b64encode(data).decode('ascii'))

    def test_the_shell_text_file_is_refused_by_decode_and_by_the_snapshot_policy(self):
        from omni_prod import sandbox_request_policy as P
        data = self.shell()[:2_870_008]
        self.assertEqual(len(data), 2_870_008)
        env = self.envelope_of(data)
        with self.assertRaises(RA.AssetCarryError) as caught:
            RA.decode('assets/148ai-video-1.mp4', env)
        self.assertIn('over the limit of 2,000,000 bytes (2 MB)', str(caught.exception))
        with self.assertRaises(P.SandboxRequestRejected):
            P.validate_snapshot({'app.py': R.APP_PY, 'assets/148ai-video-1.mp4': env})

    def test_a_small_ftyp_only_file_is_refused_too_and_a_real_video_still_passes_both(self):
        from omni_prod import sandbox_request_policy as P
        small = self.envelope_of(struct.pack('>I4s', 16, b'ftyp') + b'isom\x00\x00\x02\x00')
        with self.assertRaises(RA.AssetCarryError):
            RA.decode('assets/148ai-video-1.mp4', small)
        with self.assertRaises(P.SandboxRequestRejected):
            P.validate_snapshot({'app.py': R.APP_PY, 'assets/148ai-video-1.mp4': small})
        carried, _ = HV.carry(OK)
        self.assertEqual(RA.decode(carried.path, carried.envelope), OK)
        P.validate_snapshot({'app.py': R.APP_PY, carried.path: carried.envelope})

    def test_every_limit_the_page_has_holds_in_the_envelope_too(self):
        for name in ('big.mp4', 'long.mp4', 'mpeg4.mp4', 'long30_lie5.mp4', 'big1080_lie360.mp4', 'two_tracks.mp4', 'frag.mp4'):
            with self.subTest(name), self.assertRaises(RA.AssetCarryError):
                RA.decode('assets/148ai-video-1.mp4', self.envelope_of((FIX / name).read_bytes()))


class TheThirdReading(unittest.TestCase):
    """Review 3 of PR #660: Chromium played files the gate accepted as 5 s at 640x360 as 1920x1080 and 30 s. Crafted files
    (tests/fixtures/hero_video, ffmpeg 6.1.1 colour sources, boxes rewritten by hand; each is a small file whose headers and
    first track say 640x360 and 5 s):
      a1_hdlr_meta      a second track, 1080p and 30 s, whose handler says 'meta' (it still has an avc1 sample entry)
      a2_no_hdlr        the same track with no hdlr box at all
      b_two_stsd        one track, a sample description of two entries (the second 1080p), the chunks use the second
      c_inband_sps      avcC says 640x360; every keyframe carries a 1920x1080 SPS in the samples
      c2_inband_differs the in-band SPS is 1280x720 (within the limits) and differs from the avcC one
      c3_avc3           an avc3 entry (parameter sets in the samples)
      e_crop_from_1080  an SPS coded 1920x1088 and cropped to 1280x720
      f_elst_x6         an edit list that plays the 5 s of media six times
      d2_dup_stts       two stts boxes in one track (the first says 5 s, the second 30 s)
      g_two_moov        two moov boxes (a 640x360 one and a 1080p 30 s one)
      audio_first       a real audio track before the video track: refused since review 4 (the video is silent)"""

    def refused(self, name: str, code: str) -> HV.VideoRefused:
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check((FIX / name).read_bytes())
        self.assertEqual(caught.exception.code, code, caught.exception)
        return caught.exception

    def test_a_track_is_video_by_its_sample_entry_not_by_its_handler(self):
        for name in ('a1_hdlr_meta.mp4', 'a2_no_hdlr.mp4'):
            with self.subTest(name):
                self.assertIn('30.0 s is over the limit of 10 s', self.refused(name, 'too_long').reason)
                with self.assertRaises(RA.AssetCarryError):
                    RA.decode('assets/148ai-video-1.mp4', TheOneGateOfTheEnvelope().envelope_of((FIX / name).read_bytes()))

    def test_a_real_audio_track_is_refused_the_background_video_is_silent(self):
        # review 4 X2: an audio track the gate does not measure sets how long the player runs; the file must not have one
        self.assertIn('not video (mp4a)', self.refused('audio_first.mp4', 'non_video_track').reason)

    def test_a_sample_description_of_two_entries_is_refused(self):
        self.assertIn('2 entries', self.refused('b_two_stsd.mp4', 'unreadable').reason)

    def test_a_parameter_set_in_the_samples_is_read_and_held_to_the_limits(self):
        self.assertIn('1920x1080 is over 720p', self.refused('c_inband_sps.mp4', 'too_big_resolution').reason)

    def test_an_in_band_parameter_set_that_differs_from_the_avcc_one_is_refused_within_the_limits_too(self):
        self.refused('c2_inband_differs.mp4', 'size_mismatch')

    def test_avc3_is_not_carried(self):
        self.refused('c3_avc3.mp4', 'not_h264')

    def test_the_size_as_coded_before_cropping_is_held_to_the_limit(self):
        self.assertIn('1920x1088 as coded (before cropping) is over 720p', self.refused('e_crop_from_1080.mp4', 'too_big_resolution').reason)
        self.assertEqual(HV.check(OK)['height'], 720)              # a real 720p, and the cropped fixtures above, still pass

    def test_the_edit_list_is_part_of_the_length(self):
        self.assertIn('30.0 s is over the limit of 10 s', self.refused('f_elst_x6.mp4', 'too_long').reason)

    def test_two_boxes_of_one_kind_in_one_place_are_refused_not_judged_by_the_first(self):
        self.assertIn('two stts boxes', self.refused('d2_dup_stts.mp4', 'unreadable').reason)
        self.assertIn('two moov boxes', self.refused('g_two_moov.mp4', 'unreadable').reason)

    def test_a_sample_table_that_does_not_match_the_file_is_unreadable_never_a_stray_exception(self):
        first = OK.index(b'stco') - 4
        for end in range(first, len(OK), 61):                    # the file cut inside and after the sample tables
            with self.subTest(end=end):
                try:
                    HV.check(OK[:end])
                except HV.VideoRefused:
                    pass
        bad_offset = poke(OK, b'stco', 8, struct.pack('>I', len(OK) - 4))         # the first chunk starts at the file's end
        self.assertEqual(self.refused_data(bad_offset).code, 'unreadable')

    def refused_data(self, data: bytes) -> HV.VideoRefused:
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check(data)
        return caught.exception


class _Bits:
    """A bit writer for crafted H.264 sequence parameter sets."""

    def __init__(self):
        self.b = []

    def u(self, n: int, v: int):
        self.b += [(v >> i) & 1 for i in range(n - 1, -1, -1)]

    def ue(self, v: int):
        v += 1
        self.u(v.bit_length() - 1, 0)
        self.u(v.bit_length(), v)

    def se(self, v: int):
        self.ue(2 * v - 1 if v > 0 else -2 * v)

    def data(self) -> bytes:
        bits = self.b + [1]
        bits += [0] * (-len(bits) % 8)
        out = bytes(int(''.join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8))
        done, zeros = bytearray(), 0
        for byte in out:                                     # emulation prevention: 00 00 0x (x <= 3) is written 00 00 03 0x
            if zeros >= 2 and byte <= 3:
                done.append(3)
                zeros = 0
            done.append(byte)
            zeros = zeros + 1 if byte == 0 else 0
        return bytes(done)


def crafted_sps(ident: int = 0, heavy: bool = False, aspect: tuple | None = None, mbs=(80, 45)) -> bytes:
    """An SPS NAL unit of a 1280x720 picture (80 x 45 macroblocks): `ident` is its id (a different id is a different set of
    bytes), `heavy` adds scaling matrices and a 255-entry picture-order cycle (the costly parts to read), `aspect` is the VUI's
    (aspect_ratio_idc,) or (255, sar_width, sar_height)."""
    w = _Bits()
    w.u(8, 100), w.u(16, 0x001f), w.ue(ident)
    w.ue(1), w.ue(0), w.ue(0), w.u(1, 0)                     # 4:2:0, 8-bit, no bypass
    if heavy:
        w.u(1, 1)
        for i in range(8):
            w.u(1, 1)
            for _ in range(16 if i < 6 else 64):
                w.se(0)
    else:
        w.u(1, 0)
    w.ue(0)
    if heavy:
        w.ue(1), w.u(1, 0), w.se(0), w.se(0), w.ue(255)
        for _ in range(255):
            w.se(0)
    else:
        w.ue(2)
    w.ue(1), w.u(1, 0)
    w.ue(mbs[0] - 1), w.ue(mbs[1] - 1), w.u(1, 1), w.u(1, 1), w.u(1, 0)    # frame_mbs_only, direct_8x8, no cropping
    if aspect is None:
        w.u(1, 0)
    else:
        w.u(1, 1), w.u(1, 1), w.u(8, aspect[0])
        if aspect[0] == 255:
            w.u(16, aspect[1]), w.u(16, aspect[2])
    return b'\x67' + w.data()


def _box(kind: bytes, *parts: bytes) -> bytes:
    body = b''.join(parts)
    return struct.pack('>I4s', 8 + len(body), kind) + body


def mini_mp4(avcc_sps: list, samples: list, size=(1280, 720), pasp: tuple | None = None, in_moov: bytes = b'',
             stsc_rows=((1, None, 1),), ctts_rows=()) -> bytes:
    """A small H.264 MP4 written from scratch (one video track, one chunk, 1 ms per sample): `avcc_sps` are the SPS NAL units
    of the avcC, `samples` the sample payloads (each a list of NAL units, 4-byte lengths), `pasp` the sample entry's pixel
    aspect ratio, `ctts_rows` (count, offset) composition offsets (none: no ctts box), `in_moov` extra bytes at the end of the
    moov box."""
    payloads = [b''.join(struct.pack('>I', len(n)) + n for n in nals) for nals in samples]
    n = len(payloads)
    avcc = _box(b'avcC', bytes([1, 100, 0, 31, 0xff, 0xe0 | len(avcc_sps)]),
                *(struct.pack('>H', len(x)) + x for x in avcc_sps), b'\x01', struct.pack('>H', 4), b'\x68\xce\x3c\x80')
    entry = _box(b'avc1', b'\x00' * 6, struct.pack('>H', 1), b'\x00' * 16, struct.pack('>HH', *size), struct.pack('>II', 0x480000, 0x480000),
                 b'\x00' * 4, struct.pack('>H', 1), b'\x00' * 32, struct.pack('>Hh', 24, -1), avcc,
                 _box(b'pasp', struct.pack('>II', *pasp)) if pasp else b'')
    rows = b''.join(struct.pack('>III', first, per if per is not None else n, desc) for first, per, desc in stsc_rows)

    def stbl(offset: int) -> bytes:
        return _box(b'stbl', _box(b'stsd', struct.pack('>II', 0, 1), entry), _box(b'stts', struct.pack('>IIII', 0, 1, n, 1)),
                    _box(b'stsc', struct.pack('>II', 0, len(stsc_rows)), rows),
                    _box(b'ctts', struct.pack('>II', 0, len(ctts_rows)), *(struct.pack('>II', c, o) for c, o in ctts_rows)) if ctts_rows else b'',
                    _box(b'stsz', struct.pack('>III', 0, 0, n), b''.join(struct.pack('>I', len(p)) for p in payloads)),
                    _box(b'stco', struct.pack('>III', 0, 1, offset)))

    def moov(offset: int) -> bytes:
        tkhd = _box(b'tkhd', struct.pack('>IIIII', 0, 0, 0, 1, 0), struct.pack('>I', n), b'\x00' * 52, struct.pack('>II', size[0] << 16, size[1] << 16))
        mdhd = _box(b'mdhd', struct.pack('>IIIIIHH', 0, 0, 0, 1000, n, 0x55c4, 0))
        hdlr = _box(b'hdlr', struct.pack('>II4s', 0, 0, b'vide'), b'\x00' * 13)
        mvhd = _box(b'mvhd', struct.pack('>IIIII', 0, 0, 0, 1000, n), b'\x00' * 80)
        trak = _box(b'trak', tkhd, _box(b'mdia', mdhd, hdlr, _box(b'minf', stbl(offset))))
        return _box(b'moov', mvhd, trak, in_moov)

    head = _box(b'ftyp', b'isom', struct.pack('>I', 512), b'isomiso2avc1mp41')
    return head + moov(len(head) + len(moov(0)) + 8) + _box(b'mdat', *payloads)


def add_to_moov(data: bytes, extra: bytes) -> bytes:
    """The file with `extra` boxes at the end of its moov (the moov's size follows; the samples are not shifted)."""
    a, b = _box_span(data, b'moov')
    return data[:a] + struct.pack('>I', b - a + len(extra)) + data[a + 4:b] + extra + data[b:]


class TheFourthReading(unittest.TestCase):
    """Review 4 of PR #660 (the reviewer's crafted files, read by FFmpeg 6.1 and played by Chrome for Testing 158; the copies
    are tests/fixtures/hero_video/r4_*). The gate accepted all of these, and Chromium played them past the limits:
      r4_x5_stz2          stsz says 0 samples, a stz2 box holds the real sizes (an in-band 1080p SPS): played at 1920x1080
      r4_x7_ctts_30s      composition offsets spread 9.99 s of samples over 30 s: played for 29.9 s
      r4_x4_ctts_last_60  one offset puts the last frame at 60 s: played for 64.9 s
      r4_x9_mvex_udta     mvex and moof boxes inside udta: played for 30 s
      r4_x3_udta_trak     a trak box inside udta (FFmpeg ignores it; refused all the same: the gate measures what it reads)
      r4_x6_stsc_dup      an stsc whose first_chunk repeats (FFmpeg rewrites it and splits the samples differently)
      r4_x2_audio60       a 60 s audio track under a movie header that says 5 s: played for 60 s
      r4_x1_sar4          a 4:1 pixel aspect ratio: 640x360 decoded, played at 2560x360
    The ones written here (mini_mp4) hold what the fixtures do not: the SPS bounds and a 1:1 aspect ratio that must pass."""

    def refused(self, data: bytes, code: str) -> HV.VideoRefused:
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check(data)
        self.assertEqual(caught.exception.code, code, caught.exception)
        return caught.exception

    def fixture(self, name: str, code: str) -> HV.VideoRefused:
        return self.refused((FIX / name).read_bytes(), code)

    def test_the_crafted_files_are_what_they_say_and_the_mini_writer_makes_a_good_file(self):
        good = mini_mp4([crafted_sps()], [[b'\x41\x00']] * 5)
        self.assertEqual(HV.check(good)['width'], 1280)
        self.assertEqual(HV.check(good)['seconds'], 0.005)
        self.assertEqual(HV.probe(OK), {'seconds': 4.0, 'width': 1280, 'height': 720, 'codec': 'avc1'})

    def test_x5_compact_sample_sizes_hide_samples_from_the_gate_and_are_refused(self):
        self.assertIn('stz2', self.fixture('r4_x5_stz2.mp4', 'compact_sizes').reason)
        # a second sample-size table anywhere in the movie: a stz2 or a stsz that is not the track's own
        good = mini_mp4([crafted_sps()], [[b'\x41\x00']] * 3)
        self.refused(add_to_moov(good, _box(b'stz2', b'\x00' * 12)), 'compact_sizes')
        hidden = _box(b'udta', _box(b'stsz', struct.pack('>III', 0, 0, 0)))
        self.assertIn('stsz box inside udta', self.refused(add_to_moov(good, hidden), 'unreadable').reason)
        self.refused(add_to_moov(good, _box(b'udta', _box(b'junk', _box(b'stz2', b'\x00' * 12)))), 'compact_sizes')

    def test_x7_the_composition_offsets_are_part_of_the_length(self):
        for name, seconds in (('r4_x7_ctts_30s.mp4', '29.9'), ('r4_x4_ctts_last_60.mp4', '64.')):
            with self.subTest(name):
                self.assertIn(seconds, self.fixture(name, 'too_long').reason)
        # a file with B-frames (ctts) inside the limit is still a good file: ok.mp4 has one, and reads as its 4 s
        self.assertIn(b'ctts', OK)
        self.assertEqual(HV.check(OK)['seconds'], 4.0)

    def test_x7_the_presentation_span_is_computed_from_the_offsets_and_a_ctts_must_cover_the_samples(self):
        nals = [[b'\x41\x00']] * 5                                   # 5 samples of 1 ms
        self.assertEqual(HV.probe(mini_mp4([crafted_sps()], nals, ctts_rows=((1, 2), (4, 0))))['seconds'], 0.005)      # B-frame style delay
        spread = self.refused(mini_mp4([crafted_sps()], nals, ctts_rows=((4, 0), (1, 30000))), 'too_long')          # the last frame at 30 s
        self.assertIn('30.005 s', spread.reason)
        self.assertIn('does not cover', self.refused(mini_mp4([crafted_sps()], nals, ctts_rows=((4, 0),)), 'unreadable').reason)
        self.assertIn('does not cover', self.refused(mini_mp4([crafted_sps()], nals, ctts_rows=((9, 0),)), 'unreadable').reason)

    def test_x9_a_fragment_box_at_any_depth_of_the_movie_is_refused(self):
        self.assertIn('fragmented', self.fixture('r4_x9_mvex_udta.mp4', 'fragmented').reason)
        good = mini_mp4([crafted_sps()], [[b'\x41\x00']] * 3)
        for kind in (b'mvex', b'moof', b'trex'):
            with self.subTest(kind):
                self.refused(add_to_moov(good, _box(b'udta', _box(kind, b'\x00' * 8))), 'fragmented')
                self.refused(add_to_moov(good, _box(b'udta', _box(b'junk', _box(b'meta', b'\x00' * 4, _box(kind, b'\x00' * 8))))), 'fragmented')
        self.assertIn('trak box inside udta', self.fixture('r4_x3_udta_trak.mp4', 'unreadable').reason)

    def test_x6_an_stsc_whose_first_chunk_does_not_increase_is_refused(self):
        self.assertIn('first_chunk', self.fixture('r4_x6_stsc_dup.mp4', 'unreadable').reason)
        good = mini_mp4([crafted_sps()], [[b'\x41\x00']] * 4, stsc_rows=((1, 2, 1), (2, 2, 1)))
        self.assertIn('the chunks hold 2 samples', self.refused(good, 'unreadable').reason)   # increasing rows, one chunk: the rest of the samples is not there
        dup = mini_mp4([crafted_sps()], [[b'\x41\x00']] * 4, stsc_rows=((1, 1, 1), (1, 3, 1)))
        self.assertIn('first_chunk', self.refused(dup, 'unreadable').reason)

    def test_x2_a_file_with_an_audio_track_is_refused(self):
        self.assertIn('not video (mp4a)', self.fixture('r4_x2_audio60.mp4', 'non_video_track').reason)

    def test_x1_a_pixel_aspect_ratio_other_than_1_to_1_is_refused_wherever_it_is_stated(self):
        self.assertIn('4:1', self.fixture('r4_x1_sar4.mp4', 'non_square_pixels').reason)         # the sample entry's pasp
        self.assertIn('aspect_ratio_idc 255', self.refused(mini_mp4([crafted_sps(aspect=(255, 4, 1))], [[b'\x41\x00']]), 'non_square_pixels').reason)
        self.refused(mini_mp4([crafted_sps(aspect=(255, 0, 0))], [[b'\x41\x00']]), 'non_square_pixels')
        self.refused(mini_mp4([crafted_sps(aspect=(5,))], [[b'\x41\x00']]), 'non_square_pixels')    # a predefined 4:3 pixel
        self.refused(mini_mp4([crafted_sps()], [[b'\x41\x00']], pasp=(4, 3)), 'non_square_pixels')
        self.refused(mini_mp4([crafted_sps()], [[b'\x41\x00']], pasp=(0, 0)), 'non_square_pixels')
        self.refused(mini_mp4([crafted_sps()], [[b'\x41\x00', crafted_sps(aspect=(255, 2, 1))]]), 'non_square_pixels')   # in the samples
        for good in (mini_mp4([crafted_sps(aspect=(1,))], [[b'\x41\x00']]), mini_mp4([crafted_sps(aspect=(255, 3, 3))], [[b'\x41\x00']]),
                     mini_mp4([crafted_sps(aspect=(0,))], [[b'\x41\x00']], pasp=(1, 1))):
            self.assertEqual(HV.check(good)['width'], 1280)

    def test_the_sps_of_a_file_are_parsed_once_each_and_at_most_16_of_them(self):
        n = 20000
        heavy = crafted_sps(heavy=True)
        started = time.process_time()
        meta = HV.check(mini_mp4([crafted_sps()], [[heavy] * n]))               # 20,000 copies: parsed once (about 3 s of CPU when each was read)
        self.assertEqual(meta['width'], 1280)
        self.assertLess(time.process_time() - started, 1.0)
        sixteen = [crafted_sps(i) for i in range(16)]
        self.assertEqual(HV.check(mini_mp4([sixteen[0]], [sixteen]))['width'], 1280)       # 16 different ones are a file
        refused = self.refused(mini_mp4([sixteen[0]], [sixteen + [crafted_sps(16)]]), 'too_many_sps')
        self.assertIn('more than 16', refused.reason)

    def test_a_file_of_many_different_heavy_sps_is_refused_quickly(self):
        sets = [crafted_sps(i, heavy=True) for i in range(30)]
        started = time.process_time()
        self.refused(mini_mp4([sets[0]], [sets * 200]), 'too_many_sps')
        self.assertLess(time.process_time() - started, 1.0)

    def test_the_nal_units_walked_are_bounded(self):
        started = time.process_time()
        at_limit = mini_mp4([crafted_sps()], [[b'\x01\x09'] * HV.MAX_NALS])
        self.assertEqual(HV.check(at_limit)['width'], 1280)
        over = self.refused(mini_mp4([crafted_sps()], [[b'\x01\x09'] * (HV.MAX_NALS + 1)]), 'too_many_nals')
        self.assertIn(str(HV.MAX_NALS), over.reason)
        self.assertLess(time.process_time() - started, 2.0)

    def test_every_new_refusal_is_a_sentence_for_the_customer(self):
        for name, code in (('r4_x5_stz2.mp4', 'compact_sizes'), ('r4_x2_audio60.mp4', 'non_video_track'), ('r4_x1_sar4.mp4', 'non_square_pixels')):
            refused = self.fixture(name, code)
            self.assertTrue(refused.reason_he and any('֐' <= c <= '׿' for c in refused.reason_he), name)


class TheBrowserHalfRunsInCI(unittest.TestCase):
    """tests/test_hero_video_browser.py skips without Chromium (v24-ci has none); browser-python's `site-video` job runs
    it, fails on a skip, and runs the spec's browser-only controls."""

    def test_the_job_runs_the_browser_tests_and_the_controls_and_a_skip_fails_it(self):
        import yaml
        jobs = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))['jobs']
        job = jobs['site-video']
        steps = {s.get('name'): s for s in job['steps']}
        self.assertIn('tests/test_hero_video_browser.py', steps['Video tests']['run'].split())
        self.assertIn("ET.parse('video.xml')", steps['No test may be skipped']['run'])
        self.assertIn('sys.exit(1 if skipped or failed or not cases else 0)', steps['No test may be skipped']['run'])
        self.assertEqual(steps['Negative controls (browser)']['env']['NC_ENV'], 'browser')
        self.assertIn('run_negative_controls.py hero_video_137', steps['Negative controls (browser)']['run'])
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])


if __name__ == '__main__':
    unittest.main()
