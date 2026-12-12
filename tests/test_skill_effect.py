"""Law 4: a skill counts as applied only if a review round executed it; its effect is read from the build's own rounds."""
import unittest
from unittest.mock import patch

from omni_prod import skill_effect as E
from omni_prod.product_review import ProductReviewExecutor
from omni_prod.skills_runtime import WEB_SKILLS, applied_skills
from omni_prod.worker_tasks import _skills_evidence
from tests.test_skills_runtime_and_review import BAD, CLEAN, _Inner, _Reviewer, _spec

# Status of the 20 skills in the stored READY build bld_f9bebb52... (2026-12-08), product_review[0].skill_execution,
# read-only from production: 7 skills had static checks, 13 had none. Every one of the 20 was also in `skills_applied`.
PRODUCTION_STATUS = {
    'skill.request_fidelity': 'NO_STATIC_CHECKS', 'skill.form_validation': 'STATIC_CHECKS_COMPLETED',
    'skill.ui_states': 'NO_STATIC_CHECKS', 'skill.text_locale': 'STATIC_CHECKS_COMPLETED',
    'skill.data_integrity': 'STATIC_CHECKS_COMPLETED', 'skill.visual_design': 'STATIC_CHECKS_COMPLETED',
    'skill.spec_precision': 'NO_STATIC_CHECKS', 'skill.acceptance_plan': 'NO_STATIC_CHECKS',
    'skill.test_design': 'NO_STATIC_CHECKS', 'skill.repair_method': 'NO_STATIC_CHECKS',
    'skill.security_basics': 'STATIC_CHECKS_COMPLETED', 'skill.api_design': 'NO_STATIC_CHECKS',
    'skill.data_model': 'NO_STATIC_CHECKS', 'skill.error_resilience': 'NO_STATIC_CHECKS',
    'skill.accessibility': 'STATIC_CHECKS_COMPLETED', 'skill.performance_basics': 'NO_STATIC_CHECKS',
    'skill.copy_quality': 'STATIC_CHECKS_COMPLETED', 'skill.landing_conversion': 'NO_STATIC_CHECKS',
    'skill.game_2d': 'NO_STATIC_CHECKS', 'skill.code_structure': 'NO_STATIC_CHECKS'}


def _round(statuses, findings=()):
    return {'skill_execution': [{'key': k, 'version': '1', 'status': s, 'checks': []} for k, s in statuses.items()],
            'findings': list(findings)}


def _f(skill, file):
    return {'skill': skill, 'file': file, 'source': 'static', 'severity': 'blocking'}


class ProductionShape(unittest.TestCase):
    def test_real_build_applied_only_seven_of_twenty(self):
        skills = [{'key': k, 'version': '1'} for k in PRODUCTION_STATUS]
        ev = E.split_applied([_round(PRODUCTION_STATUS)], skills)
        self.assertEqual(len(ev['skills_applied']), 7)
        self.assertEqual(len(ev['skills_not_executed']), 13)
        self.assertTrue(all(s['status'] == E.GUIDANCE_ONLY for s in ev['skills_not_executed']))

    def test_no_review_round_means_nothing_applied(self):
        ev = _skills_evidence([])
        self.assertEqual(ev['skills_applied'], [])
        self.assertEqual({s['status'] for s in ev['skills_not_executed']}, {E.NOT_RUN})
        self.assertEqual(len(ev['skills_not_executed']), len(applied_skills()))


class Effect(unittest.TestCase):
    K = 'skill.form_validation'
    DONE = {K: 'STATIC_CHECKS_COMPLETED'}

    def eff(self, *rounds):
        return E.skill_effects(rounds, [{'key': self.K}])[self.K]

    def test_clean(self):
        self.assertEqual(self.eff(_round(self.DONE)), E.CHECKS_RAN_CLEAN)

    def test_cleared_in_later_round(self):
        self.assertEqual(self.eff(_round(self.DONE, [_f(self.K, 'a.html:3')]), _round(self.DONE)), E.FINDING_CLEARED)

    def test_still_open_in_last_round(self):
        r = _round(self.DONE, [_f(self.K, 'a.html:3')])
        self.assertEqual(self.eff(r, r), E.FINDING_OPEN)

    def test_a_model_finding_is_not_a_check_effect(self):
        llm = {'skill': self.K, 'file': 'a.html', 'source': 'llm'}
        self.assertEqual(self.eff(_round(self.DONE, [llm]), _round(self.DONE)), E.CHECKS_RAN_CLEAN)

    def test_guidance_only_never_counts(self):
        self.assertEqual(self.eff(_round({self.K: 'NO_STATIC_CHECKS'})), E.GUIDANCE_ONLY)


class RealReview(unittest.TestCase):
    def test_two_real_rounds_bad_then_clean(self):
        ex = ProductReviewExecutor(_Inner(), gateway=_Reviewer())
        ex.execute(repository=BAD, spec=_spec())
        ex.execute(repository=CLEAN, spec=_spec())
        ev = _skills_evidence(ex.reviews)
        self.assertEqual(len(ex.reviews), 2)
        self.assertIn(E.FINDING_CLEARED, ev['skills_effect'].values())
        applied = {s['key'] for s in ev['skills_applied']}
        self.assertTrue(applied)
        self.assertLess(len(applied), len(WEB_SKILLS))          # the guidance-only skills are not "applied"
        self.assertEqual(applied | {s['key'] for s in ev['skills_not_executed']}, {s.key for s in WEB_SKILLS})


if __name__ == '__main__':
    unittest.main()


class ProductionCallSite(unittest.TestCase):
    """The line in `_run_live_build_job` that writes the evidence: driven through the real worker function, with a real
    ProductReviewExecutor as the engine's executor (the model, the sandbox and the database are doubles)."""

    def run_build(self):
        from tests.test_gate_mutations_20261110 import GOOD_PAGE, REQUEST
        from tests.test_m3_preview_logic import BuildHarness
        harness = BuildHarness(verified=False)
        harness.jobs.request['prompt'] = REQUEST
        review = ProductReviewExecutor(_Inner(), max_reviews=6)
        harness.engine.executor = review

        def build(_prompt):
            review.execute(repository={'index.html': GOOD_PAGE}, spec=_spec())
            return harness.result

        harness.engine.build.side_effect = build
        harness.run()
        return harness.final['evidence_json'], review

    def test_worker_evidence_lists_only_executed_skills(self):
        evidence, review = self.run_build()
        self.assertEqual(len(review.reviews), 1)
        executed = {r['key'] for r in review.reviews[0]['skill_execution'] if r['status'] == 'STATIC_CHECKS_COMPLETED'}
        self.assertTrue(executed)
        self.assertEqual({s['key'] for s in evidence['skills_applied']}, executed)
        self.assertLess(len(evidence['skills_applied']), len(WEB_SKILLS))
        self.assertEqual({s['key'] for s in evidence['skills_not_executed']}, {s.key for s in WEB_SKILLS} - executed)
        self.assertEqual(set(evidence['skills_effect']), {s.key for s in WEB_SKILLS})


class Branches(unittest.TestCase):
    def test_a_failure_while_deriving_never_claims_every_skill_applied(self):
        with patch('omni_prod.skill_effect.split_applied', side_effect=RuntimeError('boom')):
            ev = _skills_evidence([_round(PRODUCTION_STATUS)])
        self.assertEqual(ev['skills_applied'], [])
        self.assertEqual(ev['skills_effect_error'], 'RuntimeError')

    def test_one_round_without_a_record_does_not_hide_a_guidance_only_skill(self):
        # round 1 recorded the skill as guidance only; round 2 has a record for another skill only
        k = 'skill.ui_states'
        rounds = [_round({k: 'NO_STATIC_CHECKS'}), _round({'skill.text_locale': 'STATIC_CHECKS_COMPLETED'})]
        self.assertEqual(E.skill_effects(rounds, [{'key': k}])[k], E.GUIDANCE_ONLY)

    def test_a_skill_is_executed_if_any_round_completed_its_checks(self):
        k = 'skill.form_validation'
        rounds = [_round({k: 'NO_STATIC_CHECKS'}), _round({k: 'STATIC_CHECKS_COMPLETED'})]
        self.assertEqual(E.skill_effects(rounds, [{'key': k}])[k], E.CHECKS_RAN_CLEAN)
