"""The website crew's design skills (the owner, 2026-12-12: "no generic output"; docs/v10 truth map section 4.4).

A skill counts as connected here only when (1) it loads by the kind of task, never on every call, (2) the build's own evidence
says it loaded, and (3) it reaches the DELIVERED page's judgement through a measurement of the stylesheet
(skills_runtime.measure_crew) that the reviewer is shown and the evidence keeps. Until the measures are calibrated on real
stylesheets they force nothing (the orchestrator's decision after the review of #821): a NOT_MET never turns a pass into a fix.

Real path: the real ContentSiteGenerator, section library, css_guard, gates and RoutedModelGateway (tests/test_site_crew_review.py);
the only double is the provider's answer. No model's judgement is verified.
"""
import dataclasses
import json
import unittest
from unittest import mock

from omni_prod import skills_runtime as S
from omni_prod import site_content as SC
from omni_prod.site_content import page_developer as PD
from tests import site_crew_stub as stub
from tests.test_site_crew_review import review_of, style_of
from tests.test_site_crew_route import OWNER_ID, PROMPT, Provider, brief_for, content_for, crew_engine

DEV, REV = S.ROLE_PAGE_DEVELOPER, S.ROLE_PAGE_REVIEWER
HIER, HEB = 'skill.visual_hierarchy', 'skill.hebrew_typography'
MICRO, COLOR, CONS = 'skill.micro_interactions', 'skill.color_theory', 'skill.visual_consistency'
ALL = [HIER, HEB, MICRO, COLOR, CONS]
BY_GROUP = {'frame': [HIER, HEB, MICRO, CONS], 'opening': [HIER, HEB, COLOR, CONS], 'offer': [HIER, HEB, COLOR, CONS],
            'proof': [HEB, COLOR, CONS], 'contact': [HEB, MICRO, CONS]}
SMALL_H1 = stub.STYLE['opening'].replace('.hero h1{font-size:var(--text-56);', '.hero h2{font-size:var(--text-24)}'
                                         '.hero h1{font-size:var(--text-24);')


def build(**script):
    """(engine, files) of one crew build; `script` scripts the provider's answers by role (developer_opening, reviewer, ...)."""
    Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)], **script)
    engine, gw = crew_engine(account=OWNER_ID)
    engine.gateway = gw
    files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(PROMPT))}
    return engine, files


def measure(css: str, key: str, hebrew: bool = True) -> dict:
    return next(m for m in S.measure_crew(css, {'p': 'שלום' if hebrew else 'hello'}) if m['key'] == key)


class SkillsLoadByTheKindOfTask(unittest.TestCase):
    def test_each_group_loads_only_its_own_skills(self):
        for group, keys in BY_GROUP.items():
            with self.subTest(group=group):
                text, loaded = S.crew_guidance(DEV, group)
                self.assertEqual([s['key'] for s in loaded], keys)
                self.assertTrue(all(k in text for k in keys))

    def test_a_kind_no_skill_names_loads_nothing(self):
        self.assertEqual(S.crew_guidance(DEV, 'other'), ('', []))

    def test_the_reviewer_loads_both(self):
        self.assertEqual({s['key'] for s in S.crew_guidance(REV, 'review')[1]}, set(ALL))

    def test_a_call_with_no_kind_loads_none_of_them(self):
        self.assertEqual(S.guidance_for_kind(DEV, None, S.CREW_SKILLS), '')
        for role in (S.ROLE_ARCHITECT, S.ROLE_GENERATOR, S.ROLE_REPAIR, S.ROLE_EVOLUTION, S.ROLE_REVIEWER):
            self.assertFalse(any(s.key in S.guidance_for(role) for s in S.CREW_SKILLS), role)

    def test_the_skills_that_existed_before_load_as_they_did(self):
        self.assertTrue(all(not s.kinds for s in S.WEB_SKILLS))
        self.assertFalse({s.key for s in S.CREW_SKILLS} & {s.key for s in S.WEB_SKILLS})
        self.assertLessEqual(len(S.WEB_SKILLS), 20)               # tests/test_build_reliability_20261108.py: the bound is not moved

    def test_the_frame_group_gets_its_skills_because_the_job_of_frame_is_type_and_headings(self):
        self.assertIn('body', PD.GROUP_JOB['frame'])
        self.assertEqual([s['key'] for s in S.crew_guidance(DEV, 'frame')[1]], BY_GROUP['frame'])


class TheBuildsEvidenceSaysWhatLoaded(unittest.TestCase):
    def test_every_developer_call_carries_its_groups_skills_and_the_evidence_lists_them(self):
        engine, _ = build()
        calls = {c['user']['group']: c['user'] for c in Provider.design_log if c['role'].startswith('developer_')
                 and not c['role'].endswith(('_correction', 'revision', 'review_return'))}
        self.assertIn('frame', calls)
        evidence = SC.report(engine)['crew']['design']['skills_loaded']
        self.assertEqual({e['group']: e['skills'] for e in evidence}, {g: BY_GROUP[g] for g in calls})
        for group, user in calls.items():
            with self.subTest(group=group):
                self.assertTrue(all(k in user['design_skills'] for k in BY_GROUP[group]))
                self.assertTrue(all(k not in user['design_skills'] for k in ALL if k not in BY_GROUP[group]))

    def test_a_refused_design_still_records_what_each_group_loaded(self):
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)], developer_opening=[{'css': '.panel{display:none}'}])
        engine, gw = crew_engine(account=OWNER_ID)
        engine.gateway = gw
        with self.assertRaises(PD.PageDeveloperInvalid):
            engine.generator.generate(engine.architect.create_spec(PROMPT))
        from omni_prod import worker_tasks as W
        loaded = W._site_route_evidence(engine)['crew']['design']['skills_loaded']
        self.assertIn({'group': 'opening', 'skills': BY_GROUP['opening']}, loaded)

    def test_the_reviewers_look_carries_the_skills_and_the_measures_and_records_them(self):
        engine, _ = build()
        sent = Provider.review_log[0]['user']
        self.assertTrue(all(k in sent['design_skills'] for k in ALL))
        self.assertEqual({m['key'] for m in sent['measured']}, set(ALL))
        self.assertIn('not a verdict', sent['measured_note'])
        entry = review_of(engine)['rounds'][0]
        self.assertEqual(sorted(entry['skills']['loaded']), sorted(ALL))
        self.assertEqual({m['key'] for m in entry['skills']['measured']}, set(ALL))
        self.assertTrue(all(set(m) == {'key', 'status', 'detail'} for m in entry['skills']['measured']))


class AMeasuredFailureInformsAndForcesNothing(unittest.TestCase):
    def test_the_reviewer_is_shown_a_failed_measure_and_its_pass_stands(self):
        engine, files = build(developer_opening=[{'css': SMALL_H1}])
        ev = review_of(engine)
        shown = {m['key']: m for m in Provider.review_log[0]['user']['measured']}
        self.assertEqual(shown[HIER]['status'], S.NOT_MET)                                           # the fact the reviewer was shown
        self.assertEqual({m['key']: m['status'] for m in ev['rounds'][0]['skills']['measured']}[HIER], S.NOT_MET)   # and the build keeps
        self.assertEqual((ev['outcome'], ev['returns'], len(Provider.review_log)), ('passed', 0, 1))   # nothing forced a return
        self.assertIn('.hero h1{font-size:var(--text-24);', style_of(files))                          # the page is as the developer wrote it
        self.assertNotIn('forced', json.dumps(ev))


class EachMeasureReadsTheStylesheetNotThePrompt(unittest.TestCase):
    def test_visual_hierarchy(self):
        self.assertEqual(measure('.hero h1{font-size:var(--text-56)}.s h2{font-size:var(--text-32)}', HIER)['status'], S.MET)   # 1.75
        self.assertEqual(measure('h1{font-size:var(--text-24)}h2{font-size:var(--text-20)}', HIER)['status'], S.NOT_MET)         # 1.20: flat
        self.assertEqual(measure('h1{font-size:var(--text-20)}h2{font-size:var(--text-16)}', HIER)['status'], S.MET)             # 1.25: the floor
        self.assertEqual(measure('h1{font-size:var(--text-16)}h2{font-size:var(--text-14)}', HIER)['status'], S.NOT_MET)         # 1.14
        self.assertEqual(measure('h1{font-size:var(--text-40)}h2{font-size:var(--text-24)}', HIER)['status'], S.MET)             # 1.67
        met = measure('h1{font-size:var(--text-72)}h2{font-size:var(--text-56)}', HIER)                                           # 1.29: the library's own pair
        self.assertEqual(met['status'], S.MET)
        self.assertIn('above the floor 1.25, under the 1.4', met['detail'])                                                      # said, not hidden
        self.assertNotIn('under the 1.4', measure('h1{font-size:var(--text-56)}h2{font-size:var(--text-32)}', HIER)['detail'])
        self.assertEqual(measure('h1{font-size:var(--text-56)}', HIER)['status'], S.NOT_MEASURABLE)
        self.assertEqual(measure('h1{font-size:clamp(2rem,5vw,4rem)}h2{font-size:var(--text-24)}', HIER)['status'], S.NOT_MEASURABLE)

    def test_a_mobile_first_sheet_is_not_a_failure(self):
        mobile_first = ('h1{font-size:var(--text-24)}h2{font-size:var(--text-20)}'
                        '@media (min-width:900px){h1{font-size:var(--text-56)}h2{font-size:var(--text-32)}}')
        self.assertEqual(measure(mobile_first, HIER)['status'], S.MET)
        self.assertEqual(measure('h1{font-size:var(--text-24)}h2{font-size:var(--text-20)}'
                                 '@media (min-width:900px){h1{font-size:var(--text-16)}h2{font-size:var(--text-14)}}', HIER)['status'], S.NOT_MET)

    def test_each_art_direction_is_judged_on_its_own_sizes(self):
        base = '.hero h1{font-size:var(--text-56)}.band h2{font-size:var(--text-40)}'
        flat_bold = '[data-direction="bold"] .hero h1{font-size:var(--text-20)}[data-direction="bold"] .band h2{font-size:var(--text-20)}'
        elegant = '[data-direction="elegant"] .hero h1{font-size:var(--text-72)}[data-direction="elegant"] .band h2{font-size:var(--text-56)}'
        self.assertEqual(measure(base + elegant, HIER)['status'], S.MET)                  # 72 over 56: one direction does not borrow another's h2
        bad = measure(base + flat_bold + elegant, HIER)
        self.assertEqual(bad['status'], S.NOT_MET)                                        # one flat direction fails the sheet, and is named
        self.assertIn('direction bold', bad['detail'])
        self.assertNotIn('direction elegant', bad['detail'])
        only_h1 = '.band h2{font-size:var(--text-40)}[data-direction="x"] .hero h1{font-size:var(--text-56)}'
        self.assertEqual(measure(only_h1, HIER)['status'], S.MET)                         # a direction takes the base's h2 in the same block: 56 over 40
        merged_by_mistake = '[data-direction="a"] h1{font-size:var(--text-72)}[data-direction="b"] h2{font-size:var(--text-72)}'
        self.assertEqual(measure(merged_by_mistake, HIER)['status'], S.NOT_MEASURABLE)    # two directions never make one pair
        from omni_prod.section_library import BASE_CSS, DESIGN_CSS
        for name, css in (('DESIGN_CSS', DESIGN_CSS), ('BASE_CSS + DESIGN_CSS', BASE_CSS + DESIGN_CSS)):
            with self.subTest(sheet=name):
                self.assertEqual(measure(css, HIER)['status'], S.MET)                     # the library's own elegant direction is not flagged

    def test_hebrew_typography(self):
        self.assertEqual(measure('p{line-height:1.6}h1{letter-spacing:.02em}', HEB)['status'], S.MET)
        for bad in ('h1{font-style:italic}', '.title{letter-spacing:.1em}', 'p{line-height:1.2}', 'body{line-height:1.1}',
                    '.lead{letter-spacing:2px}'):
            with self.subTest(css=bad):
                self.assertEqual(measure(bad, HEB)['status'], S.NOT_MET)
        self.assertEqual(measure('.eyebrow::before{letter-spacing:.3em}h3{line-height:1.1}', HEB)['status'], S.MET)   # ornament; a heading is tight
        self.assertEqual(measure('h1{font-style:italic}', HEB, hebrew=False)['status'], S.NOT_MEASURABLE)             # no Hebrew: not judged

    def test_css_that_is_good_is_not_flagged(self):
        good = ('.brand{letter-spacing:.2em;font-style:italic}.btn::after{letter-spacing:.3em}h1{letter-spacing:-1px}'
                'h2{letter-spacing:inherit}.hero h3{letter-spacing:unset}p{line-height:inherit}.wordmark{font-style:italic}')
        self.assertEqual(measure(good, HEB)['status'], S.MET)


class AMeasureThatCrashesIsSaidAndTheBuildGoesOn(unittest.TestCase):
    def raising(self):
        def boom(css, hebrew):
            raise ValueError('a stylesheet this measure cannot read')
        return tuple(dataclasses.replace(s, measure=boom) if s.key == COLOR else s for s in S.CREW_SKILLS)

    def test_the_crashed_measure_is_not_run_and_the_others_still_measure(self):
        with mock.patch.object(S, 'CREW_SKILLS', self.raising()):
            out = {m['key']: m for m in S.measure_crew('h1{font-size:var(--text-56)}h2{font-size:var(--text-24)}', {'p': 'x'})}
        self.assertEqual(out[COLOR]['status'], S.NOT_RUN)
        self.assertEqual(out[COLOR]['detail'], 'ValueError: a stylesheet this measure cannot read')
        self.assertEqual(out[HIER]['status'], S.MET)

    def test_a_build_with_a_crashing_measure_finishes_and_the_evidence_says_not_run(self):
        with mock.patch.object(S, 'CREW_SKILLS', self.raising()):
            engine, _ = build()
        measured = {m['key']: m['status'] for m in review_of(engine)['rounds'][0]['skills']['measured']}
        self.assertEqual(measured[COLOR], S.NOT_RUN)
        self.assertEqual(review_of(engine)['outcome'], 'passed')


class TheOtherThreeMeasures(unittest.TestCase):
    RM = '@media (prefers-reduced-motion:reduce){.btn{transition:none}}'

    def micro(self, css, base=''):
        with mock.patch.object(S, '_base_css', return_value=base):
            return measure(css, MICRO)

    def test_micro_interactions_ask_the_page_not_the_design_layer_for_the_reduced_motion_rule(self):
        moving = '.btn{transition:background-color var(--motion-fast) var(--motion-ease)}'
        self.assertEqual(self.micro(moving + self.RM)['status'], S.MET)                           # the design layer carries it
        self.assertEqual(self.micro(moving, base=self.RM)['status'], S.MET)                       # the library's base carries it
        self.assertEqual(self.micro(moving)['status'], S.NOT_MET)                                 # nobody carries it
        self.assertEqual(measure(moving, MICRO)['status'], S.MET)                                 # the real base layer has the global reset
        self.assertIn('prefers-reduced-motion', S._base_css())

    def test_only_a_reduce_rule_is_a_guard(self):
        moving = '.btn{transition:color var(--motion-fast)}'
        for not_a_guard in ('@media (min-width:600px){.x{color:red}}', '@media (prefers-reduced-motion:no-preference){.btn{color:red}}',
                            '@media (max-width:600px){.btn{transition:none}}'):
            with self.subTest(css=not_a_guard):
                self.assertEqual(self.micro(moving + not_a_guard)['status'], S.NOT_MET)
        self.assertEqual(self.micro(moving + '@media (prefers-reduced-motion: reduce){.btn{transition:none}}')['status'], S.MET)

    def test_a_reset_or_a_zero_duration_is_no_motion(self):
        for reset in ('.x{transition:none}', '.x{animation:none}', '.x{transition:all 0s}', '.x{transition:all 0ms}',
                      '.x{transition-duration:0s}', '.x{animation-name:none}', '.x{transition:none}.y{animation:none}'):
            with self.subTest(css=reset):
                self.assertEqual(self.micro(reset)['status'], S.NOT_MEASURABLE)

    def test_every_way_to_animate_every_property_is_flagged(self):
        for css in ('.x{transition:all var(--motion-fast)}', '.x{transition:color .2s,all .2s}', '.x{transition:all .2s,color .2s}',
                    '.x{transition-property:all;transition-duration:.2s}', '.x{transition:.2s}',
                    '.x{transition:var(--motion-fast) var(--motion-ease)}', '.x{transition:.2s ease-in-out}',
                    '.x{transition:color .2s,var(--motion-fast)}', '.x{transition-duration:.2s}'):
            with self.subTest(css=css):
                self.assertEqual(self.micro(css, base=self.RM)['status'], S.NOT_MET)
        for css in ('.x{transition:color .2s}', '.x{transition:opacity var(--motion-fast) var(--motion-ease),transform .2s}',
                    '.x{transition-property:opacity;transition-duration:.2s}', '.x{transition:background-color .2s ease-in}'):
            with self.subTest(css=css):
                self.assertEqual(self.micro(css, base=self.RM)['status'], S.MET)

    def test_the_standard_reset_and_a_named_property_are_not_violations(self):
        for css in ('@media (prefers-reduced-motion:reduce){*{transition-duration:0.01ms!important}}',
                    '@media (prefers-reduced-motion: reduce){*,*::before{animation-duration:.01ms;transition-duration:.01ms}}',
                    '.btn{transition:color .2s;transition-duration:.3s}',
                    '.btn{transition-property:color}.btn:hover{transition-duration:.1s}',
                    '.a,.b{transition-property:opacity}.b:focus-visible{transition-duration:.1s}',
                    '.btn{transition-property:color}.btn.big{transition-duration:.1s}', '.btn{transition-property:color}.card .btn:hover{transition-duration:.1s}',
                    '.a{transition-property:opacity}.a:not(.x){transition-duration:.2s}', '.a::after{transition-property:opacity}.a::after{transition-duration:.2s}'):
            with self.subTest(css=css):
                self.assertNotEqual(self.micro(css, base=self.RM)['status'], S.NOT_MET)
        self.assertEqual(self.micro('.btn{transition-property:color}.btn:hover{transition-duration:.1s}', base=self.RM)['status'], S.MET)
        for css in ('.btn{transition-duration:.3s}.btn:hover{transition-duration:.1s}', '.a{transition-property:opacity}.b{transition-duration:.2s}',
                    '.btn{transition-property:all}.btn:hover{transition-duration:.1s}',
                    '.a{transition-property:opacity}.a::after{transition-duration:.2s}',            # a pseudo-element does not inherit the property
                    '.btn:not(.x){transition-property:color}.btn{transition-duration:.2s}',          # `.btn:not(.x)` names less than `.btn`
                    '.btn:hover{transition-property:color}.btn{transition-duration:.2s}',
                    '.a::before{transition-property:opacity}.a{transition-duration:.2s}'):
            with self.subTest(css=css):
                self.assertEqual(self.micro(css, base=self.RM)['status'], S.NOT_MET)          # a different selector, or no property named

    def test_the_reduce_query_is_read_in_any_case(self):
        moving = '.btn{transition:color var(--motion-fast)}'
        for guard in ('@media (PREFERS-REDUCED-MOTION: REDUCE){.btn{transition:none}}', '@media (Prefers-Reduced-Motion:Reduce){.btn{transition:none}}'):
            with self.subTest(guard=guard):
                self.assertEqual(self.micro(moving + guard)['status'], S.MET)

    def test_keywords_are_read_in_any_case(self):
        self.assertEqual(self.micro('.x{transition:ALL .2s}', base=self.RM)['status'], S.NOT_MET)
        self.assertEqual(self.micro('.x{TRANSITION-PROPERTY:All;transition-duration:.2s}', base=self.RM)['status'], S.NOT_MET)
        self.assertEqual(self.micro('.x{transition:None}', base=self.RM)['status'], S.NOT_MEASURABLE)

    def test_animation_name_and_keyframes_are_motion(self):
        self.assertEqual(self.micro('.x{animation-name:rise}')['status'], S.NOT_MET)               # no guard anywhere
        self.assertEqual(self.micro('.x{animation-name:rise}', base=self.RM)['status'], S.MET)
        self.assertEqual(self.micro('@keyframes rise{from{opacity:0}to{opacity:1}}')['status'], S.NOT_MET)

    def colour_rules(self, accent: int, base: int) -> str:
        return ''.join(f'.a{i}{{background:var(--color-primary)}}' for i in range(accent)) + \
            ''.join(f'.b{i}{{color:var(--color-text);border-color:var(--color-border)}}' for i in range(base))

    def test_color_theory(self):
        self.assertEqual(measure(self.colour_rules(3, 7), COLOR)['status'], S.MET)                  # 3 of 10
        self.assertEqual(measure(self.colour_rules(4, 6), COLOR)['status'], S.MET)                  # 4 of 10, the limit
        self.assertEqual(measure(self.colour_rules(5, 5), COLOR)['status'], S.NOT_MET)              # 5 of 10
        self.assertEqual(measure(self.colour_rules(3, 4), COLOR)['status'], S.NOT_MEASURABLE)       # 7 colour rules
        keyframes = '@keyframes pulse{from{background:var(--color-primary)}to{background:var(--color-primary)}}'
        self.assertEqual(measure(self.colour_rules(3, 5) + keyframes, COLOR)['status'], S.MET)       # keyframe steps are not rules of the page

    def test_the_share_is_compared_before_it_is_rounded(self):
        self.assertEqual(measure(self.colour_rules(21, 31), COLOR)['status'], S.NOT_MET)            # 21 of 52 = 0.4038, which rounds to 0.40
        self.assertEqual(measure(self.colour_rules(20, 32), COLOR)['status'], S.MET)                # 20 of 52 = 0.3846

    def test_what_is_not_the_accent_is_not_counted_as_it(self):
        rest = ''.join(f'.b{i}{{color:var(--color-text)}}' for i in range(8))
        for not_accent in ('.a{background:color-mix(in srgb,var(--color-primary) 20%,var(--color-bg))}', '.a{outline:2px solid var(--color-primary)}',
                           '.a{outline-color:var(--color-primary)}', '.btn:focus-visible{border-color:var(--color-primary)}',
                           '.btn:focus{background:var(--color-primary)}', '.a{background:var(--color-primary-soft)}',
                           '.a{color:var(--color-primary-dark)}'):
            with self.subTest(css=not_accent):
                self.assertEqual(measure(not_accent * 10 + rest, COLOR)['status'], S.MET)            # counted as the accent, 10 of 18 would fail

    def test_every_property_that_names_the_accent_counts(self):
        rest = ''.join(f'.b{i}{{color:var(--color-text)}}' for i in range(6))
        for accent in ('.a{background:var(--color-primary)}', '.a{border:1px solid var(--color-primary)}',
                       '.a{border-top:2px solid var(--color-primary)}', '.a{border-bottom:2px solid var(--color-primary)}',
                       '.a{fill:var(--color-primary)}', '.a{stroke:var(--color-primary)}', '.a{color:var(--color-primary, #123456)}',
                       '.a{box-shadow:0 0 0 1px var(--color-primary)}', '.a{text-decoration-color:var(--color-primary)}'):
            with self.subTest(css=accent):
                self.assertEqual(measure(accent * 5 + rest, COLOR)['status'], S.NOT_MET)            # 5 accent rules of 11

    def test_the_text_of_the_skill_names_the_limit_the_measure_uses(self):
        self.assertEqual(S._SIZE_STEPS_MAX, 8)
        self.assertIn('at most eight', S.VISUAL_CONSISTENCY.guidance)
        self.assertTrue(any(f'{S._SIZE_STEPS_MAX} type sizes' in c for c in S.VISUAL_CONSISTENCY.checklist))
        self.assertNotIn('six', S.VISUAL_CONSISTENCY.guidance)

    def test_a_rule_that_names_the_accent_counts_once_whatever_else_it_names(self):
        mixed = ''.join(f'.m{i}{{color:var(--color-text);background:var(--color-primary);border-color:var(--color-border)}}' for i in range(5))
        rest = ''.join(f'.b{i}{{color:var(--color-text)}}' for i in range(5))
        self.assertEqual(measure(mixed + rest, COLOR)['status'], S.NOT_MET)                     # 5 accent rules of 10
        self.assertIn('named by 5 of 10', measure(mixed + rest, COLOR)['detail'])

    def test_the_libraries_own_stylesheets_are_not_flagged(self):
        from omni_prod.section_library import BASE_CSS, DESIGN_CSS
        for name, css in (('DESIGN_CSS', DESIGN_CSS), ('BASE_CSS + DESIGN_CSS', BASE_CSS + DESIGN_CSS)):
            with self.subTest(sheet=name):
                self.assertNotEqual(measure(css, COLOR)['status'], S.NOT_MET)
                self.assertNotEqual(measure(css, CONS)['status'], S.NOT_MET)
                self.assertNotEqual(measure(css, MICRO)['status'], S.NOT_MET)

    def test_visual_consistency(self):
        sizes = lambda n: ''.join(f'.s{i}{{font-size:var(--text-{px})}}' for i, px in enumerate((12, 14, 16, 20, 24, 32, 40, 56, 72)[:n]))
        spaces = lambda n: ''.join(f'.p{i}{{padding:var(--space-{px})}}' for i, px in enumerate((4, 8, 16, 24, 32, 48, 64, 96)[:n]))
        self.assertEqual(measure(sizes(8) + spaces(8), CONS)['status'], S.MET)                      # the library itself uses 8 and 8
        self.assertEqual(measure(sizes(9), CONS)['status'], S.NOT_MET)
        self.assertEqual(measure('h1{margin:0}', CONS)['status'], S.NOT_MEASURABLE)
        self.assertEqual(measure('.a{padding:var(--space-8) var(--space-16)}.b{margin:var(--space-8) var(--space-16)}', CONS)['detail'],
                         '0 type sizes and 2 spacing sizes')                                    # one step used twice counts once

    def test_spacing_is_read_from_padding_margin_and_every_gap(self):
        nine = lambda prop: ''.join(f'.p{i}{{{prop}:{i + 1}px}}' for i in range(9))
        for prop in ('padding', 'padding-inline', 'margin', 'margin-block-start', 'gap', 'row-gap', 'column-gap'):
            with self.subTest(prop=prop):
                self.assertEqual(measure(nine(prop), CONS)['status'], S.NOT_MET)
        self.assertEqual(measure(nine('top'), CONS)['status'], S.NOT_MEASURABLE)               # a position is not a spacing

    def test_raw_sizes_count_and_are_never_a_pass_by_silence(self):
        raw_text = ''.join(f'.s{i}{{font-size:{0.8 + i / 10}rem}}' for i in range(9))
        raw_space = ''.join(f'.p{i}{{padding:{i + 1}px}}' for i in range(9))
        font = ''.join(f'.f{i}{{font:{10 + i}px/1.4 sans-serif}}' for i in range(9))
        for css in (raw_text, raw_space, font):
            with self.subTest(css=css[:30]):
                self.assertEqual(measure(css, CONS)['status'], S.NOT_MET)
        self.assertEqual(measure('.a{padding:0;margin:0 auto;gap:0}', CONS)['status'], S.NOT_MEASURABLE)   # 0 and auto are no size
        mobile_first = ('h1{font-size:var(--text-24)}p{font-size:var(--text-16);padding:var(--space-16)}'
                        '@media (min-width:900px){h1{font-size:var(--text-56)}p{padding:var(--space-32)}}')
        self.assertEqual(measure(mobile_first, CONS)['status'], S.MET)


class TheSelectorReaderAndItsDocumentedLimits(unittest.TestCase):
    """Micro Interactions reads which elements a property is named for. Real selectors have brackets, parentheses, quotes and commas
    in them; none of those is a separator. The limits are stated, and held, so that a change to them is a decision (the measure only
    informs and forces nothing)."""
    RM = '@media (prefers-reduced-motion:reduce){*{transition:none}}'

    def micro(self, css):
        with mock.patch.object(S, '_base_css', return_value=self.RM):
            return measure(css, MICRO)['status']

    def named_then_duration(self, named, selector):
        return self.micro(named + '{transition-property:opacity}' + selector + '{transition-duration:.2s}')

    def test_what_is_inside_brackets_parentheses_and_quotes_is_not_a_separator(self):
        for selector in ('.item:nth-child(2n+1)', '.item:nth-child(n + 3)', '.item:nth-child(2n + 1 of .x > .y)', '.item:has(> img)',
                         '.item:has(+ .y, ~ .z)', '.item[aria-label="Close menu"]', '.item[data-x~="y z"]', '.item[data-x="a,b"]',
                         '.item:not(.a, .b)', '.item:is(a, button)', '.item:where(.a > .b)'):
            with self.subTest(selector=selector):
                self.assertEqual(self.named_then_duration('.item', selector), S.MET)               # `.item` names for all of them
                self.assertEqual(self.named_then_duration(selector, selector), S.MET)              # and a selector names for itself
                self.assertEqual(self.named_then_duration('.other', selector), S.NOT_MET)          # another element does not
        self.assertEqual(S._split_top('.x:not(.a, .b), .y:is(a, button), [data-x~="y,z"]', ','),
                         ['.x:not(.a, .b)', '.y:is(a, button)', '[data-x~="y,z"]'])
        self.assertEqual(self.micro('.a,.b{transition-property:opacity}.a:not(.x, .y),.b:is(a, button){transition-duration:.2s}'), S.MET)

    def test_a_selector_list_names_each_of_its_members(self):
        self.assertEqual(self.micro('.a:not(.x, .y),.b{transition-property:opacity}.b:hover{transition-duration:.2s}'), S.MET)
        self.assertEqual(self.micro('.a:not(.x, .y){transition-property:opacity}.b{transition-duration:.2s}'), S.NOT_MET)

    def test_pseudo_elements_are_the_same_in_any_case_and_with_one_colon_or_two(self):
        for element in (':after', '::after', ':AFTER', '::After', ':before', '::BEFORE', ':first-line', ':first-letter', '::marker'):
            with self.subTest(element=element):
                self.assertEqual(self.named_then_duration('.a', '.a' + element), S.NOT_MET)         # the element does not inherit from `.a`
                self.assertEqual(self.named_then_duration('.a' + element, '.a'), S.NOT_MET)          # and `.a` does not inherit from it
                self.assertEqual(self.named_then_duration('.a' + element, '.a' + element.upper()), S.MET)
        self.assertEqual(self.named_then_duration('.a:before', '.a::before'), S.MET)                 # `:before` is `::before`
        self.assertEqual(self.named_then_duration('.a::AFTER', '.a:after'), S.MET)
        self.assertEqual(S._simple_selectors('.a:AFTER'), ({'.a'}, {'::after'}))

    def test_a_class_name_is_case_sensitive_but_a_pseudo_class_is_not(self):
        self.assertEqual(self.named_then_duration('.Btn', '.btn'), S.NOT_MET)
        self.assertEqual(self.named_then_duration('.btn:HOVER', '.btn:hover'), S.MET)

    def test_the_limit_of_the_last_compound_is_held_so_that_changing_it_is_a_decision(self):
        # documented in `_names_for`: only the last compound is read; ancestors, specificity and source order are not modelled
        self.assertEqual(self.named_then_duration('.card .btn', '.btn'), S.MET)                       # an ancestor is ignored
        self.assertEqual(self.named_then_duration('.btn', '.card .btn:hover'), S.MET)
        self.assertEqual(self.named_then_duration('.a > .btn', '.b + .btn.big'), S.MET)
        self.assertEqual(self.named_then_duration('.card .a', '.card .btn'), S.NOT_MET)               # the last compounds differ
        self.assertEqual(S._simple_selectors('.card .btn.big:hover'), ({'.btn', '.big', ':hover'}, set()))

    def test_a_direction_is_read_in_any_form_and_never_from_inside_not(self):
        base = '.band h2{font-size:var(--text-40)}.hero h1{font-size:var(--text-56)}'
        for form in ('[data-direction="flat"]', "[data-direction='flat']", '[data-direction=flat]', '[DATA-DIRECTION=FLAT]',
                     '[data-direction="flat" i]', '[ data-direction = "flat" ]'):
            with self.subTest(form=form):
                flat = f'{form} .hero h1{{font-size:var(--text-16)}}{form} .band h2{{font-size:var(--text-16)}}'
                bad = measure(base + flat, HIER)
                self.assertEqual(bad['status'], S.NOT_MET)
                self.assertIn('direction flat', bad['detail'])                                        # lower-cased, named
        inside_not = '.page:not([data-direction="flat"]) .hero h1{font-size:var(--text-16)}.page:not([data-direction="flat"]) .band h2{font-size:var(--text-16)}'
        self.assertNotIn('direction flat', measure(base + inside_not, HIER)['detail'])               # `:not(...)` names where the rule is NOT for

    def test_the_base_is_judged_as_a_page_of_its_own_a_declared_limit(self):
        # SF3 of the review of #848, documented above `_measure_hierarchy`: the base pair is judged alone although every library page carries a
        # direction. A flat base with clear directions reads NOT_MET for the base, and the detail names no direction.
        flat_base = '.hero h1{font-size:var(--text-20)}.band h2{font-size:var(--text-20)}'
        clear_direction = '[data-direction="a"] .hero h1{font-size:var(--text-72)}[data-direction="a"] .band h2{font-size:var(--text-24)}'
        verdict = measure(flat_base + clear_direction, HIER)
        self.assertEqual(verdict['status'], S.NOT_MET)
        self.assertNotIn('direction a', verdict['detail'])
        self.assertIn('top level 1.00', verdict['detail'])

    def test_a_bracket_or_parenthesis_inside_a_quote_does_not_close_anything(self):
        self.assertEqual(S._split_top('.card .btn[title="x] y"]', ' >+~'), ['.card', '.btn[title="x] y"]'])
        self.assertEqual(S._split_top(".card .btn[title='x) y']:hover", ' >+~'), ['.card', ".btn[title='x) y']:hover"])
        self.assertEqual(S._split_top('.a[data-x="p,q"], .b:is(.c, .d)', ','), ['.a[data-x="p,q"]', '.b:is(.c, .d)'])
        self.assertEqual(S._tokens('.btn[title="a) b"]:hover'), ['.btn', '[title="a) b"]', ':hover'])
        self.assertEqual(S._tokens(".btn[title='a] b']"), ['.btn', "[title='a] b']"])
        for quoted in ('[title="a) b"]', '[title="x] y"]', "[title='p ( q']"):
            with self.subTest(quoted=quoted):
                self.assertEqual(self.named_then_duration(f'.btn{quoted}', f'.card .btn{quoted}:hover'), S.MET)
                self.assertEqual(self.named_then_duration(f'.btn{quoted}', '.card .other:hover'), S.NOT_MET)

    def test_the_hierarchy_measure_cuts_a_selector_list_outside_parentheses_and_brackets_too(self):
        self.assertEqual(measure('h1:not(.a, .b){font-size:var(--text-56)}h2{font-size:var(--text-24)}', HIER)['status'], S.MET)
        both = 'h1,h2:is(.a, .b){font-size:var(--text-24)}'
        self.assertEqual(measure(both, HIER)['status'], S.NOT_MET)                            # a flat pair set by one list, commas inside :is()
        self.assertEqual(S._directions_of('[data-direction="a"], [data-direction="b"]'), ['a', 'b'])

    def test_a_rule_for_two_directions_at_once_applies_to_both(self):
        css = ('.hero h1{font-size:var(--text-56)}.band h2{font-size:var(--text-40)}'
               ':is([data-direction="flat"], [data-direction="ok"]) .band h2{font-size:var(--text-56)}'
               '[data-direction="ok"] .hero h1{font-size:var(--text-72)}')
        self.assertEqual(S._directions_of(':is([data-direction="flat"], [data-direction="ok"]) .band h2'), ['flat', 'ok'])
        verdict = measure(css, HIER)
        self.assertEqual(verdict['status'], S.NOT_MET)                                        # flat: 56 over 56, not "ok"'s 72 over 56
        self.assertIn('direction flat', verdict['detail'])
        self.assertNotIn('direction ok: top level 1.00', verdict['detail'])

    def test_the_note_about_the_target_appears_when_any_direction_stays_under_it(self):
        strong = '[data-direction="a"] .hero h1{font-size:var(--text-56)}[data-direction="a"] .band h2{font-size:var(--text-24)}'
        weaker = '[data-direction="b"] .hero h1{font-size:var(--text-72)}[data-direction="b"] .band h2{font-size:var(--text-56)}'
        self.assertNotIn('under the 1.4', measure(strong, HIER)['detail'])
        self.assertIn('above the floor 1.25, under the 1.4', measure(strong + weaker, HIER)['detail'])   # one direction under the target: said


class TheSelectorSitesThatHadNoTest(unittest.TestCase):
    """The follow-ups of the round-3 review of #848: the case of a pseudo-class name against its arguments, and the two places that cut a
    selector list outside parentheses (the Hebrew text rules and the label of a Micro Interactions finding)."""
    RM = '@media (prefers-reduced-motion:reduce){*{transition:none}}'

    def micro(self, css):
        with mock.patch.object(S, '_base_css', return_value=self.RM):
            return measure(css, MICRO)

    def test_the_name_of_a_pseudo_class_is_lower_cased_and_its_arguments_are_not(self):
        self.assertEqual(S._lower_pseudo_name(':NOT(.X)'), ':not(.X)')
        self.assertEqual(S._lower_pseudo_name('::AFTER'), '::after')
        self.assertEqual(S._lower_pseudo_name('.Btn'), '.Btn')
        self.assertEqual(S._lower_pseudo_name(':NOT(.X:HOVER)'), ':not(.X:hover)')
        self.assertEqual(S._lower_pseudo_name(':NOT([data-a=":A"], .B\\:C)'), ':not([data-a=":A"], .B\\:C)')
        self.assertEqual(S._simple_selectors('.btn:NOT(.X)'), ({'.btn', ':not(.X)'}, set()))
        self.assertNotEqual(S._simple_selectors('.btn:NOT(.X)'), S._simple_selectors('.btn:not(.x)'))
        named = lambda a, b: self.micro(a + '{transition-property:opacity}' + b + '{transition-duration:.2s}')['status']
        self.assertEqual(named('.btn:not(.x)', '.btn:NOT(.x)'), S.MET)                     # the name in any case
        self.assertEqual(named('.btn:not(.x)', '.btn:NOT(.X)'), S.NOT_MET)                 # but `.X` is another class than `.x`

    def test_the_hebrew_rules_read_a_selector_list_with_a_comma_inside_parentheses(self):
        self.assertEqual(measure('p:not(.a, .b){line-height:1.2}', HEB)['status'], S.NOT_MET)
        self.assertEqual(measure('h1:not(.a, .b), p:is(.c, .d){font-style:italic}', HEB)['status'], S.NOT_MET)
        self.assertEqual(measure('p:not(.a, .b){line-height:1.6}', HEB)['status'], S.MET)
        self.assertEqual(measure('.x:not(.a, .b){line-height:1.1}', HEB)['status'], S.MET)    # not a text rule

    def test_a_finding_is_labelled_with_the_whole_first_selector_of_its_list(self):
        verdict = self.micro('.a:not(.x, .y), .b{transition:all .2s}')
        self.assertEqual(verdict['status'], S.NOT_MET)
        self.assertIn('.a:not(.x, .y): the transition animates every property', verdict['detail'])


if __name__ == '__main__':
    unittest.main()
