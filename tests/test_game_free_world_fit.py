"""The follow-up to step 1 of the owner's order of 2026-12-21 (Google draws the world): what the requests to Google say about the stage ratio, the characters' gear and the big objects.
Same real road as test_game_free_sprites.py (only the HTTP transport is a fake). No live call. Mutations: tests/negative_controls/game_free_world_fit.json.
Not tested here (no live Google): that Google obeys the ratio, draws no ball and draws a goal flat and at the stated scale."""
import json

from omni_prod import game_studio_art as GA
from tests.test_game_free_sprites import Transport, built


def test_every_stage_background_is_asked_at_the_declared_ratio_and_the_art_file_says_which():
    t = Transport()
    _, _, files = built(t)
    stage_calls = [c for c in t.calls if 'walkway' in c['body']['contents'][0]['parts'][0]['text']]
    assert len(stage_calls) == GA.STAGES
    assert {c['body']['generationConfig']['imageConfig']['aspectRatio'] for c in stage_calls} == {GA.STAGE_RATIO}
    art = json.loads(files['.omni/art.json'])
    assert [x['stage_ratio'] for x in art['stages']] == [GA.STAGE_RATIO] * GA.STAGES


def test_the_declared_stage_ratio_is_16_9_and_the_kit_anchors_the_picture_to_the_bottom():
    assert GA.STAGE_RATIO == '16:9'
    js = open('omni_prod/game_free/art.js', encoding='utf-8').read()
    assert 'y0 = g.H - h - lift;' in js and 'y0 = (g.H - h) / 2' not in js


def test_a_hero_a_pose_and_a_friendly_character_are_told_to_carry_no_gear():
    for kind in ('hero', 'npc'):
        assert GA.NO_GEAR in GA.sprite_prompt('a football game', kind, 'a striker')
    assert GA.NO_GEAR in GA.sprite_prompt('a football game', 'pose', 'a striker kicking', reference=True)
    assert GA.NO_GEAR in GA.hero_prompt('a football game')
    assert 'unless' not in GA.NO_GEAR and 'NEVER drawn in a character picture' in GA.NO_GEAR and 'not even held in the hand or at the foot' in GA.NO_GEAR


def test_an_enemy_and_a_ball_are_not_told_that_there_is_no_ball():
    assert GA.NO_GEAR not in GA.sprite_prompt('a football game', 'projectile', 'a ball')
    assert GA.NO_GEAR not in GA.sprite_prompt('a football game', 'enemy', 'a goalkeeper')


def test_a_big_object_is_drawn_from_the_side_flat_on_the_floor_line_at_the_scale_of_the_hero():
    for kind in ('obstacle', 'prop'):
        p = GA.sprite_prompt('a football game', kind, 'a goal')
        assert GA.OBJECT_NOTE in p
    assert f'at most {GA.OBJECT_MAX_RATIO} times the height of the hero' in GA.OBJECT_NOTE and 'no three-quarter view' in GA.OBJECT_NOTE
    assert GA.OBJECT_NOTE not in GA.sprite_prompt('a football game', 'enemy', 'a goalkeeper')


def test_the_prompts_that_really_go_to_google_carry_the_gear_and_object_notes():
    t = Transport()
    built(t)
    text = '\n'.join(t.prompts())
    assert text.count(GA.NO_GEAR) >= 1
    assert GA.OBJECT_NOTE in text                                   # the 'rock' of the fixture is an obstacle: its prompt carries the flat side-view scale note (the review of #883)


def test_the_page_carries_the_kind_of_every_role_the_build_decided_a_cut_one_included():
    from tests.test_game_free_sprites import SPRITES, answer, sprites
    t = Transport()
    s, _, files = built(t, answers=[answer(sprites_=SPRITES + sprites(GA.MAX_IMAGES - 2))])
    page = files['index.html']
    blob = json.loads(page.split('window.__art = ', 1)[1].split(';</script>', 1)[0])
    cut = [d for d in s.dropped if d['role'] != 'rock']
    assert cut and all(blob['kinds'][d['role']] == d['kind'] for d in cut)
    assert 'pilot' in blob['kinds'] and all(d['role'] not in blob['sprites'] for d in cut)         # a cut role has a kind and no picture


def test_a_critical_role_that_stays_missing_after_the_repair_rounds_fails_the_build_with_its_role_named():
    """The probe finding art_role_missing is an ordinary failing finding: the builder turns it into an acceptance failure, a repair round gets the role's name, and a build whose last
    round still has it is not ready (the same road as any other probe finding)."""
    from omni_prod.game_free import builder as B
    finding = {'kind': 'art_role_missing', 'where': 'computer', 'message': 'the game asks for goalie and has no picture for it'}
    report = B.FreeProbeExecutor._report(object.__new__(B.FreeProbeExecutor), {'ok': False, 'findings': [finding], 'measures': {}})
    assert report.passed is False and any('art_role_missing' in f.message and 'goalie' in f.message for f in report.failures)


def test_the_probe_rebuilds_the_same_page_with_the_kinds_of_the_cut_roles():
    from tests.test_game_free_sprites import SPRITES, answer, sprites
    from omni_prod.game_free import assemble, builder as B
    s, _, files = built(Transport(), answers=[answer(sprites_=SPRITES + sprites(GA.MAX_IMAGES - 2))])
    paths = B.art_paths(files)
    assert paths['kinds'] and any(d['role'] in paths['kinds'] for d in s.dropped)
    notes = json.loads(files['.omni/design.json'])
    def carried(page):
        return json.loads(page.split('window.__art = ', 1)[1].split(';</script>', 1)[0])
    rebuilt = assemble.build_page(files['game.js'], title=notes['title'], lang=notes['lang'], art=paths)
    assert carried(rebuilt) == carried(files['index.html'])           # the same art, the kinds included (the key order of the sprites is not part of it)


def test_the_hero_prompt_of_a_basketball_and_a_football_brief_says_the_ball_is_never_in_the_picture():
    for brief in ('a basketball game', 'a football game'):
        for p in (GA.hero_prompt(brief), GA.sprite_prompt(brief, 'hero', 'a player'), GA.sprite_prompt(brief, 'pose', 'a player shooting', reference=True)):
            assert 'The ball, the hoop or the goal' in p and 'NEVER drawn in a character picture' in p and 'unless this subject' not in p


def test_the_model_is_told_the_ball_is_its_own_sprite():
    _, gw, _ = built(Transport())
    note = json.loads(gw.calls[0]['user'])['sprite_art']['world_rule']
    assert 'is its own sprite' in note and 'never part of a character' in note


# ---- the road of a change after the build (edit.py), the review of #883 ----------------------------------------------------------------------------------------
def test_the_change_instruction_no_longer_tells_the_model_to_draw_a_new_character_with_code():
    from omni_prod.game_free import edit
    assert 'drawn with code' not in edit.EDIT and 'fallback function' not in edit.EDIT
    assert 'a change cannot add a new character' in edit.EDIT and 'existing_art.sprite_roles' in edit.EDIT


def test_a_role_with_no_picture_and_no_kind_blocks_a_change_and_only_a_change():
    from omni_prod.game_free import builder as B, probe as P
    result = {'ok': True, 'findings': [], 'measures': {'computer': {'art_unknown_roles': ['dragon']}, 'phone': {'art_unknown_roles': ['dragon']}}}
    assert [f['kind'] for f in P.unknown_art_roles(result)] == ['art_role_missing', 'art_role_missing']
    assert P.unknown_art_roles({'ok': True, 'findings': [], 'measures': {'computer': {'art_unknown_roles': []}}}) == []

    def run(edit):
        ex = object.__new__(B.FreeProbeExecutor)
        ex.state = type('S', (), {'edit': edit, 'request': ''})()
        return B.FreeProbeExecutor._report(ex, dict(result))
    changed, built_ = run(True), run(False)
    assert changed.passed is False and any('art_role_missing' in f.message and 'dragon' in f.message for f in changed.failures)
    assert built_.passed is True                                          # a normal build: an undecided role is the warning it was


def test_the_change_state_is_marked_as_a_change_and_a_build_state_is_not():
    from omni_prod.game_free import builder as B
    assert B.FreeState(build_id='x').edit is False


def test_an_art_file_that_cannot_be_read_is_a_loud_failure_and_not_empty_kinds():
    import pytest
    from omni_prod.game_free import builder as B
    for bad in ('not json', '{"roles": 5}', '{}'):
        with pytest.raises(ValueError, match='art.json is not readable'):
            B.art_paths({'.omni/art.json': bad})
    assert B.art_paths({})['kinds'] == {}                                   # no file at all: a game without generated art, as before


def test_the_free_probe_step_names_an_unreadable_art_file():
    from omni_prod.game_free import builder as B
    ex = object.__new__(B.FreeProbeExecutor)
    ex._probe, ex._sandbox = None, None
    r = ex.execute(repository={B.CODE_FILE: 'x', B.PAGE_FILE: 'y', B.NOTES_FILE: '{"title": "t", "lang": "en"}', '.omni/art.json': '{broken'}, spec=None)
    assert r.passed is False and 'art.json is not readable' in r.failures[0].message
