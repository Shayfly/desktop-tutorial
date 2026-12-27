"""The motions of a person by the kind of game (game_motion_catalog; the owner 2026-12-27). The video provider is Venice's real adapter over a fake transport."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from omni_prod import game_motion as GM
from omni_prod import game_motion_catalog as CAT
from omni_prod import game_moves as MV
from omni_prod import game_video as GV
from omni_prod.memory_adapters import MemoryArtifactStore
from tests.test_venice_video import ENV, Durable, Venice, crowd, step


@pytest.mark.parametrize('request_text, key', [
    ('a football game with a goalkeeper', 'football'), ('משחק כדורסל', 'basketball'), ('a tennis match', 'tennis'), ('כדורעף חופים', 'volleyball'), ('a boxing game', 'boxing'),
    ('a beat em up in the city', 'beatemup'), ('an endless runner in a jungle', 'runner'), ('a platformer with coins', 'platformer'), ('a stealth game', 'stealth'), ('zombies in a town', 'horror'),
    ('a space shooter', 'shooter'), ('a tower defense game', 'strategy'), ('an adventure in a castle', 'rpg'), ('a car race in the desert', 'racing'), ('a dance game', 'dance'),
    ('a game about a baker', 'action'), ('embrace the grace', 'action')])
def test_the_request_names_the_kind_of_game(request_text, key):
    assert CAT.set_of(request_text) == key


@pytest.mark.parametrize('request_text, key', [
    ('משחק שמתאים לילדים עם דמות מתאימה', 'action'), ('משחק על התאמה בין צבעים', 'action'), ('משחק אימה ביער', 'horror'), ('משחק עם האימה של הלילה', 'horror'), ('זומבים בעיר', 'horror'),
    ('a game with no zombies', 'action'), ('a shop game without any zombies', 'action'), ("don't make a racing game, make a platformer", 'platformer'), ('not a platformer, a football game', 'football'),
    ('I don’t want a dance game', 'action'), ('משחק בלי זומבים', 'action'), ('אני לא רוצה משחק מרוצים אלא משחק ריקוד', 'dance'), ('אל תעשה משחק פלטפורמה', 'action'),
    ('אני מרוצה מהמשחק', 'action'), ('משחק מרוצים במדבר', 'racing'), ('שחקן כדורגלן מפורסם', 'football'), ('no rules, zombies everywhere', 'horror')])
def test_a_word_inside_another_word_or_a_denied_kind_is_not_the_games(request_text, key):
    assert CAT.set_of(request_text) == key


def test_every_move_the_catalogue_offers_is_one_the_kit_takes_and_none_of_them_needs_new_engine_work():
    for key, row in CAT.GENRES.items():
        assert set(row['states']) <= set(CAT.ALL) and {'idle', 'walk'} <= set(row['states']) and (row['moves'] or key == 'action'), key
        for name, what in row['moves'].items():
            assert MV.MOVE_NAME.fullmatch(name) and name not in MV.RESERVED and MV.WHAT_MIN <= len(what) <= MV.WHAT_MAX, (key, name)
            assert CAT.needs_engine(name) is None, (key, name)
        for name, why in row['engine'].items():
            assert why in (CAT.LOOP, CAT.HOLD, CAT.PAIR, CAT.PLACE), (key, name)


def test_a_move_the_kit_cannot_play_is_not_bought_and_is_said():
    got = MV.parse_characters([{'role': 'p', 'human': True, 'moves': [{'name': 'dribble', 'what': 'bounces the ball while running'}, {'name': 'longpass', 'what': CAT.GENRES['football']['moves']['longpass']}]}], capped=True)['p']
    assert [m['name'] for m in got['moves']] == ['longpass'] and 'not made: it goes round' in got['refused'][0]


def test_a_game_of_a_kind_buys_only_that_kinds_motions():
    report = {'characters': MV.parse_characters([{'role': 'hero', 'human': True, 'moves': [{'name': 'shoot', 'what': CAT.GENRES['shooter']['moves']['shoot']}]}])}
    report['video'] = {'motion_set': 'action'}
    all_of = set(MV.wanted(report, 'hero', 'hero', 'action'))
    for key, row in CAT.GENRES.items():
        report['video'] = {'motion_set': key}
        got = set(MV.wanted(report, 'hero', 'hero', 'action'))
        assert got == (all_of & set(row['states'])) | {'move-shoot'}, key
    report['video'] = {'motion_set': 'shooter'}
    assert not {'strike-a', 'strike-b', 'special'} & set(MV.wanted(report, 'hero', 'hero', 'action'))


def test_the_venice_step_of_a_platformer_buys_no_kick_for_its_hero(monkeypatch):
    v, art, asked = Venice(), crowd(), []
    art.report['characters'] = MV.parse_characters([{'role': 'hero', 'human': True}])
    monkeypatch.setattr(GM, 'make_clip', lambda studio, *, role, **kw: (asked.append(role), GV.make_clip(studio, role=role, **kw))[1])
    journal = GV.budget_journal(Durable(), build_id='p1', env=ENV, picture_cap=40)
    studio = GV.open_studio('p1', env=ENV, journal=journal, artifact_store=MemoryArtifactStore(), urlopen=v.urlopen, sleep=lambda s: None)
    step(v, art, monkeypatch, studio=studio, parallel=1, motion_set='platformer')
    heros = {a.removeprefix('hero-') for a in asked if a.startswith('hero-')}
    assert art.report['video']['motion_set'] == 'platformer' and 'walk' in heros and heros <= set(CAT.GENRES['platformer']['states']) and 'strike-b' not in heros
    assert art.report['video']['trial']['motions'] == ['walk', 'run', 'strike-a', 'idle']


def test_the_model_that_writes_the_game_is_told_the_moves_of_its_kind():
    told = GM.model_note(CAT.set_of('a basketball game'))['characters']
    assert 'This is a basketball game' in told and '"dunk"' in told and 'alleyoop' not in told
    assert 'This is a' not in GM.model_note(None)['characters']



@pytest.mark.parametrize('motion_set, trial, kept', [('action', False, None), ('action', True, 'action'), ('platformer', False, None), ('platformer', True, 'platformer')])
def test_the_catalogue_and_the_wider_set_apply_only_where_the_money_of_the_build_is_capped(motion_set, trial, kept, monkeypatch):
    art, v = crowd(), Venice()
    journal = GV.budget_journal(Durable(), build_id='w1', env=ENV, picture_cap=40)
    studio = GV.open_studio('w1', env=ENV, journal=journal, artifact_store=MemoryArtifactStore(), urlopen=v.urlopen, sleep=lambda s: None) if trial else SimpleNamespace()
    monkeypatch.setattr(GM, 'make_clip', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('not asked here')))
    step(v, art, monkeypatch, studio=studio, parallel=1, motion_set=motion_set)
    assert art.report['video'].get('motion_set') == kept
