"""Server history guard: real workspace CAS, local authorization/SQL doubles."""
from contextlib import nullcontext

import pytest
from fastapi import HTTPException

from omni_prod.visual_edit_history import restore_checked
from omni_prod.workspace import MemoryProjectWorkspace


def owner(project):
    if project != 'public':
        raise HTTPException(403, 'forbidden')
    return object(), 'owner-project'


def setup_versions():
    ws = MemoryProjectWorkspace()
    a = ws.commit(project_id='owner-project', repository={'index.html': 'old'}, message='a')
    b = ws.commit(project_id='owner-project', repository={'index.html': 'new'}, message='b')
    return ws, a, b


def restore(ws, a, b, **kwargs):
    args = dict(project_id='public', target_version_id=a.id, expected_current_version_id=b.id,
                message='restore', resolve_owner=owner, workspace=ws)
    return restore_checked(**(args | kwargs))


def test_missing_observed_version_fails_without_write():
    ws, a, b = setup_versions()
    with pytest.raises(HTTPException) as exc:
        restore(ws, a, b, expected_current_version_id=None)
    assert exc.value.status_code == 428
    assert ws.history('owner-project') == (a, b)


def test_stale_restore_does_not_overwrite_newer_version():
    ws, a, b = setup_versions()
    c = ws.commit(project_id='owner-project', repository={'index.html': 'latest'}, message='c')
    with pytest.raises(HTTPException) as exc:
        restore(ws, a, b)
    assert exc.value.status_code == 409
    assert exc.value.detail['current_version_id'] == c.id
    assert ws.history('owner-project') == (a, b, c)


def test_ownership_checked_before_any_version_read():
    ws, a, b = setup_versions()
    class NoRead:
        def get(self, **kwargs):
            raise AssertionError('unauthorized read')
    with pytest.raises(HTTPException) as exc:
        restore(ws, a, b, project_id='other', workspace=NoRead())
    assert exc.value.status_code == 403
    assert ws.history('owner-project') == (a, b)


def test_other_project_target_is_not_restorable():
    ws, a, b = setup_versions()
    foreign = ws.commit(project_id='foreign', repository={'secret': 'other'}, message='foreign')
    with pytest.raises(HTTPException) as exc:
        restore(ws, foreign, b)
    assert exc.value.status_code == 404
    assert ws.history('owner-project') == (a, b)


def test_restore_appends_exact_files_and_keeps_history():
    ws, a, b = setup_versions()
    version, spec = restore(ws, a, b)
    assert version.parent_id == b.id and version.repository() == a.repository()
    assert version.checksum == a.checksum and not spec
    assert ws.history('owner-project') == (a, b, version)


def test_race_at_commit_boundary_fails_atomically():
    ws, a, b = setup_versions()
    class Interloper:
        def get(self, **kwargs):
            return ws.get(**kwargs)
        def commit(self, **kwargs):
            ws.commit(project_id='owner-project', repository={'index.html': 'racer'}, message='racer')
            return ws.commit(**kwargs)
    with pytest.raises(HTTPException) as exc:
        restore(ws, a, b, workspace=Interloper())
    assert exc.value.status_code == 409
    assert ws.current('owner-project').repository() == {'index.html': 'racer'}
    assert len(ws.history('owner-project')) == 3


def test_spec_copy_uses_same_cursor_and_exact_project_and_target():
    ws, a, b = setup_versions()
    class Cursor:
        rowcount = 1
        calls = []
        def execute(self, sql, params):
            self.calls.append((sql, params))
    cur = Cursor()
    class Pool:
        def connection(self):
            return nullcontext(self)
        def transaction(self):
            return nullcontext()
        def cursor(self):
            return nullcontext(cur)
    class Observed:
        def get(self, **kwargs):
            return ws.get(**kwargs)
        def commit(self, **kwargs):
            assert kwargs['cur'] is cur
            return ws.commit(**kwargs)
    version, spec = restore(ws, a, b, workspace=Observed(), pool=Pool())
    assert spec and version.parent_id == b.id
    assert cur.calls[0][1] == (version.id, a.id, 'owner-project')
    assert 'WHERE version_id = %s AND project_id = %s' in cur.calls[0][0]


@pytest.mark.parametrize('action,target_field', [('restore', 'version_id'), ('rollback', 'target_version_id')])
def test_v28_history_route_enforces_owner_and_observed_version(monkeypatch, action, target_field):
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from omni_prod import investor_app as I

    ws, a, b = setup_versions()
    monkeypatch.setattr(I, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=ws)))
    monkeypatch.setattr(I, '_v28_pool', None)
    monkeypatch.setattr(I, '_owner', lambda project, request: owner(project))
    monkeypatch.setattr(I, '_require_durable_backend', lambda purpose: None)
    app = FastAPI()
    app.add_api_route('/api/v28/projects/{project_id}/' + action, getattr(I, 'v28_' + action), methods=['POST'])
    client = TestClient(app)
    path = '/api/v28/projects/public/' + action
    assert client.post(path, json={target_field: a.id}).status_code == 428
    assert client.post('/api/v28/projects/other/' + action,
                       json={target_field: a.id, 'expected_current_version_id': b.id}).status_code == 403
    assert client.post(path, json={target_field: a.id, 'expected_current_version_id': a.id}).status_code == 409
    assert ws.history('owner-project') == (a, b)
    response = client.post(path, json={target_field: a.id, 'expected_current_version_id': b.id})
    assert response.status_code == 200
    assert response.json()['version_id'] == ws.current('owner-project').id
    assert ws.current('owner-project').repository() == a.repository()
