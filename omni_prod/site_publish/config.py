"""What publishing needs, read from the environment, and the loud refusal when it is missing (spec section 3.3, 5).

OMNI_SITE_PUBLISH is a flag: '' / '0' / 'off' is off, '1' / 'on' is on, anything else raises (an unknown value never
turns a feature on or off silently). With the flag on, OMNI_SITES_DOMAIN (a host name with no scheme, no port, no wildcard)
and the object store (OMNI_S3_*, the one the workspace already uses) must be set. The names of what is missing are
reported; no value is ever printed."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

_ON, _OFF = ('1', 'on', 'true'), ('', '0', 'off', 'false')
_DOMAIN = re.compile(r'^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$')
S3_VARS = ('OMNI_S3_ENDPOINT', 'OMNI_S3_BUCKET', 'OMNI_S3_ACCESS_KEY', 'OMNI_S3_SECRET_KEY')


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


def load(environ=None) -> SitesConfig:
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
    missing += [v for v in S3_VARS if not (env.get(v) or '').strip()]
    if missing:
        raise SitesNotConfigured(missing)
    return SitesConfig(domain=domain)


def object_store(environ=None):
    """The object store the workspace already uses (OMNI_S3_*, S3-compatible; R2 is recognised): no new provider."""
    env = environ if environ is not None else os.environ
    missing = [v for v in S3_VARS if not (env.get(v) or '').strip()]
    if missing:
        raise SitesNotConfigured(missing)
    from ..storage import S3ArtifactStore
    return S3ArtifactStore(endpoint=env['OMNI_S3_ENDPOINT'].strip(), bucket=env['OMNI_S3_BUCKET'].strip(),
                           access_key=env['OMNI_S3_ACCESS_KEY'].strip(), secret_key=env['OMNI_S3_SECRET_KEY'].strip())
