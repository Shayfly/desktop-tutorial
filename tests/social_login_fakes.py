"""The four sign-in providers as their endpoints behave for the social sign-in flow, on this machine (no network):
locally generated keys, a local JWKS, codes bound to the client, the redirect URI and the PKCE challenge and redeemed
once, Apple's client secret JWT verified with Apple's (local) public key, Graph /me checking appsecret_proof. Used by
tests/test_social_login.py and tests/test_social_login_pg.py. A URL it does not know raises (KeyError): any other host
would be a network call."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from omni_prod import oidc_tokens as T
from omni_prod import social_login as S

ROOT = Path(__file__).resolve().parents[1]
SECRET = 'social-login-test-secret-' + 'k' * 40
BASE = 'https://testserver'
GOOGLE_CLIENT = '123456789012-abcdefghijk.apps.googleusercontent.com'
MICROSOFT_CLIENT = '11111111-2222-4333-8444-555555555555'
APPLE_CLIENT = 'com.example148.signin'
APPLE_TEAM, APPLE_KID = 'TEAMID1234', 'KEYID12345'
FACEBOOK_APP = '1234567890123'
TENANT = '72f988bf-86f1-41af-91ab-2d7cd011db47'
CLIENT_SECRETS = {'google': 'google-secret-value-0001', 'microsoft': 'microsoft-secret-value-0002',
                  'facebook': 'facebook-secret-value-0003'}
MS_TEMPLATE = 'https://login.microsoftonline.com/{tenantid}/v2.0'


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def _rsa() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


KEYS = {p: _rsa() for p in ('google', 'apple', 'microsoft')}
ATTACKER_KEY, ROTATED_KEY = _rsa(), _rsa()
APPLE_EC = ec.generate_private_key(ec.SECP256R1())
APPLE_PEM = APPLE_EC.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()).decode()


def public_jwk(key, kid: str) -> dict:
    nums = key.public_key().public_numbers()
    return {'kty': 'RSA', 'kid': kid, 'use': 'sig', 'alg': 'RS256',
            'n': _b64(nums.n.to_bytes((nums.n.bit_length() + 7) // 8, 'big')),
            'e': _b64(nums.e.to_bytes((nums.e.bit_length() + 7) // 8, 'big'))}


def jws(key, kid: str, claims: dict, alg: str = 'RS256') -> str:
    head = _b64(json.dumps({'alg': alg, 'kid': kid, 'typ': 'JWT'}).encode())
    body = _b64(json.dumps(claims).encode())
    sig = key.sign(f'{head}.{body}'.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f'{head}.{body}.{_b64(sig)}'


def full_env(**overrides) -> dict:
    env = {
        'OMNI_PUBLIC_BASE_URL': BASE,
        'OMNI_OAUTH_GOOGLE_CLIENT_ID': GOOGLE_CLIENT, 'OMNI_OAUTH_GOOGLE_CLIENT_SECRET': CLIENT_SECRETS['google'],
        'OMNI_OAUTH_APPLE_CLIENT_ID': APPLE_CLIENT, 'OMNI_OAUTH_APPLE_TEAM_ID': APPLE_TEAM,
        'OMNI_OAUTH_APPLE_KEY_ID': APPLE_KID, 'OMNI_OAUTH_APPLE_PRIVATE_KEY': APPLE_PEM,
        'OMNI_OAUTH_MICROSOFT_CLIENT_ID': MICROSOFT_CLIENT,
        'OMNI_OAUTH_MICROSOFT_CLIENT_SECRET': CLIENT_SECRETS['microsoft'],
        'OMNI_OAUTH_FACEBOOK_APP_ID': FACEBOOK_APP, 'OMNI_OAUTH_FACEBOOK_APP_SECRET': CLIENT_SECRETS['facebook'],
    }
    env.update(overrides)
    return {k: v for k, v in env.items() if v is not None}


class Clock:
    def __init__(self):
        self.value = datetime(2026, 11, 26, 10, 0, tzinfo=timezone.utc)

    def now(self):
        return self.value

    def timestamp(self):
        return self.value.timestamp()

    def advance(self, **kw):
        self.value += timedelta(**kw)


class FakeProviders:
    """The four providers' endpoints for this flow, on this machine (the module docstring)."""

    ENDPOINTS = {
        ('accounts.google.com', '/o/oauth2/v2/auth'): ('google', 'authorize'),
        ('oauth2.googleapis.com', '/token'): ('google', 'token'),
        ('www.googleapis.com', '/oauth2/v3/certs'): ('google', 'jwks'),
        ('login.microsoftonline.com', '/common/oauth2/v2.0/authorize'): ('microsoft', 'authorize'),
        ('login.microsoftonline.com', '/common/oauth2/v2.0/token'): ('microsoft', 'token'),
        ('login.microsoftonline.com', '/common/discovery/v2.0/keys'): ('microsoft', 'jwks'),
        ('appleid.apple.com', '/auth/authorize'): ('apple', 'authorize'),
        ('appleid.apple.com', '/auth/token'): ('apple', 'token'),
        ('appleid.apple.com', '/auth/keys'): ('apple', 'jwks'),
        ('www.facebook.com', '/v23.0/dialog/oauth'): ('facebook', 'authorize'),
        ('graph.facebook.com', '/v23.0/oauth/access_token'): ('facebook', 'token'),
        ('graph.facebook.com', '/v23.0/me'): ('facebook', 'me'),
    }
    ISSUER = {'google': 'https://accounts.google.com', 'apple': 'https://appleid.apple.com'}

    def __init__(self, clock: Clock):
        self.clock = clock
        self.kid = {p: f'{p}-2026-11' for p in KEYS}
        self.published = {p: [(KEYS[p], self.kid[p])] for p in KEYS}
        self.codes: dict[str, dict] = {}
        self.fb_tokens: dict[str, dict] = {}
        self.jwks_fetches = {p: 0 for p in KEYS}
        self.token_calls: list[tuple[str, dict]] = []
        self.forge: dict = {}            # provider -> claims -> claims
        self.sign_with: dict = {}        # provider -> (private key, kid)

    def authorize(self, url: str, user: dict) -> tuple[str, str, dict]:
        """The person signs in at the provider and is sent back with a code bound to what our start asked for."""
        parts = urlsplit(url)
        provider, kind = self.ENDPOINTS[(parts.hostname, parts.path)]
        assert kind == 'authorize', url
        q = {k: v[0] for k, v in parse_qs(parts.query, strict_parsing=True).items()}
        code = 'c_' + secrets.token_urlsafe(24)
        self.codes[code] = {'provider': provider, 'client_id': q['client_id'], 'redirect_uri': q['redirect_uri'],
                            'challenge': q.get('code_challenge'), 'method': q.get('code_challenge_method'),
                            'nonce': q.get('nonce'), 'user': dict(user), 'used': False}
        return code, q['state'], q

    def __call__(self, method, url, headers, body):
        parts = urlsplit(url)
        provider, kind = self.ENDPOINTS[(parts.hostname, parts.path)]
        if kind == 'jwks':
            self.jwks_fetches[provider] += 1
            keys = [public_jwk(k, kid) for k, kid in self.published[provider]]
            if provider == 'microsoft':
                for k in keys:
                    k['issuer'] = MS_TEMPLATE
            return S.HttpResponse(200, json.dumps({'keys': keys}).encode())
        if kind == 'token':
            return self._token(provider, method, headers, body)
        if kind == 'me':
            return self._me(parts)
        raise AssertionError(f'unexpected call {method} {url}')

    @staticmethod
    def _err(error, status=400):
        return S.HttpResponse(status, json.dumps({'error': error}).encode())

    def _token(self, provider, method, headers, body):
        assert method == 'POST' and headers.get('Content-Type') == 'application/x-www-form-urlencoded'
        form = {k: v[0] for k, v in parse_qs(body.decode(), strict_parsing=True).items()}
        self.token_calls.append((provider, form))
        info = self.codes.get(form.get('code', ''))
        if info is None or info['used'] or info['provider'] != provider:
            return self._err('invalid_grant')
        info['used'] = True                                      # a code is redeemed once
        if form.get('client_id') != info['client_id'] or form.get('redirect_uri') != info['redirect_uri']:
            return self._err('invalid_grant')
        verifier = form.get('code_verifier', '')
        if info['method'] != 'S256' or _b64(hashlib.sha256(verifier.encode()).digest()) != info['challenge']:
            return self._err('invalid_grant')                    # PKCE, as RFC 7636 section 4.6
        if not self._client_ok(provider, form):
            return self._err('invalid_client', 401)
        if provider == 'facebook':
            token = 'fbtok_' + secrets.token_urlsafe(16)
            self.fb_tokens[token] = info['user']
            return S.HttpResponse(200, json.dumps({'access_token': token, 'token_type': 'bearer'}).encode())
        return S.HttpResponse(200, json.dumps({'access_token': 'at_' + secrets.token_urlsafe(12), 'token_type': 'Bearer',
                                               'expires_in': 3600, 'id_token': self.id_token(provider, info)}).encode())

    def _client_ok(self, provider, form) -> bool:
        if provider != 'apple':
            return form.get('client_secret') == CLIENT_SECRETS[provider]
        token = form.get('client_secret', '')
        try:
            header, claims, signing_input, sig = T.split_jwt(token)
            der = encode_dss_signature(int.from_bytes(sig[:32], 'big'), int.from_bytes(sig[32:], 'big'))
            APPLE_EC.public_key().verify(der, signing_input, ec.ECDSA(hashes.SHA256()))
        except Exception:
            return False
        now = int(self.clock.timestamp())
        return (header == {'alg': 'ES256', 'kid': APPLE_KID} and claims.get('iss') == APPLE_TEAM
                and claims.get('sub') == form.get('client_id') and claims.get('aud') == 'https://appleid.apple.com'
                and claims['iat'] <= now + 60 and claims['exp'] > now and claims['exp'] - claims['iat'] <= 15_777_000)

    def _me(self, parts):
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        user = self.fb_tokens.get(q.get('access_token', ''))
        if user is None:
            return self._err({'type': 'OAuthException', 'code': 190})
        proof = hmac.new(CLIENT_SECRETS['facebook'].encode(), q['access_token'].encode(), hashlib.sha256).hexdigest()
        if q.get('appsecret_proof') != proof or q.get('fields') != 'id,name,email':
            return self._err({'type': 'GraphMethodException', 'code': 100})
        out = {'id': user['sub'], 'name': user.get('name', 'Dana')}
        if user.get('email'):
            out['email'] = user['email']
        return S.HttpResponse(200, json.dumps(out).encode())

    def id_token(self, provider, info) -> str:
        now, user = int(self.clock.timestamp()), info['user']
        claims = {'aud': info['client_id'], 'sub': user['sub'], 'iat': now, 'exp': now + 3600, 'nonce': info['nonce']}
        if user.get('email') is not None:
            claims['email'] = user['email']
        if provider == 'google':
            claims.update(iss=self.ISSUER['google'], azp=info['client_id'], email_verified=user.get('email_verified', True))
        elif provider == 'apple':
            claims.update(iss=self.ISSUER['apple'], email_verified=user.get('email_verified', 'true'),
                          is_private_email='false')
        else:
            tid = user.get('tid', TENANT)
            claims.update(iss=MS_TEMPLATE.replace('{tenantid}', tid), tid=tid)
            if 'xms_edov' in user:
                claims['xms_edov'] = user['xms_edov']
        if provider in self.forge:
            claims = self.forge[provider](claims)
        key, kid = self.sign_with.get(provider, (KEYS[provider], self.kid[provider]))
        return jws(key, kid, claims)


USERS = {
    'google': {'sub': 'g-1001', 'email': 'dana@gmail.com', 'email_verified': True},
    'apple': {'sub': '001234.apple.subject', 'email': 'xyz@privaterelay.appleid.com', 'email_verified': 'true'},
    'microsoft': {'sub': 'ms-sub-1', 'email': 'dana@contoso.com', 'xms_edov': True},
    'facebook': {'sub': '10150000000000001', 'email': 'dana@example.com'},
}
