"""A platformer described without the word "game" is still a game (production 2026-12-01 14:10Z, prj_wmXPt9IRA23zbg).

Read-only Neon, intake_messages 2507/2508: the owner's fresh chat held the platformer brief ("הקופיף והבננות") and not once the
word "משחק". `classify_family` found no rule and fell to the web_app default, so the conversation asked "האם יישמרו פרטים
אישיים" and "האם זה אתר תוכן בלבד", and chose "במקום לוגו יופיע שם העסק". The model had asked a real game question; the
reply code took it out with `_no_question` and left its lead-in ("אני צריך ממך רק דבר אחד: 1.") and its explanation
("זה משנה איך נבנה את טבלת הניקוד.") as a dangling stub.

The text below is message 2507, exactly as stored; MODEL_REPLY is interpretation.reply of message 2508.
"""
import os
import unittest
from unittest import mock

from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor, _no_question
from omni_prod.intake.families import classify_family
from omni_prod.pricing import _FOUNDER_DEFAULT
from tests.test_conversation_os import MemoryBriefs

PRODUCTION_MESSAGE = """הגיבור: קוף קטן וחמוד שקופץ בין פלטפורמות בג'ונגל.
המטרה: לאסוף את כל הבננות בשלב ולהגיע לדגל בסוף.
מכשולים: נחשים שזזים הלוך ושוב. נגיעה בנחש מורידה לב.
חיים: 3 לבבות. כשהלבבות נגמרים, מתחילים את השלב מחדש.
שלבים: 5. כל שלב קשה יותר מהקודם: יש בו יותר נחשים, הקפיצות ארוכות יותר ונשאר פחות זמן.
זמן: 90 שניות לכל שלב.
שליטה: במחשב בחצים או ב-WASD, ובטלפון בכפתורים על המסך.
עיצוב: צבעוני ושמח, בסגנון קריקטורה, עם רקע של ג'ונגל ירוק ושמש.
טקסטים: כולם בעברית, כולל מסך הפתיחה, הניקוד, "ניצחת!" ו-"נסה שוב".
מסכים: מסך פתיחה עם כפתור "התחל", וטבלת ניקוד בסוף כל שלב."""
MODEL_REPLY = ("איזה משחק חמוד! הבנתי שאתם רוצים משחק פלטפורמות בג'ונגל: קוף שאוסף בננות, מתחמק מנחשים ומגיע לדגל, עם 5 שלבים "
               "ו-3 לבבות. אני צריך ממך רק דבר אחד: 1. האם הניקוד נשמר רק במשחק הנוכחי של השחקן, או שתרצו גם לשמור את השיאים "
               "של כולם כדי להשוות ביניהם? זה משנה איך נבנה את טבלת הניקוד.")
WEB_WORDS = ('פרטים אישיים', 'אתר תוכן', 'התחברות', 'תאריכים', 'לוגו', 'שם העסק', 'שמירת נתונים', 'מי ישתמש במערכת')


class TheClassification(unittest.TestCase):
    def test_the_production_message_has_no_game_word_and_is_a_game(self):
        self.assertNotIn('משחק', PRODUCTION_MESSAGE)
        self.assertEqual(classify_family(PRODUCTION_MESSAGE), 'game')

    def test_a_site_or_an_app_that_mentions_a_few_play_words_is_not_a_game(self):
        self.assertEqual(classify_family('אתר לחדר בריחה: שחקן נכנס, יש שלבים ונחשים בעיצוב, דגל בלוגו'), 'website')
        self.assertEqual(classify_family('אני צריך מערכת לניהול ניקוד של שחקנים ושלבים בליגה'), 'web_app')


class TheConversation(unittest.TestCase):
    def test_the_owner_is_asked_no_site_question(self):
        env = {k: v for k, v in os.environ.items() if k != 'OMNI_OUTPUT_GAME'}
        env['OMNI_OUTPUT_GAME'] = 'owner'
        with mock.patch.dict(os.environ, env, clear=True):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
            t = sup.turn(project_id='p', account_id=_FOUNDER_DEFAULT, message=PRODUCTION_MESSAGE, lang='he')
        self.assertEqual(t.interpretation['product_family'], 'game')
        asked = ' '.join([t.reply] + [q.he for q in t.questions])
        for word in WEB_WORDS:
            self.assertNotIn(word, asked, word)
        fields = sup.briefs.latest('p').brief.fields
        for k in ('login', 'personal_data', 'content_only', 'logo', 'font', 'dates'):
            self.assertNotIn(k, fields, k)


class TheModelsOwnLeadIn(unittest.TestCase):
    def test_taking_out_the_models_question_takes_its_lead_in_and_explanation_with_it(self):
        said = _no_question(MODEL_REPLY)
        self.assertIn('הבנתי שאתם רוצים משחק פלטפורמות', said)
        self.assertNotIn('רק דבר אחד', said)
        self.assertNotIn('זה משנה', said)
        self.assertNotIn('1.', said)

    def test_a_plain_sentence_that_is_not_a_lead_in_stays(self):
        self.assertEqual(_no_question('הבנתי. זה נשמע מעולה. מה השם?'), 'הבנתי. זה נשמע מעולה.')


if __name__ == '__main__':
    unittest.main()
