"""Gate VIEW in a real Chromium (omni_prod/browser_probe.PROBE as the sandbox runs it), on a fixture café site with one defect
switched on at a time, and on 17 WORKING sites, each built around a pattern a careless rule calls a defect (review of #819, finding 2):
they must give no finding. A skip fails the job (browser-python.yml,
`customer-view`); v24-ci has no Chromium, so there the file skips. One browser run at a time on a machine (flock /tmp/browser.lock)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from omni_prod import browser_probe as B
from omni_prod.browser_fixtures import HEALTHY_SITES, VIEW_DEFECTS, healthy_site_repository, view_fixture_repository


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
    PORT = 8940

    def _probe(self, repo_of):
        RealBrowser.PORT += 1
        with tempfile.TemporaryDirectory() as d:
            for rel, content in repo_of(RealBrowser.PORT).items():
                p = Path(d) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding='utf-8')
            manifest = json.loads((Path(d) / '.omni/project.json').read_text())
            manifest['start'] = [sys.executable, 'app.py']
            (Path(d) / '.omni/project.json').write_text(json.dumps(manifest))
            started = time.time()
            r = subprocess.run([sys.executable, '-c', B.PROBE], cwd=d, capture_output=True, text=True, timeout=120,
                               env={**os.environ, 'OMNI_CHROMIUM': _chromium()})
            self.took = time.time() - started
            out = B.parse_probe_output(r.stdout)
            self.assertIsNotNone(out, r.stdout[-500:] + r.stderr[-1500:])
            return out

    def _kinds(self, **defects):
        out = self._probe(lambda port: view_fixture_repository(port=port, **defects))
        self.assertEqual(out['view']['status'], 'OK', out['view'])
        return {f['kind'] for f in out['findings']}, out

    def test_a_working_site_has_no_finding_and_both_screens_were_measured(self):
        kinds, out = self._kinds()
        self.assertEqual(kinds, set())
        self.assertEqual(out['view']['viewports'], ['desktop', 'mobile'])
        self.assertGreaterEqual(out['view']['images']['total'], 2)       # the picture on the desktop and on the phone
        self.assertEqual(out['view']['images']['broken'], 0)

    def test_the_view_pass_adds_little_time(self):
        # review of #819, finding 3: no more than a few seconds (measured: about 1.6 s on top of a probe of 2.8 s)
        self._kinds()
        self.assertLess(self.took, 12, self.took)

    def _working_site(self, name):
        out = self._probe(lambda port: healthy_site_repository(name, port=port))
        self.assertEqual(out['view']['status'], 'OK', out['view'])
        self.assertEqual([f['message'] for f in out['findings']], [], name)

    def test_there_are_seventeen_working_sites_and_each_has_its_test(self):
        # review of #819, finding 2: 13 of 16 working sites had a finding (carousel, quantity buttons, tabs, a modal, a hash router,
        # a 401 for a logged-out visitor, a hover overlay, a canvas, content after one second, a back-to-top button, an external
        # image, an optional API that answers 404, an svg without a size, a lazy image, reveal on scroll, a desktop-only image; and a canvas game whose sprite sheet is off screen, found by the re-review of 7ddf3093)
        self.assertEqual(len(HEALTHY_SITES), 17)
        for name in HEALTHY_SITES:
            self.assertTrue(hasattr(RealBrowser, f'test_working_site_{name}'), name)

    def test_a_console_error_is_caught_on_the_phone(self):
        kinds, out = self._kinds(console_error=True)
        self.assertEqual(kinds, {'console_error'})
        self.assertEqual({f['viewport'] for f in out['findings']}, {'mobile'})

    def test_a_file_the_page_asks_for_and_the_product_lacks_is_caught(self):
        kinds, out = self._kinds(request_404=True)
        self.assertEqual(kinds, {'request_failed'})
        self.assertIn('/missing.css -> 404', out['findings'][0]['message'])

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

    def test_a_blank_page_is_caught(self):
        kinds, _ = self._kinds(blank=True)
        self.assertEqual(kinds, {'blank_page'})

    def test_the_main_image_that_loads_but_never_shows_is_caught(self):
        kinds, _ = self._kinds(hidden_asset=True)
        self.assertEqual(kinds, {'asset_not_visible'})

    def test_a_page_that_locks_the_browser_on_a_phone_is_reported_not_waited_for(self):
        # review of #819, finding 3: the sandbox would stop the run at 150 s and the build would fail even in warn mode
        out = self._probe(lambda port: view_fixture_repository(port=port, freeze_on_phone=True))
        self.assertLess(self.took, 45, self.took)
        self.assertEqual(out['view']['status'], 'PARTIAL')
        self.assertIn('hard_wall', out['view']['limits_hit'])
        self.assertTrue(any('hard wall clock' in x for x in out['view']['not_run']))
        self.assertEqual(out['view']['viewports'], ['desktop'])           # what was measured before the wall is kept

    def test_an_unknown_defect_or_site_name_raises(self):
        with self.assertRaises(ValueError):
            view_fixture_repository(no_such_defect=True)
        with self.assertRaises(ValueError):
            healthy_site_repository('no_such_site')

    def test_the_defect_list_is_the_list_this_class_covers(self):
        covered = {'console_error', 'request_404', 'broken_image', 'mobile_image', 'lazy_broken', 'blank', 'hidden_asset',
                   'freeze_on_phone'}
        self.assertEqual(set(VIEW_DEFECTS), covered)


for _name in HEALTHY_SITES:
    setattr(RealBrowser, f'test_working_site_{_name}', lambda self, _n=_name: self._working_site(_n))


if __name__ == '__main__':
    unittest.main()
