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
from tests import design_language_wishes as L
from omni_prod.site_content import language_wishes as W
from tests import test_site_crew_code as T
from tests.test_site_crew_route import Provider, crew_engine

FLAG = 'OMNI_SITE_DESIGN_LANGUAGE'
STEPS = ('--text-', '--space-', '--radius', '--motion-')
# main 4ea58453, these three requests, the same stubbed answers: the contracts of the pages main builds
MAIN = {B.LAW: 'eb43e5f05a79a32d', B.BAKERY: '58bd0505dd12c133', B.GYM: 'b0d326ba2372b194'}


def build(name, *, flag='owner', answer=None, request=None, **env):
    request = request or B.REQUESTS[name]
    said = B.answers(name, language=flag == 'owner')
    if answer is not None:
        said['art_director'] = answer
    Provider.reset(**said)
    engine, _ = crew_engine(request, gate=True, **{FLAG: flag, **env})
    spec = engine.architect.create_spec(request)
    return engine, spec, {f.path: f.content for f in engine.generator.generate(spec)}


def steps(engine) -> dict:
    return {k: v for k, v in engine.site_route.contract['tokens'].items() if k.startswith(STEPS)}


def words_of(language, background='#ffffff') -> list[str]:
    return DS.language_values(language, background)['words']


def asking(name, words='', *, style=None, delegated=False) -> str:
    """The request with the customer's own words added to it, and the approved style changed."""
    head, mark, brief = B.REQUESTS[name].partition('--- Approved project brief')
    if style:
        brief = re.sub(r'Design: style \w+;', f'Design: style {style};', brief, count=1)
    if delegated:
        brief = brief.rstrip('\n') + "\nChosen by 148AI on the user's behalf (recommended defaults): font, style.\n"
    return f'{head.rstrip()}\n{words}\n{mark}{brief}'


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
            self.assertEqual(call['user']['design_language'], words_of(B.LANGUAGES[B.BAKERY]))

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
                self.assertEqual((crew['calls'], {v['by'] for v in crew['language_source'].values()}), (1, {'style'}))

    def test_a_brief_with_no_language_at_all_builds(self):
        engine, _, _ = build(B.LAW, answer=[B.brief(B.LAW, language=False)])
        self.assertEqual(engine.site_route.contract['language'], DS.LANGUAGE_BY_DIRECTION['formal'])

    def test_a_good_choice_beside_a_bad_one_stays_and_the_evidence_says_who_chose(self):
        answer = {**B.brief(B.LAW, language=False), 'language': {'type': 'dramatic', 'corners': 'spiky'}}
        engine, _, _ = build(B.LAW, answer=[answer])
        self.assertEqual(engine.site_route.contract['language'], {**DS.LANGUAGE_BY_DIRECTION['formal'], 'type': 'dramatic'})
        source = {a: v['by'] for a, v in SC.report(engine)['crew']['language_source'].items()}
        self.assertEqual(source, {**dict.fromkeys(DS.LANGUAGE_AXES, 'style'), 'type': 'art_director'})

    def test_a_correction_does_not_turn_a_filled_choice_into_the_directors(self):
        good = B.brief(B.LAW, language=False)
        Provider.reset(**{**B.answers(B.LAW), 'art_director': [{**good, 'quote': 'מילים שהלקוח לא כתב'}], 'art_director_correction': [good]})
        engine, _ = crew_engine(B.REQUESTS[B.LAW], gate=True, **{FLAG: 'owner'})
        engine.architect.create_spec(B.REQUESTS[B.LAW])
        self.assertNotIn('language', Provider.log[1]['user']['your_brief'])
        self.assertEqual({v['by'] for v in engine.site_report['crew']['language_source'].values()}, {'style'})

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
                          'surface': ('art_director', 'ראשון'), 'motion': ('style', '')})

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

    def test_a_language_with_no_shadow_of_its_own_gets_no_extra_one(self):
        for surface, background in (('flat', None), ('outlined', None), ('raised', '#0c1016')):
            ink = {'palette': B.BRIEFS[B.GYM]['palette']} if background else {}
            contract, _ = DB.compile_contract({**self.brief, **ink, 'language': {**B.LANGUAGES[B.BAKERY], 'surface': surface}}, B.REQUESTS[B.BAKERY])
            css = contract['css'] + contract['language_values']['surface_css']
            def codes(own):
                return [f['code'] for f in static.check('<style>' + css + '.x{box-shadow:0 0 var(--space-8) var(--color-border)}' * own + '</style>', contract)]
            self.assertNotIn('SHADOW_EVERYWHERE', codes(4), surface)
            self.assertIn('SHADOW_EVERYWHERE', codes(5), surface)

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


class WhatTheCustomerDecided(unittest.TestCase):
    """The customer's own words, then the art director, then the style they approved, then the direction."""

    def language(self, name, answer=None, **ask):
        engine, _, _ = build(name, answer=[answer or B.brief(name, language=False)], request=asking(name, **ask))
        crew = SC.report(engine)['crew']
        self.assertEqual(crew['calls'], 1)
        return engine.site_route.contract['language'], crew['language_source']

    def test_their_words_win_over_the_default_and_over_the_art_director(self):
        warm = DS.LANGUAGE_BY_DIRECTION['warm']
        self.assertEqual((warm['corners'], warm['surface']), ('round', 'raised'))
        for words, quoted in (('A website with sharp corners only, no shadows', ('sharp corners', 'no shadows')),
                              ('אני רוצה אתר עם פינות חדות, בלי צללים', ('פינות חדות', 'בלי צללים'))):
            for answer in (None, B.brief(B.BAKERY)):                # the director said nothing; the director said round and raised
                with self.subTest(words=words, director=bool(answer)):
                    got, source = self.language(B.BAKERY, answer, words=words)
                    self.assertEqual(got, {**warm, 'corners': 'square', 'surface': 'outlined'})
                    self.assertEqual((source['corners'], source['surface']),
                                     ({'by': 'customer', 'why': quoted[0]}, {'by': 'customer', 'why': quoted[1]}))
        self.assertEqual(Provider.log[0]['user']['language_from_customer']['stated']['corners']['allowed'], ['square'])

    def test_a_choice_their_words_allow_stays_the_directors(self):
        answer = {**B.brief(B.BAKERY), 'language': {**B.LANGUAGES[B.BAKERY], 'surface': 'flat'}}
        got, source = self.language(B.BAKERY, answer, words='בלי צללים')
        self.assertEqual((got['surface'], source['surface']['by']), ('flat', 'art_director'))

    def settled(self, text, brief):
        """(picks, who chose) of the director's answer to a request that holds `text`; no build."""
        from omni_prod.site_content.art_director import ArtDirector
        director = ArtDirector(None, language=True)
        director.approved = asking(B.GYM, text)
        got = director._settled({**B.brief(B.GYM, language=False), **brief})
        self.assertNotIn('language_wishes', got)
        return got['language'], director.language_source

    def test_a_wish_is_kept_by_a_right_director_and_never_turned_round_under_a_wrong_or_silent_one(self):
        plain, _ = self.settled('', {})
        for text, axis, leaves, quote in L.WISHES:
            opposite = next(n for n in DS.LANGUAGE[axis] if n not in leaves)
            wish = {axis: {'choices': leaves, 'quote': quote}}
            with self.subTest(text=text):
                for said in ({}, {'language': {axis: opposite}}):              # the wish is understood; the pick beside it is not there, or wrong
                    got, source = self.settled(text, {**said, 'language_wishes': wish})
                    self.assertIn(got[axis], leaves)
                    if said:
                        self.assertEqual(source[axis]['by'], 'customer')
                right, _ = self.settled(text, {'language': {axis: leaves[-1]}, 'language_wishes': wish})
                self.assertEqual(right[axis], leaves[-1])
                read = L.NET.get(text, {})
                for said, before in (({}, plain[axis]), ({'language': {axis: opposite}}, opposite), ({'language': {axis: leaves[-1]}}, leaves[-1])):
                    got, _ = self.settled(text, said)                          # no wish written: the net reads it rightly, or not at all
                    self.assertTrue(got[axis] in leaves if axis in read else got[axis] == before, (said, got[axis]))
                self.assertEqual({a: w['allowed'] for a, w in W.stated(asking(B.GYM, text)).items()}, read)

    def test_a_sentence_about_the_business_says_nothing_about_the_design(self):
        self.assertGreaterEqual(len(L.BUSINESS), 40)
        plain, _ = self.settled('', {})
        for text in L.BUSINESS:
            with self.subTest(text=text):
                self.assertEqual(W.stated(asking(B.GYM, text)), {})
                self.assertEqual(self.settled(text, {})[0], plain)
                for picks in B.LANGUAGES.values():                             # right or wrong, the director's five stay as they are
                    got, source = self.settled(text, {'language': picks, 'language_wishes': {}})
                    self.assertEqual((got, {v['by'] for v in source.values()}), (picks, {'art_director'}))

    def test_only_a_wish_with_the_customers_own_words_counts(self):
        text, picks = 'We hate  rounded “corners”', B.LANGUAGES[B.BAKERY]
        self.assertEqual(picks['corners'], 'round')
        def corners(wish):
            got, source = self.settled(text, {'language': picks, 'language_wishes': wish})
            return got['corners'], source['corners']
        self.assertEqual(corners({'corners': {'choices': ['square'], 'quote': 'Hate rounded "corners".'}}),
                         ('square', {'by': 'customer', 'why': 'hate rounded "corners'}))
        for wish in ({'corners': {'choices': ['square'], 'quote': 'sharp corners please'}},                       # not their words
                     {'corners': {'choices': ['square'], 'quote': 'ate rounded'}}, {'corners': {'choices': ['square'], 'quote': 'rounded'}},
                     {'corners': {'choices': ['square'], 'quote': ''}}, {'corners': {'choices': ['square']}}, {'corners': {'quote': 'hate rounded'}},
                     {'corners': {'choices': ['pointy'], 'quote': 'hate rounded'}}, {'corners': {'choices': [], 'quote': 'hate rounded'}},
                     {'corners': {'choices': [['square']], 'quote': 'hate rounded'}}, {'corners': {'choices': 'square', 'quote': 'hate rounded'}},
                     {'corners': 'square'}, {'colour': {'choices': ['red'], 'quote': 'hate rounded'}}, [], 'square', None, 7):
            self.assertEqual(corners(wish)[0], 'round', wish)

    def test_the_director_is_asked_and_the_wish_reaches_the_page_and_nothing_else(self):
        answer = {**B.brief(B.BAKERY), 'language_wishes': {'corners': {'choices': ['square'], 'quote': 'I hate rounded corners'}}}
        got, source = self.language(B.BAKERY, answer, words='I hate rounded corners')
        self.assertEqual((got['corners'], source['corners']), ('square', {'by': 'customer', 'why': 'i hate rounded corners'}))
        self.assertIn('language_wishes', Provider.log[0]['user']['shape'])
        engine, spec, files = build(B.BAKERY, answer=[answer], request=asking(B.BAKERY, 'I hate rounded corners'))
        self.assertNotIn('language_wishes', json.dumps(spec.to_dict()) + files[R.PAGE])

    def test_a_correction_keeps_the_wishes_of_the_first_answer(self):
        first = {'corners': {'choices': ['square'], 'quote': 'hate rounded corners'}}
        self.assertEqual(DS.carry_language({'language_wishes': first}, {})['language_wishes'], first)
        again = {'corners': {'choices': ['soft'], 'quote': 'x y'}, 'motion': {'choices': ['still'], 'quote': 'a b'}}
        self.assertEqual(DS.carry_language({'language_wishes': first}, {'language_wishes': again})['language_wishes'], again)

    def test_a_wish_the_director_quotes_wins_over_the_one_sentence_the_code_reads(self):
        rounded = {'corners': {'choices': L.ROUND, 'quote': 'just kidding, rounded'}}
        for picks in ({}, {'corners': 'square'}, {'corners': 'soft'}):
            got, source = self.settled(L.TAKEN_BACK, {'language': picks, 'language_wishes': rounded})
            self.assertIn(got['corners'], L.ROUND)
        for text, quote in (*L.TAKEN_BACK_TOO, *L.STILL_BACK):
            self.assertIn(self.settled(text, {'language_wishes': {'corners': {'choices': L.ROUND, 'quote': quote}}})[0]['corners'], L.ROUND, text)
        for wishes in ({}, {'corners': {'choices': L.ROUND, 'quote': 'rounded corners please'}}):       # silent, or words that are not theirs
            self.assertEqual(self.settled(L.TAKEN_BACK, {'language_wishes': wishes})[0]['corners'], 'square')
        for shared in L.ROUND:
            got, _ = self.settled('A website with rounded corners.', {'language': {'corners': 'square'}, 'language_wishes': {
                'corners': {'choices': [shared, 'square'], 'quote': 'rounded corners'}}})
            self.assertEqual(got['corners'], shared)                # the one name both readings leave open

    def test_a_change_to_sharp_that_is_confirmed_stays_and_one_changed_back_does_not(self):
        for text, quote, wanted in (('A website with rounded corners. Actually sharp. {}', 'actually sharp', (('Not rounded', True), ('Soft looks too childish', True), ('No wait, rounded', False))),
                                    ('אתר עם פינות עגולות. בעצם ישרות. {}', 'בעצם ישרות', (('לא עגול', True), ('עגול נראה ילדותי מדי', True), ('לא, עגול', False), ('למה לא עגול', False)))):
            for said, square in wanted:
                got = self.settled(text.format(said), {'language_wishes': {'corners': {'choices': ['square'], 'quote': quote}}})[0]['corners']
                self.assertEqual(got == 'square', square, said)

    def test_a_wrong_director_does_not_turn_a_clear_wish_round(self):
        for text, quote in L.WRONG_DIRECTOR:
            for picks in ({}, {'corners': 'round'}):
                with self.subTest(text=text, picks=picks):
                    wish = {'corners': {'choices': ['round'], 'quote': quote}}
                    self.assertEqual(W.quoted({'language_wishes': wish}, asking(B.GYM, text))['corners']['allowed'], ['round'])      # their words, wrongly used
                    self.assertEqual(self.settled(text, {'language': picks, 'language_wishes': wish})[0]['corners'], 'square')

    def test_a_look_in_an_answer_that_may_be_theirs_leaves_the_axis_to_the_director(self):
        for request, line in (('A bakery in Haifa. A website with sharp corners.', 'Initial content: New text: fresh bread daily. And rounded corners, not sharp'),
                              ('מאפייה בחיפה. אתר עם פינות חדות.', 'Screens: דף אחד, ובסוף החלטנו על פינות עגולות')):
            prompt = f'{request}\n\n{W.Fx.BRIEF_MARKER} (binding; fingerprint 0123456789abcdef) ---\n'
            self.assertEqual(W.decided({}, prompt)['corners']['allowed'], ['square'])
            self.assertEqual(W.decided({}, prompt + line + '\n'), {}, line)                       # the director's own pick stands, right or wrong
            said = {'language_wishes': {'corners': {'choices': ['round'], 'quote': line.rpartition(' ')[0].partition(': ')[2]}}}
            self.assertEqual(W.quoted(said, prompt + line + '\n'), {})                             # and it is still no quote

    def test_a_label_or_a_value_148ai_wrote_is_not_the_customers_words(self):
        brief = f'{L.CLEAR}\n\n{W.Fx.BRIEF_MARKER} (binding; fingerprint 0123456789abcdef) ---\n'
        ours = 'Audience: Customers / the public\nMain action: Actually rounded buttons\nScreens: One soft page\nInitial content: Actually rounded cards\n'
        for prompt in (brief + ours, brief.replace(L.CLEAR, 'A bakery.') + ours):
            for quote in ('main action', 'customers / the public', 'actually rounded buttons', 'one soft page', 'initial content', 'actually rounded cards'):
                self.assertEqual(W.quoted({'language_wishes': {'corners': {'choices': ['round'], 'quote': quote}}}, prompt), {}, quote)
        theirs = brief.replace(L.CLEAR, 'A bakery.') + 'Visual references (inspiration only): soft rounded shapes\n'
        said = {'language_wishes': {'corners': {'choices': ['round'], 'quote': 'soft rounded shapes'}}}
        self.assertEqual(W.quoted(said, theirs)['corners']['allowed'], ['round'])
        self.assertEqual(W.quoted(said, theirs + "Chosen by 148AI on the user's behalf (recommended defaults): references, style.\n"), {})
        self.assertEqual(W.decided(said, brief + 'Visual references (inspiration only): actually soft rounded shapes\n')['corners']['allowed'], ['square'])

    def test_an_axis_named_twice_is_read_only_when_both_agree(self):
        for text, wanted in (('A site with sharp corners, no shadows. I hate rounded corners', {'surface': L.NO_SHADOW}),
                             ('A site with sharp corners, no shadows.\nA website with rounded corners', {'surface': L.NO_SHADOW}),
                             ('A site with sharp corners, no shadows.\nA website with no rounded corners', {'corners': L.SHARP, 'surface': L.NO_SHADOW}),
                             ('A site with no shadows but with sharp corners', {'corners': L.SHARP, 'surface': L.NO_SHADOW}),
                             ('A site with sharp corners, no shadows?', {}), ('A site without shadows and sharp corners', {}),
                             (L.TAKEN_BACK, {'corners': L.SHARP})):
            self.assertEqual({a: v['allowed'] for a, v in W.stated(asking(B.GYM, text)).items()}, wanted, text)

    def test_the_approved_style_sets_what_the_director_left_out(self):
        seen = {}
        for style, stands_for in DS.LANGUAGE_BY_STYLE.items():
            got, source = self.language(B.GYM, style=style)
            self.assertEqual((got, {v['by'] for v in source.values()}), (stands_for, {'style'}))
            self.assertEqual(Provider.log[0]['user']['language_from_customer']['style'], {'name': style, 'stands_for': stands_for})
            seen[style] = got
        from omni_prod.discovery import BY_ID
        self.assertEqual(set(seen), {o.value for o in BY_ID['style'].options})
        for a, b in itertools.combinations(seen, 2):                # "Style sets spacing, corners, shadows": each says something else
            self.assertGreaterEqual(sum(seen[a][k] != seen[b][k] for k in DS.LANGUAGE_AXES), 2, f'{a} and {b}')

    def test_a_style_148ai_chose_for_them_leaves_it_to_the_direction(self):
        got, source = self.language(B.GYM, style='formal', delegated=True)
        self.assertEqual((got, {v['by'] for v in source.values()}), (DS.LANGUAGE_BY_DIRECTION['bold'], {'direction'}))


class OnThePage(unittest.TestCase):
    def test_a_raised_box_on_a_dark_page_gets_a_line_and_no_glow(self):
        picks = {**B.LANGUAGES[B.GYM], 'surface': 'raised'}
        engine, _, files = build(B.GYM, answer=[{**B.brief(B.GYM), 'language': picks}])
        values = engine.site_route.contract['language_values']
        self.assertEqual(engine.site_route.contract['language']['surface'], 'raised')
        self.assertNotIn('box-shadow', values['surface_css'])
        self.assertIn('border-color:var(--color-border)', values['surface_css'])
        self.assertIn(values['surface_css'], files[R.PAGE])
        self.assertIn('no shadow, because the page is dark', values['words'][3])
        self.assertIn('box-shadow', build(B.BAKERY)[0].site_route.contract['language_values']['surface_css'])

    def test_the_developers_stylesheet_comes_after_the_surface_of_the_language(self):
        for name in B.REQUESTS:
            engine, _, files = build(name)
            surface = engine.site_route.contract['language_values']['surface_css']
            self.assertLess(files[R.PAGE].index(surface), files[R.PAGE].index(B.STYLE['opening']), name)


class AResumedBuildKeepsItsLanguage(unittest.TestCase):
    def later_release(self):
        """A release that edits what `round` and `raised` mean and says `airy` in other words."""
        edited = copy.deepcopy(DS.LANGUAGE)
        edited['corners']['round'] = ('very round corners', {'--radius': '24px'})
        edited['density']['airy'] = ('a lot of air', {'--space-96': 'clamp(96px, 12vw, 160px)'})
        return mock.patch.multiple(DS, LANGUAGE=edited, SURFACE_CSS={**DS.SURFACE_CSS, 'raised': '.card{border:0}'})

    def test_a_later_release_does_not_change_or_stop_a_build_that_started(self):
        engine, spec, files = build(B.BAKERY)
        with self.later_release():
            Provider.reset(**{k: v for k, v in B.answers(B.BAKERY).items() if k != 'art_director'})
            again, _ = crew_engine(B.REQUESTS[B.BAKERY], gate=True, **{FLAG: 'owner'})
            page = {f.path: f.content for f in again.generator.generate(copy.deepcopy(spec))}[R.PAGE]
            self.assertEqual(static.check(page, again.site_route.contract), [])
            for call in Provider.design_log:
                self.assertEqual(call['user']['design_language'], engine.site_route.contract['language_values']['words'])
            self.assertEqual(build(B.BAKERY)[0].site_route.contract['tokens']['--radius'], '24px')       # a new build gets the new one
        self.assertEqual((again.site_route.contract, page), (engine.site_route.contract, files[R.PAGE]))

    def test_the_director_cannot_write_the_values(self):
        answer = {**B.brief(B.BAKERY), 'language_values': {'tokens': {'--radius': '99px'}, 'words': [], 'surface_css': ''}}
        engine, _, _ = build(B.BAKERY, answer=[answer])
        self.assertEqual(engine.site_route.contract, build(B.BAKERY)[0].site_route.contract)

    def test_a_stored_choice_this_code_no_longer_has_is_settled_for_the_developer_too(self):
        _, spec, _ = build(B.BAKERY)
        stored = spec.to_dict()
        brief = next(r for r in stored['requirements'] if r['id'] == 'DESIGN-BRIEF')
        self.assertIn('"density": "airy"', brief['text'])
        head, body = brief['text'].split('\n', 1)
        body = {k: v for k, v in json.loads(body).items() if k != 'language_values'}          # stored without its values
        body['language']['density'] = 'spacious'
        brief['text'] = head + '\n' + json.dumps(body, ensure_ascii=False)
        Provider.reset(**{k: v for k, v in B.answers(B.BAKERY).items() if k != 'art_director'})
        again, _ = crew_engine(B.REQUESTS[B.BAKERY], gate=True, **{FLAG: 'owner'})
        again.generator.generate(ProductSpec.from_dict(stored))
        settled = {**B.LANGUAGES[B.BAKERY], 'density': DS.LANGUAGE_BY_DIRECTION['warm']['density']}
        self.assertEqual(again.site_route.contract['language'], settled)
        for call in Provider.design_log:
            self.assertEqual(call['user']['design_language'], words_of(settled))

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
        words = words_of(B.LANGUAGES[B.GYM])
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
        self.assertEqual(with_one['design_language'], words_of(B.LANGUAGES[B.GYM]))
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
        # raised on this brief's dark brown page: a quiet line, and no shadow to ask for
        self.assertIn('no shadow, because the page is dark', T.calls('generator')[0]['user'])
        self.assertNotIn('one CSS rule whose selector', T.calls('generator')[0]['user'])

    def test_only_a_raised_language_asks_for_the_shared_shadow_rule(self):
        for surface in DS.LANGUAGE['surface']:
            picks = {**self.PICKS, 'surface': surface}
            contract = {'language': picks, 'language_values': DS.language_values(picks, '#ffffff')}
            said = '\n'.join(C._language_rules(contract))
            self.assertEqual('one CSS rule whose selector' in said, surface == 'raised', surface)

    def test_a_brief_with_no_language_costs_no_correction(self):
        _, engine, outcome = T.run_worker(env=self.ENV)
        self.assertEqual((outcome, T.roles()), ('ready', ['art_director', 'architect', 'generator']))
        self.assertEqual(engine.apple_gate.contract['language'], DS.LANGUAGE_BY_DIRECTION['warm'])

    def test_the_customers_words_win_on_the_code_builder_too(self):
        with mock.patch.object(W, 'customer_words', lambda prompt: 'אתר עם פינות חדות, בלי צללים'):
            _, engine, outcome = T.run_worker(env=self.ENV, briefs=[T.code_brief(language=self.PICKS)])
        self.assertEqual(outcome, 'ready')
        self.assertEqual(engine.apple_gate.contract['language'], {**self.PICKS, 'corners': 'square', 'surface': 'outlined'})

    def test_a_later_release_does_not_stop_a_resumed_build(self):
        _, first, _ = T.run_worker(env=self.ENV, briefs=[T.code_brief(language=self.PICKS)])
        store = T.Store()
        with AResumedBuildKeepsItsLanguage.later_release(self):
            _, engine, outcome = T.run_worker(env=self.ENV, resume_from=(store, T.spec_checkpoint(first, store)))
        self.assertEqual((outcome, T.roles()), ('ready', ['generator']))
        self.assertEqual(engine.apple_gate.contract, first.apple_gate.contract)

    def test_a_resumed_build_keeps_it_with_the_flag_off(self):
        _, first, _ = T.run_worker(env=self.ENV, briefs=[T.code_brief(language=self.PICKS)])
        store = T.Store()
        _, engine, outcome = T.run_worker(env=T.CREW_ON, resume_from=(store, T.spec_checkpoint(first, store)))
        self.assertEqual((outcome, T.roles()), ('ready', ['generator']))
        self.assertEqual(engine.apple_gate.contract, first.apple_gate.contract)


if __name__ == '__main__':
    unittest.main()
