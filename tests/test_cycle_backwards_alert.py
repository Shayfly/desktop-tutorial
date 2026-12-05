"""F4 of the review of #672: a stored billing cycle later than the clock (a host with a wrong date rolled rows forward) is
refused, and the refusal is an ALERT: one structured ERROR line `billing_alert {json}` with the stable code
CYCLE_BACKWARDS_REFUSED (the shape of credit_alert, parsable as JSON), so the code, user, stored cycle and
clock can be parsed. No database: the real `_roll_cycle` on a recording cursor."""
from __future__ import annotations

import json
import logging
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod.subscription_store import PostgresSubscriptionService


class _Cur:
    def __init__(self):
        self.sql, self.rowcount = [], 1

    def execute(self, sql, params=()):
        self.sql.append(sql)


def _roll(stored, clock, user='usr_alert'):
    svc = PostgresSubscriptionService(pool=None)
    cur = _Cur()
    with mock.patch.object(PostgresSubscriptionService, '_cycle_now', staticmethod(lambda: clock)):
        return svc._roll_cycle(cur, user, ('pro', stored, 7, Decimal('2.5')), for_update=True), cur


class CycleBackwardsAlert(unittest.TestCase):
    def test_a_clock_behind_the_stored_cycle_raises_one_structured_error_with_a_stable_code(self):
        with self.assertLogs('omni_prod.subscription_store', level=logging.ERROR) as logs:
            out, cur = _roll('2026-12', '2026-11')
        self.assertEqual(cur.sql, [], 'the refusal wrote to the database')
        self.assertEqual(out[1:], ('2026-12', 7, Decimal('2.5')))
        errors = [r for r in logs.records if r.levelno == logging.ERROR]
        self.assertEqual(len(errors), 1)
        message = errors[0].getMessage()
        self.assertTrue(message.startswith('billing_alert '), message)
        payload = json.loads(message[len('billing_alert '):])
        self.assertRegex(payload['at'], r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$')
        self.assertEqual((payload['code'], payload['alert'], payload['user'], payload['stored'], payload['clock']),
                         ('CYCLE_BACKWARDS_REFUSED', 'cycle_backwards_refused', 'usr_alert', '2026-12', '2026-11'))

    def test_a_clock_at_or_ahead_of_the_stored_cycle_raises_no_alert(self):
        with self.assertNoLogs('omni_prod.subscription_store', level=logging.ERROR):
            _roll('2026-11', '2026-11')
            _roll('2026-10', '2026-11')


if __name__ == '__main__':
    unittest.main()
