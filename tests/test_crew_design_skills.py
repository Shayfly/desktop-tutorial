"""The website crew's design skills (the owner, 2026-12-12: "no generic output"; docs/v10 truth map section 4.4).

A skill counts as connected here only when (1) it loads by the kind of task, never on every call, (2) the build's own evidence
says it loaded, and (3) it changes the DELIVERED page, not only the prompt: a design skill measures the stylesheet
(skills_runtime.measure_crew), and a measured NOT_MET turns a reviewer's `pass` into a `fix` that the developer carries out.

Real path: the real ContentSiteGenerator, section library, css_guard, gates and RoutedModelGateway (tests/test_site_crew_review.py);
the only double is the provider's answer. No model's judgement is verified: what is proved is that the measurement is a fact the
loop cannot talk its way past.
"""
import json
import unittest

from omni_prod import skills_runtime as S
from omni_prod import site_content as SC
from omni_prod.site_content import page_developer as PD
from omni_prod.site_content import page_reviewer as PR
from tests import site_crew_stub as stub
from tests.test_site_crew_review import edit_after, review_of, style_of
from tests.test_site_crew_route import OWNER_ID, PROMPT, Provider, brief_for, content_for, crew_engine

DEV, REV = S.ROLE_PAGE_DEVELOPER, S.ROLE_PAGE_REVIEWER
HIER, HEB, MOB = 'skill.visual_hierarchy', 'skill.hebrew_typography', 'skill.mobile_ux'
BY_GROUP = {'frame': [], 'opening': [HIER, HEB, MOB], 'offer': [HIER, HEB], 'proof': [HEB], 'contact': [HEB, MOB]}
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
                self.assertEqual(bool(keys) and all(k in text for k in keys), bool(keys))
                self.assertEqual(text == '', not keys)

    def test_the_reviewer_loads_all_three(self):
        self.assertEqual({s['key'] for s in S.crew_guidance(REV, 'review')[1]}, {HIER, HEB, MOB})

    def test_a_call_with_no_kind_loads_none_of_them(self):
        self.assertEqual(S.guidance_for_kind(DEV, None, S.CREW_SKILLS), '')
        for role in (S.ROLE_ARCHITECT, S.ROLE_GENERATOR, S.ROLE_REPAIR, S.ROLE_EVOLUTION, S.ROLE_REVIEWER):
            self.assertFalse(any(s.key in S.guidance_for(role) for s in S.CREW_SKILLS), role)

    def test_the_skills_that_existed_before_load_as_they_did(self):
        self.assertTrue(all(not s.kinds for s in S.WEB_SKILLS))
        self.assertFalse({s.key for s in S.CREW_SKILLS} & {s.key for s in S.WEB_SKILLS})
        self.assertLessEqual(len(S.WEB_SKILLS), 20)               # tests/test_build_reliability_20261108.py: the bound is not moved


class TheBuildsEvidenceSaysWhatLoaded(unittest.TestCase):
    def test_every_developer_call_carries_its_groups_skills_and_the_evidence_lists_them(self):
        engine, _ = build()
        calls = {c['user']['group']: c['user'] for c in Provider.design_log if c['role'].startswith('developer_')
                 and not c['role'].endswith(('_correction', 'revision', 'review_return'))}
        evidence = SC.report(engine)['crew']['design']['skills_loaded']
        self.assertEqual({e['group']: e['skills'] for e in evidence}, {g: k for g, k in BY_GROUP.items() if g in calls})
        for group, user in calls.items():
            with self.subTest(group=group):
                self.assertEqual('design_skills' in user, bool(BY_GROUP[group]))
                self.assertTrue(all(k in user.get('design_skills', k) for k in BY_GROUP[group]))

    def test_the_reviewers_look_carries_the_skills_the_measures_and_records_them(self):
        engine, _ = build()
        sent = Provider.review_log[0]['user']
        self.assertTrue(all(k in sent['design_skills'] for k in (HIER, HEB, MOB)))
        self.assertEqual({m['key'] for m in sent['measured']}, {HIER, HEB, MOB})
        entry = review_of(engine)['rounds'][0]
        self.assertEqual(sorted(entry['skills']['loaded']), sorted([HIER, HEB, MOB]))
        self.assertEqual({m['key'] for m in entry['skills']['measured']}, {HIER, HEB, MOB})
        self.assertEqual(entry['skills']['forced_fix_by'], [])        # the recorded stylesheet breaks no measure: nothing forced


class AMeasuredFailureChangesTheDeliveredPage(unittest.TestCase):
    def test_a_pass_on_a_page_that_breaks_a_measure_is_returned_and_the_returned_page_meets_it(self):
        fix = {'edits': [{'group': 'opening', 'old': '.hero h1{font-size:var(--text-24);',
                          'new': '.hero h1{font-size:var(--text-56);'}]}
        engine, files = build(developer_opening=[{'css': SMALL_H1}], developer_review_return=[fix])
        ev = review_of(engine)
        self.assertEqual(Provider.review_log[0]['user']['measured'][0]['status'], S.NOT_MET)        # the fact the reviewer was shown
        self.assertEqual([r['skills']['forced_fix_by'] for r in ev['rounds']], [[HIER], []])         # the reviewer said pass; the fact won
        self.assertEqual((ev['outcome'], ev['returns']), ('passed_after_return', 1))
        asked = [c for c in Provider.design_log if c['role'] == 'developer_review_return']
        self.assertEqual(len(asked), 1)
        self.assertIn('1.4 times the h2', json.dumps(asked[0]['user'], ensure_ascii=False))          # the developer was told what to change
        delivered = style_of(files)
        self.assertIn('.hero h1{font-size:var(--text-56);', delivered)
        self.assertEqual(measure(delivered, HIER)['status'], S.MET)                                  # the delivered page meets it
        self.assertEqual(Provider.review_log[1]['user']['measured'][0]['status'], S.MET)

    def test_the_measure_forces_at_most_max_forced_returns_and_then_the_loop_ends_on_its_own_bounds(self):
        css1 = {**stub.STYLE, 'opening': SMALL_H1}
        edit1 = edit_after(css1, add='.hero h2{letter-spacing:.02em}')
        css2, _ = PD.apply_edits(css1, edit1['edits'])
        edit2 = edit_after(css2, add='.hero h2{letter-spacing:.03em}')
        engine, _ = build(developer_opening=[{'css': SMALL_H1}], developer_review_return=[edit1, edit2])
        ev = review_of(engine)
        self.assertEqual(ev['returns'], PR.MAX_FORCED)
        self.assertEqual(len(Provider.review_log), PR.MAX_FORCED + 1)
        self.assertEqual([bool(r['skills']['forced_fix_by']) for r in ev['rounds']], [True, True, False])

    def test_forced_fixes_stay_inside_the_reviewers_bounds(self):
        failed = [{'key': f'k{i}', 'status': S.NOT_MET, 'detail': 'd {x} <b>', 'group': 'nowhere', 'change': 'c'} for i in range(9)]
        base = {'schema': PR.SCHEMA, 'verdict': 'pass', 'scores': {k: 8 for k in PR.SCORES}, 'fixes': [], 'total': 24}
        out = PR.enforce_measures(base, failed + [{'key': 'ok', 'status': S.MET, 'detail': ''}], ['opening', 'offer'])
        self.assertEqual(out['verdict'], 'fix')
        self.assertEqual(len(out['fixes']), PR.MAX_FIXES)
        self.assertTrue(all(f['group'] == 'opening' for f in out['fixes']))                           # a group the page does not have: its first
        self.assertTrue(all(not PR._PROSE_REFUSED.search(f['problem']) for f in out['fixes']))
        untouched = PR.enforce_measures(base, [{'key': 'ok', 'status': S.MET, 'detail': ''}, {'key': 'n', 'status': S.NOT_MEASURABLE}], ['opening'])
        self.assertIs(untouched, base)                                                                # only NOT_MET changes a verdict


class EachMeasureReadsTheStylesheetNotThePrompt(unittest.TestCase):
    def test_visual_hierarchy(self):
        ok = '.hero h1{font-size:var(--text-56)}.s h2{font-size:var(--text-32)}'
        self.assertEqual(measure(ok, HIER)['status'], S.MET)                                          # 56 / 32 = 1.75
        self.assertEqual(measure('h1{font-size:var(--text-32)}h2{font-size:var(--text-24)}', HIER)['status'], S.NOT_MET)   # 1.33
        self.assertEqual(measure('h1{font-size:var(--text-40)}h2{font-size:var(--text-24)}', HIER)['status'], S.MET)       # 1.67
        self.assertEqual(measure('h1{font-size:var(--text-56)}', HIER)['status'], S.NOT_MEASURABLE)
        phone = 'h1{font-size:var(--text-56)}h2{font-size:var(--text-32)}@media (max-width:600px){h1{font-size:var(--text-24)}}'
        self.assertEqual(measure(phone, HIER)['status'], S.MET)                                       # a phone's smaller h1 is not the page's
        loud_phone = 'h1{font-size:var(--text-32)}h2{font-size:var(--text-24)}@media (max-width:600px){h1{font-size:var(--text-56)}}'
        self.assertEqual(measure(loud_phone, HIER)['status'], S.NOT_MET)                              # nor is a phone's larger one

    def test_hebrew_typography(self):
        self.assertEqual(measure('p{line-height:1.6}h1{letter-spacing:.02em}', HEB)['status'], S.MET)
        for bad in ('h1{font-style:italic}', '.title{letter-spacing:.1em}', 'p{line-height:1.2}', 'body{line-height:1.1}'):
            with self.subTest(css=bad):
                self.assertEqual(measure(bad, HEB)['status'], S.NOT_MET)
        self.assertEqual(measure('.eyebrow::before{letter-spacing:.3em}h3{line-height:1.1}', HEB)['status'], S.MET)   # ornament; a heading is tight
        self.assertEqual(measure('h1{font-style:italic}', HEB, hebrew=False)['status'], S.NOT_MEASURABLE)             # no Hebrew: not judged

    def test_mobile_ux(self):
        self.assertEqual(measure('.btn{min-height:var(--space-48)}input{font-size:var(--text-16)}', MOB)['status'], S.MET)
        for bad in ('.btn{min-height:var(--space-32)}', 'button{height:var(--space-24)}', 'input{font-size:var(--text-14)}',
                    'textarea{font-size:var(--text-12)}'):
            with self.subTest(css=bad):
                self.assertEqual(measure(bad, MOB)['status'], S.NOT_MET)
        self.assertEqual(measure('.hero h1{font-size:var(--text-56)}', MOB)['status'], S.NOT_MEASURABLE)
        self.assertEqual(measure('.btn{font-size:var(--text-14)}', MOB)['status'], S.NOT_MEASURABLE)    # a button's text is not a field's


if __name__ == '__main__':
    unittest.main()
