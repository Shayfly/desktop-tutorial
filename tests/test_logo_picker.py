"""The customer's logo in the chat and in the built site (the owner, 2026-11-30): three cheap sketches, one pick, the kit in
the page.

No paid call: the Replicate HTTP transport and its output host are the fakes of tests/test_brand_logo.py (they record every
request body). Everything else is the real code: the real discovery brief and its approved-prompt block, the real
PredictionImageProvider, SketchSession, vtracer, fonts and kit, the real content route (site_content.decide, render.render),
the real section library page, the real fixed app.py of a built site served by a real HTTP server, the real rights gate,
and the real investor_app routes (called as functions, as test_discovery_endpoints does). The usage ledger and the object
store are the only doubles (Postgres and the bucket); test_brand_logo pins the ledger double to the real signature.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import discovery as d
from omni_prod import logo_picker as LP
from omni_prod import repository_assets as RA
from omni_prod.brand_logo.sketcher import LogoCapReached, build_provider
from omni_prod.providers.image_provider import MemorySubmissionJournal
from tests.test_brand_logo import ENV, FakeReplicate, Ledger

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))
NAME = 'לחם הבית'
BRIEF_TEXT = f'אני רוצה אתר תדמית למאפיית "{NAME}" בתל אביב עם תמונה ראשית של לחם טרי'


class MemStore:
    """The artifact bucket: put_bytes / get_bytes, as attachments.AttachmentRepository uses it."""

    def __init__(self):
        self.objs = {}

    def put_bytes(self, key, data):
        self.objs[key] = bytes(data)
        return SimpleNamespace(sha256=hashlib.sha256(data).hexdigest())

    def get_bytes(self, key):
        return self.objs[key]


def translate(text):
    return 'family bakery' if 'מאפי' in text else 'rounder shapes'


def kit_of(brief):
    return LP.unpack(MemStoreHolder.store.get_kit(LP._record(brief)['chosen']['kit_sha256']))


class MemStoreHolder:
    store = None


class Harness(unittest.TestCase):
    """One project: its brief, its store, its provider on the fake Replicate, its ledger."""

    def setUp(self):
        self.fake, self.ledger, self.raw = FakeReplicate(), Ledger(), MemStore()
        self.provider = build_provider(ENV, journal=MemorySubmissionJournal(), urlopen=self.fake.urlopen, fetcher=self.fake,
                                       sleep=lambda s: None)
        self.store = LP.LogoStore(self.raw, 'usr_1', 'prj_1')
        MemStoreHolder.store = self.store
        self.brief = d.start(BRIEF_TEXT)

    def args(self):
        return dict(project_id='prj_1', provider=self.provider, ledger=self.ledger, store=self.store)

    def offer(self):
        return LP.offer(self.brief, translate=translate, **self.args())

    def choose(self, sketch_id='sk_2'):
        return LP.choose(self.brief, sketch_id, **self.args())


class TheCard(Harness):
    def test_a_website_with_a_name_and_no_logo_is_offered_the_options_and_asks_nothing_yet(self):
        self.assertEqual(LP.view(self.brief, 'he')['state'], 'available')
        self.assertEqual(LP.view(self.brief, 'he')['name'], NAME)
        self.assertEqual(self.fake.requests, [])                     # looking at the card spends nothing

    def test_no_name_is_a_state_of_its_own_never_a_guessed_name(self):
        view = LP.view(d.start('אתר למספרה שלי'), 'he')
        self.assertEqual((view['state'], view['name']), ('needs_name', None))

    def test_no_card_for_an_uploaded_logo_no_logo_wanted_or_a_request_that_is_not_a_website(self):
        up = d.start(BRIEF_TEXT)
        up.assets['logo'] = {'id': 'att_' + 'a' * 32, 'sha256': 'b' * 64, 'mime': 'image/png', 'size_bytes': 10}
        self.assertIsNone(LP.view(up, 'he'))
        for answer in ('none', 'later'):
            b = d.start(BRIEF_TEXT)
            b.fields['logo'] = {'value': answer, 'source': 'answer', 'question_id': 'logo', 'confidence': 'confirmed'}
            self.assertIsNone(LP.view(b, 'he'), answer)
        self.assertIsNone(LP.view(d.start('מערכת לניהול משימות לצוות בעברית'), 'he'))

    def test_an_uploaded_logo_wins_even_after_a_choice(self):
        self.offer()
        self.choose()
        self.brief.assets['logo'] = {'id': 'att_' + 'a' * 32, 'sha256': 'b' * 64, 'mime': 'image/png', 'size_bytes': 10}
        self.assertEqual(LP.lines(self.brief), [])
        self.assertIsNone(LP.colours_clause(self.brief))
        with self.assertRaises(LP.LogoError) as ctx:
            LP.decline(self.brief)
        self.assertEqual(ctx.exception.code, 'uploaded_logo_wins')


class TheSketches(Harness):
    def test_three_options_each_a_ledgered_call_and_the_hebrew_name_never_leaves(self):
        grid = self.offer()
        self.assertEqual([o['direction'] for o in grid['options']], ['minimal', 'illustrated', 'classic'])
        self.assertEqual(len(self.fake.posts), 3)
        self.assertEqual(len(self.ledger.events), 3)
        self.assertEqual({e['build_id'] for e in self.ledger.events}, {'logo_prj_1'})
        for _m, url, body in self.fake.requests:
            raw = json.dumps(body or {}, ensure_ascii=False) + url
            self.assertTrue(raw.isascii(), raw)
            self.assertNotIn(NAME, raw)
        self.assertIn('family bakery', json.dumps(self.fake.requests[0][2]))
        for o in grid['options']:
            self.assertNotIn('<text', o['svg'])               # the name is outlines of a library font, never text
            self.assertIn('<path', o['svg'])

    def test_the_brief_keeps_hashes_and_keys_never_bytes_and_the_store_holds_the_sketches(self):
        self.offer()
        rec = LP._record(self.brief)
        self.assertEqual((rec['status'], rec['calls'], len(rec['sketches'])), ('offered', 3, 3))
        self.assertLess(len(json.dumps(rec)), 3000)
        for e in rec['sketches']:
            self.assertTrue(e['key'].startswith('logo/usr_1/prj_1/'))
            self.assertEqual(hashlib.sha256(self.raw.objs[e['key']]).hexdigest(), e['sha256'])
        self.assertEqual(self.brief.to_dict()['assets']['logo_design']['status'], 'offered')

    def test_the_first_round_happens_once(self):
        self.offer()
        with self.assertRaises(LP.LogoError) as ctx:
            self.offer()
        self.assertEqual(ctx.exception.code, 'already_offered')
        self.assertEqual(len(self.fake.posts), 3)

    def test_a_hebrew_change_is_translated_then_sent_and_the_pick_grid_follows_it(self):
        self.offer()
        grid = LP.revise(self.brief, 'sk_2', 'יותר עגול', translate=translate, **self.args())
        self.assertEqual(len(self.fake.posts), 4)
        self.assertIn('rounder shapes', json.dumps(self.fake.requests[-2][2]))
        self.assertIn('sk_4', [o['id'] for o in grid['options']])
        self.assertNotIn('sk_2', [o['id'] for o in grid['options']])
        self.assertEqual(grid['remaining']['revisions'], 5)

    def test_the_cap_of_revisions_holds_across_requests_that_rebuild_the_session_from_the_brief(self):
        self.offer()
        for i in range(6):
            LP.revise(self.brief, 'sk_1', f'change {i}', translate=translate, **self.args())
        with self.assertRaises(LogoCapReached):
            LP.revise(self.brief, 'sk_1', 'one more', translate=translate, **self.args())
        self.assertEqual((len(self.fake.posts), len(self.ledger.events)), (9, 9))

    def test_a_translation_that_is_not_english_never_reaches_the_image_model(self):
        self.offer()
        before = len(self.fake.requests)
        with self.assertRaises(LP.LogoError) as ctx:
            LP.revise(self.brief, 'sk_1', 'יותר עגול', translate=lambda t: 'עגול', **self.args())
        self.assertEqual(ctx.exception.code, 'translation_failed')
        with self.assertRaises(LP.LogoError) as ctx:
            LP.revise(self.brief, 'sk_1', 'יותר עגול', translate=None, **self.args())
        self.assertEqual(ctx.exception.code, 'translation_unavailable')
        self.assertEqual(len(self.fake.requests), before)

    def test_an_unknown_option_and_a_choice_before_any_offer_are_refused_without_a_request(self):
        with self.assertRaises(LP.LogoError):
            self.choose()
        self.offer()
        before = len(self.fake.requests)
        for call in (lambda: LP.revise(self.brief, 'sk_99', 'x', translate=translate, **self.args()),
                     lambda: self.choose('sk_99')):
            with self.assertRaises(LP.LogoError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, 'unknown_sketch')
        self.assertEqual(len(self.fake.requests), before)

    def test_a_stored_sketch_that_changed_or_belongs_to_another_project_is_refused(self):
        self.offer()
        first = LP._record(self.brief)['sketches'][0]
        self.raw.objs[first['key']] = b'tampered'
        with self.assertRaises(LP.LogoError) as ctx:
            LP.grid(self.brief, self.store)
        self.assertEqual(ctx.exception.code, 'integrity')
        other = LP.LogoStore(self.raw, 'usr_2', 'prj_9')
        with self.assertRaises(LP.LogoError) as ctx:
            other.get(first['key'], first['sha256'])
        self.assertEqual(ctx.exception.code, 'foreign_key')


class TheChoice(Harness):
    def setUp(self):
        super().setUp()
        self.offer()

    def test_only_the_chosen_sketch_is_traced_and_the_kit_is_stored_by_its_hash(self):
        out = self.choose('sk_2')
        rec = LP._record(self.brief)
        self.assertEqual((rec['status'], rec['chosen']['sketch_id'], rec['chosen']['direction']), ('chosen', 'sk_2', 'illustrated'))
        self.assertTrue(out['logo_svg'].startswith('<svg'))
        files = LP.unpack(self.store.get_kit(rec['chosen']['kit_sha256']))
        for kit_name, _ in LP.SITE_FILES.values():
            self.assertIn(kit_name, files)
        manifest = json.loads(files['brand/manifest.json'])
        self.assertEqual(manifest['vectorised_sketches'], 1)
        self.assertEqual(manifest['chosen_sketch']['id'], 'sk_2')
        self.assertEqual(len(self.fake.posts), 3)                     # choosing asked the image model for nothing
        self.assertEqual(LP.pack(SimpleNamespace(files=files)), LP.pack(SimpleNamespace(files=files)))

    def test_the_approved_brief_carries_the_kit_line_and_the_logos_colours(self):
        self.choose()
        palette = LP._record(self.brief)['chosen']['palette']
        text = d.requirements_text(self.brief)
        self.assertIn(f'sha256={LP._record(self.brief)["chosen"]["kit_sha256"]}', text)
        design = next(line for line in text.splitlines() if line.startswith('Design:'))
        for role in ('primary', 'accent', 'background', 'ink'):
            self.assertIn(palette[role], design)
        self.assertIn('taken from the logo', design)
        self.assertNotIn('Logo: a text logo', text)
        from omni_prod.g_apple import contract as C
        self.assertEqual(C.build('--- Approved project brief\n' + design)['tokens']['--color-primary'], palette['primary'])

    def test_the_choice_changes_the_brief_so_the_approval_binds_to_it(self):
        before = self.brief.fingerprint()
        self.choose()
        self.assertNotEqual(self.brief.fingerprint(), before)

    def test_colours_the_customer_stated_win_over_the_logos(self):
        self.brief.fields['color'] = {'value': 'כחול', 'source': 'answer', 'question_id': 'color', 'confidence': 'confirmed'}
        self.choose()
        design = next(line for line in d.requirements_text(self.brief).splitlines() if line.startswith('Design:'))
        self.assertNotIn('taken from the logo', design)
        self.assertIn('Generated logo kit', d.requirements_text(self.brief))           # the logo itself still applies

    def test_a_logo_answer_of_none_switches_the_kit_off(self):
        self.choose()
        self.brief.fields['logo'] = {'value': 'none', 'source': 'answer', 'question_id': 'logo', 'confidence': 'confirmed'}
        self.assertNotIn('Generated logo kit', d.requirements_text(self.brief))

    def test_declining_is_the_customers_choice_and_costs_nothing(self):
        before = len(self.fake.requests)
        LP.decline(d.start(BRIEF_TEXT))
        b = d.start(BRIEF_TEXT)
        LP.decline(b)
        self.assertEqual(LP.view(b, 'he')['state'], 'declined')
        self.assertEqual(LP.lines(b), [])
        self.assertEqual(len(self.fake.requests), before)


class TheBuild(Harness):
    """The kit in the built site: the real content route, library page, transform, fixed server and rights gate."""

    def setUp(self):
        super().setUp()
        self.offer()
        self.choose()
        chosen = LP._record(self.brief)['chosen']
        self.kit_line = LP.lines(self.brief)[0]
        palette = chosen['palette']
        self.prompt = FIXTURE['prompt']
        old_design = next(line for line in self.prompt.splitlines() if line.startswith('Design:'))
        self.prompt = self.prompt.replace(old_design, 'Design: style formal; ' + LP.colours_clause(self.brief) +
                                          '; font \'Heebo\', system-ui, sans-serif (load it from Google Fonts with a system '
                                          'fallback); define these as CSS custom properties.')
        self.prompt = self.prompt.replace('Logo: a text logo with the product name in the header.', self.kit_line)
        self.palette = palette

    def route(self, prompt=None):
        from omni_prod import site_content as SC
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on'}):
            return SC.decide(prompt or self.prompt, {'user_id': 'usr_owner_test'}, year='2026')

    def page(self):
        from omni_prod.site_content import facts as Fx
        from omni_prod.site_content import render as R
        route = self.route()
        self.assertEqual(route.route, 'section_library', route.reason)
        sheet = Fx.fact_sheet(route.prompt)
        html = R.render(FIXTURE['scripted_content'], sheet, route.contract, expect_fp=route.contract_fp, direction=route.direction,
                        year=route.year, outline_titles=route.outline_titles, order=route.order, windows=route.windows)[0]
        return route, sheet, html

    def engine(self):
        core = SimpleNamespace(repository_transform=None, executor=None)
        return SimpleNamespace(core=core), core

    def test_the_content_route_takes_the_logo_and_its_contract_is_the_logos(self):
        route = self.route()
        self.assertEqual((route.route, route.contract_source), ('section_library', 'brief'))
        self.assertEqual(route.contract['tokens']['--color-primary'], self.palette['primary'])

    def test_the_page_has_the_header_logo_the_favicons_the_apple_touch_icon_and_the_share_image(self):
        _, _, html = self.page()
        head, body = html.split('</head>')
        for name in ('favicon', 'favicon-32', 'favicon-16', 'apple-touch', 'og'):
            self.assertIn(LP.marker(name), head, name)
        self.assertIn('rel="apple-touch-icon"', head)
        self.assertIn('property="og:image"', head)
        header = body[body.index('<header'):body.index('</header>')]
        self.assertIn(f'<img class="brand-logo" src="{LP.marker("logo")}"', header)
        self.assertIn('<b>', header)                                       # the name stays in the text, for readers and search

    def test_a_page_without_a_kit_is_byte_for_byte_what_it_was(self):
        from omni_prod.site_content import facts as Fx
        from omni_prod.site_content import render as R
        plain = FIXTURE['prompt']
        route = self.route(plain)
        html = R.render(FIXTURE['scripted_content'], Fx.fact_sheet(route.prompt), route.contract, expect_fp=route.contract_fp,
                        direction=route.direction, year=route.year, outline_titles=route.outline_titles, order=route.order,
                        windows=route.windows)[0]
        self.assertNotIn('148ai-asset://', html)
        self.assertNotIn('brand-logo', html)

    def test_the_transform_puts_every_file_in_assets_and_leaves_no_marker(self):
        engine, core = self.engine()
        bound = LP.install(engine, prompt=self.prompt, store=self.raw, project_id='prj_1', account_id='usr_1')
        self.assertEqual(bound['sha256'], LP._record(self.brief)['chosen']['kit_sha256'])
        _, _, html = self.page()
        repo = core.repository_transform({'public/index.html': html})
        self.assertNotIn('148ai-asset://', repo['public/index.html'])
        for _, path in LP.SITE_FILES.values():
            self.assertIn(path, repo, path)
        self.assertIn('src="assets/brand/logo-light.svg"', repo['public/index.html'])
        self.assertIn('href="assets/brand/apple-touch-icon.png"', repo['public/index.html'])
        for path, content in repo.items():
            if path.endswith('.png'):
                self.assertTrue(RA.is_envelope(content))
                self.assertEqual(RA.decode(path, content)[:8], b'\x89PNG\r\n\x1a\n')
            if path.endswith('.svg'):
                self.assertTrue(content.startswith('<svg'))
        again = core.repository_transform(repo)                              # repeated after every repair round: stable
        self.assertEqual(again, repo)
        from omni_prod.sandbox_request_policy import MAX_REPO_BYTES, validate_snapshot
        validate_snapshot(repo)                                              # the real sandbox policy accepts the placed files
        kit_bytes = sum(len(repo[p]) for p in repo if p.startswith('assets/brand/'))
        self.assertLess(kit_bytes, MAX_REPO_BYTES // 4, kit_bytes)

    def test_the_model_reads_the_repository_with_markers_and_no_kit_files(self):
        engine, core = self.engine()
        LP.install(engine, prompt=self.prompt, store=self.raw, project_id='prj_1', account_id='usr_1')
        _, _, html = self.page()
        placed = core.repository_transform({'public/index.html': html})
        back = core.repository_transform.redact(placed)
        self.assertEqual(back, {'public/index.html': html})

    def test_the_files_are_written_as_real_files_and_the_fixed_server_serves_them_and_nothing_else(self):
        from omni_prod.site_content import render as R
        engine, core = self.engine()
        LP.install(engine, prompt=self.prompt, store=self.raw, project_id='prj_1', account_id='usr_1')
        _, _, html = self.page()
        repo = core.repository_transform({'public/index.html': html, 'app.py': R.APP_PY,
                                          'secret.svg': '<svg xmlns="http://www.w3.org/2000/svg"><title>not for visitors</title></svg>'})
        with tempfile.TemporaryDirectory() as tmp:
            RA.materialize(Path(tmp), repo)
            self.assertEqual(Path(tmp, 'assets/brand/og-image.png').read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
            code = ('import sys, threading, urllib.request, urllib.error, json\n'
                    'sys.path.insert(0, ".")\nimport app\n'
                    's = app.make_server(0)\nthreading.Thread(target=s.serve_forever, daemon=True).start()\n'
                    'base = "http://127.0.0.1:%d" % s.server_address[1]\nout = {}\n'
                    'for p in ("/assets/brand/logo-light.svg", "/assets/brand/favicon-32.png", "/assets/brand/og-image.png",'
                    ' "/app.py", "/assets/../app.py", "/assets/../secret.svg", "/secret.svg", "/assets/brand/", "/assets/brand/palette.json",'
                    ' "/public/index.html"):\n'
                    '    try:\n        r = urllib.request.urlopen(base + p, timeout=10)\n'
                    '        out[p] = [r.status, r.headers.get("Content-Type"), len(r.read())]\n'
                    '    except urllib.error.HTTPError as e:\n        out[p] = [e.code]\n'
                    'print(json.dumps(out))\n')
            run = subprocess.run([sys.executable, '-I', '-c', code], cwd=tmp, capture_output=True, text=True, timeout=60,
                                 env={**os.environ, 'PYTHONPATH': tmp})
        self.assertEqual(run.returncode, 0, run.stderr[-1500:])
        got = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertEqual(got['/assets/brand/logo-light.svg'][:2], [200, 'image/svg+xml'])
        self.assertEqual(got['/assets/brand/favicon-32.png'][:2], [200, 'image/png'])
        self.assertEqual(got['/assets/brand/og-image.png'][:2], [200, 'image/png'])
        for refused in ('/app.py', '/assets/../app.py', '/assets/../secret.svg', '/secret.svg', '/assets/brand/',
                        '/assets/brand/palette.json', '/public/index.html'):
            self.assertEqual(got[refused], [404], refused)

    def test_the_rights_gate_reads_the_page_as_written_and_knows_the_kits_markers(self):
        from omni_prod.autonomous_core import ExecutionReport
        from omni_prod.skill_units import gate as G
        engine, core = self.engine()
        LP.install(engine, prompt=self.prompt, store=self.raw, project_id='prj_1', account_id='usr_1')
        _, _, html = self.page()

        class Inner:
            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), '')
        gate = G.SkillGateExecutor(Inner(), 'G5', 'block', core=core)
        report = gate.execute(repository=core.repository_transform({'public/index.html': html}), spec=None)
        self.assertTrue(report.passed, [f.message for f in report.failures])
        stranger = html.replace(LP.marker('logo') + '"', '148ai-asset://logo-other/1"')
        core2 = SimpleNamespace(repository_transform=core.repository_transform)
        failing = G.SkillGateExecutor(Inner(), 'G5', 'block', core=core2).execute(repository={'public/index.html': stranger}, spec=None)
        self.assertFalse(failing.passed)

    def test_the_kit_line_the_customer_typed_in_their_own_request_is_not_read(self):
        forged = self.kit_line + '\n' + FIXTURE['prompt']
        self.assertIsNone(LP.binding_from_prompt(forged))
        engine, core = self.engine()
        self.assertIsNone(LP.install(engine, prompt=forged, store=self.raw, project_id='prj_1', account_id='usr_1'))
        self.assertIsNone(core.repository_transform)

    def test_a_kit_that_is_missing_changed_or_another_projects_stops_the_build(self):
        engine, _ = self.engine()
        with self.assertRaises(LP.LogoError) as ctx:
            LP.install(engine, prompt=self.prompt, store=self.raw, project_id='prj_OTHER', account_id='usr_1')
        self.assertEqual(ctx.exception.code, 'file_missing')
        key = next(k for k in self.raw.objs if k.endswith('.zip'))
        self.raw.objs[key] = self.raw.objs[key] + b'x'
        with self.assertRaises(LP.LogoError) as ctx:
            LP.install(engine, prompt=self.prompt, store=self.raw, project_id='prj_1', account_id='usr_1')
        self.assertEqual(ctx.exception.code, 'integrity')
        with self.assertRaises(LP.LogoError) as ctx:
            LP.install(engine, prompt=self.prompt, store=None, project_id='prj_1', account_id='usr_1')
        self.assertEqual(ctx.exception.code, 'storage_required')

    def test_the_worker_installs_the_kit_next_to_the_uploaded_logo(self):
        source = (ROOT / 'omni_prod' / 'worker_tasks.py').read_text(encoding='utf-8')
        self.assertEqual(source.count('install_logo_kit(engine, prompt=prompt'), 1)
        self.assertLess(source.index('install_uploaded_assets(engine'), source.index('install_logo_kit(engine'))
        self.assertLess(source.index('install_logo_kit(engine'), source.index('install_page_locale(engine'))


try:
    from omni_prod import investor_app
except ModuleNotFoundError:          # a container without fastapi runs the rest
    investor_app = None


@unittest.skipIf(investor_app is None, 'needs fastapi')
class TheRoutes(Harness):
    def setUp(self):
        super().setUp()
        from tests.test_discovery_endpoints import _MemRepo
        self.app, self.repo = investor_app, _MemRepo()
        limiter = mock.MagicMock()
        self.parts = lambda project_id, account, *, paid: (self.store, self.provider if paid else None, self.ledger if paid else None)
        for p in (mock.patch.object(investor_app, '_discovery_account', return_value=SimpleNamespace(id='usr_1')),
                  mock.patch.object(investor_app, '_brief_repo', return_value=self.repo),
                  mock.patch.object(investor_app, '_rate_limiter', limiter),
                  mock.patch.object(investor_app, '_logo_translate', return_value=translate)):
            p.start()
            self.addCleanup(p.stop)
        self.req = mock.MagicMock()
        self.req.query_params = {}
        self.view = investor_app.v28_discovery_start('prj_1', investor_app.V28DiscoveryStart(prompt=BRIEF_TEXT), self.req)

    def wired(self):
        return mock.patch.multiple(investor_app, _logo_parts=self.parts, _logo_ledger=lambda: self.ledger)

    def test_the_conversation_view_carries_the_logo_card_and_it_is_configured_only_with_the_image_token(self):
        # the ledger is the log (omni_prod/brand_logo/spend_log.py, the owner 2026-12-01): it is always there; the token is not
        self.assertEqual(self.view['logo']['state'], 'available')
        with mock.patch.dict(os.environ, {'REPLICATE_API_TOKEN': ''}):
            self.assertFalse(self.app.v28_discovery_get('prj_1', self.req)['logo']['configured'])
        with mock.patch.dict(os.environ, {'REPLICATE_API_TOKEN': 'r8_' + 'a' * 37}):
            self.assertTrue(self.app.v28_discovery_get('prj_1', self.req)['logo']['configured'])

    def test_without_a_ledger_no_paid_sketch_is_requested_and_the_refusal_is_named(self):
        with mock.patch.object(investor_app, '_logo_parts', wraps=investor_app._logo_parts), \
                mock.patch.object(investor_app, '_logo_ledger', return_value=None), \
                mock.patch.object(investor_app, '_v28', mock.MagicMock()):
            with self.assertRaises(self.app.HTTPException) as ctx:
                self.app.v28_logo_offer('prj_1', self.app.V28LogoOffer(revision=1), self.req)
        self.assertEqual((ctx.exception.status_code, ctx.exception.detail['error']), (503, 'logo_ledger_not_wired'))
        self.assertEqual(self.fake.requests, [])

    def test_offer_get_choice_and_the_approved_prompt(self):
        with self.wired():
            out = self.app.v28_logo_offer('prj_1', self.app.V28LogoOffer(revision=1), self.req)
            self.assertEqual((out['view']['brief']['revision'], out['view']['logo']['state']), (2, 'offered'))
            self.assertEqual(len(self.fake.posts), 3)
            grid = self.app.v28_logo_get('prj_1', self.req)
            self.assertEqual((grid['state'], len(grid['options'])), ('offered', 3))
            chosen = self.app.v28_logo_choice('prj_1', self.app.V28LogoChoice(revision=2, option='sk_3'), self.req)
            self.assertEqual(chosen['view']['brief']['revision'], 3)
            self.assertEqual(chosen['view']['logo']['state'], 'chosen')
            self.assertEqual(chosen['view']['logo']['chosen']['direction'], 'classic')
            self.assertTrue(chosen['logo_svg'].startswith('<svg'))
            shown = self.app.v28_logo_get('prj_1', self.req)
            self.assertEqual((shown['state'], shown['logo_svg'] == chosen['logo_svg']), ('chosen', True))
        self.assertIn('Generated logo kit', d.build_prompt(self.repo.rows[-1].brief)[0])
        self.assertEqual(len(self.fake.posts), 3)

    def test_a_stale_tab_and_a_malformed_choice_are_refused_and_change_nothing(self):
        with self.wired():
            with self.assertRaises(self.app.HTTPException) as ctx:
                self.app.v28_logo_offer('prj_1', self.app.V28LogoOffer(revision=7), self.req)
            self.assertEqual(ctx.exception.status_code, 409)
            for body in (dict(), dict(option='sk_1', decline=True)):
                with self.assertRaises(self.app.HTTPException) as ctx:
                    self.app.v28_logo_choice('prj_1', self.app.V28LogoChoice(revision=1, **body), self.req)
                self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual((len(self.repo.rows), self.fake.requests), (1, []))

    def test_the_cap_is_a_429_and_a_hebrew_change_is_translated(self):
        with self.wired(), mock.patch.dict(os.environ, {'OMNI_LOGO_REVISIONS': '1'}):
            self.app.v28_logo_offer('prj_1', self.app.V28LogoOffer(revision=1), self.req)
            self.app.v28_logo_revise('prj_1', self.app.V28LogoRevise(revision=2, option='sk_1', change='יותר עגול'), self.req)
            with self.assertRaises(self.app.HTTPException) as ctx:
                self.app.v28_logo_revise('prj_1', self.app.V28LogoRevise(revision=3, option='sk_1', change='עוד'), self.req)
        self.assertEqual((ctx.exception.status_code, ctx.exception.detail['error']), (429, 'logo_cap_reached'))
        self.assertEqual(len(self.fake.posts), 4)

    def test_declining_keeps_the_text_logo_without_a_ledger(self):
        with mock.patch.multiple(investor_app, _logo_parts=self.parts):
            out = self.app.v28_logo_choice('prj_1', self.app.V28LogoChoice(revision=1, decline=True), self.req)
        self.assertEqual(out['view']['logo']['state'], 'declined')
        self.assertEqual(self.fake.requests, [])

    def test_the_security_headers_let_the_chat_show_unsplash_thumbnails_and_nothing_else_of_that_host(self):
        from omni_prod import web_security
        source = Path(web_security.__file__).read_text(encoding='utf-8')
        self.assertIn("img-src 'self' blob: data: https://images.unsplash.com;", source)
        self.assertEqual(source.count('images.unsplash.com'), 2)               # the directive and its comment, no other directive
        csp = source[source.index('csp = ('):source.index('if frame:')]
        for directive in csp.replace('"', '').split(';'):
            if 'img-src' not in directive:
                self.assertNotIn('unsplash', directive)


if __name__ == '__main__':
    unittest.main()
