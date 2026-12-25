"""browser-python's section_library controls are shared by a measured browser cost table (NC_COSTS). Its own file: it sets
the runner's environment (a scoped mock.patch.dict), which tests/test_fast_suite.py forbids in a file of the fast list."""
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TheBrowserCostTable(unittest.TestCase):
    def test_the_cost_table_cuts_section_library_into_three_shares_with_every_control_once(self):
        import importlib.util
        import os
        from unittest import mock
        spec_ = importlib.util.spec_from_file_location('nc_browser', ROOT / 'scripts' / 'run_negative_controls.py')
        nc = importlib.util.module_from_spec(spec_)
        with mock.patch.dict(os.environ, {'NC_ENV': 'browser', 'NC_COSTS': 'scripts/nc_browser_costs.json', 'NC_JOBS': '1',
                                          'NC_SHARD': '', 'NC_SCOPE': 'all'}):
            spec_.loader.exec_module(nc)
        path = ROOT / 'tests/negative_controls/section_library.json'
        loaded = [(path, json.loads(path.read_text(encoding='utf-8')))]
        parts = nc.plan(loaded, 3)
        here = [ci for ci, c in enumerate(loaded[0][1]['controls']) if nc.runs_here(c)]
        self.assertEqual(sorted(ci for x in parts for u in x for ci in u[3]), here)          # every control once
        self.assertEqual(sorted(len(x) for x in parts), [1, 2, 2])
        costs = json.loads((ROOT / 'scripts/nc_browser_costs.json').read_text(encoding='utf-8'))['costs']
        for name in costs:
            self.assertTrue((ROOT / 'tests/negative_controls' / name).is_file(), name)
        self.assertEqual(sum(u[4] for x in parts for u in x), costs['section_library.json'])  # the table is used as measured


class TheSplitStepsRunEveryControlOnce(unittest.TestCase):
    """2026-12-25: the controls of game-kit and of visual-motion were one step each, at 532 s of 600 and 606 s of 720. Two jobs share each
    of them now. The steps are read from the workflow and planned by the real runner with the steps' own environment."""

    SPLIT = {'game_kit': ('game-kit', 'game-kit-controls'), 'visual_motion': ('visual-motion', 'visual-motion-controls')}

    def shares(self, prefix):
        """[(job, the controls it runs, the seconds planned, the step)] for every step of browser-python.yml that runs `prefix`."""
        import importlib.util
        import os
        import re
        from unittest import mock

        import yaml
        workflow = yaml.safe_load((ROOT / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))
        jobs = yaml.safe_load((ROOT / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))['jobs']
        self.assertNotIn('defaults', workflow)
        self.assertEqual([k for k in workflow.get('env') or {} if k.startswith('NC_')], [])
        out = []
        for name, job in jobs.items():
            for step in job['steps']:
                m = re.fullmatch(r'(?:NC_SCOPE=(\w+) )?python scripts/run_negative_controls\.py (\w+)', str(step.get('run', '')).strip())
                if not m or m.group(2) != prefix:
                    continue
                # nothing around the step may switch it off, let it fail quietly or change what it runs
                self.assertEqual({k for k in ('if', 'needs', 'continue-on-error', 'env', 'strategy') if k in job}, set(), name)
                self.assertNotIn('defaults', job, name)
                self.assertNotIn('continue-on-error', step, name)
                self.assertEqual({k for k in ('shell', 'working-directory') if k in step}, set(), name)
                self.assertEqual([s for s in job['steps'] if 'repository' in s.get('with', {}) or 'git ' in str(s.get('run', ''))], [], name)
                self.assertEqual([s.get('with', {}).get('ref') for s in job['steps'] if 'actions/checkout@' in s.get('uses', '')],
                                 ['${{ github.event.pull_request.head.sha || github.sha }}'], name)      # the change itself, not main
                self.assertEqual(step.get('if'), 'always()' if name == self.SPLIT[prefix][0] else None, name)
                self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'], name)
                env = {'NC_SCOPE': m.group(1) or 'all', 'NC_SHARD': '', 'NC_COSTS': '', **step['env']}
                spec_ = importlib.util.spec_from_file_location('nc_split', ROOT / 'scripts' / 'run_negative_controls.py')
                nc = importlib.util.module_from_spec(spec_)
                with mock.patch.dict(os.environ, env):
                    spec_.loader.exec_module(nc)
                loaded = [(p, json.loads(p.read_text(encoding='utf-8')))
                          for p in sorted((ROOT / 'tests/negative_controls').glob(f'{prefix}*.json'))]
                index, count = nc.SHARD or (1, 1)
                mine = nc.plan(loaded, count)[index - 1]
                here = [(p.name, c['id']) for p, spec in loaded for c in spec['controls'] if nc.runs_here(c)]
                out.append((name, [(loaded[u[0]][0].name, loaded[u[0]][1]['controls'][ci]['id']) for u in mine for ci in u[3]],
                            sum(u[4] for u in mine), step, here))
        return out

    def test_the_two_jobs_together_run_every_control_exactly_once(self):
        for prefix, names in self.SPLIT.items():
            with self.subTest(prefix):
                shares = self.shares(prefix)
                self.assertEqual(tuple(s[0] for s in shares), names)
                self.assertGreater(len(shares[0][4]), 0)
                self.assertEqual(sorted(c for s in shares for c in s[1]), sorted(shares[0][4]))

    def test_the_cost_table_measured_the_controls_the_specs_have_today(self):
        """The runner takes the seconds of this table as they are: a spec that grew, or a new one that is not listed, would be planned too short."""
        table = json.loads((ROOT / 'scripts/nc_browser_costs_2vcpu.json').read_text(encoding='utf-8'))
        have = {}
        for prefix in self.SPLIT:
            for spec, _ in self.shares(prefix)[0][4]:
                have[spec] = have.get(spec, 0) + 1
        self.assertEqual((table['controls'], set(table['costs'])), (have, set(have)), self.what_to_write(table, have))
        self.assertEqual(table['controls'], have, 'measure the step again in CI and write its seconds and its number of controls')
        self.assertEqual(set(table['costs']), set(have))

    @staticmethod
    def what_to_write(table, have):
        lines = [f'"{s}": {have[s]}' for s in sorted(have) if table['controls'].get(s) != have[s]]
        costs = [f'"{s}"' for s in sorted(have) if table['controls'].get(s) != have[s] or s not in table['costs']]
        gone = sorted((set(table['controls']) | set(table['costs'])) - set(have))
        return ('The table does not hold the browser controls that game_kit* and visual_motion* have. In scripts/nc_browser_costs_2vcpu.json write under '
                f'"controls": {", ".join(lines) or "nothing"}; remove: {", ".join(gone) or "nothing"}. Under "costs" write '
                f'the seconds of {", ".join(costs) or "nothing"} from the CI log of the control step. Before the first run: old seconds times '
                'new count / old count; for a new spec, the seconds per control of the listed spec most like it, times its count.')

    def test_the_message_says_which_line_to_write(self):
        said = self.what_to_write({'controls': {'game_kit.json': 16, 'game_kit_old.json': 2}, 'costs': {'game_kit.json': 346}},
                                  {'game_kit.json': 17, 'game_kit_new.json': 3})
        self.assertIn('"controls": "game_kit.json": 17, "game_kit_new.json": 3; remove: game_kit_old.json.', said)
        self.assertIn('the seconds of "game_kit.json", "game_kit_new.json" from the CI log', said)
        self.assertIn('for a new spec', said)
        said = self.what_to_write({'controls': {'game_kit.json': 17}, 'costs': {}}, {'game_kit.json': 17})
        self.assertIn('the seconds of "game_kit.json" from the CI log', said)               # counted, but its seconds are missing

    def test_each_half_is_planned_at_no_more_than_half_of_its_step(self):
        for prefix in self.SPLIT:
            for name, controls, seconds, step, _ in self.shares(prefix):
                with self.subTest(name):
                    self.assertTrue(controls)
                    self.assertLessEqual(seconds, step['timeout-minutes'] * 60 / 2)


if __name__ == '__main__':
    unittest.main()
