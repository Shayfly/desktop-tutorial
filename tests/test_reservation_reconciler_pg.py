"""P0 2026-10-30, on real PostgreSQL: release() never released a reservation whose attempts showed authorized-but-
unmetered cost, and nothing reconciled afterwards -- a cancelled build kept its whole reservation RESERVED for ever.

The reconciler resolves RESERVED rows whose work is terminal: RELEASE when every call finished and nothing was metered
(counters back to their pre-reservation values), RELEASE_METERED when something was metered (B2: never SETTLE --
credits back, the metered cost on record, one credit_ledger row), HOLD while a call is still 'unknown'.
Runs in intake-budget-pg (no skip there)."""
from __future__ import annotations

import os
import pathlib
import unittest
import uuid
from decimal import Decimal

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()


class TheReservationReconciler(unittest.TestCase):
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
        cls.dbname = f'rec_{uuid.uuid4().hex[:10]}'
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
        from omni_prod.subscription_store import PostgresSubscriptionService
        self.subs = PostgresSubscriptionService(pool=self.pool)
        self.user = f'usr_{uuid.uuid4().hex[:10]}'
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO creator_accounts (id, email, password_hash, salt_b64) VALUES (%s,%s,%s,%s)',
                         (self.user, f'{self.user}@example.com', 'x', 'x'))
            conn.execute("INSERT INTO creator_subscriptions(user_id, plan_code, cycle, credits_used, provider_spend_usd) "
                         "VALUES (%s, 'pro', %s, 0, 0)", (self.user, self.subs._cycle_now()))
            conn.commit()

    def counters(self):
        with self.pool.connection() as conn:
            row = conn.execute('SELECT credits_used, provider_spend_usd FROM creator_subscriptions WHERE user_id = %s',
                               (self.user,)).fetchone()
        return int(row[0]), Decimal(str(row[1]))

    def status(self, build_id):
        with self.pool.connection() as conn:
            return conn.execute('SELECT status FROM credit_reservations WHERE build_id = %s', (build_id,)).fetchone()[0]

    def reserved_build(self, *, build_status, attempts, backdate=True):
        """A real reservation (90 credits, 0.70 USD -- the two stuck in production), a build in `build_status`,
        and provider-call attempts given as (outcome, authorized, metered). Aged past the reconciler's floor."""
        build_id = f'bld_{uuid.uuid4().hex}'
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    decision = self.subs.reserve(cur, build_id=build_id, user_id=self.user, project_id='k',
                                                 cost_class='standard', credits=90,
                                                 estimated_provider_cost_usd=Decimal('0.70'))
                    self.assertTrue(decision.allowed, decision.reason)
                    cur.execute("INSERT INTO build_jobs(id, project_id, version_id, status) VALUES (%s, 'k', 'pending', %s)",
                                (build_id, build_status))
                    for i, (outcome, authorized, metered) in enumerate(attempts):
                        cur.execute("INSERT INTO task_attempts(attempt_id, build_id, task_id, task_type, attempt_seq, kind, "
                                    "authorized_cost_usd, metered_cost_usd, outcome) "
                                    "VALUES (%s, %s, 't', 'code', %s, 'provider_call', %s, %s, %s)",
                                    (f'att_{uuid.uuid4().hex}', build_id, i, authorized, metered, outcome))
                    if backdate:
                        # Aged past the reconciler's 10-minute floor but never into the previous month: the backdate is clamped
                        # to the start of the current UTC month (review of #645, N3; a 1-hour backdate crossed it in a month's
                        # first hour).
                        cur.execute("UPDATE credit_reservations SET created_at = GREATEST(now() - interval '15 minutes', "
                                    "date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') WHERE build_id = %s",
                                    (build_id,))
        return build_id

    def _floor_minutes(self):
        """Review of #645 (N-b): the age floor the reconcile helper passes. The backdate in reserved_build is clamped to the start
        of this UTC month (a reservation of the previous month would be a lapsed one, whose meters are gone), so in the first
        minutes of a month the reservation is younger than the reconciler's 10-minute floor and the tests would fail. There the
        floor is 0 (the seam: `older_than_minutes`). The floor itself is tested by test_a_fresh_reservation_is_left_alone, which
        calls reconcile() with NO `older_than_minutes` (the default the janitor uses; control NC22 mutates that default) and
        does not depend on the wall time."""
        from omni_prod.reservation_reconciler import MIN_AGE_MINUTES
        with self.pool.connection() as conn:
            since_start = conn.execute("SELECT extract(epoch FROM now() - (date_trunc('month', now() AT TIME ZONE 'UTC') "
                                       "AT TIME ZONE 'UTC'))/60").fetchone()[0]
        return 0 if float(since_start) < MIN_AGE_MINUTES + 1 else MIN_AGE_MINUTES

    def reconcile(self, *, real_floor=False):
        from omni_prod.reservation_reconciler import reconcile
        if real_floor:   # the production call: no keyword, so the default of `older_than_minutes` is what runs
            return {r['build_id']: r for r in reconcile(self.subs, self.pool, apply=True)}
        return {r['build_id']: r for r in reconcile(self.subs, self.pool, apply=True, older_than_minutes=self._floor_minutes())}

    def test_a_cancelled_build_with_an_authorized_unmetered_attempt_ends_released_and_counters_return(self):
        before = self.counters()
        bid = self.reserved_build(build_status='cancelled', attempts=[('error', Decimal('0.05'), None)])
        self.assertEqual(self.counters(), (before[0] + 90, before[1] + Decimal('0.70')))
        self.subs.release(build_id=bid)                                    # the old path: still held
        self.assertEqual(self.status(bid), 'RESERVED')
        result = self.reconcile()[bid]
        self.assertEqual((result['action'], result['applied']), ('release', True))
        self.assertEqual(self.status(bid), 'RELEASED')
        self.assertEqual(self.counters(), before)
        from tests.evidence_notice import notice
        notice('reservation reconciler PASS', f'cancelled build, 1 authorized-unmetered attempt: RESERVED -> RELEASED; '
                                              f'counters before={before} after={self.counters()}')

    def test_positive_control_a_successful_build_is_never_reconciled_and_still_settles(self):
        # B2 gate (founder 2026-11-03): the success path is untouched -- the reconciler never takes a READY build,
        # and the build's own settlement still ends SETTLED with its credits charged.
        before = self.counters()
        bid = self.reserved_build(build_status='ready', attempts=[('ok', Decimal('0.30'), Decimal('0.12'))])
        self.assertNotIn(bid, self.reconcile())
        self.assertEqual(self.status(bid), 'RESERVED')
        self.subs.settle(build_id=bid, actual_provider_cost_usd=Decimal('0.12'))
        self.assertEqual(self.status(bid), 'SETTLED')
        self.assertEqual(self.counters()[0], before[0] + 90)                          # credits stay charged
        from tests.evidence_notice import notice
        notice('B2 positive control PASS', f'READY build: not reconciled, settle -> SETTLED, credits_used '
                                           f'{before[0]} -> {self.counters()[0]}')

    def test_negative_control_a_failed_metered_build_is_released_not_settled(self):
        # B2 (founder 2026-11-03): one path for one case -- the same release_failed the worker uses (#214).
        before = self.counters()
        bid = self.reserved_build(build_status='failed', attempts=[('ok', Decimal('0.30'), Decimal('0.12'))])
        result = self.reconcile()[bid]
        self.assertEqual((result['action'], result['applied']), ('release_metered', True))
        self.assertEqual(self.status(bid), 'RELEASED')
        with self.pool.connection() as conn:
            settled = conn.execute('SELECT settled_provider_cost_usd FROM credit_reservations WHERE build_id = %s',
                                   (bid,)).fetchone()[0]
            ledger = conn.execute('SELECT account_id, delta, reason FROM credit_ledger WHERE idempotency_key = %s',
                                  (f'failed-build-release:{bid}',)).fetchall()
        self.assertEqual(Decimal(str(settled)), Decimal('0.12'))                    # the metered cost on record
        self.assertEqual(ledger, [(self.user, 90, 'failed_build_released')])         # exactly one row
        after = self.counters()
        self.assertEqual(after[0], before[0])                                         # the whole balance back
        # #356 (Michael 2026-11-14): the account's first failed build of the month does not count against the plan
        # budget; its cost stays on the reservation (above). The 4th one counts: tests/test_failed_builds_off_cap_pg.py
        self.assertEqual(after[1], before[1])
        self.assertEqual(self.reconcile().get(bid), None)                             # a second pass: nothing
        from tests.evidence_notice import notice
        notice('B2 negative control PASS', f'failed build metered 0.12: RESERVED -> RELEASED, ledger rows={len(ledger)} '
                                           f'+{ledger[0][1]}, credits_used {before[0]+90} -> {after[0]}, '
                                           f'provider_spend {before[1]} -> {after[1]}')

    def test_an_unknown_outcome_or_a_running_build_is_held(self):
        unknown = self.reserved_build(build_status='cancelled', attempts=[('unknown', Decimal('0.05'), None)])
        ok_unmetered = self.reserved_build(build_status='failed', attempts=[('ok', Decimal('0.05'), None)])
        running = self.reserved_build(build_status='running', attempts=[])
        out = self.reconcile()
        self.assertEqual(out[unknown]['action'], 'hold')
        self.assertEqual(out[ok_unmetered]['action'], 'hold')
        self.assertNotIn(running, out)                                     # not terminal: never a candidate
        for bid in (unknown, ok_unmetered, running):
            self.assertEqual(self.status(bid), 'RESERVED')

    def test_a_fresh_reservation_is_left_alone(self):
        bid = self.reserved_build(build_status='cancelled', attempts=[])
        with self.pool.connection() as conn:
            conn.execute("UPDATE credit_reservations SET created_at = now() WHERE build_id = %s", (bid,))
            conn.commit()
        self.assertNotIn(bid, self.reconcile(real_floor=True))
        self.assertEqual(self.status(bid), 'RESERVED')

    def age(self, build_id, *, reservation_hours, attempt_hours):
        with self.pool.connection() as conn:
            conn.execute("UPDATE credit_reservations SET created_at = now() - make_interval(hours => %s) WHERE build_id = %s",
                         (reservation_hours, build_id))
            conn.execute("UPDATE task_attempts SET created_at = now() - make_interval(mins => %s) WHERE build_id = %s",
                         (int(attempt_hours * 60), build_id))
            conn.commit()

    def test_an_unknown_call_older_than_a_day_on_a_failed_build_is_charged_its_authorized_cost_and_released(self):
        """Review of #640/#645: the worker was killed between writing the attempt 'unknown' and completing it
        (bld_426addd3, bld_0e142230: 18 days RESERVED). On real PostgreSQL, the verdict's staleness is the database's own
        clock (task_attempts.created_at); a younger unknown call is still held."""
        fresh = self.reserved_build(build_status='failed', attempts=[('unknown', Decimal('0.30'), None)])
        stale = self.reserved_build(build_status='failed', attempts=[('unknown', Decimal('0.30'), None),
                                                                     ('ok', Decimal('0.05'), Decimal('0.02'))])
        self.age(fresh, reservation_hours=24, attempt_hours=23)
        self.age(stale, reservation_hours=26, attempt_hours=25)
        out = self.reconcile()
        self.assertEqual(out[fresh]['action'], 'hold')
        self.assertEqual(self.status(fresh), 'RESERVED')
        self.assertEqual((out[stale]['action'], Decimal(out[stale]['metered_usd'])), ('release_metered', Decimal('0.32')))
        self.assertEqual(self.status(stale), 'RELEASED')

    def guard_count(self):
        from omni_prod.nightly_smoke import stuck_reservations_sql
        with self.pool.connection() as conn:
            return conn.execute(stuck_reservations_sql()).fetchone()[0]

    def test_the_nightly_money_guard_does_not_call_stuck_what_the_reconciler_still_holds(self):
        """Review of #645 (N2), the guard's real query on real PostgreSQL. A day-old reservation whose unknown call is
        younger than the reconciler's bound (24 h) plus its grace (1 h) is held by the reconciler and is not stuck; an
        older one, or a day-old reservation with no such call, is."""
        before = self.guard_count()
        waiting = self.reserved_build(build_status='failed', attempts=[('unknown', Decimal('0.30'), None)])
        self.age(waiting, reservation_hours=25, attempt_hours=24.5)
        self.assertEqual(self.guard_count(), before)
        overdue = self.reserved_build(build_status='failed', attempts=[('unknown', Decimal('0.30'), None)])
        self.age(overdue, reservation_hours=27, attempt_hours=26)
        no_call = self.reserved_build(build_status='running', attempts=[])
        self.age(no_call, reservation_hours=25, attempt_hours=0)
        self.assertEqual(self.guard_count(), before + 2)


    # ---- Review of #645, B1: the meters belong to the cycle the reservation was made in ------------------------------
    def last_month(self, build_id):
        """Make the reservation (and its attempts) 5 days before the start of this UTC month: a build of last month's
        cycle, as the owner's two of 2026-11-16 are in December."""
        with self.pool.connection() as conn:
            when = "((date_trunc('month', now() AT TIME ZONE 'UTC') - interval '5 days') AT TIME ZONE 'UTC')"
            conn.execute(f"UPDATE credit_reservations SET created_at = {when} WHERE build_id = %s", (build_id,))
            conn.execute(f"UPDATE task_attempts SET created_at = {when} WHERE build_id = %s", (build_id,))
            conn.commit()

    def set_counters(self, credits, spend):
        """This cycle's own usage, as the rollover left it (it reset to 0 and the account has since built)."""
        with self.pool.connection() as conn:
            conn.execute('UPDATE creator_subscriptions SET credits_used = %s, provider_spend_usd = %s WHERE user_id = %s',
                         (credits, spend, self.user))
            conn.commit()

    def settled_row(self, build_id):
        with self.pool.connection() as conn:
            return conn.execute('SELECT status, actual_provider_cost_usd, settled_provider_cost_usd '
                                'FROM credit_reservations WHERE build_id = %s', (build_id,)).fetchone()

    def test_a_reservation_of_last_month_released_now_leaves_this_months_meters_alone(self):
        """The probe of the review: December meters 100 / $1.00, a November reservation (90 credits, $0.70) whose only
        call was left unknown 18 days ago. Before: the reconciler subtracted November's 90 and $0.70 from December's usage
        (100 -> 10). The reservation is RELEASED with its settled cost on the row; this cycle's meters do not move."""
        bid = self.reserved_build(build_status='failed', attempts=[('unknown', Decimal('0.27'), None)])
        self.last_month(bid)
        self.set_counters(100, Decimal('1.00'))
        result = self.reconcile()[bid]
        self.assertEqual((result['action'], result['applied']), ('release_metered', True))
        self.assertEqual(self.counters(), (100, Decimal('1.00')))
        status, actual, settled = self.settled_row(bid)
        self.assertEqual((status, Decimal(str(settled))), ('RELEASED', Decimal('0.27')))
        self.assertIsNone(actual)                         # a worst case is not what the provider reported
        from tests.evidence_notice import notice
        notice('B1 PASS', f'last month reservation released: this month meters stay {self.counters()}, settled={settled}')

    def test_a_reservation_of_this_month_still_gives_its_meters_back(self):
        """The same release in the same cycle behaves as before: only the reservation's own 90 credits and $0.70 go."""
        self.set_counters(100, Decimal('1.00'))
        bid = self.reserved_build(build_status='cancelled', attempts=[('error', Decimal('0.05'), None)])
        self.assertEqual(self.counters(), (190, Decimal('1.70')))
        self.reconcile()
        self.assertEqual(self.counters(), (100, Decimal('1.00')))

    def test_a_row_the_rollover_has_not_reset_yet_still_gets_its_own_meters_back(self):
        """The comparison is with the cycle the row holds, not with the clock: a row still in last month's cycle holds
        last month's reservation in its meters (the next load zeroes them anyway), so they come back as before."""
        bid = self.reserved_build(build_status='cancelled', attempts=[('error', Decimal('0.05'), None)])
        self.last_month(bid)
        with self.pool.connection() as conn:
            prior = (conn.execute("SELECT to_char((date_trunc('month', now() AT TIME ZONE 'UTC') - interval '5 days'), 'YYYY-MM')").fetchone()[0])
            conn.execute('UPDATE creator_subscriptions SET cycle = %s, credits_used = 190, provider_spend_usd = 1.70 WHERE user_id = %s',
                         (prior, self.user))
            conn.commit()
        self.reconcile()
        with self.pool.connection() as conn:
            row = conn.execute('SELECT cycle, credits_used, provider_spend_usd FROM creator_subscriptions WHERE user_id = %s',
                               (self.user,)).fetchone()
        self.assertEqual((row[0], row[1], Decimal(str(row[2]))), (prior, 100, Decimal('1.00')))

    def test_release_and_settle_of_last_months_reservation_do_not_touch_this_months_meters_either(self):
        for how in ('release', 'settle'):
            with self.subTest(how):
                bid = self.reserved_build(build_status='failed', attempts=[])
                self.last_month(bid)
                self.set_counters(100, Decimal('1.00'))
                if how == 'release':
                    self.subs.release(build_id=bid)
                else:
                    self.subs.settle(build_id=bid, actual_provider_cost_usd=Decimal('0.12'))   # below the estimate: a refund
                self.assertEqual(self.counters(), (100, Decimal('1.00')))
                self.assertEqual(self.status(bid), 'RELEASED' if how == 'release' else 'SETTLED')

    def test_the_reconciler_never_labels_a_cost_it_did_not_receive_as_actual(self):
        """Review of #645, B1 (second half): the reconciler passed its total as actual_provider_cost_usd, so _basis labelled
        a worst-case charge ACTUAL (company_loss_events.evidence.provider_cost_truth, release_failed's return). Metered from
        usage is COMPUTED_FROM_USAGE; any worst-case part makes it CONSERVATIVE_RESERVATION (and, by the loss ledger's own
        rule 'never an estimate', no loss row). The reservation's actual_provider_cost_usd stays NULL."""
        measured = self.reserved_build(build_status='failed', attempts=[('ok', Decimal('0.30'), Decimal('0.12'))])
        worst = self.reserved_build(build_status='failed', attempts=[('unknown', Decimal('0.30'), None)])
        self.age(worst, reservation_hours=30, attempt_hours=30)
        out = self.reconcile()
        self.assertEqual(out[measured]['action'], 'release_metered')
        self.assertEqual(out[worst]['action'], 'release_metered')
        with self.pool.connection() as conn:
            truths = {b: conn.execute("SELECT evidence->>'provider_cost_truth' FROM company_loss_events WHERE build_id = %s",
                                      (b,)).fetchall() for b in (measured, worst)}
        self.assertEqual(truths[measured], [('COMPUTED_FROM_USAGE',)])
        self.assertEqual(truths[worst], [])                                   # an estimate is not a loss
        for b, cost in ((measured, '0.12'), (worst, '0.30')):
            status, actual, settled = self.settled_row(b)
            self.assertIsNone(actual, b)
            self.assertEqual(Decimal(str(settled)), Decimal(cost), b)

    def test_release_settle_and_release_failed_without_a_subscription_row_still_resolve_the_reservation(self):
        """No row, no meters: the cycle question does not arise and the paths behave as on main (no error, the
        reservation resolves). Reached by internal-QA style reservations and by settlements whose row is gone."""
        for how in ('release', 'settle', 'release_failed'):
            with self.subTest(how):
                bid = self.reserved_build(build_status='failed', attempts=[])
                with self.pool.connection() as conn:
                    conn.execute('DELETE FROM creator_subscriptions WHERE user_id = %s', (self.user,))
                    conn.commit()
                if how == 'release':
                    self.subs.release(build_id=bid)
                elif how == 'settle':
                    self.subs.settle(build_id=bid, actual_provider_cost_usd=Decimal('0.12'))
                else:
                    self.subs.release_failed(build_id=bid, computed_provider_cost_usd=Decimal('0.12'))
                self.assertEqual(self.status(bid), 'SETTLED' if how == 'settle' else 'RELEASED')
                with self.pool.connection() as conn:     # restore the row for the next case
                    conn.execute("INSERT INTO creator_subscriptions(user_id, plan_code, cycle, credits_used, provider_spend_usd) "
                                 "VALUES (%s, 'pro', %s, 0, 0)", (self.user, self.subs._cycle_now()))
                    conn.commit()

    def test_the_cycle_comes_from_the_databases_clock_so_a_skewed_host_clock_cannot_reopen_b1(self):
        """Review of #645 (S-a). The row's cycle came from Python's clock, a reservation's month from the database's now(): with
        the host clock a month behind at the boundary, a CURRENT reservation looked like an earlier cycle's and its release
        left the meters alone (the probe: 90 credits stuck) -- or, the other way round, erased another's. Both are now the
        database's clock: the patched Python clock changes nothing."""
        from unittest import mock
        from omni_prod.subscription_store import PostgresSubscriptionService as P
        with self.pool.connection() as conn:
            db_cycle = conn.execute("SELECT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM')").fetchone()[0]
            ahead = conn.execute("SELECT to_char(now() AT TIME ZONE 'UTC' + interval '1 month', 'YYYY-MM')").fetchone()[0]
        self.set_counters(0, Decimal('0'))
        with mock.patch.object(P, '_cycle_now', staticmethod(lambda: ahead)):
            a = self.reserved_build(build_status='failed', attempts=[])
            self.subs.snapshot(self.user)
            b = self.reserved_build(build_status='failed', attempts=[])
            self.assertEqual(self.counters(), (180, Decimal('1.40')))
            self.subs.release_failed(build_id=a, computed_provider_cost_usd=Decimal('0.1'))
        self.assertEqual(self.counters()[0], 90)                      # A's 90 went back, B's stayed
        with self.pool.connection() as conn:
            self.assertEqual(conn.execute('SELECT cycle FROM creator_subscriptions WHERE user_id=%s', (self.user,)).fetchone()[0], db_cycle)
        self.assertEqual(self.status(b), 'RESERVED')

    def test_a_reserve_that_straddles_the_month_boundary_is_stamped_with_the_cycle_it_was_charged_to(self):
        """Review of the merge with #672 (S1). now() is the transaction's START: a reserve that began before the boundary finds the
        row already rolled forward, is refused the roll back (CYCLE_BACKWARDS_REFUSED) and charges the NEW cycle's meters, while
        created_at (DEFAULT now()) named the OLD month: release_failed then refunded 0 (the probe: 90 credits kept for a failed
        build). Stood in here: the stored cycle is next month's, the transaction's clock says this month, and the wall clock has
        crossed into next month. The reservation is stamped with the cycle it was charged to, so its release refunds."""
        from unittest import mock
        from omni_prod import subscription_store as ss
        with self.pool.connection() as conn:
            db_cycle = conn.execute("SELECT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM')").fetchone()[0]
            nxt = conn.execute("SELECT to_char(now() AT TIME ZONE 'UTC' + interval '1 month', 'YYYY-MM')").fetchone()[0]
            conn.execute('UPDATE creator_subscriptions SET cycle=%s, credits_used=0, provider_spend_usd=0 WHERE user_id=%s',
                         (nxt, self.user))
            conn.commit()
        crossed = "((date_trunc('month', now() AT TIME ZONE 'UTC') + interval '1 month') AT TIME ZONE 'UTC' + interval '5 seconds')"
        with mock.patch.object(ss, '_DB_CYCLE_SQL', f"'{db_cycle}'"), mock.patch.object(ss, '_DB_WALL_CLOCK_SQL', crossed):
            with self.assertLogs('omni_prod.subscription_store', level='ERROR'):
                a = self.reserved_build(build_status='failed', attempts=[], backdate=False)
            self.assertEqual(self.counters()[0], 90)                 # charged to the stored (next) cycle
            with self.pool.connection() as conn:
                made = conn.execute("SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM') FROM credit_reservations "
                                    "WHERE build_id=%s", (a,)).fetchone()[0]
            self.assertEqual(made, nxt)
            out = self.subs.release_failed(build_id=a, computed_provider_cost_usd=Decimal('0.1'))
        self.assertEqual(out['credits_refunded'], 90)
        self.assertEqual(self.counters()[0], 0)

    def test_a_normal_reservation_is_stamped_with_the_transactions_now(self):
        """Review of #645 (N-a, mutation M2): in the normal case (stored cycle == the database's cycle) created_at is the
        transaction's now(), neither the month's first instant nor anything else; checked against the database, not the SQL text."""
        bid = f'bld_{uuid.uuid4().hex}'
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    decision = self.subs.reserve(cur, build_id=bid, user_id=self.user, project_id='k', cost_class='standard',
                                                 credits=90, estimated_provider_cost_usd=Decimal('0.70'))
                    self.assertTrue(decision.allowed, decision.reason)
                    equal = cur.execute('SELECT created_at = now() FROM credit_reservations WHERE build_id=%s', (bid,)).fetchone()[0]
        self.assertTrue(equal)

    def test_a_stored_cycle_ahead_of_the_database_clock_never_stamps_a_future_created_at(self):
        """Review of #645 (S-1, mutation M3), no patches: the stored cycle is next month's while the database clock is this
        month's (a row rolled ahead by a host clock that was ahead). The stamp falls back to the wall clock: created_at is
        never later than clock_timestamp() and is in the database's month, so the reconciler's age test cannot be blocked for
        weeks by a future time. KNOWN LIMIT (the owner's decision: a per-reservation charged-cycle column): 90 credits are
        charged to the stored cycle and release_failed refunds 0 because the stamp names this month."""
        with self.pool.connection() as conn:
            nxt = conn.execute("SELECT to_char(now() AT TIME ZONE 'UTC' + interval '1 month', 'YYYY-MM')").fetchone()[0]
            conn.execute('UPDATE creator_subscriptions SET cycle=%s, credits_used=0, provider_spend_usd=0 WHERE user_id=%s',
                         (nxt, self.user))
            conn.commit()
        with self.assertLogs('omni_prod.subscription_store', level='ERROR'):
            bid = self.reserved_build(build_status='failed', attempts=[], backdate=False)
        with self.pool.connection() as conn:
            not_future, same_month = conn.execute(
                "SELECT created_at <= clock_timestamp(), to_char(created_at AT TIME ZONE 'UTC','YYYY-MM') = "
                "to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM') FROM credit_reservations WHERE build_id=%s", (bid,)).fetchone()
        self.assertTrue(not_future)
        self.assertTrue(same_month)
        self.assertEqual(self.counters()[0], 90)
        self.assertEqual(self.subs.release_failed(build_id=bid, computed_provider_cost_usd=Decimal('0.1'))['credits_refunded'], 0)

    def test_the_release_of_an_earlier_cycle_is_not_recorded_as_a_refund(self):
        """Review of #645 (S-b): nothing was given back, so the ledger says delta 0 under its own reason and the result says
        credits_refunded 0; the same cycle still records +credits (tests above)."""
        for how in ('release_failed', 'release'):
            with self.subTest(how):
                bid = self.reserved_build(build_status='failed', attempts=[])
                self.last_month(bid)
                self.set_counters(100, Decimal('1.00'))
                result = (self.subs.release_failed(build_id=bid, computed_provider_cost_usd=Decimal('0.1'))
                          if how == 'release_failed' else self.subs.release(build_id=bid))
                if how == 'release_failed':
                    self.assertEqual(result['credits_refunded'], 0)
                    self.assertFalse(result['current_cycle_meters_changed'])
                with self.pool.connection() as conn:
                    ledger = conn.execute('SELECT delta, reason FROM credit_ledger WHERE idempotency_key = %s',
                                          (f'failed-build-release:{bid}',)).fetchall()
                self.assertEqual(ledger, [(0, 'failed_build_released_lapsed_cycle')])
                self.assertEqual(self.counters(), (100, Decimal('1.00')))

    def test_a_cost_above_the_estimate_of_an_earlier_cycle_reservation_is_still_a_company_loss(self):
        """Review of #645 (S-c): reserved Nov 30, settled Dec 1 above its $0.70 estimate. The meters stay (their cycle is gone)
        but the overrun is recorded in company_loss_events as the same-cycle path records it."""
        same = self.reserved_build(build_status='ready', attempts=[])
        lapsed = self.reserved_build(build_status='ready', attempts=[])
        self.last_month(lapsed)
        self.set_counters(100, Decimal('1.00'))
        self.subs.settle(build_id=lapsed, actual_provider_cost_usd=Decimal('0.95'))
        self.assertEqual(self.counters(), (100, Decimal('1.00')))
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT quoted_usd, actual_usd, overrun_usd FROM company_loss_events WHERE build_id = %s",
                                (lapsed,)).fetchall()
        self.assertEqual([(Decimal(str(a)), Decimal(str(b)), Decimal(str(c))) for a, b, c in rows],
                         [(Decimal('0.70'), Decimal('0.95'), Decimal('0.25'))])
        self.assertEqual(self.settled_row(lapsed)[0], 'SETTLED')

    def test_release_failed_refuses_an_unknown_label_and_a_label_on_a_reported_cost(self):
        bid = self.reserved_build(build_status='failed', attempts=[])
        with self.assertRaises(ValueError):
            self.subs.release_failed(build_id=bid, computed_provider_cost_usd=Decimal('0.1'), provider_cost_truth='ACTUAL')
        with self.assertRaises(ValueError):
            self.subs.release_failed(build_id=bid, actual_provider_cost_usd=Decimal('0.1'),
                                     provider_cost_truth='COMPUTED_FROM_USAGE')
        self.assertEqual(self.status(bid), 'RESERVED')


if __name__ == '__main__':
    unittest.main()
