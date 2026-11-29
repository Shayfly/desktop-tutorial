"""A long, detailed brief gets a real model answer, and a failed answer is told as what it was (2026-11-29).

Production, prj_YM5jpbT, 2026-11-29 18:07Z: the owner pasted a 2,500-character yoga-studio brief. gemini-3-5-flash-lite
answered (output_tokens=2396 of 2400 paid) and the customer read "הסוכן לא הספיק לענות (העומס אצל ספק המודל)". The reservation
row says why: {"ok": false, "error": "VeniceOutputInvalid: Venice answer is JSON but not an object"}. The model wrote a
numbered checklist before the JSON; the parser took the first JSON value of the text (the number 1) as the whole answer.
At 18:08Z the retry showed the customer the model's checklist itself ("ONLY JSON? Yes. ... Generating JSON.{"): the worker
used any text that did not start with "{" as the reply.

Real VeniceIntakeGateway, real parse, real worker helpers, real supervisor; only Venice's HTTP is a fake.
"""
import json
import logging
import os
import sys
import unittest
from unittest import mock

from omni_prod import conversation_rehearsal as R
from omni_prod.conversation.supervisor import _TXT
from omni_prod.intake import reservation_worker as W
from omni_prod.intake.interpreter import MAX_OUTPUT_TOKENS, ModelInterpreter
from omni_prod.providers import venice_gateway as V

sys.path.insert(0, os.path.dirname(__file__))
from test_conversation_agent_sonnet import KEY, Venice, models, TheRehearsalMeasuresTheAgent   # noqa: E402
from test_conversation_rehearsal import Scripted                                             # noqa: E402

HE = _TXT['he']

# The acceptance fixture: the yoga-studio brief the owner pasted on 2026-11-29 (9 numbered sections). The text is written
# from the owner's description of it (the original message is not in the repository), with every rule the coordinator
# listed: it is a reconstruction of the same length and structure, not the owner's exact words.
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
BRIEF_DOUBLE = BRIEF + "\n\nפירוט נוסף:\n" + "\n".join(
    f"{i}. " + line.split(". ", 1)[1] + " בנוסף, כל הודעה ללקוחה בעברית פשוטה וחמה, ובכל מסך כפתור חזרה ברור."
    for i, line in enumerate((l for l in BRIEF.split("\n\n") if l[:1].isdigit()), 1))
SAID = 'הבנתי: סטודיו ליוגה עם לוח שיעורים והזמנת מקום. כמה מקומות יש בכל שיעור בדרך כלל?'
CHECKLIST = ('1. **Analyze the request:** the customer wants a yoga studio site and a booking app.\n'
             '2. **Check constraints:**\n    *   ONLY JSON? Yes.\n    *   No markdown outside JSON? Yes.\n'
             '    *   Quotes exact? Yes.\n    *   Semantic decisions use registered keys? Yes (`personal_data`).\n'
             '    *   `required_next` addressed first? Yes, the phone question.\n\nEverything is solid. Generating JSON.')
ENVELOPE = {'language': 'he', 'product_family': 'website',
            'proposals': [{'field': 'screens', 'value': 'דף בית, לוח שיעורים, הזמנה, מדריכות', 'confidence': 'high',
                           'evidence': 'לוח שיעורים שבועי'}],
            'requirements': ['הזמנת מקום בשיעור', 'ממשק לבעלת הסטודיו'], 'reply': SAID}


class Said(Venice):
    """Venice's HTTP, answering with a given text and finish_reason."""
    def __init__(self, listed, text, finish='stop', completion=2396):
        super().__init__(listed)
        self.text, self.finish, self.completion = text, finish, completion

    def __call__(self, method, url, headers, body, timeout):
        if method == 'GET':
            return 200, self.listed
        self.calls.append((method, body))
        return 200, {'choices': [{'message': {'content': self.text}, 'finish_reason': self.finish}],
                     'usage': {'prompt_tokens': 2768, 'completion_tokens': self.completion}, 'cost': {'usd': '0.0085'}}


def gateway(venice):
    q = R.agent_quote(TheRehearsalMeasuresTheAgent.PROD)
    real = V.VeniceIntakeGateway
    with mock.patch.dict(os.environ, KEY), \
            mock.patch.object(V, 'VeniceIntakeGateway', lambda qq, **kw: real(qq, env=KEY, transport=venice, **kw)):
        from decimal import Decimal
        return W.build_gateway(Decimal('0.05'), tuple(q['allowed_models']), quote=q)


def interpret(text, finish='stop'):
    venice = Said(models('gemini-3-5-flash-lite', 'claude-haiku-5-5'), text, finish)
    return ModelInterpreter(gateway(venice)).interpret(BRIEF), venice


class ALongBriefGetsTheModelsAnswer(unittest.TestCase):
    def test_the_fixtures_are_the_size_of_the_owners_brief_and_twice_it(self):
        self.assertGreater(len(BRIEF), 1800)
        self.assertGreater(len(BRIEF_DOUBLE), 2 * len(BRIEF) - 400)
        self.assertLessEqual(len(BRIEF_DOUBLE), 8000)        # the conversation's message limit

    def test_acceptance_both_briefs_get_a_parsed_hebrew_model_answer_inside_the_cost_cap(self):
        # the owner's condition: one long professional message gets a real answer; no raw text, no fallback
        import re
        from omni_prod.intake import budget as B
        from omni_prod.intake import conversation_agent as agent
        from omni_prod.intake.interpreter import SYSTEM, contextual_user
        for name, brief in (('owner', BRIEF), ('double', BRIEF_DOUBLE)):
            with self.subTest(brief=name):
                for text in (json.dumps(ENVELOPE, ensure_ascii=False), CHECKLIST + json.dumps(ENVELOPE, ensure_ascii=False)):
                    venice = Said(models('gemini-3-5-flash-lite', 'claude-haiku-5-5'), text)
                    out = ModelInterpreter(gateway(venice)).interpret(brief)
                    self.assertTrue(out.interpreter.startswith('model'), out.interpreter)
                    self.assertEqual(out.reply, SAID)
                    self.assertTrue(re.search('[\u05d0-\u05ea]', out.reply))
                    self.assertNotIn('JSON', out.reply)
                    self.assertFalse([n for n in out.dropped if 'unavailable' in n or 'malformed' in n], out.dropped)
                with mock.patch.dict(os.environ, {'OMNI_INTAKE_PROVIDER': 'venice'}):
                    q = B.quote(system=SYSTEM, user=contextual_user(brief), max_tokens=MAX_OUTPUT_TOKENS,
                                venice_profile=agent.venice_profile())
                self.assertLess(q.amount_usd, agent.MAX_COST_USD / 4)   # one turn holds under a quarter of the conversation's $0.15

    def test_a_checklist_before_the_json_is_not_the_answer(self):
        # the production failure: the text began with the number 1, which was read as the whole answer
        out, venice = interpret(CHECKLIST + json.dumps(ENVELOPE, ensure_ascii=False), 'stop')
        self.assertTrue(out.interpreter.startswith('model'), out.interpreter)
        self.assertEqual(out.reply, SAID)
        self.assertNotIn('Generating JSON', out.reply)
        self.assertEqual([p.field for p in out.proposals if p.origin == 'model'], ['screens'])

    def test_the_parser_alone(self):
        for text in ('1. a\n2. b\n' + json.dumps(ENVELOPE, ensure_ascii=False), '"x" ' + json.dumps(ENVELOPE),
                     '```json\n' + json.dumps(ENVELOPE) + '\n```'):
            with self.subTest(text=text[:12]):
                self.assertEqual(V.parse_json_object(text)['reply'], SAID)

    def test_an_object_that_is_only_a_fragment_of_leaked_text_is_not_an_answer(self):
        with self.assertRaises(V.VeniceOutputInvalid):
            V.parse_json_object('Analysis: the decision is {"key": "personal_data", "decision": "required"} and now {"language":')

    def test_the_output_budget_is_larger_than_the_one_that_was_filled(self):
        self.assertGreater(MAX_OUTPUT_TOKENS, 2400)
        out, venice = interpret(json.dumps(ENVELOPE, ensure_ascii=False))
        sent = [b for m, b in venice.calls if m == 'POST'][0]
        self.assertEqual(sent['max_tokens'], MAX_OUTPUT_TOKENS)


class AnAnswerThatCannotBeUsedIsToldAsWhatItWas(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '1'})
        p.start()
        self.addCleanup(p.stop)

    def customer_sees(self, note):
        class Failed(Scripted):
            def interpret(self, message, brief=None):
                out = super().interpret(message, brief)
                out.interpreter, out.reply = 'deterministic', ''
                out.dropped.append(note)
                return out
        sup = R._Supervisor(Failed())
        with self.assertLogs('omni_prod.conversation.supervisor', 'ERROR') as logs:
            text = sup.turn(project_id='r', account_id='a', message=BRIEF, lang='he').reply
        return text, '\n'.join(logs.output)

    def test_a_cut_answer_says_cut_and_is_not_provider_load(self):
        cut = V.VeniceOutputTruncated('cut', text='{"language":')
        text, log = self.customer_sees(f'model reply not available: {type(cut).__name__}: cut')
        self.assertTrue(text.startswith(HE['model_cut'][:20]), text)
        self.assertNotIn('העומס', text)
        self.assertIn('INTAKE_MODEL_FALLBACK', log)
        self.assertIn('kind=cut', log)

    def test_an_unreadable_answer_says_unreadable_and_is_not_provider_load(self):
        text, log = self.customer_sees('model reply not available: VeniceOutputInvalid: Venice answer is JSON but not an object')
        self.assertTrue(text.startswith(HE['model_garbled'][:20]), text)
        self.assertNotIn('העומס', text)
        self.assertIn('INTAKE_MODEL_FALLBACK', log)
        self.assertIn('kind=garbled', log)

    def test_only_no_answer_at_all_is_called_busy(self):
        text, log = self.customer_sees('model reply not available in time; cost settles on the reservation')
        self.assertTrue(text.startswith(HE['model_unavailable'][:20]), text)
        self.assertIn('INTAKE_MODEL_FALLBACK', log)
        self.assertIn('kind=unavailable', log)

    def test_a_truncated_call_through_the_real_gateway_is_named_cut(self):
        out, _ = interpret(CHECKLIST + '{"language":"he","proposals":[{"field":"scr', 'length')
        self.assertTrue(any('VeniceOutputTruncated' in n for n in out.dropped), out.dropped)


class RawModelTextNeverReachesTheCustomer(unittest.TestCase):
    def exc(self, text, finish='stop'):
        venice = Said(models('gemini-3-5-flash-lite', 'claude-haiku-5-5'), text, finish)
        with self.assertRaises(V.VeniceOutputInvalid) as caught:
            gateway(venice).complete_json(system='S', user='U', max_tokens=50, call_id='c1')
        return caught.exception

    def test_the_checklist_of_18_08_is_not_a_reply(self):
        text = CHECKLIST + '{\n  "language":'
        with self.assertLogs('omni_prod.intake.reservation_worker', 'ERROR') as logs:
            self.assertIsNone(W.raw_from_failed_output(self.exc(text, 'length'), 'irs_1'))
        self.assertIn('kind=cut_at_max_tokens', logs.output[0])

    def test_plain_text_without_json_is_not_a_reply(self):
        with self.assertLogs('omni_prod.intake.reservation_worker', 'ERROR'):
            self.assertIsNone(W.raw_from_failed_output(self.exc('שלום! לכמה מתאמנות יש מקום בכל שיעור?'), 'irs_2'))

    def test_a_reply_of_a_cut_envelope_is_kept_when_it_is_a_reply(self):
        cut = '{"language":"he","reply":"' + SAID + '","proposals":[{"field":"scr'
        self.assertEqual(W.raw_from_failed_output(self.exc(cut, 'length'), 'irs_3')['reply'], SAID)

    def test_reasoning_inside_the_reply_field_is_not_a_reply(self):
        leaked = ('{"reply":"ONLY JSON? Yes.\\n    *   No markdown outside JSON? Yes.\\n    *   Quotes exact? Yes.'
                  '\\n\\n    Everything is solid. Generating JSON.{\\n  \\"language\\":')
        with self.assertLogs('omni_prod.intake.reservation_worker', 'ERROR'):
            self.assertIsNone(W.raw_from_failed_output(self.exc(leaked, 'length'), 'irs_4'))


if __name__ == '__main__':
    unittest.main()
