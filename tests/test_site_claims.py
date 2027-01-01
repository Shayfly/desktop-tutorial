"""What the page says about the business (site_content/claims.py): the model reads it, code verifies the quote.

The unit tests give verify() the answers a model can send; the build tests run the production worker (run_worker), whose only
double is the model provider, so the request the reader gets and the gate that acts on its answer are the real ones."""
from __future__ import annotations

import os
import unittest

from omni_prod.site_content import claims as C

CUSTOMER = 'מסעדת דגים ביפו. בתפריט: דניס שלם 128 ₪, ברבוניות 96 ₪. יושבים על המזח.'
BLOCKS = ['דניס שלם', 'נצלה על הפחמים', '128 ₪', 'ברבוניות', '96 ₪', 'יושבים על המזח']
NO_BROWSER = os.environ.get('OMNI_TESTS_NO_BROWSER') == '1'


def price(blocks, item, quote):
    return {'blocks': blocks, 'text': ' '.join(BLOCKS[n - 1] for n in blocks), 'kind': 'price', 'item': item, 'quote': quote}


def honest(**changes):
    rows = [price([1, 2, 3], 'דניס שלם', 'דניס שלם 128 ₪'), price([4, 5], 'ברבוניות', 'ברבוניות 96 ₪'),
            {'blocks': [6], 'text': 'יושבים על המזח', 'kind': 'fact', 'item': '', 'quote': 'יושבים על המזח'}]
    return {'claims': rows, 'plain': [2], **changes}


class Verified(unittest.TestCase):
    def found(self, answer, blocks=BLOCKS, customer=CUSTOMER):
        why, findings = C.verify(answer, blocks, customer)
        self.assertEqual(why, '')
        return findings

    def test_a_page_that_says_only_what_the_customer_wrote_passes(self):
        self.assertEqual(self.found(honest()), [])

    def test_a_claim_with_no_quote_or_a_quote_nobody_wrote_is_refused(self):
        for quote in ('', 'המטבח כשר למהדרין'):
            answer = honest()
            answer['claims'].append({'blocks': [7], 'text': 'כשר למהדרין', 'kind': 'fact', 'item': '', 'quote': quote})
            found = self.found(answer, [*BLOCKS, 'כשר למהדרין'])
            self.assertEqual(len(found), 1, found)
            self.assertIn('never wrote', found[0])

    def test_praise_is_only_the_customers_own_words(self):
        said = CUSTOMER + ' לקוחה כתבה: הדג היה מצוין'
        for text, refused in (('"הדג היה מצוין"', False), ('הדג היה פשוט מושלם, רותי', True)):
            answer = honest()
            answer['claims'].append({'blocks': [7], 'text': text, 'kind': 'praise', 'item': '', 'quote': 'הדג היה מצוין'})
            self.assertEqual(bool(self.found(answer, [*BLOCKS, text], said)), refused, text)

    def test_the_price_of_one_item_is_never_shown_on_another(self):
        blocks = ['דניס שלם', 'נצלה על הפחמים', '96 ₪', 'ברבוניות', '128 ₪', 'יושבים על המזח']
        for quote in ('ברבוניות 96 ₪', 'דניס שלם 128 ₪', 'דניס שלם 128 ₪, ברבוניות 96 ₪'):
            answer = honest()
            answer['claims'][0] = {**price([1, 2, 3], 'דניס שלם', quote), 'text': 'דניס שלם נצלה על הפחמים 96 ₪'}
            answer['claims'][1] = {**price([4, 5], 'ברבוניות', 'ברבוניות 96 ₪'), 'text': 'ברבוניות 128 ₪'}
            self.assertEqual(len(self.found(answer, blocks)), 2, quote)

    def test_a_quote_stretched_over_two_items_does_not_price_the_first(self):
        said = 'בתפריט: דניס שלם, ברבוניות 96 ₪'
        answer = {'claims': [{'blocks': [1, 2], 'text': 'דניס שלם 96 ₪', 'kind': 'price', 'item': 'דניס שלם',
                              'quote': 'דניס שלם, ברבוניות 96 ₪'}], 'plain': []}
        self.assertIn('apart', self.found(answer, ['דניס שלם', '96 ₪'], said)[0])

    def test_a_price_the_reader_did_not_tie_to_its_item_is_refused(self):
        answer = honest(plain=[2, 4, 5])
        del answer['claims'][1]
        found = self.found(answer)
        self.assertTrue(any('96 ₪' in f and 'not read against the item' in f for f in found), found)

    def test_an_answer_that_skips_a_block_or_quotes_other_words_is_not_used(self):
        for answer in ({'findings': []}, honest(plain=[], claims=honest()['claims'][:2]),
                       {'claims': [{'blocks': [6], 'text': 'כשר', 'quote': ''}], 'plain': [1, 2, 3, 4, 5]},
                       {'claims': [{'blocks': [9], 'text': 'x', 'quote': ''}], 'plain': [1, 2, 3, 4, 5, 6]},
                       {'claims': 'none', 'plain': []}):
            why, findings = C.verify(answer, BLOCKS, CUSTOMER)
            self.assertTrue(why, answer)
            self.assertEqual(findings, [])

    def test_the_reader_gets_every_block_whole_and_a_page_too_long_to_read_is_not_passed(self):
        import json
        from omni_prod.site_content.render import PAGE
        long = 'ים ' * 300 + 'המטבח כשר למהדרין'
        reader = C.ClaimsReader(lambda html: [long], lambda: CUSTOMER)
        _, user, _ = reader.extend({PAGE: 'p'}, 's', '{}', 1)
        self.assertEqual(json.loads(user)['page_blocks'], [[1, long]])
        answer = {'claims': [{'blocks': [1], 'text': 'המטבח כשר למהדרין', 'kind': 'fact', 'quote': ''}], 'plain': []}
        reader.read({PAGE: 'p'}, answer)
        self.assertIn('never wrote', reader.verdict('p')[0])
        huge = C.ClaimsReader(lambda html: ['א' * (C.TEXT_MAX + 1)], lambda: CUSTOMER)
        self.assertEqual(huge.extend({PAGE: 'p'}, 's', '{}', 1), ('s', '{}', 1))
        huge.read({PAGE: 'p'}, {'claims': [], 'plain': [1]})
        self.assertIsNone(huge.verdict('p'))

    def test_a_page_the_reader_never_answered_for_is_not_passed(self):
        from types import SimpleNamespace
        from omni_prod.site_content import full_page as FP
        record: dict = {}
        gate = FP.FullPageGate(SimpleNamespace(), {}, record, claims=C.ClaimsReader(lambda html: [], lambda: CUSTOMER))
        found = gate.claimed('<p>כשר</p>', SimpleNamespace(passed=True))
        self.assertEqual(record['claims']['status'], 'NOT_READ')
        self.assertIn('could not be checked', found[0])


@unittest.skipIf(NO_BROWSER, 'NOT_RUN: OMNI_TESTS_NO_BROWSER=1')
class InTheBuild(unittest.TestCase):
    """The production worker job; the chain, the reviewer's request and the page gate are the real ones."""

    @classmethod
    def setUpClass(cls):
        from tests import test_site_full_page as F
        if not F.CHROMIUM:
            raise unittest.SkipTest('chromium is not installed')
        cls.F = F
        unittest.enterModuleContext(__import__('unittest').mock.patch.dict(os.environ, F.NO_WAY_OUT))

    def build(self, unsaid):
        F = self.F
        invented = F.PAGE.replace('</main>', '<p>כשר בהשגחת הרבנות</p></main>')
        F.Provider.unsaid = unsaid
        try:
            h, outcome = F.run_worker([invented, F.PAGE])
        finally:
            F.Provider.unsaid = ()
        return h, outcome

    def test_a_claim_nobody_wrote_is_sent_back_and_the_repaired_page_is_delivered(self):
        h, outcome = self.build(('כשר בהשגחת',))
        record = h.final['evidence_json']['site_route']['full_page']
        self.assertEqual(outcome, 'ready', (h.final.get('error_text'), record))
        self.assertEqual(record['claims']['status'], 'READ', record['claims'])
        self.assertEqual(record['claims']['findings'], [])
        self.assertGreaterEqual(record['claims']['reads'], 2)
        repair = next(c for c in self.F.Provider.log if c['role'] == 'developer')
        self.assertIn('the customer never wrote it', repair['user'])
        asked = next(c for c in self.F.Provider.log if c['role'] == 'qa_review')
        self.assertIn('page_blocks', asked['user'])


if __name__ == '__main__':
    unittest.main()


UNREAD = {'findings': []}                                   # no `claims` and `plain`: the reading cannot be used
READ = {'findings': [], 'claims': [], 'plain': [1]}


class Answers:
    """The model provider's double: each call takes the next answer; an exception is raised."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def complete_json(self, **kwargs):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class TheReadingIsAskedTwice(unittest.TestCase):
    def read(self, *answers):
        from omni_prod.product_review import ProductReviewExecutor
        from omni_prod.site_content.render import PAGE
        gateway = Answers(*answers)
        review = ProductReviewExecutor(None, gateway=gateway)
        review.claims = C.ClaimsReader(lambda html: ['שלום'], lambda: CUSTOMER)
        _, meta = review._llm_findings({PAGE: '<p>שלום</p>'}, None)
        return gateway.calls, review.claims.verdict('<p>שלום</p>'), meta['reviewer']

    def test_an_unusable_reading_is_asked_for_once_more(self):
        self.assertEqual(self.read(UNREAD, READ), (2, [], 'model'))
        self.assertEqual(self.read(RuntimeError('down'), READ), (2, [], 'model'))

    def test_a_usable_reading_is_asked_for_once_and_the_asking_stops_at_two(self):
        self.assertEqual(self.read(READ), (1, [], 'model'))
        self.assertEqual(self.read(UNREAD, UNREAD, READ), (2, None, 'model'))
        self.assertEqual(self.read(UNREAD, RuntimeError('down'), READ), (2, None, 'model'))
        self.assertEqual(self.read(RuntimeError('down'), RuntimeError('down'), READ), (2, None, 'unavailable'))

    def test_a_budget_stop_and_a_reviewer_that_reads_no_facts_are_asked_once(self):
        from omni_prod.model_policy import ModelPolicyViolation
        from omni_prod.product_review import ProductReviewExecutor
        self.assertEqual(self.read(ModelPolicyViolation('budget'), READ), (1, None, 'unavailable'))
        gateway = Answers(RuntimeError('down'), READ)
        ProductReviewExecutor(None, gateway=gateway)._llm_findings({}, None)
        self.assertEqual(gateway.calls, 1)


class APageThatWasNotReadIsNotRepaired(unittest.TestCase):
    """The real page gate around a chain that passed, with a reader the reviewer never answered."""

    def gate(self, reader=None, html=None):
        import json
        from omni_prod.autonomous_core import ExecutionReport
        from omni_prod.site_content import full_page as FP
        from tests.test_site_full_page import TheModification

        class Passed:
            def execute(self, **kwargs):
                return ExecutionReport(True, (), '')
        repo = TheModification().repo()
        if html:
            repo = {**repo, 'public/index.html': repo['public/index.html'].replace('</main>', html + '</main>')}
        canon = json.loads(repo[FP.CANON_JSON])
        reader = reader or C.ClaimsReader(lambda page: ['שלום'], lambda: CUSTOMER)
        return FP.FullPageGate(Passed(), canon, {}, claims=reader), repo

    def test_it_fails_as_not_verified_and_a_broken_page_still_fails_as_a_page(self):
        gate, repo = self.gate()
        report = gate.execute(repository=repo, spec=None)
        self.assertFalse(report.passed)
        self.assertEqual([f.acceptance_id for f in report.failures], ['gate-FULL_PAGE_UNVERIFIED'])
        gate, repo = self.gate(html='<p>הנחה של 30%</p>')
        ids = [f.acceptance_id for f in gate.execute(repository=repo, spec=None).failures]
        self.assertEqual(sorted(set(ids)), ['gate-FULL_PAGE', 'gate-FULL_PAGE_UNVERIFIED'])

    def test_a_page_too_long_to_read_is_the_pages_own_fault(self):
        gate, repo = self.gate(C.ClaimsReader(lambda page: ['א' * (C.TEXT_MAX + 1)], lambda: CUSTOMER))
        report = gate.execute(repository=repo, spec=None)
        self.assertEqual([f.acceptance_id for f in report.failures], ['gate-FULL_PAGE'])
        self.assertIn('shorten it', report.failures[0].message)

    def build(self, gate, repo):
        from omni_prod.autonomous_core import AutonomousProductEngine
        from omni_prod.product_spec import ProductSpec
        from omni_prod.repository_patch import parse_patch
        from tests.test_site_full_page import PROMPT, ThePlatformsFiles
        spec = ThePlatformsFiles().installed().architect.create_spec(PROMPT)
        self.assertIsInstance(spec, ProductSpec)
        asked = []

        class Repairer:
            def repair(self, **kwargs):
                asked.append([f['acceptance_id'] for f in kwargs['failures']])
                return None

        class Same:
            def create_spec(self, prompt, *a, **k):
                return spec

            def generate(self, spec):
                return parse_patch({'files': [{'path': k, 'content': v} for k, v in repo.items()]})
        engine = AutonomousProductEngine(architect=Same(), generator=Same(), repairer=Repairer(), executor=gate,
                                         max_repair_rounds=2)
        return engine.build(PROMPT), asked

    def test_the_build_asks_no_repair_of_the_page(self):
        result, asked = self.build(*self.gate())
        self.assertEqual((result.status, result.stop_reason, asked), ('failed', 'not_verified', []))

    def test_the_build_repairs_a_broken_page_and_never_hands_over_the_unread_facts(self):
        result, asked = self.build(*self.gate(html='<p>הנחה של 30%</p>'))
        self.assertTrue(asked)
        self.assertEqual({i for ids in asked for i in ids} - {'NO_PROGRESS'}, {'gate-FULL_PAGE'})

    def test_a_change_asks_no_repair_of_the_page_either(self):
        from omni_prod.modifier_engine import run_free_repair
        from tests.test_site_full_page import PROMPT, ThePlatformsFiles
        gate, repo = self.gate()
        spec = ThePlatformsFiles().installed().architect.create_spec(PROMPT)

        def asked(first):
            seen = []

            class Repairer:
                def repair(self, **kwargs):
                    seen.append([f['acceptance_id'] for f in kwargs['failures']])
                    return None
            from types import SimpleNamespace
            assessment = SimpleNamespace(acceptance_ids=(first,), reason='x', category='system_bug')
            run_free_repair(spec=spec, repository=repo, assessment=assessment, followup='x', repairer=Repairer(),
                            executor=gate)
            return seen
        self.assertEqual(len(asked('gate-FULL_PAGE')), 1)
        self.assertEqual(asked('gate-FULL_PAGE_UNVERIFIED'), [])
