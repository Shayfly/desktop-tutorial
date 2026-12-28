"""The public sites app (warehouse item 131, spec section 3.1 option A1): the one thing a separate sites project runs.

It answers GET and HEAD on `<name>.<sites domain>` with the bytes of the live release and nothing else: no account routes,
no generated code run on our side, no write to any table. It is NOT mounted in the control plane (investor_app) on purpose: a
flood of visitors or a bug here must not reach the control plane. It is not deployed by this repository; creating the project
and pointing the sites domain at it needs the owner (docs/spec/publish-to-a-real-address.md, section 7, decisions 1 and 2).

CREDENTIALS, said as they are (review 2026-11-28): this code does NOT by itself make the app read-only. Without
OMNI_SITES_DATABASE_URL and OMNI_SITES_S3_ACCESS_KEY / OMNI_SITES_S3_SECRET_KEY it connects with the workspace's full
OMNI_DATABASE_URL and its read/write OMNI_S3_* key, and says so in the log at startup (credential_report). The app is read-only
only when the owner creates a database role limited to the site tables (plus column reads of creator_projects(id, owner_id,
deleted_at) and creator_accounts(id, account_status)) and an object-store key that is read-only and scoped to sites/, and sets
those variables. That is required before the flag goes on (STATUS.md).

Unconfigured (flag off, no domain, no object store, no database) every request answers 503 with the names of what is
missing, never a default page; so does a flag value nobody knows, a sites domain that shares a site with the platform, and a
database without migration 051 (named in the answer)."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

from .site_publish import config as cfg
from .site_publish import serve as sv
from .site_publish.store import SiteStoreMissing

log = logging.getLogger('omni_prod.sites_app')
_state: dict = {}


def credential_report(env=None) -> list[str]:
    """One sentence per credential this app runs with at full strength (empty when both are the narrow ones)."""
    env = env if env is not None else os.environ
    out = []
    if not (env.get(cfg.SITES_DATABASE_VAR) or '').strip():
        out.append(f'the sites app runs with the FULL database credentials (OMNI_DATABASE_URL: read and write on every table); '
                   f'set {cfg.SITES_DATABASE_VAR} to a role limited to the site tables')
    if not all((env.get(v) or '').strip() for v in cfg.SITES_S3_KEY_VARS):
        out.append('the sites app runs with the workspace\'s read/write object-store key (OMNI_S3_ACCESS_KEY); set '
                   + ' and '.join(cfg.SITES_S3_KEY_VARS) + ' to a read-only key scoped to sites/')
    return out


def _log_credentials(env=None) -> None:
    for line in credential_report(env):
        log.warning('SITES APP: %s', line)


@asynccontextmanager
async def _lifespan(_app):
    _log_credentials()                    # at startup, before the first visitor, not only at the first request
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=_lifespan)


def _wiring():
    """(store, objects, domain) built once; raises SitesNotConfigured naming what is missing."""
    if not _state:
        conf = cfg.load(role='sites')
        url = (os.getenv(cfg.SITES_DATABASE_VAR, '') or os.getenv('OMNI_DATABASE_URL', '')).strip()
        if not url:
            raise cfg.SitesNotConfigured([cfg.SITES_DATABASE_VAR + ' (or OMNI_DATABASE_URL)'])
        from .db import DatabasePool
        from .site_publish.store import SiteStore
        objects = cfg.object_store(role='sites')
        _log_credentials()
        _state.update(store=SiteStore(DatabasePool(url)), objects=objects, domain=conf.domain)
    return _state['store'], _state['objects'], _state['domain']


def _refuse(status: int, text: str) -> Response:
    return Response(text, status_code=status, headers={'Cache-Control': 'no-store'}, media_type='text/plain')


@app.api_route('/{path:path}', methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'])
def sites(path: str, request: Request) -> Response:
    if request.method not in ('GET', 'HEAD'):
        return Response('method not allowed', status_code=405, headers={'Allow': 'GET, HEAD', 'Cache-Control': 'no-store'})
    try:
        store, objects, domain = _wiring()
    except cfg.SitesNotConfigured as exc:
        return _refuse(503, 'sites are not configured: ' + ', '.join(exc.missing))
    except ValueError as exc:                                            # an unknown flag value, a domain shared with the platform
        return _refuse(503, 'sites are misconfigured: ' + str(exc))
    try:
        status, headers, body = sv.serve(store, objects, request.headers.get('host', ''), '/' + path, domain,
                                         method=request.method, range_header=request.headers.get('range', ''))
    except SiteStoreMissing as exc:
        return _refuse(503, 'sites are not installed on this database: ' + str(exc))
    return Response(content=body, status_code=status, headers=headers)
