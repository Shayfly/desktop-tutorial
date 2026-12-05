"""The owner is told before a provider runs out of credit, and when it has (the owner, 2026-12-01: "התראה לפני שנגמר").

Two signals, one place the owner sees them:

  1. A route answered CREDIT_EXHAUSTED (omni_prod.intelligence.health.classify: HTTP 402, "credit balance", "no credits",
     "insufficient_quota"). The gateway calls `on_exhausted` the first time a route turns CREDIT_EXHAUSTED: one structured ERROR
     log line (`credit_alert {...}`) and one `CREDIT_ALERT` route event in that build's evidence (`model_route_events`).
     The circuit itself is the durable record: provider_health (migration 036) keeps the state until a trial succeeds or a reset.
  2. An early warning from money the platform recorded itself: the cumulative metered Anthropic spend (task_attempts) since the
     day the owner entered a balance, against that balance.
        OMNI_ANTHROPIC_BALANCE_USD     the balance the owner entered, in USD. Unset or empty = the early warning is off.
        OMNI_ANTHROPIC_BALANCE_AS_OF   the day and time of that balance (ISO 8601, e.g. 2026-12-01 or 2026-12-01T09:30:00Z;
                                       a date without a zone is UTC). Required with the balance: spend from before the balance
                                       was read is not counted against it, and a balance without a date raises.
        OMNI_ANTHROPIC_BALANCE_WARN_USD  warn when the estimated remainder is at or below this. Default: 20% of the balance.
     The remainder is an estimate (the balance minus what the platform metered; a call with no known price is not counted,
     and spend made outside the platform is not seen), and the message says so.

  3. A billing cycle ahead of the clock (F4 of the #672 review): any `creator_subscriptions` row whose `cycle` is later than the
     database's own current month (`to_char(now() AT TIME ZONE 'UTC','YYYY-MM')`). The subscription store never moves a cycle
     backwards (`CYCLE_BACKWARDS_REFUSED`), so a host with a wrong date leaves such rows until someone repairs them. The banner
     says how many rows; if the cycle query itself fails (a missing table, a permission error, a statement timeout), the banner
     says that (`cycle_check_failed`), never silence. Fail closed covers only that: when the database is down, the
     provider_health read (the first read of `active_alerts`) fails before the cycle check runs, the endpoint answers 500, and
     the banner hides itself (a known gap, STATUS.md).

`active_alerts` is what the owner's banner shows: the routes that are CREDIT_EXHAUSTED right now plus the early warning plus the
cycle check. It reads three tables that exist (provider_health, task_attempts, creator_subscriptions) and writes nothing: no schema change. Only the owner's account sees it
(omni_prod.investor_app, GET /api/v28/owner/alerts).
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

LOG = logging.getLogger(__name__)

BALANCE_ENV = 'OMNI_ANTHROPIC_BALANCE_USD'
AS_OF_ENV = 'OMNI_ANTHROPIC_BALANCE_AS_OF'
WARN_ENV = 'OMNI_ANTHROPIC_BALANCE_WARN_USD'
DEFAULT_WARN_FRACTION = Decimal('0.20')
# the catalog's endpoint names for Anthropic models are anthropic-<model> (infra/worker-host/model-catalog.json); task_attempts
# keeps the endpoint name in `provider`
ANTHROPIC_PREFIX = 'anthropic-'


def provider_of(route: str) -> str:
    return (route or '').split('-', 1)[0] or 'unknown'


def on_exhausted(route: str, detail: str = '', *, call_id: str = '') -> dict:
    """The first CREDIT_EXHAUSTED answer of a route: one structured ERROR line, and the alert for the build's evidence."""
    alert = {'alert': 'credit_exhausted', 'route': route, 'provider': provider_of(route), 'call_id': call_id,
             'detail': str(detail)[:200], 'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    LOG.error('credit_alert %s', json.dumps(alert, sort_keys=True, ensure_ascii=False))
    return alert


class BalanceConfig:
    def __init__(self, balance: Decimal, as_of: datetime, warn_usd: Decimal):
        self.balance, self.as_of, self.warn_usd = balance, as_of, warn_usd


def _money(env, name: str) -> Decimal:
    raw = str(env.get(name, '') or '').strip()
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError(f'{name} must be a number of dollars, not {raw!r}') from None
    if not value.is_finite() or value < 0:
        raise ValueError(f'{name} must be a number of dollars, not {raw!r}')
    return value


def balance_config(env=None) -> BalanceConfig | None:
    """None when the early warning is off (no balance entered). A balance that cannot be used raises: it never reads as off."""
    env = os.environ if env is None else env
    if not str(env.get(BALANCE_ENV, '') or '').strip():
        return None
    balance = _money(env, BALANCE_ENV)
    if balance <= 0:
        raise ValueError(f'{BALANCE_ENV} must be more than zero')
    raw = str(env.get(AS_OF_ENV, '') or '').strip()
    if not raw:
        raise ValueError(f'{BALANCE_ENV} needs {AS_OF_ENV}: the day the balance was read')
    try:
        as_of = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    except ValueError:
        raise ValueError(f'{AS_OF_ENV} must be an ISO date or time, not {raw!r}') from None
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    warn = _money(env, WARN_ENV) if str(env.get(WARN_ENV, '') or '').strip() else (balance * DEFAULT_WARN_FRACTION)
    return BalanceConfig(balance, as_of, warn)


def anthropic_spend_since(pool, as_of: datetime) -> Decimal:
    """What the platform metered for Anthropic calls since `as_of` (task_attempts.metered_cost_usd; an unpriced call is NULL)."""
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(metered_cost_usd), 0) FROM task_attempts "
            "WHERE kind = 'provider_call' AND provider LIKE %s AND created_at >= %s",
            (ANTHROPIC_PREFIX + '%', as_of)).fetchone()
    return Decimal(str(row[0] if row else 0))


_CYCLE_AHEAD_SQL = ("SELECT COUNT(*), MAX(cycle) FROM creator_subscriptions "
                    "WHERE cycle > to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM')")


def cycles_ahead_of_clock(pool) -> tuple[int, str | None]:
    """(rows whose billing cycle is later than the database's current month, the latest such cycle). Read only."""
    with pool.connection() as conn:
        row = conn.execute(_CYCLE_AHEAD_SQL).fetchone()
    return int(row[0]), (str(row[1]) if row[1] is not None else None)


def _usd(value: Decimal) -> str:
    return f'{value.quantize(Decimal("0.01"))}'


def active_alerts(pool, env=None, *, rows=None, spend=None, cycles=None) -> list[dict]:
    """What the owner's banner shows now. `rows` (provider_health rows), `spend` and `cycles` ((count, latest cycle) of rows ahead
    of the clock) can be given; otherwise they are read. With no pool and no `cycles` the cycle check is not run (a test double)."""
    env = os.environ if env is None else env
    out: list[dict] = []
    if rows is None:
        from .intelligence.health import PostgresHealthStore
        rows = PostgresHealthStore(pool).all()
    for row in rows:
        if row.state != 'CREDIT_EXHAUSTED':
            continue
        provider = provider_of(row.route)
        out.append({'kind': 'credit_exhausted', 'provider': provider, 'route': row.route,
                    'since': row.since.isoformat() if row.since else None,
                    'message': {'he': f'נגמר הקרדיט אצל הספק {provider} (המסלול {row.route}). בנייות שזקוקות לו ייכשלו עד שתטענו אותו.',
                                'en': f'Provider {provider} is out of credit (route {row.route}). Builds that need it will fail until it is topped up.'}})
    if cycles is not None or pool is not None:
        try:
            ahead, latest = cycles if cycles is not None else cycles_ahead_of_clock(pool)
        except Exception as exc:                  # fail closed: a check that cannot run is said, not silent
            LOG.error('credit_alert cycle check failed: %s', type(exc).__name__)
            out.append({'kind': 'cycle_check_failed', 'provider': None, 'route': None, 'since': None,
                        'message': {'he': f'בדיקת מחזורי החיוב לא רצה ({type(exc).__name__}), לכן לא ידוע אם יש מחזור שמקדים את השעון.',
                                    'en': f'The billing-cycle check could not run ({type(exc).__name__}), so it is not known whether a cycle is ahead of the clock.'}})
        else:
            if ahead > 0:
                out.append({'kind': 'cycle_ahead', 'provider': None, 'route': None, 'since': None, 'rows': ahead, 'latest_cycle': latest,
                            'message': {'he': f'{ahead} מנויים נמצאים במחזור חיוב מאוחר מהחודש הנוכחי (עד {latest}): ייתכן ששרת עם שעון שגוי קידם אותם. המונים שלהם לא יתאפסו עד שיתוקנו.',
                                        'en': f'{ahead} subscription row(s) are in a billing cycle later than the current month (up to {latest}): a host with a wrong clock may have rolled them forward. Their meters will not reset until repaired.'}})
    try:
        config = balance_config(env)
    except ValueError as exc:
        out.append({'kind': 'credit_config', 'provider': 'anthropic', 'route': None, 'since': None,
                    'message': {'he': f'ההתראה המוקדמת על הקרדיט של Anthropic לא פעילה כי ההגדרה שגויה: {exc}',
                                'en': f'The early credit warning for Anthropic is off because its setting is wrong: {exc}'}})
        return out
    if config is None:
        return out
    used = spend if spend is not None else anthropic_spend_since(pool, config.as_of)
    left = config.balance - used
    if left <= config.warn_usd:
        out.append({'kind': 'credit_low', 'provider': 'anthropic', 'route': None, 'since': config.as_of.isoformat(),
                    'balance_usd': _usd(config.balance), 'spent_usd': _usd(used), 'remaining_usd': _usd(left),
                    'message': {'he': f'הקרדיט של Anthropic עומד להיגמר: נשארו כ-{_usd(left)}$ (יתרה שהוזנה {_usd(config.balance)}$ פחות הוצאה '
                                      f'שנרשמה אצלנו {_usd(used)}$ מאז {config.as_of.date()}). זו הערכה: הוצאה מחוץ למערכת לא נספרת.',
                                'en': f'Anthropic credit is running low: about ${_usd(left)} left (the balance entered, ${_usd(config.balance)}, '
                                      f'minus ${_usd(used)} the platform recorded since {config.as_of.date()}). An estimate: spend '
                                      'outside the platform is not counted.'}})
    return out
