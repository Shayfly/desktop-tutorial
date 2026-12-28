from __future__ import annotations
import json

from .evidence_json import dumps_evidence, dumps_evidence_for_terminal_state
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from .models import BuildStatus

# A queued job older than this is abandoned: the janitor re-sends only younger ones (maintenance.queued_too_long) and
# nothing ends it afterwards.
ABANDONED_AFTER = timedelta(hours=6)


class StaleWorker(BaseException):
    """S4.2 (re-review of 73ed4b7): this worker claimed the build in an earlier recovery epoch; the janitor has given it
    to another worker. Raised by the heartbeat, the billing and the attempt ledger when the epoch no longer matches.
    A BaseException on purpose: no `except Exception` on the way may turn it into a failed build, a settlement or a
    transition -- the run stops where it is (worker_tasks.execute_live_build_job logs STALE_WORKER_STOPPED)."""


@dataclass
class BuildJobDetails:
    build_id: str
    status: str
    phase: str
    message: str | None
    error_message: str | None
    repair_rounds: int
    result_version_id: str | None
    artifact_key: str | None
    # M1 blocker resolution: surfaced so API clients can see *which* gate
    # failed (verification / quality / security / rights) and the gate
    # evidence, not just a bare FAILED. Defaulted -> existing constructors
    # keep working.
    error_code: str | None = None
    evidence: dict | None = None


# Live log wording for the phases the worker reports (customer language).
PHASE_LABELS = {
    'PLANNING': 'בודק את התוכנית והחוזה שאושרו',
    'INFRASTRUCTURE': 'מכין את התשתית של המוצר',
    'ASSETS': 'מכין תמונות ונכסים',
    'GENERATING': 'מתחיל לכתוב את הקוד, להריץ בדיקות ולתקן',
    'VERIFYING': 'מריץ בדיקות איכות, אבטחה וזכויות',
}


# Migration 048 (the owner 2026-11-26, "לא ידועה במיגרציה"): transition(ai_cost_usd=UNKNOWN_COST) writes NULL --
# the model cost of a build with an unpriced call is unknown, never 0.
UNKNOWN_COST = 'unknown'


class PostgresBuildRepository:
    def __init__(self, database):
        # `database` may be a raw database_url string (legacy call sites) or a
        # DatabasePool instance (production_adapters.py / M1 durable pipeline).
        # `.db.transaction()` already handles both. The M1-added methods below
        # additionally accept an explicit cursor for cross-repository atomic
        # transactions and therefore require a DatabasePool specifically.
        self.database_url = database
        self.pool = database
        # S4.2: build id -> the recovery epoch (build_jobs.recovery_attempts) the worker using this repository claimed
        # it under (fence). Its transitions and heartbeats then change the row only while the epoch is unchanged.
        self._fences: dict[str, int] = {}

    def fence(self, build_id: str, epoch: int) -> None:
        """A worker that claimed `build_id` under recovery epoch `epoch` (review of 1edee7b): when the janitor gives
        the build to another worker it increments recovery_attempts, and from then on this worker's transitions and
        heartbeats change nothing -- a live old worker can no longer end, or keep alive, the continuing worker's build.
        A refused write is logged (STALE_WORKER_REFUSED)."""
        self._fences[build_id] = int(epoch)

    def fenced_epoch(self, build_id: str) -> int | None:
        """The epoch this repository's worker fenced `build_id` in (None: not fenced)."""
        return getattr(self, '_fences', {}).get(build_id)

    def _stale(self, build_id: str, what: str) -> None:
        import logging
        logging.getLogger(__name__).warning('STALE_WORKER_REFUSED build=%s epoch=%s: %s changed nothing (the build '
                                            'was given to another worker or is no longer running)', build_id,
                                            self._fences.get(build_id), what)

    # ---- legacy, self-managed-transaction API -----------------------------
    # Preserved byte-for-byte: omni_prod/acceptance_pipeline.py calls
    # self.builds.create(build_id=..., project_id=..., version_id=...) with no
    # cursor, so this signature cannot change without breaking that caller
    # (and its test coverage). The M1 patch as pasted redefined create() to
    # require a leading `cur` positional argument, which would have broken
    # acceptance_pipeline.py with `TypeError: create() missing 1 required
    # positional argument: 'cur'`. The new cursor-taking variant is added
    # below instead, under a different name (create_with_cursor).

    def create(self, *, build_id: str, project_id: str, version_id: str) -> None:
        from .db import transaction
        with transaction(self.database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO build_jobs(id, project_id, version_id, status)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (build_id, project_id, version_id, BuildStatus.QUEUED.value),
                )

    def transition(self, *, build_id: str, expected: BuildStatus, target: BuildStatus,
                   artifact_key: str | None = None,
                   error_code: str | None = None,
                   error_message: str | None = None,
                   result_version_id: str | None = None,
                   repair_rounds: int | None = None,
                   evidence_json: dict | None = None,
                   estimated_provider_cost_usd: float | None = None,
                   actual_provider_cost_usd: float | None = None,
                   ai_cost_usd=None) -> bool:
        """Extended in place (M1 Revision 2) with optional durable-evidence
        columns added by migration 013. All new parameters default to None/
        unset so existing callers (acceptance_pipeline.py) that only pass the
        original five keyword arguments are unaffected.

        The owner 2026-11-26 (cost data "from our side"): ai_cost (migration 004, never written before) is recorded
        at the source -- the measured model spend, worker_tasks.recorded_ai_cost; left as is when None, and NULL
        (unknown, migration 048) when it is UNKNOWN_COST. build_seconds is written on every terminal state, NULL for a
        build that never started."""
        from .build_state import assert_transition
        from .db import transaction
        assert_transition(expected, target)

        started_sql = "started_at = COALESCE(started_at, NOW())," if target == BuildStatus.RUNNING else ""
        finished_sql = "finished_at = NOW()," if target in {
            BuildStatus.READY, BuildStatus.FAILED, BuildStatus.CANCELLED
        } else ""
        if finished_sql:    # migration 048: NULL for a build that never started, never 0
            finished_sql += (" build_seconds = CASE WHEN started_at IS NULL THEN NULL"
                             " ELSE GREATEST(0, EXTRACT(EPOCH FROM (NOW() - started_at)))::integer END,")
        phase = target.value.upper()

        sql = f"""
            UPDATE build_jobs
            SET status = %s, phase = %s,
                {started_sql}
                {finished_sql}
                artifact_key = COALESCE(%s, artifact_key),
                error_code = %s,
                error_message = %s,
                result_version_id = COALESCE(%s, result_version_id),
                repair_rounds = COALESCE(%s, repair_rounds),
                evidence_json = COALESCE(%s::jsonb, evidence_json),
                estimated_provider_cost_usd = COALESCE(%s, estimated_provider_cost_usd),
                actual_provider_cost_usd = COALESCE(%s, actual_provider_cost_usd),
                ai_cost = CASE WHEN %s THEN NULL ELSE COALESCE(%s, ai_cost) END
            WHERE id = %s AND status = %s AND (%s::int IS NULL OR recovery_attempts = %s::int)
        """
        epoch = getattr(self, '_fences', {}).get(build_id)    # S4.2: a fenced worker writes only in its own epoch
        with transaction(self.database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (
                    target.value, phase, artifact_key, error_code, error_message,
                    result_version_id, repair_rounds,
                    dumps_evidence_for_terminal_state(evidence_json) if evidence_json is not None else None,
                    estimated_provider_cost_usd, actual_provider_cost_usd,
                    ai_cost_usd == UNKNOWN_COST, None if ai_cost_usd == UNKNOWN_COST else ai_cost_usd,
                    build_id, expected.value, epoch, epoch
                ))
                moved = cur.rowcount == 1
        if not moved and epoch is not None:
            self._stale(build_id, f'the transition {expected.value} -> {target.value}')
        return moved

    def get_status(self, build_id: str) -> BuildStatus | None:
        from .db import transaction
        with transaction(self.database_url) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status FROM build_jobs WHERE id = %s", (build_id,))
                row = cur.fetchone()
                return BuildStatus(row[0]) if row else None

    # ---- M1 Revision 2: durable async pipeline additions -------------------
    # These participate in a caller-managed transaction (a single
    # `with pool.connection() as conn: with conn.transaction(): with
    # conn.cursor() as cur:` block in investor_app.py) so that the credit
    # reservation, build request, build job and outbox row commit atomically.

    def claim_contract_build(self, cur, *, internal_project_id: str, build_contract_id: str):
        """One build per approved contract revision (directive 2026-10-09 §5:
        "a double click does not create two builds"). Takes a transaction-scoped
        lock on (project, contract) and returns the existing queued/running/ready
        build as (build_id, status), or None when a new build may be created.
        A failed or cancelled build does not block a deliberate retry. Call it
        first inside the caller's reservation transaction: a concurrent request
        waits on the lock and then sees the committed build."""
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 148))",
                    (f'build-approval:{internal_project_id}:{build_contract_id}',))
        cur.execute(
            """
            SELECT bj.id, bj.status
            FROM build_requests br JOIN build_jobs bj ON bj.id = br.build_id
            WHERE br.internal_project_id = %s AND br.build_contract_id = %s
              AND bj.status IN ('queued', 'running', 'ready')
            ORDER BY bj.created_at DESC
            LIMIT 1
            """,
            (internal_project_id, build_contract_id),
        )
        row = cur.fetchone()
        return (row[0], row[1]) if row else None

    def resume_checkpoint(self, cur, *, build_id: str, user_id: str, internal_project_id: str,
                          public_project_id: str, build_contract_id: str, contract_fingerprint: str) -> dict:
        """Return the trusted checkpoint of a build that failed or that its owner stopped, only for the same account, project and approved contract."""
        cur.execute(
            """
            SELECT br.build_contract_id, bc.contract_fingerprint, bj.status, bj.evidence_json->'checkpoint', bj.error_code
            FROM build_requests br
            JOIN build_jobs bj ON bj.id = br.build_id AND bj.project_id = br.internal_project_id
            LEFT JOIN m5_build_contracts bc ON bc.id = br.build_contract_id
            WHERE br.build_id = %s AND br.user_id = %s AND br.internal_project_id = %s
              AND br.public_project_id = %s
            FOR UPDATE OF bj
            """,
            (build_id, user_id, internal_project_id, public_project_id),
        )
        row = cur.fetchone()
        if not row or row[0] != build_contract_id or row[1] != contract_fingerprint:
            raise ValueError('saved build is not bound to this account, project and approved contract')
        from .build_checkpoint import can_continue, pictures_only, usable
        if not can_continue(row[2], row[4]):
            raise ValueError('only a build that failed or that its owner stopped can be continued')
        ok, reason = usable(row[3])
        if not ok and not pictures_only(row[3]):
            raise ValueError(f'saved checkpoint is not usable: {reason}')
        return row[3]

    def claim_build_request_idempotency(self, cur, *, account_id: str, internal_project_id: str,
                                       idempotency_key: str, request_fingerprint: str,
                                       quote_fingerprint: str, quote_fingerprint_version: int,
                                       build_id: str) -> tuple[bool, tuple[str, str] | None]:
        """Atomically bind a caller key and immutable request/quote fingerprints to a build.

        The FK is deferred because the request and job rows are inserted later in
        this same transaction. A conflicting concurrent insert waits for the
        winner, then reads its committed build instead of reserving a second one.
        """
        from .idempotency import validate_key
        validate_key(idempotency_key)
        cur.execute(
            """
            INSERT INTO build_request_idempotency(
                account_id, internal_project_id, idempotency_key,
                request_fingerprint, quote_fingerprint, quote_fingerprint_version, build_id
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (account_id, internal_project_id, idempotency_key) DO NOTHING
            """,
            (account_id, internal_project_id, idempotency_key,
             request_fingerprint, quote_fingerprint, quote_fingerprint_version, build_id),
        )
        if cur.rowcount == 1:
            return True, None

        cur.execute(
            """
            SELECT idem.request_fingerprint, idem.quote_fingerprint,
                   idem.quote_fingerprint_version, idem.build_id, job.status
            FROM build_request_idempotency AS idem
            JOIN build_requests AS request ON request.build_id = idem.build_id
            JOIN build_jobs AS job ON job.id = idem.build_id
            WHERE idem.account_id = %s AND idem.internal_project_id = %s
              AND idem.idempotency_key = %s
            FOR UPDATE OF idem
            """,
            (account_id, internal_project_id, idempotency_key),
        )
        row = cur.fetchone()
        if row is None:
            raise RuntimeError('idempotency key conflict did not resolve to a durable build')
        if (row[0] != request_fingerprint or row[1] != quote_fingerprint
                or row[2] != quote_fingerprint_version):
            raise ValueError('idempotency key reused with different request or quote')
        return False, (row[3], row[4])

    def create_request(self, cur, *, build_id: str, user_id: str, internal_project_id: str, prompt: str,
                        target_markets: tuple, branding_visible: bool | None, white_label_name: str | None,
                        rights_evidence: list, public_project_id: str | None = None,
                        build_contract_id: str | None = None) -> None:
        # public_project_id (migration 015): the worker's branding/provenance
        # step embeds the user-facing project id, which the internal tenant
        # key does not reveal. Optional keyword -> old call sites unaffected.
        cur.execute(
            "INSERT INTO build_requests(build_id, user_id, internal_project_id, prompt, target_markets, branding_visible, white_label_name, rights_evidence, public_project_id, build_contract_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)",
            (build_id, user_id, internal_project_id, prompt, json.dumps(list(target_markets)), branding_visible, white_label_name, json.dumps(rights_evidence), public_project_id, build_contract_id)
        )

    def get_request(self, build_id: str) -> dict:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT br.user_id, br.internal_project_id, br.prompt, br.target_markets,
                           br.branding_visible, br.white_label_name, br.rights_evidence, br.public_project_id,
                           br.build_contract_id, bc.contract_json, bc.contract_fingerprint,
                           cr.estimated_provider_cost_usd, bj.evidence_json
                    FROM build_requests br
                    LEFT JOIN m5_build_contracts bc ON bc.id = br.build_contract_id
                    JOIN credit_reservations cr ON cr.build_id = br.build_id
                    JOIN build_jobs bj ON bj.id = br.build_id
                    WHERE br.build_id = %s
                    """,
                    (build_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise KeyError("Build request not found")
                # New Task-5 query shape contains the immutable contract
                # identity/json/fingerprint before economics columns. Keep the
                # legacy 10-column decoder for reviewer/test adapters and rows
                # produced by older compatibility shims.
                if len(row) >= 13:
                    build_contract_id, contract_json, contract_fingerprint = row[8], row[9], row[10]
                    authorized_provider_cost_usd, initial_evidence = row[11], row[12] or {}
                else:
                    build_contract_id, contract_json, contract_fingerprint = None, None, None
                    authorized_provider_cost_usd, initial_evidence = row[8], row[9] or {}
                if isinstance(contract_json, str):
                    contract_json = json.loads(contract_json)
                if isinstance(initial_evidence, str):
                    initial_evidence = json.loads(initial_evidence)
                return {
                    "user_id": row[0], "internal_project_id": row[1], "prompt": row[2],
                    "target_markets": tuple(row[3]), "branding_visible": row[4],
                    "white_label_name": row[5], "rights_evidence": row[6],
                    "public_project_id": row[7],
                    "build_contract_id": build_contract_id,
                    "build_contract": contract_json,
                    "build_contract_fingerprint": contract_fingerprint,
                    "build_contract_binding": "BOUND" if build_contract_id else "LEGACY_UNBOUND",
                    "authorized_provider_cost_usd": authorized_provider_cost_usd,
                    "economics_quote": dict(initial_evidence.get("economics_quote") or {}),
                }

    def create_with_cursor(
        self, cur, *, build_id: str, project_id: str, version_id: str,
        evidence_json: dict | None = None, estimated_provider_cost_usd=None,
    ) -> None:
        """Create a durable job inside the caller's transaction.

        M5 may attach conservative pre-execution economics evidence here so the
        worker can load exactly the authorization that was committed with the
        reservation rather than recomputing it from mutable environment values.
        """
        cur.execute(
            """
            INSERT INTO build_jobs(
                id, project_id, version_id, status, phase, evidence_json, estimated_provider_cost_usd
            ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
            """,
            (
                build_id, project_id, version_id, BuildStatus.QUEUED.value, 'QUEUED',
                dumps_evidence(evidence_json) if evidence_json is not None else None,
                estimated_provider_cost_usd,
            ),
        )

    def create_outbox(self, cur, *, build_id: str) -> None:
        cur.execute("INSERT INTO build_outbox(build_id) VALUES (%s)", (build_id,))

    def mark_outbox_enqueued(self, build_id: str) -> None:
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("UPDATE build_outbox SET enqueued_at = now() WHERE build_id = %s", (build_id,))

    def dispatch_pending_outbox(self, enqueue, *, older_than_seconds: int = 30, limit: int = 100) -> list[str]:
        """Transactional-outbox relay (M1 blocker resolution).

        The API commits reservation + request + job + outbox row atomically,
        *then* enqueues to Redis. If Redis is down at that moment the build is
        durably accepted but was never dispatched, and before this method
        nothing ever retried it: the credits stayed RESERVED and the job sat
        at QUEUED forever. This re-dispatches such rows, one per transaction,
        with FOR UPDATE SKIP LOCKED so concurrent relays never double-claim a
        row. `older_than_seconds` leaves rows the API is still in the middle
        of enqueueing alone. Duplicate delivery (enqueue succeeded, commit
        failed) is safe: the worker's QUEUED->RUNNING transition is
        conditional, so a second delivery is a no-op."""
        dispatched: list[str] = []
        for _ in range(max(0, int(limit))):
            with self.pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT build_id FROM build_outbox
                            WHERE enqueued_at IS NULL
                              AND created_at < now() - make_interval(secs => %s)
                            ORDER BY id
                            LIMIT 1
                            FOR UPDATE SKIP LOCKED
                            """,
                            (int(older_than_seconds),),
                        )
                        row = cur.fetchone()
                        if not row:
                            return dispatched
                        build_id = row[0]
                        enqueue(build_id)  # raises -> transaction rolls back, row stays pending
                        cur.execute("UPDATE build_outbox SET enqueued_at = now() WHERE build_id = %s", (build_id,))
            dispatched.append(build_id)
        return dispatched

    def update_phase(self, build_id: str, phase: str, message: str = "") -> bool:
        """Phase moves forward only while the build is RUNNING (build_state.PHASES);
        returns False (nothing written) otherwise."""
        from .build_state import phase_may_follow
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("SELECT status, phase FROM build_jobs WHERE id = %s FOR UPDATE", (build_id,))
                    row = cur.fetchone()
                    if row is None or row[0] != 'running' or not phase_may_follow(row[1], phase):
                        return False
                    cur.execute("UPDATE build_jobs SET phase = %s, message = %s WHERE id = %s", (phase, message, build_id))
                    label = PHASE_LABELS.get(phase)
                    if label:
                        cur.execute("INSERT INTO build_events(build_id, kind, message) VALUES (%s, 'phase', %s)",
                                    (build_id, label))
        return True

    # ---- directive 2026-10-09 §10/§12: stop a build, live log ---------------
    def add_event(self, build_id: str, kind: str, message: str) -> None:
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO build_events(build_id, kind, message) VALUES (%s, %s, %s)",
                                (build_id, kind, str(message)[:600]))

    def events(self, build_id: str, internal_project_id: str, *, after: int = 0, limit: int = 200) -> list[dict]:
        """Owner-scoped: the build must belong to the internal project."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM build_jobs WHERE id = %s AND project_id = %s", (build_id, internal_project_id))
                if cur.fetchone() is None:
                    raise KeyError("Job not found or access denied")
                cur.execute("""SELECT seq, at, kind, message FROM build_events
                               WHERE build_id = %s AND seq > %s ORDER BY seq LIMIT %s""",
                            (build_id, int(after), int(limit)))
                return [{'seq': r[0], 'at': r[1].isoformat() if r[1] else None, 'kind': r[2], 'message': r[3]}
                        for r in cur.fetchall()]

    def cancel_if_project_deleted(self, build_id: str) -> str | None:
        """The worker's check before the claim (project_lifecycle.cancel_if_project_deleted)."""
        from .project_lifecycle import cancel_if_project_deleted
        return cancel_if_project_deleted(self.pool, 'build', build_id)

    def request_cancel(self, build_id: str, internal_project_id: str, *, requested_by: str) -> str:
        """QUEUED -> CANCELLED at once; RUNNING -> flag the worker reads before
        its next step. Returns 'cancelled', 'cancel_requested' or the terminal
        status the build already had. Raises KeyError for a foreign build."""
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("SELECT status FROM build_jobs WHERE id = %s AND project_id = %s FOR UPDATE",
                                (build_id, internal_project_id))
                    row = cur.fetchone()
                    if row is None:
                        raise KeyError("Job not found or access denied")
                    status = row[0]
                    if status == BuildStatus.QUEUED.value:
                        cur.execute("""UPDATE build_jobs SET status = %s, phase = 'CANCELLED', finished_at = NOW(),
                                              error_code = 'cancelled_by_user', cancel_requested_at = NOW(),
                                              cancel_requested_by = %s
                                       WHERE id = %s AND status = %s""",
                                    (BuildStatus.CANCELLED.value, requested_by, build_id, BuildStatus.QUEUED.value))
                        cur.execute("INSERT INTO build_events(build_id, kind, message) VALUES (%s, 'cancel', %s)",
                                    (build_id, 'הבנייה בוטלה לפני שהתחילה. לא נוצלו קרדיטים.'))
                        return 'cancelled'
                    if status == BuildStatus.RUNNING.value:
                        cur.execute("""UPDATE build_jobs SET cancel_requested_at = COALESCE(cancel_requested_at, NOW()),
                                              cancel_requested_by = COALESCE(cancel_requested_by, %s)
                                       WHERE id = %s""", (requested_by, build_id))
                        cur.execute("INSERT INTO build_events(build_id, kind, message) VALUES (%s, 'cancel', %s)",
                                    (build_id, 'התקבלה בקשת עצירה. הבנייה תיעצר בסיום הצעד הנוכחי.'))
                        return 'cancel_requested'
                    return status

    def latest_for_project(self, internal_project_id: str) -> dict | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""SELECT id, status FROM build_jobs WHERE project_id = %s
                               ORDER BY created_at DESC LIMIT 1""", (internal_project_id,))
                row = cur.fetchone()
                return {'build_id': row[0], 'status': row[1]} if row else None

    def checkpoint(self, build_id: str) -> bool:
        """Heartbeat (crash recovery, migration 033) + stop flag in one round trip."""
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    epoch = getattr(self, '_fences', {}).get(build_id)   # S4.2: only in this worker's epoch
                    # review of #720 (B, should-fix 1): only a RUNNING build takes a heartbeat. A build the janitor
                    # already ended (worker_lost, its reservation released) must stop its worker, whatever the epoch.
                    cur.execute("UPDATE build_jobs SET heartbeat_at = now() WHERE id = %s AND status = 'running' "
                                "AND (%s::int IS NULL OR recovery_attempts = %s::int) "
                                "RETURNING cancel_requested_at IS NOT NULL", (build_id, epoch, epoch))
                    row = cur.fetchone()
        if row is None:
            # re-review of 73ed4b7: "not cancelled" would keep a stale worker spending; it is stopped instead
            self._stale(build_id, 'the heartbeat')
            raise StaleWorker(f'build {build_id}: the heartbeat of epoch {epoch} was refused')
        return bool(row[0])

    def seconds_since_first_start(self, build_id: str) -> float:
        """Seconds since the build's FIRST start, on the database clock. started_at is kept across a recovery requeue
        (transition: COALESCE(started_at, NOW())), so a recovery run reads the time its build has already used (the owner,
        2026-12-12 evening: the 90-minute ceiling is per build, "2 לכל בניה"). A build with no row or no start raises."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT GREATEST(0, EXTRACT(EPOCH FROM (now() - started_at)))::float8 FROM build_jobs "
                            "WHERE id = %s", (build_id,))
                row = cur.fetchone()
        if row is None or row[0] is None:
            raise LookupError(f'build {build_id} has no start: the time it has used is unknown')
        return float(row[0])

    def cancel_requested(self, build_id: str) -> bool:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT cancel_requested_at IS NOT NULL FROM build_jobs WHERE id = %s", (build_id,))
                row = cur.fetchone()
                return bool(row and row[0])

    def queue_ahead(self, build_id: str, internal_project_id: str, *, now: datetime | None = None) -> int | None:
        """Michael 2026-11-15 ("מקביליות -- חיווי תור"): one worker runs one job at a time from omni-builds, builds and
        modifications alike, first in first out. For a QUEUED build: how many builds and modifications that are QUEUED
        or RUNNING were created before it (a count only -- nothing of another account is shown). None when the build
        is not queued, or is itself abandoned (no position to promise). An abandoned queued job is not ahead of anyone.
        Scoped by project like get_details: a build of another project raises KeyError."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, created_at FROM build_jobs WHERE id = %s AND project_id = %s",
                            (build_id, internal_project_id))
                row = cur.fetchone()
                if not row:
                    raise KeyError("Job not found or access denied")
                if row[0] != BuildStatus.QUEUED.value:
                    return None
                cutoff = (now or datetime.now(timezone.utc)) - ABANDONED_AFTER
                if row[1] <= cutoff:
                    return None
                cur.execute("SELECT (SELECT count(*) FROM build_jobs WHERE status IN ('queued', 'running') "
                            "AND created_at < %s AND (status = 'running' OR created_at > %s) AND id <> %s) + (SELECT count(*) FROM modification_requests "
                            "WHERE status IN ('QUEUED', 'RUNNING') AND created_at < %s AND (status = 'RUNNING' OR created_at > %s))",
                            (row[1], cutoff, build_id, row[1], cutoff))
                return int(cur.fetchone()[0])

    def get_details(self, build_id: str, internal_project_id: str) -> BuildJobDetails:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, phase, message, error_message, repair_rounds, result_version_id, artifact_key, error_code, evidence_json FROM build_jobs WHERE id = %s AND project_id = %s", (build_id, internal_project_id))
                row = cur.fetchone()
                if not row: raise KeyError("Job not found or access denied")
                return BuildJobDetails(build_id=build_id, status=row[0], phase=row[1], message=row[2], error_message=row[3], repair_rounds=row[4], result_version_id=row[5], artifact_key=row[6], error_code=row[7], evidence=row[8])
