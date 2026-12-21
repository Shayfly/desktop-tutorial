"""Rebuild scripts/ci_shard_costs.json from pytest junit reports (CI performance, 2026-12-21).

    python3 scripts/ci_shard_costs_refresh.py REPORT.xml [REPORT.xml ...] [--write]
    python3 scripts/ci_shard_costs_refresh.py --log REPORT.xml     (CI: one `CI-SHARD-COST <file> <seconds>` line per file)

Seconds per test FILE = the sum of the `time` of its testcases. The reports are those of one full run of `pytest tests`
(the merged `pytest-report.xml` artifact of a v24-ci run, or `--junitxml` of a local run on a runner of the same size).
A report with no testcase raises; so does a testcase that maps to no file in the repository (in --log mode such a
testcase, a module skipped at import time, is left out with a ::warning and counted). A flag that is not --write or --log
raises. Without --write the table is printed, never written."""
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = ROOT / 'scripts' / 'ci_shard_costs.json'
NOTE = ('Measured seconds per test file (sum of the testcase times of one full `pytest tests` run), read by '
        'scripts/ci_shard_plugin.py to balance the tests-shard jobs by time instead of by file size. A file not listed '
        'is new and is weighed by its size at the table\'s median seconds per byte. Rebuild: python3 scripts/ci_shard_costs_refresh.py '
        'REPORT.xml --write')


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


def main(argv) -> int:
    unknown = [a for a in argv if a.startswith('--') and a not in ('--write', '--log')]
    if unknown:
        raise SystemExit(f'unknown flag(s) {", ".join(unknown)}: only --write and --log exist')
    write = '--write' in argv
    log = '--log' in argv
    if write and log:
        raise SystemExit('--write and --log do not go together')
    reports = [a for a in argv if not a.startswith('--')]
    if not reports:
        print(__doc__)
        return 2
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
