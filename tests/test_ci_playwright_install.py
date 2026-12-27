"""browser-tests must not be skipped because the Chromium install hung (2026-10-27, runs 40538006896 and
40556234795): the browser cache is keyed by the pinned Playwright version, each attempt is bounded and retried,
and repeated failure fails the job."""
import os
import pathlib
import re
import signal
import subprocess
import tempfile
import time
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'ci_install_chromium.sh'


class PlaywrightInstallTests(unittest.TestCase):
    def setUp(self):
        wf = yaml.safe_load((ROOT / '.github/workflows/v24-ci.yml').read_text())
        self.job = wf['jobs']['browser-tests']
        self.steps = self.job['steps']

    def step(self, pred):
        return next(s for s in self.steps if pred(s))

    def test_browser_cache_is_keyed_by_the_pinned_playwright_version(self):
        npm = self.step(lambda s: 'npm install' in s.get('run', ''))
        version = re.search(r'playwright@([\d.]+)', npm['run']).group(1)
        cache = self.step(lambda s: str(s.get('uses', '')).startswith('actions/cache@'))
        self.assertEqual(cache['with']['path'], '~/.cache/ms-playwright')
        self.assertIn(version, cache['with']['key'])
        self.assertLess(self.steps.index(cache), self.steps.index(self.step(lambda s: 'playwright install' in s.get('run', ''))))

    def test_the_browser_tests_fit_the_job_after_the_install(self):
        inst = self.step(lambda s: 'playwright install' in s.get('run', ''))
        self.assertLessEqual(inst['timeout-minutes'] + 6, self.job['timeout-minutes'])

    def test_browser_tests_still_run_after_install(self):
        runs = [s.get('run', '') for s in self.steps]
        self.assertIn('node tests/customer_flow_browser.cjs', runs)
        self.assertIn('node tests/approval_one_truth_browser.cjs', runs)     # chat and panel: one approval state


def install_steps():
    """(workflow, job, job definition, step) of every step whose commands install a Playwright browser. deploy-worker.yml is frozen."""
    for path in sorted((ROOT / '.github/workflows').glob('*.yml')):
        if path.name == 'deploy-worker.yml':
            continue
        for name, job in (yaml.safe_load(path.read_text(encoding='utf-8')).get('jobs') or {}).items():
            for step in job.get('steps', []):
                lines = [ln.strip() for ln in str(step.get('run', '')).replace('\\\n', ' ').splitlines()]
                if any(re.search(r'playwright\s+install', ln) and not ln.startswith('#') for ln in lines):
                    yield path.name, name, job, step


class EveryInstallUsesTheOneScript(unittest.TestCase):
    CALL = re.compile(r'bash scripts/ci_install_chromium\.sh (\d+) "[^"]+" (?:npx|python -m) playwright install --with-deps chromium')

    def test_every_install_is_the_last_command_of_its_step_and_goes_through_the_script(self):
        seen = 0
        for path, name, _, step in install_steps():
            seen += 1
            with self.subTest(workflow=path, job=name):
                last = step['run'].strip().splitlines()[-1].strip()
                self.assertIsNotNone(self.CALL.fullmatch(last), last)     # the last command: its status is the step's status
                self.assertEqual(step['run'].count('playwright install'), 1)
                self.assertNotIn('continue-on-error', step)
        self.assertGreaterEqual(seen, 27)

    def test_three_attempts_fit_the_step_and_the_step_fits_the_job(self):
        for path, name, job, step in install_steps():
            with self.subTest(workflow=path, job=name):
                per_try = int(self.CALL.search(step['run']).group(1))
                limit = step.get('timeout-minutes', job['timeout-minutes'])
                self.assertLessEqual(per_try * 3 + 50, limit * 60)
                self.assertLessEqual(limit, job['timeout-minutes'])


# What the stalled install looked like: a parent the timeout ended, and a child in a session of its own that kept the lock.
STALLED = """#!/usr/bin/env bash
echo run >> "$T/runs"
[ "$(wc -l < "$T/runs")" -gt "${STALLS:-1}" ] && { flock -n "$T/lock" true && echo free >> "$T/lock_seen" || echo held >> "$T/lock_seen"; exit 0; }
setsid bash -c '%s exec 9> "$T/lock"; flock 9; echo $$ > "$T/holder"; while :; do sleep 0.2 9>&-; done' &
%s
"""


class AStalledAttemptDoesNotLockOutTheRetries(unittest.TestCase):
    """#449 (run 44259745208) and, on 2026-12-25, rtl-verify of #949 and #951 (jobs 159881962422, 159849229320): attempt 1 passed its bound
    on a stalled apt mirror, its apt-get lived on and held /var/lib/dpkg/lock-frontend, and attempts 2 and 3 waited for that lock until
    their own bounds. The real script runs here with a real lock and real processes. Two stand-ins: `sudo` notes each call, sends the apt
    settings to a file and runs the rest without root; `dpkg` notes each call and answers --audit from a file."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = pathlib.Path(d.name)
        (self.dir / 'bin').mkdir()      # apart from the notes: a script must never append to itself
        self.write('bin/sudo', """#!/usr/bin/env bash
echo "$*" >> "$T/calls"
case "$1" in tee) cat > "$T/apt.conf";; kill) [ -n "${NO_KILL:-}" ] || exec "$@";; *) exec "$@";; esac
""")
        self.write('bin/dpkg', """#!/bin/bash
case "$1" in
  --audit) cat "$T/audit" 2>/dev/null; exit 0;;
  --configure) echo configure >> "$T/dpkg_calls";;
  --unpack) sleep "$2"; echo unpacked >> "$T/dpkg_calls";;
esac
""")
        self.addCleanup(self.end_what_is_left)

    def end_what_is_left(self):
        for pid in self.lines('holder') + self.lines('parent'):
            try:
                os.kill(int(pid), signal.SIGKILL)
            except ProcessLookupError:
                pass

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding='utf-8')
        (self.dir / name).chmod(0o755)

    def run_script(self, *args, **env):
        started = time.monotonic()
        with open(self.dir / 'out', 'w+', encoding='utf-8') as out:      # a file: a process that outlives the script must not hold a pipe open
            r = subprocess.run(['bash', str(SCRIPT), *args], stdout=out, stderr=subprocess.STDOUT, timeout=90,
                               env={**os.environ, 'PATH': f'{self.dir}/bin:{os.environ["PATH"]}', 'T': str(self.dir), 'CI_INSTALL_PAUSE': '0', **env})
            out.seek(0)
            r.stdout = out.read()
        r.seconds = time.monotonic() - started
        return r

    def stalled(self, bound, then='echo $$ > "$T/parent"; wait', child='', **env):
        self.write('install', STALLED % (child, then))
        return self.run_script(bound, 'the tests cannot run', str(self.dir / 'install'), **env)

    def lines(self, name):
        return (self.dir / name).read_text().split('\n')[:-1] if (self.dir / name).exists() else []

    def test_the_retry_after_a_stall_finds_the_lock_free(self):
        r = self.stalled('2')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('attempt 1 passed its 2 s bound', r.stdout)
        self.assertIn('ok on attempt 2', r.stdout)
        self.assertEqual(self.lines('lock_seen'), ['free'])
        self.assertTrue(any(c.startswith('kill -s TERM ') for c in self.lines('calls')))     # apt-get is root's process on a runner

    def test_a_child_that_ignores_term_is_killed(self):
        r = self.stalled('2', child='trap "" TERM;')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.lines('lock_seen'), ['free'])

    def test_a_child_left_by_an_install_that_failed_is_ended_too(self):
        r = self.stalled('30', then='sleep 2; exit 7')
        self.assertIn('attempt 1 exited 7', r.stdout)
        self.assertEqual((r.returncode, self.lines('lock_seen')), (0, ['free']), r.stdout)

    def test_a_process_that_cannot_be_ended_stops_the_step_loudly(self):
        r = self.stalled('1', NO_KILL='1')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('a process it left could not be ended; the tests cannot run', r.stdout)
        self.assertEqual(len(self.lines('runs')), 1)      # no retry against a lock that is still held

    def test_three_stalls_fail_loudly_inside_the_time_the_step_leaves(self):
        r = self.stalled('1', child='trap "" TERM;', STALLS='9')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(len(self.lines('runs')), 3)
        self.assertIn('::error title=playwright install::failed 3 times; the tests cannot run', r.stdout)
        self.assertLess(r.seconds, 3 * 1 + 50)
        self.assertEqual(subprocess.run(['flock', '-n', str(self.dir / 'lock'), 'true']).returncode, 0)   # nothing is left behind

    def test_a_dpkg_that_is_unpacking_when_the_bound_passes_may_finish(self):
        r = self.run_script('1', 'the tests cannot run', 'bash', '-c', 'echo run >> "$T/runs"; dpkg --unpack 4; true')
        self.assertEqual((r.returncode, len(self.lines('runs')), self.lines('dpkg_calls')), (0, 1, ['unpacked']), r.stdout)

    def test_an_install_that_fails_is_tried_three_times_and_is_not_a_success(self):
        r = self.run_script('9', 'the tests cannot run', 'bash', '-c', 'echo run >> "$T/runs"; exit 7')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(len(self.lines('runs')), 3)
        self.assertIn('attempt 3 exited 7', r.stdout)
        self.assertEqual(self.lines('dpkg_calls'), ['configure'] * 2)     # an unfinished dpkg is finished before EVERY retry

    def test_an_install_that_leaves_a_broken_package_is_not_a_success(self):
        r = self.run_script('9', 'the tests cannot run', 'bash', '-c', 'echo run >> "$T/runs"; echo "libx must be reinstalled" > "$T/audit"')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('attempt 1 left a broken package', r.stdout)
        self.assertIn('libx must be reinstalled', r.stdout)

    def test_a_package_that_was_broken_before_does_not_fail_the_install(self):
        (self.dir / 'audit').write_text('old trouble of the image\n')
        r = self.run_script('9', 'the tests cannot run', 'bash', '-c', 'echo run >> "$T/runs"')
        self.assertEqual((r.returncode, len(self.lines('runs'))), (0, 1), r.stdout)

    def test_a_package_that_was_broken_before_and_is_repaired_does_not_fail_the_install(self):
        (self.dir / 'audit').write_text('old trouble of the image\n')
        r = self.run_script('9', 'the tests cannot run', 'bash', '-c', 'echo run >> "$T/runs"; : > "$T/audit"')
        self.assertEqual((r.returncode, len(self.lines('runs'))), (0, 1), r.stdout)

    def test_new_trouble_beside_the_old_is_not_a_success(self):
        (self.dir / 'audit').write_text('old trouble of the image\n')
        r = self.run_script('9', 'the tests cannot run', 'bash', '-c', 'echo "libx must be reinstalled" >> "$T/audit"')
        self.assertIn('attempt 1 left a broken package', r.stdout)

    def test_apt_waits_for_a_lock_of_others_inside_one_attempt_and_drops_a_silent_connection(self):
        self.run_script('100', 'the tests cannot run', 'true')
        conf = (self.dir / 'apt.conf').read_text()
        self.assertIn('DPkg::Lock::Timeout "90";', conf)     # below the 100 s bound: apt names the lock itself
        self.assertIn('Acquire::http::Timeout "20";', conf)
        self.assertIn('Acquire::Retries "3";', conf)
        self.assertIn('tee /etc/apt/apt.conf.d/90-ci-install', self.lines('calls'))

    def test_wrong_arguments_are_an_error(self):
        for args in ((), ('160', 'x'), ('0', 'x', 'true'), ('abc', 'x', 'true')):
            with self.subTest(args=args):
                self.assertEqual(self.run_script(*args).returncode, 2)


if __name__ == '__main__':
    unittest.main()
