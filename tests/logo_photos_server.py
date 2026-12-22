"""The real app, served over HTTP, for tests/logo_photos_browser.cjs (the owner, 2026-11-30: the customer sees and uses the
logo options and the Unsplash photos in the chat).

What is real: the FastAPI app (omni_prod.investor_app) -- its HTML, app.js, app.css, its security headers (the CSP the
browser enforces) and its routes for the photos and the logo, called through fastapi's TestClient with the real request
validation -- over the real discovery brief, the real photo picker, the real logo picker (sketches, vtracer, fonts, kit).
What is faked: the two outbound transports (Unsplash's API and Replicate's), the usage ledger and the artifact bucket (the
doubles of tests/test_unsplash_picker.py, tests/test_brand_logo.py and tests/test_logo_picker.py), the account/brief
store (the discovery harness), and the four routes of a signed-in session that need a database (me, projects, the
conversation, the latest build), answered here from the same brief. No paid call is made and none can be.

  python tests/logo_photos_server.py          prints one line `READY <port>` and serves until killed
  GET /_fixture/state                         what the fakes saw (counts, ASCII of every outbound body, the brief's record)
  POST /_fixture/reset                        a fresh project
  POST /_fixture/logo_get_fails?on=1|0        GET .../logo answers the route's own named 503 (a brand_logo library missing
                                              on the server, from investor_app._logo_error) until switched off
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.getcwd())
os.environ.setdefault('OMNI_ENV', 'development')
os.environ['UNSPLASH_ACCESS_KEY'] = 'FAKEKEY0123456789abcdefghijklmnopqrstu'
os.environ['REPLICATE_API_TOKEN'] = 'r8_' + 'a' * 37

from fastapi.testclient import TestClient

from omni_prod import discovery as d
from omni_prod import investor_app as app
from omni_prod import logo_picker as LP
from omni_prod.brand_logo.sketcher import build_provider
from omni_prod.providers.image_provider import MemorySubmissionJournal
from tests.test_brand_logo import ENV, FakeReplicate, Ledger
from tests.test_discovery_endpoints import _MemRepo
from tests.test_logo_picker import MemStore, translate
from tests.test_unsplash_picker import FakeUnsplash, client as unsplash_client

NAME = 'לחם הבית'
TEXT = f'אני רוצה אתר תדמית למאפיית "{NAME}" בתל אביב עם תמונה ראשית של לחם טרי ו-3 תמונות בגלריה'
PROJECT = 'p1'
LOCK = threading.Lock()

repo, fake_unsplash, fake_replicate, ledger, raw_store = _MemRepo(), FakeUnsplash(), FakeReplicate(), Ledger(), MemStore()
logo_store = LP.LogoStore(raw_store, 'usr_1', PROJECT)
LOGO_DELAY = float(os.getenv('LOGO_FIXTURE_DELAY', '0.4'))       # the sketches take seconds for real: the card must say so


def _slow_urlopen(req, timeout=None):
    if req.get_method() == 'POST':
        import time
        time.sleep(LOGO_DELAY)
    return fake_replicate.urlopen(req, timeout)


def new_provider():
    """A provider with an empty submission journal: the journal makes a repeated idempotency key return the earlier
    prediction (no second paid job), so a fresh project must start with a fresh one."""
    return build_provider(ENV, journal=MemorySubmissionJournal(), urlopen=_slow_urlopen, fetcher=fake_replicate, sleep=lambda s: None)


provider = new_provider()


class Account:
    id = 'usr_1'


patches = [
    mock.patch.object(app, '_discovery_account', return_value=Account()),
    mock.patch.object(app, '_brief_repo', return_value=repo),
    mock.patch.object(app, '_rate_limiter', mock.MagicMock()),
    mock.patch.object(app, '_photo_client', side_effect=lambda: unsplash_client(fake_unsplash)[0]),
    mock.patch.object(app, '_photo_translate', return_value=lambda t: 'fresh bread'),
    mock.patch.object(app, '_logo_translate', return_value=translate),
    mock.patch.object(app, '_logo_ledger', return_value=ledger),
    mock.patch.object(app, '_logo_parts', side_effect=lambda project_id, account, *, paid: (logo_store, provider if paid else None, ledger if paid else None)),
]
for p in patches:
    p.start()

req = mock.MagicMock()
req.query_params = {'lang': 'he'}
app.v28_discovery_start(PROJECT, app.V28DiscoveryStart(prompt=TEXT), req)
http = TestClient(app.app, base_url='http://platform.test')


def conversation(lang: str) -> dict:
    row = repo.latest(PROJECT)
    return {'turn': None, 'messages': [
        {'id': 1, 'role': 'customer', 'content': TEXT, 'brief_revision': 1, 'intent': None, 'actions': [], 'attachments': [], 'notices': [], 'ai_status': 'ok', 'led': False},
        {'id': 2, 'role': 'assistant', 'content': 'הבנתי. אפשר לבחור כאן תמונות ולוגו לאתר.', 'brief_revision': 1, 'intent': None,
         'actions': [], 'attachments': [], 'notices': [], 'ai_status': 'ok', 'led': False}],
        'history': {'has_older': False, 'before': None}, 'limits': {'message_chars': 20000},
        'discovery': app._discovery_view(row, lang), 'plan': None, 'plan_id': None, 'interpreter': 'deterministic'}


def state() -> dict:
    bodies = [json.dumps(b or {}, ensure_ascii=False) + u for _m, u, b in fake_replicate.requests]
    rec = repo.latest(PROJECT).brief.assets
    return {'revisions': len(repo.rows), 'unsplash_paths': fake_unsplash.paths(), 'replicate_posts': len(fake_replicate.posts),
            'replicate_ascii': all(x.isascii() for x in bodies), 'name_sent': any(NAME in x for x in bodies),
            'ledger_events': len(ledger.events), 'photos': rec.get('photos'), 'logo': rec.get(LP.KEY), 'logo_gets': LOGO_GET['count'],
            'prompt': d.build_prompt(repo.latest(PROJECT).brief)[0]}


LOGO_GET = {'fails': False, 'count': 0}       # the switch of /_fixture/logo_get_fails and the GETs of the logo card


def reset() -> dict:
    """A fresh project: the brief at revision 1, an empty bucket and ledger, no call seen by either fake."""
    global provider
    LOGO_GET.update(fails=False, count=0)
    provider = new_provider()
    repo.rows.clear()
    raw_store.objs.clear()
    fake_unsplash.calls.clear()
    fake_replicate.requests.clear()
    fake_replicate.fetched.clear()
    fake_replicate.by_task.clear()
    fake_replicate.n = 0
    ledger.events.clear()
    app.v28_discovery_start(PROJECT, app.V28DiscoveryStart(prompt=TEXT), req)
    return {'ok': True, 'revisions': len(repo.rows)}


LOCAL = {'/api/v28/me': lambda lang: {'email': 'noa@example.test'}, '/api/v28/m5/status': lambda lang: {'blockers': []},
         '/api/v28/projects': lambda lang: {'projects': [{'id': PROJECT, 'title': 'מאפיית לחם הבית'}]},
         f'/api/v28/projects/{PROJECT}/conversation': conversation,
         f'/api/v28/projects/{PROJECT}/builds/latest': lambda lang: {'build': None},
         '/_fixture/state': lambda lang: state()}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, headers, body):
        self.send_response(status)
        for k, v in headers.items():
            if k.lower() not in ('content-length', 'transfer-encoding', 'connection', 'content-encoding'):
                self.send_header(k, v)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        path, _, query = self.path.partition('?')
        lang = 'en' if 'lang=en' in query else 'ar' if 'lang=ar' in query else 'he'
        if self.command == 'GET' and path in LOCAL:
            return self._send(200, {'Content-Type': 'application/json'}, json.dumps(LOCAL[path](lang), ensure_ascii=False).encode())
        if self.command == 'POST' and path == '/_fixture/reset':
            return self._send(200, {'Content-Type': 'application/json'}, json.dumps(reset()).encode())
        if self.command == 'POST' and path == '/_fixture/logo_get_fails':
            LOGO_GET['fails'] = 'on=1' in query
            return self._send(200, {'Content-Type': 'application/json'}, json.dumps(LOGO_GET).encode())
        if self.command == 'GET' and path == f'/api/v28/projects/{PROJECT}/logo':
            LOGO_GET['count'] += 1
            if LOGO_GET['fails']:                       # the route's own answer when PIL is missing on the server
                detail = app._logo_error(ModuleNotFoundError("No module named 'PIL'", name='PIL')).detail
                return self._send(503, {'Content-Type': 'application/json'}, json.dumps({'detail': detail}, ensure_ascii=False).encode())
        real = not path.startswith('/api/') or '/photos/' in path or path.endswith('/logo') or '/logo/' in path
        if not real:                                    # the rest of a signed-in session (history, usage, ...): empty, as the other browser tests
            return self._send(200, {'Content-Type': 'application/json'}, b'{}')
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else None
        with LOCK:
            r = http.request(self.command, self.path, content=body, headers={'Content-Type': self.headers.get('Content-Type', 'application/json')})
        self._send(r.status_code, dict(r.headers), r.content)

    do_GET = do_POST = do_PUT = do_DELETE = _handle

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    print(f'READY {server.server_address[1]}', flush=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sys.stdin.read()               # the test closes stdin to stop the server
