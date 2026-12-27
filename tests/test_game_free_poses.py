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
from omni_prod.memory_adapters import MemoryArtifactStore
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

    SIZES = {'1:1': (128, 128), '3:4': (576, 768), '4:3': (768, 576), '2:3': (512, 768), '9:16': (432, 768), '16:9': (768, 432)}

    def __init__(self, answer=None, fail_pose=None, hero_size=None, **kw):
        super().__init__(**kw)
        self.hero_size = hero_size
        self.ratios = []
        self.answer, self.fail_pose = answer, fail_pose

    def __call__(self, req, **kwargs):
        body = json.loads(req.data)
        prompt = body['contents'][0]['parts'][0]['text']
        if 'Turn the person in the attached photo' in prompt and self.hero_size:                 # the cartoon of the owner's photo is asked at 3:4 (game_studio_art)
            self.calls.append({'url': req.full_url, 'body': body})
            return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
                'mimeType': 'image/png', 'data': base64.b64encode(pose_png(self.hero_size)).decode()}}]}}]}).encode())
        if 'only the pose changes' not in prompt:
            return super().__call__(req, **kwargs)
        self.calls.append({'url': req.full_url, 'body': body})
        if self.fail_pose and self.fail_pose in prompt:
            raise OSError('boom')
        ratio = body['generationConfig']['imageConfig']['aspectRatio']
        self.ratios.append(ratio)
        answer = self.answer(prompt) if callable(self.answer) else (self.answer or pose_png(self.SIZES[ratio]))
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


# ---- inside the cap of 40, and the rest of the game keeps its room ----------------------------------------------------------------------------------
def test_a_fifth_pose_is_not_asked_and_the_report_says_why():
    extra = poses('jump', base='other')
    t, art, asked = drawn(sprites=[HERO] + poses(*GA.POSE_SUFFIXES) + extra)
    assert len(asked) == 5 and 'other-jump' not in art.sprites
    assert any(r['role'] == 'other-jump' and 'poses this game has room for' in r['reason'] for r in art.report['failed'])


FILL = GA.MAX_IMAGES - 1 - GA.STAGES - GA.MAX_POSES                                    # 30 at the cap of 40: what a game with one hero and its poses has left


def test_poses_never_push_out_the_enemies_and_items_the_floor_is_kept():
    others = [{'role': f'thing-{i}', 'kind': 'enemy', 'look': f'a small creature number {i}'} for i in range(FILL)]
    assert FILL >= GA.OTHER_FLOOR
    t, art, asked = drawn(sprites=[HERO] + poses(*GA.POSE_SUFFIXES) + others)
    assert len(t.calls) == GA.MAX_IMAGES                                           # 5 backgrounds + hero + 4 poses + 30 others, every one of them asked
    assert all(f'thing-{i}' in art.sprites for i in range(FILL)), art.report['failed']
    assert not art.report['failed']


def test_the_cap_of_forty_still_stops_the_forty_first_picture_with_poses_inside_it():
    others = [{'role': f'thing-{i}', 'kind': 'enemy', 'look': f'a small creature number {i}'} for i in range(FILL + 1)]
    t, art, asked = drawn(sprites=[HERO] + poses(*GA.POSE_SUFFIXES) + others)
    assert len(t.calls) == GA.MAX_IMAGES and f'thing-{FILL}' in art.sprites          # the characters are asked first (PLAN_ORDER): what does not fit is a pose
    assert any('over the cap' in r['reason'] and r['role'].startswith('pilot-') for r in art.report['failed'])


# ---- the model is told about the series only when this build draws art ------------------------------------------------------------------------------
def test_the_note_to_the_model_names_the_series_and_the_floor():
    s = B.FreeState(build_id='b0')
    s.art_plan = type('P', (), {'provider': provider(Transport())})()
    s.art = art_for(s.art_plan.provider)
    note = B._sprite_note(s)['poses']
    assert 'g.poseRole' in note and re.search(rf'up to {GA.MAX_POSES} sprites of kind "pose"', note) and f'at least {GA.OTHER_FLOOR}' in note
    assert 'pose' in B._sprite_note(s)['answer']                                   # the kind is in the list of kinds the model may name


def test_the_note_says_to_give_the_answer_of_poseRole_straight_to_drawSprite_only_when_the_sheets_are_on(monkeypatch):
    s = B.FreeState(build_id='b0')
    s.art_plan = type('P', (), {'provider': provider(Transport())})()
    s.art = art_for(s.art_plan.provider)
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'off')
    off = B._sprite_note(s)['poses']
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'on')
    on = B._sprite_note(s)['poses']
    assert 'straight to g.drawSprite' in on and 'straight to g.drawSprite' not in off
    assert on.startswith(off)                                   # nothing else of the note changes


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
    assert len([c for c in t.calls if 'pose walk' in text(c)]) == 3                                   # walk-a, walk-b and walk-b once more: all three were paid for and count against the cap


# ---- the reviewer's fixes (2026-12-21) ----------------------------------------------------------------------------------------------------------------
def test_the_cartoon_hero_of_a_photo_is_3_to_4_and_its_poses_are_asked_at_its_shape_and_land():
    t = PoseTransport(hero_size=(576, 768))
    p = provider(t)
    art = art_for(p, photo=PHOTO, consent=CONSENT)
    GA.draw_sprites(p, art, build_id='b1', sprites=poses(*GA.POSE_SUFFIXES, base='hero'), reference='off', consent=CONSENT)
    assert t.ratios == ['3:4'] * 4 and not art.report['failed'], (t.ratios, art.report['failed'])
    assert set(art.sprites) == {f'hero-{x}' for x in GA.POSE_SUFFIXES}


def test_pose_ratio_is_the_supported_ratio_nearest_to_the_reference():
    for size, want in (((576, 768), '3:4'), ((128, 128), '1:1'), ((1024, 576), '16:9'), ((500, 740), '2:3')):
        assert GA.pose_ratio(pose_png(size)) == want


def test_poses_that_came_late_in_one_round_are_still_asked_in_the_next_round():
    t = PoseTransport()
    p = provider(t)
    art = art_for(p)
    for r in poses(*GA.POSE_SUFFIXES):
        GA._role(art, r['role'], 'pose', reason='not done within the art budget of this round')              # late: a row of the report, not decided
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses(*GA.POSE_SUFFIXES), reference='off')
    assert {f'pilot-{x}' for x in GA.POSE_SUFFIXES} <= set(art.sprites) and not art.report['failed']


def test_an_enemy_whose_role_ends_in_walk_a_is_not_taken_for_a_pose_of_the_walk():
    t, art, asked = drawn(sprites=[HERO, {'role': 'zombie-walk-a', 'kind': 'enemy', 'look': 'a green zombie'}])
    assert 'zombie-walk-a' in art.sprites and not art.report['failed']
    assert [r['kind'] for r in art.report['roles'] if r['role'] == 'zombie-walk-a'] == ['enemy']


def test_a_game_with_two_heroes_gets_no_pose_series_and_the_enemies_keep_their_ten():
    second = {'role': 'copilot', 'kind': 'hero', 'look': 'a robot copilot'}
    others = [{'role': f'thing-{i}', 'kind': 'enemy', 'look': f'a small creature number {i}'} for i in range(GA.OTHER_FLOOR)]
    t, art, asked = drawn(sprites=[HERO, second] + poses(*GA.POSE_SUFFIXES) + others)
    assert not [c for c in t.calls if 'only the pose changes' in text(c)]                                 # not one pose request: nothing paid
    assert all(f'thing-{i}' in art.sprites for i in range(GA.OTHER_FLOOR)) and len(t.calls) == GA.STAGES + 2 + GA.OTHER_FLOOR
    assert all('2 heroes' in reasons(art)[f'pilot-{x}'] for x in GA.POSE_SUFFIXES), reasons(art)


def test_a_walk_that_does_not_fit_is_not_asked_at_all():
    t = PoseTransport()
    p = provider(t)
    art = art_for(p)
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses('jump', 'action') + poses('jump', base='other'), reference='off')     # three poses asked: one place left
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses('walk-a', 'walk-b'), reference='off')
    assert 'pilot-walk-a' not in art.sprites and 'pilot-walk-b' not in art.sprites
    assert not [c for c in t.calls if 'pose walk' in text(c)]


def test_a_pose_refused_before_any_request_holds_no_slot():
    """Four poses refused by pose_ratio (a hero no Google ratio fits) cost nothing, and the room they were given is still there."""
    t = PoseTransport(hero_size=(256, 768))
    p = provider(t)
    art = art_for(p, photo=PHOTO, consent=CONSENT)
    before = len(t.calls)
    GA.draw_sprites(p, art, build_id='b1', sprites=poses(*GA.POSE_SUFFIXES, base='hero'), reference='off', consent=CONSENT)
    assert len(t.calls) == before and all('no pose is asked' in reasons(art)[f'hero-{x}'] for x in GA.POSE_SUFFIXES)
    assert GA._pose_refusal(art, [], [], {'role': 'hero-jump2', 'kind': 'pose', 'look': 'x y z'}, p, 'b1') is None


def test_a_hero_added_after_the_poses_were_paid_is_under_the_ordinary_cap_with_no_floor():
    """The reviewer's case D, locked as it is: round 1 draws pilot and its poses (walk-b fails after it left, so walk-a goes with it); round 2 adds a second hero and ten enemies.
    The poses stay paid and no pose is asked again; the hero and the enemies are under the cap of 40: 28 of the 30 enemies fit, not 30 (round 1 spent 11: 5 backgrounds, the hero, 4 poses and walk-b asked once more). The promise of the floor is for a game with one hero."""
    t = PoseTransport(fail_pose='pose walk-b')
    p = provider(t)
    art = art_for(p)
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses(*GA.POSE_SUFFIXES), reference='off')
    others = [{'role': f'thing-{i}', 'kind': 'enemy', 'look': f'a small creature number {i}'} for i in range(FILL)]
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO, {'role': 'copilot', 'kind': 'hero', 'look': 'a robot copilot'}] + others, reference='off')
    assert len(t.calls) == GA.MAX_IMAGES and 'copilot' in art.sprites
    assert sum(1 for i in range(FILL) if f'thing-{i}' in art.sprites) == FILL - 2
    assert any('over the cap of 40' in r['reason'] for r in art.report['failed'])


def test_a_pose_belongs_to_a_hero_role_not_to_any_sprite():
    bat = {'role': 'bat', 'kind': 'enemy', 'look': 'a purple bat'}
    assert any('is a pose' in p for p in GA.parse_sprites([HERO, bat] + poses('jump', base='bat'))[1])
    assert GA.parse_sprites([HERO] + poses('jump'))[1] == []
    assert GA.parse_sprites(poses('jump', base='hero'))[1] == []                    # no hero sprite: g.hero() is the hero, its role is 'hero'
    assert any('is a pose' in p for p in GA.parse_sprites(poses('jump', base='kid'))[1])
    assert GA.parse_sprites(poses('jump', base='kid'), heroes=('kid',))[1] == []     # a hero decided in an earlier round


def test_the_consent_text_states_the_facts_not_a_number_of_sends():
    text_ = GA.consent_text(OWNER)
    assert 'The cartoon (not the photo) may be sent to the image provider as the reference of the game' in text_ and 'including the pose series' in text_
    assert f'up to {GA.MAX_IMAGES} pictures per game' in text_
    assert 'The photo itself is sent to make the cartoon hero' in text_                                    # the photo: to make the hero
    assert 'once in the preview (whether or not you approve the cartoon afterwards;' in text_              # game_hero_preview: the preview sends it whether or not the cartoon is approved
    assert 'retrying the same preview does not send it again unless the provider refused or rate-limited that attempt' in text_      # a definite refusal or a 429 clears the journal entry
    assert 'once more in every build that starts without an approved preview' in text_                     # worker_tasks.py: no approved preview, the build sends it again
    assert 'enemies and objects' in text_ and not re.search(r'up to \d+ more times', text_) and 'sent once to the image provider' not in text_


def test_the_connector_keeps_only_the_first_300_characters_so_the_reference_and_the_pose_series_are_in_them():
    """providers/google_image.py stores manifest['reference_consent'] = consent[:300] beside every request whose reference shows a person. Read the REAL record of a pose request."""
    import hashlib
    store = MemoryArtifactStore()
    t = PoseTransport()
    p = provider(t, store=store)
    art = art_for(p, photo=PHOTO, consent=CONSENT)
    GA.draw_sprites(p, art, build_id='b1', sprites=poses('jump', base='hero'), reference='off', consent=CONSENT)
    task = hashlib.sha256((p.name + '\0' + GA.art_prefix('b1') + 'sprite-hero-jump').encode()).hexdigest()
    kept = json.loads(store.get_bytes('provider-results/google-image/' + task + '/manifest.json'))['reference_consent']
    assert len(kept) == 300 and kept == CONSENT[:300]
    assert 'as the reference of the game' in kept and 'pose series' in kept and f'up to {GA.MAX_IMAGES} pictures' in kept


def test_a_retry_of_the_same_preview_sends_the_photo_again_only_after_a_refusal():
    """The basis of the sentence in the consent text, read in the real provider: a preview (one build id per project and photo) that landed is reused; one the provider refused is sent again."""
    import urllib.error

    class RefuseFirst(Transport):
        def __init__(self, refuse):
            super().__init__()
            self.refuse, self.with_photo = refuse, 0

        def __call__(self, req, **kw):
            body = json.loads(req.data)
            if any('inlineData' in x for x in body['contents'][0]['parts']):
                self.with_photo += 1
                if self.refuse and self.with_photo == 1:
                    self.calls.append({'url': req.full_url, 'body': body})
                    raise urllib.error.HTTPError(req.full_url, 400, 'refused', {}, io.BytesIO(b'{"error": {"message": "refused"}}'))
            return super().__call__(req, **kw)
    for refuse, want in ((False, 1), (True, 2)):
        t = RefuseFirst(refuse)
        p = provider(t)
        for _ in range(2):
            try:
                GA.generate(p, build_id='preview-p-x', description='a game', translate=lambda x: x, photo=PHOTO, consent=CONSENT, stages=0)
            except GA.ArtError:
                pass
        assert t.with_photo == want, (refuse, t.with_photo)


def key_input(size, figure=None, ground=(0, 255, 0)):
    im = Image.new('RGB', size, ground)
    if figure:
        ImageDraw.Draw(im).rectangle(figure, fill=(200, 40, 40))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def test_key_pose_refuses_a_picture_that_is_all_green_or_has_no_ground_left():
    ref = pose_png((256, 256))
    with pytest.raises(GA.ArtError, match='not a character on a green ground'):
        GA.key_pose(key_input((256, 256)), ref)                                      # all green: nothing kept
    with pytest.raises(GA.ArtError, match='not a character on a green ground'):
        GA.key_pose(key_input((256, 256), figure=(2, 2, 253, 253)), ref)             # the figure fills the picture: next to nothing cleared


def test_key_pose_keeps_a_picture_to_720_px_tall():
    ref = pose_png((256, 256))
    out = Image.open(io.BytesIO(GA.key_pose(key_input((1600, 1600), figure=(400, 300, 1200, 1300)), ref)))
    assert out.size == (GA.POSE_MAX_SIDE, GA.POSE_MAX_SIDE)


def test_a_floor_that_does_not_fit_the_cap_stops_the_module_from_loading():
    import pathlib
    import types
    src = pathlib.Path(GA.__file__).read_text(encoding='utf-8')
    assert 'OTHER_FLOOR = 10\n' in src
    assert "POSE_SUFFIXES = ('walk-a', 'walk-b', 'jump', 'action')" in src
    for old, new in (('OTHER_FLOOR = 10\n', 'OTHER_FLOOR = 31\n'), ("POSE_SUFFIXES = ('walk-a', 'walk-b', 'jump', 'action')", "POSE_SUFFIXES = tuple(f'p{i}' for i in range(31))")):
        mod = types.ModuleType('omni_prod._floor_probe')
        mod.__package__ = 'omni_prod'
        with pytest.raises(ValueError, match='leave fewer than'):
            exec(compile(src.replace(old, new, 1), 'game_studio_art_probe', 'exec'), mod.__dict__)


def test_the_builder_knows_the_heroes_a_build_already_decided_for_the_poses_of_a_later_round():
    s = B.FreeState(build_id='b0')
    s.art_plan = type('P', (), {'provider': provider(Transport())})()
    s.art = art_for(s.art_plan.provider)
    GA._role(s.art, 'pilot', 'hero', source='google', path='assets/x.png')
    assert B._known_heroes(s) == ('pilot',)
    B._take_sprites(s, {'sprites': poses('jump')})
    assert [x['role'] for x in s.sprites] == ['pilot-jump']


def test_a_pose_that_was_paid_for_and_then_dropped_still_holds_its_slot_in_the_next_round():
    """Round 1 asks walk-a, walk-b (its request fails after it left, so walk-a is dropped with it) and action: three slots of the 40 are spent, one picture is left. Round 2 names
    two more poses: only one fits (the fourth of four), the other is refused before any request: four poses in all (five requests: walk-b is asked once more), never a fifth pose."""
    t = PoseTransport(fail_pose='pose walk-b')
    p = provider(t)
    art = art_for(p)
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses('walk-a', 'walk-b', 'action'), reference='off')
    assert 'pilot-walk-a' not in art.sprites and 'pilot-action' in art.sprites               # walk-a landed, then went with its walk
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses('jump') + poses('jump', base='other'), reference='off')
    assert 'pilot-jump' in art.sprites and 'other-jump' not in art.sprites and 'room for' in reasons(art)['other-jump']
    assert len([c for c in t.calls if 'only the pose changes' in text(c)]) == 5


def test_a_hero_of_a_shape_google_cannot_draw_asks_no_pose_and_pays_nothing():
    t = PoseTransport(hero_size=(256, 768))
    p = provider(t)
    art = art_for(p, photo=PHOTO, consent=CONSENT)
    before = len(t.calls)
    GA.draw_sprites(p, art, build_id='b1', sprites=poses('jump', base='hero'), reference='off', consent=CONSENT)
    assert len(t.calls) == before and 'hero-jump' not in art.sprites and 'no pose is asked' in reasons(art)['hero-jump']


def test_the_heroes_of_an_earlier_round_count_when_a_later_answer_names_only_the_new_one():
    t = PoseTransport()
    p = provider(t)
    art = art_for(p)
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses('jump'), reference='off')
    before = len([c for c in t.calls if 'only the pose changes' in text(c)])
    second = {'role': 'copilot', 'kind': 'hero', 'look': 'a robot copilot'}
    GA.draw_sprites(p, art, build_id='b1', sprites=[second] + poses('jump', base='copilot'), reference='off')          # the answer names only the new hero
    assert 'copilot-jump' not in art.sprites and '2 heroes' in reasons(art)['copilot-jump']
    assert len([c for c in t.calls if 'only the pose changes' in text(c)]) == before                                  # nothing was paid, and no pose was drawn from pilot's picture


def test_the_cartoon_of_the_photo_is_a_hero_so_a_hero_sprite_beside_it_means_no_poses():
    t = PoseTransport()
    p = provider(t)
    art = art_for(p, photo=PHOTO, consent=CONSENT)
    before = len(t.calls)
    GA.draw_sprites(p, art, build_id='b1', sprites=[HERO] + poses('jump'), reference='off', consent=CONSENT)         # round 2: a hero sprite beside g.hero()
    assert len(t.calls) == before and '2 heroes' in reasons(art)['pilot-jump']
