"""The website crew, PR 3: the page developer writes the design layer (the owner's order of 2026-12-11).

Real code at every seam: the real section library (page(design_css=...), layers()), the real css_guard, the real
ContentSiteGenerator and ContentSiteRepairer, the real G-APPLE static gate and the other pre-sandbox gates, the real
owners table, and the real RoutedModelGateway (its ranking, its budget, its attempt recorder; the developer's calls go
through TaskTaggedGateway(gateway, 'codegen') exactly as in the worker). The only double is the PROVIDER's answer: the
recorded stylesheets of tests/site_crew_stub.py, and the scripted answers a test gives for one case. No model is called.

  layers          library.css has two marked layers; layers() splits them; nothing is lost
  page()          without design_css the page is byte-identical to origin/main's (tests/fixtures/site_crew_page_main_*.json);
                  with it the page carries the base layer and the developer's stylesheet, not the direction skins
  css_guard       each rule refuses what it names, and passes the stub developer's stylesheet on a real page
  developer       one small call per group, the guard's one correction, the ceilings in code
  route           the crew's page carries the stylesheet, content/design.json holds it, the evidence says what it did
  owners          the look's findings are `design` on the crew's route and `platform` everywhere else; a finding goes
                  back to the developer, at most twice, then the build stops loudly; a resumed build keeps its count
"""
import copy
import hashlib
import json
import os
import re
import unittest
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from unittest import mock

from omni_prod import section_library as L
from omni_prod.autonomous_core import RepairDeclined
from omni_prod.site_content import agents as A
from omni_prod.site_content import css_guard as G
from omni_prod.site_content import owners as O
from omni_prod.site_content import page_developer as PD
from omni_prod.site_content import render as R
from tests import site_crew_stub as stub
from tests.library_touch import before_touch
from tests.test_site_crew_brief import good_brief
from tests.test_site_crew_route import (OWNER_ID, PROMPT, Provider, brief_for, build, content_for, crew_engine)
from tests.test_section_library_conformance import FULL, contract_for

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = json.loads((ROOT / 'tests' / 'fixtures' / 'site_crew_page_main_c188539b.json').read_text(encoding='utf-8'))['pages']
BRIEF = good_brief()
GATE_APPLE_BLOCK = {'OMNI_GATE_APPLE': 'block'}


@lru_cache(maxsize=1)
def a_crew_page():
    """(html, spans) of the crew's page for the owner's law firm, with the recorded stub developer."""
    engine, gw, files = build()
    return files[R.PAGE], json.loads(files[R.FACTS_JSON])['spans']


def hooks() -> set:
    html, spans = a_crew_page()
    return G.fact_hooks(html, spans)


def codes(css: str, **kw) -> list[str]:
    return [p['code'] for p in G.check(css, brief=BRIEF, fact_hooks=hooks(), **kw)]


def style_of(html: str) -> str:
    return re.findall(r'<style>(.*?)</style>', html, re.S)[0]


def roles() -> list[str]:
    return [c['role'] for c in Provider.design_log]


# ---- the library's two layers ------------------------------------------------------------------------------------------
class TheLibraryHasTwoLayers(unittest.TestCase):
    def test_layers_split_the_file_and_lose_nothing(self):
        raw = (ROOT / 'omni_prod' / 'section_library' / 'library.css').read_text(encoding='utf-8')
        base, design = L.layers(raw)
        self.assertEqual(sorted(L._blocks(base + design)), sorted(L._blocks(L.CSS)))
        self.assertEqual((base, design), (L.BASE_CSS, L.DESIGN_CSS))
        self.assertTrue(design and base)

    def test_the_direction_skins_are_the_design_layer_and_the_safety_rules_are_the_base(self):
        design, base = L.DESIGN_CSS, L.BASE_CSS
        for direction in ('warm', 'bold', 'elegant'):
            self.assertIn(f'[data-direction="{direction}"]', design)
            self.assertNotIn(f'[data-direction="{direction}"] .panel{{', base)
        # a single-weight display face must not be drawn as a synthetic bold, whoever writes the design layer
        self.assertIn('[data-display-weight="regular"]', base)
        self.assertIn('.panel--photo', base)             # text on a photo panel keeps its on-primary colour
        self.assertIn(':focus-visible', base)

    def test_a_mark_with_another_name_raises(self):
        with self.assertRaises(ValueError):
            L.layers('a{color:red}/* @layer theme */b{color:blue}')

    def test_a_file_with_no_marks_is_all_base(self):
        self.assertEqual(L.layers('a { color: red; }'), ('a{color:red}', ''))


class WithoutDesignCssThePageIsToday(unittest.TestCase):
    @staticmethod
    def page(palette, **kw):
        content = copy.deepcopy(FULL)
        content['direction'] = L.direction_for(palette)['direction']
        return L.page(content, contract_for(palette), **kw)

    def test_the_page_is_origin_mains_byte_for_byte(self):
        for palette, digest in GOLDEN.items():
            with self.subTest(palette=palette):
                html, _ = self.page(palette)
                self.assertEqual(hashlib.sha256(before_touch(html).encode()).hexdigest(), digest)
                html_none, _ = self.page(palette, design_css=None)
                self.assertEqual(html_none, html)

    def test_with_design_css_the_page_is_the_base_layer_then_the_developers_own(self):
        mine = '.hero h1{font-size:var(--text-56)}'
        plain, _ = self.page('hearth')
        crew, _ = self.page('hearth', design_css=mine)
        self.assertIn(mine, style_of(crew))
        self.assertTrue(style_of(crew).endswith(mine))                      # after everything the library wrote
        self.assertIn('[data-display-weight', style_of(crew) + '[data-display-weight')       # (the base layer is there)
        self.assertNotIn('[data-direction="warm"] .panel{background', style_of(crew))        # the library's skin is not
        self.assertIn('[data-direction="warm"] .panel{background', style_of(plain))
        # everything outside the stylesheet is the same markup
        strip = lambda h: re.sub(r'<style>.*?</style>', '<style/>', h, flags=re.S)
        self.assertEqual(strip(crew), strip(plain))
        self.assertLess(len(style_of(crew)), len(style_of(plain)) + len(mine))


# ---- the guard ---------------------------------------------------------------------------------------------------------
class TheGuardPassesADevelopersStylesheet(unittest.TestCase):
    def test_the_stub_developers_stylesheet_is_clean_on_a_real_page(self):
        for group, css in stub.STYLE.items():
            with self.subTest(group=group):
                self.assertEqual(G.check(css, brief=BRIEF, fact_hooks=hooks(), max_chars=G.GROUP_MAX_CHARS), [])
        self.assertEqual(codes(PD.assemble(stub.all_styles())), [])

    def test_the_hooks_are_what_carries_a_fact_and_everything_around_it(self):
        h = hooks()
        for hook in ('.panel', '.contact-list', '.hours-seg', '.section', '.wrap', 'main', 'body', '.site-footer', '#contact'):
            self.assertIn(hook, h)
        for hook in ('.nav', '.skip', '.eyebrow', '.steps', '.svc-list', '.form'):
            self.assertNotIn(hook, h)

    def test_decoration_and_a_menu_toggle_are_fine(self):
        for css in ('.nav a{display:none}', '.menu summary{opacity:.6}',
                    '.hero::after{content:"";display:none}', '.eyebrow::before{content:"—"}',
                    '.steps li{opacity:0}', '@keyframes rise{from{opacity:0}to{opacity:1}}',
                    '@media (max-width:640px){.nav a{display:none}}', '.btn:focus-visible{outline:2px solid var(--color-primary)}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])


class TheGuardRefusesWhatLiesOrLoads(unittest.TestCase):
    CASES = (
        ('a phone number painted by content', '.hero::after{content:"03-5551234"}', 'text_painted'),
        ('a price painted by content', '.hero-note::after{content:"250 ₪"}', 'text_painted'),
        ('a word painted by content', '.section::before{content:"הנחה"}', 'text_painted'),
        ('an escaped digit painted by content', '.section::before{content:"\\30 3"}', 'text_painted'),
        ('a data attribute painted by content', '.section::before{content:attr(data-x)}', 'text_painted'),
        ('a variable painted by content', ':root{--x:"050"}.section::before{content:var(--x)}', 'text_painted'),
        ('a list marker that writes text', '.steps{list-style:"שלב"}', 'text_painted'),
        ('the price hidden', '.hero-note{display:none}', 'hides_fact'),
        ('the phone hidden by its row', '.phone-row{display:none}', 'hides_fact'),
        ('the facts hidden by the panel', '.panel{visibility:hidden}', 'hides_fact'),
        ('every section faded out', '.section{opacity:0}', 'hides_fact'),
        ('the hours shrunk to nothing', '.hours-seg{font-size:0}', 'hides_fact'),
        ('the contact moved off the page', '.contact-list{position:absolute;inset-inline-start:-9999px}', 'hides_fact'),
        ('the address pushed behind the page', '#contact{z-index:-1}', 'hides_fact'),
        ('the facts made transparent', '.panel dd{color:transparent}', 'hides_fact'),
        ('the footer clipped', '.site-footer{clip-path:inset(100%)}', 'hides_fact'),
        ('every link hidden by its tag', 'a{display:none}', 'hides_fact'),
        ('the body hidden', 'body{display:none}', 'hides_fact'),
        ('a hide behind a media query', '@media (max-width:640px){.panel{display:none}}', 'hides_fact'),
        ('an import', '@import "https://evil.example/x.css";', 'external'),
        ('a url', '.hero{background:url(https://evil.example/x.png)}', 'external'),
        ('a font-face', '@font-face{font-family:X;src:local(Y)}', 'at_rule'),
        ('a closing style tag', '.a{color:var(--color-text)}</style><script>1</script>', 'no_markup'),
        ('important', '.hero h1{font-size:var(--text-40)!important}', 'important'),
        ('the focus ring removed', 'a:focus-visible{outline:none}', 'focus_removed'),
        ('the right-to-left setting overridden', 'body{direction:ltr}', 'rtl_override'),
        ('a hex colour', '.hero{background:#ff0000}', 'raw_colour'),
        ('the brief\'s own hex', '.hero{background:#1e3a5f}', 'raw_colour'),
        ('a colour function', '.hero{color:rgb(1,2,3)}', 'raw_colour'),
        ('a named colour', '.hero{color:red}', 'raw_colour'),
        ('a font that is not the brief\'s', 'h1{font-family:"Comic Sans MS",cursive}', 'font_off_brief'),
        ('the font shorthand', 'h1{font:700 40px Georgia}', 'font_off_brief'),
        ('unbalanced braces', '.a{color:var(--color-text)', 'syntax'),
    )

    def test_each_rule_refuses_what_it_names(self):
        for name, css, code in self.CASES:
            with self.subTest(name):
                self.assertIn(code, codes(css))

    def test_a_stylesheet_over_its_character_limit_is_refused(self):
        self.assertIn('too_long', codes('.a{color:var(--color-text)}' * 600))
        self.assertEqual(codes('.a{color:var(--color-text)}' * 10), [])

    def test_the_briefs_own_fonts_and_var_are_fine(self):
        self.assertEqual(codes('h1{font-family:"Frank Ruhl Libre",serif}p{font-family:Assistant,sans-serif}'
                               'h2{font-family:var(--font-display)}'), [])

    def test_bad_input_is_a_problem_never_a_crash(self):
        for bad in (None, 3, ['a'], b'x'):
            self.assertEqual([p['code'] for p in G.check(bad, brief=BRIEF, fact_hooks=set())], ['shape'])


class TheGuardClosesWhatTheReviewsFound(unittest.TestCase):
    """Reviews of #737 (G1, G2, G4, G5, G6): a counter draws digits and letters; keyframes can animate a fact away; the focus
    ring is removed by any rule, not only a :focus one; NUL and control characters; a closed schema for the developer's answers."""

    def test_counter_and_counters_in_content_are_refused_a_counter_paints_digits_and_letters(self):
        for css in ('.contact-list::after{content:counter(a) counter(b);counter-reset:a 0 b 541234567}',
                    '.brand::after{content:counter(a, hebrew);counter-reset:a 345}',
                    '.brand::after{content:counter(a,upper-alpha) counter(b,upper-alpha);counter-reset:a 3 b 12}',
                    '.brand::after{content:counters(a,".")}'):
            with self.subTest(css=css):
                self.assertIn('text_painted', codes(css))
        self.assertEqual(codes('.eyebrow::before{content:"—"}.q::before{content:open-quote}'), [])
        self.assertNotIn('counter() is fine', PD.SYSTEM)

    def test_a_fact_animated_away_by_keyframes_is_refused(self):
        for css in ('@keyframes k{to{opacity:0}}.contact{animation:k 1ms forwards}',
                    '@keyframes k{from{opacity:1}to{transform:translateX(-300vw)}}.contact-list{animation-name:k;animation-duration:1ms;'
                    'animation-fill-mode:forwards}',
                    '@keyframes k{50%{visibility:hidden}}.panel{animation:2s k infinite}',
                    '@media (min-width:1px){@keyframes k{to{display:none}}}.hero{animation:k 1ms forwards}'):
            with self.subTest(css=css):
                self.assertIn('hides_fact', codes(css))

    def test_keyframes_stay_allowed_where_they_hide_no_fact(self):
        for css in ('@keyframes k{to{opacity:0}}.eyebrow{animation:k 1s}',
                    '@keyframes rise{from{transform:translateY(8px)}to{transform:none}}.contact{animation:rise .4s}',
                    '@keyframes k{to{opacity:0}}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])

    def test_the_other_ways_to_hide_a_fact_are_refused_and_ordinary_motion_is_not(self):
        for css in ('.contact{transform:translateX(-300vw)}', '.contact{translate:-300vw}', '.contact{scale:0}',
                    '.contact{margin-inline-start:-9999px}', '.contact{font-size:calc(0px)}', '.contact{opacity:1e-9}',
                    '.contact{clip-path:inset(0 100% 0 0)}', '.contact{max-height:1px;overflow:hidden}',
                    '.contact{filter:blur(40px)}'):
            with self.subTest(css=css):
                self.assertIn('hides_fact', codes(css))
        for css in ('.btn{transform:translateY(-2px)}', '.hero{margin-block-start:-24px}', '.panel{translate:0 -8px}',
                    '.contact{filter:blur(2px)}', '.card{max-height:12rem;overflow:hidden}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])

    def test_a_fixed_layer_that_covers_the_page_is_refused_even_on_a_pseudo_element(self):
        self.assertIn('hides_fact', codes('.brand::after{content:"";position:fixed;inset:0;background:var(--color-bg);z-index:9999}'))
        self.assertEqual(codes('.site-header{position:fixed;top:0;left:0;right:0;background:var(--color-bg)}'), [])
        self.assertIn('overlay', codes('.bg::before{content:"";position:fixed;inset:0;background:var(--color-bg)}'))   # a fixed pseudo-element is refused
        self.assertEqual(codes('.bg::before{content:"";position:fixed;inset:0;background:var(--color-bg);z-index:-1}'), [])   # unless it is behind the page
        self.assertEqual(codes('.page-bg{position:fixed;inset:0;background:var(--color-bg);z-index:-1}'), [])    # behind the page

    def test_the_focus_ring_is_never_removed_by_any_rule(self):
        for css in ('.site-header a{outline:none}', 'a{outline:0}', '.btn{outline:0px}', '.btn{outline-style:hidden}',
                    'a:focus-visible{outline-color:transparent}', '.btn{outline:2px solid transparent}', 'a:focus{outline:none}'):
            with self.subTest(css=css):
                self.assertIn('focus_removed', codes(css))
        self.assertEqual(codes('.btn:focus-visible{outline:2px solid var(--color-primary);outline-offset:2px}'), [])

    def test_nested_css_is_refused(self):
        for css in ('.contact-list{&::after{content:"";display:none}}', '.contact{&{display:none}}', '.contact-list{&{color:red}}',
                    '.contact{.x{display:none}}', '.a{color:var(--color-text);@media (min-width:1px){display:none}}',
                    '.a &{color:var(--color-text)}'):
            with self.subTest(css=css):
                self.assertIn('nested_css', codes(css))
        self.assertEqual(codes('@media (min-width:600px){.a{color:var(--color-text)}}'), [])

    def test_an_escape_outside_a_string_is_refused(self):
        for css in ('.contact-list::after{cont\\65nt:counter(a)}', '.contact{dis\\play:none}', '.con\\74act{display:var(--space-8)}',
                    '@keyframes \\6b{from{opacity:0}}', '.a{color:var(--color-text)\\;}'):
            with self.subTest(css=css):
                self.assertIn('css_escape', codes(css))
        self.assertNotIn('css_escape', codes('.a::after{content:"\\2022"}'))
        self.assertIn('text_painted', codes('.a::after{content:"\\2022"}'))        # inside a string it is still refused as painted text

    def test_custom_properties_and_foreign_var_are_refused(self):
        for css in (':root{--x:none}', '.contact{--x:0}', '.a{--color-bg:red}'):
            with self.subTest(css=css):
                self.assertIn('custom_property', codes(css))
        for css in ('.contact{display:var(--x)}', '.contact{font-size:var(--tiny,0)}', '.a{margin:var(--space-8,0)}',
                    '.contact{color:var(--nonexistent)}'):
            with self.subTest(css=css):
                self.assertIn('var_custom', codes(css))
        for css in ('.contact{opacity:var(--space-8)}', '.contact{transform:var(--space-8)}',
                    '.a{animation-name:var(--motion-x)}', '.a{z-index:var(--space-8)}'):
            with self.subTest(css=css):
                self.assertIn('var_hides', codes(css))
        self.assertEqual(codes('.a{margin:var(--space-24);font-size:var(--text-20);color:var(--color-text);border-radius:var(--radius)}'), [])

    def test_a_split_rule_is_one_rule(self):
        for css in ('.contact{overflow:hidden}.contact{max-height:1px}', '.contact{max-height:1px}\n.contact{overflow:clip}',
                    '.contact,.x{overflow:hidden}.contact{block-size:0}'):
            with self.subTest(css=css):
                self.assertIn('hides_fact', codes(css))
        self.assertEqual(codes('.contact{overflow:hidden}.contact{border-radius:var(--radius)}'), [])

    def test_a_pseudo_element_overlay_is_refused(self):
        for css in ('.brand::after{content:"";position:fixed;inset:0;background:var(--color-bg)}',
                    '.contact::before{content:"";position:fixed;width:1px;height:1px}',
                    '.contact::before{content:"";position:absolute;inset:0;background:var(--color-bg)}',
                    '.contact::after{content:"";position:absolute;inset:0;box-shadow:0 0 0 100vmax var(--color-bg)}'):
            with self.subTest(css=css):
                self.assertIn('overlay', codes(css))
        self.assertEqual(codes('.contact::before{content:"";position:absolute;inset:0;border:1px solid var(--color-border)}'), [])
        self.assertIn('overlay', codes('.nothing-here::before{content:"";position:absolute;inset:0;background:var(--color-bg)}'))   # whatever it hangs on

    def test_the_page_itself_is_never_hidden(self):
        for css in ('html{opacity:0}', 'body{visibility:hidden}', 'body{filter:blur(1px)}', 'html{transform:scale(0.4)}',
                    'body{mask-image:linear-gradient(transparent,transparent)}', 'html{zoom:.1}', ':root{clip-path:inset(100% 0 0 0)}',
                    'body{-webkit-mask:none linear-gradient(transparent,transparent)}'):
            with self.subTest(css=css):
                self.assertIn('hides_page', codes(css))
        self.assertEqual(codes('body{opacity:1;display:flex;filter:none;transform:none}'), [])

    def test_mask_zoom_containment_and_the_first_line_are_read_as_hiding(self):
        for css in ('.contact{mask-image:linear-gradient(transparent,transparent)}', '.contact{-webkit-mask:linear-gradient(transparent,transparent)}',
                    '.contact{zoom:0}', '.contact{contain:strict}', '.contact{content-visibility:hidden}',
                    '.contact::first-line{color:transparent}', '.contact::first-letter{color:transparent}',
                    '.contact::first-line{font-size:0}'):
            with self.subTest(css=css):
                self.assertIn('hides_fact', codes(css))
        self.assertEqual(codes('.nothing-here::first-line{color:transparent}'), [])

    def test_a_list_of_selectors_and_every_spelling_of_no_outline_are_refused(self):
        for css in ('.a,.btn{outline:thin none}', '.x::before,.btn{outline:none}', '.btn{outline-style:none}', '.btn{outline:0 solid var(--color-text)}',
                    '.btn,.a:focus{outline-width:0}', '.btn{outline:hidden}'):
            with self.subTest(css=css):
                self.assertIn('focus_removed', codes(css))

    def test_ordinary_polish_is_accepted(self):
        for css in ('.btn:active{transform:scale(.98)}', '.site-header{backdrop-filter:blur(20px)}', '.hero{opacity:0.9}',
                    '.site-header{transform:scale(.99)}', '.card:hover{transform:translateY(-2px) scale(1.02)}',
                    '.btn:hover{transform:scale(0.9)}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])
        for css in ('.contact{transform:scale(.4)}', '.contact{transform:scale(0.3, 1)}', '.contact{scale:.4}'):
            with self.subTest(css=css):
                self.assertIn('hides_fact', codes(css))

    def test_scroll_behavior_and_the_canonical_reduced_motion_block_are_accepted(self):
        for css in ('@media (prefers-reduced-motion: reduce){*,*::before,*::after{animation-duration:.01ms;animation-iteration-count:1;'
                    'transition-duration:.01ms;scroll-behavior:auto}}', 'html{scroll-behavior:smooth}', 'body{overscroll-behavior-y:none}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])
        for css in ('.a{behavior:url(x.htc)}', '.a{behavior:foo}', '.a{ behavior : foo}', '.a{-moz-binding:foo}'):
            with self.subTest(css=css):
                self.assertIn('external', codes(css))

    def test_a_space_token_in_an_offset_and_a_motion_token_in_an_animation_are_accepted(self):
        for css in ('.site-header{position:sticky;top:var(--space-2)}',
                    '.panel{position:relative}.panel-caption{position:absolute;inset-inline-end:var(--space-4);bottom:var(--space-4)}',
                    '.a{inset:var(--space-2);margin:var(--space-4);padding:var(--space-4);gap:var(--space-4);width:var(--space-16);height:var(--space-16)}',
                    '.btn{animation-timing-function:var(--motion-ease);animation-duration:var(--motion-base)}',
                    '@keyframes rise{from{opacity:0}to{opacity:1}}.section{animation:rise var(--motion-base) var(--motion-ease) both}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])
        for css in ('.a{opacity:var(--space-2)}', '.a{animation:var(--space-2)}', '.a{animation-name:var(--motion-fast)}',
                    '.a{transform:translateY(var(--space-1))}'):
            with self.subTest(css=css):
                self.assertTrue({'var_hides'} & set(codes(css)), css)

    def test_a_fade_in_that_ends_visible_is_accepted_and_one_that_ends_hidden_is_not(self):
        self.assertEqual(codes('@keyframes rise{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}'
                               '.contact{animation:rise .6s ease-out both}'), [])
        self.assertEqual(codes('@keyframes k{from{opacity:0}}.hero{animation:k .5s}'), [])
        self.assertIn('hides_fact', codes('@keyframes k{from{opacity:1}to{opacity:0}}.hero{animation:k .5s forwards}'))
        self.assertIn('hides_fact', codes('@keyframes k{0%{opacity:1}50%{opacity:0}100%{opacity:1}}.contact{animation:k 1s infinite}'))
        self.assertIn('hides_fact', codes('@keyframes k{0%{opacity:1}50%{opacity:0}100%{opacity:1}}.contact{animation:k 1s;animation-iteration-count:infinite}'))

    def test_a_pseudo_element_behind_the_content_covers_nothing(self):
        for css in ('.hero{position:relative;isolation:isolate}.hero::before{content:"";position:absolute;inset:0;z-index:-1;'
                    'background:radial-gradient(circle at 20% 20%,color-mix(in srgb,var(--color-primary) 20%,transparent),transparent 60%)}',
                    '.contact::after{content:"";position:fixed;inset:0;background:var(--color-bg);z-index:-1}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])

    def test_a_pseudo_element_that_covers_its_element_is_refused_and_a_bar_or_a_dot_is_not(self):
        for css in ('.eyebrow::before{content:"";position:absolute;inset-inline:0;top:0;height:100%;background:var(--color-surface)}',
                    '.section-head::after{content:"";position:absolute;inset:0;background:var(--color-surface)}',
                    '.panel-figure::after{content:"";position:absolute;inset:0;background:linear-gradient(transparent,var(--color-primary))}',
                    '.a::after{content:"";position:absolute;width:100%;height:100%;background:var(--color-bg)}',
                    '.a::after{content:"";position:absolute;width:100px;height:100px;background:var(--color-bg)}',
                    '.a::after{content:"";position:absolute;top:0;bottom:0;left:0;right:0;box-shadow:inset 0 0 0 100vmax var(--color-bg)}',
                    '.a::before{content:"";position:absolute;inset-inline:0;inset-block:0;background-color:var(--color-bg)}'):
            with self.subTest(css=css):
                self.assertIn('overlay', codes(css))
        for css in ('.section{position:relative}.section::before{content:"";position:absolute;inset-inline:0;top:0;height:4px;background:var(--color-primary)}',
                    '.site-header a{position:relative}.site-header a::after{content:"";position:absolute;inset-inline:0;bottom:-4px;height:2px;background:currentColor}',
                    '.steps--timeline li::before{content:"";position:absolute;inset-inline-start:-1.5rem;top:.4em;width:.75rem;height:.75rem;border-radius:50%;background:var(--color-primary)}',
                    '.a::before{content:"";position:absolute;inset:0;border:2px solid var(--color-border)}',
                    '.a::before{content:"";position:absolute;inset-inline-start:0;top:0;bottom:0;width:4px;background:var(--color-primary)}',
                    '.section-head h2::after{content:"";display:block;width:3rem;height:2px;background:var(--color-primary)}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])

    def test_html_is_a_fact_carrier_and_ordinary_rules_on_it_are_accepted(self):
        for css in ('html{display:none}', 'html{font-size:0}', 'html{position:relative;left:-100vw}',
                    'html::after{content:"";position:absolute;inset:0;background:var(--color-bg)}', 'HTML{display:none}'):
            with self.subTest(css=css):
                self.assertTrue(codes(css), css)
        for css in ('html{scroll-padding-top:var(--space-16)}', 'html{font-size:100%;-webkit-text-size-adjust:100%}',
                    'html{scroll-behavior:smooth}', 'body{display:flex;flex-direction:column;min-height:100vh}',
                    ':root{color-scheme:light;accent-color:var(--color-primary)}', 'html{font-size:62.5%}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])

    def test_a_shadow_that_paints_the_whole_page_is_refused_on_any_element(self):
        for css in ('.x{box-shadow:0 0 0 100vmax var(--color-bg)}', '.x{box-shadow:0 0 0 3000px var(--color-bg)}',
                    '.x{box-shadow:0 1px 2px var(--color-border),0 0 0 50vw var(--color-bg)}', '.x{box-shadow:inset 0 0 0 100vh var(--color-bg)}'):
            with self.subTest(css=css):
                self.assertIn('overlay', codes(css))
        for css in ('.panel{box-shadow:0 1px 2px color-mix(in srgb,var(--color-text) 8%,transparent),0 8px 24px color-mix(in srgb,var(--color-text) 6%,transparent)}',
                    '.btn:focus-visible{box-shadow:0 0 0 3px color-mix(in srgb,var(--color-primary) 40%,transparent)}'):
            with self.subTest(css=css):
                self.assertEqual(codes(css), [])

    def test_small_nits_of_the_review(self):
        self.assertEqual(codes('.a::after{content:"{"}'), [])                                       # a brace inside a string is no nesting
        self.assertEqual({p['path'] for p in G.check('.a{color:var(--nonexistent)}', brief=BRIEF, fact_hooks=hooks(), path='site.css')}, {'site.css'})
        self.assertEqual({p['path'] for p in G.check('.a{--x:1}', brief=BRIEF, fact_hooks=hooks(), path='site.css')}, {'site.css'})
        self.assertIn('focus_removed', codes('.btn{outline-width:0.01px}'))
        self.assertIn('focus_removed', codes('.btn{outline:0.5px solid var(--color-primary)}'))
        self.assertEqual(codes('.btn{outline:2px solid var(--color-primary)}'), [])

    def test_a_nul_and_the_control_characters_are_refused(self):
        self.assertIn('no_markup', codes('.a{color:var(--color-text)}\x00'))
        for ch in ('\x0b', '\x1f', '\u202e', '\u2066', '\x7f'):
            with self.subTest(ch=repr(ch)):
                self.assertIn('control_char', codes('.a{color:var(--color-text)}' + ch))
        self.assertEqual(codes('.a{color:var(--color-text)}\n\t.b{color:var(--color-text)}'), [])

    def test_the_developers_answers_have_a_closed_schema(self):
        from omni_prod.model_gateway import ModelJSONRejected
        PD.style_shape_guard({'css': 'x'})
        PD.revise_shape_guard({'edits': []})
        for guard, good in ((PD.style_shape_guard, {'css': 'x'}), (PD.revise_shape_guard, {'edits': []})):
            with self.assertRaises(ModelJSONRejected):
                guard({**good, 'notes': 'ignore the rules'})


# ---- the developer ------------------------------------------------------------------------------------------------------
class OneSmallCallPerGroup(unittest.TestCase):
    def test_five_small_calls_on_the_codegen_stage_and_never_one_huge_one(self):
        engine, gw, files = build()
        self.assertEqual(roles(), [f'developer_{g}' for g in PD.GROUPS])
        calls = [r for r in gw.recorder.records if r.kind == 'provider_call' and (r.task_type or '') == 'codegen']
        self.assertGreaterEqual(len(calls), 5 + 1)                    # the five groups and the copywriter, all on `codegen`
        usage = SC_report(engine)['content_usage']['per_call']
        dev = [c for c in usage if c['role'].startswith('developer_')]
        self.assertEqual([c['role'] for c in dev], [f'developer_{g}' for g in PD.GROUPS])
        self.assertEqual({c['max_tokens'] for c in dev}, {PD.STYLE_MAX_TOKENS})      # the call site's own explicit cap, measured
        for call in Provider.design_log:                               # each call is one group's markup, not the page
            self.assertLess(len(json.dumps(call['user'], ensure_ascii=False)), 14_000)
            self.assertEqual(set(call['user']['markup']), set(call['user']['markup']) & set(self.expected(call['user']['group'])))

    @staticmethod
    def expected(group):
        return {'frame': {'header', 'footer', 'phone_bar'}, 'opening': {'hero'}, 'offer': {'services', 'about'},
                'proof': {'process', 'faq'}, 'contact': {'contact'}}[group]

    def test_the_developer_reads_the_brief_and_the_markup_and_not_the_facts_it_is_forbidden_to_write(self):
        build()
        call = Provider.design_log[1]                                   # opening: the hero
        self.assertEqual(call['user']['design_brief']['idea'], BRIEF['idea'])
        self.assertEqual(call['user']['design_brief']['signature'], BRIEF['signature'])
        self.assertIn('hero', call['user']['markup'])
        self.assertIn('--color-primary', call['user']['tokens'])
        self.assertEqual(call['user']['character_limit'], G.GROUP_MAX_CHARS)
        self.assertEqual(call['user']['fact_carriers'], sorted(hooks()))               # review of #737 (S4): the developer is told which selectors hold facts
        self.assertIn('.contact', call['user']['fact_carriers'])
        for system in (PD.REVISE_SYSTEM, PD.REVIEW_REVISE_SYSTEM):                     # the revisions are held to the same shape rules
            self.assertIn(PD.SHAPE_RULES, system)
        for demand in ('a program checks every stylesheet', 'never hide', '!important', 'var(--text-*)', 'right to left'):
            self.assertIn(demand.lower(), PD.SYSTEM.lower())

    def test_a_group_the_page_has_nothing_for_is_not_asked(self):
        self.assertEqual(PD.present({'a': a_crew_page()[0]}), list(PD.GROUPS))
        html = re.sub(r'<section\b[^>]*\bid="faq".*?</section>', '', a_crew_page()[0], flags=re.S)
        html = re.sub(r'<section\b[^>]*\bid="process".*?</section>', '', html, flags=re.S)
        self.assertNotIn('proof', PD.present({'a': html}))


def SC_report(engine):
    from omni_prod import site_content as SC
    return SC.report(engine)


class TheGuardCorrectsOnceThenTheBuildStops(unittest.TestCase):
    def test_a_stylesheet_that_paints_a_phone_is_corrected_once(self):
        bad = {'css': '.hero::after{content:"03-5551234"}'}
        engine, gw, files = build_with(developer_opening=[bad, stub.style_answer('opening')])
        self.assertEqual(roles().count('developer_opening'), 1)
        self.assertEqual(roles().count('developer_opening_correction'), 1)
        again = [c for c in Provider.design_log if c['role'] == 'developer_opening_correction'][0]['user']
        self.assertEqual([p['code'] for p in again['problems']], ['text_painted'])
        self.assertEqual(again['your_css'], bad['css'])
        self.assertNotIn('03-5551234', style_of(files[R.PAGE]))
        self.assertEqual(SC_report(engine)['crew']['design']['rounds'][0]['kind'], 'guard')

    def test_still_refused_after_the_correction_fails_loudly_and_never_takes_the_libraries_look(self):
        bad = {'css': '.panel{display:none}'}
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)], developer_opening=[bad])
        engine, _ = crew_engine()
        with self.assertRaises(PD.PageDeveloperInvalid) as caught:
            engine.generator.generate(engine.architect.create_spec(PROMPT))
        self.assertEqual(roles().count('developer_opening') + roles().count('developer_opening_correction'), 2)   # never a third
        self.assertIsInstance(caught.exception, A.SiteContentInvalid)
        from omni_prod import worker_tasks as W
        self.assertEqual(W.failure_code(caught.exception), 'site_content_invalid')
        self.assertIn('hides_fact', str(caught.exception))
        crew = W._site_route_evidence(engine)['crew']['design']                  # what a failed build records
        self.assertIn('hides_fact', [p['code'] for p in crew['problems']])
        self.assertEqual(crew['calls'], len(Provider.design_log))


def build_with(**script):
    """build(), with the developer's answers scripted (the art director and the copywriter as in build())."""
    Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)], **script)
    engine, gw = crew_engine()
    files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(PROMPT))}
    return engine, gw, files


class TheDeveloperHasACeilingInCode(unittest.TestCase):
    def developer(self):
        engine, gw = crew_engine()
        dev = engine.generator.developer
        self.assertIsInstance(dev, PD.PageDeveloper)
        return dev

    def test_the_ceilings_are_stated(self):
        self.assertEqual((PD.MAX_CALLS, PD.MAX_REVISIONS, PD.MAX_COST_USD, PD.MAX_CORRECTIONS), (14, 2, Decimal('4.00'), 1))
        self.assertGreaterEqual(PD.MAX_CALLS, len(PD.GROUPS) * (1 + PD.MAX_CORRECTIONS) + PD.MAX_REVISIONS * (1 + PD.MAX_CORRECTIONS))

    def test_a_call_past_the_call_ceiling_is_refused_before_it_is_made(self):
        Provider.reset()
        dev = self.developer()
        dev.calls = PD.MAX_CALLS
        with self.assertRaises(PD.DesignCeiling):
            dev._ask(PD.SYSTEM, '{}', max_tokens=100, guard=PD.style_shape_guard, role='x')
        self.assertEqual(Provider.design_log, [])

    def test_a_call_past_the_cost_ceiling_is_refused_before_it_is_made(self):
        Provider.reset()
        dev = self.developer()
        dev.usage.append({'role': 'developer_frame', 'attempts': [{'metered_cost_usd': '8.01'}]})
        self.assertGreater(dev.spent(), PD.OWNER_MAX_COST_USD)
        with self.assertRaises(PD.DesignCeiling):
            dev._ask(PD.SYSTEM, '{}', max_tokens=100, guard=PD.style_shape_guard, role='x')
        self.assertEqual(Provider.design_log, [])

    def test_the_ceiling_error_is_a_budget_failure_and_the_rounds_one_a_content_failure(self):
        from omni_prod import worker_tasks as W
        for reason in ('design_cost_ceiling', 'design_call_ceiling'):
            self.assertEqual(W.failure_code(PD.DesignCeiling('x', stop_reason=reason)), 'model_budget_exhausted')
        self.assertEqual(W.failure_code(PD.DesignRoundsExhausted('x')), 'site_content_invalid')
        with self.assertRaises(ValueError):
            PD.DesignCeiling('x', stop_reason='content')


class TheOwnersPageWriterCeiling(unittest.TestCase):
    """The owner, 2026-12-22: 8 USD a build on his account, 4 USD on every other. Everything here goes through
    site_content.install, the generator and the repairer; only the provider's answer is a double."""
    OTHER = 'usr_someone_else'

    @staticmethod
    def earlier(spent):                    # a call this build already paid for, as agents._measured records one
        return {'role': 'earlier', 'max_tokens': 6000, 'measured': True, 'attempts': [
            {'model': 'm', 'outcome': 'success', 'input_tokens': 1, 'output_tokens': 1, 'metered_cost_usd': spent, 'authorized_cost_usd': spent,
             'max_tokens_sent': 6000, 'model_maximum': 128000, 'finish_reason': 'end_turn', 'truncated_at_model_maximum': False,
             'truncated_at_budget_allowance': False}]}

    def build_after_spending(self, spent, **kw):
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
        engine, _ = crew_engine(**kw)
        engine.generator.developer.usage.append(self.earlier(spent))
        files = engine.generator.generate(engine.architect.create_spec(PROMPT))
        return engine, files

    def crew_for_everyone(self):
        # the crew itself is the owner's alone today, so another account has no page developer at all; the ceiling must hold on
        # its own the day the crew is widened
        return mock.patch('omni_prod.site_content.crew_on', return_value=True)

    def stopped(self, spent, **kw):
        with self.assertRaises(PD.DesignCeiling) as caught:
            self.build_after_spending(spent, **kw)
        self.assertEqual(Provider.design_log, [])                        # refused before the call is made
        return caught.exception

    def test_the_owners_build_writes_its_pages_past_four_dollars_and_stops_past_eight(self):
        for spent in ('4.01', '7.00'):            # the five style calls of this build are added to it
            engine, files = self.build_after_spending(spent)
            self.assertTrue(files)
            self.assertEqual(SC_report(engine)['crew']['design']['bound'], {'calls': 14, 'cost_usd': '8.00'})
        self.assertIn('$8.00 for one build ($8.01 spent)', str(self.stopped('8.01')))

    def test_another_account_stays_at_four_dollars(self):
        with self.crew_for_everyone():
            engine, _ = self.build_after_spending('3.00', account=self.OTHER)
            self.assertEqual(SC_report(engine)['crew']['design']['bound'], {'calls': 14, 'cost_usd': '4.00'})
            self.assertIn('$4.00 for one build ($4.01 spent)', str(self.stopped('4.01', account=self.OTHER)))

    def test_an_operator_list_of_founders_does_not_widen_it(self):
        with self.crew_for_everyone():
            self.stopped('4.01', account=self.OTHER, OMNI_FOUNDER_ACCOUNT_IDS=self.OTHER)

    def test_off_puts_the_owner_back_on_four_dollars_and_an_unknown_value_raises_for_every_account(self):
        self.stopped('4.01', OMNI_SITE_PAGE_WRITER_CEILING='off')
        for account in (OWNER_ID, self.OTHER):
            for value in ('8', 'on', 'all', ''):
                with self.subTest(account=account, value=value), self.assertRaisesRegex(ValueError, 'OMNI_SITE_PAGE_WRITER_CEILING'):
                    crew_engine(account=account, OMNI_SITE_PAGE_WRITER_CEILING=value)

    def test_the_call_ceiling_is_the_same_on_both_accounts(self):
        with self.crew_for_everyone():
            for account in (OWNER_ID, self.OTHER):
                dev = crew_engine(account=account)[0].generator.developer
                dev.calls = PD.MAX_CALLS
                with self.assertRaises(PD.DesignCeiling) as caught:
                    dev._ask(PD.SYSTEM, '{}', max_tokens=100, guard=PD.style_shape_guard, role='x')
                self.assertEqual(caught.exception.stop_reason, 'design_call_ceiling')

    def test_a_build_stopped_by_the_ceiling_tells_the_customer_it_was_the_money(self):
        from omni_prod.worker_tasks import failure_code
        from tests.test_plain_words_failure_and_approval import CUSTOMER, failed, run_js
        exc = self.stopped('8.01')
        self.assertEqual(failure_code(exc), 'model_budget_exhausted')
        for lang, money, content in (('he', 'לתקרת ההוצאה', 'תוכן'), ('en', 'spending limit', 'content'), ('ar', 'حدّ الإنفاق', 'محتوى')):
            said = run_js(f'failureView({json.dumps(failed(failure_code(exc), str(exc)))}).text', lang=lang, me=CUSTOMER)
            self.assertIn(money, said)
            self.assertNotIn(content, said)

    def test_a_build_stopped_by_the_call_ceiling_says_steps_and_not_that_the_request_is_too_big(self):
        from omni_prod.worker_tasks import failure_code
        from tests.test_plain_words_failure_and_approval import CUSTOMER, failed, run_js
        with mock.patch.object(PD, 'MAX_CALLS', 1):                      # the first stylesheet takes five calls
            Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
            engine, _ = crew_engine()
            with self.assertRaises(PD.DesignCeiling) as caught:
                engine.generator.generate(engine.architect.create_spec(PROMPT))
        exc = caught.exception
        self.assertEqual((exc.stop_reason, failure_code(exc)), ('design_call_ceiling', 'model_budget_exhausted'))
        for lang, steps, too_big, money in (('he', 'בכל הצעדים', 'גדולה מדי', 'ההוצאה'), ('en', 'all the steps', 'too big', 'spending'),
                                            ('ar', 'جميع الخطوات', 'كبير جدًا', 'الإنفاق')):
            said = run_js(f'failureView({json.dumps(failed(failure_code(exc), str(exc)))}).text', lang=lang, me=CUSTOMER)
            self.assertIn(steps, said)
            self.assertNotIn(too_big, said)
            self.assertNotIn(money, said)

    def test_the_words_of_both_ceilings_are_the_ones_the_owner_approved(self):
        """The whole sentence the customer reads, letter for letter (the owner 2026-12-23): a cut or a stray letter is a failure."""
        from tests.test_plain_words_failure_and_approval import CUSTOMER, failed, run_js
        money = 'the page developer reached its ceiling of $8.00 for one build ($8.01 spent)'
        calls = 'the page developer reached its ceiling of 14 calls for one build'
        said = {
            'he': ('עיצוב העמודים הגיע לתקרת ההוצאה שלו לבנייה אחת, ולכן הבנייה נעצרה לפני שהסתיימה.',
                   'עיצוב העמודים השתמש בכל הצעדים שמותרים לו בבנייה אחת, ולכן הבנייה נעצרה לפני שהסתיימה.',
                   ' אפשר לנסות שוב: לחצו על "לנסות לבנות שוב".'),
            'en': ('The page design reached its spending limit for one build, so the build stopped before it finished.',
                   'The page design used all the steps it is allowed in one build, so the build stopped before it finished.',
                   ' You can try again: press "Try building again".'),
            'ar': ('بلغ تصميم الصفحات حدّ الإنفاق المخصص له في بناء واحد، لذلك توقف البناء قبل أن ينتهي.',
                   'استنفد تصميم الصفحات جميع الخطوات المسموح له بها في بناء واحد، لذلك توقف البناء قبل أن ينتهي.',
                   ' يمكنكم المحاولة مرة أخرى: اضغطوا على "محاولة البناء مرة أخرى".')}
        for lang, (spent, steps, retry) in said.items():
            for message, words in ((money, spent), (calls, steps)):
                with self.subTest(lang=lang, message=message):
                    view = f'failureView({json.dumps(failed("model_budget_exhausted", message))}).text'
                    self.assertEqual(run_js(view, lang=lang, me=CUSTOMER), words + retry)

    def test_after_either_ceiling_the_screen_and_the_conversation_offer_the_same_retry(self):
        from omni_prod.build_announcement import message_for
        from tests.test_plain_words_failure_and_approval import CUSTOMER, failed, run_js
        money = 'the page developer reached its ceiling of $8.00 for one build ($8.01 spent)'
        calls = 'the page developer reached its ceiling of 14 calls for one build'
        for lang in ('he', 'en', 'ar'):
            chat = message_for(build_id='bld_x', error_code='model_budget_exhausted', billing=None, lang=lang)
            self.assertEqual(chat['interpretation']['actions'][0]['type'], 'retry_build')
            for message in (money, calls):
                with self.subTest(lang=lang, message=message):
                    view = run_js(f'failureView({json.dumps(failed("model_budget_exhausted", message))})', lang=lang, me=CUSTOMER)
                    self.assertEqual(view['action'], 'retry')
                    self.assertIn(f'"{view["label"]}"', chat['content'])          # the button the conversation names
            other = run_js(f'failureView({json.dumps(failed("model_budget_exhausted", "external model budget exceeded"))})', lang=lang, me=CUSTOMER)
            self.assertEqual(other['action'], 'edit')                              # the whole build's budget: unchanged

    def test_a_repair_stopped_by_the_ceiling_says_so_too(self):
        from types import SimpleNamespace
        from omni_prod.worker_tasks import evaluate_release_gates
        from tests.test_plain_words_failure_and_approval import OWNER, failed, run_js
        engine, files = self.build_after_spending('0')
        engine.generator.developer.usage.append(self.earlier('8.01'))
        finding = {'acceptance_id': 'VISUAL', 'message': 'the headline overflows the phone viewport (390px)', 'evidence': 'shot'}
        with self.assertRaises(RepairDeclined) as caught:
            engine.repairer.repair(spec=None, repo_summary={'_repository': {f.path: f.content for f in files}}, failures=[finding])
        self.assertEqual((caught.exception.stop_reason, caught.exception.paid_call), ('design_cost_ceiling', False))
        ok = SimpleNamespace(passed=True, score=90, minimum_score=80, blockers=(), publish_allowed=True)
        for reason, word, said in (('design_cost_ceiling', 'its cost ceiling', 'spending limit'), ('design_call_ceiling', 'its call ceiling', 'limit of calls')):
            result = SimpleNamespace(status='failed', stop_reason=reason, repair_rounds=1, repository={},
                                     report=SimpleNamespace(passed=False, failures=(SimpleNamespace(acceptance_id='VISUAL', message='x', evidence=''),)))
            text = evaluate_release_gates(result=result, quality=ok, security=ok, rights=ok)[2]
            self.assertIn(word, text)
            self.assertNotIn('refused by the content checks', text)
            line = run_js(f'stopReasonLine({json.dumps(failed("verification_failed", repair_stop_reason=reason))})', lang='en', me=OWNER)
            self.assertIn(said, line)


class TheCrewsPage(unittest.TestCase):
    def test_the_page_carries_the_developers_layer_and_the_repository_keeps_it(self):
        engine, gw, files = build()
        page = files[R.PAGE]
        self.assertIn(PD.assemble(stub.all_styles()), style_of(page))
        self.assertNotIn('[data-direction="formal"] .panel{', style_of(page))
        record = R.read_design(files[R.DESIGN_JSON])
        self.assertEqual(record['css'], stub.all_styles())
        self.assertEqual((record['revisions'], record['schema']), (0, R.DESIGN_SCHEMA))
        from omni_prod.site_content import design_brief as DB
        self.assertEqual(record['brief'], DB.fingerprint(brief_for(PROMPT)))
        # the fixed tests of the build still read what they always read
        for fact in json.loads(files[R.FACTS_JSON])['spans']:
            self.assertIn(' '.join(fact.split()), re.sub(r'<[^>]+>', '', page.split('</head>')[1]).replace(' ', ' '))

    def test_the_evidence_says_what_the_developer_did(self):
        engine, _, _ = build()
        design = SC_report(engine)['crew']['design']
        self.assertEqual((design['schema'], design['groups'], design['calls'], design['rounds']),
                         (PD.SCHEMA, list(PD.GROUPS), 5, []))
        self.assertEqual(design['chars'], len(PD.assemble(stub.all_styles())))

    def test_another_account_has_no_developer_and_no_design_file(self):
        Provider.reset(content=[content_for(PROMPT)])
        engine, _ = crew_engine(account='usr_someone_else')
        self.assertIsNone(engine.generator.developer)
        files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(PROMPT))}
        self.assertNotIn(R.DESIGN_JSON, files)
        self.assertEqual(Provider.design_log, [])
        self.assertNotIn(PD.assemble(stub.all_styles()), style_of(files[R.PAGE]))        # the library's own look, as on main

    def test_the_developers_usage_is_in_the_builds_totals(self):
        engine, _, _ = build()
        usage = SC_report(engine)['content_usage']
        self.assertEqual(len(usage['per_call']), 1 + 5 + 1 + 1)               # director, five groups, copywriter, reviewer


# ---- the look's findings go back to the developer ---------------------------------------------------------------------
class TheOwnersTable(unittest.TestCase):
    def test_on_the_libraries_route_the_look_is_the_platforms(self):
        for aid in sorted(O.DESIGN_OWNED):
            self.assertEqual(O.owner_of(aid), 'platform', aid)

    def test_on_the_crews_route_the_look_is_the_developers(self):
        for aid in sorted(O.DESIGN_OWNED):
            self.assertEqual(O.owner_of(aid, crew=True), 'design', aid)
        for aid in ('gate-G3-a11y_contrast', 'gate-G3-a11y_focus', 'VISUAL', 'gate-RTL-verify', 'gate-APPLE'):
            self.assertIn(aid, O.DESIGN_OWNED)

    def test_everything_else_keeps_its_owner_on_the_crews_route(self):
        for aid, owner in O.OWNER.items():
            if aid not in O.DESIGN_OWNED and aid.rstrip('-') == aid and owner != O.BY_FINDING:
                self.assertEqual(O.owner_of(aid, crew=True), owner, aid)
        self.assertEqual(O.owner_of('gate-G3-a11y_labels', crew=True), 'platform')      # the markup is the platform's
        self.assertEqual(O.owner_of('PREVIEW', crew=True), 'platform')
        self.assertEqual(O.owner_of('VISUAL_EXCEPTION', crew=True), 'platform')         # a check that crashed judged nothing
        self.assertEqual(O.owner_of('gate-SITE_CLAIMS', crew=True), 'content')

    def test_an_unknown_id_still_stops_loudly_on_the_crews_route(self):
        with self.assertRaises(O.Unowned):
            O.owner_of('gate-NOT-A-THING', crew=True)

    def test_design_is_one_of_the_owners(self):
        self.assertIn('design', O.OWNERS)


class ThePrepassSendsTheLooksFindingsToTheDeveloper(unittest.TestCase):
    def test_a_design_gate_finding_is_revised_in_place_and_the_page_is_clean(self):
        bad = {'css': '.title{font-size:17px}'}
        fix = {'edits': [{'group': 'offer', 'old': '.title{font-size:17px}', 'new': '.title{font-size:var(--text-40)}'}]}
        with mock.patch.dict(os.environ, GATE_APPLE_BLOCK):
            engine, gw, files = build_with(developer_offer=[bad], developer_revision=[fix])
        self.assertEqual(roles()[-1], 'developer_revision')
        self.assertEqual(roles().count('developer_revision'), 1)
        asked = [c for c in Provider.design_log if c['role'] == 'developer_revision'][0]['user']
        self.assertEqual([f['id'] for f in asked['findings']], ['gate-APPLE'])
        self.assertIn('PX_OFF_SCALE', asked['findings'][0]['message'])
        self.assertEqual(asked['stylesheet']['offer'], bad['css'])
        usage = SC_report(engine)['content_usage']['per_call']
        self.assertEqual([c['max_tokens'] for c in usage if c['role'] == 'developer_revision'], [PD.REVISE_MAX_TOKENS])
        self.assertNotIn('17px', files[R.PAGE])
        self.assertIn('.title{font-size:var(--text-40)}', files[R.PAGE])
        record = R.read_design(files[R.DESIGN_JSON])
        self.assertEqual(record['revisions'], 1)
        self.assertEqual(record['css']['offer'], '.title{font-size:var(--text-40)}')
        self.assertEqual(SC_report(engine)['crew']['design']['revisions'], 1)

    def test_the_same_finding_stops_the_build_after_two_rounds_and_never_a_third_call(self):
        bad = {'css': '.title{font-size:17px}'}
        fixes = [{'edits': [{'group': 'offer', 'old': '.title{font-size:17px}', 'new': '.title{font-size:18px}'}]},
                 {'edits': [{'group': 'offer', 'old': '.title{font-size:18px}', 'new': '.title{font-size:19px}'}]}]
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)], developer_offer=[bad],
                       developer_revision=fixes)
        with mock.patch.dict(os.environ, GATE_APPLE_BLOCK):
            engine, _ = crew_engine()
            with self.assertRaises(PD.DesignRoundsExhausted) as caught:
                engine.generator.generate(engine.architect.create_spec(PROMPT))
        self.assertEqual(roles().count('developer_revision'), PD.MAX_REVISIONS)
        self.assertIn('PX_OFF_SCALE', str(caught.exception))
        self.assertIsInstance(caught.exception, A.SiteContentInvalid)

    def test_the_same_finding_is_the_platforms_without_the_crew_and_the_developers_with_it(self):
        def owners_of(engine):
            engine.generator.generate(engine.architect.create_spec(PROMPT))
            html = a_crew_page()[0].replace('</style>', '.title{font-size:17px}</style>', 1)
            found = A.prepass(engine, engine.site_route, html, engine.site_sheet, None)
            return [f['owner'] for f in found['block'] if f['acceptance_id'] == 'gate-APPLE']
        with mock.patch.dict(os.environ, GATE_APPLE_BLOCK):
            Provider.reset(content=[content_for(PROMPT)])
            plain, _ = crew_engine(account='usr_someone_else')
            self.assertEqual(set(owners_of(plain)), {'platform'})
            Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
            crew, _ = crew_engine()
            self.assertEqual(set(owners_of(crew)), {'design'})


class AFindingAfterTheSandboxGoesBackToTheDeveloper(unittest.TestCase):
    FINDING = {'acceptance_id': 'VISUAL', 'message': 'the headline overflows the phone viewport (390px)', 'evidence': 'shot'}

    def built(self):
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
        engine, gw = crew_engine()
        spec = engine.architect.create_spec(PROMPT)
        files = {f.path: f.content for f in engine.generator.generate(spec)}
        return engine, spec, files

    def repair(self, engine, spec, files, findings=None):
        return engine.repairer.repair(spec=spec, repo_summary={'_repository': files}, failures=findings or [dict(self.FINDING)])

    def test_the_repairer_asks_the_developer_for_edits_and_ships_the_new_layer(self):
        engine, spec, files = self.built()
        fix = {'edits': [{'group': 'opening', 'old': '.hero h1{font-size:var(--text-56);line-height:1.08;max-inline-size:20ch}',
                          'new': '.hero h1{font-size:var(--text-40);line-height:1.1;max-inline-size:16ch}'}]}
        Provider.script['developer_revision'] = [fix]
        patch = {p.path: p.content for p in self.repair(engine, spec, files)}
        self.assertIn('.hero h1{font-size:var(--text-40);line-height:1.1;max-inline-size:16ch}', patch[R.PAGE])
        self.assertNotIn('--text-56);line-height:1.08', patch[R.PAGE])
        record = R.read_design(patch[R.DESIGN_JSON])
        self.assertEqual(record['revisions'], 1)
        self.assertIn('--text-40', record['css']['opening'])
        self.assertEqual(json.loads(patch[R.SITE_JSON])['document'], json.loads(files[R.SITE_JSON])['document'])   # copy untouched
        asked = [c for c in Provider.design_log if c['role'] == 'developer_revision'][0]['user']
        self.assertEqual(asked['findings'][0]['id'], 'VISUAL')
        self.assertEqual(asked['stylesheet'], stub.all_styles())
        self.assertEqual([c for c in roles() if c.startswith('developer_revision')], ['developer_revision'])
        self.assertEqual(engine.repairer.trace[-1]['design_revisions'], 1)

    def test_a_repair_that_changes_the_css_makes_the_reviewers_verdict_stale_in_the_evidence(self):
        """Review of #737 (G3): the reviewer judged the CSS before the repair; no new look is paid for, so the evidence must not
        say `passed` for a stylesheet nobody reviewed."""
        engine, spec, files = self.built()
        before = engine.site_report['crew']['review']
        self.assertEqual(before['outcome'], 'passed')
        self.assertNotIn('review_stale_after_repair', before)
        Provider.script['developer_revision'] = [{'edits': [{'group': 'opening',
            'old': '.hero h1{font-size:var(--text-56);line-height:1.08;max-inline-size:20ch}',
            'new': '.hero h1{font-size:var(--text-40)}'}]}]
        self.repair(engine, spec, files)
        after = engine.site_report['crew']['review']
        self.assertEqual((after['outcome'], after['reviewed_outcome'], after['review_stale_after_repair']), ('stale_after_repair', 'passed', True))

    def test_a_review_that_never_ran_is_not_marked_stale(self):
        """Review of #737 (N-c): `stale` is for a verdict that existed; a build whose review did not run keeps `not_run`."""
        engine, spec, files = self.built()
        engine.site_report['crew']['review']['outcome'] = 'not_run'
        Provider.script['developer_revision'] = [{'edits': [{'group': 'opening',
            'old': '.hero h1{font-size:var(--text-56);line-height:1.08;max-inline-size:20ch}',
            'new': '.hero h1{font-size:var(--text-40)}'}]}]
        self.repair(engine, spec, files)
        after = engine.site_report['crew']['review']
        self.assertEqual(after['outcome'], 'not_run')
        self.assertNotIn('review_stale_after_repair', after)

    def test_a_repair_that_leaves_the_css_as_it_was_does_not_make_the_verdict_stale(self):
        engine, spec, files = self.built()
        same = '.hero h1{font-size:var(--text-56);line-height:1.08;max-inline-size:20ch}'
        Provider.script['developer_revision'] = [{'edits': [{'group': 'opening', 'old': same, 'new': same}]}]
        self.repair(engine, spec, files)
        after = engine.site_report['crew']['review']
        self.assertEqual(after['outcome'], 'passed')
        self.assertNotIn('review_stale_after_repair', after)

    def test_a_third_round_is_refused_loudly(self):
        engine, spec, files = self.built()
        css = stub.all_styles()['opening']
        edits, state = [], css
        for n in (40, 32):
            nxt = state.replace('var(--text-56)' if n == 40 else 'var(--text-40)', f'var(--text-{n})')
            edits.append({'edits': [{'group': 'opening', 'old': state, 'new': nxt}]})
            state = nxt
        Provider.script['developer_revision'] = edits
        patch = {p.path: p.content for p in self.repair(engine, spec, files)}
        files = {**files, **patch}
        patch = {p.path: p.content for p in self.repair(engine, spec, files)}
        self.assertEqual(R.read_design(patch[R.DESIGN_JSON])['revisions'], 2)
        files = {**files, **patch}
        with self.assertRaises(RepairDeclined) as caught:
            self.repair(engine, spec, files)
        self.assertEqual(caught.exception.stop_reason, 'site_content_invalid')
        self.assertFalse(caught.exception.paid_call)
        self.assertEqual(roles().count('developer_revision'), PD.MAX_REVISIONS)

    def test_a_build_resumed_after_a_crash_reads_the_layer_and_the_rounds_spent_from_its_repository(self):
        engine, spec, files = self.built()
        Provider.script['developer_revision'] = [
            {'edits': [{'group': 'proof', 'old': '.faq summary{font-family:var(--font-display);font-size:var(--text-20)}',
                        'new': '.faq summary{font-family:var(--font-display);font-size:var(--text-24)}'}]}]
        patch = {p.path: p.content for p in self.repair(engine, spec, files)}
        files = {**files, **patch}
        # a new worker process: a fresh install of the route, which holds neither the stylesheet nor the count
        Provider.reset(art_director=[brief_for(PROMPT)], content=[content_for(PROMPT)])
        fresh, _ = crew_engine()
        fresh.generator.generate(fresh.architect.create_spec(PROMPT))          # (the route needs its sheet; the layer is discarded)
        fresh.site_design = None
        fresh.generator.developer.revisions = 0
        Provider.script['developer_revision'] = [
            {'edits': [{'group': 'proof', 'old': '.faq summary{font-family:var(--font-display);font-size:var(--text-24)}',
                        'new': '.faq summary{font-family:var(--font-display);font-size:var(--text-20)}'}]}]
        patch = {p.path: p.content for p in fresh.repairer.repair(spec=spec, repo_summary={'_repository': files},
                                                                  failures=[dict(self.FINDING)])}
        self.assertEqual(R.read_design(patch[R.DESIGN_JSON])['revisions'], 2)          # 1 from the repository + this round
        sent = [c for c in Provider.design_log if c['role'] == 'developer_revision'][0]['user']
        self.assertIn('var(--text-24)', sent['stylesheet']['proof'])                    # the repository's layer, not the stub's

    def test_without_a_developer_the_same_finding_is_the_platforms_and_declines_with_no_paid_call(self):
        Provider.reset(content=[content_for(PROMPT)])
        engine, _ = crew_engine(account='usr_someone_else')
        spec = engine.architect.create_spec(PROMPT)
        files = {f.path: f.content for f in engine.generator.generate(spec)}
        with self.assertRaises(RepairDeclined) as caught:
            self.repair(engine, spec, files)
        self.assertEqual(caught.exception.stop_reason, 'platform_render_defect')
        self.assertFalse(caught.exception.paid_call)
        self.assertEqual(Provider.design_log, [])

    def test_a_revision_the_guard_refuses_is_corrected_once_and_then_declined(self):
        engine, spec, files = self.built()
        old = '.hero{border-block-end:1px solid var(--color-border)}'
        bad = {'edits': [{'group': 'opening', 'old': old, 'new': '.hero{display:none}'}]}
        Provider.script['developer_revision'] = [bad]
        with self.assertRaises(RepairDeclined) as caught:
            self.repair(engine, spec, files)
        self.assertEqual(caught.exception.stop_reason, 'site_content_invalid')
        self.assertTrue(caught.exception.paid_call)
        self.assertEqual(roles()[-2:], ['developer_revision', 'developer_revision_correction'])

    def test_an_edit_that_does_not_match_exactly_once_is_a_problem_and_nothing_is_applied(self):
        css = stub.all_styles()
        _, problems = PD.apply_edits(css, [{'group': 'opening', 'old': 'nope', 'new': 'x'},
                                           {'group': 'zzz', 'old': 'a', 'new': 'b'},
                                           {'group': 'offer', 'old': '', 'new': 'b'},
                                           {'group': 'frame', 'old': 'h1,h2,h3{', 'new': 'h1{'}, {'group': 'frame'}])
        self.assertEqual([p['code'] for p in problems], ['edit_old', 'edit_group', 'edit_old', 'edit_shape'])
        applied, ok = PD.apply_edits(css, [{'group': 'frame', 'old': 'h1,h2,h3{', 'new': 'h1{'}])
        self.assertEqual(ok, [])
        self.assertTrue(applied['frame'].startswith('body{') and 'h1{font-family' in applied['frame'])
        self.assertEqual(css, stub.all_styles())


class TheStylesheetIsOnePiece(unittest.TestCase):
    def test_assemble_is_the_groups_in_order_minified(self):
        css = {'contact': '.a { color: var(--color-text); }', 'frame': '/* c */ body { margin: 0 }'}
        self.assertEqual(PD.assemble(css), 'body{margin:0}.a{color:var(--color-text)}')
        with self.assertRaises(ValueError):
            PD.assemble({'footer': 'a{}'})


if __name__ == '__main__':
    unittest.main()
