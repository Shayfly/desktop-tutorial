"""The customer's name (migration 054) stays tested in CI: tests/profile_name_local.cjs runs against the development server in the
browser job, once plain and once per mutation, and this file keeps it there with every mutation it plants."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
PG = (ROOT / '.github' / 'workflows' / 'intake-budget-pg.yml').read_text(encoding='utf-8')
CHECK = (ROOT / 'tests' / 'profile_name_local.cjs').read_text(encoding='utf-8')


class TheProfileChecksRun(unittest.TestCase):
    def test_the_browser_job_runs_it(self):
        self.assertIn('node --check tests/profile_name_local.cjs', CI)
        self.assertRegex(CI, r'\n\s+node tests/profile_name_local\.cjs\n')

    def test_it_plants_the_five_faults_and_runs_each_one_itself(self):
        for fault in ('name_not_sent', 'name_not_required', 'prompt_never_shown', 'later_forgotten', 'name_as_html'):
            self.assertRegex(CHECK, rf'\n  {fault}: \[')
        self.assertIn("'mutation anchor missing'", CHECK)
        self.assertIn('if (!process.env.PROFILE_MUTATION) runMutations();', CHECK)
        self.assertIn('failed without an assertion, so it was not caught', CHECK)
        self.assertIn('was NOT caught', CHECK)

    def test_it_plants_the_not_ready_fault_too(self):
        # 2026-12-04: profile_ready false (code ahead of migration 054) must hide the prompt
        self.assertRegex(CHECK, r'\n  ready_ignored: \[')
        self.assertRegex(CHECK, r'\n  prompt_over_project: \[')

    def test_the_postgres_job_runs_the_migration_and_route_test(self):
        self.assertIn('tests/test_creator_profiles_pg.py', PG)


if __name__ == '__main__':
    unittest.main()
