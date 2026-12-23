"""Google's videos through the real builder (Google video on): what a build carries into the repository and the page, what an edit and a repair round do not buy again, and what a refused
motion leaves. The provider is a fake that returns MP4s made by ffmpeg (tests/test_game_motion.py): no Google call, no money. NOT tested here: real Google videos. The page itself is played
in tests/test_game_free_motion_browser.py. Mutations: tests/negative_controls/game_free_motion.json."""
import json

import pytest

from omni_prod import game_studio_art as GA
from omni_prod import game_motion as GM
from omni_prod.game_free import builder as B
from tests.test_game_free_sprites import GAME, SPRITES, Gateway, Transport, answer, provider
from tests.test_game_motion import FakeVideo


def build(monkeypatch, video=True, fake=None, bg=('a flag waves', 'smoke rises'), transport=None, request='a space courier game'):
    """A build through the real FreeGenerator. `video`: the build has Google video on (ArtPlan.video is a studio, as OMNI_GAME_VIDEO=owner makes it for the owner); the clips come from `fake`."""
    fake = FakeVideo() if fake is None else fake
    monkeypatch.setattr(GM, 'make_clip', fake)
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(transport or Transport()), lambda x: x, video='studio' if video else None))
    s.request = request
    ans = answer()
    if bg is not None:
        ans['backgrounds'] = list(bg)
    gw = Gateway([ans])
    files = {f.path: f.content for f in B.FreeGenerator(gw, s).generate(None)}
    return s, gw, files, fake


def test_a_build_without_video_asks_none_and_writes_main_s_files(monkeypatch):
    s, gw, files, fake = build(monkeypatch, video=False)
    assert fake.calls == [] and not any('148ai-motion' in p or '148ai-live' in p for p in files)
    art = json.loads(files['.omni/art.json'])
    assert list(art) == ['schema', 'roles', 'cap', 'quoted_usd', 'provider', 'fallbacks', 'dropped', 'stages', 'english']
    page = files['index.html']
    assert "media-src 'none'" in page and 'motions' not in page.split('window.__art')[1].split('</script>')[0]
    assert 'what MOVES' not in json.dumps(gw.calls[0], default=str)


def test_with_video_the_motions_and_the_loops_reach_the_repository_the_page_and_art_json(monkeypatch):
    s, gw, files, fake = build(monkeypatch)
    for motion in GM.MOTIONS['hero']:
        assert f'assets/148ai-motion-pilot-{motion}.webp' in files
    assert 'assets/148ai-live-0.mp4' in files and 'assets/148ai-live-1.mp4' in files and 'assets/148ai-live-2.mp4' not in files
    assert not any('motion-rock' in p for p in files)                                   # an obstacle has no video in this step
    art = json.loads(files['.omni/art.json'])
    assert {m['motion'] for m in art['motions']} == set(GM.MOTIONS['hero']) and art['motions_failed'] == [] and [x['stage'] for x in art['live']] == [0, 1]
    assert art['video']['clips'] == 7 + 2 and art['video']['genre'] == 'action'
    page = files['index.html']
    blob = json.loads(page.split('window.__art = ')[1].split(';</script>')[0])
    assert sorted(blob['motions']['pilot']) == sorted(GM.MOTIONS['hero']) and blob['live'] == ['assets/148ai-live-0.mp4', 'assets/148ai-live-1.mp4']
    assert "media-src 'self'" in page and "media-src 'none'" not in page
    assert len(fake.calls) == 9
    note = json.dumps(gw.calls[0], default=str)
    assert 'what MOVES' in note and 'g.poseRole' in note


def test_every_picture_sent_to_google_is_named_by_its_real_type(monkeypatch):
    """The real provider refuses a picture whose bytes are not of the type it is sent under: a stage kept as WebP and only called PNG lost every moving background (#905)."""
    import base64
    from omni_prod.providers.google_video import GoogleVideoProvider
    clips, sent = FakeVideo(), []

    def spy(studio, **kw):
        sent.extend((kw['role'], kw[k]) for k in ('first_frame', 'last_frame') if kw.get(k))
        return clips(studio, **kw)
    s, gw, files, _ = build(monkeypatch, fake=spy)
    assert {s.art.files[p][1] for p in s.art.stages} == {'image/webp'}                 # the case itself: the stages of this build are kept as WebP
    assert sum(role.startswith('stage') for role, _p in sent) == 4, [role for role, _p in sent]          # two loops, first and last frame
    for role, (data, mime) in sent:
        assert GoogleVideoProvider._picture({'mime': mime, 'data': base64.b64encode(data).decode()}, role)[1] == mime == 'image/png'          # Google's video is only known to take PNG and JPEG


def test_a_page_without_a_live_background_keeps_the_media_wall_shut(monkeypatch):
    s, gw, files, fake = build(monkeypatch, bg=None)
    assert "media-src 'none'" in files['index.html'] and 'assets/148ai-live-0.mp4' not in files and 'assets/148ai-motion-pilot-walk.webp' in files


def test_the_page_is_rebuilt_from_the_repository_for_an_edit_with_the_same_art(monkeypatch):
    from omni_prod.game_free import assemble
    s, gw, files, _ = build(monkeypatch)
    paths = B.art_paths(files)
    assert sorted(paths['motions']['pilot']) == sorted(GM.MOTIONS['hero']) and paths['live'] == ['assets/148ai-live-0.mp4', 'assets/148ai-live-1.mp4']
    notes = json.loads(files['.omni/design.json'])
    rebuilt = assemble.build_page(files['game.js'], title=notes['title'], lang=notes['lang'], art=paths)
    blob = lambda html: json.loads(html.split('window.__art = ')[1].split(';</script>')[0])                       # noqa: E731
    assert blob(rebuilt) == blob(files['index.html']) and assemble.core(rebuilt) == assemble.core(files['index.html'])
    assert "media-src 'self'" in rebuilt


def test_a_repair_round_and_an_edit_do_not_buy_a_motion_or_a_loop_again(monkeypatch):
    s, gw, files, fake = build(monkeypatch)
    n = len(fake.calls)
    B._ensure_videos(s)                                                                  # a repair round: every motion and loop of this build is decided
    B._ensure_videos(s)
    assert len(fake.calls) == n
    s.sprites = []                                                                       # an edit names no sprite
    B._ensure_videos(s)
    assert len(fake.calls) == n


def test_with_no_art_plan_nothing_is_asked(monkeypatch):
    s = B.FreeState(build_id='b9', art_plan=None)
    B._ensure_videos(s)                                                                  # no plan: no art, no video, no error


def test_a_refused_motion_does_not_stop_the_build_and_nothing_replaces_it(monkeypatch):
    s, gw, files, fake = build(monkeypatch, fake=FakeVideo(bad={'walk': 'still'}))
    art = json.loads(files['.omni/art.json'])
    assert [m['motion'] for m in art['motions_failed']] == ['walk'] and 'same picture' in art['motions_failed'][0]['reason']
    assert 'assets/148ai-motion-pilot-walk.webp' not in files and 'assets/148ai-sprite-pilot.png' in files
    blob = json.loads(files['index.html'].split('window.__art = ')[1].split(';</script>')[0])
    assert 'walk' not in blob['motions']['pilot']


def test_a_stage_with_nothing_that_moves_asks_no_loop(monkeypatch):
    s, gw, files, fake = build(monkeypatch, bg=(None, 'smoke rises'))
    assert 'assets/148ai-live-0.mp4' not in files and 'assets/148ai-live-1.mp4' in files
    blob = json.loads(files['index.html'].split('window.__art = ')[1].split(';</script>')[0])
    assert blob['live'] == [None, 'assets/148ai-live-1.mp4']


def test_the_genre_of_a_sport_request_reaches_the_strike_prompts(monkeypatch):
    s, gw, files, fake = build(monkeypatch, request='a football game with a striker')
    assert any('kicks the ball' in c['prompt'] for c in fake.calls)


def test_a_page_with_a_motion_or_a_live_path_that_is_not_ours_is_refused():
    from omni_prod.game_free import assemble
    good = {'path': 'assets/148ai-motion-pilot-walk.webp', 'frames': 8, 'fw': 10, 'fh': 10, 'fps': 10, 'loop': True, 'src_h': 100}
    for art in ({'motions': {'pilot': {'walk': {**good, 'path': 'https://evil.example/x.png'}}}}, {'motions': {'pilot': {'hit': good}}}, {'motions': {'pilot': {'walk': {**good, 'frames': 0}}}},
                {'live': ['https://evil.example/a.mp4']}, {'live': ['assets/148ai-live-0.png']}):
        with pytest.raises(ValueError):
            assemble.build_page(GAME, title='t', lang='en', art=art)


def test_the_generate_and_repair_rounds_hand_the_video_step_the_builds_progress(monkeypatch):
    """Review of #905, N3: the video step outlives the 900 s progress window of the owner's build, so both rounds give it the gateway's progress call."""
    events, fake = [], FakeVideo()
    monkeypatch.setattr(GM, 'make_clip', fake)
    sprites, videos = B._ensure_sprites, GM.draw_videos
    monkeypatch.setattr(B, '_ensure_sprites', lambda state: (sprites(state), events.append('sprites')))
    monkeypatch.setattr(GM, 'draw_videos', lambda *a, **k: (events.append('video'), videos(*a, **k)))
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(Transport()), lambda x: x, video='studio'))
    s.request = 'a space courier game'
    gw = Gateway([answer(), answer(sprites_=SPRITES + [{'role': 'bat', 'kind': 'enemy', 'look': 'a purple bat'}])])          # the repair names a new enemy: it has motions to ask
    ask = gw.complete_json
    gw.complete_json = lambda **kw: (events.append('model'), ask(**kw))[1]
    gw.on_progress = lambda: events.append('tick')
    B.FreeGenerator(gw, s).generate(None)
    assert events[:5] == ['tick', 'model', 'sprites', 'tick', 'video'] and 'tick' in events[5:], events
    asked = len(fake.calls)
    events.clear()
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'A', 'message': 'input_ignored'}])
    assert len(fake.calls) > asked and events[:3] == ['model', 'sprites', 'video'] and 'tick' in events[3:], events
