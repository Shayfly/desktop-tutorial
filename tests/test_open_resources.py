"""The open resources of the section library (the owner, 2026-11-30: "כן, אין בעיה עם הסט הזה, אתה מחבר את הכל").

Lucide icons, GSAP + ScrollTrigger, Leaflet + OpenStreetMap, Radix Colors, the Hebrew Google Fonts, the four image
placements. Proved on the real path: the library's own page() on the owner's law-firm content (demo_law_firm), the content
route's own render and repository (site_content.render) with the repository's fixed server and tests run for real, and the
blocking gates on the rendered files -- G3 (accessibility), G4 (performance), G5 (rights) and the G-APPLE static check.
Every vendored file is read byte for byte against vendor/manifest.json; licences are read against rights_sources.json.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from omni_prod import rights_sources as RS
from omni_prod import vertical_palettes as VP
from omni_prod.g_apple import contract as C
from omni_prod.g_apple import static
from omni_prod.section_library import DIRECTIONS, PLACEMENTS
from omni_prod.section_library import demo_law_firm as D
from omni_prod.section_library import open_resources as OR
from omni_prod.section_library import page, placement_for
from omni_prod.site_content import legal as LEGAL
from omni_prod.site_content import render as R
from omni_prod.skill_units import gate as G
from tests.test_site_content_render import fixed_repository, render, run_fixed_tests

ROOT = Path(__file__).resolve().parent.parent
CUT = 45_000


def content(**extra) -> dict:
    """The owner's law-firm page with pictures (relative files, as a built site holds them), a gallery and a map."""
    c = copy.deepcopy(D.CONTENT)
    c['hero']['image'] = {'src': 'img/p0.jpg', 'alt': 'חלל המשרד', 'width': 1600, 'height': 900}
    c['about']['image'] = {'src': 'img/p1.jpg', 'alt': 'חדר הישיבות', 'width': 600, 'height': 600}
    c['about'].pop('facts')
    c['gallery'] = {'title': 'מהעבודה שלנו', 'images': [{'src': f'img/p{i}.jpg', 'alt': f'עבודה {i}', 'caption': f'פרויקט {i}'}
                                                       for i in range(2, 6)]}
    c['nav'].insert(1, ('gallery', 'גלריה'))
    c.update(extra)
    return c


def render_page(**extra) -> tuple[str, dict, list]:
    contract = C.build(D.BRIEF_DESIGN)
    html, skipped = page(content(**extra), contract)
    return html, contract, skipped


def files_of(html: str) -> dict:
    return {'app.py': R.APP_PY, 'public/index.html': html, **OR.site_files(html)}


class TheVendoredFiles(unittest.TestCase):
    def test_every_file_is_the_one_the_manifest_lists_and_nothing_else_is_there(self):
        OR.check()
        self.assertEqual(set(OR.FILES), {'gsap.min.js', 'ScrollTrigger.min.js', 'leaflet.js', 'leaflet.css', 'motion.js', 'map.js', 'menu.js', 'menu.css'})
        for name, entry in OR.FILES.items():
            self.assertEqual(hashlib.sha256((OR.VENDOR / name).read_bytes()).hexdigest(), entry['sha256'], name)

    def test_a_vendored_file_changed_by_one_byte_is_never_written_to_a_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(OR.VENDOR, Path(tmp) / 'vendor')
            target = Path(tmp) / 'vendor' / 'gsap.min.js'
            target.write_bytes(target.read_bytes() + b' ')
            with mock.patch.object(OR, 'VENDOR', Path(tmp) / 'vendor'):
                with self.assertRaises(OR.OpenResourceError):
                    OR.read('gsap.min.js')
                with self.assertRaises(OR.OpenResourceError):
                    OR.script_tags(OR.MOTION)

    def test_an_unknown_resource_raises(self):
        with self.assertRaises(OR.OpenResourceError):
            OR.read('jquery.min.js')
        with self.assertRaises(OR.OpenResourceError):
            OR.script_tags(('leaflet.css',))

    def test_the_third_party_notices_are_kept_as_shipped(self):
        # GSAP's licence restriction 3: do not remove or alter the notices
        self.assertIn('Subject to the terms at https://gsap.com/standard-license', OR.read('gsap.min.js')[:600])
        self.assertIn('Subject to the terms at https://gsap.com/standard-license', OR.read('ScrollTrigger.min.js')[:600])
        self.assertIn('Leaflet 1.9.4', OR.read('leaflet.js')[:200])


class TheLicences(unittest.TestCase):
    LIBS = RS.load()['libraries']

    def test_each_library_states_its_licence_basis_and_date_and_matches_what_is_vendored(self):
        self.assertEqual(set(self.LIBS), {'gsap', 'leaflet', 'lucide', 'radix_colors', 'google_fonts_hebrew'})
        for lid, lib in self.LIBS.items():
            for key in RS.LIBRARY_KEYS:
                self.assertIn(key, lib, (lid, key))
            self.assertRegex(lib['read_on'], r'^2026-11-30$')
        for name, entry in OR.FILES.items():
            if entry.get('package'):
                lib = self.LIBS[entry['package']]
                self.assertEqual(lib['version'], entry['version'], name)
                self.assertIn(name, lib['files'])

    def test_the_licence_texts_are_beside_the_files_and_say_what_the_registry_says(self):
        expect = {'LICENSE.gsap.txt': 'Standard "No Charge" GSAP License', 'LICENSE.leaflet.txt': 'BSD 2-Clause License',
                  'LICENSE.lucide.txt': 'ISC License', 'LICENSE.radix-colors.txt': 'MIT License'}
        for name, phrase in expect.items():
            self.assertIn(phrase, (OR.VENDOR / name).read_text(encoding='utf-8'), name)
        self.assertEqual({lid: self.LIBS[lid]['licence'] for lid in ('leaflet', 'lucide', 'radix_colors')},
                         {'leaflet': 'BSD-2-Clause', 'lucide': 'ISC', 'radix_colors': 'MIT'})
        self.assertIn('Standard "No Charge"', self.LIBS['gsap']['licence'])
        self.assertIn('OFL', self.LIBS['google_fonts_hebrew']['licence'])

    def test_a_library_without_its_basis_is_refused(self):
        data = copy.deepcopy(RS.load())
        data['libraries']['gsap']['basis'] = ''
        with self.assertRaises(RS.RightsSourceError):
            RS.check(data)

    def test_the_osm_source_names_the_policy_it_rests_on(self):
        entry = RS.load()['sources']['openstreetmap_tiles']
        self.assertEqual(entry['match'], {'hosts': ['tile.openstreetmap.org']})
        for needle in ('ODbL', 'tile usage policy', 'Referer'):
            self.assertIn(needle, entry['right'] + entry['basis'])

    def test_a_vendored_library_is_known_as_a_whole_and_only_byte_for_byte(self):
        leaflet = OR.read('leaflet.js')
        self.assertEqual(RS.vendored_file(leaflet), 'leaflet.js')
        self.assertEqual(RS.unknown(leaflet, 'image', 'public/assets/leaflet.js'), [])
        self.assertIsNone(RS.vendored_file(leaflet + ' '))
        self.assertTrue(RS.unknown(leaflet + ' ', 'image', 'public/assets/leaflet.js'))     # its embedded GIF is unknown again
        self.assertIsNone(RS.vendored_file(OR.read('map.js')))                               # 148AI's own files are judged


class ThePageAndItsGates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.by = {p: render_page(placement=p, motion='scroll', map={'lat': 32.0853, 'lng': 34.7818}) for p in PLACEMENTS}

    def test_every_placement_page_passes_the_blocking_gates_and_the_static_check_with_its_files(self):
        for p, (html, contract, _) in self.by.items():
            with self.subTest(placement=p):
                repo = {k: v for k, v in files_of(html).items() if k.endswith(('.html', '.js', '.css', '.py'))}
                for gate in ('G3', 'G4', 'G5'):
                    self.assertEqual(G.check(gate, repo), {**G.check(gate, repo), 'status': 'pass'}, (gate, G.check(gate, repo)))
                self.assertEqual(static.check(html, contract), [])
                self.assertLess(len(html), CUT)

    def test_each_placement_sits_as_named(self):
        html = {p: v[0] for p, v in self.by.items()}
        self.assertIn('hero hero--full"', html['full'])
        self.assertNotIn('hero-bg--fixed', html['full'])
        self.assertIn('data-parallax', html['full'])
        self.assertIn('hero hero--full hero--fixed', html['fixed'])
        self.assertIn('hero-bg hero-bg--fixed', html['fixed'])
        self.assertNotIn('data-parallax', html['fixed'])
        self.assertIn('gallery gallery--rows', html['split'])
        self.assertIn('gallery gallery--thumbs', html['grid'])
        self.assertIn('data-placement=split', html['split'])
        for p in ('split', 'grid'):
            self.assertNotIn('hero--full', html[p])
        self.assertIn('panel--photo', html['split'])               # the standard hero keeps its photo panel
        for p, h in html.items():
            self.assertIn(f'data-placement={p} ', h)

    def test_a_page_without_the_keys_is_what_it_was(self):
        html, _ = page(D.CONTENT, C.build(D.BRIEF_DESIGN))
        for needle in ('data-placement', 'data-reveal', 'assets/gsap', 'assets/Scroll', 'assets/motion.js', 'assets/map.js', 'map-load', 'hero--full'):
            self.assertNotIn(needle, html)
        self.assertEqual(re.findall(r'<script\b[^>]*\bsrc="[^"]*"[^>]*>', html), ['<script src="assets/menu.js" defer>'])   # the menu's drawer only
        self.assertEqual(re.findall(r'<link rel="stylesheet" href="assets/[^"]*">', html), ['<link rel="stylesheet" href="assets/menu.css">'])
        rest = html.replace('<script src="assets/menu.js" defer>', '').replace('<link rel="stylesheet" href="assets/menu.css">', '')
        self.assertNotIn('assets/', rest)                          # nothing else of assets/ in any tag or attribute (an img, a data-assets)

    def test_a_placement_that_needs_a_picture_says_so_when_the_page_has_none(self):
        c = copy.deepcopy(D.CONTENT)
        html, skipped = page(dict(c, placement='fixed'), C.build(D.BRIEF_DESIGN))
        self.assertIn('placement:fixed needs a hero picture; the page keeps its standard hero', skipped)
        self.assertNotIn('hero--full', html)
        _, skipped = page(dict(c, placement='grid'), C.build(D.BRIEF_DESIGN))
        self.assertIn('placement:grid has no gallery on this page', skipped)

    def test_unknown_values_raise(self):
        for bad in ({'placement': 'carousel'}, {'motion': 'wild'}, {'map': {'lat': 91, 'lng': 0}},
                    {'map': {'lat': 1, 'lng': 2, 'zoom': 40}}, {'map': {'lat': 1, 'lng': 2, 'tiles': 'x'}},
                    {'map': {'lat': True, 'lng': 2}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                page(dict(D.CONTENT, **bad), C.build(D.BRIEF_DESIGN))

    def test_every_script_is_deferred_and_same_origin_and_the_page_loads_no_cdn(self):
        html = self.by['full'][0]
        tags = re.findall(r'<script\b[^>]*\bsrc="[^"]*"[^>]*>', html)
        self.assertEqual(tags, ['<script src="assets/menu.js" defer>', '<script src="assets/gsap.min.js" defer>', '<script src="assets/ScrollTrigger.min.js" defer>',
                                '<script src="assets/motion.js" defer>', '<script src="assets/map.js" defer>'])
        hosts = set(re.findall(r'(?:src|href)="https?://([^/"]+)', html))
        self.assertLessEqual(hosts, {'fonts.googleapis.com', 'fonts.gstatic.com', 'www.openstreetmap.org', 'waze.com',
                                     'www.google.com', 'wa.me'})
        self.assertNotIn('cdn.', html)
        self.assertNotIn('unpkg', html)

    def test_icons_are_aria_hidden_and_always_have_a_visible_label(self):
        html = self.by['full'][0]
        svgs = re.findall(r'<svg\b[^>]*>', html)
        self.assertTrue(svgs)
        self.assertTrue(all('aria-hidden="true"' in s and 'focusable="false"' in s for s in svgs))
        # the contact rows: the Lucide icon, then the label as text
        self.assertRegex(html, r'<dt><svg[^>]*aria-hidden="true"[^>]*>.*?</svg><span>טלפון</span></dt>')
        self.assertRegex(html, r'<dt><svg[^>]*>.*?</svg><span>כתובת</span></dt>')
        self.assertRegex(html, r'<dt><svg[^>]*>.*?</svg><span>שעות פעילות</span></dt>')
        # the header's icon buttons keep their accessible names
        self.assertIn('<summary aria-label="ניווט באתר">', html)

    def test_the_map_asks_before_it_loads_and_shows_its_attribution_before_and_after(self):
        html = self.by['full'][0]
        self.assertIn('<button class="btn btn-secondary map-load" type="button" hidden>', html)   # JavaScript shows it
        self.assertIn('<div class="map-canvas" role="region" aria-label="מפה: כהן ושות׳" hidden></div>', html)
        self.assertIn('המפה: © תורמי OpenStreetMap, ברישיון ODbL', html)
        self.assertIn('https://www.openstreetmap.org/copyright', html)
        self.assertIn('https://www.openstreetmap.org/?mlat=32.0853&amp;mlon=34.7818#map=16/32.0853/34.7818', html)
        self.assertNotIn('leaflet', html.split('</style>', 1)[1].replace('assets/map.js', ''))     # Leaflet is not named in the page
        self.assertEqual(sorted(OR.site_files(html)), sorted('public/assets/' + n for n in OR.MENU_CSS + OR.MENU + OR.MOTION + OR.MAP + OR.MAP_LAZY))

    def test_the_osm_tile_policy_is_followed(self):
        html = self.by['full'][0]
        mapjs = OR.read('map.js')
        self.assertIn('"https://tile.openstreetmap.org/{z}/{x}/{y}.png"', mapjs)             # exactly the policy's URL
        self.assertEqual(len(re.findall(r'tileLayer\(', mapjs)), 1)                          # one layer, no prefetch
        self.assertIn('OpenStreetMap</a>', mapjs)                                            # Leaflet's attribution control
        self.assertNotRegex(html.lower(), r'referrer')                                       # no restrictive Referrer-Policy
        self.assertNotRegex(html.lower(), r'no-cache')
        self.assertNotIn('tile.openstreetmap.org', html)                                     # the page itself names no tile host
        self.assertGreater(mapjs.index('tile.openstreetmap.org/{z}', mapjs.index('addEventListener("click"')), 0)   # only inside the click
        self.assertNotIn('leaflet.js', mapjs[mapjs.index('(function'):mapjs.index('addEventListener("click"')])

    def test_without_a_map_or_motion_the_page_ships_neither(self):
        html, _, _ = render_page(placement='split')
        self.assertEqual(sorted(OR.site_files(html)), ['public/assets/menu.css', 'public/assets/menu.js'])          # the menu's drawer is the one file every page has
        self.assertEqual(re.findall(r'<script src="[^"]*"', html), ['<script src="assets/menu.js"'])

    def test_a_map_without_a_contact_section_is_said_not_dropped_silently(self):
        c = content(map={'lat': 1.0, 'lng': 2.0}, placement='split')
        c.pop('contact')
        html, skipped = page(c, C.build(D.BRIEF_DESIGN), order=['services', 'about'])
        self.assertIn('map:the page has no contact section to hold it', skipped)
        self.assertNotIn('map.js', html)

    def test_the_legal_page_discloses_the_map_request_only_when_there_is_a_map(self):
        from omni_prod.domain_registry import domain_by_slug
        domain = domain_by_slug('restaurant')
        text = lambda html: json.dumps(LEGAL.document(domain, {'name': 'כהן ושות׳'}, html), ensure_ascii=False)
        self.assertIn('OpenStreetMap, וכתובת הרשת', text(self.by['full'][0]))
        self.assertNotIn('OpenStreetMap, וכתובת הרשת', text(render_page(placement='split')[0]))


class TheMotion(unittest.TestCase):
    JS = OR.read('motion.js')

    def test_reduced_motion_is_checked_before_anything_is_registered_or_hidden(self):
        self.assertLess(self.JS.index('prefers-reduced-motion: reduce'), self.JS.index('registerPlugin'))
        self.assertLess(self.JS.index('prefers-reduced-motion: reduce'), self.JS.index('autoAlpha'))

    def test_nothing_is_hidden_before_the_first_scroll(self):
        self.assertIn('{ passive: true, once: true }', self.JS)
        self.assertLess(self.JS.index('function arm'), self.JS.index('autoAlpha'))
        self.assertIn('getBoundingClientRect().top < window.innerHeight', self.JS)          # what is on screen is left alone

    def test_the_css_stills_the_fixed_picture_for_reduced_motion(self):
        css = (ROOT / 'omni_prod' / 'section_library' / 'library.css').read_text(encoding='utf-8')
        block = re.search(r'@media \(prefers-reduced-motion: reduce\) \{\s*\.hero-bg--fixed img \{([^}]*)\}', css)
        self.assertIsNotNone(block)
        self.assertIn('position: absolute', block.group(1))

    def test_only_the_sections_after_the_hero_fade_in(self):
        html = render_page(motion='scroll')[0]
        self.assertEqual(html.count('<section data-reveal class="section'), len(re.findall(r'<section class="section|<section data-reveal class="section', html)))
        self.assertNotIn('data-reveal class="hero', html)


class ThePlacementWords(unittest.TestCase):
    def test_every_palette_has_a_default_the_library_has(self):
        self.assertEqual(set(PLACEMENTS), {'full', 'fixed', 'split', 'grid'})
        for name, entry in DIRECTIONS['palettes'].items():
            self.assertIn(entry['placement'], PLACEMENTS, name)
        self.assertEqual({e['placement'] for e in DIRECTIONS['palettes'].values()}, set(PLACEMENTS))   # each is somebody's default

    def test_the_customers_words_win_and_the_earliest_mention_wins_between_two(self):
        entry = DIRECTIONS['palettes']['counsel']
        self.assertEqual(placement_for(entry, None), 'split')
        self.assertEqual(placement_for(entry, 'אני רוצה תמונת רקע קבועה בעמוד'), 'fixed')
        self.assertEqual(placement_for(entry, 'Please use a Parallax look'), 'fixed')
        self.assertEqual(placement_for(entry, 'גלריית תמונות קטנות לקטלוג'), 'grid')
        self.assertEqual(placement_for(entry, 'תמונה ברוחב מלא ואחר כך תמונות קטנות'), 'full')
        self.assertEqual(placement_for(entry, 'תמונות קטנות, ואולי תמונה ברוחב מלא'), 'grid')

    def test_a_palette_with_a_placement_the_library_lacks_raises(self):
        with self.assertRaises(ValueError):
            placement_for({'placement': 'masonry'}, 'שלום')
        with self.assertRaises(ValueError):
            placement_for({}, 'שלום')


class TheRoute(unittest.TestCase):
    def test_the_route_render_carries_the_placement_and_the_motion_and_ships_the_files_its_page_names(self):
        from tests.test_site_content_render import FIXTURE, ORDER, PROMPT, TITLES, Fx, contract
        c = contract()
        html, _ = R.render(FIXTURE['scripted_content'], Fx.fact_sheet(PROMPT), c, expect_fp=c['fingerprint'],
                           direction='formal', year='2026', outline_titles=TITLES, order=ORDER, windows=(), placement='split')
        self.assertIn('data-placement=split', html)
        self.assertIn('<script src="assets/motion.js" defer>', html)
        files = fixed_repository(html)
        for name in OR.MOTION:
            self.assertEqual(files['public/assets/' + name], OR.read(name))
        self.assertNotIn('public/assets/leaflet.js', files)                      # no map: no Leaflet in the repository
        with self.assertRaises(R.SiteRenderDefect):                              # a placement the library lacks is a platform defect
            R.render(FIXTURE['scripted_content'], Fx.fact_sheet(PROMPT), c, expect_fp=c['fingerprint'], direction='formal',
                     year='2026', outline_titles=TITLES, order=ORDER, windows=(), placement='masonry')

    def test_the_repository_server_serves_the_listed_assets_and_nothing_else(self):
        html2 = render_page(motion='scroll', map={'lat': 1.0, 'lng': 2.0})[0]
        files = {**fixed_repository(), **files_of(html2)}
        with tempfile.TemporaryDirectory() as tmp:
            for path, text in files.items():
                t = Path(tmp) / path
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_text(text, encoding='utf-8')
            import importlib.util
            spec = importlib.util.spec_from_file_location('site_app', Path(tmp) / 'app.py')
            app = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(app)
            server = app.make_server(0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{server.server_address[1]}'
            try:
                for name in OR.FILES:
                    with urllib.request.urlopen(f'{base}/assets/{name}', timeout=10) as r:
                        self.assertEqual(r.status, 200)
                        self.assertEqual(r.read().decode('utf-8'), OR.read(name))
                        self.assertIn('css' if name.endswith('.css') else 'javascript', r.headers['Content-Type'])
                for bad in ('/assets/app.py', '/assets/../app.py', '/assets/%2e%2e/app.py', '/assets/', '/assets/jquery.js',
                            '/public/assets/motion.js'):
                    with self.assertRaises(urllib.error.HTTPError, msg=bad) as caught:
                        urllib.request.urlopen(base + bad, timeout=10)
                    self.assertEqual(caught.exception.code, 404, bad)
                req = urllib.request.Request(base + '/assets/motion.js', data=b'x', method='POST')
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(req, timeout=10)
                self.assertEqual(caught.exception.code, 405)
            finally:
                server.shutdown()
                server.server_close()

    def test_the_fixed_tests_of_the_repository_still_pass_with_the_assets_in_it(self):
        html2 = render_page(motion='scroll')[0]
        run = run_fixed_tests({**fixed_repository(), **OR.site_files(html2)})
        self.assertEqual(run.returncode, 0, run.stdout[-800:] + run.stderr[-400:])

    def test_the_renderer_version_follows_the_vendored_files(self):
        before = R.renderer_version()
        manifest = OR.VENDOR / 'manifest.json'
        original = manifest.read_bytes()
        try:
            manifest.write_bytes(original + b'\n')
            self.assertNotEqual(R.renderer_version(), before)
        finally:
            manifest.write_bytes(original)
        self.assertEqual(R.renderer_version(), before)


class TheLedgerAndThePublisher(unittest.TestCase):
    """The two places that read every file of a built site: the parts ledger (who wrote each file) and the publisher's
    snapshot (what is served). The route's motion files are claimed and served; an altered copy is neither."""

    def test_the_ledger_claims_the_vendored_files_as_the_platforms_and_says_so_of_an_altered_one(self):
        from omni_prod import part_ledger as PL
        repo = {**fixed_repository(), **OR.site_files(render_page(motion='scroll')[0])}
        led = PL.ledger(repo)
        assets = lambda L: [u['path'] for u in L['unresolved'] if u['path'].startswith('public/assets/')]   # (the facts need a brief)
        self.assertEqual(assets(led), [])
        claimed = {f['path']: f for f in led['files']}
        for name in OR.MOTION:
            self.assertIn('public/assets/' + name, claimed)
        altered = dict(repo, **{'public/assets/gsap.min.js': repo['public/assets/gsap.min.js'] + ' '})
        self.assertEqual(assets(PL.ledger(altered)), ['public/assets/gsap.min.js'])

    def test_the_publisher_serves_the_assets_as_the_approved_bytes_and_refuses_none_of_the_library_files(self):
        from omni_prod.site_publish import snapshot
        repo = {**fixed_repository(), **OR.site_files(render_page(motion='scroll', map={'lat': 1.0, 'lng': 2.0})[0])}
        snap = snapshot.build(repo, version_id='v1', repository_sha256='a' * 64)
        for name in OR.FILES:
            self.assertEqual(snap.files['/assets/' + name], OR.read(name).encode('utf-8'), name)
        types = {e['path']: e['content_type'] for e in snap.manifest['files']}
        self.assertEqual(types['/assets/leaflet.css'], 'text/css; charset=utf-8')
        self.assertEqual(types['/assets/motion.js'], 'text/javascript; charset=utf-8')


class TheIconsAndTheColours(unittest.TestCase):
    def test_every_icon_is_lucide_inline_svg_and_an_unknown_one_raises(self):
        from omni_prod import section_library as L
        data = json.loads((ROOT / 'omni_prod' / 'section_library' / 'icons.json').read_text(encoding='utf-8'))
        self.assertEqual(data['version'], '1.84.0')
        for name in L._LUCIDE:
            svg = L._icon(name)
            self.assertTrue(svg.startswith('<svg width="24" height="24" viewBox="0 0 24 24"') and 'aria-hidden="true"' in svg, name)
            self.assertNotIn('<script', svg)
        self.assertIn('M13.832 16.568', L._icon('phone'))                         # the phone is Lucide's, not the old drawing
        with self.assertRaises(KeyError):
            L._icon('rocket')

    def test_radix_palettes_are_checked_for_aa_and_the_ones_that_fail_are_refused(self):
        passed, refused = [], []
        for scale in VP.radix_scales():
            if scale in VP.RADIX_NEUTRALS:
                continue
            for mode in ('light', 'dark'):
                try:
                    p = VP.radix_palette(scale, scale, 'slate', mode)
                except VP.PaletteError:
                    refused.append((scale, mode))
                    continue
                passed.append((scale, mode))
                self.assertEqual(VP.contrast_findings('x', p), {})
        self.assertEqual(refused, [('orange', 'light'), ('teal', 'light'), ('yellow', 'light')])   # 4.40, 4.45, 4.45: not AA
        self.assertEqual(len(passed), 47)

    def test_radix_inputs_are_checked(self):
        for args in (('nope', 'blue'), ('blue', 'nope'), ('blue', 'blue', 'nope'), ('blue', 'blue', 'red')):
            with self.assertRaises(VP.PaletteError):
                VP.radix_palette(*args)
        with self.assertRaises(VP.PaletteError):
            VP.radix_palette('blue', 'blue', 'slate', 'sepia')

    def test_the_radix_data_is_twelve_steps_per_mode_of_hex(self):
        for name, s in VP.radix_scales().items():
            for mode in ('light', 'dark'):
                self.assertEqual(len(s[mode]), 12, (name, mode))
                self.assertTrue(all(re.fullmatch(r'#[0-9a-f]{6}', x) for x in s[mode]))

    def test_the_hebrew_fonts_the_owner_named_are_in_the_library_under_ofl(self):
        from omni_prod import typography as T
        families = T._LIBRARY['families']
        for name in ('Heebo', 'Assistant', 'Rubik', 'Frank Ruhl Libre', 'Secular One'):
            self.assertEqual(families[name]['licence'], 'OFL', name)
            self.assertIn('hebrew', families[name]['scripts'], name)


if __name__ == '__main__':
    unittest.main()
