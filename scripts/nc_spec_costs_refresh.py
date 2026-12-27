"""Rebuild scripts/nc_spec_costs.json from the job logs of one CI run (2026-11-29).

    python3 scripts/nc_spec_costs_refresh.py RUN_ID            # print the table it would write, change nothing
    python3 scripts/nc_spec_costs_refresh.py RUN_ID --write    # replace scripts/nc_spec_costs.json

RUN_ID is a v24-ci run whose jobs `negative-controls (1)` .. `(n)` all succeeded (read with `gh api`). Within one job log,
a spec's cost is the time from the previous spec's last `NC-EVIDENCE RESULT <pr> <id> ...` line to its own last one (the
runner prints specs in order, and its 4 workers run ahead, so the gaps are what each spec added to the shard's wall
time); the first spec counts from its own first line. A `pr` shared by several spec files (red-evidence) is split evenly
between its files. Every spec that has a control running in v24-ci must appear in the logs, and every log pr must name a
spec: otherwise this exits 1 and writes nothing. Refresh when a shard's step passes 14 of its 18 minutes."""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import subprocess
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
GIT_ROOT = ROOT                                    # the repository whose history specs_at() reads (a test points it elsewhere)
TABLE = ROOT / 'scripts' / 'nc_spec_costs.json'
SPECS = ROOT / 'tests' / 'negative_controls'
LINE = re.compile(r'^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z NC-EVIDENCE RESULT (.+?) (\S+) (?:PASS|FAIL) ')
HEADER = ("Measured wall seconds per spec file on one 4-worker shard of v24-ci, from run {run} (jobs negative-controls (1)-(n)): per spec, "
          "the time between the NC-EVIDENCE RESULT lines of consecutive specs. Read by scripts/run_negative_controls.py shards(). "
          "Rebuild it with `python3 scripts/nc_spec_costs_refresh.py RUN_ID --write` when a shard's step passes 14 of its 18 minutes. "
          "'controls' is how many controls each spec had in the commit of that run (its seconds are scaled to the spec's controls now). "
          "A spec not listed is weighted at the runner's SECONDS_PER_CONTROL per control that runs here (this table's own mean is {per} s): specs with no control that runs in v24-ci "
          "(pg-only or env-only) are not listed, and a spec added after the run is estimated until the next refresh.")


def _ts(text: str) -> float:
    return datetime.strptime(text.ljust(26, '0')[:26], '%Y-%m-%dT%H:%M:%S.%f').timestamp()


def spec_files() -> dict[str, list[str]]:
    """pr (as text: a spec may write it as a number) -> the spec files that carry it."""
    out: dict[str, list[str]] = {}
    for p in sorted(SPECS.glob('*.json')):
        out.setdefault(str(json.loads(p.read_text(encoding='utf-8'))['pr']), []).append(p.name)
    return out


def measure(logs: list[str], files: dict[str, list[str]]) -> dict[str, float]:
    """Seconds per spec file from the text of the job logs. Raises ValueError on a log with no result or an unknown pr."""
    cost: dict[str, float] = {}
    for n, text in enumerate(logs, 1):
        rows: list[list] = []                                     # [pr, first ts, last ts], one per run of one pr
        for line in text.splitlines():
            m = LINE.match(line)
            if not m:
                continue
            ts, pr = _ts(m.group(1)), m.group(2)
            if rows and rows[-1][0] == pr:
                rows[-1][2] = ts
            else:
                rows.append([pr, ts, ts])
        if not rows:
            raise ValueError(f'log {n} holds no NC-EVIDENCE RESULT line')
        prev = rows[0][1]
        for pr, _first, last in rows:
            if pr not in files:
                raise ValueError(f'log {n}: pr {pr!r} names no spec file')
            share = max(last - prev, 0.0) / len(files[pr])
            for f in files[pr]:
                cost[f] = cost.get(f, 0.0) + share
            prev = max(prev, last)
    return {f: max(1, round(c)) for f, c in sorted(cost.items())}


def table(run: str, costs: dict[str, int], counts: dict[str, int], per: float) -> dict:
    return {'_': HEADER.format(run=run, per=per), 'controls': counts, 'costs': costs}


def count_controls(specs: dict[str, dict], names, nc) -> dict[str, int]:
    """Controls each spec in `names` had where the seconds were measured: `specs` is name -> spec of THAT commit (never the
    checkout: a spec that grew since would be counted at its new size and the table would believe the old seconds cover it)."""
    out = {}
    for name in sorted(names):
        if name not in specs:
            raise ValueError(f'{name} is in the measured logs but not in the commit of the run')
        out[name] = nc.measured_work(specs[name])
        if out[name] <= 0:
            raise ValueError(f'{name} has seconds in the logs but no control that runs in v24-ci in the commit of the run')
    return out


def specs_at(sha: str) -> dict[str, dict]:
    names = subprocess.run(['git', '-C', str(GIT_ROOT), 'ls-tree', '--name-only', sha, 'tests/negative_controls/'],
                           capture_output=True, text=True)
    if names.returncode:
        raise RuntimeError(f'commit {sha} is not in this clone (git fetch it): {names.stderr.strip()[:200]}')
    out = {}
    for path in names.stdout.split():
        if path.endswith('.json'):
            blob = subprocess.run(['git', '-C', str(GIT_ROOT), 'show', f'{sha}:{path}'], capture_output=True, text=True, check=True)
            out[pathlib.PurePosixPath(path).name] = json.loads(blob.stdout)
    return out


def _gh(*args: str) -> str:
    r = subprocess.run(['gh', 'api', *args], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f'gh api {" ".join(args)} failed: {r.stderr.strip()[:300]}')
    return r.stdout


def run_logs(run: str) -> list[str]:
    jobs = json.loads(_gh(f'repos/{{owner}}/{{repo}}/actions/runs/{run}/jobs?per_page=100'))['jobs']
    nc = sorted((j for j in jobs if j['name'].startswith('negative-controls (')), key=lambda j: j['name'])
    if not nc or any(j['conclusion'] != 'success' for j in nc):
        raise RuntimeError(f'run {run}: negative-controls jobs missing or not all successful: '
                           f'{[(j["name"], j["conclusion"]) for j in nc]}')
    return [_gh(f'repos/{{owner}}/{{repo}}/actions/jobs/{j["id"]}/logs') for j in nc]


def run_head(run: str) -> str:
    """The commit the run's jobs built. Only a push run: a pull_request run's jobs check out the MERGE ref, whose specs are not
    those of `head_sha` (review of #673, N3), so its counts could differ from what ran."""
    info = json.loads(_gh(f'repos/{{owner}}/{{repo}}/actions/runs/{run}'))
    if info.get('event') != 'push':
        raise RuntimeError(f"run {run} is a {info.get('event')!r} run, not a push: its jobs did not build head_sha; use a run on main")
    return info['head_sha']


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('run')
    ap.add_argument('--write', action='store_true')
    args = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT / 'scripts'))
    import run_negative_controls as nc
    try:
        costs = measure(run_logs(args.run), spec_files())
        sha = run_head(args.run)
        counts = count_controls(specs_at(sha), costs, nc)
        loaded = [(p, json.loads(p.read_text(encoding='utf-8'))) for p in sorted(SPECS.glob('*.json'))]
        absent = sorted(p.name for p, s in loaded if nc.work(s) and p.name not in costs)
        if absent:
            raise ValueError(f'specs with controls that run in v24-ci but no line in the logs: {absent}')
    except (RuntimeError, ValueError) as e:
        print(f'::error title=nc spec costs::{e}')
        return 1
    total, controls = sum(costs.values()), sum(counts.values())
    per = round(total / controls, 2)
    out = json.dumps(table(args.run, costs, counts, per), indent=1) + '\n'
    print(f'::notice title=nc spec costs::{len(costs)} specs, {total} s over {controls} controls = {per} s per control')
    if args.write:
        if not math.isfinite(per) or per <= 0:
            print('::error title=nc spec costs::no usable mean')
            return 1
        TABLE.write_text(out, encoding='utf-8')
    else:
        print(out)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
