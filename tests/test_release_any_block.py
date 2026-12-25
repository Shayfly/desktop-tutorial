"""Every "we do not build this yet" block has an exit (the owner, 2026-12-24).

His words: "אם בצ'אט אני אומר לו לשחרר, אז הוא משחרר את הבעיה הזאת והוא בונה בלי זה ... תבנה לי מערכת כזאת שפשוט הוא מבטל את מה
שיוצר אצלנו בעיה. אם יש לו בעיה בבנייה שאנחנו עדיין לא בונים אותה ואנחנו רושמים לו לבנות בלי, הוא מבטל בלי אותה הבעיה", and later the same
day: "יש מלא אופציות, זה כאילו שיחה חופשית ... תעשה מה שאתה יכול לעשות, ותבנה איך שאתה יכול, זה גם אותו דבר".

Root cause of what he met: capability_dismissal decided once, for every plan, what "must stay" (payment, sending, the database, sign-in, file
storage, the stores). When such a part blocked the build, no sentence and no button removed it: the chat answered "לא הסרתי ... חייב להישאר
בתוכנית" and the plan stayed blocked. The rule is now: a feature that must stay while it WORKS may go while it BLOCKS; only what is not a
feature (the build steps, the product itself, the delivery of the site, the agent's core) is never released, and the chat says so by name.

The table tests walk EVERY capability key of the registry and EVERY infrastructure kind; the chat tests cross the real conversation
supervisor, the real planner (ProductArchitect.compile) and the app's own admission. No model and no network is called."""
import unittest

from fastapi import HTTPException

from omni_prod import capability_dismissal as CD
from omni_prod import investor_app
from omni_prod.capability_registry import CapabilityRegistry
from omni_prod.conversation import chat_removal as CR
from omni_prod.infrastructure_registry import INFRASTRUCTURE_KINDS
import tests.test_unasked_scheduled_work as scheduled
from tests.capability_dismissal_harness import WEB_HE
from tests.test_unasked_scheduled_work import blocker_codes

EVERY_KEY = sorted(c.key for c in CapabilityRegistry().all()) + list(INFRASTRUCTURE_KINDS)
# The short list of what no sentence and no button releases, by family, with the one reason of each. A change here is a decision of the
# owner's (he saw this list before it was merged), never an accident: the test below compares it with the table key by key.
NOT_A_FEATURE = {
    'software.deploy.web': 'the delivery of what is built: without it the customer receives nothing',
    'software.': 'a build step: without it nothing is built',
    'target.': 'the product itself: without it this is another product',
    'publish.web': 'the delivery of what is built: without it the customer receives nothing',
    'ai.agent.tools': 'the agent itself, where the product is an agent',
}
MANAGED = WEB_HE + ' הנתונים נשמרים ב-Postgres מנוהל, עם העלאת קבצים של אורחים.'      # the managed database and file storage are not set up here: both block
NEWSLETTER = WEB_HE + ' הרשמה לניוזלטר שבועי.'                                          # sending out is not set up here: it blocks

RELEASES = (
    'תשחרר', 'שחרר את זה', 'תשחר', 'לשחרר', 'תבטל', 'לבטל', 'בטל את מה שתוקע', 'תבטל את החסימה', 'תבנה בלי', 'תבנה בלי זה', 'תבנה בלי מה שחוסם',
    'דלג על זה', 'תעשה מה שאתה יכול', 'תעשה מה שאתה יכול לעשות', 'תבנה איך שאתה יכול', 'תבנה מה שאפשר', 'עזוב, תבנה', 'עזוב את זה, תבנה בלי',
    'תמשיך בלי', 'תמשיך בלי זה', 'לא צריך', 'לא צריך את זה', 'יאללה תשחרר', 'טוב אז תבנה בלי', 'סבבה, תוותר על זה', 'לא משנה, תמשיך',
    'כן, תשחרר ותעדכן', 'release it', 'unblock', 'skip it', 'ok skip it', 'do what you can', 'build what you can', 'just build without it',
    'never mind, build it without', 'leave it out', 'go ahead without it', "I don't need it", 'build without what is blocking',
    'حرره', 'ابنِ بدونه', 'لا حاجة', 'ابنِ ما تستطيع', 'كمل بدونه',
)
# What must NOT release: a question about the block, a sentence that asks FOR the blocked part, a change to something else, a refusal to
# remove, and words too short to mean it ("תמשיך", "עזוב", "never mind" alone).
NOT_RELEASES = (
    'למה זה חסום?', 'למה זה חסום', 'מה חוסם', 'תבנה את זה', 'אני רוצה את זה', 'אל תבטל', 'לא לבטל את זה', 'תשנה את הצבע לכחול', 'תוסיף תשלום',
    'תבטל את ההזמנה של הלקוח', 'לבטל את ההזמנה', 'תמשיך', 'תבנה', 'עזוב', 'לא משנה', 'תודה', 'כן', 'build it', 'why is it blocked',
    'do not remove it', 'change the title', 'never mind', 'ما الذي يمنع البناء؟',
)


def _reason(key):
    return next((why for prefix, why in NOT_A_FEATURE.items() if key == prefix or (prefix.endswith('.') and key.startswith(prefix))), None)


class EveryKeyHasAnExitOrAReason(unittest.TestCase):
    def test_every_key_is_released_while_it_blocks_or_is_on_the_short_list_with_its_reason(self):
        never = CD.not_releasable()
        self.assertEqual(CD.unclassified(k for k in EVERY_KEY if k not in INFRASTRUCTURE_KINDS), [])
        self.assertEqual(CD.unclassified_infrastructure(INFRASTRUCTURE_KINDS), [])
        for key in EVERY_KEY:
            with self.subTest(key=key):
                if key in never:
                    self.assertEqual(never[key], _reason(key))                       # on the list, with exactly its reason
                    self.assertFalse(CD.releasable(key, [key]))
                    with self.assertRaises(CD.DismissalError):
                        CD.require_dismissible(key, [key])
                    for sentence in ('תשחרר', 'תעשה מה שאתה יכול', 'release it'):       # the chat leaves it, names it and promises no approval
                        reading = CR.read(sentence, plan_keys=[key], blocked=[key], dismissed=[])
                        self.assertEqual((reading.keys, reading.left), ([], [key]), sentence)
                        self.assertIn('אי אפשר להסיר', CR.say(reading, 'he'))
                        self.assertNotIn('לאשר את התוכנית שוב', CR.say(reading, 'he'))
                else:
                    self.assertIsNone(_reason(key))                                  # not on the list: it has the exit
                    self.assertTrue(CD.releasable(key, [key]))
                    CD.require_dismissible(key, [key])                               # the button's own check
                    for sentence in ('תשחרר', 'תעשה מה שאתה יכול', 'release it'):       # and the chat sentence
                        reading = CR.read(sentence, plan_keys=[key], blocked=[key], dismissed=[])
                        self.assertEqual((reading.action, reading.keys, reading.left), ('remove', [key], []), sentence)

    def test_the_button_is_on_every_row_that_blocks_and_has_an_exit_and_on_no_row_of_the_short_list(self):
        for key in (k for k in EVERY_KEY if k not in INFRASTRUCTURE_KINDS):
            rows = [{'key': key, 'purpose': 'asked'}]
            CD.row_flags(CapabilityRegistry(), rows, [], blocking=[key])
            self.assertEqual(rows[0]['can_dismiss'], key not in CD.not_releasable(), key)

    def test_what_must_stay_while_it_works_has_no_exit_while_it_works(self):
        for key in CD.WHEN_BLOCKING:
            with self.subTest(key=key):
                self.assertFalse(CD.dismissible(key))
                self.assertFalse(CD.releasable(key, []))
                with self.assertRaises(CD.DismissalError) as refused:
                    CD.require_dismissible(key)
                self.assertEqual(refused.exception.code, 'capability_not_dismissible')
                reading = CR.read('תשחרר', plan_keys=[key, 'game.matchmaking'], blocked=['game.matchmaking'], dismissed=[])
                self.assertEqual(reading.keys, ['game.matchmaking'])                 # only what blocks leaves

    def test_the_one_table_holds_only_known_keys_that_are_not_already_free(self):
        self.assertEqual([k for k in CD.WHEN_BLOCKING if k not in EVERY_KEY], [])
        self.assertEqual([k for k in CD.WHEN_BLOCKING if CD.dismissible(k)], [])

    def test_a_block_that_is_about_no_feature_releases_nothing(self):
        """The customer's credit, our own configuration, a missing approval: removing a feature does not answer them, so nothing is offered."""
        for code in ('plan_cannot_authorize_cost', 'qa_budget_denied', 'durable_backend_not_configured', 'cost_quote_unavailable',
                     'approval_state_unavailable', 'brief_stale', 'requirements_invalid', 'image_provider_not_configured'):
            preview = {'blockers': [{'code': code, 'capability_keys': ['integration.payment']}],
                       'infrastructure': [{'kind': 'database', 'required': True}]}
            self.assertEqual(CD.blocking(preview), [], code)
        preview = {'blockers': [{'code': 'cost_quote_unknown', 'capability_keys': ['integration.payment']},
                                {'code': 'infrastructure_outbound_not_configured'}],
                   'infrastructure': [{'kind': 'outbound', 'required': True}, {'kind': 'database', 'required': True}]}
        self.assertEqual(CD.blocking(preview), ['integration.payment', 'outbound'])


class TheSentences(unittest.TestCase):
    BLOCKED = ['outbound', 'game.matchmaking']

    def _read(self, text, blocked=None):
        return CR.read(text, plan_keys=self.BLOCKED, blocked=self.BLOCKED if blocked is None else blocked, dismissed=[])

    def test_every_way_of_saying_it_releases_all_that_blocks(self):
        for text in RELEASES:
            with self.subTest(text=text):
                reading = self._read(text)
                self.assertIsNotNone(reading)
                self.assertEqual((reading.action, sorted(reading.keys), reading.left), ('remove', sorted(self.BLOCKED), []))

    def test_a_question_a_wish_for_the_part_or_another_change_releases_nothing(self):
        for text in NOT_RELEASES:
            with self.subTest(text=text):
                reading = self._read(text)
                self.assertFalse(reading and reading.keys)

    def test_with_nothing_blocked_the_free_sentences_are_not_this_readers_to_answer(self):
        for text in ('תשחרר', 'תעשה מה שאתה יכול', 'עזוב, תבנה', 'תבטל', 'do what you can', 'unblock', 'حرره'):
            self.assertIsNone(self._read(text, blocked=[]), text)


class OnTheRealChat(scheduled.Chat):
    """The conversation supervisor of the app, the real planner and the app's own admission (no model, no network)."""

    def kinds(self):
        return [i['kind'] for i in self.plan()['infrastructure']]

    def test_one_free_sentence_releases_everything_that_blocks_names_it_and_opens_the_approval(self):
        self.start(MANAGED)
        before = self.plan()
        self.assertFalse(before['can_build'])
        self.assertEqual(sorted(CD.blocking(before)), ['database', 'game.matchmaking', 'game.multiplayer', 'object_storage'])
        turn = self.say('תעשה מה שאתה יכול')
        self.assertEqual(sorted(self.dismissed()), ['database', 'game.matchmaking', 'object_storage'])
        for name in ('שמירת מידע מנוהלת', 'אחסון קבצים', 'שידוך שחקנים'):      # what the product is built without, by name
            self.assertIn(name, turn.reply)
        self.assertIn('הסרתי מהתוכנית', turn.reply)
        self.assertIn('לאשר את התוכנית שוב', turn.reply)
        self.assertNotIn('עדיין חסומה', turn.reply)
        after = self.plan()
        self.assertTrue(after['can_build'])
        self.assertEqual(blocker_codes(after), [])
        self.assertEqual([i['kind'] for i in after['infrastructure']], ['database'])      # "build what you can": the built-in database, not the managed one
        self.assertEqual(sorted(x['key'] for x in after['dismissed_capabilities']), ['database', 'game.matchmaking', 'object_storage'])

    def test_the_block_text_is_never_the_answer_to_a_release_sentence(self):
        for sentence in ('תשחרר', 'תבטל', 'תבנה איך שאתה יכול', 'עזוב, תבנה', 'do what you can'):
            with self.subTest(sentence=sentence):
                self.setUp()
                self.start(NEWSLETTER)
                self.assertIn('infrastructure_outbound_not_configured', blocker_codes(self.plan()))
                turn = self.say(sentence)
                self.assertIn('outbound', self.dismissed())
                self.assertNotIn('חסומה', turn.reply.split('\n\n')[0])       # the first thing said is what was removed, not the block again
                self.assertTrue(self.plan()['can_build'])

    def test_a_later_message_does_not_bring_it_back_and_the_way_back_does(self):
        self.start(NEWSLETTER)
        self.say('תשחרר')
        self.assertIn('outbound', self.dismissed())
        self.say('תוסיפו גם עמוד צור קשר עם מפה של המלון')
        self.assertIn('outbound', self.dismissed())
        self.assertNotIn('outbound', investor_app._dismissal_plan_keys(self.h.repo.latest('prj_1')))
        back = self.say('תחזיר את שליחה החוצה')
        self.assertIn('החזרתי לתוכנית: שליחה החוצה', back.reply)
        self.assertNotIn('outbound', self.dismissed())
        self.assertIn('outbound', investor_app._dismissal_plan_keys(self.h.repo.latest('prj_1')))

    def test_the_button_releases_what_blocks_brings_it_back_and_refuses_what_works_and_what_is_no_feature(self):
        self.start(NEWSLETTER)
        rows = {i['kind']: i['can_dismiss'] for i in self.plan()['infrastructure']}
        self.assertEqual((rows['outbound'], rows['database']), (True, False))       # the one that blocks has the button, the one that works has not
        after = self.h.dismiss('outbound')
        self.assertEqual(after['dismissal']['key'], 'outbound')
        self.assertNotIn('outbound', [i['kind'] for i in after['infrastructure']])
        self.assertNotIn('infrastructure_outbound_not_configured', blocker_codes(after))
        back = self.h.dismiss('outbound', 'restore')
        self.assertIn('infrastructure_outbound_not_configured', blocker_codes(back))
        for key in ('database', 'software.build', 'target.web'):
            with self.assertRaises(HTTPException) as refused:
                self.h.dismiss(key)
            self.assertEqual((refused.exception.status_code, refused.exception.detail['error']), (409, 'capability_not_dismissible'), key)

    def test_the_button_on_a_kind_that_has_a_built_in_replacement_leaves_the_built_in_one(self):
        self.start(MANAGED)
        after = self.h.dismiss('database')
        rows = {i['kind']: i for i in after['infrastructure']}
        self.assertEqual(rows['database']['readiness'], 'SELF_CONTAINED')
        self.assertNotIn('infrastructure_database_not_configured', blocker_codes(after))
        self.assertFalse(rows['database']['can_dismiss'])                            # it works now: it stays


# ---- by meaning: the model that already answers in the led chat says only THAT the message means "go on without it" ---------------------
FREE = 'וואלה לא אכפת לי מהמיילים האלה, קדימה נתקדם עם מה שיש'      # no reader of words knows this sentence (TheSentences would not release on it)


class TheModelReadsTheMeaning(unittest.TestCase):
    """The led conversation (OMNI_INTAKE_CONVERSATION=owner_led) on the REAL supervisor turn. The model is a script whose JSON goes through the real
    parser and validator (interpreter.validate_model_output), as in tests/test_led_conversation.py; the admission is a stand-in that reports
    what blocks from the brief's own record, because the led rehearsal supervisor has none. No model, network or paid call."""

    def _run(self, last, said=FREE, blocked=('outbound',)):
        import tests.test_led_conversation as led
        from omni_prod import conversation_rehearsal as R
        from omni_prod.pricing import OWNER_ACCOUNT_ID

        def script(n, message, ctx, brief):
            if message == said:
                return last
            return led.reply('הבנתי, מסעדה בשם הפלפל. איזה סגנון תרצו?') if n == 0 else led.reply('מצוין, אסכם.', ready=True)

        def admission(project_id, row, lang):
            left = [k for k in blocked if k not in CD.dismissed_keys(row.brief)]
            return {'can_build': not left,
                    'blockers': [{'code': f'infrastructure_{k}_not_configured'} if k in INFRASTRUCTURE_KINDS else
                                 {'code': 'cost_quote_unknown', 'capability_keys': [k]} for k in left],
                    'infrastructure': [{'kind': k, 'required': True} for k in left if k in INFRASTRUCTURE_KINDS],
                    'capabilities': [{'key': k, 'purpose': 'asked'} for k in left if k not in INFRASTRUCTURE_KINDS]}
        model = led.LedModel(script)
        with led.T._env('owner_led', **led.ENV):
            sup = R._Supervisor(model)
            sup.admission = admission
            turns = [sup.turn(project_id=led.PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he') for m in (led.SITE, 'תחליטו אתם', said)]
        return turns[-1], CD.dismissed_keys(sup.briefs.latest(led.PROJECT).brief), model.leds[-1]

    def test_the_sentence_is_one_no_reader_of_words_knows(self):
        self.assertIsNone(CR.read(FREE, plan_keys=['outbound'], blocked=['outbound'], dismissed=[]))

    def test_the_models_reading_releases_what_blocks_and_the_removal_is_said_first_by_name(self):
        import tests.test_led_conversation as led
        turn, dismissed, ctx = self._run({**led.reply('בסדר, ממשיכים בלי זה.'), 'release': True})
        self.assertEqual(ctx['blocking'], ['שליחה החוצה (מייל / הודעות)'])      # what the model was told holds the build
        self.assertEqual(dismissed, ['outbound'])
        self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה'), turn.reply)

    def test_the_model_not_saying_it_or_saying_it_as_text_releases_nothing(self):
        import tests.test_led_conversation as led
        for last in (led.reply('הבנתי.'), {**led.reply('הבנתי.'), 'release': False}, {**led.reply('הבנתי.'), 'release': 'true'}):
            turn, dismissed, _ctx = self._run(last)
            self.assertEqual(dismissed, [], last)
            self.assertNotIn('הסרתי מהתוכנית', turn.reply)

    def test_a_question_is_never_a_release_whatever_the_model_says(self):
        import tests.test_led_conversation as led
        turn, dismissed, _ctx = self._run({**led.reply('זה חסום כי אין לנו עדיין שליחה.'), 'release': True}, said='למה המיילים חוסמים את הבנייה?')
        self.assertEqual(dismissed, [])
        self.assertNotIn('הסרתי מהתוכנית', turn.reply)

    def test_the_model_cannot_release_what_is_not_a_feature_and_is_not_told_it_blocks(self):
        import tests.test_led_conversation as led
        turn, dismissed, ctx = self._run({**led.reply('בסדר.'), 'release': True}, blocked=('software.build',))
        self.assertNotIn('blocking', ctx)                                    # nothing that may be released holds the build: the model is not asked
        self.assertEqual(dismissed, [])
        self.assertNotIn('הסרתי מהתוכנית', turn.reply)

    def test_with_nothing_blocked_the_models_flag_changes_nothing(self):
        import tests.test_led_conversation as led
        turn, dismissed, ctx = self._run({**led.reply('בסדר.'), 'release': True}, blocked=())
        self.assertNotIn('blocking', ctx)
        self.assertEqual(dismissed, [])
        self.assertNotIn('הסרתי', turn.reply)


if __name__ == '__main__':
    unittest.main()
