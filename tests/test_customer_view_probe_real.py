"""Gate VIEW in a real Chromium (omni_prod/browser_probe.PROBE as the sandbox runs it), on a fixture café site with one defect
switched on at a time, and on the clean site, which must give no finding. A skip fails the job (browser-python.yml,
`customer-view`); v24-ci has no Chromium, so there the file skips. One browser run at a time on a machine (flock /tmp/browser.lock)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from omni_prod import browser_probe as B
from omni_prod.browser_fixtures import VIEW_DEFECTS, view_fixture_repository


def _chromium():
    for path in (os.environ.get('OMNI_CHROMIUM', ''), '/opt/pw-browsers/chromium', '/usr/bin/chromium'):
        if path and Path(path).exists():
            return path
    return None


def _has_playwright():
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(_chromium() and _has_playwright(), 'needs Chromium and Playwright')
class RealBrowser(unittest.TestCase):
    PORT = 8840

    def _probe(self, **defects):
        RealBrowser.PORT += 1
        with tempfile.TemporaryDirectory() as d:
            for rel, content in view_fixture_repository(port=RealBrowser.PORT, **defects).items():
                p = Path(d) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding='utf-8')
            manifest = json.loads((Path(d) / '.omni/project.json').read_text())
            manifest['start'] = [sys.executable, 'app.py']
            (Path(d) / '.omni/project.json').write_text(json.dumps(manifest))
            r = subprocess.run([sys.executable, '-c', B.PROBE], cwd=d, capture_output=True, text=True, timeout=120,
                               env={**os.environ, 'OMNI_CHROMIUM': _chromium()})
            out = B.parse_probe_output(r.stdout)
            self.assertIsNotNone(out, r.stdout[-500:] + r.stderr[-1500:])
            return out

    def _kinds(self, **defects):
        out = self._probe(**defects)
        self.assertEqual(out['view']['status'], 'OK', out['view'])
        return {f['kind'] for f in out['findings']}, out

    def test_a_working_site_has_no_finding_and_both_screens_were_measured(self):
        kinds, out = self._kinds()
        self.assertEqual(kinds, set())
        view = out['view']
        self.assertGreaterEqual(view['images']['total'], 2)               # the picture on the desktop and on the phone
        self.assertEqual(view['images']['broken'], 0)
        self.assertGreaterEqual(view['links']['checked'], 1)
        self.assertGreaterEqual(view['buttons']['checked'], 2)            # the menu button, pressed on each screen

    def test_a_console_error_is_caught_on_both_screens(self):
        kinds, out = self._kinds(console_error=True)
        self.assertEqual(kinds, {'console_error'})
        self.assertEqual({f['viewport'] for f in out['findings']}, {'desktop', 'mobile'})

    def test_a_failed_request_of_the_product_is_caught(self):
        kinds, out = self._kinds(request_404=True)
        self.assertEqual(kinds, {'request_failed'})
        self.assertIn('/api/nothing -> 404', out['findings'][0]['message'])

    def test_a_broken_image_is_caught(self):
        kinds, _ = self._kinds(broken_image=True)
        self.assertIn('broken_image', kinds)

    def test_a_broken_image_only_a_phone_loads_is_caught(self):
        kinds, out = self._kinds(mobile_image=True)
        self.assertIn('broken_image', kinds)
        self.assertEqual({f['viewport'] for f in out['findings'] if f['kind'] == 'broken_image'}, {'mobile'})

    def test_a_broken_image_far_below_the_fold_is_caught_after_scrolling(self):
        kinds, _ = self._kinds(lazy_broken=True)
        self.assertIn('broken_image', kinds)

    def test_a_link_to_a_missing_page_is_caught(self):
        kinds, out = self._kinds(broken_link=True)
        self.assertEqual(kinds, {'broken_link'})
        self.assertIn('/missing-page answers 404', out['findings'][0]['message'])

    def test_an_anchor_with_no_target_is_caught(self):
        kinds, out = self._kinds(broken_anchor=True)
        self.assertEqual(kinds, {'broken_link'})
        self.assertIn('#nowhere', out['findings'][0]['message'])

    def test_a_button_that_does_nothing_is_caught(self):
        kinds, _ = self._kinds(dead_button=True)
        self.assertEqual(kinds, {'dead_button'})

    def test_a_button_nobody_can_press_is_caught(self):
        kinds, _ = self._kinds(covered_button=True)
        self.assertEqual(kinds, {'button_blocked'})

    def test_a_blank_page_is_caught(self):
        kinds, _ = self._kinds(blank=True)
        self.assertIn('blank_page', kinds)

    def test_an_image_that_loads_but_never_shows_is_caught(self):
        kinds, _ = self._kinds(hidden_asset=True)
        self.assertEqual(kinds, {'asset_not_visible'})

    def test_an_unknown_defect_name_raises(self):
        with self.assertRaises(ValueError):
            view_fixture_repository(no_such_defect=True)

    def test_the_defect_list_is_the_list_this_class_covers(self):
        covered = {'console_error', 'request_404', 'broken_image', 'mobile_image', 'lazy_broken', 'broken_link',
                   'broken_anchor', 'dead_button', 'covered_button', 'blank', 'hidden_asset'}
        self.assertEqual(set(VIEW_DEFECTS), covered)


if __name__ == '__main__':
    unittest.main()
