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


@pytest.fixture(autouse=True)
def _count_cap_is_tested_apart_from_the_money_cap(monkeypatch):
    """These tests are about the COUNT cap (MAX_IMAGES, 40 since the owner's order of 2026-12-21). 40 pictures at the worker's 0.0336 USD quote 1.344 USD, over
    MAX_BUILD_USD (1.00, money: the owner's to raise); the money ceiling has its own test, tests/test_game_free_world_art.py, with the real value."""
    monkeypatch.setattr(GA, 'MAX_BUILD_USD', GA.Decimal('2.00'))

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
        B._parse({'title': 't', 'lang': 'en', 'code': game, 'sprites': [{'role': 'bat', 'kind': 'enemy', 'look': 'a bat'}]}, sprites_known=set())
    assert "['coin']" in str(e.value)
    B._parse({'title': 't', 'lang': 'en', 'code': game, 'sprites': [{'role': 'bat', 'kind': 'enemy', 'look': 'a bat'}, {'role': 'coin', 'kind': 'collectible', 'look': 'a coin'}]},
             sprites_known=set())
    # a repair answer may draw a role this build already decided without naming it again (the review of #842, S6)
    B._parse({'title': 't', 'lang': 'en', 'code': game, 'sprites': [{'role': 'bat', 'kind': 'enemy', 'look': 'a bat'}]}, sprites_known={'coin'})


def test_with_no_art_plan_the_answer_is_parsed_exactly_as_on_main():
    """The review of #842, S5: the flag off equals main. An unnamed role, a bad `sprites` list: neither is a problem without an art plan."""
    game = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, init: function (g) {}, update: function (g, dt, i) {}, "
            "draw: function (g, c) { g.drawSprite(c, 'bat', 10, 10, 20, {}, function (c) {}); } });")
    assert B._parse({'title': 't', 'lang': 'en', 'code': game, 'sprites': 'not a list'})[3] == game
    s = B.FreeState(build_id='b0')
    s.request = 'a game'
    gw = Gateway([answer(code=game, sprites_=[{'role': 'Bad Role', 'kind': 'x', 'look': ''}])])
    B.FreeGenerator(gw, s).generate(None)
    assert s.sprites == [] and s.art is None and len(gw.calls) == 1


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
    GA.draw_sprites(provider(t), art, build_id='b1', reference='off', parallel=1,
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
def test_the_cap_forty_pictures_per_game_hero_and_backgrounds_included():
    t = Transport()
    p = provider(t)
    art = art_for(p, photo=PHOTO, consent=CONSENT)                       # 1 hero + 5 backgrounds
    assert len(t.calls) == 1 + GA.STAGES
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(GA.MAX_IMAGES + 5))
    assert GA.MAX_IMAGES == 40                                            # the owner 2026-12-21 (it was 20 on 2026-12-20)
    assert len(t.calls) == GA.MAX_IMAGES                                  # 6 + 34, and not one more
    rows = [r for r in art.report['roles'] if r['role'].startswith('thing-')]
    google = [r for r in rows if r['source'] == 'google']
    capped = [r for r in rows if r['source'] == 'fallback']
    assert len(google) == GA.MAX_IMAGES - 1 - GA.STAGES and len(capped) == GA.MAX_IMAGES + 5 - len(google)
    assert all(f'over the cap of {GA.MAX_IMAGES}' in r['reason'] for r in capped)
    assert art.report['cap'] == {'max_images': 40, 'counted': 40}
    assert [f['role'] for f in GA.fallbacks(art.report)] == [r['role'] for r in capped]


def test_a_request_refused_before_it_left_does_not_use_a_slot_of_the_cap():
    """A sprite refused on its quote spends nothing: the next role may still be drawn."""
    class Pricey(OpaqueProvider):
        def quote(self, req):
            return types.SimpleNamespace(pricing_version='other:1', maximum_cost_usd='9' if 'thing-0' in req.constraints['prompt'] else '0.01')

        def collect(self, handle):
            return types.SimpleNamespace(payloads=[types.SimpleNamespace(data=sprite_png(), mime_type='image/png')])
    art = GA.ArtResult(english='a game', local={f'earlier-{i}' for i in range(GA.MAX_IMAGES - 1)})       # a provider with no journal: counted in this process
    GA.draw_sprites(Pricey(), art, build_id='b1', reference='off', parallel=1,
                    sprites=[{'role': 'thing-0', 'kind': 'enemy', 'look': 'thing-0 the first'}, {'role': 'thing-1', 'kind': 'enemy', 'look': 'the second'}])
    rows = {r['role']: r for r in art.report['roles']}
    assert rows['thing-0']['source'] == 'fallback' and 'refused before any request' in rows['thing-0']['reason']
    assert rows['thing-1']['source'] == 'other' and GA.counted(art, Pricey(), 'b1') == GA.MAX_IMAGES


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
    assert 'note' not in {r['role']: r for r in art.report['roles']}['thing-0']        # not asked again at all (a re-ask would read the stored picture)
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
    assert art['cap'] == {'max_images': 40, 'counted': GA.STAGES + 2} and art['quoted_usd'] == str(GA.Decimal('0.0336') * (GA.STAGES + 2))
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
    assert len(t.calls) == n and s.art.spend['quoted'] == quoted and GA.counted(s.art, s.art_plan.provider, 'b9') == GA.STAGES + 2
    assert not any(r.get('note') for r in s.art.report['roles'])                          # no role was asked again (a re-ask reads the stored picture)
    sent = json.loads(gw.calls[-1]['user'])
    assert {r['role'] for r in sent['sprite_art']['already_decided']} == {'pilot', 'rock'}


def test_a_role_drawn_in_code_that_nobody_asked_is_named_in_art_json_and_in_the_build_evidence():
    t = Transport()
    s, _, files = built(t)
    s.code = s.code + " g.drawSprite(c, 'late', 1, 1, 1, {}, function (c) {});"           # a role the code draws that no answer named: a fallback, drawn in code
    files = {f.path: f.content for f in B._patch(s, (s.title, s.lang, s.notes, s.code))}
    art = json.loads(files['.omni/art.json'])
    assert art['fallbacks'] == ['late'] and 'not asked' in [r for r in art['roles'] if r['role'] == 'late'][0]['reason']
    stage = B.FreeProbeExecutor(lambda page, files=None: {'ok': True, 'findings': [], 'measures': {}})
    stage.state = s
    stage.check(repository=files, spec=None, report=types.SimpleNamespace(passed=True, failures=(), tests_executed=1))
    row = stage.last_behavior
    assert [f['role'] for f in row['art_fallbacks']] == ['late'] and row['art_fallbacks'][0]['reason']
    assert {r['role']: r['source'] for r in row['art_roles']}['pilot'] == 'google'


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


# ---- the review of #842 (coordinator, 2026-12-20) ----------------------------------------------------------------------------------------------------------------
import threading
import time

from omni_prod.providers.image_provider import CappedJournal, SubmissionCapReached


def journal_keys(journal, build='b1'):
    return {k for k in journal.keys_with_prefix(GA.art_prefix(build))}


def test_s1_the_cap_is_per_build_two_attempts_sharing_the_journal_stop_at_the_cap():
    t, journal, store = Transport(), Durable(), MemoryArtifactStore()
    first = art_for(provider(t, journal=journal, store=store))                       # attempt 1: 5 backgrounds
    GA.draw_sprites(provider(t, journal=journal, store=store), first, build_id='b1', reference='off', sprites=sprites(20))
    assert len(t.calls) == GA.STAGES + 20
    second = art_for(provider(t, journal=journal, store=store))                      # attempt 2 (re-queued): the 5 backgrounds are reused, not counted twice
    GA.draw_sprites(provider(t, journal=journal, store=store), second, build_id='b1', reference='off', sprites=sprites(20, start=20))
    assert len(t.calls) == GA.MAX_IMAGES and len(journal_keys(journal)) == GA.MAX_IMAGES
    rows = {r['role']: r for r in second.report['roles']}
    assert sum(1 for i in range(20, 40) if rows[f'thing-{i}']['source'] == 'google') == GA.MAX_IMAGES - GA.STAGES - 20
    assert all(f'over the cap of {GA.MAX_IMAGES}' in rows[f'thing-{i}']['reason'] for i in range(20, 40) if rows[f'thing-{i}']['source'] == 'fallback')
    assert second.report['cap']['counted'] == GA.MAX_IMAGES


def test_s1_a_zombie_first_worker_cannot_push_the_count_past_the_cap():
    t, journal, store = Transport(), Durable(), MemoryArtifactStore()
    zombie = art_for(provider(t, journal=journal, store=store))
    GA.draw_sprites(provider(t, journal=journal, store=store), zombie, build_id='b1', reference='off', sprites=sprites(20))
    new = art_for(provider(t, journal=journal, store=store))
    GA.draw_sprites(provider(t, journal=journal, store=store), new, build_id='b1', reference='off', sprites=sprites(15, start=100))
    assert len(t.calls) == GA.MAX_IMAGES
    GA.draw_sprites(provider(t, journal=journal, store=store), zombie, build_id='b1', reference='off', sprites=sprites(5, start=200))     # the zombie goes on
    assert len(t.calls) == GA.MAX_IMAGES and len(journal_keys(journal)) == GA.MAX_IMAGES
    assert all(r['source'] == 'fallback' for r in zombie.report['roles'] if r['role'] in {f'thing-{i}' for i in range(200, 205)})


def test_s1_the_capped_journal_refuses_the_21st_key_of_a_build_in_one_step_even_when_both_workers_checked_first():
    """The race the in-process count cannot close: two workers both saw 19 and both send. The journal itself refuses the second key, before any HTTP."""
    t, inner, store = Transport(), Durable(), MemoryArtifactStore()
    capped = CappedJournal(inner, prefix=GA.art_prefix('b1'), cap=GA.MAX_IMAGES)
    p = provider(t, journal=capped, store=store)
    for i in range(GA.MAX_IMAGES - 1):
        inner.begin(f'{GA.art_prefix("b1")}earlier-{i}:0', provider=p.name)
    req = lambda role: __import__('omni_prod.capabilities', fromlist=['CapabilityRequirement']).CapabilityRequirement(      # noqa: E731
        id=f'game-free-art-sprite-{role}', key='media.image.generate', purpose='p', required=False,
        constraints={'prompt': f'a {role}', 'aspect_ratio': '1:1', 'background': 'transparent'})
    p.submit(req('a'), idempotency_key=GA.art_prefix('b1') + 'sprite-a')
    assert len(t.calls) == 1
    with pytest.raises(SubmissionCapReached):
        p.submit(req('b'), idempotency_key=GA.art_prefix('b1') + 'sprite-b')
    assert len(t.calls) == 1 and len(journal_keys(inner)) == GA.MAX_IMAGES
    p.submit(req('a'), idempotency_key=GA.art_prefix('b1') + 'sprite-a')                                     # a key already in the journal is reused, never refused
    inner.begin('b2:game-free-art:x:0', provider=p.name)                                                     # another build's keys are not this cap's


def test_s1_concurrent_workers_of_one_build_stay_at_twenty():
    t, inner, store = Transport(), Durable(), MemoryArtifactStore()
    capped = CappedJournal(inner, prefix=GA.art_prefix('b1'), cap=GA.MAX_IMAGES)
    arts = [GA.ArtResult(english='a game') for _ in range(3)]
    threads = [threading.Thread(target=GA.draw_sprites, args=(provider(t, journal=capped, store=store), a),
                                kwargs=dict(build_id='b1', reference='off', sprites=sprites(15, start=100 * i))) for i, a in enumerate(arts)]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert len(t.calls) == GA.MAX_IMAGES and len(journal_keys(inner)) == GA.MAX_IMAGES


def test_s2_a_resumed_build_whose_prompt_changed_reuses_the_paid_picture_with_no_call():
    t, journal, store = Transport(), Durable(), MemoryArtifactStore()
    first = GA.generate(provider(t, journal=journal, store=store), build_id='b1', description='a space game', translate=lambda s: s)
    GA.draw_sprites(provider(t, journal=journal, store=store), first, build_id='b1', reference='off', sprites=sprites(2))
    n = len(t.calls)
    again = GA.generate(provider(t, journal=journal, store=store), build_id='b1', description='a space game, translated otherwise', translate=lambda s: s)
    GA.draw_sprites(provider(t, journal=journal, store=store), again, build_id='b1', reference='off',
                    sprites=[{**x, 'look': 'drawn otherwise on attempt two'} for x in sprites(2)])
    assert len(t.calls) == n
    rows = {r['role']: r for r in again.report['roles']}
    for role in ['stage-1', 'thing-0', 'thing-1']:
        assert rows[role]['source'] == 'google' and rows[role]['note'] == GA.STORED_NOTE and rows[role]['quoted_usd'] is None
    assert again.sprites.keys() == first.sprites.keys() and again.spend['quoted'] == 0


def test_s3_a_role_with_a_trailing_newline_is_refused_before_any_request():
    _, problems = GA.parse_sprites([{'role': 'bat\n', 'kind': 'enemy', 'look': 'a bat'}])
    assert problems and 'lowercase' in problems[0]
    assert B.art_paths({'assets/148ai-sprite-bat.png\n': ''})['sprites'] == {}
    with pytest.raises(ValueError):
        assemble.build_page(GAME, title='t', lang='en', art={'sprites': {'bat': 'assets/148ai-sprite-bat.png\n'}})


class Ambiguous(OpaqueProvider):
    """A provider with no journal whose every request leaves and never comes back whole: each one may have been charged."""

    def __init__(self):
        self.submits = 0
        self.lock = threading.Lock()

    def submit(self, req, idempotency_key):
        with self.lock:
            self.submits += 1
        raise RuntimeError('the request may have arrived; no answer')


def test_s4_requests_that_fail_after_they_left_still_count_and_stop_at_the_cap():
    p = Ambiguous()
    art = GA.ArtResult(english='a game')
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(GA.MAX_IMAGES + 5))
    assert p.submits == GA.MAX_IMAGES
    t = Transport(fail_on=set(range(1, 100)))                         # the Google road: every request ends ambiguously, its journal row stays
    gp = provider(t)
    GA.draw_sprites(gp, GA.ArtResult(english='a game'), build_id='b1', reference='off', sprites=sprites(GA.MAX_IMAGES + 5))
    assert len(t.calls) == GA.MAX_IMAGES


class Slow(OpaqueProvider):
    def __init__(self, delay):
        self.delay, self.now, self.most, self.lock = delay, 0, 0, threading.Lock()

    def submit(self, req, idempotency_key):
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        time.sleep(self.delay)
        with self.lock:
            self.now -= 1
        return idempotency_key

    def collect(self, handle):
        return types.SimpleNamespace(payloads=[types.SimpleNamespace(data=sprite_png(), mime_type='image/png')])


def test_s7_at_most_four_requests_at_a_time_and_all_of_them_drawn():
    p = Slow(0.15)
    art = GA.ArtResult(english='a game')
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(10))
    assert p.most == GA.ART_PARALLEL == 4 and len(art.sprites) == 10


def test_s7_a_round_past_its_budget_falls_back_in_code_and_the_build_goes_on():
    p = Slow(1.5)
    art = GA.ArtResult(english='a game')
    began = time.monotonic()
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(6), budget_s=0.3)
    took = time.monotonic() - began
    assert took < 1.2, took
    rows = {r['role']: r for r in art.report['roles']}
    assert all(rows[f'thing-{i}']['source'] == 'fallback' and 'art budget of 0.3 s' in rows[f'thing-{i}']['reason'] for i in range(6))
    assert not art.decided                                        # not decided: a later round reuses a picture that landed late
    assert GA.ART_BUDGET_S == 240


def test_s7_a_picture_that_landed_after_the_budget_is_reused_by_the_next_round_for_free():
    class Late(Transport):
        def __call__(self, req, **kw):
            time.sleep(0.6)
            return super().__call__(req, **kw)
    t = Late()
    p = provider(t)
    art = GA.ArtResult(english='a game')
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(2), budget_s=0.2)
    assert not art.sprites
    time.sleep(1.2)                                               # the two requests finish in the background and store their pictures
    n = len(t.calls)
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(2))
    assert len(t.calls) == n == 2 and set(art.sprites) == {'thing-0', 'thing-1'}
    assert all(r['note'] == GA.STORED_NOTE for r in art.report['roles'])


def test_n1_art_json_and_the_evidence_list_the_same_roles():
    code = GAME.replace("g.drawSprite(c, 'rock'", "g.drawSprite(c, 'ghost', 1, 1, 1, {}, function (c) {}); g.drawSprite(c, 'rock'")
    t = Transport()
    s, _, files = built(t, answers=[answer(code=code, sprites_=SPRITES + [{'role': 'ghost', 'kind': 'enemy', 'look': 'a ghost'}])])
    s.code = s.code + " g.drawSprite(c, 'late', 1, 1, 1, {}, function (c) {});"           # a role the code draws that no answer named
    files = {f.path: f.content for f in B._patch(s, (s.title, s.lang, s.notes, s.code))}
    stage = B.FreeProbeExecutor(lambda page, files=None: {'ok': True, 'findings': [], 'measures': {}})
    stage.state = s
    stage.check(repository=files, spec=None, report=types.SimpleNamespace(passed=True, failures=(), tests_executed=1))
    art = json.loads(files['.omni/art.json'])
    assert [f['role'] for f in stage.last_behavior['art_fallbacks']] == art['fallbacks']
    assert [r['role'] for r in stage.last_behavior['art_roles']] == [r['role'] for r in art['roles']]
    assert 'late' in art['fallbacks']


def test_s6_after_the_cap_the_repair_prompt_asks_only_for_new_roles():
    t = Transport()
    s, gw, _ = built(t, answers=[answer(sprites_=SPRITES + sprites(GA.MAX_IMAGES - 2))])
    gw.answers = [answer()]
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'X', 'message': 'm'}])
    note = json.loads(gw.calls[-1]['user'])['sprite_art']
    assert note['max_sprites'] == 0 and 'At most 0 NEW sprites beyond the roles in already_decided' in note['answer']
    assert len(note['already_decided']) == GA.MAX_IMAGES - 5 and len(note['dropped']) == 5      # the planner cut the 5 roles past the 35 the game has room for (40 - 5 backgrounds), none drawn in code


# ---- the re-review of #842 at 002f9079 ------------------------------------------------------------------------------------------------------------------------
def test_r1_a_resumed_build_that_reuses_the_stored_hero_still_says_the_photo_was_sent():
    """Law 6: the photo left with attempt 1. Attempt 2 reads the stored hero and must not report sent = false."""
    t, journal, store = Transport(), Durable(), MemoryArtifactStore()
    first = art_for(provider(t, journal=journal, store=store), photo=PHOTO, consent=CONSENT)
    assert first.report['photo']['sent'] is True and 'sent_by_earlier_attempt' not in first.report['photo']
    n = len(t.calls)
    again = art_for(provider(t, journal=journal, store=store), photo=PHOTO, consent=CONSENT)
    assert len(t.calls) == n                                                     # nothing sent again
    assert again.report['photo']['sent'] is True and again.report['photo']['sent_by_earlier_attempt'] is True
    shown = GA.public_report(again.report)['photo']
    assert shown['sent'] is True and shown['sent_by_earlier_attempt'] is True


def _worker_journal(monkeypatch, *, approved):
    """The journal the worker hands to the image provider of a free-game build with art on, the owner's account (the real game_engine_for)."""
    import contextlib
    from unittest import mock
    from omni_prod import investor_app, worker_tasks as W
    from tests.test_game_free_art import GAME, Jobs
    for k, v in {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(investor_app, '_v28', types.SimpleNamespace(engine=types.SimpleNamespace(workspace=types.SimpleNamespace(storage=object()))), raising=False)
    monkeypatch.setattr(investor_app, '_v28_pool', object(), raising=False)
    seen = {}

    def build(env, **kw):
        seen.update(kw)
        return types.SimpleNamespace(name='gemini-image-x')
    patches = [mock.patch('omni_prod.game_kit.builder.is_game_build', return_value=True),
               mock.patch('omni_prod.feature_flags.output_rollout', return_value=True),
               mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', return_value=object()),
               mock.patch('omni_prod.providers.image_provider.build_image_provider', build),
               mock.patch('omni_prod.game_studio_art.photos_from_request', lambda *a, **k: [(PHOTO[0], 'image/png', 'a boy', 'person')]),
               mock.patch('omni_prod.game_hero_preview.is_rejected', return_value=False),
               mock.patch('omni_prod.game_hero_preview.approved_hero', return_value=(sprite_png(), 'image/png') if approved else None),
               mock.patch('omni_prod.game_free.builder.free_game_engine', lambda gateway, **kw: mock.Mock())]
    request = dict(GAME, prompt=GAME.get('prompt', '') + '\n' + __import__('tests.test_game_free_art', fromlist=['binding']).binding())
    with contextlib.ExitStack() as stack:
        for pt in patches:
            stack.enter_context(pt)
        W.game_engine_for(Jobs(request), 'bld_w1', object(), object())
    return seen['journal']


def test_r3_the_worker_counts_the_cap_in_a_capped_journal_of_the_build(monkeypatch):
    from omni_prod.providers.image_provider import PostgresSubmissionJournal
    journal = _worker_journal(monkeypatch, approved=False)
    assert isinstance(journal, CappedJournal) and isinstance(journal.inner, PostgresSubmissionJournal)
    assert (journal.prefix, journal.cap, journal.durable) == (GA.art_prefix('bld_w1'), GA.MAX_IMAGES, True)


def test_r3_with_a_hero_approved_in_the_preview_the_journal_allows_one_less_than_the_cap(monkeypatch):
    journal = _worker_journal(monkeypatch, approved=True)
    assert isinstance(journal, CappedJournal) and journal.cap == GA.MAX_IMAGES - 1


def test_nit_a_role_whose_late_request_is_still_in_flight_is_not_asked_again():
    p = Slow(1.0)
    p.submits = 0
    inner = p.submit

    def counting(req, idempotency_key):
        p.submits += 1
        return inner(req, idempotency_key)
    p.submit = counting
    art = GA.ArtResult(english='a game')
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(1), budget_s=0.2)
    GA.draw_sprites(p, art, build_id='b1', reference='off', sprites=sprites(1), budget_s=0.2)       # the next round, while the first request still runs
    assert p.submits == 1
    assert 'still in flight' in art.report['roles'][0]['reason'] and 'thing-0' not in art.decided
    time.sleep(1.0)
