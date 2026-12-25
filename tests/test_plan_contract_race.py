"""Plan preview: two overlapping requests for one project must not give the customer a 500 (2026-12-21).

Production, read-only runtime logs, 2026-12-21 20:44-20:52 UTC: POST /api/v28/projects/{id}/build-contracts answered an
unhandled 500 "build contract revisions must be monotonic: expected 4, got 3" (4 times, 2 projects). build_plan_preview
read latest(), compiled latest+1 and saved; the repository (correctly) refused the loser of a race and nothing caught
it. The fix retries the conflict (at most PLAN_SAVE_ATTEMPTS, only BuildContractConflict) and then answers 409
plan_busy. These tests drive the REAL repositories, the REAL build_plan_preview and the REAL route; the competing
revision is inserted by a thin subclass of the real repository between latest() and save()."""
from __future__ import annotations

import logging
import os
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from omni_prod.build_contract_repository import (BuildContractConflict, MemoryBuildContractRepository,
                                                 PostgresBuildContractRepository)
from omni_prod.creator_plan import PLAN_SAVE_ATTEMPTS, PlanBusy, build_plan_preview
from omni_prod.persistence import decision_line
from omni_prod.product_architect import ProductArchitect

PROMPT = ('Build a simple static page for a flower shop, no login, no personal data.\n'
          '--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
          'Sign-in: NONE. Do not add login, sessions, users or roles.\n'
          'Do not store personal or contact details of people.\n' + decision_line('none'))
QUOTE = SimpleNamespace(total_authorized_variable_usd=0)


def preview(repo, project='p', prompt=PROMPT):
    return build_plan_preview(architect=ProductArchitect(), repository=repo, project_id=project, prompt=prompt,
                              economics=lambda: QUOTE, durable_backend=True,
                              infrastructure_readiness={'kinds': {}}, image_readiness={'status': 'PARTIAL'})


class _Racing(MemoryBuildContractRepository):
    """The real repository; a competing request saves the next revision between this request's latest() and save()
    for the first `races` saves."""

    def __init__(self, races):
        super().__init__()
        self.races, self.saves, self.rival = races, 0, ProductArchitect()

    def save(self, contract):
        self.saves += 1
        if self.races > 0:
            self.races -= 1
            nxt = self.rival.compile(PROMPT, project_id=contract.project_id, contract_version=contract.contract_version)
            super().save(nxt)
        super().save(contract)


class RetryOnConflict(unittest.TestCase):
    def test_one_lost_race_is_retried_once_and_takes_the_next_version(self):
        repo = _Racing(races=1)
        with self.assertLogs('omni_prod.creator_plan', level='INFO') as logs:
            result = preview(repo)
        self.assertEqual(repo.saves, 2)
        self.assertEqual([c.contract_version for c in repo.list_revisions('p')], [1, 2])
        self.assertEqual(result['contract']['contract_version'] if 'contract' in result else
                         repo.latest('p').contract_version, 2)
        self.assertEqual(len([m for m in logs.output if 'plan_contract_conflict project=p attempt=1/' in m]), 1)

    def test_a_conflict_on_every_attempt_is_plan_busy_after_exactly_the_bound(self):
        repo = _Racing(races=99)
        with self.assertRaises(PlanBusy):
            preview(repo)
        self.assertEqual(repo.saves, PLAN_SAVE_ATTEMPTS)
        self.assertEqual(PLAN_SAVE_ATTEMPTS, 3)

    def test_an_unrelated_value_error_is_not_retried_and_not_swallowed(self):
        class Broken(MemoryBuildContractRepository):
            saves = 0

            def save(self, contract):
                Broken.saves += 1
                raise ValueError('cannot save build contract with invalid fingerprint')
        with self.assertRaisesRegex(ValueError, 'invalid fingerprint') as cm:
            preview(Broken())
        self.assertNotIsInstance(cm.exception, (PlanBusy, BuildContractConflict))
        self.assertEqual(Broken.saves, 1)

    def test_a_plain_value_error_with_the_conflict_wording_is_not_a_conflict(self):
        class Plain(MemoryBuildContractRepository):
            saves = 0

            def save(self, contract):
                Plain.saves += 1
                raise ValueError('build contract revisions must be monotonic')   # same words, not the dedicated type
        with self.assertRaises(ValueError) as cm:
            preview(Plain())
        self.assertNotIsInstance(cm.exception, PlanBusy)
        self.assertEqual(Plain.saves, 1)

    def test_both_real_repository_conflicts_are_the_dedicated_type(self):
        repo = MemoryBuildContractRepository()
        c1 = ProductArchitect().compile(PROMPT, project_id='p', contract_version=1)
        repo.save(c1)
        with self.assertRaises(BuildContractConflict):
            repo.save(ProductArchitect().compile(PROMPT, project_id='p', contract_version=1))
        with self.assertRaises(BuildContractConflict):
            repo.save(ProductArchitect().compile(PROMPT, project_id='p', contract_version=3))
        self.assertTrue(issubclass(BuildContractConflict, ValueError))


class TheRoute(unittest.TestCase):
    def post(self, repo, lang=''):
        from fastapi.testclient import TestClient
        from omni_prod import investor_app as IA
        from omni_prod.pricing import PLAN_CATALOG, PlanCode
        subs = SimpleNamespace(plan_for=lambda uid: PLAN_CATALOG[PlanCode.AMATEUR], authorize=lambda **kw: SimpleNamespace(allowed=True))
        with mock.patch.object(IA, '_v28_bearer', lambda r: 'tok'), \
                mock.patch.object(IA._v28, 'resolve_project_key', lambda **kw: (mock.Mock(id='u1'), 'k')), \
                mock.patch.object(IA._v28, 'subscriptions', subs), \
                mock.patch.object(IA._v28, 'subscription', lambda token: {}), \
                mock.patch.object(IA, '_internal_qa_funding', lambda aid: (None, False)), \
                mock.patch.object(IA, '_m5_cost_inputs', lambda *a, **kw: ()), \
                mock.patch.object(IA, '_m5_build_economics_quote', lambda *a, **kw: SimpleNamespace(total_authorized_variable_usd=0)), \
                mock.patch.object(IA, '_async_build_mode', lambda: True), \
                mock.patch.object(IA, '_require_durable_backend', lambda purpose: None), \
                mock.patch.object(IA, '_v28_pool', None), \
                mock.patch.object(IA, '_memory_build_contracts', repo):
            return TestClient(IA.app, raise_server_exceptions=False).post(
                f'/api/v28/projects/p/build-contracts{lang}', json={'prompt': PROMPT})

    def test_a_lost_race_still_answers_200_through_the_real_route(self):
        r = self.post(_Racing(races=1))
        self.assertEqual(r.status_code, 200, r.text)

    def test_every_attempt_lost_is_a_readable_409_not_a_500(self):
        r = self.post(_Racing(races=99))
        self.assertEqual(r.status_code, 409, r.text)
        d = r.json()['detail']
        self.assertEqual(d['error'], 'plan_busy')
        self.assertIn('התוכנית מתעדכנת ברגע זה', d['message'])
        for leak in ('monotonic', 'contract', 'expected', 'Traceback'):
            self.assertNotIn(leak, r.text)

    def test_the_english_customer_gets_english(self):
        r = self.post(_Racing(races=99), '?lang=en')
        self.assertEqual((r.status_code, r.json()['detail']['error']), (409, 'plan_busy'))
        self.assertIn('try again', r.json()['detail']['message'])

    def test_an_unrelated_value_error_is_still_an_error_not_a_409(self):
        class Broken(MemoryBuildContractRepository):
            def save(self, contract):
                raise ValueError('cannot save build contract with invalid fingerprint')
        self.assertEqual(self.post(Broken()).status_code, 500)


DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()


class RealPostgresConcurrency(unittest.TestCase):
    """Two threads, one project, the real PostgresBuildContractRepository: both plans succeed, versions are 1 and 2.
    Runs in intake-budget-pg; skipped without M4D2_DATABASE_URL."""

    @classmethod
    def setUpClass(cls):
        if not DATABASE_URL:
            raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
        import pathlib
        import psycopg
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        root = pathlib.Path(__file__).resolve().parents[1]
        cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        cls.dbname = f'pcr_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, discover_migrations(root / 'infra' / 'postgres'))
            conn.commit()
        cls.pool = DatabasePool(cls.url)

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    def test_two_overlapping_plans_for_one_project_both_succeed(self):
        import threading
        project, owner = 'prj_race_' + uuid.uuid4().hex[:8], 'usr_' + uuid.uuid4().hex[:8]
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO creator_accounts (id, email, password_hash, salt_b64) VALUES (%s,%s,%s,%s)',
                         (owner, f'{owner}@example.com', 'x', 'x'))
            conn.execute("INSERT INTO creator_projects (id, owner_id, title) VALUES (%s, %s, 't')", (project, owner))
            conn.commit()
        repo = PostgresBuildContractRepository(self.pool)
        barrier, out = threading.Barrier(2), []

        class Gated(PostgresBuildContractRepository):
            def latest(self, project_id):
                got = super().latest(project_id)
                try:
                    barrier.wait(timeout=10)      # both threads have read the same latest before either saves
                except threading.BrokenBarrierError:
                    pass
                return got

        def run():
            try:
                preview(Gated(self.pool), project=project)
                out.append('ok')
            except Exception as exc:               # noqa: BLE001 - the test reports what each thread got
                out.append(repr(exc))
        threads = [threading.Thread(target=run) for _ in range(2)]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        self.assertEqual(out, ['ok', 'ok'], out)
        self.assertEqual([c.contract_version for c in repo.list_revisions(project)], [1, 2])


if __name__ == '__main__':
    unittest.main()
