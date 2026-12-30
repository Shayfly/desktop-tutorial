from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from omni_prod.visual_edit_undo import step_history
from omni_prod.workspace import MemoryProjectWorkspace

SECRET = 'test-only-secret-' * 3


def owner(project):
    if project not in ('p', 'q'):
        raise HTTPException(403, 'forbidden')
    return SimpleNamespace(id='user'), project


def setup_versions():
    ws = MemoryProjectWorkspace()
    versions = [ws.commit(project_id='p', repository={'index.html': str(i)}, message=str(i)) for i in range(3)]
    return ws, versions


def step(ws, action, head, cursor=None, **extra):
    args = dict(action=action, project_id='p', expected_current_version_id=head, cursor=cursor,
                secret=SECRET, resolve_owner=owner, workspace=ws)
    return step_history(**(args | extra))


def test_multi_step_undo_and_redo_restore_exact_versions():
    ws, (a, b, c) = setup_versions()
    u1 = step(ws, 'undo', c.id)
    assert u1['restored_from'] == b.id and u1['can_undo'] and u1['can_redo']
    u2 = step(ws, 'undo', u1['version_id'], u1['cursor'])
    assert u2['restored_from'] == a.id and not u2['can_undo'] and u2['can_redo']
    r1 = step(ws, 'redo', u2['version_id'], u2['cursor'])
    assert r1['restored_from'] == b.id and r1['can_redo']
    r2 = step(ws, 'redo', r1['version_id'], r1['cursor'])
    assert r2['restored_from'] == c.id and not r2['can_redo']
    assert ws.current('p').repository() == c.repository()
    assert ws.history('p')[:3] == (a, b, c)
    assert len(ws.history('p')) == 7


def test_redo_after_new_edit_never_overwrites_it():
    ws, (_, _, c) = setup_versions()
    u = step(ws, 'undo', c.id)
    d = ws.commit(project_id='p', repository={'index.html': 'new edit'}, message='edit')
    with pytest.raises(HTTPException) as exc:
        step(ws, 'redo', u['version_id'], u['cursor'])
    assert exc.value.status_code == 409 and ws.current('p') == d
    with pytest.raises(HTTPException) as exc:
        step(ws, 'redo', d.id, u['cursor'])
    assert exc.value.status_code == 409 and ws.current('p') == d


def test_tampered_cursor_is_refused_without_writing():
    ws, (_, _, c) = setup_versions()
    u = step(ws, 'undo', c.id)
    payload, sig = u['cursor'].split('.')
    altered = payload + '.' + ('0' if sig[0] != '0' else '1') + sig[1:]
    with pytest.raises(HTTPException) as exc:
        step(ws, 'redo', u['version_id'], altered)
    assert exc.value.status_code == 400 and ws.current('p').id == u['version_id']


def test_cursor_is_bound_to_project_and_account():
    ws, (_, _, c) = setup_versions()
    u = step(ws, 'undo', c.id)
    for extra in ({'project_id': 'q'}, {'resolve_owner': lambda p: (SimpleNamespace(id='other'), p)}):
        with pytest.raises(HTTPException) as exc:
            step(ws, 'redo', u['version_id'], u['cursor'], **extra)
        assert exc.value.status_code == 403
    assert ws.current('p').id == u['version_id']


def test_no_redo_without_receipt_and_no_undo_before_first_version():
    ws, (a, b, c) = setup_versions()
    with pytest.raises(HTTPException) as exc:
        step(ws, 'redo', c.id)
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        step(ws, 'undo', a.id)
    assert exc.value.status_code == 409
    assert ws.history('p') == (a, b, c)


def test_replaying_successful_request_cannot_append_twice():
    ws, (_, _, c) = setup_versions()
    u = step(ws, 'undo', c.id)
    with pytest.raises(HTTPException) as exc:
        step(ws, 'undo', c.id)
    assert exc.value.status_code == 409 and ws.current('p').id == u['version_id']


def test_missing_secret_fails_before_restoring():
    ws, (a, b, c) = setup_versions()
    with pytest.raises(HTTPException) as exc:
        step(ws, 'undo', c.id, secret='short')
    assert exc.value.status_code == 503 and ws.history('p') == (a, b, c)


def test_v28_undo_redo_routes_are_guarded(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from omni_prod import investor_app as I

    ws, (_, b, c) = setup_versions()
    monkeypatch.setattr(I, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=ws)))
    monkeypatch.setattr(I, '_v28_pool', None)
    monkeypatch.setattr(I, '_owner', lambda project, request: owner(project))
    monkeypatch.setattr(I, '_require_durable_backend', lambda purpose: None)
    monkeypatch.setattr(I, '_control_plane_secret', lambda: SECRET)
    app = FastAPI()
    for action in ('undo', 'redo'):
        app.add_api_route('/api/v28/projects/{project_id}/visual-edit/' + action,
                          getattr(I, 'v28_visual_' + action), methods=['POST'])
    client = TestClient(app)
    root = '/api/v28/projects/p/visual-edit/'
    u = client.post(root + 'undo', json={'expected_current_version_id': c.id})
    assert u.status_code == 200 and u.json()['restored_from'] == b.id
    receipt = u.json()
    r = client.post(root + 'redo', json={'expected_current_version_id': receipt['version_id'], 'cursor': receipt['cursor']})
    assert r.status_code == 200 and r.json()['restored_from'] == c.id
    assert client.post(root + 'redo', json={'expected_current_version_id': receipt['version_id'],
                                           'cursor': receipt['cursor']}).status_code == 409
