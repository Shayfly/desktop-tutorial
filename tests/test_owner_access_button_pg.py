"""The owner's button on the real path (2026-12-28): the served app, PostgreSQL, the real queue, the real worker process
(`python -m omni_prod.worker` on the preview host's own queue), the real preview router with its inspector, and a small
product over the real module, omni_prod/owner_access/owner_access.py.

Needs M4D2_DATABASE_URL (migrated) and OMNI_TEST_REDIS_URL; run this file alone, it imports the served app."""
from __future__ import annotations

import hashlib
import logging
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import error, request
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')
REDIS_URL = os.environ.get('OMNI_TEST_REDIS_URL', '')


def _skip_reason() -> str | None:
    if not DATABASE_URL or not REDIS_URL:
        return 'needs M4D2_DATABASE_URL (migrated) and OMNI_TEST_REDIS_URL'
    if 'omni_prod.investor_app' in sys.modules:
        return 'omni_prod.investor_app was imported by another test in this process: run this file alone'
    return None


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))

ORIGIN = 'https://testserver'
SUFFIX = 'preview.148ai.test'
HOST = f'owner-entry-{uuid.uuid4().hex[:8]}'
DATA_ROOT = tempfile.mkdtemp(prefix='owner-entry-data-')
ENV = {'VERCEL_ENV': 'production', 'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': DATABASE_URL,
       'OMNI_SECRET_KEY': 'owner-entry-' + uuid.uuid4().hex + uuid.uuid4().hex, 'OMNI_ALLOWED_ORIGINS': ORIGIN,
       'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.' + SUFFIX, 'OMNI_REDIS_URL': REDIS_URL,
       'OMNI_OWNER_ACCESS': 'owner'}

if _SKIP is None:
    for name in ('OMNI_ENV', 'OMNI_GENERATED_APP_TOKEN_SECRET', 'OMNI_S3_ENDPOINT', 'OMNI_S3_BUCKET'):
        os.environ.pop(name, None)
    os.environ.update(ENV)
    from fastapi.testclient import TestClient

    import app as served
    from omni_prod import investor_app as IA
    from omni_prod import owner_entry, preview_inspector, preview_router, pricing
    from omni_prod.memory_adapters import MemoryArtifactStore
    from omni_prod.owner_access.owner_access import OwnerAccess
    from omni_prod.preview_access import COOKIE, PreviewAccess
    from omni_prod.preview_repository import PostgresPreviewRepository
    from omni_prod.preview_runtime import project_data_dir
    from omni_prod.storage import StoredObject
    from omni_prod.workspace import PostgresProjectWorkspace

    class ExactKeyStore(MemoryArtifactStore):
        def get_bytes(self, key, *, verify=True):
            return self.objects[key]

        def put_bytes(self, key, data):
            if self.objects.get(key) != bytes(data):
                super().put_bytes(key, data)
            return StoredObject(key=key, sha256=hashlib.sha256(bytes(data)).hexdigest(), size=len(data))

    IA._v28.engine.workspace = PostgresProjectWorkspace(IA._v28_pool, ExactKeyStore())


class Product(BaseHTTPRequestHandler):
    """A product as the module asks for it: `handle` first on every request, `user` for who is asking."""
    apps: dict = {}                      # preview port -> the module's OwnerAccess over that preview's DATA_DIR
    posts: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        access = Product.apps[self.server.server_address[1]]
        if access.handle(self):
            return
        body = (access.user(self) or {}).get('role', 'visitor').encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        Product.posts.append((self.path, self.headers.get('Cookie')))
        if not Product.apps[self.server.server_address[1]].handle(self):
            self.send_error(404)


def serve(handler):
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Owner:
    """A signed-in browser with one project, one version and one running preview, seeded as the worker seeds them."""

    def __init__(self, *, module=True, storage='persistent'):
        self.browser = TestClient(served.app, base_url=ORIGIN, raise_server_exceptions=False,
                                  headers={'Origin': ORIGIN, 'Sec-Fetch-Site': 'same-origin'})
        email, password = f'o-{uuid.uuid4().hex[:10]}@owner.example', 'P1!' + uuid.uuid4().hex
        reg = self.browser.post('/api/v28/auth/register', json={'email': email, 'password': password})
        assert reg.status_code == 200, reg.text
        self.id, self.token = reg.json()['user']['id'], reg.json()['token']
        project = self.browser.post('/api/v28/projects', json={'title': 'Clinic', 'goal': 'bookings'})
        assert project.status_code == 200, project.text
        self.project = project.json()['id']
        _, self.key = IA._v28.resolve_project_key(token=self.token, project_id=self.project)
        files = {'app.py': '# product\n', **({'owner_access.py': '# module\n'} if module else {})}
        self.version = IA._v28.engine.workspace.commit(project_id=self.key, repository=files, message='first').id
        self.app = serve(Product)
        port = self.app.server_address[1]
        self.data = project_data_dir(DATA_ROOT, self.key)
        os.makedirs(self.data)
        Product.apps[port] = OwnerAccess(os.path.join(self.data, 'owner-access'))
        self.preview = f'prv_{uuid.uuid4().hex}'
        self.host = self.preview.replace('_', '-') + '.' + SUFFIX
        repo = PostgresPreviewRepository(IA._v28_pool)
        repo.create(self.preview, self.key, self.version, ttl_seconds=3600)
        assert repo.record_runtime(self.preview, container_id='c-' + self.preview, runtime_host=HOST, host_port=port,
                                   workdir='/tmp/none', data_storage=storage)
        assert repo.mark_running(self.preview, url=f'https://{self.host}')
        self.url = f'/api/v28/projects/{self.project}/previews/{self.preview}/owner-entry'

    def tickets(self):
        folder = Path(self.data) / 'owner-access' / 'tickets'
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


@pytest.fixture(scope='module')
def worker():
    """The preview host's worker, as docker-compose runs it, on this test's host queue."""
    env = {**os.environ, **ENV, 'OMNI_WORKER_QUEUES': f'omni-preview-host-{HOST}', 'OMNI_PREVIEW_RUNTIME_HOST': HOST,
           'OMNI_PREVIEW_DATA_ROOT': DATA_ROOT, 'PYTHONPATH': str(ROOT)}
    log = tempfile.NamedTemporaryFile('w+', prefix='owner-entry-worker-', delete=False)
    process = subprocess.Popen([sys.executable, '-m', 'omni_prod.worker'], cwd=ROOT, env=env, stdout=log, stderr=log)
    deadline = time.monotonic() + 40
    while 'Listening on' not in Path(log.name).read_text() and time.monotonic() < deadline:
        time.sleep(0.2)
    assert 'Listening on' in Path(log.name).read_text(), Path(log.name).read_text()[-3000:]
    yield log.name
    process.terminate()
    process.wait(timeout=30)


@pytest.fixture
def owner(monkeypatch):
    who = Owner()
    monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', who.id)
    return who


def _send(port, host, method, path, body=None, headers=None):
    class NoRedirect(request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    req = request.Request(f'http://127.0.0.1:{port}{path}', data=body, method=method,
                          headers={'Host': host, **(headers or {})})
    try:
        with request.build_opener(NoRedirect).open(req, timeout=10) as r:
            return r.status, r.headers, r.read().decode()
    except error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


def test_the_owner_gets_in_and_the_ticket_is_nowhere_but_the_answer(owner, worker, caplog):
    caplog.set_level(logging.DEBUG)
    offered = owner.browser.get(owner.url)
    assert offered.json() == {'available': True}
    answered = owner.browser.post(owner.url)
    assert answered.status_code == 200, answered.text
    assert answered.headers['cache-control'] == 'no-store'
    ticket, claim = answered.json()['ticket'], answered.json()['claim_url']
    assert sorted(answered.json()) == ['claim_url', 'ticket'] and ticket not in claim
    assert claim.startswith(f'https://{owner.host}/owner/claim?__148ai_access=')
    assert owner.tickets() == [hashlib.sha256(ticket.encode()).hexdigest() + '.json']
    # nowhere else: not in the queue, not in a log of the API or the worker, not in a file name or content
    from omni_prod.queueing import redis_connection
    redis = redis_connection(REDIS_URL)
    queued = redis_values(redis)
    assert hashlib.sha256(ticket.encode()).hexdigest().encode() in queued      # the job IS there, and holds the hash
    assert ticket.encode() not in queued
    assert ticket not in caplog.text + Path(worker).read_text()

    # the browser posts the form to claim_url through the real router: in, with the preview's cookie for the pages after
    router = serve(preview_inspector.make_inspecting_handler(
        preview_router.RouteTable(PostgresPreviewRepository(IA._v28_pool).get_route, HOST), SUFFIX,
        access=PreviewAccess(IA._v28_pool)))
    port, parts = router.server_address[1], urlsplit(claim)
    status, headers, _ = _send(port, owner.host, 'POST', parts.path + '?' + parts.query, f'ticket={ticket}'.encode(),
                               {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'null'})
    assert (status, headers['Location']) == (303, '/owner')
    cookies = headers.get_all('Set-Cookie')
    assert any(c.startswith(COOKIE + '=') for c in cookies) and any(c.startswith('__Host-owner_access=') for c in cookies), cookies
    assert Product.posts[-1] == ('/owner/claim', None)        # the link token never reached the product
    jar = '; '.join(c.split(';')[0] for c in cookies)
    assert _send(port, owner.host, 'GET', '/', headers={'Cookie': jar})[::2] == (200, 'admin')
    # without the link token the private preview stays shut, and a wrong token gets no cookie
    status, headers, _ = _send(port, owner.host, 'POST', '/owner/claim?__148ai_access=' + 'w' * 43, b'ticket=x')
    assert status == 401 and headers['Set-Cookie'] is None
    # only that one post: a post elsewhere with the token sets no preview cookie
    status, headers, _ = _send(port, owner.host, 'POST', '/owner/other?' + parts.query, b'ticket=x',
                               {'Content-Type': 'application/x-www-form-urlencoded'})
    assert not any(c.startswith(COOKIE + '=') for c in headers.get_all('Set-Cookie') or [])


def _raw(port, host, method, target, body=b'') -> bytes:
    """The answer's bytes as they were sent: a header smuggled into them shows here."""
    head = (f'{method} {target} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\nContent-Length: {len(body)}\r\n'
            'Content-Type: application/x-www-form-urlencoded\r\n\r\n').encode('latin-1')
    with socket.create_connection(('127.0.0.1', port), timeout=20) as sock:
        sock.sendall(head + body)
        answer = b''
        while True:
            piece = sock.recv(65536)
            if not piece:
                return answer
            answer += piece


def _router():
    return serve(preview_inspector.make_inspecting_handler(
        preview_router.RouteTable(PostgresPreviewRepository(IA._v28_pool).get_route, HOST), SUFFIX,
        access=PreviewAccess(IA._v28_pool)))


HOSTILE = ('%0d%0aX-Injected:%201', 'a' * 30 + '%0d', 'a' * 30 + '%0aX-Injected:%201', 'a' * 30 + '%00', 'a' * 30 + '%C3%A9',
           'a' * 129, 'short', 'a' * 30 + ';%20Domain=evil', 'a' * 43 + '&__148ai_access=%0d%0aX-Injected:%201')


@pytest.mark.parametrize('mode', ['PRIVATE', 'PUBLIC'])
def test_a_malformed_link_token_never_reaches_a_header(owner, mode):
    PreviewAccess(IA._v28_pool).set_mode(owner.preview, mode)
    router = _router()
    port = router.server_address[1]
    for method in ('GET', 'HEAD', 'POST', 'PUT', 'DELETE', 'OPTIONS'):
        for path in ('/', '/owner/claim'):
            for token in HOSTILE:
                answer = _raw(port, owner.host, method, f'{path}?__148ai_access={token}', b'ticket=x' if method == 'POST' else b'')
                head = answer.split(b'\r\n\r\n', 1)[0]
                assert head.startswith(b'HTTP/1.1 400'), (mode, method, path, token, head[:200])
                assert b'Set-Cookie' not in head and b'X-Injected' not in head and b'evil' not in head, head
    router.shutdown()


@pytest.mark.parametrize('mode', ['PRIVATE', 'PUBLIC'])
def test_the_claim_sets_the_preview_cookie_only_for_a_stored_owner_token(owner, mode):
    access = PreviewAccess(IA._v28_pool)
    access.set_mode(owner.preview, mode)
    token, _ = access.issue(owner.preview, kind='owner')
    router = _router()
    port = router.server_address[1]
    status, headers, _ = _send(port, owner.host, 'POST', f'/owner/claim?__148ai_access={token}', b'ticket=x')
    [cookie] = [c for c in headers.get_all('Set-Cookie') or [] if c.startswith(COOKIE + '=')]
    for part in (f'{COOKIE}={token};', 'Path=/;', 'HttpOnly', 'Secure', 'SameSite=None', 'Partitioned'):
        assert part in cookie, cookie
    # well formed but never issued, or a share link: no cookie, whoever may pass
    other = secrets.token_urlsafe(32)
    share, _ = access.issue(owner.preview, kind='share')
    for wrong in (other, share):
        status, headers, _ = _send(port, owner.host, 'POST', f'/owner/claim?__148ai_access={wrong}', b'ticket=x')
        assert not any(c.startswith(COOKIE + '=') for c in headers.get_all('Set-Cookie') or []), (mode, status)
    router.shutdown()


def redis_values(redis) -> bytes:
    """Every field of every job RQ keeps, the compressed ones opened."""
    out = []
    for key in redis.scan_iter('rq:*'):
        if redis.type(key) != b'hash':
            continue
        for value in redis.hgetall(key).values():
            try:
                value = zlib.decompress(value)
            except zlib.error:
                pass
            out.append(value)
    return b'\n'.join(out)


def test_another_account_gets_no_ticket_for_the_owners_preview(owner, worker, monkeypatch):
    monkeypatch.setenv('OMNI_OWNER_ACCESS', 'on')                  # open to every account: only the owner check stands
    other = Owner()
    for url, expected in ((owner.url, 403),
                          (f'/api/v28/projects/{other.project}/previews/{owner.preview}/owner-entry', 404)):
        for method in ('get', 'post'):
            answered = getattr(other.browser, method)(url)
            assert answered.status_code == expected, (method, url, answered.text)
            assert 'ticket' not in answered.json()
    assert owner.tickets() == []


def test_owner_means_the_owners_account_and_off_means_nobody(owner, worker, monkeypatch):
    customer = Owner()                                             # pricing's owner is still `owner`
    assert owner.browser.get('/api/v28/me').json().get('owner_entry') is True
    assert 'owner_entry' not in customer.browser.get('/api/v28/me').json()
    with monkeypatch.context() as m:                               # a mistyped flag never breaks sign-in
        m.setenv('OMNI_OWNER_ACCESS', 'ownr')
        mistyped = owner.browser.get('/api/v28/me')
        assert mistyped.status_code == 200 and 'owner_entry' not in mistyped.json()
    assert customer.browser.get(customer.url).json() == {'available': False}
    refused = customer.browser.post(customer.url)
    assert (refused.status_code, refused.json()['detail']['error']) == (409, 'owner_access_off')
    assert sorted(refused.json()['detail']['messages']) == ['ar', 'en', 'he']
    monkeypatch.setenv('OMNI_OWNER_ACCESS', 'off')
    assert 'owner_entry' not in owner.browser.get('/api/v28/me').json()
    assert owner.browser.get(owner.url).json() == {'available': False}
    assert owner.browser.post(owner.url).status_code == 409
    assert owner.tickets() == [] and customer.tickets() == []
    monkeypatch.setenv('OMNI_OWNER_ACCESS', 'everyone')            # a mistyped flag raises: never read as off or on
    assert owner.browser.post(owner.url).status_code == 500


def test_a_cross_site_post_with_the_cookie_is_refused(owner, worker):
    for headers in ({'Origin': 'https://evil.example', 'Sec-Fetch-Site': 'cross-site'},
                    {'Origin': f'https://{owner.host}', 'Sec-Fetch-Site': 'same-site'}):     # the product's own page
        answered = owner.browser.post(owner.url, headers=headers)
        assert answered.status_code == 403, answered.text
    assert owner.tickets() == []


@pytest.mark.parametrize('change,code', [(dict(module=False), 'owner_access_not_in_version'),
                                         (dict(storage='temporary'), 'owner_access_no_data')])
def test_a_preview_that_cannot_take_an_administrator_says_why(monkeypatch, change, code):
    who = Owner(**change)
    monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', who.id)
    answered = who.browser.post(who.url)
    assert (answered.status_code, answered.json()['detail']['error']) == (409, code)


def test_a_stopped_preview_gets_no_ticket(owner):
    PostgresPreviewRepository(IA._v28_pool).request_stop(owner.preview, owner.key)
    assert owner.browser.get(owner.url).json() == {'available': False}
    answered = owner.browser.post(owner.url)
    assert (answered.status_code, answered.json()['detail']['error']) == (409, 'preview_not_running')


def test_a_worker_without_the_task_is_an_error_not_a_ticket(owner, worker, monkeypatch):
    """A rolled-back or older preview worker: its image has no such module, and RQ fails the job."""
    monkeypatch.setattr(owner_entry, 'TASK', 'omni_prod.owner_entry_of_an_older_image.write_ticket_task')
    answered = owner.browser.post(owner.url)
    assert (answered.status_code, answered.json()['detail']['error']) == (503, 'owner_access_failed'), answered.text
    assert 'ticket' not in answered.json() and owner.tickets() == []


def test_no_worker_on_the_host_answers_within_the_bound_and_leaves_no_job(owner, monkeypatch):
    with IA._v28_pool.connection() as conn:
        conn.execute('UPDATE project_previews SET runtime_host = %s WHERE id = %s', ('nobody-' + HOST, owner.preview))
    monkeypatch.setattr(owner_entry, 'WAIT_SECONDS', 8.0)
    started = time.monotonic()
    answered = owner.browser.post(owner.url)
    assert time.monotonic() - started < 12
    assert (answered.status_code, answered.json()['detail']['error']) == (503, 'owner_access_busy'), answered.text
    from omni_prod.queueing import preview_host_queue, queue
    assert queue(REDIS_URL, preview_host_queue('nobody-' + HOST)).count == 0


def test_the_route_is_rate_limited_per_account(owner, monkeypatch):
    monkeypatch.setenv('OMNI_OWNER_ACCESS', 'off')                 # every press is a quick 409; the limit counts it
    codes = [owner.browser.post(owner.url).status_code for _ in range(11)]
    assert codes == [409] * 10 + [429], codes
