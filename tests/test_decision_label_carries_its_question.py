"""A label that announces a question is followed by that question (production prj_7Z0MdTxNBwh32w, 2026-12-07 20:50-20:53 UTC).

What the rows show (Neon 148ai-db-v2, rows 3116-3131, read-only 2026-12-11/12): two assistant messages ended with
"יש החלטה אחת לפני שממשיכים:" and nothing after it (rows 3118 and 3124), both with access_scope recorded as asked.
Row 3124 had already asked it in the model's own words before the label ("... בלי סיסמה ... מה מתאים לכם?"); row 3118 had
not asked it at all: its one "?" was the phone question. The access question was asked in words in rows 3120, 3124, 3126
and 3128; the customer answered other things each time, and row 3130 then chose a default. So the default is not caused
by the dangling label. Row 3122 logged ASK_LABEL_WITHOUT_QUESTION (the error the owner saw in the Vercel runtime
errors) although that reply already asked its question: the request itself finished (its INTAKE_CONVERSATION_USAGE line
follows in the same request, 9m58d-...), so the customer got no server error there; the log line was a false alarm.

Root cause (omni_prod/conversation/supervisor.py, _label_carries_its_question): only the "one question" label was checked,
never the "one decision" label; it looked for the question in `turn.questions`, which a question put in words leaves
empty (its id is in `turn.asked_in_words`); and a question asked in the model's own words was not recognised (the
first version of this fix then asked row 3124's question twice, found by the review of #724).

Still open, not changed here: the block in `_requirements` that puts a question in words skips it on ANY "?" in the reply,
which is how row 3118 recorded access_scope as asked without asking it.

The rows below are the stored texts, read-only from Neon; their sha256 is checked so the fixture cannot drift from what
production stored. Row 3122 is stored AFTER the guard removed the label, so its input here is the stored text plus the
label (reconstructed, said so)."""
import hashlib
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation import supervisor as S
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import conversation_agent as A

HE = S._TXT['he']
ROW_3118 = ('מצוין, אז השם המלא יופיע באתר כפי שכתבתם: "כהן ושות\', עורכי דין – נדל"ן", ובו נבנה גם הלוגו הפשוט. אני מבין '
            'שהאתר בעברית מימין לשמאל, עם כפתור התקשרות צף בטלפון וטופס צור קשר עם הודעת תודה, ושלא כוללים התחברות, תשלום, '
            'וידאו או קול. מה שנשאר לי לדעת הוא מספר הטלפון של המשרד, כדי שכפתורי ההתקשרות יחייגו אליו ויופיע בעמוד צור '
            'קשר. מה המספר? יש משהו שביקשתם שאי אפשר לבנות כרגע. החיבור לתשלומים וסליקה עדיין לא זמין: מי שיבקר באתר לא '
            'יוכל להשתמש בזה. כתבו לי כאן אם תרצו שנבנה את האתר בלי זה בינתיים, ונוסיף את זה כשיהיה זמין. יש החלטה אחת '
            'לפני שממשיכים:')
SHA_3118 = '67df18b99654bcf2142cbeb01eeffe7860b8b28535d0ba267df5b7e7aeb6991f'
ROW_3122 = ('רק לוודא לפני שאני משנה: האם יישמרו פרטים אישיים של אנשים (שם, טלפון, מייל)? (קודם אמרתם "לא", ועכשיו נשמע '
            'ש"כן"). כן או לא? יש משהו שביקשתם שאי אפשר לבנות כרגע. החיבור לתשלומים וסליקה עדיין לא זמין: מי שיבקר באתר '
            'לא יוכל להשתמש בזה. כתבו לי כאן אם תרצו שנבנה את האתר בלי זה בינתיים, ונוסיף את זה כשיהיה זמין.')
SHA_3122 = 'f5987f30dd45cb05f786850aff17041d0203d8706420b656792052827ef33543'
ROW_3124 = ('הבנתי, נבנה בלי זה. נשאר רק דבר אחד שאני צריך מכם: מה קורה עם הפרטים שמשאירים בטופס צור קשר? אם האתר ישמור '
            'אותם בלי סיסמה, כל מי שיש לו את הקישור יוכל לראות אותם, ולכן זו החלטה שלכם. אפשר שרק אתם תקבלו את הקישור '
            'והאתר יהיה כלי פנימי, או שנוסיף כניסה עם סיסמה והמבקרים רק ימלאו טופס, או שלא נשמור פרטים אישיים בכלל. מה '
            'מתאים לכם? יש משהו שביקשתם שאי אפשר לבנות כרגע. החיבור לתשלומים וסליקה עדיין לא זמין: מי שיבקר באתר לא '
            'יוכל להשתמש בזה. כתבו לי כאן אם תרצו שנבנה את האתר בלי זה בינתיים, ונוסיף את זה כשיהיה זמין. יש החלטה אחת '
            'לפני שממשיכים:')
SHA_3124 = 'ed3a0abb619c75ccce7868b3d21d800635fd286e4892646801eae65cd72a36a3'


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def turn(reply, asked=(), questions=()):
    return SimpleNamespace(reply=reply, questions=list(questions), asked_in_words=list(asked))


class TheRowsAreTheProductionRows(unittest.TestCase):
    def test_fingerprints(self):
        self.assertEqual(sha(ROW_3118), SHA_3118)
        self.assertEqual(sha(ROW_3122), SHA_3122)
        self.assertEqual(sha(ROW_3124), SHA_3124)
        self.assertTrue(ROW_3118.endswith(HE['decide']))         # the dangling label, as stored
        self.assertTrue(ROW_3124.endswith(HE['decide']))


class TheDecisionLabelCarriesItsQuestion(unittest.TestCase):
    def test_row_3118_gets_the_access_question_it_recorded_as_asked(self):
        t = turn(ROW_3118, asked=['access_scope'])
        ConversationSupervisor._label_carries_its_question(t, 'he')
        access = d.BY_ID['access_scope'].text('he')
        self.assertTrue(t.reply.endswith(HE['decide'] + ' ' + access), t.reply[-200:])
        self.assertFalse(t.reply.rstrip().endswith(HE['decide']))

    def test_no_stored_reply_ends_with_any_label_in_any_language(self):
        for lang, T in S._TXT.items():
            for label in (T['ask_one'], T['decide']):
                t = turn('context. ' + label, asked=['personal_data'])
                ConversationSupervisor._label_carries_its_question(t, lang)
                self.assertFalse(t.reply.rstrip().endswith(label), (lang, t.reply))
                self.assertIn(d.BY_ID['personal_data'].text(lang), t.reply)

    def test_row_3122_already_asked_its_question_so_the_label_goes_without_an_error(self):
        before = ROW_3122 + ' ' + HE['ask_one']                  # reconstructed: the stored text plus the label it lost
        t = turn(before, asked=['personal_data'])
        with self.assertNoLogs(S.__name__, level='ERROR'):
            ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertEqual(t.reply, ROW_3122)                      # the question is asked once, not twice

    def test_row_3124_asked_it_in_the_models_words_so_only_the_label_goes(self):
        t = turn(ROW_3124, asked=['access_scope'])
        with self.assertNoLogs(S.__name__, level='ERROR'):
            ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertEqual(t.reply, ROW_3124[:-len(HE['decide'])].rstrip())   # asked once, in the model's words
        self.assertEqual(t.reply.count('סיסמה'), 2)                           # the stored two, none appended

    def test_row_3118_asked_only_the_phone_so_its_question_is_not_taken_as_access(self):
        self.assertFalse(A.reply_raises('access_scope', ROW_3118))
        self.assertTrue(A.reply_raises('access_scope', ROW_3124[:-len(HE['decide'])]))
        for lang in ('he', 'en', 'ar'):                                        # the catalogue question in every language
            self.assertTrue(A.reply_raises('access_scope', d.BY_ID['access_scope'].text(lang)), lang)

    def test_the_question_follows_in_the_language_of_the_reply(self):
        # a conversation in Russian is answered from the English table; its question is English, never Hebrew
        t = turn('Noted. ' + S._TXT['en']['decide'], asked=['access_scope'])
        ConversationSupervisor._label_carries_its_question(t, 'ru')
        self.assertTrue(t.reply.endswith(d.BY_ID['access_scope'].text('en')), t.reply)

    def test_the_first_question_asked_is_the_one_the_label_announces(self):
        t = turn('context. ' + HE['decide'], asked=['access_scope', 'personal_data'])
        ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertTrue(t.reply.endswith(d.BY_ID['access_scope'].text('he')), t.reply)
        self.assertNotIn(d.BY_ID['personal_data'].text('he'), t.reply)

    def test_a_question_only_begun_in_the_reply_is_still_asked_whole(self):
        q = d.BY_ID['personal_data'].text('he')
        t = turn('context. ' + q[:30] + ' ' + HE['decide'], asked=['personal_data'])
        ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertTrue(t.reply.endswith(HE['decide'] + ' ' + q), t.reply)

    def test_a_label_with_no_question_at_all_is_still_the_loud_bug(self):
        for label in (HE['ask_one'], HE['decide']):
            t = turn('context. ' + label)
            with self.assertLogs(S.__name__, level='ERROR') as logs:
                ConversationSupervisor._label_carries_its_question(t, 'he')
            self.assertIn('ASK_LABEL_WITHOUT_QUESTION', logs.output[0])
            self.assertEqual(t.reply, 'context.')


# 2026-12-12, review of #724 (F1): the "one question" label with a question the model asked in its own words. Each decision
# id that can follow a label is asked once; the label alone goes. Sentences are the model's, not the catalogue's.
IN_WORDS = {
    'personal_data': {'he': 'האם תרצו שהאתר ישמור שמות וטלפונים של פונים?',
                      'en': 'Do you want the site to keep personal details such as names and phone numbers?',
                      'ar': 'هل تريدون أن يحفظ الموقع بيانات شخصية مثل الأسماء والهواتف؟',
                      'ru': 'Должен ли сайт хранить личные данные, например имена и телефоны?'},
    'login': {'he': 'האם תרצו שיהיה לאתר אזור עם התחברות?',
              'en': 'Should visitors have to log in to use it?',
              'ar': 'هل تريدون تسجيل الدخول إلى الموقع؟',
              'ru': 'Нужен ли на сайте вход по логину?'},
    'content_only': {'he': 'האם זה אתר תוכן בלבד?',
                     'en': 'Is this a content-only site?',
                     'ar': 'هل هذا موقع محتوى فقط؟',
                     'ru': 'Это сайт только контент?'},
    'storage_intent': {'he': 'אמרתם קודם שהאתר לא שומר כלום מהמבקרים. מה נכון?',
                       'en': 'You said earlier that it stores nothing from visitors. Which is right?',
                       'ar': 'ذكرتم سابقا أنه لا يحفظ شيئا. ما الصحيح؟',
                       'ru': 'Ранее вы сказали, что сайт ничего не сохраняет. Как верно?'},
    # false negatives of F3: an access question worded without "password", and in Russian
    'access_scope': {'he': 'מי יקבל גישה לפרטים שנשמרים באתר?',
                     'en': 'Who should have access to the details the site keeps?',
                     'ar': 'من يمكنه رؤيتها بعد أن يحفظها الموقع؟ ومن يرى التفاصيل؟',
                     'ru': 'Кто должен иметь доступ к сохранённым данным?'},
}


class AQuestionAskedInWordsIsNotAskedAgainUnderTheLabel(unittest.TestCase):
    def test_each_decision_id_in_each_language_is_asked_once_under_both_labels(self):
        for qid, by_lang in IN_WORDS.items():
            for lang, words in by_lang.items():
                T = S._TXT['he' if lang == 'he' else 'ar' if lang == 'ar' and 'ar' in S._TXT else 'en']
                for label in (T['ask_one'], T['decide']):
                    t = turn('הבנתי. ' + words + ' ' + label if lang == 'he' else 'Noted. ' + words + ' ' + label,
                             asked=[qid])
                    with self.assertNoLogs(S.__name__, level='ERROR'):
                        ConversationSupervisor._label_carries_its_question(t, lang)
                    for q in (d.BY_ID[qid].text(k) for k in ('he', 'en')):
                        self.assertNotIn(q, t.reply, (qid, lang, label))     # the catalogue question is not appended
                    self.assertFalse(t.reply.rstrip().endswith(label), (qid, lang))
                    self.assertTrue(t.reply.rstrip().endswith('?') or t.reply.rstrip().endswith('؟'), (qid, lang, t.reply))

    def test_a_catalogue_question_already_in_the_reply_is_not_repeated_even_with_no_stems(self):
        for lang in ('he', 'en'):
            q = d.BY_ID['goal'].text(lang)                       # no stems exist for it: only the verbatim text can tell
            for label in (S._TXT[lang]['ask_one'], S._TXT[lang]['decide']):
                t = turn('Noted. ' + q + ' ' + label, asked=['goal'])
                ConversationSupervisor._label_carries_its_question(t, lang)
                self.assertEqual(t.reply, 'Noted. ' + q, (lang, label))

    def test_the_issue_example_is_asked_once(self):
        q = 'האם תרצו שהאתר ישמור שמות וטלפונים של פונים?'
        t = turn(q + ' ' + HE['ask_one'], asked=['personal_data'])
        ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertEqual(t.reply, q)

    def test_a_label_after_an_unrelated_question_still_gets_its_own(self):
        t = turn('מה מספר הטלפון של המשרד? ' + HE['ask_one'], asked=['personal_data'])
        ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertTrue(t.reply.endswith(HE['ask_one'] + ' ' + d.BY_ID['personal_data'].text('he')), t.reply)

    def test_a_password_statement_before_an_unrelated_question_does_not_count_as_asking_access(self):
        # F2: the statement and the question are different subjects (production-shaped, probe p1)
        for lang, reply in (('he', 'אוסיף אזור ניהול עם סיסמה בשבילכם. מה מספר הטלפון של המשרד?'),
                            ('en', "I'll add a password-protected admin area for you. What's the office phone number?"),
                            ('ar', 'سأضيف منطقة إدارة بكلمة مرور. ما رقم هاتف المكتب؟'),
                            ('he', 'הבנתי שאין צורך בסיסמה לאזור הניהול.\n\nעוד דבר: איזה צבע אתם אוהבים?')):
            self.assertFalse(A.reply_raises('access_scope', reply), reply)
            T = S._TXT[lang]
            t = turn(reply + ' ' + T['decide'], asked=['access_scope'])
            ConversationSupervisor._label_carries_its_question(t, lang)
            self.assertTrue(t.reply.endswith(d.BY_ID['access_scope'].text(lang)), (lang, t.reply[-120:]))

    def test_a_vague_question_after_the_reason_still_counts(self):
        self.assertTrue(A.reply_raises('access_scope', 'Without a password anyone with the link sees it. What suits you?'))
        self.assertTrue(A.reply_raises('access_scope', 'بدون كلمة مرور يراها الجميع. ما الذي يناسبكم؟'))
        self.assertFalse(A.reply_raises('access_scope', 'Without a password anyone sees it.\n\nWhat suits you?'))


class AQuestionTheCustomerNeverSawIsNotDropped(unittest.TestCase):
    """Review of ef83959a (2026-12-25): loose stems took another question for the decision, and the decision was dropped with no log."""
    OTHER_QUESTIONS = (('personal_data', 'en', 'What is your store name?'),
                       ('personal_data', 'en', 'Do you want to keep the business name in English?'),
                       ('access_scope', 'en', 'Is there wheelchair access at the clinic?'),
                       ('access_scope', 'en', 'Which accessories do you want on the page?'),
                       ('access_scope', 'en', 'I will show two designs. Would you like to see them?'),
                       ('access_scope', 'he', 'האם הכניסה לקליניקה נגישה לכיסאות גלגלים?'),
                       ('access_scope', 'he', 'מה הגישה הטיפולית שלכם?'),
                       ('access_scope', 'he', 'איפה אפשר לראות אותנו?'),
                       ('access_scope', 'he', 'אוסיף אזור ניהול עם סיסמה. איזה צבע אתם מעדיפים?'),
                       ('access_scope', 'en', 'The admin area has a password. Which colour do you prefer?'),
                       ('access_scope', 'ar', 'كيف يمكن الوصول إلى المحل؟'),
                       ('login', 'en', 'Do you want a blog in the site?'),
                       ('login', 'en', 'What are you designing the site for?'),
                       ('login', 'ru', 'Где находится вход в магазин?'),
                       ('storage_intent', 'en', 'You said the shop is in Haifa. Is that right?'))

    def test_another_question_never_stands_for_the_decision(self):
        for qid, lang, reply in self.OTHER_QUESTIONS:
            key = lang if lang in S._TXT else 'en'
            t = turn(reply + ' ' + S._TXT[key]['decide'], asked=[qid])
            ConversationSupervisor._label_carries_its_question(t, lang)
            self.assertTrue(t.reply.endswith(d.BY_ID[qid].text(key)), (qid, t.reply))

    def test_a_drop_judged_by_words_is_said_in_the_log(self):
        t = turn(ROW_3124, asked=['access_scope'])
        with self.assertLogs(S.__name__, level='WARNING') as logs:
            ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertIn('ASK_LABEL_DROPPED question=access_scope', logs.output[0])

    def test_with_a_card_the_question_is_always_written_out(self):
        t = turn('האם תרצו שהאתר ישמור שמות וטלפונים של פונים? ' + HE['ask_one'], asked=[])
        t.questions = [d.BY_ID['personal_data']]
        ConversationSupervisor._label_carries_its_question(t, 'he')
        self.assertTrue(t.reply.endswith(d.BY_ID['personal_data'].text('he')), t.reply)

    def test_a_picture_note_does_not_hide_a_label_with_no_question(self):
        from omni_prod.conversation.store import MemoryConversationStore
        from omni_prod.intake.interpreter import DeterministicInterpreter
        from tests.test_conversation_os import MemoryBriefs

        class Model(DeterministicInterpreter):
            def interpret(self, message, brief=None):
                out = super().interpret(message, brief)
                out.interpreter, out.reply = 'model+deterministic', 'הבנתי. האם הכניסה נגישה לכיסאות גלגלים?'
                return out
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_CONVERSATION': 'off'}), \
                mock.patch.object(ConversationSupervisor, '_interpreter', lambda *a, **k: Model()):
            sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10, context=lambda p: {})
            for message in ('דף נחיתה למאפייה "לחם" ללקוחות', 'בעצם צריך התחברות עם סיסמה', 'כן'):
                last = message == 'כן'
                sup.turn(project_id='p', account_id='a', lang='he', message=message,
                         **({'attachments': [{'id': 'x', 'kind': 'image', 'mime': 'image/png', 'name': 'a.png'}]} if last else {}))
        stored = sup.store.messages_for('p')[-1]
        self.assertIn('שמרתי', stored['content'])                              # the note is there
        for label in (HE['ask_one'], HE['decide']):
            self.assertNotIn(label + ' (', stored['content'])
        asked = [x for x in stored['interpretation']['asked'] if x in d.BY_ID]
        self.assertTrue(asked and d.BY_ID[asked[0]].text('he') in stored['content'], stored['content'][-250:])


if __name__ == '__main__':
    unittest.main()
