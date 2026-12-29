"""OMNI_RIGHTS_BY_MEANING on the API: the question about rights is asked BEFORE a quote, an approval, a reservation or a job exists (the owner, 2026-12-28). The real routes of
investor_app and the real reader and store of omni_prod/rights_meaning.py run; the account lookup and the reservation rail are doubles and the model's answers are scripted.
The rail itself runs on a real PostgreSQL in tests/test_rights_by_meaning_pg.py."""
from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from omni_prod import investor_app as IA
from omni_prod import rights_meaning as RM
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests.test_rights_by_meaning import KEY, ON, P, Rail, ref

TEXT = 'A game with Pikachu himself ' + 'f' * 16
ANSWER = [ref('Pikachu himself', 'exact_use', ['Pikachu'], 'a small creature')]


class Reached(Exception):
    """The step after the question: a quote or a reservation begins."""


class Api(unittest.TestCase):
    def setUp(self):
        self.account, self.rail, self.store = SimpleNamespace(id=OWNER_ACCOUNT_ID), Rail(ANSWER), MemoryArtifactStore()
        self.money = mock.Mock(side_effect=Reached)
        contract = SimpleNamespace(prompt=TEXT, id='bc_1', contract_fingerprint='f', output_family='')
        v28 = mock.MagicMock()
        v28.resolve_project_key.side_effect = lambda **kw: (self.account, KEY)
        v28.engine.workspace.storage = self.store
        v28.subscriptions.plan_for = self.money
        v28._rights_evidence = {}
        for name, value in {'_v28': v28, '_v28_pool': None, '_v28_bearer': lambda r: 't', '_require_durable_backend': lambda *a: None,
                            '_supervisor': lambda key, account: SimpleNamespace(_interpreter=lambda *a: self.rail.interpreter()), '_m5_resolve_build_contract': lambda **kw: contract,
                            '_require_photo_answer': lambda *a, **kw: None, 'PostgresBuildContractRepository': lambda pool: SimpleNamespace(get=lambda *a, **kw: contract),
                            '_brief_prompt': lambda *a: (None, SimpleNamespace(fingerprint='f' * 64)), '_bind_execution_plan': lambda *a: None, 'ProductArchitect': mock.Mock(),
                            'PostgresSpecRepository': mock.Mock(), 'PostgresModificationRepository': mock.Mock(), '_internal_qa_funding': self.money}.items():
            p = mock.patch.object(IA, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.env(ON)

    def env(self, values):
        p = mock.patch.dict(os.environ, values)
        p.start()
        self.addCleanup(p.stop)

    def routes(self):
        request = SimpleNamespace(query_params={}, headers={})
        return {'approval': lambda: IA.v28_build_approval(P, IA.V28ApprovalRequest(build_contract_id='bc_12345678', brief_revision=1), request),
                'build': lambda: IA.v28_build_async(P, IA.V27BuildRequest(prompt='build it', build_contract_id='bc_12345678'), request),
                'change': lambda: IA.v28_propose_modification(P, 'v1', IA.V28ModificationRequest(followup=TEXT), request)}

    def test_every_paid_door_asks_first_and_goes_on_by_itself_after_one_answer(self):
        for name, call in self.routes().items():
            with self.subTest(name):
                self.store.objects.clear()
                self.rail = Rail(ANSWER)
                self.money.reset_mock()
                with self.assertRaises(HTTPException) as ctx:
                    call()
                detail = ctx.exception.detail
                self.assertEqual((ctx.exception.status_code, detail['error'], self.money.call_count), (409, 'rights_question', 0))
                self.assertEqual(set(detail['messages']), {'he', 'en', 'ar'})
                card = detail['rights']
                said = IA.v28_rights_answer(P, IA.V28RightsAnswer(digest=card['digest'], basis=card['basis'], version=card['version'], lang='ar', answers={'0': 'original'}), None)
                self.assertEqual(said['recorded'], {'0': {'choice': 'original'}})
                with self.assertRaises(Reached):
                    call()
                self.assertEqual(len(self.rail.asked), 1)                       # read once for the approval, the build and the retry

    def test_another_account_and_the_flag_off_ask_no_model_and_keep_nothing(self):
        for account, flag in (('usr_other', 'owner'), (OWNER_ACCOUNT_ID, 'off')):
            self.account.id = account
            self.env({RM.FLAG: flag})
            for call in self.routes().values():
                with self.assertRaises(Reached):
                    call()
            with self.assertRaises(HTTPException) as ctx:
                IA.v28_rights_answer(P, IA.V28RightsAnswer(digest='a' * 64, basis='model', version='v1', lang='he', answers={'0': 'original'}), None)
            self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual((self.rail.asked, self.store.objects), ([], {}))

    def test_a_store_that_fails_starts_no_paid_build_and_says_so_in_three_languages(self):
        self.store.put_bytes = mock.Mock(side_effect=OSError('down'))
        for call in self.routes().values():
            with self.assertRaises(HTTPException) as ctx:
                call()
            self.assertEqual((ctx.exception.status_code, set(ctx.exception.detail['messages'])), (503, {'he', 'en', 'ar'}))
        self.money.assert_not_called()

    def test_the_customers_own_evidence_route_cannot_write_a_decision(self):
        from omni_prod.rights_ip import RightKind, RightsEvidence
        row = RightsEvidence('x', RightKind.COPYRIGHT, RM.SUBJECT, 'recorded_decision', P).to_dict()      # all that a customer's evidence can hold
        self.assertIsNone(RM.item_of([row]))
        self.assertNotIn('meaning', row)

    def test_the_mark_of_an_addition_is_never_read(self):
        for mark in ('[[148ai-game-add:' + 'a' * 64 + ']]', '[[148ai-game-add-again:' + 'a' * 64 + ']]'):
            self.assertEqual(IA._rights_by_meaning(mark, project_id=P, account_id=OWNER_ACCOUNT_ID, request=None, key=KEY), [])
        self.assertEqual((self.rail.asked, self.store.objects), ([], {}))

    def test_a_continued_build_of_the_same_request_takes_the_same_decision_with_no_second_reading(self):
        text = 'A game like Pokemon'
        self.rail = Rail([ref(text, 'inspiration', ['Pokemon'], 'a creature game')])
        first, again = (IA._rights_by_meaning(text, project_id=P, account_id=OWNER_ACCOUNT_ID, request=None, key=KEY)[0] for _ in range(2))
        self.assertEqual((first['meaning'], len(self.rail.asked)), (again['meaning'], 1))

    def test_a_flag_value_nobody_defined_stops_the_owner_loudly_and_nobody_else(self):
        self.env({RM.FLAG: 'yes'})
        for call in self.routes().values():
            with self.assertRaises((ValueError, HTTPException)) as ctx:
                call()
            self.assertNotIsInstance(ctx.exception, Reached)
        self.account.id = 'usr_other'
        for call in self.routes().values():
            with self.assertRaises(Reached):
                call()
        self.assertEqual(self.rail.asked, [])


if __name__ == '__main__':
    unittest.main()
