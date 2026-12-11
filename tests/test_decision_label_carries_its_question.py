"""A label that announces a question is followed by that question (production prj_7Z0MdTxNBwh32w, 2026-12-07 20:50-20:53 UTC).

What the customer saw: two assistant messages ended with "יש החלטה אחת לפני שממשיכים:" and nothing after it (rows 3118 and
3124). The turns recorded access_scope as asked (interpretation.asked = ["access_scope"]), so two turns later the
conversation said it got no answer on access and chose a default for it (row 3130). In between, row 3122 logged
ASK_LABEL_WITHOUT_QUESTION (the error the owner saw in the Vercel runtime errors) although that reply already asked its
question: the request itself finished (its INTAKE_CONVERSATION_USAGE line follows in the same request, 9m58d-...), so the
customer got no server error there; the log line was a false alarm.

Root cause (omni_prod/conversation/supervisor.py, _label_carries_its_question): only the "one question" label was checked,
never the "one decision" label; and it looked for the question in `turn.questions`, which a question put in words leaves
empty (its id is in `turn.asked_in_words`).

The rows below are the stored texts, read-only from Neon 148ai-db-v2 on 2026-12-11; their sha256 is checked so the fixture
cannot drift from what production stored. Row 3122 is stored AFTER the guard removed the label, so its input here is the
stored text plus the label (reconstructed, said so)."""
import hashlib
import unittest
from types import SimpleNamespace

from omni_prod import discovery as d
from omni_prod.conversation import supervisor as S
from omni_prod.conversation.supervisor import ConversationSupervisor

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


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def turn(reply, asked=(), questions=()):
    return SimpleNamespace(reply=reply, questions=list(questions), asked_in_words=list(asked))


class TheRowsAreTheProductionRows(unittest.TestCase):
    def test_fingerprints(self):
        self.assertEqual(sha(ROW_3118), SHA_3118)
        self.assertEqual(sha(ROW_3122), SHA_3122)
        self.assertTrue(ROW_3118.endswith(HE['decide']))         # the dangling label, as stored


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

    def test_a_label_with_no_question_at_all_is_still_the_loud_bug(self):
        for label in (HE['ask_one'], HE['decide']):
            t = turn('context. ' + label)
            with self.assertLogs(S.__name__, level='ERROR') as logs:
                ConversationSupervisor._label_carries_its_question(t, 'he')
            self.assertIn('ASK_LABEL_WITHOUT_QUESTION', logs.output[0])
            self.assertEqual(t.reply, 'context.')


if __name__ == '__main__':
    unittest.main()
