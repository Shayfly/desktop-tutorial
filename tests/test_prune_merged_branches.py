"""scripts/prune_merged_branches.py on fixtures shaped like GET /branches, GET /pulls?state=all and the git refs API
(2026-12-12). A deletion tool: every exclusion has a test, and tests/negative_controls/prune_merged_branches.json has a
mutant for each."""
import datetime
import hashlib
import json
import pathlib
import sys
import unittest
import urllib.parse
from unittest import mock

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import prune_merged_branches as pm  # noqa: E402

REPO = 'Shayfly/desktop-tutorial'
NOW = datetime.datetime(2026, 12, 12, 12, 0, tzinfo=datetime.timezone.utc)
OLD = '2026-11-01T10:00:00Z'
RECENT = '2026-12-10T10:00:00Z'


def sha_of(name):
    """A realistic 40-hex SHA, the same for the branch tip and for the head of its PR unless a test says otherwise."""
    return hashlib.sha1(name.encode()).hexdigest()


def branch(name, sha=None, protected=False):
    return {'name': name, 'commit': {'sha': sha or sha_of(name), 'url': 'x'}, 'protected': protected}


def pr(number, head, state='closed', merged=True, head_repo=REPO, base='main', head_sha=None):
    return {'number': number, 'state': state, 'merged_at': '2026-11-02T10:00:00Z' if merged else None,
            'head': {'ref': head, 'sha': head_sha or sha_of(head), 'repo': {'full_name': head_repo} if head_repo else None},
            'base': {'ref': base, 'repo': {'full_name': REPO}}}


def pick(branches, prs, dates=None, default='main', contained=(), limit=None, skipped=False):
    dates = dates or {}
    got, kept = pm.select(branches, prs, default, REPO, NOW, lambda sha: dates.get(sha, OLD), lambda sha: sha in contained, limit)
    return (got, kept) if skipped else got


class Selection(unittest.TestCase):
    def test_merged_only_is_selected_with_its_prs_and_date(self):
        a = sha_of('claude/a')
        got = pick([branch('claude/a'), branch('claude/b')], [pr(5, 'claude/a'), pr(3, 'claude/a', head_sha='1' * 40)])
        self.assertEqual(got, [{'branch': 'claude/a', 'sha': a, 'pr_numbers': [3, 5], 'last_commit_date': OLD}])

    def test_open_pr_head_excluded(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'x'), pr(2, 'x', state='open', merged=False)]), [])

    def test_open_pr_from_a_fork_with_the_same_head_name_excludes(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'x'), pr(2, 'x', state='open', merged=False, head_repo='someone/fork')]), [])

    def test_open_pr_based_on_the_branch_excludes(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'x'), pr(2, 'y', state='open', merged=False, base='x')]), [])

    def test_closed_unmerged_excluded(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'x', merged=False)]), [])

    def test_no_pr_excluded(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'other')]), [])

    def test_fork_head_merged_pr_does_not_count(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'x', head_repo='someone/fork')]), [])
        self.assertEqual(pick([branch('x')], [pr(1, 'x', head_repo=None)]), [])

    def test_default_branch_and_main_master_excluded(self):
        prs = [pr(1, 'trunk', base='trunk'), pr(2, 'main', base='trunk'), pr(3, 'master', base='trunk')]
        self.assertEqual(pick([branch('trunk'), branch('main'), branch('master')], prs, default='trunk'), [])

    def test_protected_excluded(self):
        self.assertEqual(pick([branch('x', protected=True)], [pr(1, 'x')]), [])

    def test_recent_tip_excluded_and_old_included(self):
        dates = {sha_of('n'): RECENT, sha_of('o'): '2026-12-05T11:59:00Z'}
        got = pick([branch('n'), branch('o')], [pr(1, 'n'), pr(2, 'o')], dates)
        self.assertEqual([r['branch'] for r in got], ['o'])

    def test_one_merged_and_a_newer_open_pr_excluded(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'x'), pr(9, 'x', state='open', merged=False)]), [])

    def test_commit_date_is_asked_only_for_a_branch_that_passed_the_other_tests(self):
        asked = []
        pm.select([branch('a'), branch('b')], [pr(1, 'a')], 'main', REPO, NOW, lambda s: asked.append(s) or OLD, lambda s: False)
        self.assertEqual(asked, [sha_of('a')])

    def test_a_commit_pushed_after_the_merge_is_kept_and_reported_with_its_sha(self):
        later = 'b' * 40
        got, kept = pick([branch('x', later)], [pr(1, 'x')], skipped=True)          # tip differs from the PR head, not in main
        self.assertEqual(got, [])
        self.assertEqual(kept, [{'branch': 'x', 'sha': later, 'pr_numbers': [1], 'result': 'skipped: has commits not in main'}])

    def test_a_tip_that_is_not_the_pr_head_but_is_contained_in_main_is_selected(self):
        later = 'b' * 40
        got = pick([branch('x', later)], [pr(1, 'x')], contained={later})
        self.assertEqual([r['branch'] for r in got], ['x'])

    def test_a_tip_equal_to_the_pr_head_needs_no_compare_call(self):
        calls = []
        got, _ = pm.select([branch('x')], [pr(1, 'x')], 'main', REPO, NOW, lambda s: OLD, lambda s: calls.append(s) or False)
        self.assertEqual(len(got), 1)
        self.assertEqual(calls, [])

    def test_the_head_sha_of_a_pr_of_another_branch_does_not_vouch_for_this_tip(self):
        got = pick([branch('x', sha_of('y'))], [pr(1, 'x'), pr(2, 'y')])
        self.assertEqual(got, [])

    def test_a_pr_merged_into_another_branch_does_not_count(self):
        self.assertEqual(pick([branch('x')], [pr(1, 'x', base='milestone/pre-staging')]), [])
        self.assertEqual([r['branch'] for r in pick([branch('x')], [pr(1, 'x', base='milestone/pre-staging'), pr(2, 'x')])], ['x'])

    def test_the_walk_stops_at_the_limit_and_asks_no_further(self):
        asked = []
        names = ['a', 'b', 'c', 'd']
        got, kept = pm.select([branch(n) for n in names], [pr(i, n) for i, n in enumerate(names)], 'main', REPO, NOW,
                              lambda s: asked.append(s) or OLD, lambda s: False, 2)
        self.assertEqual([r['branch'] for r in got], ['a', 'b'])
        self.assertEqual(asked, [sha_of('a'), sha_of('b')])

    def test_count_by_prefix(self):
        rows = [{'branch': 'claude/a'}, {'branch': 'claude/b'}, {'branch': 'codex/c'}, {'branch': 'plain'}]
        self.assertEqual(pm.count_by_prefix(rows), {'(no prefix)': 1, 'claude': 2, 'codex': 1})


class Inputs(unittest.TestCase):
    def test_confirm_is_an_exact_match(self):
        self.assertEqual(pm.parse_inputs('delete', '5'), (True, 5))
        self.assertEqual(pm.parse_inputs('', '5'), (False, 5))
        self.assertEqual(pm.parse_inputs(None, None), (False, 100))
        for bad in ('Delete', 'DELETE', 'delete ', 'yes', 'true', 'dry'):
            with self.assertRaises(ValueError, msg=bad):
                pm.parse_inputs(bad, '5')

    def test_limit_bounds_and_junk_raise(self):
        self.assertEqual(pm.parse_inputs('', '200'), (False, 200))
        for bad in ('0', '201', '-1', 'x', '1.5', '1e2'):
            with self.assertRaises(ValueError, msg=bad):
                pm.parse_inputs('', bad)


class FakeApi:
    def __init__(self, tips, open_heads=(), delete_status=204, fail_on=None, open_bases=()):
        self.tips, self.open_heads, self.delete_status, self.fail_on = dict(tips), set(open_heads), delete_status, fail_on
        self.open_bases = set(open_bases)
        self.calls = []

    def __call__(self, method, path):
        self.calls.append((method, path))
        if method == 'GET' and '/git/ref/heads/' in path:
            name = urllib.parse.unquote(path.split('/git/ref/heads/')[1])
            if name in self.tips:
                return 200, {'object': {'sha': self.tips[name]}}
            return 404, None
        if method == 'GET' and '/pulls?state=open' in path:
            if 'head=' in path:
                name = urllib.parse.unquote(path.split('head=')[1]).split(':', 1)[1]
                return 200, ([{'number': 99}] if name in self.open_heads else [])
            name = urllib.parse.unquote(path.split('base=')[1])
            return 200, ([{'number': 98}] if name in self.open_bases else [])
        if method == 'DELETE':
            name = urllib.parse.unquote(path.split('/git/refs/heads/')[1])
            if name == self.fail_on:
                return 500, None
            return self.delete_status, None
        raise AssertionError(path)

    def deletes(self):
        return [p for m, p in self.calls if m == 'DELETE']


def rows(*names):
    return [{'branch': n, 'sha': 's-' + n, 'pr_numbers': [1], 'last_commit_date': OLD} for n in names]


class Running(unittest.TestCase):
    def test_dry_run_deletes_and_even_reads_nothing(self):
        api = FakeApi({'a': 's-a'})
        self.assertEqual(pm.run(rows('a'), False, 100, REPO, api), [])
        self.assertEqual(api.calls, [])

    def test_delete_goes_through_the_real_path_one_at_a_time(self):
        api = FakeApi({'claude/a': 's-claude/a', 'b': 's-b'})
        res = pm.run(rows('claude/a', 'b'), True, 100, REPO, api)
        self.assertEqual([r['result'] for r in res], ['deleted', 'deleted'])
        self.assertEqual(api.deletes(), [f'/repos/{REPO}/git/refs/heads/claude/a', f'/repos/{REPO}/git/refs/heads/b'])

    def test_special_characters_are_url_encoded(self):
        api = FakeApi({'a b#c': 's-a b#c'})
        pm.run(rows('a b#c'), True, 100, REPO, api)
        self.assertEqual(api.deletes(), [f'/repos/{REPO}/git/refs/heads/a%20b%23c'])

    def test_limit_is_honoured(self):
        api = FakeApi({n: 's-' + n for n in 'abcde'})
        res = pm.run(rows(*'abcde'), True, 2, REPO, api)
        self.assertEqual(len(res), 2)
        self.assertEqual(len(api.deletes()), 2)

    def test_a_branch_whose_sha_changed_is_skipped_and_reported(self):
        api = FakeApi({'a': 'MOVED', 'b': 's-b'})
        res = pm.run(rows('a', 'b'), True, 100, REPO, api)
        self.assertTrue(res[0]['result'].startswith('skipped: tip moved'))
        self.assertEqual(res[1]['result'], 'deleted')
        self.assertEqual(api.deletes(), [f'/repos/{REPO}/git/refs/heads/b'])

    def test_a_branch_already_gone_is_skipped(self):
        res = pm.run(rows('a'), True, 100, REPO, FakeApi({}))
        self.assertEqual(res[0]['result'], 'skipped: branch already gone')

    def test_an_open_pr_that_appeared_meanwhile_is_skipped(self):
        api = FakeApi({'a': 's-a'}, open_heads={'a'})
        res = pm.run(rows('a'), True, 100, REPO, api)
        self.assertEqual(res[0]['result'], 'skipped: an open pull request appeared')
        self.assertEqual(api.deletes(), [])

    def test_an_open_pr_based_on_the_branch_that_appeared_meanwhile_is_skipped(self):
        api = FakeApi({'a': 's-a'}, open_bases={'a'})
        res = pm.run(rows('a'), True, 100, REPO, api)
        self.assertEqual(res[0]['result'], 'skipped: an open pull request appeared')
        self.assertEqual(api.deletes(), [])

    def test_each_result_is_handed_out_the_moment_it_is_known(self):
        seen = []
        api = FakeApi({n: 's-' + n for n in 'abc'}, fail_on='c')
        with self.assertRaises(pm.PruneError):
            pm.run(rows('a', 'b', 'c'), True, 100, REPO, api, seen.append)
        self.assertEqual([r['branch'] for r in seen], ['a', 'b'])

    def test_an_unexpected_error_stops_the_run(self):
        api = FakeApi({n: 's-' + n for n in 'abc'}, fail_on='b')
        with self.assertRaises(pm.PruneError) as ctx:
            pm.run(rows('a', 'b', 'c'), True, 100, REPO, api)
        self.assertEqual([r['result'] for r in ctx.exception.results], ['deleted'])
        self.assertEqual(len(api.deletes()), 2)          # a and the failed b; c is never tried

    def test_a_delete_answer_other_than_204_is_an_error(self):
        with self.assertRaises(pm.PruneError):
            pm.run(rows('a'), True, 100, REPO, FakeApi({'a': 's-a'}, delete_status=200))


class Paging(unittest.TestCase):
    def test_every_page_is_read_until_a_short_one(self):
        pages = {1: [{}] * 100, 2: [{}] * 100, 3: [{}] * 3}
        api = lambda m, p: (200, pages[int(p.rsplit('page=', 1)[1])])  # noqa: E731
        self.assertEqual(len(pm.all_pages(api, '/x?state=all')), 203)

    def test_a_failed_page_raises(self):
        with self.assertRaises(pm.PruneError):
            pm.all_pages(lambda m, p: (500, None), '/x')

    def test_the_tip_date_is_the_later_of_author_and_committer(self):
        data = {'commit': {'committer': {'date': OLD}, 'author': {'date': RECENT}}}
        self.assertEqual(pm.tip_date(lambda m, p: (200, data), REPO)('abc'), RECENT)
        with self.assertRaises(pm.PruneError):
            pm.tip_date(lambda m, p: (404, None), REPO)('abc')


class Main(unittest.TestCase):
    def _env(self, tmp, confirm):
        return mock.patch.dict('os.environ', {'GITHUB_REPOSITORY': REPO, 'GH_TOKEN': 'x', 'INPUT_CONFIRM': confirm,
                                              'INPUT_LIMIT': '10', 'GITHUB_STEP_SUMMARY': str(pathlib.Path(tmp) / 'sum.md')})

    def _api(self, deletes):
        recent_free = {'commit': {'committer': {'date': OLD}, 'author': {'date': OLD}}}

        def api(method, path):
            if method == 'DELETE':
                deletes.append(path)
                return 204, None
            if path == f'/repos/{REPO}':
                return 200, {'default_branch': 'main'}
            if '/branches?' in path:
                return 200, [branch('main', 'm'), branch('feat/a', 'sa'), branch('feat/b', 'sb')]
            if '/pulls?state=all' in path:
                return 200, [pr(7, 'feat/a', head_sha='sa'), pr(8, 'feat/b', merged=False)]
            if '/commits/' in path:
                return 200, recent_free
            if '/compare/' in path:
                return 200, {'status': 'behind'}
            if '/git/ref/heads/' in path:
                return 200, {'object': {'sha': 'sa'}}
            if '/pulls?state=open' in path:
                return 200, []
            raise AssertionError(path)
        return api

    def test_main_dry_run_writes_the_list_and_deletes_nothing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, self._env(tmp, ''):
            deletes = []
            with mock.patch.object(pm, '_api_factory', return_value=self._api(deletes)):
                self.assertEqual(pm.main(['--out', tmp]), 0)
            self.assertEqual(deletes, [])
            self.assertEqual(json.loads((pathlib.Path(tmp) / 'selected.json').read_text()),
                             [{'branch': 'feat/a', 'sha': 'sa', 'pr_numbers': [7], 'last_commit_date': OLD}])

    def test_main_delete_deletes_only_the_selected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, self._env(tmp, 'delete'):
            deletes = []
            with mock.patch.object(pm, '_api_factory', return_value=self._api(deletes)):
                self.assertEqual(pm.main(['--out', tmp]), 0)
            self.assertEqual(deletes, [f'/repos/{REPO}/git/refs/heads/feat/a'])

    def test_main_with_a_wrong_confirm_raises_before_any_call(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, self._env(tmp, 'Delete'):
            with mock.patch.object(pm, '_api_factory', side_effect=AssertionError('no call')):
                with self.assertRaises(ValueError):
                    pm.main(['--out', tmp])

    def test_main_stops_non_zero_on_a_failed_delete(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, self._env(tmp, 'delete'):
            base = self._api([])
            api = lambda m, p: (500, None) if m == 'DELETE' else base(m, p)  # noqa: E731
            with mock.patch.object(pm, '_api_factory', return_value=api):
                self.assertEqual(pm.main(['--out', tmp]), 1)


class Durability(unittest.TestCase):
    """The record of a delete run survives a crash (S2)."""

    def _run(self, tmp, delete_hook):
        names = ['feat/a', 'feat/b', 'feat/c']
        out, deletes = pathlib.Path(tmp) / 'out', []

        def api(method, path):
            if method == 'DELETE':
                delete_hook(out, pathlib.Path(tmp) / 'sum.md', len(deletes))
                deletes.append(path)
                return 204, None
            if path == f'/repos/{REPO}':
                return 200, {'default_branch': 'main'}
            if '/branches?' in path:
                return 200, [branch(n) for n in names]
            if '/pulls?state=all' in path:
                return 200, [pr(i, n) for i, n in enumerate(names, 1)]
            if '/commits/' in path:
                return 200, {'commit': {'committer': {'date': OLD}, 'author': {'date': OLD}}}
            if '/git/ref/heads/' in path:
                name = urllib.parse.unquote(path.split('/git/ref/heads/')[1])
                return 200, {'object': {'sha': sha_of(name)}}
            if '/pulls?state=open' in path:
                return 200, []
            raise AssertionError(path)
        env = {'GITHUB_REPOSITORY': REPO, 'GH_TOKEN': 'x', 'INPUT_CONFIRM': 'delete', 'INPUT_LIMIT': '10',
               'GITHUB_STEP_SUMMARY': str(pathlib.Path(tmp) / 'sum.md')}
        with mock.patch.dict('os.environ', env), mock.patch.object(pm, '_api_factory', return_value=api):
            code = pm.main(['--out', str(out)])
        return code, out, pathlib.Path(tmp) / 'sum.md'

    def test_the_selected_list_and_summary_exist_before_the_first_delete(self):
        import tempfile
        seen = []

        def hook(out, summary, n):
            seen.append(((out / 'selected.json').exists(), summary.exists() and '| `feat/a` |' in summary.read_text()))
        with tempfile.TemporaryDirectory() as tmp:
            self._run(tmp, hook)
        self.assertEqual(seen, [(True, True)] * 3)

    def test_a_crash_on_the_third_delete_leaves_the_first_two_on_disk(self):
        import tempfile

        def hook(out, summary, n):
            if n == 2:
                raise pm.PruneError('DELETE feat/c: URLError: connection reset')
        with tempfile.TemporaryDirectory() as tmp:
            code, out, summary = self._run(tmp, hook)
            self.assertEqual(code, 1)
            lines = [json.loads(x) for x in (out / 'results.jsonl').read_text().splitlines()]
            self.assertEqual([r['branch'] for r in lines], ['feat/a', 'feat/b'])
            self.assertEqual(len(json.loads((out / 'results.json').read_text())), 2)
            self.assertIn('deleted 2', summary.read_text())

    def test_a_dropped_connection_becomes_a_prune_error(self):
        import urllib.error
        api = pm._api_factory('x')
        for exc in (urllib.error.URLError('reset'), OSError('boom'), ValueError('bad json')):
            with mock.patch('urllib.request.urlopen', side_effect=exc):
                with self.assertRaises(pm.PruneError):
                    api('GET', '/repos/x')

    def test_compare_is_contained_only_when_identical_or_behind(self):
        for status, want in (('identical', True), ('behind', True), ('ahead', False), ('diverged', False)):
            got = pm.contained_in_default(lambda m, p, st=status: (200, {'status': st}), REPO, 'main')('abc')
            self.assertEqual(got, want, status)
        with self.assertRaises(pm.PruneError):
            pm.contained_in_default(lambda m, p: (404, None), REPO, 'main')('abc')


class Workflow(unittest.TestCase):
    def setUp(self):
        self.doc = yaml.safe_load((ROOT / '.github/workflows/prune-merged-branches.yml').read_text(encoding='utf-8'))
        self.job = self.doc['jobs']['prune']

    def test_only_manual_dispatch(self):
        triggers = self.doc.get('on', self.doc.get(True))
        self.assertEqual(set(triggers), {'workflow_dispatch'})
        self.assertEqual(set(triggers['workflow_dispatch']['inputs']), {'confirm', 'limit'})
        self.assertEqual(triggers['workflow_dispatch']['inputs']['confirm']['default'], '')

    def test_permissions_at_job_level_only_and_bounded(self):
        self.assertNotIn('permissions', self.doc)
        self.assertEqual(self.job['permissions'], {'contents': 'write', 'pull-requests': 'read'})
        self.assertEqual(self.job['runs-on'], 'ubuntu-latest')
        self.assertEqual(self.job['timeout-minutes'], 20)
        self.assertFalse(self.doc['concurrency']['cancel-in-progress'])
        self.assertTrue(self.doc['concurrency']['group'])

    def test_the_checkout_is_the_default_branch_not_the_dispatched_one(self):
        checkout = next(x for x in self.job['steps'] if str(x.get('uses', '')).startswith('actions/checkout'))
        self.assertEqual(checkout['with']['ref'], '${{ github.event.repository.default_branch }}')
        self.assertIs(checkout['with']['persist-credentials'], False)

    def test_no_input_is_pasted_into_a_shell_line(self):
        for step in self.job['steps']:
            self.assertNotIn('${{', step.get('run', ''), step.get('name'))

    def test_the_record_is_uploaded_even_when_the_run_fails_and_a_missing_one_is_an_error(self):
        upload = next(x for x in self.job['steps'] if str(x.get('uses', '')).startswith('actions/upload-artifact'))
        self.assertEqual(upload['if'], 'always()')
        self.assertEqual(upload['with']['if-no-files-found'], 'error')

    def test_no_secret_but_the_github_token(self):
        text = (ROOT / '.github/workflows/prune-merged-branches.yml').read_text(encoding='utf-8')
        self.assertEqual(sorted(set(__import__('re').findall(r'secrets\.(\w+)', text))), ['GITHUB_TOKEN'])


if __name__ == '__main__':
    unittest.main()
