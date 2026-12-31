"""Each motion as its own short video (OMNI_GAME_CLIPS; game_motion.cut_clip): the clip is cut from the same Google frames as the strip, on their green, over the strip's box, with the
strip's own length, in the layout the platform carries. The MP4s are made by ffmpeg from PIL frames: no provider, no money.
Mutations: tests/negative_controls/game_clips.json."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from omni_prod import game_motion as GM
from omni_prod.game_free import assemble, builder, flag
from omni_prod.section_library import hero_video
from tests.test_game_motion import FULL, LOOKS, FakeVideo, art_of, mp4_of, use, walking, frame


def green(p):
    return p[1] > 180 and p[0] < 90 and p[2] < 90


def test_a_motion_comes_with_a_clip_on_green_of_the_strips_box_and_time():
    m = GM.make_motion(mp4_of(walking()), role='hero', motion='walk', clip=True)
    facts = hero_video.check(m.clip)                                           # the one gate every carried video passes
    assert len(m.clip) <= GM.CLIP_MAX_BYTES and m.clip_missing is None
    assert m.clip_s == pytest.approx(m.frames / m.fps, abs=0.001) and facts['seconds'] == pytest.approx(m.clip_s, abs=0.06)
    left, top, w, h = m.clip_box
    assert left <= 0 and top <= 0 and left + w >= 1 and top + h >= 1           # it holds the strip's frame and a margin
    assert facts['width'] / facts['height'] == pytest.approx((w * m.fw) / (h * m.fh), rel=0.05)
    frames = GM.decode_frames(m.clip)
    from PIL import Image
    import io
    for png in (frames[0], frames[len(frames) // 2]):
        im = Image.open(io.BytesIO(png)).convert('RGB')
        assert green(im.getpixel((1, 1))) and green(im.getpixel((im.width - 2, 1)))
        assert not green(im.getpixel((im.width // 2, im.height // 2)))          # the figure is in the middle
    assert len(set(frames)) > len(frames) // 3                                 # it moves


def test_a_strike_clip_has_the_strips_time_and_without_the_flag_there_is_no_clip():
    src = mp4_of([frame(box=(100, 60, 156 + 6 * min(i, 16 - i), 200)) for i in range(17)])
    m = GM.make_motion(src, role='hero', motion='strike-a', loop=False, in_place=False, clip=True)
    assert m.clip and m.clip_s == pytest.approx(m.frames / m.fps, abs=0.001)
    plain = GM.make_motion(src, role='hero', motion='strike-a', loop=False, in_place=False)
    assert plain.clip is None and plain.clip_missing is None and plain.strip == m.strip


def test_a_clip_that_cannot_be_made_keeps_the_strip_and_says_why(monkeypatch):
    monkeypatch.setattr(GM, 'CLIP_MAX_BYTES', 100)
    m = GM.make_motion(mp4_of(walking()), role='hero', motion='walk', clip=True)
    assert m.strip and m.clip is None and 'does not fit' in m.clip_missing


def drawn(monkeypatch, **kw):
    use(monkeypatch, FakeVideo())
    art = art_of(*FULL)
    GM.draw_videos(SimpleNamespace(), art, looks=LOOKS, **kw)
    return art


def test_a_build_with_clips_carries_them_and_the_page_and_a_later_build_keep_them(monkeypatch):
    art = drawn(monkeypatch, clips=True, chars_limit=20_000_000)
    paths = GM.paths_of(art)
    metas = [(r, m, d['clip']) for r, by in paths['motions'].items() for m, d in by.items()]
    assert metas and all(c['path'] == GM.CLIP_PATH.format(role=r, motion=m) and art.files[c['path']][1] == 'video/mp4' for r, m, c in metas)
    assert set(c['path'] for _r, _m, c in metas) <= set(GM.asset_paths(paths))
    page = assemble.build_page('Studio.game({ init: function () {}, update: function () {}, draw: function () {} });', title='t', lang='en',
                               art={'motions': paths['motions'], 'video_on': True})
    assert "media-src 'self'" in page
    doc = GM.file_entries(art)
    repository = {p: 'x' for p in art.files}
    back = GM.paths_from_file(doc, repository)
    assert back['motions'] == paths['motions']
    with pytest.raises(ValueError, match='clip'):
        GM.paths_from_file(doc, {p: 'x' for p in art.files if '-clip-' not in p})


def test_without_the_flag_a_build_is_as_before(monkeypatch):
    art = drawn(monkeypatch, chars_limit=20_000_000)
    assert not [p for p in art.files if '-clip-' in p]
    assert all('clip' not in d for by in GM.paths_of(art)['motions'].values() for d in by.values())
    assert all('clip' not in r and 'clip_missing' not in r for r in art.report['motions'])


def test_a_clip_that_has_no_room_is_left_out_with_the_reason_and_the_strips_stay(monkeypatch):
    import dataclasses
    cut = GM.make_motion
    monkeypatch.setattr(GM, 'make_motion', lambda *a, **kw: dataclasses.replace(cut(*a, **kw), clip=b'x' * 20_000_000))
    art = drawn(monkeypatch, clips=True, chars_limit=20_000_000)
    rows = art.report['motions']
    assert rows and all('no room' in r['clip_missing'] for r in rows)
    assert all(art.files[r['path']] for r in rows) and not [p for p in art.files if '-clip-' in p]


def test_the_flag_is_the_owners_alone_and_off_by_default():
    assert flag.clips_enabled(True, {}) is False
    assert flag.clips_enabled(True, {'OMNI_GAME_CLIPS': 'owner'}) is True
    assert flag.clips_enabled(False, {'OMNI_GAME_CLIPS': 'owner'}) is False
    with pytest.raises(ValueError):
        flag.clips_enabled(True, {'OMNI_GAME_CLIPS': 'on'})


@pytest.mark.parametrize('owner,env,want', [(True, 'owner', True), (False, 'owner', False), (True, 'off', False)])
def test_the_build_asks_for_clips_only_for_the_owner_with_the_flag(monkeypatch, owner, env, want):
    seen = {}
    monkeypatch.setenv('OMNI_GAME_CLIPS', env)
    monkeypatch.setattr(GM, 'draw_videos', lambda *a, **kw: seen.update(kw))
    monkeypatch.setattr(builder, '_fight', lambda s: None)
    monkeypatch.setattr(builder, '_photo_chars', lambda s: 0)
    monkeypatch.setattr(builder, '_repo_chars', lambda s: 20_000_000)
    state = SimpleNamespace(art_plan=SimpleNamespace(video=object(), photo=None, consent=None), art=SimpleNamespace(roster=False, report={}), sprites=[], backgrounds=[], backgrounds_asked=[], request='a game', owner=owner)
    builder._ensure_videos(state)
    assert seen['clips'] is want


@pytest.mark.parametrize('clip', [{'path': 'assets/148ai-clip-hero-hit.mp4', 'box': [0, 0, 1, 1], 's': 1}, {'path': 'assets/148ai-clip-hero-walk.mp4', 'box': [0, 0, 0, 1], 's': 1},
                                  {'path': 'http://x/y.mp4', 'box': [0, 0, 1, 1], 's': 1}, {'path': 'assets/148ai-clip-hero-walk.mp4', 'box': [0, 0, 1, 1]}])
def test_the_page_refuses_a_clip_that_is_not_the_motions_own(clip):
    d = {'path': 'assets/148ai-motion-hero-walk.webp', 'frames': 4, 'fw': 64, 'fh': 64, 'fps': 10, 'loop': True, 'src_h': 100, 'clip': clip}
    with pytest.raises(ValueError, match='generated motion'):
        assemble.build_page('Studio.game({ init: function () {}, update: function () {}, draw: function () {} });', title='t', lang='en', art={'motions': {'hero': {'walk': d}}, 'video_on': True})


def test_clips_leave_the_room_of_the_clips_a_later_round_may_still_ask_for(monkeypatch):
    use(monkeypatch, FakeVideo())
    art = art_of(*FULL)
    GM.draw_videos(SimpleNamespace(), art, looks=LOOKS, chars_limit=20_000_000, clips=True)
    assert [p for p in art.files if '-clip-' in p]
    use(monkeypatch, FakeVideo())
    short = art_of(*FULL)
    limit = GM.RESERVE_CHARS + GM.REPAIR_PICTURES * -(-GM.MAX_SPRITE_CHARS_BYTES * 4 // 3) + GM.worst_case_chars(3, 0) + sum(len(v[0]) * 4 // 3 for v in short.files.values())
    GM.draw_videos(SimpleNamespace(), short, looks=LOOKS, chars_limit=limit, clips=True)
    assert short.report['video']['not_asked'] and short.report['motions']
    assert not [p for p in short.files if '-clip-' in p]          # the room left over is kept for what was not asked


def test_a_bad_flag_value_stops_the_build_before_it_pays(monkeypatch):
    monkeypatch.setenv('OMNI_GAME_CLIPS', 'on')
    with pytest.raises(ValueError, match='OMNI_GAME_CLIPS'):
        builder._check_flags(SimpleNamespace(art_plan=object(), owner=True))


def test_the_drawn_reach_of_a_strike_goes_from_the_clip_to_the_page_and_back_from_the_file(monkeypatch):
    """The second review of #1069: each control covered one end (the measuring, or hits()); the three steps between them (art.motions, .omni/art.json and back, the page's check)
    could each drop the reach and every game would go back to the constant in silence."""
    art = drawn(monkeypatch, chars_limit=20_000_000)
    paths = GM.paths_of(art)
    reach = {(r, m): d['reach'] for r, by in paths['motions'].items() for m, d in by.items() if 'reach' in d}
    assert reach and all(isinstance(v, float) and GM.HIT_REACH_FLOOR <= v <= 3 for v in reach.values()), paths['motions']
    back = GM.paths_from_file(json.loads(json.dumps(GM.file_entries(art))), {p: 'x' for p in art.files})
    assert {(r, m): d['reach'] for r, by in back['motions'].items() for m, d in by.items() if 'reach' in d} == reach
    page = assemble.build_page('Studio.game({ init: function () {}, update: function () {}, draw: function () {} });', title='t', lang='en',
                               art={'motions': paths['motions'], 'video_on': True})
    r, m = next(iter(reach))
    assert '"reach": %s' % reach[(r, m)] in page or '"reach":%s' % reach[(r, m)] in page
