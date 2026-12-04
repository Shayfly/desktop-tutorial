"""The kill gate of postdeploy-checks.yml (stage=crash) refuses the kill when the guard says no (follow-up of #657, S3).

The drill's step is a shell script. This runs that script, taken from the workflow file itself, with a fake `docker` and
`sleep` first on PATH: the fake logs every call and answers by the stage name given to `python -m omni_prod.postdeploy_checks`.
Nothing is killed, nothing is started. What is proved: when `crash-create` or `crash-guard` fails, no `docker kill` and no
`recover_now` call happens and the step exits 1; when both pass, the kill happens, after the guard. The guard's own
verdicts (customer build, modification, drill build not running) are in test_postdeploy_crash_drill_safety.py.
Mutations: tests/negative_controls/crash_gate_workflow.json.
"""
from __future__ import annotations

import os
import pathlib
import stat
import subprocess

import yaml

WORKFLOW = pathlib.Path(__file__).resolve().parent.parent / '.github' / 'workflows' / 'postdeploy-checks.yml'
FAKE_DOCKER = r'''#!/bin/bash
echo "docker $*" >> "$FAKE_LOG"
case "$*" in
  *"postdeploy_checks crash-create"*) echo "::notice title=fake::create"; [ "$FAKE_FAIL" = "crash-create" ] && exit 1 ;;
  *"postdeploy_checks crash-guard"*)  echo "::notice title=fake::guard";  [ "$FAKE_FAIL" = "crash-guard" ] && exit 1 ;;
  *"postdeploy_checks crash-verify"*) echo "::notice title=fake::verify" ;;
  *"compose ps -q worker"*) echo cid123 ;;
esac
exit 0
'''


def crash_script() -> str:
    steps = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))['jobs']
    for job in steps.values():
        for step in job.get('steps', []):
            if step.get('if') == "inputs.stage == 'crash'":
                return step['run']
    raise AssertionError('no step with if: inputs.stage == crash')


def run_gate(tmp_path, fail: str) -> tuple[int, list[str]]:
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    for name, body in (('docker', FAKE_DOCKER), ('sleep', '#!/bin/bash\nexit 0\n')):
        f = bindir / name
        f.write_text(body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / 'calls.log'
    log.write_text('')
    script = tmp_path / 'step.sh'
    script.write_text(crash_script())
    env = {**os.environ, 'PATH': f'{bindir}:{os.environ["PATH"]}', 'FAKE_LOG': str(log), 'FAKE_FAIL': fail,
           'RUNNER_TEMP': str(tmp_path), 'IMG': 'img', 'QA_ENV': '', 'CRASH_AT': 'round'}
    done = subprocess.run(['bash', str(script)], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    return done.returncode, log.read_text().splitlines()


def killed(calls):
    return [c for c in calls if c.startswith('docker kill')]


def test_the_guard_failing_means_no_kill_and_a_failing_step(tmp_path):
    rc, calls = run_gate(tmp_path, 'crash-guard')
    assert rc == 1, calls
    assert any('crash-guard' in c for c in calls)
    assert killed(calls) == [] and not any('recover_now' in c for c in calls) and not any('crash-verify' in c for c in calls)


def test_the_build_not_reaching_the_kill_point_means_no_kill(tmp_path):
    rc, calls = run_gate(tmp_path, 'crash-create')
    assert rc == 1, calls
    assert killed(calls) == [] and not any('crash-guard' in c for c in calls)


def test_when_the_guard_passes_the_kill_comes_after_it(tmp_path):
    rc, calls = run_gate(tmp_path, '')
    assert rc == 0, calls
    guard = [i for i, c in enumerate(calls) if 'crash-guard' in c]
    kill = [i for i, c in enumerate(calls) if c.startswith('docker kill')]
    assert len(guard) == 1 and len(kill) == 1 and guard[0] < kill[0], calls
    assert any('crash-verify' in c for c in calls[kill[0]:])
