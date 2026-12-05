"""A business site as pages (the owner, 2026-12-01: "חלונות, דפים, סדר"): the site plans, the pages the section library
renders from one content document, and the structure gate. No browser and no model: the owner's own law-firm brief
(section_library.demo_law_firm) rendered as the site of a professional office.

  the plans      data checked at import: a plan that names a section the library does not have, puts a section on two
                 pages, or leaves a palette without a kind, raises
  the kind       a palette's kind; the customer's own outline, or their words for one page, keep the one page
  the pages      planned only with content; too little content keeps the one page; one header, one menu with the current
                 page marked, one footer; an inner page has no hero and one h1; the home page shows teasers with a link
  one page       a page rendered without a site carries nothing of a site (no class, no attribute, no style rule)
  the gate       check_site passes the rendered site and names every way a site can differ from its plan
"""
import copy
import re
import unittest

from omni_prod import section_library as L
from omni_prod import skill_units as U
from omni_prod.g_apple import contract as C
from omni_prod.g_apple import static
from omni_prod.section_library import demo_law_firm as D
from omni_prod.section_library import open_resources as OR
from omni_prod.section_library import site_plan as SP

SITE_MARKS = ('is-current', 'menu--sheet', 'data-site=', 'data-page=', 'page-name', 'crumbs', 'section--page',
              'class="more"')


def site(content=None, kind='office'):
    content = copy.deepcopy(content or D.CONTENT)
    contract = C.build(D.BRIEF_DESIGN)
    plan = SP.resolve(kind, content)
    pages, left = SP.site_pages(content, contract, plan)
    files = {SP.PUBLIC + f: html for f, html in pages.items()}
    files.update(OR.site_files(''.join(pages.values())))          # the vendored files the pages name, as a built site holds them
    absent = {f: sorted({s.split(':', 1)[0] for s in notes}) for f, notes in left.items()}
    return content, contract, plan, pages, files, absent


def findings(files, plan, absent, **kw):
    return SP.check_site(files, plan, absent=absent, **kw)['findings']


class ThePlans(unittest.TestCase):
    def test_the_shipped_plans_are_consistent_with_the_library(self):
        SP.check_data()
        self.assertEqual(set(SP.KINDS), {'restaurant', 'shop', 'office', 'landing'})
        self.assertEqual(set(SP.DATA['palettes']), set(L.DIRECTIONS['palettes']))

    def _bad(self, change):
        data = copy.deepcopy(SP.DATA)
        change(data)
        with self.assertRaises(SP.SitePlanError):
            SP.check(data, [k for k, _ in L.ORDER], L.DIRECTIONS['palettes'])

    def test_a_plan_naming_a_section_the_library_does_not_have_raises(self):
        self._bad(lambda d: d['kinds']['office']['pages'][1]['sections'].append('booking'))

    def test_a_section_on_two_inner_pages_raises(self):
        self._bad(lambda d: d['kinds']['office']['pages'][2]['sections'].append('services'))

    def test_a_palette_without_a_kind_raises(self):
        self._bad(lambda d: d['palettes'].pop('hearth'))

    def test_an_inner_page_with_the_hero_raises(self):
        self._bad(lambda d: d['kinds']['shop']['pages'][1]['sections'].append('hero'))

    def test_a_page_that_opens_with_a_section_it_does_not_hold_raises(self):
        self._bad(lambda d: d['kinds']['restaurant']['pages'][1]['lead'].append('faq'))

    def test_the_call_to_action_band_may_close_more_than_one_page(self):
        closing = [p['id'] for p in SP.DATA['kinds']['office']['pages'] if 'cta' in p['sections']]
        self.assertGreater(len(closing), 2)


class TheKind(unittest.TestCase):
    def test_each_palette_has_the_kind_of_its_trade(self):
        self.assertEqual(SP.kind_for('hearth')[0], 'restaurant')
        self.assertEqual(SP.kind_for('boutique')[0], 'shop')
        self.assertEqual(SP.kind_for('counsel')[0], 'office')

    def test_the_customers_own_outline_is_the_page(self):
        self.assertEqual(SP.kind_for('hearth', outline=True), ('landing', "the customer's own outline is the page"))

    def test_the_customers_words_for_one_page_keep_one_page(self):
        kind, why = SP.kind_for('hearth', 'אני רוצה דף נחיתה לבית הקפה')
        self.assertEqual(kind, 'landing')
        self.assertIn('דף נחיתה', why)

    def test_an_unknown_palette_raises(self):
        with self.assertRaises(SP.SitePlanError):
            SP.kind_for('neon')
        with self.assertRaises(SP.SitePlanError):
            SP.resolve('museum', D.CONTENT)


class ThePages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content, cls.contract, cls.plan, cls.pages, cls.files, cls.absent = site()

    def test_a_page_is_planned_only_with_content(self):
        self.assertEqual([p['id'] for p in self.plan['pages']], ['home', 'services', 'about', 'contact'])   # no gallery: no pictures
        self.assertEqual([p['file'] for p in self.plan['pages']], ['index.html', 'services.html', 'about.html', 'contact.html'])
        self.assertEqual(self.plan['pages'][1]['sections'], ['services', 'process', 'cta'])

    def test_a_pages_label_is_its_opening_sections_own_menu_label(self):
        self.assertEqual([p['label'] for p in self.plan['pages']], ['בית', 'תחומי התמחות', 'על המשרד', 'יצירת קשר'])

    def test_too_little_content_keeps_the_one_page(self):
        thin = {k: v for k, v in D.CONTENT.items() if k not in ('about', 'services')}
        self.assertIsNone(SP.resolve('office', thin))
        self.assertIn("['contact']", SP.why_one_page('office', thin))
        self.assertIsNone(SP.resolve('landing', D.CONTENT))

    def test_every_page_has_one_h1_and_the_whole_menu_with_itself_marked(self):
        files = [p['file'] for p in self.plan['pages']]
        for f, html in self.pages.items():
            self.assertEqual(len(re.findall(r'<h1\b', html)), 1, f)
            header = re.search(r'(?s)<header\b.*?</header>', html).group(0)
            for nav in re.findall(r'(?s)<nav\b[^>]*>(.*?)</nav>', header):          # the menu and the phone's sheet
                self.assertEqual(re.findall(r'<a href="([^"]+)"', nav), files, f)
                self.assertEqual(re.findall(r'<a href="([^"]+)" class="is-current" aria-current="page"', nav), [f], f)
            self.assertIn('class="menu menu--sheet"', header)

    def test_an_inner_page_has_no_hero_and_opens_with_its_own_section_under_a_breadcrumb(self):
        html = self.pages['services.html']
        self.assertNotIn('id="top"', html)
        self.assertIn('<h1 class="page-name">תחומי התמחות</h1><h2 class="title" id="services-title">', html)
        self.assertIn('<nav class="crumbs" aria-label="מיקום באתר"><a href="index.html">בית</a>', html)
        self.assertIn('<a class="brand" href="index.html">', html)                 # the brand leads home
        self.assertIn('<title>תחומי התמחות – כהן ושות׳</title>', html)
        self.assertNotIn('application/ld+json', html)                              # the structured data is said once, at home
        self.assertIn('application/ld+json', self.pages['index.html'])

    def test_the_home_page_shows_a_teaser_with_one_link_to_the_full_page(self):
        home = self.pages['index.html']
        self.assertEqual(self.plan['pages'][0]['teasers'], {'services': 3, 'about': 1, 'process': 3})
        self.assertEqual(home.count('ייצוג מעסיקים'), 0)                           # the fourth service is on its page
        self.assertIn('ייצוג מעסיקים', self.pages['services.html'])
        self.assertIn('<p class="more"><a class="btn btn-secondary" href="services.html"><span>לכל השירותים</span>', home)
        self.assertIn('href="services.html#process"', home)                        # a section that does not open its page
        self.assertIn('<a class="btn btn-primary" href="contact.html">', home)     # the hero's main action: the contact page

    def test_every_page_passes_the_design_contract_and_every_skill_unit_but_the_one_page_minimum(self):
        import os
        units = [d for d in os.listdir(os.path.dirname(U.__file__))
                 if os.path.isdir(os.path.join(os.path.dirname(U.__file__), d)) and not d.startswith('_')]
        self.assertGreaterEqual(len(units), 30)
        failed = {}
        for f, html in self.pages.items():
            self.assertEqual(static.check(html, self.contract), [], f)
            failed[f] = {u: [x['where'] for x in U.run(u, html)['findings']] for u in units
                         if U.run(u, html).get('status') != 'pass'}
        # NOT SOLVED, said here and in STATUS.md: the professional minimum (gate PRO, skill.design.minimum, calibrating
        # at warn) judges every page as a ONE-page business site -- four sections and a picture. The home page meets it;
        # an inner page of this picture-less law firm does not, and no page fails any other unit. A rule for the inner
        # pages of a site is owed before PRO may block.
        self.assertEqual(failed, {'index.html': {},
                                  'services.html': {'design_minimum': ['3 <section>', 'the page']},
                                  'about.html': {'design_minimum': ['2 <section>', 'the page']},
                                  'contact.html': {'design_minimum': ['2 <section>', 'the page']}})

    def test_a_site_context_the_library_does_not_know_raises(self):
        c, s = SP.page_content(self.content, self.plan, self.plan['pages'][1])
        with self.assertRaises(ValueError):
            L.page(c, self.contract, order=['services'], site={**s, 'theme': 'dark'})
        with self.assertRaises(ValueError):
            L.page(c, self.contract, order=['hero', 'services'], site=s)           # an inner page has no hero
        with self.assertRaises(ValueError):
            L.page(c, self.contract, site=s)                                       # a page of a site has its own order
        with self.assertRaises(ValueError):
            L.page(c, self.contract, order=['services'], site={**s, 'current': 'blog'})


class TheRequestAsksForPages(unittest.TestCase):
    """Review of #640 and #645 (S1, S2, N3): kind_for_request found only the literal multi_page_words, so a customer who
    named their pages or gave a count got one page; the first fix then counted any number before "pages" and any word
    before "page". A count counts only when it is about the site, a name only when it is a page a website has."""
    PALETTE = next(iter(SP.DATA['palettes']))

    COUNTED = (       # (the request, the words asks_for_pages returns)
        ('a 3-page site', '3-page site'),
        ('a 5-page website', '5-page website'),
        ('three page website', 'three page website'),
        ('I want a site with 3 pages', 'site with 3 pages'),
        ('a website with two pages', 'website with two pages'),
        ('אתר עם 5 עמודים לעסק שלי', 'אתר עם 5 עמודים'),
        ('אתר בן שלושה דפים', 'אתר בן שלושה דפים'),
        ('אתר עם שני עמודים', 'אתר עם שני עמודים'),
        ('אתר תלת עמודי', 'אתר תלת עמודי'),
        ('אתר דו-עמודי לקליניקה', 'אתר דו-עמודי'),
        ('אתר עם 4 pages', 'אתר עם 4 pages'),                      # N3: Hebrew and English in one request
    )
    NAMED = (         # (the request, the pages it names)
        ('home, about, services and contact pages', 'about, contact, home, services'),
        ('pages: home, about, contact', 'about, contact, home'),
        ('אתר עם עמוד בית, אודות וצור קשר', 'about, contact, home'),
        ('בעמוד הראשי ועמוד תודה', 'home, thanks'),
        ('sign up page and thank you page', 'signup, thanks'),
        ('an about page, a services page and a contact page', 'about, contact, services'),
        ('a home page, an about page and a contact page', 'about, contact, home'),
        ('a products page and a pricing page', 'pricing, products'),
        ('עמוד אודות, עמוד שירותים ועמוד צור קשר', 'about, contact, services'),
        ('דף בית ודף צור קשר', 'contact, home'),
        ('אתר עם home page ועמוד אודות', 'about, home'),                          # N3
        ('I want a website with עמוד בית and a contact page', 'contact, home'),    # N3
    )
    NOT_SEVERAL = (
        'דף פייסבוק ודף אינסטגרם', 'menu is 3 pages', 'the brochure has 12 pages', 'התפריט שלנו 4 עמודים',
        'front page and back page of the flyer', 'my facebook page and my instagram page',
        'a website for my restaurant, the menu is 3 pages', 'אתר לעסק, התפריט 6 עמודים', 'page 1 and page 2 of the brochure',
        'home page with about and contact sections', 'the about section and the contact section', 'a site with 1 page',
        'I need a home page for my shop', 'האתר צריך עמוד בית יפה', 'make the page look nice', 'בניית אתר לעסק',
        'a landing page for my bakery', 'אתר עם עמוד אחד', 'דף נחיתה לעסק', 'a single page, an about page',
        # review of #645, S-2: one page stated, the names are its sections
        'A single landing page including about, services and contact sections', 'one page for about, services and contact',
        'a one-page site: page for home, about and contact sections', 'עמוד אחד עם עמוד בית, אודות וצור קשר כסקשנים',
        'דף נחיתה אחד: דף בית, אודות וצור קשר באותו עמוד', 'a single page including gallery, menu and contact',
    )

    def kind(self, text):
        return SP.kind_for_request(self.PALETTE, text)[0]

    def test_an_explicit_count_of_two_or_more_pages_of_the_site_keeps_the_business_kind(self):
        for text, words in self.COUNTED:
            with self.subTest(text=text):
                self.assertEqual(SP.asks_for_pages(text), words)
                self.assertNotEqual(self.kind(text), SP.LANDING)

    def test_a_list_of_two_or_more_named_pages_keeps_the_business_kind_and_names_real_pages(self):
        for text, names in self.NAMED:
            with self.subTest(text=text):
                self.assertEqual(SP.asks_for_pages(text), 'pages named: ' + names)
                self.assertNotEqual(self.kind(text), SP.LANDING)

    def test_a_count_of_something_else_or_pages_that_are_not_the_sites_stay_one_page(self):
        for text in self.NOT_SEVERAL:
            with self.subTest(text=text):
                self.assertIsNone(SP.asks_for_pages(text))
                self.assertEqual(self.kind(text), SP.LANDING)

    def test_one_page_per_item_is_a_count_of_pages_not_a_single_page(self):
        # review of #645, S-2: the single-page statement does not swallow "one page per service" / "עמוד אחד לכל שירות"
        for text in ('one page per service, an about page and a contact page', 'עמוד אחד לכל שירות, עמוד אודות ועמוד צור קשר'):
            with self.subTest(text=text):
                self.assertEqual(SP.asks_for_pages(text), 'pages named: about, contact')

    REFUSED_OR_ELSEWHERE = (     # review of #645 (second round), S3: each is ONE page, said in he / en / ar
        'אתר למאפייה. בלי עמוד אודות ובלי עמוד צור קשר', 'אתר למאפייה, ללא עמוד אודות וללא עמוד גלריה',
        'a bakery website, no about page and no contact page please', 'a bakery site without an about page or a contact page',
        "a site for my bakery, we don't need a gallery page or a menu page", 'a site for my bakery. no need for a blog page',
        'موقع لمخبز. بدون صفحة من نحن وبدون صفحة اتصل بنا', 'موقع لمخبز بدون صفحة المعرض ولا صفحة المدونة',
        'a site for my bakery. we already have a gallery page and a menu page on instagram',
        'a site for my bakery. link the footer to our blog page and our shop page on etsy',
        'אתר למאפייה. כבר יש לנו עמוד גלריה ועמוד תפריט באינסטגרם', 'אתר למאפייה, עמוד חנות ועמוד בלוג באטסי',
        'موقع لمخبز. لدينا بالفعل صفحة المعرض وصفحة القائمة على انستغرام',
    )
    WANTED_BESIDES_A_REFUSAL = (    # a refusal removes ITS page only; the pages still wanted are still several
        'a bakery website with home, menu and about pages but no contact page',
        'אתר למאפייה עם עמוד בית, עמוד תפריט ועמוד אודות, בלי עמוד גלריה',
        'a site with an about page and a menu page. we already have a gallery page on instagram',
        'موقع لمخبز مع صفحة من نحن وصفحة المعرض وصفحة اتصل بنا',
    )

    def test_a_page_the_customer_refuses_or_says_exists_elsewhere_is_not_a_page_of_the_site(self):
        for text in self.REFUSED_OR_ELSEWHERE:
            with self.subTest(text=text):
                self.assertIsNone(SP.asks_for_pages(text))
                self.assertEqual(self.kind(text), SP.LANDING)

    def test_the_pages_still_wanted_beside_a_refusal_are_still_several(self):
        for text in self.WANTED_BESIDES_A_REFUSAL:
            with self.subTest(text=text):
                self.assertNotEqual(self.kind(text), SP.LANDING)

    SEVERAL_DESPITE_A_PLATFORM_OR_ALREADY = (     # review of #645 (round 3), S3 false negatives: each asks for several pages
        'I need home, about and contact pages, with a google map on the contact page',
        'I want home, about and contact pages with a whatsapp button',
        'I want home, about and contact pages and a link to our instagram',
        'אני צריך עמודים: בית, אודות וצור קשר, עם קישור לאינסטגרם',
        'I already have a logo, and I need home, about and contact pages',
        'כבר יש לנו לוגו ואנחנו צריכים עמודי בית, אודות וצור קשר',
        'I need home, about, and contact pages for my yelp-rated restaurant',
        'I need home, about and contact pages. We already have a facebook page.',
    )

    def test_a_platform_or_an_already_that_is_not_about_the_page_does_not_drop_the_pages(self):
        for text in self.SEVERAL_DESPITE_A_PLATFORM_OR_ALREADY:
            with self.subTest(text=text):
                self.assertNotEqual(self.kind(text), SP.LANDING)

    def test_one_page_per_item_is_several_pages_through_the_route_not_the_landing(self):
        # before: kind_for matched the one-page words first ("one page", "עמוד אחד"), so the route answered LANDING
        for text in ('one page per service, an about page and a contact page', 'one page per service',
                     'עמוד אחד לכל שירות, עמוד אודות ועמוד צור קשר', 'עמוד אחד לכל שירות', 'صفحة واحدة لكل خدمة'):
            with self.subTest(text=text):
                self.assertNotEqual(self.kind(text), SP.LANDING)
        self.assertEqual(self.kind('one page for my bakery'), SP.LANDING)       # the plain one-page request is unchanged

    def test_one_page_or_a_lone_page_name_stays_the_landing(self):
        for text in ('a landing page for my bakery', 'I need a home page for my shop', 'אתר עם עמוד אחד', 'a site with 1 page',
                     'a 1-page website', 'עמוד הבית של העסק ודף פייסבוק', 'the home page and the homepage'):
            with self.subTest(text=text):
                self.assertEqual(self.kind(text), SP.LANDING)


class OnePage(unittest.TestCase):
    def test_a_page_without_a_site_carries_nothing_of_a_site(self):
        doc, _ = L.page(copy.deepcopy(D.CONTENT), C.build(D.BRIEF_DESIGN))
        self.assertEqual([m for m in SITE_MARKS if m in doc], [])
        self.assertIn('<a class="brand" href="#top">', doc)
        self.assertIn('<nav class="nav" aria-label="ניווט ראשי"><a href="#services">', doc)

    def test_the_site_rules_are_in_the_stylesheet_and_purged_from_a_one_page_site(self):
        self.assertIn('.menu--sheet nav', L.CSS)
        self.assertIn('.nav a.is-current', L.CSS)
        _, _, _, pages, _, _ = site()
        self.assertIn('.nav a.is-current', pages['index.html'])
        self.assertIn('.page-name', pages['about.html'])


class TheStructureGate(unittest.TestCase):
    def setUp(self):
        self.content, self.contract, self.plan, self.pages, self.files, self.absent = site()

    def test_the_rendered_site_is_its_plan(self):
        report = SP.check_site(self.files, self.plan, absent=self.absent, images=SP.planned_images(self.content, self.plan))
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['pages'], ['about.html', 'contact.html', 'index.html', 'services.html'])
        self.assertGreater(report['links'], 40)

    def test_a_planned_page_that_is_not_there_is_named(self):
        del self.files['public/about.html']
        found = findings(self.files, self.plan, self.absent)
        self.assertIn('about.html: the plan has this page and the site does not', found)
        self.assertTrue(any('the link "about.html" leads to no file of the site' in f for f in found))

    def test_a_page_the_plan_does_not_have_is_named(self):
        self.files['public/blog.html'] = '<html></html>'
        self.assertEqual(findings(self.files, self.plan, self.absent),
                         ['blog.html: the site has this page and the plan does not'])
        self.assertEqual(findings(self.files, self.plan, self.absent, extra_pages=('blog.html',)), [])

    def test_a_menu_without_one_of_the_pages_is_named(self):
        self.files['public/index.html'] = self.files['public/index.html'].replace('<a href="about.html">על המשרד</a>', '', 1)
        found = findings(self.files, self.plan, self.absent)
        self.assertEqual(len(found), 1)
        self.assertIn("index.html: the header links ['index.html', 'services.html', 'contact.html']", found[0])

    def test_a_page_that_marks_another_page_as_current_is_named(self):
        html = self.files['public/about.html']
        html = html.replace('<a href="about.html" class="is-current" aria-current="page">', '<a href="about.html">')
        html = html.replace('<a href="index.html">בית</a><a href="services.html">',
                            '<a href="index.html" class="is-current" aria-current="page">בית</a><a href="services.html">')
        found = findings({**self.files, 'public/about.html': html}, self.plan, self.absent)
        self.assertEqual(len(found), 3)                                            # the header, the sheet, the footer
        self.assertIn("about.html: the header marks ['index.html'] as the current page, not about.html", found)

    def test_a_link_to_an_anchor_its_page_does_not_have_is_named(self):
        self.files['public/services.html'] = self.files['public/services.html'].replace('id="process"', 'id="steps"')
        found = findings(self.files, self.plan, self.absent)
        self.assertIn('index.html: the link "services.html#process" names an anchor that services.html does not have', found)
        self.assertIn("services.html: the planned section 'process' is not on the page", found)

    def test_a_second_h1_or_none_is_named(self):
        html = self.files['public/contact.html']
        two = findings({**self.files, 'public/contact.html': html.replace('<h2 class="title"', '<h1 class="title"', 1)},
                       self.plan, self.absent)
        self.assertEqual(two, ['contact.html: 2 h1 headings; a page has exactly one'])
        none = findings({**self.files, 'public/contact.html': html.replace('<h1 class="page-name">', '<p class="page-name">')},
                        self.plan, self.absent)
        self.assertEqual(none, ['contact.html: 0 h1 headings; a page has exactly one'])

    def test_two_pages_with_one_title_are_named(self):
        html = re.sub(r'<title>.*?</title>', '<title>תחומי התמחות – כהן ושות׳</title>', self.files['public/about.html'])
        found = findings({**self.files, 'public/about.html': html}, self.plan, self.absent)
        self.assertEqual(len(found), 1)
        self.assertIn('its title is the title of', found[0])

    def test_a_planned_picture_that_is_not_on_its_page_is_named(self):
        content = copy.deepcopy(D.CONTENT)
        content['about']['image'] = {'src': '148ai-asset://story', 'alt': 'המשרד'}
        content['hero']['image'] = {'src': '148ai-asset://hero', 'alt': 'חזית המשרד'}
        content, _, plan, pages, files, absent = site(content)
        images = SP.planned_images(content, plan)
        self.assertEqual(sorted((i['place'], i['file']) for i in images),
                         [('about', 'about.html'), ('about', 'index.html'), ('hero', 'index.html')])
        self.assertEqual(findings(files, plan, absent, images=images), [])
        files['public/about.html'] = files['public/about.html'].replace('src="148ai-asset://story"', 'src="148ai-asset://other"')
        self.assertEqual(findings(files, plan, absent, images=images),
                         ['about.html: the planned about picture is not on the page (148ai-asset://story)'])
        # after the repository transform a picture's address is not the renderer's: the pictures are counted, not matched
        self.assertEqual(findings(files, plan, absent, images=None), [])

    def test_a_section_the_library_said_it_left_out_is_not_a_finding(self):
        files = dict(self.files)
        files['public/services.html'] = re.sub(r'(?s)<section class="section[^"]*" id="cta".*?</section>', '',
                                               files['public/services.html'])
        self.assertEqual(findings(files, self.plan, self.absent),
                         ["services.html: the planned section 'cta' is not on the page"])
        self.assertEqual(findings(files, self.plan, {**self.absent, 'services.html': ['cta']}), [])


if __name__ == '__main__':
    unittest.main()
