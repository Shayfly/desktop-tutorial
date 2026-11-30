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
  1. reads Tavily's own metered usage (GET /usage, free) and takes the credits spent since this run began;
  2. adds the ledger of earlier runs IN THE SAME UTC CALENDAR MONTH (corpus/collected/_spend_ledger.json, one entry per
     month) and this run's own local count, and keeps the LARGER of the metered and the local figure; a new month starts
     from the ledger's entry for that month, which is empty, so the budget resets by itself;
  3. adds the worst case of the call about to be made;
  4. raises BudgetExceeded when that sum, at the highest list price per credit, passes the cap. The call is not made.
A usage reading that fails or has an unknown shape raises too: no metering, no spend. A ledger that exists but cannot be
read, is in the old all-time format (no month to attribute), or has an unknown shape also raises. The cap cannot be
raised above $5 from the command line.

Dry run is the default: no network, no key read; it prints the plan and its worst-case cost. A paid run needs --run.
Never writes to the database; the main session inserts with scripts/corpus_insert_sql.py after CLAUDE.md section 5.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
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
LEDGER_NAME = '_spend_ledger.json'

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
        self.month = when.strftime('%Y-%m')            # fixed when the run starts: a run over midnight keeps its month
        self.months = self._load_ledger()
        self.prior = self.months.get(self.month, 0)
        self.baseline = self._metered()
        self.local = 0

    def _load_ledger(self) -> dict:
        """The ledger's credits per UTC month. No file is a first run (nothing earlier); a file that is there must be whole."""
        if self.ledger_path is None or not self.ledger_path.exists():
            return {}
        try:
            months = json.loads(self.ledger_path.read_text(encoding='utf-8'))['months']
        except (ValueError, KeyError, TypeError) as exc:
            raise MeteringError(f'{self.ledger_path} is unreadable or has no per-month spend ({exc}); '
                                'not guessing the earlier spend') from exc
        if not isinstance(months, dict):
            raise MeteringError(f'{self.ledger_path}: months must be an object, got {type(months).__name__}')
        out = {}
        for key, entry in months.items():
            credits = entry.get('credits') if isinstance(entry, dict) else None
            if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', str(key)) or isinstance(credits, bool) \
                    or not isinstance(credits, int) or credits < 0:
                raise MeteringError(f'{self.ledger_path}: bad month entry {key!r}: {entry!r}')
            out[key] = credits
        return out

    def _metered(self) -> int:
        try:
            value = self.read_credits()
        except Exception as exc:                       # any failure to meter stops the run
            raise MeteringError(f'Tavily usage could not be read: {exc}') from exc
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise MeteringError(f'Tavily usage has an unknown shape: {value!r}')
        return value

    def spent(self) -> int:
        """Credits of this UTC month so far: earlier runs of the month plus the larger of Tavily's meter and our own count."""
        return self.prior + max(self._metered() - self.baseline, self.local)

    def charge(self, worst_case: int) -> None:
        """Call BEFORE a Tavily request. Raises BudgetExceeded (nothing sent) or MeteringError."""
        spent = self.spent()
        if (spent + worst_case) > self.cap_credits:
            raise BudgetExceeded(
                f'stopping before the call: {spent} credits spent in {self.month} (${spent * USD_PER_CREDIT:.2f}) + worst '
                f'case {worst_case} > the monthly cap {self.cap_credits} credits (${self.cap_credits * USD_PER_CREDIT:.2f}). '
                f'The month\'s budget is used up: ask the owner for more budget. It is not raised automatically; '
                f'otherwise run again in the next UTC month')
        self.local += worst_case          # reserved until the response says what it really cost (settle)

    def settle(self, reserved: int, actual: int | None) -> None:
        """After the response: replace the reservation with the credits the response reports, when it reports any."""
        if actual is not None:
            self.local += max(int(actual), 0) - reserved

    def save_ledger(self) -> None:
        if self.ledger_path is None:
            return
        total = self.spent()
        months = {k: {'credits': v} for k, v in self.months.items()}
        months[self.month] = {'credits': total, 'usd_at_list_price': round(total * USD_PER_CREDIT, 4)}
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps({
            'months': dict(sorted(months.items())), 'cap_usd_per_month': CAP_USD, 'updated_at': _now()},
            ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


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
        except (urllib.error.URLError, ValueError, OSError) as exc:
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
        return data

    def search(self, query: str) -> list[dict]:
        data = self._paid('/search', {'query': query, 'search_depth': 'basic', 'max_results': 10, 'country': 'israel',
                                     'include_usage': True, 'exclude_domains': list(DENY_DOMAINS)}, SEARCH_CREDITS)
        return list(data.get('results') or [])

    def map_urls(self, url: str) -> list[str]:
        data = self._paid('/map', {'url': url, 'limit': MAP_LIMIT, 'max_depth': 2}, MAP_CREDITS)
        return list(data.get('results') or [])


# ---- acceptance (pure functions over a page) ------------------------------------------------------------------------
def host_of(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or '').lower().removeprefix('www.')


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


def fetch_home(url: str, opener=None) -> tuple[str, dict, float]:
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; 148AI-corpus/1)'})
    t0 = time.monotonic()
    with (opener or urllib.request.urlopen)(req, timeout=MAX_LOAD_SECONDS + 3) as resp:
        html = resp.read(2_000_000).decode(resp.headers.get_content_charset() or 'utf-8', 'replace')
        return html, dict(resp.headers.items()), time.monotonic() - t0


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
            queues.append((city, [r['url'] for r in tavily.search(f'"{label}" "{city}"') if r.get('url')]))
        maps = 0
        while len(result['accepted']) < PER_CATEGORY and maps < MAX_MAPS_PER_CATEGORY and any(q for _, q in queues):
            for city, queue in queues:
                if not queue or len(result['accepted']) >= PER_CATEGORY or maps >= MAX_MAPS_PER_CATEGORY:
                    continue
                raw = queue.pop(0)
                home = home_of(raw)
                if home in seen:
                    continue
                seen.add(home)
                why = is_denied(raw)
                if why:
                    result['rejected'].append({'url': raw, 'city': city, 'reason': 'condition 4: ' + why})
                    continue
                try:
                    html, headers, seconds = fetch(home)
                except Exception as exc:
                    result['rejected'].append({'url': home, 'city': city,
                                               'reason': f'condition 4: home page not fetched ({type(exc).__name__})'})
                    continue
                maps += 1
                row, reason = judge_page(home, html, headers, seconds, tavily.map_urls(home) + [home])
                if row:
                    row['city'] = city
                    result['accepted'].append(row)
                else:
                    result['rejected'].append({'url': home, 'city': city, 'reason': reason})
    except BudgetExceeded as exc:
        exc.partial = result
        raise
    return result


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


def run(argv=None, environ=None, tavily=None, fetch=fetch_home, out_dir: Path = OUT_DIR, stdout=sys.stdout) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', action='store_true', help='make paid Tavily calls (default: dry run, no network)')
    ap.add_argument('--category', action='append', help='collect only this slug (repeatable); default all 32')
    ap.add_argument('--cap-usd', type=float, default=CAP_USD, help=f'per UTC month, at most {CAP_USD}')
    args = ap.parse_args(argv)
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
        tavily = tavily or Tavily(environ.get('TAVILY_API_KEY', ''))
        guard = SpendGuard(tavily.usage_credits, out_dir / LEDGER_NAME, args.cap_usd)
    except (ValueError, MeteringError) as exc:
        print(f'REFUSED: {exc}', file=stdout)
        return 2
    tavily.guard = guard
    seen: set = set()
    code = 0
    for slug in p['categories_to_collect']:
        try:
            result = collect_category(slug, tavily, fetch, seen=seen)
        except BudgetExceeded as exc:
            print(f'STOP (budget): {exc}', file=stdout)
            code = 3
            break
        except (RuntimeError, MeteringError) as exc:
            print(f'STOP (error) in {slug}: {exc}', file=stdout)
            code = 1
            break
        finally:
            guard.save_ledger()
        short = len(result['accepted']) < PER_CATEGORY
        write_category(result, out_dir)
        print(f"{slug}: accepted {len(result['accepted'])}/{PER_CATEGORY}"
              + (' SHORT (fewer than 5; not padded)' if short else ''), file=stdout)
    guard.save_ledger()
    print(f'spent {guard.spent()} credits = ${guard.spent() * USD_PER_CREDIT:.2f} at list price, cap ${CAP_USD:.2f} per UTC month ({guard.month})',
          file=stdout)
    return code


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
