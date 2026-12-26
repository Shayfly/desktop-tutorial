"""The control steps of browser-python's shards 2 to 4 keep a margin under their limits, by the seconds measured in CI (2026-12-25:
shard 4 met its 14 minutes on a slow runner while shard 2 was half idle). The real workflow, table and runner are read."""
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
MEASURED = json.loads((ROOT / 'scripts/nc_browser_costs.json').read_text(encoding='utf-8'))['measured_ci']


def _units():
    """(step name, limit in seconds, spec, NC_SHARD or '', NC_SCOPE) of every control run in shards 2 to 4."""
    steps = yaml.safe_load((ROOT / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))['jobs']['browser-python']['steps']
    for step in steps:
        if re.match(r'Negative controls \(browser, shard [234]\b', step.get('name', '')):
            for line in step['run'].splitlines():
                m = re.search(r'scripts/run_negative_controls\.py (\w+)', line)
                if m:
                    var = dict(step['env'], **dict(re.findall(r'(NC_\w+)=(\S+)', line)))
                    yield step['name'], step['timeout-minutes'] * 60, m[1], var.get('NC_SHARD', ''), var.get('NC_SCOPE', 'all')


def test_every_control_step_was_measured_at_no_more_than_seven_tenths_of_its_limit():
    load, limit = {}, {}
    for step, seconds, spec, shard, _ in _units():
        load[step] = load.get(step, 0) + MEASURED['seconds'][f'{spec} {shard}'.strip()]
        limit[step] = seconds
    assert len(load) >= 3
    assert {s: (load[s], limit[s]) for s in load if load[s] > 0.7 * limit[s]} == {}


def test_the_seconds_were_measured_with_the_controls_the_specs_have_today():
    have = {}
    for _, _, spec, _, scope in _units():
        module = importlib.util.spec_from_file_location('nc_even', ROOT / 'scripts/run_negative_controls.py')
        nc = importlib.util.module_from_spec(module)
        with mock.patch.dict(os.environ, {'NC_ENV': 'browser', 'NC_SCOPE': scope, 'NC_SHARD': '', 'NC_COSTS': ''}):
            module.loader.exec_module(nc)
        controls = json.loads((ROOT / f'tests/negative_controls/{spec}.json').read_text(encoding='utf-8'))['controls']
        have[spec] = sum(map(bool, map(nc.runs_here, controls)))
    assert have == MEASURED['controls'], 'measure the steps in CI again and write their seconds and their number of controls'


def _steps():
    steps = yaml.safe_load((ROOT / '.github/workflows/browser-python.yml').read_text(encoding='utf-8'))['jobs']['browser-python']['steps']
    return {s['name']: s for s in steps if s.get('name', '').startswith('Negative controls (browser')}


def test_no_control_runs_in_two_steps():
    seen = {}
    for name, step in _steps().items():
        for spec, scope in {(m[2], m[1] or 'all') for m in re.finditer(
                r'(?:NC_SCOPE=(\w+) )?python scripts/run_negative_controls\.py ([\w.]+)', step['run'])}:
            module = importlib.util.spec_from_file_location('nc_even', ROOT / 'scripts/run_negative_controls.py')
            nc = importlib.util.module_from_spec(module)
            with mock.patch.dict(os.environ, {'NC_ENV': 'browser', 'NC_SCOPE': scope, 'NC_SHARD': '', 'NC_COSTS': ''}):
                module.loader.exec_module(nc)
            for path in sorted(p for p in nc.SPECS.glob('*.json') if p.name.startswith(spec)):          # as the runner selects
                for control in filter(nc.runs_here, json.loads(path.read_text(encoding='utf-8'))['controls']):
                    seen.setdefault((path.name, control['id']), set()).add(spec)
                    assert path.stem == spec.removesuffix('.json'), f'{name}: {spec} also runs {path.name} {control["id"]}'
    assert len(seen) > 60 and all(len(v) == 1 for v in seen.values())


def test_a_step_of_several_specs_runs_all_and_fails_on_any():
    """The step's own shell text, run by bash -e as GitHub does, with a runner that fails for one spec at a time."""
    for name, step in _steps().items():
        specs = re.findall(r'run_negative_controls\.py ([\w.]+)', step['run'])
        for failing in [None, *specs]:
            fake = f'python() {{ echo "ran $2"; [ "$2" != "{failing}" ]; }}\n'
            done = subprocess.run(['bash', '-e', '-c', fake + step['run']], capture_output=True, text=True, timeout=20)
            assert re.findall(r'ran ([\w.]+)', done.stdout) == specs, (name, failing)
            assert (done.returncode != 0) == (failing is not None), (name, failing)
