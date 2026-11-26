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
        self.assertEqual(ok.json(), {'changed': True, 'other_devices_signed_out': True})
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

    def test_every_route_refuses_a_caller_without_a_session(self):
        for method, path, kw in (('POST', '/api/v28/me/password', {'json': {'current_password': 'x', 'new_password': 'y' * 12}}),
                                 ('POST', '/api/v28/me/sessions/revoke-others', {}), ('POST', '/api/v28/me/deletion-request', {}),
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


if __name__ == '__main__':
    unittest.main()
