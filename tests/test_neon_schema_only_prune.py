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


class FakeClock:
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


def run(branches=None, apply=True, create_statuses=(201,), open_refs=('fix/open-pr', 'fix/fresh-open'), op_statuses=('finished',),
        psql=None, pulls=None, boot_missing=False):
    """-> (rc, calls, output, clock). calls = ordered ('DELETE', id) / ('CREATE', name) / ('OP', id)."""
    branches = base() if branches is None else branches
    calls, clock = [], FakeClock()
    ops, creates = list(op_statuses), list(create_statuses)

    def fake_call(base_url, method, path, token, accept='application/json'):
        if method == 'GET' and '/pulls' in path:
            if pulls is not None:
                return pulls(path)
            return 200, [{'head': {'ref': r}} for r in open_refs]
        if method == 'GET' and '/operations/' in path:
            calls.append(('OP', path.rsplit('/', 1)[1]))
            return 200, {'operation': {'id': 'op1', 'status': ops.pop(0) if len(ops) > 1 else ops[0]}}
        if method == 'GET' and '/branches' in path:
            return 200, {'branches': branches}
        if method == 'DELETE':
            calls.append(('DELETE', path.rsplit('/', 1)[1]))
            return 200, {'operations': [{'id': 'op1'}]}
        raise AssertionError((method, path))

    def fake_json(base_url, method, path, token, body):
        assert method == 'POST' and path.endswith('/branches')
        calls.append(('CREATE', body['branch']['name']))
        status = creates.pop(0) if len(creates) > 1 else creates[0]
        if status != 201:
            return status, None
        return 201, {'branch': {'name': body['branch']['name'], 'init_source': body['branch']['init_source']},
                     'connection_uris': [{'connection_uri': 'postgres://u@h/db'}]}

    argv = ['--project', 'p', '--repo', 'o/r', '--check-schema-only'] + (['--apply'] if apply else [])
    out = io.StringIO()
    with mock.patch.object(N, '_call', fake_call), mock.patch.object(N, '_call_json', fake_json), \
            mock.patch.object(N, '_psql', psql or (lambda uri, sql: '0')), \
            mock.patch.object(N, '_clock', clock.now), mock.patch.object(N, '_sleep', clock.sleep), \
            mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}), redirect_stdout(out):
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


if __name__ == '__main__':
    unittest.main()
