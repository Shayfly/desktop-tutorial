"""The credit alert must never change a call's outcome, even when recording it fails (audit V2 defect).

omni_prod/routed_gateway.py logged that failure with `logging` and did not import it: the failure path raised NameError
inside the `except`, out of `_credit_alert`, into the call that was only being told about an exhausted route."""
from __future__ import annotations

import unittest
from unittest import mock

from tests.test_stage_routing import _gw


class TheCreditAlertFailurePath(unittest.TestCase):
    def test_a_credit_alert_that_cannot_be_recorded_is_logged_and_never_raised(self):
        gw = _gw()
        with mock.patch('omni_prod.credit_alert.on_exhausted', side_effect=RuntimeError('alert store down')):
            with self.assertLogs('omni_prod.routed_gateway', level='ERROR') as logs:
                gw._credit_alert('anthropic-route', RuntimeError('credit balance is too low'), 'call-1')
        self.assertTrue(any('credit alert for anthropic-route could not be recorded' in line for line in logs.output))
        self.assertFalse([e for e in gw.events if e.error.startswith('CREDIT_ALERT')])


if __name__ == '__main__':
    unittest.main()
