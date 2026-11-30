"""Findings of the security review of PR #594 (2026-11-30), one class per finding. Nothing here spends money or calls a
model. Mutations: tests/negative_controls/nightly_selftest_review.json."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

import yaml

from omni_prod import nightly_selftest as N
from tests.test_nightly_selftest import DAY, out, ready_report

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'golden-rehearsal.yml'
WF = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
NIGHTLY = WF['jobs']['nightly-selftest']
OWNER = 'usr_GCWlMxENgr9vpwph'


def nightly_script() -> str:
    return next(s['run'] for s in NIGHTLY['steps'] if s.get('run') and 'platform-build' in s['run'])


def build_command() -> str:
    """The build container's whole command: the logical line of the script (backslash continuations joined)."""
    logical = re.sub(r'\\\n\s*', ' ', nightly_script())
    return next(l for l in logical.splitlines() if 'platform-build --kind' in l)


class S2WorkerFollowsTheQuote(unittest.TestCase):
    """The nightly API runs with OMNI_FOUNDER_NO_BUILD_LIMIT=0 but the worker, a separate long-running process, keeps
    the flag on: it lifted the capability ceiling to 25 and the call limit to 400 for the $2 build."""

    @staticmethod
    def admitted(flag: str) -> dict:
        from omni_prod import investor_app
        from omni_prod.pricing import PLAN_CATALOG, PlanCode
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': flag}):
            _quote, components = investor_app._m5_build_economics_quote(
                PLAN_CATALOG[PlanCode.BASIC], credits=60, with_components=True, founder=True)
        return {'user_id': OWNER, 'economics_quote': {'components': components}}

    def test_a_quote_admitted_with_the_flag_at_zero_stays_limited_on_a_worker_whose_flag_is_on(self):
        from omni_prod.worker_tasks import bind_model_budget_to_reservation, capability_ceiling_for
        from tests.test_worker_budget_binding import _gw
        request = self.admitted('0')
        self.assertNotIn('founder_no_build_limit', request['economics_quote']['components'])
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '1'}):        # the worker process
            ceiling = capability_ceiling_for(request)
            gateway = _gw('0.5')
            evidence = bind_model_budget_to_reservation(gateway, request)
        self.assertEqual(ceiling, Decimal('0'), 'the capability ceiling is the quoted slice, not the safety bound of 25')
        self.assertEqual(evidence['effective_budget_usd'], '2.00')
        self.assertEqual(gateway.policy.max_external_calls_per_build, 50, 'the call limit is not lifted to 400')
        self.assertNotIn('founder_no_build_limit', evidence)

    def test_a_quote_admitted_with_the_flag_on_keeps_the_owners_safety_bounds(self):
        from omni_prod.pricing import FOUNDER_SAFETY_BUILD_USD, FOUNDER_SAFETY_CALLS_PER_BUILD
        from omni_prod.worker_tasks import bind_model_budget_to_reservation, capability_ceiling_for
        from tests.test_worker_budget_binding import _gw
        request = self.admitted('1')
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '1'}):
            ceiling = capability_ceiling_for(request)
            gateway = _gw('0.5')
            evidence = bind_model_budget_to_reservation(gateway, request)
        self.assertEqual(ceiling, FOUNDER_SAFETY_BUILD_USD)
        self.assertEqual(gateway.policy.max_external_calls_per_build, FOUNDER_SAFETY_CALLS_PER_BUILD)
        self.assertTrue(evidence['founder_no_build_limit'])

    def test_the_worker_flag_at_zero_still_limits_a_marked_quote(self):
        from omni_prod.worker_tasks import capability_ceiling_for
        request = self.admitted('1')
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '0'}):
            self.assertEqual(capability_ceiling_for(request), Decimal('0'))

    def test_the_marker_alone_grants_nothing_to_another_account(self):
        from omni_prod.worker_tasks import capability_ceiling_for
        request = self.admitted('1')
        request['user_id'] = 'usr_someone_else'
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '1'}):
            self.assertEqual(capability_ceiling_for(request), Decimal('0'))

    def test_the_workflow_sets_the_flag_to_zero_on_the_build_container_and_says_what_it_does(self):
        script = nightly_script()
        self.assertIn('-e OMNI_FOUNDER_NO_BUILD_LIMIT=0', build_command())
        self.assertIn('quote_owner_unlimited', script)           # the comment names the code that makes the worker follow the quote
        self.assertNotIn('applies the per-build cap to this', script)


def state_cli(state: Path):
    def run(*args):
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            rc = N.main([*args, '--state', str(state)], env={})
        finally:
            sys.stdout = old
        return rc, buf.getvalue()
    return run


class StateCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = Path(self._tmp.name)
        (self.state / 'today.json').write_text(json.dumps(
            {'date': DAY.isoformat(), 'kinds': ['web_app', 'game'], 'not_today': [], 'unsupported': {}}))
        (self.state / 'builds.json').write_text('[]')
        (self.state / 'ledger.json').write_text('[]')
        (self.state / 'smoke.json').write_text(json.dumps([{'name': 'a', 'ok': True, 'mark': '✓', 'reason': 'r'}]))
        self.cli = state_cli(self.state)

    def record(self, i, text, kind='web_app', rc=0):
        f = self.state / f'{i}.out'
        f.write_text(text)
        return self.cli('record', '--kind', kind, '--index', str(i), '--output', str(f), '--rc', str(rc), '--run-id', '9')


class S1TheCapSurvivesADeadRun(StateCase):
    """The $3 cap read the ledger from result.json, written only AFTER a build: a run killed while the build ran left no
    entry and the next run could spend again."""

    def provisional(self, i=1, kind='web_app'):
        return self.cli('provisional', '--kind', kind, '--index', str(i), '--run-id', '9')

    def test_the_two_dollars_are_in_result_json_before_the_build_container_starts(self):
        self.assertEqual(self.provisional()[0], 0)
        result = json.loads((self.state / 'result.json').read_text())
        self.assertEqual(len(result['builds']), 1)
        entry = result['builds'][0]
        self.assertEqual((entry['status'], entry['cost_usd'], entry['error_code']), ('failed', '2', 'build_not_recorded'))
        self.assertEqual(result['charged_usd'], '2')
        self.assertFalse(result['ok'])

    def test_a_run_that_died_leaves_a_ledger_that_the_next_run_counts(self):
        self.provisional()
        ledger = [json.loads((self.state / 'result.json').read_text())]          # the artifact the next run reads
        self.assertEqual(N.spent_on(DAY, ledger), Decimal('2'))

    def test_the_gate_of_the_same_run_counts_a_provisional_entry(self):
        self.provisional()
        self.assertEqual(self.cli('gate')[0], 4)                                  # $2 spent: the next $2 build does not fit under $3

    def test_record_replaces_the_provisional_entry_with_the_real_result(self):
        self.provisional()
        rc, _ = self.record(1, out(ready_report(cost_usd='0.4')))
        self.assertEqual(rc, 0)
        builds = json.loads((self.state / 'builds.json').read_text())
        self.assertEqual([(b['index'], b['cost_usd'], b['status']) for b in builds], [(1, '0.4', 'ready')])
        self.assertNotIn('provisional', builds[0])

    def test_a_recorded_result_is_never_replaced_a_second_time(self):
        self.assertEqual(self.record(1, out(ready_report()))[0], 0)
        rc, text = self.record(1, out(ready_report()))
        self.assertEqual(rc, 1)
        self.assertIn('already has a recorded result', text)

    def test_a_build_with_only_a_provisional_entry_fails_the_night(self):
        self.provisional(1)
        self.record(2, out(ready_report(kind='game')), kind='game')
        self.assertEqual(self.cli('finish')[0], 1)

    def test_the_workflow_writes_the_provisional_entry_before_the_container_and_stops_when_it_cannot(self):
        script = nightly_script()
        self.assertIn(' provisional ', script)
        self.assertLess(script.index(' provisional '), script.index('platform-build --kind'))
        self.assertRegex(script, r'st provisional [^\n]*\|\| \{ overall=1; break; \}')


class S1TheWorkflowKeepsTheCapDurable(unittest.TestCase):
    def test_every_run_shares_the_one_concurrency_group_and_never_cancels_a_running_build(self):
        group = WF['concurrency']
        self.assertEqual(group['group'], 'golden-rehearsal')         # not per run, per ref or per attempt: two runs never spend at once
        self.assertNotIn('${{', group['group'])
        self.assertIs(group['cancel-in-progress'], False)

    def test_the_result_is_uploaded_even_when_the_step_failed_or_the_run_was_cancelled(self):
        up = [s for s in NIGHTLY['steps'] if str(s.get('uses', '')).startswith('actions/upload-artifact')]
        self.assertEqual(len(up), 1)
        self.assertEqual(up[0].get('if'), 'always()')
        self.assertEqual(up[0]['with']['path'], '${{ runner.temp }}/selftest/result.json')

    def test_the_build_container_has_a_hard_timeout_that_fits_the_step(self):
        script = nightly_script()
        self.assertRegex(build_command(), r'^\s*timeout "\$BUILD_TIMEOUT_SECONDS" docker run ')
        step = next(s for s in NIGHTLY['steps'] if s.get('run') and 'platform-build' in s['run'])
        smoke_seconds = int(re.search(r'timeout (\d+) docker run', script).group(1))
        worst = smoke_seconds + N.MAX_BUILDS_PER_RUN * N.BUILD_TIMEOUT_SECONDS
        self.assertLess(worst, step['timeout-minutes'] * 60, 'smoke plus every build timeout must fit the step')
        self.assertLess(step['timeout-minutes'], NIGHTLY['timeout-minutes'])

    def test_a_failed_record_fails_the_night(self):
        record = next(l for l in nightly_script().splitlines() if l.strip().startswith('st record '))
        self.assertTrue(record.rstrip().endswith('|| overall=1'), record)


PG_URL = 'postgresql://app_user:Sup3rS3cretPw@db.internal:5432/omni'
GH_TOKEN = 'ghp_' + 'AbCdEfGhIjKlMnOpQrStUvWxYz0123456789'
JWT = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c3JfMSIsImV4cCI6OTl9.c2lnbmF0dXJlLXBhcnQ'
SECRETS = ('Sup3rS3cretPw', GH_TOKEN, JWT)


class S3ResultJsonIsRedacted(StateCase):
    """Summary.to_dict copied the build's message into result.json (an artifact) as it came from the container."""

    def failed_payload(self):
        return out(ready_report(
            status='failed', error_code='DatabaseError', cost_usd='0.3',
            message=f'could not connect to {PG_URL}; header Authorization: Bearer {GH_TOKEN} and cookie value {JWT}',
            failure_taxonomy=[{'layer': 'build', 'round_index': 0, 'failure_type': 'x', 'detail': f'dsn={PG_URL} token={JWT}'},
                              {'layer': 'preview', 'round_index': 1, 'nested': {'note': [f'saw {GH_TOKEN}']}}]))

    def test_no_secret_reaches_result_json_from_a_message_or_a_taxonomy_item(self):
        self.assertEqual(self.record(1, self.failed_payload())[0], 0)
        self.cli('finish')
        text = (self.state / 'result.json').read_text(encoding='utf-8')
        for secret in SECRETS:
            self.assertNotIn(secret, text)
        result = json.loads(text)
        self.assertIn('[REDACTED]', result['builds'][0]['message'])
        self.assertIn('[REDACTED]', json.dumps(result['builds'][0]['failure_taxonomy']))
        self.assertEqual(result['builds'][0]['failure_taxonomy'][1]['layer'], 'preview')       # structure and non-secrets kept

    def test_the_summary_written_after_every_record_is_redacted_too(self):
        self.record(1, self.failed_payload())
        text = (self.state / 'result.json').read_text(encoding='utf-8')
        for secret in SECRETS:
            self.assertNotIn(secret, text)

    def test_a_smoke_reason_is_redacted(self):
        (self.state / 'smoke.json').write_text(json.dumps([{'name': 'a', 'ok': False, 'mark': '✗', 'reason': f'dsn {PG_URL}'}]))
        self.record(1, out(ready_report()))
        self.record(2, out(ready_report(kind='game')), kind='game')
        self.cli('finish')
        text = (self.state / 'result.json').read_text(encoding='utf-8')
        self.assertIn('"reason"', text)
        self.assertNotIn('Sup3rS3cretPw', text)

    def test_redact_json_walks_keys_values_lists_and_leaves_numbers_alone(self):
        value = N.redact_json({'a': [PG_URL, {'b': GH_TOKEN}], f'{JWT}': 1, 'n': 2.5, 'ok': True, 'none': None})
        text = json.dumps(value)
        for secret in SECRETS:
            self.assertNotIn(secret, text)
        self.assertEqual((value['n'], value['ok'], value['none']), (2.5, True, None))


if __name__ == '__main__':
    unittest.main()
