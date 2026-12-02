"""The owner, 2026-11-29: "measure every change, so we know how to estimate the customer's cost in the future", on the real path
and real PostgreSQL (runs in intake-budget-pg; skipped elsewhere without M4D2_DATABASE_URL).

What is proved:
  * a new build, a billable modification, a free repair, a modification whose cost could not be measured, a conversation turn and
    a direction sketch are each read back by `owner_costs.usage_by_account_action` per account and action type, with the measured
    cost (non-zero), the credits charged / given back from the real reservation, and the unmeasured ones COUNTED, never added as 0;
  * the changes ran through the real `_run_modification_job`, the real PostgresModificationRepository, the real credit reservation
    (`admit_modification`) and the real settlement, so the `measurement` evidence is what the worker wrote, not a hand-made row;
  * the customer's view of a change (`strip_internal_economics`, the function of the modification status route) carries no
    `measurement` and no cost field, and a customer's account is refused the usage route (403), no session gets 401.
"""
from __future__ import annotations

import os
import pathlib
import unittest
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
FOUNDER = 'usr_GCWlMxENgr9vpwph'          # pricing._FOUNDER_DEFAULT (not a secret)


class UsageOnTheRealPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DATABASE_URL:
            raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
        import psycopg
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        from omni_prod.subscription_store import PostgresSubscriptionService
        root = pathlib.Path(__file__).resolve().parents[1]
        cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        cls.dbname = f'usg_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, discover_migrations(root / 'infra' / 'postgres'))
        cls.pool = DatabasePool(cls.url)
        cls.subs = PostgresSubscriptionService(pool=cls.pool)
        cls.customer = f'usr_{uuid.uuid4().hex[:10]}'
        cls.other = f'usr_{uuid.uuid4().hex[:10]}'
        with cls.pool.connection() as conn:
            for user in (cls.customer, cls.other):
                conn.execute('INSERT INTO creator_accounts (id, email, password_hash, salt_b64) VALUES (%s,%s,%s,%s)',
                             (user, f'{user}@example.com', 'x', 'x'))
                conn.execute("INSERT INTO creator_subscriptions(user_id, plan_code, cycle, credits_used, provider_spend_usd) "
                             "VALUES (%s, 'studio', %s, 0, 0)", (user, cls.subs._cycle_now()))
            conn.commit()
        cls.project = f'tenant_{uuid.uuid4().hex[:8]}'
        cls.version = f'ver_{uuid.uuid4().hex[:8]}'
        with cls.pool.connection() as conn:
            conn.execute("INSERT INTO project_versions(id, project_id, repository_sha256, message) VALUES (%s,%s,%s,'v1')",
                         (cls.version, cls.project, 'a' * 64))
            conn.commit()
        cls.ids = {
            'billable': cls.run_change('change_request', ledger_cost=Decimal('0.0123'), spend='0.50', calls=1),
            'unmeasured': cls.run_change('change_request', ledger_cost=None, spend='0.50', calls=2),
            'repair': cls.run_change('system_bug', ledger_cost=Decimal('0.0071'), spend='0.30', calls=1),
        }
        # a new build: the real worker path of tests/test_owner_costs_pg.py (its own run_build, on this class's pool)
        from tests.test_owner_costs_pg import OwnerCostsOnTheRealPath
        cls.build_id, cls.build_status = OwnerCostsOnTheRealPath.run_build.__func__(
            cls, cls.customer, calls=2, llm_max='5.00', founder=False, out=1000)
        with cls.pool.connection() as conn:
            for state, cost_state, actual, quote in (('SETTLED', 'CONFIRMED', '0.0042', '{}'),
                                                     ('UNKNOWN', 'UNKNOWN', None, '{}'),
                                                     ('SETTLED', 'CONFIRMED', '0.0003', '{"task": "direction_sketch"}')):
                conn.execute(
                    "INSERT INTO intake_reservations (id, idempotency_key, account_id, project_id, lane, quoted_usd, quote, "
                    "state, cost_state, actual_usd, failure_reason, provider, model) VALUES "
                    "(%s, %s, %s, %s, 'production', 0.01, %s::jsonb, %s, %s, %s, %s, 'venice', 'gemini-3-5-flash-lite')",
                    (f'ir_{uuid.uuid4().hex}', uuid.uuid4().hex, cls.customer, cls.project, quote, state, cost_state, actual,
                     'lost' if state == 'UNKNOWN' else None))
            conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    @classmethod
    def run_change(cls, category, *, ledger_cost, spend, calls):
        """One change through the real admission, the real repository and the real worker function; only the model-side
        collaborators (classifier, repairer, evolver, sandbox verdict, gates) are the fakes of tests/test_m4_worker.py."""
        from omni_prod import worker_tasks
        from omni_prod.modification_admission import admit_modification
        from omni_prod.modification_repository import PostgresModificationRepository
        from omni_prod.provider_usage import ProviderUsage, ProviderUsageLedger
        from tests.test_m4_worker import ModHarness
        mods = PostgresModificationRepository(cls.pool)
        modification_id = f'mod_{uuid.uuid4().hex}'
        with cls.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    adm = admit_modification(cur, subscriptions=cls.subs, modification_id=modification_id,
                                             account_id=cls.customer, project_id=cls.project, cost_class='standard',
                                             credits=30, internal_qa=False, qa_policy=None)
                    assert adm.allowed, adm.reason
                    mods.create(cur, modification_id=modification_id, project_id=cls.project, user_id=cls.customer,
                                source_version_id=cls.version, followup='fix the login bug')
        h = ModHarness(category=category, acceptance_ids=('A1',) if category != 'change_request' else (),
                       spend=spend, calls=calls)
        if ledger_cost is not None:
            h.gateway.usage = ProviderUsageLedger([ProviderUsage(
                provider='labs', model='writer-1', external=True, request_id='r1', request_id_source='header',
                response_id='x', input_tokens=1000, output_tokens=2000, cached_tokens=0,
                provider_reported_cost_usd=ledger_cost, usage_reported=True)])
        status = worker_tasks._run_modification_job(
            modification_id, jobs=mods, spec_repo=h.spec_repo, workspace=h.workspace, subscriptions=cls.subs,
            components_factory=h.factory, quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security,
            rights_engine=h.rights)
        assert status == 'READY_FOR_REVIEW', status
        return modification_id

    def usage(self):
        from omni_prod.owner_costs import usage_by_account_action
        return {(r['account_id'], r['action_type']): r for r in usage_by_account_action(self.pool, days=7)['per_account_action']}

    def test_the_worker_wrote_the_measurement_next_to_the_account_and_project(self):
        with self.pool.connection() as conn:
            row = conn.execute("SELECT user_id, project_id, evidence_json->'measurement' FROM modification_requests WHERE id=%s",
                               (self.ids['billable'],)).fetchone()
        self.assertEqual((row[0], row[1]), (self.customer, self.project))
        self.assertEqual((row[2]['account_id'], row[2]['project_id'], row[2]['action_type']),
                         (self.customer, self.project, 'modification'))
        self.assertEqual((Decimal(row[2]['provider_cost_usd']), row[2]['cost_basis']), (Decimal('0.0123'), 'measured'))

    def test_the_usage_summary_reads_each_action_type_per_account(self):
        u = self.usage()
        mod = u[(self.customer, 'modification')]
        self.assertEqual((mod['actions'], mod['measured_actions'], mod['unmeasured_actions']), (2, 1, 1))
        self.assertEqual(Decimal(mod['measured_cost_usd']), Decimal('0.0123'))      # the unmeasured change added nothing
        self.assertEqual(Decimal(mod['estimated_cost_usd']), Decimal('0.50'))       # its authorized worst case, kept apart
        self.assertEqual((mod['credits_charged'], mod['credits_released']), (60, 0))   # both settled: change_request is billable
        rep = u[(self.customer, 'repair')]
        self.assertEqual((rep['actions'], Decimal(rep['measured_cost_usd'])), (1, Decimal('0.0071')))
        self.assertEqual((rep['credits_charged'], rep['credits_released']), (0, 30))   # a free repair gives its credits back
        self.assertEqual(Decimal(u[(self.customer, 'conversation_turn')]['measured_cost_usd']), Decimal('0.0042'))
        self.assertEqual(u[(self.customer, 'conversation_turn')]['unmeasured_actions'], 1)    # the UNKNOWN turn, counted
        self.assertEqual(Decimal(u[(self.customer, 'direction_sketch')]['measured_cost_usd']), Decimal('0.0003'))
        self.assertNotIn((self.other, 'modification'), u)

    def test_a_new_build_is_read_with_its_own_measured_cost_and_the_credits_it_was_charged(self):
        self.assertEqual(self.build_status, 'ready')
        with self.pool.connection() as conn:
            cost, credits, state = conn.execute(
                "SELECT bj.actual_provider_cost_usd, cr.credits_reserved, cr.status FROM build_jobs bj "
                "JOIN credit_reservations cr ON cr.build_id = bj.id WHERE bj.id = %s", (self.build_id,)).fetchone()
        row = self.usage()[(self.customer, 'new_build')]
        self.assertEqual((row['actions'], row['measured_actions'], row['unmeasured_actions']), (1, 1, 0))
        self.assertGreater(Decimal(row['measured_cost_usd']), 0)
        self.assertEqual(Decimal(row['measured_cost_usd']), Decimal(str(cost)).quantize(Decimal('0.000001')))
        self.assertEqual((row['credits_charged'], state), (credits, 'SETTLED'))

    def test_a_day_count_out_of_range_is_refused_loudly(self):
        from omni_prod.owner_costs import usage_by_account_action
        for bad in (0, 91, True, '7'):
            with self.assertRaises(ValueError):
                usage_by_account_action(self.pool, days=bad)

    def test_the_customer_view_of_a_change_carries_no_measurement_or_cost(self):
        from omni_prod.customer_views import strip_internal_economics
        with self.pool.connection() as conn:
            evidence = conn.execute('SELECT evidence_json FROM modification_requests WHERE id=%s',
                                    (self.ids['billable'],)).fetchone()[0]
        self.assertIn('measurement', evidence)
        view = strip_internal_economics(evidence)
        self.assertNotIn('measurement', view)
        text = str(view)
        for needle in ('0.0123', 'provider_cost_usd', self.customer):
            self.assertNotIn(needle, text)

    def test_the_route_serves_the_owner_and_refuses_every_other_account(self):
        import uuid as _uuid
        from fastapi.testclient import TestClient
        from omni_prod import investor_app
        client = TestClient(investor_app.app)
        tokens = []
        for _ in range(2):
            reg = client.post('/api/v28/auth/register', json={'email': f'ou-{_uuid.uuid4().hex[:10]}@example.com',
                                                               'password': 'correct-horse-battery'})
            self.assertEqual(reg.status_code, 200, reg.text)
            tokens.append(reg.json()['token'])
        owner_id = client.get('/api/v28/me', headers={'Authorization': 'Bearer ' + tokens[0]}).json()['id']
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_ACCOUNT_IDS': owner_id}), \
                mock.patch.object(investor_app, '_v28_pool', self.pool):
            ok = client.get('/api/v28/owner/usage?days=7', headers={'Authorization': 'Bearer ' + tokens[0]})
            self.assertEqual(ok.status_code, 200, ok.text)
            self.assertEqual(ok.json()['schema'], 'owner-usage/1')
            self.assertTrue(any(r['action_type'] == 'modification' for r in ok.json()['per_account_action']))
            other = client.get('/api/v28/owner/usage', headers={'Authorization': 'Bearer ' + tokens[1]})
            self.assertEqual(other.status_code, 403)
            self.assertNotIn('measured_cost_usd', other.text)
            self.assertEqual(client.get('/api/v28/owner/usage').status_code, 401)
            self.assertEqual(client.get('/api/v28/owner/usage?days=900',
                                        headers={'Authorization': 'Bearer ' + tokens[0]}).status_code, 422)


if __name__ == '__main__':
    unittest.main()
