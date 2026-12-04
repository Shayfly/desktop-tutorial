"""Warehouse 150 (the owner, 2026-11-28): RTL verification as a lead capability.

Every component of a built Hebrew or Arabic page is measured in a real Chromium: the document's direction and language,
the computed direction of every text block, the fields, labels, tables, menus and lists, the order in which numbers and
time ranges are DRAWN, mixed Hebrew and Latin runs, arrows, sideways scroll and physical left/right in the CSS.

The real path: the script the sandbox runs (omni_prod.rtl_verify.SCRIPT) is staged exactly as the executor stages it
(sandbox_script.staged_script) and run here by a local runner in a temp directory -- no stand-in for the browser check.
It starts the product's own server (.omni/project.json `start`) and opens the SERVED pages with page.goto, as the preview
does, so linked stylesheets and scripts load. The tests' product is a static file server (serve.py) over the files of the
case; the pages of a case are linked from an index page, and OMNI_RTL_MAX_PAGES (the production default is 3) is raised so
that one browser run measures them all.
Hebrew: the section library's own pages (10 palettes x 4 content shapes, all 4 art directions) and the butcher's page as
it was served (tests/fixtures/butcher_served_page_2026_11_14.json, the page that showed 07:00-19:00 as 19:00-07:00).
Arabic: the section library writes its own words in Hebrew only (section_library.LIBRARY_SCRIPT), so Arabic is judged on
a hand-made page (tests/fixtures/rtl_verify/arabic_clinic.html). Each planted fault is one replacement in a clean
fixture and must be named by its own code. The browser tests need playwright and a Chromium; without them they are
SKIPPED, with the reason (visible as skipped to the required `test` job; CI's browser-python `rtl-verify` job has a
Chromium, runs them, and its guard step fails when any of them was skipped)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import gate_words as G
from tests.fake_modules import fake_modules
from omni_prod import rtl_verify as R
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.skill_units import gate as GATE

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / 'tests' / 'fixtures' / 'rtl_verify'
HE = (FX / 'hebrew_components.html').read_text(encoding='utf-8')
AR = (FX / 'arabic_clinic.html').read_text(encoding='utf-8')
def _chromium() -> str | None:
    """A Chromium file the script can launch (OMNI_CHROMIUM): the one named, a fixed path that is a FILE (a directory of
    that name is not a browser), else the one playwright has installed. None when there is none."""
    try:
        import playwright  # noqa: F401  (the script imports it: a Chromium file without it is no browser run)
    except ImportError:
        return None
    candidates = [os.environ.get('OMNI_CHROMIUM'), '/opt/pw-browsers/chromium', '/usr/bin/chromium']
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            path = p.chromium.executable_path
        return path if os.path.isfile(path) else None
    except Exception:           # no playwright, or it cannot say: no browser
        return None


CHROMIUM = _chromium()
HAVE_BROWSER = CHROMIUM is not None
NO_BROWSER = 'needs playwright and a Chromium (OMNI_CHROMIUM, or `python -m playwright install chromium`); CI runs it in browser-python rtl-verify'


def browser_only(cls):
    """A class that needs Chromium is SKIPPED, with the reason, where there is none -- never replaced by an empty class
    (the 21 tests would vanish: 0 skipped, invisible to the required `test` job). CI's browser-python `rtl-verify` job has
    a Chromium and fails on any skipped test."""
    return unittest.skipUnless(HAVE_BROWSER, NO_BROWSER)(cls)


SERVER = '''import http.server, os, sys
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Quiet).serve_forever()
'''


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def site(files: dict[str, str]) -> dict[str, str]:
    """A product repository: the files, a static file server over them and the manifest the preview reads."""
    return {**files, 'serve.py': SERVER,
            '.omni/project.json': json.dumps({'start': [sys.executable, 'serve.py'], 'port': free_port(), 'health_path': '/'})}


class LocalSandbox:
    """The sandbox's `_run`, in a temp directory: writes the staged snapshot and runs its argv with this python."""
    last_pages = None

    def __init__(self, **env):
        self.calls, self.env = [], env

    def execute(self, **_):
        return ExecutionReport(True, (), '')

    def _run(self, repository, argv, label, profile=None):
        self.calls.append((label, profile))
        with tempfile.TemporaryDirectory() as d:
            for path, text in repository.items():
                target = Path(d) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding='utf-8')
            proc = subprocess.run([sys.executable, *argv[1:]], cwd=d, capture_output=True, text=True, timeout=300,
                                  env=dict(os.environ, OMNI_CHROMIUM=CHROMIUM or '', **self.env))
        return {'returncode': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr}


def index_of(names: list[str]) -> str:
    """The home page of a case: a clean Hebrew page that links every page of the case."""
    links = ''.join(f'<li><a href="/{n}.html">עמוד מספר {i}</a></li>' for i, n in enumerate(names, 1))
    return ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>בדיקה</title></head><body><main><h1>בדיקת כיוון הכתיבה של הדפים</h1><p>הדפים הבאים נבדקים כל אחד לגופו.</p>'
            f'<ul>{links}</ul></main></body></html>')


def verdict_of(pages: list[tuple[str, str]], extra: dict[str, str] | None = None) -> dict:
    """One browser run over a served site: `pages` are (name, html) served at /<name>.html and linked from the home page."""
    names = [n for n, _ in pages]
    assert all(re.fullmatch(r'[\w-]+', n) for n in names), names
    files = {'index.html': index_of(names), **{f'{n}.html': html for n, html in pages}, **(extra or {})}
    return R.measure(LocalSandbox(OMNI_RTL_MAX_PAGES=str(len(pages) + 1))._run, site(files))


def measured(pages: list[tuple[str, str]], extra: dict[str, str] | None = None) -> dict[str, set]:
    """{page name: the set of codes found} for pages measured in one browser run (the home page must be clean)."""
    verdict = verdict_of(pages, extra)
    assert verdict['not_run'] == [] and verdict['skipped'] == [], verdict
    out = {name: set() for name, _ in pages}
    for f in verdict['findings']:
        assert f['page'] != '/', f
        out[f['page'][1:-len('.html')]].add(f['kind'])
    return out


def planted(page: str, *edits: tuple[str, str]) -> str:
    for old, new in edits:
        assert page.count(old) == 1, old
        page = page.replace(old, new)
    return page


def library_pages() -> list[tuple[str, str]]:
    from omni_prod import section_library as L
    from tests.test_section_library_conformance import PALETTES, contract_for, shapes
    out = []
    for palette in PALETTES:
        for shape, content in shapes().items():
            doc, _ = L.page(dict(content, direction=L.direction_for(palette)['direction']), contract_for(palette))
            out.append((f'{palette}_{shape}', re.sub(r'<link[^>]+fonts\.g[^>]+>', '', doc)))     # no network: system fonts
    return out


@browser_only
class CleanPagesHaveNoFindings(unittest.TestCase):
    def test_a_clean_hebrew_page_and_a_clean_arabic_page_have_none(self):
        found = measured([('hebrew', HE), ('arabic', AR)])
        self.assertEqual(found, {'hebrew': set(), 'arabic': set()})

    def test_every_page_of_the_section_library_in_hebrew_has_none(self):
        pages = library_pages()
        self.assertEqual(len(pages), 40)
        from omni_prod.section_library import open_resources as OR
        files = {path[len('public/'):]: text for _, html in pages for path, text in OR.site_files(html).items()}   # the menu script, as a built site holds it
        verdict = verdict_of(pages, files)
        self.assertEqual(verdict['findings'], [])
        self.assertEqual((verdict['status'], verdict['applicable_pages'], verdict['pages'], verdict['skipped']), ('pass', 41, 41, []))

    def test_the_butcher_page_as_it_was_served_is_caught_and_its_fixed_form_is_not(self):
        from omni_prod.bidi_ranges import wrap_ranges
        served = json.loads((ROOT / 'tests' / 'fixtures' / 'butcher_served_page_2026_11_14.json').read_text(encoding='utf-8'))['page']
        verdict = verdict_of([('served', served), ('fixed', wrap_ranges(served))])
        by_page = {p: sorted({f['detail'].split(' reads')[0] for f in verdict['findings'] if f['page'] == f'/{p}.html' and f['kind'] == 'RTL_NUMBER_REVERSED'})
                   for p in ('served', 'fixed')}
        self.assertEqual(by_page, {'served': ['"07:00–14:00"', '"07:00–19:00"'], 'fixed': []})

    def test_a_page_that_is_not_hebrew_or_arabic_is_not_applicable_and_is_never_judged(self):
        english = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Bakery</title></head><body>'
                   '<p style="text-align:left;margin-left:8px">Fresh bread every morning. Open 07:00-19:00.</p></body></html>')
        verdict = R.measure(LocalSandbox()._run, site({'index.html': english}))
        self.assertEqual((verdict['status'], verdict['findings']), ('NOT_APPLICABLE', []))


@browser_only
class EveryPlantedFaultIsNamed(unittest.TestCase):
    """One replacement in a clean fixture; the code it must produce. A code in `also` may come with it (the same fault
    seen by a second measurement); nothing else may."""

    def check(self, cases):
        pages = [(name, planted(base, *edits)) for name, (base, edits, _) in cases.items()]
        found = measured(pages)
        for name, (_, _, want) in cases.items():
            with self.subTest(fault=name):
                self.assertIn(want, found[name])

    def test_the_document(self):
        self.check({
            'no_dir': (HE, [('<html lang="he" dir="rtl">', '<html lang="he">')], 'RTL_DOC_DIR'),
            'wrong_lang_he': (HE, [('<html lang="he" dir="rtl">', '<html lang="en" dir="rtl">')], 'RTL_DOC_LANG'),
            'no_lang_he': (HE, [('<html lang="he" dir="rtl">', '<html dir="rtl">')], 'RTL_DOC_LANG'),
            'hebrew_lang_on_arabic': (AR, [('<html lang="ar" dir="rtl">', '<html lang="he" dir="rtl">')], 'RTL_DOC_LANG'),
            'arabic_without_dir': (AR, [('<html lang="ar" dir="rtl">', '<html lang="ar">')], 'RTL_DOC_DIR')})

    def test_the_text_blocks(self):
        self.check({
            'ltr_block': (HE, [('<h1>לחם טרי כל בוקר</h1>', '<h1 dir="ltr">לחם טרי כל בוקר</h1>')], 'RTL_BLOCK_LTR'),
            'ltr_block_arabic': (AR, [('<h1>رعاية', '<h1 dir="ltr">رعاية')], 'RTL_BLOCK_LTR'),
            'left_aligned': (HE, [('<h1>לחם', '<h1 style="text-align:left">לחם')], 'RTL_TEXT_ALIGN'),
            'mixed_in_an_ltr_block': (HE, [('<p>אפשר לשלוח הודעה ב-WhatsApp או במייל <bdi dir="ltr">info@bakery.example</bdi> ונחזור אליכם.</p>',
                                            '<p dir="ltr">אפשר לשלוח הודעה ב WhatsApp או במייל info@bakery.example ונחזור אליכם.</p>')],
                                      'RTL_READING_ORDER')})

    def test_a_handle_an_email_and_a_url_are_isolated_or_named(self):
        """Production 2026-11-30 (bld_28fdcdc4): "@maya.gelato" was drawn "maya.gelato@". A Latin token with @, a dot or
        a slash that shares its line with Hebrew, or starts with @ or #, must sit in dir="ltr"."""
        h1 = '<h1>לחם טרי כל בוקר</h1>'
        bare = lambda text: (HE, [(h1, f'<p>{text}</p>{h1}')], 'RTL_LATIN_TOKEN')
        self.check({
            'handle': bare('עקבו אחרינו באינסטגרם: @maya.gelato'),
            'email': bare('כתבו לנו ל-maya@gelato.example ונחזור אליכם'),
            'url': bare('התפריט המלא באתר gelato.example/menu כל יום'),
            'handle_alone': bare('@maya.gelato')})

    def test_an_isolated_token_is_clean_and_a_plain_word_or_number_is_never_a_token(self):
        h1 = '<h1>לחם טרי כל בוקר</h1>'
        clean = {
            'bdi': 'עקבו אחרינו: <bdi dir="ltr">@maya.gelato</bdi> ועוד <bdi dir="ltr">gelato.example/menu</bdi>',
            'span': 'כתבו ל-<span dir="ltr">maya@gelato.example</span> בכל שעה',
            'a_link': 'באתר <a href="https://gelato.example" dir="ltr">gelato.example</a> יש הכול',
            'alone': 'gelato.example',          # alone in its element and starts with a letter: drawn in order
            'no_token': 'מחיר 12.50 ש"ח, גרסה 1.2, ו-WhatsApp בלבד'}
        found = measured([(name, planted(HE, (h1, f'<p>{text}</p>{h1}'))) for name, text in clean.items()])
        self.assertEqual(found, {name: set() for name in clean})

    def test_the_forms(self):
        self.check({
            'name_typed_ltr': (HE, [('<input id="n" name="name" type="text"', '<input id="n" name="name" type="text" dir="ltr"')], 'RTL_FIELD_DIR'),
            'message_typed_ltr': (HE, [('<textarea id="m"', '<textarea dir="ltr" id="m"')], 'RTL_FIELD_DIR'),
            'phone_typed_rtl': (HE, [('type="tel" dir="ltr"', 'type="text" inputmode="tel"')], 'RTL_FIELD_NOT_LTR'),
            'email_typed_rtl': (HE, [('type="email" dir="ltr"', 'type="text" autocomplete="email"')], 'RTL_FIELD_NOT_LTR'),
            'label_at_the_left': (HE, [('label{display:block;text-align:start}', 'label{display:block;text-align:left}')], 'RTL_LABEL_SIDE'),
            'checkbox_at_the_left': (HE, [('.check{display:flex;', '.check{display:flex;flex-direction:row-reverse;')], 'RTL_LABEL_SIDE'),
            'arabic_phone_typed_rtl': (AR, [('type="tel" dir="ltr"', 'type="text" inputmode="tel"')], 'RTL_FIELD_NOT_LTR')})

    def test_the_table_the_menu_and_the_lists(self):
        self.check({
            'table_ltr': (HE, [('<table>', '<table dir="ltr">')], 'RTL_TABLE_ORDER'),
            'menu_reversed': (HE, [('nav ul{display:flex;', 'nav ul{display:flex;flex-direction:row-reverse;')], 'RTL_NAV_ORDER'),
            'arabic_menu_reversed': (AR, [('nav ul{display:flex;', 'nav ul{display:flex;flex-direction:row-reverse;')], 'RTL_NAV_ORDER'),
            'bullets_at_the_left': (HE, [('ul.items{padding-inline-start:24px}', 'ul.items{padding-left:24px;padding-right:0}')], 'RTL_LIST_SIDE')})

    def test_the_numbers(self):
        """The butcher's bug, and its cousins: a time range, a phone number written with spaces, a range of numbers."""
        self.check({
            'time_range_unisolated': (HE, [('<bdi dir="ltr">07:00–19:00</bdi>', '07:00–19:00')], 'RTL_NUMBER_REVERSED'),
            'phone_with_spaces': (HE, [('<bdi dir="ltr">052-7314489</bdi>', '052 731 4489')], 'RTL_NUMBER_REVERSED'),
            'arabic_time_range': (AR, [('<bdi dir="ltr">08:00–17:00</bdi>', '08:00–17:00')], 'RTL_NUMBER_REVERSED'),
            'number_range': (HE, [('<td>18 ₪</td>', '<td>18–24 ₪</td>')], 'RTL_NUMBER_REVERSED'),
            'time_range_with_spaces': (HE, [('<bdi dir="ltr">07:00–19:00</bdi>', '07:00 – 19:00')], 'RTL_NUMBER_REVERSED'),
            'arabic_indic_range': (AR, [('<bdi dir="ltr">08:00–17:00</bdi>', '٠٨:٠٠–١٧:٠٠')], 'RTL_NUMBER_REVERSED')})

    def test_the_arrows(self):
        self.check({
            'next_glyph_points_right': (HE, [('>←</span>', '>→</span>')], 'RTL_ICON_MIRROR'),
            'back_glyph_points_left': (HE, [('>→</span> חזרה', '>←</span> חזרה')], 'RTL_ICON_MIRROR'),
            'next_icon_not_mirrored': (HE, [('transform:scaleX(-1)', 'transform:none')], 'RTL_ICON_MIRROR'),
            'next_arrow_left_mirrored_by_mistake': (HE, [('<svg class="arrow-left" ', '<svg class="arrow-left" style="transform:scaleX(-1)" ')], 'RTL_ICON_MIRROR'),
            'back_arrow_right_mirrored_by_mistake': (HE, [('הקודם <svg class="arrow-right" ', 'הקודם <svg class="arrow-right" style="transform:scaleX(-1)" ')], 'RTL_ICON_MIRROR'),
            'next_by_the_aria_label_points_right': (HE, [('<a class="btn" href="#order">הבא <svg class="arrow-left" ', '<a class="btn" href="#order" aria-label="הבא">הבא <svg class="arrow-right" ')], 'RTL_ICON_MIRROR')})

    def test_a_correct_arrow_is_never_flagged_and_the_arrows_it_cannot_judge_are_counted_not_passed(self):
        """arrow-left for "next", arrow-right for "back", a mirrored arrow-right for "next"; a caret, a chevron pointing down,
        a play triangle and an arrow inside <code dir="ltr"> are not direction-of-travel arrows: nothing is flagged, and
        the arrows whose meaning or side is unknown are reported as not judged."""
        verdict = verdict_of([('arrows', HE)])
        self.assertEqual(verdict['findings'], [])
        self.assertGreaterEqual(verdict['not_judged']['icons'], 1)       # the .caret has no side and no meaning

    def test_an_arrow_with_no_known_meaning_is_not_judged_and_is_not_a_pass(self):
        page = planted(HE, ('<p>הפקודה', '<p>ממתינים <span class="sep">→</span> ומשלמים <span class="sep">←</span> ומקבלים. הפקודה'))
        verdict = verdict_of([('nomeaning', page)])
        self.assertEqual(verdict['findings'], [])
        self.assertGreaterEqual(verdict['not_judged']['icons'], 1)

    def test_the_width(self):
        self.check({
            'wider_than_a_phone': (HE, [('<h1>', '<div style="width:600px;height:10px;background:#000"></div><h1>')], 'RTL_H_SCROLL'),
            'hanging_over_the_right_edge': (HE, [('<h1>', '<div style="position:relative"><div style="position:absolute;inset-inline-start:-60px;top:0;width:120px;height:20px;background:#000"></div></div><h1>')], 'RTL_CUT_OFF')})

    def test_the_css(self):
        self.check({
            'margin_left': (HE, [('.card{', '.card{margin-left:8px;')], 'RTL_PHYSICAL_CSS'),
            'float_right': (HE, [('.btn{', '.btn{float:right;')], 'RTL_PHYSICAL_CSS'),
            'inline_style': (HE, [('<h1>', '<h1 style="padding-right:4px">')], 'RTL_PHYSICAL_CSS')})

    def test_a_symmetric_pair_and_a_rule_scoped_to_a_direction_are_not_faults(self):
        found = measured([('pair', planted(HE, ('.btn{', '.btn{margin-left:auto;margin-right:auto;'))),
                          ('scoped', planted(HE, ('</style>', '[dir=rtl] .btn{margin-left:4px}</style>')))])
        self.assertEqual(found, {'pair': set(), 'scoped': set()})


@browser_only
class TheCustomersPageIsTheServedPreview(unittest.TestCase):
    """B1 (review of #580): the gate measured the HTML string with set_content and blocked every request, so a linked
    stylesheet or script never loaded: the same bad CSS read `fail` inline and `pass` as a file, and a Hebrew app whose
    script is a separate file read NOT_APPLICABLE. It now opens the served preview with page.goto."""
    HEAD = ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>מאפייה</title>')
    BODY = ('<body><h1>לחם טרי כל בוקר בשכונה</h1><p class="lead">אנחנו אופים כל לילה לחם, חלות ועוגות לכל המשפחה, באהבה גדולה.</p></body></html>')
    BAD_CSS = 'body{direction:ltr} p{text-align:left} h1{margin-left:8px}'
    SPA = 'document.getElementById("root").innerHTML = "<h1>לחם טרי כל בוקר בשכונה</h1><p>שעות: 07:00–19:00</p>";'

    def kinds(self, files, **env):
        verdict = R.measure(LocalSandbox(**env)._run, site(files))
        return verdict['status'], {f['kind'] for f in verdict['findings']}, verdict

    def test_the_same_bad_css_reads_the_same_inline_and_as_a_linked_file(self):
        inline = self.kinds({'index.html': self.HEAD + '<style>' + self.BAD_CSS + '</style></head>' + self.BODY})
        linked = self.kinds({'index.html': self.HEAD + '<link rel="stylesheet" href="style.css"></head>' + self.BODY, 'style.css': self.BAD_CSS})
        self.assertEqual(inline[:2], linked[:2])
        self.assertEqual(linked[0], 'fail')
        self.assertTrue({'RTL_BLOCK_LTR', 'RTL_PHYSICAL_CSS'} <= linked[1])

    def test_a_hebrew_app_written_by_a_script_is_judged_whether_the_script_is_inline_or_a_file(self):
        shell = '<!doctype html><html><head><meta charset="utf-8"></head><body><div id="root"></div>%s</body></html>'
        inline = self.kinds({'index.html': shell % f'<script>{self.SPA}</script>'})
        linked = self.kinds({'index.html': shell % '<script src="main.js"></script>', 'main.js': self.SPA})
        self.assertEqual(inline[:2], linked[:2])
        self.assertEqual(linked[0], 'fail')
        self.assertTrue({'RTL_DOC_DIR', 'RTL_DOC_LANG'} <= linked[1])

    def test_a_correct_page_with_a_linked_stylesheet_and_script_passes_and_its_css_is_what_is_read(self):
        css = 'body{margin:0} .lead{margin-inline-start:8px}'
        page = self.HEAD + '<link rel="stylesheet" href="style.css"></head>' + self.BODY.replace('</body>', '<script src="a.js"></script></body>')
        status, found, verdict = self.kinds({'index.html': page, 'style.css': css, 'a.js': 'document.title = "מאפייה";'})
        self.assertEqual((status, found, verdict['not_run']), ('pass', set(), []))

    def test_a_missing_local_stylesheet_or_script_is_not_run_with_the_reason_never_a_pass(self):
        for name, head, body in (('stylesheet', '<link rel="stylesheet" href="gone.css"></head>', self.BODY),
                                 ('script', '</head>', self.BODY.replace('</body>', '<script src="gone.js"></script></body>'))):
            with self.subTest(name):
                status, found, verdict = self.kinds({'index.html': self.HEAD + head + body})
                self.assertEqual((status, found), ('NOT_RUN', set()))
                self.assertIn('gone', ' '.join(verdict['not_run']))
                self.assertIn('404', ' '.join(verdict['not_run']))

    def test_the_findings_of_a_page_whose_stylesheet_did_not_load_are_not_reported_on_a_broken_page(self):
        page = self.HEAD + '<link rel="stylesheet" href="gone.css"></head>' + self.BODY.replace('<h1>', '<h1 dir="ltr">')
        status, found, _ = self.kinds({'index.html': page})
        self.assertEqual((status, found), ('NOT_RUN', set()))

    def test_a_product_that_cannot_be_served_is_not_run(self):
        repo = site({'index.html': self.HEAD + '</head>' + self.BODY})
        repo['.omni/project.json'] = json.dumps({'start': [sys.executable, '-c', 'raise SystemExit(3)'], 'port': free_port()})
        verdict = R.measure(LocalSandbox()._run, repo)
        self.assertEqual(verdict['status'], 'NOT_RUN')
        self.assertIn('exited with code 3', verdict['not_run'][0])

    def test_a_home_page_that_is_not_html_is_not_run(self):
        repo = site({'index.html': '{"a": 1}'})
        repo['serve.py'] = SERVER.replace('    def log_message', '    def guess_type(self, path):\n        return "application/json"\n    def log_message')
        verdict = R.measure(LocalSandbox()._run, repo)
        self.assertEqual(verdict['status'], 'NOT_RUN')
        self.assertIn('not an HTML page', verdict['not_run'][0])

    def test_other_hosts_are_blocked_and_counted_and_the_page_is_still_judged(self):
        page = self.HEAD + '<link rel="stylesheet" href="https://fonts.example.invalid/x.css"></head>' + self.BODY
        status, found, verdict = self.kinds({'index.html': page})
        self.assertEqual((status, found), ('pass', set()))
        self.assertGreaterEqual(verdict['blocked_external'], 1)

    def test_the_home_page_is_measured_first_and_every_page_left_out_is_named(self):
        """A site with about, blog, contact and index: the home page (with the fault) is never the one dropped."""
        clean = self.HEAD + '</head>' + self.BODY
        home = '<!doctype html><html lang="he"><head><meta charset="utf-8"></head><body><h1>שלום וברוכים הבאים לאתר</h1><p>' + ''.join(
            f'<a href="/{n}.html">{t}</a> ' for n, t in (('about', 'עלינו'), ('blog', 'הבלוג שלנו'), ('contact', 'יצירת קשר'), ('extra', 'עוד דפים'))) + '</p></body></html>'
        verdict = R.measure(LocalSandbox()._run, site({'index.html': home, **{f'{n}.html': clean for n in ('about', 'blog', 'contact', 'extra')}}))
        self.assertEqual(verdict['pages'], R.MAX_PAGES)
        self.assertEqual({f['page'] for f in verdict['findings']}, {'/'})          # the home page's missing dir is found
        self.assertEqual([s['path'] for s in verdict['skipped']], ['/contact.html', '/extra.html'])
        self.assertTrue(all('beyond the limit' in s['reason'] for s in verdict['skipped']))

    def test_the_cap_is_a_setting_and_a_wrong_value_raises(self):
        verdict = R.measure(LocalSandbox(OMNI_RTL_MAX_PAGES='1')._run, site({'index.html': index_of(['a', 'b']), 'a.html': index_of([]), 'b.html': index_of([])}))
        self.assertEqual((verdict['pages'], [s['path'] for s in verdict['skipped']]), (1, ['/a.html', '/b.html']))
        with self.assertRaises(R.CouldNotRun):                  # the script raises on a value it does not know: no report
            R.measure(LocalSandbox(OMNI_RTL_MAX_PAGES='0')._run, site({'index.html': index_of([])}))

    def test_the_widths_include_375_and_a_wide_element_is_named_at_it(self):
        self.assertIn(375, [w for w, _ in R.SIZES])
        verdict = verdict_of([('wide', planted(HE, ('<h1>', '<div style="width:600px;height:10px;background:#000"></div><h1>')))])
        at_375 = [f for f in verdict['findings'] if f['kind'] == 'RTL_H_SCROLL' and 375 in f['viewports']]
        self.assertEqual(len(at_375), 1)
        self.assertIn('screen 375px', at_375[0]['detail'])


@browser_only
class ANumberThatIsDrawnRightIsNeverFlagged(unittest.TestCase):
    """I1 (review of #580): a match ended on a comma, full stop or colon and the first and last characters were compared,
    so the standard opening-hours line was flagged although it is drawn correctly."""

    def test_correct_numbers_with_the_punctuation_of_a_sentence_are_clean(self):
        lines = ['טלפון להזמנות 03-1234567.', 'ציון 30/40.', "שעות: א'-ה' 9:00-20:00, ו' 8:00-14:00.", 'גיל 12 – 45 ₪',
                 'הפסקה בין 13:00-14:00: סגור.']
        page = planted(HE, ('<p>ההזמנה המינימלית', '<p>' + '</p><p>'.join(lines) + '</p><p>ההזמנה המינימלית'))
        verdict = verdict_of([('punct', page)])
        self.assertEqual([f for f in verdict['findings'] if f['kind'] == 'RTL_NUMBER_REVERSED'], [])
        self.assertGreater(verdict['pages'], 1)

    def test_the_butcher_ranges_are_still_named_without_their_punctuation(self):
        page = planted(HE, ('<p>ההזמנה המינימלית', '<p>שעות: 07:00–19:00, שישי 07:00–14:00.</p><p>ההזמנה המינימלית'))
        verdict = verdict_of([('butcher', page)])
        self.assertEqual(sorted(f['detail'].split(' reads')[0] for f in verdict['findings'] if f['kind'] == 'RTL_NUMBER_REVERSED'),
                         ['"07:00–14:00"', '"07:00–19:00"'])


@browser_only
class TheSmallerFaultsOfTheReview(unittest.TestCase):
    def test_a_password_field_typed_left_to_right_is_not_a_fault_and_a_name_field_is(self):
        pw = planted(HE, ('<div class="check">', '<div><label for="pw">סיסמה</label><input id="pw" type="password" dir="ltr"></div><div class="check">'))
        name = planted(HE, ('<div class="check">', '<div><label for="pw">סיסמה</label><input id="pw" type="text" dir="ltr"></div><div class="check">'))
        self.assertEqual(measured([('pw', pw), ('txt', name)]), {'pw': set(), 'txt': {'RTL_FIELD_DIR'}})

    def test_centring_with_left_50_percent_and_translate_is_not_reported_and_a_bare_left_is(self):
        centred = '<div style="position:absolute;left:50%;transform:translateX(-50%);width:40px;height:10px;background:#000"></div><h1>'
        bare = '<div style="position:absolute;left:50%;width:40px;height:10px;background:#000"></div><h1>'
        found = measured([('centred', planted(HE, ('<h1>', centred))), ('bare', planted(HE, ('<h1>', bare)))])
        self.assertEqual(found, {'centred': set(), 'bare': {'RTL_PHYSICAL_CSS'}})

    def test_the_fix_texts_do_not_tell_anyone_to_break_a_correct_arrow_or_a_centring(self):
        self.assertIn('already points that way is correct', R._FIX['RTL_ICON_MIRROR'])
        self.assertIn('translateX(-50%)', R._FIX['RTL_PHYSICAL_CSS'])
        self.assertNotIn('Use a left-pointing arrow for "next" (', R._FIX['RTL_ICON_MIRROR'])

    def test_the_customers_words_for_reversed_numbers_are_themselves_drawn_in_order(self):
        """The example hours in the customer's words are isolated: the same text, in a Hebrew or Arabic page, is clean."""
        for lang, html in (('he', HE), ('ar', AR)):
            said = G.words('gate-RTL-verify:RTL_NUMBER_REVERSED', lang)['what']
            self.assertIn('\u2066', said)
            page = planted(html, ('<h1>', f'<p>{said}</p><h1>'))
            with self.subTest(lang):
                verdict = verdict_of([('words', page)])
                self.assertEqual([f for f in verdict['findings'] if f['kind'] == 'RTL_NUMBER_REVERSED'], [])


@browser_only
class TheGateInTheEngine(unittest.TestCase):
    """The executor on the real staged path: warn records and passes, block fails with its own id and words."""

    def broken(self):
        return site({'index.html': planted(HE, ('<bdi dir="ltr">07:00–19:00</bdi>', '07:00–19:00'),
                                           ('<html lang="he" dir="rtl">', '<html dir="rtl">'))})

    def test_warn_records_the_findings_and_the_build_goes_on(self):
        ex = R.RtlVerifyExecutor(LocalSandbox(), 'warn')
        report = ex.execute(repository=self.broken(), spec=None)
        self.assertTrue(report.passed)
        self.assertEqual(ex.last_rtl['status'], 'fail')
        self.assertEqual({f['kind'] for f in ex.last_rtl['findings']}, {'RTL_DOC_LANG', 'RTL_NUMBER_REVERSED'})

    def test_block_fails_the_build_with_one_failure_per_code_in_the_customers_words(self):
        ex = R.RtlVerifyExecutor(LocalSandbox(), 'block')
        report = ex.execute(repository=self.broken(), spec=None)
        self.assertFalse(report.passed)
        self.assertEqual({f.acceptance_id for f in report.failures}, {R.ACCEPTANCE_ID})
        codes = [f.message.split(':')[0] for f in report.failures]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertIn('RTL_NUMBER_REVERSED', codes)
        for f in report.failures:
            key = G.key_of(f.acceptance_id, f.message)
            self.assertEqual(key, f'{R.ACCEPTANCE_ID}:{f.message.split(":")[0]}')
            for lang in G.LANGS:
                self.assertTrue(G.words(key, lang)['what'])

    def test_a_clean_page_passes_in_block_mode(self):
        ex = R.RtlVerifyExecutor(LocalSandbox(), 'block')
        self.assertTrue(ex.execute(repository=site({'index.html': HE}), spec=None).passed)
        self.assertEqual((ex.last_rtl['status'], ex.last_rtl['findings'], ex.last_rtl['browser_started']), ('pass', [], True))

    def test_the_served_page_is_what_is_measured_when_the_source_is_a_template(self):
        """The source is a Python template (`{packages_html}`); what the product SERVES is measured -- the real server runs."""
        app = ('import http.server, os\n'
               'PAGE = """' + HE.replace('<h1>לחם טרי כל בוקר</h1>', '<h1>לחם טרי כל בוקר</h1>{packages_html}') + '"""\n'
               'class H(http.server.BaseHTTPRequestHandler):\n'
               '    def do_GET(self):\n'
               '        body = PAGE.replace("{packages_html}", "<p>שלוש חבילות לבחירה</p>").encode("utf-8")\n'
               '        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body)\n'
               '    def log_message(self, *a): pass\n'
               'http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()\n')
        repo = site({'app.py': app})
        repo['.omni/project.json'] = repo['.omni/project.json'].replace('serve.py', 'app.py')
        ex = R.RtlVerifyExecutor(LocalSandbox(), 'warn')
        ex.execute(repository=repo, spec=None)
        self.assertEqual((ex.last_rtl['status'], ex.last_rtl['applicable_pages'], ex.last_rtl['findings']), ('pass', 1, []))


class TheBrowserTestsAreSkippedNotEmptied(unittest.TestCase):
    """I6 (review of #580): without playwright the browser classes were replaced by EMPTY classes: 21 tests vanished with
    0 skipped, invisible to the required `test` job. Now they are skipped, with the reason."""

    def test_a_class_that_needs_a_browser_is_skipped_with_a_reason_where_there_is_none(self):
        class Probe(unittest.TestCase):
            def test_it(self):
                raise AssertionError('must not run')
        with mock.patch.dict(globals(), {'HAVE_BROWSER': False}):
            wrapped = browser_only(Probe)
        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(wrapped).run(result)
        self.assertEqual((result.testsRun, len(result.skipped), len(result.failures)), (1, 1, 0))
        self.assertIn('Chromium', result.skipped[0][1])

    def test_a_chromium_file_without_playwright_is_no_browser(self):
        """CI's `validate` job has a Chromium at /usr/bin/chromium but no playwright: the browser tests must be skipped
        there (they failed with ModuleNotFoundError: playwright)."""
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / 'chrome'
            exe.write_text('x')
            with mock.patch.dict(os.environ, {'OMNI_CHROMIUM': str(exe)}), fake_modules({'playwright': None}):
                self.assertIsNone(_chromium())

    def test_the_chromium_found_is_a_file_never_a_directory(self):
        with tempfile.TemporaryDirectory() as d:
            import types
            with fake_modules({'playwright': types.ModuleType('playwright')}):
                with mock.patch.dict(os.environ, {'OMNI_CHROMIUM': d}):          # a directory is not a browser
                    self.assertNotEqual(_chromium(), d)
                exe = Path(d) / 'chrome'
                exe.write_text('x')
                with mock.patch.dict(os.environ, {'OMNI_CHROMIUM': str(exe)}):
                    self.assertEqual(_chromium(), str(exe))


class StubSandbox:
    last_pages = None

    def __init__(self, stdout='', returncode=0, boom=None):
        self.out, self.rc, self.boom, self.calls = stdout, returncode, boom, []

    def execute(self, **_):
        return ExecutionReport(True, (), '')

    def _run(self, repository, argv, label, profile=None):
        self.calls.append((label, profile, argv, sorted(repository)))
        if self.boom:
            raise self.boom
        return {'returncode': self.rc, 'stdout': self.out, 'stderr': ''}


def report_line(pages, **more):
    return 'OMNI_RTL ' + json.dumps({'pages': pages, 'errors': [], **more}, ensure_ascii=False)


class TheGateWithoutABrowser(unittest.TestCase):
    """What the executor does with each thing the sandbox can answer; no Chromium needed."""
    PAGE = {'index.html': '<html lang="he" dir="rtl"><body><p>שלום</p></body></html>',
            '.omni/project.json': json.dumps({'start': ['python', 'app.py'], 'port': 8080})}
    FOUND = {'path': 'index.html', 'applicable': True, 'script': 'hebrew', 'checked': {},
             'findings': [{'kind': 'RTL_DOC_DIR', 'at': 'html', 'detail': 'the page is laid out ltr', 'viewports': [390]}]}

    def run_it(self, sandbox, mode, repository=None):
        ex = R.RtlVerifyExecutor(sandbox, mode)
        return ex, ex.execute(repository=self.PAGE if repository is None else repository, spec=None)

    def test_it_runs_in_the_browser_profile_with_the_pages_in_the_snapshot_and_the_script_staged(self):
        sandbox = StubSandbox(report_line([{**self.FOUND, 'findings': []}]))
        self.run_it(sandbox, 'warn')
        [(label, profile, argv, files)] = sandbox.calls
        self.assertEqual((label, profile), ('rtl-verify', 'browser'))
        self.assertEqual(argv, ('python', '.omni/_sandbox/rtl_verify.py'))
        self.assertIn('.omni/_sandbox/rtl_verify.py', files)
        self.assertIn('.omni/project.json', files)             # the script starts the product from its own manifest

    def test_what_it_sends_passes_the_real_sandbox_request_policy(self):
        """The seam rule: the staged snapshot and the command go through the sandbox's own validators, not a double."""
        from omni_prod import sandbox_request_policy as policy
        sandbox = StubSandbox(report_line([{**self.FOUND, 'findings': []}]))
        self.run_it(sandbox, 'warn')
        repository = dict(self.PAGE)
        from omni_prod.sandbox_script import staged_script
        staged, argv = staged_script(repository, 'rtl_verify', R.SCRIPT)
        policy.validate_snapshot(staged)
        policy.validate_command(list(argv), build_id='bld_' + 'a' * 32, repository=staged, profile='browser')

    def test_warn_never_blocks_and_block_does(self):
        out = report_line([self.FOUND])
        ex, rep = self.run_it(StubSandbox(out), 'warn')
        self.assertTrue(rep.passed)
        self.assertEqual(ex.last_rtl['status'], 'fail')
        ex, rep = self.run_it(StubSandbox(out), 'block')
        self.assertFalse(rep.passed)
        self.assertIn('RTL_DOC_DIR', rep.failures[0].message)

    def test_a_run_that_could_not_judge_is_not_run_and_never_a_pass(self):
        no_manifest = {'index.html': self.PAGE['index.html']}
        broken_css = {'path': '/', 'error': "the page's own stylesheet /style.css answered HTTP 404", 'findings': []}
        for name, sandbox, repository in (('no report', StubSandbox('nothing printed'), None),
                                          ('a crash exit', StubSandbox(report_line([]), returncode=1), None),
                                          ('the sandbox raised', StubSandbox(boom=RuntimeError('down')), None),
                                          ('no runner', type('NoRunner', (), {'execute': lambda s, **k: ExecutionReport(True, (), '')})(), None),
                                          ('no manifest: the preview cannot be served', StubSandbox(), no_manifest),
                                          ('the server never answered', StubSandbox(report_line([], fatal="the product's server did not answer within 30s")), None),
                                          ('a page errored', StubSandbox(report_line([{'path': '/', 'error': 'TimeoutError: x', 'findings': []}])), None),
                                          ('a local stylesheet did not load', StubSandbox(report_line([broken_css])), None),
                                          ('the run measured no page', StubSandbox(report_line([])), None)):
            with self.subTest(name):
                ex, rep = self.run_it(sandbox, 'warn', repository)
                self.assertTrue(rep.passed)
                self.assertEqual(ex.last_rtl['status'], 'NOT_RUN')
                self.assertTrue(ex.last_rtl['reason'])
                ex, rep = self.run_it(sandbox, 'block', repository)
                self.assertFalse(rep.passed)
                self.assertEqual(rep.failures[0].acceptance_id, R.ACCEPTANCE_ID + '_UNVERIFIED')
                self.assertEqual(G.key_of(rep.failures[0].acceptance_id, rep.failures[0].message), 'LAYER_UNVERIFIED')   # its own words: it did not run

    def test_a_page_that_did_not_load_never_reads_as_a_pass_or_as_not_applicable(self):
        verdict = R.judge({'pages': [{'path': '/', 'error': 'x', 'applicable': False, 'findings': []}]})
        self.assertEqual(verdict['status'], 'NOT_RUN')
        verdict = R.judge({'pages': [{'path': '/', 'applicable': True, 'findings': []}, {'path': '/a', 'error': 'x', 'findings': []}]})
        self.assertEqual((verdict['status'], verdict['not_run']), ('NOT_RUN', ['/a: x']))

    def test_each_page_keeps_its_own_findings_up_to_the_cap_and_the_rest_are_counted(self):
        def many(path, n):
            found = [{'kind': 'RTL_DOC_DIR', 'at': f'e{i}', 'detail': 'd', 'viewports': [390]} for i in range(n)]
            return {'path': path, 'applicable': True, 'findings': found, 'finding_count': n}
        verdict = R.judge({'pages': [many('/', 45), many('/a', 45), many('/b', 3)]})
        per_page = {p: sum(1 for f in verdict['findings'] if f['page'] == p) for p in ('/', '/a', '/b')}
        self.assertEqual(per_page, {'/': R.MAX_FINDINGS_PER_PAGE, '/a': R.MAX_FINDINGS_PER_PAGE, '/b': 3})
        self.assertEqual(verdict['truncated'], {'/': 45 - R.MAX_FINDINGS_PER_PAGE, '/a': 45 - R.MAX_FINDINGS_PER_PAGE})
        ex = R.RtlVerifyExecutor(StubSandbox(report_line([many('/', 45), many('/a', 45)])), 'warn')
        ex.execute(repository=self.PAGE, spec=None)
        self.assertEqual(len(ex.last_rtl['findings']), 2 * R.MAX_FINDINGS_PER_PAGE)       # not 40 for the whole run

    def test_the_pages_that_were_not_measured_are_named_in_the_evidence_and_the_log(self):
        skipped = [{'path': '/blog.html', 'reason': 'beyond the limit of 3 pages'}]
        ex = R.RtlVerifyExecutor(StubSandbox(report_line([{**self.FOUND, 'findings': []}], skipped=skipped)), 'warn')
        with self.assertLogs('omni_prod.rtl_verify', 'WARNING') as logged:
            ex.execute(repository=self.PAGE, spec=None)
        self.assertEqual(ex.last_rtl['skipped'], skipped)
        self.assertIn('/blog.html', ' '.join(logged.output))

    def test_the_cheap_decision_starts_no_browser_for_a_product_with_no_hebrew_or_arabic_and_runs_when_unsure(self):
        manifest = self.PAGE['.omni/project.json']
        english = {'index.html': '<html lang="en"><body><p>Fresh bread every morning, baked at night.</p></body></html>', '.omni/project.json': manifest}
        sandbox = StubSandbox()
        ex, rep = self.run_it(sandbox, 'block', english)
        self.assertTrue(rep.passed)
        self.assertEqual((ex.last_rtl['status'], ex.last_rtl['browser_started'], sandbox.calls), ('NOT_APPLICABLE', False, []))
        unsure = {
            'a script that writes the Hebrew page': {'app.js': 'root.innerHTML = "<h1>לחם טרי כל בוקר בשכונה</h1>"', '.omni/project.json': manifest},
            'an Arabic page': {'index.html': '<p>مرحبا بكم في عيادتنا الجديدة</p>', '.omni/project.json': manifest},
            'dir=rtl and no text': {'index.html': '<html dir="rtl"><body><div id="app"></div></body></html>', '.omni/project.json': manifest},
            'direction:rtl in a stylesheet': {'style.css': 'body{direction:rtl}', '.omni/project.json': manifest},
            "lang='he' in a script": {'app.py': "LANG = 'he'  # lang=\"he\"", '.omni/project.json': manifest}}
        for name, repository in unsure.items():
            with self.subTest(name):
                sandbox = StubSandbox(report_line([{**self.FOUND, 'findings': []}]))
                ex, _ = self.run_it(sandbox, 'warn', repository)
                self.assertEqual(len(sandbox.calls), 1)
                self.assertTrue(ex.last_rtl['browser_started'])

    def test_a_report_with_a_code_nobody_declared_raises(self):
        bad = {**self.FOUND, 'findings': [{'kind': 'RTL_INVENTED', 'at': 'x', 'detail': 'y', 'viewports': [390]}]}
        with self.assertRaises(ValueError):
            R.judge({'pages': [bad]})

    def test_a_failed_earlier_check_is_not_measured(self):
        sandbox = StubSandbox(report_line([self.FOUND]))
        inner_failed = type('Failed', (StubSandbox,), {'execute': lambda s, **k: ExecutionReport(False, (), '')})()
        ex = R.RtlVerifyExecutor(inner_failed, 'block')
        self.assertFalse(ex.execute(repository=self.PAGE, spec=None).passed)
        self.assertEqual((inner_failed.calls, ex.last_rtl, sandbox.calls), ([], None, []))

    def test_a_page_that_is_not_hebrew_or_arabic_is_not_applicable(self):
        entry = {'path': '/', 'applicable': False, 'script': 'arabic', 'checked': {}, 'findings': []}
        ex, rep = self.run_it(StubSandbox(report_line([entry])), 'block')
        self.assertTrue(rep.passed)
        self.assertEqual(ex.last_rtl['status'], 'NOT_APPLICABLE')


class TheModeAndTheEvidence(unittest.TestCase):
    def test_it_is_a_calibrating_gate_so_it_warns_until_three_builds_have_calibrated_it(self):
        self.assertIn('RTL', GATE.CALIBRATING)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_GATE_RTL', None)
            self.assertEqual(GATE.mode('RTL'), 'warn')

    def test_the_switch_is_one_of_block_warn_off_and_anything_else_raises(self):
        for raw, want in (('block', 'block'), ('1', 'block'), ('off', 'off'), ('0', 'off'), ('warn', 'warn')):
            with mock.patch.dict(os.environ, {'OMNI_GATE_RTL': raw}):
                self.assertEqual(GATE.mode('RTL'), want)
        with mock.patch.dict(os.environ, {'OMNI_GATE_RTL': 'maybe'}):
            with self.assertRaises(ValueError):
                GATE.mode('RTL')

    def test_install_says_the_mode_in_the_engine_and_off_installs_nothing(self):
        engine = type('Core', (), {})()
        engine.executor = StubSandbox()
        with mock.patch.dict(os.environ, {'OMNI_GATE_RTL': 'warn'}):
            self.assertEqual(R.install(engine), 'warn')
        self.assertIsInstance(engine.executor, R.RtlVerifyExecutor)
        self.assertEqual(R.report(engine), {'gate': 'RTL', 'mode': 'warn', 'last': None})
        off = type('Core', (), {})()
        off.executor = StubSandbox()
        with mock.patch.dict(os.environ, {'OMNI_GATE_RTL': 'off'}):
            self.assertEqual(R.install(off), 'off')
        self.assertIsInstance(off.executor, StubSandbox)
        self.assertEqual(R.report(off), {'gate': 'RTL', 'mode': 'off', 'last': None})

    def test_every_code_has_a_fix_and_words_in_every_language_and_an_owner(self):
        from omni_prod.site_content import owners
        self.assertEqual(set(R._FIX), set(R.CODES))
        self.assertEqual(owners.owner_of(R.ACCEPTANCE_ID), 'platform')
        for code in R.CODES:
            key = G.key_of(R.ACCEPTANCE_ID, f'{code}: why. {R._FIX[code]}')
            self.assertEqual(key, f'{R.ACCEPTANCE_ID}:{code}')
            for lang in G.LANGS:
                self.assertTrue(G.words(key, lang)['next'])

    def test_the_release_policy_reads_it_and_reports_not_run(self):
        from omni_prod import release_policy as P
        from tests.test_not_run_list import everything_ran, report
        for last, mode, status, required in (({'status': 'pass'}, 'warn', P.PASS, False),
                                             ({'status': 'fail', 'findings': [{'kind': 'RTL_DOC_DIR'}]}, 'warn', P.FAIL, False),
                                             ({'status': 'fail', 'findings': [{'kind': 'RTL_DOC_DIR'}]}, 'block', P.FAIL, True),
                                             ({'status': 'NOT_APPLICABLE'}, 'block', P.NA, True),
                                             ({'status': 'NOT_RUN', 'reason': 'no sandbox runner'}, 'warn', P.NOT_RUN, False),
                                             (None, 'warn', P.NOT_RUN, False)):
            with self.subTest(last=last, mode=mode):
                r = report({**everything_ran(), 'rtl_verify': {'mode': mode, 'last': last}})
                got = [(c.status, c.required) for c in r.checks if c.check == 'rtl_verification']
                self.assertEqual(got, [(status, required)])
                self.assertEqual(any('rtl_verification' in str(n) for n in r.not_run), status == P.NOT_RUN)
        for evidence in ({'rtl_verify': {'mode': 'off', 'last': None}}, {}):
            r = report({**everything_ran(), **evidence})
            self.assertEqual([c for c in r.checks if c.check == 'rtl_verification'], [])


class TheLibraryStylesheet(unittest.TestCase):
    PHYSICAL = re.compile(r'(?<![\w-])(margin-left|margin-right|padding-left|padding-right|border-left|border-right|float\s*:\s*(?:left|right)|'
                          r'text-align\s*:\s*(?:left|right)|clear\s*:\s*(?:left|right))|(?<![\w-])(?:left|right)\s*:', re.I)

    def test_the_section_library_writes_no_physical_left_or_right_where_a_logical_property_exists(self):
        css = (ROOT / 'omni_prod' / 'section_library' / 'library.css').read_text(encoding='utf-8')
        css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
        self.assertEqual([m.group(0) for m in self.PHYSICAL.finditer(css)], [])

    def test_the_pattern_sees_what_it_is_for(self):
        for bad in ('a{margin-left:4px}', 'a{padding-right:0}', 'a{float:left}', 'a{text-align:right}', 'a{left:0}', 'a{border-right:1px solid}'):
            self.assertTrue(self.PHYSICAL.search(bad), bad)
        for good in ('a{margin-inline-start:4px}', 'a{inset-inline-end:0}', 'a{text-align:start}', 'a{border-inline-start:1px solid}',
                     'a{padding-inline:4px}', 'a{background-position:left}'):
            self.assertIsNone(self.PHYSICAL.search(good), good)


if __name__ == '__main__':
    unittest.main()
