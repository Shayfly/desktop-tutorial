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
import json
import re
import unittest
from unittest.mock import patch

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
    'תשחרר בבקשה', 'תבטל ותבנה', 'תוריד את החסימה', 'release it please',
)
# What must NOT release: a question about the block, a sentence that asks FOR the blocked part, a change to something else, a refusal to
# remove, and words too short to mean it ("תמשיך", "עזוב", "never mind" alone).
NOT_RELEASES = (
    'למה זה חסום?', 'למה זה חסום', 'מה חוסם', 'תבנה את זה', 'אני רוצה את זה', 'אל תבטל', 'לא לבטל את זה', 'תשנה את הצבע לכחול', 'תוסיף תשלום',
    'תבטל את ההזמנה של הלקוח', 'לבטל את ההזמנה', 'תמשיך', 'תבנה', 'עזוב', 'לא משנה', 'תודה', 'כן', 'build it', 'why is it blocked',
    'do not remove it', 'change the title', 'never mind', 'ما الذي يمنع البناء؟',
    # what the product DOES contain, a quote of somebody else's word, a short answer to another question (review of #979)
    'האתר כולל גלריה, טופס ותשלום', 'יש באתר תשלום, מיילים והרשמה', 'הלקוח כתב לי "תבטל" ולא הבנתי למה', 'כתוב שם "תבנה בלי", מה זה אומר',
    'לא', 'כן, פשוטה', 'מובייל', 'גם למובייל', 'the site has payment, mail and sign-in', 'he wrote "cancel" and I did not get it',
)


# A second form of the product beside the one that is built (an app next to a website): it has the exit while the product's own target works.
SECOND_TARGETS = ('target.android.source', 'target.android.build', 'target.ios.source', 'target.ios.build', 'target.desktop.source')


def _reason(key):
    if key in SECOND_TARGETS:
        return None
    return next((why for prefix, why in NOT_A_FEATURE.items() if key == prefix or (prefix.endswith('.') and key.startswith(prefix))), None)


def _blocks(key):
    """`key` blocks a plan whose own product, a website, works (a second target has its exit only there)."""
    return CD.Blocking([key], plan=list(dict.fromkeys(['target.web', key])))


class EveryKeyHasAnExitOrAReason(unittest.TestCase):
    def test_every_key_is_released_while_it_blocks_or_is_on_the_short_list_with_its_reason(self):
        never = CD.not_releasable()
        self.assertEqual(sorted(CD.SECOND_TARGET), sorted(SECOND_TARGETS))
        self.assertEqual(len(never), 21)       # 10 build steps, 8 products, 2 deliveries, the agent's core
        self.assertEqual(CD.unclassified(k for k in EVERY_KEY if k not in INFRASTRUCTURE_KINDS), [])
        self.assertEqual(CD.unclassified_infrastructure(INFRASTRUCTURE_KINDS), [])
        for key in EVERY_KEY:
            with self.subTest(key=key):
                if key in never:
                    self.assertEqual(never[key], _reason(key))                       # on the list, with exactly its reason
                    self.assertFalse(CD.releasable(key, _blocks(key)))
                    with self.assertRaises(CD.DismissalError):
                        CD.require_dismissible(key, _blocks(key))
                    for sentence in ('תשחרר', 'תעשה מה שאתה יכול', 'release it'):       # the chat leaves it, names it and promises no approval
                        reading = CR.read(sentence, plan_keys=list(_blocks(key).plan), blocked=_blocks(key), dismissed=[])
                        self.assertEqual((reading.keys, reading.left), ([], [key]), sentence)
                        self.assertIn('אי אפשר להסיר', CR.say(reading, 'he'))
                        self.assertNotIn('לאשר את התוכנית שוב', CR.say(reading, 'he'))
                else:
                    self.assertIsNone(_reason(key))                                  # not on the list: it has the exit
                    self.assertTrue(CD.releasable(key, _blocks(key)))
                    CD.require_dismissible(key, _blocks(key))                               # the button's own check
                    for sentence in ('תשחרר', 'תעשה מה שאתה יכול', 'release it'):       # and the chat sentence
                        reading = CR.read(sentence, plan_keys=list(_blocks(key).plan), blocked=_blocks(key), dismissed=[])
                        self.assertEqual((reading.action, reading.keys, reading.left), ('remove', [key], []), sentence)

    def test_the_button_is_on_every_row_that_blocks_and_has_an_exit_and_on_no_row_of_the_short_list(self):
        for key in (k for k in EVERY_KEY if k not in INFRASTRUCTURE_KINDS):
            rows = [{'key': key, 'purpose': 'asked'}]
            CD.row_flags(CapabilityRegistry(), rows, [], blocking=_blocks(key))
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
        for name in ('אחסון קבצים', 'שידוך שחקנים'):      # what the product is built without, by name
            self.assertIn(name, turn.reply)
        self.assertIn('הסרתי מהתוכנית', turn.reply)
        # the database is not gone: the managed service is released and the product keeps its own (never "removed": review of #979, blocker 2)
        self.assertIn('שחררתי את השירות המנוהל של מסד הנתונים: מה שהמוצר צריך מזה נבנה בתוך המוצר עצמו', turn.reply)
        self.assertNotIn('שמירת מידע מנוהלת,', turn.reply.split('.')[0])
        self.assertIn('לאשר את התוכנית שוב', turn.reply)
        self.assertNotIn('עדיין חסומה', turn.reply)
        after = self.plan()
        self.assertTrue(after['can_build'])
        self.assertEqual(blocker_codes(after), [])
        self.assertEqual([i['kind'] for i in after['infrastructure']], ['database'])      # "build what you can": the built-in database, not the managed one
        self.assertEqual(sorted(x['key'] for x in after['dismissed_capabilities']), ['database', 'game.matchmaking', 'object_storage'])

    def test_the_block_message_stores_its_list_and_a_pointing_form_right_after_it_releases_exactly_that_list(self):
        """D2 of the review of e166ec58 on the app's own chat: "זה" is the list the previous assistant turn STORED. The block message stores
        it; an ordinary answer stores nothing, and after it the same words release nothing."""
        def stored():
            last = [m for m in self.store.messages_for('prj_1', limit=4) if m['role'] == 'assistant'][-1]
            return {k: v for k, v in (last.get('interpretation') or {}).items() if k in ('release_offer', 'release_asked', 'released')}
        blocks = ['game.matchmaking', 'game.multiplayer', 'outbound']
        for said in ('תבנה בלי זה', 'בלי זה', 'לא צריך', 'עזוב', 'תוריד את זה', 'forget it'):
            with self.subTest(said=said):
                self.setUp()
                self.start(NEWSLETTER)
                self.assertEqual(stored(), {'release_offer': blocks})            # the block message itself: its list, and no mark of a question
                self.say('כמה זה עולה')
                self.assertEqual(stored(), {})                                    # an ordinary answer stores nothing
                self.say(said)
                # after an ordinary answer: what main lets go by these words goes as on main; the mail, which only this change releases, stays
                self.assertEqual(self.dismissed(), ['game.matchmaking'] if said in ('תבנה בלי זה', 'בלי זה', 'לא צריך', 'תוריד את זה') else [])
                for _ in range(3):                                               # said again: the mail leaves only by a list stored for it
                    before = stored()
                    turn = self.say(said)
                    if 'outbound' in self.dismissed():
                        self.assertIn('outbound', before.get('release_offer') or [])
                        break
                self.assertEqual(sorted(self.dismissed()), ['game.matchmaking', 'outbound'])
                self.assertIn('הסרתי מהתוכנית', turn.reply.split('\n\n')[0])
        self.setUp()
        self.start(NEWSLETTER)
        self.say('כן')                                                            # the block message asked nothing: a "כן" answers nothing
        self.assertEqual(self.dismissed(), [])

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


MAIL = 'אתר למספרה בשם גזית: גלריה וטופס להזמנת תור. בלי הרשמה למבקרים. שליחת ניוזלטר שבועי במייל ללקוחות.'
LEADS = 'אתר לקליניקת פיזיותרפיה בחיפה בשם תנועה: דף בית, שירותים וטופס יצירת קשר עם שם וטלפון. בלי הרשמה למבקרים. הפניות נשמרות ב-Postgres מנוהל.'
LOGIN = 'מערכת לניהול לקוחות של מוסך: רשימת לקוחות, הזמנות עבודה וכניסה עם סיסמה לעובדים. הנתונים נשמרים ב-Postgres מנוהל.'
# the owner's brief said "מותאם למובייל" about a website and got an Android app in the plan; the word matching is fixed elsewhere (#956), so the
# brief here asks for the app in so many words: the app is still what we do not build, and still needs its exit
MOBILE = 'אתר לחדר כושר בשם פיט וגם אפליקציית אנדרואיד למתאמנים: מערכת שעות, מחירון וטופס יצירת קשר. בלי הרשמה.'
FLOWERS = 'חנות פרחים בשם ורד בתל אביב, טלפון 03-5551234: קטלוג זרים, עגלה ותשלום באשראי. בלי הרשמה.'


class WhatTheReviewFound(scheduled.Chat):
    """The cases of the review of #979 and the owner's own briefs, on the real chat, the real planner and the real build prompt."""

    def contract(self):
        from omni_prod import discovery as d
        from omni_prod.product_architect import ProductArchitect
        prompt = d.build_prompt(self.h.repo.latest('prj_1').brief)[0]
        return prompt, ProductArchitect().compile(prompt, project_id='x', contract_version=1).to_dict()

    def test_released_sending_out_leaves_no_mail_in_the_contract(self):
        self.start(MAIL)
        self.assertIn('email', self.contract()[1]['required_integrations'])
        self.say('תשחרר')
        self.assertIn('outbound', self.dismissed())
        prompt, contract = self.contract()
        self.assertEqual(contract['required_integrations'], [])        # the build is not asked for the mail step it was told not to build
        self.assertNotIn('outbound', [i['kind'] for i in contract['infrastructure']])
        self.assertTrue(self.plan()['can_build'])

    def test_a_released_managed_service_is_built_inside_the_product_and_nobody_is_told_it_is_gone(self):
        # the customer keeps the visitors' details: since #1023 a site that keeps none is not asked for the managed sign-in at all
        with patch.dict(scheduled.CHAT_ANSWERS, {'personal_data': 'yes', 'access_scope': 'internal_link'}):
            self.start(LEADS)
        turn = self.say('תשחרר')
        self.assertEqual(sorted(self.dismissed()), ['auth_session', 'database'])
        said = turn.reply.split('\n\n')[0]
        # the WHOLE reply and the summary: the same turn said "released, built inside" and then "removed, not built" (second review, 1)
        from omni_prod import discovery as d
        for false in ('הסרתם מהתוכנית', 'התחברות הסרת', 'לא ייבנה'):
            self.assertNotIn(false, turn.reply)
        self.assertEqual(turn.reply.count('השירות המנוהל של ההתחברות שוחרר לבקשתכם'), 1)
        self.assertEqual(turn.reply.count('השירות המנוהל של מסד הנתונים שוחרר לבקשתכם'), 1)
        listed = json.dumps(d.summary(self.h.repo.latest('prj_1').brief, 'he'), ensure_ascii=False)
        self.assertNotIn('שמירת מידע מנוהלת', listed)
        self.assertNotIn('"התחברות"', listed)
        self.assertIn('שחררתי את השירות המנוהל של ההתחברות, מסד הנתונים', said)
        self.assertIn('נבנה בתוך המוצר עצמו', said)
        self.assertNotIn('הסרתי מהתוכנית', said)
        prompt, contract = self.contract()
        self.assertIn('Built inside the product itself, with no managed service (the customer released the managed one): '
                      'sign-in and sessions, the database.', prompt)
        self.assertFalse([line for line in prompt.splitlines() if line.startswith('Removed by the customer') and 'sign-in' in line])
        self.assertEqual({i['kind']: i['connection_mode'] for i in contract['infrastructure']},
                         {'database': 'SELF_CONTAINED', 'auth_session': 'SELF_CONTAINED'})

    def test_the_built_in_kinds_are_the_ones_the_planner_can_build_inside_the_product(self):
        from omni_prod.product_architect import SELF_CONTAINED_WEB_V1
        self.assertEqual(sorted(CD.BUILT_IN), sorted(r.kind for r in SELF_CONTAINED_WEB_V1.requirements))

    def test_no_approval_is_promised_while_something_else_still_holds_the_build(self):
        self.start(LOGIN)        # sign-in for the workers is asked for, and is not built here at all: releasing the managed services does not open it
        turn = self.say('תשחרר')
        said = turn.reply.split('\n\n')[0]
        self.assertIn('הבנייה עדיין לא נפתחה', said)
        self.assertNotIn('לאשר את התוכנית שוב', said)
        self.assertNotIn('approve_spec', [a['type'] for a in turn.actions])

    def test_one_plan_more_is_computed_only_to_check_the_promise(self):
        self.start(MAIL)
        sup, calls = self._sup(), []
        real = sup.admission
        sup.admission = lambda *a, **k: calls.append(a) or real(*a, **k)
        self.assertIsNotNone(sup._chat_removal('prj_1', self.account, self.h.repo.latest('prj_1'), 'תשחרר', 'he'))
        self.assertEqual(len(calls), 2)

    def test_the_words_about_sign_in_itself_go_to_the_sign_in_question(self):
        for sentence in ('בלי הרשמה', 'בלי התחברות'):
            with self.subTest(sentence=sentence):
                self.setUp()
                self.start(LOGIN)
                turn = self.say(sentence)
                self.assertEqual(self.dismissed(), [])
                self.assertNotIn('הסרתי', turn.reply)
                self.assertNotIn('שחררתי', turn.reply)
                self.assertIn('מה נכון?', turn.reply)        # the question about sign-in itself, as before this change

    def test_an_app_asked_beside_a_website_is_released_and_the_chat_says_what_is_built_instead(self):
        self.start(MOBILE)
        before = self.plan()
        self.assertEqual(list(CD.blocking(before)), ['target.android.source'])
        row = {c['key']: c for c in before['capabilities']}
        self.assertTrue(row['target.android.source']['can_dismiss'])
        self.assertFalse(row['target.web']['can_dismiss'])
        turn = self.say('תעשה מה שאתה יכול')
        self.assertIn('הסרתי מהתוכנית: אפליקציית אנדרואיד', turn.reply)
        self.assertIn('במקום זה נבנה אתר שנפתח בדפדפן', turn.reply.split('\n\n')[0])
        self.assertIn('את אפליקציית אנדרואיד הסרתם מהתוכנית, ולכן זה לא ייבנה. במקום זה נבנה אתר שנפתח בדפדפן', turn.reply)   # in the spec they approve
        self.assertIn('לאשר את התוכנית שוב', turn.reply)
        after = self.plan()
        self.assertTrue(after['can_build'])
        self.assertEqual([c['key'] for c in after['capabilities'] if c['key'].startswith('target.')], ['target.web'])
        self.say('תוסיפו עמוד על המאמנים')
        self.assertEqual(self.dismissed(), ['target.android.source'])
        self.assertTrue(self.plan()['can_build'])
        with self.assertRaises(HTTPException) as refused:       # the website is the product: no button takes it
            self.h.dismiss('target.web')
        self.assertEqual(refused.exception.detail['error'], 'capability_not_dismissible')

    def test_a_second_target_alone_in_the_plan_is_the_product_and_stays(self):
        for key in CD.SECOND_TARGET:
            alone = CD.Blocking([key], plan=['software.build', key])
            beside = CD.Blocking([key], plan=['software.build', 'target.web', key])
            both = CD.Blocking([key, 'target.web'], plan=['target.web', key])
            self.assertFalse(CD.releasable(key, alone), key)
            self.assertFalse(CD.releasable(key, [key]), key)             # a plain list knows no plan: refused
            self.assertFalse(CD.releasable(key, both), key)              # the product's own target does not work either
            self.assertTrue(CD.releasable(key, beside), key)
            self.assertFalse(CD.releasable('target.web', beside))

    def test_the_planner_honours_exactly_what_the_record_may_hold(self):
        from omni_prod.build_readiness import excludable
        from omni_prod.semantic_capabilities import overrides
        for key in sorted(k for k in CD.DECISIONS):
            got = overrides([{'key': key, 'decision': 'not_required', 'customer': True, 'dismissed': True}], prompt='אתר')
            if key in CD.not_releasable():
                if not excludable(key):       # (the unpriced gate's own "build without it" is another record, as on main)
                    self.assertNotIn(key, got, key)                          # a build step or the product itself never leaves by the record
            elif key in CD.WHEN_BLOCKING or key in CD.SECOND_TARGET:
                self.assertEqual(got.get(key), 'not_required', key)          # released while it blocked: the next plan does not bring it back

    def test_an_answer_to_an_open_question_is_not_a_release(self):
        from omni_prod import discovery as d
        sup = self._sup()
        sup.turn(project_id='prj_1', account_id=self.account, message=MAIL.replace(' בלי הרשמה למבקרים.', ''), lang='he')
        row = self.h.repo.latest('prj_1')
        if row is not None and not row.complete:                             # a question is open: the short answer belongs to it
            self.assertIsNone(sup._chat_removal('prj_1', self.account, row, 'לא צריך', 'he'))
        turn = self.say('לא צריך')
        self.assertEqual(self.dismissed(), [])
        self.assertNotIn('הסרתי', turn.reply)

    def at_the_question(self, brief):
        """The non-led chat at "this is not available yet; build without it?" (the real supervisor, planner and admission)."""
        sup = self._sup()
        turn = sup.turn(project_id='prj_1', account_id=self.account, lang='he', message=brief)
        for _ in range(8):
            ids = [q.id for q in turn.questions]
            if not ids or ids == ['unavailable']:
                break
            q = turn.questions[0]
            turn = sup.turn(project_id='prj_1', account_id=self.account, lang='he', answers={q.id: q.options[0].value if q.options else 'כן'})
        self.assertEqual(([q.id for q in turn.questions], turn.blocked), (['unavailable'], ['integration: payments']))

    def left_out(self):
        from omni_prod import discovery as d
        return d.customer_exclusions(self.h.repo.latest('prj_1').brief)

    def test_a_release_sentence_at_the_build_without_it_question_is_its_answer_and_says_so_by_name(self):
        for sentence in ('תשחרר', 'תבטל', 'תעשה מה שאתה יכול', 'עזוב, תבנה', 'release it', 'תשחרר בבקשה'):
            with self.subTest(sentence=sentence):
                self.setUp()
                self.at_the_question(FLOWERS)
                turn = self.say(sentence)
                self.assertEqual(self.left_out(), ['integration.payment'])
                self.assertTrue(turn.reply.startswith('בסדר, בונים בלי זה: תשלום באתר לא ייבנה.'), turn.reply)
                self.assertNotIn('עוד לא קיבלתי תשובה', turn.reply)
                self.assertFalse(turn.blocked)

    def test_a_question_or_a_wish_at_that_question_is_asked_again(self):
        for sentence in ('למה זה חסום', 'אני רוצה תשלום', 'אל תבטל'):
            with self.subTest(sentence=sentence):
                self.setUp()
                self.at_the_question(FLOWERS)
                turn = self.say(sentence)
                self.assertEqual(self.left_out(), [])
                self.assertEqual(turn.blocked, ['integration: payments'])
                self.assertNotIn('לא ייבנה', turn.reply)

    def test_one_release_takes_the_payment_and_the_mail_and_opens_the_approval(self):
        self.at_the_question(FLOWERS + ' וגם שליחת ניוזלטר שבועי במייל ללקוחות.')
        turn = self.say('תשחרר')
        self.assertEqual((self.left_out(), self.dismissed()), (['integration.payment'], ['outbound']))
        said = turn.reply.split('\n\n')[0]
        self.assertTrue(said.startswith('בסדר, בונים בלי זה: תשלום באתר לא ייבנה. הסרתי מהתוכנית: שליחה החוצה'), said)
        self.assertIn('לאשר את התוכנית שוב', said)
        self.assertNotIn('עדיין לא נפתחה', said)
        plan = self.plan()
        self.assertTrue(plan['can_build'])
        self.assertEqual(blocker_codes(plan), [])

    def test_the_words_keep_one_part_and_release_the_other_without_a_model(self):
        both = ['outbound', 'integration.payment']
        for sentence in ('תשחרר את המיילים אבל תשאיר תשלום', 'תבטל את הניוזלטר בלבד', 'תשחרר את המיילים', 'release the emails only',
                         'תשחרר אבל תשאיר תשלום', 'release it but keep the payment'):
            reading = CR.read(sentence, plan_keys=both, blocked=both, dismissed=[], own=both)
            self.assertEqual((reading.action, reading.keys, reading.still), ('remove', ['outbound'], ['integration.payment']), sentence)
        back = CR.read('תחזיר את שליחת מיילים', plan_keys=[], blocked=[], dismissed=['outbound', 'integration.email'])
        self.assertEqual(back.keys, ['integration.email'])

    def test_at_the_payment_question_the_mail_goes_and_the_payment_is_still_asked(self):
        self.at_the_question(FLOWERS + ' וגם שליחת ניוזלטר שבועי במייל ללקוחות.')
        turn = self.say('תשחרר את המיילים אבל תשאיר תשלום')
        self.assertEqual((self.left_out(), self.dismissed()), ([], ['outbound']))
        self.assertNotIn('עוד לא קיבלתי תשובה', turn.reply)
        self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה'), turn.reply)
        self.assertIn('עדיין חסומה בגלל תשלום באתר', turn.reply)
        self.assertEqual(turn.blocked, ['integration: payments'])

    def test_at_the_payment_question_a_pointing_form_answers_what_the_question_named_and_only_that(self):
        """The review of 6f235d76, 1: the question names the payment and offers "בלי זה". At that head "בלי זה", "תבנה בלי זה" and "לא צריך"
        also took the mail, which main does not (on main sending out is never removed). The answer leaves out the payment; the mail is
        said as the next block, by its name; "תשחרר" is the word for everything that blocks (the test above)."""
        for sentence in ('בלי זה', 'תבנה בלי זה', 'לא צריך', 'תבנו בלי זה', 'build without it', 'תוריד את זה', 'תוריד את זה ותתחיל', 'עזוב את זה',
                         'עזוב את זה ותתחיל לבנות'):
            with self.subTest(sentence=sentence):
                self.setUp()
                self.at_the_question(FLOWERS + ' וגם שליחת ניוזלטר שבועי במייל ללקוחות.')
                turn = self.say(sentence)
                self.assertEqual((self.left_out(), self.dismissed()), (['integration.payment'], []))
                self.assertTrue(turn.reply.startswith('בסדר, בונים בלי זה: תשלום באתר לא ייבנה.'), turn.reply)
                self.assertNotIn('הסרתי מהתוכנית', turn.reply)
                self.assertIn('בלי שליחה החוצה (מייל / הודעות) אי אפשר לבנות', turn.reply)
                self.assertNotIn('עוד לא קיבלתי תשובה', turn.reply)

    def test_no_problem_is_not_a_release_at_the_payment_question_or_anywhere(self):
        both = ['outbound', 'integration.payment']
        for sentence in ('בלי בעיה', 'אין בעיה', 'no problem'):
            self.assertIsNone(CR.read(sentence, plan_keys=both, blocked=both, dismissed=[], own=both), sentence)
            self.setUp()
            self.at_the_question(FLOWERS + ' וגם שליחת ניוזלטר שבועי במייל ללקוחות.')
            self.say(sentence)
            self.assertEqual(self.dismissed(), [], sentence)
        self.assertEqual(CR.read('תבנה בלי הבעיה הזאת', plan_keys=both, blocked=both, dismissed=[], own=both).keys, both)      # "the problem" still is

    def test_the_approval_button_is_promised_only_in_a_reply_that_has_it(self):
        self.at_the_question(FLOWERS + ' וגם דוח שבועי למנהל.')
        turn = self.say('תשחרר')
        said = turn.reply.split('\n\n')[0]
        self.assertTrue(said.startswith('בסדר, בונים בלי זה: תשלום באתר לא ייבנה.'), said)
        has_button = any(a.get('type') == 'approve_spec' for a in turn.actions)
        self.assertEqual('הכפתור למטה' in turn.reply, has_button, turn.reply)

    def test_the_whole_name_of_one_part_brings_back_that_part_alone(self):
        both = ['auth_session', 'integration.oauth']
        for sentence in ('bring back sign-in', 'תחזיר את התחברות', 'תחזיר את ההתחברות'):
            self.assertEqual(CR.read(sentence, plan_keys=[], blocked=[], dismissed=both).keys, ['auth_session'], sentence)
        from omni_prod.build_readiness import display_name
        for sentence in ('bring back ' + display_name('integration.oauth', 'en'), 'תחזיר את ' + display_name('integration.oauth', 'he')):
            self.assertEqual(CR.read(sentence, plan_keys=[], blocked=[], dismissed=both).keys, ['integration.oauth'], sentence)

    def test_every_name_the_chat_shows_is_read_back(self):
        from omni_prod.build_readiness import display_name
        for key in list(CD.WHEN_BLOCKING) + list(CD.SECOND_TARGET):
            plan = ['target.web', key]
            blocked = CD.Blocking([key], plan=plan)
            for lang, without, back in (('he', 'בלי {}', 'תחזיר את {}'), ('en', 'without {}', 'bring back {}')):
                name = display_name(key, lang)
                with self.subTest(key=key, lang=lang):
                    restored = CR.read(back.format(name), plan_keys=['target.web'], blocked=[], dismissed=[key])
                    self.assertEqual((restored.action, restored.keys), ('restore', [key]), name)      # the sentence the chat itself prints
                    removed = CR.read(without.format(name), plan_keys=plan, blocked=blocked, dismissed=[])
                    if key in CR.NOT_BY_NAME:
                        self.assertIsNone(removed, name)                     # sign-in's own words belong to the sign-in question
                    else:
                        self.assertIn(key, removed.keys, name)


# ---- by meaning: the model that already answers in the led chat says only THAT the message means "go on without it" ---------------------
FREE = 'וואלה לא אכפת לי מהמיילים האלה, קדימה נתקדם עם מה שיש'      # no reader of whole sentences knows this one (TheSentences would not release on it)
MEANT = 'המיילים פחות דחופים, נתקדם'      # no without/remove word at all: only the model's reading makes it a release


# The table was written before the code (third review of #979): what the customer's own words allow when the led model says "release".
# Mail and payment both hold the build. M = the mail goes, P = the payment goes, '' = nothing goes whatever the model says.
M, P = 'outbound', 'integration.payment'
# ONE table (the reviews of 992b9a27 and ac27c2b5): (sentence, the parts that leave, the parts the one question asks about), with the mail and
# the payment holding the build and no question stored. What LEAVES is the same for the model's flag true, false and missing: only a
# message that is a release order from its first word to its last removes anything. A fourth item gives the question with the flag TRUE
# where the model's reading adds one. A wrong removal is impossible by construction; one more question is the price.
RELEASED = (
    # the sixth row of the review of e166ec58: said in the customer's own way, by name
    ('כבר אמרתי בלי תשלום', [P], []),
    ('עכשיו בלי תשלום', [P], []),
    ('אין לי צורך בתשלום', [P], []),
    ('take out the payment', [P], []),
    ('get rid of the emails', [M], []),
    ('תורידי את התשלום', [P], []),
    ('תשחרר הכל, תשאיר את התשלום', [M], []),
    ('לא אכפת לי, תוריד את המיילים', [M], []),
    ("I don't care, drop the emails", [M], []),
    ('אני רוצה את האתר בלי המיילים', [M], []),
    ('I want the site without the emails', [M], []),
    ('עזוב את הדוא"ל, נתקדם', [M], []),
    ('can you just build it without the emails', [M], []),
    ('תשחרר את המיילים אבל תשאיר תשלום', [M], []),
    ('תבטל את הניוזלטר בלבד', [M], []),
    ('תעשה מה שאתה יכול', [M, P], []),
    ('לא צריך את המיילים', [M], []),
    ('drop the newsletter, keep the payment', [M], []),
    ('skip whatever is blocking', [M, P], []),
    ("I don't need online payment", [P], []),
    ('build it without online payment and without the emails', [M, P], []),
    ('תוותר על התשלום באתר', [P], []),
    ('forget the emails for now', [M], []),
    ('please remove the newsletter', [M], []),
    ('תבנה מה שאפשר', [M, P], []),
    ('תשחרר', [M, P], []),
    ('could you drop the payment please', [P], []),
    ('תשאיר את התשלום ותוריד את המיילים', [M], []),
    ('תוריד את המיילים ותשאיר את התשלום', [M], []),
    ('תוריד את הדוא"ל וזהו תתחיל לבנות', [M], []),
    ('go ahead without the payment part', [P], []),
    ('no emails please just build it', [M], []),
    ('תוריד לי את התשלום ותתחיל לבנות את האתר', [P], []),
    ('נו תוריד כבר את המיילים האלה ותתקדם', [M], []),
    ('לא רוצה מיילים ולא תשלום', [M, P], []),
    ('תוריד את המיילים ואת התשלום', [M, P], []),
    ('drop the emails and the payment', [M, P], []),
    ('בלי מיילים ותשלום', [M, P], []),
    ('תוריד את התשלום', [P], []),
    ('תשחרר הכל ותבנה', [M, P], []),
    ('בלי מיילים ובלי תשלום', [M, P], []),
    ('תוריד מיילים תשאיר תשלום', [M], []),
    ('לא רוצה מיילים', [M], []),
    ('תסיר את המיילים בבקשה', [M], []),
    ('אוקיי תוריד את התשלום ותמשיך', [P], []),
    ('drop the newsletter, but keep the payment', [M], []),
    ('no emails and no payment', [M, P], []),
)
# asked in one question, nothing changes: a part named beside a release word in a message that is not a whole order, or the model's reading
ASKED = (
    # the review of 6f235d76: "שניהם" and "הכל" after another verb than "תשחרר" point; with nothing stored they are asked
    ('תוריד את שניהם', [], [M, P]),
    ('remove both', [], [M, P]),
    ('תמחק הכל', [], [M, P]),
    ('תוריד הכל', [], [M, P]),
    # a part named beside the product and "בלי", and "forget the payment": asked once, never silence (item 6)
    ('תבנה לי את האתר בלי תשלום', [], [P]),
    ('אני רוצה אתר בלי תשלום', [], [P]),
    ('תשכח מהתשלום', [], [P]),
    ('build the site without payments', [], [P]),
    # the message says more than the removal: asked, and the question says the rest did not go in (item 5)
    ('תוריד את התשלום ותוסיף גלריה', [], [P]),
    # the review of c419bfda: after the question these took the payment. They are asked, with or without a stored question, never taken
    ('לא אמרתי להוריד את התשלום', [], [P]),
    ('לא, אני לא רוצה אתר בלי תשלום', [], [P]),
    ('אסור לך להוריד את התשלום', [], [P]),
    ('I never said to drop the payment', [], [P]),
    ('עוד לא החלטתי אם להוריד את התשלום', [], [P]),
    ('אם תוריד את התשלום אני עוזב', [], [P]),
    ('remove the payment from the menu', [], [P]),
    ('לא, רק תוריד את התשלום מהתפריט', [], [P]),
    ('תוריד את התשלום יאללה', [], [P]),
    ('תוציא את התשלום יאללה', [], [P]),
    ('אני רוצה להוריד את התשלום', [], [P]),
    # a pointing form beside a build word, with nothing stored: asked, never dropped (D2)
    ('לא משנה, תמשיך בלי זה', [], [M, P]),
    ('just go ahead without them', [], [M, P]),
    ('עזוב את זה ותתחיל לבנות', [], [M, P]),
    ('תוריד את זה ותתחיל', [], [M, P]),
    ('עזוב, תבנה', [], [M, P]),
    ('תבנה בלי זה', [], [M, P]),
    ('תבנה בלי', [], [M, P]),
    ('build without it', [], [M, P]),
    ('עזוב תמשיך', [], [M, P]),
    ('forget it, continue', [], [M, P]),
    # a slip of the hand or a spoken form with a removal word and a part's name: asked (D6)
    ('תוריד את התשלומ', [], [P]),
    ('אני לא צריך שום תשלום', [], [P]),
    ('תוציא מייל', [], [M]),
    ('תוציא את התשלום', [], [P]),            # "תוציא" is also "send out": asked, not taken
    ('אפשר בלי המיילים?', [], [M]),
    ('תשאיר את הלוגו, מחר תוריד את המיילים', [], [M]),
    ('תוריד את התשלום?', [], [P]),
    ('מחר תוריד את המיילים ואת התשלום', [], [M, P]),
    ('אל תבטל את ההזמנה, תוריד את המיילים מחר', [], [M]),
    ('וואלה לא אכפת לי מהמיילים האלה, קדימה נתקדם עם מה שיש', [], [M]),
    ('אפשר לבנות בלי התשלום באתר?', [], [P]),
    ('תוריד את המיילים, את התשלום אני חייב', [], [M]),
    ('release everything except the payment', [], [M]),
    ('תשחרר הכל חוץ מהמיילים', [], [P]),
    ('המיילים האלה סתם, אז פשוט תוריד אותם', [], [M]),
    ('תשלום לא צריך מיילים כן', [], [P]),
    ('תוריד את זה, את התשלום אני חייב', [], [M]),
    ('drop it, the payment is important to me', [], [M]),
    ('אפשר בלי תשלום?', [], [P]),
    ('הלקוחות יכולים לבטל את התשלום תוך 14 יום', [], [P]),
    ('תוריד את התשלום מהתפריט', [], [P]),
    ('לא צריך מיילים מעוצבים', [], [M]),
    ('בלי תשלום מראש', [], [P]),
    ('אפשר להוריד את המיילים?', [], [M]),
    ('can we drop the payment?', [], [P]),
    ('המיילים לא צריכים להיות מעוצבים', [], [M]),
    ('תשחרר אבל לא את התשלום', [], [M]),
    ('remove it, not the payment', [], [M]),
    ('תשחרר הכל אבל לא תשלום', [], [M]),
    ('תוריד הכל, תשלום זה קריטי', [], [M]),
    ('drop everything but the payment', [], [M]),
    ('תוריד הכל חוץ מהאשראי', [], [M]),
    ('אני לא רוצה אתר בלי תשלום', [], [P]),
    ('לא אמרתי תוריד את התשלום', [], [P]),
    ('תגיד לי אם תוריד את התשלום', [], [P]),
    ('תוריד את המיילים לא את התשלום', [], [M]),
    ('תוריד את המיילים ולא את התשלום', [], [M]),
    ('מחר תוריד את המיילים', [], [M]),
    ('אולי תוריד את התשלום', [], [P]),
)
# ordinary sentences: nothing leaves and nothing is asked, whatever the model's flag says
NOTHING = (
    ('אל תבנו בלי התשלום', [], []),                       # "do not build without" keeps it (review of 6f235d76)
    ("don't build without the payment", [], []),
    # ordinary words the led model once flagged as a release: its flag asks nothing and removes nothing
    ('המיילים פחות דחופים, נתקדם', [], []),
    ('בוא נתקדם', [], []),
    ('התשלום יהיה בביט', [], []),
    ('המיילים פחות דחופים', [], []),
    ('שהלקוחות יקבלו מייל אישור אחרי הזמנה', [], []),
    # a pointing form alone, with nothing stored, is no release and no question: the normal turn answers it (D2)
    ('עזוב את זה', [], []),
    ('תוריד את זה', [], []),
    ('עזוב, תבנה בלי שני הדברים האלה', [], []),
    ('המיילים לא חשובים לי כרגע', [], []),
    ('בוא נתקדם, נוותר על זה', [], []),
    ('אני רוצה תשלום בלי מיילים', [], []),
    ('אפשר בלי זה?', [], []),
    ('לא את המיילים את התשלום תוריד', [], []),
    ('לא עזוב את זה', [], []),
    ('בלי זה', [], []),
    ('לא צריך', [], []),
    ('עזוב', [], []),
    ('forget it', [], []),
    ('לא צריך את זה', [], []),
    ('אני רוצה תשלום', [], []),
    ('אני רוצה מיילים', [], []),
    ('תשאיר את המיילים', [], []),
    ('keep the emails', [], []),
    ('אז למה זה חסום', [], []),
    ('למה זה חסום', [], []),
    ('why is it blocked', [], []),
    ('אל תבטל את המיילים, אני רוצה אותם', [], []),
    ('הוא כתב לי "תבטל" ולא הבנתי', [], []),
    ("don't remove the emails", [], []),
    ('I need the emails', [], []),
    ('what is blocking?', [], []),
    ('מה חוסם את הבנייה', [], []),
    ('אני חייב את התשלום באתר', [], []),
    ('do not cancel anything', [], []),
    ('מתי זה יהיה מוכן', [], []),
    ('how much does it cost without the emails?', [], []),
    ('תוסיף גם דוח שבועי במייל', [], []),
    ('I would like to keep both', [], []),
    ('לא לבטל', [], []),
    ('the emails are important to me', [], []),
    ('המיילים חשובים לי', [], []),
    ('is the payment included?', [], []),
    ('אני לא רוצה לוותר על המיילים', [], []),
    ('please add a newsletter', [], []),
    ('מה זה אומר שליחה החוצה', [], []),
    ('never remove the payment', [], []),
    ('תשאיר הכל כמו שזה', [], []),
    ('תוריד את התמונה מלמעלה', [], []),
    ('תבטל את הכפתור האדום ותשאיר את המיילים', [], []),
    ('remove the pink background and make the emails look nicer', [], []),
    ('הלקוח צריך לבטל הזמנה ולקבל על זה מייל', [], []),
    ('leave the emails in', [], []),
    ('אני לא מוותר על התשלום', [], []),
    ('בלי מיילים אין לי מה לעשות עם האתר הזה', [], []),
    ('תסביר לי מה חוסם', [], []),
    ('כן', [], []),
    ('כן, כחול', [], []),
    ('תודה', [], []),
    ('לא', [], []),
    ('יש לי לוגו', [], []),
    ('ok', [], []),
    ('בלי בעיה', [], []),
    ('שיקבלו מייל בלי פרסומות', [], []),
    ('אני לא רוצה שהמיילים יגיעו לספאם', [], []),
    ('זה לא יעבוד בלי מיילים', [], []),
    ('תשלום בלי עמלות', [], []),
    ('payment without registration', [], []),
    ('תעשה את הכותרת יותר גדולה', [], []),
    ('אני רוצה רקע כחול', [], []),
    ('תוסיף עמוד צור קשר', [], []),
    ('כמה זה עולה', [], []),
    ('תודה רבה', [], []),
    ('הלוגו שלי ירוק', [], []),
    ('תשנה את הצבע של הכפתור', [], []),
    ('make the logo bigger', [], []),
    ('I like it', [], []),
    ('בלי תמונות בעמוד הראשי', [], []),
    ('תוריד את הפונט הזה', [], []),
    ('no pink please', [], []),
    ('אין לי בעיה עם זה', [], []),
    ('זה בסדר גמור', [], []),
    ('אין בעיה', [], []),
    ('תוריד את זה מהתפריט', [], []),
    ('remove the second photo', [], []),
    ('אני צריך גם עמוד אודות', [], []),
    ('השם של העסק הוא הפלפל', [], []),
    ('פגישת ייעוץ ראשונה ללא תשלום', [], []),
    ('שיעור ניסיון בלי תשלום', [], []),
    ('לא הגיוני חנות בלי תשלום', [], []),
    ('בטופס לא צריך מייל', [], []),
    ('כניסה ללא תשלום', [], []),
    ('משלוח בלי תשלום', [], []),
)
LED_TABLE = RELEASED + ASKED + NOTHING
# (sentence, what leaves) when the previous assistant message stored the question about the mail and the payment: a yes in any normal form
# releases exactly those parts, whatever the flag says; anything else is read as it always is
TO_THE_QUESTION = (('כן', [M, P]), ('yes please', [M, P]), ('יאללה', [M, P]), ('כן תתחיל', [M, P]), ('yes go', [M, P]), ('כן בבקשה', [M, P]),
                   ('בסדר', [M, P]), ('כן, כחול', []), ('תודה', []), ('לא', []), ('יש לי לוגו', []), ('no', []), ('לא, תשאיר', []),
                   ('לא עזוב את זה', []), ('לא צריך', []))


class TheReaderOfWholeSentencesAlone(unittest.TestCase):
    """The order grammar reads some of the sentences the older reader of whole sentences (`chat_removal.read`) reads, and on the real turn
    it would answer where that reader fell silent: a defect in the older reader would hide behind it. So the older reader's own tests run
    here once more with the grammar switched off, and the controls of unasked-scheduled-work that break that reader (NC10, NC13, NC31)
    point at these. The last test is the other way round: a part an ORDER names leaves with what depends on it."""

    @staticmethod
    def _alone(cls, name):
        case = getattr(scheduled, cls)(name)
        with patch.object(CR, 'weigh', lambda *a, **k: CR.Weighed()):
            case.setUp()
            try:
                getattr(case, name)()
            finally:
                case.doCleanups()

    def test_every_sentence_the_owner_wrote_about_scheduled_work(self):
        """With the grammar off, the older reader's own sentences remove the scheduled work exactly as on main: the ones that name it and
        the ones that only point ("תבנה בלי", "לא צריך", "לא ביקשתי את זה"). What main releases by these words keeps being released
        (review of c419bfda, 2); only the kinds this change made releasable wait for a stored list."""
        named = ('בלי משימות מתוזמנות', 'לא צריך משימות מתוזמנות', 'אין צורך במשימות מתוזמנות', 'ללא משימות מתוזמנות', 'בלי תזכורות',
                 'בלי המשימות המתוזמנות', 'לא ביקשתי משימות מתוזמנות', 'אני לא צריך משימות מתוזמנות', 'לא רוצה משימות מתוזמנות',
                 'תוריד משימות מתוזמנות', 'תסיר את המשימות המתוזמנות', 'בלי תזכורת', 'בלי התזכורת')
        points = ('תבנה בלי', 'תעדכן את הבקשה בלי', 'תבנה בלי ותעדכן', 'לא צריך', 'לא ביקשתי את זה')
        for said in named + points:
            case = scheduled.ScheduledWorkInTheChat('test_every_sentence_the_owner_wrote_removes_it_and_the_build_can_start')
            with self.subTest(said=said), patch.object(CR, 'weigh', lambda *a, **k: CR.Weighed()):
                case.setUp()
                try:
                    case.blocked_start()
                    case.say(said)
                    self.assertEqual(case.dismissed(), ['scheduled_http'])
                finally:
                    case.doCleanups()

    def test_naming_multiplayer_takes_its_lobby(self):
        self._alone('ThePair', 'test_naming_multiplayer_takes_its_lobby_with_it')

    def test_a_removed_key_that_is_in_the_plan_again(self):
        self._alone('ThePair', 'test_a_removed_key_that_is_in_the_plan_can_still_be_removed')

    def test_an_order_that_names_multiplayer_takes_its_lobby_with_it(self):
        for said in ('אמרתי לך בלי מרובה משתתפים', 'תתחיל לבנות בלי מרובה משתתפים'):
            case = scheduled.ThePair('test_naming_multiplayer_takes_its_lobby_with_it')
            case.setUp()
            try:
                case.blocked_start()
                turn = case.say(said)
                self.assertEqual(set(case.dismissed()), scheduled.GAME, said)
                self.assertNotIn(scheduled.PARAGRAPH, turn.reply)
                self.assertTrue(case.plan()['can_build'])
            finally:
                case.doCleanups()

NAMES_THE_MAIL = 'התוכנית חסומה בגלל שליחה החוצה (מייל / הודעות).'      # a model's text that names the block: text, and no stored state
ABOUT_SOMETHING_ELSE = ('מה רואים אחרי ההזמנה?', 'אחרי ההזמנה הלקוח רואה מסך סיכום עם פרטי ההזמנה.')
# the review of b3be6ba7, blocker 1: an order that names one part and then points. The part NAMED leaves, and nothing else
NAMED_THEN_POINTED = (('לא צריך תשלום תוריד', [P]), ('לא צריך תשלום תוריד את זה', [P]), ('תוריד את התשלום אני לא צריך אותו', [P]),
                      ("don't need emails, drop it", [M]), ('לא צריך מיילים, תוריד אותם', [M]), ('בלי תשלום תוריד את זה', [P]),
                      ('תוריד את התשלום, תוריד', [P]))
# the words that only point: they release the list the previous assistant turn STORED, and nothing anywhere else (D2)
ONLY_POINTS = ('לא רוצה את זה', 'לא צריך את זה', 'תמחק את זה', 'עזוב את זה', 'בלי זה', 'תוריד', 'תוריד את זה')
# blocker 4a: the common direct orders, with their openings and small words. At once, no question, no model
DIRECT = (('תוריד בבקשה את התשלום', [P]), ('תוריד רק את התשלום', [P]), ('תבנה לי בלי תשלום', [P]), ('תתחיל בלי תשלום', [P]),
          ('תתחיל לבנות בלי תשלום', [P]), ('כרגע בלי תשלום', [P]), ('אמרתי בלי תשלום', [P]), ('אני רוצה שתוריד את התשלום', [P]),
          ('את התשלום תוריד ואת המיילים תשאיר', [P]), ('תוריד לי את התשלום ותתחיל לבנות את האתר', [P]), ('אני מוותר על התשלום', [P]),
          ('אמרתי לך תוריד את התשלום', [P]), ('תעזוב את התשלום', [P]), ('בוא נוריד את התשלום', [P]),
          ('בוא נוותר על המיילים', [M]), ('תוריד את התשלום בכלל', [P]), ('תשאיר את המיילים אבל בלי התשלום', [P]),
          ('i said drop the payment', [P]), ('start building without emails', [M]))


class TheModelReadsTheMeaning(unittest.TestCase):
    """The led conversation (OMNI_INTAKE_CONVERSATION=owner_led) on the REAL supervisor turn. The model is a script whose JSON goes through the real
    parser and validator (interpreter.validate_model_output), as in tests/test_led_conversation.py; the admission is a stand-in that reports
    what blocks from the brief's own record, because the led rehearsal supervisor has none. No model, network or paid call."""

    def _run(self, last, said=FREE, blocked=('outbound',), before=None):
        import tests.test_led_conversation as led
        from omni_prod import conversation_rehearsal as R
        from omni_prod.pricing import OWNER_ACCOUNT_ID

        def script(n, message, ctx, brief):
            if message == said:
                return last
            if before and message == before[0]:
                return before[1]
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
            turns = [sup.turn(project_id=led.PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he') for m in (led.SITE, 'תחליטו אתם', *([before[0]] if before else []), said)]
        return turns[-1], CD.dismissed_keys(sup.briefs.latest(led.PROJECT).brief), model.leds[-1]

    def _talk(self, said, script, blocked=(M, P)):
        """A whole conversation on the real turn: after the opening, every message of `said` in turn. `script` gives the model's JSON by
        message. Returns, for each message of `said`, (the first paragraph of the reply, what is dismissed after it)."""
        import tests.test_led_conversation as led
        from omni_prod import conversation_rehearsal as R
        from omni_prod.pricing import OWNER_ACCOUNT_ID

        def model_says(n, message, ctx, brief):
            if message in script:
                return script[message]
            return led.reply('הבנתי, מסעדה בשם הפלפל. איזה סגנון תרצו?') if n == 0 else led.reply('מצוין, אסכם.', ready=True)

        def admission(project_id, row, lang):
            left = [k for k in blocked if k not in CD.dismissed_keys(row.brief)]
            return {'can_build': not left,
                    'blockers': [{'code': f'infrastructure_{k}_not_configured'} if k in INFRASTRUCTURE_KINDS else
                                 {'code': 'cost_quote_unknown', 'capability_keys': [k]} for k in left],
                    'infrastructure': [{'kind': k, 'required': True} for k in left if k in INFRASTRUCTURE_KINDS],
                    'capabilities': [{'key': k, 'purpose': 'asked'} for k in left if k not in INFRASTRUCTURE_KINDS]}
        out = []
        with led.T._env('owner_led', **led.ENV):
            sup = R._Supervisor(led.LedModel(model_says))
            sup.admission = admission
            for m in (led.SITE, 'תחליטו אתם', *said):
                turn = sup.turn(project_id=led.PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he')
                out.append((turn.reply.split('\n\n')[0], sorted(CD.dismissed_keys(sup.briefs.latest(led.PROJECT).brief))))
        return out[2:]

    def test_the_sentence_is_one_no_reader_of_words_knows(self):
        self.assertIsNone(CR.read(FREE, plan_keys=['outbound'], blocked=['outbound'], dismissed=[]))

    def test_the_models_reading_releases_nothing_and_asks_nothing(self):
        import tests.test_led_conversation as led
        flagged = {**led.reply('בסדר, ממשיכים בלי זה.'), 'release': True}
        turn, dismissed, ctx = self._run(flagged, said=MEANT)
        self.assertEqual(ctx['blocking'], ['שליחה החוצה (מייל / הודעות)'])      # what the model was told holds the build
        self.assertEqual(dismissed, [])                                        # its flag alone removes nothing (the owner's decision b)
        self.assertNotIn('ולבנות בלי זה?', turn.reply)                           # and asks nothing
        self.assertIn('בסדר, ממשיכים בלי זה.', turn.reply)                       # its text stays, and the code's true line follows it (D5)
        self.assertIn(CR.still_note(['outbound'], 'he'), turn.reply)
        turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', before=(MEANT, flagged))      # a "כן" after it answers no question
        self.assertEqual(dismissed, [])

    def test_the_model_not_saying_it_or_saying_it_as_text_releases_nothing(self):
        import tests.test_led_conversation as led
        for last in (led.reply('הבנתי.'), {**led.reply('הבנתי.'), 'release': False}, {**led.reply('הבנתי.'), 'release': 'true'}):
            turn, dismissed, _ctx = self._run(last, said=MEANT)
            self.assertEqual(dismissed, [], last)
            self.assertNotIn('הסרתי מהתוכנית', turn.reply)
            self.assertNotIn('להוריד את', turn.reply)                      # no reading: nothing is asked back either

    def test_a_question_is_never_a_release_whatever_the_model_says(self):
        import tests.test_led_conversation as led
        turn, dismissed, _ctx = self._run({**led.reply('זה חסום כי אין לנו עדיין שליחה.'), 'release': True}, said='למה המיילים חוסמים את הבנייה?')
        self.assertEqual(dismissed, [])
        self.assertNotIn('הסרתי מהתוכנית', turn.reply)

    def test_a_removal_word_beside_a_name_is_asked_and_the_yes_takes_only_that_part(self):
        import tests.test_led_conversation as led
        both = ('outbound', 'integration.payment')
        named = {**led.reply('בסדר, בלי המיילים. התשלום נשאר.'), 'release': ['שליחה החוצה (מייל / הודעות)']}
        said = 'תוריד את המיילים, את התשלום אני חייב'                        # not a whole order: the second half is words no grammar knows
        turn, dismissed, _ctx = self._run(named, said=said, blocked=both)      # asked by the code, before any model
        self.assertEqual(dismissed, [])
        self.assertEqual(turn.reply.split('\n\n')[0], 'להוריד את שליחה החוצה (מייל / הודעות) ולבנות בלי זה?')      # the payment is not in the question
        turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', blocked=both, before=(said, named))
        self.assertEqual(dismissed, ['outbound'])                            # payment was kept by name: it does not leave
        self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה'), turn.reply)
        self.assertNotIn('לאשר את התוכנית שוב', turn.reply.split('\n\n')[0])   # payment still holds the build

    def test_a_name_the_model_made_up_releases_nothing(self):
        import tests.test_led_conversation as led
        for said in (['משהו אחר'], [], ['שליחה החוצה (מייל / הודעות)'] * 7, [5], ['x' * 81]):
            turn, dismissed, _ctx = self._run({**led.reply('הבנתי.'), 'release': said}, said=MEANT)
            self.assertEqual(dismissed, [], said)
            self.assertNotIn('הסרתי מהתוכנית', turn.reply)

    def test_a_wrong_flag_releases_nothing_on_a_question_without_its_mark_a_refusal_a_wish_or_a_quote(self):
        import tests.test_led_conversation as led
        for said in ('למה זה חסום', 'why is it blocked', 'אל תבטל את המיילים, אני רוצה אותם', 'הוא כתב לי "תבטל" ולא הבנתי', 'אני רוצה את המיילים',
                     "don't remove the emails"):
            turn, dismissed, _ctx = self._run({**led.reply('הבנתי.'), 'release': True}, said=said)
            self.assertEqual(dismissed, [], said)
            self.assertNotIn('הסרתי מהתוכנית', turn.reply)

    def test_the_models_reading_releases_a_payment_that_has_no_price_and_says_it_by_name(self):
        import tests.test_led_conversation as led
        turn, dismissed, ctx = self._run({**led.reply('בסדר, בלי תשלום.'), 'release': True}, said='עזוב את הסליקה הזאת, נתקדם', blocked=('integration.payment',))
        self.assertEqual(dismissed, ['integration.payment'])      # a whole order that names the part: read before the model, whatever it says
        self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: תשלום באתר'), turn.reply)

    def test_the_one_table_holds(self):
        for row in LED_TABLE:
            with self.subTest(said=row[0]):
                got = CR.weigh(row[0], [M, P])
                self.assertEqual((got.release, got.ask), (row[1], row[2]))
        self.assertGreaterEqual(len(NOTHING), 40)                       # at least forty ordinary sentences remove nothing and ask nothing
        self.assertGreaterEqual(len(RELEASED), 40)                      # the owner's direct orders: at once, with no model
        self.assertTrue(all(len(r) == 3 and r[1] and not r[2] for r in RELEASED))
        self.assertTrue(all(len(r) == 3 and not r[1] for r in ASKED + NOTHING))
        self.assertEqual(len({r[0] for r in LED_TABLE}), len(LED_TABLE))                   # one row a sentence
        for said, goes in TO_THE_QUESTION:
            with self.subTest(said=said, stored=True):
                self.assertEqual(CR.weigh(said, [M, P], offer=[M, P]).release, goes)
                self.assertEqual(CR.weigh(said, [M, P]).release, [])           # and with no question stored it is no release
        self.assertEqual(CR.weigh('כן', [M, P], offer=[M]).release, [M])            # exactly the parts of the question
        self.assertEqual(CR.weigh('תוריד את זה', [M, P], offer=[P]).release, [P])    # "it" is what the question was about
        self.assertEqual(CR.weigh('תוריד את התשלום', [M, P], offer=[M]).release, [P])      # a part the customer names is theirs to name
        self.assertEqual(CR.weigh('תשחרר', [M, P]).release, [M, P])                # the closed words for everything that blocks
        self.assertEqual(CR.weigh('תעשה מה שאתה יכול', [M, P], offer=[M]).release, [M, P])
        # the list stored with the BLOCK MESSAGE (asked=False): a bare "כן" answers no question, a pointing form releases the list
        self.assertEqual(CR.weigh('כן', [M, P], offer=[M], asked=False).release, [])
        for said in ONLY_POINTS + ('תבנה בלי זה', 'תבנה בלי', 'לא צריך', 'עזוב', 'forget it'):
            self.assertEqual(CR.weigh(said, [M, P], offer=[M], asked=False).release, [M], said)
            self.assertEqual(CR.weigh(said, [M, P]).release, [], said)                 # and with nothing stored it releases nothing

    def test_a_question_about_a_part_is_asked_back_once_and_a_yes_to_it_releases_exactly_that_part(self):
        import tests.test_led_conversation as led
        both = ('outbound', 'scheduled_http')
        for flag in (True, False):
            turn, dismissed, _ctx = self._run({**led.reply('כן, אפשר.'), 'release': flag}, said='אפשר בלי המיילים?', blocked=both)
            self.assertEqual(dismissed, [], flag)                       # the question changed nothing
            self.assertEqual(turn.reply.split('\n\n')[0], 'להוריד את שליחה החוצה (מייל / הודעות) ולבנות בלי זה?')
        for yes in ('כן', 'כן תתחיל', 'יאללה', 'yes go'):
            for flag in (True, False):                                  # whatever the flag says: the stored question decides
                turn, dismissed, _ctx = self._run({**led.reply('מצוין.'), 'release': flag}, said=yes, blocked=both,
                                                  before=('אפשר בלי המיילים?', led.reply('כן, אפשר.')))
                self.assertEqual(dismissed, ['outbound'], (yes, flag))  # the mail the question named; the scheduled work stays
                self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה'), turn.reply)
        for no in ('לא', 'כן, כחול', 'תודה'):
            turn, dismissed, _ctx = self._run({**led.reply('מצוין.'), 'release': True}, said=no, blocked=both,
                                              before=('אפשר בלי המיילים?', led.reply('כן, אפשר.')))
            self.assertEqual(dismissed, [], no)

    def test_the_stored_question_is_a_state_and_not_a_search_in_the_previous_text(self):
        import tests.test_led_conversation as led
        # the model's own text asked about something else with the word "בלי": a yes to it releases nothing
        turn, dismissed, _ctx = self._run({**led.reply('מצוין.'), 'release': True}, said='כן',
                                          before=('יש לי שאלה על הלוגו', led.reply('להמשיך בלי לוגו?')))
        self.assertEqual(dismissed, [])
        sup_message = turn.reply
        self.assertNotIn('הסרתי מהתוכנית', sup_message)

    def test_the_models_answer_about_something_else_is_left_as_it_wrote_it(self):
        import tests.test_led_conversation as led
        turn, dismissed, _ctx = self._run(led.reply('נבנה ברקע לבן, בלי תמונות.'), said='אני רוצה רקע לבן')
        self.assertEqual(dismissed, [])
        self.assertIn('ברקע לבן, בלי תמונות', turn.reply)
        self.assertNotIn('לא הסרתי דבר', turn.reply)
        turn, dismissed, _ctx = self._run(led.reply('בסדר, נמשיך בלי תמונות בעמוד הראשי.'), said='אין לי תמונות')      # "going on without" what is no part of the plan
        self.assertIn('נמשיך בלי תמונות', turn.reply)
        self.assertNotIn('לא הסרתי דבר', turn.reply)

    def test_the_sentences_that_removed_a_part_at_992b9a27_remove_nothing_on_the_real_turn(self):
        import tests.test_led_conversation as led
        for said in ('בלי בעיה', 'שיקבלו מייל בלי פרסומות', 'אני לא רוצה שהמיילים יגיעו לספאם', 'זה לא יעבוד בלי מיילים', 'לא צריך מיילים מעוצבים',
                     'המיילים פחות דחופים', 'בוא נתקדם'):
            turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said)
            self.assertEqual(dismissed, [], said)
            self.assertNotIn('הסרתי מהתוכנית', turn.reply)
        for said in ('no emails please just build it', 'נו תוריד כבר את המיילים האלה ותתקדם'):
            turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said)      # and the releases it missed, with the flag missing
            self.assertEqual(dismissed, ['outbound'], said)
        # "זה" is never read from the TEXT of the message before (the review of e166ec58): a model's text that names the block stores
        # nothing, so the pointing word after it releases nothing. With a build word it is asked; alone it is the normal turn's
        for said in ('עזוב את זה', 'עזוב את זה ותתחיל לבנות'):
            for before in (None, ('מה חוסם?', led.reply(NAMES_THE_MAIL))):
                turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, before=before)
                self.assertEqual(dismissed, [], (said, before))
                asked = turn.reply.split('\n\n')[0] == 'להוריד את שליחה החוצה (מייל / הודעות) ולבנות בלי זה?'
                self.assertEqual(asked, 'לבנות' in said, (said, turn.reply))

    def test_the_reviewers_sentences_release_the_mail_through_the_whole_reply(self):
        import tests.test_led_conversation as led
        for said in ('לא אכפת לי, תוריד את המיילים', "I don't care, drop the emails", 'אני רוצה את האתר בלי המיילים', 'I want the site without the emails',
                     'עזוב את הדוא"ל, נתקדם', 'can you just build it without the emails'):
            turn, dismissed, _ctx = self._run({**led.reply('בסדר, ממשיכים בלי זה.'), 'release': True}, said=said)
            self.assertEqual(dismissed, ['outbound'], said)
            self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה'), turn.reply)

    def test_a_claim_the_words_refuse_is_followed_by_the_true_line(self):
        import tests.test_led_conversation as led
        for said in ('אני רוצה מיילים', 'תשאיר את המיילים', 'keep the emails', 'אז למה זה חסום'):
            turn, dismissed, _ctx = self._run({**led.reply('בסדר, ממשיכים בלי זה.'), 'release': True}, said=said)
            self.assertEqual(dismissed, [], said)
            first = turn.reply.split('\n\n')[0]
            self.assertEqual(first, 'בסדר, ממשיכים בלי זה. ' + CR.still_note(['outbound'], 'he'))      # the reply is whole; the truth is added (D5)
            self.assertIn('שליחה החוצה', first)             # what still holds the build, by name, and how to release it

    def test_clear_words_release_although_the_models_flag_is_false(self):
        import tests.test_led_conversation as led
        for said, wrote in (('לא אכפת לי, תוריד את המיילים', 'בסדר, ממשיכים בלי זה.'), ('תשחרר', 'בסדר, ממשיכים בלי זה.'),
                            ('אני רוצה את האתר בלי המיילים', 'הבנתי.'), ("I don't care, drop the emails", 'הבנתי.')):
            turn, dismissed, _ctx = self._run(led.reply(wrote), said=said)
            self.assertEqual(dismissed, ['outbound'], said)
            self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה'), turn.reply)

    def test_the_models_text_never_claims_a_release_that_did_not_happen_or_went_further(self):
        import tests.test_led_conversation as led
        still = CR.still_note(['outbound'], 'he')
        # nothing released, the model wrote that it goes on without it: its text stays and the true line follows
        turn, dismissed, _ctx = self._run(led.reply('בסדר, ממשיכים בלי זה.'), said='המיילים פחות דחופים')
        self.assertEqual(dismissed, [])
        self.assertEqual(turn.reply.split('\n\n')[0], 'בסדר, ממשיכים בלי זה. ' + still)
        # a partial release: the scheduled work still holds the build, and that is said
        turn, dismissed, _ctx = self._run({**led.reply('מעולה, ממשיכים בלי מיילים ובלי משימות.'), 'release': True}, said='לא אכפת לי, תוריד את המיילים',
                                          blocked=('outbound', 'scheduled_http'))
        self.assertEqual(dismissed, ['outbound'])
        self.assertNotIn('בלי משימות', turn.reply)
        self.assertNotIn('המודל לא ענה', turn.reply)
        self.assertIn('עדיין חסומה בגלל משימות מתוזמנות', turn.reply)
        # a reply that claims nothing is left as the model wrote it
        for wrote, said in (('איזה צבע תרצו לאתר?', 'יש לי לוגו'), ('הבנתי.', MEANT),
                            ('ההזמנה נשלחת בלי מייל אישור, והלקוח רואה מסך סיכום.', 'איך הלקוח יודע שההזמנה התקבלה'),
                            ('ההזמנה יצאה לדרך, והמייל מגיע ללקוח.', 'מה קורה אחרי הזמנה'), ('הסרתי את התמונה מעל אזור התשלום.', 'מה עם התמונה למעלה')):
            turn, dismissed, _ctx = self._run({**led.reply(wrote), 'release': True}, said=said, blocked=(M, P))
            self.assertEqual(dismissed, [], wrote)
            if 'הסרתי' in wrote or 'יצאה' in wrote:
                self.assertEqual(turn.reply.split('\n\n')[0], wrote)       # whole, with nothing added
            self.assertNotIn('עדיין חסומה בגלל', turn.reply.split('\n\n')[0], wrote)
            self.assertNotIn('ולבנות בל', turn.reply, wrote)
            turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', blocked=(M, P), before=(said, led.reply(wrote)))
            self.assertEqual(dismissed, [], wrote)                       # and a "כן" after it removes nothing

    def test_a_bare_yes_releases_only_when_the_previous_message_stored_the_question(self):
        import tests.test_led_conversation as led
        # the turn before said nothing about a release: "כן" with a wrong flag releases nothing
        turn, dismissed, _ctx = self._run({**led.reply('מצוין.'), 'release': True}, said='כן')
        self.assertEqual(dismissed, [])
        # the turn before was a model text that claimed a removal nothing made, with the code's true line after it: no question was
        # stored, and "כן" removes nothing (the review of e166ec58, fault 5)
        turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', before=('תשאיר את המיילים', {**led.reply('בסדר, ממשיכים בלי זה.'), 'release': True}))
        self.assertEqual(dismissed, [])
        # the turn before stored the code's own question: now "כן" is its answer
        turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', before=('אפשר בלי המיילים?', led.reply('כן, אפשר.')))
        self.assertEqual(dismissed, ['outbound'])

    def test_a_removal_with_start_building_after_it_is_a_removal_and_not_an_approval(self):
        import tests.test_led_conversation as led
        for said in ('תוריד את הדוא"ל וזהו תתחיל לבנות', 'תוריד את המיילים ותתחיל לבנות', 'go ahead without the emails part'):
            turn, dismissed, _ctx = self._run(led.reply('בסדר.'), said=said)
            self.assertEqual(dismissed, ['outbound'], said)
            self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה'), turn.reply)
        reading = CR.read('go ahead without the payment part', plan_keys=[P], blocked=[P], dismissed=[], own=[P])
        self.assertEqual((reading.action, reading.keys), ('remove', [P]))
        self.assertEqual(CR.weigh('תשאיר את התשלום ותוריד את המיילים', [M]).release, [M])      # the payment is not among what blocks: the mail still goes

    def test_true_from_the_model_takes_only_what_the_words_do_not_keep(self):
        import tests.test_led_conversation as led
        for said in ('תשחרר את המיילים אבל תשאיר תשלום', 'תבטל את הניוזלטר בלבד'):
            turn, dismissed, _ctx = self._run({**led.reply('בסדר.'), 'release': True}, said=said, blocked=('outbound', 'integration.payment'))
            self.assertEqual(dismissed, ['outbound'], said)
            self.assertIn('תשלום באתר', turn.reply.split('\n\n')[0])      # still holds the build, and is said

    # -- the review of ac27c2b5 -----------------------------------------------------------------------------------------------------------

    WORDS = ('לא', 'אל', 'אבל', 'חוץ', 'אולי', 'מחר', 'אם', 'כאשר', 'למה', 'מתי', 'כמעט', 'לקוחות', 'שיעור', 'מהתפריט', 'מראש', 'חינם',
             'בטופס', 'תגיד', 'קריטי', 'חשוב', 'חייב', 'אף פעם', 'שלא', 'הלקוח', 'ביום', 'בננה', 'כשהלקוח', 'ממש',
             'not', 'never', 'but', 'except', 'maybe', 'tomorrow', 'if', 'when', 'why', 'customers', 'lesson', 'menu', 'free', 'says',
             'critical', 'must', "don't", 'unless', 'banana', 'xyzzy', '?')
    # the words the grammar knows as small words of an order (the review of b3be6ba7 judged them safe): with one of them put anywhere a
    # sentence may still be an order, and then it takes nothing the original did not
    SMALL = ('רק', 'אמרתי', 'בבקשה', 'בכלל', 'כרגע', 'please', 'only', 'said')

    @staticmethod
    def _leaves(said):
        """What the two readers of the real turn would take from the plan for this message with nothing stored: the reader of whole
        sentences (`read`, which no longer reads a pointing word) and the order reading."""
        reading = CR.read(said, plan_keys=[M, P], blocked=[M, P], dismissed=[], own=[M, P], pointable=False)
        return (list(reading.keys) if reading is not None and reading.action == 'remove' else []) or CR.weigh(said, [M, P]).release

    def test_one_unknown_or_negating_word_anywhere_in_an_order_and_nothing_leaves(self):
        """GENERATED, not a table: every sentence that releases, with each of the words above put at every position. None of them may remove
        a part silently. One exception, checked the other way: "אבל"/"but" straight before "תשאיר"/"keep" is the grammar's own two-clause
        order ("תוריד מיילים אבל תשאיר תשלום", "את התשלום תוריד אבל את המיילים תשאיר"), and there the mutant may take nothing the original did not. The same holds for the small
        words the grammar knows."""
        made = 0
        for said, goes in self.ORDERS:
            self.assertEqual(self._leaves(said), goes, said)             # the original releases, with or without a model
            words = said.split()
            for word in self.WORDS + self.SMALL:
                for at in range(len(words) + 1):
                    mutant = ' '.join(words[:at] + [word] + words[at:])
                    made += 1
                    took = self._leaves(mutant)
                    if word in self.SMALL or (word in ('אבל', 'but') and re.search(r'תשאיר|keep', ' '.join(words[at:]), re.I)):
                        self.assertLessEqual(set(took), set(goes), mutant)
                    elif took:
                        self.fail(f'{mutant!r} removed {took}')
        self.assertGreaterEqual(made, 24000)                             # sentences x words x positions

    def test_two_orders_in_one_message_take_only_the_parts_the_two_name(self):
        """GENERATED: every PAIR of the sentences that release, joined by a comma and by a space. Whatever the pair is read as, nothing
        leaves that neither order would take alone: only named parts leave."""
        made = 0
        for first, a in self.ORDERS:
            for second, b in self.ORDERS:
                for joined in (first + ', ' + second, first + ' ' + second):
                    made += 1
                    self.assertLessEqual(set(self._leaves(joined)), set(a) | set(b), joined)
        self.assertGreaterEqual(made, 10000)
        for said, goes in NAMED_THEN_POINTED:                             # the review of b3be6ba7, blocker 1, by name
            self.assertEqual(self._leaves(said), goes, said)
            self.assertEqual(CR.weigh(said, [M, P], offer=[M]).release, goes, said)      # also while a question about the other is open

    def test_a_pointing_word_releases_only_the_list_the_previous_turn_stored(self):
        for said in self.ONLY_POINTS:
            self.assertEqual(CR.weigh(said, [M, P]).release, [], said)                 # nothing stored: nothing leaves
            self.assertIsNone(CR.read(said, plan_keys=[M, P], blocked=[M, P], dismissed=[], own=[M, P], pointable=False), said)
            self.assertEqual(CR.weigh(said, [M, P], offer=[M], asked=False).release, [M], said)      # the stored list is what "זה" is
            # after the release QUESTION a form that opens with "לא" is a no to it: nothing leaves
            self.assertEqual(CR.weigh(said, [M, P], offer=[M]).release, [] if said.startswith('לא') else [M], said)
        for said in ('תשחרר', 'תעשה מה שאתה יכול', 'תבנה איך שאתה יכול', 'תשחרר הכל', 'do what you can', 'release everything'):
            self.assertEqual(self._leaves(said), [M, P], said)          # the closed words for everything that blocks: always (D1)
        # "שניהם" points at a stored list of exactly two; "הכל" after another verb points at the stored list (review of 6f235d76, 2)
        three = [M, P, 'database']
        for said in ('תוריד את שניהם', 'remove both', 'בלי שניהם'):
            self.assertEqual(CR.weigh(said, [M, P], offer=[M, P], asked=False).release, [M, P], said)
            for offer in ([M], three):
                got = CR.weigh(said, three, offer=offer, asked=False)
                self.assertEqual((got.release, got.ask), ([], offer), said)
        for said in ('תמחק הכל', 'תוריד הכל', 'delete everything'):
            self.assertEqual(CR.weigh(said, three, offer=[M], asked=False).release, [M], said)
            got = CR.weigh(said, three)
            self.assertEqual((got.release, got.ask), ([], three), said)
        for said in ('תבנה בלי זה', 'תבנה בלי', 'build without it', 'עזוב, תבנה', 'תמשיך בלי זה'):      # a build word and a pointing form
            got = CR.weigh(said, [M, P])
            self.assertEqual((got.release, got.ask), ([], [M, P]), said)                 # nothing stored: the one question
            self.assertEqual(CR.weigh(said, [M, P], offer=[P], asked=False).release, [P], said)      # stored with the block message: at once
        for said in ('לא צריך הכל', 'אני לא צריך את הכל', "i don't need everything"):                # "not everything" is no order to drop all
            self.assertEqual(self._leaves(said), [], said)
            self.assertEqual(CR.weigh(said, [M, P], offer=[M, P], asked=False).release, [], said)      # also after the block message

    ONLY_POINTS = ONLY_POINTS
    ORDERS = tuple((r[0], r[1]) for r in RELEASED) + NAMED_THEN_POINTED + DIRECT      # every sentence that releases at once

    def test_on_the_real_turn_a_pointing_word_after_a_message_about_something_else_removes_nothing(self):
        import tests.test_led_conversation as led
        other = (ABOUT_SOMETHING_ELSE[0], led.reply(ABOUT_SOMETHING_ELSE[1]))
        for said in ONLY_POINTS + ('לא צריך הכל', 'לא צריך', 'בלי', 'עזוב'):
            for flag in (None, True):
                with self.subTest(said=said, flag=flag):
                    last = {**led.reply('הבנתי.'), **({'release': True} if flag else {})}
                    turn, dismissed, _ctx = self._run(last, said=said, blocked=(M, P), before=other)
                    self.assertEqual(dismissed, [])
                    self.assertNotIn('הסרתי מהתוכנית', turn.reply)
                    self.assertNotIn('ולבנות בל', turn.reply)           # no stored list and no build word: the normal turn, no question
        # with a build word it is asked, never taken: the test that released on "תבנה בלי זה" here locked the fault in (review of e166ec58)
        for said in ('תבנה בלי זה', 'תבנה בלי', 'עזוב, תבנה', 'תמשיך בלי זה', 'forget it, continue'):
            turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, blocked=(M, P), before=other)
            self.assertEqual(dismissed, [], said)
            self.assertEqual(turn.reply.split('\n\n')[0], CR.ask_note([P, M], 'he'), said)
        for said, goes in (('תשחרר', [P, M]), ('תעשה מה שאתה יכול', [P, M]), ('תוריד את התשלום', [P])):
            turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, blocked=(M, P), before=other)
            self.assertEqual(dismissed, goes, said)

    def test_on_the_real_turn_a_direct_order_leaves_at_once_and_takes_only_the_part_it_names(self):
        """Blockers 1 and 4 of the review of b3be6ba7 on the real turn, with no flag from the model: the release is read before the approval
        path ("ותתחיל לבנות את האתר") and before any other reader."""
        import tests.test_led_conversation as led
        for said, goes in NAMED_THEN_POINTED + DIRECT:
            with self.subTest(said=said):
                turn, dismissed, _ctx = self._run(led.reply('אם הסיכום נכון, הכפתור למטה מאשר.'), said=said, blocked=(M, P))
                self.assertEqual(dismissed, goes)
                self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: ' + ('תשלום באתר.' if goes == [P] else 'שליחה החוצה')), turn.reply)
                self.assertEqual(CR.weigh(said, [M, P]).release, goes)       # and the table reading agrees

    def test_every_row_of_the_one_table_does_on_the_real_turn_what_the_table_says(self):
        """The table is read by `weigh`; the customer meets the TURN. Every row, on the real turn, with the model's flag TRUE on every row
        that is no order (the worst case): what leaves, and the question shown."""
        import tests.test_led_conversation as led
        for row in LED_TABLE:
            with self.subTest(said=row[0]):
                last = {**led.reply('הבנתי.'), **({} if row in RELEASED else {'release': True})}
                turn, dismissed, _ctx = self._run(last, said=row[0], blocked=(M, P))
                self.assertEqual(sorted(dismissed), sorted(row[1]))
                first = turn.reply.split('\n\n')[0]
                if row[2]:
                    self.assertEqual(first, CR.ask_note([k for k in (P, M) if k in row[2]], 'he', more='ותוסיף' in row[0]))
                else:
                    self.assertNotIn('ולבנות בל', first)

    def test_the_question_lives_as_long_as_the_order_does(self):
        import tests.test_led_conversation as led
        button = led.reply('אם הסיכום נכון, הכפתור למטה מאשר.')
        asked, both = 'אולי תוריד את התשלום', 'אולי תוריד את המיילים ואת התשלום'
        ask_p, ask_both = CR.ask_note([P], 'he'), CR.ask_note([P, M], 'he')
        # the order restated right after its question releases the part it names; no "כן" is needed
        got = self._talk([asked, 'אמרתי לך תוריד את התשלום'], {'אמרתי לך תוריד את התשלום': button})
        self.assertEqual([g[1] for g in got], [[], [P]])
        self.assertEqual(got[0][0], ask_p)
        # said again in the same words, the question is shown again in full and stays stored: never silence, never the summary's button
        got = self._talk([asked, asked, asked, 'בטח'], {'בטח': button})
        self.assertEqual([g[0] for g in got[:3]], [ask_p] * 3)
        self.assertEqual(got[3][1], [P])
        for yes in ('ברור', 'נכון', 'כן בטח תוריד', 'כן'):
            self.assertEqual(self._talk([asked, yes], {yes: button})[1][1], [P], yes)
        # "כן אבל רק" + names out of the question's own list takes exactly them; anything else after "כן אבל" is asked once more (D3)
        got = self._talk([both, 'כן אבל רק את המיילים'], {'כן אבל רק את המיילים': button})
        self.assertEqual((got[0][0], got[1][1]), (ask_both, [M]))
        got = self._talk([both, 'כן אבל תשאיר את התשלום', 'כן'], {})
        self.assertEqual([g[1] for g in got[:2]], [[], []])
        self.assertEqual(got[1][0], ask_both)
        got = self._talk([both, 'לא', 'כן'], {'לא': button, 'כן': button})           # a no ends it: a later yes is about nothing
        self.assertEqual([g[1] for g in got], [[], [], []])

    def test_the_ways_back_in_the_customers_own_words(self):
        for order, back, left in (('תוריד את התשלום', 'אני רוצה את התשלום בחזרה', []), ('תוריד את התשלום', 'לא התכוונתי תשאיר את התשלום', []),
                                  ('תשחרר', 'תחזיר הכל', []), ('תשחרר', 'טעות התכוונתי רק למיילים', [M]),
                                  ('תשחרר', 'תחזיר את התשלום', [M]), ('תוריד את המיילים', 'i want the emails back', [])):
            with self.subTest(back=back):
                got = self._talk([order, back], {})
                self.assertTrue(got[0][1], order)
                self.assertEqual(got[1][1], left)
                self.assertTrue(got[1][0].startswith('החזרתי לתוכנית: '), got[1][0])
        for said in ('אני רוצה את הלוגו בחזרה', 'טעות התכוונתי רק לצבע', 'אני רוצה תשלום'):       # nothing was removed under that name
            self.assertIsNone(CR.read(said, plan_keys=[M], blocked=[M], dismissed=[P], own=[M]) if 'תשלום' not in said else None, said)

    def test_a_claim_of_removal_is_seen_with_the_part_before_the_word_or_after_it(self):
        claimed = ('התשלום הוסר מהתוכנית.', 'הוצאתי את התשלום מהתוכנית.', 'Payment has been removed from the plan.', 'התשלום כבר לא בתוכנית.',
                   'מחקתי את התשלום.', 'התשלום ירד מהתוכנית.', 'The payment is gone.', 'בסדר. הסרתי את התשלום.', 'ממשיכים בלי תשלום.',
                   # the fifth row of the review of e166ec58
                   'הסרנו את התשלום.', 'ביטלנו', 'ויתרנו על התשלום.', 'התשלום בוטל.', 'התשלום נמחק.', 'העפתי את התשלום.', 'אין יותר תשלום באתר.',
                   'הסרתי.', 'I deleted the payment.')
        for reply in claimed:
            self.assertTrue(CR.claims(reply, [P]), reply)
        for reply in ('ההזמנה נשלחת, והלקוח רואה מסך סיכום. התשלום בקופה.', 'המחיר ירד.', 'ברקע לבן, בלי תמונות.', 'התשלום נשאר בתוכנית.',
                      'הסרתי את התמונה. התשלום יהיה בביט.', 'ההזמנה יצאה לדרך, והמייל מגיע ללקוח.', 'הסרתי את התמונה מעל אזור התשלום.'):
            self.assertFalse(CR.claims(reply, [P, M]), reply)
        import tests.test_led_conversation as led
        still = CR.still_note([P, M], 'he')
        for said in ('המיילים בטח יגיעו לספאם', 'מה עם התשלום'):                  # on the real turn the claim is never left alone: the model's
            for claim in (c for c in claimed if not re.search('[a-z]', c)):      # text stays whole and the code's true line follows it (D5)
                turn, dismissed, _ctx = self._run(led.reply(claim), said=said, blocked=(M, P))
                self.assertEqual(dismissed, [], (said, claim))
                self.assertEqual(turn.reply.split('\n\n')[0], claim + ' ' + still, (said, claim))
        turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', blocked=(M, P), before=('מה עם התשלום', led.reply('הסרתי.')))
        self.assertEqual(dismissed, [])                                          # the true line is no question: a "כן" after it removes nothing

    def test_the_mutants_remove_nothing_on_the_real_turn_either(self):
        import tests.test_led_conversation as led
        flagged = {**led.reply('בסדר, ממשיכים בלי זה.'), 'release': True}
        for said in ('לא תוריד את התשלום', 'תוריד אולי את התשלום', 'מחר תשחרר הכל ותבנה', 'בלי מיילים אבל ובלי תשלום', 'תוריד את המיילים חוץ ואת התשלום',
                     'drop the emails not and the payment', 'never drop the payment', 'תשחרר שלא'):
            turn, dismissed, _ctx = self._run(flagged, said=said, blocked=(M, P))
            self.assertEqual(dismissed, [], said)
            self.assertNotIn('הסרתי מהתוכנית', turn.reply)
            first = turn.reply.split('\n\n')[0]                    # asked by the code, or the model's "ממשיכים בלי זה" with the truth after it
            self.assertTrue('ולבנות בל' in first or first.endswith(CR.still_note([P, M], 'he')), first)

    def test_the_sentences_that_removed_a_part_at_ac27c2b5_remove_nothing_whatever_the_flag(self):
        import tests.test_led_conversation as led
        keeps_the_payment = ('תשחרר אבל לא את התשלום', 'remove it, not the payment', 'תשחרר הכל אבל לא תשלום', 'תוריד הכל, תשלום זה קריטי',
                             'drop everything but the payment', 'תוריד הכל חוץ מהאשראי')
        ordinary = ('פגישת ייעוץ ראשונה ללא תשלום', 'שיעור ניסיון בלי תשלום', 'אני לא רוצה אתר בלי תשלום', 'לא הגיוני חנות בלי תשלום',
                    'לא אמרתי תוריד את התשלום', 'תגיד לי אם תוריד את התשלום', 'בטופס לא צריך מייל', 'לא את המיילים את התשלום תוריד')
        for said in keeps_the_payment + ordinary:
            for flag in (True, False, None):
                last = {**led.reply('הבנתי.'), **({} if flag is None else {'release': flag})}
                turn, dismissed, _ctx = self._run(last, said=said, blocked=(M, P))
                self.assertEqual(dismissed, [], (said, flag))
                self.assertNotIn('הסרתי מהתוכנית', turn.reply)
                if said in keeps_the_payment:                            # asked about the mail alone: the payment is not in the question
                    self.assertEqual(turn.reply.split('\n\n')[0], 'להוריד את שליחה החוצה (מייל / הודעות) ולבנות בלי זה?', said)
        for said in ('פגישת ייעוץ ראשונה ללא תשלום', 'שיעור ניסיון בלי תשלום', 'בטופס לא צריך מייל', 'אל תבטל את המיילים'):      # not even asked
            turn, _dismissed, _ctx = self._run({**led.reply('הבנתי.'), 'release': True}, said=said, blocked=(M, P))
            self.assertNotIn('להוריד את', turn.reply)
        for said, goes in (('תוריד את התשלום', [P]), ('תשחרר הכל ותבנה', [P, M]), ('בלי מיילים ובלי תשלום', [P, M]), ('תוריד מיילים תשאיר תשלום', [M])):
            turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, blocked=(M, P))      # the owner's direct orders: at once, no model
            self.assertEqual(sorted(dismissed), sorted(goes), said)
            self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית'), turn.reply)

    def test_after_a_question_about_the_mail_every_pointing_answer_is_about_the_mail_only(self):
        import tests.test_led_conversation as led
        asked = ('אפשר בלי המיילים?', led.reply('כן, אפשר.'))                    # stores the question about the mail alone
        for said, goes in (('תוריד את זה', [M]), ('תעשה בלי', [M]), ('כן', [M]), ('כן תתחיל', [M]), ('בלי זה', [M]), ('תבנה בלי זה', [M]),
                           ('לא צריך', []), ('לא עזוב את זה', []), ('לא', []), ('תודה', []),
                           ('תשחרר', [M]),                                       # the bare word answers the question: its list, no more
                           ('תוריד את התשלום', [P]), ('תוריד את המיילים ואת התשלום', [M, P])):      # a part named by the customer is theirs to name
            turn, dismissed, _ctx = self._run({**led.reply('הבנתי.'), 'release': True}, said=said, blocked=(M, P), before=asked)
            self.assertEqual(sorted(dismissed), sorted(goes), said)

    def test_a_yes_answers_only_a_question_the_final_reply_showed(self):
        import tests.test_led_conversation as led
        from omni_prod.conversation import supervisor as S
        # the question reaches the customer although the model's own questions about a part the customer excluded are dropped
        turn, dismissed, _ctx = self._run(led.reply('כן, אפשר. תרצו תשלום בביט?'), said='אפשר בלי תשלום?', blocked=(M, P))
        self.assertEqual(dismissed, [])
        self.assertEqual(turn.reply.split('\n\n')[0], 'להוריד את תשלום באתר ולבנות בלי זה?')
        turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', blocked=(M, P), before=('אפשר בלי תשלום?', led.reply('כן, אפשר.')))
        self.assertEqual(dismissed, [P])
        # the model's "אפשר גם בלי זה" about a background is no claim and stores nothing: "כן" after it removes nothing
        turn, dismissed, _ctx = self._run(led.reply('מצוין.'), said='כן', blocked=(M, P),
                                          before=('תעשה את הרקע לבן', led.reply('בסדר, רקע לבן. אפשר גם בלי זה.')))
        self.assertEqual(dismissed, [])
        # and the rule itself: a question the final reply does not show is not stored
        stored = S.ConversationSupervisor._stored_release
        token = S._OFFER.set([M])
        try:
            self.assertEqual(stored('להוריד את שליחה החוצה (מייל / הודעות) ולבנות בלי זה?\n\nשלב 1', 'he'), {'release_offer': [M], 'release_asked': True})
            self.assertEqual(stored('לא זיהיתי פרטים חדשים. ספרו לי עוד.', 'he'), {})
            self.assertEqual(stored('להוריד את תשלום באתר ולבנות בלי זה?', 'he'), {})      # another question
        finally:
            S._OFFER.reset(token)
        # the block message stores its own list, without the mark of a question; a reply that ends with another question stores nothing
        block = 'בלי תשלום באתר אי אפשר לבנות את הבקשה הזאת.'
        token = S._BLOCK.set(([P], block))
        try:
            self.assertEqual(stored(block, 'he'), {'release_offer': [P]})
            self.assertEqual(stored(block + ' איזה צבע תרצו?', 'he'), {})
            # a text that offers something without a question mark, and the block line after it: "לא צריך את זה" took the lobby (item 4)
            self.assertEqual(stored('אפשר להוסיף גם לובי למשחק.\n\n' + block, 'he'), {})
            self.assertEqual(stored(block + '\n\nשלב 1', 'he'), {})
            self.assertEqual(stored('עדיין אי אפשר לבנות.', 'he'), {})                   # the summary line on an ordinary reply is no block message
        finally:
            S._BLOCK.reset(token)
        # and the block message stores only the parts it NAMES: a sentence that names none stores none
        preview = {'blockers': [{'code': 'cost_quote_unknown', 'capability_keys': [P]}, {'code': 'infrastructure_outbound_not_configured'}],
                   'infrastructure': [{'kind': 'outbound', 'required': True}], 'capabilities': [{'key': P, 'purpose': 'asked'}]}
        try:
            S.ConversationSupervisor._block_said(preview, 'בלי תשלום באתר אי אפשר לבנות את הבקשה הזאת.')
            self.assertEqual(S._BLOCK.get()[0], [P])
            S.ConversationSupervisor._block_said(preview, 'לא ניתן להתחיל בבנייה כרגע: חלק מהבקשה עוד לא מוכן.')
            self.assertEqual(S._BLOCK.get()[0], [])
        finally:
            S._BLOCK.set(None)

    def test_after_the_question_only_a_yes_a_name_of_its_list_or_a_whole_order_releases(self):
        """The review of c419bfda, 1: after the question every removal word beside the asked part released it, and 49 of 174 "must stay"
        sentences took the payment. The rule is deleted: a closed yes, a name out of the stored list, or a whole order of the closed
        grammar. One word more, a negation, a condition or a description: nothing leaves."""
        import tests.test_led_conversation as led
        button = led.reply('אם הסיכום נכון, הכפתור למטה מאשר.')
        asked = 'תוציא את התשלום'
        for answer in ('כן', 'תשלום', 'את התשלום', 'רק את התשלום', 'תוריד את התשלום', 'אמרתי לך תוריד את התשלום'):
            got = self._talk([asked, answer], {answer: button})
            self.assertEqual((got[0][0], got[0][1], got[1][1]), (CR.ask_note([P], 'he'), [], [P]), answer)
        stay = [r[0] for r in ASKED if r[2] == [P]] + ['תוציא את המיילים', 'לא רוצה להוריד את התשלום', 'אל תוריד את התשלום', 'אפשר להוריד את התשלום?',
                                                       'התשלום והמיילים', 'תשלום באשראי']
        self.assertGreaterEqual(len(stay), 30)
        for answer in stay:
            self.assertEqual(CR.weigh(answer, [M, P], offer=[P]).release, [], answer)
        for answer in ('לא אמרתי להוריד את התשלום', 'אסור לך להוריד את התשלום', 'אם תוריד את התשלום אני עוזב', 'remove the payment from the menu',
                       'הלקוחות יכולים לבטל את התשלום תוך 14 יום', 'עוד לא החלטתי אם להוריד את התשלום', 'אני רוצה להוריד את התשלום'):
            self.assertEqual(self._talk([asked, answer], {answer: button})[1][1], [], answer)          # on the real turn
        got = self._talk(['תוריד את התשלום מהתפריט', 'לא, רק תוריד את התשלום מהתפריט'], {})
        self.assertEqual([g[1] for g in got], [[], []])

    # Measured on main 190cd4fd with scratch code that calls main's chat_removal.read, with the lobby, the mail and the payment blocking, over
    # every sentence of the one table, the pointing forms and MAIN_SILENT_TOO (246 sentences): the 24 main releases by (each releases the
    # lobby and only it). By every other one of the 246 main releases nothing.
    MAIN_RELEASES = ('תבנה בלי זה', 'תבנה בלי', 'build without it', 'תוריד את זה', 'בלי זה', 'לא צריך', 'לא צריך את זה', 'תבנו בלי זה', 'תעדכן את הבקשה בלי', 'תבנה בלי ותעדכן', 'לא ביקשתי את זה', 'בלי', 'skip', 'remove', 'בלי לובי', 'בלי שידוך שחקנים', 'without it', 'i did not ask for this', 'תוותרו על זה', 'כן, בלי זה', 'בלי הכל', 'לא צריך הכל', 'remove it', 'drop it')
    MAIN_SILENT_TOO = ('תוריד הכל', 'תסיר את זה', 'תבטל את זה', "I don't need it", 'cancel it', 'לא צריך, תודה', 'תמחק הכל', 'תשחרר', 'תשחרר הכל', 'עזוב', 'forget it', 'תעשה מה שאתה יכול', 'לא רוצה את זה', 'בלי כל זה', 'without all of it', 'no need', 'לא חייב', 'וותר על זה', 'תוותר', 'תבטל', 'בטל', 'cancel', 'תסיר', 'תוריד')

    def test_with_nothing_stored_a_pointing_form_takes_what_main_takes_not_more_and_not_less(self):
        """The reviews of c419bfda (2) and of b9f3d316 (2). Less: with a model text before the block line "בלי זה" did nothing, where main
        releases. More: the fallback read this change's widened words, and "תוריד הכל", "תסיר את זה", "cancel it" took the lobby after a
        question about two pictures, where main takes nothing. With nothing stored the reader is main's own, by main's own patterns."""
        import tests.test_led_conversation as led
        lobby, keys = 'game.matchmaking', ['game.matchmaking', M, P]
        self.assertEqual(len(self.MAIN_RELEASES), 24)
        every = list(dict.fromkeys([r[0] for r in LED_TABLE] + list(ONLY_POINTS) + list(self.MAIN_SILENT_TOO) + list(self.MAIN_RELEASES)))
        self.assertGreaterEqual(len(every), 240)
        for said in every:
            got = CR.read(said, plan_keys=keys, blocked=keys, dismissed=[], own=keys, pointable=False)
            took = lobby in (got.keys if got is not None and got.action == 'remove' else [])
            self.assertEqual(took, said in self.MAIN_RELEASES, said)                     # the lobby: exactly as on main, both ways
            if said in self.MAIN_RELEASES:
                self.assertEqual(got.keys, [lobby], said)                                # and nothing that only this change releases
        text_then_block = ('מה עם לובי?', led.reply('אפשר להוסיף גם לובי למשחק.'))         # a model text, no question mark, nothing stored
        pictures = ('יש לי שתי תמונות', led.reply('איזו משתי התמונות לשים בראש העמוד?'))
        for said in self.MAIN_RELEASES:
            with self.subTest(said=said):
                _turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, blocked=(lobby, M), before=text_then_block)
                self.assertEqual(dismissed, [lobby])                                     # the real turn: the lobby goes, the mail stays
        for said in ('תוריד הכל', 'תסיר את זה', 'תבטל את זה', "I don't need it", 'cancel it', 'תמחק הכל'):
            with self.subTest(after_pictures=said):
                _turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, blocked=(lobby, M), before=pictures)
                self.assertEqual(dismissed, [])                                          # main takes nothing by these, and neither does this
        # the mail, which main never releases: the words the block line quotes are asked once, and said again they release it
        got = self._talk(['תבנה בלי', 'תבנה בלי'], {}, blocked=(M,))
        self.assertEqual((got[0][0], got[0][1], got[1][1]), (CR.ask_note([M], 'he'), [], [M]))

    def test_after_a_stored_release_question_a_pointing_form_never_reaches_the_older_reader(self):
        """The review of b9f3d316, 1: after a question about the payment alone, "לא צריך", "לא צריך, תודה" and "לא צריך את זה" kept the
        payment and took the lobby (or the scheduled work): the older reader read the answer as its own pointing form."""
        for other in ('game.matchmaking', 'scheduled_http'):
            for answer in ('לא צריך', 'לא צריך, תודה', 'לא צריך את זה', 'לא', 'בלי זה', 'תבנה בלי'):
                with self.subTest(other=other, answer=answer):
                    got = self._talk(['תוציא את התשלום', answer], {}, blocked=(other, P))
                    self.assertTrue(got[0][0].startswith(CR.ask_note([P], 'he')), got[0][0])
                    self.assertNotIn(other, got[1][1])                                   # what the question did not name never leaves

    def test_the_rest_of_a_message_that_is_asked_about_is_said_not_to_be_in_the_request(self):
        """The review of 6f235d76, 5: "תוריד את התשלום ותוסיף גלריה" lost the gallery in silence, also after the yes."""
        got = self._talk(['תוריד את התשלום ותוסיף גלריה', 'כן'], {})
        self.assertEqual(got[0][0], CR.ask_note([P], 'he') + ' שאר ההודעה עדיין לא נכנס לבקשה: כתבו אותו שוב אחרי התשובה.')
        self.assertEqual([g[1] for g in got], [[], [P]])                        # the yes still answers the stored question
        for plain in ('תוציא את התשלום', 'תשכח מהתשלום', 'אני רוצה אתר בלי תשלום', 'אולי תוריד את התשלום מחר'):
            self.assertEqual(self._talk([plain], {})[0][0], CR.ask_note([P], 'he'), plain)

    def test_both_after_a_question_about_two_pictures_takes_nothing(self):
        """The review of 6f235d76, 2: after a question about two pictures "תוריד את שניהם" took the payment and the mail."""
        import tests.test_led_conversation as led
        pictures = ('יש לי שתי תמונות', led.reply('איזו משתי התמונות לשים בראש העמוד?'))
        for said in ('תוריד את שניהם', 'תמחק הכל', 'remove both'):
            turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, blocked=(M, P), before=pictures)
            self.assertEqual(dismissed, [], said)
            self.assertEqual(turn.reply.split('\n\n')[0], CR.ask_note([P, M], 'he'), said)

    # -- the review of e166ec58: the rule is state, not grammar. Its six rows, each through the real turn ---------------------------------------

    def test_row_1_after_a_question_about_a_video_no_pointing_form_takes_a_part(self):
        import tests.test_led_conversation as led
        video = ('יש לי שאלה', led.reply('רוצים סרטון בעמוד הראשי?'))
        for said in ('תבנה בלי זה', 'תבנה בלי', 'עזוב, תבנה', 'עזוב את זה, תמשיך', 'עזוב תמשיך', 'לא צריך את זה תמשיך', 'לא רוצה את זה, תמשיך הלאה',
                     'לא משנה תמשיך', 'תמשיך בלי זה', 'forget it, continue', 'never mind, continue', "don't need it, build"):
            for flag in (None, True):
                with self.subTest(said=said, flag=flag):
                    last = {**led.reply('בסדר, בלי סרטון.'), **({'release': True} if flag else {})}
                    turn, dismissed, _ctx = self._run(last, said=said, blocked=(M, P), before=video)
                    self.assertEqual(dismissed, [])
                    self.assertNotIn('הסרתי מהתוכנית', turn.reply)

    def test_row_2_a_short_no_answers_the_message_before_it_and_never_takes_another_part(self):
        import tests.test_led_conversation as led
        bit = ('איך משלמים באתר', led.reply('כשיש תשלום באתר הלקוח משלם בכרטיס. להוסיף גם ביט?'))
        for said in ('לא צריך', 'לא רוצה את זה', 'בלי'):
            turn, dismissed, _ctx = self._run(led.reply('בסדר, בלי ביט.'), said=said, blocked=(M, P), before=bit)
            self.assertEqual(dismissed, [], said)
        turn, dismissed, _ctx = self._run(led.reply('בסדר.'), said='לא צריך', blocked=(M, P), before=('יש לי לוגו', led.reply('מצוין, נשלב אותו.')))
        self.assertEqual(dismissed, [])
        for said in ('בטל את זה', 'לא צריך', 'לא רוצה את זה'):                    # right after the payment left by name: the mail is never taken
            got = self._talk(['תוריד את התשלום', said], {said: led.reply('בסדר.')})
            self.assertEqual([g[1] for g in got], [[P], [P]], said)
            self.assertFalse(got[1][0].startswith('הסרתי מהתוכנית'), got[1][0])

    def test_row_3_a_yes_but_with_anything_else_than_names_of_the_question_takes_nothing_and_is_asked_again(self):
        ask = 'להוריד את תשלום באתר ולבנות בלי זה?'
        for said in ('כן אבל רק תשלום בביט', 'כן אבל רק באשראי', 'כן אבל רק תשלום במזומן', 'כן אבל רק אם אין ברירה תוריד תשלום', 'כן אבל רק מייל אחד ביום'):
            got = self._talk(['אפשר בלי תשלום?', said], {})
            self.assertEqual(got[0], (ask, []), said)
            self.assertEqual(got[1], (ask, []), said)                            # nothing leaves, and the question is asked once more
        got = self._talk(['אפשר בלי תשלום?', 'כן אבל רק את התשלום'], {})         # the question's own part, and nothing after it
        self.assertEqual(got[1][1], [P])

    def test_row_4_a_kept_part_that_needs_a_released_one_holds_the_release_and_the_question_says_so(self):
        lobby, many = 'game.matchmaking', 'game.multiplayer'
        from omni_prod.build_readiness import display_name
        for said in ('תוריד את המרובה משתתפים אבל תשאיר את הלובי', 'תשאיר את הלובי ותוריד מרובה משתתפים', 'בלי מרובה משתתפים אבל תשאיר לובי'):
            with self.subTest(said=said):
                got = CR.weigh(said, [many, lobby])
                self.assertEqual((got.release, got.ask, got.needs), ([], [many, lobby], (lobby, many)))
                first, dismissed = self._talk([said], {}, blocked=(many, lobby))[0]
                first = first.split('\n')[0]              # the block text after it also asks; the release question is the one kept
                self.assertEqual(dismissed, [])
                self.assertEqual(first, CR.ask_note([many, lobby], 'he', (lobby, many)))
                self.assertTrue(first.startswith(f'את {display_name(lobby, "he")} אי אפשר לבנות בלי {display_name(many, "he")}. להוריד את '), first)
        self.assertEqual(sorted(self._talk(['תוריד את המרובה משתתפים אבל תשאיר את הלובי', 'כן'], {}, blocked=(many, lobby))[1][1]), [lobby, many])
        self.assertEqual(CR.weigh('תוריד את הלובי אבל תשאיר את המרובה משתתפים', [many, lobby]).release, [lobby])      # the other way round nothing is held

    def test_row_6_said_in_the_customers_own_way_it_is_released_or_asked_and_never_met_with_silence(self):
        import tests.test_led_conversation as led
        S = 'scheduled_http'
        for said, goes, asks in (('עזוב את זה ותתחיל לבנות', [], [P, M, S]), ('כבר אמרתי בלי תשלום', [P], []), ('עכשיו בלי תשלום', [P], []),
                                 ('אין לי צורך בתשלום', [P], []), ('take out the payment', [P], []), ('get rid of the emails', [M], []),
                                 ('תורידי את התשלום', [P], []), ('אמרתי לך בלי תזכורות', [], [S]), ('תוציא את התזכורות', [], [S]),
                                 ('תוריד את התשלומ', [], [P]), ('אני לא צריך שום תשלום', [], [P]), ('תוציא מייל', [], [M])):
            with self.subTest(said=said):
                turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said=said, blocked=(P, M, S))
                self.assertEqual(dismissed, goes)
                first = turn.reply.split('\n\n')[0]
                self.assertTrue(first.startswith('הסרתי מהתוכנית: ') if goes else first == CR.ask_note(asks, 'he'), first)

    def test_the_way_back_without_a_name_restores_what_this_conversation_released_last(self):
        for order, back in (('תוריד את התשלום', 'בעצם תחזיר'), ('תוריד את התשלום', 'התחרטתי תשאיר את התשלום'), ('תוריד את התשלום', 'תחזיר את זה')):
            got = self._talk([order, back], {})
            self.assertEqual([g[1] for g in got], [[P], []], back)
            self.assertTrue(got[1][0].startswith('החזרתי לתוכנית: תשלום באתר'), got[1][0])
        got = self._talk(['תוריד את המיילים', 'תוריד את התשלום', 'בעצם תחזיר'], {})      # the LAST release, not everything
        self.assertEqual(got[2][1], [M])
        self.assertIsNone(CR.read('בעצם תחזיר', plan_keys=[M], blocked=[M], dismissed=[P], own=[M]))       # nothing known as released last: no guess

    def test_bring_back_the_payment_by_its_short_name(self):
        import tests.test_led_conversation as led
        turn, dismissed, _ctx = self._run(led.reply('הבנתי.'), said='תחזיר את התשלום', blocked=(M, P), before=('תוריד את התשלום', led.reply('הבנתי.')))
        self.assertEqual(dismissed, [])
        self.assertTrue(turn.reply.startswith('החזרתי לתוכנית: תשלום באתר'), turn.reply)
        reading = CR.read('תחזיר את האשראי', plan_keys=[M], blocked=[M], dismissed=[P])
        self.assertEqual((reading.action, reading.keys), ('restore', [P]))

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


class TheReleaseQuestionAndTheKeepDetailsQuestion(scheduled.Chat):
    """Two questions that a "כן" can answer live in the chat since #1023: "להוריד את X ולבנות בלי זה?" (this change) and "לשנות כך שפרטים
    אישיים לא יישמרו?" (#1023). A yes or a no answers only the question the last reply asked; a release sentence is no answer to the question
    about keeping details, and the request to keep no details is no answer to the release question. The real chat, the real planner and
    the app's own admission; the model is the deterministic reader with a model's name (as in tests/test_open_decision_short_line.py)."""
    REQUEST = 'אתר למספרה "רון" ללקוחות, רשימת לקוחות עם שם וטלפון שנשמרת. שליחת ניוזלטר שבועי במייל ללקוחות.'
    KEEP_NONE, FORGET = 'לא לשמור פרטים אישיים', 'תשכח מהניוזלטר'

    def setUp(self):
        import os
        from omni_prod.conversation.supervisor import ConversationSupervisor
        from tests.test_open_decision_short_line import Model
        super().setUp()
        for p in (patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1', 'OMNI_INTAKE_MODEL': '1', 'OMNI_INTAKE_CONVERSATION': 'off'}),
                  patch.object(ConversationSupervisor, '_interpreter', lambda *a, **k: Model())):
            p.start()
            self.addCleanup(p.stop)
        for m in (self.REQUEST, 'כן', 'תחליט אתה', 'הטלפון של המספרה 03-5551234', 'סגנון מודרני ונקי', 'מה חסר?'):
            self.say(m)
        self.assertTrue(self.h.repo.latest('prj_1').complete)
        self.assertEqual((self.kept(), self.dismissed()), ('yes', []))           # details are kept, and sending out blocks the build

    def kept(self):
        return (self.h.repo.latest('prj_1').brief.fields.get('personal_data') or {}).get('value')

    def stored(self):
        told = self.store.messages_for('prj_1', limit=50)[-1].get('interpretation') or {}
        return (told.get('confirm') or {}).get('change'), told.get('release_offer'), told.get('release_asked')

    def keep_question(self):
        from omni_prod.intake import keep_none as KN
        return KN.question('ask', 'he')

    def test_a_yes_or_a_no_to_the_keep_details_question_releases_nothing(self):
        for answer, kept in (('כן', 'no'), ('לא', 'yes')):
            with self.subTest(answer):
                self.setUp()
                self.assertEqual(self.say(self.KEEP_NONE).reply, self.keep_question())
                self.assertEqual(self.stored(), (1, None, None))
                self.say(answer)
                self.assertEqual((self.kept(), self.dismissed()), (kept, []))

    def test_a_yes_or_a_no_to_the_release_question_does_not_touch_the_kept_details(self):
        for answer, gone in (('כן', ['outbound']), ('לא', [])):
            with self.subTest(answer):
                self.setUp()
                self.assertTrue(self.say(self.FORGET).reply.startswith(CR.ask_note(['outbound'], 'he')))
                self.assertEqual(self.stored(), (None, ['outbound'], True))
                self.say(answer)
                self.assertEqual((self.kept(), self.dismissed()), ('yes', gone))

    def test_beside_the_keep_details_question_a_pointing_form_or_a_closed_word_releases_nothing_and_no_second_question_is_asked(self):
        for said in ('תשחרר', 'תבנה בלי זה', 'לא צריך', 'תוריד את זה', self.FORGET):
            with self.subTest(said):
                self.setUp()
                self.say(self.KEEP_NONE)
                turn = self.say(said)
                self.assertEqual((self.kept(), self.dismissed()), ('yes', []))
                self.assertTrue(turn.reply.endswith(self.keep_question()), turn.reply)
                self.assertEqual(turn.reply.count('?'), 1)                       # one question on the screen: the one a yes will answer
                self.assertEqual(self.stored(), (2, None, None))
                self.say('כן')                                                   # ... and the yes answers it, and nothing else
                self.assertEqual((self.kept(), self.dismissed()), ('no', []))

    def test_beside_the_keep_details_question_an_order_that_names_its_part_releases_it_says_so_and_is_not_counted_as_an_answer(self):
        for asked in (1, 2):
            with self.subTest(asked):
                self.setUp()
                self.say(self.KEEP_NONE)
                if asked == 2:
                    self.say('מה זה אומר?')                                     # asked a second time
                self.assertEqual(self.stored(), (asked, None, None))
                turn = self.say('תבנה בלי ניוזלטר')
                self.assertEqual((self.kept(), self.dismissed()), ('yes', ['outbound']))
                self.assertTrue(turn.reply.startswith('הסרתי מהתוכנית: שליחה החוצה (מייל / הודעות).'), turn.reply)      # by name, never silently
                self.assertNotIn('הכפתור למטה', turn.reply)                     # no approval button stands beside an open question
                self.assertTrue(turn.reply.endswith('\n\n' + self.keep_question()), turn.reply)
                self.assertEqual(self.stored(), (asked, None, None))             # the same ask: the order did not use one up
                self.say('כן')
                self.assertEqual((self.kept(), self.dismissed()), ('no', ['outbound']))

    def test_the_request_to_keep_no_details_is_no_answer_to_the_release_question(self):
        self.say(self.FORGET)
        turn = self.say(self.KEEP_NONE)
        self.assertEqual(turn.reply, self.keep_question())
        self.assertEqual(self.stored(), (1, None, None))                         # the release question is no longer the open one
        self.assertEqual((self.kept(), self.dismissed()), ('yes', []))
        self.say('כן')
        self.assertEqual((self.kept(), self.dismissed()), ('no', []))            # the yes changed what was asked, and released nothing


if __name__ == '__main__':
    unittest.main()
