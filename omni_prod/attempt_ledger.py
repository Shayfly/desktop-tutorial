"""Attempt Ledger: immutable per-attempt execution evidence (migration 027).

Every provider call made through ``RoutedModelGateway`` and every verification
run of the build executor produces one record. Records carry the routing
decision (candidates, selected, reason), the versions that produced it
(policy, routing policy, prompt, price catalog) and the three cost layers kept
strictly apart: authorized, metered (usage x versioned catalog price) and
provider-reported. Reconciled cost is filled by a later reconciliation process.

Versions are content-addressed (short SHA-256 of the exact inputs), so two
attempts carry the same version id only if they ran under identical text and
configuration. Nothing here contains credentials.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from decimal import Decimal
import hashlib
import json
import logging
import time
import uuid
from typing import Any, Iterable

log = logging.getLogger(__name__)

VERIFICATION_CLASSES = ('PASS', 'REPAIRABLE_FAIL', 'RETRYABLE_FAIL', 'ESCALATABLE_FAIL', 'FATAL_FAIL')


class AttemptLedgerUnavailable(RuntimeError):
    """A paid operation cannot start without its durable financial evidence."""


def new_call_id() -> str:
    """A fresh id for ONE logical model call. The caller that meters a call creates it and passes the same id to the
    gateway and to the meter, so the meter never has to guess which attempts were this call's."""
    return f'call_{uuid.uuid4().hex}'


def content_version(*parts: Any) -> str:
    """Short, stable id for exact content (prompt text, catalog, policy)."""
    h = hashlib.sha256()
    for part in parts:
        h.update(json.dumps(part, sort_keys=True, default=str, separators=(',', ':')).encode('utf-8'))
        h.update(b'\x1f')
    return h.hexdigest()[:12]


PRICE_UNKNOWN_MARK = 'price unknown (authorized at the stand-in)'


def price_unknown(selection_reason) -> bool:
    """An attempt to a catalog model with no known price (routed_gateway marks it). Its metered cost is NULL; its
    authorized amount is the stand-in worst case, which settlement and the plan meter charge (money review B1)."""
    return PRICE_UNKNOWN_MARK in str(selection_reason or '')


# Prompt caching (2026-12-01), for a usage whose provider separates the cached parts of the prompt (ProviderUsage
# .cache_priced, the native Anthropic API): a token written to the 5-minute cache is billed at 1.25 x the input price
# and a token read from it at 0.1 x. 0.1 is the highest read rate Anthropic publishes; the newest models bill a read
# at less, so the metered cost is never under the bill.
CACHE_WRITE_RATE = Decimal('1.25')
CACHE_READ_RATE = Decimal('0.1')


def metered_cost(option, input_tokens: int | None, output_tokens: int | None, *, usage=None) -> Decimal | None:
    """usage x catalog price. Unknown when the provider did not report tokens. With a cache-priced `usage` (see
    CACHE_WRITE_RATE) `input_tokens` is the whole prompt, and its read and written parts are priced at their rates."""
    if option is None or input_tokens is None or output_tokens is None:
        return None
    if not getattr(option, 'price_known', True):   # the owner 2026-11-26: a model without a price -> unknown, never 0
        return None
    million = Decimal(1_000_000)
    input_units = Decimal(input_tokens)
    if usage is not None and getattr(usage, 'cache_priced', False):
        read = int(getattr(usage, 'cached_tokens', None) or 0)
        written = int(getattr(usage, 'cache_write_tokens', None) or 0)
        if read + written > input_tokens:
            raise ValueError('cache-priced usage: read + written tokens exceed the prompt')
        input_units = (Decimal(input_tokens - read - written) + CACHE_WRITE_RATE * written + CACHE_READ_RATE * read)
    return (input_units * option.input_per_million
            + Decimal(output_tokens) * option.output_per_million) / million


@dataclass
class AttemptRecord:
    task_type: str
    attempt_seq: int
    kind: str
    outcome: str
    provider: str | None = None
    model: str | None = None
    model_version: str | None = None
    provider_request_id: str | None = None
    trace_id: str | None = None
    policy_version: str | None = None
    routing_policy_version: str | None = None
    prompt_version: str | None = None
    price_catalog_version: str | None = None
    selection_reason: str | None = None
    selected_candidate: str | None = None
    candidate_set: list | None = None
    fallback_rank: int | None = None
    authorized_cost_usd: Decimal | None = None
    expected_cost_usd: Decimal | None = None
    metered_cost_usd: Decimal | None = None
    provider_reported_cost_usd: Decimal | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    latency_ms: int | None = None
    verification_class: str | None = None
    failure_reason: str | None = None
    # Build counters at the time of this attempt (migration 028), set by
    # AttemptRecorder.add(); see that method for exact definitions.
    retry_count: int | None = None
    repair_count: int | None = None
    regenerate_count: int | None = None
    escalation_count: int | None = None
    fallback_count: int | None = None
    # Not persisted: marks an attempt made by an escalation step. The current
    # pipeline has no escalation path, so this is never True yet.
    escalated: bool = False
    # Not persisted (no column, so no migration): the logical call this attempt belongs to. One call can take several
    # attempts (fallback, transient retry); a ledger that outlives one call (a build, a whole rehearsal) is priced per
    # call by summing only the attempts carrying its id (reservation_worker.meter, owner 2026-11-18).
    call_id: str | None = None
    attempt_id: str = field(default_factory=lambda: f'att_{uuid.uuid4().hex}')

    def __post_init__(self) -> None:
        if self.kind not in ('provider_call', 'verification'):
            raise ValueError('invalid attempt kind')
        if self.outcome not in ('ok', 'error', 'unknown'):
            raise ValueError('invalid attempt outcome')
        if self.verification_class is not None and self.verification_class not in VERIFICATION_CLASSES:
            raise ValueError('invalid verification class')

    def to_dict(self) -> dict:
        out = asdict(self)
        for k, v in out.items():
            if isinstance(v, Decimal):
                out[k] = str(v)
        return out


class AttemptRecorder:
    """In-process collector for one build; persisted by the worker at the end."""

    def __init__(self, *, trace_id: str | None = None):
        self.trace_id = trace_id or f'trc_{uuid.uuid4().hex}'
        self.records: list[AttemptRecord] = []

    def next_seq(self) -> int:
        return len(self.records)

    def add(self, record: AttemptRecord) -> AttemptRecord:
        """Append a record and stamp the build counters (including this record).

        * retry_count: prior attempts of the same logical call. The routed
          gateway retries a call only by falling back to the next candidate,
          so this equals the record's fallback rank; verification runs are
          never retried automatically, so it is 0 for them.
        * repair_count: first attempts of `repair` calls so far.
        * regenerate_count: first attempts of `codegen` calls beyond the first.
        * escalation_count: attempts marked `escalated` so far.
        * fallback_count: attempts with fallback rank > 0 so far.
        """
        record.trace_id = record.trace_id or self.trace_id
        self.records.append(record)
        calls = [r for r in self.records if r.kind == 'provider_call']
        first = [r for r in calls if (r.fallback_rank or 0) == 0]
        record.retry_count = (record.fallback_rank or 0) if record.kind == 'provider_call' else 0
        record.repair_count = sum(1 for r in first if r.task_type == 'repair')
        record.regenerate_count = max(0, sum(1 for r in first if r.task_type == 'codegen') - 1)
        record.escalation_count = sum(1 for r in self.records if r.escalated)
        record.fallback_count = sum(1 for r in calls if (r.fallback_rank or 0) > 0)
        return record

    def summary(self) -> dict:
        by_task: dict[str, int] = {}
        for r in self.records:
            by_task[r.task_type] = by_task.get(r.task_type, 0) + 1
        last = self.records[-1] if self.records else None
        return {
            'attempts': len(self.records),
            'by_task_type': by_task,
            'fallbacks': sum(1 for r in self.records if (r.fallback_rank or 0) > 0),
            'unknown_outcomes': sum(1 for r in self.records if r.outcome == 'unknown'),
            'repairs': last.repair_count if last else 0,
            'regenerations': last.regenerate_count if last else 0,
            'escalations': last.escalation_count if last else 0,
        }


def classify_execution(report=None, error: BaseException | None = None) -> str:
    """Map an executor result to the verification taxonomy (Operating Contract 5.2).

    Only classes the current pipeline can actually distinguish are produced:
    PASS, REPAIRABLE_FAIL (acceptance/build failures the repair loop can act on),
    RETRYABLE_FAIL (sandbox infrastructure error, not the generated code).
    """
    if error is not None:
        return 'RETRYABLE_FAIL'
    if report is not None and getattr(report, 'passed', False):
        return 'PASS'
    return 'REPAIRABLE_FAIL'


class RecordingExecutor:
    """Wraps a repository executor; records each verification run."""

    def __init__(self, inner, recorder: AttemptRecorder, *, name: str = 'sandbox'):
        self._inner = inner
        self._recorder = recorder
        self._name = name

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        started = time.monotonic()
        try:
            report = self._inner.execute(repository=repository, spec=spec)
        except Exception as exc:
            self._recorder.add(AttemptRecord(
                task_type='verification', attempt_seq=self._recorder.next_seq(), kind='verification',
                outcome='error', provider=self._name, latency_ms=int((time.monotonic() - started) * 1000),
                verification_class=classify_execution(error=exc), failure_reason=f'{type(exc).__name__}: {exc}'[:500]))
            raise
        failures = getattr(report, 'failures', []) or []
        self._recorder.add(AttemptRecord(
            task_type='verification', attempt_seq=self._recorder.next_seq(), kind='verification',
            outcome='ok', provider=self._name, latency_ms=int((time.monotonic() - started) * 1000),
            verification_class=classify_execution(report=report),
            failure_reason=(None if getattr(report, 'passed', False)
                            else '; '.join(f'{getattr(f, "acceptance_id", "?")}: {getattr(f, "message", "")}'
                                           for f in failures)[:500] or 'verification failed')))
        return report


class TaskTaggedGateway:
    """Gives an agent a gateway whose calls carry a fixed task type."""

    def __init__(self, inner, task: str):
        self._inner = inner
        self.task = task

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def _supports_task(self) -> bool:
        return getattr(self._inner, 'accepts_task_tag', False)

    def complete(self, **kwargs):
        if self._supports_task():
            kwargs['task'] = self.task
        return self._inner.complete(**kwargs)

    def complete_json(self, **kwargs):
        if self._supports_task():
            kwargs['task'] = self.task
        return self._inner.complete_json(**kwargs)


_COLUMNS = ('attempt_id', 'build_id', 'tenant_id', 'project_id', 'task_id', 'task_type', 'attempt_seq', 'kind',
            'provider', 'model', 'model_version', 'provider_request_id', 'trace_id', 'policy_version',
            'routing_policy_version', 'prompt_version', 'price_catalog_version', 'selection_reason',
            'selected_candidate', 'candidate_set', 'fallback_rank', 'reservation_id', 'authorized_cost_usd',
            'expected_cost_usd', 'metered_cost_usd', 'provider_reported_cost_usd', 'input_tokens',
            'output_tokens', 'cached_tokens', 'latency_ms', 'outcome', 'verification_class',
            'failure_reason', 'final_outcome', 'retry_count', 'repair_count', 'regenerate_count',
            'escalation_count', 'fallback_count')


_COMPLETABLE = ('model_version', 'provider_request_id', 'metered_cost_usd', 'provider_reported_cost_usd', 'input_tokens',
                'output_tokens', 'cached_tokens', 'latency_ms', 'verification_class', 'failure_reason')


def ledger_rows(records: Iterable[AttemptRecord], *, build_id: str, tenant_id: str | None,
                project_id: str | None, reservation_id: str | None, final_outcome: str | None) -> list[tuple]:
    rows = []
    for r in records:
        d = r.to_dict()
        d.update(build_id=build_id, tenant_id=tenant_id, project_id=project_id,
                 task_id=f'{build_id}:{r.task_type}', reservation_id=reservation_id,
                 final_outcome=final_outcome,
                 candidate_set=None if r.candidate_set is None else json.dumps(r.candidate_set))
        rows.append(tuple(d.get(c) for c in _COLUMNS))
    return rows


def persist_attempts(pool, records: list[AttemptRecord], *, build_id: str, tenant_id: str | None = None,
                     project_id: str | None = None, reservation_id: str | None = None,
                     final_outcome: str | None = None, require_active_reservation: bool = False,
                     epoch: int | None = None) -> int:
    """Insert records idempotently (attempt_id primary key). Returns rows offered. `epoch` (S4.2, re-review of
    73ed4b7): the recovery epoch the writing worker claimed the build in; when given, the rows are written only while
    build_jobs.recovery_attempts is still that epoch -- a stale worker's rows are refused, logged and not written, and
    StaleWorker is raised."""
    rows = ledger_rows(records, build_id=build_id, tenant_id=tenant_id, project_id=project_id,
                       reservation_id=reservation_id, final_outcome=final_outcome)
    if not rows:
        return 0
    placeholders = ','.join('%s::jsonb' if c == 'candidate_set' else '%s' for c in _COLUMNS)
    # Write-ahead ledger (issue #6 P3.3): a provider call is first written with
    # outcome 'unknown' and its authorized worst case, BEFORE the request; a later
    # write completes it. Only a still-'unknown' row may be completed, and a known
    # value is never overwritten by NULL. A row left 'unknown' after a worker
    # died is the call that was in flight: unknown cost, bounded by authorization.
    completion = ', '.join(f"{c} = CASE WHEN task_attempts.outcome = 'unknown' THEN COALESCE(EXCLUDED.{c}, task_attempts.{c}) "
                           f"ELSE task_attempts.{c} END" for c in _COMPLETABLE)
    sql = (f"INSERT INTO task_attempts ({','.join(_COLUMNS)}) VALUES ({placeholders}) "
           f"ON CONFLICT (attempt_id) DO UPDATE SET final_outcome = EXCLUDED.final_outcome, {completion}, "
           "outcome = CASE WHEN task_attempts.outcome = 'unknown' THEN EXCLUDED.outcome ELSE task_attempts.outcome END")
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                if epoch is not None:
                    # job first, as below and as recovery: the janitor cannot hand the build over mid-write
                    cur.execute('SELECT recovery_attempts FROM build_jobs WHERE id=%s FOR UPDATE', (build_id,))
                    row = cur.fetchone()
                    if row is None or int(row[0]) != int(epoch):
                        from .job_repository import StaleWorker
                        log.warning('STALE_WORKER_REFUSED build=%s epoch=%s: %d attempt row(s) not written (the build '
                                    'is at epoch %s)', build_id, epoch, len(rows), row[0] if row else None)
                        raise StaleWorker(f'build {build_id}: attempt rows of epoch {epoch} refused')
                if require_active_reservation:
                    # Same order as recovery: job first, reservation second.
                    cur.execute('SELECT status FROM build_jobs WHERE id=%s FOR UPDATE', (build_id,))
                    job = cur.fetchone()
                    if job is None or job[0] != 'running':
                        raise AttemptLedgerUnavailable('build is no longer running')
                    cur.execute('SELECT status FROM credit_reservations WHERE build_id=%s FOR UPDATE', (build_id,))
                    reservation = cur.fetchone()
                    if reservation is None or reservation[0] != 'RESERVED':
                        raise AttemptLedgerUnavailable('build reservation is no longer active')
                cur.executemany(sql, rows)
    return len(rows)
