"""The plan says who chose that anyone with the link sees people's details, and says it in the open when the platform chose."""
import unittest

from omni_prod.intake import contract as C
from omni_prod.intake.interpreter import DeterministicInterpreter
from omni_prod.planning import feasibility as F
from omni_prod.planning import feasibility_words as FW
from tests.test_open_decision_short_line import LIST, Chat


class WhoChoseThatTheLinkIsOpen(unittest.TestCase):
    """2026-12-26: after "you decide" the plan said "you chose this explicitly", and only inside a closed list."""
    def finding(self, value, source):
        from omni_prod import discovery as D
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


class TheAdviceWorks(Chat):
    """What the sentence tells the customer to write is taken by the real turn, after the decision was settled, and the plan can be built."""
    SAY = {'he': 'לא לשמור פרטים אישיים', 'ar': 'لا تحفظوا البيانات الشخصية', 'en': 'do not keep personal details'}
    NO = {'he': 'לא', 'ar': 'لا', 'en': 'no'}

    def settled(self, *then, lang='he'):
        self.talk(LIST, 'כן', 'תחליט אתה')
        self.assertEqual((self.field('access_scope').get('value'), self.field('access_scope').get('source')), ('internal_link', 'delegated'))
        for m in then:
            self.sup.turn(project_id='p', account_id='a', lang=lang, message=m)
        return self.sup.store.messages_for('p', limit=500)[-1]

    def kept(self):
        return self.field('personal_data').get('value')

    def test_the_words_of_the_advice_change_it_in_every_language(self):
        for item in ('personal data without sign-in, not chosen by the customer', 'personal data kept and not shown'):
            for lang, say in self.SAY.items():
                self.assertIn(say, FW.words(item, lang)['next'])
                checked = self.settled(say, lang=lang)
                self.assertEqual(checked['interpretation']['asked'], ['personal_data'])            # checked once, never changed on its own
                self.assertEqual(self.kept(), 'yes')
                self.settled(say, self.NO[lang], lang=lang)
                self.assertEqual((self.kept(), self.field('access_scope')), ('no', {}))
                plan = F.assess(C.from_brief(self.briefs.latest('p').brief))
                self.assertTrue(plan.buildable, plan)
                self.assertEqual([f.item for f in plan.findings if f.item.startswith('personal data')], [])

    def test_no_advice_sends_the_customer_to_a_sign_in_that_blocks_the_build(self):
        for item in ('personal data without sign-in, not chosen by the customer', 'personal data kept and not shown'):
            self.assertIn('התחברות', FW.words(item, 'he')['next'])
            self.assertIn('עדיין לא זמינה', FW.words(item, 'he')['next'])
            self.assertIn('not available yet', FW.words(item, 'en')['next'])
            self.assertIn('غير متاح بعد', FW.words(item, 'ar')['next'])

    def test_other_wordings_ask_the_same_check(self):
        for lang, say in (('he', 'אל תשמרו פרטים אישיים'), ('he', 'אני לא רוצה לשמור פרטים אישיים'), ('he', 'תבטלו את שמירת הפרטים האישיים'),
                          ('en', "please don't store personal details"), ('ar', 'عدم حفظ البيانات الشخصية'), ('ar', 'بدون بيانات شخصية')):
            self.assertEqual(self.settled(say, lang=lang)['interpretation']['asked'], ['personal_data'], say)

    def test_the_change_said_again_after_the_check_is_taken(self):
        for again in ('נכון, לא לשמור', 'לא לשמור', self.SAY['he'], 'אל תשמרו פרטים אישיים'):
            last = self.settled(self.SAY['he'], again)
            self.assertEqual(self.kept(), 'no', again)
            self.assertNotIn('לוודא', last['content'])                                                    # and not asked once more

    def test_nothing_else_after_the_check_changes_it(self):
        for other in ('כן', 'תוסיף מפה', 'למה לא לשמור?', 'לא הבנתי'):
            self.settled(self.SAY['he'], other)
            self.assertEqual(self.kept(), 'yes', other)
        self.settled('נכון, לא לשמור')                                                                   # the check was not asked
        self.assertEqual(self.kept(), 'yes')
        self.talk(LIST, 'נכון, לא לשמור')                                                                # the first question, not the check
        self.assertIsNone(self.kept())

    def test_before_anything_is_recorded_the_new_wordings_set_nothing(self):
        for text in ('אל תשמרו פרטים אישיים', "don't store personal details", 'عدم حفظ البيانات الشخصية'):
            self.assertEqual([p for p in DeterministicInterpreter().interpret(text).proposals if p.field == 'personal_data'], [], text)

    def test_a_question_a_condition_and_a_remainder_are_not_a_request(self):
        self.settled()
        brief = self.briefs.latest('p').brief                                                             # "yes" is recorded
        for text in ('למה אתם לא שומרים פרטים אישיים?', 'אל תשמרו פרטים אישיים בלי סיסמה', 'אל תשמרו פרטים אישיים אחרים',
                     'do not keep personal details without a password', 'why do you not store personal data?', 'لا تحفظوا بيانات شخصية أخرى'):
            read = {p.value for p in DeterministicInterpreter().interpret(text, brief).proposals if p.field == 'personal_data'}
            self.assertNotIn('no', read, text)
