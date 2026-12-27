"""--deep without root (2026-12-20, deep run 50661846808: "sudo: a password is required").

The runner user has no passwordless sudo. The docker part of the deep set needs no root and must still run; the three
root-only steps (journalctl, apt-get clean, the /var/log find) are skipped, each named in a ::warning annotation, and
the script exits 0. The skip is the signal, never silent. The script runs against a fake `id`, a fake `sudo` and
recording fakes of every command it can run, so nothing on this machine is touched."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "worker_disk_cleanup.sh"
RECORDED = ("docker", "journalctl", "apt-get", "find", "df", "du")
IGNORED = ("df ", "du ", "docker system df")
ROOT_ONLY = [
    "journalctl --vacuum-time=3d",
    "apt-get clean",
    "find /var/log -xdev -type f \\( -name \\*.gz -o -name \\*.\\[0-9\\] -o -name \\*.old \\) -mtime +7 -print -delete",
]


def run_script(*args, uid, sudo_mode, fail=""):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bindir, home, log = tmp / "bin", tmp / "home", tmp / "calls.log"
        (home / "actions-runner" / "_diag").mkdir(parents=True)
        bindir.mkdir()
        for name in RECORDED:
            f = bindir / name
            f.write_text('#!/bin/bash\nprintf "%s" "$(basename "$0")" >> "$CALLS"\n'
                         'for a in "$@"; do printf " %q" "$a" >> "$CALLS"; done\necho >> "$CALLS"\n'
                         # FAIL_ON: "<command> <args>" prefix of the one call that exits 1 (a command that really failed)
                         'if [ -n "$FAIL_ON" ] && [[ "$(basename "$0") $*" == "$FAIL_ON"* ]]; then\n'
                         '  echo "fake $(basename "$0"): failing as told" >&2\n  exit 1\nfi\n')
            f.chmod(0o755)
        (bindir / "id").write_text('#!/bin/bash\necho "$FAKE_UID"\n')
        (bindir / "sudo").write_text(
            '#!/bin/bash\n'
            'if [ "$SUDO_MODE" = denied ]; then\n'
            '  echo "sudo: a password is required" >&2\n'
            '  echo "sudo $*" >> "$CALLS"\n'
            '  exit 1\n'
            'fi\n'
            'if [ "$2" = true ]; then echo "sudo $*" >> "$CALLS"; fi\n'
            'shift\nexec "$@"\n')
        for name in ("id", "sudo"):
            (bindir / name).chmod(0o755)
        env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(home), "CALLS": str(log),
               "FAKE_UID": uid, "SUDO_MODE": sudo_mode, "FAIL_ON": fail}
        done = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return done, calls


def after_the_safe_set(calls):
    """The acting calls from the deep set's first command on (the four safe-set commands come first)."""
    acting = [c for c in calls if not c.startswith(IGNORED)]
    return acting[acting.index("docker builder prune -f --all"):]


class DeepWithoutRoot(unittest.TestCase):
    def test_root_runs_the_root_steps_without_asking_sudo(self):
        done, calls = run_script("--deep", uid="0", sudo_mode="denied")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(after_the_safe_set(calls), ["docker builder prune -f --all", *ROOT_ONLY])
        self.assertNotIn("::warning", done.stdout)

    def test_passwordless_sudo_probes_once_then_runs_the_root_steps(self):
        done, calls = run_script("--deep", uid="1000", sudo_mode="ok")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(after_the_safe_set(calls), ["docker builder prune -f --all", "sudo -n true", *ROOT_ONLY])
        self.assertNotIn("::warning", done.stdout)

    def test_no_sudo_skips_exactly_the_three_root_steps_loudly_and_exits_0(self):
        done, calls = run_script("--deep", uid="1000", sudo_mode="denied")
        self.assertEqual(done.returncode, 0, done.stderr)
        # the docker prune still ran, the root steps did not, and sudo was asked once, without a prompt (-n)
        self.assertEqual(after_the_safe_set(calls), ["docker builder prune -f --all", "sudo -n true"])
        warnings = [ln for ln in done.stdout.splitlines() if ln.startswith("::warning title=worker-disk-cleanup::")]
        self.assertEqual(len(warnings), 3, done.stdout)
        for step in ("journalctl vacuum", "apt-get cache clean", "find /var/log"):
            self.assertEqual(sum(step in w for w in warnings), 1, step)
        for w in warnings:
            self.assertIn("no passwordless sudo", w)
        # the report runs before and after: an early exit 0 after the warnings would leave one
        self.assertEqual(sum(1 for c in calls if c.startswith("docker system df")), 2, calls)

    def test_a_failed_docker_prune_fails_the_run_and_prints_no_skip_warning(self):
        # A real failure is not a skip: set -e must still stop the script (a stray `set +e` made this pass before).
        for uid, sudo_mode in (("0", "ok"), ("1000", "denied")):
            with self.subTest(uid=uid, sudo=sudo_mode):
                done, calls = run_script("--deep", uid=uid, sudo_mode=sudo_mode, fail="docker builder prune -f --all")
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertNotIn("::warning", done.stdout)
                self.assertEqual(sum(1 for c in calls if c.startswith("docker system df")), 1, calls)  # no 'after' report

    def test_a_root_step_that_fails_after_the_sudo_probe_passed_fails_the_run(self):
        # Partial sudo: `sudo -n true` is allowed, journalctl is refused. That is a failure, not a skip.
        done, calls = run_script("--deep", uid="1000", sudo_mode="ok", fail="journalctl")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("::warning", done.stdout)
        self.assertEqual(after_the_safe_set(calls), ["docker builder prune -f --all", "sudo -n true", "journalctl --vacuum-time=3d"])

    def test_the_safe_run_never_asks_for_root(self):
        done, calls = run_script(uid="1000", sudo_mode="denied")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse([c for c in calls if c.startswith("sudo")])
        self.assertNotIn("::warning", done.stdout)


if __name__ == "__main__":
    unittest.main()
