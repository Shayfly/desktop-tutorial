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


@pytest.mark.parametrize('status,hours_old', [('ready', 0), ('failed', 0), ('cancelled', 0)])
def test_a_finished_or_abandoned_build_does_not_keep_the_project(status, hours_old):
    a = Owner()
    pid = a.project()
    _build(a.key(pid), status, hours_old)
    assert a.delete(pid).status_code == 202
    assert _row(pid)[0] is not None


def _admitted(a: 'Owner', kind: str) -> tuple[str, str, str]:
    """A job admitted by the real route (its credits RESERVED, nothing enqueued: Redis is unreachable)."""
    pid = a.project()
    with IA._v28_pool.connection() as conn:                        # a change needs a paid plan
        conn.execute("UPDATE creator_subscriptions SET plan_code = 'pro' WHERE user_id = %s", (a.id,))
    if kind == 'build':                                            # the admission's own writes, without its approval steps
        from omni_prod.job_repository import PostgresBuildRepository
        jobs, job_id = PostgresBuildRepository(IA._v28_pool), f'bld_{uuid.uuid4().hex}'
        with IA._v28_pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    hold_live_project(cur, owner_id=a.id, project_id=pid)
                    assert IA._v28.subscriptions.reserve(cur, build_id=job_id, user_id=a.id, project_id=a.key(pid),
                                                         cost_class='standard', credits=40).allowed
                    jobs.create_request(cur, build_id=job_id, user_id=a.id, internal_project_id=a.key(pid),
                                        prompt='Build a landing page for a bakery', public_project_id=pid,
                                        target_markets=('IL',), branding_visible=None, white_label_name=None,
                                        rights_evidence=[])
                    jobs.create_with_cursor(cur, build_id=job_id, project_id=a.key(pid), version_id='pending', evidence_json={})
        return pid, job_id, 'build_jobs'
    version_id = _change(a, a.key(pid), '')
    r = a.client.post(f'/api/v28/projects/{pid}/versions/{version_id}/modifications', json={'followup': 'make the title blue'})
    assert r.status_code in (200, 202), r.text
    return pid, r.json()['modification_id'], 'modification_requests'


def _money(a: 'Owner', job_id: str) -> tuple:
    with IA._v28_pool.connection() as conn:
        reservation = conn.execute('SELECT status, credits_reserved FROM credit_reservations WHERE build_id = %s',
                                   (job_id,)).fetchone()
        used = conn.execute('SELECT credits_used FROM creator_subscriptions WHERE user_id = %s', (a.id,)).fetchone()[0]
    return reservation[0], reservation[1], used


def _status(table: str, job_id: str) -> str:
    with IA._v28_pool.connection() as conn:
        return conn.execute(f'SELECT status FROM {table} WHERE id = %s', (job_id,)).fetchone()[0].upper()


@pytest.mark.parametrize('kind', ['build', 'change'])
def test_a_job_queued_too_long_is_cancelled_by_the_deletion_and_its_credits_return(kind):
    a = Owner()
    pid, job_id, table = _admitted(a, kind)
    state, credits, used = _money(a, job_id)
    assert state == 'RESERVED' and credits > 0 and used == credits
    with IA._v28_pool.connection() as conn:
        conn.execute(f"UPDATE {table} SET created_at = now() - interval '7 hours' WHERE id = %s", (job_id,))
    r = a.delete(pid)
    assert r.status_code == 202, r.text
    assert _status(table, job_id) == 'CANCELLED'
    assert _money(a, job_id) == ('RELEASED', credits, 0)


def test_a_deletion_waits_for_a_claim_of_an_old_queued_build_and_then_refuses():
    """The worker is claiming it at that very moment: the deletion must see it running, not cancel what has started."""
    a = Owner()
    pid, job_id, table = _admitted(a, 'build')
    with IA._v28_pool.connection() as conn:
        conn.execute("UPDATE build_jobs SET created_at = now() - interval '7 hours' WHERE id = %s", (job_id,))
    outcome: list = []

    def delete():
        outcome.append(a.delete(pid).status_code)

    with IA._v28_pool.connection() as conn:
        with conn.transaction():
            conn.execute("UPDATE build_jobs SET status = 'running' WHERE id = %s AND status = 'queued'", (job_id,))
            worker = threading.Thread(target=delete)
            worker.start()
            time.sleep(1.0)
    worker.join(30)
    assert outcome == [409], outcome
    assert _row(pid)[0] is None and _money(a, job_id)[0] == 'RESERVED'


def _run_worker(kind: str, job_id: str):
    from omni_prod import worker_tasks as W

    def never(*_a, **_k):
        raise AssertionError('the worker ran a job of a deleted project')

    if kind == 'build':
        from omni_prod.job_repository import PostgresBuildRepository
        return W._run_live_build_job(job_id, jobs=PostgresBuildRepository(IA._v28_pool), platform=IA._v28,
                                     workspace=IA._v28.engine.workspace, components_factory=never, quality_fn=never,
                                     security_fn=never)
    from omni_prod.modification_repository import PostgresModificationRepository
    return W._run_modification_job(job_id, jobs=PostgresModificationRepository(IA._v28_pool), spec_repo=None,
                                   workspace=IA._v28.engine.workspace, subscriptions=IA._v28.subscriptions,
                                   components_factory=never, quality_fn=never, security_fn=never, rights_engine=None,
                                   preflight=never)


@pytest.mark.parametrize('kind', ['build', 'change'])
def test_the_worker_does_not_claim_a_job_of_a_deleted_project(kind):
    """A project deleted while its job stayed queued (as the deletion before 2026-12-26 left it)."""
    a = Owner()
    pid, job_id, table = _admitted(a, kind)
    credits = _money(a, job_id)[1]
    with IA._v28_pool.connection() as conn:
        conn.execute("UPDATE creator_projects SET deleted_at = now(), retention_until = now() + interval '30 days' "
                     "WHERE id = %s", (pid,))
    assert _run_worker(kind, job_id) is None
    assert _status(table, job_id) == 'CANCELLED'
    assert _money(a, job_id) == ('RELEASED', credits, 0)


@pytest.mark.parametrize('kind', ['build', 'change'])
@pytest.mark.parametrize('undone,claimed', [(True, True), (True, False), (False, True)],
                         ids=['undo-and-claim', 'undo', 'claim'])
def test_the_workers_check_sees_what_committed_while_it_looked(kind, undone, claimed):
    """The worker reads "queued, deleted"; before it cancels, an undo and/or another delivery's claim commits. Held here
    as open transactions: the check's first reads see the old rows, and it must look again under the locks."""
    a = Owner()
    pid, job_id, table = _admitted(a, kind)
    with IA._v28_pool.connection() as conn:
        conn.execute("UPDATE creator_projects SET deleted_at = now(), retention_until = now() + interval '30 days' "
                     "WHERE id = %s", (pid,))
    from omni_prod.project_lifecycle import cancel_if_project_deleted
    outcome: list = []
    worker = threading.Thread(target=lambda: outcome.append(cancel_if_project_deleted(IA._v28_pool, kind, job_id)))
    with IA._v28_pool.connection() as conn:
        with conn.transaction():
            if undone:
                conn.execute("UPDATE creator_projects SET deleted_at = NULL, retention_until = NULL WHERE id = %s", (pid,))
            if claimed:
                running = 'running' if kind == 'build' else 'RUNNING'
                conn.execute(f"UPDATE {table} SET status = %s WHERE id = %s", (running, job_id))
            worker.start()
            time.sleep(1.0)
    worker.join(30)
    assert outcome == [None], outcome
    assert _status(table, job_id) == ('RUNNING' if claimed else 'QUEUED')
    assert _money(a, job_id)[0] == 'RESERVED'
    with IA._v28_pool.connection() as conn:
        assert conn.execute(f'SELECT cancel_requested_at FROM {table} WHERE id = %s', (job_id,)).fetchone()[0] is None, \
            'a stop was requested'


def test_a_preview_launch_on_a_deleted_project_says_it_is_gone(monkeypatch):
    monkeypatch.setenv('PREVIEW_DOMAIN_TEMPLATE', 'https://{preview_id}.preview.example.test')
    a = Owner()
    pid = a.project()
    assert a.delete(pid).status_code == 202
    r = a.client.post(f'/api/v28/projects/{pid}/versions/ver_x/previews')
    assert r.status_code == 410 and r.json()['detail']['error'] == 'project_gone', (r.status_code, r.text)


def test_a_deleted_project_has_no_public_preview_left(monkeypatch):
    from omni_prod.preview_access import PreviewAccess
    from omni_prod.preview_repository import PostgresPreviewRepository
    a = Owner()
    pid = a.project()
    preview_id = 'pv_' + uuid.uuid4().hex
    previews = PostgresPreviewRepository(IA._v28_pool)
    previews.create(preview_id, a.key(pid), 'ver_x', 3600)
    assert previews.mark_running(preview_id, url='http://preview.test/')
    access = PreviewAccess(IA._v28_pool)
    access.set_mode(preview_id, 'PUBLIC')
    token, _ = access.issue(preview_id, kind='owner', issued_to=a.id)
    assert PreviewAccess(IA._v28_pool).allows(preview_id, None)
    enqueued = []
    monkeypatch.setattr(IA, 'enqueue_build', lambda url, task, arg, **k: enqueued.append((task, arg)))
    assert a.delete(pid).status_code == 202
    assert not PreviewAccess(IA._v28_pool).allows(preview_id, None), 'the public link still opens'
    assert not PreviewAccess(IA._v28_pool).allows(preview_id, token)
    assert previews.get(preview_id, a.key(pid))['status'] == 'STOPPED'
    assert enqueued == [('omni_prod.worker_tasks.stop_preview_task', preview_id)]
    assert a.undelete(pid).status_code == 200                       # undo brings the project back, not the preview
    assert previews.get(preview_id, a.key(pid))['status'] == 'STOPPED'
    assert not PreviewAccess(IA._v28_pool).allows(preview_id, None)


def test_a_second_tab_on_a_deleted_project_is_told_so_and_never_gets_a_server_error():
    a = Owner()
    pid = a.project()
    assert a.delete(pid).status_code == 202
    tab = TestClient(IA.app, raise_server_exceptions=False)
    tab.headers['Authorization'] = 'Bearer ' + a.token
    answers = {}
    for route in IA.app.routes:
        path = getattr(route, 'path', '')
        if '{project_id}' not in path or not path.startswith('/api/'):
            continue
        if path.endswith('/undelete'):
            continue
        url = path.replace('{project_id}', pid)
        url = __import__('re').sub(r'\{[^}]+\}', 'x', url)
        for method in sorted(route.methods - {'HEAD', 'OPTIONS'}):
            if method == 'DELETE' and path == '/api/v28/projects/{project_id}':
                continue
            answers[f'{method} {path}'] = tab.request(method, url, json={} if method != 'GET' else None)
    broken = {k: v.status_code for k, v in answers.items() if v.status_code == 500}
    assert broken == {}, broken
    for name in ('builds/latest', 'conversation', 'history', 'export'):
        r = answers[f'GET /api/v28/projects/{{project_id}}/{name}']
        assert r.status_code == 410 and r.json()['detail']['error'] == 'project_gone', (name, r.status_code, r.text)
        assert r.json()['detail']['message'] == 'הפרויקט הזה נמחק.'
    r = tab.get(f'/api/v28/projects/{pid}/history?lang=en')
    assert r.json()['detail']['message'] == 'This project was deleted.', r.text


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
