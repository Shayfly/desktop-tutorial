"""Idle time costs nothing (the owner 2026-12-25): the worker's maintenance loops leave the database asleep when nothing was
enqueued, an enqueue wakes them again. No database, no network (one test connects to a closed local port)."""
from __future__ import annotations

import io
import json
import os
import pathlib
import socket
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

from omni_prod import idle_gate, maintenance, queueing, worker
from tests.fake_modules import fake_modules
from tests.test_vercel_ignore_build import BUILD, SKIP, run

ROOT = pathlib.Path(__file__).resolve().parents[1]

HOUR = 3600
T0 = 1_000 * 7200.0          # a boundary of the 2-hour idle period


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class Redis:
    def __init__(self, marked_at=0):
        self.values, self.fail = {idle_gate.ACTIVITY_KEY: marked_at} if marked_at is not None else {}, False

    def get(self, key):
        if self.fail:
            raise ConnectionError('down')
        value = self.values.get(key)
        return None if value is None else str(value).encode()

    def set(self, key, value, nx=False):
        if self.fail:
            raise ConnectionError('down')
        if not (nx and key in self.values):
            self.values[key] = value


def gate(clock, redis, *, url='redis://x', idle=2 * HOUR, tick=1800):
    return idle_gate.SweepGate(url, tick_seconds=tick, idle=idle, connect=lambda _u: redis, clock=clock)


def passes(g, clock, ticks, busy=False):
    """The times (from T0) at which a loop of `ticks` wake-ups swept the database."""
    out = []
    for _ in range(ticks):
        if g.due():
            out.append(clock.t - T0)
            g.ran(busy=busy)
        clock.t += g.wait_seconds()
    return out


class Gate(unittest.TestCase):
    def test_an_idle_day_sweeps_once_per_idle_period_not_every_tick(self):
        clock = Clock()
        swept = passes(gate(clock, Redis()), clock, 48)
        self.assertEqual(len(swept), 12)
        self.assertEqual([round(s) for s in swept[:3]], [0, 2 * HOUR + 1, 4 * HOUR + 1])

    def test_an_enqueue_brings_the_normal_interval_back_for_the_active_window(self):
        clock, redis = Clock(), Redis()
        g = gate(clock, redis)
        passes(g, clock, 1)
        idle_gate.mark(redis, clock=clock)
        self.assertEqual(len(passes(g, clock, 7)), 7)
        clock.t += idle_gate.ACTIVE_WINDOW_SECONDS
        g.ran(busy=False)
        self.assertFalse(g.due())

    def test_the_window_outlasts_the_longest_build(self):
        self.assertGreater(idle_gate.ACTIVE_WINDOW_SECONDS, queueing.OWNER_STALE_BUILD_MINUTES * 60 + 1800)

    def test_a_pass_that_did_something_or_failed_sweeps_again_next_tick(self):
        clock = Clock()
        self.assertEqual(len(passes(gate(clock, Redis()), clock, 4, busy=True)), 4)

    def test_what_is_unknown_sweeps(self):
        redis = Redis()
        for label, setup in (('redis down', lambda: setattr(redis, 'fail', True)),
                             ('not a time', lambda: redis.values.update({idle_gate.ACTIVITY_KEY: 'soon'}))):
            with self.subTest(label):
                redis.fail, redis.values = False, {}
                clock = Clock()
                g = gate(clock, redis)
                g.ran(busy=False)
                setup()
                with redirect_stdout(io.StringIO()) as out:
                    self.assertTrue(g.due())
                self.assertIn('activity unreadable', out.getvalue())
        for g in (gate(Clock(), Redis(), url=''), gate(Clock(), Redis(), idle=0)):
            g.ran(busy=False)
            self.assertTrue(g.due())

    def test_ticks_are_on_the_wall_clock_so_both_loops_wake_together(self):
        a, b = gate(Clock(T0 + 17), Redis()), gate(Clock(T0 + 911), Redis())
        self.assertEqual(T0 + 17 + a.wait_seconds(), T0 + 911 + b.wait_seconds())

    def test_the_setting_is_read_strictly(self):
        self.assertEqual(idle_gate.idle_seconds({}), 7200)
        self.assertEqual(idle_gate.idle_seconds({'OMNI_IDLE_SWEEP_SECONDS': '0'}), 0)
        self.assertEqual(idle_gate.idle_seconds({'OMNI_IDLE_SWEEP_SECONDS': '14400'}), 14400)
        for bad in ('2h', '-1', '1.5', '14401'):
            with self.assertRaises(RuntimeError):
                idle_gate.idle_seconds({'OMNI_IDLE_SWEEP_SECONDS': bad})

    def test_the_longest_idle_period_still_re_sends_a_lost_job(self):
        worst = idle_gate.MAX_IDLE_SECONDS + 1800 + maintenance.LOST_QUEUED_MINUTES * 60
        self.assertLess(worst, 6 * HOUR)

    def test_a_hung_redis_holds_a_mark_for_seconds_not_tens(self):
        server = socket.socket()
        self.addCleanup(server.close)
        server.bind(('127.0.0.1', 0))
        server.listen(8)                              # accepts, never answers
        start = time.monotonic()
        with self.assertLogs('omni_prod.idle_gate', 'WARNING'):
            idle_gate.mark_url(f'redis://127.0.0.1:{server.getsockname()[1]}/0')
        self.assertLess(time.monotonic() - start, 3.5)

    def test_a_tick_that_with_the_idle_period_passes_the_re_send_window_is_refused(self):
        with self.assertRaises(RuntimeError):
            gate(Clock(), Redis(), idle=4 * HOUR, tick=3 * HOUR)
        gate(Clock(), Redis(), idle=4 * HOUR, tick=1800)

    @unittest.mock.patch.object(queueing, 'queue')
    def test_an_enqueue_on_a_redis_that_then_hangs_is_held_for_seconds(self, queue):
        server = socket.socket()
        self.addCleanup(server.close)
        server.bind(('127.0.0.1', 0))
        server.listen(8)
        url = f'redis://127.0.0.1:{server.getsockname()[1]}/0'
        queue.return_value.connection = queueing.redis_connection(url)       # the queue's own, slow to give up
        start = time.monotonic()
        with self.assertLogs('omni_prod.idle_gate', 'WARNING'):
            queueing.enqueue_build(url, 'a.b', 'bld_1')
        self.assertLess(time.monotonic() - start, 3.5)

    def test_a_mark_that_fails_never_fails_the_enqueue(self):
        redis = Redis()
        redis.fail = True
        with self.assertLogs('omni_prod.idle_gate', 'WARNING'):
            idle_gate.mark(redis)


class Callers(unittest.TestCase):
    def test_every_enqueue_marks_the_activity(self):
        redis = Redis(None)
        q = mock.Mock(connection=redis)
        with mock.patch.object(queueing, 'queue', return_value=q), \
                mock.patch.object(idle_gate, 'short_connection', lambda _u: redis):
            job = queueing.enqueue_build('redis://x', 'a.b', 'bld_1')
        self.assertIs(job, q.enqueue.return_value)
        self.assertIn(idle_gate.ACTIVITY_KEY, redis.values)

    def test_a_failed_enqueue_does_not_wait_on_redis_a_second_time(self):
        redis = Redis(None)
        q = mock.Mock(connection=redis)
        q.enqueue.side_effect = ConnectionError('down')
        with mock.patch.object(queueing, 'queue', return_value=q), \
                mock.patch.object(idle_gate, 'short_connection', lambda _u: redis), self.assertRaises(ConnectionError):
            queueing.enqueue_build('redis://x', 'a.b', 'bld_1')
        self.assertEqual(redis.values, {})

    def test_a_status_poll_marks_a_waiting_job_at_most_once_a_minute(self):
        clock, seen = Clock(), Redis(None)
        with mock.patch.dict(idle_gate._noted, clear=True):
            idle_gate.note_waiting('redis://x', connect=lambda _u: seen, clock=clock)
            self.assertEqual(seen.values, {idle_gate.ACTIVITY_KEY: int(T0)})
            clock.t += idle_gate.NOTE_EVERY_SECONDS - 1
            idle_gate.note_waiting('redis://x', connect=lambda _u: seen, clock=clock)
            self.assertEqual(seen.values[idle_gate.ACTIVITY_KEY], int(T0))

    def test_a_status_poll_never_fails_on_a_redis_that_is_down(self):
        with mock.patch.dict(idle_gate._noted, clear=True), self.assertLogs('omni_prod.idle_gate', 'WARNING'):
            idle_gate.note_waiting('redis://127.0.0.1:1/0')       # the real client, a closed port

    def test_the_build_status_poll_notes_a_job_that_still_waits(self):
        from omni_prod import investor_app as app
        from omni_prod.job_repository import BuildJobDetails
        from omni_prod.models import BuildStatus
        for status, noted in ((BuildStatus.QUEUED.value, 1), (BuildStatus.RUNNING.value, 0)):
            with self.subTest(status):
                jobs = mock.Mock()
                jobs.get_details.return_value = BuildJobDetails(
                    build_id='bld_1', status=status, phase='P', message=None, error_message=None, repair_rounds=0,
                    result_version_id=None, artifact_key=None, error_code=None, evidence={})
                jobs.queue_ahead.return_value = 3
                with mock.patch.object(app, '_v28') as v28, mock.patch.object(app, '_v28_pool', object()), \
                        mock.patch.object(app, '_v28_bearer', return_value='t'), \
                        mock.patch.object(app, '_build_screenshots', return_value=[]), \
                        mock.patch('omni_prod.job_repository.PostgresBuildRepository', return_value=jobs), \
                        mock.patch.object(app, 'PostgresBuildRepository', return_value=jobs), \
                        mock.patch.object(idle_gate, 'note_waiting') as note:
                    v28.resolve_project_key.return_value = ('usr', 'prj_a')
                    out = app.v28_build_status('p', 'bld_1', mock.Mock())
                self.assertEqual(note.call_count, noted)
                self.assertEqual(out['queue_ahead'], 3 if noted else None)

    def test_the_modification_status_poll_notes_a_job_that_still_waits(self):
        from omni_prod import investor_app as app
        for status, noted in (('QUEUED', 1), ('RUNNING', 0)):
            with self.subTest(status):
                repo = mock.Mock()
                repo.get_details.return_value = mock.Mock(status=status, evidence={}, error_code=None)
                with mock.patch.object(app, '_require_durable_backend'), \
                        mock.patch.object(app, '_modification_key', return_value='k'), \
                        mock.patch.object(app, '_modification_error_words', return_value=None), \
                        mock.patch.object(app, 'PostgresModificationRepository', return_value=repo), \
                        mock.patch.object(idle_gate, 'note_waiting') as note:
                    app.v28_modification_status('p', 'mod_1', mock.Mock())
                self.assertEqual(note.call_count, noted)

    def test_a_missing_activity_key_counts_as_activity(self):
        clock, redis = Clock(), Redis(None)
        g = gate(clock, redis)
        g.ran(busy=False)
        clock.t += 1800
        self.assertTrue(g.due())
        self.assertEqual(redis.values, {idle_gate.ACTIVITY_KEY: int(clock.t)})

    def test_the_worker_marks_a_job_when_it_takes_it_and_when_it_ends(self):
        import types
        redis, seen = Redis(None), []

        class Worker:
            def __init__(self, queues, connection, worker_ttl):
                self.connection, self.dequeue_timeout = connection, 120

            def execute_job(self, job, q):
                seen.append(redis.values.pop(idle_gate.ACTIVITY_KEY, None) is not None)
                raise RuntimeError('job died')

            def work(self, **kwargs):
                with self.outer.assertRaises(RuntimeError):
                    self.execute_job(None, None)

        Worker.outer = self
        fake_redis, fake_rq = types.ModuleType('redis'), types.ModuleType('rq')
        fake_redis.Redis = types.SimpleNamespace(from_url=lambda url: redis)
        fake_rq.Worker, fake_rq.Queue = Worker, lambda name, connection: types.SimpleNamespace(name=name, key=name)
        with fake_modules({'redis': fake_redis, 'rq': fake_rq}), mock.patch.object(worker, 'absorb_stale_consumers', lambda c, k: 0), \
                mock.patch.dict(os.environ, {'OMNI_REDIS_URL': 'redis://x'}), redirect_stdout(io.StringIO()):
            worker.main()
        self.assertEqual(seen, [True])
        self.assertIn(idle_gate.ACTIVITY_KEY, redis.values)

    def test_the_intake_loop_does_not_touch_the_database_when_idle(self):
        self.assertEqual(self._intake_passes(fail=False), 1)     # one pass at start, then nothing was enqueued

    def test_a_failed_intake_pass_runs_again_on_the_next_tick(self):
        self.assertEqual(self._intake_passes(fail=True), 3)

    def _intake_passes(self, *, fail):
        from omni_prod.intake import budget, reservation_worker as RW
        calls = []

        class Service:
            def __init__(self, pool):
                pass

            def relay_once(self, enqueue):
                calls.append('relay')
                if fail:
                    raise ConnectionError('down')
                return []

            def reconcile(self):
                return {'unknown': [], 'released': []}

        class Stop(RW._StopFlag):
            ticks = 0

            def wait(self, timeout):
                self.ticks += 1
                if self.ticks == 3:
                    self.set()
                return self.is_set()

        with mock.patch.object(budget, 'ReservationService', Service), mock.patch('omni_prod.db.DatabasePool'), \
                mock.patch.object(RW, '_StopFlag', Stop), mock.patch('omni_prod.queueing.redis_connection', return_value=Redis()), \
                mock.patch.object(idle_gate.time, 'time', Clock()), \
                mock.patch.dict(os.environ, {'OMNI_DATABASE_URL': 'postgres://x', 'OMNI_REDIS_URL': 'redis://x'}), \
                redirect_stdout(io.StringIO()), mock.patch('sys.stderr', io.StringIO()):
            self.assertEqual(RW.relay_main(['maintain', '--loop', '1800']), 0)
        return len(calls)

    def test_the_janitor_loop_does_not_touch_the_database_when_idle(self):
        self.assertEqual(self._janitor_passes(errors=[]), 1)

    def test_a_janitor_pass_that_failed_runs_again_on_the_next_tick(self):
        self.assertEqual(self._janitor_passes(errors=['down']), 3)

    def _janitor_passes(self, *, errors):
        import types
        calls = []

        class Done(BaseException):
            pass

        ticks = []

        def sleep(_s):
            ticks.append(1)
            if len(ticks) == 3:
                raise Done

        def run_once(**deps):
            calls.append(1)
            return {'expired': 0, 'cleaned': 0, 'reaped': 0, 'redispatched': [], 'recovery': None, 'errors': errors}

        ia = types.ModuleType('omni_prod.investor_app')
        ia._v28, ia._v28_pool = types.SimpleNamespace(subscriptions=None), object()
        with fake_modules({'omni_prod.investor_app': ia}), mock.patch.object(maintenance, 'run_once', run_once), \
                mock.patch('omni_prod.worker_tasks.preview_runtime_host', lambda: 'host'), \
                mock.patch('omni_prod.job_repository.PostgresBuildRepository'), \
                mock.patch('omni_prod.preview_repository.PostgresPreviewRepository'), \
                mock.patch('omni_prod.queueing.redis_connection', return_value=Redis()), \
                mock.patch.object(maintenance.time, 'sleep', sleep), mock.patch.object(maintenance, 'INTERVAL_SECONDS', 1800), \
                mock.patch.object(idle_gate.time, 'time', Clock()), \
                mock.patch.dict(os.environ, {'OMNI_REDIS_URL': 'redis://x'}), redirect_stdout(io.StringIO()):
            import omni_prod
            with mock.patch.object(omni_prod, 'investor_app', ia, create=True), self.assertRaises(Done):
                maintenance.main()
        return len(calls)


class VercelPreviews(unittest.TestCase):
    def test_what_the_deployed_function_leaves_out_needs_no_preview(self):
        names = ['tests/test_x.py', 'smoke/a.md', 'BRAND_PACK/logo.png', 'inbox/017-x.md', 'docs/a.md']
        excluded = json.loads((ROOT / 'vercel.json').read_text())['functions']['app.py']['excludeFiles']
        for folder in ('tests', 'smoke', 'BRAND_PACK', 'docs'):
            self.assertIn(folder + '/**', excluded)
        code, out = run('preview', 'x', answer={'files': [{'filename': n} for n in names]})
        self.assertEqual(code, SKIP, out)
        code, out = run('preview', 'x', answer={'files': [{'filename': n} for n in names + ['omni_prod/tests.py']]})
        self.assertEqual(code, BUILD, out)


if __name__ == '__main__':
    unittest.main()
