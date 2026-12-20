"""Owner order 2026-12-20: the worker host disk filled to 100% and deploys failed; cleanup must run automatically after
every deploy. These tests parse the real workflows and the one shared script (scripts/worker_disk_cleanup.sh) and pin
what the owner approved: the safe set only, in one place, always run, never hidden."""
from pathlib import Path
import re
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
        self.assertEqual(load(CLEANUP)["concurrency"]["group"], "deploy-worker")


if __name__ == "__main__":
    unittest.main()
