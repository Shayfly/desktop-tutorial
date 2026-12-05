"""A big spec survives the whole hand-off (the owner, 2026-11-29: "אני צריך מודל שיודע לקחת גם מפרט גדול ... ואפילו
פרוייקטים יותר גדולים ולדעת איך להעביר את זה הלאה").

The yoga-studio brief (9 numbered sections; a reconstruction of the owner's message of 2026-11-29, as
tests/test_long_brief_gets_a_real_answer.py on #608 records), the same brief twice as long, and a brief of the
conversation's whole message limit go: customer message -> the model's input -> the stored brief -> the build prompt
(discovery.build_prompt, what the plan and build routes hand the build engine). Each section's key requirement must be
in the model's input and in the build prompt, whole. Real supervisor, interpreter, Venice gateway, worker selection
and build_prompt; only Venice's HTTP is a fake.
"""
import json
import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

from omni_prod import conversation_rehearsal as R
from omni_prod import discovery as d
from omni_prod.intake import conversation_agent as agent
from omni_prod.intake import reservation_worker as W
from omni_prod.intake.interpreter import MAX_MESSAGE_CHARS, ModelInterpreter
from omni_prod.providers import venice_gateway as V

sys.path.insert(0, os.path.dirname(__file__))
from test_conversation_agent_sonnet import KEY, Venice, models, TheRehearsalMeasuresTheAgent   # noqa: E402

BRIEF = """אני רוצה אתר ואפליקציית הזמנות לסטודיו ליוגה בשם "נשימה". הכול בעברית מימין לשמאל, עם מתג לאנגלית.

1. דף בית: תמונה גדולה, שורה אחת על הסטודיו, שעות פעילות, כתובת, טלפון 050-1234567, וכפתור "להזמנת שיעור ניסיון".

2. לוח שיעורים שבועי: טבלה של ימות השבוע עם שעה, סוג שיעור (ויניאסה, האטה, יוגה לנשים בהריון, פילאטיס מזרן, מדיטציה), מדריכה, רמה ומספר המקומות הפנויים. אפשר לסנן לפי יום, סוג שיעור, מדריכה ורמה.

3. כללי הזמנה: נרשמים עם שם וטלפון. כשהשיעור מלא, נכנסים לרשימת המתנה. אי אפשר להירשם פחות משעה לפני תחילת השיעור. אותו טלפון לא יכול להירשם פעמיים לאותו שיעור. שיעור לנשים בהריון דורש אישור רופא, ולכן ההרשמה אליו מסומנת "ממתינה לאישור".

4. עמוד מדריכות: תמונה, סיפור קצר והתמחות לכל מדריכה. מכל מדריכה יש קישור ישיר ללוח השיעורים כשהוא כבר מסונן לפי המדריכה.

5. מחירים: כרטיסייה של 10 כניסות, מנוי חודשי ללא הגבלה ושיעור ניסיון חינם. מחשבון חיסכון שמראה כמה חוסכים במנוי לעומת שיעורים בודדים לפי מספר השיעורים בחודש. אין תשלום באתר: כפתור וואטסאפ לסטודיו בלבד.

6. "האזור שלי": כניסה עם טלפון וקוד שנשלח אליו. רואים את ההרשמות שלי, מבטלים עד 4 שעות לפני השיעור, וכשמתפנה מקום הראשונה ברשימת ההמתנה מקבלת אותו אוטומטית.

7. ממשק ניהול לבעלת הסטודיו עם סיסמה: הוספה, עריכה ומחיקה של שיעורים ומדריכות, רשימת הנרשמות לכל שיעור, ייצוא CSV, ולוח תפוסה שמראה לכל שיעור כמה מקומות נתפסו.

8. צור קשר: טופס עם שם, טלפון והודעה, מפה וכפתור וואטסאפ.

9. כללי: מותאם לטלפון, נגיש (ניגודיות, ניווט במקלדת, תוויות לשדות), צבעים ירוק מרווה ושמנת, וכל הנתונים נשמרים ולא נעלמים ברענון.

הערות לסיום: הסטודיו קטן ואישי, עם עד 12 מקומות בשיעור, ולכן חשוב לי שאפשר לראות מיד אם נשאר מקום. את התמונות אני אשלח בהמשך. הטון של האתר רגוע ומזמין ולא מכירתי: בלי חלונות קופצים ובלי סרטונים שמתחילים לבד. אם אפשר, שמחה לראות איך זה נראה לפני שמתחילים לבנות, ושנעבור יחד על כל מה שהבנת. עוד דבר: בלוח השיעורים כל שיעור מציג בבירור את המדריכה, את הרמה ואת מספר המקומות שנשארו, ושיעור מלא נראה אחרת משיעור פנוי כדי שאף אחת לא תתבלבל. בעמוד המחירים אני רוצה שהמחשבון יתעדכן מיד כשמזיזים את מספר השיעורים בחודש, בלי כפתור חישוב. את ההודעות בוואטסאפ אני עונה בעצמי, ולכן הכפתור פותח שיחה עם מספר הסטודיו בלבד. בממשק הניהול חשוב לי לראות במבט אחד את השיעורים של היום ואת מי שממתינה ברשימת ההמתנה."""
SECOND_HALF = "\n\nפירוט נוסף:\n" + "\n".join(
    f"{i}. " + line.split(". ", 1)[1] + " בנוסף, כל הודעה ללקוחה בעברית פשוטה וחמה, ובכל מסך כפתור חזרה ברור."
    for i, line in enumerate((l for l in BRIEF.split("\n\n") if l[:1].isdigit()), 1))
DOUBLE = BRIEF + SECOND_HALF
END_MARK = 'סוף המפרט: המילה האחרונה היא "סגול-שקיעה-4417".'


def _full():
    """A brief of exactly the message limit: the nine sections, then numbered detail lines, the end mark last."""
    parts, i = [DOUBLE], 1
    while len('\n'.join(parts)) < MAX_MESSAGE_CHARS:
        parts.append(f'פרט {i}: בשיעור מספר {i} המדריכה מציגה את הרמה ואת מספר המקומות שנותרו.')
        i += 1
    return '\n'.join(parts)[:MAX_MESSAGE_CHARS - len(END_MARK) - 1] + '\n' + END_MARK


FULL = _full()
# the key requirements of the yoga brief, as the customer wrote them (each is a rule a build must keep)
KEYS = {'waitlist': 'רשימת המתנה', 'cancel 4 hours': 'מבטלים עד 4 שעות לפני השיעור',
        'no doctor approval, no booking': 'דורש אישור רופא, ולכן ההרשמה אליו מסומנת "ממתינה לאישור"',
        'CSV export': 'ייצוא CSV', 'savings calculator': 'מחשבון חיסכון',
        'Hebrew/English toggle': 'מתג לאנגלית', 'admin password': 'ממשק ניהול לבעלת הסטודיו עם סיסמה'}


class Said(Venice):
    def __call__(self, method, url, headers, body, timeout):
        if method == 'GET':
            return 200, self.listed
        self.calls.append((method, body))
        # a studio site WITH a booking app: the model's family is now stored and read (2026-12-05), so it is the one a
        # model gives this request (the rules say web_app too); 'website' added the website-only name line to the brief
        env = {'language': 'he', 'product_family': 'web_app', 'proposals': [], 'requirements': [],
               'reply': 'הבנתי את כל המפרט. נעבור עליו יחד.'}
        return 200, {'choices': [{'message': {'content': json.dumps(env, ensure_ascii=False)}, 'finish_reason': 'stop'}],
                     'usage': {'prompt_tokens': 9000, 'completion_tokens': 100}, 'cost': {'usd': '0.0300'}}


def converse(brief):
    venice = Said(models('claude-sonnet-5-5', 'openai-gpt-6-luna'))
    q = R.agent_quote(TheRehearsalMeasuresTheAgent.PROD)
    real = V.VeniceIntakeGateway
    with mock.patch.dict(os.environ, {**KEY, 'OMNI_INTAKE_AGENT': '1'}), \
            mock.patch.object(V, 'VeniceIntakeGateway', lambda qq, **kw: real(qq, env=KEY, transport=venice, **kw)):
        gateway = W.build_gateway(Decimal('0.15'), tuple(q['allowed_models']), quote=q)
        sup = R._Supervisor(ModelInterpreter(gateway))
        sup.turn(project_id='yoga', account_id='a', message=brief, lang='he')
    return sup, venice


class ABigSpecSurvivesTheHandoff(unittest.TestCase):
    def test_the_fixtures_are_the_size_they_claim(self):
        self.assertGreater(len(BRIEF), 1800)
        self.assertGreater(len(DOUBLE), 2 * len(BRIEF) - 400)
        self.assertEqual(len(FULL), MAX_MESSAGE_CHARS)
        self.assertGreaterEqual(MAX_MESSAGE_CHARS, 20000)
        self.assertTrue(FULL.endswith(END_MARK))

    def test_every_section_reaches_the_model_the_brief_and_the_build_prompt_whole(self):
        for name, brief in (('owner', BRIEF), ('double', DOUBLE), ('limit', FULL)):
            with self.subTest(brief=name):
                sup, venice = converse(brief)
                posts = [b for m, b in venice.calls if m == 'POST']
                self.assertEqual(len(posts), 1)
                sent = '\n'.join(str(m['content']) for m in posts[0]['messages'])
                row = sup.briefs.latest('yoga')
                self.assertIsNotNone(row)
                self.assertEqual(row.brief.prompt, brief.strip())            # the stored brief is the customer's text
                prompt, cut = d.build_prompt(row.brief)                       # what the plan and build routes hand over
                self.assertIsNone(cut, cut)
                self.assertIn(brief.strip(), prompt)
                for label, words in KEYS.items():
                    self.assertIn(words, brief, label)
                    self.assertIn(words, prompt, f'{name}: {label} is not in the build prompt')
                # the model's input carries the whole message, to its last line
                self.assertIn(brief.strip().splitlines()[-1], sent, name)
                self.assertIn(KEYS['waitlist'], sent)

    def test_the_end_of_a_message_at_the_limit_is_not_cut_anywhere(self):
        sup, venice = converse(FULL)
        row = sup.briefs.latest('yoga')
        self.assertTrue(row.brief.prompt.endswith(END_MARK))
        prompt, cut = d.build_prompt(row.brief)
        self.assertIn(END_MARK, prompt)
        self.assertIn(END_MARK, '\n'.join(str(m['content']) for m in [b for _, b in venice.calls][0]['messages']))

    def test_the_store_keeps_a_message_as_long_as_the_conversation_accepts(self):
        from omni_prod.conversation import store as S
        self.assertEqual(S.MESSAGE_CONTENT_MAX, MAX_MESSAGE_CHARS)
        st = S.MemoryConversationStore()
        row = st.add_message(project_id='p', account_id='a', role='customer', content=FULL)
        self.assertEqual(row['content'], FULL)

    def test_a_later_turn_still_sees_the_rules_of_the_brief(self):
        # the goal in a later turn's context was the first 600 characters: the 4-hour cancel rule (character 1,047) was gone
        from omni_prod.intake.interpreter import contextual_user
        sup, _ = converse(BRIEF)
        row = sup.briefs.latest('yoga')
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            user = contextual_user('כן, בסדר', row.brief)
        self.assertIn(KEYS['cancel 4 hours'], user)
        self.assertIn(KEYS['no doctor approval, no booking'].split(',')[0], user)

    def test_the_postgres_store_takes_what_its_column_takes_and_no_more(self):
        import re
        from pathlib import Path
        from omni_prod.conversation import store as S
        pg = Path(__file__).resolve().parent.parent / 'infra' / 'postgres'
        pat = re.compile(r'(?:content\s+TEXT NOT NULL|ADD CONSTRAINT intake_messages_content_check)\s+CHECK \(length\(content\) <= (\d+)\)')
        found = [(f.name, int(m.group(1))) for f in sorted(pg.glob('*.sql')) for m in [pat.search(f.read_text(encoding='utf-8'))] if m]
        self.assertGreaterEqual(len(found), 2, found)                  # 036 defines it, a later migration replaces it
        self.assertEqual(found[0][0], '036_intelligence_plane.sql')
        self.assertEqual(found[-1], ('053_intake_message_20000.sql', 20000))      # the NEWEST migration decides
        self.assertEqual(S.PostgresConversationStore.max_message_chars, found[-1][1])
        self.assertEqual(S.DB_CONTENT_MAX, found[-1][1])
        self.assertEqual(S.DB_CONTENT_MAX, MAX_MESSAGE_CHARS)

    def test_a_message_the_store_cannot_keep_is_refused_in_words_before_any_store_or_model(self):
        from omni_prod.conversation import store as S

        class AtTheColumn(S.MemoryConversationStore):
            max_message_chars = S.DB_CONTENT_MAX            # what the PostgreSQL column takes
        venice = Said(models('claude-sonnet-5-5', 'openai-gpt-6-luna'))
        q = R.agent_quote(TheRehearsalMeasuresTheAgent.PROD)
        real = V.VeniceIntakeGateway
        with mock.patch.dict(os.environ, {**KEY, 'OMNI_INTAKE_AGENT': '1'}), \
                mock.patch.object(V, 'VeniceIntakeGateway', lambda qq, **kw: real(qq, env=KEY, transport=venice, **kw)):
            gateway = W.build_gateway(Decimal('0.15'), tuple(q['allowed_models']), quote=q)
            sup = R._Supervisor(ModelInterpreter(gateway))
            sup.store = AtTheColumn()
            long = sup.turn(project_id='y', account_id='a', message=('א' * 20001), lang='he')
            self.assertEqual(long.intent, 'too_long')
            self.assertIn('ההודעה ארוכה מדי', long.reply)
            self.assertIn('20,001', long.reply)
            self.assertIn('20,000', long.reply)
            self.assertNotIn('מפרט', long.reply)                         # the platform word (tests/test_customer_words.py)
            self.assertEqual(sup.store.messages_for('y'), [])           # nothing stored
            self.assertEqual(venice.calls, [])                          # no model, no spend
            self.assertIsNone(sup.briefs.latest('y'))
            ok = sup.turn(project_id='y2', account_id='a', message=BRIEF[:2500], lang='he')   # under the limit: answered
            self.assertNotEqual(ok.intent, 'too_long')

    def test_a_store_never_cuts_a_message_it_is_given(self):
        # the Postgres store cut content to max_message_chars on insert, silently; a longer message now raises
        from omni_prod.conversation import store as S
        mem = S.MemoryConversationStore()
        with self.assertRaises(S.MessageTooLong):
            mem.add_message(project_id='p', account_id='a', role='assistant', content='א' * (S.MESSAGE_CONTENT_MAX + 1))
        self.assertEqual(mem.messages_for('p'), [])
        self.assertEqual(S._whole('א' * S.DB_CONTENT_MAX, S.DB_CONTENT_MAX), 'א' * S.DB_CONTENT_MAX)
        with self.assertRaises(S.MessageTooLong):
            S.PostgresConversationStore(pool=None).add_message(project_id='p', account_id='a', role='assistant',
                                                               content='א' * (S.DB_CONTENT_MAX + 1))

    def test_the_model_is_sonnet_and_the_quote_names_the_limit_message(self):
        _, venice = converse(DOUBLE)
        self.assertEqual(venice.sent_model, ['claude-sonnet-5-5'])
        self.assertEqual(agent.VENICE_MODELS[0], 'claude-sonnet-5-5')


if __name__ == '__main__':
    unittest.main()
