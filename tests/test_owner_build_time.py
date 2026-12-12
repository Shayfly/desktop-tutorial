"""The owner, 2026-12-12: "לא מעניין אותי שנגמר הזמן... אני מעדיף שיהיה ללא הגבלת זמן, העיקר שהוא יבנה לי בסוף את מה
שצריך", then "סבבה, נמשיך עם ללא הגבלת זמן, עד תקרה של 90 דקות... בשביל הבטיחות".

His staged builds (the stage plan bound) are not stopped at BUILD_STOP_AT_SECONDS (1020 s). They end only when nothing
progressed for OWNER_BUILD_PROGRESS_WINDOW_SECONDS, or at the 90-minute OWNER_BUILD_CEILING_SECONDS. Every other build
keeps the 1020 s stop. The queue limit and the janitor's age limit of his builds are past the ceiling.

Real path: the real BuildControl (its clock is the only thing replaced, so 25 minutes take no time), the real stream
reader _read_anthropic_stream fed the bytes a thinking model sends (pings), the real stream_wall_seconds, the real
worker choice build_control_for, the real failure_code, the real queueing.build_job_timeout(_for) and the janitor's real
stale_builds_with_limits SQL text and parameters. Mutations: tests/negative_controls/owner_build_time.json.
"""
from __future__ import annotations

import json
import unittest

from omni_prod import maintenance
from omni_prod import queueing as Q
from omni_prod.build_control import BuildControl, BuildDeadline, install
from omni_prod.model_gateway import ANTHROPIC_STREAM_WALL_SECONDS, _read_anthropic_stream, stream_wall_seconds
from omni_prod.worker_tasks import build_control_for, failure_code

OWNER = 'usr_GCWlMxENgr9vpwph'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Jobs:
    def __init__(self):
        self.events = []

    def add_event(self, build_id, kind, message):
        self.events.append((kind, message))

    def checkpoint(self, build_id):
        return False

    def seconds_since_first_start(self, build_id):
        return 0.0


def _line(event: dict) -> bytes:
    return f'data: {json.dumps(event)}\n'.encode()


class ThinkingStream:
    """What a model with its thinking display omitted sends while it thinks: a ping every `every` s for `seconds` s,
    then the answer. Each readline moves the build's clock, as the real socket's wait does."""

    def __init__(self, clock: Clock, seconds: float, every: float = 10.0):
        self.clock = clock
        start = {'type': 'message_start', 'message': {'id': 'm', 'model': 'claude-opus-5-5', 'usage': {}}}
        pings = [_line({'type': 'ping'}) for _ in range(int(seconds // every))]
        self.lines = [_line(start), *pings,
                      _line({'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}}),
                      _line({'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': 'ok'}}),
                      _line({'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {}}),
                      _line({'type': 'message_stop'})]
        self.every = every

    def readline(self):
        if not self.lines:
            return b''
        self.clock.advance(self.every)
        return self.lines.pop(0)


def _stream(control: BuildControl, clock: Clock, seconds: float) -> dict:
    """One streaming model call of the build, as OpenAICompatibleGateway makes it (wall from the build's time left)."""
    wall = stream_wall_seconds(control.time_left)
    return _read_anthropic_stream(ThinkingStream(clock, seconds), wall_seconds=wall, clock=clock, idle_seconds=300.0,
                                  on_read_budget=lambda budget: None,
                                  build_stop=wall < ANTHROPIC_STREAM_WALL_SECONDS, on_progress=control.progress)


class OwnerStagedBuild(unittest.TestCase):
    def setUp(self):
        self.clock, self.jobs = Clock(), Jobs()

    def owner(self):
        return BuildControl.owner_staged(self.jobs, 'bld_owner', clock=self.clock)

    def test_a_build_that_keeps_progressing_runs_25_minutes_and_is_not_stopped(self):
        control = self.owner()
        control.before_model_call('architecture')
        doc = _stream(control, self.clock, 8 * 60)          # the architecture call: 8 minutes of thinking, pings only
        self.assertEqual(doc['stop_reason'], 'end_turn')
        control.before_model_call('codegen')
        doc = _stream(control, self.clock, 17 * 60)         # the code: 17 minutes, longer than the progress window
        self.assertEqual(doc['stop_reason'], 'end_turn')
        self.assertGreater(control.elapsed(), 25 * 60)
        self.assertGreater(control.elapsed(), Q.BUILD_STOP_AT_SECONDS)
        control.checkpoint()                                # 25+ minutes in, still running
        control.before_model_call('review')

    def test_a_build_with_no_progress_for_the_window_is_stopped_and_says_why(self):
        control = self.owner()
        control.before_model_call('codegen')
        self.clock.advance(Q.OWNER_BUILD_PROGRESS_WINDOW_SECONDS - 1)
        control.checkpoint()                                # one second inside the window
        self.clock.advance(2)
        with self.assertRaises(BuildDeadline) as caught:
            control.checkpoint()
        self.assertIn('no progress for', str(caught.exception))
        self.assertEqual(failure_code(caught.exception), 'build_timeout')
        self.assertIn('לא הייתה שום התקדמות', self.jobs.events[-1][1])

    def test_the_window_ends_the_build_at_exactly_900_s_without_progress(self):
        control = self.owner()
        control.progress()
        self.clock.advance(Q.OWNER_BUILD_PROGRESS_WINDOW_SECONDS)
        with self.assertRaises(BuildDeadline):
            control.checkpoint()

    def test_the_ceiling_ends_even_a_progressing_build_at_90_minutes(self):
        control = self.owner()
        self.assertEqual(Q.OWNER_BUILD_CEILING_SECONDS, 90 * 60)
        while control.elapsed() < Q.OWNER_BUILD_CEILING_SECONDS - 60:
            self.clock.advance(60)
            control.log('model', 'x')
            control.checkpoint()
        self.clock.advance(60)
        with self.assertRaises(BuildDeadline) as caught:
            control.checkpoint()
        self.assertIn(f'limit {Q.OWNER_BUILD_CEILING_SECONDS} s', str(caught.exception))

    def test_a_streams_bound_is_the_ceiling_not_the_progress_window(self):
        control = self.owner()
        self.clock.advance(30 * 60)
        control.progress()
        self.assertEqual(stream_wall_seconds(control.time_left), ANTHROPIC_STREAM_WALL_SECONDS)


class EveryOtherBuild(unittest.TestCase):
    def test_a_build_that_is_not_staged_still_stops_at_1020_s_with_progress(self):
        clock, jobs = Clock(), Jobs()
        control = BuildControl(jobs, 'bld_customer', clock=clock)
        self.assertIsNone(control.progress_window_seconds)
        while control.elapsed() < Q.BUILD_STOP_AT_SECONDS - 60:
            clock.advance(60)
            control.log('model', 'x')
            control.checkpoint()
        clock.advance(60)
        with self.assertRaises(BuildDeadline) as caught:
            control.checkpoint()
        self.assertIn(f'limit {Q.BUILD_STOP_AT_SECONDS} s', str(caught.exception))

    def test_the_worker_gives_the_owner_control_only_to_a_staged_build(self):
        staged = build_control_for(Jobs(), 'b1', {'binding': 'founder_safety_bound', 'stage_routing': {'plan': 'x'}})
        normal = build_control_for(Jobs(), 'b2', {'binding': 'founder_safety_bound'})
        self.assertEqual((staged.stop_at_seconds, staged.progress_window_seconds, staged.repair_until_seconds),
                         (Q.OWNER_BUILD_CEILING_SECONDS, Q.OWNER_BUILD_PROGRESS_WINDOW_SECONDS,
                          Q.OWNER_BUILD_REPAIR_UNTIL_SECONDS))
        self.assertEqual((normal.stop_at_seconds, normal.progress_window_seconds, normal.repair_until_seconds),
                         (Q.BUILD_STOP_AT_SECONDS, None, Q.BUILD_REPAIR_UNTIL_SECONDS))
        self.assertEqual(build_control_for(Jobs(), 'b3', None).stop_at_seconds, Q.BUILD_STOP_AT_SECONDS)

    def test_a_build_that_is_not_staged_reads_no_clock_for_progress(self):
        reads = []
        control = BuildControl(Jobs(), 'b', clock=lambda: reads.append(1) or 0.0)
        before = len(reads)
        control.progress()
        control.log('model', 'x')
        self.assertEqual(len(reads), before)

    def test_install_passes_progress_to_the_gateway(self):
        class Gateway:
            before_call = time_left = on_progress = None
        control, gateway = BuildControl(Jobs(), 'b'), Gateway()
        install(type('E', (), {'executor': None})(), gateway, control)
        self.assertEqual(gateway.on_progress, control.progress)

    def test_an_unknown_progress_window_value_raises(self):
        for bad in (0, -1, True, '900', Q.BUILD_STOP_AT_SECONDS):
            with self.assertRaises(ValueError):
                BuildControl(Jobs(), 'b', progress_window_seconds=bad)


class QueueAndJanitor(unittest.TestCase):
    def test_the_owners_build_jobs_get_a_queue_limit_past_the_ceiling_others_keep_1200(self):
        self.assertEqual(Q.build_job_timeout(OWNER), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS)
        self.assertGreater(Q.build_job_timeout(OWNER), Q.OWNER_BUILD_CEILING_SECONDS + 120)
        for other in ('usr_someone_else', None, ''):
            self.assertEqual(Q.build_job_timeout(other), Q.BUILD_JOB_TIMEOUT_SECONDS)

    def test_a_stored_build_is_looked_up_and_a_missing_request_raises(self):
        pool = _Pool(rows={'bld_o': (OWNER,), 'bld_c': ('usr_c',)})
        self.assertEqual(Q.build_job_timeout_for(pool, 'bld_o'), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS)
        self.assertEqual(Q.build_job_timeout_for(pool, 'bld_c'), Q.BUILD_JOB_TIMEOUT_SECONDS)
        with self.assertRaises(LookupError):
            Q.build_job_timeout_for(pool, 'bld_missing')

    def test_the_janitor_gives_the_owners_builds_their_own_age_limit(self):
        pool = _Pool(rows={}, result=[('bld_c', 45)])
        self.assertEqual(maintenance.stale_builds_with_limits(pool, 45), [('bld_c', 45)])
        self.assertEqual(maintenance.stale_builds(pool, 45), ['bld_c'])
        sql, params = pool.executed[0]
        self.assertIn('LEFT JOIN build_requests', sql)
        self.assertEqual(params, (OWNER, Q.OWNER_STALE_BUILD_MINUTES, 45, OWNER, Q.OWNER_STALE_BUILD_MINUTES, 45))
        self.assertGreater(Q.OWNER_STALE_BUILD_MINUTES * 60, Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS)

    def test_an_operators_founder_list_does_not_widen_the_owners_queue_limit(self):
        """Review of #720 (B, S3): the limit follows pricing.owner_account, never OMNI_FOUNDER_ACCOUNT_IDS, which an operator
        may widen (pricing.m5_founder_account)."""
        from unittest import mock
        with mock.patch.dict('os.environ', {'OMNI_FOUNDER_ACCOUNT_IDS': f'{OWNER},usr_other'}):
            self.assertEqual(Q.build_job_timeout('usr_other'), Q.BUILD_JOB_TIMEOUT_SECONDS)
            self.assertEqual(Q.build_job_timeout(OWNER), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS)


class EveryEnqueueSiteSendsTheAccountsQueueLimit(unittest.TestCase):
    """Review of #720 (reviewer A, S2): the three places that put a build on the queue -- the API's admission, the outbox
    relay and the janitor -- each send the build's account limit. Only the queue call itself is recorded."""

    def setUp(self):
        from unittest import mock
        self.sent = []
        record = lambda url, func, *args, **kw: self.sent.append((func, args, kw))
        self.enterContext(mock.patch('omni_prod.queueing.enqueue_build', record))
        self.pool = _Pool(rows={'bld_o': (OWNER,), 'bld_c': ('usr_c',)})

    def test_the_api_admission(self):
        from unittest import mock
        import omni_prod.investor_app as ia
        with mock.patch.object(ia, 'enqueue_build', lambda url, func, *args, **kw: self.sent.append((func, args, kw))):
            ia._enqueue_build('redis://x', 'bld_o', OWNER)
            ia._enqueue_build('redis://x', 'bld_c', 'usr_c')
        self.assertEqual([(a, kw['timeout']) for _, a, kw in self.sent],
                         [(('bld_o',), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS), (('bld_c',), Q.BUILD_JOB_TIMEOUT_SECONDS)])

    def test_the_outbox_relay(self):
        from unittest import mock
        from omni_prod import build_outbox_relay
        from omni_prod.job_repository import PostgresBuildRepository

        def dispatch(repo, enqueue, **kw):
            for build_id in ('bld_o', 'bld_c'):
                enqueue(build_id)
            return ['bld_o', 'bld_c']
        with mock.patch.object(PostgresBuildRepository, 'dispatch_pending_outbox', dispatch):
            build_outbox_relay.relay_once(self.pool, 'redis://x')
        self.assertEqual([(a, kw['timeout']) for _, a, kw in self.sent],
                         [(('bld_o',), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS), (('bld_c',), Q.BUILD_JOB_TIMEOUT_SECONDS)])

    def test_the_api_admission_endpoint(self):
        """Review of #720 (A, S1): the endpoint itself (v28_build_async), on the admission harness of
        tests/test_m5_build_economics.py, sends build_job_timeout of the build's account."""
        import importlib.util
        from pathlib import Path
        from unittest import mock
        import omni_prod.investor_app as ia
        spec = importlib.util.spec_from_file_location('_m5_admission', Path(__file__).with_name('test_m5_build_economics.py'))
        m5 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m5)
        asked = []
        with mock.patch.object(ia, 'build_job_timeout', lambda account: asked.append(account) or 4321):
            _, _, enqueue, _, exc = m5.DurableBuildRouteReservationTests('run')._run()
        self.assertIsNone(exc)
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs.get('timeout'), 4321)
        self.assertEqual(asked, ['usr_1'])

    def test_the_janitors_redispatch_and_recovery_loop(self):
        """Review of #720 (A, S1): maintenance.main()'s own enqueue, as main() hands it to run_once."""
        from types import SimpleNamespace
        from unittest import mock
        import omni_prod.investor_app as ia

        class Stop(BaseException):
            pass
        seen = {}

        def run_once(**deps):
            seen.update(deps)
            raise Stop
        with mock.patch.object(ia, '_v28_pool', self.pool), \
                mock.patch.object(ia, '_v28', SimpleNamespace(subscriptions=None)), \
                mock.patch('omni_prod.worker_tasks.preview_runtime_host', lambda: 'host'), \
                mock.patch('omni_prod.job_repository.PostgresBuildRepository'), \
                mock.patch('omni_prod.preview_repository.PostgresPreviewRepository'), \
                mock.patch.object(maintenance, 'run_once', run_once), \
                mock.patch.dict('os.environ', {'OMNI_REDIS_URL': 'redis://x'}):
            with self.assertRaises(Stop):
                maintenance.main()
            seen['enqueue'](maintenance.BUILD_JOB, 'bld_o')
            seen['enqueue'](maintenance.BUILD_JOB, 'bld_c')
        self.assertEqual([(a, kw.get('timeout')) for _, a, kw in self.sent],
                         [(('bld_o',), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS), (('bld_c',), Q.BUILD_JOB_TIMEOUT_SECONDS)])

    def test_the_janitors_one_off_recovery_pass(self):
        """Review of #720 (A, S1): maintenance.recover_now()'s own enqueue."""
        from types import SimpleNamespace
        from unittest import mock
        import omni_prod.investor_app as ia

        def recover(pool, *, enqueue, **kw):
            enqueue(maintenance.BUILD_JOB, 'bld_o')
            enqueue(maintenance.BUILD_JOB, 'bld_c')
            return {}
        with mock.patch.object(ia, '_v28_pool', self.pool), \
                mock.patch.object(ia, '_v28', SimpleNamespace(subscriptions=None)), \
                mock.patch.object(maintenance, 'recover_lost_running', recover), \
                mock.patch.dict('os.environ', {'OMNI_REDIS_URL': 'redis://x'}):
            maintenance.recover_now(15)
        self.assertEqual([(a, kw.get('timeout')) for _, a, kw in self.sent],
                         [(('bld_o',), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS), (('bld_c',), Q.BUILD_JOB_TIMEOUT_SECONDS)])

    def test_the_janitor(self):
        maintenance.enqueue_job(self.pool, 'redis://x', maintenance.BUILD_JOB, 'bld_o')
        maintenance.enqueue_job(self.pool, 'redis://x', maintenance.BUILD_JOB, 'bld_c')
        maintenance.enqueue_job(self.pool, 'redis://x', maintenance.MODIFICATION_JOB, 'mod_1')
        self.assertEqual([(a, kw.get('timeout')) for _, a, kw in self.sent],
                         [(('bld_o',), Q.OWNER_BUILD_JOB_TIMEOUT_SECONDS), (('bld_c',), Q.BUILD_JOB_TIMEOUT_SECONDS),
                          (('mod_1',), None)])


class TheHeartbeatFollowsALongStream(unittest.TestCase):
    """Review of #720 (A, N2): one model step of the owner's may stream for up to an hour with no step boundary. Its
    progress refreshes the heartbeat at most once a minute, so recover_lost_running (15 minutes) does not requeue it."""

    class Beats(Jobs):
        def __init__(self, error=None):
            super().__init__()
            self.beats, self.error = [], error

        def checkpoint(self, build_id):
            self.beats.append(build_id)
            if self.error is not None:
                raise self.error
            return False

    def test_the_owners_progress_beats_at_most_once_a_minute(self):
        clock, jobs = Clock(), self.Beats()
        control = BuildControl.owner_staged(jobs, 'bld_o', clock=clock)
        for step in (10, 20, 29.5):
            clock.advance(step)
            control.progress()
        self.assertEqual(jobs.beats, [])                       # 59.5 s
        clock.advance(0.5)
        control.progress()
        self.assertEqual(jobs.beats, ['bld_o'])                # 60 s
        clock.advance(59)
        control.progress()
        self.assertEqual(len(jobs.beats), 1)
        clock.advance(1)
        control.progress()
        self.assertEqual(len(jobs.beats), 2)

    def test_an_hour_of_pings_keeps_the_heartbeat_fresh(self):
        clock, jobs = Clock(), self.Beats()
        control = BuildControl.owner_staged(jobs, 'bld_o', clock=clock)
        _stream(control, clock, seconds=3000)
        self.assertGreaterEqual(len(jobs.beats), 3000 // Q.OWNER_BUILD_HEARTBEAT_SECONDS - 1)
        self.assertLess(Q.OWNER_BUILD_HEARTBEAT_SECONDS, maintenance.LOST_RUNNING_MINUTES * 60)

    def test_every_other_build_takes_no_heartbeat_from_progress(self):
        clock, jobs = Clock(), self.Beats()
        control = BuildControl(jobs, 'bld_c', clock=clock)
        for _ in range(5):
            clock.advance(120)
            control.progress()
        self.assertEqual(jobs.beats, [])

    def test_the_start_of_a_model_call_is_progress(self):
        """Review of #720 (B, N4/B10): the model call's own log line counts as progress, so the window measures the time
        to the model's first byte from the call, not from the step before it."""
        clock, jobs = Clock(), self.Beats()
        control = BuildControl.owner_staged(jobs, 'bld_o', clock=clock)
        clock.advance(800)
        control.before_model_call('codegen')
        self.assertEqual(control.since_progress(), 0)
        self.assertEqual(jobs.events[-1][0], 'model')

    def test_a_refused_heartbeat_stops_the_worker_and_an_error_does_not(self):
        from omni_prod.job_repository import StaleWorker
        clock = Clock()
        control = BuildControl.owner_staged(self.Beats(StaleWorker('refused')), 'bld_o', clock=clock)
        clock.advance(60)
        with self.assertRaises(StaleWorker):
            control.progress()
        control = BuildControl.owner_staged(self.Beats(RuntimeError('db down')), 'bld_o', clock=clock)
        clock.advance(60)
        control.progress()                                    # logged, the stream goes on


class TheCeilingIsPerBuild(unittest.TestCase):
    """The owner, 2026-12-12 evening, on the 90-minute ceiling: "2 לכל בניה" -- per build, not per run. A recovery run
    (maintenance.MAX_RECOVERY) gets only what is left since the build's first start."""

    def test_a_recovery_run_gets_only_what_is_left_and_stops_at_the_total(self):
        clock = Clock()
        control = BuildControl.owner_staged(Jobs(), 'bld_o', clock=clock, used_seconds=3600)
        self.assertEqual(control.time_left(), Q.OWNER_BUILD_CEILING_SECONDS - 3600)
        self.assertEqual(control.elapsed(), 3600)
        clock.advance(Q.OWNER_BUILD_CEILING_SECONDS - 3600 - 1)
        control.progress()
        control.checkpoint()                                   # 89:59 of the build: still running
        clock.advance(1)
        with self.assertRaises(BuildDeadline) as caught:
            control.checkpoint()
        self.assertIn(f'limit {Q.OWNER_BUILD_CEILING_SECONDS} s', str(caught.exception))
        self.assertEqual(failure_code(caught.exception), 'build_timeout')

    def test_a_build_whose_time_is_used_up_stops_at_its_first_checkpoint_and_says_so(self):
        jobs = Jobs()
        control = BuildControl.owner_staged(jobs, 'bld_o', clock=Clock(), used_seconds=Q.OWNER_BUILD_CEILING_SECONDS + 60)
        self.assertTrue(control.out_of_repair_time())
        with self.assertRaises(BuildDeadline):
            control.checkpoint()
        self.assertIn('90 דקות', jobs.events[-1][1])

    def test_the_progress_window_starts_afresh_with_the_run(self):
        control = BuildControl.owner_staged(Jobs(), 'bld_o', clock=Clock(), used_seconds=3600)
        self.assertEqual(control.since_progress(), 0)

    def test_the_worker_reads_the_time_used_from_the_build_and_never_guesses(self):
        class Used(Jobs):
            def __init__(self, used):
                super().__init__()
                self.used = used

            def seconds_since_first_start(self, build_id):
                if isinstance(self.used, Exception):
                    raise self.used
                return self.used
        staged = {'binding': 'founder_safety_bound', 'stage_routing': {'plan': 'x'}}
        self.assertEqual(build_control_for(Used(3600.0), 'b1', staged, clock=Clock()).time_left(),
                         Q.OWNER_BUILD_CEILING_SECONDS - 3600)
        with self.assertRaises(LookupError):
            build_control_for(Used(LookupError('no start')), 'b1', staged)
        self.assertEqual(build_control_for(Used(LookupError('unused')), 'b2', None).stop_at_seconds,
                         Q.BUILD_STOP_AT_SECONDS)
        for bad in (-1, True, 'x', float('nan')):
            with self.assertRaises(ValueError):
                BuildControl.owner_staged(Jobs(), 'b', used_seconds=bad)


class _Pool:
    def __init__(self, rows, result=None):
        self.rows, self.result, self.executed = rows, result, []

    def connection(self):
        pool = self

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def cursor(self):
                return Cur()

        class Cur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params):
                pool.executed.append((sql, params))
                self.params = params

            def fetchone(self):
                return pool.rows.get(self.params[0])

            def fetchall(self):
                return list(pool.result or [])
        return Conn()


if __name__ == '__main__':
    unittest.main()
