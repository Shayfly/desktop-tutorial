"""The nightly self-test and the post-deploy stages approve the spec before they ask for a plan (2026-12-27).

Since every new project is on the two-gate flow (investor_app._two_gate_flow_mark), postdeploy_checks.plan_and_build, which
never called POST .../spec-approval, got can_build=false with the blocker spec_not_approved, so the nightly self-test
built nothing. Here the helpers run unchanged against the real app (TestClient), real migrations on real PostgreSQL and a
real Redis queue: register, project, discovery, spec approval, build contract, plan approval and the queued build. What
is replaced: the HTTP socket (TestClient) and the object storage check (no S3 here). No worker runs and no model or paid
call is made. Skipped, reported, without PostgreSQL (M4D2_DATABASE_URL).
Mutations: tests/negative_controls/nightly_spec_approval.json."""
from __future__ import annotations

import os
import unittest
import uuid
from pathlib import Path
from unittest import mock

from omni_prod import nightly_smoke
from omni_prod import postdeploy_checks as pd
from omni_prod.intake import approval_flow as AF

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
REDIS_URL = os.getenv('M4D2_REDIS_URL', '').strip() or 'redis://127.0.0.1:6379/0'
# a business site with a name and no phone or address: its approval asks for the canon tick
CAFE = 'אתר תדמית לקפה נועה בחיפה. שם העסק: קפה נועה.'
TOOL = 'a simple internal tool for my team to track equipment loans, in English, no login, no personal data'


# one database and one platform for the file: investor_app binds some services to its pool when it is first imported
DB: dict = {}
CLEANUPS: list = []


def tearDownModule():
    # its own list: what must be undone is undone when this file ends, under unittest and under pytest alike
    while CLEANUPS:
        CLEANUPS.pop()()


def setUpModule():
    if not DATABASE_URL:
        raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
    try:
        import psycopg
        admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
    except Exception as exc:
        raise unittest.SkipTest(f'BLOCKED: PostgreSQL unreachable ({type(exc).__name__})')
    from omni_prod.migration_runner import apply_migrations
    from omni_prod.migrations import discover_migrations
    dbname = f'ns_{uuid.uuid4().hex[:10]}'
    admin.execute(f'CREATE DATABASE {dbname}')

    def drop():
        admin.execute(f'DROP DATABASE IF EXISTS {dbname} WITH (FORCE)')
        admin.close()
    CLEANUPS.append(drop)
    url = DATABASE_URL.rsplit('/', 1)[0] + '/' + dbname
    with psycopg.connect(url) as conn:
        apply_migrations(conn, discover_migrations(ROOT / 'infra' / 'postgres'))
    # imported before the environment is changed, so that a first import here never leaves the app bound to the database
    # this file drops at its end
    from fastapi.testclient import TestClient
    from omni_prod import investor_app as IA
    env = mock.patch.dict(os.environ, {'OMNI_CREATOR_PERSISTENCE': 'postgres', 'OMNI_DATABASE_URL': url,
                                       'OMNI_REDIS_URL': REDIS_URL})
    env.start()
    CLEANUPS.append(env.stop)
    before = IA._v28_pool
    platform = IA._build_v28_platform()                          # sets IA._v28_pool to this database
    pool = IA._v28_pool
    IA._v28_pool = before
    CLEANUPS.append(pool.close)
    from omni_prod.creator_profiles import PostgresProfileRepository, ProfileService
    for p in (mock.patch.object(IA, '_v28', platform), mock.patch.object(IA, '_v28_pool', pool),
              mock.patch.object(IA, '_profiles', ProfileService(PostgresProfileRepository(pool))),
              mock.patch.object(IA, '_require_durable_backend', lambda purpose: None),     # no object storage here
              mock.patch.object(IA, '_async_build_mode', lambda: True)):
        p.start()
        CLEANUPS.append(p.stop)
    DB.update(pool=pool, client=TestClient(IA.app))


class PG(unittest.TestCase):
    def setUp(self):
        self.sent: list[tuple[str, str, dict | None, int, dict]] = []

        def api(method, path, body=None, token=None, timeout=60.0):
            r = DB['client'].request(method, path, json=body, headers={'Authorization': f'Bearer {token}'} if token else {})
            answer = r.json()
            self.sent.append((method, path.split('?')[0], body, r.status_code, answer))
            return r.status_code, answer
        p = mock.patch.object(pd, 'api', api)
        p.start()
        self.addCleanup(p.stop)
        self.token = pd.new_account({})

    def approvals(self) -> list[dict]:
        return [s[2] for s in self.sent if s[1].endswith('/spec-approval')]

    def messages(self, project):
        from omni_prod.conversation.store import PostgresConversationStore
        return PostgresConversationStore(DB['pool']).messages_for(project, limit=500)

    def build(self, prompt):
        project = pd.new_project(self.token, 'nightly spec approval')
        revision, _ = pd.run_discovery(self.token, project, prompt)
        self.assertTrue(AF.on_two_gate_flow(self.messages(project)), 'a new project is on the two-gate flow')
        return project, pd.plan_and_build(self.token, project, revision, prompt)


class TheSpecIsApprovedBeforeThePlan(PG):
    def test_a_plain_brief_is_approved_without_the_canon_tick_and_the_build_is_queued(self):
        project, built = self.build(TOOL)
        self.assertEqual([a['canon_ack'] for a in self.approvals()], [False])
        self.assertTrue(built['build_id'])
        fingerprint = self.approvals()[0]['brief_fingerprint']
        self.assertTrue(AF.spec_approved(self.messages(project), fingerprint))

    def test_a_brief_with_missing_facts_is_ticked_only_after_the_route_asks(self):
        project, built = self.build(CAFE)
        self.assertEqual([a['canon_ack'] for a in self.approvals()], [False, True])
        self.assertTrue(built['build_id'])
        self.assertTrue(AF.spec_approved(self.messages(project), self.approvals()[-1]['brief_fingerprint']))

    def test_a_refused_approval_raises_and_asks_for_no_plan(self):
        project = pd.new_project(self.token, 'nightly spec approval refused')
        status, view = pd.api('POST', f'/api/v28/projects/{project}/discovery?lang=he',
                              {'prompt': CAFE, 'mode': 'recommend', 'request_key': uuid.uuid4().hex}, self.token)
        self.assertEqual((status, view['complete']), (200, False))
        with self.assertRaisesRegex(RuntimeError, r'^spec not approved: actions=\['):
            pd.plan_and_build(self.token, project, view['brief']['revision'], CAFE)
        self.assertEqual(len(self.approvals()), 3, 'bounded')
        self.assertEqual([s for s in self.sent if s[1].endswith('/build-contracts')], [])

    def test_a_route_that_refuses_the_request_is_named_by_status_and_code(self):
        project = pd.new_project(self.token, 'nightly spec approval 404')
        with self.assertRaisesRegex(RuntimeError, r'^spec read 404$'):
            pd.approve_spec(self.token, project)


class TheSmokeCheckNamesWhyTheModelDidNotAnswer(PG):
    """The real conversation route with the paid route configured and no worker: no provider is ever called."""
    ENV = {'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_VIA_WORKER': '1', 'OMNI_ZERO_COST_MODE': '0',
           'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_INTAKE_MODEL_BUDGET_USD': '0.15', 'OMNI_INTAKE_DAILY_BUDGET_USD': '5',
           'OMNI_INTAKE_WAIT_SECONDS': '1', 'GEMINI_API_KEY': 'test-only-not-a-key'}

    def check(self, **env):
        project = pd.new_project(self.token, 'smoke')
        with mock.patch.dict(os.environ, {**self.ENV, **env}):
            probe = nightly_smoke.Probe(token=self.token, owner_id='', api=pd.api, get_page=None,
                                        smoke_project=lambda: project, build_workers=None, sandbox_health='',
                                        launch_preview=None, sql=None, founder_guards=None)
            return nightly_smoke.check_conversation(probe)

    def test_no_worker_answers(self):
        ok, reason = self.check()
        self.assertFalse(ok)
        self.assertIn('(model_unavailable, סוג: not_in_time)', reason)

    def test_the_queue_is_down(self):
        ok, reason = self.check(OMNI_REDIS_URL='redis://127.0.0.1:1/0')
        self.assertFalse(ok)
        self.assertIn('(model_unavailable, סוג: queue_unavailable)', reason)


if __name__ == '__main__':
    unittest.main()
