"""The owner's button end to end (2026-12-28), at phone width in a real Chromium: the served app and its workspace, PostgreSQL,
the real queue and preview-host worker, a PRIVATE preview behind the real router, and the product module itself
(owner_access.py) running as the preview's user. Both sites are served over TLS on their own host names, so the browser's
cookie, SameSite, popup and form-action rules are the real ones.

Needs M4D2_DATABASE_URL (migrated), OMNI_TEST_REDIS_URL and Chromium; run this file alone, it imports the served app. Runs in
browser-python's `owner-access` job, where a skip fails."""
from __future__ import annotations

import hashlib
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')
REDIS_URL = os.environ.get('OMNI_TEST_REDIS_URL', '')


def _skip_reason() -> str | None:
    if not DATABASE_URL or not REDIS_URL:
        return 'needs M4D2_DATABASE_URL (migrated) and OMNI_TEST_REDIS_URL'
    try:
        import playwright  # noqa: F401
    except ImportError:          # pragma: no cover - v24-ci installs no Python playwright; browser-python does
        return 'Python playwright is required'
    if 'omni_prod.investor_app' in sys.modules:
        return 'omni_prod.investor_app was imported by another test in this process: run this file alone'
    return None


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))

PLATFORM = 'https://platform.148ai.test'
SUFFIX = '10-0-0-1.sslip.test'         # another site than the platform's, as in production (148ailabs.com, sslip.io)
HOST = f'owner-e2e-{uuid.uuid4().hex[:8]}'
SHOT = os.environ.get('OMNI_SHOT_DIR')
ENV = {'VERCEL_ENV': 'production', 'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': DATABASE_URL,
       'OMNI_SECRET_KEY': 'owner-e2e-' + uuid.uuid4().hex + uuid.uuid4().hex, 'OMNI_ALLOWED_ORIGINS': PLATFORM,
       'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.' + SUFFIX, 'OMNI_REDIS_URL': REDIS_URL,
       'OMNI_OWNER_ACCESS': 'owner'}

# The product: the module, and the two lines the module asks of it.
PRODUCT = '''import os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from owner_access import OwnerAccess

access = OwnerAccess(os.path.join(os.environ["DATA_DIR"], "owner-access"), lang="he")


class Product(BaseHTTPRequestHandler):
    def do_GET(self):
        if access.handle(self):
            return
        body = b"<h1>the site</h1>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not access.handle(self):
            self.send_error(404)


server = ThreadingHTTPServer(("127.0.0.1", 0), Product)
print(server.server_address[1], flush=True)
server.serve_forever()
'''

if _SKIP is None:
    for name in ('OMNI_ENV', 'OMNI_GENERATED_APP_TOKEN_SECRET', 'OMNI_S3_ENDPOINT', 'OMNI_S3_BUCKET'):
        os.environ.pop(name, None)
    os.environ.update(ENV)
    import uvicorn
    from playwright.sync_api import sync_playwright

    import app as served
    from omni_prod import investor_app as IA
    from omni_prod import preview_inspector, preview_router, pricing
    from omni_prod.memory_adapters import MemoryArtifactStore
    from omni_prod.preview_access import COOKIE, PreviewAccess
    from omni_prod.preview_repository import PostgresPreviewRepository
    from omni_prod.preview_runtime import PREVIEW_UID, DockerPreviewProvider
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


class TLSServer(ThreadingHTTPServer):
    def __init__(self, handler, context):
        super().__init__(('127.0.0.1', 0), handler)
        self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)

    def handle_error(self, request, client_address):   # a browser closing an idle connection
        pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture(scope='module')
def site():
    """The hosts: the platform, the preview host's worker, and one TLS certificate for both sites."""
    tmp = Path(tempfile.mkdtemp(prefix='owner-e2e-'))
    tmp.chmod(0o755)                                   # the preview's user walks into it to its data and its code
    cert, key = tmp / 'cert.pem', tmp / 'key.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=platform.148ai.test',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    port = _free_port()
    platform = uvicorn.Server(uvicorn.Config(served.app, host='127.0.0.1', port=port, ssl_certfile=str(cert),
                                             ssl_keyfile=str(key), log_level='warning'))
    threading.Thread(target=platform.run, daemon=True).start()
    data_root = tmp / 'data'
    data_root.mkdir()
    data_root.chmod(0o755)
    code = tmp / 'product'
    code.mkdir()
    code.chmod(0o755)
    shutil.copy(ROOT / 'omni_prod' / 'owner_access' / 'owner_access.py', code / 'owner_access.py')
    (code / 'app.py').write_text(PRODUCT)
    for f in code.iterdir():
        f.chmod(0o644)
    env = {**os.environ, **ENV, 'OMNI_WORKER_QUEUES': f'omni-preview-host-{HOST}', 'OMNI_PREVIEW_RUNTIME_HOST': HOST,
           'OMNI_PREVIEW_DATA_ROOT': str(data_root), 'PYTHONPATH': str(ROOT)}
    log = tmp / 'worker.log'
    with log.open('w') as out:
        worker = subprocess.Popen([sys.executable, '-m', 'omni_prod.worker'], cwd=ROOT, env=env, stdout=out, stderr=out)
    deadline = time.monotonic() + 40
    while ('Listening on' not in log.read_text() or not platform.started) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert 'Listening on' in log.read_text() and platform.started, log.read_text()[-3000:]
    yield {'context': context, 'platform_port': port, 'data_root': data_root, 'code': code}
    worker.terminate()
    platform.should_exit = True
    worker.wait(timeout=30)


class Preview:
    """One running PRIVATE preview of the project: a product process as the preview's user, seeded as the worker seeds it."""

    def __init__(self, site, key, version):
        data = DockerPreviewProvider(workspace=None, data_root=str(site['data_root'])).ensure_data_dir(key)
        user = {'user': PREVIEW_UID, 'group': PREVIEW_UID, 'extra_groups': []} if os.geteuid() == 0 else {}
        self.process = subprocess.Popen([sys.executable, str(site['code'] / 'app.py')], cwd=site['code'], text=True,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        env={'DATA_DIR': data, 'PATH': os.environ['PATH'], 'PYTHONDONTWRITEBYTECODE': '1'},
                                        **user)
        port = int(self.process.stdout.readline())
        self.port = port
        self.data = Path(data)
        self.id = f'prv_{uuid.uuid4().hex}'
        self.url = f'https://{self.id.replace("_", "-")}.{SUFFIX}'
        repo = PostgresPreviewRepository(IA._v28_pool)
        repo.create(self.id, key, version, ttl_seconds=3600)
        assert repo.record_runtime(self.id, container_id='c-' + self.id, runtime_host=HOST, host_port=port,
                                   workdir='/tmp/none', data_storage='persistent')
        assert repo.mark_running(self.id, url=self.url)


def _router(site, make):
    server = TLSServer(make(preview_router.RouteTable(PostgresPreviewRepository(IA._v28_pool).get_route, HOST), SUFFIX,
                            access=PreviewAccess(IA._v28_pool)), site['context'])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Phone:
    """A phone-size touch browser, signed in to the workspace with a project that holds the module."""

    def __init__(self, pw, site, router, monkeypatch):
        exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
        self.browser = pw.chromium.launch(
            args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--no-proxy-server',
                  f'--host-resolver-rules=MAP platform.148ai.test 127.0.0.1:{site["platform_port"]}, '
                  f'MAP *.{SUFFIX} 127.0.0.1:{router.server_address[1]}'],
            env={k: v for k, v in os.environ.items() if 'proxy' not in k.lower()},
            **({'executable_path': exe} if exe else {}))
        self.context = self.browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True,
                                                ignore_https_errors=True)
        self.context.set_default_timeout(15_000)
        self.context.add_init_script("try { localStorage.setItem('148ai_lang', 'he'); } catch (e) {}")
        self.page = self.context.new_page()
        self.page.goto(PLATFORM + '/')
        email, password = f'o-{uuid.uuid4().hex[:10]}@owner.example', 'P1!' + uuid.uuid4().hex
        made = self.page.evaluate("""async ([email, password]) => {
            const post = (path, body) => fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                       body: JSON.stringify(body) }).then(r => r.json());
            const reg = await post('/api/v28/auth/register', { email, password });
            const project = await post('/api/v28/projects', { title: 'Clinic', goal: 'bookings' });
            return { user: reg.user.id, token: reg.token, project: project.id };
        }""", [email, password])
        monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', made['user'])
        self.project = made['project']
        _, self.key = IA._v28.resolve_project_key(token=made['token'], project_id=self.project)
        files = {'app.py': '# product\n', 'owner_access.py': '# module\n'}
        self.version = IA._v28.engine.workspace.commit(project_id=self.key, repository=files, message='first').id

    def press(self, preview):
        """Opens the preview in the workspace as the workspace does, and taps the button. Returns the new tab."""
        page = self.page
        page.goto(f'{PLATFORM}/#project={self.project}')
        page.reload()
        page.wait_for_function('(id) => typeof S === "object" && S.signedIn && S.me && S.projectId === id', arg=self.project)
        page.evaluate("(id) => { S.previewId = id; VE.setPane('preview'); pollPreview(); }", preview.id)
        button = page.locator('#ownerEntryBtn')
        button.wait_for()
        with self.context.expect_page() as opened:
            button.tap()
        return opened.value


@pytest.fixture
def pw():
    with sync_playwright() as playwright:
        yield playwright


def test_one_tap_signs_the_owner_into_his_private_preview_and_again_after_a_restart(site, pw, monkeypatch):
    router = _router(site, preview_inspector.make_inspecting_handler)
    phone = Phone(pw, site, router, monkeypatch)
    first = Preview(site, phone.key, phone.version)
    tab = phone.press(first)
    tab.wait_for_url(first.url + '/owner')                 # no link token and no ticket left in the address bar
    tab.locator('#panel').wait_for(state='attached')
    assert tab.evaluate("fetch('/owner/me').then(r => r.json()).then(u => u.role)") == 'admin'
    if SHOT:
        tab.screenshot(path=str(Path(SHOT) / 'owner-signed-in.png'))
    cookies = {c['name']: c for c in phone.context.cookies(first.url)}
    assert cookies['__Host-owner_access']['secure'] and cookies['__Host-owner_access']['sameSite'] == 'Lax'
    assert COOKIE in cookies
    # the folder is root's: the running product (the preview's user) reads the ticket and cannot add or remove one
    tickets = first.data / 'owner-access' / 'tickets'
    assert len(list(tickets.iterdir())) == 1
    if os.geteuid() == 0:
        assert (tickets.stat().st_uid, (first.data / 'owner-access' / 'access.db').stat().st_uid) == (0, PREVIEW_UID)
    tab.goto(first.url + '/')                              # the preview opens on: its cookie is in the browser
    assert tab.locator('h1').text_content() == 'the site'
    # a restart is a new preview of the same data: a new address, no cookie there; the button enters as the same owner
    first.process.kill()
    second = Preview(site, phone.key, phone.version)
    tab = phone.press(second)
    tab.wait_for_url(second.url + '/owner')
    assert tab.evaluate("fetch('/owner/me').then(r => r.json()).then(u => u.role)") == 'admin'
    second.process.kill()
    router.shutdown()
    phone.browser.close()


def test_a_claim_that_fails_leaves_no_link_token_in_the_address_bar(site, pw, monkeypatch):
    router = _router(site, preview_inspector.make_inspecting_handler)
    phone = Phone(pw, site, router, monkeypatch)
    preview = Preview(site, phone.key, phone.version)
    real = IA.owner_entry.request_ticket
    monkeypatch.setattr(IA.owner_entry, 'request_ticket', lambda *a, **k: (real(*a, **k), 'n' * 43)[1])   # no file for it
    tab = phone.press(preview)
    tab.locator('h1').wait_for()
    tab.wait_for_function('() => location.pathname === "/owner" && location.search === ""')
    assert 'לא תקף' in tab.locator('h1').text_content()
    preview.process.kill()
    router.shutdown()
    phone.browser.close()


def test_the_router_alone_leaves_the_owner_outside_his_private_preview(site, pw, monkeypatch):
    """Why the inspector sets the cookie on the claim: preview_router exchanges a link token for its cookie on GET only, so
    the module's redirect after the post arrives with neither."""
    router = _router(site, preview_router.make_handler)
    phone = Phone(pw, site, router, monkeypatch)
    preview = Preview(site, phone.key, phone.version)
    tab = phone.press(preview)
    tab.wait_for_url(preview.url + '/owner')
    assert 'התצוגה הזאת פרטית' in tab.locator('h1').text_content()
    preview.process.kill()
    router.shutdown()
    phone.browser.close()


def test_a_built_site_gets_the_module_the_button_and_shows_what_visitors_send_to_the_owner_alone(site, pw, monkeypatch, tmp_path):
    """The whole chain (2026-12-28): the owner's brief -> the approved contract keeps visitors' records private -> the build's
    placement puts owner_access.py in the generated files -> the button shows for that version -> one tap signs him in -> he
    reads what a visitor sent, and a stranger and a new account do not."""
    import json
    import urllib.error
    import urllib.request

    from omni_prod import discovery as d
    from omni_prod import product_architect as pa
    from omni_prod.owner_access import placement
    from tests.test_private_records import PRODUCT as MESSAGES
    router = _router(site, preview_inspector.make_inspecting_handler)
    phone = Phone(pw, site, router, monkeypatch)
    account = pricing.OWNER_ACCOUNT_ID                          # the phone's own user: Phone made it the owner
    brief = d.answer(d.start('Contact form for my clinic', d.RECOMMEND), {'personal_data': 'yes'})
    contract = pa.ProductArchitect(account_id=account).compile(d.build_prompt(brief)[0], project_id=phone.project,
                                                               contract_version=1)
    engine = type('Engine', (), {})()
    engine.executor = engine.repository_transform = None
    engine.architect = object()
    assert placement.install(engine, contract=contract.to_dict(), account_id=account) == 'on'
    files = engine.repository_transform({'app.py': MESSAGES.replace(
        'http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()',
        'server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)\n'
        'print(server.server_address[1], flush=True)\nserver.serve_forever()')})
    assert placement.check(files) == []
    code = Path(tempfile.mkdtemp(prefix='owner-built-'))
    code.chmod(0o755)
    for name, text in files.items():
        (code / name).write_text(text)
        (code / name).chmod(0o644)
    phone.version = IA._v28.engine.workspace.commit(project_id=phone.key, repository=files, message='built').id
    preview = Preview(dict(site, code=code), phone.key, phone.version)
    direct = f'http://127.0.0.1:{preview.port}'            # past the preview's own privacy: what the product itself answers

    def ask(method, path, body=None):
        request = urllib.request.Request(direct + path, method=method, data=json.dumps(body).encode() if body else None,
                                         headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=10) as answer:
                return answer.status, answer.read().decode()
        except urllib.error.HTTPError as no:
            return no.code, no.read().decode()
    said = 'call-me-' + uuid.uuid4().hex
    assert ask('POST', '/api/messages', {'text': said})[0] == 201
    assert ask('POST', '/api/signup', {'email': 'new@x.example', 'password': uuid.uuid4().hex})[0] == 201
    for path in ('/api/messages', '/owner/me', '/admin', '/api/messages/export'):
        status, text = ask('GET', path)
        assert said not in text and (status in (401, 404) or path == '/admin'), (path, status)
    tab = phone.press(preview)                                  # waits for #ownerEntryBtn: it shows for this version
    tab.wait_for_url(preview.url + '/owner')
    assert said in tab.evaluate("fetch('/api/messages').then(r => r.text())")
    preview.process.kill()
    router.shutdown()
    phone.browser.close()
