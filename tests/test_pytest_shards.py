"""2026-11-28: the required `test` job of v24-ci took 15-17.6 min on main and was cancelled at the 20:00 policy maximum
on five PRs (#558 #565 #567 #568 #570; job 141058263936: 19 min 42 s of it in the one pytest step). The suite now runs as
`tests-shard` jobs (`pytest --ci-shard=I/N`); `test` keeps its name, waits for them and runs the gates on the merged
report. These tests pin that split on the real code: the real --ci-shard plugin, the real merge script, the real workflow."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import ci_shard, merge_junit  # noqa: E402

JOBS = yaml.safe_load((ROOT / '.github/workflows/v24-ci.yml').read_text(encoding='utf-8'))['jobs']
SOME_FILES = ['tests/test_ci_junit_report.py', 'tests/test_ci_test_coverage.py',
              'tests/test_ci_workflow_concurrency.py']


class Partition(unittest.TestCase):
    def test_every_file_lands_in_exactly_one_shard_and_the_load_is_balanced(self):
        sizes = {f'f{i}.py': 100 + (i * 37) % 900 for i in range(60)}
        got = ci_shard.assign(sizes, 4)
        self.assertEqual(set(got), set(sizes))
        self.assertEqual(set(got.values()), {1, 2, 3, 4})
        loads = [sum(sizes[f] for f, k in got.items() if k == s) for s in (1, 2, 3, 4)]
        self.assertLess(max(loads) - min(loads), 1000)
        self.assertEqual(got, ci_shard.assign(dict(reversed(list(sizes.items()))), 4))   # deterministic

    def test_a_bad_spec_raises_there_is_no_silent_default(self):
        for bad in ('', '5/4', '0/4', '1/0', 'x', '1-4', '1/2/3'):
            with self.subTest(spec=bad), self.assertRaises(ValueError):
                ci_shard.parse(bad)
        self.assertEqual(ci_shard.parse('3/4'), (3, 4))


class RealOption(unittest.TestCase):
    def _collect(self, *extra):
        files = [f for f in SOME_FILES if (ROOT / f).exists()]
        p = subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider', '-p', 'scripts.ci_shard_plugin', *extra, *files],
                           cwd=ROOT, capture_output=True, text=True)
        return p, {l for l in p.stdout.splitlines() if '::' in l}

    def test_the_shards_together_collect_exactly_the_unsharded_set_with_no_overlap(self):
        p, everything = self._collect()
        self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr[-800:])
        self.assertGreater(len(everything), 10)
        seen: list[str] = []
        for i in (1, 2, 3):
            q, part = self._collect(f'--ci-shard={i}/3')
            self.assertIn(q.returncode, (0, 5), q.stdout[-800:] + q.stderr[-800:])
            seen += sorted(part)
        self.assertEqual(sorted(set(seen)), sorted(everything))
        self.assertEqual(len(seen), len(set(seen)), 'a test is in two shards')

    def test_a_bad_shard_value_fails_the_run(self):
        p, _ = self._collect('--ci-shard=9/4')
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('--ci-shard', p.stdout + p.stderr)


class Merge(unittest.TestCase):
    def _report(self, d, name, tests):
        path = Path(d) / name
        path.write_text(f'<testsuites><testsuite name="pytest" tests="{tests}" failures="0" errors="0" skipped="0">'
                        + ''.join(f'<testcase classname="tests.test_x" name="t{i}"/>' for i in range(tests))
                        + '</testsuite></testsuites>', encoding='utf-8')
        return str(path)

    def test_merge_keeps_every_testcase(self):
        with tempfile.TemporaryDirectory() as d:
            out = merge_junit.merge([self._report(d, 'a.xml', 2), self._report(d, 'b.xml', 3)], 2)
            self.assertEqual(len(list(out.iter('testcase'))), 5)

    def test_a_missing_shard_report_or_an_empty_one_fails_loudly(self):
        with tempfile.TemporaryDirectory() as d:
            a = self._report(d, 'a.xml', 2)
            with self.assertRaises(SystemExit):
                merge_junit.merge([a], 2)
            with self.assertRaises(SystemExit):
                merge_junit.merge([a, self._report(d, 'empty.xml', 0)], 2)
            (Path(d) / 'bad.xml').write_text('<testsuites', encoding='utf-8')
            with self.assertRaises(SystemExit):
                merge_junit.merge([a, str(Path(d) / 'bad.xml')], 2)
            with self.assertRaises(SystemExit):
                merge_junit.merge([a, str(Path(d) / 'missing.xml')], 2)


def _gate():
    return next(s for s in JOBS['test']['steps'] if s.get('name') == 'Every pytest shard must have succeeded')


def _merge_step():
    return next(s for s in JOBS['test']['steps'] if s.get('run', '').startswith('python scripts/merge_junit.py'))


def _shard_pytest_step():
    return next(s for s in JOBS['tests-shard']['steps'] if 'scripts.ci_shard_plugin' in s.get('run', ''))


class WorkflowSplit(unittest.TestCase):
    def test_required_check_name_is_kept_and_it_waits_for_the_shards(self):
        test = JOBS['test']
        self.assertEqual(test['needs'], 'tests-shard')
        self.assertEqual(test['if'], 'always()')      # a skipped required check reads as passing
        gate = _gate()
        self.assertIn('SHARDS_RESULT" = "success"', gate['run'])      # red on failure, cancelled AND skipped
        self.assertEqual(gate['env']['SHARDS_RESULT'], '${{ needs.tests-shard.result }}')
        self.assertNotIn('name', test)                # the check is named by the job key: `test`

    def test_no_step_level_if_can_skip_the_gate_the_merge_or_the_shards_pytest(self):
        # 2026-11-28, review of #576: a failed shard used to skip the merge, the report upload and the guardian, and the
        # published report then claimed "pytest did not finish". The assertion is the last step, `if: always()`; the
        # steps that make the report carry no `if` that could skip them. An `if` there is a way to read red as green.
        self.assertEqual(_gate().get('if'), 'always()')
        self.assertIs(JOBS['test']['steps'][-1], _gate())             # last: the steps before it run on a failed shard
        for step in (_merge_step(), _shard_pytest_step()):
            self.assertIn(step.get('if'), (None, 'always()'), step.get('name') or step.get('run'))
        for step in JOBS['test']['steps']:                            # the report of a failed shard is kept and judged
            if step.get('with', {}).get('name') == 'pytest-report' or 'meta regression' in step.get('run', ''):
                self.assertEqual(step.get('if'), 'always()', step.get('name') or step.get('run'))

    def test_the_published_report_names_the_missing_shards_instead_of_blaming_pytest(self):
        pub = JOBS['publish-report']
        self.assertEqual(pub['needs'], ['tests-shard', 'test'])
        text = '\n'.join(s.get('run', '') for s in pub['steps'])
        self.assertNotIn('before pytest finished', text)             # false when a shard failed its tests
        self.assertIn('produced no report', text)
        self.assertIn("shard-reports/pytest-report-shard-{n}/pytest-report.xml", text)
        self.assertTrue(any(str(s.get('with', {}).get('pattern', '')) == 'pytest-report-shard-*' for s in pub['steps']))

    def test_the_shards_run_the_whole_suite_in_parallel_and_fail_loudly(self):
        shard = JOBS['tests-shard']
        self.assertEqual(shard['strategy']['matrix']['shard'], [1, 2, 3, 4])
        self.assertFalse(shard['strategy']['fail-fast'])
        runs = [s.get('run', '') for s in shard['steps']]
        self.assertIn('python -m pytest -q -p scripts.ci_shard_plugin --ci-shard=${{ matrix.shard }}/4 --junitxml=pytest-report.xml', runs)
        for job in ('test', 'tests-shard'):
            self.assertLessEqual(JOBS[job]['timeout-minutes'], 20)
            self.assertNotIn('continue-on-error', JOBS[job])
            for step in JOBS[job]['steps']:
                self.assertNotIn('continue-on-error', step)
                self.assertNotIn('|| true', step.get('run', ''))
        self.assertNotIn('pytest -q --junitxml=pytest-report.xml', '\n'.join(s.get('run', '') for s in JOBS['test']['steps']))

    def test_test_merges_every_shard_report_before_any_gate_reads_it(self):
        steps = JOBS['test']['steps']
        runs = [s.get('run', '') for s in steps]
        merge = next(i for i, r in enumerate(runs) if r.startswith('python scripts/merge_junit.py pytest-report.xml --expect 4'))
        for n in (1, 2, 3, 4):
            self.assertIn(f'shard-reports/pytest-report-shard-{n}/pytest-report.xml', runs[merge])
        for gate in ('meta regression pytest-report.xml', 'python scripts/run_international_gate.py'):
            self.assertLess(merge, next(i for i, r in enumerate(runs) if gate in r))
        up = [s for s in steps if s.get('with', {}).get('name') == 'pytest-report']
        self.assertEqual(len(up), 1)                   # publish-report reads this artifact name
        shard_up = [s for s in JOBS['tests-shard']['steps'] if str(s.get('with', {}).get('name', '')).startswith('pytest-report-shard-')]
        self.assertEqual(len(shard_up), 1)


if __name__ == '__main__':
    unittest.main()
