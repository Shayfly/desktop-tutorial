"""Which skills change what the customer gets: one READ-ONLY, AGGREGATED query over finished builds (skill selection, stage B, part A).

Every build stores `evidence_json.skills_effect`: per skill NOT_RUN | GUIDANCE_ONLY | CHECKS_RAN_CLEAN | FINDING_CLEARED |
FINDING_OPEN (omni_prod/skill_effect.py), and since #818 `evidence_json.skill_loading.kind` (content_site | web | game |
unknown | not_recorded for an older build). This counts builds per (kind, skill, status). It reads no prompt, no project
and no account: the SELECT names `evidence_json` paths and `finished_at` only, and the result is counts.

Counted: delivered builds (release_ready) only, without our own checks (the nightly self-test, and builds paid by the
internal QA budget). THE OWNER'S OWN BUILDS ARE COUNTED, so the numbers are not "customers only".

THE OWNER'S WORDS ARE REQUIRED. A read in production needs his explicit approval for each read (CLAUDE.md section 5; the
orchestrator, 2026-12-20). The script refuses to connect without `--owner-approved "<his words and the date>"`; the text is
printed with the result so the approval travels with the numbers. It is not run by CI or by any agent on its own.

  python scripts/skill_effect_aggregate.py --print-sql
  OMNI_DATABASE_URL=... python scripts/skill_effect_aggregate.py --owner-approved "<words, date>" [--days 30]
"""
from __future__ import annotations

import argparse
import os
import sys

MAX_DAYS = 365

SQL = """
SELECT COALESCE(b.evidence_json -> 'skill_loading' ->> 'kind', 'not_recorded') AS kind,
       s.key AS skill,
       s.value AS status,
       count(*) AS builds
FROM build_jobs AS b
CROSS JOIN LATERAL jsonb_each_text(COALESCE(b.evidence_json -> 'skills_effect', '{}'::jsonb)) AS s(key, value)
WHERE b.finished_at IS NOT NULL
  AND b.finished_at > now() - make_interval(days => %s)
  AND b.evidence_json ->> 'release_ready' = 'true'
  AND COALESCE(b.evidence_json -> 'economics_quote' -> 'components' ->> 'nightly_selftest', 'false') <> 'true'
  AND COALESCE(b.evidence_json -> 'economics_quote' -> 'funding' ->> 'funding_source', '') <> 'internal_qa'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3
""".strip()


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--print-sql', action='store_true', help='print the one statement and exit; connects to nothing')
    parser.add_argument('--owner-approved', default='', help="the owner's words approving this read, and the date")
    parser.add_argument('--days', type=int, default=30, help=f'finished builds of the last N days (1..{MAX_DAYS})')
    args = parser.parse_args(argv)
    if not 1 <= args.days <= MAX_DAYS:
        parser.error(f'--days must be 1..{MAX_DAYS}')
    return args


def run(argv: list[str], out=None, environ=None, connect=None) -> int:
    out = out or sys.stdout
    environ = os.environ if environ is None else environ
    args = parse(argv)
    if args.print_sql:
        print(SQL, file=out)
        return 0
    if not args.owner_approved.strip():
        print("refused: no --owner-approved. A read in production needs the owner's explicit approval for each read.", file=sys.stderr)
        return 2
    url = (environ.get('OMNI_DATABASE_URL') or '').strip()
    if not url:
        print('refused: OMNI_DATABASE_URL is not set; nothing was read.', file=sys.stderr)
        return 2
    if connect is None:                # the tests hand in a fake connection; production imports the driver here
        import psycopg
        connect = psycopg.connect
    with connect(url, connect_timeout=15) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute('SET LOCAL statement_timeout = 30000')
            cur.execute(SQL, (args.days,))
            rows = cur.fetchall()
    print(f'# owner approval: {args.owner_approved.strip()}', file=out)
    print(f'# finished builds of the last {args.days} days; counts only', file=out)
    print('kind,skill,status,builds', file=out)
    for kind, skill, status, builds in rows:
        print(f'{kind},{skill},{status},{builds}', file=out)
    return 0


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
