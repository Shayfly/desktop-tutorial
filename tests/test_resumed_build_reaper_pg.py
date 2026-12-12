"""Review of #720 (reviewer B, should-fix 1): a RESUMED build was reaped while it was still working.

started_at survives a resume (job_repository.transition: COALESCE(started_at, NOW())), the janitor's age limit aged from it
(maintenance.stale_builds_with_limits), and the resumed run had a fresh BuildControl, a fresh queue timeout and a fresh
heartbeat. reap_build failed the build as worker_lost and released its reservation, and the worker's next heartbeat
(PostgresBuildRepository.checkpoint) checked only the epoch, not the status, so the worker kept spending.

Real path: a real Postgres with the repository's migrations (M4D2_DATABASE_URL, the intake-budget-pg job), the real
stale_builds_with_limits SQL, reap_build, PostgresBuildRepository.checkpoint and BuildControl.checkpoint.
Mutations: tests/negative_controls/resumed_build_reaper.json.
"""
from __future__ import annotations

import os
import unittest
import uuid
from unittest.mock import MagicMock

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', 'postgresql://postgres:m4d2pass@127.0.0.1:5432/m4d2_test')
OWNER = 'usr_GCWlMxENgr9vpwph'


def _skip():
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as c:
            if c.execute("SELECT 1 FROM information_schema.columns WHERE table_name='build_jobs' "
                         "AND column_name='recovery_attempts'").fetchone() is None:
                return 'schema through 033 not applied'
    except Exception as exc:
        return f'no live Postgres: {exc}'
    return None


_SKIP = _skip()


@unittest.skipIf(_SKIP, _SKIP)
class AResumedBuildIsNotReapedWhileItWorks(unittest.TestCase):
    def setUp(self):
        from omni_prod.db import DatabasePool
        from omni_prod.job_repository import PostgresBuildRepository
        self.pool = DatabasePool(DATABASE_URL)
        self.jobs = PostgresBuildRepository(self.pool)
        self.created = []

    def tearDown(self):
        # the janitor reads at most 50 stale rows, ordered by id: these rows leave the running set, and their ids sort
        # before every 'bld_' id, so rows other tests left in a shared database never push them out of that window
        with self.pool.connection() as c:
            c.execute("UPDATE build_jobs SET status = 'failed' WHERE id = ANY(%s) AND status = 'running'", (self.created,))
        getattr(self.pool, 'close', lambda: None)()

    def _build(self, user_id: str, *, started: str, heartbeat: str | None, attempts: int = 0) -> str:
        bid = f'0reaper_{uuid.uuid4().hex[:16]}'
        self.created.append(bid)
        with self.pool.connection() as c:
            with c.transaction():
                c.execute("INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, status) "
                          "VALUES (%s, %s, 'p', 0, 'RESERVED')", (bid, user_id))
                c.execute("INSERT INTO build_requests(build_id, user_id, internal_project_id, prompt) "
                          "VALUES (%s, %s, 'p', 'x')", (bid, user_id))
                c.execute("INSERT INTO build_jobs(id, project_id, status, started_at, heartbeat_at, recovery_attempts) "
                          "VALUES (%s, 'p', 'running', now() - %s::interval, "
                          "CASE WHEN %s::text IS NULL THEN NULL ELSE now() - %s::interval END, %s)",
                          (bid, started, heartbeat, heartbeat, attempts))
        return bid

    def _stale(self, minutes=45) -> dict:
        from omni_prod import maintenance
        return dict(maintenance.stale_builds_with_limits(self.pool, minutes))

    def test_a_resumed_owner_build_with_a_fresh_heartbeat_is_not_reaped(self):
        bid = self._build(OWNER, started='2 hours', heartbeat='1 minute', attempts=1)
        self.assertNotIn(bid, self._stale())

    def test_a_resumed_customer_build_with_a_fresh_heartbeat_is_not_reaped(self):
        bid = self._build('usr_customer', started='50 minutes', heartbeat='1 minute', attempts=1)
        self.assertNotIn(bid, self._stale())

    def test_a_build_whose_worker_went_silent_is_still_reaped_at_its_limit(self):
        from omni_prod.queueing import OWNER_STALE_BUILD_MINUTES
        owner = self._build(OWNER, started='3 hours', heartbeat='2 hours')
        customer = self._build('usr_customer', started='2 hours', heartbeat='50 minutes')
        never = self._build('usr_customer', started='2 hours', heartbeat=None)
        stale = self._stale()
        self.assertEqual((stale.get(owner), stale.get(customer), stale.get(never)), (OWNER_STALE_BUILD_MINUTES, 45, 45))

    def test_the_owners_hour_long_build_is_not_reaped_where_a_customers_is(self):
        """Review of #720 (A, S3): the owner's branch of the WHERE clause on a real database. One hour with no heartbeat
        (a long stream): his limit is 105 minutes, a customer's 45."""
        owner = self._build(OWNER, started='60 minutes', heartbeat='60 minutes')
        customer = self._build('usr_customer', started='60 minutes', heartbeat='60 minutes')
        stale = self._stale()
        self.assertNotIn(owner, stale)
        self.assertEqual(stale.get(customer), 45)

    def test_an_operator_limit_above_the_owners_never_shortens_his(self):
        owner = self._build(OWNER, started='150 minutes', heartbeat='150 minutes')
        self.assertNotIn(owner, self._stale(minutes=200))
        self.assertEqual(self._stale(minutes=120).get(owner), 120)

    def test_the_worker_of_a_build_that_is_no_longer_running_is_stopped(self):
        from omni_prod import maintenance
        from omni_prod.build_control import BuildControl
        from omni_prod.job_repository import StaleWorker
        for epoch in (None, 0):
            bid = self._build('usr_customer', started='2 hours', heartbeat=None)
            if epoch is not None:
                self.jobs.fence(bid, epoch)
            self.assertTrue(maintenance.reap_build(self.jobs, MagicMock(), bid, 45))
            with self.assertRaises(StaleWorker):
                BuildControl(self.jobs, bid).checkpoint()

    def test_a_running_build_still_takes_its_heartbeat(self):
        bid = self._build('usr_customer', started='1 minute', heartbeat=None)
        self.assertFalse(self.jobs.checkpoint(bid))
        with self.pool.connection() as c:
            self.assertIsNotNone(c.execute("SELECT heartbeat_at FROM build_jobs WHERE id=%s", (bid,)).fetchone()[0])

    def test_a_long_stream_keeps_the_owners_working_build_off_the_lost_list(self):
        """Review of #720 (A, N2; reviewer B's probe): during one long model step there is no step boundary, so no
        checkpoint heartbeat. An owner build whose heartbeat is 20 minutes old was requeued by recover_lost_running
        (15 minutes) while it worked. Its stream's progress now refreshes the heartbeat once a minute."""
        from omni_prod import maintenance
        from omni_prod.build_control import BuildControl
        from omni_prod.queueing import OWNER_BUILD_HEARTBEAT_SECONDS
        bid = self._build(OWNER, started='25 minutes', heartbeat='20 minutes')
        now = [0.0]
        control = BuildControl.owner_staged(self.jobs, bid, clock=lambda: now[0])
        for _ in range(3):                    # pings of one model step, a minute apart
            now[0] += OWNER_BUILD_HEARTBEAT_SECONDS
            control.progress()
        with self.pool.connection() as c:
            fresh = c.execute("SELECT heartbeat_at > now() - interval '1 minute' FROM build_jobs WHERE id=%s",
                              (bid,)).fetchone()[0]
        self.assertTrue(fresh)
        # recover_lost_running's own selection (maintenance._LOST), for this row only: it touches no other test's rows
        lost = maintenance._LOST['build'].replace(' LIMIT 20', '') + ' AND id = %s'
        with self.pool.connection() as c:
            self.assertIsNone(c.execute(lost, (maintenance.LOST_RUNNING_MINUTES, bid)).fetchone())

    def _requeued(self, user_id: str, started: str) -> str:
        """A build the janitor requeued for recovery: its first run started `started` ago (started_at is kept)."""
        bid = f'0reaper_{uuid.uuid4().hex[:16]}'
        self.created.append(bid)
        with self.pool.connection() as c:
            with c.transaction():
                c.execute("INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, status) "
                          "VALUES (%s, %s, 'p', 0, 'RESERVED')", (bid, user_id))
                c.execute("INSERT INTO build_requests(build_id, user_id, internal_project_id, prompt) "
                          "VALUES (%s, %s, 'p', 'x')", (bid, user_id))
                c.execute("INSERT INTO build_jobs(id, project_id, status, started_at, recovery_attempts) "
                          "VALUES (%s, 'p', 'queued', now() - %s::interval, 1)", (bid, started))
        return bid

    def test_the_owners_ceiling_is_per_build_across_the_recovery_run(self):
        """The owner, 2026-12-12 evening: "2 לכל בניה". The first run used 60 minutes; the recovery run is claimed by the
        real transition (started_at kept), and the real build_control_for gives it only the 30 minutes left."""
        from omni_prod.build_control import BuildDeadline
        from omni_prod.models import BuildStatus
        from omni_prod.queueing import OWNER_BUILD_CEILING_SECONDS
        from omni_prod.worker_tasks import build_control_for, failure_code
        staged = {'binding': 'founder_safety_bound', 'stage_routing': {'plan': 'owner'}}
        bid = self._requeued(OWNER, '60 minutes')
        self.assertTrue(self.jobs.transition(build_id=bid, expected=BuildStatus.QUEUED, target=BuildStatus.RUNNING))
        now = [0.0]
        control = build_control_for(self.jobs, bid, staged, clock=lambda: now[0])
        left = control.time_left()
        self.assertTrue(OWNER_BUILD_CEILING_SECONDS - 3600 - 60 <= left <= OWNER_BUILD_CEILING_SECONDS - 3600, left)
        while now[0] < left - 1:                      # a working run: progress at least every 10 minutes
            now[0] = min(now[0] + 600, left - 1)
            control.progress()
            control.checkpoint()                      # still inside the build's 90 minutes
        now[0] = left
        control.progress()
        with self.assertRaises(BuildDeadline) as caught:
            control.checkpoint()
        self.assertEqual(failure_code(caught.exception), 'build_timeout')

    def test_a_recovery_run_with_no_time_left_stops_at_once(self):
        from omni_prod.build_control import BuildDeadline
        from omni_prod.models import BuildStatus
        from omni_prod.worker_tasks import build_control_for
        bid = self._requeued(OWNER, '95 minutes')
        self.assertTrue(self.jobs.transition(build_id=bid, expected=BuildStatus.QUEUED, target=BuildStatus.RUNNING))
        control = build_control_for(self.jobs, bid, {'stage_routing': {'plan': 'owner'}})
        with self.assertRaises(BuildDeadline):
            control.checkpoint()

    def test_a_first_run_gets_the_whole_ceiling(self):
        from omni_prod.models import BuildStatus
        from omni_prod.queueing import OWNER_BUILD_CEILING_SECONDS
        from omni_prod.worker_tasks import build_control_for
        bid = self._requeued(OWNER, '0 seconds')
        with self.pool.connection() as c:
            c.execute("UPDATE build_jobs SET started_at = NULL WHERE id = %s", (bid,))
        self.assertTrue(self.jobs.transition(build_id=bid, expected=BuildStatus.QUEUED, target=BuildStatus.RUNNING))
        control = build_control_for(self.jobs, bid, {'stage_routing': {'plan': 'owner'}})
        self.assertGreater(control.time_left(), OWNER_BUILD_CEILING_SECONDS - 60)


if __name__ == '__main__':
    unittest.main()
