from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from .db import DatabasePool
from .pricing import PLAN_CATALOG, PlanCode, CostClass, UsageDecision, _COST_CLASS_ESTIMATE_USD, founder_cap_exempt
from .pricing import founder_no_build_limit
from .provider_pricing import contribution_evidence
from .company_loss import BUDGET_CAPPED_SHORTFALL, record_failed_build, record_overrun


# Michael 2026-11-14 (#356): "כשל לא נספר בתקרה, עד 3 בחודש."
FREE_FAILED_BUILDS_PER_MONTH = 3

def _basis(estimated: Decimal, reported: Decimal | None, computed) -> tuple[Decimal, str]:
    """Settlement basis (Michael 2026-11-14 b1): the provider's actual; else computed_from_usage (never stored as
    actual); else -- only when nothing was measured -- the reservation, which the caller has already logged."""
    if reported is not None:
        return reported, 'ACTUAL'
    if computed is not None:
        value = Decimal(str(computed))
        if value < 0:
            raise ValueError('computed provider cost must be >= 0')
        return value, 'COMPUTED_FROM_USAGE'
    return estimated, 'CONSERVATIVE_RESERVATION'


def _capped(plan, user_id) -> bool:
    """The plan's monthly paid-provider budget applies to this account (founder exemption: pricing.founder_cap_exempt)."""
    return plan.paid_provider_budget_usd is not None and not founder_cap_exempt(user_id)


def _credit_limited(plan, user_id) -> bool:
    """The plan's monthly credits stop this account. Shai 2026-11-15 (Michael's recommendation of 00:20): the founder
    account is exempt from credits too, under the same flag (OMNI_FOUNDER_CAP_EXEMPT). Credits are still counted on the
    subscription row; the per-build $2 cap (pricing.m5_founder_build_budget) is not touched."""
    return bool(plan.included_credits) and not founder_cap_exempt(user_id)


def _class_free(user_id) -> bool:
    """The owner 2026-11-26: the plan's cost class does not stop a founder build or change request (a change request is
    reserved as STANDARD, which Free and Amateur do not include). Production 2026-11-26, read-only: the founder account
    is on Studio, which includes every class, so this changes nothing today; it keeps a plan change from stopping him.
    Every other account keeps the check. OMNI_FOUNDER_NO_BUILD_LIMIT=0 restores it for the founder too."""
    return founder_no_build_limit(user_id)


# Review of #645 (S-a): the cycle a row rolls to and the month of a reservation's created_at must come from ONE clock. The row's
# cycle used to come from the host's Python clock, a reservation's month from the database's now(): a skew at the month
# boundary made a current-month reservation look like an earlier cycle's and a release erased its meters. Both are now the
# database's, in the same statement.
# The one expression for 'the current cycle'. A test may replace the module constant with a SQL literal such as "'2026-12'" to
# stand for the database's clock (two hosts racing a rollover, a clock behind the stored cycle); nothing reads the host's clock.
_DB_CYCLE_SQL = "to_char(now() AT TIME ZONE 'UTC','YYYY-MM')"
# The database's wall clock, which a reservation's created_at may not pass (a test replaces it to stand for 'the boundary has
# been crossed while this transaction was open'; #645 S1).
_DB_WALL_CLOCK_SQL = "clock_timestamp()"


def _select_row_with_db_cycle() -> str:
    return ("SELECT plan_code,cycle,credits_used,provider_spend_usd," + _DB_CYCLE_SQL + " "
            "FROM creator_subscriptions WHERE user_id=%s")


def record_lapsed_release(cur, build_id: str) -> None:
    """Review of #645 (S-b): the release of an earlier cycle's reservation gave no credits back (that cycle's meters are gone),
    so its credit_ledger row says delta 0 under its own reason, never +credits_reserved; same idempotency key as the refund
    row of the same cycle (`failed-build-release:<id>`), which owner_costs reads as 'released' credits."""
    cur.execute("INSERT INTO credit_ledger(account_id, project_id, delta, reason, idempotency_key) "
                "SELECT account_id, project_id, 0, 'failed_build_released_lapsed_cycle', %s FROM credit_reservations "
                "WHERE build_id=%s ON CONFLICT (idempotency_key) DO NOTHING", (f'failed-build-release:{build_id}', build_id))


def reservation_in_row_cycle(cur, build_id: str, user_id: str) -> bool:
    """True when the reservation was made in the cycle the subscription row is in NOW, so its meters are still on that
    row. Review of #645 (B1): _load()/reserve() RESET credits_used and provider_spend_usd to 0 when the month changes;
    nothing carries an open reservation into the new cycle. A reservation of an earlier cycle that is released or
    settled later (the reconciler released the owner's 2026-11-16 ones in December) must therefore NOT subtract from the
    new cycle's meters -- that would erase the account's own December usage. The cycle of a reservation is derived the
    way the cycle key is (UTC calendar month, '%Y-%m') from its created_at; compared with the row's stored cycle, which
    is the row's cycle whether or not a load has rolled it yet (a not-yet-rolled row still holds the reservation's
    meters, and the next load zeroes them anyway). Takes the subscription row lock."""
    cur.execute("SELECT to_char(cr.created_at AT TIME ZONE 'UTC', 'YYYY-MM') = cs.cycle "
                "FROM credit_reservations cr, creator_subscriptions cs WHERE cr.build_id=%s AND cs.user_id=%s FOR UPDATE OF cs",
                (build_id, user_id))
    row = cur.fetchone()
    if row is None:
        # No subscription row: there are no meters to protect (the UPDATEs that follow match nothing), which is what the
        # release and settle paths did before this guard; the cycle question does not arise. Nothing is invented here.
        return True
    return bool(row[0])


def provider_exposure(cur, build_id: str) -> bool:
    """True when durable attempts contain paid or uncertain provider liability."""
    cur.execute("SELECT EXISTS (SELECT 1 FROM task_attempts WHERE build_id=%s AND kind='provider_call' "
                "AND (COALESCE(metered_cost_usd,0)>0 OR "
                "(metered_cost_usd IS NULL AND COALESCE(authorized_cost_usd,0)>0)))", (build_id,))
    return bool(cur.fetchone()[0])


def fence_build(cur, build_id: str, epoch: int | None) -> None:
    """S4.2 (re-review of 73ed4b7): a worker settles or releases a build only in the recovery epoch it claimed it in.
    The build row is locked first (FOR UPDATE: the order of the attempt ledger and of recovery -- job, then
    reservation), so the janitor cannot hand the build over between the check and the money. A stale epoch changes
    nothing and raises StaleWorker. epoch None: not fenced (every caller before S4.2)."""
    if epoch is None:
        return
    cur.execute('SELECT recovery_attempts FROM build_jobs WHERE id=%s FOR UPDATE', (build_id,))
    row = cur.fetchone()
    if row is None or int(row[0]) != int(epoch):
        import logging
        from .job_repository import StaleWorker
        logging.getLogger(__name__).warning('STALE_WORKER_REFUSED build=%s epoch=%s: the billing changed nothing (the '
                                            'build is at epoch %s)', build_id, epoch, row[0] if row else None)
        raise StaleWorker(f'build {build_id}: billing of epoch {epoch} refused (the build is at {row[0] if row else None})')


class PostgresSubscriptionService:
    """Persistent monthly plan/usage ledger for production creator accounts."""
    def __init__(self, *, pool: DatabasePool):
        self._pool = pool

    def reserved_credits(self, *, build_id: str) -> int:
        """The plan credits the reservation of `build_id` holds (what the customer is charged when it settles). A reservation
        that does not exist raises: the worker never guesses 0."""
        with self._pool.connection() as conn:
            row = conn.execute('SELECT credits_reserved FROM credit_reservations WHERE build_id=%s', (build_id,)).fetchone()
        if row is None:
            raise KeyError(f'no reservation {build_id!r}')
        return int(row[0])

    def apply_billing_entitlement(self, event) -> dict:
        """One transaction for durable deduplication, ordering and entitlement.

        Requires additive migration 039. It intentionally fails closed if the
        schema is unavailable; no fallback to process-local payment state.
        """
        code = PlanCode(event.plan)
        with self._pool.connection() as conn:
            with conn.transaction():
                self._ensure(event.user_id, conn)
                with conn.cursor() as cur:
                    cur.execute('INSERT INTO creator_billing_watermarks(account_id) VALUES (%s) '
                                'ON CONFLICT(account_id) DO NOTHING', (event.user_id,))
                    cur.execute('SELECT event_created, priority, source_id FROM creator_billing_watermarks '
                                'WHERE account_id=%s FOR UPDATE', (event.user_id,))
                    watermark = cur.fetchone()
                    latest, source = tuple(watermark[:2]), watermark[2]
                    cur.execute('SELECT fingerprint FROM creator_billing_events WHERE event_id=%s',
                                (event.event_id,))
                    previous = cur.fetchone()
                    if previous is not None:
                        if previous[0] != event.fingerprint:
                            raise ValueError('billing event id reused with different contents')
                        return {'processed': False, 'duplicate': True}
                    cur.execute('SELECT event_created, priority FROM creator_billing_events '
                                'WHERE account_id=%s AND source_id=%s '
                                'ORDER BY event_created DESC, priority DESC LIMIT 1',
                                (event.user_id, event.source_id))
                    source_latest = cur.fetchone()
                    cur.execute('INSERT INTO creator_billing_events(event_id, account_id, source_id, '
                                'event_type, event_created, priority, plan_code, fingerprint) '
                                'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                                (event.event_id, event.user_id, event.source_id, event.event_type,
                                 event.created, event.priority, code.value, event.fingerprint))
                    if source_latest is not None and event.order <= tuple(source_latest):
                        return {'processed': False, 'stale': True}
                    if event.priority and source and source != event.source_id:
                        return {'processed': False, 'source_mismatch': True}
                    if event.order <= latest:
                        return {'processed': False, 'stale': True}
                    cur.execute('UPDATE creator_subscriptions SET plan_code=%s WHERE user_id=%s',
                                (code.value, event.user_id))
                    cur.execute('UPDATE creator_billing_watermarks SET event_created=%s, priority=%s, source_id=%s '
                                'WHERE account_id=%s', (event.created, event.priority, event.source_id, event.user_id))
        return {'processed': True}

    @staticmethod
    def _cycle_now() -> str:
        # No production reader: the cycle is the database's (`_DB_CYCLE_SQL`, #645 S-a). Kept as the host's month for tests that seed rows.
        return datetime.now(timezone.utc).strftime('%Y-%m')

    def _ensure(self, user_id: str, conn) -> None:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO creator_subscriptions(user_id,plan_code,cycle,credits_used,provider_spend_usd) VALUES(%s,'free'," + _DB_CYCLE_SQL + ",0,0) ON CONFLICT(user_id) DO NOTHING",
                (user_id,),
            )

    _ROLL_ATTEMPTS = 3

    def _roll_cycle(self, cur, user_id: str, row, *, for_update: bool, current: str):
        """Bring a subscription row to the current billing cycle and return the row (plan_code, cycle, credits_used,
        provider_spend_usd) as it is COMMITTED after this call.

        Root cause fixed (review of #645): the rollover was `UPDATE ... WHERE user_id=%s`, unconditional. A reader that had
        read the old cycle could run it after another transaction had already rolled over AND charged, and zero that
        charge (a lost charge). The UPDATE now says which cycle it rolls from (`AND cycle=<the one read>`): when it
        matches nothing, somebody else rolled first, and the row is read again so the caller sees the committed state.
        The cycle only moves forward: a stored cycle later than the clock's (clock skew, a wrong host date) is never
        overwritten, and the refusal is logged as an error; billing continues in the stored cycle."""
        import logging
        cycle = str(row[1])
        current = str(current)                    # the DATABASE's cycle, read in the same statement as `row` (review of #645, S-a)
        if cycle == current:
            return row
        log = logging.getLogger(__name__)
        if cycle > current:                       # 'YYYY-MM' sorts as time does
            import json                           # F4 of #672: one structured ERROR line with a stable code (as credit_alert)
            log.error('billing_alert %s', json.dumps(
                {'alert': 'cycle_backwards_refused', 'code': 'CYCLE_BACKWARDS_REFUSED', 'user': user_id, 'stored': cycle,
                 'clock': current, 'at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                 'effect': 'the billing cycle never moves backwards; the meters are untouched and '
                 'billing continues in the stored cycle'}, sort_keys=True, ensure_ascii=False))
            return row
        for _attempt in range(self._ROLL_ATTEMPTS):
            cur.execute('UPDATE creator_subscriptions SET cycle=%s,credits_used=0,provider_spend_usd=0 '
                        'WHERE user_id=%s AND cycle=%s', (current, user_id, cycle))
            if cur.rowcount == 1:
                return (row[0], current, 0, Decimal('0'))
            cur.execute('SELECT plan_code,cycle,credits_used,provider_spend_usd FROM creator_subscriptions WHERE user_id=%s'
                        + (' FOR UPDATE' if for_update else ''), (user_id,))
            fresh = cur.fetchone()
            if not fresh:
                raise RuntimeError('subscription row missing')
            if str(fresh[1]) >= current:
                log.info('CYCLE_ROLLOVER_LOST_RACE user=%s read=%s now=%s: another transaction rolled first; the committed '
                         'row is used', user_id, cycle, str(fresh[1]))
                return fresh
            # Our UPDATE matched nothing and the committed row is still before OUR cycle. Under READ COMMITTED (the pool's
            # default) the clock is the database's now(), the START time of each transaction (#645 S-a), so this happens when two
            # transactions started on either side of a month boundary: the one that started earlier rolled the row to ITS month
            # and committed after ours read. (Under REPEATABLE READ the UPDATE raises SerializationFailure before reaching here.)
            # Roll again from the cycle that is now committed. Its charge belongs to that earlier cycle and is legitimately not
            # carried into ours. A bounded retry, then fail loudly.
            row, cycle = fresh, str(fresh[1])
        raise RuntimeError(f'subscription cycle rollover for {user_id} lost a race {self._ROLL_ATTEMPTS} times and the row '
                           f'is still at {cycle} (clock {current})')

    def _load(self, user_id: str, conn, *, for_update: bool = False):
        self._ensure(user_id, conn)
        suffix = ' FOR UPDATE' if for_update else ''
        with conn.cursor() as cur:
            cur.execute(_select_row_with_db_cycle()+suffix, (user_id,))
            row = cur.fetchone()
            if not row:
                raise RuntimeError('subscription row missing')
            row = self._roll_cycle(cur, user_id, row, for_update=for_update, current=str(row[4]))
        return PlanCode(str(row[0])), str(row[1]), int(row[2]), Decimal(str(row[3]))

    def plan_for(self, user_id: str):
        with self._pool.connection() as conn:
            with conn.transaction():
                plan, _, _, _ = self._load(user_id, conn)
        return PLAN_CATALOG[plan]

    def assign_plan(self, user_id: str, plan: str | PlanCode):
        code = plan if isinstance(plan, PlanCode) else PlanCode(plan)
        with self._pool.connection() as conn:
            with conn.transaction():
                self._ensure(user_id, conn)
                with conn.cursor() as cur:
                    # Plan metadata changes never replenish the allowance.
                    # Period renewal is separate from entitlement assignment.
                    cur.execute('UPDATE creator_subscriptions SET plan_code=%s WHERE user_id=%s',
                                (code.value, user_id))
        return PLAN_CATALOG[code]

    def snapshot(self, user_id: str) -> dict:
        with self._pool.connection() as conn:
            with conn.transaction():
                code, cycle, credits, spend = self._load(user_id, conn)
        plan = PLAN_CATALOG[code]
        return {
            'plan': plan.to_dict(), 'credits_used': credits,
            'credits_remaining': max(0, plan.included_credits - credits) if plan.included_credits else None,
            'cycle': cycle, 'provider_spend_usd': str(spend.quantize(Decimal('0.0001'))),
            'provider_budget_remaining_usd': None if plan.paid_provider_budget_usd is None else str(max(Decimal('0'), plan.paid_provider_budget_usd-spend).quantize(Decimal('0.0001'))),
        }

    def authorize(self, *, user_id: str, cost_class: str | CostClass, credits: int, category: str='new_build', estimated_provider_cost_usd: Decimal | None=None) -> UsageDecision:
        cc = cost_class if isinstance(cost_class, CostClass) else CostClass(cost_class)
        if credits < 0: raise ValueError('credits must be non-negative')
        with self._pool.connection() as conn:
            with conn.transaction():
                code, _, used, spend = self._load(user_id, conn)
        plan = PLAN_CATALOG[code]
        estimate = estimated_provider_cost_usd if estimated_provider_cost_usd is not None else _COST_CLASS_ESTIMATE_USD[cc]
        user_billable = category not in {'system_bug','missing_requirement'}
        charge = credits if user_billable else 0
        reason = 'authorized'; allowed = True
        if cc not in plan.allowed_cost_classes and not _class_free(user_id):
            allowed, reason = False, 'cost class not included in plan'
        elif _credit_limited(plan, user_id) and used + charge > plan.included_credits: allowed, reason = False, 'monthly credits exhausted'
        elif _capped(plan, user_id) and spend + estimate > plan.paid_provider_budget_usd: allowed, reason = False, 'paid-provider budget exhausted'
        return UsageDecision(
            allowed, code.value, cc.value, str(estimate.quantize(Decimal('0.0001'))), charge,
            max(0, plan.included_credits - (used + charge)) if plan.included_credits else 0,
            None if plan.paid_provider_budget_usd is None else str(max(Decimal('0'), plan.paid_provider_budget_usd-(spend+estimate)).quantize(Decimal('0.0001'))),
            reason, user_billable,
        )

    def consume(self, *, user_id: str, decision: UsageDecision, actual_provider_cost_usd: Decimal | None=None) -> dict:
        if not decision.allowed: raise PermissionError(decision.reason)
        cost = Decimal(decision.estimated_provider_cost_usd) if actual_provider_cost_usd is None else actual_provider_cost_usd
        with self._pool.connection() as conn:
            with conn.transaction():
                code, _, used, spend = self._load(user_id, conn, for_update=True)
                plan = PLAN_CATALOG[code]
                new_spend = spend + cost
                if _capped(plan, user_id) and new_spend > plan.paid_provider_budget_usd:
                    raise PermissionError('actual provider cost exceeds plan budget')
                new_credits = used + decision.credits
                if _credit_limited(plan, user_id) and new_credits > plan.included_credits:
                    raise PermissionError('monthly credits exhausted')
                with conn.cursor() as cur:
                    cur.execute('UPDATE creator_subscriptions SET credits_used=%s,provider_spend_usd=%s WHERE user_id=%s',
                                (new_credits, new_spend, user_id))
        return self.snapshot(user_id)

    # ---- M1 Revision 2: build-credit reservation lifecycle -----------------
    # Additive (reserve/settle/release do not replace authorize/consume, which
    # existing callers such as V28Platform.build() still use for the
    # deterministic zero-cost path). `reserve()` is called from inside an
    # already-open cursor/transaction supplied by the caller (investor_app.py's
    # durable-build handler) so the reservation, build_requests row, build_jobs
    # row and outbox row commit atomically.
    #
    # DEVIATION FROM THE PASTED PATCH: the pasted `reserve()` never received a
    # project_id and inserted the literal string 'UNKNOWN' into
    # credit_reservations.project_id on every call. That column is NOT NULL
    # with no default (see infra/postgres/013_durable_async_builds.sql) and
    # every real reservation needs a real project id for reporting/audit, so a
    # `project_id` parameter was added here and must be threaded through by
    # the caller. Everything else in reserve/settle/release is unchanged from
    # the pasted patch.

    def reserve(self, cur, *, build_id: str, user_id: str, project_id: str, cost_class: str | CostClass, credits: int, category: str='new_build', estimated_provider_cost_usd: Decimal | None=None, internal_qa: bool=False) -> UsageDecision:
        """Atomically reserves credits and enforces limits within a transaction.

        internal_qa=True: the caller already authorized this build against the
        internal QA budget (omni_prod.qa_budget) in the same transaction. The
        customer plan is not read or changed at all; the reservation row is
        marked funding_source='internal_qa' and records the maximum authorized
        cost for settlement and the QA caps (migration 029).
        """
        cc = cost_class if isinstance(cost_class, CostClass) else CostClass(cost_class)
        if credits < 0: raise ValueError('credits must be non-negative')

        def existing_reservation(*, expected_credits: int, estimate: Decimal, plan: str,
                                  user_billable: bool) -> UsageDecision | None:
            cur.execute(
                'SELECT account_id, project_id, credits_reserved, estimated_provider_cost_usd, status'
                + (', funding_source' if internal_qa else '')
                + ' FROM credit_reservations WHERE build_id=%s FOR UPDATE',
                (build_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            if (
                row[0] != user_id or row[1] != project_id
                or int(row[2]) != expected_credits
                or Decimal(str(row[3])) != estimate
                or (internal_qa and row[5] != 'internal_qa')
            ):
                raise ValueError('reservation id reused with different scope or reserved amount')
            active = row[4] == 'RESERVED'
            return UsageDecision(
                active, plan, cc.value, str(estimate.quantize(Decimal('0.0001'))),
                expected_credits, 0, None,
                'reservation already exists' if active else 'reservation already resolved',
                user_billable,
            )

        if internal_qa:
            estimate = Decimal(str(estimated_provider_cost_usd if estimated_provider_cost_usd is not None else Decimal('0.25')))
            if estimate < 0:
                raise ValueError('estimated provider cost must be non-negative')
            prior = existing_reservation(expected_credits=0, estimate=estimate, plan='internal_qa',
                                         user_billable=False)
            if prior is not None:
                return prior
            cur.execute(
                "INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, estimated_provider_cost_usd, status, funding_source) VALUES (%s, %s, %s, %s, %s, 'RESERVED', %s) ON CONFLICT (build_id) DO NOTHING",
                (build_id, user_id, project_id, 0, estimate, 'internal_qa'),
            )
            if cur.rowcount == 0:
                prior = existing_reservation(expected_credits=0, estimate=estimate, plan='internal_qa',
                                             user_billable=False)
                if prior is None:
                    raise RuntimeError('reservation conflict disappeared before reconciliation')
                return prior
            return UsageDecision(True, 'internal_qa', cc.value, str(estimate.quantize(Decimal('0.0001'))), 0, 0, None,
                                 'internal QA budget', False)

        # Load user sub strictly for update
        cur.execute(_select_row_with_db_cycle() + ' FOR UPDATE', (user_id,))
        row = cur.fetchone()
        if not row: raise RuntimeError('subscription row missing')

        row = self._roll_cycle(cur, user_id, row, for_update=True, current=str(row[4]))
        plan_code = row[0]
        cycle = str(row[1])
        used = int(row[2])
        spend = Decimal(str(row[3]))

        plan = PLAN_CATALOG[PlanCode(plan_code) if not isinstance(plan_code, PlanCode) else plan_code]
        estimate = estimated_provider_cost_usd if estimated_provider_cost_usd is not None else Decimal('0.25')
        estimate = Decimal(str(estimate))
        if estimate < 0:
            raise ValueError('estimated provider cost must be non-negative')
        user_billable = category not in {'system_bug','missing_requirement'}
        charge = credits if user_billable else 0

        prior = existing_reservation(expected_credits=charge, estimate=estimate, plan=plan.code.value,
                                     user_billable=user_billable)
        if prior is not None:
            return prior

        allowed, reason = True, 'authorized'
        if cc not in plan.allowed_cost_classes and not _class_free(user_id):
            allowed, reason = False, 'cost class not included in plan'
        elif _credit_limited(plan, user_id) and used + charge > plan.included_credits:
            allowed, reason = False, 'monthly credits exhausted'
        elif _capped(plan, user_id) and spend + estimate > plan.paid_provider_budget_usd:
            allowed, reason = False, 'paid-provider budget exhausted'

        decision = UsageDecision(
            allowed, plan.code.value, cc.value, str(estimate.quantize(Decimal('0.0001'))), charge,
            max(0, plan.included_credits - (used + charge)) if plan.included_credits else 0,
            None if plan.paid_provider_budget_usd is None else str(max(Decimal('0'), plan.paid_provider_budget_usd-(spend+estimate)).quantize(Decimal('0.0001'))),
            reason, user_billable,
        )

        if allowed:
            cur.execute(
                # Review of #645 (S1): now() is the transaction's START. A reserve that began before a month boundary can find the
                # row already rolled forward by another transaction, and it charges that NEW cycle's meters; created_at (DEFAULT
                # now()) would then name the OLD month and release_failed would refund nothing (a lost refund). The reservation is
                # stamped with the cycle it was actually charged to: never earlier than now(), never later than the wall clock
                # (_DB_WALL_CLOCK_SQL), so it is not a future time for the reconciler's age tests. EXCEPT when the stored cycle
                # is AHEAD of the database's clock (CYCLE_BACKWARDS_REFUSED): the stamp then falls back to the wall clock, names
                # the database's month, and release_failed refunds 0 for credits charged to the stored cycle (STATUS has the production
                # count). A full fix needs a per-reservation charged-cycle column (owner's decision).
                "INSERT INTO credit_reservations(build_id, account_id, project_id, credits_reserved, estimated_provider_cost_usd, status, created_at) "
                "VALUES (%s, %s, %s, %s, %s, 'RESERVED', GREATEST(now(), LEAST(((%s || '-01')::date::timestamp AT TIME ZONE 'UTC'), "
                + _DB_WALL_CLOCK_SQL + "))) ON CONFLICT (build_id) DO NOTHING",
                (build_id, user_id, project_id, charge, estimate, cycle)
            )
            if cur.rowcount == 1:
                cur.execute('UPDATE creator_subscriptions SET credits_used=%s, provider_spend_usd=%s WHERE user_id=%s', (used + charge, spend + estimate, user_id))
            else:
                prior = existing_reservation(expected_credits=charge, estimate=estimate, plan=plan.code.value,
                                             user_billable=user_billable)
                if prior is None:
                    raise RuntimeError('reservation conflict disappeared before reconciliation')
                return prior

        return decision

    def settle(
        self, *, build_id: str, actual_provider_cost_usd: Decimal | None = None,
        computed_provider_cost_usd: Decimal | None = None,
        revenue_usd: Decimal | None = None, infra_cost_usd: Decimal = Decimal('0'),
        payment_fee_usd: Decimal = Decimal('0'), support_allocation_usd: Decimal = Decimal('0'),
        epoch: int | None = None,
    ) -> dict | None:
        """Resolve one durable reservation without promoting estimates to actuals.

        The reservation amount remains a conservative settlement basis when the
        provider does not report an actual cost.  Contribution evidence is
        returned only when an explicit revenue basis is supplied; callers can
        persist that evidence in their durable build/deployment record.
        """
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    fence_build(cur, build_id, epoch)
                    cur.execute("SELECT account_id, status, estimated_provider_cost_usd, funding_source FROM credit_reservations WHERE build_id=%s FOR UPDATE", (build_id,))
                    row = cur.fetchone()
                    if not row:
                        return None
                    user_id, status, estimated_cost = row[0], row[1], Decimal(str(row[2]))
                    # Internal QA reservations never move customer plan counters.
                    customer_plan = row[3] != 'internal_qa'

                    if status != 'RESERVED':
                        return None

                    reported_actual = (
                        None if actual_provider_cost_usd is None
                        else Decimal(str(actual_provider_cost_usd))
                    )
                    if reported_actual is not None and reported_actual < 0:
                        raise ValueError('actual provider cost must be >= 0')

                    settlement_basis, truth = _basis(estimated_cost, reported_actual, computed_provider_cost_usd)
                    settled = settlement_basis

                    if not customer_plan:
                        # Internal QA has no customer to absorb the extra: the
                        # whole shortfall is 148AI's own loss.
                        if settlement_basis > estimated_cost:
                            record_overrun(
                                cur, source='build_reservation', idempotency_key=build_id,
                                quoted_usd=estimated_cost, actual_usd=settlement_basis,
                                cause=BUDGET_CAPPED_SHORTFALL, build_id=build_id, account_id=user_id,
                                evidence={'funding_source': 'internal_qa',
                                          'shortfall_usd': str(settlement_basis - estimated_cost)})
                    elif settlement_basis != estimated_cost and not reservation_in_row_cycle(cur, build_id, user_id):
                        # B1 of the review of #645: made in an earlier cycle, settled in this one. The earlier cycle's
                        # meters were reset by the rollover, so neither the refund nor the shortfall may touch this
                        # cycle's. The settled cost stays on the reservation row. Review of #645 (S-c): a cost ABOVE the
                        # estimate is still a company loss, recorded as the same-cycle path records it (G5): no meter can
                        # absorb it, so the whole shortfall is the loss.
                        if settlement_basis > estimated_cost:
                            record_overrun(
                                cur, source='build_reservation', idempotency_key=build_id,
                                quoted_usd=estimated_cost, actual_usd=settlement_basis,
                                cause=BUDGET_CAPPED_SHORTFALL, build_id=build_id, account_id=user_id,
                                evidence={'shortfall_usd': str(settlement_basis - estimated_cost),
                                          'charged_to_customer_usd': '0', 'lapsed_cycle': True})
                    elif settlement_basis < estimated_cost:
                        refund = estimated_cost - settlement_basis
                        cur.execute("UPDATE creator_subscriptions SET provider_spend_usd = GREATEST(0, provider_spend_usd - %s) WHERE user_id=%s", (refund, user_id))
                    elif settlement_basis > estimated_cost:
                        shortfall = settlement_basis - estimated_cost
                        cur.execute("SELECT plan_code, provider_spend_usd FROM creator_subscriptions WHERE user_id=%s FOR UPDATE", (user_id,))
                        sub_row = cur.fetchone()
                        if not sub_row:
                            raise RuntimeError('subscription row missing during settlement')
                        plan = PLAN_CATALOG[PlanCode(sub_row[0])]
                        current_spend = Decimal(str(sub_row[1]))

                        if _capped(plan, user_id):
                            budget_remaining = max(Decimal('0'), plan.paid_provider_budget_usd - current_spend)
                            charge = min(shortfall, budget_remaining)
                            settled = estimated_cost + charge
                        else:
                            charge = shortfall

                        cur.execute("UPDATE creator_subscriptions SET provider_spend_usd = provider_spend_usd + %s WHERE user_id=%s", (charge, user_id))

                        # G5: whatever of the shortfall the plan's budget could
                        # not absorb is a company loss, not a rounding error.
                        if shortfall - charge > 0:
                            record_overrun(
                                cur, source='build_reservation', idempotency_key=build_id,
                                quoted_usd=estimated_cost, actual_usd=settlement_basis,
                                cause=BUDGET_CAPPED_SHORTFALL, build_id=build_id, account_id=user_id,
                                evidence={'plan': plan.code.value, 'shortfall_usd': str(shortfall),
                                          'charged_to_customer_usd': str(charge)})

                    cur.execute("UPDATE credit_reservations SET status='SETTLED', resolved_at=now(), actual_provider_cost_usd=%s, settled_provider_cost_usd=%s WHERE build_id=%s", (reported_actual, settled, build_id))

                    result = {
                        'build_id': build_id,
                        'actual_provider_cost_usd': reported_actual,
                        'settled_provider_cost_usd': settled,
                        'provider_cost_truth': truth,
                        'gross_contribution_usd': None,
                        'contribution_margin': None,
                    }
                    if revenue_usd is not None:
                        economics = contribution_evidence(
                            revenue_usd=Decimal(str(revenue_usd)),
                            actual_provider_cost_usd=reported_actual,
                            conservative_provider_cost_usd=estimated_cost,
                            infra_cost_usd=Decimal(str(infra_cost_usd)),
                            payment_fee_usd=Decimal(str(payment_fee_usd)),
                            support_allocation_usd=Decimal(str(support_allocation_usd)),
                        )
                        result['provider_cost_truth'] = economics['provider_cost_truth'] if reported_actual is not None else truth
                        result['gross_contribution_usd'] = economics['contribution_usd']
                        result['contribution_margin'] = economics['contribution_margin']
                    return result

    def reconcile_terminal_reservation(self, *, build_id: str) -> dict:
        """P0 2026-10-30: resolve a RESERVED reservation whose build/modification is terminal (see
        omni_prod.reservation_reconciler). release() keeps funds held while any attempt shows authorized-but-unmetered
        cost; once the work is over and every call has finished, nothing more can be metered, so the hold ends:
        RELEASE when nothing was metered, RELEASE_METERED (release_failed: credits back, metered total on record)
        otherwise, HOLD while a call is still unknown. Never SETTLE: terminal work did not deliver (B2, BILLING-FAIL-001).
        Everything is re-checked under the reservation lock."""
        from .reservation_reconciler import is_terminal, classify
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("SELECT account_id, status, credits_reserved, estimated_provider_cost_usd, funding_source "
                                "FROM credit_reservations WHERE build_id=%s FOR UPDATE", (build_id,))
                    row = cur.fetchone()
                    if not row or row[1] != 'RESERVED':
                        return {'build_id': build_id, 'action': 'none', 'reason': 'not RESERVED', 'applied': False}
                    if not is_terminal(cur, build_id):
                        return {'build_id': build_id, 'action': 'hold', 'reason': 'work not terminal', 'applied': False}
                    action, total, reason, worst_case = classify(cur, build_id)
                    if action == 'release':
                        user_id, credits_reserved, estimated_cost = row[0], row[2], Decimal(str(row[3]))
                        cur.execute("UPDATE credit_reservations SET status='RELEASED', resolved_at=now() WHERE build_id=%s",
                                    (build_id,))
                        # internal QA never touched the customer plan counters; a reservation of an EARLIER cycle has no
                        # meters left to give back (B1 of the review of #645: rollover resets them).
                        if row[4] != 'internal_qa' and not reservation_in_row_cycle(cur, build_id, user_id):
                            record_lapsed_release(cur, build_id)
                        elif row[4] != 'internal_qa':
                            cur.execute("UPDATE creator_subscriptions SET credits_used = GREATEST(0, credits_used - %s), "
                                        "provider_spend_usd = GREATEST(0, provider_spend_usd - %s) WHERE user_id=%s",
                                        (credits_reserved, estimated_cost, user_id))
                        return {'build_id': build_id, 'action': 'release', 'metered_usd': str(total), 'reason': reason,
                                'applied': True}
        if action == 'release_metered':
            # Runs AFTER the lock above is released, on purpose: release_failed() takes the same row lock itself
            # (SELECT ... FOR UPDATE) and returns None unless the row is still RESERVED, so a concurrent resolution
            # between the two transactions makes this a no-op (applied=False), never a double resolution; its
            # credit_ledger row is keyed failed-build-release:<build_id> (ON CONFLICT DO NOTHING). The metered total
            # was read under the first lock; attempts of a terminal build are not written any more.
            # B1 of the review of #645: the total is not provider-reported, so it never goes in as ACTUAL: metered from usage
            # is COMPUTED_FROM_USAGE; any worst-case part (stand-in, stale unknown) makes the whole CONSERVATIVE_RESERVATION.
            released = self.release_failed(
                build_id=build_id, computed_provider_cost_usd=total,
                provider_cost_truth='CONSERVATIVE_RESERVATION' if worst_case else 'COMPUTED_FROM_USAGE')
            return {'build_id': build_id, 'action': 'release_metered', 'metered_usd': str(total), 'reason': reason,
                    'applied': released is not None}
        return {'build_id': build_id, 'action': action, 'metered_usd': str(total), 'reason': reason, 'applied': False}

    def release_failed(self, *, build_id: str, actual_provider_cost_usd: Decimal | None = None,
                       computed_provider_cost_usd: Decimal | None = None, epoch: int | None = None,
                       provider_cost_truth: str | None = None) -> dict | None:
        """A FAILED build releases its credits in full (founder 2026-11-02 20:32; DECISIONS DELIVERY-001: "a stage that
        failed is not charged"). Before this, a failed build that had made any model call was settle()d and its credits
        stayed spent -- the owner's account lost 135 credits on three failed builds.

        RELEASED, never SETTLED. The credits return to the plan; the provider cost the company really paid stays on
        record: on the reservation (actual / settled provider cost) and in the plan's provider-spend meter (the
        estimate is replaced by the cost basis, as settle() does), so a stream of failed builds cannot spend provider
        money outside the plan's budget. The refund is written to credit_ledger (one row per build, idempotent).
        B1 of the review of #645: the meters belong to the cycle the reservation was made in. A reservation of an earlier
        cycle (the reconciler releasing a November build in December) is RELEASED with its settled cost on the
        reservation row, and the plan's CURRENT meters are not touched (rollover reset the old ones; subtracting would
        erase this cycle's own usage). The cost is recorded on the reservation (settled_provider_cost_usd) and in
        company_loss_events; there is no per-cycle history table.
        `provider_cost_truth` lets a caller whose number is not provider-reported say so (the reconciler's worst-case
        charges are CONSERVATIVE_RESERVATION, never ACTUAL). Returns None when the reservation is missing or no longer
        RESERVED (nothing changes twice)."""
        if provider_cost_truth is not None and provider_cost_truth not in ('COMPUTED_FROM_USAGE', 'CONSERVATIVE_RESERVATION'):
            raise ValueError(f'unknown provider_cost_truth {provider_cost_truth!r}')
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    fence_build(cur, build_id, epoch)
                    cur.execute("SELECT account_id, status, credits_reserved, estimated_provider_cost_usd, funding_source, "
                                "project_id FROM credit_reservations WHERE build_id=%s FOR UPDATE", (build_id,))
                    row = cur.fetchone()
                    if not row or row[1] != 'RESERVED':
                        return None
                    user_id, credits_reserved, estimated = row[0], int(row[2]), Decimal(str(row[3]))
                    reported = None if actual_provider_cost_usd is None else Decimal(str(actual_provider_cost_usd))
                    if reported is not None and reported < 0:
                        raise ValueError('actual provider cost must be >= 0')
                    basis, truth = _basis(estimated, reported, computed_provider_cost_usd)
                    if provider_cost_truth is not None:
                        if reported is not None:
                            raise ValueError('provider_cost_truth is only for a cost that is not provider-reported')
                        truth = provider_cost_truth
                    cur.execute("UPDATE credit_reservations SET status='RELEASED', resolved_at=now(), "
                                "actual_provider_cost_usd=%s, settled_provider_cost_usd=%s WHERE build_id=%s",
                                (reported, basis, build_id))
                    # Warehouse 103 (owner 2026-11-15): the provider cost of a failed build is a company loss -- the
                    # customer is refunded, the provider was paid -- and it is a row in company_loss_events, not only a
                    # number on the reservation. Same transaction as the refund; nothing when the cost is zero.
                    loss = record_failed_build(cur, build_id=build_id, account_id=user_id, project_id=row[5], actual_usd=basis,
                                               funding_source=row[4], truth=truth)
                    if row[4] == 'internal_qa':          # internal QA never touched the customer plan counters
                        return {'build_id': build_id, 'action': 'released_failed', 'credits_refunded': 0,
                                'provider_cost_basis_usd': str(basis), 'funding_source': 'internal_qa',
                                'loss_recorded': loss is not None}
                    # Michael 2026-11-14 (#356): a failed build's provider cost does not count against the plan's
                    # monthly budget -- up to FREE_FAILED_BUILDS_PER_MONTH failures with a cost in the UTC calendar month
                    # (the subscription's cycle). Counted under the subscription row lock, so two failures settling at
                    # once cannot both take the last free place. The cost stays on the reservation either way.
                    # Review of #645 (N1): the month of a failure is the month its reservation was made (created_at), not
                    # the month it was released: a November build the reconciler releases in December took one of
                    # December's free places when the window was resolved_at.
                    same_cycle = reservation_in_row_cycle(cur, build_id, user_id)   # also takes the subscription row lock
                    cur.execute("SELECT COUNT(*) FROM credit_reservations WHERE account_id=%s AND build_id<>%s "
                                "AND status='RELEASED' AND settled_provider_cost_usd IS NOT NULL "
                                "AND funding_source IS DISTINCT FROM 'internal_qa' "
                                "AND created_at >= (date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')",
                                (user_id, build_id))
                    earlier = int(cur.fetchone()[0])
                    counted = earlier >= FREE_FAILED_BUILDS_PER_MONTH
                    counted = counted and same_cycle   # an earlier cycle's meters are not touched at all
                    if same_cycle:
                        cur.execute("UPDATE creator_subscriptions SET credits_used = GREATEST(0, credits_used - %s), "
                                    "provider_spend_usd = GREATEST(0, provider_spend_usd - %s + %s) WHERE user_id=%s",
                                    (credits_reserved, estimated, basis if counted else Decimal('0'), user_id))
                    if credits_reserved and not same_cycle:
                        record_lapsed_release(cur, build_id)
                    elif credits_reserved:
                        cur.execute("INSERT INTO credit_ledger(account_id, project_id, delta, reason, idempotency_key) "
                                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING",
                                    (user_id, row[5], credits_reserved, 'failed_build_released',
                                     f'failed-build-release:{build_id}'))
                    return {'build_id': build_id, 'action': 'released_failed',
                            'credits_refunded': credits_reserved if same_cycle else 0,
                            'provider_cost_basis_usd': str(basis),
                            'provider_cost_truth': truth,
                            'counted_against_plan_budget': counted,
                            'current_cycle_meters_changed': same_cycle,
                            'failed_builds_with_cost_this_month': earlier + 1,
                            'loss_recorded': loss is not None}

    def release(self, *, build_id: str, epoch: int | None = None) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    fence_build(cur, build_id, epoch)
                    cur.execute("SELECT account_id, status, credits_reserved, estimated_provider_cost_usd, funding_source FROM credit_reservations WHERE build_id=%s FOR UPDATE", (build_id,))
                    row = cur.fetchone()
                    if not row: return
                    user_id, status, credits_reserved, estimated_cost = row[0], row[1], row[2], Decimal(str(row[3]))

                    if status != 'RESERVED': return

                    # Mandatory write-ahead takes this same reservation lock.
                    # Missing/failed evidence queries raise and keep funds held.
                    if provider_exposure(cur, build_id):
                        return

                    cur.execute("UPDATE credit_reservations SET status='RELEASED', resolved_at=now() WHERE build_id=%s", (build_id,))
                    if row[4] == 'internal_qa':
                        return  # internal QA never touched the customer plan counters
                    if not reservation_in_row_cycle(cur, build_id, user_id):
                        record_lapsed_release(cur, build_id)
                        return  # an earlier cycle's meters are gone (rollover resets them): nothing to give back
                    cur.execute("UPDATE creator_subscriptions SET credits_used = GREATEST(0, credits_used - %s), provider_spend_usd = GREATEST(0, provider_spend_usd - %s) WHERE user_id=%s", (credits_reserved, estimated_cost, user_id))
