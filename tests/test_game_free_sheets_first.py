"""SHEETS FIRST (owner 2026-12-22): with OMNI_GAME_SHEETS=on the hero's walk and action sheets are asked BEFORE the pose pictures they replace; <hero>-walk-a, -walk-b and -action are
bought only for a sheet that DEFINITELY failed. An unknown result (the request may have left and been paid) or a request still in the air is not a failure and buys nothing. The jump pose has
no sheet and stays one picture. Caps unchanged (40 pictures, 1.50 USD). Flag off = the very requests main sends. No live Google call: the provider is the real connector over a fake transport,
every picture is made by PIL. NOT tested here: what Google really draws. The cost table of the PR body is printed by `cost_table()` below (run it with -s).
Mutations: tests/negative_controls/game_free_sheets_first.json."""
import json

import pytest

from omni_prod import game_studio_art as GA
from tests.test_game_free_poses import HERO, PoseTransport, poses
from tests.test_game_free_sheets import GOOD, sheet_png
from tests.test_game_free_sprites import art_for, provider

PRICE = 0.0336                                                       # what the fake connector's quote says for one picture (the connector's real price list)
BAD = sheet_png([(30, 20, 70, 90), None, (30, 20, 70, 90), (30, 20, 70, 90)])      # an empty cell: key_sheet throws the sheet away whole = a DEFINITE failure
HEROES = [HERO, {'role': 'rival', 'kind': 'hero', 'look': 'a boy in a green coat'}, {'role': 'scout', 'kind': 'hero', 'look': 'a girl in a red cap'}]


class SheetFirstTransport(PoseTransport):
    """PoseTransport + animation sheets: `sheets` maps an action ('walk', 'action') to 'ok' | 'bad' (a sheet key_sheet refuses: definite) | 'unknown' (the request breaks: nobody knows)."""

    def __init__(self, sheets=None, **kw):
        super().__init__(**kw)
        self.sheets, self.sheet_calls = sheets or {}, []

    def __call__(self, req, **kwargs):
        body = json.loads(req.data)
        prompt = body['contents'][0]['parts'][0]['text']
        if 'A character animation sheet for this game' not in prompt:
            return super().__call__(req, **kwargs)
        self.calls.append({'url': req.full_url, 'body': body})
        action = 'walk' if 'mid-stride' in prompt else 'action'
        self.sheet_calls.append(action)
        mode = self.sheets.get(action, 'ok')
        if mode == 'unknown':
            raise OSError('boom')
        import base64
        import io
        data = GOOD if mode == 'ok' else BAD
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(data).decode()}}]}}]}).encode())


def pose_calls(t):
    return [c['body']['contents'][0]['parts'][0]['text'] for c in t.calls if 'only the pose changes' in c['body']['contents'][0]['parts'][0]['text']]


def pose_roles(t):
    return sorted(s for s in GA.POSE_SUFFIXES if any(f'pose {s}' in p for p in pose_calls(t)))


def run(monkeypatch, sheets=None, mode='on', heroes=1, extra=None, t=None, p=None, art=None, sprites=None):
    if mode is None:
        monkeypatch.delenv('OMNI_GAME_SHEETS', raising=False)
    else:
        monkeypatch.setenv('OMNI_GAME_SHEETS', mode)
    t = t or SheetFirstTransport(sheets)
    p = p or provider(t)
    art = art or art_for(p)
    start = len(t.calls)
    named = sprites if sprites is not None else HEROES[:heroes] + poses(*GA.POSE_SUFFIXES)
    GA.run_sprites(GA.ArtPlan(p, lambda x: x), art, build_id='b1', sprites=named)
    return t, art, p, t.calls[start:]


def n_pictures(t, start=0):
    """Requests that cost a picture, counted without the hero's and the backgrounds' (the table counts what the sprites step buys)."""
    return len([c for c in t.calls if c['body']['generationConfig']['imageConfig'].get('background') == 'TRANSPARENT' or 'only the pose changes' in c['body']['contents'][0]['parts'][0]['text']
                or 'A character animation sheet' in c['body']['contents'][0]['parts'][0]['text']])


# ---- rule 1: the sheets are asked first, the poses only when the matching sheet failed ---------------------------------------------------------------------------
def test_both_sheets_drawn_buys_only_the_jump_pose(monkeypatch):
    t, art, _, _ = run(monkeypatch)
    assert sorted(art.sheets['pilot']) == ['action', 'walk'] and pose_roles(t) == ['jump']
    assert sorted(t.sheet_calls) == ['action', 'walk']


def order(asked):
    out = []
    for c in asked:
        text = c['body']['contents'][0]['parts'][0]['text']
        if 'A character animation sheet' in text:
            out.append('sheet-walk' if 'mid-stride' in text else 'sheet-action')
        elif 'only the pose changes' in text:
            out.append('pose-' + next(x for x in GA.POSE_SUFFIXES if f'pose {x}' in text))
    return out


def test_the_walk_and_action_poses_are_asked_only_after_both_sheets_and_only_for_the_sheet_that_failed(monkeypatch):
    _, _, _, asked = run(monkeypatch, sheets={'walk': 'bad'})
    seq = order(asked)
    assert seq[0] == 'pose-jump' and sorted(seq[1:3]) == ['sheet-action', 'sheet-walk']             # jump is no sheet's pose: it goes with the first batch
    assert sorted(seq[3:]) == ['pose-walk-a', 'pose-walk-b'] and len(seq) == 5                       # the walk sheet failed: the walk series, nothing for the action


def test_a_failed_action_sheet_buys_only_the_action_pose(monkeypatch):
    t, art, _, _ = run(monkeypatch, sheets={'action': 'bad'})
    assert pose_roles(t) == ['action', 'jump'] and sorted(art.sheets['pilot']) == ['walk'] and ('pilot', 'action') in art.sheet_failed


def test_both_sheets_failed_buys_the_whole_series_as_main_does(monkeypatch):
    t, art, _, _ = run(monkeypatch, sheets={'walk': 'bad', 'action': 'bad'})
    assert pose_roles(t) == ['action', 'jump', 'walk-a', 'walk-b'] and art.sheets == {}


def test_a_sheet_that_google_definitely_refused_is_failed_and_its_poses_are_bought(monkeypatch):
    from tests.test_game_free_sheets import SheetSays
    from tests.test_game_free_world_art import definite
    art = GA.ArtResult(english='a game', report={'roles': [{'role': 'pilot', 'kind': 'hero', 'source': 'google'}]})
    from tests.test_game_free_sheets import sprite_file
    art.files['assets/x.png'], art.sprites['pilot'] = (sprite_file(), 'image/png'), 'assets/x.png'
    nothing = definite('Google returned no image: it stopped with finishReason (NO_IMAGE)')
    GA.draw_sheets(SheetSays(nothing, nothing, GOOD), art, build_id='b1', parallel=1)
    assert art.sheet_failed == {('pilot', 'walk')} and sorted(art.sheets['pilot']) == ['action']


# ---- rule 1b: unknown is not failed --------------------------------------------------------------------------------------------------------------------------
def test_an_unknown_result_is_not_a_failure_and_buys_no_substitute(monkeypatch):
    t, art, _, _ = run(monkeypatch, sheets={'walk': 'unknown', 'action': 'unknown'})
    assert pose_roles(t) == ['jump'] and art.sheet_failed == set() and art.sheets == {}
    assert len(art.report['sheets_failed']) == 2 and all('whether it was charged is unknown' in f['reason'] for f in art.report['sheets_failed'])


def test_a_sheet_still_in_flight_is_not_a_failure_and_buys_no_substitute(monkeypatch):
    p_t = SheetFirstTransport()
    p = provider(p_t)
    art = art_for(p)
    art.pending.update({'sheet-pilot-walk', 'sheet-pilot-action'})                                    # an earlier round's requests have not come back
    t, art, _, _ = run(monkeypatch, t=p_t, p=p, art=art)
    assert pose_roles(t) == ['jump'] and art.sheet_failed == set() and p_t.sheet_calls == []
    assert all('in flight' in f['reason'] for f in art.report['sheets_failed'])


def test_a_sheet_that_ran_out_of_the_art_budget_is_not_a_failure(monkeypatch):
    t, art, p, _ = run(monkeypatch, sheets={'walk': 'ok'})
    art2 = art_for(p)
    GA.draw_sheets(p, art2, build_id='b1', budget_s=1e-9)
    assert art2.sheet_failed == set()


# ---- rule 2: the caps are the same ----------------------------------------------------------------------------------------------------------------------------
def test_poses_bought_after_a_failed_sheet_stay_inside_the_cap_of_forty_pictures(monkeypatch):
    t0 = SheetFirstTransport({'walk': 'bad', 'action': 'bad'})
    p = provider(t0)
    art = art_for(p)
    art.extra = GA.MAX_IMAGES - GA.counted(art, p, 'b1') - 3                                          # room for three more pictures only
    t, art, p, asked = run(monkeypatch, t=t0, p=p, art=art)
    assert len(asked) <= 3 and GA.counted(art, p, 'b1') <= GA.MAX_IMAGES


def test_the_money_cap_of_the_build_is_not_raised(monkeypatch):
    t0 = SheetFirstTransport({'walk': 'bad', 'action': 'bad'})
    p = provider(t0)
    art = art_for(p)
    art.spend['quoted'] = GA.MAX_BUILD_USD - GA.Decimal('0.1')                                        # room for two pictures at 0.0336 (0.1008), not three
    t, art, p, asked = run(monkeypatch, t=t0, p=p, art=art)
    assert len(asked) <= 2 and art.spend['quoted'] <= GA.MAX_BUILD_USD


# ---- rule 3: flag off = the requests of main --------------------------------------------------------------------------------------------------------------------
def test_with_the_flag_off_the_requests_are_exactly_the_requests_of_main(monkeypatch):
    t, _, _, asked = run(monkeypatch, mode=None)
    ref = SheetFirstTransport()
    p = provider(ref)
    art = art_for(p)
    start = len(ref.calls)
    GA.draw_sprites(p, art, build_id='b1', sprites=HEROES[:1] + poses(*GA.POSE_SUFFIXES))             # main's call, with no sheet code in its way
    assert [json.dumps(c['body'], sort_keys=True) for c in asked] == [json.dumps(c['body'], sort_keys=True) for c in ref.calls[start:]]
    assert t.sheet_calls == [] and len(asked) == 5 and pose_roles(t) == ['action', 'jump', 'walk-a', 'walk-b']


def test_with_the_flag_off_a_sheet_never_decides_a_pose(monkeypatch):
    t, art, _, _ = run(monkeypatch, mode='off')
    assert art.sheet_failed == set() and art.sheets == {} and 'sheets' not in art.report


# ---- rule 4: resume and a build that began before the release ---------------------------------------------------------------------------------------------------
def test_a_build_that_already_paid_for_the_poses_reuses_them_and_buys_no_sheet_on_top(monkeypatch):
    t = SheetFirstTransport()
    p = provider(t)                                                                                  # ONE provider = one durable journal, as the worker's
    run(monkeypatch, mode='off', t=t, p=p)                                                           # the first attempt: flag off, five pictures bought
    before = len(t.calls)
    _, art, _, again = run(monkeypatch, mode='on', t=t, p=p)                                         # the same build continues after the release, in a new process (a new ArtResult)
    assert again == [] and len(t.calls) == before and t.sheet_calls == []                           # nothing asked, nothing paid twice
    assert {f'pilot-{x}' for x in GA.POSE_SUFFIXES} <= set(art.sprites)                              # and nothing lost: the paid poses are in the new result


def test_a_build_that_paid_for_one_pose_keeps_it_and_asks_the_sheet_of_the_other_action_only(monkeypatch):
    t = SheetFirstTransport()
    p = provider(t)
    run(monkeypatch, mode='off', t=t, p=p, sprites=HEROES[:1] + poses('action'))                      # an earlier attempt paid for the action pose only
    _, art, _, _ = run(monkeypatch, mode='on', t=t, p=p)
    assert t.sheet_calls == ['walk'] and pose_roles(t) == ['action', 'jump']                         # the action pose is reused (free) and has no sheet on top; the walk has its sheet and no poses
    assert 'pilot-action' in art.sprites and sorted(art.sheets['pilot']) == ['walk']


def test_a_pose_decided_by_an_earlier_round_means_no_sheet_for_that_action(monkeypatch):
    t = SheetFirstTransport()
    p = provider(t)
    art = art_for(p)
    art.decided.add('pilot-walk-a')                                                                  # decided in this process (drawn or fallen back)
    run(monkeypatch, t=t, p=p, art=art)
    assert 'walk' not in t.sheet_calls


def test_a_sheet_an_earlier_attempt_paid_for_is_reused_not_bought_again(monkeypatch):
    t = SheetFirstTransport()
    p = provider(t)
    run(monkeypatch, t=t, p=p)
    first = len(t.calls)
    _, art, _, again = run(monkeypatch, t=t, p=p)
    assert again == [] and len(t.calls) == first and sorted(art.sheets['pilot']) == ['action', 'walk']


# ---- rule 5: editing an existing game buys nothing ----------------------------------------------------------------------------------------------------------------
def test_an_edit_without_sprites_asks_nothing(monkeypatch):
    t, _, _, asked = run(monkeypatch, sprites=[])
    assert asked == [] and t.sheet_calls == []


def test_the_cartoon_hero_of_a_photo_has_no_sheet_so_its_poses_are_bought_as_before(monkeypatch):
    from tests.test_game_free_sprites import CONSENT, PHOTO
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'on')
    t = SheetFirstTransport(hero_size=(576, 768))
    p = provider(t)
    art = art_for(p, photo=PHOTO, consent=CONSENT)
    GA.run_sprites(GA.ArtPlan(p, lambda x: x, PHOTO, CONSENT), art, build_id='b1', sprites=poses(*GA.POSE_SUFFIXES, base='hero'))
    assert t.sheet_calls == [] and set(art.sprites) == {f'hero-{x}' for x in GA.POSE_SUFFIXES}      # step 1 gives the photo's cartoon no sheet (its sheet would need the photo's consent): its poses stay


def test_the_builder_step_of_an_edit_names_no_sprite_and_asks_nothing_even_with_the_flag_on(monkeypatch):
    from omni_prod.game_free import builder as B
    from tests.test_game_free_sheets import art_with
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'on')
    t = SheetFirstTransport()
    state = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(t), lambda x: x))
    state.art = art_with(('striker', 'hero'))                                                        # the game being edited keeps its pictures
    state.sprites = []                                                                               # an edit names no new sprite
    B._ensure_sprites(state)
    assert t.calls == [] and state.art.sheets == {}


# ---- the cost table (run with -s): requests that cost a picture, by heroes and by the sheet that fails ---------------------------------------------------------------
CASES = [('both sheets drawn', {}), ('walk sheet fails', {'walk': 'bad'}), ('action sheet fails', {'action': 'bad'}), ('both fail', {'walk': 'bad', 'action': 'bad'}),
         ('both unknown', {'walk': 'unknown', 'action': 'unknown'})]


def cost_of(monkeypatch, heroes, sheets, sheets_first):
    """Requests of the sprite step (the heroes' own pictures included, the same in both columns) with the sheets first, or as main did with the flag on (poses and sheets together)."""
    t = SheetFirstTransport(sheets)
    p = provider(t)
    art = art_for(p)
    before = len(t.calls)
    if sheets_first:
        run(monkeypatch, t=t, p=p, art=art, heroes=heroes)
    else:
        monkeypatch.setenv('OMNI_GAME_SHEETS', 'on')
        GA.draw_sprites(p, art, build_id='b1', sprites=HEROES[:heroes] + poses(*GA.POSE_SUFFIXES))
        GA.draw_sheets(p, art, build_id='b1')
    return len(t.calls) - before




@pytest.mark.parametrize('heroes', [1, 2, 3])
def test_the_cost_table(monkeypatch, heroes):
    rows = []
    for name, sheets in CASES:
        rows.append((name, cost_of(monkeypatch, heroes, sheets, False), cost_of(monkeypatch, heroes, sheets, True)))
    print(f'\n{heroes} hero(es): case | before (main, flag on) | after (sheets first) | USD before -> after')
    for name, b, a in rows:
        print(f'  {name:20} {b:3} {a:3}   {b * PRICE:.4f} -> {a * PRICE:.4f}')
    by = {n: (b, a) for n, b, a in rows}
    assert all(a <= b for _, b, a in rows)                                                           # never dearer than main
    if heroes == 1:                                                                                  # poses exist for ONE hero, and only when the game has one (two heroes: no series, main too)
        assert by['both sheets drawn'] == (7, 4) and by['walk sheet fails'] == (7, 6) and by['action sheet fails'] == (7, 5) and by['both fail'] == (7, 7) and by['both unknown'] == (7, 4)
    else:
        assert all(a == b == 3 * heroes for _, b, a in rows if 'fail' not in _ and 'unknown' not in _) and all(a == b for _, b, a in rows)
