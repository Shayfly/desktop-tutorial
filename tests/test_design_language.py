"""The design language of one project (track E08, 2026-12-24): a site looks designed for this business, not from one template.

Real code at every seam: the real art director, page developer, generator, section library, design contract, G-APPLE static gate
and RoutedModelGateway. The only double is the provider's answer (tests/design_language_briefs.py): three requests, ONE stylesheet.
The pages are opened in a browser at three sizes by tests/test_site_crew_facts_browser.py (TheThreeDesignLanguages).

  language      three briefs give three languages; the same brief gives the same one; the page carries it as token values
  never fails   a choice left out, unknown or of a wrong type is filled from the direction and said; no correction is spent
  bounds        no size or space is larger than before on a phone; body text steps and the 4px grid stay; motion stays short
  the gate      a page the gate passes today passes with every design language; the scale only gets wider
  flag off      the director is asked what it was asked, and the page and the contract are the ones main builds
  resumed       the brief stored in the spec restores the same contract, whatever this run's flag says
"""
import copy
import itertools
import json
import os
import pathlib
import re
import unittest
from unittest import mock

from omni_prod import design_system as DS
from omni_prod import site_content as SC
from omni_prod.product_spec import ProductSpec
from omni_prod.g_apple import contract as C
from omni_prod.g_apple import static
from omni_prod.site_content import design_brief as DB
from omni_prod.site_content import render as R
from tests import design_language_briefs as B
from tests import test_site_crew_code as T
from tests.test_site_crew_route import Provider, crew_engine

FLAG = 'OMNI_SITE_DESIGN_LANGUAGE'
STEPS = ('--text-', '--space-', '--radius', '--motion-')
# main 4ea58453, these three requests, the same stubbed answers: the contracts of the pages main builds
MAIN = {B.LAW: 'eb43e5f05a79a32d', B.BAKERY: '58bd0505dd12c133', B.GYM: 'b0d326ba2372b194'}


def build(name, *, flag='owner', answer=None, **env):
    said = B.answers(name, language=flag == 'owner')
    if answer is not None:
        said['art_director'] = answer
    Provider.reset(**said)
    engine, _ = crew_engine(B.REQUESTS[name], gate=True, **{FLAG: flag, **env})
    spec = engine.architect.create_spec(B.REQUESTS[name])
    return engine, spec, {f.path: f.content for f in engine.generator.generate(spec)}


def steps(engine) -> dict:
    return {k: v for k, v in engine.site_route.contract['tokens'].items() if k.startswith(STEPS)}


def px(value: str) -> list[float]:
    return [float(n) for n in re.findall(r'(\d+(?:\.\d+)?)px', value)]


def every_language():
    for picks in itertools.product(*(DS.LANGUAGE[a] for a in DS.LANGUAGE_AXES)):
        yield dict(zip(DS.LANGUAGE_AXES, picks))


class ThreeBriefsThreeLanguages(unittest.TestCase):
    def test_the_three_pages_carry_three_different_languages(self):
        seen = {}
        for name in B.REQUESTS:
            engine, _, files = build(name)
            contract, page = engine.site_route.contract, files[R.PAGE]
            self.assertEqual(contract['language'], B.LANGUAGES[name])
            self.assertIn(contract['css'], page)
            self.assertIn(DS.SURFACE_CSS[B.LANGUAGES[name]['surface']], page)
            self.assertIn('dir="rtl"', page)
            seen[name] = steps(engine)
        for a, b in itertools.combinations(seen, 2):
            changed = {k for k in seen[a] if seen[a][k] != seen[b][k]}
            for kind in ('--text-', '--space-'):
                self.assertTrue([k for k in changed if k.startswith(kind)], f'{a} and {b} share every {kind}* step')
        for token in ('--radius', '--motion-base'):         # two of the three may both be square: the set still varies
            self.assertGreater(len({t[token] for t in seen.values()}), 1, token)

    def test_the_same_brief_gives_the_same_language(self):
        first, second = (build(B.GYM)[0].site_route.contract for _ in range(2))
        self.assertEqual(first, second)

    def test_on_main_only_colours_and_fonts_differed(self):
        """What this change is for: with the flag off the three pages share every size, space, corner and duration."""
        shared = [steps(build(name, flag='off')[0]) for name in B.REQUESTS]
        self.assertEqual(shared[0], shared[1])
        self.assertEqual(shared[0], shared[2])

    def test_the_art_director_is_asked_and_the_developer_is_told(self):
        build(B.BAKERY)
        asked = Provider.log[0]['user']
        self.assertEqual({a: set(v) for a, v in asked['choices']['language'].items()}, {a: set(v) for a, v in DS.LANGUAGE.items()})
        self.assertEqual(set(asked['shape']['language']), set(DS.LANGUAGE_AXES))
        self.assertEqual(asked['language_rule'], DS.LANGUAGE_RULE)
        for call in Provider.design_log:
            self.assertEqual(call['user']['design_language'], DS.language_lines(B.LANGUAGES[B.BAKERY]))

    def test_the_gate_holds_the_contract_of_the_language(self):
        engine, spec, _ = build(B.GYM)
        self.assertEqual(engine.apple_gate.contract['fingerprint'], engine.site_route.contract_fp)
        text = next(r.text for r in spec.requirements if r.id == 'DESIGN-CONTRACT')
        self.assertIn('The design language of this project', text)
        self.assertIn('corners: square', text)


class ItNeverFailsABuild(unittest.TestCase):
    BAD = (None, 'dramatic', [], {}, {'type': 'huge'}, {'type': ['quiet'], 'corners': None, 'mood': 'x'})

    def test_any_answer_is_filled_from_the_direction_and_no_correction_is_spent(self):
        for bad in self.BAD:
            with self.subTest(language=bad):
                answer = {**B.brief(B.BAKERY, language=False), 'language': bad}
                engine, _, _ = build(B.BAKERY, answer=[answer])
                self.assertEqual(engine.site_route.contract['language'], DS.LANGUAGE_BY_DIRECTION['warm'])
                crew = SC.report(engine)['crew']
                self.assertEqual((crew['calls'], {v['by'] for v in crew['language_source'].values()}), (1, {'direction'}))

    def test_a_brief_with_no_language_at_all_builds(self):
        engine, _, _ = build(B.LAW, answer=[B.brief(B.LAW, language=False)])
        self.assertEqual(engine.site_route.contract['language'], DS.LANGUAGE_BY_DIRECTION['formal'])

    def test_a_good_choice_beside_a_bad_one_stays_and_the_evidence_says_who_chose(self):
        answer = {**B.brief(B.LAW, language=False), 'language': {'type': 'dramatic', 'corners': 'spiky'}}
        engine, _, _ = build(B.LAW, answer=[answer])
        self.assertEqual(engine.site_route.contract['language'], {**DS.LANGUAGE_BY_DIRECTION['formal'], 'type': 'dramatic'})
        source = {a: v['by'] for a, v in SC.report(engine)['crew']['language_source'].items()}
        self.assertEqual(source, {**dict.fromkeys(DS.LANGUAGE_AXES, 'direction'), 'type': 'art_director'})

    def test_a_correction_does_not_turn_a_filled_choice_into_the_directors(self):
        good = B.brief(B.LAW, language=False)
        Provider.reset(**{**B.answers(B.LAW), 'art_director': [{**good, 'quote': 'מילים שהלקוח לא כתב'}], 'art_director_correction': [good]})
        engine, _ = crew_engine(B.REQUESTS[B.LAW], gate=True, **{FLAG: 'owner'})
        engine.architect.create_spec(B.REQUESTS[B.LAW])
        self.assertNotIn('language', Provider.log[1]['user']['your_brief'])
        self.assertEqual({v['by'] for v in engine.site_report['crew']['language_source'].values()}, {'direction'})

    def test_a_correction_keeps_the_choices_the_first_answer_made(self):
        good = B.brief(B.LAW, language=False)
        first = {'type': 'dramatic', 'density': 'airy', 'corners': 'round', 'surface': 'raised', 'motion': 'huge'}
        again = {'type': 'balanced', 'density': 'spacious'}            # one choice changed, one spoiled, three left out
        Provider.reset(**{**B.answers(B.LAW),
                          'art_director': [{**good, 'language': first, 'language_why': dict.fromkeys(first, 'ראשון'),
                                            'quote': 'מילים שהלקוח לא כתב'}],
                          'art_director_correction': [{**good, 'language': again, 'language_why': {'type': 'שני'}}]})
        engine, _ = crew_engine(B.REQUESTS[B.LAW], gate=True, **{FLAG: 'owner'})
        engine.architect.create_spec(B.REQUESTS[B.LAW])
        self.assertEqual(engine.site_route.contract['language'],
                         {'type': 'balanced', 'density': 'airy', 'corners': 'round', 'surface': 'raised', 'motion': 'still'})
        source = engine.site_report['crew']['language_source']
        self.assertEqual({a: (v['by'], v['why']) for a, v in source.items()},
                         {'type': ('art_director', 'שני'), 'density': ('art_director', 'ראשון'), 'corners': ('art_director', 'ראשון'),
                          'surface': ('art_director', 'ראשון'), 'motion': ('direction', '')})

    def test_a_reason_reaches_the_evidence_with_no_character_jsonb_refuses(self):
        from omni_prod import evidence_json as EJ
        why = {'type': 'a\x00b\ud800c\x07', 'density': 'שורה\nושורה\t\u200f.'}
        engine, _, _ = build(B.GYM, answer=[{**B.brief(B.GYM), 'language_why': why}])
        source = SC.report(engine)['crew']['language_source']
        self.assertEqual((source['type']['why'], source['density']['why']), ('abc', 'שורה ושורה \u200f.'))
        stored = EJ.dumps_evidence_for_terminal_state({'site_route': SC.report(engine)})
        self.assertNotRegex(stored, r'\\u0000|\\ud800')

    def test_the_reason_of_each_choice_is_recorded_and_goes_nowhere_else(self):
        why = {'type': ' כי המילים הן "זירה אמיתית" ', 'density': 7, 'corners': 'א' * 900}
        engine, spec, files = build(B.GYM, answer=[{**B.brief(B.GYM), 'language_why': why}])
        source = SC.report(engine)['crew']['language_source']
        self.assertEqual({a: v['why'] for a, v in source.items()},
                         {**dict.fromkeys(DS.LANGUAGE_AXES, ''), 'type': 'כי המילים הן "זירה אמיתית"', 'corners': 'א' * 200})
        self.assertEqual(len([c for c in Provider.log if c['role'].startswith('art_director')]), 1)
        self.assertNotIn('language_why', json.dumps(spec.to_dict()) + files[R.PAGE])
        self.assertEqual(engine.site_route.contract, build(B.GYM)[0].site_route.contract)
        self.assertEqual(set(Provider.log[0]['user']['shape']['language_why']), set(DS.LANGUAGE_AXES))

    def test_any_two_directions_differ_on_at_least_three_axes(self):
        for a, b in itertools.combinations(DS.LANGUAGE_BY_DIRECTION, 2):
            x, y = DS.LANGUAGE_BY_DIRECTION[a], DS.LANGUAGE_BY_DIRECTION[b]
            self.assertGreaterEqual(sum(x[k] != y[k] for k in DS.LANGUAGE_AXES), 3, f'{a} and {b}')

    def test_every_direction_has_a_complete_language(self):
        from omni_prod.section_library import DIRECTIONS
        self.assertEqual(set(DS.LANGUAGE_BY_DIRECTION), set(DIRECTIONS['directions']))
        for picks in DS.LANGUAGE_BY_DIRECTION.values():
            DS.language_tokens(picks)
        self.assertEqual(len({tuple(p.values()) for p in DS.LANGUAGE_BY_DIRECTION.values()}), 4)


class TheBoundsOfALanguage(unittest.TestCase):
    PLAIN = C.build(B.PROMPT.replace("#1e3a5f, #ffffff;", "#1e3a5f, #8a5a2b, #ffffff, #14202e;"))['tokens']

    def values(self):
        for axis in DS.LANGUAGE_AXES:
            for name, (_, tokens) in DS.LANGUAGE[axis].items():
                for token, value in tokens.items():
                    yield f'{axis}={name} {token}', token, value

    def test_a_language_changes_values_of_tokens_that_exist_and_adds_none(self):
        for where, token, _ in self.values():
            self.assertIn(token, self.PLAIN, where)

    def test_a_phone_and_a_tablet_never_get_a_larger_step_than_before(self):
        for where, token, value in self.values():
            if token.startswith(('--text-', '--space-')):
                before = px(self.PLAIN[token])[0]
                clamp = re.fullmatch(r'clamp\((\d+)px, ([\d.]+)vw, (\d+)px\)', value)
                for width in (320, 390, 768):
                    got = min(max(float(clamp[1]), float(clamp[2]) * width / 100), float(clamp[3])) if clamp else px(value)[0]
                    self.assertLessEqual(got, before, f'{where} at {width}')

    def test_body_text_and_the_grid_stay(self):
        for where, token, value in self.values():
            if token.startswith('--text-'):
                self.assertGreaterEqual(int(token.rsplit('-', 1)[1]), 32, f'{where}: a step that holds body text moved')
                self.assertGreaterEqual(min(px(value)), 28, where)          # still large text for the contrast check
            if token.startswith('--space-'):
                self.assertEqual([n % 4 for n in px(value)], [0] * len(px(value)), where)

    def test_the_steps_keep_their_order_at_every_width(self):
        def at(value, width):
            m = re.fullmatch(r'clamp\((\d+)px, ([\d.]+)vw, (\d+)px\)', value)
            return min(max(float(m[1]), float(m[2]) * width / 100), float(m[3])) if m else px(value)[0]
        for axis, prefix in (('type', '--text-'), ('density', '--space-')):
            for name, (_, tokens) in DS.LANGUAGE[axis].items():
                scale = {k: v for k, v in {**self.PLAIN, **tokens}.items() if k.startswith(prefix)}
                for width in (320, 390, 768, 1024, 1440, 1920):
                    got = [at(scale[k], width) for k in sorted(scale, key=lambda k: int(k.rsplit('-', 1)[1]))]
                    self.assertEqual(got, sorted(set(got)), f'{axis}={name} at {width}: two steps are one, or cross')

    def test_no_motion_is_longer_than_before(self):
        for where, token, value in self.values():
            if value.endswith('ms'):
                self.assertLessEqual(int(value[:-2]), int(self.PLAIN[token][:-2]), where)


class ContrastAndMotionInEveryLanguage(unittest.TestCase):
    def test_no_combination_changes_a_colour_or_which_text_counts_as_large(self):
        """All 243: contrast is a function of the colours and of which text is large (24px). No language touches either: every colour
        token stays, a surface sets only a border colour and a shadow, and a step it moves stays above 24px, so each pair of
        colours keeps the ratio and the threshold it has without a language."""
        plain, seen = TheBoundsOfALanguage.PLAIN, 0
        for picks in every_language():
            tokens, seen = {**plain, **DS.language_tokens(picks)}, seen + 1
            moved = {k for k in tokens if tokens[k] != plain[k]}
            self.assertFalse([k for k in moved if not k.startswith(STEPS)], picks)
            self.assertFalse([k for k in moved if k.startswith('--text-') and min(px(tokens[k])) < 24], picks)
            properties = {p for _, d in static.rules_of('<style>' + DS.SURFACE_CSS[picks['surface']] + '</style>') for p, _ in d}
            self.assertLessEqual(properties, {'border-color', 'box-shadow'}, picks)
        self.assertEqual(seen, 243)

    def test_a_visitor_who_asked_for_less_motion_gets_none_whatever_the_language(self):
        page = build(B.GYM)[2][R.PAGE]
        self.assertEqual(B.LANGUAGES[B.GYM]['motion'], 'lively')
        still = re.search(r'@media ?\(prefers-reduced-motion: ?reduce\) ?\{[^{}]*\{([^{}]*)\}', page)
        self.assertRegex(still[1], r'transition: ?none ?!important')
        self.assertFalse([css for css in DS.SURFACE_CSS.values() if 'transition' in css or 'animation' in css])


class TheGateNeverGetsStricter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine, _, files = build(B.BAKERY, flag='off')
        cls.contract, cls.page = engine.site_route.contract, files[R.PAGE]
        cls.brief = B.brief(B.BAKERY, language=False)

    def with_language(self, picks):
        contract, _ = DB.compile_contract({**self.brief, 'language': picks}, B.REQUESTS[B.BAKERY])
        return contract

    def test_a_page_that_passes_today_passes_with_every_language(self):
        self.assertEqual(static.check(self.page, self.contract), [])
        for picks in every_language():
            contract = self.with_language(picks)
            page = self.page.replace(self.contract['css'], contract['css']).replace('</style>', DS.SURFACE_CSS[picks['surface']] + '</style>', 1)
            self.assertEqual(static.check(page, contract), [], picks)

    def test_the_shadow_of_the_language_is_not_counted_against_the_page(self):
        """A page may carry four shadow rules today; with the platform's own fifth it still passes, and one more of its own fails."""
        contract = self.with_language({**B.LANGUAGES[B.BAKERY], 'surface': 'raised'})
        already = sum(1 for _, d in static.rules_of(self.page) for p, v in d if p == 'box-shadow' and v != 'none')
        def codes(own):
            extra = ''.join(f'.x{i}{{box-shadow:0 0 var(--space-8) var(--color-border)}}' for i in range(own - already))
            page = self.page.replace(self.contract['css'], contract['css']).replace('</style>', DS.SURFACE_CSS['raised'] + extra + '</style>', 1)
            return [f['code'] for f in static.check(page, contract)]
        self.assertNotIn('SHADOW_EVERYWHERE', codes(4))
        self.assertIn('SHADOW_EVERYWHERE', codes(5))

    def test_a_size_or_a_corner_written_as_its_value_is_on_the_scale_of_its_own_contract_only(self):
        contract = self.with_language(B.LANGUAGES[B.GYM] | {'corners': 'round'})
        css = '.a{font-size:80px;padding:20px;border-radius:20px}.b{border-radius:8px}'
        def codes(c):
            return {f['code'] for f in static.check(f'<style>{c["css"]}{css}</style>', c)}
        self.assertFalse(codes(contract) & {'PX_OFF_SCALE', 'RADIUS_OFF'})
        self.assertLessEqual({'PX_OFF_SCALE', 'RADIUS_OFF'}, codes(self.contract))


class TheRendererVersion(unittest.TestCase):
    def test_a_change_to_how_a_language_draws_a_box_is_another_version(self):
        real = pathlib.Path.read_bytes
        with mock.patch.object(pathlib.Path, 'read_bytes', lambda p: real(p) + (b'x' if p.name == 'design_system.py' else b'')):
            changed = R.renderer_version()
        self.assertEqual(R.renderer_version(), R.RENDERER_VERSION)
        self.assertNotEqual(changed, R.RENDERER_VERSION)


class WithTheFlagOff(unittest.TestCase):
    def test_the_contracts_are_mains_and_nobody_is_asked(self):
        for name in B.REQUESTS:
            for flag in ('off', None):
                env = {} if flag is None else {FLAG: flag}
                with mock.patch.dict(os.environ):
                    os.environ.pop(FLAG, None)
                    Provider.reset(**B.answers(name, language=False))
                    engine, _ = crew_engine(B.REQUESTS[name], gate=True, **env)
                    files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(B.REQUESTS[name]))}
                self.assertEqual(engine.site_route.contract_fp, MAIN[name])
                said = json.dumps([Provider.log, Provider.design_log], ensure_ascii=False)
                self.assertNotIn('language_rule', said)
                self.assertNotIn('design_language', said)
                self.assertNotIn('language_source', SC.report(engine)['crew'])
                self.assertFalse([css for css in DS.SURFACE_CSS.values() if css in files[R.PAGE]])

    def test_a_language_nobody_asked_for_is_still_an_unknown_key(self):
        from tests.test_site_crew_brief import OFFERED_OUTLINE, SHEET
        def codes(**kw):
            return [(p['path'], p['code']) for p in DB.validate(B.brief(B.LAW), sheet=SHEET, offered=OFFERED_OUTLINE, script='hebrew', **kw)]
        self.assertEqual(codes(), [('language', 'SCHEMA_SHAPE')])
        self.assertEqual(codes(language=True), [])

    def test_an_unknown_value_raises_for_the_crews_builds_and_touches_no_other(self):
        for bad in ('on', 'all', 'true', ''):
            with self.assertRaises(ValueError, msg=bad):
                crew_engine(B.REQUESTS[B.LAW], **{FLAG: bad})
            with self.assertRaises(ValueError, msg=bad):           # the code builder's crew, before the engine is touched
                T.run_worker(env={**T.CREW_ON, FLAG: bad})
            self.assertEqual(T.roles(), [])
        engine, _ = crew_engine(B.REQUESTS[B.LAW], account='usr_someone_else', **{FLAG: 'typo'})
        self.assertIsNone(engine.generator.art_director)

    def test_another_account_never_gets_it(self):
        engine, _ = crew_engine(B.REQUESTS[B.LAW], account='usr_someone_else', **{FLAG: 'owner'})
        self.assertIsNone(engine.generator.art_director)


class AResumedBuildKeepsItsLanguage(unittest.TestCase):
    def test_a_stored_choice_this_code_no_longer_has_is_settled_for_the_developer_too(self):
        _, spec, _ = build(B.BAKERY)
        stored = spec.to_dict()
        brief = next(r for r in stored['requirements'] if r['id'] == 'DESIGN-BRIEF')
        self.assertIn('"density": "airy"', brief['text'])
        brief['text'] = brief['text'].replace('"density": "airy"', '"density": "spacious"')
        Provider.reset(**{k: v for k, v in B.answers(B.BAKERY).items() if k != 'art_director'})
        again, _ = crew_engine(B.REQUESTS[B.BAKERY], gate=True, **{FLAG: 'owner'})
        again.generator.generate(ProductSpec.from_dict(stored))
        settled = {**B.LANGUAGES[B.BAKERY], 'density': DS.LANGUAGE_BY_DIRECTION['warm']['density']}
        self.assertEqual(again.site_route.contract['language'], settled)
        for call in Provider.design_log:
            self.assertEqual(call['user']['design_language'], DS.language_lines(settled))

    def test_the_brief_in_the_spec_restores_the_same_contract_with_no_call_even_with_the_flag_off(self):
        engine, spec, files = build(B.BAKERY)
        for flag in ('owner', 'off'):
            Provider.reset(**{k: v for k, v in B.answers(B.BAKERY).items() if k != 'art_director'})
            again, _ = crew_engine(B.REQUESTS[B.BAKERY], gate=True, **{FLAG: flag})
            page = {f.path: f.content for f in again.generator.generate(copy.deepcopy(spec))}[R.PAGE]
            self.assertEqual(again.site_route.contract, engine.site_route.contract)
            self.assertEqual(page, files[R.PAGE])
            self.assertNotIn('art_director', [c['role'] for c in Provider.log])


class WhoeverChangesThePageIsToldTheLanguage(unittest.TestCase):
    def test_the_reviewer_and_the_developers_two_revisions(self):
        engine, _, _ = build(B.GYM)
        words = DS.language_lines(B.LANGUAGES[B.GYM])
        self.assertEqual(Provider.review_log[0]['user']['design_language'], words)
        developer, css = engine.generator.developer, engine.site_design['css']
        old = B.STYLE['opening']
        edit = {'edits': [{'group': 'opening', 'old': old, 'new': old + '.hero h1{letter-spacing:.01em}'}]}
        Provider.script.update(developer_revision=[edit], developer_review_return=[edit])
        developer.revise(css, [{'acceptance_id': 'gate-APPLE', 'message': 'x'}])
        developer.revise_review(css, [{'group': 'opening', 'problem': 'x', 'change': 'y'}])
        asked = {c['role']: c['user'].get('design_language') for c in Provider.design_log}
        self.assertEqual((asked['developer_revision'], asked['developer_review_return']), (words, words))

    def test_the_screenshot_reviewer_of_the_code_builder_is_told_and_nobody_without_a_language(self):
        from omni_prod.site_content.crew_review import payload_for
        with_one = payload_for(B.brief(B.GYM), [], [])
        self.assertEqual(with_one['design_language'], DS.language_lines(B.LANGUAGES[B.GYM]))
        self.assertNotIn('design_language', payload_for(B.brief(B.GYM, language=False), [], []))


class TheCodeBuildersCrew(unittest.TestCase):
    """The real worker job (tests/test_site_crew_code.py) on the owner's real brief: an app the content route refuses."""
    ENV = {**T.CREW_ON, FLAG: 'owner'}
    PICKS = {'type': 'dramatic', 'density': 'airy', 'corners': 'round', 'surface': 'raised', 'motion': 'still'}

    def test_the_code_builder_gets_the_language_in_its_contract(self):
        _, engine, outcome = T.run_worker(env=self.ENV, briefs=[T.code_brief(language=self.PICKS)])
        self.assertEqual((outcome, T.roles()), ('ready', ['art_director', 'architect', 'generator']))
        self.assertEqual(engine.apple_gate.contract['language'], self.PICKS)
        self.assertEqual({v['by'] for v in SC.report(engine)['crew']['language_source'].values()}, {'art_director'})
        self.assertIn('type: dramatic', T.calls('generator')[0]['user'])
        # raised: the gate counts shadow rules, so the builder is asked for one shared rule
        self.assertIn('one CSS rule whose selector lists every card, panel, form and quote', T.calls('generator')[0]['user'])

    def test_only_a_raised_language_asks_for_the_shared_shadow_rule(self):
        for surface in DS.LANGUAGE['surface']:
            contract = {'language': {**self.PICKS, 'surface': surface}}
            said = '\n'.join(C._language_rules(contract))
            self.assertEqual('one CSS rule whose selector' in said, surface == 'raised', surface)

    def test_a_brief_with_no_language_costs_no_correction(self):
        _, engine, outcome = T.run_worker(env=self.ENV)
        self.assertEqual((outcome, T.roles()), ('ready', ['art_director', 'architect', 'generator']))
        self.assertEqual(engine.apple_gate.contract['language'], DS.LANGUAGE_BY_DIRECTION['warm'])

    def test_a_resumed_build_keeps_it_with_the_flag_off(self):
        _, first, _ = T.run_worker(env=self.ENV, briefs=[T.code_brief(language=self.PICKS)])
        store = T.Store()
        _, engine, outcome = T.run_worker(env=T.CREW_ON, resume_from=(store, T.spec_checkpoint(first, store)))
        self.assertEqual((outcome, T.roles()), ('ready', ['generator']))
        self.assertEqual(engine.apple_gate.contract, first.apple_gate.contract)


if __name__ == '__main__':
    unittest.main()
