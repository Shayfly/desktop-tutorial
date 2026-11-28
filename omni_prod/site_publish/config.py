"""What publishing needs, read from the environment, and the loud refusal when it is missing (spec section 3.3, 5).

OMNI_SITE_PUBLISH is a flag: '' / '0' / 'off' is off, '1' / 'on' is on, anything else raises (an unknown value never
turns a feature on or off silently). With the flag on, OMNI_SITES_DOMAIN (a host name with no scheme, no port, no wildcard)
and the object store (OMNI_S3_*, the one the workspace already uses) must be set. The names of what is missing are
reported; no value is ever printed.

The sites domain is where customers' own JavaScript runs, so it must be a different SITE from the platform: it is refused at
load when it equals, is a parent of, or shares a registrable domain with any host of OMNI_ALLOWED_ORIGINS, OMNI_PUBLIC_BASE_URL,
the preview domain (PREVIEW_DOMAIN_TEMPLATE) or Vercel's own host variables (a page on a sibling subdomain can set a cookie for
the shared parent: session fixation), and when it is itself a public suffix ('vercel.app', 'co.il'). PUBLIC_SUFFIXES is a SMALL
EXPLICIT list of the multi-label suffixes that matter here, NOT the Public Suffix List (no network lookup, no vendored copy): a
suffix not on it is read as a single label, so its registrable domain is the last two labels, which refuses more, never less."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_ON, _OFF = ('1', 'on', 'true'), ('', '0', 'off', 'false')
_DOMAIN = re.compile(r'^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$')
S3_VARS = ('OMNI_S3_ENDPOINT', 'OMNI_S3_BUCKET', 'OMNI_S3_ACCESS_KEY', 'OMNI_S3_SECRET_KEY')
# The public sites app only READS. It may be given its own, narrower credentials (a database role limited to the site tables, an
# object-store key limited to sites/ and read-only); each is optional and falls back to the workspace's full one, which the app
# then reports loudly at startup (sites_app.credential_report). Both names of the key pair are given together or not at all.
SITES_DATABASE_VAR = 'OMNI_SITES_DATABASE_URL'
SITES_S3_KEY_VARS = ('OMNI_SITES_S3_ACCESS_KEY', 'OMNI_SITES_S3_SECRET_KEY')
# Where a customer may publish under their own sub-name: the suffix is shared by unrelated parties, so a cookie scoped to it, or
# a "registrable domain" computed without it, would be wrong. Single-label suffixes (com, net, il ...) need no entry: the
# fallback in registrable() already reads the last two labels.
PUBLIC_SUFFIXES = frozenset({
    'com', 'net', 'org', 'app', 'dev', 'io', 'ai', 'co', 'me', 'xyz', 'info', 'biz', 'il', 'uk', 'de', 'fr',
    'co.il', 'org.il', 'net.il', 'ac.il', 'gov.il', 'muni.il', 'co.uk', 'org.uk', 'ac.uk', 'com.au', 'co.nz', 'co.jp',
    'vercel.app', 'now.sh', 'github.io', 'gitlab.io', 'pages.dev', 'workers.dev', 'netlify.app', 'web.app',
    'firebaseapp.com', 'onrender.com', 'herokuapp.com', 'fly.dev', 'appspot.com', 'azurewebsites.net',
    'cloudfront.net', 'amazonaws.com', 'surge.sh', 'glitch.me', 'repl.co', 'ngrok.io', 'trycloudflare.com',
    'blogspot.com', 'wordpress.com', 'wixsite.com', 'framer.app', 'framer.website',
})
PLATFORM_HOST_VARS = ('OMNI_ALLOWED_ORIGINS', 'OMNI_PUBLIC_BASE_URL', 'PREVIEW_DOMAIN_TEMPLATE', 'VERCEL_URL',
                      'VERCEL_PROJECT_PRODUCTION_URL', 'VERCEL_BRANCH_URL')


# The platform's own registrable domains, FIXED here and checked whatever the environment holds: the sites app runs in its own
# project and may be given none of the platform host variables, and a guard that needs them fails open (review 2026-11-28).
FIXED_PLATFORM_DOMAINS = ('148ai.com', '148ailabs.com', '148aiv28.vercel.app')


def registrable(host: str) -> str:
    """The suffix-plus-one-label of a host name, by PUBLIC_SUFFIXES (the longest listed suffix; else the last label)."""
    labels = host.lower().rstrip('.').split('.')
    for n in range(1, len(labels)):                  # the longest suffix first
        if '.'.join(labels[n:]) in PUBLIC_SUFFIXES:
            return '.'.join(labels[n - 1:])
    return '.'.join(labels[-2:]) if len(labels) > 2 else '.'.join(labels)


def platform_hosts(env) -> list[tuple[str, str]]:
    """(variable, host) for every host the platform itself is reached on, read from the environment."""
    out = []
    for var in PLATFORM_HOST_VARS:
        for raw in (env.get(var) or '').replace('{preview_id}', 'x').split(','):
            raw = raw.strip()
            if not raw:
                continue
            host = (urlsplit(raw if '://' in raw else 'https://' + raw).hostname or '').lower().rstrip('.')
            if host:
                out.append((var, host))
    return out


def _refuse_shared_site(domain: str, env) -> None:
    if domain in PUBLIC_SUFFIXES:
        raise ValueError(f'OMNI_SITES_DOMAIN {domain!r} is a public suffix shared by unrelated sites; use a domain you own')
    for fixed in FIXED_PLATFORM_DOMAINS:
        if domain == fixed or domain.endswith('.' + fixed) or fixed.endswith('.' + domain) or registrable(domain) == registrable(fixed):
            raise ValueError(f'OMNI_SITES_DOMAIN {domain!r} is, or shares a site with, the platform\'s own domain {fixed!r}: '
                             'customers\' pages must live on a different site, never a sibling')
    hosts = platform_hosts(env)
    if not hosts:                                   # never read "nothing known" as "nothing shared"
        raise ValueError('OMNI_SITES_DOMAIN cannot be checked against the platform: none of ' + ', '.join(PLATFORM_HOST_VARS)
                         + ' is set (set OMNI_ALLOWED_ORIGINS to the platform address, also in the sites project)')
    for var, host in hosts:
        if (domain == host or host.endswith('.' + domain) or domain.endswith('.' + host)
                or registrable(domain) == registrable(host)):
            raise ValueError(f'OMNI_SITES_DOMAIN {domain!r} shares its registrable domain {registrable(host)!r} with the '
                             f'platform host in {var}: customers\' pages must live on a different site, never a sibling')


class SitesNotConfigured(RuntimeError):
    """Publishing is off or lacks something it needs; `missing` names what (never a value)."""

    def __init__(self, missing: list[str]):
        super().__init__('publishing is not configured: ' + ', '.join(missing))
        self.missing = list(missing)


def flag(environ=None) -> bool:
    raw = ((environ if environ is not None else os.environ).get('OMNI_SITE_PUBLISH') or '').strip().lower()
    if raw in _ON:
        return True
    if raw in _OFF:
        return False
    raise ValueError(f"OMNI_SITE_PUBLISH must be one of 1/on/true or 0/off/false/empty (got {raw!r})")


@dataclass(frozen=True)
class SitesConfig:
    domain: str

    def address(self, name: str) -> str:
        return f'https://{name}.{self.domain}/'


def s3_keys(env, role: str = 'control') -> tuple[str, str, bool]:
    """(access key, secret key, dedicated). `role` 'sites' (the public app) prefers OMNI_SITES_S3_*; anything else, or a
    sites app without them, uses the workspace's OMNI_S3_* (dedicated False). One of the pair alone is an error."""
    if role == 'sites':
        got = [(env.get(v) or '').strip() for v in SITES_S3_KEY_VARS]
        if any(got) and not all(got):
            raise SitesNotConfigured([v for v, g in zip(SITES_S3_KEY_VARS, got) if not g])
        if all(got):
            return got[0], got[1], True
    return (env.get('OMNI_S3_ACCESS_KEY') or '').strip(), (env.get('OMNI_S3_SECRET_KEY') or '').strip(), False


def _s3_missing(env, role: str) -> list[str]:
    missing = [v for v in S3_VARS[:2] if not (env.get(v) or '').strip()]
    access, secret, dedicated = s3_keys(env, role)
    if not dedicated:
        missing += [v for v, val in zip(S3_VARS[2:], (access, secret)) if not val]
    return missing


def load(environ=None, *, role: str = 'control') -> SitesConfig:
    """The configuration, or SitesNotConfigured naming what is missing. Called by every site route before it does anything."""
    env = environ if environ is not None else os.environ
    if not flag(env):
        raise SitesNotConfigured(['OMNI_SITE_PUBLISH'])
    missing = []
    domain = (env.get('OMNI_SITES_DOMAIN') or '').strip().lower().rstrip('.')
    if not domain:
        missing.append('OMNI_SITES_DOMAIN')
    elif not _DOMAIN.match(domain):
        raise ValueError('OMNI_SITES_DOMAIN must be a plain host name such as example.net (no scheme, port or wildcard)')
    else:
        _refuse_shared_site(domain, env)
    missing += _s3_missing(env, role)
    if missing:
        raise SitesNotConfigured(missing)
    return SitesConfig(domain=domain)


def object_store(environ=None, *, role: str = 'control'):
    """The object store the workspace already uses (OMNI_S3_*, S3-compatible; R2 is recognised): no new provider."""
    env = environ if environ is not None else os.environ
    missing = _s3_missing(env, role)
    if missing:
        raise SitesNotConfigured(missing)
    access, secret, _ = s3_keys(env, role)
    from ..storage import S3ArtifactStore
    return S3ArtifactStore(endpoint=env['OMNI_S3_ENDPOINT'].strip(), bucket=env['OMNI_S3_BUCKET'].strip(),
                           access_key=access, secret_key=secret)
