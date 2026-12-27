"""The motions of a person in a game (omni_prod/game_moves.py and what reads it): the base set, the role's own moves, the order bought, get-up, and what the owner is told. No provider, no money.
Mutations: tests/negative_controls/game_moves.json."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from omni_prod import game_lines as LI
from omni_prod import game_motion as GM
from omni_prod import game_moves as MV
from omni_prod import game_studio_art as GA
from omni_prod import game_roster as R
from omni_prod.game_free import assemble, builder as B
from tests.test_game_motion import FakeVideo, art_of, frame, mp4_of, use, walking

BASE = {'idle', 'walk', 'run', 'strike-a', 'strike-b', 'jump', 'crouch', 'hit', 'fall', 'get-up'}
FOOTBALL = [{'role': 'striker', 'kind': 'hero', 'human': True},
            {'role': 'keeper', 'kind': 'npc', 'human': True, 'moves': [{'name': 'dive', 'what': 'dives to the side with both hands to stop the ball'}]},
            {'role': 'dog', 'kind': 'npc', 'human': False}]


def football(genre='sport', sprites=FOOTBALL, **kw):
    art = art_of(*((x['role'], x['kind']) for x in sprites), stages=0)
    art.report['characters'] = MV.parse_characters(sprites)
    GM.draw_videos(SimpleNamespace(), art, looks={}, genre=genre, **{'chars_limit': 20_000_000, **kw})
    return art


def get_down_and_up():
    stand = frame()
    low = frame(box=(70, 170, 190, 200))
    mid = [frame(box=(100 - 3 * i, 60 + 14 * i, 156 + 3 * i, 200)) for i in range(1, 8)]
    return mp4_of([stand] * 3 + mid + [low] * 4 + mid[::-1] + [stand] * 3)


class People(FakeVideo):
    def __call__(self, studio, *, role, **kw):
        out = super().__call__(studio, role=role, **kw)
        if role.endswith('get-up'):
            out.data = self._up
        return out


@pytest.fixture
def google(monkeypatch):
    fake = People()
    fake._up = get_down_and_up()
    monkeypatch.setattr(GM, 'make_motion', _quick)
    return use(monkeypatch, fake)


def _quick(data, *, role, motion, loop, **kw):
    return SimpleNamespace(strip=b'x' * 100, frames=8, fw=10, fh=20, fps=10, loop=loop, src_h=100, ax=0.5, ref_h=100, pp=False, hit=None, clip=None, clip_missing=None,
                           report={'role': role, 'motion': motion, 'frames': 8, 'fw': 10, 'fh': 20, 'fps': 10, 'loop': loop, 'src_h': 100, 'ax': 0.5, 'ref_h': 100})


def test_every_person_gets_the_base_set_a_teammate_too_and_the_keeper_their_own_move(google):
    art = football()
    assert set(art.motions['striker']) == BASE | {'win'} and set(art.motions['keeper']) == BASE | {'move-dive'}
    assert set(art.motions.get('dog', {})) == {'idle', 'walk'}          # not a person, an npc: it stands and walks in video
    prompts = {c['role']: c['prompt'] for c in google.calls}
    assert 'punch with the right fist' in prompts['striker-strike-a'] and 'kicks with a full swing' in prompts['striker-strike-b'] and 'throws or hits the ball' not in ''.join(prompts.values())
    assert 'dives to the side' in prompts['keeper-move-dive']
    last = {c['role']: c['last'] for c in google.calls}
    assert last['striker-run'] and last['striker-get-up'] and not last['striker-strike-a']


def test_everybody_stands_walks_and_runs_before_anybody_punches(google):
    football(parallel=1)
    asked = [c['role'] for c in google.calls]
    assert asked[:6] == ['striker-idle', 'keeper-idle', 'striker-walk', 'keeper-walk', 'striker-run', 'keeper-run']


def test_room_that_ends_drops_the_later_motions_and_says_which(google):
    art = football(chars_limit=900_000 + 5 * 213_334 + 6 * 106_667 + 2_000)
    assert [set(art.motions[r]) for r in ('striker', 'keeper')] == [{'idle', 'walk', 'run'}] * 2 and art.report['video']['not_asked']
    text = ' '.join(MV.gaps(art, ''))
    assert 'striker is a person and has no video for' in text and 'kick' in text and 'SLIDE' not in text


def test_a_person_without_walk_and_a_button_with_nothing_to_show_are_said(google):
    art = football()
    for m in ('walk', 'run'):
        del art.motions['keeper'][m]
    assert any('keeper' in x and 'SLIDE: no walk and no run' in x for x in MV.gaps(art, ''))
    for m in list(art.motions['striker']):
        if m not in ('idle', 'walk'):
            del art.motions['striker'][m]
    assert any('a press shows NO movement' in x for x in MV.gaps(art, "controls: { buttons: [{ name: 'action' }] }"))
    assert not any('button' in x for x in MV.gaps(art, 'controls: {}'))


def test_a_character_nobody_declared_is_said_and_its_list_is_the_old_one(google):
    art = football(sprites=[{'role': 'mate', 'kind': 'npc'}, {'role': 'pilot', 'kind': 'hero'}])
    assert set(art.motions['pilot']) == set(GM.MOTIONS['hero']) and set(art.motions['mate']) == {'idle', 'walk'}
    art.motions['mate'].pop('walk')
    assert any(x.startswith('mate has no walk video and was not declared') for x in MV.gaps(art, ''))
    art.motions['mate']['walk'] = {}
    assert LI.videos(art, 'en', []) == []          # nothing that was to be asked is missing


def test_moves_are_checked_for_names_and_number():
    moves = [{'name': n, 'what': 'does something clear to see'} for n in ('tackle', 'walk', 'Dive Now', 'pass', 'header', 'slide')] + [{'name': 'bow', 'what': 'x'}]
    got = MV.parse_characters([{'role': 'a', 'kind': 'hero', 'human': True, 'moves': moves}, {'role': 'b', 'kind': 'npc'}, {'role': 'c', 'human': 'yes'}])
    assert [m['name'] for m in got['a']['moves']] == ['tackle', 'pass', 'header'] and len(got['a']['refused']) == 4 and set(got) == {'a'}


def test_a_get_up_is_cut_from_the_ground_and_a_clip_that_never_went_down_is_refused():
    m = GM.make_motion(get_down_and_up(), role='a', motion='get-up', loop=False, in_place=False)
    from PIL import Image
    import io
    strip = Image.open(io.BytesIO(m.strip))
    tops = [strip.crop((i * m.fw, 0, (i + 1) * m.fw, m.fh)).getchannel('A').point(lambda v: 255 if v > 40 else 0).getbbox()[1] for i in range(m.frames)]
    assert tops[0] > m.fh * 0.5 and tops[-1] < m.fh * 0.2          # it starts lying and ends standing
    with pytest.raises(GM.VideoError, match='never went down'):
        GM.make_motion(mp4_of(walking()), role='a', motion='get-up', loop=False, in_place=False)


def test_the_page_and_a_continued_build_carry_the_moves(google):
    art = football()
    paths = GM.paths_of(art)
    assert paths['moves'] == ['dive']
    assemble._check_video_art({k: paths[k] for k in ('motions', 'live', 'video_on', 'moves')})
    doc = json.loads(json.dumps({'roles': art.report['roles'], **GM.file_entries(art)}))
    back = GM.paths_from_file(doc, art.files)
    assert back['moves'] == ['dive'] and set(back['motions']['keeper']) == BASE | {'move-dive'}


def test_the_builder_keeps_who_is_a_person_and_the_model_is_told_the_names():
    note = GM.model_note()
    assert '"human": true' in note['characters'] and all(f'"{n}"' in note['use'] for n in ('walk', 'run', 'punch', 'kick', 'jump', 'crouch', 'hit', 'fall', 'get-up'))
    state = SimpleNamespace(art_plan=SimpleNamespace(video=object()), art=None, fight_choice=None, request='a football game', backgrounds=[], characters={}, sprites=[], dropped=[], picture_build_id='b')
    B._take_sprites(state, {'sprites': [{**x, 'look': 'a player in red'} for x in FOOTBALL]})
    assert state.characters['keeper']['moves'][0]['name'] == 'dive'


def test_a_fighter_who_is_a_person_is_bought_walk_and_run_first_and_the_rest_is_named_when_it_does_not_fit():
    jobs = [('motion', f'fighter-{n}', 'hero', m) for n in (1, 2) for m in MV.wanted({'characters': {f'fighter-{n}': {'human': True, 'moves': []}}}, f'fighter-{n}', 'hero', 'fight')]
    kept, left, _ = R.plan(jobs, room=10 ** 9, chars=lambda j: 1, money=None, usd=lambda j: None, paid=lambda j: False)
    assert [j[3] for j in kept[:6]] == ['idle', 'idle', 'walk', 'walk', 'run', 'run'] and not left
    kept, left, _ = R.plan(jobs, room=6, chars=lambda j: 1, money=None, usd=lambda j: None, paid=lambda j: False)
    assert {j[3] for j in kept} == {'idle', 'walk', 'run'} and {'strike-a', 'get-up'} <= {j[0][3] for j in left}


def test_the_owner_reads_in_hebrew_that_a_character_will_slide_and_that_a_button_shows_nothing(google):
    art = football()
    assert LI.videos(art, 'he', []) == []
    for role in ('striker', 'keeper'):
        for m in list(art.motions[role]):
            if m != 'idle':
                del art.motions[role][m]
    said = LI.customer_lines(art, lang='he', code="buttons: [{ name: 'action' }]")
    assert said[:2] == [LI.LINES['he']['slides'], LI.LINES['he']['dead_button']]


def test_the_builder_declares_the_cartoon_of_the_customers_photo_a_person(monkeypatch):
    art = art_of(stages=0)
    art.hero = 'assets/148ai-hero-1.png'
    monkeypatch.setattr(B.GM, 'draw_videos', lambda *a, **k: None)
    state = SimpleNamespace(owner=True, art_plan=SimpleNamespace(video='studio', photo=None, consent=None), art=art, sprites=[], characters={'hero': {'human': True, 'refused': ['a fourth move'], 'moves': [{'name': 'dive', 'what': 'dives to the side'}]}}, request='a game', backgrounds=[], photos=())
    B._ensure_videos(state)
    assert MV.wanted(art.report, 'hero', 'hero', 'action')[:len(MV.BASE)] == MV.BASE
    assert 'move-dive' in MV.wanted(art.report, 'hero', 'hero', 'action')          # the moves the model declared for the hero are bought
    assert art.report['characters']['hero']['refused'] == ['a fourth move']          # and what was refused is still told


def test_a_repair_answer_keeps_the_moves_already_bought():
    first = MV.parse_characters([{'role': 'keeper', 'human': True, 'moves': [{'name': 'dive', 'what': 'dives to the side after the ball'}]}])
    again = MV.parse_characters([{'role': 'keeper', 'human': True}, {'role': 'striker', 'human': True}])
    merged = MV.merge(first, again)
    assert [m['name'] for m in merged['keeper']['moves']] == ['dive'] and merged['striker']['human']


def test_a_button_whose_only_clips_are_blows_taken_shows_nothing_and_a_button_name_is_not_a_use(google):
    art = football()
    code = "controls: { buttons: [{ name: 'action' }] }"
    assert any('never names an action motion' in x for x in MV.gaps(art, code))
    assert not any('button' in x for x in MV.gaps(art, code + " g.poseRole('striker', 'punch', g.time)"))
    for m in list(art.motions['striker']):
        if m not in ('idle', 'walk', 'hit', 'fall', 'get-up'):
            del art.motions['striker'][m]
    assert any('a press shows NO movement' in x for x in MV.gaps(art, code))


def test_the_moving_background_is_asked_before_the_later_motions_of_people(google):
    art = art_of(*((x['role'], x['kind']) for x in FOOTBALL), stages=1)
    art.report['characters'] = MV.parse_characters(FOOTBALL)
    GM.draw_videos(SimpleNamespace(), art, looks={}, genre='sport', chars_limit=20_000_000, parallel=1, backgrounds=['the crowd waves'])
    asked = [c['role'] for c in google.calls]
    at = next(i for i, r in enumerate(asked) if r.startswith('stage'))
    assert asked[at - 1].endswith('strike-b') and any(r.endswith('-jump') for r in asked[at:])


def test_a_move_added_later_is_taken_and_one_too_many_is_said():
    def keeper(*names):
        return MV.parse_characters([{'role': 'keeper', 'human': True, 'moves': [{'name': n, 'what': 'a movement long enough to draw'} for n in names]}])
    merged = MV.merge(keeper('dive', 'punt'), keeper('catch', 'roll'))['keeper']
    assert [m['name'] for m in merged['moves']] == ['dive', 'punt', 'catch'] and any("'roll'" in x and 'later answer' in x for x in merged['refused'])


def test_one_of_walk_and_run_is_not_a_slide_and_a_prop_is_not_a_person(google):
    art = football()
    del art.motions['keeper']['walk']
    assert not MV.slides(art) and not any('SLIDE' in x for x in MV.gaps(art, ''))
    del art.motions['keeper']['run']
    assert MV.slides(art)
    report = {'characters': MV.parse_characters([{'role': 'crate', 'human': True}])}
    assert MV.wanted(report, 'crate', 'obstacle', 'sport') == GM.motions_for('obstacle', 'sport') and MV.wanted(report, 'crate', 'prop', 'sport') == ()


def test_a_human_fighter_keeps_the_words_of_the_fighting_genre():
    report = {'characters': MV.parse_characters([{'role': 'ken', 'human': True}])}
    assert all(MV.describe(report, 'ken', m, 'fight') is None for m in ('strike-a', 'strike-b', 'jump', 'fall'))
    assert MV.describe(report, 'ken', 'run', 'fight') and MV.describe(report, 'ken', 'strike-a', 'sport')


def test_an_animals_attack_is_not_behind_the_moving_background(google):
    sprites = [{'role': 'striker', 'kind': 'hero', 'human': True}, {'role': 'bull', 'kind': 'enemy', 'human': False}]
    art = art_of(*((x['role'], x['kind']) for x in sprites), stages=1)
    art.report['characters'] = MV.parse_characters(sprites)
    GM.draw_videos(SimpleNamespace(), art, looks={}, genre='sport', chars_limit=20_000_000, parallel=1, backgrounds=['the crowd waves'])
    asked = [c['role'] for c in google.calls]
    stage = next(i for i, r in enumerate(asked) if r.startswith('stage'))
    assert asked.index('bull-attack') < stage


def test_a_person_of_a_kind_that_gets_no_motions_is_said(google):
    art = football()
    art.report['roles'].append({'role': 'defender', 'kind': 'obstacle'})
    art.sprites['defender'] = art.sprites['keeper']
    art.report['characters']['defender'] = {'human': True, 'moves': []}
    assert any(x.startswith('defender is declared a person') and 'obstacle' in x for x in MV.gaps(art, ''))


def test_the_photo_hero_declares_its_moves_without_a_picture_of_its_own():
    entry = {'role': 'hero', 'human': True, 'moves': [{'name': 'dive', 'what': 'dives to the side after the ball'}]}
    data = {'sprites': [entry, {'role': 'ball', 'kind': 'prop', 'look': 'a ball'}], 'code': ''}
    fitted = GA.fit_answer(data, art=True, photo_hero=True)
    assert [x['role'] for x in fitted['sprites']] == ['ball'] and not GA.parse_sprites(fitted['sprites'], plan=True)[1]
    state = SimpleNamespace(art_plan=SimpleNamespace(video='studio'), fight_choice={}, request='a game', backgrounds=[], characters={}, sprites=[], dropped=[], art=None)
    state.characters = MV.merge(state.characters, MV.parse_characters([*fitted['sprites'], fitted.get('photo_hero')]))
    assert [m['name'] for m in state.characters['hero']['moves']] == ['dive']
    assert [x['role'] for x in GA.fit_answer(data, art=True, photo_hero=False)['sprites']] == ['hero', 'ball']          # with no photo nothing is set aside


def moved(fake, *answers):
    """Each answer of the model goes through the builder's own two steps; returns (state, the roles clips were bought under)."""
    art = art_of(('striker', 'hero'), ('keeper', 'npc'), stages=0)
    art.english = 'a football game'
    plan = SimpleNamespace(video=SimpleNamespace(), photo=None, photos=(), consent=None, provider=None)
    state = SimpleNamespace(art_plan=plan, art=None, fight_choice=None, request='a football game', backgrounds=[], characters={}, sprites=[], dropped=[], picture_build_id='b', owner=None, lang='en', photos=())
    for moves in answers:
        had, state.art = state.art, None
        B._take_sprites(state, {'sprites': [{'role': 'keeper', 'kind': 'npc', 'human': True, 'moves': [dict(zip(('name', 'what', 'was'), m)) for m in moves]}]})
        state.art = had or art
        B._ensure_videos(state)
    return state, [c['role'] for c in fake.calls if '-move-' in c['role']]


DIVE = 'dives to the side with both hands to stop the ball'


@pytest.mark.parametrize('again', [(DIVE,), ('leaps to the side with both hands to stop a ball', 'dive')], ids=['same-words', 'was'])
def test_a_renamed_move_is_not_bought_again_and_the_game_finds_it_under_its_new_name(google, again):
    state, bought = moved(google, [('dive', DIVE)], [('leap', *again)])
    assert bought == ['keeper-move-dive']
    page = GM.paths_of(state.art)
    assert page['motions']['keeper']['move-leap'] == page['motions']['keeper']['move-dive'] and page['moves'] == ['dive', 'leap']
    assemble._check_video_art(page)          # the page's own guard takes it
    from_files = GM.paths_from_file(GM.file_entries(state.art), dict(state.art.files))
    assert from_files['motions']['keeper']['move-leap'] == from_files['motions']['keeper']['move-dive']


@pytest.mark.parametrize('moves', [[('smash', 'punches the ball far away with one closed fist')], [('dive', DIVE), ('smash', 'punches the ball far away with one closed fist')]])
def test_a_truly_different_move_gets_its_own_clip(google, moves):
    state, bought = moved(google, [('dive', DIVE)], moves)
    assert bought == ['keeper-move-dive', 'keeper-move-smash'] and 'renamed' not in state.characters['keeper']


def plays(state, move):
    """Which file the page plays when the game asks the keeper for this move."""
    return (GM.paths_of(state.art)['motions']['keeper'].get('move-' + move) or {}).get('path', '')


def own(move):
    return f'assets/148ai-motion-keeper-move-{move}.webp'


@pytest.mark.parametrize('old, new', [
    ('צולל הצידה בשתי ידיים כדי לעצור את הכדור', 'בועט את הכדור רחוק ברגל שמאל'),
    ('يغوص إلى الجانب بكلتا يديه ليوقف الكرة', 'يركل الكرة بعيدا بقدمه اليسرى'),
    ('swings both arms from left to right', 'swings both arms from right to left'),
    ('passes the ball with the right foot', 'shoots the ball with the right foot'),
    ('jumps high with both arms raised up', 'jumps low with both arms raised up'),
    ('steps forward with both arms raised', 'steps back with both arms raised'),
    ('throws the ball with both hands', 'catches the ball with both hands')], ids=['hebrew', 'arabic', 'order', 'verb', 'high-low', 'forward-back', 'throw-catch'])
def test_another_movement_plays_its_own_clip_whatever_words_it_shares(google, old, new):
    state, bought = moved(google, [('dive', old)], [('leap', new)])
    assert bought == ['keeper-move-dive', 'keeper-move-leap'] and plays(state, 'leap') == own('leap') and plays(state, 'dive') == own('dive')


@pytest.mark.parametrize('old, new', [(DIVE, 'Dives to the side, with both hands, to stop the ball!'), ('צולל הצידה בשתי ידיים', 'צולל הצידה, בשתי ידיים.')], ids=['english', 'hebrew'])
def test_the_same_description_in_any_script_is_the_same_movement(google, old, new):
    state, bought = moved(google, [('dive', old)], [('leap', new)])
    assert bought == ['keeper-move-dive'] and plays(state, 'leap') == own('dive')


def answer(*moves):
    return MV.parse_characters([{'role': 'keeper', 'human': True, 'moves': [dict(zip(('name', 'what', 'was'), m)) for m in moves]}])


def after(*answers):
    out = {}
    for moves in answers:
        out = MV.merge(out, answer(*moves))
    return out['keeper']


def names(rec):
    return [m['name'] for m in rec['moves']], {k: v['move'] for k, v in rec.get('renamed', {}).items()}


LEAP, PUNT = 'springs sideways for the ball', 'kicks the ball out of the hands'


def test_the_model_can_say_that_a_move_was_renamed_and_only_a_dropped_free_name_is_taken():
    assert names(after([('dive', DIVE)], [('leap', LEAP, 'dive')])) == (['dive'], {'leap': 'dive'})
    assert names(after([('dive', DIVE)], [('dive', DIVE), ('leap', LEAP, 'dive')])) == (['dive', 'leap'], {})          # still used
    assert names(after([('dive', DIVE)], [('leap', LEAP, 'roll')])) == (['dive', 'leap'], {})          # never had it
    assert names(after([('dive', DIVE)], [('leap', LEAP, 'dive'), ('punt', PUNT, 'dive')])) == (['dive', 'punt'], {'leap': 'dive'})          # taken
    assert names(after([('dive', DIVE)], [('leap', LEAP, 'dive')], [('punt', PUNT, 'dive')])) == (['dive', 'punt'], {'leap': 'dive'})
    assert names(after([('dive', DIVE)], [('leap', LEAP, 'dive')], [('vault', PUNT, 'leap')])) == (['dive'], {'leap': 'dive', 'vault': 'dive'})


def test_a_rename_is_kept_through_later_answers_and_forgotten_when_the_name_means_something_else():
    kept = [('dive', DIVE)], [('leap', LEAP, 'dive')]
    assert names(after(*kept, [('punt', PUNT)])) == (['dive', 'punt'], {'leap': 'dive'})
    assert names(after(*kept, [('leap', LEAP)])) == (['dive'], {'leap': 'dive'})
    assert names(after(*kept, [('leap', 'another wording of it', 'dive')])) == (['dive'], {'leap': 'dive'})
    assert names(after(*kept, [('leap', PUNT)])) == (['dive', 'leap'], {})


def test_an_answer_with_was_keeps_the_clip_and_the_prompt_asks_for_it():
    assert '"was"' in GM.model_note()['characters'] and 'was' not in str(after([('dive', DIVE, 'roll')]))


def test_a_third_round_still_plays_the_renamed_move(google):
    state, bought = moved(google, [('dive', DIVE)], [('leap', DIVE)], [('smash', PUNT)])
    assert bought == ['keeper-move-dive', 'keeper-move-smash'] and plays(state, 'leap') == own('dive') and plays(state, 'smash') == own('smash')


HEAD_FIRST = 'jumps head first into the water'


def test_a_name_given_away_and_used_again_for_another_movement_gets_its_own_clip(google):
    state, bought = moved(google, [('dive', DIVE)], [('leap', LEAP, 'dive')], [('leap', LEAP), ('dive', HEAD_FIRST)])
    assert len(bought) == 2 and plays(state, 'leap') == own('dive') and plays(state, 'dive') == own(bought[1].removeprefix('keeper-move-')) != own('dive')
    assemble._check_video_art(GM.paths_of(state.art))


def test_a_name_given_away_with_no_room_for_another_move_shows_no_wrong_clip(google, monkeypatch):
    monkeypatch.setattr(MV, 'MAX_MOVES', 2)
    state, bought = moved(google, [('dive', DIVE), ('smash', PUNT)], [('leap', LEAP, 'dive'), ('smash', PUNT)], [('dive', HEAD_FIRST)])
    assert len(bought) == 2 and plays(state, 'dive') == '' and plays(state, 'leap') == own('dive')
    assert any("'dive'" in x for x in state.characters['keeper']['refused'])


def test_was_on_a_name_the_character_still_has_is_said():
    rec = after([('dive', DIVE), ('punt', PUNT)], [('dive', DIVE, 'punt')])
    assert any('"was" is ignored' in x for x in rec['refused'])


@pytest.mark.parametrize('old, new', [('turns 90 degrees to the ball', 'turns -90 degrees to the ball'), ('steps ← with both arms raised', 'steps → with both arms raised'),
                                      ('spins 180 degrees in the air', 'spins 360 degrees in the air'), ('!!!!!!!!!!!!', '????????????')], ids=['signs', 'arrows', 'digits', 'punctuation-only'])
def test_signs_arrows_and_digits_tell_movements_apart_and_nothing_equals_nothing(old, new):
    assert names(after([('dive', old)], [('leap', new)])) == (['dive', 'leap'], {})


def test_a_name_matched_by_its_description_is_taken():
    assert names(after([('dive', DIVE)], [('leap', DIVE)], [('punt', PUNT, 'dive')])) == (['dive', 'punt'], {'leap': 'dive'})


def test_a_person_who_fights_also_gets_a_heavy_strike_a_guard_and_a_celebration_and_the_kit_plays_every_motion():
    """The owner 2026-12-27: many motions, only ones the game code can play."""
    report = {'characters': MV.parse_characters([{'role': r, 'human': True} for r in ('hero', 'enemy', 'npc')]), 'video': {'motion_set': 'action'}}
    for role, kind in (('hero', 'hero'), ('enemy', 'enemy'), ('enemy', 'boss')):
        got = MV.wanted(report, role, kind, 'action')
        assert {'special', 'block', 'win'} <= set(got) and len(got) == len(set(got))
    assert not {'special', 'block', 'win'} & set(MV.wanted(report, 'npc', 'npc', 'action'))
    studio = (Path(B.__file__).parent / 'studio.js').read_text(encoding='utf-8')
    states = studio[studio.index('MOTION_STATES = {'):studio.index('};', studio.index('MOTION_STATES = {'))]
    for motion in (*MV.BASE, *MV.EXTRA):
        assert re.search(rf"(?<![\w-])'?{motion}'?: 1", states), motion
    assert MV.describe(report, 'hero', 'block', 'action').startswith('raises both arms')
    sport = MV.parse_characters([{'role': 'p', 'human': True, 'moves': [{'name': n, 'what': f'does a {n} with the ball'} for n in ('pass', 'shoot', 'tackle', 'dive')]}])
    assert [m['name'] for m in sport['p']['moves']] == ['pass', 'shoot', 'tackle'] and len(sport['p']['refused']) == 1
