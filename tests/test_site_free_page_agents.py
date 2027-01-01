"""2027-01-01, the owner: the agents of the free design path are precise. The page writer gets the craft of a free page and no template,
the director composes (first screen, layout of each section, sizes), only colours the customer stated are locked, and the customer's own
logo is told once, shown, seen in a real browser and stands in the browser tab. Every other product keeps its prompts.

The real install of the route, the real prompts, the real logo probe in Chromium. The only double is the model's answer.
"""
import copy
import json
import os
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

from omni_prod import autonomous_agents as AA  # noqa: E402
from omni_prod import logo_picker as LP  # noqa: E402
from omni_prod import skill_selection as SS  # noqa: E402
from omni_prod import skills_runtime as SR  # noqa: E402
from omni_prod.brand_logo import palette as LOGO_PALETTE  # noqa: E402
from omni_prod.g_apple import contract as GC  # noqa: E402
from omni_prod.product_review import ProductReviewExecutor  # noqa: E402
from omni_prod.site_art import EngineArt  # noqa: E402
from omni_prod.site_content import art_director as AD  # noqa: E402
from omni_prod.site_content import crew_stage as CS  # noqa: E402
from omni_prod.site_content import design_brief as DB  # noqa: E402
from omni_prod.site_content import free_page_logo as FPL  # noqa: E402
from omni_prod.site_content import free_page_skills as FPK  # noqa: E402
from omni_prod.site_content import full_page as FP  # noqa: E402
from tests import test_site_art_plan as P  # noqa: E402
from tests import test_site_full_page as F  # noqa: E402

CUSTOMER = P.PROMPT                                   # its Design line: requested colour description 'כחול ים, חול'
KIT_PALETTE = {'primary': '#7a1f3d', 'accent': '#8a3b08', 'background': '#fff8f2', 'ink': '#1c1917'}


def design(clause: str, font: str = "'Heebo', system-ui, sans-serif (chosen by 148AI, not by the customer: x; load it from Google Fonts with a system fallback)") -> str:
    head, _, tail = CUSTOMER.partition('Design: ')
    return head + f'Design: style clean; {clause}; font {font}; define these as CSS custom properties.\n' + tail.split('\n', 1)[1]


PLATFORM = design('primary colour #9a3412; palette #9a3412, #a16207, #fffbeb, #1c1917 (primary, accent, background, text: the "hearth" palette '
                  'of the restaurants category -- the customer stated no colour)')
LOGO = design(LOGO_PALETTE.colours_clause(KIT_PALETTE))
STATED = design("primary colour #9a3412; palette #9a3412, #a16207, #fffbeb, #1c1917; requested colour description '#9a3412, #a16207, #fffbeb, #1c1917'")


class Said:
    """The model's gateway (the only double): keeps what it was sent and answers from a list."""

    def __init__(self, *answers):
        self.calls, self.answers, self.last_usage = [], list(answers), None

    def complete_json(self, **kw):
        self.calls.append(kw)
        return copy.deepcopy(self.answers.pop(0) if len(self.answers) > 1 else self.answers[0])


PAGE_ANSWER = {'files': [{'path': 'public/index.html', 'content': F.PAGE}]}


def installed(**extra):
    """The route installed on a real generator and a real product review, as the worker does."""
    writer = AA.GeneratorAgent(Said(PAGE_ANSWER), SS.SkillContext())
    core = SimpleNamespace(generator=writer, architect=None, executor=ProductReviewExecutor(SimpleNamespace()), design_contract=None,
                           repository_transform=None)
    with F.env():
        FP.install(core, prompt=F.PROMPT, route=FP_ROUTE())
    for name, value in extra.items():
        setattr(core, name, value)
    return core, writer


def FP_ROUTE():
    from omni_prod import site_content as SC
    return SC.decide(F.PROMPT, F.request(), year='2026')


class TheWriterOfAFreePage(unittest.TestCase):
    def test_it_is_told_the_craft_and_no_template(self):
        core, writer = installed()
        core.generator.generate(core.architect.create_spec(F.PROMPT))
        system = writer.gateway.calls[0]['system']
        self.assertEqual(system, FPK.writer_prompt())
        for key in ('visual_hierarchy', 'hebrew_typography', 'micro_interactions', 'color_theory', 'visual_consistency'):
            self.assertIn(f'skill.{key}@', system)
        for template in ('hamburger', 'position: sticky', '"Rubik"', 'grid of cards', '10-14px', 'zebra', 'pytest', 'SQL'):
            self.assertNotIn(template, system)
        old = AA._GENERATOR_BASE + SS.guidance_text('generator', SS.select('generator', 'content_site'))
        self.assertLess(len(system), len(old))                 # never a dearer call than the prompt it replaces
        record = writer.skills.evidence()['selections'][-1]
        self.assertIn('skill.free_composition', record['loaded'])
        self.assertIn('skill.visual_design', [s['skill'] for s in record['skipped']])

    def test_the_rules_of_truth_safety_and_access_stay(self):
        system = FPK.writer_prompt()
        by_key = {s.key: s.guidance for s in SR.WEB_SKILLS}
        self.assertIn(by_key['skill.accessibility'], system)
        self.assertIn(by_key['skill.request_fidelity'], system)
        for kept in ('Never include a secret', 'Never call alert()', 'no placeholder and no invented fact', 'prefers-reduced-motion',
                     'never at opacity 0', 'complete with no script', '<bdi dir="ltr">', '4.5:1'):
            self.assertIn(kept, system)

    def test_every_variable_it_names_is_in_the_contract_the_page_is_checked_against(self):
        tokens = DB.compile_contract(P.brief2(), P.PROMPT)[0]['tokens']
        named = set(re.findall(r'(?<![\w-])--(?:text|motion|color|space)-[a-z0-9-]+', FPK.writer_prompt() + FP.rules_text(
            installed()[0].full_page, P.brief2())))
        self.assertGreater(len(named), 6)
        self.assertEqual(named - set(tokens), set())

    def test_its_code_reviewer_is_not_asked_for_the_template(self):
        core, _ = installed()
        review = core.executor._inner
        asked = json.dumps(review.checklist())
        self.assertNotIn('has a sticky header nav', asked)
        self.assertNotIn('grid of cards', asked)
        for kept in ('skill.request_fidelity', 'skill.accessibility', 'skill.security_basics', 'skill.text_locale', 'skill.page_copy'):
            self.assertIn(kept, asked)
        sent = Said({'findings': []})
        review._gateway = sent
        spec = SimpleNamespace(title='', summary='', requirements=(), acceptance=())
        review._llm_findings({'public/index.html': F.PAGE}, spec)
        self.assertEqual(json.loads(sent.calls[0]['user'])['checklist'], review.checklist())


class EveryOtherProduct(unittest.TestCase):
    def test_its_writer_reviewer_and_directors_are_as_they_were(self):
        """The constants of main are compared with these in the pull request; here: nothing of the free page reaches another product."""
        installed()                                                           # a free page built first in the same process changes nothing
        plain = AA.GeneratorAgent(Said(PAGE_ANSWER))
        spec = installed()[0].architect.create_spec(F.PROMPT)
        plain.generate(spec)
        self.assertEqual(plain.gateway.calls[0]['system'], AA._GENERATOR_BASE + SR.guidance_for('generator'))
        content = AA.GeneratorAgent(Said(PAGE_ANSWER), SS.SkillContext())
        content.generate(spec)
        self.assertEqual(content.gateway.calls[0]['system'],
                         AA._GENERATOR_BASE + SS.guidance_text('generator', SS.select('generator', 'content_site')))
        sent = Said({'findings': []})
        ProductReviewExecutor(SimpleNamespace(), gateway=sent)._llm_findings({}, spec)
        self.assertEqual(json.loads(sent.calls[0]['user'])['checklist'], SR.checklist_for_review())
        for system in (AD.SYSTEM, AD.CODE_SYSTEM, AD.GAME_SYSTEM):
            for word in ('first_screen', 'type_scale', 'palette_source'):
                self.assertNotIn(word, system)
        keys = {s.key for s in SR.WEB_SKILLS} | {s.key for s in SR.CREW_SKILLS}
        self.assertNotIn('skill.free_composition', keys)


def problems(brief, composed=True):
    return P.problems_of(brief, composed=composed)


class TheDirectorComposes(unittest.TestCase):
    def check(self, brief):
        return problems(brief)

    def direct(self, *answers):
        gateway = Said(*answers)
        director = AD.ArtDirector(gateway, DB.CODE)
        director.site_engine()
        return director, gateway

    def test_it_is_asked_for_a_first_screen_layouts_and_sizes(self):
        payload = AD.build_site_payload(P.sheet(), start={}, locked={}, script='hebrew', screens=P.SCREENS, functions=(), min_pictures=20,
                                        no_pictures=False, need_logo=True, need_hero=True, palette_source='platform')
        for key in DB.COMPOSITION_KEYS:
            self.assertIn(f'`{key}`', AD.SITE_SYSTEM)
            self.assertIn(key, payload['shape'])
        self.assertEqual(payload['palette_source'], 'platform')
        self.assertEqual(payload['choices']['type_sizes'], list(GC.TYPE_PX))
        with self.assertRaises(ValueError):
            AD.build_site_payload(P.sheet(), start={}, locked={}, script='hebrew', screens=None, functions=(), min_pictures=20,
                                  no_pictures=False, need_logo=True, need_hero=True, palette_source='guess')

    def test_a_weak_composition_is_named(self):
        self.assertEqual(problems(P.brief2()), [])
        good = P.brief2()
        for change, code in (
                ({'type_scale': {**good['type_scale'], 'headline': [32, 40]}}, 'HEADLINE_WEAK'),
                ({'type_scale': {**good['type_scale'], 'headline': [72, 72]}}, 'HEADLINE_CUT'),
                ({'type_scale': {**good['type_scale'], 'body': [14, 16]}}, 'TEXT_SMALL'),
                ({'type_scale': {**good['type_scale'], 'small': [13, 14]}}, 'SCHEMA_SHAPE'),
                ({'composition': good['composition'][1:]}, 'COMPOSITION_SECTIONS'),
                ({'composition': [{**row, 'layout': good['composition'][0]['layout']} for row in good['composition']]}, 'COMPOSITION_REPEATED'),
                ({'first_screen': 'נחמד'}, 'SCHEMA_SHAPE')):
            self.assertIn(code, [p['code'] for p in problems(P.brief2(**change))], change)

    def test_a_brief_kept_before_the_composition_existed_stays_valid(self):
        old = {k: v for k, v in P.brief2().items() if k not in DB.COMPOSITION_KEYS}
        self.assertEqual(problems(old, composed=False), [])
        self.assertEqual({p['path'] for p in problems(old)}, set(DB.COMPOSITION_KEYS))

    def test_a_composition_still_wrong_after_the_correction_is_left_out_loudly_and_the_build_goes_on(self):
        bad = P.brief2(type_scale={'headline': [16, 16]})
        director, gateway = self.direct(bad)
        with self.assertLogs(AD._LOG, 'WARNING') as log:
            brief = director.direct({}, check=self.check)
        self.assertEqual(len(gateway.calls), 2)
        self.assertNotIn('type_scale', brief)
        self.assertIn('composition', brief)
        self.assertTrue(director.left_out)
        self.assertIn('DESIGN_BRIEF_COMPOSITION_LEFT_OUT', log.output[0])
        self.assertEqual(problems(brief, composed=False), [])

    def test_any_other_problem_beside_it_still_refuses_the_brief(self):
        director, _ = self.direct(P.brief2(type_scale={}, direction='nowhere'))
        with self.assertRaises(AD.DesignBriefInvalid):
            director.direct({}, check=self.check)

    def test_the_writer_is_told_where_the_composition_is_and_the_sizes(self):
        text = FP.rules_text(installed()[0].full_page, P.brief2())
        self.assertIn('headline var(--text-40) / var(--text-72)', text)
        self.assertIn('`first_screen` of DESIGN-BRIEF-CODE', text)
        self.assertNotIn('`first_screen`', FP.rules_text(installed()[0].full_page, {}))


class OnlyTheCustomersColoursAreLocked(unittest.TestCase):
    def test_the_platforms_guess_and_the_logos_colours_are_not(self):
        self.assertTrue(CS.stated_colours(PLATFORM))                  # the cause: the other routes' reading calls any four colours stated
        self.assertEqual((CS.palette_source(PLATFORM), CS.engine_locked(PLATFORM)), ('platform', {}))
        self.assertEqual((CS.palette_source(LOGO), CS.engine_locked(LOGO)), ('logo', {}))

    def test_what_the_customer_stated_is(self):
        for prompt in (STATED, CUSTOMER):
            self.assertEqual(CS.palette_source(prompt), 'customer')
            self.assertTrue(CS.engine_locked(prompt))
            self.assertEqual(CS.engine_locked(prompt), CS.stated_colours(prompt))
        said = design("primary colour #9a3412; palette #9a3412; requested colour description 'the customer stated no colour'")
        self.assertEqual(CS.palette_source(said), 'customer')         # his own words never read as the platform's

    def test_the_writer_reads_one_palette_and_one_pair_of_fonts(self):
        for prompt in (PLATFORM, LOGO):
            line = next(x for x in FP.one_design(prompt).splitlines() if x.startswith('Design: '))
            self.assertEqual(line, 'Design: style clean; colours: those of DESIGN-CONTRACT; fonts: those of DESIGN-CONTRACT; define these as CSS '
                                   'custom properties.')
            self.assertEqual(FP.one_design(prompt).replace(line, ''), prompt.replace(
                next(x for x in prompt.splitlines() if x.startswith('Design: ')), ''))         # nothing else moved
        self.assertIn('requested colour description', FP.one_design(STATED))
        self.assertEqual(FP.one_design(CUSTOMER), CUSTOMER)            # his colours, his font

    def test_the_spec_of_a_build_with_a_brief_carries_it(self):
        core, _ = installed(site_brief=P.brief2(), site_assets=[])
        self.assertIn('those of DESIGN-CONTRACT', core.architect.create_spec(PLATFORM).summary)
        core, _ = installed()                                          # no brief: the Design line is the contract
        self.assertIn('#9a3412', core.architect.create_spec(PLATFORM).summary)


SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 40" width="120" height="40"><rect width="120" height="40" fill="{}"/></svg>'


def kit_files() -> dict:
    from tests.test_site_art import png
    return {name: (SVG.format('#f7f3ea' if 'dark' in name else '#123a46').encode() if name.endswith('.svg') else png('white', (16, 16), mark=True))
            for name, _ in LP.SITE_FILES.values()}


UPLOAD = F.PROMPT + f'\nUploaded logo attachment: att_{"a" * 32}; sha256={"b" * 64}. Use the original uploaded logo.\n'


class TheCustomersLogo(unittest.TestCase):
    def test_without_one_the_name_in_type_stays_the_rule_word_for_word(self):
        core, _ = installed()
        text = next(r.text for r in core.architect.create_spec(F.PROMPT).requirements if r.id == FP.REQUIREMENT)
        self.assertIn('The brand is the business name set in type. Draw no emblem, monogram or mark beside it', text)
        self.assertNotIn('brand-logo', text)
        art = EngineArt.__new__(EngineArt)
        art.core, art.prompt, art.records = SimpleNamespace(), F.PROMPT, []
        self.assertEqual(art.writer_text(), 'No picture was made for this page: place no picture of your own and draw none in code.')
        self.assertEqual(FPL.missing(['x.png'], []), [])

    def test_a_kit_is_listed_for_both_grounds_and_no_instruction_forbids_it(self):
        core, _ = installed(logo_kit_files=kit_files())
        text = next(r.text for r in core.architect.create_spec(F.PROMPT).requirements if r.id == FP.REQUIREMENT)
        self.assertIn(f'data-148-asset="brand-logo" src="{LP.marker("logo")}"', text)
        self.assertIn(f'data-148-asset="brand-logo-dark" src="{LP.marker("logo-dark")}"', text)
        self.assertNotIn('The brand is the business name set in type', text)
        art = EngineArt.__new__(EngineArt)
        art.core, art.prompt = core, F.PROMPT
        row = {'id': 'hero', 'marker': 'm', 'alt': 'a', 'width': 1, 'height': 1, 'role': 'hero', 'place': 'home/top', 'lazy': False, 'source': 'generated'}
        for records in ([], [row]):
            art.records = records
            self.assertIn("The customer's own logo is the exception", art.writer_text())

    def test_an_uploaded_logo_is_listed_with_its_own_address(self):
        logos = FPL.logos_of(SimpleNamespace(), UPLOAD)
        self.assertEqual([x['marker'] for x in logos], ['148ai-asset://logo'])
        self.assertEqual(FPL.missing(['assets/148ai-logo.png'], logos), [])
        self.assertEqual(FPL.missing(['148ai-asset://logo'], logos), [])
        self.assertTrue(FPL.missing(['assets/148ai-image-1.png'], logos))

    def test_the_gate_asks_for_it_when_the_page_has_none(self):
        core, _ = installed(logo_kit_files=kit_files())
        found = core.executor.logo_seen({'public/index.html': F.PAGE}, SimpleNamespace(passed=True))
        self.assertEqual(len(found), 1)
        self.assertIn('own logo is not on the page', found[0])

    def test_the_kits_icons_stand_in_the_head_once_with_real_addresses(self):
        core, _ = installed(logo_kit_files=kit_files())
        core.repository_transform = LP.KitTransform(None, kit_files(), 'x')
        core.architect.create_spec(F.PROMPT)
        repo = core.repository_transform({'public/index.html': F.PAGE})
        head = repo['public/index.html'].split('</head>')[0]
        for path in ('assets/brand/favicon.svg', 'assets/brand/favicon-32.png', 'assets/brand/favicon-16.png', 'assets/brand/apple-touch-icon.png'):
            self.assertEqual(head.count(f'href="{path}"'), 1, path)
            self.assertIn(path, repo)
        self.assertEqual(core.repository_transform(repo), repo)          # a repair round adds nothing
        plain, _ = installed()
        plain.architect.create_spec(F.PROMPT)
        self.assertNotIn('rel="icon"', plain.repository_transform({'public/index.html': F.PAGE})['public/index.html'])

    def test_what_the_browser_saw_is_judged(self):
        good = {'loaded': True, 'shown': True, 'whole': True, 'width': 120, 'height': 40, 'changed': 4000, 'contrast': 9.0, 'step': 200}
        self.assertEqual(FPL.judged([good], 390), [])
        self.assertEqual(FPL.judged([{**good, 'shown': False}, good], 390), [])       # the other variant may be hidden
        for change, words in (({'loaded': False}, 'does not load'), ({'shown': False}, 'not on the first screen'), ({'whole': False}, 'cuts it'),
                              ({'height': 9}, 'too small'), ({'changed': 0}, 'colour of its ground'), ({'contrast': 1.1, 'step': 20}, 'almost the colour')):
            self.assertIn(words, FPL.judged([{**good, **change}], 390)[0])
        self.assertTrue(FPL.judged([], 1280))

    def test_a_browser_that_did_not_run_is_never_a_silent_pass(self):
        logos = FPL.logos_of(SimpleNamespace(logo_kit_files={'x': b''}), '')

        def broken(*a, **kw):
            raise RuntimeError('no browser')
        record: dict = {}
        self.assertTrue(FPL.tried({}, logos, broken, record, passed=True))
        self.assertEqual(record['logo']['status'], 'NOT_RUN')
        self.assertEqual(FPL.tried({}, logos, None, record, passed=True), [])


@unittest.skipIf(os.environ.get('OMNI_TESTS_NO_BROWSER') == '1', 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1')
@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class TheLogoSeenInABrowser(unittest.TestCase):
    def looked(self, header: str) -> list:
        from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
        from omni_prod.site_content import render as R
        from tests.test_site_content_engine import local_urlopen
        logos = FPL.logos_of(SimpleNamespace(logo_kit_files={'x': b''}), '')
        page = ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>x</title><style>body{{margin:0;background:#fff}}header{{padding:16px}}</style></head><body>{header}<main>שלום</main></body></html>')
        kit = kit_files()
        repo = {'app.py': R.APP_PY, 'public/index.html': page,
                **{path: kit[name].decode() for name, path in LP.SITE_FILES.values() if path.endswith('.svg')},
                '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})}
        sandbox = RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://127.0.0.1:1', 'x' * 32), urlopen=local_urlopen)
        record: dict = {}
        with tempfile.TemporaryDirectory() as folder, mock.patch('tests.test_site_content_engine.CHROMIUM', F.offline_chromium(folder)):
            found = FPL.tried(repo, logos, sandbox._run, record, passed=True)
        self.assertEqual(record['logo']['status'], 'RUN', record)
        return found

    def test_a_logo_on_its_ground_is_seen_and_one_that_melts_into_it_is_not(self):
        light = '<header><img src="assets/brand/logo-light.svg" alt="x" width="120" height="40"></header>'
        dark = '<header style="background:#f6f2e9"><img src="assets/brand/logo-dark.svg" alt="x" width="120" height="40"></header>'
        self.assertEqual(self.looked(light), [])
        found = self.looked(dark)                                        # the file for a dark ground, on a light one
        self.assertEqual(len(found), 2, found)
        self.assertIn('ground', found[0])

    def test_a_logo_that_is_covered_or_below_the_first_screen_is_not_seen(self):
        cover = ('<header style="position:relative"><img src="assets/brand/logo-light.svg" alt="x" width="120" height="40">'
                 '<i style="position:absolute;inset:0;background:#fff"></i></header>')
        low = '<div style="height:3000px"></div><img src="assets/brand/logo-light.svg" alt="x" width="120" height="40">'
        self.assertEqual(len(self.looked(cover)), 2)
        self.assertIn('not on the first screen', self.looked(low)[0])


if __name__ == '__main__':
    unittest.main()
