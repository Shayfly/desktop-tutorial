"""The real app over HTTP (uvicorn) for tests/chat_progress_browser.cjs (E06, 2026-12-24): a message whose reply takes seconds.

What is real: omni_prod.investor_app (index.html, app.js, app.css, the security headers, POST and GET .../conversation and
GET .../conversation/progress), the ConversationSupervisor, the interpreter of the worker route with its reservation, its wait
and its checks of the model's answer. What is a double: the model (a fixed JSON answer after MODEL_SECONDS), the reservation
rows (in memory, with the states and the idempotency of the real ones; the SQL is tests/test_chat_progress_pg.py), the message
and brief stores (memory) and the signed-in account. No provider is called and none can be.

  python tests/chat_progress_server.py     prints `READY <port>` and serves until its stdin closes
  POST /_fixture/reset?seconds=4&answer=ok|refused&history=0     a fresh project (with N earlier messages) and the next model
  GET  /_fixture/state                     reservations, model calls and stored messages
"""
import os
import socket
import sys
import threading
import time
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.getcwd())
for name in [n for n in os.environ if n.endswith(('_API_KEY', '_API_TOKEN'))]:
    os.environ.pop(name)
os.environ.update({'OMNI_ENV': 'development', 'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1', 'OMNI_INTAKE_MODEL_BUDGET_USD': '1',
                   'OMNI_INTAKE_DAILY_BUDGET_USD': '5', 'OMNI_INTAKE_WAIT_SECONDS': '8', 'OMNI_REDIS_URL': 'redis://127.0.0.1:1/0'})

import uvicorn

from omni_prod import investor_app as app
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import budget as B
from tests.test_discovery_endpoints import _MemRepo

PROJECT, ACCOUNT = 'p1', 'usr_1'
GOOD = 'נשמע מצוין, מספרה בחיפה. אילו שירותים חשוב לכם להציג באתר?'
REFUSED = 'ONLY JSON? Yes. No markdown outside JSON? Yes. Generating JSON.'      # production 2026-11-29: never a reply


class Reservations:
    """intake_reservations in memory: one row per idempotency key; the 'worker' is a thread that takes SECONDS to answer."""

    def __init__(self, seconds, answer):
        self.seconds, self.answer, self.rows, self.calls, self.lock = seconds, answer, {}, 0, threading.Lock()

    def reserve(self, **kw):
        with self.lock:
            for r in self.rows.values():
                if r.idempotency_key == kw['idempotency_key']:
                    return r
            rid = f'irs_{len(self.rows)}'
            self.rows[rid] = B.Reservation(rid, kw['idempotency_key'], kw['account_id'], kw['project_id'], kw['lane'], None,
                                           kw['quote_'].amount_usd, B.RESERVED)
            return self.rows[rid]

    def enqueue(self, rid):
        threading.Thread(target=self._work, args=(rid,), daemon=True).start()

    def _set(self, rid, state, **kw):
        import dataclasses
        self.rows[rid] = dataclasses.replace(self.rows[rid], state=state, **kw)

    def _work(self, rid):
        with self.lock:                      # the claim is atomic: a second delivery of the same id does nothing
            if self.rows[rid].state != B.RESERVED:
                return
            self._set(rid, B.EXECUTING)
            self.calls += 1
        time.sleep(self.seconds)
        raw = {'language': 'he', 'product_family': 'website', 'proposals': [], 'requirements': [], 'is_request': True,
               'reply': REFUSED if self.answer == 'refused' else GOOD}
        with self.lock:
            self._set(rid, B.SETTLED, cost_state=B.ESTIMATED, actual_usd=Decimal('0.001'), model='fixture-model',
                      result={'ok': True, 'raw': raw})

    def get(self, rid, account_id=None):
        return self.rows.get(rid)

    def mark_enqueued(self, rid):
        pass

    def release(self, rid, *, reason):
        self._set(rid, B.RELEASED, failure_reason=reason)
        return True

    def counted(self, scope, cur=None):
        return Decimal('0')

    def conversation_usage(self, scope):
        return {'turns': len(self.rows), 'settled_usd': '0', 'held_usd': '0', 'counted_usd': '0', 'unknown_calls': 0, 'open_calls': 0,
                'actual_total_usd': '0', 'input_tokens': None, 'output_tokens': None, 'calls_without_tokens': 0, 'models': [],
                'cap_turns_used': 0, 'cap_turns_in_flight': 0}


NOW = SimpleNamespace()


def reset(seconds=4.0, answer='ok', history=0):
    NOW.store, NOW.briefs, NOW.res = MemoryConversationStore(), _MemRepo(), Reservations(seconds, answer)
    for n in range(history):
        NOW.store.add_message(project_id=PROJECT, account_id=ACCOUNT, role='customer', content=f'הודעה קודמת {n + 1}')


def supervisor(key, account_id=None):
    return ConversationSupervisor(briefs=NOW.briefs, store=NOW.store, reservations=NOW.res, enqueue=NOW.res.enqueue)


def call_state(account_id, project_id, request_key):
    base = f'intake:{account_id}:{project_id}:'
    mine = [r for r in NOW.res.rows.values() if r.idempotency_key.startswith((f'{base}{request_key}:', f'{base}fw:{request_key}:'))]
    return mine[-1].state if mine else None


v28 = mock.MagicMock()
v28.resolve_project_key.return_value = (SimpleNamespace(id=ACCOUNT), PROJECT)
for name, double in {'_v28': v28, '_v28_bearer': lambda request: 'tok', '_brief_repo': lambda: NOW.briefs, '_conversation_store': lambda: NOW.store,
                     '_supervisor': supervisor, '_turn_call_state': call_state, '_rate_limiter': mock.MagicMock()}.items():
    mock.patch.object(app, name, double).start()

LOCAL = {'/api/v28/me': {'email': 'noa@example.test'}, '/api/v28/m5/status': {'blockers': []},
         '/api/v28/projects': {'projects': [{'id': PROJECT, 'title': 'המספרה'}]}}


async def served(scope, receive, send):
    """The conversation, the page and its assets are the app's own; the rest of a signed-in session is answered empty."""
    path = scope.get('path', '')
    if scope['type'] != 'http' or not path.startswith(('/api/', '/_fixture/')) or '/conversation' in path:
        return await app.app(scope, receive, send)
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    q = Request(scope, receive).query_params
    body = LOCAL.get(path, {})
    if path == '/_fixture/reset':
        reset(float(q.get('seconds', 4)), q.get('answer', 'ok'), int(q.get('history', 0)))
    if path == '/_fixture/state':
        body = {'reservations': len(NOW.res.rows), 'model_calls': NOW.res.calls,
                'messages': [[m['role'], m['content']] for m in NOW.store.messages]}
    await JSONResponse(body)(scope, receive, send)


if __name__ == '__main__':
    reset()
    sock = socket.create_server(('127.0.0.1', 0))
    server = uvicorn.Server(uvicorn.Config(served, log_level='warning'))
    threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    print(f'READY {sock.getsockname()[1]}', flush=True)
    sys.stdin.read()                         # the test closes stdin to stop the server
