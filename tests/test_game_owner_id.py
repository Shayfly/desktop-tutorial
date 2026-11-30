"""`OMNI_OUTPUT_GAME=owner` means the owner's account, hard-coded (pricing.OWNER_ACCOUNT_ID) -- follow-up of #570 (pre-merge review).

It used pricing.m5_founder_account, which reads OMNI_FOUNDER_ACCOUNT_IDS: an operator value there would have widened `owner` to
another account. An operator list can neither widen it nor take it from the owner. Mutations: negative_controls/game_owner_id.json."""
import os
import unittest
from unittest import mock

from omni_prod.feature_flags import output_rollout
from omni_prod.pricing import OWNER_ACCOUNT_ID

OTHER = 'usr_not_the_owner'


def env(**kw):
    base = {k: v for k, v in os.environ.items() if not k.startswith(('OMNI_OUTPUT_', 'OMNI_FOUNDER', 'OMNI_GAME_', 'OMNI_SANDBOX'))}
    base.update(kw)
    return mock.patch.dict(os.environ, base, clear=True)


class TheOwnerModeIsTheOwnersAccountAlone(unittest.TestCase):
    def test_the_owner_has_it_and_nobody_else_does(self):
        with env(OMNI_OUTPUT_GAME='owner'):
            self.assertTrue(output_rollout('game', OWNER_ACCOUNT_ID))
            for account in (OTHER, None, ''):
                self.assertFalse(output_rollout('game', account), repr(account))

    def test_an_operator_list_of_founder_accounts_cannot_widen_it(self):
        with env(OMNI_OUTPUT_GAME='owner', OMNI_FOUNDER_ACCOUNT_IDS=f'{OWNER_ACCOUNT_ID},{OTHER}'):
            self.assertFalse(output_rollout('game', OTHER))
            self.assertTrue(output_rollout('game', OWNER_ACCOUNT_ID))

    def test_an_operator_list_without_the_owner_cannot_take_it_away(self):
        with env(OMNI_OUTPUT_GAME='owner', OMNI_FOUNDER_ACCOUNT_IDS=OTHER):
            self.assertTrue(output_rollout('game', OWNER_ACCOUNT_ID))
            self.assertFalse(output_rollout('game', OTHER))

    def test_all_and_off_are_unchanged(self):
        with env(OMNI_OUTPUT_GAME='all'):
            self.assertTrue(output_rollout('game', OTHER))
        with env():
            self.assertFalse(output_rollout('game', OWNER_ACCOUNT_ID))          # the code default stays off


if __name__ == '__main__':
    unittest.main()
