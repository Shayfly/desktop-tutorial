"""Warehouse 156 on real PostgreSQL: the incident lives in build_jobs.evidence_json (no new table), a repeat failure finds
the issue number of the first one through the database, and two workers failing with one signature at the same moment
open ONE issue (the advisory lock). Runs in intake-budget-pg (skipped elsewhere without M4D2_DATABASE_URL)."""
from __future__ import annotations

import json
import os
import pathlib
import threading
import time
import unittest
import uuid

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
ENV = {'OMNI_BUILD_INCIDENTS': 'issue', 'OMNI_BUILD_INCIDENTS_SALT': 'pg-salt', 'OMNI_BUILD_INCIDENTS_GITHUB_TOKEN': 'tok', 'OMNI_BUILD_INCIDENTS_REPO': 'o/r'}


class IncidentsInBuildJobs(unittest.TestCase):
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
        cls.dbname = f'bi_{uuid.uuid4().hex[:10]}'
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

    def failed_build(self, message, *, status='FAILED', code='verification_failed', user='usr_real_customer_1'):
        bid = f'bld_{uuid.uuid4().hex[:12]}'
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO build_jobs(id, project_id, status, error_code, error_message, evidence_json, finished_at) "
                         "VALUES (%s,'prj_x',%s,%s,%s,%s::jsonb, now())",
                         (bid, status, code, message, json.dumps({'billing': 'released', 'keep': 1})))
            conn.execute("INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, status) "
                         "VALUES (%s,%s,'prj_x',0,'RELEASED')", (bid, user))
            conn.execute("INSERT INTO build_requests(build_id, user_id, internal_project_id, prompt) VALUES (%s,%s,'prj_x',%s)",
                         (bid, user, 'a customer brief that must never be read'))
        return bid

    def evidence(self, bid):
        with self.pool.connection() as conn:
            value = conn.execute('SELECT evidence_json FROM build_jobs WHERE id=%s', (bid,)).fetchone()[0]
        return value if isinstance(value, dict) else json.loads(value)

    def test_record_is_merged_into_the_evidence_and_a_repeat_comments_on_the_first_issue(self):
        from omni_prod import build_incidents
        from omni_prod.build_incidents import PostgresIncidentStore, report_failed_build
        build_incidents._VISIBILITY.clear()
        calls = []

        def transport(method, url, token, payload):
            if method == 'GET':
                return 200, ({'private': True} if url.endswith('/o/r') else {'state': 'open'})
            calls.append(url.rsplit('/', 1)[-1])
            return 201, {'number': 77}

        first = self.failed_build('preview crashed after 12 ms (bld_aaaa1111)')
        again = self.failed_build('preview crashed after 9 ms (bld_bbbb2222)', user='usr_real_customer_2')
        ready = self.failed_build('x', status='READY')
        store = PostgresIncidentStore(self.pool)
        a = report_failed_build(first, store, env=ENV, transport=transport)
        b = report_failed_build(again, store, env=ENV, transport=transport)
        self.assertIsNone(report_failed_build(ready, store, env=ENV, transport=transport))
        self.assertEqual(calls, ['issues', 'comments'])
        stored = self.evidence(first)
        self.assertEqual(stored['build_incident'], a)
        self.assertEqual((stored['billing'], stored['keep']), ('released', 1))        # the other evidence is untouched
        self.assertEqual(self.evidence(again)['build_incident']['issue'], {'state': 'commented', 'number': 77, 'repo': 'o/r'})
        self.assertNotIn('build_incident', self.evidence(ready))
        self.assertNotIn('a customer brief', json.dumps(a) + json.dumps(b))
        self.assertNotIn('usr_real_customer', json.dumps(a))
        self.assertIsNone(report_failed_build(first, store, env=ENV, transport=transport))   # a re-run adds nothing
        self.assertEqual(len(calls), 2)

    def test_two_workers_failing_the_same_way_at_once_open_one_issue(self):
        from omni_prod import build_incidents
        from omni_prod.build_incidents import PostgresIncidentStore, report_failed_build
        build_incidents._VISIBILITY.clear()
        calls = []

        def slow(method, url, token, payload):
            if method == 'GET':
                return 200, ({'private': True} if url.endswith('/o/r') else {'state': 'open'})
            time.sleep(0.4)                       # the window in which a second worker would also see "no issue yet"
            calls.append(url.rsplit('/', 1)[-1])
            return 201, {'number': 5}

        builds = [self.failed_build('the same crash at 100 ms') for _ in range(2)]
        threads = [threading.Thread(target=report_failed_build, args=(b, PostgresIncidentStore(self.pool)),
                                    kwargs={'env': ENV, 'transport': slow}) for b in builds]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(calls), ['comments', 'issues'])

    def test_the_hourly_cap_counts_new_issues_in_the_database(self):
        from omni_prod import build_incidents
        from omni_prod.build_incidents import PostgresIncidentStore, report_failed_build
        build_incidents._VISIBILITY.clear()
        env = {**ENV, 'OMNI_BUILD_INCIDENTS_MAX_ISSUES_PER_HOUR': '1'}
        posts = []

        def transport(method, url, token, payload):
            if method == 'GET':
                return 200, {'private': True}
            posts.append(url)
            return 201, {'number': 9}

        with self.pool.connection() as conn:                       # nothing opened by the other tests counts here
            conn.execute("UPDATE build_jobs SET evidence_json = evidence_json - 'build_incident'")
        a, b = self.failed_build('first distinct cap failure'), self.failed_build('second distinct cap failure')
        store = PostgresIncidentStore(self.pool)
        self.assertEqual(report_failed_build(a, store, env=env, transport=transport)['issue']['state'], 'opened')
        self.assertEqual(report_failed_build(b, store, env=env, transport=transport)['issue']['state'], 'not_opened')
        self.assertEqual(len(posts), 1)


if __name__ == '__main__':
    unittest.main()
