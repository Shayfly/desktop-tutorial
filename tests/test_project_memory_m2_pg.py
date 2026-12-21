"""M2 of docs/design/project-memory.md on real PostgreSQL: the keys of a build and of a change are bound from the request
row, the brand is the brief of THAT build's contract, and `record` writes the four keys (never the text) into the
evidence_json of a real build_jobs / modification_requests row.

Needs a migrated database (M4D2_DATABASE_URL, the intake-budget-pg job); skipped -- not faked -- without one.

The world: one public project P (internal key K) with two builds under two approved briefs. B1 (contract C1, brief
revision 1 "navy and gold") produced V1; a change accepted on V1 was promoted to V3; B2 (contract C2, brief revision 2
"hot pink") produced V2 later. A change proposed on V3 reaches C1 and P through the modification lineage
(`_CONTRACT_SCOPE_FOR_VERSION_SQL`'s walk), not the latest contract. Rows are written with plain SQL in the shapes the
production writers use, with foreign keys off for the seeding only (the contract's own tables play no part in the read).

`_run_modification_job` is the real worker function with the real PostgresModificationRepository (the same harness as
tests/test_m4_worker.py for the classifier, repairer and executor); `_run_live_build_job` is driven through the harness
of tests/test_m3_preview_logic.py with the real pool as `workspace.pool`.
"""
from __future__ import annotations

import json
import os
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from omni_prod import discovery as d

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '')
TEXT_FIELDS = {'sha256', 'chars', 'sections', 'missing'}


def _live_skip():
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL)'
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            if conn.execute("SELECT to_regclass('public.modification_requests')").fetchone()[0] is None:
                return 'schema through migration 030 not applied'
    except Exception as exc:
        return f'no live Postgres: {exc}'
    return None


def _brief(color: str) -> d.Brief:
    data = d.start('A website for my bakery in English. no login. no personal data').to_dict()
    data['fields']['color'] = {'value': color, 'source': 'answer'}
    data['fields']['font'] = {'value': 'serif', 'source': 'message'}
    return d.Brief.from_dict(data)



# #836: record and inject apply to the owner's account only (memory.effective_project_memory_mode). These tests exercise the
# M2 behaviour of a mode that IS on, so they run as the owner; the gating itself is tested on the real check in
# tests/test_project_memory_scope.py.
_OWNER_PATCH = None


def setUpModule():
    global _OWNER_PATCH
    from unittest import mock as _mock
    _OWNER_PATCH = _mock.patch('omni_prod.conversation.memory._is_owner', return_value=True)
    _OWNER_PATCH.start()


def tearDownModule():
    _OWNER_PATCH.stop()

class _CountingPool:
    """The real pool, counting how many connections the memory code asks for."""

    def __init__(self, pool):
        self.pool, self.asked = pool, 0

    def connection(self):
        self.asked += 1
        return self.pool.connection()


@unittest.skipIf(_live_skip(), _live_skip())
class ProjectMemoryM2Tests(unittest.TestCase):
    def setUp(self):
        from omni_prod.db import DatabasePool
        self.pool = DatabasePool(DATABASE_URL)
        u = self.u = uuid.uuid4().hex[:8]
        self.project, self.key, self.other_key = f'prj_{u}', f'tenant_{u}', f'tenant_o{u}'
        self.user = f'usr_{u}'
        self.v1, self.v2, self.v3 = f'v1_{u}', f'v2_{u}', f'v3_{u}'
        self.c1, self.c2, self.b1, self.b2 = f'bc1_{u}', f'bc2_{u}', f'bld1_{u}', f'bld2_{u}'
        navy, pink = _brief('navy and gold'), _brief('hot pink')
        with self.pool.connection() as conn:
            with conn.transaction():
                ex = conn.execute
                ex('SET LOCAL session_replication_role = replica')
                for vid, key, sha, at in ((self.v1, self.key, 'a1', '2026-12-01'), (self.v2, self.key, 'a2', '2026-12-05'),
                                          (self.v3, self.key, 'a3', '2026-12-02')):
                    ex("INSERT INTO project_versions (id, project_id, repository_sha256, message, created_at) "
                       "VALUES (%s, %s, %s, 'v', %s)", (vid, key, sha + u, at))
                for rev, brief, at in ((1, navy, '2026-12-01'), (2, pink, '2026-12-05')):
                    ex("INSERT INTO project_briefs (id, project_id, revision, account_id, mode, complete, brief_json, fingerprint) "
                       "VALUES (%s, %s, %s, %s, 'guided', true, %s::jsonb, %s)",
                       (f'brf{rev}_{u}', self.project, rev, self.user, json.dumps(brief.to_dict()), brief.fingerprint()))
                    cid, bid, vid = (self.c1, self.b1, self.v1) if rev == 1 else (self.c2, self.b2, self.v2)
                    ex("INSERT INTO m5_build_contracts (id, project_id, contract_version, status, capability_plan_fingerprint, "
                       "contract_fingerprint, contract_json, created_at) VALUES (%s, %s, %s, 'READY', 'c', %s, '{}'::jsonb, %s)",
                       (cid, self.project, rev, cid, at))
                    ex("INSERT INTO build_jobs (id, project_id, status, result_version_id) VALUES (%s, %s, 'ready', %s)",
                       (bid, self.key, vid))
                    ex('INSERT INTO build_requests (build_id, user_id, internal_project_id, public_project_id, prompt, '
                       'build_contract_id) VALUES (%s, %s, %s, %s, %s, %s)', (bid, self.user, self.key, self.project, 'p', cid))
                    ex("INSERT INTO build_approvals (id, project_id, account_id, brief_id, brief_revision, brief_fingerprint, "
                       "build_contract_id, contract_fingerprint, budget_fingerprint, status, expires_at, used_by_build_id, "
                       "created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, 'f', 'b', 'USED', now() + interval '1 day', %s, %s)",
                       (f'apr{rev}_{u}', self.project, self.user, f'brf{rev}_{u}', rev, brief.fingerprint(), cid, bid, at))
                # a change accepted on V1, promoted to V3; and a change of ANOTHER project
                ex("INSERT INTO modification_requests (id, project_id, user_id, source_version_id, source_spec_version_id, "
                   "followup, status, promoted_version_id, created_at) VALUES (%s, %s, %s, %s, %s, %s, 'ACCEPTED', %s, '2026-12-02')",
                   (f'mod_a{u}', self.key, self.user, self.v1, self.v1, 'make the header navy', self.v3))
                ex("INSERT INTO project_versions (id, project_id, repository_sha256, message) VALUES (%s, %s, 'z', 'v')",
                   (f'vo_{u}', self.other_key))
                ex("INSERT INTO modification_requests (id, project_id, user_id, source_version_id, source_spec_version_id, "
                   "followup, status, created_at) VALUES (%s, %s, %s, %s, %s, 'OTHER PROJECT CHANGE', 'ACCEPTED', '2026-12-03')",
                   (f'mod_o{u}', self.other_key, self.user, f'vo_{u}', f'vo_{u}'))

    def tearDown(self):
        getattr(self.pool, 'close', lambda: None)()

    # -- helpers --------------------------------------------------------------------------------------------------

    def expected(self, contract_id):
        """The digest the worker must have recorded, computed from the three sections read with the right keys."""
        from omni_prod.conversation import memory as M
        out = M.digest({'modifications': M.modifications(self.pool, self.key), 'failures': M.failures(self.pool, self.key),
                        'brand': M.approved_brand(self.pool, self.project, contract_id=contract_id)})
        return out

    def new_change(self, source_version, followup='add a welcome heading'):
        from omni_prod.modification_repository import PostgresModificationRepository
        mid = f'mod_n{uuid.uuid4().hex[:8]}'
        repo = PostgresModificationRepository(self.pool)
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute('SET LOCAL session_replication_role = replica')
                with conn.cursor() as cur:
                    repo.create(cur, modification_id=mid, project_id=self.key, user_id=self.user, source_version_id=source_version,
                                followup=followup, target_markets=('US',), rights_evidence=())
        return mid, repo

    def run_change(self, mid, repo, *, mode):
        from tests.test_m4_worker import ModHarness
        from tests.test_project_memory_m2 import FIX_REPO, _FixExecutor, _FixRepairer
        h = ModHarness(repo=FIX_REPO, repairer=_FixRepairer(), executor=_FixExecutor())
        counting = _CountingPool(self.pool)
        h.workspace = SimpleNamespace(pool=counting, get=lambda **kw: SimpleNamespace(repository=lambda: dict(FIX_REPO)))
        from omni_prod import worker_tasks
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': mode}):
            status = worker_tasks._run_modification_job(
                mid, jobs=repo, spec_repo=h.spec_repo, workspace=h.workspace, subscriptions=h.subs, components_factory=h.factory,
                quality_fn=lambda **kw: h.quality, security_fn=lambda r: h.security, rights_engine=h.rights)
        with self.pool.connection() as conn:
            row = conn.execute('SELECT status, evidence_json FROM modification_requests WHERE id = %s', (mid,)).fetchone()
        return status, row[0], row[1], counting.asked

    # -- brand by contract ------------------------------------------------------------------------------------------

    def test_brand_is_the_brief_bound_to_this_builds_contract(self):
        from omni_prod.conversation.memory import approved_brand
        self.assertEqual(approved_brand(self.pool, self.project, contract_id=self.c1)['fields']['color']['value'], 'navy and gold')
        self.assertEqual(approved_brand(self.pool, self.project, contract_id=self.c1)['brief_revision'], 1)
        self.assertEqual(approved_brand(self.pool, self.project, contract_id=self.c2)['fields']['color']['value'], 'hot pink')
        # no contract: the M1 behaviour, the project's latest approval
        self.assertEqual(approved_brand(self.pool, self.project)['fields']['color']['value'], 'hot pink')
        # a contract of another project binds nothing
        self.assertIsNone(approved_brand(self.pool, f'prj_x{self.u}', contract_id=self.c1))

    # -- key binding through the lineage -----------------------------------------------------------------------------

    def test_a_changes_keys_come_from_the_contracted_request_row_through_the_lineage(self):
        from omni_prod.worker_tasks import contract_keys_for_version, contract_scope_for_version
        # V3 was promoted from V1 (built under C1); V2 is a LATER build under C2 and must not be reached from V3
        self.assertEqual(contract_keys_for_version(self.pool, project_id=self.key, version_id=self.v3), (self.project, self.c1))
        self.assertEqual(contract_keys_for_version(self.pool, project_id=self.key, version_id=self.v1), (self.project, self.c1))
        self.assertEqual(contract_keys_for_version(self.pool, project_id=self.key, version_id=self.v2), (self.project, self.c2))
        self.assertEqual(contract_keys_for_version(self.pool, project_id=self.other_key, version_id=f'vo_{self.u}'), (None, None))
        # the scope lookup's own answer is unchanged by the extra column (its contract_json is '{}': no infrastructure)
        self.assertIsNone(contract_scope_for_version(self.pool, project_id=self.key, version_id=self.v3))

    # -- record in a real modification -------------------------------------------------------------------------------

    def test_record_writes_the_four_keys_into_a_real_modifications_evidence(self):
        mid, repo = self.new_change(self.v3)
        status, row_status, evidence, _asked = self.run_change(mid, repo, mode='record')
        self.assertEqual((status, row_status), ('READY_FOR_REVIEW', 'READY_FOR_REVIEW'))
        record = evidence['project_memory']
        self.assertEqual(set(record), TEXT_FIELDS)
        want = self.expected(self.c1)
        self.assertEqual((record['sha256'], record['chars'], record['missing']), (want['sha256'], want['chars'], []))
        self.assertEqual(record['sections'], want['sections'])
        self.assertIn('[brand] color: navy and gold', want['text'])          # C1's brief, not the later hot pink one
        self.assertNotEqual(record['sha256'], self.expected(self.c2)['sha256'])
        self.assertNotIn('OTHER PROJECT CHANGE', want['text'])
        raw = json.dumps(evidence)
        for fragment in ('make the header navy', 'navy and gold', 'hot pink'):
            self.assertNotIn(fragment, raw)
        self.assertEqual(evidence['fix_marks'], {'marks': ['<ul id="todo-list-secret-marker"></ul>'],
                                                 'criteria': ['home shows todo list']})

    def test_inject_records_exactly_like_record(self):
        results = []
        for mode in ('record', 'inject'):
            mid, repo = self.new_change(self.v3)
            results.append(self.run_change(mid, repo, mode=mode)[2])
        self.assertEqual(results[0]['project_memory'], results[1]['project_memory'])
        self.assertEqual(results[0]['fix_marks'], results[1]['fix_marks'])

    def test_off_reads_nothing_and_stores_nothing(self):
        mid, repo = self.new_change(self.v3)
        status, _row, evidence, asked = self.run_change(mid, repo, mode='')
        self.assertEqual(status, 'READY_FOR_REVIEW')
        self.assertEqual(asked, 0)
        self.assertNotIn('project_memory', evidence)
        self.assertNotIn('fix_marks', evidence)

    def test_a_change_on_a_version_with_no_contracted_build_records_missing_and_no_text(self):
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("INSERT INTO project_versions (id, project_id, repository_sha256, message) VALUES (%s, %s, %s, 'v')",
                             (f'vx_{self.u}', self.key, f'unique{self.u}'))
        mid, repo = self.new_change(f'vx_{self.u}')
        _s, _r, evidence, _a = self.run_change(mid, repo, mode='record')
        self.assertEqual(evidence['project_memory']['missing'], ['no_public_project', 'no_build_contract'])
        self.assertEqual(evidence['project_memory']['chars'], 0)

    # -- record in a real build row path ------------------------------------------------------------------------------

    def run_build(self, request_patch, *, mode='record'):
        from tests.test_m3_preview_logic import BuildHarness
        h = BuildHarness()
        h.jobs.request = dict(h.jobs.request, **request_patch)
        h.workspace.pool = self.pool
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': mode}):
            self.assertEqual(h.run(), 'ready')
        return h.final['evidence_json']

    def test_a_contract_bound_build_records_the_digest_of_its_own_contract(self):
        patch = {'internal_project_id': self.key, 'public_project_id': self.project, 'build_contract_id': self.c1}
        record = self.run_build(patch)['project_memory']
        self.assertEqual(set(record), TEXT_FIELDS)
        want = self.expected(self.c1)
        self.assertEqual((record['sha256'], record['chars'], record['sections'], record['missing']),
                         (want['sha256'], want['chars'], want['sections'], []))
        self.assertIn('[brand] color: navy and gold', want['text'])
        self.assertEqual(self.run_build(dict(patch, build_contract_id=self.c2))['project_memory']['sha256'],
                         self.expected(self.c2)['sha256'])
        self.assertNotIn('navy and gold', json.dumps(record))

    def test_an_unbound_build_gets_no_digest(self):
        record = self.run_build({'internal_project_id': self.key, 'public_project_id': None, 'build_contract_id': None})['project_memory']
        self.assertEqual((record['chars'], record['missing']), (0, ['no_public_project', 'no_build_contract']))

    def test_off_build_reads_nothing(self):
        counting = _CountingPool(self.pool)
        from tests.test_m3_preview_logic import BuildHarness
        h = BuildHarness()
        h.jobs.request = dict(h.jobs.request, internal_project_id=self.key, public_project_id=self.project, build_contract_id=self.c1)
        h.workspace.pool = counting
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'off'}):
            h.run()
        self.assertEqual(counting.asked, 0)
        self.assertNotIn('project_memory', h.final['evidence_json'])


if __name__ == '__main__':
    unittest.main()
