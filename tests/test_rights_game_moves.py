"""RIGHTS-GAME-MOVES (2026-12-25): a cartoon adventure game ended at `rights_gate_not_clear` with a copyright REVIEW finding whose subject was
"קפיצה עם אגרוף או בעיטה באוויר --- Approved project brief (binding". Two defects: the "like" pattern runs on the prompt with its lines joined,
so the subject ran into the platform's own brief marker line; and "כמו" here means "such as" before ordinary moves of a game, which the
generic-phrase exemption did not know. The real engine and the real worker gate are used."""
from __future__ import annotations

import unittest

from omni_prod.rights_ip import GateStatus, RightsEngine
from tests.test_rights_generic_descriptors import _gate

MARK = '--- Approved project brief (binding; fingerprint 0123456789abcdef) ---'
BLOCK = '\n' + MARK + '\nProduct: a cartoon adventure game.\nDesign: style clean.'
MOVES = 'קפיצה עם אגרוף או בעיטה באוויר'
OWNER = 'משחק הרפתקאות מצויר. הגיבור עושה מהלכים מיוחדים כמו ' + MOVES


class OrdinaryMovesAreNotAWork(unittest.TestCase):
    engine = RightsEngine()

    def clear(self, *prompts):
        for prompt in prompts:
            with self.subTest(prompt):
                a = self.engine.assess(prompt)
                self.assertEqual((a.status, a.findings), (GateStatus.CLEAR, ()))
                self.assertEqual(_gate(a), (True, None, None))

    def flagged(self, *prompts):
        for prompt in prompts:
            with self.subTest(prompt):
                a = self.engine.assess(prompt)
                self.assertFalse(a.publish_allowed)
                self.assertTrue(a.findings)
                self.assertEqual(_gate(a)[:2], (False, 'rights_gate_not_clear'))

    def test_the_failed_builds_sentence_is_clear_with_and_without_the_brief_block(self):
        self.clear(OWNER, OWNER + BLOCK, OWNER + '.' + BLOCK)

    def test_other_move_descriptions_are_clear(self):
        self.clear('מהלכים כמו קפיצה כפולה', 'מהלכים כמו קפיצה, אגרוף ובעיטה', 'תנועות כמו ריצה, קפיצה או גלגול.' + BLOCK,
                   'moves like a double jump', 'moves like a jump with a kick', 'special moves like punch or kick in the air' + BLOCK, 'the hero has moves like jump, punch and kick.')

    def test_the_subject_ends_where_the_platforms_block_starts(self):
        a = self.engine.assess('משחק כמו סאבווי סרפרס' + BLOCK)
        self.assertEqual([f.subject for f in a.findings], ['סאבווי סרפרס'])

    def test_a_named_work_next_to_the_moves_still_stops_the_build(self):
        for tail in ('', BLOCK):
            self.flagged(*(p + tail for p in (
                'כמו סאבווי סרפרס', 'מהלכים כמו הקפיצה של מריו', 'מהלכים כמו קפיצה עם אגרוף של מריו', 'מהלכים כמו קפיצה בסגנון דרגון בול',
                'מהלכים כמו בעיטה עם סוניק', 'מהלכים כמו אגרוף של מייק טייסון', 'מהלכים כמו קפיצה, סאבווי סרפרס', 'מהלכים כמו קפיצה, אגרוף, סוניק',
                'מהלכים כמו קפיצה "סוניק"', 'מהלכים כמו אגרוף 2', 'moves like jump king', 'moves like punch out', 'moves like Jump', 'moves like jump, Sonic',
                'moves like jump, punch, subway surfers', 'moves like a kick from street fighter')))

    def test_a_move_word_that_is_not_talked_about_as_a_move_may_be_a_brand(self):
        self.flagged('an app like kick', 'a streaming app like kick', 'אתר סטרימינג כמו kick', 'a logo like dash', 'a game like double dash',
                     'game in the style of double dash', 'moves in the style of double dash', 'a robot girl like roll', 'chat app like slide, without ads',
                     'a game like climb', 'משחק כמו קפיצה', 'משחק בסגנון של אגרוף', 'the menu moves. an app like kick', 'many moves\nan app like kick')

    def test_during_traffic_and_weak_move_words_are_not_talk_about_moves(self):
        self.flagged('אתר סטרימינג שפועל במהלך היום כמו kick', 'משחק שבמהלך השלב מרגיש כמו double dash', 'במהלך הבנייה תעשו משחק כמו climb',
                     'אפליקציית תנועה כמו dash', 'ארנק לביצוע פעולות כמו dash', 'a robot girl who moves like roll', 'the hero moves like dash',
                     'an app that moves money like dash', 'a chat app with actions and stickers like kick', 'a kart game with moves like double dash',
                     'במהלך המשחק כמו קפיצה')

    def test_moves_of_a_named_work_stop_the_build(self):
        for tail in ('', BLOCK):
            self.flagged(*(p + tail for p in (
                'a game with Street Fighter moves like jump and punch', 'Subway Surfers moves like a jump', 'מהלכים של סאבווי סרפרס כמו קפיצה ובעיטה',
                'משחק עם מהלכים של דרגון בול כמו קפיצה, אגרוף ובעיטה', 'התקפות של נארוטו כמו אגרוף או בעיטה באוויר', 'a game with street fighter moves like a jump',
                'a scooter app that moves people like jump', 'the hero moves like the punch', 'a satire magazine that attacks politicians like punch', 'a car game where the car moves like kicks',
                'Moves: a game like punch', 'special moves and a hero like punch')))

    def test_a_weak_move_word_stays_flagged_next_to_a_strong_one(self):
        self.flagged('a kart game with moves like double dash, jump', 'a streaming app with moves like kick, jump', 'a robot girl who has moves like roll, jump',
                     'מהלכים כמו kick, קפיצה', 'moves like jump, double dash', 'moves like kicks')

    def test_the_block_skips_only_an_exact_copy_of_the_customers_sentence(self):
        said = 'A game with moves like a jump.'
        self.clear(said + '\n' + MARK + '\nGame: ' + said + ' You win at the end.',
                   '- מהלכים כמו ריצה, בעיטה\n- כפתור עצירה\n' + MARK + '\nControls: מהלכים כמו ריצה, בעיטה. כפתור עצירה.',
                   'מהלכים כמו קפיצה, אגרוף ובעיטה.\n' + MARK + '\nControls: מהלכים כמו קפיצה, אגרוף ובעיטה. מפסידים בסוף.')
        self.flagged(said + '\n' + MARK + '\nLooks: in the style of a jump. Same karts',
                     said + '\n' + MARK + '\nGame: Like a jump. Subway Surfers with coins',
                     said + '\n' + MARK + '\nGame: A game with moves like a jump, sonic')

    def test_anything_after_the_moves_that_is_not_a_move_keeps_the_finding(self):
        self.flagged('a game with moves like jump, slide and roll. Make it Subway Surfers', 'moves like jump, kick. Subway Surfers',
                     'מהלכים כמו קפיצה, בעיטה. סאבווי סרפרס', 'מהלכים כמו קפיצה, בעיטה. הגיבור הוא סוניק', 'מהלכים כמו קפיצה. סאבווי סרפרס',
                     'moves like jump, slide, roll. the hero is crash bandicoot', 'moves like a jump, and sonic', 'moves like a jump, with sonic',
                     'מהלכים כמו קפיצה, עם סאבווי סרפרס', 'moves like a jump controls: sonic', 'מהלכים כמו קפיצה אויבים: סוניק')

    def test_the_sentence_the_platform_copies_into_its_block_is_clear(self):
        from omni_prod import discovery as d
        said = ('משחק הרפתקאות מצויר לנייד.\nהגיבור מנצח אויבים עם מהלכים מיוחדים כמו ' + MOVES + '.\nמפסידים כשנגמרים החיים.')
        built = d.build_prompt(d.start(said))[0]
        self.assertGreater(built.split('--- Approved project brief')[1].count(MOVES), 0)     # the block really repeats it
        self.clear(said, built)

    def test_a_different_reference_inside_the_block_is_not_a_copy(self):
        self.flagged(OWNER + BLOCK + '\nGame: כמו קפיצה. סאבווי סרפרס', OWNER + BLOCK + '\nGame: מהלכים כמו ' + MOVES + ', סאבווי סרפרס')

    def test_connectors_without_a_move_are_not_a_move(self):
        self.flagged('מהלכים כמו באוויר', 'מהלכים כמו עם', 'moves like in the air', 'moves like a double')

    def test_a_name_on_the_next_line_of_the_customers_text_still_keeps_the_finding(self):
        self.flagged('כמו ' + MOVES + '\nסאבווי סרפרס', 'מהלכים כמו קפיצה\nסאבווי, סרפרס', 'moves like a jump\nSubway Surfers',
                     'moves like a jump\n--- Approved project brief by Subway Surfers')

    def test_a_name_inside_the_brief_block_is_still_read(self):
        self.flagged(OWNER + BLOCK + '\nReference: like Subway Surfers', OWNER + BLOCK + '\nHero: מאריו')

    def test_a_like_with_nothing_before_the_block_keeps_the_old_answer(self):
        self.flagged('אני רוצה משהו כמו\n' + MARK + '\nSubway Surfers')

    def test_logo_and_likeness_requests_are_untouched(self):
        for prompt, status in (('לוגו של קוקה קולה', 'LEGAL_REVIEW_REQUIRED'), ('copy a jump', 'LEGAL_REVIEW_REQUIRED'),
                               ('פנים של קפיצה', 'LEGAL_REVIEW_REQUIRED')):
            self.assertEqual(self.engine.assess(prompt + BLOCK).status.value, status, prompt)


if __name__ == '__main__':
    unittest.main()
