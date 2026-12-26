"""E06 (2026-12-24): the stage of a message that is being answered, on the served app over REAL PostgreSQL: the real routes,
supervisor, reservation service and worker code (reservation_worker.execute_reservation). The one double is the model, a gateway
that answers when the test lets it. Run alone (investor_app reads its configuration at import). Needs M4D2_DATABASE_URL, migrated."""
from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')


def _skip_reason() -> str | None:
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate'
    if 'omni_prod.investor_app' in sys.modules:
        return 'omni_prod.investor_app was imported by another test in this process: run this file alone'
    return None


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))
ORIGIN = 'https://testserver'
SAID = 'אתר למספרה בחיפה'
WORDS = 'נשמע מצוין, מספרה בחיפה. אילו שירותים חשוב לכם להציג באתר?'

if _SKIP is None:
    for name in [n for n in os.environ if n.endswith(('_API_KEY', '_API_TOKEN'))] + ['OMNI_ENV', 'OMNI_INTAKE_PROVIDER']:
        os.environ.pop(name, None)
    os.environ.update({
        'VERCEL_ENV': 'production', 'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': DATABASE_URL,
        'OMNI_SECRET_KEY': 'chat-progress-' + 'k' * 40, 'OMNI_ALLOWED_ORIGINS': ORIGIN, 'OMNI_REDIS_URL': 'redis://127.0.0.1:1/0',
        'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1', 'OMNI_INTAKE_MODEL_BUDGET_USD': '1',
        'OMNI_INTAKE_DAILY_BUDGET_USD': '1000', 'OMNI_INTAKE_WAIT_SECONDS': '20'})
    from fastapi.testclient import TestClient

    import app as served
    from omni_prod import investor_app as IA
    from omni_prod.intake import budget as B
    from omni_prod.intake import free_writer as FW
    from omni_prod.intake import reservation_worker as RW
    from omni_prod.intake import worker_route as W


class Model:
    """The provider behind the worker's gateway: it answers when `go` is set."""

    def __init__(self):
        self.go, self.started, self.calls = threading.Event(), threading.Event(), 0
        self.recorder = SimpleNamespace(records=[])

    def complete_json(self, *, call_id, **_kw):
        self.calls += 1
        self.started.set()
        assert self.go.wait(20)
        self.recorder.records.append(SimpleNamespace(
            kind='provider_call', call_id=call_id, provider='fixture', model='fixture-model', provider_reported_cost_usd=None,
            input_tokens=10, output_tokens=10, metered_cost_usd=Decimal('0.0001'), outcome='ok', failure_reason=None, provider_request_id='r'))
        return {'language': 'he', 'product_family': 'website', 'proposals': [], 'requirements': [], 'is_request': True, 'reply': WORDS}


class Customer:
    def __init__(self):
        self.browser = TestClient(served.app, base_url=ORIGIN, raise_server_exceptions=False,
                                  headers={'Origin': ORIGIN, 'Sec-Fetch-Site': 'same-origin'})
        reg = self.browser.post('/api/v28/auth/register', json={'email': f'{uuid.uuid4().hex[:12]}@progress.example', 'password': 'Progress-123!'})
        assert reg.status_code == 200, reg.text[:300]
        made = self.browser.post('/api/v28/projects', json={'title': 'מספרה'})
        assert made.status_code == 200, made.text[:300]
        body = made.json()
        self.project = body.get('id') or body['project']['id']

    def url(self, tail=''):
        return f'/api/v28/projects/{self.project}/conversation{tail}'

    def send(self, key):
        return self.browser.post(self.url(), json={'message': SAID, 'request_key': key})

    def stage(self, key):
        r = self.browser.get(self.url('/progress'), params={'request_key': key})
        assert r.status_code == 200, r.text[:300]
        return r.json()['stage']


def rows(sql, *args):
    with IA._v28_pool.connection() as conn:
        return conn.execute(sql, args).fetchall()


@pytest.fixture
def turn(monkeypatch):
    model, held = Model(), []
    monkeypatch.setattr(W, 'rq_enqueue', lambda url: held.append)        # the queue: the test decides when the worker takes the job

    def work():
        rid = held[0]
        t = threading.Thread(target=RW.execute_reservation, args=(IA._v28_pool, rid), kwargs={'gateway_factory': lambda *_a: model}, daemon=True)
        t.start()
        return t
    yield SimpleNamespace(model=model, held=held, work=work)
    model.go.set()


def in_thread(fn, *args):
    box = {}
    t = threading.Thread(target=lambda: box.update(r=fn(*args)), daemon=True)
    t.start()
    return t, box


def until(check, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def test_each_stage_is_the_row_the_turn_wrote_and_asking_changes_nothing(turn):
    c = Customer()
    assert c.stage('k1') == 'unknown'
    t, box = in_thread(c.send, 'k1')
    assert until(lambda: turn.held)
    assert c.stage('k1') == 'queued'
    turn.work()
    assert turn.model.started.wait(10)
    before = rows('SELECT state, updated_at FROM intake_reservations WHERE project_id = %s', c.project)
    assert [c.stage('k1') for _ in range(3)] == ['answering'] * 3
    assert rows('SELECT state, updated_at FROM intake_reservations WHERE project_id = %s', c.project) == before
    # a second tab while the model answers: the customer's message, and nothing of the reply
    assert [m['role'] for m in c.browser.get(c.url()).json()['messages']] == ['customer']
    turn.model.go.set()
    t.join(20)
    assert box['r'].status_code == 200, box['r'].text[:300]
    assert c.stage('k1') == 'answered'
    assert c.stage('k') == 'unknown' and c.stage('%') == 'unknown'       # a prefix or a wildcard of the key is another key


def test_a_dropped_send_that_is_sent_again_is_one_answer_and_one_paid_call(turn):
    c = Customer()
    first, one = in_thread(c.send, 'k2')                 # its connection "drops": the server goes on, nobody reads the answer
    assert until(lambda: turn.held)
    turn.work()
    assert turn.model.started.wait(10)
    again, two = in_thread(c.send, 'k2')
    time.sleep(0.5)
    turn.model.go.set()
    first.join(20), again.join(20)
    assert two['r'].status_code == 200, two['r'].text[:300]
    assert [m['role'] for m in two['r'].json()['messages']] == ['customer', 'assistant']
    assert turn.model.calls == 1
    assert rows('SELECT count(*) FROM intake_reservations WHERE project_id = %s', c.project) == [(1,)]
    # the project's own flow mark (interpretation.system) is an assistant row that is not a reply
    assert rows("SELECT count(*) FROM intake_messages WHERE project_id = %s AND role = 'assistant' AND interpretation->>'system' IS NULL",
                c.project) == [(1,)]


def test_another_account_cannot_ask_about_a_turn():
    c, other = Customer(), Customer()
    r = other.browser.get(c.url('/progress'), params={'request_key': 'k1'})
    assert r.status_code == 403, r.text[:300]


def test_the_latest_paid_call_of_a_turn_is_the_one_shown():
    """A turn may pay more than once: the reading, its silent retry (<key>:retryN) and the free writer (fw:<key>:). The keys
    are built by the two callers' own code, the rows by the real reservation service."""
    c = Customer()
    account = rows('SELECT owner_id FROM creator_projects WHERE id = %s', c.project)[0][0]
    svc = B.ReservationService(IA._v28_pool)
    caps = B.Caps(project_usd=Decimal('1'), daily_usd=Decimal('1000'))
    quote = B.quote(system='s', user='u', max_tokens=100, task='conversation')

    def reading(request_key):
        return W.ReservedWorkerInterpreter(svc, None, account_id=account, project_id=c.project, request_key=request_key, caps=caps)._key(SAID)

    def paid(key):
        return svc.reserve(idempotency_key=key, account_id=account, project_id=c.project, quote_=quote, caps=caps, payload={})

    assert svc.release(paid(reading('k3')).id, reason='test')
    assert c.stage('k3') == 'preparing'
    paid(reading('k3:retry1'))
    assert c.stage('k3') == 'queued'
    writer = FW.ReservedFreeWriter(svc, None, account_id=account, project_id=c.project, request_key='k3', caps=caps)._key('u')
    paid(writer)
    claimed = svc.claim(rows('SELECT id FROM intake_reservations WHERE idempotency_key = %s', writer)[0][0], worker_id='test')
    assert svc.mark_executing(claimed)
    assert c.stage('k3') == 'answering'


def test_a_key_no_database_can_hold_is_refused_not_a_server_error():
    c = Customer()
    r = c.browser.get(c.url('/progress') + '?request_key=%00')
    assert r.status_code == 422, (r.status_code, r.text[:300])
    assert c.browser.get(c.url('/progress') + '?request_key=a%00b').status_code == 422
