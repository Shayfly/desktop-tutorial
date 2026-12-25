"""Visual QA (Production Assurance v2 §6; issue #6 Visual QA)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from omni_prod.autonomous_core import ExecutionReport
from omni_prod.visual_qa import SCRIPT, VISUAL_FAILURE_ID, VisualQAExecutor, build_script, parse

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'visual'
CHROMIUM = os.environ.get('OMNI_CHROMIUM') or next((p for p in ('/opt/pw-browsers/chromium', '/usr/bin/chromium')
                                                     if os.path.exists(p)), None)
try:
    import playwright  # noqa: F401
    HAVE_BROWSER = CHROMIUM is not None
except ImportError:
    HAVE_BROWSER = False


def _stdout(findings, shot=b'\xff\xd8jpeg'):
    import base64
    return ('OMNI_VISUAL_SHOT ' + base64.b64encode(shot).decode() + '\n' +
            'OMNI_VISUAL_QA ' + json.dumps({'viewport': 'x', 'findings': findings, 'controls': 3, 'text_elements': 5}))


class _Inner:
    def __init__(self, findings):
        self.findings, self.calls = findings, []

    def execute(self, **k):
        return ExecutionReport(True, (), '')

    def _run(self, repo, argv, tag, profile=None):
        self.calls.append((argv[-1], profile))
        return {'returncode': 0, 'stdout': _stdout(self.findings.get(argv[-1], [])), 'stderr': ''}


class ExecutorTests(unittest.TestCase):
    def test_shadow_mode_records_but_does_not_block(self):
        inner = _Inner({'mobile': [{'kind': 'h_overflow', 'detail': 'page width 600px', 'at': ''}]})
        ex = VisualQAExecutor(inner)
        stored = {}
        ex.screenshot_sink = lambda vp, jpg: stored.setdefault(vp, f'k/{vp}.jpg')
        with patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': ''}):          # explicit shadow mode
            self.assertTrue(ex.execute(repository={}, spec=None).passed)
        self.assertEqual([c[0] for c in inner.calls], ['desktop', 'mobile'])
        self.assertTrue(all(c[1] == 'browser' for c in inner.calls))
        self.assertEqual(ex.last_visual['status'], 'FINDINGS')
        self.assertEqual(ex.last_visual['mode'], 'shadow')
        self.assertEqual(ex.last_visual['viewports']['mobile']['counts'], {'h_overflow': 1})
        self.assertEqual(ex.last_visual['viewports']['desktop']['screenshot_key'], 'k/desktop.jpg')

    def test_enforced_rule_blocks_with_a_repairable_failure(self):
        inner = _Inner({'mobile': [{'kind': 'h_overflow', 'detail': 'page width 600px', 'at': ''}]})
        with patch.dict(os.environ, {'OMNI_VISUAL_QA_ENFORCE': 'h_overflow,unknown_rule'}):
            report = VisualQAExecutor(inner).execute(repository={}, spec=None)
        self.assertFalse(report.passed)
        self.assertEqual(report.failures[0].acceptance_id, VISUAL_FAILURE_ID)
        self.assertIn('(mobile) h_overflow', report.failures[0].message)

    def test_layout_rules_block_by_default_but_contrast_does_not(self):
        env = dict(os.environ); env.pop('OMNI_VISUAL_QA_ENFORCE', None)
        with patch.dict(os.environ, env, clear=True):
            contrast = _Inner({'desktop': [{'kind': 'low_contrast', 'detail': '4.1:1', 'at': 'button'}]})
            self.assertTrue(VisualQAExecutor(contrast).execute(repository={}, spec=None).passed)
            overflow = _Inner({'mobile': [{'kind': 'h_overflow', 'detail': '600px', 'at': ''}]})
            self.assertFalse(VisualQAExecutor(overflow).execute(repository={}, spec=None).passed)

    def test_no_runner_is_not_run_not_pass(self):
        ex = VisualQAExecutor(SimpleNamespace(execute=lambda **k: ExecutionReport(True, (), '')))
        r = ex.execute(repository={}, spec=None)              # T4: NOT_RUN is not PASS (and never was meant to be)
        self.assertFalse(r.passed)
        self.assertEqual([f.acceptance_id for f in r.failures], ['VISUAL_UNVERIFIED'])
        self.assertEqual(ex.last_visual['status'], 'NOT_RUN')

    def test_parse_survives_a_truncated_screenshot(self):
        report, shot = parse('OMNI_VISUAL_SHOT abc$$$\nOMNI_VISUAL_QA {"findings": []}')
        self.assertEqual(report, {'findings': []})
        self.assertIsNone(shot)


def _free_port() -> int:
    """A port the OS says is free now. The tests passed fixed ports (18731-18739); two negative controls of
    repair_converge_offscreen running at once (NC_JOBS=2) then started their pages on the same port and refused each
    other (run 45860673027: ERR_CONNECTION_REFUSED at 127.0.0.1:18733). The fixed numbers stay as the tests'
    arguments; this replaces them at the one place a page is started."""
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@unittest.skipUnless(HAVE_BROWSER, 'playwright + chromium not available')
class RealBrowserTests(unittest.TestCase):
    """Runs the exact in-sandbox script against two fixture products."""

    def _run(self, app, viewport, port):
        port = _free_port()
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(FIXTURES / f'{app}_app.py', Path(d) / 'app.py')
            (Path(d) / '.omni').mkdir()
            (Path(d) / '.omni' / 'project.json').write_text(json.dumps(
                {'port': port, 'start': [sys.executable, 'app.py'], 'health_path': '/'}))
            proc = subprocess.run([sys.executable, '-c', SCRIPT, viewport], cwd=d, capture_output=True, text=True,
                                  timeout=90, env=dict(os.environ, OMNI_CHROMIUM=CHROMIUM))
        report, shot = parse(proc.stdout)
        self.assertIsNotNone(report, proc.stderr[-800:])
        return {f['kind'] for f in report['findings']}, shot

    def test_a_clean_page_is_clean_at_tablet_size_too(self):
        from omni_prod.site_content.tablet_returns import tablet_script
        with patch.dict(globals(), SCRIPT=tablet_script()):
            self.assertEqual(self._run('good', 'tablet', 0)[0], set())

    def test_a_page_that_breaks_only_between_the_two_sizes_is_found_at_tablet_size(self):
        from omni_prod.site_content.tablet_returns import tablet_script
        self.assertEqual([self._run('tablet', size, 0)[0] for size in ('desktop', 'mobile')], [set(), set()])
        with patch.dict(globals(), SCRIPT=tablet_script()):
            self.assertEqual(self._run('tablet', 'tablet', 0)[0], {'h_overflow'})

    def test_the_same_page_with_columns_that_may_shrink_is_clean_at_every_size(self):
        from omni_prod.site_content.fluid_widths import BETWEEN, fluid
        from omni_prod.site_content.tablet_returns import tablet_script
        source = (FIXTURES / 'tablet_app.py').read_text(encoding='utf-8')
        css = source.partition('<style>')[2].partition('</style>')[0]
        self.assertIn(BETWEEN, fluid(css, [source]))
        with tempfile.TemporaryDirectory() as d, patch.dict(globals(), SCRIPT=tablet_script(), FIXTURES=Path(d)):
            (Path(d) / 'fluid_app.py').write_text(source.replace(css, fluid(css, [source])), encoding='utf-8')
            self.assertEqual([self._run('fluid', size, 0)[0] for size in ('desktop', 'mobile', 'tablet')], [set(), set(), set()])

    def test_a_clean_rtl_page_has_no_findings_on_desktop_or_mobile(self):
        for vp, port in (('desktop', 18731), ('mobile', 18732)):
            kinds, shot = self._run('good', vp, port)
            self.assertEqual(kinds, set(), vp)
            self.assertTrue(shot and shot[:2] == b'\xff\xd8', vp)          # a real JPEG

    def test_a_broken_page_triggers_every_planted_defect(self):
        kinds, _ = self._run('bad', 'mobile', 18733)
        for k in ('no_mobile_viewport', 'h_overflow', 'missing_lang', 'rtl_mismatch', 'small_touch', 'unlabelled_field',
                  'unnamed_control', 'positive_tabindex', 'overlap', 'broken_image', 'low_contrast', 'console_error'):
            self.assertIn(k, kinds)

    # bld_cb2d1b90a90f430c98603d14f8afa1a8 (2026-11-24): every round failed with "page width 11439px > viewport 1440px",
    # "page width 10389px > viewport 1560px" and "no meta viewport", with no element named. One skip link at
    # left:-9999px on a right-to-left page WITH a meta viewport gives exactly those numbers.
    OFFSCREEN_PAGE = ('<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
                      '<meta name="viewport" content="width=device-width,initial-scale=1"><title>מספרה</title><style>'
                      'body{margin:0;font-family:sans-serif;color:#111;background:#fff}'
                      '.skip-link{position:absolute;left:-9999px;top:0;background:#111;color:#fff;padding:8px}'
                      '.skip-link:focus{left:0}main{padding:16px}</style></head><body>'
                      '<a class="skip-link" href="#main">דלג לתוכן</a><main id="main"><h1>מספרה בעיר</h1>'
                      '<p>תורים בטלפון ובוואטסאפ</p></main></body></html>')

    def _findings(self, page, viewport, port):
        port = _free_port()
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(FIXTURES / 'offscreen_app.py', Path(d) / 'app.py')
            (Path(d) / 'page.html').write_text(page, encoding='utf-8')
            (Path(d) / '.omni').mkdir()
            (Path(d) / '.omni' / 'project.json').write_text(json.dumps(
                {'port': port, 'start': [sys.executable, 'app.py'], 'health_path': '/'}))
            proc = subprocess.run([sys.executable, '-c', SCRIPT, viewport], cwd=d, capture_output=True, text=True,
                                  timeout=90, env=dict(os.environ, OMNI_CHROMIUM=CHROMIUM))
        report, _ = parse(proc.stdout)
        self.assertIsNotNone(report, proc.stderr[-800:])
        return {f['kind']: f for f in report['findings'] if f['kind'] in ('h_overflow', 'no_mobile_viewport')}

    def test_the_element_that_widens_the_page_is_named(self):
        desktop = self._findings(self.OFFSCREEN_PAGE, 'desktop', 18734)
        self.assertEqual(desktop['h_overflow']['at'], 'a.skip-link')
        self.assertTrue(desktop['h_overflow']['detail'].startswith(
            'page width 11439px > viewport 1440px; it sticks out at x -9999..'), desktop['h_overflow']['detail'])
        mobile = self._findings(self.OFFSCREEN_PAGE, 'mobile', 18735)
        self.assertEqual(mobile['h_overflow']['at'], 'a.skip-link')
        self.assertTrue(mobile['h_overflow']['detail'].startswith('page width 10389px > viewport 390px'),
                        mobile['h_overflow']['detail'])

    def test_a_page_with_a_meta_viewport_is_never_called_one_without(self):
        mobile = self._findings(self.OFFSCREEN_PAGE, 'mobile', 18736)
        self.assertNotIn('no_mobile_viewport', mobile)                         # zoomed out by the overflow, not by it
        bare = self.OFFSCREEN_PAGE.replace('<meta name="viewport" content="width=device-width,initial-scale=1">', '')
        self.assertTrue(self._findings(bare, 'mobile', 18737)['no_mobile_viewport']['detail']
                        .startswith('no meta viewport in the page'))

    def test_the_platforms_rewrite_leaves_no_overflow(self):
        from omni_prod.offscreen import rewrite
        fixed, done = rewrite({'index.html': self.OFFSCREEN_PAGE})
        self.assertEqual(done, ['index.html:1 left -9999px'])
        for vp, port in (('desktop', 18738), ('mobile', 18739)):
            self.assertEqual(self._findings(fixed['index.html'], vp, port), {}, vp)

    def test_the_rewritten_skip_link_still_shows_when_focused(self):
        from playwright.sync_api import sync_playwright
        from omni_prod.offscreen import rewrite
        page_html = rewrite({'index.html': self.OFFSCREEN_PAGE})[0]['index.html']
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=CHROMIUM, args=['--no-sandbox', '--disable-dev-shm-usage'])
            page = b.new_context(viewport={'width': 1440, 'height': 900}).new_page()
            page.set_content(page_html)
            hidden = page.evaluate("() => document.querySelector('.skip-link').getBoundingClientRect().width")
            page.keyboard.press('Tab')
            shown = page.evaluate("() => { const e = document.activeElement, r = e.getBoundingClientRect();"
                                  " return [e.className, r.width, r.left >= 0 && r.right <= innerWidth]; }")
            b.close()
        self.assertLessEqual(hidden, 1)
        self.assertEqual(shown[0], 'skip-link')
        self.assertGreater(shown[1], 20)
        self.assertTrue(shown[2])


# float_overlap (the owner's brief build bld_85c75f5d, 2026-12-13): a position:fixed WhatsApp button covered the "reserve a
# table" button and a line of text on every page. The rule is measured in the real script, in a real browser, on fixture pages.
FLOAT = '.wa{position:fixed;right:20px;bottom:20px;width:56px;height:56px;border-radius:50%;background:#25d366;z-index:50}'


def float_page(css: str, body: str, title: str = 'מסעדה') -> str:
    return ('<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>' + title + '</title><style>'
            'body{margin:0;font-family:sans-serif;color:#111;background:#fff}p{margin:0 0 24px;font-size:18px;line-height:28px}'
            + css + '</style></head><body>' + body + '</body></html>')


LONG_TEXT = ''.join(f'<p>שורה מספר {i}: אנחנו מגישים אוכל טוב כל יום, בואו לטעום מהתפריט החדש שלנו</p>' for i in range(60))
SHORT_PAGE_CSS = 'main{position:relative;height:100vh;overflow:hidden}.cta{position:absolute;right:24px;bottom:24px;width:140px;height:44px;background:#b45309;color:#fff;border:0}'


def short_page(extra_css: str, inner: str) -> str:
    """A page exactly one screen tall: nothing can be scrolled clear of a float in its corner."""
    return float_page(SHORT_PAGE_CSS + FLOAT + extra_css, '<main><h1>מסעדה</h1>' + inner + '</main><a class="wa" href="#wa" aria-label="WhatsApp"></a>')


@unittest.skipUnless(HAVE_BROWSER, 'playwright + chromium not available')
class FloatOverlapTests(unittest.TestCase):
    """Runs the exact in-sandbox script against fixture pages (pages_app.py serves tests' pages/<name>.html)."""

    def run_script(self, pages: dict, viewport: str = 'desktop', script: str = SCRIPT, timeout: int = 120):
        """The whole report of the script on pages_app.py serving `pages` ({name: html})."""
        port = _free_port()
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(FIXTURES / 'pages_app.py', Path(d) / 'app.py')
            (Path(d) / 'pages').mkdir()
            for name, html in pages.items():
                (Path(d) / 'pages' / f'{name}.html').write_text(html, encoding='utf-8')
            (Path(d) / '.omni').mkdir()
            (Path(d) / '.omni' / 'project.json').write_text(json.dumps(
                {'port': port, 'start': [sys.executable, 'app.py'], 'health_path': '/'}))
            proc = subprocess.run([sys.executable, '-c', script, viewport], cwd=d, capture_output=True, text=True,
                                  timeout=timeout, env=dict(os.environ, OMNI_CHROMIUM=CHROMIUM))
        report, _ = parse(proc.stdout)
        self.assertIsNotNone(report, proc.stderr[-800:])
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        return report

    def scan(self, pages: dict, viewport: str = 'desktop', script: str = SCRIPT, status: str = 'OK'):
        report = self.run_script(pages, viewport, script)
        self.assertEqual(report['float_scan']['status'], status, report['float_scan'])
        return report['float_scan'], [f for f in report['findings'] if f['kind'] == 'float_overlap']

    def test_a_float_covering_the_call_to_action_is_named_with_its_page(self):
        scan, found = self.scan({'index': short_page('', '<button class="cta">להזמנת שולחן</button>')})
        self.assertEqual(len(found), 2, found)                  # the control it covers, and the page that keeps no room for it
        self.assertEqual(sum('no bottom padding for it' in f['detail'] for f in found), 1)
        found = [f for f in found if 'no bottom padding' not in f['detail']]
        self.assertEqual(found[0]['at'], 'a.wa')
        self.assertIn('[/] fixed 56x56px covers the control button.cta "להזמנת שולחן"', found[0]['detail'])
        self.assertIn('cannot be scrolled clear', found[0]['detail'])
        self.assertEqual(scan['pages'], ['/'])

    def test_a_float_covering_a_line_of_text_is_named(self):
        _, found = self.scan({'index': short_page('.note{position:absolute;right:24px;bottom:30px;margin:0}',
                                                  '<p class="note">שעות פתיחה עד חצות</p>')})
        found = [f for f in found if 'no bottom padding' not in f['detail']]
        self.assertEqual(len(found), 1, found)
        self.assertIn('covers the text "שעות פתיחה עד חצות"', found[0]['detail'])

    def test_a_float_clear_of_both_is_not_a_finding_on_desktop_or_on_a_phone(self):
        # long, full-width text passes under the float while scrolling and the page keeps 120px of bottom padding
        page = float_page(FLOAT + 'body{padding-bottom:120px}.cta{display:block;width:100%;height:44px;background:#b45309;color:#fff}',
                          '<main><h1>מסעדה</h1><button class="cta">להזמנת שולחן</button>' + LONG_TEXT + '</main>'
                          '<a class="wa" href="#wa" aria-label="WhatsApp"></a>')
        for viewport in ('desktop', 'mobile'):
            scan, found = self.scan({'index': page}, viewport)
            self.assertEqual(found, [], viewport)
            self.assertEqual(scan['floats'], 1)
            self.assertGreater(scan['steps'], 3)              # it did scroll

    def test_without_bottom_padding_the_last_line_stays_under_the_float(self):
        page = float_page(FLOAT, '<main><h1>מסעדה</h1>' + LONG_TEXT + '</main><a class="wa" href="#wa" aria-label="WhatsApp"></a>')
        _, found = self.scan({'index': page})
        details = ' | '.join(f['detail'] for f in found)
        self.assertIn('no bottom padding for it', details)
        self.assertIn('covers the text "שורה מספר 59', details)

    def test_a_float_larger_than_64px_is_named_and_a_bar_is_not(self):
        big = float_page(FLOAT.replace('56px', '120px') + 'body{padding-bottom:200px}', '<main><h1>מסעדה</h1>' + LONG_TEXT[:400] + '</main>'
                         '<a class="wa" href="#wa" aria-label="WhatsApp"></a>')
        _, found = self.scan({'index': big})
        self.assertEqual([f['detail'] for f in found if 'larger than 64px' in f['detail']],
                         ['[/] floating fixed 120x120px is larger than 64px: a floating button is small (at most 64px) and sits in a corner'])
        bar = float_page('.bar{position:fixed;left:0;right:0;bottom:0;height:90px;background:#222;color:#fff;padding:8px}body{padding-bottom:120px}',
                         '<main><h1>מסעדה</h1>' + LONG_TEXT + '</main><div class="bar">אתר זה משתמש בעוגיות</div>')
        self.assertEqual(self.scan({'index': bar})[1], [])

    def test_a_sticky_or_fixed_header_the_page_makes_room_for_is_not_a_defect(self):
        sticky = float_page('header{position:sticky;top:0;height:64px;background:#fff;border-bottom:1px solid #ccc}',
                            '<header><a href="#a">בית</a> <a href="#b">תפריט</a></header><main><h1>מסעדה</h1>' + LONG_TEXT + '</main>')
        fixed = float_page('header{position:fixed;top:0;left:0;right:0;height:64px;background:#fff}body{padding-top:64px}',
                           '<header><a href="#a">בית</a></header><main><h1>מסעדה</h1>' + LONG_TEXT + '</main>')
        for name, page in (('sticky', sticky), ('fixed', fixed)):
            scan, found = self.scan({'index': page})
            self.assertEqual(found, [], name)
            self.assertEqual(scan['floats'], 1, name)

    def test_a_fixed_header_over_the_first_heading_is_a_defect(self):
        page = float_page('header{position:fixed;top:0;left:0;right:0;height:64px;background:#fff}',
                          '<header><a href="#a">בית</a></header><main><h1>מסעדה</h1>' + LONG_TEXT + '</main>')
        _, found = self.scan({'index': page})
        self.assertEqual(len(found), 1, found)
        self.assertIn('covers the text "מסעדה"', found[0]['detail'])

    def test_a_float_painted_behind_the_text_covers_nothing(self):
        # a one-screen page, the line sits where the float is, and the float is painted under it (z-index -1)
        page = short_page('.wa{z-index:-1}.note{position:absolute;right:24px;bottom:30px;margin:0}', '<p class="note">שעות פתיחה עד חצות</p>')
        scan, found = self.scan({'index': page})
        self.assertEqual([f for f in found if 'covers' in f['detail']], [])
        self.assertEqual(scan['floats'], 1)

    def test_a_control_under_the_float_in_the_first_view_is_named_even_though_the_page_scrolls(self):
        page = float_page(FLOAT + 'body{padding-bottom:120px}.cta{position:absolute;top:calc(100vh - 60px);right:24px;width:140px;height:44px;background:#b45309;color:#fff;border:0}',
                          '<main><h1>מסעדה</h1>' + LONG_TEXT + '</main><button class="cta">להזמנת שולחן</button>'
                          '<a class="wa" href="#wa" aria-label="WhatsApp"></a>')
        _, found = self.scan({'index': page})
        self.assertEqual(len(found), 1, found)
        self.assertIn('covers the control button.cta "להזמנת שולחן"', found[0]['detail'])
        self.assertTrue(found[0]['detail'].endswith('at scroll 0px, in the first view'), found[0]['detail'])

    def test_content_under_a_pointer_events_none_float_is_not_judged_against_another(self):
        # game_kit (assemble.py): a fixed full-screen #rotate with pointer-events:none holds a sentence and a link; a fixed #screen
        # sits over the same corner. A click and the hit test pass through #rotate, so nothing of it is covered.
        page = float_page('#rotate{position:fixed;left:0;top:0;right:0;bottom:0;background:#fff;pointer-events:none}#rotate p,#rotate a{position:absolute;right:24px;bottom:30px;margin:0}'
                          '#rotate a{display:block;width:40px;height:30px}#screen{position:fixed;right:20px;bottom:20px;width:56px;height:56px;background:#222}',
                          '<div id="rotate"><p>סובבו את המכשיר</p><a href="#x">למעבר</a></div><div id="screen"></div>')
        scan, found = self.scan({'index': page})
        self.assertEqual(found, [])
        self.assertEqual(scan['floats'], 2)

    def test_content_inside_a_fixed_or_sticky_element_is_judged_against_every_other_float(self):
        wa = '<a class="wa" href="#wa" aria-label="WhatsApp"></a>'
        cases = {
            ('desktop', 'covers the control button.cta "להזמנת שולחן"'): float_page(
                FLOAT + 'body{padding-bottom:120px}.hero{position:sticky;top:0;height:100vh;background:#fde68a}.hero .cta{position:absolute;right:24px;bottom:24px;width:140px;height:44px;background:#b45309;color:#fff;border:0}main{position:relative;background:#fff}',
                '<section class="hero"><h1>מסעדה</h1><button class="cta">להזמנת שולחן</button></section><main>' + LONG_TEXT + '</main>' + wa),
            ('mobile', 'covers the control button "התקשרו"'): float_page(
                FLOAT.replace('bottom:20px', 'bottom:8px') + 'body{padding-bottom:140px}.bar{position:fixed;left:0;right:0;bottom:0;height:72px;background:#111;display:flex;gap:8px;padding:8px}.bar button{flex:1;height:56px;background:#b45309;color:#fff;border:0}',
                '<main><h1>מסעדה</h1>' + LONG_TEXT + '</main><div class="bar"><button>התקשרו</button><button>להזמנת שולחן</button></div>' + wa),
            ('desktop', 'covers the text "אנחנו משתמשים בעוגיות"'): float_page(
                FLOAT + 'body{padding-bottom:140px}.cookie{position:fixed;left:0;right:0;bottom:0;padding:16px;background:#f3f4f6;display:flex;justify-content:space-between;align-items:center}.cookie button{height:44px;width:120px}',
                '<main><h1>מסעדה</h1>' + LONG_TEXT + '</main><div class="cookie"><span>אנחנו משתמשים בעוגיות</span><button>אישור</button></div>' + wa),
            ('desktop', 'covers the text "הזמנה מהירה"'): float_page(
                FLOAT.replace('right:20px;bottom:20px', 'left:20px;top:340px') + 'body{padding-bottom:140px}.tab{position:fixed;left:0;top:330px;width:110px;padding:8px;background:#eee;margin:0}',
                '<main><h1>מסעדה</h1>' + LONG_TEXT + '</main><p class="tab">הזמנה מהירה</p>' + wa),
            ('desktop', 'covers the control button "להזמנת שולחן"'): float_page(
                FLOAT.replace('right:20px;bottom:20px', 'left:60px;top:300px') + '.wrap{display:flex;gap:24px}.side{position:sticky;top:240px;align-self:flex-start;width:360px;height:200px;background:#eee}.side button{margin:40px 0 0 0;width:300px;height:44px}main{flex:1}',
                '<div class="wrap"><main><h1>מסעדה</h1>' + LONG_TEXT + '</main><aside class="side"><h2>הזמנה</h2><button>להזמנת שולחן</button></aside></div>' + wa)}
        for (viewport, expected), page in cases.items():
            _, found = self.scan({'index': page}, viewport)
            self.assertTrue([f for f in found if expected in f['detail']], (viewport, expected, found))

    def test_a_scan_whose_answer_is_not_float_overlap_findings_is_not_run_and_never_a_crash_downstream(self):
        page = float_page('', '<script>if (matchMedia("(prefers-reduced-motion: reduce)").matches) Array.prototype.map = function () { return ["x"]; };</script><main><h1>מסעדה</h1></main>')
        report = self.run_script({'index': page})
        self.assertEqual(report['float_scan']['status'], 'NOT_RUN')
        self.assertIn('not float_overlap findings', report['float_scan']['reason'])
        self.assertEqual([f for f in report['findings'] if not isinstance(f, dict) or f.get('kind') == 'x'], [])

    def test_what_the_audited_page_logs_after_the_scan_began_is_not_its_console(self):
        # Not a timer: the page marks itself loaded, then logs an error the moment the SERVER has seen another visitor open "/" (the float scan opens it). With the audited page
        # closed before the scan (as the script does) nobody is left to log it; with the page still listening it logs it, however fast or slow the machine is
        # (the first version logged at 2000 ms, which a fast runner's whole scan beat: control FO34 went red on main with the test green).
        page = float_page('', '<script>fetch("/__mark").then(function () { (function poll() { fetch("/__scan").then(function (r) { return r.text(); }).then(function (t) {'
                             ' if (t === "1") { console.error("late error"); } else { setTimeout(poll, 20); } }); })(); });</script><main><h1>מסעדה</h1></main>')
        report = self.run_script({'index': page})
        self.assertIn(report['float_scan']['status'], ('OK', 'PARTIAL'), report['float_scan'])        # the scan did run: the server was asked for "/" a second time
        self.assertEqual([f for f in report['findings'] if f['kind'] == 'console_error'], [])

    def test_findings_beyond_the_pages_six_are_counted_not_dropped_silently(self):
        css = (SHORT_PAGE_CSS.replace('.cta{', '.cta,.cta2{') + FLOAT.replace('56px', '70px') + '.wb{position:fixed;left:20px;bottom:20px;width:70px;height:70px;background:#25d366;z-index:50}'
               '.cta2{right:auto;left:24px}.note,.note2{position:absolute;bottom:60px;margin:0}.note{right:24px}.note2{left:24px}')
        page = float_page(css, '<main><h1>מסעדה</h1><button class="cta">א</button><button class="cta2">ב</button><p class="note">שעות פתיחה עד חצות</p><p class="note2">הזמנות עד שמונה</p></main>'
                          '<a class="wa" href="#wa" aria-label="a"></a><a class="wb" href="#wb" aria-label="b"></a>')
        scan, found = self.scan({'index': page})
        self.assertEqual((len(found), scan['truncated']), (6, 2), found)

    def test_the_platforms_own_badge_is_not_judged(self):
        badge = ('<a data-148ai-brand="1" href="https://148ailabs.com" style="position:fixed;right:14px;bottom:14px;z-index:2147483000;'
                 'background:#07101f;color:#fff;padding:7px 10px;font:600 12px/1 system-ui">Built with 148AI</a>')
        page = float_page('.note{position:absolute;right:24px;bottom:12px;margin:0}main{height:100vh;position:relative}',
                          '<main><h1>מסעדה</h1><p class="note">שעות פתיחה עד חצות</p></main>' + badge)
        scan, found = self.scan({'index': page})
        self.assertEqual(found, [])
        self.assertEqual(scan['floats'], 0)

    def test_a_float_with_nothing_under_it_needs_no_bottom_padding(self):
        # a corner chat next to a centred 640px column, a back-to-top button, a footer with 96px of its own padding and a
        # React #root wrapper that carries the padding: none has content under the float, none is a finding
        col = 'main{width:640px;margin:0 auto}'
        pages = {
            'corner chat': float_page(col + FLOAT, '<main>' + LONG_TEXT + '</main><a class="wa" href="#wa" aria-label="chat"></a>'),
            'back to top': float_page(col + '.top{position:fixed;right:20px;bottom:20px;width:40px;height:40px;background:#222}',
                                      '<main>' + LONG_TEXT + '</main><a class="top" href="#top" aria-label="top"></a>'),
            'footer padding': float_page(FLOAT + 'footer{padding:0 0 96px}', '<main>' + LONG_TEXT[:2400] + '</main><footer>' + LONG_TEXT[2400:] + '</footer>'
                                         '<a class="wa" href="#wa" aria-label="chat"></a>'),
            'root wrapper': float_page(FLOAT + '#root{padding-bottom:96px}', '<div id="root"><main>' + LONG_TEXT + '</main></div>'
                                       '<a class="wa" href="#wa" aria-label="chat"></a>')}
        for name, page in pages.items():
            scan, found = self.scan({'index': page})
            self.assertEqual(found, [], name)
            self.assertEqual(scan['floats'], 1, name)

    def test_a_page_that_needs_more_steps_than_the_bound_is_partial_and_says_so(self):
        scan, _ = self.scan({'index': float_page('', '<main>' + LONG_TEXT + '</main>')}, script=build_script(max_steps=3), status='PARTIAL')
        self.assertEqual(scan['limits_hit'], ['steps'])
        self.assertEqual(scan['steps'], 3)

    def test_a_page_with_more_elements_than_the_bound_is_partial_and_says_so(self):
        scan, _ = self.scan({'index': float_page('', '<main>' + LONG_TEXT + '</main>')}, script=build_script(max_elements=20), status='PARTIAL')
        self.assertEqual(scan['limits_hit'], ['elements'])

    def test_a_page_not_reached_in_the_time_budget_is_named_and_the_scan_is_partial(self):
        home = float_page('', '<nav><a href="/menu">תפריט</a></nav><main><h1>מסעדה</h1></main>')
        scan, _ = self.scan({'index': home, 'menu': float_page('', '<main><h1>תפריט</h1></main>')},
                            script=build_script(budget_s=0.001), status='PARTIAL')
        self.assertEqual(scan['skipped'], [{'page': '/menu', 'reason': 'time budget'}])
        self.assertEqual(scan['pages'], ['/'])

    def test_an_invisible_float_covers_nothing(self):
        scan, found = self.scan({'index': short_page('.wa{opacity:0}', '<button class="cta">להזמנת שולחן</button>')})
        self.assertEqual(found, [])

    def test_a_home_page_the_scan_cannot_read_is_not_run_and_the_rest_of_the_report_stays(self):
        page = float_page('', '<script>document.createTreeWalker = function () { throw new Error("boom"); };</script><main><h1>מסעדה</h1></main>')
        report = self.run_script({'index': page})
        self.assertEqual(report['float_scan']['status'], 'NOT_RUN')
        self.assertIn('boom', report['float_scan']['reason'])
        self.assertGreater(report['text_elements'], 0)           # the audit before it is reported as always

    def test_a_page_that_never_answers_ends_the_scan_at_the_wall_clock_not_the_run(self):
        home = short_page('', '<button class="cta">להזמנת שולחן</button><nav><a href="/menu">תפריט</a> <a href="/about">עלינו</a></nav>')
        hang = float_page('', '<script>setTimeout(function () { while (true) {} }, 50);</script><main><h1>תפריט</h1></main>')
        started = time.time()
        report = self.run_script({'index': home, 'menu': hang, 'about': float_page('', '<main><h1>עלינו</h1></main>')}, script=build_script(hard_wall_s=6), timeout=60)
        self.assertLess(time.time() - started, 40)
        scan = report['float_scan']
        self.assertEqual(scan['status'], 'PARTIAL')
        self.assertEqual(scan['reason'], 'hard wall clock of 6 s: page /menu did not answer the scan; not reached: /about')
        self.assertEqual(scan['pages'], ['/'])
        self.assertTrue([f for f in report['findings'] if f['kind'] == 'float_overlap' and 'covers the control' in f['detail']])

    def test_the_pages_its_own_links_reach_are_scanned_and_named(self):
        home = float_page('', '<nav><a href="/menu">תפריט</a> <a href="/missing">אין</a> <a href="https://example.com/x">חוץ</a></nav><main><h1>מסעדה</h1><p>ברוכים הבאים</p></main>')
        scan, found = self.scan({'index': home, 'menu': short_page('body{padding-bottom:0}', '<button class="cta">להזמנת שולחן</button>')})
        found = [f for f in found if 'no bottom padding' not in f['detail']]
        self.assertEqual(scan['pages'], ['/', '/menu'])
        self.assertEqual([s['page'] for s in scan['skipped']], ['/missing'])
        self.assertEqual(scan['status'], 'OK')
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0]['detail'].startswith('[/menu] '), found[0]['detail'])

    def test_the_page_count_is_bounded_and_the_rest_is_counted(self):
        links = ''.join(f'<a href="/p{i}">{i}</a> ' for i in range(7))
        pages = {'index': float_page('', f'<nav>{links}</nav><main><h1>מסעדה</h1></main>')}
        pages.update({f'p{i}': float_page('', '<main><h1>עמוד</h1></main>') for i in range(7)})
        scan, _ = self.scan(pages)
        self.assertEqual(scan['pages'], ['/', '/p0', '/p1', '/p2'])
        self.assertEqual(scan['more_pages'], 4)


class FloatOverlapPolicyTests(unittest.TestCase):
    """The rule's place in the policy: advisory until the replay shows 0 false positives, and never half-measured when enforced."""

    FINDING = {'kind': 'float_overlap', 'detail': '[/] fixed 56x56px covers the text "x"', 'at': 'a.wa'}

    @staticmethod
    def stdout(findings, scan):
        import base64
        report = {'viewport': 'x', 'findings': findings, 'controls': 3, 'text_elements': 5}
        if scan is not None:
            report['float_scan'] = scan
        return 'OMNI_VISUAL_SHOT ' + base64.b64encode(b'\xff\xd8jpeg').decode() + '\nOMNI_VISUAL_QA ' + json.dumps(report)

    def run_check(self, findings, scan, enforce=None):
        out = self.stdout(findings, scan)
        inner = _Inner({})
        inner._run = lambda repo, argv, tag, profile=None: {'returncode': 0, 'stdout': out, 'stderr': ''}
        ex = VisualQAExecutor(inner)
        env = {} if enforce is None else {'OMNI_VISUAL_QA_ENFORCE': enforce}
        with patch.dict(os.environ, env):
            if enforce is None:
                os.environ.pop('OMNI_VISUAL_QA_ENFORCE', None)
            report = ex.execute(repository={}, spec=None)
        return report, ex

    def test_the_rule_is_advisory_by_default_and_the_promotion_condition_is_written_down(self):
        from omni_prod import visual_qa
        self.assertIn('float_overlap', visual_qa.RULES)
        self.assertNotIn('float_overlap', visual_qa.DEFAULT_ENFORCED)
        self.assertIn('flagged: 0 AND incomplete: 0', visual_qa.FLOAT_PROMOTION)
        report, ex = self.run_check([self.FINDING], {'status': 'OK', 'pages': ['/']})
        self.assertTrue(report.passed)
        self.assertEqual(ex.last_visual['status'], 'FINDINGS')
        self.assertEqual(ex.last_visual['viewports']['mobile']['counts'], {'float_overlap': 1})
        self.assertEqual(ex.last_visual['viewports']['mobile']['float_scan']['pages'], ['/'])

    def test_when_enforced_a_finding_blocks_with_the_page_and_the_element(self):
        report, _ = self.run_check([self.FINDING], {'status': 'OK', 'pages': ['/']}, enforce='float_overlap')
        self.assertFalse(report.passed)
        self.assertIn('visual (desktop) float_overlap: a.wa [/] fixed 56x56px covers the text', report.failures[0].message)

    def test_when_enforced_a_scan_that_did_not_finish_is_not_a_pass(self):
        for scan, why in ((None, 'no float_scan in the report'),
                          ({'status': 'NOT_RUN', 'reason': 'TimeoutError: home'}, 'TimeoutError: home'),
                          ({'status': 'PARTIAL', 'skipped': [{'page': '/menu', 'reason': 'time budget'}]}, 'time budget')):
            report, ex = self.run_check([], scan, enforce='float_overlap')
            self.assertFalse(report.passed, scan)
            self.assertEqual(ex.last_visual['status'], 'NOT_RUN', scan)
            self.assertIn(f'float_overlap was not fully measured: ', report.failures[0].message)
            self.assertIn(why, report.failures[0].message)

    def test_advisory_records_an_unfinished_scan_and_the_build_goes_on(self):
        report, ex = self.run_check([], {'status': 'PARTIAL', 'skipped': [{'page': '/menu', 'reason': 'time budget'}]})
        self.assertTrue(report.passed)
        self.assertEqual(ex.last_visual['viewports']['desktop']['float_scan']['status'], 'PARTIAL')

    def test_the_bounds_are_checked_and_an_unknown_value_raises(self):
        from omni_prod import visual_qa
        self.assertEqual(visual_qa.float_limits()['max_pages'], 4)
        for bad in (0, -1, True, 'x', None):
            with patch.dict(visual_qa.FLOAT_LIMITS, {'max_steps': bad}):
                with self.assertRaises(ValueError):
                    visual_qa.float_limits()
        self.assertIn("'max_pages': 4", visual_qa.SCRIPT)             # the script reads the table, not its own numbers

    def test_a_float_scan_that_is_not_a_dict_is_not_run_and_never_a_crash(self):
        report, ex = self.run_check([], 'oops')
        self.assertTrue(report.passed)
        self.assertEqual(ex.last_visual['viewports']['desktop']['float_scan'], {'status': 'NOT_RUN', 'reason': 'malformed float_scan'})
        blocked, _ = self.run_check([], 'oops', enforce='float_overlap')
        self.assertFalse(blocked.passed)

    def test_the_replay_names_the_scan_status_of_every_viewport(self):
        from omni_prod.gate_replay import _visual_summary
        ex = VisualQAExecutor(_Inner({}))
        ex.last_visual = {'status': 'FINDINGS', 'viewports': {'desktop': {'status': 'FINDINGS', 'counts': {'float_overlap': 1}, 'float_scan': {'status': 'PARTIAL'}},
                                                              'mobile': {'status': 'PASS', 'counts': {}, 'float_scan': {'status': 'OK'}}}}
        ex.last_visual['viewports']['desktop']['float_scan']['skipped'] = [{'page': '/x', 'reason': 'HTTP error status'}]
        views = _visual_summary(ex)['viewports']
        self.assertEqual((views['desktop']['float_scan'], views['mobile']['float_scan']), ('PARTIAL', 'OK'))
        self.assertEqual((views['desktop']['float_skipped'], views['mobile']['float_skipped']), (1, 0))

    def test_the_replay_notice_of_the_workflow_prints_the_float_overlap_summary(self):
        text = (Path(__file__).resolve().parent.parent / '.github' / 'workflows' / 'postdeploy-checks.yml').read_text(encoding='utf-8')
        self.assertIn('("versions", "counts", "policy", "policy_agrees_with_chain", "float_overlap")', text)

    def test_a_limit_override_may_only_name_a_known_limit(self):
        from omni_prod import visual_qa
        self.assertIn("'max_steps': 3", visual_qa.build_script(max_steps=3))
        with self.assertRaises(ValueError):
            visual_qa.build_script(max_step=3)

    def test_the_replay_summary_counts_scanned_flagged_and_incomplete_versions(self):
        from omni_prod.gate_replay import float_overlap_summary
        view = lambda scan, n=0, skipped=0: {'float_scan': scan, 'float_skipped': skipped, 'counts': {'float_overlap': n} if n else {}}      # noqa: E731
        results = [{'visual': {'viewports': {'desktop': view('OK'), 'mobile': view('OK')}}},
                   {'visual': {'viewports': {'desktop': view('OK', 2), 'mobile': view('OK', 0, 1)}}},
                   {'visual': {'viewports': {'desktop': view('OK'), 'mobile': view('PARTIAL')}}},
                   {'visual': None}, {'status': 'ERROR'}]
        self.assertEqual(float_overlap_summary(results), {'replayed': 5, 'scanned': 2, 'flagged': 1, 'incomplete': 3, 'skipped_pages': 1})

    def test_versions_whose_visual_check_never_ran_are_incomplete_and_cannot_pass_the_promotion(self):
        from omni_prod.gate_replay import float_overlap_summary
        self.assertEqual(float_overlap_summary([{'status': 'ERROR'}] * 5),
                         {'replayed': 5, 'scanned': 0, 'flagged': 0, 'incomplete': 5, 'skipped_pages': 0})
        from omni_prod import visual_qa
        self.assertIn('counts as incomplete', visual_qa.FLOAT_PROMOTION)



@unittest.skipUnless(CHROMIUM, 'chromium not available')
class TheWidthsThatMayShrinkMoveNothingAtTheTwoSizes(unittest.TestCase):
    """The promise that makes site_content/fluid_widths.py safe, on pages of the real library route (stub answers): with fixed widths in the
    developer's stylesheet, every box at 390 and at 1440 is where it is without the rewrite. Each page is opened in a frame of each width;
    nothing outside is reached (no DNS), so the fonts are the machine's own and the same for both, and the
    entrance animations are finished first (measured half way, a page differs from itself)."""
    PLANTED = {'opening': '.actions{min-width:24rem}@media (min-width:600px){.hero-copy{width:800px}.split{display:grid;grid-template-columns:560px 480px}}',
               'offer': '@media (min-width:600px){.cards,.svc-list{display:grid;grid-template-columns:repeat(3,300px)}}',
               'proof': '@media (min-width:600px){.steps{display:grid;grid-template-columns:repeat(4,minmax(240px,1fr))}.faq{width:900px}}',
               'contact': '@media (min-width:600px){.form{min-width:40rem}}'}
    MEASURE = """<script>addEventListener('load', () => setTimeout(() => {document.getAnimations().forEach(a => a.finish());
      parent.postMessage([location.hash, document.documentElement.scrollWidth,
      [...document.body.querySelectorAll('*')].map(e => {const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(v => v.toFixed(2)).join()})], '*')}, 300))</script>"""
    PARENT = """<!DOCTYPE html><body><pre id="out"></pre><script>const all = {}; addEventListener('message', e => {all[e.data[0].slice(1)] = e.data.slice(1);
      document.getElementById('out').textContent = JSON.stringify(all)})</script>%s"""

    def boxes(self, pages: dict, widths) -> dict:
        """{(page, width): (the page's scroll width, the box of every element)}."""
        with tempfile.TemporaryDirectory() as d:
            frames = []
            for name, html in pages.items():
                (Path(d) / f'{name}.html').write_text(html.replace('</body>', self.MEASURE + '</body>'), encoding='utf-8')
                frames += [f'<iframe src="{name}.html#{name}@{w}" width="{w}" height="900" style="border:0"></iframe>' for w in widths]
            (Path(d) / 'all.html').write_text(self.PARENT % ''.join(frames), encoding='utf-8')
            out = subprocess.run([CHROMIUM, '--headless', '--no-sandbox', '--disable-gpu', f'--user-data-dir={d}/profile', '--window-size=1600,1000', '--hide-scrollbars',
                                  '--host-resolver-rules=MAP * ~NOTFOUND', '--virtual-time-budget=15000', '--dump-dom', f'file://{d}/all.html'],
                                 capture_output=True, text=True, timeout=120).stdout
        import html as H
        got = json.loads(H.unescape(out.partition('<pre id="out">')[2].partition('</pre>')[0]) or '{}')
        self.assertEqual(len(got), len(pages) * len(widths), 'a page did not answer')
        return {tuple(k.split('@')): v for k, v in got.items()}

    def test_every_box_stays_at_390_and_1440_and_a_tablet_no_longer_overflows(self):
        from omni_prod.site_content.fluid_widths import BETWEEN
        from omni_prod.site_content.render import PAGE
        from tests import design_language_briefs as B
        from tests.test_design_language import build
        pages = {}
        with patch.dict(B.STYLE, {g: B.STYLE[g] + css for g, css in self.PLANTED.items()}):
            for name in (B.LAW, B.BAKERY, B.GYM):
                for language in ('off', 'owner'):
                    for flag in ('off', 'owner'):
                        pages[f'{name}-{language}-{flag}'] = build(name, flag=language, OMNI_SITE_TABLET=flag)[2][PAGE]
        got = self.boxes(pages, (390, 768, 1024, 1440))
        for page in [p[:-len('-owner')] for p in pages if p.endswith('-owner')]:
            with self.subTest(page=page):
                self.assertEqual((pages[f'{page}-off'].count(BETWEEN), pages[f'{page}-owner'].count(BETWEEN) > 3), (0, True))
                at = lambda flag, width: got[f'{page}-{flag}', str(width)]
                for width in (390, 1440):
                    self.assertGreater(len(at('off', width)[1]), 200)
                    self.assertEqual(at('owner', width), at('off', width), width)
                for width in (768, 1024):
                    self.assertGreater(at('off', width)[0], width)             # the planted widths do break the page between the two sizes
                    self.assertLessEqual(at('owner', width)[0], width)


if __name__ == '__main__':
    unittest.main()
