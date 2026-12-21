"""The hero's pose series (owner's account only, 2D): the hero is the standing pose and up to four sprites of kind 'pose' (<hero>-walk-a, -walk-b, -jump,
-action) are the same character in other poses. Same real road as test_game_free_sprites.py: only the HTTP transport (urlopen) is a fake; the Google provider,
its journal, the cap and the builder's note are the real code. No live call, no money: whether Google keeps the character consistent is NOT tested here
(not tested live; the owner sees it in his own build). Mutations: tests/negative_controls/game_free_poses.json."""
import base64
import io
import json
import re

from PIL import Image, ImageDraw

import pytest

from omni_prod import game_studio_art as GA
from omni_prod.game_free import builder as B
from tests.test_game_free_sprites import CONSENT, OWNER, PHOTO, Transport, art_for, provider

def pose_png(size=(128, 128), ground=(0, 255, 0), figure=(200, 40, 40)) -> bytes:
    """What Google is asked for: a character on one flat green ground."""
    im = Image.new('RGB', size, ground)
    ImageDraw.Draw(im).ellipse((size[0] // 4, size[1] // 6, size[0] * 3 // 4, size[1] * 5 // 6), fill=figure)
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


class PoseTransport(Transport):
    """Transport that answers a pose request (opaque, with the hero as reference, on green) with `answer`; `fail_pose` is a substring of the pose prompt whose request raises."""

    def __init__(self, answer=None, fail_pose=None, **kw):
        super().__init__(**kw)
        self.answer, self.fail_pose = answer or pose_png(), fail_pose

    def __call__(self, req, **kwargs):
        body = json.loads(req.data)
        prompt = body['contents'][0]['parts'][0]['text']
        if 'only the pose changes' not in prompt:
            return super().__call__(req, **kwargs)
        self.calls.append({'url': req.full_url, 'body': body})
        if self.fail_pose and self.fail_pose in prompt:
            raise OSError('boom')
        answer = self.answer(prompt) if callable(self.answer) else self.answer
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(answer).decode()}}]}}]}).encode())


HERO = {'role': 'pilot', 'kind': 'hero', 'look': 'a girl pilot in an orange suit'}


def poses(*suffixes, base='pilot'):
    return [{'role': f'{base}-{x}', 'kind': 'pose', 'look': f'the pilot, pose {x}'} for x in suffixes]


def refs(call):
    return [p['inlineData'] for p in call['body']['contents'][0]['parts'] if 'inlineData' in p]


def text(call):
    return call['body']['contents'][0]['parts'][0]['text']


def drawn(mode='off', sprites=None, t=None):
    t = t or PoseTransport()
    p = provider(t)                                                                # ONE provider (one journal) for the backgrounds and the sprites, as the worker has
    art = art_for(p)
    first = len(t.calls)
    GA.draw_sprites(p, art, build_id='b1', sprites=sprites if sprites is not None else [HERO] + poses(*GA.POSE_SUFFIXES), reference=mode)
    return t, art, t.calls[first:]


# ---- what the model may name -------------------------------------------------------------------------------------------------------------------------
def test_a_pose_role_is_the_hero_role_and_one_of_the_four_suffixes():
    ok, problems = GA.parse_sprites([HERO] + poses(*GA.POSE_SUFFIXES))
    assert problems == [] and len(ok) == 5
    _, problems = GA.parse_sprites(poses('run') + poses('walk-a', base='')[:0] + [{'role': 'jump', 'kind': 'pose', 'look': 'a jump pose'}])
    assert len(problems) == 2 and all('is a pose' in p for p in problems), problems


def test_more_than_four_poses_is_a_problem_of_the_answer():
    five = poses(*GA.POSE_SUFFIXES) + poses('jump', base='other')
    assert any(f'more than {GA.MAX_POSES} poses' in p for p in GA.parse_sprites([HERO] + five)[1])


def test_the_floor_for_the_rest_of_the_game_is_a_constant_that_fits_the_cap():
    assert GA.MAX_POSES == 4 and GA.OTHER_FLOOR == 10
    assert 1 + GA.STAGES + GA.MAX_POSES + GA.OTHER_FLOOR <= GA.MAX_IMAGES


# ---- the same character: the hero is the reference of every pose -----------------------------------------------------------------------------------
def test_every_pose_is_asked_with_the_hero_picture_as_reference_even_with_the_reference_mode_off():
    t, art, asked = drawn(mode='off')
    hero, rest = asked[0], asked[1:]
    assert len(rest) == 4 and refs(hero) == []                                     # the hero is the first picture and has no reference to match
    for call in rest:
        r = refs(call)
        assert len(r) == 1 and base64.b64decode(r[0]['data']) == art.files[art.sprites['pilot']][0]
        assert 'the SAME character' in text(call) and 'only the pose changes' in text(call)
    assert set(art.sprites) == {'pilot'} | {f'pilot-{x}' for x in GA.POSE_SUFFIXES}


def test_a_pose_is_asked_after_the_hero_has_landed_and_the_other_kinds_are_not_given_a_reference_with_the_mode_off():
    rock = {'role': 'rock', 'kind': 'obstacle', 'look': 'a grey rock'}
    t, art, asked = drawn(mode='off', sprites=[HERO, rock] + poses('jump'))
    assert 'hero' in text(asked[0]) and refs(asked[0]) == []
    by_role = {('jump' if 'pose jump' in text(c) else 'rock'): c for c in asked[1:]}
    assert len(refs(by_role['jump'])) == 1 and refs(by_role['rock']) == []         # the pose gets the hero; main's rule for the others is unchanged


def test_every_prompt_of_the_series_starts_with_the_games_one_style_anchor():
    t, art, asked = drawn()
    assert len({text(c).split('\n')[0] for c in asked}) == 1 and text(asked[0]).startswith('Art style for every picture of this game')


def test_a_pose_without_a_hero_picture_is_not_asked_and_the_report_says_why():
    t, art, asked = drawn(sprites=poses('jump'), t=Transport())
    assert asked == [] and art.sprites == {}
    why = [r for r in art.report['failed'] if r['role'] == 'pilot-jump']
    assert why and 'no hero picture to match' in why[0]['reason'], art.report['failed']


def test_with_the_hero_cartoon_of_a_photo_the_poses_follow_that_hero_and_the_person_gate_stays_on():
    t = PoseTransport()
    p = provider(t)
    art = art_for(p, photo=PHOTO, consent=CONSENT)
    assert art.hero                                                                # the cartoon of the owner's photo (green) is the reference when no hero sprite exists
    GA.draw_sprites(p, art, build_id='b1', sprites=poses('jump'), reference='off', consent=CONSENT)
    call = t.calls[-1]
    assert len(refs(call)) == 1 and base64.b64decode(refs(call)[0]['data']) == art.files[art.hero][0]


# ---- inside the cap of 20, and the rest of the game keeps its room ----------------------------------------------------------------------------------
def test_a_fifth_pose_is_not_asked_and_the_report_says_why():
    extra = poses('jump', base='other')
    t, art, asked = drawn(sprites=[HERO] + poses(*GA.POSE_SUFFIXES) + extra)
    assert len(asked) == 5 and 'other-jump' not in art.sprites
    assert any(r['role'] == 'other-jump' and f'over the {GA.MAX_POSES} poses' in r['reason'] for r in art.report['failed'])


def test_poses_never_push_out_the_enemies_and_items_the_floor_is_kept():
    others = [{'role': f'thing-{i}', 'kind': 'enemy', 'look': f'a small creature number {i}'} for i in range(GA.OTHER_FLOOR)]
    t, art, asked = drawn(sprites=[HERO] + poses(*GA.POSE_SUFFIXES) + others)
    assert len(t.calls) == GA.MAX_IMAGES                                           # 5 backgrounds + hero + 4 poses + 10 others, every one of them asked
    assert all(f'thing-{i}' in art.sprites for i in range(GA.OTHER_FLOOR)), art.report['failed']
    assert not art.report['failed']


def test_the_cap_of_twenty_still_stops_the_twenty_first_picture_with_poses_inside_it():
    others = [{'role': f'thing-{i}', 'kind': 'enemy', 'look': f'a small creature number {i}'} for i in range(GA.OTHER_FLOOR + 1)]
    t, art, asked = drawn(sprites=[HERO] + poses(*GA.POSE_SUFFIXES) + others)
    assert len(t.calls) == GA.MAX_IMAGES and f'thing-{GA.OTHER_FLOOR}' not in art.sprites
    assert any('over the cap' in r['reason'] for r in art.report['failed'])


# ---- the model is told about the series only when this build draws art ------------------------------------------------------------------------------
def test_the_note_to_the_model_names_the_series_and_the_floor():
    s = B.FreeState(build_id='b0')
    s.art_plan = type('P', (), {'provider': provider(Transport())})()
    s.art = art_for(s.art_plan.provider)
    note = B._sprite_note(s)['poses']
    assert 'g.poseRole' in note and re.search(rf'up to {GA.MAX_POSES} sprites of kind "pose"', note) and f'at least {GA.OTHER_FLOOR}' in note
    assert 'pose' in B._sprite_note(s)['answer']                                   # the kind is in the list of kinds the model may name


def test_a_build_without_an_art_plan_is_the_same_as_on_main_the_model_hears_nothing_of_poses_and_no_account_but_the_owners_has_a_plan():
    s = B.FreeState(build_id='b0')
    out = B._user(s, {'customer_request': 'a game'})
    assert 'sprite_art' not in out and 'pose' not in str(out)
    on = {'OMNI_GAME_FREE_ART': 'owner'}
    assert GA.art_enabled(OWNER, on) is True and GA.art_enabled('usr_someone_else', on) is False and GA.art_enabled(OWNER, {}) is False


# ---- a pose is drawn on green and keyed here; every failure closes to the game's own code, with its reason (coordinator 2026-12-21) ------------------
def reasons(art):
    return {r['role']: r['reason'] for r in art.report['failed']}


def test_a_pose_is_asked_on_flat_green_not_as_a_transparent_picture_and_lands_as_a_keyed_png():
    t, art, asked = drawn(sprites=[HERO] + poses('jump'))
    pose = asked[-1]
    assert pose['body']['generationConfig']['imageConfig'].get('background') != 'TRANSPARENT' and '#00ff00' in text(pose)
    data, mime = art.files[art.sprites['pilot-jump']]
    im = Image.open(io.BytesIO(data)).convert('RGBA')
    assert mime == 'image/png' and im.getpixel((0, 0))[3] == 0 and im.getpixel((im.width // 2, im.height // 2))[3] == 255     # the ground is cleared, the character is kept


def test_a_pose_that_comes_back_with_no_green_ground_falls_back_to_the_code():
    t, art, asked = drawn(sprites=[HERO] + poses('jump'), t=PoseTransport(answer=pose_png(ground=(255, 255, 255))))
    assert 'pilot-jump' not in art.sprites and 'no flat green background' in reasons(art)['pilot-jump']


def test_a_pose_of_another_shape_than_the_hero_falls_back_to_the_code():
    t, art, asked = drawn(sprites=[HERO] + poses('jump'), t=PoseTransport(answer=pose_png(size=(160, 90))))
    assert 'pilot-jump' not in art.sprites and 'not the same shape' in reasons(art)['pilot-jump']


def test_a_pose_whose_request_fails_falls_back_to_the_code_and_the_build_goes_on():
    t, art, asked = drawn(sprites=[HERO] + poses('jump', 'action'), t=PoseTransport(fail_pose='pose jump'))
    assert 'pilot-jump' not in art.sprites and 'OSError' in reasons(art)['pilot-jump'] and 'pilot-action' in art.sprites


def test_when_one_picture_of_the_walk_fails_the_whole_walk_is_drawn_in_code_and_the_other_poses_stay():
    t, art, asked = drawn(t=PoseTransport(fail_pose='pose walk-b'))
    assert 'pilot-walk-a' not in art.sprites and 'pilot-walk-b' not in art.sprites
    assert 'walk partner' in reasons(art)['pilot-walk-a'] and 'OSError' in reasons(art)['pilot-walk-b']
    assert {'pilot', 'pilot-jump', 'pilot-action'} <= set(art.sprites)
    assert not any(i['role'] == 'pilot-walk-a' for i in art.report['images']) and not any('walk-a' in p for p in art.files)
    rows = {r['role']: r for r in art.report['roles']}
    assert rows['pilot-walk-a']['source'] == 'fallback'
    assert len([c for c in t.calls if 'pose walk' in text(c)]) == 2                                   # both were paid for; they still count against the cap
