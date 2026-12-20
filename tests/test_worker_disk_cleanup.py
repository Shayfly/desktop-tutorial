"""Owner order 2026-12-20: the worker host disk filled to 100% and deploys failed; cleanup must run automatically after
every deploy. These tests parse the real workflows and the one shared script (scripts/worker_disk_cleanup.sh) and pin
what the owner approved: the safe set only, in one place, always run, never hidden."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "worker_disk_cleanup.sh"
DEPLOY = ROOT / ".github" / "workflows" / "deploy-worker.yml"
CLEANUP = ROOT / ".github" / "workflows" / "worker-disk-cleanup.yml"
CALL = "bash scripts/worker_disk_cleanup.sh"
FROZEN_STEP = "Prove the browser sandbox clicks through a product"

# Built from parts so this file itself never carries a weakening pattern.
HIDE_PATTERNS = {
    "continue-on-error": re.compile(r"continue-on-error\s*:\s*(?!false\b)\S"),
    "or-true": re.compile(r"\|\|\s*(?:/usr)?(?:/bin/)?true\b"),
    "or-colon": re.compile(r"\|\|\s*:(?=\s|;|$)"),
    "or-exit-0": re.compile(r"\|\|\s*exit\s+0\b"),
    "or-echo": re.compile(r"\|\|\s*echo\b"),
}
FORBIDDEN = {
    "image prune -a/--all": re.compile(r"image\s+prune\b[^\n]*(?:\s-[a-zA-Z]*a[a-zA-Z]*\b|\s--all\b)"),
    "volume prune": re.compile(r"volume\s+prune"),
    "system prune": re.compile(r"system\s+prune"),
    "rm -rf of docker or data": re.compile(r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f?[^\n]*(?:/var/lib/docker|/data)"),
    "any rm -rf": re.compile(r"\brm\s+-[a-zA-Z]*(?:rf|fr)\b"),
}


def code_lines(text):
    return [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def deploy_steps():
    return load(DEPLOY)["jobs"]["deploy"]["steps"]


class TheDeployCleansUpAlways(unittest.TestCase):
    def test_the_last_step_of_the_deploy_runs_the_shared_script_always(self):
        last = deploy_steps()[-1]
        self.assertEqual(str(last.get("if", "")).replace(" ", ""), "always()")
        self.assertEqual(last["run"].strip(), CALL)

    def test_it_is_after_every_other_step_and_after_the_frozen_probe(self):
        steps = deploy_steps()
        names = [s.get("name", "") for s in steps]
        self.assertEqual(sum(1 for s in steps if CALL in str(s.get("run", ""))), 2)
        self.assertIn(FROZEN_STEP, names)
        self.assertGreater(len(steps) - 1, names.index(FROZEN_STEP))
        self.assertNotIn(CALL, "\n".join(str(s.get("run", "")) for s in steps[:-1] if "Build" in s.get("name", "")))

    def test_a_safe_prune_runs_before_the_images_are_built(self):
        steps = deploy_steps()
        build = next(i for i, s in enumerate(steps) if s.get("name") == "Build images")
        before = [i for i, s in enumerate(steps) if CALL in str(s.get("run", "")) and i != len(steps) - 1]
        self.assertEqual(len(before), 1)
        self.assertLess(before[0], build)
        self.assertNotIn("--deep", steps[before[0]]["run"])

    def test_the_deploy_never_runs_the_deep_set(self):
        for s in deploy_steps():
            self.assertNotIn("--deep", str(s.get("run", "")))


class TheSafeSetOnly(unittest.TestCase):
    def test_nothing_forbidden_in_the_script_or_the_workflows(self):
        for path in (SCRIPT, DEPLOY, CLEANUP):
            text = "\n".join(code_lines(path.read_text(encoding="utf-8")))
            for name, rx in FORBIDDEN.items():
                with self.subTest(file=path.name, rule=name):
                    self.assertIsNone(rx.search(text), f"{name} in {path.name}")

    def test_no_failure_is_hidden(self):
        for path in (SCRIPT, DEPLOY, CLEANUP):
            text = "\n".join(code_lines(path.read_text(encoding="utf-8")))
            for name, rx in HIDE_PATTERNS.items():
                if path == DEPLOY:
                    # The deploy already had its own recover/alert logic; only the cleanup steps are pinned here.
                    steps = [s for s in deploy_steps() if CALL in str(s.get("run", ""))]
                    text = yaml.safe_dump(steps)
                with self.subTest(file=path.name, rule=name):
                    self.assertIsNone(rx.search(text), f"{name} in {path.name}")

    def test_the_script_has_the_safe_commands_and_guards_find(self):
        text = "\n".join(code_lines(SCRIPT.read_text(encoding="utf-8")))
        for cmd in ("docker image prune -f", 'docker container prune -f --filter "until=48h"',
                    'docker builder prune -f --filter "until=48h"', "-mtime +3 -print -delete"):
            self.assertIn(cmd, text)
        self.assertRegex(text, r'if \[ -d "\$d" \]; then\n\s+find "\$d"')
        self.assertIn("set -eu", text)

    def test_the_script_prints_before_and_after(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(text.count("report before"), 1)
        self.assertEqual(text.count("report after"), 1)
        for cmd in ("df -h /", "docker system df", "du -xh --max-depth=1 /var/lib/docker /home /var/log 2>/dev/null | sort -h | tail -15"):
            self.assertIn(cmd, text)

    def test_the_deep_set_is_behind_the_flag(self):
        text = SCRIPT.read_text(encoding="utf-8")
        deep = text.split('if [ "$deep" -eq 1 ]; then', 1)[1].split("\nfi\n", 1)[0] if 'if [ "$deep" -eq 1 ]; then' in text else ""
        for cmd in ("docker builder prune -f --all", "journalctl --vacuum-time=3d", "apt-get clean", "-mtime +7 -print -delete"):
            self.assertIn(cmd, deep)
            self.assertEqual(text.count(cmd), 1, f"{cmd} must exist only in the deep branch")
        self.assertIn("--deep) deep=1", text)
        self.assertIn("exit 2", text)  # an unknown flag is an error, not a default


SAFE = [
    "docker image prune -f",
    'docker container prune -f --filter "until=48h" --filter "label!=com.docker.compose.project"',
    'docker builder prune -f --filter "until=48h"',
    'find "$d" -type f -mtime +3 -print -delete',
]
DEEP = [
    "docker builder prune -f --all",
    "as_root journalctl --vacuum-time=3d",
    "as_root apt-get clean",
    "as_root find /var/log -xdev -type f \\( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \\) -mtime +7 -print -delete",
]
ROOT_PROBE = ["sudo -n true 2>/dev/null"]
MUTATING = re.compile(r"^(docker|as_root|sudo|find|rm|rmi|mv|dd|truncate|kill|pkill|systemctl|apt|apt-get|journalctl|xargs)\b|\$\(|`")


class TheScriptRunsExactlyTheApprovedCommands(unittest.TestCase):
    """The deny-list above is text; this is the allow-list. A new command line in the script must be added here, by a
    person, with the owner's approval (CLAUDE.md section 1: deletions are the owner's decision)."""

    def test_the_only_acting_lines_are_the_approved_ones(self):
        lines = [ln.strip() for ln in code_lines(SCRIPT.read_text(encoding="utf-8"))]
        acting = [ln for ln in lines if MUTATING.search(ln) and not ln.startswith(("as_root() {", 'if [ "$(id -u)'))]
        # as_root's own body and the report's read-only commands are not acting lines.
        acting = [ln for ln in acting if not ln.startswith(("df ", "docker system df", "du ", 'if [ "$(id'))]
        self.assertEqual(sorted(acting), sorted(SAFE + DEEP + ROOT_PROBE))

    def _run(self, *args, uid="0", sudo_mode="ok"):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bindir, home, log = tmp / "bin", tmp / "home", tmp / "calls.log"
            (home / "actions-runner" / "_diag").mkdir(parents=True)
            bindir.mkdir()
            for name in ("docker", "journalctl", "apt-get", "find", "df", "du"):
                f = bindir / name
                f.write_text('#!/bin/bash\nprintf "%s" "$(basename "$0")" >> "$CALLS"\nfor a in "$@"; do printf " %q" "$a" >> "$CALLS"; done\necho >> "$CALLS"\n')
                f.chmod(0o755)
            fake_id = bindir / "id"
            fake_id.write_text('#!/bin/bash\necho "$FAKE_UID"\n')
            fake_id.chmod(0o755)
            sudo = bindir / "sudo"
            sudo.write_text(
                '#!/bin/bash\n'
                'if [ "$SUDO_MODE" = denied ]; then\n'
                '  echo "sudo: a password is required" >&2\n'
                '  echo "sudo $*" >> "$CALLS"\n'
                '  exit 1\n'
                'fi\n'
                'if [ "$2" = true ]; then echo "sudo $*" >> "$CALLS"; fi\n'
                'shift\nexec "$@"\n')
            sudo.chmod(0o755)
            env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(home), "CALLS": str(log),
                   "FAKE_UID": uid, "SUDO_MODE": sudo_mode}
            done = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            return done, calls, str(home)

    def test_the_safe_run_calls_exactly_the_safe_argv(self):
        done, calls, home = self._run()
        self.assertEqual(done.returncode, 0, done.stderr)
        acting = [c for c in calls if not c.startswith(("df ", "du ", "docker system df"))]
        want = [
            "docker image prune -f",
            "docker container prune -f --filter until=48h --filter label\\!=com.docker.compose.project",
            "docker builder prune -f --filter until=48h",
            f"find {home}/actions-runner/_diag -type f -mtime +3 -print -delete",
        ]
        self.assertEqual(acting, want)
        self.assertEqual(sum(1 for c in calls if c.startswith("docker system df")), 2)  # before and after

    def test_the_deep_run_adds_only_the_deep_argv(self):
        done, calls, _ = self._run("--deep")
        self.assertEqual(done.returncode, 0, done.stderr)
        acting = [c for c in calls if not c.startswith(("df ", "du ", "docker system df"))][4:]
        self.assertEqual(acting, [
            "docker builder prune -f --all",
            "journalctl --vacuum-time=3d",
            "apt-get clean",
            "find /var/log -xdev -type f ( -name \\*.gz -o -name \\*.\\[0-9\\] -o -name \\*.old ) -mtime +7 -print -delete".replace("( ", "\\( ").replace(" )", " \\)"),
        ])

    DEEP_ARGV = [
        "journalctl --vacuum-time=3d",
        "apt-get clean",
        "find /var/log -xdev -type f \\( -name \\*.gz -o -name \\*.\\[0-9\\] -o -name \\*.old \\) -mtime +7 -print -delete",
    ]

    def _deep_acting(self, calls):
        return [c for c in calls if not c.startswith(("df ", "du ", "docker system df"))][4:]

    def test_root_runs_the_root_steps_without_asking_sudo(self):
        done, calls, _ = self._run("--deep", uid="0", sudo_mode="denied")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self._deep_acting(calls), ["docker builder prune -f --all", *self.DEEP_ARGV])
        self.assertNotIn("warning", done.stdout)

    def test_passwordless_sudo_probes_once_then_runs_the_root_steps(self):
        done, calls, _ = self._run("--deep", uid="1000", sudo_mode="ok")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self._deep_acting(calls), ["docker builder prune -f --all", "sudo -n true", *self.DEEP_ARGV])
        self.assertNotIn("::warning", done.stdout)

    def test_no_sudo_skips_exactly_the_three_root_steps_loudly_and_exits_0(self):
        done, calls, _ = self._run("--deep", uid="1000", sudo_mode="denied")
        self.assertEqual(done.returncode, 0, done.stderr)
        # the docker prune still ran, the root steps did not, and sudo was asked once, without a prompt (-n)
        self.assertEqual(self._deep_acting(calls), ["docker builder prune -f --all", "sudo -n true"])
        warnings = [ln for ln in done.stdout.splitlines() if ln.startswith("::warning title=worker-disk-cleanup::")]
        self.assertEqual(len(warnings), 3, done.stdout)
        for step in ("journalctl vacuum", "apt-get cache clean", "find /var/log"):
            self.assertEqual(sum(step in w for w in warnings), 1, step)
        for w in warnings:
            self.assertIn("no passwordless sudo", w)

    def test_the_safe_run_never_asks_for_root(self):
        done, calls, _ = self._run(uid="1000", sudo_mode="denied")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse([c for c in calls if c.startswith("sudo")])
        self.assertNotIn("::warning", done.stdout)

    def test_an_unknown_flag_is_an_error(self):
        done, calls, _ = self._run("--everything")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(calls, [])


class TheManualWorkflow(unittest.TestCase):
    def setUp(self):
        wf = load(CLEANUP)
        self.on = wf.get("on") or wf.get(True)
        self.steps = wf["jobs"]["cleanup"]["steps"]

    def test_triggers_dispatch_and_weekly_schedule(self):
        self.assertIn("workflow_dispatch", self.on)
        self.assertEqual(len(self.on["schedule"]), 1)
        self.assertRegex(self.on["schedule"][0]["cron"], r"^\d+ \d+ \* \* \d$")

    def test_deep_is_a_boolean_input_defaulting_to_false(self):
        deep = self.on["workflow_dispatch"]["inputs"]["deep"]
        self.assertEqual(deep["type"], "boolean")
        self.assertIs(deep["default"], False)

    def test_it_calls_the_shared_script_and_only_deep_adds_the_flag(self):
        run = "\n".join(str(s.get("run", "")) for s in self.steps)
        nested = CALL.replace("scripts/", "repo-src/scripts/")
        self.assertIn(nested + " --deep", run)
        self.assertEqual(run.count(nested), 2)
        self.assertIn('"${DEEP:-false}" = "true"', run)
        self.assertNotIn("docker ", run)  # law 9: no command copy beside the script

    def test_it_checks_the_repository_out_and_serialises_with_the_deploy(self):
        checkout = [s for s in self.steps if str(s.get("uses", "")).startswith("actions/checkout@")]
        self.assertEqual(len(checkout), 1)
        # Never into the workspace root: it holds the worker's untracked .env.
        self.assertEqual(checkout[0]["with"]["path"], "repo-src")

    def test_it_never_shares_the_deploy_group_and_skips_while_a_deploy_runs(self):
        wf = load(CLEANUP)
        # A pending run in deploy-worker's group is cancelled by a newer one: a cleanup must not be able to cancel a release.
        self.assertNotEqual(wf["concurrency"]["group"], "deploy-worker")
        self.assertIs(wf["concurrency"]["cancel-in-progress"], False)
        self.assertEqual(wf["permissions"].get("actions"), "read")
        gate, clean = self.steps[1], self.steps[2]
        self.assertIn("workflows/deploy-worker.yml/runs?status=$status", gate["run"])
        self.assertIn("in_progress queued", gate["run"])
        self.assertIn("curl -fsS", gate["run"])
        self.assertEqual(clean["if"], "steps.gate.outputs.busy == '0'")

    def test_the_cleanup_steps_have_timeouts(self):
        for s in self.steps:
            if "run" in s:
                self.assertIn("timeout-minutes", s, s.get("name"))
        for s in deploy_steps():
            if CALL in str(s.get("run", "")):
                self.assertLessEqual(s["timeout-minutes"], 10)


if __name__ == "__main__":
    unittest.main()
