"""The website crew's design skills (the owner, 2026-12-12: "no generic output"; docs/v10 truth map section 4.4).

A skill counts as connected here only when (1) it loads by the kind of task, never on every call, (2) the build's own evidence
says it loaded, and (3) it reaches the DELIVERED page's judgement through a measurement of the stylesheet
(skills_runtime.measure_crew) that the reviewer is shown and the evidence keeps. Until the measures are calibrated on real
stylesheets they force nothing (the orchestrator's decision after the review of #821): a NOT_MET never turns a pass into a fix.

Real path: the real ContentSiteGenerator, section library, css_guard, gates and RoutedModelGateway (tests/test_site_crew_review.py);
the only double is the provider's answer. No model's judgement is verified.
"""
import json
import unittest

from omni_prod import skills_runtime as S
from omni_prod import site_content as SC
from omni_prod.site_content import page_developer as PD
from tests import site_crew_stub as stub
from tests.test_site_crew_review import review_of, style_of
from tests.test_site_crew_route import OWNER_ID, PROMPT, Provider, brief_for, content_for, crew_engine

DEV, REV = S.ROLE_PAGE_DEVELOPER, S.ROLE_PAGE_REVIEWER
HIER, HEB = 'skill.visual_hierarchy', 'skill.hebrew_typography'
BY_GROUP = {'frame': [HIER, HEB], 'opening': [HIER, HEB], 'offer': [HIER, HEB], 'proof': [HEB], 'contact': [HEB]}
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
        self.assertEqual({s['key'] for s in S.crew_guidance(REV, 'review')[1]}, {HIER, HEB})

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
        self.assertEqual([s['key'] for s in S.crew_guidance(DEV, 'frame')[1]], [HIER, HEB])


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
                self.assertTrue(all(k not in user['design_skills'] for k in (HIER, HEB) if k not in BY_GROUP[group]))

    def test_a_refused_design_still_records_what_each_group_loaded(self):
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)], developer_opening=[{'css': '.panel{display:none}'}])
        engine, gw = crew_engine(account=OWNER_ID)
        engine.gateway = gw
        with self.assertRaises(PD.PageDeveloperInvalid):
            engine.generator.generate(engine.architect.create_spec(PROMPT))
        from omni_prod import worker_tasks as W
        loaded = W._site_route_evidence(engine)['crew']['design']['skills_loaded']
        self.assertIn({'group': 'opening', 'skills': [HIER, HEB]}, loaded)

    def test_the_reviewers_look_carries_the_skills_and_the_measures_and_records_them(self):
        engine, _ = build()
        sent = Provider.review_log[0]['user']
        self.assertTrue(all(k in sent['design_skills'] for k in (HIER, HEB)))
        self.assertEqual({m['key'] for m in sent['measured']}, {HIER, HEB})
        self.assertIn('not a verdict', sent['measured_note'])
        entry = review_of(engine)['rounds'][0]
        self.assertEqual(sorted(entry['skills']['loaded']), sorted([HIER, HEB]))
        self.assertEqual({m['key'] for m in entry['skills']['measured']}, {HIER, HEB})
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
        self.assertEqual(measure('h1{font-size:var(--text-32)}h2{font-size:var(--text-24)}', HIER)['status'], S.NOT_MET)         # 1.33
        self.assertEqual(measure('h1{font-size:var(--text-40)}h2{font-size:var(--text-24)}', HIER)['status'], S.MET)             # 1.67
        self.assertEqual(measure('h1{font-size:var(--text-72)}h2{font-size:var(--text-56)}', HIER)['status'], S.NOT_MET)         # 1.29: the library's own pair
        self.assertEqual(measure('h1{font-size:var(--text-56)}', HIER)['status'], S.NOT_MEASURABLE)
        self.assertEqual(measure('h1{font-size:clamp(2rem,5vw,4rem)}h2{font-size:var(--text-24)}', HIER)['status'], S.NOT_MEASURABLE)

    def test_a_mobile_first_sheet_is_not_a_failure(self):
        mobile_first = ('h1{font-size:var(--text-24)}h2{font-size:var(--text-20)}'
                        '@media (min-width:900px){h1{font-size:var(--text-56)}h2{font-size:var(--text-32)}}')
        self.assertEqual(measure(mobile_first, HIER)['status'], S.MET)
        self.assertEqual(measure('h1{font-size:var(--text-24)}h2{font-size:var(--text-20)}'
                                 '@media (min-width:900px){h1{font-size:var(--text-32)}h2{font-size:var(--text-24)}}', HIER)['status'], S.NOT_MET)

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


if __name__ == '__main__':
    unittest.main()
