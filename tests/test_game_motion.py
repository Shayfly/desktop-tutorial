"""From an MP4 to what the game plays (omni_prod/game_motion.py). Every MP4 here is made by ffmpeg from PIL frames: no provider, no Google call, no money. NOT tested here: what Google's
video really looks like (the numbers are estimates until a real clip). Mutations: tests/negative_controls/game_motion.json."""
import io
import os
import subprocess
import sys
import tempfile
import time

import pytest
from PIL import Image, ImageDraw

from omni_prod import game_motion as GM

W = H = 256


def frame(box=(100, 60, 156, 200), sky=(0, 255, 0), extra=None):
    im = Image.new('RGB', (W, H), sky)
    d = ImageDraw.Draw(im)
    if box:
        d.rectangle(box, fill=(200, 40, 40))
        d.ellipse((box[0] + 8, box[1] - 18, box[2] - 8, box[1] + 14), fill=(230, 190, 150))
    if extra:
        extra(d)
    return im


def mp4_of(frames, fps=12):
    with tempfile.TemporaryDirectory() as d:
        for i, f in enumerate(frames):
            f.save(os.path.join(d, f'f{i:04d}.png'))
        out = os.path.join(d, 'o.mp4')
        subprocess.run([GM._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-framerate', str(fps), '-i', os.path.join(d, 'f%04d.png'), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', out],
                       check=True, capture_output=True)
        return open(out, 'rb').read()


def walking(n=24, drift=0):
    """A figure whose legs open and close (its width changes), feet on y=200, a little sway; `drift` moves its middle."""
    out = []
    for i in range(n):
        s = (i % 8) - 4
        out.append(frame(box=(100 + drift * i, 60, 156 + drift * i, 200), extra=lambda d, s=s, i=i: d.rectangle((90 + s * 3 + drift * i, 160, 166 - s * 3 + drift * i, 200), fill=(40, 40, 160))))
    return out + ([out[0]] if not drift else [])          # a loop closes: Google is asked with the same picture first and last (a drifting video is cut as a strike, loop=False)


def test_a_walk_video_becomes_frames_of_one_size_with_the_feet_on_one_line():
    m = GM.make_motion(mp4_of(walking()), role='pilot', motion='walk')
    assert GM.MOTION_MIN_FRAMES <= m.frames <= GM.MOTION_CYCLE_FRAMES and m.fh <= GM.FRAME_MAX_SIDE and m.fw > 0
    strip = Image.open(io.BytesIO(m.strip))
    assert strip.format == 'WEBP' and strip.size == (m.fw * m.frames, m.fh) and strip.mode == 'RGBA' and len(m.strip) <= GM.STRIP_MAX_BYTES
    feet = []
    for i in range(m.frames):
        a = strip.crop((i * m.fw, 0, (i + 1) * m.fw, m.fh)).getchannel('A').point(lambda v: 255 if v > 40 else 0)
        feet.append(a.getbbox()[3])
    assert max(feet) - min(feet) <= 2 and m.report['motion'] == 'walk'


def test_the_body_of_an_in_place_motion_stays_on_one_middle_even_when_the_video_drifts():
    m = GM.make_motion(mp4_of(walking(drift=3)), role='pilot', motion='walk', loop=False)
    strip = Image.open(io.BytesIO(m.strip))
    mids = []
    for i in range(m.frames):
        a = strip.crop((i * m.fw, 0, (i + 1) * m.fw, m.fh)).getchannel('A').point(lambda v: 255 if v > 40 else 0)
        low = a.crop((0, int(m.fh * 0.7), m.fw, m.fh)).getbbox()
        mids.append((low[0] + low[2]) / 2)
    assert max(mids) - min(mids) <= 6


def test_a_video_that_does_not_move_is_refused_with_the_reason():
    with pytest.raises(GM.VideoError, match='same picture'):
        GM.make_motion(mp4_of([frame()] * 24), role='pilot', motion='walk')


def test_a_frame_with_no_character_rejects_the_whole_motion():
    frames = walking()
    for i in range(10, 14):
        frames[i] = frame(box=None)
    with pytest.raises(GM.VideoError, match=r'pilot walk frame \d+ of \d+'):
        GM.make_motion(mp4_of(frames), role='pilot', motion='walk')


def test_a_character_cut_off_at_the_edge_rejects_the_motion():
    frames = walking()
    for i in range(10, 14):
        frames[i] = frame(box=(1, 60, 57, 200))
    with pytest.raises(GM.VideoError, match='touches the edge|no flat green background'):
        GM.make_motion(mp4_of(frames), role='pilot', motion='walk')


def test_a_video_on_a_ground_that_is_not_green_is_refused():
    frames = [frame(sky=(120, 120, 200)) for _ in range(24)]
    with pytest.raises(GM.VideoError, match='pilot walk frame'):
        GM.make_motion(mp4_of(frames), role='pilot', motion='walk')


def test_a_missing_or_empty_video_is_a_loud_error():
    with pytest.raises(GM.VideoError, match='empty'):
        GM.make_motion(b'', role='pilot', motion='walk')
    with pytest.raises(GM.VideoError, match='refused the video'):
        GM.make_motion(b'not a video at all', role='pilot', motion='walk')


def test_a_clip_with_fewer_frames_than_asked_is_refused():
    with pytest.raises(GM.VideoError, match='usable frames, 8 are needed'):
        GM.make_motion(mp4_of(walking(n=5)), role='pilot', motion='walk')


# ---- live backgrounds -----------------------------------------------------------------------------------------------------------------------------------
def scene(t, n):
    """A sky and a flag: the flag swings back to where it began at t == n (a loop)."""
    import math
    im = Image.new('RGB', (W, H), (30, 90, 160))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 200, W, H), fill=(60, 120, 60))
    d.line((40, 200, 40, 80), fill=(240, 240, 240), width=4)
    d.polygon([(40, 80), (40 + 60 + 15 * math.sin(2 * math.pi * t / n), 100), (40, 120)], fill=(220, 40, 40))
    return im


def test_a_background_that_loops_keeps_its_video_a_poster_and_its_measure_and_loses_its_sound():
    n = 24
    mp4 = mp4_of([scene(i, n) for i in range(n)] + [scene(0, n)])
    live = GM.make_live_background(mp4, stage=2)
    assert live.mp4[4:8] == b'ftyp' and 0 < live.seconds <= GM.BG_MAX_SECONDS and live.loop_diff <= GM.LOOP_MAX_DIFF
    assert Image.open(io.BytesIO(live.poster)).size == (W, H) and live.report['stage'] == 2
    from omni_prod.providers.google_video import probe_mp4
    assert probe_mp4(live.mp4)['audio'] is False


def test_a_background_whose_last_frame_does_not_meet_the_first_is_refused():
    n = 24
    frames = [scene(i, n) for i in range(n)] + [Image.new('RGB', (W, H), (250, 250, 20))]
    with pytest.raises(GM.VideoError, match='does not meet the first'):
        GM.make_live_background(mp4_of(frames), stage=0)


def test_a_background_longer_than_the_limit_is_refused():
    frames = [scene(i, 24) for i in range(24)] * 6
    with pytest.raises(GM.VideoError, match='at most 10 s'):
        GM.make_live_background(mp4_of(frames, fps=5), stage=0)


# ---- draw_videos: what is asked and what is kept ---------------------------------------------------------------------------------------------------------
from decimal import Decimal  # noqa: E402

from omni_prod import game_studio_art as GA  # noqa: E402


def png(im):
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


class FakeVideo:
    """game_video.make_clip's shape (PR #903): a walking figure for a character, a looping flag for a background; `bad` maps a role-substring to 'still' | 'cap' | 'error' | 'timeout'.
    Installed as `GM.make_clip` with use(monkeypatch, fake)."""

    def __init__(self, bad=None, price='0.4'):
        self.calls, self.bad, self.price, self.timeouts = [], bad or {}, Decimal(price), {}
        self._walk, self._loop = mp4_of(walking()), mp4_of([scene(i, 24) for i in range(24)] + [scene(0, 24)])

    def __call__(self, studio, *, role, first_frame, description, seconds, last_frame=None, references=(), resolution=None, aspect_ratio='16:9', shows_person, consent=None, may_buy=None, wait=True, wait_seconds=None, tick=None):
        from types import SimpleNamespace
        self.calls.append({'role': role, 'prompt': description, 'seconds': seconds, 'ratio': aspect_ratio, 'last': last_frame is not None, 'refs': len(references), 'person': shows_person, 'consent': consent,
                           'first': first_frame})
        for sub, how in self.bad.items():
            if sub in role:
                if how == 'cap':
                    raise GM.ProviderError('cap', 'the cap of 20 USD for pictures and video is spent')
                if how == 'error':
                    raise GM.ProviderError('failed', 'Google ended the clip as FAILED')
                if how == 'timeout':
                    self.timeouts[role] = self.timeouts.get(role, 0) + 1
                    if self.timeouts[role] <= 1:
                        raise GM.ProviderError('timeout', 'not ready')
                else:
                    return SimpleNamespace(data=mp4_of([frame()] * 24), seconds=float(seconds), width=720, height=1280, quoted_usd=self.price, request_id=role, problems=(), reused=False)
        return SimpleNamespace(data=self._loop if 'stage' in role else self._walk, seconds=float(seconds), width=720, height=1280, quoted_usd=self.price, request_id=role, problems=('x was asked',) if 'idle' in role else (), reused=False)


def use(monkeypatch, fake):
    monkeypatch.setattr(GM, 'make_clip', fake)
    return fake


def art_of(*roles, stages=2):
    art = GA.ArtResult(english='a football game', report={'roles': []})
    for role, kind in roles:
        path = GA.SPRITE_PATH.format(role=role)
        art.files[path], art.sprites[role] = (png(Image.new('RGBA', (60, 90), (200, 40, 40, 255))), 'image/png'), path
        art.report['roles'].append({'role': role, 'kind': kind, 'source': 'google', 'path': path})
    for n in range(stages):
        art.files[f'assets/148ai-stage-{n + 1}.png'] = (png(scene(0, 24)), 'image/png')
        art.stages.append(f'assets/148ai-stage-{n + 1}.png')
    return art


LOOKS = {'pilot': 'a girl pilot', 'bat': 'a bat', 'dragon': 'a dragon'}
FULL = (('pilot', 'hero'), ('bat', 'enemy'), ('dragon', 'boss'))


def test_a_hero_an_enemy_and_a_boss_get_their_own_motions_and_every_stage_a_loop(monkeypatch):
    art, p = art_of(*FULL, stages=2), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'])
    assert sorted(art.motions['pilot']) == sorted(GM.MOTIONS['hero']) and sorted(art.motions['bat']) == sorted(GM.MOTIONS['enemy']) and sorted(art.motions['dragon']) == sorted(GM.MOTIONS['boss'])
    assert sorted(art.live) == [0, 1] and art.report['motions_failed'] == [] and art.report['live_failed'] == []
    assert len(p.calls) == 7 + 4 + 6 + 2 and art.report['video']['clips'] == 19 and art.report['video']['quoted_usd'] == str(Decimal('0.4') * 19)
    assert all(art.files[m['path']][1] == 'image/webp' for by in art.motions.values() for m in by.values()) and art.files['assets/148ai-live-0.mp4'][1] == 'video/mp4'


def test_two_heroes_both_get_the_hero_motions(monkeypatch):
    art, p = art_of(('pilot', 'hero'), ('rival', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert len(art.motions['pilot']) == len(art.motions['rival']) == 7


def test_in_a_sport_game_the_strikes_are_a_kick_and_a_throw(monkeypatch):
    assert GM.genre_of('a football game with a striker') == 'sport' and GM.genre_of('משחק כדורגל') == 'sport' and GM.genre_of('a space shooter') == 'action'
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks=LOOKS, genre='sport', backgrounds=[])
    prompts = {c['role'].split('-', 1)[1]: c['prompt'] for c in p.calls}
    assert 'kicks the ball' in prompts['strike-a'] and 'throws or hits the ball' in prompts['strike-b'] and 'kicks' not in prompts['walk']


def test_a_background_is_asked_with_the_same_picture_first_and_last_and_what_moves_in_it(monkeypatch):
    art, p = art_of(stages=1), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=['the traffic light changes and people cross'])
    c = [x for x in p.calls if x['role'].endswith('loop')][0]          # by role: the calls of a build arrive in any order
    assert c['last'] is True and 'traffic light' in c['prompt'] and 'also the last frame' in c['prompt'] and c['ratio'] == '16:9' and c['seconds'] == 8


def test_a_motion_that_fails_the_check_is_reported_with_its_reason_and_nothing_replaces_it(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo(bad={'walk': 'still'}))
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert 'walk' not in art.motions['pilot'] and len(art.motions['pilot']) == 6
    f = art.report['motions_failed']
    assert [x['motion'] for x in f] == ['walk'] and 'same picture' in f[0]['reason'] and f[0]['asked'] is True
    assert art.report['video']['clips'] == 7 and art.report['video']['quoted_usd'] == str(Decimal('0.4') * 7)      # the clip that was refused was paid for: it counts


def test_a_provider_error_is_reported_loudly_and_the_other_motions_go_on(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo(bad={'jump': 'error'}))
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert [x['motion'] for x in art.report['motions_failed']] == ['jump'] and 'FAILED' in art.report['motions_failed'][0]['reason'] and len(art.motions['pilot']) == 6


def test_when_the_cap_is_spent_no_later_clip_is_asked(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo(bad={'strike-b': 'cap'}))
    GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=1)
    asked = [c['role'].split('-', 1)[1] for c in p.calls]
    assert asked == ['walk', 'idle', 'strike-a', 'hit', 'strike-b'] and len(art.report['motions_failed']) == 3        # bought in priority order; strike-b is refused, jump and win are never asked
    assert [x['asked'] for x in art.report['motions_failed']] == [True, False, False]


def test_a_character_without_a_picture_gets_no_video(monkeypatch):
    art, p = art_of(stages=0), use(monkeypatch, FakeVideo())
    art.report['roles'].append({'role': 'ghost', 'kind': 'hero', 'source': 'fallback'})
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert p.calls == [] and art.motions == {}


def test_other_kinds_get_no_video_in_this_step(monkeypatch):
    art, p = art_of(('rock', 'obstacle'), ('coin', 'collectible'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert p.calls == []


def test_a_character_is_asked_wide_with_its_own_first_picture_on_green_with_wide_margins_and_three_seconds(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    c = [x for x in p.calls if x['role'] == 'pilot-idle'][0]          # the calls arrive in any order: three are in flight at once
    assert c['ratio'] == '16:9' and c['seconds'] == 3 and c['refs'] == 0 and c['last'] is True and c['person'] is False      # idle is a loop: asked with the same picture first and last
    im = Image.open(io.BytesIO(c['first'][0])).convert('RGB')
    assert im.size == (1280, 720) and im.getpixel((0, 0)) == (0, 255, 0) and im.getpixel((1279, 719)) == (0, 255, 0)
    box = Image.eval(im.convert('L'), lambda v: 255 if v != 150 else 0).getbbox()
    assert box[0] >= 1280 * 0.25 and box[2] <= 1280 * 0.75 and box[3] <= 720 * 0.9 and box[1] >= 720 * 0.1 and (box[3] - box[1]) <= 720 * 0.75           # nothing near an edge: a wide margin on every side


def test_a_picture_of_a_real_person_is_asked_with_shows_person_and_the_consent(monkeypatch):
    art, p = art_of(('pilot', 'hero'), ('bat', 'enemy'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[], shows_person=lambda role, kind: kind == 'hero', consent='the owner')
    assert {c['role'].split('-')[0]: (c['person'], c['consent']) for c in p.calls} == {'pilot': (True, 'the owner'), 'bat': (False, None)}


def test_a_person_in_a_clip_is_asked_as_a_cartoon_whatever_look_the_description_brings(monkeypatch):
    # #907's rule for pictures, for the clips: a request that shows a real person (or a drawing made from the photo) takes no realistic word in from the game's description or the model's
    art, p = art_of(('pilot', 'hero'), ('bat', 'enemy'), stages=1), use(monkeypatch, FakeVideo())
    art.english = 'a realistic 3D fighting game'
    art.look = 'realistic-3d'
    looks = {'pilot': 'a photorealistic pilot, lifelike skin', 'bat': 'a realistic bat'}
    GM.draw_videos('studio', art, looks=looks, backgrounds=[(0, 'the clouds drift')], shows_person=lambda role, kind: kind in ('hero', 'stage'), consent='the owner')
    person = [c for c in p.calls if c['person']]
    assert person and {c['role'].split('-')[0] for c in person} == {'pilot', 'stage'}, [c['role'] for c in p.calls]
    for c in person:
        assert c['prompt'].rstrip().endswith('2D cartoon only, never photorealistic.'), c['prompt'][-120:]
        assert 'realistic' not in c['prompt'].replace('never photorealistic', '').lower() and 'lifelike' not in c['prompt'].lower(), c['prompt']
    other = [c for c in p.calls if not c['person']]
    assert other and all('cartoon only' not in c['prompt'] for c in other) and any('realistic' in c['prompt'] for c in other)          # a rival that is no person keeps the look the customer asked for


def test_a_timeout_is_asked_again_for_the_same_role_a_limited_number_of_times(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo(bad={'walk': 'timeout'}))
    GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=1)
    assert 'walk' in art.motions['pilot'] and [c['role'] for c in p.calls].count('pilot-walk') == 2 and art.report['motions_failed'] == []


def test_a_problem_the_provider_reports_is_kept_in_the_report(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    idle = [m for m in art.report['motions'] if m['motion'] == 'idle'][0]
    assert idle['problems'] == ['x was asked'] and idle['clip_size'] == '720x1280'


def test_the_ground_line_google_keeps_under_the_feet_is_cut_away():
    from PIL import ImageDraw

    def dark_pixels(frames):
        m = GM.make_motion(mp4_of(frames), role='pilot', motion='walk')
        strip = Image.open(io.BytesIO(m.strip)).convert('RGBA')
        return sum(1 for k in range(m.frames) for y in range(strip.height) for x in range(m.fw) if strip.getpixel((k * m.fw + x, y))[3] > 40 and sum(strip.getpixel((k * m.fw + x, y))[:3]) < 150)
    plain, lined = walking(), walking()
    for f in lined:
        ImageDraw.Draw(f).rectangle((20, 202, 290, 205), fill=(20, 20, 20))
    assert dark_pixels(lined) <= dark_pixels(plain) + 120           # the figure's own dark parts are the same; the line (4 rows across the picture, about 1900 dark pixels) is gone


def test_a_missing_video_tool_stops_loudly_before_anything_is_asked_and_the_image_and_ci_install_it(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=1), use(monkeypatch, FakeVideo())          # made while ffmpeg is still there: it cuts its own test videos
    monkeypatch.setitem(sys.modules, 'imageio_ffmpeg', None)           # import raises ImportError
    monkeypatch.setattr(GM.shutil, 'which', lambda name: None)
    with pytest.raises(GM.VideoError, match='ffmpeg is required'):
        GM.decode_frames(b'x')
    GM.draw_videos('studio', art, looks={}, backgrounds=['smoke rises'])
    assert p.calls == [] and 'ffmpeg is required' in art.report['video']['blocked'] and art.motions == {} and art.live == {}          # nothing was paid for
    here = os.path.join(os.path.dirname(__file__), '..')
    read = lambda name: open(os.path.join(here, name), encoding='utf-8').read()          # noqa: E731
    assert 'imageio-ffmpeg==' in read('requirements-video.txt') and '-r requirements-video.txt' in read('requirements-test.txt')
    assert 'requirements-video.txt' in read('Dockerfile') and 'imageio-ffmpeg' not in read('requirements-production.txt')


def test_the_ceiling_this_module_counts_against_is_the_one_the_engine_holds_every_patch_to():
    import inspect
    from omni_prod.game_free.flag import repo_chars
    from omni_prod.repository_patch import apply_patch
    art = art_of(*FULL, stages=2)
    assert inspect.signature(apply_patch).parameters['max_total_chars'].default == repo_chars(False, {}) == 8_000_000
    assert GM.room_chars(art) == GM.room_chars(art, repo_chars(False, {})) == GM.room_chars(art, repo_chars(True, {})) - 12_000_000


def test_a_refused_motion_leaves_a_log_line_and_the_build_goes_on(monkeypatch, caplog):
    import logging
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo(bad={'walk': 'still'}))
    with caplog.at_level(logging.WARNING, logger='omni.game_motion'):
        GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert any('pilot' in r.getMessage() and 'walk' in r.getMessage() and 'refused' in r.getMessage() for r in caplog.records) and len(art.motions['pilot']) == 6


# ---- review of #905 (B1, B4, S1, S2, S3, S5, the hero of a photo) --------------------------------------------------------------------------------------
def test_a_game_too_big_for_the_repository_buys_by_priority_while_there_is_room_and_says_what_was_left_out(monkeypatch):
    art, p = art_of(*FULL, stages=2), use(monkeypatch, FakeVideo())
    art.files['assets/148ai-big.webp'] = (b'x' * 4_200_000, 'image/webp')           # 5.6 M characters of pictures: some of the videos fit in what is left of 8 M, not all
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'])
    v = art.report['video']
    asked = [c['role'] for c in p.calls]
    assert 0 < len(asked) < 17 and asked[0].startswith('pilot') and 'blocked' not in v          # the hero first
    left = v['not_asked']
    assert left and {'stage': 0} in left and 'were not asked' in v['not_asked_reason'] and v['worst_case_chars'] <= v['room_chars']
    assert not any(c['role'].startswith('dragon') for c in p.calls) or all({'stage': n} in left for n in (0, 1))          # a background never takes the place of a character


def test_a_game_with_no_room_at_all_asks_nothing_and_says_why(monkeypatch):
    art, p = art_of(*FULL, stages=2), use(monkeypatch, FakeVideo())
    art.files['assets/148ai-big.webp'] = (b'x' * 5_600_000, 'image/webp')
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'])
    assert p.calls == [] and art.motions == {} and 'were not asked' in art.report['video']['blocked']


def test_the_customers_pictures_and_the_pictures_still_to_come_are_counted_before_the_first_clip(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=1), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves'], held_chars=7_000_000)           # the customer's attached pictures (builder._photo_chars)
    assert p.calls == [] and 'were not asked' in art.report['video']['blocked']
    art2, p2 = art_of(('pilot', 'hero'), stages=1), use(monkeypatch, FakeVideo())
    before = GM.room_chars(art2)
    GM.draw_videos('studio', art2, looks=LOOKS, backgrounds=['a flag waves'])
    assert len(p2.calls) == 8 and art2.report['video']['room_chars'] == before - GM.REPAIR_PICTURES * 213_334          # the room of 5 more drawings is kept


def test_a_game_that_fits_asks_and_reports_its_room(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=1), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves'])
    v = art.report['video']
    assert 'blocked' not in v and len(p.calls) == 8 and 0 < v['worst_case_chars'] <= v['room_chars']


def test_the_worst_case_of_one_game_in_the_owners_budget_is_counted_in_characters_of_the_repository():
    assert GM.worst_case_chars(1, 0) == -(-GM.STRIP_MAX_BYTES * 4 // 3) and GM.worst_case_chars(0, 1) == -(-GM.BG_MAX_BYTES * 4 // 3)


def test_a_clip_that_never_comes_back_does_not_take_the_build_with_it(monkeypatch):
    import threading
    release = threading.Event()
    fake = FakeVideo()
    original = fake.__call__

    def slow(studio, **kw):
        if kw['role'] == 'pilot-hit':
            release.wait(30)
            raise GM.ProviderError('timeout', 'never')
        return original(studio, **kw)
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, slow)
    try:
        GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=3, budget_s=8)
    finally:
        release.set()
    assert 'walk' in art.motions['pilot'] and 'hit' not in art.motions['pilot']
    late = [f for f in art.report['motions_failed'] if f['motion'] == 'hit']
    assert len(late) == 1 and 'not back within' in late[0]['reason'] and late[0]['asked'] is True

    def landed(studio, **kw):          # the next round: the provider hands back the clip the first round paid for
        got = original(studio, **kw)
        got.reused = True
        return got
    use(monkeypatch, landed)
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert 'hit' in art.motions['pilot'] and art.report['video']['clips'] == 7 and Decimal(art.report['video']['quoted_usd']) == Decimal('0.4') * 7          # counted in the money, once


def test_a_step_that_raises_leaves_the_build_going_and_what_came_back(monkeypatch):
    from omni_prod.game_free import builder as B
    from types import SimpleNamespace
    art = art_of(('pilot', 'hero'), stages=0)
    art.motions['pilot'] = {'walk': {'path': 'x'}}
    state = SimpleNamespace(owner=True, art_plan=SimpleNamespace(video='studio', photo=None, consent=None), art=art, sprites=[], request='a game', backgrounds=[], photos=())
    monkeypatch.setattr(B.GM, 'draw_videos', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('pool broke')))
    B._ensure_videos(state)
    assert 'RuntimeError: pool broke' in art.report['video']['error'] and art.motions['pilot'] == {'walk': {'path': 'x'}}


def test_the_money_of_an_earlier_round_is_not_wiped_by_the_next_call(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    first = Decimal(art.report['video']['quoted_usd'])
    art.report['roles'].append({'role': 'bat', 'kind': 'enemy'})
    art.sprites['bat'] = GA.SPRITE_PATH.format(role='bat')
    art.files[art.sprites['bat']] = (png(Image.new('RGBA', (60, 90), (40, 40, 200, 255))), 'image/png')
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert first == Decimal('0.4') * 7 and Decimal(art.report['video']['quoted_usd']) == Decimal('0.4') * 11 and art.report['video']['clips'] == 11


def test_a_loop_that_does_not_close_is_refused_and_a_closed_one_plays_at_the_speed_of_the_clip():
    frames = walking(n=24)
    with pytest.raises(GM.VideoError, match='does not meet the first'):
        GM.make_motion(mp4_of(walking(n=24, drift=3)), role='pilot', motion='walk')
    m = GM.make_motion(mp4_of(frames, fps=12), role='pilot', motion='walk')
    assert m.report['cycle'] is not None and 8 <= m.frames <= 12
    assert m.fps == GM.CYCLE_PLAY_FPS == 12 and m.report['cycle']['frames'] % 8 == 0          # a cycle (8 frames, or a multiple) is played at the pace of the game, 12 a second
    c = GM.find_cycle([Image_png(f) for f in frames[:24]], 2.0)
    assert c is not None and c[0] == 0 and c[1] % 8 == 0 and GM.find_cycle([Image_png(frame())] * 24, 2.0) is None          # a still picture has no cycle


def test_a_loop_is_asked_with_the_same_first_and_last_picture_and_a_strike_with_a_first_only(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    by = {c['role'].split('-', 1)[1]: c['last'] for c in p.calls}
    assert by['idle'] is True and by['walk'] is True and by['strike-a'] is False and by['hit'] is False


def test_a_figure_lying_across_the_picture_is_not_eaten_as_a_ground_line():
    from PIL import ImageDraw
    def lying(i):
        return frame(box=(30, 150, 220, 200), extra=lambda d, i=i: (d.rectangle((30 + (i % 3) * 4, 196, 220, 200), fill=(100, 200, 100)), d.ellipse((50 + (i % 6) * 20, 90, 90 + (i % 6) * 20, 140), fill=(220, 220, 40))))
    frames = [lying(i) for i in range(24)] + [lying(0)]
    m = GM.make_motion(mp4_of(frames), role='boss', motion='fall', loop=False, in_place=False)
    strip = Image.open(io.BytesIO(m.strip)).convert('RGBA')
    bottom = strip.crop((0, strip.height - 6, m.fw, strip.height)).getchannel('A').getbbox()
    assert bottom is not None and (bottom[2] - bottom[0]) > m.fw * 0.6          # the body's lowest rows are still there
    heights = [strip.crop((i * m.fw, 0, (i + 1) * m.fw, m.fh)).getchannel('A').getbbox() for i in range(m.frames)]
    assert min(b[3] - b[1] for b in heights) >= 105, heights          # every frame keeps all of the figure's own rows (90 to 200 in the clip): none was taken for a ground line


def test_the_hero_made_from_the_customers_photo_gets_its_motions_with_the_person_and_the_consent(monkeypatch):
    art, p = art_of(stages=0), use(monkeypatch, FakeVideo())
    hero = Image.new('RGB', (120, 180), (0, 255, 0))
    ImageDraw.Draw(hero).rectangle((40, 20, 80, 170), fill=(200, 40, 40))          # the cartoon of the photo is drawn on flat green (game_studio_art.hero_prompt)
    art.files['assets/148ai-hero-1.png'] = (png(hero), 'image/png')
    art.hero = 'assets/148ai-hero-1.png'
    GM.draw_videos('studio', art, looks={}, backgrounds=[], consent='the owner')
    assert sorted(art.motions.get('hero', {})) == sorted(GM.MOTIONS['hero'])
    assert all(c['person'] is True and c['consent'] == 'the owner' for c in p.calls) and len(p.calls) == 7


def test_only_one_clip_is_cut_at_a_time_while_the_waits_for_google_stay_parallel(monkeypatch):
    import threading
    import time
    state = {'now': 0, 'most': 0}
    guard = threading.Lock()
    art, p = art_of(('pilot', 'hero'), ('bat', 'enemy'), stages=0), use(monkeypatch, FakeVideo())
    real = GM.make_motion

    def counted(*a, **k):
        with guard:
            state['now'] += 1
            state['most'] = max(state['most'], state['now'])
        time.sleep(0.15)
        try:
            return real(*a, **k)
        finally:
            with guard:
                state['now'] -= 1
    monkeypatch.setattr(GM, 'make_motion', counted)
    GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=3)
    assert state['most'] == 1 and len(art.motions['pilot']) == 7          # three loops cut together held 978 MB: one at a time


def test_a_refused_video_step_is_a_line_in_the_summary_the_customer_reads():
    from omni_prod.game_free import builder as B
    from types import SimpleNamespace
    art = art_of(('pilot', 'hero'), stages=0)
    art.report['video'] = {'blocked': 'the videos of this game can take 5,000,000 characters and 1,000 are left: 17 clip(s) were not asked'}
    art.report['motions_failed'] = [{'role': 'pilot', 'motion': 'hit', 'reason': 'x'}]
    text = B._art_warning(SimpleNamespace(art=art))
    assert 'VIDEO WARNING' in text and 'were not asked' in text and '1 motion(s)' in text
    assert B._art_warning(SimpleNamespace(art=art_of(('pilot', 'hero'), stages=0))) == ''


def Image_png(im):
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def test_a_loop_with_no_clear_cycle_keeps_the_whole_clip_at_its_real_speed_and_says_so():
    n = 24
    sweep = [frame(box=(100, 60, 156, 200), extra=lambda d, i=i: d.rectangle((90, 160, 166 - 0, 160 + 10 + int(30 * __import__('math').sin(3.14159 * i / n)), ), fill=(40, 40, 160))) for i in range(n)]
    m = GM.make_motion(mp4_of(sweep + [sweep[0]], fps=12), role='pilot', motion='walk')
    assert m.report['cycle'] is None and abs(m.frames / m.fps - 2.0) < 0.7          # one slow sweep of 2 s: the old way


def _blow_in(i, last=4, second=False):
    def draw(d):
        if i < last:
            d.rectangle((0, 100, 20 + i * 4, 112), fill=(30, 30, 30))                   # an arm from the side, touching the edge
            if second:
                d.rectangle((20, 40, 70, 150), fill=(20, 20, 20))                    # a second body
    return draw


def _strike(n=24, reach=lambda i: min(i * 6, 80) if i < 14 else max(0, 80 - (i - 14) * 20), blow=None, speed_line=False):
    out = []
    for i in range(n):
        def extra(d, i=i):
            d.rectangle((156, 100, 156 + max(4, reach(i)), 112), fill=(220, 120, 40))
            if speed_line:
                d.rectangle((160, 60, 250, 63), fill=(255, 255, 255))
            if blow:
                blow(i)(d)
        out.append(frame(box=(100, 60, 156, 200), extra=extra))
    return out


def test_frames_at_the_start_where_a_blow_comes_in_from_the_side_are_cut_and_the_hit_is_marked():
    m = GM.make_motion(mp4_of(_strike(blow=lambda i: _blow_in(i, 4, second=True))), role='rival', motion='strike-a', loop=False, in_place=False)
    plain = GM.make_motion(mp4_of(_strike()), role='rival', motion='strike-a', loop=False, in_place=False)
    assert m.report['frames'] >= GM.MOTION_MIN_FRAMES and m.hit is not None and 0 <= m.hit < m.frames and plain.hit is not None
    first = Image.open(io.BytesIO(m.strip)).convert('RGBA').crop((0, 0, m.fw, m.fh))
    assert first.getchannel('A').getbbox() is not None          # no side blow in the first frame: the figure is whole and its arm is small


def test_one_bad_frame_leaves_the_clean_run_and_the_paid_clip_is_kept():
    bad = lambda i: _blow_in(0, 1, second=True) if i == 12 else (lambda d: None)
    clip = [GM.decode_frames(mp4_of(_strike(blow=bad)))]
    assert GM._clean_start(clip[0], 'rival strike-a') == (0, 12)
    m = GM.make_motion(mp4_of(_strike(blow=bad)), role='rival', motion='strike-a', loop=False, in_place=False)
    assert m.report['frames'] >= GM.MOTION_MIN_FRAMES


def test_a_second_body_or_an_edge_touch_after_the_clean_frame_rejects_the_motion():
    def late(i):
        return _blow_in(0, 1, second=True) if i in (5, 11, 17) else (lambda d: None)          # no 8 clean frames in a row are left
    with pytest.raises(GM.VideoError, match='after the clean frame'):
        GM.make_motion(mp4_of(_strike(blow=late)), role='rival', motion='strike-a', loop=False, in_place=False)


def test_the_hit_is_the_first_frame_at_97_percent_of_the_reach_and_speed_lines_are_not_the_arm():
    plain = GM.make_motion(mp4_of(_strike()), role='rival', motion='strike-a', loop=False, in_place=False)
    lines = GM.make_motion(mp4_of(_strike(speed_line=True)), role='rival', motion='strike-a', loop=False, in_place=False)
    assert plain.hit is not None and plain.hit >= plain.frames // 3 and lines.hit == plain.hit          # the white line is as far as the arm in every frame, and is not measured
    assert GM.make_motion(mp4_of(_strike()), role='rival', motion='hit', loop=False, in_place=True).hit is None          # only a strike has a hit frame


def test_a_live_background_keeps_its_orientation_and_is_cut_to_1280_by_720_either_way():
    from omni_prod.providers.google_video import probe_mp4
    for size, want in (((1920, 1080), (1280, 720)), ((1080, 1920), (720, 1280)), ((640, 360), (640, 360))):
        n = 12
        frames = [Image.new('RGB', size, (30 + 10 * (i % 2) * 0, 90, 160)) for i in range(n)]
        d = ImageDraw.Draw(frames[3]); d.rectangle((10, 10, 60, 60), fill=(250, 250, 0))
        frames.append(frames[0])
        live = GM.make_live_background(mp4_of(frames, fps=12), stage=0)
        got = probe_mp4(live.mp4)
        assert (got['width'], got['height']) == want, (size, got)


def test_the_body_stays_where_it_stood_when_the_reach_of_a_strike_widens_the_frame_and_the_standing_height_is_the_clips_own():
    strike = GM.make_motion(mp4_of(_strike()), role='rival', motion='strike-a', loop=False, in_place=False)
    still = GM.make_motion(mp4_of([frame(extra=lambda d, i=i: d.rectangle((150, 42 - (i % 3) * 14, 160, 110), fill=(220, 120, 40))) for i in range(24)]), role='rival', motion='hit', loop=True, in_place=True)          # the arm goes up above the head: the box is taller than the figure standing
    assert 0.15 < strike.ax < 0.3 and 0.4 < still.ax < 0.7, (strike.ax, still.ax)              # the legs stood at x=128 of a frame that runs from the back (100) to the end of the reach (236, or 188 for a short one)
    assert 150 <= strike.ref_h <= 170 and 150 <= still.ref_h <= 170, (strike.ref_h, still.ref_h)          # the standing figure, 160 px tall (head included) in the clip's own pixels, whatever the box of the motion was
    assert strike.report['ax'] == strike.ax and strike.report['ref_h'] == strike.ref_h
    assert still.src_h > still.ref_h + 20, (still.src_h, still.ref_h)          # the standing height is not the height of the motion's own box (a raised arm makes that taller)


def test_a_jump_stands_on_one_line_in_its_strip_the_game_lifts_the_character_not_the_strip():
    def up(i):
        lift = [0, 0, 3, 9, 18, 25, 18, 9, 3, 0, 0, 0][i % 12]
        return frame(box=(100, 60 - lift, 156, 200 - lift), extra=lambda d: d.rectangle((100 - lift * 3, 100 - lift, 100, 112 - lift), fill=(220, 120, 40)))
    jump = GM.make_motion(mp4_of([up(i) for i in range(24)]), role='pilot', motion='jump', loop=False, in_place=False)
    from PIL import Image
    strip = Image.open(io.BytesIO(jump.strip)).convert('RGBA')
    bottoms = [strip.crop((i * jump.fw, 0, (i + 1) * jump.fw, jump.fh)).getchannel('A').getbbox()[3] for i in range(jump.frames)]
    assert max(bottoms) - min(bottoms) <= 2, bottoms


def test_a_clip_that_only_drifts_has_no_cycle_and_a_breath_with_no_short_cycle_is_played_forward_and_back():
    drifting = [Image_png(f) for f in walking(n=40, drift=2)]
    assert GM.find_cycle(drifting, 4.0) is None                  # the farther apart two frames are the more they differ: no dip, no cycle
    breath = [frame(extra=lambda d, i=i: d.rectangle((100, 60, 156 + i * 3, 200), fill=(40, 40, 160))) for i in range(24)]          # a breath taken once, end to end: the last frame is not the first
    m = GM.make_motion(mp4_of(breath), role='pilot', motion='idle')
    assert m.pp is True and m.frames == 8 and m.fps == 8 and m.report['pingpong'] is True and m.report['cycle'] is None
    with pytest.raises(GM.VideoError, match='does not meet the first'):
        GM.make_motion(mp4_of(breath), role='pilot', motion='walk')          # only a breath may be taken end to end


def test_the_loop_check_looks_inside_the_figures_box_a_walk_that_ends_mid_step_is_refused():
    def legs(open_):
        return frame(extra=lambda d: d.rectangle((84, 160, 172, 200), fill=(40, 40, 160)) if open_ else None)
    frames = [legs(False)] * 8 + [legs(True)]                      # the same picture, then the legs open: a small share of the whole picture
    assert GM._mean_diff(Image_png(frames[0]), Image_png(frames[-1])) < GM.LOOP_MAX_DIFF
    assert GM._figure_diff(Image_png(frames[0]), Image_png(frames[-1])) > GM.LOOP_FIGURE_MAX_DIFF
    with pytest.raises(GM.VideoError, match='inside the box of the figure'):
        GM.make_motion(mp4_of([legs(i % 8 > 3) if i < 15 else legs(True) for i in range(16)] + [legs(True)]), role='pilot', motion='walk')


def test_a_clip_that_comes_back_in_a_later_round_is_no_longer_a_failure_in_the_report(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo(bad={'strike-b': 'cap'}))
    GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=1)
    assert {(x['role'], x['motion']) for x in art.report['motions_failed']} == {('pilot', 'strike-b'), ('pilot', 'jump'), ('pilot', 'win')}
    art.video_done.discard(('pilot', 'strike-b'))
    use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[], parallel=1)          # jump and win were never asked (skipped): this round asks them
    assert {(x['role'], x['motion']) for x in art.report['motions_failed']} == set() and {'jump', 'win', 'strike-b'} <= set(art.motions['pilot'])


def test_the_money_cap_and_a_failed_clip_are_in_the_summary_the_customer_reads_with_the_reason():
    from omni_prod.game_free import builder as B
    from types import SimpleNamespace
    art = art_of(('pilot', 'hero'), stages=0)
    art.report['motions_failed'] = [{'role': 'pilot', 'motion': 'strike-b', 'reason': 'cap: the build reached its spend cap', 'asked': True}, {'role': 'pilot', 'motion': 'jump', 'reason': 'cap: the build reached its spend cap', 'asked': False},
                                    {'role': 'pilot', 'motion': 'win', 'reason': 'VideoError: frame 3 of 9 is empty', 'asked': True}]
    text = B._art_warning(SimpleNamespace(art=art))
    assert 'VIDEO WARNING' in text and 'spend cap' in text and '3 motion(s)' in text


def test_the_ffmpeg_that_cut_the_clips_is_on_the_report_with_its_version(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    f = art.report['video']['ffmpeg']
    assert f['path'] and f['version'].startswith('ffmpeg version')


# ---- the review of #905 at b297417e: B1, S1, S2, S3 -----------------------------------------------------------------------------------------
class _Stop(BaseException):
    """The owner's stop or a stale worker: a BaseException out of the progress call, as build_control raises it."""


def test_the_step_tells_the_build_it_is_alive_while_a_clip_is_awaited_and_with_every_clip_that_came_back(monkeypatch):
    from omni_prod.queueing import OWNER_BUILD_PROGRESS_WINDOW_SECONDS
    assert GM.PROGRESS_EVERY_S * 2 < OWNER_BUILD_PROGRESS_WINDOW_SECONDS < GM.draw_videos.__kwdefaults__['budget_s']          # the budget (1,800 s) is longer than the window (900 s): the step must tick inside it
    ticks = []
    slow = FakeVideo()
    real = slow.__call__

    def waits(*a, **k):
        time.sleep(0.25)
        return real(*a, **k)
    monkeypatch.setattr(GM, 'PROGRESS_EVERY_S', 0.05)
    monkeypatch.setattr(GM, 'make_clip', waits)
    art = art_of(*FULL, stages=2)
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'], parallel=1, progress=lambda: ticks.append(time.monotonic()))
    clips = art.report['video']['clips']
    assert clips >= 15 and len(ticks) > clips + 15, (clips, len(ticks))          # one per clip that came back, and more while a clip was awaited
    assert max(b - a for a, b in zip(ticks, ticks[1:])) < 0.6


def test_a_stop_in_the_middle_keeps_the_clips_already_cut_and_a_retry_asks_only_the_rest(monkeypatch):
    art, p = art_of(*FULL, stages=0), use(monkeypatch, FakeVideo())
    calls = {'n': 0}

    def progress():
        calls['n'] += 1
        if len(art.motions.get('pilot', {})) >= 3:          # the owner's stop arrives once three strips are in the game
            raise _Stop()
    with pytest.raises(_Stop):
        GM.draw_videos('studio', art, looks=LOOKS, backgrounds=[], parallel=1, progress=progress)
    kept = {(r, m) for r, ms in art.motions.items() for m in ms}
    assert len(kept) >= 3 and all(art.files[v['path']][0] for ms in art.motions.values() for v in ms.values())          # cut and kept, not lost with the step
    asked = len(p.calls)
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=[], parallel=1)
    again = [c['role'] for c in p.calls[asked:]]
    assert not any(c.split('-')[0] + '|' + c.split('-', 1)[1] in {r + '|' + m for r, m in kept} for c in again if '-' in c)          # what was cut is not asked again


def test_the_look_the_customer_asked_for_is_in_every_clip_request_and_without_one_the_text_is_as_before(monkeypatch):
    from omni_prod.game_look import LOOKS as LOOK_TEXTS
    art, p = art_of(('pilot', 'hero'), ('bat', 'enemy'), stages=1), use(monkeypatch, FakeVideo())
    art.look = 'arcade-90s'
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves'])
    assert p.calls and all(LOOK_TEXTS['arcade-90s']['keep'] in c['prompt'] for c in p.calls)          # characters and the background
    art2, p2 = art_of(('pilot', 'hero'), ('bat', 'enemy'), stages=1), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art2, looks=LOOKS, backgrounds=['a flag waves'])
    assert p2.calls and not any(t['keep'] in c['prompt'] for t in LOOK_TEXTS.values() for c in p2.calls)
    assert sorted(c['prompt'] for c in p2.calls) == sorted(c['prompt'].replace(' ' + LOOK_TEXTS['arcade-90s']['keep'], '') for c in p.calls)          # with no look: exactly the text of today


def test_a_second_round_with_nothing_left_to_ask_is_no_warning_and_keeps_what_the_build_has_spent(monkeypatch):
    from omni_prod.game_free import builder as B
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=[])
    assert p.calls
    art.report['video']['build_spent_usd'] = '10.92'
    asked = len(p.calls)
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=[])                # a repair round: every clip of the plan is decided
    video = art.report['video']
    assert len(p.calls) == asked and 'blocked' not in video and video['nothing_to_ask'] is True
    assert video['build_spent_usd'] == '10.92' and Decimal(video['quoted_usd']) > 0 and video['clips'] == asked
    assert 'VIDEO WARNING' not in (B._art_warning(art) or '')


def test_the_builders_video_step_counts_the_customers_pictures_and_hands_over_the_build_progress(monkeypatch):
    from omni_prod.game_free import builder as B
    from types import SimpleNamespace
    seen = {}
    monkeypatch.setattr(B.GM, 'draw_videos', lambda *a, **k: seen.update(k))
    art = art_of(('pilot', 'hero'), stages=0)
    photo = io.BytesIO()
    Image.new('RGB', (900, 900), (120, 90, 60)).save(photo, format='JPEG')
    state = SimpleNamespace(owner=True, art_plan=SimpleNamespace(video='studio', photo=None, consent=None), art=art, sprites=[], request='a game', backgrounds=[], photos=((photo.getvalue(), 'image/jpeg', 'me'),))
    ticks = []
    B._ensure_videos(state, lambda: ticks.append(1))
    assert seen['held_chars'] == B._photo_chars(state) > 1_000 and seen['progress'] is not None
    seen['progress']()
    assert ticks == [1]
    assert B._progress_of(SimpleNamespace(on_progress=lambda: ticks.append(2))) is not None and B._progress_of(SimpleNamespace())() is None


def test_the_room_kept_for_a_repair_round_is_taken_from_what_the_clips_may_use(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    held = GM.room_chars(art) - GM.REPAIR_PICTURES * -(-GM.MAX_SPRITE_CHARS_BYTES * 4 // 3) - GM.worst_case_chars(1, 0) + 1          # one character short of a walk strip plus the repair pictures
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=[], held_chars=held)
    assert not any('walk' in c['role'] for c in p.calls) and art.report['video']['not_asked']
    art2, p2 = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art2, looks=LOOKS, backgrounds=[], held_chars=held - 2)
    assert any('walk' in c['role'] for c in p2.calls)


def test_the_strip_is_searched_with_a_fast_encode_and_only_the_one_that_fits_is_encoded_slowly(monkeypatch):
    methods = []
    real = Image.Image.save

    def save(self, fp, format=None, **kw):
        if format == 'WEBP':
            methods.append(kw.get('method'))
        return real(self, fp, format=format, **kw)
    monkeypatch.setattr(Image.Image, 'save', save)
    m = GM.make_motion(mp4_of(walking()), role='pilot', motion='walk', loop=True)
    assert methods.count(6) == 1 and methods[-1] == 6 and set(methods[:-1]) == {GM.STRIP_SEARCH_METHOD} and m.frames > 1          # one slow encode (was one at every size and quality tried)
    assert len(m.strip) <= GM.STRIP_MAX_BYTES


def test_a_strip_that_only_the_slowest_encode_fits_is_kept_not_refused(monkeypatch):
    """Review of #905, N1: a fast encode is larger than the slowest one, so "does not fit" decided by the fast one threw away a paid clip."""
    strips, real = [], GM._webp
    monkeypatch.setattr(GM, '_webp', lambda strip, q, method: strips.append(strip) or real(strip, q, method))
    mp4 = mp4_of(walking())
    GM.make_motion(mp4, role='pilot', motion='walk')
    lowest = GM.STRIP_WEBP_QUALITIES[-1]
    fast, search, slow = (real(strips[0], lowest, method) for method in (2, 4, 6))
    assert len(slow) < len(search) <= len(slow) * GM.STRIP_SLOW_MARGIN and len(slow) < len(fast)          # this strip is one that only the slowest encode brings under a limit of its own size
    monkeypatch.setattr(GM, 'STRIP_MAX_BYTES', len(slow))
    m = GM.make_motion(mp4, role='pilot', motion='walk')
    assert m.report['webp_quality'] == lowest and m.strip == slow


def test_a_game_loop_is_held_to_300_kb_and_another_caller_may_give_its_own_ceiling():
    noisy = [Image.effect_noise((320, 240), 40).convert('RGB') for _ in range(48)]
    mp4 = mp4_of(noisy)
    assert len(GM.platform_mp4(mp4, seconds=4.0)) <= 300_000 < len(GM.platform_mp4(mp4, seconds=4.0, max_bytes=2_000_000))
    with pytest.raises(GM.VideoError, match=r'does not fit 1000 bytes .*crf 30'):
        GM.platform_mp4(mp4, seconds=4.0, max_bytes=1000, crfs=(30,))


# ---- consistency of a role's motions (games plan 1א): synthetic strips, so what is proved is the measure and the code, not a real clip --------------------
FIG = (200, 40, 40)


def _strip(boxes, colour=FIG, fw=100, fh=100):
    """A strip of len(boxes) frames, each frame a figure filling its box (x0, y0, x1, y1) in frame pixels."""
    im = Image.new('RGBA', (fw * len(boxes), fh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        d.rectangle((i * fw + x0, y0, i * fw + x1 - 1, y1 - 1), fill=colour + (255,))
    out = io.BytesIO()
    im.save(out, format='WEBP', lossless=True)
    return out.getvalue()


STAND = [(40, 20, 60, 100), (38, 20, 62, 100), (40, 20, 60, 100), (42, 20, 58, 100)]          # 80 px tall, a little wider and narrower, legs at 50, feet on the bottom row


def _entry(motion, boxes, **over):
    return {'path': f'assets/148ai-motion-hero-{motion}.webp', 'frames': len(boxes), 'fw': 100, 'fh': 100, 'fps': 10, 'loop': motion in GM.LOOPING, 'src_h': 100, 'ax': 0.5, 'ref_h': 80, **over}


def _measure(**more):
    """idle, a walk drawn alike, and the motions given as name: (boxes, entry overrides[, colour])."""
    motions, strips = {}, {}
    for name, (boxes, over, *colour) in {'idle': (STAND, {}), 'walk': (STAND[::-1], {}), **more}.items():
        e = _entry(name, boxes, **over)
        motions[name], strips[e['path']] = e, _strip(boxes, *colour)
    return GM.consistency({'hero': motions}, strips)['roles']['hero']


def test_motions_drawn_alike_pass_and_a_motion_cut_to_a_taller_box_is_drawn_at_the_standing_height():
    # a strike whose box is 120 clip pixels tall (the arm up): its 80-pixel figure is 66.7 px of a 100 px frame; drawn by src_h / ref_h it is as tall as the standing one
    # and a clip of twice the resolution (its standing figure 160 of its own pixels): each motion is scaled by ITS clip's standing height, not by another clip's
    r = _measure(**{'strike-a': ([(40, 33, 60, 100)] * 4, {'src_h': 120}), 'win': (STAND, {'src_h': 200, 'ref_h': 160})})
    assert [m for m, row in r.items() if row['findings']] == [], r
    assert r['walk']['display'] == {'height': 1.0, 'width': 1.0, 'centre': 0.0, 'feet': 0.0}
    assert abs(r['strike-a']['display']['height'] - 1) <= 0.02 and abs(r['strike-a']['source']['height'] - 1) <= 0.02, r['strike-a']
    assert r['win']['display']['height'] == 1.0 and r['win']['source']['height'] == 1.0, r['win']


def test_a_strip_scaled_1_2_times_and_shifted_is_caught_in_the_source_and_on_the_screen():
    big = [(50, 4, 74, 100)] * 4          # 96 px tall (x1.2), its legs 12 px to the right; the entry claims the standing height of the others
    r = _measure(run=(big, {}), hit=([(50, 4, 74, 96)] * 4, {}))          # the hit also stands 4 px above the ground line
    run, hit = r['run'], r['hit']
    assert run['source']['height'] == 1.2 and run['display']['height'] == 1.2, run
    assert {'source height 1.2', 'display height 1.2', 'display centre 0.15'} <= set(run['findings']), run
    assert 'display feet -0.05' in hit['findings'], hit


def test_a_wrong_anchor_is_a_defect_of_the_screen_not_of_the_clip():
    r = _measure(walk=(STAND, {'ax': 0.3}))
    assert r['walk']['findings'] == ['display centre 0.25'], r['walk']          # the frame's point 0.3 is put at x: the legs at 0.5 are drawn 0.2 of a 1.25-wide frame to the right
    assert r['walk']['source'] == {'height': 1.0, 'width': 1.0, 'centre_drift': 0.0, 'foot_drift': 0.0, 'colour_drift': 0.0}


def test_a_jump_a_crouch_and_a_fall_change_their_height_by_nature_and_are_measured_not_judged():
    low = [(30, 60, 70, 100)] * 4
    r = _measure(jump=(low, {}), crouch=(low, {}), fall=(low, {}))
    for m in ('jump', 'crouch', 'fall'):
        assert r[m]['exempt'] and r[m]['findings'] == [] and r[m]['display']['height'] == 0.5, r[m]


def test_a_motion_in_other_colours_is_a_defect_of_the_clip():
    r = _measure(walk=(STAND, {}, (30, 200, 60)))
    assert r['walk']['findings'] == ['source colour_drift 1.0'] and r['walk']['display']['height'] == 1.0, r['walk']


def test_a_game_made_before_ref_h_says_its_source_is_not_measured_and_draws_by_the_standing_motion():
    r = _measure(walk=(STAND, {'ref_h': 0}))
    assert 'not_measured' in r['walk']['source'] and r['walk']['display']['height'] == 0.8, r['walk']          # 80/100 of a frame drawn 100/100 (motionRef: the idle's src_h)
    assert r['walk']['findings'] == ['display height 0.8']


def test_a_strip_that_is_not_what_its_entry_says_is_reported_loudly_not_measured():
    motions = {'idle': _entry('idle', STAND)}
    out = GM.consistency({'hero': motions}, {motions['idle']['path']: _strip(STAND[:2])})
    assert out['roles']['hero']['error'].startswith('not measured: the strip is 200x100'), out


def test_the_video_step_writes_the_consistency_of_every_motion_on_the_report(monkeypatch):
    art = art_of(('pilot', 'hero'), stages=0)
    use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks=LOOKS)
    c = art.report['consistency']
    assert sorted(c['roles']['pilot']) == sorted(GM.MOTIONS['hero']) and c['targets']['height'] == GM.CONSISTENCY_HEIGHT, c
    assert all('display' in row and 'source' in row for row in c['roles']['pilot'].values()), c
