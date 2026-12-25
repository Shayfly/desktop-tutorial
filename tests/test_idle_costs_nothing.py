"""Idle time costs nothing (the owner 2026-12-25): the worker's maintenance loops leave the database asleep when nothing was
enqueued, an enqueue wakes them again, and the Neon preview prune finishes what it starts. No database, no Redis, no network."""
from __future__ import annotations

import io
import json
import os
import pathlib
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

import yaml

from omni_prod import idle_gate, maintenance, queueing, worker
from tests.fake_modules import fake_modules
from tests.test_vercel_ignore_build import BUILD, SKIP, run

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import neon_preview_branches as N  # noqa: E402

HOUR = 3600
T0 = 1_000 * 7200.0          # a boundary of the 2-hour idle period


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class Redis:
    def __init__(self):
        self.values, self.fail = {}, False

    def get(self, key):
        if self.fail:
            raise ConnectionError('down')
        value = self.values.get(key)
        return None if value is None else str(value).encode()

    def set(self, key, value):
        if self.fail:
            raise ConnectionError('down')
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
        for bad in ('2h', '-1', '1.5'):
            with self.assertRaises(RuntimeError):
                idle_gate.idle_seconds({'OMNI_IDLE_SWEEP_SECONDS': bad})

    def test_a_mark_that_fails_never_fails_the_enqueue(self):
        redis = Redis()
        redis.fail = True
        with self.assertLogs('omni_prod.idle_gate', 'WARNING'):
            idle_gate.mark(redis)


class Callers(unittest.TestCase):
    def test_every_enqueue_marks_the_activity(self):
        redis = Redis()
        q = mock.Mock(connection=redis)
        with mock.patch.object(queueing, 'queue', return_value=q):
            job = queueing.enqueue_build('redis://x', 'a.b', 'bld_1')
        self.assertIs(job, q.enqueue.return_value)
        self.assertIn(idle_gate.ACTIVITY_KEY, redis.values)

    def test_an_enqueue_that_failed_marks_the_activity_too(self):
        redis = Redis()
        q = mock.Mock(connection=redis)
        q.enqueue.side_effect = ConnectionError('down')
        with mock.patch.object(queueing, 'queue', return_value=q), self.assertRaises(ConnectionError):
            queueing.enqueue_build('redis://x', 'a.b', 'bld_1')
        self.assertIn(idle_gate.ACTIVITY_KEY, redis.values)

    def test_the_worker_marks_a_job_when_it_takes_it_and_when_it_ends(self):
        import types
        redis, seen = Redis(), []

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
        from omni_prod.intake import budget, reservation_worker as RW
        calls = []

        class Service:
            def __init__(self, pool):
                pass

            def relay_once(self, enqueue):
                calls.append('relay')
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
                redirect_stdout(io.StringIO()):
            self.assertEqual(RW.relay_main(['maintain', '--loop', '1800']), 0)
        self.assertEqual(calls, ['relay'])            # one pass at start, then nothing was enqueued

    def test_the_janitor_loop_does_not_touch_the_database_when_idle(self):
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
            return {'expired': 0, 'cleaned': 0, 'reaped': 0, 'redispatched': [], 'recovery': None, 'errors': []}

        ia = types.ModuleType('omni_prod.investor_app')
        ia._v28, ia._v28_pool = types.SimpleNamespace(subscriptions=None), object()
        with mock.patch.dict(sys.modules, {'omni_prod.investor_app': ia}), mock.patch.object(maintenance, 'run_once', run_once), \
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
        self.assertEqual(len(calls), 1)


def branch(i):
    return {'id': f'br-{i}', 'name': f'preview/gone/{i}', 'created_at': '2026-11-01T00:00:00Z'}


def prune(statuses, *, branches=2, seconds_per_delete=0, raises=()):
    """-> (rc, deletes by id, output). `statuses` are the DELETE answers in order; the last one repeats."""
    clock, asked, answers = Clock(0.0), [], list(statuses)

    def call(base, method, path, token, accept='application/json'):
        if method == 'GET' and '/pulls' in path:
            return 200, []
        if method == 'GET':
            return 200, {'branches': [branch(i) for i in range(branches)]}
        asked.append(path.rsplit('/', 1)[1])
        clock.t += seconds_per_delete
        if asked[-1] in raises:
            raise TimeoutError('slow')
        return (answers.pop(0) if len(answers) > 1 else answers[0]), None

    out = io.StringIO()
    with mock.patch.object(N, '_call', call), mock.patch.object(N, '_clock', clock), \
            mock.patch.object(N, '_sleep', lambda s: None), mock.patch.object(N, '_wall', lambda: 10_000 + clock.t), \
            mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't', N.JOB_START_ENV: '10000'}), redirect_stdout(out):
        rc = N.main(['--project', 'p', '--repo', 'o/r', '--apply'])
    return rc, asked, out.getvalue()


class Prune(unittest.TestCase):
    def test_a_locked_project_is_retried_and_the_branch_is_deleted(self):
        rc, asked, out = prune([423, 423, 200], branches=1)
        self.assertEqual((rc, asked), (0, ['br-0'] * 3))
        self.assertIn('0 remaining; 1 deleted', out)

    def test_the_retry_is_bounded_and_another_status_is_not_retried(self):
        _, asked, out = prune([423], branches=1)
        self.assertEqual(len(asked), len(N.CREATE_BACKOFF_SECONDS) + 1)
        self.assertIn('not deleted', out)
        self.assertEqual(len(prune([500], branches=1)[1]), 1)

    def test_one_failed_delete_does_not_end_the_prune(self):
        _, asked, out = prune([200], raises=('br-0',))
        self.assertEqual(asked, ['br-0', 'br-1'])
        self.assertIn('HTTP TimeoutError', out)

    def test_the_prune_stops_in_time_and_says_how_many_are_left(self):
        rc, asked, out = prune([200], branches=20, seconds_per_delete=100)
        self.assertEqual(len(asked), 10)
        self.assertIn('10 preview branches left for the next run', out)
        self.assertLess(N.PRUNE_TOTAL_SECONDS, N.JOB_TIMEOUT_SECONDS - 120)
        self.assertEqual(rc, 0)

    def test_a_pr_opened_during_a_long_prune_keeps_its_database(self):
        def refs(repo, token, reads=[]):                 # noqa: B006 - one list per patch
            reads.append(1)
            return set() if len(reads) == 1 else {f'gone/{N.REREAD_OPEN_EVERY + 1}'}

        with mock.patch.object(N, 'open_pr_refs', refs):
            _, asked, out = prune([200], branches=N.REREAD_OPEN_EVERY + 3)
        self.assertNotIn(f'br-{N.REREAD_OPEN_EVERY + 1}', asked)
        self.assertEqual(len(asked), N.REREAD_OPEN_EVERY + 2)
        self.assertIn('its PR opened during this run', out)

    def test_the_daily_run_deletes_and_a_dispatch_is_still_a_dry_run(self):
        wf = yaml.safe_load((ROOT / '.github/workflows/neon-preview-branches.yml').read_text())
        step = {s['name']: s for s in wf['jobs']['hygiene']['steps'] if 'name' in s}['prune (dispatch and daily) and alert']
        self.assertEqual(step['env'], {'APPLY': "${{ github.event_name == 'schedule' && 'true' || inputs.apply }}",
                                       'MIN_AGE_HOURS': "${{ github.event_name == 'schedule' && '24' || '1' }}"})
        self.assertIn('--min-age-hours "$MIN_AGE_HOURS" $flag', step['run'])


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
