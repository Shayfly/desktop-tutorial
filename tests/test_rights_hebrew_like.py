"""GAME-FREE-RIGHTS (2026-12-15): the rights triage reads the customer's prompt, and its Hebrew "like" pattern matched the letters
"כמו" inside other words (כמות = quantity, כמובן = of course, כמוסה). A game request that merely said "a large quantity of obstacles"
ended in `rights_gate_not_clear` (status REVIEW). The real RightsEngine and the real worker gate are used: no double.
A real reference ("like Subway Surfers", "in the style of ...") still needs evidence."""
from __future__ import annotations

import types
import unittest

from omni_prod.rights_ip import GateStatus, RightKind, RightsEngine, RightsEvidence
from omni_prod.worker_tasks import evaluate_release_gates


class HebrewLikeIsAWordNotALetterRun(unittest.TestCase):
    engine = RightsEngine()

    def test_words_that_only_contain_the_letters_are_clear(self):
        for prompt in ('בנה משחק ריצה עם כמות מכשולים גדולה', 'כמובן שצריך מוזיקה', 'משחק עם כמוסה זוהרת',
                       'משחק ריצה למובייל בשם נחשול עם שועל, כמות הלבבות עולה בכל שלב'):
            a = self.engine.assess(prompt)
            self.assertEqual((a.status, a.findings), (GateStatus.CLEAR, ()), prompt)
            self.assertTrue(a.publish_allowed, prompt)

    def test_a_real_reference_still_needs_evidence(self):
        for prompt, subject in (('בנה משחק ריצה כמו סאבווי סרפרס', 'סאבווי סרפרס'), ('משחק ריצה, וכמו מריו אבל אחר', 'מריו'),
                                ('משחק שנראה כמו נחשול', 'נחשול'), ('משחק בסגנון של פיקסאר', 'פיקסאר')):
            a = self.engine.assess(prompt)
            self.assertEqual(a.status, GateStatus.REVIEW, prompt)
            self.assertFalse(a.publish_allowed, prompt)
            self.assertTrue(any(f.subject.startswith(subject) for f in a.findings), (prompt, a.findings))

    def test_the_reference_is_cleared_only_by_verified_evidence_for_it(self):
        prompt = 'בנה משחק ריצה כמו סאבווי סרפרס'
        ev = lambda subject, verified: RightsEvidence('e1', RightKind.COPYRIGHT, subject, 'licence', 'game', 'ref', verified)
        self.assertFalse(self.engine.assess(prompt, evidence=(ev('סאבווי סרפרס', False),)).publish_allowed)
        self.assertFalse(self.engine.assess(prompt, evidence=(ev('something else', True),)).publish_allowed)
        self.assertTrue(self.engine.assess(prompt, evidence=(ev('סאבווי סרפרס', True),)).publish_allowed)

    def test_the_worker_gate_lets_the_clear_build_through_and_stops_the_reference(self):
        ok = types.SimpleNamespace(status='ready', report=types.SimpleNamespace(passed=True, failures=()))
        quality = types.SimpleNamespace(passed=True, score=100, minimum_score=70, blockers=())
        security = types.SimpleNamespace(passed=True, findings=())
        clear = self.engine.assess('משחק ריצה עם כמות מכשולים')
        self.assertEqual(evaluate_release_gates(result=ok, quality=quality, security=security, rights=clear), (True, None, None))
        ref = self.engine.assess('משחק ריצה כמו סאבווי סרפרס')
        got = evaluate_release_gates(result=ok, quality=quality, security=security, rights=ref)
        self.assertEqual(got[:2], (False, 'rights_gate_not_clear'))


if __name__ == '__main__':
    unittest.main()
