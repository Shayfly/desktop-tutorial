"""2026-12-30, the owner's live one-page site: (A) the three logo sketches were never offered and an emblem stood beside the
name; (B) at the start of the scroll the hero's title and buttons were drawn over the sticky top bar.

No paid call: the real conversation supervisor on its scripted model, the real app.js in Chromium on the real fixture server
(tests/logo_photos_server.py), and the real in-sandbox browser scripts (visual_qa.SCRIPT, full_page.PROBE_SCRIPT)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from omni_prod import discovery as d
from omni_prod import logo_picker as LP
from omni_prod import visual_qa as VQ
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import full_page as FP
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests import intake_lead_cases as H
from tests import test_site_full_page as F
from tests.test_intake_explicit_brief import converse
from tests.test_site_content_engine import use_a_free_port

ROOT = Path(__file__).resolve().parent.parent
NO_NAME = 'תבנו לי אתר של עמוד אחד לסטודיו לפילאטיס בתל אביב. טלפון 050-1234567'


class TheNameTheLogoNeeds(unittest.TestCase):
    def test_a_name_written_later_in_the_chat_reaches_the_card_and_the_page(self):
        self.assertEqual(LP.view(d.start(NO_NAME))['state'], 'needs_name')            # the live case: nothing to set a logo from
        for agent in ('0', '1'):                     # without the intake agent (every other account) and with it (the owner's)
            with self.subTest(OMNI_INTAKE_AGENT=agent):
                run = converse(NO_NAME, flag=None, turns=12, approve=False)            # up to the summary, as the owner saw it
                sup = run['supervisor']
                with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': agent}), H.env(None):     # the card's button: a chat message
                    sup.turn(project_id='prj_w5', account_id=OWNER_ACCOUNT_ID, message='שם העסק: נוגה', lang='he')
                brief = sup.briefs.latest('prj_w5').brief
                self.assertEqual((LP.view(brief)['state'], LP.view(brief)['name']), ('available', 'נוגה'))
                self.assertEqual(Fx.fact_sheet(d.build_prompt(brief)[0]).name, 'נוגה')  # the page shows the name the logo is set from

    def test_the_newest_name_stands_and_the_requests_own_name_is_never_replaced(self):
        b = d.start(NO_NAME)
        d.note_customer_texts(b, ['שם העסק: נוגה'])
        d.note_customer_texts(b, ['שם העסק: נוגה', 'שם העסק: נגה'])
        self.assertEqual(LP.business_name(b), 'נגה')
        own = d.start('אתר לפילאטיס. שם העסק: נוגה. טלפון 050-1234567')
        d.note_customer_texts(own, ['שם העסק: אחר'])
        self.assertEqual(LP.business_name(own), 'נוגה')


class TheWriterIsTold(unittest.TestCase):
    def test_the_writer_is_told(self):
        state = type('S', (), {'sheet': type('T', (), {'spans': lambda self: []})(), 'canon': {'wa': None}, 'order_names': []})()
        with mock.patch.object(FP, 'functions_of', return_value=[]):
            told = FP.rules_text(state)
        self.assertIn(FP.HEADER_RULE, told)
        self.assertIn('The brand is the business name set in type.', told)


# The hero rides over the sticky bar: it is positioned, has a z-index, and the bar has none -- the live defect.
_PAGE = ('<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,initial-scale=1"><title>סטודיו</title><style>'
         'body{margin:0;font-family:sans-serif;color:#111;background:#fff}header{position:sticky;top:0;padding:12px 16px;@BAR@}'
         'header a{color:#111;display:inline-block;min-height:32px}.hero{position:relative;z-index:2;padding:16px}'
         '.hero h1{font-size:56px;margin:0}.hero a{display:inline-block;background:#111;color:#fff;padding:12px 20px}'
         'main p{padding:0 16px;font-size:18px;line-height:2}</style></head><body><header><a href="#top">נוגה</a></header>'
         '<main><section class="hero"><h1>פילאטיס בתל אביב שמרגיש כמו בית</h1><a href="#more">לתיאום</a></section>'
         + '<p>שיעורים בקבוצות קטנות עם מדריכות מנוסות ויחס אישי לכל מתאמנת ומתאמן.</p>' * 30 + '</main></body></html>')
COVERED = _PAGE.replace('@BAR@', 'background:#fff')
FIXED = _PAGE.replace('@BAR@', 'background:#fff;z-index:20')
SEE_THROUGH = _PAGE.replace('@BAR@', 'z-index:20')


def _project(folder: str, files: dict) -> None:
    for path, text in files.items():
        (Path(folder) / path).parent.mkdir(parents=True, exist_ok=True)
        (Path(folder) / path).write_text(text, encoding='utf-8')
    use_a_free_port(folder)


def _script(script: str, viewport: str, files: dict) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, files)
        run = subprocess.run([sys.executable, '-c', script, viewport], cwd=tmp, capture_output=True, text=True, timeout=150,
                             env={**os.environ, 'OMNI_CHROMIUM': F.offline_chromium(tmp), 'HOME': tmp})
        assert run.stdout.strip(), run.stderr[-2000:]
        return run.stdout


def _site(page: str) -> dict:
    return {'app.py': (ROOT / 'tests' / 'fixtures' / 'visual' / 'offscreen_app.py').read_text(encoding='utf-8'), 'page.html': page,
            '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})}


@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class NothingPaintsOverTheTopBar(unittest.TestCase):
    def covered(self, page: str, viewport: str) -> list:
        report, _ = VQ.parse(_script(VQ.SCRIPT, viewport, _site(page)))
        return [f for f in report['findings'] if f['kind'] == 'header_covered']

    def test_a_hero_over_the_sticky_bar_is_found_on_both_screens_and_it_blocks(self):
        self.assertIn('header_covered', VQ.DEFAULT_ENFORCED)
        self.assertIn('header_covered', FP.VISUAL_ENFORCED)
        for viewport in ('desktop', 'mobile'):
            found = self.covered(COVERED, viewport)
            self.assertTrue(found, viewport)
            self.assertEqual(found[0]['at'], 'header')
            self.assertIn('painted over this sticky/fixed top bar', found[0]['detail'])

    def test_a_bar_above_the_page_is_clean_and_a_see_through_one_is_not(self):
        self.assertEqual(self.covered(FIXED, 'mobile'), [])
        found = self.covered(SEE_THROUGH, 'mobile')
        self.assertTrue(found and 'see-through top bar' in found[0]['detail'], found)


MARKS = {'svg': '<svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true"><circle cx="14" cy="14" r="12" fill="#d36"/></svg>',
         'css': '<i style="display:inline-block;width:24px;height:24px;border-radius:50%;background:#d36"></i>',
         'emoji': '<span aria-hidden="true">🌸</span>'}


@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class NoEmblemBesideTheName(unittest.TestCase):
    def marks(self, header: str) -> str | None:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=F.CHROMIUM, args=['--no-sandbox'])
            try:
                page = browser.new_page()
                page.set_content(f'<header data-148-part="header">{header}</header>')
                return page.evaluate(FP.EMBLEM_JS)
            finally:
                browser.close()

    def test_every_kind_of_drawn_mark_is_named(self):
        for kind, mark in MARKS.items():
            self.assertTrue(self.marks(f'<a href="#top">{mark}<span>נוגה</span></a><nav><a href="#a">שיעורים</a></nav>'), kind)
            self.assertTrue(self.marks(f'<div>{mark}<a href="#top">נוגה</a></div><button>תפריט</button>'), kind)
        self.assertEqual(self.marks('<style>a::before{content:"";display:inline-block;width:14px;height:14px;background:#d36}</style>'
                                    '<a href="#top">נוגה</a>'), 'a CSS ::before mark')

    def test_type_alone_an_uploaded_logo_and_the_menus_own_icon_are_clean(self):
        for header in ('<a href="#top"><span>נוגה</span></a><nav><a href="#a">שיעורים</a></nav>'
                       '<button aria-label="תפריט"><svg width="24" height="24"><path d="M2 6h20"/></svg></button>',
                       '<a href="#top"><img src="x.png" alt="נוגה" width="40" height="40"><span>נוגה</span></a>',
                       '<a href="#top" style="border-bottom:2px solid #d36">נוגה</a>'):
            self.assertIsNone(self.marks(header), header)

    def test_the_gate_of_the_route_returns_the_page_that_draws_one(self):
        page = F.PAGE.replace('<header', '<header data-148-part="header"', 1) if 'data-148-part="header"' not in F.PAGE else F.PAGE
        start = page.index('data-148-part="header"')
        at = page.index('>', start) + 1
        drawn = page[:at] + f'<div>{MARKS["svg"]}<span>נוגה</span></div>' + page[at:]

        def findings(html):
            out = _script(FP.PROBE_SCRIPT, 'mobile', {'app.py': F.R.APP_PY, 'public/index.html': html,
                          '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})})
            line = next(x for x in reversed(out.splitlines()) if x.startswith(FP.PROBE_MARK))
            return [f for f in json.loads(line[len(FP.PROBE_MARK):])['findings'] if 'beside the business name' in f]
        self.assertEqual(findings(page), [])
        self.assertTrue(findings(drawn))


@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class TheCardAsksForTheName(unittest.TestCase):
    """The real app.js: a request with no name used to get no logo card at all."""

    def test_the_card_is_shown_and_sends_the_name_as_the_customers_message(self):
        from playwright.sync_api import sync_playwright
        server = subprocess.Popen([sys.executable, str(ROOT / 'tests' / 'logo_photos_server.py')], cwd=ROOT, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                  env={**os.environ, 'OMNI_ENV': 'development', 'PYTHONPATH': str(ROOT)})
        self.addCleanup(lambda: (server.stdin.close(), server.wait(30), server.stdout.close()))
        base = f'http://127.0.0.1:{int(server.stdout.readline().split()[1])}'
        sent = []

        def route(r):
            request = r.request
            if '/conversation' in request.url and '/progress' not in request.url:
                if request.method == 'POST':
                    sent.append(request.post_data_json)
                    return r.fulfill(status=503, content_type='application/json', body='{"detail":{"error":"x"}}')
                real = r.fetch()
                view = real.json()
                view['discovery']['logo'] = {'state': 'needs_name', 'name': None, 'configured': True,
                                             'cap': {'sketches': 3, 'revisions': 6, 'revisions_left': 6}}
                return r.fulfill(response=real, body=json.dumps(view))
            return r.continue_() if request.url.startswith(base) else r.abort()

        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=F.CHROMIUM, args=['--no-sandbox'])
            try:
                page = browser.new_page(locale='he-IL')
                page.add_init_script("localStorage.setItem('148ai_lang', 'he')")
                page.route('**/*', route)
                page.goto(f'{base}/#project=p1')
                page.wait_for_selector('section.logoCard', timeout=15000)
                page.fill('#logoNameText', 'נוגה')
                page.click('[data-fk="logo-name-send"]')
                page.wait_for_timeout(800)
            finally:
                browser.close()
        self.assertEqual([b['message'] for b in sent][:1], ['שם העסק: נוגה'])


if __name__ == '__main__':
    unittest.main()
