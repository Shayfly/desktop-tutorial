"""RIGHTS-GENERIC-DESCRIPTORS (2026-12-21): the owner's game brief said "הגרפיקה צריכה להיראות כמו משחק מסחרי מקצועי" and the build stopped at
`rights_gate_not_clear` (status REVIEW): the Hebrew like-pattern captured "משחק מסחרי מקצועי" as a named work because "מסחרי" was not in the
generic list. The real RightsEngine and the real worker gate are used: no double. Only descriptors that can never be a name were added; a
phrase with a real name in it (any word that is not generic) keeps its finding, with or without a generic adjective next to it."""
from __future__ import annotations

import types
import unittest

from omni_prod import rights_ip
from omni_prod.rights_ip import GateStatus, RightsEngine
from omni_prod.worker_tasks import evaluate_release_gates

SENTENCE = 'הגרפיקה צריכה להיראות כמו משחק מסחרי מקצועי'
BRIEF = ('בנה לי משחק כדורגל לילדים עם מסירות ושערים.\n'
         f'{SENTENCE}.\n'
         'שליטה: נגיעה במסך\n'
         'קהל יעד: ילדים בני 8 עד 12\n'
         'מוזיקה: קצבית ושמחה, בלי מילים.\n')
HEB = sorted(w for w in rights_ip._GENERIC_DESCRIPTORS if rights_ip._HEB.search(w))
LAT = sorted(w for w in rights_ip._GENERIC_DESCRIPTORS if rights_ip._LAT.search(w))


def _gate(a):
    ok = types.SimpleNamespace(status='ready', report=types.SimpleNamespace(passed=True, failures=()))
    quality = types.SimpleNamespace(passed=True, score=100, minimum_score=70, blockers=())
    security = types.SimpleNamespace(passed=True, findings=())
    return evaluate_release_gates(result=ok, quality=quality, security=security, rights=a)


class TheOwnersSentence(unittest.TestCase):
    engine = RightsEngine()

    def test_the_sentence_alone_and_inside_a_realistic_brief_is_clear_through_the_worker_gate(self):
        for prompt in (SENTENCE, BRIEF, BRIEF.replace('\n', ' '), 'כדורגל. ' + SENTENCE + ', עם צבעים חמים'):
            a = self.engine.assess(prompt)
            self.assertEqual((a.status, a.findings, a.publish_allowed), (GateStatus.CLEAR, (), True), prompt)
            self.assertEqual(_gate(a), (True, None, None), prompt)

    def test_a_name_in_the_same_brief_still_stops_the_build(self):
        for prompt in (BRIEF + 'וגם כמו מריו', BRIEF + 'בסגנון של Disney', SENTENCE + ' וגם כמו סאבווי סרפרס',
                       'הגרפיקה כמו משחק מסחרי מקצועי של נינטנדו', 'הגרפיקה כמו משחק מסחרי מקצועי בשם פלאפי בירד'):
            a = self.engine.assess(prompt)
            self.assertFalse(a.publish_allowed, prompt)
            self.assertTrue(a.findings, prompt)
            self.assertNotEqual(_gate(a), (True, None, None), prompt)

    def test_the_owners_football_brief_without_the_sentence_is_unchanged(self):
        a = self.engine.assess('בנה לי משחק כדורגל עם מסירות ושערים')
        self.assertEqual((a.status, a.findings), (GateStatus.CLEAR, ()))


class EveryAddedDescriptor(unittest.TestCase):
    engine = RightsEngine()

    def test_the_lists_are_not_empty(self):
        self.assertGreaterEqual(len(HEB), 20)
        self.assertGreaterEqual(len(LAT), 6)

    def test_a_descriptor_next_to_a_category_noun_is_generic(self):
        for w in HEB:
            for prompt in (f'כמו משחק {w}', f'כמו משחק {w} מקצועי', f'כמו אתר {w}, בלי פרסומות'):
                a = self.engine.assess(prompt)
                self.assertTrue(a.publish_allowed and not a.findings, prompt)
        for w in LAT:
            for prompt in (f'like a {w} game', f'in the style of a {w} cartoon', f'like a {w} app, without ads'):
                a = self.engine.assess(prompt)
                self.assertTrue(a.publish_allowed and not a.findings, prompt)

    def test_the_same_descriptor_next_to_a_real_title_keeps_the_finding(self):
        for w in HEB:
            for prompt in (f'כמו משחק {w} מריו', f'כמו מריו {w}', f'כמו משחק {w} סאבווי סרפרס', f'כמו {w} פלאפי בירד', f'כמו משחק {w} של נינטנדו'):
                a = self.engine.assess(prompt)
                self.assertFalse(a.publish_allowed, prompt)
                self.assertTrue(a.findings, prompt)
        for w in LAT:
            for prompt in (f'like a {w} mario game', f'like {w} Mario', f'like a {w} game called foo', f'in the style of a {w} disney cartoon',
                           f'like a {w} subway surfers game', f'like a {w} Flappy Bird'):
                a = self.engine.assess(prompt)
                self.assertFalse(a.publish_allowed, prompt)
                self.assertTrue(a.findings, prompt)

    def test_a_title_made_of_a_descriptor_and_a_plain_word_keeps_the_finding(self):
        for prompt in ('like Real Madrid', 'like real madrid', 'like a real madrid game', 'like Strong Bad', 'like a strong bad game', 'like strong bad',
                       'like Real Racing', 'like a real racing game', 'like Commercial Break', 'like a commercial break game', 'like commercial break',
                       'כמו משחק אמיתי מדריד', 'כמו ריאל מדריד אמיתי', 'כמו משחק חזק באד'):
            a = self.engine.assess(prompt)
            self.assertFalse(a.publish_allowed, prompt)
            self.assertTrue(a.findings, prompt)

    def test_a_descriptor_without_a_category_noun_is_not_enough(self):
        for prompt in ('כמו מסחרי', 'like commercial', 'כמו מסחרי מקצועי', 'like polished premium'):
            self.assertFalse(self.engine.assess(prompt).publish_allowed, prompt)

    def test_the_named_works_that_were_flagged_before_are_still_flagged(self):
        for prompt in ('כמו מריו', 'like Mario', 'בסגנון של Disney', 'כמו סופר מריו קלאסי', 'כמו משחק ילדים של דיסני', 'like Subway Surfers'):
            a = self.engine.assess(prompt)
            self.assertFalse(a.publish_allowed, prompt)
            self.assertTrue(a.findings, prompt)

    def test_a_stricter_pattern_is_untouched_by_the_exemption(self):
        for prompt in ('copy a commercial game', 'in the voice of a professional', 'logo of a premium brand', 'לוגו של משחק מסחרי'):
            a = self.engine.assess(prompt)
            self.assertTrue(a.findings, prompt)


class TheDescriptorListHoldsNoName(unittest.TestCase):
    def test_no_descriptor_is_or_contains_a_known_title_brand_or_person(self):
        known = rights_ip._PERSON_HINTS + rights_ip._BRAND_CHARACTER_HINTS
        for w in rights_ip._GENERIC_DESCRIPTORS:
            self.assertEqual(w, w.lower(), w)
            self.assertFalse(rights_ip._HINTS.search(w), w)
            self.assertFalse(rights_ip._risky(w), w)
            for h in known:
                self.assertNotIn(h, w.split(), (w, h))
                self.assertNotEqual(w, h)

    def test_the_known_names_are_never_generic(self):
        for h in rights_ip._PERSON_HINTS + rights_ip._BRAND_CHARACTER_HINTS:
            for part in h.split():
                self.assertNotIn(part, rights_ip._GENERIC_FILLER, h)
                self.assertNotIn(part, rights_ip._GENERIC_NOUNS, h)

    def test_the_descriptors_are_in_the_filler_the_detector_reads_and_not_in_the_nouns(self):
        self.assertTrue(rights_ip._GENERIC_DESCRIPTORS <= rights_ip._GENERIC_FILLER)
        self.assertFalse(rights_ip._GENERIC_DESCRIPTORS & rights_ip._GENERIC_NOUNS)


if __name__ == '__main__':
    unittest.main()
