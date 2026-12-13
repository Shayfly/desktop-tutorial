"""Visual QA (Production Assurance v2 §6; issue #6 Visual QA)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from omni_prod.autonomous_core import ExecutionReport
from omni_prod.visual_qa import SCRIPT, VISUAL_FAILURE_ID, VisualQAExecutor, parse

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

    def scan(self, pages: dict, viewport: str = 'desktop'):
        port = _free_port()
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(FIXTURES / 'pages_app.py', Path(d) / 'app.py')
            (Path(d) / 'pages').mkdir()
            for name, html in pages.items():
                (Path(d) / 'pages' / f'{name}.html').write_text(html, encoding='utf-8')
            (Path(d) / '.omni').mkdir()
            (Path(d) / '.omni' / 'project.json').write_text(json.dumps(
                {'port': port, 'start': [sys.executable, 'app.py'], 'health_path': '/'}))
            proc = subprocess.run([sys.executable, '-c', SCRIPT, viewport], cwd=d, capture_output=True, text=True,
                                  timeout=120, env=dict(os.environ, OMNI_CHROMIUM=CHROMIUM))
        report, _ = parse(proc.stdout)
        self.assertIsNotNone(report, proc.stderr[-800:])
        self.assertEqual(report['float_scan']['status'], 'OK', report['float_scan'])
        return report['float_scan'], [f for f in report['findings'] if f['kind'] == 'float_overlap']

    def test_a_float_covering_the_call_to_action_is_named_with_its_page(self):
        scan, found = self.scan({'index': short_page('', '<button class="cta">להזמנת שולחן</button>')})
        self.assertEqual(len(found), 2, found)                  # the control it covers, and the page that keeps no room for it
        self.assertIn('no bottom padding for it', found[0]['detail'])
        found = found[1:]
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
        self.assertIn('0 findings on every version that worked', visual_qa.FLOAT_PROMOTION)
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

    def test_the_replay_summary_counts_scanned_flagged_and_incomplete_versions(self):
        from omni_prod.gate_replay import float_overlap_summary
        view = lambda scan, n=0: {'float_scan': scan, 'counts': {'float_overlap': n} if n else {}}      # noqa: E731
        results = [{'visual': {'viewports': {'desktop': view('OK'), 'mobile': view('OK')}}},
                   {'visual': {'viewports': {'desktop': view('OK', 2), 'mobile': view('OK')}}},
                   {'visual': {'viewports': {'desktop': view('OK'), 'mobile': view('PARTIAL')}}},
                   {'visual': None}, {'status': 'ERROR'}]
        self.assertEqual(float_overlap_summary(results), {'scanned': 2, 'flagged': 1, 'incomplete': 1})


if __name__ == '__main__':
    unittest.main()
