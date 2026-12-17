"""The owner lifted the length and cost limits of HIS led conversation (chat, 2026-12-17, relayed by the orchestrating session):

    "שאין הגבלה של מילים ותווים וטוקנים ולא הגבלה של שום דבר. הכל פתוח. שתמיד המודל עונה."

Why: production cut the model's JSON at 700 output tokens twice (finish_reason=max_tokens, the "בית הזית" brief and the game brief, 16:49Z), and the
per-call bound of 0.05 was what had held the allowance at 700. It is a money decision for the owner's account only: the led conversation runs on his
account alone (free_conversation.led()), and every other account and flag keeps its bounds. The loop's own bound stays (CLAUDE.md section 3: every
loop has a limit): LED_CALL_MAX_USD 0.10 (what a call of unknown cost counts as; was the quote bound 0.05), LED_CONVERSATION_CAP_USD 5.00 (was 0.50), LED_MAX_CALLS 60 (was 24), LED_MAX_TOKENS 4000 (was 700).
Every test drives the real code on the path; the model is the only stand-in.
"""
from __future__ import annotations

import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(__file__))
import test_free_conversation as T  # noqa: E402
import test_led_conversation as L  # noqa: E402

from omni_prod import discovery as d  # noqa: E402
from omni_prod.intake import budget as B  # noqa: E402
from omni_prod.intake import conversation_agent as agent  # noqa: E402
from omni_prod.intake import free_conversation as FC  # noqa: E402
from omni_prod.intake import interpreter as I  # noqa: E402
from omni_prod.intake import model_led as ML  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

OTHER_ACCOUNT = 'usr_notTheOwner0000000'


def _made(cost, n=1):
    return [{'role': 'assistant', 'interpretation': {'fc_call': {'cost': str(cost), 'state': 'made', 'mode': 'led'}}}] * n


class A_TheOwnersBounds(unittest.TestCase):
    def test_a_the_four_values_are_the_owners(self):
        self.assertEqual((ML.LED_MAX_TOKENS, ML.LED_CALL_MAX_USD, ML.LED_CONVERSATION_CAP_USD, ML.LED_MAX_CALLS),
                         (4000, Decimal('0.10'), Decimal('5.00'), 60))

    def test_b_a_led_conversation_still_has_a_bound_on_calls_and_money(self):
        self.assertEqual(ML.led_bound([]), Decimal('0.10'))                                   # a fresh conversation: a call of unknown cost counts as 0.10
        self.assertEqual(ML.led_bound(_made('0', 59)), Decimal('0.10'))                       # the 60th call is allowed
        with self.assertRaises(FC.CallBoundExceeded):
            ML.led_bound(_made('0', 60))                                                      # the 61st is not: the loop's bound stays
        self.assertEqual(ML.led_bound(_made('4.99')), Decimal('0.01'))                        # what is left of the cap, when less than the per-call bound
        with self.assertRaises(FC.CallBoundExceeded):
            ML.led_bound(_made('5.00'))
        with self.assertRaises(FC.CallBoundExceeded):
            ML.led_bound([{'role': 'assistant', 'interpretation': {'fc_call': {'cost': 'x'}}}])   # unreadable: fail closed

    def test_c_a_conversation_the_old_bounds_would_have_closed_still_gets_its_answer(self):
        # 30 calls and 1.00 spent: over the old 24 calls and 0.50 cap, well inside the owner's 60 calls and 5.00
        self.assertEqual(ML.led_bound(_made('0.0334', 30)), Decimal('0.10'))
        with self.assertRaises(FC.CallBoundExceeded):
            FC.writer_bound(_made('0.0334', 30))                                              # the writer's own bounds are unchanged


class B_NothingElseMoves(unittest.TestCase):
    def test_d_the_writer_and_every_other_account_keep_the_old_bounds(self):
        self.assertEqual((FC.WRITER_CALL_MAX_USD, FC.WRITER_CONVERSATION_CAP_USD, FC.WRITER_MAX_CALLS), (Decimal('0.05'), Decimal('0.50'), 24))
        self.assertEqual(FC.writer_bound([]), Decimal('0.05'))
        self.assertEqual(FC.writer_bound(_made('0.46')), Decimal('0.04'))
        with self.assertRaises(FC.CallBoundExceeded):
            FC.writer_bound(_made('0', 24))
        with self.assertRaises(FC.CallBoundExceeded):
            FC.writer_bound(_made('0.50'))

    def test_e_the_output_allowance_is_the_owners_only_in_a_led_turn_of_his_account(self):
        with T._env('owner_led'):
            with L._Scope(OWNER_ACCOUNT_ID):
                self.assertEqual(I.max_tokens_for(), 4000)
            with L._Scope(OTHER_ACCOUNT):                                                     # another account: not a led turn at all
                self.assertFalse(FC.led())
                self.assertEqual(I.max_tokens_for(), I.MAX_OUTPUT_TOKENS)
        with T._env('owner'):                                                                 # the flag `owner`: the same agent, not led
            with L._Scope(OWNER_ACCOUNT_ID):
                self.assertEqual(I.max_tokens_for(), I.MAX_OUTPUT_TOKENS)
        with T._env('off'):
            with L._Scope(OWNER_ACCOUNT_ID):
                self.assertEqual(I.max_tokens_for(), I.MAX_OUTPUT_TOKENS)


class C_AWholeTurnUnderTheOwnersBounds(unittest.TestCase):
    """The real supervisor, the real worker route and the real reservation payload; the provider's answer is the only stand-in."""

    def _turn(self, spent_calls, spent_each):
        svc = L.LedService([L.reply('הבנתי, מסעדה. איזה סגנון תרצו?')])
        with T._env('owner_led', **L.ENV, **L.H_TheMoney.MODEL_ON):
            sup = L.H_TheMoney().supervisor(svc)
            for n in range(spent_calls):
                sup.store.add_message(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content=f'קודם {n}',
                                      interpretation={'fc_call': {'cost': str(spent_each), 'state': 'made', 'mode': 'led'}})
            import logging
            with self.assertNoLogs('omni_prod', logging.ERROR) if spent_calls else _null():
                turn = sup.turn(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, message=L.SITE, lang='he', request_key='rk-owner-caps')
        return svc, turn

    def test_f_a_turn_after_thirty_calls_and_one_dollar_reaches_the_model_with_4000_tokens(self):
        svc, turn = self._turn(30, Decimal('0.0334'))
        self.assertEqual(len(svc.reserved), 1)                                                # the old bounds (24 calls, 0.50) refused this turn
        self.assertEqual(svc.reserved[0]['payload']['max_tokens'], 4000)
        self.assertTrue(turn.reply)

    def test_g_a_turn_after_sixty_calls_is_still_closed_by_the_loops_bound(self):
        svc = L.LedService([L.reply('לא אמור להיקרא')])
        with T._env('owner_led', **L.ENV, **L.H_TheMoney.MODEL_ON):
            sup = L.H_TheMoney().supervisor(svc)
            for n in range(60):
                sup.store.add_message(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content=f'קודם {n}',
                                      interpretation={'fc_call': {'cost': '0', 'state': 'made', 'mode': 'led'}})
            with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
                sup.turn(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, message=L.SITE, lang='he', request_key='rk-60')
        self.assertEqual(svc.reserved, [])
        self.assertTrue(any('LED_CALL_BOUND' in x for x in logs.output), logs.output)


class E_EveryCallOfALedTurnIsCounted(unittest.TestCase):
    """Review of 8c03e2ee, B-1: a led turn that ends as a question answered by the model (no brief yet) returned before the call was recorded, so the
    conversation's bound never counted it: 150 such turns made 126 paid calls with no record."""

    def test_i_question_turns_are_counted_and_the_bound_stops_them(self):
        from unittest import mock
        svc = L.LedService([{**L.reply('אני יכול לבנות אתרים ומשחקים. מה תרצו לבנות?'), 'is_request': False}])
        with mock.patch.object(ML, 'LED_MAX_CALLS', 4), T._env('owner_led', **L.ENV, **L.H_TheMoney.MODEL_ON):
            sup = L.H_TheMoney().supervisor(svc)
            for i in range(7):
                sup.turn(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, message='מה אתה יודע לעשות?', lang='he', request_key=f'q{i}')
            counted = FC.calls_made(sup.store.messages_for(L.PROJECT, limit=100))[0]
        self.assertEqual((len(svc.reserved), counted), (4, 4))            # every paid call has its record, and the fifth turn makes no call

    def test_j_a_refused_product_type_is_counted_too(self):
        from unittest import mock
        svc = L.LedService([{**L.reply('זה עוד לא נבנה כאן.'), 'is_request': True, 'product_family': 'mobile_app'}])
        with mock.patch.object(ML, 'LED_MAX_CALLS', 2), T._env('owner_led', **L.ENV, **L.H_TheMoney.MODEL_ON):
            sup = L.H_TheMoney().supervisor(svc)
            for i in range(4):
                sup.turn(project_id=L.PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אפליקציה לאייפון למשחקים', lang='he', request_key=f'm{i}')
            counted = FC.calls_made(sup.store.messages_for(L.PROJECT, limit=100))[0]
        self.assertEqual(len(svc.reserved), counted)
        self.assertLessEqual(counted, 2)


class _null:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class D_TheQuoteOnTheOwnersBrief(unittest.TestCase):
    def test_h_the_worst_case_quote_of_the_1688_character_brief_at_4000_tokens_fits_the_new_bound(self):
        """An ESTIMATE of the worst case (the Venice profile of the owner's account, not a measured settlement)."""
        with T._env('owner_led', OMNI_INTAKE_PROVIDER='venice'):
            profile = agent.venice_profile()
            with L._Scope(OWNER_ACCOUNT_ID):
                brief = d.start(L.STARS, d.GUIDED)
                ctx = {'open_items': [{'id': f'q{i}', 'about': 'א' * 100, 'asked': 0, 'asked_out': False, 'sensitive': False,
                                       'options': [{'id': 'a', 'label': 'ב' * 30}] * 3} for i in range(5)],
                       'cannot_build_here': ['ג' * 30] * 4, 'not_recorded': [], 'turns_without_progress': 0, 'customer_excluded': [],
                       'summary': {'shown': False, 'current': False}}
                user = I.contextual_user(L.STARS[:1500], brief, [{'role': 'customer', 'content': 'ד' * 300}] * 4,
                                         {'builds_now': ['website', 'game'], 'not_yet': ['x'] * 6}, ctx)
                quote = B.quote(system=I.system_for(), user=user, max_tokens=ML.LED_MAX_TOKENS, task='conversation', venice_profile=profile)
        self.assertLess(quote.amount_usd, ML.LED_CALL_MAX_USD)
        self.assertGreater(quote.amount_usd, FC.WRITER_CALL_MAX_USD)           # the old 0.05 bound could not have held 4000 tokens: that is the decision


if __name__ == '__main__':
    unittest.main()
