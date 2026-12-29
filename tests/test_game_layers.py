"""Depth layers of a free game's stages (omni_prod/game_layers.py, OMNI_GAME_DEPTH; E10). Every picture is made by the test and no provider is called: how real drawings look, whether
their style matches the stage and what a phone's frame rate becomes are NOT tested here. The page is tested in tests/test_game_layers_browser.py.
Mutations: tests/negative_controls/game_layers.json."""
import io
import types
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import pytest
from PIL import Image, ImageDraw

from omni_prod import build_control
from omni_prod import game_layers as GL
from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod.game_free import assemble, builder
from omni_prod.game_free.flag import depth_enabled

MAGENTA, W, H = (255, 0, 255), 640, 360
CODE = 'Studio.game({ init: function () {}, update: function () {}, draw: function () {} });'
LIMIT = 20_000_000


def png(im) -> bytes:
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


def drawing(top=250, bottom=H, step=80, wide=40, colour=(30, 150, 40), bg=MAGENTA, size=(W, H), last=W) -> bytes:
    im = Image.new('RGB', size, bg)
    d = ImageDraw.Draw(im)
    for x in range(0, last, step):
        d.rectangle((x, top, x + wide - 1, bottom - 1), fill=colour)
    return png(im)


class Google:
    """Quotes the approved price and answers every role with a layer; `bad`: roles answered with something else, or an exception."""
    name = 'google-image'

    def __init__(self, bad=None):
        self.bad, self.reqs = bad or {}, {}

    def quote(self, req):
        return types.SimpleNamespace(pricing_version='google:1', maximum_cost_usd='0.0336')

    def submit(self, req, idempotency_key):
        self.reqs[idempotency_key.rsplit(':', 1)[-1] if ':' in idempotency_key else idempotency_key] = req
        return req

    def poll(self, handle):
        return types.SimpleNamespace(status='SUCCEEDED')

    def collect(self, handle):
        role = handle.id.removeprefix('game-free-art-')
        data = self.bad.get(role) or (drawing(100, 240) if role.endswith('mid') else drawing(300, H))
        return types.SimpleNamespace(payloads=[types.SimpleNamespace(data=data, mime_type='image/png')])


def art_of(stages=5, **report):
    paths = [f'assets/148ai-stage-{n}.png' for n in range(1, stages + 1)]
    return GA.ArtResult(files={p: (png(Image.new('RGB', (W, H), (90, 140, 220))), 'image/png') for p in paths}, stages=paths, english='a park run', report={'roles': [], 'images': [], **report})


def draw(art, provider=None, limit=LIMIT, **kw):
    provider = provider or Google()
    GL.draw_layers(provider, art, build_id='b1', chars_limit=limit, **kw)
    return provider


def state_of(art, owner=True):
    state = builder.FreeState(build_id='b1', owner=owner)
    state.art, state.code, state.title, state.lang = art, CODE, 't', 'en'
    return state


# ---- the flag
def test_the_flag_is_off_by_default_the_owners_alone_and_an_unknown_value_raises():
    assert not depth_enabled(True, {}) and not depth_enabled(True, {'OMNI_GAME_DEPTH': 'off'})
    assert depth_enabled(True, {'OMNI_GAME_DEPTH': 'owner'}) and not depth_enabled(False, {'OMNI_GAME_DEPTH': 'owner'})
    with pytest.raises(ValueError, match='OMNI_GAME_DEPTH'):
        depth_enabled(True, {'OMNI_GAME_DEPTH': 'yes'})


def test_a_bad_flag_value_stops_the_build_before_it_pays(monkeypatch):
    monkeypatch.setenv('OMNI_GAME_DEPTH', 'yes')
    with pytest.raises(ValueError, match='OMNI_GAME_DEPTH'):
        builder._check_flags(SimpleNamespace(art_plan=object(), owner=True))


@pytest.mark.parametrize('owner,env,asked', [(True, 'owner', 10), (False, 'owner', 0), (True, 'off', 0)])
def test_the_build_asks_for_layers_only_for_the_owner_with_the_flag(monkeypatch, owner, env, asked):
    monkeypatch.setenv('OMNI_GAME_DEPTH', env)
    provider, state = Google(), state_of(art_of(), owner)
    state.art_plan = SimpleNamespace(provider=provider, photo=None)
    builder._ensure_layers(state, SimpleNamespace())
    assert len(provider.reqs) == asked and ('layers' in state.art.report) is bool(asked)


def test_the_layers_are_drawn_after_the_motion_clips_and_only_in_the_first_round(monkeypatch):
    order = []
    for name in ('_check_flags', '_ensure_art', '_stop_on_art_failure', '_ensure_sprites', '_ensure_videos', '_ensure_layers', '_watched'):
        monkeypatch.setattr(builder, name, lambda *a, _n=name, **k: order.append(_n))
    monkeypatch.setattr(builder, '_model', lambda *a, **k: {})
    monkeypatch.setattr(builder, '_user', lambda *a, **k: '')
    monkeypatch.setattr(builder, '_patch', lambda *a, **k: ())
    state = state_of(None)
    builder.FreeGenerator(SimpleNamespace(), state).generate(SimpleNamespace(summary='x'))
    assert order[-2:] == ['_ensure_videos', '_ensure_layers']
    order.clear()
    builder.FreeRepairer(SimpleNamespace(), state).repair(spec=None, repo_summary={}, failures=[])
    assert '_ensure_videos' in order and '_ensure_layers' not in order


# ---- the key: what a layer is, and what is refused
def test_a_layer_keeps_its_green_leaves_loses_the_ground_and_is_cut_to_its_rows():
    data, tall = GL.key_layer(drawing(270, H), 'near')
    im = Image.open(io.BytesIO(data)).convert('RGBA')
    assert tall == 0.25 and im.size == (W, 90) and len(data) <= GL.MAX_BYTES
    r, g, b, a = im.getpixel((20, 40))
    assert a > 250 and g > r + 60 and g > b + 60
    assert im.getpixel((60, 40))[3] == 0


@pytest.mark.parametrize('data,layer,why', [
    (b'no', 'mid', 'not an image'),
    (drawing(size=(360, 360)), 'near', 'not the 16:9'),
    (drawing(bg=(0, 255, 0)), 'near', 'no flat magenta background'),
    (png(Image.new('RGB', (W, H), MAGENTA)), 'mid', 'empty'),
    (drawing(200, H), 'near', 'tall'),
    (drawing(100, 300, last=100), 'mid', 'spans'),
    (drawing(100, 310, wide=78), 'mid', 'covers'),
    (drawing(300, H, colour=(200, 145, 200)), 'near', 'half transparent'),
    (drawing(200, 340, wide=78), 'mid', 'wall'),
    (drawing(100, 300, step=600, wide=30), 'mid', 'spans')],
    ids=['no-image', 'shape', 'green-ground', 'empty', 'tall', 'narrow', 'full', 'dirty', 'wall', 'two-posts'])
def test_what_is_not_a_layer_is_refused_with_the_reason(data, layer, why):
    with pytest.raises(GA.ArtError, match=why):
        GL.key_layer(data, layer)


def test_a_stray_dot_above_a_layer_does_not_cost_the_layer():
    im = Image.open(io.BytesIO(drawing(300, H)))
    ImageDraw.Draw(im).rectangle((320, 20, 323, 23), fill=(30, 150, 40))
    assert GL.key_layer(png(im), 'near')[1] == round(60 / H, 4)


# ---- what is asked, and in what it must fit
def test_every_stage_gets_both_layers_in_the_style_of_its_own_picture():
    art = art_of()
    provider = draw(art)
    assert [(x['stage'], x['layer']) for x in art.report['layers']] == [(n, k) for n in range(1, 6) for k in ('mid', 'near')] and art.report['layers_failed'] == []
    assert sum(p.startswith('assets/148ai-layer-') for p in art.files) == 10 == len(provider.reqs)
    assert str(art.spend['quoted']) == '0.3360'
    for req in provider.reqs.values():
        assert req.constraints['aspect_ratio'] == '16:9' and req.constraints['reference_image']['mime'] == 'image/png'
        assert 'reference_shows_person' not in req.constraints and '#ff00ff' in req.constraints['prompt']


def test_layers_are_asked_once_in_a_build():
    art = art_of()
    draw(art)
    assert draw(art).reqs == {}


def test_a_stage_whose_near_layer_is_refused_keeps_its_good_mid_layer_and_says_so(caplog):
    art = art_of(2)
    draw(art, Google({'layer-1-near': drawing(bg=(0, 255, 0))}))
    assert [(x['stage'], x['layer']) for x in art.report['layers']] == [(1, 'mid'), (2, 'mid'), (2, 'near')]
    assert 'assets/148ai-layer-1-mid.webp' in art.files and 'assets/148ai-layer-1-near.webp' not in art.files
    why = {(x['stage'], x['layer']): x for x in art.report['layers_failed']}
    assert set(why) == {(1, 'near')} and why[1, 'near']['asked'] and 'magenta' in why[1, 'near']['reason']
    assert caplog.text.count('GAME_LAYER_MISSING') == 1
    assert set(builder.art_paths(builder._files(state_of(art)))['layers'][0]) == {'mid'}


def room_for(art, stages, clips=0):
    held = sum(GA.chars_of(len(d)) for d, _m in art.files.values())
    return GM.RESERVE_CHARS + held + GL.KEPT_PICTURES * GA.chars_of(GA.MAX_SPRITE_BYTES) + stages * 2 * GA.chars_of(GL.MAX_BYTES) + clips * (GM.worst_case_chars(1, 0) + GA.chars_of(GM.CLIP_MAX_BYTES))


def test_only_the_stages_that_fit_the_files_of_the_game_are_asked():
    art = art_of()
    provider = draw(art, limit=room_for(art, 2))
    assert len(provider.reqs) == 4 and {x['stage'] for x in art.report['layers']} == {1, 2}
    assert {x['stage'] for x in art.report['layers_failed'] if 'no room left' in x['reason'] and not x['asked']} == {3, 4, 5}


@pytest.mark.parametrize('where', ['failed and open', 'never asked'])
def test_a_motion_clip_that_may_still_come_keeps_its_room_before_any_layer(where):
    clips = [{'role': 'hero', 'motion': m} for m in ('walk', 'run', 'jump')]
    waiting = {'motions_failed': [{**x, GM.OPEN: True} for x in clips]} if where == 'failed and open' else {'video': {'not_asked': clips}}
    art = art_of(**waiting)
    assert draw(art, limit=room_for(art, 1)).reqs == {}
    art = art_of(**waiting)
    assert len(draw(art, limit=room_for(art, 1, clips=3)).reqs) == 2


def test_a_clip_the_video_cap_does_not_pay_for_keeps_no_room_from_the_layers():
    """The cap is of the whole build: with it used up, a fighting game of twelve lost every layer although its files had room."""
    clips = [{'role': f'r{i}', 'motion': 'walk', 'reason': f'{GM.VIDEO_CAP} (3 USD, 20 clips of 0.02 USD)'} for i in range(60)]
    art = art_of(video={'not_asked': clips})
    assert len(draw(art, limit=room_for(art, 2)).reqs) == 4
    art = art_of(video={'not_asked': [{**x, 'reason': 'no room left in the files of the game'} for x in clips]})
    assert draw(art, limit=room_for(art, 2)).reqs == {}


def test_the_layers_never_pass_the_cap_of_pictures_and_leave_some_for_a_repair():
    art = art_of()
    art.local = {f'sprite-r{i}' for i in range(GA.MAX_IMAGES - GL.KEPT_PICTURES - 5)}
    provider = draw(art)
    assert len(provider.reqs) == 4 and GA.counted(art, provider, 'b1') == GA.MAX_IMAGES - GL.KEPT_PICTURES - 1
    assert sum('are kept for a repair' in x['reason'] for x in art.report['layers_failed']) == 6


def test_the_layers_stay_under_the_money_cap_after_the_clips_and_the_repair():
    cap = Decimal('0.0336') * (GL.KEPT_PICTURES + 5)          # five more than a repair keeps: two stages of two
    def google():
        provider = Google()
        provider.journal = SimpleNamespace(cap_usd=cap, spent_usd=lambda: 0, picture_usd=Decimal('0.0336'))
        return provider
    art = art_of()
    assert len(draw(art, google()).reqs) == 4 and 'money cap' in art.report['layers_failed'][0]['reason']
    provider = google()
    art = art_of(video={'not_asked': [{'stage': 1}]})
    assert draw(art, provider, studio=SimpleNamespace(provider=provider, build_id='b1')).reqs == {}


@pytest.mark.parametrize('stop', [build_control.BuildCancelled, build_control.BuildDeadline])
def test_a_build_already_stopped_buys_no_layer_and_stops(stop):
    def halt():
        raise stop('now')
    art, provider = art_of(), Google()
    state = state_of(art)
    state.art_plan = SimpleNamespace(provider=provider, photo=None)
    with mock.patch.dict('os.environ', {'OMNI_GAME_DEPTH': 'owner'}), pytest.raises(stop):
        builder._ensure_layers(state, SimpleNamespace(stop_check=halt))
    assert provider.reqs == {}


def test_a_stop_that_comes_up_inside_a_request_is_not_a_failed_picture():
    class Stopped(Google):
        def submit(self, req, idempotency_key):
            raise build_control.BuildCancelled('now')
    with pytest.raises(build_control.BuildCancelled):
        draw(art_of(), Stopped())


def test_a_journal_that_cannot_be_read_hides_no_stop_and_loses_no_layer(monkeypatch):
    def unread(*a):
        raise RuntimeError('no journal')
    monkeypatch.setattr(GA, '_cost', unread)
    art = art_of(1)
    draw(art)
    assert len(art.report['layers']) == 2
    def halt():
        raise build_control.BuildCancelled('now')
    with pytest.raises(build_control.BuildCancelled):
        draw(art_of(1), stop=halt)


def test_a_sign_of_life_that_fails_loses_no_paid_layer():
    def broken():
        raise RuntimeError('the live log is down')
    art = art_of(1)
    draw(art, progress=broken)
    assert len(art.report['layers']) == 2 and art.report['cost']['quoted_usd'] == '0.0672'


def test_a_build_with_no_time_left_asks_nothing_and_says_so():
    art = art_of()
    assert draw(art, time_left=lambda: 0).reqs == {}
    assert len(art.report['layers_failed']) == 10 and 'no time left' in art.report['layers_failed'][0]['reason']


# ---- the files, the page, a build that continues
def test_the_game_carries_its_layers_and_a_later_build_reads_them_back():
    art = art_of(2)
    draw(art)
    files = builder._files(state_of(art))
    at = builder.art_paths(files)
    assert [set(x) for x in at['layers']] == [{'mid', 'near'}] * 2 and '"layers"' in files['index.html'].split('window.__art = ')[1].split('</script>')[0]
    again = builder.FreeState(build_id='b2', owner=True)
    builder.restore_state(again, files)
    assert {p for p in again.art.files if '-layer-' in p} == {p for p in art.files if '-layer-' in p}
    assert builder._files(again)['index.html'] == files['index.html']


def test_without_the_flag_the_game_says_nothing_of_layers():
    files = builder._files(state_of(art_of(2)))
    assert '"layers"' not in files['.omni/art.json'] and '"layers"' not in files['index.html'].split('window.__art = ')[1].split('</script>')[0] and 'layers' not in builder.art_paths(files)


def test_a_layer_the_repository_does_not_hold_is_refused():
    art = art_of(1)
    draw(art)
    files = builder._files(state_of(art))
    del files['assets/148ai-layer-1-near.webp']
    with pytest.raises(ValueError, match='does not hold it'):
        builder.art_paths(files)


GOOD = {'mid': {'path': 'assets/148ai-layer-1-mid.webp', 'h': 0.4}, 'near': {'path': 'assets/148ai-layer-1-near.webp', 'h': 0.2}}


@pytest.mark.parametrize('layers', [[GOOD, None], [{}], [{'far': GOOD['mid']}], [{**GOOD, 'near': {'path': 'http://x/y.webp', 'h': 0.2}}], [{**GOOD, 'near': {**GOOD['near'], 'h': 0.9}}],
                                    [{**GOOD, 'near': {**GOOD['near'], 'h': True}}], {'1': GOOD}])
def test_the_page_refuses_layers_that_are_not_its_stages_own(layers):
    def build(x):
        return assemble.build_page(CODE, title='t', lang='en', art={'stages': ['assets/148ai-stage-1.png'], 'layers': x})
    assert 'assets/148ai-layer-1-near.webp' in build([GOOD])
    with pytest.raises(ValueError, match='layer'):
        build(layers)


# ---- a drawing a little too tall was paid for: it is scaled, not thrown away (build bld_469bc517: near layers of 38%, 38% and 32%)
def dots(size=(1280, 720), tall=0.38, wide=40, high=40) -> bytes:
    """A fringe `tall` of the picture, made of squares, so that a squeezed or stretched drawing is seen in their shape."""
    w, h = size
    im = Image.new('RGB', size, MAGENTA)
    d = ImageDraw.Draw(im)
    top = h - round(tall * h)
    for x in range(0, w, 80):
        d.rectangle((x, top, x + wide - 1, top + high - 1), fill=(30, 150, 40))
        d.rectangle((x, h - 12, x + wide - 1, h - 1), fill=(30, 150, 40))
    return png(im)


@pytest.mark.parametrize('layer,tall', [('near', 0.38), ('near', 0.32), ('mid', 0.68)])
def test_a_layer_a_little_too_tall_is_scaled_to_the_allowed_height_with_its_proportions(layer, tall):
    data, share = GL.key_layer(dots(tall=tall), layer)
    im = Image.open(io.BytesIO(data)).convert('RGBA')
    assert share == GL.MAX_HEIGHT[layer] and im.size == (1280, round(share * 720)) and len(data) <= GL.MAX_BYTES
    alpha = im.getchannel('A').point(lambda a: 255 if a > 128 else 0)
    x0, y0, x1, y1 = alpha.crop((0, 0, 55, im.height // 2)).getbbox()             # the first square of the top row
    assert abs((x1 - x0) - (y1 - y0)) <= 2 and abs((x1 - x0) - 40 * share / tall) <= 2
    assert alpha.crop((0, im.height - 1, im.width, im.height)).getbbox() is not None      # its bottom edge is still the drawing's
    assert alpha.crop((im.width - 200, 0, im.width, im.height)).getbbox() is not None    # and it still spans the width


def test_a_drawing_far_too_tall_and_a_solid_wall_are_still_refused():
    with pytest.raises(GA.ArtError, match='tall'):
        GL.key_layer(dots(tall=0.45), 'near')
    with pytest.raises(GA.ArtError, match='wall'):
        GL.key_layer(drawing(round(H * 0.62), H, step=80, wide=70), 'near')       # 38% tall and nearly all of it filled


def test_the_build_keeps_a_fitted_layer_in_the_game_and_says_it_was_scaled():
    art = art_of(1)
    draw(art, Google({'layer-1-near': dots(tall=0.38)}))
    near = {x['layer']: x for x in art.report['layers']}['near']
    assert art.report['layers_failed'] == [] and near['h'] == 0.30 and near['fitted_from'] == pytest.approx(0.38, abs=0.001)
    assert builder.art_paths(builder._files(state_of(art)))['layers'][0]['near']['h'] == 0.30
