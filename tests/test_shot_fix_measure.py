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


def settled_reader(actual, quoted='0.09', state=None):
    """The real ReservedShotReader over a service that returns a settled reservation (the shape ReservationService.get returns)."""
    res = B.Reservation('irs_9', 'k', 'usr_1', 'prj_1', 'intake', None, Decimal(quoted), state or B.SETTLED, 'CONFIRMED',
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
