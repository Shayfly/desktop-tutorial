"""Warehouse 82 (the owner 2026-11-29): a Preview's build queue is a table. Unit tests of the queue functions (fake pool,
the SQL is asserted), the worker's pass, the guards of the worker's entry point and the wiring in the build route. The
PostgreSQL behaviour is in tests/test_preview_build_queue_pg.py."""
from __future__ import annotations

import ast
import contextlib
import os
import pathlib
import unittest
from unittest import mock

from omni_prod import preview_build_queue as Q
from omni_prod import preview_queue_worker as W
from omni_prod.migrations import discover_migrations
from tests.fake_modules import fake_modules

ROOT = pathlib.Path(__file__).resolve().parents[1]
UP = ROOT / 'infra' / 'postgres' / '052_preview_build_queue.sql'
DOWN = ROOT / 'infra' / 'postgres' / 'rollback' / '052_preview_build_queue.down.sql'


class FakeCursor:
    def __init__(self, script):
        self.script, self.executed, self.rowcount = script, [], 1

    def execute(self, sql, params=()):
        self.executed.append((' '.join(sql.split()), params))

    def fetchone(self):
        return self.script.pop(0) if self.script else None

    def fetchall(self):
        return self.script.pop(0) if self.script else []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakePool:
    def __init__(self, script=()):
        self.cur = FakeCursor(list(script))

    @contextlib.contextmanager
    def connection(self):
        pool = self

        class Conn:
            @contextlib.contextmanager
            def transaction(self):
                yield

            def cursor(self):
                return pool.cur
        yield Conn()


class Flag(unittest.TestCase):
    def test_only_a_preview_without_redis_and_with_the_flag(self):
        cases = [({'VERCEL_ENV': 'preview', Q.FLAG: 'on'}, True),
                 ({'VERCEL_ENV': 'preview'}, False), ({'VERCEL_ENV': 'preview', Q.FLAG: 'off'}, False),
                 ({'VERCEL_ENV': 'preview', Q.FLAG: 'on', 'OMNI_REDIS_URL': 'redis://x'}, False),
                 ({'VERCEL_ENV': 'production', Q.FLAG: 'on'}, False), ({Q.FLAG: 'on'}, False)]
        for env, want in cases:
            self.assertIs(Q.uses_table_queue(env), want, env)

    def test_an_unknown_value_raises(self):
        with self.assertRaises(ValueError):
            Q.uses_table_queue({'VERCEL_ENV': 'preview', Q.FLAG: 'yes'})


class Queue(unittest.TestCase):
    def test_claim_skips_locked_rows_free_or_expired_and_bounded(self):
        pool = FakePool([('bld_1',)])
        self.assertEqual(Q.claim(pool, 'w1', lease_seconds=60, max_attempts=3), 'bld_1')
        select, update = pool.cur.executed
        self.assertIn('FOR UPDATE SKIP LOCKED', select[0])
        self.assertIn('finished_at IS NULL AND attempts < %s', select[0])
        self.assertIn('claimed_by IS NULL OR claim_expires_at < now()', select[0])
        self.assertEqual(select[1], (3,))
        self.assertIn('attempts = attempts + 1', update[0])
        self.assertEqual(update[1], ('w1', 60, 'bld_1'))

    def test_claim_with_nothing_open_returns_none_and_writes_nothing(self):
        pool = FakePool([])
        self.assertIsNone(Q.claim(pool, 'w1'))
        self.assertEqual(len(pool.cur.executed), 1)

    def test_finish_only_for_the_holder(self):
        pool = FakePool()
        self.assertTrue(Q.finish(pool, 'bld_1', 'w1'))
        sql, params = pool.cur.executed[0]
        self.assertIn('claimed_by = %s', sql)
        self.assertEqual(params, ('bld_1', 'w1'))

    def test_enqueue_is_idempotent(self):
        cur = FakeCursor([])
        Q.enqueue(cur, 'bld_1')
        self.assertIn('ON CONFLICT (build_id) DO NOTHING', cur.executed[0][0])

    def test_exhausted_rows_are_taken_only_after_the_last_claim_expired(self):
        pool = FakePool([[('bld_9',)]])
        self.assertEqual(Q.take_exhausted(pool, max_attempts=3), ['bld_9'])
        sql, params = pool.cur.executed[0]
        self.assertIn('attempts >= %s AND claim_expires_at < now()', sql)
        self.assertEqual(params, (3,))


class Pass(unittest.TestCase):
    def test_a_finished_build_is_marked_finished(self):
        with mock.patch.object(Q, 'claim', side_effect=['bld_1', None]), mock.patch.object(Q, 'finish') as fin, \
                mock.patch.object(Q, 'take_exhausted', return_value=[]):
            run = mock.Mock()
            out = W.run_pass(object(), 'w1', run, mock.Mock())
        run.assert_called_once_with('bld_1')
        fin.assert_called_once_with(mock.ANY, 'bld_1', 'w1')
        self.assertEqual(out['done'], ['bld_1'])

    def test_a_crashing_build_keeps_its_claim_and_is_reported(self):
        with mock.patch.object(Q, 'claim', side_effect=['bld_1', None]), mock.patch.object(Q, 'finish') as fin, \
                mock.patch.object(Q, 'take_exhausted', return_value=[]), self.assertLogs('omni_prod.preview_queue_worker', 'ERROR'):
            out = W.run_pass(object(), 'w1', mock.Mock(side_effect=RuntimeError('boom')), mock.Mock())
        fin.assert_not_called()
        self.assertEqual(out['failed'], ['bld_1'])

    def test_an_exhausted_build_is_closed(self):
        close = mock.Mock()
        with mock.patch.object(Q, 'claim', return_value=None), mock.patch.object(Q, 'take_exhausted', return_value=['bld_7']):
            out = W.run_pass(object(), 'w1', mock.Mock(), close)
        close.assert_called_once_with('bld_7')
        self.assertEqual(out['closed'], ['bld_7'])

    def test_the_pass_is_bounded(self):
        with mock.patch.object(Q, 'claim', return_value='bld_x') as claim, mock.patch.object(Q, 'finish'), \
                mock.patch.object(Q, 'take_exhausted', return_value=[]):
            W.run_pass(object(), 'w1', mock.Mock(), mock.Mock(), limit=4)
        self.assertEqual(claim.call_count, 4)


class WorkerEntry(unittest.TestCase):
    def test_it_never_starts_outside_a_preview(self):
        with mock.patch.dict(os.environ, {'VERCEL_ENV': 'production', Q.FLAG: 'on'}, clear=True), \
                mock.patch('omni_prod.preview_isolation.apply', return_value='branch') as apply:
            self.assertEqual(W.main(['--max-seconds', '1']), 2)
        apply.assert_not_called()                  # it stopped at the environment check, before anything else

    def test_it_needs_the_flag_and_rejects_an_unknown_value(self):
        for env in ({'VERCEL_ENV': 'preview'}, {'VERCEL_ENV': 'preview', Q.FLAG: 'maybe'}):
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(W.main([]), 2, env)

    def test_it_refuses_without_a_separate_preview_database(self):
        env = {'VERCEL_ENV': 'preview', Q.FLAG: 'on', 'OMNI_DATABASE_URL': 'postgresql://u:p@prod.example/db'}
        import sys
        with mock.patch.dict(os.environ, env, clear=True), fake_modules({'omni_prod.investor_app': None}):
            self.assertEqual(W.main([]), 2)       # stopped before the application (and its pool) was even imported


class Wiring(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / 'omni_prod' / 'investor_app.py').read_text())
        self.src = ast.unparse(next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'v28_build_async'))

    def test_the_row_is_written_in_the_builds_transaction_after_the_outbox(self):
        self.assertLess(self.src.index('jobs.create_outbox('), self.src.index('preview_build_queue.enqueue(cur, build_id)'))
        self.assertLess(self.src.index('preview_build_queue.enqueue(cur, build_id)'), self.src.index('except _DuplicateApproval'))

    def test_a_table_queue_answers_queued_before_the_preview_closing_and_the_redis_enqueue(self):
        self.assertLess(self.src.index("'table'"), self.src.index('_preview_without_build_queue()'))
        self.assertLess(self.src.index('_preview_without_build_queue()'), self.src.index('enqueue_build('))


class Files(unittest.TestCase):
    def test_052_is_discovered_and_its_rollback_drops_what_it_creates(self):
        self.assertIn(52, {m.version for m in discover_migrations(UP.parent)})
        up, down = UP.read_text(encoding='utf-8'), DOWN.read_text(encoding='utf-8')
        self.assertIn('build_id         TEXT        PRIMARY KEY REFERENCES build_requests (build_id)', up)
        self.assertIn('preview_build_queue_claim_pair', up)
        for obj in ('DROP INDEX IF EXISTS preview_build_queue_open', 'DROP TABLE IF EXISTS preview_build_queue',
                    'DELETE FROM schema_migrations WHERE version = 52'):
            self.assertIn(obj, down)


if __name__ == '__main__':
    unittest.main()
