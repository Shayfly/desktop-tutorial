"""Platform icons are placed by the platform and checked in the page (the owner, 2026-11-30).

Before: badge_icons told the code generator "inline the official glyph from Simple Icons, aria-label=<platform>", and
nothing checked that the model obeyed. Now the glyph is the vendored, hashed file of the pinned simple-icons package,
placed into the generated page by a repository transform, and an executor check fails the round when a link of a
requested platform has no aria-label or no glyph. The files are real (the vendored SVGs and the manifest are read as
they are); the only stand-in is the executor the check wraps (what the build's own gates return)."""
import hashlib
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from omni_prod import badge_icons as B
from omni_prod import platform_icons as P
from omni_prod.autonomous_core import ExecutionReport

WA = {'platform': 'whatsapp', 'name': 'WhatsApp', 'source': 'simple-icons'}
FB = {'platform': 'facebook', 'name': 'Facebook', 'source': 'simple-icons'}
LI = {'platform': 'linkedin', 'name': 'LinkedIn', 'source': 'simple-icons'}
PAGE = ('<html dir="rtl"><body><a href="https://wa.me/972501234567" class="btn"><img src="148ai-asset://image/2" alt="x"> '
        'וואטסאפ</a><a href="https://example.com/about">about</a><a href="https://www.facebook.com/shop">fb</a></body></html>')


class TheVendoredFiles(unittest.TestCase):
    def test_every_file_is_the_one_the_manifest_recorded_and_the_package_is_pinned(self):
        m = P.manifest()
        self.assertEqual(m['package']['name'], 'simple-icons')
        self.assertRegex(m['package']['version'], r'^\d+\.\d+\.\d+$')          # an exact version, never a range
        self.assertTrue(m['package']['integrity'].startswith('sha512-'))
        self.assertEqual(len(m['package']['tarball_sha256']), 64)
        for slug, entry in m['icons'].items():
            raw = (P.DIR / entry['file']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), entry['sha256'], slug)
            self.assertIn(b'<path d="', raw)
        self.assertIn('CC0 1.0 Universal', (P.DIR / 'LICENSE.md').read_text(encoding='utf-8'))
        self.assertIn('Brand Guidelines', (P.DIR / 'DISCLAIMER.md').read_text(encoding='utf-8'))

    def test_the_manifest_is_in_the_style_of_the_rights_sources(self):
        m = P.manifest()
        for key in ('right', 'basis', 'read_on', 'legal_review'):
            self.assertTrue(m[key], key)
        self.assertIn("the platforms' own trademarks", m['right'])
        self.assertIn('LinkedIn is NOT vendored', m['legal_review'])

    def test_every_platform_the_customer_can_ask_for_is_either_vendored_or_said_not_to_be(self):
        m = P.manifest()
        for slug, _name, _aliases in B.PLATFORMS:
            self.assertIn(slug, m['hosts'], slug)
            self.assertTrue(slug in m['icons'] or slug in m['not_vendored'], slug)
        self.assertEqual(set(m['not_vendored']), {'linkedin'})
        self.assertEqual(len(m['icons']), 9)

    def test_a_file_that_differs_from_its_hash_is_refused_loudly(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            for f in P.DIR.iterdir():
                shutil.copy(f, tmp / f.name)
            (tmp / 'whatsapp.svg').write_text('<svg role="img" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">'
                                              '<title>WhatsApp</title><path d="M0 0h24v24H0z"/></svg>', encoding='utf-8')
            real_dir, real_cache = P.DIR, P._MANIFEST
            P.DIR, P._MANIFEST = tmp, None
            try:
                with self.assertRaisesRegex(P.GlyphError, 'whatsapp.svg is not the file the manifest recorded'):
                    P.manifest()
            finally:
                P.DIR, P._MANIFEST = real_dir, real_cache
        finally:
            shutil.rmtree(tmp)

    def test_the_glyph_is_the_vendored_path_and_decorative(self):
        svg = P.glyph('whatsapp')
        raw = (P.DIR / 'whatsapp.svg').read_text(encoding='utf-8')
        self.assertIn(re.search(r'<path d="[^"]+"/>', raw).group(0), svg)
        for attr in ('aria-hidden="true"', 'focusable="false"', 'data-148ai-icon="whatsapp"', 'fill="currentColor"'):
            self.assertIn(attr, svg)
        self.assertNotIn('<title>', svg)
        with self.assertRaises(P.GlyphError):
            P.glyph('linkedin')


class ThePlacement(unittest.TestCase):
    def place(self, repo, platforms=(WA,)):
        return P.rewrite(repo, list(platforms))

    def test_the_link_gets_the_official_glyph_in_place_of_the_models_picture_and_its_aria_label(self):
        out, done = self.place({'index.html': PAGE})
        html = out['index.html']
        self.assertEqual(len(done), 1)
        self.assertRegex(done[0], r'^index\.html:1 whatsapp aria-label\+glyph$')
        link = re.search(r'<a href="https://wa\.me[^>]*>.*?</a>', html, re.S).group(0)
        self.assertIn('aria-label="WhatsApp"', link)
        self.assertIn(P.glyph('whatsapp'), link)
        self.assertNotIn('<img', link)                               # the model's picture is replaced, not kept
        self.assertIn('וואטסאפ', link)                               # the visible label stays
        self.assertIn('https://example.com/about">about</a>', html)    # other links are untouched
        self.assertIn('https://www.facebook.com/shop">fb</a>', html)   # a platform nobody asked for is untouched

    def test_a_second_pass_changes_nothing_and_an_existing_aria_label_is_kept(self):
        out, _ = self.place({'index.html': PAGE})
        again, done = self.place(out)
        self.assertEqual((again, done), (out, []))
        kept, _ = self.place({'a.html': '<a href="https://wa.me/1" aria-label="דברו איתנו בוואטסאפ">x</a>'})
        self.assertIn('aria-label="דברו איתנו בוואטסאפ"', kept['a.html'])
        self.assertEqual(kept['a.html'].count('aria-label'), 1)

    def test_an_empty_aria_label_is_filled(self):
        out, _ = self.place({'a.html': '<a href="https://wa.me/1" aria-label="">x</a>'})
        self.assertEqual(out['a.html'].count('aria-label'), 1)
        self.assertIn('aria-label="WhatsApp"', out['a.html'])

    def test_the_link_is_known_by_its_address_in_every_form_or_by_the_name_the_model_gave_it(self):
        for href in ('https://wa.me/972501234567?text=hi', 'https://api.whatsapp.com/send?phone=1', 'whatsapp://send?phone=1',
                     '//wa.me/1', 'https://chat.whatsapp.com/abc'):
            with self.subTest(href=href):
                out, done = self.place({'a.html': f'<a href="{href}">x</a>'})
                self.assertEqual(len(done), 1)
        named, done = self.place({'a.html': '<a href="tel:+1" aria-label="whatsapp">x</a>'})
        self.assertEqual(len(done), 1)
        for other in ('https://notwa.me/1', 'https://example.com/wa.me', 'https://example.com/?u=wa.me'):
            with self.subTest(other=other):
                self.assertEqual(self.place({'a.html': f'<a href="{other}">x</a>'})[1], [])

    def test_each_platform_has_its_own_glyph_and_the_google_maps_and_x_hosts_are_read(self):
        platforms = [dict(platform=s, name=s) for s in ('x', 'googlemaps', 'telegram', 'waze')]
        repo = {'a.html': ('<a href="https://twitter.com/z">t</a><a href="https://www.google.com/maps/place/x">m</a>'
                           '<a href="https://t.me/z">g</a><a href="https://waze.com/ul?q=1">w</a>')}
        out, done = P.rewrite(repo, platforms)
        self.assertEqual(len(done), 4)
        for slug in ('x', 'googlemaps', 'telegram', 'waze'):
            self.assertIn(f'data-148ai-icon="{slug}"', out['a.html'])
        self.assertEqual(len({P.glyph(s) for s in ('x', 'googlemaps', 'telegram', 'waze')}), 4)

    def test_linkedin_has_no_glyph_only_the_accessible_name(self):
        out, done = self.place({'a.html': '<a href="https://www.linkedin.com/company/x">LinkedIn</a>'}, (LI,))
        self.assertIn('aria-label="LinkedIn"', out['a.html'])
        self.assertNotIn('<svg', out['a.html'])
        self.assertEqual(done[0].split()[-1], 'aria-label')

    def test_only_html_pages_outside_tests_are_touched(self):
        repo = {'app.js': 'el.innerHTML = \'<a href="https://wa.me/1">x</a>\'', 'tests/page.html': '<a href="https://wa.me/1">x</a>',
                'data.bin': b'\x00'}
        self.assertEqual(self.place(repo), (repo, []))


class TheDomCheck(unittest.TestCase):
    def test_a_placed_page_passes_and_says_what_it_found(self):
        out, _ = P.rewrite({'index.html': PAGE}, [WA])
        rows, problems = P.check(out, [WA])
        self.assertEqual(problems, [])
        (row,) = rows
        self.assertEqual((row['platform'], row['status'], row['links']), ('whatsapp', 'OK', 1))
        self.assertRegex(row['glyph'], r'^simple-icons \d+\.\d+\.\d+ sha256 [0-9a-f]{12}$')

    def test_a_link_without_its_glyph_or_its_aria_label_is_a_problem_with_its_line(self):
        rows, problems = P.check({'index.html': PAGE}, [WA])
        self.assertEqual(rows[0]['status'], 'FAILED')
        self.assertEqual(problems, ['the WhatsApp link at index.html:1 has no aria-label and no platform glyph'])
        rows, problems = P.check({'a.html': '<a href="https://wa.me/1">x</a>'}, [WA])
        self.assertIn('no aria-label', problems[0])
        drawn = '<a href="https://wa.me/1" aria-label="WhatsApp"><svg viewBox="0 0 1 1"><path d="M0 0"/></svg></a>'
        self.assertEqual(P.check({'a.html': drawn}, [WA])[1], ['the WhatsApp link at a.html:1 has no platform glyph'])

    def test_a_platform_with_no_link_is_said_not_invented(self):
        rows, problems = P.check({'index.html': '<a href="https://example.com">x</a>'}, [WA])
        self.assertEqual(problems, [])
        self.assertEqual((rows[0]['status'], rows[0]['links']), ('NO_LINK', 0))
        self.assertIn('no link', rows[0]['reason'])

    def test_linkedin_needs_only_its_name(self):
        rows, problems = P.check({'a.html': '<a href="https://linkedin.com/in/x" aria-label="LinkedIn">in</a>'}, [LI])
        self.assertEqual((problems, rows[0]['status'], rows[0]['glyph']), ([], 'OK', 'not_vendored'))
        self.assertEqual(len(P.check({'a.html': '<a href="https://linkedin.com/in/x">in</a>'}, [LI])[1]), 1)

    def test_a_second_link_that_lacks_the_glyph_fails_the_platform(self):
        placed, _ = P.rewrite({'a.html': '<a href="https://wa.me/1">x</a>'}, [WA])
        page = placed['a.html'] + '<a href="https://wa.me/2" aria-label="WhatsApp">y</a>'
        rows, problems = P.check({'a.html': page}, [WA])
        self.assertEqual((rows[0]['status'], rows[0]['links'], len(problems)), ('FAILED', 2, 1))


class Inner:
    def __init__(self, ok=True):
        self.ok = ok
        self.seen = []

    def execute(self, *, repository, spec):
        self.seen.append(repository)
        return ExecutionReport(self.ok, () if self.ok else ('inner failed',), 'log')


class TheBuildRound(unittest.TestCase):
    def test_the_transform_places_the_glyph_and_the_executor_passes_the_round(self):
        engine = SimpleNamespace(core=SimpleNamespace(executor=Inner(), repository_transform=lambda repo: dict(repo)))
        state = P.install(engine, [WA])
        repo = engine.core.repository_transform({'index.html': PAGE})
        report = engine.core.executor.execute(repository=repo, spec=None)
        self.assertTrue(report.passed)
        self.assertEqual(engine.core.platform_icon_links[0]['status'], 'OK')
        self.assertEqual(len(engine.core.platform_icon_placed), 1)
        self.assertIs(state.rows, engine.core.platform_icon_links)

    def test_a_page_the_transform_could_not_reach_fails_the_round_with_the_fix(self):
        engine = SimpleNamespace(core=SimpleNamespace(executor=Inner(), repository_transform=None))
        P.install(engine, [WA])
        report = engine.core.executor.execute(repository={'index.html': PAGE}, spec=None)     # the transform did not run
        self.assertFalse(report.passed)
        (failure,) = report.failures
        self.assertEqual(failure.acceptance_id, P.ACCEPTANCE_ID)
        self.assertIn('the WhatsApp link at index.html:1', failure.message)
        self.assertIn('Do not draw or generate the icon', failure.message)

    def test_the_inner_failures_stay_and_nothing_is_installed_without_a_platform_icon(self):
        engine = SimpleNamespace(core=SimpleNamespace(executor=Inner(ok=False), repository_transform=None))
        self.assertIsNotNone(P.install(engine, [WA]))
        report = engine.core.executor.execute(repository={'a.html': '<a href="https://wa.me/1">x</a>'}, spec=None)
        self.assertEqual(report.failures[0], 'inner failed')
        self.assertEqual(len(report.failures), 2)
        plain = SimpleNamespace(core=SimpleNamespace(executor=Inner(), repository_transform=None))
        self.assertIsNone(P.install(plain, []))
        self.assertIsInstance(plain.core.executor, Inner)

    def test_a_missing_link_warns_in_the_log(self):
        engine = SimpleNamespace(core=SimpleNamespace(executor=Inner(), repository_transform=None))
        P.install(engine, [WA])
        with self.assertLogs('omni_prod.platform_icons', level='WARNING') as logs:
            engine.core.executor.execute(repository={'a.html': '<p>none</p>'}, spec=None)
        self.assertTrue(any('PLATFORM_ICON_NO_LINK' in line for line in logs.output))

    def test_the_prompt_tells_the_model_the_platform_places_the_glyph(self):
        prompt, _, _, platforms = B.install('אייקון וואטסאפ ליד הטלפון')
        self.assertIn('puts the official glyph inside each such link', prompt)
        self.assertEqual([p['platform'] for p in platforms], ['whatsapp'])


class OnTheWorkerPath(unittest.TestCase):
    def test_the_worker_installs_the_placement_and_keeps_what_the_check_found_in_the_evidence(self):
        from unittest.mock import MagicMock
        from omni_prod import worker_tasks
        from omni_prod.product_architect import ProductArchitect
        from tests.test_icons_are_not_images import CAFE
        from tests.test_m495_worker_capabilities import FakeJobs, passing_engine, platform_for
        request = f'{CAFE} אייקון וואטסאפ ליד הטלפון'
        plan = ProductArchitect().compile(request, project_id='prj_wp', contract_version=1).capability_plan
        engine = passing_engine()
        gateway = SimpleNamespace(state=SimpleNamespace(external_spend_usd=0, external_calls=0), events=[],
                                  bind_budget=lambda ceiling: {'effective_budget_usd': str(ceiling)})
        stage = SimpleNamespace(executor=SimpleNamespace(artifact_store=None), prepare=lambda **kw: {'requirements': []},
                                finalize_native=lambda **kw: {'required_ready': True, 'status': 'VERIFIED', 'requirements': []})
        jobs = FakeJobs(plan)
        jobs.request['prompt'] = request
        workspace = MagicMock()
        workspace.commit.return_value = SimpleNamespace(id='v1', artifact_key='a.zip')
        worker_tasks._run_live_build_job(
            'b1', jobs=jobs, platform=platform_for(plan), workspace=workspace, components_factory=lambda: (engine, gateway),
            quality_fn=lambda **kw: SimpleNamespace(passed=True, score=100, minimum_score=80, blockers=(), to_dict=lambda: {}),
            security_fn=lambda repo: SimpleNamespace(passed=True, findings=(), to_dict=lambda: {}), capability_stage=stage)
        layer, chain = engine.executor, []
        while layer is not None and len(chain) < 40:       # other installs wrap the executor after this one
            chain.append(type(layer))
            layer = getattr(layer, '_inner', None)
        self.assertIn(P.PlatformIconsExecutor, chain)
        placed = engine.repository_transform({'index.html': '<a href="https://wa.me/972501234567">x</a>'})
        self.assertIn('data-148ai-icon="whatsapp"', placed['index.html'])
        caps = jobs.transitions[-1]['evidence_json']['capabilities']
        self.assertEqual([r['platform'] for r in caps['platform_icons']], ['whatsapp'])
        self.assertIn('platform_icon_links', caps)
        self.assertIn('platform_icon_placed', caps)


if __name__ == '__main__':
    unittest.main()
