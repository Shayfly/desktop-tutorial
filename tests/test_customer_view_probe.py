"""Gate VIEW (omni_prod/browser_probe): what a visitor sees and can do, on a desktop and on a phone. New task to upgrade
the results the customer sees (CLAUDE.md section 2 rule 8, 2026-12-12). The gate is CALIBRATING: it warns by default,
records every finding, and blocks only with OMNI_GATE_VIEW=block, after three builds' evidence (STATUS.md).

The executor with a fake sandbox: the modes, the repair text, a pass that did not run. The real PROBE in real Chromium,
against fixture products with one defect at a time, is tests/test_customer_view_probe_real.py (browser-python.yml, job
`customer-view`)."""
import json
import os
import unittest
from unittest import mock

from omni_prod import browser_probe as B
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.skill_units import gate as G


class _Inner:
    def __init__(self, stdout):
        self.stdout = stdout

    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'log')

    def _run(self, repository, argv, build_id, profile='default'):
        return {'returncode': 0, 'stdout': self.stdout, 'stderr': ''}


def _out(findings, view='default'):
    probe = {'findings': findings, 'forms': [], 'page_errors': [], 'server_errors': []}
    if view == 'default':
        view = {'status': 'OK', 'images': {'total': 2, 'broken': 0}, 'links': {'checked': 3, 'broken': 0},
                'buttons': {'checked': 1, 'dead': 0}, 'console': 0, 'failed_requests': 0, 'not_run': [], 'limits_hit': []}
    if view is not None:
        probe['view'] = view
    return 'noise\nOMNI_BROWSER_PROBE ' + json.dumps(probe)


DEAD = {'kind': 'dead_button', 'viewport': 'mobile', 'message': '[mobile] the button "תפריט" did nothing when pressed: no request, no change on the page'}
BROKEN = {'kind': 'broken_image', 'viewport': 'desktop', 'message': '[desktop] an image did not load: /missing-hero.png'}


def _run(stdout, mode):
    env = {k: v for k, v in os.environ.items() if k != 'OMNI_GATE_VIEW'}
    if mode is not None:
        env['OMNI_GATE_VIEW'] = mode
    with mock.patch.dict(os.environ, env, clear=True):
        ex = B.BrowserFlowExecutor(_Inner(stdout))
        return ex, ex.execute(repository={}, spec=None)


class GateStatus(unittest.TestCase):
    def test_view_is_a_calibrating_gate_that_warns_by_default(self):
        self.assertIn('VIEW', G.CALIBRATING)
        self.assertNotIn('VIEW', G.CALIBRATED)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_GATE_VIEW', None)
            self.assertEqual(B.view_mode(), 'warn')

    def test_a_bad_mode_raises_and_never_defaults_in_silence(self):
        with mock.patch.dict(os.environ, {'OMNI_GATE_VIEW': 'maybe'}):
            with self.assertRaises(ValueError):
                B.view_mode()

    def test_every_kind_has_a_repair_text_and_the_probe_can_emit_it(self):
        self.assertEqual(set(B.VIEW_KINDS), set(B.VIEW_FIX))
        self.assertFalse(set(B.VIEW_KINDS) & set(B.BLOCKING))          # a view kind is never a silent member of the always-blocking list
        for kind in B.VIEW_KINDS:
            self.assertIn(f'"{kind}"', B.PROBE, kind)
            self.assertGreater(len(B.VIEW_FIX[kind]), 60, kind)         # a sentence a repair can act on, not a label


class ExecutorModes(unittest.TestCase):
    def test_warn_records_the_finding_and_does_not_fail_the_build(self):
        ex, report = _run(_out([DEAD]), 'warn')
        self.assertTrue(report.passed)
        view = ex.last_probe['view']
        self.assertEqual((view['mode'], view['status']), ('warn', 'OK'))
        self.assertEqual([f['kind'] for f in view['findings']], ['dead_button'])
        self.assertIn('GATE_WARN gate=VIEW mode=warn dead_button', report.build_log)
        self.assertEqual(ex.last_probe['status'], 'passed')              # the build's own verdict is unchanged in warn mode

    def test_block_fails_with_the_element_the_viewport_and_the_fix(self):
        ex, report = _run(_out([DEAD, BROKEN]), 'block')
        self.assertFalse(report.passed)
        failure = report.failures[0]
        self.assertEqual(failure.acceptance_id, B.BROWSER_FAILURE_ID)    # the BROWSER words in gate_words apply
        self.assertIn('the product misbehaves in a real browser', failure.message)
        for needle in ('"תפריט"', '[mobile]', '/missing-hero.png', 'Attach its handler', 'does not load'):
            self.assertIn(needle, failure.evidence)
        self.assertEqual(ex.last_probe['status'], 'failed')

    def test_off_ignores_the_view_findings(self):
        ex, report = _run(_out([DEAD]), 'off')
        self.assertTrue(report.passed)
        self.assertNotIn('view', ex.last_probe)

    def test_a_clean_view_passes_in_every_mode(self):
        for mode in ('warn', 'block'):
            ex, report = _run(_out([]), mode)
            self.assertTrue(report.passed, mode)
            self.assertEqual(ex.last_probe['view']['findings'], [], mode)

    def test_a_pass_that_did_not_run_is_never_a_pass_in_block_mode(self):
        crashed = {'status': 'NOT_RUN', 'not_run': ['TimeoutError: page.goto'], 'limits_hit': []}
        ex, report = _run(_out([], crashed), 'block')
        self.assertFalse(report.passed)
        self.assertEqual([f.acceptance_id for f in report.failures], ['BROWSER_UNVERIFIED'])
        self.assertIn('TimeoutError', report.failures[0].message)

    def test_a_pass_that_did_not_run_is_named_in_warn_mode(self):
        crashed = {'status': 'NOT_RUN', 'not_run': ['TimeoutError: page.goto'], 'limits_hit': []}
        ex, report = _run(_out([], crashed), 'warn')
        self.assertTrue(report.passed)
        self.assertEqual(ex.last_probe['view']['status'], 'NOT_RUN')
        self.assertIn('GATE_NOT_RUN gate=VIEW', report.build_log)

    def test_a_view_blocking_finding_does_not_hide_a_form_failure(self):
        form = {'kind': 'dead_form', 'message': "form 'f': submitting it sent no request and changed nothing on the page"}
        _, report = _run(_out([form, DEAD]), 'block')
        self.assertIn('Fix the page so every action gives visible feedback', report.failures[0].evidence)
        self.assertIn('Attach its handler', report.failures[0].evidence)


if __name__ == '__main__':
    unittest.main()
