"""The motion pack of generated sites (owner order 2026-12-21: maximum animation; first on his account only). No browser: the pack's markup, CSS and
script are read as the page carries them, and the same page without the pack is compared byte for byte with what main built (the sha256 in
tests/fixtures/site_motion_main_pages.json, taken from origin/main 860535d before this change). What a real Chromium measures (computed transform and
opacity at known times, the counter's text, reduced motion, layout shift, console) is in scripts/site_motion_measure.py and the pull request."""
import copy
import hashlib
import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import section_library as L
from omni_prod import site_motion as SM
from omni_prod.section_library import demo_law_firm as D
from omni_prod.site_content import agents as A
from omni_prod.site_content import render as R
from omni_prod.skill_units.gate import WORKER_GATES, check as gate_check
from tests.test_site_content_render import PROMPT, contract as prod_contract, render as prod_render, visible

ROOT = Path(__file__).resolve().parent.parent
MAIN = json.loads((ROOT / 'tests' / 'fixtures' / 'site_motion_main_pages.json').read_text(encoding='utf-8'))
OWNER = 'usr_GCWlMxENgr9vpwph'
IMG = {'src': 'assets/hero.jpg', 'alt': 'משרד עורכי דין', 'width': 1600, 'height': 900}


def variants():
    base = copy.deepcopy(D.CONTENT)
    yield 'plain', base
    s = copy.deepcopy(base)
    s['motion'] = 'scroll'
    yield 'scroll', s
    for pl in ('full', 'fixed', None):
        v = copy.deepcopy(s)
        v['hero']['image'] = dict(IMG)
        if pl:
            v['placement'] = pl
        yield f'scroll_hero_{pl}', v


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class TestTheFlag(unittest.TestCase):
    def test_it_is_off_by_default_and_for_every_account(self):
        self.assertEqual(SM.site_motion_mode({}), 'off')
        self.assertFalse(SM.site_motion_enabled(OWNER, {}))
        self.assertFalse(SM.site_motion_enabled('usr_someone_else', {'OMNI_SITE_MOTION': 'owner'}))
        self.assertFalse(SM.site_motion_enabled(None, {'OMNI_SITE_MOTION': 'owner'}))

    def test_only_the_owner_account_with_the_flag_on(self):
        self.assertTrue(SM.site_motion_enabled(OWNER, {'OMNI_SITE_MOTION': 'owner'}))
        self.assertTrue(SM.site_motion_enabled(OWNER, {'OMNI_SITE_MOTION': ' Owner '}))
        self.assertFalse(SM.site_motion_enabled(OWNER, {'OMNI_SITE_MOTION': 'off'}))

    def test_an_unknown_value_raises_and_never_defaults(self):
        for bad in ('on', 'all', 'true', '1', 'owners', 'ownr'):
            with self.assertRaises(ValueError, msg=bad):
                SM.site_motion_mode({'OMNI_SITE_MOTION': bad})
            with self.assertRaises(ValueError, msg=bad):
                SM.site_motion_enabled(OWNER, {'OMNI_SITE_MOTION': bad})

    def test_a_typo_fails_the_owners_build_only_never_a_customers(self):
        self.assertFalse(SM.site_motion_enabled('usr_customer', {'OMNI_SITE_MOTION': 'typo'}))

    def test_it_reads_the_process_environment_when_none_is_given(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_MOTION': 'owner'}):
            self.assertTrue(SM.site_motion_enabled(OWNER))
            self.assertFalse(SM.site_motion_enabled('usr_x'))
        with mock.patch.dict(os.environ, {'OMNI_SITE_MOTION': 'bogus'}):
            with self.assertRaises(ValueError):
                SM.site_motion_enabled(OWNER)

    def test_no_other_account_is_named_in_the_module(self):
        source = (ROOT / 'omni_prod' / 'site_motion.py').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'usr_[A-Za-z0-9_]+', source), [])


def install_for(user: str, **env):
    """The content route installed on a real engine for this account (the same engine tests/test_site_content_agents.routed builds)."""
    from omni_prod import site_content as SC
    from omni_prod.autonomous_agents import ArchitectAgent, GeneratorAgent, RepairAgent
    from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
    from tests.test_site_content_engine import ScriptedGateway

    class Passing:
        def execute(self, *, repository, spec):
            return ExecutionReport(True, (), 'ok', tests_executed=5)

    gw = ScriptedGateway()
    engine = AutonomousProductEngine(architect=ArchitectAgent(gw), generator=GeneratorAgent(gw), repairer=RepairAgent(gw), executor=Passing(),
                                     max_repair_rounds=3, repair_ceiling=3)
    with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', **env}):
        return SC.install(engine, prompt=PROMPT, gateway=gw, request={'user_id': user}, year='2026')


class TestOtherAccountsAreMain(unittest.TestCase):
    """The page of any build without the pack is the page main builds: same bytes, whole document (HTML, CSS and every script in it)."""

    def test_the_library_pages_equal_what_main_built(self):
        _, ct, _ = D.build()
        for name, content in variants():
            with self.subTest(name):
                self.assertNotIn('motion_pack', content)
                self.assertEqual(sha(L.page(content, ct)[0]), MAIN['library_pages'][name])

    def test_the_owners_production_row_renders_as_main_without_the_pack(self):
        html, _ = prod_render()
        self.assertEqual(sha(html), MAIN['production_row_render'])
        for needle in ('data-mp', 'mp-kb', 'data-stagger', 'data-count', 'mp-tick', 'mp-final'):
            self.assertNotIn(needle, html)

    def test_an_explicit_false_is_the_same_as_none(self):
        ct = prod_contract()
        from omni_prod.site_content import facts as Fx
        from tests.test_site_content_render import ORDER, TITLES
        args = dict(expect_fp=ct['fingerprint'], direction='formal', year='2026', outline_titles=TITLES, order=ORDER, windows=())
        doc = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['scripted_content']
        sheet = Fx.fact_sheet(PROMPT)
        self.assertEqual(R.render(doc, sheet, ct, **args)[0], R.render(doc, sheet, ct, motion_pack=False, **args)[0])

    def test_the_route_asks_for_the_pack_only_when_the_owners_flag_set_it(self):
        from omni_prod.site_content import Route
        self.assertEqual(A._pack(Route('section_library', 'x')), {})
        r = Route('section_library', 'x')
        r.motion_pack = True
        self.assertEqual(A._pack(r), {'motion_pack': True})
        r.motion_pack = 'yes'          # anything but the True the owner's decision sets is not the pack
        self.assertEqual(A._pack(r), {})

    def test_the_route_carries_the_decision_by_account(self):
        for user, flag, expect in ((OWNER, 'owner', True), (OWNER, 'off', False), ('usr_customer', 'owner', False)):
            with self.subTest(user=user, flag=flag):
                route = install_for(user, OMNI_SITE_MOTION=flag)
                self.assertEqual(route.route, 'section_library')
                self.assertIs(route.motion_pack, expect)

    def test_a_bad_value_fails_the_owners_install_and_not_a_customers(self):
        with self.assertRaises(ValueError):
            install_for(OWNER, OMNI_SITE_MOTION='typo')
        self.assertIs(install_for('usr_customer', OMNI_SITE_MOTION='typo').motion_pack, False)


class TestCountAttr(unittest.TestCase):
    def test_one_plain_number_may_count(self):
        self.assertEqual(SM.count_attr('1,500'), ' data-count="1500"')
        self.assertEqual(SM.count_attr('3'), ' data-count="3"')
        self.assertEqual(SM.count_attr('98%'), ' data-count="98" data-suffix="%"')
        self.assertEqual(SM.count_attr('120+'), ' data-count="120" data-suffix="+"')
        self.assertEqual(SM.count_attr('1,000,000'), ' data-count="1000000"')

    def test_everything_else_stays_still(self):
        for value in ('2008', '1999', '2100', '0', '007', '050', '0%', '1,200 לקוחות', '3-5', '3–5', '+1,500', '1,5', '1,5000', '12,34', '10,000,000',
                      '₪250', '24/7', '09:00', '1.5', '', ' 3', '3 ', 'שלושה', 'כ-300', '98.6%', '12345678'):
            with self.subTest(value=value):
                self.assertEqual(SM.count_attr(value), '')

    def test_a_year_with_a_suffix_is_not_a_year(self):
        self.assertEqual(SM.count_attr('2008+'), ' data-count="2008" data-suffix="+"')


class ThePackPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html, _ = prod_render()
        ct = prod_contract()
        from omni_prod.site_content import facts as Fx
        doc = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['scripted_content']
        cls.sheet = Fx.fact_sheet(PROMPT)
        from tests.test_site_content_render import ORDER, TITLES
        cls.pack, _ = R.render(doc, cls.sheet, ct, expect_fp=ct['fingerprint'], direction='formal', year='2026', outline_titles=TITLES,
                               order=ORDER, windows=(), motion_pack=True)
        cls.ct = ct
        import copy as _copy
        doc2 = _copy.deepcopy(doc)
        doc2['sections']['stats'] = {'items': [{'value': '3', 'label': 'עורכי דין'}, {'value': '1,500', 'label': 'תיקים'},
                                               {'value': '2008', 'label': 'פעילים מאז'}]}
        order2 = ['hero', 'stats'] + ORDER[1:]
        kw = dict(expect_fp=ct['fingerprint'], direction='formal', year='2026', outline_titles=TITLES, order=order2, windows=())
        cls.pack2, _ = R.render(doc2, cls.sheet, ct, motion_pack=True, **kw)
        cls.plain2, _ = R.render(doc2, cls.sheet, ct, **kw)

    def test_the_text_of_the_page_is_exactly_the_text_without_the_pack(self):
        self.assertEqual(visible(self.pack), visible(self.html))

    def test_it_passes_every_worker_gate_and_fits_the_truth_gates_window(self):
        failed = {g: r['failures'] for g, r in ((g, gate_check(g, {R.PAGE: self.pack})) for g in WORKER_GATES) if r['status'] != 'pass'}
        self.assertEqual(failed, {})
        self.assertLess(len(self.pack), 45_000)

    def test_the_script_and_the_rules_are_written_once_and_the_rules_are_reduced_motion_only(self):
        self.assertEqual(self.pack.count(SM.SCRIPT), 1)
        css = SM.css(hero_picture=True)
        self.assertEqual(self.pack.count(css) if 'mp-kb' in self.pack else self.pack.count(SM.css(hero_picture=False)), 1)
        self.assertTrue(css.startswith('@media (prefers-reduced-motion:no-preference){'))
        self.assertEqual(css.count('@media (prefers-reduced-motion:no-preference)'), 1)
        self.assertIn('matchMedia("(prefers-reduced-motion: reduce)").matches||', SM.SCRIPT)

    def test_a_section_of_cards_arrives_item_by_item_and_the_others_fade_in_whole(self):
        self.assertIn('<section data-stagger class="section', self.pack)
        for tag in re.findall(r'<section data-stagger class="section.*?</section>', self.pack, flags=re.S):
            self.assertTrue(any(k in tag for k in SM.STAGGER_MARKERS))
        for tag in re.findall(r'<section data-reveal class="section.*?</section>', self.pack, flags=re.S):
            self.assertFalse(any(k in tag for k in SM.STAGGER_MARKERS))
        self.assertNotIn('data-reveal data-stagger', self.pack)

    def test_a_counter_marks_only_the_numbers_of_the_sheet_the_strip_prints_and_keeps_their_text(self):
        marked = re.findall(r'<dd data-count="(\d+)"( data-suffix="[%+]")?>([^<]*)</dd>', self.pack2)
        self.assertEqual([(v, t) for v, _, t in marked], [('3', '3'), ('1500', '1,500')])
        self.assertIn('<dd>2008</dd>', self.pack2)                                      # a year never counts
        self.assertEqual(visible(self.pack2), visible(self.plain2))                      # not one character of the page's text changed
        allowed = set(self.sheet.allowed_numbers())
        for value, _, _ in marked:
            self.assertIn(value, allowed)                                               # the number is one the customer wrote
        self.assertEqual(re.sub(r' data-count="\d+"', '', self.pack2.replace(SM.SCRIPT, '')).count('<dd>1,500</dd>'), 1)

    def test_a_page_without_a_strip_has_no_counter(self):
        self.assertIsNone(re.search(r'<dd data-count', self.pack))

    def test_no_hero_picture_no_ken_burns(self):
        self.assertNotIn('mp-kb', SM.css(hero_picture=False))
        self.assertIn('mp-kb', SM.css(hero_picture=True))
        _, ct, _ = D.build()
        for name, content in variants():
            c = copy.deepcopy(content)
            c['motion_pack'] = True
            c['motion'] = 'scroll'
            html = L.page(c, ct)[0]
            with self.subTest(name):
                self.assertEqual('@keyframes mp-kb' in html, bool(c['hero'].get('image')))

    def test_the_library_page_with_the_pack_differs_from_main_only_by_the_pack(self):
        _, ct, _ = D.build()
        for name, content in variants():
            c = copy.deepcopy(content)
            c['motion'] = 'scroll'
            with_pack = L.page({**c, 'motion_pack': True}, ct)[0]
            without = L.page(c, ct)[0]
            stripped = with_pack.replace(SM.SCRIPT, '').replace(SM.css(hero_picture=bool(c['hero'].get('image'))), '')
            stripped = re.sub(r' data-count="\d+"( data-suffix="[%+]")?', '', stripped)
            stripped = stripped.replace('<section data-stagger class="section', '<section data-reveal class="section')
            with self.subTest(name):
                self.assertEqual(stripped, without)

    def test_the_rules_move_only_transform_and_opacity_and_the_zoom_property(self):
        props = set(re.findall(r'([a-z-]+):', re.sub(r'@media[^{]*\{|\{[^}]*\}', lambda m: m.group(0), SM.css(hero_picture=True))))
        body = ' '.join(re.findall(r'\{([^{}]*)\}', SM.css(hero_picture=True)))
        used = {d.split(':')[0].strip() for d in body.split(';') if ':' in d}
        self.assertEqual(used - {'transform', 'opacity', 'transition', 'animation', 'scale', 'animation-play-state', 'position', 'inset',
                                 'font-variant-numeric', 'content'}, set())
        self.assertNotIn('!important', SM.css(hero_picture=True))
        self.assertIsNone(re.search(r'\b(width|height|margin|padding|top|left|right|bottom|box-shadow|filter)\s*:', body))
        del props

    def test_a_keyboard_user_gets_the_lift_a_mouse_gets(self):
        css = SM.css(hero_picture=False)
        self.assertIn('.btn:focus-visible{transform:translateY(-2px)}', css)
        self.assertIn('.btn:hover{transform:translateY(-2px)}', css)
        self.assertIn('.card:focus-within{transform:translateY(-4px)}', css)
        self.assertIn('.card:hover{transform:translateY(-4px)}', css)
        self.assertLess(css.index('.btn:hover'), css.index('.btn:active'))          # a press wins over the lift (same specificity, later)

    def test_the_zoom_uses_the_scale_property_so_it_composes_with_the_parallax_transform(self):
        css = SM.css(hero_picture=True)
        self.assertIn('@keyframes mp-kb{from{scale:1}to{scale:1.08}}', css)
        self.assertNotRegex(css.split('@keyframes mp-kb')[1].split('}}')[0], r'transform')
        self.assertIn('.hero-bg .hero-img,.panel--photo>.panel-photo{animation:mp-kb 32s', css)         # the existing hero picture, nothing else
        self.assertIn('html[data-mp-hidden] .hero-bg .hero-img', css)
        self.assertIn('animation-play-state:paused', css)

    def test_nothing_is_hidden_by_the_stylesheet_alone(self):
        css = SM.css(hero_picture=True)
        self.assertIn('[data-mp-armed]:not([data-mp-in]) [data-mp-i]{opacity:0;', css)       # hidden only after the script armed the section
        self.assertEqual(css.count('opacity:0'), 2)                                         # the stagger's start, the counter's transparent real text
        self.assertIn('.mp-final{opacity:0}', css)
        for hide in ('display:none', 'visibility:hidden', 'height:0', 'clip'):
            self.assertNotIn(hide, css)

    def test_the_script_never_replaces_the_pages_text_while_counting_and_marks_the_state(self):
        js = SM.SCRIPT
        text = visible(self.pack)
        self.assertNotIn('1100', text)
        self.assertNotIn('function', text)
        self.assertEqual(js.count('el.textContent='), 2)                       # cleared once, written back once: nothing else touches the text
        self.assertIn('el.setAttribute("data-tick",f(0))', js)                   # the running number is an attribute shown by a pseudo-element
        self.assertNotIn('mp-tick', js)
        self.assertIn('el.removeAttribute("data-tick");el.textContent=txt;st(el,"done")', js)
        for state in ('"idle"', '"counting"', '"done"'):
            self.assertIn('st(el,' + state + ')', js)
        self.assertIn('if(seen(el))st(el,"done");else{st(el,"idle");todo.push(el)}', js)     # a number on the first screen is done at once
        self.assertIn('arm(){if(on)return;on=1;todo.forEach(count)', js)          # the others count only after the first scroll
        self.assertIn('matchMedia("(prefers-reduced-motion: reduce)").matches||!("IntersectionObserver" in w)){A.call(cs,function(el){st(el,"done")});return}', js)
        self.assertIn('d.hidden', js)
        self.assertIn('pagehide', js)
        self.assertIn('.mp-counting::after{content:attr(data-tick);content:attr(data-tick) / ""', SM.css(hero_picture=False))


if __name__ == '__main__':
    unittest.main()
