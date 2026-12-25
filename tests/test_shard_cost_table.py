"""The tests-shard jobs are balanced by measured seconds per test file, not by file size (CI performance, 2026-12-21).

By size the slowest shard of a run took 2.6 times the fastest in the median and 4 in the 90th percentile
(docs/ops/ci-performance-baseline.md, 190 + 206 + 69 first-attempt runs of v24-ci, 4 to 20 December), and on 2026-12-20
shard 3 hit the 20-minute timeout of the job while shards 2 and 4 finished in 7 and 4.5. The committed table
scripts/ci_shard_costs.json is the measured seconds of one full run; scripts/ci_shard_plugin.py reads it."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import ci_shard, ci_shard_costs_refresh  # noqa: E402
from scripts.ci_test_coverage import SHARDS  # noqa: E402

TABLE = ROOT / 'scripts' / 'ci_shard_costs.json'
SOME = ['tests/test_site_auth_v2.py', 'tests/test_free_conversation_writer.py', 'tests/test_led_conversation.py',
        'tests/test_web_rendition.py', 'tests/test_page_image_weight.py', 'tests/test_ci_junit_report.py',
        'tests/test_pytest_shards.py', 'tests/test_ci_scope.py']


def seconds(sizes, costs):
    """The measured seconds of every file, computed here and not by the code under test: a file the table lacks is new."""
    rates = sorted(costs[f] / max(sizes[f], 1) for f in sizes if f in costs)
    rate = rates[len(rates) // 2]
    return {f: costs[f] if f in costs else sizes[f] * rate for f in sizes}


def real_files():
    """The test files the committed table lists: a file added after the last refresh is new and is not part of the
    balance measure (the toy tests cover how a new file is weighed), so that the measure does not move with every PR."""
    known = ci_shard.load_costs(TABLE)
    return sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / 'tests').glob('test_*.py')
                  if p.relative_to(ROOT).as_posix() in known)


# (bytes, measured seconds) of twelve test files on 2026-12-23. Fixed here: by size alone the split of the whole suite moves almost at random with
# every edit of a test file (on that day it failed in 52 of 300 random edits of five files), so the comparison cannot read the files.
MEASURED = {'site_auth_v2': (34790, 119.15), 'game_free_motion': (9776, 107.57), 'free_conversation_writer': (88373, 72.22), 'auto_repair_e2e': (11780, 65.44),
            'g8_runtime_load': (7035, 53.88), 'led_conversation': (93775, 52.99), 'intake_lead': (17195, 31.3), 'click_flow': (86916, 9.18),
            'site_crew_design': (65758, 8.1), 'site_art': (73892, 5.42), 'hero_video': (65163, 3.3), 'review4_handles': (69985, 2.75)}


class Balance(unittest.TestCase):
    def test_the_slowest_shard_is_within_fifteen_percent_of_the_mean_on_the_real_files(self):
        costs = ci_shard.load_costs(TABLE)
        sizes = {f: (ROOT / f).stat().st_size for f in real_files()}
        w = seconds(sizes, costs)
        shard_of = ci_shard.assign(sizes, len(SHARDS), costs)       # the shards the workflow runs (scripts/ci_test_coverage.py)
        self.assertEqual(set(shard_of), set(sizes))
        load = [sum(w[f] for f, k in shard_of.items() if k == s) for s in SHARDS]
        self.assertLess(max(load), 1.15 * sum(load) / len(SHARDS), load)

    def test_by_size_the_same_files_are_far_less_balanced_which_is_what_the_table_fixes(self):
        sizes, costs = ({f: v[i] for f, v in MEASURED.items()} for i in (0, 1))

        def slowest_to_mean(shard_of):
            load = [sum(costs[f] for f, k in shard_of.items() if k == s) for s in (1, 2, 3, 4)]
            return max(load) / (sum(load) / 4)
        self.assertGreater(slowest_to_mean(ci_shard.assign(sizes, 4)), 1.3)               # 2.34
        self.assertLess(slowest_to_mean(ci_shard.assign(sizes, 4, costs)), 1.15)          # 1.05

    def test_a_new_file_is_placed_once_at_the_size_weight_and_never_dropped(self):
        costs = {'a.py': 10.0, 'b.py': 10.0, 'c.py': 20.0}
        sizes = {'a.py': 1000, 'b.py': 1000, 'c.py': 2000, 'new.py': 4000}
        w = ci_shard.weights(sizes, costs)
        self.assertAlmostEqual(w['new.py'], 40.0)          # 0.01 s per byte, the median of the known files
        got = ci_shard.assign(sizes, 2, costs)
        self.assertEqual(set(got), set(sizes))
        self.assertEqual(got['new.py'], 1)                 # the heaviest goes first
        self.assertEqual(got, ci_shard.assign(dict(reversed(list(sizes.items()))), 2, costs))

    def test_no_costs_is_the_old_behaviour_by_size(self):
        sizes = {'a.py': 5, 'b.py': 3, 'c.py': 3, 'd.py': 1}
        self.assertEqual(ci_shard.assign(sizes, 2), ci_shard.assign(sizes, 2, None))
        self.assertEqual(ci_shard.weights(sizes, None), {k: float(v) for k, v in sizes.items()})


class Table(unittest.TestCase):
    def _load(self, text):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 't.json'
            p.write_text(text, encoding='utf-8')
            return ci_shard.load_costs(p)

    def test_a_missing_empty_negative_or_malformed_table_raises_there_is_no_silent_default(self):
        for text in ('', '{', '[]', '{"costs": {}}', '{"costs": []}', '{"costs": {"a.py": -1}}', '{"costs": {"a.py": "x"}}',
                     '{"other": {"a.py": 1}}', '{"costs": {"a.py": NaN}}', '{"costs": {"a.py": Infinity}}',
                     '{"costs": {"a.py": "1.5"}}', '{"costs": {"a.py": true}}', '{"costs": {"a.py": 1, "a.py": 2}}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self._load(text)
        with self.assertRaises(ValueError):
            ci_shard.load_costs(ROOT / 'scripts' / 'no_such_table.json')
        self.assertEqual(self._load('{"costs": {"a.py": 1.5}}'), {'a.py': 1.5})

    def test_the_committed_table_lists_the_heavy_files_and_every_cost_is_positive(self):
        costs = ci_shard.load_costs(TABLE)
        self.assertGreater(len(costs), 400)
        self.assertGreater(sum(costs.values()), 1000)
        self.assertTrue(all(v > 0 for v in costs.values()))
        self.assertGreater(max(costs.values()), 100)

    def test_the_refresh_script_sums_the_testcase_times_per_file_and_refuses_an_empty_report(self):
        xml = ('<testsuites><testsuite>'
               '<testcase classname="tests.test_ci_scope.CIScopeTests" name="a" time="1.25"/>'
               '<testcase classname="tests.test_ci_scope.CIScopeTests" name="b" time="0.75"/>'
               '<testcase classname="tests.test_pytest_shards.Partition" name="c" time="3"/>'
               '</testsuite></testsuites>')
        empty = '<testsuites><testsuite/></testsuites>'
        with tempfile.TemporaryDirectory() as d:
            a, b = pathlib.Path(d) / 'a.xml', pathlib.Path(d) / 'b.xml'
            a.write_text(xml, encoding='utf-8')
            b.write_text(empty, encoding='utf-8')
            self.assertEqual(ci_shard_costs_refresh.costs([a]),
                             {'tests/test_ci_scope.py': 2.0, 'tests/test_pytest_shards.py': 3.0})
            with self.assertRaises(ValueError):
                ci_shard_costs_refresh.costs([b])


class LogMode(unittest.TestCase):
    def test_log_mode_prints_one_line_per_file_for_a_refresh_from_the_job_log(self):
        xml = ('<testsuites><testsuite><testcase classname="tests.test_ci_scope.CIScopeTests" name="a" time="1.5"/>'
               '</testsuite></testsuites>')
        with tempfile.TemporaryDirectory() as d:
            r = pathlib.Path(d) / 'r.xml'
            r.write_text(xml, encoding='utf-8')
            p = subprocess.run([sys.executable, str(ROOT / 'scripts/ci_shard_costs_refresh.py'), '--log', str(r)],
                               capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(lines[0], 'CI-SHARD-COST tests/test_ci_scope.py 1.5')
        self.assertTrue(lines[1].startswith('::notice title=ci shard cost::0 of 1 test files'), lines)


class Rate(unittest.TestCase):
    def test_a_new_file_is_weighed_at_the_median_seconds_per_byte_not_the_first_or_the_mean(self):
        costs = {'a.py': 1.0, 'b.py': 20.0, 'c.py': 300.0}          # 0.001, 0.02 and 0.3 s per byte: median 0.02
        sizes = {'a.py': 1000, 'b.py': 1000, 'c.py': 1000, 'new.py': 1000}
        self.assertAlmostEqual(ci_shard.weights(sizes, costs)['new.py'], 20.0)


class Refresh(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / 'scripts/ci_shard_costs_refresh.py'), *args],
                              capture_output=True, text=True, cwd=ROOT)

    def _report(self, d, body):
        p = pathlib.Path(d) / 'r.xml'
        p.write_text('<testsuites><testsuite>' + body + '</testsuite></testsuites>', encoding='utf-8')
        return str(p)

    def test_a_testcase_without_a_file_raises_when_the_table_is_written_and_is_left_out_with_a_warning_in_the_log_mode(self):
        body = ('<testcase classname="tests.test_ci_scope.CIScopeTests" name="a" time="1.5"/>'
                '<testcase classname="" name="module_level_skip" time="0.01"/>'
                '<testcase classname="no.such.module.Klass" name="b" time="2"/>')
        with tempfile.TemporaryDirectory() as d:
            r = self._report(d, body)
            with self.assertRaises(ValueError):
                ci_shard_costs_refresh.costs([r])
            log = self._run('--log', r)
        self.assertEqual(log.returncode, 0, log.stderr)
        self.assertIn('CI-SHARD-COST tests/test_ci_scope.py 1.5', log.stdout)
        self.assertEqual(log.stdout.count('::warning title=ci shard cost::'), 2)
        self.assertIn('0 of 1 test files of this shard are not in the cost table; 2 testcase(s) without a file', log.stdout)

    def test_the_log_mode_counts_the_files_the_table_does_not_know(self):
        with tempfile.TemporaryDirectory() as d:
            r = self._report(d, '<testcase classname="tests.test_shard_cost_table.LogMode" name="a" time="1"/>')
            known = ci_shard.load_costs(TABLE)
            out = self._run('--log', r).stdout
        self.assertIn(('0' if 'tests/test_shard_cost_table.py' in known else '1') + ' of 1 test files', out)

    def test_an_unknown_flag_is_an_error_not_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            r = self._report(d, '<testcase classname="tests.test_ci_scope.CIScopeTests" name="a" time="1"/>')
            for bad in ('--wrtie', '--logg', '--x'):
                with self.subTest(flag=bad):
                    p = self._run(bad, r)
                    self.assertNotEqual(p.returncode, 0)
                    self.assertIn('unknown flag', p.stderr)
            self.assertNotEqual(self._run('--write', '--log', r).returncode, 0)


class FromLog(unittest.TestCase):
    def _logs(self, d, *texts):
        paths = []
        for i, t in enumerate(texts):
            p = pathlib.Path(d) / f'{i}.txt'
            p.write_text(t, encoding='utf-8')
            paths.append(p)
        return paths

    @staticmethod
    def _shard(i, n=2):
        return f'2026-12-21T10:00:00.0Z python -m pytest -q -p scripts.ci_shard_plugin --ci-shard={i}/{n} --junitxml=r.xml\n'

    @classmethod
    def _ok(cls, i, n, *costs):
        """The log of a green shard: its pytest line, one CI-SHARD-COST line per file, and the notice the step prints."""
        return (cls._shard(i, n) + ''.join(f'2026-12-21T10:00:00.1Z CI-SHARD-COST {f} {sec}\n' for f, sec in costs)
                + f'::notice title=ci shard cost::0 of {len(costs)} test files of this shard are not in the cost table\n')

    def test_the_table_is_rebuilt_from_the_job_logs_of_the_four_shards(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = self._logs(d,
                              self._ok(1, 2, ('tests/test_ci_scope.py', 1.5)) + 'noise\n',
                              self._ok(2, 2, ('tests/test_pytest_shards.py', 3), ('tests/test_deleted_long_ago.py', 9)))
            gone = []
            self.assertEqual(ci_shard_costs_refresh.from_logs([a, b], gone),
                             {'tests/test_ci_scope.py': 1.5, 'tests/test_pytest_shards.py': 3.0})
            self.assertEqual(gone, ['tests/test_deleted_long_ago.py'])          # named, not dropped silently

    def test_a_real_job_log_is_accepted_in_the_stored_form_and_in_the_raw_form(self):
        # tests/fixtures/ci_logs/tests_shard_1_of_4_real.txt is the real log of shard 1 of run 50782165782 (job 156746455151),
        # cut to the pytest command line, its 207 CI-SHARD-COST lines and the notice. GitHub stores the workflow command
        # `::notice title=..::text` as `##[notice]text`: a parser tested only on the raw form rejects every real log.
        real = (ROOT / 'tests/fixtures/ci_logs/tests_shard_1_of_4_real.txt').read_text(encoding='utf-8')
        self.assertIn('##[notice]0 of 207 test files', real)
        self.assertNotIn('::notice title=', real)
        self.assertEqual(real.count('CI-SHARD-COST '), 207)
        with tempfile.TemporaryDirectory() as d:
            rest = [self._ok(i, 4, (f, 1.0)) for i, f in ((2, 'tests/test_pytest_shards.py'), (3, 'tests/test_ci_scope.py'),
                                                          (4, 'tests/test_ci_junit_report.py'))]
            for name, text in (('stored', real), ('raw', real.replace('##[notice]', '::notice title=ci shard cost::'))):
                with self.subTest(form=name):
                    logs = self._logs(d, text, *rest)
                    gone = []
                    out = ci_shard_costs_refresh.from_logs(logs, gone)
                    self.assertGreaterEqual(len(out) + len(gone), 207)
                    self.assertIn('tests/test_ci_scope.py', out)

    def test_a_file_on_two_shards_or_logs_without_a_line_raise(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = self._logs(d, self._ok(1, 2, ('tests/test_ci_scope.py', 1.5)),
                              self._ok(2, 2, ('tests/test_ci_scope.py', 2)))
            with self.assertRaises(ValueError):
                ci_shard_costs_refresh.from_logs([a, b])
            (c,) = self._logs(d, self._shard(1, 1) + 'no cost line here\n')      # every shard covered, still no line
            with self.assertRaises(ValueError):
                ci_shard_costs_refresh.from_logs([c])
            (all_gone,) = self._logs(d, self._ok(1, 1, ('tests/test_deleted_long_ago.py', 9)))   # lines, but no file is left
            with self.assertRaises(ValueError):
                ci_shard_costs_refresh.from_logs([all_gone])

    def test_the_log_of_a_failed_shard_raises_and_names_the_log(self):
        # a failed shard prints its --ci-shard line but, the cost step running only on success, no cost line and no notice
        with tempfile.TemporaryDirectory() as d:
            failed, good = self._logs(d, self._shard(1, 2) + 'FAILED tests/test_x.py::t\n',
                                      self._ok(2, 2, ('tests/test_pytest_shards.py', 3)))
            with self.assertRaises(ValueError) as cm:
                ci_shard_costs_refresh.from_logs([failed, good])
            self.assertIn(str(failed), str(cm.exception))
            self.assertIn('no CI-SHARD-COST line', str(cm.exception))

    def test_a_log_whose_cost_lines_differ_from_its_notice_raises_with_both_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            two_files = (('tests/test_ci_scope.py', 1.5), ('tests/test_pytest_shards.py', 3))
            cut = self._ok(1, 1, *two_files).replace('CI-SHARD-COST tests/test_pytest_shards.py 3\n', '')   # a line lost
            (short,) = self._logs(d, cut)
            with self.assertRaises(ValueError) as cm:
                ci_shard_costs_refresh.from_logs([short])
            self.assertIn(str(short), str(cm.exception))
            self.assertIn('1 CI-SHARD-COST', str(cm.exception))
            self.assertIn('[2]', str(cm.exception))
            (bare,) = self._logs(d, self._shard(1, 1) + 'CI-SHARD-COST tests/test_ci_scope.py 1.5\n')   # no notice at all
            with self.assertRaises(ValueError):
                ci_shard_costs_refresh.from_logs([bare])
            (twice,) = self._logs(d, self._ok(1, 1, *two_files) + '::notice title=ci shard cost::0 of 2 test files\n')
            with self.assertRaises(ValueError):                        # two notices: two steps, not one report
                ci_shard_costs_refresh.from_logs([twice])
            (fine,) = self._logs(d, self._ok(1, 1, *two_files))
            self.assertEqual(len(ci_shard_costs_refresh.from_logs([fine])), 2)

    def test_logs_that_do_not_cover_every_shard_exactly_once_raise(self):
        line = ('tests/test_ci_scope.py', 1.5)
        with tempfile.TemporaryDirectory() as d:
            one, two, three = self._logs(d, self._ok(1, 3, line), self._ok(2, 3, ('tests/test_pytest_shards.py', 2)),
                                         self._ok(3, 3, ('tests/test_ci_junit_report.py', 2)))
            self.assertEqual(len(ci_shard_costs_refresh.from_logs([one, two, three])), 3)       # all of 1..3
            for name, logs in (('two of three', [one, two]), ('shard 1 twice', [one, one, three]),
                               ('no shard line', None)):
                with self.subTest(case=name):
                    if logs is None:
                        (bare,) = self._logs(d, self._ok(1, 1, line).replace(self._shard(1, 1), ''))
                        logs = [bare]
                    with self.assertRaises(ValueError):
                        ci_shard_costs_refresh.from_logs(logs)
            mixed = self._logs(d, self._ok(1, 2, line), self._ok(2, 3, ('tests/test_pytest_shards.py', 2)))
            with self.assertRaises(ValueError):                  # a 1/2 and a 2/3: not one run
                ci_shard_costs_refresh.from_logs(mixed)

    def test_a_cost_of_zero_is_lifted_to_one_hundredth_of_a_second_never_zero(self):
        with tempfile.TemporaryDirectory() as d:
            (a,) = self._logs(d, self._ok(1, 1, ('tests/test_ci_scope.py', 0)))
            self.assertEqual(ci_shard_costs_refresh.from_logs([a]), {'tests/test_ci_scope.py': 0.01})
            r = pathlib.Path(d) / 'r.xml'
            r.write_text('<testsuites><testsuite><testcase classname="tests.test_ci_scope.CIScopeTests" name="a" time="0"/>'
                         '</testsuite></testsuites>', encoding='utf-8')
            self.assertEqual(ci_shard_costs_refresh.costs([r]), {'tests/test_ci_scope.py': 0.01})


class WorkflowStep(unittest.TestCase):
    def test_the_shard_jobs_always_read_the_committed_table(self):
        """A guard against CARELESS edits only, not against deliberate obfuscation. Text matching survives at least these
        five bypasses: `printf` with split words, `tee -a "$F"` to the environment file, a python step writing
        os.environ['GITHUB_' + 'ENV'], a script file called from a step, and a composite action. Proposal for the owner, not
        built here: the plugin prints the path and sha256 of the table it loaded and the `test` job compares it with the
        committed file (a runtime proof)."""
        import yaml
        wf = yaml.safe_load((ROOT / '.github/workflows/v24-ci.yml').read_text(encoding='utf-8'))
        runs = [s.get('run', '') for s in wf['jobs']['tests-shard']['steps']]
        pytest_runs = [r for r in runs if 'scripts.ci_shard_plugin' in r]
        self.assertEqual(len(pytest_runs), 1)
        self.assertNotIn('--ci-shard-costs', pytest_runs[0])      # a workflow may not point the shards at another table
        # nor through the environment (pytest reads PYTEST_ADDOPTS) or a configuration file (addopts)
        for where, env in [('workflow', wf.get('env')), ('job', wf['jobs']['tests-shard'].get('env'))] + [
                (f"step {s.get('name', s.get('run', '')[:30])}", s.get('env')) for s in wf['jobs']['tests-shard']['steps']]:
            with self.subTest(env=where):
                text = str(env or {})
                self.assertNotIn('PYTEST_ADDOPTS', text)
                self.assertNotIn('ci-shard-costs', text)
        for name in ('pytest.ini', 'pyproject.toml', 'setup.cfg', 'tox.ini', 'tests/conftest.py', 'conftest.py'):
            f = ROOT / name
            if f.is_file():
                with self.subTest(file=name):
                    self.assertNotIn('ci-shard-costs', f.read_text(encoding='utf-8'))
        # the run text of every step but the pinned pytest one may not reach pytest's options or the next steps' environment
        for s in wf['jobs']['tests-shard']['steps']:
            if s.get('run', '') is pytest_runs[0]:
                continue
            for bad in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'GITHUB_ENV', 'ci-shard-costs'):
                with self.subTest(step=s.get('name', s.get('run', '')[:30]), forbidden=bad):
                    self.assertNotIn(bad, s.get('run', ''))
        for where, env in [('workflow', wf.get('env')), ('job', wf['jobs']['tests-shard'].get('env'))] + [
                (f"step {s.get('name', s.get('run', '')[:30])}", s.get('env')) for s in wf['jobs']['tests-shard']['steps']]:
            with self.subTest(plugins_env=where):
                self.assertNotIn('PYTEST_PLUGINS', str(env or {}))
        for job_id, job in wf['jobs'].items():                      # no other job runs the plugin with a table of its own
            for st in job.get('steps', []):
                if 'ci_shard_plugin' in st.get('run', '') and job_id != 'tests-shard':
                    self.assertNotIn('--ci-shard-costs', st['run'])

    def test_every_tests_shard_job_logs_the_seconds_per_file_for_the_next_refresh_of_the_table(self):
        import yaml
        wf = yaml.safe_load((ROOT / '.github/workflows/v24-ci.yml').read_text(encoding='utf-8'))
        steps = wf['jobs']['tests-shard']['steps']
        mine = [s for s in steps if 'ci_shard_costs_refresh.py --log pytest-report.xml' in s.get('run', '')]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0].get('if'), 'success()')          # a failed shard has no complete report to log
        pytest_at = next(i for i, s in enumerate(steps) if 'scripts.ci_shard_plugin' in s.get('run', ''))
        self.assertGreater(steps.index(mine[0]), pytest_at)       # after the report exists


class RealPlugin(unittest.TestCase):
    def _shard_of_each_file(self):
        out = {}
        for i in (1, 2, 3, 4):
            p = subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider',
                                '-p', 'scripts.ci_shard_plugin', f'--ci-shard={i}/4', *SOME],
                               cwd=ROOT, capture_output=True, text=True)
            self.assertIn(p.returncode, (0, 5), p.stdout[-600:] + p.stderr[-600:])
            for line in p.stdout.splitlines():
                if '::' in line:
                    out[line.split('::')[0]] = i
        return out

    def test_a_missing_or_malformed_table_stops_pytest_with_a_usage_error_and_never_shards_by_size(self):
        with tempfile.TemporaryDirectory() as d:
            bad = pathlib.Path(d) / 'bad.json'
            bad.write_text('{"costs": {"tests/test_ci_scope.py": NaN}}', encoding='utf-8')
            for name, path in (('missing', pathlib.Path(d) / 'none.json'), ('malformed', bad)):
                with self.subTest(table=name):
                    p = subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider',
                                        '-p', 'scripts.ci_shard_plugin', '--ci-shard=1/4', f'--ci-shard-costs={path}',
                                        'tests/test_ci_scope.py'], cwd=ROOT, capture_output=True, text=True)
                    self.assertEqual(p.returncode, 4, p.stdout[-400:] + p.stderr[-400:])      # pytest's usage error
                    self.assertIn('cost table', p.stderr)

    def test_the_plugin_places_each_file_where_the_table_says(self):
        costs = ci_shard.load_costs(TABLE)
        sizes = {f: (ROOT / f).stat().st_size for f in SOME}
        want = ci_shard.assign(sizes, 4, {f: costs[f] for f in SOME if f in costs})
        got = self._shard_of_each_file()
        self.assertEqual(got, want)


if __name__ == '__main__':
    unittest.main()
