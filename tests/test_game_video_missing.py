"""Every way a game ended with fewer videos than it should have, apart from the person motions (tests/test_game_moves.py) and the rate limit (tests/test_game_video_outcome.py): a character that is not a
person stands and walks in video, a clip that was not made is never silent, and nothing that costs nothing to ask again is closed. No provider, no money. Mutations: tests/negative_controls/game_video_missing.json."""
from __future__ import annotations

import functools

from types import SimpleNamespace

import pytest

from omni_prod import game_lines as L
from omni_prod import game_motion as GM
from omni_prod import game_moves as MV
from omni_prod import video_cut_lock
from omni_prod.game_free import builder as B
from tests.test_game_moves import _quick
from tests.test_game_free import MINIMAL
from tests.test_game_motion import FakeVideo, art_of, use


@pytest.fixture(autouse=True)
def _nobody_waits_for_the_cutting_lock(monkeypatch):
    """The pause between two cuts (0.05 s) is for another build that waits. These tests cut thousands of made-up clips alone: 294 s of CI for two of them. The lock stays real."""
    monkeypatch.setattr(video_cut_lock, 'GIVE_WAY_S', 0.0)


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
    assert L.customer_lines(art, lang='en') == [L.LINES['en']['no_video']]
    for lang in ('he', 'ar'):
        assert L.customer_lines(art, lang=lang) == [L.LINES[lang]['no_video']]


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
    assert L.customer_lines(state.art, lang='en', video_off=True) == [L.LINES['en']['no_video']]


def clipped(data, *, role, motion, loop, **kw):
    return SimpleNamespace(**{**vars(_quick(data, role=role, motion=motion, loop=loop)), 'strip': b's' * 60_000, 'clip': b'c' * 60_000, 'clip_box': (0.0, 0.0, 1.0, 1.0), 'clip_s': 1.0})


def test_the_later_clips_never_take_the_hero_s_video_room(monkeypatch):
    cast = [('pilot', 'hero'), *((f'foe{i}', 'enemy') for i in range(5)), ('big', 'boss')]
    later = [(f'npc{i}', 'npc') for i in range(3)]
    for genre in ('action', 'fight'):
        hero = []
        for extra in (later, []):          # with the people of the town and without them: the same MP4s for the hero
            art = art_of(*cast, *extra, stages=0)
            monkeypatch.setattr(GM, 'make_motion', clipped)
            use(monkeypatch, FakeVideo())
            GM.draw_videos(SimpleNamespace(), art, looks={}, genre=genre, parallel=1, clips=True, chars_limit=GM.RESERVE_CHARS + 6_000_000)
            hero.append({m for m, v in art.motions['pilot'].items() if 'clip' in v})
            assert sum(len(d) * 4 // 3 for d, _m in art.files.values()) <= 6_000_000, genre
        assert hero[0] == hero[1] and hero[0], genre
        if genre == 'action':          # outside a fight every first-priority motion of the hero has its MP4
            assert hero[0] == set(art.motions['pilot'])


def test_a_clip_that_is_paid_or_cost_nothing_is_not_closed_for_good(monkeypatch):
    for code in ('unusable', 'refused', 'cap'):
        art = art_of(('pilot', 'hero'), stages=0)
        draw(monkeypatch, art, Refuses(code))
        assert ('pilot', 'walk') not in art.video_done, code
        row = [x for x in art.report['motions_failed'] if x['motion'] == 'walk']
        assert row and row[0].get(GM.OPEN), code


def test_a_creature_marked_alive_and_nothing_else_still_moves_and_is_not_asked_to_walk_like_a_person(monkeypatch):
    art = art_of(('pilot', 'hero'), ('car', 'obstacle'), stages=0)
    art.report['characters'] = MV.parse_characters([{'role': 'car', 'alive': True}])
    fake = draw(monkeypatch, art)
    assert set(art.motions['car']) == {'idle', 'walk'}
    prompt = next(c['prompt'] for c in fake.calls if c['role'] == 'car-walk')
    assert 'wheels turn' in prompt and 'walks in place' not in prompt


def test_a_journal_that_cannot_be_read_after_the_cap_costs_no_other_clip(monkeypatch):
    art = art_of(('pilot', 'hero'), stages=0)

    def broken(key):
        raise ConnectionError('pool timeout')
    studio = SimpleNamespace(build_id='b', provider=SimpleNamespace(journal=SimpleNamespace(priced_at=broken)))
    monkeypatch.setattr(GM, 'make_motion', _quick)
    use(monkeypatch, FakeVideo(bad={'strike-b': 'cap'}))
    GM.draw_videos(studio, art, looks={}, parallel=1)
    assert {'walk', 'idle', 'strike-a', 'hit'} <= set(art.motions['pilot']) and len(art.report['motions_failed']) == 3


def test_continuing_a_game_with_no_generated_art_says_there_is_no_video():
    state = SimpleNamespace(art=None, video_off_by_version=True)
    assert 'made without video' in B._art_warning(state)


CAST = [('pilot', 'hero'), *((f'foe{i}', 'enemy') for i in range(5)), ('big', 'boss')]
NPCS = [(f'npc{i}', 'npc') for i in range(3)]


@functools.lru_cache(maxsize=None)
def fake():          # one for every draw of a sweep: making its two videos is most of a second
    return FakeVideo()


# the same pictures and the same videos come back in every draw of a sweep: the real functions, each asked once (a sweep took a second a draw)
on_green = functools.lru_cache(maxsize=None)(GM._on_green)
live_background = functools.lru_cache(maxsize=None)(GM.make_live_background)


def game_at(monkeypatch, cast, room, stages=0, **kw):
    art = art_of(*cast, stages=stages)
    monkeypatch.setattr(GM, 'make_motion', clipped)
    use(monkeypatch, fake())
    monkeypatch.setattr(GM, '_on_green', on_green)
    monkeypatch.setattr(GM, 'make_live_background', live_background)
    GM.draw_videos(SimpleNamespace(), art, looks={}, parallel=1, chars_limit=GM.RESERVE_CHARS + room, **kw)
    return art


def test_the_later_clips_leave_the_room_of_the_hero_s_mp4s_at_every_limit(monkeypatch):
    for room in range(4_250_000, 5_750_001, 250_000):
        hero = [{m for m, v in game_at(monkeypatch, cast, room, clips=True).motions['pilot'].items() if 'clip' in v} for cast in (CAST + NPCS, CAST)]
        assert hero[0] == hero[1], room


def test_no_later_clip_is_bought_while_a_clip_of_higher_priority_is_left_out_for_room(monkeypatch):
    for genre, cast, more in (('action', CAST + NPCS, {'stages': 1, 'backgrounds': ['water flows']}), ('fight', [('pilot', 'hero'), *((f'foe{i}', 'enemy') for i in range(3)), ('ref', 'npc')], {})):
        seen_short = False
        for room in range(1_500_000, 14_000_001, 250_000):          # a loop is bigger than a strip: it can be left out where later strips would still fit
            art = game_at(monkeypatch, cast, room, genre=genre, **more)
            left, kinds = art.report['video'].get('not_asked', []), dict(cast)
            base = [x for x in left if 'stage' in x or (kinds[x['role']] != 'npc' and (genre == 'fight' or (kinds[x['role']], x['motion']) not in GM.LATER))]
            if base:
                seen_short = True
                got = [(r, m) for r, by in art.motions.items() for m in by if kinds[r] == 'npc' or (genre != 'fight' and (kinds[r], m) in GM.LATER)]
                assert not got, (genre, room, got)
        assert seen_short, genre


def test_a_journal_that_cannot_be_read_under_the_rate_limit_ends_nothing(monkeypatch):
    art = art_of(('pilot', 'hero'), stages=0)

    class Limited(FakeVideo):
        def __call__(self, studio, *, role, **kw):
            raise GM.ProviderError('rate_limited', 'too many requests')

    def broken(studio, role):
        raise ConnectionError('pool timeout')
    monkeypatch.setattr(GM, 'RATE_BUDGET_S', 0.0)
    monkeypatch.setattr(GM, '_paid_and_known', broken)
    use(monkeypatch, Limited())
    GM.draw_videos(SimpleNamespace(), art, looks={}, parallel=1)
    rows = art.report['motions_failed']
    assert len(rows) > 1 and any(x['reason'].startswith('not asked: the rate limit did not lift') for x in rows) and all(x[GM.OPEN] for x in rows)


def test_a_pose_marked_alive_is_asked_no_motion_of_its_own():
    report = {'characters': MV.parse_characters([{'role': 'p', 'alive': True}])}
    assert MV.wanted(report, 'p', 'pose', 'action') == GM.motions_for('pose', 'action')


def test_an_answer_that_only_says_alive_does_not_turn_a_person_into_none():
    first = MV.parse_characters([{'role': 'ref', 'human': True}])
    later = MV.merge(first, MV.parse_characters([{'role': 'ref', 'alive': True}]))
    assert later['ref']['human'] is True
    assert MV.merge(first, MV.parse_characters([{'role': 'ref', 'human': False, 'alive': True}]))['ref']['human'] is False          # said outright, it is taken


def test_a_living_creature_with_no_kind_is_not_said_to_have_no_video(monkeypatch):
    art = art_of(('pilot', 'hero'), ('bird', None), stages=0)
    art.report['characters'] = MV.parse_characters([{'role': 'bird', 'alive': True}])
    draw(monkeypatch, art)
    assert art.motions['bird'] and L.no_kind(art) == []


def test_a_continued_game_with_no_generated_art_tells_the_customer():
    assert L.customer_lines(None, lang='en', video_off=True) == [L.LINES['en']['no_video']] and L.customer_lines(None, lang='en') == []


def test_a_paid_later_clip_is_collected_when_a_higher_clip_lacks_room(monkeypatch):
    monkeypatch.setattr(GM.R, 'is_paid', lambda studio, name: name.startswith('npc0'))
    for genre, cast, more in (('action', CAST + NPCS, {'stages': 1, 'backgrounds': ['water flows']}), ('fight', [('pilot', 'hero'), *((f'foe{i}', 'enemy') for i in range(3)), ('npc0', 'npc'), ('npc1', 'npc')], {})):
        seen = False
        for room in range(1_500_000, 7_000_001, 100_000):
            art = game_at(monkeypatch, cast, room, genre=genre, **more)
            left = art.report['video'].get('not_asked', [])
            if any('stage' in x or x['role'] not in ('npc0', 'npc1', 'npc2') for x in left):
                seen = seen or bool(art.motions.get('npc0'))
                assert not art.motions.get('npc1'), (genre, room)
        assert seen, genre


def test_a_clip_that_could_never_fit_does_not_take_the_clips_that_do(monkeypatch):
    def made(limit):
        art = art_of(('dog', 'obstacle'), stages=1)
        art.report['characters'] = MV.parse_characters([{'role': 'dog', 'alive': True}])
        monkeypatch.setattr(GM, 'make_motion', clipped)
        use(monkeypatch, FakeVideo())
        GM.draw_videos(SimpleNamespace(), art, looks={}, parallel=1, chars_limit=limit, backgrounds=['water flows'])
        return art
    base = 6_000_000
    limit = base - made(base).report['video']['room_chars'] + 387_814          # the room is smaller than a loop and holds every strip
    art = made(limit)
    assert art.report['video']['room_chars'] == 387_814 and not art.live and art.motions.get('dog')


def test_a_stage_that_continues_without_video_and_without_art_says_so_in_the_summary():
    from omni_prod.game_free.builder import FreeProbeExecutor
    stage = FreeProbeExecutor(lambda page, files=None: {'ok': True, 'findings': [], 'measures': {}})
    state = B.FreeState(build_id='b')
    state.request = 'x'
    repo = {f.path: f.content for f in B._patch(state, ('t', 'en', 'n', MINIMAL))}
    state.video_off_by_version = True
    stage.state = state
    stage.check(repository=repo, spec=None, report=SimpleNamespace(passed=True, failures=(), tests_executed=1))
    assert stage.last_behavior['customer_lines'] == [L.LINES['en']['no_video']]


def test_every_paid_clip_that_fits_is_collected_whatever_its_place_in_the_order(monkeypatch):
    wanted = {'action': ('pilot', 'win'), 'fight': ('big', 'special')}
    monkeypatch.setattr(GM.R, 'is_paid', lambda studio, name: name.startswith(paying))
    for genre, cast, more in (('action', CAST, {'stages': 1, 'backgrounds': ['water flows']}), ('fight', [('pilot', 'hero'), ('foe0', 'enemy'), ('big', 'boss')], {})):
        role, motion = wanted[genre]
        paying = f'{role}-{motion}'
        for room in range(1_200_000, 4_000_001, 200_000):
            assert motion in game_at(monkeypatch, cast, room, genre=genre, **more).motions.get(role, {}), (genre, room)


def test_a_round_that_could_never_fit_keeps_nothing_from_the_clips_that_do():
    jobs = [('motion', f'foe{i}', 'enemy', 'idle') for i in range(4)] + [('motion', 'ref', 'npc', 'idle')]
    kept, _left, _used = GM.R.plan(jobs, room=300, chars=lambda j: 100, money=None, usd=lambda j: None, paid=lambda j: False, later=lambda j: j[1] == 'ref')
    assert [j[1] for j in kept] == ['ref']


def test_a_journal_that_cannot_be_read_counts_nothing_as_paid(monkeypatch):
    def broken(studio, name):
        raise ConnectionError('pool timeout')
    monkeypatch.setattr(GM.R, 'is_paid', broken)
    art = game_at(monkeypatch, CAST + NPCS, 4_800_000, genre='action', stages=1, backgrounds=['water flows'])          # a clip of higher priority is left out for room: nothing later is bought
    assert any(x.get('role') not in ('npc0', 'npc1', 'npc2') for x in art.report['video']['not_asked']) and not art.motions.get('npc0')
