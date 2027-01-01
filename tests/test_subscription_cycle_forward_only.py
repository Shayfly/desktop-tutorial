"""Review of #645: the billing cycle only moves forward, and the rollover UPDATE names the cycle it rolls from. No database:
a recording cursor on the real `PostgresSubscriptionService._roll_cycle` (the PostgreSQL interleaving is in
tests/test_subscription_rollover_race_pg.py)."""
from __future__ import annotations

import contextlib
import logging
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.subscription_store import PostgresSubscriptionService


class _Cur:
    def __init__(self, rowcount, fresh=None):
        self.sql, self.rowcount, self._fresh = [], rowcount, fresh

    def execute(self, sql, params=()):
        self.sql.append((sql, params))

    def fetchone(self):
        return self._fresh


class _SkewCur(_Cur):
    """Every conditional UPDATE loses (rowcount 0) and the re-read shows the row one month further, still behind the clock."""
    def __init__(self, months):
        super().__init__(0)
        self._months = list(months)

    def fetchone(self):
        return ('pro', self._months.pop(0), 1, Decimal('0.1'))


class _OnDbClock:
    """The real `_roll_cycle`, handed the database's cycle the way `_load` and `reserve` hand it (`current=str(row[4])`).
    #645 S-a: the cycle comes from the database's clock, so the clock under test is the argument, never `_cycle_now`."""
    def __init__(self, svc, clock):
        self._svc, self._clock = svc, clock

    def _roll_cycle(self, cur, user_id, row, *, for_update):
        return self._svc._roll_cycle(cur, user_id, row, for_update=for_update, current=self._clock)


def _service(clock):
    return _OnDbClock(PostgresSubscriptionService(pool=None), clock), contextlib.nullcontext()


class RollCycle(unittest.TestCase):
    def test_a_stored_cycle_later_than_the_clock_is_not_overwritten_and_is_logged(self):
        svc, clock = _service('2026-11')
        cur, row = _Cur(1), ('pro', '2026-12', 7, Decimal('2.5'))
        with clock, self.assertLogs('omni_prod.subscription_store', level=logging.ERROR) as logs:
            out = svc._roll_cycle(cur, 'usr_a', row, for_update=False)
        self.assertEqual(out, row)
        self.assertEqual(cur.sql, [], 'a backwards rollover wrote to the database')
        self.assertIn('CYCLE_BACKWARDS_REFUSED', logs.output[0])

    def test_the_rollover_update_is_conditional_on_the_cycle_that_was_read(self):
        svc, clock = _service('2026-11')
        cur = _Cur(1)
        with clock:
            out = svc._roll_cycle(cur, 'usr_a', ('pro', '2026-10', 7, Decimal('2.5')), for_update=False)
        self.assertEqual(out, ('pro', '2026-11', 0, Decimal('0')))
        (sql, params), = cur.sql
        self.assertIn('AND cycle=%s', sql)
        self.assertEqual(params, ('2026-11', 'usr_a', '2026-10'))

    def test_a_lost_race_rereads_and_returns_the_committed_row(self):
        committed = ('pro', '2026-11', 3, Decimal('0.5'))
        svc, clock = _service('2026-11')
        cur = _Cur(0, fresh=committed)
        with clock:
            out = svc._roll_cycle(cur, 'usr_a', ('pro', '2026-10', 7, Decimal('2.5')), for_update=True)
        self.assertEqual(out, committed)
        self.assertTrue(cur.sql[1][0].endswith('FOR UPDATE'))

    def test_a_row_still_behind_after_a_lost_race_raises(self):
        svc, clock = _service('2026-11')
        cur = _Cur(0, fresh=('pro', '2026-10', 7, Decimal('2.5')))
        with clock, self.assertRaises(RuntimeError):
            svc._roll_cycle(cur, 'usr_a', ('pro', '2026-10', 7, Decimal('2.5')), for_update=False)

    def test_a_row_still_behind_is_retried_at_most_three_times_then_fails_loudly(self):
        svc, clock = _service('2026-12')
        cur = _SkewCur(['2026-08', '2026-09', '2026-10', '2026-11', '2026-11'])
        with clock, self.assertRaises(RuntimeError) as ctx:
            svc._roll_cycle(cur, 'usr_a', ('pro', '2026-07', 7, Decimal('2.5')), for_update=False)
        updates = [params for sql, params in cur.sql if sql.startswith('UPDATE')]
        self.assertEqual(updates, [('2026-12', 'usr_a', '2026-07'), ('2026-12', 'usr_a', '2026-08'),
                                   ('2026-12', 'usr_a', '2026-09')], 'at most 3 conditional UPDATEs, each from the cycle just read')
        self.assertIn('3 times', str(ctx.exception))

    def test_a_retry_rolls_from_the_cycle_the_re_read_showed(self):
        svc, clock = _service('2026-12')

        class _Cur2(_Cur):
            def __init__(self):
                super().__init__(0)
                self.n = 0

            def execute(self, sql, params=()):
                super().execute(sql, params)
                if sql.startswith('UPDATE'):
                    self.n += 1
                    self.rowcount = 1 if self.n == 2 else 0

            def fetchone(self):
                return ('pro', '2026-11', 3, Decimal('0.5'))
        cur = _Cur2()
        with clock:
            out = svc._roll_cycle(cur, 'usr_a', ('pro', '2026-10', 7, Decimal('2.5')), for_update=False)
        self.assertEqual(out, ('pro', '2026-12', 0, Decimal('0')))
        self.assertEqual([p[2] for s_, p in cur.sql if s_.startswith('UPDATE')], ['2026-10', '2026-11'])

    def test_the_current_cycle_touches_nothing(self):
        svc, clock = _service('2026-11')
        cur, row = _Cur(0), ('pro', '2026-11', 7, Decimal('2.5'))
        with clock:
            self.assertEqual(svc._roll_cycle(cur, 'usr_a', row, for_update=False), row)
        self.assertEqual(cur.sql, [])


class _Conn:
    def __init__(self, cur):
        self._cur = cur

    def cursor(self):
        return self

    def __enter__(self):
        return self._cur

    def __exit__(self, *a):
        return False


class _LoadCur(_Cur):
    def __init__(self, row):
        super().__init__(1, fresh=row)

    def execute(self, sql, params=()):
        super().execute(sql, params)


class LoadAndReserveTakeTheCycleFromTheDatabase(unittest.TestCase):
    """#645 S-a over #672: the real `_load` and `reserve` hand `_roll_cycle` the cycle the DATABASE returned in the same SELECT
    (row[4]); a host clock that says something else changes nothing."""
    def test_load_rolls_to_the_database_cycle_and_never_asks_the_host_clock(self):
        svc = PostgresSubscriptionService(pool=None)
        cur = _LoadCur(('pro', '2026-10', 7, Decimal('2.5'), '2026-12'))
        with mock.patch.object(PostgresSubscriptionService, '_cycle_now', staticmethod(lambda: self.fail('host clock read'))):
            plan, cycle, credits, spend = svc._load('usr_a', _Conn(cur))
        self.assertEqual((cycle, credits, spend), ('2026-12', 0, Decimal('0')))
        updates = [p for sql, p in cur.sql if sql.startswith('UPDATE')]
        self.assertEqual(updates, [('2026-12', 'usr_a', '2026-10')])

    def test_the_select_carries_the_databases_clock(self):
        from omni_prod import subscription_store as ss
        with mock.patch.object(ss, '_DB_CYCLE_SQL', "'2031-01'"):
            self.assertIn("provider_spend_usd,'2031-01' FROM creator_subscriptions", ss._select_row_with_db_cycle())


class _ReserveCur(_Cur):
    def __init__(self, first):
        super().__init__(1)
        self._rows = [first, None]

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None


class ReserveTakesTheCycleFromTheDatabase(unittest.TestCase):
    """#645 S-a over #672, the production admission path: the real `reserve` rolls to the cycle the DATABASE returned (row[4])
    and never asks the host clock; its reservation row is stamped with the cycle it charged (S1)."""
    def test_reserve_rolls_to_the_database_cycle_and_never_asks_the_host_clock(self):
        svc = PostgresSubscriptionService(pool=None)
        cur = _ReserveCur(('pro', '2026-10', 7, Decimal('2.5'), '2026-12'))
        with mock.patch.object(PostgresSubscriptionService, '_cycle_now', staticmethod(lambda: self.fail('host clock read'))):
            svc.reserve(cur, build_id='b', user_id='usr_a', project_id='p', cost_class='light', credits=1,
                        estimated_provider_cost_usd=Decimal('0.1'))
        updates = [p for sql, p in cur.sql if sql.startswith('UPDATE creator_subscriptions SET cycle')]
        self.assertEqual(updates, [('2026-12', 'usr_a', '2026-10')])

    def test_the_reservation_is_stamped_with_the_cycle_it_was_charged_to(self):
        svc = PostgresSubscriptionService(pool=None)
        cur = _ReserveCur(('pro', '2026-12', 7, Decimal('2.5'), '2026-12'))
        # a fixed host clock: with today's, the NC8 mutation failed this test too from 2027-01-01 (an unexpected failure)
        host = mock.patch.object(PostgresSubscriptionService, '_cycle_now', staticmethod(lambda: '2026-12'))
        host.start(); self.addCleanup(host.stop)
        svc.reserve(cur, build_id='b', user_id='usr_a', project_id='p', cost_class='light', credits=1,
                    estimated_provider_cost_usd=Decimal('0.1'))
        (sql, params), = [(s_, p) for s_, p in cur.sql if 'INSERT INTO credit_reservations' in s_]
        self.assertIn('GREATEST(now(), LEAST(', sql)
        self.assertEqual(params[-1], '2026-12')


if __name__ == '__main__':
    unittest.main()
