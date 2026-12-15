"""Logo design in the Brand & Design Director (owner 2026-11-30): cheap sketches, finalise only the chosen logo.

Real path: the real PredictionImageProvider (journal, kill switches, SafeFetcher interface) behind a FAKE HTTP transport
and a fake output fetcher -- no paid call is made -- the real vtracer, the real fonts, the real g_apple contract, the
real LogoExecutor, the real rights registry. The only double is the usage ledger (CapabilityRepository needs Postgres);
test_ledger_double_has_the_repositorys_signature pins it to the real signature.
"""
import hashlib
import inspect
import io
import json
import os
import unittest
from decimal import Decimal
from unittest import mock

from PIL import Image, ImageDraw

from omni_prod import rights_sources, vertical_palettes
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.brand_logo import compose, guard, kit, palette, prices, sketcher, svgpath, trace, vector_fallback, wordmark
from omni_prod.brand_logo.sketcher import (LogoBrief, LogoCapReached, LogoConfigError, SketchCap, SketchSession,
                                           UploadedLogoWins, build_provider)
from omni_prod.capability_repository import PostgresCapabilityRepository as CapabilityRepository
from omni_prod.providers.image_provider import MemorySubmissionJournal
from omni_prod.site_content import render as site_render
from omni_prod import uploaded_assets

ENV = {'REPLICATE_API_TOKEN': 'r8_' + 'a' * 37, 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
BRIEF = LogoBrief(name='מסעדת הים הכחול', category='restaurants', field_en='seafood restaurant',
                  character_en='warm, family, coastal', audience_en='families', colours=('#1f5f8b', '#e0702f'))


def png_of(draw_fn, size=512, bg='white') -> bytes:
    im = Image.new('RGB', (size, size), bg)
    draw_fn(ImageDraw.Draw(im))
    buf = io.BytesIO()
    im.save(buf, 'PNG')
    return buf.getvalue()


def _minimal(d):
    d.ellipse((80, 80, 430, 430), fill=(31, 95, 139))
    d.ellipse((190, 190, 320, 320), fill='white')
    d.polygon([(256, 40), (300, 120), (212, 120)], fill=(224, 112, 47))


def _illustrated(d):
    d.rectangle((100, 200, 420, 400), fill=(31, 95, 139))
    d.ellipse((150, 100, 360, 300), fill=(224, 112, 47))


def _classic(d):
    d.polygon([(256, 60), (440, 200), (380, 430), (132, 430), (72, 200)], fill=(110, 40, 40))
    d.ellipse((206, 206, 306, 306), fill=(230, 190, 90))


DRAW = {'minimal': _minimal, 'illustrated': _illustrated, 'classic': _classic}


class FakeReplicate:
    """The Replicate HTTP API and its output host, synthetic. Records every request body that would leave the process."""

    def __init__(self, svg: str | None = None):
        self.requests, self.fetched, self.svg, self.n = [], [], svg, 0
        self.by_task = {}

    def urlopen(self, req, timeout=None):
        body = json.loads(req.data.decode('utf-8')) if req.data else None
        self.requests.append((req.get_method(), req.full_url, body))
        if req.get_method() == 'POST':
            self.n += 1
            tid = f'task{self.n}'
            self.by_task[tid] = (body or {}).get('input', {}).get('prompt', '')
            out = {'id': tid, 'status': 'starting'}
        else:
            tid = req.full_url.rsplit('/', 1)[-1]
            out = {'id': tid, 'status': 'succeeded', 'output': [f'https://replicate.delivery/{tid}.' + ('svg' if self.svg else 'png')],
                   'metrics': {'predict_time': 1.0}, 'model': 'x', 'input': {'prompt': self.by_task.get(tid, '')}}
        data = json.dumps(out).encode()

        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s, n=-1): return data
        return R()

    def get(self, url, headers=None):
        self.fetched.append(url)
        tid = url.rsplit('/', 1)[-1].split('.')[0]
        if self.svg:
            return self.svg.encode(), 'image/svg+xml'
        prompt = self.by_task.get(tid, '')
        key = 'minimal' if 'minimalist' in prompt else ('illustrated' if 'illustrated' in prompt else 'classic')
        return png_of(DRAW[key]), 'image/png'

    @property
    def posts(self):
        return [r for r in self.requests if r[0] == 'POST']


class Ledger:
    def __init__(self):
        self.events = []

    def record_usage_event(self, *, event_key, build_id, requirement_id, provider, pricing_version, estimated_cost_usd,
                           maximum_cost_usd, actual_cost_usd, usage, evidence=None):
        self.events.append(dict(event_key=event_key, build_id=build_id, requirement_id=requirement_id, provider=provider,
                                pricing_version=pricing_version, estimated=estimated_cost_usd, maximum=maximum_cost_usd,
                                actual=actual_cost_usd, usage=dict(usage), evidence=dict(evidence or {})))
        return True


def session(fake=None, ledger=None, cap=None, **kw):
    fake = fake or FakeReplicate()
    ledger = ledger if ledger is not None else Ledger()
    provider = build_provider(ENV, journal=MemorySubmissionJournal(), urlopen=fake.urlopen, fetcher=fake, sleep=lambda s: None)
    return SketchSession(brief=BRIEF, build_id='bld_logo1', provider=provider, ledger=ledger, cap=cap, **kw), fake, ledger


class Seam(unittest.TestCase):
    def test_ledger_double_has_the_repositorys_signature(self):
        real = inspect.signature(CapabilityRepository.record_usage_event).parameters
        fake = inspect.signature(Ledger.record_usage_event).parameters
        self.assertEqual([p for p in real if p != 'self'], [p for p in fake if p != 'self'])


class NoHebrewToTheImageModel(unittest.TestCase):
    def test_no_request_to_the_image_provider_carries_hebrew_or_the_name(self):
        s, fake, _ = session()
        s.first_round()
        s.revise('sk_1', 'rounder shapes, without the cone')
        self.assertEqual(len(fake.posts), 4)
        for _m, url, body in fake.requests:
            raw = json.dumps(body or {}, ensure_ascii=False) + url
            self.assertTrue(raw.isascii(), raw)
            self.assertNotIn('הים', raw)
        self.assertTrue(all('no text' in b['input']['prompt'] for _m, _u, b in fake.posts))

    def test_a_hebrew_change_request_is_refused_before_any_request(self):
        s, fake, _ = session()
        s.first_round()
        before = len(fake.requests)
        with self.assertRaises(guard.ScriptToImageModel):
            s.revise('sk_1', 'יותר עגול, בלי החרוט')
        self.assertEqual(len(fake.requests), before)
        self.assertEqual(s.revision_calls, 0)

    def test_hebrew_in_the_brief_for_the_model_is_refused(self):
        with self.assertRaises(guard.ScriptToImageModel):
            LogoBrief(name='x', category='restaurants', field_en='מסעדה')

    def test_the_last_boundary_stops_a_hebrew_body_even_when_the_prompt_builder_is_bypassed(self):
        from omni_prod.capabilities import CapabilityRequirement
        fake = FakeReplicate()
        provider = build_provider(ENV, journal=MemorySubmissionJournal(), urlopen=fake.urlopen, fetcher=fake, sleep=lambda s: None)
        req = CapabilityRequirement(id='r', key='media.image.generate', purpose='p', required=True,
                                    constraints={'prompt': 'logo with the text מסעדה'})
        with self.assertRaises(guard.ScriptToImageModel):
            provider.submit(req, idempotency_key='k')
        self.assertEqual(fake.requests, [])


class SpendAndCap(unittest.TestCase):
    def test_every_call_is_ledgered_with_its_price_and_source(self):
        s, fake, ledger = session()
        s.first_round()
        self.assertEqual(len(ledger.events), 3)
        for ev in ledger.events:
            self.assertEqual(ev['estimated'], Decimal('0.003'))
            self.assertIn('replicate.com/pricing', ev['pricing_version'])
            self.assertEqual(ev['evidence']['model'], 'black-forest-labs/flux-schnell')
            self.assertEqual(ev['usage']['computed_cost_usd'], '0.003')
            self.assertEqual(ev['usage']['cost_basis'], 'computed_from_usage')
        self.assertEqual(s.spent_usd, Decimal('0.009'))
        self.assertEqual(s.evidence()['spent_usd'], '0.009')

    def test_three_sketches_and_a_change_cost_under_the_owners_target(self):
        self.assertEqual(prices.logo_cost_usd(sketches=3, revisions=1), Decimal('0.012'))
        self.assertLessEqual(prices.logo_cost_usd(sketches=3, revisions=6), prices.TARGET_USD_PER_LOGO)
        self.assertGreater(prices.logo_cost_usd(sketches=3, model=prices.SKETCH_MODEL_PREMIUM), prices.TARGET_USD_PER_LOGO)

    def test_the_cap_stops_the_seventh_revision_loudly_and_asks_nothing(self):
        s, fake, ledger = session()
        s.first_round()
        for i in range(6):
            s.revise('sk_1', f'change number {i}')
        self.assertEqual(len(fake.posts), 9)
        with self.assertRaisesRegex(LogoCapReached, 'LOGO CAP REACHED'):
            s.revise('sk_1', 'one more')
        self.assertEqual(len(fake.posts), 9)
        self.assertEqual(len(ledger.events), 9)
        self.assertEqual(s.evidence()['cap_hit'], 'revisions')

    def test_the_cap_is_configurable_and_a_bad_value_raises(self):
        cap = SketchCap.from_env({'OMNI_LOGO_REVISIONS': '1'})
        s, fake, _ = session(cap=cap)
        s.first_round()
        s.revise('sk_2', 'rounder')
        with self.assertRaises(LogoCapReached):
            s.revise('sk_2', 'rounder again')
        for bad in ({'OMNI_LOGO_REVISIONS': 'many'}, {'OMNI_LOGO_SKETCHES': '2'}, {'OMNI_LOGO_REVISIONS': '-1'}):
            with self.assertRaises(LogoConfigError):
                SketchCap.from_env(bad)
        self.assertEqual(SketchCap.from_env({}), SketchCap(3, 6, 1))

    def test_the_first_round_cannot_run_twice(self):
        s, fake, _ = session()
        s.first_round()
        with self.assertRaises(LogoCapReached):
            s.first_round()
        self.assertEqual(len(fake.posts), 3)

    def test_a_model_without_a_sourced_price_does_not_run(self):
        with self.assertRaises(LogoConfigError):
            session(model='some/unpriced-model')

    def test_an_input_outside_the_closed_list_never_reaches_a_paid_request(self):
        from omni_prod.capabilities import CapabilityRequirement
        fake = FakeReplicate()
        provider = build_provider(ENV, journal=MemorySubmissionJournal(), urlopen=fake.urlopen, fetcher=fake, sleep=lambda s: None)
        req = CapabilityRequirement(id='r', key='media.image.generate', purpose='p', required=True,
                                    constraints={'prompt': 'x', 'input_extra': {'seed': 1}})
        with self.assertRaisesRegex(ValueError, 'input_extra'):
            provider.submit(req, idempotency_key='k')
        self.assertEqual(fake.requests, [])


class ChosenOnly(unittest.TestCase):
    def test_only_the_chosen_sketch_is_vectorised(self):
        s, fake, _ = session()
        s.first_round()
        chosen = s.sketches['sk_2']
        with mock.patch.object(trace, 'vectorise', wraps=trace.vectorise) as spy:
            k = kit.finalize_from_session(s, 'sk_2', brief=BRIEF)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(hashlib.sha256(spy.call_args[0][0]).hexdigest(), chosen.sha256)
        self.assertEqual(k.evidence['vectorised_sketches'], 1)
        self.assertEqual(k.evidence['chosen_sketch']['sha256'], chosen.sha256)
        self.assertEqual(k.evidence['trace']['method'], 'vtracer')
        self.assertTrue(k.evidence['trace']['passed'])
        self.assertEqual(k.evidence['spend']['calls'], 3)
        with self.assertRaises(KeyError):
            kit.finalize_from_session(s, 'sk_9', brief=BRIEF)


class TracingCriterion(unittest.TestCase):
    def test_a_clean_logo_passes_every_limit(self):
        r = trace.vectorise(png_of(_minimal))
        self.assertTrue(r.passed, r.reasons)
        self.assertGreaterEqual(r.metrics['iou'], trace.CRITERION['iou_min'])
        self.assertLessEqual(r.metrics['mean_rgb_error'], trace.CRITERION['mean_rgb_error_max'])
        self.assertNotIn('<text', r.svg)

    def test_a_busy_sketch_that_traces_to_hundreds_of_shapes_fails_the_path_limit(self):
        def confetti(d):
            for i in range(20):
                for j in range(20):
                    d.ellipse((20 + i * 23, 20 + j * 23, 34 + i * 23, 34 + j * 23), fill=(200, 40, 40) if (i + j) % 2 else (30, 30, 120))
        r = trace.vectorise(png_of(confetti))
        self.assertFalse(r.passed)
        self.assertTrue(any(x.startswith('paths') for x in r.reasons), r.reasons)

    def test_each_limit_is_a_reason(self):
        ok = {'iou': 0.99, 'mean_rgb_error': 1.0, 'paths': 3, 'bytes': 1000, 'colours': 3}
        self.assertEqual(trace.judge(ok), [])
        for key, bad in (('iou', 0.5), ('mean_rgb_error', 60.0), ('paths', 500), ('bytes', 10 ** 6), ('colours', 20)):
            self.assertTrue(trace.judge({**ok, key: bad}), key)

    def _noise(self):
        import numpy as np
        rng = np.random.default_rng(1)
        buf = io.BytesIO()
        Image.fromarray(rng.integers(0, 255, (512, 512, 3), dtype='uint8')).save(buf, 'PNG')
        return buf.getvalue()

    def test_a_trace_that_misses_the_criterion_is_not_handed_back(self):
        r = trace.vectorise(self._noise())
        self.assertFalse(r.passed)
        self.assertTrue(r.reasons)
        with self.assertRaises(trace.TraceFailed):
            trace.vectorise_with_fallback(self._noise())

    def test_the_paid_vector_fallback_is_used_recorded_loudly_and_ledgered(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#ffffff"/>'
               '<circle cx="50" cy="50" r="30" fill="#1f5f8b"/></svg>')
        fake = FakeReplicate(svg=svg)
        ledger = Ledger()
        provider = vector_fallback.build_vector_provider(ENV, journal=MemorySubmissionJournal(), urlopen=fake.urlopen,
                                                         fetcher=fake, sleep=lambda s: None)
        s, _f, _l = session()
        sk = sketcher.Sketch(id='sk_1', direction='minimal', png=self._noise(), sha256='0' * 64, model=prices.SKETCH_MODEL,
                             cost_usd=Decimal('0.003'), call_no=1)
        fb = vector_fallback.make_fallback(provider, brief=BRIEF, build_id='bld_logo1', ledger=ledger)
        k = kit.finalize(sketch=sk, brief=BRIEF, vector_fallback=fb)
        self.assertTrue(k.evidence['FALLBACK_PAID_VECTOR'])
        self.assertEqual(k.evidence['trace']['method'], 'FALLBACK_PAID_VECTOR')
        self.assertIn('LOUD', k.evidence['trace'])
        self.assertTrue(k.evidence['needs_customer_reconfirm'])
        self.assertEqual(k.evidence['vector_fallback_calls'], 1)
        self.assertEqual(len(ledger.events), 1)
        self.assertEqual(ledger.events[0]['estimated'], Decimal('0.08'))
        self.assertFalse(ledger.events[0]['evidence']['price_verified'])
        self.assertTrue(fake.posts[0][1].endswith('/models/recraft-ai/recraft-v3-svg/predictions'))
        self.assertIn('brand/logo-light.svg', k.files)

    def test_the_fallback_has_its_own_cap(self):
        sk = sketcher.Sketch(id='sk_1', direction='minimal', png=self._noise(), sha256='0' * 64, model='m',
                             cost_usd=Decimal('0.003'), call_no=1)
        calls = []
        with self.assertRaises(kit.VectorFallbackRefused):
            kit.finalize(sketch=sk, brief=BRIEF, vector_fallback=lambda s: calls.append(1), cap=SketchCap(3, 6, 0))
        self.assertEqual(calls, [])
        with self.assertRaises(kit.VectorFallbackRefused):
            kit.finalize(sketch=sk, brief=BRIEF, vector_fallback=None)

    def test_an_svg_from_a_model_with_script_or_an_image_is_refused(self):
        for bad in ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><script>alert(1)</script></svg>',
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><image href="http://x/y.png"/></svg>',
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M0 0L5 5" fill="#000" onclick="x()"/></svg>',
                    '<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"/>'):
            with self.assertRaises(svgpath.UnsupportedSvg):
                svgpath.parse(bad)


class PaletteToTokens(unittest.TestCase):
    def _kit(self):
        s, *_ = session()
        s.first_round()
        return kit.finalize_from_session(s, 'sk_1', brief=BRIEF)

    def test_the_logos_colours_become_the_sites_design_tokens(self):
        k = self._kit()
        c = k.contract()
        self.assertEqual(c['tokens']['--color-bg'], k.palette['light']['background'])
        self.assertEqual(c['tokens']['--color-primary'], k.palette['primary'])
        self.assertEqual(k.palette['primary'], '#1f5f8b')                     # the sketch's own blue
        # the real render route: a brief whose Design line carries the logo's palette locks THAT contract, not the category's
        _n, category = vertical_palettes.palette_for('restaurants')
        contract, source = site_render.render_contract(k.design_line(), category)
        self.assertEqual(source, 'brief')
        self.assertEqual(contract['tokens']['--color-primary'], k.palette['primary'])
        self.assertNotEqual(contract['tokens']['--color-primary'], category['primary'])
        self.assertEqual(vertical_palettes.contrast_findings('logo', k.palette), {})

    def test_the_palette_is_written_in_the_kit(self):
        k = self._kit()
        self.assertEqual(json.loads(k.files['brand/palette.json'])['primary'], k.palette['primary'])

    def test_a_logo_with_no_colour_to_read_raises(self):
        with self.assertRaises(palette.PaletteUnreadable):
            palette.from_image(Image.new('RGBA', (64, 64), (0, 0, 0, 0)))


class KitFiles(unittest.TestCase):
    def test_the_icon_deliverable_is_square_app_icons_and_favicons_from_the_symbol(self):
        s, *_ = session()
        s.first_round()
        k = kit.finalize_from_session(s, 'sk_3', brief=BRIEF)
        icon = k.deliverables['icon']
        self.assertEqual(sorted(icon['app_icon']), [180, 192, 512])
        self.assertEqual(icon['apple_touch'], 'brand/icon-180.png')
        for n, path in icon['app_icon'].items():
            im = Image.open(io.BytesIO(k.files[path]))
            self.assertEqual(im.size, (n, n))
            self.assertEqual(im.mode, 'RGB')                          # opaque: apple-touch needs it
            tile = tuple(int(k.evidence['icon_tile'][i:i + 2], 16) for i in (1, 3, 5))
            self.assertEqual(im.getpixel((2, 2)), tile)               # full-bleed tile, the mark inside the safe zone
            self.assertNotEqual(im.getpixel((n // 2, n // 2)), tile)  # and the symbol is on it
        for n in (16, 32, 48):
            self.assertEqual(Image.open(io.BytesIO(k.files[f'brand/favicon-{n}.png'])).size, (n, n))
        ico = Image.open(io.BytesIO(k.files['brand/favicon.ico']))
        self.assertEqual(ico.format, 'ICO')
        self.assertEqual(Image.open(io.BytesIO(k.files['brand/og-image.png'])).size, (1200, 630))

    def test_light_and_dark_versions_read_on_their_backgrounds(self):
        s, *_ = session()
        s.first_round()
        k = kit.finalize_from_session(s, 'sk_1', brief=BRIEF)
        from omni_prod.g_apple import contract as C
        for name, bg in (('light', k.palette['light']['background']), ('dark', k.palette['dark']['background'])):
            svg = k.files[f'brand/logo-{name}.svg'].decode()
            for fill in set(__import__('re').findall(r'fill="(#[0-9a-f]{6})"', svg)):
                if fill != bg:
                    self.assertGreaterEqual(C.contrast(fill, bg), 3.0, (name, fill))
        self.assertNotEqual(k.files['brand/logo-light.svg'], k.files['brand/logo-dark.svg'])

    def test_the_manifest_hashes_every_file_and_names_the_licences(self):
        s, *_ = session()
        s.first_round()
        k = kit.finalize_from_session(s, 'sk_1', brief=BRIEF)
        m = json.loads(k.files['brand/manifest.json'])
        for path, meta in m['files'].items():
            self.assertEqual(meta['sha256'], hashlib.sha256(k.files[path]).hexdigest())
        self.assertIn('MIT', m['licences']['tracer']['licence'])
        self.assertIn('GPL', m['licences']['tracer']['rejected'])


class Wordmark(unittest.TestCase):
    def test_the_name_is_outlines_of_a_library_font_never_text(self):
        s, *_ = session()
        s.first_round()
        k = kit.finalize_from_session(s, 'sk_1', brief=BRIEF)
        svg = k.files['brand/logo-light.svg'].decode()
        self.assertNotIn('<text', svg)
        self.assertNotIn('font-family', svg)
        fam = wordmark.pair_for_logo(category='restaurants', direction='minimal', business=BRIEF.name)['display']['family']
        from omni_prod import typography
        self.assertIn(fam, typography.families('hebrew'))
        self.assertEqual(wordmark.pair_for_logo(category='restaurants', direction='minimal', business=BRIEF.name)['id'],
                         wordmark.pair_for_logo(category='restaurants', direction='minimal', business=BRIEF.name)['id'])

    def test_different_faces_give_different_outlines_and_an_unbundled_family_raises(self):
        a, b = wordmark.outline('קפה', 'Secular One'), wordmark.outline('קפה', 'David Libre')
        self.assertNotEqual(a['d'], b['d'])
        with self.assertRaises(wordmark.FontFileUnavailable):
            wordmark.outline('קפה', 'Heebo')
        with self.assertRaises(wordmark.FontFileUnavailable):
            wordmark.outline('קפה 😀', 'Secular One')

    def test_a_font_file_that_is_not_the_pinned_one_is_refused(self):
        wordmark._font.cache_clear()
        with mock.patch.dict(wordmark.MANIFEST['Secular One'], {'sha256': '0' * 64}):
            with self.assertRaises(wordmark.FontFileUnavailable):
                wordmark.outline('קפה', 'Secular One')
        wordmark._font.cache_clear()

    def test_the_pick_grid_shows_three_options_with_the_name_set_from_a_font(self):
        s, *_ = session()
        s.first_round()
        grid = compose.pick_grid(s)
        self.assertEqual([o['direction'] for o in grid['options']], ['minimal', 'illustrated', 'classic'])
        for o in grid['options']:
            self.assertNotIn('<text', o['svg'])
            self.assertIn('<path', o['svg'])
            self.assertIn('data:image/png;base64,', o['svg'])
        self.assertEqual(grid['remaining']['revisions'], 6)
        s.revise('sk_2', 'rounder')
        grid = compose.pick_grid(s)
        self.assertEqual(len(grid['options']), 3)                       # the change replaces its sketch in the grid
        self.assertIn('sk_4', [o['id'] for o in grid['options']])
        self.assertNotIn('sk_2', [o['id'] for o in grid['options']])


class UploadedLogoRoute(unittest.TestCase):
    def _upload(self):
        data = png_of(_minimal, size=300)
        return data, hashlib.sha256(data).hexdigest()

    def test_an_uploaded_logo_asks_the_model_for_nothing(self):
        s, fake, ledger = session(uploaded_logo=True)
        with self.assertRaises(UploadedLogoWins):
            s.first_round()
        with self.assertRaises(UploadedLogoWins):
            s.revise('sk_1', 'x')
        self.assertEqual(fake.requests, [])
        self.assertEqual(ledger.events, [])

    def test_the_kit_is_built_from_the_upload_as_it_is(self):
        data, digest = self._upload()
        k = kit.from_upload(data=data, mime='image/png', sha256=digest)
        self.assertEqual(k.route, 'upload')
        self.assertEqual(k.files['brand/logo-original.png'], data)
        self.assertEqual(k.evidence['vectorised_sketches'], 0)
        self.assertEqual(k.evidence['spend']['spent_usd'], '0')
        self.assertEqual(sorted(k.deliverables['icon']['app_icon']), [180, 192, 512])
        for n in (512, 192, 180):
            self.assertEqual(Image.open(io.BytesIO(k.files[f'brand/icon-{n}.png'])).size, (n, n))
        self.assertEqual(k.palette['primary'], '#1f5f8b')       # from the upload's own pixels
        self.assertEqual(k.contract()['tokens']['--color-primary'], '#1f5f8b')
        with self.assertRaises(ValueError):
            kit.from_upload(data=data, mime='image/png', sha256='0' * 64)

    def test_the_existing_logo_executor_still_holds_the_original_in_the_page(self):
        data, digest = self._upload()
        transform = uploaded_assets.logo_transform(data, 'image/png', digest)

        class Inner:
            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), '')
        ex = uploaded_assets.LogoExecutor(Inner(), transform.uri)
        good = ex.execute(repository={'index.html': f'<img src="/{transform.uri}" alt="logo">'}, spec=None)
        self.assertTrue(good.passed)
        bad = ex.execute(repository={'index.html': '<img src="/brand/logo-light.svg" alt="a new logo">'}, spec=None)
        self.assertFalse(bad.passed)
        self.assertEqual(bad.failures[0].acceptance_id, 'uploaded-logo')


class RightsAndCatalog(unittest.TestCase):
    def test_models_and_tracer_licences_are_in_rights_sources(self):
        src = rights_sources.load()['sources']
        for sid in ('brand_logo_sketch_model', 'brand_logo_vector_trace', 'brand_logo_font_outlines'):
            self.assertTrue(all(src[sid][k] for k in rights_sources.ENTRY_KEYS), sid)
        self.assertIn('apache-2.0', src['brand_logo_sketch_model']['basis'])
        self.assertIn('MIT OR Apache-2.0', src['brand_logo_vector_trace']['right'])
        self.assertIn('GPL', src['brand_logo_vector_trace']['basis'])

    def test_every_price_row_has_a_source_and_a_date(self):
        for model, row in prices.ROWS.items():
            self.assertTrue(row['source'].startswith('https://'), model)
            self.assertEqual(row['read_on'], '2026-11-30')
            self.assertTrue(row['licence_source'])
        self.assertEqual(prices.unit_usd(prices.SKETCH_MODEL), Decimal('0.003'))

    def test_the_capability_is_on_the_existing_agent_not_a_new_one(self):
        from omni_prod.agent_catalog import BY_KEY, CATALOG
        role = BY_KEY['brand_design_director']
        for skill in ('logo.sketch', 'logo.compose', 'logo.finalize', 'brand.kit'):
            self.assertIn(skill, role.skills)
        self.assertEqual(len(CATALOG), 61)


if __name__ == '__main__':
    unittest.main()
