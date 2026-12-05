"""1.1 search (docs/spec/gemini-a2.md section 3): 30-60 candidates covering the three fallback tiers.

Tier 1: the vertical, Hebrew/Israel. Tier 2: the vertical, any language. Tier 3: the vertical's category (one of the 10
global categories), any language. Offline, the candidates come from a list (`source: "library"`). Live, they come from
Gemini with Google Search grounding (`source: "gemini_grounding"`, `live()`), behind the flag OMNI_A2_LIVE (default off;
an unknown value raises) and the owner's small capped spend (inbox/011 order 4, 2026-12-04):

  * every call is quoted from the source-backed price table (omni_prod/intelligence/prices.py) before anything else:
    an unknown price of the model or of the grounding fee means no call and no reservation;
  * every call is reserved BEFORE it is sent, in the intake reservation ledger (migration 037, omni_prod/intake/budget.py),
    the one place where paid model calls are counted: the scope `campaign:a2-live-YYYY-MM` caps a UTC calendar month at
    $5 for all of A2 live search, and its nested scope caps one run at $0.50 (spec section 3.1). Both totals are read
    from the database under the scope locks, never from the branch or a local file (CLAUDE.md section 4);
  * a run that answered all three tiers is reused for 30 days by every later request for the same vertical, category and
    city: a second customer in the same vertical costs $0 (spec section 0: the library pays once per vertical);
  * one run per vertical, category and city per UTC day (spec section 3.1): a tier that already ran today is reused or,
    if it failed, refused as `rate_limited` -- a failed call is never retried the same day.

The customer's free description is never stored: only its sha256 (the library must not hold a customer's words).
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal
from urllib.parse import urlsplit

from .contract import candidate_id, checked, now_z, run_id

MIN_CANDIDATES, MAX_CANDIDATES = 30, 60
TIERS = (1, 2, 3)
_TIER_LANGUAGE = {1: 'he', 2: 'en', 3: 'en'}


SOURCES = ('library', 'gemini_grounding', 'manual')


class LiveSearchNotEnabled(RuntimeError):
    pass


def from_library(*, vertical: str, category: str, audience: str, style: str, entries: list[tuple[str, int]],
                 description: str | None = None, at: str | None = None, source: str = 'library') -> dict:
    """entries: (https url, tier) in rank order. Duplicates count once; above 60 the rest is cut and counted.
    Every tier is queried and recorded, also when it returned nothing (a tier with 0 is said, not dropped)."""
    if source not in SOURCES:
        raise ValueError(f'source must be one of {SOURCES}, not {source!r}')
    at = at or now_z()
    seen, ranked = set(), []
    for url, tier in entries:
        if tier not in TIERS:
            raise ValueError(f'tier must be one of {TIERS}, not {tier!r}')
        if url not in seen:
            seen.add(url)
            ranked.append((url, tier))
    kept, truncated = ranked[:MAX_CANDIDATES], max(0, len(ranked) - MAX_CANDIDATES)
    per_tier = {t: sum(1 for _, x in kept if x == t) for t in TIERS}
    status = 'ok' if len(kept) >= MIN_CANDIDATES and all(per_tier.values()) else 'insufficient'
    inputs = {'audience': audience, 'style': style}
    if description:
        inputs['description_sha256'] = hashlib.sha256(description.encode('utf-8')).hexdigest()
    doc = {'kind': 'search_run', 'run_id': run_id('search', vertical, category, audience, style, at),
           'vertical': vertical, 'category': category, 'inputs': inputs,
           'queries': [{'tier': t, 'language': _TIER_LANGUAGE[t],
                        'returned': sum(1 for _, x in ranked if x == t)} for t in TIERS],
           'candidates': [{'candidate_id': candidate_id(u), 'url': u, 'tier': t, 'source': source} for u, t in kept],
           'coverage': {'tier1': per_tier[1], 'tier2': per_tier[2], 'tier3': per_tier[3], 'status': status},
           'at': at}
    if truncated:
        doc['truncated'] = truncated
    return checked(doc)


# ------------------------------------------------------------------------------------------ live: Gemini grounding

LIVE_ENV = 'OMNI_A2_LIVE'
LIVE_MODES = ('off', 'on')
MODEL_ENV = 'OMNI_A2_LIVE_MODEL'
DEFAULT_MODEL = 'gemini-3.5-flash-lite'
GROUNDING_PRICE = 'google-search-grounding'           # the per-query fee's row in the price table
RUN_CAP_USD = Decimal('0.50')                         # spec section 3.1: one collect run stops at $0.50
MONTH_CAP_USD = Decimal('5')                          # all of A2 live search, per UTC calendar month (inbox/011 order 4)
CACHE_DAYS = 30
TASK = 'a2_grounding'                                 # not a task of the intake worker: a stray delivery is released
LEDGER_ACCOUNT = 'a2-live'
MAX_OUTPUT_TOKENS = 2048                              # thinking included: documented as a hard cutoff by Google
# The two bounds below are ASSUMPTIONS of the estimate; the Gemini API documents no parameter that enforces them, so
# nothing stops a call from exceeding them. The caps are therefore hard only against HEADROOM x the estimate.
TOOL_INPUT_TOKENS_BOUND = 20_000                      # the search results the provider adds to the prompt (estimate)
MAX_SEARCH_QUERIES_PER_CALL = 5                       # searches per call (estimate)
HEADROOM = 2                                          # a call is admitted only if counted + HEADROOM x estimate <= cap
URLS_PER_TIER = 20                                    # 3 x 20 = 60, the schema's ceiling
TIMEOUT_SECONDS = 90                                  # urllib applies it per socket operation, not per request
TOTAL_DEADLINE_SECONDS = 150                          # the body read of one request stops here (< LEASE_SECONDS)
LEASE_SECONDS = 180                                   # > TIMEOUT_SECONDS: an expired lease is UNKNOWN, never released
MAX_BODY_BYTES = 2_000_000
GENERATE_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
_REDIRECT_HOST = 'vertexaisearch.cloud.google.com'    # grounding sources point here; never a candidate
_URL = re.compile(r'https://[^\s"\'<>()\[\]{},|`\\]+')
_CITY = re.compile(r'^[^\W\d_](?:[^\W\d_]|[ \'\-])*$')
_AUDIENCES, _STYLES = ('public', 'business', 'internal'), ('conservative', 'warm', 'bold')


class LiveSearchRefused(RuntimeError):
    """No call was made, or the run stops before the next one. `code` says why: price_unknown, no_key, spend_disabled,
    budget_run, budget_month, rate_limited."""

    def __init__(self, code: str, detail: str):
        super().__init__(f'{code}: {detail}')
        self.code = code


class LiveSearchFailed(RuntimeError):
    """The provider was (or may have been) contacted and the call did not answer. Its quote stays held (UNKNOWN)."""


def live_mode(env=None) -> str:
    env = os.environ if env is None else env
    raw = str(env.get(LIVE_ENV, '') or '').strip().lower()
    if raw in ('', 'off'):
        return 'off'
    if raw == 'on':
        return 'on'
    raise ValueError(f'{LIVE_ENV}={raw!r} is not one of {LIVE_MODES}')


def _words(slug: str) -> str:
    return slug.replace('_', ' ')


def prompt_for(tier: int, *, vertical: str, category: str, city: str | None) -> str:
    """The question of one tier. Built only from the closed fields (vertical, category, city): never the customer's
    free description."""
    answer = ('Answer with the home page URLs only, one per line, each starting with https://, at most '
              f'{URLS_PER_TIER}. Only sites you found in the search results. No other text.')
    if tier == 1:
        where = f' in {city}, Israel' if city else ' in Israel'
        return (f'Find live websites of businesses whose field is "{_words(vertical)}"{where}, preferably written in '
                f'Hebrew, with a well-designed home page. {answer}')
    if tier == 2:
        return (f'Find live websites, in any language and any country, of businesses whose field is '
                f'"{_words(vertical)}", chosen for an excellent, modern home page design. {answer}')
    if tier == 3:
        return (f'Find live websites, in any language and any country, of businesses in the category '
                f'"{_words(category)}", chosen for an excellent, modern home page design. {answer}')
    raise ValueError(f'tier must be one of {TIERS}, not {tier!r}')


def request_body(prompt: str) -> dict:
    return {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}], 'tools': [{'google_search': {}}],
            'generationConfig': {'maxOutputTokens': MAX_OUTPUT_TOKENS, 'candidateCount': 1}}


def quote_call(prompt: str, *, model: str, cache_key: str, tier: int, when):
    """The worst case of one grounded call, from the price table. Unknown -> LiveSearchRefused('price_unknown')."""
    from ..intake import budget as B
    from ..intelligence.prices import price_at
    row, fee = price_at(model, when), price_at(GROUNDING_PRICE, when)
    if row is None or row.input_per_million is None or row.output_per_million is None or \
            row.input_per_million <= 0 or row.output_per_million <= 0:
        raise LiveSearchRefused('price_unknown', f'no source-backed token price for {model}: no call')
    if fee is None or fee.per_request is None or fee.per_request <= 0:
        raise LiveSearchRefused('price_unknown', 'no source-backed price for the grounding fee: no call')
    input_bound = len(prompt.encode('utf-8')) + 64 + TOOL_INPUT_TOKENS_BOUND
    worst = (Decimal(input_bound) * row.input_per_million + Decimal(MAX_OUTPUT_TOKENS) * row.output_per_million) \
        / Decimal(1_000_000) + MAX_SEARCH_QUERIES_PER_CALL * fee.per_request
    amount = worst.quantize(B.Q, rounding=ROUND_CEILING)
    return B.Quote(amount, {
        'task': TASK, 'max_calls': 1, 'transient_retries': 0, 'fallback_calls': 0, 'provider': 'gemini',
        'model': model, 'tier': tier, 'cache_key': cache_key, 'max_tokens': MAX_OUTPUT_TOKENS,
        'input_tokens_bound': input_bound, 'search_queries_bound': MAX_SEARCH_QUERIES_PER_CALL,
        'input_per_million': str(row.input_per_million), 'output_per_million': str(row.output_per_million),
        'per_search_query': str(fee.per_request), 'price_sources': [row.source_url, fee.source_url],
        'allowed_models': [model]})


def _count_ok(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def actual_cost(usage: dict, search_queries: int, quote: dict) -> Decimal | None:
    """Reported tokens x the quoted prices + queries x the fee. None when the provider reported no usage: never $0.
    ValueError on a present but malformed count."""
    counts = [usage.get(k) for k in ('promptTokenCount', 'candidatesTokenCount', 'toolUsePromptTokenCount',
                                     'thoughtsTokenCount')]
    # a count that is present must be a non-negative int (not a bool, float, string or negative number): anything else
    # is a malformed report. It raises, the caller records a failed call (UNKNOWN, quote held, LiveSearchFailed); it
    # never lowers the recorded cost and never reaches the ledger's settle as a negative amount
    if any(v is not None and not _count_ok(v) for v in counts):
        raise ValueError('malformed usage: a token count is not a non-negative integer')
    prompt, out, tool, thoughts = counts
    if prompt is None or out is None or search_queries is None:
        return None
    tokens_in, tokens_out = prompt + (tool or 0), out + (thoughts or 0)
    return (Decimal(tokens_in) * Decimal(quote['input_per_million'])
            + Decimal(tokens_out) * Decimal(quote['output_per_million'])) / Decimal(1_000_000) \
        + Decimal(search_queries) * Decimal(quote['per_search_query'])


# Public wildcard-DNS services: any name under them resolves to the address written in the name (127.0.0.1.nip.io).
# A suffix list can never be complete, so it only closes the well-known ones.
_WILDCARD_DNS = ('nip.io', 'sslip.io', 'xip.io', 'localtest.me', 'lvh.me', 'traefik.me', 'localhost.direct', 'vcap.me',
                 'lacolhost.com', 'local.gd', 'localho.st', 'fuf.me', 'rbndr.us')
# Reserved or special-use names (RFC 6761, 6762, 7686, 8375): never a public site.
_SPECIAL_USE = ('internal', 'local', 'lan', 'home.arpa', 'localhost', 'test', 'invalid', 'example', 'onion',
                'corp', 'home', 'intranet', 'private', 'alt', 'localdomain')       # the last six: de facto internal names
_V6_EMBEDDING = tuple(ipaddress.ip_network(n) for n in ('::/96', '::ffff:0:0/96', '::ffff:0:0:0/96'))
_NAT64 = ipaddress.ip_network('64:ff9b::/96')
_NUMERIC_LABEL = re.compile(r'0x[0-9a-f]*|[0-9]+')


def _inet_aton_value(host: str) -> ipaddress.IPv4Address | None:
    """The address inet_aton would read from `host` (1 to 4 numeric parts; decimal, 0octal, 0xhex; the last part fills
    the rest of the 32 bits), or None when it is not made only of numeric parts. A numeric-looking host that is not a
    valid number (08, 0xzz, too large) is not parsed here and is refused by the caller."""
    parts = host.split('.')
    if not 1 <= len(parts) <= 4 or not all(_NUMERIC_LABEL.fullmatch(p) for p in parts):
        return None
    values = []
    for p in parts:
        try:
            values.append(int(p, 16) if p.startswith('0x') else int(p, 8) if len(p) > 1 and p[0] == '0' else int(p))
        except ValueError:
            return None                                 # '0x' alone, '08'
    if any(v > 255 for v in values[:-1]) or values[-1] >= 256 ** (5 - len(values)):
        return None
    number = 0
    for v in values[:-1]:
        number = (number << 8) | v
    number = (number << (8 * (5 - len(values)))) | values[-1]
    return ipaddress.IPv4Address(number)


def _public_host(host: str) -> bool:
    """False for 'localhost', for a known wildcard-DNS name, and for an IP that is private, loopback, link-local,
    reserved, multicast or unspecified, in ANY spelling inet_aton accepts (127.1, 0177.0.0.1, 2130706433, 0x7f000001)
    or IPv6 (also IPv4-mapped). A candidate is a public site; an internal address is never one.

    This is a check on the NAME only. A name can still resolve to an internal address (DNS rebinding, a private zone):
    any future code that FETCHES a candidate must check the address it resolved and connect to that address."""
    host = (host or '').strip().lower().rstrip('.')
    if not host or host == 'localhost' or host.endswith('.localhost'):
        return False
    if any(host == d or host.endswith('.' + d) for d in _WILDCARD_DNS + _SPECIAL_USE):
        return False
    bare = host.strip('[]')
    if ':' in bare:
        try:
            ip = ipaddress.ip_address(bare.split('%', 1)[0])
        except ValueError:
            return False                                # not parseable as IPv6: refused, not guessed
        if isinstance(ip, ipaddress.IPv6Address):
            if any(ip in net for net in _V6_EMBEDDING):  # IPv4-compatible, IPv4-mapped, SIIT: an IPv4 address in disguise
                return False
            if ip in _NAT64:                            # 64:ff9b::/96: the embedded IPv4 address decides
                ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    elif _NUMERIC_LABEL.fullmatch(bare.rsplit('.', 1)[-1]):   # the last label of a real name is never a number
        ip = _inet_aton_value(bare)
        if ip is None:
            return False
    else:
        return True
    return ip.is_global and not ip.is_multicast


def _domain(value: str) -> str | None:
    value = (value or '').strip().lower().rstrip('.')
    if value.startswith('www.'):
        value = value[4:]
    return value if re.fullmatch(r'[a-z0-9-]+(\.[a-z0-9-]+)+', value) else None


def _search_ran(meta: dict, usage: dict) -> bool:
    """True when the answer shows that a Google search ran although it names no query: sources, supports, a search
    entry point, a groundingChunks value that is not a list, or tool-use tokens (the search results fed to the model).
    Only an answer with none of these is a call that searched nothing and owes no search fee."""
    chunks = meta.get('groundingChunks')
    return bool(meta.get('searchEntryPoint') or meta.get('groundingSupports') or chunks
                or (chunks is not None and not isinstance(chunks, list)) or usage.get('toolUsePromptTokenCount'))


def parse_grounded(payload: dict) -> dict:
    """URLs the model named AND whose site is one of the grounding sources; everything else is dropped and counted.
    A grounding source's own link (a vertexaisearch redirect) is never a candidate."""
    cand = (payload.get('candidates') or [{}])[0] or {}
    text = ' '.join(p.get('text', '') for p in (cand.get('content') or {}).get('parts', []) if isinstance(p, dict))
    meta = cand.get('groundingMetadata') or {}
    sources = set()
    for chunk in meta.get('groundingChunks') or []:
        web = chunk.get('web') or {} if isinstance(chunk, dict) else {}
        for d in (_domain(web.get('title', '')), _domain(urlsplit(web.get('uri', '')).hostname or '')):
            if d and not d.endswith(_REDIRECT_HOST) and _public_host(d):
                sources.add(d)
    urls, seen, dropped = [], set(), 0
    for raw in _URL.findall(text):
        u = raw.rstrip('.;:!?\'"').split('#', 1)[0]
        try:
            raw_host = urlsplit(u).hostname or ''
        except ValueError:
            raw_host = ''
        host = _domain(raw_host)
        try:
            netloc = urlsplit(u).netloc
        except ValueError:
            netloc = '\\'
        if any(c in netloc for c in '\\@%'):             # userinfo or a backslash: a browser reads another host than urlsplit
            dropped += 1
            continue
        if not _public_host(raw_host) or len(u) > 2000:    # localhost, private, link-local, metadata addresses
            dropped += 1
            continue
        if not host or host.endswith(_REDIRECT_HOST):
            dropped += 1
            continue
        if not any(host == d or host.endswith('.' + d) for d in sources):
            dropped += 1                                # not in the search results: the model's memory, not a source
            continue
        if u not in seen:
            seen.add(u)
            urls.append(u)
    queries = meta.get('webSearchQueries')
    if queries is not None and not isinstance(queries, list):
        raise ValueError('malformed webSearchQueries: the search fee cannot be counted')
    if not queries and _search_ran(meta, payload.get('usageMetadata') or {}):
        count = None                # evidence of a search without the queries that ran it: the fee is unknown, never $0
    else:
        count = len(queries or [])
    return {'urls': urls[:URLS_PER_TIER], 'cut': max(0, len(urls) - URLS_PER_TIER), 'dropped_ungrounded': dropped,
            'search_queries': count,
            'usage': payload.get('usageMetadata') or {}}


class _Watchdog:
    """One bound over every phase of a request (DNS-ordered connects, TLS, status line, headers, body, chunk sizes,
    trailers). urllib's timeout restarts on every byte, and http.client reads chunk-size lines and trailers in readline
    loops of its own, so a server that sends a byte before each timeout is never cut by a per-read timeout. From the
    first socket on, a timer shuts down the socket currently in use at the deadline: every blocked or looping read then
    ends, and the caller reports TimeoutError. On Linux the shutdown also interrupts a connect stuck on a dropped SYN
    (measured: connect returns ECONNRESET after 0.5 s), so it is the bound. The per-step timeouts, recomputed from the
    time left before each address and each step (_connect_within, _watched), are a second layer for platforms where a
    shutdown does not interrupt a connect. The one phase not bounded: DNS resolution itself (getaddrinfo takes no timeout), and the
    proxy CONNECT handshake, which is bounded by the shutdown only."""

    def __init__(self, deadline: float):
        self.deadline = deadline
        self.fired = threading.Event()
        self.timer = None
        self.sock = None
        self.lock = threading.Lock()

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def watch(self, sock) -> None:
        """The socket the timer will shut down: the latest one handed over. The timer starts with the first."""
        with self.lock:
            self.sock = sock
            if self.timer is None:
                def fire():
                    self.fired.set()
                    with self.lock:
                        current = self.sock
                    try:
                        current.shutdown(socket.SHUT_RDWR)
                    except (OSError, ValueError):
                        pass                            # already closed: the read it was blocking has ended anyway
                self.timer = threading.Timer(max(0.0, self.remaining()), fire)
                self.timer.daemon = True
                self.timer.start()

    def cancel(self) -> None:
        if self.timer is not None:
            self.timer.cancel()


def _step_timeout(dog: _Watchdog, per_step: float) -> float:
    left = dog.remaining()
    if left <= 0:
        raise TimeoutError('Gemini call exceeded the total deadline')
    return min(per_step, left)


def _connect_within(host, port, per_step, source_address, dog: _Watchdog):
    """socket.create_connection, but the timeout of each address is recomputed from the time left: create_connection
    gives every address the full timeout, so N unreachable addresses took N x the timeout."""
    last = None
    for af, kind, proto, _canon, addr in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM):
        sock = None
        try:
            sock = socket.socket(af, kind, proto)       # inside the try: a family the host cannot open (no IPv6,
            dog.watch(sock)                             # errno 97) moves on to the next address, as create_connection
            sock.settimeout(_step_timeout(dog, per_step))
            if source_address:
                sock.bind(source_address)
            sock.connect(addr)
            return sock
        except TimeoutError as exc:
            if sock:
                sock.close()
            if dog.remaining() <= 0:
                raise
            last = exc
        except OSError as exc:
            if sock:
                sock.close()
            last = exc
    raise last or OSError(f'no address for {host}')


def _watched(base, dog: _Watchdog):
    import http.client
    https = issubclass(base, http.client.HTTPSConnection)

    class Watched(base):
        def connect(self):
            per_step = self.timeout or TIMEOUT_SECONDS
            self.sock = _connect_within(self.host, self.port, per_step, self.source_address, dog)
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if self._tunnel_host:
                self._tunnel()
            if https:
                plain = self.sock
                tls = self._context.wrap_socket(plain, server_hostname=self._tunnel_host or self.host,
                                                do_handshake_on_connect=False)
                self.sock = tls
                dog.watch(tls)
                tls.settimeout(_step_timeout(dog, per_step))
                tls.do_handshake()
            self.sock.settimeout(per_step)               # the reads that follow; the watchdog bounds their sum
    return Watched


def http_transport(model: str, body: dict, api_key: str) -> dict:
    """One POST to Gemini's generateContent, no redirect followed, bounded body -- as providers/google_image.py does.
    The whole call, from connect to the last byte, is bounded by TOTAL_DEADLINE_SECONDS (_Watchdog); past it, TimeoutError."""
    import http.client
    from urllib import request
    from urllib.error import URLError
    from ..model_discovery import NoRedirect
    req = request.Request(GENERATE_URL.format(model=model), data=json.dumps(body).encode('utf-8'), method='POST',
                          headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key,
                                   'User-Agent': '148AI-a2-search/1'})
    dog = _Watchdog(time.monotonic() + TOTAL_DEADLINE_SECONDS)

    class Http(request.HTTPHandler):
        def http_open(self, r):
            return self.do_open(_watched(http.client.HTTPConnection, dog), r)

    class Https(request.HTTPSHandler):
        def https_open(self, r):
            return self.do_open(_watched(http.client.HTTPSConnection, dog), r, context=self._context)

    chunks, size = [], 0
    try:
        with request.build_opener(NoRedirect(), Http(), Https()).open(req, timeout=TIMEOUT_SECONDS) as response:
            while size <= MAX_BODY_BYTES:
                chunk = response.read(min(65536, MAX_BODY_BYTES + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        # a socket shut down mid-read ends as OSError, IncompleteRead or (SSL) ValueError; urllib wraps a timeout of
        # the connect or the handshake in URLError
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, TimeoutError) and not isinstance(exc, TimeoutError):
            raise TimeoutError(f'Gemini call timed out: {reason}') from exc
        if dog.fired.is_set() and not isinstance(exc, TimeoutError):
            raise TimeoutError('Gemini response exceeded the total deadline') from exc
        raise
    finally:
        dog.cancel()
    if dog.fired.is_set():                              # a truncated body that ended without an error is not an answer
        raise TimeoutError('Gemini response exceeded the total deadline')
    raw = b''.join(chunks)
    if len(raw) > MAX_BODY_BYTES:
        raise RuntimeError('Gemini response exceeds the byte limit')
    return json.loads(raw)


_CACHED = """
SELECT r.project_id, r.quote->>'tier', r.result
FROM intake_reservations r
WHERE r.account_id = %s AND r.lane = 'campaign' AND r.state = 'SETTLED'
  AND r.quote->>'task' = %s AND r.quote->>'cache_key' = %s AND r.settled_at >= %s
ORDER BY r.settled_at DESC
LIMIT 300
"""


class Ledger:
    """The money of live search, in the intake reservation ledger (migration 037): no table of its own.

    Lane `campaign`, campaign id `a2-live-YYYY-MM` (UTC): scope `campaign:a2-live-YYYY-MM` holds every A2 call of the
    month (cap MONTH_CAP_USD), and `campaign-test:a2-live-YYYY-MM:a2-live:<run>` one run (cap RUN_CAP_USD). reserve()
    sums each scope from the database under its lock and refuses the call when the quote would cross a cap."""

    def __init__(self, reservations, *, clock=None):
        self.svc = reservations
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def now(self) -> datetime:
        return self.clock().astimezone(timezone.utc)

    @staticmethod
    def month_id(now: datetime) -> str:
        return f'a2-live-{now:%Y-%m}'

    def month_scope(self, now: datetime | None = None) -> str:
        return 'campaign:' + self.month_id(now or self.now())

    def month_counted(self, now: datetime | None = None) -> Decimal:
        return self.svc.counted(self.month_scope(now))

    def cached(self, cache_key: str, now: datetime) -> dict | None:
        """{tier: result} of the newest run of this key, settled within CACHE_DAYS, that answered all three tiers."""
        with self.svc.pool.connection() as conn, conn.cursor() as cur:
            cur.execute(_CACHED, (LEDGER_ACCOUNT, TASK, cache_key, now - timedelta(days=CACHE_DAYS)))
            rows = cur.fetchall()
        runs: dict[str, dict] = {}
        order: list[str] = []
        for run, tier, result in rows:
            if run not in runs:
                runs[run] = {}
                order.append(run)
            if isinstance(result, dict) and result.get('ok') and str(tier).isdigit():
                runs[run].setdefault(int(tier), result)
        for run in order:
            if set(runs[run]) == set(TIERS):
                return runs[run]
        return None

    def call(self, *, run_key: str, tier: int, quote, now: datetime, send, model: str) -> tuple[dict, bool]:
        """(result, sent). Charge before the call: RESERVE (caps checked) -> CLAIM -> EXECUTING (committed) -> send ->
        SETTLE. A tier this run already answered is returned without a call."""
        from ..intake import budget as B
        month = self.month_id(now)
        # the ledger holds HEADROOM x the estimate and checks every scope against that: one call that costs up to
        # HEADROOM x the estimate cannot cross a cap; a larger one is settled as an overrun (record_overrun) and the
        # next call finds the scope full
        held = B.Quote((quote.amount_usd * HEADROOM).quantize(B.Q, rounding=ROUND_CEILING),
                       {**quote.envelope, 'estimate_usd': str(quote.amount_usd), 'headroom': HEADROOM})
        try:
            r = self.svc.reserve(
                idempotency_key=f'a2g:{run_key}:{tier}', account_id=LEDGER_ACCOUNT, project_id=run_key, quote_=held,
                caps=B.Caps(project_usd=RUN_CAP_USD, campaign_usd=MONTH_CAP_USD), lane=B.CAMPAIGN, campaign_id=month,
                payload={'task': TASK, 'tier': tier, 'cache_key': quote.envelope['cache_key']})
        except B.BudgetExceeded as exc:
            code = 'budget_month' if exc.scope == f'campaign:{month}' else 'budget_run'
            raise LiveSearchRefused(code, f'{exc.scope}: {exc.counted} counted + {exc.quote} quoted > {exc.cap}') from exc
        if r.state == B.SETTLED and isinstance(r.result, dict) and r.result.get('ok'):
            return r.result, False
        if r.state != B.RESERVED:
            raise LiveSearchRefused('rate_limited', f'tier {tier} of {run_key} already ran today ({r.state})')
        # the call runs here, never through the intake queue: its outbox row is taken at once, so the relay never
        # delivers it and the deploy gate (active_jobs) does not list it as undelivered work
        self.svc.mark_enqueued(r.id)
        worker = f'a2-search:{socket.gethostname()}:{os.getpid()}'
        claimed = self.svc.claim(r.id, worker_id=worker, lease_seconds=LEASE_SECONDS)
        if claimed is None:
            raise LiveSearchRefused('rate_limited', f'tier {tier} of {run_key} is running elsewhere')
        if not self.svc.mark_executing(claimed, lease_seconds=LEASE_SECONDS):
            self.svc.release(claimed.id, reason='a2: could not mark executing; never sent')
            raise LiveSearchRefused('rate_limited', f'tier {tier} of {run_key} lost its claim before the call')
        why = None
        try:
            payload = send()
            parsed = parse_grounded(payload)
            result = {'ok': True, 'urls': parsed['urls'], 'cut': parsed['cut'],
                      'dropped_ungrounded': parsed['dropped_ungrounded'], 'search_queries': parsed['search_queries']}
            usage = parsed['usage']
            metering = {'contacted': True, 'search_queries': parsed['search_queries'],
                        'input_tokens': usage.get('promptTokenCount'), 'output_tokens': usage.get('candidatesTokenCount')}
            cost = actual_cost(usage, parsed['search_queries'], quote.envelope)
        except Exception as exc:                       # sent, or maybe sent: the quote stays held
            code = getattr(exc, 'code', None)
            why = f'a2 grounding call failed after it was sent: {type(exc).__name__}' + (f' HTTP {code}' if code else '')
        if why is not None:
            self._settle_or_fail(claimed, why, model, cost_state=B.COST_UNKNOWN, actual_usd=None)
        elif cost is None:
            self._settle_or_fail(claimed, 'a2 grounding answered without usage: cost unknown, quote held', model,
                                 cost_state=B.COST_UNKNOWN, actual_usd=None, result=result, metering=metering)
        else:
            self._settle_or_fail(claimed, None, model, cost_state=B.ESTIMATED, actual_usd=cost, result=result,
                                 metering=metering)
        return result, True

    def _settle_or_fail(self, claimed, why, model, *, cost_state, actual_usd, result=None, metering=None):
        """Settle; a call that failed (why set) raises LiveSearchFailed. A lease that expired during the call
        (StaleClaim) is LiveSearchFailed too: the reservation is not settled, it stays held and reconciles to UNKNOWN."""
        from ..intake import budget as B
        try:
            self.svc.settle(claimed, cost_state=cost_state, actual_usd=actual_usd, provider='gemini', model=model,
                            failure_reason=why if cost_state == B.COST_UNKNOWN else None, result=result,
                            metering=metering)
        except B.StaleClaim:
            raise LiveSearchFailed('a2 grounding call outlived its lease: the quote stays held (UNKNOWN)') from None
        if why is not None and result is None:
            raise LiveSearchFailed(why)


@dataclass
class LiveRun:
    search_run: dict
    cached: bool
    calls: int = 0
    month_id: str = ''
    tiers: dict = field(default_factory=dict)


def cache_key_for(vertical: str, category: str, city: str | None) -> str:
    return hashlib.sha256('\x1f'.join((vertical, category, (city or '').strip().lower())).encode('utf-8')).hexdigest()[:24]


def live(*, vertical: str, category: str | None = None, audience: str | None = None, style: str | None = None,
         description: str | None = None, city: str | None = None, reservations=None, transport=None, env=None,
         clock=None, at: str | None = None) -> LiveRun:
    """1.1 search, live (source "gemini_grounding"). Off unless OMNI_A2_LIVE=on. `reservations` is the intake
    ReservationService (the ledger); `transport(model, body, api_key) -> response dict` is the HTTP call
    (http_transport when None). The description is hashed, never sent and never stored."""
    env = os.environ if env is None else env
    if live_mode(env) != 'on':
        raise LiveSearchNotEnabled(f'live search (Gemini grounding) is off: {LIVE_ENV} is not "on"')
    if not re.fullmatch(r'[a-z][a-z0-9_]{1,40}', vertical or ''):
        raise ValueError(f'vertical must match ^[a-z][a-z0-9_]{{1,40}}$, not {vertical!r}')
    from .contract import SCHEMA_PATH
    categories = json.loads(SCHEMA_PATH.read_text(encoding='utf-8'))['$defs']['category']['enum']
    if category not in categories:
        raise ValueError(f'category must be one of {categories}, not {category!r}')
    if audience not in _AUDIENCES or style not in _STYLES:
        raise ValueError(f'audience must be one of {_AUDIENCES} and style one of {_STYLES}')
    if city is not None and (len(city) > 40 or not _CITY.fullmatch(city.strip())):
        raise ValueError('city must be a place name of letters, spaces, hyphens or apostrophes, at most 40 characters')
    if reservations is None:
        raise ValueError('live search needs the reservation ledger (intake ReservationService): no call without it')
    ledger = Ledger(reservations, clock=clock)
    now = ledger.now()
    key = cache_key_for(vertical, category, city)

    def doc_of(results: dict) -> dict:
        entries = [(u, t) for t in TIERS for u in results[t]['urls']]
        return from_library(vertical=vertical, category=category, audience=audience, style=style, entries=entries,
                            description=description, at=at, source='gemini_grounding')

    hit = ledger.cached(key, now)
    if hit is not None:                                 # the vertical was already researched: $0, no call
        return LiveRun(doc_of(hit), cached=True, month_id=ledger.month_id(now), tiers=hit)
    from ..model_policy import external_spend_enabled
    model = str(env.get(MODEL_ENV, '') or '').strip() or DEFAULT_MODEL
    prompts = {t: prompt_for(t, vertical=vertical, category=category, city=city) for t in TIERS}
    quotes = {t: quote_call(prompts[t], model=model, cache_key=key, tier=t, when=now) for t in TIERS}
    if not external_spend_enabled(env):
        raise LiveSearchRefused('spend_disabled', 'external spend is off on this host (OMNI_ZERO_COST_MODE / '
                                                  'OMNI_ALLOW_EXTERNAL_FALLBACK): no call')
    api_key = str(env.get('GEMINI_API_KEY', '') or '').strip()
    if not api_key:
        raise LiveSearchRefused('no_key', 'GEMINI_API_KEY is not set on this host: no call')
    send_one = transport or http_transport
    run_key = f'run-{key}-{now:%Y%m%d}'
    results, calls = {}, 0
    for t in TIERS:
        results[t], sent = ledger.call(run_key=run_key, tier=t, quote=quotes[t], now=now, model=model,
                                       send=lambda t=t: send_one(model, request_body(prompts[t]), api_key))
        calls += int(sent)
    return LiveRun(doc_of(results), cached=False, calls=calls, month_id=ledger.month_id(now), tiers=results)
