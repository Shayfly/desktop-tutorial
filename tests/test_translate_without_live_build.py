"""The customer cards that translate a few words (the logo, the photo search) on the API, with and without the live-build switch.

Production, Vercel, 2026-12-15T18:09:21Z (dpl_G97ica22mhMAZJcokxJWiEqtsER8): POST /api/v28/projects/<id>/logo/offer ->
UNHANDLED_ERROR "RuntimeError: OMNI_ENABLE_LIVE_BUILD=1 is required" @ investor_app.py:960 < :2509 < :2592. Those lines are the
code of 2276c87 (2026-12-13): `_logo_translate()` called `_model_gateway_and_executor()`, the builder of a paid LIVE BUILD
(flag check, gateway AND sandbox executor), to translate one Hebrew line. #747 (61343a0, 2026-12-14) moved the logo to
`_routed_gateway()`; it reached production only with a later release. The photo search kept the same call
(`_photo_translate`), so every search in Hebrew answered a bare 500 on the API, where the switch is off by design.

REAL: the routes v28_photos_search and v28_logo_offer, `_photo_translate`, `_photo_error`, `_logo_translate`, `_logo_error`,
`_routed_gateway` with its ModelUsePolicy and the OpenAI-compatible client, photo_picker, the Unsplash client.
DOUBLED: the model's HTTP transport and Unsplash's (each records every request), the brief repository, the account, the
rate limiter, and for the logo the harness of tests/test_logo_offer_named_errors.py (Google's transport, the artifact store).
"""
import contextlib
import json
import os
import sys
from types import SimpleNamespace
from unittest import mock

import pytest

from omni_prod import investor_app as app
from omni_prod import photo_picker as pp
from omni_prod.providers import unsplash as U
from tests.test_discovery_endpoints import _MemRepo
from tests.test_conflict_409_in_words import run_js
from tests.test_logo_offer_named_errors import CATALOG, PROD, REAL_CATALOG, Harness, ModelTransport
from tests.test_unsplash_picker import BRIEF_TEXT, KEY, FakeUnsplash

HEBREW_QUERY = 'לחם טרי בתנור'


class Photos:
    def __init__(self, env=None, model=None, live_build=None, real_catalog=False):
        self.env, self.real_catalog = {**PROD, **(env or {})}, real_catalog
        self.model = model or ModelTransport(text='fresh bread in an oven')
        self.fake, self.repo, self.live_build = FakeUnsplash(), _MemRepo(), live_build
        self.req = mock.MagicMock()
        self.req.query_params = {}

    def __enter__(self):
        self.stack = [mock.patch.object(app, '_discovery_account', return_value=SimpleNamespace(id='usr_1')),
                      mock.patch.object(app, '_brief_repo', return_value=self.repo),
                      mock.patch.object(app, '_rate_limiter', mock.MagicMock()),
                      mock.patch.object(app, '_photo_client',
                                        side_effect=lambda: U.UnsplashClient({U.KEY_ENV: KEY}, transport=self.fake)),
                      mock.patch.object(app, '_model_gateway_and_executor',
                                        side_effect=AssertionError('the photo search asked the live-build builder')),
                      *([] if self.real_catalog else [mock.patch('omni_prod.model_runtime_config.load_model_catalog', return_value=())]),
                      mock.patch('omni_prod.model_gateway.request.urlopen', self.model),
                      mock.patch.dict(os.environ, self.env)]
        for p in self.stack:
            p.start()
        os.environ.pop('OMNI_ENABLE_LIVE_BUILD', None)
        if self.live_build is not None:
            os.environ['OMNI_ENABLE_LIVE_BUILD'] = self.live_build
        app.v28_discovery_start('prj_1', app.V28DiscoveryStart(prompt=BRIEF_TEXT), self.req)
        return self

    def __exit__(self, *exc):
        for p in reversed(self.stack):
            p.stop()

    def search(self, query=HEBREW_QUERY):
        return app.v28_photos_search('prj_1', app.V28PhotoSearch(place='hero', query=query), self.req)

    def refused(self, query=HEBREW_QUERY):
        with pytest.raises(app.HTTPException) as caught:
            self.search(query)
        return caught.value


def _search_words(fake):
    from urllib import parse
    return [parse.parse_qs(parse.urlsplit(c[1]).query)['query'][0] for c in fake.calls]


@pytest.mark.parametrize('live_build', [None, '1'])
def test_a_hebrew_photo_search_translates_through_the_gateway_with_or_without_the_switch(live_build):
    with Photos(live_build=live_build) as h:
        out = h.search()
    assert len(out['candidates']) == 9
    assert len(h.model.bodies) == 1 and h.model.bodies[0]['max_tokens'] == 30        # ONE short translation, bounded
    assert _search_words(h.fake) == ['fresh bread in an oven']                       # Unsplash got English words


def test_an_english_photo_search_builds_no_model_gateway():
    with Photos() as h, mock.patch.object(app, '_routed_gateway', side_effect=AssertionError('built')):
        out = h.search('fresh bread')
    assert len(out['candidates']) == 9 and h.model.bodies == []


def test_a_photo_translation_is_never_continued():
    with Photos(model=ModelTransport(text='fresh', finish='length')) as h:
        h.search()
    assert len(h.model.bodies) == 1                                                   # continuation_bound 0


@pytest.mark.parametrize('env', [{'OMNI_EXTERNAL_MODELS_JSON': 'not json'}, {'OMNI_ZERO_COST_MODE': '1'}])
def test_a_photo_translation_that_cannot_run_is_a_named_503_in_hebrew(env):
    with Photos(env=env) as h:
        exc = h.refused()
    assert exc.status_code == 503 and exc.detail['error'] == 'translation_not_configured'
    assert exc.detail['messages']['he'] == app._said('translation_not_configured')['he']
    assert h.fake.calls == [] and h.model.bodies == []                                # nothing was asked or paid


@pytest.mark.parametrize('live_build', [None, '1'])
def test_the_logo_offer_never_asks_the_live_build_builder(live_build):
    with Harness() as h, mock.patch.object(app, '_model_gateway_and_executor',
                                           side_effect=AssertionError('the logo asked the live-build builder')):
        if live_build:
            os.environ['OMNI_ENABLE_LIVE_BUILD'] = live_build
        out = h.offer()
    assert 'view' in out and len(h.google.urls) == 3 and len(h.model.bodies) == 1


def test_a_logo_without_an_image_provider_is_a_503_in_hebrew_and_pays_nothing():
    with Harness(env={'GEMINI_API_KEY': ''}) as h:
        exc = h.refused()
    assert exc.status_code == 503 and exc.detail['error'] == 'LogoConfigError'
    assert exc.detail['messages'] == app._said('LogoConfigError')
    assert h.google.urls == [] and h.ledger.events == []


def test_a_missing_logo_library_is_a_named_503_not_a_bare_500():
    missing = ModuleNotFoundError("No module named 'vtracer'", name='vtracer')
    with Harness() as h, mock.patch('omni_prod.logo_picker.offer', side_effect=missing):
        exc = h.refused()
    assert exc.status_code == 503 and exc.detail['error'] == 'logo_dependency_missing'
    assert 'vtracer' in exc.detail['message'] and exc.detail['messages']['he']


def test_the_logo_parts_503s_say_what_is_missing_in_hebrew():
    account = SimpleNamespace(id='usr_1')
    with mock.patch.object(app._v28.engine, 'workspace', SimpleNamespace(storage=None)):
        with pytest.raises(app.HTTPException) as caught:
            app._logo_parts('prj_1', account, paid=False)
    assert caught.value.status_code == 503 and caught.value.detail['error'] == 'logo_storage_unavailable'
    assert caught.value.detail['messages'] == app._said('logo_storage_unavailable')
    with mock.patch.object(app._v28.engine, 'workspace', SimpleNamespace(storage=object())), \
            mock.patch.object(app, '_v28_pool', None):
        with pytest.raises(app.HTTPException) as caught:
            app._logo_parts('prj_1', account, paid=True)
    assert caught.value.status_code == 503 and caught.value.detail['error'] == 'durable_backend_required'
    assert caught.value.detail['messages'] == app._said('durable_backend_required')


def test_an_unconfigured_photo_key_is_a_503_in_hebrew():
    with Photos() as h, mock.patch.object(app, '_photo_client', return_value=U.UnsplashClient({}, transport=h.fake)):
        exc = h.refused('fresh bread')
    assert exc.status_code == 503 and exc.detail['error'] == 'not_configured'
    assert exc.detail['messages'] == app._said('not_configured')


def test_every_named_503_has_three_languages_and_an_unknown_code_raises():
    for code in app._UNAVAILABLE_SAID:
        said = app._said(code)
        assert set(said) == {'he', 'en', 'ar'} and all(said.values())
        assert any('\u0590' <= ch <= '\u05ff' for ch in said['he'])
        assert any('\u0600' <= ch <= '\u06ff' for ch in said['ar'])
    with pytest.raises(KeyError):
        app._said('no_such_code')


def test_the_screen_shows_the_503_sentence_in_its_language():
    src = open(os.path.join(os.path.dirname(app.__file__), 'assets', 'app.js'), encoding='utf-8').read()
    assert "const unavailable = err.status === 503 && err.detail && err.detail.messages;" in src
    assert "if (unavailable && typeof unavailable[S.lang] === 'string') return unavailable[S.lang];" in src


def test_the_live_build_switch_still_guards_the_build_builder():
    with mock.patch.dict(os.environ, PROD):
        os.environ.pop('OMNI_ENABLE_LIVE_BUILD', None)
        with pytest.raises(RuntimeError, match='OMNI_ENABLE_LIVE_BUILD=1 is required'):
            app._model_gateway_and_executor()


def test_no_customer_route_on_the_api_asks_the_live_build_builder_except_the_refused_legacy_builds():
    """Only the legacy synchronous builds (refused first by _reject_legacy_sync_build) may reach the live-build builder."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(app))
    callers = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            names = {n.func.id for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            if names & {'_model_gateway_and_executor', '_live_components'}:
                callers.add(node.name)
    assert callers == {'_live_components', '_live_engine', '_modification_components', 'live_build', 'v26_live_build',
                       'v27_live_build', 'v28_live_build'}, callers
    for name in ('live_build', 'v26_live_build', 'v27_live_build', 'v28_live_build'):
        body = inspect.getsource(getattr(app, name))
        assert body.index('_reject_legacy_sync_build()') < body.index('_live_components()'), name


# ---- follow-up of #837 (the coordinator's review, 2026-12-20): the gaps its mutations survived ----------------------------

FLOORED = {**REAL_CATALOG, 'OMNI_MODEL_CATALOG_JSON': json.dumps([{**json.loads(CATALOG)[0], 'min_output_tokens': 64}])}


@pytest.mark.parametrize('env,bound', [(REAL_CATALOG, 30), (FLOORED, 64)])
def test_the_photo_translation_bound_is_30_raised_to_the_models_catalog_floor(env, bound):
    """On a priced catalog route the request asks for 30 output tokens, raised to the model's own catalog floor
    (`min_output_tokens`) when it has one, never the model's maximum (16384 here). The catalog is parsed by the real loader."""
    with Photos(env=env, real_catalog=True) as h:
        h.search()
    assert [b['max_tokens'] for b in h.model.bodies] == [bound]


@pytest.mark.parametrize('env,bound', [(REAL_CATALOG, 30), (FLOORED, 64)])
def test_the_logo_translation_bound_is_30_raised_to_the_models_catalog_floor(env, bound):
    with Harness(env=env, real_catalog=True) as h:
        h.offer()
    assert [b['max_tokens'] for b in h.model.bodies] == [bound]


@contextlib.contextmanager
def without(package):
    """`package` cannot be imported, as on a server whose bundle lacks it: it and omni_prod.brand_logo leave sys.modules (so
    brand_logo is imported again and asks for it), `package` maps to None, and everything comes back afterwards."""
    import omni_prod
    hidden = {k: v for k, v in sys.modules.items()
              if k == package or k.startswith(package + '.') or k == 'omni_prod.brand_logo' or k.startswith('omni_prod.brand_logo.')}
    attribute = omni_prod.__dict__.get('brand_logo')
    for k in hidden:
        del sys.modules[k]
    omni_prod.__dict__.pop('brand_logo', None)
    sys.modules[package] = None
    try:
        yield
    finally:
        for k in [k for k in sys.modules if k == package or k.startswith(package + '.') or k.startswith('omni_prod.brand_logo')]:
            del sys.modules[k]
        sys.modules.update(hidden)
        if attribute is not None:
            omni_prod.brand_logo = attribute


@pytest.mark.parametrize('package', ['PIL', 'fontTools'])
def test_a_logo_offer_without_a_brand_logo_library_is_the_named_503(package):
    with Harness() as h, without(package):
        exc = h.refused()
    assert exc.status_code == 503 and exc.detail['error'] == 'logo_dependency_missing'
    assert package in exc.detail['message'] and exc.detail['messages'] == app._said('logo_dependency_missing')
    assert h.google.urls == [] and h.ledger.events == []                             # nothing was asked or paid


def test_the_logo_card_without_pil_is_the_named_503_not_a_bare_500():
    with Harness() as h:
        h.offer()                                                                     # three options are stored
        with without('PIL'), pytest.raises(app.HTTPException) as caught:
            app.v28_logo_get('prj_1', h.req)
        shown = app.v28_logo_get('prj_1', h.req)                                      # the library is back: the grid shows
    assert caught.value.status_code == 503 and caught.value.detail['error'] == 'logo_dependency_missing'
    assert 'PIL' in caught.value.detail['message'] and shown['state'] == 'offered'


@pytest.mark.parametrize('name', ['OMNI_EXTERNAL_BUDGET_USD', 'OMNI_EXTERNAL_MAX_ESTIMATED_COST_USD_PER_CALL'])
def test_a_malformed_amount_is_the_named_translation_503_not_a_bare_500(name):
    """decimal.InvalidOperation is an ArithmeticError, not a ValueError: it escaped both translations as a bare 500."""
    with Photos(env={name: 'abc'}) as h:
        exc = h.refused()
    assert exc.status_code == 503 and exc.detail['error'] == 'translation_not_configured' and h.fake.calls == []
    with Harness(env={name: 'abc'}) as h:
        exc = h.refused()
    assert exc.status_code == 503 and exc.detail['error'] == 'translation_not_configured' and h.google.urls == []


@pytest.mark.parametrize('lang', ['he', 'en', 'ar'])
def test_the_screen_says_the_routes_503_in_its_own_language(lang):
    """app.js as shipped (its tables and `explain`, run by node) on the detail the real route answered."""
    with Photos(env={'OMNI_EXTERNAL_MODELS_JSON': 'not json'}) as h:
        detail = h.refused().detail
    shown = run_js(f'explain(new ApiError(503, {json.dumps(detail, ensure_ascii=False)}))', lang)
    assert shown == detail['messages'][lang] and shown != detail['message']
    bare = run_js('explain(new ApiError(503, {"error": "other", "message": "x"}))', lang)
    assert bare == 'x'                                                                # a 503 without sentences is unchanged
