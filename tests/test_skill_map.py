"""The skill map of docs/SKILL_CROSSREF.md: derived from the registries, it recommends and changes nothing."""
from __future__ import annotations

import copy
import unittest

from omni_prod.agent_os import audit as AU
from omni_prod.agent_os.contracts import BLOCKED, IMPLEMENTED, NOT_IMPLEMENTED

RESULT = AU.audit()
MAP = AU.skill_map(RESULT)
BY = {r['skill_key']: r for r in MAP}


def row(status=IMPLEMENTED, granted=(), verifier='v'):
    return {'skill_key': 's', 'primary_agent': 'p', 'verifier_agent': verifier, 'granted_to': list(granted),
            'status': status, 'why': 'no key'}


class Advice(unittest.TestCase):
    SIZE = {'p': 5, 'wide': 9, 'narrow': 2, 'v': 1}

    def advice(self, r, twins=()):
        return AU._advice(r, list(twins), self.SIZE)

    def test_exactly_the_skills_whose_primary_agent_lacks_them_get_advice(self):
        report = AU.skill_permission_report(RESULT)
        self.assertEqual(sorted(r['skill_key'] for r in MAP if r['advice']), report['primary_agent_lacks_permission'])
        self.assertEqual(sorted(r['skill_key'] for r in MAP if r['advice'] == 'move'), report['allowed_only_to_another_agent'])

    def test_a_skill_with_code_and_no_agent_is_granted_to_its_primary_agent(self):
        self.assertEqual(self.advice(row())[:2], ('grant', 'p'))

    def test_nothing_is_granted_before_it_is_built_or_unblocked(self):
        self.assertEqual(self.advice(row(NOT_IMPLEMENTED))[:2], ('grant when built', 'p'))
        self.assertEqual(self.advice(row(BLOCKED)), ('grant when built', 'p', 'blocked: no key'))

    def test_a_skill_of_another_agent_moves_to_the_narrowest_holder(self):
        self.assertEqual(self.advice(row(granted=('wide', 'narrow'))), ('move', 'narrow', 'also granted to wide'))

    def test_a_move_to_the_verifier_says_so(self):
        advice, agent, note = self.advice(row(granted=('v',)))
        self.assertEqual((advice, agent), ('move', 'v'))
        self.assertIn('name another verifier', note)

    def test_remove_needs_a_twin_that_has_code(self):
        bare, built = {**row(NOT_IMPLEMENTED), 'skill_key': 't'}, {**row(), 'skill_key': 't'}
        self.assertEqual(self.advice(row(NOT_IMPLEMENTED), [bare])[0], 'grant when built')
        self.assertEqual(self.advice(row(NOT_IMPLEMENTED), [built])[0], 'remove')


class Map(unittest.TestCase):
    def test_every_skill_has_one_row_and_a_kind(self):
        self.assertEqual([r['skill_key'] for r in MAP], [r['skill_key'] for r in RESULT['skills']])
        self.assertLessEqual({r['kind'] for r in MAP}, set(AU.KINDS))

    def test_a_kind_guessed_from_a_name_says_so(self):
        for r in MAP:
            if not r['implementation_location']:
                self.assertIn(r['kind_from'], ('name', 'contract'), r['skill_key'])
        self.assertEqual((BY['form_design']['kind'], BY['form_design']['kind_from']), ('instructions', 'code'))
        self.assertEqual((BY['click_test']['kind'], BY['click_test']['kind_from']), ('check', 'catalog'))

    def test_same_code_is_the_whole_implementation_and_never_the_skill_itself(self):
        self.assertEqual(BY['build_quote']['same_code'], ['cost_estimation'])
        self.assertEqual(BY['confidence_scoring']['same_code'], [])         # no code is not the same code

    def test_close_names_keep_the_order_of_the_words(self):
        self.assertEqual(BY['text_to_speech']['close_name'], [])
        self.assertEqual(BY['loading_ui']['close_name'], ['loading_state_design'])

    def test_the_map_changes_nothing(self):
        before = copy.deepcopy(RESULT)
        AU.skill_map_markdown(RESULT)
        self.assertEqual(RESULT, before)

    def test_the_document_recommends_no_bulk_grant_and_no_removal(self):
        text = '\n'.join(AU.skill_map_markdown(RESULT))
        self.assertIn('grant nothing in bulk and remove nothing now', text)
        self.assertEqual(text.count('\n| `'), len(RESULT['skills']))


if __name__ == '__main__':
    unittest.main()
