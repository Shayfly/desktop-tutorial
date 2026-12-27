"""The compact code tools (OMNI_CODEGEN_TOOLS_COMPACT) with the skills' checks (OMNI_SKILL_CHECKS) on, on the production
job. A file of its own: the controls of test_skill_notes.py name exactly which of its tests fail."""
from __future__ import annotations

import os
import unittest

from omni_prod import investor_app
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
from tests import test_codegen_tools as tools
from tests.test_behavior_acceptance_in_build import NO_LOGIN_SCOPE
from tests.test_skill_notes import LINE, RESILIENCE, UNRELATED, first_note, result_of


def with_the_skill_checks(h) -> None:
    """As the worker's host has them: the flag on, and the chain whose product review holds the mode."""
    os.environ['OMNI_SKILL_CHECKS'] = 'repair'          # inside the harness's patched environment, which restores it
    h.engine.executor = investor_app._verification_executor(h.gateway)
    find_in_chain(h.engine.executor, BehaviorAcceptanceExecutor).scope = NO_LOGIN_SCOPE


class TheCompactLoopCarriesTheFindings(unittest.TestCase):
    def test_the_compact_loop_of_a_3_usd_build_carries_them_too(self):
        ev = tools.TheWorker().run_worker(UNRELATED, tools.RUN, tools.SUBMIT, first=tools.product(bug=False), setup=with_the_skill_checks,
                                    compact='owner', maximum='3.00')[0]
        for given in (first_note(), result_of(2)):                       # the platform's run, then the writer's own
            self.assertEqual([(f['file'], f['line']) for f in given['skill_findings']], [('app.py', LINE)])
        self.assertEqual(result_of(2)['runs_left'], 0)                   # the compact mode's 2 runs, not the full loop's 4
        stage = ev['codegen_tools']
        self.assertEqual(stage['mode'], 'compact')
        self.assertEqual(stage['skill_findings']['skills'][RESILIENCE]['status'], 'FINDING_OPEN')
