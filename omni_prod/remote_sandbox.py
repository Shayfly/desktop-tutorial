from __future__ import annotations
from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
import threading
import time
from urllib import request, error
from .autonomous_core import ExecutionReport, AcceptanceFailure
from .product_spec import ProductSpec
from .sandbox_request_policy import (validate_snapshot, validate_command, MAX_RESPONSE_BYTES, MAX_BODY_BYTES, SandboxRequestRejected, refused_files, rules_for_generator)
from .repair_contracts import sanitized_tail
from .project_manifest import ProjectManifest, invalid_manifest_report, uncovered_acceptance_failures

LOG = logging.getLogger(__name__)

class RemoteSandboxError(RuntimeError): pass

BUSY_WORDS = 'the sandbox runner was busy and this command did not run to its end'       # the same each time; no ';'

class SandboxBusy(RemoteSandboxError):
    """Every slot of the runner stayed taken: nothing ran, and nothing is known about the product."""

# A runner whose slots are all taken answers 503 with this header after SLOT_WAIT_SECONDS, but only to a client that says it can
# ask again (ASKS_AGAIN). Asking again stays inside the client's own timeout_seconds: the callers' time budgets count on one call
# never holding them longer than that.
BUSY_HEADER, ASKS_AGAIN = 'x-omni-sandbox', 'x-omni-busy-retry'
SLOT_WAIT_SECONDS = 30.0
BUSY_PAUSE_SECONDS = 1.0
LEAST_LEFT_SECONDS = 60.0            # not asked again with less: the runner's whole wait and half a minute to run. A call that ends while it waits
                                     # looks like a broken connection, not like a busy runner
MOST_PARALLEL_RUNS = 4             # a thread each; asyncio.to_thread has CPUs + 4


def parallel_runs_from_env(env=None) -> int:
    """OMNI_SANDBOX_PARALLEL_RUNS: how many sandbox runs the runner does at once, read by the runner and by its client. Unset = 1.
    Above 1 only after a measurement on the host (memory and CPU of one run: omni_prod/sandbox.py) and the owner's word."""
    import os
    raw = ((os.environ if env is None else env).get('OMNI_SANDBOX_PARALLEL_RUNS') or '').strip() or '1'
    if not (raw.isascii() and raw.isdigit() and 1 <= int(raw) <= MOST_PARALLEL_RUNS):
        raise ValueError(f'OMNI_SANDBOX_PARALLEL_RUNS must be a whole number from 1 to {MOST_PARALLEL_RUNS}, not {raw[:20]!r}')
    return int(raw)

def _timed_out(cause) -> bool:
    return isinstance(cause,TimeoutError) or isinstance(getattr(cause,'reason',None),TimeoutError)


_THREAD = threading.local()


def this_check():
    """What belongs to the check running in this thread, whichever client it uses (a game's probe has its own): how many of its commands
    a busy runner kept from ending, how many of those had started, which commands were
    answered, and when it must be over (VerificationGroup, when it runs a check again)."""
    if not hasattr(_THREAD, 'gave_up'):
        _THREAD.gave_up, _THREAD.cut, _THREAD.until, _THREAD.answered = 0, 0, float('inf'), set()
    return _THREAD


@dataclass(frozen=True)
class RemoteSandboxConfig:
    base_url: str
    shared_secret: str
    timeout_seconds: float=240
    def __post_init__(self):
        if not self.base_url.startswith(('http://','https://')): raise ValueError('sandbox URL must be http(s)')
        if len(self.shared_secret)<32: raise ValueError('sandbox shared secret must be at least 32 chars')


def sign_body(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()

def _output_tail(result: dict, limit: int = 3000) -> str:
    """What the failing command printed, for the repair agent. Golden E2E #1
    build bld_760c823b822643ebb0512f05d43693aa: pytest reports on stdout, but
    only stderr (empty) was passed on, so five repair rounds saw no reason."""
    out = (str(result.get('stdout') or '') + '\n' + str(result.get('stderr') or '')).strip()
    return out[-limit:]


REFUSED_PREFIX = 'sandbox refused the repository'
REFUSED_REQUEST_PREFIX = 'sandbox refused the request'


def refused_report(repository, spec, exc) -> ExecutionReport:
    """The report for a request the sandbox request policy refuses, as one failure per acceptance criterion. When the policy
    refuses named FILES, the message names each path and the reason ('sandbox refused the repository: ...') and the detail
    says what to do and what the rules are; when no single file is at fault (the serialized request is over the byte ceiling,
    a command is refused) it says so under its own label ('sandbox refused the request: <reason>'). The policy is unchanged."""
    files = refused_files(repository)
    if files:
        named = '; '.join(f'{path}: {why}' for path, why in files[:6])
        message = f'{REFUSED_PREFIX}: {named}'[:500]
        detail = (message + '. The sandbox never receives such a file, so nothing was run. Rename or delete it in your answer '
                  '(set its content to null to delete) and keep every import and reference consistent. ' + rules_for_generator())
    else:
        message = f'{REFUSED_REQUEST_PREFIX}: {exc}'[:500]
        detail = (message + '. Nothing was run. The repository as a whole is too large or a command is refused: make it smaller '
                  '(fewer or shorter files) and keep the verify commands to plain python/pytest argv. ' + rules_for_generator())
    return ExecutionReport(False, tuple(AcceptanceFailure(a.id, message, detail) for a in spec.acceptance), message)


def remote_executor_from_env(env=None):
    """The worker's sandbox runner as the environment names it (OMNI_SANDBOX_RUNNER_URL + OMNI_SANDBOX_SHARED_SECRET), or None
    when no URL is set. The game probe uses it; investor_app._verification_executor builds the same object inline (its tests patch the
    name there), so the two must read the same two variables."""
    import os
    env = os.environ if env is None else env
    url = (env.get('OMNI_SANDBOX_RUNNER_URL') or '').strip()
    return RemoteSandboxRepositoryExecutor(RemoteSandboxConfig(url, env.get('OMNI_SANDBOX_SHARED_SECRET', ''))) if url else None


class RemoteSandboxRepositoryExecutor:
    def __init__(self, config: RemoteSandboxConfig, *, urlopen=None):
        self.config=config; self._urlopen=urlopen or request.urlopen
        self.parallel_runs=parallel_runs_from_env()
    def _run(self, repository: dict[str,str], argv: tuple[str,...], build_id: str, profile: str='default') -> dict:
        """One command in the sandbox. A runner that is busy is asked again while the call's own time lasts."""
        began=time.monotonic()
        ends=this_check().until-began
        limit=min(self.config.timeout_seconds,ends)
        if ends<LEAST_LEFT_SECONDS:
            self._gave_up(build_id)
            raise SandboxBusy(BUSY_WORDS)
        left=limit                          # the first request gets all of it, as before
        while True:
            try:
                answer=self._run_once(repository,argv,build_id,profile,left)
                this_check().answered.add(build_id)
                return answer
            except RemoteSandboxError as exc:
                if not isinstance(exc,SandboxBusy):
                    if left<self.config.timeout_seconds and _timed_out(exc.__cause__):    # it got its place late: the wait took the time, or the command hangs. Not known which
                        self._gave_up(build_id,started=True)
                        raise SandboxBusy(BUSY_WORDS) from exc
                    raise
                if limit-(time.monotonic()-began)-BUSY_PAUSE_SECONDS<LEAST_LEFT_SECONDS:
                    LOG.warning('sandbox runner busy for %.0f s: %s did not run',time.monotonic()-began,build_id)
                    self._gave_up(build_id)
                    raise SandboxBusy(BUSY_WORDS) from exc
                time.sleep(BUSY_PAUSE_SECONDS)
                left=limit-(time.monotonic()-began)
    @staticmethod
    def _gave_up(build_id: str, started: bool=False):
        mine=this_check(); mine.gave_up+=1
        if started or build_id in mine.answered: mine.cut+=1        # a probe asks twice: its first try ran and said nothing
    def _run_once(self, repository: dict[str,str], argv: tuple[str,...], build_id: str, profile: str, seconds: float) -> dict:
        validate_snapshot(repository)
        validate_command(argv, build_id=build_id, profile=profile, repository=repository)
        payload={'repository':repository,'argv':list(argv),'build_id':build_id}
        if profile!='default': payload['profile']=profile  # e.g. 'browser' (headless Chromium image)
        body=json.dumps(payload,separators=(',',':')).encode()
        if len(body) > MAX_BODY_BYTES:
            raise SandboxRequestRejected('serialized sandbox request exceeds byte ceiling')
        req=request.Request(self.config.base_url.rstrip('/')+'/run',data=body,method='POST',headers={'content-type':'application/json','x-omni-signature':sign_body(self.config.shared_secret,body)})
        req.add_header(ASKS_AGAIN,'1')
        try:
            with self._urlopen(req,timeout=seconds) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise RemoteSandboxError('sandbox response exceeds byte ceiling')
                data = json.loads(raw.decode())
        except (error.URLError,TimeoutError,json.JSONDecodeError) as exc:
            code=getattr(exc,'code',None)
            if code==503 and (getattr(exc,'headers',None) or {}).get(BUSY_HEADER)=='busy':
                raise SandboxBusy('the sandbox runner is busy') from exc
            raise RemoteSandboxError('sandbox transport failed' +
                                     (f' (HTTP {code})' if type(code) is int else '')) from exc
        if not isinstance(data,dict) or not all(k in data for k in ('returncode','stdout','stderr')):
            raise RemoteSandboxError('invalid sandbox response')
        if type(data['returncode']) is not int or not isinstance(data['stdout'],str) or not isinstance(data['stderr'],str):
            raise RemoteSandboxError('invalid sandbox response types')
        data['stdout']=sanitized_tail(data['stdout'],limit=100000)
        data['stderr']=sanitized_tail(data['stderr'],limit=100000)
        return data
    def execute(self, *, repository: dict[str,str], spec: ProductSpec) -> ExecutionReport:
        """The verification of `repository`. A repository the request policy refuses (a file named credentials.py, a .key,
        a folder .config...) is a defect of the generated repository like a broken manifest: it comes back as a failure of
        every acceptance criterion that names the refused file and the rule, which the repairer can fix, instead of an
        exception that ended the build (2026-12-17: autonomous_core calls execute() with no handler)."""
        try:
            return self._execute(repository=repository, spec=spec)
        except SandboxRequestRejected as exc:
            return refused_report(repository, spec, exc)
    def _execute(self, *, repository: dict[str,str], spec: ProductSpec) -> ExecutionReport:
        from .sandbox_executor import _pointer, _window   # same helpers as the local executor (one definition)
        valid={a.id for a in spec.acceptance}; failures=[]; logs=[]; n=0
        try:
            manifest=ProjectManifest.from_repository(repository)
            unknown=sorted({x for c in manifest.verify for x in c.acceptance_ids} - valid)
            if unknown: raise ValueError('verification references unknown acceptance id: '+', '.join(unknown[:10]))
        except ValueError as exc:
            return invalid_manifest_report(exc, spec)
        for command in manifest.build:
            n+=1; r=self._run(repository,command,f'b{n}'); logs += [r['stdout'],r['stderr']]
            if int(r['returncode'])!=0:
                out=str(r.get('stdout') or '')+'\n'+str(r.get('stderr') or '')
                p=_pointer(out, set(repository))
                # 'failed: at …' -- the colon keeps the taxonomy key remote_build_failed (founder 2026-11-01 18:59)
                return ExecutionReport(False,tuple(AcceptanceFailure(a.id,'remote build failed'+(f': at {p}' if p else ''),_window(out)) for a in spec.acceptance),'\n'.join(logs)[-10000:])
        from .sandbox_executor import (NO_TEST_EXECUTED_MESSAGE, _is_fake_verification, executed_tests,
                                       per_test_failures, verify_failure_message)
        executed=None     # tests that actually ran (audit 2026-11-02 finding 2)
        for check in manifest.verify:
            if _is_fake_verification(tuple(check.argv)):
                failures.extend(AcceptanceFailure(aid, f'verification failed: {check.name}',
                                                  '[FATAL] Fake verification command detected (it cannot fail). '
                                                  'Write an executable test (pytest/unittest) that exercises the product.')
                                for aid in check.acceptance_ids)
                continue
            n+=1; r=self._run(repository,check.argv,f't{n}'); logs += [r['stdout'],r['stderr']]
            ran=executed_tests(check.argv,str(r.get('stdout') or '')+'\n'+str(r.get('stderr') or ''))
            if ran is not None:
                executed=(executed or 0)+ran
            if int(r['returncode'])==0 and ran==0:
                # exit 0 with every test skipped is not evidence; same taxonomy prefix (remote_verification_failed)
                failures.extend(AcceptanceFailure(aid,f'remote verification failed: {check.name} \u2014 {NO_TEST_EXECUTED_MESSAGE}',
                                                  _window(str(r.get('stdout') or '')+'\n'+str(r.get('stderr') or '')))
                                for aid in check.acceptance_ids)
                continue
            if int(r['returncode'])!=0:
                out=str(r.get('stdout') or '')+'\n'+str(r.get('stderr') or '')
                failures.extend(per_test_failures(check.name,check.argv,r['returncode'],out,acceptance_ids=check.acceptance_ids,
                                                  known=set(repository),prefix='remote verification failed'))
        failures.extend(uncovered_acceptance_failures(manifest, spec))
        return ExecutionReport(not failures,tuple(failures),'\n'.join(logs)[-10000:],tests_executed=executed)
