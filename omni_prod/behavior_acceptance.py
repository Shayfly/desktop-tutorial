"""Behavioural acceptance inside the build, feeding the repair loop.

Autonomous completion directive §1 (real-server finding 2026-10-09): the
booking app bld_fde8abb01e4d4085aa180282e6026fb4 reached READY, passed the
browser check, and only *after* delivery its behavioural acceptance found
that creating an appointment returned HTTP 400. Acceptance was a report, not
a gate.

This executor runs the product's behavioural acceptance plan (the
`web_saas_acceptance` block of .omni/project.json) against the app started
inside the same isolated sandbox (read-only source, no network, loopback
only, data under /tmp), using the same `WebSaaSAcceptanceRunner` code the
preview uses (its source is shipped into the sandbox; it is stdlib-only).
The scope of what must pass comes from the approved contract
(requirements-aware: no sign-in -> no auth/role checks; editing/removal
only when promised).

A failure is a repairable BEHAVIOR failure carrying, per failed step, the
request that was sent, the status and an excerpt of the answer, what was
expected and the server's log tail. The acceptance criteria themselves (the
contract's acceptance IDs and the required behaviour kinds) are fixed: the
repair can change the code or correct a wrong test step, but a plan that
drops coverage still fails (missing IDs/kinds).
"""
from __future__ import annotations
import ast

import json
import re
from pathlib import Path

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .sandbox_script import staged_script

BEHAVIOR_FAILURE_ID = 'BEHAVIOR'
_RUNNER_SOURCE = (Path(__file__).with_name('web_saas_acceptance.py')).read_text(encoding='utf-8')
# Flag site_auth_v2 (read in omni_prod.feature_flags only): the hardening checks are APPENDED to the runner and the
# script builds the hardened runner. With the flag off both are the baseline bytes.
from .feature_flags import SITE_AUTH_V2 as _SITE_AUTH_V2  # noqa: E402
if _SITE_AUTH_V2:
    _RUNNER_SOURCE = _RUNNER_SOURCE + '\n\n' + (Path(__file__).with_name('web_saas_auth_hardening.py')).read_text(
        encoding='utf-8')

PLAN_SHAPE = (
    'The behavioural acceptance plan lives in .omni/project.json under "web_saas_acceptance": '
    '{"product_family": "managed_web_saas_v1", "required_kinds": [...], "personas": [{"id": "...", "steps": '
    '[{"id": "s1", "kind": "data_create", "acceptance_ids": ["A1"], "method": "POST", "path": "/api/...", '
    '"json": {...}, "expect_status": 201, "capture": {"created_id": "id"}}, ...]}]}. Every step runs against the '
    'real app over HTTP; dates in test data must be valid for the app\'s own rules (e.g. from today on): write them as ${today} / ${date_plus_N}, never a fixed date, and never special-case test values in the app.'
)

# Runs inside the sandbox: start the app, run the plan with the shipped runner.
_SCRIPT = r'''
import json, os, subprocess, sys, time, types, urllib.request
cfg = json.load(open(".omni/_behavior_run.json"))
mod = types.ModuleType("wsa"); mod.__dict__["__name__"] = "wsa"
sys.modules["wsa"] = mod
exec(compile(cfg["runner"], "web_saas_acceptance.py", "exec"), mod.__dict__)
c = json.load(open(".omni/project.json"))
port, path = int(c["port"]), c.get("health_path", "/")
import tempfile
scratch = (os.environ.get("OMNI_SCRATCH_DIR") or tempfile.gettempdir())
data_dir = tempfile.mkdtemp(prefix="behavior-", dir=scratch)  # fresh, scratch data for every run
env = dict(os.environ, PORT=str(port), HOME=scratch, DATA_DIR=data_dir, PYTHONDONTWRITEBYTECODE="1")
p = subprocess.Popen(c["start"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
ok, deadline = False, time.time() + 20
while time.time() < deadline and p.poll() is None:
    try:
        urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=2); ok = True; break
    except urllib.error.HTTPError:
        ok = True; break
    except Exception:
        time.sleep(0.4)
if ok:
    runner = mod.WebSaaSAcceptanceRunner(required_kinds=cfg["required_kinds"], build_contract=cfg["scope"])
    report = runner.verify({"preview_url": "http://127.0.0.1:%d" % port}, {"acceptance": cfg["acceptance"]},
                           cfg["personas"]).to_dict()
else:
    report = {"status": "FAIL", "summary": "the app did not answer on its health path", "checks": []}
if p.poll() is None:
    p.terminate()
try:
    out = p.communicate(timeout=3)[0] or b""
except Exception:
    p.kill(); out = b""
report["server_log_tail"] = out.decode("utf-8", "replace")[-1500:]
print("BEHAVIOR-ACCEPTANCE " + json.dumps(report, ensure_ascii=False))
'''
if _SITE_AUTH_V2:
    _SCRIPT = _SCRIPT.replace('mod.WebSaaSAcceptanceRunner(', 'mod.HardenedAcceptanceRunner(')


MAX_CHAIN = 64       # the longest executor wrapper chain any walk follows; past it the walk fails, it never guesses


class ChainTooLong(RuntimeError):
    """A wrapper chain longer than MAX_CHAIN (or a cycle). Raised, never answered with "not found"."""


def find_in_chain(executor, cls):
    """The first executor of type `cls` in a wrapper chain (wrappers keep `_inner`). None when the chain has none.

    Production 2026-11-17, bld_a875456f ("148 דלתות"): the walk stopped after 20 wrappers and answered None. The
    worker's chain had grown past 20 (ten skill gates, G8, A4, the asset markers and G-APPLE on top of the build's
    own stages), so the consistency gate, the preview check and the behavioural acceptance -- the deepest three --
    were "not found", their evidence was null, and the release policy failed a build whose every check had passed:
    "mandatory checks not passed: ... NOT_RUN". A bound that is reached is an error to raise, not an answer."""
    for _ in range(MAX_CHAIN):
        if executor is None:
            return None
        if isinstance(executor, cls):
            return executor
        executor = getattr(executor, '__dict__', {}).get('_inner')
    if executor is None:
        return None
    raise ChainTooLong(f'executor chain longer than {MAX_CHAIN} wrappers while looking for {cls.__name__}')


def _sent(request) -> str:
    """The request as sent; a write without a body says so, so the repairer cannot mistake it for valid data."""
    text = str(request)
    parts = text.split(' ', 2)
    if len(parts) == 2 and parts[0].upper() in ('POST', 'PUT', 'PATCH'):
        return text + ' (no body)'
    return text


_APP_FRAME = re.compile(r'File "([^"]+)", line (\d+)(?:, in [^\n]*)?')


def _app_frame(log: str) -> str | None:
    frames = [m for m in _APP_FRAME.finditer(log or '') if 'site-packages' not in m.group(1)]
    return f'{frames[-1].group(1)}:{frames[-1].group(2)}' if frames else None


_KIND_HINTS = {
    'data_create': 'add a step of kind data_create that creates a record with valid data and expects 201 (or 200), '
                   'capturing its id (and any code the response returns) for the later steps.',
    'data_read': 'add a step of kind data_read that GETs the list or the record the plan created and expects 200 with '
                 'expect_json_contains on a value the plan wrote.',
    'data_update': 'add a step of kind data_update that changes the record the plan created (PUT/PATCH/POST to its '
                   'update route, using the captured id) and expects 200.',
    'data_delete': 'add a step of kind data_delete that SUCCESSFULLY removes or cancels the record the plan created '
                   '(DELETE, or the app\'s cancel route with the id and any cancel code captured from the create '
                   'response) and expects 200/204; a step that only proves a refusal (403/404) does not show the '
                   'behaviour working. If the app has no way to remove or cancel, the app is missing that feature.',
}


def _failure_text(report: dict) -> tuple[str, str]:
    failed = [c for c in report.get('checks', []) if not c.get('passed')]
    frame = _app_frame(str(report.get('server_log_tail', '')))
    lines = []
    for c in failed[:6]:
        lines.append(f"- step {c.get('step_id')} ({c.get('kind')}, acceptance {','.join(c.get('acceptance_ids') or [])}): "
                     f"sent {_sent(c.get('request'))} -> HTTP {c.get('http_status')}; {c.get('detail')}"
                     + (f' (server: {frame})' if frame else '')
                     + (f"; answer: {c.get('response_excerpt')!s}"[:400] if c.get('response_excerpt') else ''))
    missing = []
    if report.get('missing_acceptance_ids'):
        missing.append('acceptance criteria not covered by a passing step: ' + ','.join(report['missing_acceptance_ids']))
    if report.get('missing_kinds'):
        missing.append('behaviours that must be shown working: ' + ','.join(report['missing_kinds']))
        # bld_d87842fb (2026-11-09): "data_delete" missing for 5 rounds -- the cancel step only ever sent a wrong code
        # (403). Say what a passing step of each missing kind looks like.
        for kind in report['missing_kinds']:
            if kind in _KIND_HINTS:
                missing.append(f'{kind}: {_KIND_HINTS[kind]}')
    waived = [str(k) for k in (report.get('not_required_kinds') or ())]
    if waived and report.get('missing_acceptance_ids'):
        missing.append('kinds NOT_REQUIRED for this approved product (never run, never counted as coverage): '
                       + ','.join(waived) + '. A criterion whose only step has such a kind stays uncovered: attach it to a '
                       'step of a required kind that really checks it (e.g. a GET of the page asserting the approved text).')
    message = 'behavioural acceptance failed: ' + str(report.get('summary', ''))[:300]
    detail = ('The real app was started and the acceptance plan was run against it over HTTP.\n'
              + '\n'.join(lines + missing)
              + '\nFor each failed step, first check the request it sent: a step that sends no body, missing '
                'fields or data the approved rules refuse is a wrong step -- correct that step in '
                '.omni/project.json (keep its kind and acceptance ids) and keep the rule in the app. Only when the '
                'request is valid under the approved requirements is the app wrong: then fix the app (validation '
                'that rejects a valid request is a bug). Never remove coverage of an acceptance criterion.\n'
              + 'Server log tail:\n' + str(report.get('server_log_tail', ''))[-2500:] + '\n' + PLAN_SHAPE)
    return message, detail


def _who_reads_not_checked(scope, kit: bool, account_id) -> list | None:
    """Why who-reads is not checked for this product, said in the report; None when the gate runs or nothing is switched on."""
    from .owner_access import enabled
    if not enabled(account_id) or not scope:
        return None
    private = 'private_submissions' in (scope.get('defaults') or ())
    if private and not kit:
        return None
    from .discovery import SHARED_TOOL_LINE
    block = str(scope.get('prompt') or '').rpartition('--- Approved project brief (binding; fingerprint ')[2]
    code, why = (('kit', 'the business kit keeps the records and has its own check') if private else
                 ('shared', 'the customer chose a shared tool: everyone with the link sees and changes')
                 if SHARED_TOOL_LINE in block else ('none', 'the approved contract keeps no records of visitors'))
    return [{'check': 'gate', 'verdict': 'NOT_APPLICABLE', 'reason': why, 'request': '', 'why_code': code}]


_ROUTE_CONSTANT = re.compile(r'/[A-Za-z0-9_\-./]{1,79}')
_MOST_ROUTES = 40


def _product_routes(repository) -> list[str]:
    """The addresses written in the product's server code, for the check of who reads (not those under /owner)."""
    from .owner_access.placement import _docstrings, _server_files
    found = set()
    for tree in _server_files(repository).values():
        skip = _docstrings(tree)
        found |= {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and id(node) not in skip
                  and isinstance(node.value, str) and _ROUTE_CONSTANT.fullmatch(node.value)
                  and not node.value.startswith(('/owner', '//'))}
    return sorted(found)[:_MOST_ROUTES]


def bind_account(executor, account_id) -> None:
    """Tell the behavioural check of this chain whose product it judges: a flag may be on for one account only."""
    target = find_in_chain(executor, BehaviorAcceptanceExecutor)
    if target is not None:
        target.account_id = account_id


class BehaviorAcceptanceExecutor:
    def __init__(self, inner, *, enabled: bool = True):
        self._inner = inner
        self._enabled = enabled
        self.scope: dict | None = None          # set from the approved contract by the worker
        self.account_id: str | None = None      # whose product it is, set beside the scope (bind_account)
        self.last_report: dict | None = None
        self.history: list[dict] = []

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        return self.check(repository=repository, spec=spec, report=report)

    def check(self, *, repository, spec, report):
        """This stage's own check on a report in which everything before it passed (VerificationGroup runs it
        directly; execute() keeps the standalone short-circuit)."""
        if not self._enabled:
            return report
        from .preview_runtime import NotPreviewable, parse_preview_contract, parse_web_saas_acceptance_plan
        try:
            contract = parse_preview_contract(repository)
            plan = parse_web_saas_acceptance_plan(repository)
        except NotPreviewable as exc:
            return ExecutionReport(False, (AcceptanceFailure(BEHAVIOR_FAILURE_ID, f'invalid acceptance plan: {exc}',
                                                             PLAN_SHAPE),), report.build_log)
        acceptance = [{'id': a.id} for a in getattr(spec, 'acceptance', ())]
        from .verification_verdict import no_checks, reraise_control, unverified
        if plan is None:
            if not acceptance:                  # T4 (Matt 2026-10-21): nothing to judge is a verdict, not a pass
                self.last_report = {'status': 'NO_CHECKS', 'summary': 'no acceptance criteria and no plan'}
                return no_checks(BEHAVIOR_FAILURE_ID, 'the product has no acceptance criteria and no behavioural plan',
                                 report.build_log)
            return ExecutionReport(False, (AcceptanceFailure(
                BEHAVIOR_FAILURE_ID, 'the product has no behavioural acceptance plan',
                'Add a plan that exercises every acceptance criterion over HTTP.\n' + PLAN_SHAPE),), report.build_log)
        run = getattr(self._inner, '_run', None)
        if not contract.runtime.startswith('python') or not callable(run):
            self.last_report = {'status': 'NOT_RUN', 'summary': 'no sandbox runtime for this product'}
            return unverified(BEHAVIOR_FAILURE_ID, f'no sandbox runtime for {contract.runtime!r} (NOT_RUN is not PASS)',
                              report.build_log)
        config = {'runner': _RUNNER_SOURCE, 'required_kinds': list(plan.required_kinds), 'scope': self.scope,
                  'acceptance': acceptance, 'personas': [dict(p) for p in plan.personas]}
        organisations, script = None, _SCRIPT
        from .business_kit import browser_sign_in, declared_roles, held
        kit = held(repository)
        unchecked = _who_reads_not_checked(self.scope, kit, self.account_id)
        if kit and config['scope']:          # the kit's own check proves who reads; more sign-ups would meet its hourly limit
            config['scope'] = {**config['scope'], 'defaults': [d for d in config['scope'].get('defaults') or ()
                                                               if d != 'private_submissions']}
        if kit:                                        # E07 stage 3: its cookie is `Secure`; sign in as a browser does
            config['runner'], script = browser_sign_in(config['runner'], script)
        from . import web_saas_tenant_isolation as tenants
        if tenants.tenant_check_enabled(self.account_id):             # E07 stage 2: a second organisation attacks the first one's record
            organisations = 'RUN' if tenants.organisations_required(self.scope) else 'NOT_REQUIRED'
        if kit:                                        # whatever the flags say: the kit opens an organisation for every sign-up
            organisations = 'RUN'
        if organisations == 'RUN':
            config['runner'], script = tenants.ship(config['runner'], script)
        if kit:
            from .business_kit import acceptance as kit_acceptance
            config['kit_roles'] = declared_roles(repository)
            config['runner'], script = kit_acceptance.ship(config['runner'], script)
        if 'private_submissions' in ((config['scope'] or {}).get('defaults') or ()):
            from .owner_access import enabled, gate_script          # the platform as the product's operator, in this sandbox only
            script = gate_script.ship(script)
            if enabled(self.account_id):
                config['scope'] = {**config['scope'], 'product_routes': _product_routes(repository)}
        # what the customer decided about people's details, against what the site does: written down, it stops nothing (privacy_report)
        from . import privacy_report
        look, looking, looks_for = privacy_report.prepare(self.scope, script)     # with whatever was added above
        if looking:
            config['privacy'] = looks_for
        # The run gets a copy of the repository plus its configuration file;
        # the product's own repository is not changed.
        staged = dict(repository)
        staged['.omni/_behavior_run.json'] = json.dumps(config, ensure_ascii=False)
        try:
            staged, argv = staged_script(staged, 'behavior_acceptance', _SCRIPT)
            if script != _SCRIPT:
                staged, argv = staged_script(staged, 'behavior_acceptance', script)    # the same file, with what was added
            if looking:
                staged, argv = staged_script(staged, 'behavior_acceptance', looking)
            result = run(staged, argv, 'behavior-acceptance')
        except Exception as exc:
            reraise_control(exc)                       # T4: cancel / ledger / budget stop the build
            return ExecutionReport(False, (AcceptanceFailure(BEHAVIOR_FAILURE_ID,
                                                             f'behavioural acceptance could not run: {exc}'),),
                                   report.build_log)
        out = str(result.get('stdout', ''))
        parsed = None
        for line in out.splitlines():
            if line.startswith('BEHAVIOR-ACCEPTANCE '):
                try:
                    parsed = json.loads(line[len('BEHAVIOR-ACCEPTANCE '):])
                except ValueError:
                    parsed = None
        if parsed is None:
            tail = (out + str(result.get('stderr', '')))[-2500:]
            parsed = {'status': 'FAIL', 'summary': 'acceptance run produced no result', 'checks': [],
                      'server_log_tail': tail}
        if not isinstance(parsed, dict) or not isinstance(parsed.get('checks', []), list):   # T4: schema first
            self.last_report = {'status': 'FAIL', 'summary': 'malformed acceptance result'}
            return unverified(BEHAVIOR_FAILURE_ID, 'malformed acceptance result (expected an object with a checks '
                              'list)', report.build_log)
        if parsed.get('status') == 'PASS' and int(result.get('returncode', 0) or 0) != 0:
            self.last_report = {'status': 'FAIL', 'summary': f"runner exited {result.get('returncode')}"}
            return unverified(BEHAVIOR_FAILURE_ID, f"the acceptance runner exited {result.get('returncode')} (a PASS "
                              'payload does not override a failed process)', report.build_log)
        checks = parsed.get('checks') or []
        if parsed.get('status') == 'PASS' and not checks:
            self.last_report = {'status': 'NO_CHECKS', 'summary': parsed.get('summary'), 'checks': []}
            self.history.append({'status': 'NO_CHECKS', 'summary': parsed.get('summary')})
            return no_checks(BEHAVIOR_FAILURE_ID, 'the acceptance run reported PASS with zero checks', report.build_log)
        if parsed.get('status') == 'PASS' and not all(isinstance(c, dict) and c.get('passed') is True for c in checks):
            self.last_report = {'status': 'FAIL', 'summary': 'PASS with a failed or malformed check'}
            return unverified(BEHAVIOR_FAILURE_ID, 'the acceptance run reported PASS but not every check passed',
                              report.build_log)
        if organisations == 'RUN' and not any(isinstance(c, dict) and c.get('kind') == tenants.TENANT_KIND for c in checks):
            if parsed.get('status') == 'PASS':         # a missing result is never a pass
                self.last_report = {'status': 'NOT_RUN', 'summary': 'the two-organisation check left no result'}
                return unverified(BEHAVIOR_FAILURE_ID, 'the approved product separates organisations and the two-organisation '
                                  'check left no result', report.build_log)
        if kit and parsed.get('status') == 'PASS' and not any(isinstance(c, dict) and c.get('kind') == kit_acceptance.KIT_KIND for c in checks):
            self.last_report = {'status': 'NOT_RUN', 'summary': 'the check of the business kit left no result'}
            return unverified(BEHAVIOR_FAILURE_ID, 'the product holds the business kit and the check that it is in use left no result',
                              report.build_log)
        self.last_report = {k: parsed.get(k) for k in ('status', 'summary', 'checks', 'missing_acceptance_ids',
                                                        'missing_kinds', 'not_required_kinds', 'covered_kinds')}
        if unchecked or parsed.get('private_records'):
            self.last_report['private_records'] = unchecked or parsed['private_records']
            from .owner_access import enabled, report_lines
            if enabled(self.account_id) and (said := report_lines.lines(self.last_report['private_records'])):
                self.last_report['private_lines'] = said
        if organisations:
            self.last_report['organisations'] = organisations
        if look:
            self.last_report['privacy'] = privacy_report.record(look, parsed.get('privacy'), parsed.get('status'))
        self.history.append({'status': parsed.get('status'), 'summary': parsed.get('summary')})
        if parsed.get('status') == 'PASS':
            return report
        message, detail = _failure_text(parsed)
        return ExecutionReport(False, (AcceptanceFailure(BEHAVIOR_FAILURE_ID, message, detail),),
                               report.build_log + '\n' + message)
