"""Warehouse 127, the pre-merge review of #568 (findings B1, I1-I6, N1, N2): what the public legal page says is true of the
build, the owner's questions stay on the owner's side with their disclaimer, the new check has an owner and customer words,
and the review's page fallback spares only a legal page this engine wrote. Real code throughout: the real fixed server, the
real section library, the real owner table and word table, the real parity executor."""
import copy
import json
import os
import unittest
from unittest import mock

from omni_prod import build_announcement as BA
from omni_prod import gate_words as GW
from omni_prod import section_library as L
from omni_prod import skills_runtime as SR
from omni_prod.section_library import demo_law_firm as DEMO
from omni_prod.site_content import legal as LG
from omni_prod.site_content import owners as O
from omni_prod.site_content import render as R
from tests.test_domain_legal_127 import DOMAINS, FORM_PAGE, _contract_and_content


def home(topics=True, whatsapp=True):
    contract, c = _contract_and_content()
    if not topics:
        c['contact']['topics'] = []
    if not whatsapp:
        c['whatsapp'] = None
    return L.page(c, contract)[0], contract, c


class ThePrivacySectionIsTrueOfTheRenderedPage(unittest.TestCase):
    def text(self, html):
        c = _contract_and_content()[1]
        return ' '.join(LG.document(DOMAINS['lawyer'], c, html)['sections'][0]['paragraphs'])

    def test_it_lists_the_fields_the_form_renders_and_the_topic_only_when_there_are_topics(self):
        with_topics, without, none = home(True)[0], home(False)[0], home(whatsapp=False)[0]
        self.assertEqual(LG.collects(with_topics)['form_fields'], ['name', 'phone', 'topic', 'message'])
        self.assertEqual(LG.collects(without)['form_fields'], ['name', 'phone', 'message'])
        self.assertEqual(LG.collects(none)['form_fields'], [])
        self.assertIn('השדות בטופס: שם מלא, טלפון, נושא הפנייה, כמה מילים על הפנייה.', self.text(with_topics))
        self.assertIn('השדות בטופס: שם מלא, טלפון, כמה מילים על הפנייה.', self.text(without))
        self.assertNotIn('נושא הפנייה', self.text(without))

    def test_a_field_with_no_words_raises_instead_of_being_dropped(self):
        page = '<form data-wa="https://wa.me/1"><input name="secret_id"></form>'
        with self.assertRaises(LG.LegalNotBuilt):
            LG.collects(page)

    def test_it_says_that_google_fonts_send_the_visitors_address_to_google_when_the_page_loads_them(self):
        html = home()[0]
        self.assertIn('fonts.googleapis.com', html)                      # the library really loads them
        self.assertTrue(LG.collects(html)['google_fonts'])
        said = self.text(html)
        self.assertIn('Google Fonts', said)
        self.assertIn('כתובת הרשת של המבקר נשלחת אליהם', said)

    def test_it_does_not_mention_google_when_the_page_loads_nothing_from_google(self):
        html = home()[0].replace('fonts.googleapis.com', 'x.invalid').replace('fonts.gstatic.com', 'y.invalid')
        self.assertFalse(LG.collects(html)['google_fonts'])
        self.assertNotIn('Google', self.text(html))

    def test_the_legal_page_loads_the_same_fonts_the_home_page_does(self):
        html, contract, c = home()
        page = LG.files(DOMAINS['lawyer'], c, html, contract)[LG.LEGAL_PAGE]
        self.assertEqual('fonts.googleapis.com' in page, LG.collects(html)['google_fonts'])

    def test_it_says_nothing_about_a_company_number(self):
        c = _contract_and_content()[1]
        doc = json.dumps(LG.document(DOMAINS['lawyer'], c, home()[0]), ensure_ascii=False)
        for word in ('עוסק', 'לא נמסר', 'ח.פ', 'חברה'):
            self.assertNotIn(word, doc)


class TheAccessibilityStatementClaimsOnlyWhatBlocked(unittest.TestCase):
    def built(self, mode):
        html, contract, c = home()
        with mock.patch.dict(os.environ, {'OMNI_GATE_G3': mode}):
            doc = LG.document(DOMAINS['lawyer'], c, html)
            files = LG.files(DOMAINS['lawyer'], c, html, contract)
        return doc['sections'][2], files

    def test_with_gate_g3_in_block_mode_it_names_the_checks_and_what_was_not_checked(self):
        s, files = self.built('block')
        self.assertIn('המסירה נעצרת אם אחת מהן נכשלת', s['paragraphs'][0])
        self.assertEqual(s['items'][:-1], list(LG.ACCESSIBILITY_CHECKS.values()))
        self.assertEqual(LG.summary(DOMAINS['lawyer'], files)['accessibility_checks'], sorted(LG.ACCESSIBILITY_CHECKS))

    def test_in_warn_or_off_mode_it_claims_no_check_and_the_evidence_lists_none(self):
        for mode in ('warn', 'off'):
            with self.subTest(mode):
                s, files = self.built(mode)
                self.assertNotIn('items', s)
                text = ' '.join(s['paragraphs'])
                self.assertIn('לא טוען שנגישות האתר נבדקה', text)
                self.assertNotIn('עובר', text)
                self.assertNotIn('טקסט חלופי', files[LG.LEGAL_PAGE])
                self.assertEqual(LG.summary(DOMAINS['lawyer'], files)['accessibility_checks'], [])

    def test_the_default_mode_of_g3_is_block_so_the_claim_follows_the_gates_own_default(self):
        from omni_prod.skill_units import gate
        with mock.patch.dict(os.environ):
            os.environ.pop('OMNI_GATE_G3', None)
            self.assertEqual(gate.mode('G3'), 'block')
            html, contract, c = home()
            self.assertIn('items', LG.document(DOMAINS['lawyer'], c, html)['sections'][2])


class TheFormTextSaysWhereTheVisitorsWordsGo(unittest.TestCase):
    def text(self):
        html, contract, c = home()
        return ' '.join(LG.document(DOMAINS['lawyer'], c, html)['sections'][0]['paragraphs'])

    def test_it_says_plainly_that_pressing_send_hands_the_fields_to_whatsapp_meta_in_the_link(self):
        said = self.text()
        self.assertIn('וואטסאפ (שירות של חברת Meta)', said)
        self.assertIn('נשלח אליו בכתובת הקישור', said)
        self.assertIn('גם בלי JavaScript', said)

    def test_what_it_says_is_what_the_library_form_does(self):
        html = home()[0]
        self.assertIn('window.location.href=f.dataset.wa+"?text="+encodeURIComponent(t)', html)
        self.assertIn('method="get" data-wa="https://wa.me/', html)

    def test_the_public_text_speaks_about_this_site_and_gives_no_advice_to_the_owner(self):
        html, contract, c = home()
        doc = LG.document(DOMAINS['lawyer'], c, html)
        public = json.dumps(doc, ensure_ascii=False)
        for said in ('טיוטה', 'עורך דין', 'שווה לעבור', 'בדקנו', 'נמסר לנו'):
            self.assertNotIn(said, public)
        self.assertIn(LG.OWNER_NOTE, json.dumps(LG.owner_questions(DOMAINS['lawyer']), ensure_ascii=False))
        self.assertIn('באתר הזה', public)


class TheOwnersQuestionsStayOnTheOwnersSide(unittest.TestCase):
    def test_the_evidence_carries_them_with_the_disclaimer_and_says_they_are_not_on_the_public_page(self):
        html, contract, c = home()
        files = LG.files(DOMAINS['lawyer'], c, html, contract)
        ev = LG.summary(DOMAINS['lawyer'], files)
        self.assertIs(ev['questions_on_public_page'], False)
        self.assertIn('read no statute', ev['owner_questions']['disclaimer'])
        self.assertEqual(ev['owner_questions']['file'], LG.LEGAL_JSON)
        said = [i for g in ev['owner_questions']['groups'] for i in g['items']]
        self.assertEqual(len(said), ev['questions'])
        self.assertGreater(len(said), 10)
        for item in said:
            self.assertNotIn(L.e(item), files[LG.LEGAL_PAGE])

    def test_no_text_on_the_owners_side_says_or_implies_a_check_against_the_law(self):
        d = LG.owner_questions(DOMAINS['lawyer'])
        self.assertIn('nothing here was checked against any law', d['disclaimer'])
        self.assertTrue(d['copy_text'].startswith(d['disclaimer']))
        self.assertNotIn('verified by', d['copy_text'].lower())

    def test_the_public_leads_say_nothing_about_questions_or_verification(self):
        html, contract, c = home()
        doc = LG.document(DOMAINS['lawyer'], c, html)
        public = json.dumps(doc, ensure_ascii=False)
        for word in ('not verified', 'שאלות לעורך', 'נבדק מול חוק', 'questions'):
            self.assertNotIn(word, public)


class TheNewGateHasAnOwnerAndCustomerWords(unittest.TestCase):
    def failures(self):
        """The real chain: the parity executor on a repository that lost its legal page."""
        from omni_prod.autonomous_core import ExecutionReport
        from omni_prod.site_content import Route
        from omni_prod.site_content import agents as A
        html, contract, c = home()
        files = LG.files(DOMAINS['lawyer'], c, html, contract)
        repo = {'public/index.html': f'<a href="{LG.HREF}">x</a>', **{k: v for k, v in files.items() if k != LG.LEGAL_PAGE}}

        class Inner:
            def execute(self, *, repository, spec):
                return ExecutionReport(True, (), '')

        class Core:
            site_route = Route('section_library', 'x', domain='lawyer')
            site_report = {}
        report = A.SiteParityExecutor(Inner(), Core, 'warn').execute(repository=repo, spec=None)
        self.assertFalse(report.passed)
        return report.failures

    def test_the_failure_the_chain_raises_has_an_owner(self):
        failures = self.failures()
        self.assertEqual({f.acceptance_id for f in failures}, {'gate-SITE_LEGAL'})
        self.assertEqual(O.owner_of('gate-SITE_LEGAL'), 'platform')

    def test_the_failure_the_chain_raises_has_customer_words_in_every_language_and_the_announcement_says_them(self):
        failures = [{'acceptance_id': f.acceptance_id, 'message': f.message} for f in self.failures()]
        keys = GW.findings(failures)                                       # raises NoWords without words
        self.assertEqual(keys, ['gate-SITE_LEGAL'])
        for lang in ('he', 'en', 'ar'):
            words = GW.words('gate-SITE_LEGAL', lang)
            msg = BA.message_for(build_id='bld_1', error_code='verification_failed', billing=None, lang=lang,
                                 findings=keys)['content']
            self.assertIn(words['what'], msg)


class TheCustomerWordsOfTheLegalGateSayItIsOursToFix(unittest.TestCase):
    def test_the_failure_is_deterministic_so_no_language_says_to_try_again(self):
        for lang, retry in (('he', 'לנסות שוב'), ('en', 'try again'), ('ar', 'المحاولة مرة أخرى')):
            with self.subTest(lang):
                w = GW.words('gate-SITE_LEGAL', lang)
                self.assertNotIn(retry, w['next'])
                self.assertNotIn(retry, w['what'] + w['why'])
        self.assertIn('אנחנו מתקנים אותה בצד שלנו', GW.words('gate-SITE_LEGAL', 'he')['next'])
        self.assertIn('We are fixing it on our side', GW.words('gate-SITE_LEGAL', 'en')['next'])
        self.assertIn('نصلحه من جانبنا', GW.words('gate-SITE_LEGAL', 'ar')['next'])


class TheRepositoryCarriesNoStrayArtifact(unittest.TestCase):
    def test_no_font_range_notices_file_is_committed(self):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        tracked = subprocess.run(['git', 'ls-files', 'font-range-notices.txt'], cwd=root, capture_output=True, text=True).stdout
        self.assertEqual(tracked.strip(), '')           # a committed empty file made browser-python print "0 difference(s)"


class TheReviewsPageFallbackSparesOnlyTheTextThisBuildsRouteWrote(unittest.TestCase):
    def repo(self):
        html, contract, c = home()
        return {'public/index.html': '<html>home</html>', **LG.files(DOMAINS['lawyer'], c, html, contract)}

    def ctx(self, repo):
        import hashlib
        return {'engine_written': {LG.LEGAL_PAGE: hashlib.sha256(repo[LG.LEGAL_PAGE].encode()).hexdigest()}}

    def pages(self, repo, ctx=None):
        return sorted(SR._pages(repo, ctx or {}))

    def test_the_page_the_route_recorded_is_left_out(self):
        repo = self.repo()
        self.assertEqual(self.pages(repo, self.ctx(repo)), ['public/index.html'])

    def test_with_no_record_of_the_route_nothing_is_spared_whatever_the_files_say(self):
        repo = self.repo()                                   # the legacy route, or the flag off: no engine_written at all
        self.assertEqual(self.pages(repo), ['public/index.html', LG.LEGAL_PAGE])
        self.assertEqual(self.pages(repo, {'engine_written': {}}), ['public/index.html', LG.LEGAL_PAGE])
        self.assertEqual(self.pages(repo, {'engine_written': None}), ['public/index.html', LG.LEGAL_PAGE])

    def test_a_forged_repository_cannot_hide_a_page_by_copying_the_engines_files(self):
        forged = {'public/index.html': '<html>home</html>',
                  LG.LEGAL_PAGE: '<html data-148-kit="section-library/2"><body><script>alert(1)</script></body></html>',
                  LG.LEGAL_JSON: json.dumps({'written_by': 'omni_prod.site_content.legal', 'domain': 'lawyer'})}
        self.assertEqual(self.pages(forged), ['public/index.html', LG.LEGAL_PAGE])
        real = self.repo()
        self.assertEqual(self.pages(forged, self.ctx(real)), ['public/index.html', LG.LEGAL_PAGE])   # another text: judged

    def test_a_page_edited_after_the_route_wrote_it_is_judged(self):
        repo = self.repo()
        ctx = self.ctx(repo)
        repo[LG.LEGAL_PAGE] += '<!-- edited -->'
        self.assertEqual(self.pages(repo, ctx), ['public/index.html', LG.LEGAL_PAGE])

    def test_a_captured_page_is_still_the_only_page_judged(self):
        repo = self.repo()
        ctx = {**self.ctx(repo), 'rendered_pages': {'/': '<html>x</html>'}}
        self.assertEqual(sorted(SR._pages(repo, ctx)), ['(served page /)'])

    def test_the_review_hands_the_routes_record_in_and_only_on_the_library_route(self):
        from omni_prod.product_review import ProductReviewExecutor
        review = ProductReviewExecutor(object(), request_text='x')
        self.assertNotIn('engine_written', review._context(None))
        review.engine_written = lambda: {LG.LEGAL_PAGE: 'abc'}
        self.assertEqual(review._context(None)['engine_written'], {LG.LEGAL_PAGE: 'abc'})


class TheScriptIsTheRoutesNotAGuess(unittest.TestCase):
    def test_the_render_step_passes_the_routes_script_on_and_a_script_with_no_words_is_a_platform_defect(self):
        from omni_prod.site_content.render import SiteRenderDefect
        html, contract, c = home()
        doc = {'name': 'x'}
        with mock.patch.object(R, 'to_library', return_value=copy.deepcopy(c)):
            ok = R.legal_files(doc, None, contract, html, domain=DOMAINS['lawyer'], direction='formal', year='2026',
                               outline_titles={}, order=None, script='hebrew')
            self.assertIn(LG.LEGAL_PAGE, ok)
            for script in ('arabic', None):
                with self.subTest(script=script), self.assertRaises(SiteRenderDefect):
                    R.legal_files(doc, None, contract, html, domain=DOMAINS['lawyer'], direction='formal', year='2026',
                                  outline_titles={}, order=None, script=script)


if __name__ == '__main__':
    unittest.main()
