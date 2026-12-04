"""Production 2026-12-02 (bld_d3f15032, bld_898aa3a7, and bld_314cc774 on 12-01): the owner's request gave the contact as
"וואטסאפ [050-0000000]". The page showed what the customer wrote, G10 (copy_placeholder) called it "placeholder
'050-0000000' left in the page", and no repair round can change a phone the customer wrote: six rounds, $1.59, the build
failed. A placeholder-looking value the customer wrote is their content; one the model invented still fails."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.skill_units import gate as G
from tests.test_skill_gates import BUTCHER, _Arch, _Files, _Sandbox, as_app_py

PHONE_REQUEST = 'צור קשר: וואטסאפ [050-0000000], אינסטגרם [@omer.fit]. בלי המלצות מומצאות.'      # the owner's request, 2026-12-02
PAGE = BUTCHER['page'].replace('</body>', '<p>וואטסאפ 050-0000000</p><a href="tel:0500000000">חייגו</a></body>', 1)


def build(prompt):
    rep = _Files({'app.py': as_app_py(BUTCHER['page'])})
    e = AutonomousProductEngine(architect=_Arch(), generator=_Files({'app.py': as_app_py(PAGE)}), repairer=rep,
                                executor=_Sandbox(), max_repair_rounds=2)
    with mock.patch.dict(os.environ, {}, clear=False):
        os.environ['OMNI_GATE_G10'] = 'block'
        G.install(e, 'G10')
    return e.build(prompt), rep


class APhoneTheCustomerWrote(unittest.TestCase):
    def test_the_fixture_is_a_placeholder_page(self):
        self.assertEqual(G.check('G10', {'app.py': as_app_py(PAGE)})['status'], 'fail')

    def test_the_build_passes_with_no_repair_round(self):
        result, rep = build(PHONE_REQUEST)
        self.assertEqual((result.status, result.repair_rounds), ('ready', 0))
        self.assertEqual(rep.failures, [])

    def test_the_same_page_for_a_request_that_gave_no_phone_still_fails(self):
        result, rep = build('אתר לקצבייה בירושלים, בלי טלפון')
        self.assertEqual(result.repair_rounds, 1)
        self.assertIn('gate-G10-copy_placeholder', {f['acceptance_id'] for f in rep.failures[0]})

    def test_a_different_number_the_customer_did_not_write_still_fails(self):
        with G.customer_request('וואטסאפ 052-1234567'):
            self.assertEqual(G.check('G10', {'app.py': as_app_py(PAGE)})['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
