"""A declined payment integration must not block the owner's intake conversation.

The production brief said "payment at the studio; do not build payment on the
site". Its validated not_required decision survived every brief revision, but
the feasibility check still reported an unavailable payment integration.
"""
import unittest

from omni_prod import discovery
from omni_prod.intake.contract import build as build_requirements
from omni_prod.planning.feasibility import assess
from omni_prod.semantic_capabilities import overrides


class PaymentExclusionLoop(unittest.TestCase):
    @staticmethod
    def _brief(prompt, evidence):
        brief = discovery.start(prompt)
        brief.semantic_decisions = [{
            'key': 'integration.payment', 'decision': 'not_required',
            'evidence': evidence, 'reason': 'The customer excluded online payment',
        }]
        return brief

    def test_payment_at_the_studio_is_not_a_payment_integration(self):
        sentence = 'התשלום בסטודיו. אל תבנה תשלום באתר.'
        brief = self._brief('אתר לסטודיו עם מחירון שיעורים. ' + sentence, sentence)
        self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt),
                         {'integration.payment': 'not_required'})
        contract = build_requirements(brief)
        self.assertNotIn('payments', {item['kind'] for item in contract.integrations})
        self.assertNotIn('integration: payments', {item.item for item in assess(contract).findings})

    def test_a_real_online_payment_request_cannot_be_silently_removed(self):
        brief = self._brief('אתר לסטודיו. צריך תשלום באשראי באתר.', 'צריך תשלום באשראי באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {})
        self.assertIn('payments', {item['kind'] for item in build_requirements(brief).integrations})

    def test_a_positive_request_after_a_negative_clause_still_counts(self):
        prompt = 'אתר לסטודיו. בלי תשלום באתר, אבל כן צריך סליקה באשראי באתר.'
        brief = self._brief(prompt, 'בלי תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})
        self.assertIn('payments', {item['kind'] for item in build_requirements(brief).integrations})

    def test_not_only_payment_is_still_an_explicit_request(self):
        prompt = 'אני רוצה לא רק תשלום באתר אלא גם הזמנות.'
        brief = self._brief(prompt, 'לא רק תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})

    def test_refusing_to_give_up_payment_keeps_the_request(self):
        prompt = 'אני לא מתכוון לוותר על תשלום באתר.'
        brief = self._brief(prompt, 'לא מתכוון לוותר על תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})

    def test_double_negation_keeps_the_payment_request(self):
        prompt = 'לא בלי תשלום באתר.'
        brief = self._brief(prompt, 'לא בלי תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt), {})

    def test_no_need_for_payment_is_an_exclusion(self):
        prompt = 'המחירון מוצג באתר. אין צורך בתשלום באתר.'
        brief = self._brief(prompt, 'אין צורך בתשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt),
                         {'integration.payment': 'not_required'})

    def test_do_not_build_any_payment_is_an_exclusion(self):
        prompt = 'המחירון מוצג באתר. אל תבנה שום תשלום באתר.'
        brief = self._brief(prompt, 'אל תבנה שום תשלום באתר')
        self.assertEqual(overrides(brief.semantic_decisions, prompt=prompt),
                         {'integration.payment': 'not_required'})


    def test_the_other_ways_people_say_no_payment_end_the_loop(self):
        for sentence in ('לא לחבר תשלום באשראי.', 'לא לשים תשלום באתר.', 'אל תחבר סליקה באתר.', 'האתר לא יכלול תשלום באשראי.',
                         'אל תשים דף תשלום באתר.', 'לא מעוניין בתשלום באתר.', 'תוריד את התשלום באתר.', 'בלי סליקה.', 'no online payment.'):
            with self.subTest(sentence=sentence):
                brief = self._brief('אתר לסטודיו עם מחירון שיעורים. ' + sentence, sentence)
                self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {'integration.payment': 'not_required'})
                contract = build_requirements(brief)
                self.assertNotIn('payments', {item['kind'] for item in contract.integrations})
                self.assertNotIn('integration: payments', {item.item for item in assess(contract).findings})

    def test_a_denied_opt_out_is_a_payment_request(self):
        for sentence in ('אי אפשר בלי תשלום באתר.', 'אל תוריד את התשלום באתר.', 'לא להסיר את התשלום באתר.',
                         'You cannot sell here without online payment.', 'תוריד את הטלפון ותוסיף תשלום באתר.', 'אין בעיה, תוסיף תשלום באתר.'):
            with self.subTest(sentence=sentence):
                brief = self._brief('אתר לסטודיו. ' + sentence, sentence)
                self.assertEqual(overrides(brief.semantic_decisions, prompt=brief.prompt), {})


if __name__ == '__main__':
    unittest.main()
