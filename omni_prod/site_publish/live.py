"""The live check (spec 5.4 step 7, criterion 1): after the pointer is switched, the public address is fetched like a visitor
would and the bytes that arrive are compared, by hash, with the manifest. A site is `LIVE` only after every file matched;
anything else (a refusal, a timeout, a different byte, a missing file) is a failed publish and the pointer goes back.

`fetch(url)` returns (status, body bytes) and raises on a network failure; the real one is `fetch_https`. The check is
bounded: one fetch per manifest file (the snapshot caps them) and a deadline for the whole check.

Every URL carries `?release=<the release id>`. The public address answers with `s-maxage=30`, so a cache in front of it may hold
the PREVIOUS release's bytes for up to 30 seconds; a republish inside that window would be read back as `bytes_differ`, reverted,
and shown to the customer as a failure of a publish that worked. A query string the cache has never seen is a cache miss, so the
check reads what the origin serves NOW. serve.py ignores the query. (What a visitor gets from the cache for 30 seconds after a
republish is the documented bound of serve.py, not something this check can see.)"""
from __future__ import annotations

import time
import urllib.error
import urllib.request
from urllib.parse import quote
from datetime import datetime, timezone

from .snapshot import INDEX, sha256

TIMEOUT_S = 8.0
DEADLINE_S = 30.0
MAX_BODY = 12 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def fetch_https(url: str, *, timeout: float = TIMEOUT_S) -> tuple[int, bytes]:
    """GET `url` (https only, no redirects, a size cap). A 4xx/5xx is a (status, body), not an exception."""
    if not url.lower().startswith('https://'):
        raise ValueError('the live check fetches https addresses only')
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={'User-Agent': '148ai-live-check', 'Cache-Control': 'no-cache'})
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read(MAX_BODY + 1)[:MAX_BODY]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(MAX_BODY + 1)[:MAX_BODY]


def check(manifest: dict, address: str, fetch=fetch_https, *, release_id: str, deadline_s: float = DEADLINE_S,
          clock=time.monotonic) -> dict:
    """{'ok': bool, 'address', 'checked', 'files': [...], 'reason'?, 'at'}. `address` ends with '/'."""
    started = clock()
    out = {'ok': False, 'address': address, 'checked': 0, 'files': [], 'at': datetime.now(timezone.utc).isoformat()}
    expect = {e['path']: e['sha256'] for e in manifest['files']}
    probes = [('/', expect[INDEX])] + sorted(expect.items())            # the bare address, then every file
    for path, want in probes:
        if clock() - started > deadline_s:
            out['reason'] = 'deadline'
            return out
        url = f"{address.rstrip('/')}{path}?release={quote(release_id, safe='')}"
        try:
            status, body = fetch(url)
        except Exception as exc:                                         # unreachable, refused, timed out: a failure, loudly
            out.update(reason='unreachable', detail=f'{path}: {type(exc).__name__}')
            return out
        got = sha256(body)
        out['files'].append({'path': path, 'status': status, 'sha256': got})
        out['checked'] += 1
        if status != 200:
            out.update(reason='status', detail=f'{path}: {status}')
            return out
        if got != want:
            out.update(reason='bytes_differ', detail=f'{path}: {got} != {want}')
            return out
    out['ok'] = True
    return out
