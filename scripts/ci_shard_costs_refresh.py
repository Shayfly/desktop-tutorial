"""Rebuild scripts/ci_shard_costs.json from pytest junit reports (CI performance, 2026-12-21).

    python3 scripts/ci_shard_costs_refresh.py REPORT.xml [REPORT.xml ...] [--write]
    python3 scripts/ci_shard_costs_refresh.py --log REPORT.xml     (CI: one `CI-SHARD-COST <file> <seconds>` line per file)
    python3 scripts/ci_shard_costs_refresh.py --from-log JOB_LOG.txt [JOB_LOG.txt ...] [--write]
        (rebuild the table from the job logs of the four tests-shard jobs of one run: the lines the step above printed)

Seconds per test FILE = the sum of the `time` of its testcases. The reports are those of one full run of `pytest tests`
(the merged `pytest-report.xml` artifact of a v24-ci run, or `--junitxml` of a local run on a runner of the same size).
A report with no testcase raises; so does a testcase that maps to no file in the repository (in --log mode such a
testcase, a module skipped at import time, is left out with a ::warning and counted). A flag that is not --write, --log
or --from-log raises. Without --write the table is printed, never written. --from-log needs the logs of EVERY shard of
one run (the `--ci-shard=I/N` line of each log): logs of three shards of four raise, so a table is never rebuilt from
a part of the suite. A line for a file that is no longer in the repository is left out and named on stderr."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = ROOT / 'scripts' / 'ci_shard_costs.json'
NOTE = ('Measured seconds per test file (sum of the testcase times of one full `pytest tests` run), read by '
        'scripts/ci_shard_plugin.py to balance the tests-shard jobs by time instead of by file size. A file not listed '
        'is new and is weighed by its size at the table\'s median seconds per byte. Rebuild from a junit report: '
        'python3 scripts/ci_shard_costs_refresh.py REPORT.xml --write; or from the job logs of the four tests-shard jobs of one run: '
        'python3 scripts/ci_shard_costs_refresh.py --from-log LOG ... --write')


def file_of(classname: str) -> str:
    parts = classname.split('.')
    for i in range(1, len(parts) + 1):
        cand = '/'.join(parts[:i]) + '.py'
        if (ROOT / cand).is_file():
            return cand
    raise ValueError(f'no test file for testcase class {classname!r}')


def costs(reports, unmapped: list | None = None) -> dict[str, float]:
    """Seconds per file. A testcase whose class names no file raises, unless `unmapped` is a list: then it is
    appended there and left out (the CI log mode, where a module skipped at import time has no class)."""
    out: dict[str, float] = {}
    n = 0
    for rep in reports:
        for tc in ET.parse(rep).getroot().iter('testcase'):
            n += 1
            try:
                f = file_of(tc.get('classname', ''))
            except ValueError:
                if unmapped is None:
                    raise
                unmapped.append(f"{tc.get('classname', '')!r} {tc.get('name', '')!r}")
                continue
            out[f] = out.get(f, 0.0) + float(tc.get('time', 0))
    if n == 0:
        raise ValueError('the reports hold no testcase')
    return {k: max(round(v, 2), 0.01) for k, v in sorted(out.items())}   # every measured file is listed, so an unlisted one is NEW


_LOG_LINE = re.compile(r'CI-SHARD-COST (\S+) ([0-9]+(?:\.[0-9]+)?)\s*$')
_SHARD_LINE = re.compile(r'scripts\.ci_shard_plugin.*--ci-shard=(\d+)/(\d+)')
# GitHub stores the workflow command `::notice title=..::text` as `##[notice]text` in the job log; the raw form is kept too
_NOTICE_LINE = re.compile(r'(?:::notice title=ci shard cost::|##\[notice\])\d+ of (\d+) test files')


def from_logs(paths, gone: list | None = None) -> dict[str, float]:
    """Seconds per file from the `CI-SHARD-COST` lines of job logs. Raises when a file is on two lines (two shards ran
    it), when no log has a line, and when the logs do not cover every shard of one run (the `--ci-shard=I/N` line of each
    log: all of 1..N, once each, one N). Every log must hold at least one cost line and exactly one `::notice ... N of M
    test files` line whose M equals the number of cost lines in that log: the cost step runs only on success, so the log of
    a failed shard has no lines and raises, and a log cut short raises (the error names the log and both numbers). "One
    run" means one N: the logs carry no checked-out SHA, so that they are the logs of ONE run is the operator's job
    (take all four from the same run and attempt). A line for a file that is no longer in the repository is left out and appended
    to `gone` when a list is given."""
    out: dict[str, float] = {}
    shards: list[tuple[int, int]] = []
    for path in paths:
        mine: set[tuple[int, int]] = set()
        lines = 0
        notices: list[int] = []
        for line in open(path, encoding='utf-8', errors='replace'):
            m = _SHARD_LINE.search(line)
            if m:
                mine.add((int(m.group(1)), int(m.group(2))))
            m = _NOTICE_LINE.search(line)
            if m:
                notices.append(int(m.group(1)))
            m = _LOG_LINE.search(line)
            if not m:
                continue
            lines += 1
            name, sec = m.group(1), float(m.group(2))
            if name in out:
                raise ValueError(f'{name} is on two CI-SHARD-COST lines: two shards ran the same file')
            if (ROOT / name).is_file():
                out[name] = max(round(sec, 2), 0.01)
            elif gone is not None:
                gone.append(name)
        if lines == 0:
            raise ValueError(f'{path}: no CI-SHARD-COST line (a failed shard never prints them: use the logs of a green run)')
        if notices != [lines]:
            raise ValueError(f'{path}: the log holds {lines} CI-SHARD-COST line(s) but its notice lines say {notices} '
                             'test files (expected exactly one notice, equal to the number of lines)')
        if len(mine) != 1:
            raise ValueError(f'{path}: expected one --ci-shard=I/N line, found {sorted(mine)}')
        shards.extend(mine)
    if not out:
        raise ValueError('the logs hold no CI-SHARD-COST line')
    totals = {n for _, n in shards}
    if len(totals) != 1 or sorted(i for i, _ in shards) != list(range(1, totals.copy().pop() + 1)):
        raise ValueError(f'the logs do not cover every shard of one run exactly once: {sorted(shards)}')
    return dict(sorted(out.items()))


def main(argv) -> int:
    unknown = [a for a in argv if a.startswith('--') and a not in ('--write', '--log', '--from-log')]
    if unknown:
        raise SystemExit(f'unknown flag(s) {", ".join(unknown)}: only --write, --log and --from-log exist')
    write = '--write' in argv
    log = '--log' in argv
    from_log = '--from-log' in argv
    if (write and log) or (log and from_log):
        raise SystemExit('--log does not go with --write or --from-log')
    reports = [a for a in argv if not a.startswith('--')]
    if not reports:
        print(__doc__)
        return 2
    if from_log:
        gone: list[str] = []
        table = from_logs(reports, gone)
        if gone:
            print(f'{len(gone)} line(s) name a file that is no longer in the repository and are left out: '
                  + ', '.join(sorted(gone)[:8]), file=sys.stderr)
        text = json.dumps({'_': NOTE, 'costs': table}, indent=1, ensure_ascii=False) + '\n'
        if write:
            OUT.write_text(text, encoding='utf-8')
        print(f'{len(table)} files, {sum(table.values()):.0f} s' + (f', written to {OUT}' if write else ' (not written)'))
        return 0
    if log:   # the job log is readable where the report artifact is not: a refresh can be rebuilt from these lines
        unmapped: list[str] = []
        table = costs(reports, unmapped)
        for name, sec in table.items():
            print(f'CI-SHARD-COST {name} {sec}')
        for one in unmapped[:5]:
            print(f'::warning title=ci shard cost::a testcase names no test file and is left out: {one}')
        from scripts.ci_shard import load_costs
        known = load_costs(OUT)
        new = sorted(f for f in table if f not in known)
        print(f'::notice title=ci shard cost::{len(new)} of {len(table)} test files of this shard are not in the cost table'
              + (f': {", ".join(new[:8])}' if new else '') + f'; {len(unmapped)} testcase(s) without a file')
        return 0
    table = costs(reports)
    text = json.dumps({'_': NOTE, 'costs': table}, indent=1, ensure_ascii=False) + '\n'
    if write:
        OUT.write_text(text, encoding='utf-8')
    print(f'{len(table)} files, {sum(table.values()):.0f} s' + (f', written to {OUT}' if write else ' (not written)'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
