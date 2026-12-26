"""Findings of the security review of PR #594 (2026-11-30), one class per finding. Nothing here spends money or calls a
model. Mutations: tests/negative_controls/nightly_selftest_review.json."""
import io
import json
import os
import re
import sys
import tempfile
import types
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
    return next(l for l in logical.splitlines() if '"$BUILD" --kind' in l)


class S2WorkerFollowsTheQuote(unittest.TestCase):
    """The owner, 2026-11-30: his own builds have no limit; the limit applies only to Claude's self-test builds. The worker is
    a separate long-running process with the flag on, so it follows the quote: only a quote the nightly container admitted
    (`nightly_selftest: True`, from OMNI_NIGHTLY_SELFTEST=1) is capped there; every other owner build is as before."""

    @staticmethod
    def admitted(nightly: bool) -> dict:
        from omni_prod import investor_app
        from omni_prod.pricing import PLAN_CATALOG, PlanCode
        env = {'OMNI_NIGHTLY_SELFTEST': '1'} if nightly else {}
        with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_NIGHTLY', 'OMNI_FOUNDER'))}, clear=True):
            os.environ.update(env)
            _quote, components = investor_app._m5_build_economics_quote(
                PLAN_CATALOG[PlanCode.BASIC], credits=60, with_components=True, founder=True)
        return {'user_id': OWNER, 'economics_quote': {'components': components}}

    def worker_binding(self, request):
        from omni_prod.worker_tasks import bind_model_budget_to_reservation, capability_ceiling_for
        from tests.test_worker_budget_binding import _gw
        gateway = _gw('0.5')
        with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if not k.startswith('OMNI_FOUNDER')}, clear=True):   # the worker: flag on
            ceiling = capability_ceiling_for(request)
            evidence = bind_model_budget_to_reservation(gateway, request)
        return ceiling, gateway, evidence

    def test_the_nightly_quote_stays_capped_on_a_worker_whose_flag_is_on(self):
        request = self.admitted(True)
        self.assertIs(request['economics_quote']['components']['nightly_selftest'], True)
        self.assertNotIn('founder_no_build_limit', request['economics_quote']['components'])
        ceiling, gateway, evidence = self.worker_binding(request)
        self.assertEqual(ceiling, Decimal('0'), 'the capability ceiling is the quoted slice, not the safety bound of 25')
        self.assertEqual(evidence['effective_budget_usd'], '2.00')
        self.assertEqual(gateway.policy.max_external_calls_per_build, 50, 'the call limit is not lifted to 400')
        self.assertNotIn('founder_no_build_limit', evidence)

    def test_the_owners_normal_build_is_unbounded_as_before(self):
        from omni_prod.pricing import FOUNDER_SAFETY_BUILD_USD, FOUNDER_SAFETY_CALLS_PER_BUILD
        request = self.admitted(False)
        self.assertNotIn('nightly_selftest', request['economics_quote']['components'])
        self.assertIs(request['economics_quote']['components']['founder_no_build_limit'], True)
        ceiling, gateway, evidence = self.worker_binding(request)
        self.assertEqual(ceiling, FOUNDER_SAFETY_BUILD_USD)
        self.assertEqual(gateway.policy.max_external_calls_per_build, FOUNDER_SAFETY_CALLS_PER_BUILD)
        self.assertTrue(evidence['founder_no_build_limit'])

    def test_the_owners_game_build_keeps_the_safety_bounds_and_a_nightly_game_is_capped(self):
        """#613's game path uses the same admission as every build."""
        from omni_prod.pricing import FOUNDER_SAFETY_BUILD_USD, FOUNDER_SAFETY_CALLS_PER_BUILD
        from tests.test_game_build_bounds import AGameBuildsModelCallsAreBounded as Game, gateway
        from tests.test_game_owner_id import env
        play = Game('test_the_per_build_call_cap_stops_the_game_build').play
        with env():
            owner_game, nightly_game = self.admitted(False), self.admitted(True)
            gw = gateway(calls=3, budget='0.50')
            play(gw, owner_game)
            self.assertEqual(gw.policy.max_external_calls_per_build, FOUNDER_SAFETY_CALLS_PER_BUILD)
            self.assertEqual(gw.policy.external_budget_usd, FOUNDER_SAFETY_BUILD_USD)
            gw = gateway(calls=3, budget='0.50')
            with self.assertRaisesRegex(Exception, 'call limit exceeded'):
                play(gw, nightly_game)
            self.assertEqual(gw.policy.max_external_calls_per_build, 3)

    def test_a_non_boolean_marker_in_the_quote_raises_on_the_worker_and_is_never_read_as_unbounded(self):
        """Review of #645, N-a: `quote_owner_unlimited` read `nightly_selftest is not True`, so a corrupt marker ("true",
        1) gave the owner's build no limit. It now reads the marker as the stage plan does: a non-boolean raises."""
        from omni_prod.worker_tasks import quote_owner_unlimited
        for bad in ('true', 1, 'yes', None):
            request = self.admitted(True)
            request['economics_quote']['components']['nightly_selftest'] = bad
            with self.subTest(marker=bad), self.assertRaisesRegex(ValueError, 'nightly_selftest must be true or false'):
                self.worker_binding(request)
            with self.subTest(marker=bad), self.assertRaises(ValueError):
                quote_owner_unlimited(request)

    def test_the_marker_is_never_set_by_default_and_a_bad_value_raises(self):
        from omni_prod.pricing import nightly_selftest_build
        with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != 'OMNI_NIGHTLY_SELFTEST'}, clear=True):
            self.assertFalse(nightly_selftest_build())
        for value, want in (('0', False), ('1', True)):
            with mock.patch.dict(os.environ, {'OMNI_NIGHTLY_SELFTEST': value}):
                self.assertIs(nightly_selftest_build(), want)
        with mock.patch.dict(os.environ, {'OMNI_NIGHTLY_SELFTEST': 'yes'}):
            with self.assertRaises(ValueError):
                nightly_selftest_build()

    def test_another_account_is_not_unlimited_whatever_the_quote_says(self):
        from omni_prod.worker_tasks import capability_ceiling_for
        request = self.admitted(False)
        request['user_id'] = 'usr_someone_else'
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_NO_BUILD_LIMIT': '1'}):
            self.assertEqual(capability_ceiling_for(request), Decimal('0'))

    def test_the_platform_build_refuses_to_start_without_the_marker(self):
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            rc = N.main(['platform-build', '--kind', 'web_app'], env={'SELFTEST_REQUEST': 'x', 'SELFTEST_ANSWERS': '{}'})
        finally:
            sys.stdout = old
        self.assertEqual(rc, 1)
        self.assertIn('OMNI_NIGHTLY_SELFTEST=1 is required', buf.getvalue())

    def test_the_workflow_marks_the_build_container_as_the_self_test_and_says_what_it_does(self):
        script = nightly_script()
        self.assertIn('-e OMNI_NIGHTLY_SELFTEST=1', build_command())
        self.assertNotIn('OMNI_FOUNDER_NO_BUILD_LIMIT=0', script)     # no flag the owner's normal builds could ever share
        self.assertIn('quote_owner_unlimited', script)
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
        self.assertLess(script.index(' provisional '), script.index('"$BUILD" --kind'))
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


MODULE_LINE = "/usr/local/bin/python: No module named omni_prod.nightly_selftest"
CRASH = ('Traceback (most recent call last):\n  File "x.py", line 3, in <module>\n'
         f'psycopg.OperationalError: connection to {PG_URL} refused\n{MODULE_LINE}\n'
         '::error title=selftest::OMNI_PUBLIC_BASE_URL must be set to the platform\'s https address\n::notice title=x::noise\n')


class S4TheFailureCauseIsKept(StateCase):
    """A build container that died left `exit code 1 and no payload` and nothing else: the cause was filtered out of the
    log and never reached result.json."""

    def test_a_crash_without_a_payload_keeps_the_traceback_error_and_module_lines_redacted(self):
        result = N.result_from_output('web_app', 1, CRASH, 1, '9')
        cause = result['cause']
        self.assertIn(MODULE_LINE, cause)
        self.assertTrue(any(l.startswith('Traceback (most recent call last)') for l in cause))
        self.assertTrue(any(l.startswith('psycopg.OperationalError') for l in cause))
        self.assertTrue(any('OMNI_PUBLIC_BASE_URL' in l for l in cause))
        self.assertFalse(any('noise' in l for l in cause))
        self.assertNotIn('Sup3rS3cretPw', ' '.join(cause))
        self.assertIn('[REDACTED]', ' '.join(cause))

    def test_the_cause_reaches_result_json_and_the_log_of_a_recorded_failure(self):
        rc, text = self.record(1, CRASH, rc=1)
        self.assertEqual(rc, 0)
        self.assertIn('::error title=selftest cause::/usr/local/bin/python: No module named omni_prod.nightly_selftest', text)
        self.assertNotIn('Sup3rS3cretPw', text)
        built = json.loads((self.state / 'result.json').read_text(encoding='utf-8'))['builds'][0]
        self.assertIn(MODULE_LINE, built['cause'])

    def test_the_cause_is_bounded_to_the_last_lines_and_short_lines(self):
        noisy = '\n'.join(f'ValueError: line {i} ' + 'x' * 500 for i in range(40))
        cause = N.cause_lines(noisy)
        self.assertEqual(len(cause), N.MAX_CAUSE_LINES)
        self.assertTrue(cause[-1].startswith('ValueError: line 39'))
        self.assertTrue(all(len(l) <= N.MAX_CAUSE_LINE_CHARS for l in cause))

    def test_a_ready_build_carries_no_cause_and_a_payload_line_is_never_a_cause(self):
        ok = N.result_from_output('web_app', 1, out(ready_report()) + 'ValueError: stray\n', 0, '9')
        self.assertEqual(ok['cause'], [])
        failed = N.result_from_output('web_app', 1, out(ready_report(status='failed', error_code='X', message='m')), 1, '9')
        self.assertFalse(any(l.startswith('NIGHTLY_BUILD') for l in failed['cause']))

    def test_a_smoke_container_that_died_says_why(self):
        f = self.state / 's.out'
        f.write_text(CRASH)
        rc, text = self.cli('smoke-record', '--output', str(f), '--rc', '1')
        self.assertEqual(rc, 0)
        self.assertIn('::error title=selftest cause::/usr/local/bin/python: No module named', text)
        self.assertNotIn('Sup3rS3cretPw', text)
        saved = json.loads((self.state / 'smoke.json').read_text(encoding='utf-8'))
        self.assertIn(MODULE_LINE, saved[0]['cause'])

    def test_the_workflow_filters_keep_the_no_module_named_line_of_python_dash_m(self):
        import subprocess
        script = nightly_script()
        patterns = re.findall(r"grep -E '([^']+)'", script)
        self.assertEqual(len(patterns), 2, patterns)                      # the smoke filter and the build filter
        for pattern in patterns:
            kept = subprocess.run(['grep', '-E', pattern], input=CRASH, capture_output=True, text=True).stdout
            self.assertIn(MODULE_LINE, kept, pattern)


class S5TheNightlyIsNotTheRehearsalPath(unittest.TestCase):
    """scripts/check_critical_path_freshness.py counts a green step named like the rehearsal's in ANY job of
    golden-rehearsal.yml as proof that the golden rehearsal ran. The nightly job runs the platform's build route."""

    NOW = __import__('datetime').datetime(2026, 12, 1, 3, 0, tzinfo=__import__('datetime').timezone.utc)

    def jobs_of_a_green_night(self, job_names):
        """What the Actions API would return for a run in which these jobs of the REAL workflow all succeeded."""
        stamp = (self.NOW).isoformat()
        return [{'conclusion': 'success', 'steps': [
            {'name': s.get('name') or s.get('uses', ''), 'conclusion': 'success', 'completed_at': stamp}
            for s in WF['jobs'][name]['steps']]} for name in job_names]

    def proof(self, job_names):
        from datetime import timedelta
        from scripts.check_critical_path_freshness import STEPS, latest_proof
        filename, step = STEPS['Golden rehearsal']
        self.assertEqual(filename, WORKFLOW.name)
        run = {'id': 7, 'conclusion': 'success', 'head_branch': 'main', 'event': 'schedule', 'head_sha': 'abc',
               'updated_at': self.NOW.isoformat()}
        return latest_proof([run], lambda _id: self.jobs_of_a_green_night(job_names), step, self.NOW - timedelta(days=7), self.NOW)

    def test_a_fully_green_nightly_job_is_not_proof_that_the_rehearsal_ran(self):
        self.assertIsNone(self.proof(['nightly-selftest']))

    def test_the_rehearsal_job_still_is_the_proof(self):
        self.assertIsNotNone(self.proof(['rehearsal']))

    def test_no_step_of_the_nightly_job_carries_the_rehearsal_step_name(self):
        from scripts.check_critical_path_freshness import STEPS
        _, step = STEPS['Golden rehearsal']
        self.assertNotIn(step, [s.get('name') for s in NIGHTLY['steps']])


class S6TheGuardsAreTested(unittest.TestCase):
    def test_the_nightly_job_may_read_artifacts_and_nothing_more(self):
        self.assertEqual(NIGHTLY['permissions'], {'contents': 'read', 'actions': 'read'})

    def test_every_container_pipeline_redacts_keys_with_the_workflows_own_sed(self):
        import subprocess
        script = nightly_script()
        seds = re.findall(r"sed -E '([^']+)'", script)
        self.assertEqual(len(seds), 2, 'the smoke container and the build container each pass through a redactor')
        sample = 'Error: key AIza' + 'a' * 30 + ' and sk-ant-' + 'b' * 30 + ' and sk-' + 'c' * 30 + ' kept: build 7\n'
        for expr in seds:
            done = subprocess.run(['sed', '-E', expr], input=sample, capture_output=True, text=True).stdout
            self.assertNotRegex(done, r'AIza[a]|sk-ant-b|sk-c')
            self.assertIn('[redacted]', done)
            self.assertIn('kept: build 7', done)
        self.assertEqual(script.count('| sed -E'), script.count('python -m omni_prod.nightly_selftest "$SMOKE"') + script.count('"$BUILD" --kind'))

    def test_a_suspended_deleted_or_pending_deletion_account_is_refused_a_purpose_session(self):
        from omni_prod.identity_lifecycle import IdentityAccount, IdentityService, MemoryIdentityRepository
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        from datetime import datetime, timezone
        now = datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)
        for status in ('SUSPENDED', 'DELETED', 'DELETION_PENDING'):
            with self.subTest(status=status):
                repo = MemoryIdentityRepository()
                repo.create_account(IdentityAccount(OWNER_ACCOUNT_ID, 'owner@example.com', 'h', 's', now.isoformat(), status))
                identity = IdentityService(token_secret='k' * 40, repository=repo, now_fn=lambda: now)
                with self.assertRaises(PermissionError):
                    identity.issue_purpose_session(OWNER_ACCOUNT_ID, purpose='nightly_selftest', ttl_seconds=60)
                with self.assertRaises(PermissionError):
                    N.owner_token(identity)
                self.assertEqual(repo._sessions, {})                  # no session was written

    def test_an_active_owner_account_is_issued_one(self):
        from omni_prod.identity_lifecycle import IdentityAccount, IdentityService, MemoryIdentityRepository
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        from datetime import datetime, timezone
        now = datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)
        repo = MemoryIdentityRepository()
        repo.create_account(IdentityAccount(OWNER_ACCOUNT_ID, 'owner@example.com', 'h', 's', now.isoformat(), 'ACTIVE'))
        identity = IdentityService(token_secret='k' * 40, repository=repo, now_fn=lambda: now)
        self.assertTrue(N.owner_token(identity))

    def test_the_smoke_result_is_recorded_before_any_build_and_a_failed_record_fails_the_night(self):
        script = nightly_script()
        line = next(l for l in script.splitlines() if ' smoke-record ' in l)
        self.assertTrue(line.rstrip().endswith('|| overall=1'), line)
        self.assertLess(script.index(' smoke-record '), script.index('"$BUILD" --kind'))

    def test_a_session_that_cannot_be_revoked_is_a_warning_not_silence(self):
        calls, clock = [], [0.0]

        def logout(_token):
            raise RuntimeError('db down: postgresql://u:pw@h/db')
        ident = types.SimpleNamespace(issue_purpose_session=lambda uid, purpose, ttl_seconds: 'TOKEN', logout=logout)
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            result = N.run_platform_build(
                'web_app', {'request': 'בקשה', 'answers': {}}, day=DAY, base_url='https://app.example', identity=ident,
                api=lambda m, p, b=None, t=None: (200, {'id': 'prj_1', 'status': 'ready', 'evidence': {}}),
                discover=lambda t, p, r, a: (1, {}), approve_spec=lambda t, p: 1,
                plan_approve=lambda t, p, rev, r: {'plan': 'c', 'approval': 'a'}, start_build=lambda t, p, r, x: 'bld_1',
                reservation=lambda b: {'settled': '0.5'}, clock=lambda: clock[0], sleep=lambda s: None)
        finally:
            sys.stdout = old
        self.assertEqual(result['status'], N.READY)
        self.assertIn('::warning title=selftest logout::', buf.getvalue())
        self.assertNotIn('pw@h', buf.getvalue())                       # only the exception class is named

    def test_the_smoke_container_is_named_and_removed_when_the_timeout_kills_its_client(self):
        script = nightly_script()
        self.assertRegex(script, r'--name "selftest-smoke-\$\{GITHUB_RUN_ID\}"')
        self.assertRegex(script, r'-eq 124 \] && docker rm -f "selftest-smoke-\$\{GITHUB_RUN_ID\}"')


if __name__ == '__main__':
    unittest.main()


def test_a_failed_build_does_not_kill_the_loop_before_record_and_finish():
    """2026-12-05: the step has no `shell:`, so Actions runs it with `bash -e`. Under pipefail a build container that exited
    non-zero ended the whole script at `docker run ... | grep`, before `record` and `finish`: the provisional $2 stayed in
    the ledger, nothing was reported, and every later run that day stopped at the cap with 0 builds. The step's own
    options line, run under `bash -e` exactly as Actions does, must survive a failing pipeline."""
    import subprocess
    text = WORKFLOW.read_text(encoding='utf-8')
    line = next(l.strip() for l in text.splitlines() if l.strip().startswith('set ') and 'pipefail' in l and 'every exit code' in l)
    opts = line.split('#', 1)[0].strip()
    out = subprocess.run(['bash', '-e', '-c', f'{opts}; false | cat >/dev/null; rc=${{PIPESTATUS[0]}}; echo "after rc=$rc"'],
                         capture_output=True, text=True, timeout=10)
    assert out.stdout.strip() == 'after rc=1', (opts, out.stdout, out.stderr)


def test_the_step_never_turns_errexit_back_on_and_guards_what_minus_e_used_to_stop():
    """Review of #682: a later `set -e` brings the bug back unseen; and the two lines -e used to stop on (the limits file,
    a build's kind) must stop by hand, before $2 is reserved for a build that cannot run."""
    import re
    text = WORKFLOW.read_text(encoding='utf-8')
    start = text.index('set +e -uo pipefail')
    block = text[start:text.index('exit $overall', start)]
    assert not re.search(r'^\s*set\s+(-[a-zA-Z]*e|-o\s+errexit)', block.split('\n', 1)[1], re.M), 'errexit turned back on'
    assert '. "$STATE/limits.env" || {' in block and 'exit 1; }' in block
    assert re.search(r'kind=\$\(cat "\$STATE/\$i\.kind"\) && \[ -n "\$kind" \] \|\| \{[^}]*break; \}', block)
