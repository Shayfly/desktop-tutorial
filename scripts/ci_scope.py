"""Skip expensive CI only for an explicitly documentation-only diff."""
from pathlib import PurePosixPath
import os
import subprocess
import sys


def needs_heavy(files):
    if not files:
        return True
    for name in files:
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or '\\' in name:
            return True
        # Workflow metadata, executable examples and unknown files fail closed.
        documentation = path.suffix == '.md' and (
            len(path.parts) == 1 or path.parts[0] == 'docs'
        )
        if not documentation:
            return True
    return False


def gate_passes(scope_result, heavy, test_result):
    return scope_result == 'success' and (
        (heavy == 'true' and test_result == 'success')
        or (heavy == 'false' and test_result == 'skipped')
    )


def job_gate_passes(scope_result, heavy, test_result, test_heavy, ran):
    """The gate of a job that classifies the diff itself (`browser-tests`, 2026-12-26): it is never skipped, it ends `success` with
    nothing run on a documentation-only diff. So its own answer must equal the one of `changes`, and `ran` (written by its last
    step) says whether the tests ran."""
    return scope_result == 'success' and test_result == 'success' and (
        (heavy == 'true' and test_heavy == 'true' and ran == 'true')
        or (heavy == 'false' and test_heavy == 'false' and not ran)
    )


def main():
    if sys.argv[1:] not in ([], ['--verify-gate']):
        raise SystemExit(f'unknown arguments: {sys.argv[1:]}')          # not a classification that ends 0: a gate would read it as a pass
    # One command for both gates: a pull request behind main runs main's workflow with the script of its own head, and an older script
    # answers a command it does not know by classifying, exit 0. With this one it still refuses a failed, cancelled or skipped job.
    if sys.argv[1:] == ['--verify-gate'] and 'TEST_HEAVY' in os.environ:
        env = os.environ.get
        passed = job_gate_passes(env('SCOPE_RESULT'), env('HEAVY'), env('TEST_RESULT'), env('TEST_HEAVY'), env('TEST_RAN'))
        print(f"Heavy-check gate passed={passed} (tests ran: {env('TEST_RAN') or 'no'}; changes says heavy={env('HEAVY')}, "
              f"the job says heavy={env('TEST_HEAVY')}, result {env('TEST_RESULT')})")
        raise SystemExit(0 if passed else 1)
    if sys.argv[1:] == ['--verify-gate']:
        passed = gate_passes(
            os.environ.get('SCOPE_RESULT'), os.environ.get('HEAVY'),
            os.environ.get('TEST_RESULT'),
        )
        print(f'Heavy-check gate passed={passed}')
        raise SystemExit(0 if passed else 1)
    base = os.environ.get('CI_BASE_SHA', '')
    head = os.environ.get('CI_HEAD_SHA', 'HEAD')
    heavy = True
    if base and base != '0' * 40 and os.environ.get('CI_EVENT') != 'workflow_dispatch':
        try:
            # No rename detection: code renamed into docs must include both paths.
            result = subprocess.run(
                ['git', 'diff', '--no-renames', '--name-only', '-z', base, head, '--'],
                check=True, capture_output=True,
            )
            files = result.stdout.decode('utf-8', errors='strict').rstrip('\0').split('\0')
            heavy = needs_heavy(files)
        except (OSError, subprocess.CalledProcessError, UnicodeError):
            print('::warning::Changed-file detection unavailable; running heavy checks')
    output = f'heavy={str(heavy).lower()}\n'
    print(output, end='')
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as handle:
        handle.write(output)


if __name__ == '__main__':
    main()
