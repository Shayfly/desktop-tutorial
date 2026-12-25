"""The schema-only step of tools/neon_preview_branches.py (--check-schema-only --apply), warehouse 110 acceptance 2: no
preview branch keeps customer rows. An old branch whose PR is open is REPLACED (deleted, created again schema-only, same
name); an old branch with no open PR is deleted; a young branch, a protected one and one of unknown age are never touched.
Found 2026-12-04: 16 of 76 parent-data previews belonged to open PRs. The test drives the real main(), plan(),
schema_only_plan() and create_schema_only(); only the network (_call, _call_json) and psql (_psql) are faked."""
import datetime as dt
import io
import os
import pathlib
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import neon_preview_branches as N  # noqa: E402

def ago(**kw):
    """Read at the moment of the test, not at import: the full suite runs for an hour after the collection."""
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(**kw)).strftime('%Y-%m-%dT%H:%M:%SZ')


UNSET = object()


def br(name, created=UNSET, **kw):
    created = ago(days=3) if created is UNSET else created
    return {'id': 'br-' + name.replace('/', '-'), 'name': name, 'created_at': created, 'init_source': 'parent-data', **kw}


def base():
    return [br('main', default=True, primary=True), br('preview/fix/open-pr'), br('preview/fix/fresh', ago(minutes=20)),
            br('preview/fix/fresh-open', ago(minutes=20)), br('preview/fix/closed-old'),
            br('preview/fix/protected', protected=True), br('preview/fix/clean', init_source='schema-only')]


WALL0 = 1_800_000_000.0     # the fake wall clock at the start of run()
HOOK = {}      # per-test knobs of run(): delete_seconds, delete_raises, op_http, created_init, calls


class FakeClock:
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


def timed_psql(uri, sql):
    HOOK['psql_calls'] = HOOK.get('psql_calls', 0) + 1
    HOOK['clock'].t += HOOK.get('psql_seconds', 0)
    return '0'


def run(branches=None, apply=True, create_statuses=(201,), open_refs=('fix/open-pr', 'fix/fresh-open'), op_statuses=('finished',),
        psql=None, pulls=None, boot_missing=False):
    """-> (rc, calls, output, clock). calls = ordered ('DELETE', id) / ('CREATE', name) / ('OP', id)."""
    branches = base() if branches is None else branches
    calls, clock = [], FakeClock()
    HOOK['clock'] = clock
    ops, creates = list(op_statuses), list(create_statuses)
    HOOK['calls_seen'] = calls

    def fake_call(base_url, method, path, token, accept='application/json'):
        if method == 'GET' and '/pulls' in path:
            if pulls is not None:
                return pulls(path)
            return 200, [{'head': {'ref': r}} for r in open_refs]
        if method == 'GET' and '/operations/' in path and HOOK.get('op_http'):
            calls.append(('OP', path.rsplit('/', 1)[1]))
            return HOOK['op_http'], None
        if method == 'GET' and '/operations/' in path:
            calls.append(('OP', path.rsplit('/', 1)[1]))
            clock.t += HOOK.get('http_seconds', 0)
            if HOOK.get('op_finish'):
                return 200, {'operation': {'id': 'op1', 'status': 'finished' if clock.t - HOOK['del_t'] >= HOOK['op_finish'] else 'running'}}
            return 200, {'operation': {'id': 'op1', 'status': ops.pop(0) if len(ops) > 1 else ops[0]}}
        if method == 'GET' and '/branches' in path:
            return 200, {'branches': branches}
        if method == 'DELETE' and HOOK.get('delete_raises') and HOOK['delete_raises'] in path:
            raise HOOK['delete_exc']
        if method == 'DELETE' and HOOK.get('delete_seconds'):
            clock.t += HOOK['delete_seconds']
        if method == 'DELETE':
            clock.t += HOOK.get('http_seconds', 0)
            HOOK['del_t'] = clock.t
            calls.append(('DELETE', path.rsplit('/', 1)[1]))
            return 200, {'operations': [{'id': 'op1'}]}
        raise AssertionError((method, path))

    def fake_json(base_url, method, path, token, body):
        assert method == 'POST' and path.endswith('/branches')
        calls.append(('CREATE', body['branch']['name']))
        clock.t += HOOK.get('http_seconds', 0)
        if HOOK.get('locked_tries') and calls.count(('CREATE', body['branch']['name'])) <= HOOK['locked_tries']:
            return 423, None
        if HOOK.get('created_init'):
            return 201, {'branch': {'name': body['branch']['name'], 'init_source': HOOK['created_init']},
                         'connection_uris': [{'connection_uri': 'postgres://u@h/db'}]}
        status = creates.pop(0) if len(creates) > 1 else creates[0]
        if status != 201:
            return status, None
        return 201, {'branch': {'name': body['branch']['name'], 'init_source': body['branch']['init_source']},
                     'connection_uris': [{'connection_uri': 'postgres://u@h/db'}]}

    argv = ['--project', 'p', '--repo', 'o/r', '--check-schema-only'] + (['--apply'] if apply else [])
    out = io.StringIO()
    with mock.patch.object(N, '_call', fake_call), mock.patch.object(N, '_call_json', fake_json), \
            mock.patch.object(N, '_psql', psql or timed_psql), \
            mock.patch.object(N, '_clock', clock.now), mock.patch.object(N, '_sleep', clock.sleep), \
            mock.patch.object(N, '_wall', lambda: WALL0 + clock.t), \
            mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't', N.JOB_START_ENV: str(WALL0 - HOOK.get('before', 0))}), \
            redirect_stdout(out):
        if boot_missing:
            with mock.patch('pathlib.Path.read_text', side_effect=FileNotFoundError('bootstrap')):
                rc = N.main(argv)
        else:
            rc = N.main(argv)
    return rc, calls, out.getvalue(), clock


class SchemaOnlyApply(unittest.TestCase):
    def test_an_old_open_pr_branch_is_replaced_not_kept(self):
        rc, calls, _, _c = run()
        self.assertIn(('DELETE', 'br-preview-fix-open-pr'), calls)
        self.assertIn(('CREATE', 'preview/fix/open-pr'), calls)
        self.assertLess(calls.index(('DELETE', 'br-preview-fix-open-pr')), calls.index(('CREATE', 'preview/fix/open-pr')))
        self.assertEqual(rc, 0)

    def test_an_old_closed_branch_is_deleted_and_not_created_again(self):
        _, calls, _, _c = run()
        self.assertIn(('DELETE', 'br-preview-fix-closed-old'), calls)
        self.assertNotIn(('CREATE', 'preview/fix/closed-old'), calls)

    def test_a_branch_younger_than_an_hour_is_kept_with_its_own_warning(self):
        rc, calls, out, _c = run()
        for name in ('fresh', 'fresh-open'):
            self.assertNotIn(('DELETE', f'br-preview-fix-{name}'), calls)
        self.assertIn('::warning title=customer data in preview kept::preview/fix/fresh (younger than the minimum age; '
                      'replaced or deleted by a later run)', out)
        self.assertEqual(rc, 0)

    def test_a_protected_branch_is_untouched_and_its_warning_does_not_promise_a_deletion(self):
        _, calls, out, _c = run()
        self.assertFalse([c for c in calls if 'protected' in c[1]])
        line = [l for l in out.splitlines() if 'preview/fix/protected' in l]
        self.assertEqual(len(line), 1)
        self.assertIn('protected, default or primary; never touched', line[0])
        self.assertNotIn('later run', line[0])

    def test_main_and_a_schema_only_branch_are_untouched(self):
        _, calls, _, _c = run()
        for keep in ('br-main', 'br-preview-fix-clean'):
            self.assertNotIn(('DELETE', keep), calls)

    def test_a_create_failure_after_the_delete_is_an_error_naming_the_ref_and_is_not_retried(self):
        rc, calls, out, _c = run(create_statuses=(500,))
        self.assertEqual(rc, 1)
        self.assertEqual([c for c in calls if c == ('CREATE', 'preview/fix/open-pr')].__len__(), 1)
        self.assertRegex(out, r'::error title=customer data in preview::preview/fix/open-pr \(ref fix/open-pr\): '
                              r'DELETED but not created again')

    def test_a_dry_run_changes_nothing_and_is_red_for_every_branch_that_holds_data(self):
        rc, calls, out, _c = run(apply=False)
        self.assertEqual((rc, calls), (1, []))
        for name in ('open-pr', 'fresh', 'fresh-open', 'closed-old'):
            self.assertIn(f'::error title=customer data in preview::preview/fix/{name} holds a copy', out)
        self.assertNotIn('preview/fix/protected holds', out)           # a protected branch is not a finding
        self.assertIn('4 preview branches hold production data', out)
        self.assertIn('--apply: would be replaced by a schema-only branch', out)
        self.assertIn('--apply: would be deleted', out)


class UnknownAge(unittest.TestCase):
    def test_a_missing_none_garbage_or_naive_created_at_never_crashes_and_is_never_touched(self):
        for bad in (None, 'garbage', '2026-11-01T00:00:00', 12345, ''):
            for apply in (False, True):
                b = br('preview/fix/odd', created=bad)
                if bad is None:
                    del b['created_at']
                rc, calls, out, _c = run([br('main', default=True, primary=True), b], apply=apply, open_refs=())
                self.assertEqual(calls, [], bad)
                self.assertIn('::error title=customer data in preview::preview/fix/odd has no readable created_at', out)
                self.assertEqual(rc, 1)

    def test_an_unknown_age_branch_is_kept_even_with_a_zero_minimum_age(self):
        d, r, k = N.schema_only_plan([br('preview/x', created='nonsense')], set(), min_age_hours=0, now=dt.datetime.now(dt.timezone.utc))
        self.assertEqual((d, r, [why for _, why in k]), ([], [], ['age unknown']))

    def test_a_protected_branch_with_an_unreadable_date_is_protected(self):
        _, _, k = N.schema_only_plan([br('preview/p', created='nonsense', protected=True)], set(), min_age_hours=1, now=dt.datetime.now(dt.timezone.utc))
        self.assertEqual([why for _, why in k], ['protected'])


class Waiting(unittest.TestCase):
    """S-A: Neon deletes asynchronously; the create must wait for the DELETE's operations and retry only HTTP 423."""

    def test_the_create_waits_until_the_delete_operation_is_finished(self):
        rc, calls, _, clock = run(op_statuses=('running', 'running', 'finished'))
        self.assertEqual(rc, 0)
        self.assertEqual([c for c in calls if c[0] == 'OP'], [('OP', 'op1')] * 3)
        self.assertLess(max(i for i, c in enumerate(calls) if c[0] == 'OP'), calls.index(('CREATE', 'preview/fix/open-pr')))
        self.assertEqual(clock.sleeps[:2], [N.OPERATION_POLL_SECONDS] * 2)

    def test_an_operation_that_never_finishes_fails_after_the_bound_naming_the_ref(self):
        rc, calls, out, clock = run(op_statuses=('running',))
        self.assertEqual(rc, 1)
        self.assertNotIn(('CREATE', 'preview/fix/open-pr'), calls)
        self.assertLessEqual(clock.t, N.OPERATION_WAIT_SECONDS)
        self.assertRegex(out, r'::error title=customer data in preview::preview/fix/open-pr \(ref fix/open-pr\): DELETED but not '
                              r'created again.*still .running. after 120 s')

    def test_an_operation_that_failed_fails_at_once(self):
        rc, calls, out, clock = run(op_statuses=('failed',))
        self.assertEqual(rc, 1)
        self.assertNotIn(('CREATE', 'preview/fix/open-pr'), calls)
        self.assertEqual(clock.sleeps, [])
        self.assertIn("ended 'failed'", out)

    def test_a_423_is_retried_with_the_backoff_and_then_succeeds(self):
        rc, calls, _, clock = run(create_statuses=(423, 201))
        self.assertEqual(rc, 0)
        self.assertEqual([c for c in calls if c[0] == 'CREATE'].__len__(), 2)
        self.assertEqual(clock.sleeps, [2])

    def test_a_423_forever_fails_loudly_after_the_last_backoff_with_the_ref(self):
        rc, calls, out, clock = run(create_statuses=(423,))
        self.assertEqual(rc, 1)
        self.assertEqual(len([c for c in calls if c[0] == 'CREATE']), 5)
        self.assertEqual(clock.sleeps, [2, 4, 8, 16])
        self.assertIn('(ref fix/open-pr): DELETED but not created again while creating', out)

    def test_any_other_status_is_not_retried(self):
        for status in (400, 404, 409, 500, 502):
            rc, calls, _, clock = run(create_statuses=(status,))
            self.assertEqual((rc, len([c for c in calls if c[0] == 'CREATE']), clock.sleeps), (1, 1, []), status)


class FailureAfterTheDelete(unittest.TestCase):
    """S-B: after the delete nothing may hide the ref; the run stops at the first failed replace."""

    def test_a_timeout_in_the_bootstrap_names_the_ref_and_the_type_and_says_the_branch_exists(self):
        def boom(uri, sql):
            if 'schema_migrations' in sql:
                return '0'
            raise TimeoutError('slow')
        rc, _, out, _c = run(psql=boom)
        self.assertEqual(rc, 1)
        self.assertIn('(ref fix/open-pr)', out)
        self.assertIn('TimeoutError: slow', out)
        self.assertIn('WAS created but its bootstrap failed', out)

    def test_a_missing_bootstrap_file_fails_before_the_delete(self):
        rc, calls, out, _ = run(boot_missing=True)
        self.assertEqual(rc, 1)
        self.assertNotIn(('DELETE', 'br-preview-fix-open-pr'), calls)
        self.assertIn('(ref fix/open-pr): not deleted: the bootstrap file is unreadable (FileNotFoundError', out)

    def test_psql_missing_after_the_delete_is_reported_with_its_type(self):
        def nopsql(uri, sql):
            raise FileNotFoundError('psql')
        rc, _, out, _c = run(psql=nopsql)
        self.assertEqual(rc, 1)
        self.assertIn('FileNotFoundError: psql', out)

    def test_the_run_stops_at_the_first_failed_replace(self):
        bs = base() + [br('preview/fix/open-two')]
        rc, calls, out, _ = run(bs, create_statuses=(500,), open_refs=('fix/open-pr', 'fix/open-two'))
        self.assertEqual(rc, 1)
        self.assertEqual(len([c for c in calls if c[0] == 'CREATE']), 1)
        self.assertIn('stopped; not replaced: preview/fix/open-two', out)


class FailedDelete(unittest.TestCase):
    def test_a_replace_whose_delete_failed_never_creates(self):

        branches = base()
        calls = []
        out = io.StringIO()

        def fake_call(base_url, method, path, token, accept='application/json'):
            if method == 'GET' and '/pulls' in path:
                return 200, [{'head': {'ref': 'fix/open-pr'}}]
            if method == 'GET':
                return 200, {'branches': branches}
            calls.append((method, path))
            return (500, None) if 'open-pr' in path else (200, {})
        created = []
        with mock.patch.object(N, '_call', fake_call), \
                mock.patch.object(N, '_call_json', lambda *a: created.append(a) or (201, {})), \
                mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}), redirect_stdout(out):
            rc = N.main(['--project', 'p', '--repo', 'o/r', '--check-schema-only', '--apply'])
        self.assertEqual((rc, created), (1, []))
        self.assertIn('(ref fix/open-pr): not deleted: HTTP 500', out.getvalue())


class OpenPrPagination(unittest.TestCase):
    """S-C: open_pr_refs reads every page and fails closed."""

    def pages(self, table):
        def fake(path):
            page = int(path.rsplit('page=', 1)[1])
            return table[page]
        return fake

    def test_a_pr_that_is_only_on_page_two_protects_its_branch(self):
        page1 = [{'head': {'ref': f'x/{i}'}} for i in range(100)]
        page2 = [{'head': {'ref': 'fix/open-pr'}}]
        rc, calls, _, _c = run(pulls=self.pages({1: (200, page1), 2: (200, page2)}), open_refs=())
        self.assertIn(('CREATE', 'preview/fix/open-pr'), calls)       # replaced, not deleted as "closed"
        self.assertIn(('DELETE', 'br-preview-fix-open-pr'), calls)
        self.assertEqual(len([c for c in calls if c[0] == 'DELETE']), 2)    # open-pr and closed-old
        self.assertEqual(rc, 0)

    def test_an_error_on_page_two_fails_and_deletes_nothing(self):
        page1 = [{'head': {'ref': f'x/{i}'}} for i in range(100)]
        with self.assertRaises(SystemExit) as cm:
            run(pulls=self.pages({1: (200, page1), 2: (502, None)}))
        self.assertIn('HTTP 502', str(cm.exception))

    def test_a_200_that_is_not_a_list_fails(self):
        for body in ({'message': 'x'}, None, 'oops'):
            with self.assertRaises(SystemExit) as cm:
                run(pulls=lambda path, body=body: (200, body))
            self.assertIn('is not a list', str(cm.exception))


class Hooked(unittest.TestCase):
    def setUp(self):
        HOOK.clear()
        self.addCleanup(HOOK.clear)


class TotalDeadline(Hooked):
    """S-1 / S-1': the job has timeout-minutes: 20 (JOB_TIMEOUT_SECONDS). A replacement starts only if the time already spent in
    the JOB (JOB_STARTED_AT, set by the first step) plus the longest one replacement can take, MAX_ONE_REPLACEMENT_SECONDS,
    still fits; the branches left are named."""

    def sixteen(self):
        bs = [br('main', default=True, primary=True)] + [br(f'preview/pr/{i:02d}') for i in range(16)]
        return bs, tuple(f'pr/{i:02d}' for i in range(16))

    def test_sixteen_slow_replacements_stop_inside_the_job_limit_and_name_every_branch_left(self):
        bs, refs = self.sixteen()
        HOOK['delete_seconds'] = 100
        rc, calls, out, clock = run(bs, open_refs=refs)
        done = [c for c in calls if c[0] == 'CREATE']
        self.assertEqual(rc, 1)
        self.assertEqual(len(done), 4)          # started at 0, 100, 200, 300 s; 400 s + the longest replacement is past the budget
        self.assertLess(clock.t, N.JOB_TIMEOUT_SECONDS)
        for i in range(4, 16):
            self.assertIn(f'::error title=customer data in preview::not replaced: preview/pr/{i:02d} (ref pr/{i:02d})', out)
        self.assertNotIn('not replaced: preview/pr/03 ', out)
        self.assertIn('12 preview branches still hold production data', out)

    def test_the_budget_numbers_are_the_ones_this_file_derives(self):
        self.assertEqual(N.MAX_ONE_REPLACEMENT_SECONDS, 60 + 120 + 60 + 5 * 60 + (2 + 4 + 8 + 16) + 3 * 60)   # 750
        self.assertEqual(N.REPLACE_TOTAL_SECONDS, 1200 - 60)
        self.assertEqual(N.REPLACE_TOTAL_SECONDS - N.MAX_ONE_REPLACEMENT_SECONDS, 390)    # the latest start

    def test_the_workflow_limit_is_the_job_limit_this_file_budgets_for_and_it_records_the_job_start_first(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / '.github/workflows/neon-preview-branches.yml').read_text()
        self.assertIn(f'timeout-minutes: {N.JOB_TIMEOUT_SECONDS // 60}\n', text)
        first = text.index('    steps:')
        self.assertLess(text.index('echo "JOB_STARTED_AT=$(date +%s)" >> "$GITHUB_ENV"'), text.index('uses: actions/checkout', first))

    def test_the_report_and_the_schema_only_check_run_after_an_earlier_step_failed_and_keep_their_event_condition(self):
        # Daily run 47264551593: the prune was red (69 branches, limit 50) and the check never ran, because a step without
        # always()/!cancelled() is skipped after a failure. Both steps must run on a failure, only on dispatch or schedule.
        import yaml
        wf = yaml.safe_load((pathlib.Path(__file__).resolve().parents[1] / '.github/workflows/neon-preview-branches.yml').read_text())
        steps = {s['name']: s for s in wf['jobs']['hygiene']['steps'] if 'name' in s}
        wanted = ['prune (dispatch) / report and alert (daily)', 'no preview branch may hold customer data (warehouse 110)']
        for name in wanted:
            cond = steps[name]['if']
            # The exact text, not a substring: a widening to pull_request_target (fork PRs with the secret) or the
            # precedence slip "a && (b) || c" must go red.
            self.assertEqual(cond, "${{ !cancelled() && (github.event_name == 'workflow_dispatch' || github.event_name == 'schedule') }}", name)
            self.assertNotIn('continue-on-error', steps[name], name)     # a red step still turns the job red
        self.assertNotIn('continue-on-error', wf['jobs']['hygiene'])

    def worst_tail(self, before):
        """One replacement whose every call is as slow as its limit allows: each HTTP call 59 s, the delete finishes at the last
        poll, four 423 on the create, three psql calls of 59 s. `before` seconds of the job were spent in earlier steps."""
        bs = [br('main', default=True, primary=True), br('preview/pr/00')]
        HOOK.update(before=before, http_seconds=59, op_finish=110, locked_tries=4, psql_seconds=59, psql_calls=0)
        return run(bs, open_refs=('pr/00',))

    def test_the_longest_replacement_that_may_start_ends_inside_the_job_limit(self):
        rc, calls, out, clock = self.worst_tail(before=N.REPLACE_TOTAL_SECONDS - N.MAX_ONE_REPLACEMENT_SECONDS)
        self.assertEqual(rc, 0, out)
        self.assertIn(('CREATE', 'preview/pr/00'), calls)
        self.assertEqual(HOOK['psql_calls'], 3)
        self.assertGreater(clock.t, 500)                              # it really ran long (the delete wait, the 423, the psql)
        self.assertLess(HOOK['before'] + clock.t, N.JOB_TIMEOUT_SECONDS - N.JOB_SAFETY_SECONDS)

    def test_a_replacement_that_could_pass_the_job_limit_is_not_started_and_the_ref_is_named(self):
        rc, calls, out, _ = self.worst_tail(before=N.REPLACE_TOTAL_SECONDS - N.MAX_ONE_REPLACEMENT_SECONDS + 1)
        self.assertEqual(rc, 1)
        self.assertEqual([c for c in calls if c[0] in ('DELETE', 'CREATE')], [])
        self.assertIn('::error title=customer data in preview::not replaced: preview/pr/00 (ref pr/00)', out)
        self.assertIn('1 preview branches still hold production data', out)

    def test_time_spent_before_this_step_counts(self):
        bs, refs = self.sixteen()
        HOOK['before'] = N.REPLACE_TOTAL_SECONDS - N.MAX_ONE_REPLACEMENT_SECONDS - 150      # 240 s spent by earlier steps
        HOOK['delete_seconds'] = 100
        rc, calls, out, clock = run(bs, open_refs=refs)
        self.assertEqual(len([c for c in calls if c[0] == 'CREATE']), 2)                    # starts at 240+0 and 240+100; 240+200 > 390
        self.assertEqual(rc, 1)
        self.assertLess(HOOK['before'] + clock.t, N.JOB_TIMEOUT_SECONDS)

    def test_a_missing_job_start_warns_loudly_and_a_bad_one_is_fatal(self):
        for bad in ('abc', str(WALL0 + 10_000)):
            with mock.patch.dict(os.environ, {N.JOB_START_ENV: bad}), mock.patch.object(N, '_wall', lambda: WALL0):
                with self.assertRaises(SystemExit):
                    N.job_elapsed_seconds()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {N.JOB_START_ENV: ''}), redirect_stdout(out):
            self.assertEqual(N.job_elapsed_seconds(), 0.0)
        self.assertIn('::warning title=job start unknown::', out.getvalue())

    def test_the_wait_polls_at_most_one_request_after_its_deadline_however_many_operations(self):
        polls = []

        def fake(base_url, method, path, token, accept='application/json'):
            polls.append(path)
            clock.t += 59
            return 200, {'operation': {'status': 'finished'}}
        clock = FakeClock()
        resp = {'operations': [{'id': f'op{i}'} for i in range(10)]}
        with mock.patch.object(N, '_call', fake), mock.patch.object(N, '_clock', clock.now), mock.patch.object(N, '_sleep', clock.sleep):
            why = N.wait_for_operations('p', resp, 'k')
        self.assertIn('not polled', why)
        self.assertLessEqual(clock.t, N.OPERATION_WAIT_SECONDS + N.HTTP_TIMEOUT_SECONDS)
        self.assertLessEqual(len(polls), 3)

    def test_a_fast_run_is_not_cut(self):
        bs, refs = self.sixteen()
        rc, calls, out, _ = run(bs, open_refs=refs)
        self.assertEqual((rc, len([c for c in calls if c[0] == 'CREATE'])), (0, 16))
        self.assertNotIn('not replaced', out)

    def test_psql_has_a_timeout_and_its_error_never_carries_the_uri(self):
        import subprocess
        uri = 'postgres://user:SECRETPW@host/db'
        seen = {}

        def fake_run(cmd, **kw):
            seen.update(kw)
            raise subprocess.TimeoutExpired(cmd, kw.get('timeout'))
        with mock.patch('subprocess.run', fake_run):
            with self.assertRaises(RuntimeError) as cm:
                N._psql(uri, 'select 1')
        self.assertEqual(seen.get('timeout'), N.PSQL_TIMEOUT_SECONDS)
        self.assertIn('timed out', str(cm.exception))
        self.assertNotIn('SECRETPW', str(cm.exception))
        self.assertNotIn('SECRETPW', repr(cm.exception.__cause__))
        self.assertTrue(cm.exception.__suppress_context__)          # `from None`: the TimeoutExpired, whose text holds the uri, is not printed
        self.assertNotIn('SECRETPW', ''.join(__import__('traceback').format_exception(cm.exception)))

    def test_a_uri_cut_by_the_200_char_limit_is_redacted_whole(self):
        uri = 'postgres://user:SECRETPW@host/' + 'd' * 40
        stderr = 'x' * 170 + uri + '\n'                                  # the uri straddles character 200

        r = mock.Mock(returncode=1, stdout='', stderr=stderr)
        with mock.patch('subprocess.run', return_value=r):
            with self.assertRaises(RuntimeError) as cm:
                N._psql(uri, 'select 1')
        self.assertNotIn('SECRETPW', str(cm.exception))
        self.assertNotIn('postgres://user', str(cm.exception))
        self.assertLessEqual(len(str(cm.exception)), len('psql failed: ') + 200)


class DeleteRaises(Hooked):
    """N-1: an exception out of the DELETE (timeout, URLError) is an error naming the ref, outcome unknown."""

    def test_a_timeout_on_the_delete_of_a_replacement_names_the_ref_and_lists_the_rest(self):
        import urllib.error
        bs = base() + [br('preview/fix/open-two')]
        HOOK.update(delete_raises='br-preview-fix-open-pr', delete_exc=urllib.error.URLError('timed out'))
        rc, calls, out, _ = run(bs, open_refs=('fix/open-pr', 'fix/open-two'))
        self.assertEqual(rc, 1)
        self.assertRegex(out, r'preview/fix/open-pr \(ref fix/open-pr\): outcome unknown: the DELETE raised URLError')
        self.assertIn('not replaced: preview/fix/open-two (ref fix/open-two)', out)
        self.assertNotIn(('CREATE', 'preview/fix/open-two'), calls)
        self.assertNotIn(('CREATE', 'preview/fix/open-pr'), calls)
        self.assertIn('4 preview branches still hold production data', out)      # the unknown one, the one not started, two young

    def test_a_timeout_on_a_plain_delete_names_the_ref_and_the_run_goes_on(self):
        HOOK.update(delete_raises='br-preview-fix-closed-old', delete_exc=TimeoutError('slow'))
        rc, calls, out, _ = run()
        self.assertEqual(rc, 1)
        self.assertIn('preview/fix/closed-old: outcome unknown: the DELETE raised TimeoutError: slow', out)
        self.assertIn(('CREATE', 'preview/fix/open-pr'), calls)
        self.assertIn('3 preview branches still hold production data', out)      # the unknown delete and two young


class Counting(Hooked):
    """N-2: the summary counts every branch that still holds data."""

    def test_a_replacement_whose_delete_failed_is_counted_and_so_is_the_one_not_started(self):
        bs = base() + [br('preview/fix/open-two')]

        def fake_call(base_url, method, path, token, accept='application/json'):
            if method == 'GET' and '/pulls' in path:
                return 200, [{'head': {'ref': 'fix/open-pr'}}, {'head': {'ref': 'fix/open-two'}}]
            if method == 'GET':
                return 200, {'branches': bs}
            return 500, None
        out = io.StringIO()
        with mock.patch.object(N, '_call', fake_call), mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}), \
                redirect_stdout(out):
            rc = N.main(['--project', 'p', '--repo', 'o/r', '--check-schema-only', '--apply'])
        self.assertEqual(rc, 1)
        # closed-old (plain delete failed) + open-pr (replace failed, not deleted) + open-two (not started) + 2 young ones
        self.assertIn('5 preview branches still hold production data', out.getvalue())

    def test_deleted_but_not_created_again_holds_no_data(self):
        rc, _, out, _ = run(create_statuses=(500,))
        self.assertEqual(rc, 1)
        self.assertIn('2 preview branches still hold production data', out)     # only the two young ones


class TerminalStates(Hooked):
    """N-3: every ending of the delete operation, and a non-200 poll, fail at once."""

    def test_each_terminal_state_fails_at_once(self):
        for state in ('failed', 'error', 'cancelled', 'skipped'):
            rc, calls, out, clock = run(op_statuses=(state,))
            self.assertEqual((rc, clock.sleeps), (1, []), state)
            self.assertNotIn(('CREATE', 'preview/fix/open-pr'), calls)
            self.assertIn(f"ended {state!r}", out)

    def test_a_poll_answered_with_http_500_fails_at_once_and_does_not_wait(self):
        HOOK['op_http'] = 500
        rc, calls, out, clock = run()
        self.assertEqual((rc, clock.sleeps), (1, []))
        self.assertIn('operation op1: HTTP 500', out)
        self.assertNotIn(('CREATE', 'preview/fix/open-pr'), calls)


class NotSchemaOnly(Hooked):
    """N-5: Neon created a branch that is not schema-only: say it may hold production data."""

    def test_a_created_branch_that_is_not_schema_only_is_reported_as_possibly_holding_data(self):
        HOOK['created_init'] = 'parent-data'
        rc, _, out, _ = run()
        self.assertEqual(rc, 1)
        self.assertIn('NOT schema-only', out)
        self.assertIn("init_source='parent-data'", out)
        self.assertIn('it may hold production data', out)
        self.assertNotIn('exists without the schema', out)
        self.assertIn('3 preview branches still hold production data', out)     # that one and the two young ones

    def test_a_schema_only_branch_whose_schema_migrations_has_rows_is_reported_as_possibly_holding_data_and_counted(self):
        """N-c: Neon says schema-only, the branch says 42 rows: the message and the count agree with what was found."""
        rc, _, out, _ = run(psql=lambda uri, sql: '42')
        self.assertEqual(rc, 1)
        self.assertIn("schema_migrations holds '42' rows", out)
        self.assertIn('it may hold production data', out)
        self.assertNotIn('exists without the schema', out)
        self.assertIn('3 preview branches still hold production data', out)


class FetchFailureWritesNothing(Hooked):
    def test_a_failed_open_pr_fetch_makes_no_write_call(self):
        page1 = [{'head': {'ref': f'x/{i}'}} for i in range(100)]
        with self.assertRaises(SystemExit):
            run(pulls=lambda path: (200, page1) if path.endswith('page=1') else (502, None))
        self.assertEqual(HOOK['calls_seen'], [])        # no DELETE, no CREATE, no operation poll


if __name__ == '__main__':
    unittest.main()
