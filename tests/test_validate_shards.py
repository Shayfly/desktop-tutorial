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
    @classmethod
    def setUpClass(cls):
        cls.tests = U.discover()
        cls.n = _shards()

    def test_the_union_of_the_shards_is_the_whole_suite_without_duplicates(self):
        everything = [t.id() for t in self.tests]
        self.assertGreater(len(everything), 1000)                       # the real suite, not an empty discovery
        picked = [t.id() for i in range(1, self.n + 1) for t in U.select(self.tests, i, self.n)]
        self.assertEqual(Counter(picked), Counter(everything))          # same tests, same multiplicity: none lost, none twice

    def test_every_file_is_in_exactly_one_shard_and_no_shard_is_empty(self):
        shard_of = U.partition(self.tests, self.n)
        self.assertEqual(set(shard_of), {U.key_of(t) for t in self.tests})
        self.assertEqual(set(shard_of.values()), set(range(1, self.n + 1)))
        for i in range(1, self.n + 1):
            files = {U.key_of(t) for t in U.select(self.tests, i, self.n)}
            self.assertEqual(files, {k for k, s in shard_of.items() if s == i}, i)

    def test_this_file_is_itself_in_a_shard(self):
        self.assertIn('tests/test_validate_shards.py', U.partition(self.tests, self.n))


class TheRequiredCheckKeepsItsName(unittest.TestCase):
    def setUp(self):
        self.jobs = _workflow()['jobs']

    def test_validate_waits_for_every_job_and_runs_even_when_one_failed(self):
        validate = self.jobs['validate']
        self.assertNotIn('name', validate)                              # the check run is named after the job id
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

    def test_the_time_limit_is_unchanged_and_nothing_swallows_a_failure(self):
        for name, job in self.jobs.items():
            self.assertEqual(job['timeout-minutes'], 25, name)          # the owner's rule: never raise the limit
            self.assertNotIn('continue-on-error', job, name)
            for step in job['steps']:
                self.assertNotIn('continue-on-error', step, (name, step.get('name')))
        self.assertNotIn('|| true', WORKFLOW.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
