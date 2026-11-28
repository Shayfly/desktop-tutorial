"""Warehouse 127, review of #568 (I-D): the business owner sees the questions for their lawyer where they already see the
build's evidence, collapsed, with the disclaimer, in he/en/ar -- and never on the published site. Real paths: the real
legal.summary (the evidence the build stores), the real strip_internal_economics (the customer's view of the evidence), and
the real functions of omni_prod/assets/app.js executed under node (only the DOM builder `h` is stubbed)."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from omni_prod.customer_views import strip_internal_economics
from omni_prod.site_content import legal as LG
from tests.test_domain_legal_127 import DOMAINS, _contract_and_content
from tests.test_domain_legal_review_127 import home

ROOT = Path(__file__).resolve().parent.parent
APP_JS = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
NODE = shutil.which('node')


def _fn(name):
    m = re.search(rf'^function {name}\(.*?^\}}', APP_JS, re.S | re.M)
    assert m, f'{name} not found in app.js'
    return m.group(0)


def rows(ev, lang='he'):
    prelude = ('const T = {he: %s, en: %s, ar: %s};\n' % tuple(json.dumps(_table(l)) for l in ('he', 'en', 'ar'))
               + f"const t = k => T[{json.dumps(lang)}][k];\n"
               + "const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat() });\n")
    src = prelude + _fn('legalQuestionsRows') + f'\nprocess.stdout.write(JSON.stringify(legalQuestionsRows({json.dumps(ev)})));'
    assert NODE, 'node is required to execute app.js (a missing node fails this test)'
    out = subprocess.run([NODE, '-e', src], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _table(lang):
    m = re.search(r"legalQuestions:\s*(['\"])(.*?)\1", _lang_block(lang))
    return {'legalQuestions': m.group(2)}


def _lang_block(lang):
    # the three tables hold the key once each, in the order he, en, ar
    found = re.findall(r"legalQuestions:\s*['\"].*?['\"]", APP_JS)
    return found[{'he': 0, 'en': 1, 'ar': 2}[lang]]


def evidence():
    html, contract, c = home()
    files = LG.files(DOMAINS['lawyer'], c, html, contract)
    return files, {'site_route': {'legal': LG.summary(DOMAINS['lawyer'], files)}}


@unittest.skipUnless(NODE, 'node is required')
class TheOwnerSeesTheQuestionsInTheEvidencePanel(unittest.TestCase):
    def test_a_collapsed_block_with_the_disclaimer_and_every_question_for_the_owner(self):
        files, ev = evidence()
        ev = strip_internal_economics(ev)                                   # the customer's own view of the evidence
        r = rows(ev)
        self.assertEqual([r[0]['tag'], r[1]['tag']], ['dt', 'dd'])
        details = r[1]['kids'][0]
        self.assertEqual(details['tag'], 'details')
        self.assertNotIn('open', details['attrs'])                           # collapsed
        text = json.dumps(details, ensure_ascii=False)
        self.assertIn('read no statute', text)
        for g in ev['site_route']['legal']['owner_questions']['groups']:
            for item in g['items']:
                self.assertIn(json.dumps(item, ensure_ascii=False)[1:-1], text)
        self.assertGreater(len(ev['site_route']['legal']['owner_questions']['groups']), 1)

    def test_the_title_says_in_all_three_languages_that_nothing_was_checked_against_a_law(self):
        _, ev = evidence()
        titles = {lang: rows(ev, lang)[0]['kids'][0] for lang in ('he', 'en', 'ar')}
        self.assertEqual(titles['he'], 'שאלות לעורך הדין שלך (לא נבדקו מול שום חוק)')
        self.assertIn('not checked against any law', titles['en'])
        self.assertIn('لم تُفحص', titles['ar'])
        self.assertEqual(len(APP_JS.split('legalQuestions:')) - 1, 3)        # one key in each of the three tables

    def test_a_build_with_no_legal_page_or_no_questions_shows_nothing(self):
        self.assertEqual(rows({}), [])
        self.assertEqual(rows({'site_route': {'legal': {'page': None, 'why': 'no domain file for this business'}}}), [])
        self.assertEqual(rows({'site_route': {'legal': {'owner_questions': {'groups': []}}}}), [])

    def test_the_evidence_panel_renders_the_rows(self):
        self.assertIn('...legalQuestionsRows(ev)', _fn('renderEvidence'))

    def test_the_published_site_does_not_carry_them(self):
        files, ev = evidence()
        items = [i for g in ev['site_route']['legal']['owner_questions']['groups'] for i in g['items']]
        from omni_prod.section_library import e
        public = files[LG.LEGAL_PAGE]
        for item in items:
            self.assertNotIn(e(item), public)


if __name__ == '__main__':
    unittest.main()
