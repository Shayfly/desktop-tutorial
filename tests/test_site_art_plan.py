"""The website engine's brief /2 and its pictures (docs/design/site-engine.md, package P2; the owner, 2026-12-28). The real worker job
(tests.test_m3_preview_logic.BuildHarness) on a fish restaurant's approved request, the real crew, the real site_art, the real Google provider
with its journal and idempotency keys. The only doubles are the model provider's answers and the HTTP transport of the image provider.
No paid call and no network."""
from __future__ import annotations

import base64
import copy
import functools
import io
import json
import os
import re
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from omni_prod import a4, autonomous_agents as AA, site_art as SA
from omni_prod import semantic_capabilities as SEM
from omni_prod import worker_tasks as W
from omni_prod import site_content as SC
from omni_prod.generated_images import without_site_art_item_pictures
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers import image_provider as IP
from omni_prod.site_content import art_director as AD
from omni_prod.site_content import crew_stage as CS
from omni_prod.site_content import design_brief as DB
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import reading as SR
from omni_prod.site_content import full_page as FP
from tests import test_site_crew_code as H
from tests.test_site_art import Durable, png

OWNER = H.OWNER_ID
CUSTOMER = 'usr_someone_else'
PRICE = '0.0340'          # the test's 1K quote; 2K is the repository's table (google_image.PRICE_2K)
ENV = {**H.CREW_ON, 'OMNI_SITE_CREW_CODE_REVIEW': 'owner', 'OMNI_SITE_FULL_PAGE': 'owner', 'OMNI_SITE_ART': 'owner',
       'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': PRICE, 'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/pricing',
       'GEMINI_API_KEY': 'test-secret', 'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true',
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}

SCREENS = ['פתיח', 'השירותים שלנו', 'איך זה עובד', 'הסיפור שלנו', 'צור קשר']
PROMPT = """אני רוצה אתר תדמית למסעדת דגים "הדייג" בנמל יפו.
טלפון: 03-6812345. וואטסאפ: 050-5551234. שעות: א׳–ה׳ 12:00–23:00.
מבנה הדף:
1. פתיח: "דגים טריים מהסירה, כל בוקר".
2. השירותים שלנו: דג שלם על הגריל, סביצ'ה, מרק דגים של סבתא, קלמרי.
3. איך זה עובד: הדגה של היום היא לוקוס, דניס, בורי, בוחרים דג מהקרח.
4. הסיפור שלנו: משפחת דייגים מיפו, שלושה דורות.
5. צור קשר: טלפון ווואטסאפ.
עיצוב: כחול ים וחול, חם ומזמין. בלי תמונות מלאי.
--- Approved project brief (binding; fingerprint fa0b92dcaecf5e74) ---
Customer facts (the customer's own words from the conversation; show exactly these values and never other or additional ones): 03-6812345 | 050-5551234 | א׳–ה׳ 12:00–23:00
Sign-in: NONE. Do not add login, sessions, users or roles.
Do not store personal or contact details of people.
Product kind: CONTENT-ONLY website. Visitors only read the page and nothing from visitors is saved; no accounts, no record-saving forms and no record APIs. Show the content, prices and links exactly as given.
Product decisions v1: {"version":1,"persistence":"none","source":"customer"}
Audience: Customers / the public
Main action: אתר תדמית למסעדת דגים שמביא הזמנות בטלפון
Screens: פתיח; השירותים שלנו; איך זה עובד; הסיפור שלנו; צור קשר
Initial content: דג שלם על הגריל, סביצ'ה, מרק דגים של סבתא, קלמרי; לוקוס, דניס, בורי
Visual references (inspiration only): כחול ים וחול
Language: Hebrew, right-to-left; dates shown as DD/MM/YYYY.
Design: style warm; primary colour #0b4f6c; palette #0b4f6c, #f4e3c1; requested colour description 'כחול ים, חול'; font 'Heebo', system-ui, sans-serif (load it from Google Fonts with a system fallback); define these as CSS custom properties.
Logo: a text logo with the product name in the header.
""" + SEM.encode_site([])      # the request was read on the approval screen: an engine build is approved with its reading

LAYOUTS = ['one picture across the whole width, the headline low on it', 'a list of dishes at the start side, one tall picture at the end side',
           'three uneven pictures hung like a catch on a rope', 'a narrow column of text in a lot of space', 'one line of large type and two buttons']
SECTION_IDS = ['hero', 'dishes', 'catch', 'story', 'contact']
# (role, subject, ratio, section, the customer's words)
PLAN = [
    ('hero', 'a whole grilled sea bass on a driftwood board beside the harbour water at golden hour', '16:9', 'hero', 'דגים טריים מהסירה'),
    ('symbol', 'a small fishing boat over three curling waves', '1:1', 'header', 'מסעדת דגים'),
    ('story', 'weathered wooden fishing boats tied in an old stone harbour at dawn', '4:3', 'story', 'משפחת דייגים מיפו'),
]
DISHES = [('דג שלם על הגריל', 'a whole fish seared on a charcoal grill, lemon and herbs'),
          ("סביצ'ה", 'a bowl of fresh fish ceviche with citrus and red onion'),
          ('מרק דגים של סבתא', 'a steaming clay pot of fish soup with saffron'),
          ('קלמרי', 'golden fried calamari rings on brown paper with lemon'),
          ('לוקוס', 'a fresh grouper resting on crushed ice'), ('דניס', 'two fresh sea bream on crushed ice with seaweed'),
          ('בורי', 'a silver grey mullet on a wet slate slab')]
EXTRA = [('dishes', 'a long wooden table set with plates of grilled fish seen from above'), ('dishes', 'hands squeezing lemon over a grilled fish, no faces'),
         ('dishes', 'a plate of chopped salad beside fresh bread and tahini'), ('catch', 'fishing nets drying on a stone quay in morning light'),
         ('catch', 'a wooden crate of the morning catch on ice'), ('story', 'an old brass ship lantern hanging on a whitewashed wall'),
         ('story', 'coiled ropes and cork floats on weathered planks'), ('contact', 'a lit doorway of a stone harbour building at dusk'),
         ('contact', 'two chairs and a small table facing the sea at sunset'), ('dishes', 'a cast iron pan of prawns and garlic'),
         ('catch', 'the sea surface at sunrise seen from a boat deck'), ('dishes', 'a glass of cold white wine by the harbour rail'),
         ('dishes', 'a board of smoked fish with capers and olives'), ('story', 'a wooden oar leaning on a blue door'),
         ('catch', 'a fishmonger knife and scales on a marble counter'), ('dishes', 'a bowl of black lentils with grilled fish on top'),
         ('contact', 'the old port skyline of Jaffa seen from the water'), ('story', 'a hand painted wooden boat hull in blue and sand'),
         ('dishes', 'charred vegetables on a hot iron grill'), ('catch', 'sea salt and fresh herbs in small clay bowls')]


def plan(n: int = 30) -> list:
    """The picture plan of the fish restaurant: hero, logo, story, the dishes and the catch, then further scenes, `n` entries."""
    rows = [('hero', 'hero-shot', *PLAN[0][1:])] + [('symbol', 'logo', *PLAN[1][1:]), ('story', 'harbour', *PLAN[2][1:])]
    for k, (title, subject) in enumerate(DISHES):
        rows.append(('picture', f'dish-{k + 1}', subject, '4:3', 'dishes' if k < 4 else 'catch', title))
    for k, (section, subject) in enumerate(EXTRA):
        rows.append(('picture', f'scene-{k + 1}', subject, ('4:3', '1:1', '3:4', '16:9')[k % 4], section, 'משפחת דייגים מיפו'))
    out = []
    for role, ident, subject, ratio, section, quote in rows[:n]:
        out.append({'id': ident, 'kind': 'logo' if role == 'symbol' else 'image', 'role': role, 'subject': subject,
                    'alt': 'תמונה מהמסעדה בנמל יפו', 'quote': quote, 'ratio': ratio, 'place': f'home/{section}',
                    'must': role in ('hero', 'symbol')})
    return out


def brief2(n: int = 30, **changes) -> dict:
    brief = {'schema': DB.SCHEMA2,
             'idea': 'הדף נראה כמו בוקר בנמל יפו: הדגה מגיעה מהסירה, ולכן הים והחול מובילים כל אזור',
             'quote': 'דגים טריים מהסירה', 'direction': 'warm',
             'palette': {'primary': '#0b4f6c', 'accent': '#8a3b08', 'background': '#f4e3c1', 'ink': '#10212b'},
             'fonts': {'display': 'Frank Ruhl Libre', 'body': 'Heebo'},
             'pages': [{'id': 'home', 'job': 'המבקר מתאהב בדגה ומתקשר להזמין שולחן',
                        'sections': [{'id': i, 'name': name, 'job': f'המבקר מבין את {name} תוך שנייה'} for i, name in zip(SECTION_IDS, SCREENS)]}],
             'navigation': {'kind': 'bar', 'items': [{'label': 'המנות', 'to': 'dishes'}, {'label': 'צור קשר', 'to': 'contact'}],
                            'why': 'מסעדה עם דף אחד צריכה שני קיצורים בלבד, למנות ולהזמנה'},
             'motion': {'intent': 'גל עדין שמלווה את הגלילה ומזכיר את הים',
                        'moments': [{'where': 'hero', 'what': 'התמונה הראשית נחשפת לאט כמו עלייה מהמים'}]},
             'first_screen': 'The grilled fish fills the width and runs off the lower edge; the headline stands above the water line, the button beside it',
             'composition': [{'where': i, 'layout': how} for i, how in zip(SECTION_IDS, LAYOUTS)],
             'type_scale': {'headline': [40, 72], 'heading': [24, 40], 'body': [16, 20], 'small': [14, 14]},
             'components': [{'id': 'call', 'name': 'כפתור הזמנה', 'job': 'שיחה ישירה להזמנת שולחן', 'binds': 'call'},
                            {'id': 'catch', 'name': 'לוח הדגה', 'job': 'מציג את שמות הדגים של היום', 'binds': None}],
             'art_direction': 'warm editorial food photography, low morning sun from the left, 50mm lens, sea blue and sand colour grading',
             'assets': plan(n),
             'signature': 'קו גלים דק בצבע הים מפריד בין כל אזור לאזור',
             'voice': 'דייגים מיפו שמדברים קצר, חם ובלי מליצות',
             'not': ['לא תפריט של רשת מזון מהיר', 'לא תמונות מאגר של שפים זרים']}
    brief.update(changes)
    return brief


def sheet():
    return Fx.fact_sheet(PROMPT)


def problems_of(brief, **kw):
    kw.setdefault('functions', CS.functions_of(sheet()))
    return DB.validate_site(brief, sheet=sheet(), offered={n: 'required' for n in SCREENS}, script='hebrew', fixed_order=SCREENS,
                            locked=CS.stated_colours(PROMPT), **kw)


class Picture:
    """urlopen of the image provider: answers every request with a picture of the size asked (the provider's only double)."""

    SIZES = {'1K': {'16:9': (1376, 768), '4:3': (1200, 896), '1:1': (1024, 1024), '3:4': (896, 1200), '9:16': (768, 1376)},
             '2K': {'16:9': (2752, 1536), '9:16': (1536, 2752)}}

    def __init__(self, log=None, fail=lambda body: None, sleep=None):
        self.bodies, self.log, self.fail, self.sleep = [], log, fail, sleep

    def __call__(self, req, **kw):
        body = json.loads(req.data)
        self.bodies.append(body)
        if self.log is not None:
            self.log.append('picture')
        if self.sleep is not None:
            self.sleep()
        self.fail(body)
        config = body['generationConfig']['imageConfig']
        size = self.SIZES[config['imageSize']][config['aspectRatio']]
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(picture(size)).decode()}}]}}]}).encode())


@functools.lru_cache(maxsize=None)
def picture(size) -> bytes:
    return png('white', size, mark=True)


def text_of(body) -> str:
    return next(p['text'] for p in body['contents'][0]['parts'] if 'text' in p)


class Model(H.Provider):
    def complete_json(self, **kw):
        if kw['system'] == AD.SITE_SYSTEM:
            self.log.append({'role': 'art_director', 'user': kw['user'], 'endpoint': self.endpoint.name})
            Model.order.append('director')
            return copy.deepcopy(self.briefs.pop(0) if len(self.briefs) > 1 else self.briefs[0])
        answer = super().complete_json(**kw)
        Model.order.append(self.log[-1]['role'])
        return answer

    order: list = []


class World:
    """What outlives a worker: the object store, the provider's journal and the transport."""

    def __init__(self, **kw):
        self.store, self.journal, self.log = MemoryArtifactStore(), Durable(), []
        self.transport = Picture(log=self.log, **kw)

    def run(self, *, briefs=(None,), account=OWNER, env=ENV, raises=None, resume_from=None, prompt=PROMPT, capability=None):
        briefs = tuple(brief2() if b is None else b for b in briefs)
        real = IP.build_image_provider

        def provider(env_, journal=None, artifact_store=None, urlopen=None):
            return real(env_, journal=self.journal, artifact_store=self.store, urlopen=self.transport)
        Model.order = self.log
        captured = {}
        real_install = CS.install

        def install(engine, **kw):
            captured['engine'] = engine
            return real_install(engine, **kw)
        no_planner = lambda app, build_id, **kw: (0, Decimal('0'))     # the harness has no database; the planner spent nothing
        with mock.patch.object(IP, 'build_image_provider', provider), mock.patch.object(H, 'Provider', Model), \
                mock.patch.object(CS, 'install', install), mock.patch.object(W, '_site_planner_spend', no_planner):
            harness_store = {}
            original = H.BuildHarness

            class Harness(original):
                def __init__(inner, *a, **kw):
                    super().__init__(*a, **kw)
                    inner.workspace.storage = harness_store.setdefault('store', self.store)
            claim = H.ClaimPool
            if resume_from is not None:
                claim = functools.partial(H.ClaimPool, source='bld_1')
            with mock.patch.object(H, 'BuildHarness', Harness), mock.patch.object(H, 'ClaimPool', claim):
                h, engine, outcome = H.run_worker(account=account, env=env, briefs=briefs, raises=raises, resume_from=resume_from, prompt=prompt)
        return h, engine, outcome


def core_of(engine):
    return getattr(engine, 'core', engine)


class Validator(unittest.TestCase):
    def test_the_fish_restaurant_brief_is_valid(self):
        self.assertEqual(problems_of(brief2()), [])

    def test_a_component_may_bind_only_a_platform_function(self):
        bad = brief2()
        bad['components'][0]['binds'] = 'online_ordering'
        self.assertEqual([p['code'] for p in problems_of(bad)], ['BINDS_UNKNOWN'])

    def test_every_picture_has_a_place_in_the_brief(self):
        bad = brief2()
        bad['assets'][5]['place'] = 'home/menu'
        self.assertIn('ASSET_NO_PLACE', [p['code'] for p in problems_of(bad)])
        del bad['assets'][5]['place']
        self.assertIn('SCHEMA_SHAPE', [p['code'] for p in problems_of(bad)])

    def test_thirty_pictures_at_most_and_twenty_at_least(self):
        more = brief2()
        more['assets'].append({**more['assets'][-1], 'id': 'one-too-many'})
        self.assertIn('TOO_MANY_PICTURES', [p['code'] for p in problems_of(more)])
        self.assertIn('TOO_FEW_PICTURES', [p['code'] for p in problems_of(brief2(12))])

    def test_a_picture_claims_nothing_the_customer_did_not_say(self):
        for subject, code in (('our chef holding a fish in the kitchen', 'CLAIM_IN_PICTURE'),
                              ('a gold award plaque on the restaurant wall', 'CLAIM_IN_PICTURE'),
                              ('a chalk board with the number 050-1234567', 'CONTACT_IN_PICTURE')):
            bad = brief2()
            bad['assets'][4]['subject'] = subject
            self.assertIn(code, [p['code'] for p in problems_of(bad)], subject)
        bad = brief2()
        bad['assets'][4]['quote'] = 'מסעדת השנה של ישראל'
        self.assertIn('ASSET_NO_QUOTE', [p['code'] for p in problems_of(bad)])

    def test_the_hero_and_the_logo_must_be_planned_as_must(self):
        bad = brief2()
        bad['assets'][0]['must'] = False
        self.assertIn('MUST_MISSING', [p['code'] for p in problems_of(bad)])
        self.assertEqual(problems_of(bad, need_hero=False), [])

    def test_a_customer_who_refused_pictures_gets_the_logo_only(self):
        only_logo = brief2(assets=[plan()[1]])
        self.assertEqual(problems_of(only_logo, no_pictures=True), [])
        self.assertIn('PICTURES_REFUSED', [p['code'] for p in problems_of(brief2(), no_pictures=True)])

    def test_stock_photos_refused_is_not_pictures_refused(self):
        # one owner of the decision: the approved reading (the interpreter is told "no stock photos" is not "no pictures")
        self.assertIn('בלי תמונות מלאי', PROMPT)
        self.assertFalse(SA.engine_no_pictures(PROMPT))
        refused = PROMPT.split(SEM.SITE_LINE_PREFIX)[0] + SEM.encode_site(
            [{'key': 'site.pictures.none', 'decision': 'required', 'evidence': 'בלי תמונות', 'reason': 'said so'}])
        self.assertTrue(SA.engine_no_pictures(refused))
        self.assertFalse(SA.engine_no_pictures(refused.split(SEM.SITE_LINE_PREFIX)[0] + SEM.encode_site([])))
        # a request that was not read keeps the rule of every other site
        self.assertTrue(SA.engine_no_pictures('אתר למסעדה, בלי תמונות'))
        self.assertTrue(SA.engine_no_pictures('a restaurant site, no photos at all'))

    def test_no_picture_is_left_to_the_planner_on_an_engine_build(self):
        requirement = SimpleNamespace(id='img-1', key='media.image.generate', purpose='hero/brand visual', dependency_ids=())
        from omni_prod.generated_images import IMAGE_CAPABILITY
        requirement.key = IMAGE_CAPABILITY
        other = SimpleNamespace(id='x', key='integration.email', purpose='', dependency_ids=())
        import dataclasses

        @dataclasses.dataclass(frozen=True)
        class Plan:
            requirements: tuple
            notes: tuple = ()
        engine = SimpleNamespace(site_route=SC.Route('legacy', FP.REASON), site_crew_director=object())
        with mock.patch.dict(os.environ, {'OMNI_SITE_ART': 'owner'}):
            out = without_site_art_item_pictures(Plan((requirement, other)), engine=engine, request={'user_id': OWNER}, prompt=PROMPT)
            self.assertEqual(out.requirements, (other,))
            engine.site_route = SC.Route('legacy', 'not_content_only')
            self.assertEqual(without_site_art_item_pictures(Plan((requirement, other)), engine=engine, request={'user_id': OWNER}, prompt=PROMPT).requirements,
                             (requirement, other))


class TheBuild(unittest.TestCase):
    def test_the_director_writes_the_plan_first_and_every_picture_is_made_and_placed(self):
        world = World()
        h, engine, outcome = world.run()
        evidence = h.final['evidence_json']
        self.assertEqual(outcome, 'ready', (h.final.get('error_text'), core_of(engine).site_art, [c['role'] for c in Model.log]))
        self.assertEqual(evidence['site_route']['reason'], 'owner_full_page')
        self.assertLess(world.log.index('director'), world.log.index('picture'), world.log[:5])     # no picture before the brief
        self.assertLess(max(i for i, x in enumerate(world.log) if x == 'picture'), world.log.index('generator'))
        rep = core_of(engine).site_art
        self.assertEqual((rep['planned'], rep['delivered'], rep['failed']), (30, 30, []))
        self.assertEqual(len(world.transport.bodies), 30)
        look = brief2()['art_direction']
        for body in world.transport.bodies:
            self.assertIn(look, text_of(body))                       # one art direction on every picture
        records = core_of(engine).site_assets
        # 2026-12-30: the generated symbol makes the favicons and the share picture only; it is never a picture of the page
        self.assertEqual({r['id'] for r in records if r['source'] == 'generated'}, {a['id'] for a in plan()} - {'logo'})
        self.assertFalse(core_of(engine).site_art['header_logo']['used'])
        hero = next(r for r in records if r['role'] == 'hero')
        self.assertEqual((hero['place'], hero['lazy']), ('home/hero', False))
        self.assertTrue(next(r for r in records if r['id'] == 'scene-9')['lazy'])
        self.assertGreaterEqual(min(hero['width'], hero['height']), 780)
        spec = next(r for r in engine.spec.to_dict()['requirements'] if r['id'] == CS.ASSETS_REQUIREMENT)['text']
        for r in records:
            self.assertIn(r['marker'], spec)
        self.assertEqual([r['role'] for r in core_of(engine).site_art['images']][:1], ['hero'])
        self.assertEqual(evidence['site_route']['crew']['brief']['schema'], DB.SCHEMA2)
        self.assertEqual(core_of(engine).site_brief['sections'][0]['key'], SCREENS[0])        # the reviewer still reads the screens

    def test_a_wide_picture_is_asked_at_2k_at_its_price_and_no_setting_changes(self):
        world = World()
        h, engine, _ = world.run()
        sizes = {}
        for body in world.transport.bodies:
            config = body['generationConfig']['imageConfig']
            sizes.setdefault(config['aspectRatio'], set()).add(config['imageSize'])
        self.assertEqual(sizes, {'16:9': {'2K'}, '4:3': {'1K'}, '1:1': {'1K'}, '3:4': {'1K'}})
        wide = sum(1 for a in plan() if a['ratio'] == '16:9')
        rep = core_of(engine).site_art
        self.assertEqual(Decimal(rep['cost']['quoted_usd']), Decimal('0.0504') * wide + Decimal(PRICE) * (30 - wide))
        self.assertNotIn('OMNI_GOOGLE_IMAGE_SIZE', os.environ)

    def test_the_build_cap_holds_before_every_request(self):
        world = World()
        h, engine, outcome = world.run(env={**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.17'})
        rep = core_of(engine).site_art
        self.assertEqual(outcome, 'ready', h.final.get('error_text'))
        self.assertLessEqual(Decimal(rep['cost']['quoted_usd']), Decimal('3.00'))
        self.assertLess(len(world.transport.bodies), 30)
        self.assertEqual(rep['delivered'], len(world.transport.bodies))
        self.assertIn(f'נמסר עם {rep["delivered"]} מתוך 30 תמונות', rep['message'])
        self.assertTrue(rep['failed'][0]['reason'])
        made = {r['id'] for r in core_of(engine).site_assets}
        spec = next(r for r in engine.spec.to_dict()['requirements'] if r['id'] == CS.ASSETS_REQUIREMENT)['text']
        for miss in rep['failed']:
            self.assertNotIn(miss['id'], made)
            self.assertNotIn(f'"{miss["id"]}"', spec)          # a missing picture is never offered to the writer

    def test_a_missing_hero_stops_the_build_before_the_writer_is_paid(self):
        def fail(body):
            if 'a whole grilled sea bass' in text_of(body):
                raise OSError('boom')
        world = World(fail=fail)
        h, engine, _ = world.run(raises=SA.SiteArtHeroFailed)
        self.assertNotIn('generator', world.log)
        self.assertEqual(len(world.transport.bodies), 1)

    def test_a_restarted_worker_places_the_paid_pictures_and_asks_nothing(self):
        world = World()
        _, first, _ = world.run()
        paid = len(world.transport.bodies)
        world.log.clear()
        h, second, outcome = world.run()                   # the worker restarts before any spec checkpoint: the same build id
        self.assertEqual(outcome, 'ready', h.final.get('error_text'))
        self.assertEqual(len(world.transport.bodies), paid)
        self.assertNotIn('director', world.log)            # the kept brief, not a new plan
        self.assertEqual(core_of(second).site_assets, core_of(first).site_assets)

    def test_a_resume_from_the_spec_checkpoint_places_them_too(self):
        world = World()
        _, first, _ = world.run()
        paid = len(world.transport.bodies)
        checkpoint = H.spec_checkpoint(first, world.store, source='bld_1')     # this build, requeued: its pictures are kept under its id
        world.log.clear()
        h, second, outcome = world.run(resume_from=(world.store, checkpoint))
        self.assertEqual(outcome, 'ready', h.final.get('error_text'))
        self.assertEqual(len(world.transport.bodies), paid)
        self.assertNotIn('director', world.log)
        self.assertEqual({r['id'] for r in core_of(second).site_assets}, {a['id'] for a in plan()} - {'logo'})
        repo = core_of(second).repository_transform({'public/index.html': '<img src="148ai-asset://image/1">'})
        self.assertTrue(any(p.startswith('assets/148ai-image-') for p in repo), list(repo)[:8])

    def test_an_approved_engine_build_never_goes_on_without_its_picture_maker(self):
        world = World()
        _, first, _ = world.run()
        checkpoint = H.spec_checkpoint(first, world.store, source='bld_1')
        real = SA.install

        def without_the_maker(engine, **kw):
            out = real(engine, **kw)                               # the same prompt as the checkpoint's; only the maker is missing
            core_of(engine).site_engine_art = None
            return out
        for resume in (None, (world.store, checkpoint)):              # a first run, and a resume after a crash
            world.log.clear()
            with mock.patch.object(SA, 'install', without_the_maker):
                world.run(resume_from=resume, raises=SR.SiteEngineNotConfigured)
            self.assertNotIn('generator', world.log, resume is not None)
            self.assertNotIn('director', world.log, resume is not None)

    def test_an_unread_request_is_never_left_without_pictures_by_the_words_alone(self):
        world = World()                                               # the API host did not ask for the reading; the worker builds with the engine
        unread = PROMPT.split(SEM.SITE_LINE_PREFIX)[0]                # "בלי תמונות מלאי": the plain word rule reads it as no pictures
        world.run(prompt=unread, raises=SR.SiteEngineNotConfigured)
        self.assertNotIn('generator', world.log)
        self.assertEqual(world.transport.bodies, [])

    def test_another_account_and_the_flag_off_keep_the_brief_of_main(self):
        legacy = {**ENV, 'OMNI_SITE_LIBRARY': 'off'}
        for account, env in ((CUSTOMER, legacy), (OWNER, {**legacy, 'OMNI_SITE_FULL_PAGE': 'off'})):
            world = World()
            # no reading in either case: neither was asked for it (a read request with the engine off is refused, not rebuilt)
            h, engine, _ = world.run(account=account, env=env, prompt=PROMPT.split(SEM.SITE_LINE_PREFIX)[0], briefs=(H.code_brief(idea='הדף נראה כמו בוקר בנמל, כי דגים טריים מהסירה הם הסיבה שבאים', sections=[{'key': s, 'goal': f'המבקר מבין את {s} תוך שנייה'}
                                                                             for s in SCREENS], quote='דגים טריים מהסירה',
                                                                  palette={'primary': '#0b4f6c', 'accent': '#8a3b08', 'background': '#f4e3c1', 'ink': '#10212b'}),))
            self.assertIsNone(getattr(core_of(engine), 'site_engine_art', None), account)
            self.assertIsNone(getattr(core_of(engine), 'asset_id_check', None), account)
            self.assertEqual([c for c in Model.log if c['role'] == 'art_director' and 'picture_bounds' in c['user']], [])


class PageCheck(unittest.TestCase):
    RECORD = {'id': 'dish-1', 'source': 'generated', 'marker': '148ai-asset://image/4', 'file': 'assets/148ai-image-4.jpg', 'place': 'home/dishes', 'lazy': True}

    def states(self, page):
        return [p['state'] for p in a4.check_assets({'public/index.html': page}, [self.RECORD])]

    def test_the_page_shows_each_planned_picture_at_its_place(self):
        good = '<section id="dishes"><img src="assets/148ai-image-4.jpg" data-148-asset="dish-1" loading="lazy" alt="a"></section>'
        self.assertEqual(self.states(good), [])
        self.assertEqual(self.states('<section id="dishes"></section>'), ['missing'])
        self.assertEqual(self.states(good.replace('data-148-asset="dish-1" ', '')), ['no_id'])
        self.assertEqual(self.states(good.replace('id="dishes"', 'id="story"')), ['misplaced'])
        self.assertEqual(self.states(good.replace(' loading="lazy"', '')), ['loading'])


if __name__ == '__main__':
    unittest.main()
