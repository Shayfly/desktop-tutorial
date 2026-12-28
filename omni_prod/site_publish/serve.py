"""What the public address answers (spec section 3.1, 5.2): `serve(store, objects, host, path, domain)` -> (status, headers, body).

The public app runs no generated code on our side: it reads the site row by name, the live release by the site's pointer, the
manifest by its key and each file by its hash, and returns the bytes. (It reads two columns of the customer tables to refuse
a deleted project's or account's site, store.site_for_serving; "holds no account data" is NOT claimed: see STATUS.md for the
read-only database role and the read-only object key this app must run with before the flag goes on.) Every byte that leaves was checked
against the hash the manifest names (a file whose bytes differ is answered 502, never served). Only a site whose state is
exactly 'published' with a live release is served; any other state, including one this code does not know, is 404 (never
read as published). GET and HEAD only; the caller answers 405 for the rest.

Cache: a document lives 30 seconds at the edge (`s-maxage`) and is revalidated by its hash (ETag), so an unpublish reaches
every visitor within that bound once the provider's cache honours it (not verified against a real CDN; it needs the owner's
domain). A refusal is never cached. The query string is ignored: the live check adds one per release so that a cache in front of
the address cannot hand it a previous release's bytes.

Headers on every answer: X-Frame-Options DENY and a Content-Security-Policy. The policy of a page (PAGE_CSP) fits a static
content site: its own inline CSS and JS run ('unsafe-inline'; the pages are generated with them), fonts, styles, scripts and
pictures may come from https addresses, `connect-src 'none'` (a page cannot send data anywhere: the snapshot refuses a page
that tries), no plug-ins, no <base> tricks, forms only to https addresses (the snapshot refuses a form to this address), and
`frame-ancestors 'none'` so no other site can put a customer's page in a frame. A refusal page has its own, stricter policy.

A store or object failure is logged (type and traceback, never a value) and answered 502; a database without migration 051
(SiteStoreMissing) is not hidden: the caller answers 503."""
from __future__ import annotations

import json
import logging
import posixpath
import re
from urllib.parse import unquote, urlsplit

from . import names
from .snapshot import sha256
from .store import SiteStoreMissing
from .words import say

log = logging.getLogger('omni_prod.site_publish.serve')
CACHE = 'public, max-age=0, s-maxage=30, must-revalidate'
PAGE_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https:; style-src 'self' 'unsafe-inline' https:; "
            "font-src 'self' data: https:; img-src 'self' data: https:; media-src 'self' data: https:; frame-src https:; "
            "connect-src 'none'; object-src 'none'; base-uri 'self'; form-action https:; frame-ancestors 'none'")
REFUSAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
_BASE = {'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'strict-origin-when-cross-origin',
         'X-Frame-Options': 'DENY'}
_PORT = re.compile(r':\d{1,5}$')


def _page(status: int, code: str) -> tuple[int, dict, bytes]:
    body = (f'<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="robots" content="noindex">'
            f'<title>{say(code, "he")}</title><body style="font-family:sans-serif;text-align:center;margin:4rem 1rem">'
            f'<p>{say(code, "he")}</p><p lang="en" dir="ltr" style="color:#555">{say(code, "en")}</p>'
            f'<p lang="ar" dir="rtl" style="color:#555">{say(code, "ar")}</p></body></html>')
    return status, {**_BASE, 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store',
                    'Content-Security-Policy': REFUSAL_CSP}, body.encode('utf-8')


def label_of(host: str, domain: str) -> str | None:
    """The site's name from the Host header, or None (not a single label under the sites domain)."""
    h = _PORT.sub('', (host or '').strip().lower()).rstrip('.')      # 'shop.example.net.:443' is 'shop.example.net'
    suffix = '.' + domain
    if not h.endswith(suffix):
        return None
    label = h[:-len(suffix)]
    return label if names.allowed(label) else None


def _ranged(headers: dict, data: bytes, wanted: str) -> tuple[int, dict, bytes]:
    """A video is asked for in parts (a phone plays none without it). One range; anything else gets the whole file."""
    headers = {**headers, 'Accept-Ranges': 'bytes'}
    found = re.fullmatch(r'bytes=(\d{1,12})-(\d{0,12})', (wanted or '').strip())
    if not found:
        return 200, headers, data
    first, last = int(found[1]), min(int(found[2] or len(data) - 1), len(data) - 1)
    if first > last:
        return 200, headers, data
    part = data[first:last + 1]
    return 206, {**headers, 'Content-Range': f'bytes {first}-{last}/{len(data)}', 'Content-Length': str(len(part))}, part


def serve(store, objects, host: str, path: str, domain: str, *, method: str = 'GET',
          range_header: str = '') -> tuple[int, dict, bytes]:
    label = label_of(host, domain)
    if label is None:
        return _page(404, 'visitor_unknown')
    try:
        site, gone = store.site_for_serving(label)
    except SiteStoreMissing:
        raise
    except Exception as exc:                                             # the database is down: loud, never a guess
        log.error('site lookup failed (%s)', type(exc).__name__, exc_info=True)
        return _page(502, 'visitor_broken')
    if site is None:
        return _page(404, 'visitor_unknown')
    if gone:                                                             # its project or its account was deleted
        return _page(410, 'visitor_gone')
    if site.state != 'published' or not site.live_release_id:
        return _page(404, 'visitor_down')
    try:
        release = store.release(site.live_release_id)
    except SiteStoreMissing:
        raise
    except Exception as exc:
        log.error('release lookup failed (%s)', type(exc).__name__, exc_info=True)
        return _page(502, 'visitor_broken')
    if release is None or release.status not in ('READY', 'LIVE') or not release.manifest_key or not release.manifest_sha256:
        log.error('the live release of site %s is missing or incomplete', site.id)
        return _page(502, 'visitor_broken')
    try:
        raw = objects.get_bytes(release.manifest_key)
        if sha256(raw) != release.manifest_sha256:
            log.error('the manifest of release %s differs from its recorded hash', release.id)
            return _page(502, 'visitor_broken')
        manifest = json.loads(raw)
        p = unquote(urlsplit(path or '/').path) or '/'
        wanted = posixpath.normpath(p + 'index.html' if p.endswith('/') else p)
        entry = next((e for e in manifest['files'] if e['path'] == wanted), None)
        if entry is None:
            return _page(404, 'visitor_unknown')
        data = objects.get_bytes(f'sites/files/{entry["sha256"]}')
        if sha256(data) != entry['sha256']:
            log.error('a file of release %s differs from its recorded hash', release.id)
            return _page(502, 'visitor_broken')
    except Exception as exc:                                             # the store is down: loud, never a half page
        log.error('the object store failed (%s)', type(exc).__name__, exc_info=True)
        return _page(502, 'visitor_broken')
    headers = {**_BASE, 'Content-Type': entry['content_type'], 'Cache-Control': CACHE, 'ETag': f'"{entry["sha256"]}"',
               'Content-Length': str(len(data)), 'Content-Security-Policy': PAGE_CSP}
    status = 200
    if entry['content_type'] == 'video/mp4':
        status, headers, data = _ranged(headers, data, range_header)
    return status, headers, (b'' if method == 'HEAD' else data)
