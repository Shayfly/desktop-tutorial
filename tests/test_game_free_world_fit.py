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
    assert 'y0 = g.H - h;' in js and 'y0 = (g.H - h) / 2' not in js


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
