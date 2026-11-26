"""Sign in with Google, Microsoft, Apple and Facebook (the owner, 2026-11-26: "אתה יכול לעשות את החיבור הזה בכניסה כמו
קישור דרך גוגל, פייסבוק וכל השאר"). docs/ops/social-login.md says how the owner registers each provider.

One provider-neutral flow: OAuth 2.0 authorization code with PKCE (S256), and OpenID Connect where the provider has it.

  begin     a state (32 random bytes; stored only as its sha256; 10 minutes; used once) bound to this browser by an
            HttpOnly cookie, and the provider's authorize URL. The PKCE verifier and the OIDC nonce are HMAC values of
            the state under the server's secret, so nothing that could redeem a code is stored anywhere.
  complete  the state is consumed in ONE statement (this provider, this browser, not expired, not used) before anything
            else happens; the code is exchanged at the provider's token endpoint with the verifier; the ID token is
            verified (oidc_tokens.verify_id_token: signature against the provider's JWKS, iss, aud, exp, nonce) or, for
            Facebook, Graph /me is read with appsecret_proof; the identity is resolved to an account (resolve(), the
            linking rule below) and the account gets the SAME session a password login gets
            (IdentityService.issue_session: a creator_sessions row and the 148ai_session cookie).

The linking rule -- an account is never taken over through an e-mail address nobody proved:
  1. an identity (provider, subject) that is already linked signs in to its own account;
  2. else, an e-mail the PROVIDER asserts as verified that equals an account's e-mail links to that account -- when that
     account's own e-mail was verified. An account whose e-mail nobody verified (every password account today: no
     verification mail is sent) is linked only after its password is typed once in the same browser (a pending link,
     10 minutes, used once), so whoever registered that address first cannot keep a way in;
  3. else a new account: with the verified e-mail (marked verified), or, with no verified e-mail, with a placeholder
     address in the reserved .invalid domain (RFC 2606), so an address nobody proved is never claimed by anyone.
  Facebook asserts no email_verified: its e-mail is kept on the identity row as unverified and never links or names an
  account. Microsoft's e-mail counts as verified only with the optional claim xms_edov true (the "nOAuth" lesson: the
  email claim of a work account is whatever its tenant admin typed). Google's and Apple's count with email_verified true
  (Apple sends the string "true").

Configuration comes from the environment only (load_config). A provider whose variables are not all set is not offered
and its routes answer a clear error. No token, code, secret or e-mail is written to a log line.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping, Protocol
from urllib.parse import urlencode, urlsplit

from .account_tenant import _EMAIL_RE
from .identity_lifecycle import IdentityAccount, UNAVAILABLE_STATUSES, UNUSABLE_PASSWORD_PREFIX
from .oidc_tokens import JwksCache, TokenRejected, apple_client_secret, b64url_encode, load_apple_private_key, \
    verify_id_token

_log = logging.getLogger('omni_prod.social_login')

PROVIDERS = ('google', 'apple', 'microsoft', 'facebook')
PROVIDER_NAMES = {'google': 'Google', 'apple': 'Apple', 'microsoft': 'Microsoft', 'facebook': 'Facebook'}
STATE_TTL = timedelta(minutes=10)
PENDING_LINK_TTL = timedelta(minutes=10)
START_LIMIT = 20                      # sign-ins one client may start ...
START_WINDOW = timedelta(minutes=10)  # ... in this window (counted in the state table: every instance sees it)
CALLBACK_LIMIT_PER_MINUTE = 30        # callbacks one client may make per minute on one instance
PURGE_BATCH = 500                     # expired rows removed per sign-in started: every loop has a bound
PLACEHOLDER_DOMAIN = 'users.148ai.invalid'
BINDING_COOKIE = '148ai_oauth'
PENDING_LINK_COOKIE = '148ai_oauth_link'
FACEBOOK_GRAPH = 'https://graph.facebook.com/v23.0'
HTTP_TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_000_000
MAX_PARAM_CHARS = 4096
_MICROSOFT_ISSUER = 'https://login.microsoftonline.com/{tenantid}/v2.0'
_GUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
_TOKEN_CHARS = re.compile(r'^[A-Za-z0-9_-]{32,128}$')


# ---- the providers ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ProviderSpec:
    key: str
    authorize_url: str
    token_url: str
    jwks_url: str | None              # None: not OpenID Connect (Facebook)
    scope: str
    extra_params: tuple[tuple[str, str], ...]
    callback_method: str              # how the provider returns: GET (query) or POST (Apple's form_post)


SPECS = {
    'google': ProviderSpec('google', 'https://accounts.google.com/o/oauth2/v2/auth', 'https://oauth2.googleapis.com/token',
                           'https://www.googleapis.com/oauth2/v3/certs', 'openid email',
                           (('prompt', 'select_account'),), 'GET'),
    'microsoft': ProviderSpec('microsoft', 'https://login.microsoftonline.com/common/oauth2/v2.0/authorize',
                              'https://login.microsoftonline.com/common/oauth2/v2.0/token',
                              'https://login.microsoftonline.com/common/discovery/v2.0/keys', 'openid email',
                              (('prompt', 'select_account'), ('response_mode', 'query')), 'GET'),
    'apple': ProviderSpec('apple', 'https://appleid.apple.com/auth/authorize', 'https://appleid.apple.com/auth/token',
                          'https://appleid.apple.com/auth/keys', 'email', (('response_mode', 'form_post'),), 'POST'),
    'facebook': ProviderSpec('facebook', 'https://www.facebook.com/v23.0/dialog/oauth', FACEBOOK_GRAPH + '/oauth/access_token',
                             None, 'email', (), 'GET'),
}

ENV_NAMES = {
    'google': ('OMNI_OAUTH_GOOGLE_CLIENT_ID', 'OMNI_OAUTH_GOOGLE_CLIENT_SECRET'),
    'apple': ('OMNI_OAUTH_APPLE_CLIENT_ID', 'OMNI_OAUTH_APPLE_TEAM_ID', 'OMNI_OAUTH_APPLE_KEY_ID',
              'OMNI_OAUTH_APPLE_PRIVATE_KEY'),
    'microsoft': ('OMNI_OAUTH_MICROSOFT_CLIENT_ID', 'OMNI_OAUTH_MICROSOFT_CLIENT_SECRET'),
    'facebook': ('OMNI_OAUTH_FACEBOOK_APP_ID', 'OMNI_OAUTH_FACEBOOK_APP_SECRET'),
}
BASE_URL_ENV = 'OMNI_PUBLIC_BASE_URL'


def read_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """Each name read by name, so the system map's environment inventory lists every one of them (names, never values)."""
    return {
        'OMNI_PUBLIC_BASE_URL': environ.get('OMNI_PUBLIC_BASE_URL', ''),
        'OMNI_OAUTH_GOOGLE_CLIENT_ID': environ.get('OMNI_OAUTH_GOOGLE_CLIENT_ID', ''),
        'OMNI_OAUTH_GOOGLE_CLIENT_SECRET': environ.get('OMNI_OAUTH_GOOGLE_CLIENT_SECRET', ''),
        'OMNI_OAUTH_APPLE_CLIENT_ID': environ.get('OMNI_OAUTH_APPLE_CLIENT_ID', ''),
        'OMNI_OAUTH_APPLE_TEAM_ID': environ.get('OMNI_OAUTH_APPLE_TEAM_ID', ''),
        'OMNI_OAUTH_APPLE_KEY_ID': environ.get('OMNI_OAUTH_APPLE_KEY_ID', ''),
        'OMNI_OAUTH_APPLE_PRIVATE_KEY': environ.get('OMNI_OAUTH_APPLE_PRIVATE_KEY', ''),
        'OMNI_OAUTH_MICROSOFT_CLIENT_ID': environ.get('OMNI_OAUTH_MICROSOFT_CLIENT_ID', ''),
        'OMNI_OAUTH_MICROSOFT_CLIENT_SECRET': environ.get('OMNI_OAUTH_MICROSOFT_CLIENT_SECRET', ''),
        'OMNI_OAUTH_FACEBOOK_APP_ID': environ.get('OMNI_OAUTH_FACEBOOK_APP_ID', ''),
        'OMNI_OAUTH_FACEBOOK_APP_SECRET': environ.get('OMNI_OAUTH_FACEBOOK_APP_SECRET', ''),
    }


# What a client id looks like at each provider: a wrong paste is named on the owner's status page, not discovered at
# the first customer's sign-in.
_CLIENT_ID_SHAPE = {
    'google': (re.compile(r'^[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com$'),
               'OMNI_OAUTH_GOOGLE_CLIENT_ID should end with .apps.googleusercontent.com'),
    'apple': (re.compile(r'^[A-Za-z0-9][A-Za-z0-9.-]{2,154}$'),
              'OMNI_OAUTH_APPLE_CLIENT_ID should be the Services ID, e.g. com.example.signin'),
    'microsoft': (_GUID, 'OMNI_OAUTH_MICROSOFT_CLIENT_ID should be the Application (client) ID, a GUID in lower case'),
    'facebook': (re.compile(r'^[0-9]{5,32}$'), 'OMNI_OAUTH_FACEBOOK_APP_ID should be the App ID (digits only)'),
}
_APPLE_TEN = re.compile(r'^[A-Z0-9]{10}$')


@dataclass(frozen=True)
class ProviderSettings:
    key: str
    status: str                       # ON | OFF (no variable set) | INCOMPLETE | INVALID
    missing: tuple[str, ...] = ()
    problem: str | None = None
    client_id: str = ''
    client_secret: str = field(default='', repr=False)
    apple_team_id: str = ''
    apple_key_id: str = ''
    apple_private_key: object = field(default=None, repr=False)


@dataclass(frozen=True)
class SocialLoginConfig:
    base_url: str | None
    base_problem: str | None
    providers: Mapping[str, ProviderSettings]

    def enabled(self) -> tuple[str, ...]:
        """The providers the sign-in card offers: every variable set and valid, and a public address to return to."""
        if not self.base_url:
            return ()
        return tuple(k for k in PROVIDERS if self.providers[k].status == 'ON')

    def redirect_uri(self, provider: str) -> str:
        if not self.base_url:
            raise ProviderNotConfigured(provider)
        return f'{self.base_url}/api/v28/auth/oauth/{provider}/callback'


def _base_url(raw: str, *, production: bool) -> tuple[str | None, str | None]:
    raw = raw.strip()
    if not raw:
        return None, f'{BASE_URL_ENV} is not set'
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return None, f'{BASE_URL_ENV} is not an address'
    host = (parts.hostname or '').lower()
    local_http = parts.scheme == 'http' and host in ('localhost', '127.0.0.1') and not production
    if parts.scheme != 'https' and not local_http:
        return None, f'{BASE_URL_ENV} must start with https://'
    if not host or parts.username or parts.password or parts.query or parts.fragment or parts.path not in ('', '/'):
        return None, f'{BASE_URL_ENV} must be an address with no path, e.g. https://148aiv28.vercel.app'
    return f'{parts.scheme}://{host}' + (f':{port}' if port else ''), None


def _provider_settings(key: str, values: Mapping[str, str]) -> ProviderSettings:
    names = ENV_NAMES[key]
    present = {n: values.get(n, '').strip() for n in names}
    missing = tuple(n for n in names if not present[n])
    if len(missing) == len(names):
        return ProviderSettings(key, 'OFF', missing)
    if missing:
        return ProviderSettings(key, 'INCOMPLETE', missing, 'set every variable of this provider, or none')
    client_id = present[names[0]]
    shape, hint = _CLIENT_ID_SHAPE[key]
    if not shape.match(client_id):
        return ProviderSettings(key, 'INVALID', (), hint)
    if key != 'apple':
        return ProviderSettings(key, 'ON', client_id=client_id, client_secret=present[names[1]])
    team, kid = present['OMNI_OAUTH_APPLE_TEAM_ID'], present['OMNI_OAUTH_APPLE_KEY_ID']
    if not _APPLE_TEN.match(team):
        return ProviderSettings(key, 'INVALID', (), 'OMNI_OAUTH_APPLE_TEAM_ID should be the 10-character Team ID')
    if not _APPLE_TEN.match(kid):
        return ProviderSettings(key, 'INVALID', (), 'OMNI_OAUTH_APPLE_KEY_ID should be the 10-character Key ID')
    try:
        private_key = load_apple_private_key(present['OMNI_OAUTH_APPLE_PRIVATE_KEY'])
    except ValueError as exc:
        return ProviderSettings(key, 'INVALID', (), f'OMNI_OAUTH_APPLE_PRIVATE_KEY: {exc}')
    return ProviderSettings(key, 'ON', client_id=client_id, apple_team_id=team, apple_key_id=kid,
                            apple_private_key=private_key)


def load_config(environ: Mapping[str, str] | None = None, *, production: bool) -> SocialLoginConfig:
    values = read_environment(os.environ if environ is None else environ)
    base, problem = _base_url(values[BASE_URL_ENV], production=production)
    return SocialLoginConfig(base, problem, {k: _provider_settings(k, values) for k in PROVIDERS})


def status_payload(config: SocialLoginConfig) -> dict:
    """What the owner sees (GET /api/v28/auth/oauth/status): which providers are on, what is missing. Names only."""
    offered = set(config.enabled())
    return {
        'redirect_base': config.base_url,
        'redirect_base_variable': BASE_URL_ENV,
        'redirect_base_problem': config.base_problem,
        'providers': [{
            'provider': k, 'name': PROVIDER_NAMES[k], 'status': config.providers[k].status, 'offered': k in offered,
            'missing': list(config.providers[k].missing), 'problem': config.providers[k].problem,
            'variables': list(ENV_NAMES[k]),
            'redirect_uri': config.redirect_uri(k) if config.base_url else None,
            'callback_method': SPECS[k].callback_method,
        } for k in PROVIDERS],
    }


# ---- errors: one fixed code each, the word the sign-in card turns into a sentence ---------------------------------
class SocialLoginError(Exception):
    code = 'failed'

    def __init__(self, provider: str = '', detail: str = '') -> None:
        super().__init__(f'{self.code}: {provider} {detail}'.strip())
        self.provider = provider
        self.detail = detail


class UnknownProvider(SocialLoginError):
    code = 'unknown_provider'


class ProviderNotConfigured(SocialLoginError):
    code = 'not_configured'


class RateLimited(SocialLoginError):
    code = 'rate_limited'

    def __init__(self, provider: str = '', retry_after: int = 60) -> None:
        super().__init__(provider, f'retry after {retry_after}s')
        self.retry_after = retry_after


class StateRejected(SocialLoginError):
    code = 'expired'          # unknown, expired, already used, or started in another browser: the card says "try again"


class ProviderDenied(SocialLoginError):
    code = 'cancelled'        # the person said no at the provider, or the provider refused the request


class ProviderFailed(SocialLoginError):
    code = 'failed'


class AccountUnavailable(SocialLoginError):
    code = 'unavailable'


class IdentityConflict(SocialLoginError):
    code = 'conflict'


class AccountExists(SocialLoginError):
    code = 'conflict'


# ---- records ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class StateRecord:
    state_hash: str
    provider: str
    browser_hash: str
    client_hash: str
    created_at: datetime
    expires_at: datetime
    consumed_at: datetime | None = None


@dataclass(frozen=True)
class LinkedIdentity:
    id: str
    provider: str
    subject: str
    account_id: str
    email: str | None
    email_verified: bool
    linked_at: datetime
    last_login_at: datetime | None = None

    def to_public(self) -> dict:
        """What the account owner sees in the linked accounts list. The subject is not shown."""
        return {'provider': self.provider, 'name': PROVIDER_NAMES[self.provider], 'email': self.email,
                'email_verified': self.email_verified, 'linked_at': _iso(self.linked_at),
                'last_login_at': _iso(self.last_login_at) if self.last_login_at else None}


@dataclass(frozen=True)
class PendingLink:
    token_hash: str
    account_id: str
    provider: str
    subject: str
    email: str
    created_at: datetime
    expires_at: datetime
    consumed_at: datetime | None = None


@dataclass(frozen=True)
class VerifiedIdentity:
    provider: str
    subject: str
    email: str | None                 # lower case, or None
    email_verified: bool              # the PROVIDER asserted it (see the module docstring for each provider's rule)


@dataclass(frozen=True)
class BeginResult:
    authorize_url: str
    binding: str = field(repr=False)


@dataclass(frozen=True)
class Resolution:
    outcome: str                      # signed_in | linked | created | password_required
    account_id: str
    pending_link_token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SignInResult:
    provider: str
    outcome: str
    account_id: str
    session_token: str | None = field(default=None, repr=False)
    pending_link_token: str | None = field(default=None, repr=False)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _utc(value) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def placeholder_email(provider: str) -> str:
    """An address no one can receive mail at (.invalid, RFC 2606), unpredictable, for an account whose provider
    proved no e-mail."""
    return f'{provider}-{secrets.token_hex(10)}@{PLACEHOLDER_DOMAIN}'


def is_placeholder_email(email: str) -> bool:
    return email.endswith('@' + PLACEHOLDER_DOMAIN)


def normalized_email(value) -> str | None:
    if not isinstance(value, str):
        return None
    email = value.strip().lower()
    if not email or len(email) > 254 or not _EMAIL_RE.match(email) or email.endswith('.invalid'):
        return None
    return email


def _truthy(value) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == 'true')


# ---- storage ------------------------------------------------------------------------------------------------------
class SocialLoginRepository(Protocol):
    def create_state(self, record: StateRecord) -> None: ...
    def consume_state(self, state_hash: str, provider: str, browser_hash: str, now: datetime) -> StateRecord | None: ...
    def count_recent_states(self, client_hash: str, since: datetime) -> int: ...
    def purge_expired(self, now: datetime, limit: int) -> int: ...
    def identity_by_subject(self, provider: str, subject: str) -> LinkedIdentity | None: ...
    def identities_for_account(self, account_id: str) -> tuple[LinkedIdentity, ...]: ...
    def link_identity(self, identity: LinkedIdentity) -> None: ...
    def create_account_and_link(self, account: IdentityAccount, identity: LinkedIdentity) -> None: ...
    def record_login(self, provider: str, subject: str, email: str | None, email_verified: bool, at: datetime) -> None: ...
    def unlink_identity(self, account_id: str, provider: str) -> str: ...
    def create_pending_link(self, link: PendingLink) -> None: ...
    def consume_pending_link(self, token_hash: str, account_id: str, now: datetime) -> PendingLink | None: ...


class MemorySocialLoginRepository:
    """The same contract in memory, sharing the accounts of a MemoryIdentityRepository (tests and local development).
    Production uses PostgresSocialLoginRepository."""

    def __init__(self, accounts) -> None:
        self._accounts = accounts           # identity_lifecycle.MemoryIdentityRepository
        self._states: dict[str, StateRecord] = {}
        self._identities: dict[tuple[str, str], LinkedIdentity] = {}
        self._pending: dict[str, PendingLink] = {}
        self._lock = threading.RLock()

    def create_state(self, record: StateRecord) -> None:
        with self._lock:
            if record.state_hash in self._states:
                raise ValueError('state already exists')
            self._states[record.state_hash] = record

    def consume_state(self, state_hash: str, provider: str, browser_hash: str, now: datetime) -> StateRecord | None:
        with self._lock:
            record = self._states.get(state_hash)
            if record is None or record.provider != provider or record.browser_hash != browser_hash:
                return None
            if record.consumed_at is not None:
                return None
            if record.expires_at <= now:
                return None
            used = StateRecord(**{**record.__dict__, 'consumed_at': now})
            self._states[state_hash] = used
            return used

    def count_recent_states(self, client_hash: str, since: datetime) -> int:
        with self._lock:
            return sum(1 for r in self._states.values() if r.client_hash == client_hash and r.created_at > since)

    def purge_expired(self, now: datetime, limit: int) -> int:
        with self._lock:
            old = sorted((r for r in self._states.values() if r.expires_at < now), key=lambda r: r.expires_at)[:limit]
            for r in old:
                del self._states[r.state_hash]
            gone = sorted((p for p in self._pending.values() if p.expires_at < now), key=lambda p: p.expires_at)[:limit]
            for p in gone:
                del self._pending[p.token_hash]
            return len(old) + len(gone)

    def identity_by_subject(self, provider: str, subject: str) -> LinkedIdentity | None:
        with self._lock:
            return self._identities.get((provider, subject))

    def identities_for_account(self, account_id: str) -> tuple[LinkedIdentity, ...]:
        with self._lock:
            return tuple(sorted((i for i in self._identities.values() if i.account_id == account_id),
                                key=lambda i: i.linked_at))

    def _check_free(self, identity: LinkedIdentity) -> None:
        if (identity.provider, identity.subject) in self._identities:
            raise IdentityConflict(identity.provider, 'identity already linked')
        if any(i.account_id == identity.account_id and i.provider == identity.provider for i in self._identities.values()):
            raise IdentityConflict(identity.provider, 'the account already has this provider')

    def link_identity(self, identity: LinkedIdentity) -> None:
        with self._lock:
            if self._accounts.account_by_id(identity.account_id) is None:
                raise ValueError('account not found')
            self._check_free(identity)
            self._identities[(identity.provider, identity.subject)] = identity

    def create_account_and_link(self, account: IdentityAccount, identity: LinkedIdentity) -> None:
        with self._lock:                    # all or nothing, as the PostgreSQL transaction
            self._check_free(identity)
            try:
                self._accounts.create_account(account)
            except ValueError as exc:
                raise AccountExists(identity.provider, 'e-mail already has an account') from exc
            self._identities[(identity.provider, identity.subject)] = identity

    def record_login(self, provider: str, subject: str, email: str | None, email_verified: bool, at: datetime) -> None:
        with self._lock:
            current = self._identities.get((provider, subject))
            if current is not None:
                self._identities[(provider, subject)] = LinkedIdentity(
                    **{**current.__dict__, 'email': email, 'email_verified': email_verified, 'last_login_at': at})

    def unlink_identity(self, account_id: str, provider: str) -> str:
        with self._lock:
            mine = [i for i in self._identities.values() if i.account_id == account_id]
            target = next((i for i in mine if i.provider == provider), None)
            if target is None:
                return 'not_linked'
            account = self._accounts.account_by_id(account_id)
            password = account is not None and not account.password_hash.startswith(UNUSABLE_PASSWORD_PREFIX)
            if not password and len(mine) <= 1:
                return 'last_method'
            del self._identities[(target.provider, target.subject)]
            return 'unlinked'

    def create_pending_link(self, link: PendingLink) -> None:
        with self._lock:
            self._pending[link.token_hash] = link

    def consume_pending_link(self, token_hash: str, account_id: str, now: datetime) -> PendingLink | None:
        with self._lock:
            link = self._pending.get(token_hash)
            if link is None or link.account_id != account_id or link.consumed_at is not None or link.expires_at <= now:
                return None
            used = PendingLink(**{**link.__dict__, 'consumed_at': now})
            self._pending[token_hash] = used
            return used


def _unique_violation(exc: Exception) -> str | None:
    """The constraint a unique violation names, else None (SQLSTATE 23505)."""
    if getattr(exc, 'sqlstate', None) != '23505':
        return None
    diag = getattr(exc, 'diag', None)
    return str(getattr(diag, 'constraint_name', '') or '')


_IDENTITY_COLUMNS = 'id,provider,subject,account_id,email,email_verified,linked_at,last_login_at'
_STATE_COLUMNS = 'state_hash,provider,browser_hash,client_hash,created_at,expires_at,consumed_at'
_PENDING_COLUMNS = 'token_hash,account_id,provider,subject,email,created_at,expires_at,consumed_at'


class PostgresSocialLoginRepository:
    """infra/postgres/046_social_login.sql. Every read of identities is scoped by account_id or by (provider, subject);
    a state and a pending link are consumed by one UPDATE ... RETURNING, so two requests cannot both use one."""

    def __init__(self, pool) -> None:
        self._pool = pool

    @staticmethod
    def _identity(row) -> LinkedIdentity | None:
        if not row:
            return None
        return LinkedIdentity(str(row[0]), str(row[1]), str(row[2]), str(row[3]), row[4], bool(row[5]), _utc(row[6]),
                              _utc(row[7]) if row[7] else None)

    @staticmethod
    def _state(row) -> StateRecord | None:
        if not row:
            return None
        return StateRecord(str(row[0]), str(row[1]), str(row[2]), str(row[3]), _utc(row[4]), _utc(row[5]),
                           _utc(row[6]) if row[6] else None)

    @staticmethod
    def _pending(row) -> PendingLink | None:
        if not row:
            return None
        return PendingLink(str(row[0]), str(row[1]), str(row[2]), str(row[3]), str(row[4]), _utc(row[5]), _utc(row[6]),
                           _utc(row[7]) if row[7] else None)

    def _write(self, sql: str, args: tuple):
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(sql, args)
                    return cur.fetchone() if cur.description else cur.rowcount

    def _read(self, sql: str, args: tuple, *, many: bool = False):
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, args)
                return cur.fetchall() if many else cur.fetchone()

    def create_state(self, record: StateRecord) -> None:
        self._write('INSERT INTO creator_oauth_states(state_hash,provider,browser_hash,client_hash,created_at,expires_at) '
                    'VALUES(%s,%s,%s,%s,%s,%s)', (record.state_hash, record.provider, record.browser_hash,
                                                  record.client_hash, record.created_at, record.expires_at))

    def consume_state(self, state_hash: str, provider: str, browser_hash: str, now: datetime) -> StateRecord | None:
        return self._state(self._write(
            'UPDATE creator_oauth_states SET consumed_at=%s WHERE state_hash=%s AND provider=%s AND browser_hash=%s '
            f'AND consumed_at IS NULL AND expires_at>%s RETURNING {_STATE_COLUMNS}',
            (now, state_hash, provider, browser_hash, now)))

    def count_recent_states(self, client_hash: str, since: datetime) -> int:
        return int(self._read('SELECT count(*) FROM creator_oauth_states WHERE client_hash=%s AND created_at>%s',
                              (client_hash, since))[0])

    def purge_expired(self, now: datetime, limit: int) -> int:
        a = self._write('DELETE FROM creator_oauth_states WHERE state_hash IN (SELECT state_hash FROM creator_oauth_states '
                        'WHERE expires_at<%s ORDER BY expires_at LIMIT %s)', (now, limit))
        b = self._write('DELETE FROM creator_oauth_pending_links WHERE token_hash IN (SELECT token_hash FROM '
                        'creator_oauth_pending_links WHERE expires_at<%s ORDER BY expires_at LIMIT %s)', (now, limit))
        return int(a or 0) + int(b or 0)

    def identity_by_subject(self, provider: str, subject: str) -> LinkedIdentity | None:
        return self._identity(self._read(f'SELECT {_IDENTITY_COLUMNS} FROM creator_oauth_identities '
                                         'WHERE provider=%s AND subject=%s', (provider, subject)))

    def identities_for_account(self, account_id: str) -> tuple[LinkedIdentity, ...]:
        rows = self._read(f'SELECT {_IDENTITY_COLUMNS} FROM creator_oauth_identities WHERE account_id=%s '
                          'ORDER BY linked_at', (account_id,), many=True)
        return tuple(self._identity(r) for r in rows)  # type: ignore[misc]

    @staticmethod
    def _insert_identity(cur, identity: LinkedIdentity) -> None:
        cur.execute(f'INSERT INTO creator_oauth_identities({_IDENTITY_COLUMNS}) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
                    (identity.id, identity.provider, identity.subject, identity.account_id, identity.email,
                     identity.email_verified, identity.linked_at, identity.last_login_at))

    def link_identity(self, identity: LinkedIdentity) -> None:
        try:
            with self._pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self._insert_identity(cur, identity)
        except Exception as exc:
            if _unique_violation(exc) is not None:
                raise IdentityConflict(identity.provider, 'identity already linked') from None
            raise

    def create_account_and_link(self, account: IdentityAccount, identity: LinkedIdentity) -> None:
        try:
            with self._pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        # The same row IdentityService.register writes (identity_lifecycle.PostgresIdentityRepository),
                        # in one transaction with its identity: never an account without the sign-in that made it.
                        cur.execute('INSERT INTO creator_accounts(id,email,password_hash,salt_b64,created_at,'
                                    'account_status,email_verified_at) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                                    (account.id, account.email, account.password_hash, account.salt_b64,
                                     account.created_at, account.status, account.email_verified_at))
                        self._insert_identity(cur, identity)
        except Exception as exc:
            constraint = _unique_violation(exc)
            if constraint is None:
                raise
            if constraint.startswith('creator_oauth_identities'):
                raise IdentityConflict(identity.provider, 'identity already linked') from None
            raise AccountExists(identity.provider, 'e-mail already has an account') from None

    def record_login(self, provider: str, subject: str, email: str | None, email_verified: bool, at: datetime) -> None:
        self._write('UPDATE creator_oauth_identities SET last_login_at=%s,email=%s,email_verified=%s '
                    'WHERE provider=%s AND subject=%s', (at, email, email_verified, provider, subject))

    def unlink_identity(self, account_id: str, provider: str) -> str:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    # The account row is locked first: two removals at once cannot leave it with no way to sign in.
                    cur.execute('SELECT password_hash FROM creator_accounts WHERE id=%s FOR UPDATE', (account_id,))
                    row = cur.fetchone()
                    cur.execute('SELECT provider FROM creator_oauth_identities WHERE account_id=%s', (account_id,))
                    mine = [str(r[0]) for r in cur.fetchall()]
                    if provider not in mine:
                        return 'not_linked'
                    password = bool(row) and not str(row[0]).startswith(UNUSABLE_PASSWORD_PREFIX)
                    if not password and len(mine) <= 1:
                        return 'last_method'
                    cur.execute('DELETE FROM creator_oauth_identities WHERE account_id=%s AND provider=%s',
                                (account_id, provider))
                    return 'unlinked'

    def create_pending_link(self, link: PendingLink) -> None:
        self._write('INSERT INTO creator_oauth_pending_links(token_hash,account_id,provider,subject,email,created_at,'
                    'expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s)', (link.token_hash, link.account_id, link.provider,
                                                                link.subject, link.email, link.created_at,
                                                                link.expires_at))

    def consume_pending_link(self, token_hash: str, account_id: str, now: datetime) -> PendingLink | None:
        return self._pending(self._write(
            'UPDATE creator_oauth_pending_links SET consumed_at=%s WHERE token_hash=%s AND account_id=%s '
            f'AND consumed_at IS NULL AND expires_at>%s RETURNING {_PENDING_COLUMNS}',
            (now, token_hash, account_id, now)))


# ---- HTTP to the providers ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes


Transport = Callable[[str, str, Mapping[str, str], bytes | None], HttpResponse]


def urllib_transport(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> HttpResponse:
    """The production transport. An exception never carries the URL or the body (they can hold a code or a token)."""
    request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as resp:  # noqa: S310 (fixed https URLs)
            return HttpResponse(int(resp.status), resp.read(MAX_RESPONSE_BYTES + 1))
    except urllib.error.HTTPError as exc:
        data = exc.read(MAX_RESPONSE_BYTES + 1) if exc.fp is not None else b''
        return HttpResponse(int(exc.code), data)
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ProviderFailed(urlsplit(url).hostname or '', 'network') from None


def _json(body: bytes):
    if len(body) > MAX_RESPONSE_BYTES:
        return None
    try:
        return json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None


def _error_word(payload) -> str:
    """The provider's error code, as one short safe word for the log (never its description, never a token)."""
    value = payload.get('error') if isinstance(payload, dict) else None
    if isinstance(value, dict):
        value = value.get('type') or value.get('code')
    word = re.sub(r'[^a-z0-9_]', '', str(value or 'none').lower())[:40]
    return word or 'none'


class _WindowCounter:
    """Requests per key per fixed window on this instance; only the current window is kept, and the number of keys is
    bounded (a flood of new keys is refused rather than grown without limit)."""

    MAX_KEYS = 10_000

    def __init__(self, limit: int, seconds: int, clock: Callable[[], float] = time.time) -> None:
        self._limit, self._seconds, self._clock = limit, seconds, clock
        self._window = -1
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        window = int(self._clock() // self._seconds)
        with self._lock:
            if window != self._window:
                self._window, self._counts = window, {}
            if key not in self._counts and len(self._counts) >= self.MAX_KEYS:
                return False
            self._counts[key] = self._counts.get(key, 0) + 1
            return self._counts[key] <= self._limit


def client_key(headers: Mapping[str, str], peer: str | None, environ: Mapping[str, str] | None = None) -> str:
    """Who is asking, for the rate limits. On Vercel the edge sets x-real-ip / x-forwarded-for itself (a client cannot
    choose them there); anywhere else a forwarded header is the client's own word, so the socket peer is used."""
    environ = os.environ if environ is None else environ
    if environ.get('VERCEL') == '1':
        for value in (headers.get('x-real-ip') or '', (headers.get('x-forwarded-for') or '').split(',')[0]):
            if value.strip():
                return value.strip()[:64]
    return (peer or 'unknown')[:64]


# ---- the issuers and the e-mail rule of each provider --------------------------------------------------------------
def _google_issuer(claims: Mapping, jwk: Mapping) -> bool:
    return claims.get('iss') in ('https://accounts.google.com', 'accounts.google.com')


def _apple_issuer(claims: Mapping, jwk: Mapping) -> bool:
    return claims.get('iss') == 'https://appleid.apple.com'


def _microsoft_issuer(claims: Mapping, jwk: Mapping) -> bool:
    """The common endpoint signs for every tenant: the issuer must be the tenant template filled with the token's own
    tid (a GUID), and must match the template the signing key itself names, when it names one."""
    tid = claims.get('tid')
    if not isinstance(tid, str) or not _GUID.match(tid):
        return False
    expected = _MICROSOFT_ISSUER.replace('{tenantid}', tid)
    if claims.get('iss') != expected:
        return False
    template = jwk.get('issuer')
    return template is None or (isinstance(template, str) and template.replace('{tenantid}', tid) == expected)


ISSUER_CHECKS = {'google': _google_issuer, 'apple': _apple_issuer, 'microsoft': _microsoft_issuer}


def email_verified_by_provider(provider: str, claims: Mapping) -> bool:
    if provider == 'microsoft':
        return _truthy(claims.get('xms_edov'))      # email_verified is not a Microsoft claim; xms_edov is the domain proof
    if provider in ('google', 'apple'):
        return _truthy(claims.get('email_verified'))
    return False                                    # Facebook: no claim, never verified


# ---- the service --------------------------------------------------------------------------------------------------
class SocialLoginService:
    def __init__(self, *, config: SocialLoginConfig, repository: SocialLoginRepository, identity, secret: str,
                 transport: Transport = urllib_transport, now_fn: Callable[[], datetime] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        if len(secret) < 32:
            raise ValueError('the social sign-in secret must be at least 32 characters')
        self.config = config
        self._repo = repository
        self._identity = identity            # identity_lifecycle.IdentityService
        self._key = hashlib.sha256(b'148ai-social-login\0' + secret.encode('utf-8')).digest()
        self._http = transport
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._callbacks = _WindowCounter(CALLBACK_LIMIT_PER_MINUTE, 60, clock)
        self._jwks = {k: JwksCache(SPECS[k].jwks_url, self._fetch_jwks, clock=clock)
                      for k in PROVIDERS if SPECS[k].jwks_url}

    # -- helpers
    def _now(self) -> datetime:
        value = self._now_fn()
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)

    def _derive(self, label: str, state: str) -> str:
        return b64url_encode(hmac.new(self._key, f'{label}\0{state}'.encode('utf-8'), hashlib.sha256).digest())

    def _client_hash(self, key: str) -> str:
        return hmac.new(self._key, b'client\0' + key.encode('utf-8'), hashlib.sha256).hexdigest()

    def _configured(self, provider: str) -> ProviderSettings:
        if provider not in PROVIDERS:
            raise UnknownProvider(str(provider)[:20])
        if provider not in self.config.enabled():
            raise ProviderNotConfigured(provider)
        return self.config.providers[provider]

    def _fetch_jwks(self, url: str) -> bytes:
        resp = self._http('GET', url, {'Accept': 'application/json', 'User-Agent': '148ai-social-login'}, None)
        if resp.status != 200:
            raise ProviderFailed(urlsplit(url).hostname or '', f'key set HTTP {resp.status}')
        return resp.body

    # -- 1. start
    def begin(self, provider: str, *, client_key: str, binding: str | None = None) -> BeginResult:
        settings = self._configured(provider)
        spec = SPECS[provider]
        now = self._now()
        client_hash = self._client_hash(client_key)
        self._repo.purge_expired(now, PURGE_BATCH)
        if self._repo.count_recent_states(client_hash, now - START_WINDOW) >= START_LIMIT:
            raise RateLimited(provider, int(START_WINDOW.total_seconds()))
        binding = binding if isinstance(binding, str) and _TOKEN_CHARS.match(binding) else secrets.token_urlsafe(32)
        state = secrets.token_urlsafe(32)
        self._repo.create_state(StateRecord(_sha256(state), provider, _sha256(binding), client_hash, now, now + STATE_TTL))
        verifier = self._derive('pkce', state)
        params = {'response_type': 'code', 'client_id': settings.client_id,
                  'redirect_uri': self.config.redirect_uri(provider), 'scope': spec.scope, 'state': state,
                  'code_challenge': b64url_encode(hashlib.sha256(verifier.encode('ascii')).digest()),
                  'code_challenge_method': 'S256'}
        if spec.jwks_url:
            params['nonce'] = self._derive('nonce', state)
        params.update(dict(spec.extra_params))
        _log.info('social sign-in %s: started', provider)
        return BeginResult(spec.authorize_url + '?' + urlencode(params), binding)

    # -- 2. the provider sends the person back
    def complete(self, provider: str, *, method: str, params: Mapping[str, str], binding: str | None,
                 client_key: str) -> SignInResult:
        settings = self._configured(provider)
        spec = SPECS[provider]
        try:
            return self._complete(provider, spec, settings, method, params, binding, client_key)
        except SocialLoginError as exc:
            _log.warning('social sign-in %s refused: %s %s', provider, exc.code, re.sub(r'[^A-Za-z0-9_ :.,-]', '', exc.detail))
            raise

    def _complete(self, provider, spec, settings, method, params, binding, client_key) -> SignInResult:
        if not self._callbacks.allow(self._client_hash(client_key)):
            raise RateLimited(provider, 60)
        if method != spec.callback_method:
            raise ProviderFailed(provider, 'wrong callback method')
        state = _param(params, 'state')
        if not state or not isinstance(binding, str) or not _TOKEN_CHARS.match(binding):
            raise StateRejected(provider, 'no state or no browser binding')
        now = self._now()
        if self._repo.consume_state(_sha256(state), provider, _sha256(binding), now) is None:
            raise StateRejected(provider, 'state unknown, expired, used, or from another browser')
        if _param(params, 'error'):
            raise ProviderDenied(provider, _error_word({'error': _param(params, 'error')}))
        code = _param(params, 'code')
        if not code:
            raise ProviderFailed(provider, 'no code')
        tokens = self._exchange(spec, settings, code, self._derive('pkce', state), now)
        if spec.jwks_url:
            identity = self._oidc_identity(spec, settings, tokens, self._derive('nonce', state), now)
        else:
            identity = self._facebook_identity(settings, tokens)
        resolution = self.resolve(identity, now=now)
        _log.info('social sign-in %s: %s', provider, resolution.outcome)
        if resolution.outcome == 'password_required':
            return SignInResult(provider, resolution.outcome, resolution.account_id,
                                pending_link_token=resolution.pending_link_token)
        try:
            token = self._identity.issue_session(resolution.account_id)
        except PermissionError:
            raise AccountUnavailable(provider, 'account unavailable') from None
        return SignInResult(provider, resolution.outcome, resolution.account_id, session_token=token)

    def _exchange(self, spec: ProviderSpec, settings: ProviderSettings, code: str, verifier: str, now: datetime) -> dict:
        form = {'grant_type': 'authorization_code', 'code': code, 'redirect_uri': self.config.redirect_uri(spec.key),
                'client_id': settings.client_id, 'code_verifier': verifier}
        if spec.key == 'apple':
            form['client_secret'] = apple_client_secret(private_key=settings.apple_private_key,
                                                        key_id=settings.apple_key_id, team_id=settings.apple_team_id,
                                                        client_id=settings.client_id, now=int(now.timestamp()))
        else:
            form['client_secret'] = settings.client_secret
        resp = self._http('POST', spec.token_url, {'Content-Type': 'application/x-www-form-urlencoded',
                                                   'Accept': 'application/json', 'User-Agent': '148ai-social-login'},
                          urlencode(form).encode('ascii'))
        payload = _json(resp.body)
        if resp.status != 200 or not isinstance(payload, dict):
            raise ProviderFailed(spec.key, f'token endpoint HTTP {resp.status} {_error_word(payload)}')
        return payload

    def _oidc_identity(self, spec: ProviderSpec, settings: ProviderSettings, tokens: Mapping, nonce: str,
                       now: datetime) -> VerifiedIdentity:
        id_token = tokens.get('id_token')
        if not isinstance(id_token, str):
            raise ProviderFailed(spec.key, 'no id_token')
        try:
            claims = verify_id_token(id_token, jwks=self._jwks[spec.key], audience=settings.client_id, nonce=nonce,
                                     now=int(now.timestamp()), issuer_ok=ISSUER_CHECKS[spec.key])
        except TokenRejected as exc:
            raise ProviderFailed(spec.key, f'id_token {exc.code}') from None
        subject = claims['sub'] if spec.key != 'microsoft' else f"{claims['tid']}:{claims['sub']}"
        email = normalized_email(claims.get('email'))
        return VerifiedIdentity(spec.key, subject, email,
                                email is not None and email_verified_by_provider(spec.key, claims))

    def _facebook_identity(self, settings: ProviderSettings, tokens: Mapping) -> VerifiedIdentity:
        access = tokens.get('access_token')
        if not isinstance(access, str) or not access:
            raise ProviderFailed('facebook', 'no access_token')
        proof = hmac.new(settings.client_secret.encode('utf-8'), access.encode('utf-8'), hashlib.sha256).hexdigest()
        query = urlencode({'fields': 'id,name,email', 'access_token': access, 'appsecret_proof': proof})
        resp = self._http('GET', f'{FACEBOOK_GRAPH}/me?{query}', {'Accept': 'application/json',
                                                                 'User-Agent': '148ai-social-login'}, None)
        payload = _json(resp.body)
        if resp.status != 200 or not isinstance(payload, dict):
            raise ProviderFailed('facebook', f'graph HTTP {resp.status} {_error_word(payload)}')
        subject = payload.get('id')
        if not isinstance(subject, str) or not subject.isdigit() or len(subject) > 64:
            raise ProviderFailed('facebook', 'graph returned no id')
        # Facebook asserts no email_verified: the address is kept as the identity's, unverified, and never links.
        return VerifiedIdentity('facebook', subject, normalized_email(payload.get('email')), False)

    # -- 3. the linking rule
    def resolve(self, identity: VerifiedIdentity, *, now: datetime) -> Resolution:
        """The account this identity signs in to (the rule in the module docstring). A concurrent sign-in of the same
        identity or e-mail is resolved again once; a second conflict is a failure, never a guess."""
        for attempt in (1, 2):
            try:
                return self._resolve_once(identity, now)
            except (IdentityConflict, AccountExists):
                if attempt == 2:
                    raise
        raise AssertionError('unreachable')

    def _resolve_once(self, identity: VerifiedIdentity, now: datetime) -> Resolution:
        linked = self._repo.identity_by_subject(identity.provider, identity.subject)
        if linked is not None:
            account = self._identity.account_by_id(linked.account_id)
            if account is None or account.status in UNAVAILABLE_STATUSES:
                raise AccountUnavailable(identity.provider, 'linked account unavailable')
            self._repo.record_login(identity.provider, identity.subject, identity.email, identity.email_verified, now)
            return Resolution('signed_in', account.id)
        if identity.email and identity.email_verified:
            account = self._identity.account_by_email(identity.email)
            if account is not None:
                if account.status in UNAVAILABLE_STATUSES:
                    raise AccountUnavailable(identity.provider, 'account unavailable')
                if account.email_verified_at is None:
                    return Resolution('password_required', account.id, self._new_pending_link(account, identity, now))
                self._repo.link_identity(self._link_record(account.id, identity, now))
                return Resolution('linked', account.id)
            return Resolution('created', self._create(identity.email, True, identity, now))
        return Resolution('created', self._create(placeholder_email(identity.provider), False, identity, now))

    def _link_record(self, account_id: str, identity: VerifiedIdentity, now: datetime) -> LinkedIdentity:
        return LinkedIdentity('oid_' + secrets.token_urlsafe(18), identity.provider, identity.subject, account_id,
                              identity.email, identity.email_verified, now, now)

    def _create(self, email: str, verified: bool, identity: VerifiedIdentity, now: datetime) -> str:
        account = self._identity.new_federated_account(email=email, email_verified=verified)
        self._repo.create_account_and_link(account, self._link_record(account.id, identity, now))
        return account.id

    def _new_pending_link(self, account: IdentityAccount, identity: VerifiedIdentity, now: datetime) -> str:
        raw = secrets.token_urlsafe(32)
        self._repo.create_pending_link(PendingLink(_sha256(raw), account.id, identity.provider, identity.subject,
                                                   account.email, now, now + PENDING_LINK_TTL))
        return raw

    def complete_pending_link(self, raw_token: str | None, *, account_id: str) -> str | None:
        """After the account's password was typed in the browser that holds the pending link: link the identity, and
        mark the account's e-mail verified (the provider proved it, the password proved the account). The provider's
        key on success, None when there was nothing to link (no link, another account, expired, used)."""
        if not isinstance(raw_token, str) or not _TOKEN_CHARS.match(raw_token):
            return None
        now = self._now()
        link = self._repo.consume_pending_link(_sha256(raw_token), account_id, now)
        if link is None:
            return None
        account = self._identity.account_by_id(account_id)
        if account is None or account.email != link.email or account.status in UNAVAILABLE_STATUSES:
            return None
        try:
            self._repo.link_identity(LinkedIdentity('oid_' + secrets.token_urlsafe(18), link.provider, link.subject,
                                                    account_id, link.email, True, now, now))
        except IdentityConflict:
            return None
        if account.email_verified_at is None:
            self._identity.mark_email_verified(account_id)
        _log.info('social sign-in %s: linked after the password', link.provider)
        return link.provider

    # -- 4. the linked accounts of the signed-in account (tenant: account_id only)
    def identities(self, account_id: str) -> list[dict]:
        return [i.to_public() for i in self._repo.identities_for_account(account_id)]

    def sign_in_methods(self, account_id: str) -> dict:
        account = self._identity.account_by_id(account_id)
        return {'password': bool(account) and self._identity.password_usable(account),
                'email_placeholder': bool(account) and is_placeholder_email(account.email),
                'identities': self.identities(account_id)}

    def unlink(self, account_id: str, provider: str) -> str:
        if provider not in PROVIDERS:
            raise UnknownProvider(str(provider)[:20])
        return self._repo.unlink_identity(account_id, provider)


def _param(params: Mapping[str, str], name: str) -> str | None:
    value = params.get(name)
    if not isinstance(value, str) or not value or len(value) > MAX_PARAM_CHARS:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return None
    return value


def parse_form(body: bytes, content_type: str) -> dict[str, str]:
    """Apple's form_post body (application/x-www-form-urlencoded), read without a multipart library: one value per
    name, a bounded number of fields, anything else empty."""
    from urllib.parse import parse_qsl
    if content_type.split(';')[0].strip().lower() != 'application/x-www-form-urlencoded' or len(body) > 65_536:
        return {}
    try:
        pairs = parse_qsl(body.decode('utf-8'), keep_blank_values=False, strict_parsing=False, max_num_fields=20)
    except (UnicodeDecodeError, ValueError):
        return {}
    out: dict[str, str] = {}
    for key, value in pairs:
        out.setdefault(key, value)
    return out


def binding_cookie(*, secure: bool) -> dict:
    """The cookie that ties a state to the browser that started it. SameSite=None so Apple's cross-site POST carries
    it (it proves nothing alone: it only has to equal the state's own binding); Lax on plain-http local development,
    where a None cookie would be refused."""
    return {'key': BINDING_COOKIE, 'httponly': True, 'secure': secure, 'samesite': 'none' if secure else 'lax',
            'path': '/api/v28/auth/oauth/', 'max_age': int(STATE_TTL.total_seconds())}


def pending_link_cookie(*, secure: bool) -> dict:
    return {'key': PENDING_LINK_COOKIE, 'httponly': True, 'secure': secure, 'samesite': 'strict',
            'path': '/api/v28/auth/', 'max_age': int(PENDING_LINK_TTL.total_seconds())}
