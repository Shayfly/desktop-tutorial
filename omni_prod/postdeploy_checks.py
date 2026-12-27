"""Post-deploy verification against the real pre-staging infrastructure.

Founder approval 2026-10-09 13:38: after the merge, verify on the real server
before anything is called LIVE. Runs inside the deployed worker image on the
worker host (`.github/workflows/postdeploy-checks.yml`) with the real
environment: Neon Postgres, Upstash Redis, R2, the real preview worker,
Caddy edge and build worker. The 148AI API is served by this same image's
code under uvicorn on localhost (the Vercel deployment is behind Vercel
Authentication and not reachable from the runner); the Vercel edge itself is
checked separately (GET of the deployed assets/routes).

Uses one synthetic account (`qa-postdeploy-*@example.com`, internal QA
entitlement) and synthetic data only. Never prints secrets. Stages:

  free          migrations, builder health, existing data intact, refused
                publish/demo paths, preview + persistent data across restart
                and a new version, journal endpoints. $0.
  cancel-setup  (build worker stopped by the workflow) two builds through
                discovery -> plan -> approval -> build; A is stopped while
                queued via the API, B gets a stop flag as if the stop arrived
                after the worker claimed it. $0.
  cancel-verify (worker started) B must end CANCELLED before any model call,
                both reservations RELEASED, journal readable incrementally.
  paid-create   (worker stopped) one build through discovery -> approval.
  paid-verify   after the build ran in a one-off worker with a hard model
                ceiling: status, browser check, QA review, cost settlement,
                version, preview, acceptance stored, page responsive,
                persistent data storage, restart.

Each stage prints `::notice|::error title=postdeploy <check>::...` lines and a
final JSON summary; state between stages is kept in /out/state.json.
"""
from __future__ import annotations

import json
from decimal import Decimal
import os
import sys
import threading
import time
import uuid
from urllib import error as urlerror
from urllib import request as urlrequest

STATE_PATH = os.getenv('POSTDEPLOY_STATE', '/out/state.json')
PORT = int(os.getenv('POSTDEPLOY_PORT', '18080'))
BASE = f'http://127.0.0.1:{PORT}'
RESULTS: list[dict] = []

FIXTURE_APP = r'''
import http.server, os, pathlib
DATA = pathlib.Path(os.environ.get("DATA_DIR", "/tmp")) / "count.txt"
VERSION = "%s"
class H(http.server.BaseHTTPRequestHandler):
    def _send(self, body):
        b = body.encode(); self.send_response(200); self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def _count(self):
        return int(DATA.read_text()) if DATA.exists() else 0
    def do_GET(self):
        self._send(VERSION + ":" + str(self._count()) if self.path == "/count" else "ok")
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))  # never leave a body on a kept-alive connection
        if self.path != "/hit-postdeploy":
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        DATA.write_text(str(self._count() + 1)); self._send("hit")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("0.0.0.0", int(os.environ["PORT"])), H).serve_forever()
'''


def fixture(version: str) -> dict[str, str]:
    return {'app.py': FIXTURE_APP % version,
            '.omni/project.json': json.dumps({'schema_version': 2, 'runtime': 'python:3.11-slim',
                                              'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})}


def record(check: str, ok: bool, detail='') -> bool:
    detail = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False, default=str)
    RESULTS.append({'check': check, 'ok': bool(ok), 'detail': detail[:900]})
    if not ok:  # GitHub keeps only 10 annotations per step: failures individually, passes in one summary
        body = ('FAIL ' + detail)[:1500].replace('%', '%25').replace('\n', '%0A')
        print(f'::error title=postdeploy {check}::{body}', flush=True)
    return ok


def load_state() -> dict:
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, 'w') as f:
        json.dump(state, f)


# ---------------------------------------------------------------- HTTP ------
REQUEST_GATE = None    # set by the free nightly run (omni_prod.nightly_free.gate): it raises before a request is sent


def http(method: str, url: str, body=None, token: str | None = None, timeout: float = 60.0, headers=None):
    if REQUEST_GATE is not None:
        REQUEST_GATE(method, url)
    data = None if body is None else json.dumps(body).encode()
    headers = dict(headers or {})
    if body is not None:
        headers['Content-Type'] = 'application/json'
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = urlrequest.Request(url, data=data, method=method, headers=headers)
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', 'replace')
            status = resp.status
    except urlerror.HTTPError as exc:
        raw, status = exc.read().decode('utf-8', 'replace'), exc.code
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw


def api(method, path, body=None, token=None, timeout=60.0):
    return http(method, BASE + path, body, token, timeout)


def start_api() -> None:
    import uvicorn
    from .investor_app import app
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=PORT, log_level='warning'))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(120):
        try:
            # /api/status is public; /api/v28/m5/status needs a signed-in caller since S4.5 (2026-11-26)
            if http('GET', BASE + '/api/status', timeout=3)[0] == 200:
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError('local API did not start')


def pool():
    from .investor_app import _v28_pool
    return _v28_pool


def pool_identity():
    """The durable identity service of the running API (its account store): the one the nightly self-test issues its
    owner session from. Raises when the API runs without the durable account store."""
    from .investor_app import _v28
    return _v28.accounts.identity


def sql(query: str, params=()):
    with pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.description else []


def sql_write(query: str, params=()):
    with pool().connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(query, params)
                return cur.rowcount


# ------------------------------------------------------------ helpers -------
def new_account(state: dict) -> str:
    if state.get('token'):
        return state['token']
    email = f'qa-postdeploy-{uuid.uuid4().hex[:10]}@example.com'
    password = 'pd-' + uuid.uuid4().hex
    status, body = api('POST', '/api/v28/auth/register', {'email': email, 'password': password})
    if status != 200:
        raise RuntimeError(f'register failed: {status} {body}')
    from .entitlements import grant
    with pool().connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                grant(cur, email=email, reason='post-deploy verification 2026-10-09 (synthetic account)',
                      granted_by='claude:postdeploy')
    state.update(email=email, token=body['token'], account_id=(body.get('user') or {}).get('id'))
    return state['token']


def new_project(token: str, title: str) -> str:
    status, body = api('POST', '/api/v28/projects', {'title': title}, token)
    if status != 200:
        raise RuntimeError(f'create project failed: {status} {body}')
    return body.get('id') or body.get('project_id') or body['project']['id']


def internal_key(token: str, project_id: str) -> str:
    from .investor_app import _v28
    return _v28.resolve_project_key(token=token, project_id=project_id)[1]


def wait(fn, seconds: float, every: float = 2.0):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        last = fn()
        if last is not None and last is not False:
            return last
        time.sleep(every)
    return None


def preview_launch(token, project_id, version_id, seconds=150):
    status, body = api('POST', f'/api/v28/projects/{project_id}/versions/{version_id}/previews', None, token)
    if status not in (200, 202):
        return None, f'launch {status} {body}'
    pid = body['preview_id']

    def poll():
        s, b = api('GET', f'/api/v28/projects/{project_id}/previews/{pid}', None, token)
        if s == 200 and b.get('status') in ('RUNNING', 'FAILED', 'NOT_PREVIEWABLE', 'EXPIRED', 'STOPPED'):
            return b
        return None
    view = wait(poll, seconds)
    return view, None if view else 'preview did not settle'


def preview_header(token, project_id, view) -> dict:
    """The owner's access token for a private preview, as the router header."""
    from urllib.parse import parse_qs, urlsplit
    from .preview_access import HEADER, QUERY_PARAM
    s, d = api('POST', f"/api/v28/projects/{project_id}/previews/{view['id']}/access", None, token)
    if s != 200:
        raise RuntimeError(f'preview access {s} {d}')
    return {HEADER: parse_qs(urlsplit(d['url']).query)[QUERY_PARAM][0]}


def preview_stop(token, project_id, preview_id):
    api('DELETE', f'/api/v28/projects/{project_id}/previews/{preview_id}', None, token)

    def poll():
        s, b = api('GET', f'/api/v28/projects/{project_id}/previews/{preview_id}', None, token)
        return b if s == 200 and b.get('status') in ('STOPPED', 'EXPIRED') else None
    return wait(poll, 90)


def run_discovery(token, project_id, prompt, known: dict | None = None) -> tuple[int, dict]:
    """`known`: the customer's own answers by question id (the nightly self-test's fixed briefs); every other question is
    answered as before (delegated, suggested or the first option)."""
    status, view = api('POST', f'/api/v28/projects/{project_id}/discovery?lang=he',
                       {'prompt': prompt, 'mode': 'recommend', 'request_key': uuid.uuid4().hex}, token)
    if status != 200:
        raise RuntimeError(f'discovery start {status} {view}')
    for _ in range(20):
        if view.get('complete'):
            return view['brief']['revision'], view
        answers = {}
        for q in view.get('questions') or []:
            if q['id'] in (known or {}):
                answers[q['id']] = known[q['id']]
            elif q.get('delegable'):
                answers[q['id']] = '__delegate__'
            elif q.get('suggested'):
                answers[q['id']] = str(q['suggested'])
            elif q.get('options'):
                answers[q['id']] = q['options'][0]['value']
            else:
                answers[q['id']] = '__delegate__'
        status, view = api('POST', f'/api/v28/projects/{project_id}/discovery/answers?lang=he',
                           {'revision': view['brief']['revision'], 'answers': answers,
                            'request_key': uuid.uuid4().hex}, token)
        if status != 200:
            raise RuntimeError(f'discovery answers {status} {view}')
    raise RuntimeError('discovery did not complete')


def approve_spec(token, project_id) -> int:
    """Gate 1 through its own route: a project on the two-gate flow (every new project) gets no plan without it. Only for
    a throwaway project this tooling created: when the route answers that facts are missing (CANON_INCOMPLETE), the next
    attempt sends `canon_ack` and builds without them. The newest spec is read before each of at most three attempts.
    Returns the approved revision, which the approval itself may have moved. A refusal raises, in closed codes only."""
    canon_ack = False
    for _ in range(3):
        status, view = api('GET', f'/api/v28/projects/{project_id}/discovery?lang=he', None, token)
        if status != 200:
            raise RuntimeError(f'spec read {status}')
        status, reply = api('POST', f'/api/v28/projects/{project_id}/spec-approval?lang=he',
                            {'brief_fingerprint': view['brief']['fingerprint'], 'canon_ack': canon_ack,
                             'request_key': uuid.uuid4().hex}, token)
        if status != 200:
            detail = reply.get('detail') if isinstance(reply, dict) else None
            raise RuntimeError(f"spec approval {status} {detail.get('error') if isinstance(detail, dict) else ''}")
        turn = reply.get('turn') or {}
        if turn.get('plan_id'):                        # a plan is saved only for a spec that was approved and verified
            return reply['discovery']['brief']['revision']
        canon_ack = canon_ack or any(a.get('type') == 'approve_spec' and (a.get('canon') or {}).get('status') == 'CANON_INCOMPLETE'
                                     for a in turn.get('actions') or [])
    meta = turn.get('interpretation') or {}
    raise RuntimeError(f"spec not approved: actions={[a.get('type') for a in turn.get('actions') or []]} "
                       f"gate1_held={meta.get('gate1_held')} verifier_accepted={(meta.get('verification') or {}).get('accepted')}")


def plan_and_approve(token, project_id, revision, prompt) -> dict:
    """The priced plan and its approval. Deterministic and free: nothing is reserved and nothing is built."""
    status, plan = api('POST', f'/api/v28/projects/{project_id}/build-contracts',
                       {'prompt': prompt, 'brief_revision': revision}, token)
    if status != 200 or not plan.get('can_build'):
        info = {k: plan.get(k) for k in ('status', 'can_build', 'blockers', 'economics', 'durable_backend')} \
            if isinstance(plan, dict) else plan
        raise RuntimeError(f'plan {status} {json.dumps(info, ensure_ascii=False, default=str)[:1200]}')
    status, appr = api('POST', f'/api/v28/projects/{project_id}/approvals',
                       {'build_contract_id': plan['build_contract_id'], 'brief_revision': revision}, token)
    if status != 200:
        raise RuntimeError(f'approval {status} {appr}')
    return {'plan': plan.get('build_contract_id'), 'approval': appr['approval_id']}


def start_build(token, project_id, prompt, approved: dict) -> str:
    """The one request here that starts paid work."""
    status, build = api('POST', f'/api/v28/projects/{project_id}/builds',
                        {'prompt': prompt, 'build_contract_id': approved['plan'],
                         'approval_id': approved['approval'],
                         'idempotency_key': uuid.uuid4().hex}, token)
    if status not in (200, 202):
        raise RuntimeError(f'build {status} {build}')
    return build['build_id']


def plan_and_build(token, project_id, revision, prompt) -> dict:
    revision = approve_spec(token, project_id)
    approved = plan_and_approve(token, project_id, revision, prompt)
    return {'build_id': start_build(token, project_id, prompt, approved), **approved}


def reservation(build_id):
    rows = sql('SELECT status, estimated_provider_cost_usd, actual_provider_cost_usd, settled_provider_cost_usd, '
               'funding_source FROM credit_reservations WHERE build_id = %s', (build_id,))
    if not rows:
        return None
    r = rows[0]
    return {'status': r[0], 'estimated': str(r[1]), 'actual': None if r[2] is None else str(r[2]),
            'settled': None if r[3] is None else str(r[3]), 'funding': r[4]}


def agent_graph(build_id: str) -> tuple[tuple | None, list[tuple]]:
    """The durable agent task graph the worker recorded for a build (migration 034)."""
    runs = sql("SELECT id, outcome, finished_at IS NOT NULL FROM agent_runs WHERE subject_kind = 'build' AND subject_id = %s "
               "ORDER BY created_at DESC LIMIT 1", (build_id,))
    if not runs:
        return None, []
    tasks = sql('SELECT t.id, t.agent_key, t.state, t.verified_by_task, v.agent_key FROM agent_tasks t '
                'LEFT JOIN agent_tasks v ON v.id = t.verified_by_task WHERE t.run_id = %s ORDER BY t.created_at', (runs[0][0],))
    return runs[0], tasks


def record_agent_graph(build_id: str, outcome: str, required: tuple[str, ...]) -> None:
    # The build's status is written before the worker closes its agent run.
    wait(lambda: (agent_graph(build_id)[0] or (None, None, False))[2] or None, 60, 3)
    run, tasks = agent_graph(build_id)
    succeeded = {t[1] for t in tasks if t[2] == 'SUCCEEDED'}
    open_tasks = [t[1] for t in tasks if t[2] in ('RUNNING', 'PENDING', 'READY', 'VERIFYING')]
    self_verified = [t[1] for t in tasks if t[3] and t[4] == t[1]]
    verified = sorted({f'{t[1]}<-{t[4]}' for t in tasks if t[3]})
    record('agent task graph recorded', bool(run) and run[1] == outcome and run[2] and not open_tasks and not self_verified
           and set(required) <= succeeded,
           f"run={run and run[0]} outcome={run and run[1]} tasks={len(tasks)} succeeded={sorted(succeeded)} "
           f"open={open_tasks} self_verified={self_verified} missing={sorted(set(required) - succeeded)} verified={verified[:12]}")


def store_results(stage: str) -> None:
    """Results become platform evidence the auditor and quality gate can read."""
    try:
        for r in RESULTS:
            sql_write('INSERT INTO platform_check_results(check_key, stage, passed, detail, commit_sha) VALUES (%s, %s, %s, %s, %s)',
                      (r['check'], stage, r['ok'], r['detail'][:2000], os.getenv('GITHUB_SHA', '')[:40] or None))
    except Exception as exc:  # the check outcome is already printed; storage is best effort
        print(f'::warning title=postdeploy::results not stored: {type(exc).__name__}', flush=True)


# -------------------------------------------------------------- stages ------
def stage_free(state: dict) -> None:
    # Migrations
    rows = sql('SELECT version, name FROM schema_migrations ORDER BY version')
    versions = [r[0] for r in rows]
    cols = sql("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public' AND "
               "((table_name='build_jobs' AND column_name IN ('cancel_requested_at','cancel_requested_by')) OR "
               "(table_name='project_previews' AND column_name='data_storage'))")
    events_table = sql("SELECT to_regclass('public.build_events') IS NOT NULL")[0][0]
    access_table = sql("SELECT to_regclass('public.preview_access_tokens') IS NOT NULL")[0][0]
    expected = max(int(p.name.split('_', 1)[0]) for p in __import__('pathlib').Path(__file__).resolve().parents[1]
                   .joinpath('infra', 'postgres').glob('*.sql')) if __import__('pathlib').Path(__file__).resolve()\
        .parents[1].joinpath('infra', 'postgres').exists() else max(versions)
    record('migrations', max(versions) == expected and 31 in versions and len(cols) == 3 and events_table
           and (max(versions) < 32 or access_table),
           f'{len(versions)} applied, latest {max(versions)} ({rows[-1][1]}); 031 columns {len(cols)}/3; '
           f'build_events={events_table}')

    # Builder health: an RQ worker registered on the build queue, sandbox runner answers.
    from redis import Redis
    from rq import Worker
    redis = Redis.from_url(os.environ['OMNI_REDIS_URL'])
    build_workers = [w for w in Worker.all(connection=redis) if 'omni-builds' in w.queue_names()]
    sandbox = os.getenv('POSTDEPLOY_SANDBOX_HEALTH', 'unknown')  # measured by the workflow on the host
    record('builder health', bool(build_workers) and sandbox == '200',
           f'build workers={len(build_workers)} states={[w.get_state() for w in build_workers]} sandbox-runner={sandbox}')

    # Existing data intact: every version's artifact loads and matches its checksum.
    from .investor_app import _v28
    from .workspace import _checksum
    ws = _v28.engine.workspace
    projects = sql("SELECT count(*) FROM creator_projects WHERE title NOT LIKE 'postdeploy%%'")[0][0]
    vrows = sql("SELECT id, project_id, repository_sha256 FROM project_versions ORDER BY created_at DESC LIMIT 40")
    bad = []
    for vid, pid, sha in vrows:
        try:
            repo = ws.get(project_id=pid, version_id=vid).repository()
            if _checksum(repo) != sha:
                bad.append(f'{vid}: checksum')
        except Exception as exc:
            bad.append(f'{vid}: {type(exc).__name__}')
    total_versions = sql('SELECT count(*) FROM project_versions')[0][0]
    record('existing versions intact', not bad,
           f'{projects} projects, {total_versions} versions; newest {len(vrows)} loaded from storage and '
           f'checksummed; failures={bad[:5]}')

    # Refused demo/publish paths (durable mode).
    refused = {}
    for path, body in (('/api/demo/build', {'prompt': 'post deploy check'}), ('/api/v25/build', {'prompt': 'post deploy check'}),
                       ('/api/v26/projects/p/build', {'prompt': 'post deploy check'}),
                       ('/api/v27/projects/p/build', {'prompt': 'post deploy check'}),
                       ('/api/v28/projects/p/build', {'prompt': 'post deploy check'}),
                       ('/api/live/build', {'prompt': 'post deploy check'}),
                       ('/api/v25/projects/p/promote', None), ('/api/v26/projects/p/promote', None),
                       ('/api/v27/projects/p/promote', None), ('/api/v28/projects/p/promote', None),
                       ('/api/v28/projects/p/patch', {'files': {'a.txt': 'x'}})):
        refused[path] = api('POST', path, body)[0]
    for path in ('/hosted/v25/x', '/api/source/mobile/android', '/api/v25/source/omni-android'):
        refused['GET ' + path] = api('GET', path)[0]
    ok = all(v == 410 for k, v in refused.items() if k.endswith(('/build', '/patch')) or k.startswith('GET ')) and \
        all(v == 501 for k, v in refused.items() if k.endswith('/promote'))
    record('demo/publish/legacy paths refused', ok, refused)

    # Synthetic account, project list, journal endpoints on an empty project.
    token = new_account(state)
    project = new_project(token, 'postdeploy fixture')
    state['fixture_project'] = project
    s, listed = api('GET', '/api/v28/projects', None, token)
    s2, latest = api('GET', f'/api/v28/projects/{project}/builds/latest', None, token)
    record('projects load + journal endpoint', s == 200 and any(p.get('id') == project for p in listed.get('projects', []))
           and s2 == 200 and latest == {'build': None}, f'projects={s} latest={s2} {latest}')

    # Preview + persistent data across restart and a new version (real preview worker and edge).
    key = internal_key(token, project)
    v1 = ws.commit(project_id=key, repository=fixture('v1'), message='postdeploy fixture v1 (synthetic)')
    view, err = preview_launch(token, project, v1.id)
    if not view or view.get('status') != 'RUNNING':
        record('preview creation', False, err or view)
        return
    record('preview creation', True, f"{view['id']} RUNNING data_storage={view.get('data_storage')} url={view['preview_url']}")
    url = view['preview_url'].rstrip('/')
    anon = http('GET', url + '/count')
    record('preview is private by default', anon[0] == 401 and view.get('access_mode') == 'PRIVATE',
           f"anonymous GET -> {anon[0]}; access_mode={view.get('access_mode')}")
    hdr = preview_header(token, project, view)
    http('POST', url + '/hit-postdeploy', {}, headers=hdr); http('POST', url + '/hit-postdeploy', {}, headers=hdr)
    first = http('GET', url + '/count', headers=hdr)[1]
    preview_stop(token, project, view['id'])
    view2, err = preview_launch(token, project, v1.id)
    after_restart = (http('GET', view2['preview_url'].rstrip('/') + '/count',
                          headers=preview_header(token, project, view2))[1] if view2 else err)
    record('data survives preview restart', first == 'v1:2' and after_restart == 'v1:2'
           and (view2 or {}).get('data_storage') == 'persistent',
           f'before={first} after_restart={after_restart} data_storage={(view2 or {}).get("data_storage")}')
    if view2:
        preview_stop(token, project, view2['id'])
    v2 = ws.commit(project_id=key, repository=fixture('v2'), message='postdeploy fixture v2 (synthetic)')
    view3, err = preview_launch(token, project, v2.id)
    after_version = (http('GET', view3['preview_url'].rstrip('/') + '/count',
                          headers=preview_header(token, project, view3))[1] if view3 else err)
    if view3:
        s_sh, sh = api('POST', f"/api/v28/projects/{project}/previews/{view3['id']}/sharing", {'mode': 'SHARED'}, token)
        from urllib.parse import parse_qs, urlsplit
        from .preview_access import HEADER, QUERY_PARAM
        share_tok = parse_qs(urlsplit((sh or {}).get('share_url', '')).query).get(QUERY_PARAM, [''])[0]
        shared = http('GET', view3['preview_url'].rstrip('/') + '/count', headers={HEADER: share_tok})[0]
        api('POST', f"/api/v28/projects/{project}/previews/{view3['id']}/sharing", {'mode': 'PRIVATE'}, token)
        time.sleep(6)  # router caches mode/token decisions for a few seconds
        revoked = http('GET', view3['preview_url'].rstrip('/') + '/count', headers={HEADER: share_tok})[0]
        record('share link works only while shared', s_sh == 200 and shared == 200 and revoked == 401,
               f'sharing={s_sh} shared GET={shared} after PRIVATE={revoked}')
    record('data survives a new version', after_version == 'v2:2', f'new version {v2.id} reads {after_version}')
    if view3:
        preview_stop(token, project, view3['id'])
    s, hist = api('GET', f'/api/v28/projects/{project}/history', None, token)
    record('versions listed', s == 200 and len(hist.get('versions', [])) == 2, f'history={s} versions={len(hist.get("versions", []))}')

    # Customer-visible: ZIP export of a version and rollback to it (G0 2026-10-10).
    import io
    import zipfile
    req = urlrequest.Request(f'{BASE}/api/v28/projects/{project}/export?version_id={v1.id}',
                             headers={'Authorization': f'Bearer {token}'})
    try:
        with urlrequest.urlopen(req, timeout=60) as resp:
            blob, es = resp.read(), resp.status
    except urlerror.HTTPError as exc:
        blob, es = b'', exc.code
    try:
        names = set(zipfile.ZipFile(io.BytesIO(blob)).namelist())
    except zipfile.BadZipFile:
        names = set()
    expected = set(fixture('v1'))
    record('ZIP export of a version', es == 200 and expected <= names,
           f'status={es} files={len(names)} missing={sorted(expected - names)}')
    s_rb, rb = api('POST', f'/api/v28/projects/{project}/rollback', {'target_version_id': v1.id, 'message': 'postdeploy rollback'}, token)
    new_id = (rb or {}).get('version_id') if isinstance(rb, dict) else None
    sums = dict(sql('SELECT id, repository_sha256 FROM project_versions WHERE id = ANY(%s)', ([v1.id, new_id or ''],)))
    record('rollback restores the exact stored version', s_rb == 200 and bool(new_id) and new_id != v1.id
           and sums.get(new_id) == sums.get(v1.id) is not None,
           f'status={s_rb} new={new_id} same_checksum={sums.get(new_id) == sums.get(v1.id)} spec_restored={(rb or {}).get("spec_restored") if isinstance(rb, dict) else None}')


CANCEL_PROMPT = ('אתר בעברית לרשימת קניות משפחתית: הוספת פריט עם כמות, סימון שנקנה ומחיקה. בלי התחברות משתמשים. '
                 '(בדיקת עצירה סינתטית)')


def stage_cancel_setup(state: dict) -> None:
    token = new_account(state)
    project = new_project(token, 'postdeploy cancel')
    revision, _ = run_discovery(token, project, CANCEL_PROMPT)
    a = plan_and_build(token, project, revision, CANCEL_PROMPT)
    s, out = api('POST', f'/api/v28/projects/{project}/builds/{a["build_id"]}/cancel', None, token)
    row = sql('SELECT status, error_code FROM build_jobs WHERE id = %s', (a['build_id'],))[0]
    res = reservation(a['build_id'])
    record('queued build cancelled', s == 200 and out.get('outcome') == 'cancelled' and row[0] == 'cancelled'
           and (res or {}).get('status') == 'RELEASED', f'api={s} {out} row={row} reservation={res}')
    revision, _ = run_discovery(token, project, CANCEL_PROMPT + ' ב')
    b = plan_and_build(token, project, revision, CANCEL_PROMPT + ' ב')
    # Simulates a stop that arrives after the worker claimed the build: the
    # worker must stop at its first step boundary, before any model call.
    sql_write('UPDATE build_jobs SET cancel_requested_at = now(), cancel_requested_by = %s WHERE id = %s AND status = %s',
              ('postdeploy-check', b['build_id'], 'queued'))
    state.update(cancel_project=project, build_a=a['build_id'], build_b=b['build_id'])


def stage_cancel_verify(state: dict) -> None:
    token, project, b = state['token'], state['cancel_project'], state['build_b']

    def poll():
        s, d = api('GET', f'/api/v28/projects/{project}/builds/{b}', None, token)
        return d if s == 200 and d.get('status') in ('ready', 'failed', 'cancelled') else None
    # A job pushed while the worker was stopped can be lost to the stopped
    # worker's open read; the janitor re-dispatches it after 3 minutes.
    d = wait(poll, 480, 5) or {}
    res = reservation(b)
    # Worker-side evidence (the API view strips the economics keys).
    row = sql("SELECT evidence_json->>'external_model_calls', evidence_json->>'billing', evidence_json->>'provider_spend_usd', "
              "started_at IS NOT NULL FROM build_jobs WHERE id = %s", (b,))[0]
    record('running build stops at the next step', d.get('status') == 'cancelled' and d.get('error_code') == 'cancelled_by_user'
           and row[0] == '0' and row[1] == 'released' and row[3] and (res or {}).get('status') == 'RELEASED',
           f"status={d.get('status')} code={d.get('error_code')} claimed_by_worker={row[3]} model_calls={row[0]} "
           f"billing={row[1]} spend={row[2]} reservation={res}")
    s, log = api('GET', f'/api/v28/projects/{project}/builds/{b}/events?after=0', None, token)
    events = (log or {}).get('events') or []
    later = api('GET', f'/api/v28/projects/{project}/builds/{b}/events?after={events[0]["seq"]}', None, token)[1] if events else {}
    s2, latest = api('GET', f'/api/v28/projects/{project}/builds/latest', None, token)
    record('journal resumes after refresh', s == 200 and any(e['kind'] == 'cancel' for e in events)
           and len((later or {}).get('events', [])) == len(events) - 1 and (latest or {}).get('build', {}).get('build_id') == b,
           [f"{e['kind']}: {e['message']}" for e in events][:8])
    other = new_project(token, 'postdeploy other')
    s3, _ = api('POST', f'/api/v28/projects/{other}/builds/{b}/cancel', None, token)
    record('cancel is owner/project scoped', s3 == 404, f'cancel via another project -> {s3}')
    record_agent_graph(b, 'cancelled', ())


PAID_PROMPT = ('אתר בעברית לניהול תורים למספרה קטנה: טופס קביעת תור עם שם, טלפון, תאריך ושעה, רשימת התורים הקרובים '
               'ממוינת לפי זמן, ביטול תור, ומניעת שני תורים באותה שעה. בלי התחברות משתמשים.')


def paid_prompt() -> str:
    """The paid build's request: PAID_PROMPT, or the workflow's paid_prompt input (POSTDEPLOY_PAID_PROMPT) when given --
    e.g. a content site with a main image, to prove warehouse 118 on a real production build (the owner, 2026-11-22)."""
    return (os.environ.get('POSTDEPLOY_PAID_PROMPT') or '').strip() or PAID_PROMPT


def stage_paid_create(state: dict) -> None:
    token = new_account(state)
    project = new_project(token, 'postdeploy paid build')
    prompt = paid_prompt()
    state['paid_prompt'] = prompt
    revision, view = run_discovery(token, project, prompt)
    record('discovery', True, f"revision {revision}; summary: {json.dumps(view.get('summary'), ensure_ascii=False)[:500]}")
    built = plan_and_build(token, project, revision, prompt)
    record('approval -> build queued', True, built)
    state.update(paid_project=project, paid_build=built['build_id'])


def r2_artifact_check(build_id: str, version_id: str, *, store=None, rows=None) -> tuple[bool, dict]:
    """GET the built version's artifact from object storage (R2) and compare its SHA-256 with what the build recorded.

    Recorded at build time: `project_versions.repository_sha256` + `artifact_key` (workspace.commit) and
    `build_stage_results.artifact_sha256` (release_policy.persist). Read back now: the object's bytes, their SHA-256
    against the object's own `sha256` metadata, and the repository checksum recomputed from the unzipped files.
    Every value is reported; any missing value is a failure, never a pass.
    """
    import hashlib
    import io
    import zipfile
    from .workspace import _checksum
    out: dict = {'build_id': build_id, 'version_id': version_id}
    if rows is None:
        v = sql('SELECT repository_sha256, artifact_key FROM project_versions WHERE id = %s', (version_id,))
        s = sql('SELECT DISTINCT artifact_sha256 FROM build_stage_results WHERE build_id = %s', (build_id,))
        rows = (v[0] if v else (None, None), [r[0] for r in s])
    (recorded, key), stage_shas = rows
    out.update(recorded_repository_sha256=recorded, artifact_key=key, stage_results_sha256=stage_shas)
    if store is None:
        from .evidence_export import _default_store
        store = _default_store(os.environ)
    if store is None or not recorded or not key:
        out['error'] = 'no object store configured' if store is None else 'version has no recorded sha256/artifact_key'
        return False, out
    try:
        resp = store.client.get_object(Bucket=store.bucket, Key=key)
        data = resp['Body'].read()
        meta = (resp.get('Metadata') or {}).get('sha256')
        repo = {}
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in zf.namelist():
                repo[name] = zf.read(name).decode('utf-8')
    except Exception as exc:
        out['error'] = f'{type(exc).__name__}: {str(exc)[:300]}'
        return False, out
    got = _checksum(repo)
    out.update(object_bytes=len(data), object_sha256=hashlib.sha256(data).hexdigest(), object_metadata_sha256=meta,
               files=len(repo), recomputed_repository_sha256=got)
    ok = (got == recorded and key == f'repositories/{recorded}.zip' and meta == out['object_sha256']
          and stage_shas == [recorded])
    return ok, out


def record_r2_artifact(build_id: str, version_id: str) -> bool:
    ok, out = r2_artifact_check(build_id, version_id)
    return record('R2 artifact matches the recorded SHA-256', ok, out)


def fetch_bytes(url: str, headers: dict, timeout: float = 20.0) -> tuple[int, str, bytes]:
    """(status, content type, body bytes) of one GET -- the raw bytes, not decoded text."""
    req = urlrequest.Request(url, method='GET', headers=dict(headers or {}))
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get('Content-Type', ''), resp.read()
    except urlerror.HTTPError as exc:
        return exc.code, exc.headers.get('Content-Type', '') if exc.headers else '', exc.read()


def image_proofs(html: str, fetch) -> list[tuple[str, bool | None, str]]:
    """Warehouse 118 on the page a preview SERVES (the owner, 2026-11-22): (check, ok, detail). ok None = not run.
    1. every <img> src is a file the page references, never data:;  2. no 'data:' anywhere in the served HTML;
    3. the weight: the HTML's bytes now, against the SAME page with each image inlined as base64 (what 118 replaced).
    `fetch(src)` -> (status, content type, bytes) of one referenced file."""
    import base64
    import re
    srcs = re.findall(r'<img\b[^>]*?\bsrc\s*=\s*["\']([^"\']+)', html or '', re.I)
    html_bytes = len((html or '').encode('utf-8'))
    if not srcs:
        return [('118: image checks', None, f'NOT RUN: the served page has no <img> ({html_bytes} bytes)')]
    inline = [s for s in srcs if s.strip().lower().startswith('data:')]
    files, inlined_bytes = [], html_bytes
    for src in srcs:
        if src in inline:
            continue
        status, ctype, body = fetch(src)
        files.append({'src': src, 'status': status, 'type': ctype, 'bytes': len(body)})
        if status == 200 and ctype.startswith('image/'):
            uri = f'data:{ctype.split(";")[0]};base64,' + base64.b64encode(body).decode('ascii')
            inlined_bytes += len(uri) - len(src.encode('utf-8'))
    served = [f for f in files if f['status'] == 200 and f['type'].startswith('image/')]
    ratio = inlined_bytes / html_bytes if html_bytes else 0
    return [
        ('118: the image is a file the page references', not inline and len(served) == len(files) and bool(files),
         f'img src: {srcs[:6]}; files: {files[:6]}'),
        ('118: no data: in the served HTML', 'data:' not in (html or ''),
         f"{(html or '').count('data:')} occurrence(s) of data: in {html_bytes} bytes"),
        ('118: the HTML weight dropped by an order of magnitude', bool(served) and ratio >= 10,
         f'served HTML {html_bytes} bytes; the same page with its images inlined (before 118) {inlined_bytes} bytes; '
         f'{ratio:.1f}x lighter'),
    ]


def record_image_proofs(page_url: str, html, headers: dict) -> None:
    from urllib.parse import urljoin
    for check, ok, detail in image_proofs(html if isinstance(html, str) else '',
                                          lambda src: fetch_bytes(urljoin(page_url, src), headers)):
        if ok is None:
            print(f'::notice title={check}::{detail}', flush=True)
        else:
            record(check, ok, detail)


def stage_paid_verify(state: dict) -> None:
    token, project, b = state['token'], state['paid_project'], state['paid_build']
    s, d = api('GET', f'/api/v28/projects/{project}/builds/{b}', None, token)
    ev = d.get('evidence') or {}
    res = reservation(b)
    usage = ev.get('provider_usage') or {}
    record('paid build outcome', d.get('status') == 'ready',
           f"status={d.get('status')} code={d.get('error_code')} repairs={d.get('repair_rounds')} "
           f"version={d.get('result_version_id')} message={str(d.get('error_message'))[:300]}")
    record('cost settlement', res is not None and res['status'] in ('SETTLED', 'RELEASED'),
           f"authorized_spend={ev.get('provider_spend_usd')} calls={ev.get('external_model_calls')} "
           f"binding={ev.get('model_budget_binding')} reservation={res} usage={json.dumps(usage, default=str)[:500]}")
    bc = ev.get('browser_check')
    record('browser check in the build', isinstance(bc, dict) and bc.get('status') == 'passed', bc)
    reviews = ev.get('product_review') or []
    record('QA review in the build', bool(reviews), [{k: r.get(k) for k in ('round', 'reviewer', 'model', 'blocking')} for r in reviews][:3])
    s, log = api('GET', f'/api/v28/projects/{project}/builds/{b}/events?after=0', None, token)
    events = (log or {}).get('events') or []
    record('build journal', len(events) >= 3, [f"{e['kind']}: {e['message']}" for e in events][:14])
    record_agent_graph(b, 'ready', ('coding_agent', 'qa_agent', 'release_agent', 'quality_gate_agent'))
    vid = d.get('result_version_id')
    if not vid:
        # T7b (Matt, #83): a "ready" build without a version used to return here with nothing recorded, so
        # paid-verify exited 0 although neither the R2 artifact nor the preview was verified. It is a required failure.
        record('built version for R2 + preview', False,
               f"status={d.get('status')} but result_version_id is missing: the R2 artifact and the preview of the "
               'built version were NOT verified')
        return
    record_r2_artifact(b, vid)
    view, err = preview_launch(token, project, vid, seconds=240)
    if not view or view.get('status') != 'RUNNING':
        record('preview of the built version', False, err or view)
        return
    record('preview of the built version', True, f"{view['id']} data_storage={view.get('data_storage')} "
                                                  f"acceptance={view.get('acceptance_status')} {view.get('acceptance_summary')}")
    # Acceptance runs after RUNNING on a scratch copy; wait for it to be stored.
    def accepted():
        s, v = api('GET', f"/api/v28/projects/{project}/previews/{view['id']}", None, token)
        return v if s == 200 and v.get('acceptance_status') not in (None, 'NOT_CONFIGURED', 'PENDING') else None
    v2 = wait(accepted, 180, 4) or {}
    access = preview_header(token, project, view)
    page = http('GET', view['preview_url'], timeout=20, headers=access)
    record_image_proofs(view['preview_url'], page[1], access)      # warehouse 118, on the page the preview serves
    s_again, v3 = api('GET', f"/api/v28/projects/{project}/previews/{view['id']}", None, token)
    record('acceptance stored, page responsive afterwards',
           bool(v2) and page[0] == 200 and (v3 or {}).get('status') == 'RUNNING',
           f"acceptance={v2.get('acceptance_status')} summary={str(v2.get('acceptance_summary'))[:300]} "
           f"GET /={page[0]} preview={(v3 or {}).get('status')} data_storage={(v3 or {}).get('data_storage')}")
    preview_stop(token, project, view['id'])
    view4, err = preview_launch(token, project, vid, seconds=240)
    record('built version restarts', bool(view4) and view4.get('status') == 'RUNNING' and view4.get('data_storage') == 'persistent',
           f"{(view4 or {}).get('status')} data_storage={(view4 or {}).get('data_storage')} {err or ''}")
    state['paid_preview'] = (view4 or {}).get('preview_url')


# Provider-call steps a build makes once: the spec (architecture) and the first code (codegen). A repair or a review is
# made again in every round, so the ledger alone cannot say whether one was repeated.
# Limit (review of 78d3b79): on the content-site route (omni_prod/site_content, OMNI_SITE_LIBRARY) one generation makes
# two 'codegen' calls -- the writer and its one corrective call (site_content/agents.py ContentAgent.write and
# .correct, both through TaskTaggedGateway(..., 'codegen')). A kill between the two followed by a correct resume would
# be judged "started over". crash-verify builds an app (CRASH_PROMPT), not a content site, so it is not affected today.
# resume_verdict also does not compare the record's checkpoint name with the ledger: the ledger holds task types per
# worker, not checkpoint ids; the checkpoint vocabulary is for S4.2's implementation to define.
ONCE_PER_BUILD = ('architecture', 'codegen')


def resume_verdict(attempts, recovery, crash_at: str = 'spec') -> tuple[bool, str]:
    """S4.2 (plan v3), the crash step's acceptance: the worker is killed mid-build and the build continues from its last
    checkpoint instead of starting over, and the build record shows it.

    `attempts`: the build's provider calls from the ledger, (trace_id, attempt_seq, task_type, outcome, created_at); one
    trace per worker. `recovery`: build_jobs.evidence_json -> 'recovery'. It passes only when (1) at least two workers
    called, (2) the lost workers finished a step a build makes once (ONCE_PER_BUILD) -- a kill before that tests no
    resume --, (3) the worker that finished the build made no call of such a step (calling it again is starting over),
    and (4) the record names its checkpoint: recovery.resumed_from.checkpoint. Run 37954236866 (2026-10-09, inspect
    37955419872): the recovered worker called architecture again, which the killed one had finished and paid."""
    first: dict = {}
    for trace, seq, task, outcome, created in attempts:
        key = (created is None, created or '', seq)
        if trace not in first or key < first[trace]:
            first[trace] = key
    order = sorted(first, key=lambda t: first[t])
    lost, last = set(order[:-1]), (order[-1] if order else None)
    finished = sorted({task for trace, _, task, outcome, _ in attempts
                       if trace in lost and outcome == 'ok' and task in ONCE_PER_BUILD})
    called = sorted({task for trace, _, task, _, _ in attempts if trace == last})
    repeated = sorted(set(finished) & set(called))
    resumed = (recovery or {}).get('resumed_from') if isinstance(recovery, dict) else None
    checkpoint = resumed.get('checkpoint') if isinstance(resumed, dict) else None
    problems = []
    if len(order) < 2:
        problems.append(f'{len(order)} worker(s) in the ledger: no recovery to judge')
    elif not finished:
        problems.append('the killed worker finished no step a build makes once: the kill came before anything could '
                        'be continued')
    if crash_at == 'round' and 'codegen' not in finished:
        problems.append('crash_at=round: the killed worker had not finished the generator call, so the drill did not '
                        'prove that the expensive call is not made again')
    if repeated:
        problems.append(f'started over: the recovered worker called {", ".join(repeated)} again, which the killed '
                        'worker had finished')
    if not checkpoint:
        problems.append('the build record does not name the checkpoint it continued from (recovery.resumed_from)')
    detail = (f"workers={len(order)} killed worker finished={finished} recovered worker called={called} "
              f"repeated={repeated} recovery.resumed_from={json.dumps(resumed, ensure_ascii=False, default=str)}")
    return not problems, ('; '.join(problems) + ' | ' if problems else '') + detail


CRASH_PROMPT = ('אתר בעברית לרשימת ספרים לקריאה: הוספת ספר עם שם וסופר, רשימה, וסימון שנקרא. בלי התחברות משתמשים. '
                '(בדיקת התאוששות מקריסה)')


CRASH_AT = ('spec', 'round')          # where the drill kills the worker: before the generator is paid / after a round checkpoint
CRASH_DRILL_MAX_USD = Decimal('2.00')  # the platform's per-build cap; the drill's build runs on the QA account under it
# Version of the kill gate below. postdeploy-checks.yml (stage=crash) reads this line from the source revision that the
# running worker image was built from (its org.opencontainers.image.revision label) and refuses, before any build is
# paid for, when the image is older than CRASH_GATE_MIN_VERSION: the drill runs the DEPLOYED image's code, so a gate
# merged but not deployed protects nothing. Raise this number whenever the gate gets stricter.
CRASH_GATE_VERSION = 2
# The gate is omni_prod/active_jobs.py, the deploy-worker drain gate (builds, modifications, intake reservations, STARTING
# previews, RQ started jobs and busy workers; fail-closed), asked with the drill's own build excluded by id: it is
# expected to be running. QUEUED work counts too here: the drain gate lets it wait, the drill's kill must not.
CRASH_QUEUED_KEYS = ('queued_builds', 'queued_modifications', 'queued_intake', 'undelivered_intake_outbox')
CRASH_TERMINAL = ('ready', 'failed', 'cancelled')
GATE_CHECK = 'crash: no other work is active (builds, modifications, intake, previews, RQ jobs)'
CRASH_RUNNING_WAIT_S = 120.0   # S2: how long the guard waits for the drill build's own row to be 'running' before the kill
CRASH_RUNNING_POLL_S = 3.0


def crash_at() -> str:
    """The drill's kill point, from POSTDEPLOY_CRASH_AT ('spec' when unset). An unknown value stops the run: no silent default."""
    value = os.environ.get('POSTDEPLOY_CRASH_AT', '').strip() or 'spec'
    if value not in CRASH_AT:
        raise RuntimeError(f'POSTDEPLOY_CRASH_AT={value!r} is not one of {CRASH_AT}')
    return value


def crash_cap() -> Decimal:
    """The hard cap on the drill build's authorized cost: OMNI_QA_BUILD_MAX_USD must be set and in (0, 2.00]. The QA
    account's builds are held to it by qa_budget; an unset, invalid or higher value stops the drill before a build exists."""
    raw = os.environ.get('OMNI_QA_BUILD_MAX_USD', '').strip()
    try:
        cap = Decimal(raw)
    except Exception:
        raise RuntimeError(f'OMNI_QA_BUILD_MAX_USD={raw!r} is not a number: the crash drill needs an explicit cap') from None
    if not cap.is_finite() or not (Decimal('0') < cap <= CRASH_DRILL_MAX_USD):
        raise RuntimeError(f'OMNI_QA_BUILD_MAX_USD={raw} is outside (0, {CRASH_DRILL_MAX_USD}]')
    return cap


def gate_problems(snap: dict, queued: bool = True) -> list[str]:
    """What the active_jobs snapshot says against a kill: running work, (with `queued`) queued work and every error --
    a fact that could not be read is not 'quiet'."""
    problems = [str(x) for x in snap.get('blocking') or []]
    if queued:
        problems += [f'{k}:{v}' for k in CRASH_QUEUED_KEYS for v in snap.get(k) or []]
        # waiting in RQ (a job's own build row may not exist yet) and intake rows not yet handed to the queue
        problems += [f'rq_queued:{name}:{q.get("queued")}' for name, q in sorted((snap.get('rq') or {}).items())
                     if q.get('queued')]
    problems += [f'unverified:{e}' for e in snap.get('errors') or []]
    return problems


def other_active_work(own_build: str, queued: bool = True) -> list[str]:
    """Everything active except the drill's own build, from the deploy gate's own code (active_jobs). Fail-closed: when
    the gate itself raises, the answer is a problem, never an empty list."""
    from . import active_jobs
    try:
        snap = active_jobs.check_once(exclude_build_ids=(own_build,))
    except Exception as exc:
        return [f'unverified:gate {type(exc).__name__}']
    return gate_problems(snap, queued)


def wait_drill_running(build_id: str, seconds: float, every: float) -> dict:
    """The drill build's row once it is 'running' -- or at once when it is already over (a terminal status, or no row):
    waiting cannot make that build run. Otherwise bounded by `seconds`; the last row is returned either way."""
    deadline = time.monotonic() + seconds
    while True:
        row = build_row(build_id)
        status = str(row.get('status')).lower()
        if status == 'running' or status in CRASH_TERMINAL or row.get('status') is None or time.monotonic() >= deadline:
            return row
        time.sleep(every)


def build_row(build_id: str) -> dict:
    """The build_jobs row as the drill reports it: status, recovery fields and the checkpoint label."""
    from .build_checkpoint import label
    row = sql("SELECT status, recovery_attempts, evidence_json->'recovery', evidence_json->'checkpoint' "
              "FROM build_jobs WHERE id = %s", (build_id,))
    if not row:
        return {'build': build_id, 'status': None, 'error': 'no such build_jobs row'}
    status, attempts, recovery, checkpoint = row[0]
    return {'build': build_id, 'status': status, 'recovery_attempts': attempts, 'recovery': recovery,
            'checkpoint': label(checkpoint) if isinstance(checkpoint, dict) else None}


def crash_ready(build_id: str, where: str, project: str, token: str):
    """True once the build has reached the kill point: 'spec' = its second model call started (the first, the
    architect's, is flushed to the ledger); 'round' = a 'round' checkpoint is in its record (stage 'spec' is not enough:
    the generator's call comes after it, and this drill proves that call is not made again)."""
    if where == 'round':
        rows = sql("SELECT evidence_json->'checkpoint'->>'stage' FROM build_jobs WHERE id = %s", (build_id,))
        return bool(rows) and rows[0][0] == 'round' or None
    s, d = api('GET', f"/api/v28/projects/{project}/builds/{build_id}/events?after=0", None, token)
    return sum(e['kind'] == 'model' for e in (d or {}).get('events', [])) >= 2 or None


def stage_crash_create(state: dict) -> None:
    where, cap = crash_at(), crash_cap()
    token = new_account(state)
    project = new_project(token, 'postdeploy crash')
    revision, _ = run_discovery(token, project, CRASH_PROMPT)
    built = plan_and_build(token, project, revision, CRASH_PROMPT)
    state.update(crash_project=project, crash_build=built['build_id'], crash_at=where)
    record('crash: drill build under a hard cap', True, f"cap={cap} usd (OMNI_QA_BUILD_MAX_USD), account=QA, crash_at={where}")
    ok = bool(wait(lambda: crash_ready(built['build_id'], where, project, state['token']), 300 if where == 'spec' else 900, 2))
    record(f'crash: build reached the kill point ({where})', ok, f"{built['build_id']} {json.dumps(build_row(built['build_id']), default=str)}")


def _crash_gate(state: dict, wait_s: float) -> None:
    b = state['crash_build']
    # S2: the kill is meant for the drill's own build, so its own row must be 'running' now (not queued, not finished).
    row = wait_drill_running(b, wait_s, CRASH_RUNNING_POLL_S)
    record('crash: state before the kill', True, json.dumps(row, ensure_ascii=False, default=str))
    state['crash_row_before'] = row
    if str(row.get('status')).lower() != 'running':
        record('crash: the drill build is running', False,
               f"NOT killing the worker: {b} is {row.get('status')!r}, not 'running' (waited up to {wait_s:g} s)")
        return
    record('crash: the drill build is running', True, f'{b} status={row.get("status")}')
    busy = other_active_work(b)
    if busy:
        record(GATE_CHECK, False, f'NOT killing the worker: other work is active or could not be verified {busy[:5]}')
        return
    record(GATE_CHECK, True, f'only {b} is active (active_jobs, drill build excluded by id)')


def stage_crash_guard(state: dict) -> None:
    """The first look, with a bounded wait for the drill build to be 'running'. The SIGKILL and the janitor's
    recover_now(1) touch every running build of the host, so they happen only when the drill's build is the only work
    there is. Otherwise: an error and a failing exit, the kill does not happen (the drill's own build then runs to its end
    under its cap)."""
    _crash_gate(state, CRASH_RUNNING_WAIT_S)


def stage_crash_recheck(state: dict) -> None:
    """The same gate once more, with no wait, run by the workflow immediately before `docker kill`: the guard's answer
    is old by then (TOCTOU), a customer build may have been queued or started since."""
    _crash_gate(state, 0.0)


def stage_crash_collateral(state: dict) -> None:
    """Right after the kill: anything other than the drill's build that is running now was running when the worker was
    killed (or started since) and is collateral. It is named in an ::error and the stage fails; the janitor's
    recover_now(1) still runs afterwards, because a killed customer build left 'running' is worse than a named one."""
    b = state['crash_build']
    hit = other_active_work(b, queued=False)
    if hit:
        print(f'::error title=postdeploy crash collateral::the kill hit work other than the drill build {b}: {hit[:10]}', flush=True)
    record('crash: no other work was running when the worker was killed', not hit,
           f'collateral {hit[:5]}' if hit else f'only {b} was running')


def stage_crash_verify(state: dict) -> None:
    token, project, b = state['token'], state['crash_project'], state['crash_build']
    where = state.get('crash_at') or 'spec'

    def done():
        s, d = api('GET', f'/api/v28/projects/{project}/builds/{b}', None, token)
        return d if s == 200 and d.get('status') in ('ready', 'failed', 'cancelled') else None
    d = wait(done, 1500, 10) or {}
    row = sql('SELECT recovery_attempts, evidence_json->>\'provider_spend_usd\' FROM build_jobs WHERE id = %s', (b,))[0]
    events = (api('GET', f'/api/v28/projects/{project}/builds/{b}/events?after=0', None, token)[1] or {}).get('events', [])
    record('crash: build recovered after its worker was killed',
           d.get('status') == 'ready' and row[0] == 1 and any(e['kind'] == 'info' for e in events),
           f"status={d.get('status')} code={d.get('error_code')} recovery_attempts={row[0]} spend_after_recovery={row[1]} "
           f"reservation={reservation(b)} events={[e['message'] for e in events if e['kind'] in ('info', 'phase')][-4:]}")
    record('crash: state after recovery', True,
           f"before={json.dumps(state.get('crash_row_before'), default=str)} after={json.dumps(build_row(b), default=str)}")
    record_agent_graph(b, 'ready', ('coding_agent', 'quality_gate_agent'))
    ledger = sql("SELECT count(*), COALESCE(sum(metered_cost_usd), 0), count(DISTINCT trace_id), "
                 "COALESCE(sum(authorized_cost_usd) FILTER (WHERE metered_cost_usd IS NULL AND outcome IN ('ok', 'unknown')), 0) "
                 "FROM task_attempts WHERE build_id = %s AND kind = 'provider_call'", (b,))[0]
    basis = sql("SELECT evidence_json->'economics_settlement'->'cost_basis' FROM build_jobs WHERE id = %s", (b,))[0][0] or {}
    res = reservation(b) or {}
    settled = Decimal(str(res.get('settled') or '-1'))
    # The settlement adds the authorized amount of a call that was cut (no metered cost, outcome ok/unknown): the same
    # rule as build_checkpoint.recorded_spend, so metered alone is not the expected figure after a real kill.
    expected = Decimal(str(ledger[1])) + Decimal(str(ledger[3]))
    record('crash: lost worker\'s calls are in the ledger and the settlement',
           ledger[2] >= 2 and bool(basis.get('earlier_workers')) and abs(settled - expected) < Decimal('0.000001'),
           f"ledger calls={ledger[0]} metered={ledger[1]} authorized_without_response={ledger[3]} expected={expected} "
           f"workers(traces)={ledger[2]} settled={settled} earlier_workers={basis.get('earlier_workers')}")
    estimated = res.get('estimated')
    record('crash: reservation within the hard cap',
           estimated is not None and Decimal(str(estimated)) <= CRASH_DRILL_MAX_USD,
           f"estimated={estimated} cap={CRASH_DRILL_MAX_USD}")
    # S4.2: recovered is not enough -- the build must continue from its last checkpoint, not start over (resume_verdict)
    attempts = sql("SELECT trace_id, attempt_seq, task_type, outcome, created_at FROM task_attempts "
                   "WHERE build_id = %s AND kind = 'provider_call' ORDER BY created_at, attempt_seq", (b,))
    recovery = sql("SELECT evidence_json->'recovery' FROM build_jobs WHERE id = %s", (b,))[0][0]
    record('crash: build continued from its last checkpoint (S4.2)', *resume_verdict(attempts, recovery, where))


STAGES = {'free': stage_free, 'cancel-setup': stage_cancel_setup, 'cancel-verify': stage_cancel_verify,
          'paid-create': stage_paid_create, 'paid-verify': stage_paid_verify,
          'crash-create': stage_crash_create, 'crash-guard': stage_crash_guard, 'crash-recheck': stage_crash_recheck,
          'crash-collateral': stage_crash_collateral, 'crash-verify': stage_crash_verify}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    stage = argv[0] if argv else 'free'
    state = load_state()
    start_api()
    try:
        STAGES[stage](state)
    except Exception as exc:
        record(f'{stage} aborted', False, f'{type(exc).__name__}: {exc}')
    finally:
        save_state(state)
        store_results(stage)
    failed = [r['check'] for r in RESULTS if not r['ok']]
    lines = '\n'.join(f"{'PASS' if r['ok'] else 'FAIL'} {r['check']}: {r['detail'][:420]}" for r in RESULTS)
    print(f'::notice title=postdeploy {stage} summary::' + lines[:3800].replace('%', '%25').replace('\n', '%0A'), flush=True)
    print('POSTDEPLOY ' + json.dumps({'stage': stage, 'passed': len(RESULTS) - len(failed), 'failed': failed},
                                     ensure_ascii=False), flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
