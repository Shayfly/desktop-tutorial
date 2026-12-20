"""M1 of docs/design/project-memory.md on real PostgreSQL: the memory sections read the real tables.

Needs a migrated database (M4D2_DATABASE_URL, the intake-budget-pg job); skipped -- not faked -- without one.
Rows are written with plain SQL in the shapes the production writers use (investor_app.py mods.create with the
INTERNAL key, brief_repository approvals keyed by the PUBLIC id); what is under test is the read side.
"""
from __future__ import annotations

import json
import os
import unittest
import uuid

from omni_prod import discovery as d

DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '')


def _live_skip():
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL)'
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            if conn.execute("SELECT to_regclass('public.build_approvals')").fetchone()[0] is None:
                return 'schema through migration 030 not applied'
    except Exception as exc:
        return f'no live Postgres: {exc}'
    return None


def _brief(color: str) -> d.Brief:
    data = d.start('A website for my bakery in English. no login. no personal data').to_dict()
    data['fields']['color'] = {'value': color, 'source': 'answer'}
    data['fields']['font'] = {'value': 'serif', 'source': 'message'}
    return d.Brief.from_dict(data)


class _FailingTable:
    """The real pool, except that any statement naming `table` raises (a database error on one section)."""

    def __init__(self, pool, table):
        self._pool, self._table = pool, table

    def connection(self):
        pool, table = self._pool, self._table

        class _Ctx:
            def __enter__(self_inner):
                self_inner.cm = pool.connection()
                conn = self_inner.cm.__enter__()

                class _Conn:
                    def execute(self, sql, args=()):
                        if table in sql:
                            raise RuntimeError(f'relation "{table}" is unavailable')
                        return conn.execute(sql, args)
                return _Conn()

            def __exit__(self_inner, *exc):
                return self_inner.cm.__exit__(*exc)
        return _Ctx()


@unittest.skipIf(_live_skip(), _live_skip())
class ProjectMemorySectionsTests(unittest.TestCase):
    def setUp(self):
        from omni_prod.creator_accounts import PostgresAccountService
        from omni_prod.db import DatabasePool
        self.pool = DatabasePool(DATABASE_URL)
        accounts = PostgresAccountService(token_secret='t' * 48, pool=self.pool)
        self.account, _ = accounts.register(email=f'm-{uuid.uuid4().hex[:8]}@example.com', password='a-long-password-123')
        self.project = f'prj_{uuid.uuid4().hex[:10]}'
        self.key = f'tenant_{uuid.uuid4().hex[:24]}'
        self.other_key = f'tenant_{uuid.uuid4().hex[:24]}'
        u = uuid.uuid4().hex[:8]
        self.secret = 'sk-ant-api03-' + 'A' * 30
        approved, draft = _brief('navy and gold'), _brief('hot pink')
        with self.pool.connection() as conn:
            with conn.transaction():
                ex = conn.execute
                ex("INSERT INTO creator_projects (id, owner_id, title) VALUES (%s, %s, 't')", (self.project, self.account.id))
                for k in (self.key, self.other_key):
                    ex("INSERT INTO project_versions (id, project_id, repository_sha256, message) VALUES (%s, %s, 'x', 'v')",
                       (f'ver_{k}', k))
                mods = [(f'mod_a{u}', self.key, 'make the header navy', 'ACCEPTED', None, '2026-12-01'),
                        (f'mod_r{u}', self.key, 'add a chat widget', 'REJECTED', f'too busy token={self.secret}', '2026-12-02'),
                        (f'mod_f{u}', self.key, 'add online payments', 'FAILED', 'payments not connected', '2026-12-03'),
                        (f'mod_o{u}', self.other_key, 'OTHER PROJECT CHANGE', 'ACCEPTED', None, '2026-12-04')]
                for mid, key, followup, status, err, at in mods:
                    ex("INSERT INTO modification_requests (id, project_id, user_id, source_version_id, source_spec_version_id, "
                       "followup, status, error_message, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                       (mid, key, self.account.id, f'ver_{key}', f'ver_{key}', followup, status, err, at))
                jobs = [(f'bld_f{u}', self.key, 'failed', 'quality_gate', f'score 61 < 80 password={self.secret}',
                         {'build_incident': {'signature': 'sig123'}}),
                        (f'bld_r{u}', self.key, 'ready', None, None, {}),
                        (f'bld_o{u}', self.other_key, 'failed', 'OTHER', 'other project failure', {})]
                for bid, key, status, code, msg, ev in jobs:
                    ex("INSERT INTO build_jobs (id, project_id, status, error_code, error_message, evidence_json) "
                       "VALUES (%s, %s, %s, %s, %s, %s::jsonb)", (bid, key, status, code, msg, json.dumps(ev)))
                for rev, brief in ((1, approved), (2, draft)):
                    ex("INSERT INTO project_briefs (id, project_id, revision, account_id, mode, complete, brief_json, fingerprint) "
                       "VALUES (%s, %s, %s, %s, 'guided', true, %s::jsonb, %s)",
                       (f'brf_{rev}{u}', self.project, rev, self.account.id, json.dumps(brief.to_dict()), brief.fingerprint()))
                ex("INSERT INTO m5_build_contracts (id, project_id, contract_version, status, capability_plan_fingerprint, "
                   "contract_fingerprint, contract_json, created_at) VALUES (%s, %s, 1, 'READY', 'c', 'f', '{}'::jsonb, now())",
                   (f'bc_{u}', self.project))
                ex("INSERT INTO build_approvals (id, project_id, account_id, brief_id, brief_revision, brief_fingerprint, "
                   "build_contract_id, contract_fingerprint, budget_fingerprint, status, expires_at, used_by_build_id) "
                   "VALUES (%s, %s, %s, %s, 1, %s, %s, 'f', 'b', 'USED', now() + interval '1 day', %s)",
                   (f'apr_{u}', self.project, self.account.id, f'brf_1{u}', approved.fingerprint(), f'bc_{u}', f'bld_r{u}'))

    def tearDown(self):
        getattr(self.pool, 'close', lambda: None)()

    def test_modifications_are_this_projects_own_by_internal_key(self):
        from omni_prod.conversation.memory import modifications
        rows = modifications(self.pool, self.key)
        self.assertEqual([r['followup'] for r in rows], ['add online payments', 'add a chat widget', 'make the header navy'])
        self.assertEqual([r['status'] for r in rows], ['FAILED', 'REJECTED', 'ACCEPTED'])
        self.assertNotIn('OTHER PROJECT CHANGE', json.dumps(rows))
        self.assertEqual(modifications(self.pool, self.project), [])      # the public id holds no modification rows

    def test_rejection_reason_is_kept_and_redacted(self):
        from omni_prod.conversation.memory import modifications
        rejected = [r for r in modifications(self.pool, self.key) if r['status'] == 'REJECTED'][0]
        self.assertIn('too busy', rejected['reason'])
        self.assertNotIn(self.secret, rejected['reason'])
        accepted = [r for r in modifications(self.pool, self.key) if r['status'] == 'ACCEPTED'][0]
        self.assertIsNone(accepted['reason'])

    def test_failures_are_the_failed_builds_only_redacted(self):
        from omni_prod.conversation.memory import failures
        rows = failures(self.pool, self.key)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['error_code'], rows[0]['signature']), ('quality_gate', 'sig123'))
        self.assertNotIn(self.secret, rows[0]['error_message'])
        self.assertIn('score 61 < 80', rows[0]['error_message'])

    def test_brand_is_the_approved_revision_not_the_latest_draft(self):
        from omni_prod.conversation.memory import approved_brand
        brand = approved_brand(self.pool, self.project)
        self.assertEqual(brand['brief_revision'], 1)
        self.assertEqual(brand['fields']['color'], {'value': 'navy and gold', 'source': 'answer'})
        self.assertNotIn('hot pink', json.dumps(brand))
        self.assertIsNone(approved_brand(self.pool, f'prj_{uuid.uuid4().hex[:10]}'))   # nothing approved yet

    def test_snapshot_end_to_end_and_digest(self):
        from omni_prod.brief_repository import PostgresBriefRepository
        from omni_prod.conversation.memory import digest, snapshot
        from omni_prod.conversation.store import PostgresConversationStore
        snap = snapshot(self.pool, project_id=self.project, internal_key=self.key, store=PostgresConversationStore(self.pool),
                        briefs=PostgresBriefRepository(self.pool))
        self.assertEqual(snap['schema'], 'project-memory/2')
        out = digest(snap)
        self.assertEqual(out['missing'], [])
        self.assertTrue(out['text'].startswith('[accepted change] make the header navy'))
        self.assertIn('[brand] color: navy and gold', out['text'])
        self.assertNotIn('OTHER PROJECT CHANGE', out['text'])
        self.assertNotIn(self.secret, out['text'])

    def test_a_database_error_is_unavailable_and_missing(self):
        from omni_prod.conversation.memory import approved_brand, digest, failures, modifications
        broken = _FailingTable(self.pool, 'modification_requests')
        snap = {'modifications': modifications(broken, self.key), 'failures': failures(broken, self.key),
                'brand': approved_brand(broken, self.project)}
        self.assertEqual(snap['modifications'], 'unavailable')
        self.assertEqual(digest(snap)['missing'], ['modifications'])
        self.assertEqual(approved_brand(_FailingTable(self.pool, 'build_approvals'), self.project), 'unavailable')
        self.assertEqual(failures(_FailingTable(self.pool, 'build_jobs'), self.key), 'unavailable')


if __name__ == '__main__':
    unittest.main()
