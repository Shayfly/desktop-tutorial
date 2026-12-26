"""Law 4: a skill counts as applied only if a review round executed it; its effect is read from the build's own rounds."""
import unittest
from unittest.mock import patch

from omni_prod import skill_effect as E
from omni_prod.product_review import ProductReviewExecutor
from omni_prod.skills_runtime import WEB_SKILLS, applied_skills, registered_skills, static_findings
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
        self.assertEqual(len(ev['skills_not_executed']), len(registered_skills()))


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

    def test_a_check_that_did_not_run_again_clears_nothing(self):
        found = _round(self.DONE, [_f(self.K, 'a.html:3')])
        self.assertEqual(self.eff(found, _round({self.K: 'NO_STATIC_CHECKS'})), E.FINDING_OPEN)

    def test_another_check_of_the_same_skill_clears_nothing(self):
        def round_(first, findings=()):
            return {'findings': list(findings), 'skill_execution': [{'key': self.K, 'status': 'STATIC_CHECKS_COMPLETED', 'checks': [
                {'probe': 'one', 'status': first}, {'probe': 'two', 'status': 'NO_FINDINGS'}]}]}
        found = round_('FINDINGS', [{**_f(self.K, 'a.html:3'), 'probe': 'one'}])
        self.assertEqual(self.eff(found, round_('NOT_RUN')), E.FINDING_OPEN)
        self.assertEqual(self.eff(found, round_('NO_FINDINGS')), E.FINDING_CLEARED)
        for silent in ('NOT_JUDGED', 'REPORTED_BY_GATE'):
            self.assertEqual(self.eff(found, round_(silent)), E.FINDING_OPEN, silent)

    def test_guidance_only_never_counts(self):
        self.assertEqual(self.eff(_round({self.K: 'NO_STATIC_CHECKS'})), E.GUIDANCE_ONLY)


class NoPageToJudge(unittest.TestCase):
    PAGE_ONLY = {'skill.visual_design', 'skill.accessibility', 'skill.copy_quality'}

    def test_a_page_check_with_no_page_did_not_run(self):
        for context in ({}, {'rendered_pages': {'/': '{"ok": true}'}}):
            evidence = []
            static_findings({'api.py': 'print(1)\n'}, context, evidence=evidence)
            ran = {a['key'] for a in applied_skills(evidence)}
            self.assertEqual(ran & self.PAGE_ONLY, set(), context)
            self.assertIn('skill.security_basics', ran)
            statuses = {c['status'] for r in evidence if r['key'] in self.PAGE_ONLY for c in r['checks']}
            self.assertEqual(statuses, {'NOT_JUDGED'})

    def test_a_fragment_does_not_clear_an_unstyled_page(self):
        """The reviewer's case on #949: round 1 an unstyled page, round 2 only a template fragment the check skips."""
        def review(repo):
            evidence = []
            found = static_findings(repo, {}, evidence=evidence)
            return {'skill_execution': evidence, 'findings': [f.to_dict() for f in found]}
        bad = review({'index.html': '<html><body><p>hi</p></body></html>'})
        fragment = review({'templates/row.html': '<div>row</div>'})
        self.assertEqual(E.skill_effects([bad, fragment], [{'key': 'skill.visual_design'}])['skill.visual_design'], E.FINDING_OPEN)
        judged = {c['probe']: c['status'] for r in fragment['skill_execution'] for c in r['checks']}
        for probe in ('_styled_page', '_rtl_for_hebrew', '_time_ranges_isolated'):
            self.assertEqual(judged[probe], 'NOT_JUDGED', probe)
        self.assertEqual(judged['_images_without_alt'], 'NO_FINDINGS', 'a check that reads fragments did look')

    def test_a_page_that_was_looked_at_is_applied(self):
        evidence = []
        static_findings({'index.html': '<html><body><p>ok</p></body></html>'}, {}, evidence=evidence)
        self.assertLessEqual(self.PAGE_ONLY, {a['key'] for a in applied_skills(evidence)})


class Applied(unittest.TestCase):
    def test_the_production_round_applied_seven_of_twenty(self):
        self.assertEqual(len(applied_skills(_round(PRODUCTION_STATUS)['skill_execution'])), 7)
        self.assertEqual(applied_skills([]), [])


class Connected(unittest.TestCase):
    """What stored builds must show before a registry may say CONNECTED. Rows as scripts/skill_effect_aggregate.py gives them."""
    K = 'skill.form_validation'

    def rows(self, **statuses):
        return [('web', self.K, status, n) for status, n in statuses.items()]

    def test_three_builds_and_one_cleared_finding(self):
        self.assertEqual(E.connected_skills(self.rows(FINDING_CLEARED=1, CHECKS_RAN_CLEAN=2)), {self.K})
        self.assertEqual(E.connected_skills([('web', self.K, E.FINDING_CLEARED, 1), ('game', self.K, E.FINDING_OPEN, 2)]), {self.K})

    def test_too_few_builds(self):
        self.assertEqual(E.connected_skills(self.rows(FINDING_CLEARED=2)), set())
        self.assertEqual(E.connected_skills(self.rows(FINDING_CLEARED=2, NOT_RUN=50, GUIDANCE_ONLY=50)), set())

    def test_production_on_2026_12_24_connects_no_skill(self):
        # counts of scripts/skill_effect_aggregate.py over 30 days (21 builds), read once with the owner's approval of
        # 2026-12-24, as the coordinator relayed them: no build cleared a finding, so three builds that ran are not enough
        rows = [('not_applicable', k, E.NOT_RUN, 13) for k in PRODUCTION_STATUS]
        rows += [('not_recorded', k, E.NOT_RUN, 5) for k in PRODUCTION_STATUS]
        for key, status in PRODUCTION_STATUS.items():
            if status == 'NO_STATIC_CHECKS':
                rows += [('not_recorded', key, E.GUIDANCE_ONLY, 2), ('content_site', key, E.GUIDANCE_ONLY, 1)]
                continue
            rows.append(('content_site', key, E.CHECKS_RAN_CLEAN, 1))
            if key in ('skill.copy_quality', 'skill.data_integrity', 'skill.security_basics', 'skill.text_locale'):
                rows += [('not_recorded', key, E.CHECKS_RAN_CLEAN, 1), ('not_recorded', key, E.FINDING_OPEN, 1)]
            else:
                rows.append(('not_recorded', key, E.CHECKS_RAN_CLEAN, 2))
        self.assertEqual(E.connected_skills(rows), set())
        self.assertEqual(E.connected_skills(rows + [('web', 'skill.text_locale', E.FINDING_CLEARED, 1)]), {'skill.text_locale'})

    def test_ran_without_an_effect(self):
        self.assertEqual(E.connected_skills(self.rows(CHECKS_RAN_CLEAN=90, FINDING_OPEN=90)), set())
        self.assertEqual(E.connected_skills([]), set())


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
        self.assertEqual({s['key'] for s in evidence['product_review'][0]['skills']}, executed)   # what the build stores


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
