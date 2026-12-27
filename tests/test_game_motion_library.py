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


def build(store, build_id, *, env=ENV, picture=None, look='a fighter'):
    """One build of its own journal over the shared object store."""
    v, art = Venice(), Art()
    if picture is not None:
        art.files['h.png'] = (picture, 'image/png')
    journal = GV.budget_journal(Durable(), build_id=build_id, env=env, picture_cap=40)
    studio = GV.open_studio(build_id, env=env, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None)
    GM.draw_videos(studio, art, looks={'hero': look}, shows_person=False, chars_limit=50_000_000)
    return v, art


def test_the_next_build_of_the_same_picture_buys_nothing_and_says_so():
    store = MemoryArtifactStore()
    v, art = build(store, 'b1')
    assert len(v.queued()) == 5 and 'library_hits' not in art.report['video']
    v, art = build(store, 'b2')
    assert not v.seen          # not even a quote
    rep = art.report['video']
    assert rep['quoted_usd'] == '0' and Decimal(rep['build_spent_usd']) == 0 and set(art.motions['hero']) == {'walk', 'run', 'strike-a', 'strike-b', 'idle'}
    hits = rep['library_hits']
    assert len(hits) == 5 and {h['matched_by'] for h in hits} == {'picture'} and {h['provider'] for h in hits} == {'venice_video'} and hits[0]['paid_usd'] == '0.15'
    mine = [k for k in store.objects if 'motion-library' in k]
    assert mine and all(k.startswith(f'tenants/{OWNER_ACCOUNT_ID}/motion-library/') for k in mine)
    assert any(k.endswith('.png') and store.objects[k] == sprite() for k in mine) and any(k.endswith('.mp4') and store.objects[k] == OK for k in mine)


def other_picture():
    return sprite() + b'\x00'          # the same figure, other bytes


def test_another_picture_is_bought_unless_the_name_switch_is_on():
    store = MemoryArtifactStore()
    build(store, 'b1')
    v, art = build(store, 'b2', picture=other_picture())
    assert len(v.queued()) == 5 and 'library_hits' not in art.report['video']
    by_name = {**ENV, MATCH_ENV: 'name'}
    v, art = build(store, 'b3', env=by_name, picture=sprite() + b'\x00\x00')
    assert not v.seen and {h['matched_by'] for h in art.report['video']['library_hits']} == {'name'}
    v, _ = build(store, 'b4', env=by_name, picture=sprite() + b'\x00\x00', look='another fighter')
    assert len(v.queued()) == 5
    with pytest.raises(ValueError, match=MATCH_ENV):
        build(store, 'b5', env={**ENV, MATCH_ENV: 'yes'})


def test_a_clip_that_was_refused_is_not_kept(cut):
    store = MemoryArtifactStore()
    cut.add('run')
    build(store, 'b1')
    cut.clear()
    v, art = build(store, 'b2')
    assert len(v.queued()) == 1 and len(art.report['video']['library_hits']) == 4


def test_a_library_that_cannot_be_read_buys_nothing():
    class Broken(MemoryArtifactStore):
        def get_bytes(self, key):
            if 'motion-library' in key:
                raise OSError('storage is down')
            return super().get_bytes(key)
    v, art = build(Broken(), 'b1')
    assert not v.queued() and len(art.report['motions_failed']) == 5
    assert all('nothing was bought' in x['reason'] for x in art.report['motions_failed'])


def test_the_size_is_part_of_the_match_and_the_provider_is_not():
    library = Library(MemoryArtifactStore())
    library.keep(b'pic', 'hero', 'x', 'walk', '360p', OK, {'provider': 'google_video', 'paid_usd': str(Decimal('0.12'))})
    assert library.find(b'pic', 'hero', 'x', 'walk', '360p')[1] == OK
    assert library.find(b'pic', 'hero', 'x', 'walk', '480p') is None and library.find(b'pic', 'hero', 'x', 'run', '360p') is None
