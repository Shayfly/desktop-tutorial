"""The website engine's reading (docs/design/site-engine.md section 3, package P1; site_content/reading.py).

The conversation tests drive the REAL ConversationSupervisor.turn (tests/test_led_conversation.py's harness): the only stand-in is
the model, whose JSON goes through the real validator and merge. The build tests give the REAL decide() the prompt that
conversation approved (discovery.build_prompt). No network, no database, no paid call.
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_led_conversation as L  # noqa: E402
import intake_lead_cases as H  # noqa: E402

from omni_prod import discovery as d  # noqa: E402
from omni_prod import semantic_capabilities as SEM  # noqa: E402
from omni_prod import site_content as SC  # noqa: E402
from omni_prod.intake import conversation_agent as agent  # noqa: E402
from omni_prod.intake import interpreter as I  # noqa: E402
from omni_prod.intake import model_led as ML  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402
from omni_prod.site_content import full_page as FP  # noqa: E402
from omni_prod.site_content import reading as SR  # noqa: E402
from tests.test_site_full_page import env, request  # noqa: E402

ON = {'OMNI_SITE_FULL_PAGE': 'owner'}
ONE = ('אני רוצה אתר תדמית למסעדה שלי בשם "הפלפל", עמוד אחד עם תפריט. טלפון 03-5551234. בלי תמונות מלאי.')
UNSURE = ('אני רוצה אתר תדמית למסעדה שלי בשם "הפלפל" עם תפריט. טלפון 03-5551234. אולי כמה עמודים, לא בטוח.')
FOUR = 'ארבעה עמודים בבקשה'
ANSWERS = ['תחליטו אתם', 'לא', 'אין כתובת', 'תחליטו אתם', 'כן']


def dec(key, status, evidence):
    return {'key': key, 'decision': status, 'evidence': evidence, 'reason': 'the customer said so'}


def run(first, decisions, *more, account=OWNER_ACCOUNT_ID, flag='ON', extra=None):
    """first message (with the model's decisions for it), the answers the brief needs, then `more`. `extra`: {message: decisions}."""
    by_message = {first: decisions, **(extra or {})}

    def script(n, message, led, brief):
        out = L.natural(n, message, led, brief)
        out['asks_shop'] = out['asks_booking'] = 'not_asked'
        if by_message.get(message):
            out['semantic_decisions'] = by_message[message]
        return out
    env_ = ON if flag == 'ON' else {}
    turns, sup, metas, model = L.drive([first, *ANSWERS, *more], script, account=account, **env_)
    return turns, sup.briefs.latest(L.PROJECT).brief


def card_of(turn):
    return next(a['card'] for a in turn.actions if a['type'] == 'approve_spec')


def rows_of(turn):
    return {r['label']: r['value'] for r in card_of(turn)['rows']}


def prompt_of(brief):
    return d.build_prompt(brief)[0]


class _Built(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.turns, cls.one = run(ONE, [dec('site.pages.several', 'not_required', 'עמוד אחד')])
        cls.prompt = prompt_of(cls.one)

    def decide(self, prompt=None, account=OWNER_ACCOUNT_ID, req=None, **changes):
        with env(**{'OMNI_SITE_ART': 'owner', **changes}):      # the engine needs its picture maker (the integration of P2)
            return SC.decide(prompt or self.prompt, req or request(account), year='2026')

    def with_decisions(self, *decisions, **replace):
        """The approved prompt with another reading line (the line the approval screen's decisions would have written)."""
        head, _ = self.prompt.split(SEM.SITE_LINE_PREFIX)
        out = head + SEM.encode_site(list(decisions))
        for old, new in replace.items():
            out = out.replace(old, new)
        return out


class TheRows(_Built):
    def test_the_card_says_what_he_gets_and_quotes_him(self):
        turn = L.summary_turns(self.turns)[-1]
        rows = rows_of(turn)
        self.assertEqual(rows['מה תקבלו'], 'אתר למסעדה, עמוד אחד, בלי הזמנות, עם תמונות מקוריות ולוגו')
        self.assertEqual(rows['כמה עמודים'], 'עמוד אחד, כתבתם: "עמוד אחד"')
        self.assertEqual(list(rows)[0], 'מה תקבלו')
        self.assertEqual([a['type'] for a in turn.actions], ['approve_spec'])           # the same one button
        for word in ('library', 'section_library', 'legacy', 'free_page', 'מסלול'):
            self.assertNotIn(word, turn.reply, word)

    def test_the_plan_screen_summary_says_the_same(self):
        summary = d.summary(self.one, 'he')
        self.assertEqual(summary['what_you_get'], 'אתר למסעדה, עמוד אחד, בלי הזמנות, עם תמונות מקוריות ולוגו')
        self.assertIn(('כמה עמודים', 'עמוד אחד'), [(x['label'], x['evidence']) for x in summary['semantic_review']])

    def test_the_approved_block_carries_the_reading_and_nothing_else_changed(self):
        self.assertEqual(SEM.read_site(self.prompt), [dec('site.pages.several', 'not_required', 'עמוד אחד')])
        self.assertNotIn(SEM.LINE_PREFIX, self.prompt)           # no capability decision: no capability line, as before
        self.assertIn('site_reading', self.one.assets)

    def test_another_account_and_the_flag_off_keep_no_reading(self):
        for account, flag in ((H.OTHER, 'ON'), (OWNER_ACCOUNT_ID, 'off')):
            turns, brief = run(ONE, [dec('site.pages.several', 'not_required', 'עמוד אחד')], account=account, flag=flag)
            self.assertNotIn('site_reading', brief.assets, (account, flag))
            self.assertEqual(brief.semantic_decisions, [], (account, flag))
            self.assertNotIn(SEM.SITE_LINE_PREFIX, prompt_of(brief), (account, flag))
            self.assertNotIn('what_you_get', d.summary(brief, 'he'), (account, flag))
            for turn in turns:
                self.assertNotIn('מה תקבלו', str(turn.actions), (account, flag))


class TheQuestion(unittest.TestCase):
    def test_an_unclear_request_is_asked_once_and_the_answer_is_built(self):
        turns, brief = run(UNSURE, [dec('site.pages.several', 'uncertain', 'אולי כמה עמודים, לא בטוח')], FOUR,
                           extra={FOUR: [dec('site.pages.several', 'required', 'ארבעה עמודים')]})
        question = SR.question('site.pages.several', 'he')
        asked = turns[-2]
        self.assertIn(question, asked.reply)
        self.assertEqual((asked.gate, [a['type'] for a in asked.actions]), (None, ['edit_requirements']))
        self.assertEqual(sum(question in t.reply for t in turns), 1)
        rows = rows_of(turns[-1])
        self.assertEqual(rows['מה תקבלו'], 'אתר למסעדה, 4 עמודים, בלי הזמנות')
        self.assertIn('כמה עמודים: את זה עדיין אי אפשר לבנות בעיצוב החופשי', turns[-1].reply)
        self.assertEqual(SR.plan_of_brief(brief).mechanism, SR.LIBRARY)

    def test_asked_twice_and_no_more_then_one_page_is_a_declared_choice(self):
        turns, brief = run(UNSURE, [dec('site.pages.several', 'uncertain', 'אולי כמה עמודים, לא בטוח')], 'מה', 'אה', 'נו')
        question = SR.question('site.pages.several', 'he')
        self.assertEqual(sum(question in t.reply for t in turns), SR.ASK_AT_MOST)
        summary = L.summary_turns(turns)[0]
        self.assertIn('לא היה לי ברור כמה עמודים אתם רוצים, אז כתבתי עמוד אחד.', summary.reply)
        self.assertEqual(rows_of(summary)['מה תקבלו'], 'אתר למסעדה, עמוד אחד, בלי הזמנות, עם תמונות מקוריות ולוגו')
        self.assertEqual(SR.plan_of_brief(brief).mechanism, SR.FREE_PAGE)

    def test_words_the_reading_did_not_cover_are_asked_about_never_chosen(self):
        turns, brief = run(ONE.replace('עמוד אחד עם תפריט', 'כמה עמודים ותפריט'), [])
        self.assertTrue(any(SR.question('site.pages.several', 'he') in t.reply for t in turns))
        self.assertEqual(SR.plan_of_brief(brief).unclear, ('site.pages.several',))


class TheModelIsAsked(unittest.TestCase):
    """The addendum and the keys: the owner's account with the flag; everyone else gets today's prompt, byte for byte."""

    def system(self, account, led=True, brief=None, message='אתר לעסק', **flags):
        with env(**flags), L.T._env('owner_led' if led else None, **flags):
            token = agent.for_account(account)
            try:
                with L._Scope(account):
                    return I.system_for(brief, message), I.prompt_version_for(brief, message)
            finally:
                agent.release(token)

    def test_the_owner_with_the_flag(self):
        for led in (True, False):
            system, version = self.system(OWNER_ACCOUNT_ID, led=led, **ON)
            self.assertTrue(system.endswith(SR.MODEL_RULE), led)
            self.assertTrue(version.endswith('+site'), led)

    def test_off_and_another_account_are_byte_for_byte(self):
        for account, flags in ((OWNER_ACCOUNT_ID, {'OMNI_SITE_FULL_PAGE': 'off'}), (H.OTHER, ON), (H.OTHER, {'OMNI_SITE_FULL_PAGE': 'x'})):
            self.assertEqual(self.system(account, led=False, **flags), (I.SYSTEM, I.PROMPT_VERSION), (account, flags))
        self.assertEqual(self.system(OWNER_ACCOUNT_ID, OMNI_SITE_FULL_PAGE='off'), (I.SYSTEM + ML.LED_SYSTEM, ML.LED_PROMPT_VERSION))

    def test_a_game_is_not_asked(self):
        system, _ = self.system(OWNER_ACCOUNT_ID, led=False, message='תבנה לי משחק מירוצים', **ON)
        self.assertEqual(system, I.SYSTEM)

    def test_site_keys_are_unknown_keys_for_anyone_else(self):
        raw = {'reply': 'x', 'proposals': [], 'semantic_decisions': [dec('site.shop', 'required', 'חנות')], 'asks_booking': 'not_asked'}
        for account, want in ((OWNER_ACCOUNT_ID, ['site.shop']), (H.OTHER, [])):
            with env(**ON):
                token = agent.for_account(account)
                try:
                    model, _ = I.validate_model_output(raw, 'אתר עם חנות')
                finally:
                    agent.release(token)
            self.assertEqual([x['key'] for x in model.semantic_decisions], want, account)


class TheTwoAsks(unittest.TestCase):
    """asks_shop / asks_booking: quoted, "not_asked", or nothing. Nothing is not a "no": the customer is asked."""
    SAID = 'אתר למספרה, שאפשר לקבוע בו תור'

    def read(self, **fields):
        with env(**ON):
            token = agent.for_account(OWNER_ACCOUNT_ID)
            try:
                model, _ = I.validate_model_output({'reply': 'x', 'proposals': [], 'semantic_decisions': [], **fields}, self.SAID)
            finally:
                agent.release(token)
        return {x['key']: x['decision'] for x in model.semantic_decisions}

    def test_a_field_left_out_or_not_quoted_becomes_a_question(self):
        self.assertEqual(self.read(), {'site.shop': 'uncertain', 'site.booking': 'uncertain'})
        self.assertEqual(self.read(asks_shop='not_asked', asks_booking='להזמין שולחן'), {'site.booking': 'uncertain'})

    def test_a_quote_is_a_request_and_not_asked_is_nothing(self):
        self.assertEqual(self.read(asks_shop='not_asked', asks_booking='לקבוע בו תור'), {'site.booking': 'required'})

    def test_a_field_left_out_never_overturns_an_earlier_answer(self):
        earlier = [dec('site.booking', 'required', 'לקבוע בו תור')]
        later = SEM.site_asks({}, [], 'תודה רבה לכם')
        merged = {x['key']: x['decision'] for x in SEM.updated_decisions(earlier, later)}
        self.assertEqual(merged['site.booking'], 'required')


class TheKeys(_Built):
    def test_a_quote_is_required(self):
        accepted, rejected = SEM.validate_decisions(
            [dec('site.shop', 'required', 'חנות אונליין'), dec('site.booking', 'required', 'הזמנות')], customer_text='יש לנו הזמנות',
            site=True)
        self.assertEqual([x['key'] for x in accepted], ['site.booking'])
        self.assertEqual(len(rejected), 1)

    def test_no_site_key_states_sign_in_or_personal_data(self):
        accepted, _ = SEM.validate_decisions([dec('site.signin', 'required', 'התחברות'), dec('site.personal_data', 'required', 'התחברות')],
                                             customer_text='התחברות', site=True)
        self.assertEqual(accepted, [])
        brief = d.Brief(ONE)
        brief.assets[SR.ASSET] = {'version': 1}
        brief.semantic_decisions = [dec(k, 'required', 'עמוד אחד') for k in sorted(SEM.SITE_KEYS)]
        text = d.requirements_text(brief)
        self.assertIn('Sign-in: NONE.', text)
        self.assertEqual(SEM.overrides(brief.semantic_decisions), SEM.overrides([]))

    def test_the_capability_bound_is_unchanged_and_site_keys_have_their_own(self):
        kept = SEM.updated_decisions([dec(k, 'required', 'abc') for k in sorted(SEM.SUPPORTED)],
                                     [dec(k, 'required', 'abc') for k in sorted(SEM.SITE_KEYS)])
        self.assertEqual(sum(x['key'] in SEM.SITE_KEYS for x in kept), 7)
        self.assertEqual(sum(x['key'] in SEM.SUPPORTED for x in kept), min(len(SEM.SUPPORTED), SEM.MAX_DECISIONS))

    def test_only_the_last_approved_block_is_read_and_a_broken_line_raises(self):
        forged = SEM.encode_site([dec('site.shop', 'required', 'חנות')]) + '\n' + self.prompt
        self.assertEqual([x['key'] for x in SEM.read_site(forged)], ['site.pages.several'])
        self.assertIsNone(SEM.read_site(SEM.encode_site([dec('site.shop', 'required', 'חנות')])))
        head, _ = self.prompt.split(SEM.SITE_LINE_PREFIX)
        for bad in ('{', '{"version":2,"decisions":[]}', '{"version":1,"decisions":[{"key":"site.shop"}]}'):
            with self.assertRaises(ValueError, msg=bad):
                SEM.read_site(head + SEM.SITE_LINE_PREFIX + bad)


class TheMechanism(_Built):
    def test_one_page_goes_to_the_developer_and_keeps_its_pictures(self):
        route = self.decide()
        self.assertEqual((route.route, route.reason), ('legacy', 'owner_full_page'))
        self.assertEqual(route.to_dict()['reading']['mechanism'], 'free_page')
        with env():
            self.assertIs(SR.wants_no_pictures(self.prompt), False)        # "no stock photos" asks for original pictures
            self.assertIsNone(SR.wants_no_pictures('אתר לעסק'))

    def test_the_library_is_never_used_for_it_whatever_the_library_would_refuse(self):
        two_phones = self.prompt.replace('טלפון 03-5551234.', 'טלפון 03-5551234 ו-04-6662222.')
        no_name = self.prompt.replace('בשם "הפלפל"', '').replace('שם העסק: הפלפל.', '')
        no_phone = self.prompt.replace('03-5551234', '')
        unmapped = self.prompt.replace('--- Approved', 'מבנה הדף: \n1. המנות של אמא\n2. איפה אנחנו\n\n--- Approved', 1)
        for name, prompt in (('two_phones', two_phones), ('no_name', no_name), ('no_phone', no_phone), ('unmapped', unmapped),
                             ('library off', self.prompt)):
            route = self.decide(prompt, **({'OMNI_SITE_LIBRARY': 'off'} if name == 'library off' else {}))
            self.assertEqual((route.route, route.reason), ('legacy', 'owner_full_page'), name)
            self.assertTrue(route.contract_fp and route.title, name)
            with env():
                sheet = SC.facts.fact_sheet(prompt) if hasattr(SC, 'facts') else None
                FP.canon_of(prompt, wa=FP.wa_url(sheet) if sheet else None, year=route.year, domain=None)

    def test_the_words_no_longer_choose(self):
        prompt = self.prompt.replace('עמוד אחד עם תפריט', 'עמוד אחד עם תפריט, לא כמה עמודים ולא קטלוג')
        self.assertEqual(self.decide(prompt).reason, 'owner_full_page')

    def test_a_half_set_engine_refuses_before_anything_is_paid(self):
        for flag in ('OMNI_SITE_FULL_PAGE', 'OMNI_SITE_CREW', 'OMNI_SITE_CREW_CODE', 'OMNI_SITE_CREW_CODE_REVIEW', 'OMNI_SITE_ART'):
            with self.assertRaises(SR.SiteEngineNotConfigured) as caught:
                self.decide(**{flag: 'off'})
            self.assertIn('מנוע האתרים לא מוגדר במלואו', str(caught.exception))
            self.assertIn(f'{flag}=owner', str(caught.exception))
        for req in (request(economics_quote={'components': {'llm_maximum_usd': '2', 'nightly_selftest': True}}),
                    {'user_id': OWNER_ACCOUNT_ID}):
            with self.assertRaises(SR.SiteEngineNotConfigured):
                self.decide(req=req)
        with env(OMNI_SITE_CREW_CODE='off'):
            engine = mock.Mock(spec=['core'])
            with self.assertRaises(SR.SiteEngineNotConfigured):
                SC.install(engine, prompt=self.prompt, gateway=None, request=request())

    def test_another_account_is_decided_by_the_old_rules(self):
        with mock.patch.object(SR, 'plan_of_prompt', side_effect=AssertionError('another account is never read')):
            other = self.decide(account='usr_someone_else')
        self.assertEqual((other.route, other.reason), ('section_library', 'all preconditions hold'))
        self.assertNotIn('reading', other.to_dict())

    def test_booking_goes_to_the_code_builder_by_name(self):
        prompt = self.with_decisions(dec('site.booking', 'required', 'הזמנת שולחן'))
        route = self.decide(prompt)
        self.assertEqual((route.route, route.reason), ('legacy', 'reading: booking'))
        with env():
            found = SR.plan_of_prompt(prompt)
        self.assertIn('עם הזמנות אונליין', SR.line(found, prompt, 'he'))
        self.assertIn('הזמנות אונליין: את זה עדיין אי אפשר', ' '.join(SR.notes(found, 'he')))
        self.assertIn('לא שומר נתונים של מבקרים', ' '.join(SR.notes(found, 'he')))

    def test_several_pages_are_never_one_page(self):
        prompt = self.with_decisions(dec('site.pages.several', 'required', 'כמה עמודים'))
        route = self.decide(prompt, OMNI_SITE_PAGES='on')
        self.assertEqual(route.route, 'section_library')
        self.assertNotIn(route.site_kind, (None, 'landing'))
        self.assertEqual(route.to_dict()['reading']['mechanism'], 'library')
        off = self.decide(prompt, OMNI_SITE_PAGES='off')
        self.assertEqual(off.route, 'legacy')
        self.assertTrue(off.reason.startswith('reading_pages'), off.reason)
        with env(OMNI_SITE_PAGES='on'):
            self.assertFalse(SC.full_page_takes(OWNER_ACCOUNT_ID, route.palette, prompt, outline=False))
            self.assertTrue(SC.full_page_takes(OWNER_ACCOUNT_ID, route.palette, self.prompt, outline=False))


class ThePlan(unittest.TestCase):
    def test_the_table_of_section_3(self):
        ev = 'abc'
        for decisions, content, hebrew, mechanism in (
                ([], True, True, 'free_page'),
                ([dec('site.pages.several', 'required', ev)], True, True, 'library'),
                ([dec('site.catalogue', 'required', ev)], True, True, 'library'),
                ([dec('site.shop', 'required', ev)], True, True, 'code'),
                ([dec('site.booking', 'required', ev)], True, True, 'code'),
                ([dec('site.owner_edits', 'required', ev)], True, True, 'code'),
                ([], False, True, 'code'),
                ([], True, False, 'code'),
                ([dec('site.pictures.none', 'required', ev)], True, True, 'free_page'),
                ([dec('site.shop', 'uncertain', ev)], True, True, 'free_page')):
            found = SR.plan(decisions, text='', content_only=content, hebrew=hebrew)
            self.assertEqual(found.mechanism, mechanism, (decisions, content, hebrew))
        self.assertEqual(SR.plan([dec('site.shop', 'uncertain', ev)], text='', content_only=True, hebrew=True).unclear, ('site.shop',))
        self.assertEqual(SR.plan([dec('site.pictures.none', 'uncertain', ev)], text='', content_only=True, hebrew=True).unclear, ())
        self.assertEqual(SR.plan([], text='אני רוצה לעדכן בעצמי את התפריט', content_only=True, hebrew=True).unclear, ('site.owner_edits',))


if __name__ == '__main__':
    unittest.main()
