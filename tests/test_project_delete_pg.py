"""Deleting projects (the owner, 2026-12-26), on the REAL served app over a REAL PostgreSQL.

A deletion is a soft delete (30 days), so: it leaves the list, it is refused while a build or a change is queued or running
(nothing stops a running job, so it would go on spending on a project the owner no longer sees), no new paid job is
admitted for a deleted project even when the request resolved it a moment before, only the owner can delete or undo, and
undo works inside the window only.

Real: investor_app's routes, the Postgres project repository and account service, the Postgres workspace (on the disk
artifact store of test_m4d2_live_postgres). The build and change rows are inserted as the admission writes them.
Skipped, reported, without PostgreSQL (M4D2_DATABASE_URL, migrated with python -m omni_prod.migrate)."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import uuid

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')


def _skip_reason() -> str | None:
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate'
    try:
        import psycopg
        psycopg.connect(DATABASE_URL, connect_timeout=3).close()
    except Exception as exc:
        return f'no live Postgres at M4D2_DATABASE_URL: {exc}'
    if 'omni_prod.investor_app' in sys.modules:
        return 'omni_prod.investor_app was already imported in this process: run this file alone'
    return None


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))

if _SKIP is None:
    os.environ['OMNI_CREATOR_PERSISTENCE'] = 'postgres'
    os.environ['OMNI_DATABASE_URL'] = DATABASE_URL
    os.environ['OMNI_REDIS_URL'] = 'redis://127.0.0.1:1/0'          # nothing can be enqueued
    os.environ.setdefault('OMNI_SECRET_KEY', 'project-delete-secret-' + 'x' * 32)
    from fastapi.testclient import TestClient

    from omni_prod import investor_app as IA
    from omni_prod.account_tenant import AccountService
    from omni_prod.workspace import PostgresProjectWorkspace
    from omni_prod.project_lifecycle import (PostgresProjectLifecycleRepository, ProjectBusyError,
                                             ProjectLifecycleError, ProjectLifecycleService, hold_live_project)
    from tests.test_m4d2_live_postgres import DiskArtifactStore

    IA._v28.engine.workspace = PostgresProjectWorkspace(IA._v28_pool, DiskArtifactStore(tempfile.mkdtemp(prefix='del_')))


class Owner:
    def __init__(self):
        self.client = TestClient(IA.app)
        made = uuid.uuid4().hex + 'aA1!'                          # a throwaway account's, made here
        r = self.client.post('/api/v28/auth/register', json={'email': f'del-{uuid.uuid4().hex[:12]}@example.test', 'password': made})
        assert r.status_code == 200, r.text
        self.token, self.id = r.json()['token'], r.json()['user']['id']
        self.client.cookies.clear()
        self.client.headers['Authorization'] = 'Bearer ' + self.token

    def project(self, title='shop') -> str:
        r = self.client.post('/api/v28/projects', json={'title': title})
        assert r.status_code == 200, r.text
        return r.json()['id']

    def listed(self) -> set[str]:
        return {p['id'] for p in self.client.get('/api/v28/projects').json()['projects']}

    def delete(self, pid: str):
        return self.client.delete(f'/api/v28/projects/{pid}')

    def undelete(self, pid: str):
        return self.client.post(f'/api/v28/projects/{pid}/undelete')

    def key(self, pid: str) -> str:
        return AccountService.internal_project_key(owner_id=self.id, project_id=pid)


def _build(key: str, status: str, hours_old: float = 0) -> None:
    with IA._v28_pool.connection() as conn:
        conn.execute("INSERT INTO build_jobs(id, project_id, version_id, status, created_at) "
                     "VALUES (%s, %s, 'pending', %s, now() - make_interval(secs => %s))",
                     (f'bld_{uuid.uuid4().hex}', key, status, hours_old * 3600))


def _change(owner: 'Owner', key: str, status: str) -> None:
    from omni_prod.product_spec import ProductSpec
    from omni_prod.spec_repository import PostgresSpecRepository
    version = IA._v28.engine.workspace.commit(project_id=key, repository={'index.html': '<h1>seed</h1>'},
                                              message='seed', expected_current_version_id=None)
    PostgresSpecRepository(IA._v28_pool).save(version_id=version.id, project_id=key, spec=ProductSpec.from_dict({
        'title': 'Todo', 'summary': 'Todo app', 'stack': ['python'],
        'requirements': [{'id': 'R1', 'text': 'show todos', 'kind': 'functional', 'mandatory': True}],
        'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'home shows todo list'}]}))
    if status:
        with IA._v28_pool.connection() as conn:
            conn.execute("INSERT INTO modification_requests(id, project_id, user_id, source_version_id, source_spec_version_id, "
                         "followup, status) VALUES (%s, %s, %s, %s, %s, 'change', %s)",
                         (f'mod_{uuid.uuid4().hex}', key, owner.id, version.id, version.id, status))
    return version.id


def _row(pid: str):
    with IA._v28_pool.connection() as conn:
        return conn.execute('SELECT deleted_at, retention_until FROM creator_projects WHERE id = %s', (pid,)).fetchone()


def test_a_deleted_project_leaves_the_list_and_is_kept_thirty_days():
    a = Owner()
    pid, other = a.project(), a.project('second')
    r = a.delete(pid)
    assert r.status_code == 202 and r.json()['state'] == 'DELETED', r.text
    assert a.listed() == {other}
    deleted_at, until = _row(pid)
    assert (until - deleted_at).days == 30
    assert a.delete(pid).status_code == 202                                   # a retry is a no-op


def test_another_account_cannot_delete_or_undo():
    a, b = Owner(), Owner()
    pid = a.project()
    r = b.delete(pid)
    assert r.status_code == 403, r.text
    assert _row(pid)[0] is None and pid in a.listed()
    assert a.delete(pid).status_code == 202
    r = b.undelete(pid)
    assert r.status_code == 403, r.text
    assert _row(pid)[0] is not None


@pytest.mark.parametrize('status,hours_old', [('running', 0), ('queued', 0), ('running', 48)])
def test_a_project_with_a_build_in_progress_is_not_deleted(status, hours_old):
    a = Owner()
    pid = a.project()
    _build(a.key(pid), status, hours_old)
    r = a.delete(pid)
    assert r.status_code == 409 and r.json()['detail']['error'] == 'project_busy', r.text
    assert _row(pid)[0] is None and pid in a.listed()


@pytest.mark.parametrize('status', ['QUEUED', 'RUNNING'])
def test_a_project_with_a_change_in_progress_is_not_deleted(status):
    a = Owner()
    pid = a.project()
    _change(a, a.key(pid), status)
    r = a.delete(pid)
    assert r.status_code == 409 and r.json()['detail']['error'] == 'project_busy', r.text
    assert _row(pid)[0] is None


@pytest.mark.parametrize('status,hours_old', [('ready', 0), ('failed', 0), ('cancelled', 0), ('queued', 7)])
def test_a_finished_or_abandoned_build_does_not_keep_the_project(status, hours_old):
    a = Owner()
    pid = a.project()
    _build(a.key(pid), status, hours_old)
    assert a.delete(pid).status_code == 202
    assert _row(pid)[0] is not None


def test_a_deletion_waits_for_a_build_being_admitted_and_then_refuses():
    """The race: an admission holds the project while it writes its job. The deletion must not slip between."""
    a = Owner()
    pid = a.project()
    service = ProjectLifecycleService(PostgresProjectLifecycleRepository(IA._v28_pool))
    outcome: list = []

    def delete():
        try:
            outcome.append(service.delete_project(owner_id=a.id, project_id=pid).state)
        except ProjectBusyError as exc:
            outcome.append(exc)

    with IA._v28_pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                hold_live_project(cur, owner_id=a.id, project_id=pid)
                worker = threading.Thread(target=delete)
                worker.start()
                time.sleep(1.0)
                assert outcome == [], f'the deletion did not wait for the admission: {outcome}'
                cur.execute("INSERT INTO build_jobs(id, project_id, version_id, status) VALUES (%s, %s, 'pending', 'queued')",
                            (f'bld_{uuid.uuid4().hex}', a.key(pid)))
    worker.join(30)
    assert len(outcome) == 1 and isinstance(outcome[0], ProjectBusyError), outcome
    assert _row(pid)[0] is None


def test_an_admission_after_the_deletion_is_refused():
    a = Owner()
    pid = a.project()
    assert a.delete(pid).status_code == 202
    with IA._v28_pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                with pytest.raises(ProjectLifecycleError):
                    hold_live_project(cur, owner_id=a.id, project_id=pid)


def _deleted_between_the_check_and_the_admission(monkeypatch, owner: Owner):
    """The request has resolved its project; the deletion commits before its transaction. Both are the real code."""
    real = IA._v28.resolve_project_key

    def resolve(*, token, project_id):
        found = real(token=token, project_id=project_id)
        IA._v28.accounts.project_lifecycle.delete_project(owner_id=owner.id, project_id=project_id)
        return found

    monkeypatch.setattr(IA._v28, 'resolve_project_key', resolve)


def _jobs(table: str, key: str) -> int:
    with IA._v28_pool.connection() as conn:
        return conn.execute(f'SELECT count(*) FROM {table} WHERE project_id = %s', (key,)).fetchone()[0]


def test_the_build_route_admits_nothing_for_a_project_deleted_meanwhile(monkeypatch):
    a = Owner()
    pid = a.project()
    _deleted_between_the_check_and_the_admission(monkeypatch, a)
    r = a.client.post(f'/api/v28/projects/{pid}/builds', json={'prompt': 'Build a landing page for a bakery'})
    assert r.status_code == 410 and r.json()['detail']['error'] == 'project_gone', r.text
    assert _jobs('build_jobs', a.key(pid)) == 0


def test_the_change_route_admits_nothing_for_a_project_deleted_meanwhile(monkeypatch):
    a = Owner()
    pid = a.project()
    version_id = _change(a, a.key(pid), '')                                   # a version to change, no change yet
    _deleted_between_the_check_and_the_admission(monkeypatch, a)
    r = a.client.post(f'/api/v28/projects/{pid}/versions/{version_id}/modifications', json={'followup': 'make the title blue'})
    assert r.status_code == 410 and r.json()['detail']['error'] == 'project_gone', r.text
    assert _jobs('modification_requests', a.key(pid)) == 0


def test_undo_brings_the_project_back_inside_the_window_only():
    a = Owner()
    pid = a.project()
    assert a.delete(pid).status_code == 202
    r = a.undelete(pid)
    assert r.status_code == 200 and r.json()['state'] == 'ACTIVE', r.text
    assert pid in a.listed() and _row(pid) == (None, None)
    assert a.undelete(pid).status_code == 200                                 # already back: the same answer
    assert a.delete(pid).status_code == 202
    with IA._v28_pool.connection() as conn:
        conn.execute("UPDATE creator_projects SET retention_until = now() - interval '1 second' WHERE id = %s", (pid,))
    r = a.undelete(pid)
    assert r.status_code == 410 and r.json()['detail']['error'] == 'restore_expired', r.text
    assert pid not in a.listed()
