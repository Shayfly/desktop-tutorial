"""Review of #645: the billing cycle only moves forward, and the rollover UPDATE names the cycle it rolls from. No database:
a recording cursor on the real `PostgresSubscriptionService._roll_cycle` (the PostgreSQL interleaving is in
tests/test_subscription_rollover_race_pg.py)."""
from __future__ import annotations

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


def _service(clock):
    svc = PostgresSubscriptionService(pool=None)
    return svc, mock.patch.object(PostgresSubscriptionService, '_cycle_now', staticmethod(lambda: clock))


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

    def test_the_current_cycle_touches_nothing(self):
        svc, clock = _service('2026-11')
        cur, row = _Cur(0), ('pro', '2026-11', 7, Decimal('2.5'))
        with clock:
            self.assertEqual(svc._roll_cycle(cur, 'usr_a', row, for_update=False), row)
        self.assertEqual(cur.sql, [])


if __name__ == '__main__':
    unittest.main()
