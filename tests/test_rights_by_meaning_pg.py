"""The reading of omni_prod/rights_meaning.py on the real rail: PostgreSQL, budget.ReservationService and the intake worker's reservation_worker.execute_reservation behind the real
gateway; only the provider's HTTP client is scripted (tests/test_shot_fix_pg.Transport), so no live model is asked. Skipped, not faked, without M4D2_DATABASE_URL; the
intake-budget-pg job runs it."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from omni_prod import rights_meaning as RM
from omni_prod.intake import budget as B
from omni_prod.intake import reservation_worker as RW
from omni_prod.intake.worker_route import ReservedWorkerInterpreter
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests import test_image_reading_pg as IRPG
from tests.test_shot_fix_pg import Transport, gateway_with

TEXT = 'A game like Pokemon with arenas'
GOOD = {'references': [{'quote': 'A game like Pokemon', 'names': ['Pokemon'], 'spellings': [], 'kind': 'inspiration', 'instead': 'a creature game', 'ordinary_word': False}]}


class OnTheRealRail(IRPG.PG):
    """The database and the environment of the picture reading's test; its own tests are not run again here."""

    def interpreter(self, enqueue=None):
        return ReservedWorkerInterpreter(self.svc, enqueue or self.enqueue, account_id=OWNER_ACCOUNT_ID, project_id=self.project, request_key=None, caps=B.caps_from_env())

    def admit(self, doc=GOOD, enqueue=None):
        self.transport = Transport(doc=doc)
        return RM.admit(self.objects, self.interpreter(enqueue), text=TEXT, account_id=OWNER_ACCOUNT_ID, project_id=self.project, project_key=f'k-{self.project}')

    def setUp(self):
        super().setUp()
        self.objects = MemoryArtifactStore()
        p = mock.patch.dict(os.environ, {RM.FLAG: 'owner'})
        p.start()
        self.addCleanup(p.stop)

    def enqueue(self, reservation_id):
        RW.execute_reservation(self.pool, reservation_id, gateway_factory=gateway_with(self.transport))

    def rows(self):
        return self.sql('SELECT r.state, s.scope, r.actual_usd FROM intake_reservations r JOIN intake_reservation_scopes s ON s.reservation_id = r.id '
                        "WHERE r.project_id = %s AND s.scope LIKE 'rights:%%' ORDER BY r.idempotency_key", (self.project,))

    def test_one_call_is_reserved_in_its_own_scope_settled_and_not_paid_twice(self):
        item = self.admit()
        self.assertEqual((item['meaning']['basis'], item['meaning']['references'][0]['names'], len(Transport.calls)), ('model', ['Pokemon'], 1))
        self.assertIn(TEXT, Transport.calls[0]['user'])
        (row,) = self.rows()
        self.assertEqual((row[0], row[1]), ('SETTLED', f'rights:{OWNER_ACCOUNT_ID}:{self.project}'))
        self.assertGreater(row[2], 0)
        self.assertEqual(self.svc.conversation_usage(f'project:{OWNER_ACCOUNT_ID}:{self.project}')['turns'], 0)       # not a turn of the conversation
        self.objects.objects.clear()                                                                                    # the kept reading is gone: the reservation still answers
        self.admit()
        self.assertEqual((len(Transport.calls), len(self.rows())), (1, 1))

    def test_a_wrong_answer_settles_what_it_cost_and_the_old_gate_asks(self):
        with self.assertRaises(RM.RightsQuestion) as ctx:
            self.admit({'references': [{**GOOD['references'][0], 'quote': 'a game like Zelda'}]})
        self.assertEqual(ctx.exception.card['basis'], 'floor')
        self.assertEqual([r[0] for r in self.rows()], ['SETTLED'] * RM.CALLS_PER_TEXT)

    def test_a_queue_that_is_down_holds_no_money(self):
        with self.assertRaises(RM.RightsQuestion):
            self.admit(enqueue=mock.Mock(side_effect=ConnectionError('down')))
        self.assertEqual([r[0] for r in self.rows()], ['RELEASED'])
        self.assertEqual(self.admit()['meaning']['basis'], 'model')


for _name in [n for n in dir(IRPG.PG) if n.startswith('test_')]:
    setattr(OnTheRealRail, _name, None)


if __name__ == '__main__':
    unittest.main()
