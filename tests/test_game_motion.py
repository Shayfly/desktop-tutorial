"""From an MP4 to what the game plays (omni_prod/game_motion.py). Every MP4 here is made by ffmpeg from PIL frames: no provider, no Google call, no money. NOT tested here: what Google's
video really looks like (the numbers are estimates until a real clip). Mutations: tests/negative_controls/game_motion.json."""
import io
import os
import subprocess
import tempfile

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
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-framerate', str(fps), '-i', os.path.join(d, 'f%04d.png'), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', out],
                       check=True, capture_output=True)
        return open(out, 'rb').read()


def walking(n=24, drift=0):
    """A figure whose legs open and close (its width changes), feet on y=200, a little sway; `drift` moves its middle."""
    out = []
    for i in range(n):
        s = (i % 8) - 4
        out.append(frame(box=(100 + drift * i, 60, 156 + drift * i, 200), extra=lambda d, s=s, i=i: d.rectangle((90 + s * 3 + drift * i, 160, 166 - s * 3 + drift * i, 200), fill=(40, 40, 160))))
    return out


def test_a_walk_video_becomes_eight_frames_of_one_size_with_the_feet_on_one_line():
    m = GM.make_motion(mp4_of(walking()), role='pilot', motion='walk')
    assert m.frames == GM.MOTION_FRAMES == 8 and m.fh <= GM.FRAME_MAX_SIDE and m.fw > 0
    strip = Image.open(io.BytesIO(m.strip))
    assert strip.size == (m.fw * 8, m.fh) and strip.mode == 'RGBA'
    feet = []
    for i in range(8):
        a = strip.crop((i * m.fw, 0, (i + 1) * m.fw, m.fh)).getchannel('A').point(lambda v: 255 if v > 40 else 0)
        feet.append(a.getbbox()[3])
    assert max(feet) - min(feet) <= 2 and m.report['motion'] == 'walk'


def test_the_body_of_an_in_place_motion_stays_on_one_middle_even_when_the_video_drifts():
    m = GM.make_motion(mp4_of(walking(drift=3)), role='pilot', motion='walk')
    strip = Image.open(io.BytesIO(m.strip))
    mids = []
    for i in range(8):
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
    with pytest.raises(GM.VideoError, match=r'pilot walk frame \d of 8'):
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
    with pytest.raises(GM.VideoError, match='frames, 8 are needed'):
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
    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=codec_type', '-of', 'csv=p=0', '-i', '/dev/stdin'], input=live.mp4, capture_output=True)
    assert probe.stdout.strip() == b''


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

    def __call__(self, studio, *, role, first_frame, description, seconds, last_frame=None, references=(), resolution=None, aspect_ratio='16:9', shows_person, consent=None):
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
    assert len(p.calls) == 7 + 3 + 5 + 2 and art.report['video']['clips'] == 17 and art.report['video']['quoted_usd'] == str(Decimal('0.4') * 17)
    assert all(art.files[m['path']][1] == 'image/png' for by in art.motions.values() for m in by.values()) and art.files['assets/148ai-live-0.mp4'][1] == 'video/mp4'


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
    c = p.calls[0]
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
    assert asked == ['idle', 'walk', 'strike-a', 'strike-b'] and len(art.report['motions_failed']) == 4        # strike-b refused, jump, hit and win never asked
    assert [x['asked'] for x in art.report['motions_failed']] == [True, False, False, False]


def test_a_character_without_a_picture_gets_no_video(monkeypatch):
    art, p = art_of(stages=0), use(monkeypatch, FakeVideo())
    art.report['roles'].append({'role': 'ghost', 'kind': 'hero', 'source': 'fallback'})
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert p.calls == [] and art.motions == {}


def test_other_kinds_get_no_video_in_this_step(monkeypatch):
    art, p = art_of(('rock', 'obstacle'), ('coin', 'collectible'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert p.calls == []


def test_a_character_is_asked_portrait_with_its_own_first_picture_on_green_with_wide_margins_and_three_seconds(monkeypatch):
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[])
    c = p.calls[0]
    assert c['ratio'] == '9:16' and c['seconds'] == 3 and c['refs'] == 0 and c['last'] is False and c['person'] is False
    im = Image.open(io.BytesIO(c['first'][0])).convert('RGB')
    assert im.size == (720, 1280) and im.getpixel((0, 0)) == (0, 255, 0) and im.getpixel((719, 1279)) == (0, 255, 0)
    box = Image.eval(im.convert('L'), lambda v: 255 if v != 150 else 0).getbbox()
    assert box[0] >= 720 * 0.15 and box[2] <= 720 * 0.85 and box[3] <= 1280 * 0.9           # nothing near an edge


def test_a_picture_of_a_real_person_is_asked_with_shows_person_and_the_consent(monkeypatch):
    art, p = art_of(('pilot', 'hero'), ('bat', 'enemy'), stages=0), use(monkeypatch, FakeVideo())
    GM.draw_videos('studio', art, looks={}, backgrounds=[], shows_person=lambda role, kind: kind == 'hero', consent='the owner')
    assert {c['role'].split('-')[0]: (c['person'], c['consent']) for c in p.calls} == {'pilot': (True, 'the owner'), 'bat': (False, None)}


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
    assert dark_pixels(lined) <= dark_pixels(plain) + 20           # the figure's own dark parts are the same; the line (4 rows across the picture, about 1900 dark pixels) is gone


def test_a_missing_ffmpeg_or_ffprobe_stops_loudly_and_the_image_installs_both(monkeypatch):
    monkeypatch.setattr(GM.shutil, 'which', lambda name: None)
    with pytest.raises(GM.VideoError, match='ffmpeg is required'):
        GM.decode_frames(b'x')
    with pytest.raises(GM.VideoError, match='ffprobe is required'):
        GM.probe_seconds(b'x')
    dockerfile = open(os.path.join(os.path.dirname(__file__), '..', 'Dockerfile'), encoding='utf-8').read()
    assert 'apt-get install -y --no-install-recommends ffmpeg' in dockerfile and 'ffprobe -version' in dockerfile


def test_a_refused_motion_leaves_a_log_line_and_the_build_goes_on(monkeypatch, caplog):
    import logging
    art, p = art_of(('pilot', 'hero'), stages=0), use(monkeypatch, FakeVideo(bad={'walk': 'still'}))
    with caplog.at_level(logging.WARNING, logger='omni.game_motion'):
        GM.draw_videos('studio', art, looks={}, backgrounds=[])
    assert any('pilot' in r.getMessage() and 'walk' in r.getMessage() and 'refused' in r.getMessage() for r in caplog.records) and len(art.motions['pilot']) == 6
