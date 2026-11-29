"""The catalog of any business (owner order 2026-11-29): a menu, products, services, listings -- categories, items, prices
only as the customer wrote them, options, tags -- as a section on the home page plus a static page per category.

Everything runs on the real path: the customer's brief -> site_content.decide -> the fact sheet -> the content generator
(a scripted model answer, the platform's own validation, render and gates) -> the repository the route writes -> the
fixed server and the fixed tests of that repository, run for real. Four kinds of business (a cafe's menu, an electrical
shop's products with variants, a salon's services with durations, rental listings with English and Arabic names) and
a category of 30 items."""
import html as _html
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests import catalog_fixtures as F
from tests import catalog_harness as H
from tests.test_site_content_agents import routed
from tests.test_site_content_engine import ScriptedGateway

from omni_prod import site_content as SC
from omni_prod.section_library import catalog_pages as CP
from omni_prod.site_content import agents as A
from omni_prod.site_content import catalog as CT
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import render as R

ROOT = Path(__file__).resolve().parent.parent


def parse(text: str) -> CT.Result:
    return CT.parse(text)


def visible(doc: str) -> str:
    doc = re.sub(r'(?s)<(script|style)\b.*?</\1>', ' ', doc)
    return ' '.join(_html.unescape(re.sub(r'<[^>]+>', ' ', doc)).split())


def category(result: CT.Result, title: str) -> CT.Category:
    return next(c for c in result.catalog.categories if c.title == title)


class OneShape(unittest.TestCase):
    """What is read from the customer's text, for four trades."""

    def test_the_owners_example_a_cafe_menu_with_pasta_options(self):
        r = parse(F.CAFE)
        self.assertEqual(r.problems, [])
        self.assertEqual((r.catalog.label, r.catalog.dir), ('תפריט', 'menu'))
        self.assertEqual([c.title for c in r.catalog.categories], ['ארוחות בוקר', 'מאפים', 'כריכים', 'פסטות', 'פיצות'])
        pasta = category(r, 'פסטות')
        self.assertEqual([(i.name, i.price) for i in pasta.items], [('אליו אוליו', '58 ₪'), ('רוזה', '58 ₪')])
        for item in pasta.items:               # "(פנה/פטוצ'יני לבחירה)" at the end of the line is the line's choice
            self.assertEqual([(g.label, [c.text for c in g.choices]) for g in item.options], [('לבחירה', ['פנה', "פטוצ'יני"])])
        self.assertEqual(category(r, 'כריכים').items[0].tags, ('טבעוני',))
        self.assertEqual(category(r, 'ארוחות בוקר').items[0].desc, 'ביצים ברוטב עגבניות')

    def test_a_shop_with_variants_extra_costs_ranges_and_sold_out(self):
        r = parse(F.SHOP)
        self.assertEqual((r.catalog.label, r.catalog.dir), ('קטלוג', 'catalog'))
        light = {i.name: i for i in category(r, 'תאורה').items}
        self.assertEqual(light['זרקור חוץ'].price, '120–180 ₪')                       # a range, as written
        self.assertEqual([c.text for c in light['פס לד'].options[0].choices], ['לבן', 'חם'])
        cables = {i.name: i for i in category(r, 'כבלים ומטענים').items}
        self.assertEqual([(c.text, c.extra) for c in cables['כבל USB-C'].options[0].choices],
                         [('1 מטר', None), ('2 מטר', '+10 ₪')])                      # an option with its own extra cost
        self.assertTrue(cables['מטען מהיר'].sold_out)
        self.assertEqual({i.name: i.price for i in category(r, 'מפסקים ושקעים').items}['ממסר חכם'], 'מ-95 ₪')

    def test_a_salon_with_durations_and_items_without_a_price(self):
        r = parse(F.SALON)
        self.assertEqual(r.catalog.label, 'מחירון')
        hair = {i.name: i for i in category(r, 'תספורת').items}
        self.assertEqual((hair['תספורת נשים'].price, hair['תספורת נשים'].meta), ('120 ₪', ('45 דקות',)))
        treatments = category(r, 'טיפולים').items
        self.assertEqual([(i.name, i.price, i.variants) for i in treatments],
                         [('החלקה', None, ()), ('קרטין', None, ()), ('מסכה', None, ())])      # never a guessed price

    def test_listings_with_english_and_arabic_names_and_thousands(self):
        r = parse(F.RENTAL)
        flats = {i.name: i for i in category(r, 'דירות').items}
        self.assertEqual(flats['פנטהאוז Sea View'].price, '12,000 ₪')
        self.assertEqual(flats['شقة 4 غرف'].price, '7,000 ₪')
        self.assertEqual(flats['דירת 3 חדרים בהרצליה'].price, '6,500 ₪')
        self.assertEqual(category(r, 'משרדים').items[1].tags, ('בקרוב',))

    def test_a_block_catalog_one_item_per_line(self):
        r = parse('קטלוג:\nספרים:\n- רומן 40 ₪\n- שירה 35 ₪ (חדש)\n\nמשחקים:\n• לוח 120 ₪\n')
        self.assertEqual([(c.title, [(i.name, i.price) for i in c.items]) for c in r.catalog.categories],
                         [('ספרים', [('רומן', '40 ₪'), ('שירה', '35 ₪')]), ('משחקים', [('לוח', '120 ₪')])])

    def test_what_is_not_a_catalog_is_not_one(self):
        self.assertIsNone(parse('טלפון: 050-1234567\nכתובת: הרצל 5, חיפה\nשעות: א׳–ה׳ 08:00–19:00').catalog)
        self.assertIsNone(parse('שפות: עברית, אנגלית, ערבית\nצבעים: אדום, כחול').catalog)         # no sign of a catalog
        self.assertIsNone(parse('פסטות: אליו אוליו 58 ₪, רוזה 58 ₪').catalog)                      # one category
        self.assertIsNone(parse(F.CAFE.split('תפריט:')[0]).catalog)
        self.assertIsNone(parse('1. פתיח: ברוכים הבאים\n2. שאלות נפוצות: כמה עולה ייעוץ (250 ₪), איפה אתם\n').catalog)

    def test_brief_lines_of_148ai_are_not_read(self):
        r = parse(F.CAFE)
        self.assertNotIn('Screens', [c.title for c in r.catalog.categories])
        r = parse('Screens: Home, Menu, Contact\nAudience: a, b, c\nתפריט:\nפסטות: א 5 ₪, ב 6 ₪\nפיצות: ג 7 ₪')
        self.assertEqual([c.title for c in r.catalog.categories], ['פסטות', 'פיצות'])


class EdgeCases(unittest.TestCase):
    def test_duplicate_category_names_are_one_category_and_slug_collisions_get_a_number(self):
        r = parse('תפריט:\nפסטות: א 5 ₪, ב 6 ₪\nפיצות: ג 7 ₪\nפסטות: ב 6 ₪, ד 8 ₪')
        self.assertEqual([(c.title, [i.name for i in c.items]) for c in r.catalog.categories],
                         [('פסטות', ['א', 'ב', 'ד']), ('פיצות', ['ג'])])
        # two different titles of the same slug: the second takes a suffix
        r = parse('קטלוג:\nPasta: א 5 ₪, ב 6 ₪\npasta: ג 7 ₪\nPASTA!: ד 8 ₪, ה 9 ₪')
        slugs = [c.slug for c in r.catalog.categories]
        self.assertEqual(len(slugs), len(set(slugs)))

    def test_slugs_are_ascii_and_safe_whatever_the_title(self):
        titles = ['פסטות', 'ארוחות בוקר', 'כבלים ומטענים', 'قهوة', 'Sea View & Spa', '../../etc/passwd', '<script>', 'a' * 30,
                  'שירותי "פרימיום"', 'index']
        for t in titles:
            self.assertRegex(CT.slug_for(t), r'^[a-z0-9]+(?:-[a-z0-9]+)*$', t)
        self.assertEqual((CT.slug_for('פסטות'), CT.slug_for('ארוחות בוקר')), ('pasta', 'breakfast'))
        self.assertEqual(CT.slug_for('כבלים ומטענים'), CT.slug_for('כבלים ומטענים'))             # stable
        r = parse('קטלוג:\nindex: א 5 ₪, ב 6 ₪\nפסטות: ג 7 ₪')
        self.assertNotIn('index', [c.slug for c in r.catalog.categories])                          # the catalog's own page

    def test_one_item_and_fifty_items_in_a_category(self):
        r = parse('קטלוג:\nבודד: יחיד 10 ₪\nגדול: ' + ', '.join(f'פריט{n} {n + 1} ₪' for n in range(50)))
        big = category(r, 'גדול')
        self.assertEqual(len(big.items), 50)
        pages = big.pages()
        self.assertEqual([f for f, _ in pages], [f'{big.slug}.html', f'{big.slug}-2.html', f'{big.slug}-3.html'])
        self.assertEqual([len(items) for _, items in pages], [24, 24, 2])
        self.assertEqual(len(category(r, 'בודד').pages()), 1)

    def test_a_name_longer_than_a_heading_is_a_named_problem_never_cut(self):
        long = 'ש' * (CT.NAME_MAX + 1)
        r = parse(f'תפריט:\nפסטות: {long} 5 ₪, ב 6 ₪\nפיצות: ג 7 ₪, ד 8 ₪')
        self.assertTrue(any(p.startswith('item_name_longer_than_a_heading') for p in r.problems), r.problems)
        r = parse(f'תפריט:\n{"ת" * 45}: א 5 ₪, ב 6 ₪\nפיצות: ג 7 ₪, ד 8 ₪')
        self.assertTrue(any(p.startswith('category_title_longer_than_a_heading') for p in r.problems), r.problems)

    def test_a_catalog_the_pages_cannot_show_leaves_the_route_by_name(self):
        text = F.CAFE.replace('פסטות: אליו', 'ת' * 45 + ': אליו')
        self.assertTrue(any('category_title_longer' in p for p in parse(Fx.customer_text(text)).problems))
        r = H.route_for(text)
        self.assertEqual(r.route, 'legacy')
        self.assertTrue(r.reason.startswith('catalog: category_title_longer_than_a_heading'), r.reason)

    def test_extra_cost_range_from_price_and_sold_out_are_kept_as_written(self):
        item = CT.read_item('ג׳ינס מ-120 ₪ (S/M/L +15 ₪) (אזל)')
        self.assertEqual((item.price, item.sold_out), ('מ-120 ₪', True))
        self.assertEqual([(c.text, c.extra) for c in item.options[0].choices], [('S', None), ('M', None), ('L', '+15 ₪')])
        self.assertEqual(CT.read_item('כרטיס 120–180 ₪').price, '120–180 ₪')

    def test_an_item_with_no_price_shows_none_and_a_description_with_commas_stays_one_item(self):
        r = parse('תפריט:\nסלטים: ירוק – חסה, עגבניה, מלפפון, פירות 30 ₪\nמרקים: עדשים 25 ₪, פטריות')
        items = category(r, 'סלטים').items
        self.assertEqual([(i.name, i.desc, i.price) for i in items], [('ירוק', 'חסה, עגבניה, מלפפון', None), ('פירות', None, '30 ₪')])
        self.assertIsNone(category(r, 'מרקים').items[1].price)

    def test_empty_categories_are_never_a_page(self):
        r = parse('תפריט:\nריק:\n\nפסטות: א 5 ₪, ב 6 ₪\nפיצות: ג 7 ₪')
        self.assertEqual([c.title for c in r.catalog.categories], ['פסטות', 'פיצות'])

    def test_tags_come_only_from_the_closed_vocabulary(self):
        item = CT.read_item('פיתה 10 ₪ (טבעוני, חריף)')
        self.assertEqual(item.tags, ('טבעוני', 'חריף'))                  # every option is a tag word
        item = CT.read_item('פיתה 10 ₪ (טבעוני, חריף, בלי בצל)')
        self.assertEqual(item.tags, ())                                  # one is not: a choice, kept as written
        self.assertEqual([c.text for c in item.options[0].choices], ['טבעוני', 'חריף', 'בלי בצל'])


class TheRoute(unittest.TestCase):
    def test_a_catalog_takes_the_new_route_even_when_the_customer_asked_for_separate_pages(self):
        for name, prompt in F.ALL.items():
            r = H.route_for(prompt)
            self.assertEqual((r.route, r.reason), ('section_library', 'all preconditions hold'), name)

    def test_the_other_beyond_one_page_kinds_stay_on_the_old_path_and_are_named(self):
        r = H.route_for(F.CAFE.replace('כל קטגוריה בעמוד נפרד.', 'ליד כל מנה תשים תמונה של המנה.'))
        self.assertEqual(r.route, 'legacy')
        self.assertTrue(r.reason.startswith('beyond_one_page: picture_per_item'), r.reason)
        r = H.route_for(F.CAFE.replace('כל קטגוריה בעמוד נפרד.', 'אני אוכל אחר כך להעלות עוד מוצרים.'))
        self.assertTrue(r.reason.startswith('beyond_one_page: owner_edits_later'), r.reason)

    def test_separate_pages_without_a_catalog_stay_on_the_old_path(self):
        text = F.CAFE.split('תפריט:')[0] + 'עמוד נפרד לכל קטגוריה.'
        r = H.route_for(F.prompt(text))
        self.assertTrue(r.reason.startswith('beyond_one_page: separate_pages'), r.reason)

    def test_the_flag_off_is_the_old_path_for_a_catalog_too(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'off'}):
            r = SC.decide(F.CAFE, {'user_id': 'u'}, year='2026')
        self.assertEqual((r.route, r.reason), ('legacy', 'flag_off'))


class TheRepository(unittest.TestCase):
    """The files the route writes, read like a visitor: every page linked and reachable, nothing invented, escaped."""

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.built = {name: H.build(prompt) for name, prompt in F.ALL.items()}

    def files(self, name):
        return self.built[name][5]

    def links(self, base: str, doc: str) -> list[str]:
        """Document-relative hrefs resolved against `base` (a repository path of the served tree), as a browser does."""
        out = []
        for href in re.findall(r'<a\b[^>]*\bhref="([^"]+)"', doc):
            if href.startswith(('tel:', 'mailto:', 'https:', '#')) or '#' in href:
                continue
            parts = base.rsplit('/', 1)[0].split('/')
            for seg in href.split('/'):
                if seg == '..':
                    parts.pop()
                elif seg not in ('', '.'):
                    parts.append(seg)
            target = '/'.join(parts) + ('/index.html' if href.endswith('/') or href in ('./', '../') else '')
            out.append(target)
        return out

    def test_every_category_page_is_linked_from_the_home_page_and_the_index_and_reaches_back(self):
        for name in F.ALL:
            files = self.files(name)
            cat = CT.parse(Fx.customer_text(F.ALL[name])).catalog
            home = files['public/index.html']
            index = files[f'public/{cat.dir}/index.html']
            home_links, index_links = self.links('public/index.html', home), self.links(f'public/{cat.dir}/index.html', index)
            for c in cat.categories:
                for n, (file, _) in enumerate(c.pages()):
                    path = f'public/{cat.dir}/{file}'
                    self.assertIn(path, files, (name, file))
                    if n == 0:
                        self.assertIn(path, home_links, (name, 'home', c.title))
                        self.assertIn(path, index_links, (name, 'index', c.title))
                    # every page leads back to the catalog and to the home page
                    back = self.links(path, files[path])
                    self.assertIn(f'public/{cat.dir}/index.html', back, (name, file))
                    self.assertIn('public/index.html', back, (name, file))
            # every link of every page lands on a file of the repository
            for path in [p for p in files if p.endswith('.html')]:
                for target in self.links(path, files[path]):
                    self.assertIn(target, files, (name, path, target))

    def test_headings_breadcrumb_current_page_and_landmarks(self):
        for name in F.ALL:
            for path, doc in self.files(name).items():
                if not path.startswith('public/') or path == 'public/index.html' or not path.endswith('.html'):
                    continue
                self.assertEqual(doc.count('<h1'), 1, path)
                self.assertIn('<html lang="he" dir="rtl">', doc)
                self.assertIn('aria-label="פירורי לחם"', doc)
                self.assertIn('<main id="main"', doc)
                is_index = path.endswith('/index.html')
                self.assertEqual(doc.count('aria-current="page"'),
                                 1 if is_index else 2 + (1 if 'aria-label="עמודי הקטגוריה"' in doc else 0), path)

    def test_no_price_item_or_option_is_shown_that_the_customer_did_not_write(self):
        for name, prompt in F.ALL.items():
            files = self.files(name)
            cat = CT.parse(Fx.customer_text(prompt)).catalog
            written = {' '.join(s.split()) for s in re.findall(CT.PRICE.pattern, Fx.request_text(prompt))} | {
                ' '.join(m.group(0).split()) for m in CT.PRICE.finditer(Fx.request_text(prompt))}
            for path, doc in files.items():
                if not path.startswith(f'public/{cat.dir}/'):
                    continue
                for m in re.finditer(r'class="[^"]*\bprice\b[^"]*"[^>]*>(.*?)</', doc):
                    shown = ' '.join(_html.unescape(re.sub(r'<[^>]+>', '', m.group(1))).split())
                    self.assertIn(shown, written, (name, path))
                count = len(re.findall(r'class="dish', doc))
                if path != f'public/{cat.dir}/index.html':
                    self.assertGreater(count, 0, path)
            # the items on the pages are exactly the catalog's items
            shown_items = [visible(i) for p, d in files.items() if p.startswith(f'public/{cat.dir}/') for i in re.findall(r'(?s)<h2><bdi>(.*?)</bdi></h2>', d)]
            self.assertEqual(sorted(shown_items), sorted(i.name for c in cat.categories for i in c.items), name)

    def test_an_item_without_a_price_is_shown_without_one(self):
        doc = self.files('salon')['public/prices/treatments.html']
        self.assertNotIn('class="price"', doc)
        self.assertNotIn('₪', visible(doc.split('<main', 1)[1].split('</main>')[0]))
        self.assertIn('החלקה', doc)

    def test_options_with_their_extra_cost_tags_and_durations_are_rendered(self):
        cafe = visible(self.files('cafe')['public/menu/pasta.html'])
        for word in ('לבחירה', 'פנה', "פטוצ'יני", 'אליו אוליו', 'רוזה'):
            self.assertIn(word, cafe)
        self.assertEqual(self.files('cafe')['public/menu/pasta.html'].count('class="opt"'), 4)
        shop = self.files('shop')['public/catalog/c-' + CT.slug_for('כבלים ומטענים')[2:] + '.html']
        self.assertIn('+10 ₪'.replace(' ', ' '), visible(shop).replace('+ 10', '+10'))
        self.assertIn('אזל מהמלאי', shop)
        self.assertIn('class="dish is-out"', shop)
        self.assertIn('45 דקות', visible(self.files('salon')['public/prices/' + CT.slug_for('תספורת') + '.html']))
        self.assertIn('class="tag">חדש<', self.files('rental')['public/catalog/apartments.html'])

    def test_english_and_arabic_names_are_kept_and_isolated_for_bidi(self):
        doc = self.files('rental')['public/catalog/apartments.html']
        self.assertIn('<bdi>פנטהאוז Sea View</bdi>', doc)
        self.assertIn('<bdi>شقة 4 غرف</bdi>', doc)

    def test_the_customers_text_is_escaped_on_every_page(self):
        evil = F.CAFE.replace('רוזה 58 ₪', 'רוזה <script>alert</script> & "x" 58 ₪')
        _, _, _, home, pages, files = H.build(evil)
        page = pages['public/menu/pasta.html']
        self.assertNotIn('<script>alert</script>', ''.join(files[p] for p in files if p.startswith('public/')))
        self.assertIn('&lt;script&gt;alert&lt;/script&gt;', page)
        evil = F.CAFE.replace('פסטות: אליו', 'פסטות <b>: אליו')
        pages = H.build(evil)[4]
        self.assertNotIn('פסטות <b>', ''.join(pages.values()))
        self.assertIn('פסטות &lt;b&gt;', pages['public/menu/index.html'])

    def test_the_prices_are_on_the_pages_and_not_in_the_home_page_copy(self):
        for name in F.ALL:
            files = self.files(name)
            facts = json.loads(files['content/facts.json'])
            self.assertEqual(facts['spans'], ['050-1234567', 'א׳–ה׳ 08:00–19:00'])
            home = visible(files['public/index.html'].split('<main', 1)[1].split('</main>')[0])
            for price in facts['catalog']['all_prices']:
                self.assertNotIn(price, home, (name, price))

    def test_a_big_category_is_paged_and_every_page_is_linked_in_order(self):
        files = self.files('big')
        pages = sorted(p for p in files if p.startswith('public/catalog/c-') and p.endswith('.html'))
        self.assertEqual(len(pages), 2)
        first = files[pages[0].replace('-2', '')] if '-2' in pages[0] else files[[p for p in pages if '-2' not in p][0]]
        self.assertIn('עמוד 1 מתוך 2', visible(first))
        self.assertIn('aria-label="עמודי הקטגוריה"', first)
        self.assertEqual(first.count('class="dish"'), CT.PAGE_SIZE)

    def test_the_repository_declares_every_page_in_its_manifest_and_facts(self):
        for name in F.ALL:
            files = self.files(name)
            project = json.loads(files['.omni/project.json'])
            steps = project['web_saas_acceptance']['personas'][0]['steps']
            paths = [s['path'] for s in steps]
            facts = json.loads(files['content/facts.json'])['catalog']
            for url in facts['pages']:
                self.assertIn('/' + url, paths, (name, url))
            self.assertEqual(files['app.py'], R.CATALOG_APP_PY)

    def test_a_site_without_a_catalog_is_unchanged(self):
        from tests.test_site_content_render import FIXTURE
        sheet = Fx.fact_sheet(FIXTURE['prompt'])
        self.assertIsNone(R.catalog_of(sheet))
        self.assertEqual(R.catalog_files(FIXTURE['scripted_content'], sheet, None, direction='formal', year='2026',
                                         outline_titles={}), {})
        self.assertEqual(R.library_order(['hero', 'pricelist'], None), ['hero', 'pricelist'])
        self.assertNotIn('catalog', R.facts_json(sheet, ['A1'], {'tokens': {'--color-primary': '#000'}}, []))


class TheGenerator(unittest.TestCase):
    """The route's own generator, with the platform's validation, pre-pass and gates, writes the pages."""

    def test_the_catalog_pages_come_with_the_patches_and_the_parity_check_allows_them_and_only_them(self):
        route = H.route_for(F.CAFE)
        sheet = Fx.fact_sheet(route.prompt)
        offered, skipped = A.offered_for(sheet, route)
        self.assertNotIn('pricelist', offered)
        self.assertIn(('pricelist', 'the prices are on the catalog pages'), skipped)
        gw = ScriptedGateway(content=H.document(sheet, offered))
        engine = routed(gw, prompt=F.CAFE)
        files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(F.CAFE))}
        self.assertEqual(sorted(p for p in files if p.startswith('public/menu/')), sorted(engine.site_report['catalog_pages']))
        report = {'status': 'x'}

        class Inner:
            def execute(self, *, repository, spec):
                from omni_prod.autonomous_core import ExecutionReport
                return ExecutionReport(True, (), 'ok', tests_executed=5)

        core = SimpleNamespace(site_report={'catalog_pages': engine.site_report['catalog_pages']})
        page = files[R.PAGE]
        ex = A.SiteParityExecutor(Inner(), core, 'warn')
        ex.execute(repository={R.PAGE: page, **{p: files[p] for p in engine.site_report['catalog_pages']}}, spec=None)
        self.assertNotIn('other HTML documents', ' '.join(core.site_report['parity']['findings']))
        ex.execute(repository={R.PAGE: page, 'public/stray.html': '<p>x</p>'}, spec=None)
        self.assertIn("other HTML documents in the repository: ['public/stray.html']", core.site_report['parity']['findings'])
        del report

    def test_the_model_is_told_the_platform_writes_the_catalog_and_sees_none_of_its_prices(self):
        route = H.route_for(F.CAFE)
        sheet = Fx.fact_sheet(route.prompt)
        offered, _ = A.offered_for(sheet, route)
        payload = A.ContentSiteGenerator.__new__(A.ContentSiteGenerator)._payload(route, sheet, offered)
        self.assertEqual(payload['request']['prices'], [])
        self.assertEqual(payload['request']['catalog']['categories'], ['ארוחות בוקר', 'מאפים', 'כריכים', 'פסטות', 'פיצות'])
        self.assertNotIn('pricelist', json.dumps(payload['schema'], ensure_ascii=False))

    def test_a_price_the_catalog_does_not_show_must_still_be_shown_by_the_copy(self):
        text = F.CAFE.replace('כל קטגוריה בעמוד נפרד.', 'משלוח 20 ₪ לכל כתובת.')
        route = H.route_for(text)
        sheet = Fx.fact_sheet(route.prompt)
        self.assertIn('20 ₪', [p['span'] for p in sheet.prices])
        self.assertNotIn('20 ₪', R.catalog_priced(sheet))
        self.assertIn('20 ₪', R.home_spans(sheet, R.catalog_of(sheet)))


class TheReviewFindings(unittest.TestCase):
    """The pre-merge review of #586: what a customer's own lines, hours, prices and requests must not turn into."""

    HEAD = 'אני רוצה אתר לקפה. שם העסק: קפה נועה. כתובת: הרצל 5, חיפה. טלפון: 050-1234567.\n'
    TWO = 'פסטות: אליו אוליו 58 ₪, רוזה 58 ₪\nפיצות: מרגריטה 55 ₪, פטריות 62 ₪'

    def parsed(self, request: str, **kw) -> CT.Result:
        return parse(Fx.customer_text(F.prompt(request, **kw)))

    @staticmethod
    def shape(r: CT.Result):
        return [(c.title, [i.name for i in c.items]) for c in r.catalog.categories]

    # 1. a lead sentence and the business lines
    def test_a_lead_sentence_and_the_business_lines_are_never_a_category_or_an_item(self):
        r = self.parsed(self.HEAD + 'תפריט:\n' + self.TWO)
        self.assertEqual(self.shape(r), [('פסטות', ['אליו אוליו', 'רוזה']), ('פיצות', ['מרגריטה', 'פטריות'])])
        r = self.parsed('רוצה אתר לקפה. מה יש: פסטות 58 ₪, פיצות 55 ₪, סלט 40 ₪\nתפריט:\n' + self.TWO)   # a lead, no label
        self.assertEqual([c.title for c in r.catalog.categories], ['פסטות', 'פיצות'])
        r = self.parsed('רוצה אתר. שם: קפה נועה. טלפון: 050-1234567.\nתפריט:\n' + self.TWO)
        self.assertEqual([c.title for c in r.catalog.categories], ['פסטות', 'פיצות'])
        # in the middle of a block the contact line is skipped and closes it
        r = self.parsed('תפריט:\nפסטות:\nאליו אוליו 58 ₪\nשם העסק: קפה נועה. כתובת: הרצל 5, חיפה.\nטלפון: 050-1234567\n\n'
                        'פיצות: מרגריטה 55 ₪, פטריות 62 ₪')
        self.assertEqual(self.shape(r), [('פסטות', ['אליו אוליו']), ('פיצות', ['מרגריטה', 'פטריות'])])

    def test_a_category_title_holds_no_sentence_end(self):
        self.assertFalse(CT._is_category_title('אני רוצה אתר לקפה. שם העסק'))
        self.assertTrue(CT._is_category_title('ארוחות עסקיות'))

    # 2. hours
    def test_hours_are_never_a_category_or_an_item(self):
        hours = 'שעות פעילות:\nראשון: 09:00–18:00\nשני: 09:00–18:00\nשלישי: 09:00–18:00\nרביעי: 09:00–18:00'
        for extra in ('מחירון בדף הראשי.\n', ''):
            self.assertIsNone(self.parsed(self.HEAD + extra + hours, label='Menu').catalog)
        r = self.parsed(self.HEAD + 'מחירון:\n' + self.TWO + '\n\n' + hours)
        self.assertEqual([c.title for c in r.catalog.categories], ['פסטות', 'פיצות'])
        self.assertNotIn('ראשון', json.dumps(r.catalog.to_dict(), ensure_ascii=False))
        r = self.parsed('תפריט:\nפסטות:\nאליו 58 ₪\nא׳–ה׳ 08:00–19:00\nשישי: 08:00–14:00\nרוזה 58 ₪\n\nפיצות: מרגריטה 55 ₪, פטריות 62 ₪')
        self.assertEqual(self.shape(r)[0], ('פסטות', ['אליו']))

    # 3. a price first
    def test_a_price_first_line_is_read_with_its_name_after_the_price(self):
        r = parse('תפריט:\nקפה:\n12 ₪ אספרסו\n14 ₪ – הפוך\n₪16 מקיאטו\n- 18 ₪ קפה קר – עם קרח\nמאפים:\nקרואסון 14 ₪\nבורקס 16 ₪')
        self.assertEqual(r.problems, [])
        self.assertEqual([(i.name, i.price, i.desc) for i in category(r, 'קפה').items],
                         [('אספרסו', '12 ₪', None), ('הפוך', '14 ₪', None), ('מקיאטו', '₪16', None), ('קפה קר', '18 ₪', 'עם קרח')])
        r = parse('תפריט:\nקפה: 12 ₪ אספרסו, 14 ₪ הפוך\nמאפים: קרואסון 14 ₪, בורקס 16 ₪')
        self.assertEqual([(i.name, i.price) for i in category(r, 'קפה').items], [('אספרסו', '12 ₪'), ('הפוך', '14 ₪')])

    def test_a_priced_line_no_item_holds_is_loud_and_the_route_names_it(self):
        text = 'תפריט:\nקפה:\n12 ₪ אספרסו 14 ₪ הפוך\nסודה 8 ₪\nמאפים:\nקרואסון 14 ₪\nבורקס 16 ₪'
        self.assertEqual(parse(text).problems, ['price_not_read: 12 ₪ אספרסו 14 ₪ הפוך'])
        r = H.route_for(F.prompt(text))
        self.assertEqual(r.route, 'legacy')
        self.assertTrue(r.reason.startswith('catalog: price_not_read: 12 ₪'), r.reason)

    def test_a_price_is_shown_by_a_whole_price_not_by_a_span_of_another(self):
        route = H.route_for(F.prompt(self.HEAD + 'משלוח 2 ₪ לכל כתובת.\nתפריט:\n' + self.TWO.replace('58', '12')))
        sheet = Fx.fact_sheet(route.prompt)
        self.assertIn('2 ₪', [p['span'] for p in sheet.prices])
        self.assertIn('12 ₪', R.catalog_priced(sheet))
        self.assertNotIn('2 ₪', R.catalog_priced(sheet))                 # "2 ₪" is inside "12 ₪" and is not shown by it

    # 4. separate pages
    def test_only_a_request_the_catalog_pages_answer_leaves_the_separate_pages_kind(self):
        for says in ('כל קטגוריה בעמוד נפרד.', 'אני רוצה עמוד נפרד לכל קטגוריה.', 'עמוד נפרד לתפריט.'):
            self.assertEqual(H.route_for(F.prompt(self.HEAD + says + '\nתפריט:\n' + self.TWO)).route, 'section_library', says)
        for says in ('אני רוצה עמוד נפרד לכל מוצר.', 'אני רוצה עמוד נפרד לבלוג וגם עמוד נפרד ליצירת קשר.',
                     'כל קטגוריה בעמוד נפרד. וגם עמוד נפרד לכל מנה.', 'אני רוצה כמה עמודים.'):
            r = H.route_for(F.prompt(self.HEAD + says + '\nתפריט:\n' + self.TWO))
            self.assertEqual(r.route, 'legacy', says)
            self.assertTrue(r.reason.startswith('beyond_one_page: separate_pages'), r.reason)

    # 5. a mixed choice
    def test_a_mixed_list_is_a_choice_and_never_a_tag(self):
        item = CT.read_item('כריך (טונה/טבעוני/חריף) 30 ₪')
        self.assertEqual(item.tags, ())
        self.assertEqual([c.text for c in item.options[0].choices], ['טונה', 'טבעוני', 'חריף'])
        self.assertEqual(CT.read_item('כריך (טבעוני/חריף) 30 ₪').tags, ('טבעוני', 'חריף'))
        self.assertEqual(CT.read_item('כריך (טבעוני) 30 ₪').tags, ('טבעוני',))

    # 6. price misreads
    def test_a_price_is_read_as_written_never_guessed(self):
        cases = {'מ-50 עד 80 ₪ גוונים': ('גוונים', 'מ-50 עד 80 ₪'), 'גוונים 50 ₪ - 80 ₪': ('גוונים', '50 ₪ - 80 ₪'),
                 'גוונים 50 עד 80 ₪': ('גוונים', '50 עד 80 ₪'), 'גוונים 120 ש"ח - 150 ש"ח': ('גוונים', '120 ש"ח - 150 ש"ח'),
                 'פיצה ב-50 ₪': ('פיצה', '50 ₪'), 'ארוחה במחיר 50 ₪': ('ארוחה', '50 ₪'), 'גוונים 50-80₪': ('גוונים', '50-80₪')}
        for seg, (name, price) in cases.items():
            item = CT.read_item(seg)
            self.assertEqual((item.name, item.variants), (name, ((None, price),)), seg)
        deal = CT.read_item('סופגניה 3 ב-10 ₪')                          # a deal is not the price of one
        self.assertEqual((deal.name, deal.price, deal.desc), ('סופגניה', None, '3 ב-10 ₪'))
        self.assertEqual(deal.prices(), ['10 ₪'])
        three = CT.read_item('3 כדורים ב-25 ₪')
        self.assertEqual((three.name, three.price), ('3 כדורים', '25 ₪'))

    # 7. option prices
    def test_a_price_written_in_an_option_is_counted_and_the_build_passes(self):
        item = CT.read_item('קפה 12 ₪ (קטן 10 ₪ / גדול 15 ₪)')
        self.assertEqual(item.prices(), ['12 ₪', '10 ₪', '15 ₪'])
        route, sheet, *_ = H.build(F.prompt(self.HEAD + 'תפריט:\nקפה: אספרסו 12 ₪ (קטן 10 ₪ / גדול 15 ₪), הפוך 14 ₪, תה 8 ₪\n'
                                            'מאפים: קרואסון 14 ₪, בורקס 16 ₪'))
        self.assertTrue({'10 ₪', '15 ₪'} <= set(R.catalog_priced(sheet)))      # the build did not stop on PRICE_NOT_SHOWN

    # 8. the same name
    def test_the_same_name_with_another_description_or_option_is_kept(self):
        r = parse('תפריט:\nשתייה: קפה 12 ₪ (חלב סויה), קפה 12 ₪ (חלב שקדים), קפה 12 ₪ (חלב סויה), מים 5 ₪\nאוכל: סלט 30 ₪ – עם טונה, '
                  'סלט 30 ₪ – עם גבינה, פסטה 40 ₪')
        self.assertEqual([(i.name, i.desc) for i in category(r, 'שתייה').items],
                         [('קפה', '(חלב סויה)'), ('קפה', '(חלב שקדים)'), ('מים', None)])
        self.assertEqual([(i.name, i.desc) for i in category(r, 'אוכל').items][:2], [('סלט', 'עם טונה'), ('סלט', 'עם גבינה')])

    # 9. name: description price inside a block
    def test_a_name_colon_description_line_in_a_block_is_one_item(self):
        r = parse('תפריט:\nמנות:\nשקשוקה: ביצים ברוטב 48 ₪\nחביתה: 3 ביצים 42 ₪\nקינוחים:\nעוגה 20 ₪\nגלידה 15 ₪')
        self.assertEqual([(c.title, [(i.name, i.desc, i.price) for i in c.items]) for c in r.catalog.categories],
                         [('מנות', [('שקשוקה', 'ביצים ברוטב', '48 ₪'), ('חביתה', '3 ביצים', '42 ₪')]),
                          ('קינוחים', [('עוגה', None, '20 ₪'), ('גלידה', None, '15 ₪')])])
        r = parse('תפריט:\nפסטות: אליו אוליו 58 ₪, רוזה 58 ₪\nפיצות: מרגריטה 55 ₪, פטריות 62 ₪')       # a label before categories
        self.assertEqual([c.title for c in r.catalog.categories], ['פסטות', 'פיצות'])

    # nit
    def test_a_second_price_with_a_plus_is_an_add_on(self):
        item = CT.read_item('פיתה 5 ₪ +2 ₪ גבינה')
        self.assertEqual((item.variants, [(c.text, c.extra) for c in item.options[0].choices]), (((None, '5 ₪'),), [('גבינה', '+2 ₪')]))
        self.assertEqual(CT.read_item('פיתה 5 ₪ +2 ₪').desc, '+2 ₪')


class TheSecondReview(unittest.TestCase):
    """Round 2 of the review of #586: structural rules, not more words."""

    BASE = 'תפריט:\nקפה: אספרסו 12 ₪, הפוך 14 ₪\nמאפים: קרואסון 14 ₪, בורקס 16 ₪\n'

    def titles(self, extra: str, before: bool = False) -> tuple[list[str], list[str]]:
        r = parse(extra + '\n' + self.BASE if before else self.BASE + extra + '\n')
        return [c.title for c in (r.catalog.categories if r.catalog else [])], r.problems

    # B1
    def test_a_line_whose_value_is_only_times_or_closed_is_never_a_category(self):
        for line in ('א-ה: 8-22', 'כל יום: 8-22', 'יום ו: סגור', 'בשבת: סגור', 'Monday to Friday: 9-5', 'Opening hours: 9-5',
                     'פתוחים כל יום: 8-22', 'Sat: closed', 'שעות פתיחה: ראשון עד חמישי 8-22', 'חגים: סגור'):
            for before in (False, True):
                titles, problems = self.titles(line, before)
                self.assertEqual((titles, problems), (['קפה', 'מאפים'], []), line)

    def test_a_block_item_with_words_and_a_time_stays_an_item(self):
        r = parse('תפריט שיעורים:\nיוגה:\nשיעור בוקר 09:00\nשיעור ערב 19:00\nשיעור לילה 21:00\nפילאטיס:\nמתחילים\nמתקדמים\nגמישות')
        self.assertEqual([(i.name, i.desc) for i in category(r, 'יוגה').items],
                         [('שיעור בוקר', '09:00'), ('שיעור ערב', '19:00'), ('שיעור לילה', '21:00')])

    # B2
    def test_a_brief_or_business_line_is_not_a_category_and_is_named(self):
        for line in ('מטרה: להגדיל מכירות באינטרנט', 'תיאור: בית קפה שכונתי, אווירה חמה', 'מיקום: רחוב הרצל 5, תל אביב',
                     'אינסטגרם: @cafenoa', 'Business name: Noa Cafe', 'Tone: warm', 'אווירה: חמה ומזמינה'):
            for before in (False, True):
                titles, problems = self.titles(line, before)
                self.assertEqual(problems, [f'unread_line: {line}'], line)
                self.assertNotIn(line.split(':')[0], titles)

    def test_the_route_names_the_line_it_would_not_draw(self):
        r = H.route_for(F.prompt('אני רוצה אתר. שם העסק: קפה נועה.\nמטרה: להגדיל מכירות\n' + self.BASE))
        self.assertEqual(r.route, 'legacy')
        self.assertIn('unread_line: מטרה: להגדיל מכירות', r.reason)

    def test_a_category_of_names_without_prices_is_still_a_category(self):
        r = parse('מחירון:\nתספורות: גבר 60 ₪, ילד 40 ₪\nטיפולים: החלקה, קרטין, מסכה')
        self.assertEqual([i.price for i in category(r, 'טיפולים').items], [None, None, None])

    # B3
    def test_separate_pages_are_covered_only_when_every_object_is_a_category_or_the_menu(self):
        yes = ('עמוד נפרד לכל קטגוריה.', 'כל קטגוריה בעמוד משלה.', 'לכל קטגוריה יהיה עמוד נפרד.', 'I want a separate page for each category.',
               'אני רוצה גם עמוד נפרד לתפריט.')
        no = ('עמוד נפרד לתפריט ועמוד נפרד לצוות.', 'עמוד נפרד לתפריט ולצוות שלנו.', 'עמוד נפרד לתפריט ועמוד נפרד לחנות המקוונת.',
              'לכל קטגוריה עמוד נפרד וגם לכל פיצה', 'I want a separate page for the menu and a separate page for events.',
              'a separate page for the menu and one for the team.', 'עמודים נפרדים לקטגוריות ולמשלוחים.', 'כמה עמודים נפרדים.')
        for says in yes:
            self.assertTrue(CT.separate_pages_covered(says), says)
        for says in no:
            self.assertFalse(CT.separate_pages_covered(says), says)
            r = H.route_for(F.prompt(TheReviewFindings.HEAD + says + '\nתפריט:\n' + TheReviewFindings.TWO))
            self.assertEqual(r.route, 'legacy', says)

    # I1
    def test_a_clock_time_is_never_part_of_a_price(self):
        item = CT.read_item('בוקר 09:00 – 40 ₪')
        self.assertEqual((item.name, item.price, item.desc), ('בוקר', '40 ₪', '09:00'))
        item = CT.read_item('ברנץ שבת 10:00-14:00 80 ₪')
        self.assertEqual((item.name, item.price, item.desc), ('ברנץ שבת', '80 ₪', '10:00-14:00'))
        self.assertEqual([m.group(0) for m in CT.PRICE.finditer('פתוח 08:00-22:00 קפה 12 ₪')], ['12 ₪'])
        self.assertEqual([m.group(0) for m in CT.PRICE.finditer('שיעור 09:00-10 ₪')], ['10 ₪'])      # never "00-10 ₪"
        r = parse('תפריט שיעורים:\nיוגה:\nבוקר 09:00 – 40 ₪\nערב 19:00 – 40 ₪\nפילאטיס:\nבוקר 10:00 – 50 ₪\nערב 20:00 – 50 ₪')
        self.assertEqual([[(i.name, i.price) for i in c.items] for c in r.catalog.categories],
                         [[('בוקר', '40 ₪'), ('ערב', '40 ₪')], [('בוקר', '50 ₪'), ('ערב', '50 ₪')]])

    # I2
    def test_a_list_of_ingredients_then_one_price_in_a_block_is_one_item(self):
        r = parse('תפריט:\nסלטים:\nסלט יווני: עגבניה, מלפפון, זיתים, פטה 42 ₪\nסלט קיסר: חסה, קרוטונים, פרמזן 45 ₪\nקינוחים:\nעוגה 20 ₪\nגלידה 15 ₪')
        self.assertEqual([(i.name, i.desc, i.price) for i in category(r, 'סלטים').items],
                         [('סלט יווני', 'עגבניה, מלפפון, זיתים, פטה', '42 ₪'), ('סלט קיסר', 'חסה, קרוטונים, פרמזן', '45 ₪')])

    # I3
    def test_a_line_with_a_price_is_never_a_fact_line_and_a_title_may_hold_hours_in_brackets(self):
        self.assertFalse(CT._is_fact_line('עיצוב: פן 50 ₪, החלקה 300 ₪'))
        self.assertTrue(CT._is_fact_line('טלפון: 050-1234567'))
        r = parse(self.BASE + 'עיצוב: פן 50 ₪, החלקה 300 ₪\nצבעים: לבן 40 ₪, שחור 45 ₪')
        self.assertEqual([c.title for c in r.catalog.categories], ['קפה', 'מאפים', 'עיצוב', 'צבעים'])
        r = parse('תפריט:\nארוחות עסקיות (12:00-15:00):\nמרק 30 ₪\nסלט 35 ₪\nפסטות:\nאליו 58 ₪\nרוזה 58 ₪')
        self.assertEqual([(c.title, [i.name for i in c.items]) for c in r.catalog.categories],
                         [('ארוחות עסקיות (12:00-15:00)', ['מרק', 'סלט']), ('פסטות', ['אליו', 'רוזה'])])

    def test_a_bare_number_is_not_hours_so_an_item_with_a_number_does_not_end_its_block(self):
        for ln in ('הפוך: 14', '- הפוך: 14', 'אספרסו: 12', 'קפוצ\'ינו 16'):
            self.assertFalse(CT._is_fact_line(ln), ln)
        for ln in ('א-ה: 8-22', 'שעות: 8 עד 22', 'Opening hours: 9-5', 'ראשון: 09:00-18:00', 'בשבת: סגור', 'כל יום: 8-22'):
            self.assertTrue(CT._is_fact_line(ln), ln)
        r = parse('תפריט:\nקפה:\n- אספרסו 12 ₪\n- הפוך: 14\n- קפוצ\'ינו 16 ₪\nמאפים:\n- קרואסון 14 ₪\n- בורקס 16 ₪')
        self.assertEqual([(c.title, [i.name for i in c.items]) for c in r.catalog.categories],
                         [('קפה', ['אספרסו', 'הפוך', 'קפוצ\'ינו']), ('מאפים', ['קרואסון', 'בורקס'])])
        self.assertEqual(category(r, 'קפה').items[1].desc, '14')          # the customer's number stays as written, not a price
        self.assertEqual(r.problems, [])

    # nits
    def test_names_lose_a_trailing_comma_and_dollars_nis_and_shekel_words_are_prices(self):
        self.assertEqual(CT.read_item('קפה, 12 ₪').name, 'קפה')
        for seg, price in (('קפה $3', '$3'), ('קפה 3$', '3$'), ('קפה 12 NIS', '12 NIS'), ('קפה 12 ש"ח', '12 ש"ח'), ('קפה 12 שקל', '12 שקל')):
            self.assertEqual(CT.read_item(seg).price, price, seg)

    def test_a_spaced_dash_after_a_number_is_the_name_not_a_range(self):
        item = CT.read_item('חבילה 1 – 250 ₪')
        self.assertEqual((item.name, item.price), ('חבילה 1', '250 ₪'))
        self.assertEqual(CT.read_item('גוונים 50 ₪ - 80 ₪').price, '50 ₪ - 80 ₪')

    def test_a_bullet_line_with_a_colon_is_a_name_and_its_words(self):
        r = parse('תפריט:\nפסטות:\n- אליו: שום ושמן 58 ₪\n- רוזה: רוטב עגבניות 58 ₪\nפיצות:\n- מרגריטה: עגבניות ומוצרלה 50 ₪')
        self.assertEqual([(i.name, i.desc) for i in category(r, 'פסטות').items], [('אליו', 'שום ושמן'), ('רוזה', 'רוטב עגבניות')])


class TheFixedTestsRunForReal(unittest.TestCase):
    """The repository's own tests (written by the platform, the same in every build) run against its own fixed server."""

    def run_repository(self, name):
        files = H.build(F.ALL[name])[5]
        with tempfile.TemporaryDirectory() as tmp:
            for rel, text in files.items():
                f = Path(tmp) / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(text, encoding='utf-8')
            return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'tests'], cwd=tmp,
                                  capture_output=True, text=True, timeout=240)

    def test_the_cafe_and_the_shop(self):
        for name in ('cafe', 'shop', 'salon'):
            done = self.run_repository(name)
            self.assertEqual(done.returncode, 0, (name, done.stdout[-1800:], done.stderr[-600:]))
            self.assertRegex(done.stdout, r'\b10 passed\b', name)

    def test_the_server_serves_the_pages_redirects_a_directory_and_refuses_traversal(self):
        files = H.build(F.CAFE)[5]
        with tempfile.TemporaryDirectory() as tmp:
            for rel, text in files.items():
                f = Path(tmp) / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(text, encoding='utf-8')
            sys.path.insert(0, tmp)
            try:
                import importlib
                app = importlib.import_module('app')
                importlib.reload(app)
                server = app.make_server(0)
                base = f'http://127.0.0.1:{server.server_address[1]}'
                threading.Thread(target=server.serve_forever, daemon=True).start()

                class NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, *a, **k):
                        return None
                opener = urllib.request.build_opener(NoRedirect)
                for ok in ('/', '/menu/', '/menu/pasta.html', '/index.html'):
                    with opener.open(base + ok, timeout=10) as r:
                        self.assertEqual(r.status, 200, ok)
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    opener.open(base + '/menu', timeout=10)
                self.assertEqual((caught.exception.code, caught.exception.headers['Location']), (301, '/menu/'))
                for bad in ('/../app.py', '/menu/../../app.py', '/content/facts.json', '/menu/nope.html', '/menu/pasta.txt',
                            '/%2e%2e/app.py', '/menu//pasta.html'):
                    with self.assertRaises(urllib.error.HTTPError, msg=bad) as caught:
                        opener.open(base + bad, timeout=10)
                    self.assertEqual(caught.exception.code, 404, bad)
                req = urllib.request.Request(base + '/menu/', data=b'x=1', method='POST')
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    opener.open(req, timeout=10)
                self.assertEqual(caught.exception.code, 405)
                server.shutdown()
                server.server_close()
            finally:
                sys.path.remove(tmp)
                sys.modules.pop('app', None)


if __name__ == '__main__':
    unittest.main()
