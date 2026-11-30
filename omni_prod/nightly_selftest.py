"""Nightly self-test: Claude's own real builds of everything 148AI builds today (the owner, 2026-11-29).

"no Sentry. Instead, an automatic self-test: Claude itself runs real builds of everything 148AI can build today ... to
see the errors that arise, and from those errors we know what to fix." Once a day, one per output
type; on 2026-11-30 the owner cut the hard daily cap to $3 ("yes at 3 dollars, and I want to SEE results"), the per-build
cap of $2 unchanged (DECISIONS.md). $3 funds ONE build a night (3 // 2): the kind rotates each day, so every kind is built
once every len(kinds) days.

This module is the thin layer around the EXISTING rehearsal (omni_prod.rehearsal, run by golden-rehearsal.yml): the
build itself is `rehearsal.main`, unchanged. This adds only what a daily run needs:
  * WHICH builds: derived from the output_profile registry (a profile per executable family, and for a page family one
    kind per page type), never a hand list. A kind with no brief, or a brief for no kind, stops the run. A family the
    registry declares unsupported is named, loudly, in every run.
  * HOW MUCH: a hard daily cap, checked before every build against the cost of every selftest build recorded earlier
    today (the `nightly-selftest-result` artifacts of this workflow: the rehearsal writes no database row, by design)
    plus this run's own. A build whose cost was not captured counts as the whole per-build cap, never as zero.
  * WHAT HAPPENED: one result per build (status, stage of failure, error code, provider cost, build id), a notice per
    result, a JSON artifact, and the failure as a build incident record (omni_prod.build_incidents, record mode only,
    no GitHub issue is opened here; PR #585).

Every value that is not known raises (CLAUDE.md section 3). Nothing here spends money: the build runs in the workflow.
"""
from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BRIEFS = Path(__file__).with_name('selftest_briefs.json')
SCHEMA = 'omni_prod.selftest_briefs/1'
ARTIFACT = 'nightly-selftest-result'          # the workflow uploads `<ARTIFACT>-<run_id>-<run_attempt>`
MAX_ARTIFACT_PAGES = 30

# The owner's decisions: 2026-11-29 ("once a day, ~6 builds, one per output type, estimated up to ~$12/day; the
# existing $2-per-build cap stays"), then 2026-11-30 ("כן ב3 דולר ואני רוצה לראות תוצאה"): $3 a day. Code, not
# configuration: changing a cap is a reviewed change. MAX_BUILDS_PER_RUN is derived: 3 // 2 = 1 build a night.
DAILY_CAP_USD = Decimal('3')
PER_BUILD_CAP_USD = Decimal('2')
CALLS_PER_BUILD = 100          # model calls of one build; the most so far is 57 (production task_attempts, 2026-11-26)
BUILD_TIMEOUT_SECONDS = 22 * 60  # the build stops itself at 1020 s (queueing.BUILD_*); this only bounds a hung container
MAX_BUILDS_PER_RUN = int(DAILY_CAP_USD // PER_BUILD_CAP_USD)

READY, FAILED = 'ready', 'failed'
NO_PREVIEW = 'none (the rehearsal reports no preview URL)'


class SelftestError(RuntimeError):
    """The self-test cannot run honestly (a missing brief, a cap that cannot be checked): it stops, it never defaults."""


class DailyCapReached(SelftestError):
    pass


# ---- which builds ---------------------------------------------------------------------------------------------

def kinds() -> list[str]:
    """Every kind of build the output_profile registry says the pipeline builds today, in a fixed order: a profile
    with page types (a website) yields `family:page_type`, any other profile yields its family."""
    from .output_profile import PROFILES
    out: list[str] = []
    for family in sorted(PROFILES):
        types = PROFILES[family].page_types
        out.extend(f'{family}:{t}' for t in types) if types else out.append(family)
    return out


def unsupported() -> dict[str, str]:
    """Families the registry declares unsupported, with the registry's own reason: named in every run, never built."""
    from .output_profile import UNSUPPORTED
    return {family: u.reason for family, u in sorted(UNSUPPORTED.items())}


def load_briefs(path: Path = BRIEFS, expected: list[str] | None = None) -> dict[str, dict]:
    """The fixed briefs, checked against the registry both ways: a kind without a brief, or a brief for a kind the
    registry does not have, raises. Each brief is a realistic Hebrew request and the customer's answers."""
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema') != SCHEMA:
        raise SelftestError(f'{path.name}: unknown schema {data.get("schema")!r}')
    briefs = data.get('briefs')
    if not isinstance(briefs, dict) or not briefs:
        raise SelftestError(f'{path.name}: no briefs')
    want = kinds() if expected is None else list(expected)
    missing, extra = sorted(set(want) - set(briefs)), sorted(set(briefs) - set(want))
    if missing or extra:
        raise SelftestError(f'the briefs do not match the output_profile registry: no brief for {missing}, '
                            f'a brief for no kind {extra}')
    for kind, b in briefs.items():
        request = b.get('request')
        if not isinstance(request, str) or len(request.strip()) < 40 or not re.search('[א-ת]', request):
            raise SelftestError(f'brief {kind!r}: the request must be a Hebrew customer request, not {request!r}')
        if not isinstance(b.get('answers'), dict):
            raise SelftestError(f'brief {kind!r}: answers must be an object')
    return briefs


def select(day: date, all_kinds: list[str], cap: Decimal = DAILY_CAP_USD, per_build: Decimal = PER_BUILD_CAP_USD):
    """Today's kinds: at most cap // per_build, a window that moves each day so every kind runs within
    ceil(len / window) days. Returns (kinds today, kinds not today). Deterministic in the date."""
    if per_build <= 0 or cap < per_build:
        raise SelftestError(f'the daily cap {cap} cannot fund one build of {per_build}')
    n = int(cap // per_build)
    if len(all_kinds) <= n:
        return list(all_kinds), []
    start = (day.toordinal() * n) % len(all_kinds)
    rotated = all_kinds[start:] + all_kinds[:start]
    return rotated[:n], rotated[n:]


# ---- how much -------------------------------------------------------------------------------------------------

def _money(value) -> Decimal | None:
    if value is None:
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise SelftestError(f'a cost that is not a number: {value!r}')
    if not d.is_finite() or d < 0:
        raise SelftestError(f'a cost that is not a non-negative number: {value!r}')
    return d


def charged(build: dict, per_build: Decimal = PER_BUILD_CAP_USD) -> Decimal:
    """What a result counts against the cap: its recorded cost, or the whole per-build cap when the cost is unknown."""
    cost = _money(build.get('cost_usd'))
    return per_build if cost is None else cost


def spent_on(day: date, records: list[dict], per_build: Decimal = PER_BUILD_CAP_USD) -> Decimal:
    """Total charged by the result records of one UTC day. A record of another day is not counted; a record with no
    date raises, because a number that cannot be placed in a day cannot be checked against a daily cap."""
    total = Decimal('0')
    for rec in records:
        if not isinstance(rec.get('date'), str):
            raise SelftestError('a result record has no date')
        if rec['date'] == day.isoformat():
            total += sum((charged(b, per_build) for b in rec.get('builds') or []), Decimal('0'))
    return total


def check_cap(spent: Decimal, cap: Decimal = DAILY_CAP_USD, per_build: Decimal = PER_BUILD_CAP_USD) -> None:
    """Called before every build: the worst case of the next build (its whole per-build cap) must fit under the cap."""
    if spent + per_build > cap:
        raise DailyCapReached(f'daily cap reached: ${spent} charged today, the next build may cost up to ${per_build}, '
                              f'the cap is ${cap}')


class _KeepNoAuth(HTTPRedirectHandler):
    """The artifact download redirects to blob storage, which must not receive the GitHub token."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.headers.pop('Authorization', None)
            new.unredirected_hdrs.pop('Authorization', None)
        return new


def _get(url: str, token: str) -> bytes:
    req = Request(url, headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                                'X-GitHub-Api-Version': '2022-11-28'})
    with build_opener(_KeepNoAuth).open(req, timeout=30) as response:
        return response.read()


def fetch_records(repo: str, token: str, day: date, get=_get) -> list[dict]:
    """Every selftest result recorded on `day` (UTC): the artifacts of earlier runs of this workflow. Any failure to
    read them raises: a run that cannot see what was spent today does not spend."""
    if not token or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo or ''):
        raise SelftestError('the daily cap cannot be checked: GITHUB_TOKEN and GITHUB_REPOSITORY are required')
    records: list[dict] = []
    for page in range(1, MAX_ARTIFACT_PAGES + 1):
        query = urlencode({'per_page': 100, 'page': page})
        rows = json.loads(get(f'https://api.github.com/repos/{repo}/actions/artifacts?{query}', token))['artifacts']
        for art in rows:
            name = str(art.get('name', ''))
            if art.get('expired') or str(art.get('created_at', ''))[:10] != day.isoformat():
                continue
            if name != ARTIFACT and not name.startswith(ARTIFACT + '-'):   # one artifact per run attempt: ALL attempts count
                continue
            blob = zipfile.ZipFile(io.BytesIO(get(art['archive_download_url'], token)))
            names = [n for n in blob.namelist() if n.endswith('result.json')]
            if len(names) != 1:
                raise SelftestError(f'artifact {art.get("id")} holds {len(names)} result.json files, not one')
            records.append(json.loads(blob.read(names[0])))
        # newest first: once a row is older than `day`, every later row is too
        if len(rows) < 100 or any(str(a.get('created_at', ''))[:10] < day.isoformat() for a in rows):
            return records
    raise SelftestError(f'the selftest artifacts of today were not reached within {MAX_ARTIFACT_PAGES} pages: refusing to guess what was spent')


# ---- what happened --------------------------------------------------------------------------------------------

def parse_report(text: str) -> dict | None:
    """The rehearsal's own report: the LAST `REHEARSAL {json}` line of its output, or None when there is none."""
    report = None
    for line in text.splitlines():
        if line.startswith('REHEARSAL '):
            try:
                report = json.loads(line[len('REHEARSAL '):])
            except json.JSONDecodeError:
                report = None
    return report if isinstance(report, dict) else None


def failure_stage(report: dict | None) -> str:
    """Where a build failed, from the report alone: the deepest verification layer of the failure taxonomy, else the
    first gate that said no. '-' for a build that is ready."""
    if report is None:
        return 'no_report'
    if report.get('outcome') == 'exception':
        return 'build_exception'
    best, best_round = '', -1
    for item in report.get('failure_taxonomy') or []:
        if isinstance(item, dict) and isinstance(item.get('round_index'), int) and item.get('layer') \
                and item['round_index'] >= best_round:
            best, best_round = str(item['layer']), item['round_index']
    if best:
        return best
    if report.get('outcome') != 'ready':
        return f"engine_{report.get('outcome') or 'unknown'}"
    if not (report.get('quality') or {}).get('passed'):
        return 'quality_gate'
    if (report.get('release_policy') or {}).get('decision') != 'READY':
        return 'release_policy'
    return 'extras'


def preview_url(report: dict | None) -> str | None:
    """The https URL of the built product's preview, when the report carries one (`preview_url`, or `preview.url`);
    None when it does not. The rehearsal builds in a remote sandbox and today reports none, so None is the usual answer:
    the notice says so instead of inventing a link. A value that is not an https URL raises (no silent default)."""
    if not report:
        return None
    nested = report.get('preview')
    raw = report.get('preview_url') or (nested.get('url') if isinstance(nested, dict) else None)
    if not raw:
        return None
    if not isinstance(raw, str) or not re.fullmatch(r'https://[^\s<>"\']+', raw):
        raise SelftestError(f'the report carries a preview URL that is not an https URL: {str(raw)[:80]!r}')
    return raw


def result_from_output(kind: str, index: int, text: str, rc: int, run_id: str) -> dict:
    """One build's result from what its container printed and its exit code. A report with a nonzero exit, or a
    zero exit with no report, is a failure: status comes from `rehearsal.ready` plus the exit code, never one alone."""
    from .rehearsal import ready
    report = parse_report(text)
    ok = report is not None and rc == 0 and ready(report)
    spend = _money(report.get('authorized_spend_usd')) if report else None
    calls = report.get('model_calls') if report else None
    # A build that called a model but reports no spend has an unknown cost, not a free one.
    known = spend is not None and not (calls and spend == 0)
    over = known and spend > PER_BUILD_CAP_USD            # the $2 cap is the gateway's job; a build past it is a defect
    ok = ok and not over
    code = 'per_build_cap_exceeded' if over else (report or {}).get('error_code')
    message = (report or {}).get('error') or (report or {}).get('release_gate_message') or ''
    if over:
        message = f'the build cost ${spend}, over the per-build cap of ${PER_BUILD_CAP_USD}'
    if not ok and not message:
        message = f'rehearsal exit code {rc}' + ('' if report else ' and no REHEARSAL report in its output')
    return {
        'kind': kind, 'index': index, 'build_id': (report or {}).get('build_id') or f'rehearsal-{run_id}-{index}',
        'status': READY if ok else FAILED,
        'stage': '-' if ok else ('per_build_cap' if over else failure_stage(report)),
        'error_code': None if ok else (code or ('no_report' if report is None else 'unknown')),
        'cost_usd': str(spend) if known else None, 'cost_known': known,
        'cost_basis': 'gateway authorized spend of the rehearsal' if known else 'not captured: counted as the per-build cap',
        'preview_url': preview_url(report) if ok else None,
        'model_calls': calls, 'seconds': (report or {}).get('seconds'), 'exit_code': rc,
        'message': message if not ok else '', 'failure_taxonomy': ((report or {}).get('failure_taxonomy') or [])[:20],
    }


def record_incident(result: dict, build_incidents=None) -> dict:
    """A failed build as a build incident RECORD (omni_prod.build_incidents, PR #585, mode `record`): scrubbed, signed,
    with no account and no GitHub issue. Where that module is not on this commit the result says so; the failure is
    still in the result and the workflow still fails."""
    if build_incidents is None:
        try:
            from . import build_incidents
        except ImportError:
            return {'state': 'not_recorded', 'reason': 'omni_prod.build_incidents is not on this commit (PR #585)'}
    build_incidents.config_from_env({'OMNI_BUILD_INCIDENTS': 'record'})    # the mode this uses, validated by its own parser
    return {'state': 'recorded', 'record': build_incidents.build_record(
        build_id=result['build_id'], user_id='nightly-selftest', error_code=result['error_code'] or 'unknown',
        error_message=result['message'] or result['error_code'] or 'unknown',
        evidence={'failure_taxonomy': result.get('failure_taxonomy') or []}, env={'OMNI_BUILD_INCIDENTS': 'record'})}


def notice_line(result: dict) -> str:
    """One workflow line per result (CLAUDE.md section 9)."""
    ok = result['status'] == READY
    body = (f"kind={result['kind']} status={result['status']} stage={result['stage']} error_code={result['error_code'] or '-'} "
            f"cost_usd={result['cost_usd'] if result['cost_known'] else 'unknown'} build_id={result['build_id']} "
            f"preview_url={result.get('preview_url') or NO_PREVIEW}")
    if not ok:
        body += ' message=' + _escape((result['message'] or '')[:600])
    return f"::{'notice' if ok else 'error'} title=selftest build::{body}"


def _escape(text: str) -> str:
    from .secret_redaction import redact
    return redact(text).replace('%', '%25').replace('\r', '').replace('\n', '%0A')


# ---- the run ---------------------------------------------------------------------------------------------------

@dataclass
class Summary:
    day: str
    builds: list
    skipped_today: list
    unsupported: dict
    cap_reached: str | None = None

    @property
    def failed(self) -> bool:
        return self.cap_reached is not None or any(b['status'] != READY for b in self.builds)

    def to_dict(self) -> dict:
        return {'schema': 'omni_prod.nightly_selftest_result/1', 'date': self.day, 'builds': self.builds,
                'not_run_today': self.skipped_today, 'unsupported': self.unsupported, 'cap_reached': self.cap_reached,
                'charged_usd': str(sum((charged(b) for b in self.builds), Decimal('0')))}


def finish_lines(summary: Summary) -> list[str]:
    lines = [f'::warning title=selftest unsupported::{fam}: not built, the registry says: {why}'
             for fam, why in summary.unsupported.items()]
    if summary.skipped_today:
        lines.append(f"::notice title=selftest rotation::not run today (cap funds {MAX_BUILDS_PER_RUN}): "
                     + ', '.join(summary.skipped_today))
    if summary.cap_reached:
        lines.append(f'::error title=selftest daily cap::{_escape(summary.cap_reached)}')
    bad = [b for b in summary.builds if b['status'] != READY]
    total = sum((charged(b) for b in summary.builds), Decimal('0'))
    lines.append(f"::{'error' if summary.failed else 'notice'} title=selftest result::{len(summary.builds)} builds, "
                 f"{len(summary.builds) - len(bad)} ready, {len(bad)} failed, charged ${total} of the ${DAILY_CAP_USD} daily cap")
    return lines


# ---- command line, called by the workflow ---------------------------------------------------------------------

def _state(argv: list[str]) -> Path:
    if '--state' not in argv:
        raise SelftestError('--state <dir> is required')
    return Path(argv[argv.index('--state') + 1])


def _arg(argv: list[str], name: str) -> str:
    if name not in argv:
        raise SelftestError(f'{name} is required')
    return argv[argv.index(name) + 1]


def _today() -> date:
    return datetime.now(timezone.utc).date()


def main(argv: list[str] | None = None, env=None) -> int:
    """plan --state D: print how many builds run today (N); write N.kind, N.request, N.answers and the ledger of today
    (the GITHUB_REPOSITORY and GITHUB_TOKEN of the environment read the artifacts).
    gate --state D: exit 3, loudly, when the next build may not fit under the daily cap.
    record --state D --kind K --index N --output F --rc C --run-id I: append one result, print its notice.
    finish --state D: print the summary, write result.json, exit 1 when anything failed."""
    import os
    argv = list(sys.argv[1:] if argv is None else argv)
    env = os.environ if env is None else env
    if not argv or argv[0] not in ('plan', 'gate', 'record', 'finish'):
        print('usage: python -m omni_prod.nightly_selftest plan|gate|record|finish --state DIR ...', file=sys.stderr)
        return 2
    cmd, state = argv[0], _state(argv)
    state.mkdir(parents=True, exist_ok=True)
    ledger, today_file, results = state / 'ledger.json', state / 'today.json', state / 'builds.json'
    try:
        if cmd == 'plan':
            day = _today()
            briefs = load_briefs()
            todays, later = select(day, list(briefs))        # load_briefs proved the briefs ARE kinds()
            ledger.write_text(json.dumps(fetch_records(env.get('GITHUB_REPOSITORY', ''), env.get('GITHUB_TOKEN', ''), day)))
            today_file.write_text(json.dumps({'date': day.isoformat(), 'kinds': todays, 'not_today': later,
                                              'unsupported': unsupported()}))
            results.write_text('[]')
            (state / 'limits.env').write_text(f'PER_BUILD_USD={PER_BUILD_CAP_USD}\nCALLS_PER_BUILD={CALLS_PER_BUILD}\n'
                                              f'BUILD_TIMEOUT_SECONDS={BUILD_TIMEOUT_SECONDS}\n')
            for i, kind in enumerate(todays, 1):                 # the files the workflow's loop reads: no JSON in shell
                (state / f'{i}.kind').write_text(kind)
                (state / f'{i}.request').write_text(briefs[kind]['request'], encoding='utf-8')
                (state / f'{i}.answers').write_text(json.dumps(briefs[kind]['answers']))
            print(len(todays))
            return 0
        builds = json.loads(results.read_text())
        if cmd == 'gate':
            day = date.fromisoformat(json.loads(today_file.read_text())['date'])
            records = json.loads(ledger.read_text()) + [{'date': day.isoformat(), 'builds': builds}]
            try:
                check_cap(spent_on(day, records))
            except DailyCapReached as exc:
                (state / 'cap_reached.txt').write_text(str(exc))
                print(f'::error title=selftest daily cap::{_escape(str(exc))}')
                return 3
            return 0
        if cmd == 'record':
            kind, index = _arg(argv, '--kind'), int(_arg(argv, '--index'))
            text = Path(_arg(argv, '--output')).read_text(encoding='utf-8', errors='replace')
            result = result_from_output(kind, index, text, int(_arg(argv, '--rc')), _arg(argv, '--run-id'))
            if result['status'] != READY:
                result['incident'] = record_incident(result)
                if result['incident']['state'] != 'recorded':
                    print(f"::warning title=selftest incident::{result['incident']['reason']}")
            builds.append(result)
            results.write_text(json.dumps(builds, ensure_ascii=False))
            info = json.loads(today_file.read_text())      # result.json after EVERY build: a run that dies keeps its spend
            (state / 'result.json').write_text(json.dumps(
                Summary(info['date'], builds, info['not_today'], info['unsupported']).to_dict(), ensure_ascii=False, indent=1))
            print(notice_line(result))
            return 0
        info = json.loads(today_file.read_text())
        cap_file = state / 'cap_reached.txt'
        summary = Summary(info['date'], builds, info['not_today'], info['unsupported'],
                          cap_file.read_text() if cap_file.exists() else None)
        planned = len(info['kinds'])
        if len(builds) != planned and summary.cap_reached is None:
            raise SelftestError(f'{len(builds)} results for {planned} planned builds: a build left no result')
        (state / 'result.json').write_text(json.dumps(summary.to_dict(), ensure_ascii=False, indent=1))
        print('\n'.join(finish_lines(summary)))
        return 1 if summary.failed else 0
    except SelftestError as exc:
        print(f'::error title=selftest::{_escape(str(exc))}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
