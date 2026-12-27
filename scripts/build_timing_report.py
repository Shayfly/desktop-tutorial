"""How long builds take: median, P95 and P99 per stage and for the queue wait, from exported evidence files (E13).

OFFLINE. It reads the JSON files that omni_prod/evidence_export.py wrote and nothing else: no database, no network. The
numbers come from `stage_timing`, which the worker writes into every finished build's evidence
(build_control.StageTimer); the arithmetic is omni_prod/metrics.py timing_report.

Every figure has its sample size beside it, and every line says how many builds its figures leave out. P95 needs at least 20 builds and P99 at least 100 (below that they are only
the slowest build); a smaller sample prints "not enough builds".

  python scripts/build_timing_report.py exports/ bld_1.json [--json]

Exit: 0 report printed; 1 report printed, but a file could not be read (named on stderr); 2 nothing to read.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from omni_prod.build_stages import STAGES  # noqa: E402
from omni_prod.metrics import timing_report  # noqa: E402

ORDER = (*STAGES, 'RUN')
TITLES = {'ready': 'Ready builds', 'not_ready': 'Failed or stopped builds (the last stage was cut short)'}


def files(paths) -> list[pathlib.Path]:
    found = []
    for path in map(pathlib.Path, paths):
        found += sorted(path.rglob('*.json')) if path.is_dir() else [path]
    return found


def load(paths) -> tuple[list[dict], list[str]]:
    exports, bad = [], []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or not isinstance(data.get('build'), dict) or not isinstance(data['build'].get('id'), str):
                raise ValueError('not an evidence export (no build.id)')
            exports.append(data)
        except (OSError, ValueError) as exc:
            bad.append(f'{path}: {exc}')
    return exports, bad


def cell(value) -> str:
    return 'not enough builds' if value is None else f'{value / 1000:.1f} s'


def line(name: str, row: dict, left_out: int, did_not_run: int | None = None) -> str:
    n = f"n={row['n']}"
    return f'  {name:<15}' + ''.join(f'{label} {cell(row[key])} ({n})'.ljust(34)
                                     for label, key in (('median', 'median'), ('P95', 'p95'), ('P99', 'p99'))) \
        + ('' if did_not_run is None else f'did not run it: {did_not_run}  ') + f'left out: {left_out}'


def percent(value) -> str:
    if value is None:
        return 'none'
    shown = round(value * 100, 1)
    return f'{min(shown, 99.9) if value < 1 else shown:g}%'          # one failure in a thousand is never "100%"


def model_lines(report: dict) -> list[str]:
    done = report['success']
    out = ['', f"Success rate: {percent(done['rate'])} ({done['ready']} ready, {done['failed']} failed); not counted: {done['cancelled']} stopped, "
               f"{done['unfinished']} not finished",
           'Model calls below are text and vision calls; image and video generation is not included']
    shown = {'model_ms': ('MODEL TIME', cell), 'attempts': ('MODEL ATTEMPTS', lambda v: 'not enough builds' if v is None else f'{v:g}'),
             'cache_share': ('CACHE SHARE', lambda v: 'not enough builds' if v is None else percent(v))}
    for group, title in (('ready', 'Model calls, ready builds'), ('not_ready', 'Model calls, failed or stopped builds')):
        rows, all_of = report['model'][group], report['model'][group]['totals']
        out += ['', title]
        for key, (name, words) in shown.items():
            row = rows[key]
            out.append(f'  {name:<15}' + ''.join(f"{label} {words(row[k])} (n={row['n']})".ljust(34)
                                                 for label, k in (('median', 'median'), ('P95', 'p95'), ('P99', 'p99'))) + f"left out: {row['left_out']}")
        cache, checks = all_of['cache'], all_of['checks']
        out.append(f"  over {all_of['builds']} build(s), left out: {all_of['left_out']}: {all_of['attempts']} attempts, {percent(all_of['answered_rate'])} answered "
                   f"({all_of['error']} failed, {all_of['unknown']} with no known end), {all_of['not_sent']} never sent; {all_of['fallbacks']} on a fallback route; "
                   f"cache hit in {percent(cache['hit_rate'])} of the {cache['reported']} that reported it; "
                   f"sandbox checks passed {percent(checks['pass_rate'])} of {checks['runs']} (the gates that run after the sandbox are not in it)")
    return out


def media_lines(media: dict) -> list[str]:
    names = {'image': 'Pictures', 'video': 'Clips', 'music': 'Music'}
    out = ['', f"Pictures, clips and music, over {media['builds']} build(s), ready, failed and stopped together; left out: {media['left_out']} (not recorded, invalid, "
               'recovered or continued)']
    if media['with_untimed_provider']:
        out.append(f"  {media['with_untimed_provider']} of these build(s) also had a provider whose calls are not timed (such as Replicate); its calls are not in any figure here")
    for kind, name in names.items():
        row = media['kinds'].get(kind)
        if row is None:
            out += ['', f'{name}: no request recorded']
            continue
        out += ['', f"{name}: {row['calls']} requests, {row['ok']} received{'' if kind == 'image' else ' (' + str(row['received_again']) + ' by asking again for one already paid for)'}, "
                    f"{row['refused']} refused, {row['failed']} failed, {row['not_ready']} not ready while the build waited, {row['unknown']} where it is not known whether it was made or "
                    f"charged, {row['open']} still running when the build ended" + ('' if kind == 'image' else f"; {row['not_sent']} more stopped before anything was sent")]
        if kind == 'image':
            out.append('  a picture that a limit stopped before its request is not counted here')
        else:
            out.append('  asking again for the same file counts as another request here; it is not paid for again')
        for title, key in (('ONE REQUEST', 'call_ms'), ('IN ONE BUILD', 'busy_ms_of_a_build')):
            out.append(f'  {title:<15}' + ''.join(f"{label} {'not enough' if row[key][k] is None else cell(row[key][k])} (n={row[key]['n']})".ljust(34)
                                                  for label, k in (('median', 'median'), ('P95', 'p95'), ('P99', 'p99'))) + f"left out: {row[key]['left_out']}")
        if row['call_ms']['slower']:
            out.append(f"  {row['call_ms']['slower']} request(s) took longer than the build waited and are not in ONE REQUEST, so its real figures are higher")
    if media['kinds']:
        out += ['', 'ONE REQUEST is a new request that ended well, its waiting included. IN ONE BUILD is the time in which at least one request of the kind was running, '
                    'whatever became of it']
    return out


def render(report: dict) -> str:
    status = ', '.join(f'{k} {v}' for k, v in sorted(report['status'].items())) or 'none'
    out = [f"Builds: {report['builds']} ({status}); repeated exports left out: {report['duplicates']}",
           f"Not in the stage figures: {report['unfinished']} not finished (queued or running), {report['not_recorded']} with no timing recorded, {report['partial']} recovered or "
           f"continued, {len(report['invalid'])} with an invalid timing" + (f" ({', '.join(report['invalid'])})" if report['invalid'] else ''),
           '', 'Queue wait (every build that recorded it)', line('QUEUE', report['queue_wait'], report['queue_wait']['left_out'])]
    if report['queue_wait_not_recorded']:
        out.append(f"  not recorded for {report['queue_wait_not_recorded']} build(s) with a timing")
    if report['older_stages']:
        out += ['', f"{report['older_stages']} build(s) measured with an older set of stages are left out of the stage figures, which are of version {report['stage_version']}",
                'The whole run means the same in every version, so it is given here for all of them']
        out += [line('RUN ' + group, row, row['left_out']) for group, row in report['run_all_versions'].items()]
    for group, title in TITLES.items():
        rows = report['stages'][group]
        out += ['', title]
        out += [line(s, rows[s], report['left_out'][group], report['did_not_run'][group][s]) for s in sorted(rows, key=lambda s: (ORDER.index(s) if s in ORDER else len(ORDER) - 1.5, s))] \
            or [f"  not enough builds (n=0) left out: {report['left_out'][group]}"]
    out += model_lines(report)
    out += media_lines(report['media']) if 'media' in report else []
    return '\n'.join(out)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('paths', nargs='+', help='evidence export files, or directories of them')
    parser.add_argument('--json', action='store_true', help='print the report as JSON (milliseconds)')
    args = parser.parse_args(argv)
    exports, bad = load(files(args.paths))
    for reason in bad:
        print(f'not read: {reason}', file=sys.stderr)
    if not exports:
        print('no evidence export to read', file=sys.stderr)
        return 2
    report = timing_report(exports)
    print(json.dumps({**report, 'unreadable_files': len(bad)}, ensure_ascii=False, indent=2) if args.json else render(report))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
