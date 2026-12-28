"""The customer's own pictures over the REAL served app and REAL PostgreSQL: the upload route, the modification route, the
real worker function, accept, and the build's install, all through the owner-checked attachment table.

Run alone (investor_app reads its configuration once, at import):  python -m pytest -q tests/test_own_pictures_pg.py
Needs M4D2_DATABASE_URL pointing at a database migrated with `python -m omni_prod.migrate`. Skipped, reported, without one.
Doubled: the sandbox verdict, the two gates and the rights engine are scripted passes; no model may be asked."""
from __future__ import annotations

import base64
import os
import threading
import time
from decimal import Decimal
from types import SimpleNamespace
import sys
import uuid
import json
from unittest import mock

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')


def _skip_reason() -> str | None:
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate'
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            missing = [t for t in ('creator_projects', 'intake_messages', 'conversation_attachments', 'build_jobs')
                       if conn.execute('SELECT to_regclass(%s)', (f'public.{t}',)).fetchone()[0] is None]
    except Exception as exc:  # pragma: no cover - environment probe
        return f'no live Postgres at M4D2_DATABASE_URL: {exc}'
    if missing:
        return f'the database is not migrated (missing {missing}): run python -m omni_prod.migrate'
    if 'omni_prod.investor_app' in sys.modules:
        return 'omni_prod.investor_app was imported by another test in this process: run this file alone'
    return None


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))
ORIGIN = 'https://testserver'
BROWSER = {'Origin': ORIGIN, 'Sec-Fetch-Site': 'same-origin'}

if _SKIP is None:
    for name in ('OMNI_ENV', 'OMNI_GENERATED_APP_TOKEN_SECRET', 'OMNI_INTAKE_MODEL', 'OMNI_INTAKE_VIA_WORKER', 'OMNI_S3_ENDPOINT',
                 'OMNI_S3_BUCKET', 'OMNI_MEDIA_READER', 'OMNI_SESSION_COOKIE_SECURE', 'OMNI_OWN_PICTURES',
                 *[n for n in os.environ if n.endswith(('_API_KEY', '_API_TOKEN'))]):
        os.environ.pop(name, None)
    os.environ.update({
        'VERCEL_ENV': 'production', 'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': DATABASE_URL,
        'OMNI_SECRET_KEY': 'own-pic-routes-' + 'k' * 40, 'OMNI_ALLOWED_ORIGINS': ORIGIN,
        'OMNI_BILLING_ADMIN_KEY': 'own-pic-routes-billing-admin-key', 'OMNI_REDIS_URL': 'redis://127.0.0.1:1/0',
        'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.preview.148ai.test'})
    from fastapi.testclient import TestClient

    import app as served
    from omni_prod import investor_app as IA
    from omni_prod.build_contract_repository import PostgresBuildContractRepository  # noqa: F401  (the app's own wiring)
    from omni_prod.job_repository import PostgresBuildRepository
    from omni_prod.memory_adapters import MemoryArtifactStore
    from omni_prod.product_spec import ProductSpec
    from omni_prod.spec_repository import PostgresSpecRepository
    from omni_prod.workspace import PostgresProjectWorkspace
    from omni_prod import pricing
    from tests.own_pictures_support import RESTAURANT, jpeg_with_exif, png
    from omni_prod import pricing
    from tests.own_pictures_support import RESTAURANT, jpeg_with_exif, png

    import hashlib

    from omni_prod.storage import StoredObject

    class ExactKeyStore(MemoryArtifactStore):
        """MemoryArtifactStore with S3ArtifactStore's signatures (get_bytes(key, verify=), put_bytes returning the StoredObject,
        an identical re-put a no-op, delete(key)), as tests/test_tenant_isolation_pg.py has it: a key that is not there raises."""

        def get_bytes(self, key, *, verify=True):
            return self.objects[key]

        def put_bytes(self, key, data):
            if self.objects.get(key) != bytes(data):
                super().put_bytes(key, data)
            return StoredObject(key=key, sha256=hashlib.sha256(bytes(data)).hexdigest(), size=len(data))

        def delete(self, key):
            del self.objects[key]

    IA._v28.engine.workspace = PostgresProjectWorkspace(IA._v28_pool, ExactKeyStore())
    SPEC = ProductSpec.from_dict({
        'title': 'Trattoria', 'summary': 'A menu page', 'stack': ['python'],
        'requirements': [{'id': 'R1', 'text': 'show the menu', 'kind': 'functional', 'mandatory': True}],
        'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'the home page shows the menu'}]})


def _browser():
    return TestClient(served.app, base_url=ORIGIN, raise_server_exceptions=True, headers=BROWSER)


class Customer:
    def __init__(self, name: str, page: str | None = None):
        self.browser = _browser()
        email = f'{name}-{uuid.uuid4().hex[:10]}@ownpic.example'
        reg = self.browser.post('/api/v28/auth/register', json={'email': email, 'password': 'Own-pic-routes-123!'})
        assert reg.status_code == 200, reg.text[:300]
        self.token, self.account_id = reg.json()['token'], reg.json()['user']['id']
        sub = TestClient(served.app, raise_server_exceptions=False).post(
            '/api/v28/admin/subscription', json={'user_id': self.account_id, 'plan': 'business'},
            headers={'Authorization': 'Bearer ' + self.token, 'X-148AI-Billing-Admin-Key': 'own-pic-routes-billing-admin-key'})
        assert sub.status_code == 200, sub.text[:300]
        self.project = self.browser.post('/api/v28/projects', json={'title': f'Project {name}'}).json()['id']
        _, self.key = IA._v28.resolve_project_key(token=self.token, project_id=self.project)
        self.files = {'public/index.html': page or RESTAURANT, 'public/styles.css': 'body{margin:0}\n', 'owner.txt': name}
        workspace = IA._v28.engine.workspace
        self.version = workspace.commit(project_id=self.key, repository=dict(self.files), message='first version').id
        PostgresSpecRepository(IA._v28_pool).save(version_id=self.version, project_id=self.key, spec=SPEC)

    def upload(self, data: bytes) -> str:
        r = self.browser.post(f'/api/v28/projects/{self.project}/attachments',
                              json={'kind': 'image', 'data_base64': base64.b64encode(data).decode()})
        assert r.status_code == 200, r.text[:300]
        return r.json()['id']

    def change(self, followup: str, ids: list[str], version=None, **extra):
        return self.browser.post(f'/api/v28/projects/{self.project}/versions/{version or self.version}/modifications?lang=he',
                                 json={'followup': followup, 'attachment_ids': ids, **extra})

    def repository(self, version):
        return IA._v28.engine.workspace.get(project_id=self.key, version_id=version).repository()


class _Gate:
    passed, score, minimum_score, blockers = True, 99, 80, ()

    def to_dict(self):
        return {'passed': True}


class _Refuse:
    def __getattr__(self, name):
        raise AssertionError(f'no model is asked for a plain picture change: {name}')


class _Gateway:
    """The owner's change binds its safety bounds on the gateway (worker_tasks.bind_founder_change_request); nothing else is allowed."""

    def bind_budget(self, usd):
        return {'budget_usd': str(usd)}

    def bind_call_limit(self, calls):
        return {'calls': calls}

    def complete_json(self, **_):
        raise AssertionError('no model is asked for a plain picture change')


class _Executor:
    def execute(self, *, repository, spec):
        from omni_prod.autonomous_core import ExecutionReport
        return ExecutionReport(True)


class _Rights:
    def assess(self, *_, **__):
        return mock.Mock(publish_allowed=True, status='CLEAR', to_dict=lambda: {})


def _real_job(modification_id):
    from omni_prod import worker_tasks as WT
    from omni_prod.modification_repository import PostgresModificationRepository
    return WT._run_modification_job(
        modification_id, jobs=PostgresModificationRepository(IA._v28_pool), spec_repo=PostgresSpecRepository(IA._v28_pool),
        workspace=IA._v28.engine.workspace, subscriptions=IA._v28.subscriptions,
        components_factory=lambda: (_Refuse(), _Refuse(), _Refuse(), _Executor(), _Gateway()),
        quality_fn=lambda **k: _Gate(), security_fn=lambda r: _Gate(), rights_engine=_Rights())


def _row(modification_id):
    with IA._v28_pool.connection() as conn:
        return conn.execute('SELECT followup, status, error_code FROM modification_requests WHERE id = %s',
                            (modification_id,)).fetchone()


@pytest.fixture
def owner():
    """A new account that the flag treats as the owner's (pricing.OWNER_ACCOUNT_ID), with the flag on."""
    customer = Customer('owner')
    with mock.patch.object(pricing, 'OWNER_ACCOUNT_ID', customer.account_id), \
            mock.patch.dict(os.environ, {'OMNI_OWN_PICTURES': 'owner'}):
        yield customer


def _reads(*answers, **over):
    """The one model call scripted (tests/own_pictures_support.model); the routes, the checks and the worker are real."""
    from omni_prod import own_pictures as OP
    from tests.own_pictures_support import model
    return mock.patch.object(OP, 'chooser', lambda *a, **k: model(*answers, **over))


def test_a_plain_swap_through_the_real_routes_and_worker(owner):
    from omni_prod import own_pictures_page as PG
    first = owner.upload(jpeg_with_exif())
    with _reads(('לזניה', None)):
        r = owner.change('התמונה הזאת זה לזניה', [first])
    assert r.status_code == 202, r.text[:400]
    assert r.json()['visual_edit']['plain'] is True and r.json()['visual_edit']['places'] == ['לזניה']
    mid = r.json()['modification_id']
    assert '148ai-own-picture:' in _row(mid)[0]
    again = owner.change('טירמיסו', [first])
    assert again.status_code == 409 and again.json()['detail']['error'] == 'own_picture_pending', again.text[:300]
    assert _real_job(mid) == 'READY_FOR_REVIEW', _row(mid)
    ok = owner.browser.post(f'/api/v28/projects/{owner.project}/modifications/{mid}/accept', json={})
    assert ok.status_code == 200, ok.text[:400]
    head = IA._v28.engine.workspace.current(owner.key).id
    assert head != owner.version
    new, old = owner.repository(head), owner.repository(owner.version)
    assert old == owner.files                                                       # the version to return to
    assert PG.without_own(new['public/index.html']) == owner.files['public/index.html']
    assert {p for p in new if new[p] != old.get(p)} == {'public/index.html', 'assets/148ai-own-1.webp', PG.RECORDS}
    from omni_prod import repository_assets as RA
    assert b'SecretCamera' not in RA.decode('assets/148ai-own-1.webp', new['assets/148ai-own-1.webp'])
    detail = owner.browser.get(f'/api/v28/projects/{owner.project}/modifications/{mid}').json()
    assert detail['status'] == 'ACCEPTED', detail


def test_an_unclear_place_is_asked_and_the_choice_is_taken(owner):
    att = owner.upload(png())
    with _reads((['ספגטי אליו אוליו', 'ספגטי בולונז'], None)):
        r = owner.change('זאת מנת הספגטי', [att])
        assert r.status_code == 409, r.text[:300]
        detail = r.json()['detail']
        assert detail['error'] == 'picture_place_question'
        assert detail['choices'] == ['ספגטי אליו אוליו', 'ספגטי בולונז'], detail
        made_up = owner.change('זאת מנת הספגטי', [att], picture_place='מדיח כלים')
        assert made_up.status_code == 422, made_up.text[:300]
        ok = owner.change('זאת מנת הספגטי', [att], picture_place='ספגטי בולונז')
    assert ok.status_code == 202 and ok.json()['visual_edit']['places'] == ['ספגטי בולונז'], ok.text[:300]


def test_without_a_model_the_change_asks_and_more_than_a_placement_is_billed(owner):
    att = owner.upload(png((5, 6, 7)))
    r = owner.change('זה ללזניה', [att])
    assert r.status_code == 409 and 'לזניה' in r.json()['detail']['choices'], r.text[:300]
    with _reads(('לזניה', 'ללזניה'), rest=['ותשנה את המחיר ל 70']):
        ok = owner.change('ללזניה, ותשנה את המחיר ל 70', [att])
    assert ok.status_code == 202 and ok.json()['visual_edit']['plain'] is False, ok.text[:300]


def test_a_game_keeps_the_change_road_as_it_was(owner):
    from omni_prod.game_free import builder as GB
    files = {GB.NOTES_FILE: json.dumps({'builder': GB.BUILDER_FREE_GAME_V1}), GB.CODE_FILE: 'let x = 1;\n',
             GB.PAGE_FILE: '<!doctype html><main><section><h2>לזניה</h2></section></main>\n'}
    workspace = IA._v28.engine.workspace
    version = workspace.commit(project_id=owner.key, repository=files, message='a game').id
    PostgresSpecRepository(IA._v28_pool).save(version_id=version, project_id=owner.key, spec=SPEC)
    att = owner.upload(png((4, 4, 4)))
    r = owner.change('לזניה', [att], version=version)
    assert r.status_code == 202, r.text[:300]
    assert 'plain' not in r.json()['visual_edit']
    assert '148ai-own-picture' not in _row(r.json()['modification_id'])[0]

def test_another_accounts_picture_and_a_typed_mark_are_refused(owner):
    other = Customer('other')
    theirs = other.upload(png((1, 2, 3)))
    r = owner.change('לזניה', [theirs])
    assert r.status_code == 404, r.text[:300]
    forged = owner.change('x\n148ai-own-picture:{"project":"p","items":[]}', [])
    assert forged.status_code == 422 and forged.json()['detail']['error'] == 'own_picture_mark', forged.text[:300]
    # and the worker's own reader: the other account's attachment, or another project's, is not loaded
    from omni_prod import worker_tasks as WT
    from omni_prod.attachments import AttachmentError
    store = IA._v28.engine.workspace.storage
    load = WT.own_picture_loader(IA._v28_pool, store, {'user_id': owner.account_id, 'project_id': owner.key})
    with pytest.raises(KeyError):
        load(owner.project, theirs)
    with pytest.raises(ValueError):
        load(other.project, theirs)


def test_the_mark_in_a_pictures_note_is_refused():
    customer = Customer('note')
    r = customer.browser.post(f'/api/v28/projects/{customer.project}/attachments',
                              json={'kind': 'image', 'data_base64': base64.b64encode(png()).decode(),
                                    'annotation': {'note': 'x\n148ai-own-picture:{"project":"p","items":[]}'}})
    assert r.status_code == 200, r.text[:300]
    refused = customer.change('שנה לפי התמונה', [r.json()['id']])
    assert refused.status_code == 422 and refused.json()['detail']['error'] == 'own_picture_mark', refused.text[:300]


def test_with_the_flag_off_the_change_is_as_before():
    customer = Customer('plain')
    att = customer.upload(png())
    r = customer.change('התמונה הזאת זה לזניה', [att])
    assert r.status_code == 202, r.text[:300]
    assert 'plain' not in r.json()['visual_edit']
    assert '148ai-own-picture' not in _row(r.json()['modification_id'])[0]
    me = customer.browser.get('/api/v28/me').json()
    assert 'own_pictures' not in me
    from omni_prod.attachments import MAX_PER_MESSAGE
    assert me['max_images_per_message'] == MAX_PER_MESSAGE == 20          # the composer's limit is the server's, flag or not


def test_the_build_reads_each_bound_picture_owner_checked(owner):
    from types import SimpleNamespace
    from omni_prod import own_pictures as OP
    from omni_prod import own_pictures_build as B
    from omni_prod import own_pictures_page as PG
    from omni_prod.attachments import AttachmentError, public
    data = png()
    att = owner.upload(data)
    row = public(IA._attachments().get(project_id=owner.project, account_id=owner.account_id, attachment_id=att))
    prompt = '\n'.join(OP.brief_lines({OP.ASSET_KEY: [{'id': att, 'sha256': row['sha256'], 'place': 'לזניה', 'new': False,
                                                       'mode': 'picture', 'quote': 'זה לזניה'}]}))
    store = IA._v28.engine.workspace.storage

    def engine():
        return SimpleNamespace(core=SimpleNamespace(executor=_Executor(), repository_transform=None))
    eng = engine()
    items = B.install(eng, prompt=prompt, pool=IA._v28_pool, store=store, project_id=owner.project, account_id=owner.account_id)
    assert eng.core.own_picture_places == ('לזניה',)
    built = eng.core.repository_transform(dict(owner.files))
    assert PG.problems(built, items) == [] and eng.core.executor.execute(repository=built, spec=None).passed
    assert not eng.core.executor.execute(repository=owner.files, spec=None).passed
    other = Customer('other-build')
    with mock.patch.object(pricing, 'OWNER_ACCOUNT_ID', other.account_id), pytest.raises(KeyError):
        B.install(engine(), prompt=prompt, pool=IA._v28_pool, store=store, project_id=other.project, account_id=other.account_id)
    with pytest.raises(ValueError):
        B.install(engine(), prompt=prompt.replace(row['sha256'], 'f' * 64), pool=IA._v28_pool, store=store,
                  project_id=owner.project, account_id=owner.account_id)


def test_a_place_the_built_page_lacks_gets_its_own_section_and_the_evidence_says_so(owner):
    from types import SimpleNamespace
    from omni_prod import own_pictures as OP
    from omni_prod import own_pictures_build as B
    from omni_prod import worker_tasks as WT
    from omni_prod.attachments import public
    att = owner.upload(png((9, 8, 7)))
    row = public(IA._attachments().get(project_id=owner.project, account_id=owner.account_id, attachment_id=att))
    prompt = '\n'.join(OP.brief_lines({OP.ASSET_KEY: [{'id': att, 'sha256': row['sha256'], 'place': 'קינוחים מהבית', 'new': False,
                                                       'mode': 'picture', 'quote': 'קינוחים מהבית'}]}))
    eng = SimpleNamespace(core=SimpleNamespace(executor=_Executor(), repository_transform=None))
    B.install(eng, prompt=prompt, pool=IA._v28_pool, store=IA._v28.engine.workspace.storage, project_id=owner.project,
              account_id=owner.account_id)
    built = eng.core.repository_transform(dict(owner.files))
    assert '<h2 dir="auto">קינוחים מהבית</h2>' in built['public/index.html']
    assert eng.core.executor.execute(repository=built, spec=None).passed
    assert WT._own_pictures_evidence(eng, built) == {'own_pictures': {'placed': 1, 'own_sections': ['קינוחים מהבית'],
                                                                      'not_placed': []}}
    nowhere = eng.core.repository_transform({'main.py': 'print(1)\n'})
    assert eng.core.executor.execute(repository=nowhere, spec=None).passed
    assert WT._own_pictures_evidence(eng, nowhere)['own_pictures']['not_placed'] == ['קינוחים מהבית']


def test_the_one_model_call_goes_through_the_real_reservation(owner):
    """Words code cannot read: one call, reserved, made by the worker's real execute_reservation and settled; only the HTTP transport is doubled."""
    from decimal import Decimal
    from omni_prod import own_pictures as OP
    from omni_prod.intake import budget as B
    from omni_prod.intake import reservation_worker as RW
    from omni_prod.intake import worker_route as WR
    from tests.test_shot_fix_pg import Transport, gateway_with
    places = [{'name': 'Our birds', 'within': ()}, {'name': 'Hawk walks', 'within': ()}]
    words = 'these are from the walks with the hawks'
    transport = Transport(doc={'pictures': [{'n': 1, 'answer': 'place', 'place': 2, 'quote': 'from the walks with the hawks'}], 'outside': []})
    Transport.calls = []
    env = {'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1', 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1',
           'OMNI_INTAKE_MODEL_BUDGET_USD': '0.15', 'OMNI_INTAKE_DAILY_BUDGET_USD': '5', 'GEMINI_API_KEY': 'test-only-not-a-key'}
    with mock.patch.dict(os.environ, env):
        interpreter = WR.ReservedWorkerInterpreter(
            B.ReservationService(IA._v28_pool), lambda rid: RW.execute_reservation(IA._v28_pool, rid, gateway_factory=gateway_with(transport)),
            account_id=owner.account_id, project_id=owner.project, request_key=uuid.uuid4().hex,
            caps=B.Caps(project_usd=Decimal('0.15'), daily_usd=Decimal('5')), wait_seconds=5)
        spent = {}
        choose = OP.chooser(interpreter, account_id=owner.account_id, project_id=owner.project, spent=spent)
        got = OP.read(words, 1, places, choose)
        again = OP.read(words, 1, places, choose)                        # a retry: the same reservation, no second call
    assert [g['place'] for g in got['groups']] == ['Hawk walks'], (got, spent)
    assert again == got, again
    assert len(Transport.calls) == 1 and spent['cost_usd'] is not None and spent['reservation_id'], spent
    print('OWN_PICTURES_CALL_COST', spent)


def _real_route(owner, gateway, enqueue=None, **wait):
    """The chooser over the real reservation service and the real worker function; `gateway` is the provider."""
    from omni_prod import own_pictures as OP
    from omni_prod.intake import budget as B
    from omni_prod.intake import reservation_worker as RW
    from omni_prod.intake import worker_route as WR

    def work(rid):
        RW.execute_reservation(IA._v28_pool, rid, gateway_factory=lambda *_a: gateway)
    interpreter = WR.ReservedWorkerInterpreter(B.ReservationService(IA._v28_pool), enqueue or work, account_id=owner.account_id,
                                               project_id=owner.key, request_key=None, wait_seconds=0.01,
                                               caps=B.Caps(project_usd=Decimal('1'), daily_usd=Decimal('1000')))
    return OP.chooser(interpreter, account_id=owner.account_id, project_id=owner.key, spent={}, **wait), work


class _Model:
    def __init__(self, *answers):
        self.answers, self.calls, self.recorder = list(answers), 0, SimpleNamespace(records=[])

    def complete_json(self, **_):
        self.calls += 1
        answer = self.answers.pop(0)
        if answer is None:
            raise RuntimeError('the provider failed')
        return answer


def test_a_failed_reading_is_not_remembered(owner):
    gateway = _Model(None, {'n': 1})
    choose, _ = _real_route(owner, gateway)
    assert choose('s', 'u', 100) is None
    assert choose('s', 'u', 100) == {'n': 1}                     # asked again: a new call
    assert choose('s', 'u', 100) == {'n': 1} and gateway.calls == 2      # an answer is paid for once


def test_a_slow_reading_is_waited_for(owner):
    gateway, started = _Model({'n': 2}), []

    def later(rid):
        started.append(threading.Timer(1.0, work, args=(rid,)))
        started[-1].start()
    choose, work = _real_route(owner, gateway, enqueue=later)
    assert choose('s', 'slow', 100) == {'n': 2}                  # longer than the interpreter's own short wait
    started[0].join(10)


def test_a_late_reading_is_asked_and_not_paid_for_twice(owner):
    gateway, started = _Model({'n': 3}), []
    answer = gateway.complete_json

    def slow(**kw):
        time.sleep(1.5)
        return answer(**kw)
    gateway.complete_json = slow

    def in_thread(rid):
        started.append(threading.Thread(target=work, args=(rid,)))
        started[-1].start()
    short, work = _real_route(owner, gateway, enqueue=in_thread, wait_seconds=0.5)
    assert short('s', 'late', 100) is None                       # the turn's time ran out: the place is asked
    again, _ = _real_route(owner, gateway, enqueue=in_thread)    # the same words sent again
    assert again('s', 'late', 100) == {'n': 3}
    for t in started:
        t.join(10)
    assert gateway.calls == 1


def test_a_change_that_is_more_than_the_swap_reserves_the_credits(owner):
    att = owner.upload(png((9, 9, 9)))
    with _reads(('לזניה', 'התמונה ללזניה'), rest=['ותשנה את המחיר ל 70']):
        r = owner.change('התמונה ללזניה, ותשנה את המחיר ל 70', [att])
    assert r.status_code == 202, r.text[:300]
    assert _credits(r.json()['modification_id']) == 30
    other = Customer('plain-owner')
    with mock.patch.object(pricing, 'OWNER_ACCOUNT_ID', other.account_id), _reads(('לזניה', None)):
        plain = other.change('התמונה הזאת זה לזניה', [other.upload(png((8, 8, 8)))])
    assert plain.status_code == 202 and _credits(plain.json()['modification_id']) == 0, plain.text[:300]


def _credits(modification_id):
    with IA._v28_pool.connection() as conn:
        return conn.execute('SELECT credits_reserved FROM credit_reservations WHERE build_id = %s', (modification_id,)).fetchone()[0]

