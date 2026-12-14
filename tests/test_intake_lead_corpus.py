"""V2 WIP-0: "identity when off" over the whole corpus (PLAN_V2 section 4). See tests/test_intake_lead.py for N4/N5/P0.

Each of the 107 single messages (tests/fixtures/classification_corpus.json, 101 rows; tests/fixtures/run10b_briefs.json,
6 briefs) is one real ConversationSupervisor.turn with the deterministic interpreter, in both agent modes; a message that
reaches the spec approval also presses it (the gate-2 plan and its price). For the owner's account with the flag off,
and any other account with the flag on, the digest is main's and there is no meter; for the owner's account with the
flag on, the digest is main's and the meter is there.
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402

from omni_prod.intake.interpreter import DeterministicInterpreter  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

OTHER = 'usr_not_the_owner'


class TheCorpus(unittest.TestCase):
    def test_identity_over_the_corpus(self):
        cases = H.corpus()
        self.assertEqual(len(cases), 107)
        approved = 0
        for agent in ('0', '1'):
            with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': agent}):
                for case, text in cases:
                    main = {a: H.run([text], DeterministicInterpreter, account=a, flag=None, main=True)
                            for a in (OWNER_ACCOUNT_ID, OTHER)}
                    approved += main[OTHER]['approved']
                    for account, flag in ((OWNER_ACCOUNT_ID, '0'), (OTHER, 'owner'), (OWNER_ACCOUNT_ID, 'owner')):
                        got = H.run([text], DeterministicInterpreter, account=account, flag=flag)
                        self.assertEqual(got['digest'], main[account]['digest'], (agent, case, account, flag))
                        on = account == OWNER_ACCOUNT_ID and flag == 'owner'
                        self.assertEqual(bool(got['lead_keys']), on, (agent, case, account, flag))
        # the price is part of what is compared only when a message reaches the approval: say how often it did
        print(f'identity corpus: {len(cases)} messages x 2 agent modes, {approved} reached gate 2 (plan and price)')


if __name__ == '__main__':
    unittest.main()
