"""Warehouse 82 (the owner 2026-11-29): the build queue of a Preview, in a table of the preview's own database branch.

A Preview has no Redis. Before this, its build was closed at once as `preview_no_build_queue`. With
OMNI_PREVIEW_TABLE_QUEUE=on the API writes a row to `preview_build_queue` in the same transaction as the build, and
`omni_prod.preview_queue_worker` claims rows and runs them. Production never uses it: `uses_table_queue` is true only on
VERCEL_ENV=preview with no OMNI_REDIS_URL. An unknown flag value raises (CLAUDE.md section 3: no silent defaults).
"""
from __future__ import annotations

import os

FLAG = 'OMNI_PREVIEW_TABLE_QUEUE'
DEFAULT_LEASE_SECONDS = 1800        # a Preview's table queue: outlives a build's 1020 s stop and 1200 s queue limit
# (queueing.BUILD_*). The owner's staged builds (queueing.OWNER_BUILD_*, up to 5400 s) are not given a longer lease here:
# a Preview runs without OMNI_STAGE_ROUTING=owner, so no build of a Preview is staged (review of #720, B nit).
DEFAULT_MAX_ATTEMPTS = 3


def flag_value(env=None) -> str:
    """'on' | 'off'. Anything else raises ValueError."""
    env = os.environ if env is None else env
    raw = (env.get(FLAG) or '').strip().lower()
    if raw in ('', 'off'):
        return 'off'
    if raw == 'on':
        return 'on'
    raise ValueError(f'{FLAG}={raw!r} is not recognised (use on or off)')


def uses_table_queue(env=None) -> bool:
    env = os.environ if env is None else env
    if env.get('VERCEL_ENV') != 'preview' or (env.get('OMNI_REDIS_URL') or '').strip():
        return False
    return flag_value(env) == 'on'


def enqueue(cur, build_id: str) -> None:
    """Inside the caller's transaction (the build, its reservation and this row commit together). Idempotent."""
    cur.execute('INSERT INTO preview_build_queue(build_id) VALUES (%s) ON CONFLICT (build_id) DO NOTHING', (build_id,))


def claim(pool, worker_id: str, *, lease_seconds: int = DEFAULT_LEASE_SECONDS,
          max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> str | None:
    """One open row whose claim is free or expired and whose attempts are not used up; None if there is none."""
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT build_id FROM preview_build_queue
                    WHERE finished_at IS NULL AND attempts < %s
                      AND (claimed_by IS NULL OR claim_expires_at < now())
                    ORDER BY enqueued_at
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                    """, (int(max_attempts),))
                row = cur.fetchone()
                if not row:
                    return None
                cur.execute(
                    "UPDATE preview_build_queue SET claimed_by = %s, claim_expires_at = now() + make_interval(secs => %s), "
                    "attempts = attempts + 1 WHERE build_id = %s", (worker_id, int(lease_seconds), row[0]))
                return row[0]


def finish(pool, build_id: str, worker_id: str) -> bool:
    """Marks the row done, only for the worker that holds the claim."""
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("UPDATE preview_build_queue SET finished_at = now() "
                            "WHERE build_id = %s AND claimed_by = %s AND finished_at IS NULL", (build_id, worker_id))
                return bool(cur.rowcount)


def take_exhausted(pool, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> list[str]:
    """Rows that used every attempt and whose last claim expired. They are marked finished here; the caller closes the
    build (a row never stays open without an owner)."""
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE preview_build_queue SET finished_at = now() "
                    "WHERE finished_at IS NULL AND attempts >= %s AND claim_expires_at < now() RETURNING build_id",
                    (int(max_attempts),))
                return [r[0] for r in cur.fetchall()]
