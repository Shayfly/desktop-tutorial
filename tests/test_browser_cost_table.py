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


if __name__ == '__main__':
    unittest.main()
