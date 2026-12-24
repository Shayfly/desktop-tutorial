"""RIGHTS-OWN-PICTURE (2026-12-23): the owner's game brief says "הפנים והשיער שלו נשארים כמו בתמונה" about the photo he attached. The like-pattern
read it as a work named "בתמונה", so a finished and paid game would have ended at `rights_gate_not_clear`. The real engine and the real worker
gate are used. A closed list of phrases only: any name next to them, or after them, is still a finding."""
from __future__ import annotations

import unittest

from omni_prod.rights_ip import GateStatus, RightsEngine
from tests.test_rights_generic_descriptors import _gate

OWNER = ("הגיבור: נחמן. התמונה שצירפתי היא שלו, והפנים והשיער שלו נשארים כמו בתמונה. במשחק הוא לובש ז'קט ג'ינס כחול, חולצה לבנה "
         "ונעלי ספורט אדומות.")
CLEAR = (OWNER, 'הגיבור נראה כמו בתמונה', 'הגיבור נראה כמו בתמונה שצירפתי.', 'הדמות כמו בתמונה שלי, עם חולצה אדומה',
         'השיער כמו בצילום המצורף\nהשלב הראשון הוא רציף', 'His hair stays like in the photo I attached.', 'The hero looks like my photo')
KEPT = ('הגיבור נראה כמו בתמונה של סאבווי סרפרס', 'הגיבור נראה כמו בתמונה "סאבווי"', 'הגיבור נראה כמו בתמונה, סאבווי סרפרס',
        'הגיבור נראה כמו בתמונה. האויב נראה כמו סאבווי סרפרס', 'הגיבור נראה כמו בתמונה\nבסגנון של סאבווי סרפרס',
        'הגיבור נראה כמו התמונות סאבווי סרפרס', 'The hero looks like the photo of subway surfers', 'like the photograph by someone',
        'The hero looks like the picture perfect heroes', 'הגיבור נראה כמו בתמונה\nשל סאבווי סרפרס', 'הגיבור נראה כמו בתמונה. של סאבווי סרפרס',
        'הגיבור נראה כמו בתמונה,\nשל סאבווי סרפרס', 'הגיבור נראה כמו בתמונה\n- של סאבווי סרפרס',
        'like the photo\nof subway surfers', 'משחק בסגנון של התמונה שצירפתי', 'a game in the style of the picture')


class LikeInTheAttachedPicture(unittest.TestCase):
    engine = RightsEngine()

    def test_the_customers_own_picture_is_not_a_work(self):
        for prompt in CLEAR:
            with self.subTest(prompt):
                a = self.engine.assess(prompt)
                self.assertEqual((a.status, a.findings), (GateStatus.CLEAR, ()))
                self.assertEqual(_gate(a), (True, None, None))

    def test_a_name_with_the_phrase_or_after_it_is_still_found(self):
        for prompt in KEPT:
            with self.subTest(prompt):
                self.assertNotEqual(self.engine.assess(prompt).status, GateStatus.CLEAR)
