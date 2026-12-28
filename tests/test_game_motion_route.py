"""With OMNI_MEDIA_PROVIDER_VIDEO unset or google_video, the motion catalogue of 2026-12-27 changes nothing: the words the model is told, the moves accepted from its answer and the clips asked
are the ones of base aae77413 (#1027). The literals below were printed by `observe()` run on that base. The capped route (venice_video) is the control: there they differ."""
from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod.game_free import builder as B
from tests.test_game_motion import art_of

REQUEST = 'a platformer game with a knight'
ANSWER = {'sprites': [{'role': 'hero', 'kind': 'hero', 'look': 'a knight', 'human': True, 'moves': [{'name': 'dribble', 'what': 'bounces a ball while running'}]},
                      {'role': 'enemy', 'kind': 'enemy', 'look': 'a guard', 'human': True}]}


def observe(monkeypatch, video, answer=ANSWER) -> dict:
    """The real builder: what the model is told, what is accepted from its answer, and which clips the video step asks for."""
    asked: list = []

    def refuse(studio, *, role, **kw):
        asked.append(role)
        raise GM.ProviderError('not asked here')

    monkeypatch.setattr(GM, 'make_clip', refuse)
    monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
    monkeypatch.setattr(GM, '_ffmpeg', lambda: 'ffmpeg')
    state = B.FreeState(build_id='r1', art_plan=GA.ArtPlan(None, lambda text: text, video=video), owner=True)
    state.request = REQUEST
    told = B._sprite_note(state)['video']
    B._take_sprites(state, answer)
    accepted = {role: [m['name'] for m in rec['moves']] for role, rec in state.characters.items()}
    state.art, state.sprites = art_of(('hero', 'hero'), ('enemy', 'enemy'), stages=0), []
    B._ensure_videos(state)
    return {'told': hashlib.sha256(json.dumps(told, sort_keys=True).encode()).hexdigest(), 'accepted': accepted, 'asked': sorted(asked)}


BASE = {'told': 'e7c7f4314104fc940ff08cf6bd55ca108fa8063e83116451b0592370bbb8b75d',
        'accepted': {'hero': ['dribble'], 'enemy': []},
        'asked': 'enemy-crouch enemy-fall enemy-get-up enemy-hit enemy-idle enemy-jump enemy-run enemy-strike-a enemy-strike-b enemy-walk hero-crouch hero-fall hero-get-up hero-hit hero-idle hero-jump hero-move-dribble hero-run hero-strike-a hero-strike-b hero-walk hero-win'.split()}


@pytest.mark.parametrize('route', [None, 'google_video'])
def test_outside_the_capped_route_the_words_the_moves_and_the_clips_are_those_of_the_base(route, monkeypatch):
    video = SimpleNamespace() if route is None else SimpleNamespace(provider=SimpleNamespace(name=route))
    assert observe(monkeypatch, video) == BASE


def test_on_the_capped_route_the_catalogue_the_wider_set_and_the_refusal_do_apply(monkeypatch):
    """The control: the same request and answer with Venice's trial provider."""
    from omni_prod import game_video as GV
    from omni_prod.memory_adapters import MemoryArtifactStore
    from tests.test_venice_video import ENV, Durable, Venice
    journal = GV.budget_journal(Durable(), build_id='r2', env=ENV, picture_cap=40)
    studio = GV.open_studio('r2', env=ENV, journal=journal, artifact_store=MemoryArtifactStore(), urlopen=Venice().urlopen, sleep=lambda s: None)
    asks = {**ANSWER, 'sprites': [ANSWER['sprites'][0], {**ANSWER['sprites'][1], 'asked': [{'motion': 'win', 'quote': 'a platformer game'}]}]}          # the capped route buys only what is asked or played (game_motion_plan)
    got = observe(monkeypatch, studio, asks)
    assert got['told'] != BASE['told'] and got['accepted'] == {'hero': [], 'enemy': []}          # dribble is refused
    assert 'hero-strike-b' not in got['asked'] and 'enemy-win' in got['asked']
