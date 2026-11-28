"""The public sites app (warehouse item 131, spec section 3.1 option A1): the one thing a separate sites project runs.

It answers GET and HEAD on `<name>.<sites domain>` with the bytes of the live release and nothing else: no account routes,
no generated code, no write to any table. It is NOT mounted in the control plane (investor_app) on purpose: a flood of
visitors or a bug here must not reach account data. It is not deployed by this repository; creating the project and
pointing the sites domain at it needs the owner (docs/spec/publish-to-a-real-address.md, section 7, decisions 1 and 2).

Unconfigured (flag off, no domain, no object store, no database) every request answers 503 with the names of what is
missing, never a default page."""
from __future__ import annotations

import os

from fastapi import FastAPI, Request, Response

from .site_publish import config as cfg
from .site_publish import serve as sv

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_state: dict = {}


def _wiring():
    """(store, objects, domain) built once; raises SitesNotConfigured naming what is missing."""
    if not _state:
        conf = cfg.load()
        url = os.getenv('OMNI_DATABASE_URL', '').strip()
        if not url:
            raise cfg.SitesNotConfigured(['OMNI_DATABASE_URL'])
        from .db import DatabasePool
        from .site_publish.store import SiteStore
        _state.update(store=SiteStore(DatabasePool(url)), objects=cfg.object_store(), domain=conf.domain)
    return _state['store'], _state['objects'], _state['domain']


@app.api_route('/{path:path}', methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'])
def sites(path: str, request: Request) -> Response:
    if request.method not in ('GET', 'HEAD'):
        return Response('method not allowed', status_code=405, headers={'Allow': 'GET, HEAD', 'Cache-Control': 'no-store'})
    try:
        store, objects, domain = _wiring()
    except cfg.SitesNotConfigured as exc:
        return Response('sites are not configured: ' + ', '.join(exc.missing), status_code=503,
                        headers={'Cache-Control': 'no-store'}, media_type='text/plain')
    status, headers, body = sv.serve(store, objects, request.headers.get('host', ''), '/' + path, domain,
                                     method=request.method)
    return Response(content=body, status_code=status, headers=headers)
