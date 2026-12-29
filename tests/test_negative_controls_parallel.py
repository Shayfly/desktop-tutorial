"""Parallel negative controls (2026-11-17): the pg job's controls step had been raised 5 -> 10 -> 14 minutes and still
ran over; the owner's rule is to investigate, not to raise a limit again. NC_JOBS=N runs N controls at once, prints
exactly what a serial run prints, in the same order, and on a real database gives every worker its own database and
Redis index. Tested on a tiny fake repository, as tests/test_negative_controls_runner.py does."""
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB_VAR = 'M4D2_' + 'DATABASE_URL'   # split, as in test_ci_test_coverage.py: this file connects to no database


def load():
    spec = importlib.util.spec_from_file_location('nc_par', ROOT / 'scripts' / 'run_negative_controls.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Parallel(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        (self.repo / 'lib.py').write_text('def gate(x):\n    return x > 0\n\ndef other(x):\n    return x < 0\n')
        (self.repo / 'test_lib.py').write_text(textwrap.dedent('''
            import unittest
            from lib import gate, other
            class T(unittest.TestCase):
                def test_refuses(self): self.assertFalse(gate(-1))
                def test_other(self): self.assertTrue(other(-1))
        '''))
        specs = self.repo / 'tests' / 'negative_controls'
        specs.mkdir(parents=True)
        for name, cid, old, new, expect in (('a_one', 'NC1', 'return x > 0', 'return True', 'test_refuses'),
                                            ('b_two', 'NC1', 'return x < 0', 'return False', 'test_other'),
                                            ('c_bad', 'NC1', 'return x > 0', 'return True', 'test_other')):
            (specs / f'{name}.json').write_text(json.dumps({'pr': name, 'controls': [
                {'id': cid, 'what': name, 'mutations': [{'file': 'lib.py', 'old': old, 'new': new}],
                 'targets': ['test_lib.py'], 'expect_failed': [expect]}]}))

    def run_with(self, jobs):
        with mock.patch.dict(os.environ, {'NC_JOBS': str(jobs), 'NC_ENV': ''}):
            nc = load()
        nc.ROOT, nc.SPECS = self.repo, self.repo / 'tests' / 'negative_controls'
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = nc.main([])
        return code, [line for line in buf.getvalue().splitlines() if 'title=SPEC' in line or 'RESULT' in line]

    def test_parallel_prints_what_serial_prints_in_the_same_order(self):
        serial, parallel = self.run_with(1), self.run_with(3)
        self.assertEqual(serial[0], parallel[0])                      # the exit code: c_bad fails in both
        strip = lambda lines: [l.split(' -> ')[0] if 'RESULT' in l else l.split(' | ')[0] for l in lines]
        self.assertEqual(strip(serial[1]), strip(parallel[1]))
        self.assertEqual([l.split('title=SPEC ')[1].split('::')[0] for l in parallel[1] if 'title=SPEC' in l],
                         ['a_one', 'b_two', 'c_bad'])
        self.assertEqual(serial[0], 1)

    def test_the_tests_of_a_control_do_not_see_the_runners_settings(self):
        (self.repo / 'test_env.py').write_text(textwrap.dedent('''
            import os, unittest
            from lib import gate
            class E(unittest.TestCase):
                def test_refuses(self): self.assertFalse(gate(-1))
                def test_plain_environment(self): self.assertNotIn('NC_JOBS', os.environ)
        '''))
        with mock.patch.dict(os.environ, {'NC_JOBS': '3', 'NC_ENV': ''}):
            nc = load()
            nc.ROOT = self.repo
            with redirect_stdout(io.StringIO()):
                ok, detail = nc.run_control({'mutations': [{'file': 'lib.py', 'old': 'return x > 0', 'new': 'return True'}],
                                             'targets': ['test_env.py'], 'expect_failed': ['test_refuses']})
        self.assertTrue(ok, detail)

    def test_a_worker_gets_its_own_database_and_redis_index(self):
        nc = load()
        env = {'NC_DB_URL': 'postgresql://u:p@h:5432/postgres', DB_VAR: 'postgresql://u:p@h:5432/postgres',
               'OMNI_DATABASE_URL': 'postgresql://u:p@h:5432/postgres', 'OTHER_DB': 'postgresql://u:p@h:5432/other',
               'NC_REDIS_URL': 'redis://h:6379/0', 'OMNI_TEST_REDIS_URL': 'redis://h:6379/0'}
        got = nc.slot_env(2, env)
        self.assertEqual(got, {DB_VAR: 'postgresql://u:p@h:5432/nc_2',
                               'OMNI_DATABASE_URL': 'postgresql://u:p@h:5432/nc_2',
                               'OMNI_TEST_REDIS_URL': 'redis://h:6379/3'})

    def test_parallel_on_a_real_database_without_a_url_refuses(self):
        with mock.patch.dict(os.environ, {'NC_JOBS': '2', 'NC_ENV': 'pg'}):
            os.environ.pop('NC_DB_URL', None)
            nc = load()
            with self.assertRaises(SystemExit):
                nc.prepare_databases(2)

    def test_jobs_must_be_a_positive_number(self):
        for bad in ('0', 'many'):
            with mock.patch.dict(os.environ, {'NC_JOBS': bad}):
                with self.assertRaises(ValueError):
                    load()



class Shards(unittest.TestCase):
    """NC_SHARD (2026-11-26): v24-ci shares the controls among parallel jobs (run 45713038574 passed its 18-minute limit
    in one job). Every spec runs in exactly one shard, whole, and nothing is skipped."""

    def load_with(self, shard):
        with mock.patch.dict(os.environ, {'NC_SHARD': shard, 'NC_JOBS': '1', 'NC_ENV': ''}):
            return load()

    def test_every_spec_of_the_repository_is_in_exactly_one_shard(self):
        nc = self.load_with('')
        loaded = [(p, json.loads(p.read_text(encoding='utf-8')))
                  for p in sorted((ROOT / 'tests' / 'negative_controls').glob('*.json'))]
        work = [sum(1 for c in s['controls'] if not c.get('envs') or '' in c['envs']) for _p, s in loaded]
        self.assertEqual(work, [nc.work(s) for _p, s in loaded])        # v24-ci's controls: not the pg job's own
        for n in (1, 2, 3, 4, 10):
            with self.subTest(shards=n):
                parts = nc.plan(loaded, n)
                # 2026-11-30: a spec over MAX_UNIT_SECONDS is cut into parts; every CONTROL that runs here is in exactly one part
                ran = sorted((u[0], ci) for part in parts for u in part for ci in u[3])
                self.assertEqual(ran, sorted((si, ci) for si, (_p, s) in enumerate(loaded)
                                             for ci, c in enumerate(s['controls']) if nc.runs_here(c)))
                self.assertEqual(sorted({u[0] for part in parts for u in part}), list(range(len(loaded))))   # no spec is lost
                sizes = [sum(u[4] for u in part) for part in parts]
                self.assertLessEqual(max(sizes) - min(sizes), nc.MAX_UNIT_SECONDS)   # balanced by measured seconds, not control count
        self.assertEqual(nc.plan(loaded, 3), nc.plan(list(loaded), 3))               # the same specs, the same shards

    def ci_shards(self):
        import yaml
        job = yaml.safe_load((ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8'))['jobs'][
            'negative-controls']
        return len(job['strategy']['matrix']['shard'])

    def test_the_shards_of_ci_take_the_same_time_within_ten_percent(self):
        """2026-11-29: balanced by control count, main 6e33832 took 6.8, 17.5, 17.5 and 10.1 minutes and shard 2 hit its
        18-minute limit on seven PRs. The weights are measured seconds (scripts/nc_spec_costs.json). 2026-11-30: as many
        shards as the CI matrix has (five), so the check follows the workflow."""
        nc = self.load_with('')
        loaded = [(p, json.loads(p.read_text(encoding='utf-8')))
                  for p in sorted((ROOT / 'tests' / 'negative_controls').glob('*.json'))]
        sizes = [sum(u[4] for u in part) for part in nc.plan(loaded, self.ci_shards())]
        self.assertLessEqual(max(sizes), 1.10 * sum(sizes) / self.ci_shards(), sizes)
        costs = nc.spec_costs()
        listed = {p.name for p, s in loaded if nc.work(s)}
        self.assertEqual(set(costs) - listed, set(), 'a cost for a spec that does not exist or runs nothing here')

    def test_the_slowest_shard_fits_the_step_with_room(self):
        """The slowest shard must plan within 284 s of the step's 1,080: the same strictness as before, in the units of the
        refreshed table. The old cap was 550 s; main planned 549.3 s on the old table and planned 283.8 s on the new one
        (scripts/nc_spec_costs.json, wall seconds per spec at NC_JOBS=4 from main run 47434563518, runner core count not printed),
        so 550 s is 550 * 283.8 / 549.3 = 284.2 s of the new table, rounded DOWN to 284 (a cap rounded up would pass work the old
        one refused). Real slowest-shard time ran up to 1.645 times its plan (run 47470439640: 412 s against a plan of 250.5 s; and runs 47416081373, 47441923139, 47434563518,
        47399292122); the step's 1,080 s therefore holds a plan of 656 s at the runner's speed and 338 s at 1.94 times slower, the
        ratio of the two tables' mean seconds per control (2.73 / 1.41 = 1.94, the 2-vCPU fallback of 2026-11-30). 2026-12-07: main 189bf3dd
        planned 280.27 s at 18 shards (3.73 s under the cap; 2.14 s under it with the NC10 mutant, 281.86 s, so NC10 of nc_shards trips when a PR adds about 2.1 s of planned work to the slowest shard); 19 plan 265.45 s (18.6 s under) and 20 plan 252.1 s
        (`nc.plan`, default units). 2026-12-15 (PR #750 adds 45 controls: its merged tree plans 282.447 s at 22 shards, 1.55 s under the cap, so NC10 of nc_shards trips; 23 plan 270.24 s; a 23rd shard is carried by its own PR). 2026-12-14 (PR #748 adds 16 controls: 21 shards plan 282.3 s, under the cap but without room for NC10 of nc_shards, so a 22nd shard is carried by that PR; 22 plan 269.38 s). 2026-12-13 (PR #741 adds 32 controls: 20 shards no longer left room for NC10 of nc_shards, so a 21st shard is carried by that PR; before it, PR #712 adds controls): 19 shards no longer left room for NC10 of nc_shards (its mutant adds about 1.6 s), so a 20th shard is carried by that PR. Older numbers, each at its own main: 18 shards plan
        260.6 s (8.2 percent under the cap); 17 plan 275.9 s; 16 plan 293.2 s and fail; 15 plan 312.9 s; 14 plan 335.0 s; 13 plan 360.9 s and fail (control NC20); all measured with `nc.plan` and the default units on main 1c5ced34 (#665) merged into the round-14 branch, one shard's plan moves with every merged spec. 2026-12-05 (#647, about 90 more controls in review4_handles): 17 shards had planned 260.0 s on main (7eac9677) and 270.7 s on the branch (2cba059e), so NC6 (one shard dropped) and NC10 (work counts every control: 272.4 s at 18 shards, 288.8 s at 17, at 2cba059e) crossed the cap and failed this test as an extra; the 18th shard restores the headroom. Round 14 of the review (S-1): the shard controls no longer depend on that headroom. NC6 lists shards 18 and 19 for 17 and 18 (the plan does not change), NC28 changes only the NC_SHARD divisor, NC10 counts one unit for a spec with any pg control (plans 262.1 s at 18 shards, 21.9 s under the cap), and nc_parallel NC6 sets the fallback to 0.70 s, below the table's mean (plans 249.6 s). 2026-12-05 (review of
        #669, S1): the table's seconds are scaled to the controls each spec has NOW (spec_counts), so a spec that grew is not planned at its old size.
        This test always plans with the default units (load_with forces NC_ENV=''). When it does not fit: refresh the table
        (scripts/nc_spec_costs_refresh.py) and add shards; do not raise the cap or the timeout."""
        nc = self.load_with('')
        loaded = [(p, json.loads(p.read_text(encoding='utf-8')))
                  for p in sorted((ROOT / 'tests' / 'negative_controls').glob('*.json'))]
        slowest = max(sum(u[4] for u in part) for part in nc.plan(loaded, self.ci_shards()))
        self.assertLessEqual(slowest, 284, f'{slowest:.0f} s of measured work in the slowest shard')
        pieces = [u for part in nc.plan(loaded, self.ci_shards()) for u in part]
        self.assertLessEqual(max(u[4] for u in pieces), nc.MAX_UNIT_SECONDS + 1)    # no spec is too big for one shard

    def test_a_big_spec_is_cut_into_parts_and_every_control_runs_once(self):
        nc = self.load_with('')
        control = {'id': 'NC1', 'targets': ['tests/test_x.py'], 'mutations': [], 'expect_failed': []}
        loaded = [(pathlib.Path('big.json'), {'controls': [dict(control, id=f'NC{i}') for i in range(10)]}),
                  (pathlib.Path('small.json'), {'controls': [control]}),
                  (pathlib.Path('none.json'), {'controls': [dict(control, envs=['pg'])]})]
        table = {'big.json': 500, 'small.json': 5, 'none.json': 5}
        with mock.patch.object(nc, 'spec_costs', lambda: table):
            pieces = nc.units(loaded, table)
            self.assertEqual([(u[0], u[1], u[2], len(u[3])) for u in pieces if u[0] == 0],
                             [(0, 1, 5, 2), (0, 2, 5, 2), (0, 3, 5, 2), (0, 4, 5, 2), (0, 5, 5, 2)])
            self.assertEqual(sorted(ci for u in pieces if u[0] == 0 for ci in u[3]), list(range(10)))
            self.assertEqual([u[3] for u in pieces if u[0] == 2], [[]])         # a spec with nothing here is still one piece
            for n in (1, 2, 3, 5):
                parts = nc.plan(loaded, n)
                self.assertEqual(sorted((u[0], ci) for part in parts for u in part for ci in u[3]),
                                 [(0, i) for i in range(10)] + [(1, 0)])
                self.assertEqual(sorted(u[0] for part in parts for u in part if u[0] == 2), [2])

    def test_a_shard_runs_its_parts_of_a_cut_spec_and_together_they_run_every_control_once(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        (repo / 'lib.py').write_text('def gate(x):\n    return x > 0\n')
        (repo / 'test_lib.py').write_text('import unittest\nfrom lib import gate\n'
                                          'class T(unittest.TestCase):\n'
                                          '    def test_refuses(self): self.assertFalse(gate(-1))\n')
        specs = repo / 'tests' / 'negative_controls'
        specs.mkdir(parents=True)
        (specs / 'big.json').write_text(json.dumps({'pr': 'big', 'controls': [
            {'id': f'NC{i}', 'what': 'x', 'mutations': [{'file': 'lib.py', 'old': 'return x > 0', 'new': 'return True'}],
             'targets': ['test_lib.py'], 'expect_failed': ['test_refuses']} for i in range(1, 7)]}))
        ran, titles = [], []
        for i in (1, 2, 3):
            nc = self.load_with(f'{i}/3')
            nc.ROOT, nc.SPECS = repo, specs
            buf = io.StringIO()
            with mock.patch.object(nc, 'spec_costs', lambda: {'big.json': 300}), redirect_stdout(buf):
                self.assertEqual(nc.main([]), 0)
            out = buf.getvalue()
            ran += [l.split('NC-EVIDENCE RESULT big ')[1].split(' ')[0] for l in out.splitlines() if 'NC-EVIDENCE RESULT' in l]
            titles += [l.split('title=')[1].split('::')[0] for l in out.splitlines() if 'title=SPEC' in l]
        self.assertEqual(sorted(ran), [f'NC{i}' for i in range(1, 7)])          # every control once, none twice
        self.assertEqual(sorted(titles), ['SPEC big part 1/3', 'SPEC big part 2/3', 'SPEC big part 3/3'])

    def test_the_planner_weighs_specs_by_measured_seconds_not_by_control_count(self):
        """By construction, with a fixed list of specs and a fixed cost table (so no noise of the live table can move it):
        one spec of 30 cheap controls (30 s) and four specs of ONE slow control each (400 s). By seconds the four shards
        are 430, 400, 400, 400 s; by control count one shard gets two slow specs (800 s) and another only the cheap one."""
        nc = self.load_with('')
        control = {'id': 'NC1', 'targets': ['tests/test_x.py'], 'mutations': [], 'expect_failed': []}
        loaded = [(pathlib.Path('many_cheap.json'), {'controls': [dict(control, id=f'NC{i}') for i in range(30)]})] + [
            (pathlib.Path(f'one_slow_{k}.json'), {'controls': [control]}) for k in range(4)]
        table = {'many_cheap.json': 30, **{f'one_slow_{k}.json': 400 for k in range(4)}}
        with mock.patch.object(nc, 'spec_costs', lambda: table):
            costs = nc.spec_costs()
            sizes = [sum(u[4] for u in part) for part in nc.plan(loaded, 4)]
        self.assertEqual(sorted(sizes), [400, 400, 400, 430])
        self.assertLessEqual(max(sizes), 1.10 * sum(sizes) / 4, sizes)

    def test_a_cost_that_is_not_a_positive_number_raises(self):
        nc = self.load_with('')
        for bad in (0, -1, 'x', True, None, float('nan'), float('inf'), float('-inf')):
            with self.subTest(cost=bad):
                with mock.patch.object(nc, 'COSTS_FILE', pathlib.Path(tempfile.mkdtemp()) / 'c.json'):
                    nc.COSTS_FILE.write_text(json.dumps({'costs': {'a.json': bad}}))     # json writes NaN, Infinity
                    with self.assertRaises(ValueError):
                        nc.spec_costs()

    def test_the_fallback_weight_is_the_mean_of_the_table(self):
        """A spec the table lacks is weighted by control count; the constant must stay near what the table measured."""
        nc = self.load_with('')
        loaded = [(p, json.loads(p.read_text(encoding='utf-8')))
                  for p in sorted((ROOT / 'tests' / 'negative_controls').glob('*.json'))]
        costs = nc.spec_costs()
        counts = nc.spec_counts()                      # the controls the seconds were measured over, not the specs' size today
        mean = sum(costs.values()) / sum(counts.values())
        self.assertAlmostEqual(nc.SECONDS_PER_CONTROL, mean, delta=0.5 * mean)    # a drift over 50 percent: refresh the table
        header = json.loads(nc.COSTS_FILE.read_text(encoding='utf-8'))['_']
        self.assertIn('nc_spec_costs_refresh.py', header)

    def test_a_spec_that_grew_since_the_measurement_is_planned_at_its_size_now(self):
        """Review of #669, S1: the table holds seconds per spec but not how many controls they covered, so a spec that grew
        (domain_profiles 10 -> 29 controls, 9 s) kept its old seconds. By construction: 10 controls measured at 9 s, now 29."""
        nc = self.load_with('')
        control = {'id': 'NC1', 'targets': ['tests/test_x.py'], 'mutations': [], 'expect_failed': []}
        spec = {'controls': [dict(control, id=f'NC{i}') for i in range(29)]}
        with mock.patch.object(nc, 'spec_counts', lambda: {'grew.json': 10}):
            self.assertAlmostEqual(nc.cost(pathlib.Path('grew.json'), spec, {'grew.json': 9}), 26.1)
            shrunk = {'controls': spec['controls'][:5]}
            self.assertAlmostEqual(nc.cost(pathlib.Path('grew.json'), shrunk, {'grew.json': 9}), 4.5)
        with mock.patch.object(nc, 'spec_counts', lambda: {}):
            self.assertAlmostEqual(nc.cost(pathlib.Path('grew.json'), spec, {'grew.json': 9}), 9)     # no count: as measured
        real = nc.spec_counts()
        self.assertEqual(set(real), set(nc.spec_costs()))                                              # every listed spec has one

    def test_a_table_without_counts_for_exactly_its_specs_raises(self):
        nc = self.load_with('')
        with mock.patch.object(nc, 'COSTS_FILE', pathlib.Path(tempfile.mkdtemp()) / 'c.json'):
            nc.COSTS_FILE.write_text(json.dumps({'costs': {'a.json': 5}}))           # no 'controls' key: ValueError, not KeyError
            with self.assertRaises(ValueError) as caught:
                nc.spec_counts()
            self.assertIn("no 'controls' key", str(caught.exception))
        for counts in ({}, {'a.json': 0}, {'a.json': True}, {'a.json': 1.5}, {'a.json': 1, 'b.json': 1}):
            with self.subTest(controls=counts):
                with mock.patch.object(nc, 'COSTS_FILE', pathlib.Path(tempfile.mkdtemp()) / 'c.json'):
                    nc.COSTS_FILE.write_text(json.dumps({'costs': {'a.json': 5}, 'controls': counts}))
                    with self.assertRaises(ValueError):
                        nc.spec_counts()

    def test_a_shard_runs_only_its_specs_and_together_they_run_all(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        (repo / 'lib.py').write_text('def gate(x):\n    return x > 0\n')
        (repo / 'test_lib.py').write_text('import unittest\nfrom lib import gate\n'
                                          'class T(unittest.TestCase):\n'
                                          '    def test_refuses(self): self.assertFalse(gate(-1))\n')
        specs = repo / 'tests' / 'negative_controls'
        specs.mkdir(parents=True)
        for name in ('a', 'b', 'c', 'd', 'e'):
            (specs / f'{name}.json').write_text(json.dumps({'pr': name, 'controls': [
                {'id': 'NC1', 'what': name, 'mutations': [{'file': 'lib.py', 'old': 'return x > 0', 'new': 'return True'}],
                 'targets': ['test_lib.py'], 'expect_failed': ['test_refuses']}]}))
        ran = []
        for i in (1, 2, 3):
            nc = self.load_with(f'{i}/3')
            nc.ROOT, nc.SPECS = repo, specs
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(nc.main([]), 0)
            out = buf.getvalue()
            self.assertIn(f'title=negative-controls shard {i}/3::', out)
            ran += [l.split('title=SPEC ')[1].split('::')[0] for l in out.splitlines() if 'title=SPEC' in l]
        self.assertEqual(sorted(ran), ['a', 'b', 'c', 'd', 'e'])               # each spec once, none skipped

    def test_an_empty_shard_fails_loudly(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        specs = repo / 'tests' / 'negative_controls'
        specs.mkdir(parents=True)
        (specs / 'only.json').write_text(json.dumps({'pr': 'only', 'controls': []}))
        nc = self.load_with('2/2')
        nc.ROOT, nc.SPECS = repo, specs
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(nc.main([]), 1)
        self.assertIn('holds no spec', buf.getvalue())

    def test_a_shard_must_be_i_of_n(self):
        for bad in ('0/3', '4/3', '3', 'one/3', '1/0'):
            with self.subTest(shard=bad):
                with self.assertRaises(ValueError):
                    self.load_with(bad)
        self.assertIsNone(self.load_with('').SHARD)
        self.assertEqual(self.load_with('2/3').SHARD, (2, 3))
        self.assertIn('NC_SHARD', self.load_with('').RUNNER_SETTINGS)     # never reaches the tests a control runs

    def test_ci_runs_every_shard(self):
        import yaml
        job = yaml.safe_load((ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8'))['jobs'][
            'negative-controls']
        shards = job['strategy']['matrix']['shard']
        self.assertFalse(job['strategy']['fail-fast'])                  # one red shard does not cancel the others
        # the review of 2026-11-26: an `exclude` of a shard, or a condition on the step, drops a shard silently
        self.assertEqual(set(job['strategy']), {'fail-fast', 'matrix'})
        self.assertEqual(set(job['strategy']['matrix']), {'shard'})      # no exclude, no include
        [step] = [s for s in job['steps'] if 'run_negative_controls.py' in s.get('run', '')]
        self.assertEqual(step['run'], 'python scripts/run_negative_controls.py')
        self.assertEqual(step['env']['NC_SHARD'], '${{ matrix.shard }}/' + str(len(shards)))
        self.assertEqual(shards, list(range(1, len(shards) + 1)))       # 1..n: no shard is missing
        self.assertEqual(shards, list(range(1, 57)))                    # 2026-12-29: fifty-six (PR #1059, comment in v24-ci.yml). 2026-12-28: fifty-five (the owner's approval of that day), see the comment above the matrix in v24-ci.yml. 2026-12-27: fifty-one, see the comment above the matrix in v24-ci.yml. 2026-12-25: forty-five. 2026-12-23: forty (the owner's approval of 2026-12-23: main d69926dc plans 282.63 s at 36, 1.37 s under the 284 s cap and 283.99 s with NC10's mutant, so no pull request could add a control; 40 plan 254.55 s, and 266.01 s with the controls of the nine pull requests waiting that day); 2026-12-21: thirty-six (the orchestrator's own decision, reported to the owner on 2026-12-21, with the cost table refreshed from main run 50907741411 (2c8cd2ce, 32 shards, all green): the old table (run 49632759259 of 2026-12-15) weighted every spec added since at the runner's default of 1.41 s a control (SECONDS_PER_CONTROL), PR #878's spec measured 3.8 s a control, and in run 50907741411 shard 20 took 749 s while the mean was 325 s; with the refreshed table 32 shards plan 300.42 s (over the cap), 33 plan 291.14 s, 34 plan 282.73 s, 35 plan 274.59 s, 36 plan 267.00 s (17 s under the cap, with NC10's mutant 268.13 s); the cap stays 284 s; measured with nc.plan on main 860535de); 2026-12-21: thirty-two (the owner's "כן כן", relayed by the orchestrator: the merged tree of main c469849 with PR #840 plans 282.5 s at 31, 1.5 s under the 284 s cap, NC10's mutant 283.5 s; 32 plan 273.56 s); 2026-12-21: thirty-one (PR #843: site_google_art's 52 controls left 30 at 283.64 s, NC10's mutant over the cap; 31 plan 274.59 s; the orchestrator's own decision, reported to the owner on 2026-12-21: his words of 2026-12-20 covered the 30th shard); 2026-12-20: thirty (PR #821: crew_design_skills' 14 controls left 29 at 282.93 s, NC10's mutant over the cap; 30 plan 273.40 s; the owner's standing approval, relayed by the orchestrator); 2026-12-17: twenty-nine (PR #790's 12 controls: 28 plan 283.50 s, 284.13 s with NC10's mutant; the owner's approval PENDING when this was written); 2026-12-16: twenty-eight (owner's "1" to a 28th shard; PR #776 merged with #775's 54 controls planned 283.94 s at 27); 2026-12-15: twenty-seven (stale cost table refreshed from main run 49632759259; twenty-three at #760, PR #750's controls; twenty-two at #748; twenty-one at #741; twenty at #712; nineteen at #698; eighteen at #647; seventeen before, fifteen at #639); dropping the last shard is caught  # was 2026-12-07: nineteen (eighteen at #647; seventeen before, fifteen at #639); dropping the last shard is caught
        for where in (step, job):
            self.assertNotIn('if', where)                               # no shard's controls are skipped
            self.assertNotIn('continue-on-error', where)


class Refresh(unittest.TestCase):
    """scripts/nc_spec_costs_refresh.py rebuilds the cost table from the job logs of a CI run."""

    @staticmethod
    def line(sec, pr, cid):
        return f'2026-11-29T07:38:{sec:06.3f}0000Z NC-EVIDENCE RESULT {pr} {cid} PASS a control, PASS in its words -> mutation x\n'

    def mod(self):
        spec = importlib.util.spec_from_file_location('nc_refresh', ROOT / 'scripts' / 'nc_spec_costs_refresh.py')
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def test_cost_is_the_gap_between_the_last_lines_of_consecutive_specs(self):
        log = ''.join([self.line(1, 'alpha', 'NC1'), self.line(3, 'alpha', 'NC2'),          # first spec: its own 2 s
                       self.line(4, 'two words', 'NC1'), self.line(13, 'two words', 'NC2'),  # 13 - 3 = 10 s (a pr with spaces)
                       self.line(14, '453', 'M1')])                                         # 14 - 13 = 1 s (a pr written as a number)
        files = {'alpha': ['a.json'], 'two words': ['b.json'], '453': ['c.json']}
        self.assertEqual(self.mod().measure([log], files), {'a.json': 2, 'b.json': 10, 'c.json': 1})

    def test_two_logs_add_up_and_a_shared_pr_is_split_between_its_files(self):
        one = self.line(1, 'p', 'NC1') + self.line(21, 'p', 'NC2')
        two = self.line(1, 'q', 'NC1') + self.line(5, 'q', 'NC2')
        got = self.mod().measure([one, two], {'p': ['p1.json', 'p2.json'], 'q': ['q.json']})
        self.assertEqual(got, {'p1.json': 10, 'p2.json': 10, 'q.json': 4})

    def test_a_log_without_results_or_with_an_unknown_pr_raises(self):
        m = self.mod()
        with self.assertRaises(ValueError):
            m.measure(['nothing here\n'], {'p': ['p.json']})
        with self.assertRaises(ValueError):
            m.measure([self.line(1, 'ghost', 'NC1')], {'p': ['p.json']})

    def test_the_counts_are_those_of_the_commit_of_the_run_not_of_the_checkout(self):
        m, nc = self.mod(), load()
        control = {'id': 'NC1', 'targets': [], 'mutations': [], 'expect_failed': []}
        at_run = {'a.json': {'controls': [control] * 3}, 'pg.json': {'controls': [dict(control, envs=['pg'])]}}
        self.assertEqual(m.count_controls(at_run, ['a.json'], nc), {'a.json': 3})
        for names in (['gone.json'], ['pg.json']):                    # not in that commit / nothing runs in v24-ci
            with self.assertRaises(ValueError):
                m.count_controls(at_run, names, nc)

    @staticmethod
    def git(repo, *args):
        import subprocess
        return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def grown_repo(self):
        """A temporary repository: spec a.json has 1 control at commit A and 4 at commit B, and B is checked out."""
        repo = pathlib.Path(tempfile.mkdtemp())
        self.git(repo, 'init', '-q')
        (repo / 'tests' / 'negative_controls').mkdir(parents=True)
        control = {'id': 'NC1', 'targets': [], 'mutations': [], 'expect_failed': []}
        shas = []
        for n in (1, 4):
            (repo / 'tests' / 'negative_controls' / 'a.json').write_text(json.dumps({'pr': 'p', 'controls': [control] * n}))
            self.git(repo, 'add', '-A')
            self.git(repo, 'commit', '-q', '-m', f'{n} controls')
            shas.append(self.git(repo, 'rev-parse', 'HEAD'))
        return repo, shas

    def test_specs_at_reads_the_commit_not_the_checkout(self):
        """Review of #673, S1: with B checked out, specs_at(A) must return A's one control (git show), never the four on disk."""
        m, nc = self.mod(), load()
        repo, (a, b) = self.grown_repo()
        with mock.patch.object(m, 'GIT_ROOT', repo):
            self.assertEqual(m.count_controls(m.specs_at(a), ['a.json'], nc), {'a.json': 1})
            self.assertEqual(m.count_controls(m.specs_at(b), ['a.json'], nc), {'a.json': 4})
            with self.assertRaises(RuntimeError):
                m.specs_at('0' * 40)                                 # a commit this clone lacks: loud, never the checkout

    def test_main_counts_from_the_sha_of_the_run_not_from_the_specs_on_disk(self):
        """The whole path: main() asks the run for its head sha and writes the counts of THAT commit into the table."""
        m = self.mod()
        repo, (a, _b) = self.grown_repo()                              # the checkout (B) holds 4 controls, the run's commit (A) 1
        log = self.line(1, 'p', 'NC1') + self.line(9, 'p', 'NC2')
        info = json.dumps({'event': 'push', 'head_sha': a})
        out = pathlib.Path(tempfile.mkdtemp()) / 'table.json'
        with mock.patch.object(m, 'GIT_ROOT', repo), mock.patch.object(m, 'SPECS', repo / 'tests' / 'negative_controls'), \
                mock.patch.object(m, 'TABLE', out), mock.patch.object(m, 'run_logs', lambda run: [log]), \
                mock.patch.object(m, '_gh', lambda *args: info), redirect_stdout(io.StringIO()):
            self.assertEqual(m.main(['1', '--write']), 0)
        self.assertEqual(json.loads(out.read_text())['controls'], {'a.json': 1})

    def test_a_run_that_is_not_a_push_is_refused(self):
        """Review of #673, N3: a pull_request run built the merge ref, so its head_sha is not what the jobs ran."""
        m = self.mod()
        for event in ('pull_request', 'workflow_dispatch', None):
            with self.subTest(event=event), mock.patch.object(m, '_gh', lambda *a, e=event: json.dumps({'event': e, 'head_sha': 'x'})):
                with self.assertRaises(RuntimeError) as caught:
                    m.run_head('9')
                self.assertIn('not a push', str(caught.exception))
        with mock.patch.object(m, '_gh', lambda *a: json.dumps({'event': 'push', 'head_sha': 'abc'})):
            self.assertEqual(m.run_head('9'), 'abc')

    def test_the_written_table_is_read_back_by_the_runner(self):
        m, nc = self.mod(), load()
        text = m.table('1', {'a.json': 5}, {'a.json': 2}, 1.5)
        self.assertEqual((text['costs'], text['controls']), ({'a.json': 5}, {'a.json': 2}))
        self.assertIn('nc_spec_costs_refresh.py RUN_ID --write', text['_'])
        for name in json.loads(nc.COSTS_FILE.read_text(encoding='utf-8'))['costs']:
            self.assertTrue((ROOT / 'tests' / 'negative_controls' / name).is_file(), name)


if __name__ == '__main__':
    unittest.main()
