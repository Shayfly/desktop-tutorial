"""A free design site of several pages (OMNI_SITE_FREE_PAGES), without a browser: which requests become one, the page bound, what
the card says, the platform's shared parts and what the code checks refuse. The joined path with a browser is
test_site_free_pages_browser.py. No paid call, no network."""
from __future__ import annotations

import copy
import json
import os
import re
import unittest
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import semantic_capabilities as SC, visual_qa
from omni_prod.repository_patch import FilePatch
from omni_prod.site_content import art_director as AD
from omni_prod.site_content import design_brief as DB
from omni_prod.site_content import estimate as E
from omni_prod.site_content import free_pages as FPS
from omni_prod.site_content import full_page as FP
from omni_prod.site_content import reading as SR
from omni_prod.site_content import render as R

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['prompt']
ON = {'OMNI_SITE_FREE_PAGES': 'owner'}


def prompt(sentence: str, *, outline: bool = False) -> str:
    """The production prompt of a law office with its page outline replaced by `sentence`, and the reading "several pages"."""
    head, sep, block = BASE.partition('--- Approved project brief')
    request = head if outline else head.split('מבנה הדף:')[0] + sentence + '\n'
    block = '\n'.join(line for line in block.split('\n') if not line.startswith('Screens:'))
    line = SC.SITE_LINE_PREFIX + json.dumps({'version': SC.SCHEMA_VERSION, 'decisions': [
        {'key': 'site.pages.several', 'decision': 'required', 'evidence': sentence[:40], 'reason': 'כמה עמודים'}]}, ensure_ascii=False)
    return request + sep + block + '\n' + line


def read(sentence: str, flags=ON, **kw):
    with mock.patch.dict(os.environ, flags):
        text = prompt(sentence, **kw)
        found = SR.plan_of_prompt(text)
        return found, SR.line(found, text, 'he'), SR.notes(found, 'he')


class WhichRequestsBecomeAFreeSiteOfPages(unittest.TestCase):
    def test_with_the_flag_off_the_reading_is_what_it_was(self):
        found, line, _ = read('אני רוצה אתר של 3 עמודים.', flags={'OMNI_SITE_FREE_PAGES': 'off'})
        self.assertEqual((found.mechanism, found.free_pages, found.pages_refused), (SR.LIBRARY, (), ''))
        self.assertNotIn('free_pages', found.to_dict())
        self.assertIn('3 עמודים', line)
        self.assertNotIn('(', line)

    def test_with_the_flag_on_the_card_names_the_pages_that_are_built(self):
        found, line, notes = read('אני רוצה אתר של 3 עמודים.')
        self.assertEqual(found.mechanism, SR.FREE_PAGE)
        self.assertEqual([p[0] for p in found.free_pages], ['home', 'services', 'contact'])
        self.assertIn('3 עמודים (בית · שירותים · צור קשר)', line)
        self.assertEqual(len(notes), 2)                              # the list is all there is, and who chose it

    def test_more_than_five_pages_is_said_on_the_card_and_not_built_free(self):
        found, _, notes = read('אני רוצה אתר של 9 עמודים.')
        self.assertEqual((found.mechanism, found.free_pages, found.pages_refused), (SR.LIBRARY, (), FPS.TOO_MANY))
        self.assertIn('עד 5 עמודים', notes[0])

    def test_a_number_written_in_words_or_past_the_bound_is_never_cut_down_quietly(self):
        for sentence in ('אני רוצה אתר של 7 עמודים.', 'אני רוצה אתר של שבעה עמודים.', 'אני רוצה אתר של עשרה עמודים.',
                         'I want a seven-page website.'):
            found, _, notes = read(sentence)
            self.assertEqual((found.free_pages, found.pages_refused), ((), FPS.TOO_MANY), sentence)
            self.assertIn('עד 5 עמודים', notes[0], sentence)

    def test_a_page_the_list_does_not_hold_is_said_on_the_card(self):
        found, _, notes = read('אתר עם עמודים: בית, שירותים, מתכונים, צור קשר.')
        self.assertNotIn('מתכונים', [p[2] for p in found.free_pages])
        self.assertIn('עם העמודים האלה בלבד', notes[0])
        self.assertIn('הוא לא ברשימה', notes[0])
        found, _, notes = read('אני רוצה אתר של 3 עמודים.')
        self.assertEqual(found.pages_added, ('שירותים', 'צור קשר'))
        self.assertIn('בחרנו אנחנו: שירותים, צור קשר', ' '.join(notes))

    def test_the_customers_own_outline_stays_off_the_free_site_and_is_said(self):
        found, _, notes = read('אני רוצה אתר של 3 עמודים.', outline=True)
        self.assertEqual((found.mechanism, found.free_pages, found.pages_refused), (SR.LIBRARY, (), FPS.OWN_OUTLINE))
        self.assertIn('מבנה משלכם', notes[0])

    def test_an_unknown_flag_value_raises(self):
        with mock.patch.dict(os.environ, {'OMNI_SITE_FREE_PAGES': 'on'}):
            with self.assertRaisesRegex(ValueError, 'OMNI_SITE_FREE_PAGES'):
                FPS.mode()

    def test_the_page_list_is_decided_by_code_and_bounded(self):
        ids = lambda *a: [p[0] for p in FPS.plan_pages(*a)[0]]
        self.assertEqual(ids('אתר למסעדה', 'restaurant', None), ['home', 'menu', 'about', 'contact'])
        self.assertEqual(ids('', 'office', 2), ['home', 'services'])
        self.assertEqual(ids('', 'office', 5), ['home', 'services', 'gallery', 'about', 'contact'])
        self.assertEqual(FPS.plan_pages('', 'office', 6), ((), FPS.TOO_MANY))
        self.assertEqual(FPS.MAX_PAGES, visual_qa.MAX_FULL_PAGES)       # the reviewers see every page


class TheEstimateOnTheCard(unittest.TestCase):
    def test_the_extra_page_is_priced_from_the_price_rows(self):
        # opus $4 in, $20 out per million: a writing 0.44, a repair 0.32; sonnet $2/$10: a look 0.054; three 2K pictures 0.1512
        self.assertEqual(FPS.routed_models(), {'write': 'claude-opus-5-6', 'repair': 'claude-opus-5-5', 'look': 'claude-sonnet-5-5'})
        self.assertEqual(FPS.extra_page_usd(), (Decimal('0.494'), Decimal('1.5132')))

    def test_the_card_line_lists_the_pages_and_grows_with_them(self):
        found, _, _ = read('אני רוצה אתר של 3 עמודים.')
        said = FPS.estimate_line(found.free_pages, 'he')
        self.assertIn('האתר: 3 עמודים (בית, שירותים, צור קשר)', said)
        self.assertIn('3.99 עד 12.03 דולר', said)
        self.assertIn('26 עד 57 דקות', said)
        with mock.patch.dict(os.environ, ON), mock.patch.object(SR, 'on', return_value=True), \
                mock.patch.object(SR, 'plan_of_brief', return_value=found):
            line = E.line_for(object(), 'usr_GCWlMxENgr9vpwph', 'he')
        self.assertEqual(line, said)                                  # one estimate, never the one-page figures beside it
        self.assertNotIn(E.line(E.estimate(), 'he'), line)
        self.assertIn('גבול עליון שעוצר בנייה', line)


class BothHostsMustAgreeOnThePages(unittest.TestCase):
    ALL = {'OMNI_SITE_FULL_PAGE': 'owner', 'OMNI_SITE_CREW': 'owner', 'OMNI_SITE_CREW_CODE': 'owner',
           'OMNI_SITE_CREW_CODE_REVIEW': 'owner', 'OMNI_SITE_ART': 'owner'}

    def approved(self, api):
        """The prompt as the API host writes it with its flag `api`."""
        text = prompt('אני רוצה אתר של 3 עמודים.')
        with mock.patch.dict(os.environ, {'OMNI_SITE_FREE_PAGES': api}):
            line = FPS.approved_line(text)
        head, sep, last = text.rpartition('\n')
        return head + sep + last + ('\n' + line if line else '')

    def build(self, text, worker):
        from omni_prod import site_content
        from tests.test_site_full_page import request as owners_request
        request = owners_request()
        with mock.patch.dict(os.environ, {**self.ALL, 'OMNI_SITE_FREE_PAGES': worker}):
            return site_content.decide(text, request, year='2026')

    def test_the_line_carries_the_pages_of_the_card(self):
        self.assertIn(FPS.LINE_PREFIX + '["home", "services", "contact"]', self.approved('owner'))
        self.assertNotIn(FPS.LINE_PREFIX, self.approved('off'))

    def test_a_flag_on_one_host_only_refuses_before_anything_is_bought(self):
        for api, worker in (('owner', 'off'), ('off', 'owner')):
            with self.assertRaisesRegex(SR.SiteRequestNotRead, 'OMNI_SITE_FREE_PAGES', msg=(api, worker)):
                self.build(self.approved(api), worker)
        self.assertEqual(self.build(self.approved('owner'), 'owner').reason, FP.REASON)


class AChangeToAStoredSite(unittest.TestCase):
    PAGES = (('home', 'index.html', 'בית'), ('contact', 'contact.html', 'צור קשר'))

    def test_the_legal_page_is_still_written_from_every_page(self):
        from tests import test_site_full_page as F
        with mock.patch.object(FPS, 'pages_of_prompt', return_value=self.PAGES):
            core = F.ThePlatformsFiles().installed()
        spec = core.architect.create_spec(F.PROMPT)
        form = F.PAGE[F.PAGE.index('<form'):F.PAGE.index('</form>') + 7]
        home = F.PAGE.replace(form, '')
        contact = F.PAGE.replace('<title>', '<title>צור קשר ')
        repo = core.repository_transform({'public/index.html': home, 'public/contact.html': contact})
        self.assertIn('content/legal.json', repo)
        self.assertTrue(json.loads(repo['content/legal.json'])['collects']['form'])      # the form is on the second page
        guarded = FP.guard_modification(SimpleNamespace(execute=lambda **k: None), repository=repo, followup='שנו את הכותרת',
                                        account_id=F.OWNER)
        changed = FP.platform_files_of(guarded)(dict(repo), spec)
        self.assertTrue(json.loads(changed['content/legal.json'])['collects']['form'])
        self.assertEqual(changed['public/legal.html'], repo['public/legal.html'])
        spans = json.loads(changed['content/facts.json'])['spans']
        self.assertEqual(spans, json.loads(repo['content/facts.json'])['spans'])


class TheRepairHint(unittest.TestCase):
    def test_a_finding_names_the_file_it_is_about(self):
        from omni_prod.autonomous_core import AcceptanceFailure
        said = ('contact.html: the page has 2 <h1> headings', 'contact.html: its footer is not the home page\'s',
                'the pictures were not shown')
        out = FPS.hinted(CANON, tuple(AcceptanceFailure('gate-FULL_PAGE', s, 'change public/index.html') for s in said))
        self.assertEqual([f.evidence for f in out], ['change public/contact.html', 'change public/index.html',
                                                      'change the page under public/ that holds what the finding names'])


class TheDirectorBriefOfASite(unittest.TestCase):
    PAGES = (('home', 'index.html', 'בית'), ('menu', 'menu.html', 'תפריט'))

    def test_the_real_instructions_name_the_pages_instead_of_one(self):
        system = FPS.director_system(AD._SYSTEMS[DB.SITE], self.PAGES)
        self.assertIn('these 2 pages', system)
        self.assertNotIn('ONE page, id', system)
        self.assertIn('place: "<page id>/<section id>"', system)

    def test_the_brief_must_hold_exactly_these_pages_and_place_pictures_on_their_own_sections(self):
        def page(pid, *sections):
            return {'id': pid, 'job': 'המבקר מבין ופונה', 'sections': [
                {'id': s, 'name': 'אזור', 'job': 'המבקר מבין את האזור'} for s in sections]}

        def codes(pages, assets=()):
            out, ids, sections = [], set(), set()
            DB._check_site_pages(pages, self.PAGES, out, ids, sections, hebrew=True)
            DB._check_asset_pages(list(assets), pages, out)
            return [p['code'] for p in out]
        good = [page('home', 'top'), page('menu', 'dishes')]
        self.assertEqual(codes(good, [{'role': 'picture', 'place': 'menu/dishes'}]), [])
        self.assertEqual(codes(good[:1]), ['PAGES_OF_THE_SITE'])
        self.assertEqual(codes(good, [{'role': 'picture', 'place': 'home/dishes'}]), ['ASSET_NO_PLACE'])


WA = 'https://wa.me/972505551234'
CANON = {**FP.canon_of(BASE, wa=WA, year='2026', domain=None),
         'pages': [['home', 'index.html', 'בית'], ['contact', 'contact.html', 'צור קשר']]}
STYLE = '<style data-148-shared>a{color:#111111}</style>'
HEADER = ('<header data-148-part="header"><a href="index.html">שם</a><nav><a href="index.html">בית</a><a href="contact.html">צור קשר</a></nav></header>')
FOOTER = '<footer data-148-part="footer"><p>העסק</p></footer>'
TEXT = 'מילים אמיתיות של העסק שמסבירות ללקוח מה עושים כאן ואיך פונים. ' * 4


def raw(title, body, shared=True):
    parts = (STYLE, HEADER, FOOTER) if shared else ('<style>p{margin:0}</style>', '<header data-148-part="header"></header>',
                                                    '<footer data-148-part="footer"></footer>')
    return (f'<!doctype html>\n<html lang="he" dir="rtl">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{title}</title>\n{parts[0]}\n'
            f'</head>\n<body>\n{parts[1]}\n<main>{body}</main>\n{parts[2]}\n</body>\n</html>\n')


def site(canon=CANON):
    repo = {'public/index.html': raw('העסק', f'<h1>העסק</h1><p>{TEXT}</p>'),
            'public/contact.html': raw('צור קשר', f'<h1>צור קשר</h1><p>{TEXT}</p><form method="get" action="{WA}" '
                                       f'data-wa="{WA}"><label>שם<input name="name"></label><button type="submit">שליחה</button></form>',
                                       shared=False)}
    return FPS.restitch(repo, canon)


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str


@dataclass(frozen=True)
class Spec:
    requirements: tuple


class OneWritingCallAPage(unittest.TestCase):
    """free_pages.generate with a writer that leaves a page out."""

    def writer(self, leaves_out=()):
        class Writer:
            asked: list = []

            def generate(inner, spec):
                found = re.search(r'NOW write ONLY public/([a-z]+\.html)', spec.requirements[0].text)
                name = found.group(1) if found else 'index.html'
                Writer.asked.append(name)
                return () if name in leaves_out else (FilePatch('public/' + name, f'<p>{name}</p>'),)
        return Writer()

    def test_each_page_is_asked_for_and_a_missing_one_stops_the_build(self):
        state = SimpleNamespace(canon=CANON, record={})
        spec = Spec((Requirement(FP.REQUIREMENT, 'rules'),))
        writer = self.writer()
        patch = FPS.generate(writer, spec, state)
        self.assertEqual([p.path for p in patch], ['public/index.html', 'public/contact.html'])
        with self.assertRaisesRegex(R.SiteRenderDefect, 'public/contact.html'):
            FPS.generate(self.writer(('contact.html',)), spec, state)


class TheSharedPartsAndTheChecks(unittest.TestCase):
    def setUp(self):
        self.canon = copy.deepcopy(CANON)
        self.repo = site(self.canon)

    def findings(self, **changed):
        with mock.patch.object(FP, 'functions_of', return_value=[]):
            return FPS.check({**self.repo, **changed}, self.canon)

    def test_every_page_gets_the_home_pages_header_footer_and_style_and_its_form_script(self):
        contact = self.repo['public/contact.html']
        self.assertIn(STYLE, contact)
        self.assertIn('<a href="contact.html" aria-current="page">', contact)
        self.assertNotIn('<a href="index.html" aria-current="page">', contact)
        self.assertIn('<a href="index.html" aria-current="page">', self.repo['public/index.html'])
        self.assertIn('<a href="index.html">שם</a>', self.repo['public/index.html'])       # the logo is not a menu item
        self.assertIn(FP.form_code(WA), contact)
        self.assertEqual(self.findings(), [])

    def test_every_page_is_judged_and_every_link_leads_somewhere(self):
        contact, home = self.repo['public/contact.html'], self.repo['public/index.html']

        def said(**changed):
            return ' | '.join(self.findings(**changed))
        self.assertIn('public/contact.html is missing', said(**{'public/contact.html': ''}))
        self.assertIn('contact.html: its footer is not', said(**{'public/contact.html': contact.replace('<p>העסק</p>', '<p>אחר</p>')}))
        self.assertIn('leads to no page', said(**{'public/index.html': home.replace('</main>', '<a href="prices.html">x</a></main>')}))
        self.assertIn('does not have', said(**{'public/index.html': home.replace('</main>', '<a href="contact.html#form">x</a></main>')}))
        self.assertIn('2 <h1>', said(**{'public/contact.html': contact.replace('</h1>', '</h1><h1>עוד</h1>')}))
        self.assertIn('sends what the visitor typed', said(**{'public/contact.html': contact.replace(FP.form_code(WA), '')}))
        self.assertIn('missing or is the title of', said(**{'public/contact.html': contact.replace('<title>צור קשר', '<title>העסק')}))
        self.assertIn('other HTML documents', said(**{'public/extra.html': home}))


if __name__ == '__main__':
    unittest.main()
