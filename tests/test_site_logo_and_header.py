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
from tests.sandbox_double import PassedInner, printed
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

    def test_a_name_with_punctuation_is_read_whole(self):
        for name, sent in (('א.ב. שיווק', '"א.ב. שיווק"'), ('קפה, לחם ויין', '"קפה, לחם ויין"'), ('Noga – Pilates', '"Noga – Pilates"'),
                           ('A: B', '"A: B"'), ('צה"ל, בע"מ', '“צה"ל, בע"מ”')):            # what the card sends
            b = d.start(NO_NAME)
            d.note_customer_texts(b, [f'שם העסק: {sent}'])
            self.assertEqual((LP.business_name(b), Fx.fact_sheet(d.build_prompt(b)[0]).name), (name, name))

    def test_the_newest_name_stands_and_the_requests_own_name_is_never_replaced(self):
        b = d.start(NO_NAME)
        d.note_customer_texts(b, ['שם העסק: נוגה'])
        d.note_customer_texts(b, ['שם העסק: נוגה', 'שם העסק: נגה'])
        self.assertEqual(LP.business_name(b), 'נגה')
        own = d.start('אתר לפילאטיס. שם העסק: נוגה. טלפון 050-1234567')
        d.note_customer_texts(own, ['שם העסק: אחר'])
        self.assertEqual(LP.business_name(own), 'נוגה')


class TheTopBarBlocksOnTheRoute(unittest.TestCase):          # no browser: it runs where v24-ci runs its controls
    def test_it_blocks_on_the_full_page_route_only(self):
        self.assertNotIn('header_covered', VQ.DEFAULT_ENFORCED)     # no replay of stored products yet: advisory elsewhere
        report = {'findings': [{'kind': 'header_covered', 'at': 'header', 'detail': 'p is painted over'}], 'float_scan': {'status': 'OK'}}

        def blocked(extra):
            stage = VQ.VisualQAExecutor(PassedInner(printed('OMNI_VISUAL_QA ' + json.dumps(report))))
            stage.extra_enforce = extra
            out = stage.execute(repository={'app.py': 'x'}, spec={})
            return any('p is painted over' in f'{f}' for f in out.failures)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_VISUAL_QA_ENFORCE', None)
            self.assertEqual((blocked(frozenset()), blocked(FP.VISUAL_ENFORCED)), (False, True))


class ADrawnMarkIsOnlyRecorded(unittest.TestCase):           # no browser: the gate's own reading of the probe's answer
    ANSWER = FP.PROBE_MARK + json.dumps({'findings': [], 'recorded': ['the header seems to draw a <svg>']})

    def test_the_gate_records_it_and_returns_no_finding(self):
        report = type('R', (), {'passed': True})()
        gate = FP.FullPageGate(PassedInner(printed(self.ANSWER)), {'prompt': 'שם העסק: נוגה.'}, {})
        with self.assertLogs(FP._LOG, 'WARNING') as log:
            self.assertEqual(gate.tried({'public/index.html': F.PAGE}, F.PAGE, report), [])
        self.assertEqual(len(gate.record['emblem_warnings']), len(FP.PROBE_VIEWPORTS))
        self.assertTrue(any('SITE_FULL_PAGE_EMBLEM_RECORDED' in line for line in log.output))

    def test_a_site_of_several_pages_records_it_too(self):
        from omni_prod.site_content import free_pages
        report = type('R', (), {'passed': False})()
        canon = {'prompt': 'שם העסק: נוגה.', 'pages': [['home', 'index.html', 'בית']]}
        gate = FP.FullPageGate(PassedInner(printed(self.ANSWER)), canon, {})
        found = gate.tried({'public/index.html': F.PAGE}, F.PAGE, report)
        self.assertEqual([f for f in found if 'draw' in f], [])
        self.assertTrue(gate.record['emblem_warnings'][0].startswith('index.html: '))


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


_TEXT = '<p>שיעורים בקבוצות קטנות עם מדריכות מנוסות ויחס אישי לכל מתאמנת ומתאמן שמגיעים אלינו.</p>'
_BAR = '.h{position:sticky;top:0;z-index:50;background:#fff;padding:14px 16px}'
_HEAD = '<header class="h"><a href="#top">נוגה</a></header>'


def _plain(css: str, top: str, body: str = _TEXT * 40) -> str:
    return ('<!DOCTYPE html><html lang="he" dir="rtl"><head><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<style>body{{margin:0;font:18px/2 sans-serif;color:#111;background:#fff}}p{{padding:0 16px}}{css}</style></head><body>{top}<main>{body}</main></body></html>')


# pages with nothing painted over the bar: the review of #1062 found each of these reported
CLEAN = {
    'an empty toast container': _plain(_BAR + '.t{position:fixed;top:0;left:0;right:0;z-index:100;padding:16px}', _HEAD + '<div class="t" aria-live="polite"></div>'),
    'a hidden-from-readers glow': _plain('.g{position:fixed;top:0;left:0;right:0;height:250px;background:linear-gradient(#fde,#fff);z-index:0}main{position:relative;z-index:1}',
                                         '<div class="g" aria-hidden="true"><span>✦</span></div>'),
    'an empty glow behind the page': _plain('.g{position:fixed;top:0;left:0;right:0;height:250px;background:linear-gradient(#fde,#fff);z-index:0}main{position:relative;z-index:1}',
                                            '<div class="g"></div>'),
    'a layer below the page': _plain('.g{position:fixed;top:0;left:0;right:0;height:250px;background:#fde;z-index:-1}', '<div class="g"><span>נוגה</span></div>'),
    'a pill in a see-through wrapper': _plain('.h{position:sticky;top:0;z-index:50;padding:12px 16px}.i{background:#fff;padding:14px 20px;border-radius:99px;border:1px solid #ccc;max-width:60%;margin:auto}',
                                              '<header class="h"><div class="i"><a href="#top">נוגה</a></div></header>'),
    'a solid wrapper around the bar': _plain('.w{position:fixed;top:0;left:0;right:0;background:#fff;z-index:50}.h{position:sticky;top:0;padding:14px 16px}main{padding-top:70px}',
                                             f'<div class="w">{_HEAD}</div>'),
    'rows that stack over one another': _plain('.r{position:sticky;top:0;height:240px;padding:16px;box-sizing:border-box}', '<header><a href="#top">נוגה</a></header>',
                                               _TEXT * 10 + ''.join(f'<section class="r" style="background:{c}"><h2>שירות</h2>{_TEXT}</section>'
                                                                    for c in ('#fee', '#efe', '#eef')) + _TEXT * 30),
    'rows with their own header': _plain('.r{position:sticky;top:0;height:240px;padding:16px;box-sizing:border-box}', '<header><a href="#top">נוגה</a></header>',
                                         _TEXT * 10 + ''.join(f'<section class="r" style="background:{c}"><header><h2>שירות</h2></header>{_TEXT}</section>'
                                                              for c in ('#fee', '#efe', '#eef')) + _TEXT * 30),
    'a closed menu with no height': _plain(_BAR + '.m{position:absolute;top:100%;right:0;left:0;max-height:0;overflow:hidden;background:#fff}',
                                           '<header class="h"><a href="#top">נוגה</a><div class="m">' + _TEXT * 3 + '</div></header>'),
    'a closed menu cut by clip-path': _plain(_BAR + '.m{position:absolute;top:100%;right:0;left:0;height:300px;clip-path:inset(0 0 100% 0);background:#fff}',
                                             '<header class="h"><a href="#top">נוגה</a><div class="m">' + _TEXT * 3 + '</div></header>'),
    'an inert panel under the bar': _plain(_BAR + '.m{position:absolute;top:100%;right:0;left:0;height:300px;opacity:.3;z-index:-1}',
                                           '<header class="h"><a href="#top">נוגה</a><div class="m" inert>' + _TEXT * 3 + '</div></header>'),
    'a faint grain over everything': _plain(_BAR + 'body{position:relative}.n{position:absolute;inset:0;z-index:999;pointer-events:none;opacity:.05;background:#000}',
                                            _HEAD + '<div class="n"></div>'),
}


@unittest.skipUnless(F.CHROMIUM, 'chromium is not installed')
class NothingPaintsOverTheTopBar(unittest.TestCase):
    def test_nothing_is_reported_on_any_of_them(self):
        from playwright.sync_api import sync_playwright
        source = VQ.SCRIPT[VQ.SCRIPT.index('HEADER_AUDIT = r'):VQ.SCRIPT.index('LIM = ', VQ.SCRIPT.index('HEADER_AUDIT = r'))]
        shipped: dict = {}
        exec(source, shipped)                                         # the check exactly as the sandbox script holds it
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=F.CHROMIUM, args=['--no-sandbox'])
            try:
                for name, html in CLEAN.items():
                    with self.subTest(name):
                        page = browser.new_page(viewport={'width': 390, 'height': 844})
                        page.set_content(html)
                        self.assertEqual(shipped['header_scan'](page), [])
                        page.close()
            finally:
                browser.close()

    def test_a_white_page_behind_the_text_does_not_back_a_see_through_bar(self):
        page = SEE_THROUGH.replace('<header>', '<div style="background:#fff"><header>').replace('</main>', '</main></div>')
        found = self.covered(page, 'mobile')
        self.assertTrue(found and 'see-through top bar' in found[0]['detail'], found)

    def test_rows_that_cover_a_wrapped_header_are_found(self):
        rows = _TEXT * 4 + ''.join(f'<section class="r" style="background:{c}"><h2>שירות</h2>{_TEXT}</section>' for c in ('#fee', '#efe')) + _TEXT * 30
        css = '.w{position:sticky;top:0;z-index:1;background:#fff}.r{position:sticky;top:0;z-index:2;height:240px}'
        for head in ('<header><a href="#top">נוגה</a></header>', '<div data-148-part="header"><a href="#top">נוגה</a></div>'):
            found = self.covered(_plain(css, f'<div class="w">{head}</div>', rows), 'mobile')
            self.assertTrue(found and 'is painted over' in found[0]['detail'], (head, found))

    def test_a_bar_whose_line_runs_off_the_screen_is_still_checked(self):
        words = 'פילאטיס בתל אביב ' * 60                              # its centre is far off the screen; a scroller cuts it
        for head in (f'<header style="overflow:hidden;white-space:nowrap">{words}</header>',
                     f'<header><div style="overflow:hidden;white-space:nowrap">{words}</div></header>'):
            found = self.covered(COVERED.replace('<header><a href="#top">נוגה</a></header>', head), 'mobile')
            self.assertTrue(found and 'is painted over' in found[0]['detail'], (head[:40], found))

    def test_a_fixed_bar_inside_a_collapsed_wrapper_is_still_checked(self):
        head = '<div style="height:0;overflow:hidden"><header style="position:fixed;top:0;left:0;right:0;z-index:1"><a href="#top">נוגה</a></header></div>'
        found = self.covered(COVERED.replace('<header><a href="#top">נוגה</a></header>', head), 'mobile')
        self.assertTrue(found and 'is painted over' in found[0]['detail'], found)

    def test_a_header_that_a_script_pins_only_on_scroll_is_still_checked(self):
        pin = ('<script>addEventListener("scroll",()=>{const h=document.querySelector("header");'
               'h.style.position=scrollY>0?"fixed":"static";h.style.width="100%";h.style.top="0"})</script></body>')
        page = COVERED.replace('header{position:sticky;top:0;', 'header{').replace('</body>', pin)
        found = self.covered(page, 'mobile')
        self.assertTrue(found and 'is painted over' in found[0]['detail'], found)

    def test_a_header_pinned_after_a_debounce_or_only_mid_way_is_still_checked(self):
        body = 'const h=document.querySelector("header"),set=(on)=>{h.style.position=on?"fixed":"static";h.style.width="100%";h.style.top="0"};'
        for script in ('let t;addEventListener("scroll",()=>{clearTimeout(t);t=setTimeout(()=>set(scrollY>0),100)})',
                       'addEventListener("scroll",()=>set(scrollY>150&&scrollY<300))'):
            page = COVERED.replace('header{position:sticky;top:0;', 'header{').replace('</body>', f'<script>{body}{script}</script></body>')
            found = self.covered(page, 'mobile')
            self.assertTrue(found and 'is painted over' in found[0]['detail'], (script, found))
            button = '<a href="#top" style="position:fixed;bottom:12px;left:12px;width:48px;height:48px">WhatsApp</a>'
            found = self.covered(page.replace('</body>', button + '</body>'), 'mobile')
            self.assertTrue(found and 'is painted over' in found[0]['detail'], ('beside a floating button', script, found))

    def covered(self, page: str, viewport: str) -> list:
        report, _ = VQ.parse(_script(VQ.SCRIPT, viewport, _site(page)))
        return [f for f in report['findings'] if f['kind'] == 'header_covered']

    def test_a_hero_over_the_sticky_bar_is_found_on_both_screens(self):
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
    def marks(self, header: str, name: str = 'נוגה') -> str | None:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=F.CHROMIUM, args=['--no-sandbox'])
            try:
                page = browser.new_page()
                page.set_content(f'<header data-148-part="header">{header}</header>')
                return page.evaluate(FP.EMBLEM_JS, name)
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

    def test_legal_signs_the_names_own_characters_and_symbols_beside_words_are_type(self):
        nav = '<nav><a href="#a">שיעורים</a></nav>'
        for header in ('<a href="#top">נוגה®</a>', '<a href="#top">Noga<sup>™</sup></a>', '<div><a href="#top">נוגה</a><small>©</small></div>',
                       '<a href="#top">נוגה</a><span>★ 4.9 בגוגל</span>', '<a href="#top">נוגה</a><span>● פתוח עכשיו</span>'):
            self.assertIsNone(self.marks(header + nav), header)
        heart = '<a href="#top"><span>קפה</span> <span>❤</span> <span>נוגה</span></a>' + nav
        self.assertIsNone(self.marks(heart, 'קפה ❤ נוגה'))
        self.assertTrue(self.marks(heart, 'קפה נוגה'))

    def test_a_symbol_in_the_names_own_text_is_a_mark(self):
        for header in ('<a href="#top">🌸 נוגה</a>', '<a href="#top">◆ נוגה</a>', '<a href="#top" data-148-brand><b>✿ נוגה</b></a>'):
            self.assertEqual(self.marks(header + '<nav><a href="#a">שיעורים</a></nav>'), 'an emoji or symbol character', header)

    def test_a_strip_beside_the_name_is_not_the_name(self):
        nav = '<nav><a href="#a">שיעורים</a></nav>'
        for header in ('<div><span>📞 050-1234567</span></div><a href="#top">נוגה</a>', '<span>★ 4.9</span><a href="#top">נוגה</a>',
                       '<a href="#top">נוגה</a><span>★ 4.9 לנוגה בגוגל</span>',
                       '<a href="#top">נוגה <span>★ 4.9 לנוגה בגוגל</span></a>'):
            self.assertIsNone(self.marks(header + nav), header)

    def test_a_strip_with_an_icon_beside_the_name_is_not_a_mark(self):
        nav, icon = '<nav><a href="#a">שיעורים</a></nav>', '<svg width="16" height="16"><circle cx="8" cy="8" r="6"/></svg>'
        strip, name = f'<div>{icon}<span>050-1234567</span></div>', '<a href="#top">נוגה</a>'
        for header in (strip + name, name + strip, f'<div>{strip}{name}</div>', '<span>★ 4.9 לנוגה בגוגל</span>' + name):
            self.assertIsNone(self.marks(header + nav), header)
        self.assertEqual(self.marks(f'<div>{icon}{name}</div>' + nav), 'a <svg>')

    def test_a_phone_or_rating_is_never_taken_for_the_brand(self):
        nav, icon = '<nav><a href="#a">שיעורים</a></nav>', '<svg width="16" height="16"><circle cx="8" cy="8" r="6"/></svg>'
        phone, stars = f'<div>{icon}<span>📞 050-1234567</span></div>', f'<div>{icon}<span>★ 4.9</span></div>'
        logo = '<a href="#top"><img alt="נוגה" width="80" height="24" src="data:image/gif;base64,R0lGODlhAQABAAAAACw="></a>'
        for header, name in ((stars + '<a href="#top">Noga</a>', 'נוגה'), ('<span>★ 4.9</span><a href="#top">Noga</a>', 'נוגה'),
                             (phone + '<a href="#top">קפה־נוגה</a>', 'קפה "נוגה"'), (stars + '<a href="#top">Noga</a>', 'NOGA'),
                             (phone + logo, 'נוגה'), ('<span>📞 050-1234567</span>' + logo, 'נוגה'), (phone + logo, ''),
                             (phone + '<a href="#top">נוגה</a>', ''), (stars + '<a href="#top">נוגה</a>', '')):
            self.assertIsNone(self.marks(header + nav, name), (header, name))
        self.assertEqual(self.marks(phone + '<a href="#top">🌸 Noga</a>' + nav, 'נוגה'), 'an emoji or symbol character')

    def test_an_emoji_in_a_name_written_differently_is_a_mark(self):
        for written in ('☕ קפה־נוגה', 'קפה-🌸-נוגה', '☕ נוגה קפה'):
            self.assertEqual(self.marks(f'<a href="#top">{written}</a><nav><a href="#a">תפריט</a></nav>', 'קפה נוגה'),
                             'an emoji or symbol character', written)

    def test_a_symbol_in_the_second_part_of_a_split_name_is_a_mark(self):
        header = '<a href="#top"><span>סטודיו</span> <span>🌸 נוגה</span></a><nav><a href="#a">שיעורים</a></nav>'
        self.assertEqual(self.marks(header, 'סטודיו נוגה'), 'an emoji or symbol character')

    def test_the_menus_icon_in_a_label_or_a_summary_is_not_a_mark(self):
        for menu in ('<label for="t" aria-label="תפריט"><svg width="24" height="24"></svg></label>',
                     '<label for="t" aria-label="תפריט" style="display:block;width:24px;height:3px;background:#111"></label>',
                     '<details><summary><svg width="24" height="24"></svg></summary></details>'):
            self.assertIsNone(self.marks(f'<a href="#top">נוגה</a>{menu}<nav><a href="#a">שיעורים</a></nav>'), menu)

    def test_a_drawn_mark_is_recorded_and_never_rejects_the_page(self):
        page = F.PAGE.replace('<header', '<header data-148-part="header"', 1) if 'data-148-part="header"' not in F.PAGE else F.PAGE
        start = page.index('data-148-part="header"')
        at = page.index('>', start) + 1
        drawn = page[:at] + f'<div>{MARKS["svg"]}<span>נוגה</span></div>' + page[at:]

        def findings(html, key='recorded', **more):
            out = _script(FP.PROBE_SCRIPT, 'mobile', {**more, 'app.py': F.R.APP_PY, 'public/index.html': html,
                          '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8000, 'health_path': '/'})})
            line = next(x for x in reversed(out.splitlines()) if x.startswith(FP.PROBE_MARK))
            return [f for f in json.loads(line[len(FP.PROBE_MARK):])[key] if 'beside the business name' in f]
        self.assertEqual(findings(page), [])
        self.assertTrue(findings(drawn))
        self.assertEqual(findings(drawn, 'findings'), [])
        heart = page[:at] + '<div><span>קפה</span> <span>❤</span> <span>נוגה</span></div>' + page[at:]
        sandbox = PassedInner(printed(''))             # the gate's own call, through the real request policy of the sandbox
        gate = FP.FullPageGate(sandbox, {'prompt': 'שם העסק: קפה ❤ נוגה.'}, {})
        gate.tried({'public/index.html': heart}, heart, type('R', (), {'passed': False})())
        staged = sandbox.requests[0]['repository']
        self.assertEqual(staged[FP.DECLARED_NAME], 'קפה ❤ נוגה')
        self.assertEqual(findings(heart, **{FP.DECLARED_NAME: staged[FP.DECLARED_NAME]}), [])
        self.assertTrue(findings(heart))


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
                page.fill('#logoNameText', 'א.ב. שיווק')
                page.click('[data-fk="logo-name-send"]')
                page.wait_for_timeout(800)
            finally:
                browser.close()
        self.assertEqual([b['message'] for b in sent], ['שם העסק: נוגה', 'שם העסק: "א.ב. שיווק"'])


if __name__ == '__main__':
    unittest.main()
