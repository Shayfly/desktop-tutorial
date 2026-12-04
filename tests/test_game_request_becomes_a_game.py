"""The owner's platformer request becomes a game, not a website (production 2026-11-30 22:09Z, prj_1OUkjJ1E02UHlQ).

What happened (read-only Neon, project aged-tree-68103298): the owner described a 2D platformer ("הקופיף והבננות": a monkey, bananas,
snakes, 5 levels, 3 hearts, 90 seconds). OMNI_OUTPUT_GAME was `owner` in the Vercel production environment since 13:06Z. The
request was still classified `web_app`: its last line says "טבלת ניקוד", and "ניקוד" is one of the app cues (score keeping for a
board-game app), which made `classify_family` skip the game rule and fall to the web-app default. The conversation then asked a
website's questions (personal data, a content site), the approved brief carried no "Output type v1: game" line, and the m5 build
contract said `self_contained_web_v1` with no game anywhere.

The text below is the owner's message, exactly as stored in intake_messages.
"""
import json
import os
import unittest
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake.families import classify_family, read_output_type
from omni_prod.pricing import _FOUNDER_DEFAULT
from tests.test_conversation_os import MemoryBriefs

OWNER_MESSAGE = """הגיבור הוא קוף קטן וחמוד שקופץ בין פלטפורמות בג'ונגל.
המטרה: לאסוף את כל הבננות בשלב ולהגיע לדגל בסוף.
מכשולים: נחשים שזזים הלוך ושוב. נגיעה בנחש מורידה לב.
3 לבבות. כשנגמרים הלבבות, מתחילים את השלב מחדש.
5 שלבים. כל שלב קשה יותר: יותר נחשים, קפיצות ארוכות יותר ופחות זמן.
מגבלת זמן: 90 שניות לשלב.
שליטה: חצים או WASD במחשב, וכפתורים על המסך בטלפון.
עיצוב: צבעוני ושמח, סגנון קריקטורה, רקע ג'ונגל ירוק עם שמש.
כל הטקסטים במשחק בעברית: מסך פתיחה, ניקוד, "ניצחת!" ו-"נסה שוב".
מסך פתיחה עם כפתור "התחל", וטבלת ניקוד בסוף כל שלב."""
WEB_QUESTION_WORDS = ('פרטים אישיים', 'אתר תוכן', 'התחברות', 'תאריכים', 'לוגו', 'שמירת נתונים', 'מי ישתמש במערכת')
OTHER = 'usr_someone_else'


def flag(value=None):
    env = {k: v for k, v in os.environ.items() if k != 'OMNI_OUTPUT_GAME'}
    if value is not None:
        env['OMNI_OUTPUT_GAME'] = value
    return mock.patch.dict(os.environ, env, clear=True)


def turn(account, message=OWNER_MESSAGE, sup=None, **kw):
    sup = sup or ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
    return sup, sup.turn(project_id='p', account_id=account, message=message, lang='he', **kw)


class TheClassification(unittest.TestCase):
    def test_the_owners_exact_message_is_a_game(self):
        self.assertEqual(classify_family(OWNER_MESSAGE), 'game')

    def test_root_cause_the_score_word_alone_no_longer_hides_the_game(self):
        # the cue that did it: the same message without any other change
        self.assertIn('ניקוד', OWNER_MESSAGE)
        self.assertEqual(classify_family(OWNER_MESSAGE.replace('ניקוד', 'תוצאה')), 'game')   # it was game without the word too
        # the same tail on a text with no play in it is still no game, and an app for scores is still an app
        self.assertEqual(classify_family('אפליקציה לניהול ניקוד במשחקי לוח'), 'web_app')
        self.assertEqual(classify_family('אני צריך מערכת שמנהלת ניקוד של משחק הכדורגל של הנוער'), 'web_app')

    def test_a_site_that_mentions_a_game_is_still_a_site(self):
        self.assertEqual(classify_family('אתר לחנות משחקים עם ניקוד נאמנות ללקוחות'), 'website')


class TheConversationOfTheOwner(unittest.TestCase):
    def test_with_the_rollout_open_for_the_owner_the_conversation_asks_no_website_question(self):
        with flag('owner'):
            sup, t = turn(_FOUNDER_DEFAULT)
        self.assertEqual(t.interpretation['product_family'], 'game')
        asked = ' '.join([t.reply] + [q.he for q in t.questions])
        for word in WEB_QUESTION_WORDS:
            self.assertNotIn(word, asked, word)
        row = sup.briefs.latest('p')
        self.assertEqual({k for k in row.brief.fields if k.startswith('game_')}, {'game_play', 'game_levels', 'game_controls'})
        for k in ('login', 'personal_data', 'content_only', 'dates', 'duplicates'):
            self.assertNotIn(k, row.brief.fields, k)

    def test_the_game_answers_are_the_owners_own_words_not_a_paraphrase(self):
        with flag('owner'):
            sup, _ = turn(_FOUNDER_DEFAULT)
        fields = sup.briefs.latest('p').brief.fields
        self.assertIn('לאסוף את כל הבננות', fields['game_play']['value'])
        self.assertIn('נגיעה בנחש מורידה לב', fields['game_play']['value'])
        self.assertIn('5 שלבים', fields['game_levels']['value'])
        self.assertIn('WASD', fields['game_controls']['value'])
        self.assertEqual({fields[k]['source'] for k in ('game_play', 'game_levels', 'game_controls')}, {'message'})

    def test_a_request_that_does_not_say_how_to_win_is_asked_the_games_questions(self):
        with flag('owner'):
            sup, t = turn(_FOUNDER_DEFAULT, 'אני רוצה משחק פלטפורמה עם קוף שקופץ')
            seen = [t]
            for _ in range(3):           # the look is asked first (the detector's order), then what a game needs
                if 'game_play' in [q.id for q in seen[-1].questions]:
                    break
                seen.append(sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message='תחליט אתה', lang='he'))
        last = seen[-1]
        self.assertIn('game_play', [q.id for q in last.questions])
        self.assertIn('איך מנצחים ואיך מפסידים', last.reply)
        for t in seen:
            for word in WEB_QUESTION_WORDS:
                self.assertNotIn(word, t.reply, word)
        # nobody can "decide" how the game is won: the customer's own idea is never invented
        self.assertNotIn('game_play', sup.briefs.latest('p').brief.fields)

    def test_a_game_is_complete_after_its_picture_answer_and_never_carries_a_website_line(self):
        with flag('owner'):
            sup, _ = turn(_FOUNDER_DEFAULT)
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message='קוף קטן שקופץ על פלטפורמות בג׳ונגל', lang='he')
            row = sup.briefs.latest('p')
            self.assertTrue(row.complete, d.missing(row.brief))
            prompt, _ = d.build_prompt(row.brief)
        self.assertEqual(read_output_type(prompt), 'game')
        self.assertNotIn('CONTENT-ONLY website', prompt)
        self.assertIn('Game (what the player does; how they win and lose):', prompt)
        self.assertIn('Controls:', prompt)

    def test_the_contract_the_worker_reads_says_game(self):
        from omni_prod.game_kit.builder import is_game_build
        from omni_prod.product_architect import ProductArchitect
        with flag('owner'):
            sup, _ = turn(_FOUNDER_DEFAULT)
            sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message='קוף קטן שקופץ על פלטפורמות בג׳ונגל', lang='he')
            prompt, _ = d.build_prompt(sup.briefs.latest('p').brief)
            contract = ProductArchitect().compile(prompt, project_id='prj_x', contract_version=1)
        self.assertEqual(contract.output_family, 'game')
        self.assertTrue(is_game_build({'build_contract': contract.to_dict()}))
        self.assertEqual(contract.status, 'READY', [q for q in contract.to_dict().get('clarification_questions', ())])


class ASiteIsNotAsked(unittest.TestCase):
    def test_a_site_request_gets_no_game_fields_and_keeps_its_own_questions(self):
        with flag('owner'):
            sup, t = turn(_FOUNDER_DEFAULT, 'אני רוצה אתר לחנות שלי עם שעות פתיחה, בלי ניקוד ובלי שלבים. עם עיצוב ירוק')
        fields = sup.briefs.latest('p').brief.fields
        self.assertEqual([k for k in fields if k.startswith('game_')], [])
        self.assertEqual([q.id for q in d.pending(sup.briefs.latest('p').brief) if q.id.startswith('game_')], [])


class TheRolloutClosed(unittest.TestCase):
    NOT_YET_HE = 'משחק עוד לא'

    def check(self, account, value):
        with flag(value):
            sup, t = turn(account)
        self.assertEqual(t.unsupported, 'game')
        self.assertIn(self.NOT_YET_HE, t.reply)
        self.assertEqual(t.questions, [])
        self.assertIsNone(sup.briefs.latest('p'))                  # no brief: nothing was started, a website least of all
        for word in WEB_QUESTION_WORDS:
            self.assertNotIn(word, t.reply, word)
        self.assertNotIn('אתר תוכן', t.reply)

    def test_flag_off_the_owner_gets_one_not_yet_answer_and_no_website(self):
        self.check(_FOUNDER_DEFAULT, None)

    def test_flag_owner_another_account_gets_the_same_answer(self):
        self.check(OTHER, 'owner')

    def test_the_answer_is_one_short_paragraph(self):
        with flag(None):
            _, t = turn(_FOUNDER_DEFAULT)
        self.assertLessEqual(len([x for x in t.reply.splitlines() if x.strip()]), 2, t.reply)


if __name__ == '__main__':
    unittest.main()
