"""Where one build spent its tokens, money and time: a READ-ONLY profile of ONE build (owner V10, 2026-12-20).

Two sources, never both:
  --input FILE.json     the rows of one build, already exported: {"build": {...}, "attempts": [...], "usage": [...]}. No database.
  --build-id ID         one read-only SELECT per table for that single build. THE OWNER'S WORDS ARE REQUIRED: it refuses without
                        --owner-approved "<his words and the date>" and without OMNI_DATABASE_URL. It is not run by CI or by
                        any agent on its own, and it never runs on production by itself.

The SELECTs name columns, never `evidence_json` as a whole: only the three evidence keys the profile reads (repair_rounds,
repair_stop_reason, economics_settlement.cost_record) are pulled, so no
prompt, no generated file, no account id and no e-mail leaves the database. Pure maths: omni_prod/build_cost_profile.py.

  python scripts/build_cost_profile.py --print-sql
  python scripts/build_cost_profile.py --input build.json [--json]
  OMNI_DATABASE_URL=... python scripts/build_cost_profile.py --build-id <id> --owner-approved "<words, date>" [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from decimal import Decimal

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from omni_prod.build_cost_profile import build_profile, render_text  # noqa: E402

BUILD_SQL = """
SELECT id, status, repair_rounds, started_at, finished_at, build_seconds,
       jsonb_build_object('repair_rounds', evidence_json -> 'repair_rounds',
                          'repair_stop_reason', evidence_json -> 'repair_stop_reason',
                          'economics_settlement', jsonb_build_object(
                              'cost_record', evidence_json -> 'economics_settlement' -> 'cost_record')) AS evidence_json
FROM build_jobs WHERE id = %s
""".strip()

ATTEMPTS_SQL = """
SELECT attempt_seq, kind, task_type, model, provider, selection_reason, input_tokens, output_tokens, cached_tokens,
       latency_ms, metered_cost_usd, provider_reported_cost_usd, authorized_cost_usd, outcome
FROM task_attempts WHERE build_id = %s ORDER BY attempt_seq
""".strip()

USAGE_SQL = """
SELECT provider, requirement_id, pricing_version, estimated_cost_usd, actual_cost_usd,
       usage_json -> 'computed_cost_usd' AS computed_cost_usd
FROM provider_usage_events WHERE build_id = %s ORDER BY id
""".strip()

BUILD_COLS = ('id', 'status', 'repair_rounds', 'started_at', 'finished_at', 'build_seconds', 'evidence_json')
ATTEMPT_COLS = ('attempt_seq', 'kind', 'task_type', 'model', 'provider', 'selection_reason', 'input_tokens', 'output_tokens',
                'cached_tokens', 'latency_ms', 'metered_cost_usd', 'provider_reported_cost_usd', 'authorized_cost_usd', 'outcome')
USAGE_COLS = ('provider', 'requirement_id', 'pricing_version', 'estimated_cost_usd', 'actual_cost_usd', 'computed_cost_usd')


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--print-sql', action='store_true', help='print the three statements and exit; connects to nothing')
    parser.add_argument('--input', help='JSON file with the rows of one build (no database)')
    parser.add_argument('--build-id', help='one build to read (needs --owner-approved and OMNI_DATABASE_URL)')
    parser.add_argument('--owner-approved', default='', help="the owner's words approving this read, and the date")
    parser.add_argument('--json', action='store_true', help='print the profile as JSON instead of text')
    args = parser.parse_args(argv)
    if not args.print_sql and bool(args.input) == bool(args.build_id):
        parser.error('give exactly one of --input or --build-id')
    return args


def _json_default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(f'not serializable: {type(o).__name__}')


def _rows(cur, cols) -> list[dict]:
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def read_build(url: str, build_id: str, connect=None) -> tuple[dict | None, list[dict], list[dict]]:
    if connect is None:                # the tests hand in a fake connection; production imports the driver here
        import psycopg
        connect = psycopg.connect
    with connect(url, connect_timeout=15) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute('SET LOCAL statement_timeout = 30000')
            cur.execute(BUILD_SQL, (build_id,))
            builds = _rows(cur, BUILD_COLS)
            cur.execute(ATTEMPTS_SQL, (build_id,))
            attempts = _rows(cur, ATTEMPT_COLS)
            cur.execute(USAGE_SQL, (build_id,))
            usage = _rows(cur, USAGE_COLS)
    return (builds[0] if builds else None), attempts, usage


def run(argv: list[str], out=None, environ=None, connect=None) -> int:
    out = out or sys.stdout
    environ = os.environ if environ is None else environ
    args = parse(argv)
    if args.print_sql:
        for sql in (BUILD_SQL, ATTEMPTS_SQL, USAGE_SQL):
            print(sql + ';', file=out)
        return 0
    approval = ''
    if args.input:
        try:
            data = json.loads(pathlib.Path(args.input).read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            print(f'refused: cannot read {args.input}: {exc}', file=sys.stderr)
            return 2
        if not isinstance(data, dict) or not isinstance(data.get('attempts'), list):
            print('refused: the file must be an object with an "attempts" list (and optionally "build" and "usage").', file=sys.stderr)
            return 2
        build, attempts, usage = data.get('build'), data['attempts'], data.get('usage') or []
    else:
        if not args.owner_approved.strip():
            print("refused: no --owner-approved. A read in production needs the owner's explicit approval for each read.", file=sys.stderr)
            return 2
        url = (environ.get('OMNI_DATABASE_URL') or '').strip()
        if not url:
            print('refused: OMNI_DATABASE_URL is not set; nothing was read.', file=sys.stderr)
            return 2
        build, attempts, usage = read_build(url, args.build_id, connect)
        if build is None:
            print(f'no build_jobs row with id {args.build_id!r}; nothing to profile.', file=sys.stderr)
            return 1
        approval = args.owner_approved.strip()
    profile = build_profile(build, attempts, usage)
    if args.json:
        print(json.dumps(dict(profile, owner_approval=approval or None), indent=2, default=_json_default, ensure_ascii=False), file=out)
    else:
        print((f'# owner approval: {approval}\n' if approval else '') + render_text(profile), file=out)
    return 0


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
