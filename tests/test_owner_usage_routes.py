"""The owner's usage route and the customer's view of a change, in the REQUIRED job (no database): the pg twins are in
tests/test_owner_usage_pg.py. The owner, 2026-11-29: customers never see cost fields, and the per-account usage is the owner's."""
import os
import unittest
import uuid
from decimal import Decimal
from unittest import mock


class CustomerViewHasNoMeasurement(unittest.TestCase):
    def test_the_customer_view_of_a_change_drops_the_measurement_block(self):
        from omni_prod.customer_views import INTERNAL_SECTIONS, strip_internal_economics
        self.assertIn('measurement', INTERNAL_SECTIONS)
        evidence = {'billing': 'settled', 'status': 'ready_for_review',
                    'measurement': {'schema': 'change-measurement/1', 'account_id': 'usr_x', 'project_id': 'tenant_x',
                                    'action_type': 'modification', 'provider_cost_usd': '0.0123', 'cost_basis': 'measured'}}
        view = strip_internal_economics(evidence)
        self.assertEqual(view, {'billing': 'settled', 'status': 'ready_for_review'})
        for needle in ('0.0123', 'provider_cost_usd', 'usr_x', 'measurement'):
            self.assertNotIn(needle, str(view))


class UsageRouteRefusesEveryOtherAccount(unittest.TestCase):
    def test_another_account_gets_403_and_no_session_401_before_anything_is_read(self):
        from fastapi.testclient import TestClient
        from omni_prod import investor_app
        client = TestClient(investor_app.app)
        tokens = []
        for _ in range(2):
            reg = client.post('/api/v28/auth/register', json={'email': f'ur-{uuid.uuid4().hex[:10]}@example.com',
                                                               'password': 'correct-horse-battery'})
            self.assertEqual(reg.status_code, 200, reg.text)
            tokens.append(reg.json()['token'])
        owner_id = client.get('/api/v28/me', headers={'Authorization': 'Bearer ' + tokens[0]}).json()['id']
        with mock.patch.dict(os.environ, {'OMNI_FOUNDER_ACCOUNT_IDS': owner_id}), \
                mock.patch.object(investor_app, '_v28_pool', None):
            other = client.get('/api/v28/owner/usage', headers={'Authorization': 'Bearer ' + tokens[1]})
            self.assertEqual(other.status_code, 403, other.text)
            self.assertNotIn('per_account_action', other.text)
            self.assertEqual(client.get('/api/v28/owner/usage').status_code, 401)
            # the owner passes the gate; with no database configured here the route says so (503), it does not guess
            self.assertEqual(client.get('/api/v28/owner/usage', headers={'Authorization': 'Bearer ' + tokens[0]}).status_code, 503)


if __name__ == '__main__':
    unittest.main()
