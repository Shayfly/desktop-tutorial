"""Golden E2E evidence producer (the owner's plan v3, S1.2).

ONE live build through the customer path on the worker host, written as the evidence bundle that
tools/verify_golden_evidence.py checks (docs/GOLDEN_EVIDENCE_GATE.md, bundle contract v1). Run only by
.github/workflows/golden-e2e.yml, by hand, with the owner's caps. IT SPENDS REAL MONEY: the model calls of one build.

  python -m omni_prod.golden_e2e caps   MAX_COST_USD and MAX_ELAPSED_MS of the dispatch: both required, refused unless
                                        valid; the accepted values go to $GITHUB_OUTPUT. No build, no network.
  python -m omni_prod.golden_e2e run    inside the deployed worker image (`docker compose run worker`, the golden
                                        rehearsal's mechanism), with the build worker drained by the workflow. The
                                        steps of the paid post-deploy check (omni_prod/postdeploy_checks.py, run
                                        37961193099): a synthetic QA account registers, creates a project, discovery,
                                        plan and quote, approval, build; the build runs in THIS process
                                        (execute_live_build_job, as the paid check's one-off worker) under the model
                                        ceiling OMNI_EXTERNAL_BUDGET_USD = the owner's cap; then R2 readback, preview,
                                        and the attempt ledger. Writes the bundle to GOLDEN_OUT.

One process from submission to verification, so every duration comes from one monotonic clock (Clock).

Written as observed, never filled in. Three parts of the contract have no source on the platform today; the bundle
says so and the gate fails naming them (docs/GOLDEN_EVIDENCE_GATE.md, "Producer"):
  1. channel: the producer drives the customer API (the endpoints the UI calls, served by this image on the worker
     host), not the UI in a browser -> CHANNEL = 'customer_api'. The gate requires 'customer_ui'.
  2. browser: the per-requirement checks are the preview's stored behavioural acceptance report, made by the HTTP
     acceptance runner -> BROWSER_RUNNER = 'web_saas_acceptance_http', and no screenshot. The gate requires a
     Playwright run with a screenshot.
  3. cost: model calls come from the attempt ledger (metered = measured usage x versioned price) and the capability
     usage events (the provider's actual). Compute, storage and egress have no measured or reconciled source, so the
     ledger is incomplete and the cost is UNKNOWN -- never zero (COST_MODEL.md).
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
import uuid

SCHEMA_VERSION = 1
CHANNEL = 'customer_api'
BROWSER_RUNNER = 'web_saas_acceptance_http'
R2_HOST_SUFFIX = '.r2.cloudflarestorage.com'
INFRA_KINDS = ('compute', 'storage', 'egress')
NO_INFRA_SOURCE = {
    'compute': 'compute: no measured or reconciled charge exists for the worker host time of this build',
    'storage': 'storage: no measured or reconciled charge exists for storing this artifact in R2',
    'egress': 'egress: no measured or reconciled charge exists for the R2 readback and the preview traffic',
}
KNOWN_GAPS = (
    f"channel: the customer API drove this build, not the customer UI in a browser (channel={CHANNEL})",
    f"browser: the per-requirement checks are the HTTP acceptance runner's (browser={BROWSER_RUNNER}); no screenshot",
    'cost: ' + '; '.join(NO_INFRA_SOURCE[k] for k in INFRA_KINDS),
)
PER_BUILD_CAP_USD = Decimal('2.00')     # CLAUDE.md section 6: the $2 per-build cost control stays
STEP_MINUTES = 40                       # the producer step's timeout-minutes in golden-e2e.yml (a test pins both)
MAX_ELAPSED_MS_LIMIT = STEP_MINUTES * 60_000
MONEY = re.compile(r'[0-9]{1,12}(?:\.[0-9]{1,18})?')   # a subset of tools/verify_golden_evidence.py money()
WHOLE_MS = re.compile(r'[1-9][0-9]{0,9}')
COMMIT = re.compile(r'[0-9a-f]{40}')
HEBREW = re.compile('[א-ת]')


class Refused(ValueError):
    """A cap, the identity or the request is missing or not acceptable: nothing is built and nothing is spent."""


def parse_caps(max_cost_usd, max_elapsed_ms) -> tuple[Decimal, int]:
    """The two caps exactly as dispatched. Empty, malformed or out of range raises; nothing is trimmed or defaulted."""
    if not isinstance(max_cost_usd, str) or not max_cost_usd:
        raise Refused('max_cost_usd is empty: the owner sets the spend cap of this build in USD, e.g. 0.50')
    if not isinstance(max_elapsed_ms, str) or not max_elapsed_ms:
        raise Refused('max_elapsed_ms is empty: the owner sets the time cap in milliseconds, e.g. 1200000')
    if not MONEY.fullmatch(max_cost_usd):
        raise Refused(f'max_cost_usd must be a plain decimal such as 0.50, not {max_cost_usd!r}')
    cost = Decimal(max_cost_usd)
    if not Decimal('0') < cost <= PER_BUILD_CAP_USD:
        raise Refused(f'max_cost_usd must be above 0 and at most {PER_BUILD_CAP_USD} (the per-build cap), '
                          f'not {max_cost_usd}')
    if not WHOLE_MS.fullmatch(max_elapsed_ms):
        raise Refused(f'max_elapsed_ms must be a positive whole number of milliseconds, not {max_elapsed_ms!r}')
    elapsed = int(max_elapsed_ms)
    if elapsed > MAX_ELAPSED_MS_LIMIT:
        raise Refused(f'max_elapsed_ms must be at most {MAX_ELAPSED_MS_LIMIT} (the producer step stops after '
                          f'{STEP_MINUTES} minutes), not {max_elapsed_ms}')
    return cost, elapsed


def caps_main(env=None) -> int:
    env = os.environ if env is None else env
    try:
        cost, elapsed = parse_caps(env.get('MAX_COST_USD'), env.get('MAX_ELAPSED_MS'))
    except Refused as exc:
        print(f'::error title=golden-e2e refused::{exc}. Nothing was built and nothing was spent.', flush=True)
        return 1
    output = env.get('GITHUB_OUTPUT')
    if not output:
        print('::error title=golden-e2e refused::GITHUB_OUTPUT is not set: the accepted caps cannot reach the '
              'producer and the gate. Nothing was built.', flush=True)
        return 1
    with open(output, 'a', encoding='utf-8') as fh:
        fh.write(f"max_cost_usd={env['MAX_COST_USD']}\nmax_elapsed_ms={env['MAX_ELAPSED_MS']}\n")
    print(f'::notice title=golden-e2e caps::spend cap {cost} USD (the model ceiling of the build and the gate limit), '
          f'time cap {elapsed} ms', flush=True)
    return 0


class Clock:
    """One monotonic clock. start() reads the wall clock once, at submission; every later UTC time is that millisecond
    plus the monotonic milliseconds since. So a duration between two times in the bundle equals its monotonic reading
    exactly (the gate requires it), and events are ordered as the monotonic clock saw them."""

    def __init__(self, *, wall_ns=time.time_ns, mono_ns=time.monotonic_ns):
        self._wall_ns, self._mono_ns = wall_ns, mono_ns
        self.start_mono = None
        self._start_ms = None

    def start(self) -> int:
        mono = self._mono_ns()
        self.start_mono, self._start_ms = mono, self._wall_ns() // 1_000_000
        return mono

    def mono(self) -> int:
        return self._mono_ns()

    def ms_since_start(self, mono: int) -> int:
        if self.start_mono is None or mono < self.start_mono:
            raise ValueError('a time before the submission has no place in the bundle')
        return (mono - self.start_mono) // 1_000_000

    def utc(self, mono: int) -> str:
        ms = self._start_ms + self.ms_since_start(mono)
        return datetime.fromtimestamp(ms // 1000, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%S') + f'.{ms % 1000:03d}Z'


def usd(value) -> str:
    """A cost as the gate reads it: a plain decimal string. Decimal('0E-8') would print in exponent form."""
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError(f'not a cost: {value!r}')
    return format(amount, 'f')


def cost_ledger(attempts, usage_events, infra_entries=(), *, reported_external_calls=None, capability_attempts=None):
    """(ledger, provider_request_ids, total or None).

    attempts: (attempt_id, provider_request_id, metered_cost_usd, reconciled_cost_usd) per model call of the build
    (task_attempts, kind provider_call, retries and repairs included); usage_events: (event_key, actual_cost_usd) per
    capability call (provider_usage_events); infra_entries: measured or reconciled compute/storage/egress entries --
    the platform has none today. reported_external_calls (the build's own count) and capability_attempts
    (provider_execution_attempts rows) catch calls that never reached the ledger. A cost that is not known is never
    zero: it is named in `missing`, the ledger is incomplete and the total is None (cost UNKNOWN)."""
    entries, missing, request_ids = [], [], []
    for attempt_id, request_id, metered, reconciled in attempts:
        # A refused call (HTTP error) has no provider request id; the attempt's own id names the request then.
        source = str(request_id) if request_id else f'attempt:{attempt_id}'
        request_ids.append(source)
        value, basis = (reconciled, 'reconciled') if reconciled is not None else (metered, 'measured')
        if value is None:
            missing.append(f'model call {attempt_id}: no metered or reconciled cost')
            continue
        entries.append({'id': f'model-{attempt_id}', 'kind': 'model', 'actual_cost_usd': usd(value),
                        'basis': basis, 'source_id': source})
    for event_key, actual in usage_events:
        request_ids.append(str(event_key))
        if actual is None:
            missing.append(f'capability call {event_key}: the provider reported no actual cost')
            continue
        entries.append({'id': f'capability-{event_key}', 'kind': 'model', 'actual_cost_usd': usd(actual),
                        'basis': 'measured', 'source_id': str(event_key)})
    if reported_external_calls is not None and len(attempts) < int(reported_external_calls):
        missing.append(f'the build made {reported_external_calls} external model calls but the attempt ledger holds '
                       f'{len(attempts)}')
    if capability_attempts is not None and int(capability_attempts) > len(usage_events):
        missing.append(f'{capability_attempts} capability attempts but {len(usage_events)} usage events: an attempt '
                       'without one has no known cost')
    kinds = set()
    for entry in infra_entries:
        if entry.get('kind') not in INFRA_KINDS or entry.get('basis') not in ('measured', 'reconciled'):
            raise ValueError(f'not a measured or reconciled infrastructure cost: {entry!r}')
        entries.append({**entry, 'actual_cost_usd': usd(entry['actual_cost_usd'])})
        kinds.add(entry['kind'])
    missing.extend(NO_INFRA_SOURCE[k] for k in INFRA_KINDS if k not in kinds)
    total = None if missing else usd(sum((Decimal(e['actual_cost_usd']) for e in entries), Decimal('0')))
    return {'complete': not missing, 'entries': entries, 'missing': missing}, request_ids, total


def accounting_receipt(clock: Clock, *, submitted: int, accepted: int, verified: int, total) -> dict:
    return {'currency': 'USD', 'cost_status': 'KNOWN' if total is not None else 'UNKNOWN', 'actual_cost_usd': total,
            'elapsed_ms': clock.ms_since_start(verified), 'queue_ms': clock.ms_since_start(accepted),
            'started_monotonic_ns': submitted, 'finished_monotonic_ns': verified,
            # Every model call of the build is one attempt row, written before the provider is contacted
            # (routed_gateway): retries and repair rounds are rows like any other.
            'includes_retries': True, 'includes_repairs': True}


def preview_checks(requirements, report) -> list[dict]:
    """One check per approved requirement, from the acceptance report's steps that name it. No step -> not passed."""
    by_id: dict[str, list] = {}
    for step in (report or {}).get('checks') or []:
        for aid in step.get('acceptance_ids') or []:
            by_id.setdefault(aid, []).append(step)
    checks = []
    for req in requirements:
        steps = by_id.get(req['id'], [])
        detail = '; '.join(f"{s.get('step_id')} ({s.get('kind')}, HTTP {s.get('http_status')}): {s.get('detail')}"
                           for s in steps)[:1000]
        checks.append({'acceptance_id': req['id'], 'passed': bool(steps) and all(s.get('passed') is True for s in steps),
                       'detail': detail or 'no acceptance step covered this requirement'})
    return checks


def r2_provider(endpoint_url: str) -> str:
    host = (urlsplit(endpoint_url or '').hostname or '').lower()
    return 'cloudflare_r2' if host.endswith(R2_HOST_SUFFIX) else f'not_r2:{host or "unknown"}'


class PutObserver:
    """Every PutObject of one boto3 client in this process: the HTTP status, when it was answered (this process's
    clock), and the SHA-256 and size of the bytes that were sent. The build's own upload, as R2 answered it."""

    def __init__(self, client, clock: Clock):
        self.clock, self.puts = clock, {}
        client.meta.events.register('provide-client-params.s3.PutObject', self._params)
        client.meta.events.register('after-call.s3.PutObject', self._answered)

    @staticmethod
    def _params(params=None, context=None, **_):
        body = (params or {}).get('Body')
        raw = bytes(body) if isinstance(body, (bytes, bytearray)) else None
        if context is not None:
            context['golden_put'] = {'bucket': params.get('Bucket'), 'key': params.get('Key'),
                                     'sha256': hashlib.sha256(raw).hexdigest() if raw is not None else None,
                                     'bytes': len(raw) if raw is not None else None}

    def _answered(self, parsed=None, context=None, **_):
        put = (context or {}).get('golden_put')
        if put is not None:
            status = ((parsed or {}).get('ResponseMetadata') or {}).get('HTTPStatusCode')
            self.puts[put['key']] = {**put, 'status': status, 'mono': self.clock.mono()}


def read_back(client, bucket: str, key: str, clock: Clock) -> tuple[int, bytes, int]:
    """(HTTP status, bytes, monotonic time) of a separate GET of the stored object."""
    response = client.get_object(Bucket=bucket, Key=key)
    data = response['Body'].read()
    return response['ResponseMetadata']['HTTPStatusCode'], data, clock.mono()


def _dump(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=1).encode('utf-8')


def _file(root: Path, name: str, raw: bytes) -> dict:
    (root / name).write_bytes(raw)
    return {'path': name, 'sha256': hashlib.sha256(raw).hexdigest()}


def write_bundle(root, identity: dict, *, input_receipt: dict, r2_receipt: dict, artifact: bytes | None,
                 preview_receipt: dict, screenshot: bytes | None, accounting: dict, ledger: dict) -> Path:
    """The bundle of docs/GOLDEN_EVIDENCE_GATE.md: manifest.json and one receipt per section, each repeating the
    identity, every file referenced by path and SHA-256. A file that does not exist is written as null, never faked."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    stamp = lambda receipt: {**receipt, **identity}   # noqa: E731 -- identity last: a receipt cannot carry another
    r2 = stamp(r2_receipt)
    r2['artifact'] = _file(root, 'artifact.zip', artifact) if artifact else None
    preview = stamp(preview_receipt)
    shot_name = ('screenshot.png' if screenshot and screenshot.startswith(b'\x89PNG\r\n\x1a\n') else
                 'screenshot.jpg' if screenshot and screenshot.startswith(b'\xff\xd8\xff') else None)
    preview['screenshot'] = _file(root, shot_name, screenshot) if shot_name else None
    account = stamp(accounting)
    account['ledger'] = _file(root, 'ledger.json', _dump(stamp(ledger)))
    manifest = {**identity, 'schema_version': SCHEMA_VERSION, 'manual_steps': 0}
    for name, receipt in (('input', stamp(input_receipt)), ('r2', r2), ('preview', preview), ('accounting', account)):
        manifest[name] = _file(root, f'{name}.json', _dump(receipt))
    path = root / 'manifest.json'
    path.write_bytes(_dump(manifest))
    return path


# ------------------------------------------------------------------ live run (worker image only) ---------
def _register(pd) -> str:
    """A synthetic QA account (qa-golden-*@example.com) through the customer register endpoint, with the internal QA
    entitlement, exactly as the paid post-deploy check does -- with this producer's own reason on the grant."""
    email = f'qa-golden-{uuid.uuid4().hex[:10]}@example.com'
    status, body = pd.api('POST', '/api/v28/auth/register', {'email': email, 'password': 'ge-' + uuid.uuid4().hex})
    if status != 200:
        raise RuntimeError(f'register failed: {status} {body}')
    from .entitlements import grant
    with pd.pool().connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                grant(cur, email=email, reason='Golden E2E producer (synthetic account, golden-e2e.yml)',
                      granted_by='claude:golden-e2e')
    return body['token']


def collect(env=None) -> int:
    env = os.environ if env is None else env
    out = Path(env['GOLDEN_OUT'])
    run_id, commit = env['GOLDEN_RUN_ID'], env['GOLDEN_COMMIT']
    parse_caps(env.get('GOLDEN_MAX_COST_USD'), env.get('GOLDEN_MAX_ELAPSED_MS'))   # again, in the process that spends
    if env.get('OMNI_EXTERNAL_BUDGET_USD') != env['GOLDEN_MAX_COST_USD']:
        raise Refused('the model ceiling of this build (OMNI_EXTERNAL_BUDGET_USD) must be the owner\'s cap')
    if not (run_id.isdigit() and COMMIT.fullmatch(commit)):
        raise Refused(f'run id {run_id!r} or commit {commit!r} is not one the gate can bind')
    from . import postdeploy_checks as pd
    prompt = (env.get('GOLDEN_PROMPT') or '').strip() or pd.PAID_PROMPT
    if not HEBREW.search(prompt):
        raise Refused('the Golden E2E request must be in Hebrew (the gate checks it); nothing was built')
    for gap in KNOWN_GAPS:
        print(f'::warning title=golden-e2e known gap::{gap}. The gate will fail this part.', flush=True)

    pd.start_api()
    from .build_contract_repository import PostgresBuildContractRepository
    from .investor_app import _v28, _v28_pool
    from .worker_tasks import execute_live_build_job
    store = _v28.engine.workspace.storage
    clock = Clock()
    puts = PutObserver(store.client, clock)
    token = _register(pd)
    project = pd.new_project(token, 'golden e2e')
    submitted = clock.start()                               # the customer's request enters discovery
    revision, _ = pd.run_discovery(token, project, prompt)
    built = pd.plan_and_build(token, project, revision, prompt)
    accepted = clock.mono()                                 # the build is admitted
    build_id = built['build_id']
    print(f'GOLDEN-BUILD-ID {build_id}', flush=True)
    contract = PostgresBuildContractRepository(_v28_pool).get(built['plan'], project_id=project)
    requirements = [{'id': a.id, 'text': a.text} for a in contract.acceptance]

    execute_live_build_job(build_id)                        # this process, under the owner's model ceiling
    _, build = pd.api('GET', f'/api/v28/projects/{project}/builds/{build_id}', None, token)
    version = (build or {}).get('result_version_id')
    if (build or {}).get('status') != 'ready' or not version:
        print(f"::error title=golden-e2e build::{build_id} ended {(build or {}).get('status')} "
              f"code={(build or {}).get('error_code')} version={version}: no bundle is written", flush=True)
        return 1
    [(key, file_count)] = pd.sql('SELECT artifact_key, file_count FROM project_versions WHERE id = %s', (version,))
    put = puts.puts.get(key) or {}
    get_status, artifact, read_mono = read_back(store.client, store.bucket, key, clock)
    readback_sha = hashlib.sha256(artifact).hexdigest()
    r2 = {'provider': r2_provider(store.client.meta.endpoint_url), 'bucket': store.bucket, 'key': key,
          'version_id': version, 'put_status': put.get('status'), 'get_status': get_status,
          'written_at': clock.utc(put['mono']) if put.get('mono') is not None else None, 'readback_at': clock.utc(read_mono),
          'bytes_written': put.get('bytes'), 'file_count': file_count, 'sha256': put.get('sha256'),
          'readback_sha256': readback_sha, 'put_observed': bool(put)}

    opened = clock.mono()                                   # the producer asks for the preview of that version
    view, error = pd.preview_launch(token, project, version, seconds=240)
    preview = {'url': (view or {}).get('preview_url'), 'http_status': None, 'browser': BROWSER_RUNNER,
               'status': 'FAIL', 'version_id': version, 'artifact_sha256': readback_sha, 'checks': [],
               'preview_status': (view or {}).get('status'), 'launch_error': error}
    if view and view.get('status') == 'RUNNING':
        def reported():
            s, v = pd.api('GET', f"/api/v28/projects/{project}/previews/{view['id']}", None, token)
            return v if s == 200 and v.get('acceptance_status') not in (None, 'NOT_CONFIGURED', 'PENDING') else None
        stored = pd.wait(reported, 180, 4) or {}
        page_status, _ = pd.http('GET', view['preview_url'], timeout=20, headers=pd.preview_header(token, project, view))
        [(report,)] = pd.sql("SELECT evidence_json -> 'web_saas_acceptance_reports' -> %s FROM build_jobs WHERE id = %s",
                             (view['id'], build_id))
        checks = preview_checks(requirements, report)
        preview.update(http_status=page_status, checks=checks, acceptance_status=stored.get('acceptance_status'),
                       acceptance_summary=str(stored.get('acceptance_summary'))[:500],
                       status='PASS' if page_status == 200 and stored.get('acceptance_status') == 'PASS'
                       and checks and all(c['passed'] for c in checks) else 'FAIL')
    verified = clock.mono()                                 # the end of verification
    preview.update(opened_at=clock.utc(opened), verified_at=clock.utc(verified))
    if view:
        pd.preview_stop(token, project, view['id'])

    attempts = pd.sql("SELECT attempt_id, provider_request_id, metered_cost_usd, reconciled_cost_usd FROM task_attempts "
                      "WHERE build_id = %s AND kind = 'provider_call' ORDER BY attempt_seq", (build_id,))
    events = pd.sql('SELECT event_key, actual_cost_usd FROM provider_usage_events WHERE build_id = %s ORDER BY id',
                    (build_id,))
    [(calls,)] = pd.sql("SELECT evidence_json ->> 'external_model_calls' FROM build_jobs WHERE id = %s", (build_id,))
    [(tried,)] = pd.sql('SELECT count(*) FROM provider_execution_attempts WHERE build_id = %s', (build_id,))
    ledger, request_ids, total = cost_ledger(attempts, events, (), reported_external_calls=calls,
                                             capability_attempts=tried)
    identity = {'run_id': run_id, 'build_id': build_id, 'commit': commit}
    manifest = write_bundle(
        out, identity,
        input_receipt={'prompt': prompt, 'channel': CHANNEL, 'submitted_at': clock.utc(submitted),
                       'accepted_at': clock.utc(accepted), 'requirements': requirements,
                       'provider_request_ids': request_ids},
        r2_receipt=r2, artifact=artifact, preview_receipt=preview, screenshot=None,
        accounting=accounting_receipt(clock, submitted=submitted, accepted=accepted, verified=verified, total=total),
        ledger=ledger)
    print('GOLDEN ' + json.dumps({'build_id': build_id, 'manifest': str(manifest), 'elapsed_ms': clock.ms_since_start(verified),
                                  'cost_status': 'KNOWN' if total is not None else 'UNKNOWN', 'actual_cost_usd': total,
                                  'missing_cost': ledger['missing'], 'preview': preview['status'],
                                  'r2_put_observed': bool(put)}, ensure_ascii=False), flush=True)
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ['caps']:
        return caps_main()
    if argv == ['run']:
        try:
            return collect()
        except Refused as exc:
            print(f'::error title=golden-e2e refused::{exc}', flush=True)
            return 1
        except Exception as exc:
            print(f'::error title=golden-e2e::{type(exc).__name__}: {str(exc)[:1500]}', flush=True)
            raise
    print('usage: python -m omni_prod.golden_e2e caps|run', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
