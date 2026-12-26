"""The nightly self-test (the owner, 2026-11-29): which builds, how much may be spent, what a result says.

Nothing here spends money or calls a model. The brief test runs the REAL approved-brief path of the rehearsal
(rehearsal.approved_prompt) on every fixed brief; the owner token tests use the REAL IdentityService. Mutations:
tests/negative_controls/nightly_selftest.json."""
import io
import json
import re
import sys
import tempfile
import types
import unittest
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import yaml

from omni_prod import nightly_selftest as N
from omni_prod import rehearsal
from omni_prod.output_profile import PROFILES, UNSUPPORTED
from tests.fake_modules import fake_modules

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'golden-rehearsal.yml'
DAY = date(2026, 11, 29)
NIGHTLY_STEP = 'Run the nightly self-test'     # not the rehearsal's step name (critical-path freshness), see test_nightly_selftest_review


def ready_report(**kw):
    """What the platform-build container prints as its payload (omni_prod.nightly_selftest.run_platform_build)."""
    return {'kind': 'web_app', 'status': 'ready', 'project_id': 'prj_1', 'build_id': 'bld_1', 'project_title': 'בדיקה לילית – 30.11',
            'link': 'https://app.example', 'cost_usd': '0.8', 'seconds': 300, 'error_code': None, 'message': '', **kw}


def out(report):
    return 'noise\nNIGHTLY_BUILD ' + json.dumps(report, ensure_ascii=False) + '\n::notice title=x::y\n'


class Briefs(unittest.TestCase):
    def test_kinds_are_derived_from_the_output_profile_registry(self):
        want = []
        for fam in sorted(PROFILES):
            want += [f'{fam}:{t}' for t in PROFILES[fam].page_types] or [fam]
        self.assertEqual(N.kinds(), want)
        self.assertIn('web_app', want)
        self.assertEqual(len([k for k in want if k.startswith('website:')]), 8)

    def test_every_kind_has_a_brief_and_every_brief_is_a_kind(self):
        self.assertEqual(sorted(N.load_briefs()), sorted(N.kinds()))

    def test_a_kind_without_a_brief_raises(self):
        with self.assertRaisesRegex(N.SelftestError, 'no brief for .*mobile_pseudo_kind'):
            N.load_briefs(expected=N.kinds() + ['mobile_pseudo_kind'])

    def test_a_brief_for_no_kind_raises(self):
        with self.assertRaisesRegex(N.SelftestError, 'a brief for no kind'):
            N.load_briefs(expected=N.kinds()[:-1])

    def test_every_brief_makes_a_complete_approved_brief_on_the_real_path(self):
        for kind, b in N.load_briefs().items():
            with self.subTest(kind):
                prompt = rehearsal.approved_prompt(b['request'], b['answers'])   # raises when a must-ask is unanswered
                self.assertGreater(len(prompt), 500)

    def test_the_unsupported_families_are_named_with_the_registrys_reason(self):
        u = N.unsupported()
        self.assertEqual(sorted(u), sorted(UNSUPPORTED))
        self.assertIn('mobile_app', u)
        self.assertTrue(all(u.values()))

    def test_a_night_plans_three_kinds_and_every_kind_comes_first_once_in_len_nights(self):
        kinds = N.kinds()
        first, windows = [], []
        for i in range(len(kinds)):
            today, later = N.select(date.fromordinal(DAY.toordinal() + i), kinds)
            self.assertEqual(len(today), N.MAX_BUILDS_PER_RUN)
            self.assertEqual(sorted(today + later), sorted(kinds))
            first.append(today[0])
            windows.append(today)
        self.assertEqual(sorted(first), sorted(kinds))             # each kind leads exactly one night in len(kinds) nights
        self.assertEqual(len({tuple(w) for w in windows}), len(kinds))
        self.assertEqual(N.select(DAY, N.kinds()), N.select(DAY, N.kinds()))


class Cap(unittest.TestCase):
    def test_the_owners_numbers(self):
        self.assertEqual((N.DAILY_CAP_USD, N.PER_BUILD_CAP_USD, N.MAX_BUILDS_PER_RUN), (Decimal('3'), Decimal('2'), 3))

    def test_the_cap_stops_the_build_that_may_not_fit(self):
        N.check_cap(Decimal('1'))                                        # 1 + 2 = 3: fits
        with self.assertRaises(N.DailyCapReached):
            N.check_cap(Decimal('1.01'))

    def test_an_unknown_cost_counts_as_the_whole_per_build_cap(self):
        rec = {'date': DAY.isoformat(), 'builds': [{'cost_usd': None}, {'cost_usd': '0.5'}]}
        self.assertEqual(N.spent_on(DAY, [rec]), Decimal('2.5'))

    def test_only_todays_records_count_and_a_record_without_a_date_raises(self):
        old = {'date': '2026-11-28', 'builds': [{'cost_usd': '9'}]}
        self.assertEqual(N.spent_on(DAY, [old]), Decimal('0'))
        with self.assertRaises(N.SelftestError):
            N.spent_on(DAY, [{'builds': []}])

    def test_a_cost_that_is_not_a_number_raises(self):
        with self.assertRaises(N.SelftestError):
            N.charged({'cost_usd': 'abc'})
        with self.assertRaises(N.SelftestError):
            N.charged({'cost_usd': '-1'})

    def test_a_cap_that_cannot_fund_a_build_raises(self):
        with self.assertRaises(N.SelftestError):
            N.select(DAY, N.kinds(), cap=Decimal('1'))

    def test_the_ledger_is_read_from_todays_artifacts_and_an_unreadable_one_raises(self):
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, 'w') as z:
            z.writestr('result.json', json.dumps({'date': DAY.isoformat(), 'builds': [{'cost_usd': '3'}]}))
        arts = {'artifacts': [
            {'id': 1, 'name': 'nightly-selftest-result-1-1', 'expired': False, 'created_at': '2026-11-29T01:30:00Z', 'archive_download_url': 'https://x/1'},
            {'id': 2, 'name': 'nightly-selftest-result-1-1', 'expired': False, 'created_at': '2026-11-28T01:30:00Z', 'archive_download_url': 'https://x/2'},
            {'id': 3, 'name': 'nightly-selftest-result-1-1', 'expired': True, 'created_at': '2026-11-29T02:30:00Z', 'archive_download_url': 'https://x/3'}]}

        def get(url, token):
            return json.dumps(arts).encode() if 'artifacts?' in url else blob.getvalue()
        recs = N.fetch_records('o/r', 'tok', DAY, get=get)
        self.assertEqual(N.spent_on(DAY, recs), Decimal('3'))

        def broken(url, token):
            raise OSError('network down')
        with self.assertRaises(OSError):
            N.fetch_records('o/r', 'tok', DAY, get=broken)
        with self.assertRaises(N.SelftestError):
            N.fetch_records('o/r', '', DAY, get=get)

    def test_every_attempt_of_the_day_counts_and_other_artifacts_do_not(self):
        def zipped(cost):
            blob = io.BytesIO()
            with zipfile.ZipFile(blob, 'w') as z:
                z.writestr('result.json', json.dumps({'date': DAY.isoformat(), 'builds': [{'cost_usd': cost}]}))
            return blob.getvalue()
        arts = {'artifacts': [
            {'id': 1, 'name': 'nightly-selftest-result-100-1', 'expired': False, 'created_at': '2026-11-29T01:30:00Z', 'archive_download_url': 'https://x/1'},
            {'id': 2, 'name': 'nightly-selftest-result-100-2', 'expired': False, 'created_at': '2026-11-29T03:30:00Z', 'archive_download_url': 'https://x/2'},
            {'id': 3, 'name': 'system-map', 'expired': False, 'created_at': '2026-11-29T03:30:00Z', 'archive_download_url': 'https://x/3'},
            {'id': 4, 'name': 'nightly-selftest-resultX', 'expired': False, 'created_at': '2026-11-29T03:30:00Z', 'archive_download_url': 'https://x/4'}]}
        payload = {'https://x/1': zipped('3'), 'https://x/2': zipped('4')}

        def get(url, token):
            return json.dumps(arts).encode() if 'artifacts?' in url else payload[url]
        self.assertEqual(N.spent_on(DAY, N.fetch_records('o/r', 'tok', DAY, get=get)), Decimal('7'))

    def test_the_ledger_pages_past_other_workflows_artifacts_until_the_day_ends(self):
        def row(i, day):
            return {'id': i, 'name': 'other', 'expired': False, 'created_at': f'{day}T01:00:00Z', 'archive_download_url': f'https://x/{i}'}
        pages = {'1': [row(i, '2026-11-29') for i in range(100)],
                 '2': [row(100 + i, '2026-11-29') for i in range(99)] + [row(999, '2026-11-28')]}
        calls = []

        def get(url, token):
            page = re.search(r'[?&]page=(\d+)', url).group(1)
            calls.append(page)
            return json.dumps({'artifacts': pages[page]}).encode()
        self.assertEqual(N.fetch_records('o/r', 'tok', DAY, get=get), [])
        self.assertEqual(calls, ['1', '2'])


class Results(unittest.TestCase):
    def test_a_ready_build(self):
        r = N.result_from_output('web_app', 1, out(ready_report()), 0, '77')
        self.assertEqual((r['status'], r['stage'], r['error_code'], r['cost_usd'], r['cost_known']),
                         (N.READY, '-', None, '0.8', True))
        self.assertTrue(N.notice_line(r).startswith('::notice title=selftest build::'))

    def test_the_notice_carries_status_cost_ids_and_the_link_to_open_it(self):
        line = N.notice_line(N.result_from_output('web_app', 1, out(ready_report()), 0, '77'))
        for part in ('status=ready', 'cost_usd=0.8', 'build_id=bld_1', 'project_id=prj_1', 'project=בדיקה לילית – 30.11',
                     'open=https://app.example'):
            self.assertIn(part, line)

    def test_a_ready_payload_without_a_link_project_or_build_id_is_a_failure(self):
        for missing in ('link', 'project_id', 'build_id'):
            with self.subTest(missing):
                r = N.result_from_output('web_app', 1, out(ready_report(**{missing: None})), 0, '77')
                self.assertEqual(r['status'], N.FAILED)

    def test_the_link_must_be_an_https_address_before_anything_is_built(self):
        self.assertEqual(N.open_link('https://app.example/'), 'https://app.example')
        for bad in (None, '', 'http://app.example', 'javascript:alert(1)'):
            with self.subTest(bad), self.assertRaises(N.SelftestError):
                N.open_link(bad)

    def test_a_failed_build_names_its_stage_code_cost_and_id(self):
        rep = ready_report(status='failed', error_code='browser_unverified', message='BROWSER_UNVERIFIED',
                           failure_taxonomy=[{'layer': 'static', 'round_index': 0}, {'layer': 'browser', 'round_index': 2}])
        r = N.result_from_output('website:business', 2, out(rep), 1, '77')
        self.assertEqual((r['status'], r['stage'], r['error_code'], r['build_id']),
                         (N.FAILED, 'browser', 'browser_unverified', 'bld_1'))
        line = N.notice_line(r)
        self.assertTrue(line.startswith('::error title=selftest build::'))
        for part in ('kind=website:business', 'stage=browser', 'error_code=browser_unverified', 'cost_usd=0.8'):
            self.assertIn(part, line)

    def test_a_container_that_printed_no_payload_is_a_failure(self):
        r = N.result_from_output('web_app', 3, 'Traceback...', 0, '77')
        self.assertEqual((r['status'], r['stage'], r['error_code']), (N.FAILED, 'no_payload', 'no_payload'))
        self.assertEqual(r['build_id'], 'nightly-77-3')

    def test_a_ready_payload_with_a_nonzero_exit_is_a_failure(self):
        self.assertEqual(N.result_from_output('web_app', 1, out(ready_report()), 124, '1')['status'], N.FAILED)

    def test_a_build_with_no_recorded_cost_has_an_unknown_cost(self):
        r = N.result_from_output('web_app', 1, out(ready_report(cost_usd=None)), 0, '1')
        self.assertFalse(r['cost_known'])
        self.assertIsNone(r['cost_usd'])
        self.assertIn('cost_usd=unknown', N.notice_line(r))

    def test_a_build_over_the_per_build_cap_fails(self):
        r = N.result_from_output('web_app', 1, out(ready_report(cost_usd='2.5')), 0, '1')
        self.assertEqual((r['status'], r['stage'], r['error_code']), (N.FAILED, 'per_build_cap', 'per_build_cap_exceeded'))

    def test_the_last_payload_line_wins_and_garbage_is_not_a_payload(self):
        self.assertEqual(N.parse_platform('NIGHTLY_BUILD {"a": 1}\nNIGHTLY_BUILD {"a": 2}')['a'], 2)
        self.assertIsNone(N.parse_platform('NIGHTLY_BUILD {not json'))

    def test_a_failure_becomes_an_incident_record_without_an_issue(self):
        calls = []
        fake = types.SimpleNamespace(
            config_from_env=lambda env: calls.append(('mode', env['OMNI_BUILD_INCIDENTS'])),
            build_record=lambda **kw: calls.append(('record', kw['error_code'])) or {'signature': 'abc'},
            send_issue=lambda *a, **k: self.fail('the self-test must not open an issue'))
        r = N.result_from_output('web_app', 1, out(ready_report(status='failed', error_code='x_y')), 1, '1')
        inc = N.record_incident(r, build_incidents=fake)
        self.assertEqual(inc, {'state': 'recorded', 'record': {'signature': 'abc'}})
        self.assertEqual(calls, [('mode', 'record'), ('record', 'x_y')])

    def test_a_failure_is_recorded_through_the_real_build_incidents_with_personal_data_scrubbed(self):
        r = N.result_from_output('web_app', 1, out(ready_report(
            status='failed', error_code='browser_unverified', message='BROWSER_UNVERIFIED for a@b.co',
            failure_taxonomy=[{'layer': 'browser', 'round_index': 1}])), 1, '1')
        inc = N.record_incident(r)                               # the real omni_prod.build_incidents (PR #585, on main)
        self.assertEqual(inc['state'], 'recorded')
        self.assertEqual((inc['record']['error_code'], inc['record']['gate'], inc['record']['issue']),
                         ('browser_unverified', 'browser', None))
        self.assertNotIn('a@b.co', json.dumps(inc['record']))

    def test_without_build_incidents_on_the_commit_it_says_so(self):
        import omni_prod
        from unittest import mock
        had = hasattr(omni_prod, 'build_incidents')
        saved = getattr(omni_prod, 'build_incidents', None)
        if had:
            del omni_prod.build_incidents                      # the import statement checks the package attribute first
        try:
            with fake_modules({'omni_prod.build_incidents': None}):       # None = the import fails
                inc = N.record_incident({'build_id': 'b', 'error_code': 'x', 'message': 'm'})
        finally:
            if had:
                omni_prod.build_incidents = saved
        self.assertEqual(inc['state'], 'not_recorded')
        self.assertIn('#585', inc['reason'])


class Cli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = Path(self._tmp.name)
        (self.state / 'today.json').write_text(json.dumps(
            {'date': DAY.isoformat(), 'kinds': ['web_app', 'website:landing'], 'not_today': ['x'], 'unsupported': {'game': 'r'}}))
        (self.state / 'builds.json').write_text('[]')
        (self.state / 'ledger.json').write_text('[]')
        (self.state / 'smoke.json').write_text(json.dumps([{'name': 'x', 'ok': True, 'mark': '\u2713', 'reason': 'r'}]))

    def run_cli(self, *args):
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            rc = N.main([*args, '--state', str(self.state)], env={})
        finally:
            sys.stdout = old
        return rc, buf.getvalue()

    def record(self, i, text, rc=0):
        f = self.state / f'{i}.out'
        f.write_text(text)
        return self.run_cli('record', '--kind', 'web_app', '--index', str(i), '--output', str(f), '--rc', str(rc), '--run-id', '9')

    def test_the_gate_stops_at_the_cap_loudly_and_finish_fails(self):
        (self.state / 'ledger.json').write_text(json.dumps([{'date': DAY.isoformat(), 'builds': [{'cost_usd': '1.5'}]}]))
        rc, text = self.run_cli('gate')
        self.assertEqual(rc, 3)
        self.assertIn('::error title=selftest daily cap::', text)
        rc, text = self.run_cli('finish')
        self.assertEqual(rc, 1)
        self.assertIn('daily cap', text)

    def test_a_second_build_after_a_two_dollar_build_stops_with_the_reason_and_is_not_a_failure(self):
        (self.state / 'builds.json').write_text(json.dumps([{'cost_usd': '2'}]))
        rc, text = self.run_cli('gate')
        self.assertEqual(rc, 4)
        self.assertIn('::notice title=selftest budget::', text)
        self.assertIn('the cap is $3', text)
        self.assertTrue((self.state / 'budget_stop.txt').exists())
        self.assertFalse((self.state / 'cap_reached.txt').exists())

    def test_a_one_dollar_build_is_followed_by_a_second_build_and_a_one_fifty_remainder_stops_the_night(self):
        (self.state / 'builds.json').write_text(json.dumps([{'cost_usd': '1'}]))
        self.assertEqual(self.run_cli('gate')[0], 0)                # $1 spent, $2 left: the second build may start
        (self.state / 'builds.json').write_text(json.dumps([{'cost_usd': '1'}, {'cost_usd': '0.5'}]))
        rc, text = self.run_cli('gate')
        self.assertEqual(rc, 4)                                     # $1.50 spent, $1.50 left < the $2 per-build cap
        self.assertIn('1.5 charged today', text)

    def test_a_one_dollar_build_leaves_room_for_a_second_one_and_a_dollar_fifty_remainder_does_not(self):
        N.check_cap(Decimal('1'))                                   # $1 spent, $2 left = the per-build cap: the next build starts
        with self.assertRaisesRegex(N.DailyCapReached, 'the cap is \\$3'):
            N.check_cap(Decimal('1.5'))                             # $1.50 spent, $1.50 left < the $2 cap: stop, with the reason

    def test_the_gate_passes_under_the_cap(self):
        self.assertEqual(self.run_cli('gate')[0], 0)

    def test_this_runs_own_builds_count_toward_the_cap(self):
        (self.state / 'builds.json').write_text(json.dumps([{'cost_usd': '0.5'}, {'cost_usd': None}]))
        self.assertEqual(self.run_cli('gate')[0], 4)           # 0.5 + 2 (unknown) = 2.5, +2 does not fit under 3

    def test_a_failed_build_fails_the_run(self):
        self.record(1, out(ready_report()))
        rc, text = self.record(2, out(ready_report(status='failed', error_code='boom')), rc=1)
        self.assertIn('::error title=selftest build::', text)
        rc, text = self.run_cli('finish')
        self.assertEqual(rc, 1)
        self.assertIn('1 failed', text)
        self.assertIn('::warning title=selftest unsupported::game', text)
        result = json.loads((self.state / 'result.json').read_text())
        self.assertEqual([b['status'] for b in result['builds']], ['ready', 'failed'])

    def test_all_ready_passes(self):
        self.record(1, out(ready_report()))
        self.record(2, out(ready_report()))
        rc, text = self.run_cli('finish')
        self.assertEqual(rc, 0)
        self.assertIn('2 ready, 0 failed', text)

    def test_a_missing_result_fails_the_run(self):
        self.record(1, out(ready_report()))
        rc, text = self.run_cli('finish')
        self.assertEqual(rc, 1)
        self.assertIn('left no result', text)

    def test_result_json_is_written_after_every_build(self):
        self.record(1, out(ready_report()))
        self.assertEqual(len(json.loads((self.state / 'result.json').read_text())['builds']), 1)

    def test_an_unknown_command_is_refused(self):
        self.assertEqual(self.run_cli('frobnicate')[0], 2)


class Workflow(unittest.TestCase):
    wf = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
    on = wf.get('on') or wf.get(True)

    def test_a_nightly_schedule_off_the_hour_and_outside_the_pacific_morning(self):
        cron = self.on['schedule'][0]['cron'].split()
        minute, hour = int(cron[0]), int(cron[1])
        self.assertNotIn(minute, (0, 30))
        for offset in (-7, -8):                                   # Pacific daylight / standard time
            self.assertNotIn((hour + offset) % 24, (6, 7, 8), f'UTC hour {hour} is morning in Pacific')
        self.assertIn('nightly_selftest', self.on['workflow_dispatch']['inputs'])

    def test_the_nightly_job_has_the_step_the_tests_look_for(self):
        names = [s.get('name') for s in self.wf['jobs']['nightly-selftest']['steps']]
        self.assertIn(NIGHTLY_STEP, names)

    def test_the_loop_checks_the_cap_before_each_build_and_fails_the_job(self):
        script = next(s['run'] for s in self.wf['jobs']['nightly-selftest']['steps'] if s.get('name') == NIGHTLY_STEP)
        self.assertLess(script.index(' gate '), script.index('"$BUILD" --kind'))
        self.assertLess(script.index(' smoke-record '), script.index(' gate '))        # the free checks run before any build
        self.assertRegex(script, r'exit \$overall')
        self.assertIn(' finish ', script)

    def test_the_single_prompt_rehearsal_does_not_run_on_a_schedule(self):
        self.assertIn("inputs.nightly_selftest == ''", self.wf['jobs']['rehearsal']['if'])
        self.assertIn('workflow_dispatch', self.wf['jobs']['rehearsal']['if'])

    def test_the_artifact_name_is_unique_per_run_attempt(self):
        up = [s for s in self.wf['jobs']['nightly-selftest']['steps'] if str(s.get('uses', '')).startswith('actions/upload-artifact')]
        self.assertEqual(len(up), 1)
        name = up[0]['with']['name']
        self.assertTrue(name.startswith(N.ARTIFACT + '-'))
        self.assertIn('github.run_id', name)
        self.assertIn('github.run_attempt', name)

    def test_the_nightly_job_never_checks_out_into_the_workers_persisted_workspace(self):
        steps = self.wf['jobs']['nightly-selftest']['steps']
        checkout = next(s for s in steps if str(s.get('uses', '')).startswith('actions/checkout'))
        self.assertEqual(checkout['with']['path'], 'selftest-src')
        script = next(s['run'] for s in steps if s.get('name') == NIGHTLY_STEP)
        self.assertIn('cd "$SRC"', script)
        self.assertNotIn('GITHUB_WORKSPACE:/w', script)
        self.assertIn('/home/omni/actions-runner/_work/desktop-tutorial/desktop-tutorial/infra/worker-host', script)

    def test_the_cap_numbers_are_in_one_place(self):
        script = WORKFLOW.read_text(encoding='utf-8')
        self.assertIsNone(re.search(r'OMNI_EXTERNAL_BUDGET_USD=\d', script.split('nightly-selftest:')[1].split('  rehearsal:')[0]))


class OwnerToken(unittest.TestCase):
    """The lock: the REAL IdentityService with the in-memory repository, the REAL pricing.OWNER_ACCOUNT_ID."""
    def setUp(self):
        from omni_prod.identity_lifecycle import IdentityAccount, IdentityService, MemoryIdentityRepository
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        self.owner = OWNER_ACCOUNT_ID
        self.now = [datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)]
        self.repo = MemoryIdentityRepository()
        for uid, email in ((self.owner, 'owner@example.com'), ('usr_other', 'other@example.com')):
            self.repo.create_account(IdentityAccount(uid, email, 'h', 's', self.now[0].isoformat(), 'ACTIVE'))
        self.identity = IdentityService(token_secret='k' * 40, repository=self.repo, now_fn=lambda: self.now[0])

    def test_any_other_account_id_is_refused(self):
        with self.assertRaises(N.SelftestError):
            N.owner_token(self.identity, 'usr_other')
        self.assertEqual(self.repo._sessions, {})                  # and nothing was written

    def test_the_owner_token_signs_in_as_the_owner(self):
        token = N.owner_token(self.identity)
        self.assertEqual(self.identity.authenticate(token).id, self.owner)

    def test_the_token_expires_within_the_hour(self):
        from omni_prod.auth import verify_token
        token = N.owner_token(self.identity)
        claims = verify_token(token, secret='k' * 40, now=int(self.now[0].timestamp()))
        self.assertLessEqual(claims.exp - int(self.now[0].timestamp()), 3600)
        self.now[0] += timedelta(seconds=3601)
        with self.assertRaises(PermissionError):
            self.identity.authenticate(token)

    def test_the_session_carries_the_purpose_for_the_audit(self):
        from omni_prod.auth import verify_token
        token = N.owner_token(self.identity)
        sid = verify_token(token, secret='k' * 40, now=int(self.now[0].timestamp())).session_id
        self.assertTrue(sid.startswith('ses_nightly_selftest_'))
        self.assertEqual(self.repo.session_by_id(sid).user_id, self.owner)

    def test_the_identity_service_refuses_a_longer_session_or_a_missing_account(self):
        with self.assertRaises(ValueError):
            self.identity.issue_purpose_session(self.owner, purpose='nightly_selftest', ttl_seconds=3601)
        with self.assertRaises(ValueError):
            self.identity.issue_purpose_session(self.owner, purpose='Bad Purpose', ttl_seconds=60)
        with self.assertRaises(PermissionError):
            self.identity.issue_purpose_session('usr_nobody', purpose='nightly_selftest', ttl_seconds=60)

    def test_without_the_durable_store_it_raises(self):
        with self.assertRaises(N.SelftestError):
            N.owner_token(object())

    def test_a_normal_login_session_is_unchanged(self):
        from omni_prod.auth import verify_token
        token = self.identity._issue_session(self.owner)
        claims = verify_token(token, secret='k' * 40, now=int(self.now[0].timestamp()))
        self.assertTrue(claims.session_id.startswith('ses_') and 'nightly' not in claims.session_id)
        self.assertEqual(claims.exp - int(self.now[0].timestamp()), 7 * 24 * 3600)


class PlatformBuild(unittest.TestCase):
    def run_build(self, *, build_status='ready', base='https://app.example', cost='0.9', statuses=None, create_status=200):
        calls, clock = [], [0.0]
        ident = types.SimpleNamespace(issue_purpose_session=lambda uid, purpose, ttl_seconds: calls.append(('issue', uid, purpose, ttl_seconds)) or 'TOKEN',
                                      logout=lambda t: calls.append(('logout', t)))
        seq = list(statuses or [build_status])

        def api(method, path, body=None, token=None):
            calls.append((method, path, token))
            if method == 'POST':
                return create_status, {'id': 'prj_9'}
            return 200, {'status': seq.pop(0) if len(seq) > 1 else seq[0], 'error_code': 'boom' if build_status != 'ready' else None,
                         'error_message': 'bad', 'result_version_id': 'ver_1', 'evidence': {'failure_taxonomy': []}}

        def sleep(seconds):
            clock[0] += seconds
        result = N.run_platform_build(
            'web_app', {'request': 'בקשה', 'answers': {'login': 'none'}}, day=DAY, base_url=base, identity=ident, api=api,
            discover=lambda t, p, r, a: calls.append(('discover', a)) or (3, {}),
            approve_spec=lambda t, p: 3, plan_approve=lambda t, p, rev, r: calls.append(('plan', rev)) or {'plan': 'c1', 'approval': 'a1'},
            start_build=lambda t, p, r, approved: calls.append(('build', approved['approval'])) or 'bld_9',
            reservation=lambda b: {'settled': cost, 'actual': None}, clock=lambda: clock[0], sleep=sleep, wait_seconds=100, poll_seconds=10)
        return result, calls

    def test_a_ready_build_on_the_owner_account_through_the_routes(self):
        r, calls = self.run_build()
        self.assertEqual((r['status'], r['project_id'], r['build_id'], r['cost_usd'], r['link']),
                         (N.READY, 'prj_9', 'bld_9', '0.9', 'https://app.example'))
        self.assertEqual(r['project_title'], 'בדיקה לילית – 29.11')
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        self.assertIn(('issue', OWNER_ACCOUNT_ID, 'nightly_selftest', 3600), calls)
        self.assertIn(('discover', {'login': 'none'}), calls)
        self.assertEqual(calls[-1], ('logout', 'TOKEN'))            # revoked at the end

    def test_the_token_is_never_in_the_payload_the_container_prints(self):
        r, _ = self.run_build()
        self.assertNotIn('TOKEN', json.dumps(r))

    def test_no_link_means_no_token_and_no_build(self):
        with self.assertRaises(N.SelftestError):
            self.run_build(base='')

    def test_a_failed_build_is_failed_and_the_session_is_still_revoked(self):
        r, calls = self.run_build(build_status='failed')
        self.assertEqual((r['status'], r['error_code']), (N.FAILED, 'boom'))
        self.assertEqual(calls[-1], ('logout', 'TOKEN'))

    def test_a_build_that_never_finishes_is_a_failure_not_a_pass(self):
        r, _ = self.run_build(statuses=['running'])
        self.assertEqual((r['status'], r['error_code']), (N.FAILED, 'build_wait_timeout'))

    def test_a_cost_not_recorded_stays_unknown(self):
        r, _ = self.run_build(cost=None)
        self.assertIsNone(r['cost_usd'])

    def test_a_project_that_cannot_be_created_fails_at_no_cost_and_revokes(self):
        r, calls = self.run_build(create_status=500)
        self.assertEqual((r['status'], r['step'], r['cost_usd'], r['project_id']), (N.FAILED, 'create_project', '0', None))
        self.assertEqual(calls[-1], ('logout', 'TOKEN'))


class Smoke(unittest.TestCase):
    def probe(self, **over):
        from omni_prod import nightly_smoke as S
        numbered = {'messages': [{'role': 'user', 'content': 'x'}, {'role': 'assistant', 'content': '1. אתר\n2. אפליקציה'}]}

        def api(method, path, body=None, token=None):
            if path == '/api/v28/me':
                return 200, {'id': 'usr_o'}
            if path.endswith('/conversation?lang=he'):
                return 200, numbered
            if path == '/api/v28/projects':
                return 200, {'projects': [{'id': 'prj_s', 'title': 't'}]}
            if path.endswith('/builds/latest'):
                return 200, {'build': {'build_id': 'bld_1', 'status': 'ready'}}
            if path.endswith('/builds/bld_1'):
                return 200, {'status': 'ready', 'result_version_id': 'ver_1'}
            return 404, {}
        base = dict(token='T', owner_id='usr_o', api=api, get_page=lambda p: (200, '<title>148AI</title>'),
                    smoke_project=lambda: 'prj_s', build_workers=lambda: 1, sandbox_health='200',
                    launch_preview=lambda p, v: ({'status': 'RUNNING', 'preview_url': 'https://x'}, None),
                    sql=lambda q: [(0,)], founder_guards=lambda: [])
        base.update(over)
        return S, S.Probe(**base)

    def test_all_six_checks_pass_with_one_mark_and_a_hebrew_reason_each(self):
        S, p = self.probe()
        results = S.run_checks(p)
        self.assertEqual(len(results), 6)
        for r in results:
            self.assertIs(r['ok'], True, r)
            self.assertEqual(r['mark'], S.OK)
            self.assertTrue(re.search('[א-ת]', r['reason']))

    def test_a_reply_that_is_not_a_numbered_list_fails_with_the_reason(self):
        S, p = self.probe()
        inner = p.api
        p.api = lambda m, path, b=None, t=None: (200, {'messages': [{'role': 'assistant', 'content': 'שלום'}]}) if 'conversation' in path else inner(m, path, b, t)
        r = {x['name']: x for x in S.run_checks(p)}['שיחה עם רשימה ממוספרת']
        self.assertIs(r['ok'], False)
        self.assertIn('ממוספרת', r['reason'])

    def test_a_preview_that_does_not_open_fails_and_no_build_yet_is_not_a_pass(self):
        S, p = self.probe(launch_preview=lambda a, b: (None, 'preview did not settle'))
        r = {x['name']: x for x in S.run_checks(p)}['לשונית התצוגה של הבנייה האחרונה']
        self.assertIs(r['ok'], False)
        S, p = self.probe()
        inner = p.api
        p.api = lambda m, path, b=None, t=None: (200, {'build': None}) if path.endswith('/builds/latest') else inner(m, path, b, t)
        r = {x['name']: x for x in S.run_checks(p)}['לשונית התצוגה של הבנייה האחרונה']
        self.assertIsNone(r['ok'])
        self.assertEqual(r['mark'], S.SKIP)

    def test_a_dead_worker_or_sandbox_fails(self):
        S, p = self.probe(build_workers=lambda: 0)
        self.assertIs({x['name']: x for x in S.run_checks(p)}['בריאות עובד הבנייה וסביבת המשחקים']['ok'], False)
        S, p = self.probe(sandbox_health='down')
        self.assertIs({x['name']: x for x in S.run_checks(p)}['בריאות עובד הבנייה וסביבת המשחקים']['ok'], False)

    def test_a_money_guard_failure_names_the_problem(self):
        S, p = self.probe(founder_guards=lambda: ['פטור המייסד חל על חשבון נוסף'])
        r = {x['name']: x for x in S.run_checks(p)}['בקרות כסף וחשבונות']
        self.assertIs(r['ok'], False)
        self.assertIn('פטור המייסד', r['reason'])
        S, p = self.probe(sql=lambda q: [(2,)])
        self.assertIs({x['name']: x for x in S.run_checks(p)}['בקרות כסף וחשבונות']['ok'], False)

    def test_a_check_that_raises_is_a_failure_not_silence(self):
        S, p = self.probe(build_workers=lambda: 1 / 0)
        r = {x['name']: x for x in S.run_checks(p)}['בריאות עובד הבנייה וסביבת המשחקים']
        self.assertIs(r['ok'], False)
        self.assertIn('ZeroDivisionError', r['reason'])

    def test_notice_lines_are_errors_for_failures_and_notices_otherwise(self):
        S, p = self.probe(build_workers=lambda: 0)
        lines = S.notice_lines(S.run_checks(p))
        self.assertEqual(sum(l.startswith('::error title=smoke ' + S.FAIL) for l in lines), 1)
        self.assertEqual(sum(l.startswith('::notice title=smoke ' + S.OK) for l in lines), 5)


class Summary(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = Path(self._tmp.name)
        (self.state / 'today.json').write_text(json.dumps({'date': DAY.isoformat(), 'kinds': ['web_app', 'game'], 'not_today': ['x'], 'unsupported': {}}))
        (self.state / 'ledger.json').write_text('[]')
        (self.state / 'builds.json').write_text('[]')

    def run_cli(self, *args):
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            rc = N.main([*args, '--state', str(self.state)], env={})
        finally:
            sys.stdout = old
        return rc, buf.getvalue()

    def test_smoke_record_writes_one_line_per_check_and_a_dead_container_is_one_failed_line(self):
        f = self.state / 's.out'
        f.write_text('NIGHTLY_SMOKE ' + json.dumps([{'name': 'a', 'ok': True, 'mark': '\u2713', 'reason': 'טוב'},
                                                    {'name': 'b', 'ok': False, 'mark': '\u2717', 'reason': 'רע'}], ensure_ascii=False))
        rc, text = self.run_cli('smoke-record', '--output', str(f), '--rc', '0')
        self.assertIn('::notice title=smoke \u2713 a::', text)
        self.assertIn('::error title=smoke \u2717 b::', text)
        f.write_text('Traceback...')
        rc, text = self.run_cli('smoke-record', '--output', str(f), '--rc', '1')
        self.assertIn('::error title=smoke', text)
        self.assertEqual(json.loads((self.state / 'smoke.json').read_text())[0]['ok'], False)

    def test_the_summary_file_has_the_smoke_the_budget_and_every_build_with_title_status_cost_and_link(self):
        (self.state / 'smoke.json').write_text(json.dumps([{'name': 'a', 'ok': True, 'mark': '\u2713', 'reason': 'r'}]))
        for i, kind in ((1, 'web_app'), (2, 'game')):
            f = self.state / f'{i}.out'
            f.write_text(out(ready_report(kind=kind, cost_usd='1.0', build_id=f'bld_{i}')))
            self.run_cli('record', '--kind', kind, '--index', str(i), '--output', str(f), '--rc', '0', '--run-id', '9')
        self.run_cli('finish')
        result = json.loads((self.state / 'result.json').read_text())
        self.assertEqual(result['schema'], 'omni_prod.nightly_selftest_result/2')
        self.assertTrue(result['ok'])
        self.assertEqual(result['smoke'][0]['name'], 'a')
        self.assertEqual(result['budget']['remaining_usd'], '1.0')
        for b in result['builds']:
            for key in ('kind', 'project_title', 'status', 'cost_usd', 'link'):
                self.assertIn(key, b)

    def test_a_failed_smoke_check_fails_the_run_and_missing_smoke_does_too(self):
        (self.state / 'smoke.json').write_text(json.dumps([{'name': 'a', 'ok': False, 'mark': '\u2717', 'reason': 'r'}]))
        for i, kind in ((1, 'web_app'), (2, 'game')):
            f = self.state / f'{i}.out'
            f.write_text(out(ready_report(kind=kind)))
            self.run_cli('record', '--kind', kind, '--index', str(i), '--output', str(f), '--rc', '0', '--run-id', '9')
        self.assertEqual(self.run_cli('finish')[0], 1)
        (self.state / 'smoke.json').unlink()
        self.assertEqual(self.run_cli('finish')[0], 1)

    def test_a_budget_stop_after_builds_ends_the_night_green_and_names_the_unrun_kind(self):
        (self.state / 'smoke.json').write_text(json.dumps([{'name': 'a', 'ok': True, 'mark': '\u2713', 'reason': 'r'}]))
        f = self.state / '1.out'
        f.write_text(out(ready_report(cost_usd='1.5')))
        self.run_cli('record', '--kind', 'web_app', '--index', '1', '--output', str(f), '--rc', '0', '--run-id', '9')
        self.assertEqual(self.run_cli('gate')[0], 4)
        rc, text = self.run_cli('finish')
        self.assertEqual(rc, 0)
        self.assertIn('title=selftest budget', text)
        self.assertIn('not run tonight: game', text)


if __name__ == '__main__':
    unittest.main()
