"""2026-12-20: the owner's live 2D football game was blocked by an unpriced "multiplayer gameplay" capability although
the customer never asked for it. A mention of multiplayer the customer excludes is not a request."""
import unittest

from omni_prod.product_architect import ProductArchitect

NOT_ASKED = (
    # the owner's live game and the first phrasings found
    "משחק כדורגל דו מימדי. לא משחק מרובה משתתפים",
    "a 2D football game, single player only, not multiplayer",
    "2D football game. Not a multiplayer game.",
    "2D football game, this is a single-player (not multiplayer) game",
    "2D football game with local two-player mode on the same screen, no online multiplayer",
    "משחק כדורגל דו מימדי. בלי multiplayer",
    "משחק כדורגל דו מימדי. שליטה בסמארטפון עם Multi-Touch על הג'ויסטיק והכפתורים",
    # review round 1 of #849: exclusions that must stay excluded
    "2D football game. NOT multiplayer",
    "2D football game, non-multiplayer",
    "2D football game - not multiplayer",
    "2D football game.\nNot multiplayer",
    "2D football game. אל תוסיפו מרובה משתתפים",
    "משחק כדורגל, משחק יחיד, לא מרובה משתתפים",
    "משחק כדורגל, לא אונליין ולא מרובה משתתפים",
    "2D football game. We do not want any kind of online or offline multiplayer",
    "2D football game. There will not be any online or offline or local or network multiplayer",
    "משחק כדורגל. ללא מרובה משתתפים",
    "لعبة كرة قدم. بدون لعبة متعدد اللاعبين",
)
ASKED = (
    "2D football game with online multiplayer",
    "משחק כדורגל מרובה משתתפים אונליין",
    "I want a multiplayer football game, not single player",
    # review round 1 of #849: a negation that is not about multiplayer is no exclusion of it
    "not only single player but multiplayer too",
    "a football game, not only single player but also multiplayer",
    "לא רק משחק לבד אלא גם מרובה משתתפים",
    "משחק כדורגל, לא רק נגד המחשב אלא גם משחק מרובה משתתפים",
    "don't make it single player - make it multiplayer",
    "never boring multiplayer football",
    "משחק לא מסובך מרובה משתתפים",
    "A simple game that isn't hard to learn and has online multiplayer",
    "the game should not lag in multiplayer",
    "players should never wait long in multiplayer matches",
    "no waiting, online multiplayer",
    "בלי הרשמה, משחק מרובה משתתפים",
    "I don't want single player, I want multiplayer",
    "no single player mode, only online multiplayer",
    "Not single-player, multiplayer!",
    "single player is not enough, I need multiplayer",
    "a football game that is not boring, with multiplayer",
    "משחק לא מסובך, מרובה משתתפים",
    "no ads, online multiplayer",
    "لعبة كرة قدم متعدد اللاعبين",
    "لعبة كرة قدم بدون إعلانات، متعدد اللاعبين",
    # two mentions: one excluded, one asked
    "no multiplayer in the free version. The paid version has online multiplayer",
    "The paid version has online multiplayer. No multiplayer in the free version",
    "Single player? No. Online multiplayer",
    "משחק לבד? לא. מרובה משתתפים",
)


def _has_multiplayer(prompt: str) -> bool:
    c = ProductArchitect().compile(prompt, project_id="p1", contract_version=1)
    return any(r.key == "game.multiplayer" for r in c.capability_plan.requirements)


class MultiplayerNegationTests(unittest.TestCase):
    def test_an_excluded_multiplayer_is_not_a_requirement(self):
        for p in NOT_ASKED:
            self.assertFalse(_has_multiplayer(p), p)

    def test_a_requested_multiplayer_still_is(self):
        for p in ASKED:
            self.assertTrue(_has_multiplayer(p), p)

    def test_the_rule_itself_on_the_same_phrases_without_the_earlier_negation_strip(self):
        """strip_negated (before the planner) already removes "no ..." clauses; the planner's own rule is read directly."""
        from omni_prod.capability_planner import CapabilityPlanner
        for p in NOT_ASKED:
            self.assertFalse(CapabilityPlanner._asks_multiplayer(p.lower()), p)
        for p in ASKED:
            self.assertTrue(CapabilityPlanner._asks_multiplayer(p.lower()), p)


if __name__ == "__main__":
    unittest.main()
