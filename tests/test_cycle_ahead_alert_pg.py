"""The SQL of the cycle-ahead banner entry on a real PostgreSQL (omni_prod/credit_alert.py `cycles_ahead_of_clock`): a row whose
cycle is later than the database's own current month is counted, a row in the current or an earlier month is not, and the check
writes nothing. Runs in intake-budget-pg (skipped elsewhere without M4D2_DATABASE_URL)."""
from __future__ import annotations

import os
import pathlib
import unittest
import uuid

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()


class CycleAheadSql(unittest.TestCase):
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
        cls.dbname = f'cyc_{uuid.uuid4().hex[:10]}'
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

    def seed(self, cycle):
        user = f'usr_{uuid.uuid4().hex[:10]}'
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO creator_accounts (id, email, password_hash, salt_b64) VALUES (%s,%s,%s,%s)',
                         (user, f'{user}@example.com', 'x', 'x'))
            conn.execute("INSERT INTO creator_subscriptions(user_id, plan_code, cycle) VALUES (%s,'pro',%s)", (user, cycle))
            conn.commit()
        return user

    def month(self, offset):
        with self.pool.connection() as conn:
            return conn.execute("SELECT to_char((now() AT TIME ZONE 'UTC') + make_interval(months => %s), 'YYYY-MM')",
                                (offset,)).fetchone()[0]

    def test_only_rows_later_than_the_database_month_are_counted_and_nothing_is_written(self):
        from omni_prod.credit_alert import active_alerts, cycles_ahead_of_clock
        self.seed(self.month(0))
        self.seed(self.month(-1))
        self.assertEqual(cycles_ahead_of_clock(self.pool), (0, None))
        self.assertEqual(active_alerts(self.pool, {}, rows=[]), [])
        self.seed(self.month(1))
        far = self.seed(self.month(3))
        count, latest = cycles_ahead_of_clock(self.pool)
        self.assertEqual((count, latest), (2, self.month(3)))
        out = active_alerts(self.pool, {}, rows=[])
        self.assertEqual([(a['kind'], a['rows'], a['latest_cycle']) for a in out], [('cycle_ahead', 2, self.month(3))])
        with self.pool.connection() as conn:
            self.assertEqual(conn.execute('SELECT cycle FROM creator_subscriptions WHERE user_id=%s', (far,)).fetchone()[0],
                             self.month(3))


if __name__ == '__main__':
    unittest.main()
