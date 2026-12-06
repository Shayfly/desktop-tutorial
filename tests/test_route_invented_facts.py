"""Route honesty, cause 3: a build that died on one sentence.

The owner's build bld_3938e570 (the production row, redacted: tests/fixtures/site_content_bld_3938e570.json) failed
"SiteContentInvalid: 1 problem(s) after the one correction: sections.process.lead PRICE_NOT_GIVEN": one sentence with a
price the customer never gave, in an optional field, failed the whole build after two paid calls.

After the one correction, a document whose only blocking problems are invented facts (agents.INVENTED) loses exactly
the sentences that state them (agents.strip_invented), deterministically, recorded in the evidence ('stripped'); an
optional field left with no sentence is removed; a required field that would be left empty, or any other problem,
still fails loudly, as before. Nothing is ever written in place of what is removed.

The real route, validator, section library, gates and generator on the owner's brief (the one-page check bypassed, so
the content route is reached exactly as production reached it); only the model gateway is scripted (AGENTS.md rule 2).
The shop's copy below is NOT from production: production does not store the model's document."""
import copy
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.test_route_honesty import GOA, LAW, decide, one_page_only, with_request
from tests.test_site_content_engine import CONTENT, ScriptedGateway

from omni_prod import site_content as SC
from omni_prod.site_content import agents as A
from omni_prod.site_content import facts as Fx
from omni_prod.site_content import schema as K
from omni_prod.site_content import validate as V


class Scripted(ScriptedGateway):
    """The content model: its first document, then its corrected one (the production run's two calls)."""

    def __init__(self, first, corrected):
        super().__init__(content=first)
        self.docs = [first, corrected]

    def complete_json(self, *, system, user, max_tokens=4096, images=(), **kw):
        if system == A._CONTENT_SYSTEM:
            self.calls.append(('content', user))
            return copy.deepcopy(self.docs[min(len([c for c in self.calls if c[0] == 'content']), 2) - 1])
        return super().complete_json(system=system, user=user, max_tokens=max_tokens, images=images, **kw)


ITEMS = [('נרגילות', 'נרגילות בגדלים ובסגנונות שונים, לבית ולאירוח.'), ('סיגריות', 'מבחר סיגריות ממותגים שונים.'),
         ('טבק לנרגילה', 'טבק לנרגילה בטעמים שונים.'),
         ('מוצרים נלווים לנרגילות', 'פחמים, צינורות, ראשים ואביזרים לנרגילה.'),
         ('באנגים', 'באנגים מזכוכית ומחומרים נוספים.'), ('ניירות גלגול', 'ניירות גלגול ופילטרים.'),
         ('גרינדרים', 'גרינדרים בגדלים שונים.'), ('קופסאות אחסון', 'קופסאות לשמירה על הטבק והאביזרים.'),
         ('מצתים', 'מצתים ומציתים לכל שימוש.')]
SHOP = {
    'schema': K.SCHEMA, 'tagline': 'מוצרי עישון ואביזרים בירושלים',
    'description': 'GOA - מוצרי עישון: נרגילות, טבק, סיגריות ואביזרים במקום אחד.',
    'sections': {
        'hero': {'title': 'GOA - מוצרי עישון', 'lead': 'נרגילות, טבק, סיגריות וכל האביזרים שמסביב, במקום אחד.',
                 'cta': 'התקשרו אלינו'},
        'services': {'title': 'מה אנחנו מוכרים', 'nav': 'מוצרים', 'items': [{'title': t, 'desc': d} for t, d in ITEMS]},
        'about': {'title': 'על החנות', 'nav': 'עלינו',
                  'paragraphs': ['GOA היא חנות למוצרי עישון: נרגילות, טבק לנרגילה, סיגריות ואביזרים.']},
        'cta': {'title': 'רוצים לשאול על מוצר?', 'text': 'התקשרו אלינו ונשמח לעזור.'},
        'contact': {'title': 'צרו קשר', 'nav': 'צור קשר'},
    },
}
# caps-a 2: the first document is one item past the services maximum (TOO_MANY, so the one correction is asked for);
# the maximum was 8, it is 24 now, so the shop's nine items are padded with lettered ones (no digit: no number invented)
MORE = [(f'אביזר מסוג {letter}׳', f'אביזר לנרגילה מסוג {letter}׳.') for letter in 'אבגדהוזחטיכלמנסעפצקרשת']
OVER = K.SECTIONS['services']['items'].max + 1
PRICE = 'משלוח עד הבית ב-30 ₪.'          # the invented fact: a price and a number the customer never gave


def shop(items=8, process_lead=None):
    doc = copy.deepcopy(SHOP)
    doc['sections']['services']['items'] = [{'title': t, 'desc': d} for t, d in (ITEMS + MORE)[:items]]
    if process_lead is not None:
        doc['sections']['process'] = {'title': 'איך מזמינים', 'nav': 'איך מזמינים', 'lead': process_lead,
                                      'steps': [{'title': 'בוחרים', 'desc': 'בוחרים את המוצרים מהרשימה.'},
                                                {'title': 'מתקשרים', 'desc': 'מתקשרים לחנות ומזמינים.'}]}
    return doc


def generate_shop(first, corrected):
    from tests.test_site_content_agents import routed
    gw = Scripted(first, corrected)
    with one_page_only():
        engine = routed(gw, prompt=GOA)
    files = engine.generator.generate(engine.architect.create_spec(GOA))
    return gw, engine, {f.path: f.content for f in files}


class AnInventedFactAfterTheOneCorrection(unittest.TestCase):
    maxDiff = None

    def test_the_production_shape_needs_no_lawyer_sections_now(self):
        # production's first document lacked process and FAQ (SCHEMA_SHAPE x2) and had 9 items; now only the 9 items
        # caps-a 2 (the owner, 2026-11-26, WAREHOUSE 136 option a): services may list up to 24 items, so production's
        # 9 items need no correction at all: one content call, nothing corrected, nothing stripped
        gw, engine, files = generate_shop(shop(items=9), shop(items=8))
        self.assertNotIn('corrected', engine.site_report)
        self.assertNotIn('stripped', engine.site_report)
        self.assertIn('process: offered, the model left it out', engine.site_report['skipped'])
        self.assertEqual([r for r, _ in gw.calls].count('content'), 1)
        self.assertEqual(len(json.loads(files['content/site.json'])['document']['sections']['services']['items']), 9)

    def test_one_invented_sentence_is_removed_and_the_build_goes_on(self):
        lead = 'בוחרים מוצר ומתקשרים אלינו. ' + PRICE
        gw, engine, files = generate_shop(shop(items=OVER), shop(process_lead=lead))
        stored = json.loads(files['content/site.json'])['document']
        self.assertEqual(stored['sections']['process']['lead'], 'בוחרים מוצר ומתקשרים אלינו.')    # the rest, as written
        [entry] = engine.site_report['stripped']
        self.assertEqual((entry['path'], entry['codes'], entry['removed'], entry['field_removed']),
                         ('sections.process.lead', ['INVENTED_NUMBER', 'PRICE_NOT_GIVEN'], [PRICE], False))
        self.assertNotIn('₪', files['public/index.html'])
        self.assertEqual(SC.report(engine)['stripped'], engine.site_report['stripped'])        # in the evidence

    def test_an_optional_field_left_empty_is_removed(self):
        gw, engine, files = generate_shop(shop(items=OVER), shop(process_lead=PRICE))
        stored = json.loads(files['content/site.json'])['document']
        self.assertNotIn('lead', stored['sections']['process'])
        self.assertTrue(engine.site_report['stripped'][0]['field_removed'])

    def test_a_required_field_left_empty_still_fails_loudly(self):
        corrected = shop()
        corrected['sections']['hero']['lead'] = PRICE                  # hero.lead is required
        with self.assertRaises(A.SiteContentInvalid) as caught:
            generate_shop(shop(items=OVER), corrected)
        self.assertIn('sections.hero.lead PRICE_NOT_GIVEN', str(caught.exception))

    def test_another_problem_beside_it_still_fails_loudly(self):
        corrected = shop(items=OVER, process_lead='בוחרים מוצר. ' + PRICE)         # TOO_MANY is not invented
        with self.assertRaises(A.SiteContentInvalid):
            generate_shop(shop(items=OVER), corrected)

    def test_strip_invented_alone(self):
        sheet = Fx.fact_sheet(LAW)
        route = decide(LAW)
        offered, _ = K.offered_sections(sheet, route.palette_entry, route.order, route.outline_titles)

        def check(d):
            return V.validate(d, sheet, offered, route.outline_titles)
        doc = copy.deepcopy(CONTENT)
        steps = doc['sections']['process']['steps']
        steps[0]['desc'] = steps[0]['desc'] + ' הפגישה עולה 400 ₪.'
        out, removed, left = A.strip_invented(doc, check(doc), check, route.outline_titles)
        self.assertEqual(left, [])
        self.assertEqual(out['sections']['process']['steps'][0]['desc'],
                         CONTENT['sections']['process']['steps'][0]['desc'])
        self.assertEqual(removed[0]['removed'], ['הפגישה עולה 400 ₪.'])
        self.assertEqual(V.blocking(check(out)), [])
        # one sentence in a required list item's field: it stays, and it is reported (warehouse 143: per leaf)
        steps[0]['desc'] = 'הפגישה עולה 400 ₪.'
        out, removed, left = A.strip_invented(doc, check(doc), check, route.outline_titles)
        self.assertEqual(removed, [])
        self.assertEqual(out, doc)
        self.assertEqual([(x['path'], 'required' in x['why']) for x in left],
                         [('sections.process.steps[0].desc', True)])
        # a fact in the wrong place is the customer's fact, not an invented one: reported, not removed
        steps[0]['desc'] = 'מספרים לנו מה קרה. התקשרו 03-5551234.'
        out, removed, left = A.strip_invented(doc, check(doc), check, route.outline_titles)
        self.assertEqual(removed, [])
        self.assertEqual([(x['path'], 'FACT_IN_COPY' in x['why']) for x in left],
                         [('sections.process.steps[0].desc', True)])        # stays, and is reported


def production_shape(law=True):
    """The two production builds (bld_a51887eb, bld_e0009a7b: the evidence read, SELECT only, tests/fixtures/
    site_content_invented_prod_2026-12-06.json) as a document: a day in a service and an about paragraph, a superlative,
    and a required FAQ answer with a single invented-number sentence beside a strippable one."""
    doc = copy.deepcopy(CONTENT)
    S = doc['sections']
    S['about']['paragraphs'][0] += ' מתאים גם לשבת.'
    S['about']['paragraphs'][1] += ' אנחנו המשרד המוביל בתחום.'
    S['services']['items'][0]['desc'] += ' נפגשים בימי חמישי.'
    S['faq']['items'][1]['a'] = 'הפגישה נמשכת 45 דקות הליכה.'                        # required, one sentence
    S['faq']['items'][2]['a'] = 'קבענו 3 מנות טבעוניות. אופן הפגישה בשיחה.'          # two sentences
    return doc


def claims(mode):
    """The SITE_CLAIMS gate (calibrating: warn by default) in `mode`; 'block' is the only mode that strips a day, a
    person, a credential or a superlative."""
    return mock.patch.dict(os.environ, {'OMNI_GATE_SITE_CLAIMS': mode})


class PerLeafStrippingWhenTheClaimsGateBlocks(unittest.TestCase):
    def setUp(self):
        patcher = claims('block')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sheet = Fx.fact_sheet(LAW)
        self.route = decide(LAW)
        self.offered, _ = K.offered_sections(self.sheet, self.route.palette_entry, self.route.order,
                                             self.route.outline_titles)

    def check(self, d):
        return V.validate(d, self.sheet, self.offered, self.route.outline_titles)

    def test_the_production_findings_are_in_the_fixture(self):
        fx = json.loads((Path(__file__).parent / 'fixtures' / 'site_content_invented_prod_2026-12-06.json')
                        .read_text(encoding='utf-8'))
        self.assertEqual(sorted(k for k in fx if k != '_source'), ['bld_a51887ebaa584cffa66b13850032619c', 'bld_e0009a7b91194bfd8d58e17c9946893e'])
        for row in (v for k, v in fx.items() if k != '_source'):
            self.assertTrue(row['not_stripped'].startswith('sections.faq.items[0].a is required'))
            self.assertEqual(row['stripped'], [])
            self.assertIn('בימי חמישי', json.dumps(row['warnings'], ensure_ascii=False))

    def test_one_required_leaf_that_cannot_be_stripped_stops_nothing_else(self):
        doc = production_shape()
        out, removed, left = A.strip_invented(doc, self.check(doc), self.check, self.route.outline_titles)
        paths = {r['path'] for r in removed}
        self.assertEqual(paths, {'sections.about.paragraphs[0]', 'sections.about.paragraphs[1]',
                                 'sections.services.items[0].desc', 'sections.faq.items[2].a'})
        self.assertEqual([x['path'] for x in left], ['sections.faq.items[1].a'])
        self.assertEqual(out['sections']['faq']['items'][1]['a'], 'הפגישה נמשכת 45 דקות הליכה.')   # stays, non-empty
        self.assertEqual(out['sections']['faq']['items'][2]['a'], 'אופן הפגישה בשיחה.')
        text = json.dumps(out, ensure_ascii=False)
        for word in ('בימי חמישי', 'לשבת', 'מוביל'):
            self.assertNotIn(word, text)

    def test_the_undo_guard_compares_the_reason_too(self):
        # a second price already not shown: the sentence that carries @price:1 is the invented number's, and removing
        # it would make price 1 unshown as well (same path and code, a different reason): undone and reported
        sheet = Fx.fact_sheet(with_request('פגישת המשך: 400 ₪.'))

        def check(d):
            return V.validate(d, sheet, self.offered, self.route.outline_titles)
        doc = copy.deepcopy(CONTENT)
        del doc['sections']['hero']['note']
        doc['sections']['faq']['items'][0]['a'] = 'זו שאלה טובה. ייעוץ ראשון אצלנו נמשך 45 דקות ועולה @price:1.'
        out, removed, left = A.strip_invented(doc, check(doc), check, self.route.outline_titles)
        self.assertEqual((out, removed), (doc, []))
        self.assertEqual([(x['path'], 'PRICE_NOT_SHOWN' in x['why']) for x in left], [('sections.faq.items[0].a', True)])

    def test_a_day_the_customer_gave_is_not_stripped(self):
        sheet = Fx.fact_sheet(with_request('אנחנו סגורים בשבת.'))

        def check(d):
            return V.validate(d, sheet, self.offered, self.route.outline_titles)
        doc = copy.deepcopy(CONTENT)
        doc['sections']['about']['paragraphs'][0] += ' אנחנו סגורים בשבת.'
        out, removed, left = A.strip_invented(doc, check(doc), check, self.route.outline_titles)
        self.assertEqual((removed, left), ([], []))
        self.assertEqual(out, doc)

    def test_nothing_is_written_in_place_and_no_leaf_is_emptied(self):
        doc = production_shape()
        out, removed, _ = A.strip_invented(doc, self.check(doc), self.check, self.route.outline_titles)
        before, after = dict(V.leaves(doc)), dict(V.leaves(out))
        self.assertEqual(set(before), set(after))
        for path, text in after.items():
            self.assertTrue(text.strip(), path)
            self.assertLessEqual(len(text), len(before[path]), path)      # only ever shorter: nothing written in place

    def test_strip_first_a_strippable_fact_costs_no_model_call(self):
        first = shop(process_lead='בוחרים מוצר ומתקשרים אלינו. ' + PRICE)
        gw, engine, files = generate_shop(first, shop())
        self.assertEqual([r for r, _ in gw.calls].count('content'), 1)          # no paid correction
        self.assertNotIn('corrected', engine.site_report)
        self.assertEqual(engine.site_report['correction_rounds'], [])
        self.assertEqual([e['path'] for e in engine.site_report['stripped']], ['sections.process.lead'])
        self.assertNotIn('₪', files['public/index.html'])

    def test_per_leaf_in_a_build_three_stripped_and_one_correction_for_the_fourth(self):
        with claims('block'):
            self._per_leaf_in_a_build()

    def _per_leaf_in_a_build(self):
        first = shop(process_lead='בוחרים מוצר ומתקשרים אלינו. ' + PRICE)
        first['sections']['hero']['lead'] = PRICE                                  # required, one sentence
        first['sections']['cta']['text'] = 'התקשרו אלינו. ' + PRICE
        first['sections']['about']['paragraphs'][0] += ' אנחנו פתוחים בימי חמישי.'
        gw, engine, files = generate_shop(first, shop())
        self.assertEqual([r for r, _ in gw.calls].count('content'), 2)          # one correction, for hero.lead only
        self.assertEqual({a['path'] for a in engine.site_report['correction_rounds'][0]['asked']},
                         {'sections.hero.lead'})
        self.assertEqual({e['path'] for e in engine.site_report['stripped']},
                         {'sections.process.lead', 'sections.cta.text', 'sections.about.paragraphs[0]'})
        self.assertNotIn('not_stripped', engine.site_report)           # the correction fixed the leaf it listed
        self.assertNotIn('בימי חמישי', files['public/index.html'])


    def test_the_family_is_the_validators(self):
        self.assertLessEqual(set(A.INVENTED), set(V.CODES))
        self.assertNotIn('FACT_IN_COPY', A.INVENTED)
        self.assertNotIn('PRICE_CONTEXT', A.INVENTED)


CUSTOMER_SAID = [          # (the customer's words, the leaf, the sentence the page says): the customer gave the fact
    ('אנחנו פתוחים גם ביום חמישי בערב.', 'אפשר להיפגש גם בימי חמישי בערב.'),
    ('We also meet clients on Thursday evenings.', 'אפשר להיפגש גם ביום חמישי בערב.'),
    ('نلتقي بالعملاء يوم الخميس مساءً.', 'אפשר להיפגש גם ביום חמישי בערב.'),
    ('פגישות גם ביום ה׳ בערב.', 'אפשר להיפגש גם ביום חמישי בערב.'),
    ('המשרד זכה בפרס עורכי הדין של השנה ב-2020.', 'המשרד זוכה פרס עורכי הדין של השנה.'),
    ('I am a certified mediator.', 'עורך הדין הוא מגשר מוסמך.'),
    ('Founded by Dr. Dana Cohen.', 'המשרד נוסד בידי ד״ר דנה כהן.'),
    ('סגור בשבת.', 'אנחנו לא עובדים בשבתות.'),
    ('We also serve clients in Haifa.', 'אנחנו משרתים גם לקוחות בחיפה.'),
    ('יש לנו החזר כספי מובטח אם לא נצליח.', 'צוות המשרד מונה 3 עורכי דין. החזר כספי מובטח אם לא נצליח.'),
    ('הסלוגן שלנו: "המשרד הטוב ביותר לדיני עבודה". תשימו אותו באתר.', 'המשרד הטוב ביותר לדיני עבודה'),
]


class WarnModeKeepsTheCustomersWords(unittest.TestCase):
    """The SITE_CLAIMS gate is calibrating (skill_units/gate.CALIBRATING, owner rule: warn only until calibrated) and
    its checks have known false positives (an exact substring of the customer's words, no other language, no
    abbreviation). Its warn findings are recorded and the sentence stays, in the default mode and with the gate off;
    found by the independent review of #696 (probes p1, p6)."""

    def run_case(self, mode, said, sentence):
        route = decide(LAW)
        sheet = Fx.fact_sheet(with_request(said))
        offered, _ = K.offered_sections(sheet, route.palette_entry, route.order, route.outline_titles)

        def check(d):
            return V.validate(d, sheet, offered, route.outline_titles)
        doc = copy.deepcopy(CONTENT)
        if said.startswith('הסלוגן'):
            doc['tagline'] = sentence
        else:
            doc['sections']['about']['paragraphs'][0] += ' ' + sentence
        ctx = claims(mode) if mode else mock.patch.dict(os.environ, {}, clear=False)
        with ctx:
            if not mode:
                os.environ.pop('OMNI_GATE_SITE_CLAIMS', None)
            problems = check(doc)
            out, removed, left = A.strip_invented(doc, problems, check, route.outline_titles)
        return doc, out, removed, problems

    def test_a_fact_the_customer_gave_is_kept_by_default_and_with_the_gate_off(self):
        for mode in (None, 'warn', 'off'):
            for said, sentence in CUSTOMER_SAID:
                with self.subTest(mode=mode, said=said):
                    doc, out, removed, problems = self.run_case(mode, said, sentence)
                    self.assertEqual(removed, [])
                    self.assertEqual(out, doc)
                    self.assertEqual([p for p in problems if p.severity == 'block' and p.code in A.INVENTED], [])

    def test_a_build_keeps_the_sentence_and_records_the_warning(self):
        said = 'We are open late on Thursday nights.'
        end = GOA.index('--- Approved project brief')
        prompt = GOA[:end] + said + '\n' + GOA[end:]
        first = shop()
        first['sections']['about']['paragraphs'][0] += ' פתוחים עד מאוחר ביום חמישי בלילה.'
        from tests.test_site_content_agents import routed
        gw = Scripted(first, shop())
        with mock.patch.dict(os.environ, {}), one_page_only():
            os.environ.pop('OMNI_GATE_SITE_CLAIMS', None)
            engine = routed(gw, prompt=prompt)
            files = {f.path: f.content for f in engine.generator.generate(engine.architect.create_spec(prompt))}
        self.assertIn('ביום חמישי', files['public/index.html'])
        self.assertNotIn('stripped', engine.site_report)
        self.assertEqual([r for r, _ in gw.calls].count('content'), 1)
        self.assertIn('a day', json.dumps(engine.site_report['warnings'], ensure_ascii=False))

    def test_a_stale_not_stripped_is_cleared_when_the_correction_fixed_the_leaf(self):
        first = shop()
        first['sections']['hero']['lead'] = PRICE                          # required, one sentence: not strippable
        gw, engine, _ = generate_shop(first, shop())
        self.assertNotIn('not_stripped', engine.site_report)


if __name__ == '__main__':
    unittest.main()
