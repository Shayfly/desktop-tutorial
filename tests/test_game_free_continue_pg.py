"""OMNI_GAME_CONTINUE over the REAL served app, the REAL worker function and REAL PostgreSQL (the second release review, 2026-12-28).

Run alone (investor_app reads its configuration once, at import):  python -m pytest -q tests/test_game_free_continue_pg.py
Needs M4D2_DATABASE_URL pointing at a database migrated with `python -m omni_prod.migrate`. Skipped, reported, without one.

The routes, the workspace, the changes, the credits, the submission journal and worker_tasks.game_edit_engine_for are the shipped ones. The doubles: the model,
the picture provider's HTTP (urlopen), the verification chain with its browser, and the queue (OMNI_REDIS_URL is a closed port; each queued job is run here).
What is proved, each in the database itself:
  * one addition is bought at a time: while one is QUEUED, neither accepting another proposal nor asking for a plan again starts a second one;
  * an addition whose worker was lost says what was bought and offers its plan again; the retry is a proposal with a new estimate, and only its approval buys;
  * the pictures of a version he rejected are never used again, for the same words too, and the estimate says so;
  * a web host with the flag off refuses to accept an addition, aloud, and nothing changes.
  * the real rights engine judges his own words before anything is bought; the build reads them, and the evidence recorded with them, from the row that asked;
  * a worker with the flag off refuses the mark of an addition: no model reads it and the plan is kept.
Mutations: tests/negative_controls/game_free_continue_pg.json."""
from __future__ import annotations

import contextlib
import json
import os
import sys
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')


def _skip_reason() -> str | None:
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate'
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            missing = [t for t in ('creator_projects', 'modification_requests', 'media_provider_submissions')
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

if _SKIP is None:
    for name in ('OMNI_ENV', 'OMNI_GENERATED_APP_TOKEN_SECRET', 'OMNI_INTAKE_MODEL', 'OMNI_INTAKE_VIA_WORKER', 'OMNI_S3_ENDPOINT', 'OMNI_S3_BUCKET', 'OMNI_SESSION_COOKIE_SECURE',
                 *[n for n in os.environ if n.endswith(('_API_KEY', '_API_TOKEN'))]):
        os.environ.pop(name, None)
    os.environ.update({
        'VERCEL_ENV': 'production', 'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': DATABASE_URL, 'OMNI_SECRET_KEY': 'game-continue-pg-' + 'k' * 40,
        'OMNI_ALLOWED_ORIGINS': ORIGIN, 'OMNI_BILLING_ADMIN_KEY': 'game-continue-pg-billing-admin-key', 'OMNI_REDIS_URL': 'redis://127.0.0.1:1/0',
        'PREVIEW_DOMAIN_TEMPLATE': 'https://{preview_id}.preview.148ai.test'})
    from fastapi.testclient import TestClient

    import app as served
    from omni_prod import investor_app as IA
    from omni_prod import pricing
    from omni_prod import worker_tasks as WT
    from omni_prod.game_free import continue_game as CG
    from omni_prod.memory_adapters import MemoryArtifactStore
    from omni_prod.modification_repository import PostgresModificationRepository
    from omni_prod.rights_ip import RightsEngine
    from omni_prod.spec_repository import PostgresSpecRepository
    from omni_prod.workspace import PostgresProjectWorkspace
    from tests.test_game_free_continue import BEAR, Model, addition, first_build, ran
    from tests.test_game_free_edit import OK_PROBE, SPEC, Q, S
    from tests.test_game_free_sprites import ENV, Transport

    class Gateway(Model):
        """The model of the other files, with the one thing the worker asks of a gateway: the founder's bound is taken."""

        def bind_budget(self, usd):
            return {'usd': str(usd)}

    class ExactKeyStore(MemoryArtifactStore):
        """MemoryArtifactStore with S3ArtifactStore's signature: get_bytes(key, verify=)."""

        def get_bytes(self, key, *, verify=True):
            return super().get_bytes(key)

    IA._v28.engine.workspace = PostgresProjectWorkspace(IA._v28_pool, ExactKeyStore())
    FLAGS = {**ENV, 'OMNI_GAME_CONTINUE': 'owner', 'OMNI_GAME_FREE_EDIT': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}


def _sql(q, args=()):
    with IA._v28_pool.connection() as conn:
        return conn.execute(q, args).fetchall()


class Owner:
    """An account that is the owner for the length of a test, with one built game."""

    def __init__(self, plan):
        self.browser = TestClient(served.app, base_url=ORIGIN, headers={'Origin': ORIGIN, 'Sec-Fetch-Site': 'same-origin'})
        made_up = f'Aa1!{uuid.uuid4().hex}'          # an account of this test only
        reg = self.browser.post('/api/v28/auth/register', json={'email': f'owner-{uuid.uuid4().hex[:10]}@continue.example', 'password': made_up})
        assert reg.status_code == 200, reg.text[:300]
        self.token, self.id = reg.json()['token'], reg.json()['user']['id']
        sub = TestClient(served.app).post('/api/v28/admin/subscription', json={'user_id': self.id, 'plan': 'business'},
                                          headers={'Authorization': 'Bearer ' + self.token, 'X-148AI-Billing-Admin-Key': 'game-continue-pg-billing-admin-key'})
        assert sub.status_code == 200, sub.text[:300]
        self.model, self.transport = Gateway(plan=plan), Transport()
        self.project, self.key = self.new_project()

    def new_project(self):
        project = self.browser.post('/api/v28/projects', json={'title': 'Gates'}).json()['id']
        _, key = IA._v28.resolve_project_key(token=self.token, project_id=project)
        version = IA._v28.engine.workspace.commit(project_id=key, repository={**first_build(), 'owner.txt': project}, message='the game').id
        PostgresSpecRepository(IA._v28_pool).save(version_id=version, project_id=key, spec=SPEC)
        return project, key

    def head(self):
        return IA._v28.engine.workspace.current(self.key).id

    def ask(self, words):
        return self.browser.post(f'/api/v28/projects/{self.project}/versions/{self.head()}/modifications?lang=en', json={'followup': words})

    def decide(self, modification_id, what='accept'):
        return self.browser.post(f'/api/v28/projects/{self.project}/modifications/{modification_id}/{what}?lang=en', json={})

    def status(self, modification_id):
        return self.browser.get(f'/api/v28/projects/{self.project}/modifications/{modification_id}?lang=en').json()

    def latest(self):
        return self.browser.get(f'/api/v28/projects/{self.project}/modifications/latest?lang=en').json()

    def work(self, modification_id):
        """The worker takes the job: its real function, with the real engine of a game's change."""
        def factory(**kw):
            real = CG.art_plans
            with mock.patch.object(CG, 'art_plans', lambda *a, **k: real(*a, **{**k, 'urlopen': self.transport})), mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', lambda *a, **k: None):
                engine = WT.game_edit_engine_for(**kw)
            engine.verification, engine.probe = (lambda attach: attach(SimpleNamespace())), (lambda page, files=None: OK_PROBE)
            return engine
        checked = lambda files, sandbox, *, trace, stages, bot=(), script=(), save=None: {'trace': ran(), 'stages': [{'k': k, 'errors': [], 'loaded': True, 'used': True} for k in stages], 'bot': []}
        nobody = SimpleNamespace()
        with mock.patch.object(CG, 'stages_check', checked), contextlib.suppress(Exception):          # a failed job writes its ending and raises (the queue sees it)
            WT._run_modification_job(modification_id, jobs=PostgresModificationRepository(IA._v28_pool), spec_repo=PostgresSpecRepository(IA._v28_pool),
                                     workspace=IA._v28.engine.workspace, subscriptions=IA._v28.subscriptions, components_factory=lambda: (nobody, nobody, nobody, nobody, self.model),
                                     quality_fn=lambda **k: Q(), security_fn=lambda repo: S(), rights_engine=RightsEngine(), game_edit_factory=factory)
        return _sql('SELECT status FROM modification_requests WHERE id = %s', (modification_id,))[0][0]

    def proposed(self, words='add a bear'):
        sent = self.ask(words)
        assert sent.status_code == 202, sent.text[:400]
        assert self.work(sent.json()['modification_id']) == 'READY_FOR_REVIEW', self.status(sent.json()['modification_id'])
        return sent.json()['modification_id']

    def accepted(self, words='add a bear'):
        """Ask, read the estimate, approve: the change that builds it is queued. (its id)"""
        got = self.decide(self.proposed(words))
        assert got.status_code == 200 and got.json()['build_modification_id'], got.text[:400]
        return got.json()['build_modification_id']

    def rows(self):
        return _sql('SELECT id, status, followup FROM modification_requests WHERE project_id = %s ORDER BY created_at', (self.key,))

    def addition(self, modification_id):
        return self.status(modification_id)['evidence']['game_addition']


@pytest.fixture
def owner():
    with mock.patch.dict(os.environ, FLAGS):
        who = Owner(addition(roles=[BEAR]))
        with mock.patch.object(pricing, 'OWNER_ACCOUNT_ID', who.id):
            yield who


@pytest.fixture(scope='module', autouse=True)
def _pool():
    yield
    IA._v28_pool.close()


def lost(modification_id):
    """The worker died: nobody wrote an ending, and the maintenance closed the change (worker_lost, no evidence)."""
    _sql("UPDATE modification_requests SET status = 'FAILED', error_code = 'worker_lost', evidence_json = '{}' WHERE id = %s RETURNING id", (modification_id,))


def test_while_one_addition_is_queued_no_second_one_starts(owner):
    first = owner.accepted()
    assert [r[1] for r in owner.rows()] == ['ACCEPTED', 'QUEUED']
    mark = owner.rows()[-1][2]
    same = owner.ask(mark)          # an old page, or "try again", for the plan that is already queued: the same change
    assert same.status_code == 202 and same.json()['modification_id'] == first and len(owner.rows()) == 2
    other = owner.ask(CG.mark('c' * 64))
    assert other.status_code == 409 and other.json()['detail']['error'] == 'addition_pending' and len(owner.rows()) == 2
    second = owner.proposed('add another bear')          # a proposal buys nothing, so it may be asked; accepting it is refused
    head = owner.head()
    for status in ('QUEUED', 'RUNNING'):
        _sql('UPDATE modification_requests SET status = %s WHERE id = %s RETURNING id', (status, first))
        got = owner.decide(second)
        assert got.status_code == 409 and got.json()['detail']['error'] == 'addition_pending', (status, got.text[:300])
        assert owner.head() == head and owner.status(second)['status'] == 'READY_FOR_REVIEW' and len(owner.rows()) == 3 and owner.transport.calls == []
    owner.project, owner.key = owner.new_project()          # another game of his is not held by it
    assert owner.accepted()


def test_a_lost_worker_says_what_was_bought_and_the_same_plan_is_offered_and_finished(owner):
    owner.model.plan = addition(roles=[BEAR, {**BEAR, 'role': 'owl', 'look': 'a grey owl'}])
    owner.transport.fail_on = {2}
    build = owner.accepted('add a bear and an owl')
    assert owner.work(build) == 'FAILED' and len(owner.transport.calls) == 2
    said = owner.addition(build)
    assert said['receipt']['items'] == ['bear'] and said['receipt']['unanswered'] == ['owl'] or said['receipt']['items'] == ['owl'] and said['receipt']['unanswered'] == ['bear'], said
    lost(build)
    again = owner.addition(build)
    assert {k: again['receipt'][k] for k in ('items', 'unanswered', 'usd')} == {k: said['receipt'][k] for k in ('items', 'unanswered', 'usd')} and again['again'] == said['again']
    assert owner.latest()['addition_ended'] is True
    sent = owner.ask(CG.mark(again['again']))          # the button
    assert sent.status_code == 202 and owner.rows()[-1][2] == CG.again_mark(again['again']), 'an estimate is asked for, not a build'
    offer = sent.json()['modification_id']
    assert owner.work(offer) == 'READY_FOR_REVIEW' and len(owner.transport.calls) == 2, 'nothing is bought before he approves'
    told = ' '.join(owner.addition(offer)['lines'])
    assert f"not paid again: {said['receipt']['items'][0]}." in told and '0.0336 USD' in told and 'charged twice' in told, told
    got = owner.decide(offer)
    assert got.status_code == 200, got.text[:300]
    second = got.json()['build_modification_id']
    assert owner.work(second) == 'READY_FOR_REVIEW', owner.status(second)
    done = owner.addition(second)
    assert len(owner.transport.calls) == 3 and done['receipt']['items'] == ['bear', 'owl'] and Decimal(done['receipt']['usd']) == Decimal('0.0336'), 'this approval paid for one picture'
    assert _sql("SELECT count(*) FROM media_provider_submissions WHERE idempotency_key LIKE %s", (done['journal'] + ':%',))[0][0] == 3


def test_the_pictures_of_a_rejected_version_are_bought_anew_and_the_plan_is_over(owner):
    build = owner.accepted()
    assert owner.work(build) == 'READY_FOR_REVIEW' and len(owner.transport.calls) == 1
    journal, mods = owner.addition(build)['journal'], PostgresModificationRepository(IA._v28_pool)
    assert mods.addition_standing(owner.key, journal) == {'READY_FOR_REVIEW'}
    source = next(r for r in _sql('SELECT source_version_id FROM modification_requests WHERE id = %s', (build,)))[0]
    assert mods.addition_standing(owner.key, journal, source) == {'READY_FOR_REVIEW'} and mods.addition_standing(owner.key, journal, 'ver_restored') == set()
    assert owner.decide(build, 'reject').status_code == 200
    assert mods.addition_standing(owner.key, journal) == {'REJECTED'} and mods.addition_standing('another-project', journal) == set() and mods.addition_standing(owner.key, 'gadd-x') == set()
    old = next(r[2] for r in owner.rows() if r[0] == build)
    retry = owner.ask(old)
    assert owner.work(retry.json()['modification_id']) == 'FAILED' and 'rejected a version of this plan' in owner.status(retry.json()['modification_id'])['error_message']
    same = owner.proposed()          # the same words
    assert 'The pictures of the version you rejected are not used here (bear)' in ' '.join(owner.addition(same)['lines'])
    assert len(owner.transport.calls) == 1
    assert owner.work(owner.decide(same).json()['build_modification_id']) == 'READY_FOR_REVIEW' and len(owner.transport.calls) == 2


def test_a_web_host_with_the_flag_off_refuses_the_approval_aloud_and_changes_nothing(owner):
    waits, head = owner.proposed(), owner.head()
    with mock.patch.dict(os.environ, {'OMNI_GAME_CONTINUE': 'off'}):
        got = owner.decide(waits)
    assert got.status_code == 503 and got.json()['detail']['error'] == 'addition_not_started' and 'was not started' in got.json()['detail']['messages']['en']
    assert owner.head() == head and [r[1] for r in owner.rows()] == ['READY_FOR_REVIEW']
    assert owner.decide(waits).json()['build_modification_id'], 'and the same proposal is accepted once the flag is on'


def test_a_name_that_is_someone_elses_is_refused_by_the_real_gate_before_anything_is_bought(owner):
    """The probe of the third review: a neutral summary, the real rights engine, the real worker."""
    sent = owner.ask('add an enemy like Mario from Nintendo').json()['modification_id']
    assert owner.work(sent) == 'FAILED' and owner.transport.calls == []
    got = owner.status(sent)
    assert got['error_code'] == 'game_addition' and 'the request mentions "Mario from Nintendo"' in got['error_message'] and 'again' not in str(got['evidence'].get('game_addition'))


def test_the_build_reads_the_words_and_their_evidence_from_the_row_that_asked(owner):
    """A request that followed an answered question: the row holds both messages, the plan the digest of that text, and the row of the mark holds no evidence of its own."""
    owner.model.plan = {'question': 'Which animal?'}
    first = owner.ask('add an animal').json()['modification_id']
    assert owner.work(first) == 'FAILED' and owner.status(first)['error_code'] == 'game_question'
    owner.model.plan = addition(roles=[{**BEAR, 'quote': 'a bear'}])
    asking = owner.ask('a bear').json()['modification_id']
    text = CG.answered('add an animal', 'Question: Which animal?', 'a bear')
    _sql("UPDATE modification_requests SET rights_evidence_json = '[{\"id\": \"e1\", \"right_kind\": \"copyright\", \"subject\": \"x\", \"evidence_type\": \"license\", \"scope\": \"all\"}]' WHERE id = %s RETURNING id", (asking,))
    assert owner.work(asking) == 'READY_FOR_REVIEW', owner.status(asking)
    build = owner.decide(asking).json()['build_modification_id']
    row = _sql('SELECT followup, rights_evidence_json FROM modification_requests WHERE id = %s', (build,))[0]
    assert CG.MARK.fullmatch(row[0]) and row[1] == [], 'the evidence never travels without its text'
    asked = []

    class Seen(RightsEngine):
        def assess(self, prompt, **kw):
            asked.append((prompt, [e.id for e in kw['evidence']]))
            return super().assess(prompt, **kw)
    with mock.patch.object(sys.modules[__name__], 'RightsEngine', Seen):
        assert owner.work(build) == 'READY_FOR_REVIEW', owner.status(build)
    assert asked[0] == asked[-1] == (text, ['e1']) and owner.model.calls[-1]['change_request'].startswith(text + '\n')
    assert not any('148ai-game-add' in json.dumps(c) for c in owner.model.calls)
    _sql("UPDATE modification_requests SET followup = 'add a wolf' WHERE id = %s RETURNING id", (asking,))          # the row no longer holds the text of the plan
    _sql("UPDATE modification_requests SET status = 'QUEUED' WHERE id = %s RETURNING id", (build,))
    bought = len(owner.transport.calls)
    assert owner.work(build) == 'FAILED' and 'was not found' in owner.status(build)['error_message'] and len(owner.transport.calls) == bought


def test_a_worker_with_the_flag_off_refuses_the_mark_and_the_plan_is_kept(owner):
    build = owner.accepted()
    asked = len(owner.model.calls)
    for off in ({'OMNI_GAME_CONTINUE': 'off'}, {'OMNI_GAME_CONTINUE': 'off', 'OMNI_GAME_FREE_EDIT': 'off'}):          # the game road off too: the general road must not read it either
        _sql("UPDATE modification_requests SET status = 'QUEUED' WHERE id = %s RETURNING id", (build,))
        with mock.patch.dict(os.environ, off):
            assert owner.work(build) == 'FAILED'
        assert 'was not started' in owner.status(build)['error_message'] and len(owner.model.calls) == asked and owner.transport.calls == []
    again = owner.ask(CG.mark(owner.addition(build)['again'])).json()['modification_id']          # the flag is on again: the kept plan is offered
    assert owner.work(again) == 'READY_FOR_REVIEW', owner.status(again)
