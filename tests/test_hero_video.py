"""Warehouse 137 (the owner, 2026-12-04, inbox/011 order 3): the hero's background video, without a browser.

The real path: section_library.page() renders the owner's law-firm demo content with the video that hero_video.carry made
from a real MP4 (tests/fixtures/hero_video, synthetic gradients made locally with ffmpeg 6.1.1: no third-party footage);
repository_assets carries the file and materialize() writes its bytes; the repository's own fixed server (render.APP_PY)
serves it; the blocking gates (G3, G4, G5), the G-APPLE static check and the 45,000-character cut judge the page. The
browser half (it plays, it pauses, a phone and reduced motion fetch nothing) is tests/test_hero_video_browser.py.

The gate is a canonical-form gate (PR #660, the decision of 2026-12-05): a file is carried only when hero_video.write(
hero_video.read(file)) is the file. The fixtures are therefore written by scripts/make_hero_video_fixture.py (ffmpeg 6.1.1,
-bf 0, main profile, remuxed into the platform's layout); the review files of rounds 1 to 5 stay as the refusal corpus.

Fixture facts, measured with ffprobe 6.1.1 when they were made (2026-12-05):
  ok.mp4              h264 main 1280x720 4.000 s, 96 frames   88,362 bytes   (the page's video)
  crop_322x182.mp4    h264 main  322x182 1.000 s              (a coded 336x192 picture, cropped)
  crop_1278x718.mp4   h264 main 1278x718 1.000 s              (a coded 1280x720 picture, cropped)
  poster.jpg          the first frame of ok.mp4
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import random
import re
import struct
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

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
    def test_the_fixture_is_read_from_its_own_bytes_as_ffprobe_read_it(self):
        self.assertEqual(HV.probe(OK), {'seconds': 4.0, 'width': 1280, 'height': 720, 'codec': 'avc1'})
        self.assertEqual(HV.check(OK)['bytes'], 88_362)
        self.assertEqual(HV.check(OK)['sha256'], hashlib.sha256(OK).hexdigest())
        for name, size in {'crop_322x182.mp4': (322, 182), 'crop_1278x718.mp4': (1278, 718)}.items():   # an SPS cropped under 16 px
            with self.subTest(name):
                got = HV.check((FIX / name).read_bytes())
                self.assertEqual((got['width'], got['height'], got['seconds']), (*size, 1.0))

    def assertRefused(self, data: bytes, code: str):
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check(data)
        self.assertEqual(caught.exception.code, code, caught.exception)
        self.assertTrue(caught.exception.reason and caught.exception.reason_he)
        return caught.exception

    def test_a_file_over_2_mb_is_refused_and_one_of_exactly_2_mb_is_not(self):
        exact = of_size(HV.MAX_BYTES)
        self.assertEqual(len(exact), 2_000_000)
        self.assertEqual(HV.check(exact)['bytes'], 2_000_000)
        refused = self.assertRefused(of_size(HV.MAX_BYTES + 1), 'too_large')
        self.assertIn('2,000,001 bytes is over the limit of 2,000,000', refused.reason)
        self.assertIn('2 MB', refused.reason_he)
        meta = dict(HV.check(OK), bytes=2_000_001, src='assets/148ai-video-1.mp4')
        with self.assertRaises(HV.VideoRefused):
            HV.within(meta)            # the page's own facts are held to the same limit

    def test_a_video_over_10_seconds_is_refused_with_its_length(self):
        refused = self.assertRefused(HV.write(facts(3, runs=[(3, 2200)])), 'too_long')       # 3 x 2200 / 600 = 11 s
        self.assertIn('11.0 s is over the limit of 10 s', refused.reason)
        self.assertEqual(HV.check(HV.write(facts(3, runs=[(3, 2000)])))['seconds'], 10.0)    # exactly 10 s is a file
        # 10.0004 s rounds to 10.0: the exact length is what is judged, not its rounding
        self.assertRefused(HV.write(facts(2, timescale=90_000, runs=[(2, 450_018)])), 'too_long')

    def test_a_video_over_720p_is_refused_with_its_size(self):
        refused = self.assertRefused(HV.write(facts(sps=crafted_sps(mbs=(80, 80)))), 'too_big_resolution')    # 1280x1280
        self.assertIn('1280x1280 is over 720p', refused.reason)
        self.assertEqual(HV.check(HV.write(facts(sps=crafted_sps(mbs=(45, 80)))))['height'], 1280)           # 720x1280 is a phone's
        coded = self.assertRefused(with_sps(HV.write(facts()), crafted_sps(mbs=(120, 68), crop=(0, 0, 0, 4))), 'too_big_resolution')
        self.assertIn('1920x1088 as coded (before cropping) is over 720p', coded.reason)          # a 1080p picture, cropped
        self.assertRefused(with_sps(HV.write(facts()), crafted_sps(mbs=(81, 2))), 'too_big_resolution')      # 1296 px: no crop of < 16 px saves it

    def test_a_video_that_is_not_h264_is_refused(self):
        self.assertRefused((FIX / 'mpeg4.mp4').read_bytes(), 'not_canonical')       # mp4v: not the layout
        meta = dict(HV.check(OK), codec='mp4v', src='assets/148ai-video-1.mp4')
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.within(meta)                                                          # a page that says another codec
        self.assertEqual(caught.exception.code, 'not_h264')

    def test_a_file_that_is_not_an_mp4_or_cannot_be_read_is_refused_never_dropped(self):
        self.assertRefused(POSTER, 'not_mp4')
        self.assertRefused(b'', 'empty')
        self.assertRefused(OK[:200], 'not_canonical')
        at = OK.index(b'moov') - 4                        # the moov box says it runs past the end of the file
        self.assertRefused(OK[:at] + struct.pack('>I', len(OK)) + OK[at + 4:], 'not_canonical')
        self.assertRefused(OK[:OK.index(b'stsz') + 14], 'not_canonical')       # cut inside a table: its box runs past the end

    def test_the_worst_canonical_file_is_accepted_and_the_loop_over_its_nal_units_is_bounded(self):
        # one sample of 2 MB made of 6-byte NAL units (the most steps a file can make: a slice needs its header byte and a slice type)
        tiny = struct.pack('>I', 2) + SLICE
        head = len(HV.write(facts(1, sizes=[0], payload=b'')))
        n = (HV.MAX_BYTES - head) // len(tiny)
        data = HV.write(facts(1, sizes=[n * len(tiny)], payload=tiny * n))
        self.assertLessEqual(len(data), HV.MAX_BYTES)
        self.assertEqual(HV.check(data)['seconds'], round(20 / 600, 3))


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


def crafted_sps(ident: int = 0, profile: int = 77, mbs=(2, 2), aspect: tuple | None = None, interlaced: bool = False,
                crop=(0, 0, 0, 0), frame_bits: int = 0, poc_type: int = 2, poc_lsb: int = 0, cycle: int = 0, refs: int = 1) -> bytes:
    """An SPS NAL unit of a picture of mbs[0] x mbs[1] macroblocks (default 32x32). `profile` 66 or 77 are the platform's
    (no chroma block); 100 writes the High chroma block. `aspect` is the VUI's (aspect_ratio_idc,) or (255, sar_width,
    sar_height); `interlaced` clears frame_mbs_only_flag; `crop` is (left, right, top, bottom) in units of 2 pixels."""
    w = _Bits()
    w.u(8, profile), w.u(16, 0x001f), w.ue(ident)
    if profile >= 100:
        w.ue(1), w.ue(0), w.ue(0), w.u(1, 0), w.u(1, 0)      # 4:2:0, 8-bit, no bypass, no scaling matrices
    w.ue(frame_bits), w.ue(poc_type)                         # log2_max_frame_num_minus4, pic_order_cnt_type (2 unless asked)
    if poc_type == 0:
        w.ue(poc_lsb)                                        # log2_max_pic_order_cnt_lsb_minus4
    elif poc_type == 1:
        w.u(1, 0), w.se(0), w.se(0), w.ue(cycle)             # delta_pic_order_always_zero, two offsets, the cycle's length
        for _ in range(cycle):
            w.se(0)
    w.ue(refs), w.u(1, 0)                                    # reference frames (one unless asked), no gaps
    w.ue(mbs[0] - 1), w.ue(mbs[1] - 1)
    w.u(1, 0 if interlaced else 1)
    if interlaced:
        w.u(1, 0)                                            # mb_adaptive_frame_field_flag
    w.u(1, 1)                                                # direct_8x8_inference_flag
    if any(crop):
        w.u(1, 1)
        for c in crop:
            w.ue(c)
    else:
        w.u(1, 0)
    if aspect is None:
        w.u(1, 0)
    else:
        w.u(1, 1), w.u(1, 1), w.u(8, aspect[0])
        if aspect[0] == 255:
            w.u(16, aspect[1]), w.u(16, aspect[2])
    return b'\x67' + w.data()


PPS = bytes([0x68, 0xce, 0x3c, 0x80])
SLICE = b'\x41\x9a'                       # a NAL unit of type 1 (a non-IDR slice): first_mb_in_slice 0, slice_type 5 (P)


def slice_of(slice_type: int, header: int = 0x41) -> bytes:
    """A slice NAL unit whose header says first_mb_in_slice 0 and `slice_type` (the rest of a real slice is not needed to be read)."""
    w = _Bits()
    w.ue(0), w.ue(slice_type)
    return bytes([header]) + w.data()


def sample_of(*nals: bytes) -> bytes:
    """A sample: NAL units, each with its 4-byte length."""
    return b''.join(struct.pack('>I', len(n)) + n for n in nals)


def facts(count: int = 4, sps: bytes | None = None, **over) -> dict:
    """The facts of a small synthetic file (32x32, `count` samples of 1/30 s) in the form `hero_video.write` takes."""
    one = sample_of(SLICE)
    f = {'timescale': 600, 'runs': [(count, 20)], 'sync': [1], 'sizes': [len(one)] * count, 'sps': sps or crafted_sps(),
         'pps': PPS, 'payload': one * count}
    f.update(over)
    return f


SAMPLE_FACTS = facts(4, sync=[1, 3])


def of_size(total: int) -> bytes:
    """A canonical file of exactly `total` bytes: one sample whose slice NAL unit is as long as that needs."""
    def build(pad: int) -> bytes:
        nal = SLICE + b'\xff' * pad          # no 00 00 0x inside a NAL unit
        return HV.write(facts(1, sizes=[4 + len(nal)], payload=sample_of(nal)))
    return build(total - len(build(0)))


# ---- editing a file's box tree (the file stays a file: the sizes above the edit and the chunk offset follow it) --------
_INSIDE = {b'stsd': 8, b'avc1': 78}       # bytes of a box's body that come before its child boxes


def edit(data: bytes, path: list, *, body: bytes | None = None, append: bytes = b'') -> bytes:
    """The file with the box at `path` (names from the top, each below the one before) holding `body` instead of its own, or
    with `append` after its body (path [] is the end of the file). The sizes of the boxes above it and the stco offset move
    with the edit, so a refusal is for what was put in and not for a size that no longer fits."""
    start, end, chain = 0, len(data), []
    for name in path:
        i = start
        while i + 8 <= end and data[i + 4:i + 8] != name:
            i += struct.unpack('>I', data[i:i + 4])[0]
        size = struct.unpack('>I', data[i:i + 4])[0]
        chain.append((i, size))
        start, end = i + 8 + _INSIDE.get(name, 0), i + size
    old = data[chain[-1][0] + 8:chain[-1][0] + chain[-1][1]] if chain else b''
    new = body if body is not None else old + append
    if not chain:
        return data + append
    first = chain[-1][0] + 8
    out = data[:first] + new + data[chain[-1][0] + chain[-1][1]:]
    delta = len(new) - len(old)
    for at, size in chain:
        out = out[:at] + struct.pack('>I', size + delta) + out[at + 4:]
    if path[0] == b'moov':
        at = out.index(b'stco') + 12
        out = out[:at] + struct.pack('>I', struct.unpack('>I', out[at:at + 4])[0] + delta) + out[at + 4:]
    return out


STBL = [b'moov', b'trak', b'mdia', b'minf', b'stbl']


def with_sps(data: bytes, sps: bytes) -> bytes:
    """The file with another SPS in its avcC (the rest as it was): a refusal is for the SPS, not for a size or a copy."""
    avcc = bytes([1, sps[1], sps[2], sps[3], 0xff, 0xe1]) + struct.pack('>H', len(sps)) + sps + b'\x01' + struct.pack('>H', len(PPS)) + PPS
    return edit(data, STBL + [b'stsd', b'avc1', b'avcC'], body=avcc)


# the files the gate must refuse: the lenient parser's review files (rounds 1 to 5), each a crafted file a player reads past a
# limit. They are not in the platform's layout, so each is refused as `not_canonical` whatever it does
REFUSED = ('a1_hdlr_meta', 'a2_no_hdlr', 'audio_first', 'b_two_stsd', 'big', 'big1080_lie360', 'c2_inband_differs', 'c3_avc3',
           'c_inband_sps', 'crop_444_642x362', 'd2_dup_stts', 'e_crop_from_1080', 'f_elst_x6', 'frag', 'g_two_moov', 'long',
           'long30_lie5', 'mpeg4', 'r4_x1_sar4', 'r4_x2_audio60', 'r4_x3_udta_trak', 'r4_x4_ctts_last_60', 'r4_x5_stz2',
           'r4_x6_stsc_dup', 'r4_x7_ctts_30s', 'r4_x9_mvex_udta', 'poly1080', 'preorder', 'ps_sps', 'r6_bframes', 'two_tracks',
           'r5_c1_ctts_all_plus60_no_elst', 'r5_c7_stts_one_of_300', 'r5_p1_x9_udta_overrun_tail', 'r5_p3_udta_elst_repeat8',
           'r5_p5_entry_udta_pasp4', 'r5_p7_x5_stz2_in_udta_overrun')
GOOD = ('ok', 'crop_322x182', 'crop_1278x718')
# SHA-256 of write(SAMPLE_FACTS): a change of the layout is a change of this number, and of hero_video.LAYOUT (round 6: the test slice is
# now b'\x41\x9a', a P slice the gate can read the type of; write() itself is unchanged, so LAYOUT stays 1)
LAYOUT_DIGEST = '8a78a2b7ba0bd134d29564aa203ecbf14ffdc7823a887df95c12a566382e0390'


class TheOneLayout(unittest.TestCase):
    """The decision of 2026-12-05 (PR #660, review 5): the platform carries ONE MP4 layout, the one hero_video.write makes of a
    file's facts. A file is accepted only when write(read(file)) is the file, its samples tile the mdat box and hold slice
    NAL units only, and its facts are within the limits. So there is no box a player reads and the gate does not: a box the
    layout does not have makes the file another file. Files here are written by `write` (facts()), then edited by one thing."""

    def refused(self, data: bytes, code: str = 'not_canonical') -> HV.VideoRefused:
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.check(data)
        self.assertEqual(caught.exception.code, code, caught.exception)
        self.assertTrue(caught.exception.reason and any('֐' <= c <= '׿' for c in caught.exception.reason_he))
        return caught.exception

    def test_the_fixtures_are_their_own_rewrite_and_the_layout_is_pinned(self):
        self.assertEqual(HV.LAYOUT, 1)
        for name in GOOD:
            data = (FIX / f'{name}.mp4').read_bytes()
            with self.subTest(name):
                self.assertEqual(HV.write(HV.read(data)), data)
        self.assertEqual(hashlib.sha256(HV.write(SAMPLE_FACTS)).hexdigest(), LAYOUT_DIGEST)
        self.assertEqual(HV.write(HV.read(HV.write(SAMPLE_FACTS))), HV.write(SAMPLE_FACTS))
        self.assertEqual(HV.check(HV.write(SAMPLE_FACTS))['seconds'], round(80 / 600, 3))

    def test_every_review_file_and_every_other_file_of_the_corpus_is_refused_and_nothing_else_is_there(self):
        self.assertEqual(sorted(p.stem for p in FIX.glob('*.mp4')), sorted(GOOD + REFUSED))
        for name in REFUSED:
            with self.subTest(name):
                data = (FIX / f'{name}.mp4').read_bytes()
                reason = self.refused(data).reason
                self.assertTrue(reason)
                with self.assertRaises(RA.AssetCarryError):
                    RA.decode('assets/148ai-video-1.mp4', TheOneGateOfTheEnvelope().envelope_of(data))

    def test_no_single_byte_of_the_header_changes_the_facts_past_a_limit(self):
        data = HV.write(SAMPLE_FACTS)
        head = data.index(b'mdat') + 4                       # the header: every byte before the mdat payload
        stss = data.index(b'stss') + 12
        allowed = [(data.index(SAMPLE_FACTS['sps']), data.index(SAMPLE_FACTS['sps']) + len(SAMPLE_FACTS['sps'])),
                   (data.index(PPS), data.index(PPS) + len(PPS)), (stss, stss + 4 * len(SAMPLE_FACTS['sync']))]
        accepted = set()
        for at in range(head):
            for value in {0, 1, 0x80, 0xff, data[at] ^ 1, data[at] ^ 0x80, (data[at] + 1) & 255, (data[at] - 1) & 255} - {data[at]}:
                mutant = data[:at] + bytes([value]) + data[at + 1:]
                try:
                    meta = HV.check(mutant)
                except HV.VideoRefused:
                    continue
                accepted.add(at)
                self.assertTrue(any(a <= at < b for a, b in allowed), f'byte {at} -> {value:#x} is accepted outside the SPS, PPS and stss')
                HV.within(meta)                               # the facts of what was accepted are within every limit
                self.assertEqual(HV.write(HV.read(mutant)), mutant)
        self.assertTrue(accepted, 'the test never saw an accepted change: it tests nothing')
        self.assertLess(len(accepted), 20)

    def test_two_thousand_seeded_insertions_deletions_truncations_and_appends_are_refused(self):
        data, rng, kinds = HV.write(SAMPLE_FACTS), random.Random(660), set()
        for _ in range(2000):
            kind, at = rng.choice(('insert', 'delete', 'truncate', 'append')), rng.randrange(len(data))
            kinds.add(kind)
            mutant = {'insert': data[:at] + bytes([rng.randrange(256)]) + data[at:], 'delete': data[:at] + data[at + 1:],
                      'truncate': data[:at], 'append': data + bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9)))}[kind]
            with self.subTest(kind=kind, at=at), self.assertRaises(HV.VideoRefused):
                HV.check(mutant)
        self.assertEqual(kinds, {'insert', 'delete', 'truncate', 'append'})

    def test_every_prefix_of_a_file_raises_a_video_refused_and_nothing_else(self):
        for data, step, dense in ((HV.write(SAMPLE_FACTS), 1, 10 ** 9), (OK, 211, 2000)):
            at = 0
            while at < len(data):
                with self.subTest(at=at), self.assertRaises(HV.VideoRefused):
                    HV.check(data[:at])
                at += 1 if at < dense else step

    def test_a_translated_struct_error_is_unreadable_never_a_stray_exception(self):
        # no file reaches this (the tests above found none); it is the last line of "every failure is a refusal"
        for exc in (struct.error('short'), IndexError('out')):
            with self.subTest(exc=type(exc).__name__), mock.patch.object(HV, 'read', side_effect=exc):
                self.assertEqual(self.refused(OK, 'unreadable').code, 'unreadable')

    def test_a_box_the_layout_does_not_have_is_refused_wherever_it_is_put(self):
        data = HV.write(SAMPLE_FACTS)
        self.assertEqual(HV.check(edit(data, STBL, append=b'')), HV.check(data))          # the editor itself changes nothing
        free = struct.pack('>I4s', 8, b'free')
        elst = struct.pack('>I4sII', 16, b'elst', 0, 0)
        for what, (path, box) in {
            'a ctts (composition offsets)': (STBL, struct.pack('>I4sII', 16, b'ctts', 0, 0)),
            'an edts with an elst': ([b'moov', b'trak'], struct.pack('>I4s', 24, b'edts') + elst),
            'an elst inside a udta': ([b'moov', b'trak'], struct.pack('>I4s', 32, b'udta') + struct.pack('>I4s', 24, b'edts') + elst),
            'a udta in the movie': ([b'moov'], struct.pack('>I4s', 24, b'udta') + free + free),
            'a udta in the track': ([b'moov', b'trak'], struct.pack('>I4s', 24, b'udta') + free + free),
            'a udta that ends in a box that overruns it': ([b'moov'], struct.pack('>I4s', 16, b'udta') + struct.pack('>I4s', 256, b'free')),
            'a free box in the movie': ([b'moov'], free),
            'a pasp in the sample entry': (STBL + [b'stsd', b'avc1'], struct.pack('>I4sII', 16, b'pasp', 4, 1)),
            'a pasp in a udta in the sample entry': (STBL + [b'stsd', b'avc1'], struct.pack('>I4s', 24, b'udta') + struct.pack('>I4sII', 16, b'pasp', 4, 1)),
            'a trailing moof': ([], struct.pack('>I4s', 8, b'moof')),
            'a top-level free box': ([], free),
            'a stz2': (STBL, struct.pack('>I4s', 12, b'stz2') + bytes(4)),
            'a second stts': (STBL, struct.pack('>I4s', 16, b'stts') + bytes(8)),
            'a co64': (STBL, struct.pack('>I4s', 16, b'co64') + bytes(8)),
            'an mvex': ([b'moov'], struct.pack('>I4s', 8, b'mvex')),
        }.items():
            with self.subTest(what):
                self.refused(edit(data, path, append=box))

    def test_a_second_full_track_is_refused(self):
        data = HV.write(SAMPLE_FACTS)
        a = data.index(b'trak') - 4
        trak = data[a:a + struct.unpack('>I', data[a:a + 4])[0]]
        self.refused(edit(data, [b'moov'], append=trak))

    def test_the_durations_must_cover_every_sample_once_and_be_positive(self):
        self.refused(HV.write(facts(3, runs=[(1, 20)])))                         # the stts covers 1 of 3 samples (review 5: c7)
        self.refused(HV.write(facts(3, runs=[(2, 20)])))
        self.refused(HV.write(facts(3, runs=[(4, 20)])))
        self.refused(HV.write(facts(3, runs=[(3, 0)])))                          # a zero duration
        self.refused(HV.write(facts(3, runs=[(0, 20), (3, 20)])))                # an empty run
        self.refused(HV.write(facts(3, timescale=90_000, runs=[(3, 900_001)])), 'too_long')     # one sample longer than the whole limit
        self.refused(HV.write(facts(3, timescale=0)))
        self.refused(HV.write(facts(3, timescale=90_001)))
        self.refused(HV.write(facts(0, sizes=[], payload=b'', runs=[])))         # no sample at all

    def test_a_sample_holds_slice_nal_units_and_nothing_else(self):
        for byte in (0x41, 0x65, 0x21, 0x01, 0x05):                              # types 1 and 5, any nal_ref_idc
            with self.subTest(byte=byte):
                one = sample_of(bytes([byte, 0x9a]))
                self.assertEqual(HV.check(HV.write(facts(2, sizes=[len(one)] * 2, payload=one * 2)))['codec'], 'avc1')
        for byte in (0x00, 0x02, 0x03, 0x04, 0x06, 0x07, 0x08, 0x09, 0x0b, 0x0c, 0x67, 0x68, 0x81, 0xc1):    # SEI, SPS, PPS, AUD, forbidden bit
            with self.subTest(byte=byte):
                hidden = sample_of(SLICE, bytes([byte, 0, 0]))
                self.refused(HV.write(facts(1, sizes=[len(hidden)], payload=hidden)))
        spare = facts(2, payload=sample_of(SLICE) * 2 + b'\x00\x00\x00\x02\x41\x00')       # bytes after the last sample (review 5: dos files)
        self.assertIn('belong to no sample', self.refused(HV.write(spare)).reason)
        one = sample_of(SLICE)
        self.refused(HV.write(facts(2, sizes=[len(one) + 1, len(one) - 1])))     # samples that cut a NAL unit
        self.refused(HV.write(facts(1, sizes=[len(one)], payload=struct.pack('>I', 9) + b'\x41\x00')))    # a NAL unit longer than its sample
        self.refused(HV.write(facts(1, sizes=[3], payload=b'\x00\x00\x00')))      # a sample under 5 bytes
        self.refused(HV.write(facts(2, sizes=[len(one), 0], payload=one)))        # an empty sample: no NAL unit, no frame
        # a NAL unit that runs on into the next sample and ends exactly where it ends: the payload tiles, the samples do not
        over = struct.pack('>I', 8) + b'\x41' + bytes(7)
        self.assertIn('do not fill it', self.refused(HV.write(facts(2, sizes=[6, 6], payload=over))).reason)
        self.refused(HV.write(facts(1, sizes=[len(one) + 99])))                   # a sample past the mdat box

    def test_the_sync_samples_start_at_1_and_rise_within_the_samples(self):
        self.assertEqual(HV.check(HV.write(facts(4, sync=[1, 2, 4])))['codec'], 'avc1')
        for sync in ([], [2], [1, 1], [3, 1], [1, 5], [0, 1], [1, 3, 2]):
            with self.subTest(sync=sync):
                self.refused(HV.write(facts(4, sync=sync)))

    def test_the_tables_are_bounded(self):
        n, one = HV.MAX_SAMPLES, sample_of(SLICE)
        self.assertEqual(HV.check(HV.write(facts(n, runs=[(n, 5)], sizes=[len(one)] * n, payload=one * n)))['seconds'], 10.0)
        over = HV.write(facts(n + 1, runs=[(n + 1, 5)], sizes=[len(one)] * (n + 1), payload=one * (n + 1)))
        self.assertIn('more than 1200 rows', self.refused(over).reason)

    def test_the_sps_must_be_baseline_or_main_progressive_square_and_cropped_under_16_pixels(self):
        good = HV.write(facts())
        for name, sps, size in (('baseline', crafted_sps(profile=66), (32, 32)), ('main', crafted_sps(profile=77), (32, 32)),
                                ('a 1:1 pixel (code 1)', crafted_sps(aspect=(1,)), (32, 32)),
                                ('a 1:1 pixel (code 0, unspecified)', crafted_sps(aspect=(0,)), (32, 32)),
                                ('a 3:3 pixel (code 255)', crafted_sps(aspect=(255, 3, 3)), (32, 32)),
                                ('a 14 px crop on the right', crafted_sps(mbs=(3, 2), crop=(0, 7, 0, 0)), (34, 32)),
                                ('a 14 px crop below', crafted_sps(mbs=(3, 3), crop=(0, 0, 0, 7)), (48, 34)),
                                ('a crop right and below', crafted_sps(mbs=(3, 3), crop=(0, 2, 0, 3)), (44, 42))):
            with self.subTest(name):
                got = HV.check(HV.write(facts(sps=sps)))
                self.assertEqual((got['width'], got['height']), size)
        for name, sps, word in (('High profile (a chroma block)', crafted_sps(profile=100), 'profile 100'),
                                ('High 4:4:4', crafted_sps(profile=244), 'profile 244'), ('extended', crafted_sps(profile=88), 'profile 88'),
                                ('interlaced', crafted_sps(interlaced=True), 'interlaced'),
                                ('a 16 px crop', crafted_sps(mbs=(3, 2), crop=(0, 8, 0, 0)), 'crops'),
                                ('a 16 px crop below', crafted_sps(mbs=(3, 3), crop=(0, 0, 0, 8)), 'crops'),
                                ('a crop that leaves nothing', crafted_sps(mbs=(1, 1), crop=(0, 8, 0, 0)), 'crops')):
            with self.subTest(name):
                self.assertIn(word, self.refused(with_sps(good, sps)).reason)
        for name, sps in (('a 4:1 pixel', crafted_sps(aspect=(255, 4, 1))), ('a 4:3 pixel (code 5)', crafted_sps(aspect=(5,))),
                          ('a pixel of 0:0', crafted_sps(aspect=(255, 0, 0))), ('a 3:0 pixel', crafted_sps(aspect=(255, 3, 0)))):
            with self.subTest(name):
                self.refused(with_sps(good, sps), 'non_square_pixels')
        for name, sps in (('an SPS that ends early', crafted_sps()[:6]), ('no SPS but a PPS', b'\x68' + crafted_sps()[1:]),
                          ('an SPS of 4 bytes', crafted_sps()[:4]), ('an SPS over 128 bytes', crafted_sps() + bytes(130))):
            with self.subTest(name):
                self.refused(with_sps(good, sps), 'unreadable')
        pps = lambda body: edit(good, STBL + [b'stsd', b'avc1', b'avcC'], body=bytes([1, 0x4d, 0, 0x1f, 0xff, 0xe1]) + struct.pack(  # noqa: E731
            '>H', len(SAMPLE_FACTS['sps'])) + SAMPLE_FACTS['sps'] + b'\x01' + struct.pack('>H', len(body)) + body)
        self.assertEqual(HV.check(pps(PPS))['width'], 32)
        for name, body in (('a PPS that is an SPS', b'\x67\xce\x3c\x80'), ('an empty PPS', b''), ('a PPS over 128 bytes', b'\x68' + bytes(128))):
            with self.subTest(name):
                self.refused(pps(body))


    # ---- round 6 of PR #660 (the reviewer's comment 7431313318): the gate's numbers are the player's ----------------------
    def test_the_size_the_gate_reports_is_the_one_the_players_draws_so_a_crop_is_right_and_below_only(self):
        # F1: FFmpeg drops a left crop that would break alignment (Chromium 158 drew 1280x720 for a file the gate called 1266x720),
        # and x264 crops only the right and the bottom: a crop on the left or the top is not carried
        good = HV.write(facts())
        for name, crop in (('left 14 px', (7, 0, 0, 0)), ('left 6 px', (3, 0, 0, 0)), ('left 2 px', (1, 0, 0, 0)),
                           ('top 14 px', (0, 0, 7, 0)), ('top 2 px', (0, 0, 1, 0)), ('left and top', (1, 1, 1, 1))):
            with self.subTest(name):
                reason = self.refused(with_sps(good, crafted_sps(mbs=(3, 3), crop=crop))).reason
                self.assertIn('crops on the left', reason)
        for name, crop, size in (('right', (0, 7, 0, 0), (34, 48)), ('below', (0, 0, 0, 7), (48, 34)), ('both', (0, 3, 0, 5), (42, 38))):
            with self.subTest(name):
                got = HV.check(HV.write(facts(sps=crafted_sps(mbs=(3, 3), crop=crop))))
                self.assertEqual((got['width'], got['height']), size)
        # the fixtures the browser test plays have the sizes ffprobe 6.1.1 and Chromium 158 report (test_hero_video_browser)
        for name, size in (('ok', (1280, 720)), ('crop_322x182', (322, 182)), ('crop_1278x718', (1278, 718))):
            got = HV.probe((FIX / f'{name}.mp4').read_bytes())
            self.assertEqual((got['width'], got['height']), size, name)

    def test_a_slice_that_is_shown_out_of_decode_order_is_refused_so_there_are_no_b_frames(self):
        # N1: a B slice (1, 6), SP (3, 8) or SI (4, 9) has a player show the frames in another order than the file holds them
        for st in (0, 2, 5, 7):                                                  # P and I, in both forms of the standard
            with self.subTest(slice_type=st):
                one = sample_of(slice_of(st))
                self.assertEqual(HV.check(HV.write(facts(2, sizes=[len(one)] * 2, payload=one * 2)))['codec'], 'avc1')
        idr = sample_of(slice_of(7, 0x65))
        self.assertEqual(HV.check(HV.write(facts(2, sizes=[len(idr)] * 2, payload=idr * 2)))['codec'], 'avc1')
        for st in (1, 3, 4, 6, 8, 9, 10, 31):                                    # 10 and over are no slice type at all
            with self.subTest(slice_type=st):
                one = sample_of(slice_of(2), slice_of(st))                       # the B slice is the second NAL unit of the sample
                reason = self.refused(HV.write(facts(2, sizes=[len(one)] * 2, payload=one * 2))).reason
                self.assertIn(f'slice_type {st}', reason)
                self.assertIn('no B-frames', reason)
        # the reviewer's own file (x264 -bf 3, remuxed with the ctts check skipped: Chromium drops frames out of order from it)
        # (it is refused by its SPS now: x264 writes pic_order_cnt_type 0 when it uses B-frames; the slice_type check above is the
        # second line, for a B slice in a stream whose SPS says type 2)
        self.assertIn('pic_order_cnt_type 0', self.refused((FIX / 'r6_bframes.mp4').read_bytes()).reason)
        short = sample_of(b'\x41')                                              # a slice with no slice header byte at all
        self.assertIn('no slice header', self.refused(HV.write(facts(1, sizes=[len(short)], payload=short))).reason)
        cut = sample_of(b'\x41\x00')                                            # a header that ends before its codes do: a slice's message
        refused = self.refused(HV.write(facts(1, sizes=[len(cut)], payload=cut)), 'unreadable')
        self.assertIn('the slice header ends early', refused.reason)
        self.assertNotIn('sequence parameter set', refused.reason)
        far = sample_of(slice_of(2), b'\x41\x10\x68')                            # first_mb_in_slice 7 in a picture of 4 macroblocks (32x32)
        self.assertIn('starts at macroblock', self.refused(HV.write(facts(1, sizes=[len(far)], payload=far))).reason)

    def test_an_sps_a_decoder_refuses_is_refused_here_and_only_the_order_of_decoding_is_carried(self):
        # N2 (round 6) and S1 (round 7): the clamp is gone with the fields it clamped: only pic_order_cnt_type 2 is carried, and in
        # it output order is decode order by the standard (types 0 and 1 give POCs a player may sort: preorder.mp4 played 38 of 72 frames)
        good = HV.write(facts())
        for name, sps in (('sps_id 31', crafted_sps(ident=31)), ('frame bits 12', crafted_sps(frame_bits=12)),
                          ('16 reference frames', crafted_sps(refs=16)), ('no reference frame', crafted_sps(refs=0))):
            with self.subTest(name):
                self.assertEqual(HV.check(with_sps(good, sps))['width'], 32)
        for name, sps, word in (('poc type 0', crafted_sps(poc_type=0, poc_lsb=4), 'pic_order_cnt_type 0'),
                                ('poc type 1', crafted_sps(poc_type=1), 'pic_order_cnt_type 1'),
                                ('poc type 1 with a cycle of 255', crafted_sps(poc_type=1, cycle=255), 'pic_order_cnt_type 1'),
                                ('poc type 1 with a cycle of 300', crafted_sps(poc_type=1, cycle=300), 'pic_order_cnt_type 1'),
                                ('poc type 3', crafted_sps(poc_type=3), 'pic_order_cnt_type 3'),
                                ('poc type 7', crafted_sps(poc_type=7), 'pic_order_cnt_type 7'),
                                ('sps_id 32', crafted_sps(ident=32), 'seq_parameter_set_id 32'),
                                ('sps_id 200', crafted_sps(ident=200), 'seq_parameter_set_id 200'),
                                ('frame bits 13', crafted_sps(frame_bits=13), 'log2_max_frame_num_minus4 13'),
                                ('frame bits 40', crafted_sps(frame_bits=40), 'log2_max_frame_num_minus4 40'),
                                ('17 reference frames', crafted_sps(refs=17), 'max_num_ref_frames 17')):
            with self.subTest(name):
                self.assertIn(word, self.refused(with_sps(good, sps)).reason)
        # the reviewer's file: x264 baseline, only its SPS changed to poc type 1 with the POCs [6, -2]: the slices are unchanged
        self.assertIn('pic_order_cnt_type 1', self.refused((FIX / 'preorder.mp4').read_bytes()).reason)

    def test_an_sps_that_is_read_one_way_here_and_another_by_the_decoder_is_refused(self):
        # B1 (round 7): this parse strips `00 00 03`; FFmpeg parses the SPS again WITH those bytes when its first parse fails (more
        # than 16 reference frames). poly1080.mp4 / poly2160.mp4 read 320x240 here and decode as 1920x1080 / 3840x2160.
        # Root cause (Claude's): the gate trusted that the decoder reads the SPS the way the gate does; the decoder has two readings.
        good = HV.write(facts())
        wide = crafted_sps(mbs=(1 << 21, 2))              # a 21-zero Exp-Golomb code: the writer must put an 00 00 03 inside the fields
        # N1 (round 9, the reviewer's construction): the gate reads constraint_set flags and level_idc with `r.bits(16)` and ignores them.
        # With both bytes 00 the SPS holds `00 00` and an escape `03`, all before the gate's last bit, and every field it reads is the
        # same once the 03 is stripped: 32x32 here. The NC77 mutant ACCEPTS this file; the real gate refuses it. (`wide` below is
        # refused anyway as too_big_resolution without the rule, so it only shows the reason text.)
        plain = crafted_sps()
        level0 = plain[:2] + b'\x00\x00\x03' + plain[4:]
        self.assertEqual(level0.replace(b'\x00\x00\x03', b'\x00\x00')[1:3], b'\x4d\x00')
        refused = self.refused(with_sps(good, level0)).reason
        self.assertIn('00 00 03 at byte', refused)
        self.assertIn('could read two different SPSs', refused)
        self.assertEqual(HV._sps_info(plain.replace(b'\x1f', b'\x00', 1))[:2], (32, 32))      # level 0 without the escape byte is fine
        self.assertIn(b'\x00\x00\x03', wide)
        refused = self.refused(with_sps(good, wide)).reason
        self.assertIn('00 00 03', refused)
        self.assertIn('could read two different SPSs', refused)
        # a `00 00 03` after the last bit the gate reads (the VUI's timing, in every fixture) is fine
        for name in GOOD:
            sps = HV.read((FIX / f'{name}.mp4').read_bytes())['sps']
            with self.subTest(name):
                self.assertIn(b'\x00\x00\x03', sps)
                HV.check((FIX / f'{name}.mp4').read_bytes())
        data = (FIX / 'poly1080.mp4').read_bytes()
        self.assertIn(b'\x00\x00\x03', HV.read(data)['sps'])       # (refused by its poc type 1 first; the check above is the control)
        self.refused(data)
        self.refused(with_sps(good, crafted_sps(refs=17)))          # FFmpeg's first parse fails on this, the gate's would not

    def test_a_start_code_inside_a_nal_unit_is_refused_wherever_the_unit_is_the_sps_the_pps_or_a_sample(self):
        # round 8 B1: H.264 7.4.1 forbids 00 00 00, 00 00 01 and 00 00 02 inside a NAL unit; FFmpeg and Chromium start a NEW NAL unit at
        # one, so a second SPS (1080p), a PPS or a B slice can hide behind it: ps_sps.mp4, ps_pps.mp4, hide1080.mp4 read 640x360 here
        # and play at 1920x1080. Root cause (Claude's): the gate judged the units its length prefixes name, the decoder judges the bytes.
        good, big = HV.write(facts()), crafted_sps(mbs=(80, 45))
        for code in (b'\x00\x00\x00', b'\x00\x00\x01', b'\x00\x00\x02'):
            with self.subTest('sps', code=code):
                hidden = SAMPLE_FACTS['sps'] + code + big
                refused = self.refused(with_sps(good, hidden)).reason
                self.assertIn('SPS holds the start code', refused)
            with self.subTest('pps', code=code):
                body = PPS + code + big + code + PPS
                refused = self.refused(edit(good, STBL + [b'stsd', b'avc1', b'avcC'], body=bytes([1, 0x4d, 0, 0x1f, 0xff, 0xe1]) + struct.pack(
                    '>H', len(SAMPLE_FACTS['sps'])) + SAMPLE_FACTS['sps'] + b'\x01' + struct.pack('>H', len(body)) + body)).reason
                self.assertIn('PPS holds the start code', refused)
            with self.subTest('sample', code=code):
                hidden = sample_of(SLICE + code + big + code + PPS)
                refused = self.refused(HV.write(facts(1, sizes=[len(hidden)], payload=hidden))).reason
                self.assertIn('inside a NAL unit', refused)
        # a B slice behind the start code (the slice_type check only reads the first slice header of a unit)
        hidden = sample_of(SLICE + b'\x00\x00\x01' + slice_of(6))
        self.assertIn('inside a NAL unit', self.refused(HV.write(facts(1, sizes=[len(hidden)], payload=hidden))).reason)
        # `00 00 03` is the escape, and zeros in the length prefixes are not in a unit: both stay accepted
        escaped = sample_of(SLICE + b'\x00\x00\x03\x01\xff')
        self.assertEqual(HV.check(HV.write(facts(1, sizes=[len(escaped)], payload=escaped)))['codec'], 'avc1')
        self.assertEqual(HV.check(HV.write(facts(2)))['codec'], 'avc1')               # NAL lengths 00 00 00 02: prefixes hold zeros
        # the reviewer's real file: the avcC SPS is <640x360 SPS> 00 00 01 <1080p SPS>; Chromium 158 drew it 1920x1080
        self.assertIn('SPS holds the start code 00 00 01', self.refused((FIX / 'ps_sps.mp4').read_bytes()).reason)
        # the accepted fixtures have no such sequence in their SPS, PPS or any NAL unit (the reviewer's scan, repeated)
        for name in GOOD:
            fx = HV.read((FIX / f'{name}.mp4').read_bytes())
            with self.subTest(name):
                self.assertIsNone(HV.START_CODE.search(fx['sps']))
                self.assertIsNone(HV.START_CODE.search(fx['pps']))
                pos = 0
                for size in fx['sizes']:
                    end = pos + size
                    while pos < end:
                        n = int.from_bytes(fx['payload'][pos:pos + 4], 'big')
                        self.assertIsNone(HV.START_CODE.search(fx['payload'], pos + 4, pos + 4 + n))
                        pos += 4 + n

    def test_the_scan_for_start_codes_is_linear_and_the_worst_accepted_file_is_bounded(self):
        # one 2 MB sample of 6-byte NAL units: the most NAL units a file can have; the scan runs once per unit, over that unit only
        import time
        tiny = struct.pack('>I', 2) + SLICE
        head = len(HV.write(facts(1, sizes=[0], payload=b'')))
        n = (HV.MAX_BYTES - head) // len(tiny)
        data = HV.write(facts(1, sizes=[n * len(tiny)], payload=tiny * n))
        start = time.process_time()
        HV.check(data)
        self.assertLess(time.process_time() - start, 20)      # no wall-clock claim: the figure is in STATUS.md; this only catches a quadratic scan
        big = struct.pack('>I', 1_900_000) + SLICE + b'\xff' * 1_899_998           # one NAL unit of 1.9 MB: a single linear search
        start = time.process_time()
        HV.check(HV.write(facts(1, sizes=[len(big)], payload=big)))
        self.assertLess(time.process_time() - start, 20)

    def test_an_exp_golomb_code_of_more_than_32_zeros_is_an_unreadable_sps(self):
        # N4: `zeros > 32`: with it removed the same file is read on (its value is 2**40 - 1) and refused for another reason
        w = _Bits()
        w.u(8, 77), w.u(16, 0x001f), w.u(41, 1), w.u(40, 0)                      # seq_parameter_set_id: 40 zeros, a 1, 40 bits
        w.ue(0), w.ue(2), w.ue(1), w.u(1, 0), w.ue(1), w.ue(1), w.u(1, 1), w.u(1, 1), w.u(1, 0), w.u(1, 0)
        sps = b'\x67' + w.data()
        refused = self.refused(with_sps(HV.write(facts()), sps), 'unreadable')
        self.assertIn('over-long code', refused.reason)

    def test_a_length_has_its_own_refusal_and_a_message_that_is_true(self):
        # N3: a file with no length is not "too long"; 10 s and one tick is not "10.0 s over 10 s"; one sample over 10 s is a length
        for runs, scale in (([(1, 1)], 90_000), ([(2, 1)], 90_000), ([(1, 44)], 90_000)):      # 44 ticks = 0.49 ms
            with self.subTest(runs=runs):
                tiny = self.refused(HV.write(facts(runs[0][0], timescale=scale, runs=runs)), 'too_short')
                self.assertIn('under half a millisecond', tiny.reason)
        self.assertEqual(HV.check(HV.write(facts(1, timescale=90_000, runs=[(1, 45)])))['seconds'], 0.001)    # 0.5 ms is a length, a short one
        with self.assertRaises(HV.VideoRefused) as caught:
            HV.within(dict(TheFacts.GOOD, seconds=0))
        self.assertEqual(caught.exception.code, 'too_short')
        one_tick = self.refused(HV.write(facts(2, timescale=90_000, runs=[(1, 900_000), (1, 1)])), 'too_long')
        self.assertIn('10.000011 s is over the limit of 10 s', one_tick.reason)
        self.assertIn('10.000011', one_tick.reason_he)
        single = self.refused(HV.write(facts(1, timescale=90_000, runs=[(1, 900_001)])), 'too_long')    # one sample, longer than the limit
        self.assertIn('10.000011 s is over the limit of 10 s', single.reason)
        self.assertEqual(HV.check(HV.write(facts(1, timescale=90_000, runs=[(1, 900_000)])))['seconds'], 10.0)
        self.assertEqual(self.refused(HV.write(facts(1, timescale=1, runs=[(1, 11)])), 'too_long').code, 'too_long')

    def test_a_nal_unit_of_length_zero_is_refused_and_no_index_error_leaves_probe(self):
        # N4: `length < 1`: a zero-length NAL unit at the end of a sample read one byte past it
        one = sample_of(SLICE)
        for name, payload in (('at the end', one + struct.pack('>I', 0)), ('in the middle', one + struct.pack('>I', 0) + one)):
            with self.subTest(name):
                reason = self.refused(HV.write(facts(1, sizes=[len(payload)], payload=payload))).reason
                self.assertIn('do not fill it', reason)
        with mock.patch.object(HV, '_slice_head', side_effect=IndexError('past the sample')):
            self.assertEqual(self.refused(HV.write(facts()), 'unreadable').code, 'unreadable')    # an IndexError anywhere in the walk is a refusal

    def test_avc3_is_not_carried_because_its_parameter_sets_may_sit_in_the_samples(self):
        # N4: H264 = (b'avc1',): the facts of a page that says avc3 are refused
        self.assertEqual(HV.H264, (b'avc1',))
        meta = dict(TheFacts.GOOD)
        HV.within(meta)
        for codec in ('avc3', 'AVC1', 'avc1 ', 'hvc1'):
            with self.subTest(codec), self.assertRaises(HV.VideoRefused) as caught:
                HV.within(dict(meta, codec=codec))
            self.assertEqual(caught.exception.code, 'not_h264')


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
