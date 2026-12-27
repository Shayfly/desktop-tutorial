"""The owner's restaurant on his account (2026-12-25, the orchestrator relaying the restaurant audit; OMNI_SITE_ART=owner):

  the header logo:  the paid Google symbol is also the header's logo beside the name, when there is no kit, upload or icon (site_art.header_symbol);
                    the name stays real text; a symbol that fails its check leaves the name alone, as before;
  the menu:         the price list's groups fold (<details>), the first open, with no script; every dish stays in the page, and print shows them all;
  other accounts:   the page is the page main builds (no key, no markup).

The brief is the owner's fish restaurant in Jaffa (tests/test_site_art_route.py). The render is the platform's (site_content.render), the pictures are
the real site_art code with Google's HTTP call the one fake, and the browser part is a real Chromium at 390 and 320 px, right-to-left and left-to-right.
Mutations: tests/negative_controls/site_restaurant.json."""
from __future__ import annotations

import base64
import copy
import io
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from omni_prod import a4
from omni_prod import site_art as SA
from omni_prod.site_content import agents as A
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import render as R
from tests.test_site_art import PROMPT as SA_PROMPT, Transport, engine, install, make_provider, png
from tests.test_site_art_route import FISH, MENU_GROUPS, SERVICES

OWNER = 'usr_GCWlMxENgr9vpwph'
ORDER = ['hero', 'services', 'about', 'process', 'pricelist', 'contact']
TITLES = {'services': 'מה אנחנו עושים', 'about': 'הסיפור שלנו', 'process': 'איך זה עובד', 'pricelist': 'תפריט', 'contact': 'צור קשר'}
DISHES = [n for _g, items in MENU_GROUPS for n, _p in items]
from tests.test_site_content_engine import PROMPT as PROMPT_LAW   # noqa: E402 -- the law-firm production row


def fish_doc() -> dict:
    """The fish restaurant's copy as the content model writes it: the customer's own dishes, each price a reference to the price the customer gave."""
    sheet = Fx.fact_sheet(FISH)
    by_label = {p['label']: p['id'] for p in sheet.prices}
    return {'schema': '148ai.site_content/1', 'name': 'מלח ורשת', 'tagline': 'מסעדת דגים כשרה · נמל יפו',
            'description': 'מסעדת דגים כשרה בנמל יפו: דגים טריים על הגחלים, מול הים.',
            'layout': {'services': 'cards', 'process': 'steps'},
            'sections': {
                'hero': {'eyebrow': 'נמל יפו', 'title': 'דגים טריים על הגחלים, מול הים של יפו', 'lead': 'מטבח כשר ופרווה, דג טרי מהסירה לשולחן.',
                         'cta': 'להזמנת שולחן'},
                'services': {'title': 'מה אנחנו עושים', 'items': [{'title': t, 'desc': 'מנה מהגחלים, טרייה מהבוקר.'} for t in SERVICES]},
                'about': {'title': 'הסיפור שלנו', 'paragraphs': ['התחלנו עם דוכן דגים קטן על הרציף. המטבח כולו פרווה, בלי בשר ובלי חלב.']},
                'process': {'title': 'איך זה עובד', 'steps': [{'title': t, 'desc': 'כך מגיע הדג אליכם.'} for t in
                                                              ('דג טרי על הקרח', 'גחלים לוהטות', 'שולחן מול הסירות')]},
                'pricelist': {'title': 'תפריט', 'groups': [{'title': g, 'items': [{'name': n, 'price': by_label[n]} for n, _p in items]}
                                                           for g, items in MENU_GROUPS]},
                'contact': {'title': 'צור קשר', 'lead': 'מתקשרים, ושולחן מחכה לכם.'}}}


def data_uri(raw: bytes, mime='image/png') -> str:
    return f'data:{mime};base64,' + base64.b64encode(raw).decode()


def fish_sheet(*, logo: bytes | None = None, dish_pictures: bool = False):
    sheet = Fx.fact_sheet(FISH)
    if logo is not None:
        side = Image.open(io.BytesIO(logo)).width
        sheet.images['icon'] = {'src': data_uri(logo), 'alt': '', 'width': side, 'height': side}
    if dish_pictures:
        from PIL import ImageDraw
        for gi, (_g, items) in enumerate(MENU_GROUPS):
            for ii, (name, _p) in enumerate(items):
                im = Image.new('RGB', (480, 360), (40 + 40 * gi, 90 + 12 * ii, 120))
                ImageDraw.Draw(im).ellipse((140, 90, 340, 270), fill=(235, 225, 200))
                out = io.BytesIO()
                im.save(out, 'JPEG', quality=70)
                sheet.images[f'dish{gi + 1}_{ii + 1}'] = {'src': data_uri(out.getvalue(), 'image/jpeg'), 'alt': name, 'width': 480, 'height': 360}
    return sheet


def contract():
    from omni_prod import vertical_palettes as VP
    return R.render_contract(FISH, VP.palette_for('restaurants')[1])[0]


def fish_page(*, accordion: bool, logo: bytes | None = None, dish_pictures: bool = False, direction='warm') -> str:
    ct = contract()
    return R.render(fish_doc(), fish_sheet(logo=logo, dish_pictures=dish_pictures), ct, expect_fp=ct['fingerprint'], direction=direction, year='2026',
                    outline_titles=TITLES, order=ORDER, windows=(), menu_accordion=accordion)[0]


def _png(im) -> bytes:
    out = io.BytesIO()
    im.save(out, 'PNG')
    return out.getvalue()


def a_symbol() -> bytes:
    """What Google answers for the symbol in tests/test_site_art.Transport: a red disc on white."""
    return SA._png_of(png('white', (320, 320), mark=True))


# ---- the header logo: the check --------------------------------------------------------------------------------------------------
class TheHeaderSymbol(unittest.TestCase):
    def test_the_white_ground_becomes_transparent_and_a_white_halo_rings_the_mark(self):
        # the orchestrator's review of 2026-12-25: a white square on a cream page looked pasted on; the page's own background shows instead
        logo, why = SA.header_symbol(a_symbol())
        self.assertIsNone(why)
        im = Image.open(io.BytesIO(logo))
        self.assertEqual((im.format, im.mode, im.width == im.height), ('PNG', 'RGBA', True))
        self.assertLessEqual(im.width, SA.HEADER_SYMBOL_SIDE)
        c = im.width // 2
        self.assertEqual(im.getpixel((0, 0))[3], 0)                                   # the ground: transparent, a corner
        self.assertEqual(im.getpixel((c, 3))[3], 0)                                   # and the edge between corners (it was a white tile)
        self.assertEqual(im.getpixel((c, c))[3], 255)                                 # the mark: opaque, its own colour
        self.assertGreater(im.getpixel((c, c))[0], 150)
        self.assertLess(im.getpixel((c, c))[1], 100)
        row = [im.getpixel((x, c)) for x in range(im.width)]
        edge = next(x for x, px in enumerate(row) if px[3] == 255 and px[1] < 100)      # the first pixel of the mark from the left
        halo = row[edge - SA.HEADER_SYMBOL_HALO]
        self.assertGreater(halo[3], 0)                                                # just outside it: the white halo
        self.assertGreater(min(halo[:3]), 230)

    def test_a_mark_too_pale_for_a_light_page_leaves_the_name_alone(self):
        from PIL import ImageDraw
        pale = Image.new('RGB', (300, 300), 'white')
        ImageDraw.Draw(pale).ellipse((100, 100, 200, 200), fill='#f5e88a')          # a pale yellow disc on white
        logo, why = SA.header_symbol(SA._png_of(_png(pale)))
        self.assertIsNone(logo)
        self.assertIn('too pale for a light header', why)

    def test_a_large_symbol_is_brought_down_to_the_header_size(self):
        logo, _ = SA.header_symbol(SA._png_of(png('white', (1024, 1024), mark=True)))
        self.assertEqual(Image.open(io.BytesIO(logo)).size, (SA.HEADER_SYMBOL_SIDE, SA.HEADER_SYMBOL_SIDE))

    def test_a_symbol_that_is_not_square_is_padded_never_stretched(self):
        logo, _ = SA.header_symbol(SA._png_of(png('white', (600, 300), mark=True)))
        im = Image.open(io.BytesIO(logo)).convert('RGBA')
        side = im.width
        # the mark of a 600 x 300 picture is an ellipse 200 x 150 (4:3): padded, it keeps 4:3; stretched to a square it would be 2:3
        red = [(x, y) for y in range(side) for x in range(side) if im.getpixel((x, y))[0] > 150 and im.getpixel((x, y))[1] < 100]
        xs, ys = [x for x, _ in red], [y for _, y in red]
        width, height = max(xs) - min(xs), max(ys) - min(ys)
        self.assertAlmostEqual(width / height, 4 / 3, delta=0.08, msg=(width, height))

    def test_a_blank_a_full_or_an_unreadable_symbol_leaves_the_name_alone(self):
        for name, raw in (('blank', SA._png_of(png('white', (300, 300)))), ('a block', SA._png_of(png('black', (300, 300)))), ('junk', b'not a picture')):
            with self.subTest(name):
                logo, why = SA.header_symbol(raw)
                self.assertIsNone(logo)
                self.assertTrue(why)


# ---- the header logo: the real install, the plan and the page ------------------------------------------------------------------
class TheHeaderLogoOnTheOwnersSite(unittest.TestCase):
    def test_the_paid_symbol_is_placed_in_the_header_slot_and_the_name_stays_text(self):
        t, eng = Transport(), engine()
        install(eng, lambda: make_provider(t))
        rep = eng.core.site_art
        self.assertEqual(rep['header_logo']['used'], True)
        self.assertEqual(len(t.bodies), 3)                                            # hero, symbol, share: no extra request for the header logo
        logo = [i for i in eng.core.generated_images if i.purpose == SA.HEADER_SYMBOL_PURPOSE]
        self.assertEqual(len(logo), 1)
        self.assertEqual((logo[0].alt, logo[0].mime, logo[0].width == logo[0].height), ('', 'image/png', True))
        self.assertEqual(rep['header_logo']['marker'], logo[0].marker)
        slots = a4.plan((), eng.core.generated_images)
        self.assertEqual({s['marker']: s['place'] for s in slots}[logo[0].marker], 'icon')
        placed, problems = Fx._images(slots, eng.core.generated_images)
        self.assertFalse(problems)
        sheet = fish_sheet()
        sheet.images['icon'] = placed['icon']
        ct = contract()
        html = R.render(fish_doc(), sheet, ct, expect_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES, order=ORDER,
                        windows=())[0]
        header = re.search(r'<header class="site-header.*?</header>', html, re.S).group(0)
        self.assertIn(f'src="{placed["icon"]["src"]}"', header)
        self.assertRegex(header, r'<img class="brand-logo"[^>]* alt="" aria-hidden="true"')
        self.assertRegex(header, r'<b>"?מלח ורשת"?</b>')                           # the name: text, beside the picture, never in it

    def test_a_symbol_that_fails_its_check_leaves_the_header_as_before_and_says_why(self):
        t, eng = Transport(), engine()
        with mock.patch.object(SA, 'header_symbol', lambda raw: (None, 'the symbol is 0% ink')):
            install(eng, lambda: make_provider(t))
        self.assertEqual(eng.core.site_art['header_logo'], {'used': False, 'reason': 'the symbol is 0% ink'})
        self.assertEqual([i for i in eng.core.generated_images if i.purpose == SA.HEADER_SYMBOL_PURPOSE], [])
        self.assertNotIn('icon', {s['place'] for s in a4.plan((), eng.core.generated_images)})

    def test_a_site_with_a_logo_already_gets_no_symbol_and_no_second_header_logo(self):
        from omni_prod.generated_images import GeneratedImage
        plan_icon = GeneratedImage(index=1, requirement_id='r-icon', purpose='brand logo icon', mime='image/png', width=320, height=320,
                                   sha256='0' * 64, alt='', data=png('white', (320, 320), mark=True))
        for name, eng, prompt in (('the plan made the icon', engine(generated_images=[plan_icon]), None),
                                  ('the customer uploaded a logo', engine(), 'logo: 148ai-asset://logo\n' + SA_PROMPT)):
            with self.subTest(name):
                t = Transport()
                install(eng, lambda: make_provider(t), **({'prompt': prompt} if prompt else {}))
                rep = eng.core.site_art
                self.assertEqual(len(t.bodies), len(rep['images']) - (1 if name == 'the plan made the icon' else 0))   # no symbol is asked for
                self.assertFalse([b for b in t.bodies if 'symbol' in str(b).lower() and 'logo' in str(b).lower()])
                self.assertNotIn('header_logo', rep)
                self.assertEqual([i for i in eng.core.generated_images if i.requirement_id == 'site-art-header-logo'], [])

    def test_another_account_gets_nothing(self):
        t, eng = Transport(), engine()
        install(eng, lambda: make_provider(t), user='usr_someone_else')
        self.assertEqual(t.bodies, [])
        self.assertEqual(eng.core.generated_images, [])


# ---- the menu as an accordion ----------------------------------------------------------------------------------------------------
def groups_of(html: str) -> list:
    return re.findall(r'<details class="price-group price-group--fold"( open)?><summary><h3>([^<]+)</h3></summary>', html)


class TheMenuAccordion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fold = fish_page(accordion=True)
        cls.flat = fish_page(accordion=False)

    def test_every_group_folds_and_only_the_first_is_open(self):
        self.assertEqual(groups_of(self.fold), [(' open' if n == 0 else '', g) for n, (g, _items) in enumerate(MENU_GROUPS)])

    def test_every_dish_and_every_price_stays_in_the_page(self):
        for page in (self.fold, self.flat):
            for name in DISHES:
                self.assertIn(f'<h4>{name}</h4>', page.replace('&#x27;', "'"))
            for _g, items in MENU_GROUPS:
                for _n, price in items:
                    self.assertIn(str(price), page)
        dishes = re.findall(r'<h4>', self.fold)
        self.assertEqual(len(dishes), len(re.findall(r'<h4>', self.flat)))

    def test_the_text_of_the_page_is_main_s_text_without_the_small_lines_that_repeat_a_title(self):
        # the orchestrator's review, 2026-12-25: "תפריט" stood twice, the small line and the title under it; on the owner's account a small line that
        # says the title again is left out, in every section; any other text is exactly main's
        from tests.test_site_content_render import visible
        repeats = re.findall(r'<p class="eyebrow">([^<]*)</p>\s*<h2[^>]*>\1</h2>', self.flat)
        self.assertEqual(len(repeats), 5, repeats)                                        # services, about, process, menu, contact
        flat = re.sub(r'<p class="eyebrow">([^<]*)</p>(\s*<h2[^>]*>\1</h2>)', r'\2', self.flat)
        self.assertEqual(visible(self.fold), visible(flat))
        self.assertIn('<p class="eyebrow">נמל יפו</p>', self.fold)                         # a small line that says something else stays
        self.assertNotRegex(self.fold, r'<p class="eyebrow">([^<]*)</p>\s*<h2[^>]*>\1</h2>')

    def test_a_price_list_of_one_group_is_not_folded(self):
        doc = fish_doc()
        doc['sections']['pricelist']['groups'] = doc['sections']['pricelist']['groups'][:1]
        ct = contract()
        html = R.render(doc, fish_sheet(), ct, expect_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES, order=ORDER, windows=(),
                        menu_accordion=True)[0]
        self.assertNotIn('price-group--fold', html)
        self.assertIn('<div class="price-group price-group--cards"><h3>ראשונות</h3>', html)     # still cards from 900 px (the review of #999)
        flat = R.render(doc, fish_sheet(), ct, expect_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES, order=ORDER, windows=())[0]
        self.assertIn('<div class="price-group"><h3>ראשונות</h3>', flat)                          # another account: main's markup
        self.assertNotIn('price-group--cards', flat)

    def test_a_small_line_is_the_title_again_only_when_its_words_are_the_title_s(self):
        same = (('תפריט', 'תפריט:'), ('Menu', 'menu'), ('« תפריט »', 'תפריט'), ('צרו קשר', 'צרו  קשר.'), ('Price list', 'Price-list'))
        other = (('התפריט', 'תפריט'), ('C++', 'C'), ('100%', '100'), ('מנות 50₪', 'מנות 50'), ('', ''), ('תפריט', 'תפריט ערב'))
        for a, b in same:
            with self.subTest(a=a, b=b):
                self.assertTrue(R._same_words(a, b))
        for a, b in other:
            with self.subTest(a=a, b=b):
                self.assertFalse(R._same_words(a, b))

    def test_it_needs_no_script(self):
        body = self.fold.split('id="pricelist"', 1)[1].split('</section>', 1)[0]
        self.assertNotIn('<script', body)
        self.assertNotIn('onclick', body)

    def test_without_the_flag_the_page_is_what_main_builds(self):
        ct = contract()
        args = dict(expect_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES, order=ORDER, windows=())
        sheet = fish_sheet()
        self.assertEqual(R.render(fish_doc(), sheet, ct, **args)[0], self.flat)
        self.assertNotIn('price-group--fold', self.flat)
        self.assertNotIn('menu_accordion', R.to_library(fish_doc(), sheet, direction='warm', year='2026', outline_titles=TITLES, order=ORDER))

    def test_every_render_path_of_a_build_folds_the_menu(self):
        # review of 2026-12-25: the one page of render_site, its landing fall-back, its pages of a restaurant site, and the agents' own render call
        import types
        ct = contract()
        kw = dict(expect_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES, order=ORDER, windows=())
        for kind in (None, 'landing', 'restaurant'):
            with self.subTest(kind=kind):
                on = R.render_site(fish_doc(), fish_sheet(), ct, site_kind=kind, menu_accordion=True, **kw)
                off = R.render_site(fish_doc(), fish_sheet(), ct, site_kind=kind, **kw)
                pages_on = [on.html, *dict(on.pages or {}).values()]
                pages_off = [off.html, *dict(off.pages or {}).values()]
                self.assertTrue(any(groups_of(h) for h in pages_on), kind)
                self.assertFalse(any('price-group--fold' in h for h in pages_off), kind)
                if kind == 'restaurant':
                    self.assertGreater(len(on.pages or {}), 1)
        route = types.SimpleNamespace(contract=ct, contract_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES, order=ORDER,
                                      windows=(), domain=None, placement=None, hero_art=None, motion_pack=False, site_kind=None, menu_accordion=True,
                                      palette_category='restaurants')
        self.assertTrue(groups_of(A._render_site(fish_doc(), fish_sheet(), route).html))
        route.menu_accordion = False
        self.assertFalse(groups_of(A._render_site(fish_doc(), fish_sheet(), route).html))

    def test_a_salon_s_price_list_stays_open_and_its_repeated_small_lines_still_go(self):
        # the orchestrator, 2026-12-25: folding is for a food business only (site_art.menu_folds); the repeated small line goes for every owner business
        import types
        ct = contract()
        for category, folds in (('hair_salons', False), ('lawyers', False), (None, False), ('restaurants', True), ('cafes', True)):
            with self.subTest(category=category):
                route = types.SimpleNamespace(contract=ct, contract_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES,
                                              order=ORDER, windows=(), domain=None, placement=None, hero_art=None, motion_pack=False, site_kind=None,
                                              menu_accordion=True, palette_category=category)
                html = A._render_site(fish_doc(), fish_sheet(), route).html
                self.assertEqual(bool(groups_of(html)), folds)
                self.assertEqual('price-group--cards' in html or 'price-group--fold' in html, folds)
                self.assertNotRegex(html, r'<p class="eyebrow">([^<]*)</p>\s*<h2[^>]*>\1</h2>')     # the small lines that repeat a title: gone
                self.assertEqual(len(re.findall(r'<h4>', html)), len(re.findall(r'<h4>', self.flat)))
        self.assertEqual(A._pack(types.SimpleNamespace(menu_accordion=True, palette_category='hair_salons')), {'menu_accordion': True, 'menu_fold': False})
        self.assertEqual(A._pack(types.SimpleNamespace(menu_accordion=True, palette_category='restaurants')), {'menu_accordion': True})

    def test_a_quoted_name_keeps_main_s_layout_and_shows_without_its_quotes(self):
        # the review of #999 (N3): the layout is seeded by the name; main read the name with its quotes, so a rebuild must not reshuffle the page
        from omni_prod import section_library as L
        sheet = fish_sheet()
        self.assertEqual((sheet.name, sheet.name_as_typed), ('מלח ורשת', '"מלח ורשת"'))
        for accordion in (False, True):
            with self.subTest(accordion=accordion):
                c = R.to_library(fish_doc(), sheet, direction='warm', year='2026', outline_titles=TITLES, order=ORDER, menu_accordion=accordion)
                self.assertEqual(c['name'], 'מלח ורשת')
                self.assertEqual(L.layout_for(c), L.layout_for({'name': '"מלח ורשת"', 'direction': 'warm'}))     # main's seed: the name as main read it
                self.assertNotEqual(L.layout_for(c), L.layout_for({'name': 'מלח ורשת', 'direction': 'warm'}))   # (the two seeds differ for this name)
        plain = Fx.fact_sheet(FISH.replace('"מלח ורשת"', 'מלח ורשת'))
        self.assertEqual((plain.name, plain.name_as_typed), ('מלח ורשת', 'מלח ורשת'))
        self.assertNotIn('layout_seed', R.to_library(fish_doc(), plain, direction='warm', year='2026', outline_titles=TITLES, order=ORDER))

    def test_with_the_motion_pack_the_folded_groups_still_stagger(self):
        ct = contract()
        kw = dict(expect_fp=ct['fingerprint'], direction='warm', year='2026', outline_titles=TITLES, order=ORDER, windows=())
        for accordion in (False, True):
            with self.subTest(accordion=accordion):
                html = R.render(fish_doc(), fish_sheet(), ct, motion_pack=True, menu_accordion=accordion, **kw)[0]
                self.assertIn('<section data-stagger class="section" id="pricelist"', html)

    def test_the_build_evidence_says_the_menu_was_folded(self):
        from omni_prod.site_content import Route
        r = Route('section_library', 'x')
        self.assertNotIn('menu_accordion', r.to_dict())
        r.menu_accordion = True
        self.assertIs(r.to_dict()['menu_accordion'], True)
        self.assertIs(r.to_dict()['menu_fold'], False)              # no palette category: not a food business, the menu stays open
        r.palette_category = 'restaurants'
        self.assertNotIn('menu_fold', r.to_dict())

    def test_it_passes_every_worker_gate(self):
        from omni_prod.skill_units.gate import WORKER_GATES, check as gate_check
        flat_failed = {g for g in WORKER_GATES if gate_check(g, {R.PAGE: self.flat})['status'] != 'pass'}
        failed = {g: gate_check(g, {R.PAGE: self.fold})['failures'] for g in WORKER_GATES}
        failed = {g: f for g, f in failed.items() if f and g not in flat_failed}
        self.assertEqual(failed, {})


class TheRouteDecidesByAccount(unittest.TestCase):
    def test_the_route_asks_for_the_accordion_only_when_the_owners_flag_set_it(self):
        from omni_prod.site_content import Route
        r = Route('section_library', 'x')
        r.palette_category = 'restaurants'
        self.assertEqual(A._pack(r), {})
        r.menu_accordion = True
        self.assertEqual(A._pack(r), {'menu_accordion': True})
        r.palette_category = 'hair_salons'
        self.assertEqual(A._pack(r), {'menu_accordion': True, 'menu_fold': False})     # the small lines go, the price list stays open
        r.palette_category = 'restaurants'
        r.menu_accordion = 'yes'
        self.assertEqual(A._pack(r), {})

    def test_every_food_category_is_a_catalogue_category_and_a_restaurant_brief_takes_one(self):
        # the review of #999: a misspelt name ('restaurant') would never match and would never raise
        from omni_prod import vertical_palettes as VP
        self.assertLessEqual(set(SA.FOOD_CATEGORIES), set(VP.load()['categories']))
        self.assertEqual(len(set(SA.FOOD_CATEGORIES)), len(SA.FOOD_CATEGORIES))
        self.assertEqual(VP.identify('אתר למסעדה של דגים בנמל יפו')['palette_category'], 'restaurants')   # ("מסעדת דגים" is #1006's)
        self.assertIn('restaurants', SA.FOOD_CATEGORIES)
        self.assertNotIn(VP.identify(PROMPT_LAW)['palette_category'], SA.FOOD_CATEGORIES)

    def test_the_content_engine_says_dishes_first_only_for_a_food_palette_category(self):
        # the real content route (tests/test_site_content_agents.routed) on the law-firm production row: its palette category is 'lawyers'
        from tests.test_site_content_agents import routed
        from tests.test_site_content_engine import ScriptedGateway
        for food, expect in ((SA.FOOD_CATEGORIES, False), (SA.FOOD_CATEGORIES + ('lawyers',), True)):
            with self.subTest(expect=expect), mock.patch.object(SA, 'FOOD_CATEGORIES', food):
                calls = []
                engine = routed(ScriptedGateway())
                engine.generator.core.site_item_art = lambda doc, sheet, **kw: calls.append(kw)
                engine.generator.generate(engine.architect.create_spec(PROMPT_LAW))
                self.assertEqual(calls[:1], [{'dishes_first': expect}])

    def test_the_owner_with_the_flag_and_no_one_else(self):
        from tests.test_site_motion import install_for
        for user, flag, expect in ((OWNER, 'owner', True), (OWNER, 'off', False), ('usr_customer', 'owner', False)):
            with self.subTest(user=user, flag=flag):
                self.assertIs(install_for(user, OMNI_SITE_ART=flag).menu_accordion, expect)

    def test_a_bad_value_fails_the_owners_install_and_not_a_customers(self):
        from tests.test_site_motion import install_for
        with self.assertRaises(ValueError):
            install_for(OWNER, OMNI_SITE_ART='typo')
        self.assertIs(install_for('usr_customer', OMNI_SITE_ART='typo').menu_accordion, False)


# ---- a real Chromium: 390 and 320 px, right-to-left and left-to-right -----------------------------------------------------------
def chromium():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    path = os.environ.get('OMNI_CHROMIUM') or ('/opt/pw-browsers/chromium' if os.path.exists('/opt/pw-browsers/chromium') else None)
    return sync_playwright, path          # None: Playwright's own Chromium (`playwright install` on a CI runner)


def ltr(html: str) -> str:
    return html.replace('lang="he" dir="rtl"', 'lang="en" dir="ltr"', 1)


def served(html: str, tmp: str) -> str:
    """The page as the site serves it: index.html beside the vendored files it names (menu.js, menu.css, the motion scripts), opened by file URL."""
    from pathlib import Path
    from omni_prod.section_library import open_resources as OR
    root = Path(tmp)
    files = {'public/index.html': html, **OR.site_files(html)}
    for path, text in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')
    return (root / 'public' / 'index.html').as_uri()


LANDING = """() => { const h = document.querySelector('.site-header').getBoundingClientRect(), t = document.querySelector('#pricelist h2').getBoundingClientRect();
  const m = document.querySelector('details.menu'), s = document.getElementById('pricelist').getBoundingClientRect();
  return {header_top: h.top, header_bottom: h.bottom, title_top: t.top, title_bottom: t.bottom, section_top: s.top, vh: innerHeight,
          menu_open: !!(m && m.open)}; }"""


MEASURE = """() => {
  const groups = [...document.querySelectorAll('.price-group--fold')].map(d => ({
    open: d.open,
    shown: [...d.querySelectorAll('h4')].filter(h => h.checkVisibility() && h.getBoundingClientRect().height > 0).length,   // a closed group's rows keep a box: checkVisibility says they are not drawn
    all: d.querySelectorAll('h4').length,
    summary: d.querySelector('summary').getBoundingClientRect().height,
    chevron: (s => [s.borderRightStyle, s.borderBottomStyle, s.borderLeftStyle, s.borderTopStyle].join(' '))(getComputedStyle(d.querySelector('summary'), '::after')) }));
  const logo = document.querySelector('.site-header .brand-logo'), name = document.querySelector('.site-header .brand b');
  const lb = logo && logo.getBoundingClientRect(), nb = name.getBoundingClientRect();
  return { groups, overflow: document.documentElement.scrollWidth - innerWidth,
           logo: logo && { w: lb.width, h: lb.height, left: lb.left, right: lb.right, complete: logo.complete && logo.naturalWidth > 0 },
           name: { w: nb.width, h: nb.height, left: nb.left, right: nb.right, text: name.textContent, vw: innerWidth } };
}"""


@unittest.skipIf(os.environ.get('OMNI_M4_ACCEPTANCE_W_NESTED') == '1', 'real browser: run once in the main suite')
@unittest.skipIf(os.environ.get('OMNI_TESTS_NO_BROWSER') == '1', 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1 (a control outside the browser job)')
class TheRestaurantInARealBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        got = chromium()
        if got is None:
            raise unittest.SkipTest('NOT_RUN: no Python Playwright')
        sync_playwright, path = got
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch(**({'executable_path': path} if path else {}))
        logo, _ = SA.header_symbol(a_symbol())
        cls.logo = logo
        cls.rtl = fish_page(accordion=True, logo=logo, dish_pictures=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls._pw.stop()

    def open(self, html, width, *, js=True, height=844):
        ctx = self.browser.new_context(viewport={'width': width, 'height': height}, java_script_enabled=js)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.set_content(html, wait_until='load')
        return page

    def test_at_390_and_320_in_rtl_and_ltr_the_first_group_is_open_the_rest_fold_and_open_on_a_tap(self):
        for direction, html in (('rtl', self.rtl), ('ltr', ltr(self.rtl))):
            for width in (390, 320):
                with self.subTest(direction=direction, width=width):
                    page = self.open(html, width)
                    m = page.evaluate(MEASURE)
                    self.assertLessEqual(m['overflow'], 0, m)
                    self.assertEqual([g['open'] for g in m['groups']], [True] + [False] * (len(MENU_GROUPS) - 1))
                    self.assertEqual(m['groups'][0]['shown'], m['groups'][0]['all'])
                    self.assertTrue(all(g['shown'] == 0 for g in m['groups'][1:]), m['groups'])
                    self.assertTrue(all(g['summary'] >= 44 for g in m['groups']), m['groups'])       # a tap target of at least 44 px
                    # the chevron is drawn by the right and bottom borders whatever the page's direction: it points down when closed, up when open
                    self.assertEqual({g['chevron'] for g in m['groups']}, {'solid solid none none'}, m['groups'])
                    page.locator('.price-group--fold summary').nth(1).click()
                    m2 = page.evaluate(MEASURE)
                    self.assertTrue(m2['groups'][1]['open'])
                    self.assertEqual(m2['groups'][1]['shown'], m2['groups'][1]['all'])

    def test_a_menu_link_lands_with_the_section_title_below_the_header_at_390_and_1280(self):
        # the orchestrator's review of the screenshots: the sticky header seemed to cover "תפריט". The page reserves the header's height
        # (library.css scroll-padding-block-start); the cut title was the element screenshot's own scroll. This is the visitor's path: the link.
        # NOT covered here, found on 2026-12-25 and reported apart (main's vendor/motion.js, every account): with the motion scripts on, the
        # FIRST link click before any scroll stops after 2 px (arm() calls ScrollTrigger.refresh() on the first scroll event, which cancels the
        # smooth scroll). So the link is walked with reduced motion (the scripts off) and with motion on after the visitor scrolled once.
        import tempfile
        for width, height, motion in ((390, 844, False), (1280, 800, False), (390, 844, True), (1280, 800, True)):
            with self.subTest(width=width, motion=motion), tempfile.TemporaryDirectory() as tmp:
                ctx = self.browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='no-preference' if motion else 'reduce')
                self.addCleanup(ctx.close)
                page = ctx.new_page()
                page.goto(served(self.rtl, tmp), wait_until='load')
                before = page.evaluate(LANDING)
                self.assertEqual(before['header_top'], 0)                                     # no band above the header
                if motion:
                    page.mouse.wheel(0, 300)
                    page.wait_for_timeout(800)
                    page.evaluate('scrollTo(0, 0)')
                    page.wait_for_timeout(800)
                if width < 900:
                    page.locator('details.menu > summary').click()
                    page.wait_for_timeout(400)
                    page.locator('#site-menu a[href="#pricelist"]').click()
                else:
                    page.locator('.site-header .nav a[href="#pricelist"]').click()
                last = None
                for _ in range(40):                                                           # the smooth scroll ends: two reads 150 ms apart agree
                    page.wait_for_timeout(150)
                    m = page.evaluate(LANDING)
                    if last is not None and page.evaluate('scrollY') > 0 and abs(m['title_top'] - last) < 0.5:
                        break
                    last = m['title_top']
                self.assertFalse(m['menu_open'], m)                                           # the drawer closed on the link
                self.assertGreaterEqual(m['title_top'], m['header_bottom'], m)                # the title is not under the header
                if not motion:      # with motion the section is still moved by the reveal (y 24 px), its title is clear all the same
                    self.assertGreaterEqual(m['section_top'], m['header_bottom'] - 1, m)      # the section itself starts below the header (scroll-padding)
                self.assertLessEqual(m['title_bottom'], m['vh'] / 2, m)                       # and it is at the top of the screen, where the link went

    def test_from_900_px_the_dishes_are_cards_two_a_row_and_three_from_1180_px_with_the_price_beside_the_name(self):
        # the orchestrator's review of the 1280 px screenshot: one narrow row per dish left ~700 px between a dish and its price
        CARDS = """() => [...document.querySelector('.price-group--fold[open]').querySelectorAll(':scope > .items > li')].map(li => {
          const r = li.getBoundingClientRect(), n = li.querySelector('h4').getBoundingClientRect(), p = li.querySelector('.price').getBoundingClientRect();
          const f = li.querySelector('.item-img'); const fr = f && f.getBoundingClientRect();
          return {left: Math.round(r.left), top: Math.round(r.top), width: r.width, gap: Math.max(n.left - p.right, p.left - n.right),
                  picture: fr ? fr.width : 0}; })"""
        SMALL = """async () => { for (const img of document.querySelectorAll('.item-img img')) {
          img.removeAttribute('loading'); img.src = 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="16" height="12"/>'; await img.decode(); } }"""
        for width, columns in ((1280, 3), (1180, 3), (1100, 2), (900, 2), (390, 1), (320, 1)):
            for direction, html in (('rtl', self.rtl), ('ltr', ltr(self.rtl))):
                with self.subTest(width=width, direction=direction):
                    page = self.open(html, width)
                    cards = page.evaluate(CARDS)
                    self.assertEqual(len({c['left'] for c in cards}), columns, cards)
                    self.assertLessEqual(page.evaluate(MEASURE)['overflow'], 0)
                    if columns > 1:
                        self.assertTrue(all(c['gap'] <= 48 for c in cards), cards)              # the price right after the name
                        self.assertTrue(all(c['picture'] >= 0.9 * c['width'] for c in cards), cards)   # the picture across the card
                        # the same with a picture narrower than the card: how large the file is, or whether it has loaded yet, must not decide its width
                        page.evaluate(SMALL)
                        small = page.evaluate(CARDS)
                        self.assertTrue(all(c['picture'] >= 0.9 * c['width'] for c in small), small)

    def test_a_menu_of_one_group_on_the_owner_s_account_is_cards_too(self):
        # the review of #999: one group is not folded, and its full-width rows left the price at the far end of the screen
        doc = fish_doc()
        doc['sections']['pricelist']['groups'] = doc['sections']['pricelist']['groups'][:1]
        ct = contract()
        html = R.render(doc, fish_sheet(logo=self.logo, dish_pictures=True), ct, expect_fp=ct['fingerprint'], direction='warm', year='2026',
                        outline_titles=TITLES, order=ORDER, windows=(), menu_accordion=True)[0]
        CARDS = """() => [...document.querySelectorAll('.price-group--cards > .items > li')].map(li => {
          const r = li.getBoundingClientRect(), n = li.querySelector('h4').getBoundingClientRect(), p = li.querySelector('.price').getBoundingClientRect();
          return {left: Math.round(r.left), gap: Math.max(n.left - p.right, p.left - n.right)}; })"""
        for width, columns in ((1280, 3), (900, 2), (390, 1)):
            for direction, page_html in (('rtl', html), ('ltr', ltr(html))):
                with self.subTest(width=width, direction=direction):
                    cards = self.open(page_html, width).evaluate(CARDS)
                    self.assertGreater(len(cards), 1)
                    self.assertEqual(len({c['left'] for c in cards}), min(columns, len(cards)), cards)
                    if columns > 1:
                        self.assertTrue(all(c['gap'] <= 48 for c in cards), cards)

    def test_with_no_script_the_menu_still_folds_and_opens(self):
        page = self.open(self.rtl, 390, js=False)
        m = page.evaluate(MEASURE)
        self.assertEqual([g['open'] for g in m['groups']], [True] + [False] * (len(MENU_GROUPS) - 1))
        page.locator('.price-group--fold summary').nth(2).click()
        self.assertTrue(page.evaluate(MEASURE)['groups'][2]['open'])

    def test_print_shows_every_dish(self):
        page = self.open(self.rtl, 390)
        page.emulate_media(media='print')
        m = page.evaluate(MEASURE)
        self.assertEqual([g['shown'] for g in m['groups']], [g['all'] for g in m['groups']])

    def test_the_header_logo_is_drawn_beside_the_name_and_both_fit_at_390_and_320(self):
        for direction, html in (('rtl', self.rtl), ('ltr', ltr(self.rtl))):
            for width in (390, 320):
                with self.subTest(direction=direction, width=width):
                    m = self.open(html, width).evaluate(MEASURE)
                    logo, name = m['logo'], m['name']
                    self.assertTrue(logo and logo['complete'], m)
                    self.assertGreaterEqual(logo['h'], 32)
                    self.assertIn('מלח ורשת', name['text'])
                    self.assertGreater(name['w'], 0)
                    self.assertTrue(logo['right'] <= name['left'] + 1 or name['right'] <= logo['left'] + 1, m)   # beside it, never on it
                    self.assertTrue(0 <= min(logo['left'], name['left']) and max(logo['right'], name['right']) <= name['vw'], m)

    def test_the_flow_gate_finds_nothing_new_on_the_folded_menu(self):
        """The click-through gate (click_flow, the real probe in a real sandbox request) walks the folded page and the flat one: the group
        headings it may press add no finding."""
        from unittest import mock as _mock
        from omni_prod import click_flow as CF
        from tests.test_click_flow import BRIEF, CRITERIA, HAVE_BROWSER, product, walk
        if not HAVE_BROWSER:
            self.skipTest('NOT_RUN: no Chromium for the click-through probe')
        views = {'phone': (390, 844, True), 'narrow': (320, 640, True)}
        found = {}
        for name, accordion in (('flat', False), ('fold', True)):
            with _mock.patch.object(CF, 'VIEWPORTS', views):
                gate = walk(product(fish_page(accordion=accordion)), 'warn', brief=BRIEF, criteria=CRITERIA)[0]
            found[name] = {(f['code'], f.get('where')) for f in gate.last_check['findings']}
        self.assertLessEqual(found['fold'], found['flat'], found)

    def test_the_logo_reads_on_a_light_and_on_a_dark_header(self):
        for ground, rgb in (('light', (255, 255, 255)), ('dark', (17, 24, 39))):
            with self.subTest(ground):
                page = self.open(self.rtl, 390)
                page.add_style_tag(content=f'.site-header {{ background: rgb{rgb} !important; }}')
                shot = page.locator('.site-header .brand-logo').screenshot()
                im = Image.open(io.BytesIO(shot)).convert('RGB')
                px = list(im.getdata())
                differs = sum(1 for p in px if sum(abs(a - b) for a, b in zip(p, rgb)) > 120) / len(px)
                self.assertGreater(differs, 0.05, ground)                   # the mark (and on a dark header its tile) stands out from the header


if __name__ == '__main__':
    unittest.main()
