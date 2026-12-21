"""The owner's 20 pictures per game BUILD, on real PostgreSQL (the review of #842, S1): PostgresSubmissionJournal.begin_capped counts the build's keys and
writes the new one in ONE transaction under an advisory lock, so two workers of one build (a re-queued attempt, a zombie) cannot both take the last slot.
Real journal on a fresh database with every migration; no provider is called."""
import os
import sys
import threading

from omni_prod.providers.image_provider import CappedJournal, PostgresSubmissionJournal, SubmissionCapReached

sys.path.insert(0, os.path.dirname(__file__))
from test_intake_budget_pg import PG   # noqa: E402

PREFIX = 'bld_cap1:game-free-art:'


class TheBuildCapOnPostgres(PG):
    pool_size = 24

    def journal(self, cap=20):
        return CappedJournal(PostgresSubmissionJournal(self.pool), prefix=PREFIX, cap=cap)

    def test_the_twenty_first_key_of_a_build_is_refused_and_writes_nothing(self):
        j = self.journal()
        for i in range(20):
            j.begin(f'{PREFIX}sprite-r{i}:0', provider='gemini-image-x')
        with self.assertRaises(SubmissionCapReached):
            j.begin(f'{PREFIX}sprite-extra:0', provider='gemini-image-x')
        self.assertEqual(len(j.keys_with_prefix(PREFIX)), 20)
        again = j.begin(f'{PREFIX}sprite-r3:0', provider='gemini-image-x')            # a key already written is reused, never refused
        self.assertTrue(again.preexisting)
        j.begin('bld_other:game-free-art:sprite-r0:0', provider='gemini-image-x')      # another build's keys are not this cap's
        self.assertEqual(self.sql("SELECT count(*) FROM media_provider_submissions WHERE idempotency_key LIKE %s", ('bld_cap1:%',))[0][0], 20)

    def test_workers_racing_for_the_last_slots_never_pass_the_cap(self):
        prefix = 'bld_race:game-free-art:'
        j = CappedJournal(PostgresSubmissionJournal(self.pool), prefix=prefix, cap=20)
        for i in range(17):
            j.begin(f'{prefix}stage-{i}:0', provider='gemini-image-x')
        won, refused, barrier = [], [], threading.Barrier(8)

        def worker(n):
            barrier.wait()
            try:
                j.begin(f'{prefix}sprite-w{n}:0', provider='gemini-image-x')
                won.append(n)
            except SubmissionCapReached:
                refused.append(n)
        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((len(won), len(refused)), (3, 5))
        self.assertEqual(len(j.keys_with_prefix(prefix)), 20)

    def test_the_prefix_is_matched_literally(self):
        """A build id with LIKE's own characters (_ and %) counts only its own keys."""
        PostgresSubmissionJournal(self.pool).begin('bldXa:game-free-art:hero:0', provider='p')
        j = CappedJournal(PostgresSubmissionJournal(self.pool), prefix='bld_a:game-free-art:', cap=1)
        j.begin('bld_a:game-free-art:hero:0', provider='p')
        self.assertEqual(j.keys_with_prefix('bld_a:game-free-art:'), {'bld_a:game-free-art:hero:0'})


class _SlowCount:
    """The real pool, its connections and cursors, with one change: after the count of begin_capped the cursor sleeps, holding its transaction open.
    Without the advisory lock both workers count 19 inside that pause and both insert (21 keys); with it the second waits for the first to commit."""

    def __init__(self, pool, pause):
        self.pool, self.pause = pool, pause

    def connection(self):
        import contextlib
        outer = self

        @contextlib.contextmanager
        def conn():
            with outer.pool.connection() as c:
                yield _Conn(c, outer.pause)
        return conn()


class _Conn:
    def __init__(self, conn, pause):
        self.conn, self.pause = conn, pause

    def transaction(self):
        return self.conn.transaction()

    def cursor(self):
        return _Cursor(self.conn.cursor(), self.pause)


class _Cursor:
    def __init__(self, cur, pause):
        self.cur, self.pause = cur, pause

    def __enter__(self):
        self.cur.__enter__()
        return self

    def __exit__(self, *exc):
        return self.cur.__exit__(*exc)

    def execute(self, query, args=()):
        out = self.cur.execute(query, args)
        if query.startswith('SELECT count(*)'):
            import time
            time.sleep(self.pause)
        return out

    def fetchone(self):
        return self.cur.fetchone()

    def fetchall(self):
        return self.cur.fetchall()


class TheLockIsWhatHoldsTheCap(PG):
    pool_size = 8

    def test_two_workers_paused_between_the_count_and_the_insert_still_take_one_slot(self):
        """Deterministic: each worker sleeps 0.6 s after counting 19. Only the advisory lock keeps the second from counting before the first inserts."""
        prefix = 'bld_pause:game-free-art:'
        for i in range(19):
            PostgresSubmissionJournal(self.pool).begin(f'{prefix}stage-{i}:0', provider='gemini-image-x')
        won, refused, barrier = [], [], threading.Barrier(2)

        def worker(n):
            j = CappedJournal(PostgresSubmissionJournal(_SlowCount(self.pool, 0.6)), prefix=prefix, cap=20)
            barrier.wait()
            try:
                j.begin(f'{prefix}sprite-p{n}:0', provider='gemini-image-x')
                won.append(n)
            except SubmissionCapReached:
                refused.append(n)
        threads = [threading.Thread(target=worker, args=(n,)) for n in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((len(won), len(refused)), (1, 1))
        self.assertEqual(len(PostgresSubmissionJournal(self.pool).keys_with_prefix(prefix)), 20)
