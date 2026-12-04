"""Unsplash API client, server side only (the owner, 2026-11-30: photos for customer sites, the customer chooses).

The terms this module keeps (https://help.unsplash.com/en/articles/2511245-unsplash-api-guidelines, read 2026-11-30):
  1. Hotlink: the photo is shown from `urls.regular` exactly as the API returned it (its `ixid` parameter is not
     rewritten, the host is not changed). Nothing is downloaded or re-hosted.
  2. Download tracking: when a customer CHOOSES a photo, `links.download_location` is requested (track_download).
  3. Attribution: the photographer's name and profile link are returned with every photo, with the
     `utm_source=148ai&utm_medium=referral` parameters Unsplash asks for on every link back.
  4. The Access Key stays on the server: it is read from the environment, sent only as `Authorization: Client-ID <key>`
     to api.unsplash.com, and never appears in a result, an error, a log line or a repr.
  5. "Non-automated": nothing here chooses a photo. `search` returns candidates, `photo` reads the one the caller
     names. The choice is the customer's (omni_prod/photo_picker.py records it).
The demo-mode limit is 50 requests an hour for the whole application, so every request, search, photo read and
download tracking alike, spends one unit of an hourly budget that must stay under 50 (HARD_CEILING). In production the
budget is the shared counter store every instance reads (omni_prod/rate_limits.py); an instance counting alone would
let N instances spend N budgets. There is no silent fallback: a missing key, an exhausted budget, a timeout, a
non-200 answer or an answer of the wrong shape raises UnsplashError with a stable `code`.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from urllib import error, parse, request

API_HOST = 'api.unsplash.com'
PHOTO_HOST = 'images.unsplash.com'
SITE_HOST = 'unsplash.com'
UTM = {'utm_source': '148ai', 'utm_medium': 'referral'}
HARD_CEILING = 49                 # Unsplash demo mode: 50 requests an hour; the budget is always below it
DEFAULT_BUDGET = 45
WINDOW_SECONDS = 3600
MAX_PER_PAGE = 9                  # the pick-grid shows 3 x 3
CONNECT_TIMEOUT_SECONDS = 8.0     # one request waits at most this long (urllib's timeout covers connect and each read)
MAX_BODY_BYTES = 1_000_000
ORIENTATIONS = ('landscape', 'portrait', 'squarish')
KEY_ENV = 'UNSPLASH_ACCESS_KEY'
BUDGET_ENV = 'UNSPLASH_HOURLY_BUDGET'


class UnsplashError(RuntimeError):
    """A stable `code`, a message that never carries the key or a header, and the HTTP status when there was one."""

    def __init__(self, code: str, message: str, *, status: int | None = None, retry_after: int | None = None):
        super().__init__(f'{code}: {message}')
        self.code, self.status, self.retry_after = code, status, retry_after


class NotConfigured(UnsplashError):
    pass


class BudgetExhausted(UnsplashError):
    pass


def with_utm(url: str) -> str:
    """A link back to Unsplash with the referral parameters its guidelines require, keeping any query it had."""
    parts = parse.urlsplit(url)
    query = [(k, v) for k, v in parse.parse_qsl(parts.query, keep_blank_values=True) if k not in UTM]
    query += list(UTM.items())
    return parse.urlunsplit((parts.scheme, parts.netloc, parts.path, parse.urlencode(query), parts.fragment))


# ---- the hourly budget ---------------------------------------------------------------------------------------------
def budget_limit(env=None) -> int:
    """The configured hourly budget. A value that is not a whole number, below 1 or at the demo limit raises."""
    raw = str((env if env is not None else os.environ).get(BUDGET_ENV, '') or '').strip()
    if not raw:
        return DEFAULT_BUDGET
    try:
        value = int(raw)
    except ValueError:
        raise UnsplashError('bad_budget', f'{BUDGET_ENV} is not a whole number') from None
    if not 1 <= value <= HARD_CEILING:
        raise UnsplashError('bad_budget', f'{BUDGET_ENV} must be from 1 to {HARD_CEILING} (Unsplash demo mode allows 50 an hour)')
    return value


class InProcessBudget:
    """A sliding hour counted in this process: for tests and development. Production uses a shared store
    (see SharedBudget), because instances that count alone each spend a whole budget."""

    def __init__(self, limit: int = DEFAULT_BUDGET, *, clock=time.time):
        if not 1 <= limit <= HARD_CEILING:
            raise UnsplashError('bad_budget', f'the budget must be from 1 to {HARD_CEILING}')
        self.limit, self.clock, self._hits, self._lock = limit, clock, deque(), threading.Lock()

    def spend(self) -> None:
        now = self.clock()
        with self._lock:
            while self._hits and now - self._hits[0] >= WINDOW_SECONDS:
                self._hits.popleft()
            if len(self._hits) >= self.limit:
                wait = max(1, int(WINDOW_SECONDS - (now - self._hits[0])))
                raise BudgetExhausted('budget_exhausted', f'{self.limit} requests an hour are spent', retry_after=wait)
            self._hits.append(now)


class SharedBudget:
    """The hourly budget in the platform's shared counter store (omni_prod/rate_limits.py: one row per window, read by
    every instance). Fails closed: a store that cannot answer is an error, never an unlimited budget."""

    def __init__(self, limiter, limit: int = DEFAULT_BUDGET):
        from ..rate_limits import HOUR, Limit
        if not 1 <= limit <= HARD_CEILING:
            raise UnsplashError('bad_budget', f'the budget must be from 1 to {HARD_CEILING}')
        self._limiter = limiter
        self.limit = Limit('unsplash_api_hour', limit, HOUR, 'identifier',
                           'Unsplash demo mode allows 50 requests an hour for the whole application (the key is '
                           'one for every instance); the budget is kept under it, counted once for all instances.')

    def spend(self) -> None:
        from ..rate_limits import StoreUnavailable
        try:
            hits = self._limiter.subjects((self.limit,), headers={}, cookies={}, peer=None, identifier='application')
            verdict = self._limiter.check(hits)
        except StoreUnavailable as exc:
            raise UnsplashError('budget_store_unavailable', f'the shared counter store did not answer ({type(exc).__name__})') from None
        if not verdict.allowed:
            raise BudgetExhausted('budget_exhausted', f'{self.limit.limit} requests an hour are spent',
                                  retry_after=verdict.retry_after)


# ---- the transport -------------------------------------------------------------------------------------------------
class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def urllib_transport(method: str, url: str, headers: dict, timeout: float) -> tuple[int, dict, bytes]:
    """(status, headers, body) of one request; never follows a redirect, never reads past MAX_BODY_BYTES."""
    req = request.Request(url, headers=headers, method=method)
    opener = request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read(MAX_BODY_BYTES + 1)
    except error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read(MAX_BODY_BYTES + 1)


# ---- the client ----------------------------------------------------------------------------------------------------
def _text(value, limit: int) -> str:
    return ' '.join(str(value or '').split())[:limit]


def _https_host(url, host: str, what: str) -> str:
    parts = parse.urlsplit(str(url or ''))
    if parts.scheme != 'https' or parts.hostname != host or parts.username or parts.password:
        raise UnsplashError('bad_response', f'{what} is not an https address on {host}')
    return str(url)


def normalise(raw: dict) -> dict:
    """The fields a customer site needs from one API photo; anything of the wrong shape raises (never a half photo)."""
    try:
        user = raw['user']
        urls = raw['urls']
        out = {
            'id': _text(raw['id'], 40),
            'alt': _text(raw.get('alt_description') or raw.get('description'), 160),
            'width': int(raw['width']), 'height': int(raw['height']),
            'thumb': _https_host(urls['small'], PHOTO_HOST, 'urls.small'),
            'regular': _https_host(urls['regular'], PHOTO_HOST, 'urls.regular'),     # as returned: ixid kept
            'photographer': _text(user['name'], 80),
            'photographer_url': with_utm(_https_host(user['links']['html'], SITE_HOST, 'user.links.html')),
            'photo_url': with_utm(_https_host(raw['links']['html'], SITE_HOST, 'links.html')),
            'download_location': _https_host(raw['links']['download_location'], API_HOST, 'links.download_location'),
        }
    except UnsplashError:
        raise
    except (KeyError, TypeError, ValueError):
        raise UnsplashError('bad_response', 'a photo of the answer lacks a field the site needs') from None
    if not out['id'] or not out['photographer']:
        raise UnsplashError('bad_response', 'a photo of the answer has no id or no photographer')
    return out


class UnsplashClient:
    def __init__(self, env=None, *, transport=urllib_transport, budget=None, timeout: float = CONNECT_TIMEOUT_SECONDS):
        env = os.environ if env is None else env
        self._key = str(env.get(KEY_ENV, '') or '').strip()
        self._transport, self._timeout = transport, timeout
        self._budget = budget if budget is not None else InProcessBudget(budget_limit(env))

    def __repr__(self) -> str:
        return f'<UnsplashClient configured={bool(self._key)}>'

    @property
    def configured(self) -> bool:
        return bool(self._key)

    def _get(self, url: str) -> dict:
        if not self._key:
            raise NotConfigured('not_configured', f'{KEY_ENV} is not set')
        self._budget.spend()                                  # the request is paid for before it goes out
        headers = {'Authorization': 'Client-ID ' + self._key, 'Accept-Version': 'v1', 'Accept': 'application/json'}
        try:
            status, reply, body = self._transport('GET', url, headers, self._timeout)
        except UnsplashError:
            raise
        except Exception as exc:                              # timeout, DNS, TLS: said, with the type only
            raise UnsplashError('upstream_unreachable', f'{type(exc).__name__} while calling Unsplash') from None
        if status in (401, 403):
            if str(reply.get('X-Ratelimit-Remaining', reply.get('x-ratelimit-remaining', ''))) == '0':
                raise BudgetExhausted('upstream_rate_limited', 'Unsplash says the hourly limit is spent', status=status)
            raise UnsplashError('upstream_refused', 'Unsplash refused the key', status=status)
        if status == 429:
            raise BudgetExhausted('upstream_rate_limited', 'Unsplash says the hourly limit is spent', status=status)
        if status != 200:
            raise UnsplashError('upstream_error', f'Unsplash answered {status}', status=status)
        if len(body) > MAX_BODY_BYTES:
            raise UnsplashError('bad_response', 'the answer is larger than allowed')
        try:
            data = json.loads(body)
        except ValueError:
            raise UnsplashError('bad_response', 'the answer is not JSON') from None
        if not isinstance(data, dict):
            raise UnsplashError('bad_response', 'the answer is not an object')
        return data

    def search(self, query: str, *, orientation: str = 'landscape', per_page: int = MAX_PER_PAGE) -> list[dict]:
        query = _text(query, 100)
        if not query:
            raise UnsplashError('bad_request', 'the search words are empty')
        if orientation not in ORIENTATIONS:
            raise UnsplashError('bad_request', f'orientation must be one of {ORIENTATIONS}')
        if not isinstance(per_page, int) or not 1 <= per_page <= MAX_PER_PAGE:
            raise UnsplashError('bad_request', f'per_page must be from 1 to {MAX_PER_PAGE}')
        url = f'https://{API_HOST}/search/photos?' + parse.urlencode(
            {'query': query, 'orientation': orientation, 'per_page': per_page, 'page': 1, 'content_filter': 'high'})
        results = self._get(url).get('results')
        if not isinstance(results, list):
            raise UnsplashError('bad_response', 'the answer has no results list')
        return [normalise(r) for r in results[:per_page]]

    def photo(self, photo_id: str) -> dict:
        photo_id = str(photo_id or '')
        if not photo_id or not all(c.isalnum() or c in '-_' for c in photo_id) or len(photo_id) > 40:
            raise UnsplashError('bad_request', 'the photo id is not an Unsplash id')
        return normalise(self._get(f'https://{API_HOST}/photos/{photo_id}'))

    def track_download(self, photo: dict) -> None:
        """Triggers the download endpoint of a photo the customer chose (guideline 2). The address is the one the API
        returned for that photo, checked to be on api.unsplash.com; no photo bytes are fetched."""
        url = _https_host(photo.get('download_location'), API_HOST, 'download_location')
        if parse.urlsplit(url).path != f'/photos/{photo["id"]}/download':
            raise UnsplashError('bad_response', 'download_location is not the download endpoint of this photo')
        self._get(url)
