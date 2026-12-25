"""The daily Neon preview prune deletes what it should, and only that (the owner 2026-12-25). No database, no network."""
from __future__ import annotations

import io
import os
import pathlib
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import neon_preview_branches as N  # noqa: E402


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def branch(i):
    return {'id': f'br-{i}', 'name': f'preview/gone/{i}', 'created_at': '2026-11-01T00:00:00Z'}


def prune(statuses, *, branches=2, seconds_per_delete=0, raises=(), open_refs=('some/open-pr',)):
    """-> (rc, deletes by id, output). `statuses` are the DELETE answers in order; the last one repeats."""
    clock, asked, answers = Clock(0.0), [], list(statuses)

    def call(base, method, path, token, accept='application/json'):
        if method == 'GET' and '/pulls' in path:
            return 200, [{'head': {'ref': r}} for r in open_refs]
        if method == 'GET':
            return 200, {'branches': [branch(i) for i in range(branches)]}
        asked.append(path.rsplit('/', 1)[1])
        clock.t += seconds_per_delete
        if asked[-1] in raises:
            raise TimeoutError('slow')
        return (answers.pop(0) if len(answers) > 1 else answers[0]), None

    out = io.StringIO()
    with mock.patch.object(N, '_call', call), mock.patch.object(N, '_clock', clock), \
            mock.patch.object(N, '_sleep', lambda s: None), mock.patch.object(N, '_wall', lambda: 10_000 + clock.t), \
            mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't', N.JOB_START_ENV: '10000'}), redirect_stdout(out):
        rc = N.main(['--project', 'p', '--repo', 'o/r', '--apply'])
    return rc, asked, out.getvalue()


class Prune(unittest.TestCase):
    def test_a_locked_project_is_retried_and_the_branch_is_deleted(self):
        rc, asked, out = prune([423, 423, 200], branches=1)
        self.assertEqual((rc, asked), (0, ['br-0'] * 3))
        self.assertIn('0 remaining; 1 deleted', out)

    def test_a_branch_that_is_already_gone_is_not_a_failure(self):
        rc, _, out = prune([404], branches=1)
        self.assertEqual(rc, 0)
        self.assertIn('0 remaining; 1 deleted', out)

    def test_the_retry_is_bounded_and_another_status_is_not_retried(self):
        _, asked, out = prune([423], branches=1)
        self.assertEqual(len(asked), len(N.CREATE_BACKOFF_SECONDS) + 1)
        self.assertIn('not deleted', out)
        self.assertEqual(len(prune([500], branches=1)[1]), 1)

    def test_one_failed_delete_does_not_end_the_prune_and_turns_the_run_red(self):
        rc, asked, out = prune([200], raises=('br-0',))
        self.assertEqual(asked, ['br-0', 'br-1'])
        self.assertIn('HTTP TimeoutError', out)
        self.assertEqual(rc, 1)
        self.assertEqual(prune([500], branches=1)[0], 1)

    def test_the_prune_stops_in_time_and_says_how_many_are_left(self):
        rc, asked, out = prune([200], branches=20, seconds_per_delete=100)
        self.assertEqual(len(asked), 10)
        self.assertIn('10 preview branches left for the next run', out)
        self.assertLess(N.PRUNE_TOTAL_SECONDS, N.JOB_TIMEOUT_SECONDS - 120)
        self.assertEqual(rc, 0)

    def test_a_pr_opened_during_a_long_prune_keeps_its_database(self):
        def refs(repo, token, reads=[]):                 # noqa: B006 - one list per patch
            reads.append(1)
            return {'some/open-pr'} if len(reads) == 1 else {f'gone/{N.REREAD_OPEN_EVERY + 1}'}

        with mock.patch.object(N, 'open_pr_refs', refs):
            _, asked, out = prune([200], branches=N.REREAD_OPEN_EVERY + 3)
        self.assertNotIn(f'br-{N.REREAD_OPEN_EVERY + 1}', asked)
        self.assertEqual(len(asked), N.REREAD_OPEN_EVERY + 2)
        self.assertIn('its PR opened during this run', out)

    def test_an_empty_list_of_open_prs_deletes_nothing(self):
        rc, asked, out = prune([200], open_refs=())
        self.assertEqual((rc, asked), (1, []))
        self.assertIn('the list of open PRs is empty', out)

    def test_an_empty_list_on_a_later_read_stops_the_prune(self):
        def refs(repo, token, reads=[]):                 # noqa: B006 - one list per patch
            reads.append(1)
            return {'some/open-pr'} if len(reads) == 1 else set()

        with mock.patch.object(N, 'open_pr_refs', refs):
            rc, asked, _ = prune([200], branches=N.REREAD_OPEN_EVERY + 3)
        self.assertEqual((rc, len(asked)), (1, N.REREAD_OPEN_EVERY))

    def test_the_schema_only_apply_deletes_nothing_on_an_empty_list(self):
        asked = []

        def call(base, method, path, token, accept='application/json'):
            if method == 'GET' and '/pulls' in path:
                return 200, []
            if method == 'GET':
                return 200, {'branches': [{**branch(0), 'init_source': 'parent-data'}]}
            asked.append(method)
            return 200, None

        out = io.StringIO()
        with mock.patch.object(N, '_call', call), mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}), \
                redirect_stdout(out):
            rc = N.main(['--project', 'p', '--repo', 'o/r', '--check-schema-only', '--apply'])
        self.assertEqual((rc, asked), (1, []))
        self.assertIn('the list of open PRs is empty', out.getvalue())

    def test_main_protected_and_backup_branches_are_never_deleted(self):
        now = N.dt.datetime(2026, 12, 25, tzinfo=N.dt.timezone.utc)
        old = '2026-11-01T00:00:00Z'
        never = [{'id': i, 'name': n, 'created_at': old, **extra} for i, (n, extra) in enumerate([
            ('main', {}), ('backup-before-x', {}), ('preview/main', {}), ('preview/backup-before-x', {}),
            ('preview/a', {'protected': True}), ('preview/b', {'default': True}), ('preview/c', {'primary': True})])]
        for only in (None, 'main', 'backup-before-x', 'a'):
            self.assertEqual(N.plan(never, set(), only=only, min_age_hours=0, now=now)[0], [], only)

    def test_the_daily_run_deletes_and_a_dispatch_is_still_a_dry_run(self):
        wf = yaml.safe_load((ROOT / '.github/workflows/neon-preview-branches.yml').read_text())
        step = {s['name']: s for s in wf['jobs']['hygiene']['steps'] if 'name' in s}['prune (dispatch and daily) and alert']
        self.assertEqual(step['env'], {'APPLY': "${{ github.event_name == 'schedule' && 'true' || inputs.apply }}",
                                       'MIN_AGE_HOURS': "${{ github.event_name == 'schedule' && '24' || '1' }}"})
        self.assertIn('--min-age-hours "$MIN_AGE_HOURS" $flag', step['run'])


if __name__ == '__main__':
    unittest.main()
