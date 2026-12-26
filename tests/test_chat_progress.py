"""E06 (2026-12-24): the stage of a message that is being answered (omni_prod/conversation/progress.py). The screen is
tests/chat_progress_browser.cjs (real Chromium on the real app); the rows are tests/test_chat_progress_pg.py."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from omni_prod.conversation import progress as P
from omni_prod.conversation.store import MemoryConversationStore

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / '.github' / 'workflows' / 'v24-ci.yml').read_text(encoding='utf-8')
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')


class TheStage(unittest.TestCase):
    def test_every_state_of_a_reservation_has_its_stage(self):
        # the states are the CHECK of infra/postgres/037_intake_budget_reservations.sql: a new one must be given a stage
        sql = (ROOT / 'infra' / 'postgres' / '037_intake_budget_reservations.sql').read_text(encoding='utf-8')
        states = re.findall(r"'(\w+)'", re.search(r'CHECK \(state IN\s*\(([^)]*)\)', sql).group(1))
        self.assertEqual({s: P.stage({'customer'}, s) for s in states},
                         {'RESERVED': 'queued', 'CLAIMED': 'queued', 'EXECUTING': 'answering', 'SETTLED': 'preparing',
                          'UNKNOWN': 'preparing', 'RELEASED': 'preparing'})

    def test_without_a_call_only_what_is_stored_is_said(self):
        self.assertEqual([P.stage(set(), None), P.stage({'customer'}, None)], ['unknown', 'received'])

    def test_answered_only_when_the_answer_is_stored(self):
        self.assertEqual(P.stage({'customer', 'assistant'}, 'EXECUTING'), 'answered')
        self.assertNotEqual(P.stage({'customer'}, 'SETTLED'), 'answered')

    def test_a_state_nobody_mapped_is_loud(self):
        with self.assertRaises(KeyError):
            P.stage({'customer'}, 'NEW_STATE')

    def test_the_roles_are_of_this_turn_and_project_only(self):
        s = MemoryConversationStore()
        for project, key, role in (('p', 'k', 'customer'), ('p', 'other', 'assistant'), ('q', 'k', 'assistant')):
            s.add_message(project_id=project, account_id='a', role=role, content='x', request_key=key)
        self.assertEqual(s.turn_roles('p', 'k'), {'customer'})

    def test_the_screen_has_words_for_every_stage_but_unknown(self):
        table = re.search(r'const CHAT_STAGES = \{([^}]*)\}', APP).group(1)
        self.assertEqual(set(re.findall(r'(\w+):', table)), {P.RECEIVED, P.QUEUED, P.ANSWERING, P.PREPARING, P.ANSWERED})


class TheBrowserCheckRuns(unittest.TestCase):
    def test_the_browser_job_checks_and_runs_it(self):
        self.assertIn('node --check tests/chat_progress_browser.cjs', CI)
        self.assertIn('      - run: node tests/chat_progress_browser.cjs\n', CI)


if __name__ == '__main__':
    unittest.main()
