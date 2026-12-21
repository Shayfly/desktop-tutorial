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
    # review round 2: every negator word has its own case; "team play" is football's word, not a term
    "2D football game. Never multiplayer",
    "2D football game. Without multiplayer",
    "2D football game. This game isn't multiplayer",
    "2D football game. The modes aren't multiplayer",
    "2D football game. The game doesn't need multiplayer",
    "2D football game. It won't have multiplayer",
    "2D football game. This can't be multiplayer",
    "2D football game. We cannot do multiplayer",
    "2D football game. We don't want multiplayer",
    "2D football game, I don\u2019t want multiplayer",
    "משחק כדורגל, אני לא רוצה מרובה משתתפים",
    "2D football game\nNot multiplayer",
    "2D football game \u2014 not multiplayer",
    "2D football game, not multiplayer. Can it have a pause button?",
    "2D football game, not \"multiplayer\"",
    "Features: not multiplayer",
    "2D football game; not multiplayer",
    # review round 7: a space before a comma made a token of only commas (IndexError); these gave an exception
    "Football game , not multiplayer",
    "משחק כדורגל , לא מרובה משתתפים",
    "Football game , I don't want multiplayer",
    "Football game ,, not multiplayer",
    "Football game\n, not multiplayer",
    "Football game , not multiplayer , no ads",
    # a new line closes the sentence for the earlier-negator check: the first line's negator is not this mention's
    "2D football game, we don't want ads\nNot multiplayer",
    "2D football game! Not multiplayer",
    "משחק כדורגל. אין מרובה משתתפים",
    "משחק כדורגל. בלעדי מרובה משתתפים",
    "لعبة كرة قدم. لا متعدد اللاعبين",
    "لعبة كرة قدم. ليس متعدد اللاعبين",
    "لعبة كرة قدم. غير متعدد اللاعبين",
    "لعبة كرة قدم، ليست متعددة اللاعبين",
    "2D football game. no multi-player",
    "2D football game. no multi player",
    "משחק כדורגל. לא רב-משתתפים",
    "משחק כדורגל. לא מרובי שחקנים",
    "لعبة كرة قدم ثنائية الأبعاد، لاعب واحد، تمريرات ولعب جماعي",
    "لعبة كرة قدم ثنائية الأبعاد مع لعب جماعي بين لاعبي الفريق",
    "كرة القدم لعبة جماعية، للاعب واحد ضد الكمبيوتر",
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
    # review round 2: a question, a double negation and a word before the negator are doubts, and a doubt is a request
    "2D football game. Why not multiplayer?",
    "2D football game. Why not make a multiplayer game?",
    "2D football game, why not add online multiplayer?",
    "משחק כדורגל. למה לא מרובה משתתפים?",
    "משחק כדורגל דו מימדי, ולמה לא משחק מרובה משתתפים",
    "2D football game. Isn't multiplayer the best? Add it",
    "don't make a game that is not multiplayer",
    "2D football game. It is not not multiplayer",
    # the words that turn a negation into something else, one by one
    "not just multiplayer",
    "not also multiplayer",
    "not only multiplayer but also single player",
    "לא רק מרובה משתתפים",
    "לא גם מרובה משתתפים",
    "לא אלא מרובה משתתפים",
    "not lag multiplayer",
    "משחק כדורגל. לא לבד מרובה משתתפים",
    "2D football game. Why not multiplayer",
    "Football game , no ads , multiplayer yes",
    # the clause is not the tail of its sentence (no space after the comma): a doubt, a request
    "2D football game,not multiplayer",
    "2D football game, don't forget multiplayer!",
    "2D football game. Don't skip multiplayer",
    # a list with one line per answer: the line breaks reach the rule (review round 3)
    "משחק כדורגל דו מימדי\nמשחק לבד: לא\nמשחק מרובה משתתפים: כן",
    "משחק כדורגל\nפרסומות: לא\nמשחק מרובה משתתפים: כן",
    "משחק כדורגל\nאונליין: לא\nמרובה משתתפים: כן",
    "2D football game\nSingle player: not wanted\nMultiplayer: yes",
    # each term alone
    "2D football game, multi-player",
    "2D football game, multi player",
    "משחק כדורגל, רב-משתתפים",
    "משחק כדורגל, מרובי שחקנים",
    # a bulleted list and a dash: the negation belongs to another line / clause
    "משחק כדורגל דו מימדי:\n- משחק לבד: לא\n- משחק מרובה משתתפים: כן",
    "Single player? Not - a multiplayer game!",
    # review round 6: a double negation with words between the two negated is a doubt (a request), comma or not
    "Football game\nI don't want a non-multiplayer game",
    "Football game. I don't want a non-multiplayer game",
    "Football game. We don't want a non-multiplayer game",
    "Football game, not a non-multiplayer game",
    "Football game. Don't make a non-multiplayer game",
    "Football game. Don't build a non-multiplayer game",
    "Football game. Please don't make it a non-multiplayer game",
    "Football game. I do not want any non-multiplayer mode",
    "Football game. Never a non multiplayer game",
    "Football game. I don't want the game to be non-multiplayer",
    "Football game. I don't want it non-multiplayer",
    "Football game. It can't be non-multiplayer",
    "Football game. It isn't a non-multiplayer game",
    "Football game. We do not want an offline, non-multiplayer game",
    "Football game. Not a non-multiplayer game!",
    "I don't want a non-multiplayer football game",
    "משחק כדורגל. לא משחק לא מרובה משתתפים",
    "משחק כדורגל. אל תעשו משחק לא מרובה משתתפים",
    # two mentions: one excluded, one asked
    "no multiplayer in the free version. The paid version has online multiplayer",
    "The paid version has online multiplayer. No multiplayer in the free version",
    "Single player? No. Online multiplayer",
    "משחק לבד? לא. מרובה משתתפים",
)

# read by the planner's rule directly only: the earlier strip_negated (a known limit, see the PR) eats "No but ..." to the end
ASKED_DIRECT = (
    "Single player? No but multiplayer",
)

# Arabic is not read (review round 3: main never read it; the closed rule would block common Arabic exclusions)
ARABIC = (
    "لعبة كرة قدم متعدد اللاعبين",
    "لعبة كرة قدم، لا أريد متعدد اللاعبين",
    "لعبة كرة قدم، لا نريد لعبة متعددة اللاعبين",
    "لعبة كرة قدم فردية وليست متعددة اللاعبين",
    "لعبة كرة قدم بدون الحاجة إلى متعدد اللاعبين",
    "لعبة كرة قدم ثنائية الأبعاد بدون متعدد اللاعبين",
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
        for p in ASKED + ASKED_DIRECT:
            self.assertTrue(CapabilityPlanner._asks_multiplayer(p.lower()), p)

    def test_the_rule_never_raises_on_odd_spacing_and_punctuation(self):
        """Review round 7: 493 of 200,000 random strings raised IndexError (a token of only commas). A seeded fuzz of
        20,000 here; the full 200,000 run is reported in the PR."""
        import random
        from omni_prod.capability_planner import CapabilityPlanner
        toks = ["not", "no", "multiplayer", "multi-player", "non", "don't", "never", "and", "or", "nor", "a", "game", "why",
                "לא", "ולא", "בלי", "אל", "מרובה משתתפים", "משחק", "ו", "-", " - ", "(", ")", ",", ",,", ".", "!", "?", ";", "\n",
                "\u2019", '"', "  ", "\t", "\r"]
        r = random.Random(7)
        for _ in range(20000):
            text = "".join(r.choice(toks) + r.choice(["", " ", " "]) for _ in range(r.randint(1, 14)))
            CapabilityPlanner._asks_multiplayer(text.lower())      # must not raise

    def test_arabic_is_not_read_at_all_as_on_main(self):
        from omni_prod.capability_planner import CapabilityPlanner
        for p in ARABIC:
            self.assertFalse(_has_multiplayer(p), p)
            self.assertFalse(CapabilityPlanner._asks_multiplayer(p.lower()), p)


# Review round 5 of #849: a caller that passes no `lines` (the brain/plan endpoints, the live builds, the worker's own
# brain) keeps main's rule byte for byte. Every input below, the three families of the reviewer included, must give what
# main's one line gave: has_term on the collapsed text.
LEGACY_INPUTS = (
    "משחק כדורגל\nפרסומות: לא\nמשחק מרובה משתתפים: כן",
    "2D football game\nSingle player: not wanted\nMultiplayer: yes",
    "Football game\rads: no\rmultiplayer: yes",
    "Football game\u2028ads: no\u2028multiplayer: yes",
    "Football game\x85ads: no\x85multiplayer: yes",
    "Football game\x0bads: no\x0cmultiplayer: yes",
    "Football game. Ads: No  Multiplayer: Yes",
    "Football game.\tAds: No\tMultiplayer: Yes",
    "no game without multiplayer",
    "never a game without multiplayer",
    "בלי משחק בלי מרובה משתתפים",
    "2D football game, not multiplayer",
    "2D football game\nNot multiplayer",
    "a 2D football game with online multiplayer",
    "a 2D football game with a multi-player mode",
    "משחק כדורגל עם מצב רב משתתפים",
    "2D football game for one player",
    "משחק כדורגל דו מימדי. לא משחק מרובה משתתפים",
)


def _main_rule(p: str) -> bool:
    from omni_prod.intent_terms import has_term
    return has_term(" ".join(p.lower().split()), "multiplayer", "multi-player", "online multiplayer", "רב משתתפים", "מרובה משתתפים")


def _keys(plan: dict) -> set:
    return {r["key"] for r in plan["capabilities"]["requirements"]}


class EveryCallerWithoutLinesIsMain(unittest.TestCase):
    def test_decide_called_directly_gives_what_main_gave(self):
        from omni_prod.universal_brain import OmniUniversalBrain
        for p in LEGACY_INPUTS:
            got = "game.multiplayer" in {r.key for r in OmniUniversalBrain().decide(p).capabilities.requirements}
            self.assertEqual(got, _main_rule(p), p)

    def test_the_two_brain_plan_endpoints_give_what_main_gave(self):
        from unittest import mock
        from fastapi.testclient import TestClient
        from omni_prod import investor_app as ia
        c = TestClient(ia.app)
        for path, platform in (("/api/v26/brain/plan", ia._v26), ("/api/v27/brain/plan", ia._v27)):
            with mock.patch.object(platform, "account", return_value=None):
                for p in LEGACY_INPUTS:
                    r = c.post(path, json={"prompt": p}, headers={"Authorization": "Bearer x"})
                    self.assertEqual(r.status_code, 200, (path, r.text[:200]))
                    self.assertEqual("game.multiplayer" in _keys(r.json()), _main_rule(p), (path, p))


if __name__ == "__main__":
    unittest.main()
