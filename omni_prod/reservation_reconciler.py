"""Resolve credit reservations that release() left RESERVED for ever (P0, 2026-10-30).

PostgresSubscriptionService.release() returns WITHOUT releasing when provider_exposure() sees an attempt with
authorized cost and no metered cost -- correct while the build may still be calling the provider, wrong once the
build is over: nothing came back to it, so a cancelled build kept its whole reservation (credits and provider
budget) for ever, although v28_build_cancel tells the customer only used work is charged.

Once the build or modification is TERMINAL, its provider-call attempts decide (under the reservation lock):
  * every attempt finished (outcome ok/error) and nothing was metered      -> RELEASE (counters restored)
  * every attempt finished, every completed call metered, total > 0          -> RELEASE_METERED: credits back, the
                                                                                metered total kept on record
                                                                                (subscription_store.release_failed)
  * an attempt still 'unknown', or a completed call with no metered cost    -> HOLD (real, unknown liability)
A READY build is never touched (its settlement is the build's own). Internal-QA reservations release without
touching customer counters, exactly as release() does.

B2 (founder 2026-11-03, BILLING-FAIL-001): the reconciler only ever sees TERMINAL work that did not deliver, so it no
longer SETTLEs anything. Before, a stuck reservation of a failed build with metered cost was SETTLED here while the
worker's own path (resolve_billing -> release_failed, #214) RELEASED the same case: two paths, one case. The settle
path is deleted; both now go through release_failed (one idempotent credit_ledger row per build).

    python -m omni_prod.reservation_reconciler            # dry run: what each RESERVED terminal row would get
    python -m omni_prod.reservation_reconciler --apply    # resolve them
The janitor (omni_prod.maintenance) runs it on every pass.
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal

TERMINAL_BUILD = ('failed', 'cancelled')
TERMINAL_MODIFICATION = ('FAILED', 'CANCELLED', 'REJECTED', 'CONFLICT')
MIN_AGE_MINUTES = 10
# An attempt is written 'unknown' BEFORE the provider request and completed after it. A worker killed in between leaves it
# 'unknown' for ever (2026-11-16: bld_426addd3, bld_0e142230, 18 days RESERVED, so the nightly self-test's money guard failed
# every night). A TERMINAL build whose unknown attempt is older than this has no live call behind it: the call is charged its
# authorized worst case (the same stand-in as a price-unknown call) instead of holding the reservation for ever.
UNKNOWN_ATTEMPT_STALE_HOURS = 24


def candidates(cur, *, older_than_minutes: int = MIN_AGE_MINUTES, limit: int = 50) -> list[str]:
    cur.execute(
        "SELECT cr.build_id FROM credit_reservations cr WHERE cr.status = 'RESERVED' "
        "AND cr.created_at < now() - make_interval(mins => %s) AND ("
        "  EXISTS (SELECT 1 FROM build_jobs b WHERE b.id = cr.build_id AND b.status = ANY(%s))"
        "  OR EXISTS (SELECT 1 FROM modification_requests m WHERE m.id = cr.build_id AND m.status = ANY(%s))"
        ") ORDER BY cr.created_at LIMIT %s",
        (int(older_than_minutes), list(TERMINAL_BUILD), list(TERMINAL_MODIFICATION), int(limit)))
    return [r[0] for r in cur.fetchall()]


def is_terminal(cur, build_id: str) -> bool:
    cur.execute("SELECT EXISTS (SELECT 1 FROM build_jobs WHERE id = %s AND status = ANY(%s)) "
                "OR EXISTS (SELECT 1 FROM modification_requests WHERE id = %s AND status = ANY(%s))",
                (build_id, list(TERMINAL_BUILD), build_id, list(TERMINAL_MODIFICATION)))
    return bool(cur.fetchone()[0])


def verdict(cur, build_id: str) -> tuple[str, Decimal, str]:
    """('release'|'release_metered'|'hold', metered_total, reason) from the build's provider-call attempts."""
    return classify(cur, build_id)[:3]


def classify(cur, build_id: str) -> tuple[str, Decimal, str, bool]:
    """verdict() plus whether any of the total is a worst-case charge (a price-unknown stand-in or a call left unknown over
    UNKNOWN_ATTEMPT_STALE_HOURS) rather than a metered cost. Review of #645 (B1): such a total is an authorization, not a
    measurement, so the caller must not record it as the provider's ACTUAL."""
    from .attempt_ledger import price_unknown
    cur.execute("SELECT outcome, metered_cost_usd, selection_reason, authorized_cost_usd, "
                "created_at < now() - make_interval(hours => %s) AS stale FROM task_attempts "
                "WHERE build_id = %s AND kind = 'provider_call'", (UNKNOWN_ATTEMPT_STALE_HOURS, build_id))
    rows = [tuple(r) + (None,) * (5 - len(r)) for r in cur.fetchall()]
    if any(not stale for o, m, why, a, stale in rows if o == 'unknown'):
        return 'hold', Decimal('0'), 'a provider call has outcome unknown', False
    unknown_stale = [(o, m, why, a) for o, m, why, a, stale in rows if o == 'unknown' and stale]
    rows = [r[:4] for r in rows if r[0] != 'unknown']
    # Money review S2 (2026-11-26): a completed call whose PRICE is known to be missing is not unknown liability --
    # it is charged its authorized stand-in worst case (the same amount settlement charges) instead of holding for ever.
    stand_in = [(o, m, why, a) for o, m, why, a in rows if o == 'ok' and m is None and price_unknown(why)]
    if any(outcome == 'ok' and metered is None and not price_unknown(why) for outcome, metered, why, _ in rows):
        return 'hold', Decimal('0'), 'a completed provider call has no metered cost', False
    total = sum((Decimal(str(m)) for _, m, _, _ in rows if m is not None), Decimal('0'))
    total += sum((Decimal(str(a or 0)) for *_, a in stand_in), Decimal('0'))
    total += sum((Decimal(str(a or 0)) for *_, a in unknown_stale), Decimal('0'))
    if total > 0:
        return 'release_metered', total, (f'{len(rows)} finished call(s), metered {total}'
                                          + (f' (of it {len(stand_in)} price-unknown call(s) at the stand-in)'
                                             if stand_in else '')
                                          + (f' (of it {len(unknown_stale)} call(s) left unknown over {UNKNOWN_ATTEMPT_STALE_HOURS}h '
                                             f'at their authorized worst case)' if unknown_stale else '')
                                          ), bool(stand_in or unknown_stale)
    return 'release', total, f'{len(rows)} finished call(s), nothing metered', False


def reconcile(subscriptions, pool, *, apply: bool, older_than_minutes: int = MIN_AGE_MINUTES,
              limit: int = 50) -> list[dict]:
    with pool.connection() as conn:
        with conn.cursor() as cur:
            ids = candidates(cur, older_than_minutes=older_than_minutes, limit=limit)
    out = []
    for build_id in ids:
        if apply:
            out.append(subscriptions.reconcile_terminal_reservation(build_id=build_id))
        else:
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    action, total, reason = verdict(cur, build_id)
            out.append({'build_id': build_id, 'action': action, 'metered_usd': str(total), 'reason': reason,
                        'applied': False})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--apply', action='store_true', help='resolve the reservations (default: dry run)')
    parser.add_argument('--older-than', type=int, default=MIN_AGE_MINUTES)
    parser.add_argument('--limit', type=int, default=50)
    args = parser.parse_args(argv)
    from .investor_app import _v28, _v28_pool
    if _v28_pool is None:
        print('reservation_reconciler requires OMNI_CREATOR_PERSISTENCE=postgres', file=sys.stderr)
        return 2
    results = reconcile(_v28.subscriptions, _v28_pool, apply=args.apply, older_than_minutes=args.older_than,
                        limit=args.limit)
    for r in results:
        print(json.dumps(r, default=str), flush=True)
    print(f'reservation_reconciler: {len(results)} terminal RESERVED row(s), apply={args.apply}', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
