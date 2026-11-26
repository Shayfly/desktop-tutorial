"""Social sign-in (the owner, 2026-11-26): Google, Apple, Microsoft and Facebook, through the real routes of the app and
the real token-verification code, against keys generated here and a JWKS served here -- no network. FakeProviders
answers every provider URL the code calls (authorize, token, JWKS, Graph /me) the way those endpoints behave for this
flow: a code is bound to the client, the redirect URI and the PKCE challenge and is redeemed once; ID tokens are signed
with locally generated RSA keys published in the local JWKS; Apple's client secret JWT is verified with Apple's
(local) public key; Graph /me checks appsecret_proof. A URL it does not know raises: any other host would be a network
call. The PostgreSQL repository and migration 046 are tested on a real database in tests/test_social_login_pg.py."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient

import omni_prod.investor_app as appmod
from omni_prod import oidc_tokens as T
from omni_prod import social_login as S
from omni_prod.identity_lifecycle import IdentityService, MemoryIdentityRepository
from social_login_fakes import (APPLE_CLIENT, APPLE_EC, APPLE_KID, APPLE_PEM, APPLE_TEAM, ATTACKER_KEY, BASE,
                                CLIENT_SECRETS, GOOGLE_CLIENT, KEYS, MS_TEMPLATE, ROOT, ROTATED_KEY, SECRET, TENANT, USERS,
                                Clock, FakeProviders, _b64, full_env, jws, public_jwk)


class DurableAccounts:
    """What production wires as _v28.accounts (creator_accounts.PostgresAccountService), with the memory repository:
    the same IdentityService the password routes and /api/v28/me use."""

    def __init__(self, identity):
        self.identity = identity

    def register(self, *, email, password):
        return self.identity.register(email=email, password=password)

    def login(self, *, email, password):
        return self.identity.login(email=email, password=password)

    def authenticate(self, token):
        return self.identity.authenticate(token)


class Harness:
    def __init__(self, env: dict | None = None):
        self.clock = Clock()
        self.fake = FakeProviders(self.clock)
        self.accounts = MemoryIdentityRepository()
        self.identity = IdentityService(token_secret=SECRET, repository=self.accounts, now_fn=self.clock.now)
        self.repo = S.MemorySocialLoginRepository(self.accounts)
        self.service = S.SocialLoginService(config=S.load_config(full_env() if env is None else env, production=True),
                                            repository=self.repo, identity=self.identity, secret=SECRET,
                                            transport=self.fake, now_fn=self.clock.now, clock=self.clock.timestamp)
        self._patches = [patch.object(appmod, '_social_service', self.service),
                         patch.object(appmod._v28, 'accounts', DurableAccounts(self.identity))]

    def __enter__(self):
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.stop()

    def client(self) -> TestClient:
        return TestClient(appmod.app, base_url=BASE)

    def start(self, client: TestClient, provider: str):
        return client.get(f'/api/v28/auth/oauth/{provider}/start', follow_redirects=False)

    def callback(self, client: TestClient, provider: str, params: dict):
        if provider == 'apple':
            return client.post('/api/v28/auth/oauth/apple/callback', data=params, follow_redirects=False)
        return client.get(f'/api/v28/auth/oauth/{provider}/callback', params=params, follow_redirects=False)

    def sign_in(self, client: TestClient, provider: str, user: dict):
        start = self.start(client, provider)
        assert start.status_code == 303, start.text
        code, state, query = self.fake.authorize(start.headers['location'], user)
        return start, self.callback(client, provider, {'code': code, 'state': state}), (code, state, query)

    def password_account(self, email: str, password: str = 'correct-horse-battery'):
        account, _token = self.identity.register(email=email, password=password)
        return account


def signin_code(response) -> str | None:
    q = parse_qs(urlsplit(response.headers.get('location', '')).query)
    return (q.get('signin') or [None])[0]


def set_cookies(response) -> str:
    return '; '.join(v for k, v in response.headers.multi_items() if k.lower() == 'set-cookie')


class EveryProviderSignsIn(unittest.TestCase):
    def test_each_provider_signs_a_new_person_in_with_the_session_a_password_login_gets(self):
        for provider in S.PROVIDERS:
            with self.subTest(provider=provider), Harness() as h:
                client = h.client()
                start, back, (code, state, query) = h.sign_in(client, provider, USERS[provider])
                self.assertEqual(back.status_code, 303, back.text)
                self.assertEqual(back.headers['location'], '/')
                cookie = set_cookies(back)
                self.assertIn('148ai_session=', cookie)
                for flag in ('HttpOnly', 'Secure', 'SameSite=strict', 'Path=/'):
                    self.assertIn(flag, cookie)
                me = client.get('/api/v28/me')
                self.assertEqual(me.status_code, 200, me.text)
                account_id = me.json()['id']
                # the same session mechanism as a password login: one creator_sessions row, the token only hashed
                sessions = h.accounts.list_sessions(account_id)
                self.assertEqual(len(sessions), 1)
                self.assertNotIn(client.cookies.get('148ai_session'), repr(h.accounts.__dict__))
                (identity,) = h.repo.identities_for_account(account_id)
                self.assertEqual((identity.provider, identity.account_id), (provider, account_id))
                self.assertEqual(identity.subject, USERS[provider]['sub'] if provider != 'microsoft'
                                 else f"{TENANT}:{USERS[provider]['sub']}")
                self.assertEqual(identity.email, USERS[provider]['email'])
                self.assertEqual(identity.linked_at, h.clock.now())

    def test_the_authorize_request_carries_pkce_state_nonce_and_the_configured_redirect_uri(self):
        with Harness() as h:
            client = h.client()
            for provider in S.PROVIDERS:
                start = h.start(client, provider)
                self.assertEqual(start.status_code, 303)
                q = {k: v[0] for k, v in parse_qs(urlsplit(start.headers['location']).query).items()}
                self.assertEqual(q['redirect_uri'], f'{BASE}/api/v28/auth/oauth/{provider}/callback')
                self.assertEqual((q['response_type'], q['code_challenge_method']), ('code', 'S256'))
                self.assertEqual(len(q['code_challenge']), 43)
                self.assertGreaterEqual(len(q['state']), 43)
                self.assertNotIn('code_verifier', q)
                self.assertEqual('nonce' in q, provider != 'facebook')
                self.assertEqual(q.get('response_mode'), {'apple': 'form_post', 'microsoft': 'query'}.get(provider))
                cookie = set_cookies(start)
                for flag in ('148ai_oauth=', 'HttpOnly', 'Secure', 'SameSite=none', 'Path=/api/v28/auth/oauth/',
                             'Max-Age=600'):
                    self.assertIn(flag, cookie)
                self.assertEqual(start.headers.get('cache-control'), 'no-store')

    def test_nothing_that_could_redeem_a_code_is_stored(self):
        with Harness() as h:
            client = h.client()
            start = h.start(client, 'google')
            q = {k: v[0] for k, v in parse_qs(urlsplit(start.headers['location']).query).items()}
            stored = repr(h.repo._states)
            self.assertNotIn(q['state'], stored)
            self.assertNotIn(q['nonce'], stored)
            self.assertIn(hashlib.sha256(q['state'].encode()).hexdigest(), stored)

    def test_the_same_identity_signs_in_to_the_same_account_again(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'google', USERS['google'])
            first = client.get('/api/v28/me').json()['id']
            client.cookies.clear()
            h.clock.advance(minutes=1)
            _, back, _ = h.sign_in(client, 'google', USERS['google'])
            self.assertEqual(back.headers['location'], '/')
            self.assertEqual(client.get('/api/v28/me').json()['id'], first)
            self.assertEqual(len(h.accounts._accounts), 1)

    def test_a_federated_account_has_no_password(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'google', USERS['google'])
            r = client.post('/api/v28/auth/login', json={'email': USERS['google']['email'], 'password': 'any-password-1'})
            self.assertEqual(r.status_code, 401)

    def test_apple_receives_a_fresh_es256_client_secret(self):
        with Harness() as h:
            h.sign_in(h.client(), 'apple', USERS['apple'])
            (provider, form), = h.fake.token_calls
            header, claims, signing_input, sig = T.split_jwt(form['client_secret'])
            self.assertEqual(header, {'alg': 'ES256', 'kid': APPLE_KID})
            self.assertEqual((claims['iss'], claims['sub'], claims['aud']), (APPLE_TEAM, APPLE_CLIENT, 'https://appleid.apple.com'))
            self.assertEqual(claims['exp'] - claims['iat'], 300)
            der = encode_dss_signature(int.from_bytes(sig[:32], 'big'), int.from_bytes(sig[32:], 'big'))
            APPLE_EC.public_key().verify(der, signing_input, ec.ECDSA(hashes.SHA256()))

    def test_a_pasted_apple_key_with_literal_newlines_is_read(self):
        key = T.load_apple_private_key(APPLE_PEM.replace('\n', '\\n'))
        self.assertEqual(key.private_numbers().private_value, APPLE_EC.private_numbers().private_value)
        with self.assertRaisesRegex(ValueError, 'not a PEM private key') as cm:
            T.load_apple_private_key('-----BEGIN ' + 'PRIVATE KEY-----\nAAAA\n-----END ' + 'PRIVATE KEY-----')  # not a key
        self.assertNotIn('AAAA', str(cm.exception))


class TheIdTokenIsChecked(unittest.TestCase):
    """Each check of verify_id_token, through the real callback: a refused token signs no one in and makes no account."""

    def refused(self, provider: str, *, forge=None, sign_with=None, user=None):
        with Harness() as h:
            if forge:
                h.fake.forge[provider] = forge
            if sign_with:
                h.fake.sign_with[provider] = sign_with
            client = h.client()
            _, back, _ = h.sign_in(client, provider, user or USERS[provider])
            self.assertEqual(back.status_code, 303)
            self.assertEqual(signin_code(back), 'failed', back.headers.get('location'))
            self.assertNotIn('148ai_session=', set_cookies(back))
            self.assertEqual(h.accounts._accounts, {})
            self.assertEqual(h.repo._identities, {})
            return h

    def test_a_token_signed_by_another_key_is_refused(self):
        for provider in ('google', 'apple', 'microsoft'):
            with self.subTest(provider=provider):
                self.refused(provider, sign_with=(ATTACKER_KEY, f'{provider}-2026-11'))

    def test_a_token_for_another_client_is_refused(self):
        for provider in ('google', 'apple', 'microsoft'):
            with self.subTest(provider=provider):
                self.refused(provider, forge=lambda c: {**c, 'aud': 'someone-elses-client'})
        self.refused('google', forge=lambda c: {**c, 'aud': [GOOGLE_CLIENT, 'other'], 'azp': 'other'})

    def test_a_token_with_another_sign_ins_nonce_is_refused(self):
        for provider in ('google', 'apple', 'microsoft'):
            with self.subTest(provider=provider):
                self.refused(provider, forge=lambda c: {**c, 'nonce': 'nonce-of-another-sign-in'})
        self.refused('google', forge=lambda c: {k: v for k, v in c.items() if k != 'nonce'})

    def test_a_token_from_another_issuer_is_refused(self):
        self.refused('google', forge=lambda c: {**c, 'iss': 'https://accounts.evil.example'})
        self.refused('apple', forge=lambda c: {**c, 'iss': 'https://appleid.apple.com.evil.example'})
        other = '00000000-0000-4000-8000-000000000000'
        self.refused('microsoft', forge=lambda c: {**c, 'iss': MS_TEMPLATE.replace('{tenantid}', other)})
        self.refused('microsoft', forge=lambda c: {**c, 'tid': 'not-a-guid',
                                                   'iss': 'https://login.microsoftonline.com/not-a-guid/v2.0'})

    def test_an_expired_or_old_token_is_refused(self):
        self.refused('google', forge=lambda c: {**c, 'exp': c['iat'] - 120})
        self.refused('apple', forge=lambda c: {**c, 'iat': c['iat'] - 3600, 'exp': c['iat'] + 600})
        self.refused('microsoft', forge=lambda c: {**c, 'nbf': c['iat'] + 3600})

    def test_a_rotated_key_is_fetched_once_and_a_forged_kid_does_not_flood_the_provider(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'google', USERS['google'])
            self.assertEqual(h.fake.jwks_fetches['google'], 1)
            h.fake.published['google'].append((ROTATED_KEY, 'google-2026-12'))
            h.fake.sign_with['google'] = (ROTATED_KEY, 'google-2026-12')
            h.clock.advance(minutes=2)
            client.cookies.clear()
            _, back, _ = h.sign_in(client, 'google', {**USERS['google'], 'sub': 'g-2002', 'email': 'noa@gmail.com'})
            self.assertEqual(back.headers['location'], '/')
            self.assertEqual(h.fake.jwks_fetches['google'], 2)          # one refresh for the unknown kid
            h.fake.sign_with['google'] = (ATTACKER_KEY, 'forged-kid')
            for _ in range(3):
                client.cookies.clear()
                _, back, _ = h.sign_in(client, 'google', USERS['google'])
                self.assertEqual(signin_code(back), 'failed')
            self.assertEqual(h.fake.jwks_fetches['google'], 2)          # within the refresh floor: no more fetches

    def test_the_verifier_refuses_unsigned_and_symmetric_tokens(self):
        cache = T.JwksCache('https://keys.example', lambda url: json.dumps({'keys': [public_jwk(KEYS['google'], 'k1')]}).encode())
        claims = {'iss': 'https://accounts.google.com', 'aud': 'c', 'sub': 's', 'iat': 1000, 'exp': 5000, 'nonce': 'n'}
        body = _b64(json.dumps(claims).encode())
        for header in ({'alg': 'none', 'kid': 'k1'}, {'alg': 'HS256', 'kid': 'k1'}):
            token = f"{_b64(json.dumps(header).encode())}.{body}.{_b64(b'x' * 32)}"
            with self.assertRaises(T.TokenRejected) as cm:
                T.verify_id_token(token, jwks=cache, audience='c', nonce='n', now=1000, issuer_ok=lambda c, k: True)
            self.assertEqual(cm.exception.code, 'bad_algorithm')
        for broken in ('a.b', 'not a token', 'a.b.c.d', '!!.??.**'):
            with self.assertRaises(T.TokenRejected):
                T.verify_id_token(broken, jwks=cache, audience='c', nonce='n', now=1000, issuer_ok=lambda c, k: True)
        good = jws(KEYS['google'], 'k1', claims)
        self.assertEqual(T.verify_id_token(good, jwks=cache, audience='c', nonce='n', now=1000,
                                           issuer_ok=lambda c, k: True)['sub'], 's')


class TheStateIsUsedOnce(unittest.TestCase):
    def test_a_replayed_callback_is_refused(self):
        with Harness() as h:
            client = h.client()
            _, back, (code, state, _) = h.sign_in(client, 'google', USERS['google'])
            self.assertEqual(back.headers['location'], '/')
            client.cookies.delete('148ai_session')
            again = h.callback(client, 'google', {'code': code, 'state': state})
            self.assertEqual(signin_code(again), 'expired')
            self.assertNotIn('148ai_session=', set_cookies(again))
            self.assertEqual(len(h.fake.token_calls), 1)            # the replay never reached the token endpoint

    def test_an_expired_state_is_refused(self):
        with Harness() as h:
            client = h.client()
            start = h.start(client, 'microsoft')
            code, state, _ = h.fake.authorize(start.headers['location'], USERS['microsoft'])
            h.clock.advance(minutes=10, seconds=1)
            back = h.callback(client, 'microsoft', {'code': code, 'state': state})
            self.assertEqual(signin_code(back), 'expired')
            self.assertEqual(h.fake.token_calls, [])

    def test_a_callback_in_another_browser_is_refused_and_leaves_the_state_to_its_own(self):
        with Harness() as h:
            mine, theirs = h.client(), h.client()
            start = h.start(mine, 'facebook')
            code, state, _ = h.fake.authorize(start.headers['location'], USERS['facebook'])
            h.start(theirs, 'facebook')                                # the other browser has a binding of its own
            stolen = h.callback(theirs, 'facebook', {'code': code, 'state': state})
            self.assertEqual(signin_code(stolen), 'expired')
            nobinding = h.client()
            self.assertEqual(signin_code(h.callback(nobinding, 'facebook', {'code': code, 'state': state})), 'expired')
            self.assertEqual(h.fake.token_calls, [])
            own = h.callback(mine, 'facebook', {'code': code, 'state': state})
            self.assertEqual(own.headers['location'], '/')

    def test_a_state_of_another_provider_is_refused(self):
        with Harness() as h:
            client = h.client()
            start = h.start(client, 'google')
            code, state, _ = h.fake.authorize(start.headers['location'], USERS['google'])
            self.assertEqual(signin_code(h.callback(client, 'microsoft', {'code': code, 'state': state})), 'expired')

    def test_the_pkce_verifier_reaches_the_token_endpoint(self):
        with Harness() as h:
            client = h.client()
            for provider in S.PROVIDERS:
                client.cookies.clear()
                _, back, (code, state, query) = h.sign_in(client, provider, USERS[provider])
                self.assertEqual(back.headers['location'], '/', provider)
                form = h.fake.token_calls[-1][1]
                self.assertEqual(_b64(hashlib.sha256(form['code_verifier'].encode()).digest()), query['code_challenge'])

    def test_a_cancel_at_the_provider_is_said_and_ends_the_state(self):
        with Harness() as h:
            client = h.client()
            start = h.start(client, 'apple')
            _, state, _ = h.fake.authorize(start.headers['location'], USERS['apple'])
            back = h.callback(client, 'apple', {'error': 'user_cancelled_authorize', 'state': state})
            self.assertEqual(signin_code(back), 'cancelled')
            self.assertEqual(signin_code(h.callback(client, 'apple', {'error': 'x', 'state': state})), 'expired')

    def test_apple_only_answers_by_form_post_and_the_others_only_by_query(self):
        with Harness() as h:
            client = h.client()
            start = h.start(client, 'apple')
            code, state, _ = h.fake.authorize(start.headers['location'], USERS['apple'])
            back = client.get('/api/v28/auth/oauth/apple/callback', params={'code': code, 'state': state},
                              follow_redirects=False)
            self.assertEqual(signin_code(back), 'failed')
            start = h.start(client, 'google')
            code, state, _ = h.fake.authorize(start.headers['location'], USERS['google'])
            back = client.post('/api/v28/auth/oauth/google/callback', data={'code': code, 'state': state},
                               follow_redirects=False)
            self.assertEqual(signin_code(back), 'failed')

    def test_starting_too_many_sign_ins_is_limited(self):
        with Harness() as h:
            client = h.client()
            for _ in range(S.START_LIMIT):
                self.assertEqual(h.start(client, 'google').status_code, 303)
            limited = h.start(client, 'google')
            self.assertEqual(signin_code(limited), 'rate_limited')
            self.assertNotIn('accounts.google.com', limited.headers['location'])
            h.clock.advance(minutes=10, seconds=1)
            self.assertIn('accounts.google.com', h.start(client, 'google').headers['location'])


class TheLinkingRule(unittest.TestCase):
    def test_a_verified_email_links_to_an_account_whose_email_was_verified(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'google', {'sub': 'g-1', 'email': 'dana@contoso.com', 'email_verified': True})
            account = client.get('/api/v28/me').json()
            self.assertTrue(account['email_verified'])
            client.cookies.clear()
            _, back, _ = h.sign_in(client, 'microsoft', {'sub': 'm-1', 'email': 'Dana@Contoso.com', 'xms_edov': True})
            self.assertEqual(back.headers['location'], '/')
            self.assertEqual(client.get('/api/v28/me').json()['id'], account['id'])
            self.assertEqual(sorted(i.provider for i in h.repo.identities_for_account(account['id'])), ['google', 'microsoft'])

    def test_a_new_verified_email_makes_an_account_marked_verified(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'apple', USERS['apple'])
            me = client.get('/api/v28/me').json()
            self.assertEqual((me['email'], me['email_verified'], me['status']), (USERS['apple']['email'], True, 'ACTIVE'))

    def test_an_unverified_email_never_links_and_never_claims_the_address(self):
        cases = {
            'facebook': {'sub': '10150000000000009', 'email': 'owner@example.com'},
            'google': {'sub': 'g-9', 'email': 'owner@example.com', 'email_verified': False},
            'microsoft': {'sub': 'm-9', 'email': 'owner@example.com'},                       # no xms_edov
            'apple': {'sub': 'a-9', 'email': 'owner@example.com', 'email_verified': 'false'},
        }
        for provider, user in cases.items():
            with self.subTest(provider=provider), Harness() as h:
                existing = h.password_account('owner@example.com')
                client = h.client()
                _, back, _ = h.sign_in(client, provider, user)
                self.assertEqual(back.headers['location'], '/')
                me = client.get('/api/v28/me').json()
                self.assertNotEqual(me['id'], existing.id)
                self.assertTrue(S.is_placeholder_email(me['email']), me['email'])
                self.assertFalse(me['email_verified'])
                self.assertEqual(h.repo.identities_for_account(existing.id), ())
                (identity,) = h.repo.identities_for_account(me['id'])
                self.assertEqual((identity.email, identity.email_verified), ('owner@example.com', False))
                self.assertEqual(h.identity.account_by_email('owner@example.com').id, existing.id)

    def test_facebook_alone_never_names_an_account_even_when_the_address_is_free(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'facebook', USERS['facebook'])
            me = client.get('/api/v28/me').json()
            self.assertTrue(S.is_placeholder_email(me['email']))
            self.assertIsNone(h.identity.account_by_email(USERS['facebook']['email']))
            methods = client.get('/api/v28/auth/oauth/identities').json()
            self.assertEqual((methods['password'], methods['email_placeholder']), (False, True))
            self.assertEqual(methods['identities'][0]['email'], USERS['facebook']['email'])

    def test_an_account_whose_email_nobody_verified_needs_its_password_once(self):
        with Harness() as h:
            owner = h.password_account('shai@gmail.com', 'the-owners-password')
            client = h.client()
            _, back, _ = h.sign_in(client, 'google', {'sub': 'g-77', 'email': 'shai@gmail.com', 'email_verified': True})
            self.assertEqual(signin_code(back), 'password_required')
            self.assertNotIn('148ai_session=', set_cookies(back))
            self.assertIn('148ai_oauth_link=', set_cookies(back))
            self.assertIn('Path=/api/v28/auth/', set_cookies(back))
            self.assertEqual(h.repo.identities_for_account(owner.id), ())
            self.assertEqual(client.get('/api/v28/me').status_code, 401)
            login = client.post('/api/v28/auth/login', json={'email': 'shai@gmail.com', 'password': 'the-owners-password'})
            self.assertEqual(login.status_code, 200, login.text)
            self.assertEqual(login.json()['linked_provider'], 'google')
            self.assertIn('148ai_oauth_link=""', set_cookies(login))
            self.assertIsNotNone(h.identity.account_by_id(owner.id).email_verified_at)
            client.cookies.clear()
            _, back, _ = h.sign_in(client, 'google', {'sub': 'g-77', 'email': 'shai@gmail.com', 'email_verified': True})
            self.assertEqual(back.headers['location'], '/')
            self.assertEqual(client.get('/api/v28/me').json()['id'], owner.id)

    def test_a_pending_link_is_for_that_account_once_and_expires(self):
        with Harness() as h:
            owner = h.password_account('shai@gmail.com', 'the-owners-password')
            h.password_account('other@example.com', 'another-password')
            client = h.client()
            h.sign_in(client, 'google', {'sub': 'g-78', 'email': 'shai@gmail.com', 'email_verified': True})
            other = client.post('/api/v28/auth/login', json={'email': 'other@example.com', 'password': 'another-password'})
            self.assertNotIn('linked_provider', other.json())
            self.assertEqual(h.repo.identities_for_account(owner.id), ())
            client.cookies.clear()
            h.sign_in(client, 'google', {'sub': 'g-78', 'email': 'shai@gmail.com', 'email_verified': True})
            h.clock.advance(minutes=10, seconds=1)
            late = client.post('/api/v28/auth/login', json={'email': 'shai@gmail.com', 'password': 'the-owners-password'})
            self.assertEqual(late.status_code, 200)
            self.assertNotIn('linked_provider', late.json())
            self.assertEqual(h.repo.identities_for_account(owner.id), ())

    def test_another_account_can_neither_use_nor_burn_a_pending_link(self):
        with Harness() as h:
            owner = h.password_account('shai@gmail.com', 'the-owners-password')
            other = h.password_account('other@example.com', 'another-password')
            waiting = h.service.resolve(S.VerifiedIdentity('google', 'g-90', 'shai@gmail.com', True), now=h.clock.now())
            self.assertEqual(waiting.outcome, 'password_required')
            self.assertIsNone(h.service.complete_pending_link(waiting.pending_link_token, account_id=other.id))
            self.assertEqual(h.service.complete_pending_link(waiting.pending_link_token, account_id=owner.id), 'google')
            self.assertIsNone(h.service.complete_pending_link(waiting.pending_link_token, account_id=owner.id))

    def test_an_account_that_cannot_sign_in_is_not_signed_in_through_a_provider(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'google', USERS['google'])
            account_id = client.get('/api/v28/me').json()['id']
            h.accounts.set_account_status(account_id, 'SUSPENDED', h.clock.now().isoformat())
            client.cookies.clear()
            _, back, _ = h.sign_in(client, 'google', USERS['google'])
            self.assertEqual(signin_code(back), 'unavailable')
            self.assertNotIn('148ai_session=', set_cookies(back))


class TwoAccountsNeverSeeEachOther(unittest.TestCase):
    def test_each_account_lists_and_removes_only_its_own_identities(self):
        with Harness() as h:
            a, b = h.client(), h.client()
            h.sign_in(a, 'google', USERS['google'])
            h.sign_in(b, 'facebook', USERS['facebook'])
            mine = a.get('/api/v28/auth/oauth/identities').json()['identities']
            theirs = b.get('/api/v28/auth/oauth/identities').json()['identities']
            self.assertEqual([i['provider'] for i in mine], ['google'])
            self.assertEqual([i['provider'] for i in theirs], ['facebook'])
            self.assertNotIn(USERS['facebook']['email'], json.dumps(mine))
            self.assertNotIn('subject', json.dumps(mine))
            refused = a.delete('/api/v28/auth/oauth/identities/facebook', headers={'Origin': BASE})
            self.assertEqual(refused.status_code, 404)
            self.assertEqual(len(b.get('/api/v28/auth/oauth/identities').json()['identities']), 1)
            self.assertEqual(h.client().get('/api/v28/auth/oauth/identities').status_code, 401)

    def test_the_last_way_in_is_never_removed_and_a_cookie_removal_must_be_same_origin(self):
        with Harness() as h:
            client = h.client()
            h.sign_in(client, 'google', {'sub': 'g-5', 'email': 'tal@gmail.com', 'email_verified': True})
            self.assertEqual(client.delete('/api/v28/auth/oauth/identities/google').status_code, 403)
            last = client.delete('/api/v28/auth/oauth/identities/google', headers={'Origin': BASE})
            self.assertEqual(last.status_code, 409)
            self.assertEqual(last.json()['detail']['error'], 'last_sign_in_method')
            client.cookies.clear()
            h.sign_in(client, 'apple', {'sub': 'a-5', 'email': 'tal@gmail.com', 'email_verified': 'true'})
            ok = client.delete('/api/v28/auth/oauth/identities/google', headers={'Origin': BASE})
            self.assertEqual(ok.json(), {'unlinked': True, 'provider': 'google'})


class OnlyConfiguredProvidersAreOffered(unittest.TestCase):
    def test_an_unconfigured_provider_is_not_offered_and_its_routes_answer_a_clear_error(self):
        env = full_env(OMNI_OAUTH_APPLE_CLIENT_ID=None, OMNI_OAUTH_APPLE_TEAM_ID=None, OMNI_OAUTH_APPLE_KEY_ID=None,
                       OMNI_OAUTH_APPLE_PRIVATE_KEY=None, OMNI_OAUTH_FACEBOOK_APP_ID=None,
                       OMNI_OAUTH_FACEBOOK_APP_SECRET=None)
        with Harness(env) as h:
            client = h.client()
            offered = client.get('/api/v28/auth/oauth/providers').json()['providers']
            self.assertEqual([p['key'] for p in offered], ['google', 'microsoft'])
            self.assertEqual(offered[0]['start'], '/api/v28/auth/oauth/google/start')
            for path in ('/api/v28/auth/oauth/apple/start', '/api/v28/auth/oauth/facebook/callback?code=x&state=y'):
                r = client.get(path, follow_redirects=False)
                self.assertEqual(r.status_code, 503, path)
                self.assertEqual(r.json()['error'], 'oauth_provider_not_configured')
            r = client.post('/api/v28/auth/oauth/apple/callback', data={'code': 'x', 'state': 'y'}, follow_redirects=False)
            self.assertEqual(r.status_code, 503)
            self.assertEqual(client.get('/api/v28/auth/oauth/github/start', follow_redirects=False).status_code, 404)

    def test_a_provider_with_some_variables_is_incomplete_and_not_offered(self):
        config = S.load_config(full_env(OMNI_OAUTH_GOOGLE_CLIENT_SECRET=None), production=True)
        self.assertEqual(config.providers['google'].status, 'INCOMPLETE')
        self.assertEqual(config.providers['google'].missing, ('OMNI_OAUTH_GOOGLE_CLIENT_SECRET',))
        self.assertNotIn('google', config.enabled())
        self.assertEqual(S.load_config({}, production=True).enabled(), ())

    def test_without_a_public_https_address_nothing_is_offered(self):
        for base in (None, 'http://148aiv28.vercel.app', 'https://148aiv28.vercel.app/app', 'https://x.example/?a=1',
                     'https://user:pw@x.example', 'not an address'):
            with self.subTest(base=base):
                config = S.load_config(full_env(OMNI_PUBLIC_BASE_URL=base), production=True)
                self.assertEqual(config.enabled(), ())
                self.assertTrue(config.base_problem)
        ok = S.load_config(full_env(OMNI_PUBLIC_BASE_URL='https://148aiv28.vercel.app/'), production=True)
        self.assertEqual(ok.redirect_uri('google'), 'https://148aiv28.vercel.app/api/v28/auth/oauth/google/callback')
        self.assertEqual(S.load_config(full_env(OMNI_PUBLIC_BASE_URL='http://localhost:8000'), production=False).base_url,
                         'http://localhost:8000')

    def test_a_wrong_paste_is_named_on_the_status(self):
        config = S.load_config(full_env(OMNI_OAUTH_GOOGLE_CLIENT_ID='my-client', OMNI_OAUTH_APPLE_PRIVATE_KEY='nonsense',
                                        OMNI_OAUTH_MICROSOFT_CLIENT_ID='Not-A-Guid'), production=True)
        for provider in ('google', 'apple', 'microsoft'):
            self.assertEqual(config.providers[provider].status, 'INVALID', provider)
        self.assertIn('apps.googleusercontent.com', config.providers['google'].problem)
        self.assertEqual(config.enabled(), ('facebook',))

    def test_the_redirect_uri_never_comes_from_the_request(self):
        with Harness() as h:
            client = h.client()
            r = client.get('/api/v28/auth/oauth/google/start', headers={'Host': 'evil.example',
                                                                       'X-Forwarded-Host': 'evil.example'},
                           follow_redirects=False)
            q = parse_qs(urlsplit(r.headers['location']).query)
            self.assertEqual(q['redirect_uri'], [f'{BASE}/api/v28/auth/oauth/google/callback'])

    def test_the_owner_sees_which_providers_are_on_and_nobody_else_does(self):
        with Harness(full_env(OMNI_OAUTH_FACEBOOK_APP_SECRET=None)) as h:
            owner, stranger = h.client(), h.client()
            h.sign_in(owner, 'google', USERS['google'])
            h.sign_in(stranger, 'apple', USERS['apple'])
            owner_id = owner.get('/api/v28/me').json()['id']
            env = {**full_env(OMNI_OAUTH_FACEBOOK_APP_SECRET=None), 'OMNI_FOUNDER_ACCOUNT_IDS': owner_id}
            with patch.dict(os.environ, env, clear=False):
                os.environ.pop('OMNI_OAUTH_FACEBOOK_APP_SECRET', None)
                status = owner.get('/api/v28/auth/oauth/status')
                self.assertEqual(stranger.get('/api/v28/auth/oauth/status').status_code, 403)
            self.assertEqual(h.client().get('/api/v28/auth/oauth/status').status_code, 401)
            self.assertEqual(status.status_code, 200, status.text)
            rows = {p['provider']: p for p in status.json()['providers']}
            self.assertEqual(rows['google']['status'], 'ON')
            self.assertEqual(rows['facebook']['status'], 'INCOMPLETE')
            self.assertEqual(rows['facebook']['missing'], ['OMNI_OAUTH_FACEBOOK_APP_SECRET'])
            self.assertEqual(rows['apple']['redirect_uri'], f'{BASE}/api/v28/auth/oauth/apple/callback')
            self.assertEqual(rows['apple']['callback_method'], 'POST')
            text = status.text
            for secret in (*CLIENT_SECRETS.values(), APPLE_PEM.splitlines()[1]):
                self.assertNotIn(secret, text)


class NothingSecretIsLogged(unittest.TestCase):
    def test_a_whole_sign_in_with_every_provider_logs_no_token_code_secret_or_address(self):
        with Harness() as h, self.assertLogs('omni_prod', level='DEBUG') as logs:
            client = h.client()
            seen = []
            for provider in S.PROVIDERS:
                client.cookies.clear()
                start, back, (code, state, query) = h.sign_in(client, provider, USERS[provider])
                seen += [code, state, query.get('nonce') or state, query['code_challenge'], USERS[provider]['email'],
                         USERS[provider]['sub'], client.cookies.get('148ai_session') or 'none']
            h.fake.forge['google'] = lambda c: {**c, 'aud': 'other'}
            client.cookies.clear()
            h.sign_in(client, 'google', USERS['google'])
        text = '\n'.join(logs.output)
        self.assertIn('social sign-in google: created', text)
        self.assertIn('id_token bad_audience', text)
        for value in seen + [*CLIENT_SECRETS.values(), APPLE_PEM.splitlines()[1]]:
            self.assertNotIn(value, text)
        self.assertNotIn('fbtok_', text)
        self.assertNotIn('eyJ', text)                                     # no JWT


NODE_HARNESS = r"""
const api = require(process.argv[1]);
class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.attrs = {}; this.dataset = {}; this.hidden = true; this.textContent = ''; this.className = ''; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  appendChild(c) { this.children.push(c); return c; }
  append(...cs) { this.children.push(...cs); }
  replaceChildren() { this.children = []; }
  set href(v) { this.attrs.href = v; } get href() { return this.attrs.href; }
}
const doc = { documentElement: { lang: process.argv[2] }, createElement: t => new El(t), createElementNS: (ns, t) => new El(t) };
const box = new El('div');
const keys = api.offered({ providers: [{ key: 'facebook' }, { key: 'github' }, { key: 'google' }, { key: 'microsoft' }, null] });
api.render(doc, box, keys);
const out = { keys, hidden: box.hidden, role: box.attrs.role, label: box.attrs['aria-label'],
  links: box.children.filter(c => c.tagName === 'a').map(a => ({ href: a.href, cls: a.className,
    text: a.children[1].textContent, svgHidden: a.children[0].attrs['aria-hidden'], shapes: a.children[0].children.length })),
  or: box.children[box.children.length - 1].textContent,
  messages: Object.fromEntries(JSON.parse(process.argv[3]).map(c => [c, api.messageFor(c, 'google', process.argv[2])])),
  unknown: api.messageFor('<script>', 'google', process.argv[2]), none: (api.render(doc, box, []), box.hidden) };
process.stdout.write(JSON.stringify(out));
"""


class TheSignInCardButtons(unittest.TestCase):
    CODES = sorted({c.code for c in (S.StateRejected, S.ProviderDenied, S.ProviderFailed, S.AccountUnavailable,
                                     S.IdentityConflict, S.RateLimited, S.ProviderNotConfigured)} | {'password_required'})

    def run_card(self, lang: str) -> dict:
        out = subprocess.run(['node', '-e', NODE_HARNESS, str(ROOT / 'omni_prod/assets/social-signin.js'), lang,
                              json.dumps(self.CODES)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_only_offered_providers_render_in_the_fixed_order_as_links_with_their_marks(self):
        card = self.run_card('he')
        self.assertEqual(card['keys'], ['google', 'microsoft', 'facebook'])
        self.assertFalse(card['hidden'])
        self.assertEqual((card['role'], card['label']), ('group', 'כניסה מהירה'))
        self.assertEqual([l['href'] for l in card['links']], [f'/api/v28/auth/oauth/{k}/start' for k in card['keys']])
        self.assertEqual(card['links'][0]['text'], 'המשך עם Google')
        self.assertEqual(card['links'][0]['cls'], 'socialBtn socialBtn-google')
        self.assertEqual([l['shapes'] for l in card['links']], [4, 4, 1])
        self.assertTrue(all(l['svgHidden'] == 'true' for l in card['links']))
        self.assertEqual(card['or'], 'או עם אימייל וסיסמה')
        self.assertTrue(card['none'])

    def test_every_code_the_server_sends_back_is_a_plain_sentence_in_three_languages(self):
        for lang in ('he', 'en', 'ar'):
            with self.subTest(lang=lang):
                card = self.run_card(lang)
                for code, said in card['messages'].items():
                    self.assertTrue(said and said['text'], (lang, code))
                    self.assertNotEqual(code, said['text'])
                    self.assertNotRegex(said['text'], r'\b[a-z]+_[a-z_]+\b')     # never a code word like rate_limited
                    for word in ('OAuth', 'token', 'state', 'nonce', 'PKCE', 'callback', 'ID'):
                        self.assertNotIn(word, said['text'], (lang, code))
                self.assertIsNone(card['unknown'])
                self.assertTrue(card['messages']['password_required']['note'])

    def test_the_page_loads_the_card_files_and_the_server_serves_them(self):
        html = (ROOT / 'omni_prod/assets/index.html').read_text(encoding='utf-8')
        self.assertIn('<div class="socialSignin" id="socialSignin" hidden></div>', html)
        self.assertLess(html.index('id="socialSignin"'), html.index('id="email"'))
        client = TestClient(appmod.app)
        page = client.get('/').text
        for name, kind in (('social-signin.js', 'javascript'), ('social-signin.css', 'text/css')):
            self.assertRegex(page, rf'/assets/{name}\?v=[0-9a-f]{{12}}"')
            served = client.get(f'/assets/{name}')
            self.assertEqual(served.status_code, 200)
            self.assertIn(kind, served.headers['content-type'])
        css = (ROOT / 'omni_prod/assets/social-signin.css').read_text(encoding='utf-8')
        self.assertIn('min-height:44px', css)
        self.assertIn('.socialSignin[hidden]{display:none}', css)


if __name__ == '__main__':
    logging.basicConfig()
    unittest.main()
