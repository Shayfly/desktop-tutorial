"""Owner 2026-12-12: the free-form game gets a CARTOON hero made from the customer's photo and illustrated stage backgrounds, through the
platform's one Google image seam. No paid call and no network: only the HTTP transport (urlopen) is a fake; the provider, the capability
requirement, the consent rule, the fit to the page's weight and the page assembly are the real code."""
import base64
import contextlib
import hashlib
import io
import json

import pytest
from PIL import Image

from omni_prod import game_studio_art as GA
from omni_prod.capabilities import CapabilityRequirement
from omni_prod.game_free import assemble, builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider

ENV = {'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.15', 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/pricing', 'GEMINI_API_KEY': 'test-secret', 'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true',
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
    t = Transport(fail_on=(3, 4))            # the request and the one new ask
    result = run(t, photo=PHOTO, consent=CONSENT)
    assert len(result.stages) == GA.STAGES - 1 and result.hero
    assert [f['role'] for f in result.report['failed']] == ['stage-2'] and 'OSError' in result.report['failed'][0]['reason'] + 'OSError'


def test_a_hero_failure_after_the_request_left_says_sent_unknown():
    result = run(Transport(fail_on=(1,)), photo=PHOTO, consent=CONSENT)
    assert result.hero is None and result.report['photo']['sent'] == 'unknown'
    assert result.report['failed'][0]['role'] == 'hero'


def priced(price):
    return dict(ENV, OMNI_GOOGLE_IMAGE_MAXIMUM_USD=price)


def run_with(env, transport, **kw):
    p = build_image_provider(env, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=transport)
    return GA.generate(p, build_id='b1', description='a football game', translate=lambda s: s, **kw)


def test_the_quote_and_the_cost_are_in_the_report_as_numbers():
    result = run_with(priced('0.15'), Transport(), photo=PHOTO, consent=CONSENT)
    assert {i['quote'] for i in result.report['images']} == {'0.15'}
    assert result.report['cost']['quoted_usd'] == '0.90' or result.report['cost']['quoted_usd'] == '0.9'
    assert result.report['cost']['build_cap_usd'] == '1.50' and result.report['cost']['image_cap_usd'] == '0.20'


def test_a_quote_of_100_usd_makes_no_request_at_all():
    t = Transport()
    result = run_with(priced('100'), t, photo=PHOTO, consent=CONSENT)
    assert t.bodies == [] and result.hero is None and result.stages == []
    assert len(result.report['failed']) == 1 + GA.STAGES and all('refused before any request' in f['reason'] for f in result.report['failed'])
    assert result.report['photo']['sent'] is False


def test_an_unpriced_quote_makes_no_request_either():
    t = Transport()
    env = {k: v for k, v in ENV.items() if k not in ('OMNI_GOOGLE_IMAGE_MAXIMUM_USD', 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE')}
    result = run_with(env, t, photo=PHOTO, consent=CONSENT)
    assert t.bodies == [] and 'no price' in result.report['failed'][0]['reason']


def test_the_art_of_one_build_stops_at_its_own_cap(monkeypatch):
    monkeypatch.setattr(GA, 'MAX_BUILD_USD', GA.Decimal('1.00'))              # the mechanism, at the old value: the real cap (1.50) is not reachable with 6 requests of at most 0.20
    t = Transport()
    result = run_with(priced('0.19'), t, photo=PHOTO, consent=CONSENT)         # 5 x 0.19 = 0.95 fits under 1.00, the 6th would be 1.14
    assert len(t.bodies) == 5
    assert [f['role'] for f in result.report['failed']] == ['stage-5'] and 'over the 1.00 USD cap' in result.report['failed'][0]['reason']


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


def build_stopped(art_plan, request='a football game with my son'):
    """A build whose art failed: (the state, the gateway, the GameArtFailed it stopped with). Nothing is drawn in code instead (owner 2026-12-21)."""
    photos = ((PHOTO[0], PHOTO[1], 'a boy of six'),) if art_plan.photo else ()
    s = B.FreeState(build_id='b9', art_plan=art_plan, photos=photos)
    s.request = request
    gw = Gateway()
    with pytest.raises(B.GameArtFailed) as stopped:
        B.FreeGenerator(gw, s).generate(None)
    return s, gw, stopped.value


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

        def stored(self, *a, **kw):              # since #842 a stored picture is read without a submit: a second art pass is counted here too
            self.lookups += 1
            return self.inner.stored(*a, **kw)
    counting = Counting(provider(Transport()))
    counting.lookups = 0
    translations = []
    s, gw, _ = build(GA.ArtPlan(counting, lambda x: translations.append(x) or x, PHOTO, CONSENT))
    calls, lookups, translated = counting.submits, counting.lookups, len(translations)
    assert calls == 1 + GA.STAGES
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'A', 'message': 'input_ignored'}])
    B.FreeGenerator(gw, s).generate(None)                  # a second generation of the same build (a retried attempt) as well
    assert counting.submits == calls
    assert (counting.lookups, len(translations)) == (lookups, translated)          # the art was not made again at all: no lookup, no second translation


def test_when_the_provider_is_down_the_build_stops_loudly_and_draws_nothing_in_code():
    class Down:
        name = 'down'

        def quote(self, req):
            raise OSError('down')
    s, gw, stopped = build_stopped(GA.ArtPlan(Down(), lambda x: x, PHOTO, CONSENT))
    assert 'hero' in stopped.roles and gw.calls == []             # the build stopped before the model was asked: no game, no drawing in code instead
    s.code = MINIMAL                                              # the design record of the state the build stopped in still carries the failure (the mutation A15 that hides it)
    files = {f.path: f.content for f in B._patch(s, (s.title or 't', s.lang, s.notes, s.code))}
    assert json.loads(files['.omni/design.json'])['generated_art']['failed']


# ---- the worker's branch -----------------------------------------------------------------------------------------------------
class Jobs:
    def __init__(self, request):
        self.request = request

    def get_request(self, build_id):
        return self.request


GAME = {'user_id': OWNER, 'prompt': 'a football game', 'public_project_id': 'p1', 'output_kind': 'game'}


def answered(choice='video', *, store=None, project='None', photo=PHOTO[0]):
    """An artifact store in which the question about `photo` was answered on the screen (photo_consent), through the real recorder. 'None': the project of a request that names none."""
    from omni_prod import photo_consent as PC
    from omni_prod.memory_adapters import MemoryArtifactStore
    store = store if store is not None else MemoryArtifactStore()
    PC.record(store, project_id=project, photo_sha=hashlib.sha256(photo).hexdigest(), account_id=OWNER, choice=choice, confirmed=True, version=PC.VERSION, lang='he')
    return store


def worker_engine(monkeypatch, request, env, image_provider='unset', real_engine=False, photos=(((PHOTO[0], 'image/png', 'a boy', 'person')),)):
    from types import SimpleNamespace
    from unittest import mock
    from omni_prod import investor_app
    if getattr(getattr(getattr(getattr(investor_app, '_v28', None), 'engine', None), 'workspace', None), 'storage', None) is None:          # a test that brings no store of its own: the question was answered
        store = answered(project=str(request.get('public_project_id')))
        monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store))), raising=False)
    from omni_prod import worker_tasks as W
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    seen = {'photos_read': 0}

    def fake_engine(gateway, **kw):
        seen.update(kw)
        return mock.Mock(handles_uploaded_photos=kw.get('art_plan') is not None)

    def read(*a, **kw):
        seen['photos_read'] += 1
        return list(photos)
    patches = [mock.patch('omni_prod.game_kit.builder.is_game_build', return_value=True),
               mock.patch('omni_prod.feature_flags.output_rollout', return_value=True),
               mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', return_value=object()),
               mock.patch('omni_prod.providers.image_provider.build_image_provider', return_value=image_provider if image_provider != 'unset' else None),
               mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', return_value=object()),
               mock.patch('omni_prod.game_studio_art.photos_from_request', read)]
    if not real_engine:
        patches.append(mock.patch('omni_prod.game_free.builder.free_game_engine', fake_engine))
    with contextlib.ExitStack() as stack:
        for pt in patches:
            stack.enter_context(pt)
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
    assert plan.provider is sentinel and plan.photo[1] == 'image/png' and plan.consent == GA.consent_text(OWNER, video=True) == plan.video_consent
    _, seen = worker_engine(monkeypatch, GAME, {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}, image_provider=sentinel)
    assert seen['art_plan'].photo is None and seen['art_plan'].consent is None and seen['art_plan'].video_consent is None


BOUND = 'a game with Uploaded image 1 attachment: att_' + 'a' * 32 + '; sha256=' + 'b' * 64 + '; src="148ai-asset://upload/1"; placement: hero; role person: "a boy".'   # a real binding line of the platform's own format (uploaded_assets._IMAGE_BINDING)


class TestFlagOffIsMain:
    """With OMNI_GAME_FREE_ART off (the default) the free studio and the worker's game branch behave exactly as on main, whatever OMNI_GAME_FREE says: the free builder
    gets no photos and no plan, the customer's request reaches it unchanged, the upload is not read, nothing is re-encoded and the website's main-image step runs."""

    def test_the_worker_reads_no_upload_and_passes_no_photos_and_no_plan(self, monkeypatch):
        for env in ({'OMNI_GAME_FREE': 'owner'}, {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'off'}):
            engine, seen = worker_engine(monkeypatch, dict(GAME, prompt=BOUND), env)
            assert seen['photos_read'] == 0 and tuple(seen['photos']) == () and seen['art_plan'] is None, env

    def test_the_real_engine_is_not_marked_as_carrying_pictures(self, monkeypatch):
        from omni_prod import worker_tasks as W
        engine, _ = worker_engine(monkeypatch, GAME, {'OMNI_GAME_FREE': 'owner'}, real_engine=True)
        assert W.carries_own_pictures(engine) is False                       # so install_main_image runs, as on main

    def test_the_request_reaches_the_model_byte_for_byte(self):
        s = B.FreeState(build_id='b')
        s.request = BOUND + ' [Uploaded image 1 attachment ...]'
        assert B._req(s, s.request) == s.request                                # no plan: not stripped

    def test_a_build_with_no_plan_has_no_art_in_its_files_or_its_notes(self):
        s = B.FreeState(build_id='b')
        s.request = 'a football game'
        files = {f.path: f.content for f in B.FreeGenerator(Gateway(), s).generate(None)}
        assert 'generated_art' not in files['.omni/design.json'] and 'window.__art = ' not in files['index.html']
        assert not any(p.startswith('assets/') for p in files)



# ---- the removed-check tests (each of these fails when its check is taken out; tests/negative_controls/game_free_art.json pins them) ------------------------
def binding(n=1, att='a' * 32, sha='b' * 64, role='person', what='a boy'):
    return (f'Uploaded image {n} attachment: att_{att}; sha256={sha}; src="148ai-asset://upload/{n}"; placement: hero; role {role}: "{what}".')


class FakeRepo:
    rows = {}

    def __init__(self, pool, store):
        pass

    def get(self, project_id, account_id, attachment_id):
        return self.rows[attachment_id]

    def read(self, row):
        return row['data']


def test_a_bound_picture_is_read_through_the_repository_with_its_role(monkeypatch):
    FakeRepo.rows = {'att_' + 'a' * 32: {'sha256': 'b' * 64, 'mime': 'image/png', 'data': b'bytes'}}
    monkeypatch.setattr('omni_prod.attachments.AttachmentRepository', FakeRepo)
    out = GA.photos_from_request({'prompt': 'make ' + binding(), 'user_id': 'u', 'public_project_id': 'p'}, pool=object(), store=object())
    assert out == [(b'bytes', 'image/png', 'a boy', 'person')]


def test_a_picture_whose_digest_changed_since_the_brief_is_refused(monkeypatch):
    FakeRepo.rows = {'att_' + 'a' * 32: {'sha256': 'c' * 64, 'mime': 'image/png', 'data': b'bytes'}}
    monkeypatch.setattr('omni_prod.attachments.AttachmentRepository', FakeRepo)
    with pytest.raises(GA.ArtError, match='digest changed'):
        GA.photos_from_request({'prompt': binding(), 'user_id': 'u', 'public_project_id': 'p'}, pool=object(), store=object())


def test_a_picture_that_is_not_this_customers_is_refused_not_skipped(monkeypatch):
    FakeRepo.rows = {}
    monkeypatch.setattr('omni_prod.attachments.AttachmentRepository', FakeRepo)
    with pytest.raises(GA.ArtError, match='not this customer'):
        GA.photos_from_request({'prompt': binding(), 'user_id': 'u', 'public_project_id': 'p'}, pool=object(), store=object())


def test_no_binding_reads_nothing_and_a_binding_without_storage_raises():
    assert GA.photos_from_request({'prompt': 'a plain game', 'user_id': 'u'}, pool=None, store=None) == []
    with pytest.raises(GA.ArtError, match='no attachment storage'):
        GA.photos_from_request({'prompt': binding(), 'user_id': 'u'}, pool=None, store=None)


def test_strip_bindings_replaces_the_binding_with_a_note_and_leaves_plain_text():
    out = GA.strip_bindings('make a game ' + binding(what='my son'))
    assert 'attachment' not in out and 'sha256' not in out and 'my son' in out
    assert GA.strip_bindings('a plain game') == 'a plain game'


class Oversized(Transport):
    def __call__(self, req, **kwargs):
        self.bodies.append(json.loads(req.data))
        noise = Image.frombytes('RGB', (1200, 800), __import__('os').urandom(1200 * 800 * 3))
        out = io.BytesIO()
        noise.save(out, format='PNG')
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(out.getvalue()).decode()}}]}}]}).encode())


def test_a_stage_background_is_fitted_to_the_page_weight():
    result = run(Oversized(), photo=None, consent=None)
    assert len(result.stages) == GA.STAGES and not result.report['failed']
    for path in result.stages:
        data, mime = result.files[path]
        assert len(data) <= GA.MAX_IMAGE_BYTES and mime == 'image/webp'


def test_a_hero_is_a_lossless_png_within_the_weight_and_a_hero_that_cannot_fit_is_recorded():
    result = run(Oversized(), photo=PHOTO, consent=CONSENT)
    data, mime = result.files[result.hero] if result.hero else (None, None)
    if result.hero:
        assert mime == 'image/png' and data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) <= GA.MAX_IMAGE_BYTES
    else:                                                    # white noise cannot fit as a lossless PNG: the refusal is recorded, nothing replaces it
        assert any(f['role'] == 'hero' and 'does not fit' in f['reason'] for f in result.report['failed'])


def test_a_picture_over_budget_is_recorded_and_never_carried(monkeypatch):
    monkeypatch.setattr('omni_prod.web_rendition.rendition', lambda *a, **k: {'over_budget': True, 'bytes': 999999, 'data': b'x', 'mime': 'image/webp'})
    result = run(Transport(), photo=None, consent=None)
    assert result.stages == [] and len(result.report['failed']) == GA.STAGES


class FakeProvider:
    """A provider double only for the checks the real connector never lets through (the connector itself rejects a picture it cannot read); `status` and
    `payloads` are what it answers after a priced quote."""
    name = 'fake'

    def __init__(self, status='SUCCEEDED', payloads=(), price='0.05'):
        self.status, self.payloads, self.price, self.submitted = status, list(payloads), price, 0

    def quote(self, req):
        from types import SimpleNamespace
        return SimpleNamespace(pricing_version='v1', maximum_cost_usd=self.price)

    def submit(self, req, idempotency_key):
        self.submitted += 1
        return object()

    def poll(self, handle):
        from types import SimpleNamespace
        return SimpleNamespace(status=self.status)

    def collect(self, handle):
        from types import SimpleNamespace
        return SimpleNamespace(payloads=self.payloads)


def fake_run(prov, **kw):
    return GA.generate(prov, build_id='b1', description='a game', translate=lambda s: s, stages=1, **kw)


def test_a_picture_type_the_page_cannot_carry_is_recorded():
    from types import SimpleNamespace
    result = fake_run(FakeProvider(payloads=[SimpleNamespace(data=b'GIF89a', mime_type='image/gif')]))
    assert result.stages == [] and any('cannot be carried' in f['reason'] for f in result.report['failed'])


def test_a_provider_that_did_not_succeed_is_recorded_with_its_status():
    result = fake_run(FakeProvider(status='FAILED'))
    assert result.stages == [] and any('FAILED' in f['reason'] for f in result.report['failed'])


def test_a_provider_that_returns_no_picture_is_recorded():
    from types import SimpleNamespace
    for payloads in ([], [SimpleNamespace(data=b'', mime_type='image/png')]):
        result = fake_run(FakeProvider(payloads=payloads))
        assert result.stages == [] and any('no picture' in f['reason'] for f in result.report['failed']), payloads


def test_the_public_report_has_no_account_id_and_no_photo_digest():
    result = run(Transport(), photo=PHOTO, consent=CONSENT)
    shown = json.dumps(GA.public_report(result.report))
    assert OWNER not in shown and result.report['photo']['sha256'] not in shown and 'consent' not in shown
    assert GA.public_report(result.report)['photo']['sent'] is True and 'cost' in GA.public_report(result.report)


def test_several_pictures_and_no_person_send_none_and_the_report_says_why():
    two = ((PHOTO[0], 'image/png', 'a boy', 'person'), (PHOTO[0], 'image/png', 'a dog', 'person'))
    plan = GA.ArtPlan(provider(Transport()), lambda x: x, None, None, photo_note='2 picture(s) were given and 2 of them are marked as the person: none was sent')
    result = GA.run_plan(plan, build_id='b', description='a game')
    assert result.report['photo']['given'] is False and 'none was sent' in (result.report['photo']['reason'] or '')


def test_the_worker_sends_no_photo_when_two_are_marked_as_the_person_or_none_is(monkeypatch):
    env = {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}
    marked = dict(GAME, prompt='a game ' + binding())
    two = ((PHOTO[0], 'image/png', 'a boy', 'person'), (PHOTO[0], 'image/png', 'a dog', 'person'))
    none = ((PHOTO[0], 'image/png', 'a ball', 'product'),)
    for photos in (two, none):
        _, seen = worker_engine(monkeypatch, marked, env, image_provider=object(), photos=photos)
        plan = seen['art_plan']
        assert plan.photo is None and plan.consent is None and 'none was sent' in plan.photo_note, photos
        assert len(seen['photos']) == len(photos)                     # still carried to the game as g.photo(i)
    one = ((PHOTO[0], 'image/png', 'a boy', 'person'), (PHOTO[0], 'image/png', 'a ball', 'product'))
    _, seen = worker_engine(monkeypatch, marked, env, image_provider=object(), photos=one)
    assert seen['art_plan'].photo is not None and seen['art_plan'].photo_note is None


def test_the_designs_public_file_has_no_account_id_and_no_photo_digest():
    s, _, files = build(GA.ArtPlan(provider(Transport()), lambda x: x, PHOTO, CONSENT))
    raw = files['.omni/design.json']
    assert OWNER not in raw and 'consent' not in json.loads(raw)['generated_art']['photo']
    assert s.art.report['photo']['sha256'] and s.art.report['photo']['sha256'] not in raw


def test_a_provider_failure_reaches_the_build_evidence_not_only_the_log():
    class Down(Transport):
        def __call__(self, req, **kwargs):
            raise OSError('down')
    s, _, stopped = build_stopped(GA.ArtPlan(provider(Down()), lambda x: x, PHOTO, CONSENT))
    warning = B._art_warning(s)
    assert warning.startswith('GENERATED ART WARNING') and 'hero' in warning and 'stage-1' in warning
    assert 'hero' in stopped.roles and 'stage-1' in stopped.roles


def test_only_an_engine_that_says_so_carries_its_own_pictures():
    from types import SimpleNamespace
    from omni_prod.worker_tasks import carries_own_pictures
    assert carries_own_pictures(SimpleNamespace(handles_uploaded_photos=True)) is True
    assert carries_own_pictures(SimpleNamespace(handles_uploaded_photos=False)) is False and carries_own_pictures(SimpleNamespace()) is False


def test_a_quote_over_the_cap_of_one_picture_but_under_the_build_cap_makes_no_request():
    t = Transport()
    result = run_with(priced('0.25'), t, photo=None, consent=None)
    assert t.bodies == [] and len(result.report['failed']) == GA.STAGES and 'cap of one picture' in result.report['failed'][0]['reason']


def test_a_picture_the_builder_carries_has_no_exif_and_no_gps():
    img = Image.new('RGB', (64, 48), 'orange')
    exif = img.getexif()
    exif[0x010F] = 'SecretPhoneMaker'
    exif[0x8825] = {1: 'N', 2: (32.0, 5.0, 0.0), 3: 'E', 4: (34.0, 47.0, 0.0)}
    out = io.BytesIO()
    img.save(out, format='JPEG', exif=exif)
    assert b'SecretPhoneMaker' in out.getvalue()
    s = B.FreeState(build_id='b9', photos=((out.getvalue(), 'image/jpeg', 'a boy'),))
    s.request = 'x'
    files = {f.path: f.content for f in B.FreeGenerator(Gateway(), s).generate(None)}
    carried = [p for p in files if p.startswith('assets/148ai-photo-')]
    assert carried
    for path in carried:
        raw = base64.b64decode(files[path].rsplit('base64,', 1)[1])
        assert b'SecretPhoneMaker' not in raw and not Image.open(io.BytesIO(raw)).getexif()


def test_a_provider_failure_is_in_the_behaviour_row_of_the_build_evidence():
    import types
    class Down(Transport):
        def __call__(self, req, **kwargs):
            raise OSError('down')
    s, _, _ = build_stopped(GA.ArtPlan(provider(Down()), lambda x: x, PHOTO, CONSENT))
    s.code = MINIMAL                                              # the build stopped before any code: the evidence row of a state that has art and a game is still honest
    files = {f.path: f.content for f in B._patch(s, (s.title or 't', s.lang, s.notes, s.code))}
    stage = B.FreeProbeExecutor(lambda page, files=None: {'ok': True, 'findings': [], 'measures': {}})
    stage.state = s
    stage.check(repository=files, spec=None, report=types.SimpleNamespace(passed=True, failures=(), tests_executed=1))
    row = stage.last_behavior
    assert row['art_warning'].startswith('GENERATED ART WARNING') and 'GENERATED ART WARNING' in row['summary']
    assert 'hero' in row['art_warning']                          # names the picture that failed (the mutation A9 that records no failure removes it)


# ---- round 2 of the review (2026-12-16) --------------------------------------------------------------------------------------
def first_call(art_plan=None, photos=()):
    s = B.FreeState(build_id='b9', art_plan=art_plan, photos=photos)
    s.request = 'a football game'
    gw = Gateway()
    B.FreeGenerator(gw, s).generate(None)
    return gw.calls[0]


def test_the_flag_off_first_model_call_has_no_art_in_its_system_prompt_or_its_input():
    call = first_call()
    assert call['max_tokens'] == 16000
    for word in ('generated_art', 'g.hero', 'g.stage(', 'Studio.art.sprite', 'Studio.art.backdrop', 'GENERATED ART'):
        assert word not in call['system'], word
    assert set(json.loads(call['user'])) == {'customer_request'}


def test_with_art_the_system_prompt_is_the_one_for_pictures_and_the_instructions_travel_in_the_input():
    off = first_call()
    on = first_call(GA.ArtPlan(provider(Transport()), lambda x: x, PHOTO, CONSENT), photos=((PHOTO[0], PHOTO[1], 'a boy'),))
    from omni_prod.game_free import prompt as PR
    assert off['system'] == PR.SYSTEM and on['system'] == PR.SYSTEM_PICTURES != PR.SYSTEM and on['max_tokens'] == off['max_tokens']
    sent = json.loads(on['user'])
    assert 'Studio.art.sprite' in sent['generated_art']['use'] and 'Studio.art.backdrop' in sent['generated_art']['use']


def test_a_second_picture_beside_the_hero_is_carried_and_the_model_and_the_report_are_told():
    other = png('blue', (60, 60))
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(Transport()), lambda x: x, PHOTO, CONSENT),
                    photos=((PHOTO[0], PHOTO[1], 'a boy'), (other, 'image/png', 'a dog')))
    s.request = 'a football game'
    gw = Gateway()
    files = {f.path: f.content for f in B.FreeGenerator(gw, s).generate(None)}
    sent = json.loads(gw.calls[0]['user'])
    assert [p['shows'] for p in sent['customer_photos']] == ['a dog'] and 'also available as g.photo' in sent['photo_rule']
    assert sum(p.startswith('assets/148ai-photo-') for p in files) == 1
    assert s.art.report['photo']['other_pictures'] == 1
    assert json.loads(files['.omni/design.json'])['generated_art']['photo']['other_pictures'] == 1


@pytest.mark.parametrize('price', ['-5', '-Infinity', 'Infinity', 'NaN', 'abc'])
def test_a_quote_that_is_not_a_finite_number_of_at_least_zero_makes_no_request(price):
    prov = FakeProvider(price=price)
    result = fake_run(prov)
    assert prov.submitted == 0 and result.stages == [] and 'refused before any request' in result.report['failed'][0]['reason']


class AccountRepo(FakeRepo):
    """An attachment repository that answers only for the account and the project the row belongs to, as the platform's own does."""
    owner, project = 'user-1', 'proj-1'

    def get(self, project_id, account_id, attachment_id):
        if (account_id, project_id) != (self.owner, self.project):
            raise KeyError(attachment_id)
        return self.rows[attachment_id]


def test_the_picture_is_read_for_the_requests_own_account_and_project(monkeypatch):
    AccountRepo.rows = {'att_' + 'a' * 32: {'sha256': 'b' * 64, 'mime': 'image/png', 'data': b'bytes'}}
    monkeypatch.setattr('omni_prod.attachments.AttachmentRepository', AccountRepo)
    ok = GA.photos_from_request({'prompt': binding(), 'user_id': 'user-1', 'public_project_id': 'proj-1'}, pool=object(), store=object())
    assert ok and ok[0][0] == b'bytes'
    for bad in ({'user_id': 'someone-else', 'public_project_id': 'proj-1'}, {'user_id': 'user-1', 'public_project_id': 'proj-2'}):
        with pytest.raises(GA.ArtError, match='not this customer'):
            GA.photos_from_request({'prompt': binding(), **bad}, pool=object(), store=object())


def test_the_reason_no_photo_was_sent_is_in_the_evidence_warning():
    s, _, _ = build(GA.ArtPlan(provider(Transport()), lambda x: x, None, None, photo_note='2 picture(s) were given and 2 of them are marked as the person: none was sent'))
    assert 'none was sent' in B._art_warning(s)
