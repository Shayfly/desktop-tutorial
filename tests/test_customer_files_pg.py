"""The customer's PDF after the site exists, over the REAL served app and REAL PostgreSQL: the file routes, the
modification route, the real worker function, accept and going back. No model may be asked and nothing is charged.

Run alone (investor_app reads its configuration once, at import):  python -m pytest -q tests/test_customer_files_pg.py
Needs M4D2_DATABASE_URL pointing at a database migrated with `python -m omni_prod.migrate`. Skipped, reported, without one.
Doubled: the object store's S3 client, the sandbox verdict, the two gates and the rights engine."""
from __future__ import annotations

import os
import sys
import uuid
from unittest import mock

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')


def _skip_reason() -> str | None:
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate'
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            if conn.execute("SELECT to_regclass('public.build_jobs')").fetchone()[0] is None:
                return 'the database is not migrated: run python -m omni_prod.migrate'
    except Exception as exc:  # pragma: no cover - environment probe
        return f'no live Postgres at M4D2_DATABASE_URL: {exc}'
    if 'omni_prod.investor_app' in sys.modules:
        return 'omni_prod.investor_app was imported by another test in this process: run this file alone'
    return None


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))
ORIGIN = 'https://testserver'

if _SKIP is None:
    for name in ('OMNI_ENV', 'OMNI_GENERATED_APP_TOKEN_SECRET', 'OMNI_INTAKE_MODEL', 'OMNI_INTAKE_VIA_WORKER', 'OMNI_S3_ENDPOINT',
                 'OMNI_S3_BUCKET', 'OMNI_MEDIA_READER', 'OMNI_SESSION_COOKIE_SECURE', 'OMNI_CUSTOMER_FILES',
                 *[n for n in os.environ if n.endswith(('_API_KEY', '_API_TOKEN'))]):
        os.environ.pop(name, None)
    os.environ.update({
        'VERCEL_ENV': 'production', 'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': DATABASE_URL,
        'OMNI_SECRET_KEY': 'cust-files-routes-' + 'k' * 40, 'OMNI_ALLOWED_ORIGINS': ORIGIN,
        'OMNI_BILLING_ADMIN_KEY': 'cust-files-billing-admin-key', 'OMNI_REDIS_URL': 'redis://127.0.0.1:1/0',
        'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.preview.148ai.test'})
    from fastapi.testclient import TestClient

    import app as served
    from omni_prod import investor_app as IA
    from omni_prod import pricing
    from omni_prod.customer_files import change as CF
    from omni_prod.product_spec import ProductSpec
    from omni_prod.spec_repository import PostgresSpecRepository
    from omni_prod.workspace import PostgresProjectWorkspace
    from tests.customer_files_support import bucket, pdf
    from tests.site_publish_fixture import content_repository

    IA._v28.engine.workspace = PostgresProjectWorkspace(IA._v28_pool, bucket())
    SPEC = ProductSpec.from_dict({
        'title': 'Trattoria', 'summary': 'A menu page', 'stack': ['python'],
        'requirements': [{'id': 'R1', 'text': 'show the menu', 'kind': 'functional', 'mandatory': True}],
        'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'the home page shows the menu'}]})


class Customer:
    def __init__(self):
        self.browser = TestClient(served.app, base_url=ORIGIN, headers={'Origin': ORIGIN, 'Sec-Fetch-Site': 'same-origin'})
        reg = self.browser.post('/api/v28/auth/register', json={
            'email': f'cf-{uuid.uuid4().hex[:10]}@files.example', 'password': 'Cust-files-routes-123!'})
        assert reg.status_code == 200, reg.text[:300]
        self.token, self.account_id = reg.json()['token'], reg.json()['user']['id']
        sub = TestClient(served.app).post(
            '/api/v28/admin/subscription', json={'user_id': self.account_id, 'plan': 'business'},
            headers={'Authorization': 'Bearer ' + self.token, 'X-148AI-Billing-Admin-Key': 'cust-files-billing-admin-key'})
        assert sub.status_code == 200, sub.text[:300]
        self.project = self.browser.post('/api/v28/projects', json={'title': 'Trattoria'}).json()['id']
        _, self.key = IA._v28.resolve_project_key(token=self.token, project_id=self.project)
        self.files = content_repository()
        self.version = IA._v28.engine.workspace.commit(project_id=self.key, repository=dict(self.files), message='v1').id
        PostgresSpecRepository(IA._v28_pool).save(version_id=self.version, project_id=self.key, spec=SPEC)

    def url(self, rest=''):
        return f'/api/v28/projects/{self.project}/files{rest}'

    def upload(self, data, name='menu.pdf'):
        made = self.browser.post(self.url(), json={'name': name, 'size': len(data)})
        assert made.status_code == 200, made.text[:300]
        fid = made.json()['id']
        assert self.browser.put(self.url(f'/{fid}/parts/0'), content=data,
                                headers={'Content-Type': 'application/octet-stream'}).status_code == 200
        done = self.browser.post(self.url(f'/{fid}/complete'))
        assert done.status_code == 200, done.text[:300]
        return fid

    def use(self, fid, **use):
        r = self.browser.put(self.url(f'/{fid}/use'), json=use)
        assert r.status_code == 200, r.text[:300]

    def change(self, followup, version=None, **extra):
        return self.browser.post(f'/api/v28/projects/{self.project}/versions/{version or self.version}/modifications?lang=he',
                                 json={'followup': followup, **extra})

    def outdated(self, version):
        return self.browser.get(self.url(f'?version_id={version}')).json()['site_outdated']

    def repository(self, version):
        return IA._v28.engine.workspace.get(project_id=self.key, version_id=version).repository()


class _Gate:
    passed, score, minimum_score, blockers = True, 99, 80, ()

    def to_dict(self):
        return {'passed': True}


class _NoModel:
    def __getattr__(self, name):
        raise AssertionError(f'no model is asked to place a file: {name}')


class _Gateway:
    def bind_budget(self, usd):
        return {'budget_usd': str(usd)}

    def bind_call_limit(self, calls):
        return {'calls': calls}


class _Executor:
    seen: list = []

    def execute(self, *, repository, spec):
        from omni_prod.autonomous_core import ExecutionReport
        self.seen.append(dict(repository))
        return ExecutionReport(True)


class _Rights:
    def assess(self, *_, **__):
        return mock.Mock(publish_allowed=True, status='CLEAR', to_dict=lambda: {})


def _job(modification_id):
    from omni_prod import worker_tasks as WT
    from omni_prod.modification_repository import PostgresModificationRepository
    return WT._run_modification_job(
        modification_id, jobs=PostgresModificationRepository(IA._v28_pool), spec_repo=PostgresSpecRepository(IA._v28_pool),
        workspace=IA._v28.engine.workspace, subscriptions=IA._v28.subscriptions,
        components_factory=lambda: (_NoModel(), _NoModel(), _NoModel(), _Executor(), _Gateway()),
        quality_fn=lambda **k: _Gate(), security_fn=lambda r: _Gate(), rights_engine=_Rights())


def _one(sql, *args):
    with IA._v28_pool.connection() as conn:
        return conn.execute(sql, args).fetchone()


@pytest.fixture
def owner():
    customer = Customer()
    with mock.patch.object(pricing, 'OWNER_ACCOUNT_ID', customer.account_id), \
            mock.patch.dict(os.environ, {'OMNI_CUSTOMER_FILES': 'owner'}):
        yield customer


def reserved(mid):
    """What the change reserved of the customer's plan (the owner is exempt from caps, so the balance says nothing)."""
    return _one('SELECT credits_reserved FROM credit_reservations WHERE build_id = %s', mid)[0]


def accept(customer, mid):
    r = customer.browser.post(f'/api/v28/projects/{customer.project}/modifications/{mid}/accept', json={})
    assert r.status_code == 200, r.text[:400]
    return IA._v28.engine.workspace.current(customer.key).id


def apply(customer, version, followup='עדכון הקבצים באתר', **extra):
    r = customer.change(followup, version, **extra)
    assert r.status_code == 202, r.text[:400]
    mid = r.json()['modification_id']
    assert _job(mid) == 'READY_FOR_REVIEW', _one('SELECT error_code, error_message FROM modification_requests WHERE id=%s', mid)
    return mid


def test_the_approved_file_goes_into_the_site_by_code_free_as_a_new_version_and_comes_out_again(owner):
    fid = owner.upload(pdf())
    owner.use(fid, link=True, text='Fettuccine $12')
    assert owner.outdated(owner.version) is True
    _Executor.seen.clear()
    mid = apply(owner, owner.version, customer_files=True)
    again = owner.change('עדכון', customer_files=True)
    assert again.status_code == 409 and again.json()['detail']['error'] == 'customer_files_pending', again.text[:300]
    assert not any('148ai-cf' in path for path in _Executor.seen[0])        # the checks judge the site without the file
    v2 = accept(owner, mid)
    new = owner.repository(v2)
    assert 'assets/148ai-cfdoc-1.pdf' in new and '<span>Fettuccine</span><bdi>$12</bdi>' in new['public/index.html']
    assert owner.repository(owner.version) == owner.files                   # the version to go back to
    assert reserved(mid) == 0 and owner.outdated(v2) is False
    nothing = owner.change('עדכון', v2, customer_files=True)
    assert nothing.status_code == 409 and nothing.json()['detail']['error'] == 'customer_files_nothing_to_change'
    assert owner.browser.delete(owner.url(f'/{fid}')).status_code == 200    # deleted: the same button takes it out
    v3 = accept(owner, apply(owner, v2, customer_files=True))
    assert owner.repository(v3) == owner.files
    back = owner.browser.post(f'/api/v28/projects/{owner.project}/rollback', json={'target_version_id': v2, 'message': 'back'})
    assert back.status_code == 200, back.text[:300]
    assert owner.repository(IA._v28.engine.workspace.current(owner.key).id) == new


def test_a_typed_request_about_the_file_is_placed_by_code_or_said_and_never_billed(owner):
    fid = owner.upload(pdf())
    said = owner.change('תוסיף את התפריט PDF לאתר')
    assert said.status_code == 409 and said.json()['detail']['error'] == 'customer_files_approve_first', said.text[:300]
    owner.use(fid, link=True)
    mid = apply(owner, owner.version, 'תוסיף את התפריט PDF לאתר')
    assert reserved(mid) == 0
    v2 = accept(owner, mid)
    assert 'assets/148ai-cfdoc-1.pdf' in owner.repository(v2)
    for words in ('תגדיל את הקובץ', 'תוריד את ה-PDF'):
        r = owner.change(words, v2)
        assert r.status_code == 409 and r.json()['detail']['error'] == 'customer_files_use_the_card', r.text[:300]
    typed = owner.change(f'x {CF.MARK}{{"project":"{owner.project}","plain":true}}', v2)
    assert typed.status_code == 422, typed.text[:300]


def test_the_button_is_refused_without_the_flag(owner, monkeypatch):
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'off')
    r = owner.change('עדכון', customer_files=True)
    assert r.status_code == 404 and r.json()['detail']['error'] == 'files_not_enabled', r.text[:300]
