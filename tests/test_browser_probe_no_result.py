"""A browser probe that dies before it reports (CI 2026-11-29: BROWSER_UNVERIFIED "the probe produced no result; log tail: "
with an empty tail, on #585, #589 and #586) must say how it died, be run again a bounded number of times, and never turn a
real product failure into a pass.

Root cause of the EMPTY tail: BrowserFlowExecutor.check computed `tail` from the probe's stdout + stderr and kept it only in
`last_probe`; the failure it returned carried the build log of the earlier stages, so the traceback that said why the probe
died never reached the log of the build, the CI assertion or the repair prompt. The probe itself printed nothing of its own
on a crash and sent the product server's output to /dev/null."""
import json
import unittest

from omni_prod.autonomous_core import ExecutionReport
from omni_prod import browser_probe as BP
from omni_prod.browser_probe import BROWSER_FAILURE_ID, BrowserFlowExecutor, describe_exit

GOOD = 'OMNI_BROWSER_PROBE ' + json.dumps({'findings': [], 'forms': [{'form': 'f'}], 'page_errors': [], 'server_errors': []})
BAD = 'OMNI_BROWSER_PROBE ' + json.dumps({'findings': [{'kind': 'page_error', 'message': 'boom'}], 'forms': [],
                                          'page_errors': ['boom'], 'server_errors': []})
CRASH = ('Traceback (most recent call last):\n  File "probe.py", line 9, in <module>\nplaywright._impl._errors.Error: '
         'BrowserType.launch: Target page, context or browser has been closed')


class _Scripted:
    """A sandbox runner that answers from a list, one answer per call (the seam is the executor's own `_run` contract)."""

    def __init__(self, answers):
        self.answers, self.calls = list(answers), 0

    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'earlier stages passed')

    def _run(self, repository, argv, build_id, profile='default'):
        self.calls += 1
        return dict(self.answers[min(self.calls, len(self.answers)) - 1])


def _died(rc=1, stderr=CRASH):
    return {'returncode': rc, 'stdout': '', 'stderr': stderr}


def _ok(stdout):
    return {'returncode': 0, 'stdout': stdout, 'stderr': ''}


class ADyingProbeSaysWhy(unittest.TestCase):
    def _run(self, answers):
        inner, sleeps = _Scripted(answers), []
        ex = BrowserFlowExecutor(inner, sleep=sleeps.append)
        return inner, ex, ex.execute(repository={}, spec=None), sleeps

    def test_the_log_carries_the_exit_and_the_stderr_of_every_attempt(self):
        inner, ex, report, sleeps = self._run([_died()])
        self.assertFalse(report.passed)
        self.assertEqual([f.acceptance_id for f in report.failures], ['BROWSER_UNVERIFIED'])
        self.assertIn('exit 1', report.failures[0].message)
        self.assertIn(str(BP.PROBE_ATTEMPTS) + ' attempts', report.failures[0].message)
        for n in range(1, BP.PROBE_ATTEMPTS + 1):
            self.assertIn(f'browser probe attempt {n}/{BP.PROBE_ATTEMPTS} produced no result', report.build_log)
        self.assertIn('Target page, context or browser has been closed', report.build_log)
        self.assertTrue(report.build_log.startswith('earlier stages passed'))
        self.assertIn('Target page, context or browser has been closed', ex.last_probe['tail'])
        self.assertEqual(ex.last_probe['status'], 'unavailable')

    def test_an_empty_stderr_is_said_not_left_blank(self):
        _, _, report, _ = self._run([_died(rc=137, stderr='')])
        self.assertIn('stderr: (empty)', report.build_log)
        self.assertIn('SIGKILL', report.failures[0].message)

    def test_the_signal_is_named(self):
        self.assertEqual(describe_exit(-9), 'killed by SIGKILL')
        self.assertEqual(describe_exit(137), 'exit 137 (SIGKILL, 128+9)')
        self.assertEqual(describe_exit(124), 'exit 124 (timed out)')
        self.assertEqual(describe_exit(1), 'exit 1')
        self.assertEqual(describe_exit(None), 'exit None')

    def test_the_message_stays_stable_across_runs_of_the_same_failure(self):
        """failure_signature() is the set of (id, message): a tail that differs per run would defeat it."""
        _, _, a, _ = self._run([_died(stderr='pid 111 gone')])
        _, _, b, _ = self._run([_died(stderr='pid 222 gone')])
        self.assertEqual(a.failures[0].message, b.failures[0].message)


class ATransientDeathIsRetriedAndRecorded(unittest.TestCase):
    def test_a_probe_that_dies_twice_and_then_reports_passes_and_the_retries_are_logged(self):
        inner, sleeps = _Scripted([_died(), _died(rc=-9, stderr=''), _ok(GOOD)]), []
        ex = BrowserFlowExecutor(inner, sleep=sleeps.append)
        report = ex.execute(repository={}, spec=None)
        self.assertTrue(report.passed)
        self.assertEqual(inner.calls, 3)
        self.assertEqual(sleeps, [BP.RETRY_PAUSE_SECONDS, 2 * BP.RETRY_PAUSE_SECONDS])
        self.assertEqual(ex.last_probe['status'], 'passed')
        self.assertIn('attempt 1/3 produced no result (exit 1)', report.build_log)
        self.assertIn('attempt 2/3 produced no result (killed by SIGKILL)', report.build_log)
        self.assertIn('retrying in', report.build_log)

    def test_the_number_of_attempts_is_bounded(self):
        inner = _Scripted([_died()])
        BrowserFlowExecutor(inner, sleep=lambda s: None).execute(repository={}, spec=None)
        self.assertEqual(inner.calls, BP.PROBE_ATTEMPTS)
        self.assertLessEqual(BP.PROBE_ATTEMPTS, 3)

    def test_a_real_product_failure_is_reported_on_the_first_run_and_never_retried(self):
        inner = _Scripted([_ok(BAD), _ok(GOOD)])           # a second run would pass: it must not happen
        ex = BrowserFlowExecutor(inner, sleep=lambda s: None)
        report = ex.execute(repository={}, spec=None)
        self.assertFalse(report.passed)
        self.assertEqual(report.failures[0].acceptance_id, BROWSER_FAILURE_ID)
        self.assertEqual(inner.calls, 1)

    def test_a_failed_exit_with_a_payload_is_still_not_a_pass(self):
        inner = _Scripted([{'returncode': 2, 'stdout': GOOD, 'stderr': 'x'}])
        report = BrowserFlowExecutor(inner, sleep=lambda s: None).execute(repository={}, spec=None)
        self.assertFalse(report.passed)
        self.assertEqual(inner.calls, 1)


if __name__ == '__main__':
    unittest.main()
