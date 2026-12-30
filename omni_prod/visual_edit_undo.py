"""Undo/redo on immutable versions. The client carries a signed cursor.

An edit outside this cursor invalidates it by moving the actual head. No
schema changes or model calls; the existing restore CAS does the write.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json

from fastapi import HTTPException

from .visual_edit_history import restore_checked

_DOMAIN = b'148ai.visual-edit.history.v1\0'
_MAX_CURSOR = 32768
_MAX_REDO = 100


def _sign(payload, secret):
    if not isinstance(secret, str) or len(secret) < 32:
        raise HTTPException(503, 'history cursor signing unavailable')
    return hmac.new(secret.encode(), _DOMAIN + payload, hashlib.sha256).hexdigest()


def _encode(state, secret):
    payload = json.dumps(state, separators=(',', ':'), sort_keys=True).encode()
    return base64.urlsafe_b64encode(payload).decode() + '.' + _sign(payload, secret)


def _decode(cursor, secret):
    if not isinstance(cursor, str) or len(cursor) > _MAX_CURSOR:
        raise HTTPException(400, 'invalid history cursor')
    try:
        encoded, signature = cursor.split('.')
        payload = base64.b64decode(encoded, altchars=b'-_', validate=True)
        if not hmac.compare_digest(signature, _sign(payload, secret)):
            raise ValueError('signature')
        state = json.loads(payload)
        if set(state) != {'account', 'project', 'head', 'logical', 'redo'}:
            raise ValueError('fields')
        if any(not isinstance(state[k], str) or not state[k] for k in ('account', 'project', 'head', 'logical')):
            raise ValueError('identity')
        if not isinstance(state['redo'], list) or len(state['redo']) > _MAX_REDO or any(
                not isinstance(x, str) or not x for x in state['redo']):
            raise ValueError('redo stack')
        return state
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError) as exc:
        raise HTTPException(400, 'invalid history cursor') from exc


def step_history(*, action, project_id, expected_current_version_id, cursor,
                 secret, resolve_owner, workspace, pool=None):
    account, key = resolve_owner(project_id)
    if not isinstance(expected_current_version_id, str) or not expected_current_version_id.strip():
        raise HTTPException(428, 'expected current version required')
    if action not in ('undo', 'redo'):
        raise HTTPException(400, 'invalid history action')
    # Check the signing key before any write, including the first undo.
    _sign(b'', secret)
    account_id = str(account.id)
    if cursor is None:
        state = {'account': account_id, 'project': key, 'head': expected_current_version_id,
                 'logical': expected_current_version_id, 'redo': []}
    else:
        state = _decode(cursor, secret)
        if state['account'] != account_id or state['project'] != key:
            raise HTTPException(403, 'history cursor belongs to another project or account')
        if state['head'] != expected_current_version_id:
            raise HTTPException(409, 'history cursor is stale')
    try:
        logical = workspace.get(project_id=key, version_id=state['logical'])
        redo = list(state['redo'])
        if action == 'undo':
            if logical.parent_id is None:
                raise HTTPException(409, 'nothing to undo')
            if len(redo) >= _MAX_REDO:
                raise HTTPException(409, 'undo cursor is full; use version history')
            target_id = logical.parent_id
            redo.append(logical.id)
        else:
            if not redo:
                raise HTTPException(409, 'nothing to redo')
            target_id = redo.pop()
        target = workspace.get(project_id=key, version_id=target_id)
    except KeyError as exc:
        raise HTTPException(404, 'version not found') from exc
    version, restored = restore_checked(project_id=project_id, target_version_id=target.id,
                                        expected_current_version_id=expected_current_version_id,
                                        message=f'visual edit {action}', resolve_owner=lambda _: (account, key),
                                        workspace=workspace, pool=pool)
    next_state = {'account': account_id, 'project': key, 'head': version.id,
                  'logical': target.id, 'redo': redo}
    return {'version_id': version.id, 'restored_from': target.id, 'spec_restored': restored,
            'cursor': _encode(next_state, secret), 'can_undo': target.parent_id is not None,
            'can_redo': bool(redo)}
