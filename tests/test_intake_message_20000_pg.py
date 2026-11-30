"""Migration 053 on real PostgreSQL (the owner, 2026-11-29, "יש אישור"; PR 614): intake_messages.content takes 20,000
characters, no more, and the migration only widens (rows written under 036's 8,000 limit survive it, a second run is a
no-op). The store's own limit is the column's: a message of exactly DB_CONTENT_MAX characters is stored whole through the
real PostgresConversationStore. Runs in intake-budget-pg (skipped elsewhere without M4D2_DATABASE_URL)."""
from __future__ import annotations

import os
import pathlib
import unittest
import uuid

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
ROOT = pathlib.Path(__file__).resolve().parents[1]


class IntakeMessageColumn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DATABASE_URL:
            raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
        import psycopg
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        cls.dbname = f'im20_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        cls.migrations = discover_migrations(ROOT / 'infra' / 'postgres')
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, [m for m in cls.migrations if m.version < 53])      # the schema as production has it
            conn.execute("INSERT INTO intake_messages (project_id, account_id, role, content) VALUES ('old', 'a', 'customer', %s)",
                         ('א' * 8000,))                                                  # a row of the old limit
            conn.commit()
        cls.pool = DatabasePool(cls.url)

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    def _insert(self, conn, n):
        conn.execute("INSERT INTO intake_messages (project_id, account_id, role, content) VALUES ('p', 'a', 'customer', %s)",
                     ('א' * n,))

    def test_0_before_053_the_column_takes_8000_and_no_more(self):
        import psycopg
        with psycopg.connect(self.url) as conn:
            self._insert(conn, 8000)
            conn.commit()
        with psycopg.connect(self.url) as conn, self.assertRaises(psycopg.errors.CheckViolation):
            self._insert(conn, 8001)

    def test_1_053_widens_to_20000_and_keeps_every_row(self):
        import psycopg
        from omni_prod.migration_runner import apply_migrations
        with psycopg.connect(self.url) as conn:
            before = conn.execute('SELECT count(*), sum(length(content)) FROM intake_messages').fetchone()
            apply_migrations(conn, self.migrations)
            self.assertEqual(conn.execute('SELECT count(*), sum(length(content)) FROM intake_messages').fetchone(), before)
            self.assertIn(53, [r[0] for r in conn.execute('SELECT version FROM schema_migrations')])
            self._insert(conn, 20000)
            conn.commit()
        with psycopg.connect(self.url) as conn, self.assertRaises(psycopg.errors.CheckViolation):
            self._insert(conn, 20001)
        with psycopg.connect(self.url) as conn:
            names = [r[0] for r in conn.execute(
                "SELECT conname FROM pg_constraint WHERE conrelid = 'intake_messages'::regclass AND contype = 'c' "
                "AND pg_get_constraintdef(oid) LIKE '%length(content)%'")]
        self.assertEqual(names, ['intake_messages_content_check'])                       # one CHECK on content, the real name

    def test_2_the_sql_is_idempotent(self):
        import psycopg
        sql = next(m.sql for m in self.migrations if m.version == 53)
        with psycopg.connect(self.url) as conn:
            conn.execute('ALTER TABLE intake_messages DROP CONSTRAINT IF EXISTS intake_messages_content_check')   # a half-done run
            conn.execute(sql)
            conn.execute(sql)
            conn.commit()
            self._insert(conn, 20000)
            conn.commit()

    def test_3_the_postgres_store_keeps_a_message_of_its_limit_whole(self):
        from omni_prod.conversation import store as S
        st = S.PostgresConversationStore(self.pool)
        text = 'ב' * S.DB_CONTENT_MAX
        row = st.add_message(project_id='s', account_id='a', role='customer', content=text)
        self.assertEqual(len(row['content']), S.DB_CONTENT_MAX)
        self.assertEqual(row['content'], text)
        with self.assertRaises(S.MessageTooLong):
            st.add_message(project_id='s', account_id='a', role='customer', content=text + 'ב')

    def test_4_the_rollback_file_restores_8000_only_when_nothing_is_longer(self):
        import psycopg
        down = (ROOT / 'infra' / 'postgres' / 'rollback' / '053_intake_message_20000.down.sql').read_text(encoding='utf-8')
        with psycopg.connect(self.url) as conn:                  # long rows exist (tests 1-3): the rollback must fail whole
            with self.assertRaises(psycopg.errors.CheckViolation):
                conn.execute(down)
        with psycopg.connect(self.url) as conn:
            conn.execute("DELETE FROM intake_messages WHERE length(content) > 8000")
            conn.commit()
            conn.execute(down)
            conn.commit()
            with self.assertRaises(psycopg.errors.CheckViolation):
                self._insert(conn, 8001)


if __name__ == '__main__':
    unittest.main()
