"""Michael 2026-11-15 ("מקביליות -- חיווי תור"), on real PostgreSQL: a queued build tells its customer how many jobs are
ahead of it on the single worker (builds and modifications share omni-builds, first in first out).

The reproduction is the only overlap of the last 30 days: bld_d87842fb was created at 05:53:18 on 2026-11-09 while
bld_5b2e8f58 ran (05:52:34-06:00:41) and waited 461 s with no word on screen. Times as stored in build_jobs.
Runs in intake-budget-pg (skipped elsewhere without M4D2_DATABASE_URL)."""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest import mock


def keep_the_workers_globals():
    """The worker leaves product_review's quarantine lookup pointing at its jobs pool; put it back after the run."""
    from omni_prod import product_review
    return mock.patch.object(product_review, '_QUARANTINE_HISTORY', None)


DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
RUNNING = ('bld_5b2e8f58bee941ed82af9525c6324c11', '2026-11-09T05:52:27.083Z')
WAITING = ('bld_d87842fb27cf47968207f6149a562088', '2026-11-09T05:53:18.451Z')
NOW = datetime(2026, 11, 9, 6, 0, tzinfo=timezone.utc)          # minutes after the build asked


class QueuePosition(unittest.TestCase):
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
        cls.dbname = f'qp_{uuid.uuid4().hex[:10]}'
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
        from omni_prod.job_repository import PostgresBuildRepository
        self.jobs = PostgresBuildRepository(self.pool)
        with self.pool.connection() as conn:
            conn.execute('DELETE FROM modification_requests')
            conn.execute('DELETE FROM build_requests')
            conn.execute('DELETE FROM credit_reservations')
            conn.execute('DELETE FROM build_jobs')
            conn.commit()

    def build(self, build_id, created, status, project='prj_a'):
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO build_jobs(id, project_id, version_id, status, created_at) VALUES (%s,%s,%s,%s,%s)',
                         (build_id, project, f'v_{build_id[-6:]}', status, created))
            conn.commit()

    def modification(self, created, status):
        vid = f'v_{uuid.uuid4().hex[:8]}'
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO project_versions(id, project_id, repository_sha256, message) VALUES (%s,'prj_b',%s,'m')",
                         (vid, '0' * 64))
            conn.execute('INSERT INTO modification_requests(id, project_id, user_id, source_version_id, '
                         'source_spec_version_id, followup, status, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                         (f'mod_{uuid.uuid4().hex[:8]}', 'prj_b', 'usr_b', vid, vid, 'x', status, created))
            conn.commit()

    def test_the_build_of_2026_11_09_had_one_job_ahead(self):
        self.build(RUNNING[0], RUNNING[1], 'running', project='prj_other')
        self.build(WAITING[0], WAITING[1], 'queued')
        self.assertEqual(self.jobs.queue_ahead(WAITING[0], internal_project_id='prj_a', now=NOW), 1)
        from tests.evidence_notice import notice
        notice('queue position', f'{WAITING[0][:12]} created while {RUNNING[0][:12]} ran: 1 job ahead')

    def test_next_in_line_is_zero_and_a_later_job_does_not_count(self):
        self.build(WAITING[0], WAITING[1], 'queued')
        self.build('bld_later', '2026-11-09T05:59:00Z', 'queued', project='prj_other')
        self.assertEqual(self.jobs.queue_ahead(WAITING[0], internal_project_id='prj_a', now=NOW), 0)

    def test_modifications_ahead_count_and_finished_jobs_do_not(self):
        self.build(WAITING[0], WAITING[1], 'queued')
        self.modification('2026-11-09T05:50:00Z', 'RUNNING')
        self.modification('2026-11-09T05:51:00Z', 'QUEUED')
        self.modification('2026-11-09T05:51:30Z', 'READY_FOR_REVIEW')          # waits for the customer, not the worker
        self.build('bld_done', '2026-11-09T05:40:00Z', 'ready', project='prj_other')
        self.build('bld_failed', '2026-11-09T05:41:00Z', 'failed', project='prj_other')
        self.assertEqual(self.jobs.queue_ahead(WAITING[0], internal_project_id='prj_a', now=NOW), 2)

    def test_an_abandoned_job_is_not_ahead_of_anyone(self):
        self.build(WAITING[0], WAITING[1], 'queued')
        # within 6 h of the build but more than 6 h before now: the window is counted from now
        self.build('bld_stranded', '2026-11-08T23:56:00Z', 'queued', project='prj_other')
        self.modification('2026-11-08T23:56:00Z', 'QUEUED')
        self.assertEqual(self.jobs.queue_ahead(WAITING[0], internal_project_id='prj_a', now=NOW), 0)
        self.build('bld_five_hours', '2026-11-09T01:00:00Z', 'queued', project='prj_other')
        self.assertEqual(self.jobs.queue_ahead(WAITING[0], internal_project_id='prj_a', now=NOW), 1)

    def test_an_abandoned_build_has_no_position(self):
        self.build(WAITING[0], WAITING[1], 'queued')
        later = NOW + timedelta(hours=7)
        self.assertIsNone(self.jobs.queue_ahead(WAITING[0], internal_project_id='prj_a', now=later))

    def test_a_running_build_has_no_position(self):
        self.build(RUNNING[0], RUNNING[1], 'running')
        self.assertIsNone(self.jobs.queue_ahead(RUNNING[0], internal_project_id='prj_a', now=NOW))

    def test_another_projects_build_is_not_readable(self):
        self.build(WAITING[0], WAITING[1], 'queued')
        with self.assertRaises(KeyError):
            self.jobs.queue_ahead(WAITING[0], internal_project_id='prj_intruder')

    def test_a_finished_build_stores_its_queue_wait_and_its_stages(self):
        """E13: the 461 s of 2026-11-09, through the real worker function, the real build repository and the real exporter."""
        from omni_prod import evidence_export
        from omni_prod.metrics import timing_report
        from tests.m5_worker_harness import ContractBuildHarness
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO build_jobs(id, project_id, version_id, status, phase, created_at, evidence_json) "
                         "VALUES ('bld_1','tenant_abc','v_1','queued','QUEUED', now() - interval '461 seconds', "
                         """'{"economics_quote": {"components": {"llm_maximum_usd": "0"}}}'::jsonb)""")
            conn.execute("INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, status) "
                         "VALUES ('bld_1','usr_1','tenant_abc',0,'RESERVED')")
            conn.execute("INSERT INTO build_requests(build_id, user_id, internal_project_id, prompt) "
                         "VALUES ('bld_1','usr_1','tenant_abc','Build a todo app')")
            conn.commit()
        harness = ContractBuildHarness()
        harness.workspace.commit.return_value.id = None      # no project_versions row in this test
        harness.jobs = self.jobs
        with keep_the_workers_globals():
            self.assertEqual(harness.run(), 'ready')
        with self.pool.connection() as conn:
            stored = conn.execute("SELECT evidence_json->'stage_timing' FROM build_jobs WHERE id = 'bld_1'").fetchone()[0]
            conn.rollback()
            exported = evidence_export.export(conn, 'bld_1', {})
            conn.rollback()
        self.assertEqual([s['stage'] for s in stored['stages']],
                         ['STARTING', 'PLANNING', 'ASSEMBLING', 'PREPARING', 'GENERATING', 'REVIEWING', 'VERIFYING', 'SAVING', 'SETTLING'])
        self.assertEqual(sum(s['ms'] for s in stored['stages']), stored['run_ms'])
        self.assertTrue(461_000 <= stored['queue_wait_ms'] < 471_000, stored)
        self.assertEqual(exported['stage_timing'], stored)
        self.assertEqual(timing_report([exported])['queue_wait']['median'], stored['queue_wait_ms'])
        from tests.evidence_notice import notice
        notice('build timing', f'{stored}')

    def run_requeued(self, *, attempts=0, evidence=None, preflight=None):
        """A queued build created 1000 s ago and first started 900 s ago, through the real worker; its stored timing."""
        from tests.m5_worker_harness import ContractBuildHarness
        kept = {'economics_quote': {'components': {'llm_maximum_usd': '0'}}, **(evidence or {})}
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO build_jobs(id, project_id, version_id, status, phase, created_at, started_at, "
                         "recovery_attempts, evidence_json) VALUES ('bld_1','tenant_abc','v_1','queued','RECOVERING', "
                         "now() - interval '1000 seconds', now() - interval '900 seconds', %s, %s::jsonb)",
                         (attempts, json.dumps(kept)))
            conn.execute("INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, status) "
                         "VALUES ('bld_1','usr_1','tenant_abc',0,'RESERVED')")
            conn.execute("INSERT INTO build_requests(build_id, user_id, internal_project_id, prompt) "
                         "VALUES ('bld_1','usr_1','tenant_abc','Build a todo app')")
            conn.commit()
        harness = ContractBuildHarness()
        harness.workspace.commit.return_value.id = None
        harness.jobs = self.jobs
        with keep_the_workers_globals(), contextlib.suppress(RuntimeError):
            harness.run(**({'preflight': preflight} if preflight else {}))
        with self.pool.connection() as conn:
            return conn.execute("SELECT evidence_json->'stage_timing' FROM build_jobs WHERE id = 'bld_1'").fetchone()[0]

    def test_the_first_wait_survives_a_recovery(self):
        stored = self.run_requeued(attempts=1)
        self.assertEqual(stored['queue_wait_ms'], 100_000)
        self.assertTrue(stored['partial'])

    def test_a_recovered_build_that_fails_in_preflight_is_stored_partial(self):
        def preflight():
            raise RuntimeError('no sandbox')

        self.assertTrue(self.run_requeued(attempts=1, preflight=preflight)['partial'])

    def test_a_continued_build_that_fails_in_preflight_is_stored_partial(self):
        def preflight():
            raise RuntimeError('no sandbox')

        stored = self.run_requeued(evidence={'resume_from': {'build_id': 'bld_0'}}, preflight=preflight)
        self.assertTrue(stored['partial'])

    def test_a_first_run_that_fails_in_preflight_is_not_partial(self):
        def preflight():
            raise RuntimeError('no sandbox')

        self.assertFalse(self.run_requeued(preflight=preflight)['partial'])


if __name__ == '__main__':
    unittest.main()
