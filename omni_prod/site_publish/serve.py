"""What the public address answers (spec section 3.1, 5.2): `serve(store, objects, host, path, domain)` -> (status, headers, body).

The sites project holds no account data and runs no generated code: it reads the site row by name, the live release by the
site's pointer, the manifest by its key and each file by its hash, and returns the bytes. Every byte that leaves was checked
against the hash the manifest names (a file whose bytes differ is answered 502, never served). Only a site whose state is
exactly 'published' with a live release is served; any other state, including one this code does not know, is 404 (never
read as published). GET and HEAD only; the caller answers 405 for the rest.

Cache: a document lives 30 seconds at the edge (`s-maxage`) and is revalidated by its hash (ETag), so an unpublish reaches
every visitor within that bound once the provider's cache honours it (not verified against a real CDN; it needs the owner's
domain). A refusal is never cached."""
from __future__ import annotations

import json
import posixpath
from urllib.parse import unquote, urlsplit

from . import names
from .snapshot import sha256
from .words import say

CACHE = 'public, max-age=0, s-maxage=30, must-revalidate'
_BASE = {'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'strict-origin-when-cross-origin'}


def _page(status: int, code: str) -> tuple[int, dict, bytes]:
    body = (f'<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="robots" content="noindex">'
            f'<title>{say(code, "he")}</title><body style="font-family:sans-serif;text-align:center;margin:4rem 1rem">'
            f'<p>{say(code, "he")}</p><p lang="en" dir="ltr" style="color:#555">{say(code, "en")}</p></body></html>')
    return status, {**_BASE, 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}, body.encode('utf-8')


def label_of(host: str, domain: str) -> str | None:
    """The site's name from the Host header, or None (not a single label under the sites domain)."""
    h = (host or '').strip().lower().rstrip('.')
    h = h.rsplit(':', 1)[0] if ':' in h and not h.endswith(']') else h
    suffix = '.' + domain
    if not h.endswith(suffix):
        return None
    label = h[:-len(suffix)]
    return label if names.allowed(label) else None


def serve(store, objects, host: str, path: str, domain: str, *, method: str = 'GET') -> tuple[int, dict, bytes]:
    label = label_of(host, domain)
    if label is None:
        return _page(404, 'visitor_unknown')
    site = store.site_by_name(label)
    if site is None:
        return _page(404, 'visitor_unknown')
    if site.state != 'published' or not site.live_release_id:
        return _page(404, 'visitor_down')
    release = store.release(site.live_release_id)
    if release is None or release.status not in ('READY', 'LIVE') or not release.manifest_key or not release.manifest_sha256:
        return _page(502, 'visitor_broken')
    try:
        raw = objects.get_bytes(release.manifest_key)
        if sha256(raw) != release.manifest_sha256:
            return _page(502, 'visitor_broken')
        manifest = json.loads(raw)
        p = unquote(urlsplit(path or '/').path) or '/'
        wanted = posixpath.normpath(p + 'index.html' if p.endswith('/') else p)
        entry = next((e for e in manifest['files'] if e['path'] == wanted), None)
        if entry is None:
            return _page(404, 'visitor_unknown')
        data = objects.get_bytes(f'sites/files/{entry["sha256"]}')
        if sha256(data) != entry['sha256']:
            return _page(502, 'visitor_broken')
    except Exception:                                                    # the store is down: loud, never a half page
        return _page(502, 'visitor_broken')
    headers = {**_BASE, 'Content-Type': entry['content_type'], 'Cache-Control': CACHE, 'ETag': f'"{entry["sha256"]}"',
               'Content-Length': str(len(data))}
    return 200, headers, (b'' if method == 'HEAD' else data)
