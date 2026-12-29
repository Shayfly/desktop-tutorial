"""The library of paid motion clips (the owner 2026-12-27): a clip bought by one build is taken, not bought, by the next.
The real video step, journal, provider and client; the HTTP exchange is faked. Only the cutting of the clip is replaced (the
fixture is no figure on green)."""
from decimal import Decimal

import pytest

from omni_prod import game_motion as GM
from omni_prod import game_video as GV
from omni_prod.game_motion_library import Library, MATCH_ENV
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.providers import venice_video as VV
from tests.test_game_free_art import Durable
from tests.test_venice_video import ENV, OK, Art, Venice, sprite


@pytest.fixture(autouse=True)
def cut(monkeypatch):
    refused = set()

    def make_motion(mp4, *, role, motion, loop, in_place, **kw):
        if motion in refused:
            raise GM.VideoError('no figure')
        return GM.Motion(strip=b'RIFF-strip', frames=4, fw=10, fh=10, fps=8, loop=loop, src_h=10, ax=0.5, ref_h=10, report={'role': role, 'motion': motion})
    monkeypatch.setattr(GM, 'make_motion', make_motion)
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
    monkeypatch.setattr(GM, '_ffmpeg', lambda: 'ffmpeg')
    return refused


@pytest.fixture(autouse=True)
def scarce(monkeypatch):
    """A scarce budget for the tests of the ORDER the money buys in (the cap of 2026-12-27: 3 USD, 20 clips). The cap of today is held at its edge in
    test_venice_video.test_ten_dollars_of_video_is_the_edge_of_a_build."""
    monkeypatch.setattr(VV.VeniceVideoProvider, 'trial_limits', (20, Decimal('3.00')))


def build(store, build_id, *, env=ENV, picture=None, look='a fighter'):
    """One build of its own journal over the shared object store."""
    v, art = Venice(), Art()
    art.sprites = {'hero': 'h.png'}          # one character: what is checked here is what is taken and what is bought
    if picture is not None:
        art.files['h.png'] = (picture, 'image/png')
    journal = GV.budget_journal(Durable(), build_id=build_id, env=env, picture_cap=40)
    studio = GV.open_studio(build_id, env=env, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
    GM.draw_videos(studio, art, looks={'hero': look}, shows_person=False, chars_limit=50_000_000)
    return v, art


def test_the_next_build_of_the_same_picture_buys_nothing_and_says_so():
    store = MemoryArtifactStore()
    v, art = build(store, 'b1')
    assert len(v.queued()) == 8 and 'library_hits' not in art.report['video']
    v, art = build(store, 'b2')
    assert not v.seen          # not even a quote
    rep = art.report['video']
    assert rep['quoted_usd'] == '0' and Decimal(rep['build_spent_usd']) == 0 and set(art.motions['hero']) == {'walk', 'run', 'strike-a', 'strike-b', 'idle', 'hit', 'jump', 'win'}
    hits = rep['library_hits']
    assert len(hits) == 8 and {h['matched_by'] for h in hits} == {'picture'} and {h['provider'] for h in hits} == {'venice_video'} and hits[0]['paid_usd'] == '0.15'
    mine = [k for k in store.objects if 'motion-library' in k]
    assert mine and all(k.startswith(f'tenants/{OWNER_ACCOUNT_ID}/motion-library/') for k in mine)
    assert any(k.endswith('.png') and store.objects[k] == sprite() for k in mine) and any(k.endswith('.mp4') and store.objects[k] == OK for k in mine)


def other_picture():
    return sprite() + b'\x00'          # the same figure, other bytes


def test_another_picture_is_bought_unless_the_name_switch_is_on():
    store = MemoryArtifactStore()
    build(store, 'b1')
    v, art = build(store, 'b2', picture=other_picture())
    assert len(v.queued()) == 8 and 'library_hits' not in art.report['video']
    by_name = {**ENV, MATCH_ENV: 'name'}
    v, art = build(store, 'b3', env=by_name, picture=sprite() + b'\x00\x00')
    assert not v.seen and {h['matched_by'] for h in art.report['video']['library_hits']} == {'name'}
    v, _ = build(store, 'b4', env=by_name, picture=sprite() + b'\x00\x00', look='another fighter')
    assert len(v.queued()) == 8
    with pytest.raises(ValueError, match=MATCH_ENV):
        build(store, 'b5', env={**ENV, MATCH_ENV: 'yes'})


def test_a_picture_the_facing_check_turned_round_still_takes_the_clips_bought_for_it():
    """The owner 2026-12-28: a saved guard faces left. Turning his picture changes its bytes; the clips kept for the picture as it was are taken and turned, never bought again."""
    store = MemoryArtifactStore()
    build(store, 'b1')
    v, art = Venice(), Art()
    art.sprites = {'hero': 'h.png'}
    art.files['h.png'], art.unmirrored = (other_picture(), 'image/png'), {'hero': sprite()}
    journal = GV.budget_journal(Durable(), build_id='b2', env=ENV, picture_cap=40)
    GM.draw_videos(GV.open_studio('b2', env=ENV, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID), art,
                   looks={'hero': 'a fighter'}, shows_person=False, chars_limit=50_000_000)
    assert not v.seen and len(art.report['video']['library_hits']) == 8


def test_a_clip_that_was_refused_is_not_kept(cut):
    store = MemoryArtifactStore()
    cut.add('run')
    build(store, 'b1')
    cut.clear()
    v, art = build(store, 'b2')
    assert len(v.queued()) == 1 and len(art.report['video']['library_hits']) == 7


def test_a_library_that_cannot_be_read_buys_nothing():
    class Broken(MemoryArtifactStore):
        def get_bytes(self, key):
            if 'motion-library' in key:
                raise OSError('storage is down')
            return super().get_bytes(key)
    v, art = build(Broken(), 'b1')
    assert not v.queued() and len(art.report['motions_failed']) == 8
    assert all('nothing was bought' in x['reason'] for x in art.report['motions_failed'])


def test_the_size_is_part_of_the_match_and_the_provider_is_not():
    library = Library(MemoryArtifactStore(), account_id=OWNER_ACCOUNT_ID)
    library.keep(b'pic', 'hero', 'x', 'walk', '360p', 'walks', OK, {'provider': 'google_video', 'paid_usd': str(Decimal('0.12'))})
    assert library.find(b'pic', 'hero', 'x', 'walk', '360p', 'walks')[1] == OK
    assert library.find(b'pic', 'hero', 'x', 'walk', '480p', 'walks') is None and library.find(b'pic', 'hero', 'x', 'run', '360p', 'walks') is None
    assert library.find(b'pic', 'hero', 'x', 'walk', '360p', 'crawls') is None


def test_a_move_asked_with_other_words_is_bought_not_taken():
    store = MemoryArtifactStore()

    def move(build_id, what):
        v, art = Venice(), Art()
        art.sprites, art.report['characters'] = {'hero': 'h.png'}, {'hero': {'human': True, 'moves': [{'name': 'move-x', 'what': what}]}}
        art.report['characters']['hero']['moves'][0]['name'] = 'x'
        studio = GV.open_studio(build_id, env=google, journal=GV.budget_journal(Durable(), build_id=build_id, env=google, picture_cap=40), artifact_store=store,
                                urlopen=v.urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
        monkey_asked.clear()
        GM.draw_videos(studio, art, looks={'hero': 'a fighter'}, shows_person=False, chars_limit=50_000_000)
        return set(monkey_asked)
    google = {**ENV, 'GEMINI_API_KEY': 'k', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'}
    from omni_prod.providers.google_video import probe_mp4
    facts = probe_mp4(OK)
    monkey_asked: list = []

    def make_clip(studio, *, role, **kw):
        monkey_asked.append(role)
        return GV.Clip(role=role, data=OK, seconds=facts['seconds'], width=facts['width'], height=facts['height'], audio=facts['audio'], quoted_usd=Decimal('0.1'),
                       price_verified=False, price_source='', request_id=role, sha256='', reused=False, problems=())
    real, GM.make_clip = GM.make_clip, make_clip
    try:
        assert 'hero-move-x' in move('b1', 'spins on one foot with arms out')
        assert move('b2', 'spins on one foot with arms out') == set()
        assert move('b3', 'throws a fishing line far ahead') == {'hero-move-x'}
    finally:
        GM.make_clip = real


def test_a_clip_paid_at_another_provider_is_not_polled_here():
    google = {**ENV, 'GEMINI_API_KEY': 'k', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'}
    for kept in (True, False):
        store, inner = MemoryArtifactStore(), Durable()
        if kept:
            build(store, 'b0')
        for role in ('hero-walk', 'hero-idle'):          # this build paid Venice for two roles and was cut off
            journal = GV.budget_journal(inner, build_id='b1', env=ENV, picture_cap=40)
            journal.begin_priced(f'b1:game-video:{role}', provider='venice_video', usd='0.15')
            journal.record_task(f'b1:game-video:{role}', 'q-' + role)
        v, art = Venice(), Art()
        art.sprites = {'hero': 'h.png'}
        journal = GV.budget_journal(inner, build_id='b1', env=google, picture_cap=40)
        studio = GV.open_studio('b1', env={**google, 'OMNI_ZERO_COST_MODE': '1'}, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
        GM.draw_videos(studio, art, looks={'hero': 'a fighter'}, shows_person=False, chars_limit=50_000_000)
        assert not [s for s in v.seen if 'interactions' in s[1]]
        failed = {x['motion']: x['reason'] for x in art.report['motions_failed']}
        if kept:
            assert {'walk', 'idle'} <= set(art.motions['hero'])
        else:
            assert 'paid at venice_video' in failed['walk'] and ('hero', 'walk') not in art.video_done


def test_each_build_adds_the_motions_that_are_still_missing():
    """The owner 2026-12-27: the saved clips accumulate. The first build buys 20 of 28 motions (3 USD); the next takes them and buys the 8 that are left."""
    from tests.test_venice_video import crowd
    store = MemoryArtifactStore()
    bought = []
    for build_id in ('b1', 'b2'):
        v, art = Venice(), crowd()
        journal = GV.budget_journal(Durable(), build_id=build_id, env=ENV, picture_cap=40)
        studio = GV.open_studio(build_id, env=ENV, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
        GM.draw_videos(studio, art, looks={'hero': 'a fighter'}, shows_person=False, chars_limit=50_000_000, parallel=1)
        bought.append(len(v.queued()))
    assert bought == [20, 8] and len(art.report['video']['library_hits']) == 20 and 'not_asked' not in art.report['video']
    assert sum(len(m) for m in art.motions.values()) == 28
