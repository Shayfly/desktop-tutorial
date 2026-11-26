"""Social sign-in tokens (the owner, 2026-11-26: "החיבור הזה בכניסה כמו קישור דרך גוגל, פייסבוק וכל השאר").

Two jobs, each check written out on its own line so a negative control can remove it and a test sees the hole
(tests/negative_controls/social_login.json):

* verify_id_token -- an OpenID Connect ID token (a signed JWT) from Google, Microsoft or Apple. RS256 only; the key is
  chosen by `kid` from the provider's key set (JWKS), with ONE forced refresh when the kid is unknown (key rotation);
  then the issuer, the audience (and azp), exp, iat, nbf and the nonce of this sign-in. Any failure raises
  TokenRejected with one fixed code. The token itself is never put in an exception or a log line.
* apple_client_secret -- the short-lived ES256 JWT that Sign in with Apple takes as client_secret, signed with the
  .p8 key the owner downloads from the Apple Developer account.

JwksCache fetches a provider's key set through a fetch function the caller gives (urllib in production, a local dict
in the tests: no network there) and keeps it for an hour; an unknown kid refreshes it at most once a minute, so a
stream of forged kids cannot turn into a stream of requests to the provider.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import threading
import time
from typing import Callable, Mapping

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

__all__ = ['APPLE_AUDIENCE', 'JwksCache', 'TokenRejected', 'apple_client_secret', 'b64url_decode', 'b64url_encode',
           'load_apple_private_key', 'parse_jwks', 'rsa_key_from_jwk', 'split_jwt', 'verify_id_token']

MAX_TOKEN_CHARS = 16_384
MAX_JWKS_KEYS = 50
LEEWAY_SECONDS = 60                   # clock difference tolerated between us and the provider
MAX_TOKEN_AGE_SECONDS = 600           # we redeem the code ourselves at once: an older iat is not this sign-in
MIN_RSA_BITS = 2048
APPLE_AUDIENCE = 'https://appleid.apple.com'
_B64URL = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_')


class TokenRejected(ValueError):
    """An ID token that must not sign anyone in. `code` is one fixed word; the message never holds the token."""

    def __init__(self, code: str, detail: str = '') -> None:
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code = code


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')


def b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text or not set(text) <= _B64URL or len(text) % 4 == 1:
        raise TokenRejected('malformed', 'not base64url')
    try:
        return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise TokenRejected('malformed', 'not base64url') from exc


def _json_object(raw: bytes, part: str) -> dict:
    try:
        value = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as exc:
        raise TokenRejected('malformed', f'the {part} is not JSON') from exc
    if not isinstance(value, dict):
        raise TokenRejected('malformed', f'the {part} is not a JSON object')
    return value


def split_jwt(token: str) -> tuple[dict, dict, bytes, bytes]:
    """(header, claims, signing input, signature) of a compact JWS, or TokenRejected('malformed')."""
    if not isinstance(token, str) or len(token) > MAX_TOKEN_CHARS or token.count('.') != 2:
        raise TokenRejected('malformed', 'not a compact JWS')
    head, body, sig = token.split('.')
    header = _json_object(b64url_decode(head), 'header')
    claims = _json_object(b64url_decode(body), 'claims')
    return header, claims, f'{head}.{body}'.encode('ascii'), b64url_decode(sig)


def parse_jwks(raw: bytes) -> tuple[dict, ...]:
    """The keys of a JWKS document. Anything else raises: a provider's key set is never guessed."""
    try:
        doc = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError, AttributeError) as exc:
        raise TokenRejected('unknown_key', 'the key set is not JSON') from exc
    keys = doc.get('keys') if isinstance(doc, dict) else None
    if not isinstance(keys, list) or not keys or len(keys) > MAX_JWKS_KEYS or not all(isinstance(k, dict) for k in keys):
        raise TokenRejected('unknown_key', 'the key set has no usable keys')
    return tuple(keys)


def rsa_key_from_jwk(jwk: Mapping) -> rsa.RSAPublicKey:
    if jwk.get('kty') != 'RSA':
        raise TokenRejected('unknown_key', 'the key is not RSA')
    if jwk.get('use') not in (None, 'sig'):
        raise TokenRejected('unknown_key', 'the key is not a signing key')
    n = int.from_bytes(b64url_decode(str(jwk.get('n', ''))), 'big')
    e = int.from_bytes(b64url_decode(str(jwk.get('e', ''))), 'big')
    if n.bit_length() < MIN_RSA_BITS or e < 3 or e % 2 == 0:
        raise TokenRejected('unknown_key', 'the RSA key is too weak')
    return rsa.RSAPublicNumbers(e, n).public_key()


class JwksCache:
    """A provider's signing keys, fetched by `fetch(url) -> bytes` and kept for TTL_SECONDS."""

    TTL_SECONDS = 3600
    REFRESH_FLOOR_SECONDS = 60

    def __init__(self, url: str, fetch: Callable[[str], bytes], *, clock: Callable[[], float] = time.time) -> None:
        self.url = url
        self._fetch = fetch
        self._clock = clock
        self._keys: tuple[dict, ...] = ()
        self._fetched_at: float | None = None
        self._lock = threading.Lock()

    def keys(self, *, refresh: bool = False) -> tuple[dict, ...]:
        with self._lock:
            now = self._clock()
            age = None if self._fetched_at is None else now - self._fetched_at
            if age is None or age >= self.TTL_SECONDS or (refresh and age >= self.REFRESH_FLOOR_SECONDS):
                self._keys = parse_jwks(self._fetch(self.url))
                self._fetched_at = now
            return self._keys


def _find_key(keys: tuple[dict, ...], kid: str) -> dict | None:
    return next((k for k in keys if k.get('kid') == kid), None)


def _number(claims: Mapping, name: str, *, required: bool) -> int | None:
    value = claims.get(name)
    if value is None:
        if required:
            raise TokenRejected('malformed', f'no {name}')
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TokenRejected('malformed', f'{name} is not a number')
    return int(value)


def _check_audience(claims: Mapping, audience: str) -> None:
    aud = claims.get('aud')
    if isinstance(aud, str):
        audiences = [aud]
    elif isinstance(aud, list) and all(isinstance(a, str) for a in aud):
        audiences = aud
    else:
        audiences = []
    if audience not in audiences:
        raise TokenRejected('bad_audience')
    azp = claims.get('azp')
    if len(audiences) > 1 and azp != audience:                 # OIDC Core 3.1.3.7, rules 4 and 5
        raise TokenRejected('bad_audience', 'several audiences and azp is not this client')
    if azp is not None and azp != audience:
        raise TokenRejected('bad_audience', 'azp names another client')


def _check_times(claims: Mapping, now: int) -> None:
    exp = _number(claims, 'exp', required=True)
    if now >= exp + LEEWAY_SECONDS:
        raise TokenRejected('expired')
    iat = _number(claims, 'iat', required=True)
    if iat > now + LEEWAY_SECONDS:
        raise TokenRejected('not_yet_valid', 'issued in the future')
    if now - iat > MAX_TOKEN_AGE_SECONDS + LEEWAY_SECONDS:
        raise TokenRejected('expired', 'issued too long ago for this sign-in')
    nbf = _number(claims, 'nbf', required=False)
    if nbf is not None and nbf > now + LEEWAY_SECONDS:
        raise TokenRejected('not_yet_valid')


def verify_id_token(token: str, *, jwks: JwksCache, audience: str, nonce: str, now: int,
                    issuer_ok: Callable[[Mapping, Mapping], bool], algorithms: tuple[str, ...] = ('RS256',)) -> dict:
    """The claims of `token` when every check passes; TokenRejected(code) at the first that does not.

    issuer_ok(claims, jwk) decides the issuer: a fixed value for Google and Apple, the tenant template for Microsoft.
    """
    if not audience or not nonce:
        raise ValueError('verify_id_token needs the client id and the nonce of this sign-in')
    header, claims, signing_input, signature = split_jwt(token)
    alg = header.get('alg')
    if alg not in algorithms:
        raise TokenRejected('bad_algorithm', f'alg {alg!r} is not allowed')
    if header.get('crit') is not None:
        raise TokenRejected('malformed', 'critical header parameters are not supported')
    kid = header.get('kid')
    if not isinstance(kid, str) or not kid:
        raise TokenRejected('unknown_key', 'no kid')
    jwk = _find_key(jwks.keys(), kid) or _find_key(jwks.keys(refresh=True), kid)
    if jwk is None:
        raise TokenRejected('unknown_key', 'the kid is not in the provider key set')
    if jwk.get('alg') not in (None, alg):
        raise TokenRejected('unknown_key', 'the key is for another algorithm')
    key = rsa_key_from_jwk(jwk)
    try:
        key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise TokenRejected('bad_signature') from exc
    if not issuer_ok(claims, jwk):
        raise TokenRejected('bad_issuer')
    _check_audience(claims, audience)
    _check_times(claims, now)
    got = claims.get('nonce')
    if not isinstance(got, str) or not hmac.compare_digest(got.encode('utf-8'), nonce.encode('utf-8')):
        raise TokenRejected('bad_nonce')
    subject = claims.get('sub')
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise TokenRejected('malformed', 'no subject')
    return claims


# ---- Sign in with Apple: the client secret ------------------------------------------------------------------------
def load_apple_private_key(pem: str) -> ec.EllipticCurvePrivateKey:
    """The .p8 key Apple gives (PKCS#8, EC P-256). A value pasted with literal \\n is read as newlines. The error
    message never holds the key."""
    text = pem.strip()
    if '\\n' in text and '\n' not in text:
        text = text.replace('\\n', '\n')
    try:
        key = serialization.load_pem_private_key(text.encode('utf-8'), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError('the Apple key is not a PEM private key (the .p8 file)') from None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError('the Apple key must be the EC P-256 key of the .p8 file')
    return key


def apple_client_secret(*, private_key: ec.EllipticCurvePrivateKey, key_id: str, team_id: str, client_id: str,
                        now: int, ttl_seconds: int = 300) -> str:
    """The ES256 JWT Apple's token endpoint takes as client_secret: iss = Team ID, sub = Services ID, aud = Apple,
    valid for five minutes (Apple allows up to six months; a short one is worth less if it leaks)."""
    if not 0 < ttl_seconds <= 15_777_000:
        raise ValueError('an Apple client secret lives between 1 second and 6 months')
    canon = lambda value: json.dumps(value, separators=(',', ':'), sort_keys=True).encode('utf-8')  # noqa: E731
    header = {'alg': 'ES256', 'kid': key_id}
    claims = {'iss': team_id, 'iat': now, 'exp': now + ttl_seconds, 'aud': APPLE_AUDIENCE, 'sub': client_id}
    signing_input = f'{b64url_encode(canon(header))}.{b64url_encode(canon(claims))}'.encode('ascii')
    r, s = decode_dss_signature(private_key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
    return signing_input.decode('ascii') + '.' + b64url_encode(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))
