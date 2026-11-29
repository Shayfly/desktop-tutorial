"""Warehouse 73 (owner 2026-11-29): smoke data in production.

Root cause: .github/workflows/production-smoke.yml registers a new synthetic account on the live site on every push to
main and never asks for its deletion; 250 smoke-*@example.com accounts (and 39 verify-* from tools/deployment_verify.py)
were in production on 2026-11-29. Two things are pinned here:

1. the cleanup SQL (docs/ops/smoke-cleanup-73*.sql) matches exactly the emails the real producers generate, and never
   the owner or a customer;
2. the production smoke asks for deletion of the account it registered, and counts that as a check.
"""
import re
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / '.github' / 'workflows' / 'production-smoke.yml').read_text(encoding='utf-8')
SQL = (ROOT / 'docs' / 'ops' / 'smoke-cleanup-73.sql').read_text(encoding='utf-8')
DRY = (ROOT / 'docs' / 'ops' / 'smoke-cleanup-73-dry.sql').read_text(encoding='utf-8')
VERIFY = (ROOT / 'docs' / 'ops' / 'smoke-cleanup-73-verify.sql').read_text(encoding='utf-8')
OWNER_ID = 'usr_GCWlMxENgr9vpwph'


def predicate(sql: str) -> re.Pattern:
    """The email regex of the first `email ~ '...'` in the SQL, as a Python pattern (the two dialects agree here)."""
    m = re.search(r"email ~ '([^']+)'", sql)
    assert m, 'no email predicate in the SQL'
    return re.compile(m.group(1))


def smoke_email_from_workflow() -> str:
    """Run the email construction exactly as the workflow script writes it."""
    m = re.search(r'suffix = (.+)\n', WORKFLOW)
    e = re.search(r'"email": ("smoke-" \+ suffix \+ "@example\.com")', WORKFLOW)
    assert m and e, 'production-smoke.yml no longer builds smoke-<suffix>@example.com'
    import secrets
    import time
    scope = {'time': time, 'secrets': secrets, 'str': str, 'int': int}
    exec('suffix = ' + m.group(1), scope)
    return eval(e.group(1), scope)


def verify_email_from_tool() -> str:
    from tools.deployment_verify import Client
    c = Client('https://x.invalid', None)
    c.call = lambda *a, **k: type('O', (), {'status': 200, 'data': {'token': 't'}})()
    c.register()
    return c.email


class CleanupPredicate(unittest.TestCase):
    def test_matches_what_the_workflow_creates(self):
        email = smoke_email_from_workflow()
        self.assertRegex(email, predicate(SQL), email)

    def test_matches_what_deployment_verify_creates(self):
        email = verify_email_from_tool()
        self.assertRegex(email, predicate(SQL), email)

    def test_dry_and_delete_use_the_same_predicate(self):
        self.assertEqual(predicate(DRY).pattern, predicate(SQL).pattern)

    def test_never_matches_the_owner_a_customer_or_the_qa_account(self):
        pat = predicate(SQL)
        for email in ('shaydoors84@gmail.com', 'michael779927@gmail.com', 'ovdia1904@gmail.com',
                      'smoke-1794416392-48336c019a43@gmail.com', 'xsmoke-1794416392-48336c019a43@example.com',
                      'smoke-1794416392-48336c019a43@example.com.evil.io',
                      'qa-postdeploy-' + uuid.uuid4().hex[:10] + '@example.com', 'someone@example.com'):
            self.assertIsNone(pat.search(email), email)

    def test_owner_is_excluded_by_id_as_well(self):
        self.assertIn(f"id <> '{OWNER_ID}'", SQL)
        self.assertIn(f"id <> '{OWNER_ID}'", DRY)


class CleanupTransaction(unittest.TestCase):
    def test_is_one_transaction_that_raises_on_a_mismatch(self):
        self.assertEqual(len(re.findall(r'^BEGIN ISOLATION', SQL, re.M)), 1)
        self.assertEqual(len(re.findall(r'^COMMIT;', SQL, re.M)), 1)
        self.assertIn('REPEATABLE READ', SQL)
        self.assertGreaterEqual(SQL.count('RAISE EXCEPTION'), 8)
        self.assertNotRegex(SQL, r'1\s*/\s*0', 'a 1/0 check is constant-folded by Postgres; use RAISE')
        self.assertLess(SQL.index('RAISE EXCEPTION'), SQL.index('DELETE FROM'), 'checks must run before the first delete')
        self.assertGreater(SQL.rindex('RAISE EXCEPTION'), SQL.rindex('DELETE FROM'), 'verification must run after the deletes')

    def test_deletes_only_inside_the_captured_ids(self):
        for stmt in re.findall(r'DELETE FROM .*?;', SQL, re.S):
            self.assertIn('smoke_accounts', stmt, stmt)

    def test_refuses_money_and_non_example_accounts(self):
        for needle in ('provider_spend_usd', 'actual_usd', r"!~ '@example\.com$'", 'credit_ledger', 'company_loss_events'):
            self.assertIn(needle, SQL)

    def test_verification_checks_the_owner_and_orphans(self):
        for needle in (OWNER_ID, 'orphan_subscriptions', 'orphan_projects', 'owner_projects'):
            self.assertIn(needle, VERIFY)

    def test_every_statement_parses(self):
        try:
            import pglast
        except ImportError:
            self.skipTest('pglast not installed here; CI installs it')
        for sql in (SQL, DRY, VERIFY):
            pglast.parse_sql(sql)


class SmokeAsksForDeletion(unittest.TestCase):
    def test_register_is_followed_by_an_account_deletion_request(self):
        reg = WORKFLOW.index('"/api/v28/auth/register"')
        dele = WORKFLOW.index('"/api/v28/auth/account-deletion"')
        self.assertGreater(dele, reg)
        self.assertIn('status == 202', WORKFLOW[dele:dele + 200])

    def test_the_deletion_is_one_of_the_counted_checks(self):
        checks = len(re.findall(r'^\s+check\(', WORKFLOW, re.M))
        m = re.search(r'len\(rows\) != (\d+)', WORKFLOW)
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), checks, 'the expected row count must equal the number of check() calls')
        self.assertIn('synthetic account deletion requested', WORKFLOW)

    def test_the_endpoint_exists_in_the_app(self):
        src = (ROOT / 'omni_prod' / 'investor_app.py').read_text(encoding='utf-8')
        self.assertIn("@app.post('/api/v28/auth/account-deletion'", src)


if __name__ == '__main__':
    unittest.main()
