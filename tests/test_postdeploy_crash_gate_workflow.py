"""The kill gate of postdeploy-checks.yml (stage=crash) refuses the kill when the guard says no (follow-up of #657, S3).
Follow-up of #661 (review SF1, SF2): the gate is asked again right before the kill, the kill's collateral is checked, and
a worker image older than the gate is refused before any build is paid for.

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
  *"postdeploy_checks crash-recheck"*) echo "::notice title=fake::recheck"; [ "$FAKE_FAIL" = "crash-recheck" ] && exit 1 ;;
  *"postdeploy_checks crash-collateral"*) echo "::notice title=fake::collateral"; [ "$FAKE_FAIL" = "crash-collateral" ] && exit 1 ;;
  "image inspect"*) printf '%s\n' "$FAKE_REV" ;;
  "run --rm --entrypoint sed img -n "*) printf '%b' "$FAKE_GATE" ;;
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


def run_gate(tmp_path, fail: str, gate: str = '2\n', label: str = 'HEAD') -> tuple[int, list[str], str]:
    """`gate`: what `sed` prints from the image's omni_prod/postdeploy_checks.py ('%b' escapes allowed); `label`: what the
    image's revision label says (only logged: it is not proof of the code)."""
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
           'FAKE_REV': label, 'FAKE_GATE': gate,
           'RUNNER_TEMP': str(tmp_path), 'IMG': 'img', 'QA_ENV': '', 'CRASH_AT': 'round',
           'CRASH_GATE_MIN_VERSION': crash_env()['CRASH_GATE_MIN_VERSION']}
    done = subprocess.run(['bash', str(script)], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    return done.returncode, log.read_text().splitlines(), done.stdout


def crash_env() -> dict:
    for job in yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))['jobs'].values():
        for step in job.get('steps', []):
            if step.get('if') == "inputs.stage == 'crash'":
                return step['env']
    raise AssertionError('no crash step')


def killed(calls):
    return [c for c in calls if c.startswith('docker kill')]


def test_the_guard_failing_means_no_kill_and_a_failing_step(tmp_path):
    rc, calls, _ = run_gate(tmp_path, 'crash-guard')
    assert rc == 1, calls
    assert any('crash-guard' in c for c in calls)
    assert killed(calls) == [] and not any('recover_now' in c for c in calls) and not any('crash-verify' in c for c in calls)


def test_the_build_not_reaching_the_kill_point_means_no_kill(tmp_path):
    rc, calls, _ = run_gate(tmp_path, 'crash-create')
    assert rc == 1, calls
    assert killed(calls) == [] and not any('crash-guard' in c for c in calls)


def test_when_the_guard_passes_the_kill_comes_after_it(tmp_path):
    rc, calls, _ = run_gate(tmp_path, '')
    assert rc == 0, calls
    guard = [i for i, c in enumerate(calls) if 'crash-guard' in c]
    kill = [i for i, c in enumerate(calls) if c.startswith('docker kill')]
    assert len(guard) == 1 and len(kill) == 1 and guard[0] < kill[0], calls
    assert any('crash-verify' in c for c in calls[kill[0]:])


def index(calls, needle):
    return [i for i, c in enumerate(calls) if needle in c]


def test_the_gate_is_asked_again_between_the_guard_and_the_kill(tmp_path):
    """SF1a: crash-guard, then crash-recheck, then docker kill -- the guard's answer is old by the time of the kill."""
    rc, calls, _ = run_gate(tmp_path, '')
    guard, recheck, kill = index(calls, 'crash-guard'), index(calls, 'crash-recheck'), index(calls, 'docker kill')
    assert rc == 0 and len(guard) == len(recheck) == len(kill) == 1, calls
    assert guard[0] < recheck[0] < kill[0], calls


def test_a_recheck_that_says_no_means_no_kill(tmp_path):
    rc, calls, out = run_gate(tmp_path, 'crash-recheck')
    assert rc == 1, calls
    assert index(calls, 'crash-recheck') and killed(calls) == []
    assert not any('recover_now' in c or 'crash-collateral' in c or 'crash-verify' in c for c in calls)
    assert 'NOT killed' in out


def test_collateral_is_checked_after_the_kill_and_before_the_recovery_pass(tmp_path):
    """SF1b: the collateral stage runs after docker kill and before recover_now, and its failure fails the step."""
    rc, calls, _ = run_gate(tmp_path, '')
    coll, kill, rec = index(calls, 'crash-collateral'), index(calls, 'docker kill'), index(calls, 'recover_now')
    assert len(coll) == len(kill) == len(rec) == 1 and kill[0] < coll[0] < rec[0], calls
    (tmp_path / 'again').mkdir()
    rc, calls, _ = run_gate(tmp_path / 'again', 'crash-collateral')
    assert rc == 1, calls
    assert index(calls, 'recover_now') and index(calls, 'crash-verify'), 'the recovery pass and the verdict still run'


def refused(tmp_path, gate, label='HEAD'):
    rc, calls, out = run_gate(tmp_path, '', gate=gate, label=label)
    assert rc == 1 and '::error' in out and 'Nothing was started' in out, (gate, out)
    assert not any('postdeploy_checks ' in c for c in calls) and killed(calls) == [], calls
    return out


def test_an_image_older_than_the_gate_is_refused_before_any_build(tmp_path):
    """SF2: the version read FROM THE IMAGE is below the minimum, or absent: error, exit 1, no crash-create, no kill."""
    for k, gate in enumerate(('1\n', '0\n', '')):
        d = tmp_path / str(k)
        d.mkdir()
        refused(d, gate)


def test_a_gate_version_that_is_not_one_integer_is_refused(tmp_path):
    """N1: two lines (two `CRASH_GATE_VERSION = 1` lines gave rc=0 and a kill before), a non-number, a space."""
    for k, gate in enumerate(('1\n1\n', '2\n1\n', 'x\n', '2 \n', '-2\n', '2\n2\n')):
        d = tmp_path / str(k)
        d.mkdir()
        out = refused(d, gate)
        assert 'exactly one integer' in out or 'need 2' in out


def test_the_label_is_not_the_proof(tmp_path):
    """S1: the label may name any commit (deploy_ref vs GITHUB_SHA); only the code in the image counts."""
    for k, label in enumerate(('', 'unknown', 'HEAD', 'master', 'f' * 40)):
        d = tmp_path / ('ok' + str(k))
        d.mkdir()
        rc, calls, out = run_gate(d, '', gate='2\n', label=label)
        assert rc == 0, (label, out)
        d2 = tmp_path / ('no' + str(k))
        d2.mkdir()
        refused(d2, '1\n', label=f'{k}' * 40)


def test_the_gate_is_read_from_the_image_not_the_checkout(tmp_path):
    rc, calls, _ = run_gate(tmp_path, '')
    assert any(c.startswith('docker run --rm --entrypoint sed img') and '/app/omni_prod/postdeploy_checks.py' in c for c in calls)


def test_a_newer_gate_than_the_minimum_passes(tmp_path):
    rc, calls, out = run_gate(tmp_path, '', gate='3\n')
    assert rc == 0 and 'kill gate version 3' in out, (calls, out)


def test_the_crash_stage_gets_70_minutes_and_every_other_stage_45():
    """N4/N3: waits of 44.8 min need more than 45; a step cannot outlast its job, so the job's timeout is chosen by stage."""
    job = next(iter(yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))['jobs'].values()))
    t = job['timeout-minutes']
    assert t == "${{ inputs.stage == 'crash' && 70 || 45 }}", t
