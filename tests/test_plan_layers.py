"""Independent checks of one layer of the plan run together (planning/parallel.py). No database, no provider: the model is a
scripted one on loopback behind the real gateway, the checks are stubs in the real VerificationGroup. The worker's own path is
in tests/test_plan_drives_build_pg.py."""
import contextvars
import itertools
import signal
import threading
import time
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from omni_prod.agent_os.recorder import PlanBoundRecorder, _how_checks_ran
from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
from omni_prod.build_control import BuildCancelled
from omni_prod.planning.graph import ExecutionGraph
from omni_prod.planning.parallel import PaidTurn, PlanLayers, at_once
from omni_prod.verification_group import VerificationGroup
from tests.test_plan_driven_execution import plan_graph

NAMES = {'preview': 'PreviewReadyExecutor', 'behavior': 'BehaviorAcceptanceExecutor', 'browser': 'BrowserFlowExecutor',
         'visual': 'VisualQAExecutor', 'auth': 'AuthFormExecutor', 'review': 'ProductReviewExecutor'}


class Together:
    """Counts the checks that are inside `with` at the same moment."""

    def __init__(self):
        self.lock, self.now, self.most, self.order = threading.Lock(), 0, 0, []

    def inside(self, name: str, seconds: float = 0.05):
        with self.lock:
            self.now, self.most = self.now + 1, max(self.most, self.now + 1)
            self.order.append(name)
        time.sleep(seconds)
        with self.lock:
            self.now -= 1


def group(work, *, runs_at_once=3, graph=None, only=tuple(NAMES), failing=()):
    """The real VerificationGroup over stub checks; `work(name)` is what a check does. With `graph`, the plan's runner."""
    told = {}

    def check(name):
        def go(self, *, repository, spec, report, **context):
            told[name] = context
            work(name)
            if name in failing:
                return ExecutionReport(False, (AcceptanceFailure(name.upper(), f'{name} failed at app.py:{len(name)}'),), name)
            return report
        return go
    threshold = SimpleNamespace(execute=lambda **kw: ExecutionReport(True, (), 'ok', 7),
                                **({} if runs_at_once is None else {'parallel_runs': runs_at_once}))
    made = VerificationGroup(threshold, [type(NAMES[n], (), {'check': check(n), 'group_context': n == 'review'})() for n in only])
    if graph is not None:
        made.stage_runner = PlanLayers(ExecutionGraph.from_dict(graph), threshold)
    return made, told


class TheLayer(unittest.TestCase):
    def run_group(self, work, **kw):
        made, told = group(work, graph=kw.pop('graph', None) or plan_graph(), **kw)
        report = made.execute(repository={}, spec=None)
        return report, made.stage_runner.last, told

    def test_independent_checks_run_together_after_the_preview_and_the_review_runs_last(self):
        seen = Together()
        report, last, told = self.run_group(seen.inside)
        self.assertTrue(report.passed)
        self.assertEqual((seen.most, at_once(last['checks']), last['width']), (3, 3, 3))
        self.assertEqual((seen.order[0], set(seen.order[1:4]), seen.order[4:]),
                         ('preview', {'behavior', 'browser', 'visual'}, ['auth', 'review']))
        by = {c['check']: c for c in last['checks']}
        self.assertEqual({c['task'] for c in last['checks']}, {'T07', 'T08', 'T09', 'T10', 'T15', None})
        self.assertLessEqual(by['PREVIEW']['ended_ms'], min(by[c]['started_ms'] for c in ('BEHAVIOR', 'BROWSER', 'VISUAL')))

    def test_never_more_at_a_time_than_the_sandbox_says_or_the_plan_allows(self):
        for declared, most in ((None, 1), (0, 1), (True, 1), ('3', 1), (1, 1), (2, 2), (50, 3)):
            with self.subTest(declared):
                seen = Together()
                _, last, _ = self.run_group(seen.inside, runs_at_once=declared)
                self.assertEqual((seen.most, last['width']), (most, most))
                if most == 1:
                    self.assertEqual(seen.order, list(NAMES))

    def test_the_plan_decides_what_is_independent(self):
        graph = plan_graph()
        next(t for t in graph['tasks'] if t['stage'] == 'browser')['dependencies'] = ['T08']
        seen = Together()
        self.run_group(seen.inside, graph=graph, only=('preview', 'behavior', 'browser'))
        self.assertEqual((seen.most, seen.order), (1, ['preview', 'behavior', 'browser']))

    def test_the_verdict_is_that_of_the_sequential_run_whatever_failed(self):
        names = [n for n in NAMES if n != 'auth']
        for failing in itertools.chain.from_iterable(itertools.combinations(names, k) for k in range(len(names) + 1)):
            with self.subTest(failing):
                one, told_one = group(lambda n: None, only=names, failing=failing)
                main = one.execute(repository={}, spec=None)
                for width in (1, 3):
                    many, told = group(lambda n: time.sleep(0.004 if n == 'behavior' else 0), only=names, failing=failing,
                                       graph=plan_graph(), runs_at_once=width)
                    self.assertEqual(many.execute(repository={}, spec=None), main)
                    self.assertEqual((many.group_failures, told['review']), (one.group_failures, told_one['review']))

    def test_a_stop_starts_no_other_check_and_ends_the_build_as_before(self):
        ran, stopped, both = [], threading.Event(), threading.Barrier(2, timeout=10)
        real = threading.Event.set

        def work(name):
            ran.append(name)
            if name in ('behavior', 'browser'):
                both.wait()
            if name == 'behavior':
                raise BuildCancelled('stopped by its owner')
            if name == 'browser':                        # keeps its place until the stop has been written down
                self.assertTrue(stopped.wait(10))

        def told(event):
            real(event)
            if event is not stopped:
                real(stopped)
        made, _ = group(work, graph=plan_graph(), runs_at_once=2)
        with mock.patch('omni_prod.planning.parallel.threading', SimpleNamespace(
                Event=lambda: type('Told', (threading.Event,), {'set': told})())), self.assertRaises(BuildCancelled):
            made.execute(repository={}, spec=None)
        self.assertEqual(set(ran), {'preview', 'behavior', 'browser'})       # visual waited for a place, the review for the layer

    def test_a_check_that_crashes_is_that_checks_failure_and_the_others_answer(self):
        def work(name):
            if name == 'browser':
                raise RuntimeError('the probe broke')
        report, _, _ = self.run_group(work)
        self.assertEqual([f.acceptance_id for f in report.failures], ['BROWSER_EXCEPTION'])

    def test_every_check_that_ended_the_build_is_named_and_a_key_in_its_words_is_not(self):
        both = threading.Barrier(2, timeout=10)

        def work(name):
            if name in ('behavior', 'browser'):
                both.wait()
                raise BuildCancelled(f'{name} stopped, key sk-ant-api03-' + 'a' * 40)
        made, _ = group(work, graph=plan_graph())
        with self.assertRaisesRegex(BuildCancelled, 'behavior stopped'):
            made.execute(repository={}, spec=None)
        rows = _how_checks_ran(made.stage_runner)['post_build']['checks']
        said = {r['check']: r['ended_by'] for r in rows if 'ended_by' in r}
        self.assertEqual(set(said), {'BEHAVIOR', 'BROWSER'})
        self.assertIn('BuildCancelled: browser stopped', said['BROWSER'])
        self.assertNotIn('a' * 40, str(said))

    def test_a_check_that_changes_the_files_changes_only_its_own_copy(self):
        files, seen = {'app.py': 'v1'}, {}

        class Writes:
            def __init__(self, name):
                self.name = name

            def check(self, *, repository, spec, report):
                seen[self.name] = dict(repository)
                repository['app.py'] = self.name
                return report
        stages = [type(NAMES[n], (Writes,), {})(n) for n in ('preview', 'behavior', 'browser')]
        threshold = SimpleNamespace(execute=lambda **kw: ExecutionReport(True, (), 'ok', 7), parallel_runs=3)
        made = VerificationGroup(threshold, stages)
        made.stage_runner = PlanLayers(ExecutionGraph.from_dict(plan_graph()), threshold)
        self.assertTrue(made.execute(repository=files, spec=None).passed)
        self.assertEqual((files, seen), ({'app.py': 'v1'}, {n: {'app.py': 'v1'} for n in ('preview', 'behavior', 'browser')}))

    def test_the_queues_time_limit_does_not_wait_for_the_checks_that_run(self):
        class TimeLimit(Exception):
            pass

        def limit(*_):
            raise TimeLimit('Task exceeded maximum timeout value')
        go, paid = threading.Event(), []
        self.addCleanup(go.set)
        made, _ = group(lambda name: None, graph=plan_graph())
        runner = made.stage_runner

        def work(name):
            if name in ('behavior', 'browser'):
                go.wait(20)
                try:
                    runner.turn.take()
                    paid.append(name)
                except BaseException as exc:
                    paid.append(type(exc).__name__)
                    raise
        made, _ = group(work)
        made.stage_runner = runner
        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, limit))
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        began = time.monotonic()
        signal.setitimer(signal.ITIMER_REAL, 0.4)
        with self.assertRaises(TimeLimit):
            made.execute(repository={}, spec=None)
        self.assertLess(time.monotonic() - began, 5)
        shown = _how_checks_ran(runner)['post_build']
        self.assertEqual(set(shown['left_running']), {'BEHAVIOR', 'BROWSER'})
        go.set()                                         # the checks that were left go on, and cannot pay
        until = time.monotonic() + 10
        while len(paid) < 2 and time.monotonic() < until:
            time.sleep(0.01)
        self.assertEqual(paid, ['LayerAbandoned'] * 2)

    def test_a_check_sees_the_context_of_the_build(self):
        build, seen = contextvars.ContextVar('build', default=None), {}
        token = build.set('bld_1')
        self.addCleanup(build.reset, token)
        self.run_group(lambda name: seen.update({name: build.get()}))
        self.assertEqual(set(seen.values()), {'bld_1'})

    def test_how_the_checks_ran_is_told_once_and_a_quick_check_counts_itself(self):
        made, _ = group(lambda name: None, graph=plan_graph())
        made.execute(repository={}, spec=None)
        self.assertGreaterEqual(_how_checks_ran(made.stage_runner)['post_build']['most_at_once'], 1)
        self.assertEqual(_how_checks_ran(made.stage_runner), {})        # a run whose threshold failed has no checks to show
        self.assertEqual(at_once([{'started_ms': 4, 'ended_ms': 4}]), 1)

    def test_nobody_pays_after_the_build_has_left_not_even_the_one_who_waits_or_already_paid(self):
        turn, left, holds, said = PaidTurn(), threading.Event(), threading.Event(), {}

        def holder():
            turn.take()
            holds.set()
            left.wait(10)
            time.sleep(0.2)                              # the other one is waiting for the turn
            turn.take()                                  # a second call of the check that holds it

        def waiter():
            holds.wait(10)
            turn.take()

        def check(name, fn):
            try:
                turn.run(fn, left)
                said[name] = 'paid'
            except Exception:                            # what the design critic does with whatever its call raises
                said[name] = 'swallowed'
            except BaseException as exc:
                said[name] = type(exc).__name__
        threads = [threading.Thread(target=check, args=a, daemon=True) for a in (('holder', holder), ('waiter', waiter))]
        for t in threads:
            t.start()
        holds.wait(10)
        time.sleep(0.1)
        left.set()
        for t in threads:
            t.join(10)
        self.assertEqual(said, {'holder': 'LayerAbandoned', 'waiter': 'LayerAbandoned'})
        self.assertTrue(turn._lock.acquire(timeout=1))   # and the turn was given back

    def test_what_was_written_down_does_not_change_afterwards_and_a_long_error_hides_its_key(self):
        def work(name):
            if name == 'behavior':
                raise BuildCancelled('x' * 270 + ' sk-ant-api03-' + 'a' * 60)
        made, _ = group(work, graph=plan_graph())
        with self.assertRaises(BuildCancelled):
            made.execute(repository={}, spec=None)
        live = made.stage_runner.last['checks']
        shown = _how_checks_ran(made.stage_runner)['post_build']['checks']
        live[0]['ended_ms'] = 'written later by a check that was left'
        self.assertNotIn('written later', str(shown))
        self.assertNotIn('sk-ant', str(shown))


class OneBudget(unittest.TestCase):
    """Two checks of one layer call the model. The budget holds one reservation and a half: enough for both, one after the other."""

    def setUp(self):
        from tests import crash_resume_harness as H
        self.model, self.seen = H.ScriptedModel(), Together()
        self.addCleanup(self.model.close)
        self.enterContext(mock.patch.object(H, 'answer', lambda role, user: self.seen.inside('call', 0.15) or {'findings': []}))
        one_call = Decimal('0.0021')                    # what the gateway asks for each call below (0.002066), rounded up
        self.enterContext(mock.patch.object(H, 'LLM_BUDGET', one_call * 3 / 2))
        self.gateway = H.scripted_gateway(self.model.url)

    def test_two_checks_cannot_spend_the_same_reservation(self):
        self.two_checks_call_the_model(None)

    def test_the_builds_own_stop_hook_is_still_asked_before_each_call(self):
        asked = []
        self.two_checks_call_the_model(asked.append)
        self.assertEqual(len(asked), 2)

    def test_a_stop_pressed_while_a_check_waits_for_its_turn_is_heard_before_it_pays(self):
        def hook(task):
            if self.seen.order and not self.seen.now:            # pressed by the time the first call has ended
                raise BuildCancelled('stopped by its owner')
        gateway, rec, made = self.bound(hook)
        with self.assertRaises(BuildCancelled):
            made.execute(repository={}, spec=None)
        self.assertEqual(self.model.count(), {'other': 1})

    def test_a_gateway_whose_turn_was_replaced_gets_one_check_at_a_time(self):
        gateway, rec, made = self.bound(None)
        gateway.before_call = lambda task: None
        made.execute(repository={}, spec=None)
        last = made.stage_runner.last
        self.assertEqual((self.seen.most, last['width'], self.model.count()), (1, 1, {'other': 2}))
        self.assertIn('does not take turns', last['because'])

    def test_a_second_build_on_the_same_gateway_takes_its_own_turn(self):
        self.bound(None)
        _, _, made = self.bound(self.gateway.before_call)
        made.execute(repository={}, spec=None)
        self.assertEqual((self.seen.most, made.stage_runner.last['width'], self.model.count()), (1, 3, {'other': 2}))

    def bound(self, hook):
        self.gateway.before_call = hook

        def work(name):
            if name in ('behavior', 'visual'):
                self.gateway.complete_json(system='s', user='u', max_tokens=1000)
        rec = PlanBoundRecorder(object(), 'bld_1', plan=plan_graph(), enforce=True, owner_limits=True)
        made, _ = group(work, only=('preview', 'behavior', 'browser', 'visual'))
        engine = SimpleNamespace(executor=made, max_repair_rounds=3)
        rec.guard(engine)
        rec.bind(engine, self.gateway, guard=False)
        return self.gateway, rec, made

    def two_checks_call_the_model(self, hook):
        from omni_prod import routed_gateway as G
        gateway, reserved, authorize = self.gateway, [], G.authorize_model_call

        def slow_authorize(**kw):                       # the gateway's own check-then-add, with room for another thread
            left = kw['policy'].external_budget_usd - kw['state'].external_spend_usd
            time.sleep(0.05)
            reserved.append((kw['estimated_cost_usd'], left))
            authorize(**kw)
        gateway.before_call = hook
        rec = PlanBoundRecorder(object(), 'bld_1', plan=plan_graph(), enforce=True, owner_limits=True)
        errors = []

        def work(name):
            if name in ('behavior', 'visual'):
                try:
                    gateway.complete_json(system='s', user='u', max_tokens=1000)
                except Exception as exc:
                    errors.append(exc)
        made, _ = group(work, only=('preview', 'behavior', 'browser', 'visual'))
        engine = SimpleNamespace(executor=made, max_repair_rounds=3)
        rec.guard(engine)
        rec.bind(engine, gateway, guard=False)
        with mock.patch.object(G, 'authorize_model_call', slow_authorize):
            made.execute(repository={}, spec=None)
        self.assertEqual((errors, self.model.count()), ([], {'other': 2}))
        self.assertEqual(self.seen.most, 1)              # the second call waits until the first one's check has ended
        (asked, first), (asked_too, second) = reserved
        self.assertGreater(asked + asked_too, first)     # together they would have passed the budget
        self.assertLessEqual(asked_too, second)
        self.assertLess(second, first)                   # and it is authorized against what the first one left
        self.assertEqual(made.stage_runner.last['width'], 3)


if __name__ == '__main__':
    unittest.main()
