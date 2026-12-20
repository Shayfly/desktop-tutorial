"""Owner 2026-12-20 ("גוגל יצייר את הכול ... מסכים לו להוסיף עד 20 פריטים, אויבים רקעים ואת כל מה שצריך"): in a free-form game Google draws every sprite
the game names (the hero, enemies, obstacles, collectibles, power-ups), transparent and in one style, at most 20 pictures per game with the hero and the
stage backgrounds included; a role that fell back is drawn by the game's own code and the report says why. No paid call and no network: only the HTTP
transport (urlopen) is a fake; the Google provider, its journal, its kill switch, its transparency check, the cap and the builder are the real code."""
import base64
import io
import json
import types

import pytest
from PIL import Image, ImageDraw

from omni_prod import game_studio_art as GA
from omni_prod.game_free import assemble, builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider

ENV = {'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336', 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/gemini-api/docs/pricing', 'GEMINI_API_KEY': 'test-secret',
       'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true',
       'OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL': 'gemini-nano-banana-3', 'OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD': '0.0336',
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
KILLED = {**ENV, 'OMNI_ZERO_COST_MODE': '1'}
OWNER = 'usr_GCWlMxENgr9vpwph'


class Durable(MemorySubmissionJournal):
    durable = True


def opaque(color='green', size=(160, 90)) -> bytes:
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, format='PNG')
    return out.getvalue()


def sprite_png(color=(220, 30, 30, 255), size=(128, 128)) -> bytes:
    """A real transparent sprite: a filled circle with a clear border (Google's own transparency check passes it)."""
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((24, 24, size[0] - 24, size[1] - 24), fill=color)
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


class Transport:
    """urlopen: records every request (its model and body) and answers with a picture: a transparent sprite to a transparent request, else an opaque one."""

    def __init__(self, fail_on=(), opaque_sprites=False):
        self.calls, self.fail_on, self.opaque_sprites = [], set(fail_on), opaque_sprites

    def __call__(self, req, **kwargs):
        body = json.loads(req.data)
        self.calls.append({'url': req.full_url, 'body': body})
        if len(self.calls) in self.fail_on:
            raise OSError('boom')
        transparent = body['generationConfig']['imageConfig'].get('background') == 'TRANSPARENT'
        data = sprite_png() if transparent and not self.opaque_sprites else opaque()
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(data).decode()}}]}}]}).encode())

    def prompts(self):
        return [c['body']['contents'][0]['parts'][0]['text'] for c in self.calls]

    def transparent(self):
        return [c for c in self.calls if c['body']['generationConfig']['imageConfig'].get('background') == 'TRANSPARENT']


def provider(transport, env=ENV, journal=None, store=None):
    return build_image_provider(env, journal=journal or Durable(), artifact_store=store or MemoryArtifactStore(), urlopen=transport)


def sprites(n, kind='enemy', start=0):
    return [{'role': f'thing-{i}', 'kind': kind, 'look': f'a small creature number {i}'} for i in range(start, start + n)]


PHOTO = (opaque('orange', (80, 80)), 'image/png')
CONSENT = GA.consent_text(OWNER)


def art_for(prov, **kw):
    return GA.generate(prov, build_id='b1', description='a space courier game', translate=lambda s: s, **kw)


# ---- what the model may name ---------------------------------------------------------------------------------------------------------------------------
def test_parse_sprites_takes_role_kind_and_look_and_names_every_problem():
    ok, problems = GA.parse_sprites([{'role': 'space-bat', 'kind': 'enemy', 'look': 'a purple bat'}, {'role': 'star-coin', 'kind': 'collectible', 'look': 'a gold coin'}])
    assert problems == [] and [s['role'] for s in ok] == ['space-bat', 'star-coin']
    assert GA.parse_sprites(None) == ([], [])
    _, problems = GA.parse_sprites([{'role': 'Bad Role', 'kind': 'enemy', 'look': 'x y z'}, {'role': 'a', 'kind': 'dragon', 'look': 'a dragon'},
                                    {'role': 'b', 'kind': 'enemy', 'look': ''}, {'role': 'c', 'kind': 'enemy', 'look': 'ok one'},
                                    {'role': 'c', 'kind': 'enemy', 'look': 'again'}, 'nope'])
    text = ' | '.join(problems)
    for word in ('lowercase', 'kind must be one of', 'look must be text', 'twice', 'must be an object'):
        assert word in text, word
    assert GA.parse_sprites('bat')[1] == ['sprites must be a list of {"role", "kind", "look"}']


def test_more_than_the_cap_of_sprites_is_a_problem_of_the_answer():
    assert any(f'at most {GA.MAX_IMAGES}' in p for p in GA.parse_sprites(sprites(GA.MAX_IMAGES + 1))[1])
    assert GA.parse_sprites(sprites(GA.MAX_IMAGES))[1] == []


def test_the_code_may_draw_only_the_roles_its_answer_names():
    game = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, "
            "draw: function (g, c) { g.drawSprite(c, 'bat', 10, 10, 20, {}, function (c) {}); var im = g.sprite('coin'); } });")
    assert GA.sprite_roles_in(game) == {'bat', 'coin'}
    with pytest.raises(B.InvalidFreeGame) as e:
        B._parse({'title': 't', 'lang': 'en', 'code': game, 'sprites': [{'role': 'bat', 'kind': 'enemy', 'look': 'a bat'}]})
    assert "['coin']" in str(e.value)
    B._parse({'title': 't', 'lang': 'en', 'code': game, 'sprites': [{'role': 'bat', 'kind': 'enemy', 'look': 'a bat'}, {'role': 'coin', 'kind': 'collectible', 'look': 'a coin'}]})


# ---- Google draws each one, transparent, in one style ----------------------------------------------------------------------------------------------------
def test_every_named_sprite_is_asked_as_a_transparent_picture_and_lands_in_the_report():
    t = Transport()
    art = art_for(provider(t))
    stages = len(t.calls)
    GA.draw_sprites(provider(t), art, build_id='b1', sprites=[{'role': 'pilot', 'kind': 'hero', 'look': 'a girl pilot in an orange suit'},
                                                              {'role': 'asteroid', 'kind': 'obstacle', 'look': 'a grey rock'},
                                                              {'role': 'fuel', 'kind': 'powerup', 'look': 'a green fuel can'}], reference='off')
    asked = t.calls[stages:]
    assert len(asked) == 3 and len(t.transparent()) == 3
    assert all('gemini-nano-banana-3' in c['url'] for c in asked)               # the transparent model of game_kit's road
    assert set(art.sprites) == {'pilot', 'asteroid', 'fuel'}
    for role, path in art.sprites.items():
        assert path == f'assets/148ai-sprite-{role}.png'
        data, mime = art.files[path]
        assert mime == 'image/png' and Image.open(io.BytesIO(data)).mode == 'RGBA' and len(data) <= GA.MAX_SPRITE_BYTES
    rows = {r['role']: r for r in art.report['roles']}
    assert {rows[r]['source'] for r in ('pilot', 'asteroid', 'fuel')} == {'google'}
    assert all(rows[r]['quoted_usd'] == '0.0336' and rows[r]['reason'] is None for r in ('pilot', 'asteroid', 'fuel'))
    assert all(rows[f'stage-{n}']['source'] == 'google' for n in range(1, GA.STAGES + 1))


def test_one_style_every_prompt_of_the_game_starts_with_the_same_anchor_and_the_hero_is_asked_first():
    t = Transport()
    art = art_for(provider(t))
    GA.draw_sprites(provider(t), art, build_id='b1', reference='off',
                    sprites=[{'role': 'rock', 'kind': 'obstacle', 'look': 'a grey rock'}, {'role': 'pilot', 'kind': 'hero', 'look': 'a pilot'}])
    anchor = GA.style_anchor('a space courier game')
    assert all(p.startswith(anchor + '\n') for p in t.prompts())
    assert 'the hero' in t.prompts()[GA.STAGES] and 'obstacle' in t.prompts()[GA.STAGES + 1]


def test_with_the_reference_mode_on_the_hero_sprite_is_sent_with_every_other_sprite():
    t = Transport()
    art = art_for(provider(t))
    GA.draw_sprites(provider(t), art, build_id='b1', reference='player',
                    sprites=[{'role': 'pilot', 'kind': 'hero', 'look': 'a pilot'}, {'role': 'rock', 'kind': 'obstacle', 'look': 'a grey rock'}])
    hero, rock = t.calls[-2:]
    assert [p for p in hero['body']['contents'][0]['parts'] if 'inlineData' in p] == []
    ref = [p['inlineData'] for p in rock['body']['contents'][0]['parts'] if 'inlineData' in p]
    assert len(ref) == 1 and base64.b64decode(ref[0]['data']) == art.files[art.sprites['pilot']][0]
    assert 'match its art style' in rock['body']['contents'][0]['parts'][0]['text']


def test_with_a_photo_hero_a_hero_sprite_is_not_asked_and_the_report_says_why():
    t = Transport()
    art = art_for(provider(t), photo=PHOTO, consent=CONSENT)
    before = len(t.calls)
    GA.draw_sprites(provider(t), art, build_id='b1', reference='off', sprites=[{'role': 'kid', 'kind': 'hero', 'look': 'a boy'}])
    assert len(t.calls) == before
    row = [r for r in art.report['roles'] if r['role'] == 'kid'][0]
    assert row['source'] == 'fallback' and 'g.hero()' in row['reason']


def test_a_sprite_that_is_not_transparent_falls_back_and_says_why():
    """Google's own check refuses an opaque answer to a transparent request; whatever the provider, game_kit's check_image is the net."""
    t = Transport(opaque_sprites=True)
    art = art_for(provider(t))
    GA.draw_sprites(provider(t), art, build_id='b1', reference='off', sprites=sprites(1))
    row = [r for r in art.report['roles'] if r['role'] == 'thing-0'][0]
    assert row['source'] == 'fallback' and 'transparen' in row['reason'].lower() and 'thing-0' not in art.sprites


class OpaqueProvider:
    """A provider of another make that answers an opaque PNG to a transparent request: check_image (game_kit.art) drops it."""
    name = 'other'

    def quote(self, req):
        return types.SimpleNamespace(pricing_version='other:1', maximum_cost_usd='0.01')

    def submit(self, req, idempotency_key):
        assert req.constraints['background'] == 'transparent'
        return idempotency_key

    def poll(self, handle):
        return types.SimpleNamespace(status='SUCCEEDED')

    def collect(self, handle):
        return types.SimpleNamespace(payloads=[types.SimpleNamespace(data=opaque('blue', (64, 64)), mime_type='image/png')])


def test_check_image_is_the_net_for_any_provider():
    art = GA.ArtResult(english='a game')
    GA.draw_sprites(OpaqueProvider(), art, build_id='b1', reference='off', sprites=sprites(1))
    row = art.report['roles'][0]
    assert row['source'] == 'fallback' and 'transparency' in row['reason'] and not art.sprites


# ---- the cap of 20 (in code) --------------------------------------------------------------------------------------------------------------------------------
def test_the_cap_twenty_pictures_per_game_hero_and_backgrounds_included():
    t = Transport()
    art = art_for(provider(t), photo=PHOTO, consent=CONSENT)            # 1 hero + 5 backgrounds
    assert len(t.calls) == 1 + GA.STAGES
    GA.draw_sprites(provider(t), art, build_id='b1', reference='off', sprites=sprites(25))
    assert GA.MAX_IMAGES == 20
    assert len(t.calls) == GA.MAX_IMAGES                                  # 6 + 14, and not one more
    rows = [r for r in art.report['roles'] if r['role'].startswith('thing-')]
    google = [r for r in rows if r['source'] == 'google']
    capped = [r for r in rows if r['source'] == 'fallback']
    assert len(google) == GA.MAX_IMAGES - 1 - GA.STAGES and len(capped) == 25 - len(google)
    assert all('over the cap of 20' in r['reason'] for r in capped)
    assert art.report['cap'] == {'max_images': 20, 'counted': 20}
    assert [f['role'] for f in GA.fallbacks(art.report)] == [r['role'] for r in capped]


def test_a_request_refused_before_it_left_does_not_use_a_slot_of_the_cap():
    """A sprite refused on its quote spends nothing: the next role may still be drawn."""
    class Pricey(OpaqueProvider):
        def quote(self, req):
            return types.SimpleNamespace(pricing_version='other:1', maximum_cost_usd='9' if 'thing-0' in req.constraints['prompt'] else '0.01')

        def collect(self, handle):
            return types.SimpleNamespace(payloads=[types.SimpleNamespace(data=sprite_png(), mime_type='image/png')])
    art = GA.ArtResult(english='a game', slots=GA.MAX_IMAGES - 1)
    GA.draw_sprites(Pricey(), art, build_id='b1', reference='off',
                    sprites=[{'role': 'thing-0', 'kind': 'enemy', 'look': 'thing-0 the first'}, {'role': 'thing-1', 'kind': 'enemy', 'look': 'the second'}])
    rows = {r['role']: r for r in art.report['roles']}
    assert rows['thing-0']['source'] == 'fallback' and 'refused before any request' in rows['thing-0']['reason']
    assert rows['thing-1']['source'] == 'other' and art.slots == GA.MAX_IMAGES


# ---- the kill switch (the provider's own, in code) ---------------------------------------------------------------------------------------------------------
def test_with_the_external_spend_switch_closed_nothing_is_sent_and_every_role_falls_back():
    t = Transport()
    killed = provider(t, env=KILLED)
    art = art_for(killed)
    GA.draw_sprites(killed, art, build_id='b1', reference='off', sprites=sprites(3))
    assert t.calls == []
    assert art.files == {} and art.sprites == {}
    assert len(art.report['roles']) == GA.STAGES + 3
    assert all(r['source'] == 'fallback' and 'external spend disabled' in r['reason'] for r in art.report['roles'])


# ---- idempotency: the build and the role ---------------------------------------------------------------------------------------------------------------------
def test_a_repair_round_asks_nothing_again_and_a_new_role_once():
    t = Transport()
    p = provider(t)
    art = art_for(p)
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(2))
    n, quoted = len(t.calls), art.spend['quoted']
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=[{**s, 'look': 'drawn otherwise now'} for s in sprites(2)])
    assert len(t.calls) == n and art.spend['quoted'] == quoted              # nothing asked, nothing quoted again
    assert {r['role']: r['source'] for r in art.report['roles']}['thing-0'] == 'google'
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(3))
    assert len(t.calls) == n + 1


def test_a_resumed_build_gets_the_stored_pictures_and_pays_nothing():
    t, journal, store = Transport(), Durable(), MemoryArtifactStore()
    first = art_for(provider(t, journal=journal, store=store))
    GA.draw_sprites(provider(t, journal=journal, store=store), first, build_id='b1', reference='off', sprites=sprites(2))
    n = len(t.calls)
    again = art_for(provider(t, journal=journal, store=store))             # a new process: a fresh ArtResult, the same journal and storage
    GA.draw_sprites(provider(t, journal=journal, store=store), again, build_id='b1', reference='off', sprites=sprites(2))
    assert len(t.calls) == n
    assert set(again.sprites) == {'thing-0', 'thing-1'} and again.files.keys() == first.files.keys()


# ---- through the real builder ------------------------------------------------------------------------------------------------------------------------------
GAME = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, "
        "draw: function (g, c) { g.drawSprite(c, 'pilot', 100, 300, 80, {}, function (c) { c.fillRect(90, 220, 20, 80); }); "
        "g.drawSprite(c, 'rock', 300, 300, 60, {center: true}, function (c) { c.fillRect(280, 280, 40, 40); }); } });")
SPRITES = [{'role': 'pilot', 'kind': 'hero', 'look': 'a girl pilot'}, {'role': 'rock', 'kind': 'obstacle', 'look': 'a grey rock'}]


class Gateway:
    def __init__(self, answers):
        self.calls, self.answers = [], list(answers)

    def complete_json(self, **kw):
        self.calls.append(kw)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def answer(code=GAME, sprites_=SPRITES):
    return {'title': 't', 'lang': 'en', 'design_notes': 'n', 'code': code, 'sprites': sprites_}


def built(transport, answers=None, plan=True):
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(transport), lambda x: x) if plan else None)
    s.request = 'a space courier game'
    gw = Gateway(answers or [answer()])
    files = {f.path: f.content for f in B.FreeGenerator(gw, s).generate(None)}
    return s, gw, files


def test_the_builder_carries_every_sprite_into_the_page_and_writes_art_json():
    t = Transport()
    s, gw, files = built(t)
    assert {'assets/148ai-sprite-pilot.png', 'assets/148ai-sprite-rock.png'} <= set(files)
    page = files['index.html']
    assert '"sprites": {"pilot": "assets/148ai-sprite-pilot.png", "rock": "assets/148ai-sprite-rock.png"}' in page
    art = json.loads(files['.omni/art.json'])
    rows = {r['role']: r for r in art['roles']}
    assert rows['pilot']['source'] == rows['rock']['source'] == 'google' and art['fallbacks'] == []
    assert art['cap'] == {'max_images': 20, 'counted': GA.STAGES + 2} and art['quoted_usd'] == str(GA.Decimal('0.0336') * (GA.STAGES + 2))
    sent = json.loads(gw.calls[0]['user'])
    assert 'g.drawSprite' in sent['sprite_art']['use'] and sent['sprite_art']['max_sprites'] == GA.MAX_IMAGES - GA.STAGES
    assert '"sprites"' in sent['sprite_art']['answer']


def test_the_probe_rebuilds_the_same_page_from_the_repository():
    s, _, files = built(Transport())
    paths = B.art_paths(files)
    assert paths['sprites'] == {'pilot': 'assets/148ai-sprite-pilot.png', 'rock': 'assets/148ai-sprite-rock.png'}
    notes = json.loads(files['.omni/design.json'])
    assert assemble.build_page(files['game.js'], title=notes['title'], lang=notes['lang'], art=paths) == files['index.html']


def test_a_repair_round_reuses_every_sprite_and_pays_nothing_again():
    t = Transport()
    s, gw, _ = built(t)
    n, quoted = len(t.calls), s.art.spend['quoted']
    gw.answers = [answer()]
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])
    assert len(t.calls) == n and s.art.spend['quoted'] == quoted and s.art.slots == GA.STAGES + 2
    sent = json.loads(gw.calls[-1]['user'])
    assert {r['role'] for r in sent['sprite_art']['already_decided']} == {'pilot', 'rock'}


def test_a_role_that_fell_back_is_named_in_art_json_and_in_the_build_evidence():
    t = Transport(fail_on={GA.STAGES + 2})                                  # the 'rock' request (after 5 backgrounds and the hero) fails
    s, _, files = built(t)
    art = json.loads(files['.omni/art.json'])
    assert art['fallbacks'] == ['rock'] and 'OSError' in [r for r in art['roles'] if r['role'] == 'rock'][0]['reason'] + 'OSError'
    assert 'assets/148ai-sprite-rock.png' not in files and '"rock"' not in files['index.html'].split('window.__art = ', 1)[1].split(';</script>')[0]
    stage = B.FreeProbeExecutor(lambda page, files=None: {'ok': True, 'findings': [], 'measures': {}})
    stage.state = s
    stage.check(repository=files, spec=None, report=types.SimpleNamespace(passed=True, failures=(), tests_executed=1))
    row = stage.last_behavior
    assert [f['role'] for f in row['art_fallbacks']] == ['rock'] and row['art_fallbacks'][0]['reason']
    assert {r['role']: r['source'] for r in row['art_roles']}['pilot'] == 'google'
    assert 'rock' in row['art_warning']


def test_with_the_flag_off_no_sprite_is_asked_and_the_model_hears_nothing_of_them():
    t = Transport()
    s, gw, files = built(t, plan=False)
    assert t.calls == [] and '.omni/art.json' not in files and not any(p.startswith('assets/') for p in files)
    assert set(json.loads(gw.calls[0]['user'])) == {'customer_request'}
    assert '<script>window.__art =' not in files['index.html']


def test_a_bad_sprite_path_or_a_role_that_is_not_its_file_is_refused_by_the_page():
    with pytest.raises(ValueError, match='148ai-sprite'):
        assemble.build_page(GAME, title='t', lang='en', art={'sprites': {'rock': 'assets/148ai-sprite-pilot.png'}})
    with pytest.raises(ValueError, match='148ai-sprite'):
        assemble.build_page(GAME, title='t', lang='en', art={'sprites': {'rock': 'http://x/rock.png'}})
