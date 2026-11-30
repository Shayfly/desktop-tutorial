"""Warehouse 82: migration 052 and the claim rules on REAL PostgreSQL, in a schema of their own (CLAUDE.md section 3).
Skipped, reported, when PostgreSQL is unavailable (M4D2_DATABASE_URL); runs in intake-budget-pg."""
from __future__ import annotations

import contextlib
import os
import uuid
from pathlib import Path

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason='NOT_RUN: needs PostgreSQL (M4D2_DATABASE_URL)')

ROOT = Path(__file__).resolve().parent.parent
UP = ROOT / 'infra' / 'postgres' / '052_preview_build_queue.sql'
DOWN = ROOT / 'infra' / 'postgres' / 'rollback' / '052_preview_build_queue.down.sql'


class Pool:
    def __init__(self, conn):
        self.conn = conn

    @contextlib.contextmanager
    def connection(self):
        yield self.conn


@pytest.fixture()
def db():
    import psycopg
    name = f't052_{uuid.uuid4().hex[:10]}'
    conn = psycopg.connect(DATABASE_URL, autocommit=True)
    conn.execute(f'CREATE SCHEMA {name}')
    conn.execute(f'SET search_path = {name}')
    conn.execute('CREATE TABLE build_requests (build_id TEXT PRIMARY KEY)')
    conn.execute('CREATE TABLE schema_migrations (version INT PRIMARY KEY, name TEXT, checksum TEXT)')
    conn.execute(UP.read_text(encoding='utf-8'))
    for i in (1, 2, 3):
        conn.execute('INSERT INTO build_requests VALUES (%s)', (f'bld_{i}',))
    yield conn
    conn.execute('SET search_path = public')
    conn.execute(f'DROP SCHEMA {name} CASCADE')
    conn.close()


def enqueue(conn, *ids):
    from omni_prod import preview_build_queue as Q
    for i in ids:
        with conn.cursor() as cur:
            Q.enqueue(cur, i)


def test_a_build_is_claimed_once_in_order(db):
    from omni_prod import preview_build_queue as Q
    enqueue(db, 'bld_1', 'bld_2')
    enqueue(db, 'bld_1')                                           # a second enqueue is a no-op
    pool = Pool(db)
    assert Q.claim(pool, 'w1') == 'bld_1'
    assert Q.claim(pool, 'w2') == 'bld_2'
    assert Q.claim(pool, 'w3') is None


def test_an_expired_claim_is_taken_again_until_the_attempts_are_used(db):
    from omni_prod import preview_build_queue as Q
    enqueue(db, 'bld_1')
    pool = Pool(db)
    for n in range(3):
        assert Q.claim(pool, f'w{n}', lease_seconds=0, max_attempts=3) == 'bld_1'
    assert Q.claim(pool, 'w9', lease_seconds=0, max_attempts=3) is None
    assert db.execute("SELECT attempts FROM preview_build_queue").fetchone()[0] == 3
    assert Q.take_exhausted(pool, max_attempts=3) == ['bld_1']
    assert Q.take_exhausted(pool, max_attempts=3) == []             # only once


def test_finish_only_by_the_holder_and_never_claimed_again(db):
    from omni_prod import preview_build_queue as Q
    enqueue(db, 'bld_1')
    pool = Pool(db)
    assert Q.claim(pool, 'w1') == 'bld_1'
    assert Q.finish(pool, 'bld_1', 'intruder') is False
    assert Q.finish(pool, 'bld_1', 'w1') is True
    assert Q.claim(pool, 'w2', lease_seconds=0) is None


def test_a_row_needs_its_build_and_a_claim_has_both_halves(db):
    import psycopg
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("INSERT INTO preview_build_queue(build_id) VALUES ('nope')")
    enqueue(db, 'bld_1')
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE preview_build_queue SET claimed_by = 'w'")


def test_the_rollback_removes_it(db):
    db.execute(DOWN.read_text(encoding='utf-8'))
    assert db.execute("SELECT to_regclass('preview_build_queue')").fetchone()[0] is None
