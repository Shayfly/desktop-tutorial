"""Warehouse 131: migration 050 (published_sites) and its down file, applied in a schema of their own on REAL PostgreSQL, so the
constraints that hold the acceptance conditions are tested on the file as it is (a mutated copy of the file is what the negative
controls run). The migration is NOT applied to production by this work (CLAUDE.md section 5: the owner's approval first).
Skipped, reported, when PostgreSQL is unavailable (M4D2_DATABASE_URL)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason='needs PostgreSQL (M4D2_DATABASE_URL)')

ROOT = Path(__file__).resolve().parent.parent
UP = ROOT / 'infra' / 'postgres' / '050_published_sites.sql'
DOWN = ROOT / 'infra' / 'postgres' / 'rollback' / '050_published_sites.down.sql'


@pytest.fixture()
def schema():
    import psycopg
    name = f't050_{uuid.uuid4().hex[:10]}'
    conn = psycopg.connect(DATABASE_URL, autocommit=True)
    conn.execute(f'CREATE SCHEMA {name}')
    conn.execute(f'SET search_path = {name}')
    conn.execute(UP.read_text(encoding='utf-8'))
    yield conn
    conn.execute('SET search_path = public')
    conn.execute(f'DROP SCHEMA {name} CASCADE')
    conn.close()


def _site(conn, name='shop-one', project='p1', state='draft', live=None):
    sid = f'site_{uuid.uuid4().hex[:24]}'
    conn.execute('INSERT INTO published_sites (id, project_id, account_id, name, state, live_release_id) '
                 'VALUES (%s, %s, %s, %s, %s, %s)', (sid, project, 'a', name, state, live))
    return sid


def _refused(fn):
    import psycopg
    with pytest.raises(psycopg.errors.IntegrityError):
        fn()


def test_the_database_holds_the_name_one_site_per_project_and_the_name_rules(schema):
    _site(schema)
    _refused(lambda: _site(schema, name='shop-one', project='p2'))                  # the name is unique in the database
    _refused(lambda: _site(schema, name='shop-two', project='p1'))                  # one site per project
    for i, bad in enumerate(('ab', 'A-bc', 'a--b', '-abc', 'abc-', '1abc', 'x' * 41, 'שלום')):
        _refused(lambda bad=bad, i=i: _site(schema, name=bad, project=f'q{i}'))


def test_the_database_refuses_a_published_site_without_a_release_and_a_release_on_a_site_that_is_not_published(schema):
    _refused(lambda: _site(schema, name='shop-a', project='pa', state='published'))
    _refused(lambda: _site(schema, name='shop-b', project='pb', state='unpublished', live='rel_' + 'a' * 24))
    _refused(lambda: _site(schema, name='shop-c', project='pc', state='nonsense'))


def test_the_database_refuses_a_release_that_is_live_or_ready_without_its_proof(schema):
    sid = _site(schema, name='shop-d', project='pd')

    def release(status, manifest_key=None, manifest_sha256=None, live_check=None, went_live_at=None, reason=None):
        schema.execute('INSERT INTO site_releases (id, site_id, version_id, repository_sha256, status, requested_by, '
                       'idempotency_key, manifest_key, manifest_sha256, live_check, went_live_at, reason) '
                       "VALUES (%s, %s, 'v', %s, %s, 'u', %s, %s, %s, %s::jsonb, %s, %s)",
                       (f'rel_{uuid.uuid4().hex[:24]}', sid, 'a' * 64, status, uuid.uuid4().hex, manifest_key,
                        manifest_sha256, live_check, went_live_at, reason))
    _refused(lambda: release('READY'))                                               # no manifest
    _refused(lambda: release('LIVE', manifest_key='k', manifest_sha256='b' * 64))    # never read back from the address
    _refused(lambda: release('FAILED'))                                              # a failure without a reason
    _refused(lambda: release('SOMETHING'))
    release('READY', manifest_key='k', manifest_sha256='b' * 64)
    release('FAILED', reason='why')


def test_the_reserved_names_are_in_the_database_and_the_down_file_undoes_what_the_up_file_made(schema):
    kinds = dict(schema.execute('SELECT name, kind FROM site_reserved_names').fetchall())
    assert kinds['admin'] == 'exact' and kinds['prv-'] == 'prefix' and kinds['148ai'] == 'contains' and len(kinds) >= 28
    schema.execute(DOWN.read_text(encoding='utf-8').replace('DELETE FROM schema_migrations WHERE version = 50;', ''))
    left = schema.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema() "
                          "AND table_name IN ('published_sites', 'site_releases', 'site_events', 'site_reserved_names')").fetchone()[0]
    assert left == 0
    schema.execute(UP.read_text(encoding='utf-8'))                                   # and up again: the pair is a round trip
    assert schema.execute('SELECT count(*) FROM site_reserved_names').fetchone()[0] >= 28
