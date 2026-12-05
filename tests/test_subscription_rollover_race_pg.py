"""Review of #645 (money race on main): the billing-cycle rollover in `PostgresSubscriptionService._load` was an
unconditional `UPDATE creator_subscriptions SET cycle=..,credits_used=0,provider_spend_usd=0 WHERE user_id=%s`. A reader that
had read the OLD cycle could run it after another transaction had already rolled the row over and recorded spend, and
zero that spend: a lost charge. The same path let a clock that is behind the stored cycle write an older cycle.

Real PostgreSQL, two connections, the real `_load` / `consume` / `reserve`. Runs in intake-budget-pg (skipped elsewhere
without M4D2_DATABASE_URL)."""
from __future__ import annotations

import logging
import os
import pathlib
import unittest
import uuid
from decimal import Decimal
from unittest import mock

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
OLD, NEW = '2026-10', '2026-11'


class _HookCursor:
    """Delegates to the real cursor; after the first `SELECT plan_code,cycle` it has executed, runs `hook` once (that is the
    moment 'A has read the old cycle and has not written yet')."""
    def __init__(self, cur, owner):
        self._cur, self._owner = cur, owner

    def __enter__(self):
        self._cur.__enter__()
        return self

    def __exit__(self, *exc):
        return self._cur.__exit__(*exc)

    def execute(self, sql, *args, **kw):
        out = self._cur.execute(sql, *args, **kw)
        if sql.startswith('SELECT plan_code,cycle') and self._owner.hook is not None:
            hook, self._owner.hook = self._owner.hook, None
            hook()
        return out

    def __getattr__(self, name):
        return getattr(self._cur, name)


class _HookConn:
    def __init__(self, conn, hook):
        self._conn, self.hook = conn, hook

    def cursor(self, *a, **kw):
        return _HookCursor(self._conn.cursor(*a, **kw), self)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class SubscriptionRolloverRace(unittest.TestCase):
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
        cls.dbname = f'roll_{uuid.uuid4().hex[:10]}'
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
        self.cls = PostgresSubscriptionService
        self.subs = PostgresSubscriptionService(pool=self.pool)
        self.user = f'usr_{uuid.uuid4().hex[:10]}'

    def clock(self, cycle):
        # #645 S-a: the cycle is the DATABASE's clock (`_DB_CYCLE_SQL`); the test stands a SQL literal in for it. Nothing reads the
        # host's clock any more, so patching `_cycle_now` would change nothing.
        from omni_prod import subscription_store
        return mock.patch.object(subscription_store, '_DB_CYCLE_SQL', f"'{cycle}'")

    def seed(self, cycle, credits=5, spend='1.5'):
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO creator_accounts (id, email, password_hash, salt_b64) VALUES (%s,%s,%s,%s) '
                         'ON CONFLICT DO NOTHING', (self.user, f'{self.user}@example.com', 'x', 'x'))
            conn.execute("INSERT INTO creator_subscriptions(user_id, plan_code, cycle, credits_used, provider_spend_usd) "
                         "VALUES (%s, 'pro', %s, %s, %s)", (self.user, cycle, credits, Decimal(spend)))
            conn.commit()

    def row(self):
        with self.pool.connection() as conn:
            r = conn.execute('SELECT cycle,credits_used,provider_spend_usd FROM creator_subscriptions WHERE user_id=%s',
                             (self.user,)).fetchone()
            return r[0], int(r[1]), Decimal(str(r[2]))

    def b_charges(self):
        """Transaction B: rolls the row over and records spend, and commits (the real authorize + consume)."""
        d = self.subs.authorize(user_id=self.user, cost_class='light', credits=3,
                                estimated_provider_cost_usd=Decimal('0.5'))
        self.assertTrue(d.allowed, d.reason)
        self.subs.consume(user_id=self.user, decision=d, actual_provider_cost_usd=Decimal('0.5'))

    def test_a_reader_with_the_old_cycle_does_not_wipe_the_spend_b_recorded(self):
        self.seed(OLD)
        with self.clock(NEW):
            seen = {}

            def hook():                                    # A has read the OLD cycle; B rolls over, charges, commits
                self.b_charges()
                seen['after_b'] = self.row()

            with self.pool.connection() as conn:
                with conn.transaction():
                    got = self.subs._load(self.user, _HookConn(conn, hook))
        self.assertEqual(seen['after_b'], (NEW, 3, Decimal('0.5')))          # B's charge is committed before A writes
        self.assertEqual(self.row(), (NEW, 3, Decimal('0.5')), 'A zeroed the spend B recorded (lost charge)')
        _plan, cycle, credits, spend = got
        self.assertEqual((cycle, credits, spend), (NEW, 3, Decimal('0.5')), 'A must see the committed state')
        from tests.evidence_notice import notice
        notice('subscription rollover race', f'A read {OLD}, B rolled to {NEW} and charged 3 credits / 0.5 USD; after A the '
                                             f'row is {self.row()} and A returned {got[1:]}')

    def test_the_locking_reader_rolls_first_and_the_later_charge_survives(self):
        """for_update=True holds the row lock from its first read, so B waits for A's commit, then charges on A's
        rolled-over row; the charge is not zeroed and the rollover happened once."""
        import threading
        import time
        self.seed(OLD)
        errors = []
        with self.clock(NEW):
            def run_b():
                try:
                    self.b_charges()
                except BaseException as exc:             # noqa: BLE001 - reported below
                    errors.append(exc)
            t = threading.Thread(target=run_b)

            def hook():                                    # A holds the lock; B starts and has to wait for it
                t.start()
                time.sleep(1.0)
                self.assertTrue(t.is_alive(), 'B did not wait for the row lock A holds')

            with self.pool.connection() as conn:
                with conn.transaction():
                    got = self.subs._load(self.user, _HookConn(conn, hook), for_update=True)
            t.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(got[1:], (NEW, 0, Decimal('0')))
        self.assertEqual(self.row(), (NEW, 3, Decimal('0.5')))

    def test_a_plain_rollover_still_zeroes_the_meters(self):
        self.seed(OLD)
        with self.clock(NEW):
            snap = self.subs.snapshot(self.user)
        self.assertEqual((snap['cycle'], snap['credits_used']), (NEW, 0))
        self.assertEqual(self.row(), (NEW, 0, Decimal('0')))

    def reserve(self, credits, estimate):
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    return self.subs.reserve(cur, build_id=f'bld_{uuid.uuid4().hex}', user_id=self.user, project_id='k',
                                             cost_class='light', credits=credits,
                                             estimated_provider_cost_usd=Decimal(estimate))

    def test_reserve_itself_rolls_an_old_row_and_charges_the_new_cycle(self):
        """F1 of the review of #672: `reserve` (the production admission path) performs the rollover. The row is at the OLD
        cycle with old meters and nothing else touches it, so only reserve's own `_roll_cycle` can move it."""
        self.seed(OLD, credits=7, spend='1.5')
        with self.clock(NEW):
            decision = self.reserve(2, '0.25')
        self.assertEqual(self.row(), (NEW, 2, Decimal('0.25')),
                         'reserve did not roll the row: the charge went into the old cycle (and the next rollover wipes it)')
        self.assertTrue(decision.allowed, decision.reason)

    def test_reserve_after_a_rollover_by_another_build_keeps_both_charges(self):
        self.seed(OLD)
        with self.clock(NEW):
            self.b_charges()                               # B rolls the row to NEW and charges 3 / 0.5
            self.reserve(2, '0.25')                        # reserve finds the row already rolled: no second rollover
        self.assertEqual(self.row(), (NEW, 5, Decimal('0.75')))

    def test_a_host_whose_clock_is_a_month_ahead_rolls_again_after_losing_the_race(self):
        """F3: A's clock says 2026-12, B's host says 2026-11. A reads 2026-10; B rolls to 2026-11 and charges, commits.
        A's conditional UPDATE matches nothing and the committed row (2026-11) is still behind A's clock: A retries from
        2026-11 and rolls to 2026-12. B's charge belongs to 2026-11 and is not carried into 2026-12 (the new cycle's
        meters start at zero); nothing is refused with a 500."""
        self.seed(OLD)
        from omni_prod import subscription_store
        now = {'c': '2026-12'}

        def set_clock(c):
            now['c'] = c
            subscription_store._DB_CYCLE_SQL = f"'{c}'"
        with self.clock('2026-12'):
            seen = {}

            def hook():
                set_clock(NEW)                             # B runs on a host whose clock is a month behind A's
                self.b_charges()
                seen['after_b'] = self.row()
                set_clock('2026-12')

            with self.pool.connection() as conn:
                with conn.transaction():
                    got = self.subs._load(self.user, _HookConn(conn, hook))
        self.assertEqual(seen['after_b'], (NEW, 3, Decimal('0.5')))
        self.assertEqual(got[1:], ('2026-12', 0, Decimal('0')))
        self.assertEqual(self.row(), ('2026-12', 0, Decimal('0')))

    def test_a_clock_behind_the_stored_cycle_writes_nothing_and_says_so(self):
        self.seed('2026-12', credits=7, spend='2.5')
        with self.clock(NEW):                              # the host clock is a month behind the stored cycle
            with self.assertLogs('omni_prod.subscription_store', level=logging.ERROR) as logs:
                snap = self.subs.snapshot(self.user)
            self.assertTrue(any('CYCLE_BACKWARDS_REFUSED' in line for line in logs.output), logs.output)
            d = self.subs.authorize(user_id=self.user, cost_class='light', credits=1,
                                    estimated_provider_cost_usd=Decimal('0.1'))
            self.subs.consume(user_id=self.user, decision=d, actual_provider_cost_usd=Decimal('0.1'))
            with self.pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self.subs.reserve(cur, build_id=f'bld_{uuid.uuid4().hex}', user_id=self.user, project_id='k',
                                          cost_class='light', credits=1, estimated_provider_cost_usd=Decimal('0.1'))
        self.assertEqual(snap['cycle'], '2026-12')
        self.assertEqual(self.row(), ('2026-12', 9, Decimal('2.7')), 'the older cycle was written, or the meters were zeroed')


if __name__ == '__main__':
    unittest.main()
