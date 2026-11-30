"""Warehouse 110 (the owner 2026-11-29): a preview database holds no customer rows. The Neon integration creates
`preview/<branch>` with init_source=parent-data (a copy of Production; seen on the live project 2026-11-29). The hygiene tool
creates the branch schema-only, reports and deletes any that is not, and never resets a schema-only branch from its parent
(a reset restores the parent's rows)."""
import datetime as dt
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import neon_preview_branches as N  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
MAIN = {'id': 'br-main', 'name': 'main', 'default': True, 'primary': True, 'created_at': '2026-01-01T00:00:00Z'}


def br(name, **kw):
    return {'id': 'br-' + name.replace('/', '-'), 'name': name, 'created_at': '2026-11-01T00:00:00Z',
            'parent_id': 'br-main', **kw}


class Detect(unittest.TestCase):
    def test_parent_data_missing_and_unknown_hold_data_schema_only_does_not(self):
        self.assertTrue(N.holds_customer_data(br('preview/a', init_source='parent-data')))
        self.assertTrue(N.holds_customer_data(br('preview/a')))                       # unknown = fail closed
        self.assertTrue(N.holds_customer_data(br('preview/a', init_source='something-new')))
        self.assertFalse(N.holds_customer_data(br('preview/a', init_source='schema-only')))
        self.assertFalse(N.holds_customer_data(br('main', init_source='parent-data')))   # never ours

    def test_a_reset_never_touches_a_schema_only_branch(self):
        old = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
        now = dt.datetime(2026, 11, 29, tzinfo=dt.timezone.utc)
        stale = [br('preview/a', init_source='parent-data'), br('preview/b', init_source='schema-only')]
        got = N.needs_reset(stale, now - dt.timedelta(days=1), now)
        self.assertEqual([b['name'] for b in got], ['preview/a'])
        self.assertTrue(old < now)


class Create(unittest.TestCase):
    def setUp(self):
        self.sql, self.posts = [], []

    def run_sql(self, uri, sql):
        self.sql.append(sql)
        return '0\n' if 'count(*)' in sql else ''

    def call(self, init_source='schema-only', name='preview/x'):
        def f(base, method, path, token, body):
            self.posts.append((method, path, body))
            return 201, {'branch': {'name': name, 'init_source': init_source}, 'connection_uris': [{'connection_uri': 'postgresql://u:p@h/db'}]}
        return f

    def test_the_body_asks_for_schema_only_from_main(self):
        body = N.creation_body('br-main', 'preview/x')
        self.assertEqual(body['branch'], {'name': 'preview/x', 'parent_id': 'br-main', 'init_source': 'schema-only'})

    def test_created_emptied_and_bootstrapped_in_order(self):
        out = N.create_schema_only('p', 'x', [MAIN], 't', 'BOOT;', call_json=self.call(), run_sql=self.run_sql)
        self.assertEqual(out, ('created', 'preview/x'))
        self.assertEqual(self.posts[0][2]['branch']['init_source'], 'schema-only')
        self.assertEqual(self.sql, ['SELECT count(*) FROM schema_migrations', 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;', 'BOOT;'])

    def test_an_existing_branch_is_left_alone(self):
        out = N.create_schema_only('p', 'x', [MAIN, br('preview/x')], 't', 'B', call_json=self.call(), run_sql=self.run_sql)
        self.assertEqual(out, ('exists', 'preview/x'))
        self.assertEqual(self.posts, [])

    def test_a_branch_neon_did_not_make_schema_only_is_not_touched(self):
        with self.assertRaisesRegex(RuntimeError, 'not touching it'):
            N.create_schema_only('p', 'x', [MAIN], 't', 'B', call_json=self.call(init_source='parent-data'), run_sql=self.run_sql)
        self.assertEqual(self.sql, [])

    def test_a_branch_with_rows_is_never_wiped(self):
        with self.assertRaisesRegex(RuntimeError, 'nothing was wiped'):
            N.create_schema_only('p', 'x', [MAIN], 't', 'B', call_json=self.call(), run_sql=lambda u, s: '47\n')

    def test_no_single_default_branch_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, 'exactly one default'):
            N.create_schema_only('p', 'x', [], 't', 'B', call_json=self.call(), run_sql=self.run_sql)

    def test_a_dangerous_ref_is_refused(self):
        for ref in ('', '/x', 'a/../b'):
            with self.assertRaises(RuntimeError):
                N.create_schema_only('p', ref, [MAIN], 't', 'B', call_json=self.call(), run_sql=self.run_sql)


class Workflow(unittest.TestCase):
    def test_the_workflow_creates_schema_only_and_checks_daily(self):
        text = (ROOT / '.github/workflows/neon-preview-branches.yml').read_text()
        self.assertIn('types: [opened, reopened, synchronize, closed]', text)
        self.assertIn('--create-schema-only "$HEAD_REF"', text)
        self.assertIn("github.event.action == 'closed'", text)
        self.assertIn('--check-schema-only', text)


if __name__ == '__main__':
    unittest.main()
