"""The crew's page keeps every fact visible, in a real browser, on a desktop and on a phone (the owner's order of 2026-12-11).

css_guard.py refuses the stylesheets it can read as hiding a fact. A guard reads text; this test reads the page as a visitor
sees it. The page is the real crew build (the real generator, section library and guard; a recorded stub developer, see
tests/site_crew_stub.py), opened in Chromium at 1440x900 and 390x800. Every fact of the fact sheet (phone, e-mail, address,
hours, price: content/facts.json `spans`) is carried by one or more elements; an element carries a fact when it is the
innermost one whose text holds it. A carrier is VISIBLE when no ancestor is display:none or visibility:hidden, the
opacity left is at least 0.3, its text is not transparent or under 6px, it has a box, it is not clipped away by an
ancestor, it is on the page, and the browser puts it (or something it holds or sits in) at its own centre point.

Two checks per viewport:
  1. every fact has at least one visible carrier;
  2. every carrier that is visible on the page with the library's base layer alone (design_css='') is still visible with the
     developer's layer: the developer may restyle a fact, never take away one the visitor could see.
And the control: a stylesheet the guard cannot read as hiding (a 1px-high clipped box) IS caught here, so a green result
means the check looks, not that it cannot fail.

Browser tests run one at a time on this machine (/tmp/browser.lock, CLAUDE.md section 8a)."""
import json
import re
import unittest

from omni_prod.site_content import agents as A
from omni_prod.site_content import css_guard as G
from omni_prod.site_content import page_developer as PD
from omni_prod.site_content import render as R
from tests import site_crew_stub as stub
from tests.test_site_crew_brief import good_brief
from tests.test_site_crew_route import build

VIEWPORTS = {'desktop': (1440, 900), 'phone': (390, 800)}

CARRIERS = """(spans) => {
  const norm = t => t.replace(/\\u00a0/g, ' ').replace(/\\s+/g, ' ').trim();
  const alpha = c => { const m = c.match(/rgba?\\(([^)]+)\\)/); if (!m) return 1; const p = m[1].split(/[ ,\\/]+/); return p.length > 3 ? parseFloat(p[3]) : 1; };
  const out = [];
  const all = [...document.body.querySelectorAll('*')].filter(e => !['SCRIPT','STYLE','SVG','PATH'].includes(e.tagName.toUpperCase()));
  for (const span of spans) {
    const want = norm(span);
    let n = 0;
    for (const el of all) {
      if (!norm(el.textContent).includes(want)) continue;
      if ([...el.children].some(c => norm(c.textContent).includes(want))) continue;     // not the innermost
      n += 1;
      el.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});      // not the page's smooth scrolling: the box is read at once
      const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
      let why = '';
      let opacity = 1;
      for (let a = el; a; a = a.parentElement) {       // up to and including <html>: a rule on the page itself reaches every fact
        const s = getComputedStyle(a);
        if (s.display === 'none') { why = 'display:none on ' + (a.className || a.tagName); break; }
        if (s.visibility !== 'visible') { why = 'visibility:' + s.visibility; break; }
        if ((s.maskImage || s.webkitMaskImage || 'none') !== 'none') { why = 'mask on ' + (a.className || a.tagName); break; }
        for (const ps of ['::before', '::after']) {      // a pseudo-element cannot be hit-tested: its style is read
          const q = getComputedStyle(a, ps);
          if (q.content === 'none' || q.content === 'normal' || q.display === 'none') continue;
          if (q.position === 'fixed' || (q.position === 'absolute' && (alpha(q.backgroundColor) > 0.3 || q.boxShadow !== 'none'))) {
            why = 'overlay ' + ps + ' on ' + (a.className || a.tagName);
          }
        }
        if (why) break;
        opacity *= parseFloat(s.opacity);
        if (a !== el && (s.overflow !== 'visible' || s.overflowX !== 'visible' || s.overflowY !== 'visible')) {
          const b = a.getBoundingClientRect();
          const w = Math.max(0, Math.min(r.right, b.right) - Math.max(r.left, b.left));
          const h = Math.max(0, Math.min(r.bottom, b.bottom) - Math.max(r.top, b.top));
          if (r.width * r.height > 0 && w * h < 0.5 * r.width * r.height) { why = 'clipped by ' + (a.className || a.tagName); break; }
        }
      }
      if (!why && opacity < 0.3) why = 'opacity ' + opacity.toFixed(2);
      if (!why && (r.width < 6 || r.height < 6)) why = 'no box (' + Math.round(r.width) + 'x' + Math.round(r.height) + ')';
      if (!why && parseFloat(cs.fontSize) < 6) why = 'font-size ' + cs.fontSize;
      if (!why) {
        if (alpha(cs.color) < 0.3 || alpha(cs.webkitTextFillColor) < 0.3) why = 'transparent text';
      }
      if (!why && (r.right <= 0 || r.left >= document.documentElement.clientWidth)) why = 'off the page';
      if (!why) {
        const px = r.left + r.width / 2, py = r.top + r.height / 2;
        const top = px < 0 || py < 0 || px >= innerWidth || py >= innerHeight ? null : document.elementFromPoint(px, py);
        if (!top || !(el.contains(top) || top.contains(el))) why = top ? 'covered by ' + (top.className || top.tagName) : 'outside the window at ' + Math.round(px) + ',' + Math.round(py) + ' after scrolling';
      }
      out.push({span, n, visible: !why, why});
    }
  }
  return out;
}"""


def offline(html: str) -> str:
    return re.sub(r'<link[^>]+(fonts\.g|assets/)[^>]*>', '', html)


class EveryFactIsVisible(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:  # pragma: no cover
            raise unittest.SkipTest('playwright is required to open the page')
        cls.sync_playwright = staticmethod(sync_playwright)
        cls.engine, cls.gw, cls.files = build()
        cls.crew = cls.files[R.PAGE]
        facts = json.loads(cls.files[R.FACTS_JSON])
        cls.spans = facts['spans']
        doc = json.loads(cls.files[R.SITE_JSON])['document']
        cls.base = A._render_site(doc, cls.engine.site_sheet, cls.engine.site_route, '').html      # the base layer alone

    def carriers(self, html):
        out = {}
        with self.sync_playwright() as p:
            browser = p.chromium.launch()
            for name, (w, h) in VIEWPORTS.items():
                page = browser.new_page(viewport={'width': w, 'height': h})
                page.set_content(offline(html))
                page.wait_for_timeout(600)
                out[name] = page.evaluate(CARRIERS, self.spans)
                page.close()
            browser.close()
        return out

    def test_every_fact_has_a_visible_carrier_on_both_viewports(self):
        got = self.carriers(self.crew)
        for name, items in got.items():
            for span in self.spans:
                mine = [i for i in items if i['span'] == span]
                self.assertTrue(mine, f'{name}: nothing on the page carries {span!r}')
                self.assertTrue(any(i['visible'] for i in mine), f'{name}: {span!r} is on the page and nobody can see it: '
                                                                  f'{[i["why"] for i in mine]}')

    def test_the_developer_took_nothing_away_that_the_base_layer_showed(self):
        crew, base = self.carriers(self.crew), self.carriers(self.base)
        for name in VIEWPORTS:
            shown = {(i['span'], i['n']) for i in base[name] if i['visible']}
            self.assertTrue(shown, f'{name}: the base page shows no fact at all: the check is not looking')
            lost = sorted((i['span'], i['n'], i['why']) for i in crew[name] if (i['span'], i['n']) in shown and not i['visible'])
            self.assertEqual(lost, [], f'{name}: the developer\'s layer hides what the base layer showed')
            self.assertEqual({(i['span'], i['n']) for i in crew[name]}, {(i['span'], i['n']) for i in base[name]})

    def test_the_check_catches_a_hiding_the_guard_cannot_read(self):
        # a one-pixel-wide clipped box (the guard reads the one-pixel-high form since the third review): no property the guard calls hiding, and a visitor sees nothing of the price
        sneaky = '.hero-note{width:1px;overflow:hidden;white-space:nowrap}'
        self.assertEqual([p['code'] for p in G.check(sneaky, brief=good_brief(), fact_hooks=G.fact_hooks(self.crew, self.spans))], [])
        css = {**stub.all_styles(), 'opening': stub.STYLE['opening'] + sneaky}
        doc = json.loads(self.files[R.SITE_JSON])['document']
        html = A._render_site(doc, self.engine.site_sheet, self.engine.site_route, PD.assemble(css)).html
        got = self.carriers(html)
        for name in VIEWPORTS:
            hidden = [i for i in got[name] if i['span'] == '250 ₪' and not i['visible']]
            self.assertTrue(hidden, f'{name}: the browser check did not notice the price was clipped away')


    def test_the_check_sees_the_page_itself_a_mask_and_a_pseudo_element_overlay(self):
        """Review of #737: the guard refuses each of these (hides_page, hides_fact, overlay); the browser check must see them too, for a
        stylesheet the guard would one day let through."""
        for label, css_text, code in (
                ('html', 'html{opacity:0.05}', 'hides_page'),
                ('mask', '.hero-note{mask-image:linear-gradient(transparent,transparent);-webkit-mask-image:linear-gradient(transparent,transparent)}', 'hides_fact'),
                ('overlay', '.hero-note{position:relative}.hero-note::after{content:"";position:absolute;inset:0;background:var(--color-bg)}', 'overlay')):
            with self.subTest(label):
                found = [p['code'] for p in G.check(css_text, brief=good_brief(), fact_hooks=G.fact_hooks(self.crew, self.spans))]
                self.assertIn(code, found)
                css = {**stub.all_styles(), 'opening': stub.STYLE['opening'] + css_text}
                doc = json.loads(self.files[R.SITE_JSON])['document']
                html = A._render_site(doc, self.engine.site_sheet, self.engine.site_route, PD.assemble(css)).html
                got, base = self.carriers(html), self.carriers(self.crew)
                for name in VIEWPORTS:
                    shown = {(i['span'], i['n']) for i in base[name] if i['visible']}
                    hidden = [i for i in got[name] if (i['span'], i['n']) in shown and not i['visible']]
                    self.assertTrue(hidden, f'{name}: the browser check did not notice the {label}')


# the size of the opening headline, the space above the second section, the corner and the shadow of the form, and what runs off the page
LANGUAGE = """() => {
  const px = (el, p) => parseFloat(getComputedStyle(el)[p]), form = document.querySelector('.form'), h1 = document.querySelector('h1');
  const sections = [...document.querySelectorAll('.section')];
  return {h1: px(h1, 'fontSize'), space: px(sections[0], 'paddingTop'), corner: px(form, 'borderTopLeftRadius'),
          shadow: getComputedStyle(form).boxShadow !== 'none', dir: getComputedStyle(h1).direction,
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth};
}"""
# the smaller side of everything a finger can press
TARGETS = """() => [...document.querySelectorAll('a,button,input:not([type=hidden]),select,textarea,summary')]
  .map(e => e.getBoundingClientRect()).filter(r => r.width && r.height).map(r => Math.min(r.width, r.height))"""
SIZES = {'desktop': (1440, 900), 'tablet': (768, 1024), 'mobile': (390, 844)}


class TheThreeDesignLanguages(unittest.TestCase):
    """Track E08: three briefs and ONE stylesheet (tests/design_language_briefs.py), opened at three sizes. With the flag off the three
    pages share their spaces, corners and shadows; with it they do not, and none of them runs off the screen."""

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:  # pragma: no cover
            raise unittest.SkipTest('playwright is required to measure the three pages')
        cls.sync_playwright = staticmethod(sync_playwright)

    def measured(self, flag):
        from tests import design_language_briefs as B
        from tests.test_design_language import build as language_build
        pages = {name: language_build(name, flag=flag)[2][R.PAGE] for name in B.REQUESTS}
        out = {}
        with self.sync_playwright() as p:
            browser = p.chromium.launch()
            for size, (w, h) in SIZES.items():
                for name, html in pages.items():
                    page = browser.new_page(viewport={'width': w, 'height': h})
                    page.set_content(offline(html))
                    page.wait_for_timeout(300)
                    out[size, name] = page.evaluate(LANGUAGE)
                    page.close()
            browser.close()
        return out

    def test_three_briefs_measure_differently_at_every_size_and_none_overflows(self):
        got = self.measured('owner')
        for size in SIZES:
            mine = {name: m for (s, name), m in got.items() if s == size}
            self.assertEqual(len({m['h1'] for m in mine.values()}), 3, f'{size}: two briefs share a headline size: {mine}')
            self.assertEqual(len({(m['h1'], m['space'], m['corner'], m['shadow']) for m in mine.values()}), 3)
            self.assertEqual({m['corner'] for m in mine.values()}, {0, 20}, size)
            self.assertEqual(sum(m['shadow'] for m in mine.values()), 1, size)
            self.assertEqual({m['dir'] for m in mine.values()}, {'rtl'})
            self.assertLessEqual(max(m['overflow'] for m in mine.values()), 0, f'{size}: a page runs off the screen')

    def test_no_touch_target_gets_smaller_in_any_type_and_density(self):
        """The size of a control depends on the type and the density only: all nine pairs, at three sizes, against the page with no
        language. A target under 44px that is already so without a language is a finding of the visual check, not of this change."""
        from omni_prod import design_system as DS
        from tests import design_language_briefs as B
        from tests.test_design_language import build as language_build
        pages = {'plain': language_build(B.GYM, flag='off')[2][R.PAGE]}
        for kind in DS.LANGUAGE['type']:
            for density in DS.LANGUAGE['density']:
                picks = {**B.LANGUAGES[B.GYM], 'type': kind, 'density': density}
                pages[kind, density] = language_build(B.GYM, answer=[{**B.brief(B.GYM), 'language': picks}])[2][R.PAGE]
        with self.sync_playwright() as p:
            browser = p.chromium.launch()
            for size, (w, h) in SIZES.items():
                got = {}
                for name, html in pages.items():
                    page = browser.new_page(viewport={'width': w, 'height': h})
                    page.set_content(offline(html))
                    page.wait_for_timeout(100)
                    got[name] = page.evaluate(TARGETS)
                    page.close()
                self.assertGreater(len(got['plain']), 10, f'{size}: the check is not looking')
                for name, sides in got.items():
                    self.assertEqual(len(sides), len(got['plain']))
                    worse = [(a, b) for a, b in zip(sides, got['plain']) if a < 44 and a < b - 0.1]
                    self.assertEqual(worse, [], f'{size} {name}: a target got smaller')
            browser.close()

    def test_with_the_flag_off_the_three_share_spaces_corners_and_shadows(self):
        got = self.measured('off')
        for size in SIZES:                     # not the headline: a hero layout of its own already picks another step on a narrow screen
            mine = {(m['space'], m['corner'], m['shadow']) for (s, _), m in got.items() if s == size}
            self.assertEqual(len(mine), 1, f'{size}: {mine}')


if __name__ == '__main__':
    unittest.main()
