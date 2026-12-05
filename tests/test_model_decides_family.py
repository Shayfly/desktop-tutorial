"""The owner, 2026-12-05: a NEW request's product type is what the conversation model read, not a word list.

Evidence it was broken (production, project prj_4eD1YyMHLT2Onw, 16:49Z): a restaurant brief whose header line is "ראש
הדף: סרטון רקע של מטבח פתוח" was refused with "שיר, סרטון או מוזיקה עוד לא" before any model read it --
`classify_family(BRIEF)` is 'media' on main 07f2cc6f because the word "סרטון" appears and the word "אתר" does not.

The real path is ConversationSupervisor.turn. The model is a stand-in that returns what a model returns (an
Interpretation labelled the way worker_route.merge labels a real model turn); the lane is forced to a model lane, as in
production with a reservation service. Nothing else is faked.
"""
from __future__ import annotations

import unittest
from unittest import mock

from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from omni_prod.intake import lanes
from omni_prod.intake.families import FAMILY_HINT, brief_family, classify_family
from omni_prod.intake.interpreter import DeterministicInterpreter
from tests.test_conversation_os import MemoryBriefs

BRIEF = ('בריף: "אור ומלח", מסעדת שף ים-תיכונית בתל אביב\n\n'
         'העסק: מסעדת שף קטנה בנמל תל אביב, עם 40 מקומות ישיבה.\n\n'
         'עמודים ורכיבים:\n'
         '1. ראש הדף: סרטון רקע של מטבח פתוח, אש ומנות שיוצאות לשולחן, ועליו כותרת וכפתור "הזמנת שולחן".\n'
         '2. התפריט: פתיחים, עיקריות וקינוחים, עם מחירים בשקלים.\n'
         '3. אירועים פרטיים: טופס עם השדות שם, טלפון, תאריך ומספר אורחים.\n'
         '4. צור קשר: כתובת, שעות פתיחה, וכפתורים לוואטסאפ ולאינסטגרם.')
SONG = 'אני רוצה שיר לחתונה של אחותי, משהו שמח בעברית'


class _Model:
    """What the model returns for one message: the deterministic reading with the model's product_family, labelled as
    worker_route.merge labels a real model turn."""
    def __init__(self, family, dropped=(), is_request=True, reply=''):
        self.family, self.dropped, self.history = family, list(dropped), []
        self.is_request, self.reply, self.seen_platform = is_request, reply, None

    def interpret(self, message, brief=None):
        self.seen_platform = getattr(self, 'platform', None)
        out = DeterministicInterpreter().interpret(message, brief)
        out.product_family = self.family
        out.interpreter = 'model:claude-sonnet+deterministic'
        out.dropped = list(self.dropped)
        out.is_request, out.reply = self.is_request, self.reply
        out.cost_usd, out.cost_state, out.reservation_id = '0.0123', 'CONFIRMED', 'res_123'
        return out


def _turn(model, message=BRIEF):
    sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
    with mock.patch.object(ConversationSupervisor, '_classify', return_value=(None, {'lane': lanes.STANDARD, 'task': 'conversation'})), \
            mock.patch.object(ConversationSupervisor, '_interpreter', return_value=model):
        return sup, sup.turn(project_id='p', account_id='a', message=message, lang='he')


class TheModelDecidesTheType(unittest.TestCase):
    def test_the_words_alone_would_refuse_this_brief(self):
        self.assertEqual(classify_family(BRIEF), 'media')       # the bug: why the model must decide

    def test_a_site_with_a_video_in_it_is_a_site(self):
        sup, t = _turn(_Model('website'))
        self.assertIsNone(t.unsupported)
        self.assertNotIn('עוד לא', t.reply)
        self.assertIsNotNone(t.brief_row)
        brief = t.brief_row.brief
        self.assertEqual(brief.hints[FAMILY_HINT], 'website')
        self.assertEqual(brief_family(brief), 'website')       # every reader of the brief now sees a website
        from omni_prod import discovery as d
        self.assertTrue(d.is_website(brief))
        from omni_prod.intake.contract import from_brief
        self.assertEqual(from_brief(brief).product_family, 'website')

    def test_a_real_song_request_is_still_refused_when_the_model_says_so(self):
        sup, t = _turn(_Model('media'), SONG)
        self.assertEqual(t.unsupported, 'media')
        self.assertIsNone(t.brief_row)
        self.assertEqual([a['type'] for a in t.actions], ['describe_web_instead'])

    def test_the_model_wins_over_the_words_in_both_directions(self):
        sup, t = _turn(_Model('game'), 'אתר לעסק שלי, אטליז הגבעה, עם שעות פתיחה וטלפון')
        self.assertEqual(t.unsupported, 'game')

    def test_a_family_the_model_did_not_give_is_decided_by_the_rules_and_logged(self):
        with self.assertLogs('omni_prod.conversation.supervisor', 'INFO') as logs:
            sup, t = _turn(_Model('website', dropped=["product_family 'site'"]))
        self.assertEqual(t.unsupported, 'media')                 # the rules' reading, not a silent website
        self.assertTrue(any('INTAKE_FAMILY source=rules family=media' in line for line in logs.output))

    def test_no_model_turn_keeps_the_rules_and_says_so(self):
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
        with self.assertLogs('omni_prod.conversation.supervisor', 'INFO') as logs:
            t = sup.turn(project_id='p', account_id='a', message=BRIEF, lang='he')
        self.assertEqual(t.unsupported, 'media')
        self.assertTrue(any('source=rules' in line for line in logs.output))

    def test_an_unknown_stored_family_raises(self):
        from omni_prod import discovery as d
        brief = d.start(BRIEF, d.GUIDED)
        brief.hints[FAMILY_HINT] = 'hologram'
        with self.assertRaises(ValueError):
            brief_family(brief)

    def test_a_brief_without_the_hint_reads_its_prompt_as_before(self):
        from omni_prod import discovery as d
        brief = d.start('אתר לעסק שלי, אטליז הגבעה, עם שעות פתיחה וטלפון', d.GUIDED)
        self.assertEqual(brief_family(brief), classify_family(brief.prompt))


class AQuestionIsAnsweredNotTurnedIntoAProduct(unittest.TestCase):
    ASK = 'מה אתה יודע לעשות?'
    ANSWER = 'אני בונה אתרים ואפליקציות רשת שנפתחות בטלפון ובמחשב. מה תרצו לבנות?'

    def test_a_question_gets_the_models_answer_and_no_brief(self):
        sup, t = _turn(_Model('web_app', is_request=False, reply=self.ANSWER), self.ASK)
        self.assertEqual(t.reply, self.ANSWER)
        self.assertIsNone(t.brief_row)
        self.assertEqual(t.questions, [])
        from omni_prod.conversation.supervisor import _TXT
        self.assertNotIn(_TXT['he']['list_intro'], t.reply)

    def test_a_request_still_starts_a_brief(self):
        sup, t = _turn(_Model('website', is_request=True, reply='הבנתי.'), BRIEF)
        self.assertIsNotNone(t.brief_row)

    def test_the_model_is_given_what_the_platform_builds(self):
        model = _Model('web_app', is_request=False, reply=self.ANSWER)
        _turn(model, self.ASK)
        from omni_prod.output_profile import route
        from omni_prod.intake.families import FAMILIES
        self.assertEqual(model.seen_platform['builds_now'], [f for f in FAMILIES if route(f, 'a').supported])
        self.assertIn('mobile_app', model.seen_platform['not_yet'])
        self.assertNotIn('mobile_app', model.seen_platform['builds_now'])

    def test_the_platform_truth_reaches_the_model_on_every_turn(self):
        from omni_prod import discovery as d
        from omni_prod.intake.interpreter import contextual_user
        truth = {'builds_now': ['website'], 'not_yet': ['media']}
        self.assertIn('"builds_now"', contextual_user(self.ASK, None, (), truth))
        self.assertIn('"builds_now"', contextual_user('כן', d.start(BRIEF, d.GUIDED), (), truth))

    def test_an_unreadable_is_request_is_unknown_not_a_guess(self):
        from omni_prod.intake.interpreter import validate_model_output
        raw = ({'language': 'he', 'product_family': 'website', 'proposals': [], 'delegate_rest': False,
                          'requirements': [], 'reply': 'שלום', 'is_request': 'no'})
        interp, dropped = validate_model_output(raw, self.ASK)
        self.assertIsNone(interp.is_request)
        self.assertTrue(any(x.startswith('is_request') for x in dropped))


class ReviewOf678(unittest.TestCase):
    def test_a_paid_question_or_refusal_keeps_its_cost(self):
        for model, msg in ((_Model('web_app', is_request=False, reply='אני בונה אתרים.'), 'מה אתה יודע לעשות?'),
                           (_Model('media'), SONG)):
            with self.subTest(msg):
                sup, t = _turn(model, msg)
                self.assertEqual((str(t.cost_usd), t.cost_state, t.reservation_id), ('0.0123', 'CONFIRMED', 'res_123'))
                stored = [m for m in sup.store.messages_for('p', limit=10) if m['role'] == 'assistant'][-1]
                self.assertTrue(str(stored['interpretation'].get('interpreter', '')).startswith('model'))

    def test_the_gaps_follow_the_models_family(self):
        sup, t = _turn(_Model('website'))
        self.assertEqual((t.gaps or {}).get('kind'), 'website')

    def test_a_question_is_not_carried_into_the_next_brief(self):
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())
        lane = (None, {'lane': lanes.STANDARD, 'task': 'conversation'})
        with mock.patch.object(ConversationSupervisor, '_classify', return_value=lane):
            with mock.patch.object(ConversationSupervisor, '_interpreter',
                                   return_value=_Model('web_app', is_request=False, reply='אני בונה אתרים.')):
                sup.turn(project_id='p', account_id='a', message='מה אתה יודע לעשות?', lang='he')
            with mock.patch.object(ConversationSupervisor, '_interpreter', return_value=_Model('website', reply='הבנתי.')):
                t = sup.turn(project_id='p', account_id='a', message=BRIEF, lang='he')
        self.assertNotIn('מה אתה יודע לעשות', t.brief_row.brief.prompt)


class TheModelIsToldWhatADeliverableIs(unittest.TestCase):
    def test_the_prompt_says_a_site_with_a_video_is_a_website(self):
        from omni_prod.intake.interpreter import SYSTEM
        self.assertIn('CONTAINS a video', SYSTEM)
        self.assertIn('"media" only when the deliverable itself', SYSTEM)


class AnUnhandledErrorLeavesOneLine(unittest.TestCase):
    def test_the_route_and_the_traceback_are_one_log_line(self):
        from fastapi.testclient import TestClient
        from omni_prod import investor_app as app

        def boom():
            raise RuntimeError('the cause, readable')
        app.app.add_api_route('/_test/boom', boom)
        try:
            with self.assertLogs('omni_prod.unhandled', 'ERROR') as logs:
                r = TestClient(app.app, raise_server_exceptions=False).get('/_test/boom')
        finally:
            app.app.router.routes = [x for x in app.app.router.routes if getattr(x, 'path', '') != '/_test/boom']
        self.assertEqual(r.status_code, 500)
        line = [x for x in logs.output if 'UNHANDLED_ERROR' in x]
        self.assertEqual(len(line), 1)
        self.assertIn('GET /_test/boom', line[0])
        self.assertIn('RuntimeError: the cause, readable', line[0])
        self.assertNotIn('\n', line[0])


if __name__ == '__main__':
    unittest.main()
