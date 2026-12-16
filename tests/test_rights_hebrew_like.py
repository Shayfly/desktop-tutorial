"""GAME-FREE-RIGHTS (2026-12-15): the rights triage reads the customer's prompt, and its Hebrew "like" pattern matched the letters
"כמו" inside other words (כמות = quantity, כמובן = of course, כמוסה). A game request that merely said "a large quantity of obstacles"
ended in `rights_gate_not_clear` (status REVIEW). The real RightsEngine and the real worker gate are used: no double.
A real reference ("like Subway Surfers", "in the style of ...") still needs evidence."""
from __future__ import annotations

import types
import unittest
from pathlib import Path

from omni_prod.rights_ip import GateStatus, RightKind, RightsEngine, RightsEvidence
from omni_prod.worker_tasks import evaluate_release_gates

ROOT = Path(__file__).resolve().parents[1]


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


OWNER_BRIEF = 'מראה: ציור חמוד וצבעוני, כמו משחק ילדים איכותי, בלי טקסט קטן שקשה לקרוא.'


class AGenericCategoryIsNotANamedWork(unittest.TestCase):
    """2026-12-15: the owner's brief said 'like a quality children's game'. A reference is a named work; a category is not one."""
    engine = RightsEngine()

    def test_the_owners_sentence_is_clear_and_the_gate_lets_the_build_through(self):
        a = self.engine.assess(OWNER_BRIEF)
        self.assertEqual((a.status, a.findings, a.publish_allowed), (GateStatus.CLEAR, (), True))
        ok = types.SimpleNamespace(status='ready', report=types.SimpleNamespace(passed=True, failures=()))
        quality = types.SimpleNamespace(passed=True, score=100, minimum_score=70, blockers=())
        security = types.SimpleNamespace(passed=True, findings=())
        self.assertEqual(evaluate_release_gates(result=ok, quality=quality, security=security, rights=a), (True, None, None))

    def test_other_generic_descriptions_are_clear(self):
        for prompt in ("like a quality children's game", 'in the style of a cartoon', 'בסגנון של ציור צבעוני', 'כמו אתר מקצועי ונקי'):
            self.assertTrue(self.engine.assess(prompt).publish_allowed, prompt)

    def test_a_named_work_still_flags(self):
        for prompt in ('כמו סאבווי סרפרס', 'וכמו מריו', 'like Subway Surfers', 'כמו משחק של נינטנדו', 'כמו משחק סאבווי סרפרס',
                       'like a game called Foo', 'כמו Flappy Bird', 'I like a fast runner', 'כמו משחק ילדים של דיסני'):
            a = self.engine.assess(prompt)
            self.assertFalse(a.publish_allowed, prompt)
            self.assertTrue(a.findings, prompt)

    def gate(self, prompt):
        ok = types.SimpleNamespace(status='ready', report=types.SimpleNamespace(passed=True, failures=()))
        quality = types.SimpleNamespace(passed=True, score=100, minimum_score=70, blockers=())
        security = types.SimpleNamespace(passed=True, findings=())
        return evaluate_release_gates(result=ok, quality=quality, security=security, rights=self.engine.assess(prompt))

    def flagged(self, *prompts):
        for prompt in prompts:
            a = self.engine.assess(prompt)
            self.assertFalse(a.publish_allowed, prompt)
            self.assertTrue(a.findings, prompt)

    # review rounds 1 and 2: a name AFTER the subject. What may follow is an allow-list, on the same line.
    def test_a_name_after_a_clause_marker_still_flags(self):
        self.flagged('like a quality kids game, e.g. Subway Surfers', 'like a quality kids game, namely Subway Surfers',
                     'כמו משחק ילדים איכותי, למשל סאבווי סרפרס', 'כמו משחק ילדים איכותי. השם: סאבווי סרפרס',
                     'in the style of a game; Pac-Man vibes', 'בסגנון של ציור, צבעוני של פיקסאר')

    def test_a_name_after_the_subject_without_a_marker_still_flags(self):
        self.flagged('like a quality kids game, Subway Surfers', 'כמו משחק ילדים איכותי, subway', 'כמו משחק ילדים איכותי, 2048',
                     'כמו משחק ילדים איכותי, "נחשול"')

    def test_any_word_right_after_the_subject_that_is_not_an_allowed_opener_keeps_the_finding(self):
        self.flagged('כמו משחק ילדים איכותי, סאבווי סרפרס', 'כמו משחק ילדים איכותי; סאבווי סרפרס', 'כמו משחק ילדים איכותי. סאבווי סרפרס זה הכיוון',
                     'כמו משחק ילדים איכותי, לדוגמה סאבווי סרפרס', 'כמו משחק ילדים איכותי, נגיד סאבווי סרפרס', 'כמו משחק ילדים איכותי, דוגמת סאבווי סרפרס',
                     'כמו משחק ילדים איכותי, מבית נינטנדו', 'כמו משחק ילדים איכותי, כמובן סאבווי סרפרס', 'כמו משחק ילדים איכותי, שלנינטנדו',
                     'like a quality kids game, for example subway surfers', 'like a quality kids game, for instance subway surfers',
                     'like a quality kids game, ex. subway surfers', 'like a quality kids game, aka subway surfers', 'like a quality kids game, say subway surfers',
                     'like a quality kids game, subway surfers', 'like a quality kids game. subway surfers vibes', 'like a quality kids game, z.b. subway surfers',
                     'like a quality kids game, par exemple subway surfers', 'like a quality kids game, \u0405ubway \u0405urfers',
                     'כמו משחק ילדים איכותי, סאבווי סרפרס\u2122', 'כמו משחק ילדים איכותי, סאבווי\u05be סרפרס',
                     'כמו משחק ילדים איכותי,\n\u2022 סאבווי סרפרס'.replace('\n', ' '))

    def test_a_name_after_an_allowed_opener_with_a_signal_still_flags(self):
        self.flagged('כמו משחק ילדים איכותי, בלי טקסט, סאבווי סרפרס', 'כמו משחק ילדים איכותי, עם subway surfers', 'כמו משחק ילדים איכותי, עם 2048',
                     'like a quality kids game, with Subway Surfers', 'like a quality kids game, with big buttons, e.g. subway surfers',
                     'like a quality kids game, with a "name"', 'כמו משחק ילדים איכותי, בלי טקסט: סאבווי סרפרס',
                     'כמו משחק ילדים איכותי, עם דוגמה סאבווי סרפרס', 'like a quality kids game, with an example subway surfers',
                     'like a quality kids game, with Subway Surfers', 'like a quality kids game, with ' + 'big bright buttons and ' * 12)

    def test_a_label_that_introduces_a_name_keeps_the_finding(self):       # the ':' marker (review round 2, S1)
        self.flagged('כמו משחק ילדים איכותי, הדמות: סאבווי סרפרס', 'like a quality kids game, hero: subway surfer',
                     'כמו משחק ילדים איכותי. דוגמה: סאבווי סרפרס')

    def test_a_word_and_a_colon_is_a_field_only_when_it_is_a_plain_brief_field(self):     # review round 3, B1/S1
        self.flagged('like a kids game ref: Subway Surfers', 'Look: like a kids game vibe: "Subway Surfers 2" exactly',
                     'like a kids game hero: Sonic the Hedgehog', 'כמו משחק ילדים איכותי השראה: סאבווי סרפרס', 'כמו משחק ילדים איכותי דמות: סוניק הקיפוד',
                     'כמו משחק ילדים איכותי בסגנון: סאבווי סרפרס', 'Look: like a kids game. Reference: Angry Birds', 'מראה: כמו משחק ילדים איכותי. הדמות: סוניק הקיפוד',
                     'like a kids game character: sonic', 'like a kids game inspiration: sonic', 'כמו משחק ילדים איכותי. דמות: סוניק',
                     'like a quality kids game, name: subway surfer', 'כמו משחק ילדים איכותי, שם: סאבווי סרפרס', 'like a kids game, look: subway surfers')

    def test_a_plain_brief_field_after_the_like_text_is_not_read(self):
        for prompt in ('Look: like a kids game. Controls: tap to jump', 'מראה: כמו משחק ילדים איכותי. קהל יעד: ילדים בני 5', 'מראה: כמו משחק ילדים איכותי שם המשחק: קפיצה',
                       'look: like a kids game target audience: kids', 'מראה: כמו משחק ילדים איכותי. מוזיקה: שמחה. פלטפורמה: טלפון'):
            self.assertTrue(self.engine.assess(prompt).publish_allowed, prompt)

    def test_the_value_of_a_plain_field_is_read_for_a_name(self):          # review round 4, S1
        self.flagged('like a kids game type: "Subway Surfers 2"', 'כמו משחק ילדים איכותי שם: "סאבווי סרפרס 2"', 'Look: like a cute cartoon look: Pixar',
                     'like a kids game enemies: Goombas and Koopa Troopas', 'like a kids game. Name: Subway Surfers', 'like a kids game. Look: Pixar',
                     'כמו משחק ילדים איכותי. שליטה: נגיעה, 2048', 'like a kids game. Type: subway\u2122', 'כמו משחק ילדים איכותי. קהל: kids',
                     'like a kids game. Controls: tap to jump. Reference: Angry Birds')

    def test_a_number_field_may_hold_numbers(self):
        for prompt in ('מראה: כמו משחק ילדים איכותי. קהל: ילדים בני 5 עד 8', 'Look: like a kids game. Lives: 3. Price: free', 'look: like a kids game target audience: kids aged 5 to 8',
                       'מראה: כמו משחק ילדים איכותי. גיל: 5 עד 8. שלבים: 3'):
            self.assertTrue(self.engine.assess(prompt).publish_allowed, prompt)

    def test_a_number_field_holds_a_short_number_not_a_title(self):
        self.flagged('Look: like a kids game. Levels: 2048', 'מראה: כמו משחק ילדים איכותי. שלבים: 2048', 'look: like a kids game. Price: 1999', 'like a kids game lives: 12345')

    def test_originalize_removes_a_name_with_an_invisible_mark_in_it(self):    # review round 4, B1
        for prompt, name in (('make it like Subway\u200f Surfers', 'Subway Surfers'), ('אני רוצה לוגו של קו\u200fקה קולה', 'קוקה קולה'),
                             ('make a game in the style of Angry\u200b Birds', 'Angry Birds')):
            out = self.engine.originalize(prompt)
            self.assertIn('[ORIGINAL_ELEMENT]', out['original_brief'], prompt)
            self.assertNotIn(name.split()[0][:3], out['original_brief'].replace('[ORIGINAL_ELEMENT]', ''), prompt)

    def test_evidence_for_a_subject_with_an_invisible_mark_still_matches(self):  # review round 4, S2
        prompt = 'אני רוצה לוגו של קו\u200fקה קולה'
        ev = lambda subject: RightsEvidence('e1', RightKind.TRADEMARK, subject, 'licence', 'logo', 'ref', True)
        self.assertFalse(self.engine.assess(prompt).publish_allowed)
        self.assertTrue(self.engine.assess(prompt, evidence=(ev('קו\u200fקה קולה'),)).publish_allowed)
        self.assertTrue(self.engine.assess(prompt, evidence=(ev('קוקה קולה'),)).publish_allowed)

    def test_invisible_direction_marks_do_not_change_the_answer(self):
        self.assertTrue(self.engine.assess('כמו משחק\u200f ילדים\u200e איכותי').publish_allowed)
        self.assertTrue(self.engine.assess('\u202bכמו משחק ילדים\u202c איכותי, בלי\u200b טקסט.').publish_allowed)
        self.flagged('כמו משחק ילדים איכותי,\u200f סאבווי סרפרס')

    def test_a_capitalised_word_inside_an_opener_clause_is_a_title(self):
        self.flagged("like a cute look, with l'Oreal colors", 'like a kids game, with Angry colors')

    def test_the_owners_sentence_and_benign_continuations_stay_clear(self):
        for prompt in (OWNER_BRIEF, 'like a quality kids game, without text that is hard to read.', 'כמו משחק ילדים איכותי, עם כפתורים גדולים.',
                       'like a quality kids game, with big buttons and bright colours.', 'כמו משחק ריצה פשוט', 'כמו משחק פאזל לילדים',
                       'like a runner game for kids', 'like a puzzle game', 'כמו משחק ילדים איכותי ופשוט', 'כמו אפליקציה פשוטה, שלא צריך להסביר'):
            self.assertTrue(self.engine.assess(prompt).publish_allowed, prompt)

    def test_the_owners_real_brief_is_clear_through_the_worker_gate(self):
        brief = (ROOT / 'tests/fixtures/owner_brief_nachshol.txt').read_text(encoding='utf-8')
        self.assertIn('כמו משחק ילדים איכותי', brief)
        self.assertEqual(self.gate(brief), (True, None, None))
        a = self.engine.assess(brief)
        self.assertEqual((a.status, a.findings), (GateStatus.CLEAR, ()))

    def test_the_fields_of_the_brief_on_other_lines_do_not_matter(self):
        brief = (ROOT / 'tests/fixtures/owner_brief_nachshol.txt').read_text(encoding='utf-8')
        for tail in ('\nשליטה: נגיעה במסך.', '\nשליטה: נגיעה במסך, 3 חיים בכל שלב.', '\nקהל: ילדים בני 5 עד 8.', '\n3 חיים', '\niPhone',
                     '\nהדמות הראשית היא שועל כתום של יער.', '\nהמשחק צריך לעבוד על iPhone ועל אנדרואיד.', '\nמוזיקה: שמחה, בלי מילים.'):
            self.assertEqual(self.gate(brief + tail), (True, None, None), tail)
        # the sentence ends its line: the next line is another field even without a colon
        for prompt in ('מראה: ציור חמוד וצבעוני, כמו משחק ילדים איכותי.\nקהל ילדים בני 5 עד 8.',
                       'מראה: כמו משחק ילדים איכותי\nהדמות הראשית היא שועל כתום של יער'.replace('איכותי\n', 'איכותי.\n')):
            self.assertEqual(self.gate(prompt), (True, None, None), prompt)
        one_line = 'שם המשחק: קפיצת השועל. מראה: ציור חמוד, כמו משחק ילדים איכותי, בלי טקסט קטן. שליטה: נגיעה במסך. חיים: 3.'
        self.assertEqual(self.gate(one_line), (True, None, None))
        for prompt in ('מראה: כמו משחק ילדים איכותי שליטה: נגיעה במסך', 'מראה: כמו משחק ילדים איכותי. שליטה: נגיעה במסך. חיים: 3', 'מראה: כמו משחק ילדים איכותי. קהל: ילדים בני 5 עד 8. מחיר: חינם'):
            self.assertEqual(self.gate(prompt), (True, None, None), prompt)

    def test_a_subject_that_runs_over_a_line_break_keeps_the_finding(self):
        self.flagged('כמו משחק ילדים איכותי\nסאבווי סרפרס', 'like a quality kids game\nSubway Surfers')

    def test_padding_past_the_length_cap_still_flags(self):         # S1
        self.flagged('make it like a quality kids game the simple the great modern modern clean good clean the good Subway Surfers clone',
                     'כמו משחק ילדים איכותי נקי נקי איכותי נקי איכותי צבעוני פשוט יפה יפה חמוד צבעוני פשוט סאבווי סרפרס')

    def test_a_generic_subject_cut_by_the_length_cap_keeps_the_finding(self):
        subject = 'a ' + ' '.join(['cute'] * 7 + ['game'] + ['cute'] * 7 + ['fun'])        # exactly 80 characters, all generic words
        self.assertEqual(len(subject), 80)
        self.assertTrue(self.engine.assess('like ' + subject).publish_allowed)
        self.flagged('like ' + subject + ' with big buttons.', 'like ' + subject + ' without text.')

    def test_a_subject_of_descriptors_only_is_not_a_category(self):   # M1
        self.flagged('like kids', 'like the classic', 'כמו ילד חמוד')

    def test_other_risk_kinds_are_never_dropped(self):               # M2
        for prompt, status in (('copy a quality kids game', 'LEGAL_REVIEW_REQUIRED'), ('logo of a game', 'LEGAL_REVIEW_REQUIRED'),
                               ('שייראה בדיוק כמו משחק ילדים איכותי', 'LEGAL_REVIEW_REQUIRED')):
            a = self.engine.assess(prompt)
            self.assertEqual(a.status.value, status, prompt)
            self.assertTrue(a.findings, prompt)

    def test_a_number_is_a_title(self):                             # M4
        self.flagged('like the 2048 game', 'כמו משחק 2048')

    def test_a_name_in_any_quote_mark_is_a_name(self):               # M8, N2
        for mark in ('\u05f4\u05f4', '\u201c\u201d', '\u00ab\u00bb', '\u300c\u300d', '\u2039\u203a', '\u201e\u201f', '\u2018\u2019', "''", '""', '``'):
            self.flagged('like the game ' + mark[0] + 'game' + mark[1], 'כמו ' + mark[0] + 'משחק' + mark[1] + ' ילדים')

    def test_a_capitalised_word_is_a_title(self):                    # N1
        self.flagged('like the game Kids', 'in the style of Cartoon', 'like Design')

    def test_a_capitalised_word_after_the_subject_is_a_title(self):  # N1
        self.flagged('in the style of a cartoon, Pixar')

    def test_a_latin_word_inside_hebrew_text_is_a_name(self):        # N3
        self.flagged('כמו משחק kids', 'כמו game ילדים', 'כמו משחק ילדים איכותי, subway')

    def test_of_and_by_are_not_filler(self):                         # M3
        self.flagged('כמו משחק של ילדים', 'like a game by kids', 'like a game of kids', 'like a kids game from kids')

    def test_a_letter_in_front_of_a_noun_is_not_a_prefix(self):      # M5
        self.flagged('כמו גמשחק', 'כמו ממשחק')

    def test_a_word_that_ends_in_the_letters_is_not_the_pattern(self):   # M6
        self.assertTrue(self.engine.assess('סכמו את הנקודות בסוף').publish_allowed)


if __name__ == '__main__':
    unittest.main()
