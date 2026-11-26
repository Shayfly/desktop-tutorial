"""Migration 046 and PostgresSocialLoginRepository on a real PostgreSQL (needs M4D2_DATABASE_URL: intake-budget-pg runs
this file, and a skip fails that job). A throw-away schema gets migrations 011 (accounts), 018 (identity lifecycle) and
046; the repository's own SQL runs against the real constraints, two requests race for one state and for the last two
ways into an account, and one whole sign-in runs through the service with IdentityService on PostgresIdentityRepository,
the production wiring (creator_accounts.PostgresAccountService)."""
from __future__ import annotations

import os
import threading
import unittest
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from omni_prod import social_login as S
from omni_prod.db import DatabasePool
from omni_prod.identity_lifecycle import IdentityService, PostgresIdentityRepository
from social_login_fakes import SECRET, USERS, Clock, FakeProviders, full_env

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / 'infra' / 'postgres'
DOWN = MIGRATIONS / 'rollback' / '046_social_login.down.sql'
DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
TABLES = ('creator_oauth_identities', 'creator_oauth_states', 'creator_oauth_pending_links')


def _in_schema(url: str, schema: str) -> str:
    parts = urlsplit(url)
    query = parse_qsl(parts.query) + [('options', f'-csearch_path={schema}')]
    return urlunsplit(parts._replace(query=urlencode(query)))


def _schema_with_migrations(conn, schema: str) -> None:
    conn.execute(f'CREATE SCHEMA {schema}')
    conn.execute(f'SET search_path TO {schema}')
    for name in ('011_creator_accounts.sql', '018_identity_lifecycle.sql', '046_social_login.sql'):
        conn.execute((MIGRATIONS / name).read_text(encoding='utf-8'))


@unittest.skipUnless(DATABASE_URL, 'NOT_RUN: needs M4D2_DATABASE_URL (runs in intake-budget-pg)')
class SocialLoginOnPostgres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.schema = 'social_' + uuid.uuid4().hex[:10]
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            _schema_with_migrations(conn, cls.schema)
        cls.pool = DatabasePool(_in_schema(DATABASE_URL, cls.schema), min_size=1, max_size=8)

    @classmethod
    def tearDownClass(cls):
        import psycopg
        cls.pool.close()
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA {cls.schema} CASCADE')

    def setUp(self):
        self.clock = Clock()
        self.repo = S.PostgresSocialLoginRepository(self.pool)
        self.identity = IdentityService(token_secret=SECRET, repository=PostgresIdentityRepository(self.pool),
                                        now_fn=self.clock.now)

    def sql(self, statement: str, args: tuple = ()):
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(statement, args)
                return cur.fetchall() if cur.description else None

    def account(self, email: str | None = None, *, verified: bool = True):
        account = self.identity.new_federated_account(email=email or f'{uuid.uuid4().hex[:10]}@example.com',
                                                      email_verified=verified)
        self.sql('INSERT INTO creator_accounts(id,email,password_hash,salt_b64,created_at,account_status,email_verified_at)'
                 ' VALUES(%s,%s,%s,%s,%s,%s,%s)', (account.id, account.email, account.password_hash, account.salt_b64,
                                                   account.created_at, account.status, account.email_verified_at))
        return account

    def link(self, account_id: str, provider: str, subject: str | None = None) -> S.LinkedIdentity:
        return S.LinkedIdentity('oid_' + uuid.uuid4().hex, provider, subject or uuid.uuid4().hex, account_id,
                                'x@example.com', True, self.clock.now())

    def state(self, provider='google', browser='b' * 64, client='c' * 64, minutes=10) -> str:
        state_hash = uuid.uuid4().hex * 2
        now = self.clock.now()
        self.repo.create_state(S.StateRecord(state_hash, provider, browser, client, now, now + timedelta(minutes=minutes)))
        return state_hash

    def test_a_state_is_consumed_once_even_when_eight_requests_race_for_it(self):
        state_hash = self.state()
        results, barrier = [], threading.Barrier(8)

        def take():
            barrier.wait()
            results.append(self.repo.consume_state(state_hash, 'google', 'b' * 64, self.clock.now()))
        threads = [threading.Thread(target=take) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(len(results), 8)
        self.assertEqual(sum(r is not None for r in results), 1)

    def test_another_browser_provider_or_an_expired_state_consumes_nothing(self):
        state_hash = self.state(provider='apple')
        now = self.clock.now()
        self.assertIsNone(self.repo.consume_state(state_hash, 'apple', 'e' * 64, now))
        self.assertIsNone(self.repo.consume_state(state_hash, 'google', 'b' * 64, now))
        self.assertIsNone(self.repo.consume_state(state_hash, 'apple', 'b' * 64, now + timedelta(minutes=10)))
        self.assertIsNotNone(self.repo.consume_state(state_hash, 'apple', 'b' * 64, now))
        self.assertIsNone(self.repo.consume_state(state_hash, 'apple', 'b' * 64, now))

    def test_the_table_refuses_a_state_that_lives_too_long_or_is_not_a_hash(self):
        import psycopg
        now = self.clock.now()
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.repo.create_state(S.StateRecord('a' * 64, 'google', 'b' * 64, 'c' * 64, now, now + timedelta(hours=1)))
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.repo.create_state(S.StateRecord('raw-state-value', 'google', 'b' * 64, 'c' * 64, now,
                                                 now + timedelta(minutes=5)))
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.repo.create_state(S.StateRecord('d' * 64, 'github', 'b' * 64, 'c' * 64, now, now + timedelta(minutes=5)))

    def test_recent_starts_are_counted_and_expired_rows_are_purged(self):
        client = uuid.uuid4().hex * 2
        for _ in range(3):
            self.state(client=client)
        self.assertEqual(self.repo.count_recent_states(client, self.clock.now() - timedelta(minutes=1)), 3)
        self.assertGreaterEqual(self.repo.purge_expired(self.clock.now() + timedelta(minutes=11), 500), 3)
        self.assertEqual(self.repo.count_recent_states(client, self.clock.now() - timedelta(minutes=1)), 0)

    def test_one_identity_one_account_and_one_identity_of_a_provider_per_account(self):
        a, b = self.account(), self.account()
        first = self.link(a.id, 'google', 'same-subject')
        self.repo.link_identity(first)
        with self.assertRaises(S.IdentityConflict):
            self.repo.link_identity(self.link(b.id, 'google', 'same-subject'))
        with self.assertRaises(S.IdentityConflict):
            self.repo.link_identity(self.link(a.id, 'google', 'another-subject'))
        self.assertEqual(self.repo.identity_by_subject('google', 'same-subject').account_id, a.id)

    def test_an_account_and_its_identity_are_written_together_or_not_at_all(self):
        taken = self.account('taken@example.com')
        fresh = self.identity.new_federated_account(email='taken@example.com', email_verified=True)
        with self.assertRaises(S.AccountExists):
            self.repo.create_account_and_link(fresh, self.link(fresh.id, 'apple', 'apple-subject-1'))
        self.assertIsNone(self.repo.identity_by_subject('apple', 'apple-subject-1'))
        self.repo.link_identity(self.link(taken.id, 'apple', 'apple-subject-2'))
        other = self.identity.new_federated_account(email='free@example.com', email_verified=True)
        with self.assertRaises(S.IdentityConflict):
            self.repo.create_account_and_link(other, self.link(other.id, 'apple', 'apple-subject-2'))
        self.assertIsNone(self.identity.account_by_email('free@example.com'))

    def test_identities_are_read_by_their_own_account_only(self):
        a, b = self.account(), self.account()
        self.repo.link_identity(self.link(a.id, 'google'))
        self.repo.link_identity(self.link(b.id, 'facebook'))
        self.repo.link_identity(self.link(b.id, 'microsoft'))
        self.assertEqual([i.provider for i in self.repo.identities_for_account(a.id)], ['google'])
        self.assertEqual(sorted(i.provider for i in self.repo.identities_for_account(b.id)), ['facebook', 'microsoft'])
        self.assertEqual(self.repo.unlink_identity(a.id, 'facebook'), 'not_linked')
        self.assertEqual(len(self.repo.identities_for_account(b.id)), 2)

    def test_two_removals_at_once_never_leave_an_account_without_a_way_in(self):
        a = self.account()                                   # no password: a federated account
        self.repo.link_identity(self.link(a.id, 'google'))
        self.repo.link_identity(self.link(a.id, 'apple'))
        results, barrier = [], threading.Barrier(2)

        def remove(provider):
            barrier.wait()
            results.append(self.repo.unlink_identity(a.id, provider))
        threads = [threading.Thread(target=remove, args=(p,)) for p in ('google', 'apple')]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(sorted(results), ['last_method', 'unlinked'])
        self.assertEqual(len(self.repo.identities_for_account(a.id)), 1)

    def test_a_pending_link_is_used_once_by_its_own_account(self):
        a, b = self.account(verified=False), self.account()
        now = self.clock.now()
        self.repo.create_pending_link(S.PendingLink('f' * 64, a.id, 'google', 'g-sub', a.email, now, now + timedelta(minutes=10)))
        self.assertIsNone(self.repo.consume_pending_link('f' * 64, b.id, now))
        self.assertIsNone(self.repo.consume_pending_link('f' * 64, a.id, now + timedelta(minutes=10)))
        self.assertEqual(self.repo.consume_pending_link('f' * 64, a.id, now).provider, 'google')
        self.assertIsNone(self.repo.consume_pending_link('f' * 64, a.id, now))

    def test_a_whole_sign_in_on_postgres_and_the_password_once_for_an_unverified_account(self):
        fake = FakeProviders(self.clock)
        service = S.SocialLoginService(config=S.load_config(full_env(), production=True), repository=self.repo,
                                       identity=self.identity, secret=SECRET, transport=fake, now_fn=self.clock.now,
                                       clock=self.clock.timestamp)

        def sign_in(provider, user, browser):
            begun = service.begin(provider, client_key='10.0.0.1', binding=browser)
            code, state, _ = fake.authorize(begun.authorize_url, user)
            return service.complete(provider, method=S.SPECS[provider].callback_method,
                                    params={'code': code, 'state': state}, binding=begun.binding, client_key='10.0.0.1')

        user = {**USERS['google'], 'sub': 'g-' + uuid.uuid4().hex, 'email': f'{uuid.uuid4().hex[:8]}@gmail.com'}
        made = sign_in('google', user, None)
        self.assertEqual(made.outcome, 'created')
        self.assertEqual(self.identity.authenticate(made.session_token).id, made.account_id)
        rows = self.sql('SELECT provider, account_id, email, email_verified FROM creator_oauth_identities WHERE subject=%s',
                        (user['sub'],))
        self.assertEqual(rows, [('google', made.account_id, user['email'], True)])
        self.assertEqual(sign_in('google', user, None).account_id, made.account_id)

        registered, _ = self.identity.register(email=f'{uuid.uuid4().hex[:8]}@gmail.com', password='a-long-password-1')
        claimed = sign_in('google', {'sub': 'g-' + uuid.uuid4().hex, 'email': registered.email, 'email_verified': True}, None)
        self.assertEqual((claimed.outcome, claimed.session_token), ('password_required', None))
        self.assertEqual(self.repo.identities_for_account(registered.id), ())
        self.assertEqual(service.complete_pending_link(claimed.pending_link_token, account_id=registered.id), 'google')
        self.assertIsNotNone(self.identity.account_by_id(registered.id).email_verified_at)
        self.assertEqual([i.provider for i in self.repo.identities_for_account(registered.id)], ['google'])
        self.assertIsNone(service.complete_pending_link(claimed.pending_link_token, account_id=registered.id))


@unittest.skipUnless(DATABASE_URL, 'NOT_RUN: needs M4D2_DATABASE_URL (runs in intake-budget-pg)')
class TheRollback(unittest.TestCase):
    def test_the_rollback_drops_exactly_what_046_creates(self):
        import psycopg
        schema = 'social_down_' + uuid.uuid4().hex[:8]
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            try:
                _schema_with_migrations(conn, schema)
                conn.execute('CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, '
                             'sha256 TEXT NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())')
                conn.execute("INSERT INTO schema_migrations(version,name,sha256) VALUES (46,'046_social_login','x')")
                conn.execute(DOWN.read_text(encoding='utf-8'))
                for table in TABLES:
                    self.assertIsNone(conn.execute('SELECT to_regclass(%s)', (f'{schema}.{table}',)).fetchone()[0])
                self.assertIsNotNone(conn.execute('SELECT to_regclass(%s)', (f'{schema}.creator_accounts',)).fetchone()[0])
                self.assertEqual(conn.execute('SELECT count(*) FROM schema_migrations').fetchone()[0], 0)
            finally:
                conn.execute(f'DROP SCHEMA {schema} CASCADE')


class TheFiles(unittest.TestCase):
    def test_046_is_discovered_required_and_its_rollback_names_each_table(self):
        from omni_prod.migrations import discover_migrations
        from omni_prod.schema_manifest import REQUIRED_MIGRATION, REQUIRED_MIGRATION_NAME
        self.assertIn(46, {m.version for m in discover_migrations(MIGRATIONS)})
        self.assertEqual((REQUIRED_MIGRATION, REQUIRED_MIGRATION_NAME), (46, '046_social_login'))
        up, down = (MIGRATIONS / '046_social_login.sql').read_text(encoding='utf-8'), DOWN.read_text(encoding='utf-8')
        for table in TABLES:
            self.assertIn(f'CREATE TABLE IF NOT EXISTS {table}', up)
            self.assertIn(f'DROP TABLE IF EXISTS {table}', down)
        code = '\n'.join(line for line in up.splitlines() if not line.lstrip().startswith('--'))
        statements = [s.split(None, 1)[0].upper() for s in code.split(';') if s.strip()]
        self.assertEqual(set(statements), {'CREATE'})       # additive: nothing existing is altered, dropped or rewritten
        self.assertIn('DELETE FROM schema_migrations WHERE version = 46', down)


if __name__ == '__main__':
    unittest.main()
