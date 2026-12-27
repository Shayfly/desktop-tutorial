"""The one table of what the customer may remove from the plan (omni_prod/capability_dismissal.py): every capability of the
registry is classified, nothing defaults, and what must stay (money, sign-in, personal data, publishing, the product itself) stays."""
import unittest

from omni_prod import capability_dismissal as CD
from omni_prod.capability_registry import CapabilityRegistry

REGISTRY_KEYS = [d.key for d in CapabilityRegistry().all()]


class TheTable(unittest.TestCase):
    def test_every_registry_capability_is_classified_and_nothing_else_is(self):
        self.assertEqual(CD.unclassified(REGISTRY_KEYS), [])

    def test_an_unclassified_key_fails_loudly_it_never_defaults(self):
        self.assertEqual(CD.unclassified(REGISTRY_KEYS + ['game.new_thing']), ['game.new_thing'])
        with self.assertRaises(CD.DismissalError) as ctx:
            CD.is_dismissible('game.new_thing')
        self.assertEqual(ctx.exception.code, 'unknown_capability')

    def test_what_must_stay_stays(self):
        for key in ('integration.payment', 'integration.oauth', 'integration.email', 'integration.sms', 'integration.messaging',
                    'integration.storage', 'integration.database', 'publish.web', 'publish.android', 'publish.ios',
                    'software.deploy.web', 'software.build', 'target.web', 'target.game.2d', 'target.agent',
                    'ai.agent.tools', 'ecosystem.marketplace', 'ecosystem.revenue_share'):
            self.assertFalse(CD.is_dismissible(key), key)
            with self.assertRaises(CD.DismissalError) as ctx:
                CD.require_dismissible(key)
            self.assertEqual(ctx.exception.code, 'capability_not_dismissible')

    def test_what_the_planner_adds_from_a_word_may_be_removed(self):
        for key in ('game.matchmaking', 'game.multiplayer', 'integration.maps', 'integration.analytics', 'media.audio.stt',
                    'media.image.generate', 'ai.agent.memory'):
            self.assertTrue(CD.is_dismissible(key), key)

    def test_a_key_that_is_not_a_string_or_not_known_is_refused(self):
        for bad in (None, 7, '', 'game.matchmaking ', ['game.matchmaking']):
            with self.assertRaises(CD.DismissalError):
                CD.require_dismissible(bad)

    def test_every_dismissible_capability_has_a_name_in_the_customers_words(self):
        from omni_prod.build_readiness import NAMES
        missing = [k for k, (ok, _) in CD.DECISIONS.items() if ok and k not in NAMES]
        self.assertEqual(missing, [], 'the plan screen would say "an extra capability"')

class TwoRulesAreLockedUntilTheOwnerDecides(unittest.TestCase):
    """Law 9, escalated (review of #878): build_readiness.excludable() asks "may we build WITHOUT this because it cannot be priced?" and
    DECISIONS asks "may the customer say 'I did not ask for this'?". They differ on these keys, on purpose for now. This test locks the
    list: changing either rule changes it, and the change must be a decision (update the list in the same change), never an accident."""
    EXCLUDABLE_BUT_PROTECTED = {'ai.agent.tools', 'integration.database', 'integration.email', 'integration.messaging',
                                'integration.oauth', 'integration.payment', 'integration.sms', 'integration.storage', 'target.agent',
                                'target.automation', 'target.game.2d', 'target.game.3d'}
    DISMISSIBLE_BUT_NOT_EXCLUDABLE = {'ai.embedding', 'ai.rag.ingest', 'ai.rag.retrieve', 'ecosystem.comment', 'ecosystem.creator_profile',
                                      'ecosystem.discover', 'ecosystem.follow', 'ecosystem.like', 'ecosystem.remix', 'game.matchmaking',
                                      'game.multiplayer'}

    def test_the_differences_are_exactly_these(self):
        from omni_prod import build_readiness as R
        a = {k for k, (d, _) in CD.DECISIONS.items() if R.excludable(k) and not d}
        b = {k for k, (d, _) in CD.DECISIONS.items() if d and not R.excludable(k)}
        self.assertEqual(a, self.EXCLUDABLE_BUT_PROTECTED)
        self.assertEqual(b, self.DISMISSIBLE_BUT_NOT_EXCLUDABLE)


if __name__ == '__main__':
    unittest.main()
