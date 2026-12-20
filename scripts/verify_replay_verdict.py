"""The verdict of the post-deploy verify-replay stage (postdeploy-checks.yml, "Confirm replay completed ...").

    python3 scripts/verify_replay_verdict.py <file holding the one VERIFY_REPLAY line>

Exit 0 only when the replay re-verified at least one version that a build finished READY and one of them passed
today's gates. A PASS therefore means: a version that was good at build time still passes today's gates.
Exit 1, naming the cause, when
  * the report is not exactly one VERIFY_REPLAY line;
  * no READY version exists (omni_prod.gate_replay.verify_versions: no_ready_versions), which is a red stage and never a pass;
  * a row did not finish (a status other than PASS or FAIL);
  * no row passed.
"""
from __future__ import annotations

import json
import sys

PREFIX = 'VERIFY_REPLAY '


def verdict(text: str) -> str:
    """The notice text on success; raises SystemExit(message) on every other outcome."""
    lines = text.splitlines()
    if len(lines) != 1 or not lines[0].startswith(PREFIX):
        raise SystemExit('Expected one verification replay report')
    report = json.loads(lines[0][len(PREFIX):])
    results = report.get('results')
    if report.get('no_ready_versions') is not False or not isinstance(results, list):
        raise SystemExit('Replay has no READY version to replay: no stored version with a spec was finished READY by a build '
                         '(build_jobs.status = ready), so there is nothing a PASS could mean. The stage is red until a build is READY.')
    if not results:
        raise SystemExit('Replay lacks positive version evidence or did not finish: READY versions exist but none was replayed')
    if any(row.get('status') not in ('PASS', 'FAIL') for row in results):
        raise SystemExit('Replay lacks positive version evidence or did not finish: a row is neither PASS nor FAIL')
    if not any(row['status'] == 'PASS' for row in results):
        raise SystemExit(f'Replay lacks positive version evidence: none of {len(results)} READY versions passes today\'s gates')
    return f'{len(results)} READY versions completed; at least one still passes today\'s gates'


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print('usage: verify_replay_verdict.py <report file>', file=sys.stderr)
        return 2
    with open(argv[1], encoding='utf-8') as f:
        text = f.read()
    print('::notice title=verify replay evidence::' + verdict(text))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print('::error title=verify replay::' + exc.code)
            sys.exit(1)
        raise
