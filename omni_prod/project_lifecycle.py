from __future__ import annotations

from dataclasses import dataclass, replace
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol
import logging
import secrets

from .account_tenant import AccountService, ProjectRecord
from .db import DatabasePool
from .job_repository import ABANDONED_AFTER
from .site_publish import takedown as site_takedown


_LOG = logging.getLogger(__name__)


class ProjectLifecycleError(RuntimeError):
    pass


class ProjectBusyError(ProjectLifecycleError):
    """A build or a change of the project is still queued or running: deleting it would not stop the spend."""


class RestoreExpiredError(ProjectLifecycleError):
    """The deleted project's retention window is over."""


def hold_live_project(cur, *, owner_id: str, project_id: str) -> None:
    """Call FIRST inside a transaction that admits paid work for a project. The row is held shared until the commit, so a
    deletion (which takes it FOR UPDATE) either waits and then sees the new job, or committed first and is refused here."""
    cur.execute("SELECT 1 FROM creator_projects WHERE id=%s AND owner_id=%s AND deleted_at IS NULL FOR SHARE",
                (project_id, owner_id))
    if cur.fetchone() is None:
        raise ProjectLifecycleError("project deleted")


class _OnConnection:
    """A "pool" of one connection that is already in a transaction, so the build and change repositories' own stop requests
    run INSIDE the deletion (or claim) transaction: their `conn.transaction()` becomes a savepoint of it."""

    def __init__(self, conn):
        self._conn = conn

    @contextmanager
    def connection(self):
        yield self._conn


def _cancel(conn, kind: str, job_id: str, key: str, requested_by: str) -> str:
    """The existing stop request of a queued job (the cancel routes' own), on this transaction."""
    from .build_control import ModificationJobs
    from .job_repository import PostgresBuildRepository
    jobs = (PostgresBuildRepository if kind == 'build' else ModificationJobs)(_OnConnection(conn))
    return jobs.request_cancel(job_id, key, requested_by=requested_by)


_OPEN_JOBS = (
    ('build', "SELECT id, status = 'queued' AND created_at <= now() - %s FROM build_jobs "
              "WHERE project_id=%s AND status IN ('queued','running') ORDER BY id FOR UPDATE"),
    ('change', "SELECT id, status = 'QUEUED' AND created_at <= now() - %s FROM modification_requests "
               "WHERE project_id=%s AND status IN ('QUEUED','RUNNING') ORDER BY id FOR UPDATE"),
)


def _close_open_jobs(cur, owner_id: str, project_id: str) -> None:
    """Runs after the project row is locked, and locks every open job of the project (a worker's claim waits). A build or
    change that is running, or queued and young, refuses the deletion. One queued longer than ABANDONED_AFTER is stopped
    here, in the deletion's transaction: it is still claimable (the outbox and a recovery both keep it QUEUED), so left
    alone it would run for a deleted project, and its reservation would never end."""
    row = cur.execute("SELECT deleted_at FROM creator_projects WHERE id=%s AND owner_id=%s FOR UPDATE",
                      (project_id, owner_id)).fetchone()
    if row is None or row[0] is not None:
        return                                   # not the owner's, or already deleted: nothing to protect
    key = AccountService.internal_project_key(owner_id=owner_id, project_id=project_id)
    abandoned = []
    for kind, sql in _OPEN_JOBS:
        for job_id, stale in cur.execute(sql, (ABANDONED_AFTER, key)).fetchall():
            if not stale:
                raise ProjectBusyError("project has a build or change in progress")
            abandoned.append((kind, job_id))
    for kind, job_id in abandoned:
        _cancel(cur.connection, kind, job_id, key, owner_id)


def _close_previews(cur, owner_id: str, project_id: str) -> None:
    """A deleted project's previews stop serving at once: private, every access token revoked, STOPPED (the router drops
    the route; the access check of a PUBLIC link closes within its few seconds of cache). Undo does not bring them back."""
    from .preview_repository import PostgresPreviewRepository
    key = AccountService.internal_project_key(owner_id=owner_id, project_id=project_id)
    ids = [r[0] for r in cur.execute("UPDATE project_previews SET access_mode='PRIVATE' WHERE project_id=%s RETURNING id",
                                     (key,)).fetchall()]
    cur.execute("UPDATE preview_access_tokens SET revoked_at=now() WHERE preview_id = ANY(%s) AND revoked_at IS NULL", (ids,))
    previews = PostgresPreviewRepository(_OnConnection(cur.connection))
    for preview_id in ids:
        previews.request_stop(preview_id, key)


def after_deletion(pool, subscriptions, *, owner_id: str, project_id: str) -> list[tuple[str, str | None]]:
    """What follows the committed deletion (safe to repeat): the reservations of the jobs it cancelled are released by the
    cancel routes' own release() (if this fails, the janitor's reconciler finds the CANCELLED job). Returns the stopped
    previews whose runtime still has to be cleaned up, as (preview id, host)."""
    key = AccountService.internal_project_key(owner_id=owner_id, project_id=project_id)
    with pool.connection() as conn:
        held = conn.execute(
            "SELECT r.build_id FROM credit_reservations r WHERE r.status='RESERVED' AND ("
            "EXISTS (SELECT 1 FROM build_jobs b WHERE b.id=r.build_id AND b.project_id=%s AND b.status='cancelled') OR "
            "EXISTS (SELECT 1 FROM modification_requests m WHERE m.id=r.build_id AND m.project_id=%s AND m.status='CANCELLED'))",
            (key, key)).fetchall()
        previews = conn.execute("SELECT id, runtime_host FROM project_previews WHERE project_id=%s AND status='STOPPED' "
                                "AND cleaned_at IS NULL", (key,)).fetchall()
    for (build_id,) in held:
        try:
            subscriptions.release(build_id=build_id)
        except Exception:
            _LOG.error('deleted project %s: reservation %s was not released', project_id, build_id, exc_info=True)
    return [(r[0], r[1]) for r in previews]


_QUEUED_OWNER = {
    'build': "SELECT r.user_id, j.project_id FROM build_jobs j JOIN build_requests r ON r.build_id=j.id "
             "WHERE j.id=%s AND j.status='queued'",
    'change': "SELECT user_id, project_id FROM modification_requests WHERE id=%s AND status='QUEUED'",
}

_LOCKED_STATUS = {
    'build': "SELECT status FROM build_jobs WHERE id=%s FOR UPDATE",
    'change': "SELECT status FROM modification_requests WHERE id=%s FOR UPDATE",
}


def cancel_if_project_deleted(pool, kind: str, job_id: str) -> str | None:
    """The worker's check before it claims a queued job. 'cancelled': the job's project is deleted and the job was
    cancelled here, so the caller releases its reservation. None: nothing was done. Both answers are read under locks,
    in the deletion's own order (project, then job): an undo or another delivery's claim that commits first is seen, and
    a job that is no longer queued is left alone (never asked to stop). (A deletion that commits after this check either
    cancels the job itself or is refused because the job is running.)"""
    with pool.connection() as conn:
        with conn.transaction():
            row = conn.execute(_QUEUED_OWNER[kind], (job_id,)).fetchone()
            if row is None:
                return None
            owner_id, key = row[0], row[1]
            projects = conn.execute("SELECT id FROM creator_projects WHERE owner_id=%s", (owner_id,)).fetchall()
            project_id = next((r[0] for r in projects
                               if AccountService.internal_project_key(owner_id=owner_id, project_id=r[0]) == key), None)
            if project_id is None:
                return None
            project = conn.execute("SELECT deleted_at FROM creator_projects WHERE id=%s FOR SHARE",
                                   (project_id,)).fetchone()
            if project is None or project[0] is None:
                return None
            status = conn.execute(_LOCKED_STATUS[kind], (job_id,)).fetchone()
            if status is None or status[0].lower() != 'queued':
                return None
            outcome = _cancel(conn, kind, job_id, key, 'system:project_deleted')
    _LOG.warning('%s %s: not run, its project is deleted', kind, job_id)
    return outcome


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value) -> str:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class ProjectState:
    id: str
    owner_id: str
    title: str
    created_at: str
    updated_at: str
    archived_at: str | None = None
    deleted_at: str | None = None
    retention_until: str | None = None
    tombstone_reason: str | None = None

    @property
    def state(self) -> str:
        if self.deleted_at:
            return "DELETED"
        if self.archived_at:
            return "ARCHIVED"
        return "ACTIVE"

    def as_project_record(self) -> ProjectRecord:
        return ProjectRecord(self.id, self.owner_id, self.title, self.created_at, self.updated_at)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "owner_id": self.owner_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "state": self.state,
            "archived_at": self.archived_at,
            "deleted_at": self.deleted_at,
            "retention_until": self.retention_until,
            "tombstone_reason": self.tombstone_reason,
        }


class ProjectLifecycleRepository(Protocol):
    def create(self, project: ProjectRecord, *, in_transaction: Callable | None = None) -> None: ...
    def get(self, owner_id: str, project_id: str) -> ProjectState | None: ...
    def update_title(self, owner_id: str, project_id: str, title: str, updated_at: str) -> ProjectState | None: ...
    def set_archived(self, owner_id: str, project_id: str, archived_at: str | None, updated_at: str) -> ProjectState | None: ...
    def soft_delete(self, owner_id: str, project_id: str, deleted_at: str, retention_until: str, reason: str, updated_at: str) -> ProjectState | None: ...
    def restore_deleted(self, owner_id: str, project_id: str, now: str) -> ProjectState | None: ...
    def list_for_owner(self, owner_id: str, *, include_archived: bool = False) -> tuple[ProjectState, ...]: ...
    def search_for_owner(self, owner_id: str, query: str, *, include_archived: bool = False) -> tuple[ProjectState, ...]: ...


class MemoryProjectLifecycleRepository:
    def __init__(self) -> None:
        self._rows: dict[str, ProjectState] = {}

    def create(self, project: ProjectRecord, *, in_transaction: Callable | None = None) -> None:
        if project.id in self._rows:
            raise ValueError("project id already exists")
        self._rows[project.id] = ProjectState(
            project.id, project.owner_id, project.title, project.created_at, project.updated_at
        )
        if in_transaction is not None:
            try:
                in_transaction(None, project)
            except BaseException:
                del self._rows[project.id]            # all or nothing, as in the PostgreSQL transaction
                raise

    def raw(self, project_id: str) -> ProjectState | None:
        return self._rows.get(project_id)

    def get(self, owner_id: str, project_id: str) -> ProjectState | None:
        row = self._rows.get(project_id)
        return row if row and row.owner_id == owner_id else None

    def update_title(self, owner_id: str, project_id: str, title: str, updated_at: str) -> ProjectState | None:
        row = self.get(owner_id, project_id)
        if not row:
            return None
        row = replace(row, title=title, updated_at=updated_at)
        self._rows[project_id] = row
        return row

    def set_archived(self, owner_id: str, project_id: str, archived_at: str | None, updated_at: str) -> ProjectState | None:
        row = self.get(owner_id, project_id)
        if not row:
            return None
        row = replace(row, archived_at=archived_at, updated_at=updated_at)
        self._rows[project_id] = row
        return row

    def soft_delete(self, owner_id: str, project_id: str, deleted_at: str, retention_until: str, reason: str, updated_at: str) -> ProjectState | None:
        row = self.get(owner_id, project_id)
        if not row:
            return None
        if row.deleted_at:
            return row
        row = replace(
            row,
            archived_at=None,
            deleted_at=deleted_at,
            retention_until=retention_until,
            tombstone_reason=reason,
            updated_at=updated_at,
        )
        self._rows[project_id] = row
        return row

    def restore_deleted(self, owner_id: str, project_id: str, now: str) -> ProjectState | None:
        row = self.get(owner_id, project_id)
        if not row or not row.deleted_at or not row.retention_until or row.retention_until <= now:
            return None
        row = replace(row, deleted_at=None, retention_until=None, tombstone_reason=None)
        self._rows[project_id] = row
        return row

    def list_for_owner(self, owner_id: str, *, include_archived: bool = False) -> tuple[ProjectState, ...]:
        rows = [r for r in self._rows.values() if r.owner_id == owner_id and not r.deleted_at]
        if not include_archived:
            rows = [r for r in rows if not r.archived_at]
        return tuple(sorted(rows, key=lambda r: r.updated_at, reverse=True))

    def search_for_owner(self, owner_id: str, query: str, *, include_archived: bool = False) -> tuple[ProjectState, ...]:
        needle = query.strip().casefold()
        rows = self.list_for_owner(owner_id, include_archived=include_archived)
        if not needle:
            return rows
        return tuple(r for r in rows if needle in r.title.casefold())


class PostgresProjectLifecycleRepository:
    def __init__(self, pool: DatabasePool):
        self._pool = pool

    @staticmethod
    def _state(row) -> ProjectState | None:
        if not row:
            return None
        return ProjectState(
            id=str(row[0]), owner_id=str(row[1]), title=str(row[2]),
            created_at=_iso(row[3]), updated_at=_iso(row[4]),
            archived_at=_iso(row[5]) if row[5] else None,
            deleted_at=_iso(row[6]) if row[6] else None,
            retention_until=_iso(row[7]) if row[7] else None,
            tombstone_reason=str(row[8]) if row[8] is not None else None,
        )

    def create(self, project: ProjectRecord, *, in_transaction: Callable | None = None) -> None:
        """in_transaction(conn, project) runs in the SAME transaction as the insert: if it raises, the project row is
        rolled back and the error propagates -- the project does not exist."""
        try:
            with self._pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            "INSERT INTO creator_projects(id,owner_id,title,created_at,updated_at) VALUES(%s,%s,%s,%s,%s)",
                            (project.id, project.owner_id, project.title, project.created_at, project.updated_at),
                        )
                    if in_transaction is not None:
                        in_transaction(conn, project)
        except Exception as exc:
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                raise ValueError("project id already exists") from exc
            raise

    def get(self, owner_id: str, project_id: str) -> ProjectState | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id,owner_id,title,created_at,updated_at,archived_at,deleted_at,retention_until,tombstone_reason FROM creator_projects WHERE id=%s AND owner_id=%s",
                    (project_id, owner_id),
                )
                return self._state(cur.fetchone())

    def _returning_update(self, sql: str, params: tuple, *, also=None, before=None) -> ProjectState | None:
        """`also(cur)` runs in the SAME transaction after the update when it matched a row (publishing's takedown)."""
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    if before is not None:
                        before(cur)
                    cur.execute(sql, params)
                    state = self._state(cur.fetchone())
                    if state is not None and also is not None:
                        also(cur)
                    return state

    def update_title(self, owner_id: str, project_id: str, title: str, updated_at: str) -> ProjectState | None:
        return self._returning_update(
            "UPDATE creator_projects SET title=%s,updated_at=%s WHERE id=%s AND owner_id=%s AND deleted_at IS NULL RETURNING id,owner_id,title,created_at,updated_at,archived_at,deleted_at,retention_until,tombstone_reason",
            (title, updated_at, project_id, owner_id),
        )

    def set_archived(self, owner_id: str, project_id: str, archived_at: str | None, updated_at: str) -> ProjectState | None:
        return self._returning_update(
            "UPDATE creator_projects SET archived_at=%s,updated_at=%s WHERE id=%s AND owner_id=%s AND deleted_at IS NULL RETURNING id,owner_id,title,created_at,updated_at,archived_at,deleted_at,retention_until,tombstone_reason",
            (archived_at, updated_at, project_id, owner_id),
        )

    def soft_delete(self, owner_id: str, project_id: str, deleted_at: str, retention_until: str, reason: str, updated_at: str) -> ProjectState | None:
        # COALESCE preserves the first tombstone timestamp/retention window so retry is idempotent.
        return self._returning_update(
            "UPDATE creator_projects SET archived_at=NULL,deleted_at=COALESCE(deleted_at,%s),retention_until=COALESCE(retention_until,%s),tombstone_reason=COALESCE(tombstone_reason,%s),updated_at=CASE WHEN deleted_at IS NULL THEN %s ELSE updated_at END WHERE id=%s AND owner_id=%s RETURNING id,owner_id,title,created_at,updated_at,archived_at,deleted_at,retention_until,tombstone_reason",
            (deleted_at, retention_until, reason, updated_at, project_id, owner_id),
            also=lambda cur: site_takedown.for_project(cur, project_id),   # a deleted project's published site goes down with it
            # its previews close in the same transaction: the key is (owner, project), so another owner's call matches none
            before=lambda cur: (_close_open_jobs(cur, owner_id, project_id), _close_previews(cur, owner_id, project_id)),
        )

    def restore_deleted(self, owner_id: str, project_id: str, now: str) -> ProjectState | None:
        # The published site is not brought back: the deletion retired its release, and publishing again is the owner's act.
        return self._returning_update(
            "UPDATE creator_projects SET deleted_at=NULL,retention_until=NULL,tombstone_reason=NULL WHERE id=%s AND owner_id=%s AND deleted_at IS NOT NULL AND retention_until > %s RETURNING id,owner_id,title,created_at,updated_at,archived_at,deleted_at,retention_until,tombstone_reason",
            (project_id, owner_id, now),
        )

    def list_for_owner(self, owner_id: str, *, include_archived: bool = False) -> tuple[ProjectState, ...]:
        predicate = "owner_id=%s AND deleted_at IS NULL"
        if not include_archived:
            predicate += " AND archived_at IS NULL"
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT id,owner_id,title,created_at,updated_at,archived_at,deleted_at,retention_until,tombstone_reason FROM creator_projects WHERE {predicate} ORDER BY updated_at DESC",
                    (owner_id,),
                )
                return tuple(self._state(row) for row in cur.fetchall())  # type: ignore[misc]

    def search_for_owner(self, owner_id: str, query: str, *, include_archived: bool = False) -> tuple[ProjectState, ...]:
        predicate = "owner_id=%s AND deleted_at IS NULL AND title ILIKE %s"
        if not include_archived:
            predicate += " AND archived_at IS NULL"
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT id,owner_id,title,created_at,updated_at,archived_at,deleted_at,retention_until,tombstone_reason FROM creator_projects WHERE {predicate} ORDER BY updated_at DESC",
                    (owner_id, f"%{query.strip()}%"),
                )
                return tuple(self._state(row) for row in cur.fetchall())  # type: ignore[misc]


class ProjectLifecycleService:
    RETENTION = timedelta(days=30)

    def __init__(self, repository: ProjectLifecycleRepository, *, now_fn: Callable[[], datetime] = _utc_now):
        self._repo = repository
        self._now_fn = now_fn

    def _now(self) -> datetime:
        value = self._now_fn()
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)

    @staticmethod
    def _title(title: str) -> str:
        normalized = " ".join(title.split()).strip()
        if not normalized:
            raise ValueError("title required")
        return normalized[:120]

    def create_project(self, *, owner_id: str, title: str, in_transaction: Callable | None = None) -> ProjectRecord:
        now = self._now().isoformat()
        record = ProjectRecord("prj_" + secrets.token_urlsafe(10), owner_id, self._title(title), now, now)
        if in_transaction is None:
            self._repo.create(record)
        else:
            self._repo.create(record, in_transaction=in_transaction)
        return record

    def project_state(self, *, owner_id: str, project_id: str) -> ProjectState:
        row = self._repo.get(owner_id, project_id)
        if not row:
            raise PermissionError("project not found or access denied")
        return row

    def require_project(self, *, owner_id: str, project_id: str) -> ProjectRecord:
        row = self.project_state(owner_id=owner_id, project_id=project_id)
        if row.deleted_at:
            raise ProjectLifecycleError("project deleted")
        if row.archived_at:
            raise ProjectLifecycleError("project archived")
        return row.as_project_record()

    def list_projects(self, *, owner_id: str, include_archived: bool = False) -> tuple[ProjectRecord, ...]:
        return tuple(r.as_project_record() for r in self._repo.list_for_owner(owner_id, include_archived=include_archived))

    def search_projects(self, *, owner_id: str, query: str, include_archived: bool = False) -> tuple[ProjectRecord, ...]:
        return tuple(r.as_project_record() for r in self._repo.search_for_owner(owner_id, query, include_archived=include_archived))

    def rename_project(self, *, owner_id: str, project_id: str, title: str) -> ProjectRecord:
        current = self.project_state(owner_id=owner_id, project_id=project_id)
        if current.deleted_at:
            raise ProjectLifecycleError("project deleted")
        row = self._repo.update_title(owner_id, project_id, self._title(title), self._now().isoformat())
        if not row:
            raise PermissionError("project not found or access denied")
        return row.as_project_record()

    def archive_project(self, *, owner_id: str, project_id: str) -> ProjectState:
        current = self.project_state(owner_id=owner_id, project_id=project_id)
        if current.deleted_at:
            raise ProjectLifecycleError("project deleted")
        if current.archived_at:
            return current
        now = self._now().isoformat()
        row = self._repo.set_archived(owner_id, project_id, now, now)
        if not row:
            raise PermissionError("project not found or access denied")
        return row

    def unarchive_project(self, *, owner_id: str, project_id: str) -> ProjectState:
        current = self.project_state(owner_id=owner_id, project_id=project_id)
        if current.deleted_at:
            raise ProjectLifecycleError("project deleted")
        if not current.archived_at:
            return current
        row = self._repo.set_archived(owner_id, project_id, None, self._now().isoformat())
        if not row:
            raise PermissionError("project not found or access denied")
        return row

    def delete_project(self, *, owner_id: str, project_id: str, reason: str = "user_request") -> ProjectState:
        current = self.project_state(owner_id=owner_id, project_id=project_id)
        if current.deleted_at:
            return current
        now = self._now()
        row = self._repo.soft_delete(
            owner_id,
            project_id,
            now.isoformat(),
            (now + self.RETENTION).isoformat(),
            (reason.strip() or "user_request")[:200],
            now.isoformat(),
        )
        if not row:
            raise PermissionError("project not found or access denied")
        return row

    def restore_deleted_project(self, *, owner_id: str, project_id: str) -> ProjectState:
        """Undo a deletion inside its retention window. A project that is not deleted is returned as it is."""
        current = self.project_state(owner_id=owner_id, project_id=project_id)
        if not current.deleted_at:
            return current
        row = self._repo.restore_deleted(owner_id, project_id, self._now().isoformat())
        if row:
            return row
        current = self.project_state(owner_id=owner_id, project_id=project_id)
        if not current.deleted_at:
            return current                       # another request restored it first
        raise RestoreExpiredError("the retention window of this project is over")
