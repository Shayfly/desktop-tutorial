#!/usr/bin/env python3
"""The free layer of the brief pack (benchmarks/README.md): what the platform understands and plans from each brief.

    python scripts/run_planning_benchmark.py                 # every brief, and proof that every check can fail
    python scripts/run_planning_benchmark.py arena-of-champions --json out.json

No build, no model, no payment: a PLANNING CHECK, never "the build succeeded". Exit code: 0 when nothing new is wrong
(known failures are listed, and counted as failures in the score), 1 on a new failure, an error, a check that cannot
fail, a known failure that cannot pass, or a record whose failure no longer happens. No workflow calls it: the pack
measures, and it stops no build and no merge without the owner's decision.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from omni_prod.benchmark_suite import load_pack, run_planning_check  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='run_planning_benchmark')
    ap.add_argument('ids', nargs='*', help='case ids; none = the whole pack')
    ap.add_argument('--json', help='write the full result, facts included, to this file')
    args = ap.parse_args(argv)
    pack = load_pack()
    unknown = set(args.ids) - {c['id'] for c in pack}
    if unknown:
        ap.error(f'no such case: {sorted(unknown)}')
    result = run_planning_check([c for c in pack if not args.ids or c['id'] in args.ids])
    git = subprocess.run(['git', 'describe', '--always', '--dirty', '--abbrev=40'], cwd=ROOT, capture_output=True, text=True)
    result['version'] = git.stdout.strip() or 'unknown'
    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'PLANNING CHECK (no build, no model) | version {result["version"]} | flags {result["flags"]}')
    for r in result['results']:
        passed = sum(c['status'] == 'pass' for c in r['checks'])
        print(f'{r["id"]}: {r["outcome"]} | {passed}/{len(r["checks"])} checks, score {r["score"]:.2f} of {r["pass_score"]:.2f} needed'
              f' | {r["duration_ms"]} ms' + (f' | {r["error"]}' if 'error' in r else ''))
        for c in r['checks']:
            if c['status'] != 'pass' or 'note' in c:
                print(f'  {c["status"]}: {c["id"]}: {c.get("wrong") or c["note"]}' + (f' | cause: {c["cause"]}' if 'cause' in c else ''))
    states = [p['state'] for r in result['results'] for p in r['proof']]
    print(f'proof that the checks can fail: {states.count("caught")} caught by a counter-brief, '
          f'{states.count("already failing")} already failing, {len(result["dead_checks"])} dead {result["dead_checks"] or ""}')
    print(f'proof that the known failures can pass: {states.count("can pass")} by a pro-brief, '
          f'{len(result["stuck_checks"])} cannot {result["stuck_checks"] or ""}')
    if result['stale_records']:
        print(f'stale records (remove them): {result["stale_records"]}')
    print(f'outcomes: {result["outcomes"]} | {result["wall_ms"]} ms')
    wrong = result['dead_checks'] or result['stuck_checks'] or result['stale_records']
    return 1 if result['outcomes']['fail'] or result['outcomes']['error'] or wrong else 0


if __name__ == '__main__':
    raise SystemExit(main())
