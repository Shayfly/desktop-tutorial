"""F4 of the review of #672, as an alert the owner sees (S2 of the review of #674): `credit_alert.active_alerts` (the owner's banner,
GET /api/v28/owner/alerts) reports a `cycle_ahead` entry when a creator_subscriptions row has a billing cycle later than the
database's own month, and a `cycle_check_failed` entry when the check itself cannot run. The real functions on a recording pool
here; the real SQL on a real database in tests/test_cycle_ahead_alert_pg.py."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock


def _pool(row=None, error=None):
    seen = []

    class Conn:
        def execute(self, sql, params=()):
            seen.append(sql)
            if error:
                raise error
            return SimpleNamespace(fetchone=lambda: row)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    return SimpleNamespace(connection=lambda: Conn()), seen


class CycleAheadBanner(unittest.TestCase):
    def test_rows_ahead_of_the_database_month_reach_the_banner_with_their_count(self):
        from omni_prod.credit_alert import active_alerts
        pool, seen = _pool((3, '2026-12'))
        out = active_alerts(pool, {}, rows=[])
        self.assertEqual([(a['kind'], a['rows'], a['latest_cycle']) for a in out], [('cycle_ahead', 3, '2026-12')])
        self.assertIn('3', out[0]['message']['he'])
        self.assertIn('3', out[0]['message']['en'])
        self.assertEqual(len(seen), 1)
        self.assertIn("to_char(now() AT TIME ZONE 'UTC'", seen[0])          # the database's clock, not a host's
        self.assertTrue(seen[0].lstrip().upper().startswith('SELECT'), 'the check must be read only')

    def test_a_single_row_ahead_is_enough_for_the_banner(self):
        # S-A of the round-2 review: the first affected subscriber is the early warning the check exists for. The count is
        # given through `cycles=` (the keyword is used here, so a replaced branch fails a test).
        from omni_prod.credit_alert import active_alerts
        out = active_alerts(None, {}, rows=[], cycles=(1, '2026-12'))
        self.assertEqual([(a['kind'], a['rows'], a['latest_cycle']) for a in out], [('cycle_ahead', 1, '2026-12')])
        self.assertEqual(active_alerts(None, {}, rows=[], cycles=(0, None)), [])

    def test_no_row_ahead_means_no_entry(self):
        from omni_prod.credit_alert import active_alerts
        pool, _ = _pool((0, None))
        self.assertEqual(active_alerts(pool, {}, rows=[]), [])

    def test_a_check_that_fails_is_said_in_the_banner_not_silent(self):
        from omni_prod.credit_alert import active_alerts
        pool, _ = _pool(error=RuntimeError('db down'))
        with self.assertLogs('omni_prod.credit_alert', level='ERROR'):
            out = active_alerts(pool, {}, rows=[])
        self.assertEqual([a['kind'] for a in out], ['cycle_check_failed'])
        self.assertIn('RuntimeError', out[0]['message']['en'])

    def test_the_owner_route_carries_the_entry_through_the_real_active_alerts(self):
        from omni_prod import investor_app
        from tests.test_stage_routing import OWNER
        pool, _ = _pool((2, '2027-01'))
        fake = mock.MagicMock()
        fake.account.return_value = SimpleNamespace(id=OWNER)
        with mock.patch.object(investor_app, '_v28', fake), mock.patch.object(investor_app, '_v28_bearer', return_value='t'), \
                mock.patch.object(investor_app, '_v28_pool', pool), \
                mock.patch('omni_prod.intelligence.health.PostgresHealthStore') as store:
            store.return_value.all.return_value = []
            body = investor_app.v28_owner_alerts(mock.MagicMock())
        self.assertEqual([(a['kind'], a['rows']) for a in body['alerts']], [('cycle_ahead', 2)])


if __name__ == '__main__':
    unittest.main()
