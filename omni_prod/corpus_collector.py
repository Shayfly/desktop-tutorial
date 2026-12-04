"""The collector of the frozen reference corpus (warehouse 120; migration 045; the owner, 2026-11-29: "מאשר לפי ההמלצות
שלך", first with a hard cap of $10 in total).
The owner, 2026-11-30 (chat): "כן עד 5 דולר כל חודש אלא אם כן עברת את התקציב אז תשאל לעוד תקציב" = at most $5 per UTC
calendar month; when the month's budget is used up the collector stops loudly and says to ask the owner for more budget.
Nothing raises the cap by itself and nothing continues quietly.

32 categories x 5 Israeli business sites. For each category: Tavily /search per city (basic depth, 1 credit), then each
candidate's home page is fetched directly (no Tavily credit), checked against the acceptance conditions of migration 045
and DECISIONS 3-4 (Hebrew on the page AND an Israeli phone or address; not Wix; own site, not a directory; at least 3
pages, counted by Tavily /map; loads in under 5 s; not a chain of more than 10 branches), and written to
corpus/collected/<category>.json, the shape scripts/corpus_insert_sql.py reads.

THE SPEND CAP IS CODE, NOT A PROMISE. Every Tavily call goes through SpendGuard.charge(), which, BEFORE the call:
  1. reads Tavily's own metered usage (GET /usage, free). At the start of the run the ABSOLUTE reading is taken: it is
     the global figure for the key, whoever spent it and from whichever checkout (CLAUDE.md section 4: a global figure is
     read from the global source). If it cannot be read at the start, the run refuses to start;
  2. spent so far = max(this month's entry in the SHARED ledger, the absolute meter reading at the start)
                    + max(the meter's growth since the start, this run's own local count, never lowered);
     the ledger holds every run of the month by this user account on this machine (see below), so the month's total counts
     every clone and worktree whatever the meter does. The meter is an EXTRA floor: it covers another machine or a CI
     runner, which have no access to the ledger.
     Its semantics (`key.usage`, its billing period, whether it resets in the middle of a calendar month) are NOT
     verified until the first live run, which must record the reading in the evidence. A reading lower than the one the
     ledger recorded this month is a reset: it is reported and can never lower `spent`;
  3. adds the worst case of the call about to be made;
  4. raises BudgetExceeded when that sum, at the highest list price per credit, passes the cap. The call is not made.
The cap is therefore hard per UTC calendar month PER USER ACCOUNT ON ONE MACHINE (every clone and worktree shares one
ledger); another machine, another account or CI rests on the meter floor alone, unverified, until the follow-up workflow
persists the ledger. A usage
reading that fails or has an unknown shape raises too: no metering, no spend. A ledger that exists but cannot be read, is
in the old all-time format (no month to attribute), or has an unknown shape also raises. A run that crosses a UTC month
boundary stops at the next charge (the month is fixed at the start). The cap cannot be raised above $5 from the command
line.

THE LEDGER IS PER USER ACCOUNT. It lives at ${XDG_STATE_HOME:-~/.local/state}/148ai/corpus-ledger.json, outside any
repository, so every clone and every worktree of this user on the machine shares it, with its flock beside it: two runs by
this user cannot overlap (the second refuses to start, exit 4). There is no fallback: if the home directory is unknown or
the directory cannot be created, read or locked, the run is REFUSED. Another machine, another account or a CI runner has its
own ledger and only Tavily's meter floor protects the month there. Persisting the ledger across machines is NOT built here:
the GitHub Actions workflow of the follow-up PR persists it the way PR #625 does (a ledger artifact read back through the
Actions API, plus a workflow `concurrency:` group). The ledger is written BEFORE every paid call (the reservation) and after its response, and when a
run ends in any error, from the last successful charge and the local count, never by calling the meter again (a dead meter
must not lose what was paid), and atomically (temp file, then os.replace). A SIGKILL loses at most the response of one call.

Home pages are fetched only from public hosts: http/https only; every address the host resolves to (getaddrinfo; IPv4-mapped
IPv6 is judged by ipaddress itself) must be global, not private, loopback, link-local, multicast, reserved or unspecified; redirects are followed
by hand, at most 3, each target checked again. Residual risk, named: the connection resolves the name once more (DNS
rebinding between check and connect); the collector reads public pages only and writes no response body anywhere but the
judged fields.

A free PREFLIGHT runs before the first paid call: one known public host is resolved through the same check_public_url
path and one known page is fetched. If either fails the run is REFUSED ("no DNS/egress here"): a container without direct
DNS spends 0 credits instead of 3. The live collection must run on a machine with direct DNS and HTTPS egress to the open
web and to api.tavily.com (the main session's machine, not the agent container).

Dry run is the default: no network, no key read; it prints the plan and its worst-case cost. A paid run needs --run.
Never writes to the database; the main session inserts with scripts/corpus_insert_sql.py after CLAUDE.md section 5.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import ipaddress
import http.client
import json
import math
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from omni_prod.reference_catalog import CATEGORIES

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / 'corpus' / 'collected'
LEDGER_NAME = 'corpus-ledger.json'

TAVILY = 'https://api.tavily.com'
CAP_USD = 5.0                      # the owner, 2026-11-30: at most $5 per UTC calendar month; more budget only by asking him
# Tavily's highest list price per credit (pay-as-you-go, $0.008). A plan's credit costs less, so converting at this
# price can only stop earlier, never later. It is an assumption taken from Tavily's public price list, not a reading.
USD_PER_CREDIT = 0.008
MAX_CREDITS = math.floor(CAP_USD / USD_PER_CREDIT)          # 625 credits per month
SEARCH_CREDITS = 1                 # basic depth: 1 credit (advanced is 2 and is never sent)
MAP_CREDITS = 3                    # worst case of one /map with limit=30 and no instructions: 1 credit per 10 pages
MAP_LIMIT = 30

CITIES = ('חיפה', 'ירושלים', 'באר שבע')          # the three cities of the first collection (restaurants, 2026-11-17)
PER_CATEGORY = 5
MAX_MAPS_PER_CATEGORY = 10         # a bound on the candidate loop of one category
MIN_PAGES = 3
MAX_LOAD_SECONDS = 5.0
MAX_BRANCHES = 10

# Not a business's own site: directories, booking, delivery, media, social, maps, builders' showcases.
DENY_DOMAINS = (
    'rol.co.il', 'ontopo.com', '2eat.co.il', 'mako.co.il', 'timeout.co.il', 'tabitisrael.co.il', 'mishloha.co.il',
    'wolt.com', '10bis.co.il', 'tripadvisor.com', 'tripadvisor.co.il', 'facebook.com', 'instagram.com', 'tiktok.com',
    'youtube.com', 'linkedin.com', 'twitter.com', 'x.com', 'wikipedia.org', 'google.com', 'maps.app.goo.gl',
    'easy.co.il', 'b144.co.il', 'd.co.il', 'zap.co.il', 'yad2.co.il', 'madlan.co.il', 'booking.com', 'airbnb.com',
    'ynet.co.il', 'walla.co.il', 'themarker.com', 'calcalist.co.il', 'haaretz.co.il', 'globes.co.il', 'msn.com',
    'wix.com', 'wixsite.com', 'tapuz.co.il', 'groupon.co.il', 'pinterest.com', 'reddit.com', 'medium.com',
)

HEBREW = re.compile(r'[א-ת]')
TAGS = re.compile(r'<(script|style|noscript)\b.*?</\1>|<!--.*?-->|<[^>]+>', re.S | re.I)
PHONE = re.compile(
    r'(?<![\d-])(?:\+?972[-\s]?|0)(?:5\d|7\d|[23489])[-\s]?\d{3}[-\s]?\d{4}(?![\d])|(?<![\d])\*\d{4}(?![\d])')
ADDRESS = re.compile(r"(?:רח'|רחוב|שד'|שדרות|דרך|כיכר|סמטת|שדרת)\s+[א-ת\"'׳״\- ]{2,30}?\s+\d{1,3}")
WIX = re.compile(r'wixstatic\.com|static\.parastorage\.com|wixsite\.com|<meta[^>]+generator[^>]+wix|x-wix-', re.I)
BRANCH_COUNT = re.compile(r'(\d{1,3})\s*סניפים')
BRANCH_PATH = re.compile(r'(?:branch|snif|סניפ)', re.I)
ASSET_EXT = re.compile(r'\.(?:png|jpe?g|gif|svg|webp|ico|css|js|pdf|xml|json|txt|mp4|woff2?|zip)(?:\?|$)', re.I)


class BudgetExceeded(RuntimeError):
    """The next Tavily call would take the total past the cap. Nothing was sent."""


class NothingFetched(RuntimeError):
    """Every candidate page of a category failed to be fetched or resolved: no site was judged."""


class MeteringError(RuntimeError):
    """Tavily's own usage could not be read, or came back in a shape this code does not know. Fail closed."""


# ---- the spend guard -----------------------------------------------------------------------------------------------
class SpendGuard:
    def __init__(self, read_credits, ledger_path: Path | None = None, cap_usd: float = CAP_USD,
                 usd_per_credit: float = USD_PER_CREDIT, now=None):
        if not 0 < cap_usd <= CAP_USD:
            raise ValueError(f'the cap is above 0 and at most ${CAP_USD}: {cap_usd!r}')
        if usd_per_credit < USD_PER_CREDIT:
            raise ValueError(f'a credit is priced at its highest list price (${USD_PER_CREDIT}), not lower: {usd_per_credit!r}')
        self.cap_credits = math.floor(cap_usd / usd_per_credit)
        self.read_credits = read_credits
        self.ledger_path = ledger_path
        when = (now or (lambda: datetime.now(timezone.utc)))()
        if when.tzinfo is None or when.utcoffset() != timedelta(0):
            raise ValueError(f'the month is counted in UTC; got {when!r}')
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.month = when.strftime('%Y-%m')            # fixed when the run starts; charge() refuses once the month has changed
        self.meters: dict = {}
        self.months = self._load_ledger()
        self.notes: list = []
        self.prior = self.months.get(self.month, 0)
        self.baseline = self._metered()               # the ABSOLUTE meter reading: the key's global figure, whoever spent it
        self.start = max(self.prior, self.baseline)   # the ledger is shared; the meter is a second floor, never a ceiling
        self.meter_now = self.baseline
        recorded_meter = self.meters.get(self.month)
        if recorded_meter is not None and self.baseline < recorded_meter:
            self.notes.append(f'the meter reads {self.baseline}, below the {recorded_meter} the ledger recorded this month: '
                              'a billing-period reset; the ledger keeps the total and spent is not lowered')
        self.local = 0
        self.last_delta = 0               # the meter's delta at the last SUCCESSFUL read; save_ledger never reads the meter

    def _load_ledger(self) -> dict:
        """The ledger's credits per UTC month. No file is a first run (nothing earlier); a file that is there must be whole."""
        if self.ledger_path is None or not self.ledger_path.exists():
            return {}
        try:
            months = json.loads(self.ledger_path.read_text(encoding='utf-8'))['months']
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise MeteringError(f'{self.ledger_path} is unreadable or has no per-month spend ({exc}); '
                                'not guessing the earlier spend') from exc
        if not isinstance(months, dict):
            raise MeteringError(f'{self.ledger_path}: months must be an object, got {type(months).__name__}')
        out, self.meters = {}, {}
        for key, entry in months.items():
            credits = entry.get('credits') if isinstance(entry, dict) else None
            if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', str(key)) or isinstance(credits, bool) \
                    or not isinstance(credits, int) or credits < 0:
                raise MeteringError(f'{self.ledger_path}: bad month entry {key!r}: {entry!r}')
            last = entry.get('meter_last')
            if last is not None:
                if isinstance(last, bool) or not isinstance(last, int) or last < 0:
                    raise MeteringError(f'{self.ledger_path}: bad meter_last in {key!r}: {entry!r}')
                self.meters[key] = last
            out[key] = credits
        return out

    def _metered(self) -> int:
        try:
            value = self.read_credits()
        except Exception as exc:                       # any failure to meter stops the run
            raise MeteringError(f'Tavily usage could not be read: {exc}') from exc
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise MeteringError(f'Tavily usage has an unknown shape: {value!r}')
        self.meter_now = value
        return value

    def spent(self) -> int:
        """Credits so far: the larger of the ledger's month and the meter at the start, plus the larger of the meter's growth and our own count."""
        self.last_delta = max(self._metered() - self.baseline, self.last_delta)
        return self.recorded()

    def recorded(self) -> int:
        """The same figure without calling the meter: what the last successful charge and the local count already prove."""
        return self.start + max(self.last_delta, self.local)

    def charge(self, worst_case: int) -> None:
        """Call BEFORE a Tavily request. Raises BudgetExceeded (nothing sent) or MeteringError."""
        if self._now().strftime('%Y-%m') != self.month:
            raise MeteringError(f'the run began in {self.month} and the UTC month has changed: start a new run so the '
                                'ledger and the budget are the new month\'s')
        spent = self.spent()
        if (spent + worst_case) > self.cap_credits:
            raise BudgetExceeded(
                f'stopping before the call: {spent} credits spent in {self.month} (${spent * USD_PER_CREDIT:.2f}) + worst '
                f'case {worst_case} > the monthly cap {self.cap_credits} credits (${self.cap_credits * USD_PER_CREDIT:.2f}). '
                f'The month\'s budget is used up: ask the owner for more budget. It is not raised automatically; '
                f'otherwise run again in the next UTC month')
        self.local += worst_case          # reserved until the response says what it really cost (settle)
        self.save_ledger()                # on disk BEFORE the request: a kill during the call still counts its worst case

    def settle(self, reserved: int, actual: int | None) -> None:
        """After the response: replace the reservation with the credits the response reports, when it reports any."""
        if actual is not None:
            if isinstance(actual, bool) or not isinstance(actual, int) or actual < 0:
                raise MeteringError(f'the response reports usage.credits {actual!r}: unknown shape; the reservation of '
                                    f'{reserved} stays counted')
            self.local += actual - reserved
        self.save_ledger()

    def save_ledger(self) -> None:
        if self.ledger_path is None:
            return
        total = self.recorded()            # no meter call: a dead /usage must not lose the spend already paid for
        months = {k: {'credits': v, **({'meter_last': self.meters[k]} if k in self.meters else {})} for k, v in self.months.items()}
        months[self.month] = {'credits': total, 'usd_at_list_price': round(total * USD_PER_CREDIT, 4), 'meter_last': self.meter_now}
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ledger_path.with_name(self.ledger_path.name + '.tmp')
        tmp.write_text(json.dumps({
            'months': dict(sorted(months.items())), 'cap_usd_per_month': CAP_USD, 'updated_at': _now()},
            ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        os.replace(tmp, self.ledger_path)          # atomic: a crash leaves the old whole file or the new whole file


def shared_ledger_path(environ=None) -> Path:
    """${XDG_STATE_HOME:-~/.local/state}/148ai/corpus-ledger.json: one file for every clone and worktree of this user."""
    environ = os.environ if environ is None else environ
    xdg = environ.get('XDG_STATE_HOME')
    if xdg:
        if not os.path.isabs(xdg):
            raise MeteringError(f'XDG_STATE_HOME must be an absolute path, got {xdg!r}; not guessing where the ledger is')
        base = Path(xdg)
    else:
        home = environ.get('HOME')
        if not home or not os.path.isabs(home):
            raise MeteringError('neither XDG_STATE_HOME nor an absolute HOME is set: the shared ledger has no place; '
                                'not falling back to a per-clone ledger')
        base = Path(home) / '.local' / 'state'
    return base / '148ai' / LEDGER_NAME


def default_ledger_path(out_dir: Path, environ=None) -> Path:
    """The real collection directory uses the per-user ledger; a scratch directory (tests) keeps its own beside it."""
    return shared_ledger_path(environ) if Path(out_dir) == OUT_DIR else Path(out_dir) / LEDGER_NAME


PREFLIGHT_URL = 'https://example.com/'          # a known public page (IANA); never a business, never judged


def default_preflight(fetch) -> None:
    """Free, before the first paid call: the same public-host check, then one real page fetch. Raises when either fails."""
    check_public_url(PREFLIGHT_URL)
    fetch(PREFLIGHT_URL)


class LedgerBusy(RuntimeError):
    """Another run holds the ledger lock in this checkout."""


@contextlib.contextmanager
def ledger_lock(ledger_path: Path):
    """Exclusive, non-blocking flock on <ledger>.lock for the whole run. A second run in the same checkout refuses."""
    try:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(ledger_path.with_name(ledger_path.name + '.lock'), 'a')
    except OSError as exc:
        raise MeteringError(f'the ledger directory {ledger_path.parent} cannot be created or opened ({type(exc).__name__}); '
                            'not running without the shared ledger') from exc
    try:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LedgerBusy(f'another collector run holds {ledger_path.name}.lock in this checkout; '
                             'two runs would both spend the same budget') from exc
        yield
    finally:
        fh.close()                                  # closing releases the lock


def _now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# ---- Tavily (the only paid boundary) ------------------------------------------------------------------------------
class Tavily:
    def __init__(self, api_key: str, timeout: float = 60.0, opener=None):
        if not api_key:
            raise ValueError('TAVILY_API_KEY is not set')
        self._key = api_key
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen
        self.guard: SpendGuard | None = None

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode('utf-8') if body is not None else None
        req = urllib.request.Request(TAVILY + path, data=data, method=method, headers={
            'Authorization': f'Bearer {self._key}', 'Content-Type': 'application/json'})
        try:
            with self._open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f'Tavily {path} answered HTTP {exc.code}') from None     # never echo the key or body
        except (urllib.error.URLError, ValueError, OSError, http.client.HTTPException) as exc:
            raise RuntimeError(f'Tavily {path} failed: {type(exc).__name__}') from None

    def usage_credits(self) -> int:
        """Credits this API key has used in the billing period (GET /usage, not billed)."""
        data = self._request('GET', '/usage')
        try:
            return data['key']['usage']
        except (KeyError, TypeError) as exc:
            raise MeteringError(f'GET /usage has no key.usage: {sorted(data) if isinstance(data, dict) else type(data)}') from exc

    def _paid(self, path: str, body: dict, worst_case: int) -> dict:
        if self.guard is None:
            raise MeteringError('no spend guard attached: refusing to make a paid call')
        self.guard.charge(worst_case)
        data = self._request('POST', path, body)
        usage = data.get('usage') if isinstance(data, dict) else None
        self.guard.settle(worst_case, usage.get('credits') if isinstance(usage, dict) else None)
        if not isinstance(data, dict):
            raise MeteringError(f'Tavily {path} answered a {type(data).__name__}, not an object')
        return data

    def search(self, query: str) -> list[dict]:
        data = self._paid('/search', {'query': query, 'search_depth': 'basic', 'max_results': 10, 'country': 'israel',
                                     'include_usage': True, 'exclude_domains': list(DENY_DOMAINS)}, SEARCH_CREDITS)
        results = data.get('results') or []
        if not isinstance(results, list) or not all(isinstance(r, dict) for r in results):
            raise MeteringError('Tavily /search results are not a list of objects')
        return results

    def map_urls(self, url: str) -> list[str]:
        data = self._paid('/map', {'url': url, 'limit': MAP_LIMIT, 'max_depth': 2}, MAP_CREDITS)
        results = data.get('results') or []
        if not isinstance(results, list) or not all(isinstance(u, str) for u in results):
            raise MeteringError('Tavily /map results are not a list of strings')
        return results


# ---- acceptance (pure functions over a page) ------------------------------------------------------------------------
def host_of(url: str) -> str:
    """One spelling per site: lower case, no trailing dot, IDN as punycode, and a leading www. or m. dropped."""
    host = (urllib.parse.urlparse(url).hostname or '').lower().rstrip('.')
    try:
        host = host.encode('idna').decode('ascii')
    except UnicodeError:
        pass
    for prefix in ('www.', 'm.'):
        if host.startswith(prefix):
            return host[len(prefix):]
    return host


def is_denied(url: str) -> str | None:
    host = host_of(url)
    if not host or re.fullmatch(r'[\d.:]+', host) or host == 'localhost':
        return 'not a public host name'
    for d in DENY_DOMAINS:
        if host == d or host.endswith('.' + d):
            return f'directory, media, booking or social site ({d}), not the business\'s own site'
    return None


def home_of(url: str) -> str:
    p = urllib.parse.urlparse(url)
    return f'{p.scheme}://{p.netloc}'


def visible_text(html: str) -> str:
    return re.sub(r'\s+', ' ', TAGS.sub(' ', html))


def business_name(html: str) -> str:
    m = re.search(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)', html, re.I) \
        or re.search(r'<title[^>]*>([^<]{1,120})', html, re.I)
    return re.split(r'\s+[|\-–—]\s+', m.group(1).strip())[0].strip() if m else ''


def judge_page(url: str, html: str, headers: dict, seconds: float, site_urls: list[str]) -> tuple[dict | None, str]:
    """(accepted row without city, '') or (None, the first condition it fails). Order is the order of the conditions."""
    text = visible_text(html)
    if len(HEBREW.findall(text)) < 50:
        return None, 'condition 2: no Hebrew text on the home page'
    phone, addr = PHONE.search(text), ADDRESS.search(text)
    if not (phone or addr):
        return None, 'condition 2: no Israeli phone number or street address on the home page'
    if WIX.search(html) or any(k.lower().startswith('x-wix') for k in headers):
        return None, 'condition 5 (DECISIONS 4): built on Wix'
    host = host_of(url)
    pages = sorted({u.split('#')[0].rstrip('/') for u in site_urls
                    if host_of(u) == host and not ASSET_EXT.search(u) and '/feed' not in u and 'wp-json' not in u})
    if len(pages) < MIN_PAGES:
        return None, f'condition 3: {len(pages)} pages on the site, at least {MIN_PAGES} needed'
    if seconds >= MAX_LOAD_SECONDS:
        return None, f'condition 4: home page took {seconds:.1f} s, under {MAX_LOAD_SECONDS:.0f} s needed'
    branches = max([int(n) for n in BRANCH_COUNT.findall(text)] + [sum(1 for u in pages if BRANCH_PATH.search(u))])
    if branches > MAX_BRANCHES:
        return None, f'condition 6: a chain, {branches} branches (heuristic: stated count or branch pages), at most {MAX_BRANCHES}'
    return {'url': home_of(url), 'business': business_name(html), 'phone': phone.group(0) if phone else None,
            'address': addr.group(0) if addr else None, 'pages': len(pages),
            'evidence': f'Hebrew text; {"phone" if phone else "address"} on the home page; {len(pages)} pages by '
                        f'Tavily map; no Wix marker; loaded in {seconds:.1f} s; {branches} branch signals'}, ''


class UnsafeUrl(ValueError):
    """The URL is not a public http(s) page: refused before any connection."""


MAX_REDIRECTS = 3


def check_public_url(url: str, resolver=None) -> None:
    """Raise UnsafeUrl unless the scheme is http/https and EVERY address the host resolves to is a public one."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        raise UnsafeUrl(f'scheme {parsed.scheme!r} is not http or https')
    host = parsed.hostname
    if not host:
        raise UnsafeUrl('no host')
    try:
        infos = (resolver or socket.getaddrinfo)(host, parsed.port or (443 if parsed.scheme == 'https' else 80),
                                                 type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UnsafeUrl(f'host does not resolve ({type(exc).__name__})') from None
    addrs = [i[4][0].split('%')[0] for i in infos]
    if not addrs:
        raise UnsafeUrl('host resolves to no address')
    for raw in addrs:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            raise UnsafeUrl(f'unparseable address {raw!r}') from None
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved \
                or ip.is_unspecified or not ip.is_global:
            raise UnsafeUrl(f'host resolves to a non-public address ({ip})')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None                                 # the 3xx surfaces as HTTPError; fetch_home follows it by hand


FETCH_DEADLINE = MAX_LOAD_SECONDS + 3   # total wall-clock for one home page, redirects and body included
MAX_BODY = 2_000_000


def fetch_home(url: str, opener=None, resolver=None, clock=time.monotonic) -> tuple[str, dict, float, str]:
    """(html, headers, seconds, the final URL after redirects)."""
    open_ = opener or urllib.request.build_opener(_NoRedirect).open
    t0 = clock()
    for _hop in range(MAX_REDIRECTS + 1):
        if clock() - t0 > FETCH_DEADLINE:
            raise TimeoutError(f'redirects took more than {FETCH_DEADLINE:.0f} s')
        check_public_url(url, resolver)
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; 148AI-corpus/1)'})
        try:
            with open_(req, timeout=FETCH_DEADLINE) as resp:
                body = b''
                while len(body) < MAX_BODY:                  # a socket timeout is per operation: a trickle never trips it
                    if clock() - t0 > FETCH_DEADLINE:
                        raise TimeoutError(f'the page was still arriving after {FETCH_DEADLINE:.0f} s')
                    chunk = resp.read(min(65536, MAX_BODY - len(body)))
                    if not chunk:
                        break
                    body += chunk
                html = body.decode(resp.headers.get_content_charset() or 'utf-8', 'replace')
                return html, dict(resp.headers.items()), clock() - t0, url
        except urllib.error.HTTPError as exc:
            location = exc.headers.get('Location') if exc.code in (301, 302, 303, 307, 308) and exc.headers else None
            if not location:
                raise
            url = urllib.parse.urljoin(url, location)
    raise UnsafeUrl(f'more than {MAX_REDIRECTS} redirects')


# ---- one category ---------------------------------------------------------------------------------------------------
def collect_category(slug: str, tavily, fetch=fetch_home, cities=CITIES, seen: set | None = None) -> dict:
    """Never raises BudgetExceeded away: it is the caller's stop signal, so it propagates with the partial result in
    `.partial`. Round-robin over the cities so the five are not all from one."""
    seen = seen if seen is not None else set()
    label = CATEGORIES[slug]
    result = {'category': slug, 'collected_at': _now(), 'query_template': f'"{label}" "<city>"',
              'accepted': [], 'rejected': []}
    queues = []
    try:
        for city in cities:
            queues.append((city, [r['url'] for r in tavily.search(f'"{label}" "{city}"') if isinstance(r.get('url'), str) and r['url']]))
        maps = 0
        tried = fetched = 0
        while len(result['accepted']) < PER_CATEGORY and maps < MAX_MAPS_PER_CATEGORY and any(q for _, q in queues):
            for city, queue in queues:
                if not queue or len(result['accepted']) >= PER_CATEGORY or maps >= MAX_MAPS_PER_CATEGORY:
                    continue
                raw = queue.pop(0)
                home = home_of(raw)
                if host_of(home) in seen:                    # one site once: case, www., scheme and port do not make a new one
                    continue
                seen.add(host_of(home))
                why = is_denied(raw)
                if why:
                    result['rejected'].append({'url': raw, 'city': city, 'reason': 'condition 4: ' + why})
                    continue
                tried += 1
                try:
                    got = fetch(home)
                    html, headers, seconds = got[:3]
                    final = got[3] if len(got) > 3 else home        # where the redirects ended
                except Exception as exc:
                    result['rejected'].append({'url': home, 'city': city,
                                               'reason': f'not fetched, no judgement made ({type(exc).__name__}: {exc})'})
                    continue
                fetched += 1
                if host_of(final) != host_of(home):
                    why = is_denied(final)
                    if why:
                        result['rejected'].append({'url': home, 'city': city, 'reason': f'redirected to {home_of(final)}: ' + why})
                        continue
                    if host_of(final) in seen:
                        result['rejected'].append({'url': home, 'city': city, 'reason': f'redirected to {home_of(final)}, a site already taken'})
                        continue
                    seen.add(host_of(final))
                home = home_of(final)
                maps += 1
                row, reason = judge_page(home, html, headers, seconds, tavily.map_urls(home) + [home])
                if row:
                    row['city'] = city
                    result['accepted'].append(row)
                else:
                    result['rejected'].append({'url': home, 'city': city, 'reason': reason})
        if tried and fetched * 2 < tried and len(result['accepted']) < PER_CATEGORY:
            raise NothingFetched(f'{tried - fetched} of {tried} candidate pages of {slug} could not be fetched or resolved '
                                 '(DNS or network down here, or hosts refused as non-public): most were not judged, so the '
                                 'category is not written as complete')
    except (BudgetExceeded, MeteringError, RuntimeError) as exc:
        exc.partial = result
        raise
    return result


def collected_hosts(out_dir: Path) -> set:
    """Hosts of the sites already accepted in the COMPLETE category files of earlier runs (not the partial ones)."""
    hosts: set = set()
    if not out_dir.is_dir():
        return hosts
    for path in sorted(out_dir.glob('*.json')):
        if path.name.startswith('_') or path.name == LEDGER_NAME or '.partial-' in path.name:
            continue
        try:
            rows = json.loads(path.read_text(encoding='utf-8'))['accepted']
            hosts.update(host_of(r['url']) for r in rows)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f'{path} is not a collected-category file ({type(exc).__name__}); not guessing which sites are taken') from exc
    return hosts


def write_category(result: dict, out_dir: Path) -> Path:
    path = out_dir / f"{result['category']}.json"
    if path.exists():
        raise FileExistsError(f'{path} exists: a collected category is never overwritten')
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return path


# ---- the run --------------------------------------------------------------------------------------------------------
def plan(slugs=None, out_dir: Path = OUT_DIR) -> dict:
    todo = [s for s in (slugs or CATEGORIES) if not (out_dir / f'{s}.json').exists()]
    worst = len(todo) * (len(CITIES) * SEARCH_CREDITS + MAX_MAPS_PER_CATEGORY * MAP_CREDITS)
    return {'categories_to_collect': todo, 'already_collected': [s for s in CATEGORIES if s not in todo],
            'worst_case_credits': worst, 'worst_case_usd': round(worst * USD_PER_CREDIT, 2),
            'cap_usd_per_month': CAP_USD, 'cap_credits_per_month': MAX_CREDITS,
            'months_needed_worst_case': math.ceil(worst / MAX_CREDITS)}


def run(argv=None, environ=None, tavily=None, fetch=fetch_home, out_dir: Path = OUT_DIR, stdout=sys.stdout,
        ledger_path: Path | None = None, preflight=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', action='store_true', help='make paid Tavily calls (default: dry run, no network)')
    ap.add_argument('--category', action='append', help='collect only this slug (repeatable); default all 32')
    ap.add_argument('--cap-usd', type=float, default=CAP_USD, help=f'per UTC month, at most {CAP_USD}')
    args = ap.parse_args(argv)
    args.category = list(dict.fromkeys(args.category or [])) or None          # a repeated --category is planned once
    for s in args.category or []:
        if s not in CATEGORIES:
            print(f'unknown category {s!r}; the closed list is reference_catalog.CATEGORIES', file=stdout)
            return 2
    p = plan(args.category, out_dir)
    print(json.dumps(p, ensure_ascii=False, indent=1), file=stdout)
    if not args.run:
        print('DRY RUN: no network, no key read, nothing spent. Add --run to collect.', file=stdout)
        return 0
    environ = os.environ if environ is None else environ
    try:
        ledger_path = ledger_path or default_ledger_path(out_dir, environ)
        with ledger_lock(ledger_path):
            return _paid_run(p, args, environ, tavily, fetch, out_dir, stdout, ledger_path, preflight)
    except LedgerBusy as exc:
        print(f'REFUSED: {exc}', file=stdout)
        return 4
    except MeteringError as exc:
        print(f'REFUSED: {exc}', file=stdout)
        return 2


def _paid_run(p, args, environ, tavily, fetch, out_dir: Path, stdout, ledger_path: Path, preflight=None) -> int:
    try:
        (preflight or default_preflight)(fetch)
    except Exception as exc:
        print(f'REFUSED: no DNS/egress here ({type(exc).__name__}: {exc}); run on a machine with direct DNS and HTTPS egress. '
              'Nothing was spent.', file=stdout)
        return 2
    try:
        tavily = tavily or Tavily(environ.get('TAVILY_API_KEY', ''))
        guard = SpendGuard(tavily.usage_credits, ledger_path, args.cap_usd)
        seen = collected_hosts(out_dir)
    except (ValueError, MeteringError) as exc:
        print(f'REFUSED: {exc}', file=stdout)
        return 2
    for note in guard.notes:
        print(f'NOTE: {note}', file=stdout)
    tavily.guard = guard
    code = 0
    for slug in p['categories_to_collect']:
        try:
            result = collect_category(slug, tavily, fetch, seen=seen)
        except (BudgetExceeded, MeteringError, RuntimeError) as exc:
            budget = isinstance(exc, BudgetExceeded)
            print(f'STOP (budget): {exc}' if budget else f'STOP (error) in {slug}: {exc}', file=stdout)
            code = 3 if budget else 1
            partial = getattr(exc, 'partial', None)
            if partial and (partial['accepted'] or partial['rejected']):
                # what was already paid for is kept, under a name the insert script and plan() never treat as complete
                stamp = _now().replace(':', '').replace('-', '')
                keep = out_dir / f"{slug}.partial-{stamp}.json"
                out_dir.mkdir(parents=True, exist_ok=True)
                keep.write_text(json.dumps(partial, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                print(f"{slug}: partial result kept in {keep.name} ({len(partial['accepted'])} accepted; "
                      'not complete, not insertable as the category)', file=stdout)
            break
        short = len(result['accepted']) < PER_CATEGORY
        write_category(result, out_dir)
        print(f"{slug}: accepted {len(result['accepted'])}/{PER_CATEGORY}"
              + (' SHORT (fewer than 5; not padded)' if short else ''), file=stdout)
    print(f'spent {guard.recorded()} credits = ${guard.recorded() * USD_PER_CREDIT:.2f} at list price, cap ${CAP_USD:.2f} per UTC month ({guard.month})',
          file=stdout)
    return code


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
