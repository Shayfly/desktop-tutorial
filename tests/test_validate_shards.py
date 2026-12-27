"""The required `validate` check runs its unit tests as parallel shards (V11 Overlay CI, 2026-12-20).

Every discovered test runs in exactly one shard, and `validate` keeps its name and is red unless every job succeeded.
See scripts/unittest_shard.py and .github/workflows/v11-overlay-ci.yml.
"""
from __future__ import annotations

import sys
import unittest
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import unittest_shard as U  # noqa: E402

WORKFLOW = ROOT / '.github' / 'workflows' / 'v11-overlay-ci.yml'


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))


def _shards() -> int:
    return len(_workflow()['jobs']['validate-shard']['strategy']['matrix']['shard'])


class EveryTestRunsExactlyOnce(unittest.TestCase):
    """Cheap by design: the split is computed from the file list (no import). The full discovery runs only in CI, where
    every shard checks that each discovered file is in that list (`shard_of_test` raises otherwise)."""

    def setUp(self):
        self.n = _shards()

    def test_the_union_of_the_shards_is_the_whole_file_list_without_duplicates(self):
        everything = U.files()
        self.assertGreater(len(everything), 500)                        # the real tests/ tree, not an empty walk
        self.assertEqual(len(everything), len(set(everything)))
        shard_of = U.partition(self.n)
        self.assertEqual(set(shard_of.values()), set(range(1, self.n + 1)))   # no shard is empty
        # through select(), with each file standing for its tests (the review of c2b528be: the union must go through
        # the function the shards run, not the partition alone)
        from unittest import mock
        with mock.patch.object(U, 'key_of', lambda t: t):
            picked = [k for i in range(1, self.n + 1) for k in U.select(everything, i, self.n)]
        self.assertEqual(Counter(picked), Counter(everything))          # every file in exactly one shard

    def test_the_file_list_follows_discovery_into_packages_only(self):
        everything = set(U.files())
        self.assertIn('tests/test_validate_shards.py', everything)
        self.assertTrue(any(k.startswith('tests/integration/') for k in everything))   # a package (__init__.py)
        self.assertFalse(any(k.startswith('tests/fixtures/') for k in everything))     # not a package: unittest skips it

    def test_every_test_of_a_suite_lands_in_exactly_one_shard(self):
        loader = unittest.TestLoader()
        suite = U.flatten(loader.loadTestsFromModule(sys.modules[__name__]))
        suite += U.flatten(loader.loadTestsFromName('no_such_test_module_for_the_shard_check'))   # a failed import
        picked = [t.id() for i in range(1, self.n + 1) for t in U.select(suite, i, self.n)]
        self.assertEqual(Counter(picked), Counter(t.id() for t in suite))

    def test_real_discovery_of_real_modules_lands_in_the_split(self):
        # the coordinator, 2026-12-23: the file list must equal what discovery loads. A full discovery costs ~15 s inside
        # AcceptanceW's 570 s budget, so this checks real unittest discovery on real modules (one top-level, one in a
        # package) against the split; every CI shard still checks the whole discovery (shard_of_test raises).
        loader = unittest.TestLoader()
        top = U.flatten(loader.discover(str(ROOT / 'tests'), pattern='test_validate_shards.py'))
        pkg = U.flatten(loader.discover(str(ROOT / 'tests'), pattern='test_live_model.py'))
        self.assertTrue(top and pkg)
        self.assertTrue(any(U.key_of(t).startswith('tests/integration/') for t in pkg))
        suite = top + pkg
        picked = [t.id() for i in range(1, self.n + 1) for t in U.select(suite, i, self.n)]   # LookupError if dropped
        self.assertEqual(Counter(picked), Counter(t.id() for t in suite))

    def test_a_failed_import_in_a_shards_own_discovery_fails_that_shard(self):
        # the review of c2b528be: a module that fails to import only in one shard's run must not be swallowed
        from unittest import mock
        import io
        import contextlib

        class Ok(unittest.TestCase):
            def test_ok(self):
                pass
        ok = Ok('test_ok')
        failed = U.flatten(unittest.TestLoader().loadTestsFromName('no_such_module_for_the_import_check'))
        self.assertEqual(U.import_failures([ok] + failed), [failed[0].id()])
        for i in range(1, self.n + 1):
            out = io.StringIO()
            with mock.patch.object(U, 'discover', return_value=[ok] + failed), \
                    mock.patch.object(U, 'unimported_files', return_value=[]), \
                    mock.patch.object(U, 'select', return_value=[ok]), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(U.main([f'{i}/{self.n}']), 1, i)
            self.assertIn('did not import in this shard', out.getvalue())
            self.assertIn('no_such_module_for_the_import_check', out.getvalue().split('did not import', 1)[1])  # the cause

    def test_the_shards_discovery_is_the_whole_default_discovery(self):
        # the review of 4f4fb0a9: nothing ran the real discover(); a narrower pattern passed every test
        from unittest import mock
        with mock.patch.object(unittest.TestLoader, 'discover', autospec=True, return_value=unittest.TestSuite()) as d:
            self.assertEqual(U.discover(), [])
        (_, start), kwargs = d.call_args[0], d.call_args[1]
        self.assertEqual(start, str(ROOT / 'tests'))
        self.assertEqual(kwargs, {})                                    # unittest's defaults: pattern test*.py

    def test_a_listed_file_the_discovery_did_not_import_is_found(self):
        from unittest import mock
        listed = ['tests/test_validate_shards.py', 'tests/test_not_imported_for_the_check.py', 'tests/test-not-a-module.py']
        with mock.patch.object(U, 'files', return_value=listed):
            self.assertEqual(U.unimported_files([]), ['tests/test_not_imported_for_the_check.py'])
            skipped = type('ModuleSkipped', (unittest.TestCase,), {'test_not_imported_for_the_check': lambda self: None})
            self.assertEqual(U.unimported_files([skipped('test_not_imported_for_the_check')]), [])

    def test_a_shard_whose_discovery_skipped_a_listed_file_fails(self):
        from unittest import mock
        import io
        import contextlib

        class Ok(unittest.TestCase):
            def test_ok(self):
                pass
        ok = Ok('test_ok')
        out = io.StringIO()
        with mock.patch.object(U, 'discover', return_value=[ok]), mock.patch.object(U, 'select', return_value=[ok]), \
                mock.patch.object(U, 'files', return_value=['tests/test_not_imported_for_the_check.py']), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(U.main([f'1/{self.n}']), 1)
        self.assertIn('did not import it', out.getvalue())

    def test_a_discovered_file_missing_from_the_list_is_an_error(self):
        test = unittest.TestLoader().loadTestsFromName(__name__ + '.EveryTestRunsExactlyOnce.setUp'.rsplit('.', 1)[0])
        one = U.flatten(test)[0]
        with self.assertRaises(LookupError):
            U.shard_of_test(one, {})


class TheRequiredCheckKeepsItsName(unittest.TestCase):
    def setUp(self):
        self.jobs = _workflow()['jobs']

    def test_validate_waits_for_every_job_and_runs_even_when_one_failed(self):
        validate = self.jobs['validate']
        self.assertNotIn('name', validate)                              # the check run is named after the job id
        self.assertNotIn('strategy', validate)                          # a matrix would rename it validate (1) ...
        self.assertEqual(sorted(validate['needs']), ['validate-checks', 'validate-shard'])
        self.assertEqual(validate['if'], 'always()')                    # a skipped required check reads as passing
        run = '\n'.join(step.get('run', '') for step in validate['steps'])
        env = {k: v for step in validate['steps'] for k, v in (step.get('env') or {}).items()}
        self.assertEqual(env['CHECKS_RESULT'], '${{ needs.validate-checks.result }}')
        self.assertEqual(env['SHARDS_RESULT'], '${{ needs.validate-shard.result }}')
        self.assertIn('[ "$CHECKS_RESULT" != "success" ]', run)
        self.assertIn('[ "$SHARDS_RESULT" != "success" ]', run)
        self.assertIn('exit 1', run)

    def test_the_shard_command_matches_the_matrix(self):
        shard = self.jobs['validate-shard']
        self.assertIs(shard['strategy']['fail-fast'], False)
        n = len(shard['strategy']['matrix']['shard'])
        self.assertEqual(shard['strategy']['matrix']['shard'], list(range(1, n + 1)))
        runs = [s['run'] for s in shard['steps'] if 'unittest_shard' in s.get('run', '')]
        self.assertEqual(runs, ['python tools/netns_run.py -- python -m scripts.unittest_shard ${{ matrix.shard }}/%d' % n])
        unit = [s for s in shard['steps'] if 'unittest_shard' in s.get('run', '')][0]
        self.assertEqual(unit['env']['OMNI_TEST_REQUIRE_NETNS'], '1')   # C34: no network for the unit tests
        self.assertEqual(unit['env']['OMNI_M4_ACCEPTANCE_W_DISCOVERY'], '1')   # AcceptanceW does not re-run the suite
        sysctl = [s for s in shard['steps'] if s.get('name') == 'Allow unprivileged network namespaces (C34)']
        self.assertEqual(len(sysctl), 1)
        self.assertIn('sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0', sysctl[0]['run'])
        names = [s.get('name') for s in shard['steps']]
        self.assertLess(names.index('Allow unprivileged network namespaces (C34)'), names.index(unit['name']))

    def test_the_time_limit_is_unchanged_and_nothing_swallows_a_failure(self):
        for name, job in self.jobs.items():
            self.assertEqual(job['timeout-minutes'], 25, name)          # the owner's rule: never raise the limit
            self.assertNotIn('continue-on-error', job, name)
            for step in job['steps']:
                self.assertNotIn('continue-on-error', step, (name, step.get('name')))
        self.assertNotIn('|| true', WORKFLOW.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
