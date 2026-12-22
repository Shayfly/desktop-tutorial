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
        cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-framerate', str(fps), '-i', os.path.join(d, 'f%04d.png')]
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
        out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,width,height', '-of', 'json', f.name], capture_output=True, check=True)
    return json.loads(out.stdout)


def fake_clip(data: bytes, *, seconds=5.0, usd='0.40'):
    return SimpleNamespace(role='site-hero-16x9', data=data, seconds=seconds, width=1280, height=720, audio=True, quoted_usd=Decimal(usd), price_verified=False,
                           price_source='https://third-party.example/price', request_id='int-1', sha256='0' * 64, reused=False, problems=())


class Make:
    """GV.make_clip stand-in: records what it was asked and answers with `data`."""

    def __init__(self, data=None, error=None):
        self.data, self.error, self.calls = data, error, []

    def __call__(self, studio, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return fake_clip(self.data, seconds=float(kw.get('seconds') or 5))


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
        SV.estimate_usd(5, '360p')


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
    return {'earlier': Decimal('0.134'), 'quoted': Decimal('0.0336'), 'price': Decimal('0.0336'), 'stop': None, 'calls': 1, **kw}


def run_install(make, *, spend_=None, hero=True, planner='0', factory=None):
    core = SimpleNamespace()
    studio = factory or (lambda planner_usd: SimpleNamespace(planner=planner_usd))
    with mock.patch.object(GV, 'make_clip', make):
        files = SV.install(core, hero=(hero_png(), 'image/png', 1280, 720) if hero else None, spend=spend() if spend_ is None else spend_,
                           studio_factory=studio, build_id='b1', planner_usd=Decimal(planner) if planner is not None else None)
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
    one = SV.estimate_usd(ratios=ratios[:1])
    both = SV.estimate_usd(ratios=ratios)
    earlier = SA.MAX_BUILD_USD - (one + both) / 2 - Decimal('0.0336') * 40     # between one clip and two, after the pictures still to come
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
    core, files = run_install(make, spend_=spend(stop='an earlier picture ended with an unknown outcome (hero)'))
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
    out = SV.make_clip_file(SimpleNamespace(), (hero_png((720, 1280)), 'image/png'), ratio='9:16', make=Make(mp4))
    got = HV.check(out['mp4'])
    assert (got['width'], got['height']) == (720, 1280), got
    assert out['path'] == 'assets/148ai-video-2.mp4' and len(out['mp4']) <= HV.MAX_BYTES


@needs_ffmpeg
def test_a_16_9_clip_is_still_1280_by_720():
    out = SV.make_clip_file(SimpleNamespace(), (hero_png(), 'image/png'), ratio='16:9', make=Make(make_mp4(bar_scene(0), frames=48)))
    got = HV.check(out['mp4'])
    assert (got['width'], got['height']) == (1280, 720), got
