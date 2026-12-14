"""The logo card in Vercel production, 2026-12-13T09:25:49Z (deployment dpl_FMPXBAQvr1fc98bntAvwvNWHwhRB, python3.12):
POST /api/v28/projects/<id>/logo/offer -> UNHANDLED_ERROR "RuntimeError: OMNI_ENABLE_LIVE_BUILD=1 is required", a bare 500.

Root cause (ours): the route built `_logo_translate()` EAGERLY, and that called `_model_gateway_and_executor()`, the builder of the
paid LIVE BUILD (flag check, gateway AND sandbox executor), only to be able to translate one short Hebrew line into English
(max 30 tokens) for the image prompt. The offer needs no live build: the translation needs a gateway, and only when the words
are not ASCII.

The real route (v28_logo_offer / v28_logo_revise), the real `_logo_translate`, the real model gateway and its spend policy, the
real Google provider and the real SketchSession run. Only the two HTTP transports are doubles (the model's and Google's), and
the Google one FAILS the test on any other URL. The environment is the API's on Vercel: no OMNI_ENABLE_LIVE_BUILD.
"""
import io
import json
import os
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock
from urllib import error

import pytest

from omni_prod import investor_app as app
from omni_prod.brand_logo.sketcher import build_provider
from omni_prod.logo_picker import LogoStore
from omni_prod.memory_adapters import MemoryArtifactStore
from tests.test_discovery_endpoints import _MemRepo
from tests.test_image_provider_google_only import ENV as GOOGLE_ENV, GOOGLE_URL, Durable, Ledger, Transport as _Transport
from tests.test_logo_picker import BRIEF_TEXT

ENGLISH_TEXT = 'I want a showcase website for my bakery "Golden Oven" in Tel Aviv with a hero picture of fresh bread'
MODEL_URL = 'https://models.example.invalid/v1/chat/completions'
MODELS = json.dumps([{'name': 'translator', 'base_url': 'https://models.example.invalid/v1', 'model': 'small-model',
                      'api_key': 'fixture-only-key', 'quality': 80}])
# the API's environment on Vercel: Google named, the model gateway and its spend policy set, and NO live-build switch
PROD = {**GOOGLE_ENV, 'OMNI_EXTERNAL_MODELS_JSON': MODELS, 'OMNI_EXTERNAL_BUDGET_USD': '0.05', 'OMNI_EXTERNAL_CALLS_PER_BUILD': '2',
        'OMNI_EXTERNAL_MAX_ESTIMATED_COST_USD_PER_CALL': '0.01'}


class ModelTransport:
    """urlopen of the model gateway: answers an OpenAI-style completion with usage, records every request body."""

    def __init__(self, text='bakery', fail=None):
        self.bodies, self.text, self.fail = [], text, fail

    def __call__(self, req, timeout=None):
        assert req.full_url == MODEL_URL, req.full_url
        self.bodies.append(json.loads(req.data.decode()))
        if self.fail:
            raise self.fail
        body = json.dumps({'model': 'small-model', 'choices': [{'message': {'content': self.text}, 'finish_reason': 'stop'}],
                           'usage': {'prompt_tokens': 150, 'completion_tokens': 3, 'total_tokens': 153}}).encode()
        return io.BytesIO(body)


class Transport(_Transport):
    """Google's answer, a different picture each call (the artifact store keeps pictures by their hash)."""

    def __call__(self, req, **kwargs):
        import base64
        from PIL import Image
        image = io.BytesIO()
        Image.new('RGB', (8, 8), (len(self.urls) * 40 % 256, 20, 200)).save(image, format='PNG')
        self.body = json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(image.getvalue()).decode()}}]}}]}).encode()
        return super().__call__(req, **kwargs)


class FailingGoogle:
    def __init__(self, code):
        self.code, self.urls = code, []

    def __call__(self, req, **kwargs):
        self.urls.append(req.full_url)
        raise error.HTTPError(req.full_url, self.code, 'x', {}, io.BytesIO(b'{}'))


class Harness:
    def __init__(self, text=BRIEF_TEXT, env=None, google=None, model=None):
        self.env = {**PROD, **(env or {})}
        self.google, self.model = google or Transport(), model or ModelTransport()
        self.repo, self.storage, self.ledger = _MemRepo(), MemoryArtifactStore(), Ledger()
        self.req = mock.MagicMock()
        self.req.query_params = {}
        self.text = text

    def __enter__(self):
        def logo_parts(project_id, account, *, paid):      # the real build_provider, exactly as _logo_parts calls it
            store = LogoStore(self.storage, account.id, project_id)
            if not paid:
                return store, None, None
            return store, build_provider(os.environ, journal=Durable(), artifact_store=self.storage, urlopen=self.google,
                                         sleep=lambda s: None), self.ledger
        self.stack = [mock.patch.object(app, '_discovery_account', return_value=SimpleNamespace(id='usr_1')),
                      mock.patch.object(app, '_brief_repo', return_value=self.repo),
                      mock.patch.object(app, '_rate_limiter', mock.MagicMock()),
                      mock.patch.object(app, '_logo_parts', logo_parts),
                      mock.patch.object(app, '_logo_ledger', lambda: self.ledger),
                      mock.patch('omni_prod.model_runtime_config.load_model_catalog', return_value=()),
                      mock.patch('omni_prod.model_gateway.request.urlopen', self.model),
                      mock.patch('omni_prod.providers.google_image.time.sleep'),
                      mock.patch.dict(os.environ, self.env)]
        for p in self.stack:
            p.start()
        os.environ.pop('OMNI_ENABLE_LIVE_BUILD', None)
        self.view = app.v28_discovery_start('prj_1', app.V28DiscoveryStart(prompt=self.text), self.req)
        return self

    def __exit__(self, *exc):
        for p in reversed(self.stack):
            p.stop()

    def offer(self):
        return app.v28_logo_offer('prj_1', app.V28LogoOffer(revision=self.view['brief']['revision']), self.req)

    def refused(self):
        with pytest.raises(app.HTTPException) as caught:
            self.offer()
        return caught.value


def test_the_hebrew_offer_runs_without_the_live_build_switch_and_pays_one_bounded_translation():
    with Harness() as h:
        assert os.environ.get('OMNI_ENABLE_LIVE_BUILD') is None
        out = h.offer()
    assert set(h.google.urls) == {GOOGLE_URL} and len(h.google.urls) == 3          # three sketches, all Google
    assert len(h.model.bodies) == 1 and h.model.bodies[0]['max_tokens'] == 30     # ONE short translation, bounded
    assert len(h.ledger.events) == 3 and 'view' in out


def test_an_english_offer_builds_no_model_gateway_at_all():
    with Harness(text=ENGLISH_TEXT) as h, mock.patch.object(app, '_routed_gateway', side_effect=AssertionError('built')):
        out = h.offer()
    assert h.model.bodies == [] and len(h.google.urls) == 3 and 'view' in out


def test_a_revision_in_hebrew_also_needs_no_live_build_switch():
    with Harness() as h:
        h.offer()
        row = h.repo.latest('prj_1')
        out = app.v28_logo_revise('prj_1', app.V28LogoRevise(revision=row.revision, option='sk_1', change='יותר עגול'), h.req)
    assert len(h.model.bodies) == 2 and len(h.google.urls) == 4 and 'view' in out


def test_the_live_build_still_needs_its_own_switch():
    """The fix does not widen the switch: the builder of paid live BUILDS keeps refusing without it."""
    with mock.patch.dict(os.environ, PROD):
        os.environ.pop('OMNI_ENABLE_LIVE_BUILD', None)
        with pytest.raises(RuntimeError, match='OMNI_ENABLE_LIVE_BUILD=1 is required'):
            app._model_gateway_and_executor()


@pytest.mark.parametrize('env,code,status', [
    ({'OMNI_EXTERNAL_MODELS_JSON': 'not json'}, 'translation_not_configured', 503),
    ({'OMNI_ZERO_COST_MODE': '1'}, 'translation_not_configured', 503),     # spend switched off: the gateway refuses to be built
])
def test_a_translation_that_cannot_run_is_a_named_error_not_a_bare_500(env, code, status):
    with Harness(env=env) as h:
        exc = h.refused()
    assert exc.status_code == status and exc.detail['error'] == code and exc.detail['message']
    assert h.google.urls == []                                                     # nothing was paid for the image


def test_a_model_that_is_unreachable_is_a_named_502():
    with Harness(model=ModelTransport(fail=error.URLError('down'))) as h:
        exc = h.refused()
    assert exc.status_code == 502 and exc.detail['error'] == 'translation_failed' and h.google.urls == []


@pytest.mark.parametrize('google,status,code', [
    (FailingGoogle(400), 502, 'CapabilityProviderFailure'),       # Google refused: nothing created
    (FailingGoogle(500), 502, 'CapabilityOutcomeUnknown'),        # the request may have been charged: not retried
    (FailingGoogle(429), 429, 'ProviderRateLimited'),             # quota: try again later
])
def test_a_google_logo_failure_is_a_named_status_not_a_bare_500(google, status, code):
    with Harness(google=google) as h:
        exc = h.refused()
    assert (exc.status_code, exc.detail['error']) == (status, code) and exc.detail['message']
    assert 'Traceback' not in exc.detail['message']


def test_a_rate_limit_carries_retry_after():
    with Harness(google=FailingGoogle(429)) as h:
        exc = h.refused()
    assert int(exc.headers['Retry-After']) >= 1


def test_spend_switched_off_on_the_api_is_a_named_503():
    """OMNI_ZERO_COST_MODE=1 is the default on a host that never set it: the Google provider refuses with ModelPolicyViolation.
    The translation is a model call and is refused first (translation_failed); with no translation needed the sketch is."""
    with Harness(text=ENGLISH_TEXT, env={'OMNI_ZERO_COST_MODE': '1'}) as h:
        exc = h.refused()
    assert exc.status_code == 503 and exc.detail['error'] == 'logo_spend_disabled' and h.google.urls == []
