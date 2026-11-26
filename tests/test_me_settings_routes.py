"""The customer's settings routes (the owner, 2026-11-26): each acts only on the account of the session that calls it.

Two real accounts are registered through the real routes, on the real IdentityService (its memory repository, which
the durable PostgreSQL repository mirrors), and every assertion is made from both sides: what A does never changes,
reveals or reaches B.

  POST /api/v28/me/password                 the current password is checked; other devices are signed out; this one is not
  POST /api/v28/me/sessions/revoke-others   every other session of the caller is revoked, its own and B's are not
  POST /api/v28/me/deletion-request         a record only: the account stays open and can still sign in
  GET  /api/v28/me/export                   one file with the caller's projects and conversations, and nobody else's
  GET  /api/v28/me/charges                  503 without the PostgreSQL ledger (its real-database test:
                                            tests/test_me_charges_pg.py)
"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import omni_prod.investor_app as appmod
from omni_prod.account_tenant import AccountService
from omni_prod.browser_session import COOKIE_NAME
from omni_prod.identity_lifecycle import IdentityService, MemoryIdentityRepository

SECRET = 'me-settings-secret-' + 'x' * 40
PASSWORD_A, PASSWORD_B = 'first-account-pass', 'second-account-pass'


class DurableMemoryAccounts(AccountService):
    """The memory account service (projects) with the durable identity service (sessions, passwords, privacy
    requests) in front, as PostgresAccountService has it."""

    def __init__(self):
        super().__init__(token_secret=SECRET)
        self.identity = IdentityService(token_secret=SECRET, repository=MemoryIdentityRepository())

    def register(self, *, email, password):
        return self.identity.register(email=email, password=password)

    def login(self, *, email, password):
        return self.identity.login(email=email, password=password)

    def authenticate(self, token):
        return self.identity.authenticate(token)


class SettingsRoutes(unittest.TestCase):
    def setUp(self):
        self.accounts = DurableMemoryAccounts()
        self.patch = patch.object(appmod._v28, 'accounts', self.accounts)
        self.patch.start()
        self.client = TestClient(appmod.app)
        self.a = self.register('a-owner@example.test', PASSWORD_A)
        self.b = self.register('b-owner@example.test', PASSWORD_B)

    def tearDown(self):
        self.patch.stop()

    def register(self, email, password):
        r = self.client.post('/api/v28/auth/register', json={'email': email, 'password': password})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()['token']

    def login(self, email, password):
        r = self.client.post('/api/v28/auth/login', json={'email': email, 'password': password})
        return r.json()['token'] if r.status_code == 200 else None

    def call(self, method, path, token, **kw):
        return self.client.request(method, path, headers={'Authorization': f'Bearer {token}'}, **kw)

    def signed_in(self, token):
        return self.call('GET', '/api/v28/me', token).status_code == 200

    def test_password_change_checks_the_current_password_and_touches_only_the_caller(self):
        other_a = self.login('a-owner@example.test', PASSWORD_A)
        wrong = self.call('POST', '/api/v28/me/password', self.a, json={'current_password': 'not-it-at-all', 'new_password': 'a-brand-new-pass'})
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(wrong.json()['detail'], {'error': 'current_password_wrong'})
        short = self.call('POST', '/api/v28/me/password', self.a, json={'current_password': PASSWORD_A, 'new_password': 'short'})
        self.assertEqual(short.status_code, 400)
        self.assertTrue(self.signed_in(other_a), 'a refused change signs nobody out')
        ok = self.call('POST', '/api/v28/me/password', self.a, json={'current_password': PASSWORD_A, 'new_password': 'a-brand-new-pass'})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual({k: v for k, v in ok.json().items() if k != 'token'}, {'changed': True, 'other_devices_signed_out': True})
        fresh = ok.cookies.get(COOKIE_NAME)
        self.assertTrue(fresh, 'this device gets a fresh session cookie')
        self.assertTrue(self.signed_in(fresh), 'this device stays signed in')
        self.assertFalse(self.signed_in(other_a), "A's other device is signed out")
        self.assertIsNone(self.login('a-owner@example.test', PASSWORD_A), 'the old password no longer opens A')
        self.assertTrue(self.login('a-owner@example.test', 'a-brand-new-pass'), 'the new one does')
        self.assertTrue(self.signed_in(self.b), 'B is still signed in')
        self.assertTrue(self.login('b-owner@example.test', PASSWORD_B), "B's password is unchanged")

    def test_signing_out_other_devices_keeps_this_one_and_never_reaches_another_account(self):
        second_a, third_a = self.login('a-owner@example.test', PASSWORD_A), self.login('a-owner@example.test', PASSWORD_A)
        second_b = self.login('b-owner@example.test', PASSWORD_B)
        r = self.call('POST', '/api/v28/me/sessions/revoke-others', self.a)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {'revoked': 2})
        self.assertTrue(self.signed_in(self.a), 'the device that asked stays signed in')
        self.assertFalse(self.signed_in(second_a))
        self.assertFalse(self.signed_in(third_a))
        self.assertTrue(self.signed_in(self.b) and self.signed_in(second_b), "B's devices are untouched")
        again = self.call('POST', '/api/v28/me/sessions/revoke-others', self.a)
        self.assertEqual(again.json(), {'revoked': 0}, 'nothing left to revoke')

    def test_a_deletion_request_is_only_recorded(self):
        r = self.call('POST', '/api/v28/me/deletion-request', self.a)
        self.assertEqual(r.status_code, 202, r.text)
        body = r.json()
        self.assertEqual((body['status'], body['deleted']), ('REQUESTED', False))
        record = self.accounts.identity._repo._privacy_requests[body['request_id']]     # the memory repository's store
        me = self.call('GET', '/api/v28/me', self.a).json()
        self.assertEqual((record.user_id, record.request_type, record.status), (me['id'], 'ACCOUNT_DELETION', 'REQUESTED'))
        self.assertTrue(self.signed_in(self.a), 'the account stays open: this session still works')
        self.assertTrue(self.login('a-owner@example.test', PASSWORD_A), 'and it can still sign in')
        self.assertEqual(self.accounts.identity.account_state(self.call('GET', '/api/v28/me', self.a).json()['id'])['status'],
                         'PENDING_VERIFICATION', 'the account status is not changed')
        self.assertTrue(self.signed_in(self.b))

    def test_the_export_holds_the_callers_data_and_nobody_elses(self):
        pa = self.call('POST', '/api/v28/projects', self.a, json={'title': 'A secret bakery'}).json()['id']
        pb = self.call('POST', '/api/v28/projects', self.b, json={'title': 'B private garage'}).json()['id']
        ra = self.call('GET', '/api/v28/me/export', self.a)
        self.assertEqual(ra.status_code, 200, ra.text)
        self.assertIn('attachment', ra.headers['content-disposition'])
        self.assertEqual(ra.headers['cache-control'], 'private, no-store')
        a_data = ra.json()
        self.assertEqual(a_data['account']['email'], 'a-owner@example.test')
        self.assertEqual([p['id'] for p in a_data['projects']], [pa])
        self.assertIn('subscription', a_data)
        self.assertNotIn('B private garage', ra.text)
        self.assertNotIn(pb, ra.text)
        self.assertNotIn('b-owner@example.test', ra.text)
        rb = self.call('GET', '/api/v28/me/export', self.b)
        self.assertEqual([p['id'] for p in rb.json()['projects']], [pb])
        self.assertNotIn('A secret bakery', rb.text)

    def test_the_charges_need_the_durable_ledger(self):
        with patch.object(appmod, '_v28_pool', None):
            r = self.call('GET', '/api/v28/me/charges', self.a)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()['detail']['error'], 'charges_unavailable')

    def test_a_repeated_deletion_request_returns_the_open_one(self):
        first = self.call('POST', '/api/v28/me/deletion-request', self.a).json()
        again = self.call('POST', '/api/v28/me/deletion-request', self.a).json()
        self.assertEqual(again['request_id'], first['request_id'], 'two taps, one request')
        mine = [r for r in self.accounts.identity._repo._privacy_requests.values() if r.request_type == 'ACCOUNT_DELETION']
        self.assertEqual(len(mine), 1)
        other = self.call('POST', '/api/v28/me/deletion-request', self.b).json()
        self.assertNotEqual(other['request_id'], first['request_id'], "B's request is B's own")

    def test_the_export_carries_no_secret_field(self):
        self.call('POST', '/api/v28/projects', self.a, json={'title': 'A bakery'})
        text = self.call('GET', '/api/v28/me/export', self.a).text
        for secret in ('password_hash', 'salt_b64', 'token_hash', 'session_id', self.a):
            with self.subTest(secret=secret[:12]):
                self.assertNotIn(secret, text)

    def test_the_export_holds_every_message_of_a_long_conversation(self):
        from omni_prod.conversation.store import MemoryConversationStore
        store = MemoryConversationStore()
        pa = self.call('POST', '/api/v28/projects', self.a, json={'title': 'A long talk'}).json()['id']
        me = self.call('GET', '/api/v28/me', self.a).json()
        for i in range(150):
            store.add_message(project_id=pa, account_id=me['id'], role='user' if i % 2 == 0 else 'assistant', content=f'message {i}')
        with patch.object(appmod, '_conversation_store', lambda: store):
            project = self.call('GET', '/api/v28/me/export', self.a).json()['projects'][0]
            self.assertEqual([m['content'] for m in project['conversation']], [f'message {i}' for i in range(150)])
            self.assertNotIn('conversation_truncated_at', project)
            with patch.object(appmod, 'EXPORT_MESSAGES_MAX', 100):          # where the stated bound is reached, it is said
                capped = self.call('GET', '/api/v28/me/export', self.a).json()['projects'][0]
        self.assertEqual(capped['conversation_truncated_at'], 100)

    def test_a_cookie_write_from_another_site_is_refused(self):
        from omni_prod.browser_session import COOKIE_NAME
        for path, body in (('/api/v28/me/password', {'current_password': PASSWORD_A, 'new_password': 'a-brand-new-pass'}),
                           ('/api/v28/me/sessions/revoke-others', None), ('/api/v28/me/deletion-request', None)):
            for origin in ('https://evil.example', 'null'):
                with self.subTest(path=path, origin=origin):
                    self.client.cookies.clear()
                    r = self.client.post(path, json=body, cookies={COOKIE_NAME: self.a}, headers={'Origin': origin})
                    self.assertEqual(r.status_code, 403, r.text)
        self.client.cookies.clear()
        self.assertTrue(self.login('a-owner@example.test', PASSWORD_A), 'nothing was changed')

    def test_the_password_answer_carries_the_fresh_token_for_api_clients(self):
        r = self.call('POST', '/api/v28/me/password', self.a, json={'current_password': PASSWORD_A, 'new_password': 'a-brand-new-pass'})
        self.assertTrue(self.signed_in(r.json()['token']))
        self.assertEqual(r.json()['token'], r.cookies.get(COOKIE_NAME))

    def test_the_deletion_is_scheduled_90_days_after_the_request(self):
        from datetime import datetime, timedelta
        body = self.call('POST', '/api/v28/me/deletion-request', self.a).json()
        requested, scheduled = datetime.fromisoformat(body['requested_at']), datetime.fromisoformat(body['scheduled_for'])
        self.assertEqual(scheduled - requested, timedelta(days=90))
        self.assertEqual(self.call('GET', '/api/v28/me/deletion-request', self.a).json()['pending']['scheduled_for'], body['scheduled_for'],
                         'the settings read the same date on every visit')
        self.assertIsNone(self.call('GET', '/api/v28/me/deletion-request', self.b).json()['pending'], "B has none")

    def test_a_cancel_closes_only_the_callers_own_request(self):
        mine = self.call('POST', '/api/v28/me/deletion-request', self.a).json()
        self.assertEqual(self.call('POST', '/api/v28/me/deletion-request/cancel', self.b).json(), {'cancelled': False},
                         "B cannot cancel A's request")
        self.assertIsNotNone(self.call('GET', '/api/v28/me/deletion-request', self.a).json()['pending'])
        self.assertEqual(self.call('POST', '/api/v28/me/deletion-request/cancel', self.a).json(), {'cancelled': True})
        self.assertIsNone(self.call('GET', '/api/v28/me/deletion-request', self.a).json()['pending'])
        self.assertEqual(self.accounts.identity._repo._privacy_requests[mine['request_id']].status, 'REJECTED')
        again = self.call('POST', '/api/v28/me/deletion-request', self.a).json()
        self.assertNotEqual(again['request_id'], mine['request_id'], 'after a cancel, a new request is a new one')

    def test_the_processor_deletes_only_due_uncancelled_requests(self):
        from datetime import datetime, timedelta, timezone
        from omni_prod.identity_lifecycle import process_due_account_deletions
        repo = self.accounts.identity._repo
        c = self.register('c-owner@example.test', 'third-account-pass')
        ids = {who: self.call('GET', '/api/v28/me', tok).json()['id'] for who, tok in (('a', self.a), ('b', self.b), ('c', c))}
        ra = self.call('POST', '/api/v28/me/deletion-request', self.a).json()
        rb = self.call('POST', '/api/v28/me/deletion-request', self.b).json()
        self.call('POST', '/api/v28/me/deletion-request/cancel', self.b)
        requested = datetime.fromisoformat(ra['requested_at'])
        logs = []
        self.assertEqual(process_due_account_deletions(repo, now=requested + timedelta(days=89, hours=23), log=logs.append), [],
                         'before the date nothing happens')
        self.assertTrue(self.signed_in(self.a))
        done = process_due_account_deletions(repo, now=requested + timedelta(days=90, minutes=1), log=logs.append)
        self.assertEqual(done, [ids['a']], "only A's due, uncancelled request")
        self.assertEqual(repo.account_by_id(ids['a']).status, 'DELETION_PENDING')
        self.assertFalse(self.signed_in(self.a), "A's sessions are revoked")
        self.assertIsNone(self.login('a-owner@example.test', PASSWORD_A))
        self.assertEqual(repo._privacy_requests[ra['request_id']].status, 'COMPLETED')
        self.assertEqual(repo._privacy_requests[rb['request_id']].status, 'REJECTED', "B's cancelled request is left")
        self.assertTrue(self.signed_in(self.b) and self.signed_in(c), 'B and C are untouched')
        self.assertEqual(len(logs), 1)
        self.assertIn(ids['a'], logs[0])
        self.assertEqual(process_due_account_deletions(repo, now=requested + timedelta(days=200), log=logs.append), [], 'a second run is a no-op')

    def test_the_processor_is_bounded_per_run(self):
        from datetime import datetime, timedelta, timezone
        from omni_prod.identity_lifecycle import process_due_account_deletions
        repo = self.accounts.identity._repo
        for i in range(3):
            tok = self.register(f'many{i}@example.test', 'many-accounts-pass')
            self.call('POST', '/api/v28/me/deletion-request', tok)
        later = datetime.now(timezone.utc) + timedelta(days=91)
        self.assertEqual(len(process_due_account_deletions(repo, now=later, limit=2, log=lambda m: None)), 2)
        self.assertEqual(len(process_due_account_deletions(repo, now=later, limit=2, log=lambda m: None)), 1)
        with self.assertRaises(ValueError):
            process_due_account_deletions(repo, now=later, limit=0)

    def test_every_route_refuses_a_caller_without_a_session(self):
        for method, path, kw in (('POST', '/api/v28/me/password', {'json': {'current_password': 'x', 'new_password': 'y' * 12}}),
                                 ('POST', '/api/v28/me/sessions/revoke-others', {}), ('POST', '/api/v28/me/deletion-request', {}),
                                 ('GET', '/api/v28/me/deletion-request', {}), ('POST', '/api/v28/me/deletion-request/cancel', {}),
                                 ('GET', '/api/v28/me/export', {}), ('GET', '/api/v28/me/charges', {})):
            with self.subTest(path=path):
                r = self.client.request(method, path, **kw)
                self.assertIn(r.status_code, (401, 403), r.text)


class WithoutTheDurableIdentityStore(unittest.TestCase):
    def test_the_three_account_changes_say_so_with_503(self):
        accounts = AccountService(token_secret=SECRET)            # memory mode: no identity service
        with patch.object(appmod._v28, 'accounts', accounts):
            client = TestClient(appmod.app)
            token = client.post('/api/v28/auth/register', json={'email': 'memory@example.test', 'password': 'memory-mode-pass'}).json()['token']
            for path, body in (('/api/v28/me/password', {'current_password': 'memory-mode-pass', 'new_password': 'another-pass-1'}),
                               ('/api/v28/me/sessions/revoke-others', None), ('/api/v28/me/deletion-request', None)):
                with self.subTest(path=path):
                    r = client.post(path, headers={'Authorization': f'Bearer {token}'}, json=body)
                    self.assertEqual(r.status_code, 503, r.text)
            self.assertEqual(client.get('/api/v28/me/export', headers={'Authorization': f'Bearer {token}'}).status_code, 200)
            for path in ('/api/v28/me/password', '/api/v28/me/sessions/revoke-others', '/api/v28/me/deletion-request'):
                with self.subTest(unauthenticated=path):        # no valid session is 401 before the missing store's 503
                    r = client.post(path, headers={'Authorization': 'Bearer not-a-session'}, json={'current_password': 'x', 'new_password': 'y' * 12})
                    self.assertEqual(r.status_code, 401, r.text)


if __name__ == '__main__':
    unittest.main()
