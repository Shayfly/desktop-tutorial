"""Warehouse 150 (the owner, 2026-11-28): RTL verification as a lead capability.

Every component of a built Hebrew or Arabic page is measured in a real Chromium: the document's direction and language,
the computed direction of every text block, the fields, labels, tables, menus and lists, the order in which numbers and
time ranges are DRAWN, mixed Hebrew and Latin runs, arrows, sideways scroll and physical left/right in the CSS.

The real path: the script the sandbox runs (omni_prod.rtl_verify.SCRIPT) is staged exactly as the executor stages it
(sandbox_script.staged_script) and run here by a local runner in a temp directory -- no stand-in for the browser check.
Hebrew: the section library's own pages (10 palettes x 4 content shapes, all 4 art directions) and the butcher's page as
it was served (tests/fixtures/butcher_served_page_2026_11_14.json, the page that showed 07:00-19:00 as 19:00-07:00).
Arabic: the section library writes its own words in Hebrew only (section_library.LIBRARY_SCRIPT), so Arabic is judged on
a hand-made page (tests/fixtures/rtl_verify/arabic_clinic.html). Each planted fault is one replacement in a clean
fixture and must be named by its own code. The browser tests need playwright and Chromium and are not collected without them
(CI: browser-python's rtl-verify job, whose guard step fails when they did not run)."""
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
from omni_prod import rtl_verify as R
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.skill_units import gate as GATE

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / 'tests' / 'fixtures' / 'rtl_verify'
HE = (FX / 'hebrew_components.html').read_text(encoding='utf-8')
AR = (FX / 'arabic_clinic.html').read_text(encoding='utf-8')
CHROMIUM = os.environ.get('OMNI_CHROMIUM') or next((p for p in ('/opt/pw-browsers/chromium', '/usr/bin/chromium')
                                                     if os.path.exists(p)), None)
try:
    import playwright  # noqa: F401
    HAVE_BROWSER = True
except ImportError:
    HAVE_BROWSER = False


def chromium_path() -> str:
    """The Chromium the script is told to launch (OMNI_CHROMIUM): the machine's own, else playwright's installed one."""
    if CHROMIUM:
        return CHROMIUM
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        return p.chromium.executable_path




def browser_only(cls):
    """A class that needs Chromium is collected only where there is one (no skip marker: a skipped test reads as green).
    CI's rtl-verify job has one, and its guard step fails when the browser tests are not among the cases it ran."""
    return cls if HAVE_BROWSER else type(cls.__name__, (), {})



class LocalSandbox:
    """The sandbox's `_run`, in a temp directory: writes the staged snapshot and runs its argv with this python."""
    last_pages = None

    def __init__(self):
        self.calls = []

    def execute(self, **_):
        return ExecutionReport(True, (), '')

    def _run(self, repository, argv, label, profile=None):
        self.calls.append((label, profile))
        with tempfile.TemporaryDirectory() as d:
            for path, text in repository.items():
                target = Path(d) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding='utf-8')
            proc = subprocess.run([sys.executable, *argv[1:]], cwd=d, capture_output=True, text=True, timeout=240,
                                  env=dict(os.environ, OMNI_CHROMIUM=chromium_path()))
        return {'returncode': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr}


def measured(pages: list[tuple[str, str]]) -> dict[str, set]:
    """{page name: the set of codes found} for pages measured in one browser run."""
    verdict = R.measure(LocalSandbox()._run, pages)
    out = {name: set() for name, _ in pages}
    for f in verdict['findings']:
        out[f['page']].add(f['kind'])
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
            out.append((f'{palette}/{shape}', re.sub(r'<link[^>]+fonts\.g[^>]+>', '', doc)))     # no network: system fonts
    return out


@browser_only
class CleanPagesHaveNoFindings(unittest.TestCase):
    def test_a_clean_hebrew_page_and_a_clean_arabic_page_have_none(self):
        found = measured([('hebrew', HE), ('arabic', AR)])
        self.assertEqual(found, {'hebrew': set(), 'arabic': set()})

    def test_every_page_of_the_section_library_in_hebrew_has_none(self):
        pages = library_pages()
        self.assertEqual(len(pages), 40)
        verdict = R.measure(LocalSandbox()._run, pages)
        self.assertEqual(verdict['findings'], [])
        self.assertEqual((verdict['status'], verdict['applicable_pages'], verdict['pages']), ('pass', 40, 40))

    def test_the_butcher_page_as_it_was_served_is_caught_and_its_fixed_form_is_not(self):
        from omni_prod.bidi_ranges import wrap_ranges
        served = json.loads((ROOT / 'tests' / 'fixtures' / 'butcher_served_page_2026_11_14.json').read_text(encoding='utf-8'))['page']
        verdict = R.measure(LocalSandbox()._run, [('served', served), ('fixed', wrap_ranges(served))])
        by_page = {p: sorted({f['detail'].split(' reads')[0] for f in verdict['findings'] if f['page'] == p and f['kind'] == 'RTL_NUMBER_REVERSED'})
                   for p in ('served', 'fixed')}
        self.assertEqual(by_page, {'served': ['"07:00–14:00"', '"07:00–19:00"'], 'fixed': []})

    def test_a_page_that_is_not_hebrew_or_arabic_is_not_applicable_and_is_never_judged(self):
        english = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Bakery</title></head><body>'
                   '<p style="text-align:left;margin-left:8px">Fresh bread every morning. Open 07:00-19:00.</p></body></html>')
        verdict = R.measure(LocalSandbox()._run, [('english', english)])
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
            'mixed_in_an_ltr_block': (HE, [('<p>אפשר לשלוח הודעה ב-WhatsApp או במייל info@bakery.example ונחזור אליכם.</p>',
                                            '<p dir="ltr">אפשר לשלוח הודעה ב WhatsApp או במייל info@bakery.example ונחזור אליכם.</p>')],
                                      'RTL_READING_ORDER')})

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
            'number_range': (HE, [('<td>18 ₪</td>', '<td>18 – 24 ₪</td>')], 'RTL_NUMBER_REVERSED')})

    def test_the_arrows(self):
        self.check({
            'arrow_glyph_points_right': (HE, [('>←</span>', '>→</span>')], 'RTL_ICON_MIRROR'),
            'icon_not_mirrored': (HE, [('transform:scaleX(-1)', 'transform:none')], 'RTL_ICON_MIRROR')})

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
class TheGateInTheEngine(unittest.TestCase):
    """The executor on the real staged path: warn records and passes, block fails with its own id and words."""

    def broken(self):
        return {'index.html': planted(HE, ('<bdi dir="ltr">07:00–19:00</bdi>', '07:00–19:00'),
                                      ('<html lang="he" dir="rtl">', '<html dir="rtl">'))}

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
        self.assertTrue(ex.execute(repository={'index.html': HE}, spec=None).passed)
        self.assertEqual((ex.last_rtl['status'], ex.last_rtl['findings']), ('pass', []))

    def test_the_served_page_is_what_is_measured_when_the_source_is_a_template(self):
        sandbox = LocalSandbox()
        sandbox.last_pages = {'/': HE}
        template = {'app.py': 'HTML = """<html lang="he" dir="rtl"><body>{packages_html}</body></html>"""\n'}
        ex = R.RtlVerifyExecutor(sandbox, 'warn')
        ex.execute(repository=template, spec=None)
        self.assertEqual((ex.last_rtl['status'], ex.last_rtl['applicable_pages']), ('pass', 1))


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


def report_line(pages):
    return 'OMNI_RTL ' + json.dumps({'pages': pages, 'errors': []}, ensure_ascii=False)


class TheGateWithoutABrowser(unittest.TestCase):
    """What the executor does with each thing the sandbox can answer; no Chromium needed."""
    PAGE = {'index.html': '<html lang="he" dir="rtl"><body><p>שלום</p></body></html>'}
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
        self.assertIn(R.PAGES_PATH, files)
        self.assertIn('.omni/_sandbox/rtl_verify.py', files)

    def test_what_it_sends_passes_the_real_sandbox_request_policy(self):
        """The seam rule: the staged snapshot and the command go through the sandbox's own validators, not a double."""
        from omni_prod import sandbox_request_policy as policy
        sandbox = StubSandbox(report_line([{**self.FOUND, 'findings': []}]))
        self.run_it(sandbox, 'warn')
        repository = dict(self.PAGE)
        repository[R.PAGES_PATH] = json.dumps([('index.html', self.PAGE['index.html'])])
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
        for name, sandbox, repository in (('no report', StubSandbox('nothing printed'), None),
                                          ('a crash exit', StubSandbox(report_line([]), returncode=1), None),
                                          ('the sandbox raised', StubSandbox(boom=RuntimeError('down')), None),
                                          ('no runner', type('NoRunner', (), {'execute': lambda s, **k: ExecutionReport(True, (), '')})(), None),
                                          ('no page', StubSandbox(), {'app.py': 'X = 1'}),
                                          ('a page errored', StubSandbox(report_line([{'path': 'index.html', 'error': 'TimeoutError: x', 'findings': []}])), None)):
            with self.subTest(name):
                ex, rep = self.run_it(sandbox, 'warn', repository)
                self.assertTrue(rep.passed)
                self.assertEqual(ex.last_rtl['status'], 'NOT_RUN')
                self.assertTrue(ex.last_rtl['reason'])
                ex, rep = self.run_it(sandbox, 'block', repository)
                self.assertFalse(rep.passed)
                self.assertEqual(rep.failures[0].acceptance_id, R.ACCEPTANCE_ID + '_UNVERIFIED')
                self.assertEqual(G.key_of(rep.failures[0].acceptance_id, rep.failures[0].message), 'LAYER_UNVERIFIED')   # its own words: it did not run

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
        entry = {'path': 'index.html', 'applicable': False, 'script': 'arabic', 'checked': {}, 'findings': []}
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
