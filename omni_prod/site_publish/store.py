"""The four tables of migration 051 (published_sites, site_releases, site_events, site_reserved_names).

Every state change that must be atomic is one transaction that locks the site row (`FOR UPDATE`): the switch of the live
pointer asserts the pointer it read (a second publish of the same site gets 'conflict', never a silent overwrite), a
revert touches the pointer only if it still holds the release being reverted, and an unpublish clears the pointer and
retires the release in the same transaction. The name is claimed by the unique index, never by a check in code.

A database without migration 051 raises SiteStoreMissing, never an empty result: the routes answer 503 with the migration's
name (fail closed)."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

SITE_STATES = ('draft', 'published', 'unpublished', 'failed', 'suspended')
OK, CONFLICT, SUSPENDED = 'ok', 'conflict', 'suspended'
_SITE = 'id, project_id, account_id, name, state, live_release_id, tier, created_at, updated_at'
_REL = ('id, site_id, version_id, repository_sha256, manifest_key, manifest_sha256, gates, status, reason, requested_by, '
        'idempotency_key, went_live_at, retired_at, live_check')


class SiteStoreMissing(RuntimeError):
    """Migration 051 is not applied on this database."""


class NameTaken(Exception):
    """The name belongs to another site."""


@dataclass
class Site:
    id: str
    project_id: str
    account_id: str
    name: str
    state: str
    live_release_id: str | None
    tier: str
    created_at: object = None
    updated_at: object = None


@dataclass
class Release:
    id: str
    site_id: str
    version_id: str
    repository_sha256: str
    manifest_key: str | None
    manifest_sha256: str | None
    gates: list
    status: str
    reason: str | None
    requested_by: str
    idempotency_key: str
    went_live_at: object
    retired_at: object
    live_check: dict | None


def new_site_id() -> str:
    return f'site_{uuid.uuid4().hex[:24]}'


def new_release_id() -> str:
    return f'rel_{uuid.uuid4().hex[:24]}'


class SiteStore:
    def __init__(self, pool):
        self.pool = pool

    def _run(self, fn):
        import psycopg
        try:
            return fn()
        except psycopg.errors.UndefinedTable as exc:
            raise SiteStoreMissing('migration 051_published_sites is not applied '
                                   '(infra/postgres/051_published_sites.sql)') from exc

    # -- reads --------------------------------------------------------------------------------------------------
    def reserved_rows(self) -> list[tuple[str, str]]:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute('SELECT name, kind FROM site_reserved_names ORDER BY name')
                return [(r[0], r[1]) for r in cur.fetchall()]
        return self._run(run)

    def site_for_project(self, project_id: str) -> Site | None:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute(f'SELECT {_SITE} FROM published_sites WHERE project_id = %s', (project_id,))
                row = cur.fetchone()
            return None if row is None else Site(*row)
        return self._run(run)

    def site_by_name(self, name: str) -> Site | None:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute(f'SELECT {_SITE} FROM published_sites WHERE name = %s', (name,))
                row = cur.fetchone()
            return None if row is None else Site(*row)
        return self._run(run)

    def name_exists(self, name: str) -> bool:
        return self.site_by_name(name) is not None

    def release(self, release_id: str) -> Release | None:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute(f'SELECT {_REL} FROM site_releases WHERE id = %s', (release_id,))
                row = cur.fetchone()
            return None if row is None else Release(*row)
        return self._run(run)

    def release_by_key(self, site_id: str, idempotency_key: str) -> Release | None:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute(f'SELECT {_REL} FROM site_releases WHERE site_id = %s AND idempotency_key = %s',
                            (site_id, idempotency_key))
                row = cur.fetchone()
            return None if row is None else Release(*row)
        return self._run(run)

    def events(self, site_id: str) -> list[dict]:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute('SELECT kind, actor, release_id, detail FROM site_events WHERE site_id = %s ORDER BY id',
                            (site_id,))
                return [{'kind': r[0], 'actor': r[1], 'release_id': r[2], 'detail': r[3]} for r in cur.fetchall()]
        return self._run(run)

    # -- the name ------------------------------------------------------------------------------------------------
    def claim_site(self, *, project_id: str, account_id: str, name: str) -> tuple[Site, bool]:
        """(the site, whether this call created it). The unique index on `name` decides a race: of two first publishes
        for one free name exactly one inserts; the other raises NameTaken and nothing of the first changes."""
        def run():
            with self.pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute(f'SELECT {_SITE} FROM published_sites WHERE project_id = %s', (project_id,))
                    row = cur.fetchone()
                    if row is not None:
                        return Site(*row), False
                    cur.execute(
                        "INSERT INTO published_sites (id, project_id, account_id, name, state) "
                        "VALUES (%s, %s, %s, %s, 'draft') ON CONFLICT DO NOTHING RETURNING " + _SITE,
                        (new_site_id(), project_id, account_id, name))
                    row = cur.fetchone()
                    if row is not None:
                        return Site(*row), True
                    cur.execute(f'SELECT {_SITE} FROM published_sites WHERE project_id = %s', (project_id,))
                    row = cur.fetchone()
                    if row is not None:                                # the project's own site, made a moment ago
                        return Site(*row), False
                    raise NameTaken(name)
        return self._run(run)

    def closest_free_name(self, name: str, reserved, *, limit: int = 20) -> str | None:
        """The nearest free name: name-2, name-3, ... (at most `limit` tries; None when all are taken)."""
        from . import names
        for n in range(2, 2 + limit):
            cand = f'{name}-{n}'[:names.MAX_LEN].rstrip('-')
            if names.allowed(cand) and not names.is_reserved(cand, reserved) and not self.name_exists(cand):
                return cand
        return None

    # -- a publish attempt -----------------------------------------------------------------------------------------
    def create_release(self, *, site_id: str, version_id: str, repository_sha256: str, requested_by: str,
                       idempotency_key: str) -> tuple[Release, bool]:
        def run():
            with self.pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute(
                        'INSERT INTO site_releases (id, site_id, version_id, repository_sha256, status, requested_by, '
                        "idempotency_key) VALUES (%s, %s, %s, %s, 'PENDING', %s, %s) "
                        'ON CONFLICT (site_id, idempotency_key) DO NOTHING RETURNING ' + _REL,
                        (new_release_id(), site_id, version_id, repository_sha256, requested_by, idempotency_key))
                    row = cur.fetchone()
                    if row is not None:
                        return Release(*row), True
                    cur.execute(f'SELECT {_REL} FROM site_releases WHERE site_id = %s AND idempotency_key = %s',
                                (site_id, idempotency_key))
                    return Release(*cur.fetchone()), False
        return self._run(run)

    def mark_ready(self, release_id: str, *, manifest_key: str, manifest_sha256: str, gates: list) -> None:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute("UPDATE site_releases SET status = 'READY', manifest_key = %s, manifest_sha256 = %s, "
                            "gates = %s::jsonb WHERE id = %s AND status = 'PENDING'",
                            (manifest_key, manifest_sha256, json.dumps(gates), release_id))
                if cur.rowcount != 1:
                    raise RuntimeError(f'release {release_id} is not PENDING')
        self._run(run)

    def finish_failed(self, release_id: str, *, status: str, reason: str, gates: list | None, event: str,
                      actor: str, detail: dict | None = None) -> None:
        """REJECTED (a check refused the page) or FAILED (we failed), with the reason; a site that never went live is
        'failed'. The live pointer is not touched."""
        if status not in ('REJECTED', 'FAILED'):
            raise ValueError(status)

        def run():
            with self.pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute('UPDATE site_releases SET status = %s, reason = %s, gates = COALESCE(%s::jsonb, gates) '
                                "WHERE id = %s AND status IN ('PENDING', 'READY') RETURNING site_id",
                                (status, reason, None if gates is None else json.dumps(gates), release_id))
                    row = cur.fetchone()
                    if row is None:
                        raise RuntimeError(f'release {release_id} is already final')
                    cur.execute("UPDATE published_sites SET state = 'failed', updated_at = now() "
                                "WHERE id = %s AND state = 'draft'", (row[0],))
                    cur.execute('INSERT INTO site_events (site_id, kind, actor, release_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)',
                                (row[0], event, actor, release_id, json.dumps({'reason': reason, **(detail or {})})))
        self._run(run)

    # -- the live pointer ------------------------------------------------------------------------------------------
    def switch_live(self, site_id: str, release_id: str, *, expected_previous: str | None, actor: str) -> str:
        """One transaction: retire the current release, point the site at `release_id`, state 'published'. It asserts the
        pointer the caller read: any other pointer is 'conflict' and nothing changes."""
        def run():
            with self.pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute('SELECT state, live_release_id FROM published_sites WHERE id = %s FOR UPDATE', (site_id,))
                    state, current = cur.fetchone()
                    if state == 'suspended':
                        return SUSPENDED
                    if current != expected_previous:
                        return CONFLICT
                    cur.execute("SELECT status FROM site_releases WHERE id = %s AND site_id = %s", (release_id, site_id))
                    row = cur.fetchone()
                    if row is None or row[0] != 'READY':
                        raise RuntimeError(f'release {release_id} is not READY')
                    if current is not None:
                        cur.execute('UPDATE site_releases SET retired_at = now() WHERE id = %s', (current,))
                    cur.execute("UPDATE published_sites SET state = 'published', live_release_id = %s, updated_at = now() "
                                'WHERE id = %s', (release_id, site_id))
                    cur.execute('INSERT INTO site_events (site_id, kind, actor, release_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)',
                                (site_id, 'republished' if current else 'published', actor, release_id,
                                 json.dumps({'previous': current})))
                    return OK
        return self._run(run)

    def mark_live(self, release_id: str, live_check: dict) -> None:
        def run():
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute("UPDATE site_releases SET status = 'LIVE', went_live_at = now(), live_check = %s::jsonb "
                            "WHERE id = %s AND status = 'READY'", (json.dumps(live_check), release_id))
                if cur.rowcount != 1:
                    raise RuntimeError(f'release {release_id} is not READY')
        self._run(run)

    def revert_live(self, site_id: str, release_id: str, *, previous: str | None, prior_state: str, reason: str,
                    live_check: dict | None, actor: str) -> None:
        """The live check failed: the pointer goes back to what it was, the release is FAILED with the reason. The
        pointer is touched only if it still holds this release (a later publish is not undone)."""
        def run():
            with self.pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute('SELECT live_release_id FROM published_sites WHERE id = %s FOR UPDATE', (site_id,))
                    current = cur.fetchone()[0]
                    if current == release_id:
                        if previous is not None:
                            cur.execute('UPDATE site_releases SET retired_at = NULL WHERE id = %s', (previous,))
                            cur.execute("UPDATE published_sites SET state = 'published', live_release_id = %s, "
                                        'updated_at = now() WHERE id = %s', (previous, site_id))
                        else:
                            back = 'failed' if prior_state in ('draft', 'failed') else prior_state
                            cur.execute('UPDATE published_sites SET state = %s, live_release_id = NULL, updated_at = now() '
                                        'WHERE id = %s', (back, site_id))
                    cur.execute("UPDATE site_releases SET status = 'FAILED', reason = %s, live_check = %s::jsonb "
                                "WHERE id = %s AND status = 'READY'",
                                (reason, None if live_check is None else json.dumps(live_check), release_id))
                    cur.execute('INSERT INTO site_events (site_id, kind, actor, release_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)',
                                (site_id, 'publish_failed', actor, release_id, json.dumps({'reason': reason})))
        self._run(run)

    def unpublish(self, site_id: str, *, actor: str) -> str:
        """'ok' (it was live and now is not), 'not_live' (nothing to take down) or 'suspended'. The pointer is cleared and
        the release retired in one transaction; the name stays with the site."""
        def run():
            with self.pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute('SELECT state, live_release_id FROM published_sites WHERE id = %s FOR UPDATE', (site_id,))
                    state, current = cur.fetchone()
                    if state == 'suspended':
                        return SUSPENDED
                    if state != 'published' or current is None:
                        return 'not_live'
                    cur.execute('UPDATE site_releases SET retired_at = now() WHERE id = %s', (current,))
                    cur.execute("UPDATE published_sites SET state = 'unpublished', live_release_id = NULL, "
                                'updated_at = now() WHERE id = %s', (site_id,))
                    cur.execute('INSERT INTO site_events (site_id, kind, actor, release_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)',
                                (site_id, 'unpublished', actor, current, '{}'))
                    return OK
        return self._run(run)
