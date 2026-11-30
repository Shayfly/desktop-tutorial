"""The pg job is four parallel shards (2026-11-29). `pg-tests` of intake-budget-pg took 17 min 59 s on main 6b21021 of its
20-minute limit and was cancelled on #591 (job 141361759124). scripts/pg_shard.py splits its test files; NC_SHARD splits
its negative controls. These tests read the REAL workflow and the real cost table, and prove a dropped test file, a dropped
shard or an unbalanced control split is caught."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pg_shard', ROOT / 'scripts' / 'pg_shard.py')
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)
JOB = yaml.safe_load((ROOT / '.github' / 'workflows' / 'intake-budget-pg.yml').read_text(encoding='utf-8'))['jobs']['pg-tests']


def plan_step():
    [step] = [s for s in JOB['steps'] if s.get('id') == 'plan']
    return step


def real_units():
    run = plan_step()['run'].replace('\\\n', ' ')
    args = shlex.split(re.sub(r'\$\{\{\s*matrix\.shard\s*\}\}', '1', run))
    return P.parse_units(args[args.index('--github-output') + 1:])


class TheWorkflowRunsEveryShard(unittest.TestCase):
    def test_four_shards_none_excluded_none_skipped(self):
        self.assertEqual(set(JOB['strategy']), {'fail-fast', 'matrix'})
        self.assertFalse(JOB['strategy']['fail-fast'])                     # a red shard does not cancel the others
        self.assertEqual(set(JOB['strategy']['matrix']), {'shard'})        # no exclude, no include
        self.assertEqual(JOB['strategy']['matrix']['shard'], [1, 2, 3, 4])
        self.assertLessEqual(JOB['timeout-minutes'], 20)                    # the job's limit is kept
        self.assertNotIn('continue-on-error', JOB)                          # a job-level one would turn every red shard green
        for step in JOB['steps']:
            self.assertNotIn('continue-on-error', step)
        self.assertNotIn('if', plan_step())                                  # the plan cannot be skipped

    def test_the_plan_and_the_controls_use_the_matrix_size(self):
        n = len(JOB['strategy']['matrix']['shard'])
        self.assertIn('${{ matrix.shard }}/' + str(n) + ' ', plan_step()['run'])
        [nc] = [s for s in JOB['steps'] if s.get('run') == 'python scripts/run_negative_controls.py']
        self.assertEqual(nc['env']['NC_SHARD'], '${{ matrix.shard }}/' + str(n))
        self.assertEqual(nc['env']['NC_SCOPE'], 'declared')

    def test_the_gate_still_reports_under_the_required_name(self):
        jobs = yaml.safe_load((ROOT / '.github' / 'workflows' / 'intake-budget-pg.yml').read_text(encoding='utf-8'))['jobs']
        self.assertEqual(jobs['pg']['needs'], ['changes', 'pg-tests'])

    def test_the_steps_run_what_the_plan_gave(self):
        by_name = {s.get('name', ''): s for s in JOB['steps']}
        focused = next(s for n, s in by_name.items() if n.startswith('Focused PostgreSQL'))
        self.assertEqual(focused['if'], "steps.plan.outputs.focused != ''")
        self.assertIn('${{ steps.plan.outputs.focused }}', focused['run'])
        loop = next(s for n, s in by_name.items() if n.startswith('PostgreSQL files no job ran before'))
        self.assertIn('for f in ${{ steps.plan.outputs.isolated }}; do', loop['run'])
        # the condition is pinned to the plan's output: a mutated one ('== zzz') would silently never run ~30 files
        self.assertEqual(loop['if'], "always() && steps.plan.outputs.isolated != ''")
        self.assertEqual(loop['timeout-minutes'], 12)
        # the skip report of the per-file step (the no-skip guarantee of shards 2 to 4): a skip must fail the step
        self.assertIn("sys.exit(1 if skipped else 0)", loop['run'])
        self.assertIn("if c.find('skipped') is not None:", loop['run'])
        self.assertIn('exit $fail', loop['run'])
        nc = next(s for s in JOB['steps'] if s.get('run') == 'python scripts/run_negative_controls.py')
        self.assertEqual(nc['if'], 'always()')                               # the controls run even after a red test step
        self.assertEqual(nc['timeout-minutes'], 14)

    def test_the_no_skip_check_is_armed_on_the_shard_that_owns_the_focused_process(self):
        by_name = {s.get('name', ''): s for s in JOB['steps']}
        for prefix in ('No test may be skipped', 'Failed tests as annotations'):
            step = next(s for n, s in by_name.items() if n.startswith(prefix))
            self.assertEqual(step['if'], 'always()')
            # 'false' here would disable the check on the shard that owns the report
            self.assertEqual(step['env']['FOCUSED_OWNED'], "${{ steps.plan.outputs.focused != '' }}")
        run = next(s for n, s in by_name.items() if n.startswith('No test may be skipped'))['run']
        self.assertIn("if os.environ['FOCUSED_OWNED'] != 'true':", run)
        self.assertIn("ET.parse('intake-pg.xml')", run)
        self.assertIn('sys.exit(1 if skipped or not cases else 0)', run)   # a skip or an empty report fails
        annotate = next(s for n, s in by_name.items() if n.startswith('Failed tests as annotations'))['run']
        self.assertIn('does not run the focused process', annotate)


class TheCoverFailureStopsThePlanStep(unittest.TestCase):
    def test_main_exits_2_when_the_split_loses_a_file(self):
        units = [('focused', ['tests/a.py', 'tests/b.py']), ('tests/c_pg.py', ['tests/c_pg.py']), ('tests/d_pg.py', ['tests/d_pg.py'])]
        real_plan = P.plan

        def lossy(u, n, table):
            by = real_plan(u, n, table)
            return {k: [x for x in us if x[0] != 'tests/d_pg.py'] for k, us in by.items()}

        with mock.patch.object(P, 'parse_units', return_value=units), mock.patch.object(P, 'plan', lossy):
            self.assertEqual(P.main(['1/2', '--group', 'x']), 2)
        with mock.patch.object(P, 'parse_units', return_value=units):
            self.assertEqual(P.main(['1/2', '--group', 'x']), 0)    # the same call without the loss succeeds


class EveryFileRunsExactlyOnce(unittest.TestCase):
    def test_the_real_list_is_covered_by_every_shard_count(self):
        units = real_units()
        files = sorted(f for _n, fs in units for f in fs)
        self.assertGreater(len(files), 50)
        for n in range(1, 7):
            with self.subTest(shards=n):
                by_shard = P.plan(units, n, P.costs())
                self.assertEqual(P.verify_cover(units, by_shard, n), [])
                self.assertEqual(sorted(f for us in by_shard.values() for _n, fs in us for f in fs), files)

    def test_every_unit_has_a_measured_cost(self):
        missing = [n for n, _ in real_units() if n not in P.costs()]
        self.assertEqual(missing, [], 'add the unit to scripts/pg_unit_costs.json (seconds from one green run)')

    def test_the_per_file_units_are_balanced_around_the_focused_process(self):
        units, table = real_units(), P.costs()
        load = [sum(table[n] for n, _ in us) for us in P.plan(units, 4, table).values()]
        # the focused process (one unit) is the heaviest a shard can hold; the per-file units fill the other shards evenly
        self.assertEqual(max(load), table['focused'])
        rest = sorted(load)[:-1]
        self.assertLess(max(rest) - min(rest), 2.0, load)

    def test_the_focused_process_stays_one_process(self):
        [focused] = [fs for n, fs in real_units() if n == 'focused']
        self.assertIn('tests/test_company_loss_failed_build_pg.py', focused)
        self.assertGreater(len(focused), 20)

    def test_a_dropped_test_file_is_caught(self):
        units = [('focused', ['tests/a.py', 'tests/b.py']), ('tests/c_pg.py', ['tests/c_pg.py']), ('tests/d_pg.py', ['tests/d_pg.py'])]
        by_shard = P.plan(units, 2, {})
        dropped = {k: [u for u in us if u[0] != 'tests/d_pg.py'] for k, us in by_shard.items()}
        problems = P.verify_cover(units, dropped, 2)
        self.assertTrue(any('dropped' in p and 'tests/d_pg.py' in p for p in problems), problems)

    def test_a_file_run_twice_is_caught(self):
        units = [('tests/c_pg.py', ['tests/c_pg.py']), ('tests/d_pg.py', ['tests/d_pg.py'])]
        by_shard = P.plan(units, 2, {})
        by_shard[1].append(('tests/d_pg.py', ['tests/d_pg.py']))
        by_shard[2].append(('tests/d_pg.py', ['tests/d_pg.py']))
        self.assertTrue(any('run twice' in p for p in P.verify_cover(units, by_shard, 2)))

    def test_the_script_exits_2_when_the_split_loses_a_file(self):
        units = [('tests/c_pg.py', ['tests/c_pg.py']), ('tests/d_pg.py', ['tests/d_pg.py'])]
        real_plan = P.plan
        with mock.patch.object(P, 'plan', lambda u, n, t: real_plan(u[:-1], n, t) | {2: []}):
            with self.assertRaises(P.CoverError):
                P.select(units, '1/2', {})

    def test_an_empty_shard_is_caught(self):
        units = [('tests/c_pg.py', ['tests/c_pg.py'])]
        with self.assertRaises(P.CoverError):
            P.select(units, '1/2', {})

    def test_a_bad_input_raises(self):
        for bad in (['--each'], ['--group', 'g'], ['--each', 'a.py', 'a.py'], ['--what'], []):
            with self.subTest(args=bad):
                with self.assertRaises(ValueError):
                    P.parse_units(bad)
        for spec_ in ('0/4', '5/4', '2', 'x/4'):
            with self.subTest(spec=spec_):
                with self.assertRaises(ValueError):
                    P.select([('a.py', ['a.py'])], spec_, {})

    def test_a_cost_that_is_not_a_positive_number_raises(self):
        for bad in (0, -1, True, 'x', float('nan')):
            tmp = ROOT / 'scripts' / 'pg_unit_costs.test.tmp.json'
            tmp.write_text(json.dumps({'costs': {'a': 1, 'b': bad}}, allow_nan=True), encoding='utf-8')
            try:
                with self.subTest(cost=bad), self.assertRaises(ValueError):
                    P.costs(tmp)
            finally:
                tmp.unlink()

    def test_main_prints_this_shards_outputs(self):
        import contextlib
        import io
        args = ['1/2', '--group', 'focused', 'tests/a.py', 'tests/b.py', '--each', 'tests/c_pg.py', 'tests/d_pg.py']
        table = {'focused': 50.0, 'tests/c_pg.py': 20.0, 'tests/d_pg.py': 20.0}
        got = {}
        for i in (1, 2):
            buf = io.StringIO()
            with mock.patch.object(P, 'costs', lambda: table), contextlib.redirect_stdout(buf):
                self.assertEqual(P.main([f'{i}/2'] + args[1:]), 0)
            got[i] = dict(l.split('=', 1) for l in buf.getvalue().splitlines() if '=' in l and not l.startswith('::'))
        self.assertEqual(got[1]['focused'], 'tests/a.py tests/b.py')
        self.assertEqual(got[2]['focused'], '')
        self.assertEqual(got[1]['isolated'], '')
        self.assertEqual(set(got[2]['isolated'].split()), {'tests/c_pg.py', 'tests/d_pg.py'})


class TheControlsAreBalancedForTheScopeOfTheJob(unittest.TestCase):
    """scripts/nc_spec_costs.json holds v24-ci's seconds. The pg job runs only the controls its scope declares, so a spec's
    cost there is scaled by the share of its controls that run (scripts/run_negative_controls.py cost())."""

    def load_with(self, env, scope):
        s = importlib.util.spec_from_file_location('nc_pg', ROOT / 'scripts' / 'run_negative_controls.py')
        m = importlib.util.module_from_spec(s)
        with mock.patch.dict(os.environ, {'NC_ENV': env, 'NC_SCOPE': scope, 'NC_JOBS': '1', 'NC_SHARD': ''}):
            s.loader.exec_module(m)
        return m

    def test_a_spec_that_runs_nothing_here_costs_next_to_nothing(self):
        nc = self.load_with('pg', 'declared')
        spec_ = {'controls': [{'id': 'NC1'}, {'id': 'NC2'}]}
        p = Path('x.json')
        self.assertLess(nc.cost(p, spec_, {'x.json': 100.0}), 1.0)
        self.assertEqual(self.load_with('', 'all').cost(p, spec_, {'x.json': 100.0}), 100.0)

    def test_half_the_controls_run_half_the_seconds(self):
        nc = self.load_with('pg', 'declared')
        spec_ = {'controls': [{'id': 'NC1', 'envs': ['pg']}, {'id': 'NC2', 'envs': ['pg']}, {'id': 'NC3'}, {'id': 'NC4'}]}
        spec_['controls'][2]['expect_failed_pg'] = []     # declares the env: runs here
        self.assertEqual(nc.measured_work(spec_), 2)      # NC3 and NC4 ran in v24-ci
        self.assertEqual(nc.work(spec_), 3)               # NC1, NC2, NC3 here
        self.assertEqual(nc.cost(Path('x.json'), spec_, {'x.json': 100.0}), 100.0)   # capped at the measured seconds

    def test_the_real_controls_of_the_pg_job_spread_over_four_shards(self):
        nc = self.load_with('pg', 'declared')
        loaded = [(p, json.loads(p.read_text(encoding='utf-8'))) for p in sorted(nc.SPECS.glob('*.json'))]
        parts = nc.plan(loaded, 4)       # a spec over MAX_UNIT_SECONDS is cut into parts of controls (2026-11-30)
        self.assertEqual(sorted({u[0] for part in parts for u in part}), list(range(len(loaded))))   # no spec is lost
        load = [sum(u[4] for u in part) for part in parts]
        self.assertLess(max(load), 1.5 * min(load), load)
        runs = [sum(len(u[3]) for u in part) for part in parts]
        self.assertEqual(sum(runs), sum(nc.work(s) for _p, s in loaded))   # together: every control of the scope, once


if __name__ == '__main__':
    unittest.main()
