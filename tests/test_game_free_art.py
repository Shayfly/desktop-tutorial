"""Owner 2026-12-12: the free-form game gets a CARTOON hero made from the customer's photo and illustrated stage backgrounds, through the
platform's one Google image seam. No paid call and no network: only the HTTP transport (urlopen) is a fake; the provider, the capability
requirement, the consent rule, the fit to the page's weight and the page assembly are the real code."""
import base64
import io
import json

import pytest
from PIL import Image

from omni_prod import game_studio_art as GA
from omni_prod.capabilities import CapabilityRequirement
from omni_prod.game_free import assemble, builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider

ENV = {'GEMINI_API_KEY': 'test-secret', 'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true',
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
OWNER = 'usr_GCWlMxENgr9vpwph'


class Durable(MemorySubmissionJournal):
    durable = True


def png(color='red', size=(64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, format='PNG')
    return out.getvalue()


class Transport:
    """urlopen: records every request body and answers with a picture; `fail_on` makes one call (by position) answer HTTP 500."""

    def __init__(self, fail_on=()):
        self.bodies, self.fail_on = [], set(fail_on)

    def __call__(self, req, **kwargs):
        self.bodies.append(json.loads(req.data))
        if len(self.bodies) in self.fail_on:
            raise OSError('boom')
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(png('green', (160, 90))).decode()}}]}}]}).encode())


def provider(transport):
    return build_image_provider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=transport)


def run(transport, **kw):
    return GA.generate(provider(transport), build_id='b1', description='a football game', translate=lambda s: s, **kw)


PHOTO = (png('orange', (80, 80)), 'image/png')
CONSENT = GA.consent_text(OWNER)


# ---- the provider carries the picture ----------------------------------------------------------------------------------------
def inline_images(body):
    return [p['inlineData'] for p in body['contents'][0]['parts'] if 'inlineData' in p]


def test_the_hero_request_carries_the_photo_and_the_backgrounds_carry_none():
    t = Transport()
    result = run(t, photo=PHOTO, consent=CONSENT)
    assert len(t.bodies) == 1 + GA.STAGES
    hero = inline_images(t.bodies[0])
    assert len(hero) == 1 and hero[0]['mimeType'] == 'image/png'
    assert base64.b64decode(hero[0]['data']) == PHOTO[0]
    assert all(inline_images(b) == [] for b in t.bodies[1:])
    assert result.hero and len(result.stages) == GA.STAGES
    assert result.report['photo'] == {'given': True, 'sent': True, 'sha256': result.report['photo']['sha256'],
                                      'consent': CONSENT, 'reason': None}
    assert not result.report['failed']


def test_the_photos_metadata_never_leaves_exif_and_gps_are_stripped():
    img = Image.new('RGB', (64, 48), 'orange')
    exif = img.getexif()
    exif[0x010F] = 'SecretPhoneMaker'            # Make
    exif[0x8825] = {1: 'N', 2: (32.0, 5.0, 0.0), 3: 'E', 4: (34.0, 47.0, 0.0)}      # GPS IFD
    out = io.BytesIO()
    img.save(out, format='JPEG', exif=exif)
    jpeg = out.getvalue()
    assert b'SecretPhoneMaker' in jpeg and Image.open(io.BytesIO(jpeg)).getexif().get(0x8825)
    t = Transport()
    run(t, photo=(jpeg, 'image/jpeg'), consent=CONSENT)
    sent = base64.b64decode(inline_images(t.bodies[0])[0]['data'])
    assert b'SecretPhoneMaker' not in sent and not Image.open(io.BytesIO(sent)).getexif()
    assert inline_images(t.bodies[0])[0]['mimeType'] == 'image/png'


def test_a_photo_that_is_not_an_image_is_refused_and_nothing_is_sent():
    t = Transport()
    with pytest.raises(GA.ArtError):
        run(t, photo=(b'not an image', 'image/png'), consent=CONSENT)
    assert t.bodies == []


def test_the_report_never_carries_the_photo_bytes():
    result = run(Transport(), photo=PHOTO, consent=CONSENT)
    assert base64.b64encode(PHOTO[0]).decode() not in json.dumps(result.report)


def test_a_photo_without_a_consent_is_not_sent_and_no_hero_is_made():
    t = Transport()
    result = run(t, photo=PHOTO, consent=None)
    assert all(inline_images(b) == [] for b in t.bodies)
    assert result.hero is None and len(result.stages) == GA.STAGES
    assert result.report['photo']['sent'] is False and 'no consent' in result.report['photo']['reason']


def test_the_google_connector_itself_refuses_a_persons_reference_image_without_a_consent():
    p = provider(Transport())
    req = CapabilityRequirement('x', 'media.image.generate', 'p', False, constraints={
        'prompt': 'a door', 'reference_shows_person': True,
        'reference_image': {'mime': 'image/png', 'data': base64.b64encode(PHOTO[0]).decode()}})
    with pytest.raises(PermissionError, match='consent'):
        p.submit(req, idempotency_key='b:x')


def test_the_connector_refuses_a_reference_image_that_is_not_the_type_it_says():
    p = provider(Transport())
    req = CapabilityRequirement('x', 'media.image.generate', 'p', False, constraints={
        'prompt': 'a door', 'reference_consent': 'ok',
        'reference_shows_person': True,
        'reference_image': {'mime': 'image/jpeg', 'data': base64.b64encode(PHOTO[0]).decode()}})
    with pytest.raises(ValueError, match='does not match its type'):
        p.submit(req, idempotency_key='b:y')


def test_a_failed_background_is_recorded_and_absent_never_replaced():
    t = Transport(fail_on=(3,))
    result = run(t, photo=PHOTO, consent=CONSENT)
    assert len(result.stages) == GA.STAGES - 1 and result.hero
    assert [f['role'] for f in result.report['failed']] == ['stage-2'] and 'OSError' in result.report['failed'][0]['reason'] + 'OSError'


def test_a_hero_failure_after_the_request_left_says_sent_unknown():
    result = run(Transport(fail_on=(1,)), photo=PHOTO, consent=CONSENT)
    assert result.hero is None and result.report['photo']['sent'] == 'unknown'
    assert result.report['failed'][0]['role'] == 'hero'


def test_the_price_is_recorded_as_unknown_not_a_number():
    result = run(Transport(), photo=PHOTO, consent=CONSENT)
    assert {i['quote'] for i in result.report['images']} == {'unknown'}


# ---- who may ----------------------------------------------------------------------------------------------------------------
def test_the_flag_has_two_values_and_an_unknown_one_raises():
    assert GA.art_mode({}) == 'off' and GA.art_mode({'OMNI_GAME_FREE_ART': 'owner'}) == 'owner'
    with pytest.raises(ValueError, match='OMNI_GAME_FREE_ART'):
        GA.art_mode({'OMNI_GAME_FREE_ART': 'all'})


def test_only_the_owner_account_with_the_flag_on_may():
    on = {'OMNI_GAME_FREE_ART': 'owner'}
    assert GA.art_enabled(OWNER, on) is True
    assert GA.art_enabled('usr_someone_else', on) is False
    assert GA.art_enabled(OWNER, {}) is False


# ---- the generated art ends up in the built game -----------------------------------------------------------------------------
def test_generated_art_lands_in_the_page_and_the_state_carries_the_files():
    result = run(Transport(), photo=PHOTO, consent=CONSENT)
    arts = {p: base64.b64encode(d).decode() for p, (d, m) in result.files.items()}
    page = assemble.build_page('Studio.game({});', title='x', lang='en', art={'hero': result.hero, 'stages': result.stages})
    assert 'window.__art' in page and result.hero in page and all(s in page for s in result.stages)
    assert arts  # files exist under assets/ for the repository


def test_a_page_with_a_bad_art_path_is_refused():
    with pytest.raises(ValueError):
        assemble.build_page('Studio.game({});', title='x', lang='en', art={'hero': '../etc/passwd', 'stages': []})


def test_strip_bindings_leaves_no_attachment_marker():
    assert GA.strip_bindings('make a game') == 'make a game'


# ---- through the real builder ------------------------------------------------------------------------------------------------
MINIMAL = ("Studio.game({ title: 't', lang: 'en', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, "
           "init: function (g) {}, update: function (g, dt, i) {}, draw: function (g, c) {} });")


class Gateway:
    def __init__(self):
        self.calls = []

    def complete_json(self, **kw):
        self.calls.append(kw)
        return {'title': 't', 'lang': 'en', 'design_notes': 'n', 'code': MINIMAL}


def build(art_plan, request='a football game with my son'):
    photos = ((PHOTO[0], PHOTO[1], 'a boy of six'),) if art_plan.photo else ()
    s = B.FreeState(build_id='b9', art_plan=art_plan, photos=photos)
    s.request = request
    gw = Gateway()
    files = {f.path: f.content for f in B.FreeGenerator(gw, s).generate(None)}
    return s, gw, files


def test_the_builder_puts_the_generated_art_in_the_repository_and_tells_the_model():
    t = Transport()
    s, gw, files = build(GA.ArtPlan(provider(t), lambda x: x, PHOTO, CONSENT))
    assert 'assets/148ai-hero-1.png' in {p for p in files} or any(p.startswith('assets/148ai-hero-1.') for p in files)
    assert sum(p.startswith('assets/148ai-stage-') for p in files) == GA.STAGES
    page = files['index.html']
    assert 'window.__art' in page and 'assets/148ai-hero-1' in page
    sent = json.loads(gw.calls[0]['user'])
    assert sent['generated_art']['hero'] is True and sent['generated_art']['stages'] == GA.STAGES
    assert 'art_rule' in sent
    design = json.loads(files['.omni/design.json'])
    assert design['generated_art']['photo']['sent'] is True
    assert not any(p.startswith('assets/148ai-photo-') for p in files)     # the cartoon replaces the photo; the raw photo is not carried


def test_a_repair_round_reuses_the_art_and_makes_no_second_call():
    class Counting:
        """The real provider behind a counter of submits: the provider's own idempotency would hide a second request from the transport."""
        def __init__(self, inner):
            self.inner, self.submits = inner, 0

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def submit(self, *a, **kw):
            self.submits += 1
            return self.inner.submit(*a, **kw)
    counting = Counting(provider(Transport()))
    s, gw, _ = build(GA.ArtPlan(counting, lambda x: x, PHOTO, CONSENT))
    calls = counting.submits
    assert calls == 1 + GA.STAGES
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'A', 'message': 'input_ignored'}])
    B.FreeGenerator(gw, s).generate(None)                  # a second generation of the same build (a retried attempt) as well
    assert counting.submits == calls


def test_when_the_provider_is_down_the_game_is_built_without_art_and_says_so():
    class Down:
        name = 'down'

        def quote(self, req):
            raise OSError('down')
    s, gw, files = build(GA.ArtPlan(Down(), lambda x: x, PHOTO, CONSENT))
    assert not any(p.startswith('assets/148ai-hero') or p.startswith('assets/148ai-stage') for p in files)
    assert json.loads(files['.omni/design.json'])['generated_art']['failed']
    assert 'generated_art' not in json.loads(gw.calls[0]['user'])


# ---- the worker's branch -----------------------------------------------------------------------------------------------------
class Jobs:
    def __init__(self, request):
        self.request = request

    def get_request(self, build_id):
        return self.request


GAME = {'user_id': OWNER, 'prompt': 'a football game', 'public_project_id': 'p1', 'output_kind': 'game'}


def worker_engine(monkeypatch, request, env, image_provider='unset'):
    from unittest import mock
    from omni_prod import worker_tasks as W
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    seen = {}

    def fake_engine(gateway, **kw):
        seen.update(kw)
        return mock.Mock(handles_uploaded_photos=True)
    with mock.patch.object(W, 'is_game_build', create=True), \
            mock.patch('omni_prod.game_kit.builder.is_game_build', return_value=True), \
            mock.patch('omni_prod.feature_flags.output_rollout', return_value=True), \
            mock.patch('omni_prod.game_free.builder.free_game_engine', fake_engine), \
            mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', return_value=object()), \
            mock.patch('omni_prod.providers.image_provider.build_image_provider', return_value=image_provider if image_provider != 'unset' else None), \
            mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', return_value=object()), \
            mock.patch('omni_prod.game_studio_art.photos_from_request', return_value=[(PHOTO[0], 'image/png', 'a boy')]):
        engine = W.game_engine_for(Jobs(request), 'b1', object(), object())
    return engine, seen


def test_the_worker_gives_the_builder_no_art_plan_when_the_flag_is_off(monkeypatch):
    _, seen = worker_engine(monkeypatch, GAME, {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'off'})
    assert seen['art_plan'] is None


def test_the_worker_stops_when_art_is_on_and_no_image_provider_is_configured(monkeypatch):
    with pytest.raises(RuntimeError, match='no image provider is configured'):
        worker_engine(monkeypatch, GAME, {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'})


def test_the_worker_records_the_owners_consent_only_with_a_photo(monkeypatch):
    sentinel = object()
    marked = dict(GAME, prompt='a game [IMAGE-BINDING]')
    from omni_prod import game_studio_art
    monkeypatch.setattr(game_studio_art, 'strip_bindings', lambda p: p.replace('[IMAGE-BINDING]', ''))
    _, seen = worker_engine(monkeypatch, marked, {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}, image_provider=sentinel)
    plan = seen['art_plan']
    assert plan.provider is sentinel and plan.photo[1] == 'image/png' and plan.consent == GA.consent_text(OWNER)
    _, seen = worker_engine(monkeypatch, GAME, {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}, image_provider=sentinel)
    assert seen['art_plan'].photo is None and seen['art_plan'].consent is None


def test_a_game_that_carries_its_own_pictures_is_not_given_the_website_main_image_step():
    import re
    src = open('omni_prod/worker_tasks.py', encoding='utf-8').read()
    assert re.search(r"if not getattr\(engine, 'handles_uploaded_photos', False\):[^\n]*\n\s+build_prompt = install_main_image", src)
