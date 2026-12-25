"""Step 1 of the owner's order of 2026-12-21 ("let Google build everything"): the walkway inside each stage background and its declared band, the planner that cuts a plan over
MAX_IMAGES (the hero, the backgrounds, enemies, bosses, items, objects, then poses, at least two), the one retry and the loud stop when Google cannot draw a picture, and the rule
the model is told. Same real road as test_game_free_sprites.py (only the HTTP transport is a fake). No live call. Mutations: tests/negative_controls/game_free_world_art.json.
Not tested here: that Google really draws the walkway in the band (the band is declared by the request, not measured), and a real build."""
import json
import types

import pytest

from omni_prod import game_studio_art as GA
from omni_prod.game_free import builder as B
from tests.test_game_free_sprites import GAME, SPRITES, Gateway, Transport, answer, built, provider, sprites


def named(kind, n, start=0):
    return [{'role': f'{kind}-{i}', 'kind': kind, 'look': f'a {kind} number {i}'} for i in range(start, start + n)]


def poses(*suffixes):
    return [{'role': f'pilot-{s}', 'kind': 'pose', 'look': f'pilot {s}'} for s in suffixes]




def test_the_stage_prompt_asks_for_one_clear_walkway_in_the_lower_band():
    prompt = GA.stage_prompt('a street brawler', 2, 5)
    assert 'ONE continuous, flat, empty walkway' in prompt and 'from 67% to 95%' in prompt and 'NOTHING standing on it' in prompt
    assert 'a clear empty area at the bottom' not in prompt


def test_the_art_file_declares_the_band_of_every_stage_and_says_it_was_not_measured():
    t = Transport()
    s, _, files = built(t)
    art = json.loads(files['.omni/art.json'])
    assert len(art['stages']) == GA.STAGES
    assert all(x['walk_top'] == GA.WALK_TOP and x['walk_bottom'] == GA.WALK_BOTTOM and 'not measured' in x['walk_basis'] for x in art['stages'])
    assert 0 < GA.WALK_TOP < GA.WALK_BOTTOM <= 1


def test_a_plan_over_the_cap_is_cut_in_the_owners_order_and_the_cut_roles_are_reported():
    plan = named('prop', 25) + poses('walk-a', 'walk-b', 'jump', 'action') + named('collectible', 3) + named('boss', 1) + named('enemy', 5) + [{'role': 'pilot', 'kind': 'hero', 'look': 'a pilot'}]
    kept, dropped = GA.prioritise(plan, stages=5)
    room = GA.MAX_IMAGES - 5                                                           # the cap (40, the owner 2026-12-21) minus the five backgrounds
    assert GA.MAX_IMAGES == 40 and len(kept) == room == 35 and len(dropped) == len(plan) - room
    roles = {x['role'] for x in kept}
    assert 'pilot' in roles and {f'enemy-{i}' for i in range(5)} <= roles and 'boss-0' in roles and {f'collectible-{i}' for i in range(3)} <= roles
    assert {'pilot-walk-a', 'pilot-walk-b'} <= roles                                   # at least two poses survive
    assert all(d['kind'] in ('prop', 'pose') and 'not asked, not drawn in code' in d['reason'] for d in dropped)
    assert {d['role'] for d in dropped} == {'prop-23', 'prop-24', 'pilot-jump', 'pilot-action'}


def test_poses_get_at_least_two_even_when_the_world_alone_would_fill_the_budget():
    plan = [{'role': 'pilot', 'kind': 'hero', 'look': 'a pilot'}] + named('enemy', 40) + poses('walk-a', 'walk-b', 'jump', 'action')
    kept, dropped = GA.prioritise(plan, stages=5)
    assert [x['role'] for x in kept if x['kind'] == 'pose'] == ['pilot-walk-a', 'pilot-walk-b']
    assert sum(1 for x in kept if x['kind'] == 'enemy') == 32 and len(kept) == GA.MAX_IMAGES - 5
    assert {d['role'] for d in dropped if d['kind'] == 'pose'} == {'pilot-jump', 'pilot-action'}


def test_a_plan_inside_the_budget_loses_nothing_and_the_cartoon_hero_takes_a_slot():
    plan = named('enemy', 3) + poses('walk-a', 'walk-b')
    assert GA.prioritise(plan, stages=5) == (plan, [])
    kept, dropped = GA.prioritise(named('enemy', GA.MAX_IMAGES - 5), stages=5, hero_given=True)
    assert len(kept) == GA.MAX_IMAGES - 6 and len(dropped) == 1


def test_a_plan_over_the_cap_is_not_sent_back_to_the_model_any_more_but_an_absurd_one_still_is():
    raw = [{'role': f'thing-{i}', 'kind': 'enemy', 'look': 'a thing'} for i in range(45)]
    assert GA.parse_sprites(raw, plan=True)[1] == []
    assert any(f'at most {GA.MAX_IMAGES}' in p for p in GA.parse_sprites(raw)[1])                      # without plan=True: as before
    assert any(f'at most {3 * GA.MAX_IMAGES}' in p for p in GA.parse_sprites(raw * 3, plan=True)[1])


def test_the_builder_cuts_the_plan_and_tells_the_model_what_was_dropped_and_not_to_draw_it():
    t = Transport()
    s, gw, _ = built(t, answers=[answer(sprites_=SPRITES + sprites(GA.MAX_IMAGES - 2))])
    assert len(s.sprites) == GA.MAX_IMAGES - 5 and len(s.dropped) == len(SPRITES) + GA.MAX_IMAGES - 2 - (GA.MAX_IMAGES - 5)
    gw.answers = [answer()]
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])
    note = json.loads(gw.calls[-1]['user'])['sprite_art']
    assert [d['role'] for d in note['dropped']] == [d['role'] for d in s.dropped] and 'do not draw them in any way' in note['dropped_rule']
    rows = {r['role']: r for r in B.art_file(s)['roles']}
    assert rows['rock']['source'] == 'fallback'          # GAME still draws 'rock' in code, and the repair answer named it again: a fallback, never hidden
    assert all(rows[d['role']]['source'] == 'dropped' for d in s.dropped if d['role'] != 'rock')
    assert B.art_file(s)['dropped'] == sorted(d['role'] for d in s.dropped if d['role'] != 'rock')


def test_a_dropped_role_the_code_still_draws_is_listed_as_a_fallback_with_the_reason():
    t = Transport()
    last = GA.MAX_IMAGES - 3                                                            # the last role named: the planner cuts it
    code = GAME + f" g.drawSprite(c, 'thing-{last}', 1, 1, 1, {{}}, function (c) {{}});"
    s, _, _ = built(t, answers=[answer(code=code, sprites_=SPRITES + sprites(GA.MAX_IMAGES - 2))])
    assert f'thing-{last}' in {d['role'] for d in s.dropped}
    art = B.art_file(s)
    row = [r for r in art['roles'] if r['role'] == f'thing-{last}'][0]
    assert row['source'] == 'fallback' and 'still draws it' in row['reason'] and f'thing-{last}' in art['fallbacks']


def test_the_model_is_told_that_generated_art_is_the_whole_world_and_that_the_ground_is_in_the_background():
    t = Transport()
    _, gw, _ = built(t)
    note = json.loads(gw.calls[0]['user'])['sprite_art']
    assert 'Do NOT draw the ground, a wall, a post, a pillar' in note['world_rule'] and '67% to 95%' in note['world_rule']
    assert 'dropped' not in note and 'hero, the 5 backgrounds' in note['priority']


def test_with_the_flag_off_the_model_hears_none_of_it():
    _, gw, files = built(Transport(), plan=False)
    assert set(json.loads(gw.calls[0]['user'])) == {'customer_request'} and '.omni/art.json' not in files


# ---- Google fails ---------------------------------------------------------------------------------------------------------------------------------------
class Ask:
    """A provider-less `_ask`: answers from a list of outcomes (an Exception is raised, else returned) and counts the calls."""
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def __call__(self, provider, **kw):
        self.calls += 1
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def test_a_provider_that_drew_nothing_gets_one_more_try_and_then_fails_naming_both(monkeypatch):
    ask = Ask([GA.ArtError('the image provider ended sprite-bat as FAILED'), (b'png', 'image/png')])
    monkeypatch.setattr(GA, '_ask', ask)
    assert GA._ask_retry(object(), role='sprite-bat') == (b'png', 'image/png') and ask.calls == 2
    ask = Ask([GA.ArtError('the image provider returned no picture for stage-1'), GA.ArtError('the image provider ended stage-1 as FAILED')])
    monkeypatch.setattr(GA, '_ask', ask)
    with pytest.raises(GA.ArtError, match='after one retry'):
        GA._ask_retry(object(), role='stage-1')
    assert ask.calls == 2


def test_an_unknown_outcome_and_a_refusal_before_any_request_are_never_sent_twice(monkeypatch):
    for exc in (OSError('Google image request did not complete: whether it was charged is unknown'), GA.ArtError('stage-1 refused before any request: no price')):
        ask = Ask([exc, (b'x', 'image/png')])
        monkeypatch.setattr(GA, '_ask', ask)
        with pytest.raises(type(exc)):
            GA._ask_retry(object(), role='stage-1')
        assert ask.calls == 1


def state_with(failed):
    s = B.FreeState(build_id='b1', art_plan=GA.ArtPlan(object(), lambda x: x))
    s.art = GA.ArtResult(report={'failed': failed, 'images': [], 'roles': []})
    return s


def test_a_picture_google_could_not_draw_stops_the_build_loudly_and_draws_nothing_in_code():
    with pytest.raises(B.GameArtFailed) as stopped:
        B._stop_on_art_failure(state_with([{'role': 'stage-2', 'reason': 'ArtError: ended as FAILED', 'asked': True}, {'role': 'bat', 'kind': 'enemy', 'reason': 'x', 'asked': True}]))
    assert stopped.value.roles == ['stage-2', 'bat'] and 'nothing was drawn in code instead' in str(stopped.value)


def test_a_pose_a_cut_role_and_a_role_over_the_cap_do_not_stop_the_build():
    B._stop_on_art_failure(state_with([{'role': 'pilot-jump', 'kind': 'pose', 'reason': 'not keyed', 'asked': True},
                                       {'role': 'x', 'reason': 'over the cap of 20 generated pictures per game: not asked'}]))
    B._stop_on_art_failure(B.FreeState(build_id='b1'))                                  # no art plan (the flag off): nothing is checked


def test_a_stopped_build_has_the_customer_message_of_a_part_that_could_not_be_prepared_and_a_retry():
    from omni_prod.worker_tasks import failure_code
    assert failure_code(B.GameArtFailed(['stage-1'], ['boom'])) == 'capability_gate_failed'


def test_the_generate_step_stops_before_the_model_is_asked_when_the_art_failed():
    class Down:
        name = 'down'

        def quote(self, req):
            raise OSError('down')
    s = B.FreeState(build_id='b1', art_plan=GA.ArtPlan(Down(), lambda x: x))
    s.request = 'a game'
    gw = Gateway([answer()])
    with pytest.raises(B.GameArtFailed):
        B.FreeGenerator(gw, s).generate(None)
    assert gw.calls == []


def test_the_money_cap_lets_forty_pictures_through_and_is_not_raised_past_the_owners_order():
    """An ESTIMATE, from the constants in code: 40 x 0.0336 USD (the worker's approved picture price) = 1.344 USD. The owner 2026-12-21: 40 pictures, so MAX_BUILD_USD is 1.50
    (it was 1.00, which would have cut the 30th). MAX_IMAGE_USD (0.20 a picture) is untouched."""
    price = GA.Decimal('0.0336')
    assert GA.MAX_BUILD_USD == GA.Decimal('1.50') and price * GA.MAX_IMAGES <= GA.MAX_BUILD_USD
    assert GA.MAX_BUILD_USD < price * (GA.MAX_IMAGES + 20)                          # not raised beyond what 40 needs, with a margin of a few pictures
    assert GA.MAX_IMAGE_USD == GA.Decimal('0.20') and price <= GA.MAX_IMAGE_USD


def test_a_pose_that_failed_does_not_stop_the_build_and_is_recorded_as_a_role_dropped_with_its_reason():
    s = state_with([{'role': 'pilot-jump', 'kind': 'pose', 'reason': 'ArtError: the image provider returned no picture (after one retry)', 'asked': True}])
    s.art.report['roles'] = [{'role': 'pilot-jump', 'kind': 'pose', 'source': 'fallback', 'reason': 'ArtError: the image provider returned no picture (after one retry)', 'quoted_usd': None, 'path': None}]
    B._stop_on_art_failure(s)                                                          # no raise: g.poseRole shows the standing hero
    art = B.art_file(s)
    row = [r for r in art['roles'] if r['role'] == 'pilot-jump'][0]
    assert row['source'] == 'dropped' and row['reason'].startswith('role dropped: ') and 'no picture' in row['reason']
    assert art['dropped'] == ['pilot-jump'] and art['fallbacks'] == []                 # never listed as drawn in code


# ---- the retry on the REAL _ask, with the real exceptions and texts of the Google connector (the review of #876, S1) -----------------------------------------
class GoogleSays:
    """A provider that quotes and then fails submit with what omni_prod/providers/google_image.py really raises (GoogleImageRefused(...).as_capability_error())."""
    name = 'google-image'

    def __init__(self, *errors):
        self.errors, self.submits = list(errors), 0

    def quote(self, req):
        return types.SimpleNamespace(pricing_version='google:1', maximum_cost_usd='0.0336')

    def submit(self, req, idempotency_key):
        self.submits += 1
        raise self.errors.pop(0)


def ask_with(provider):
    return GA._ask_retry(provider, build_id='b1', role='sprite-bat', purpose='p', prompt='a bat', ratio='1:1', note={}, spend={'quoted': GA.Decimal('0')}, shows_person=False)


def definite(message):
    from omni_prod.providers.google_image import GoogleImageRefused
    return GoogleImageRefused(message, definite=True).as_capability_error()


def test_a_google_that_drew_nothing_and_charged_nothing_is_asked_once_more_on_the_real_connector_errors():
    class Second(GoogleSays):
        def submit(self, req, idempotency_key):
            self.submits += 1
            if self.errors:
                raise self.errors.pop(0)
            return 'handle'
        def poll(self, handle):
            return types.SimpleNamespace(status='SUCCEEDED')
        def collect(self, handle):
            return types.SimpleNamespace(payloads=[types.SimpleNamespace(data=b'png', mime_type='image/png')])
    for message in ('Google returned no image: it stopped with finishReason (NO_IMAGE)', 'Google refused the image request (HTTP 400)'):
        p = Second(definite(message))
        assert ask_with(p) == (b'png', 'image/png') and p.submits == 2
    p = GoogleSays(definite('Google returned no image'), definite('Google refused the image request (HTTP 400)'))
    with pytest.raises(GA.ArtError, match='after one retry'):
        ask_with(p)
    assert p.submits == 2


def test_an_unknown_outcome_and_a_picture_that_is_not_transparent_are_asked_once_more_and_never_a_third_time(monkeypatch):
    monkeypatch.setattr(GA, 'UNKNOWN_PAUSE_S', 0.0)
    from omni_prod.providers.google_image import GoogleImageNotTransparent, GoogleImageRefused
    for exc in (GoogleImageRefused('Google image request failed (HTTP 503); whether it was charged is unknown', definite=False).as_capability_error(),
                GoogleImageNotTransparent('Google answered a transparent request of m with an image that is not transparent (image/png: x)').as_capability_error()):
        p = GoogleSays(exc, exc, exc)
        with pytest.raises(GA.ArtError, match='after one retry'):
            ask_with(p)
        assert p.submits == 2


# ---- the loud stop of a sprite that failed, in the generate step and in a repair round (the review of #876, S2) -------------------------------------------------
def test_a_sprite_google_could_not_draw_stops_the_generate_step_after_the_model_answered():
    t = Transport(fail_on={GA.STAGES + 2, GA.STAGES + 3})                               # the 'rock' request and its one new ask: 5 backgrounds, the pilot, then the rock twice
    with pytest.raises(B.GameArtFailed) as stopped:
        built(t)
    assert stopped.value.roles == ['rock'] and 'nothing was drawn in code instead' in str(stopped.value)


def test_a_sprite_google_could_not_draw_stops_a_repair_round_too():
    t = Transport(fail_on={GA.STAGES + 3, GA.STAGES + 4})                               # round 1 asked 5 backgrounds, pilot and rock: the next two requests are the new 'bat'
    s, gw, _ = built(t)
    gw.answers = [answer(sprites_=SPRITES + [{'role': 'bat', 'kind': 'enemy', 'look': 'a small bat'}])]
    with pytest.raises(B.GameArtFailed) as stopped:
        B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])
    assert stopped.value.roles == ['bat']


def test_a_crash_of_the_sprite_step_itself_is_a_failure_that_stops_the_build(monkeypatch):
    monkeypatch.setattr(GA, 'run_sprites', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('the step itself broke')))
    with pytest.raises(B.GameArtFailed) as stopped:
        built(Transport())
    assert set(stopped.value.roles) == {'pilot', 'rock'} and 'the step itself broke' in str(stopped.value)


# ---- the cap holds across rounds: a repair round cannot draw a picture in code either (the review of #876, S3) ---------------------------------------------------
def test_a_repair_round_that_asks_for_roles_past_the_cap_has_them_dropped_and_the_model_told_not_a_fallback_row():
    t = Transport()
    s, gw, _ = built(t, answers=[answer(sprites_=SPRITES + sprites(GA.MAX_IMAGES - GA.STAGES - len(SPRITES)))])        # round 1 fills every slot: 5 backgrounds + 35 sprites
    assert len(t.calls) == GA.MAX_IMAGES and not s.dropped
    new = [{'role': f'newbat-{i}', 'kind': 'enemy', 'look': 'a new bat'} for i in range(5)]
    gw.answers = [answer(code=GAME + ' ' + ' '.join(f"g.drawSprite(c, 'newbat-{i}', 1, 1, 1, {{}}, function (c) {{}});" for i in range(5)), sprites_=SPRITES + new)]
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])           # no GameArtFailed: a cut role is not a failure
    assert len(t.calls) == GA.MAX_IMAGES                                                                                 # nothing more was asked
    assert [d['role'] for d in s.dropped] == [f'newbat-{i}' for i in range(5)]
    rows = {r['role']: r for r in B.art_rows(s)}
    assert all(rows[f'newbat-{i}']['source'] == 'fallback' and 'dropped by the planner' in rows[f'newbat-{i}']['reason'] for i in range(5))      # the code still draws them: said as such
    gw.answers = [answer()]
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])
    note = json.loads(gw.calls[-1]['user'])['sprite_art']
    assert [d['role'] for d in note['dropped']] == [f'newbat-{i}' for i in range(5)] and 'do not draw them in any way' in note['dropped_rule']
