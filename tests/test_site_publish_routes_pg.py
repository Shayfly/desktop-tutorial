"""Warehouse 131: the three site routes of the control plane, on the REAL app and REAL PostgreSQL (like
tests/test_direction_sketch_routes_pg.py). A customer registers, owns a project whose version passed its acceptance (a real
build_jobs row with the acceptance report), and presses publish. Real: the app, accounts, the workspace over PostgreSQL, the
approval check, the service, the store, serve(). Doubles: the object store (`Bucket`, the S3 boundary: SC.object_store is
replaced) and the network of the live check (`Outside` calls the real serve()). Run alone in its own process (it imports the
app with its own environment). Skipped, reported, when PostgreSQL is unavailable (M4D2_DATABASE_URL, 051 included)."""
from __future__ import annotations

import hashlib
import json
import os
import uuid

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')


def _skip_reason():
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate'
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            have = conn.execute("SELECT to_regclass('public.published_sites')").fetchone()[0]
    except Exception as exc:
        return f'no live Postgres at M4D2_DATABASE_URL: {exc}'
    return None if have else 'the database is not migrated (051_published_sites missing): run python -m omni_prod.migrate'


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))
ORIGIN = 'https://testserver'
BROWSER = {'Origin': ORIGIN, 'Sec-Fetch-Site': 'same-origin'}
DOMAIN = 'sites.example.net'
ADMIN = 'site-routes-billing-admin-key'

if _SKIP is None:
    for name in ('OMNI_ENV', 'OMNI_GENERATED_APP_TOKEN_SECRET', 'OMNI_INTAKE_MODEL', 'OMNI_INTAKE_VIA_WORKER',
                 'OMNI_S3_ENDPOINT', 'OMNI_S3_BUCKET', 'OMNI_S3_ACCESS_KEY', 'OMNI_S3_SECRET_KEY', 'OMNI_SITE_PUBLISH',
                 'OMNI_SITES_DOMAIN', 'OMNI_SESSION_COOKIE_SECURE',
                 *[n for n in os.environ if n.endswith(('_API_KEY', '_API_TOKEN'))]):
        os.environ.pop(name, None)
    os.environ.update({
        'VERCEL_ENV': 'production', 'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': DATABASE_URL,
        'OMNI_SECRET_KEY': 'site-routes-' + 'k' * 40, 'OMNI_ALLOWED_ORIGINS': ORIGIN, 'OMNI_BILLING_ADMIN_KEY': ADMIN,
        'OMNI_REDIS_URL': 'redis://127.0.0.1:1/0', 'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.preview.148ai.test'})
    from fastapi.testclient import TestClient
    from site_publish_fixture import Bucket, Outside, content_repository

    import app as served
    from omni_prod import investor_app as IA
    from omni_prod.memory_adapters import MemoryArtifactStore
    from omni_prod.site_publish import config as SC
    from omni_prod.site_publish import live, serve
    from omni_prod.site_publish.store import SiteStore
    from omni_prod.workspace import PostgresProjectWorkspace


    class ArtifactMemory(MemoryArtifactStore):          # the workspace reads with get_bytes(key, verify=False), as S3 does
        def get_bytes(self, key, **_):
            return super().get_bytes(key)

    IA._v28.engine.workspace = PostgresProjectWorkspace(IA._v28_pool, ArtifactMemory())


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Customer:
    def __init__(self, name: str):
        self.browser = TestClient(served.app, base_url=ORIGIN, raise_server_exceptions=False, headers=BROWSER)
        email = f'{name}-{uuid.uuid4().hex[:10]}@site.example'
        reg = self.browser.post('/api/v28/auth/register', json={'email': email, 'password': 'Site-routes-123!'})
        assert reg.status_code == 200, reg.text[:300]
        self.token, self.account_id = reg.json()['token'], reg.json()['user']['id']
        self.project = self.browser.post('/api/v28/projects', json={'title': f'Project {name}'}).json()['id']
        _account, self.key = IA._v28.resolve_project_key(token=self.token, project_id=self.project)

    def version(self, repo: dict, *, accepted: bool = True) -> str:
        v = IA._v28.engine.workspace.commit(project_id=self.key, repository=repo, message='site')
        report = {'status': 'PASS' if accepted else 'FAIL', 'release_eligible': accepted}
        with IA._v28_pool.connection() as conn:
            conn.execute("INSERT INTO build_jobs (id, project_id, version_id, result_version_id, status, evidence_json) "
                         "VALUES (%s, %s, %s, %s, 'SUCCEEDED', %s::jsonb)",
                         (f'bld_{uuid.uuid4().hex[:12]}', self.key, v.id, v.id, json.dumps({
                             'web_saas_acceptance_reports': {'prv_x': report}, 'web_saas_acceptance_latest_preview_id': 'prv_x'})))
        return v.id

    def post(self, path, **kw):
        return self.browser.post(f'/api/v28/projects/{self.project}/site{path}', **kw)

    def get(self, path=''):
        return self.browser.get(f'/api/v28/projects/{self.project}/site{path}')


@pytest.fixture(scope='module')
def world():
    yield {'A': Customer('alice'), 'B': Customer('bob')}
    IA._v28_pool.close()


@pytest.fixture()
def on(monkeypatch):
    bucket = Bucket()
    monkeypatch.setenv('OMNI_SITE_PUBLISH', '1')
    monkeypatch.setenv('OMNI_SITES_DOMAIN', DOMAIN)
    for n in SC.S3_VARS:
        monkeypatch.setenv(n, 'not-a-real-value')
    monkeypatch.setattr(SC, 'object_store', lambda environ=None: bucket)
    store = SiteStore(IA._v28_pool)
    monkeypatch.setattr(live, 'fetch_https', Outside(store, bucket, DOMAIN))
    return bucket, store


def test_unconfigured_every_site_route_refuses_loudly_and_names_what_is_missing(world):
    a = world['A']
    for call in (lambda: a.get(), lambda: a.post('/publish', json={'version_id': 'x', 'name': 'shop-abc'}),
                 lambda: a.post('/unpublish')):
        r = call()
        assert r.status_code == 503, r.text[:300]
        detail = r.json()['detail']
        assert detail['error'] == 'publishing_not_configured' and detail['missing'] == ['OMNI_SITE_PUBLISH']
        assert detail['message'] and detail['message_en'] and 'OMNI_' not in detail['message']


def test_a_flag_value_nobody_knows_is_a_loud_misconfiguration_not_a_silent_off(world, monkeypatch):
    monkeypatch.setenv('OMNI_SITE_PUBLISH', 'maybe')
    r = world['A'].get()
    assert r.status_code == 503 and r.json()['detail']['error'] == 'publishing_misconfigured'


def test_flag_on_without_the_domain_or_the_store_names_what_is_missing(world, monkeypatch):
    monkeypatch.setenv('OMNI_SITE_PUBLISH', '1')
    r = world['A'].get()
    assert r.status_code == 503 and r.json()['detail']['missing'] == ['OMNI_SITES_DOMAIN', *SC.S3_VARS]


def test_publish_then_the_address_serves_the_approved_bytes_and_unpublish_takes_it_down(world, on):
    bucket, store = on
    a = world['A']
    repo = content_repository()
    v1 = a.version(repo)
    name = f'shop-{uuid.uuid4().hex[:10]}'
    r = a.post('/publish', json={'version_id': v1, 'name': name}, headers={'Idempotency-Key': 'one'})
    assert r.status_code == 200, r.text[:400]
    body = r.json()
    assert body['ok'] is True and body['address'] == f'https://{name}.{DOMAIN}/' and body['message']
    shown = a.get().json()
    assert shown['state'] == 'published' and shown['address'] == body['address'] == body['site']['address']
    status, _, served_bytes = serve.serve(store, bucket, f'{name}.{DOMAIN}', '/', DOMAIN)
    assert status == 200 and sha(served_bytes) == sha(repo['public/index.html'].encode('utf-8'))
    down = a.post('/unpublish')
    assert down.status_code == 200 and down.json()['code'] == 'unpublished' and down.json()['address'] == body['address']
    assert serve.serve(store, bucket, f'{name}.{DOMAIN}', '/', DOMAIN)[0] == 404
    assert a.get().json()['state'] == 'unpublished'


def test_a_failed_publish_is_never_a_2xx_and_the_body_says_what_to_do(world, on, monkeypatch):
    bucket, store = on
    b = world['B']
    v1 = b.version(content_repository())
    name = f'bake-{uuid.uuid4().hex[:10]}'
    assert b.post('/publish', json={'version_id': v1, 'name': name}).status_code == 200
    v2 = b.version(content_repository(title_suffix=' two'))
    monkeypatch.setattr(live, 'fetch_https', Outside(store, bucket, DOMAIN, down=True))
    r = b.post('/publish', json={'version_id': v2})
    assert r.status_code == 502, r.text[:300]
    body = r.json()
    assert body['ok'] is False and body['code'] == 'failed_site_kept' and 'אפשר לנסות שוב' in body['message']
    assert b.get().json()['state'] == 'published'
    assert sha(serve.serve(store, bucket, f'{name}.{DOMAIN}', '/', DOMAIN)[2]) == sha(content_repository()['public/index.html'].encode())


def test_a_version_that_did_not_pass_acceptance_is_refused_with_a_sentence(world, on):
    a = world['A']
    v = a.version(content_repository(title_suffix=' failing'), accepted=False)
    r = a.post('/publish', json={'version_id': v, 'name': f'nope-{uuid.uuid4().hex[:8]}'})
    assert r.status_code == 409 and r.json()['code'] == 'not_approved' and 'לעבור את הבדיקות' in r.json()['message']


def test_a_version_of_another_project_is_not_publishable_and_another_account_gets_the_unknown_project_answer(world, on):
    a, b = world['A'], world['B']
    foreign = b.version(content_repository(title_suffix=' b-only'))
    r = a.post('/publish', json={'version_id': foreign, 'name': f'steal-{uuid.uuid4().hex[:8]}'})
    assert r.status_code == 404 and r.json()['code'] == 'not_approved'       # not a version of this project: as if it never existed
    for call in (lambda: b.browser.get(f'/api/v28/projects/{a.project}/site'),
                 lambda: b.browser.post(f'/api/v28/projects/{a.project}/site/unpublish'),
                 lambda: b.browser.post(f'/api/v28/projects/{a.project}/site/publish', json={'version_id': foreign, 'name': 'abc-def'})):
        assert call().status_code == 403
    assert TestClient(served.app, base_url=ORIGIN).get(f'/api/v28/projects/{a.project}/site').status_code in (401, 403)


# ---- review 2026-11-28, finding 1: a deleted customer's site goes down and cannot be left up --------------------------------
def _published(on, name_prefix):
    bucket, store = on
    c = Customer(name_prefix)
    name = f'{name_prefix}-{uuid.uuid4().hex[:10]}'
    r = c.post('/publish', json={'version_id': c.version(content_repository()), 'name': name})
    assert r.status_code == 200, r.text[:300]
    assert serve.serve(store, bucket, f'{name}.{DOMAIN}', '/', DOMAIN)[0] == 200
    return c, name, bucket, store


def test_deleting_the_project_takes_the_site_down_and_unpublish_after_it_is_a_clean_4xx(world, on):
    c, name, bucket, store = _published(on, 'del')
    deleted = c.browser.delete(f'/api/v28/projects/{c.project}')
    assert deleted.status_code == 202, deleted.text[:300]
    status, headers, _ = serve.serve(store, bucket, f'{name}.{DOMAIN}', '/', DOMAIN)
    assert status in (404, 410) and headers['Cache-Control'] == 'no-store'            # the address no longer answers 200
    for call in (lambda: c.post('/unpublish'), lambda: c.get(), lambda: c.post('/publish', json={'version_id': 'x', 'name': name})):
        r = call()
        assert 400 <= r.status_code < 500, (r.status_code, r.text[:200])               # never a 500
        detail = r.json()['detail']
        assert detail['error'] == 'project_gone' and detail['message'] and detail['message_en'] and detail['message_ar']
        assert 'its site is no longer live' in detail['message_en']            # the site's own words, not the general 410
    with IA._v28_pool.connection() as conn:                                            # and the site's own row says it is down
        state, live_id = conn.execute('SELECT state, live_release_id FROM published_sites WHERE name = %s', (name,)).fetchone()
    assert (state, live_id) == ('unpublished', None)


def test_deleting_the_account_takes_the_site_down_and_the_old_session_cannot_publish(world, on):
    c, name, bucket, store = _published(on, 'acct')
    r = c.browser.post('/api/v28/auth/account-deletion')
    assert r.status_code == 202, r.text[:300]
    status, headers, _ = serve.serve(store, bucket, f'{name}.{DOMAIN}', '/', DOMAIN)
    assert status in (404, 410) and headers['Cache-Control'] == 'no-store'
    with IA._v28_pool.connection() as conn:
        state, live_id = conn.execute('SELECT state, live_release_id FROM published_sites WHERE name = %s', (name,)).fetchone()
        gone_actor = conn.execute("SELECT actor FROM site_events WHERE kind = 'unpublished' AND site_id = "
                                  "(SELECT id FROM published_sites WHERE name = %s)", (name,)).fetchone()[0]
    assert (state, live_id, gone_actor) == ('unpublished', None, 'system:account_deleted')
    assert 400 <= c.post('/unpublish').status_code < 500                               # the session was revoked: a clean refusal


def test_an_archived_project_gets_a_clean_409_in_the_customers_words(world, on):
    c, name, bucket, store = _published(on, 'arch')
    assert c.browser.post(f'/api/v28/projects/{c.project}/archive').status_code in (200, 202)
    r = c.post('/unpublish')
    assert r.status_code == 409 and r.json()['detail']['error'] == 'project_archived' and r.json()['detail']['message_ar']
    assert serve.serve(store, bucket, f'{name}.{DOMAIN}', '/', DOMAIN)[0] == 200       # archiving is not deleting: the site stays up


def test_the_public_app_answers_410_for_a_deleted_customer_over_http(world, on):
    from omni_prod import sites_app
    c, name, bucket, store = _published(on, 'http')
    sites_app._state.clear()
    sites_app._state.update(store=store, objects=bucket, domain=DOMAIN)
    try:
        client = TestClient(sites_app.app)
        assert client.get('/', headers={'host': f'{name}.{DOMAIN}'}).status_code == 200
        with IA._v28_pool.connection() as conn:                                        # the second guard alone: no hook, plain SQL
            conn.execute('UPDATE creator_projects SET deleted_at = now() WHERE id = %s', (c.project,))
        r = client.get('/', headers={'host': f'{name}.{DOMAIN}'})
        assert r.status_code == 410 and r.headers['cache-control'] == 'no-store' and r.headers['x-frame-options'] == 'DENY'
    finally:
        sites_app._state.clear()


def test_on_a_server_without_durable_storage_every_site_route_refuses_and_writes_nothing(world, on, monkeypatch):
    """The site tables are the only record of what is live: a server that keeps its state in memory must refuse, not publish
    into a database it was not configured to use (_require_durable_backend('Publishing'))."""
    a = world['A']
    version = a.version(content_repository(title_suffix=' memory'))
    name = f'mem-{uuid.uuid4().hex[:10]}'
    monkeypatch.setenv('OMNI_CREATOR_PERSISTENCE', 'memory')
    for call in (lambda: a.get(), lambda: a.post('/publish', json={'version_id': version, 'name': name}),
                 lambda: a.post('/unpublish')):
        r = call()
        assert r.status_code == 503 and 'Publishing requires OMNI_CREATOR_PERSISTENCE=postgres' in r.text, r.text[:200]
    with IA._v28_pool.connection() as conn:
        assert conn.execute('SELECT count(*) FROM published_sites WHERE name = %s', (name,)).fetchone()[0] == 0
