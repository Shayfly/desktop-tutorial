"""Every way a game ended with fewer videos than it should have, apart from the person motions (tests/test_game_moves.py) and the rate limit (tests/test_game_video_outcome.py): a character that is not a
person stands and walks in video, a clip that was not made is never silent, and nothing that costs nothing to ask again is closed. No provider, no money. Mutations: tests/negative_controls/game_video_missing.json."""
from __future__ import annotations

from types import SimpleNamespace

from omni_prod import game_lines as L
from omni_prod import game_motion as GM
from omni_prod import game_moves as MV
from omni_prod.game_free import builder as B
from tests.test_game_moves import _quick
from tests.test_game_motion import FakeVideo, art_of, use


def draw(monkeypatch, art, fake=None, **kw):
    fake = fake or FakeVideo()
    monkeypatch.setattr(GM, 'make_motion', _quick)
    use(monkeypatch, fake)
    GM.draw_videos(SimpleNamespace(), art, looks={}, **{'parallel': 1, 'chars_limit': 20_000_000, **kw})
    return fake


def test_a_rival_a_boss_and_a_non_player_character_stand_in_video_bought_after_every_other_clip(monkeypatch):
    art = art_of(('pilot', 'hero'), ('bat', 'enemy'), ('dragon', 'boss'), ('guide', 'npc'), stages=1)
    fake = draw(monkeypatch, art, backgrounds=['a flag waves'])
    assert set(art.motions['bat']) == {'idle', 'walk', 'attack', 'hit'} and 'idle' in art.motions['dragon'] and set(art.motions['guide']) == {'idle', 'walk'}
    order = [c['role'] for c in fake.calls]
    assert order[-4:] == ['bat-idle', 'dragon-idle', 'guide-walk', 'guide-idle'] and order[-5] == 'stage-0-loop'
    assert 'stays in the same hand' in fake.calls[0]['prompt'] and 'four legs' in fake.calls[0]['prompt']


def test_a_fighting_game_buys_its_non_player_character_after_the_fighters_and_the_arenas(monkeypatch):
    art = art_of(('fighter-1', 'hero'), ('fighter-2', 'enemy'), ('referee', 'npc'), stages=1)
    fake = draw(monkeypatch, art, genre='fight', backgrounds=['a flag waves'])
    order = [c['role'] for c in fake.calls]
    assert order[:2] == ['fighter-1-idle', 'fighter-2-idle'] and order[-3:] == ['stage-0-loop', 'referee-walk', 'referee-idle'] and len(order) == len(set(order))          # once each


def test_a_creature_that_is_an_obstacle_stands_and_walks_and_a_rock_does_not(monkeypatch):
    art = art_of(('pilot', 'hero'), ('snake', 'obstacle'), ('rock', 'obstacle'), stages=0)
    art.report['characters'] = MV.parse_characters([{'role': 'snake', 'human': False, 'alive': True}, {'role': 'rock', 'human': False}])
    draw(monkeypatch, art)
    assert set(art.motions['snake']) == {'idle', 'walk'} and 'rock' not in art.motions
    assert '"alive"' in GM.model_note()['characters']


def test_a_loop_that_does_not_fit_the_cap_does_not_take_the_cheaper_clips_after_it(monkeypatch):
    art = art_of(('pilot', 'hero'), ('guide', 'npc'), stages=1)
    draw(monkeypatch, art, FakeVideo(bad={'loop': 'cap'}), backgrounds=['a flag waves'])
    assert set(art.motions['guide']) == {'idle', 'walk'} and [x['stage'] for x in art.report['live_failed']] == [0]


def test_a_clip_that_is_already_paid_is_received_after_the_cap(monkeypatch):
    art = art_of(('pilot', 'hero'), stages=0)
    paid = SimpleNamespace(build_id='b', provider=SimpleNamespace(journal=SimpleNamespace(priced_at=lambda key: 0.4 if key.endswith('pilot-win') else None)))
    fake = FakeVideo(bad={'strike-b': 'cap'})
    monkeypatch.setattr(GM, 'make_motion', _quick)
    use(monkeypatch, fake)
    GM.draw_videos(paid, art, looks={}, parallel=1)
    assert 'win' in art.motions['pilot'] and 'jump' not in art.motions['pilot']


class Refuses(FakeVideo):
    def __init__(self, code):
        super().__init__()
        self.code = code

    def __call__(self, studio, *, role, **kw):
        if role.endswith('pilot-walk'):
            raise GM.ProviderError(self.code, 'no')
        return super().__call__(studio, role=role, **kw)


def test_a_clip_refused_before_anything_was_sent_is_asked_again_later(monkeypatch):
    for code in ('spend_disabled', 'no_price'):
        art = art_of(('pilot', 'hero'), stages=0)
        draw(monkeypatch, art, Refuses(code))
        assert ('pilot', 'walk') not in art.video_done, code
        assert L.video_outcome(art)['not_asked'] == [{'clip': 'pilot walk', 'reason': f'{code}: no'}], code


def test_a_game_in_which_nothing_can_move_says_so(monkeypatch):
    art = art_of(('rock', 'obstacle'), ('gem', 'collectible'), stages=0)
    draw(monkeypatch, art)
    state = SimpleNamespace(art=art, backgrounds_asked=[], lang='en', code='', video_off_by_version=False)
    text = B._art_warning(state)
    assert 'VIDEO WARNING' in text and 'rock (obstacle)' in text and 'gem (collectible)' in text
    assert L.customer_lines(art, lang='en') == [L.LINES['en']['no_videos']]
    for lang in ('he', 'ar'):
        assert L.customer_lines(art, lang=lang) == [L.LINES[lang]['no_videos']]


def test_a_picture_with_no_kind_is_not_silently_left_still(monkeypatch):
    art = art_of(('pilot', 'hero'), ('thing', 'enemy'), stages=0)
    art.report['roles'][1].pop('kind')
    draw(monkeypatch, art)
    assert 'thing has a picture and no kind' in B._art_warning(SimpleNamespace(art=art, backgrounds_asked=[], lang='en', code=''))


def test_a_hero_of_a_photo_with_no_clean_figure_says_that_reason():
    art = art_of(stages=0)
    art.hero = 'assets/148ai-hero-1.png'
    art.report['video'] = {'genre': 'action'}
    art.report['motions_failed'] = [{'role': 'hero', 'motion': None, 'reason': 'the hero of the photo has no clean figure on green: x', 'asked': False}]
    outcome = L.video_outcome(art)
    assert outcome['planned'] == 7 and {x['reason'] for x in outcome['not_asked']} == {'the hero of the photo has no clean figure on green: x'}


def test_continuing_a_game_made_without_video_says_that_it_has_none():
    state = SimpleNamespace(art=art_of(('pilot', 'hero'), stages=0), backgrounds_asked=[], lang='en', code='', video_off_by_version=True)
    assert 'made without video' in B._art_warning(state)
    assert L.customer_lines(state.art, lang='en', video_off=True) == [L.LINES['en']['no_videos']]
