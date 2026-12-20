"""scripts/skill_effect_aggregate.py: read-only, aggregated, and refused without the owner's words. No database is touched."""
from __future__ import annotations

import io
import pathlib
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))
import skill_effect_aggregate as S  # noqa: E402


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append((sql, params))

    def fetchall(self):
        return [('content_site', 'skill.visual_design', 'FINDING_CLEARED', 7), ('web', 'skill.copy_quality', 'GUIDANCE_ONLY', 3)]


class FakeConn:
    def __init__(self):
        self.statements, self.read_only = [], False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return FakeCursor(self)


class TestAggregate(unittest.TestCase):
    def test_the_statement_is_one_aggregating_select_with_no_customer_content(self):
        self.assertTrue(S.SQL.upper().startswith('SELECT'))
        self.assertNotIn(';', S.SQL)
        self.assertIn('GROUP BY', S.SQL)
        self.assertIn('count(*)', S.SQL)
        for word in re.findall(r'\b[a-z_]+\b', S.SQL.lower()):
            self.assertNotIn(word, ('prompt', 'user_id', 'account', 'email', 'project_id', 'request_json', 'artifact_key', 'password'))
        for write in ('INSERT', 'UPDATE', 'DELETE', 'DROP', 'ALTER', 'CREATE', 'TRUNCATE'):
            self.assertNotIn(write, S.SQL.upper())

    def test_print_sql_connects_to_nothing(self):
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {'psycopg': None}):
            self.assertEqual(S.run(['--print-sql'], out=out, environ={}), 0)
        self.assertIn('skills_effect', out.getvalue())

    def test_refused_without_the_owner_words_and_without_a_url(self):
        fake = mock.Mock()
        with mock.patch.dict(sys.modules, {'psycopg': fake}):
            self.assertEqual(S.run([], environ={'OMNI_DATABASE_URL': 'postgresql://x'}), 2)
            self.assertEqual(S.run(['--owner-approved', '  '], environ={'OMNI_DATABASE_URL': 'postgresql://x'}), 2)
            self.assertEqual(S.run(['--owner-approved', 'yes, 2026-12-20'], environ={}), 2)
        fake.connect.assert_not_called()

    def test_days_are_bounded(self):
        for bad in ('0', '-1', '366', 'x'):
            with self.assertRaises(SystemExit):
                S.parse(['--days', bad])

    def test_the_read_is_read_only_one_parameterised_select_and_the_approval_travels_with_the_numbers(self):
        conn = FakeConn()
        fake = mock.Mock()
        fake.connect.return_value = conn
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {'psycopg': fake}):
            code = S.run(['--owner-approved', 'approved, 2026-12-20', '--days', '14'], out=out,
                         environ={'OMNI_DATABASE_URL': 'postgresql://x'})
        self.assertEqual(code, 0)
        self.assertIs(conn.read_only, True)
        selects = [s for s in conn.statements if s[0] == S.SQL]
        self.assertEqual(selects, [(S.SQL, (14,))])
        self.assertTrue(all(s[0] == S.SQL or s[0].startswith('SET LOCAL statement_timeout') for s in conn.statements))
        text = out.getvalue()
        self.assertIn('# owner approval: approved, 2026-12-20', text)
        self.assertIn('content_site,skill.visual_design,FINDING_CLEARED,7', text)


if __name__ == '__main__':
    unittest.main()
