"""OMNI_SITE_VIDEO=owner (omni_prod/site_video.py): a live Google video behind the hero of a site, the owner's account only.

Real paths, no provider and no money: the "Google clip" is made by ffmpeg from PIL frames (1280x720, 24 fps, WITH a sound track, as Google's own file
has), and everything after it is the production code: the loop is measured and closed, game_motion.platform_mp4 re-encodes it into the platform's one
MP4 layout, hero_video.carry/check judge it, site_art.install carries it as a repository file, and the content renderer puts it behind the headline.
The browser half (it plays on a phone, Save-Data and reduced motion keep the picture, the button pauses it) is tests/site_video_browser.cjs.
Nothing here depends on the values of site_video.CLIP.
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tempfile
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import pytest
from PIL import Image, ImageDraw

from omni_prod import game_video as GV
from omni_prod import site_art as SA
from omni_prod import site_video as SV
from omni_prod.section_library import hero_video as HV

OWNER = 'usr_GCWlMxENgr9vpwph'
CUSTOMER = 'usr_someone_else'


def needs_ffmpeg(fn):
    """No skip (law 5): a machine without ffmpeg FAILS these tests, loudly. The worker image (Dockerfile) and the CI job install it."""
    return fn


def ffmpeg_exe() -> str:
    """The ffmpeg the product itself runs (game_motion._ffmpeg: the imageio-ffmpeg package, else the PATH): the tests need no ffmpeg or ffprobe on the PATH."""
    from omni_prod import game_motion
    return game_motion._ffmpeg()


def hero_png(size=(1280, 720)) -> bytes:
    out = io.BytesIO()
    im = Image.new('RGB', size, (40, 80, 120))
    ImageDraw.Draw(im).ellipse((size[0] // 3, size[1] // 4, 2 * size[0] // 3, 3 * size[1] // 4), fill=(210, 160, 70))
    im.save(out, 'PNG')
    return out.getvalue()


def make_mp4(scene, *, frames=120, fps=24, audio=True) -> bytes:
    """The stand-in for the file Google returns: H.264 with a sound track, made by ffmpeg from the frames `scene(i, frames)` draws."""
    with tempfile.TemporaryDirectory() as d:
        for i in range(frames):
            scene(i, frames).save(os.path.join(d, f'f{i:04d}.png'))
        out = os.path.join(d, 'google.mp4')
        cmd = [ffmpeg_exe(), '-hide_banner', '-loglevel', 'error', '-y', '-framerate', str(fps), '-i', os.path.join(d, 'f%04d.png')]
        cmd += (['-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono', '-shortest', '-c:a', 'aac'] if audio else ['-an'])
        subprocess.run(cmd + ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', out], check=True)
        with open(out, 'rb') as f:
            return f.read()


def bar_scene(travel):
    """A bar that moves `travel` pixels over the clip: 0 is a perfect loop, a large number ends far from where it began."""
    def draw(i, n):
        im = Image.new('RGB', (1280, 720), (40, 80, 120))
        x = 100 + int(travel * i / max(1, n - 1))
        ImageDraw.Draw(im).rectangle((x, 0, x + 80, 720), fill=(210, 160, 70))
        return im
    return draw


def flash_scene(i, n):
    """A still picture whose last frames are another picture altogether: no cross-fade can hide it."""
    return Image.new('RGB', (1280, 720), (40, 80, 120) if i < n - 6 else (230, 230, 230))


def probe(mp4: bytes) -> dict:
    with tempfile.NamedTemporaryFile(suffix='.mp4') as f:
        f.write(mp4)
        f.flush()
        # the package's ffmpeg has no ffprobe: `ffmpeg -i` lists the streams on stderr (and exits 1 for want of an output, which is expected)
        out = subprocess.run([ffmpeg_exe(), '-hide_banner', '-i', f.name], capture_output=True, check=False)
    kinds = re.findall(r'Stream #\d+:\d+[^:]*: (Video|Audio):', out.stderr.decode('utf-8', 'replace'))
    return {'streams': [{'codec_type': k.lower()} for k in kinds]}


def fake_clip(data: bytes, *, seconds=5.0, usd='0.40', ratio='16:9'):
    width, height = (1280, 720) if ratio == '16:9' else (720, 1280)
    return SimpleNamespace(role='site-hero-16x9', data=data, seconds=seconds, width=width, height=height, audio=True, quoted_usd=Decimal(usd), price_verified=False,
                           price_source='https://third-party.example/price', request_id='int-1', sha256='0' * 64, reused=False, problems=())


class Make:
    """GV.make_clip stand-in: records what it was asked and answers with `data`."""

    def __init__(self, data=None, error=None):
        self.data, self.error, self.calls = data, error, []

    def __call__(self, studio, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return fake_clip(self.data, seconds=float(kw.get('seconds') or 5), ratio=kw.get('aspect_ratio', '16:9'))


# ---- the flag ------------------------------------------------------------------------------------------------------------------------------

def test_the_flag_is_off_by_default_and_owner_only():
    assert SV.site_video_mode({}) == 'off'
    assert not SV.site_video_enabled(OWNER, {})
    assert SV.site_video_enabled(OWNER, {'OMNI_SITE_VIDEO': 'owner'})
    assert SV.site_video_enabled(OWNER, {'OMNI_SITE_VIDEO': ' OWNER '})
    assert not SV.site_video_enabled(CUSTOMER, {'OMNI_SITE_VIDEO': 'owner'})
    assert not SV.site_video_enabled(None, {'OMNI_SITE_VIDEO': 'owner'})


def test_an_unknown_value_raises_for_the_owner_and_never_reaches_a_customer():
    for bad in ('on', 'true', '1', 'ownr', 'all'):
        with pytest.raises(ValueError, match='OMNI_SITE_VIDEO'):
            SV.site_video_mode({'OMNI_SITE_VIDEO': bad})
        with pytest.raises(ValueError, match='OMNI_SITE_VIDEO'):
            SV.site_video_enabled(OWNER, {'OMNI_SITE_VIDEO': bad})
        assert SV.site_video_enabled(CUSTOMER, {'OMNI_SITE_VIDEO': bad}) is False      # a customer's build is never read against the flag


# ---- the money -----------------------------------------------------------------------------------------------------------------------------

def test_the_estimate_is_seconds_times_the_price_plus_the_overhead_for_each_ratio():
    from omni_prod.providers.google_video import OVERHEAD_USD, PRICES
    one = PRICES['720p'].usd_per_second * 5 + OVERHEAD_USD
    assert SV.estimate_usd(5, '720p', ('16:9',)) == one
    assert SV.estimate_usd(5, '720p', ('16:9', '9:16')) == 2 * one
    assert SV.estimate_usd(8, '720p', ('16:9',)) == PRICES['720p'].usd_per_second * 8 + OVERHEAD_USD


def test_the_estimate_follows_the_one_parameter_and_an_unpriced_resolution_raises():
    with mock.patch.dict(SV.CLIP, {'seconds': 8, 'ratios': ('16:9', '9:16')}):
        assert SV.estimate_usd() == SV.estimate_usd(8, '720p', ('16:9', '9:16'))
    with pytest.raises(SV.SiteVideoError):
        SV.estimate_usd(5, '480p')                      # Google offers no 480p: it has no price (360p has one since #958)


def test_the_journal_holds_pictures_and_clips_under_the_one_cap_less_the_planner():
    from omni_prod.providers.image_provider import MemorySubmissionJournal
    inner = MemorySubmissionJournal()
    j = SV.journal_for(inner, build_id='b1', env={'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336'}, planner_usd=Decimal('0.5'))
    assert j.cap_usd == SA.MAX_BUILD_USD - Decimal('0.5')
    assert j.picture_prefix == 'b1:site-art:' and j.video_prefix == GV.video_prefix('b1')
    with pytest.raises(SV.SiteVideoError, match='planner'):
        SV.journal_for(inner, build_id='b1', env={}, planner_usd=SA.MAX_BUILD_USD)


# ---- the clip, the loop and the file ------------------------------------------------------------------------------------------------------

@needs_ffmpeg
def test_a_loop_that_already_closes_is_left_alone():
    mp4, note = SV.closed_loop(make_mp4(bar_scene(0)), seconds=5.0)
    assert note['faded'] is False and note['jump'] <= note['limit']


@needs_ffmpeg
def test_a_loop_that_jumps_is_closed_by_a_short_cross_fade_and_measured_again():
    google = make_mp4(bar_scene(600))
    m = SV._motion()
    before = SV.loop_numbers(m.decode_frames(google))
    assert before['jump'] > before['limit']
    fixed, note = SV.closed_loop(google, seconds=5.0)
    assert note['faded'] is True and note['jump_after_fade'] <= before['limit']
    after = SV.loop_numbers(m.decode_frames(fixed))
    assert after['jump'] <= before['limit'], 'the last frame of the file the visitor gets meets its first'
    assert after['max_step'] <= before['limit'], 'and the fade itself is no flash'


@needs_ffmpeg
def test_a_clip_no_cross_fade_can_close_is_refused_with_the_numbers():
    with pytest.raises(SV.SiteVideoError, match='the loop jumps') as e:
        SV.closed_loop(make_mp4(flash_scene), seconds=5.0)
    assert 'at most' in str(e.value) and 'cross-fade' in str(e.value)


@needs_ffmpeg
def test_the_file_is_the_platforms_one_layout_with_no_sound_and_the_clip_asked_for_the_picture_twice():
    hero = hero_png()
    make = Make(make_mp4(bar_scene(0)))
    out = SV.make_clip_file(SimpleNamespace(), (hero, 'image/png'), make=make)
    assert HV.check(out['mp4'])['seconds'] > 0                         # the one gate the page uses accepts it
    assert len(out['mp4']) <= HV.MAX_BYTES
    kinds = [s['codec_type'] for s in probe(out['mp4'])['streams']]
    assert kinds == ['video'], 'Google\'s own sound track is taken off'
    assert out['path'] == 'assets/148ai-video-1.mp4'
    assert out['content']['src'] == out['path']
    (call,) = make.calls
    assert call['first_frame'] == call['last_frame'] == (hero, 'image/png')          # the same picture first and last: a loop
    assert call['shows_person'] is False and call['aspect_ratio'] == '16:9' and call['resolution'] == SV.CLIP['resolution'] and call['seconds'] == SV.CLIP['seconds']
    for word in ('No person', 'no text', 'no logo', 'loop'):
        assert word in call['description']
    rep = out['report']
    assert rep['quoted_usd'] == '0.40' and rep['price_verified'] is False and rep['audio_in_clip'] is True and rep['bytes'] == len(out['mp4'])


@needs_ffmpeg
def test_a_clip_google_refuses_is_a_named_error_and_nothing_is_made():
    for code in ('refused', 'timeout', 'unknown_outcome', 'cap', 'no_price', 'spend_disabled'):
        make = Make(error=GV.VideoError(code, 'because'))
        with pytest.raises(SV.SiteVideoError, match=f'Google: {code}: because'):
            SV.make_clip_file(SimpleNamespace(), (hero_png(), 'image/png'), make=make)


def test_a_missing_ffmpeg_is_a_loud_error_not_a_silent_skip():
    with mock.patch('shutil.which', return_value=None):
        with pytest.raises(SV.SiteVideoError, match='ffmpeg'):
            SV.closed_loop(b'\x00\x00\x00\x18ftypmp42', seconds=5.0)


# ---- the build: install --------------------------------------------------------------------------------------------------------------------

def spend(**kw):
    return {'earlier': Decimal('0.134'), 'quoted': Decimal('0.0336'), 'price': Decimal('0.0336'), 'calls': 1, **kw}


def run_install(make, *, spend_=None, hero=True, planner='0', factory=None, stop=None, route='section_library', core_extra=None, **kw):
    core = SimpleNamespace(site_route=SimpleNamespace(route=route) if route else None, **(core_extra or {}))
    studio = factory or (lambda planner_usd: SimpleNamespace(planner=planner_usd))
    with mock.patch.object(GV, 'make_clip', make):
        files = SV.install(core, hero=(hero_png(), 'image/png', 1280, 720) if hero else None, spend=spend() if spend_ is None else spend_,
                           studio_factory=studio, build_id='b1', planner_usd=Decimal(planner) if planner is not None else None, stop=stop, **kw)
    return core, files


@needs_ffmpeg
def test_a_clip_is_carried_counted_and_recorded():
    make = Make(make_mp4(bar_scene(0)))
    sp = spend()
    core, files = run_install(make, spend_=sp)
    paths = [f'assets/148ai-video-{SV.PATH_INDEX[r]}.mp4' for r in SV.CLIP['ratios']]
    assert list(files) == paths and all(f[1] == 'video/mp4' for f in files.values())
    assert core.site_video['failed'] == [] and [c['path'] for c in core.site_video['clips']] == paths
    assert core.site_video_content['src'] == 'assets/148ai-video-1.mp4'
    assert hasattr(core, 'site_video_content_portrait') == ('9:16' in SV.CLIP['ratios'])
    assert sp['quoted'] == Decimal('0.0336') + Decimal('0.40') * len(paths), 'every clip is counted in the build\'s running total, so the item pictures after it see it'


@needs_ffmpeg
def test_when_the_cap_fits_only_one_clip_the_landscape_one_is_asked_and_the_other_is_said():
    ratios = ('16:9', '9:16')
    # the boundary is written in dollars (0.07 a second x 8 s + 0.05 = 0.61 a clip), not taken from estimate_usd: a test that derives its edge from the code under test moves with it
    one, both = Decimal('0.61'), Decimal('1.22')
    assert SV.estimate_usd(ratios=ratios[:1]) == one and SV.estimate_usd(ratios=ratios) == both
    # between one clip and two, after the pictures still to come. The count is the module's own MAX_SITE_IMAGES (it was a hard-coded 40; when the module said 30 the
    # margin was ten pictures too wide and this test passed under the SV19 mutation, which is why SV19 once expected only the first test to fail)
    earlier = SA.MAX_BUILD_USD - (one + both) / 2 - Decimal('0.0336') * SA.MAX_SITE_IMAGES
    make = Make(make_mp4(bar_scene(0)))
    with mock.patch.dict(SV.CLIP, {'ratios': ratios}):
        core, files = run_install(make, spend_=spend(earlier=earlier, calls=0))
    assert [k['aspect_ratio'] for k in make.calls] == ['16:9']
    assert list(files) == ['assets/148ai-video-1.mp4'] and not hasattr(core, 'site_video_content_portrait')
    assert any("only ['16:9'] is made" in f['reason'] for f in core.site_video['failed'])


def test_no_hero_picture_no_clip():
    make = Make(b'')
    core, files = run_install(make, hero=False)
    assert files == {} and make.calls == [] and 'no generated hero' in core.site_video['failed'][0]['reason']
    assert not hasattr(core, 'site_video_content')


def test_a_step_that_stopped_asks_no_clip():
    make = Make(b'')
    core, files = run_install(make, stop='an earlier picture ended with an unknown outcome (hero)')
    assert files == {} and make.calls == [] and 'unknown outcome' in core.site_video['failed'][0]['reason']


def test_a_planner_spend_that_could_not_be_read_asks_no_clip():
    make = Make(b'')
    core, files = run_install(make, planner=None)
    assert files == {} and make.calls == [] and 'planner' in core.site_video['failed'][0]['reason']


def test_a_clip_that_does_not_fit_the_cap_is_never_asked():
    make = Make(b'')
    core, files = run_install(make, spend_=spend(earlier=Decimal('2.6')))
    assert files == {} and make.calls == []
    assert 'does not fit' in core.site_video['failed'][0]['reason'] and '3.00' in core.site_video['failed'][0]['reason']


def test_the_pictures_still_to_come_are_kept_inside_the_cap_too():
    """2.0 USD spent, one clip would fit alone (2.64), but the pictures still to come (the rest of the picture slots) would not fit after it: it is not asked."""
    make = Make(b'')
    core, files = run_install(make, spend_=spend(earlier=Decimal('2.0'), price=Decimal('0.0336')))
    assert make.calls == [] and 'pictures still to come' in core.site_video['failed'][0]['reason']


def test_a_provider_that_cannot_be_built_leaves_the_picture():
    def boom(planner):
        raise RuntimeError('Google video needs durable storage')
    make = Make(b'')
    core, files = run_install(make, factory=boom)
    assert files == {} and make.calls == [] and 'durable storage' in core.site_video['failed'][0]['reason']


@needs_ffmpeg
def test_a_failed_clip_never_raises_and_is_said():
    make = Make(error=GV.VideoError('refused', 'the picture was refused'))
    core, files = run_install(make)
    assert files == {} and 'the picture was refused' in core.site_video['failed'][0]['reason']
    assert core.site_video['failed'][0]['ratio'] == '16:9' and not hasattr(core, 'site_video_content')


# ---- site_art.install and the worker ----------------------------------------------------------------------------------------------------------

def test_site_art_calls_site_video_only_for_the_owner_with_the_flag_and_a_hero():
    from tests import test_site_art as T
    calls = []
    video_open = lambda planner: calls.append(planner) or SimpleNamespace()
    with mock.patch.object(SV, 'install', lambda core, **kw: (setattr(core, 'site_video', {'mode': 'owner', 'clips': [], 'failed': []}) or {})) as inst:
        for env, user in ((T.ON, T.OWNER), ({**T.ON, 'OMNI_SITE_VIDEO': 'owner'}, T.CUSTOMER), (T.ON, T.OWNER)):
            eng = T.engine()
            T.install(eng, lambda: T.make_provider(T.Transport()), user=user, env=env, video_open=video_open)
            assert not hasattr(eng.core, 'site_video'), (env, user)
        eng = T.engine()
        T.install(eng, lambda: T.make_provider(T.Transport()), env={**T.ON, 'OMNI_SITE_VIDEO': 'owner'}, video_open=video_open)
        assert eng.core.site_video['mode'] == 'owner' and eng.core.site_art['video'] is eng.core.site_video


def test_the_flag_on_without_a_provider_factory_changes_nothing():
    from tests import test_site_art as T
    eng = T.engine()
    T.install(eng, lambda: T.make_provider(T.Transport()), env={**T.ON, 'OMNI_SITE_VIDEO': 'owner'})
    assert not hasattr(eng.core, 'site_video') and 'video' not in eng.core.site_art


# ---- the page: the real content renderer ------------------------------------------------------------------------------------------------------

class TestThePage:
    """site_content.render.render with the clip behind the hero: the hero picture is the poster, the page's script lets a phone play it, and a build
    without the clip is the page main builds."""

    @pytest.fixture(scope='class')
    def parts(self):
        from pathlib import Path
        from omni_prod.site_content import facts as Fx
        from tests.test_site_motion import IMG, PROMPT, prod_contract
        from tests.test_site_content_render import ORDER, TITLES
        root = Path(__file__).resolve().parent
        ct = prod_contract()
        doc = json.loads((root / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['scripted_content']
        kw = dict(expect_fp=ct['fingerprint'], direction='formal', year='2026', outline_titles=TITLES, order=ORDER, windows=())
        return Fx, doc, ct, kw, IMG, PROMPT

    def sheet(self, parts, video=None, set_attr=True):
        Fx, doc, ct, kw, IMG, PROMPT = parts
        sh = Fx.fact_sheet(PROMPT)
        sh.images['hero'] = dict(IMG)
        if set_attr:
            sh.video = video
        return sh

    def video(self):
        from pathlib import Path
        data = (Path(__file__).resolve().parent / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes()
        return HV.carry(data, 1)[1]

    def render(self, parts, sh):
        from omni_prod.site_content import render as R
        _, doc, ct, kw, _, _ = parts
        return R.render(doc, sh, ct, **kw)[0]

    def test_with_a_clip_the_hero_has_the_video_and_the_phone_script(self, parts):
        html = self.render(parts, self.sheet(parts, self.video()))
        assert 'data-hero-video data-hero-video-phones' in html and 'data-src="assets/148ai-video-1.mp4"' in html
        assert HV.SCRIPT_PHONES in html and HV.SCRIPT not in html
        assert 'hero-video-toggle' in html and 'aria-label="' in html
        assert '.mp4' not in html.replace('data-src="assets/148ai-video-1.mp4"', ''), 'the page never names the file in a src'

    def test_the_phone_script_drops_only_the_width_and_keeps_save_data_and_reduced_motion(self):
        assert 'min-width' not in HV.SCRIPT_PHONES and 'min-width' in HV.SCRIPT
        assert HV.SCRIPT.count(HV._WIDTH_GATE) == 1 and HV.SCRIPT.count(HV._PICK) == 1, 'the phone script is made from these two pieces of the main script'
        for cond in ('prefers-reduced-motion: reduce', 'c.saveData'):
            assert cond in HV.SCRIPT_PHONES
        gate = HV.SCRIPT_PHONES.index('return;var s=')
        assert HV.SCRIPT_PHONES.index('c.saveData') < gate < HV.SCRIPT_PHONES.index('s.src=')
        # only the width gate goes, and the one line that picks the file now picks the 9:16 one on a phone held upright
        assert HV.SCRIPT.replace('!m("(min-width: 768px)")||', '').replace('s.src=s.getAttribute("data-src");', HV.SCRIPT_PHONES[HV.SCRIPT_PHONES.index('var q9='):HV.SCRIPT_PHONES.index('v.muted=true')]) == HV.SCRIPT_PHONES

    def test_without_a_clip_the_page_is_the_page_main_builds_byte_for_byte(self, parts):
        absent = self.render(parts, self.sheet(parts, set_attr=False))
        assert self.render(parts, self.sheet(parts, None)) == absent
        assert 'data-hero-video' not in absent
        assert HV.SCRIPT not in absent and HV.SCRIPT_PHONES not in absent

    def test_a_portrait_clip_is_a_second_source_that_only_the_phone_script_picks(self, parts):
        data = (__import__('pathlib').Path(__file__).resolve().parent / 'fixtures' / 'hero_video' / 'ok.mp4').read_bytes()
        sh = self.sheet(parts, self.video())
        sh.video_portrait = HV.carry(data, 2)[1]
        html = self.render(parts, sh)
        assert 'data-src="assets/148ai-video-1.mp4" data-src-portrait="assets/148ai-video-2.mp4"' in html
        assert HV.SCRIPT_PHONES in html and 'data-src-portrait' in HV.SCRIPT_PHONES and 'data-src-portrait' not in HV.SCRIPT
        assert '(orientation: portrait) and (max-width: 767px)' in HV.SCRIPT_PHONES
        alone = self.render(parts, self.sheet(parts, self.video()))
        assert 'data-src="assets/148ai-video-1.mp4" type=' in alone and 'video-2' not in alone     # no portrait source in the markup (the script only names the attribute)

    def test_a_portrait_clip_that_is_not_the_sites_own_file_is_refused(self, parts):
        sh = self.sheet(parts, self.video())
        sh.video_portrait = dict(self.video(), src='https://example.com/x.mp4')
        with pytest.raises(Exception):
            self.render(parts, sh)

    def test_a_clip_without_a_hero_picture_is_not_shown(self, parts):
        sh = self.sheet(parts, self.video())
        sh.images.pop('hero')
        assert 'data-hero-video' not in self.render(parts, sh)

    def test_the_hero_videos_without_the_phone_mark_keep_main_script(self):
        """A video that is not the platform's own (hero_video as #660 left it) still waits for 768 px."""
        poster = {'src': 'assets/p.jpg', 'width': 100, 'height': 50}
        bg, _ = HV.markup({'src': 'assets/148ai-video-1.mp4'}, poster, 'he', str)
        assert 'data-hero-video-phones' not in bg


@needs_ffmpeg
def test_every_picture_slot_and_both_clips_together_never_pass_the_cap_of_the_build():
    """The worst build: the hero, then every other picture slot used at the quoted price, plus the clips the install bought before them. Whatever
    MAX_SITE_IMAGES is (30 on one branch, 40 on another), the sum stays within the one cap."""
    price = Decimal('0.0336')
    sp = spend(earlier=Decimal('0.134'), price=price, quoted=price, calls=1)
    make = Make(make_mp4(bar_scene(0)))
    core, files = run_install(make, spend_=sp)
    assert len(files) == len(SV.CLIP['ratios']), 'the clips of the default parameter all fit next to a full set of pictures'
    worst = sp['earlier'] + sp['quoted'] + price * (SA.MAX_SITE_IMAGES - 1)
    assert worst <= SA.MAX_BUILD_USD, (worst, SA.MAX_SITE_IMAGES)


def paid_studio(paid: dict):
    """A studio whose journal already holds the clips of an earlier attempt of this build: {ratio: usd}."""
    from omni_prod.game_video import video_prefix
    keys = {video_prefix('b1') + SV.ROLE.format(ratio=r.replace(':', 'x')): Decimal(u) for r, u in paid.items()}
    journal = SimpleNamespace(priced_at=lambda k: keys.get(k))
    return SimpleNamespace(provider=SimpleNamespace(stored=lambda k: object() if k in keys else None, journal=journal))


@needs_ffmpeg
def test_a_re_queued_build_gets_its_paid_clips_back_whatever_the_cap_says_and_counts_them_once():
    ratios = SV.CLIP['ratios']
    make = Make(make_mp4(bar_scene(0)))
    sp = spend(earlier=Decimal('2.9'))                      # nothing new would fit now
    core, files = run_install(make, spend_=sp, factory=lambda planner: paid_studio({r: '0.61' for r in ratios}))
    assert len(files) == len(ratios) and core.site_video['failed'] == []
    assert sp['quoted'] == Decimal('0.0336') + Decimal('0.40') * len(ratios), 'each clip is added to the running total once'


@needs_ffmpeg
def test_a_re_queued_build_with_one_clip_paid_asks_only_the_other_and_only_if_it_fits():
    ratios = ('16:9', '9:16')
    make = Make(make_mp4(bar_scene(0)))
    with mock.patch.dict(SV.CLIP, {'ratios': ratios}):
        core, files = run_install(make, spend_=spend(earlier=Decimal('2.9')), factory=lambda planner: paid_studio({ratios[0]: '0.61'}))
    assert [k['aspect_ratio'] for k in make.calls] == [ratios[0]] and len(files) == 1
    assert any('is made' in f['reason'] for f in core.site_video['failed'])


@needs_ffmpeg
@pytest.mark.parametrize('unsure', ['16:9', '9:16'])
def test_a_request_left_without_an_id_keeps_the_other_paid_clip_and_is_never_asked_again(unsure):
    from omni_prod.providers.image_provider import AmbiguousSubmission
    other = '9:16' if unsure == '16:9' else '16:9'
    studio = paid_studio({other: '0.61'})
    stored = studio.provider.stored

    def raising(key):
        if key.endswith(unsure.replace(':', 'x')):
            raise AmbiguousSubmission('the id is unknown: not sent again')
        return stored(key)
    studio.provider.stored = raising
    make, sp = Make(make_mp4(bar_scene(0))), spend()
    with mock.patch.dict(SV.CLIP, {'ratios': ('16:9', '9:16')}):
        core, files = run_install(make, spend_=sp, factory=lambda planner: studio)
    assert [f.get('ratio') for f in core.site_video['failed'] if f.get('code') == 'unknown_outcome'] == [unsure]
    assert unsure not in [k['aspect_ratio'] for k in make.calls], 'a request that may have been paid is never sent again'
    if unsure == '9:16':
        assert list(files) == ['assets/148ai-video-1.mp4']                       # the paid 16:9 clip is still carried
        assert sp['quoted'] == Decimal('0.0336') + SV.estimate_usd(ratios=['9:16']) + Decimal('0.40')
    else:
        assert files == {} and make.calls == []                                   # no video without the 16:9 clip


def test_a_paid_clip_with_no_price_in_its_row_counts_at_the_quote():
    studio = paid_studio({'16:9': '1'})
    studio.provider.journal.priced_at = lambda k: None
    assert SV.paid_usd(studio, 'b1', '16:9') == SV.estimate_usd(ratios=['16:9'])
    assert SV.paid_usd(studio, 'b1', '9:16') is None


def portrait_scene(i, n):
    import math
    im = Image.new('RGB', (720, 1280), (40, 80, 120))
    y = 100 + int(30 * math.sin(2 * math.pi * i / n))              # one full cycle: the last frame meets the first
    ImageDraw.Draw(im).rectangle((100, y, 620, y + 100), fill=(210, 160, 70))
    return im


@needs_ffmpeg
def test_a_9_16_clip_keeps_its_720_pixel_width_in_the_platforms_file():
    """The platform's limit is 1280 on the long side and 720 on the short one, either way up: a phone held upright is shown 720 x 1280, not 405 x 720."""
    mp4 = make_mp4(portrait_scene, frames=48)
    out = SV.make_clip_file(SimpleNamespace(), (hero_png(), 'image/png'), ratio='9:16', make=Make(mp4))
    got = HV.check(out['mp4'])
    assert (got['width'], got['height']) == (720, 1280), got
    assert out['path'] == 'assets/148ai-video-2.mp4' and len(out['mp4']) <= HV.MAX_BYTES


@needs_ffmpeg
def test_a_16_9_clip_is_still_1280_by_720():
    out = SV.make_clip_file(SimpleNamespace(), (hero_png(), 'image/png'), ratio='16:9', make=Make(make_mp4(bar_scene(0), frames=48)))
    got = HV.check(out['mp4'])
    assert (got['width'], got['height']) == (1280, 720), got


# ---- the review of #911 (b95d664f): what is checked before the first request, in what order, and how it is counted ------------------------------

TWO = ('16:9', '9:16')


def two_clips():
    return mock.patch.dict(SV.CLIP, {'ratios': TWO})


def test_a_page_route_that_shows_no_video_asks_no_clip():
    for route in ('legacy', None):
        make = Make(b'')
        opened = []
        core, files = run_install(make, route=route, factory=lambda planner: opened.append(planner))
        assert files == {} and make.calls == [] and opened == [], route
        assert 'does not put a video behind the hero' in core.site_video['failed'][0]['reason']


def test_the_route_that_does_show_the_video_is_the_section_library_one():
    from omni_prod.site_content import ROUTE
    assert SV.route_shows_video(SimpleNamespace(site_route=SimpleNamespace(route=ROUTE)))
    assert not SV.route_shows_video(SimpleNamespace(site_route=SimpleNamespace(route='legacy')))
    assert not SV.route_shows_video(SimpleNamespace())


def test_no_ffmpeg_asks_no_clip_and_opens_no_provider():
    from omni_prod import game_motion as M
    make, opened = Make(b''), []
    with mock.patch.object(M, '_ffmpeg', side_effect=M.VideoError('ffmpeg is required')):
        core, files = run_install(make, factory=lambda planner: opened.append(planner))
    assert files == {} and make.calls == [] and opened == [] and 'ffmpeg is not available' in core.site_video['failed'][0]['reason']


def test_the_portrait_clip_is_never_bought_when_the_landscape_one_failed():
    for error in (GV.VideoError('unknown_outcome', 'Google may have charged'), GV.VideoError('refused', 'refused'), GV.VideoError('timeout', 'late')):
        make = Make(error=error)
        with two_clips():
            core, files = run_install(make)
        assert [k['aspect_ratio'] for k in make.calls] == ['16:9'] and files == {}, error.code
        assert core.site_video['failed'][0]['code'] == error.code
        assert '9:16' in core.site_video['failed'][1]['reason'] and 'not bought' in core.site_video['failed'][1]['reason']


class WrongWay(Make):
    """Google answers a 9:16 request with a landscape file."""

    def __call__(self, studio, **kw):
        clip = super().__call__(studio, **kw)
        clip.width, clip.height = 1280, 720
        return clip


@needs_ffmpeg
def test_a_clip_that_came_back_the_wrong_way_up_is_rejected_not_only_recorded():
    make = WrongWay(make_mp4(bar_scene(0)))
    with two_clips():
        core, files = run_install(make)
    assert list(files) == ['assets/148ai-video-1.mp4'] and not hasattr(core, 'site_video_content_portrait')
    bad = [f for f in core.site_video['failed'] if f.get('ratio') == '9:16'][0]
    assert bad['code'] == 'wrong_shape' and 'rejected' in bad['reason']


def test_the_9_16_picture_is_cut_from_the_middle_of_the_hero_by_us_and_the_16_9_one_is_the_hero():
    hero = hero_png((1280, 720))
    assert SV.picture_for((hero, 'image/png'), '16:9') == (hero, 'image/png')
    data, mime = SV.picture_for((hero, 'image/png'), '9:16')
    im = Image.open(io.BytesIO(data))
    assert mime == 'image/png' and im.height == 720 and abs(im.width / im.height - 9 / 16) < 0.01
    assert im.convert('RGB').getpixel((im.width // 2, im.height // 2)) == (210, 160, 70), 'the middle of the picture (the ellipse) is what the phone shows'
    with pytest.raises(SV.SiteVideoError):
        SV.picture_for((hero, 'image/png'), '4:3')


@needs_ffmpeg
def test_each_clip_is_asked_with_its_own_picture():
    make = Make(make_mp4(bar_scene(0)))
    with two_clips():
        run_install(make)
    sizes = [Image.open(io.BytesIO(k['first_frame'][0])).size for k in make.calls]
    assert sizes[0] == (1280, 720) and sizes[1][1] == 720 and sizes[1][0] < 720
    assert all(k['first_frame'] == k['last_frame'] for k in make.calls)


class Peek(Make):
    """Records what the build's running total was at the moment each clip was asked."""

    def __init__(self, sp, data=None, error=None):
        super().__init__(data, error)
        self.sp, self.seen = sp, []

    def __call__(self, studio, **kw):
        self.seen.append(self.sp['quoted'])
        return super().__call__(studio, **kw)


@needs_ffmpeg
def test_a_clip_is_counted_before_it_is_asked_and_replaced_by_the_quote_after():
    sp = spend()
    make = Peek(sp, make_mp4(bar_scene(0)))
    with two_clips():
        run_install(make, spend_=sp)
    one = SV.estimate_usd(ratios=['16:9'])
    assert make.seen == [Decimal('0.0336') + one, Decimal('0.0336') + Decimal('0.40') + one], 'the estimate is in the total while the request is open'
    assert sp['quoted'] == Decimal('0.0336') + Decimal('0.80')


def test_a_clip_that_may_have_been_charged_stays_counted_and_one_that_was_never_sent_is_taken_back():
    one = SV.estimate_usd(ratios=['16:9'])
    for code, stays in (('unknown_outcome', True), ('timeout', True), ('refused', True), ('no_price', False), ('spend_disabled', False), ('input', False), ('held', False), ('stopped', True)):
        sp = spend()
        core, files = run_install(Make(error=GV.VideoError(code, 'x')), spend_=sp)
        assert sp['quoted'] == Decimal('0.0336') + (one if stays else 0), code


@needs_ffmpeg
def test_the_clips_share_one_wait_and_the_second_gets_what_the_first_left():
    class Clock:
        now = 0.0

        def __call__(self):
            return self.now
    clock, waits = Clock(), []

    class Slow(Make):
        def __call__(self, studio, **kw):
            waits.append(kw['wait_seconds'])
            clock.now += 100.0
            return super().__call__(studio, **kw)
    with two_clips():
        core, files = run_install(Slow(make_mp4(bar_scene(0))), clock=clock)
    assert waits == [SV.TOTAL_WAIT_SECONDS, SV.TOTAL_WAIT_SECONDS - 100.0] and len(files) == 2


@needs_ffmpeg
def test_a_second_clip_is_not_asked_when_the_wait_is_used_up():
    class Clock:
        now = 0.0

        def __call__(self):
            return self.now
    clock = Clock()

    class VerySlow(Make):
        def __call__(self, studio, **kw):
            clock.now += SV.TOTAL_WAIT_SECONDS - 5
            return super().__call__(studio, **kw)
    make, sp = VerySlow(make_mp4(bar_scene(0))), spend()
    with two_clips():
        core, files = run_install(make, clock=clock, spend_=sp)
    assert len(make.calls) == 1 and list(files) == ['assets/148ai-video-1.mp4']
    assert 'used' in core.site_video['failed'][0]['reason'] and sp['quoted'] == Decimal('0.0336') + Decimal('0.40'), 'the clip that was not asked is not counted'


def test_the_ticker_reports_progress_and_ends_the_wait_when_the_build_stops():
    seen = []
    core = SimpleNamespace(build_progress=lambda: seen.append('progress'), build_checkpoint=lambda: None)
    assert SV._ticker(core)() is None and seen == ['progress']

    def stopped():
        raise RuntimeError('cancelled')
    core = SimpleNamespace(build_progress=lambda: seen.append('progress'), build_checkpoint=stopped)
    assert 'the build was stopped' in SV._ticker(core)()
    assert SV._ticker(SimpleNamespace())() is None, 'a build without a control (a test) is not stopped'


def test_make_clip_waits_by_the_callers_limit_and_stops_when_told():
    class Provider:
        polls = 0
        kind = "video"

        def poll(self, handle):
            Provider.polls += 1
            return SimpleNamespace(status='RUNNING', terminal=False)

    class Clock:
        now = 0.0

        def __call__(self):
            return self.now
    clock = Clock()
    studio = SimpleNamespace(provider=Provider(), clock=clock, sleep=lambda s: setattr(clock, 'now', clock.now + s))
    with pytest.raises(GV.VideoError) as late:
        GV._wait(studio, object(), wait_seconds=25)
    assert late.value.code == 'timeout' and '25 seconds' in late.value.reason
    with pytest.raises(GV.VideoError) as told:
        GV._wait(studio, object(), wait_seconds=900, tick=lambda: 'the build was stopped')
    assert told.value.code == 'stopped' and 'nothing is paid again' in told.value.reason
    assert Provider.polls < 10


def test_the_build_control_hands_its_progress_and_checkpoint_to_the_step_that_waits():
    from omni_prod import build_control as BC
    engine, control = SimpleNamespace(core=SimpleNamespace(), executor=None), BC.BuildControl(SimpleNamespace(), 'b1')
    BC.install(engine, SimpleNamespace(), control)
    assert engine.core.build_progress == control.progress and engine.core.build_checkpoint == control.checkpoint


def test_the_frames_of_a_clip_of_the_asked_length_at_30_a_second_fit():
    assert SV.MAX_FRAMES > SV.CLIP['seconds'] * 30


# ---- through the real site_art.install ----------------------------------------------------------------------------------------------------------

def test_a_picture_step_that_stopped_asks_no_clip_through_the_real_install():
    """The stop lives in generate()'s `second`, not in the spend dict: the symbol's unknown outcome (call 2) stops the step AFTER the hero was made."""
    from tests import test_site_art as T
    opened = []
    eng = T.engine(site_route=SimpleNamespace(route='section_library'))
    T.install(eng, lambda: T.make_provider(T.Transport(fail_on={2})), env={**T.ON, 'OMNI_SITE_VIDEO': 'owner'}, video_open=lambda planner: opened.append(planner))
    assert opened == [] and 'unknown outcome' in eng.core.site_video['failed'][0]['reason']
    assert eng.core.generated_images, 'the hero itself was made'


def test_a_value_of_the_flag_the_code_does_not_know_stops_the_build_before_the_first_picture():
    from tests import test_site_art as T
    t = T.Transport()
    with pytest.raises(ValueError, match='OMNI_SITE_VIDEO'):
        T.install(T.engine(), lambda: T.make_provider(t), env={**T.ON, 'OMNI_SITE_VIDEO': 'ownr'}, video_open=lambda planner: None)
    assert t.bodies == []


# ---- the wiring ---------------------------------------------------------------------------------------------------------------------------------

def test_the_content_generator_hands_both_clips_to_the_fact_sheet():
    import os
    from pathlib import Path
    from omni_prod import site_content as SC
    from omni_prod.site_content import agents as A
    prompt = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['prompt']
    with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
        route = SC.decide(prompt, {'user_id': 'usr_owner_test'}, year='2026')
    land, port = {'src': 'assets/148ai-video-1.mp4', 'marker': 'L'}, {'src': 'assets/148ai-video-2.mp4', 'marker': 'P'}
    gen = A.ContentSiteGenerator.__new__(A.ContentSiteGenerator)
    gen.core = SimpleNamespace(uploaded_images=[], generated_images=[], asset_plan=None, site_video_content=land, site_video_content_portrait=port)
    sheet = gen._sheet(route)
    assert sheet.video is land and sheet.video_portrait is port
    gen.core = SimpleNamespace(uploaded_images=[], generated_images=[], asset_plan=None)
    sheet = gen._sheet(route)
    assert sheet.video is None and sheet.video_portrait is None


def test_the_worker_opens_the_studio_on_the_one_journal_of_the_cap():
    from omni_prod import worker_tasks as W
    from omni_prod.providers.image_provider import BuildBudgetJournal
    seen = {}

    class Inner:
        durable = True

        def __init__(self, pool):
            seen['pool'] = pool
    with mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', Inner), \
            mock.patch.object(GV, 'open_studio', lambda build_id, **kw: seen.update(kw, build=build_id) or 'studio'):
        out = W._site_video_studio('b1', Decimal('0.20'), SimpleNamespace(storage='store'), SimpleNamespace(_v28_pool='the-pool'))
    assert out == 'studio' and seen['build'] == 'b1' and seen['pool'] == 'the-pool' and seen['artifact_store'] == 'store'
    journal = seen['journal']
    assert isinstance(journal, BuildBudgetJournal) and journal.cap_usd == SA.MAX_BUILD_USD - Decimal('0.20') and journal.video_prefix == 'b1:game-video:'


def test_the_worker_passes_the_studio_opener_to_site_art_install():
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / 'omni_prod' / 'worker_tasks.py').read_text(encoding='utf-8')
    call = src[src.index('site_art.install('):]
    call = call[:call.index('classify=site_art.gateway_classifier(gateway))')]
    assert 'video_open=lambda planner_usd: _site_video_studio(_site_build, planner_usd, workspace, _site_app),' in call
    assert 'build_id=_site_build,' in call, 'the install of the pictures and of the clips is keyed by the FIRST build of the chain (core.site_art_build_id)'
    assert '_own_build' not in call.split('provider_factory=')[0] and call.count('_own_build') == 2, 'the build\'s own id is for the journal rows and the planner only, never for a clip'


# ---- the three rules of the build that the site path shares with the game path (orchestrator 2026-12-23) -----------------------------------
def test_the_nightly_self_test_buys_no_video_and_opens_no_studio():
    make = Make(b'')
    opened = []
    core, files = run_install(make, factory=lambda planner_usd: opened.append(1), no_clip='the nightly self-test')
    assert files == {} and make.calls == [] and opened == [] and 'nightly self-test' in core.site_video['failed'][0]['reason']


def test_the_worker_reads_the_nightly_marker_of_the_quote_and_fails_closed():
    from omni_prod import worker_tasks as W
    quote = lambda **c: {'economics_quote': {'components': {'x': 1, **c}}}
    assert W._site_no_video(quote(nightly_selftest=False)) is None
    assert 'nightly' in W._site_no_video(quote(nightly_selftest=True))
    assert W._site_no_video({}) and W._site_no_video(None) and W._site_no_video(quote(nightly_selftest='yes')), 'a quote that cannot be read buys no video'


def test_a_build_that_is_only_being_delivered_buys_no_new_clip():
    make = Make(b'')
    core, files = run_install(make, core_extra={'only_delivering': True})
    assert files == {} and make.calls == []


@needs_ffmpeg
def test_a_stop_before_the_first_clip_asks_for_nothing_and_a_stop_between_clips_asks_for_no_second():
    def stopper(after):
        n = []

        def checkpoint():
            n.append(1)
            if len(n) > after:
                raise RuntimeError('stopped by the owner')
        return checkpoint
    make = Make(b'')
    opened = []
    core, files = run_install(make, core_extra={'build_checkpoint': stopper(0)}, factory=lambda planner_usd: opened.append(1))
    assert files == {} and make.calls == [] and opened == [] and 'stopped' in core.site_video['failed'][0]['reason']
    make = Make(make_mp4(bar_scene(0)))

    def after_the_first_clip():
        if make.calls:
            raise RuntimeError('stopped by the owner')
    core, files = run_install(make, core_extra={'build_checkpoint': after_the_first_clip})
    assert [k['aspect_ratio'] for k in make.calls] == ['16:9'] and list(files) == ['assets/148ai-video-1.mp4']
    assert any('stopped' in f['reason'] for f in core.site_video['failed'])


def test_a_stuck_video_stays_inside_what_the_build_has_left():
    make = Make(b'')
    core, files = run_install(make, core_extra={'time_left': lambda: SV.BUILD_RESERVE_SECONDS + 5})
    assert make.calls == [] and files == {} and 'are used' in core.site_video['failed'][0]['reason']
    assert SV._build_wait(SimpleNamespace(time_left=lambda: SV.BUILD_RESERVE_SECONDS + 100)) == 100
    assert SV._build_wait(SimpleNamespace(time_left=lambda: 10 ** 6)) == SV.TOTAL_WAIT_SECONDS
    assert SV._build_wait(SimpleNamespace(time_left=lambda: 0)) == 0 and SV._build_wait(SimpleNamespace()) == SV.TOTAL_WAIT_SECONDS


def test_a_clip_that_times_out_leaves_the_site_and_says_so():
    class Slow(Make):
        def __call__(self, studio, **kw):
            self.calls.append(kw)
            raise GV.VideoError('timeout', 'not ready')
    make = Slow(b'')
    core, files = run_install(make)
    assert files == {} and [k['aspect_ratio'] for k in make.calls] == ['16:9'], 'the 9:16 clip is not asked after the 16:9 one failed'
    assert core.site_video['failed'][0]['reason']


def test_the_build_evidence_says_whether_commercial_use_was_declared_and_the_clips_are_bought_either_way():
    for env, said in (({}, 'not declared'), ({'OMNI_GOOGLE_VIDEO_COMMERCIAL_USE': 'true'}, 'declared'), ({'OMNI_GOOGLE_VIDEO_COMMERCIAL_USE': 'no'}, 'not declared')):
        make = Make(b'')
        core, _files = run_install(make, hero=False, env=env)
        assert core.site_video['commercial_use'] == said, env
    make = Make(make_mp4(bar_scene(0)))
    core, files = run_install(make, env={})
    assert files and core.site_video['commercial_use'] == 'not declared', 'not declared blocks nothing: the owner approved the video knowing the terms were not read'


@needs_ffmpeg
def test_a_paid_clip_over_the_size_is_made_smaller_and_not_thrown_away():
    M = SV._motion()
    src = make_mp4(bar_scene(0), audio=False)
    with mock.patch.object(SV, 'SITE_CRFS', (30,)):
        at_100 = len(M.platform_mp4(src, seconds=5.0, label='t', max_bytes=10 ** 9, crfs=(30,)))
        with mock.patch.object(SV, 'SITE_CLIP_MAX_BYTES', int(at_100 * 0.7)):
            data, percent = SV.fit_file(M, src, seconds=5.0)
            assert percent in SV.SHRINK_PERCENT and len(data) <= int(at_100 * 0.7), (percent, len(data), at_100)
        with mock.patch.object(SV, 'SITE_CLIP_MAX_BYTES', at_100 + 1):
            assert SV.fit_file(M, src, seconds=5.0)[1] == 100
        with mock.patch.object(SV, 'SITE_CLIP_MAX_BYTES', 100):
            with pytest.raises(SV.SiteVideoError, match='tried at 100%'):
                SV.fit_file(M, src, seconds=5.0)


def test_the_site_clip_limit_is_the_sites_own_and_the_game_keeps_its_limit():
    M = SV._motion()
    assert SV.SITE_CLIP_MAX_BYTES == 500_000 and M.BG_MAX_BYTES == 300_000 and SV.SITE_CRFS[-1] > M.BG_CRFS[-1]


def test_the_repository_room_is_checked_before_any_clip_is_bought():
    hero = hero_png()
    kw = {'hero_side': 1280, 'made': 1}                 # the hero of run_install is 1280 x 720 and the spend holds one call
    two, one = SV.room_needed(hero, 2, **kw), SV.room_needed(hero, 1, **kw)
    assert one < two and two - one == SV.carried_chars(SV.SITE_CLIP_MAX_BYTES)
    for limit, calls, note in ((two - 1, ['16:9'], False), (one - 1, [], True), (two, ['16:9', '9:16'], False)):
        with mock.patch.object(SV, '_repo_limit', lambda env=None, limit=limit: limit):
            make = Make(make_mp4(bar_scene(0)))
            core, files = run_install(make)
            assert [k['aspect_ratio'] for k in make.calls] == calls, limit
            assert ('customer_note' in core.site_video) is note and (not note or 'no room' in core.site_video['failed'][-1]['reason'])
    assert SV._repo_limit() == 8_000_000, 'the one number repository_patch.apply_patch holds a site to'


def test_the_room_follows_the_pictures_of_the_site_by_the_pixels_of_each_place():
    """Review of #911, D2: every picture still to come was counted as big as the hero (1600 px), so two clips fitted only a hero of at most 106,155 bytes. An item or gallery
    picture is 1024 px (web_rendition.PLACE_SIDE): about 0.41 of the hero's pixels, and at most MAX_IMAGE_BYTES."""
    detailed = b'x' * 217_000                      # a detailed synthetic hero, what the weight script measured at 217-260 KB
    limit = SV._repo_limit()
    assert SV.item_picture_bytes(detailed, 1600) == 88_883 and SV.item_picture_bytes(b'x' * 300_000, 1280) == 192_000
    assert SV.item_picture_bytes(b'x' * 300_000, 400) == SV.site_art_module().MAX_IMAGE_BYTES, 'never above the bound of every picture'
    assert SV.room_needed(detailed, 2, hero_side=1600, made=4) <= limit, 'a 217 KB hero on a site of 40 pictures keeps both clips'
    assert SV.room_needed(b'x' * 260_000, 2, hero_side=1600, made=4) > limit, 'a 260 KB hero does not fit two'
    assert SV.room_needed(b'x' * 260_000, 0, hero_side=1600, made=4) < limit < SV.room_needed(b'x' * 260_000, 1, hero_side=1600, made=4)
    assert SV.room_needed(b'x' * 300_000, 0, hero_side=1600, made=4) > limit, 'a site with the largest hero and 40 pictures is full before any clip'
    assert SV.NO_ROOM_NOTE['he'] and SV.NO_ROOM_NOTE['en']


def test_the_first_frame_is_sent_to_google_as_a_real_png_or_jpeg_never_as_webp():
    """The hero the page carries may be a WebP rendition (web_rendition picks the smallest of the formats); Google's first frame is a PNG or a JPEG."""
    png = hero_png()
    webp = io.BytesIO()
    Image.open(io.BytesIO(png)).save(webp, 'WEBP')
    for ratio in ('16:9', '9:16'):
        data, mime = SV.picture_for((webp.getvalue(), 'image/webp'), ratio)
        assert mime == 'image/png' and data[:8] == b'\x89PNG\r\n\x1a\n', ratio
        assert Image.open(io.BytesIO(data)).size == ((1280, 720) if ratio == '16:9' else (404, 720)), ratio
    assert SV.picture_for((png, 'image/png'), '16:9') == (png, 'image/png'), 'a PNG or a JPEG goes as it is'
    assert SV.NO_ROOM_NOTE['he'].startswith('לא הוספנו וידאו')
