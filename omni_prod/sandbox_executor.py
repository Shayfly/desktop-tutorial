from __future__ import annotations
from pathlib import Path
import os
import re
import stat
import tempfile
from typing import Callable
from .autonomous_core import ExecutionReport, AcceptanceFailure
from .product_spec import ProductSpec
from .project_manifest import ProjectManifest, invalid_manifest_report, uncovered_acceptance_failures
from .sandbox import SandboxLimits, run_sandbox
from .repository_patch import normalize_repo_path

def _materialize_repository(root: Path, repository: dict[str, str]) -> None:
    # warehouse 118: one writer for every work directory -- an image envelope becomes the image's bytes
    from .repository_assets import materialize
    materialize(root, repository)

# M2 Revision 4 (native adaptation): close the fake-verification loophole.
# A generated manifest must not be able to "pass" acceptance by proposing a
# verification command that trivially succeeds without exercising anything --
# most obviously `["true"]`, or any command that shells out to `echo` instead
# of running a real test framework. These are rejected before self.runner is
# ever invoked for them, so the sandbox can never be asked to "confirm" a
# no-op as a pass.
_NOOP = {'true', ':', 'exit 0', 'pass', ''}


_FRAME = re.compile(r'File "([^"]+)", line (\d+)')
_SHORT = re.compile(r'^(\S+\.py):(\d+): ', re.M)


def _pointer(output: str, known: set[str]) -> str | None:
    """file:line of the failure, preferring a path that is really in the repository."""
    text = output or ''
    cands = [(m.group(1), m.group(2)) for m in _FRAME.finditer(text)]
    cands += [(m.group(1), m.group(2)) for m in _SHORT.finditer(text)]
    if not cands:
        return None
    for path, line in reversed(cands):
        norm = path.rsplit('/', 1)[-1]
        for k in known:
            if k == path or k.endswith('/' + path) or k == norm:
                return f'{k}:{line}'
    path, line = cands[-1]
    return f'{path}:{line}'


def _window(text: str, *, head: int = 1500, tail: int = 1500) -> str:
    text = (text or '').strip()
    if len(text) <= head + tail:
        return text
    return text[:head] + '\n…\n' + text[-tail:]


# bld_c64120ec (2026-11-30): three wrong assertions of the model's own tests were reported as ONE failure at the last
# failing frame, with every acceptance criterion A1..A14 marked failed and the evidence cut to its first and last
# 1500 characters. The repairer could not see which test failed or why. These helpers read every failing test.
_FAILED_LINE = re.compile(r'^(?:FAILED|ERROR)\s+(\S+?)::(\S+?)(?:\s+-\s+(.*))?$', re.M)
# review of #617: a test that errors (a fixture that raises, a missing fixture) is reported as `ERROR at setup of NAME`
# and counted as "N error", not "N failed"; it is as much a failing test as an assertion error is.
_ERROR_HEAD = re.compile(r'^ERROR at (setup|teardown) of (.+)$')
_ERROR_COUNT = re.compile(r'\b(\d+) errors?\b')
_SUMMARY_TIME = re.compile(r'\bin \d+(?:\.\d+)?s\b')
_SUMMARY_WORD = re.compile(r'\b\d+ (?:failed|errors?|passed|skipped|deselected|warnings?|xfailed|xpassed)\b')
_SECTION = re.compile(r'^_{3,}\s+(.+?)\s+_{3,}\s*$', re.M)
_E_LINE = re.compile(r'^E\s{1,}(.*)$', re.M)
_ACCEPTANCE_TEST = re.compile(r'test_a(\d+)(?:_|\b)', re.I)
_FAILED_COUNT = re.compile(r'\b(\d+) failed\b')
MAX_TESTS_IN_EVIDENCE = 6
MAX_EVIDENCE_CHARS = 5000


def _test_name(header: str) -> str:
    """'TestSite.test_a3_prices[x.y]' or 'TestSite::test_a3_prices' -> 'test_a3_prices[x.y]'."""
    base, bracket, rest = header.strip().partition('[')
    return base.replace('::', '.').rsplit('.', 1)[-1] + bracket + rest


def failing_tests(output: str, known: set | None = None) -> list[dict]:
    """Every failing test pytest printed: {'name', 'file', 'assertion', 'pointer', 'evidence'}. Empty when the output
    is not a pytest failure report (a collection error, a crash): the caller then keeps its older, wider behaviour."""
    text = output or ''
    heads = list(_SECTION.finditer(text))
    found = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end():end]
        cut = re.search(r'^=+ .*?(?:short test summary info|\d+ (?:passed|failed|errors?)).*$', body, re.M)
        if cut:
            body = body[:cut.start()]
        header, phase = m.group(1).strip(), ''
        em = _ERROR_HEAD.match(header)
        if em:
            phase, header = em.group(1), em.group(2)
        name = _test_name(header)
        if not name.startswith('test'):
            continue
        es = [e.strip() for e in _E_LINE.findall(body)]
        found.append({'name': name, 'body': body.strip(), 'assertion': ' | '.join(es)[:400],
                      'pointer': _pointer(body, known or set()) or '', 'error_at': phase})
    by_name = {f['name']: f for f in found}
    out = []
    for m in _FAILED_LINE.finditer(text):
        name = _test_name(m.group(2))
        f = by_name.get(name)
        if f is None:
            f = {'name': name, 'body': '', 'assertion': (m.group(3) or '')[:400], 'pointer': '',
                 'error_at': 'setup' if m.group(0).startswith('ERROR') else ''}
            found.append(f)
            by_name[name] = f
        f['file'] = m.group(1)
    for f in found:
        f.setdefault('file', '')
        block = f['body'] or f['assertion']
        where = f' (error at {f["error_at"]})' if f.get('error_at') else ''
        f['evidence'] = f'### {f["name"]}{where}\n' + _window(block, head=700, tail=900)
        out.append({k: v for k, v in f.items() if k != 'body'})
    return out


def per_test_failures(check_name: str, argv, returncode: int, output: str, *, acceptance_ids, known: set,
                      prefix: str) -> list[AcceptanceFailure]:
    """The failures of one failing verify command. Each failing test names its own acceptance criterion by its name
    (`test_a3_...` -> A3): only those criteria are failed, each with the assertion text and the evidence of ITS tests.
    A failing test that names no criterion of this check, or a count that does not match pytest's own summary, keeps the
    old behaviour (every criterion of the check failed) and says so in the evidence, loudly."""
    base = verify_failure_message(check_name, argv, returncode, prefix)
    pointer = _pointer(output, known)
    ids = list(acceptance_ids)
    tests = failing_tests(output, known) if any(str(w).rsplit('/', 1)[-1] in ('pytest', 'py.test') for w in (argv or ())) else []

    def whole(note: str) -> list[AcceptanceFailure]:
        evidence = _window(output)
        if tests:
            evidence = '\n'.join(t['evidence'] for t in tests[:MAX_TESTS_IN_EVIDENCE])[:MAX_EVIDENCE_CHARS]
        if note:
            evidence = f'[{note}]\n' + evidence
        return [AcceptanceFailure(a, base + (f' at {pointer}' if pointer else ''), evidence) for a in ids]

    if not tests:
        return whole('')
    # pytest's own count: "N failed" and "N error(s)" of its final summary line (the whole output when it has none)
    last = [ln for ln in (output or '').splitlines() if _SUMMARY_TIME.search(ln) and _SUMMARY_WORD.search(ln)]
    scope = last[-1] if last else (output or '')
    nf, ne = _FAILED_COUNT.findall(scope), (_ERROR_COUNT.findall(last[-1]) if last else [])
    counted = (int(nf[-1]) if nf else 0) + (int(ne[-1]) if ne else 0)
    if (nf or ne) and counted != len(tests):
        what = (f'{nf[-1]} tests failed' if nf else '') + (' and ' if nf and ne else '') + \
               (f'{ne[-1]} errored' if ne else '')
        return whole(f'{what} but {len(tests)} could be read: every criterion of this check is marked failed')
    wanted = {a.upper(): a for a in ids}
    mapped: dict[str, list[dict]] = {}
    unmapped = []
    for t in tests:
        m = _ACCEPTANCE_TEST.search(t['name'])
        aid = wanted.get(f'A{int(m.group(1))}') if m else None
        if aid is None:
            unmapped.append(t['name'])
        else:
            mapped.setdefault(aid, []).append(t)
    if unmapped:
        return whole('failing test(s) that name no acceptance criterion of this check, so every criterion of it is '
                     'marked failed: ' + ', '.join(unmapped[:8]))
    out = []
    for aid in ids:
        if aid not in mapped:
            continue
        group = mapped[aid]
        where = next((t['pointer'] for t in group if t['pointer']), '') or pointer
        names = ', '.join(t['name'] for t in group[:MAX_TESTS_IN_EVIDENCE])
        asserts = ' ; '.join(f"{t['name']}: {t['assertion']}" for t in group[:MAX_TESTS_IN_EVIDENCE] if t['assertion'])
        out.append(AcceptanceFailure(
            aid, (base + (f' at {where}' if where else '') + f' [{names}]'[:200]
                  + (f' -- {asserts}' if asserts else ''))[:900],
            '\n'.join(t['evidence'] for t in group[:MAX_TESTS_IN_EVIDENCE])[:MAX_EVIDENCE_CHARS]))
    return out


NO_TESTS_COLLECTED_MESSAGE = "no tests were collected \u2014 the test file is not in pytest's default patterns"


def verify_failure_message(name: str, argv, returncode: int, prefix: str = 'verification failed') -> str:
    """bld_99ea49dfc6c843aabc90bb8cccbcc1d7 (2026-11-01): pytest exits 5 when it collected nothing ("no tests ran").
    That is not a failing test, and "verification failed: unit tests" sent three paid repairs after test logic that
    never ran; the message says what happened instead. Any other non-zero exit keeps the existing message."""
    # The prefix "<prefix>: <name>" is kept (founder 2026-11-02 01:18) so failure_type() still yields the same
    # taxonomy key (verification_failed / remote_verification_failed); the explanation follows it.
    if int(returncode) == 5 and any(str(w).rsplit('/', 1)[-1] == 'pytest' for w in (argv or ())):
        return f'{prefix}: {name} \u2014 {NO_TESTS_COLLECTED_MESSAGE}'
    return f'{prefix}: {name}'


NO_TEST_EXECUTED_MESSAGE = 'no test executed (every collected test was skipped); skipped is not a pass'
_PYTEST_COUNT = re.compile(r'(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected)\b')
_PYTEST_SUMMARY = re.compile(r'\b\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected)\b.* in \d+(?:\.\d+)?s\b')
_UNITTEST_RAN = re.compile(r'^Ran (\d+) tests? in ', re.M)


def executed_tests(argv, output: str) -> int | None:
    """Audit 2026-11-02 finding 2: pytest exits 0 when every test is SKIPPED, so the exit code alone turned "nothing ran"
    into PASS. This reads the runner's own summary and returns how many tests executed (passed + failed + errors +
    xfailed + xpassed). None when the command is not pytest/unittest or no summary is found -- unknown, never zero."""
    words = [str(w).rsplit('/', 1)[-1] for w in (argv or ())]
    text = output or ''
    if 'pytest' in words or 'py.test' in words:
        lines = [l for l in text.splitlines() if _PYTEST_SUMMARY.search(l)]
        if not lines:
            return None
        counts = {}
        for n, kind in _PYTEST_COUNT.findall(lines[-1]):
            counts['errors' if kind == 'error' else kind] = int(n)
        return sum(counts.get(k, 0) for k in ('passed', 'failed', 'errors', 'xfailed', 'xpassed'))
    if 'unittest' in words:
        ran = _UNITTEST_RAN.findall(text)
        if not ran:
            return None
        tail = text[text.rfind('Ran '):]
        skipped = re.search(r'skipped=(\d+)', tail)
        return max(0, int(ran[-1]) - (int(skipped.group(1)) if skipped else 0))
    return None


def _is_fake_verification(argv: tuple[str, ...]) -> bool:
    """A verify command that cannot fail is not evidence (audit 2026-10-10:
    the remote runner, used in production, did not apply this check)."""
    argv = tuple(str(a) for a in argv)
    if not argv or argv[0] in ('true', ':') or any(token == 'echo' for token in argv):
        return True
    if argv[0] in ('exit',) and argv[1:] in ((), ('0',)):
        return True
    if argv[0] in ('sh', 'bash') and len(argv) >= 3 and argv[1] == '-c':
        script = argv[2].strip()
        return script in _NOOP or script.startswith('echo ') or script.startswith('exit 0')
    if argv[0].startswith('python') and len(argv) >= 3 and argv[1] == '-c':
        code = argv[2]
        return not any(word in code for word in ('import', 'assert', 'pytest', 'unittest', 'raise', 'exit('))
    return False

class SandboxRepositoryExecutor:
    def __init__(
        self,
        *,
        limits: SandboxLimits,
        runner: Callable = run_sandbox,
        build_id_factory: Callable[[], str] | None = None,
    ):
        self.limits = limits
        self.runner = runner
        self.build_id_factory = build_id_factory or (lambda: 'autonomous-check')

    def execute(self, *, repository: dict[str, str], spec: ProductSpec) -> ExecutionReport:
        valid_acceptance = {a.id for a in spec.acceptance}
        try:
            manifest = ProjectManifest.from_repository(repository)
            unknown = sorted({x for c in manifest.verify for x in c.acceptance_ids} - valid_acceptance)
            if unknown:
                raise ValueError('verification references unknown acceptance id: ' + ', '.join(unknown[:10]))
        except ValueError as exc:
            return invalid_manifest_report(exc, spec)
        failures = []
        executed: int | None = None     # tests that actually ran (audit finding 2)
        logs = []
        with tempfile.TemporaryDirectory(prefix='omni-repo-') as td, \
             tempfile.TemporaryDirectory(prefix='omni-out-') as out:
            root = Path(td)
            _materialize_repository(root, repository)
            # M4.9: real, previously-undiscovered bug. `tempfile.
            # TemporaryDirectory()` always creates its directory mode 0700
            # (owner-only), regardless of umask -- that's fine for a
            # same-uid caller, but `root`/`out` are then bind-mounted into
            # the sandbox container, which runs as an UNPRIVILEGED,
            # different uid (SandboxLimits.user, 10001:10001 in production)
            # per the least-privilege posture item 8 requires. A non-owner
            # uid cannot even traverse into a 0700 directory, so every
            # sandboxed process failed before it could do anything real --
            # observed for real as pytest's own config-discovery raising
            # `PermissionError: [Errno 13] Permission denied:
            # '/workspace/pytest.ini'` while just trying to `stat()` a path
            # inside the read-only bind mount (see PATCH_APPLICATION_REPORT.md's
            # M4.9 section for the full traceback). This was never caught
            # before M4.9 because every earlier real-sandbox attempt in this
            # codebase's history failed earlier still, on the also-real
            # `--mount ...,rw` command-line parse error (task #47) -- so no
            # container had ever actually started and tried to read a real
            # bind-mounted repository until now. Fix: widen `root`/`out` to
            # world-readable+traversable (0755) after materializing content
            # -- `out` additionally needs world-writable (0777) since the
            # sandboxed uid must be able to write real artifacts into it
            # (OMNI_OUTPUT_DIR). Nested directories _materialize_repository
            # creates are unaffected (`Path.mkdir()` already follows umask,
            # not tempfile's hardcoded 0700 -- confirmed 0755 by default in
            # this environment) and files stay 0644 (world-readable), so
            # only these two top-level mount roots needed the explicit fix.
            os.chmod(root, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)  # 0755
            os.chmod(out, stat.S_IRWXU | stat.S_IRWXG | stat.S_IRWXO)  # 0777
            counter = 0
            for command in manifest.build:
                counter += 1
                result = self.runner(
                    source_dir=root,
                    build_id=f'{self.build_id_factory()}-b{counter}',
                    limits=self.limits,
                    command=list(command),
                    output_dir=out,
                )
                logs.append(result.stdout)
                logs.append(result.stderr)
                if result.returncode != 0:
                    output = (result.stdout or '') + '\n' + (result.stderr or '')
                    p = _pointer(output, set(repository))
                    return ExecutionReport(
                        False,
                        tuple(
                            # 'failed: at …' -- the colon keeps the taxonomy key build_command_failed
                            AcceptanceFailure(a.id, 'build command failed' + (f': at {p}' if p else ''), _window(output))
                            for a in spec.acceptance
                        ),
                        '\n'.join(logs)[-10000:],
                    )

            for check in manifest.verify:
                unknown = [x for x in check.acceptance_ids if x not in valid_acceptance]
                if unknown:
                    raise ValueError('verification references unknown acceptance ids: ' + ','.join(unknown))

                if _is_fake_verification(check.argv):
                    # Never trust a no-op as evidence of a pass. Fail every
                    # acceptance id this check claimed to cover, and do not
                    # spend a sandbox run on it.
                    for aid in check.acceptance_ids:
                        failures.append(
                            AcceptanceFailure(
                                aid,
                                f'verification failed: {check.name}',
                                '[FATAL] Fake verification command detected. You must write an '
                                'executable test framework (pytest, jest, etc).',
                            )
                        )
                    continue

                counter += 1
                result = self.runner(
                    source_dir=root,
                    build_id=f'{self.build_id_factory()}-t{counter}',
                    limits=self.limits,
                    command=list(check.argv),
                    output_dir=out,
                )
                logs.append(result.stdout)
                logs.append(result.stderr)
                ran = executed_tests(check.argv, (result.stdout or '') + '\n' + (result.stderr or ''))
                if ran is not None:
                    executed = (executed or 0) + ran
                if result.returncode == 0 and ran == 0:
                    # Audit 2026-11-02 finding 2: exit 0 with every test skipped is not evidence (same taxonomy prefix).
                    for aid in check.acceptance_ids:
                        failures.append(AcceptanceFailure(
                            aid, f'verification failed: {check.name} \u2014 {NO_TEST_EXECUTED_MESSAGE}',
                            _window((result.stdout or '') + '\n' + (result.stderr or ''))))
                    continue
                if result.returncode != 0:
                    output = (result.stdout or '') + '\n' + (result.stderr or '')
                    failures.extend(per_test_failures(check.name, check.argv, result.returncode, output,
                                                      acceptance_ids=check.acceptance_ids, known=set(repository),
                                                      prefix='verification failed'))
        failures.extend(uncovered_acceptance_failures(manifest, spec))
        return ExecutionReport(
            passed=not failures,
            failures=tuple(failures),
            build_log='\n'.join(logs)[-10000:],
            tests_executed=executed,
        )
