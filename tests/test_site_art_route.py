"""The owner, 2026-12-22 ("אני לא רוצה את המסלול הישן"): a picture for each dish, product or service, or several pictures, stays on the section-library route
for the owner's account (OMNI_SITE_ART=owner), where site_art draws them; no site goes to the legacy path because of pictures. Every other account keeps
the old exits exactly. The capability planner's own per-item pictures are then taken out of the worker's plan (generated_images.without_site_art_item_pictures)
so a dish is not paid twice. The acceptance brief is the owner's fish restaurant in Jaffa, once as it is and once with "תמונה לכל מנה בתפריט"."""
from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import a4
from omni_prod import generated_images as G
from omni_prod import site_content as SC
from tests.test_site_art_planner_items import DISHES, RESTAURANT, RESTAURANT_NO_ASK, compile_contract, image_reqs

OWNER = {'user_id': 'usr_GCWlMxENgr9vpwph'}
OTHER = {'user_id': 'usr_someone_else'}
ASK = 'תמונה לכל מנה בתפריט.'

REQUEST = (
    'אתר תדמית למסעדת דגים כשרה בנמל יפו. שם העסק: "מלח ורשת". סגנון: חם ומזמין. צבעים: כחול כהה, לבן וזהב. האתר בעברית, עמוד אחד. אתר תוכן בלבד, בלי לשמור פרטים של מבקרים.\n'
    'מבנה האתר:\n'
    '1. פתיח: דגים טריים על הגחלים, כשר, מול הים של יפו. כפתור חיוג בולט.\n'
    '2. מה אנחנו עושים: דניס שלם על הגחלים, קבב דגים על מקל קינמון, טונה צרובה בציפוי שומשום, מרק דגים ים תיכוני.\n'
    '3. הסיפור שלנו: התחלנו עם דוכן דגים קטן על הרציף. המטבח כולו פרווה, בלי בשר ובלי חלב.\n'
    '4. איך זה עובד: שלושה שלבים. דג טרי על הקרח, גחלים לוהטות, שולחן מול הסירות.\n'
    '5. תפריט: ראשונות: לחם מהתנור עם זעתר ושמן זית 26 ש"ח, סביצ\'ה מוסר ים עם לימון 64 ש"ח, חציל שרוף עם טחינה 48 ש"ח, סלט עגבניות ובצל 44 ש"ח. '
    'עיקריות: דניס שלם על הגחלים 132 ש"ח, קבב דגים על מקל קינמון 98 ש"ח, טונה צרובה בציפוי שומשום 128 ש"ח, פילה לברק עם ירקות שורש 124 ש"ח. '
    'מרקים: מרק דגים ים תיכוני 58 ש"ח. קינוחים: מלבי קוקוס עם פיסטוק 38 ש"ח, עוגת שמן זית ותפוז 42 ש"ח.\n'
    '6. צור קשר: רחוב רציף הנמל 1, יפו. טלפון: 03-9000000.\n')
BRIEF = ('--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
         'Customer facts (the customer\'s own words from the conversation; show exactly these values and never other or additional ones): 03-9000000 | רחוב רציף הנמל 1, יפו\n'
         'Call button: the button the customer asked for dials their phone -- a tel: link to +97239000000; never a dead button or a "#" link.\n'
         'Sign-in: NONE. Do not add login, sessions, users or roles.\n'
         'Do not store personal or contact details of people.\n'
         'Product kind: CONTENT-ONLY website. Visitors only read the page and nothing from visitors is saved; no accounts, no record-saving forms and no record APIs. '
         'Show the content, prices and links exactly as given.\n'
         'Product decisions v1: {"version":1,"persistence":"none","source":"customer"}\n'
         'Audience: Customers / the public\n'
         'Main action: אתר תדמית למסעדת דגים כשרה ביפו\n'
         'Screens: פתיח, מה אנחנו עושים, הסיפור שלנו, איך זה עובד, תפריט, צור קשר\n'
         'Initial content: רחוב רציף הנמל 1, יפו; טלפון 03-9000000\n'
         'Language: Hebrew, right-to-left; dates shown as DD/MM/YYYY.\n'
         'Design: style warm; primary colour #1e3a5f; palette #1e3a5f, #ffffff, #c9a227; requested colour description \'כחול כהה, לבן וזהב\'.\n'
         'Logo: a text logo with the product name in the header.\n')
FISH = REQUEST + BRIEF
FISH_ASKED = REQUEST + ASK + '\n' + BRIEF


def on(**extra):
    return mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', 'OMNI_SITE_ART': 'owner', **extra})


def decide(prompt, request=OWNER):
    return SC.decide(prompt, request, year='2026')


class TheRouteOfAPicturePerItem(unittest.TestCase):
    def test_the_fish_restaurant_takes_the_library_route_as_it_is_and_with_a_picture_for_every_dish(self):
        with on():
            for name, prompt in (('as it is', FISH), ('a picture per dish', FISH_ASKED)):
                with self.subTest(name):
                    route = decide(prompt)
                    self.assertEqual((route.route, route.reason), ('section_library', 'all preconditions hold'))

    def test_a_picture_per_product_service_or_item_stays_on_the_route_for_the_owner(self):
        with on():
            for ask in ('תמונה לכל מנה בתפריט.', 'אני רוצה תמונה לכל שירות.', 'תמונה של כל מוצר.'):
                with self.subTest(ask):
                    self.assertEqual(decide(REQUEST + ask + '\n' + BRIEF).route, 'section_library')

    def test_a_picture_beside_each_category_in_a_gallery_stays_on_the_old_route_for_the_owner_too(self):
        """Review of #910: a photo studio asking "תמונה ליד כל קטגוריה בגלריה" would lose its pictures silently (the library has no gallery with content yet, and the
        planner's category pictures are taken out of the plan): category and gallery stay as on main until the gallery is built."""
        with on():
            for ask in ('תמונה ליד כל קטגוריה בגלריה.', 'אני רוצה תמונה לכל קטגוריה.', 'תמונה לכל מנה בגלריה.', 'a picture for each category.'):
                with self.subTest(ask):
                    got = decide(REQUEST + ask + '\n' + BRIEF)
                    self.assertEqual(got.route, 'legacy')
                    self.assertTrue(got.reason.startswith('beyond_one_page: picture_per_item'), got.reason)

    def test_only_a_dish_a_product_or_a_service_is_exempt_every_other_thing_a_picture_is_asked_for_stays_on_the_old_route(self):
        """Review of #910 (an allow list, not a ban list): a picture for each room, project, kind, area, course, property or a gallery in ANOTHER sentence or a
        portfolio keeps the old route (where the planner draws it), also when it comes with a dish; the full fish brief with the ask stays on this route."""
        with on():
            for ask in ('תמונה לכל חדר.', 'תמונה לכל פרויקט.', 'תמונה לכל סוג.', 'תמונה לכל תחום.', 'תמונה לכל קורס.', 'תמונה לכל נכס.',
                        'תמונה לכל מנה ותמונה לכל חדר.', 'תמונה לכל מנה ולכל חדר.', 'תמונה לכל מנה וחדר.', 'תמונה לכל מנה בתפריט ולכל חדר.',
                        'תמונה לכל מנה וגם לכל חדר.', 'תמונה לכל מנה, וגם לכל חדר.', 'תמונה ליד כל מנה וליד כל חדר.', 'תמונה עבור כל מנה ועבור כל חדר.',
                        'לכל חדר תמונה ולכל מנה תמונה.', 'ליד כל חדר תמונה וליד כל מנה תמונה.', 'תמונות של המנות ושל החדרים.',
                        'תמונה לכל שירות שלנו ולכל פרויקט.', 'תמונה לכל מנה או חדר.', 'תמונה לכל מנה/חדר.', 'a photo for each dish and each room.',
                        'a photo for each dish and for every room.',
                        'תמונה לכל מנה בתפריט וכן תמונות לחדרים.', 'אני רוצה תמונה לכל מנה, ובנוסף גם לכל אחד מהחדרים.', 'תמונה לכל מנה טעימה וחדר.',
                        'תמונה לכל מנה בתפריט, חדרים גם.', 'תמונה לכל מנה. יש גם גלריה.', 'תמונה לכל מנה. כאן יהיה תיק עבודות.', 'a picture for each project.'):
                with self.subTest(ask):
                    self.assertEqual(decide(REQUEST + ask + '\n' + BRIEF).route, 'legacy')
            for ask in ('תמונה לכל מנה בתפריט.', 'תמונה לכל שירות ותמונה לכל מוצר.', 'תמונה לכל אחת מהמנות.', 'תמונה לכל מנה, אנחנו פתוחים כל יום.',
                        'תמונה יפה לכל מנה בכל המסכים.', 'תמונה לכל מנה. בלי גלריה.', 'תמונה לכל מנה ללא גלריה.', 'תמונה לכל פריט בתפריט.',
                        'תמונות של כל המנות.', 'תמונה לכל מנה ובכל המסכים.', 'תמונה לכל מנה ולכל מוצר.', 'a photo for each dish and each product.'):
                with self.subTest(ask):
                    self.assertEqual(decide(REQUEST + ask + '\n' + BRIEF).route, 'section_library')
            self.assertEqual(decide(FISH_ASKED).route, 'section_library')

    def test_a_stated_number_of_pictures_goes_to_the_old_route_for_every_account_until_the_gallery(self):
        """Review of #910: "3 pictures of the restaurant" on this route made the planner buy 3 general pictures and then failed the build (the asset plan
        puts 2 to 3 in a gallery the route cannot render, image_place_gallery). Until the gallery of this route it leaves, as on main, for the owner too."""
        for request in (OWNER, OTHER):
            with on():
                for ask in ('אני רוצה 3 תמונות של המסעדה.', 'שלוש תמונות של האוכל.', 'גלריה של 6 תמונות.'):
                    with self.subTest(account=request['user_id'], ask=ask):
                        got = decide(REQUEST + ask + '\n' + BRIEF, request)
                        self.assertEqual((got.route, got.reason), ('legacy', 'several_pictures'))

    def test_every_other_account_and_the_flag_off_keep_the_old_exits_by_name(self):
        for flags, request in ((dict(), OTHER), (dict(OMNI_SITE_ART='off'), OTHER), (dict(OMNI_SITE_ART='off'), OWNER)):
            for ask, reason in (('תמונה לכל מנה בתפריט.', 'beyond_one_page: picture_per_item'), ('אני רוצה 3 תמונות של המסעדה.', 'several_pictures')):
                with self.subTest(account=request['user_id'], flags=flags, ask=ask):
                    with on(**flags):
                        got = decide(REQUEST + ask + '\n' + BRIEF, request)
                    self.assertEqual(got.route, 'legacy')
                    self.assertTrue(got.reason.startswith(reason), got.reason)

    def test_a_gallery_the_customer_asked_for_by_number_still_goes_on_for_the_owner(self):
        with on():
            got = decide(REQUEST + 'גלריה של 6 תמונות.\n' + BRIEF)
        self.assertEqual((got.route, got.reason), ('legacy', 'several_pictures'))

    def test_a_page_per_item_and_the_owner_adding_content_later_still_leave_the_route(self):
        with on():
            got = decide(REQUEST + 'עמוד נפרד לכל מנה.\n' + BRIEF)
        self.assertEqual(got.route, 'legacy')
        self.assertTrue(got.reason.startswith('beyond_one_page'), got.reason)


def owner_engine(route='section_library'):
    return SimpleNamespace(core=SimpleNamespace(site_route=SimpleNamespace(route=route)))


class ThePlannerDoesNotPayTheDishesAgain(unittest.TestCase):
    """The real planner (ProductArchitect.compile) of a menu with the ask, then the worker's filter."""

    @classmethod
    def setUpClass(cls):
        cls.contract = compile_contract(RESTAURANT)
        cls.plan = cls.contract.capability_plan

    def items(self, plan):
        return [r for r in plan.requirements if r.key == G.IMAGE_CAPABILITY and r.purpose == a4.ITEM_PURPOSE]

    def test_the_planner_asks_a_picture_per_dish_and_the_filter_takes_exactly_those_out_for_the_owner_on_the_route(self):
        self.assertEqual(tuple(r.constraints['subject'] for r in self.items(self.plan)), DISHES)
        with on():
            got = G.without_site_art_item_pictures(self.plan, engine=owner_engine(), request=OWNER)
        self.assertEqual(self.items(got), [])
        self.assertEqual([r.id for r in got.requirements], [r.id for r in self.plan.requirements if r.purpose != a4.ITEM_PURPOSE])
        self.assertTrue(any(str(n).startswith('site-art-draws-item-pictures: 4') for n in got.notes), got.notes)
        self.assertTrue([r for r in got.requirements if r.key == G.IMAGE_CAPABILITY], 'the default hero stays')

    def test_a_requirement_that_depends_on_an_item_picture_the_filter_takes_out_is_refused_not_guessed(self):
        """Review of #910 (a surviving mutation): the filter refuses, by name, a plan where another requirement depends on a picture it would remove."""
        import dataclasses
        items = self.items(self.plan)
        other = dataclasses.replace(self.plan.requirements[0], id='cap-depends-on-a-dish', dependency_ids=(items[0].id,))
        plan = dataclasses.replace(self.plan, requirements=tuple(self.plan.requirements) + (other,))
        with on():
            with self.assertRaises(ValueError) as caught:
                G.without_site_art_item_pictures(plan, engine=owner_engine(), request=OWNER)
        self.assertIn('cap-depends-on-a-dish', str(caught.exception))

    def test_another_account_the_legacy_route_the_flag_off_and_a_menu_without_the_ask_get_the_same_plan_object(self):
        no_ask = compile_contract(RESTAURANT_NO_ASK).capability_plan
        with on():
            self.assertIs(G.without_site_art_item_pictures(self.plan, engine=owner_engine(), request=OTHER), self.plan)
            self.assertIs(G.without_site_art_item_pictures(self.plan, engine=owner_engine('legacy'), request=OWNER), self.plan)
            self.assertIs(G.without_site_art_item_pictures(self.plan, engine=SimpleNamespace(core=SimpleNamespace()), request=OWNER), self.plan)
            self.assertIs(G.without_site_art_item_pictures(no_ask, engine=owner_engine(), request=OWNER), no_ask)
        with on(OMNI_SITE_ART='off'):
            self.assertIs(G.without_site_art_item_pictures(self.plan, engine=owner_engine(), request=OWNER), self.plan)

    def test_a_picture_for_each_thing_that_is_not_a_dish_a_product_or_a_service_keeps_the_planners_pictures(self):
        """Review of #910: an area, an article, a collection (words the one-page exit does not know) or a gallery: site_art draws nothing for them, so the plan is
        given back as it is, never emptied; the fish brief with its ask is emptied as before."""
        with on():
            for ask in ('תמונה לכל אזור.', 'תמונה לכל כתבה.', 'תמונה לכל קולקציה.', 'תמונה לכל מנה ותמונה לכל כתבה.', 'תמונה לכל מנה. יש גם גלריה.', 'תמונה לכל מנה ולכל חדר.',
                        'תמונות של המנות ושל החדרים.', 'a photo for each dish and each room.',
                        'תמונה לכל מנה בתפריט וכן תמונות לחדרים.', 'תמונה לכל מנה טעימה וחדר.'):
                with self.subTest(ask):
                    self.assertIs(G.without_site_art_item_pictures(self.plan, engine=owner_engine(), request=OWNER, prompt=REQUEST + ask + '\n' + BRIEF), self.plan)
            got = G.without_site_art_item_pictures(self.plan, engine=owner_engine(), request=OWNER, prompt=FISH_ASKED)
            self.assertEqual(self.items(got), [])

    def test_the_worker_calls_the_filter_right_after_the_free_game_filter(self):
        import inspect
        from omni_prod import worker_tasks
        src = inspect.getsource(worker_tasks._run_live_build_job)
        self.assertLess(src.index('without_free_game_pictures(capability_plan'), src.index('without_site_art_item_pictures(capability_plan'))
        self.assertLess(src.index('without_site_art_item_pictures(capability_plan'), src.index('prepare_image_prompts('))


MENU_GROUPS = (('ראשונות', (('לחם מהתנור עם זעתר ושמן זית', 26), ('סביצ\'ה מוסר ים עם לימון', 64), ('חציל שרוף עם טחינה', 48), ('סלט עגבניות ובצל', 44))),
               ('עיקריות', (('דניס שלם על הגחלים', 132), ('קבב דגים על מקל קינמון', 98), ('טונה צרובה בציפוי שומשום', 128), ('פילה לברק עם ירקות שורש', 124))),
               ('מרקים', (('מרק דגים ים תיכוני', 58),)),
               ('קינוחים', (('מלבי קוקוס עם פיסטוק', 38), ('עוגת שמן זית ותפוז', 42))))
SERVICES = ('דניס שלם על הגחלים', 'קבב דגים על מקל קינמון', 'טונה צרובה בציפוי שומשום', 'מרק דגים ים תיכוני')


def fish_document():
    return {'sections': {
        'process': {'steps': [{'title': t} for t in ('דג טרי על הקרח', 'גחלים לוהטות', 'שולחן מול הסירות')]},
        'services': {'items': [{'title': t} for t in SERVICES]},
        'pricelist': {'groups': [{'title': g, 'items': [{'name': n, 'price': '@price:1'} for n, _p in items]} for g, items in MENU_GROUPS]}}}


def english(text):
    """A stand-in translation: English words only, a different line for each title (the request is a different request for each)."""
    import hashlib
    code = hashlib.sha256(text.encode('utf-8')).hexdigest()
    return 'a plated dish of fresh fish number ' + ' '.join('x' + chr(97 + int(c, 16)) for c in code[:4]) + ' on a table'


def run_fish(prompt, document=None, kind='kosher fish restaurant'):
    """site_art.install and the item hook on the fish document, with Google's HTTP call the one fake. "מסעדת דגים" is no word of the catalogue (it names
    "מסעדה"), so the business type comes from the bounded classifier call, as in the worker."""
    from tests.test_site_art import MemoryArtifactStore, Transport, ON, make_provider, engine, Durable
    from tests.test_site_art_items import REAL, sa_install, sheet
    t, store, journal, eng = Transport(), MemoryArtifactStore(), Durable(), engine(story_open=True)
    out = sa_install(eng, request={'user_id': OWNER['user_id'], 'prompt': prompt}, prompt=prompt, build_id='b1', translate=english,
                     provider_factory=lambda: make_provider(t, env=REAL, store=store, journal=journal), env=ON, store=store,
                     classify=lambda text: kind)
    sh = sheet()
    eng.core.site_item_art(document or fish_document(), sh)
    return SimpleNamespace(t=t, sheet=sh, rep=eng.core.site_art, out=out)


class TheFishRestaurantAcceptance(unittest.TestCase):
    """The owner's brief, once as it is and once with the ask: eleven dishes, eleven pictures, the four services that are also dishes drawn once, and
    nothing in a request that a kosher, pareve fish kitchen cannot serve."""

    def test_eleven_dishes_get_eleven_pictures_and_the_requests_forbid_what_the_kitchen_does_not_serve(self):
        for name, prompt in (('as it is', FISH), ('a picture per dish', FISH_ASKED)):
            with self.subTest(name):
                r = run_fish(prompt)
                dishes = [p for p in r.sheet.images if p.startswith('dish')]
                self.assertEqual(len(dishes), 11)
                self.assertEqual(len({r.sheet.images[p]['src'] for p in dishes}), 11)                         # each dish its own picture
                for n, title in enumerate(SERVICES, start=1):                                                   # a service that is also a dish: one picture
                    dish = next(p for p in dishes if r.sheet.images[p]['alt'] == title)
                    self.assertEqual(r.sheet.images[f'service{n}']['src'], r.sheet.images[dish]['src'])
                self.assertEqual(r.rep['items_summary']['not_drawn'], [])
                item_bodies = [b for b in r.t.bodies if 'must not show any of' in json.dumps(b, ensure_ascii=False)]
                self.assertEqual(len(item_bodies), 11 + 3)                                                      # 11 different titles and 3 steps, never a title twice
                # the requests go out in parallel, so their order is no order of dishes: each one is picked by ITS dish (the stand-in translation is a line of its own)
                titles = [r.sheet.images[p]['alt'] for p in dishes] + [t for t in ('דג טרי על הקרח', 'גחלים לוהטות', 'שולחן מול הסירות')]
                self.assertEqual(len(set(titles)), 14)
                for title in titles:
                    said = [json.dumps(b, ensure_ascii=False) for b in item_bodies if english(title) in json.dumps(b, ensure_ascii=False)]
                    self.assertEqual(len(said), 1, title)
                    for word in ('shrimp', 'octopus', 'seafood', 'cheese', 'meat'):                                 # every dish, the kebab included
                        self.assertIn(word, said[0], f'{title}: {word}')


class TheForwardAndBackwardOfAFormWord(unittest.TestCase):
    """A kosher meat restaurant whose desserts are pareve: its burgers, kebabs and roasts are meat and may show it, whatever side or sauce they name; a dish of
    the fish menu, a vegan burger and a fish patty may not."""
    MEAT_DISHES = ('המבורגר עם פטריות', 'צלי בקר בחומוס', 'קבב טלה עם חציל', 'שווארמה בפיתה עם חומוס', 'בורגר אנגוס עם פטריות')

    def test_a_meat_restaurant_with_pareve_desserts_keeps_the_picture_of_its_meat_dishes_free_to_show_meat(self):
        prompt = ('אתר תדמית למסעדת בשרים כשרה בחיפה. כל הקינוחים פרווה. שם העסק: "הגריל". האתר בעברית, עמוד אחד.\n'
                  '1. פתיח: בשרים על האש.\n2. תפריט: ' + ', '.join(f'{d} {50 + n} ש"ח' for n, d in enumerate(self.MEAT_DISHES)) + '.\n3. צור קשר: טלפון 03-9000000.\n')
        document = {'sections': {'pricelist': {'groups': [{'title': 'עיקריות', 'items': [{'name': d, 'price': '@price:1'} for d in self.MEAT_DISHES]}]}}}
        with on():
            r = run_fish(prompt, document, 'kosher restaurant')
        bodies = [json.dumps(b, ensure_ascii=False) for b in r.t.bodies if 'illustrates' in json.dumps(b, ensure_ascii=False)]
        self.assertEqual(len(bodies), len(self.MEAT_DISHES))
        for body in bodies:
            ban = body.split('must not show any of:')[-1].split('.')[0] if 'must not show any of' in body else ''
            self.assertNotIn('meat', ban, body[:300])                                                       # a meat dish is not forbidden meat
            self.assertIn('cheese', ban)                                                                    # the rest of the kitchen's rules stay

    def test_the_word_right_after_a_form_word_decides_only_when_it_is_a_whole_word_of_the_closed_list_and_every_other_title_is_as_on_main(self):
        from omni_prod import site_art as SA
        general = ('cheese', 'meat', 'octopus', 'poultry', 'seafood', 'shrimp')
        forbidden = ('קבב דגים על מקל קינמון', 'קבבי דגים', 'קציצת דג', 'ההמבורגר הטבעוני', 'המבורגר טבעוני', 'קציצות דגים בעגבניות', 'סטייק טונה',
                     'סטייק סלמון', 'סטייק כרובית', 'נקניקיות טבעוניות', 'שווארמה סייטן', 'קבב לוקוס', 'קציצות מוסר ים', 'קבב אמנון',
                     'קציצות עדשים')
        free = ('קבב', 'קבב כבש', 'קציצות בשר', 'המבורגר', 'צלי בקר', 'קבב עם חומוס', 'קבב טלה עם חציל', 'קבב בקר עם סלט ירקות', 'קציצות בקר ועדשים',
                'שווארמה בפיתה עם חומוס', 'צלי אסאדו עם ירקות שורש', 'בורגר אנגוס עם פטריות', 'המבורגר 200 גרם עם סלט ירקות', 'המבורגר עם פטריות',
                'צלי בקר בחומוס', 'המבורגר בחומוס', 'סטייק', 'סטייק אנטריקוט', 'נקניק', 'המבורגר הדגל', 'סטייק הדגל', 'המבורגר דגנים',
                'שווארמה צלחת חומוס', 'שווארמה פיתה חומוס', 'קבב פיתה חומוס', 'סטייק רוטב פטריות', 'קבב תבשיל עדשים', 'מיקס גריל קבב סלט ירקות',
                'קבב דגים וכבש', 'קבב חומוס', 'שווארמה חומוס צ\'יפס סלט', 'קבב חומוס טחינה', 'צלי פטריות', 'קבב חציל')
        poultry_free = ('שניצל', 'שניצל פילה', 'שניצל עם ירקות', 'שניצל פרגית עם ירקות', 'שניצל פיתה חומוס')
        for title in forbidden:
            self.assertIn('meat', SA.item_exclusions(general, title), title)
        for title in free:
            self.assertNotIn('meat', SA.item_exclusions(general, title), title)
        for title in poultry_free:
            self.assertNotIn('poultry', SA.item_exclusions(general, title), title)
        self.assertIn('poultry', SA.item_exclusions(general, 'שניצל סויה'))
        with mock.patch.object(SA, '_made_of_another_material', lambda thing, title: False):                    # main's rule: a form word always lifts the ban
            on_main = {t: SA.item_exclusions(general, t) for t in free + poultry_free + forbidden}
        for title in free + poultry_free:                                                                     # outside the closed list: exactly as on main
            self.assertEqual(SA.item_exclusions(general, title), on_main[title], title)


if __name__ == '__main__':
    unittest.main()
