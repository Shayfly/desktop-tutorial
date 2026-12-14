"""The logo card in Vercel production, 2026-12-13T09:25:49Z (deployment dpl_FMPXBAQvr1fc98bntAvwvNWHwhRB, python3.12):
POST /api/v28/projects/<id>/logo/offer -> UNHANDLED_ERROR "RuntimeError: OMNI_ENABLE_LIVE_BUILD=1 is required", a bare 500.

Root cause (ours): the route built `_logo_translate()` EAGERLY, and that called `_model_gateway_and_executor()`, the builder of the
paid LIVE BUILD (flag check, gateway AND sandbox executor), only to be able to translate one short Hebrew line into English
(max 30 tokens) for the image prompt. The offer needs no live build: the translation needs a gateway, and only when the words
are not ASCII.

REAL: the route functions v28_logo_offer / v28_logo_revise, `_logo_step`, `_logo_error`, the real `_logo_translate` and
`_routed_gateway`, the RoutedModelGateway with its ModelUsePolicy, the OpenAI-compatible client, the real `build_provider`,
the GoogleImageProvider, the SketchSession, the logo_picker and the discovery start (the brief).
DOUBLED: the two HTTP transports (the model's, Google's; each FAILS the test on a URL it does not expect); `_logo_parts` is a
stand-in that calls the real `build_provider` as the route's does, with an in-memory artifact store and journal (a fresh
journal per request unless a test shares one); `_rate_limiter`, `_discovery_account` (a fixed account), `_brief_repo`
(an in-memory repository) and `_logo_ledger` (a list). `load_model_catalog` is patched to an empty catalog EXCEPT in the tests
that name the real catalog (the max_tokens bound), where OMNI_MODEL_CATALOG_JSON is parsed by the real loader.
The environment is the API's on Vercel: no OMNI_ENABLE_LIVE_BUILD.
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

    def __init__(self, text='bakery', fail=None, finish='stop', url=MODEL_URL):
        self.bodies, self.text, self.fail, self.finish, self.url = [], text, fail, finish, url

    def __call__(self, req, timeout=None):
        assert req.full_url == self.url, req.full_url
        self.bodies.append(json.loads(req.data.decode()))
        if self.fail:
            raise self.fail
        body = json.dumps({'model': 'small-model', 'choices': [{'message': {'content': self.text}, 'finish_reason': self.finish}],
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
        assert req.full_url == GOOGLE_URL, 'NOT GOOGLE: ' + req.full_url
        raise error.HTTPError(req.full_url, self.code, 'x', {}, io.BytesIO(b'{}'))


class Scripted(Transport):
    """Google: answers each call as scripted, an int is the HTTP status of a failure, 'ok' a picture."""

    def __init__(self, *steps):
        super().__init__()
        self.steps, self.posts = list(steps), 0

    def __call__(self, req, **kwargs):
        step = self.steps[self.posts] if self.posts < len(self.steps) else 'ok'
        self.posts += 1
        if step == 'ok':
            return super().__call__(req, **kwargs)
        self.urls.append(req.full_url)
        assert req.full_url == GOOGLE_URL, 'NOT GOOGLE: ' + req.full_url
        raise error.HTTPError(req.full_url, step, 'x', {}, io.BytesIO(b'{}'))


class Harness:
    def __init__(self, text=BRIEF_TEXT, env=None, google=None, model=None, journal=None, real_catalog=False):
        self.journal, self.real_catalog = journal, real_catalog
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
            return store, build_provider(os.environ, journal=self.journal or Durable(), artifact_store=self.storage, urlopen=self.google,
                                         sleep=lambda s: None), self.ledger
        self.stack = [mock.patch.object(app, '_discovery_account', return_value=SimpleNamespace(id='usr_1')),
                      mock.patch.object(app, '_brief_repo', return_value=self.repo),
                      mock.patch.object(app, '_rate_limiter', mock.MagicMock()),
                      mock.patch.object(app, '_logo_parts', logo_parts),
                      mock.patch.object(app, '_logo_ledger', lambda: self.ledger),
                      *([] if self.real_catalog else [mock.patch('omni_prod.model_runtime_config.load_model_catalog', return_value=())]),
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


# ---- the money bound of the translation (review of #747, F1, F2) -------------------------------------------------------------
CATALOG = json.dumps([{'name': 'cat-small', 'provider': 'test', 'base_url': 'https://models.example.invalid/v1', 'model': 'small-model',
                       'api_key_env': 'CAT_KEY', 'quality': 80, 'input_per_million': '0.25', 'output_per_million': '1.50',
                       'max_output_tokens': 16384, '_price_source': 'https://example.invalid/pricing (fixture)'}])
REAL_CATALOG = {'OMNI_MODEL_CATALOG_JSON': CATALOG, 'CAT_KEY': 'fixture-only-key', 'OMNI_EXTERNAL_MODELS_JSON': ''}


def test_the_translation_asks_for_30_tokens_on_the_real_catalog_not_the_models_maximum():
    """The catalog route asks each model for ITS OWN max_output_tokens (owner order 2026-11-29) unless the call states an exact
    cap. The catalog here is parsed by the real loader (no patch) and its model allows 16384."""
    with Harness(env=REAL_CATALOG, real_catalog=True) as h:
        h.offer()
    assert [b['max_tokens'] for b in h.model.bodies] == [30], [b.get('max_tokens') for b in h.model.bodies]


def test_a_translation_cut_at_the_limit_is_never_continued():
    """A model that always answers finish_reason 'length' would be asked up to 8 more times (output_continuation): one
    translation must be exactly one provider request."""
    with Harness(env=REAL_CATALOG, real_catalog=True, model=ModelTransport(finish='length')) as h:
        h.offer()
    assert len(h.model.bodies) == 1


# ---- what a customer is told after a partial failure (review of #747, F3, F5) ---------------------------------------------------
def test_after_one_sketch_was_made_the_message_does_not_say_nothing_was_charged_and_a_retry_does_not_pay_it_again():
    google = Scripted('ok', 429, 429, 429, 429)          # the provider retries a 429 four times
    with Harness(google=google) as h:
        exc = h.refused()
        made = len(h.ledger.events)
        retry = Scripted('ok', 'ok', 'ok')
        retry.urls = ['earlier'] * 5                       # a different picture from the ones already stored
        h.google = retry
        h.offer()
    assert made == 1 and google.posts == 5                  # the fact the message is about: one sketch was made and paid
    assert 'Nothing was charged' not in exc.detail['message'] and 'already made' in exc.detail['message']
    assert retry.posts == 2                                 # the retry asks Google for sketches 2 and 3 only, not for sketch 1


def test_a_refused_second_sketch_message_is_true_too():
    with Harness(google=Scripted('ok', 400)) as h:
        exc = h.refused()
    assert len(h.ledger.events) == 1 and exc.status_code == 502
    assert 'Nothing was charged' not in exc.detail['message'] and 'already made' in exc.detail['message']


def test_a_retry_after_an_unknown_outcome_is_a_409_and_pays_no_second_image():
    """The submission journal is shared by the two requests, as the real one is (PostgresSubmissionJournal)."""
    journal, google = Durable(), Scripted(500)
    with Harness(google=google, journal=journal) as h:
        first = h.refused()
        second = h.refused()
    assert (first.status_code, first.detail['error']) == (502, 'CapabilityOutcomeUnknown')
    assert (second.status_code, second.detail['error']) == (409, 'AmbiguousSubmission') and google.posts == 1
    assert len(h.model.bodies) == 2          # known bound: each attempt pays its translation again (STATUS.md)
