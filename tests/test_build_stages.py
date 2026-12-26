"""E05: the build has named stages. Each is timed in E13's `stage_timing`, and nothing else about a build changes: the
customer's phases, the final state, the evidence, the calls. The builds go through the real worker (`_run_live_build_job`), the
real AutonomousProductEngine and the gates the worker installs; the model's answers and the sandbox are scripted."""
from __future__ import annotations

import ast
import inspect
import textwrap
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import build_control, build_stages, worker_tasks
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.build_control import BuildCancelled, StageTimer
from omni_prod.build_stages import CUSTOMER_PHASES, STAGES, time_checks
from omni_prod.product_spec import ProductSpec
from omni_prod.repository_patch import FilePatch
from tests.m5_worker_harness import ContractBuildHarness, FakeJobs
from tests.policy_fixtures import verified_chain
from tests.test_build_timing import Clock, Pool, TimedJobs, build, keep_the_workers_globals, ms

WRITE, CHECK, REPAIR = 100, 30, 7          # seconds each step takes on the test's clock
SPEC = ProductSpec.from_dict({'title': 'Todo', 'summary': 'A todo list.', 'stack': ['python'],
                              'requirements': [{'id': 'R1', 'text': 'Items can be added', 'kind': 'functional'}],
                              'acceptance': [{'id': 'AC-1', 'requirement_id': 'R1', 'text': 'an item is added'}]})


def patch(text):
    return (FilePatch('app.py', text),)


class Sandbox:
    """The innermost check: fails until the repository is the good one. The chain's other checks hold a passed record."""

    def __init__(self, clock, error=None):
        self._inner, self.clock, self.error, self.seen = verified_chain(), clock, error, []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        self.clock.now += CHECK
        self.seen.append(repository['app.py'])
        if self.error:
            raise self.error
        good = repository['app.py'] == 'good = 1\n'
        return ExecutionReport(passed=good, failures=() if good else (AcceptanceFailure('AC-1', 'tests failed', 'E'),),
                               build_log='log', tests_executed=2)


def real_build(*, first='bad = 1\n', error=None, split=time_checks):
    """One build whose first version is `first`; the repairer writes the good one. (final write, jobs, sandbox, raised, chain)"""
    clock, box = Clock(), {}

    def takes(seconds, value):
        def step(*args, **kwargs):
            clock.now += seconds
            return value
        return step
    sandbox = Sandbox(clock, error)
    engine = AutonomousProductEngine(
        architect=SimpleNamespace(create_spec=takes(0, SPEC)), generator=SimpleNamespace(generate=takes(WRITE, patch(first))),
        repairer=SimpleNamespace(repair=takes(REPAIR, patch('good = 1\n'))), executor=sandbox)
    engine._preflight = lambda repo, spec, index: repo          # static checks of a real site: not what is timed here
    h = ContractBuildHarness()
    h.engine = engine
    h.jobs = TimedJobs(h.jobs.request, clock, Pool(7.25), dict.fromkeys(CUSTOMER_PHASES, 0))
    timer, raised = StageTimer, None

    def spied(engine, stage_timer):
        box['chain'] = chain_of(engine)
        split(engine, stage_timer)
        box['chain_after'] = chain_of(engine)
    with keep_the_workers_globals(), mock.patch.object(build_stages, 'time_checks', spied), \
            mock.patch.object(build_control, 'StageTimer', lambda jobs, build_id: timer(jobs, build_id, clock=clock)):
        try:
            h.run()
        except Exception as exc:
            raised = exc
    return h.final, h.jobs, sandbox, raised, box


def chain_of(engine):
    chain, link = [], getattr(engine, 'core', engine).executor
    while link is not None:
        chain.append(link)
        link = vars(link).get('_inner')
    return chain


class StagesOfARealBuild(unittest.TestCase):
    def test_writing_checking_and_repairing_are_apart(self):
        final, _, sandbox, raised, _ = real_build()
        self.assertIsNone(raised)
        self.assertEqual(sandbox.seen[:2], ['bad = 1\n', 'good = 1\n'])
        said = ms(final)
        rounds = len(sandbox.seen)
        self.assertEqual(said['GENERATING'], WRITE * 1000)
        self.assertEqual(said['CHECKING'], rounds * CHECK * 1000)
        self.assertEqual(said['REPAIRING'], (rounds - 1) * REPAIR * 1000)
        self.assertEqual(sum(said.values()), final['evidence_json']['stage_timing']['run_ms'])
        self.assertEqual(final['evidence_json']['stage_timing']['version'], 2)      # 1 is #951 alone: the same names, other work

    def test_a_first_version_that_passes_has_no_repair_stage(self):
        final, _, sandbox, raised, _ = real_build(first='good = 1\n')
        self.assertIsNone(raised)
        self.assertEqual(final['target'].value, 'ready', final['error_message'])
        self.assertEqual(sandbox.seen, ['good = 1\n'])
        self.assertNotIn('REPAIRING', ms(final))
        self.assertEqual(ms(final)['CHECKING'], CHECK * 1000)

    def test_a_stop_during_a_round_of_checks_keeps_its_time(self):
        final, _, _, _, _ = real_build(error=BuildCancelled('stopped'))
        self.assertEqual(final['target'].value, 'cancelled')
        self.assertEqual(ms(final)['CHECKING'], CHECK * 1000)
        self.assertEqual(ms(final)['GENERATING'], WRITE * 1000)
        self.assertEqual(final['evidence_json']['stage_timing']['ended_in'], 'CHECKING')

    def test_the_customer_sees_the_same_phases(self):
        _, jobs, _, _, _ = real_build()
        self.assertEqual(jobs.phases, ['PLANNING', 'GENERATING', 'VERIFYING'])

    def test_no_object_is_added_to_the_chain_of_checks(self):
        _, _, _, _, box = real_build()
        self.assertGreater(len(box['chain']), 10)               # the gates the worker installs are really there
        self.assertEqual([id(e) for e in box['chain']], [id(e) for e in box['chain_after']])

    def test_a_build_is_the_same_with_and_without_the_split(self):
        def without_timing(final):
            return {**final, 'evidence_json': {k: v for k, v in final['evidence_json'].items() if k != 'stage_timing'}}
        for first in ('bad = 1\n', 'good = 1\n'):
            timed, plain = real_build(first=first), real_build(first=first, split=lambda engine, timer: None)
            self.assertEqual(timed[0]['target'].value == 'ready', first == 'good = 1\n')        # a ready build and a failed one
            self.assertEqual(repr(without_timing(timed[0])), repr(without_timing(plain[0])))
            self.assertEqual((timed[1].phases, timed[2].seen), (plain[1].phases, plain[2].seen))
            self.assertNotIn('CHECKING', ms(plain[0]))

    def test_the_stages_after_the_engine_are_recorded(self):
        """The version is saved in SAVING and billed in SETTLING: each one's work moves the clock."""
        clock = Clock()
        h = ContractBuildHarness()
        h.jobs = TimedJobs(h.jobs.request, clock, Pool(1), dict.fromkeys(CUSTOMER_PHASES, 0))
        saved = h.workspace.commit.return_value

        def spend(seconds, value=None):
            def step(*args, **kwargs):
                clock.now += seconds
                return value if value is not None else mock.DEFAULT
            return step
        h.platform.brain.decide.side_effect = spend(3)
        h.workspace.commit.side_effect = spend(11, saved)
        timer, settle = StageTimer, worker_tasks.resolve_m5_billing

        def slow_settle(*args, **kwargs):
            clock.now += 13
            return settle(*args, **kwargs)
        with keep_the_workers_globals(), mock.patch.object(worker_tasks, 'resolve_m5_billing', slow_settle), \
                mock.patch('omni_prod.site_content.review_crew', lambda engine, result, **kw: spend(17, result)()), \
                mock.patch.object(worker_tasks.BuildGates, 'install', staticmethod(lambda engine, *, build_prompt, **kw: spend(5, build_prompt)())), \
                mock.patch.object(build_control, 'StageTimer', lambda jobs, build_id: timer(jobs, build_id, clock=clock)):
            h.run()
        said = ms(h.final)
        self.assertEqual({s: said[s] for s in ('ASSEMBLING', 'PREPARING', 'REVIEWING', 'SAVING', 'SETTLING')},
                         {'ASSEMBLING': 3000, 'PREPARING': 5000, 'REVIEWING': 17000, 'SAVING': 11000, 'SETTLING': 13000})
        self.assertEqual(h.final['evidence_json']['stage_timing']['ended_in'], 'SETTLING')


class TimeChecks(unittest.TestCase):
    def timer(self, stage='GENERATING'):
        timer = StageTimer(FakeJobs({}), 'bld_1', clock=Clock())
        timer.mark(stage)
        return timer

    def test_the_arguments_the_report_and_the_error_pass_through(self):
        report, seen = ExecutionReport(passed=True, failures=(), build_log=''), []
        engine = SimpleNamespace(executor=SimpleNamespace(execute=lambda *a, **kw: seen.append((a, kw)) or report))
        time_checks(engine, self.timer())
        self.assertIs(engine.executor.execute('x', repository={}, spec=1), report)
        self.assertEqual(seen, [(('x',), {'repository': {}, 'spec': 1})])
        boom, timer = KeyError('boom'), self.timer()

        def fails(**kwargs):
            raise boom
        engine = SimpleNamespace(executor=SimpleNamespace(execute=fails))
        time_checks(engine, timer)
        with self.assertRaises(KeyError) as said:
            engine.executor.execute(repository={}, spec=1)
        self.assertIs(said.exception, boom)
        self.assertEqual(timer.current(), 'CHECKING')            # where the build stopped

    def test_an_error_the_crew_review_survives_goes_back_to_it(self):
        def fails(**kwargs):
            raise KeyError('boom')
        engine, timer = SimpleNamespace(executor=SimpleNamespace(execute=fails)), self.timer('REVIEWING')
        time_checks(engine, timer)
        with self.assertRaises(KeyError):
            engine.executor.execute(repository={}, spec=1)
        self.assertEqual(timer.current(), 'REVIEWING')

    def test_the_code_writers_tools_run_their_own_chain_and_not_the_builds(self):
        """codegen_tools._on_top copies the build's gates over a fresh chain, with what each instance holds. The timing sits on the
        outermost gate's instance: carried into the copy, a run of the tools would run the build's own chain, paid reviews included."""
        from omni_prod import codegen_tools
        from omni_prod.a4 import AssetPlanExecutor
        ran = []

        class Chain:
            def __init__(self, name):
                self.name = name

            def execute(self, *, repository, spec):
                ran.append(self.name)
                return ExecutionReport(passed=False, failures=(AcceptanceFailure('A', 'm', 'e'),), build_log='')
        gate = object.__new__(AssetPlanExecutor)
        vars(gate).update(_inner=Chain('build'), mode='block', last_check=None, slots=(), images={})
        engine, timer = SimpleNamespace(executor=gate), self.timer()
        time_checks(engine, timer)
        tools, copies, _ = codegen_tools._on_top(engine.executor, Chain('tools'))
        self.assertEqual(len(copies), 1)
        tools.execute(repository={}, spec=1)
        self.assertEqual(ran, ['tools'])
        self.assertEqual(timer.current(), 'GENERATING')          # a run of the tools is part of the writing
        engine.executor.execute(repository={}, spec=1)
        self.assertEqual(ran, ['tools', 'build'])

    def test_a_failed_check_outside_the_loop_starts_no_repair(self):
        timer = self.timer('REVIEWING')
        engine = SimpleNamespace(executor=SimpleNamespace(execute=lambda **kw: SimpleNamespace(passed=False)))
        time_checks(engine, timer)
        engine.executor.execute(repository={}, spec=1)
        self.assertEqual(timer.current(), 'REVIEWING')

    def test_a_chain_that_cannot_be_timed_is_said_and_still_runs(self):
        class Fixed:
            __slots__ = ()

            def execute(self, **kwargs):
                return 'ran'
        engine = SimpleNamespace(executor=Fixed())
        with self.assertLogs('omni_prod.build_stages', 'WARNING'):
            time_checks(engine, self.timer())
        self.assertEqual(engine.executor.execute(), 'ran')
        time_checks(SimpleNamespace(), self.timer())            # an engine with no chain (some test doubles)


class OneListOfNames(unittest.TestCase):
    def test_the_worker_uses_every_name_once_and_in_order(self):
        """A stage the worker marks and the list does not name would be printed without its place in the report; a name nobody
        marks would be a stage that never exists. CHECKING and REPAIRING are marked by time_checks, at the call before the engine."""
        tree = ast.parse(textwrap.dedent(inspect.getsource(worker_tasks._run_live_build_job)))
        marks = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called = ast.unparse(node.func)
            if called == 'stage_timer.mark':
                marks.append((node.lineno, node.args[0].value))
            elif called == '_report_phase':
                marks.append((node.lineno, node.args[2].value))
            elif called == 'time_checks':
                marks += [(node.lineno, 'CHECKING'), (node.lineno, 'REPAIRING')]
        self.assertEqual(['STARTING', *(name for _, name in sorted(marks, key=lambda m: m[0]))], list(STAGES))
        reported = [n.args[2].value for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == '_report_phase']
        self.assertEqual(sorted(reported), sorted(CUSTOMER_PHASES))

    def test_the_report_prints_the_stages_in_the_builds_order(self):
        from scripts import build_timing_report
        self.assertEqual(build_timing_report.ORDER, (*STAGES, 'RUN'))

    def test_a_ready_build_reports_its_customer_phases_inside_the_stages(self):
        final, jobs, _ = build()
        self.assertEqual([s for s in ms(final) if s in CUSTOMER_PHASES], jobs.phases)
        self.assertEqual([s for s in STAGES if s in ms(final)], list(ms(final)))


if __name__ == '__main__':
    unittest.main()
