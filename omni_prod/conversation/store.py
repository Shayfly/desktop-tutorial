"""Durable conversation + plan storage (migration 036).

The brief (project_briefs, immutable revisions) is the source of truth for
requirements. These tables hold what happened around it:
  intake_messages   every customer/assistant turn, bound to the brief revision
                    it produced, with the interpreter used and its cost
  execution_plans   each Chief Architect plan, keyed by the brief fingerprint
Writes are idempotent per request_key (a retried send never duplicates).
"""
from __future__ import annotations

import json
import time
import uuid
from decimal import Decimal


REQUIRED_TABLES = ('intake_messages', 'execution_plans', 'provider_health')


# A stored message is the customer's whole message (interpreter.MAX_MESSAGE_CHARS, held equal by tests/test_big_spec_handoff.py).
# It was cut to 8,000 characters here, silently, so a longer brief was stored cut and then carried a second time, whole,
# into the request (supervisor._request_text) -- found 2026-11-29 by the hand-off test.
MESSAGE_CONTENT_MAX = 20000
# What the PostgreSQL column takes: CHECK (length(content) <= 20000), migration 053 (approved by the owner 2026-11-29; it
# replaced the 8,000 of migration 036). tests/test_big_spec_handoff.py holds this equal to the CHECK of the newest migration.
# A longer customer message is refused in words (supervisor._turn); a longer one that reaches add_message raises
# MessageTooLong -- it is never cut.
DB_CONTENT_MAX = 20000


class MessageTooLong(ValueError):
    """A message longer than the store keeps whole. Stores refuse it; they do not cut it."""


def _whole(content, limit):
    if len(content) > limit:
        raise MessageTooLong(f'message of {len(content)} characters exceeds the {limit} the store keeps')
    return content


class StorageNotReady(RuntimeError):
    """The database does not have the conversation tables (migration 036)."""


_READY: dict[int, bool] = {}


def schema_ready(pool) -> bool:
    """True once every Wave A table exists. Cached per pool only when True, so
    applying the migration later is picked up without a redeploy."""
    if _READY.get(id(pool)):
        return True
    with pool.connection() as conn:
        missing = [t for t in REQUIRED_TABLES
                   if conn.execute('SELECT to_regclass(%s)', (f'public.{t}',)).fetchone()[0] is None]
    if not missing:
        _READY[id(pool)] = True
    return not missing


def _gate_suffix(plan) -> str:
    """A plan made after spec approval (owner 2026-10-26) is its own row: it carries the verifier's verdict, so an
    older plan with the same graph (saved before the two gates) never stands in for it."""
    gate = plan.get('spec_gate') or {}
    if not gate:
        return ''
    return ':gate:' + str(gate.get('approved_fingerprint', ''))[:16] + (':c' if gate.get('verification', {}).get('corrected') else '')


class MemoryConversationStore:
    max_message_chars = MESSAGE_CONTENT_MAX

    def __init__(self):
        self.messages: list[dict] = []
        self.plans: dict[tuple[str, str], dict] = {}

    def add_message(self, *, project_id, account_id, role, content, brief_revision=None, interpretation=None,
                    interpreter='deterministic', cost_usd=Decimal('0'), request_key=None, cost_state=None,
                    reservation_id=None, conn=None) -> dict:
        for m in self.messages:
            if request_key and m['project_id'] == project_id and m['request_key'] == request_key and m['role'] == role:
                return m
        row = {'id': len(self.messages) + 1, 'project_id': project_id, 'account_id': account_id, 'role': role,
               'content': _whole(content, MESSAGE_CONTENT_MAX), 'brief_revision': brief_revision, 'interpretation': interpretation or {},
               'interpreter': interpreter, 'cost_usd': None if cost_usd is None else str(cost_usd),
               'request_key': request_key, 'created_at': time.time(), 'cost_state': cost_state,
               'reservation_id': reservation_id}
        self.messages.append(row)
        return row

    def messages_for(self, project_id, limit=200) -> list[dict]:
        return [m for m in self.messages if m['project_id'] == project_id][-limit:]

    def messages_before(self, project_id, before, limit) -> list[dict]:
        """Up to `limit` messages older than the id `before` (None: the latest), oldest first."""
        return [m for m in self.messages if m['project_id'] == project_id
                and (before is None or m['id'] < before)][-limit:]

    def find_reply(self, project_id, request_key):
        return next((m for m in self.messages if m['project_id'] == project_id and m['request_key'] == request_key
                     and m['role'] == 'assistant'), None)

    def turn_roles(self, project_id, request_key) -> set[str]:
        """Which messages of one turn are stored ('customer', 'assistant'): conversation/progress.py."""
        return {m['role'] for m in self.messages if m['project_id'] == project_id and m['request_key'] == request_key}

    def conversation_cost(self, project_id) -> Decimal:
        return sum((Decimal(m['cost_usd']) for m in self.messages if m['project_id'] == project_id
                    and m['cost_usd'] is not None), Decimal('0'))

    def daily_cost(self, *, now: float | None = None) -> Decimal:
        """Intake model spend across all projects in the last 24 hours."""
        since = (time.time() if now is None else now) - 86400
        return sum((Decimal(m['cost_usd']) for m in self.messages if m.get('created_at', 0) >= since
                    and m['cost_usd'] is not None), Decimal('0'))

    def save_plan(self, *, project_id, brief_revision, brief_fingerprint, plan) -> dict:
        key = (project_id, plan['graph_fingerprint'] + plan['requirements_fingerprint'] + _gate_suffix(plan))
        if key not in self.plans:
            self.plans[key] = {'id': f'pln_{uuid.uuid4().hex[:20]}', 'project_id': project_id, 'brief_revision': brief_revision,
                               'brief_fingerprint': brief_fingerprint, 'plan': plan}
        return self.plans[key]

    def plan_for(self, project_id, brief_fingerprint):
        rows = [p for (pid, _), p in self.plans.items() if pid == project_id and p['brief_fingerprint'] == brief_fingerprint]
        return rows[-1] if rows else None


class PostgresConversationStore:
    max_message_chars = DB_CONTENT_MAX

    def __init__(self, pool):
        self.pool = pool

    _MSG = 'id, project_id, account_id, role, content, brief_revision, interpretation, interpreter, cost_usd, request_key'

    def _row(self, r) -> dict:
        d = dict(zip([c.strip() for c in self._MSG.split(',')], r))
        d['cost_usd'] = None if d['cost_usd'] is None else str(d['cost_usd'])
        return d

    def add_message(self, *, project_id, account_id, role, content, brief_revision=None, interpretation=None,
                    interpreter='deterministic', cost_usd=Decimal('0'), request_key=None, cost_state=None,
                    reservation_id=None, conn=None) -> dict:
        # The reservation columns (migration 037) are written only for paid turns, which
        # cannot happen without 037; deterministic turns stay compatible with a 036 schema.
        # conn: write inside the caller's open transaction (project creation writes its flow mark that way).
        _whole(content, self.max_message_chars)        # refused before any connection is taken; never cut
        extra_cols, extra_vals = '', ()
        if cost_state is not None or reservation_id is not None:
            extra_cols, extra_vals = ', cost_state, reservation_id', (cost_state, reservation_id)
        if conn is not None:
            with conn.transaction():
                return self._insert_message(conn, project_id, account_id, role, content, brief_revision, interpretation,
                                            interpreter, cost_usd, request_key, extra_cols, extra_vals)
        with self.pool.connection() as own:
            with own.transaction():
                return self._insert_message(own, project_id, account_id, role, content, brief_revision, interpretation,
                                            interpreter, cost_usd, request_key, extra_cols, extra_vals)

    def _insert_message(self, conn, project_id, account_id, role, content, brief_revision, interpretation, interpreter,
                        cost_usd, request_key, extra_cols, extra_vals) -> dict:
        r = conn.execute(
            f'INSERT INTO intake_messages (project_id, account_id, role, content, brief_revision, interpretation, '
            f'interpreter, cost_usd, request_key{extra_cols}) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s'
            f'{", %s, %s" if extra_cols else ""}) '
            f'ON CONFLICT (project_id, request_key, role) WHERE request_key IS NOT NULL DO NOTHING RETURNING {self._MSG}',
            (project_id, account_id, role, content, brief_revision, json.dumps(interpretation or {}, default=str),
             interpreter, cost_usd, request_key) + extra_vals).fetchone()
        if r is None:
            r = conn.execute(f'SELECT {self._MSG} FROM intake_messages WHERE project_id = %s AND request_key = %s AND role = %s',
                             (project_id, request_key, role)).fetchone()
        return self._row(r)

    def messages_for(self, project_id, limit=200) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(f'SELECT {self._MSG} FROM intake_messages WHERE project_id = %s ORDER BY id DESC LIMIT %s',
                                (project_id, limit)).fetchall()
        return [self._row(r) for r in reversed(rows)]

    def messages_before(self, project_id, before, limit) -> list[dict]:
        """Up to `limit` messages older than the id `before` (None: the latest), oldest first."""
        if before is None:
            return self.messages_for(project_id, limit=limit)
        with self.pool.connection() as conn:
            rows = conn.execute(f'SELECT {self._MSG} FROM intake_messages WHERE project_id = %s AND id < %s '
                                'ORDER BY id DESC LIMIT %s', (project_id, before, limit)).fetchall()
        return [self._row(r) for r in reversed(rows)]

    def find_reply(self, project_id, request_key):
        if not request_key:
            return None
        with self.pool.connection() as conn:
            r = conn.execute(f"SELECT {self._MSG} FROM intake_messages WHERE project_id = %s AND request_key = %s AND role = 'assistant'",
                             (project_id, request_key)).fetchone()
        return self._row(r) if r else None

    def turn_roles(self, project_id, request_key) -> set[str]:
        with self.pool.connection() as conn:
            rows = conn.execute('SELECT role FROM intake_messages WHERE project_id = %s AND request_key = %s',
                                (project_id, request_key)).fetchall()
        return {r[0] for r in rows}

    def conversation_cost(self, project_id) -> Decimal:
        with self.pool.connection() as conn:
            v = conn.execute('SELECT COALESCE(sum(cost_usd), 0) FROM intake_messages WHERE project_id = %s', (project_id,)).fetchone()[0]
        return Decimal(str(v))

    def daily_cost(self, *, now: float | None = None) -> Decimal:
        """Intake model spend across all projects in the last 24 hours."""
        with self.pool.connection() as conn:
            v = conn.execute("SELECT COALESCE(sum(cost_usd), 0) FROM intake_messages "
                             "WHERE created_at >= now() - interval '24 hours'").fetchone()[0]
        return Decimal(str(v))

    def save_plan(self, *, project_id, brief_revision, brief_fingerprint, plan) -> dict:
        fp = plan['graph_fingerprint'][:32] + plan['requirements_fingerprint'][:32] + _gate_suffix(plan)
        pid = f'pln_{uuid.uuid4().hex[:20]}'
        with self.pool.connection() as conn:
            with conn.transaction():
                r = conn.execute(
                    'INSERT INTO execution_plans (id, project_id, brief_revision, brief_fingerprint, plan_schema, fingerprint, plan) '
                    'VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb) ON CONFLICT (project_id, fingerprint) DO NOTHING RETURNING id',
                    (pid, project_id, brief_revision, brief_fingerprint, plan['schema'], fp, json.dumps(plan, default=str))).fetchone()
                if r is None:
                    pid = conn.execute('SELECT id FROM execution_plans WHERE project_id = %s AND fingerprint = %s',
                                       (project_id, fp)).fetchone()[0]
        return {'id': pid, 'project_id': project_id, 'brief_revision': brief_revision, 'brief_fingerprint': brief_fingerprint,
                'plan': plan}

    def plan_for(self, project_id, brief_fingerprint):
        with self.pool.connection() as conn:
            r = conn.execute('SELECT id, brief_revision, plan FROM execution_plans WHERE project_id = %s AND brief_fingerprint = %s '
                             'ORDER BY created_at DESC LIMIT 1', (project_id, brief_fingerprint)).fetchone()
        return None if r is None else {'id': r[0], 'project_id': project_id, 'brief_revision': r[1],
                                       'brief_fingerprint': brief_fingerprint, 'plan': r[2]}


# The owner, 2026-11-26 (WAREHOUSE 136, option a): the conversation showed only its last 100 messages, and nothing
# could reach the ones before -- a limit that is not money. The history is paged by a cursor: each page carries
# `before` (the oldest message id it read) and `has_older`; GET .../conversation/messages?before=<id> gives the
# page before it. HISTORY_PAGE is the size of one page, not a limit on what can be read. Recorded and returned by the
# API; the screen loads older pages once the apps bundle calls the route.
HISTORY_PAGE = 100


def history_page(store, project_id, *, before=None, limit=HISTORY_PAGE, shape=lambda m: m) -> dict:
    """{'messages': [shape(m) ...] oldest first, 'has_older': bool, 'before': the cursor for the page before, or
    None}. The flow mark (interpretation.system) is not a message: it is read past and not shown, so a page may show
    fewer than `limit` messages but never hides one."""
    if not isinstance(limit, int) or not 1 <= limit <= HISTORY_PAGE:
        raise ValueError(f'limit must be 1..{HISTORY_PAGE}, not {limit!r}')
    if before is not None and (not isinstance(before, int) or before < 1):
        raise ValueError(f'before must be a message id, not {before!r}')
    rows = store.messages_before(project_id, before, limit + 1)       # one more: are there older ones?
    has_older = len(rows) > limit
    rows = rows[-limit:]
    return {'messages': [shape(m) for m in rows if not (m.get('interpretation') or {}).get('system')],
            'has_older': has_older, 'before': rows[0]['id'] if rows and has_older else None}

