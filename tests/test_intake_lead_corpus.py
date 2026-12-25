"""V2 WIP-0: "identity when off" over the whole corpus (PLAN_V2 section 4). See tests/test_intake_lead.py for N4/N5/P0.

Each of the 107 single messages (tests/fixtures/classification_corpus.json, 101 rows; tests/fixtures/run10b_briefs.json,
6 briefs) is one real ConversationSupervisor.turn with the deterministic interpreter, in both agent modes; a message that
reaches the spec approval also presses it (the gate-2 plan and its price). For the owner's account with the flag off,
and any other account with the flag on, the digest is main's and there is no meter; for the owner's account with the
flag on, the digest is main's and the meter is there. "Main's" is this checkout's own run with the switch held False, and
for the owner with the flag on also the run with the flag unset: no main's text is pinned (CLAUDE.md section 4; review of
#756, S1). The one-time proof against main 618c0b8c is docs/evidence/v2_wip0/identity_main_618c0b8c.json.
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402

from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

OTHER = H.OTHER


# WIP-5: a brief that uses a new exclusion form ("אל תוסיף ...") is stamped on the owner's flagged turn, so the worker reads the
# same list the turn did. The stamp is one asset in the stored brief (and so its fingerprint); the conversation is the same.
STAMPED_ONLY = frozenset({'corpus/0/run10b:florist_nodetails', 'corpus/1/run10b:florist_nodetails'})


class TheCorpus(unittest.TestCase):
    def test_identity_over_the_corpus(self):
        cases = [c for c in H.identity_cases() if c[0].startswith('corpus/')]
        self.assertEqual(len(cases), 2 * 107)
        roles = [account for _, account in H.accounts()]
        for key, lines, cls, typed, turns, agent in cases:
            with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': agent}):
                held = {a: H.run(lines, cls, account=a, flag=None, main=True)['digest'] for a in roles}
                for account, flag in ((OWNER_ACCOUNT_ID, '0'), (OTHER, 'owner'), (OWNER_ACCOUNT_ID, 'owner')):
                    got = H.run(lines, cls, account=account, flag=flag)
                    on = account == OWNER_ACCOUNT_ID and flag == 'owner'
                    if on and key in STAMPED_ONLY:
                        off = H.run(lines, cls, account=account, flag=None, main=True)
                        self.assertNotEqual(got['digest'], held[account], key)
                        self.assertEqual(got['state']['turns'], off['state']['turns'], key)
                        stamp = got['state']['briefs'][0]['brief_json']['assets'].get('lead_explicit')
                        self.assertEqual(stamp, {'reading': 'v2', 'fields': {}, 'defaults': {}}, key)
                        self.assertTrue(got['lead_keys'], key)
                        continue
                    self.assertEqual(got['digest'], held[account], ('held off', key, account, flag))
                    if on:           # the else branch of the stored message: the flag unset, nothing held
                        unset = H.run(lines, cls, account=account, flag=None)
                        self.assertEqual(got['digest'], unset['digest'], ('unset', key, account))
                    self.assertEqual(bool(got['lead_keys']), on, (key, account, flag))

if __name__ == '__main__':
    unittest.main()
