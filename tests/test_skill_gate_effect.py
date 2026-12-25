"""A gate finding that the delivered version no longer has is a skill's effect (AGENTS.md law 4); a gate that only ran is not.

Real path: the worker job with the real engine on the real production chain, answering with the rounds recorded in production
(tests/test_kept_version_report.worker_run). The rules on which round counts are tested on RoundEvidence's own shape.
Mutations: tests/negative_controls/skill_gate_effect.json.
"""
from __future__ import annotations

import importlib
import unittest
from types import SimpleNamespace

from omni_prod.agent_os.skills import SKILLS
from omni_prod.skill_effect import (CHECKS_RAN_CLEAN, FINDING_CLEARED, FINDING_OPEN, GATE_SKILLS, NOT_RUN, connected_skills,
                                    gate_effects)
from omni_prod.worker_tasks import RoundEvidence, _gate_effect_evidence
from tests.test_kept_version_report import BROWSER_DEAD_FORM, worker_run


def browser(*kinds, status=None):
    return {'browser_check': {'status': status or ('failed' if kinds else 'passed'), 'findings': [{'kind': k} for k in kinds]}}


def visual(mobile=(), desktop=(), enforced=('h_overflow',), status='FINDINGS'):
    screen = lambda kinds: {'status': 'FINDINGS' if kinds else 'PASS', 'findings': [{'kind': k} for k in kinds]}
    return {'visual_qa': {'status': status, 'enforced_rules': list(enforced),
                          'viewports': {'mobile': screen(mobile), 'desktop': screen(desktop)}}}


def rounds(*rows):
    return [{'round': n, 'decision': decision, 'evidence': evidence} for n, (decision, evidence) in enumerate(rows)]


def effect(skill, kept, *rows):
    return gate_effects(rounds(*rows), kept)[0][skill]


class TheWorker(unittest.TestCase):
    def test_a_dead_form_repaired_in_production_rounds_is_an_effect(self):
        _status, _final, ev, _rows = worker_run(browser={'print("v0")\n': BROWSER_DEAD_FORM})
        self.assertEqual(ev['skills_effect']['click_test'], FINDING_CLEARED)
        self.assertEqual(ev['gate_findings_cleared'], [{'skill': 'click_test', 'finding': 'dead_form', 'found_in_round': 0,
                                                        'gone_in_round': ev['kept_round']['round']}])
        # the layout findings are still in the delivered version, and the other gates only ran
        self.assertEqual((ev['skills_effect']['desktop_view_test'], ev['skills_effect']['page_load_test']), (FINDING_OPEN, CHECKS_RAN_CLEAN))
        self.assertIn('skill.ui_states', ev['skills_effect'])             # the review's own statuses stay

    def test_a_defect_only_a_discarded_candidate_had_is_no_effect(self):
        _status, _final, ev, _rows = worker_run(max_rounds=1, browser={'print("v1")\n': BROWSER_DEAD_FORM})
        self.assertEqual((ev['kept_round']['round'], ev['skills_effect']['click_test'], ev['gate_findings_cleared']), (0, CHECKS_RAN_CLEAN, []))

    def test_evidence_that_cannot_be_read_never_fails_the_build_and_is_said(self):
        engine = SimpleNamespace(round_evidence=RoundEvidence(SimpleNamespace()))
        engine.round_evidence.rounds = {'sha': {'round': 0}}
        skills = {'skills_effect': {'skill.x': NOT_RUN}}
        self.assertEqual(_gate_effect_evidence(engine, SimpleNamespace(repository=7), skills), {**skills, 'gate_effect_error': 'AttributeError'})
        self.assertEqual(_gate_effect_evidence(SimpleNamespace(), None, skills), skills)


class WhichRoundCounts(unittest.TestCase):
    def test_a_gate_that_only_ran_changed_nothing(self):
        self.assertEqual(effect('click_test', 1, ('initial', browser()), ('passed', browser())), CHECKS_RAN_CLEAN)
        self.assertEqual(connected_skills([('web', 'click_test', CHECKS_RAN_CLEAN, 50)]), set())

    def test_an_adopted_version_left_behind_by_a_discard_is_not_what_was_delivered(self):
        left = (('initial', browser()), ('adopted', browser('dead_form')), ('discarded', browser('dead_form')), ('passed', browser()))
        self.assertEqual(effect('click_test', 3, *left), CHECKS_RAN_CLEAN)
        self.assertEqual(effect('click_test', 2, left[0], left[1], left[3]), FINDING_CLEARED)

    def test_the_first_version_counts_through_a_discard(self):
        self.assertEqual(effect('click_test', 2, ('initial', browser('dead_form')), ('discarded', browser()), ('passed', browser())), FINDING_CLEARED)

    def test_a_gate_that_did_not_judge_the_delivered_version_clears_nothing(self):
        for last in ({}, {'browser_check': None}, browser(status='unavailable'), browser(status='no_checks')):
            with self.subTest(last):
                self.assertEqual(effect('click_test', 1, ('initial', browser('dead_form')), ('passed', last)), FINDING_OPEN)

    def test_a_delivered_version_no_round_recorded_clears_nothing(self):
        self.assertEqual(effect('click_test', None, ('initial', browser('dead_form')), ('passed', browser())), FINDING_OPEN)

    def test_a_round_whose_decision_is_not_known_is_no_source(self):
        self.assertEqual(effect('click_test', 1, (None, browser('dead_form')), ('passed', browser())), CHECKS_RAN_CLEAN)

    def test_a_finding_still_there_is_open(self):
        self.assertEqual(effect('click_test', 1, ('initial', browser('dead_form')), ('adopted', browser('dead_form'))), FINDING_OPEN)


class WhichFindingCounts(unittest.TestCase):
    def test_one_finding_belongs_to_one_skill(self):
        for kind, skill in (('dead_form', 'click_test'), ('feedback_disappears', 'form_test'), ('page_error', 'javascript_error_detection'),
                            ('server_error', 'network_error_detection')):
            found, cleared = gate_effects(rounds(('initial', browser(kind)), ('passed', browser())), 1)
            self.assertEqual([k for k, v in found.items() if v == FINDING_CLEARED], [skill])
            self.assertEqual(cleared, [{'skill': skill, 'finding': kind, 'found_in_round': 0, 'gone_in_round': 1}])

    def test_each_screen_has_its_own_skill_and_an_advisory_finding_is_none(self):
        broken, good = visual(mobile=('h_overflow',)), visual(status='PASS')
        self.assertEqual(effect('mobile_view_test', 1, ('initial', broken), ('passed', good)), FINDING_CLEARED)
        self.assertEqual(effect('desktop_view_test', 1, ('initial', broken), ('passed', good)), CHECKS_RAN_CLEAN)
        self.assertEqual(effect('mobile_view_test', 1, ('initial', visual(mobile=('small_touch',))), ('passed', good)), CHECKS_RAN_CLEAN)

    def test_a_sandbox_that_could_not_run_is_not_a_defect_of_the_product(self):
        ok = {'preview_smoke': {'status': 'PASS'}}
        for reason, status in (('could not run: timeout', CHECKS_RAN_CLEAN), (None, FINDING_CLEARED)):
            first = {'preview_smoke': {'status': 'FAIL', 'reason': reason}}
            self.assertEqual(effect('page_load_test', 1, ('initial', first), ('passed', ok)), status)

    def test_every_row_names_a_registered_skill_whose_code_is_that_gate(self):
        gate_of = {'preview_smoke': 'PreviewReadyExecutor', 'browser_check': 'BrowserFlowExecutor', 'visual_qa': 'VisualQAExecutor'}
        registered = {s.skill_key: s for s in SKILLS}
        for skill, (source, _screen, kinds) in GATE_SKILLS.items():
            self.assertIn(source, RoundEvidence.SOURCES)
            self.assertTrue(any(i.endswith(':' + gate_of[source]) for i in registered[skill].implementation_location), skill)
            if kinds:
                self.assertLessEqual(set(kinds), set(importlib.import_module('omni_prod.browser_probe').BLOCKING))


if __name__ == '__main__':
    unittest.main()
