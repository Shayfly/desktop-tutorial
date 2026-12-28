"""Every state a moving character shows comes from a Google video (the owner 2026-12-23, "everything in video"): the rival, the boss and a non-player character have a video for standing
still too, what a game could not do without is still bought first, and every clip is asked to keep what is held in the same hand and four legs on four legs. No Google call: the clips are
doubles below, and so is the cutting of them (tests/test_game_motion.py tests the cutter): this file is about WHAT is bought and in which order. Mutations: tests/negative_controls/game_video_states.json."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from omni_prod import game_motion as GM
from tests.test_game_motion import FULL, LOOKS, art_of

CAST = FULL + (('vendor', 'npc'),)
BEFORE = {'pilot-idle', 'pilot-walk', 'pilot-strike-a', 'pilot-strike-b', 'pilot-jump', 'pilot-hit', 'pilot-win', 'bat-walk', 'bat-attack', 'bat-hit',
          'dragon-walk', 'dragon-attack', 'dragon-special', 'dragon-hit', 'dragon-fall', 'stage-0-loop', 'stage-1-loop'}
NEW = ['bat-idle', 'dragon-idle', 'vendor-walk', 'vendor-idle']


class Fake:
    """make_clip's shape: notes what is asked and hands back a clip."""

    def __init__(self):
        self.calls = []

    def __call__(self, studio, *, role, description, **kw):
        self.calls.append({'role': role, 'prompt': description})
        return SimpleNamespace(data=b'mp4', quoted_usd=Decimal('0.26'), request_id=role, problems=(), width=1280, height=720, seconds=3.0)


def cut(mp4, *, role, motion, loop=True, in_place=True, base=None):
    return GM.Motion(strip=b'strip', frames=8, fw=1, fh=1, fps=8, loop=loop, src_h=1, report={'role': role, 'motion': motion})


@pytest.fixture(autouse=True)
def no_cutting(monkeypatch):
    monkeypatch.setattr(GM, 'make_motion', cut)
    monkeypatch.setattr(GM, 'make_live_background', lambda mp4, *, stage: GM.LiveBackground(mp4=b'mp4', poster=b'png', seconds=8.0, loop_diff=0.0, report={'stage': stage}))
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')


def use(monkeypatch, fake):
    monkeypatch.setattr(GM, 'make_clip', fake)
    return fake


def draw(monkeypatch, *roles, **kw):
    art, fake = art_of(*roles, stages=2), use(monkeypatch, Fake())
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'], parallel=1, **kw)
    return art, fake


def test_the_rival_the_boss_and_a_non_player_character_have_a_video_of_standing_still(monkeypatch):
    art, fake = draw(monkeypatch, *CAST)
    assert sorted(art.motions['bat']) == ['attack', 'hit', 'idle', 'walk']
    assert sorted(art.motions['dragon']) == ['attack', 'fall', 'hit', 'idle', 'special', 'walk']
    assert sorted(art.motions['vendor']) == ['idle', 'walk']
    assert art.motions['bat']['idle']['loop'] is True and art.motions['vendor']['idle']['loop'] is True
    assert art.report['motions_failed'] == []


def test_the_clips_a_game_cannot_do_without_are_all_bought_before_the_new_ones(monkeypatch):
    art, fake = draw(monkeypatch, *CAST)
    asked = [c['role'] for c in fake.calls]
    assert set(asked[:len(BEFORE)]) == BEFORE and asked[len(BEFORE):] == NEW and len(asked) == len(set(asked))


def test_when_the_room_ends_it_is_the_new_clips_that_are_left_out(monkeypatch):
    need = GM.worst_case_chars(15, 2)
    art, fake = art_of(*CAST, stages=2), use(monkeypatch, Fake())
    limit = 100_000_000 - GM.room_chars(art, 100_000_000) + GM.REPAIR_PICTURES * -(-GM.MAX_SPRITE_CHARS_BYTES * 4 // 3) + need
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'], parallel=1, chars_limit=limit)
    assert {c['role'] for c in fake.calls} == BEFORE
    assert [f'{x["role"]}-{x["motion"]}' for x in art.report['video']['not_asked']] == NEW


def test_a_build_that_has_its_older_clips_buys_only_the_new_ones(monkeypatch):
    art, fake = draw(monkeypatch, *CAST)
    for role, motion in (('bat', 'idle'), ('dragon', 'idle'), ('vendor', 'walk'), ('vendor', 'idle')):
        art.video_done.discard((role, motion))
    n = len(fake.calls)
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'], parallel=1)
    assert [c['role'] for c in fake.calls[n:]] == NEW
    GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves', 'smoke rises'], parallel=1)
    assert len(fake.calls) == n + len(NEW)


def test_every_character_clip_is_asked_to_keep_the_hand_and_the_four_legs(monkeypatch):
    art, fake = draw(monkeypatch, *CAST)
    for c in fake.calls:
        if c['role'].startswith('stage'):
            continue
        assert 'Whatever the character holds stays in the same hand in every frame' in c['prompt'], c['role']
        assert 'A four-legged creature stays on all four legs and walks on four legs' in c['prompt'], c['role']


def test_the_model_is_told_the_standing_state_of_the_rival_the_boss_and_the_non_player_character():
    use_note = GM.model_note()['use']
    assert 'enemy "idle" | "walk" | "attack" | "hit"' in use_note
    assert 'boss "idle" | "walk" | "attack" | "special" | "hit" | "fall"' in use_note
    assert 'npc "idle" | "walk"' in use_note


def test_in_a_fighting_game_a_non_player_character_moves_too_and_is_bought_after_the_fighters_and_the_arenas(monkeypatch):
    art, fake = art_of(('fighter-1', 'hero'), ('fighter-2', 'hero'), ('referee', 'npc'), stages=1), use(monkeypatch, Fake())
    GM.draw_videos('studio', art, looks={}, genre='fight', backgrounds=['a flag waves'], parallel=1)
    asked = [c['role'] for c in fake.calls]
    assert asked[-2:] == ['referee-walk', 'referee-idle'] and 'stage-0-loop' in asked[:-2] and len(asked) == 2 * 7 + 1 + 2
    assert sorted(art.motions['referee']) == ['idle', 'walk'] and len(art.motions['fighter-1']) == 7
