"""Google draws the art of the owner's 2D games, the sprites as REAL transparent PNGs (the owner 2026-12-14: "תחבר את גוגל,
את הגרפיקת משחקים ומה שצריך").

Root cause this closes: the live smoke of #746 got a 1024x1024 JPEG from gemini-nano-banana-2.1, and art.check_image refuses a
JPEG (or a PNG without alpha) for player, enemy and item, so with OMNI_GAME_ART=provider three of five roles would always have
fallen back to procedural art. The sprites are now asked of the transparent model (OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL) with
`imageConfig.background: TRANSPARENT`, and the answer's bytes are checked, not the parameter.

No paid call and no network. REAL: build_image_provider, GoogleImageProvider (quote, submit, poll, collect, journal, store),
google_image.transparency, art.ProviderImageSource, art.attach, art.check_image, worker_tasks.game_engine_for,
scripts/google_image_smoke.py, write-env.sh (tests/test_game_worker_host.py). DOUBLED: only the HTTP transport, which FAILS
the test on any URL that is not Google's generateContent, and in the worker test the game engine's constructor (to capture
the art source the real game_engine_for builds) and the sandbox client.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
import pathlib
import sys
from unittest import mock

import pytest
from PIL import Image

from omni_prod.game_kit import KINDS, art as ART
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.providers import google_image as GI
from omni_prod.providers.image_provider import (ImageProviderNotConfigured, MemorySubmissionJournal, build_image_provider,
                                               image_provider_readiness)

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLE = json.loads((ROOT / 'omni_prod/game_kit/samples/platformer.json').read_text(encoding='utf-8'))
GOOGLE = 'https://generativelanguage.googleapis.com/v1beta/models/'
OPAQUE_MODEL, CLEAR_MODEL = 'gemini-nano-banana-2.1', 'gemini-nano-banana-3'
ENV = {'OMNI_GOOGLE_IMAGE_MODEL': OPAQUE_MODEL, 'GEMINI_API_KEY': 'test-gemini-key',
       'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true', 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336',
       'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/gemini-api/docs/pricing',
       'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL': CLEAR_MODEL, 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': '0.0336',
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
NO_CLEAR = {k: v for k, v in ENV.items() if not k.startswith('OMNI_GOOGLE_IMAGE_TRANSPARENT_')}


class Durable(MemorySubmissionJournal):
    durable = True


def _encode(image, fmt):
    out = io.BytesIO()
    image.save(out, format=fmt)
    return out.getvalue()


def _noise(width, height, mode='RGB'):
    """A real, varied picture (deterministic), so every fixture is a plausible image size, not a few hundred bytes."""
    size = width * height * len(mode)
    data = b''.join(hashlib.sha256(i.to_bytes(4, 'big')).digest() for i in range(size // 32 + 1))[:size]
    return Image.frombytes(mode, (width, height), data)


def sprite_png(side=128):
    """A real sprite: an RGBA PNG whose subject sits in the middle of a fully see-through canvas."""
    image = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    image.paste(_noise(side // 2, side // 2).convert('RGBA'), (side // 4, side // 4))
    return _encode(image, 'PNG')


def jpeg(side=256):
    return _encode(_noise(side, side), 'JPEG')                  # what #746 got: a JPEG, no alpha


def rgb_png(side=128):
    return _encode(_noise(side, side), 'PNG')


def opaque_rgba_png(side=128):
    return _encode(_noise(side, side).convert('RGBA'), 'PNG')     # an alpha channel, every pixel opaque


def backdrop_png(side=128):
    """Alpha in the middle, an opaque frame around it: the scene the model painted behind the subject."""
    image = _noise(side, side).convert('RGBA')
    image.paste((0, 0, 0, 0), (8, 8, side - 8, side - 8))
    return _encode(image, 'PNG')


def thin_frame_png(side=128):
    """A see-through one-pixel border around an opaque picture: the border passes, the image is almost all opaque."""
    image = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    image.paste(_noise(side - 2, side - 2).convert('RGBA'), (1, 1))
    return _encode(image, 'PNG')


class Transport:
    """urlopen: answers Google's generateContent only; anything else fails the test. `answers` maps model -> bytes."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, req, **kwargs):
        url = req.full_url
        assert url.startswith(GOOGLE) and url.endswith(':generateContent'), 'NOT GOOGLE: ' + url
        model = url[len(GOOGLE):-len(':generateContent')]
        assert model in self.answers, 'unexpected model ' + model
        body = json.loads(req.data)
        self.calls.append({'model': model, 'body': body, 'raw': req.data})
        data = self.answers[model]
        mime = 'image/jpeg' if data.startswith(b'\xff\xd8\xff') else 'image/png'
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': mime, 'data': base64.b64encode(data).decode()}}]}}],
            'usageMetadata': {'promptTokenCount': 40, 'candidatesTokenCount': 1120, 'totalTokenCount': 1160}}).encode())


def provider(env=ENV, answers=None, journal=None, store=None):
    transport = Transport(answers or {OPAQUE_MODEL: jpeg(), CLEAR_MODEL: sprite_png()})
    made = build_image_provider(env, journal=journal or Durable(), artifact_store=store or MemoryArtifactStore(),
                                urlopen=transport)
    return made, transport


def attach(source, theme='green forest'):
    return ART.attach(copy.deepcopy(SAMPLE), source=source, theme=theme)


# ---- the game: transparent sprites, opaque scenery -------------------------------------------------------------------
def test_a_google_game_has_transparent_sprites_and_opaque_scenery_and_says_what_it_cost():
    made, transport = provider()
    defn, files, report = attach(ART.ProviderImageSource(made, build_id='bld_g1'))
    assert report.sources == {r: 'provider' for r in ART.ART_ROLES}, report.dropped
    assert report.dropped == []
    by_role = {c['body']['contents'][0]['parts'][0]['text']: c for c in transport.calls}
    assert len(transport.calls) == 5                                          # one image per role, five per game
    for role in ART.ART_ROLES:
        call = by_role[ART.prompt_for(role, 'green forest')]
        config = call['body']['generationConfig']['imageConfig']
        if role in ART.TRANSPARENT_ROLES:
            assert call['model'] == CLEAR_MODEL and config['background'] == 'TRANSPARENT'
            data, mime = files[defn['art'][role]]
            assert mime == 'image/png' and GI.transparency(data)['ok']
        else:
            assert call['model'] == OPAQUE_MODEL and 'background' not in config
        assert set(config) <= {'imageSize', 'aspectRatio', 'background'}       # no output MIME type: unset = image/png
    assert report.to_dict()['quoted_usd'] == '0.1680'                         # 5 x 0.0336, the configured price
    assert set(report.asked) == set(ART.ART_ROLES)
    assert all(a['pricing'].startswith(CLEAR_MODEL + ':1K:transparent:0.0336') for r, a in report.asked.items()
               if r in ART.TRANSPARENT_ROLES)


def test_a_sprite_prompt_asks_for_an_isolated_subject_with_nothing_behind_it():
    for role in ART.TRANSPARENT_ROLES:
        text = ART.prompt_for(role, 'a sunny beach level')
        for words in ('isolated', 'transparent background', 'no scenery', 'no backdrop', 'no shadow', 'no checkerboard'):
            assert words in text, (role, words)
        assert ART.requirement_for(role, 'x').constraints['background'] == 'transparent'
    for role in ('background', 'ground'):
        assert 'background' not in ART.requirement_for(role, 'x').constraints


def test_a_repair_round_gets_the_stored_images_and_pays_nothing_again():
    made, transport = provider()
    source = ART.ProviderImageSource(made, build_id='bld_g2')
    attach(source)
    _, _, report = attach(source)                                              # the next round of the same build
    assert len(transport.calls) == 5 and report.sources == {r: 'provider' for r in ART.ART_ROLES}



class ScriptedModel:
    """The builder's model (the LLM, not a boundary of this change): answers each complete_json with the next scripted
    {definition, art_theme}. The builder, the repairer, the art layer and the Google provider are the real ones."""

    def __init__(self, *themes):
        self.themes, self.calls = list(themes), 0

    def complete_json(self, *, system, user, max_tokens):
        theme = self.themes[self.calls]
        self.calls += 1
        return {'definition': copy.deepcopy(SAMPLE), 'art_theme': theme}


def test_a_repair_round_whose_model_names_a_new_theme_keeps_the_paid_google_art():
    """Review of #751, S1: the repairer asked the model again and took its NEW art_theme. The theme is the anchor of every
    role's prompt, the prompt is in the request hash and the key is build + role, so every role hit 'idempotency key reused
    for a different request' and the paid art was dropped to procedural. The stored theme is kept when art is paid for."""
    from omni_prod.game_kit.builder import GameArchitect, GameGenerator, GameRepairer, GameState
    made, transport = provider()
    state = GameState(build_id='bld_r1', art_source=ART.ProviderImageSource(made, build_id='bld_r1'))
    model = ScriptedModel('green forest', 'dark crystal cave')
    spec = GameArchitect(state).create_spec('a platformer in a forest')
    GameGenerator(model, state).generate(spec)
    assert state.art_report.sources == {r: 'provider' for r in ART.ART_ROLES}, state.art_report.dropped
    GameRepairer(model, state).repair(spec=spec, repo_summary={}, failures=[{'acceptance_id': 'A1', 'message': 'stuck'}])
    assert model.calls == 2                                                   # the repair round did ask the model again
    assert state.art_report.dropped == [], state.art_report.dropped
    assert state.art_report.sources == {r: 'provider' for r in ART.ART_ROLES}
    assert state.theme == 'green forest' and len(transport.calls) == 5        # the stored images, nothing paid again


def test_a_procedural_repair_round_still_takes_the_models_new_theme_as_on_main():
    from omni_prod.game_kit.builder import GameArchitect, GameGenerator, GameRepairer, GameState
    state = GameState(build_id='bld_r2')
    model = ScriptedModel('green forest', 'dark crystal cave')
    spec = GameArchitect(state).create_spec('a platformer in a forest')
    GameGenerator(model, state).generate(spec)
    GameRepairer(model, state).repair(spec=spec, repo_summary={}, failures=[{'acceptance_id': 'A1', 'message': 'stuck'}])
    assert state.theme == 'dark crystal cave'
    assert state.art_report.sources == {r: 'procedural' for r in ART.ART_ROLES}


def _resumed_at_spec(second_theme):
    """A build the janitor requeues from its 'spec' checkpoint: a NEW worker (fresh GameState), the SAME durable journal and
    store, and the generator asks the model again (review of #751, S3)."""
    from omni_prod.game_kit.builder import GameArchitect, GameGenerator, GameState
    journal, store = Durable(), MemoryArtifactStore()
    made, first = provider(journal=journal, store=store)
    st = GameState(build_id='bld_rs', art_source=ART.ProviderImageSource(made, build_id='bld_rs'))
    spec = GameArchitect(st).create_spec('a platformer in a forest')
    GameGenerator(ScriptedModel('green forest'), st).generate(spec)
    made2, second = provider(journal=journal, store=store)
    st2 = GameState(build_id='bld_rs', art_source=ART.ProviderImageSource(made2, build_id='bld_rs'))
    GameGenerator(ScriptedModel(second_theme), st2).generate(spec)
    return len(first.calls), len(second.calls), st2.art_report


def test_a_build_resumed_at_spec_keeps_the_stored_art_when_the_model_names_the_same_theme():
    paid, paid_again, report = _resumed_at_spec('green forest')
    assert paid == 5 and paid_again == 0
    assert report.sources == {r: 'provider' for r in ART.ART_ROLES}, report.dropped


def test_a_build_resumed_at_spec_whose_model_names_a_new_theme_pays_nothing_but_loses_the_art_and_says_why():
    """The stored images are NOT kept here: the new theme is a new anchor, a new request hash, and the journal refuses it.
    That is the behaviour the texts (STATUS.md, art.py) now state; it is recorded per role, never silent."""
    paid, paid_again, report = _resumed_at_spec('dark crystal cave')
    assert paid == 5 and paid_again == 0                                       # nothing is paid again
    assert report.sources == {r: 'procedural' for r in ART.ART_ROLES}
    assert len(report.dropped) == 5 and all('idempotency key reused' in d['reason'] for d in report.dropped), report.dropped


def test_the_texts_say_a_resumed_build_keeps_the_art_only_when_the_model_names_the_same_theme():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    for path in ('omni_prod/game_kit/art.py', 'STATUS.md'):
        text = ' '.join((root / path).read_text(encoding='utf-8').split())
        assert 'only when the model names the same art theme' in text, path
        assert 'a repair round or a resumed build gets the stored image and pays nothing again' not in text, path

# ---- the answer is checked, not the parameter ------------------------------------------------------------------------
@pytest.mark.parametrize('answer, why', [(jpeg, 'not a PNG'), (rgb_png, 'no alpha channel'),
                                         (opaque_rgba_png, 'of the image is see-through'), (backdrop_png, 'border'),
                                         (thin_frame_png, 'of the image is see-through')])
def test_an_answer_that_is_not_transparent_is_refused_named_and_the_sprite_drawn_procedurally(answer, why):
    journal = Durable()
    made, transport = provider(answers={OPAQUE_MODEL: jpeg(), CLEAR_MODEL: answer()}, journal=journal)
    source = ART.ProviderImageSource(made, build_id='bld_g3')
    defn, files, report = attach(source)
    for role in ART.TRANSPARENT_ROLES:
        assert report.sources[role] == 'procedural'
        reason = next(d['reason'] for d in report.dropped if d['role'] == role)
        assert 'not transparent' in reason and why in reason, reason
    assert report.sources['background'] == report.sources['ground'] == 'provider'
    # the refused image was made and may have been charged: its journal entry stays open and it is never asked again
    assert all(f'bld_g3:game-art:{r}:0' in journal._rows for r in ART.TRANSPARENT_ROLES)
    calls = len(transport.calls)
    _, _, again = attach(source)
    assert len(transport.calls) == calls, 'a refused transparent image was paid for again'
    assert all(again.sources[r] == 'procedural' for r in ART.TRANSPARENT_ROLES)


def test_the_check_image_safety_net_still_drops_a_jpeg_sprite_from_any_source():
    class Jpeg:
        def image(self, role, theme):
            return jpeg(), 'image/jpeg'
    _, _, report = attach(Jpeg())
    assert {d['role'] for d in report.dropped} == set(ART.TRANSPARENT_ROLES)
    assert all('transparency' in d['reason'] for d in report.dropped)


def test_transparency_reads_the_bytes():
    assert GI.transparency(sprite_png())['ok']
    for data in (jpeg(), rgb_png(), opaque_rgba_png(), backdrop_png(), thin_frame_png(), b'\x89PNG\r\n\x1a\n' + b'\0' * 40):
        seen = GI.transparency(data)
        assert not seen['ok'] and seen['reason']


# ---- no silent opaque image, unknown values raise ----------------------------------------------------------------------
def test_without_the_transparent_model_a_sprite_is_refused_before_any_call_never_made_opaque():
    made, transport = provider(env=NO_CLEAR)
    _, _, report = attach(ART.ProviderImageSource(made, build_id='bld_g4'))
    assert [c['model'] for c in transport.calls] == [OPAQUE_MODEL, OPAQUE_MODEL]        # background and ground only
    assert all('background' not in c['body']['generationConfig']['imageConfig'] for c in transport.calls)
    for role in ART.TRANSPARENT_ROLES:
        reason = next(d['reason'] for d in report.dropped if d['role'] == role)
        assert 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL is not set' in reason
        assert role not in report.asked


@pytest.mark.parametrize('change, words', [
    ({'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL': OPAQUE_MODEL}, 'documented transparency'),
    ({'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL': 'gemini-nano-banana-9'}, 'documented transparency'),
    ({'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': ''}, 'TRANSPARENT_MAXIMUM_USD'),
    ({'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': '0'}, 'TRANSPARENT_MAXIMUM_USD'),
    ({'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': 'abc'}, 'TRANSPARENT_MAXIMUM_USD'),
])
def test_an_unknown_transparent_model_or_a_missing_price_is_blocked_loudly(change, words):
    env = {**ENV, **change}
    assert GI.readiness(env)['status'] == 'BLOCKED' and words in GI.readiness(env)['reason']
    assert image_provider_readiness(env)['status'] == 'BLOCKED'
    with pytest.raises(ImageProviderNotConfigured, match=words):
        provider(env=env)


def test_an_unknown_background_value_raises_before_any_call():
    from omni_prod.capabilities import CapabilityRequirement
    made, transport = provider()
    req = CapabilityRequirement('x', 'media.image.generate', 'x', False, constraints={'prompt': 'a fox', 'background': 'clear'})
    with pytest.raises(ValueError, match='Unsupported image background'):
        made.submit(req, idempotency_key='k1')
    assert transport.calls == []


# ---- flag off: the opaque request is what main sent ------------------------------------------------------------------------
def test_an_opaque_request_is_byte_identical_to_mains_and_keeps_its_idempotency_hash():
    from omni_prod.capabilities import CapabilityRequirement
    store = MemoryArtifactStore()
    made, transport = provider(store=store)
    req = CapabilityRequirement('hero', 'media.image.generate', 'hero', True,
                                constraints={'prompt': 'An original blue door', 'aspect_ratio': '16:9'})
    made.collect(made.submit(req, idempotency_key='k-opaque'))
    main_body = {'contents': [{'role': 'user', 'parts': [{'text': 'An original blue door'}]}],
                 'generationConfig': {'responseModalities': ['IMAGE'], 'candidateCount': 1,
                                      'imageConfig': {'imageSize': '1K', 'aspectRatio': '16:9'}}}
    assert [c['raw'] for c in transport.calls] == [json.dumps(main_body).encode()]
    assert [c['model'] for c in transport.calls] == [OPAQUE_MODEL]
    task = hashlib.sha256((made.name + '\0k-opaque').encode()).hexdigest()
    manifest = json.loads(store.get_bytes('provider-results/google-image/' + task + '/manifest.json'))
    assert manifest['request_hash'] == hashlib.sha256(json.dumps(
        [OPAQUE_MODEL, 'hero', 'An original blue door', '16:9', 1]).encode()).hexdigest()


# ---- the worker: Google art for the owner's games only -------------------------------------------------------------------
def _engine_for(user_id, art):
    from omni_prod import worker_tasks
    seen = {}

    def fake_game_engine(gateway, **kw):
        seen.update(kw)
        return 'engine'
    jobs = mock.Mock()
    jobs.get_request.return_value = {'user_id': user_id, 'build_contract': {'output_family': 'game'},
                                     'economics_quote': {'components': {'llm_maximum_usd': '2'}}}      # an ordinary build's quote
    app = mock.Mock()
    app._v28.engine.workspace.storage = MemoryArtifactStore()
    env = {**ENV, 'OMNI_OUTPUT_GAME': 'all', 'OMNI_GAME_ART': art}
    with mock.patch.dict(os.environ, env), mock.patch('omni_prod.game_kit.builder.game_engine', fake_game_engine), \
            mock.patch('omni_prod.investor_app._v28', app._v28), mock.patch('omni_prod.investor_app._v28_pool', object()), \
            mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', lambda pool: Durable()), \
            mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', lambda: None):
        assert worker_tasks.game_engine_for(jobs, 'bld_w1', engine=object(), gateway=None) == 'engine'
    return seen['art_source']


def test_the_worker_asks_google_for_the_owners_game_art_with_transparent_sprites():
    source = _engine_for(OWNER_ACCOUNT_ID, 'owner')
    assert isinstance(source, ART.ProviderImageSource) and source.provider.transparent_model == CLEAR_MODEL
    transport = Transport({OPAQUE_MODEL: jpeg(), CLEAR_MODEL: sprite_png()})
    source.provider.urlopen = transport                                   # the network is the only double
    _, _, report = attach(source)
    assert report.sources == {r: 'provider' for r in ART.ART_ROLES}
    assert sorted(c['model'] for c in transport.calls) == sorted([OPAQUE_MODEL] * 2 + [CLEAR_MODEL] * 3)


@pytest.mark.parametrize('user_id', ['usr_someone_else', '', None])
def test_another_account_with_art_owner_builds_exactly_as_with_procedural_art(user_id):
    assert _engine_for(user_id, 'owner') is None
    assert _engine_for(user_id, 'procedural') is None


def test_an_unknown_art_mode_raises():
    with pytest.raises(ValueError, match='OMNI_GAME_ART'):
        _engine_for(OWNER_ACCOUNT_ID, 'owners')



def test_owner_art_with_no_image_provider_raises_and_names_the_mode_it_runs_in():
    """Review of #751, N4: the error named OMNI_GAME_ART=provider in owner mode too."""
    from omni_prod import worker_tasks
    jobs = mock.Mock()
    jobs.get_request.return_value = {'user_id': OWNER_ACCOUNT_ID, 'build_contract': {'output_family': 'game'},
                                     'economics_quote': {'components': {'llm_maximum_usd': '2'}}}      # an ordinary build's quote
    keep = {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_GOOGLE', 'OMNI_IMAGE', 'GEMINI', 'GOOGLE'))}
    with mock.patch.dict(os.environ, {**keep, 'OMNI_OUTPUT_GAME': 'all', 'OMNI_GAME_ART': 'owner'}, clear=True), \
            mock.patch('omni_prod.investor_app._v28_pool', None), \
            mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', lambda pool: Durable()):
        with pytest.raises(RuntimeError, match=r'^OMNI_GAME_ART=owner but no image provider is configured'):
            worker_tasks.game_engine_for(jobs, 'bld_w2', engine=object(), gateway=None)

# ---- the smoke: one transparent sprite, alpha verified ----------------------------------------------------------------------
sys.path.insert(0, str(ROOT / 'scripts'))
import google_image_smoke as smoke  # noqa: E402

SMOKE_ENV = {k: v for k, v in ENV.items() if k not in ('OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL', 'OMNI_ZERO_COST_MODE',
                                                      'OMNI_ALLOW_EXTERNAL_FALLBACK', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE')}


def _smoke(calls, answers):
    transport, lines = Transport(answers), []
    rc = smoke.main({**SMOKE_ENV, 'GOOGLE_IMAGE_SMOKE_CALLS': calls}, urlopen=transport, out=lines.append)
    return rc, lines, transport


def test_the_smoke_asks_one_transparent_sprite_of_the_new_model_and_reports_its_alpha():
    rc, lines, transport = _smoke('transparent', {CLEAR_MODEL: sprite_png(256)})
    assert rc == 0, lines
    assert [c['model'] for c in transport.calls] == [CLEAR_MODEL]
    assert transport.calls[0]['body']['generationConfig']['imageConfig']['background'] == 'TRANSPARENT'
    assert transport.calls[0]['body']['contents'][0]['parts'][0]['text'] == ART.prompt_for('player', smoke.SPRITE_THEME)
    text = '\n'.join(lines)
    for words in ('model=gemini-nano-banana-3', 'alpha_channel=true', 'cost_usd=0.0336', 'usageMetadata=', 'type=image/png'):
        assert words in text, words
    assert ENV['GEMINI_API_KEY'] not in text


@pytest.mark.parametrize('answer', [jpeg, rgb_png, opaque_rgba_png, thin_frame_png])
def test_the_smoke_names_an_answer_that_is_not_transparent_and_fails(answer):
    rc, lines, transport = _smoke('transparent', {CLEAR_MODEL: answer(256)})
    assert rc == 1 and len(transport.calls) == 1
    assert lines == [line for line in lines if line.startswith('::error')] and 'NOT_TRANSPARENT' in lines[0]


def test_the_smoke_makes_two_calls_only_when_both_are_asked_for_and_refuses_an_unknown_choice():
    rc, _, transport = _smoke('both', {OPAQUE_MODEL: jpeg(), CLEAR_MODEL: sprite_png(256)})
    assert rc == 0 and [c['model'] for c in transport.calls] == [OPAQUE_MODEL, CLEAR_MODEL]
    rc, _, transport = _smoke('opaque', {OPAQUE_MODEL: jpeg()})
    assert rc == 0 and [c['model'] for c in transport.calls] == [OPAQUE_MODEL]
    rc, lines, transport = _smoke('all', {OPAQUE_MODEL: jpeg(), CLEAR_MODEL: sprite_png()})
    assert rc == 1 and transport.calls == [] and 'BAD_CALLS' in lines[0]


def test_the_workflow_defaults_to_one_transparent_call_on_the_new_model_at_the_approved_price():
    import yaml
    wf = yaml.safe_load((ROOT / '.github/workflows/google-image-smoke.yml').read_text())
    on = wf.get(True, wf.get('on'))
    calls = on['workflow_dispatch']['inputs']['calls']
    assert calls['default'] == 'transparent' and calls['options'] == ['transparent', 'opaque', 'both', 'sample_sheet']
    step = [s for s in wf['jobs']['smoke']['steps'] if 'secrets.' in json.dumps(s)][0]
    assert step['env']['OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL'] == CLEAR_MODEL
    assert step['env']['OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD'] == '0.0336'
    assert step['env']['GOOGLE_IMAGE_SMOKE_CALLS'] == '${{ inputs.calls }}'



# ---- consistency: one style anchor, the player first, optionally the player as reference (the owner 2026-12-14) -------
ANCHOR = 'Pixar-style 3D cartoon, soft studio lighting; a cheerful forest adventure with a small fox hero'


def _prompts(transport):
    return [c['body']['contents'][0]['parts'][0]['text'] for c in transport.calls]


def test_every_role_prompt_starts_with_the_style_anchor_verbatim():
    made, transport = provider()
    _, _, report = attach(ART.ProviderImageSource(made, build_id='bld_c1'), theme=ANCHOR)
    assert len(transport.calls) == 5
    assert all(p.startswith(ANCHOR + '\n') for p in _prompts(transport)), _prompts(transport)
    assert report.to_dict()['anchor_sha256'] == hashlib.sha256(ANCHOR.encode()).hexdigest()
    bible = {r: 'BIBLE ' + r + ' description' for r in ART.ART_ROLES}            # the character bible's per-role prompts
    made, transport = provider()
    attach(ART.ProviderImageSource(made, build_id='bld_c2', role_prompts=bible), theme=ANCHOR)
    for text in _prompts(transport):
        role = text.split('BIBLE ')[1].split(' ')[0]
        assert text.startswith(ANCHOR + '\nBIBLE ' + role + ' description\n')


def test_an_anchor_is_never_cut_and_an_unknown_role_prompt_raises():
    with pytest.raises(ValueError, match='over'):
        ART.prompt_for('player', 'x' * (ART.MAX_ANCHOR_CHARS + 1))
    with pytest.raises(ValueError, match='unknown roles'):
        ART.ProviderImageSource(object(), build_id='b', role_prompts={'boss': 'x'})


def test_the_player_is_generated_first_and_the_files_keep_their_order():
    made, transport = provider()
    defn, _, report = attach(ART.ProviderImageSource(made, build_id='bld_c3'), theme=ANCHOR)
    first = transport.calls[0]
    assert first['model'] == CLEAR_MODEL and 'hero of this game' in first['body']['contents'][0]['parts'][0]['text']
    assert report.order == list(ART.GENERATION_ORDER) and report.order[0] == 'player'
    assert [report.asked[r]['position'] for r in report.order] == [1, 2, 3, 4, 5]
    assert list(defn['art']) == list(ART.ART_ROLES)                         # game.json as before: the schema's order
    assert report.to_dict()['alpha'] == {'player': True, 'enemy': True, 'item': True, 'background': False, 'ground': False}


def test_by_default_no_reference_image_is_sent():
    made, transport = provider()
    _, _, report = attach(ART.ProviderImageSource(made, build_id='bld_c4'), theme=ANCHOR)
    assert all(len(c['body']['contents'][0]['parts']) == 1 for c in transport.calls)
    assert report.to_dict()['reference_used'] == []


def test_with_reference_player_the_players_image_is_the_reference_of_the_other_four():
    made, transport = provider()
    defn, files, report = attach(ART.ProviderImageSource(made, build_id='bld_c5', reference='player'), theme=ANCHOR)
    player = files[defn['art']['player']][0]
    assert len(transport.calls[0]['body']['contents'][0]['parts']) == 1          # the player itself: no reference
    for call in transport.calls[1:]:
        parts = call['body']['contents'][0]['parts']
        assert parts[0]['text'].startswith(ANCHOR + '\n') and 'attached image is the hero' in parts[0]['text']
        assert parts[1]['inlineData'] == {'mimeType': 'image/png', 'data': base64.b64encode(player).decode()}
    assert report.to_dict()['reference_used'] == ['background', 'enemy', 'ground', 'item']



def test_a_player_image_that_check_image_refuses_is_never_the_reference_of_the_others():
    """art.py: the player becomes the reference only after check_image passes (review of #751, N3). An 8 px sprite is a
    transparent PNG to Google's check (clear border) and below MIN_SIDE to check_image: the player is drawn procedurally,
    and no other role is sent its refused bytes."""
    made, transport = provider(answers={OPAQUE_MODEL: jpeg(), CLEAR_MODEL: sprite_png(8)})
    _, _, report = attach(ART.ProviderImageSource(made, build_id='bld_c6', reference='player'), theme=ANCHOR)
    assert report.sources['player'] == 'procedural'
    assert any(d['role'] == 'player' and 'outside' in d['reason'] for d in report.dropped), report.dropped
    assert len(transport.calls) == 5
    assert all(len(c['body']['contents'][0]['parts']) == 1 for c in transport.calls)
    assert report.to_dict()['reference_used'] == []

@pytest.mark.parametrize('value', ['on', 'enemy', 'yes'])
def test_an_unknown_reference_value_raises(value):
    with pytest.raises(ValueError, match='OMNI_GAME_ART_REFERENCE'):
        ART.ProviderImageSource(object(), build_id='b', reference=value)
    with mock.patch.dict(os.environ, {'OMNI_GAME_ART_REFERENCE': value}):
        with pytest.raises(ValueError, match='OMNI_GAME_ART_REFERENCE'):
            _engine_for(OWNER_ACCOUNT_ID, 'owner')


def test_a_reference_changes_the_idempotency_hash_and_a_bad_one_raises_before_any_call():
    from omni_prod.capabilities import CapabilityRequirement
    made, transport = provider()
    good = ART.requirement_for('enemy', ANCHOR, reference=(sprite_png(), 'image/png'))
    made.submit(good, idempotency_key='k-ref')
    with pytest.raises(ValueError, match='reused for a different request'):        # same key, no reference: another request
        made.submit(ART.requirement_for('enemy', ANCHOR), idempotency_key='k-ref')
    with pytest.raises(ValueError, match='reused for a different request'):        # same prompt, another reference image
        made.submit(ART.requirement_for('enemy', ANCHOR, reference=(sprite_png(256), 'image/png')), idempotency_key='k-ref')
    bad = CapabilityRequirement('x', 'media.image.generate', 'x', False, constraints={
        'prompt': 'a fox', 'background': 'transparent', 'reference_image': {'mime': 'image/png', 'data': 'bm90IGFuIGltYWdl'}})
    with pytest.raises(ValueError, match='not a PNG'):
        made.submit(bad, idempotency_key='k-bad')
    assert len(transport.calls) == 1


# ---- the sample sheet: A independent, B anchored + reference, ten images, capped -----------------------------------------
SHEET_KEY = 'AIzaSyA-fake-key-0123456789abcdefghijklmnop'


def _sheet(tmp_path, answers, **env):
    transport, lines = Transport(answers), []
    run_env = {**SMOKE_ENV, 'GEMINI_API_KEY': SHEET_KEY, 'GOOGLE_IMAGE_SMOKE_CALLS': 'sample_sheet',
               'GOOGLE_IMAGE_SMOKE_SHEET_DIR': str(tmp_path / 'sheet'), **env}
    rc = smoke.main(run_env, urlopen=transport, out=lines.append)
    return rc, lines, transport


def test_the_sheet_makes_ten_images_a_independent_and_b_anchored_with_the_player_as_reference(tmp_path):
    rc, lines, transport = _sheet(tmp_path, {OPAQUE_MODEL: jpeg(), CLEAR_MODEL: sprite_png(256)})
    assert rc == 0, lines
    assert len(transport.calls) == 10
    a, b = transport.calls[:5], transport.calls[5:]
    assert not any(_prompts(type('T', (), {'calls': a})())[i].startswith(smoke.SHEET_ANCHOR) for i in range(5))
    assert all(t.startswith(smoke.SHEET_ANCHOR + '\n') for t in _prompts(type('T', (), {'calls': b})()))
    assert all(len(c['body']['contents'][0]['parts']) == 1 for c in a + b[:1])     # no reference in A, nor for B's player
    player = base64.b64encode(sprite_png(256)).decode()
    assert all(c['body']['contents'][0]['parts'][1]['inlineData']['data'] == player for c in b[1:])
    sheet = json.loads((tmp_path / 'sheet' / 'sheet.json').read_text())
    assert [(r['set'], r['role']) for r in sheet['images']] == [(s, r) for s in 'AB' for r in smoke.SHEET_ROLES]
    assert sheet['total_cost_usd'] == '0.3360' and sheet['planned_images'] == 10 and sheet['http_calls'] == 10
    for row in sheet['images']:
        assert (tmp_path / 'sheet' / row['file']).read_bytes()
        assert row['alpha_channel'] is (row['role'] in ART.TRANSPARENT_ROLES)
    text = '\n'.join(lines) + (tmp_path / 'sheet' / 'sheet.json').read_text()
    assert SHEET_KEY not in text


def test_a_sprite_without_alpha_is_kept_to_be_seen_said_loudly_and_fails_the_run(tmp_path):
    rc, lines, transport = _sheet(tmp_path, {OPAQUE_MODEL: jpeg(), CLEAR_MODEL: jpeg()})
    assert rc == 1 and len(transport.calls) == 10
    errors = [line for line in lines if line.startswith('::error')]
    assert len(errors) == 6 and all('WITHOUT a real transparent background' in e for e in errors)
    sheet = json.loads((tmp_path / 'sheet' / 'sheet.json').read_text())
    assert all(r['file'].endswith('.jpg') and r['alpha_channel'] is False for r in sheet['images'])


@pytest.mark.parametrize('env, sets, words', [({'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': '0.1'}, None, 'would cost'),
                                              ({'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': '0.001',
                                                'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.001'}, ('A', 'B', 'C'), 'images planned')])
def test_the_sheet_refuses_over_its_caps_before_any_call(tmp_path, env, sets, words):
    patch = mock.patch.object(smoke, 'SHEET_SETS', sets) if sets else mock.patch.dict(os.environ, {})
    with patch, mock.patch.object(smoke.plan_sheet, '__defaults__', (sets or smoke.SHEET_SETS,)):
        rc, lines, transport = _sheet(tmp_path, {OPAQUE_MODEL: jpeg(), CLEAR_MODEL: sprite_png(256)}, **env)
    assert rc == 1 and transport.calls == [] and 'OVER_CAP' in lines[0] and words in lines[0]


def test_a_failure_carrying_the_key_is_redacted_in_the_lines_and_the_sheet(tmp_path):
    def leaking(req, **kw):
        raise ValueError('boom ' + SHEET_KEY)
    lines = []
    rc = smoke.main({**SMOKE_ENV, 'GEMINI_API_KEY': SHEET_KEY, 'GOOGLE_IMAGE_SMOKE_CALLS': 'sample_sheet',
                     'GOOGLE_IMAGE_SMOKE_SHEET_DIR': str(tmp_path / 'sheet')}, urlopen=leaking, out=lines.append)
    assert rc == 1
    text = '\n'.join(lines) + (tmp_path / 'sheet' / 'sheet.json').read_text()
    assert 'boom' in text and SHEET_KEY not in text
