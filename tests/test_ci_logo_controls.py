"""2027-01-01: the logo and top bar browser controls were one step of full-page and were cut at 30 minutes. Four shards of a
job of their own share them; the real runner plans each shard with the step's own environment. No browser here."""
import importlib.util
import json
import os
import pathlib
import unittest
from unittest import mock

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = ROOT / 'tests/negative_controls/site_logo_and_header.json'


class TheLogoControlShards(unittest.TestCase):
    def test_every_browser_control_runs_once_and_each_shard_fits_half_its_step(self):
        jobs = yaml.safe_load((ROOT / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))['jobs']
        found = [(name, step) for name, job in jobs.items() for step in job['steps']
                 if str(step.get('run', '')).strip().endswith('run_negative_controls.py site_logo_and_header')]
        self.assertEqual([name for name, _ in found], ['logo-top-bar-controls'])
        job, step = jobs['logo-top-bar-controls'], found[0][1]
        self.assertEqual(set(job), {'runs-on', 'timeout-minutes', 'strategy', 'steps'})      # nothing switches the job off
        self.assertEqual(set(step), {'name', 'timeout-minutes', 'env', 'run'})
        self.assertLessEqual(sum(s.get('timeout-minutes', 0) for s in job['steps']) + 1, job['timeout-minutes'])
        self.assertEqual(set(job['strategy']['matrix']), {'shard'})
        spec = json.loads(SPEC.read_text(encoding='utf-8'))
        ran, here = [], None
        for shard in job['strategy']['matrix']['shard']:
            env = {**step['env'], 'NC_SHARD': step['env']['NC_SHARD'].replace('${{ matrix.shard }}', str(shard))}
            loader = importlib.util.spec_from_file_location('nc_logo', ROOT / 'scripts' / 'run_negative_controls.py')
            nc = importlib.util.module_from_spec(loader)
            with mock.patch.dict(os.environ, env):
                loader.loader.exec_module(nc)
                index, count = nc.SHARD
                mine = nc.plan([(SPEC, spec)], count)[index - 1]
                here = [c['id'] for c in spec['controls'] if nc.runs_here(c)]
            self.assertTrue(mine, shard)
            ran += [spec['controls'][ci]['id'] for u in mine for ci in u[3]]
            self.assertLessEqual(sum(u[4] for u in mine), step['timeout-minutes'] * 60 / 2, shard)
        self.assertEqual(sorted(ran), sorted(here))
        table = json.loads((ROOT / 'scripts/nc_browser_costs_logo.json').read_text(encoding='utf-8'))
        self.assertEqual(table['controls'], {SPEC.name: len(here)}, 'measure the controls again and write seconds and count')


if __name__ == '__main__':
    unittest.main()
