"""The contract's picture questions are answered in the customer's own words, asked at most twice, and worded for the
product (release review of 550320c, finding S1, 2026-11-26).

Found: `image_items` ("לאילו פריטים לשים תמונה?") and `image_subject` ("מה התמונה באתר צריכה להראות?") were asked in
place of the summary (supervisor._open_question_instead_of_gate1), but nothing wrote the customer's answer to where the
capability planner reads (capability_planner._brief_items reads only a labelled list in the brief's "Initial content:"
line; _image_subject only the customer's clause or a semantic decision). So the answer the question asks for re-asked,
forever -- bounded only by the conversation's $0.15 cost cap. Labels like "תפריט:", "Menu:", "מוצרי החנות:" were missed,
and a 3D game was asked about "the picture on the site".

Now: the supervisor records the answer on the brief (discovery.record_picture_answer), requirements_text writes it into
the approved brief, and the planner reads it there; each question is asked at most ASK_PICTURE_AT_MOST (2) times, then
the stated default is recorded, said in the summary and carried by the contract's notes.

The real path: conversation_rehearsal._Supervisor (the production ConversationSupervisor, no database) with the real
ModelInterpreter and a model double that never contacts a provider (tests.test_name_asked_once.FollowsThePrompt), and
ProductArchitect.compile on the brief the conversation saved -- the compile gate 2 runs (investor_app._brief_prompt).
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from omni_prod import a4
from omni_prod import capability_planner as CP
from omni_prod import conversation_rehearsal as R
from omni_prod import discovery as d
from omni_prod.build_contract import BuildContractStatus
from omni_prod.intake.interpreter import ModelInterpreter
from omni_prod.product_architect import ProductArchitect
from tests.test_name_asked_once import FollowsThePrompt

HEAD = 'אתר למסעדה "השף" עם תמונה לכל מנה.\n--- Approved project brief (binding; fingerprint 0123456789abcdef) ---\n'
RESTAURANT = ('תבנה לי אתר למסעדה שלי "השף הקטן" עם תמונות של המנות. אתר תוכן בלבד, לא שומרים כלום. '
              'טלפון 03-5551234')
CLOTHES = ('אתר לחנות הבגדים שלי "בגדי נועה" עם תמונות של המוצרים. אתר תוכן בלבד, לא שומרים כלום. טלפון 03-5551234')
ITEMS_QUESTION = 'לאילו פריטים לשים תמונה? כתבו את רשימת הפריטים, מופרדת בפסיקים.'


def compile_brief(brief):
    """The compile gate 2 runs on the saved brief (investor_app._brief_prompt)."""
    return ProductArchitect().compile((brief.prompt + '\n' + d.requirements_text(brief))[:12000],
                                      project_id='prj_pictures', contract_version=1)


def item_subjects(contract):
    return [r.constraints['subject'] for r in contract.capability_plan.requirements
            if r.key == CP.IMAGE_KEY and r.purpose == a4.ITEM_PURPOSE]


class Conversation:
    """Drives the real supervisor: the request, then each question in R.TYPED words, and `answers` for the contract's
    picture question; it stops at a picture question when `answers` is used up. Bounded by `max_turns`."""

    def __init__(self, first, answers, max_turns=12):
        self.sup = R._Supervisor(ModelInterpreter(FollowsThePrompt()))
        self.replies, self.picture_asks = [], 0
        queue = list(answers)
        t = self.say(first)
        for _ in range(max_turns):
            self.replies.append(t.reply)
            if any(a['type'] == 'approve_spec' for a in t.actions):
                break
            asked = list(getattr(t, 'asked_in_words', None) or [])
            meta = t.interpretation or {}
            # since 2026-11-30 the question may also stand as one line of the numbered message; it counts as an ask
            # either way, and a list is answered by the line's number ("2 ...")
            shown = meta.get('contract_asked')
            if meta.get('confirm'):                # a sensitive value said back as one question: the customer says yes
                t = self.say('כן')
                continue
            if shown in d.PICTURE_QUESTIONS:
                self.picture_asks += 1
                if not queue:                      # asked and nothing left to answer: the caller goes on from here
                    break
                reply = queue.pop(0)
                if len(asked) > 1:                 # every line is answered, by its number: the others as the customer would
                    reply = ' '.join(f'{n} {reply if q == shown else R.TYPED.get(q, "תחליטו אתם על השאר")}'
                                     for n, q in enumerate(asked, 1))
                t = self.say(reply)
            else:
                t = self.say(R.typed_reply({'asked': asked}, 'תחליטו אתם על השאר'))
        self.last = t

    def say(self, message):
        return self.sup.turn(project_id='p', account_id='a', message=message, lang='he')

    @property
    def brief(self):
        return self.sup.briefs.latest('p').brief

    @property
    def summary(self):
        return self.last.reply if any(a['type'] == 'approve_spec' for a in self.last.actions) else None


class OnTheRealPath(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)

    def test_a_hand_back_whose_list_cannot_be_recorded_is_asked_at_most_twice(self):
        """BL1 (review of b7410b32, CLAUDE.md section 3: every loop has a bound): 36 unpriced bullets joined are over the
        300 characters a record holds, so the list is never recorded. The question must still be asked at most
        ASK_PICTURE_AT_MOST times and then default -- it was asked 12 times in a 14-turn conversation."""
        from omni_prod.capability_planner import ASK_PICTURE_AT_MOST
        names = ['שקשוקה', 'חומוס', 'פלאפל', 'סביח', 'סלט ירקות', 'פיצה', 'פסטה', 'מרק עדשים', 'לזניה', 'קציצות', 'שניצל', 'המבורגר',
                 'סטייק', 'סלמון', 'דג ים', 'כבד קצוץ', 'פרגית', 'קבב', 'שווארמה', 'מוסקה', 'ממולאים', 'קובה', 'בורקס', 'סמבוסק',
                 'פלפל ממולא', 'אורז', 'קוסקוס', 'חצילים', 'טחינה', 'סלט חצילים', 'צ׳יפס', 'פירה', 'עוגת שוקולד', 'גלידה',
                 'עוגת גבינה', 'טירמיסו']
        request = ('תבנה לי אתר למסעדה שלי "השף הקטן". תפריט עם תמונה לכל מנה:\n' + ''.join(f'• {n} ביתי\n' for n in names)
                   + 'אתר תוכן בלבד, לא שומרים כלום. טלפון 03-5551234')
        c = Conversation(request, ['מה שהבנת'] * 11, max_turns=14)
        self.assertLessEqual(c.picture_asks, ASK_PICTURE_AT_MOST, c.replies)
        self.assertEqual(c.brief.assets.get('pictures'), {'image_items': {'default': True}})

    def test_the_restaurant_is_asked_once_and_the_answer_is_the_items(self):
        c = Conversation(RESTAURANT, ['שקשוקה, חומוס ופלאפל'])
        self.assertEqual(c.picture_asks, 1, c.replies)
        self.assertIsNotNone(c.summary, c.replies)
        self.assertIn('תמונה לכל פריט: שקשוקה, חומוס ופלאפל.', c.summary)
        contract = compile_brief(c.brief)
        self.assertEqual(contract.status, BuildContractStatus.READY, contract.unresolved_questions)
        self.assertEqual(item_subjects(contract), ['שקשוקה', 'חומוס', 'פלאפל'])

    def test_the_answer_the_question_asks_for_clears_it_for_the_clothes_shop(self):
        c = Conversation(CLOTHES, ['חולצות, מכנסיים ושמלות'])
        self.assertEqual(c.picture_asks, 1, c.replies)
        self.assertIsNotNone(c.summary, c.replies)
        self.assertEqual(item_subjects(compile_brief(c.brief)), ['חולצות', 'מכנסיים', 'שמלות'])

    def test_no_answer_is_asked_twice_then_the_stated_default(self):
        # review B1: two replies that are not an answer (a question, a dot) -- asked once more, then the default
        c = Conversation(RESTAURANT, ['מה אתם ממליצים?', '.'])
        self.assertEqual(c.picture_asks, 2, c.replies)
        self.assertEqual(sum(ITEMS_QUESTION in r for r in c.replies), 2)
        # the second ask says it was not read, and what happens without an answer (never "nothing new")
        second = [r for r in c.replies if ITEMS_QUESTION in r][1]
        self.assertIn('לא הצלחתי לקרוא מההודעה רשימת פריטים', second)
        self.assertIsNotNone(c.summary, c.replies)
        self.assertIn('לא קיבלנו רשימת פריטים, ולכן לא תיווצר תמונה לכל פריט. הפריטים יוצגו כטקסט.', c.summary)
        contract = compile_brief(c.brief)
        self.assertEqual(contract.status, BuildContractStatus.READY, contract.unresolved_questions)
        self.assertIn(CP.IMAGE_ITEMS_DEFAULTED, contract.capability_plan.notes)        # in the evidence
        self.assertNotIn(CP.IMAGE_ITEMS_UNREAD, contract.capability_plan.notes)
        self.assertIn(CP.PICTURE_ITEMS_DEFAULT, contract.prompt.splitlines())
        self.assertEqual(item_subjects(contract), [])

    def test_an_approve_press_after_two_asks_records_the_default_and_shows_it(self):
        c = Conversation(RESTAURANT, ['מה זה אומר?'])                # stops at the second ask, unanswered
        sup = c.sup
        self.assertEqual(c.picture_asks, 2, c.replies)
        self.assertEqual((c.last.interpretation or {}).get('contract_asked'), 'image_items')
        row = sup.briefs.latest('p')
        t = sup.approve_spec(project_id='p', account_id='a', brief_fingerprint=row.fingerprint, lang='he')
        self.assertIn('לא קיבלנו רשימת פריטים', t.reply)
        self.assertTrue(any(a['type'] == 'approve_spec' for a in t.actions), t.reply)
        self.assertEqual(sup.briefs.latest('p').brief.assets['pictures'], {'image_items': {'default': True}})


class AnUnrelatedReplyIsNotTheAnswer(unittest.TestCase):
    """Review of 49d61d3, blocker B1 ($SP/rv-probe/p_s1.py, p_s1d.py): on the real supervisor an unrelated reply was
    recorded as the picture answer and then built from. Each reviewer case, exactly as he wrote it."""

    def setUp(self):
        p = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        p.start()
        self.addCleanup(p.stop)

    def test_a_change_a_phone_or_an_address_is_never_recorded_and_the_question_is_asked_again(self):
        for reply in ('תשנו את הצבע לכחול', 'הטלפון שלנו 03-5559999', 'גם כתובת: הרצל 5, חיפה'):
            with self.subTest(reply):
                c = Conversation(RESTAURANT, [reply])                # stops at the second ask
                self.assertEqual(c.picture_asks, 2, c.replies)
                self.assertIsNone(c.brief.assets.get('pictures'))
                self.assertEqual(item_subjects(compile_brief(c.brief)), [])
                second = [r for r in c.replies if ITEMS_QUESTION in r][1]
                self.assertIn('לא הצלחתי לקרוא מההודעה רשימת פריטים', second)

    def test_i_dont_know_takes_the_stated_default_at_once(self):
        for reply in ('no idea', 'skip', 'לא יודע', 'אין לי מושג, תחליטו אתם', 'لا أعرف'):
            with self.subTest(reply):
                c = Conversation(RESTAURANT, [reply])
                self.assertEqual(c.picture_asks, 1, c.replies)
                self.assertEqual(c.brief.assets['pictures'], {'image_items': {'default': True}})
                self.assertIn('לא קיבלנו רשימת פריטים', c.summary or '')
                self.assertEqual(item_subjects(compile_brief(c.brief)), [])

    def test_the_subject_question_records_only_a_description(self):
        from omni_prod import conversation_rehearsal as Rh
        sup = Rh._Supervisor(None)
        sup._contract_asked = lambda pid: 'image_subject'
        sup._times_contract_asked = lambda pid, q: 1
        cases = {'Also add an opening hours section': None, 'Can you make the colours warmer': None,
                 'תוסיפו גם עמוד צור קשר': None, 'not sure': {'default': True}, 'no idea': {'default': True},
                 'לא יודע': {'default': True}, 'whatever you think': {'default': True}, 'skip it': {'default': True},
                 'בתמונה רואים מכונית מרוץ אדומה': {'answer': 'בתמונה רואים מכונית מרוץ אדומה'}}
        for reply, recorded in cases.items():
            with self.subTest(reply):
                b = d.start('x')
                sup._picture_answer('p', b, reply)
                self.assertEqual((b.assets.get('pictures') or {}).get('image_subject'), recorded)

    def test_a_reply_the_interpreter_took_as_a_change_is_not_the_answer(self):
        from omni_prod import conversation_rehearsal as Rh
        sup = Rh._Supervisor(None)
        sup._contract_asked = lambda pid: 'image_items'
        sup._times_contract_asked = lambda pid, q: 1
        b = d.start('x')
        sup._picture_answer('p', b, 'כחול ולבן', edited=['color'])
        self.assertIsNone(b.assets.get('pictures'))
        sup._picture_answer('p', b, 'כחול ולבן', edited=[])
        self.assertEqual(b.assets['pictures'], {'image_items': {'answer': 'כחול ולבן'}})

    def test_a_store_that_cannot_be_read_counts_as_never_asked_and_is_said(self):
        from omni_prod import conversation_rehearsal as Rh
        sup = Rh._Supervisor(None)
        sup.store.messages_for = mock.Mock(side_effect=OSError('db down'))
        with self.assertLogs('omni_prod.conversation.supervisor', level='ERROR') as logs:
            self.assertEqual(sup._times_contract_asked('p', 'image_items'), 0)
            self.assertIsNone(sup._contract_asked('p'))
        self.assertTrue(any('CONTRACT_ASKED_UNCOUNTED' in line for line in logs.output))

    def test_the_reader(self):
        R = CP.read_picture_answer
        self.assertEqual(R('תשנו את הצבע לכחול', 'image_items')[0], 'unread')
        self.assertEqual(R('no idea', 'image_items'), ('decline', None))
        self.assertEqual(R('הטלפון שלנו 03-5559999', 'image_items')[0], 'unread')
        self.assertEqual(R('גם כתובת: הרצל 5, חיפה', 'image_items')[0], 'unread')
        self.assertEqual(R('כתובת: הרצל 5, חיפה', 'image_items')[0], 'unread')
        self.assertEqual(R('شكشوكة، حمص وفلافل', 'image_items'), ('answer', ('شكشوكة', 'حمص', 'فلافل')))
        with self.assertRaises(ValueError):
            R('x', 'colour')

    def test_the_arabic_question_has_an_arabic_intro(self):
        from omni_prod import conversation_rehearsal as Rh
        from omni_prod.build_contract import ClarificationQuestion
        from omni_prod.conversation.supervisor import Turn
        from omni_prod.product_architect import PICTURE_ITEMS_QUESTION
        sup = Rh._Supervisor(None)
        row = Rh.MemoryBriefs.Row(1, d.start('موقع لمطعم'))
        for lang, question, intro in (('en', PICTURE_ITEMS_QUESTION['ar'], 'سؤال واحد قبل أن نتابع:'),
                                      ('he', PICTURE_ITEMS_QUESTION['he'], 'שאלה אחת לפני שממשיכים:')):
            with self.subTest(lang):
                sup._contract_open = lambda r, q=question: [ClarificationQuestion('image_items', q, 'r', True)]
                self.assertEqual(sup._open_question_instead_of_gate1(Turn('x', lang, '', row), row, lang),
                                 [intro, question])


class TheLabelReader(unittest.TestCase):
    def test_common_labels_in_three_languages_case_and_spacing_tolerant(self):
        for label in ('מנות', 'המנות שלנו', 'תפריט', 'סוגי מנות', 'מוצרי החנות', 'שירותי המספרה', 'פריטים', 'Dishes',
                      'Menu', 'MENU ', '  our   menu', 'Products', 'القائمة', 'قائمة الطعام', 'منتجاتنا', 'الخدمات'):
            with self.subTest(label):
                p = HEAD + f'Initial content: השף; {label}: שקשוקה, חומוס ופלאפל\n'
                self.assertEqual(CP._brief_items(p), ('שקשוקה', 'חומוס', 'פלאפל'))

    def test_an_arabic_list_with_arabic_commas_and_wa(self):
        p = HEAD + 'Initial content: الشيف؛ الأطباق: شكشوكة، حمص وفلافل\n'
        self.assertEqual(CP._brief_items(p), ('شكشوكة', 'حمص', 'فلافل'))

    def test_a_word_that_is_not_a_label_is_still_not_read(self):
        p = HEAD + 'Initial content: השף; כתובת: הרצל 1, חיפה ותל אביב\n'
        self.assertEqual(CP._brief_items(p), ())

    def test_the_answer_reader(self):
        self.assertEqual(CP.answer_items('חולצות, מכנסיים ושמלות'), ('חולצות', 'מכנסיים', 'שמלות'))
        self.assertEqual(CP.answer_items('מוצרים: חולצות, מכנסיים'), ('חולצות', 'מכנסיים'))
        self.assertEqual(CP.answer_items('פיצה'), ('פיצה',))
        for sentence in ('תעשו מה שנראה לכם יפה ומתאים למסעדה שלנו בבקשה', 'לא יודע', 'מה זה אומר?', 'you decide',
                         'תשנו את הצבע לכחול', 'no idea', 'הטלפון שלנו 03-5559999', 'גם כתובת: הרצל 5, חיפה',
                         'אני רוצה שהאתר יראה מאוד מקצועי ומזמין לכל מי שנכנס אליו'):
            with self.subTest(sentence):
                self.assertEqual(CP.answer_items(sentence), ())


class TheSubjectQuestion(unittest.TestCase):
    GAME = 'תבנה לי משחק מרוץ מכוניות בדפדפן עם מיתוג'      # games are 2D since 2026-12-20: the branding is what asks for a picture

    def _compile(self, request, answer=None, default=False):
        brief = d.start(request)
        if answer or default:
            d.record_picture_answer(brief, 'image_subject', None if default else answer)
        return compile_brief(brief)

    def test_a_game_is_asked_about_the_games_picture_never_the_site(self):
        contract = self._compile(self.GAME)
        (q,) = [q for q in contract.unresolved_questions if q.id == 'image_subject']
        self.assertEqual(q.question, 'מה התמונה של המשחק צריכה להראות? כתבו במשפט אחד מה רואים בה.')
        self.assertNotIn('אתר', q.question)
        (en,) = [q for q in self._compile('Build me a racing game in the browser with branding').unresolved_questions
                 if q.id == 'image_subject']
        self.assertEqual(en.question, "What should the game's picture show? Describe it in one sentence.")

    def test_the_customers_answer_is_the_pictures_subject(self):
        contract = self._compile(self.GAME, 'בתמונה רואים מכונית מרוץ אדומה')
        self.assertEqual([q.id for q in contract.unresolved_questions if q.id.startswith('image')], [])
        self.assertNotIn(CP.IMAGE_SUBJECT_UNRESOLVED, contract.capability_plan.notes)
        # a game asks for an icon AND a main picture (media_pipeline): each is its own requirement since 2026-11-30, and
        # the customer's one answer is the subject of both (before, the two were merged and the hero was lost)
        found = [r for r in contract.capability_plan.requirements if r.key == CP.IMAGE_KEY]
        self.assertEqual(sorted(r.purpose for r in found), ['hero/brand visual', 'product icon'])
        for img in found:
            self.assertEqual(img.constraints['subject'], 'בתמונה רואים מכונית מרוץ אדומה')

    def test_the_default_leaves_the_picture_out_and_says_so(self):
        contract = self._compile(self.GAME, default=True)
        self.assertEqual([q.id for q in contract.unresolved_questions if q.id.startswith('image')], [])
        self.assertIn(CP.IMAGE_SUBJECT_DEFAULTED, contract.capability_plan.notes)
        self.assertEqual([r for r in contract.capability_plan.requirements if r.key == CP.IMAGE_KEY], [])

    def test_the_wording_per_product_kind(self):
        from omni_prod.product_architect import ProductArchitect as PA
        for keys, word in ((('target.web',), 'באתר'), (('target.game.3d',), 'של המשחק'),
                           (('target.android.source',), 'של האפליקציה'), (('target.ios.source',), 'של האפליקציה')):
            with self.subTest(keys):
                self.assertIn(word, PA._image_subject_question('תמונה', keys).question)
        self.assertIn('اللعبة', PA._image_subject_question('لعبة سباق', ('target.game.3d',)).question)
        self.assertIn('التطبيق', PA._image_subject_question('تطبيق', ('target.android.source',)).question)
        self.assertEqual(PA._image_items_question('موقع لمطعم').question, 'لأي عناصر نضع صورة؟ اكتبوا قائمة العناصر مفصولة '
                                                                          'بفواصل.')


class TheRecord(unittest.TestCase):
    def test_an_unknown_question_or_an_empty_answer_raises(self):
        brief = d.start('אתר')
        with self.assertRaises(ValueError):
            d.record_picture_answer(brief, 'colour', 'x')
        with self.assertRaises(ValueError):
            d.record_picture_answer(brief, 'image_items', '   ')

    def test_the_answer_changes_the_fingerprint_the_approval_binds_to(self):
        brief = d.start('אתר למסעדה')
        before = brief.fingerprint()
        self.assertTrue(d.record_picture_answer(brief, 'image_items', 'שקשוקה, חומוס'))
        self.assertNotEqual(brief.fingerprint(), before)
        self.assertFalse(d.record_picture_answer(brief, 'image_items', 'שקשוקה, חומוס'))     # idempotent
        self.assertIn(CP.PICTURE_ITEMS_ANSWER + 'שקשוקה, חומוס', d.requirements_text(brief).splitlines())


if __name__ == '__main__':
    unittest.main()
