"""2026-12-20: the owner's live 2D football game was blocked by an unpriced "multiplayer gameplay" capability although
the customer never asked for it. A mention of multiplayer the customer excludes is not a request."""
import unittest

from omni_prod.product_architect import ProductArchitect

NOT_ASKED = (
    "משחק כדורגל דו מימדי. לא משחק מרובה משתתפים",
    "a 2D football game, single player only, not multiplayer",
    "2D football game. Not a multiplayer game.",
    "2D football game, this is a single-player (not multiplayer) game",
    "2D football game with local two-player mode on the same screen, no online multiplayer",
    "משחק כדורגל דו מימדי. בלי multiplayer",
    "משחק כדורגל דו מימדי. שליטה בסמארטפון עם Multi-Touch על הג'ויסטיק והכפתורים",
)
ASKED = (
    "2D football game with online multiplayer",
    "משחק כדורגל מרובה משתתפים אונליין",
    "I want a multiplayer football game, not single player",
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


class PlanScreenDuplicateBlockerTests(unittest.TestCase):
    """The owner's phone showed two near-identical red lines (b_cost_quote_unknown and quoteUnverified)."""

    def test_quote_unverified_is_not_added_when_the_unknown_title_already_says_it(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parent.parent / "omni_prod" / "assets" / "app.js").read_text(encoding="utf-8")
        self.assertIn("&& !titles.includes(t('b_cost_quote_unknown'))) {\n      titles.push(t('quoteUnverified'));", js)


if __name__ == "__main__":
    unittest.main()
