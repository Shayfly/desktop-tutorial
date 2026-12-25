"""A check that found the sandbox runner busy did not judge the product: it runs again, without a model, and only while the build has the
time; one that never ran is recorded as that. The real chain (investor_app._verification_executor), the real sandbox client, the real
BuildControl and the real repair loop; only the runner's answers and the clock are the test's."""
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib import error

from omni_prod import build_control, investor_app
from omni_prod import remote_sandbox as R
from omni_prod import verification_group as G
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport, ResumePoint
from omni_prod.behavior_acceptance import find_in_chain
from omni_prod.preview_smoke import PreviewReadyExecutor
from omni_prod.repository_patch import FilePatch
from omni_prod.verification_verdict import unverified
from tests.test_verification_group import (BEHAVIOUR_PASS, BROWSER_DEAD_FORM, BROWSER_OK, MANIFEST, SPEC, VISUAL_OK,
                                           Architect, Repairer)

PRODUCT = {**MANIFEST, 'verify': [{'name': 'unit', 'argv': ['python', '-m', 'unittest'], 'acceptance_ids': ['A1']}]}
GOOD = {'t1': '', 'preview-smoke': '', 'behavior-acceptance': BEHAVIOUR_PASS, 'browser-probe': BROWSER_OK, 'visual-desktop': VISUAL_OK,
        'visual-mobile': VISUAL_OK}
CHECKS = {'preview-smoke': 'PREVIEW', 'behavior-acceptance': 'BEHAVIOR', 'browser-probe': 'BROWSER', 'visual-mobile': 'VISUAL'}
STOP, KILL = 1020, 1200


class Runner:
    """The runner behind HTTP: a run takes `takes` seconds; a busy one says so after 30 s, as omni_prod.sandbox_service does."""

    def __init__(self, busy=None, answers=None, takes=5):
        self.now, self.busy, self.answers, self.takes = 0.0, dict(busy or {}), {**GOOD, **(answers or {})}, takes
        self.asked, self.ends = [], []

    def open(self, req, timeout):
        name = json.loads(req.data)['build_id']
        self.asked.append(name)
        busy = self.busy.get(name, 0) > 0
        took = 30 if busy else self.takes
        self.now += min(took, timeout)
        self.ends.append(self.now)
        if took > timeout:
            raise TimeoutError('timed out')
        if busy:
            self.busy[name] -= 1
            raise error.HTTPError(req.full_url, 503, 'busy', {R.BUSY_HEADER: 'busy'}, None)
        answer = self.answers[name]
        out = answer.pop(0) if isinstance(answer, list) and len(answer) > 1 else answer[0] if isinstance(answer, list) else answer
        return io.BytesIO(json.dumps({'returncode': 0, 'stdout': out, 'stderr': 'Ran 3 tests in 0.1s\n\nOK' if name == 't1' else ''}).encode())

    def sleep(self, seconds):
        self.now += seconds


class Generator:
    def generate(self, spec):
        return (FilePatch('app.py', 'print("v0")\n'), FilePatch('.omni/project.json', json.dumps(PRODUCT)))


class Jobs:
    def __init__(self):
        self.said, self.stop = [], False

    def add_event(self, build_id, kind, message):
        self.said.append(message)

    def checkpoint(self, build_id):
        return self.stop


FOREVER = 10 ** 6
ONE_CALL = 6                                             # busy answers before one call of 240 s gives up (30 s and a pause of 1 s each)


class ACheckThatDidNotRun(unittest.TestCase):
    ENV = {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox.invalid', 'OMNI_SANDBOX_SHARED_SECRET': 'x' * 40, 'OMNI_CONSISTENCY_GATE': '0',
           'OMNI_MIN_QUALITY_SCORE': '0', 'OMNI_CHECK_NOT_RUN_ENDS': 'on'}

    def build(self, runner, *, used=0, rounds=2, control=None, resume=None):
        clock = SimpleNamespace(monotonic=lambda: runner.now, sleep=runner.sleep)
        self.jobs = Jobs()
        with mock.patch.dict(os.environ, self.ENV), mock.patch.object(R, 'time', clock), mock.patch.object(G, 'time', clock), \
                mock.patch.object(R.request, 'urlopen', runner.open):
            self.repairer = Repairer()
            engine = AutonomousProductEngine(architect=Architect(), generator=Generator(), repairer=self.repairer,
                                             executor=investor_app._verification_executor(None), max_repair_rounds=rounds)
            made = control or (lambda jobs: build_control.BuildControl(jobs, 'b1', repair_until_seconds=780, stop_at_seconds=STOP,
                                                                      clock=lambda: runner.now))
            self.control = made(self.jobs)
            build_control.install(engine, SimpleNamespace(), self.control)
            runner.now += used
            self.engine = engine
            return engine.build('league table', resume=resume)

    def test_a_check_that_was_busy_for_a_whole_call_runs_again_and_the_build_passes_unrepaired(self):
        for name in ('t1', *CHECKS):
            with self.subTest(name):
                runner = Runner(busy={name: ONE_CALL})
                result = self.build(runner)
                self.assertEqual((result.status, result.stop_reason, self.repairer.received), ('ready', 'passed', []))
                self.assertEqual(runner.asked.count(name), ONE_CALL + 1)
                others = {n: runner.asked.count(n) for n in GOOD if n != name and not (name, n) == ('visual-mobile', 'visual-desktop')}
                self.assertEqual(set(others.values()), {1})                                  # only that check ran again

    def test_a_check_that_never_ran_is_said_to_be_that_and_nothing_is_repaired(self):
        for name, layer in CHECKS.items():
            with self.subTest(name):
                result = self.build(Runner(busy={name: FOREVER}))
                self.assertEqual((result.status, result.stop_reason, self.repairer.received), ('failed', 'check_not_run', []))
                self.assertEqual([(f.acceptance_id, G.NEVER_RAN in f.message) for f in result.full_failures], [(f'{layer}_UNVERIFIED', True)])
                self.assertTrue(any('מערכת הבדיקות הייתה עסוקה' in line for line in self.jobs.said))
                self.assertFalse(any('מתקן' in line for line in self.jobs.said))

    def test_unless_the_owner_switched_it_on_such_a_build_goes_to_repair_as_it_always_did(self):
        for value in ('', 'off'):
            runner = Runner(busy={'preview-smoke': 3 * ONE_CALL})
            with self.subTest(value), mock.patch.dict(self.ENV, {'OMNI_CHECK_NOT_RUN_ENDS': value}):
                result = self.build(runner)
                self.assertEqual((result.status, self.repairer.received), ('ready', [['PREVIEW']]))
                self.assertTrue(any('מתקן' in line for line in self.jobs.said))
        with mock.patch.dict(self.ENV, {'OMNI_CHECK_NOT_RUN_ENDS': 'yes'}), self.assertRaisesRegex(ValueError, 'OMNI_CHECK_NOT_RUN_ENDS'), \
                mock.patch.object(Generator, 'generate', side_effect=AssertionError('paid for before the flag was read')):
            self.build(Runner())

    def test_a_build_that_continues_it_runs_the_checks_first_and_asks_no_model(self):
        saved = {}
        with mock.patch.object(AutonomousProductEngine, '_checkpoint', lambda this, stage, data: saved.__setitem__(stage, data)):
            self.build(Runner(busy={'preview-smoke': FOREVER}))
        done = saved['finished']
        point = ResumePoint(stage='finished', spec=SPEC, repository=done['repository'], loop=json.loads(json.dumps(done['loop'])), fresh_rounds=True)
        with mock.patch.object(Architect, 'create_spec', side_effect=AssertionError('asked')), \
                mock.patch.object(Generator, 'generate', side_effect=AssertionError('asked')):
            result = self.build(Runner(), resume=point)
        self.assertEqual((result.status, self.repairer.received), ('ready', []))

    def test_it_runs_twice_more_and_not_a_third_time(self):
        runner = Runner(busy={'preview-smoke': FOREVER})
        self.build(runner)
        self.assertEqual(runner.asked.count('preview-smoke'), 3 * ONE_CALL)

    def test_the_build_check_itself_never_ran_ends_the_build_as_before(self):
        with self.assertRaises(R.SandboxBusy):
            self.build(Runner(busy={'t1': FOREVER}))
        self.assertEqual(self.repairer.received, [])

    def test_a_real_failure_goes_to_repair_first_and_whatever_was_busy_beside_it(self):
        for name in ('preview-smoke', 'behavior-acceptance'):
            with self.subTest(name):
                result = self.build(Runner(busy={name: FOREVER}, answers={'browser-probe': BROWSER_DEAD_FORM}), rounds=1)
                self.assertEqual(self.repairer.received[0], ['BROWSER', 'ALSO_FAILING'])
                self.assertIn(f'{CHECKS[name]}: ', self.repairer.messages[0]['ALSO_FAILING'])
                self.assertEqual((result.status, result.stop_reason == 'check_not_run'), ('failed', False))

    def test_after_the_real_failure_is_repaired_the_repaired_version_is_the_one_that_is_kept(self):
        runner = Runner(answers={'browser-probe': [BROWSER_DEAD_FORM, BROWSER_OK]})
        repair = Repairer.repair

        def then_busy(this, **kw):
            runner.busy['preview-smoke'] = FOREVER
            return repair(this, **kw)
        with mock.patch.object(Repairer, 'repair', then_busy):
            result = self.build(runner)
        self.assertEqual((result.stop_reason, len(self.repairer.received), result.repository['app.py']), ('check_not_run', 1, 'print("v1")\n'))
        self.assertEqual([f.acceptance_id for f in result.full_failures], ['PREVIEW_UNVERIFIED'])

    def test_words_of_the_product_are_never_read_as_a_busy_runner(self):
        said = json.loads(BROWSER_DEAD_FORM.split(' ', 1)[1])
        said['findings'][0]['message'] = R.BUSY_WORDS
        runner = Runner(answers={'browser-probe': 'OMNI_BROWSER_PROBE ' + json.dumps(said)})
        self.build(runner, rounds=1)
        self.assertIn(R.BUSY_WORDS, self.repairer.messages[0]['BROWSER'])
        self.assertEqual(runner.asked.count('browser-probe'), 2)                             # once a round
        quoted = ExecutionReport(False, (AcceptanceFailure('BEHAVIOR_UNVERIFIED', f'the page says: {G.NEVER_RAN}'),))
        self.assertFalse(G.never_ran(quoted))
        self.assertTrue(G.never_ran(unverified('BEHAVIOR', G.NEVER_RAN)))
        self.assertFalse(G.never_ran(unverified('BEHAVIOR', 'the probe produced no result')))

    def test_running_again_never_keeps_a_build_longer_than_it_would_have_taken_or_than_its_own_end(self):
        seen = set()
        for busy in ({n: FOREVER for n in CHECKS}, {'preview-smoke': FOREVER}, {'preview-smoke': ONE_CALL}, {'browser-probe': FOREVER},
                     {'preview-smoke': 2 * ONE_CALL, 'behavior-acceptance': FOREVER},
                     {'visual-desktop': FOREVER, 'visual-mobile': FOREVER}):                  # two calls in one check
            for takes in (5, 170):
                for used in range(0, 780, 60):
                    ends = []
                    for again in (2, 0):
                        runner = Runner(busy=dict(busy), takes=takes)
                        with mock.patch.object(G, 'RUNS_AGAIN', again):
                            try:
                                self.build(runner, used=used, rounds=0)
                            except R.SandboxBusy:
                                pass
                        ends.append(max(runner.ends))
                    with self.subTest(busy=busy, takes=takes, used=used):
                        self.assertLessEqual(ends[0], max(ends[1], STOP - G.ROOM_AFTER_SECONDS))
                        seen.add(ends[0] > ends[1])
        self.assertEqual(seen, {True, False})                                                # it did run again, and it did not always

    def test_without_the_time_for_a_whole_call_it_does_not_run_again(self):
        runner = Runner(busy={'preview-smoke': FOREVER})
        self.assertEqual(self.build(runner, used=600).stop_reason, 'check_not_run')
        self.assertEqual(runner.asked.count('preview-smoke'), ONE_CALL)

    def test_a_stop_is_heard_before_a_check_runs_again(self):
        runner = Runner(busy={'preview-smoke': FOREVER})
        real = runner.open

        def stopped(req, timeout):
            self.jobs.stop = self.jobs.stop or json.loads(req.data)['build_id'] == 'visual-mobile'      # the last one of the first pass
            return real(req, timeout)
        runner.open = stopped
        with self.assertRaises(build_control.BuildCancelled):
            self.build(runner)
        self.assertEqual(runner.asked.count('preview-smoke'), ONE_CALL)

    def owners(self, runner):
        return lambda jobs: build_control.BuildControl(jobs, 'b1', repair_until_seconds=4500, stop_at_seconds=5400, progress_window_seconds=900,
                                                       clock=lambda: runner.now)

    def test_running_again_in_the_owners_long_round_ends_nothing_and_cuts_no_other_check(self):
        for busy in ({'visual-mobile': FOREVER}, {'preview-smoke': ONE_CALL}, {'preview-smoke': 2 * ONE_CALL}):
            for dead_form in (True, False):
                runner = Runner(busy=dict(busy), takes=180, answers={'browser-probe': [BROWSER_DEAD_FORM, BROWSER_OK] if dead_form else BROWSER_OK})
                with self.subTest(busy=busy, dead_form=dead_form):
                    result = self.build(runner, control=self.owners(runner))
                    self.assertEqual([r[0] for r in self.repairer.received], ['BROWSER'] if dead_form else [])
                    self.assertEqual(result.stop_reason, 'check_not_run' if FOREVER in busy.values() else 'passed')

    def test_a_place_that_came_too_late_for_the_run_is_a_busy_runner_not_a_broken_connection(self):
        runner = Runner(busy={'browser-probe': ONE_CALL - 1}, takes=90)
        self.assertEqual((self.build(runner).status, self.repairer.received), ('ready', []))

    def test_a_check_with_its_own_client_is_run_again_too(self):
        real = PreviewReadyExecutor.check

        def with_its_own(this, *, repository, spec, report):               # as a game's probe: another client of the same runner
            other = R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig('http://sandbox.invalid', 'x' * 40))
            with mock.patch.object(this, '_inner', other):
                return real(this, repository=repository, spec=spec, report=report)
        runner = Runner(busy={'preview-smoke': ONE_CALL})
        with mock.patch.object(PreviewReadyExecutor, 'check', with_its_own):
            self.assertEqual((self.build(runner).status, self.repairer.received), ('ready', []))

    def test_a_failure_that_a_gate_outside_the_group_adds_is_repaired(self):
        class Gate:
            def __init__(self, inner):
                self._inner = inner

            def execute(self, **kw):
                r = self._inner.execute(**kw)
                return ExecutionReport(False, (*r.failures, AcceptanceFailure('asset-marker', 'a marker was left in the page')), r.build_log)
        real = investor_app._verification_executor
        with mock.patch.object(investor_app, '_verification_executor', lambda gateway: Gate(real(gateway))):
            result = self.build(Runner(busy={'preview-smoke': FOREVER}), rounds=1)
        self.assertEqual(self.repairer.received, [['PREVIEW_UNVERIFIED', 'asset-marker']])
        self.assertNotEqual(result.stop_reason, 'check_not_run')

    def test_a_viewport_that_failed_by_itself_beside_a_busy_one_keeps_its_own_reason(self):
        runner = Runner(busy={'visual-mobile': FOREVER}, answers={'visual-desktop': 'nothing'})
        self.build(runner, rounds=1)
        self.assertEqual(self.repairer.received, [['VISUAL_UNVERIFIED']])
        self.assertIn('desktop: no visual report', self.repairer.messages[0]['VISUAL_UNVERIFIED'])

    def test_the_end_of_the_build_keeps_its_ninety_seconds(self):
        for used in range(0, 700, 20):
            runner = Runner(busy={n: FOREVER for n in CHECKS})
            again = Runner(busy={n: FOREVER for n in CHECKS})
            self.build(runner, used=used, rounds=0)
            with mock.patch.object(G, 'RUNS_AGAIN', 0):
                self.build(again, used=used, rounds=0)
            self.assertLessEqual(max(runner.ends), max(STOP - 90, max(again.ends)))

    def test_the_limit_of_a_check_that_runs_again_is_gone_after_it(self):
        self.build(Runner(busy={'preview-smoke': ONE_CALL}))
        self.assertEqual(R.this_check().until, float('inf'))

    def test_a_real_failure_keeps_the_time_for_its_repair(self):
        runner = Runner(busy={'preview-smoke': ONE_CALL}, takes=30, answers={'browser-probe': [BROWSER_DEAD_FORM, BROWSER_OK]})
        result = self.build(runner, used=300)
        self.assertEqual((result.status, len(self.repairer.received)), ('ready', 1))
        self.assertEqual(runner.asked.count('preview-smoke'), ONE_CALL + 1)                      # not again beside the real failure; once after the repair

    def test_switched_off_a_repair_whose_check_was_busy_is_kept_as_it_always_was(self):
        failed = BEHAVIOUR_PASS.replace('"passed": true', '"passed": false')
        self.assertNotEqual(failed, BEHAVIOUR_PASS)
        runner, repair = Runner(answers={'behavior-acceptance': failed}), Repairer.repair

        def then_busy(this, **kw):
            runner.busy['behavior-acceptance'] = FOREVER
            return repair(this, **kw)
        with mock.patch.dict(self.ENV, {'OMNI_CHECK_NOT_RUN_ENDS': 'off'}), mock.patch.object(Repairer, 'repair', then_busy):
            result = self.build(runner, rounds=1)
        self.assertEqual((result.status, result.repository['app.py']), ('failed', 'print("v1")\n'))
        self.assertEqual([f.acceptance_id for f in result.full_failures], ['BEHAVIOR'])

    def test_a_command_that_started_and_was_cut_is_never_said_to_be_one_that_never_ran(self):
        runner = Runner()
        real = runner.open

        def late_and_hangs(req, timeout):
            if json.loads(req.data)['build_id'] == 'browser-probe':
                runner.busy['browser-probe'], runner.takes = (3, 5) if timeout == 240 else (runner.busy['browser-probe'], 1000)
            else:
                runner.takes = 5
            return real(req, timeout)
        runner.open = late_and_hangs
        result = self.build(runner, rounds=1)
        self.assertEqual((self.repairer.received[0], result.stop_reason == 'check_not_run'), (['BROWSER_UNVERIFIED'], False))

    def test_a_probe_whose_first_try_ran_and_said_nothing_is_never_said_to_be_one_that_never_ran(self):
        runner = Runner(answers={'browser-probe': 'nothing'})
        real = runner.open

        def then_busy(req, timeout):
            name = json.loads(req.data)['build_id']
            if name == 'browser-probe':
                runner.busy[name] = 0 if runner.asked[-1] != name else FOREVER
            return real(req, timeout)
        runner.open = then_busy
        result = self.build(runner, rounds=1)
        self.assertEqual((len(self.repairer.received), result.stop_reason == 'check_not_run'), (1, False))

    def test_the_review_is_told_that_the_others_passed_when_the_busy_one_did_in_the_end(self):
        told = []

        class Review:
            group_context = True

            def check(self, *, repository, spec, report, others_failed):
                told.append(others_failed)
                return report
        real = investor_app._verification_executor

        def with_review(gateway):
            made = real(gateway)
            group = find_in_chain(made, G.VerificationGroup)
            group._stages += (Review(),)
            return made
        with mock.patch.object(investor_app, '_verification_executor', with_review):
            self.build(Runner(busy={'preview-smoke': ONE_CALL}))
            self.last = Runner(busy={'preview-smoke': FOREVER})
            self.build(self.last)
        self.assertEqual(told, [False, True])
        self.assertEqual(self.last.asked.count('preview-smoke'), 3 * ONE_CALL)                    # twice more a round, review or not

    def test_a_build_check_that_ran_again_ends_before_the_builds_end_or_as_a_round_of_the_last_second_would(self):
        for takes in (5, 170):
            last = Runner(takes=takes)
            self.build(last, used=779, rounds=0)
            for used in range(0, 780, 60):
                runner = Runner(busy={'t1': ONE_CALL}, takes=takes)
                try:
                    self.build(runner, used=used, rounds=0)
                except R.SandboxBusy:
                    pass
                with self.subTest(takes=takes, used=used):
                    self.assertLessEqual(max(runner.ends), max(STOP - G.ROOM_AFTER_SECONDS, *last.ends))

    def test_without_a_build_that_knows_its_time_nothing_runs_again(self):
        runner = Runner(busy={'preview-smoke': FOREVER})
        with mock.patch.object(build_control.BuildControl, 'seconds_to_run_again', None):
            self.assertEqual(self.build(runner).stop_reason, 'check_not_run')
        self.assertEqual(runner.asked.count('preview-smoke'), ONE_CALL)


if __name__ == '__main__':
    unittest.main()
