"""Review of PR #626 (2026-11-30): the brand image (logo or icon) beside the hero image, and an uploaded logo beside a
generated icon.

B1: the header's brand image is the page's FIRST <img>; worker gate G4 (perf_lazy_images, IMG_NOT_LAZY) lets only the
first <img> be non-lazy, so a hero image after it must be lazy. Real path: fact sheet, decide, render, every
WORKER_GATE on the page (G4 untouched).
S1: an uploaded logo and a generated icon: the icon is dropped from the build, loudly (log + evidence), so the real
GeneratedImagesExecutor / placement does not fail on an icon the page never shows.
N2: the customer's own logo or icon word is in the route's evidence."""
import os
import re
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import generated_images as G
from omni_prod import site_content as SC
from omni_prod.capabilities import CapabilityPlan
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import render as R
from omni_prod.skill_units.gate import WORKER_GATES
from omni_prod.skill_units.gate import check as gate_check

sys.path.insert(0, os.path.dirname(__file__))
import test_generated_images_in_page as GI  # noqa: E402
import test_library_brand_slot as B  # noqa: E402
from tests.test_m495_capability_executor import MemoryStore  # noqa: E402

HERO_SLOT = {'place': 'hero', 'source': 'generated', 'index': 2, 'marker': '148ai-asset://image/2',
             'alt': 'משרד עורכי דין', 'sha256': 'y', 'bytes': 10, 'why': 'the main picture'}
HERO_IMAGES = [mock.Mock(marker='148ai-asset://image/2', width=1280, height=720),
               mock.Mock(marker='148ai-asset://image/1', width=256, height=256)]


def imgs(html):
    return re.findall(r'<img\b[^>]*>', html)


class BrandImageAndHeroPassEveryGate(unittest.TestCase):
    CASES = {'uploaded_logo_and_hero': (B.PROMPT + '\n' + B.LOGO_LINE, [HERO_SLOT]),
             'generated_icon_and_hero': (B.with_request('אני רוצה לוגו למשרד.'), [B.ICON_SLOT[0], HERO_SLOT])}

    def test_logo_plus_hero_and_icon_plus_hero_pass_every_worker_gate(self):
        for name, (prompt, plan) in self.CASES.items():
            with self.subTest(name):
                sheet, html, _ = B.page(prompt, asset_plan=plan, images=HERO_IMAGES)
                tags = imgs(html)
                self.assertGreaterEqual(len(tags), 2, tags)
                self.assertIn('brand-logo', tags[0])                    # the brand image is the first <img>
                self.assertTrue(all('loading="lazy"' in t for t in tags[1:]), tags)   # every later one is lazy
                self.assertEqual(sum('fetchpriority="high"' in t for t in tags), 0, tags)
                failed = {g: gate_check(g, {R.PAGE: html}) for g in WORKER_GATES}
                self.assertEqual({g: v['failures'] for g, v in failed.items() if v['status'] != 'pass'}, {})
                self.assertEqual(gate_check('G4', {R.PAGE: html})['status'], 'pass')

    def test_the_uploaded_logo_is_decorative_the_name_is_beside_it(self):
        _, html, _ = B.page(B.PROMPT + '\n' + B.LOGO_LINE)
        self.assertRegex(B.header_of(html), r'<img class="brand-logo" src="148ai-asset://logo" alt="" aria-hidden="true" ')
        self.assertIn('<b>כהן ושות׳</b>', B.header_of(html))

    def test_a_generated_icon_keeps_its_alt_because_the_image_checker_requires_one(self):
        _, html, _ = B.page(B.with_request('אני רוצה לוגו למשרד.'), asset_plan=B.ICON_SLOT, images=HERO_IMAGES[1:])
        self.assertIn('alt="סמל המשרד"', B.header_of(html))


class AnUploadedLogoBeatsAGeneratedIcon(unittest.TestCase):
    def build(self, prompt):
        store = MemoryStore()
        req = GI.image_req(purpose='product icon')
        ev = GI.evidence_for(store, [(req.id, 'VERIFIED', [GI.png(8, 8)])])
        e = GI.engine()
        out = G.install(e, prompt=prompt, plan=CapabilityPlan((req,), ()), evidence=ev, store=store)
        return e, out

    def test_with_a_logo_the_icon_is_dropped_said_and_the_real_executor_passes(self):
        prompt = B.PROMPT + '\n' + B.LOGO_LINE
        with self.assertLogs(G._LOG, 'WARNING') as logs:
            e, out = self.build(prompt)
        self.assertTrue(any('GENERATED_ICON_DROPPED_UPLOADED_LOGO' in line for line in logs.output))
        dropped = e.core.generated_icons_dropped
        self.assertEqual(len(dropped), 1)
        self.assertIn('uploaded a logo', dropped[0]['why'])
        self.assertEqual(getattr(e.core, 'generated_images', []), [])
        self.assertEqual(out, prompt)
        _, html, _ = B.page(prompt)
        report = e.core.executor.execute(repository={R.PAGE: html}, spec=None)
        self.assertTrue(report.passed, report.failures)

    def test_without_a_logo_the_icon_stays_and_the_real_executor_wants_it_on_the_page(self):
        e, _ = self.build(B.with_request('אני רוצה לוגו למשרד.'))
        self.assertFalse(hasattr(e.core, 'generated_icons_dropped'))
        self.assertEqual(len(e.core.generated_images), 1)
        _, html, _ = B.page(B.PROMPT)
        self.assertEqual(G.placement({R.PAGE: html}, e.core.generated_images[0]), 'missing')
        self.assertFalse(e.core.executor.execute(repository={R.PAGE: html}, spec=None).passed)

    def test_the_worker_puts_the_drop_in_the_build_evidence(self):
        src = open(os.path.join(os.path.dirname(G.__file__), 'worker_tasks.py'), encoding='utf-8').read()
        self.assertRegex(src, r"evidence\['generated_icons_dropped'\] = dropped_icons")


class TheCustomersLogoWordIsInTheEvidence(unittest.TestCase):
    def test_every_logo_or_icon_word_the_customer_said_is_recorded(self):
        for word in ('mascot', 'favicon', 'branding', 'app icon', 'לוגו'):
            with self.subTest(word), mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
                prompt = B.with_request(f'אני רוצה {word} למשרד.')
                route = SC.decide(prompt, B.OWNER, year='2026')
                self.assertEqual(route.route, 'section_library', route.reason)
                core = SimpleNamespace(site_route=route, site_sheet=Fx.fact_sheet(prompt), site_report={})
                out = SC.report(SimpleNamespace(core=core))
                self.assertEqual(out['brand_request'], {'words': [word.lower()], 'header_image': None})


if __name__ == '__main__':
    unittest.main()
