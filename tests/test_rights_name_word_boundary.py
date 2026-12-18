"""RIGHTS-NAME-WORD-BOUNDARY (2026-12-18): the rights triage looked for a hint name as a run of letters, so "מסי" (Messi) matched
inside "מסירות" (passes), "מסירה" and "מסיבה" (party). "בנה לי משחק כדורגל עם מסירות ושערים" ended in LEGAL_REVIEW_REQUIRED and the
owner's football build stopped at `rights_gate_not_clear`. The real RightsEngine and the real worker gate are used: no double.
A name that stands as a word (with attached Hebrew prefix letters, or a Latin plural / possessive) is still a finding."""
from __future__ import annotations

import types
import unittest

from omni_prod import rights_ip
from omni_prod.rights_ip import GateStatus, RightKind, RiskLevel, RightsEngine
from omni_prod.worker_tasks import evaluate_release_gates


def _gate(a):
    ok = types.SimpleNamespace(status='ready', report=types.SimpleNamespace(passed=True, failures=()))
    quality = types.SimpleNamespace(passed=True, score=100, minimum_score=70, blockers=())
    security = types.SimpleNamespace(passed=True, findings=())
    return evaluate_release_gates(result=ok, quality=quality, security=security, rights=a)


class ANameIsAWordNotALetterRun(unittest.TestCase):
    engine = RightsEngine()

    def test_words_that_only_contain_a_name_are_clear(self):
        for prompt in ('בנה לי משחק כדורגל עם מסירות ושערים', 'משחק כדורגל עם מסירה מדויקת', 'משחק מסיבה צבעוני', 'משחק במסיבה של ילדים',
                       'משחק על התמסרות והתמדה', 'a football game with passes and goals', 'a game about a drakeling and a marvelous castle',
                       'a game with a mariotte bottle', 'a game about a nikel coin', 'משחק עם מסירות', 'משחק על דמות עם פנים עגולות ומסירות'):
            a = self.engine.assess(prompt)
            self.assertEqual((a.status, a.findings), (GateStatus.CLEAR, ()), prompt)
            self.assertTrue(a.publish_allowed, prompt)
            self.assertEqual(_gate(a), (True, None, None), prompt)

    def test_the_owners_football_sentence_passes_the_worker_gate(self):
        self.assertEqual(_gate(self.engine.assess('בנה לי משחק כדורגל עם מסירות ושערים')), (True, None, None))

    def test_a_real_person_name_stays_high_in_a_character_context(self):
        for prompt, subject in (('משחק עם מסי', 'מסי'), ('בנה לי משחק כדורגל עם מסי', 'מסי'), ('Messi game', 'messi'), ('a game with Messi', 'messi'),
                                ('משחק של מסי', 'מסי'), ('משחק בסגנון מסי', 'מסי'), ('משחק למסי', 'מסי'), ('המשחק והמסי הגיע', 'מסי'),
                                ('משחק: מסי הגיע לגמר', 'מסי'), ('משחק עם דמות של מסי', 'מסי'), ('game with Messi\'s face', 'messi'),
                                ('משחק עם רונאלדו', 'רונאלדו'), ('ronaldo game', 'ronaldo'), ('משחק עם ביונסה', 'ביונסה')):
            a = self.engine.assess(prompt)
            hits = [f for f in a.findings if f.right_kind == RightKind.PERSONA_LIKENESS and f.subject == subject]
            self.assertTrue(hits, (prompt, a.findings))
            self.assertEqual(hits[0].risk, RiskLevel.HIGH, prompt)
            self.assertEqual(a.status, GateStatus.LEGAL_REVIEW_REQUIRED, prompt)
            self.assertEqual(_gate(a)[:2], (False, 'rights_gate_not_clear'), prompt)

    def test_a_real_brand_or_character_name_stays_a_finding(self):
        for prompt, subject in (('Mario game', 'mario'), ('a game with Mario', 'mario'), ('Mario\'s world game', 'mario'), ('משחק עם מאריו', 'מאריו'),
                                ('Nike game', 'nike'), ('a Nikes game', 'nike'), ('Disneyland game', 'disney'), ('משחק דיסני', 'דיסני'),
                                ('Pokémon game', 'pokémon'), ('pokemon game', 'pokemon'), ('Batman game', 'batman'), ('משחק של מארוול', 'מארוול'),
                                ('Taylor Swift game', 'taylor swift'), ('adidas shoes site', 'adidas'), ('Drake game', 'drake'), ('לMario game', 'mario'),
                                ('supermario game', 'supermario'), ('mariokart game', 'mariokart'), ('pokemongo game', 'pokemongo'),
                                ('disneyplus app', 'disneyplus'), ('mario64 game', 'mario'), ('דיסנילנד משחק', 'דיסני'),
                                ('משחק מאריוקארט', 'מאריוקארט')):
            a = self.engine.assess(prompt)
            self.assertTrue(any(f.subject == subject and f.risk == RiskLevel.HIGH for f in a.findings), (prompt, a.findings))
            self.assertEqual(a.status, GateStatus.LEGAL_REVIEW_REQUIRED, prompt)

    def test_every_listed_name_is_found_as_a_word_and_not_inside_a_longer_word(self):
        for name in rights_ip._PERSON_HINTS + rights_ip._BRAND_CHARACTER_HINTS:
            hebrew = any('\u05d0' <= c <= '\u05ea' for c in name)
            self.assertTrue(rights_ip._HINT_RE[name].search(f'game {name} here'), name)
            self.assertTrue(rights_ip._HINTS.search(f'x {name} y'), name)
            inside = (name + '\u05d0\u05d1') if hebrew else (name + 'x')
            glued = ('\u05d0\u05d1\u05d2' + name) if hebrew else ('x' + name)
            for text in (f'game {inside} here', f'game {glued} here'):
                self.assertFalse(rights_ip._HINT_RE[name].search(text), (name, text))
                self.assertFalse(rights_ip._HINTS.search(text), (name, text))

    def test_the_like_exemption_is_not_blocked_by_a_name_inside_a_word(self):
        # `_risky` shares the hint pattern: a generic "like" reference that merely contains a name inside a word is still generic
        a = self.engine.assess('מראה: כמו משחק ילדים איכותי, עם מסירות')
        self.assertEqual((a.status, a.findings), (GateStatus.CLEAR, ()))
        b = self.engine.assess('מראה: כמו משחק ילדים איכותי, עם מסי')
        self.assertTrue(b.findings)


if __name__ == '__main__':
    unittest.main()
