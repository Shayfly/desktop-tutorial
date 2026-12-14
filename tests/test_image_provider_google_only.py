"""The owner 2026-12-12 ("תחבר את ננו בננה במקום רפליקייט. אני לא רוצה שרפליקייט יהיה"): Google (Nano Banana) is the image
provider and Replicate is not used.

No paid call and no network: only the HTTP transport (urlopen) is a fake, and it FAILS THE TEST on any Replicate URL. Everything
else is the real code: build_image_provider, GoogleImageProvider, the capability stage and executor, the logo SketchSession
behind the real ASCII guard, and the real write-env.sh of the worker host.

Every environment here ALSO holds a Replicate token, so a path that still reached Replicate would find it configured.
"""
import base64
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from decimal import Decimal
from urllib import error
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from omni_prod.brand_logo.sketcher import LogoBrief, LogoConfigError, SketchSession, build_provider
from omni_prod.brand_logo.vector_fallback import build_vector_provider
from omni_prod.capabilities import CapabilityPlan, CapabilityRequirement
from omni_prod.capability_repository import MemoryCapabilityRepository
from omni_prod.capability_worker import CapabilityStageBlocked
from omni_prod.game_kit.art import ProviderImageSource
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.provider_contracts import UNPRICED_PREFIX
from omni_prod.providers.google_image import GoogleImageProvider
from omni_prod.providers.image_provider import (AmbiguousSubmission, ImageProviderNotConfigured, MemorySubmissionJournal, build_image_capability_stage,
                                               build_image_provider, build_image_quote_resolver, image_provider_readiness)

ROOT = Path(__file__).resolve().parents[1]
GOOGLE_URL = 'https://generativelanguage.googleapis.com/v1beta/models/gemini-nano-banana-2.1:generateContent'
REPLICATE_TOKEN = 'r8_' + 'a' * 37
ENV = {'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'GEMINI_API_KEY': 'test-gemini-key',
       'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true', 'REPLICATE_API_TOKEN': REPLICATE_TOKEN,
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
NO_KEY = {k: v for k, v in ENV.items() if k != 'GEMINI_API_KEY'}
REQ = CapabilityRequirement('hero', 'media.image.generate', 'hero', True, constraints={'prompt': 'An original blue door'})
BRIEF = LogoBrief(name='x', category='restaurants', field_en='seafood restaurant', character_en='warm', audience_en='families',
                  colours=('#1f5f8b',))


SLEPT = []


@pytest.fixture(autouse=True)
def _no_real_sleep():
    """The 429 backoff of the Google provider sleeps: record it, never wait."""
    SLEPT.clear()
    with mock.patch('omni_prod.providers.google_image.time.sleep', side_effect=SLEPT.append):
        yield


class Durable(MemorySubmissionJournal):
    durable = True


class Transport:
    """urlopen: answers Google, and fails the test on anything else (above all api.replicate.com)."""

    def __init__(self):
        self.urls = []
        image = io.BytesIO()
        Image.new('RGB', (8, 8), 'blue').save(image, format='PNG')
        self.body = json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(image.getvalue()).decode()}}]}}]}).encode()

    def __call__(self, req, **kwargs):
        self.urls.append(req.full_url)
        assert 'replicate' not in req.full_url, 'REPLICATE WAS CALLED: ' + req.full_url
        assert req.full_url == GOOGLE_URL, req.full_url
        return io.BytesIO(self.body)


class Ledger:
    def __init__(self):
        self.events = []

    def record_usage_event(self, **kw):
        self.events.append(kw)
        return True


def test_a_builds_image_requests_go_to_google_and_never_to_replicate():
    transport, store, repository = Transport(), MemoryArtifactStore(), MemoryCapabilityRepository()
    plan = CapabilityPlan((REQ,), ('media.image.generate',))
    quotes = build_image_quote_resolver(ENV)(plan)
    assert quotes[REQ.id].provider.startswith('gemini-image-gemini-nano-banana-2.1')
    # the price is unknown, and recorded as unknown (the unpriced marker), not as a price
    assert quotes[REQ.id].quote.pricing_version.startswith(UNPRICED_PREFIX)
    stage = build_image_capability_stage(env=ENV, repository=repository, artifact_store=store, journal=Durable(),
                                         worker_id='w', urlopen=transport)
    repository.create_plan(build_id='b1', plan=plan)
    result = stage.executor.execute_plan(build_id='b1', project_id='p1', plan=plan, assignments=quotes, now=100)
    assert result.status == 'VERIFIED'
    assert transport.urls == [GOOGLE_URL]


def test_with_a_google_model_named_the_selected_provider_is_google_even_when_a_replicate_token_is_present():
    provider = build_image_provider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=Transport())
    assert provider.name == 'gemini-image-gemini-nano-banana-2.1'
    assert image_provider_readiness(ENV)['provider'] == 'google'


def test_google_named_but_key_missing_is_loud_and_never_falls_back_to_replicate():
    with pytest.raises(ImageProviderNotConfigured, match='GEMINI_API_KEY'):
        build_image_provider(NO_KEY, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=Transport())
    ready = image_provider_readiness(NO_KEY)
    assert ready['status'] == 'NOT_CONFIGURED' and 'GEMINI_API_KEY' in ready['reason']
    assert ready['provider'] == 'google'


@pytest.mark.parametrize('required', [True, False])
def test_a_build_that_needs_an_image_is_blocked_with_the_reason_when_the_key_is_missing(required):
    transport, repository = Transport(), MemoryCapabilityRepository()
    stage = build_image_capability_stage(env=NO_KEY, repository=repository, artifact_store=MemoryArtifactStore(),
                                         journal=Durable(), worker_id='w', urlopen=transport)
    req = CapabilityRequirement('hero', 'media.image.generate', 'hero', required, constraints={'prompt': 'a door'})
    with pytest.raises(CapabilityStageBlocked, match='image provider NOT_CONFIGURED.*GEMINI_API_KEY') as caught:
        stage.prepare(build_id='b1', project_id='p1', plan=CapabilityPlan((req,), ('media.image.generate',)),
                      authorized_maximum_usd=1, now=1)
    assert caught.value.evidence['image_provider']['status'] == 'NOT_CONFIGURED'
    assert transport.urls == []


def test_a_build_with_no_image_is_not_blocked_by_a_missing_google_key():
    stage = build_image_capability_stage(env=NO_KEY, repository=MemoryCapabilityRepository(),
                                         artifact_store=MemoryArtifactStore(), journal=Durable(), worker_id='w')
    assert stage.assignments_resolver(CapabilityPlan((), ())) == {}


def test_the_pricing_resolver_does_not_crash_on_a_missing_key():
    assert build_image_quote_resolver(NO_KEY)(CapabilityPlan((REQ,), ('media.image.generate',))) == {}


# ---- failures: named, bounded, and a definite refusal never leaves the journal ambiguous (review of #734, B2) --------------
def _http(code, headers=None):
    def urlopen(req, **kw):
        raise error.HTTPError(req.full_url, code, 'x', headers or {}, io.BytesIO(b'{}'))
    return urlopen


def _body(payload):
    return lambda req, **kw: io.BytesIO(json.dumps(payload).encode())


def _timeout(req, **kw):
    raise TimeoutError('timed out')


def _incomplete(req, **kw):
    raise http.client.IncompleteRead(b'partial')


SAFETY = _body({'candidates': [{'finishReason': 'IMAGE_SAFETY', 'content': {'parts': []}}]})
OPTIONAL = CapabilityRequirement('hero', 'media.image.generate', 'hero', False, constraints={'prompt': 'An original blue door'})


def _run_build(transport, req, journal=None):
    from omni_prod.capability_executor import CapabilityExecutionError  # noqa: F401
    repository, store = MemoryCapabilityRepository(), MemoryArtifactStore()
    plan = CapabilityPlan((req,), ('media.image.generate',))
    quotes = build_image_quote_resolver(ENV)(plan)
    stage = build_image_capability_stage(env=ENV, repository=repository, artifact_store=store, journal=journal or Durable(),
                                         worker_id='w', urlopen=transport)
    repository.create_plan(build_id='b1', plan=plan)
    return repository, lambda: stage.executor.execute_plan(build_id='b1', project_id='p1', plan=plan, assignments=quotes, now=100)


def test_the_google_request_asks_for_one_image_and_sends_no_max_output_tokens():
    seen = []

    def urlopen(req, **kw):
        seen.append(json.loads(req.data))
        return Transport()(req)
    GoogleImageProvider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=urlopen).submit(REQ, idempotency_key='k')
    config = seen[0]['generationConfig']
    # Google: the Nano Banana image models do not support max_output_tokens ("can cause incomplete or failed requests")
    assert 'maxOutputTokens' not in config
    assert config['responseModalities'] == ['IMAGE'] and config['imageConfig']['imageSize'] == '1K'   # shape NOT verified live


@pytest.mark.parametrize('required', [True, False])
def test_a_google_429_is_a_degraded_image_and_the_build_goes_on_as_with_replicate(required):
    req = REQ if required else OPTIONAL
    repository, run = _run_build(_http(429, {'Retry-After': '7'}), req)
    summary = run()                                           # does not raise: no worker_exception
    assert summary.degraded_requirements == ('hero',) and summary.failed_requirements == ('hero',)
    row = repository.requirements(build_id='b1')[0]
    assert row['status'] == 'FAILED' and row['verification']['degraded'] == 'provider_rate_limited'
    assert row['verification']['retry_after_seconds'] == 7


@pytest.mark.parametrize('transport,reason', [(_http(400), 'HTTP 400'), (_http(403), 'HTTP 403'), (SAFETY, 'safety filters'),
                                              (_http(500), 'HTTP 500'), (_timeout, 'did not complete'),
                                              (_incomplete, 'IncompleteRead'), (_http(408), 'HTTP 408')])
def test_a_required_image_the_provider_refuses_fails_with_a_named_reason_not_worker_exception(transport, reason):
    from omni_prod.capability_executor import CapabilityExecutionError
    from omni_prod.worker_tasks import failure_code
    _, run = _run_build(transport, REQ)
    with pytest.raises(CapabilityExecutionError, match=reason) as caught:
        run()
    assert failure_code(caught.value) == 'capability_gate_failed'


def test_an_internal_executor_error_is_still_an_internal_error_not_a_capability_gate_failure():
    from omni_prod.capability_executor import CapabilityExecutionError
    from omni_prod.worker_tasks import failure_code
    assert failure_code(CapabilityExecutionError('requirement quote CAS failed')) == 'worker_exception'


@pytest.mark.parametrize('transport,reason', [(_http(500), 'HTTP 500'), (SAFETY, 'safety filters')])
def test_an_optional_image_the_provider_refuses_does_not_fail_the_build_and_keeps_the_reason(transport, reason):
    repository, run = _run_build(transport, OPTIONAL)
    summary = run()
    assert summary.status == 'PARTIAL' and summary.failed_requirements == ('hero',)
    assert reason in repository.requirements(build_id='b1')[0]['verification']['failure_reason']


@pytest.mark.parametrize('transport,definite', [(_http(429), True), (_http(400), True), (SAFETY, True),
                                               (_http(500), False), (_timeout, False), (_http(408), False),
                                               (_incomplete, False)])
def test_the_journal_is_closed_after_a_definite_refusal_and_stays_open_when_the_outcome_is_ambiguous(transport, definite):
    journal, store = Durable(), MemoryArtifactStore()
    first = GoogleImageProvider(ENV, journal=journal, artifact_store=store, urlopen=transport)
    with pytest.raises(Exception):
        first.submit(REQ, idempotency_key='k1')
    again = GoogleImageProvider(ENV, journal=journal, artifact_store=store, urlopen=Transport())
    if definite:
        assert again.submit(REQ, idempotency_key='k1').idempotency_key == 'k1'      # a later retry is allowed
    else:
        with pytest.raises(AmbiguousSubmission):                                   # never paid for twice on a guess
            again.submit(REQ, idempotency_key='k1')


def test_a_google_429_is_retried_with_the_bounded_backoff_of_replicate_and_then_succeeds():
    calls, ok = [], Transport()

    def urlopen(req, **kw):
        calls.append(1)
        if len(calls) < 3:
            raise error.HTTPError(req.full_url, 429, 'x', {}, io.BytesIO(b''))
        return ok(req)
    provider = GoogleImageProvider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=urlopen)
    assert provider.submit(REQ, idempotency_key='k').idempotency_key == 'k'
    assert len(calls) == 3 and SLEPT == [2.0, 4.0]


@pytest.mark.parametrize('retry_after', ['20', '1'])
def test_a_google_429_that_never_ends_stops_at_the_replicate_bounds_and_leaves_the_journal_closed(retry_after):
    from omni_prod.providers import image_provider as ip
    calls, journal = [], Durable()

    def urlopen(req, **kw):
        calls.append(1)
        if len(calls) > 100:
            raise AssertionError('unbounded retry')
        raise error.HTTPError(req.full_url, 429, 'x', {'Retry-After': retry_after}, io.BytesIO(b''))
    provider = GoogleImageProvider(ENV, journal=journal, artifact_store=MemoryArtifactStore(), urlopen=urlopen)
    with pytest.raises(ip.ProviderRateLimited) as caught:
        provider.submit(REQ, idempotency_key='k')
    assert caught.value.retry_after_seconds == int(retry_after)
    assert len(calls) == ip.RATE_LIMIT_ATTEMPTS and sum(SLEPT) <= ip.RATE_LIMIT_BUDGET_SECONDS
    assert journal.find('k:0') is None


@pytest.mark.parametrize('transport', [_http(500), _timeout, _incomplete, _http(408)])
def test_an_ambiguous_outcome_is_never_retried_inside_the_request(transport):
    calls = []

    def counting(req, **kw):
        calls.append(1)
        return transport(req, **kw)
    with pytest.raises(Exception):
        GoogleImageProvider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(),
                            urlopen=counting).submit(REQ, idempotency_key='k')
    assert len(calls) == 1 and SLEPT == []


def test_a_non_safety_finish_reason_is_named_as_it_is_not_as_a_safety_block():
    stopped = _body({'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': []}}]})
    with pytest.raises(Exception, match='finishReason.*MAX_TOKENS') as caught:
        GoogleImageProvider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(),
                            urlopen=stopped).submit(REQ, idempotency_key='k')
    assert 'safety' not in str(caught.value)


# ---- the brand logo kit ---------------------------------------------------------------------------------------------------
def test_logo_sketches_go_to_google_and_never_to_replicate():
    transport, ledger = Transport(), Ledger()
    provider = build_provider(ENV, journal=Durable(), urlopen=transport, artifact_store=MemoryArtifactStore(),
                              sleep=lambda s: None)
    session = SketchSession(brief=BRIEF, build_id='bld_logo1', provider=provider, ledger=ledger)
    sketches = session.first_round()
    assert len(sketches) == 3 and set(transport.urls) == {GOOGLE_URL} and len(transport.urls) == 3
    assert {s.model for s in sketches} == {'gemini-nano-banana-2.1'}
    assert {e['provider'] for e in ledger.events} == {'gemini-image-gemini-nano-banana-2.1'}
    assert all('replicate' not in e['evidence']['price_source'] for e in ledger.events)
    assert provider.raster_only is True


def test_the_logo_ledger_uses_the_one_configured_google_price_when_there_is_one():
    """Law 9: capability images and logo sketches read OMNI_GOOGLE_IMAGE_MAXIMUM_USD; the table row is only the fallback."""
    for env, expected in ((ENV, Decimal('0.0336')),
                          ({**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.05',
                            'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://example.com/price'}, Decimal('0.05'))):
        ledger = Ledger()
        provider = build_provider(env, journal=Durable(), urlopen=Transport(), artifact_store=MemoryArtifactStore())
        session = SketchSession(brief=BRIEF, build_id='bld_p', provider=provider, ledger=ledger)
        sketches = session.first_round()
        assert {e['estimated_cost_usd'] for e in ledger.events} == {expected} == {s.cost_usd for s in sketches}
        assert session.spent_usd == expected * 3 and session.evidence()['unit_usd'] == str(expected)
        if env is not ENV:
            assert 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD' in ledger.events[0]['evidence']['price_source']
            capability = build_image_quote_resolver(env)(CapabilityPlan((REQ,), ('media.image.generate',)))
            assert capability[REQ.id].quote.maximum_cost_usd == expected


def test_logo_provider_with_the_key_missing_is_a_named_config_error_not_replicate():
    with pytest.raises(LogoConfigError, match='GEMINI_API_KEY.*Replicate is not used'):
        build_provider(NO_KEY, journal=Durable(), urlopen=Transport(), artifact_store=MemoryArtifactStore())


def test_logo_provider_without_durable_storage_is_refused_not_silently_built():
    with pytest.raises(LogoConfigError, match='durable object storage'):
        build_provider(ENV, journal=Durable(), urlopen=Transport())


def test_there_is_no_google_vector_model_so_the_vector_fallback_refuses_instead_of_asking_replicate():
    with pytest.raises(LogoConfigError, match='raster images only'):
        build_vector_provider(ENV, journal=Durable(), urlopen=Transport())


def test_choose_wires_no_vector_fallback_for_a_raster_provider():
    """The real offer -> choose flow of the logo picker on Google: make_fallback (the Replicate vector model) is never asked for;
    a trace that misses its criterion is refused loudly (VectorFallbackRefused), not rescued by a second provider."""
    from omni_prod import discovery as d
    from omni_prod import logo_picker as LP
    from omni_prod.brand_logo.kit import VectorFallbackRefused
    from tests.test_logo_picker import BRIEF_TEXT, MemStore, translate
    transport = Transport()
    provider = build_provider(ENV, journal=Durable(), urlopen=transport, artifact_store=MemoryArtifactStore())
    store, brief, ledger = LP.LogoStore(MemStore(), 'usr_1', 'prj_1'), d.start(BRIEF_TEXT), Ledger()
    args = dict(project_id='prj_1', provider=provider, ledger=ledger, store=store)
    LP.offer(brief, translate=translate, **args)
    with mock.patch('omni_prod.brand_logo.vector_fallback.make_fallback', side_effect=AssertionError('asked for a vector')):
        try:
            LP.choose(brief, 'sk_1', **args)
        except VectorFallbackRefused as exc:
            assert 'wired: False' in str(exc)
    assert set(transport.urls) == {GOOGLE_URL}


# ---- logo configuration: named refusals, never a KeyError or a bare 500 (review of #734, S2 and S3) ------------------------
UNPRICED_MODEL = 'gemini-3-pro-image'          # in DIRECT_IMAGE_MODELS (so readiness is PARTIAL) but with no logo price row


def test_a_google_model_without_a_logo_price_row_is_refused_by_name_and_is_not_ready():
    from omni_prod.brand_logo.sketcher import google_logo_problem
    env = {**ENV, 'OMNI_GOOGLE_IMAGE_MODEL': UNPRICED_MODEL}
    assert 'no sourced price row' in google_logo_problem(env) and UNPRICED_MODEL in google_logo_problem(env)
    with pytest.raises(LogoConfigError, match='no sourced price row'):
        build_provider(env, journal=Durable(), urlopen=Transport(), artifact_store=MemoryArtifactStore())
    assert google_logo_problem(ENV) is None


def test_a_logo_session_on_an_unpriced_model_raises_a_named_config_error_not_a_key_error():
    provider = mock.Mock(model=UNPRICED_MODEL, raster_only=True)
    with pytest.raises(LogoConfigError, match='no price row'):
        SketchSession(brief=BRIEF, build_id='bld_x', provider=provider, ledger=Ledger())


def test_the_logo_card_is_not_ready_when_commercial_use_is_off_or_the_model_is_unpriced():
    pytest.importorskip('fastapi')
    from omni_prod import investor_app
    with mock.patch.object(investor_app, '_logo_ledger', return_value=object()):
        with mock.patch.dict(os.environ, ENV):
            assert investor_app._logo_ready() is True
        with mock.patch.dict(os.environ, {**ENV, 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'false'}):
            assert investor_app._logo_ready() is False
        with mock.patch.dict(os.environ, {**ENV, 'OMNI_GOOGLE_IMAGE_MODEL': UNPRICED_MODEL}):
            assert investor_app._logo_ready() is False


def test_a_logo_request_with_commercial_use_off_is_the_named_503_not_a_bare_500():
    """The real route (v28_logo_offer) and the real build_provider: only the account, the repository and the storage are
    stubbed. Before the fix the config error escaped the route's try block as an unhandled 500. `_logo_parts` is replaced by
    a stand-in that calls the real build_provider exactly as the real one does, because another test module
    (tests/logo_photos_server.py) leaves `_logo_parts` patched for the rest of a run (also on main)."""
    pytest.importorskip('fastapi')
    from types import SimpleNamespace
    from omni_prod import investor_app as app
    from tests.test_discovery_endpoints import _MemRepo
    from tests.test_logo_picker import BRIEF_TEXT
    repo, request = _MemRepo(), mock.MagicMock()
    request.query_params = {}
    env = {**ENV, 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'false'}
    storage = MemoryArtifactStore()

    def logo_parts(project_id, account, *, paid):
        from omni_prod.logo_picker import LogoStore
        return LogoStore(storage, account.id, project_id), build_provider(os.environ, journal=Durable(), artifact_store=storage), Ledger()
    with mock.patch.object(app, '_discovery_account', return_value=SimpleNamespace(id='usr_1')), \
            mock.patch.object(app, '_brief_repo', return_value=repo), mock.patch.object(app, '_rate_limiter', mock.MagicMock()), \
            mock.patch.object(app, '_logo_parts', logo_parts), mock.patch.dict(os.environ, env):
        view = app.v28_discovery_start('prj_1', app.V28DiscoveryStart(prompt=BRIEF_TEXT), request)
        with pytest.raises(app.HTTPException) as caught:
            app.v28_logo_offer('prj_1', app.V28LogoOffer(revision=view['brief']['revision']), request)
    assert caught.value.status_code == 503 and caught.value.detail['error'] == 'LogoConfigError'
    assert 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE' in caught.value.detail['message']


# ---- game art (OMNI_GAME_ART=provider) ------------------------------------------------------------------------------------------
def test_game_art_images_come_from_google_when_the_provider_has_its_store():
    transport = Transport()
    provider = build_image_provider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=transport)
    # an opaque role (background): a sprite is a transparent request of the transparent model, see
    # tests/test_game_art_google_transparent.py
    data, mime = ProviderImageSource(provider, build_id='bld_art1').image('background', 'cartoon forest')
    assert mime == 'image/png' and data.startswith(b'\x89PNG') and transport.urls == [GOOGLE_URL]


def test_the_worker_hands_the_game_art_provider_its_artifact_store():
    """Without a store the Google provider refuses every image and art.attach drops each role: the game would silently play
    procedurally. game_engine_for must pass the workspace storage on."""
    from omni_prod import worker_tasks
    seen = {}

    def fake_build(env, **kw):
        seen.update(kw)
        raise RuntimeError('stop here')
    jobs = mock.Mock()
    jobs.get_request.return_value = {'user_id': 'usr_x', 'build_contract': {'output_family': 'game'}}
    storage = object()
    app = mock.Mock()
    app._v28.engine.workspace.storage = storage
    with mock.patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'all', 'OMNI_GAME_ART': 'provider'}), \
            mock.patch('omni_prod.providers.image_provider.build_image_provider', fake_build), \
            mock.patch('omni_prod.investor_app._v28', app._v28), mock.patch('omni_prod.investor_app._v28_pool', object()), \
            mock.patch('omni_prod.providers.image_provider.PostgresSubmissionJournal', lambda pool: Durable()):
        with pytest.raises(RuntimeError, match='stop here'):
            worker_tasks.game_engine_for(jobs, 'bld_1', engine=object(), gateway=None)
    assert seen['artifact_store'] is storage


# ---- the worker host's environment ------------------------------------------------------------------------------------------------
def _write_env(extra=None, worker_env_extra=None):
    host = ROOT / 'infra' / 'worker-host'
    base = {'OMNI_ENV': 'staging', 'OMNI_S3_ENDPOINT': 'https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com',
            'OMNI_S3_BUCKET': 'omni-artifacts', 'OMNI_S3_ACCESS_KEY': 'a' * 32, 'OMNI_S3_SECRET_KEY': 'b' * 64,
            'OMNI_SANDBOX_SHARED_SECRET': 's' * 40, 'OMNI_MODEL_CATALOG_JSON': '[]',
            'OMNI_PREVIEW_HOST_SUFFIX': '127-0-0-1.sslip.io', 'OMNI_PREVIEW_RUNTIME_HOST': 'test-host', 'OMNI_INTAKE_MODEL': '0'}
    base.update(worker_env_extra or {})
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(host / 'write-env.sh', d)
        shutil.copy(host / 'model-catalog.json', d)
        env = {'PATH': os.environ['PATH'], 'HOME': d, 'GITHUB_SHA': 'test',
               'WORKER_ENV': '\n'.join(f'{k}={v}' for k, v in base.items())}
        env.update(extra or {})
        p = subprocess.run(['bash', os.path.join(d, 'write-env.sh')], env=env, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr, Path(d, '.env').read_text()


def test_write_env_selects_nano_banana_and_declares_the_owners_price():
    code, out, dotenv = _write_env({'GEMINI_API_KEY': 'g-' + 'k' * 30})
    assert code == 0, out
    assert 'OMNI_GOOGLE_IMAGE_MODEL=gemini-nano-banana-2.1' in dotenv.splitlines()
    assert 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE=true' in dotenv.splitlines()
    assert 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD=0.0336' in dotenv.splitlines()      # the owner 2026-12-13
    assert 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE=https://ai.google.dev/gemini-api/docs/pricing' in dotenv.splitlines()
    assert 'GEMINI_API_KEY=g-' + 'k' * 30 in dotenv.splitlines()
    assert 'k' * 30 not in out                                                 # the secret is never printed
    assert 'image-provider' not in out                                         # no warning when the key is there


def test_write_env_price_is_overridable_and_the_written_env_quotes_every_image_at_it():
    code, out, dotenv = _write_env({'GEMINI_API_KEY': 'g-' + 'k' * 30}, worker_env_extra={'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.05'})
    assert code == 0 and dotenv.count('OMNI_GOOGLE_IMAGE_MAXIMUM_USD=') == 1 and 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD=0.05' in dotenv
    code, out, dotenv = _write_env({'GEMINI_API_KEY': 'g-' + 'k' * 30})
    written = dict(l.split('=', 1) for l in dotenv.splitlines() if '=' in l and l.split('=', 1)[0].startswith(('OMNI_GOOGLE', 'GEMINI')))
    assert 'k' * 30 not in out
    for count in (1, 7):          # the real quote path: one image, and the sum over N images
        req = CapabilityRequirement('hero', 'media.image.generate', 'hero', True, quantity=count,
                                    constraints={'prompt': 'An original blue door'})
        quotes = build_image_quote_resolver(written)(CapabilityPlan((req,), ('media.image.generate',)))
        quote = quotes['hero'].quote
        assert not quote.pricing_version.startswith(UNPRICED_PREFIX)
        assert quote.maximum_cost_usd == Decimal('0.0336') * count, quote


def test_write_env_is_loud_when_the_key_is_missing():
    code, out, dotenv = _write_env()
    assert code == 0, out
    assert '::warning title=image-provider::' in out and 'GEMINI_API_KEY' in out and 'Replicate is not used' in out


def test_write_env_key_from_worker_env_counts_and_an_operator_model_wins():
    code, out, dotenv = _write_env(worker_env_extra={'GEMINI_API_KEY': 'wk-' + 'z' * 30, 'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-3-pro-image'})
    assert code == 0, out
    assert dotenv.count('OMNI_GOOGLE_IMAGE_MODEL=') == 1 and 'OMNI_GOOGLE_IMAGE_MODEL=gemini-3-pro-image' in dotenv
    assert '::warning title=image-provider' not in out


def test_the_deploy_passes_the_gemini_secret_and_the_worker_container_reads_the_env_file():
    workflow = (ROOT / '.github' / 'workflows' / 'deploy-worker.yml').read_text()
    step = re.search(r'- name: Write environment file\n(.*?)run: bash infra/worker-host/write-env.sh', workflow, re.S).group(1)
    assert 'GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}' in step
    compose = (ROOT / 'infra' / 'worker-host' / 'docker-compose.yml').read_text()
    worker = re.search(r'\n  worker:\n(.*?)\n  intake-worker:', compose, re.S).group(1)
    assert 'env_file: .env' in worker                                          # every name written to .env reaches the container
    assert 'GEMINI_API_KEY' not in compose                                     # and no value is written into the compose file
