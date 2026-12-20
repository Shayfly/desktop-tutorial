"""Skill selection stage B (designed, switched off): a repair round whose failures are all review findings of named skills
is told those skills plus a fixed core. Real RepairAgent, a recording gateway, the real flag reader."""
from __future__ import annotations

import itertools
import logging
import os
import unittest
from unittest import mock

from omni_prod import autonomous_agents as AA
from omni_prod import skill_selection as SS
from omni_prod import skills_runtime as SR
from omni_prod.product_spec import ProductSpec

SPEC = ProductSpec.from_dict({'title': 'T', 'summary': 'S', 'stack': ['python'],
                              'requirements': [{'id': 'R1', 'text': 'x', 'kind': 'functional', 'mandatory': True}],
                              'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'x'}]})
FILES = {'files': [{'path': 'app.py', 'content': 'x = 1\n'}]}
REPAIR_SKILLS = [s.key for s in SR.skills_for(SR.ROLE_REPAIR)]


def review(skill: str) -> dict:
    return {'acceptance_id': 'REVIEW', 'message': f'QA review ({skill}): something is wrong', 'evidence': 'file: app.py'}


TEST_FAILURE = {'acceptance_id': 'A1', 'message': 'test_a1 failed', 'evidence': 'AssertionError'}


class Recorder:
    def __init__(self):
        self.systems = []

    def complete_json(self, *, system, user, max_tokens, **kwargs):
        self.systems.append(system)
        return FILES


def repair(failures, *, flag='on', kind=SS.KIND_WEB, context=None):
    """One repair round. `flag` is the value of OMNI_SKILL_FOCUS as the build's context is made (investor_app._live_components reads it once and hands the answer to SkillContext)."""
    from omni_prod.feature_flags import skill_focus_on
    gateway = Recorder()
    env = {'OMNI_SKILL_FOCUS': flag} if flag is not None else {}
    with mock.patch.dict(os.environ, env, clear=False):
        if flag is None:
            os.environ.pop('OMNI_SKILL_FOCUS', None)
        ctx = context or SS.SkillContext(kind=kind, focus_on=skill_focus_on())
    AA.RepairAgent(gateway, ctx).repair(spec=SPEC, repo_summary={'files': []}, failures=failures)
    return gateway.systems[0], ctx


class TestFlag(unittest.TestCase):
    def test_default_is_off_and_a_bad_value_raises(self):
        from omni_prod.feature_flags import skill_focus_on
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_SKILL_FOCUS', None)
            self.assertFalse(skill_focus_on())
        for value, expected in (('off', False), ('on', True), (' ON ', True)):
            with mock.patch.dict(os.environ, {'OMNI_SKILL_FOCUS': value}):
                self.assertIs(skill_focus_on(), expected)
        for bad in ('1', 'true', 'owner', ''.join(['of', 'f ', 'x'])):
            with mock.patch.dict(os.environ, {'OMNI_SKILL_FOCUS': bad}):
                with self.assertRaises(ValueError):
                    skill_focus_on()

    def test_off_sends_exactly_the_prompt_of_main(self):
        for failures in ([review('skill.visual_design')], [TEST_FAILURE], [review('skill.copy_quality'), TEST_FAILURE]):
            for flag in ('off', None):
                sent, ctx = repair(failures, flag=flag, kind=SS.KIND_UNKNOWN)
                self.assertEqual(sent, AA._REPAIR_SYSTEM)
                self.assertNotIn('focus', ctx.records[0], 'the evidence record is exactly the one of main unless a round was focused')
                # and for a known kind: the prompt #818 composes for that kind, with no focus
                web, ctx = repair(failures, flag=flag, kind=SS.KIND_WEB)
                self.assertEqual(web, AA._REPAIR_BASE + SS.guidance_text('repair', SS.select('repair', SS.KIND_WEB)))
                self.assertNotIn('focus', ctx.records[0])


class TestFocus(unittest.TestCase):
    def test_a_review_only_round_gets_the_named_skills_and_the_core(self):
        sent, ctx = repair([review('skill.visual_design'), review('skill.accessibility')])
        for key in ('skill.visual_design', 'skill.accessibility') + SS.FOCUS_CORE:
            self.assertIn(key + '@', sent)
        for key in REPAIR_SKILLS:
            if key not in ('skill.visual_design', 'skill.accessibility') + SS.FOCUS_CORE:
                self.assertNotIn(key + '@', sent, key)
        self.assertLess(len(sent), len(AA._REPAIR_SYSTEM) - 10000)      # measured: 14,877 of 29,278 characters for these two heavy skills
        self.assertEqual(ctx.records[0]['focus'], ['skill.accessibility', 'skill.visual_design'])
        self.assertIn('CONTENT-ONLY websites', sent)         # the platform's own rules are not skills

    def test_the_skill_of_every_open_failure_is_loaded(self):
        # the control: for every single skill and every pair of skills a round can name, the prompt carries each of them
        for size in (1, 2):
            for named in itertools.combinations(REPAIR_SKILLS, size):
                with self.subTest(named=named):
                    sent, _ = repair([review(k) for k in named])
                    for key in named:
                        self.assertIn(key + '@', sent)

    def test_a_failure_names_its_skill_even_where_the_kind_leaves_it_out(self):
        # data_model is not for a content-only site; a failure that names it still gets it
        sent, _ = repair([review('skill.data_model')], kind=SS.KIND_CONTENT_SITE)
        self.assertIn('skill.data_model@', sent)
        plain, _ = repair([review('skill.visual_design')], kind=SS.KIND_CONTENT_SITE)
        self.assertNotIn('skill.data_model@', plain)

    def test_anything_else_in_the_round_keeps_every_skill(self):
        for failures in ([TEST_FAILURE], [review('skill.visual_design'), TEST_FAILURE],
                         [review('skill.not_a_skill')], [review('skill.visual_design'), {'acceptance_id': 'X', 'message': 'QA review'}],
                         [{'acceptance_id': 'ALSO_FAILING', 'message': 'also failing: G3'}]):
            with self.subTest(failures=failures):
                sent, ctx = repair(failures, kind=SS.KIND_UNKNOWN)
                self.assertEqual(sent, AA._REPAIR_SYSTEM)
                self.assertNotIn('focus', ctx.records[0])

    def test_an_unknown_skill_in_a_round_is_said_not_silent(self):
        with self.assertLogs('omni_prod.skill_selection', level=logging.INFO) as logs:
            repair([review('skill.not_a_skill')])
        self.assertTrue(any('not focused' in line for line in logs.output))

    def test_every_skill_the_review_can_name_is_either_focused_or_sends_the_whole_prompt(self):
        # review of #822, finding 1: a finding of a skill the repair role is not told (spec_precision is for the architect and the reviewer) used to be "known": the round was focused and the skill was not loaded
        reviewer_skills = [c['skill'] for c in SR.checklist_for_review()]
        self.assertIn('skill.spec_precision', reviewer_skills)
        for key in reviewer_skills:
            with self.subTest(skill=key):
                sent, ctx = repair([review(key)])
                if key in REPAIR_SKILLS:
                    self.assertIn(key + '@', sent)
                    self.assertEqual(ctx.records[0]['focus'], [key])
                else:
                    self.assertEqual(sent, repair([review(key)], flag='off')[0], 'the whole prompt of the kind, as with the flag off')
                    self.assertNotIn('focus', ctx.records[0])

    def test_an_unknown_product_kind_is_never_focused(self):
        with self.assertLogs('omni_prod.skill_selection', level=logging.INFO) as logs:
            sent, ctx = repair([review('skill.visual_design')], kind=SS.KIND_UNKNOWN)
        self.assertEqual(sent, AA._REPAIR_SYSTEM)
        self.assertTrue(ctx.records[0]['fallback'])
        self.assertNotIn('focus', ctx.records[0])
        self.assertTrue(any('product kind is unknown' in line for line in logs.output))

    def test_the_real_also_failing_line_and_a_review_finding_inside_it_are_not_a_focusable_round(self):
        from omni_prod.autonomous_core import SUMMARY_FAILURE_ID
        from omni_prod.verification_group import SUMMARY_PREFIX
        summary = {'acceptance_id': SUMMARY_FAILURE_ID, 'evidence': '',
                   'message': SUMMARY_PREFIX + 'REVIEW: QA review (skill.visual_design): the page has no style'}
        self.assertEqual(SS.failed_skills([summary]), (frozenset(), False))
        self.assertEqual(SS.failed_skills([review('skill.visual_design'), summary])[1], False)
        sent, _ = repair([review('skill.visual_design'), summary])
        self.assertEqual(sent, repair([review('skill.visual_design'), summary], flag='off')[0], 'the whole prompt of the kind, as with the flag off')

    def test_the_flag_is_read_once_where_a_build_makes_its_context_and_a_mistyped_value_raises_before_any_paid_call(self):
        from types import SimpleNamespace
        from omni_prod import investor_app
        def components(value):
            env = {} if value is None else {'OMNI_SKILL_FOCUS': value}
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(investor_app, '_model_gateway_and_executor', return_value=(SimpleNamespace(recorder=None), object())):
                if value is None:
                    os.environ.pop('OMNI_SKILL_FOCUS', None)
                return investor_app._live_components()[0]
        self.assertIs(components(None).skill_context.focus_on, False)
        self.assertIs(components('off').skill_context.focus_on, False)
        self.assertIs(components('on').skill_context.focus_on, True)
        with self.assertRaises(ValueError):
            components('yes')              # raised while the agents are made: no model was asked

    def test_a_context_made_without_the_flag_never_focuses(self):
        sent, ctx = repair([review('skill.visual_design')], flag='on', context=SS.SkillContext(kind=SS.KIND_WEB))
        self.assertEqual(sent, AA._REPAIR_BASE + SS.guidance_text('repair', SS.select('repair', SS.KIND_WEB)))
        self.assertNotIn('focus', ctx.records[0])

    def test_focus_only_touches_the_repair_role(self):
        for role in ('architect', 'generator', 'evolution'):
            self.assertEqual(SS.select(role, SS.KIND_WEB, focus=frozenset({'skill.visual_design'})).skipped,
                             SS.select(role, SS.KIND_WEB).skipped)

    def test_an_agent_without_a_shared_context_ignores_the_flag(self):
        gateway = Recorder()
        with mock.patch.dict(os.environ, {'OMNI_SKILL_FOCUS': 'on'}):
            AA.RepairAgent(gateway).repair(spec=SPEC, repo_summary={'files': []}, failures=[review('skill.visual_design')])
        self.assertEqual(gateway.systems, [AA._REPAIR_SYSTEM])

    def test_failed_skills_reads_the_real_review_message(self):
        # the text product_review writes: f"QA review ({f['skill']}): {f['problem']}"
        self.assertEqual(SS.failed_skills([review('skill.copy_quality')]), (frozenset({'skill.copy_quality'}), True))
        self.assertEqual(SS.failed_skills([]), (frozenset(), False))
        self.assertEqual(SS.failed_skills(None), (frozenset(), False))
        self.assertEqual(SS.failed_skills(['not a dict']), (frozenset(), False))


if __name__ == '__main__':
    unittest.main()
