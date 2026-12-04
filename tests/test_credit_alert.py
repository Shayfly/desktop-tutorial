"""The owner is told before a provider runs out of credit, and when it has (the owner, 2026-12-01; omni_prod/credit_alert.py).

Real RoutedModelGateway (the real `_route` and health book) with a provider that answers like Anthropic does with no credit, the
real alert functions, the real investor_app route and the real page text; only the provider's answer and the database are doubles.
"""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_stage_routing import OWNER, SONNET, _Provider, _gw

ROOT = Path(__file__).resolve().parent.parent


class TheCreditAlert(unittest.TestCase):
    def test_a_route_that_answers_credit_exhausted_tells_the_owner_once_and_the_circuit_keeps_the_next_call_away(self):
        from omni_prod.model_gateway import ModelHTTPError
        gw = _gw()

        class Broke(_Provider):
            def complete_json(self, **kw):
                _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
                raise ModelHTTPError('model request failed: HTTP 400: Your credit balance is too low', status=400)
        gw.gateway_factory = Broke
        with self.assertLogs('omni_prod.credit_alert', level='ERROR') as logs:
            for _ in range(2):
                with self.assertRaises(Exception):
                    gw.complete_json(system='s', user='u', max_tokens=2000, task='general')
        alert_lines = [r for r in logs.output if 'credit_alert' in r]
        self.assertEqual(len(alert_lines), 1)
        self.assertEqual(json.loads(alert_lines[0].split('credit_alert ', 1)[1])['provider'], 'anthropic')
        events = [e for e in gw.events if e.error.startswith('CREDIT_ALERT')]
        self.assertEqual(len(events), 1)
        self.assertIn(SONNET, events[0].error)
        self.assertEqual(gw.health.state(SONNET).state, 'CREDIT_EXHAUSTED')

    def test_a_route_that_works_or_fails_for_another_reason_alerts_nobody(self):
        from omni_prod.model_gateway import ModelHTTPError
        gw = _gw()
        gw.complete_json(system='s', user='u', max_tokens=2000, task='general')
        _Provider.fail = {SONNET}
        with self.assertRaises(Exception):
            gw.complete_json(system='s', user='u', max_tokens=2000, task='general')          # HTTP 400 "nope"
        self.assertFalse([e for e in gw.events if e.error.startswith('CREDIT_ALERT')])
        self.assertIsInstance(ModelHTTPError('x', status=400), Exception)

    def rows(self, *states):
        from omni_prod.intelligence.health import RouteHealth
        since = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
        return [RouteHealth(route, state, 'detail', since, None, None, 1, '') for route, state in states]

    def test_the_banner_lists_the_routes_that_are_out_of_credit_and_only_those(self):
        from omni_prod.credit_alert import active_alerts
        out = active_alerts(None, {}, rows=self.rows(('openai-gpt-6-luna', 'CREDIT_EXHAUSTED'), (SONNET, 'HEALTHY'),
                                                     ('gemini-3-8-flash', 'RATE_LIMITED')))
        self.assertEqual([(a['kind'], a['provider'], a['route']) for a in out], [('credit_exhausted', 'openai', 'openai-gpt-6-luna')])
        self.assertIn('openai', out[0]['message']['he'])
        self.assertIn('openai', out[0]['message']['en'])

    def test_no_balance_entered_means_no_early_warning(self):
        from omni_prod.credit_alert import active_alerts, balance_config
        self.assertIsNone(balance_config({}))
        self.assertIsNone(balance_config({'OMNI_ANTHROPIC_BALANCE_USD': '  '}))
        self.assertEqual(active_alerts(None, {}, rows=[], spend=Decimal('999')), [])

    def test_the_early_warning_fires_when_the_estimated_remainder_reaches_the_threshold(self):
        from omni_prod.credit_alert import active_alerts
        env = {'OMNI_ANTHROPIC_BALANCE_USD': '100', 'OMNI_ANTHROPIC_BALANCE_AS_OF': '2026-12-01'}
        self.assertEqual(active_alerts(None, env, rows=[], spend=Decimal('79.99')), [])          # 20.01 left > 20% of 100
        out = active_alerts(None, env, rows=[], spend=Decimal('80'))
        self.assertEqual([a['kind'] for a in out], ['credit_low'])
        self.assertEqual((out[0]['remaining_usd'], out[0]['spent_usd'], out[0]['balance_usd']), ('20.00', '80.00', '100.00'))
        self.assertIn('estimate', out[0]['message']['en'])
        env['OMNI_ANTHROPIC_BALANCE_WARN_USD'] = '5'
        self.assertEqual(active_alerts(None, env, rows=[], spend=Decimal('80')), [])
        self.assertEqual([a['kind'] for a in active_alerts(None, env, rows=[], spend=Decimal('96'))], ['credit_low'])

    def test_a_balance_that_cannot_be_used_is_said_not_read_as_off(self):
        from omni_prod.credit_alert import active_alerts, balance_config
        for env in ({'OMNI_ANTHROPIC_BALANCE_USD': '100'},                                      # no date
                    {'OMNI_ANTHROPIC_BALANCE_USD': 'lots', 'OMNI_ANTHROPIC_BALANCE_AS_OF': '2026-12-01'},
                    {'OMNI_ANTHROPIC_BALANCE_USD': '0', 'OMNI_ANTHROPIC_BALANCE_AS_OF': '2026-12-01'},
                    {'OMNI_ANTHROPIC_BALANCE_USD': '10', 'OMNI_ANTHROPIC_BALANCE_AS_OF': 'yesterday'},
                    {'OMNI_ANTHROPIC_BALANCE_USD': '10', 'OMNI_ANTHROPIC_BALANCE_AS_OF': '2026-12-01',
                     'OMNI_ANTHROPIC_BALANCE_WARN_USD': '-1'}):
            with self.assertRaises(ValueError, msg=env):
                balance_config(env)
            self.assertEqual([a['kind'] for a in active_alerts(None, env, rows=[], spend=Decimal('0'))], ['credit_config'], env)

    def test_the_spend_is_read_from_the_attempts_since_the_balance_date(self):
        from omni_prod.credit_alert import anthropic_spend_since
        seen = {}

        class Conn:
            def execute(self, sql, params):
                seen['sql'], seen['params'] = sql, params
                return SimpleNamespace(fetchone=lambda: (Decimal('12.5'),))

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        pool = SimpleNamespace(connection=lambda: Conn())
        as_of = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.assertEqual(anthropic_spend_since(pool, as_of), Decimal('12.5'))
        self.assertIn('task_attempts', seen['sql'])
        self.assertIn("kind = 'provider_call'", seen['sql'])
        self.assertEqual(seen['params'], ('anthropic-%', as_of))

    def test_only_the_owner_account_is_shown_the_alerts_and_a_customer_gets_403_before_anything_is_read(self):
        from omni_prod import investor_app
        request = mock.MagicMock()
        fake = mock.MagicMock()
        fake.account.return_value = SimpleNamespace(id=OWNER)
        with mock.patch.object(investor_app, '_v28', fake), mock.patch.object(investor_app, '_v28_bearer', return_value='t'), \
                mock.patch.object(investor_app, '_v28_pool', object()), \
                mock.patch('omni_prod.credit_alert.active_alerts', return_value=[{'kind': 'credit_low'}]) as active:
            self.assertEqual(investor_app.v28_owner_alerts(request), {'alerts': [{'kind': 'credit_low'}]})
            self.assertEqual(active.call_count, 1)
            fake.account.return_value = SimpleNamespace(id='usr_customer')
            with self.assertRaises(investor_app.HTTPException) as ctx:
                investor_app.v28_owner_alerts(request)
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertEqual(active.call_count, 1)             # the customer's request read nothing

    def test_the_owner_alert_needs_a_sign_in_and_a_database(self):
        from omni_prod import investor_app
        fake = mock.MagicMock()
        fake.account.side_effect = PermissionError('no session')
        with mock.patch.object(investor_app, '_v28', fake), mock.patch.object(investor_app, '_v28_bearer', return_value='t'):
            with self.assertRaises(investor_app.HTTPException) as ctx:
                investor_app.v28_owner_alerts(mock.MagicMock())
        self.assertEqual(ctx.exception.status_code, 401)
        fake.account.side_effect, fake.account.return_value = None, SimpleNamespace(id=OWNER)
        with mock.patch.object(investor_app, '_v28', fake), mock.patch.object(investor_app, '_v28_bearer', return_value='t'), \
                mock.patch.object(investor_app, '_v28_pool', None):
            with self.assertRaises(investor_app.HTTPException) as ctx:
                investor_app.v28_owner_alerts(mock.MagicMock())
        self.assertEqual(ctx.exception.status_code, 503)

    def test_the_page_has_the_banner_and_draws_the_servers_text_as_text(self):
        html = (ROOT / 'omni_prod' / 'assets' / 'index.html').read_text(encoding='utf-8')
        js = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('id="ownerAlertBanner"', html)
        self.assertIn("api('/api/v28/owner/alerts')", js)
        body = js[js.index('async function loadOwnerAlerts()'):js.index('async function loadStatus()')]
        self.assertNotIn('innerHTML', body)
        self.assertIn('if (!ownerView())', body)                 # a customer's page never asks
        self.assertIn('loadOwnerAlerts();', js[js.index('async function enterWorkspace()'):js.index('/* ---------- projects')])


if __name__ == '__main__':
    unittest.main()
