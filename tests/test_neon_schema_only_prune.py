"""The schema-only step of tools/neon_preview_branches.py (--check-schema-only --apply) must keep the same protections as the
main prune: a branch of an open PR, and a branch younger than the minimum age, are never deleted (found 2026-12-04: 16 of
76 parent-data previews belonged to open PRs). The test drives the real main() and the real plan(); only the two network
calls (Neon and GitHub) are faked."""
import datetime as dt
import os
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import neon_preview_branches as N  # noqa: E402

NOW = dt.datetime.now(dt.timezone.utc)
OLD = (NOW - dt.timedelta(days=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
FRESH = (NOW - dt.timedelta(minutes=20)).strftime('%Y-%m-%dT%H:%M:%SZ')


def br(name, created=OLD, **kw):
    return {'id': 'br-' + name.replace('/', '-'), 'name': name, 'created_at': created, 'init_source': 'parent-data', **kw}


BRANCHES = [br('main', default=True, primary=True, init_source='parent-data'),
            br('preview/fix/open-pr'), br('preview/fix/fresh', FRESH), br('preview/fix/closed-old'),
            br('preview/fix/protected', protected=True), br('preview/fix/clean', init_source='schema-only')]


def run(apply=True):
    deleted = []

    def fake_call(base, method, path, token, accept='application/json'):
        if method == 'GET' and '/pulls' in path:
            return 200, [{'head': {'ref': 'fix/open-pr'}}]
        if method == 'GET' and '/branches' in path:
            return 200, {'branches': BRANCHES}
        if method == 'DELETE':
            deleted.append(path.rsplit('/', 1)[1])
            return 200, {}
        raise AssertionError((method, path))

    argv = ['--project', 'p', '--repo', 'o/r', '--check-schema-only'] + (['--apply'] if apply else [])
    with mock.patch.object(N, '_call', fake_call), mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}):
        rc = N.main(argv)
    return rc, deleted


class SchemaOnlyApply(unittest.TestCase):
    def test_only_a_closed_old_unprotected_branch_is_deleted(self):
        rc, deleted = run()
        self.assertEqual(deleted, ['br-preview-fix-closed-old'])
        self.assertEqual(rc, 0)

    def test_an_open_pr_branch_is_kept(self):
        self.assertNotIn('br-preview-fix-open-pr', run()[1])

    def test_a_branch_younger_than_an_hour_is_kept(self):
        self.assertNotIn('br-preview-fix-fresh', run()[1])

    def test_protected_main_and_clean_are_kept(self):
        deleted = run()[1]
        for keep in ('br-main', 'br-preview-fix-protected', 'br-preview-fix-clean'):
            self.assertNotIn(keep, deleted)

    def test_a_dry_run_deletes_nothing_and_is_red(self):
        rc, deleted = run(apply=False)
        self.assertEqual((rc, deleted), (1, []))


if __name__ == '__main__':
    unittest.main()
