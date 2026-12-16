"""The loop in the owner's live free conversation (2026-12-16 ~20:02 UTC, flag `owner`, a football-league mobile game): the same fixed question
"הבקשה עכשיו כוללת משהו ששומר מידע. האם האתר שומר מידע?" came back five times or more whatever he answered, and the summary never appeared.

ROOT CAUSE (code, reproduced on main with every flag off, `docs/evidence/free_conversation/owner_loop_replay.txt`): discovery.requirements_text writes the
platform's own decision line "stores nothing" for a game (canvas_game_v1 is one page; progress stays on the device). The brief said
"התקדמות העונה נשמרת במכשיר": the cues "נשמרת"/"נשמר" were read as a storing capability, so persistence.resolve turned the platform's decision STALE and
the build contract asked "האם האתר שומר מידע?". For a game that question has no card (`content_only` is web-only and is dropped on save), no field and
no reader of a typed answer: nothing the customer wrote could ever settle it. Nothing counted it either: it is a contract question in words
(`contract_asked`), outside the `asked` ids the never-twice rule reads, so the layer asked it for ever. The model's words said "now I show you the
summary" because the writer was never told, and was not stopped from promising, what the layer does this turn.

  L  the loop: a game brief with progress on the device reaches the summary and the price, flag off and on
  B  a contract question in words that nothing can answer is recorded as asked, so its second ask closes loudly (the bound)
  S  a question the customer's own words already answered ("אין התחברות") is not asked by the model
  P  the model never promises a summary or a build the layer is not doing this turn
"""
from __future__ import annotations

import logging
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402
import test_free_conversation as T  # noqa: E402
import test_free_conversation_writer as W  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod import discovery as d  # noqa: E402
from omni_prod.intake import free_conversation as FC  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

GAME = (T.GAME + ' התקדמות העונה נשמרת במכשיר. מה אין במשחק: אין תשלומים, אין התחברות או חשבון, אין איסוף מידע אישי.')
QUESTION = 'האם האתר שומר מידע?'


def play(lines, *, flag, writer=None, lead=False):
    env = {**T.GAME_ENV, **({'OMNI_INTAKE_LEAD': 'owner'} if lead else {})}
    return W.drive(lines, writer=writer, flag=flag, **env)


class L_TheLoop(unittest.TestCase):
    ANSWERS = ['שוער וכדור באצטדיון בלילה', 'כן', 'לא', 'כן, זה נכון', 'לא', 'כן']

    def check(self, turns, metas):
        for t, m in zip(turns, metas):
            self.assertNotIn(QUESTION, t.reply, t.reply)
            self.assertNotIn(m.get('contract_asked'), ('persistence', 'persistence_stale'), m)
            self.assertFalse(set(m.get('gate1_held') or ()) & set(('persistence', 'persistence_stale')), m)
        summary = [t for t in turns if t.gate == 'spec' and any(a['type'] == 'approve_spec' for a in t.actions)]
        self.assertTrue(summary, [t.reply[-80:] for t in turns])
        self.assertIn('הערכה: הבנייה תוריד', summary[0].reply)             # the summary carries the price range

    def test_l_a_game_with_progress_on_the_device_reaches_the_summary_flag_off(self):
        turns, _sup, metas = play([GAME] + self.ANSWERS, flag=None)
        self.check(turns, metas)

    def test_l_and_with_the_flag_on_the_lead_reader_and_the_writer(self):
        model = W.FakeModel(W.natural)
        turns, _sup, metas = play([GAME] + self.ANSWERS, flag='owner', writer=model, lead=True)
        self.check(turns, metas)
        self.assertEqual(len(turns), len(self.ANSWERS) + 1)

    def test_l_the_build_contract_asks_no_persistence_question_for_a_game_but_still_asks_a_site(self):
        from omni_prod.product_architect import ProductArchitect
        os.environ.update(T.GAME_ENV)
        try:
            game = d.start(GAME, d.GUIDED)
            self.assertTrue(d.is_game(game))
            ids = [q.id for q in ProductArchitect().compile(d.build_prompt(game)[0], project_id='x', contract_version=1).unresolved_questions]
            self.assertNotIn('persistence_stale', ids)
            self.assertNotIn('persistence', ids)
            site = d.start('אתר לעסק שלי. הלקוחות מזמינים והזמנות נשמרות ברשימה.', d.GUIDED)
            for field_, value in (('content_only', 'yes'), ('personal_data', 'no'), ('login', 'none')):      # "stores nothing" answered, then it stores
                site.fields[field_] = {'value': value, 'source': 'answer'}
            sids = [q.id for q in ProductArchitect().compile(d.build_prompt(site)[0], project_id='x', contract_version=1).unresolved_questions]
            self.assertIn('persistence_stale', sids)                       # a site that stores still asks (the rule is unchanged for it)
        finally:
            for k in T.GAME_ENV:
                os.environ.pop(k, None)


class B_TheBound(unittest.TestCase):
    def finish(self, previous_asked, *, contract='persistence_stale'):
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            t0 = sup.turn(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, message='אני רוצה אתר לעסק שלי', lang='he')
            if previous_asked:
                sup.store.add_message(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, role='assistant', content='שאלה',
                                      interpretation={'asked': [previous_asked]})
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'שאלה אחת לפני שממשיכים: ' + QUESTION, None, [])
                turn.brief_row = t0.brief_row
                turn.interpretation = {'contract_asked': contract}
                with self.assertLogs('omni_prod', 'ERROR') as logs:
                    logging.getLogger('omni_prod').error('probe')
                    sup._fc_finish(W.PROJECT, turn, 'he', 'לא', None, None)
            finally:
                FC.leave(token)
        return turn, '\n'.join(logs.output)

    def test_b_the_first_ask_is_recorded_and_not_closed(self):
        turn, log = self.finish(None)
        self.assertEqual(list(turn.asked_in_words), ['persistence_stale'])
        self.assertNotIn('FC_REPEAT_CLOSED', log)

    def test_b_the_second_ask_closes_loudly_with_the_way_on(self):
        turn, log = self.finish('persistence_stale')
        self.assertIn('FC_REPEAT_CLOSED', log)
        self.assertEqual(turn.reply, FC.closed_words('he'))
        self.assertTrue(any(a['type'] == 'edit_requirements' for a in turn.actions))

    def test_b_another_contract_question_is_untouched(self):
        turn, log = self.finish('image_subject', contract='image_subject')
        self.assertNotIn('FC_REPEAT_CLOSED', log)
        self.assertEqual(list(getattr(turn, 'asked_in_words', None) or ()), [])


class S_ASettledQuestion(unittest.TestCase):
    def finish(self, customer, question):
        from omni_prod.conversation.supervisor import Turn
        with T._env('owner', OMNI_INTAKE_AGENT='1'):
            sup = R._Supervisor(H.ScriptedModel())
            t0 = sup.turn(project_id=W.PROJECT, account_id=OWNER_ACCOUNT_ID, message=customer, lang='he')
            token = FC.enter(OWNER_ACCOUNT_ID)
            try:
                turn = Turn('requirements', 'he', 'שלום! הבנתי את הבקשה. ' + question, None, [])
                turn.brief_row = t0.brief_row
                turn.fc_model_words = True
                sup._fc_finish(W.PROJECT, turn, 'he', customer, None, None)
            finally:
                FC.leave(token)
        return turn

    def test_s_a_question_about_what_the_customer_excluded_is_not_asked(self):
        turn = self.finish('אני רוצה משחק. אין התחברות או חשבון, אין תשלומים, אין איסוף מידע אישי.', 'האם צריך התחברות עם סיסמה?')
        self.assertNotIn('התחברות', turn.reply)
        self.assertNotIn('סיסמה', turn.reply)
        self.assertTrue((turn.interpretation or {}).get('fc', {}).get('dropped_settled_question'))

    def test_s_a_question_about_something_the_customer_did_not_settle_stays(self):
        turn = self.finish('אני רוצה אתר לעסק שלי עם התחברות ללקוחות.', 'האם צריך התחברות עם סיסמה?')
        self.assertIn('התחברות', turn.reply)
        self.assertEqual(FC.question_count(turn.reply), 1)

    def test_s_the_excluded_topics_are_read_from_the_customers_negations_only(self):
        self.assertEqual(FC.excluded_topics('אין התחברות או חשבון, אין תשלומים, אין איסוף מידע אישי'), {'login', 'payment', 'personal'})
        self.assertEqual(FC.excluded_topics('אני רוצה התחברות ותשלום'), set())


class P_NoPromise(unittest.TestCase):
    def test_p_a_promise_of_a_summary_or_a_build_is_refused_unless_the_layer_shows_it(self):
        for text in ('מעולה, זה סגור. עכשיו אני מציג לך סיכום של מה שהבנתי. כתבו לי מה לשנות.', 'הבנתי, נתחיל לבנות עוד רגע. כתבו לי מה לשנות.'):
            refused = FC.check_words(W.env_json(text), lang='he', mode='reply', ask_id=None)
            self.assertIsNone(refused.text, text)
            self.assertEqual(FC.refusal_class(refused.problems[0]), 'promise')
            self.assertIsNotNone(FC.check_words(W.env_json(text), lang='he', mode='reply', ask_id=None, summary_due=True, has_button=True).text)
        self.assertIsNotNone(FC.check_words(W.env_json('הבנתי, תודה. כתבו לי מה לשנות.'), lang='he', mode='reply', ask_id=None).text)


if __name__ == '__main__':
    unittest.main()
