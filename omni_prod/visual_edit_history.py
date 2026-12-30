"""Version-aware visual edit history, using the existing workspace CAS.

No new storage, model calls or version engine. The client's observed version
is mandatory: reading current on the server is not a substitute for it.
"""
from __future__ import annotations

from fastapi import HTTPException

from .workspace import VersionConflict


def restore_checked(*, project_id, target_version_id, expected_current_version_id,
                    message, resolve_owner, workspace, pool=None):
    # Resolve the public project to its authorized internal key before looking
    # up either version. Both the target and CAS are scoped to that key.
    _, key = resolve_owner(project_id)
    if not isinstance(expected_current_version_id, str) or not expected_current_version_id.strip():
        raise HTTPException(428, detail={'error': 'expected_version_required',
                                         'message': 'Refresh the version before restoring.'})
    try:
        target = workspace.get(project_id=key, version_id=target_version_id)
        repository = target.repository()
        if pool is None:
            version = workspace.commit(project_id=key, repository=repository, message=message,
                                       expected_current_version_id=expected_current_version_id)
            return version, False
        # The version and its historical spec are appended in one transaction.
        # The workspace's lock and compare happen inside commit, not here.
        with pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    version = workspace.commit(project_id=key, repository=repository, message=message,
                                               expected_current_version_id=expected_current_version_id, cur=cur)
                    cur.execute(
                        'INSERT INTO project_version_specs(version_id, project_id, spec_json) '
                        'SELECT %s, project_id, spec_json FROM project_version_specs '
                        'WHERE version_id = %s AND project_id = %s ON CONFLICT (version_id) DO NOTHING',
                        (version.id, target_version_id, key),
                    )
                    restored = cur.rowcount == 1
        return version, restored
    except KeyError as exc:
        raise HTTPException(404, 'version not found') from exc
    except VersionConflict as exc:
        raise HTTPException(409, detail={'error': 'version_conflict',
                                         'current_version_id': exc.actual_current_version_id,
                                         'expected_current_version_id': exc.expected_current_version_id}) from exc
