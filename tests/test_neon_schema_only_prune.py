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

NOW = dt.datetime.now(dt.timezone.utc)
OLD = (NOW - dt.timedelta(days=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
FRESH = (NOW - dt.timedelta(minutes=20)).strftime('%Y-%m-%dT%H:%M:%SZ')


def br(name, created=OLD, **kw):
    return {'id': 'br-' + name.replace('/', '-'), 'name': name, 'created_at': created, 'init_source': 'parent-data', **kw}


def base():
    return [br('main', default=True, primary=True), br('preview/fix/open-pr'), br('preview/fix/fresh', FRESH),
            br('preview/fix/fresh-open', FRESH), br('preview/fix/closed-old'),
            br('preview/fix/protected', protected=True), br('preview/fix/clean', init_source='schema-only')]


def run(branches=None, apply=True, create_status=201, open_refs=('fix/open-pr', 'fix/fresh-open')):
    """-> (rc, calls, output). calls = ordered ('DELETE', id) / ('CREATE', name)."""
    branches = base() if branches is None else branches
    calls = []

    def fake_call(base_url, method, path, token, accept='application/json'):
        if method == 'GET' and '/pulls' in path:
            return 200, [{'head': {'ref': r}} for r in open_refs]
        if method == 'GET' and '/branches' in path:
            return 200, {'branches': branches}
        if method == 'DELETE':
            calls.append(('DELETE', path.rsplit('/', 1)[1]))
            return 200, {}
        raise AssertionError((method, path))

    def fake_json(base_url, method, path, token, body):
        assert method == 'POST' and path.endswith('/branches')
        calls.append(('CREATE', body['branch']['name']))
        if create_status != 201:
            return create_status, None
        return 201, {'branch': {'name': body['branch']['name'], 'init_source': body['branch']['init_source']},
                     'connection_uris': [{'connection_uri': 'postgres://u@h/db'}]}

    argv = ['--project', 'p', '--repo', 'o/r', '--check-schema-only'] + (['--apply'] if apply else [])
    out = io.StringIO()
    with mock.patch.object(N, '_call', fake_call), mock.patch.object(N, '_call_json', fake_json), \
            mock.patch.object(N, '_psql', lambda uri, sql: '0'), \
            mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}), redirect_stdout(out):
        rc = N.main(argv)
    return rc, calls, out.getvalue()


class SchemaOnlyApply(unittest.TestCase):
    def test_an_old_open_pr_branch_is_replaced_not_kept(self):
        rc, calls, _ = run()
        self.assertIn(('DELETE', 'br-preview-fix-open-pr'), calls)
        self.assertIn(('CREATE', 'preview/fix/open-pr'), calls)
        self.assertLess(calls.index(('DELETE', 'br-preview-fix-open-pr')), calls.index(('CREATE', 'preview/fix/open-pr')))
        self.assertEqual(rc, 0)

    def test_an_old_closed_branch_is_deleted_and_not_created_again(self):
        _, calls, _ = run()
        self.assertIn(('DELETE', 'br-preview-fix-closed-old'), calls)
        self.assertNotIn(('CREATE', 'preview/fix/closed-old'), calls)

    def test_a_branch_younger_than_an_hour_is_kept_with_its_own_warning(self):
        rc, calls, out = run()
        for name in ('fresh', 'fresh-open'):
            self.assertNotIn(('DELETE', f'br-preview-fix-{name}'), calls)
        self.assertIn('::warning title=customer data in preview kept::preview/fix/fresh (younger than the minimum age; '
                      'replaced or deleted by a later run)', out)
        self.assertEqual(rc, 0)

    def test_a_protected_branch_is_untouched_and_its_warning_does_not_promise_a_deletion(self):
        _, calls, out = run()
        self.assertFalse([c for c in calls if 'protected' in c[1]])
        line = [l for l in out.splitlines() if 'preview/fix/protected' in l]
        self.assertEqual(len(line), 1)
        self.assertIn('protected, default or primary; never touched', line[0])
        self.assertNotIn('later run', line[0])

    def test_main_and_a_schema_only_branch_are_untouched(self):
        _, calls, _ = run()
        for keep in ('br-main', 'br-preview-fix-clean'):
            self.assertNotIn(('DELETE', keep), calls)

    def test_a_create_failure_after_the_delete_is_an_error_naming_the_ref_and_is_not_retried(self):
        rc, calls, out = run(create_status=500)
        self.assertEqual(rc, 1)
        self.assertEqual([c for c in calls if c == ('CREATE', 'preview/fix/open-pr')].__len__(), 1)
        self.assertRegex(out, r'::error title=customer data in preview::preview/fix/open-pr \(ref fix/open-pr\): '
                              r'DELETED but not created again')

    def test_a_dry_run_changes_nothing_and_is_red_for_every_branch_that_holds_data(self):
        rc, calls, out = run(apply=False)
        self.assertEqual((rc, calls), (1, []))
        for name in ('open-pr', 'fresh', 'fresh-open', 'closed-old'):
            self.assertIn(f'::error title=customer data in preview::preview/fix/{name} holds a copy', out)
        self.assertNotIn('preview/fix/protected holds', out)           # a protected branch is not a finding
        self.assertIn('4 preview branches hold production data', out)


class UnknownAge(unittest.TestCase):
    def test_a_missing_none_garbage_or_naive_created_at_never_crashes_and_is_never_touched(self):
        for bad in (None, 'garbage', '2026-11-01T00:00:00', 12345, ''):
            for apply in (False, True):
                b = br('preview/fix/odd', created=bad)
                if bad is None:
                    del b['created_at']
                rc, calls, out = run([br('main', default=True, primary=True), b], apply=apply, open_refs=())
                self.assertEqual(calls, [], bad)
                self.assertIn('::error title=customer data in preview::preview/fix/odd has no readable created_at', out)
                self.assertEqual(rc, 1)

    def test_an_unknown_age_branch_is_kept_even_with_a_zero_minimum_age(self):
        d, r, k = N.schema_only_plan([br('preview/x', created='nonsense')], set(), min_age_hours=0, now=NOW)
        self.assertEqual((d, r, [why for _, why in k]), ([], [], ['age unknown']))

    def test_a_protected_branch_with_an_unreadable_date_is_protected(self):
        _, _, k = N.schema_only_plan([br('preview/p', created='nonsense', protected=True)], set(), min_age_hours=1, now=NOW)
        self.assertEqual([why for _, why in k], ['protected'])


if __name__ == '__main__':
    unittest.main()
