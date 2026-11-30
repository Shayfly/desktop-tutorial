"""The nightly self-test (the owner, 2026-11-29): which builds, how much may be spent, what a result says.

Nothing here spends money or calls a model. The brief test runs the REAL approved-brief path of the rehearsal
(rehearsal.approved_prompt) on every fixed brief; the status test uses the REAL rehearsal.ready. Mutations:
tests/negative_controls/nightly_selftest.json."""
import io
import json
import re
import sys
import tempfile
import types
import unittest
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from omni_prod import nightly_selftest as N
from omni_prod import rehearsal
from omni_prod.output_profile import PROFILES, UNSUPPORTED

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'golden-rehearsal.yml'
DAY = date(2026, 11, 29)


def ready_report(**kw):
    return {'build_id': 'rehearsal-1-1', 'outcome': 'ready', 'quality': {'passed': True},
            'release_policy': {'decision': 'READY'}, 'authorized_spend_usd': '0.8', 'model_calls': 20, 'seconds': 300, **kw}


def out(report):
    return 'noise\nREHEARSAL ' + json.dumps(report) + '\n::notice title=x::y\n'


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

    def test_the_three_dollar_cap_runs_one_build_a_night_and_rotates_through_every_kind(self):
        kinds = N.kinds()
        seen, order = set(), []
        for i in range(len(kinds)):                       # one build a night: every kind within len(kinds) nights
            today, later = N.select(date.fromordinal(DAY.toordinal() + i), kinds)
            self.assertEqual(len(today), 1)
            self.assertEqual(sorted(today + later), sorted(kinds))
            seen |= set(today)
            order += today
        self.assertEqual(seen, set(kinds))
        self.assertEqual(len(set(order)), len(kinds))     # no kind twice before every kind has run
        self.assertEqual(N.select(DAY, N.kinds()), N.select(DAY, N.kinds()))


class Cap(unittest.TestCase):
    def test_the_owners_numbers(self):
        self.assertEqual((N.DAILY_CAP_USD, N.PER_BUILD_CAP_USD, N.MAX_BUILDS_PER_RUN), (Decimal('3'), Decimal('2'), 1))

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

    def test_the_notice_carries_the_preview_url_when_the_report_has_one(self):
        r = N.result_from_output('web_app', 1, out(ready_report(preview_url='https://p.example/x')), 0, '77')
        self.assertIn('preview_url=https://p.example/x', N.notice_line(r))
        r = N.result_from_output('web_app', 1, out(ready_report(preview={'url': 'https://p.example/y'})), 0, '77')
        self.assertEqual(r['preview_url'], 'https://p.example/y')

    def test_a_ready_build_with_no_preview_url_says_so_and_is_not_given_a_made_up_one(self):
        r = N.result_from_output('web_app', 1, out(ready_report()), 0, '77')
        self.assertIsNone(r['preview_url'])
        self.assertIn('preview_url=none', N.notice_line(r))

    def test_a_preview_url_that_is_not_https_raises(self):
        with self.assertRaises(N.SelftestError):
            N.result_from_output('web_app', 1, out(ready_report(preview_url='javascript:alert(1)')), 0, '77')

    def test_a_failed_build_names_its_stage_code_cost_and_id(self):
        rep = ready_report(outcome='failed', error_code='browser_unverified', error='BROWSER_UNVERIFIED',
                           failure_taxonomy=[{'layer': 'static', 'round_index': 0}, {'layer': 'browser', 'round_index': 2}])
        r = N.result_from_output('website:business', 2, out(rep), 1, '77')
        self.assertEqual((r['status'], r['stage'], r['error_code'], r['build_id']),
                         (N.FAILED, 'browser', 'browser_unverified', 'rehearsal-1-1'))
        line = N.notice_line(r)
        self.assertTrue(line.startswith('::error title=selftest build::'))
        for part in ('kind=website:business', 'stage=browser', 'error_code=browser_unverified', 'cost_usd=0.8'):
            self.assertIn(part, line)

    def test_a_container_that_printed_no_report_is_a_failure(self):
        r = N.result_from_output('web_app', 3, 'Traceback...', 0, '77')
        self.assertEqual((r['status'], r['stage'], r['error_code']), (N.FAILED, 'no_report', 'no_report'))
        self.assertEqual(r['build_id'], 'rehearsal-77-3')

    def test_a_ready_report_with_a_nonzero_exit_is_a_failure(self):
        self.assertEqual(N.result_from_output('web_app', 1, out(ready_report()), 124, '1')['status'], N.FAILED)

    def test_a_report_the_release_policy_did_not_ready_is_a_failure(self):
        rep = ready_report(release_policy={'decision': 'BLOCK'})
        r = N.result_from_output('web_app', 1, out(rep), 0, '1')
        self.assertEqual((r['status'], r['stage']), (N.FAILED, 'release_policy'))

    def test_a_build_with_calls_and_no_spend_has_an_unknown_cost(self):
        r = N.result_from_output('web_app', 1, out(ready_report(authorized_spend_usd='0')), 0, '1')
        self.assertFalse(r['cost_known'])
        self.assertIsNone(r['cost_usd'])
        self.assertIn('cost_usd=unknown', N.notice_line(r))

    def test_a_build_over_the_per_build_cap_fails(self):
        r = N.result_from_output('web_app', 1, out(ready_report(authorized_spend_usd='2.5')), 0, '1')
        self.assertEqual((r['status'], r['stage'], r['error_code']), (N.FAILED, 'per_build_cap', 'per_build_cap_exceeded'))

    def test_the_last_report_line_wins_and_garbage_is_not_a_report(self):
        self.assertEqual(N.parse_report('REHEARSAL {"a": 1}\nREHEARSAL {"a": 2}')['a'], 2)
        self.assertIsNone(N.parse_report('REHEARSAL {not json'))

    def test_a_failure_becomes_an_incident_record_without_an_issue(self):
        calls = []
        fake = types.SimpleNamespace(
            config_from_env=lambda env: calls.append(('mode', env['OMNI_BUILD_INCIDENTS'])),
            build_record=lambda **kw: calls.append(('record', kw['error_code'])) or {'signature': 'abc'},
            send_issue=lambda *a, **k: self.fail('the self-test must not open an issue'))
        r = N.result_from_output('web_app', 1, out(ready_report(outcome='failed', error_code='x_y')), 1, '1')
        inc = N.record_incident(r, build_incidents=fake)
        self.assertEqual(inc, {'state': 'recorded', 'record': {'signature': 'abc'}})
        self.assertEqual(calls, [('mode', 'record'), ('record', 'x_y')])

    def test_a_failure_is_recorded_through_the_real_build_incidents_with_personal_data_scrubbed(self):
        r = N.result_from_output('web_app', 1, out(ready_report(
            outcome='failed', error_code='browser_unverified', error='BROWSER_UNVERIFIED for a@b.co',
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
            with mock.patch.dict(sys.modules, {'omni_prod.build_incidents': None}):       # None = the import fails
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

    def test_a_second_build_after_a_two_dollar_build_stops_loudly_with_the_cap_in_the_line(self):
        (self.state / 'builds.json').write_text(json.dumps([{'cost_usd': '2'}]))
        rc, text = self.run_cli('gate')
        self.assertEqual(rc, 3)
        self.assertIn('the cap is $3', text)

    def test_the_plan_is_one_build(self):
        self.assertEqual(len(N.select(DAY, N.kinds())[0]), 1)

    def test_the_gate_passes_under_the_cap(self):
        self.assertEqual(self.run_cli('gate')[0], 0)

    def test_this_runs_own_builds_count_toward_the_cap(self):
        (self.state / 'builds.json').write_text(json.dumps([{'cost_usd': '0.5'}, {'cost_usd': None}]))
        self.assertEqual(self.run_cli('gate')[0], 3)           # 0.5 + 2 (unknown) = 2.5, +2 does not fit under 3

    def test_a_failed_build_fails_the_run(self):
        self.record(1, out(ready_report()))
        rc, text = self.record(2, out(ready_report(outcome='failed', error_code='boom')), rc=1)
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

    def test_the_nightly_job_feeds_critical_path_freshness(self):
        from scripts.check_critical_path_freshness import STEPS
        filename, step = STEPS['Golden rehearsal']
        self.assertEqual(filename, WORKFLOW.name)
        names = [s.get('name') for s in self.wf['jobs']['nightly-selftest']['steps']]
        self.assertIn(step, names)

    def test_the_loop_checks_the_cap_before_each_build_and_fails_the_job(self):
        script = next(s['run'] for s in self.wf['jobs']['nightly-selftest']['steps'] if s.get('name') == 'Rehearse one build')
        self.assertLess(script.index(' gate '), script.index('docker compose run'))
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
        script = next(s['run'] for s in steps if s.get('name') == 'Rehearse one build')
        self.assertIn('cd "$SRC"', script)
        self.assertNotIn('GITHUB_WORKSPACE:/w', script)
        self.assertIn('/home/omni/actions-runner/_work/desktop-tutorial/desktop-tutorial/infra/worker-host', script)

    def test_the_cap_numbers_are_in_one_place(self):
        script = WORKFLOW.read_text(encoding='utf-8')
        self.assertIsNone(re.search(r'OMNI_EXTERNAL_BUDGET_USD=\d', script.split('nightly-selftest:')[1].split('  rehearsal:')[0]))


if __name__ == '__main__':
    unittest.main()
