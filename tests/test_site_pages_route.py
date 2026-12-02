"""The content route builds a site of pages (the owner, 2026-12-01: "חלונות, דפים, סדר"; OMNI_SITE_PAGES).

The real route, the real section library, the real validator and gates, the real fixed server and tests of the built
site; only the model gateway is scripted (AGENTS.md rule 2). The brief is the owner's production row (bld_b0eb47a5), its
sections not listed, so the page plan is the route's.

  the flag       off | on, default off, any other value raises; off, the route records nothing about pages and writes the
                 files it always wrote
  the build      one model call writes one document; the platform renders every page of the plan, the fixed server serves
                 them, the manifest asserts each fact on the page that shows it, and the site's own tests pass against
                 the running server
  the gate       a site that is not its plan stops the build before the sandbox, and fails any later round, by name
  the repair     a copy repair re-renders every page and keeps the site's pages
  the request    separate pages as such stay on the route; a page per item, one page and the customer's own outline do not
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_site_content_agents import NO_OUTLINE as PLAIN_REQUEST, OWNER, Passing, routed
from tests.test_site_content_engine import BAD_PATH, BAD_TEXT, CONTENT, GOOD_TEXT, PROMPT, ScriptedGateway

from omni_prod import section_library as L
from omni_prod import site_content
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.site_content import agents as A
from omni_prod.site_content import one_page
from omni_prod.site_content import render as R

ON = {'OMNI_SITE_PAGES': 'on'}
# a request that warrants pages: the owner, 2026-12-01 -- pages only when the customer asks for a catalogue or several pages
ASKS = 'אני רוצה קטלוג של השירותים באתר.'
NO_OUTLINE = PLAIN_REQUEST.replace('--- Approved project brief', ASKS + '\n--- Approved project brief', 1)
NAVS = (('services', 'תחומי התמחות'), ('about', 'על המשרד'), ('process', 'איך זה עובד'), ('faq', 'שאלות נפוצות'),
        ('contact', 'צור קשר'))
FILES = ['index.html', 'services.html', 'about.html', 'contact.html']


def document():
    content = json.loads(json.dumps(CONTENT))
    for key, nav in NAVS:
        content['sections'][key]['nav'] = nav
    content['sections']['cta'] = {'title': 'נשמח לעזור בדיני עבודה'}
    return content


def generate(env=ON, content=None, prompt=NO_OUTLINE):
    gw = ScriptedGateway(content=content or document())
    engine = routed(gw, prompt=prompt, **env)
    patches = engine.generator.generate(engine.architect.create_spec(prompt))
    return gw, engine, {p.path: p.content for p in patches}


class TheFlag(unittest.TestCase):
    def test_default_off_and_any_other_value_raises(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OMNI_SITE_PAGES', None)
            self.assertEqual(site_content.site_pages_mode(), 'off')
        with mock.patch.dict(os.environ, {'OMNI_SITE_PAGES': 'yes'}):
            with self.assertRaises(ValueError):
                site_content.site_pages_mode()
            with self.assertRaises(ValueError):                    # never a build that silently took a default
                site_content.decide(NO_OUTLINE, OWNER, year='2026')

    def test_off_the_route_records_nothing_about_pages_and_writes_the_files_it_always_wrote(self):
        _, engine, files = generate(env={})
        self.assertIsNone(engine.site_route.site_kind)
        self.assertNotIn('site_kind', engine.site_route.to_dict())
        self.assertNotIn('site', engine.site_report)
        self.assertEqual(sorted(p for p in files if p.endswith('.html')), ['public/index.html', 'public/legal.html'])
        self.assertEqual(files['app.py'], R.APP_PY)
        self.assertEqual(files['tests/test_site.py'], R.TEST_SITE)
        self.assertNotIn('pages', json.loads(files['content/facts.json']))
        self.assertNotIn('site', json.loads(files['content/site.json'])['binds'])
        self.assertEqual([s['id'] for s in json.loads(files['.omni/project.json'])['web_saas_acceptance']['personas'][0]['steps']],
                         ['S1', 'S2', 'S3'])
        for mark in ('is-current', 'menu--sheet', 'data-site=', 'page-name'):
            self.assertNotIn(mark, files['public/index.html'])

    def test_on_and_off_render_the_same_home_page_for_a_site_of_one_page(self):
        # a business whose words ask for one page: the flag on changes nothing in what is served
        prompt = NO_OUTLINE.replace('אתר תדמית', 'אתר תדמית, דף נחיתה', 1)
        self.assertIn('דף נחיתה', prompt)
        _, off, files_off = generate(env={}, prompt=prompt)
        _, on, files_on = generate(prompt=prompt)
        self.assertEqual(on.site_route.site_kind, 'landing')
        self.assertEqual(files_on['public/index.html'], files_off['public/index.html'])
        self.assertEqual(files_on['app.py'], files_off['app.py'])
        self.assertEqual(on.site_report['site']['pages'], None)
        self.assertEqual(on.site_report['site']['one_page'], 'the landing kind is one page')


class OnlyWhenTheRequestWarrantsPages(unittest.TestCase):
    """The owner, 2026-12-01: OMNI_SITE_PAGES=on builds pages only for a request that asks for a catalogue or several
    pages; a simple site stays the one page it always was."""

    def decide(self, prompt):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', **ON}):
            return site_content.decide(prompt, OWNER, year='2026')

    def test_a_simple_request_keeps_one_page_with_the_flag_on(self):
        self.assertNotIn('קטלוג', PLAIN_REQUEST)
        route = self.decide(PLAIN_REQUEST)
        self.assertEqual((route.route, route.site_kind), ('section_library', 'landing'))
        self.assertIn('neither a catalogue nor several pages', route.site_why)

    def test_a_catalogue_or_several_pages_get_pages(self):
        for words in ('אני רוצה קטלוג מוצרים.', 'we need a product catalog.', 'אני רוצה אתר מרובה דפים.'):
            prompt = PLAIN_REQUEST.replace('--- Approved project brief', words + '\n--- Approved project brief', 1)
            route = self.decide(prompt)
            self.assertEqual((route.route, route.site_kind), ('section_library', 'office'), words)

    def test_asking_for_one_page_beats_a_catalogue_word(self):
        prompt = PLAIN_REQUEST.replace('--- Approved project brief', 'קטלוג, אבל דף נחיתה אחד בלבד.\n--- Approved project brief', 1)
        self.assertEqual(self.decide(prompt).site_kind, 'landing')

    def test_the_site_built_for_a_simple_request_is_one_page(self):
        _, engine, files = generate(prompt=PLAIN_REQUEST)
        self.assertEqual(engine.site_route.site_kind, 'landing')
        self.assertIsNone(engine.site_report['site']['pages'])
        self.assertEqual(sorted(p for p in files if p.endswith('.html')), ['public/index.html', 'public/legal.html'])  # the legal page is every site's


class TheBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gw, cls.engine, cls.files = generate()

    def test_one_model_call_and_every_page_of_the_plan(self):
        self.assertEqual(self.gw.roles(), ['content'])                 # the pages cost no model call
        self.assertEqual(self.engine.site_route.site_kind, 'office')
        site = self.engine.site_report['site']
        self.assertEqual([p['file'] for p in site['pages']], FILES)
        self.assertEqual(site['structure']['findings'], [])
        self.assertEqual(sorted(p for p in self.files if p.endswith('.html')),
                         sorted(['public/' + f for f in FILES] + ['public/legal.html']))
        self.assertEqual(json.loads(self.files['content/facts.json'])['pages'], FILES)
        self.assertEqual(json.loads(self.files['content/site.json'])['binds']['site'], 'office')

    def test_the_fixed_server_serves_exactly_the_sites_pages(self):
        app = self.files['app.py']
        self.assertIn('PAGES = {"/": "index.html", "/index.html": "index.html", "/legal.html": "legal.html", '
                      '"/services.html": "services.html", "/about.html": "about.html", "/contact.html": "contact.html"}\n', app)
        self.assertEqual(app.replace(', "/services.html": "services.html", "/about.html": "about.html", '
                                     '"/contact.html": "contact.html"', ''), R.APP_PY)          # nothing else changed

    def test_the_manifest_asserts_each_fact_on_the_first_page_that_shows_it(self):
        steps = json.loads(self.files['.omni/project.json'])['web_saas_acceptance']['personas'][0]['steps']
        self.assertEqual([(s['id'], s['path']) for s in steps],
                         [('S1', '/'), ('S2', '/'), ('S3', '/'), ('P1', '/services.html'), ('P2', '/about.html'),
                          ('P3', '/contact.html')])
        asserted = [t for s in steps if s['kind'] == 'data_read' for t in s['expect_text_contains']]
        one_page = json.loads(R.project_json(self.engine.site_sheet, [], self.engine.site_route.contract))
        every = one_page['web_saas_acceptance']['personas'][0]['steps'][0]['expect_text_contains']
        self.assertEqual(sorted(set(asserted)), sorted(set(every)))    # no fact is asserted less than on one page
        for s in steps:
            html = self.files['public/' + (s['path'].lstrip('/') or 'index.html')]
            self.assertEqual([t for t in s.get('expect_text_contains', ()) if t not in html], [], s['id'])

    def test_a_fact_on_no_page_of_the_site_raises(self):
        pages = {f: self.files['public/' + f] for f in FILES}
        pages = {f: html.replace('03-5551234', '03-0000000') for f, html in pages.items()}
        with self.assertRaises(R.SiteRenderDefect) as caught:
            R.project_json(self.engine.site_sheet, [], self.engine.site_route.contract, pages)
        self.assertIn('on no page of the site', str(caught.exception))

    def test_the_sites_own_tests_pass_against_its_running_server(self):
        with tempfile.TemporaryDirectory() as d:
            for path, text in self.files.items():
                target = Path(d, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding='utf-8')
            run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'tests'], cwd=d,
                                 capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout[-1500:] + run.stderr[-500:])
        self.assertIn('9 passed', run.stdout)                         # the seven of a one-page site and the two of a site

    def test_the_sites_own_tests_fail_when_a_page_is_not_served(self):
        with tempfile.TemporaryDirectory() as d:
            for path, text in self.files.items():
                if path == 'public/about.html':
                    continue
                target = Path(d, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding='utf-8')
            run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'tests'], cwd=d,
                                 capture_output=True, text=True, timeout=120)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('404', run.stdout)

    def test_the_legal_page_reads_what_the_site_collects_from_every_page(self):
        legal = json.loads(self.files['content/legal.json'])
        self.assertNotIn('<form', self.files['public/index.html'])     # the form is on the contact page
        self.assertIn('<form', self.files['public/contact.html'])
        self.assertTrue(legal['collects']['form'])
        self.assertIn('href="legal.html"', self.files['public/about.html'])

    def test_the_parts_ledger_claims_every_page_of_the_site_and_says_a_missing_or_unlisted_one(self):
        from omni_prod import part_ledger as PL

        def unresolved(files):
            return {u['path']: u['reason'] for u in PL.ledger(files)['unresolved'] if u['path'].startswith('public/')}
        self.assertEqual(unresolved(self.files), {})
        missing = {p: t for p, t in self.files.items() if p != 'public/about.html'}
        self.assertEqual(unresolved(missing), {'public/about.html': 'the section_library/1 route lists this page of the site and it is missing'})
        self.assertEqual(unresolved({**self.files, 'public/blog.html': '<html></html>'}),
                         {'public/blog.html': 'no producer the ledger knows writes this file'})

    def test_every_gate_of_the_pre_pass_judged_every_page(self):
        from omni_prod.skill_units import gate as G
        seen = []
        real = G.check

        def check(gate, repository, *a, **k):
            seen.append((gate, sorted(repository)))
            return real(gate, repository, *a, **k)
        with mock.patch.object(G, 'check', check):
            generate()
        self.assertEqual({g for g, _ in seen}, set(A.PREPASS_GATES))
        self.assertTrue(all(pages == sorted('public/' + f for f in FILES) for _, pages in seen), seen[:2])


class TheGate(unittest.TestCase):
    def test_a_site_that_is_not_its_plan_stops_the_build_before_the_sandbox(self):
        real = L.site_links

        def lossy(site):                                           # the menu loses its last page
            return real({**site, 'pages': site['pages'][:-1]})
        with mock.patch.object(L, 'site_links', lossy):
            with self.assertRaises(A.SiteRenderDefect) as caught:
                generate()
        self.assertIn("the site's structure is not its plan", str(caught.exception))
        self.assertIn('the header links', str(caught.exception))

    def chain(self, repository, engine):
        class Inner:
            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), 'ok', tests_executed=8)
        core = SimpleNamespace(site_report=engine.site_report, site_route=engine.site_route,
                               site_rendered=engine.core.site_rendered if hasattr(engine, 'core') else engine.site_rendered,
                               site_legal_written=engine.site_legal_written)
        return A.SiteParityExecutor(Inner(), core, 'warn').execute(repository=repository, spec=None), core

    def test_every_round_a_missing_page_or_link_fails_by_name(self):
        _, engine, files = generate()
        report, core = self.chain(dict(files), engine)
        self.assertTrue(report.passed, [f.message for f in report.failures])
        self.assertEqual(core.site_report['site']['structure_last_round']['findings'], [])
        self.assertEqual(core.site_report['parity']['findings'], [])            # the site's pages are not "other documents"
        broken = {p: t for p, t in files.items() if p != 'public/services.html'}
        report, _ = self.chain(broken, engine)
        self.assertFalse(report.passed)
        self.assertEqual({f.acceptance_id for f in report.failures}, {'gate-SITE_STRUCTURE'})
        self.assertIn('services.html: the plan has this page and the site does not', [f.message for f in report.failures])

    def test_a_page_the_plan_does_not_have_is_still_another_document(self):
        _, engine, files = generate()
        report, _ = self.chain({**files, 'public/blog.html': '<html></html>'}, engine)
        self.assertFalse(report.passed)
        self.assertIn('blog.html: the site has this page and the plan does not', [f.message for f in report.failures])

    def test_the_gates_failure_is_the_platforms(self):
        from omni_prod.site_content import owners as O
        self.assertEqual(O.owner_of(A.STRUCTURE_ID), 'platform')


class TheRepair(unittest.TestCase):
    def test_a_copy_repair_rewrites_every_page_that_shows_the_copy_and_keeps_the_sites_pages(self):
        from omni_prod.skill_units.gate import SkillGateExecutor
        content = A.set_path(document(), BAD_PATH, BAD_TEXT)           # the second service: the home teaser and its page
        gw = ScriptedGateway(content=content, rewrites=[{BAD_PATH: GOOD_TEXT}])
        with mock.patch.dict(os.environ, {'OMNI_GATE_HE': 'warn'}):    # the pre-pass records it, the chain blocks
            engine = routed(gw, prompt=NO_OUTLINE, executor=SkillGateExecutor(Passing(), 'HE', 'block'), **ON)
            result = engine.build(NO_OUTLINE)
        self.assertEqual((result.status, result.repair_rounds), ('ready', 1))
        for f in ('index.html', 'services.html'):
            self.assertIn(GOOD_TEXT, result.repository['public/' + f], f)
            self.assertNotIn(BAD_TEXT, result.repository['public/' + f], f)
        self.assertEqual(sorted(p for p in result.repository if p.endswith('.html')),
                         sorted(['public/' + f for f in FILES] + ['public/legal.html']))
        self.assertEqual(engine.site_report['site']['structure']['findings'], [])


class TheRequest(unittest.TestCase):
    def decide(self, extra, **env):
        prompt = NO_OUTLINE.replace('--- Approved project brief', extra + '\n--- Approved project brief', 1)
        self.assertIn(extra, prompt)
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', **env}):
            return site_content.decide(prompt, OWNER, year='2026')

    def test_separate_pages_as_such_stay_on_the_route_only_with_the_flag_on(self):
        off = self.decide('אני רוצה אתר עם כמה עמודים.')
        self.assertEqual(off.route, 'legacy')
        self.assertIn('separate_pages', off.reason)
        on = self.decide('אני רוצה אתר עם כמה עמודים.', **ON)
        self.assertEqual((on.route, on.site_kind), ('section_library', 'office'))

    def test_a_page_for_each_item_is_still_beyond_the_sites_pages(self):
        route = self.decide('אני רוצה עמוד נפרד לכל שירות.', **ON)
        self.assertEqual(route.route, 'legacy')
        self.assertIn('separate_pages', route.reason)
        self.assertEqual(one_page.page_per_item('אני רוצה עמוד נפרד לכל שירות.'), 'עמוד נפרד לכל שירות')
        self.assertEqual(one_page.page_per_item('a page for each product, please'), 'page for each')
        self.assertIsNone(one_page.page_per_item('אני רוצה אתר עם כמה עמודים. גם עמודים נפרדים זה בסדר.'))
        self.assertIsNone(one_page.page_per_item('we want multiple pages'))
        self.assertIsNone(one_page.page_per_item('בלי עמוד נפרד לכל שירות'))          # negated

    def test_the_customers_own_outline_keeps_the_one_page(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_LIBRARY': 'on', **ON}):
            route = site_content.decide(PROMPT, OWNER, year='2026')
        self.assertEqual((route.route, route.site_kind), ('section_library', 'landing'))
        self.assertEqual(route.site_why, "the customer's own outline is the page")


if __name__ == '__main__':
    unittest.main()
