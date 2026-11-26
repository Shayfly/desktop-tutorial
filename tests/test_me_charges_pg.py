"""The settings screen's "recent charges" and account routes on real PostgreSQL (the owner, 2026-11-26): two real accounts,
registered through the routes on the durable identity store, each with a project and credit reservations; each sees its
own charges only, the internal QA budget is left out, and the account routes act on the caller alone.
Runs in intake-budget-pg (skipped elsewhere without M4D2_DATABASE_URL); the memory-mode tests are in
tests/test_me_settings_routes.py."""
from __future__ import annotations

import os
import pathlib
import unittest
import uuid
from unittest.mock import patch

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
SECRET = 'me-charges-pg-secret-' + 'y' * 40


class ChargesAndAccountRoutesOnPostgres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DATABASE_URL:
            raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
        import psycopg
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        root = pathlib.Path(__file__).resolve().parents[1]
        cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        cls.dbname = f'mch_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, discover_migrations(root / 'infra' / 'postgres'))
        cls.pool = DatabasePool(cls.url)

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    def setUp(self):
        from fastapi.testclient import TestClient
        import omni_prod.investor_app as appmod
        from omni_prod.creator_accounts import PostgresAccountService
        self.app = appmod
        self.accounts = PostgresAccountService(token_secret=SECRET, pool=self.pool)
        self.patches = [patch.object(appmod._v28, 'accounts', self.accounts), patch.object(appmod, '_v28_pool', self.pool)]
        for p in self.patches:
            p.start()
        self.client = TestClient(appmod.app)
        tag = uuid.uuid4().hex[:8]
        self.a = self.register(f'a-{tag}@example.test', 'pg-account-a-pass')
        self.b = self.register(f'b-{tag}@example.test', 'pg-account-b-pass')

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def register(self, email, password):
        r = self.client.post('/api/v28/auth/register', json={'email': email, 'password': password})
        self.assertEqual(r.status_code, 200, r.text)
        return {'token': r.json()['token'], 'email': email, 'password': password}

    def call(self, method, path, who, **kw):
        return self.client.request(method, path, headers={'Authorization': f"Bearer {who['token']}"}, **kw)

    def reserve(self, who, project_id, build_id, credits, status, funding='customer_plan', at='2026-11-26T08:00:00Z'):
        me = self.call('GET', '/api/v28/me', who).json()
        key = self.accounts.internal_project_key(owner_id=me['id'], project_id=project_id)
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, status, "
                                "funding_source, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                (build_id, me['id'], key, credits, status, funding, at))

    def test_each_account_sees_its_own_charges_without_the_internal_budget(self):
        pa = self.call('POST', '/api/v28/projects', self.a, json={'title': 'Bakery of A'}).json()['id']
        pb = self.call('POST', '/api/v28/projects', self.b, json={'title': 'Garage of B'}).json()['id']
        tag = uuid.uuid4().hex[:6]
        self.reserve(self.a, pa, f'bld_a1_{tag}', 40, 'SETTLED', at='2026-11-26T07:00:00Z')
        self.reserve(self.a, pa, f'bld_a2_{tag}', 25, 'RELEASED', at='2026-11-26T09:00:00Z')
        self.reserve(self.a, pa, f'bld_aq_{tag}', 99, 'SETTLED', funding='internal_qa')
        self.reserve(self.b, pb, f'bld_b1_{tag}', 60, 'RESERVED')
        ra = self.call('GET', '/api/v28/me/charges', self.a)
        self.assertEqual(ra.status_code, 200, ra.text)
        rows = ra.json()['charges']
        self.assertEqual([r['build_id'] for r in rows], [f'bld_a2_{tag}', f'bld_a1_{tag}'], 'newest first, no internal QA')
        self.assertEqual({(r['project_id'], r['project_title']) for r in rows}, {(pa, 'Bakery of A')})
        self.assertNotIn('bld_b1', ra.text)
        self.assertNotIn('Garage of B', ra.text)
        rb = self.call('GET', '/api/v28/me/charges', self.b).json()['charges']
        self.assertEqual([(r['build_id'], r['credits'], r['status']) for r in rb], [(f'bld_b1_{tag}', 60, 'RESERVED')])

    def test_archived_projects_are_exported_marked_and_their_charges_keep_their_names(self):
        pa = self.call('POST', '/api/v28/projects', self.a, json={'title': 'Old shop of A'}).json()['id']
        live = self.call('POST', '/api/v28/projects', self.a, json={'title': 'New shop of A'}).json()['id']
        tag = uuid.uuid4().hex[:6]
        self.reserve(self.a, pa, f'bld_old_{tag}', 30, 'SETTLED')
        r = self.call('POST', f'/api/v28/projects/{pa}/archive', self.a)
        self.assertEqual(r.status_code, 200, r.text)
        projects = {p['id']: p for p in self.call('GET', '/api/v28/me/export', self.a).json()['projects']}
        self.assertEqual((projects[pa]['title'], projects[pa]['archived']), ('Old shop of A', True))
        self.assertEqual(projects[live]['archived'], False)
        rows = self.call('GET', '/api/v28/me/charges', self.a).json()['charges']
        self.assertEqual([(c['build_id'], c['project_title']) for c in rows], [(f'bld_old_{tag}', 'Old shop of A')])

    def test_the_charges_limit_is_held_between_1_and_50(self):
        pa = self.call('POST', '/api/v28/projects', self.a, json={'title': 'Busy shop'}).json()['id']
        tag = uuid.uuid4().hex[:6]
        for i in range(55):
            self.reserve(self.a, pa, f'bld_{i}_{tag}', 1, 'SETTLED', at=f'2026-11-26T08:{i:02d}:00Z')
        count = lambda q: len(self.call('GET', f'/api/v28/me/charges?limit={q}', self.a).json()['charges'])
        self.assertEqual(count(1000), 50)
        self.assertEqual(count(0), 1)
        self.assertEqual(count(-5), 1)
        self.assertEqual(count(7), 7)

    def test_the_account_routes_act_on_the_caller_alone(self):
        login = lambda who: self.client.post('/api/v28/auth/login', json={'email': who['email'], 'password': who['password']})
        second_a = {'token': login(self.a).json()['token']}
        r = self.call('POST', '/api/v28/me/sessions/revoke-others', self.a)
        self.assertEqual(r.json(), {'revoked': 1})
        self.assertEqual(self.call('GET', '/api/v28/me', second_a).status_code, 401)
        self.assertEqual(self.call('GET', '/api/v28/me', self.a).status_code, 200)
        self.assertEqual(self.call('GET', '/api/v28/me', self.b).status_code, 200)
        d = self.call('POST', '/api/v28/me/deletion-request', self.a)
        self.assertEqual(d.status_code, 202, d.text)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT request_type, status FROM creator_privacy_requests WHERE id=%s', (d.json()['request_id'],))
                self.assertEqual(cur.fetchone(), ('ACCOUNT_DELETION', 'REQUESTED'))
                cur.execute('SELECT account_status FROM creator_accounts WHERE email=%s', (self.a['email'],))
                self.assertNotEqual(cur.fetchone()[0], 'DELETION_PENDING', 'the request is only recorded')
        again = self.call('POST', '/api/v28/me/deletion-request', self.a)
        self.assertEqual(again.json()['request_id'], d.json()['request_id'], 'a repeat returns the open request')
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM creator_privacy_requests WHERE user_id=(SELECT id FROM creator_accounts WHERE email=%s)", (self.a['email'],))
                self.assertEqual(cur.fetchone()[0], 1)
        self.assertEqual(login(self.a).status_code, 200, 'the account still signs in')
        # the owner, 2026-11-26: 90 days, then the maintenance loop's processor; a cancel on the real table
        from datetime import datetime, timedelta
        from omni_prod.identity_lifecycle import PostgresIdentityRepository, process_due_account_deletions
        repo = PostgresIdentityRepository(self.pool)
        rb = self.call('POST', '/api/v28/me/deletion-request', self.b).json()
        self.assertEqual(self.call('POST', '/api/v28/me/deletion-request/cancel', self.a).json(), {'cancelled': True})
        ra = self.call('POST', '/api/v28/me/deletion-request', self.a).json()
        requested = datetime.fromisoformat(ra['requested_at'])
        self.assertEqual(datetime.fromisoformat(ra['scheduled_for']) - requested, timedelta(days=90))
        self.assertEqual(self.call('POST', '/api/v28/me/deletion-request/cancel', self.b).json(), {'cancelled': True})
        logs = []
        self.assertEqual(process_due_account_deletions(repo, now=requested + timedelta(days=89), log=logs.append), [])
        done = process_due_account_deletions(repo, now=requested + timedelta(days=91), log=logs.append)
        me_a = self.call('GET', '/api/v28/me', self.b)   # B is still in
        self.assertEqual(me_a.status_code, 200)
        self.assertEqual(len(done), 1)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT account_status FROM creator_accounts WHERE id=%s', (done[0],))
                self.assertEqual(cur.fetchone()[0], 'DELETION_PENDING')
                cur.execute('SELECT status FROM creator_privacy_requests WHERE id=%s', (ra['request_id'],))
                self.assertEqual(cur.fetchone()[0], 'COMPLETED')
                cur.execute('SELECT status FROM creator_privacy_requests WHERE id=%s', (rb['request_id'],))
                self.assertEqual(cur.fetchone()[0], 'REJECTED')
        self.assertEqual(login(self.a).status_code, 401, 'A is closed after the date')


if __name__ == '__main__':
    unittest.main()
