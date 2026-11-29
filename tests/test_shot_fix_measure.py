"""Warehouse 124, the owner's decision of 2026-11-29: "for now only measurement". An image round is not charged to the customer. The reservation stays the company's cost guard; the settled reservation's
   actual cost is written on the round's model_call line with `billing: 'measure_only'`. An unknown billing value raises."""
from __future__ import annotations

import json
import os
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod import shot_fix as SF
from omni_prod.intake import budget as B
from tests.shot_fix_support import FIX_ANSWER, Reader
from tests.test_shot_fix import run_round


def settled_reader(actual, quoted='0.09', state=None, cost_state='CONFIRMED'):
    """The real ReservedShotReader over a service that returns a settled reservation (the shape ReservationService.get returns)."""
    res = B.Reservation('irs_9', 'k', 'usr_1', 'prj_1', 'intake', None, Decimal(quoted), state or B.SETTLED, cost_state,
                        None if actual is None else Decimal(actual), None, None, 'openai', 'gpt-6.1-sol',
                        {'ok': True, 'raw': FIX_ANSWER}, {})

    class Svc:
        def reserve(self, **k):
            return mock.Mock(id='irs_9', state=B.RESERVED)

        def mark_enqueued(self, rid):
            pass

        def get(self, rid, account_id=None):
            return res
    return SF.ReservedShotReader(Svc(), lambda i: None, account_id='usr_1', project_id='prj_1', request_key='k', caps=None)


def model_call(record):
    return next(line for line in record['evidence'] if line['stage'] == 'model_call')


class AnImageRoundIsMeasuredAndNotBilled(unittest.TestCase):
    def test_the_actual_cost_is_recorded_and_the_customer_is_charged_nothing(self):
        with mock.patch.object(B, 'quote', return_value=object()):
            record, _, _ = run_round(settled_reader('0.0421'))
        line = model_call(record)
        self.assertEqual(record['outcome'], 'fix_ready')
        self.assertEqual((line['billing'], line['customer_charged_usd']), ('measure_only', '0'))
        self.assertEqual((line['provider_cost_usd'], line['quoted_usd'], line['cost_measured']), ('0.0421', '0.09', True))
        self.assertEqual((line['reservation_id'], line['cost_state']), ('irs_9', 'CONFIRMED'))

    def test_a_cost_that_could_not_be_measured_is_said_so_and_never_zero(self):
        with mock.patch.object(B, 'quote', return_value=object()):
            record, _, _ = run_round(settled_reader(None, state=B.UNKNOWN))
        line = model_call(record)
        self.assertFalse(line['ok'])
        self.assertEqual((line['billing'], line['customer_charged_usd'], line['cost_measured'], line['provider_cost_usd']),
                         ('measure_only', '0', False, None))

    def test_an_estimated_cost_is_recorded_as_an_estimate_and_not_as_measured(self):
        for cost_state, measured in (('CONFIRMED', True), ('CONFIRMED_ZERO', True), ('ESTIMATED', False)):
            with self.subTest(cost_state=cost_state), mock.patch.object(B, 'quote', return_value=object()):
                actual = '0' if cost_state == 'CONFIRMED_ZERO' else '0.0421'
                line = model_call(run_round(settled_reader(actual, cost_state=cost_state))[0])
                self.assertEqual((line['cost_measured'], line['cost_basis'], line['provider_cost_usd']), (measured, cost_state, actual))

    def test_the_failed_unexpected_line_carries_the_billing_and_the_cost_too(self):
        class Odd(Reader):
            reservation_id, actual_usd, quoted_usd = 'irs_88', Decimal('0.0123'), Decimal('0.09')

            def read(self, **k):
                raise KeyError('internal detail')
        line = model_call(run_round(Odd())[0])
        self.assertEqual((line['code'], line['billing'], line['customer_charged_usd'], line['provider_cost_usd'], line['quoted_usd']),
                         ('unexpected', 'measure_only', '0', '0.0123', '0.09'))

    def test_the_quote_is_kept_from_the_reserve_when_the_round_does_not_settle_in_time(self):
        class Svc:
            def reserve(self, **k):
                return mock.Mock(id='irs_77', state=B.RESERVED)

            def mark_enqueued(self, rid):
                pass

            def get(self, *a, **k):
                return mock.Mock(state=B.EXECUTING)
        reader = SF.ReservedShotReader(Svc(), lambda i: None, account_id='usr_1', project_id='prj_1', request_key='k', caps=None,
                                       wait_seconds=0, sleep=lambda s: None)
        with mock.patch.object(B, 'quote', return_value=B.Quote(Decimal('0.09'), {})):
            record, _, _ = run_round(reader)
        line = model_call(record)
        self.assertEqual((line['code'], line['reservation_id'], line['quoted_usd'], line['cost_measured'], line['provider_cost_usd']),
                         ('late', 'irs_77', '0.09', False, None))

    def test_the_cost_is_on_the_servers_record_and_never_in_what_the_customer_is_sent(self):
        with mock.patch.object(B, 'quote', return_value=object()):
            record, _, _ = run_round(settled_reader('0.0421'))
        text = json.dumps(SF.customer_record(record), ensure_ascii=False)
        for word in ('0.0421', 'provider_cost_usd', 'measure_only', 'customer_charged_usd', 'quoted_usd'):
            self.assertNotIn(word, text)

    def test_the_default_is_measure_only_and_any_other_value_raises(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('OMNI_SHOT_FIX_BILLING', None)
            self.assertEqual(SF.billing(), 'measure_only')
        for bad in ('charge', 'on', 'per_round', 'x'):
            with self.subTest(value=bad), mock.patch.dict(os.environ, {'OMNI_SHOT_FIX_BILLING': bad}), self.assertRaises(ValueError):
                SF.billing()
        with self.assertRaises(ValueError):
            SF.measured(Reader(FIX_ANSWER), 'charge')

    def test_an_unknown_billing_value_stops_the_round_before_anything_is_stored(self):
        from omni_prod.conversation.store import MemoryConversationStore
        from tests.shot_fix_support import MemoryAttachments
        store, attachments = MemoryConversationStore(), MemoryAttachments()
        with mock.patch.dict(os.environ, {'OMNI_SHOT_FIX_BILLING': 'charge'}), self.assertRaises(ValueError):
            run_round(Reader(FIX_ANSWER), store=store, attachments=attachments)
        self.assertEqual(store.messages_for('prj_1', limit=5), [])


if __name__ == '__main__':
    unittest.main()


class AnApplyOfAStoredFixIsFreeToTheCustomerInMeasureMode(unittest.TestCase):
    """The owner, 2026-11-29: the "apply fix" click is free in measure mode too; only its cost is recorded. The real route and
    worker are proved in tests/test_shot_fix_routes_pg.py; these are the two decisions they call."""

    def test_the_apply_is_admitted_with_no_credits_whatever_the_modification_price(self):
        for price in (30, 1, 500):
            self.assertEqual(SF.apply_credits(price, 'measure_only'), 0)

    def test_an_unknown_billing_mode_raises_in_both_decisions(self):
        with self.assertRaises(ValueError):
            SF.apply_credits(30, 'per_credit')
        with self.assertRaises(ValueError):
            SF.apply_measured('0.01', [], 'basis', 'per_credit')

    def test_the_applied_fixs_evidence_has_the_fields_of_the_image_read_line(self):
        got = SF.apply_measured(Decimal('0.0123'), [], 'ledger', 'measure_only')
        self.assertEqual(got, {'billing': 'measure_only', 'cost_basis': 'ledger', 'cost_measured': True, 'provider_cost_usd': '0.0123',
                               'customer_charged_credits': 0, 'customer_charged_usd': '0'})
        self.assertEqual(set(got) - set(SF.measured(settled_reader('0.01'), 'measure_only')), {'customer_charged_credits'})

    def test_a_cost_with_a_named_gap_is_not_marked_measured_and_never_zero_by_default(self):
        got = SF.apply_measured(Decimal('0'), [{'gap': 'price_missing'}], 'ledger', 'measure_only')
        self.assertFalse(got['cost_measured'])

    def test_a_measured_cost_of_exactly_zero_is_recorded_as_zero_and_measured(self):
        got = SF.apply_measured(Decimal('0'), [], 'ledger', 'measure_only')
        self.assertEqual((got['provider_cost_usd'], got['cost_measured']), ('0', True))

    def test_the_charge_is_the_reservations_credits_and_a_bad_value_raises(self):
        got = SF.apply_measured(Decimal('0.2'), [], 'ledger', 'measure_only', 30)
        self.assertEqual((got['billing'], got['customer_charged_credits'], got['customer_charged_usd']), ('settled', 30, None))
        for bad in (-1, True, '0', None, 1.5):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                SF.apply_measured(Decimal('0'), [], 'ledger', 'measure_only', bad)

    def test_the_route_admits_a_shot_fix_apply_with_no_credits_and_any_other_modification_with_its_price(self):
        try:
            from omni_prod import investor_app as IA
        except ImportError as exc:                                           # a container without fastapi runs this in CI
            self.skipTest(f'omni_prod.investor_app needs its web dependencies: {exc}')
        from types import SimpleNamespace
        with mock.patch.dict(os.environ, {'OMNI_SHOT_FIX_BILLING': 'measure_only'}):
            self.assertEqual(IA._apply_credits(SimpleNamespace(shot_fix=None)), IA._MODIFICATION_CREDITS)
            self.assertEqual(IA._apply_credits(SimpleNamespace(shot_fix='a' * 64)), 0)
        with mock.patch.dict(os.environ, {'OMNI_SHOT_FIX_BILLING': 'per_credit'}):
            self.assertEqual(IA._apply_credits(SimpleNamespace(shot_fix=None)), IA._MODIFICATION_CREDITS)   # never read
            with self.assertRaises(ValueError):
                IA._apply_credits(SimpleNamespace(shot_fix='a' * 64))
