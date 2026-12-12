"""Law 4: a skill counts as applied only if a review round executed it; its effect is read from the build's own rounds."""
import unittest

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
