"""One line per trial build of the website engine: estimate, actual cost by stage, minutes, gates, open findings, effects, his score
(docs/design/site-engine.md, package P4). READ ONLY on the database; no paid call.

Two sources, never both, as scripts/build_cost_profile.py:
  --input FILE.json   {"build": {...}, "attempts": [...], "usage": [...]}, build.evidence_json holding site_route, codegen_tools, site_art
  --build-id ID       read-only SELECTs for that one build; refused without --owner-approved "<his words and the date>" and
                      without OMNI_DATABASE_URL. Not run by CI or by any agent on its own.

  python scripts/site_engine_trial.py --input build.json [--score 4] [--append]

--append adds the line to omni_prod/site_content/engine_trials.jsonl, which the estimate reads once it is on main. A cost that is
not fully recorded is written as null, never 0, and such a line is not a measurement.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from decimal import Decimal

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import build_cost_profile as CLI  # noqa: E402  (the script: its read-only rows)
from omni_prod.build_cost_profile import build_profile  # noqa: E402
from omni_prod.site_content import estimate as E  # noqa: E402

EVIDENCE_SQL = """
SELECT evidence_json -> 'site_route', evidence_json -> 'codegen_tools', evidence_json -> 'site_art'
FROM build_jobs WHERE id = %s
""".strip()


def read_evidence(url: str, build_id: str, connect=None) -> dict:
    if connect is None:
        import psycopg
        connect = psycopg.connect
    with connect(url, connect_timeout=15) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute('SET LOCAL statement_timeout = 30000')
            cur.execute(EVIDENCE_SQL, (build_id,))
            rows = cur.fetchall()
    if not rows:
        return {}
    return dict(zip(('site_route', 'codegen_tools', 'site_art'), rows[0]))


def _costs(profile: dict, art: dict | None) -> tuple[dict, str | None]:
    """({stage: dollars or None}, the total or None). One unrecorded or partly recorded stage makes the total unknown."""
    stages, total, whole = {}, Decimal('0'), bool(profile['stages'])
    for name, stage in profile['stages'].items():
        cost = stage['cost_usd']
        full = cost['value'] is not None and cost['known'] == cost['of']
        stages[name] = str(cost['value']) if full else None
        if full:
            total += cost['value']
        else:
            whole = False
    if art is not None:                 # the site's pictures keep their own journal: the quoted spend in the build's evidence
        quoted = (art.get('cost') or {}).get('quoted_usd')
        stages['site_art (quoted)'] = quoted
        if quoted is None:
            whole = False
        else:
            total += Decimal(str(quoted))
    return stages, str(total) if whole and total > 0 else None


def _findings(site_route: dict) -> tuple[dict, list]:
    """(what the gates recorded, the findings still open at the end)."""
    page = site_route.get('full_page') or {}
    review = (site_route.get('crew') or {}).get('review') or {}
    looks = review.get('looks') or []
    open_ = [str(f) for f in page.get('findings') or ()]
    if looks and review.get('status') != 'passed':
        open_ += [f'review: {f.get("problem")}' for f in looks[-1].get('findings') or ()]
    gates = {'page_gate_rounds': page.get('rounds'), 'page_gate_findings': len(page.get('findings') or ()) if page else None,
             'review_status': review.get('status')}
    return gates, open_


def record(build: dict, attempts: list, usage: list, *, score: int | None, measured: list) -> dict:
    evidence = build.get('evidence_json') or {}
    site_route = evidence.get('site_route') or {}
    if not site_route.get('reading'):
        raise SystemExit('refused: this build carries no site reading, so it is not a build of the engine')
    profile = build_profile(build, attempts, usage)
    stages, total = _costs(profile, evidence.get('site_art'))
    wall = profile['wall_seconds']
    gates, open_ = _findings(site_route)
    found = E.estimate([m for m in measured if m['build_id'] != build.get('id')])
    return {'build_id': build.get('id'), 'status': build.get('status'), 'mechanism': site_route['reading'].get('mechanism'),
            'estimate': {'basis': found['basis'], 'usd': [None if x is None else str(x) for x in found['usd']],
                         'minutes': found['minutes']},
            'cost_usd': total, 'cost_by_stage_usd': stages,
            'minutes': None if not wall else round(float(wall['value']) / 60, 1),
            'gates': gates, 'open_findings': open_, 'effects': site_route.get('effects'), 'score': score}


def run(argv: list[str], out=None, environ=None, connect=None, ledger: pathlib.Path | None = None) -> int:
    out, environ, ledger = out or sys.stdout, os.environ if environ is None else environ, ledger or E.LEDGER
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--input')
    parser.add_argument('--build-id')
    parser.add_argument('--owner-approved', default='')
    parser.add_argument('--score', type=int, choices=range(1, 6), help="the owner's own score, 1 to 5; never filled in for him")
    parser.add_argument('--append', action='store_true')
    args = parser.parse_args(argv)
    if bool(args.input) == bool(args.build_id):
        parser.error('give exactly one of --input or --build-id')
    if args.input:
        data = json.loads(pathlib.Path(args.input).read_text(encoding='utf-8'))
        build, attempts, usage = data['build'], data['attempts'], data.get('usage') or []
    else:
        url = (environ.get('OMNI_DATABASE_URL') or '').strip()
        if not args.owner_approved.strip() or not url:
            print("refused: a read in production needs --owner-approved (the owner's words) and OMNI_DATABASE_URL; nothing was read.",
                  file=sys.stderr)
            return 2
        build, attempts, usage = CLI.read_build(url, args.build_id, connect)
        if build is None:
            print(f'no build_jobs row with id {args.build_id!r}', file=sys.stderr)
            return 1
        build['evidence_json'] = {**(build.get('evidence_json') or {}), **read_evidence(url, args.build_id, connect)}
    line = json.dumps(record(build, attempts, usage, score=args.score, measured=E.history(ledger)), ensure_ascii=False,
                      default=str)
    print(line, file=out)
    if args.append:
        with ledger.open('a', encoding='utf-8') as fh:
            fh.write(line + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
