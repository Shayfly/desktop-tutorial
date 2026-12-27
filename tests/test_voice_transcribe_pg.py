"""One recording through the real money path: real PostgreSQL with the real migrations, real Redis, the real ReservationService and the
real worker entry (execute_reservation). The double is the provider's HTTP answer. No paid call. Skipped, reported, without
M4D2_DATABASE_URL and OMNI_TEST_REDIS_URL."""
from __future__ import annotations

import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

from omni_prod.intake import budget as B
from omni_prod.intake import reservation_worker as RW
from omni_prod.intake import voice as V
from omni_prod.pricing import OWNER_ACCOUNT_ID

ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL, REDIS_URL = os.environ.get('M4D2_DATABASE_URL', ''), os.environ.get('OMNI_TEST_REDIS_URL', '')
WORDS = 'אתר למאפייה בחיפה'
ENV = {'OMNI_VOICE_TRANSCRIBE': 'owner', 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OPENAI_API_KEY': 'test-only-not-a-key',
       'OMNI_REDIS_URL': REDIS_URL}


class PG(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DATABASE_URL or not REDIS_URL:
            raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL and OMNI_TEST_REDIS_URL (real PostgreSQL and Redis) not configured')
        import psycopg
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        from omni_prod.queueing import redis_connection
        cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        cls.dbname = f'vo_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(url) as conn:
            apply_migrations(conn, discover_migrations(ROOT / 'infra' / 'postgres'))
        cls.pool = DatabasePool(url, max_size=5, timeout_seconds=30)
        cls.svc = B.ReservationService(cls.pool)
        cls.redis = redis_connection(REDIS_URL)

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    def setUp(self):
        for patcher in (mock.patch.dict(os.environ, ENV), mock.patch.object(V, '_post', self.provider)):
            patcher.start()
            self.addCleanup(patcher.stop)
        with self.pool.connection() as conn:                # the day's voice budget is one for the whole database: each test starts its own
            conn.execute("DELETE FROM intake_reservation_scopes WHERE scope = 'daily:voice'")
        self.project, self.calls, self.enqueued = f'prj_{uuid.uuid4().hex[:8]}', [], []
        self.answer = (200, {'text': WORDS, 'usage': {'type': 'duration', 'seconds': 120}})
        self.store = V.Store(self.redis)
        self.data = b'\x00\x00\x00\x1cftypiso5' + os.urandom(V.PIECE * 2 + 77)      # three pieces

    def provider(self, url, headers, body, timeout):
        self.calls.append(body)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def worker(self, rid):
        self.enqueued.append(rid)
        self.ttl = self.redis.ttl(self.store._audio(rid))
        RW.execute_reservation(self.pool, rid)
        self.left = self.redis.exists(self.store._audio(rid))      # by the worker itself, before the API host looks

    def say(self, enqueue=None, **kw):
        args = {'account_id': OWNER_ACCOUNT_ID, 'project_id': self.project, 'data': self.data, 'lang': 'he', 'wait': 0.5, **kw}
        return V.transcribe(self.svc, self.store, enqueue or self.worker, **args)

    def fails(self, code, **kw):
        with self.assertRaises(V.VoiceFailed) as got:
            self.say(**kw)
        self.assertEqual(got.exception.code, code)

    def rows(self):
        with self.pool.connection() as conn:
            return conn.execute('SELECT state, cost_state, actual_usd, failure_reason FROM intake_reservations WHERE project_id = %s '
                                'ORDER BY reserved_at', (self.project,)).fetchall()

    def test_the_words_arrive_the_cost_is_the_seconds_and_the_audio_is_gone(self):
        self.assertEqual(self.say(), WORDS)
        self.assertIn(self.data, self.calls[0])
        self.assertTrue(0 < self.ttl <= V.AUDIO_TTL)
        self.assertEqual(self.rows(), [('SETTLED', 'ESTIMATED', Decimal('0.009'), None)])
        self.assertFalse(self.left)
        self.assertTrue(0 < self.redis.ttl(self.store._text(self.enqueued[0])) <= V.TEXT_TTL)

    def test_neither_the_words_nor_the_audio_reach_the_database(self):
        self.say()
        with self.pool.connection() as conn:
            for table in ('intake_reservations', 'intake_outbox', 'intake_reservation_events'):
                key = 'id' if table == 'intake_reservations' else 'reservation_id'
                text = ' '.join(r[0] for r in conn.execute(f'SELECT row_to_json(t)::text FROM {table} t WHERE {key} = %s', (self.enqueued[0],)))
                self.assertTrue(text)
                self.assertNotIn('מאפייה', text)
                self.assertLess(len(text), 4000)

    def test_the_same_recording_again_is_not_paid_for_again(self):
        self.say()
        self.assertEqual(self.say(), WORDS)
        self.assertEqual((len(self.calls), len(self.rows())), (1, 1))

    def test_a_failure_deletes_the_audio_holds_the_cost_and_the_next_try_is_a_new_call(self):
        self.answer = TimeoutError()
        self.fails('failed')
        self.assertEqual(self.rows(), [('UNKNOWN', 'UNKNOWN', None, 'TimeoutError')])
        self.assertFalse(self.left)
        self.answer = (200, {'text': WORDS, 'usage': {'type': 'duration', 'seconds': 60}})
        self.assertEqual(self.say(), WORDS)
        self.assertEqual(len(self.calls), 2)

    def test_a_recording_that_always_fails_is_called_five_times_and_no_more(self):
        self.answer = (500, {})
        for _ in range(7):
            self.fails('failed')
        self.assertEqual(len(self.calls), 5)

    def test_a_refusal_costs_nothing_and_does_not_use_up_the_recording(self):
        for status in (401, 429, 400, 401, 429, 401):
            self.answer = (status, {'error': {'code': 'x'}})
            self.fails('failed')
        self.assertEqual({r[:3] for r in self.rows()}, {('SETTLED', 'CONFIRMED_ZERO', Decimal('0'))})
        self.answer = (200, {'text': WORDS, 'usage': {'type': 'duration', 'seconds': 60}})
        self.assertEqual(self.say(), WORDS)

    def test_attempts_that_were_given_back_do_not_use_up_the_recording(self):
        for _ in range(6):
            self.fails('late', enqueue=self.enqueued.append)
        self.assertEqual(self.say(), WORDS)

    def test_free_attempts_have_a_bound_too(self):
        with mock.patch.object(V, 'MAX_ROWS', 3):
            for _ in range(5):
                self.fails('late' if len(self.enqueued) < 3 else 'failed', enqueue=self.enqueued.append)
        self.assertEqual(len(self.rows()), 3)

    def test_the_same_recording_sent_again_never_empties_what_the_worker_reads(self):
        rid, seen, real = f'irs_{uuid.uuid4().hex}', [], self.redis.pipeline
        self.store.put_audio(rid, self.data)

        def pipeline(**kw):
            seen.append(self.store.audio(rid) == self.data)
            return real(**kw)
        with mock.patch.object(self.redis, 'pipeline', pipeline):
            self.store.put_audio(rid, self.data)
        self.assertEqual((seen, self.store.audio(rid) == self.data), ([True] * 3, True))
        self.assertTrue(0 < self.redis.ttl(self.store._audio(rid)) <= V.AUDIO_TTL)
        self.store.drop_audio(rid)
        self.assertEqual(self.redis.keys(f'voice:audio:{rid}*'), [])

    def test_a_piece_that_is_gone_is_no_recording(self):
        rid = f'irs_{uuid.uuid4().hex}'
        self.store.put_audio(rid, self.data)
        with mock.patch.object(self.redis, 'llen', lambda key: 4):
            self.assertEqual(self.store.audio(rid), b'')
        self.store.drop_audio(rid)

    def test_the_wait_counts_from_the_start_and_an_upload_that_took_it_all_reserves_nothing(self):
        self.fails('late', wait=-1)
        self.assertEqual(self.rows(), [])

    def test_the_budget_of_new_conversations_opens_again_the_next_day(self):
        day = f'{uuid.uuid4().hex[:8]}'
        with mock.patch.object(V, 'PROJECT_USD', V.quote().amount_usd):
            with mock.patch.object(V, '_today', lambda: f'{day}-1'):
                self.assertEqual(self.say(project_id=V.NO_PROJECT), WORDS)
                self.fails('cap_daily', project_id=V.NO_PROJECT, data=self.data + b'x')
            with mock.patch.object(V, '_today', lambda: f'{day}-2'):
                self.assertEqual(self.say(project_id=V.NO_PROJECT, data=self.data + b'x'), WORDS)

    def test_the_daily_budget_is_not_called_the_projects(self):
        with mock.patch.object(B, 'OWNER_INTAKE_SAFETY_USD', Decimal('0.000001')):
            self.fails('cap_daily')

    def test_words_without_a_reported_duration_arrive_with_an_unknown_cost(self):
        self.answer = (200, {'text': WORDS})
        self.assertEqual(self.say(), WORDS)
        self.assertEqual(self.rows()[0][:3], ('UNKNOWN', 'UNKNOWN', None))

    def test_silence_is_no_words_and_not_a_failure(self):
        self.answer = (200, {'text': '', 'usage': {'type': 'duration', 'seconds': 2}})
        self.assertEqual(self.say(), '')

    def test_a_worker_that_is_off_or_may_not_spend_or_has_no_key_sends_nothing(self):
        for change in ({'OMNI_VOICE_TRANSCRIBE': 'off'}, {'OMNI_ZERO_COST_MODE': '1'}, {'OPENAI_API_KEY': ''}):
            def worker(rid, change=change):
                with mock.patch.dict(os.environ, change):
                    self.worker(rid)
            self.fails('not_connected', enqueue=worker)
            self.assertFalse(self.left)
        self.assertEqual(self.calls, [])
        self.assertEqual({r[0] for r in self.rows()}, {'RELEASED'})

    def test_another_account_is_refused_by_the_worker_too(self):
        self.fails('not_connected', account_id='usr_other')
        self.assertEqual(self.calls, [])

    def test_a_worker_that_never_comes_gives_the_money_back_and_cannot_start_later(self):
        self.fails('late', enqueue=self.enqueued.append)
        self.assertFalse(self.redis.exists(self.store._audio(self.enqueued[0])))
        RW.execute_reservation(self.pool, self.enqueued[0])
        self.assertEqual((self.calls, self.rows()[0][0]), ([], 'RELEASED'))

    def test_a_queue_that_is_down_gives_the_money_back(self):
        def down(rid):
            raise ConnectionError('x')
        self.fails('not_connected', enqueue=down)
        self.assertEqual(self.rows()[0][0], 'RELEASED')

    def test_the_projects_budget_stops_the_next_recording(self):
        with mock.patch.object(V, 'PROJECT_USD', V.quote().amount_usd):
            self.say()
            self.fails('cap', data=self.data + b'x')
        self.assertEqual(len(self.calls), 1)

    def test_the_days_voice_budget_is_one_for_every_account_and_project_and_is_taken_before_the_call(self):
        with mock.patch.object(B, 'VOICE_DAILY_USD', V.quote().amount_usd):
            self.say()
            self.fails('cap_daily', project_id=f'prj_{uuid.uuid4().hex[:8]}', data=self.data + b'x')
            self.fails('cap_daily', project_id=V.NO_PROJECT, data=self.data + b'y')
        self.assertEqual((len(self.calls), len(self.enqueued)), (1, 1))

    def test_the_days_voice_budget_is_a_rolling_24_hours(self):
        self.say()
        later = lambda hours: B.ReservationService(self.pool, clock=datetime.now(timezone.utc) + timedelta(hours=hours))
        self.assertEqual(later(23).counted('daily:voice'), Decimal('0.009'))
        self.assertEqual(later(25).counted('daily:voice'), Decimal('0'))

    def test_what_is_not_a_recording_reserves_nothing(self):
        self.fails('unsupported_type', data=b'hello there, no audio')
        self.fails('too_large', data=self.data + bytes(V.MAX_BYTES))
        self.fails('empty', data=b'')
        self.assertEqual(self.rows(), [])


if __name__ == '__main__':
    unittest.main()
