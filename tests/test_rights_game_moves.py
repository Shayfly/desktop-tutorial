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
                   'moves like a double jump', 'moves like punch or kick in the air' + BLOCK, 'moves like jump, punch and kick')

    def test_the_subject_ends_where_the_platforms_block_starts(self):
        a = self.engine.assess('משחק כמו סאבווי סרפרס' + BLOCK)
        self.assertEqual([f.subject for f in a.findings], ['סאבווי סרפרס'])

    def test_a_named_work_next_to_the_moves_still_stops_the_build(self):
        for tail in ('', BLOCK):
            self.flagged(*(p + tail for p in (
                'כמו סאבווי סרפרס', 'כמו הקפיצה של מריו', 'כמו קפיצה עם אגרוף של מריו', 'כמו קפיצה בסגנון דרגון בול',
                'כמו בעיטה עם סוניק', 'כמו אגרוף של מייק טייסון', 'כמו קפיצה, סאבווי סרפרס', 'כמו קפיצה, אגרוף, סוניק',
                'כמו קפיצה "סוניק"', 'כמו אגרוף 2', 'like jump king', 'like punch out', 'like Jump', 'moves like jump, Sonic',
                'moves like jump, punch, subway surfers', 'moves like a kick from street fighter')))

    def test_connectors_without_a_move_are_not_a_move(self):
        self.flagged('כמו באוויר', 'כמו עם', 'like in the air', 'like a double')

    def test_a_name_on_the_next_line_of_the_customers_text_still_keeps_the_finding(self):
        self.flagged('כמו ' + MOVES + '\nסאבווי סרפרס', 'like a jump\nSubway Surfers',
                     'like a jump\n--- Approved project brief by Subway Surfers')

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
