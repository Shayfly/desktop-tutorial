"""E13: every build records the time of each stage and its queue wait, and the offline report turns exported builds into
median, P95 and P99. The builds here go through the real worker function (`_run_live_build_job`) with the repository's own
test doubles (tests/m5_worker_harness.py); the queue wait on a real database is in tests/test_queue_position_pg.py."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import build_control, evidence_export, metrics, product_review, worker_tasks
from omni_prod.build_control import BuildCancelled, StageTimer
from omni_prod.build_stages import CUSTOMER_PHASES
from omni_prod.infrastructure_provisioner import InfrastructureProvisioningService, MemoryInfrastructureBindingRepository
from omni_prod.product_architect import ProductArchitect
from tests.m5_worker_harness import ContractBuildHarness, FakeJobs
from tests.test_m5_infrastructure_contracts import PROMPT, _CountingProvisioner

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'build_timing_report.py'


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class Pool:
    """One answer to the queue-wait read, or an error."""

    def __init__(self, seconds=None, error=None, continued=False):
        self.seconds, self.error, self.continued, self.asked = seconds, error, continued, 0

    @contextlib.contextmanager
    def connection(self):
        self.asked += 1
        if self.error:
            raise self.error
        yield SimpleNamespace(execute=lambda sql, params: SimpleNamespace(fetchone=lambda: (self.seconds, self.continued)))


class TimedJobs(FakeJobs):
    """The harness's jobs double, with the phase write of the real repository. Each phase begins by moving the clock."""

    def __init__(self, request, clock, pool, seconds):
        super().__init__(request)
        self.clock, self.pool, self.seconds, self.phases = clock, pool, dict(seconds), []

    def update_phase(self, build_id, phase, message=''):
        self.phases.append(phase)
        self.clock.now += self.seconds[phase]      # the work of this phase


def keep_the_workers_globals():
    """The worker points product_review's quarantine lookup at its own jobs pool and leaves it there; a test that runs it
    puts the lookup back, or a later test asks this file's fake pool (tests-shard 4 on 66680568: two tests of
    test_gate_mutations_20261110 failed)."""
    return mock.patch.object(product_review, '_QUARANTINE_HISTORY', None)


def build(*, seconds=None, pool=None, contract=None, run=None, **harness):
    """One build through the real worker. Returns (the terminal write, the jobs double, the raised error or None)."""
    clock = Clock()
    h = ContractBuildHarness(contract, **harness)
    h.jobs = TimedJobs(h.jobs.request, clock, pool or Pool(7.25),
                       seconds or {'PLANNING': 2, 'INFRASTRUCTURE': 3, 'ASSETS': 5, 'GENERATING': 60.5, 'VERIFYING': 4})
    real, raised = StageTimer, None
    with keep_the_workers_globals(), \
            mock.patch.object(build_control, 'StageTimer', lambda jobs, build_id: real(jobs, build_id, clock=clock)):
        try:
            h.run(**(run or {}))
        except Exception as exc:
            raised = exc
    return h.final, h.jobs, raised


# the stages of build_stages.py between and after the phases: they take no time on this file's clock (tests/test_build_stages.py)
SETUP, CLOSING = {'ASSEMBLING': 0, 'PREPARING': 0}, {'REVIEWING': 0, 'SAVING': 0, 'SETTLING': 0}


def ms(final) -> dict:
    return {row['stage']: row['ms'] for row in final['evidence_json']['stage_timing']['stages']}


class WorkerRecordsTiming(unittest.TestCase):
    def test_a_ready_build_has_every_stage_and_its_queue_wait(self):
        final, jobs, raised = build()
        self.assertIsNone(raised)
        self.assertEqual(final['target'].value, 'ready')
        timing = final['evidence_json']['stage_timing']
        self.assertEqual(ms(final), {'STARTING': 0, 'PLANNING': 2000, **SETUP, 'GENERATING': 60500, 'VERIFYING': 4000, **CLOSING})
        self.assertEqual(jobs.phases, [s for s in ms(final) if s in CUSTOMER_PHASES])       # every phase the worker reported, in order
        self.assertEqual(timing['run_ms'], 66500)
        self.assertEqual(timing['queue_wait_ms'], 7250)
        self.assertFalse(timing['partial'])

    def test_a_build_with_infrastructure_and_assets_has_all_five_phases(self):
        contract = ProductArchitect().compile(PROMPT, project_id='prj_gate', contract_version=1)
        infrastructure = InfrastructureProvisioningService(
            provisioner=_CountingProvisioner(), repository=MemoryInfrastructureBindingRepository())
        verified = {'required_ready': True, 'status': 'VERIFIED', 'requirements': []}
        capability = SimpleNamespace(prepare=lambda **kw: verified, finalize_native=lambda **kw: verified)
        final, _, raised = build(contract=contract, run={'infrastructure_stage': infrastructure, 'capability_stage': capability})
        self.assertIsNone(raised)
        self.assertEqual(final['target'].value, 'ready')
        self.assertEqual(ms(final), {'STARTING': 0, 'PLANNING': 2000, 'INFRASTRUCTURE': 3000, 'ASSETS': 5000,
                                     **SETUP, 'GENERATING': 60500, 'VERIFYING': 4000, **CLOSING})
        self.assertEqual(final['evidence_json']['stage_timing']['run_ms'], 74500)

    def test_a_build_that_raised_keeps_the_time_until_it_stopped(self):
        final, _, raised = build(engine_exc=RuntimeError('boom'))
        self.assertIsInstance(raised, RuntimeError)
        self.assertEqual(final['target'].value, 'failed')
        self.assertEqual(ms(final), {'STARTING': 0, 'PLANNING': 2000, **SETUP, 'GENERATING': 60500})
        self.assertEqual(final['evidence_json']['stage_timing']['ended_in'], 'GENERATING')

    def test_a_build_its_owner_stopped_has_its_timing(self):
        final, _, _ = build(engine_exc=BuildCancelled('stopped'))
        self.assertEqual(final['target'].value, 'cancelled')
        self.assertEqual(ms(final)['GENERATING'], 60500)

    def test_a_queue_wait_that_cannot_be_read_changes_nothing_else(self):
        final, _, raised = build(pool=Pool(error=OSError('database gone')))
        self.assertIsNone(raised)
        self.assertEqual(final['target'].value, 'ready')
        timing = final['evidence_json']['stage_timing']
        self.assertIsNone(timing['queue_wait_ms'])
        self.assertEqual(timing['queue_wait_note'], 'not read: OSError from the database')
        self.assertEqual(timing['run_ms'], 66500)

    def test_a_queue_wait_that_does_not_answer_does_not_hold_the_build(self):
        release = threading.Event()
        self.addCleanup(release.set)
        pool = Pool(5)
        pool.connection = lambda: release.wait(20)          # a pool with no free connection
        began = time.monotonic()
        with mock.patch.object(build_control, 'QUEUE_WAIT_READ_SECONDS', 0.1):
            final, _, raised = build(pool=pool)
        self.assertLess(time.monotonic() - began, 10)
        self.assertIsNone(raised)
        self.assertEqual(final['target'].value, 'ready')
        timing = final['evidence_json']['stage_timing']
        self.assertIsNone(timing['queue_wait_ms'])
        self.assertEqual(timing['queue_wait_note'], 'not read: no answer in 0.1 s')
        self.assertEqual(ms(final)['GENERATING'], 60500)

    def test_the_first_heartbeat_does_not_wait_for_the_queue_wait_read(self):
        said = []

        class Watched(Pool):
            def connection(self):
                said.append('read')
                return super().connection()

        with mock.patch.object(TimedJobs, 'checkpoint', lambda self, build_id: said.append('heartbeat'), create=True):
            final, _, raised = build(pool=Watched(3))
        self.assertIsNone(raised)
        self.assertEqual(said[:2], ['heartbeat', 'read'])
        self.assertEqual(final['evidence_json']['stage_timing']['queue_wait_ms'], 3000)

    def test_a_recovered_build_that_fails_in_preflight_is_partial(self):
        def preflight():
            raise RuntimeError('no sandbox')

        final, _, raised = build(pool=Pool(1, continued=True), run={'preflight': preflight})
        self.assertIsNotNone(raised)
        self.assertEqual(final['target'].value, 'failed')
        self.assertTrue(final['evidence_json']['stage_timing']['partial'])

    def test_the_queue_wait_is_read_once(self):
        pool = Pool(1)
        build(pool=pool)
        self.assertEqual(pool.asked, 1)


class TimerNeverRaises(unittest.TestCase):
    def test_a_broken_clock_is_named_in_the_evidence(self):
        ticks = iter([1.0])
        timer = StageTimer(FakeJobs({}), 'bld_1', clock=lambda: next(ticks))
        timer.mark('PLANNING')
        said = timer.evidence()
        self.assertEqual(said['not_measured'], 'StopIteration')
        self.assertNotIn('stages', said)

    def test_timing_evidence_that_raises_does_not_fail_the_build(self):
        with mock.patch.object(StageTimer, 'evidence', side_effect=RuntimeError('x')):
            final, _, raised = build()
        self.assertIsNone(raised)
        self.assertEqual(final['target'].value, 'ready')

    def test_the_stages_add_up_to_the_run(self):
        clock = Clock()
        timer = StageTimer(FakeJobs({}), 'bld_1', clock=clock)
        for stage in ('PLANNING', 'ASSETS', 'GENERATING', 'VERIFYING'):
            clock.now += 0.0004
            timer.mark(stage)
        clock.now += 0.0004
        said = timer.evidence()
        self.assertEqual(sum(r['ms'] for r in said['stages']), said['run_ms'])
        self.assertEqual(said['run_ms'], 2)

    def test_a_continued_run_is_marked_partial(self):
        self.assertTrue(StageTimer(FakeJobs({}), 'bld_1').evidence(partial=True)['partial'])

    def test_the_worker_marks_a_recovered_run_partial(self):
        h = ContractBuildHarness()
        claim = {'epoch': 1, 'checkpoint': None, 'recovery': {'decision': 'restart', 'recovery_attempt': 1},
                 'picture_build_id': 'bld_1'}
        with keep_the_workers_globals(), mock.patch('omni_prod.build_checkpoint.read_claim', return_value=claim):
            with contextlib.suppress(Exception):          # the double pool stops the run later; the terminal write is what is read
                h.run(attempt_pool=mock.MagicMock())
        self.assertTrue(h.final['evidence_json']['stage_timing']['partial'])


def export(build_id, status='ready', **timing):
    """What evidence_export writes for a build, cut to the keys the report reads."""
    out = {'build': {'id': build_id, 'status': status}}
    if timing:
        stages = timing.pop('stages')
        out['stage_timing'] = {'version': 1, 'partial': False, 'queue_wait_ms': 1000, 'run_ms': sum(stages.values()),
                               'stages': [{'stage': s, 'ms': m} for s, m in stages.items()], **timing}
    else:
        out['stage_timing'] = 'NOT_RECORDED'
    return out


class Percentiles(unittest.TestCase):
    def test_nearest_rank_on_known_values(self):
        said = metrics.summarise(range(1, 101))
        self.assertEqual(said, {'n': 100, 'median': 50.5, 'p95': 95, 'p99': 99})

    def test_a_small_sample_gets_no_p95_and_no_p99(self):
        self.assertIsNone(metrics.percentile(list(range(19)), 95))
        self.assertEqual(metrics.percentile(list(range(1, 21)), 95), 19)       # one build lies above it
        self.assertIsNone(metrics.percentile(list(range(99)), 99))

    def test_an_empty_sample_has_no_median(self):
        self.assertEqual(metrics.summarise([]), {'n': 0, 'median': None, 'p95': None, 'p99': None})


class Report(unittest.TestCase):
    def test_ready_and_failed_builds_are_apart(self):
        said = metrics.timing_report([export('a', stages={'GENERATING': 100}),
                                      export('b', 'failed', stages={'GENERATING': 5})])
        self.assertEqual(said['stages']['ready']['GENERATING'], {'n': 1, 'median': 100, 'p95': None, 'p99': None})
        self.assertEqual(said['stages']['not_ready']['GENERATING']['median'], 5)
        self.assertEqual(said['queue_wait']['n'], 2)
        self.assertEqual(said['status'], {'ready': 1, 'failed': 1})

    def test_what_is_left_out_is_counted(self):
        said = metrics.timing_report([
            export('old'), export('again', partial=True, stages={'GENERATING': 1}),
            export('bad', stages={'GENERATING': -1}), export('nan', run_ms=float('nan'), stages={'GENERATING': 1}),
            export('none', queue_wait_ms=None, stages={'GENERATING': 9})])
        self.assertEqual((said['not_recorded'], said['partial'], said['invalid']), (1, 1, ['bad', 'nan']))
        self.assertEqual(said['stages']['ready']['GENERATING']['n'], 1)
        self.assertEqual((said['queue_wait']['n'], said['queue_wait_not_recorded']), (3, 1))
        self.assertEqual(said['queue_wait']['left_out'], 2)
        self.assertEqual(said['left_out'], {'ready': 4, 'not_ready': 0})

    def test_builds_left_out_are_counted_in_their_own_group(self):
        said = metrics.timing_report([export('a', 'failed', partial=True, stages={'GENERATING': 1}), export('b', 'cancelled')])
        self.assertEqual(said['left_out'], {'ready': 0, 'not_ready': 2})

    def test_a_stage_says_how_many_builds_never_ran_it(self):
        said = metrics.timing_report(
            [export(f'b{i}', stages={'GENERATING': 1, **({'ASSETS': 2} if i < 3 else {})}) for i in range(10)])
        self.assertEqual(said['did_not_run']['ready'], {'GENERATING': 0, 'ASSETS': 7, 'RUN': 0})

    def test_two_versions_of_the_stages_are_never_in_one_average(self):
        """Version 1's GENERATING held the checks and the repairs too; version 2's is only the writing (E05)."""
        old = [export(f'v1_{i}', stages={'GENERATING': 900_000}, queue_wait_ms=4000) for i in range(3)]
        new = [export('v2_a', stages={'GENERATING': 100_000, 'CHECKING': 5000}, version=2), export('v2_b', stages={'GENERATING': 300_000}, version=2)]
        for order in (old + new, new + old):               # the newest wins wherever it stands
            said = metrics.timing_report(order)
            self.assertEqual((said['stage_version'], said['older_stages']), (2, 3))
            row = said['stages']['ready']['GENERATING']
            self.assertEqual((row['n'], row['median']), (2, 200_000))
            self.assertEqual((said['left_out']['ready'], said['did_not_run']['ready']['CHECKING']), (3, 1))
            self.assertEqual((said['queue_wait']['n'], said['queue_wait']['median']), (5, 4000))      # the same in every version
            self.assertEqual(said['run_all_versions']['ready'], {'n': 5, 'median': 900_000, 'p95': None, 'p99': None, 'left_out': 0})
            self.assertEqual(said['run_all_versions']['not_ready']['n'], 0)

    def test_builds_of_one_older_version_are_still_reported(self):
        partial = export('v2', stages={'GENERATING': 5}, version=2, partial=True)       # measured by no figure, so it hides none
        said = metrics.timing_report([export('v1', stages={'GENERATING': 7000}), partial])
        self.assertEqual((said['stage_version'], said['older_stages'], said['stages']['ready']['GENERATING']['median']), (1, 0, 7000))

    def test_a_timing_without_a_readable_version_is_invalid(self):
        odd = [export(f'odd_{i}', stages={'GENERATING': 5}, version=v) for i, v in enumerate((None, '2', True, 0, 2.0))]
        said = metrics.timing_report(odd + [export('ok', stages={'GENERATING': 7000}, version=2)])
        self.assertEqual(said['invalid'], [f'odd_{i}' for i in range(5)])
        self.assertEqual(said['stages']['ready']['GENERATING']['n'], 1)

    def test_a_queued_or_running_build_is_not_a_failed_one(self):
        said = metrics.timing_report([export('a', 'queued'), export('b', 'running'), export('c', 'failed', stages={'GENERATING': 1})])
        self.assertEqual((said['unfinished'], said['not_recorded']), (2, 0))
        self.assertEqual(said['left_out'], {'ready': 0, 'not_ready': 0})
        self.assertEqual(said['did_not_run']['not_ready'], {'GENERATING': 0, 'RUN': 0})
        self.assertEqual(said['queue_wait']['left_out'], 2)

    def test_a_build_exported_twice_counts_once_and_its_timing_wins(self):
        old, new = export('a'), export('a', stages={'GENERATING': 7})
        for order in ([old, new], [new, old]):
            said = metrics.timing_report(order)
            self.assertEqual((said['builds'], said['duplicates'], said['not_recorded']), (1, 1, 0))
            self.assertEqual(said['stages']['ready']['GENERATING']['n'], 1)


class Script(unittest.TestCase):
    def run_script(self, exports, *args, raw=None):
        with tempfile.TemporaryDirectory() as tmp:
            for i, data in enumerate(exports):
                pathlib.Path(tmp, f'{i}.json').write_text(json.dumps(data), encoding='utf-8')
            if raw is not None:
                pathlib.Path(tmp, 'broken.json').write_text(raw, encoding='utf-8')
            return subprocess.run([sys.executable, str(SCRIPT), tmp, *args], capture_output=True, text=True, timeout=60)

    def test_every_figure_has_its_sample_size(self):
        done = self.run_script([export(f'b{i}', stages={'GENERATING': i * 1000}) for i in range(1, 21)])
        self.assertEqual(done.returncode, 0, done.stderr)
        row = next(r for r in done.stdout.splitlines() if 'GENERATING' in r)
        self.assertEqual(row.split(), 'GENERATING median 10.5 s (n=20) P95 19.0 s (n=20) P99 not enough builds (n=20) did not run it: 0 left out: 0'.split())

    def test_every_line_says_how_many_builds_it_leaves_out(self):
        done = self.run_script([export('a', stages={'GENERATING': 1}), export('b', partial=True, stages={'GENERATING': 1}), export('c')])
        rows = {r.split()[0]: r for r in done.stdout.splitlines() if 'left out: ' in r and 'median' in r}
        self.assertTrue(rows['GENERATING'].endswith('left out: 2'), done.stdout)
        self.assertTrue(rows['QUEUE'].endswith('left out: 1'), done.stdout)

    def test_the_printed_line_names_the_builds_that_never_ran_the_stage(self):
        done = self.run_script([export(f'b{i}', stages={'GENERATING': 1, **({'ASSETS': 2} if i < 3 else {})}) for i in range(10)]
                               + [export('q', 'queued')])
        row = next(r for r in done.stdout.splitlines() if 'ASSETS' in r)
        self.assertTrue(row.endswith('did not run it: 7  left out: 0'), done.stdout)
        self.assertIn('1 not finished (queued or running)', done.stdout)

    def test_builds_with_an_older_set_of_stages_are_named(self):
        done = self.run_script([export('v1', stages={'GENERATING': 5}), export('v2', stages={'GENERATING': 7000}, version=2)])
        self.assertIn('1 build(s) measured with an older set of stages are left out of the stage figures, which are of version 2', done.stdout)
        row = next(r for r in done.stdout.splitlines() if 'RUN ready' in r)
        self.assertTrue('(n=2)' in row and row.endswith('left out: 0'), done.stdout)

    def test_an_unreadable_file_is_named_and_the_exit_is_not_zero(self):
        done = self.run_script([export('a', stages={'GENERATING': 1})], raw='{')
        self.assertEqual(done.returncode, 1)
        self.assertIn('broken.json', done.stderr)
        self.assertIn('Builds: 1 (ready 1)', done.stdout)

    def test_nothing_to_read_is_an_error(self):
        self.assertEqual(self.run_script([]).returncode, 2)

    def test_the_workers_own_evidence_reaches_the_report(self):
        """The whole way: the worker's evidence, the exporter, the report."""
        final, _, _ = build()
        row = ('bld_1', 'p', 'ready', 'READY', None, None, 0, None, 'c', 'f', 0, 0, json.dumps(final['evidence_json'], default=str), None)
        rows = iter([row])
        conn = SimpleNamespace(execute=lambda sql, params=None: SimpleNamespace(
            fetchone=lambda: next(rows, None), fetchall=lambda: []))
        done = self.run_script([evidence_export.export(conn, 'bld_1', {})], '--json')
        said = json.loads(done.stdout)
        self.assertEqual(said['stages']['ready']['GENERATING'], {'n': 1, 'median': 60500, 'p95': None, 'p99': None})
        self.assertEqual(said['queue_wait']['median'], 7250)


if __name__ == '__main__':
    unittest.main()
