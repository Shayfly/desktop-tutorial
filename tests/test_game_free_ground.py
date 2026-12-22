"""The ground of a stage picture reaches the page (the follow-up of the owner's report of 2026-12-21: the characters stand in the air).
The art file declares, per stage, walk_top and walk_bottom (declared by the request to Google, never measured: GA.WALK_BASIS); the page carries them as window.__art.walk and the kit's g.groundY reads them
(the browser half: tests/test_game_free_rotate_zoom_browser.py, class TurningThePhone). Same real road as test_game_free_sprites.py (only the HTTP transport is a fake). No live call.
Not tested here (no live Google): that Google draws the floor inside the band it is asked for. Mutations: tests/negative_controls/game_free_ground.json."""
import json

import pytest

from omni_prod import game_studio_art as GA
from omni_prod.game_free import assemble, builder as B
from tests.test_game_free_sprites import Transport, built

BAND = {'walk_top': GA.WALK_TOP, 'walk_bottom': GA.WALK_BOTTOM}
CODE = "Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'lr' }, init: function (g) {}, update: function (g) {}, draw: function (g, c) {} });"


def carried(page):
    return json.loads(page.split('window.__art = ', 1)[1].split(';</script>', 1)[0])


def test_the_built_game_carries_the_declared_band_of_every_stage_into_its_page():
    _, _, files = built(Transport())
    paths = B.art_paths(files)
    assert paths['walk'] == [BAND] * GA.STAGES
    assert carried(files['index.html'])['walk'] == [BAND] * GA.STAGES


def test_a_stage_the_art_file_does_not_declare_has_no_band_and_a_game_without_any_has_none_at_all():
    _, _, files = built(Transport())
    art = json.loads(files['.omni/art.json'])
    art['stages'][0].pop('walk_top')
    partial = dict(files, **{'.omni/art.json': json.dumps(art)})
    assert B.art_paths(partial)['walk'] == [None] + [BAND] * (GA.STAGES - 1)
    art['stages'] = []
    assert B.art_paths(dict(files, **{'.omni/art.json': json.dumps(art)}))['walk'] == []
    assert B.art_paths({})['walk'] == []


def test_the_band_is_matched_to_its_stage_by_path_and_not_by_position():
    _, _, files = built(Transport())
    art = json.loads(files['.omni/art.json'])
    art['stages'] = list(reversed(art['stages']))
    art['stages'][-1]['walk_top'] = 0.5                      # the entry of stage 1, now last in the file
    walk = B.art_paths(dict(files, **{'.omni/art.json': json.dumps(art)}))['walk']
    assert walk[0]['walk_top'] == 0.5 and all(w['walk_top'] == GA.WALK_TOP for w in walk[1:])


@pytest.mark.parametrize('walk', [[{'walk_top': 0.9, 'walk_bottom': 0.5}], [{'walk_top': 0.5, 'walk_bottom': 0.5}], [{'walk_top': 0.1}], [{'walk_top': -0.1, 'walk_bottom': 0.5}],
                                  [{'walk_top': 0, 'walk_bottom': 2}], [{'walk_top': False, 'walk_bottom': 0.5}], [{'walk_top': '0.5', 'walk_bottom': 0.9}], [{'walk_top': 0.1, 'walk_bottom': 0.9, 'x': 1}],
                                  'x', {'walk_top': 0.1, 'walk_bottom': 0.9}, [None, None], [BAND, BAND], 0, '', False])
def test_a_walk_the_page_cannot_use_is_refused_loudly(walk):
    with pytest.raises(ValueError, match='art walk'):
        assemble.build_page(CODE, title='t', lang='en', art={'stages': ['assets/148ai-stage-1.png'], 'walk': walk})


def test_a_valid_walk_is_written_into_the_page_and_null_entries_are_allowed():
    art = {'stages': ['assets/148ai-stage-1.png', 'assets/148ai-stage-2.png'], 'walk': [None, {'walk_top': 0.4, 'walk_bottom': 0.8}]}
    assert carried(assemble.build_page(CODE, title='t', lang='en', art=art))['walk'] == art['walk']


def test_the_change_road_keeps_the_band_in_the_page_it_rebuilds():
    from omni_prod.game_free import edit as GE
    s, _, files = built(Transport())
    notes = json.loads(files[B.NOTES_FILE])
    state = B.FreeState(build_id='e1')
    state.title, state.lang, state.notes, state.code, state.rejection, state.owner = notes['title'], notes['lang'], 'n', files[B.CODE_FILE], None, None
    page = GE._files(state, files)[B.PAGE_FILE]
    assert carried(page)['walk'] == [BAND] * GA.STAGES


def test_the_model_is_told_to_stand_every_character_on_g_groundY_and_never_on_a_fixed_number():
    _, gw, _ = built(Transport())
    rule = json.loads(gw.calls[0]['user'])['sprite_art']['ground_rule']
    assert 'g.groundY(i, frac, yourLine)' in rule and 'Never a fixed number for the ground' in rule


def test_the_rule_names_both_ends_of_the_band_the_default_the_buttons_and_the_camera():
    _, gw, _ = built(Transport())
    rule = json.loads(gw.calls[0]['user'])['sprite_art']['ground_rule']
    assert 'frac 0 = the far edge' in rule and 'frac 1 = the near edge' in rule                       # which end is which
    assert 'a missing frac means 1' in rule                                                          # the default is told, not left to be found
    assert 'every update or draw and never store the value' in rule                                  # the picture arrives late and the screen turns
    assert 'the near edge can lie under the on-screen buttons' in rule and B.GROUND_FORMULA in rule and 'the floor decides' in rule and 'never above the floor' in rule  # the near edge can be under the buttons
    assert 'keep g.cam.y at 0 and g.cam.zoom at 1' in rule                                            # the line ignores the camera


def test_the_change_road_tells_the_model_that_g_groundY_exists():
    from omni_prod.game_free import edit as GE
    _, _, files = built(Transport())
    use = GE._existing_art(files)['use']
    assert 'g.groundY(i, frac, fallback)' in use and 'g.hero()' in use
    assert 'call it in every update or draw, never store it' in use                                   # the picture arrives late and the screen turns
    assert 'frac 0 is the far edge of the floor, 1 the near edge, a missing frac is 1' in use
    assert 'keep g.cam.y at 0 and g.cam.zoom at 1' in use                                             # g.cam.x moves the world sideways in a side game: it is not for the model to hold at 0


@pytest.mark.parametrize('stages', [5, 'x', {'path': 'a'}, 0])
def test_an_art_file_whose_stages_are_not_a_list_is_refused_loudly(stages):
    _, _, files = built(Transport())
    art = json.loads(files['.omni/art.json'])
    art['stages'] = stages
    with pytest.raises(ValueError, match='stages is a list'):
        B.art_paths(dict(files, **{'.omni/art.json': json.dumps(art)}))


def test_the_formula_for_a_touch_screen_lets_the_floor_decide():
    f = B.GROUND_FORMULA
    assert f.startswith('Math.max(g.groundY(i, 0, yourLine), Math.min(g.groundY(i, 1, yourLine), g.H - g.safe.bottom))')
