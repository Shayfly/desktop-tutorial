"""bld_c64120ec: every failing test of the model's own test file is reported, mapped to its criterion, and the
customer log says it in plain Hebrew. Real remote executor (real policy, real pytest run), real ControlledExecutor."""
import json
import unittest

from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
from omni_prod.build_control import BuildControl, ControlledExecutor
from omni_prod.product_spec import AcceptanceCriterion, ProductSpec, Requirement
from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
from omni_prod.repository_patch import parse_patch
from omni_prod.round_preflight import stdlib_shadows
from tests.test_sandbox_callers_real_policy import StubRunner

# ---- the real failing test file of the build, through the real remote executor ------------------------------------
SITE_TEST = '''import html
import re
import app


def visible_text(body): return " ".join(html.unescape(re.sub(r"<[^>]+>", "", body)).split())


T = visible_text(app.PAGE)


def test_a1_title():
    assert "מאפיית שיפון" in T


def test_a2_phone():
    assert "04-8123456" in T


def test_a3_no_forbidden_words():
    for s in ("פרס", "מבצע"):
        assert s not in T


def test_a4_hours():
    assert "07:00–19:00" in T


def test_a7_price_run():
    assert "מחמצת כפרית 24 ₪" in T


def test_a9_font_weight():
    assert not re.search(r"font-weight:\\s*(?!var\\(--weight-(regular|bold)\\))", app.CSS)
'''
SITE_APP = '''PAGE = "<h1>מאפיית שיפון</h1><p>04-8123456</p><p>אספרסו</p><p>07:00–19:00</p><div>מחמצת כפרית</div><b>24 ₪</b>"
CSS = "h1{font-weight: var(--weight-bold)}"
'''
IDS = ['A1', 'A2', 'A3', 'A4', 'A7', 'A9']
BIG_SPEC = ProductSpec(title='Bakery', summary='a bakery site', stack=('python',),
                       requirements=(Requirement('R1', 'the page'),),
                       acceptance=tuple(AcceptanceCriterion(i, 'R1', f'criterion {i}') for i in IDS))


def _repo(test=SITE_TEST, ids=IDS):
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': 18080,
                'build': [], 'verify': [{'name': 'unit tests', 'argv': ['python', '-m', 'pytest', '-q'],
                                         'acceptance_ids': ids}]}
    return {'app.py': SITE_APP, 'tests/test_site.py': test, '.omni/project.json': json.dumps(manifest)}


def _remote():
    return RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://sandbox.invalid', 's' * 40), urlopen=StubRunner())


class EveryFailingTestIsReported(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = _remote().execute(repository=_repo(), spec=BIG_SPEC)

    def test_only_the_failing_criteria_are_failed(self):
        self.assertFalse(self.report.passed)
        self.assertEqual(sorted(f.acceptance_id for f in self.report.failures), ['A3', 'A7', 'A9'])

    def test_each_failure_names_its_test_and_its_assertion_text(self):
        by = {f.acceptance_id: f for f in self.report.failures}
        self.assertTrue(by['A3'].message.startswith('remote verification failed: unit tests at tests/test_site.py:'))
        self.assertIn('test_a3_no_forbidden_words', by['A3'].message)
        self.assertIn("assert 'פרס' not in", by['A3'].message)
        self.assertIn('test_a7_price_run', by['A7'].message)
        self.assertIn('מחמצת כפרית 24 ₪', by['A7'].message)
        self.assertIn('test_a9_font_weight', by['A9'].message)

    def test_the_evidence_is_per_failing_test_not_head_and_tail(self):
        by = {f.acceptance_id: f for f in self.report.failures}
        self.assertIn('### test_a3_no_forbidden_words', by['A3'].evidence)
        self.assertNotIn('test_a7_price_run', by['A3'].evidence)
        self.assertIn('### test_a9_font_weight', by['A9'].evidence)
        self.assertIn('font-weight', by['A9'].evidence)

    def test_an_unmapped_failing_test_fails_every_criterion_and_says_so(self):
        test = SITE_TEST.replace('def test_a9_font_weight', 'def test_font_weight')
        report = _remote().execute(repository=_repo(test), spec=BIG_SPEC)
        self.assertEqual(sorted(f.acceptance_id for f in report.failures), sorted(IDS))
        self.assertIn('name no acceptance criterion', report.failures[0].evidence)
        self.assertIn('test_font_weight', report.failures[0].evidence)

    def test_a_criterion_the_check_does_not_claim_is_unmapped_not_dropped(self):
        report = _remote().execute(repository=_repo(ids=['A1', 'A2', 'A3', 'A4', 'A9']), spec=BIG_SPEC)
        ids = {f.acceptance_id for f in report.failures}
        self.assertTrue({'A1', 'A2', 'A3', 'A4', 'A9'} <= ids)         # fail-all for the check, loudly
        self.assertIn('name no acceptance criterion', next(f for f in report.failures if f.acceptance_id == 'A1').evidence)


ERRORING = SITE_TEST.replace('def test_a2_phone():', 'import pytest\n\n\n@pytest.fixture\ndef phone():\n    raise RuntimeError("no phone")\n\n\ndef test_a2_phone(phone):')


class ErroringTestsAreReported(unittest.TestCase):
    """Review of #617: pytest counts a fixture error as "N error", not "N failed", and names it `ERROR at setup of`."""

    def test_an_erroring_test_is_reported_by_itself_and_mixed_with_failures(self):
        report = _remote().execute(repository=_repo(ERRORING), spec=BIG_SPEC)
        self.assertEqual(sorted(f.acceptance_id for f in report.failures), ['A2', 'A3', 'A7', 'A9'])
        by = {f.acceptance_id: f for f in report.failures}
        self.assertIn('### test_a2_phone (error at setup)', by['A2'].evidence)
        self.assertIn('no phone', by['A2'].message)
        self.assertIn('raise RuntimeError', by['A2'].evidence)       # the section's own traceback, not only the summary line
        self.assertNotIn('name no acceptance criterion', by['A3'].evidence)

    def test_only_errors_and_no_failures_is_not_read_as_nothing_failed(self):
        only = ('=== ERRORS ===\n___ ERROR at setup of test_a2_phone ___\nE   RuntimeError: no phone\n'
                'tests/test_site.py:9: RuntimeError\n=== short test summary info ===\n'
                'ERROR tests/test_site.py::test_a2_phone - RuntimeError: no phone\n=== 1 error in 0.1s ===\n')
        got = self._per('unit tests', only)
        self.assertEqual([f.acceptance_id for f in got], ['A2'])
        self.assertIn('error at setup', got[0].evidence)

    def test_a_collection_error_marks_every_criterion_failed(self):
        out = ('=== ERRORS ===\n___ ERROR collecting tests/test_site.py ___\nE   SyntaxError: bad\n'
               '=== short test summary info ===\nERROR tests/test_site.py - SyntaxError: bad\n=== 1 error in 0.1s ===\n')
        self.assertEqual([f.acceptance_id for f in self._per('unit tests', out)], ['A1', 'A2', 'A3'])

    def test_a_crash_marks_every_criterion_failed(self):
        out = 'INTERNALERROR> Traceback (most recent call last):\nINTERNALERROR> KeyError: x\n'
        self.assertEqual([f.acceptance_id for f in self._per('unit tests', out)], ['A1', 'A2', 'A3'])

    def test_a_failure_next_to_a_collection_error_is_not_trusted_alone(self):
        out = ('=== FAILURES ===\n___ test_a3_x ___\nE   AssertionError: one\ntests/test_site.py:5: AssertionError\n'
               '=== ERRORS ===\n___ ERROR collecting tests/test_b.py ___\nE   SyntaxError: bad\n'
               '=== short test summary info ===\nFAILED tests/test_site.py::test_a3_x - AssertionError: one\n'
               'ERROR tests/test_b.py - SyntaxError: bad\n=== 1 failed, 1 error in 0.1s ===\n')
        got = self._per('unit tests', out)
        self.assertEqual([f.acceptance_id for f in got], ['A1', 'A2', 'A3'])
        self.assertIn('1 tests failed and 1 errored but 1 could be read', got[0].evidence)

    @staticmethod
    def _per(name, out):
        from omni_prod.sandbox_executor import per_test_failures
        return per_test_failures(name, ('python', '-m', 'pytest'), 1, out, acceptance_ids=('A1', 'A2', 'A3'),
                                 known={'tests/test_site.py'}, prefix='verification failed')


class PartlyReadReportKeepsTheWideBehaviour(unittest.TestCase):
    def test_a_count_that_does_not_match_fails_every_criterion_loudly(self):
        from omni_prod.sandbox_executor import per_test_failures
        out = ('=== FAILURES ===\n___ test_a3_x ___\nE   AssertionError: one\ntests/test_site.py:5: AssertionError\n'
               '=== short test summary info ===\nFAILED tests/test_site.py::test_a3_x - AssertionError: one\n'
               '=== 2 failed, 4 passed in 0.1s ===\n')
        got = per_test_failures('unit tests', ('python', '-m', 'pytest'), 1, out, acceptance_ids=('A1', 'A2', 'A3'),
                                known={'tests/test_site.py'}, prefix='verification failed')
        self.assertEqual([f.acceptance_id for f in got], ['A1', 'A2', 'A3'])
        self.assertIn('2 tests failed but 1 could be read', got[0].evidence)


class CustomerLogIsPlainHebrew(unittest.TestCase):
    def test_the_progress_log_does_not_show_the_raw_english_failure(self):
        report = _remote().execute(repository=_repo(), spec=BIG_SPEC)
        events = []

        class Jobs:
            def add_event(self, build_id, kind, message): events.append(message)

        inner = type('E', (), {'execute': lambda self, **kw: report})()
        ControlledExecutor(inner, BuildControl(Jobs(), 'bld_1')).execute(repository={}, spec=None)
        line = events[0]
        self.assertIn('בדיקה אוטומטית של האתר נכשלה', line)
        self.assertNotIn('remote verification failed', line)
        self.assertNotIn('tests/test_site.py', line)
