"""A decision only the customer makes is written out in full twice; after that the reply says in one short line that it is still open.

Found 2026-12-25 on main 3779bb41 with the test doubles (no production data): after "yes" to storing people's details, ten messages
about other things ("add a team page", "dark blue") got the whole access question 12 times in a row, and the content-only question ten.
CARD_LIMIT stops only a question that has a safe default; these two have none, or it contradicts the customer.
The rule counts and compares fields: no default is chosen, nothing new is blocked, and the question stays recorded as asked."""
import os
import unittest
from unittest import mock

from omni_prod import discovery as d
from omni_prod.conversation import supervisor as S
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake.interpreter import DeterministicInterpreter
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests.test_conversation_os import MemoryBriefs

LIST = 'אתר למספרה "רון" ללקוחות, רשימת לקוחות עם שם וטלפון שנשמרת'
FORM = 'אתר תדמית למשרד עורכי דין "כהן ושות" ללקוחות, עם טופס צור קשר ששומר שם וטלפון של הפונים'
PLAIN = 'אתר תדמית למשרד עורכי דין "כהן ושות" ללקוחות'
OTHER = ['תוסיף עמוד צוות', 'אני רוצה צבע כחול כהה', 'תוסיף גם עמוד מאמרים', 'יש לנו שני סניפים', 'תוסיף גלריה',
         'הכותרת תהיה גדולה', 'תוסיף מפה', 'גם באנגלית בבקשה', 'תוסיף שעות פתיחה', 'הטון רשמי']
ACCESS_LINE = 'עדיין פתוח: מי רואה את הפרטים. אפשר לענות מתי שנוח, לפני הסיכום.'
CONTENT_LINE = 'עדיין פתוח: האם האתר רק מציג מידע או גם שומר נתונים. אפשר לענות מתי שנוח, לפני הסיכום.'

ACCESS_LINES = (ACCESS_LINE, 'לפני הסיכום אצטרך את תשובתכם על: מי רואה את הפרטים. אפשר מתי שנוח.')
CONTENT_LINES = (CONTENT_LINE, 'לפני הסיכום אצטרך את תשובתכם על: האם האתר רק מציג מידע או גם שומר נתונים. אפשר מתי שנוח.')


class Model(DeterministicInterpreter):
    def interpret(self, message, brief=None):
        out = super().interpret(message, brief)
        out.interpreter, out.reply = 'model+deterministic', 'הבנתי, רשמתי.'
        return out


class Chat(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_CONVERSATION': 'off'}),
                  mock.patch.object(ConversationSupervisor, '_interpreter', lambda *a, **k: Model())):
            p.start()
            self.addCleanup(p.stop)

    def talk(self, *messages, account='a', lang='he'):
        """The stored replies, one per message (what the customer reads after a reload)."""
        self.briefs = MemoryBriefs()
        self.sup = ConversationSupervisor(briefs=self.briefs, store=MemoryConversationStore(), credits=10, context=lambda p: {})
        for m in messages:
            self.sup.turn(project_id='p', account_id=account, lang=lang, message=m)
        return [m for m in self.sup.store.messages_for('p', limit=500) if m['role'] == 'assistant']

    def field(self, name):
        return self.briefs.latest('p').brief.fields.get(name) or {}

    @staticmethod
    def full(replies, qid, lang='he'):
        return sum(d.BY_ID[qid].text(lang) in r['content'] for r in replies)


class TheLoop(Chat):
    def test_the_access_question_is_written_out_twice_and_not_twelve_times(self):
        said = self.talk(LIST, 'כן', *OTHER)
        self.assertEqual(self.full(said, 'access_scope'), S.ASK_IN_FULL)
        for r in said[3:]:
            self.assertTrue(r['content'].endswith(ACCESS_LINES), r['content'])
            self.assertTrue(r['content'].startswith('הבנתי, רשמתי.'), r['content'])          # what the customer asked is answered
            self.assertEqual(r['interpretation']['asked'], ['access_scope'])                  # still the question that waits
        self.assertEqual(self.field('access_scope'), {})                                      # never decided for the customer

    def test_the_content_only_question_is_not_written_out_ten_times(self):
        said = self.talk(FORM, *OTHER)
        self.assertEqual(self.full(said, 'content_only'), S.ASK_IN_FULL)
        self.assertTrue(all(r['content'].endswith(CONTENT_LINES) for r in said[3:]), [r['content'][-90:] for r in said])
        self.assertEqual(self.field('content_only'), {})

    def test_the_same_message_is_never_sent_twice_in_a_row(self):
        said = [r['content'] for r in self.talk(LIST, 'כן', *OTHER)]           # the model says the same words every time
        self.assertTrue(said[3].endswith(ACCESS_LINE), said[3])                # the first short line is the approved wording
        for before, after in zip(said, said[1:]):
            self.assertNotEqual(before, after)

    def test_dont_know_again_and_again_is_not_a_loop_either(self):
        said = self.talk(LIST, 'כן', *['לא יודע'] * 6)
        self.assertEqual(self.full(said, 'access_scope'), S.ASK_IN_FULL)

    def test_the_line_is_in_the_language_of_the_conversation(self):
        for lang in ('en', 'ar'):
            said = self.talk(LIST, 'כן', *OTHER[:3], lang=lang)
            for r, form in zip(said[-2:], (S.STILL_OPEN, S.STILL_OPEN_AGAIN)):
                self.assertTrue(r['content'].endswith(form[lang].format(topics=S.OPEN_TOPIC[lang]['access_scope'])), (lang, r['content']))
        self.assertEqual({k: set(v) for k, v in S.OPEN_TOPIC.items()}, dict.fromkeys(('he', 'en', 'ar'), set(S.OPEN_TOPIC['he'])))

    def test_a_question_not_yet_asked_twice_is_asked_in_full_beside_the_short_line(self):
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10, context=lambda p: {})
        brief = d.start(PLAIN, d.GUIDED)
        for _ in range(2):
            sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                  interpretation={'asked': ['content_only'], 'asked_when': sup._decision_stamps(brief)})
        both = [d.BY_ID['personal_data'], d.BY_ID['content_only']]
        self.assertEqual([q.id for q in sup._quiet_decisions('p', brief, both, 'תוסיף מפה')], ['content_only'])

    def test_a_list_holds_the_other_questions_and_the_line_holds_this_one(self):
        self.talk('חנות פרחים')
        brief = self.briefs.latest('p').brief
        for asked in (['content_only'], ['content_only'], ['login', 'personal_data', 'content_only']):
            self.sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                       interpretation={'asked': asked, 'asked_when': self.sup._decision_stamps(brief)})
        self.sup.turn(project_id='p', account_id='a', lang='he', message='תוסיף מפה')
        last = self.sup.store.messages[-1]
        self.assertIn('האם צריך התחברות עם סיסמה?', last['content'])
        self.assertNotIn('תוכן בלבד', last['content'])                     # the words its line in the list has
        self.assertTrue(last['content'].endswith(CONTENT_LINES), last['content'])
        self.assertEqual((last['interpretation']['asked'][-1], last['interpretation']['still_open']), ('content_only', ['content_only']))

    def test_a_question_whose_safe_default_may_still_be_used_is_not_shortened(self):
        # CARD_LIMIT already stops it; a line that promises "whenever it suits you" one turn before the default is chosen would be untrue
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10, context=lambda p: {})
        brief = d.start(LIST, d.GUIDED)                        # nobody said yet that details are stored
        for _ in range(2):
            sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                  interpretation={'asked': ['access_scope', 'personal_data'], 'asked_when': sup._decision_stamps(brief)})
        self.assertEqual(sup._quiet_decisions('p', brief, [d.BY_ID['access_scope'], d.BY_ID['personal_data']], 'תוסיף מפה'), [])


class AskedInFullAgain(Chat):
    def test_when_the_customer_changes_their_mind(self):
        brief = d.Brief.from_dict(d.start(LIST, d.GUIDED).to_dict())
        brief = d.answer(brief, {'personal_data': 'yes'})
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10, context=lambda p: {})
        when = sup._decision_stamps(brief)
        for _ in range(5):
            sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                  interpretation={'asked': ['access_scope', 'content_only'], 'asked_when': when})
        ask = [d.BY_ID['access_scope'], d.BY_ID['content_only']]
        self.assertEqual(sup._quiet_decisions('p', brief, ask, 'תוסיף מפה'), ask)
        changed = d.answer(d.Brief.from_dict(brief.to_dict()), {'personal_data': 'no'})
        self.assertEqual(sup._quiet_decisions('p', changed, ask, 'תוסיף מפה'), [])   # the field decides, not the words

    def test_a_changed_mind_in_a_real_conversation(self):
        said = self.talk(LIST, 'כן', *OTHER[:3], 'לא לשמור פרטים', 'כן', 'בעצם כן לשמור שם וטלפון של לקוחות')
        self.assertTrue(said[4]['content'].endswith(ACCESS_LINES))
        self.assertFalse(said[-1]['content'].endswith(ACCESS_LINES), said[-1]['content'])

    def test_when_the_customer_asks_what_it_means_or_what_is_missing(self):
        for words in ('לא הבנתי', 'מה זאת אומרת?', 'למה אתה שואל?', 'מה חסר?'):
            said = self.talk(LIST, 'כן', *OTHER[:3], words, OTHER[4])
            self.assertIn(d.BY_ID['access_scope'].text('he'), said[-2]['content'], words)
            self.assertTrue(said[-1]['content'].endswith(ACCESS_LINES), words)                 # once, not the loop again

    def test_when_the_customer_wants_the_summary_or_the_build(self):
        for words in ('תראה לי סיכום', 'תבנה את זה'):
            said = self.talk(LIST, 'כן', *OTHER[:3], words)
            self.assertIn(d.BY_ID['access_scope'].text('he'), said[-1]['content'], words)

    def test_when_two_answers_contradict_each_other(self):
        # its own question (storage_intent): it is not a decision of the short line, so it is always written out
        self.assertNotIn('storage_intent', S.OPEN_TOPIC['he'])
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10, context=lambda p: {})
        brief = d.start(PLAIN, d.GUIDED)
        for _ in range(4):
            sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                  interpretation={'asked': ['storage_intent'], 'asked_when': sup._decision_stamps(brief)})
        self.assertEqual(sup._quiet_decisions('p', brief, [d.BY_ID['storage_intent']], 'תוסיף מפה'), [])


    def test_any_question_or_word_about_the_decision_brings_it_back(self):
        # review of 3e26c3eb, S1 and S2: these got the short line, so a customer who tried to answer never saw the options again
        for words in ('רק אני', 'רק אני רואה', 'אני', 'הצוות שלי', 'שיהיה עם סיסמה', 'מה האפשרויות?', 'מה פתוח?', 'איזה פרטים?', 'קדימה', 'אני מאשר',
                      'תסכם לי', 'לא הבנתי את השאלה על הפרטים', 'only me', 'everyone', 'with a password', 'build it', "let's go", 'summarize',
                      'what are the options?', 'أنا فقط', 'ماذا تقصد؟', 'لخص', 'ابدأ البناء', '3 שלי'):
            said = self.talk(LIST, 'כן', *OTHER[:3], words)
            self.assertTrue(said[-2]['content'].endswith(ACCESS_LINES))
            self.assertFalse(said[-1]['content'].endswith(ACCESS_LINES), (words, said[-1]['content']))
        for words in ('רק מציג מידע', 'הטופס נשמר אצלי', 'it only shows information', 'يحفظ بيانات'):
            said = self.talk(FORM, *OTHER[:4], words)
            self.assertFalse(said[-1]['content'].endswith(CONTENT_LINES), (words, said[-1]['content']))

    def test_i_am_done_and_go_on_bring_it_back(self):
        # second review, R1: the summary is what the customer asks for with these words
        for words in ('סיימתי', 'זהו', 'תמשיך', 'יאללה', 'הלאה', 'זה הכול', 'סיימנו, אפשר להמשיך', 'תראה לי מה הבנת', "I'm done", 'that is all',
                      'continue', 'next', 'make the site', 'انتهيت', 'تابع', 'لا أفهم'):
            said = self.talk(LIST, 'כן', *OTHER[:3], words)
            self.assertFalse(said[-1]['content'].endswith(ACCESS_LINES), (words, said[-1]['content']))

    def test_odd_stored_values_are_ignored(self):
        self.talk(LIST, 'כן', *OTHER[:2])
        for odd in ('x', ['x'], 5):
            self.sup.store.messages[-1]['interpretation'].update(asked_when=odd, still_open=odd)
            self.sup.turn(project_id='p', account_id='a', lang='he', message='תוסיף מפה')

    def test_replies_stored_before_this_rule_are_not_counted(self):
        said = self.talk(LIST, 'כן', *OTHER[:2])
        for m in self.sup.store.messages:
            (m.get('interpretation') or {}).pop('asked_when', None)
        self.sup.turn(project_id='p', account_id='a', lang='he', message=OTHER[2])
        last = self.sup.store.messages_for('p', limit=500)[-1]
        self.assertIn(d.BY_ID['access_scope'].text('he'), last['content'], len(said))

    def test_what_is_missing_does_not_lose_the_change_that_follows_it(self):
        # review of 3e26c3eb, S5: the reply to "what is missing" was stored without a stamp
        said = self.talk(FORM, *OTHER[:3], 'מה חסר?', 'מה חסר?')
        self.assertTrue(all(r['interpretation'].get('asked_when') for r in said if 'content_only' in r['interpretation']['asked']))


class ALateAnswerIsRead(Chat):
    def test_a_late_yes_about_personal_details_is_stored_as_yes(self):
        # review of 3e26c3eb, B1: the yes was dropped and the safe default "no" was stored in its place
        for words, value in (('כן', 'yes'), ('לא', 'no')):
            said = self.talk(LIST, *OTHER[:2], words)
            self.assertIn(d.BY_ID['personal_data'].text('he'), said[-2]['content'])     # it has a safe default, so it is always asked in full
            self.assertEqual((self.field('personal_data').get('value'), self.field('personal_data').get('source')), (value, 'answer'))

    def test_a_no_about_something_else_is_said_back_and_never_stored(self):
        # review of 3e26c3eb, S6
        for words in ('לא, תוסיף מפה', 'לא רוצה את הצבע הכחול', 'הטקסט לא טוב, תשנה אותו'):
            said = self.talk(FORM, *OTHER[:4], words)
            self.assertTrue(said[-2]['content'].endswith(CONTENT_LINES))
            self.assertEqual(self.field('content_only'), {}, words)
            self.assertEqual((said[-1]['interpretation'].get('confirm') or {}).get('field'), 'content_only', words)

    def test_a_number_is_read_when_something_else_is_blocked(self):
        # review of 3e26c3eb, S3: a blocked item is not a question that takes the number
        self.talk(PLAIN)
        self.sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                   interpretation={'asked': ['access_scope'], 'still_open': ['access_scope'], 'blocked': ['sign-in (simple)']})
        self.assertIn('access_scope', self.sup._answer_ids('p', '2'))

    def test_a_list_of_items_is_never_lost_in_silence(self):
        # the pictures question waits while the line is short; a list sent then was answered "noted" and thrown away
        shop = 'אתר למסעדה "רון" ללקוחות עם תמונה לכל מנה בתפריט'
        said = self.talk(shop, 'תוסיף מפה', 'הטון רשמי', 'תוסיף שעות פתיחה', 'המבורגר, פיצה, סלט')
        self.assertIn('לאילו פריטים לשים תמונה?', said[-1]['content'])
        self.assertIn('לא הצלחתי לקרוא מההודעה רשימת פריטים', said[-1]['content'])
        self.assertTrue(said[-1]['content'].endswith(CONTENT_LINES), said[-1]['content'])
        self.assertIn('כתבו כך:\nתמונות: ', said[-1]['content'])
        self.assertTrue(said[-1]['content'].split('\n')[-1].startswith(('עדיין פתוח', 'לפני הסיכום')), said[-1]['content'])
        pictures = lambda: (self.briefs.latest('p').brief.assets.get('pictures') or {}).get('image_items')
        start = (shop, 'תוסיף מפה', 'הטון רשמי', 'תוסיף שעות פתיחה', 'דג, עוף')
        # a list with no heading is never guessed to be the pictures, sent once or twice (third and fourth review), and no default is recorded
        for words in ('תודה, זה טוב', 'אני, אשתי, המזכירה', 'דף הבית, אודות, צור קשר', 'כחול, לבן', 'ok, thanks', 'דג, עוף'):
            self.talk(*start, words, words)
            self.assertIsNone(pictures(), words)
            self.sup.turn(project_id='p', account_id='a', lang='he', message='תמונות: המבורגר, פיצה')         # written as the reply says
            self.assertEqual(pictures(), {'answer': 'המבורגר, פיצה'}, words)
        for lang, words in (('en', 'pictures: burger, pizza'), ('ar', 'صور: برجر، بيتزا')):
            said = self.talk(*start, lang=lang)
            self.assertIn(S.LIST_AS_PICTURES[lang], said[-1]['content'])
            self.sup.turn(project_id='p', account_id='a', lang=lang, message=words)
            self.assertEqual(pictures(), {'answer': words.split(': ')[1]})
        said = self.talk(shop, 'תוסיף מפה', 'הטון רשמי', 'תוסיף שעות פתיחה', 'תוסיף גלריה', 'תוסיף עמוד צוות, ועמוד מחירים')
        for r in said[-2:]:                                     # no list of items: only the short line
            self.assertNotIn('לאילו פריטים', r['content'])

    def test_two_numbered_answers_are_both_read(self):
        # second review, R2: one question in full, one in the short line, and the customer answers both by number
        self.talk(PLAIN)
        for asked, short, words, ids in ((['personal_data', 'content_only'], ['content_only'], '1 כן, 2 לא', ['personal_data', 'content_only']),
                                         (['personal_data', 'content_only'], ['content_only'], '1. yes\n2. no', ['personal_data', 'content_only']),
                                         (['personal_data', 'content_only'], ['content_only'], '1 כן', ['personal_data'])):
            self.sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x', interpretation={'asked': asked, 'still_open': short})
            self.assertEqual(self.sup._answer_ids('p', words), ids, words)
        self.sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                   interpretation={'asked': ['personal_data', 'content_only'], 'still_open': ['content_only']})
        self.sup.turn(project_id='p', account_id='a', lang='he', message='1 כן, 2 לא')
        confirm = self.sup.store.messages[-1]['interpretation'].get('confirm') or {}
        self.assertIn('personal_data', str(confirm) + str(self.field('personal_data')))
        self.assertIn('content_only', str(confirm) + str(self.field('content_only')))

    def test_the_same_message_is_not_repeated_with_pictures_either(self):
        # review of 3e26c3eb, S4: the note about the picture hid the repeat
        self.talk(LIST, 'כן', *OTHER[:2])
        for i in range(4):
            self.sup.turn(project_id='p', account_id='a', lang='he', message='תוסיף את הלוגו',
                          attachments=[{'id': f'x{i}', 'kind': 'image', 'mime': 'image/png', 'name': 'a.png'}])
        said = [m['content'] for m in self.sup.store.messages_for('p', limit=500) if m['role'] == 'assistant']
        for before, after in zip(said, said[1:]):
            self.assertNotEqual(before, after)

    def test_after_the_short_line_a_number_and_words_are_read(self):
        for words in ('2', 'לא לשמור פרטים'):
            said = self.talk(LIST, 'כן', *OTHER[:4], words)
            self.assertTrue(said[-2]['content'].endswith(ACCESS_LINES))
            confirm = said[-1]['interpretation'].get('confirm') or {}
            self.assertEqual(confirm.get('field'), 'access_scope', (words, said[-1]['content']))

    def test_a_bare_yes_or_no_never_answers_a_question_the_line_only_mentioned(self):
        for words in ('כן', 'לא'):
            said = self.talk(FORM, *OTHER[:4], words)
            self.assertTrue(said[-2]['content'].endswith(CONTENT_LINES))
            self.assertEqual(self.field('content_only'), {}, words)
            self.assertIn(d.BY_ID['content_only'].text('he'), said[-1]['content'], words)      # asked in full, so the next yes / no is an answer
        self.sup.turn(project_id='p', account_id='a', lang='he', message='לא')
        self.assertEqual(self.field('content_only').get('value'), 'no')

    def test_a_number_beside_a_full_question_belongs_to_the_full_question(self):
        self.talk(PLAIN)
        self.sup.store.add_message(project_id='p', account_id='a', role='assistant', content='x',
                                   interpretation={'asked': ['personal_data', 'content_only'], 'still_open': ['content_only']})
        self.assertEqual(self.sup._answer_ids('p', '2'), ['personal_data'])
        self.assertEqual(self.sup._answer_ids('p', 'כן'), ['personal_data'])
        self.assertEqual(self.sup._answer_ids('p', 'האתר רק מציג מידע'), ['personal_data', 'content_only'])


class NothingElseChanges(Chat):
    def test_the_summary_waits_as_before_and_no_default_is_chosen(self):
        said = self.talk(LIST, 'כן', *OTHER)
        self.assertFalse(any(a['type'] == 'approve_spec' for r in said for a in r['interpretation']['actions']))
        self.assertFalse(any(r['interpretation'].get('blocked') for r in said))
        self.assertFalse(self.briefs.latest('p').complete)

    def test_the_free_conversation_agent_keeps_its_own_bound(self):
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_CONVERSATION': 'owner'}):
            said = self.talk(LIST, 'כן', *OTHER[:4], account=OWNER_ACCOUNT_ID)
        self.assertFalse(any({'still_open', 'asked_when'} & set(r['interpretation']) or r['content'].endswith(ACCESS_LINES) for r in said))

    def test_without_the_agent_nothing_is_added(self):
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '0'}):
            said = self.talk(LIST, 'כן', *OTHER[:4])
        self.assertFalse(any({'still_open', 'asked_when'} & set(r['interpretation']) for r in said))


if __name__ == '__main__':
    unittest.main()
