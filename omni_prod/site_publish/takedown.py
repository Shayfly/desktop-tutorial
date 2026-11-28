"""Take a customer's site offline when its project or its account is deleted (review 2026-11-28, finding 1).

Called by the lifecycle code (project_lifecycle.PostgresProjectLifecycleRepository.soft_delete, identity_lifecycle's
set_account_status) INSIDE the transaction that records the deletion, on that transaction's cursor: either both happen or
neither. It is the first of two guards; the second is that the public app refuses to serve a site whose project or account is
deleted (store.site_for_serving), so a missed hook, a restore from a backup or a failed commit never leaves a deleted
customer's page public.

A database without migration 051 has no site tables: the check `to_regclass` makes this a no-op there (the lifecycle code runs
on every database, 051 or not). The release is retired and the pointer cleared exactly like an unpublish, and the name stays
with the site (nobody else can take a deleted customer's address)."""
from __future__ import annotations

import json

ACCOUNT_GONE = ('DELETION_PENDING', 'DELETED')


def _has_tables(cur) -> bool:
    cur.execute("SELECT to_regclass('published_sites') IS NOT NULL")
    return bool(cur.fetchone()[0])


def _offline(cur, where: str, params: tuple, actor: str, reason: str) -> int:
    cur.execute(f"SELECT id, live_release_id FROM published_sites WHERE state = 'published' AND {where} FOR UPDATE", params)
    rows = cur.fetchall()
    for site_id, release_id in rows:
        cur.execute('UPDATE site_releases SET retired_at = now() WHERE id = %s', (release_id,))
        cur.execute("UPDATE published_sites SET state = 'unpublished', live_release_id = NULL, updated_at = now() WHERE id = %s",
                    (site_id,))
        cur.execute('INSERT INTO site_events (site_id, kind, actor, release_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)',
                    (site_id, 'unpublished', actor, release_id, json.dumps({'reason': reason})))
    return len(rows)


def for_project(cur, owner_project_id: str) -> int:
    """The sites of this project (public id 'prj_...') that were live are now down. Returns how many."""
    if not _has_tables(cur):
        return 0
    return _offline(cur, 'owner_project_id = %s', (owner_project_id,), 'system:project_deleted', 'project_deleted')


def for_account(cur, account_id: str, status: str) -> int:
    """If `status` is one of ACCOUNT_GONE, the account's live sites are now down; any other status changes nothing."""
    if status not in ACCOUNT_GONE or not _has_tables(cur):
        return 0
    return _offline(cur, 'account_id = %s', (account_id,), 'system:account_deleted', 'account_' + status.lower())
