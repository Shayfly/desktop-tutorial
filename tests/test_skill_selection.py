"""Dynamic skill orchestration (omni_prod/skill_selection): the prompt of a build carries the skills that apply to its
product kind, and never fewer than the repository says it needs. Real selection, real agents, a recording gateway."""
from __future__ import annotations

import json
import logging
import unittest

from omni_prod import autonomous_agents as AA
from omni_prod import skill_selection as SS
from omni_prod import skills_runtime as SR
from omni_prod.intake.families import output_type_line
from omni_prod.product_spec import ProductSpec

MARKER = '--- Approved project brief (binding; fingerprint 0123456789abcdef) ---'
CONTENT_ONLY_BLOCK = ('Product kind: CONTENT-ONLY website. Visitors only read the page. Sign-in: NONE. '
                      'Do not store personal or contact details of people.')
WEB_PROMPT = 'Build a booking tool. ' + MARKER + ' Audience: staff. Sign-in: simple sign-in.'
CONTENT_PROMPT = 'Build a site for a bakery. ' + MARKER + ' ' + CONTENT_ONLY_BLOCK
GAME_PROMPT = 'Build a game. ' + MARKER + ' ' + output_type_line('game') + ' Audience: kids.'

ROLES = ('architect', 'generator', 'repair')
BASES = {'architect': (AA._ARCHITECT_BASE, AA._ARCHITECT_SYSTEM), 'generator': (AA._GENERATOR_BASE, AA._GENERATOR_SYSTEM),
         'repair': (AA._REPAIR_BASE, AA._REPAIR_SYSTEM)}

# What each kind MUST still be told, written here from the skills' own declared boundaries and from the platform's own
# rules, not read from NOT_FOR: if NOT_FOR ever drops one of these, the test fails.
REQUIRED = {
    SS.KIND_CONTENT_SITE: {'skill.request_fidelity', 'skill.text_locale', 'skill.visual_design', 'skill.accessibility',
                           'skill.copy_quality', 'skill.landing_conversion', 'skill.security_basics',
                           'skill.error_resilience', 'skill.spec_precision', 'skill.acceptance_plan', 'skill.test_design',
                           'skill.repair_method', 'skill.code_structure', 'skill.form_validation', 'skill.ui_states',
                           'skill.performance_basics'},
    SS.KIND_WEB: {k.key for k in SR.WEB_SKILLS if k.key != 'skill.game_2d'},
    SS.KIND_GAME: {'skill.game_2d'} | {k.key for k in SR.WEB_SKILLS if k.key not in ('skill.landing_conversion',)},
    SS.KIND_UNKNOWN: {k.key for k in SR.WEB_SKILLS},
}


class Recorder:
    """A gateway that answers with a fixed object and keeps every system prompt it was given."""
    def __init__(self, answer):
        self.answer, self.systems = answer, []

    def complete_json(self, *, system, user, max_tokens, **kwargs):
        self.systems.append(system)
        return self.answer


SPEC_DICT = {'title': 'T', 'summary': 'S', 'stack': ['python'],
             'requirements': [{'id': 'R1', 'text': 'x', 'kind': 'functional', 'mandatory': True}],
             'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'x'}]}
CONTENT_SPEC_DICT = {**SPEC_DICT, 'requirements': [
    {'id': 'site-content', 'text': 'CONTENT-ONLY website: GET / serves the complete approved content', 'kind': 'functional',
     'mandatory': True}], 'acceptance': [{'id': 'A1', 'requirement_id': 'site-content', 'text': 'x'}]}
FILES = {'files': [{'path': 'app.py', 'content': 'x = 1\n'}]}


class TestSelection(unittest.TestCase):
    def test_every_kind_and_role_keeps_what_it_requires(self):
        for kind, required in REQUIRED.items():
            for role in ROLES:
                with self.subTest(kind=kind, role=role):
                    chosen = SS.select(role, kind)
                    for_role = {s.key for s in SR.skills_for(role)}
                    self.assertTrue((required & for_role) <= set(chosen.loaded), (required & for_role) - set(chosen.loaded))
                    # nothing vanishes: every skill of the role is either loaded or skipped with a reason
                    self.assertEqual({k for k, _ in chosen.skipped} | set(chosen.loaded), for_role)
                    self.assertTrue(all(reason for _, reason in chosen.skipped))

    def test_unknown_kind_loads_everything_and_says_so(self):
        for role in ROLES:
            chosen = SS.select(role, SS.KIND_UNKNOWN)
            self.assertEqual(chosen.skipped, ())
            self.assertTrue(chosen.fallback and chosen.to_dict()['fallback'])
            self.assertEqual(SS.guidance_text(role, chosen), SR.guidance_for(role))

    def test_not_for_names_real_skills_and_kinds(self):
        keys = {s.key for s in SR.WEB_SKILLS} | {SR.SITE_AUTH.key}
        for key, kinds in SS.NOT_FOR.items():
            self.assertIn(key, keys)
            for kind, reason in kinds.items():
                self.assertIn(kind, SS.KINDS)
                self.assertNotEqual(kind, SS.KIND_UNKNOWN, 'an unknown kind must never drop a skill')
                self.assertGreater(len(reason), 20)

    def test_a_kind_that_is_not_one_raises(self):
        with self.assertRaises(ValueError):
            SS.select('generator', 'app')

    def test_guidance_text_is_guidance_for_when_nothing_is_left_out(self):
        for role in ROLES + ('evolution',):
            self.assertEqual(SS.guidance_text(role, SS.select(role, SS.KIND_UNKNOWN)), SR.guidance_for(role))


class TestKindFromTheApprovedBrief(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(SS.kind_from_prompt(CONTENT_PROMPT)[0], SS.KIND_CONTENT_SITE)
        self.assertEqual(SS.kind_from_prompt(WEB_PROMPT)[0], SS.KIND_WEB)
        self.assertEqual(SS.kind_from_prompt(GAME_PROMPT)[0], SS.KIND_GAME)

    def test_text_the_customer_typed_without_the_brief_block_decides_nothing(self):
        for text in (CONTENT_ONLY_BLOCK, 'a game please ' + output_type_line('game'), 'build me an app', ''):
            self.assertEqual(SS.kind_from_prompt(text)[0], SS.KIND_UNKNOWN)

    def test_spec_says_content_site_only_through_its_floor_requirement(self):
        self.assertEqual(SS.kind_from_spec(ProductSpec.from_dict(CONTENT_SPEC_DICT))[0], SS.KIND_CONTENT_SITE)
        self.assertEqual(SS.kind_from_spec(ProductSpec.from_dict(SPEC_DICT))[0], SS.KIND_UNKNOWN)

    def test_a_known_kind_is_never_replaced_by_unknown_and_content_site_wins_over_web(self):
        ctx = SS.SkillContext()
        ctx.observe_prompt(WEB_PROMPT)
        ctx.observe_spec(ProductSpec.from_dict(SPEC_DICT))
        self.assertEqual(ctx.kind, SS.KIND_WEB)
        ctx.observe_spec(ProductSpec.from_dict(CONTENT_SPEC_DICT))
        self.assertEqual(ctx.kind, SS.KIND_CONTENT_SITE)
        ctx.observe_prompt(WEB_PROMPT)
        self.assertEqual(ctx.kind, SS.KIND_CONTENT_SITE)


class TestTheRealAgents(unittest.TestCase):
    def test_unknown_kind_sends_the_old_prompts_byte_for_byte(self):
        arch, gen, rep = Recorder(SPEC_DICT), Recorder(FILES), Recorder(FILES)
        ctx = SS.SkillContext()
        with self.assertLogs('omni_prod.skill_selection', level=logging.WARNING) as logs:
            AA.ArchitectAgent(arch, ctx).create_spec('build me an app')
            spec = ProductSpec.from_dict(SPEC_DICT)
            AA.GeneratorAgent(gen, ctx).generate(spec)
            AA.RepairAgent(rep, ctx).repair(spec=spec, repo_summary={'files': []}, failures=[])
        self.assertEqual(arch.systems, [AA._ARCHITECT_SYSTEM])
        self.assertEqual(gen.systems, [AA._GENERATOR_SYSTEM])
        self.assertEqual(rep.systems, [AA._REPAIR_SYSTEM])
        self.assertEqual(len(logs.records), 3, 'the fallback is said out loud, once per prompt')
        self.assertTrue(all(s['fallback'] for s in ctx.evidence()['selections']))

    def test_a_content_site_build_drops_the_storage_skills_and_keeps_the_rest(self):
        arch, gen, rep = Recorder(CONTENT_SPEC_DICT), Recorder(FILES), Recorder(FILES)
        ctx = SS.SkillContext()
        AA.ArchitectAgent(arch, ctx).create_spec(CONTENT_PROMPT)
        spec = ProductSpec.from_dict(CONTENT_SPEC_DICT)
        AA.GeneratorAgent(gen, ctx).generate(spec)
        AA.RepairAgent(rep, ctx).repair(spec=spec, repo_summary={'files': []}, failures=[])
        for sent in (arch.systems[0], gen.systems[0], rep.systems[0]):
            for dropped in ('skill.data_model@1', 'skill.data_integrity@1', 'skill.game_2d@1'):
                self.assertNotIn(dropped, sent)
            self.assertIn('skill.request_fidelity@2', sent)
            self.assertIn('CONTENT-ONLY websites', sent)           # the platform's own rules are not skills: untouched
        self.assertIn('skill.visual_design@', gen.systems[0])
        self.assertIn('skill.landing_conversion@', gen.systems[0])
        self.assertNotIn('skill.api_design@1', gen.systems[0])
        self.assertLess(len(gen.systems[0]), len(AA._GENERATOR_SYSTEM))
        record = ctx.evidence()
        self.assertEqual(record['kind'], SS.KIND_CONTENT_SITE)
        json.dumps(record)                                         # evidence must be storable
        generator = [s for s in record['selections'] if s['role'] == 'generator'][0]
        self.assertEqual({s['skill'] for s in generator['skipped']},
                         {'skill.data_model', 'skill.data_integrity', 'skill.api_design', 'skill.game_2d'})
        self.assertFalse(generator['fallback'])

    def test_a_web_build_drops_only_the_game_skill(self):
        gen = Recorder(FILES)
        ctx = SS.SkillContext()
        AA.ArchitectAgent(Recorder(SPEC_DICT), ctx).create_spec(WEB_PROMPT)
        AA.GeneratorAgent(gen, ctx).generate(ProductSpec.from_dict(SPEC_DICT))
        self.assertNotIn('skill.game_2d@1', gen.systems[0])
        for kept in ('skill.data_model@1', 'skill.data_integrity@', 'skill.api_design@1', 'skill.landing_conversion@'):
            self.assertIn(kept, gen.systems[0])
        self.assertEqual(len(AA._GENERATOR_SYSTEM) - len(gen.systems[0]), len(SR.GAME_2D.guidance) + len('skill.game_2d@1, ') + 1)   # + the space that joins its text

    def test_an_agent_with_no_shared_context_behaves_as_before(self):
        gen = Recorder(FILES)
        AA.GeneratorAgent(gen).generate(ProductSpec.from_dict(SPEC_DICT))
        self.assertEqual(gen.systems, [AA._GENERATOR_SYSTEM])

    def test_an_agent_with_no_shared_context_never_filters_even_for_a_content_only_spec(self):
        # The modification path builds RepairAgent() with no context. A content-only site whose customer now asks to
        # "save the leads" must keep data_model, data_integrity and api_design: the old spec says nothing about the change.
        spec = ProductSpec.from_dict(CONTENT_SPEC_DICT)
        gen, rep = Recorder(FILES), Recorder(FILES)
        AA.GeneratorAgent(gen).generate(spec)
        AA.RepairAgent(rep).repair(spec=spec, repo_summary={'files': []}, failures=[])
        self.assertEqual(gen.systems, [AA._GENERATOR_SYSTEM])
        self.assertEqual(rep.systems, [AA._REPAIR_SYSTEM])
        for sent in (gen.systems[0], rep.systems[0]):
            for kept in ('skill.data_model@1', 'skill.api_design@1', 'skill.game_2d@1'):
                self.assertIn(kept, sent)

    def test_a_site_that_mentions_a_game_keeps_the_game_skill(self):
        # "a kindergarten site with a memory game" is a website that needs the game skill (review of #818, finding 3)
        for prompt in (WEB_PROMPT.replace('booking tool', 'kindergarten site with a memory game'),
                       CONTENT_PROMPT.replace('bakery', 'kindergarten with a משחק זיכרון')):
            gen = Recorder(FILES)
            ctx = SS.SkillContext()
            AA.ArchitectAgent(Recorder(SPEC_DICT), ctx).create_spec(prompt)
            AA.GeneratorAgent(gen, ctx).generate(ProductSpec.from_dict(SPEC_DICT))
            self.assertIn('skill.game_2d@1', gen.systems[0], prompt)
            self.assertTrue(ctx.evidence()['mentions_game'])

    def test_a_game_mentioned_only_in_the_spec_keeps_the_game_skill_too(self):
        spec = dict(CONTENT_SPEC_DICT, summary='a site with a small game for the children')
        gen = Recorder(FILES)
        AA.GeneratorAgent(gen, SS.SkillContext(kind=SS.KIND_CONTENT_SITE)).generate(ProductSpec.from_dict(spec))
        self.assertIn('skill.game_2d@1', gen.systems[0])
        self.assertNotIn('skill.data_model@1', gen.systems[0])      # the storage skills still go: a game is not storage


class TestTheWiringOfARealBuild(unittest.TestCase):
    """The pieces above are only worth something if a real build is wired to them (review of #818, finding 2)."""

    def test_live_components_share_one_context_with_the_three_agents_and_the_engine(self):
        from types import SimpleNamespace
        from unittest import mock
        from omni_prod import investor_app
        with mock.patch.object(investor_app, '_model_gateway_and_executor', return_value=(SimpleNamespace(recorder=None), object())):
            engine, _gateway = investor_app._live_components()
        context = engine.skill_context
        self.assertIsInstance(context, SS.SkillContext)
        self.assertTrue(context.observing)
        for agent in (engine.architect, engine.generator, engine.repairer):
            self.assertIs(agent.skills, context)

    def test_the_build_evidence_carries_skill_loading(self):
        import inspect
        from omni_prod import worker_tasks
        source = inspect.getsource(worker_tasks._run_live_build_job)
        self.assertIn("'skill_loading': _skill_loading_evidence(engine)", source)

    def test_a_route_that_replaced_the_agents_says_why_there_is_no_selection(self):
        evidence = SS.SkillContext().evidence()
        self.assertEqual(evidence['kind'], SS.KIND_UNKNOWN)
        self.assertEqual(evidence['selections'], [])
        self.assertIn('own agents', evidence['note'])


class TestEvidence(unittest.TestCase):
    def test_an_engine_without_a_context_says_so(self):
        from omni_prod.worker_tasks import _skill_loading_evidence

        class Engine:
            pass
        self.assertEqual(_skill_loading_evidence(Engine())['kind'], 'not_applicable')
        engine = Engine()
        engine.skill_context = SS.SkillContext(kind=SS.KIND_WEB)
        self.assertEqual(_skill_loading_evidence(engine)['kind'], SS.KIND_WEB)


if __name__ == '__main__':
    unittest.main()
