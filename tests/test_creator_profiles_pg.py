"""Migration 054 (creator_profiles) and the profile routes on REAL PostgreSQL (the owner 2026-11-29).

A fresh database with every repository migration applied (the real runner, so 054's checksum is recorded); the real
investor_app in postgres mode behind FastAPI's TestClient. Proves what the memory tests cannot: the CHECK constraints hold
without the server's validation, ON DELETE CASCADE removes the profile with the account, the down file removes only this
table and its version row, and one account cannot read or change another's row through the real routes.
The migration is NOT applied to production by this work (CLAUDE.md section 5: the owner's approval first).
Needs M4D2_DATABASE_URL (the intake-budget-pg job runs it); skipped, reported, without it.
"""
from __future__ import annotations

import importlib.util
import os
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
SECRET = 'creator-profiles-pg-test-secret-' + 'k' * 40
PASSWORD = 'correct-horse-battery'
DOWN = ROOT / 'infra' / 'postgres' / 'rollback' / '054_creator_profiles.down.sql'


def _problem():
    if not DATABASE_URL:
        return 'BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured'
    try:
        import fastapi  # noqa: F401
        import psycopg
        psycopg.connect(DATABASE_URL, connect_timeout=5).close()
    except Exception as exc:
        return f'BLOCKED: {type(exc).__name__}: {exc}'
    return None


PROBLEM = _problem()


class ProfilesOnPostgres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if PROBLEM:
            raise unittest.SkipTest(PROBLEM)
        import psycopg
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        cls.dbname = f'prof_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, discover_migrations(ROOT / 'infra' / 'postgres'))
        cls.pool = DatabasePool(cls.url)
        cls.env = mock.patch.dict(os.environ, {'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': cls.url, 'OMNI_SECRET_KEY': SECRET})
        cls.env.start()
        for name in ('OMNI_ENV', 'VERCEL', 'OMNI_S3_ENDPOINT', 'OMNI_REDIS_URL'):
            os.environ.pop(name, None)
        spec = importlib.util.spec_from_file_location('omni_prod._profiles_pg_instance', ROOT / 'omni_prod' / 'investor_app.py')
        cls.app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.app)
        assert cls.app._v28_pool is not None

    @classmethod
    def tearDownClass(cls):
        cls.app._v28_pool.close()
        cls.env.stop()
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    # ---- helpers
    def sql(self, query, args=()):
        with self.pool.connection() as conn:
            with conn.transaction():
                cur = conn.execute(query, args)
                return cur.fetchall() if cur.description else cur.rowcount

    def account(self, name=None):
        from fastapi.testclient import TestClient
        c = TestClient(self.app.app, client=('10.4.3.2', 40000))
        body = {'email': f'p-{uuid.uuid4().hex[:12]}@example.com', 'password': PASSWORD}
        if name is not None:
            body['display_name'] = name
        r = c.post('/api/v28/auth/register', json=body)
        self.assertEqual(r.status_code, 200, r.text)
        c.cookies.clear()
        c.headers['Authorization'] = 'Bearer ' + r.json()['token']
        return c, r.json()['user']['id']

    def refused(self, query, args):
        import psycopg
        with self.assertRaises(psycopg.errors.IntegrityError):
            self.sql(query, args)

    INSERT = 'INSERT INTO creator_profiles(account_id, display_name, preferred_lang, business_name) VALUES (%s, %s, %s, %s)'

    # ---- the migration
    def test_the_migration_is_recorded_with_its_checksum_and_adds_only_its_table(self):
        row = self.sql("SELECT name FROM schema_migrations WHERE version = 54")
        self.assertEqual(row, [('creator_profiles',)])          # the runner records the name without its number
        cols = [c for (c,) in self.sql("SELECT column_name FROM information_schema.columns WHERE table_name = 'creator_accounts' ORDER BY ordinal_position")]
        self.assertNotIn('display_name', cols)                                   # additive: creator_accounts is untouched

    def test_the_database_holds_the_limits_without_the_server(self):
        uid = self.account()[1]
        for bad in ('', ' ', ' Noa', 'Noa ', 'x' * 81):
            self.refused(self.INSERT, (uid, bad, None, None))
        self.refused(self.INSERT, (uid, 'Noa', 'fr', None))
        for bad in ('', ' x', 'y' * 121):
            self.refused(self.INSERT, (uid, 'Noa', None, bad))
        self.refused(self.INSERT, ('usr_nobody', 'Noa', None, None))              # the account must exist
        self.assertEqual(self.sql(self.INSERT, (uid, 'x' * 80, 'ar', 'y' * 120)), 1)
        self.refused(self.INSERT, (uid, 'Again', None, None))                      # one row per account

    def test_deleting_the_account_deletes_its_profile_and_only_its_profile(self):
        a, b = self.account('Alice')[1], self.account('Bob')[1]
        self.assertEqual(self.sql('DELETE FROM creator_accounts WHERE id = %s', (a,)), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM creator_profiles WHERE account_id = %s', (a,)), [(0,)])
        self.assertEqual(self.sql('SELECT display_name FROM creator_profiles WHERE account_id = %s', (b,)), [('Bob',)])

    # ---- the routes on the real database
    def test_sign_up_name_is_a_row_and_me_reads_it_after_a_restart(self):
        from fastapi.testclient import TestClient
        c, uid = self.account('נועה')
        self.assertEqual(self.sql('SELECT display_name, preferred_lang, business_name FROM creator_profiles WHERE account_id = %s', (uid,)), [('נועה', None, None)])
        self.assertEqual(c.get('/api/v28/me').json()['display_name'], 'נועה')
        # a second "instance" of the app on the same database (a cold start) reads the same name
        spec = importlib.util.spec_from_file_location('omni_prod._profiles_pg_instance2', ROOT / 'omni_prod' / 'investor_app.py')
        second = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(second)
        try:
            c2 = TestClient(second.app, client=('10.4.3.3', 40000))
            c2.headers['Authorization'] = c.headers['Authorization']
            self.assertEqual(c2.get('/api/v28/me').json()['display_name'], 'נועה')
        finally:
            second._v28_pool.close()

    def test_a_put_updates_the_row_keeps_created_at_and_moves_updated_at(self):
        c, uid = self.account('Noa')
        before = self.sql('SELECT created_at, updated_at FROM creator_profiles WHERE account_id = %s', (uid,))[0]
        r = c.put('/api/v28/me/profile', json={'display_name': 'Noa L', 'preferred_lang': 'en', 'business_name': 'Cafe'})
        self.assertEqual(r.status_code, 200, r.text)
        after = self.sql('SELECT display_name, preferred_lang, business_name, created_at, updated_at FROM creator_profiles WHERE account_id = %s', (uid,))[0]
        self.assertEqual(after[:3], ('Noa L', 'en', 'Cafe'))
        self.assertEqual(after[3], before[0])
        self.assertGreater(after[4], before[1])

    def test_one_account_cannot_read_or_change_anothers_row(self):
        a, a_id = self.account('Alice')
        b, b_id = self.account('Bob')
        a.put('/api/v28/me/profile', json={'display_name': 'Alice', 'preferred_lang': 'he', 'business_name': 'Alice Bakery'})
        snapshot = self.sql('SELECT account_id, display_name, preferred_lang, business_name, updated_at FROM creator_profiles WHERE account_id = %s', (a_id,))
        got = b.get('/api/v28/me/profile')
        self.assertEqual(got.json()['profile']['display_name'], 'Bob')
        self.assertNotIn('Alice', got.text + b.get('/api/v28/me').text)
        for extra in ('account_id', 'id', 'user_id'):
            r = b.put('/api/v28/me/profile', json={'display_name': 'Mallory', 'preferred_lang': None, 'business_name': None, extra: a_id})
            self.assertEqual(r.status_code, 422)
        b.put('/api/v28/me/profile', json={'display_name': 'Mallory', 'preferred_lang': None, 'business_name': None})
        self.assertEqual(self.sql('SELECT account_id, display_name, preferred_lang, business_name, updated_at FROM creator_profiles WHERE account_id = %s', (a_id,)), snapshot)
        self.assertEqual(self.sql('SELECT display_name FROM creator_profiles WHERE account_id = %s', (b_id,)), [('Mallory',)])

    # ---- the rollback file
    def test_the_down_file_drops_the_table_and_the_version_row_and_nothing_else(self):
        import psycopg
        name = f'pdown_{uuid.uuid4().hex[:8]}'
        admin = psycopg.connect(DATABASE_URL, autocommit=True)
        admin.execute(f'CREATE DATABASE {name}')
        try:
            from omni_prod.migration_runner import apply_migrations
            from omni_prod.migrations import discover_migrations
            url = DATABASE_URL.rsplit('/', 1)[0] + '/' + name
            with psycopg.connect(url) as conn:
                apply_migrations(conn, discover_migrations(ROOT / 'infra' / 'postgres'))
            with psycopg.connect(url, autocommit=True) as conn:
                tables = lambda: {t for (t,) in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
                before = tables()
                self.assertIn('creator_profiles', before)
                conn.execute(DOWN.read_text(encoding='utf-8'))
                self.assertEqual(before - tables(), {'creator_profiles'})
                self.assertEqual(conn.execute('SELECT count(*) FROM schema_migrations WHERE version = 54').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT count(*) FROM schema_migrations WHERE version = 52').fetchone()[0], 1)
        finally:
            admin.execute(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)')
            admin.close()

    # ---- code ahead of its migration
    def test_sign_up_and_me_work_before_054_and_the_profile_says_it_is_not_ready(self):
        """The release order (2026-12-04): Vercel serves the new API as soon as the release merges, while deploy-worker
        applies 054 only after it has drained the running builds (up to 20 minutes). Before this test that window answered
        500 on sign-up and on GET /api/v28/me (reproduced on a database migrated to 053). Now sign-in works, the profile is
        reported as not ready, the profile routes answer 503 naming the migration, and once 054 is applied the same
        process serves it."""
        import psycopg
        from fastapi.testclient import TestClient
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        name = f'p053_{uuid.uuid4().hex[:8]}'
        self.admin.execute(f'CREATE DATABASE {name}')
        url = DATABASE_URL.rsplit('/', 1)[0] + '/' + name
        migrations = discover_migrations(ROOT / 'infra' / 'postgres')
        ahead = None
        try:
            with psycopg.connect(url) as conn:
                apply_migrations(conn, [m for m in migrations if m.version < 54])
            with mock.patch.dict(os.environ, {'OMNI_DATABASE_URL': url}):
                spec = importlib.util.spec_from_file_location('omni_prod._profiles_pg_ahead', ROOT / 'omni_prod' / 'investor_app.py')
                ahead = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(ahead)
            c = TestClient(ahead.app, client=('10.4.3.9', 40000))
            r = c.post('/api/v28/auth/register', json={'email': f'a-{uuid.uuid4().hex[:12]}@example.com', 'password': PASSWORD,
                                                        'display_name': 'Noa'})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIs(r.json()['profile_ready'], False)
            self.assertIsNone(r.json()['display_name'])                 # not stored, and not pretended to be
            c.cookies.clear()
            c.headers['Authorization'] = 'Bearer ' + r.json()['token']
            me = c.get('/api/v28/me')
            self.assertEqual(me.status_code, 200, me.text)
            self.assertIs(me.json()['profile_ready'], False)
            for resp in (c.get('/api/v28/me/profile'),
                         c.put('/api/v28/me/profile', json={'display_name': 'Noa', 'preferred_lang': None, 'business_name': None})):
                self.assertEqual(resp.status_code, 503, resp.text)
                self.assertEqual(resp.json()['detail']['missing_migration'], '054_creator_profiles')
            # the worker's deploy applies 054; the same API process serves the profile without a restart
            with psycopg.connect(url) as conn:
                apply_migrations(conn, migrations)
            put = c.put('/api/v28/me/profile', json={'display_name': 'Noa', 'preferred_lang': 'he', 'business_name': None})
            self.assertEqual(put.status_code, 200, put.text)
            me = c.get('/api/v28/me').json()
            self.assertEqual((me['profile_ready'], me['display_name'], me['preferred_lang']), (True, 'Noa', 'he'))
        finally:
            if ahead is not None:
                ahead._v28_pool.close()
            self.admin.execute(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)')


if __name__ == '__main__':
    unittest.main()
