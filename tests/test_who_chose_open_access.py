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
        for text in ('כן', 'כן, תשנו', 'לשנות', 'נכון, לא לשמור', 'לא, אל תשמרו', 'אל תשמרו פרטים אישיים', 'yes, change it', 'نعم غيروا', 'لا، لا تحفظوا', 'نعم من فضلكم', 'כן, תודה רבה', 'לא. אל תשמרו', 'אמרתי לא לשמור פרטים אישיים'):
            self.assertEqual(KN.read_answer(text, 1), 'yes', text)
        for text in ('לא', 'לא, תשאירו כמו שזה', 'אל תשנו', "no, don't change it", 'لا تغيروا'):
            self.assertEqual(KN.read_answer(text, 1), 'no', text)
        for text in ('כן?', 'למה לא לשמור?', 'תוסיף מפה', 'כן, תשמרו', 'לא, תשמרו', 'כן אבל רק טלפון', 'לא הבנתי'):
            self.assertEqual((KN.read_answer(text, 1), KN.read_answer(text, 2)), ('again', 'left'), text)

    def test_an_answer_that_says_more_or_the_opposite_is_never_read_as_yes(self):
        for text in ('לא, לשמור', 'لا، تحفظوا', 'לא. בלי פרטים אישיים אין טעם', 'لا. بدون بيانات شخصية لا فائدة', 'No. With no personal details the site is useless',
                     'I never said do not keep personal details', 'לא אמרתי לא לשמור פרטים אישיים', 'No, do not stop keeping personal details',
                     'אל תפסיקו לשמור פרטים אישיים', 'yes, but do not keep personal details only of staff', 'תשאירו את השם. לא לשמור פרטים אישיים'):
            self.assertEqual(KN.read_answer(text, 1), 'again', text)
        self.settled(SAY['he'], 'לא, לשמור')
        self.assertEqual(self.kept(), 'yes')

    def test_build_it_or_another_question_does_not_drop_the_open_question(self):
        for other in ('תבנה', 'כמה זה עולה?', 'מה חסר?'):
            self.talk(LIST, 'כן', 'תחליט אתה', 'תוכן: שירותים, מחירים', 'תחליט אתה', SAY['he'], other)
            last = self.sup.store.messages_for('p', limit=500)[-1]
            self.assertTrue(last['content'].endswith(KN.question('again', 'he')), last['content'])
            self.assertEqual([x['type'] for x in last['interpretation']['actions'] if x['type'].startswith('approve')], [], other)
            self.sup.turn(project_id='p', account_id='a', lang='he', message='כן')
            self.assertEqual(self.kept(), 'no', other)
        self.talk(LIST, 'כן', 'תחליט אתה', 'תוכן: שירותים, מחירים', 'תחליט אתה', SAY['he'], 'תבנה', 'תבנה')
        self.assertTrue(self.sup.store.messages_for('p', limit=500)[-1]['content'].startswith(KN.said('left', 'he')))

    def test_a_file_alone_does_not_drop_the_open_question(self):
        self.settled(SAY['he'])
        for n, end in ((1, KN.question('again', 'he')), (2, None)):
            t = self.sup.turn(project_id='p', account_id='a', lang='he', message='', attachments=[{'id': f'att_{n}', 'name': 'menu.pdf', 'kind': 'document', 'media_type': 'application/pdf'}])
            if end:
                self.assertTrue(t.reply.endswith(end), t.reply)
                self.assertEqual(t.reply.count('?'), 1, t.reply)
            else:
                self.assertTrue(t.reply.startswith(KN.said('left', 'he')), t.reply)

    def test_what_else_the_message_says(self):
        for text, other in (('לא לשמור פרטים אישיים - ומחיר תספורת 80 ₪', ['ומחיר תספורת 80 ₪']), ('אמרתי לא לשמור פרטים אישיים, ומחיר תספורת 80 ₪', ['ומחיר תספורת 80 ₪']),
                            ('לא לשמור פרטים אישיים (מחיר תספורת 80 ₪)', ['מחיר תספורת 80 ₪']), ('לא לשמור פרטים אישיים, רק להציג מחירים', ['רק להציג מחירים']),
                            ('לא לשמור פרטים אישיים, -10% לסטודנטים', ['-10% לסטודנטים']), ('לא לשמור פרטים אישיים, חוץ מטלפון. תוסיף מפה', ['תוסיף מפה']), ('לא לשמור פרטים אישיים חוץ מטלפון, ומחיר תספורת 80 ₪', ['ומחיר תספורת 80 ₪']),
                            ('תוסיף עמוד צוות בלי פרטים אישיים של העובדים, עם תמונות', ['תוסיף עמוד צוות', 'עם תמונות'])):
            self.assertTrue(KN.asks(text), text)
            self.assertEqual(KN.rest(text), other)

    def test_a_very_long_message_is_read_in_no_time(self):
        import time
        for text in ('כן' + ' ' * 20000 + 'x', 'כן' + '.' * 20000 + 'x', '“' * 20000, '«' * 20000, SAY['he'] + ' ' * 20000 + 'x', (SAY['he'] + ' x ') * 800):
            start = time.monotonic()
            self.assertEqual(KN.read_answer(text, 1), 'again')
            KN.asks(text), KN.rest(text)
            self.assertLess(time.monotonic() - start, 1.5, text[:30])

    def test_the_rest_of_the_message_is_recorded_and_the_refused_words_are_not(self):
        self.talk(LIST, 'כן', 'תחליט אתה', 'תוכן: שירותים, מחירים', 'תחליט אתה', SAY['he'] + ', והמחיר של תספורת 80 ₪')
        last = self.sup.store.messages_for('p', limit=500)[-1]
        self.assertEqual(last['content'], KN.noted('he') + '\n\n' + KN.question('ask', 'he'))
        self.sup.turn(project_id='p', account_id='a', lang='he', message='לא')
        text = D.build_prompt(self.briefs.latest('p').brief)[0]
        self.assertIn('80 ₪', text)
        self.assertNotIn(SAY['he'], text)

    def test_other_wordings_ask_the_same_question(self):
        for lang, say in (('he', 'אל תשמרו פרטים אישיים'), ('he', 'אני לא רוצה לשמור פרטים אישיים'), ('he', 'תבטלו את שמירת הפרטים האישיים'), ('he', 'לא לאסוף פרטים אישיים'), ('he', 'לא לשמור פרטים של לקוחות'), ('en', 'without storing personal details'), ('ar', 'لا تجمعوا بيانات شخصية'), ('he', 'בלי לשמור פרטים אישיים'),
                          ('en', 'don’t keep personal details'), ('ar', 'لا أريد حفظ البيانات الشخصية'),
                          ('en', "please don't store personal details"), ('ar', 'عدم حفظ البيانات الشخصية'), ('ar', 'بدون بيانات شخصية')):
            self.asks(self.settled(say, lang=lang), lang)

    def test_a_yes_to_another_question_never_changes_it(self):
        self.settled('כן', 'נכון, לא לשמור')                                             # the question about the change was not asked
        self.assertEqual(self.kept(), 'yes')
        self.talk(LIST, 'נכון, לא לשמור')                                                # the first question, not this one
        self.assertIsNone(self.kept())

    def test_the_customers_own_choice_carries_the_same_advice(self):
        for lang, say in SAY.items():
            told = FW.words('personal data without sign-in', lang)['next']
            self.assertIn(say, told)
            self.assertTrue(told.endswith({'he': 'עדיין לא זמינה', 'ar': 'غير متاح بعد', 'en': 'not available yet'}[lang]), told)

    def test_the_advice_works_after_the_customers_own_choice(self):
        for lang, say in SAY.items():
            for answer, kept in ((YES[lang], 'no'), ({'he': 'לא', 'ar': 'لا', 'en': 'no'}[lang], 'yes')):
                self.talk(LIST, 'כן')
                self.sup.turn(project_id='p', account_id='a', lang=lang, message='', answers={'access_scope': 'internal_link'})
                self.assertEqual((self.field('access_scope').get('value'), self.field('access_scope').get('source')), ('internal_link', 'answer'))
                self.sup.turn(project_id='p', account_id='a', lang=lang, message=say)
                self.asks(self.sup.store.messages_for('p', limit=500)[-1], lang)
                self.sup.turn(project_id='p', account_id='a', lang=lang, message=answer)
                self.assertEqual(self.kept(), kept, (lang, answer))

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
                     'תוסיף מפה', 'אל תשמרו את התמונות', 'לא צריך התחברות', 'תכתבו באתר "אנחנו לא שומרים פרטים אישיים"',
                     'אל תפסיקו לשמור פרטים אישיים', 'no personal details needed in the header', 'אל תשמרו פרטים אישיים אם לא אישרו', 'never store personal data unencrypted',
                     'do not keep personal details if they did not agree', 'do not keep personal details except the phone', 'لا تحفظوا البيانات الشخصية باستثناء الاسم',
                     'do not keep personal details longer than a year', 'the form is not saving personal details', "I didn't say do not keep personal details", 'אל תשמרו פרטים אישיים, חוץ מטלפון'):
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


    def gym(self, *then, flag='owner_led'):
        """The opening has no words that say details are kept: the customer's answer says it."""
        def script(n, message, led, brief):
            if n == 0:
                return LED.reply('האם האתר ישמור פרטים אישיים של אנשים (שם, טלפון)?', asks=['personal_data'])
            read = [{'field': 'personal_data', 'value': 'yes', 'confidence': 'high', 'quote': message}] if n == 1 else []
            return LED.reply(f'רשמתי ({n}).', ready=True, proposals=read, changes=[message] if n > 1 else [])
        turns, self.sup, metas, _ = LED.drive(['אתר למכון כושר לציבור, הלקוחות נרשמים לחוגים. בלי התחברות. טלפון 03-5551234', 'כן, צריך רשימה של הנרשמים', *then],
                                              script, flag=flag)
        self.brief = self.sup.briefs.latest(LED.PROJECT).brief
        return turns[-1]

    def test_the_asking_turn_changes_nothing_and_its_answer_is_read(self):
        self.gym(SAY['he'])
        self.assertEqual(self.value('personal_data'), 'yes')
        done = self.gym(SAY['he'], 'כן')
        self.assertEqual((self.value('personal_data'), done.reply.startswith(KN.said('yes', 'he'))), ('no', True), done.reply)
        self.assertIn(KN.WITHDRAWN, D.build_prompt(self.brief)[0])
        done = self.gym(SAY['he'], 'לא')
        self.assertEqual((self.value('personal_data'), done.reply.startswith(KN.said('no', 'he'))), ('yes', True), done.reply)
        self.assertEqual(self.gym(SAY['he'], '🙂').reply, KN.question('again', 'he'))

    def test_build_it_after_the_question_is_not_a_contradicting_summary(self):
        for talk in (self.talk, self.gym):
            asked = talk(SAY['he'], 'תבנה')
            self.assertEqual((asked.reply, asked.gate, self.value('personal_data')), (KN.question('again', 'he'), None, 'yes'))
            talk(SAY['he'], 'תבנה', 'כן')
            self.assertEqual(self.value('personal_data'), 'no')

    def test_every_wording_that_the_led_reader_knows_is_asked_about_first(self):
        for say in ('לא לשמור פרטים אישיים, רק להציג מחירים', 'לא לשמור פרטים אישיים, חוץ מטלפון', 'I said do not keep personal details', 'אמרתי לא לשמור פרטים אישיים'):
            for talk in (self.talk, self.gym):
                asked = talk(say)
                self.assertTrue(asked.reply.endswith(KN.question('ask', 'he')), (say, asked.reply))
                self.assertEqual((asked.gate, self.value('personal_data')), (None, 'yes'), say)

    def test_another_request_in_the_same_message_is_kept(self):
        for answer in ('כן', 'לא'):
            self.gym(SAY['he'] + ', ותוסיף עמוד צוות', answer)
            self.assertIn('ותוסיף עמוד צוות', self.brief.prompt)
            self.assertNotIn(SAY['he'], self.brief.prompt)

    def test_the_free_conversation_flag_keeps_the_question_on_the_second_ask(self):
        self.assertTrue(self.gym('כן', SAY['he'], '🙂', flag='owner').reply.endswith(KN.question('ask', 'he')))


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
        for request, withdrawn in (('A website for my shoe store, phone 03-5551234, show the shoes and prices', False), ('טופס הזמנה שנשלח לוואטסאפ, טלפון 03-5551234', False),
                                   ('a saved list of customers with name and phone', True), ('قائمة زبائن محفوظة', True), ('לשמור רשימת לקוחות', True)):
            brief = D.Brief(prompt=request, fields={'personal_data': {'value': 'no', 'source': 'answer'}})
            self.assertEqual(KN.WITHDRAWN in D.build_prompt(brief)[0], withdrawn, request)


class TheContractDoesNotDemandWhatWasWithdrawn(unittest.TestCase):
    """The text said "do not keep" while the contract still required a step that saves a customer, and "support the customers business workflow"."""

    def contract(self, request, personal, **fields):
        from omni_prod.intake.contract import build
        from omni_prod.product_architect import ProductArchitect
        from omni_prod.web_saas_acceptance import acceptance_scope
        f = {'personal_data': {'value': personal, 'source': 'answer'}, 'login': {'value': 'none', 'source': 'answer'}}
        f.update({k: {'value': v, 'source': 'answer'} for k, v in fields.items()})
        brief = D.Brief(prompt=request, fields=f)
        made = ProductArchitect().compile(D.build_prompt(brief)[0], project_id='p', contract_version=1).to_dict()
        text = ' '.join(a['text'] for a in made['acceptance'])
        return made, text, acceptance_scope(made)[0], build(brief).acceptance_criteria[0]['given_when_then']

    def test_a_step_that_saves_a_customer_is_not_demanded(self):
        from omni_prod.web_saas_acceptance import acceptance_scope
        for request in ('אתר למספרה. טופס השארת פרטים עם שם וטלפון ורשימת לקוחות', 'אתר למכון כושר, הלקוחות נרשמים לחוגים', 'אתר למספרה עם רשימת לקוחות שנשמרת',
                        'a gym site where customers sign up for classes, with a saved list of customers', 'אתר לעסק, טופס יצירת קשר, הרשמה ורשימת לקוחות',
                        'אתר לעסק עם טופס השארת פרטים שנשלח למייל שלי, רשימת לקוחות'):
            made, text, kinds, main = self.contract(request, 'no')
            self.assertEqual((made['status'], made['data_requirements']), ('READY', []), request)
            self.assertNotIn('customers business workflow', text, request)
            self.assertIn('needs no record', text, request)
            self.assertNotIn('data_create', kinds, request)
            self.assertNotIn('data_create', acceptance_scope(made)[1], request)        # a plan that saves something is still run, never skipped
            self.assertNotIn('auth_session', [i['kind'] for i in made['infrastructure']], request)
            self.assertIn('no details of people are kept', main)

    def test_the_contract_never_says_by_itself_that_the_product_stores_nothing(self):
        for request in ('a pizza site with orders from customers, customers register', 'a blog with comments, visitors register', 'בלוג עם תגובות של גולשים, הלקוחות נרשמים',
                        'אתר עם סקר שבו מבקרים מצביעים והתוצאה נשמרת, רשימת לקוחות', 'אתר מתכונים, כל מתכון נשמר עם שם, רשימת לקוחות'):
            made, text, _kinds, _main = self.contract(request, 'no')
            self.assertEqual((made['status'], made['persistence']), ('READY', 'records'), request)
            self.assertNotIn('static_content_site', made['defaults_applied'], request)
            self.assertNotIn('no record API', text, request)

    def test_changing_or_deleting_what_is_not_kept_is_not_demanded(self):
        from omni_prod.web_saas_acceptance import acceptance_scope
        for request in ('a dentist site, customers sign up and can cancel', 'אתר למספרה, הלקוחות נרשמים ויכולים לבטל', 'a gym site, customers register and can update their details',
                        'אתר למספרה, רשימת לקוחות נשמרת, אפשר למחוק לקוח'):
            made, _text, kinds, _main = self.contract(request, 'no')
            self.assertEqual(made['data_requirements'], [], request)
            self.assertFalse({'data_create', 'data_update', 'data_delete'} & set(kinds), (request, kinds))
            self.assertFalse('data_delete' in acceptance_scope(made)[1] and 'data_update' in acceptance_scope(made)[1], request)      # what was asked is run

    def test_saved_contact_details_are_peoples_and_a_managed_project_is_not(self):
        for request in ('אתר לקוסמטיקאית, הלקוחות נרשמים. הפרטים נשמרים', 'אתר לקוסמטיקאית, רשימת לקוחות. טופס עם שם ומייל שנשמר'):
            self.assertEqual(self.contract(request, 'no')[0]['data_requirements'], [], request)
        for request in ('a site to manage customers and projects, a list of customers', 'אתר מתכונים, כל מתכון נשמר עם שם, רשימת לקוחות'):
            self.assertEqual(self.contract(request, 'no')[0]['data_requirements'], ['records'], request)

    def test_what_else_is_stored_is_still_demanded(self):
        for request, left in (('אפליקציה לניהול מלאי וגם רשימת לקוחות עם טלפון', ['inventory']), ('אפליקציה לניהול משימות, ורשימת לקוחות', ['records']),
                              ('a pizza site with orders from customers, customers register', ['orders']), ('אתר לניהול לקוחות ומשימות, רשימת לקוחות', ['records']),
                              ('a system for recipes that are saved, and a list of customers', ['records'])):
            made, text, kinds, main = self.contract(request, 'no')
            self.assertEqual((made['status'], made['persistence'], made['data_requirements']), ('READY', 'records', left), request)
            self.assertNotIn('customers business workflow', text)
            self.assertIn('records persist', text)
            self.assertNotIn('needs no record', text)
            self.assertIn('data_create', kinds)
            self.assertIn('persists, and no details of people are kept', main)

    def test_a_site_the_customer_called_reading_only_is_not_asked_again(self):
        made, _text, kinds, _main = self.contract('אתר למספרה עם מחירון, גלריה ושעות פתיחה, ורשימת לקוחות נשמרת', 'no', content_only='yes')
        self.assertEqual((made['status'], made['persistence']), ('READY', 'none'))
        self.assertNotIn('data_create', kinds)

    def test_the_customer_who_said_that_the_site_stores_is_believed(self):
        made, _text, kinds, _main = self.contract('אתר למספרה עם רשימת לקוחות', 'no', content_only='no')
        self.assertEqual((made['persistence'], made['data_requirements']), ('records', ['records']))
        self.assertIn('data_create', kinds)

    def test_nothing_changes_when_details_are_kept_or_were_never_asked_for(self):
        for request, personal, more in (('אתר למספרה. טופס השארת פרטים ורשימת לקוחות', 'yes', {'access_scope': 'internal_link'}), ('אפליקציה לניהול משימות של הצוות, עם תאריך יעד וסימון של מה שבוצע', 'no', {})):
            made, text, kinds, main = self.contract(request, personal, **more)
            self.assertEqual((made['status'], made['persistence']), ('READY', 'records'))
            self.assertIn('records persist', text)
            self.assertIn('data_create', kinds)
            self.assertTrue(main.endswith('then it succeeds and persists'), main)
            self.assertEqual('customers' in made['data_requirements'], personal == 'yes')

    def test_only_the_approved_block_withdraws(self):
        prompt = D.build_prompt(D.Brief(prompt='אתר למספרה עם רשימת לקוחות. ' + KN.WITHDRAWN, fields={'personal_data': {'value': 'yes', 'source': 'answer'}}))[0]
        self.assertFalse(KN.withdrawn_in(prompt))
        self.assertFalse(KN.withdrawn_in(KN.WITHDRAWN))
