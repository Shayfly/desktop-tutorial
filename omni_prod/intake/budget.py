"""Durable, concurrency-safe budget reservations for paid intake model calls
(Issue #12; migration 037). Accounting lives here; RoutedModelGateway stays the
execution and metering boundary.

Lifecycle:  QUOTE -> RESERVE -> CLAIM -> EXECUTE -> METER/SETTLE -> RECONCILE

  quote()          pure: worst-case cost of the whole permitted envelope
                   (1 provider call, no automatic retry or fallback, every
                   allowed model, input bound = prompt bytes + 64, output bound
                   = max_tokens, which includes reasoning tokens) from the
                   source-backed price table. No price / no model -> QuoteUnavailable.
  reserve()        one transaction: lock scope anchors in ascending order,
                   sum settled + outstanding per scope, check every cap, insert
                   reservation + scopes + outbox row + event. Idempotent per key.
  claim()          RESERVED -> CLAIMED (lease) -- single conditional UPDATE.
  mark_executing() CLAIMED -> EXECUTING, committed BEFORE the provider call.
  settle()         EXECUTING -> SETTLED (CONFIRMED / CONFIRMED_ZERO / ESTIMATED)
                   or UNKNOWN (actual NULL, full quote stays held).
  release()        RESERVED/CLAIMED -> RELEASED (provider certainly not contacted).
  reconcile()      expired EXECUTING -> UNKNOWN (never released, never replayed);
                   expired CLAIMED / stale RESERVED -> RELEASED.
  resolve_unknown() UNKNOWN -> SETTLED only with an amount and billing evidence.

Lock order (every transaction that changes an amount counted against a
scope): scope anchor rows in ascending `scope` text order, then the
reservation row. claim/mark_executing/expire-to-UNKNOWN lock only the single
reservation row and never request a scope lock afterwards, so no cycle exists.
No aggregate is read FOR UPDATE; no lock is held during the provider call.
"""
from __future__ import annotations

import json
import os
import secrets
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path

from ..company_loss import METERED_OVERRUN, UNRECONCILED_UNKNOWN, record_overrun
from ..model_catalog import floored_output_tokens

PRODUCTION, CAMPAIGN = 'production', 'campaign'
RESERVED, CLAIMED, EXECUTING, SETTLED, UNKNOWN, RELEASED = (
    'RESERVED', 'CLAIMED', 'EXECUTING', 'SETTLED', 'UNKNOWN', 'RELEASED')
CONFIRMED, CONFIRMED_ZERO, ESTIMATED, COST_UNKNOWN = 'CONFIRMED', 'CONFIRMED_ZERO', 'ESTIMATED', 'UNKNOWN'
OPEN_STATES = (RESERVED, CLAIMED, EXECUTING, UNKNOWN)
DAILY_SCOPE = 'daily:global'
# The owner, 2026-12-27 ("2$ per day"): all voice transcription together, every account and project, in the same rolling 24 hours as
# DAILY_SCOPE. A call of unknown cost keeps holding its quoted amount, however old, until it is reconciled.
VOICE_DAILY_SCOPE, VOICE_DAILY_USD = 'daily:voice', Decimal('2')
Q = Decimal('0.00000001')                      # NUMERIC(18, 8)
DEFAULT_ALLOWED_MODELS = ('gemini-3.1-flash-lite', 'gemini-3.5-flash-lite')
DEFAULT_CAMPAIGN_CAP = Decimal('10')            # Issue #12: acceptance-test campaign hard ceiling
CEILING_BASIS = ('output bound = max_tokens; reasoning/thinking tokens are billed as output and count against '
                 'max_tokens for the allowed OpenAI-compatible routes (catalog _thinking_basis notes); '
                 'metered output above the bound is flagged as an overrun at settlement')


class BudgetError(RuntimeError):
    pass


class QuoteUnavailable(BudgetError):
    """No reliable price or execution ceiling: fail closed (no model call)."""


class LimitReached(BudgetError):
    """A conversation limit stopped this paid call before any provider contact (owner 2026-11-18: an overrun stops the
    conversation, it does not crash it). `kind` is what the customer is told; the amounts stay on the server."""
    kind = 'budget'

    def public(self) -> dict:
        """What may reach the browser: the kind of limit and where it was decided, never caps or totals (a daily scope
        is shared by every account)."""
        return {'kind': self.kind, 'source': 'reserve'}


class BudgetExceeded(LimitReached):
    def __init__(self, scope: str, cap: Decimal, counted: Decimal, quote: Decimal, open_usd: Decimal = Decimal('0')):
        super().__init__(f'{scope}: {counted} + {quote} > {cap}')
        self.scope, self.cap, self.counted, self.quote = scope, cap, counted, quote
        self.open_usd = open_usd     # the part of `counted` held by calls still in flight (they may settle lower)

    @property
    def kind(self) -> str:
        # the daily scope is shared by every conversation and frees itself over 24 h; any other scope is this one's.
        # A refusal that only calls still in flight cause is not a closed conversation: 'busy' (D10 review)
        if self.scope == DAILY_SCOPE:
            return 'daily'
        if self.scope == VOICE_DAILY_SCOPE:
            return 'daily'
        return 'busy' if (self.counted - self.open_usd) + self.quote <= self.cap else 'budget'


class TurnCapReached(LimitReached):
    """The conversation's turn cap (owner 2026-11-18: 8 turns for the Sonnet agent). `used` counts paid calls the
    provider received or may have received; `inflight` the reserved calls not yet sent. 'turns' closes the conversation;
    'busy' means the cap is reached only by calls still in flight (one may still be released)."""

    def __init__(self, scope: str, max_turns: int, used: int, inflight: int):
        super().__init__(f'{scope}: {used} used + {inflight} in flight >= {max_turns} turns')
        self.scope, self.max_turns, self.used, self.inflight = scope, max_turns, used, inflight

    @property
    def kind(self) -> str:
        return 'turns' if self.used >= self.max_turns else 'busy'


class IdempotencyConflict(BudgetError):
    pass


class StaleClaim(BudgetError):
    pass


# ----------------------------------------------------------------- quoting --

@dataclass(frozen=True)
class Quote:
    amount_usd: Decimal
    envelope: dict

    def to_dict(self) -> dict:
        return {'amount_usd': str(self.amount_usd), **self.envelope}


def _catalog_items() -> list[dict]:
    raw = os.getenv('OMNI_MODEL_CATALOG_JSON', '').strip()
    if not raw:
        path = Path(__file__).resolve().parents[2] / 'infra' / 'worker-host' / 'model-catalog.json'
        try:
            raw = path.read_text(encoding='utf-8')
        except OSError as exc:
            raise QuoteUnavailable('model catalog unavailable on this host') from exc
    try:
        items = json.loads(raw)
    except ValueError as exc:
        raise QuoteUnavailable('model catalog is not valid JSON') from exc
    if not isinstance(items, list):
        raise QuoteUnavailable('model catalog must be a list')
    return [i for i in items if isinstance(i, dict)]


def allowed_models() -> tuple[str, ...]:
    raw = os.getenv('OMNI_INTAKE_ALLOWED_MODELS', '').strip()
    return tuple(m.strip() for m in raw.split(',') if m.strip()) if raw else DEFAULT_ALLOWED_MODELS


class _RoutedOnly:
    """Stands in for the Venice module in a routed-only quote (warehouse 124): the provider is never Venice."""
    selected = staticmethod(lambda: False)


def quote(*, system: str, user: str, max_tokens: int, task: str = 'conversation',
          models: tuple[str, ...] | None = None, when=None, max_calls: int = 1,
          venice_profile: dict | None = None, images: int = 0, routed_only: bool = False) -> Quote:
    """Worst case of the permitted envelope, using the gateway's own bounds. `images` is the number of images the call carries
    (3,000 input tokens each, as RoutedModelGateway bounds them): only a model with evidence that it reads images is priced, and
    a call with images is quoted on the routed catalog only (`routed_only`, warehouse 124: the screenshot fix is a focused
    vision candidate of its own and never the conversation agent's Venice profile)."""
    from ..intelligence.governance import govern
    from ..intelligence.task_policy import eligible
    if not isinstance(max_tokens, int) or max_tokens <= 0 or max_calls != 1:
        raise QuoteUnavailable('only a single bounded call is quotable (no automatic retry or fallback)')
    if not isinstance(images, int) or isinstance(images, bool) or images < 0 or (images and not routed_only):
        raise QuoteUnavailable('images are quoted on the routed catalog only (routed_only=True)')
    if routed_only and venice_profile is not None:
        raise QuoteUnavailable('a routed quote has no Venice profile')
    input_tokens = len(f'{system}{user}'.encode('utf-8')) + 64 + 3000 * images   # == RoutedModelGateway.ranked_routes
    from ..providers import venice_gateway as VG
    if routed_only:
        VG = _RoutedOnly            # warehouse 124: no Venice branch for an image, whatever OMNI_INTAKE_PROVIDER says
    if venice_profile is not None and not VG.selected():
        # the agent's Sonnet profile is a Venice profile: never silently priced on another catalog
        raise QuoteUnavailable('the conversation agent profile is for Venice, and Venice is not the intake provider')
    if VG.selected():   # C3: OMNI_INTAKE_PROVIDER=venice -> quote at the configured price ceiling
        if venice_profile is not None:          # the conversation agent (owner 2026-11-18): its own list and ceiling
            cin, cout = venice_profile['ceiling']
            listed, select, mode = tuple(venice_profile['models']), venice_profile['select'], 'agent'
        else:
            try:
                cin, cout = VG.price_ceiling()
                listed = VG.allowed_models(os.environ)
            except ValueError as exc:
                raise QuoteUnavailable(f'venice selected: {exc}') from None
            select, mode = 'cheapest', 'plain'
        if not listed:   # fail closed: no Venice reservation exists without the allowlist it will run on
            raise QuoteUnavailable(f'venice selected: {VG.ALLOWED_ENV} is not set')
        # bytes >= characters, so this bound is >= the VeniceClient's own worst case (characters + 64)
        cost = (Decimal(input_tokens) * cin + Decimal(max_tokens) * cout) / Decimal(1_000_000)
        amount = cost.quantize(Q, rounding=ROUND_CEILING)
        return Quote(amount, {'task': task, 'max_calls': 1, 'transient_retries': 0, 'fallback_calls': 0,
                              'provider': 'venice', 'mode': mode, 'venice_select': select,
                              'allowed_models': ['venice:' + m for m in listed],
                              'venice_allowed_models': list(listed),
                              'venice_ceiling_usd_per_m': [str(cin), str(cout)],
                              'models': [{'model': 'venice:' + ','.join(listed), 'input_tokens_bound': input_tokens,
                                          'output_tokens_bound': max_tokens, 'input_per_million': str(cin),
                                          'output_per_million': str(cout), 'price_source': 'ceiling:' + VG.CEILING_ENV,
                                          'worst_case_usd': str(cost)}],
                              'ceiling_basis': CEILING_BASIS, 'max_tokens': max_tokens})
    models = models or allowed_models()
    priced = []
    for item in _catalog_items():
        model = str(item.get('model', ''))
        if model not in models or not item.get('enabled', True):
            continue
        try:
            quality = int(item.get('quality'))
            max_out = int(item.get('max_output_tokens', 8192))
            min_out = int(item.get('min_output_tokens', 0))
            gov = govern(model=model, base_url=str(item.get('base_url', '')),
                         input_per_million=Decimal(str(item['input_per_million'])),
                         output_per_million=Decimal(str(item['output_per_million'])), when=when)
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        if not getattr(gov, 'price_known', True):
            continue    # the conversation quotes only a verified price (unchanged by the owner's rule of 2026-11-26)
        if not gov.routable or not eligible(task, model_id=model, quality=quality):
            continue
        if images:
            from ..vision_models import accepts_images
            if not accepts_images(model):
                continue                    # a model with no evidence that it reads images is never priced for one
        if gov.input_per_million is None or gov.output_per_million is None or \
                gov.input_per_million <= 0 or gov.output_per_million <= 0:
            raise QuoteUnavailable(f'{model}: no verified non-zero price')
        # the call is authorized at the model's own floor when the ask is below it (the router does the same), so the
        # reservation covers it: a reasoning model quoted at 200 would be refused at 2048 (catalog min_output_tokens)
        out_tokens = floored_output_tokens(max_tokens, min_out, max_out)
        cost = (Decimal(input_tokens) * gov.input_per_million + Decimal(out_tokens) * gov.output_per_million) \
            / Decimal(1_000_000)
        priced.append({'model': model, 'quality': quality, 'input_tokens_bound': input_tokens,
                       'output_tokens_bound': out_tokens, 'input_per_million': str(gov.input_per_million),
                       'output_per_million': str(gov.output_per_million), 'price_source': gov.price_source,
                       'worst_case_usd': str(cost)})
    if not priced:
        raise QuoteUnavailable('no allowed, priced model is eligible for this task')
    amount = max(Decimal(p['worst_case_usd']) for p in priced).quantize(Q, rounding=ROUND_CEILING)
    return Quote(amount, {'task': task, 'max_calls': 1, 'transient_retries': 0, 'fallback_calls': 0,
                          'allowed_models': list(models),
                          'models': priced, 'ceiling_basis': CEILING_BASIS, 'max_tokens': max_tokens})


# --------------------------------------------------------------- reserving --

@dataclass(frozen=True)
class Caps:
    project_usd: Decimal
    daily_usd: Decimal | None = None             # production lane
    campaign_usd: Decimal | None = None          # campaign lane
    project_turns: int | None = None             # owner 2026-11-18: the conversation agent's turn cap (None = no cap)

    def __post_init__(self):
        for v in (self.project_usd, self.daily_usd, self.campaign_usd):
            if v is not None and (not isinstance(v, Decimal) or not v.is_finite() or v < 0):
                raise ValueError('caps must be finite non-negative Decimals')
        t = self.project_turns
        if t is not None and (isinstance(t, bool) or not isinstance(t, int) or t < 1):
            raise ValueError('project_turns must be an int of at least 1, or None')


@dataclass
class Reservation:
    id: str
    idempotency_key: str
    account_id: str
    project_id: str
    lane: str
    campaign_id: str | None
    quoted_usd: Decimal
    state: str
    cost_state: str | None = None
    actual_usd: Decimal | None = None
    failure_reason: str | None = None
    claim_token: str | None = None
    provider: str | None = None
    model: str | None = None
    result: dict | None = None
    quote: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d['quoted_usd'] = str(self.quoted_usd)
        d['actual_usd'] = None if self.actual_usd is None else str(self.actual_usd)
        d.pop('claim_token')
        return d


_COLS = ('id, idempotency_key, account_id, project_id, lane, campaign_id, quoted_usd, state, cost_state, actual_usd, '
         'failure_reason, claim_token, provider, model, result, quote')


# How often a waiting reply reads its own reservation row (one read by primary key). It was 0.3 s for the whole wait, and an answer that was ready
# waited 217 ms (median of 30 local turns, 2026-12-25) to be noticed. The quick step covers the time an answer usually takes; after it the old step
# returns, so a long wait does not load the database: a wait of 80 s makes about 333 reads (267 before).
POLL_SECONDS, POLL_QUICK_FOR_SECONDS, POLL_SLOW_SECONDS = 0.1, 10.0, 0.3


def wait_until_final(service, reservation_id: str, *, account_id: str, seconds: float, sleep, clock, give_up=None) -> 'Reservation | None':
    """The reservation once it is SETTLED, UNKNOWN or RELEASED, or as it stands after `seconds` (the caller says that loudly),
    or once `give_up(row, waited)` says that there is no answer on its way to wait for."""
    start = clock()
    current = service.get(reservation_id, account_id=account_id)
    while current is not None and current.state not in (SETTLED, UNKNOWN, RELEASED):
        waited = clock() - start
        if waited >= seconds or (give_up is not None and give_up(current, waited)):
            break
        sleep(POLL_SECONDS if waited < POLL_QUICK_FOR_SECONDS else POLL_SLOW_SECONDS)
        current = service.get(reservation_id, account_id=account_id)
    return current


def _res(row) -> Reservation:
    (rid, key, acct, proj, lane, camp, quoted, state, cstate, actual, why, token, prov, model, result, q) = row
    return Reservation(rid, key, acct, proj, lane, camp, Decimal(quoted), state, cstate,
                       None if actual is None else Decimal(actual), why, token, prov, model, result, q or {})


# The project scope's name: 'project' (the conversation's own), and the direction sketch's two (S6.3): the company's
# first sketch of a project (capped at $0.10 in all) and a further one the customer pays for; and 'shot-fix' (warehouse 124):
# a customer's screenshot round, which is NOT a turn of the conversation (the turn counter and the conversation's cost cap
# read only the 'project' scope). Any other value raises.
PURPOSES = ('project', 'sketch-free', 'sketch-paid', 'shot-fix')
# 2026-12-17: 'image-read' -- the one reading of a picture the owner uploads (image_reading.py); like 'shot-fix' it is not a turn of the conversation
PURPOSES = PURPOSES + ('image-read',)
# 2026-12-24: 'voice' -- the owner's recording turned into words for the chat box (intake/voice.py); not a turn either: nothing is sent
PURPOSES = PURPOSES + ('voice',)
# 2026-12-28: 'rights' -- the one reading of a request before a build or a change (rights_meaning.py); not a turn of the conversation
PURPOSES = PURPOSES + ('rights',)


def scopes_for(account_id: str, project_id: str, lane: str, campaign_id: str | None, caps: Caps,
               purpose: str = 'project') -> list[tuple[str, str, Decimal]]:
    """(scope, kind, cap) sorted by scope -- the global lock order."""
    if purpose not in PURPOSES:
        raise ValueError(f'unknown scope purpose {purpose!r}; the budget has {PURPOSES}')
    if purpose != 'project' and lane != PRODUCTION:
        raise ValueError('a sketch scope exists on the production lane only')
    for v in (account_id, project_id) + ((campaign_id,) if campaign_id else ()):
        if not isinstance(v, str) or not v or ':' in v or len(v) > 128:
            raise ValueError('ids must be non-empty, <=128 chars and contain no ":"')
    if lane == PRODUCTION:
        if campaign_id is not None or caps.daily_usd is None:
            raise ValueError('production lane needs a daily cap and no campaign')
        out = [(DAILY_SCOPE, 'daily', caps.daily_usd), (f'{purpose}:{account_id}:{project_id}', 'project', caps.project_usd)]
        if purpose == 'voice':             # by the purpose, so that no voice call can be reserved without it
            out.append((VOICE_DAILY_SCOPE, 'daily', VOICE_DAILY_USD))
    elif lane == CAMPAIGN:
        if not campaign_id or caps.campaign_usd is None:
            raise ValueError('campaign lane needs a campaign id and cap')
        out = [(f'campaign:{campaign_id}', 'campaign', caps.campaign_usd),
               (f'campaign-test:{campaign_id}:{account_id}:{project_id}', 'project', caps.project_usd)]
    else:
        raise ValueError('unknown lane')
    return sorted(out)


# The turn cap counts only reservations made under it (quote.turn_cap): a project's earlier turns (before the cap
# existed) never close it on the first day. A SETTLED call the provider never received (contacted=false in the settle
# event: a model list or price refusal before the request) and a RELEASED one are not turns. A call still EXECUTING is
# in flight: it may yet settle as not contacted, so a message sent meanwhile reads 'busy', never 'turns' (D10 review).
_TURNS = """
SELECT count(*) FILTER (WHERE r.state = 'UNKNOWN'
                           OR (r.state = 'SETTLED' AND COALESCE(e.contacted, 'true') <> 'false')),
       count(*) FILTER (WHERE r.state IN ('RESERVED', 'CLAIMED', 'EXECUTING'))
FROM intake_reservation_scopes s JOIN intake_reservations r ON r.id = s.reservation_id
LEFT JOIN LATERAL (SELECT ev.detail->>'contacted' AS contacted FROM intake_reservation_events ev
                   WHERE ev.reservation_id = r.id AND ev.from_state = 'EXECUTING' ORDER BY ev.id DESC LIMIT 1) e ON true
WHERE s.scope = %s AND r.quote->'turn_cap' IS NOT NULL
"""

# One conversation's usage (owner 2026-11-18: tokens and cost recorded per conversation), from the reservations and
# their settle events. UNKNOWN or still-open calls make the total unknown, never $0.
_USAGE = """
SELECT count(*) FILTER (WHERE r.state <> 'RELEASED' AND NOT (r.state = 'SETTLED' AND e.contacted = 'false')),
       COALESCE(SUM(r.actual_usd) FILTER (WHERE r.state = 'SETTLED'), 0),
       COALESCE(SUM(r.quoted_usd) FILTER (WHERE r.state IN ('RESERVED', 'CLAIMED', 'EXECUTING', 'UNKNOWN')), 0),
       count(*) FILTER (WHERE r.state = 'UNKNOWN'),
       count(*) FILTER (WHERE r.state IN ('RESERVED', 'CLAIMED', 'EXECUTING')),
       COALESCE(SUM(e.input_tokens), 0), COALESCE(SUM(e.output_tokens), 0),
       count(*) FILTER (WHERE r.state IN ('SETTLED', 'UNKNOWN') AND COALESCE(e.contacted, 'true') <> 'false'
                          AND (e.input_tokens IS NULL OR e.output_tokens IS NULL)),
       COALESCE(array_agg(DISTINCT r.model) FILTER (WHERE r.model IS NOT NULL), '{}')
FROM intake_reservation_scopes s JOIN intake_reservations r ON r.id = s.reservation_id
LEFT JOIN LATERAL (SELECT ev.detail->>'contacted' AS contacted,
                          CASE WHEN jsonb_typeof(ev.detail->'input_tokens') = 'number'
                               THEN (ev.detail->>'input_tokens')::bigint END AS input_tokens,
                          CASE WHEN jsonb_typeof(ev.detail->'output_tokens') = 'number'
                               THEN (ev.detail->>'output_tokens')::bigint END AS output_tokens
                   FROM intake_reservation_events ev
                   WHERE ev.reservation_id = r.id AND ev.from_state = 'EXECUTING' ORDER BY ev.id DESC LIMIT 1) e ON true
WHERE s.scope = %s
"""

_OPEN_HELD = """
SELECT COALESCE(SUM(r.quoted_usd), 0)
FROM intake_reservation_scopes s JOIN intake_reservations r ON r.id = s.reservation_id
WHERE s.scope = %s AND r.state IN ('RESERVED', 'CLAIMED', 'EXECUTING')
"""

_COUNTED = """
SELECT COALESCE(SUM(CASE r.state WHEN 'RELEASED' THEN 0 WHEN 'SETTLED' THEN r.actual_usd ELSE r.quoted_usd END), 0)
FROM intake_reservation_scopes s JOIN intake_reservations r ON r.id = s.reservation_id
WHERE s.scope = %s
  AND (%s = false OR r.state NOT IN ('SETTLED', 'RELEASED')
       OR r.reserved_at >= COALESCE(%s::timestamptz, now()) - interval '24 hours')
"""


class ReservationService:
    def __init__(self, pool, *, clock: datetime | None = None):
        self.pool = pool
        self.clock = clock          # tests: fixed "now" for the rolling window

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _event(cur, rid, frm, to, detail=None):
        cur.execute('INSERT INTO intake_reservation_events (reservation_id, from_state, to_state, detail) '
                    'VALUES (%s, %s, %s, %s::jsonb)', (rid, frm, to, json.dumps(detail or {}, default=str)))

    @staticmethod
    def _lock_scopes(cur, scopes: list[str]):
        for scope in sorted(scopes):                       # deterministic order, one row per statement
            cur.execute('SELECT scope FROM intake_budget_scopes WHERE scope = %s FOR UPDATE', (scope,))
            if cur.fetchone() is None:
                raise BudgetError(f'scope {scope} missing')

    def conversation_usage(self, scope: str) -> dict:
        """Tokens and cost of one conversation (its project scope), as reported per call. UNKNOWN or open calls make the
        total None (never summed as $0); `counted_usd` equals counted(scope) for the scope."""
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.execute(_USAGE, (scope,))
            turns, settled, held, unknown, open_, tin, tout, untokened, models = cur.fetchone()
            cur.execute(_TURNS, (scope,))
            cap_used, cap_inflight = (int(x) for x in cur.fetchone())
        settled, held = Decimal(settled), Decimal(held)
        untokened = int(untokened)
        # D10 review: a call the provider received without reporting tokens makes the token totals unknown (None),
        # never a sum that silently counts it as 0 -- as an unknown cost makes the cost total None
        return {'turns': int(turns), 'settled_usd': str(settled), 'held_usd': str(held),
                'counted_usd': str(settled + held), 'unknown_calls': int(unknown), 'open_calls': int(open_),
                'actual_total_usd': str(settled) if not unknown and not open_ else None,
                'input_tokens': None if untokened else int(tin), 'output_tokens': None if untokened else int(tout),
                'calls_without_tokens': untokened, 'models': sorted(models or ()),
                # what the turn cap itself counts (reservations made under it), next to max_turns
                'cap_turns_used': cap_used, 'cap_turns_in_flight': cap_inflight}

    def open_held(self, scope: str) -> Decimal:
        """The quotes still held by calls in flight (RESERVED, CLAIMED, EXECUTING) on this scope."""
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.execute(_OPEN_HELD, (scope,))
            return Decimal(cur.fetchone()[0])

    def counted(self, scope: str, cur=None) -> Decimal:
        def run(c):
            c.execute(_COUNTED, (scope, scope in (DAILY_SCOPE, VOICE_DAILY_SCOPE), self.clock))
            return Decimal(c.fetchone()[0])
        if cur is not None:
            return run(cur)
        with self.pool.connection() as conn, conn.cursor() as c:
            return run(c)

    def get(self, reservation_id: str, *, account_id: str | None = None) -> Reservation | None:
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.execute(f'SELECT {_COLS} FROM intake_reservations WHERE id = %s'
                        + (' AND account_id = %s' if account_id is not None else ''),
                        (reservation_id,) + ((account_id,) if account_id is not None else ()))
            row = cur.fetchone()
        return None if row is None else _res(row)

    # -- RESERVE -----------------------------------------------------------
    def reserve(self, *, idempotency_key: str, account_id: str, project_id: str, quote_: Quote, caps: Caps,
                payload: dict, lane: str = PRODUCTION, campaign_id: str | None = None,
                purpose: str = 'project') -> Reservation:
        if not isinstance(quote_.amount_usd, Decimal) or quote_.amount_usd <= 0:
            raise QuoteUnavailable('reservation needs a positive quote')
        if not idempotency_key or len(idempotency_key) > 300:
            raise ValueError('idempotency key required')
        scopes = scopes_for(account_id, project_id, lane, campaign_id, caps, purpose)
        with self.pool.connection() as conn:               # anchors exist before any lock is taken
            with conn.transaction(), conn.cursor() as cur:
                for scope, kind, _ in scopes:
                    cur.execute('INSERT INTO intake_budget_scopes (scope, kind) VALUES (%s, %s) '
                                'ON CONFLICT (scope) DO NOTHING', (scope, kind))
        with self.pool.connection() as conn:
            with conn.transaction(), conn.cursor() as cur:
                self._lock_scopes(cur, [s for s, _, _ in scopes])
                cur.execute(f'SELECT {_COLS} FROM intake_reservations WHERE idempotency_key = %s', (idempotency_key,))
                row = cur.fetchone()
                if row is not None:
                    existing = _res(row)
                    if (existing.account_id, existing.project_id, existing.lane, existing.campaign_id) != \
                            (account_id, project_id, lane, campaign_id):
                        raise IdempotencyConflict('idempotency key already used for another request')
                    return existing                         # duplicate request: the original reservation
                turn_cap = None
                if caps.project_turns is not None:
                    # under the scope locks taken above, so two tabs cannot both take the last turn; a retry with the
                    # same key returned its reservation before this check
                    pscope = next(s for s, kind, _ in scopes if kind == 'project')
                    cur.execute(_TURNS, (pscope,))
                    used, inflight = (int(x) for x in cur.fetchone())
                    if used + inflight >= caps.project_turns:
                        raise TurnCapReached(pscope, caps.project_turns, used, inflight)
                    turn_cap = {'max_turns': caps.project_turns, 'used_before': used, 'inflight_before': inflight}
                amount = quote_.amount_usd.quantize(Q, rounding=ROUND_CEILING)
                snapshot = {}
                for scope, _, cap in scopes:
                    used = self.counted(scope, cur)
                    snapshot[scope] = {'cap': str(cap), 'counted_before': str(used)}
                    if used + amount > cap:
                        cur.execute(_OPEN_HELD, (scope,))
                        raise BudgetExceeded(scope, cap, used, amount, Decimal(cur.fetchone()[0]))
                rid = f'irs_{uuid.uuid4().hex[:24]}'
                q = {**quote_.to_dict(), 'caps': snapshot, **({'turn_cap': turn_cap} if turn_cap else {})}
                cur.execute(
                    'INSERT INTO intake_reservations (id, idempotency_key, account_id, project_id, lane, campaign_id, '
                    'quoted_usd, quote, state) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)',
                    (rid, idempotency_key, account_id, project_id, lane, campaign_id, amount,
                     json.dumps(q, default=str), RESERVED))
                for scope, _, cap in scopes:
                    cur.execute('INSERT INTO intake_reservation_scopes (reservation_id, scope, cap_usd) '
                                'VALUES (%s, %s, %s)', (rid, scope, cap))
                cur.execute('INSERT INTO intake_outbox (reservation_id, payload) VALUES (%s, %s::jsonb)',
                            (rid, json.dumps(payload, ensure_ascii=False)))
                self._event(cur, rid, None, RESERVED, {'quoted_usd': str(amount), 'lane': lane})
        return Reservation(rid, idempotency_key, account_id, project_id, lane, campaign_id, amount, RESERVED, quote=q)

    # -- CLAIM / EXECUTE -----------------------------------------------------
    def claim(self, reservation_id: str, *, worker_id: str, lease_seconds: int = 90,
              max_age_seconds: int = 120) -> Reservation | None:
        """RESERVED -> CLAIMED. None when another delivery already claimed it,
        it was released, or it is too old to be useful (then it is released:
        the provider was certainly never contacted)."""
        token = secrets.token_hex(16)
        with self.pool.connection() as conn:
            with conn.transaction(), conn.cursor() as cur:
                cur.execute(
                    f"UPDATE intake_reservations SET state = 'CLAIMED', claim_token = %s, claimed_by = %s, "
                    f"claimed_at = now(), lease_expires_at = now() + make_interval(secs => %s), updated_at = now() "
                    f"WHERE id = %s AND state = 'RESERVED' AND reserved_at >= now() - make_interval(secs => %s) "
                    f"RETURNING {_COLS}", (token, worker_id[:120], lease_seconds, reservation_id, max_age_seconds))
                row = cur.fetchone()
                if row is not None:
                    self._event(cur, reservation_id, RESERVED, CLAIMED, {'worker': worker_id[:120]})
        if row is not None:
            return _res(row)
        current = self.get(reservation_id)
        if current is not None and current.state == RESERVED:          # too old: never invoked -> release
            self.release(reservation_id, reason='not claimed within its useful age')
        return None

    def mark_executing(self, reservation: Reservation, *, lease_seconds: int = 90) -> bool:
        """Committed write-ahead marker. After this, a crash means UNKNOWN cost."""
        with self.pool.connection() as conn:
            with conn.transaction(), conn.cursor() as cur:
                cur.execute("UPDATE intake_reservations SET state = 'EXECUTING', executing_at = now(), "
                            "lease_expires_at = now() + make_interval(secs => %s), updated_at = now() "
                            "WHERE id = %s AND state = 'CLAIMED' AND claim_token = %s AND lease_expires_at > now() "
                            "RETURNING id", (lease_seconds, reservation.id, reservation.claim_token))
                ok = cur.fetchone() is not None
                if ok:
                    self._event(cur, reservation.id, CLAIMED, EXECUTING)
        if ok:
            reservation.state = EXECUTING
        return ok

    def payload(self, reservation_id: str) -> dict:
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.execute('SELECT payload FROM intake_outbox WHERE reservation_id = %s', (reservation_id,))
            row = cur.fetchone()
        if row is None:
            raise BudgetError('outbox payload missing')
        return row[0]

    # -- SETTLE ----------------------------------------------------------------
    def settle(self, reservation: Reservation, *, cost_state: str, actual_usd: Decimal | None,
               failure_reason: str | None = None, provider: str | None = None, model: str | None = None,
               provider_request_id: str | None = None, result: dict | None = None,
               metering: dict | None = None) -> Reservation:
        if cost_state == COST_UNKNOWN:
            if actual_usd is not None or not failure_reason:
                raise ValueError('UNKNOWN cost has no amount and needs a failure reason')
            to_state = UNKNOWN
        elif cost_state in (CONFIRMED, CONFIRMED_ZERO, ESTIMATED):
            if actual_usd is None or not isinstance(actual_usd, Decimal) or not actual_usd.is_finite() or actual_usd < 0:
                raise ValueError(f'{cost_state} needs a finite non-negative amount')
            if cost_state == CONFIRMED_ZERO and actual_usd != 0:
                raise ValueError('CONFIRMED_ZERO must be exactly 0')
            to_state = SETTLED
        else:
            raise ValueError('unknown cost state')
        actual = None if actual_usd is None else actual_usd.quantize(Q, rounding=ROUND_CEILING)
        detail = {'cost_state': cost_state, 'actual_usd': None if actual is None else str(actual),
                  'quoted_usd': str(reservation.quoted_usd), **(metering or {})}
        if actual is not None and actual > reservation.quoted_usd:
            detail['overrun_usd'] = str(actual - reservation.quoted_usd)
        with self.pool.connection() as conn:
            with conn.transaction(), conn.cursor() as cur:
                cur.execute('SELECT scope FROM intake_reservation_scopes WHERE reservation_id = %s', (reservation.id,))
                self._lock_scopes(cur, [r[0] for r in cur.fetchall()])
                cur.execute(
                    f'UPDATE intake_reservations SET state = %s, cost_state = %s, actual_usd = %s, failure_reason = %s, '
                    f'provider = %s, model = %s, provider_request_id = %s, result = %s::jsonb, settled_at = now(), '
                    f'updated_at = now() WHERE id = %s AND state = %s AND claim_token = %s RETURNING {_COLS}',
                    (to_state, cost_state, actual, (failure_reason or None) and failure_reason[:500], provider, model,
                     provider_request_id, None if result is None else json.dumps(result, ensure_ascii=False, default=str),
                     reservation.id, EXECUTING, reservation.claim_token))
                row = cur.fetchone()
                if row is not None:
                    self._event(cur, reservation.id, EXECUTING, to_state, detail)
                    if actual is not None and actual > reservation.quoted_usd:
                        record_overrun(
                            cur, source='intake_reservation', idempotency_key=reservation.id,
                            quoted_usd=reservation.quoted_usd, actual_usd=actual, cause=METERED_OVERRUN,
                            build_id=reservation.project_id, reservation_id=reservation.id,
                            account_id=reservation.account_id, project_id=reservation.project_id,
                            lane=reservation.lane, provider=provider, model=model,
                            evidence={'cost_state': cost_state, 'metering': metering or {}})
        if row is not None:
            return _res(row)
        current = self.get(reservation.id)
        if current is not None and current.state == to_state and current.cost_state == cost_state and \
                current.actual_usd == actual:
            return current                                     # duplicate settlement of the same outcome
        raise StaleClaim(f'cannot settle {reservation.id}: state {getattr(current, "state", None)}')

    # -- RELEASE / RECONCILE ---------------------------------------------------
    def release(self, reservation_id: str, *, reason: str) -> bool:
        """Only when the provider was certainly not contacted (RESERVED/CLAIMED)."""
        with self.pool.connection() as conn:
            with conn.transaction(), conn.cursor() as cur:
                cur.execute('SELECT scope FROM intake_reservation_scopes WHERE reservation_id = %s', (reservation_id,))
                self._lock_scopes(cur, [r[0] for r in cur.fetchall()])
                cur.execute('SELECT state FROM intake_reservations WHERE id = %s FOR UPDATE', (reservation_id,))
                before = cur.fetchone()
                cur.execute("UPDATE intake_reservations SET state = 'RELEASED', updated_at = now(), "
                            "failure_reason = %s WHERE id = %s AND state IN ('RESERVED', 'CLAIMED') RETURNING id",
                            (reason[:500], reservation_id))
                ok = cur.fetchone() is not None
                if ok:
                    self._event(cur, reservation_id, before[0], RELEASED, {'reason': reason[:500]})
        return ok

    def reconcile(self, *, stale_reserved_seconds: int = 300, limit: int = 500) -> dict:
        """Expired leases and abandoned reservations. Never releases funds of an
        invocation that may have reached the provider."""
        out = {'unknown': [], 'released': []}
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, state FROM intake_reservations WHERE "
                        "(state IN ('CLAIMED', 'EXECUTING') AND lease_expires_at < now()) OR "
                        "(state = 'RESERVED' AND reserved_at < now() - make_interval(secs => %s)) "
                        "ORDER BY reserved_at LIMIT %s", (stale_reserved_seconds, limit))
            candidates = cur.fetchall()
        for rid, state in candidates:
            if state == EXECUTING:
                with self.pool.connection() as conn:
                    with conn.transaction(), conn.cursor() as cur:
                        cur.execute("UPDATE intake_reservations SET state = 'UNKNOWN', cost_state = 'UNKNOWN', "
                                    "failure_reason = 'lease expired during execution: provider outcome and billing "
                                    "unknown; quote held until reconciled with billing evidence', updated_at = now() "
                                    "WHERE id = %s AND state = 'EXECUTING' AND lease_expires_at < now() RETURNING id",
                                    (rid,))
                        if cur.fetchone() is not None:
                            self._event(cur, rid, EXECUTING, UNKNOWN, {'reason': 'lease expired'})
                            out['unknown'].append(rid)
            elif self.release(rid, reason='lease expired before the provider was contacted' if state == CLAIMED
                              else 'reservation never claimed'):
                out['released'].append(rid)
        return out

    def resolve_unknown(self, reservation_id: str, *, cost_state: str, actual_usd: Decimal, evidence: str,
                        resolved_by: str) -> Reservation:
        """UNKNOWN -> SETTLED, only with billing evidence (operator / billing export)."""
        if cost_state not in (CONFIRMED, CONFIRMED_ZERO) or not evidence.strip() or not resolved_by.strip():
            raise ValueError('resolution needs CONFIRMED/CONFIRMED_ZERO, evidence and who resolved it')
        if not isinstance(actual_usd, Decimal) or not actual_usd.is_finite() or actual_usd < 0 or \
                (cost_state == CONFIRMED_ZERO and actual_usd != 0):
            raise ValueError('invalid amount')
        with self.pool.connection() as conn:
            with conn.transaction(), conn.cursor() as cur:
                cur.execute('SELECT scope FROM intake_reservation_scopes WHERE reservation_id = %s', (reservation_id,))
                self._lock_scopes(cur, [r[0] for r in cur.fetchall()])
                cur.execute(f"UPDATE intake_reservations SET state = 'SETTLED', cost_state = %s, actual_usd = %s, "
                            f"failure_reason = NULL, settled_at = now(), updated_at = now() "
                            f"WHERE id = %s AND state = 'UNKNOWN' RETURNING {_COLS}",
                            (cost_state, actual_usd.quantize(Q, rounding=ROUND_CEILING), reservation_id))
                row = cur.fetchone()
                if row is None:
                    raise StaleClaim('only an UNKNOWN reservation can be resolved')
                self._event(cur, reservation_id, UNKNOWN, SETTLED,
                            {'cost_state': cost_state, 'actual_usd': str(actual_usd), 'evidence': evidence[:1000],
                             'resolved_by': resolved_by[:120]})
                settled = _res(row)
                record_overrun(
                    cur, source='intake_reservation', idempotency_key=reservation_id,
                    quoted_usd=settled.quoted_usd, actual_usd=actual_usd, cause=UNRECONCILED_UNKNOWN,
                    build_id=settled.project_id, reservation_id=reservation_id,
                    account_id=settled.account_id, project_id=settled.project_id, lane=settled.lane,
                    evidence={'evidence': evidence[:1000], 'resolved_by': resolved_by[:120]})
        return _res(row)

    # -- outbox ------------------------------------------------------------------
    def released_with_prefix(self, prefix: str) -> int:
        """How many reservations whose idempotency key starts with `prefix` ended RELEASED (nothing was sent, nothing was charged). A
        reader that wants a new attempt after a release, and the same reservation after a settlement, counts these into its key."""
        with self.pool.connection() as conn:
            return conn.execute("SELECT count(*) FROM intake_reservations WHERE starts_with(idempotency_key, %s) AND state = 'RELEASED'",
                                (prefix,)).fetchone()[0]

    def mark_enqueued(self, reservation_id: str) -> None:
        with self.pool.connection() as conn:
            with conn.transaction(), conn.cursor() as cur:
                cur.execute('UPDATE intake_outbox SET enqueued_at = now(), deliveries = deliveries + 1 '
                            'WHERE reservation_id = %s AND enqueued_at IS NULL', (reservation_id,))

    def relay_once(self, enqueue, *, older_than_seconds: int = 5, limit: int = 100) -> list[str]:
        """Deliver outbox rows whose immediate enqueue never happened (crash,
        Redis down). One row per transaction, SKIP LOCKED: concurrent relays
        never double-claim a row; a duplicate Redis job is harmless (claim)."""
        sent: list[str] = []
        for _ in range(max(0, int(limit))):
            with self.pool.connection() as conn:
                with conn.transaction(), conn.cursor() as cur:
                    cur.execute('SELECT o.reservation_id FROM intake_outbox o JOIN intake_reservations r '
                                'ON r.id = o.reservation_id WHERE o.enqueued_at IS NULL AND r.state = %s '
                                'AND o.created_at < now() - make_interval(secs => %s) ORDER BY o.id LIMIT 1 '
                                'FOR UPDATE OF o SKIP LOCKED', (RESERVED, int(older_than_seconds)))
                    row = cur.fetchone()
                    if not row:
                        return sent
                    enqueue(row[0])                     # raises -> rolls back, stays pending
                    cur.execute('UPDATE intake_outbox SET enqueued_at = now(), deliveries = deliveries + 1 '
                                'WHERE reservation_id = %s', (row[0],))
            sent.append(row[0])
        return sent


# The owner, 2026-11-26 ~16:10 UTC ("כן. רק מדידה"): his conversations keep no per-project or daily cap, only
# measurement. This is the safety bound his reservations carry instead (CLAUDE.md §3: nothing unbounded) -- about
# 350 times what all intake cost in the last 14 days ($0.14, production intake_reservations, 2026-11-26). His calls
# still count in the shared daily scope that bounds the other accounts.
OWNER_INTAKE_SAFETY_USD = Decimal('50')


def caps_from_env(lane: str = PRODUCTION) -> Caps:
    def money(name, default='0'):
        try:
            v = Decimal(os.getenv(name, default) or default)
        except InvalidOperation:
            return Decimal('0')
        return v if v.is_finite() and v > 0 else Decimal('0')
    if lane == CAMPAIGN:
        return Caps(project_usd=money('OMNI_INTAKE_CAMPAIGN_TEST_BUDGET_USD'),
                    campaign_usd=min(money('OMNI_INTAKE_CAMPAIGN_BUDGET_USD', str(DEFAULT_CAMPAIGN_CAP)),
                                     DEFAULT_CAMPAIGN_CAP))
    return Caps(project_usd=money('OMNI_INTAKE_MODEL_BUDGET_USD'), daily_usd=money('OMNI_INTAKE_DAILY_BUDGET_USD'))
