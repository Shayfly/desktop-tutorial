"""The daily Neon preview prune deletes what it should, and only that (the owner 2026-12-25). No database, no network."""
from __future__ import annotations

import io
import os
import pathlib
import subprocess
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


def prune(statuses, *, branches=2, seconds_per_delete=0, raises=(), open_refs=('gone/open',), opened=(), args=(),
          earlier=0, names=None):
    """-> (rc, deletes by id, output). `statuses` are the DELETE answers in order; the last one repeats."""
    clock, asked, answers = Clock(0.0), [], list(statuses)
    listed = [branch(i) for i in range(branches)] + [{'id': 'br-open', 'name': 'preview/gone/open', 'created_at': '2026-11-01T00:00:00Z'}]
    if names is not None:
        listed = [{**branch(i), 'name': n} for i, n in enumerate(names)]

    def call(base, method, path, token, accept='application/json'):
        if method == 'GET' and '&head=' in path:
            return 200, [{'head': {'ref': r}} for r in opened if r.replace('/', '%2F') + '&' in path]
        if method == 'GET' and '/pulls' in path:
            return 200, [{'head': {'ref': r}} for r in open_refs]
        if method == 'GET':
            return 200, {'branches': listed}
        asked.append(path.rsplit('/', 1)[1])
        clock.t += seconds_per_delete
        if asked[-1] in raises:
            raise TimeoutError('slow')
        return (answers.pop(0) if len(answers) > 1 else answers[0]), None

    out = io.StringIO()
    with mock.patch.object(N, '_call', call), mock.patch.object(N, '_clock', clock), \
            mock.patch.object(N, '_sleep', lambda s: None), mock.patch.object(N, '_wall', lambda: 10_000 + earlier + clock.t), \
            mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't', N.JOB_START_ENV: '10000'}), redirect_stdout(out):
        rc = N.main(['--project', 'p', '--repo', 'o/r', '--apply', *args])
    return rc, asked, out.getvalue()


class Prune(unittest.TestCase):
    def test_a_locked_project_is_retried_and_the_branch_is_deleted(self):
        rc, asked, out = prune([423, 423, 200], branches=1)
        self.assertEqual((rc, asked), (0, ['br-0'] * 3))
        self.assertIn('1 remaining; 1 deleted', out)

    def test_a_branch_that_is_already_gone_is_not_a_failure(self):
        rc, _, out = prune([404], branches=1)
        self.assertEqual(rc, 0)
        self.assertIn('1 remaining; 1 deleted', out)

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
        self.assertEqual((rc, len(asked)), (0, 6))
        self.assertIn('14 preview branches left for the next run', out)

    def test_the_time_of_the_earlier_steps_counts(self):
        self.assertEqual(prune([200], earlier=N.PRUNE_TOTAL_SECONDS - N.MAX_ONE_DELETE_SECONDS + 1)[1], [])

    def test_the_last_delete_that_starts_still_ends_inside_the_job(self):
        self.assertEqual(N.MAX_ONE_DELETE_SECONDS, 390)
        self.assertLess(N.PRUNE_TOTAL_SECONDS, N.JOB_TIMEOUT_SECONDS - N.JOB_SAFETY_SECONDS)

    def test_one_run_deletes_at_most_the_cap(self):
        rc, asked, out = prune([200], branches=60)
        self.assertEqual((len(asked), N.MAX_DELETE_PER_RUN), (50, 50))
        self.assertIn('10 preview branches left for the next run', out)
        self.assertEqual(len(prune([200], branches=5, args=('--max-delete', '2'))[1]), 2)

    def test_a_pr_that_the_list_missed_keeps_its_database(self):
        _, asked, out = prune([200], branches=3, opened=('gone/1',))
        self.assertEqual(asked, ['br-0', 'br-2'])
        self.assertIn('its PR opened during this run', out)

    def test_an_empty_list_of_open_prs_deletes_nothing(self):
        rc, asked, out = prune([200], open_refs=())
        self.assertEqual((rc, asked), (1, []))
        self.assertIn('the list of open PRs is empty', out)

    def test_open_prs_that_match_no_preview_branch_delete_nothing(self):
        rc, asked, out = prune([200], branches=30, open_refs=('some/other',))
        self.assertEqual((rc, asked), (1, []))
        self.assertIn('no preview branch is named after any open PR', out)

    def test_a_dry_run_says_that_apply_would_refuse(self):
        out = io.StringIO()

        def call(base, method, path, token, accept='application/json'):
            if '/pulls' in path:
                return 200, [{'head': {'ref': 'some/other'}}]
            return 200, {'branches': [branch(0)]}

        with mock.patch.object(N, '_call', call), mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}), \
                redirect_stdout(out):
            N.main(['--project', 'p', '--repo', 'o/r'])
        self.assertIn('prune would be refused::no preview branch is named after any open PR', out.getvalue())

    def test_a_negative_cap_is_refused(self):
        with mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            prune([200], args=('--max-delete', '-1'))

    def test_a_closed_pr_whose_git_branch_has_another_open_pr_keeps_its_database(self):
        self.assertEqual(prune([200], args=('--only', 'gone/open'))[1], [])
        self.assertEqual(prune([200], args=('--only', 'gone/1'), open_refs=())[1], ['br-1'])

    def test_backup_names_in_any_case_or_separator_are_never_deleted_or_reset(self):
        names = ['preview/Backup-x', 'preview/BACKUP_y', 'preview/backup/z', 'preview/backups', 'Preview/Main']
        self.assertEqual(prune([200], names=names + ['preview/gone/open'])[1], [])
        rows = [{'id': n, 'name': n, 'created_at': '2026-11-01T00:00:00Z', 'parent_id': 'p'} for n in names[:4]]
        self.assertEqual(N.needs_reset(rows, N.dt.datetime(2026, 12, 1, tzinfo=N.dt.timezone.utc)), [])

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

    def _steps(self):
        wf = yaml.safe_load((ROOT / '.github/workflows/neon-preview-branches.yml').read_text())
        return {s['name']: s for s in wf['jobs']['hygiene']['steps'] if 'name' in s}

    def test_the_daily_run_deletes_only_when_the_owner_set_the_variable(self):
        step = self._steps()['prune (dispatch and daily) and alert']
        self.assertEqual(step['env'], {'APPLY': "${{ github.event_name == 'schedule' && vars.NEON_PRUNE_APPLY || inputs.apply }}",
                                       'MIN_AGE_HOURS': "${{ github.event_name == 'schedule' && '24' || '1' }}"})
        self.assertIn('--min-age-hours "$MIN_AGE_HOURS" $flag', step['run'])

    def test_an_unknown_value_of_the_variable_fails_the_step(self):
        run = self._steps()['prune (dispatch and daily) and alert']['run']
        for value, rc, flag in (('', 0, ''), ('false', 0, ''), ('true', 0, '--apply'), ('yes', 1, None)):
            with self.subTest(value):
                done = subprocess.run(['bash', '-ec', 'python3() { echo "ran:${@: -1}"; }\n' + run], capture_output=True,
                                      text=True, env={'PATH': os.environ['PATH'], 'APPLY': value, 'GITHUB_EVENT_NAME': 'schedule',
                                                      'MIN_AGE_HOURS': '24', 'NEON_PROJECT': 'p', 'GITHUB_REPOSITORY': 'o/r'})
                self.assertEqual(done.returncode, rc, done.stdout + done.stderr)
                if flag is not None:
                    self.assertEqual(done.stdout.strip().endswith('--apply'), bool(flag), done.stdout)

    def test_the_daily_schema_only_check_never_applies(self):
        step = self._steps()['no preview branch may hold customer data (warehouse 110)']
        self.assertEqual(step['env'], {'APPLY': '${{ inputs.apply }}'})      # empty on the schedule

    def test_an_answer_about_the_pr_that_is_not_a_list_keeps_the_branch(self):
        def refs(repo, ref, token):
            raise RuntimeError('asking failed: HTTP 502')

        with mock.patch.object(N, 'pr_is_open_now', refs):
            rc, asked, _ = prune([200])
        self.assertEqual((rc, asked), (1, []))

    def test_the_schema_only_apply_respects_the_cap_and_asks_about_each_pr(self):
        rows = [{**branch(i), 'init_source': 'parent-data'} for i in range(4)]
        rows.append({**branch(9), 'name': 'preview/gone/open', 'init_source': 'schema-only'})
        asked = []

        def call(base, method, path, token, accept='application/json'):
            if method == 'GET' and '&head=' in path:
                return 200, [{'head': {'ref': 'gone/0'}}] if 'gone%2F0&' in path else []
            if method == 'GET' and '/pulls' in path:
                return 200, [{'head': {'ref': 'gone/open'}}]
            if method == 'GET':
                return 200, {'branches': rows}
            asked.append(path.rsplit('/', 1)[1])
            return 200, None

        out = io.StringIO()
        with mock.patch.object(N, '_call', call), mock.patch.dict(os.environ, {'NEON_API_KEY': 'k', 'GH_TOKEN': 't'}), \
                redirect_stdout(out):
            rc = N.main(['--project', 'p', '--repo', 'o/r', '--check-schema-only', '--apply', '--max-delete', '2'])
        self.assertEqual((rc, asked), (1, ['br-1']))
        self.assertIn('2 branches left for the next run', out.getvalue())


if __name__ == '__main__':
    unittest.main()
