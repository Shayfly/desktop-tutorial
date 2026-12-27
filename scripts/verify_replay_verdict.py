"""The verdict of the post-deploy verify-replay stage (postdeploy-checks.yml, "Confirm replay completed ...").

    python3 scripts/verify_replay_verdict.py <file holding the one VERIFY_REPLAY line>

What the stage proves (decision of the coordinator, 2026-12-20, replacing "any one PASS of the newest stored versions"):
only versions that a build finished READY are replayed (omni_prod.gate_replay._READY_VERSIONS_SQL), so a PASS means a
version that was good at build time still passes today's gates. The stage is RED when
  (a) no READY version exists, or the newest READY version is older than 7 days ("no READY build in 7 days");
  (b) the newest READY version does not PASS (a FAIL, an ERROR, a row that did not finish);
  (c) more than half of the replayed READY versions FAIL;
  and when the report is not exactly one VERIFY_REPLAY line, has no `no_ready_versions` field (an old image), or a row did
  not finish (a status other than PASS or FAIL).
Every FAIL is listed as a ::warning with the version and its gate, whether the stage is red or green.
Known and not replayed: a version made by a promoted modification has no build_jobs row of its own.
"""
from __future__ import annotations

import datetime as dt
import json
import sys

PREFIX = 'VERIFY_REPLAY '
MAX_AGE = dt.timedelta(days=7)


def _gate(row: dict) -> str:
    failing = [str(x) for x in (row.get('failing') or [])][:1]
    blocking = [str(x) for x in (row.get('policy_blocking') or [])][:2]
    return ('; '.join(failing + blocking) or str(row.get('why') or 'no gate named'))[:300]


def evaluate(text: str, now: dt.datetime | None = None) -> tuple[str | None, str, list[str]]:
    """(error or None, the notice on success, the ::warning lines): one per FAIL, also when the stage is red."""
    now = now or dt.datetime.now(dt.timezone.utc)
    lines = text.splitlines()
    if len(lines) != 1 or not lines[0].startswith(PREFIX):
        return 'Expected one verification replay report', '', []
    report = json.loads(lines[0][len(PREFIX):])
    if 'no_ready_versions' not in report:
        return 'report has no no_ready_versions field, old image?', '', []
    results = report.get('results')
    if not isinstance(results, list):
        return 'report has no results list', '', []
    warnings = [f"::warning title=verify replay FAIL {row.get('version')}::{_gate(row)}"
                for row in results if row.get('status') == 'FAIL']
    if report['no_ready_versions'] is not False or not results:
        return ('Replay has no READY version to replay: no READY build in 7 days (no stored version with a spec was finished '
                'READY by a build, build_jobs.status = ready), so there is nothing a PASS could mean'), '', warnings
    if any(row.get('status') not in ('PASS', 'FAIL') for row in results):
        return 'Replay did not finish: a row is neither PASS nor FAIL', '', warnings
    try:
        newest = dt.datetime.fromisoformat(str(report.get('newest_ready_at')))
        if newest.tzinfo is None:
            newest = newest.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return 'report has no readable newest_ready_at: the age of the newest READY version is unknown', '', warnings
    if now - newest > MAX_AGE:
        return f'no READY build in 7 days: the newest READY version was made {newest.isoformat()}', '', warnings
    first = results[0]
    if first.get('status') != 'PASS':
        return f"the newest READY version {first.get('version')} does not pass today's gates: {_gate(first)}", '', warnings
    failed = sum(1 for row in results if row['status'] == 'FAIL')
    if failed * 2 > len(results):
        return f'more than half of the READY versions fail today\'s gates: {failed} of {len(results)}', '', warnings
    return None, (f"{len(results)} READY versions replayed, {failed} fail; the newest ({first.get('version')}) passes "
                  f"today's gates"), warnings


def verdict(text: str, now: dt.datetime | None = None) -> str:
    """The notice text on success; raises SystemExit(message) on every other outcome."""
    error, notice, _warnings = evaluate(text, now)
    if error:
        raise SystemExit(error)
    return notice


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print('usage: verify_replay_verdict.py <report file>', file=sys.stderr)
        return 2
    with open(argv[1], encoding='utf-8') as f:
        text = f.read()
    error, notice, warnings = evaluate(text)
    for line in warnings:
        print(line)
    if error:
        print('::error title=verify replay::' + error)
        return 1
    print('::notice title=verify replay evidence::' + notice)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
