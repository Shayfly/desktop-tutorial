"""Where a sent message stands while its reply is prepared (E06, 2026-12-24). Read only: it stores nothing, reserves nothing
and calls no model, so asking (or not asking) can never change the turn, its cost or an approval.

The reply itself is not streamed. The worker makes the model call and stores a finished answer, and the turn then checks that
answer, changes it and may refuse it (supervisor._led_reply, interpreter.reply_problem): there is no reply text to show before
that. What is true earlier is the STAGE, read from the rows the turn itself writes: the customer's message
(`intake_messages`) and the paid call's reservation (`intake_reservations`), both found by the turn's own request_key.
"""
from __future__ import annotations

from ..intake import budget as B

UNKNOWN, RECEIVED, QUEUED, ANSWERING, PREPARING, ANSWERED = 'unknown', 'received', 'queued', 'answering', 'preparing', 'answered'
_CALL_STAGE = {B.RESERVED: QUEUED, B.CLAIMED: QUEUED, B.EXECUTING: ANSWERING,
               B.SETTLED: PREPARING, B.UNKNOWN: PREPARING, B.RELEASED: PREPARING}


def stage(roles: set[str], call_state: str | None) -> str:
    """The stage of one turn: `roles` are the stored messages of its request_key, `call_state` is its latest reservation's."""
    if 'assistant' in roles:
        return ANSWERED
    if call_state is not None:
        return _CALL_STAGE[call_state]          # a state this table does not know raises: never a guessed stage
    return RECEIVED if 'customer' in roles else UNKNOWN


def latest_call_state(pool, *, account_id: str, project_id: str, request_key: str) -> str | None:
    """The state of the turn's latest paid call, or None. The prefixes are the keys of worker_route (the reading and its
    silent retries, `<request_key>:retryN`) and of free_writer (`fw:<request_key>:`); starts_with, so no character of the key
    is a wildcard."""
    base = f'intake:{account_id}:{project_id}:'
    with pool.connection() as conn:
        row = conn.execute('SELECT state FROM intake_reservations WHERE account_id = %s AND project_id = %s '
                           'AND (starts_with(idempotency_key, %s) OR starts_with(idempotency_key, %s)) '
                           'ORDER BY reserved_at DESC LIMIT 1',
                           (account_id, project_id, f'{base}{request_key}:', f'{base}fw:{request_key}:')).fetchone()
    return row[0] if row else None
