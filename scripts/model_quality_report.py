"""Quality, time, attempts and cost per COMPLETED task, for every model and type of task, from exported evidence files (E04).

OFFLINE. It reads the JSON files that omni_prod/evidence_export.py wrote and nothing else: no database, no network, no model. The
arithmetic is omni_prod/model_quality.py, the same as the section on the owner's cost page.

  python scripts/model_quality_report.py exports/ bld_1.json [--json]

Exit: 0 report printed; 1 report printed, but a file could not be used (named on stderr); 2 nothing to read.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from omni_prod.model_quality import CHECK_BROKE, FAILED, NO_ANSWER, NOT_JUDGED, PASSED, RETURNED, quality_report  # noqa: E402


def load(paths) -> tuple[dict, list[str]]:
    builds, bad = {}, []
    files = [f for p in map(pathlib.Path, paths) for f in (sorted(p.rglob('*.json')) if p.is_dir() else [p])]
    for path in files:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            build, rows = (data.get('build'), data.get('model_attempts')) if isinstance(data, dict) else (None, None)
            if not isinstance(build, dict) or not isinstance(build.get('id'), str):
                raise ValueError('not an evidence export (no build.id)')
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise ValueError('no model_attempts: exported before the call records were part of the export')
            if build['id'] in builds:
                raise ValueError(f"build {build['id']} was already read from another file")
            builds[build['id']] = (build.get('status'), rows, (data.get('repair') or {}).get('snapshots'))
        except (OSError, ValueError) as exc:
            bad.append(f'{path}: {exc}')
    return builds, bad


def figure(value, complete: bool, form: str) -> str:
    return 'none completed' if value is None else ('' if complete else 'at least ') + form.format(value)


def render(report: dict) -> str:
    out = [f"Finished builds: {report['builds']}. Left out: {report['unfinished_builds']} not finished, "
           f"{report['builds_without_calls']} with no call recorded. "
           f"{report['builds_not_judged']} builds hold tasks nobody judged (never checked, or the rounds do not match the checks); "
           f"their cost is not in the cost per completed task.",
           'Cost and time are per completed task and include the tasks that failed.', '', 'Tasks judged by the checks']
    figures = lambda r: (f"cost {figure(r['cost_per_completed_usd'], r['cost_complete'], '${}')}; "
                         f"time {figure(r['seconds_per_completed'], r['time_complete'], '{} s')}")
    for r in (r for r in report['per_model_task'] if r['judged_by'] == 'verification'):
        x = r['results']
        rate = 'not judged' if r['pass_rate'] is None else f"{r['pass_rate']:.1%} of {r['judged']}"
        out.append(f"  {r['stage']:<13}{r['model']:<24}passed {rate}; tasks {r['tasks']}: passed {x[PASSED]}, failed a check {x[FAILED]}, "
                   f"returned by review {x[RETURNED]}, check broke {x[CHECK_BROKE]}, not judged {x[NOT_JUDGED]}, no answer {x[NO_ANSWER]}; "
                   f"calls per task {r['calls_per_task']}; {figures(r)}")
    out += ['', 'Products by the model that wrote the code (code + repairs + reviews)']
    out += [f"  {r['model']:<24}ready {r['ready']} of {r['products']} ({r['passed_first_check']} at the first check, unknown for {r['first_check_unknown']}); "
            f"repairs per product {r['repairs_per_product']}; {figures(r)}" for r in report['per_writer']]
    out += ['', 'Tasks with no check of their own (completed = the model answered; not a quality score)']
    out += [f"  {r['stage']:<26}{r['model']:<24}answered {r['completed']} of {r['tasks']}; {figures(r)}"
            for r in report['per_model_task'] if r['judged_by'] != 'verification']
    return '\n'.join(out)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('paths', nargs='+', help='evidence export files, or directories of them')
    parser.add_argument('--json', action='store_true', help='print the report as JSON')
    args = parser.parse_args(argv)
    builds, bad = load(args.paths)
    for reason in bad:
        print(f'not used: {reason}', file=sys.stderr)
    if not builds:
        print('no evidence export to read', file=sys.stderr)
        return 2
    report = quality_report(builds)
    print(json.dumps({**report, 'files_not_used': len(bad)}, ensure_ascii=False, indent=2) if args.json else render(report))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
