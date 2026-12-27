"""A requirement nobody asked for must not block the build, and the customer must be able to remove it (the owner, production, 2026-12-24).

What he saw, a fighting-game brief on the phone: the plan screen said "מה חוסם כרגע: חלק מהאפליקציה עוד לא מוכן: משימות מתוזמנות", the approve
button was off, and "תעדכן את הבקשה בלי", "לא צריך", "בלי ..." released nothing. Earlier in the same chat "תבנה בלי ותעדכן" was answered and
the paragraph about multiplayer and its lobby came back.

Reproduced on main 4ea58453, on the real path (ProductArchitect.compile; the real investor_app._supervisor with its own admission):
  * "תזמון מכות מדויק" -> scheduled_http (vocabulary.SCHEDULE_WORDS holds the bare words "תזמון" / "מתוזמן"). THIS STAYS: three attempts
    to read game timing out of the words each dropped real requests without a word (reviews of #946), so the words that order scheduled
    work are a superset of main's, and the game is released by the exit below: one sentence or one button;
  * scheduled work is an infrastructure kind, in no table of what the customer may remove: the chat answered "את משימות מתוזמנות אי אפשר
    להסיר, כי זה חייב להישאר בתוכנית", and the plan screen had no button for it;
  * with multiplayer AND a lobby in the request, "תבנה בלי" removed the lobby alone, promised the approval button, and the paragraph about
    multiplayer followed in the same answer; "תבנה בלי ותעדכן" was not read at all.
His original brief is not available: "תזמון" as the first trigger is likely, not a fact.

Offline: no database, no model, no paid call (tests/capability_dismissal_harness.py says what is replaced)."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from omni_prod import capability_dismissal as CD
from omni_prod.conversation import chat_removal as CR
from omni_prod import discovery as d
from omni_prod import investor_app
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.infrastructure_registry import INFRASTRUCTURE_KINDS
from omni_prod.intent_terms import has_hebrew_word
from omni_prod.vocabulary import SCHEDULE_WORDS
from omni_prod.pricing import _FOUNDER_DEFAULT
from omni_prod.product_architect import ProductArchitect, scheduled_words
from tests.capability_dismissal_harness import CHAT_ANSWERS, GAME_ANSWERS, Harness, WEB_HE, blocker_codes, capability_keys

# a game that speaks of timing gets scheduled work, as on main; the customer removes it (TheOwnersGame)
GAME_TIMING = ('משחק קרב עם תזמון מכות מדויק', 'משחק קרב: קומבו לפי תזמון', 'משחק עם תזמון מושלם')
# vocabulary.SCHEDULE_WORDS of main 4ea58453, word for word: whatever ordered scheduled work there orders it here
MAIN_SCHEDULE_WORDS = (
    'cron', 'recurring job*', 'background job*', 'scheduled job*', 'scheduled task*', 'daily digest', 'weekly digest',
    'reminder*', 'follow-up*', 'recurring', 'every day at', 'every morning at', 'every week on', 'nightly',
    'תזכורת', 'תזכורות', 'להזכיר', 'יזכיר', 'תזמון', 'מתוזמן', 'מתוזמנת', 'מתוזמנות', 'משימה מתוזמנת',
    'שליחה אוטומטית', 'דוח יומי', 'דוח שבועי', 'סיכום יומי', 'סיכום שבועי', 'כל יום בשעה', 'כל בוקר בשעה',
    'פעם ביום לשלוח', 'פעם בשבוע לשלוח',
)
# round 3 of the review: the three "closed shapes" each dropped these (approvable, scheduled jobs never mentioned)
DROPPED_BY_THE_SHAPES = (
    'אפליקציה למסעדת המבורגרים: תפריט, תזמון הקומבו השבועי, רשימת הזמנות.',
    'אפליקציה למסעדה: תפריט, תזמון קומבו צהריים כל יום ראשון, רשימת הזמנות.',
    'אפליקציה למסעדה: תפריט, מבצע קומבו לפי תזמון שבועי, רשימת הזמנות.',
    'מערכת שיווק: תזמון בעיטות פתיחה של קמפיינים, רשימת לקוחות.',
    'מערכת חשמל: רשימת לוחות, תזמון מכות חשמל בלוח הבקרה.',
    'מערכת אבטחה: תזמון מכות סייבר מדומות על השרתים, רשימת תוצאות.',
    'אתר למועדון אגרוף: תזמון אגרופים וחוגים למתאמנים, רשימת חוגים.',
    'משחק קרב: תזמון מכות והודעות לשחקנים כל בוקר',
    'קומבו לפי תזמון של הודעות ללקוחות',
    'אתר לליגת כדורגל: רשימת קבוצות, לוח משחקים עם תזמון אוטומטי, טבלת ניקוד.',
    'אתר לליגת כדורסל שכונתית: קבוצות, לוח משחקים בתזמון אוטומטי, תוצאות.',
    'מערכת לניהול ליגת כדורגל: רשימת קבוצות, לוח משחקים בתזמון נכון, טבלת ניקוד.',
    'אתר לחנות משחקי קופסה: קטלוג, עדכון מחירים בתזמון אוטומטי, צור קשר.',
    'אתר לחברת משחקים: רשימת משחקים, עדכונים ללקוחות עם תזמון אוטומטי.',
    'משחק קרב, תזמון מושלם, שליחת דוח כל שבוע. שחקן יחיד.',
    'משחק קרב: קומבו לפי תזמון, ושליחת דוח כל יום ראשון למנהל. שחקן יחיד.',
    'משחק קרב. תזמון מושלם. כל בוקר לשלוח התראות לשחקנים. שחקן יחיד.',
    'משחק טריוויה: שאלה חדשה כל יום, תזמון אוטומטי, שחקן יחיד.',
    'משחק טריוויה יומי עם תזמון אוטומטי. שחקן יחיד.',
)
MULTI_LINE = 'אתר לחברת משחקים\n- קטלוג\n- תזמון אוטומטי\n- פרסום מבצעים\n- תזכורת יומית ללקוחות\n- צור קשר'
# real requests for scheduled work: every one still gets it
ASKED = (
    'אפליקציה לניהול משימות עם תזכורת יומית במייל',
    'מערכת מכירות עם דוח שבועי למנהל',
    'אתר לקליניקה עם שליחה אוטומטית כל בוקר בשעה 8',
    'אפליקציה לרשתות חברתיות עם תזמון פוסטים',
    'מערכת דיוור עם הודעות מתוזמנות ללקוחות',
    'מערכת עם משימות מתוזמנות לגיבוי',
    'A CRM with a cron job that syncs the leads',
    'A habit tracker with a daily reminder',
    'A dashboard with a weekly digest for the team',
)
# review of #946, S1: the first fix took the bare words out, and each of these (scheduled work on main) was dropped without a word
ASKED_BY_THE_BARE_WORD = (
    'אוטומציה מתוזמנת', 'אוטומציה שרצה בתזמון קבוע', 'סוכן עם תזמון: רץ כל יום', 'סנכרון מתוזמן', 'גיבוי מתוזמן', 'תזמון גיבויים',
    'התראות מתוזמנות', 'הודעות וואטסאפ מתוזמנות', 'הודעות שמתוזמנות מראש', 'תזמון של הודעות', 'תזמון הודעת וואטסאפ',
    'תזמון שליחת מיילים', 'ניוזלטר מתוזמן', 'תזמון דוח חודשי', 'תזמון קמפיינים', 'תזמון סטורי', 'תזמון מראש של פוסטים',
    'המשימות המתוזמנות', 'ההודעות המתוזמנות',
)
# re-review of #946, B1: the second fix left a timing word out whenever one of twenty words stood within three words of it. Each of these
# was approvable with nothing said; on main each is blocked on scheduled work. Rows 1-9 are checked on the chat too.
DROPPED_BY_THE_WIDE_RULE = (
    'אפליקציה לניהול רשתות: רשימת פוסטים, תזמון פוסטים בקצב קבוע.',
    'אפליקציה לניהול רשתות: תזמון פוסטים בלחיצה אחת, רשימת פוסטים וקמפיינים.',
    'מערכת לניהול משרד: רשימת משימות, משימות מתוזמנות, חסימה של משתמשים וגיבוי.',
    'משחק קרב לטלפון עם קומבו מכות ושליחת דוח מתוזמן כל שבוע למנהל הליגה. שחקן יחיד.',
    'מערכת לניהול שרת קבצים: רשימת קבצים, גיבוי מתוזמן עם חסימה של כתובות.',
    'מערכת אבטחה: זיהוי התקפות, סריקות מתוזמנות ודוחות.',
    'מערכת לתזמון התקפות סייבר מדומות לבדיקות: רשימת מערכות ותוצאות.',
    'אפליקציה לקצב השכונתי: התראות מתוזמנות על מלאי, רשימת מוצרים.',
    'אפליקציה לניהול משרד: רשימת קבצים, תזמון מושלם של גיבויים.',
)
DROPPED_PHRASES = (
    'תזמון קצב שליחת ההודעות', 'תזמון הודעות בקצב קבוע', 'תזמון מושלם של פוסטים לרשתות', 'לחיצות על כפתור תזמון הפוסט',
    'הודעות מתוזמנות בקצב קבוע ללקוחות', 'מערכת מושלמת עם הודעות מתוזמנות ללקוחות', 'הפתרון המושלם לתזמון פוסטים',
    'שליחת הודעות בתזמון מושלם ללקוחות', 'חדר כושר לאגרוף: הודעות מתוזמנות למתאמנים', 'מועדון אגרוף: תזמון הודעות למתאמנים',
    'תזמון פוסטים בכמה לחיצות', 'מערכת השקיה שפועלת בתזמון מדויק',
)
GAMES_THAT_ASK = (
    'משחק קרב עם מכות. גיבוי מתוזמן כל לילה',
    'משחק קרב עם קומבו מכות, ובנוסף גיבוי מתוזמן של הניקוד',
    'משחק קרב עם מכות ובעיטות. שליחת התראה מתוזמנת לשחקן כל בוקר',
    'משחק קרב עם מכות ושליחת הודעות בתזמון מושלם לשחקנים',
    'משחק ניהול: תזמון מושלם של קמפיינים',
    'משחק ניהול ליגה: תזמון מושלם של טורנירים לכל שבוע',
    'משחק קרב עם חסימה מתוזמנת של שחקנים',
)
INVENTORY = 'אפליקציה לניהול מלאי: רשימת מוצרים, התראות מתוזמנות על חוסרים וגיבוי מתוזמן כל לילה.'
SOCIAL = 'אפליקציה לניהול רשתות: תזמון מראש של פוסטים לכל שבוע.'
TWO_CAUSES = 'אפליקציה לניהול עובדים: רשימת עובדים, דוח שבועי למנהל ותזכורות לעובדים.'
ONE_PHRASE = 'אפליקציה לניהול מכירות: רשימת עסקאות ודוח שבועי למנהל.'
# the owner's second brief (2026-12-24, 11:06): "שילובי" (combos) holds the letters of "לובי"
COMBOS = ('משתמש בהגנה חזקה, מכות כבדות ושילובי התקפות מורכבים.', 'תמוך בחסימה, שבירת הגנה ושילובי מכות.',
          'רצף לחיצות במהלך הפעולה מאפשר שילובי מכות.', 'עיצוב בשילובי צבעים חמים.', 'שילובים של טעמים.')
LOBBIES = ('לובי מעוצב', 'הלובי המעוצב', 'ישיבה בלובי', 'חדרים ולובי', 'לובי המתנה', 'חדר לובי', 'a designed lobby')
# what the customer says to build WITHOUT is not a request
REFUSED = (
    'משחק קרב לטלפון. בלי משימות מתוזמנות',
    'משחק קרב לטלפון. ללא משימות מתוזמנות',
    'משחק קרב לטלפון. לא צריך משימות מתוזמנות',
    'משחק קרב לטלפון. אין צורך במשימות מתוזמנות',
    'משחק קרב לטלפון, בלי תזכורות',
    'A fighting game for the phone, without scheduled jobs',
    'A fighting game for the phone, no reminders',
)
REMINDER_APP = 'אפליקציה לניהול משימות אישיות: רשימת משימות, סימון שבוצע, ותזכורת יומית על מה שנשאר.'
FIGHTING_GAME = 'משחק קרב לטלפון: שני לוחמים, מכות ובעיטות עם תזמון מכות מדויק, קומבו לפי תזמון. שחקן יחיד.'
BOTH = WEB_HE + ' טורניר מרובה משתתפים בין האורחים.'      # the lobby word AND the multiplayer words: both asked for by the request itself
GAME = {'game.matchmaking', 'game.multiplayer'}
PARAGRAPH = 'אי אפשר לבנות את הבקשה הזאת'


def game_keys(text: str) -> list[str]:
    plan = ProductArchitect().compile(text, project_id='p', contract_version=1).capability_plan
    return sorted(r.key for r in plan.requirements if r.key.startswith('game.'))


def kinds(text: str) -> list[str]:
    return [r.kind for r in ProductArchitect().compile(text, project_id='p', contract_version=1).infrastructure]


class TheWords(unittest.TestCase):
    """A and B, on the real ProductArchitect.compile."""

    def test_whatever_ordered_scheduled_work_on_main_orders_it_here(self):
        """The superset: main's own words, and every phrase the three review rounds found dropped by an exemption. No exemption exists."""
        self.assertFalse(set(MAIN_SCHEDULE_WORDS) - set(SCHEDULE_WORDS))
        for word in MAIN_SCHEDULE_WORDS:
            self.assertIn('scheduled_http', kinds(f'מערכת לניהול עסק: {word.rstrip("*")}.'), word)
        for phrase in ASKED_BY_THE_BARE_WORD + DROPPED_PHRASES:
            self.assertIn('scheduled_http', kinds(f'מערכת לניהול עסק: {phrase}.'), phrase)
        for text in (INVENTORY, SOCIAL) + DROPPED_BY_THE_WIDE_RULE + GAMES_THAT_ASK + DROPPED_BY_THE_SHAPES + GAME_TIMING:
            self.assertIn('scheduled_http', kinds(text), text)

    def test_a_game_that_speaks_of_timing_gets_it_and_the_word_is_found_to_be_quoted(self):
        for text in GAME_TIMING + ('תזמון מכות', 'קומבו לפי תזמון', 'תזמון אוטומטי של מכות', 'משחק עם תזמון מושלם'):
            self.assertEqual(scheduled_words(text), ['תזמון'], text)

    def test_a_request_of_several_lines_is_read_as_compile_reads_it(self):
        """Round 3, S1: compile() reads the request as one line and scheduled_words() did not, so the blocked answer quoted no word."""
        self.assertIn('scheduled_http', kinds(MULTI_LINE))
        self.assertEqual(scheduled_words(MULTI_LINE), ['תזמון', 'תזכורת'])
        for text in (MULTI_LINE, 'אתר למשרד\nבלי הרשמה\nתזכורת יומית ללקוחות', 'אתר למשרד, בלי הרשמה\nותזכורת יומית',
                     'אתר למשרד\n- בלי תזכורות\n- דוח\nשבועי למנהל', 'אתר למשרד עם משימות\nמתוזמנות'):
            self.assertEqual(bool(scheduled_words(text)), 'scheduled_http' in kinds(text), text)      # a word is quoted iff the item is there

    def test_a_real_request_for_scheduled_work_still_gets_it(self):
        for text in ASKED:
            self.assertIn('scheduled_http', kinds(text), text)

    def test_what_the_customer_refuses_is_not_a_request(self):
        for text in REFUSED:
            self.assertNotIn('scheduled_http', kinds(text), text)

    def test_the_words_that_ordered_it_are_found_and_a_refusal_has_none(self):
        self.assertEqual(scheduled_words(REMINDER_APP), ['תזכורת'])              # without the letter attached in front of it
        self.assertEqual(scheduled_words(TWO_CAUSES), ['דוח שבועי', 'תזכורות'])
        self.assertEqual(scheduled_words(FIGHTING_GAME), ['תזמון'])
        self.assertEqual(scheduled_words('משחק. בלי משימות מתוזמנות'), [])

    def test_the_item_written_by_its_own_name_is_a_cause_of_its_own(self):
        text = 'מערכת לניהול משרד: תזכורת יומית לעובדים, משימות מתוזמנות, חסימה של משתמשים.'
        self.assertEqual(scheduled_words(text), ['תזכורת', 'משימות מתוזמנות'])


class TheLobby(unittest.TestCase):
    """The owner's second brief: no multiplayer word in it, blocked by player matchmaking and multiplayer. On the real compile."""

    def test_combos_are_not_a_lobby(self):
        for sentence in COMBOS:
            self.assertEqual(game_keys('משחק קרב לטלפון, שחקן יחיד. ' + sentence), [], sentence)
        self.assertEqual(game_keys('משחק קרב לטלפון, שחקן יחיד. ' + ' '.join(COMBOS[:3])), [])
        for word in ('שילובי מכות', 'שילובים', 'בשילובי', 'ושילובי', 'השילובים'):
            self.assertFalse(has_hebrew_word(word, 'לובי'), word)

    def test_a_lobby_is_still_a_lobby(self):
        for phrase in LOBBIES:
            self.assertEqual(game_keys(f'אתר לקהילת שחקנים: {phrase}, חדרים ודירוג.'), ['game.matchmaking', 'game.multiplayer'], phrase)
        for word in ('לובי', 'הלובי', 'בלובי', 'ולובי', 'שבלובי', 'כשהלובי', 'כשבלובי', 'לובי המתנה', 'חדר לובי'):
            self.assertTrue(has_hebrew_word(word, 'לובי'), word)

    def test_quotation_marks_a_maqaf_and_the_plural_do_not_hide_it(self):
        """Re-review: the edge of a word was "any character of the Hebrew block", which holds ״ ׳ and ־; the owner writes ״לובי״."""
        for phrase in ('מסך ״לובי״ שבו ממתינים לשחקנים', 'מסך "לובי" שבו ממתינים', 'לובי־המתנה לשחקנים', 'שני לובים', 'כמה לוביים', 'הלוביים'):
            self.assertEqual(game_keys(f'אתר לקהילת שחקנים: {phrase}, חדרים ודירוג.'), ['game.matchmaking', 'game.multiplayer'], phrase)
        self.assertEqual(game_keys('אתר לקהילת שחקנים: שילוביים של צבעים, חדרים ודירוג.'), [])

    def test_an_underscore_is_not_part_of_the_word(self):
        """Round 4, S2: \\w holds the underscore, so "_לובי_" (emphasis) and "לובי_המתנה" lost the lobby they have on main."""
        for phrase in ('מסך _לובי_ שבו ממתינים', 'לובי_המתנה לשחקנים', '_הלובי_'):
            self.assertEqual(game_keys(f'אתר לקהילת שחקנים: {phrase}, חדרים ודירוג.'), ['game.matchmaking', 'game.multiplayer'], phrase)

    def test_any_run_of_attached_letters_is_read_as_on_main(self):
        """Round 3, B4: a list of prefix pairs lost "ומהלובי", "ושבלובי", "שמהלובי", which main read. Any run of מ ש ה ו כ ל ב, up to four."""
        for word in ('ומהלובי', 'ושבלובי', 'שמהלובי', 'וכשבלובי', 'מהלובי'):
            self.assertTrue(has_hebrew_word(word, 'לובי'), word)
            self.assertEqual(game_keys(f'אתר לקהילת שחקנים: יציאה {word} לחדרים, ודירוג.'), ['game.matchmaking', 'game.multiplayer'], word)
        for word in ('שילובי', 'גלובלי', 'קולוביים', 'שילובים', 'בשילובי'):
            self.assertFalse(has_hebrew_word(word, 'לובי', 'לובים', 'לוביים'), word)


class TheTable(unittest.TestCase):
    def test_every_infrastructure_kind_is_decided_once_and_only_scheduled_work_may_go(self):
        self.assertEqual(CD.unclassified_infrastructure(INFRASTRUCTURE_KINDS), [])
        self.assertEqual([k for k in INFRASTRUCTURE_KINDS if CD.dismissible(k)], ['scheduled_http'])
        for kind in ('database', 'auth_session', 'object_storage', 'outbound'):
            with self.assertRaises(CD.DismissalError) as raised:
                CD.require_dismissible(kind)
            self.assertEqual(raised.exception.code, 'capability_not_dismissible', kind)


class Chat(unittest.TestCase):
    """C, E and F on the real chat: investor_app._supervisor (the app's own admission), the real planner and cost quote."""
    account = 'usr_1'

    def setUp(self):
        self.h = Harness().__enter__()
        self.addCleanup(self.h.__exit__, None, None, None)
        self.h.v28.resolve_project_key.return_value = (SimpleNamespace(id=self.account), 'tenant')
        self.store = MemoryConversationStore()
        self.h.enter_context(patch.object(investor_app, '_conversation_store', return_value=self.store))
        self.h.enter_context(patch.object(investor_app, '_project_context', return_value=lambda pid: {}))

    def _sup(self):
        return investor_app._supervisor('tenant', self.account)

    def say(self, text, lang='he'):
        return self._sup().turn(project_id='prj_1', account_id=self.account, message=text, lang=lang)

    def start(self, text, lang='he'):
        turn = self.say(text, lang)
        for _ in range(10):
            row = self.h.repo.latest('prj_1')
            if row is not None and row.complete:
                return turn
            ids = [q.id for q in turn.questions] or [q['id'] for q in d.missing(row.brief)['pending']]
            answers = {i: GAME_ANSWERS.get(i, CHAT_ANSWERS.get(i, d.DELEGATE)) for i in ids}
            turn = self._sup().turn(project_id='prj_1', account_id=self.account, lang=lang, answers=answers)
        raise AssertionError('the chat never reached the summary')

    def dismissed(self):
        return CD.dismissed_keys(self.h.repo.latest('prj_1').brief)

    def plan(self):
        self.h.complete()
        return self.h.plan()


class ScheduledWorkInTheChat(Chat):
    def blocked_start(self):
        turn = self.start(REMINDER_APP)
        plan = self.plan()
        self.assertFalse(plan['can_build'])
        self.assertIn('infrastructure_scheduled_http_not_configured', blocker_codes(plan))
        return turn

    def test_the_blocked_answer_names_the_item_quotes_the_words_and_gives_the_sentence_that_removes_it(self):
        turn = self.blocked_start()
        self.assertIn('בלי משימות מתוזמנות ' + PARAGRAPH, turn.reply)
        self.assertIn('משימות מתוזמנות נכנסו לתוכנית בגלל המילה "תזכורת" בבקשה שלכם', turn.reply)
        self.assertIn('כתבו כאן "תבנה בלי", או "בלי משימות מתוזמנות"', turn.reply)
        self.assertNotIn('כתבו לי כאן מה לשנות בבקשה', turn.reply)      # the sentence that sent the owner looking for words that work

    def test_every_sentence_the_owner_wrote_removes_it_and_the_build_can_start(self):
        for text in ('בלי משימות מתוזמנות', 'לא צריך משימות מתוזמנות', 'אין צורך במשימות מתוזמנות', 'ללא משימות מתוזמנות', 'תבנה בלי',
                     'תעדכן את הבקשה בלי', 'תבנה בלי ותעדכן', 'לא צריך', 'בלי תזכורות',
                     # review of #946, S3: the button's own label, the definite forms, the other verbs, and the very word the answer quotes
                     'לא ביקשתי את זה', 'בלי המשימות המתוזמנות', 'לא ביקשתי משימות מתוזמנות', 'אני לא צריך משימות מתוזמנות',
                     'לא רוצה משימות מתוזמנות', 'תוריד משימות מתוזמנות', 'תסיר את המשימות המתוזמנות', 'בלי תזכורת', 'בלי התזכורת'):
            with self.subTest(text=text):
                self.setUp()
                self.blocked_start()
                request = self.h.repo.latest('prj_1').brief.prompt
                turn = self.say(text)
                self.assertEqual(self.dismissed(), ['scheduled_http'])
                self.assertEqual(self.h.repo.latest('prj_1').brief.prompt, request)      # the sentence never became a line of the request
                self.assertIn('הסרתי מהתוכנית: משימות מתוזמנות', turn.reply)
                self.assertNotIn(PARAGRAPH, turn.reply)                                    # nothing blocks any more, and nothing is said to
                self.assertIn('approve_spec', [a['type'] for a in turn.actions])
                after = self.plan()
                self.assertNotIn('scheduled_http', [i['kind'] for i in after['infrastructure']])
                self.assertTrue(after['can_build'], after['blockers'])

    def test_when_it_has_a_price_and_is_only_not_ready_on_our_side_the_sentence_still_removes_it(self):
        """The plan screen's own line, "חלק מהאפליקציה עוד לא מוכן: משימות מתוזמנות", is the readiness blocker. Here the quote also has no price
        for it, so both blockers come; where it has a price only the readiness one does. The real admission, with the no-price blocker taken
        out of what it returns; nothing else is replaced."""
        real = investor_app._plan_admission

        def priced(*args, **kw):
            preview, qa, policy = real(*args, **kw)
            preview['blockers'] = [b for b in preview['blockers'] if b['code'] != 'cost_quote_unknown']
            return preview, qa, policy
        self.blocked_start()
        with patch.object(investor_app, '_plan_admission', priced):
            turn = self.say('תבנה בלי')
        self.assertEqual(self.dismissed(), ['scheduled_http'])
        self.assertIn('הסרתי מהתוכנית: משימות מתוזמנות', turn.reply)

    def test_the_chat_and_the_button_write_the_same_record_and_share_the_way_back(self):
        self.blocked_start()
        self.say('בלי משימות מתוזמנות')
        by_chat = self.h.repo.latest('prj_1').brief.hints['dismissed']
        self.setUp()
        self.blocked_start()
        view = self.h.dismiss('scheduled_http')
        self.assertEqual(self.h.repo.latest('prj_1').brief.hints['dismissed'], by_chat)
        self.assertEqual(view['dismissed_capabilities'], [{'key': 'scheduled_http', 'name': 'משימות מתוזמנות'}])
        turn = self.say('תחזיר את משימות מתוזמנות')                    # removed by the button, brought back in the chat
        self.assertEqual(self.dismissed(), [])
        self.assertIn('החזרתי לתוכנית: משימות מתוזמנות', turn.reply)
        self.assertIn(PARAGRAPH, turn.reply)                           # it blocks again, and the answer says so
        self.assertFalse(self.plan()['can_build'])

    def test_the_removal_holds_on_a_later_edit_of_the_request(self):
        self.blocked_start()
        self.say('בלי משימות מתוזמנות')
        self.say('שנו את הצבע לירוק')
        self.assertEqual(self.dismissed(), ['scheduled_http'])
        self.assertTrue(self.plan()['can_build'])

    def test_a_real_request_for_scheduling_is_blocked_and_named_not_dropped(self):
        """S1: on the first fix these two were approvable, with nothing said about the scheduling that would not exist."""
        for text in (INVENTORY, SOCIAL):
            with self.subTest(text=text):
                self.setUp()
                turn = self.start(text)
                plan = self.plan()
                self.assertFalse(plan['can_build'])
                self.assertIn('scheduled_http', [i['kind'] for i in plan['infrastructure']])
                self.assertIn('בלי משימות מתוזמנות ' + PARAGRAPH, turn.reply)

    def test_the_quoted_words_remove_it_when_they_are_its_only_cause(self):
        """S3: the answer quoted "דוח שבועי", the customer wrote "בלי דוח שבועי" and was told nothing had changed."""
        turn = self.start(ONE_PHRASE)
        self.assertIn('בגלל המילים "דוח שבועי" בבקשה שלכם', turn.reply)
        turn = self.say('בלי דוח שבועי')
        self.assertEqual(self.dismissed(), ['scheduled_http'])
        self.assertIn('הסרתי מהתוכנית: משימות מתוזמנות', turn.reply)
        self.assertTrue(self.plan()['can_build'])

    def test_one_cause_named_while_another_asks_for_it_too_removes_nothing_and_says_which(self):
        """S2: "בלי תזכורות" took the weekly report the customer asked for with it, without a word."""
        turn = self.start(TWO_CAUSES)
        self.assertIn('בגלל המילים "דוח שבועי", "תזכורות" בבקשה שלכם', turn.reply)
        for text, other in (('בלי תזכורות', 'דוח שבועי'), ('בלי דוח שבועי', 'תזכורות')):
            turn = self.say(text)
            self.assertEqual(self.dismissed(), [], text)
            self.assertIn(f'לא הסרתי כלום: משימות מתוזמנות נמצאות בתוכנית גם בגלל "{other}" בבקשה שלכם', turn.reply)
            self.assertIn('כתבו "בלי משימות מתוזמנות"', turn.reply)
            self.assertFalse(self.plan()['can_build'])
        self.say('בלי משימות מתוזמנות')                              # its own name takes all of it, as the answer said
        self.assertEqual(self.dismissed(), ['scheduled_http'])
        self.assertTrue(self.plan()['can_build'])

    def test_every_row_the_wide_rule_dropped_is_blocked_and_named_in_the_chat(self):
        for text in DROPPED_BY_THE_WIDE_RULE:
            with self.subTest(text=text):
                if text.startswith('משחק'):
                    continue                                          # a game is refused in this account's chat: TheOwnersGame runs this row
                self.setUp()
                turn = self.start(text)
                plan = self.plan()
                self.assertFalse(plan['can_build'])
                self.assertIn('scheduled_http', [i['kind'] for i in plan['infrastructure']])
                self.assertIn('משימות מתוזמנות', turn.reply)
                self.assertIn(PARAGRAPH, turn.reply)

    def test_naming_one_word_does_not_take_the_item_the_customer_wrote_by_its_name(self):
        self.start('מערכת לניהול משרד: רשימת עובדים, תזכורת יומית לעובדים, משימות מתוזמנות, חסימה של משתמשים.')
        turn = self.say('בלי תזכורות')
        self.assertEqual(self.dismissed(), [])
        self.assertIn('גם בגלל "משימות מתוזמנות"', turn.reply)

    def test_a_word_that_is_not_in_the_request_is_not_called_one_of_its_causes(self):
        self.start(ONE_PHRASE)
        turn = self.say('בלי תזכורות')
        self.assertEqual(self.dismissed(), [])
        self.assertIn('לא הסרתי כלום: משימות מתוזמנות נמצאות בתוכנית בגלל "דוח שבועי" בבקשה שלכם', turn.reply)

    def test_a_request_of_several_lines_is_quoted_and_one_cause_does_not_take_the_other(self):
        turn = self.start(MULTI_LINE)
        self.assertFalse(self.plan()['can_build'])
        self.assertIn('משימות מתוזמנות נכנסו לתוכנית בגלל המילים "תזמון", "תזכורת" בבקשה שלכם', turn.reply)
        turn = self.say('בלי תזכורות')
        self.assertEqual(self.dismissed(), [])
        self.assertIn('גם בגלל "תזמון"', turn.reply)

    def test_naming_scheduled_work_when_none_is_in_the_plan_says_there_is_nothing_to_remove(self):
        self.start(WEB_HE)
        self.say('בלי לובי')
        for text, lang, said in (('I did not ask for scheduled jobs', 'en', 'There is nothing to remove right now'),
                                 ('בלי משימות מתוזמנות', 'he', 'אין כרגע מה להסיר')):
            turn = self.say(text, lang)
            self.assertIn(said, turn.reply, text)
            self.assertEqual(self.dismissed(), ['game.matchmaking'])

    def test_on_a_built_product_removing_what_is_not_in_the_plan_is_a_change_to_the_product(self):
        """Round 4, S1: the hotel dismissed the false matchmaking item, built, and later wants the lobby section gone. As on main: modify."""
        for text, lang in (('תוריד את הלובי', 'he'), ('remove the lobby', 'en'), ('תוריד את האונליין', 'he')):
            with self.subTest(text=text):
                self.setUp()
                self.start(WEB_HE)
                self.say('בלי לובי')
                self.h.enter_context(patch.object(investor_app, '_project_context', return_value=lambda pid: {'latest_version_id': 'ver_1'}))
                turn = self.say(text, lang)
                self.assertEqual(turn.intent, 'modify')
                self.assertIn('confirm_modification', [a['type'] for a in turn.actions])
                self.assertNotIn('אין כרגע מה להסיר', turn.reply)
                self.assertNotIn('nothing to remove', turn.reply)
        turn = self.say('בלי משימות מתוזמנות')                       # built, and scheduled work is not in the plan: not this reader's answer
        self.assertNotIn('אין כרגע מה להסיר', turn.reply)

    def test_a_capability_named_when_it_is_not_in_the_plan_is_not_answered_by_this_reader(self):
        self.start(WEB_HE)
        self.say('בלי לובי')
        turn = self.say('תוריד את הלובי')                            # not built, nothing blocked: only scheduled work gets "nothing to remove"
        self.assertNotIn('אין כרגע מה להסיר', turn.reply)

    def test_naming_what_is_not_there_while_something_blocks_does_not_say_nothing_is_blocked(self):
        self.blocked_start()
        turn = self.say('בלי לובי')
        self.assertNotIn('שום דבר בתוכנית לא חסום', turn.reply)
        self.assertEqual(self.dismissed(), [])
        self.setUp()
        self.start(BOTH)                                              # multiplayer blocks; scheduled work is not in the plan
        self.assertFalse(self.plan()['can_build'])
        turn = self.say('בלי משימות מתוזמנות')
        self.assertNotIn('שום דבר בתוכנית לא חסום', turn.reply)

    def test_the_english_label_of_the_button_removes_it(self):
        for text in ('I did not ask for this', "I didn't ask for this", 'I did not ask for it', 'I did not ask for scheduled jobs'):
            with self.subTest(text=text):
                self.setUp()
                self.blocked_start()
                self.say(text, 'en')
                self.assertEqual(self.dismissed(), ['scheduled_http'])

    def test_a_bare_refusal_with_no_name_is_not_read_as_a_removal(self):
        self.blocked_start()
        for text in ('לא רוצה', 'לא ביקשתי', 'תוריד'):
            self.assertFalse(CR.WHOLE.fullmatch(text) or CR.NOT_ASKED.fullmatch(text), text)

    def test_sending_out_goes_while_it_blocks_by_the_name_the_chat_itself_gave_it(self):
        self.start(WEB_HE + ' הרשמה לניוזלטר שבועי.')
        self.say('בלי לובי')
        self.assertIn('infrastructure_outbound_not_configured', blocker_codes(self.plan()))
        turn = self.say('בלי שליחה החוצה (מייל / הודעות)')
        self.assertIn('outbound', self.dismissed())
        self.assertIn('הסרתי מהתוכנית: שליחה החוצה', turn.reply)
        self.assertTrue(self.plan()['can_build'])


class TheOwnersGame(Chat):
    """The brief of the kind the owner wrote, as his account, with games on as they are for him."""
    account = _FOUNDER_DEFAULT

    def setUp(self):
        env = patch.dict(os.environ, {'OMNI_OUTPUT_GAME': 'owner'})
        env.start()
        self.addCleanup(env.stop)
        super().setUp()

    def test_a_game_with_the_word_timing_gets_the_item_named_and_quoted(self):
        for text in GAME_TIMING + (FIGHTING_GAME,):
            with self.subTest(text=text):
                self.setUp()
                turn = self.start(text + ('' if 'שחקן יחיד' in text else '. שחקן יחיד.'))
                plan = self.plan()
                self.assertFalse(plan['can_build'])
                self.assertIn('scheduled_http', [i['kind'] for i in plan['infrastructure']])
                self.assertIn('בלי משימות מתוזמנות ' + PARAGRAPH, turn.reply)
                self.assertIn('משימות מתוזמנות נכנסו לתוכנית בגלל המילה "תזמון" בבקשה שלכם', turn.reply)

    def test_one_sentence_or_the_button_releases_the_game_and_the_way_back_works(self):
        for text in ('בלי תזמון', 'בלי משימות מתוזמנות', 'לא ביקשתי את זה', 'תבנה בלי', None):                 # None: the plan-screen button
            with self.subTest(text=text):
                self.setUp()
                self.start(FIGHTING_GAME)
                self.assertFalse(self.plan()['can_build'])
                if text is None:
                    self.h.dismiss('scheduled_http')
                else:
                    turn = self.say(text)
                    self.assertIn('הסרתי מהתוכנית: משימות מתוזמנות', turn.reply)
                    self.assertNotIn(PARAGRAPH, turn.reply)
                self.assertEqual(self.dismissed(), ['scheduled_http'])                                         # the record is kept
                plan = self.plan()
                self.assertTrue(plan['can_build'], plan['blockers'])
                self.assertEqual([i['kind'] for i in plan['infrastructure']], ['database'])
                self.say('תחזיר את משימות מתוזמנות')
                self.assertEqual(self.dismissed(), [])
                self.assertFalse(self.plan()['can_build'])

    def test_a_game_that_also_asks_for_a_weekly_report_is_blocked_and_named(self):
        """Row 4 of the second review, and the games of the third: the second request in the brief is never dropped."""
        for text in (DROPPED_BY_THE_WIDE_RULE[3], 'משחק קרב, תזמון מושלם, שליחת דוח כל שבוע. שחקן יחיד.',
                     'משחק טריוויה יומי עם תזמון אוטומטי. שחקן יחיד.'):
            with self.subTest(text=text):
                self.setUp()
                turn = self.start(text)
                plan = self.plan()
                self.assertFalse(plan['can_build'])
                self.assertIn('scheduled_http', [i['kind'] for i in plan['infrastructure']])
                self.assertIn('משימות מתוזמנות', turn.reply)
                self.assertIn(PARAGRAPH, turn.reply)


class ThePair(Chat):
    """E: multiplayer and its lobby, both asked for by the request's own words, both without a price."""

    def blocked_start(self):
        turn = self.start(BOTH)
        self.assertIn('בלי שידוך שחקנים, משחק מרובה משתתפים ' + PARAGRAPH, turn.reply)
        return turn

    def test_build_without_it_removes_both_and_the_answer_names_nothing_that_blocks(self):
        for text in ('תבנה בלי', 'תבנה בלי ותעדכן', 'תעדכן את הבקשה בלי'):
            with self.subTest(text=text):
                self.setUp()
                self.blocked_start()
                turn = self.say(text)
                self.assertEqual(set(self.dismissed()), GAME)
                self.assertIn('הסרתי מהתוכנית: שידוך שחקנים, משחק מרובה משתתפים', turn.reply)
                self.assertNotIn(PARAGRAPH, turn.reply)
                self.assertIn('approve_spec', [a['type'] for a in turn.actions])
                after = self.plan()
                self.assertFalse(GAME & set(capability_keys(after)))
                self.assertTrue(after['can_build'], after['blockers'])

    def test_naming_one_of_the_pair_says_exactly_what_still_blocks_and_promises_no_approval(self):
        self.blocked_start()
        turn = self.say('בלי לובי')
        self.assertEqual(self.dismissed(), ['game.matchmaking'])
        self.assertIn('התוכנית עדיין חסומה בגלל משחק מרובה משתתפים', turn.reply)
        self.assertNotIn('לאשר את התוכנית שוב', turn.reply)
        self.assertIn('בלי משחק מרובה משתתפים ' + PARAGRAPH, turn.reply)      # only what still blocks: the lobby is not named again
        self.assertNotIn('בלי שידוך שחקנים', turn.reply.split('\n\n', 1)[1])

    def test_naming_multiplayer_takes_its_lobby_with_it(self):
        self.blocked_start()
        turn = self.say('בלי מרובה משתתפים')
        self.assertEqual(set(self.dismissed()), GAME)
        self.assertNotIn(PARAGRAPH, turn.reply)
        self.assertTrue(self.plan()['can_build'])

    def test_the_way_back_the_answer_gives_brings_back_both(self):
        """S4: "תחזיר את שידוך שחקנים" left multiplayer removed in the record while it was back in the plan and blocking."""
        self.blocked_start()
        turn = self.say('תבנה בלי')
        self.assertIn('כתבו "תחזיר את שידוך שחקנים"', turn.reply)
        turn = self.say('תחזיר את שידוך שחקנים')
        self.assertEqual(self.dismissed(), [])
        self.assertIn('החזרתי לתוכנית: שידוך שחקנים, משחק מרובה משתתפים', turn.reply)
        self.assertEqual(GAME & set(capability_keys(self.plan())), GAME)
        self.say('בלי מרובה משתתפים')                                 # and it can be taken out again
        self.assertEqual(set(self.dismissed()), GAME)
        self.assertTrue(self.plan()['can_build'])

    def test_a_removed_key_that_is_in_the_plan_can_still_be_removed(self):
        """S4, the state the button's way back can leave: multiplayer in the record, and in the plan because the lobby needs it."""
        self.blocked_start()
        row = self.h.repo.latest('prj_1')
        self.h.repo.save(project_id='prj_1', account_id=self.account, brief=CD.with_dismissed(row.brief, ['game.multiplayer']),
                         expected_revision=row.revision)
        self.assertEqual(GAME & set(capability_keys(self.plan())), GAME)
        self.say('בלי מרובה משתתפים')
        self.assertEqual(set(self.dismissed()), GAME)
        self.assertTrue(self.plan()['can_build'])

    def test_a_dependency_nobody_asked_for_is_never_written_into_the_record(self):
        self.start(WEB_HE)                     # the lobby word alone: multiplayer is in the plan only because the lobby needs it
        self.say('תבנה בלי')
        self.assertEqual(self.dismissed(), ['game.matchmaking'])


class ThePlanScreen(Chat):
    """D: the bodies of the real routes the plan screen draws from."""

    def test_the_rows_that_block_are_marked_and_a_row_that_works_is_not(self):
        self.start(REMINDER_APP + ' הרשמה לניוזלטר שבועי.')
        rows = {i['kind']: i for i in self.plan()['infrastructure']}
        self.assertTrue(rows['scheduled_http']['can_dismiss'])
        self.assertEqual(rows['scheduled_http']['name'], 'משימות מתוזמנות')
        self.assertIn('infrastructure_outbound_not_configured', blocker_codes(self.plan()))
        self.assertEqual(sorted(k for k, i in rows.items() if i['can_dismiss']), ['outbound', 'scheduled_http'])      # both block
        self.assertFalse(rows['database']['can_dismiss'])      # it works: no button

    def test_the_button_removes_it_brings_it_back_and_refuses_what_must_stay(self):
        self.start(REMINDER_APP)
        self.plan()
        after = self.h.dismiss('scheduled_http')
        self.assertEqual(after['dismissal'], {'action': 'dismiss', 'key': 'scheduled_http', 'name': 'משימות מתוזמנות'})
        self.assertNotIn('scheduled_http', [i['kind'] for i in after['infrastructure']])
        self.assertFalse([c for c in blocker_codes(after) if c.startswith('infrastructure_') or c == 'cost_quote_unknown'])
        self.assertEqual(self.h.plan()['dismissed_capabilities'], [{'key': 'scheduled_http', 'name': 'משימות מתוזמנות'}])
        back = self.h.dismiss('scheduled_http', 'restore')
        self.assertIn('infrastructure_scheduled_http_not_configured', blocker_codes(back))
        for kind in ('database', 'outbound'):
            with self.assertRaises(HTTPException) as refused:
                self.h.dismiss(kind)
            self.assertEqual((refused.exception.status_code, refused.exception.detail['error']), (409, 'capability_not_dismissible'), kind)

    def test_the_planner_is_given_capabilities_only_and_the_architect_the_kinds(self):
        self.start(REMINDER_APP)
        brief = CD.with_dismissed(self.h.repo.latest('prj_1').brief, ['scheduled_http', 'game.matchmaking'])
        prompt = d.build_prompt(brief)[0]
        self.assertEqual(CD.infrastructure_from_prompt(prompt), ['scheduled_http'])
        self.assertEqual([x['key'] for x in CD.read_from_prompt(prompt)], ['game.matchmaking'])
        self.assertNotIn('scheduled_http', kinds(prompt))
        # a line the customer typed is never the record
        typed = REMINDER_APP + '\n' + CD.DISMISSED_PREFIX + '["scheduled_http"]'
        self.assertEqual(CD.infrastructure_from_prompt(typed), [])
        self.assertIn('scheduled_http', kinds(typed))

    def test_a_kind_that_is_not_in_the_plan_is_refused(self):
        self.start(WEB_HE)
        self.plan()
        with self.assertRaises(HTTPException) as refused:
            self.h.dismiss('scheduled_http')
        self.assertEqual(refused.exception.detail['error'], 'capability_not_in_plan')


if __name__ == '__main__':
    unittest.main()
