"""The one stand-in for the build sandbox in tests (AGENTS.md rule 2, the seam rule; 2026-12-25).

What is replaced is the HTTP transport and nothing else. `RealPolicySandbox` IS the real RemoteSandboxRepositoryExecutor:
validate_snapshot, validate_command, the byte ceilings, the JSON body, the HMAC signature and the check of the response
all run. `Transport` answers in the place of sandbox_service: it checks the signature and validates the request AGAIN, as
the service does, and then either really runs the argv in a copy of the snapshot (run_locally) or gives a canned answer.

A double that defines its own `_run` accepts a command the sandbox refuses: that is how the four in-sandbox scripts were
sent as `python -c <many lines>` until 2026-10-19 with every unit test green (tests/test_sandbox_callers_real_policy.py).
scripts/sandbox_doubles.py fails a change that adds one.
"""
import io
import json
import os
import subprocess
import sys
import tempfile

from omni_prod.autonomous_core import ExecutionReport
from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor, sign_body
from omni_prod.sandbox_request_policy import validate_command, validate_snapshot

SECRET = 'x' * 40


def run_locally(payload: dict) -> dict:
    """The argv, really run with the snapshot as its working directory (`python` is this interpreter)."""
    with tempfile.TemporaryDirectory() as root:
        for path, text in payload['repository'].items():
            full = os.path.join(root, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'w', encoding='utf-8') as fh:
                fh.write(text)
        argv = payload['argv']
        p = subprocess.run([sys.executable if argv[0] == 'python' else argv[0], *argv[1:]], cwd=root,
                           capture_output=True, text=True, timeout=120)
        return {'returncode': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr}


def printed(stdout: str):
    """An answer for `Transport`: the command exited 0 and printed this."""
    return lambda payload: {'returncode': 0, 'stdout': stdout, 'stderr': ''}


class Transport:
    """Stands in for the sandbox runner's HTTP endpoint. `requests` holds every request that passed the policy."""

    def __init__(self, answer=run_locally):
        self.requests, self._answer = [], answer

    def answer(self, payload: dict) -> dict:
        return self._answer(payload)

    def __call__(self, req, timeout=None):
        if req.get_header('X-omni-signature') != sign_body(SECRET, req.data):
            raise AssertionError('the request is not signed with the shared secret')
        payload = json.loads(req.data.decode())
        validate_snapshot(payload['repository'])                     # the runner's own checks (sandbox_service.py)
        validate_command(payload['argv'], build_id=payload['build_id'], profile=payload.get('profile', 'default'),
                         repository=payload['repository'])
        self.requests.append(payload)
        return io.BytesIO(json.dumps(self.answer(payload)).encode())   # BytesIO is a context manager with read()


class RealPolicySandbox(RemoteSandboxRepositoryExecutor):
    """The real remote executor, `execute` included, over a Transport."""

    def __init__(self, answer=run_locally):
        self.transport = Transport(answer)
        super().__init__(RemoteSandboxConfig('http://sandbox.invalid', SECRET), urlopen=self.transport)

    @property
    def requests(self) -> list:
        return self.transport.requests


class PassedInner(RealPolicySandbox):
    """The inner chain of a gate under test: the product's own checks passed; `_run` is the real one."""

    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'tests ok')
