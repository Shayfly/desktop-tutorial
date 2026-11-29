"""2026-11-29: superseded runs of an old PR head kept running (intake-budget-pg on old heads: ~21 queued, 10 running) and
starved the PR next to merge. Rule pinned here, on the real workflow files:
  * every workflow that runs on pull_request / pull_request_target has a concurrency group keyed by workflow and PR number;
  * its cancel-in-progress is either false (stateful) or exactly the PR-only expression, so a push to main, a schedule, a
    dispatch, a release or a deploy is never cancelled by a newer run;
  * `true` is allowed only where the workflow can run on nothing but PR events (or feature-branch pushes, never main);
  * a workflow with no PR trigger never cancels (deploy-worker, golden-rehearsal, drills, freshness, backups ...)."""
from __future__ import annotations

from pathlib import Path
import unittest

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
PR_ONLY_EXPR = "${{ github.event_name == 'pull_request' }}"
PR_EVENTS = {"pull_request", "pull_request_target"}
MAIN_BRANCHES = {"main", "milestone/pre-staging-2026-10-05"}


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _events(wf: dict) -> dict:
    on = wf.get("on", wf.get(True))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {e: None for e in on}
    return dict(on)


def _cancel_values(wf: dict) -> list:
    out = []
    if "concurrency" in wf:
        c = wf["concurrency"]
        out.append(c.get("cancel-in-progress", False) if isinstance(c, dict) else False)
    for job in (wf.get("jobs") or {}).values():
        c = job.get("concurrency")
        if c is not None:
            out.append(c.get("cancel-in-progress", False) if isinstance(c, dict) else False)
    return out


def _feature_branch_push_only(events: dict) -> bool:
    if set(events) != {"push"}:
        return False
    ignore = set((events["push"] or {}).get("branches-ignore") or [])
    return MAIN_BRANCHES <= ignore


class CiConcurrencyTests(unittest.TestCase):
    def test_workflow_directory_is_not_empty(self):
        self.assertGreater(len(list(WORKFLOWS.glob("*.yml"))), 40)

    def test_pr_workflows_cancel_only_superseded_pr_runs(self):
        seen = 0
        for path in sorted(WORKFLOWS.glob("*.yml")):
            wf = _load(path)
            events = _events(wf)
            if not PR_EVENTS & set(events):
                continue
            seen += 1
            with self.subTest(workflow=path.name):
                conc = wf.get("concurrency")
                self.assertIsInstance(conc, dict, "a PR workflow needs a workflow-level concurrency block")
                group = conc["group"]
                self.assertNotIn("head.sha", group)
                self.assertNotIn("github.sha", group)
                cancel = conc.get("cancel-in-progress", False)
                if cancel is not False:    # a cancelling group must be one per PR, or it would cancel other PRs' runs
                    self.assertIn("github.event.pull_request.number", group)
                pr_only = set(events) <= PR_EVENTS
                if cancel is False:
                    continue
                if cancel is True:
                    self.assertTrue(pr_only, "unconditional cancel on a workflow that also runs on push/schedule/dispatch")
                else:
                    self.assertEqual(cancel, PR_ONLY_EXPR)
        self.assertGreaterEqual(seen, 18)

    def test_every_pr_workflow_without_a_stateful_reason_cancels(self):
        # The stateful ones keep `false` (a database branch or a snapshot commit must finish); everything else must cancel.
        keep_false = {"neon-preview-branches.yml", "registry-snapshot-review.yml"}
        for path in sorted(WORKFLOWS.glob("*.yml")):
            wf = _load(path)
            if not PR_EVENTS & set(_events(wf)) or path.name in keep_false:
                continue
            with self.subTest(workflow=path.name):
                self.assertIn("concurrency", wf)
                self.assertNotEqual(wf["concurrency"].get("cancel-in-progress", False), False)

    def test_workflows_without_a_pr_trigger_never_cancel(self):
        checked = 0
        for path in sorted(WORKFLOWS.glob("*.yml")):
            wf = _load(path)
            events = _events(wf)
            if PR_EVENTS & set(events):
                continue
            checked += 1
            with self.subTest(workflow=path.name):
                for value in _cancel_values(wf):
                    if value is True and _feature_branch_push_only(events):
                        continue    # ci-fast: a superseded feature-branch push, never main
                    self.assertIs(value, False)
        self.assertGreaterEqual(checked, 30)

    def test_deploy_and_stateful_workflows_are_untouched_by_the_rule(self):
        for name in ("deploy-worker.yml", "golden-rehearsal.yml", "backup-restore.yml", "critical-path-freshness.yml",
                     "drill-c11.yml", "drill-c16.yml", "drill-c19.yml", "148ai-rebuild-safe-rollback-images.yml"):
            with self.subTest(workflow=name):
                wf = _load(WORKFLOWS / name)
                self.assertFalse(PR_EVENTS & set(_events(wf)))
                for value in _cancel_values(wf):
                    self.assertIs(value, False)


if __name__ == "__main__":
    unittest.main()
