"""The website crew on the content route: the art director writes the design brief first (PR 2 of the crew plan; the
owner's order of 2026-12-11: "לא רוצה אתרים גנריים... סוכנים כבני אדם").

The real ContentSiteGenerator, the real section library, the real validators, the real G-APPLE gate and -- the seam --
the real RoutedModelGateway: its ranking, its budget authorization, its attempt recorder and its `validate` hook. The
art director's call goes through TaskTaggedGateway(gateway, 'architecture') exactly as in the worker. The only double
is the provider's answer (what a model would say), scripted by role.

  flag off     the build is byte-identical to origin/main's: every file of the repository equals the one main produced
               (tests/fixtures/site_crew_flag_off_main_c188539b.json), the art director does not exist, no model is asked
               anything it was not asked before
  flag owner   only the owner's account; one `architecture` call writes the brief; the contract is locked from it and
               the G-APPLE gate is re-locked to the same fingerprint; the page carries the brief's palette, fonts, hero
               drawing, layout and (without a customer outline) section order; the copywriter reads the brief's voice
  failure      one correction, then DesignBriefInvalid -- never a third call, never a content call, never the table
"""
import copy
import hashlib
import json
import os
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from omni_prod import site_content as SC
from omni_prod.autonomous_agents import ArchitectAgent, GeneratorAgent, RepairAgent
from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.site_content import agents as A
from omni_prod.site_content import art_director as AD
from omni_prod.site_content import design_brief as DB
from omni_prod.site_content import page_developer as PD
from omni_prod.site_content import page_reviewer as PR
from omni_prod.site_content import render as R
from tests import site_crew_stub as stub
from tests.library_touch import before_touch
from tests.test_site_content_agents import NO_OUTLINE, Passing, routed
from tests.test_site_content_engine import CONTENT, PROMPT, ScriptedGateway
from tests.test_site_crew_brief import OWNER_ID, QUOTE, good_brief
from tests.test_stage_routing import OPUS, SONNET, _catalog

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = json.loads((ROOT / 'tests' / 'fixtures' / 'site_crew_flag_off_main_c188539b.json').read_text(encoding='utf-8'))
OWNER = {'user_id': OWNER_ID}


class Provider:
    """The provider's answer (the only double): what a model says, by role. Records every call it receives. The page
    developer's calls (PR 3) are recorded apart (`design_log`) and answered with the recorded stylesheets of
    tests/site_crew_stub.py unless a test scripts them."""
    log: list = []
    design_log: list = []
    review_log: list = []                  # the page reviewer's calls (PR 4): answered `pass` unless a test scripts `reviewer`
    script: dict = {}

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'end_turn'

    @classmethod
    def reset(cls, **script):
        cls.log, cls.design_log, cls.review_log, cls.script = [], [], [], {k: list(v) for k, v in script.items()}

    def _developer(self, **kw):
        user = json.loads(kw['user'])
        review_return = kw['system'] == PD.REVIEW_REVISE_SYSTEM
        revision = review_return or kw['system'] == PD.REVISE_SYSTEM
        role = ('developer_review_return' if review_return else 'developer_revision') if revision else f"developer_{user['group']}"
        if 'instruction' in kw['user']:
            role += '_correction'
        self.design_log.append({'role': role, 'endpoint': self.endpoint.name, 'max_tokens': kw.get('max_tokens'), 'user': user})
        queue = self.script.get(role) or self.script.get(role.removesuffix('_correction')) or []
        if queue:
            return copy.deepcopy(queue.pop(0) if len(queue) > 1 else queue[0])
        if revision:
            raise AssertionError(f'no scripted answer for {role}')
        return copy.deepcopy(stub.style_answer(user['group']))

    def complete_json(self, **kw):
        if kw['system'] in (PD.SYSTEM, PD.REVISE_SYSTEM, PD.REVIEW_REVISE_SYSTEM):
            return self._developer(**kw)
        if kw['system'] == PR.SYSTEM:
            self.review_log.append({'endpoint': self.endpoint.name, 'max_tokens': kw.get('max_tokens'), 'user': json.loads(kw['user'])})
            queue = self.script.get('reviewer') or []
            if not queue:
                return stub.review_pass()
            answer = copy.deepcopy(queue.pop(0) if len(queue) > 1 else queue[0])
            if isinstance(answer, Exception):          # the provider failed (a timeout, an HTTP error)
                raise answer
            return answer
        if kw['system'] == AD.SYSTEM:
            role = 'art_director_correction' if 'instruction' in kw['user'] else 'art_director'
        elif kw['system'] == A._CONTENT_SYSTEM:
            role = 'content_correction' if 'instruction' in kw['user'] else 'content'
        else:
            raise AssertionError(f'an unexpected model call: {kw["system"][:80]!r}')
        self.log.append({'role': role, 'endpoint': self.endpoint.name, 'max_tokens': kw.get('max_tokens'),
                         'user': json.loads(kw['user'])})
        queue = self.script.get(role) or self.script.get(role.removesuffix('_correction')) or []
        if not queue:
            raise AssertionError(f'no scripted answer for {role}')
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        return copy.deepcopy(answer)


def gateway():
    return RoutedModelGateway(ranked=_catalog(), primary=None, fallback=(),
                              routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                              policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                    external_budget_usd=Decimal('50'), max_external_calls_per_build=100),
                              gateway_factory=Provider, transient_retries=0)


def content_for(prompt):
    content = copy.deepcopy(CONTENT)
    if prompt == NO_OUTLINE:           # no customer outline: the sections carry their own menu labels, and a cta is offered
        for key, nav in (('services', 'תחומי התמחות'), ('about', 'על המשרד'), ('process', 'איך זה עובד'),
                         ('faq', 'שאלות נפוצות'), ('contact', 'צור קשר')):
            content['sections'][key]['nav'] = nav
        content['sections']['cta'] = {'title': 'נשמח לעזור בדיני עבודה'}
    return content


def brief_for(prompt, **changes):
    if prompt == NO_OUTLINE:
        keys = ['hero', 'about', 'services', 'process', 'cta', 'faq', 'contact']
        changes.setdefault('sections', [{'key': k, 'goal': f'מה שהקורא צריך לדעת בסעיף {k}, בלי קישוט'} for k in keys])
    return good_brief(**changes)


def crew_engine(prompt=PROMPT, *, account=OWNER_ID, flag='owner', gate=False, **env):
    """An engine with the content route installed in the worker's way (the gateway is the real routed one)."""
    gw = gateway()
    engine = AutonomousProductEngine(architect=ArchitectAgent(gw), generator=GeneratorAgent(gw), repairer=RepairAgent(gw),
                                     executor=Passing(), max_repair_rounds=3, repair_ceiling=3)
    with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', 'OMNI_SITE_CREW': flag, **env}):
        route = SC.install(engine, prompt=prompt, gateway=gw, request={'user_id': account}, year='2026')
    assert route.route == 'section_library', route.reason
    if gate:           # completion on: the gate holds the content route's contract (the table's, until the crew relocks it)
        from omni_prod import g_apple
        with mock.patch.dict(os.environ, {'OMNI_APPLE_COMPLETION': 'on'}):
            g_apple.install(engine, prompt=prompt, gateway=gw)
    return engine, gw


def build(prompt=PROMPT, *, briefs=None, contents=None, **kw):
    Provider.reset(art_director=briefs or [brief_for(prompt)], content=contents or [content_for(prompt)])
    engine, gw = crew_engine(prompt, **kw)
    spec = engine.architect.create_spec(prompt)
    return engine, gw, {f.path: f.content for f in engine.generator.generate(spec)}


class WithTheFlagOffNothingChanges(unittest.TestCase):
    """The build is what origin/main made of it: every file, byte for byte (site.json without the renderer's own hash,
    which is the hash of render.py: the hero drawing is a new parameter of it)."""

    @staticmethod
    def norm(path, text):
        if path == R.SITE_JSON:
            d = json.loads(text)
            d['binds'].pop('renderer')
            text = json.dumps(d, sort_keys=True, ensure_ascii=False)
        if path.endswith('.html'):          # the page and the legal page carry the library's stylesheet
            text = before_touch(text)
        return hashlib.sha256(text.encode()).hexdigest()

    def files(self, prompt, content, **env):
        gw = ScriptedGateway(content=content)
        engine = routed(gw, prompt=prompt, **env)
        files = engine.generator.generate(engine.architect.create_spec(prompt))
        return engine, gw, {f.path: self.norm(f.path, f.content) for f in files}

    def test_the_repository_is_origin_mains_with_the_flag_unset_or_off(self):
        for name, prompt in (('outline', PROMPT), ('no_outline', NO_OUTLINE)):
            for env in ({}, {'OMNI_SITE_CREW': 'off'}):
                with self.subTest(prompt=name, env=env):
                    os.environ.pop('OMNI_SITE_CREW', None)
                    engine, gw, got = self.files(prompt, content_for(prompt), **env)
                    self.assertEqual(got, GOLDEN[name])
                    self.assertIsNone(engine.generator.art_director)
                    self.assertEqual(set(gw.roles()), {'content'})
                    self.assertNotIn('crew', engine.site_report)
                    self.assertNotIn('hero_art', engine.site_route.to_dict())

    def test_the_evidence_has_no_crew_key(self):
        os.environ.pop('OMNI_SITE_CREW', None)
        engine, _, _ = self.files(PROMPT, content_for(PROMPT))
        self.assertNotIn('crew', SC.report(engine))

    def test_install_reads_the_flag_before_it_touches_the_engine(self):
        gw = ScriptedGateway()
        engine = AutonomousProductEngine(architect=ArchitectAgent(gw), generator=GeneratorAgent(gw),
                                         repairer=RepairAgent(gw), executor=Passing())
        before = (engine.architect, engine.generator, engine.repairer, engine.executor)
        for value in ('all', 'on', 'yes'):
            with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', 'OMNI_SITE_CREW': value}):
                with self.assertRaises(ValueError, msg=value):
                    SC.install(engine, prompt=PROMPT, gateway=gw, request=OWNER, year='2026')
            self.assertEqual((engine.architect, engine.generator, engine.repairer, engine.executor), before)


class TheCrewIsTheOwnersAlone(unittest.TestCase):
    def test_another_account_gets_no_art_director_and_the_tables_page(self):
        Provider.reset(content=[content_for(PROMPT)])
        engine, gw = crew_engine(account='usr_someone_else')
        self.assertIsNone(engine.generator.art_director)
        files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(PROMPT))}
        self.assertEqual([c['role'] for c in Provider.log], ['content'])
        self.assertEqual(engine.site_route.contract_fp, '5670faf85092bf33')          # the table's contract, as on main
        self.assertNotIn('crew', engine.site_report)
        self.assertIn('--color-primary: #1e3a5f', files[R.PAGE])

    def test_the_owner_gets_it(self):
        engine, _ = crew_engine()
        self.assertIsInstance(engine.generator.art_director, AD.ArtDirector)


class TheArtDirectorsBriefBuildsThePage(unittest.TestCase):
    def test_one_architecture_call_then_the_copy_and_the_page_carries_the_brief(self):
        brief = brief_for(PROMPT)
        engine, gw, files = build(gate=True)
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'content'])
        # the seam: the real router served the art director on the architecture stage (the strong lead), the copy on the station
        first = [r for r in gw.recorder.records if r.kind == 'provider_call'][0]
        self.assertEqual((first.task_type, first.model), ('architecture', 'claude-opus-5-5'))
        self.assertEqual((Provider.log[0]['endpoint'], Provider.log[1]['endpoint']), (OPUS, SONNET))
        # its length cap is its own, explicit
        self.assertEqual(Provider.log[0]['max_tokens'], AD.MAX_TOKENS)
        page = files[R.PAGE]
        for token in ('--color-primary: #1e3a5f', '--color-bg: #ffffff', '--color-text: #14202e',
                      "--font-display: 'Frank Ruhl Libre', serif", "--font-family: 'Assistant', system-ui, sans-serif"):
            self.assertIn(token, page)
        self.assertIn('family=Assistant', page)
        self.assertIn('<svg class="panel-art"', page)
        document = json.loads(files[R.SITE_JSON])
        self.assertEqual(document['document']['layout'], brief['layout'])
        route = engine.site_route
        self.assertEqual((route.contract_source, route.direction, route.voice, route.hero_art),
                         ('art_director', 'formal', brief['voice'], 'columns'))
        self.assertEqual(document['binds']['contract'], route.contract_fp)
        self.assertEqual(route.contract['tokens']['--color-bg'], '#ffffff')
        self.assertNotEqual(route.contract_fp, '5670faf85092bf33')

    def test_the_gate_holds_the_contract_the_page_was_rendered_with(self):
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
        engine, _ = crew_engine(gate=True)
        core, route = getattr(engine, 'core', engine), engine.site_route
        self.assertEqual(core.apple_gate.contract['fingerprint'], '5670faf85092bf33')            # the table's, until the crew
        spec = engine.architect.create_spec(PROMPT)
        engine.generator.generate(spec)
        gate = core.apple_gate
        self.assertEqual(core.design_contract['fingerprint'], route.contract_fp)
        self.assertEqual((gate.contract['fingerprint'], gate.contract_source), (route.contract_fp, 'art_director'))
        self.assertEqual(core.architect.contract['fingerprint'], route.contract_fp)      # a spec written from now on
        from omni_prod import g_apple
        self.assertEqual(g_apple.report(engine)['contract']['fingerprint'], route.contract_fp)
        self.assertEqual(g_apple.report(engine)['contract_source'], 'art_director')
        self.assertIn(route.contract_fp, json.dumps(engine.architect.create_spec(PROMPT).to_dict()))

    def test_the_spec_names_the_contract_the_page_was_rendered_with(self):
        """S4 (law 6): the DESIGN-CONTRACT requirement and criterion of the spec the build verifies describe the contract the
        page and the gate use, never the table's. The art director runs before the spec is written."""
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
        engine, _ = crew_engine(gate=True)
        spec = engine.architect.create_spec(PROMPT)
        route = engine.site_route
        self.assertEqual([c['role'] for c in Provider.log], ['art_director'])               # the director ran at the spec
        text = json.dumps(spec.to_dict(), ensure_ascii=False)
        self.assertIn(route.contract_fp, text)
        self.assertNotIn('5670faf85092bf33', text)
        crit = [a for a in spec.acceptance if a.id == 'DESIGN-CONTRACT'][0]
        self.assertIn(f"--color-primary: {route.contract['tokens']['--color-primary']}", crit.text)
        self.assertIn(route.contract_fp, crit.text)
        engine.generator.generate(spec)
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'content'])    # generate() did not ask twice

    def test_the_copywriter_reads_the_brief_and_the_rules_are_unchanged(self):
        brief = brief_for(PROMPT)
        build()
        payload = Provider.log[1]['user']
        self.assertEqual(payload['voice'], brief['voice'])
        self.assertEqual(payload['direction'], 'formal')
        self.assertEqual(payload['design_brief']['idea'], brief['idea'])
        self.assertEqual(payload['design_brief']['this_site_will_not_be'], brief['not'])
        self.assertEqual(set(payload['design_brief']['section_goals']), set(DB_KEYS))
        self.assertIn('Never write a phone number', A._CONTENT_SYSTEM)

    def test_the_art_director_is_told_the_customers_words_and_not_their_facts(self):
        build()
        said = json.dumps(Provider.log[0]['user'], ensure_ascii=False)
        self.assertIn(QUOTE, said)
        for fact in ('03-5551234', 'office@cohen-law.co.il', 'דרך מנחם בגין'):
            self.assertNotIn(fact, said)
        self.assertEqual(Provider.log[0]['user']['locked_colours'],
                         {'primary': '#1e3a5f', 'background': '#ffffff'})    # the customer stated both ("כחול כהה, לבן")
        self.assertEqual(sorted(Provider.log[0]['user']['allowed_fonts']), ['body', 'display'])

    def test_the_evidence_says_what_the_crew_did(self):
        engine, _, _ = build()
        report = SC.report(engine)
        crew = report['crew']
        brief = brief_for(PROMPT)
        self.assertEqual((crew['fingerprint'], crew['contract'], crew['calls']),
                         (DB.fingerprint(brief), engine.site_route.contract_fp, 1))
        self.assertEqual(crew['brief'], brief)
        self.assertEqual(crew['order_applied'], 'customer_outline')
        self.assertEqual(crew['replaced']['contract'], '5670faf85092bf33')
        self.assertEqual(report['hero_art'], 'columns')
        usage = report['content_usage']
        self.assertEqual([c['role'] for c in usage['per_call'] if not c['role'].startswith(('developer_', 'reviewer_'))],
                         ['art_director', 'content'])
        self.assertEqual(usage['per_call'][0]['max_tokens'], AD.MAX_TOKENS)

    def test_without_a_customer_outline_the_briefs_order_is_the_pages(self):
        engine, _, files = build(NO_OUTLINE)
        self.assertEqual(engine.site_route.order, ['hero', 'about', 'services', 'process', 'cta', 'faq', 'contact'])
        self.assertEqual(SC.report(engine)['crew']['order_applied'], 'brief')
        main = files[R.PAGE].split('<main', 1)[1]
        at = [main.index(f'id="{k}"') for k in ('about', 'services', 'process', 'faq', 'contact')]
        self.assertEqual(at, sorted(at), 'the page follows the brief: about before services')
        self.assertLess(at[0], at[1])

    def test_a_customers_own_outline_keeps_its_order(self):
        engine, _, files = build(PROMPT, briefs=[brief_for(PROMPT)])
        self.assertEqual(engine.site_route.order, ['hero', 'services', 'about', 'process', 'faq', 'contact'])
        # the brief that reorders a customer's outline is refused, and corrected once
        reordered = brief_for(PROMPT, sections=[{'key': k, 'goal': f'מה שהקורא צריך לדעת בסעיף {k}, בלי קישוט'}
                                                for k in ('hero', 'about', 'services', 'process', 'faq', 'contact')])
        Provider.reset(art_director=[reordered, brief_for(PROMPT)], content=[content_for(PROMPT)])
        engine, _ = crew_engine()
        engine.generator.generate(engine.architect.create_spec(PROMPT))
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'art_director_correction', 'content'])
        self.assertIn('SECTION_ORDER', json.dumps(Provider.log[1]['user']['problems']))


DB_KEYS = ('hero', 'services', 'about', 'process', 'faq', 'contact')


CREAM = {'primary': '#1e3a5f', 'accent': '#8a5a2b', 'background': '#f7f3ea', 'ink': '#14202e'}
STATED = "primary colour #1e3a5f; palette #1e3a5f, #ffffff; requested colour description 'כחול כהה, לבן'"
FULL = PROMPT.replace(STATED, "primary colour #f2b705; palette #f2b705, #1e3a5f, #ffffff, #111111 "
                                "(primary, accent, background, text: brief)")
DARK_WORD = PROMPT.replace(STATED, "requested colour description 'כהה'")
THREE = PROMPT.replace("palette #1e3a5f, #ffffff;", "palette #1e3a5f, #ffffff, #c9a227;")
PAIR = PROMPT.replace(STATED, "primary colour #1e3a5f; palette #1e3a5f, #d4af37; requested colour description 'כחול וזהב'")
SINGLE = PROMPT.replace(STATED, "primary colour #1e3a5f; palette #1e3a5f; requested colour description 'כחול'")


class TheCustomersColoursAreKept(unittest.TestCase):
    """B1/S1: every colour the table's page would have kept, the crew's page keeps -- the roles are colour_roles' own."""

    def locked(self, prompt):
        engine, _ = crew_engine(prompt)
        return engine.site_route, A._stated_colours(engine.site_route)

    def test_each_source_locks_what_main_keeps(self):
        route, got = self.locked(PROMPT)                 # the owner's law firm: "כחול כהה, לבן" = navy on white
        self.assertEqual((route.contract_source, got), ('brief-primary+category', {'primary': '#1e3a5f', 'background': '#ffffff'}))
        route, got = self.locked(THREE)                  # a third stated colour is the accent: the contract drops it, so no lock
        self.assertEqual(got, {'primary': '#1e3a5f', 'background': '#ffffff'})
        route, got = self.locked(PAIR)                   # navy and gold: no stated page; the page is the category's, not locked
        self.assertEqual(got, {'primary': '#1e3a5f'})
        route, got = self.locked(SINGLE)                 # one colour: only the primary; the category's page is the table's guess
        self.assertEqual(got, {'primary': '#1e3a5f'})
        route, got = self.locked(DARK_WORD)              # a "dark" word is the palette's dark page; nothing else is stated
        self.assertEqual((route.contract_source, got), ('category+dark', {'background': route.contract['tokens']['--color-bg']}))
        route, got = self.locked(FULL)                   # a whole palette: the contract's own primary, page and text
        t = route.contract['tokens']
        self.assertEqual((route.contract_source, got),
                         ('brief', {'primary': t['--color-primary'], 'background': '#ffffff', 'ink': '#111111'}))

    def test_a_stated_accent_never_makes_a_brief_impossible(self):
        """S1 again: main's contract drops the accent, so 'navy, white, gold' and 'כחול וזהב' build on main; they build here
        too, end to end, with no correction spent."""
        for name, prompt in (('three', THREE), ('pair', PAIR), ('single', SINGLE)):
            with self.subTest(name):
                Provider.reset(art_director=[brief_for(prompt)], content=[content_for(prompt)])
                engine, _ = crew_engine(prompt)
                files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(prompt))}
                self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'content'])
                self.assertIn('--color-primary: #1e3a5f', files[R.PAGE])

    def test_a_brief_that_drops_the_stated_white_is_corrected_and_the_page_is_white(self):
        Provider.reset(art_director=[brief_for(PROMPT, palette=CREAM), brief_for(PROMPT)], content=[content_for(PROMPT)])
        engine, _ = crew_engine()
        files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(PROMPT))}
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'art_director_correction', 'content'])
        self.assertIn('--color-bg: #ffffff', files[R.PAGE])
        self.assertNotIn('#f7f3ea', files[R.PAGE])

    def test_a_brief_that_keeps_the_cream_page_is_refused_loudly(self):
        Provider.reset(art_director=[brief_for(PROMPT, palette=CREAM)], content=[content_for(PROMPT)])
        engine, _ = crew_engine()
        with self.assertRaises(AD.DesignBriefInvalid) as caught:
            engine.architect.create_spec(PROMPT)
        self.assertIn('CUSTOMER_COLOUR_CHANGED', {p['code'] for p in caught.exception.problems})
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'art_director_correction'])

    def test_a_stated_palette_whose_primary_the_contract_moves_can_be_built(self):
        """S1: #f2b705 on #ffffff is 1.82:1; main uses #967103. The lock is the colour main would use, so a brief can pass."""
        palette = {'primary': '#967103', 'accent': '#1e3a5f', 'background': '#ffffff', 'ink': '#111111'}
        Provider.reset(art_director=[brief_for(FULL, palette=palette)], content=[content_for(FULL)])
        engine, _ = crew_engine(FULL)
        files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(FULL))}
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'content'])        # no correction was spent
        self.assertIn('--color-primary: #967103', files[R.PAGE])
        # the customer's unmoved colour is refused, once corrected: the contract would move it again
        Provider.reset(art_director=[brief_for(FULL, palette={**palette, 'primary': '#f2b705'}), brief_for(FULL, palette=palette)],
                       content=[content_for(FULL)])
        engine, _ = crew_engine(FULL)
        engine.architect.create_spec(FULL)
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'art_director_correction'])


class TheSpecAndTheResumeNameOneContract(unittest.TestCase):
    def test_the_build_prompts_old_contract_block_is_not_in_the_spec(self):
        """S4: g_apple.install puts the table's contract block in the build prompt; the spec carries the page's."""
        from omni_prod import g_apple
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
        engine, gw = crew_engine()
        with mock.patch.dict(os.environ, {'OMNI_APPLE_COMPLETION': 'on'}):
            build_prompt = g_apple.install(engine, prompt=PROMPT, gateway=gw)
        core = getattr(engine, 'core', engine)
        old = core.design_contract['fingerprint']
        self.assertIn(old, build_prompt)
        spec = core.architect.create_spec(build_prompt)
        new = core.design_contract['fingerprint']
        self.assertNotEqual(old, new)
        text = json.dumps(spec.to_dict(), ensure_ascii=False)
        self.assertEqual((text.count(old), text.count(new) > 0), (0, True))

    def test_a_build_resumed_from_its_spec_asks_no_second_director(self):
        """S5: the spec checkpoint resumes with generate(spec) on a fresh worker: the brief in the spec is applied again."""
        other = brief_for(PROMPT, fonts={'display': 'Frank Ruhl Libre', 'body': 'Heebo'})
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
        first, _ = crew_engine(gate=True)
        spec = first.architect.create_spec(PROMPT)
        fp = first.site_route.contract_fp
        Provider.reset(art_director=[other], content=[content_for(PROMPT)])         # a second ask would answer differently
        second, _ = crew_engine(gate=True)
        core = getattr(second, 'core', second)
        files = {f.path: f.content for f in second.generator.generate(spec)}
        self.assertEqual([c['role'] for c in Provider.log], ['content'])
        self.assertEqual((second.site_route.contract_fp, core.design_contract['fingerprint']), (fp, fp))
        self.assertIn(fp, json.dumps(spec.to_dict(), ensure_ascii=False))
        self.assertIn("'Assistant'", files[R.PAGE])
        crew = core.site_report['crew']
        self.assertTrue(crew['restored_from_spec'])
        self.assertEqual((crew['calls'], crew['contract']), (0, fp))


class TheBriefsOrderIsTheOnePageSitesOrder(unittest.TestCase):
    def test_a_landing_page_takes_the_briefs_order_and_the_evidence_says_so(self):
        """S2: production runs OMNI_SITE_PAGES=on, so a simple site is site_kind 'landing' -- a plan with no pages."""
        Provider.reset(art_director=[brief_for(NO_OUTLINE)], content=[content_for(NO_OUTLINE)])
        engine, _ = crew_engine(NO_OUTLINE, OMNI_SITE_PAGES='on')
        engine.architect.create_spec(NO_OUTLINE)
        self.assertEqual(engine.site_route.site_kind, 'landing')
        self.assertEqual(engine.site_route.order, ['hero', 'about', 'services', 'process', 'cta', 'faq', 'contact'])
        self.assertEqual(engine.site_report['crew']['order_applied'], 'brief')
        files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(NO_OUTLINE))}
        main = files[R.PAGE].split('<main', 1)[1]
        self.assertLess(main.index('id="about"'), main.index('id="services"'))


class TheRecordTellsWhatHappened(unittest.TestCase):
    def test_a_gateway_error_still_records_the_calls_made(self):
        Provider.reset(art_director=[], content=[content_for(PROMPT)])
        engine, _ = crew_engine()
        with self.assertRaises(Exception):
            engine.architect.create_spec(PROMPT)
        crew = engine.site_report['crew']
        self.assertIn('error', crew)
        self.assertNotIn('problems', crew)
        self.assertIn('calls', crew)

    def test_a_resumed_build_says_the_brief_is_not_in_its_record(self):
        """S5: a build resumed from a checkpoint skips the spec; its record never shows the table's palette as the page's."""
        engine, _ = crew_engine()
        core = getattr(engine, 'core', engine)
        core.resumed_from = {'stage': 'round', 'round': 1}
        crew = SC.report(engine)['crew']
        self.assertIsNone(crew['brief'])
        self.assertEqual(crew['resumed_from'], {'stage': 'round', 'round': 1})
        self.assertIn('not in this record', crew['note'])
        core.resumed_from = None
        self.assertNotIn('crew', SC.report(engine))


class TheDirectorIsADesignerNotATemplateSelector(unittest.TestCase):
    def test_its_instructions_demand_what_a_designer_gives(self):
        said = AD.SYSTEM
        for demand in ('not a template selector', 'ONE concrete thing', 'copied VERBATIM from customer_text',
                       'An idea with no quote from the customer is refused', 'palette (primary, accent, background, ink) and '
                       'two fonts for THIS business', 'starting_point is only the table\'s guess', 'Refuse stock phrasing',
                       'If a sentence could sit on another business\'s page, rewrite it', 'Never write a phone number'):
            self.assertIn(demand, said)

    def test_the_code_holds_the_line_the_prompt_asks_for(self):
        from tests.test_site_crew_brief import check
        stock = brief_for(PROMPT, signature='שירות מקצועי ואישי בכל סעיף של הדף שלנו')
        self.assertEqual([p['code'] for p in check(stock)], ['STOCK_PHRASE'])


class TheDirectorIsBounded(unittest.TestCase):
    def test_one_correction_fixes_a_brief_with_no_quote(self):
        bad = brief_for(PROMPT, quote='משהו שהלקוח לא כתב אף פעם')
        engine, _, files = build(briefs=[bad, brief_for(PROMPT)])
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'art_director_correction', 'content'])
        self.assertEqual(Provider.log[1]['user']['your_brief'], bad)
        self.assertEqual([p['code'] for p in Provider.log[1]['user']['problems']], ['IDEA_NO_QUOTE'])
        crew = SC.report(engine)['crew']
        self.assertEqual((crew['calls'], [r['asked'] for r in crew['rounds']]),
                         (2, [[{'path': 'quote', 'code': 'IDEA_NO_QUOTE'}]]))
        self.assertIn('--color-primary: #1e3a5f', files[R.PAGE])
        self.assertEqual(Provider.log[1]['max_tokens'], AD.MAX_TOKENS)

    def test_a_brief_still_invalid_after_its_correction_fails_loudly_and_never_takes_the_table(self):
        bad = brief_for(PROMPT, quote='משהו שהלקוח לא כתב אף פעם')
        Provider.reset(art_director=[bad], content=[content_for(PROMPT)])
        engine, _ = crew_engine()
        with self.assertRaises(AD.DesignBriefInvalid) as caught:
            engine.generator.generate(engine.architect.create_spec(PROMPT))
        self.assertEqual([c['role'] for c in Provider.log], ['art_director', 'art_director_correction'])    # never a third
        self.assertIsInstance(caught.exception, A.SiteContentInvalid)
        from omni_prod import worker_tasks as W
        self.assertEqual(W.failure_code(caught.exception), 'site_content_invalid')
        self.assertIn('IDEA_NO_QUOTE', str(caught.exception))
        crew = W._site_route_evidence(engine)['crew']                       # what a failed build records
        self.assertEqual([p['code'] for p in crew['problems']], ['IDEA_NO_QUOTE'])
        self.assertEqual(crew['calls'], 2)
        self.assertEqual(engine.site_route.contract_fp, '5670faf85092bf33')  # the route is untouched: nothing was applied

    def test_a_contrast_failure_is_corrected_not_shipped(self):
        low = brief_for(PROMPT, palette={**good_brief()['palette'], 'ink': '#9a9a9a'})
        engine, _, files = build(briefs=[low, brief_for(PROMPT)])
        self.assertEqual([p['code'] for p in Provider.log[1]['user']['problems']], ['CONTRAST'])
        self.assertIn('--color-text: #14202e', files[R.PAGE])

    def test_the_cap_is_a_stated_bound(self):
        self.assertEqual((AD.MAX_CORRECTIONS, AD.MAX_TOKENS), (1, 16_000))


if __name__ == '__main__':
    unittest.main()
