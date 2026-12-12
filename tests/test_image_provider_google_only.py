"""The owner 2026-12-12 ("תחבר את ננו בננה במקום רפליקייט. אני לא רוצה שרפליקייט יהיה"): Google (Nano Banana) is the image
provider and Replicate is not used.

No paid call and no network: only the HTTP transport (urlopen) is a fake, and it FAILS THE TEST on any Replicate URL. Everything
else is the real code: build_image_provider, GoogleImageProvider, the capability stage and executor, the logo SketchSession
behind the real ASCII guard, and the real write-env.sh of the worker host.

Every environment here ALSO holds a Replicate token, so a path that still reached Replicate would find it configured.
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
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
from omni_prod.providers.image_provider import (ImageProviderNotConfigured, MemorySubmissionJournal, build_image_capability_stage,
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


# ---- game art (OMNI_GAME_ART=provider) ------------------------------------------------------------------------------------------
def test_game_art_images_come_from_google_when_the_provider_has_its_store():
    transport = Transport()
    provider = build_image_provider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=transport)
    data, mime = ProviderImageSource(provider, build_id='bld_art1').image('player', 'cartoon forest')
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


def test_write_env_selects_nano_banana_and_declares_no_price():
    code, out, dotenv = _write_env({'GEMINI_API_KEY': 'g-' + 'k' * 30})
    assert code == 0, out
    assert 'OMNI_GOOGLE_IMAGE_MODEL=gemini-nano-banana-2.1' in dotenv.splitlines()
    assert 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE=true' in dotenv.splitlines()
    assert 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD' not in dotenv                       # the price stays unknown
    assert 'GEMINI_API_KEY=g-' + 'k' * 30 in dotenv.splitlines()
    assert 'k' * 30 not in out                                                 # the secret is never printed
    assert 'image-provider' not in out                                         # no warning when the key is there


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
