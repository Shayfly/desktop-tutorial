"""FLOW and a drawer that is not on the screen (2026-12-25, the restaurant audit): a menu button whose aria-expanded flips while its drawer
stays off the screen, or opens away from the right edge of a right-to-left page, is FLOW_MENU_DEAD (click_flow.menu_off_screen). The walks
are real Chromium runs through the real probe and the real sandbox request (tests/test_click_flow.py's LocalBrowserSandbox), at 390 and
320 px. The section library's own drawer (the content route's) passes in RTL and LTR. Mutations: negative_controls/flow_drawer.json."""
import os
import re
import unittest
from unittest import mock

from omni_prod import click_flow as CF
from omni_prod import section_library as L
from omni_prod.section_library import demo_law_firm as D
from omni_prod.section_library import open_resources as OR
from tests.test_click_flow import BRIEF, CRITERIA, HAVE_BROWSER, product, walk

VIEWS = {'phone': (390, 844, True), 'narrow': (320, 640, True)}


def head(direction='rtl'):
    lang = 'he' if direction == 'rtl' else 'en'
    return (f'<!doctype html><html lang="{lang}" dir="{direction}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1"></head><body>')


def drawer_page(direction, *, opened_css, closed_css='transform: translateX(110%);', side='right'):
    """A header with a menu button that flips aria-expanded and a fixed full-height drawer; `opened_css` is where it goes when open (the slide
    takes --slide, 0.2 s unless the closed state sets it)."""
    return product(head(direction) + f'''
<style>#nav {{ position: fixed; top: 0; {side}: 0; height: 100vh; width: 80vw; background: #fff; transition: transform var(--slide, .2s); {closed_css} }}
#nav.open {{ {opened_css} }}</style>
<header><button id="menu" type="button" aria-expanded="false" aria-controls="nav" aria-label="menu">=</button>
<nav id="nav"><a href="#about">about</a></nav></header>
<section id="about"><h2>about</h2><a href="tel:+972501234567">050-1234567</a></section>
<script>
const btn = document.getElementById('menu'), nav = document.getElementById('nav');
btn.addEventListener('click', () => {{ const open = btn.getAttribute('aria-expanded') === 'true';
  btn.setAttribute('aria-expanded', String(!open)); nav.classList.toggle('open', !open); }});
</script></body></html>''')


def wrapped_drawer_page(*, spinner=False):
    """A drawer moved by its wrapper (aria-controls names the inner list, 0.9 s slide on the wrapper); with `spinner`, an endless animation
    inside the drawer too: the probe waits at most CTL_SETTLE_MS and measures."""
    spin = ('<i class="spin"></i><style>.spin{display:inline-block;width:1rem;height:1rem;border:2px solid #000;animation:r 1s linear infinite}'
            '@keyframes r{to{transform:rotate(360deg)}}</style>') if spinner else ''
    return product(head('rtl') + f'''
<style>#wrap {{ position: fixed; top: 0; right: 0; height: 100vh; width: 80vw; background: #fff; transition: transform .9s; transform: translateX(110%); }}
#wrap.open {{ transform: none; }} #nav {{ height: 100%; }}</style>
<header><button id="menu" type="button" aria-expanded="false" aria-controls="nav" aria-label="menu">=</button>
<div id="wrap"><nav id="nav"><a href="#about">about</a>{spin}</nav></div></header>
<section id="about"><h2>about</h2><a href="tel:+972501234567">050-1234567</a></section>
<script>
const btn = document.getElementById('menu'), wrap = document.getElementById('wrap');
btn.addEventListener('click', () => {{ const open = btn.getAttribute('aria-expanded') === 'true';
  btn.setAttribute('aria-expanded', String(!open)); wrap.classList.toggle('open', !open); }});
</script></body></html>''')


def library_page(direction):
    """The section library's real page with its real drawer (menu.js, menu.css inlined: the test server serves every path as HTML)."""
    contract = D.build()[1]
    html = L.page(D.CONTENT, contract)[0]
    html = re.sub(r'<link[^>]+fonts\.g[^>]+>', '', html)
    files = OR.site_files(html)
    css = next(t for p, t in files.items() if p.endswith('menu.css'))
    js = next(t for p, t in files.items() if p.endswith('menu.js'))
    html = re.sub(r'<link[^>]+menu\.css[^>]*>', lambda m: f'<style>{css}</style>', html)
    html = re.sub(r'<script[^>]+menu\.js[^>]*></script>', lambda m: f'<script>{js}</script>', html)
    if direction == 'ltr':
        html = html.replace('lang="he" dir="rtl"', 'lang="en" dir="ltr"', 1)
    return product(html)


_CACHE: dict = {}


def walked(name, repo):
    if name not in _CACHE:
        with mock.patch.object(CF, 'VIEWPORTS', VIEWS):
            _CACHE[name] = walk(repo, 'warn', brief=BRIEF, criteria=CRITERIA)
    return _CACHE[name][0]


def menu_dead(gate) -> list:
    return [f for f in gate.last_check['findings'] if f['code'] == 'FLOW_MENU_DEAD']


def menu_promises(gate) -> dict:
    """{viewport: status} of the menu button's promise: a walk that never pressed it (not_run) proves nothing either way."""
    return {p['promise'].split(':', 1)[0]: p['status'] for p in gate.last_check['promises'] if ':button:' in p['promise']}


# ---- the rule, without a browser ------------------------------------------------------------------------------------------------
def box(label='menu', **kw):
    out = {'left': 78, 'right': 390, 'width': 312, 'height': 844, 'vw': 390, 'vh': 844, 'inside': 1.0, 'rtl': True}
    out.update(kw)
    return {'menu_box': out, 'expanded_after': 'true', 'label': label, 'tag': 'button'}


class TheRule(unittest.TestCase):
    def test_an_open_drawer_on_the_screen_at_the_right_edge_of_an_rtl_page_is_fine(self):
        self.assertIsNone(CF.menu_off_screen(box()))

    def test_a_drawer_mostly_off_the_screen_is_dead(self):
        self.assertEqual(CF.menu_off_screen(box(inside=0.2)), 'the menu opened, but only 20% of it is on the screen')

    def test_a_side_drawer_at_the_left_of_an_rtl_page_is_dead(self):
        self.assertIn('away from the right edge', CF.menu_off_screen(box(left=0, right=312)))

    def test_ltr_and_a_dropdown_are_not_judged_by_their_side(self):
        self.assertIsNone(CF.menu_off_screen(box(left=0, right=312, rtl=False)))
        self.assertIsNone(CF.menu_off_screen(box(left=0, right=312, height=200)))            # a dropdown under the header, not a side drawer

    def test_a_disclosure_that_names_no_menu_is_not_judged(self):
        # review of 2026-12-25: "show more" and an FAQ answer open below the button, often past the screen; they are no menu
        self.assertIsNone(CF.menu_off_screen(box(label='הצג עוד', inside=0.25)))
        self.assertIsNone(CF.menu_off_screen(box(label='כמה זמן לוקח?', left=0, right=312)))
        self.assertIsNotNone(CF.menu_off_screen({**box(label='', inside=0.25), 'controls': 'site-menu'}))     # the id it controls names a menu

    def test_the_side_rule_is_for_a_phones_width_only(self):
        # a desktop dropdown is tall and narrower than the window; the right-edge rule is a phone drawer's
        desktop = box(left=600, right=900, width=300, height=520, vw=1280, vh=800)
        self.assertIsNone(CF.menu_off_screen(desktop, mobile=False))
        self.assertIn('right edge', CF.menu_off_screen(desktop, mobile=True))

    def test_the_judge_passes_the_width_of_the_viewport(self):
        r = {**box(left=600, right=900, width=300, height=520, vw=1280, vh=800), 'tag': 'button', 'toggle': True, 'effects': ['toggle'],
             'ctl_exists': True, 'controls': 'nav'}
        with mock.patch.object(CF, '_did_something', lambda r: True):           # the toggle did flip: only where the menu is, is judged
            self.assertEqual(CF._judge_action(r, None, 'desktop'), {'status': 'pass'})
            self.assertEqual(CF._judge_action(r, None, 'phone')['finding']['code'], 'FLOW_MENU_DEAD')
            self.assertEqual(CF._judge_action(r, None, 'tablet-unknown'), {'status': 'pass'})          # an unknown width: no side rule

    def test_the_menu_words_are_the_probes_own(self):
        probe = re.search(r'MENU_WORDS = "([^"]+)"', CF._PROBE).group(1)
        self.assertEqual(CF.MENU_NAME.pattern, probe)

    def test_a_closed_menu_or_no_measure_is_not_judged(self):
        self.assertIsNone(CF.menu_off_screen({'menu_box': {'inside': 0}, 'expanded_after': 'false', 'label': 'menu'}))
        self.assertIsNone(CF.menu_off_screen({'expanded_after': 'true'}))


# ---- real Chromium, 390 and 320 px ----------------------------------------------------------------------------------------------
@unittest.skipUnless(HAVE_BROWSER, 'NOT_RUN: no local Chromium and Playwright')
@unittest.skipIf(os.environ.get('OMNI_TESTS_NO_BROWSER') == '1', 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1 (a control outside the browser job)')
@unittest.skipIf(os.environ.get('OMNI_M4_ACCEPTANCE_W_NESTED') == '1', 'real browser: run once in the main suite')
class DrawersInARealBrowser(unittest.TestCase):
    def test_a_drawer_that_slides_in_from_the_right_of_an_rtl_page_passes(self):
        gate = walked('good-rtl', drawer_page('rtl', opened_css='transform: none;'))
        self.assertEqual(menu_dead(gate), [], gate.last_check)
        self.assertEqual(menu_promises(gate), {'phone': 'pass', 'narrow': 'pass'}, gate.last_check)

    def test_a_drawer_that_slides_in_slowly_is_measured_where_it_stops_and_passes(self):
        # 0.9 s: twice the probe's watch after a click (SETTLE_MS 450); the probe waits for the drawer's own animation (CTL_SETTLE, at most 1 s)
        gate = walked('slow-rtl', drawer_page('rtl', opened_css='transform: none;', closed_css='transform: translateX(110%); --slide: .9s;'))
        self.assertEqual(menu_dead(gate), [], gate.last_check)
        self.assertEqual(menu_promises(gate), {'phone': 'pass', 'narrow': 'pass'}, gate.last_check)

    def test_a_drawer_moved_by_its_wrapper_is_measured_where_it_stops_and_passes(self):
        gate = walked('wrapped', wrapped_drawer_page())
        self.assertEqual(menu_promises(gate), {'phone': 'pass', 'narrow': 'pass'}, gate.last_check)

    def test_an_endless_animation_in_the_drawer_does_not_hold_the_probe(self):
        import time
        t0 = time.time()
        gate = walked('spinner', wrapped_drawer_page(spinner=True))
        self.assertEqual(menu_promises(gate), {'phone': 'pass', 'narrow': 'pass'}, gate.last_check)
        self.assertLess(time.time() - t0, 120)

    def test_a_drawer_that_stays_off_the_screen_is_menu_dead_at_both_widths(self):
        gate = walked('off', drawer_page('rtl', opened_css='transform: translateX(110%);'))
        found = menu_dead(gate)                                    # one finding per place: the gate folds the same button across widths
        self.assertTrue(found and all('of it is on the screen' in f['why'] for f in found), gate.last_check)
        dead = {p['promise'].split(':', 1)[0]: p.get('code') for p in gate.last_check['promises'] if ':button:' in p['promise']}
        self.assertEqual(dead, {'phone': 'FLOW_MENU_DEAD', 'narrow': 'FLOW_MENU_DEAD'}, gate.last_check)

    def test_a_drawer_that_opens_on_the_left_of_an_rtl_page_is_menu_dead(self):
        gate = walked('left-rtl', drawer_page('rtl', side='left', closed_css='transform: translateX(-110%);', opened_css='transform: none;'))
        self.assertTrue(menu_dead(gate) and all('right edge' in f['why'] for f in menu_dead(gate)), gate.last_check)
        self.assertEqual(menu_promises(gate), {'phone': 'fail', 'narrow': 'fail'}, gate.last_check)

    def test_a_drawer_that_opens_on_the_left_of_an_ltr_page_passes(self):
        gate = walked('left-ltr', drawer_page('ltr', side='left', closed_css='transform: translateX(-110%);', opened_css='transform: none;'))
        self.assertEqual(menu_dead(gate), [], gate.last_check)
        self.assertEqual(menu_promises(gate), {'phone': 'pass', 'narrow': 'pass'}, gate.last_check)

    def test_the_section_librarys_own_drawer_passes_in_rtl_and_ltr(self):
        for direction in ('rtl', 'ltr'):
            with self.subTest(direction=direction):
                gate = walked(f'library-{direction}', library_page(direction))
                self.assertEqual(menu_dead(gate), [], gate.last_check)
                self.assertEqual(set(menu_promises(gate).values()), {'pass'}, gate.last_check)          # the drawer was pressed and opened, at both widths
                self.assertEqual(set(menu_promises(gate)), {'phone', 'narrow'}, gate.last_check)


if __name__ == '__main__':
    unittest.main()
