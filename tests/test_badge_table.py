"""The badges are bound to ITEMS, the table goes to the generator as a fact, and the finished page is compared to it (the owner,
2026-11-30). "אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח": a badge on the wrong item is a wrong
dietary claim and fails the build. Real paths: badge_icons (table, page check, executor) and the worker's own _run_live_build_job.
Doubled: the code model's executor, the vision model."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from omni_prod import badge_icons as B
from omni_prod import gate_words
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.product_architect import ProductArchitect

class Passing:
    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'ok')


CUSTOMER = ('גלידריה. אייקון טבעוני ללימון-נענע ולתות. אייקון ללא גלוטן לכל הטעמים חוץ מקרמל מלוח.')
BRIEF = ('\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
         'Initial content: טעמים: לימון-נענע, תות, קרמל מלוח, שוקולד\n')
VEGAN, GF = 'טבעוני', 'ללא גלוטן'


def row_of(table):
    return {r['item']: (r['badges'], r['forbidden']) for r in table['rows']}


def card(name, *labels):
    badges = ''.join(f'<span class="b"><svg width="20" height="20" aria-hidden="true"><path d="M1 1"/></svg>{l}</span>'
                     for l in labels)
    return f'<li class="flavor"><h3>{name}</h3><div>{badges}</div></li>'


def page(*cards):
    return f'<html><body><main><section id="menu"><ul>{"".join(cards)}</ul></section></main></body></html>'


RIGHT = page(card('לימון-נענע', VEGAN, GF), card('תות', VEGAN, GF), card('קרמל מלוח'), card('שוקולד', GF))


class TheTableIsReadFromTheCustomersWords(unittest.TestCase):
    def test_all_except_and_an_explicit_list_with_the_brief_items(self):
        table = B.badge_table(CUSTOMER + BRIEF)
        self.assertTrue(table['complete'])
        self.assertEqual(row_of(table), {
            'לימון-נענע': ([VEGAN, GF], []),
            'תות': ([VEGAN, GF], []),
            'קרמל מלוח': ([], [VEGAN, GF]),
            'שוקולד': ([GF], [VEGAN])})

    def test_without_the_items_list_only_the_named_items_are_bound_and_the_rest_is_said_in_the_customers_words(self):
        table = B.badge_table(CUSTOMER)
        self.assertFalse(table['complete'])
        self.assertEqual(row_of(table), {'לימון-נענע': ([VEGAN], []), 'תות': ([VEGAN], []), 'קרמל מלוח': ([], [GF])})
        self.assertIn('ללא גלוטן לכל הטעמים חוץ מקרמל מלוח', B.table_block(table))

    def test_a_badge_with_no_item_binds_nothing(self):
        self.assertEqual(B.badge_table('אתר עם אייקון טבעוני')['rows'], [])
        self.assertEqual(B.table_block(B.badge_table('אתר עם אייקון טבעוני')), '')

    def test_the_table_reaches_the_generator_as_a_fact(self):
        prompt, rows, _icon, _platforms = B.install(CUSTOMER + BRIEF)
        self.assertEqual(len(rows), 2)
        self.assertIn('Badge table (binding', prompt)
        self.assertIn('- קרמל מלוח: no badge; must NOT show "טבעוני", "ללא גלוטן"', prompt)
        self.assertIn('- שוקולד: "ללא גלוטן"; must NOT show "טבעוני"', prompt)

    def test_the_words_of_an_english_request(self):
        # The label of an English request sits BEFORE the icon word ("Vegan icon"), so the badge is "Vegan" and the items
        # that follow are not read as its binding: the table is empty and nothing is bound (open: English item binding).
        table = B.badge_table('A gelato shop. Vegan icon for mint and strawberry.')
        self.assertEqual(table['rows'], [])
        self.assertEqual([b['label'] for b in B.badges('A gelato shop. Vegan icon for mint and strawberry.')], ['Vegan'])


class TheFinishedPageIsComparedToTheTable(unittest.TestCase):
    table = B.badge_table(CUSTOMER + BRIEF)

    def check(self, html, **kw):
        return B.check_page([('index.html', html)], self.table, **kw)

    def test_the_right_page_passes(self):
        result = self.check(RIGHT)
        self.assertEqual(result['problems'], [])
        self.assertEqual({c['item'] for c in result['checked']}, {'לימון-נענע', 'תות', 'קרמל מלוח', 'שוקולד'})

    def test_a_gluten_free_badge_on_the_salted_caramel_is_a_wrong_claim_and_named(self):
        wrong = page(card('לימון-נענע', VEGAN, GF), card('תות', VEGAN, GF), card('קרמל מלוח', GF), card('שוקולד', GF))
        problems = self.check(wrong)['problems']
        self.assertEqual(len(problems), 1)
        self.assertIn('קרמל מלוח', problems[0])
        self.assertIn('wrong claim', problems[0])

    def test_a_vegan_badge_on_the_chocolate_is_a_wrong_claim_too(self):
        wrong = page(card('לימון-נענע', VEGAN, GF), card('תות', VEGAN, GF), card('קרמל מלוח'), card('שוקולד', VEGAN, GF))
        self.assertEqual([p for p in self.check(wrong)['problems'] if 'שוקולד' in p and VEGAN in p][:1] != [], True)

    def test_a_badge_missing_from_its_item_fails(self):
        missing = page(card('לימון-נענע', VEGAN), card('תות', VEGAN, GF), card('קרמל מלוח'), card('שוקולד', GF))
        problems = self.check(missing)['problems']
        self.assertEqual(len(problems), 1)
        self.assertIn('לימון-נענע', problems[0])
        self.assertIn(GF, problems[0])

    def test_an_item_that_is_nowhere_fails_and_an_item_built_by_a_script_is_said_not_checked(self):
        gone = page(card('לימון-נענע', VEGAN, GF), card('תות', VEGAN, GF), card('שוקולד', GF))
        self.assertTrue(any('קרמל מלוח' in p and 'not on the page' in p for p in self.check(gone)['problems']))
        built = self.check(gone, sources=[('app.js', 'const flavors = ["קרמל מלוח"]')])
        self.assertEqual(built['not_checked'], ['קרמל מלוח'])
        self.assertEqual(built['problems'], [])

    def test_a_menu_link_beside_the_cards_does_not_count_as_a_card_without_the_badge(self):
        nav = '<nav><a href="#menu">תות</a></nav>'
        self.assertEqual(self.check(nav + RIGHT)['problems'], [])

    def test_the_name_of_a_longer_item_is_not_the_shorter_item(self):
        table = B.badge_table('אייקון טבעוני לתות', items=('תות', 'תות שדה'))
        html = page(card('תות', VEGAN), card('תות שדה'))
        self.assertEqual(B.check_page([('i.html', html)], table)['problems'], [])
        wrong = page(card('תות'), card('תות שדה', VEGAN))
        self.assertEqual(len(B.check_page([('i.html', wrong)], table)['problems']), 2)


class TheExecutorFailsTheBuildLoudly(unittest.TestCase):
    table = B.badge_table(CUSTOMER + BRIEF)

    def run_executor(self, html):
        return B.BadgeTableExecutor(Passing(), self.table).execute(repository={'index.html': html}, spec=None)

    def test_the_right_page_passes_and_a_wrong_claim_is_an_acceptance_failure(self):
        self.assertTrue(self.run_executor(RIGHT).passed)
        report = self.run_executor(page(card('לימון-נענע', VEGAN, GF), card('תות', VEGAN, GF), card('קרמל מלוח', GF),
                                        card('שוקולד', GF)))
        self.assertFalse(report.passed)
        self.assertEqual([f.acceptance_id for f in report.failures], [B.ACCEPTANCE_ID])

    def test_nothing_is_installed_for_a_request_that_binds_no_badge(self):
        engine = SimpleNamespace(executor=Passing())
        self.assertFalse(B.install_acceptance(engine, B.badge_table('אתר עם אייקון טבעוני')))
        self.assertIsInstance(engine.executor, Passing)
        self.assertTrue(B.install_acceptance(engine, self.table))
        self.assertIsInstance(engine.executor, B.BadgeTableExecutor)

    def test_the_failure_has_words_for_the_customer(self):
        for lang in ('he', 'ar', 'en'):
            self.assertTrue(gate_words.words(B.ACCEPTANCE_ID, lang)['what'])


class OnTheWorkersOwnPath(unittest.TestCase):
    def test_the_table_reaches_the_generator_and_the_evidence(self):
        from tests.test_icons_are_not_images import BADGES_ONLY, Vision, run_worker
        plan = ProductArchitect().compile(BADGES_ONLY, project_id='prj_badges', contract_version=1).capability_plan
        r = run_worker(plan, Vision(), lambda store: [])
        self.assertIsNone(r.error)
        self.assertIn('Badge table (binding', r.built[0])
        self.assertIn('- קרמל מלוח: no badge; must NOT show "ללא גלוטן"', r.built[0])
        table = r.final['evidence_json']['capabilities']['badge_table']
        self.assertEqual([x['item'] for x in table['rows']], ['לימון-נענע', 'תות', 'קרמל מלוח'])
        self.assertFalse(table['complete'])


if __name__ == '__main__':
    unittest.main()
