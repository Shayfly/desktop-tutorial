"""Shard the PostgreSQL job (2026-11-29). `pg-tests` of intake-budget-pg ran as one job: 17 min 59 s on main 6b21021 (run
46265898822, of its 20-minute limit; focused pytest 3:13, per-file loop 2:36, negative controls 11:37) and was cancelled
at 20:00 on #591 (job 141361759124). The PostgreSQL suite only grows, so the job is now N parallel shards, each with its
own Postgres and Redis service (matrix `shard`, the pattern of v24-ci's `tests-shard` and `negative-controls`; the
negative controls share by NC_SHARD, scripts/run_negative_controls.py).

The test files are split here. A UNIT is what one process runs and never splits: a `--group NAME f1 f2 ..` (one pytest
process for all its files: the focused step, whose process composition must not change) or each file of `--each f1 f2 ..`
(its own process). Units are balanced by MEASURED seconds (scripts/pg_unit_costs.json) with scripts/ci_shard.assign, the
function that already shards the general suite.

    python scripts/pg_shard.py I/N --group focused tests/a.py tests/b.py --each tests/c.py tests/d.py [--github-output]
        prints  focused=<files of the group, when shard I owns it>  and  isolated=<the --each files shard I owns>

Before it prints, it computes EVERY shard of N and requires that together they run each listed file exactly once, and that
no shard is empty. Anything else exits 2 with an ::error: a dropped or duplicated test file is never a quiet pass. A bad
spec ("I/N" with 1 <= I <= N, see ci_shard.parse), a duplicate file, an unreadable cost table, a cost that is not a
finite positive number: ValueError, no default.
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.ci_shard import assign, parse   # noqa: E402  (law 9: the one partition function)

COSTS_FILE = ROOT / 'scripts' / 'pg_unit_costs.json'
DEFAULT_COST = 10.0       # seconds, for a unit the table does not list (said with a ::warning, never silently)
SCALE = 10                # ci_shard.assign takes integer weights: tenths of a second


def costs(path: Path = COSTS_FILE) -> dict:
    table = json.loads(path.read_text(encoding='utf-8'))['costs']
    bad = [k for k, v in table.items() if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0]
    if bad:
        raise ValueError(f'{path.name}: a cost must be a finite positive number: {bad[:3]}')
    return table


def parse_units(args: list[str]) -> list[tuple[str, list[str]]]:
    """[(unit name, files)] from `--group NAME f..` and `--each f..` (any order). A unit name is its group's NAME or the file."""
    units: list[tuple[str, list[str]]] = []
    i = 0
    while i < len(args):
        flag = args[i]
        if flag == '--group':
            if i + 1 >= len(args):
                raise ValueError('--group needs a NAME')
            name = args[i + 1]
            i += 2
            files = []
            while i < len(args) and not args[i].startswith('--'):
                files.append(args[i])
                i += 1
            if not files:
                raise ValueError(f'--group {name} has no file')
            units.append((name, files))
        elif flag == '--each':
            i += 1
            n = 0
            while i < len(args) and not args[i].startswith('--'):
                units.append((args[i], [args[i]]))
                i += 1
                n += 1
            if not n:
                raise ValueError('--each has no file')
        else:
            raise ValueError(f'unknown argument {flag!r}')
    names = [n for n, _ in units]
    files = [f for _, fs in units for f in fs]
    for what, seq in (('unit', names), ('file', files)):
        dup = sorted({x for x in seq if seq.count(x) > 1})
        if dup:
            raise ValueError(f'a {what} is listed twice: {dup[:3]}')
    if not units:
        raise ValueError('no unit given')
    return units


def plan(units: list[tuple[str, list[str]]], total: int, table: dict) -> dict[int, list[tuple[str, list[str]]]]:
    """shard number -> the units it runs. Heaviest first onto the lightest shard (ci_shard.assign)."""
    weights = {name: max(1, round(float(table.get(name, DEFAULT_COST)) * SCALE)) for name, _ in units}
    shard_of = assign(weights, total)
    out: dict[int, list] = {k: [] for k in range(1, total + 1)}
    for unit in units:
        out[shard_of[unit[0]]].append(unit)
    return out


def verify_cover(units, by_shard, total: int) -> list[str]:
    """What is wrong with the split (an empty list means every listed file runs in exactly one shard)."""
    problems = []
    listed = sorted(f for _, fs in units for f in fs)
    ran = sorted(f for us in by_shard.values() for _, fs in us for f in fs)
    if ran != listed:
        missing = sorted(set(listed) - set(ran))
        extra = sorted(f for f in set(ran) if ran.count(f) > listed.count(f))
        problems.append(f'the {total} shards do not run each listed file exactly once: '
                        f'dropped {missing[:5]}, run twice {extra[:5]} ({len(ran)} runs of {len(listed)} files)')
    if sorted(by_shard) != list(range(1, total + 1)):
        problems.append(f'shards {sorted(by_shard)} are not 1..{total}')
    for k, us in sorted(by_shard.items()):
        if not us:
            problems.append(f'shard {k}/{total} holds no unit')
    return problems


class CoverError(RuntimeError):
    """The split of the units over the shards drops or repeats a file, or leaves a shard empty."""


def select(units, spec: str, table: dict):
    index, total = parse(spec)
    by_shard = plan(units, total, table)
    problems = verify_cover(units, by_shard, total)
    if problems:
        raise CoverError('\n'.join(problems))
    return index, total, by_shard


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    spec, rest = argv[0], argv[1:]
    github_output = False
    if '--github-output' in rest:
        rest = [a for a in rest if a != '--github-output']
        github_output = True
    units = parse_units(rest)
    table = costs()
    for name, _ in units:
        if name not in table:
            print(f'::warning title=pg shards::no measured cost for {name}: counted as {DEFAULT_COST:g} s '
                  f'(add it to {COSTS_FILE.relative_to(ROOT)})')
    try:
        index, total, by_shard = select(units, spec, table)
    except CoverError as exc:
        for line in str(exc).splitlines():
            print(f'::error title=pg shards::{line}')
        return 2
    mine = by_shard[index]
    load = {k: sum(float(table.get(n, DEFAULT_COST)) for n, _ in us) for k, us in by_shard.items()}
    print(f'::notice title=pg shard {index}/{total}::{len(mine)} of {len(units)} units, ~{load[index]:.0f} s here; '
          f'estimated seconds per shard: ' + ', '.join(f'{k}={v:.0f}' for k, v in sorted(load.items())))
    # the group is named by its first --group; its files are the unit with more than its own name
    groups = [(n, fs) for n, fs in units if fs != [n]]
    group_names = {n for n, _ in groups}
    outputs = {}
    for gname, fs in groups:
        outputs[gname] = ' '.join(fs) if any(n == gname for n, _ in mine) else ''
    outputs['isolated'] = ' '.join(f for n, fs in mine if n not in group_names for f in fs)
    for key, value in outputs.items():
        print(f'{key}={value}')
    if github_output:
        target = os.environ.get('GITHUB_OUTPUT')
        if not target:
            raise ValueError('--github-output needs GITHUB_OUTPUT')
        with open(target, 'a', encoding='utf-8') as fh:
            for key, value in outputs.items():
                fh.write(f'{key}={value}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
