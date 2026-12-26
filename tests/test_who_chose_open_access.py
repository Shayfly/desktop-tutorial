"""The plan says who chose that anyone with the link sees people's details, and says it in the open when the platform chose."""
import unittest
from pathlib import Path
import sys

from omni_prod import discovery as D
from omni_prod.intake import contract as C
from omni_prod.intake import keep_none as KN
from omni_prod.intake.interpreter import DeterministicInterpreter
from omni_prod.planning import feasibility as F
from omni_prod.planning import feasibility_words as FW
from tests.test_open_decision_short_line import LIST, Chat

sys.path.insert(0, str(Path(__file__).parent))
import test_led_conversation as LED  # noqa: E402


class WhoChoseThatTheLinkIsOpen(unittest.TestCase):
    """2026-12-26: after "you decide" the plan said "you chose this explicitly", and only inside a closed list."""
    def finding(self, value, source):
        fields = {'personal_data': {'value': 'yes', 'source': 'answer'}, 'login': {'value': 'none', 'source': 'default'},
                  'access_scope': {'value': value, 'source': source}}
        found = [f.to_dict() for f in F.assess(C.from_brief(D.Brief(prompt='אתר עם טופס הרשמה', fields=fields))).findings
                 if f.item.startswith('personal data')]
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0]['outcome'], F.WITH_CONSTRAINTS)                   # it never stops a build
        return FW.attach(found)[0]

    def test_the_sentence_says_who_chose_in_every_language(self):
        chose = {'he': ('בחרתם בזה במפורש', 'אנחנו בחרנו בזה, לא אתם'), 'ar': ('لقد اخترتم ذلك صراحة', 'نحن اخترنا ذلك، وليس أنتم'),
                 'en': ('you chose this explicitly', 'we chose this, not you')}
        for lang, (customer, platform) in chose.items():
            for source, why in (('answer', customer), ('message', customer), ('delegated', platform), ('default', platform)):
                self.assertEqual(self.finding('internal_link', source)['words'][lang]['why'], why, source)

    def test_only_what_the_platform_chose_is_said_outside_the_list(self):
        self.assertNotIn('shown', self.finding('internal_link', 'answer'))
        self.assertIs(self.finding('internal_link', 'delegated')['shown'], True)

    def test_the_declared_default_does_not_say_that_anyone_sees_the_details(self):
        from omni_prod.intake import lead as L
        said = self.finding(L.ACCESS_DEFAULT, 'default')
        self.assertIs(said['shown'], True)
        self.assertEqual(said['words']['he']['what'], 'הפרטים שהמבקרים ימלאו יישמרו, והתוכנית היא לא להציג אותם באתר')
        self.assertEqual(said['words']['en']['why'], 'this is a default we set, not you')


SAY = {'he': 'לא לשמור פרטים אישיים', 'ar': 'لا تحفظوا البيانات الشخصية', 'en': 'do not keep personal details'}
YES, NO = {'he': 'כן', 'ar': 'نعم', 'en': 'yes'}, {'he': 'לא', 'ar': 'لا', 'en': 'no'}
NOT_CHOSEN = ('personal data without sign-in, not chosen by the customer', 'personal data kept and not shown')


class TheAdviceWorks(Chat):
    """What the sentence tells the customer to write is taken by the real turn, after the decision was settled, and the plan can be built."""

    def settled(self, *then, lang='he'):
        self.talk(LIST, 'כן', 'תחליט אתה')
        self.assertEqual((self.field('access_scope').get('value'), self.field('access_scope').get('source')), ('internal_link', 'delegated'))
        for m in then:
            self.sup.turn(project_id='p', account_id='a', lang=lang, message=m)
        return self.sup.store.messages_for('p', limit=500)[-1]

    def kept(self):
        return self.field('personal_data').get('value')

    def asks(self, last, lang='he'):
        self.assertTrue(last['content'].endswith(KN.question('ask', lang)), last['content'])
        self.assertEqual(last['content'].count('?') + last['content'].count('؟'), 1)

    def test_the_words_of_the_advice_then_yes_change_it_in_every_language(self):
        for lang, say in SAY.items():
            for item in NOT_CHOSEN:
                self.assertIn(say, FW.words(item, lang)['next'])
            self.asks(self.settled(say, lang=lang), lang)
            self.assertEqual(self.kept(), 'yes')                                       # asked once, never changed on its own
            last = self.settled(say, YES[lang], lang=lang)
            self.assertTrue(last['content'].startswith(KN.said('yes', lang)), last['content'])
            self.assertEqual((self.kept(), self.field('access_scope')), ('no', {}))
            plan = F.assess(C.from_brief(self.briefs.latest('p').brief))
            self.assertTrue(plan.buildable, plan)
            self.assertEqual([f.item for f in plan.findings if f.item.startswith('personal data')], [])

    def test_no_leaves_it_as_it_was_and_says_so_in_every_language(self):
        for lang, say in SAY.items():
            last = self.settled(say, NO[lang], lang=lang)
            self.assertTrue(last['content'].startswith(KN.said('no', lang)), last['content'])
            self.assertEqual((self.kept(), self.field('access_scope').get('value')), ('yes', 'internal_link'))

    def test_an_unclear_answer_is_asked_once_more_and_then_said(self):
        for lang, say in SAY.items():
            last = self.settled(say, '🙂', lang=lang)
            self.assertEqual(last['content'], KN.question('again', lang))
            self.settled(say, '🙂', YES[lang], lang=lang)
            self.assertEqual(self.kept(), 'no')
            last = self.settled(say, '🙂', '🙂', lang=lang)
            self.assertTrue(last['content'].startswith(KN.said('left', lang)), last['content'])
            self.assertEqual(self.kept(), 'yes')

    def test_an_answer_in_words(self):
        for text in ('כן', 'כן, תשנו', 'לשנות', 'נכון, לא לשמור', 'לא, אל תשמרו', 'אל תשמרו פרטים אישיים', 'yes, change it', 'نعم غيروا'):
            self.assertEqual(KN.read_answer(text, 1), 'yes', text)
        for text in ('לא', 'לא, תשאירו כמו שזה', 'אל תשנו', "no, don't change it", 'لا تغيروا'):
            self.assertEqual(KN.read_answer(text, 1), 'no', text)
        for text in ('כן?', 'למה לא לשמור?', 'תוסיף מפה', 'כן, תשמרו', 'לא, תשמרו', 'כן אבל רק טלפון', 'לא הבנתי'):
            self.assertEqual((KN.read_answer(text, 1), KN.read_answer(text, 2)), ('again', 'left'), text)

    def test_other_wordings_ask_the_same_question(self):
        for lang, say in (('he', 'אל תשמרו פרטים אישיים'), ('he', 'אני לא רוצה לשמור פרטים אישיים'), ('he', 'תבטלו את שמירת הפרטים האישיים'),
                          ('en', "please don't store personal details"), ('ar', 'عدم حفظ البيانات الشخصية'), ('ar', 'بدون بيانات شخصية')):
            self.asks(self.settled(say, lang=lang), lang)

    def test_a_yes_to_another_question_never_changes_it(self):
        self.settled('כן', 'נכון, לא לשמור')                                             # the question about the change was not asked
        self.assertEqual(self.kept(), 'yes')
        self.talk(LIST, 'נכון, לא לשמור')                                                # the first question, not this one
        self.assertIsNone(self.kept())

    def test_no_advice_sends_the_customer_to_a_sign_in_that_blocks_the_build(self):
        for item in NOT_CHOSEN:
            self.assertIn('התחברות', FW.words(item, 'he')['next'])
            self.assertIn('עדיין לא זמינה', FW.words(item, 'he')['next'])
            self.assertIn('not available yet', FW.words(item, 'en')['next'])
            self.assertIn('غير متاح بعد', FW.words(item, 'ar')['next'])

    def test_it_says_that_the_owner_has_no_screen_to_read_the_details_yet(self):
        for item in NOT_CHOSEN:
            for lang, no_screen in (('he', 'עדיין אין מסך'), ('en', 'no screen yet'), ('ar', 'لا توجد بعد شاشة')):
                self.assertIn(no_screen, FW.words(item, lang)['next'])

    def test_before_anything_is_recorded_the_new_wordings_set_nothing(self):
        for text in ('אל תשמרו פרטים אישיים', "don't store personal details", 'عدم حفظ البيانات الشخصية'):
            self.assertEqual([p for p in DeterministicInterpreter().interpret(text).proposals if p.field == 'personal_data'], [], text)

    def test_a_question_a_condition_and_a_remainder_are_not_a_request(self):
        for text in ('למה אתם לא שומרים פרטים אישיים?', 'אל תשמרו פרטים אישיים בלי סיסמה', 'אל תשמרו פרטים אישיים אחרים', 'בלי פרטים אישיים נוספים',
                     'do not keep personal details without a password', 'why do you not store personal data?', 'لا تحفظوا بيانات شخصية أخرى',
                     'תוסיף מפה', 'אל תשמרו את התמונות', 'לא צריך התחברות'):
            self.assertFalse(KN.wants_none(text), text)


class TheAdviceWorksInTheLedConversation(unittest.TestCase):
    """The only conversation that writes the declared default, so the only one that shows "kept and not shown"."""
    def talk(self, *then):
        def script(n, message, led, brief):
            read = [{'field': 'personal_data', 'value': 'yes', 'confidence': 'high', 'quote': 'שם וטלפון שנשמרת'}] if n == 0 else []
            return LED.reply(f'רשמתי ({n}).', ready=True, proposals=read, changes=[message] if n > 2 else [])
        turns, self.sup, metas, _ = LED.drive(['אני רוצה אתר למספרה עם רשימת לקוחות עם שם וטלפון שנשמרת. הלקוחות נרשמים באתר. בלי התחברות. טלפון 03-5551234',
                                               'צבע כחול', 'כותרת גדולה', *then], script)
        self.brief = self.sup.briefs.latest(LED.PROJECT).brief
        return turns[-1]

    def value(self, name):
        return (self.brief.fields.get(name) or {}).get('value')

    def test_the_question_is_asked_and_yes_changes_it(self):
        self.talk()
        self.assertEqual((self.value('personal_data'), self.value('access_scope')), ('yes', 'declared_default'))
        asked = self.talk(SAY['he'])
        self.assertEqual((asked.reply, self.value('personal_data')), (KN.question('ask', 'he'), 'yes'))
        self.assertNotIn('approve_spec', [a['type'] for a in asked.actions])
        done = self.talk(SAY['he'], 'כן')
        self.assertEqual((self.value('personal_data'), self.value('access_scope')), ('no', None))
        self.assertTrue(done.reply.startswith(KN.said('yes', 'he')), done.reply)
        self.assertNotIn('האתר יאסוף פרטים אישיים', done.reply)
        self.assertNotIn('נשמר אצלנו', done.reply)
        self.assertEqual(done.gate, 'spec')                                              # the new summary, with its approval
        self.assertIn(KN.WITHDRAWN, D.build_prompt(self.brief)[0])

    def test_no_leaves_it_and_the_summary_does_not_say_the_opposite(self):
        done = self.talk(SAY['he'], 'לא')
        self.assertEqual((self.value('personal_data'), self.value('access_scope')), ('yes', 'declared_default'))
        self.assertTrue(done.reply.startswith(KN.said('no', 'he')), done.reply)
        self.assertNotIn(SAY['he'], done.reply + self.brief.prompt)


class TheBuilderGetsOneOrder(Chat):
    """The prompt a build starts from carried "do not store" and, as its main action, "a saved list of customers"."""
    def prompt(self, *then):
        self.talk(LIST, 'כן', 'תחליט אתה', *then)
        return D.build_prompt(self.briefs.latest('p').brief)[0]

    def test_the_part_that_keeps_details_is_given_as_withdrawn_right_under_the_main_action(self):
        text = self.prompt(SAY['he'], 'כן')
        self.assertTrue(text.startswith(LIST))                                           # the customer's own words stay in the record
        lines = text.splitlines()
        main = next(i for i, x in enumerate(lines) if x.startswith('Main action: '))
        after = [x.split(':')[0] for x in lines[main + 1:lines.index(KN.WITHDRAWN)]]
        self.assertLessEqual(set(after), {'Screens', 'Initial content', 'Visual references (inspiration only)'})
        self.assertIn('Do not store personal or contact details of people.', lines)

    def test_a_first_answer_of_no_withdraws_it_too(self):
        self.talk(LIST, 'לא')
        self.assertEqual(self.field('personal_data').get('value'), 'no')
        self.assertIn(KN.WITHDRAWN, D.build_prompt(self.briefs.latest('p').brief)[0])

    def test_nothing_is_withdrawn_when_details_are_kept_or_the_request_never_asked_for_them(self):
        self.assertNotIn(KN.WITHDRAWN, self.prompt())
        self.assertNotIn(KN.WITHDRAWN, self.prompt(SAY['he'], 'לא'))
        for source in ('answer', 'default'):
            brief = D.Brief(prompt='אתר לבית קפה, טלפון 03-5551234', fields={'personal_data': {'value': 'no', 'source': source}})
            self.assertNotIn(KN.WITHDRAWN, D.build_prompt(brief)[0])
