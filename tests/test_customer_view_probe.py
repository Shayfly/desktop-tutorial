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
        view = {'status': 'OK', 'images': {'total': 2, 'broken': 0}, 
                'console': 0, 'failed_requests': 0, 'not_run': [], 'limits_hit': []}
    if view is not None:
        probe['view'] = view
    return 'noise\nOMNI_BROWSER_PROBE ' + json.dumps(probe)


DEAD = {'kind': 'console_error', 'viewport': 'mobile', 'message': '[mobile] console error on the phone: boom: missing config'}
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
        with self.assertLogs('omni_prod.browser_probe', 'WARNING') as logged:
            ex, report = _run(_out([DEAD]), 'warn')
        self.assertTrue(report.passed)
        view = ex.last_probe['view']
        self.assertEqual((view['mode'], view['status']), ('warn', 'OK'))
        self.assertEqual([f['kind'] for f in view['findings']], ['console_error'])
        self.assertIn('GATE_WARN gate=VIEW', ''.join(logged.output))      # the worker's log: a passing group keeps no stage log
        self.assertEqual(ex.last_probe['status'], 'passed')              # the build's own verdict is unchanged in warn mode

    def test_block_fails_with_the_element_the_viewport_and_the_fix(self):
        ex, report = _run(_out([DEAD, BROKEN]), 'block')
        self.assertFalse(report.passed)
        failure = report.failures[0]
        self.assertEqual(failure.acceptance_id, B.BROWSER_FAILURE_ID)    # the BROWSER words in gate_words apply
        self.assertIn('the product misbehaves in a real browser', failure.message)
        for needle in ('boom: missing config', '[mobile]', '/missing-hero.png', 'Open the page at a phone width', 'does not load'):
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
        with self.assertLogs('omni_prod.browser_probe', 'WARNING') as logged:
            ex, report = _run(_out([], crashed), 'warn')
        self.assertTrue(report.passed)
        self.assertIn('GATE_NOT_RUN gate=VIEW', ''.join(logged.output))
        self.assertEqual(ex.last_probe['view']['status'], 'NOT_RUN')
        self.assertIn('GATE_NOT_RUN gate=VIEW', report.build_log)

    def test_a_part_that_ran_partly_is_never_a_pass_in_block_mode(self):
        # review of #819, finding 4: the old condition (`not view.get('images')`) was never true, so PARTIAL passed
        partial = {'status': 'PARTIAL', 'images': {'total': 3, 'broken': 0}, 'viewports': ['desktop'],
                   'not_run': ['mobile: TimeoutError: page.goto'], 'limits_hit': []}
        ex, report = _run(_out([], partial), 'block')
        self.assertFalse(report.passed)
        self.assertEqual([f.acceptance_id for f in report.failures], ['BROWSER_UNVERIFIED'])
        self.assertIn('mobile', report.failures[0].message)
        # re-review of 7ddf3093, item 3: release_policy's browser_flow row reads last_probe['status'] and must not say PASS
        self.assertEqual(ex.last_probe['status'], 'unavailable')
        self.assertIn('mobile', ex.last_probe['reason'])
        from omni_prod import release_policy
        self.assertEqual(release_policy._status_from(ex.last_probe['status']), release_policy.NOT_RUN)
        ex, report = _run(_out([], partial), 'warn')
        self.assertTrue(report.passed)
        self.assertEqual(ex.last_probe['view']['status'], 'PARTIAL')

    def test_a_finding_wins_over_a_partial_run_in_block_mode(self):
        partial = {'status': 'PARTIAL', 'images': {'total': 3, 'broken': 1}, 'viewports': ['desktop'],
                   'not_run': ['mobile: time budget 12 s'], 'limits_hit': ['time']}
        _, report = _run(_out([BROKEN], partial), 'block')
        self.assertEqual([f.acceptance_id for f in report.failures], [B.BROWSER_FAILURE_ID])
        self.assertIn('/missing-hero.png', report.failures[0].evidence)

    def test_the_view_does_not_repeat_what_flow_and_visual_qa_judge(self):
        # law 9 (review of #819, finding 1): no button, link or anchor kind here; FLOW and visual_qa own them
        for gone in ('dead_button', 'button_blocked', 'broken_link', 'broken_anchor'):
            self.assertNotIn(gone, B.VIEW_KINDS)
            self.assertNotIn(f'"{gone}"', B.PROBE)
        from omni_prod import click_flow
        for owned in ('FLOW_DEAD_BUTTON', 'FLOW_LINK_BROKEN', 'FLOW_ANCHOR_MISSING'):
            self.assertIn(owned, click_flow.CODES)

    def test_the_run_is_bounded_by_a_hard_wall_clock_and_a_budget_inside_the_sandbox_cap(self):
        # review of #819, finding 3: the sandbox stops a browser probe at 150 s (sandbox_service); a page that locks its main thread
        # must be reported, not waited for
        from omni_prod.sandbox_service import PROFILES
        cap = PROFILES['browser'].timeout_seconds if isinstance(PROFILES, dict) else 150
        import re
        budget = int(re.search(r'^VIEW_BUDGET_S = (\d+)', B.PROBE, re.M).group(1))
        hard = int(re.search(r'^VIEW_HARD_S = (\d+)', B.PROBE, re.M).group(1))
        self.assertLess(budget, hard)
        self.assertLessEqual(hard, 30)
        self.assertLess(hard, cap // 4)
        self.assertIn('os._exit(0)', B.PROBE)
        self.assertIn('threading.Timer(VIEW_HARD_S', B.PROBE)

    def test_a_view_blocking_finding_does_not_hide_a_form_failure(self):
        form = {'kind': 'dead_form', 'message': "form 'f': submitting it sent no request and changed nothing on the page"}
        _, report = _run(_out([form, DEAD]), 'block')
        self.assertIn('Fix the page so every action gives visible feedback', report.failures[0].evidence)
        self.assertIn('Open the page at a phone width', report.failures[0].evidence)


if __name__ == '__main__':
    unittest.main()
