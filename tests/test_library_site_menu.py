"""The section library's menu is a drawer on a phone, and its header shrinks and marks the section on screen on a computer
(the owner, 2026-12-04, PR-5 of the content-site design plan).

Before: the phone's menu was a `<details>` panel that opened under the header (measured 390x457) with no transition, no
dimmed backdrop and no scroll lock -- a panel, not a drawer. Now vendor/menu.js (a file 148AI writes, listed with its
sha256 in vendor/manifest.json, loaded deferred like every other open resource) turns that same `<details>` into a drawer
that slides in from the inline-start side (the right in Hebrew), dims the page, locks its scroll, keeps the keyboard focus
inside, and closes on Escape, its own button, the backdrop and a tap on a link. Without the script the `<details>` is still
a working menu (progressive enhancement). On a computer the header shrinks once the page is scrolled and the menu marks
the section being read (IntersectionObserver). Motion is CSS with the contract's tokens, and none of it under
prefers-reduced-motion.

Every page here is the real path: `section_library.page()` of the owner's law-firm brief, the vendored files the page names
written beside it as the built site holds them (open_resources.site_files), opened from files in Chromium. The library
writes Hebrew only (warehouse 129), so the English left-to-right page is that same page with `lang="en" dir="ltr"` on <html>:
what is under test is the direction, which only the <html> attribute carries."""
import os
import re
import tempfile
import unittest

from omni_prod import section_library as L
from omni_prod.g_apple import static
from omni_prod.section_library import demo_law_firm as D
from omni_prod.section_library import open_resources as OR
from tests.test_site_content_engine import CHROMIUM

WIDTHS = (390, 320)
DIRECTIONS = (('rtl', 'he-IL'), ('ltr', 'en-US'))
HEIGHT = 844
INSTANT = "{top: %d, behavior: 'instant'}"
SETTLED = """() => { const m = document.querySelector('details.menu'); if (!m.hasAttribute('data-open')) return false;
  const t = getComputedStyle(m.querySelector('nav')).transform; return t === 'none' || t === 'matrix(1, 0, 0, 1, 0, 0)'; }"""
CLOSED = "() => !document.querySelector('details.menu').open"
INSIDE = "() => document.querySelector('details.menu nav').contains(document.activeElement)"


@unittest.skipUnless(CHROMIUM, 'the drawer is measured in a local Chromium (playwright)')
class TheMenuInChromium(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        contract = D.build()[1]
        doc = L.page(D.CONTENT, contract)[0]
        if 'assets/menu.js' not in doc:
            raise AssertionError('the page does not load the menu script')
        doc = re.sub(r'<link[^>]+fonts\.g[^>]+>', '', doc)                  # offline: the fallback font, same layout rules
        cls.dir = tempfile.TemporaryDirectory()
        cls.urls = {}
        for direction, html in (('rtl', doc), ('ltr', doc.replace('lang="he" dir="rtl"', 'lang="en" dir="ltr"', 1))):
            if direction == 'ltr' and html == doc:
                raise AssertionError('the page no longer carries lang="he" dir="rtl" on <html>')
            root = os.path.join(cls.dir.name, direction)
            os.makedirs(os.path.join(root, 'assets'))
            with open(os.path.join(root, 'index.html'), 'w', encoding='utf-8') as fh:
                fh.write(html)
            for path, text in OR.site_files(html).items():                   # the vendored files, hash-checked, as a built site has them
                with open(os.path.join(root, 'assets', path.rsplit('/', 1)[-1]), 'w', encoding='utf-8') as fh:
                    fh.write(text)
            cls.urls[direction] = 'file://' + os.path.join(root, 'index.html')
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls._pw.stop()
        cls.dir.cleanup()

    def phone(self, direction, locale, width, mobile=True, **kw):
        ctx = self.browser.new_context(viewport={'width': width, 'height': HEIGHT}, is_mobile=mobile, has_touch=mobile,
                                       locale=locale, **kw)
        pg = ctx.new_page()
        self.errors = []
        pg.on('pageerror', lambda e: self.errors.append(str(e)))
        pg.goto(self.urls[direction])
        return ctx, pg

    def combos(self):
        for width in WIDTHS:
            for direction, locale in DIRECTIONS:
                yield width, direction, locale

    def tap(self, pg, selector):
        """A real pointer press at the element's centre. Playwright's own click() first scrolls the element into view, and
        for an element in a sticky header Chromium scrolls the page back to the header's place in the flow (the top)."""
        box = pg.locator(selector).bounding_box()
        pg.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)

    def opened(self, pg):
        self.tap(pg, 'details.menu summary')
        pg.wait_for_function(SETTLED)

    # ---- closed ------------------------------------------------------------------------------------------------------

    def test_a_closed_menu_takes_no_place_and_the_production_visual_check_finds_nothing(self):
        from omni_prod import visual_qa as VQ
        audit_js = re.search(r'AUDIT = r"""(.*?)"""', VQ.SCRIPT, re.S).group(1)
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                ctx, pg = self.phone(direction, locale, width)
                state = pg.evaluate("""() => { const m = document.querySelector('details.menu'), n = m.querySelector('nav');
                    const s = m.querySelector('summary').getBoundingClientRect();
                    return {drawer: m.hasAttribute('data-drawer'), open: m.open, nav: getComputedStyle(n).display,
                            backdrop: m.querySelector('[data-menu-backdrop]').checkVisibility(),
                            expanded: m.querySelector('summary').getAttribute('aria-expanded'),
                            controls: m.querySelector('summary').getAttribute('aria-controls'), navId: n.id,
                            wide: document.documentElement.scrollWidth - window.innerWidth, summary: [s.width, s.height]}; }""")
                self.assertEqual({k: state[k] for k in ('drawer', 'open', 'nav', 'backdrop', 'expanded', 'wide')},
                                 {'drawer': True, 'open': False, 'nav': 'none', 'backdrop': False, 'expanded': 'false', 'wide': 0})
                self.assertEqual(state['controls'], state['navId'])
                self.assertTrue(state['navId'])
                self.assertGreaterEqual(min(state['summary']), 44)
                if width == VQ.VIEWPORTS['mobile']['width']:                   # the production check's own phone width
                    pg.wait_for_timeout(1200)                                  # the production audit's settle time
                    found = [f"{x['kind']} {x['at']} {x['detail']}" for x in pg.evaluate(audit_js, True)['findings']
                             if x['kind'] in VQ.DEFAULT_ENFORCED]
                    self.assertEqual(found, [])
                self.assertEqual(self.errors, [])
                ctx.close()

    # ---- open --------------------------------------------------------------------------------------------------------

    def test_the_drawer_slides_in_from_the_inline_start_side_over_a_dimmed_page(self):
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                ctx, pg = self.phone(direction, locale, width)
                self.opened(pg)
                box = pg.evaluate("""() => { const m = document.querySelector('details.menu'), r = m.querySelector('nav').getBoundingClientRect();
                    const b = m.querySelector('[data-menu-backdrop]'), bs = getComputedStyle(b);
                    return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, vw: window.innerWidth, vh: window.innerHeight,
                            dim: bs.backgroundColor, opacity: bs.opacity, covers: [b.getBoundingClientRect().width, b.getBoundingClientRect().height],
                            expanded: m.querySelector('summary').getAttribute('aria-expanded'),
                            controls: document.getElementById(m.querySelector('summary').getAttribute('aria-controls')) === m.querySelector('nav')}; }""")
                if direction == 'rtl':                      # Hebrew: from the right
                    self.assertLessEqual(abs(box['right'] - box['vw']), 1, box)
                    self.assertGreater(box['left'], 0, box)
                else:                                       # English: from the left
                    self.assertLessEqual(abs(box['left']), 1, box)
                    self.assertLess(box['right'], box['vw'], box)
                self.assertLessEqual(box['right'] - box['left'], box['vw'] * 0.86 + 1, box)    # the page stays in view beside it
                self.assertEqual((round(box['top']), round(box['bottom'])), (0, box['vh']))
                self.assertEqual(box['opacity'], '1')
                self.assertNotIn(box['dim'], ('rgba(0, 0, 0, 0)', 'transparent'))
                self.assertEqual(box['covers'], [box['vw'], box['vh']])
                self.assertEqual((box['expanded'], box['controls']), ('true', True))
                self.assertEqual(self.errors, [])
                ctx.close()

    def test_the_panel_is_the_contracts_primary_colour_with_text_that_reads_on_it(self):
        def lum(rgb):
            c = [v / 255 for v in rgb]
            c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        ctx, pg = self.phone('rtl', 'he-IL', 390)
        self.opened(pg)
        got = pg.evaluate("""() => { const n = document.querySelector('details.menu nav'), rgb = s => s.match(/\\d+/g).slice(0, 3).map(Number);
            const root = getComputedStyle(document.documentElement);
            const probe = document.createElement('i'); document.body.appendChild(probe);
            const tok = name => { probe.style.color = 'var(' + name + ')'; return rgb(getComputedStyle(probe).color); };
            const out = {bg: rgb(getComputedStyle(n).backgroundColor), primary: tok('--color-primary'), onPrimary: tok('--color-on-primary'),
              links: [...n.querySelectorAll('a')].map(a => rgb(getComputedStyle(a).color)),
              close: rgb(getComputedStyle(n.querySelector('[data-menu-close]')).color)};
            probe.remove(); return out; }""")
        self.assertEqual(got['bg'], got['primary'])
        for fg in got['links'] + [got['close']]:
            self.assertEqual(fg, got['onPrimary'])
        hi, lo = sorted((lum(got['bg']), lum(got['onPrimary'])), reverse=True)
        self.assertGreaterEqual((hi + 0.05) / (lo + 0.05), 4.5)
        ctx.close()

    def test_every_control_in_the_drawer_is_at_least_44_css_px(self):
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                ctx, pg = self.phone(direction, locale, width)
                self.opened(pg)
                sizes = pg.evaluate("""() => [...document.querySelectorAll('details.menu nav a, details.menu nav button')].map(e => {
                    const r = e.getBoundingClientRect(); return [e.tagName, Math.round(r.width), Math.round(r.height)]; })""")
                self.assertEqual(len(sizes), 6)                              # five links and the close button
                self.assertEqual([s for s in sizes if min(s[1:]) < 44], [])
                ctx.close()

    def test_the_page_behind_the_drawer_does_not_scroll_and_scrolls_again_when_it_closes(self):
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                # a narrow window with a mouse: Chromium's phone emulation does not turn a wheel into a scroll, so a lock that is
                # missing could not be told from one that holds
                ctx, pg = self.phone(direction, locale, width, mobile=False)
                pg.evaluate('window.scrollTo(%s)' % (INSTANT % 300))
                self.opened(pg)
                locked = pg.evaluate("getComputedStyle(document.documentElement).overflow")
                pg.mouse.move(width // 2, HEIGHT // 2)
                pg.mouse.wheel(0, 600)
                pg.keyboard.press('End')                                       # the keyboard scrolls a page too
                pg.wait_for_timeout(300)
                held = pg.evaluate('window.scrollY')
                pg.keyboard.press('Escape')
                pg.wait_for_function(CLOSED)
                pg.mouse.wheel(0, 600)
                pg.keyboard.press('End')
                pg.wait_for_function('window.scrollY > 300')
                self.assertEqual((locked, held), ('hidden', 300))
                ctx.close()

    def test_focus_starts_in_the_drawer_and_never_leaves_it(self):
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                ctx, pg = self.phone(direction, locale, width)
                self.opened(pg)
                self.assertTrue(pg.evaluate(INSIDE))
                self.assertEqual(pg.evaluate('document.activeElement.hasAttribute("data-menu-close")'), True)
                outside = []
                for key in ['Tab'] * 14 + ['Shift+Tab'] * 14:                # past the last link and past the first
                    pg.keyboard.press(key)
                    if not pg.evaluate(INSIDE):
                        outside.append((key, pg.evaluate('document.activeElement.outerHTML.slice(0, 80)')))
                pg.evaluate("document.querySelector('main a, .site-footer a').focus()")      # a script moving focus out is pulled back
                self.assertEqual(outside, [])
                self.assertTrue(pg.evaluate(INSIDE))
                ctx.close()

    # ---- close -------------------------------------------------------------------------------------------------------

    def test_escape_closes_it_and_the_toggle_gets_the_focus_back(self):
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                ctx, pg = self.phone(direction, locale, width)
                self.opened(pg)
                pg.keyboard.press('Escape')
                pg.wait_for_function(CLOSED)
                after = pg.evaluate("""() => ({expanded: document.querySelector('details.menu summary').getAttribute('aria-expanded'),
                    focus: document.activeElement === document.querySelector('details.menu summary'),
                    lock: document.documentElement.hasAttribute('data-menu-lock'),
                    nav: getComputedStyle(document.querySelector('details.menu nav')).display})""")
                self.assertEqual(after, {'expanded': 'false', 'focus': True, 'lock': False, 'nav': 'none'})
                ctx.close()

    def test_the_close_button_and_the_backdrop_close_it(self):
        for width, direction, locale in self.combos():
            for how in ('button', 'backdrop'):
                with self.subTest(width=width, direction=direction, how=how):
                    ctx, pg = self.phone(direction, locale, width)
                    self.opened(pg)
                    if how == 'button':
                        self.tap(pg, 'details.menu [data-menu-close]')
                    else:                                                  # a tap on the page beside the drawer
                        pg.mouse.click(8 if direction == 'rtl' else width - 8, HEIGHT // 2)
                    pg.wait_for_function(CLOSED)
                    after = pg.evaluate("""() => ({expanded: document.querySelector('details.menu summary').getAttribute('aria-expanded'),
                        lock: document.documentElement.hasAttribute('data-menu-lock')})""")
                    self.assertEqual(after, {'expanded': 'false', 'lock': False})
                    ctx.close()

    def test_a_tap_on_a_link_closes_it_and_the_page_scrolls_to_the_section(self):
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                ctx, pg = self.phone(direction, locale, width)
                self.opened(pg)
                self.tap(pg, 'details.menu nav a[href="#about"]')
                pg.wait_for_function(CLOSED)
                pg.wait_for_function("""() => { const r = document.getElementById('about').getBoundingClientRect();
                    return window.scrollY > 300 && Math.abs(r.top) < 200; }""")
                self.assertEqual(pg.evaluate("""() => ({hash: location.hash, lock: document.documentElement.hasAttribute('data-menu-lock'),
                    expanded: document.querySelector('details.menu summary').getAttribute('aria-expanded')})"""),
                                 {'hash': '#about', 'lock': False, 'expanded': 'false'})
                ctx.close()

    # ---- without the script, and without motion ----------------------------------------------------------------------

    def test_without_the_script_the_details_is_still_a_menu(self):
        for direction, locale in DIRECTIONS:
            with self.subTest(direction=direction):
                ctx, pg = self.phone(direction, locale, 390, java_script_enabled=False)
                self.assertFalse(pg.locator('details.menu nav').is_visible())
                pg.click('details.menu summary')
                self.assertTrue(pg.locator('details.menu nav').is_visible())
                self.assertEqual(pg.locator('details.menu').get_attribute('data-drawer'), None)
                self.assertEqual(pg.locator('details.menu[open]').count(), 1)
                self.assertEqual(pg.locator('details.menu nav a').count(), 5)
                ctx.close()

    def test_under_reduced_motion_the_drawer_has_no_transition_and_closes_at_once(self):
        for width, direction, locale in self.combos():
            with self.subTest(width=width, direction=direction):
                ctx, pg = self.phone(direction, locale, width, reduced_motion='reduce')
                self.opened(pg)
                d = pg.evaluate("""() => [getComputedStyle(document.querySelector('details.menu nav')).transitionDuration,
                    getComputedStyle(document.querySelector('[data-menu-backdrop]')).transitionDuration]""")
                pg.keyboard.press('Escape')
                self.assertTrue(pg.evaluate(CLOSED))
                self.assertEqual(d, ['0s', '0s'])
                ctx.close()

    # ---- a computer --------------------------------------------------------------------------------------------------

    def desktop(self, direction, locale, **kw):
        ctx = self.browser.new_context(viewport={'width': 1440, 'height': 900}, locale=locale, **kw)
        pg = ctx.new_page()
        pg.goto(self.urls[direction])
        return ctx, pg

    def test_on_a_computer_the_header_shrinks_when_the_page_is_scrolled_and_nothing_below_it_moves(self):
        for direction, locale in DIRECTIONS:
            with self.subTest(direction=direction):
                ctx, pg = self.desktop(direction, locale)
                measure = """() => ({header: document.querySelector('.site-header').getBoundingClientRect().height,
                    flow: Math.round(document.querySelector('main').getBoundingClientRect().top + window.scrollY),
                    compact: document.querySelector('.site-header').hasAttribute('data-compact')})"""
                top = pg.evaluate(measure)
                pg.evaluate('window.scrollTo(%s)' % (INSTANT % 800))
                pg.wait_for_function("document.querySelector('.site-header').hasAttribute('data-compact')")
                pg.wait_for_function('h => document.querySelector(".site-header").getBoundingClientRect().height < h', arg=top['header'])
                small = pg.evaluate(measure)
                pg.evaluate('window.scrollTo(%s)' % (INSTANT % 0))
                pg.wait_for_function("!document.querySelector('.site-header').hasAttribute('data-compact')")
                pg.wait_for_function('h => document.querySelector(".site-header").getBoundingClientRect().height >= h', arg=top['header'])
                self.assertEqual((top['compact'], small['compact']), (False, True))
                self.assertLess(small['header'], top['header'])
                self.assertEqual(small['flow'], top['flow'])                # the page below keeps its place
                ctx.close()

    def test_the_nav_marks_the_section_on_screen(self):
        for direction, locale in DIRECTIONS:
            with self.subTest(direction=direction):
                ctx, pg = self.desktop(direction, locale)
                marked = "() => [...document.querySelectorAll('.nav a[aria-current]')].map(a => a.getAttribute('href') + ':' + a.getAttribute('aria-current'))"
                seen = {}
                for section in ('about', 'faq', 'contact'):
                    pg.evaluate("id => document.getElementById(id).scrollIntoView({behavior: 'instant', block: 'start'})", section)
                    pg.wait_for_function("id => !!document.querySelector('.nav a[href=\"#' + id + '\"][aria-current]')", arg=section)
                    seen[section] = pg.evaluate(marked)
                pg.evaluate('window.scrollTo(%s)' % (INSTANT % 0))
                pg.wait_for_function("!document.querySelector('.nav a[aria-current]')")
                self.assertEqual(seen, {s: [f'#{s}:location'] for s in ('about', 'faq', 'contact')})
                ctx.close()

    def test_under_reduced_motion_the_header_has_no_transition(self):
        ctx, pg = self.desktop('rtl', 'he-IL', reduced_motion='reduce')
        d = pg.evaluate("""() => ['.site-header', '.site-header .wrap', '.nav a'].map(s => getComputedStyle(document.querySelector(s)).transitionDuration)""")
        pg.evaluate('window.scrollTo(%s)' % (INSTANT % 800))
        pg.wait_for_function("document.querySelector('.site-header').hasAttribute('data-compact')")
        h = pg.evaluate("document.querySelector('.site-header .wrap').getBoundingClientRect().height")
        self.assertEqual(d, ['0s', '0s', '0s'])
        self.assertEqual(h, 56)                                             # 3.5rem at once, no tween
        ctx.close()


class TheMenuScriptIsAVendoredFile(unittest.TestCase):
    def test_it_is_in_the_manifest_loaded_deferred_and_not_inline(self):
        doc = L.page(D.CONTENT, D.build()[1])[0]
        self.assertIn('menu.js', OR.FILES)
        self.assertEqual(OR.FILES['menu.js']['licence'], '148AI')
        self.assertIn('<script src="assets/menu.js" defer></script>', doc)
        self.assertIn('<link rel="stylesheet" href="assets/menu.css">', doc)       # its style is a vendored file too: the page's own <style> stays small
        self.assertEqual({'public/assets/menu.js', 'public/assets/menu.css'} - set(OR.site_files(doc)), set())
        self.assertNotIn('data-menu-lock', doc.split('</style>', 1)[1])       # the drawer's behaviour is not in the page
        self.assertNotIn('data-menu-close', doc.split('</style>', 1)[1])
        self.assertLessEqual(len(doc), 45_000)                                 # preview_smoke.SERVED_CUT

    def test_the_menu_style_keeps_the_design_contracts_rules(self):
        # the style is in a linked file, which G-APPLE's static check (it reads the page's <style>) would never see: put it
        # through the same check as part of the page's own style
        contract = D.build()[1]
        doc = L.page(D.CONTENT, contract)[0]
        css = OR.read('menu.css')
        self.assertEqual(static.check(doc, contract), [])
        self.assertEqual(static.check(doc.replace('</style>', css + '</style>', 1), contract), [])
        self.assertIsNone(re.search(r'#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(', css))
        self.assertIsNone(re.search(r'(^|[;{\s])--[\w-]+\s*:', css))               # no custom property of its own
        self.assertEqual(set(re.findall(r'var\((--[\w-]+)\)', css)) - set(contract['tokens']), set())

    def test_a_page_without_a_menu_loads_no_menu_script(self):
        c = dict(D.CONTENT, nav=[])
        doc = L.page(c, D.build()[1])[0]
        self.assertNotIn('class="menu', doc)
        self.assertNotIn('menu.js', doc)
        self.assertNotIn('menu.css', doc)


SKETCH_CSP = re.search(r"_SKETCH_PAGE_HEADERS = \{\s*'Content-Security-Policy': \((.*?)\),\s*'X-Frame",
                       open(os.path.join(os.path.dirname(__file__), '..', 'omni_prod', 'investor_app.py'), encoding='utf-8').read(),
                       re.S)


class TheSketchPreviewLoadsNoFileOfTheSite(unittest.TestCase):
    """The sketch preview is served with `sandbox` and a CSP that admits no file of the site (investor_app
    _SKETCH_PAGE_HEADERS). A draft page therefore links neither menu.css nor menu.js and keeps the plain <details> menu;
    a link the CSP refuses is a console error that fails the product's own browser check."""

    def test_a_draft_page_links_no_menu_file_and_keeps_the_details_menu(self):
        doc = L.page(D.CONTENT, D.build()[1], draft={'ribbon': 'draft'})[0]
        self.assertIn('class="menu', doc)
        self.assertNotIn('menu.css', doc)
        self.assertNotIn('menu.js', doc)
        self.assertIn('assets/menu.css', L.page(D.CONTENT, D.build()[1])[0])     # the real page still has both

    @unittest.skipUnless(CHROMIUM, 'the console is read in a local Chromium (playwright)')
    def test_a_draft_page_under_the_sketch_csp_gives_no_console_refusal(self):
        from playwright.sync_api import sync_playwright
        self.assertIsNotNone(SKETCH_CSP, 'the sketch page headers moved: this test reads them from investor_app.py')
        csp = ''.join(re.findall(r'"([^"]*)"', SKETCH_CSP.group(1)))
        self.assertIn("default-src 'none'", csp)
        doc = re.sub(r'<link[^>]+fonts\.g[^>]+>', '', L.page(D.CONTENT, D.build()[1], draft={'ribbon': 'draft'})[0])
        files = OR.site_files(L.page(D.CONTENT, D.build()[1])[0])
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            pg = br.new_page()
            seen = []
            pg.on('console', lambda m: seen.append(m.text))

            def serve(route):
                url = route.request.url
                if url.endswith('/sketch'):
                    route.fulfill(status=200, body=doc, headers={'content-type': 'text/html; charset=utf-8',
                                                                  'content-security-policy': csp})
                else:
                    name = url.rsplit('/', 1)[-1]
                    body = next((t for k, t in files.items() if k.endswith(name)), '')
                    route.fulfill(status=200 if body else 404, body=body,
                                  headers={'content-type': 'text/css' if url.endswith('.css') else 'text/javascript'})
            pg.route('**/*', serve)
            pg.goto('http://platform.test/sketch')
            pg.wait_for_timeout(300)
            br.close()
        self.assertEqual([m for m in seen if 'Refused' in m or 'policy' in m.lower()], [])


if __name__ == '__main__':
    unittest.main()
