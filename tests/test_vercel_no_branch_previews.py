"""The owner, 2026-12-27: no Vercel preview builds for branches (build minutes). Only main creates deployments, and
whether main's deployment builds is still decided by scripts/vercel_ignore_build.mjs."""
import json
import unittest
from pathlib import Path


class VercelBranchDeployments(unittest.TestCase):
    def test_only_main_creates_deployments(self):
        config = json.loads((Path(__file__).resolve().parents[1] / "vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(config["git"]["deploymentEnabled"], {"**": False, "main": True})
        self.assertEqual(config["ignoreCommand"], "node scripts/vercel_ignore_build.mjs")
