"""Warehouse 132, the pre-merge review of PR #565: every place of the REAL conversation that says "the build is blocked" says it in
the customer's words, and none of them loses the sentence at the conversation limit.

Root causes (2026-11-28):
  B1  `_closing_turn` kept the blocker by matching the first words of the reply parts against `T['blocked']`, `T['got']`,
      `T['corrected']` -- the supervisor's two tables (Hebrew and English). The words of a blocker are now the customer's own
      language (feasibility_words._INTRO), which for Arabic is not `T['blocked']`: an Arabic customer at the limit was no
      longer told what blocks the build. The blocker now travels as a `BlockedPart`, kept by what it is.
  I1  the four places of the conversation that say "blocked" (approve_spec, the stage-2 plan, the complete spec's message
      turn, the turn that is still listening) had no test: only a fifth, `_blocked_reply` called directly, had one.
  I2  one sentence covered all seven verification checks and told the customer to "go on and approve" when the check BLOCKS
      the build (feasibility.assess: a core check whose status is not executable) and the 409 refuses that approval. The
      words are keyed by item AND outcome now; a finding on our side has its own intro and promises no recovery.
  I3  `item`, `reason` and the English 409 message went to every customer in the JSON: a customer's account now receives the
      outcome and the words only; the owner's account keeps the rest.

Every test drives the real ConversationSupervisor turn (or the real investor_app route function) with the real gate; no model call,
no network."""
from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import conversation_rehearsal as R
from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import BlockedPart, ConversationSupervisor
from omni_prod.intake.interpreter import DeterministicInterpreter
from omni_prod.planning import feasibility as F
from omni_prod.planning import feasibility_words as FW
from tests.test_conversation_limit import LimitFrom, _reach_approval
from tests.test_conversation_os import MemoryBriefs

LANGS = FW.LANGS
MESSAGE = 'אתר ללקוחות למכירת מטפחות, עם התחברות והרשאות שונות'      # sign-in with roles: the gate blocks it
ANSWERS = {'personal_data': 'no', 'login': 'roles'}
COLOUR = 'הצבע המועדף עליי הוא כחול'
SIGN_IN = 'sign-in (roles)'
AGENT_ON = {'OMNI_INTAKE_AGENT': '1'}


def supervisor() -> ConversationSupervisor:
    return ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())


class Limited(DeterministicInterpreter):
    """The conversation limit: the paid call is refused, the message is still recorded."""

    def interpret(self, message, brief=None):
        out = super().interpret(message, brief)
        out.limit = {'kind': 'turns', 'source': 'reserve'}
        return out


def blocked_spec(lang: str):
    """A conversation whose spec is complete and whose request the gate cannot build (sign-in with roles)."""
    sup = supervisor()
    sup.turn(project_id='p', account_id='a', message=MESSAGE, lang=lang)
    sup.turn(project_id='p', account_id='a', message='', answers=ANSWERS, lang=lang)
    sup.turn(project_id='p', account_id='a', message=COLOUR, lang=lang)       # the last open detail: the spec is complete
    return sup


def ready_spec(lang: str = 'he'):
    """A conversation whose spec is complete and buildable, waiting at the gate-1 approval."""
    sup = R._Supervisor(LimitFrom(start=10 ** 6))
    with mock.patch.dict(os.environ, {**AGENT_ON, 'OMNI_INTAKE_MODEL': '0'}):
        _reach_approval(sup, 'q', list(R.SCENARIOS['doors']['lines']))
    return sup, sup.briefs.latest('q')


class Says(unittest.TestCase):
    def assertSaysTheBlocker(self, reply: str, lang: str, item: str = SIGN_IN, outcome: str = 'BLOCKED'):
        w = FW.words(item, lang, outcome)
        self.assertIn(w['what'], reply, (lang, reply))
        self.assertIn(w['next'], reply, (lang, reply))
        self.assertNotIn(item, reply, lang)                       # never the platform's name for it
        self.assertNotIn('managed identity', reply, lang)         # nor its reason

    def spied(self):
        return mock.patch.object(ConversationSupervisor, '_blocked_reply', side_effect=ConversationSupervisor._blocked_reply)


class TheClosingTurnKeepsTheBlockerInEveryLanguage(Says):
    """B1."""

    def closing(self, lang: str):
        with mock.patch.dict(os.environ, AGENT_ON):
            sup = blocked_spec(lang)
            sup._interpreter = lambda *a, **k: Limited()
            return sup.turn(project_id='p', account_id='a', message='הסגנון המועדף עליי הוא נקי ומודרני', lang=lang)

    def test_hebrew_english_and_arabic_customers_at_the_limit_are_told_what_blocks_the_build(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                t = self.closing(lang)
                self.assertEqual(t.interpretation['limit']['kind'], 'turns')       # it really was the closing turn
                self.assertEqual(t.blocked, [SIGN_IN])
                self.assertSaysTheBlocker(t.reply, lang)

    def test_the_blocker_is_a_tagged_part_and_the_closing_turn_does_not_read_its_words(self):
        """The same Arabic sentence, handed to the closing turn as a plain string, is not kept: only the tag keeps it."""
        self.assertTrue(issubclass(BlockedPart, str))
        with mock.patch.dict(os.environ, AGENT_ON):
            sup = blocked_spec('ar')
            t = sup.turn(project_id='p', account_id='a', message='', answers=ANSWERS, lang='ar')
            from omni_prod.conversation.supervisor import _TXT
            for tagged, kept in ((True, True), (False, False)):
                words = FW.reply([{'item': SIGN_IN, 'outcome': 'BLOCKED'}], 'ar')
                part = BlockedPart(words) if tagged else str(words)
                out = sup._closing_turn('p', t, t.brief_row, {'kind': 'turns', 'source': 'reserve'}, [part], 'ar', _TXT['en'])
                self.assertEqual(words in out.reply, kept, tagged)


class EveryPlaceThatSaysBlockedSaysItInTheCustomersWords(Says):
    """I1: each of the four sites, reached through ConversationSupervisor.turn / approve_spec."""

    def test_the_answer_turn_that_is_still_listening_to_a_blocked_request(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                sup = supervisor()
                sup.turn(project_id='p', account_id='a', message=MESSAGE, lang=lang)
                with self.spied() as spy:
                    t = sup.turn(project_id='p', account_id='a', message='', answers=ANSWERS, lang=lang)
                self.assertEqual(spy.call_count, 1)
                self.assertSaysTheBlocker(t.reply, lang)

    def test_the_message_that_completes_a_spec_the_gate_cannot_build(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                sup = supervisor()
                sup.turn(project_id='p', account_id='a', message=MESSAGE, lang=lang)
                sup.turn(project_id='p', account_id='a', message='', answers=ANSWERS, lang=lang)
                with self.spied() as spy:
                    t = sup.turn(project_id='p', account_id='a', message=COLOUR, lang=lang)
                self.assertEqual(spy.call_count, 1)
                self.assertSaysTheBlocker(t.reply, lang)

    def test_the_spec_approval_of_a_request_the_gate_cannot_build(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                sup = blocked_spec(lang)
                row = sup.briefs.latest('p')
                with self.spied() as spy:
                    t = sup.approve_spec(project_id='p', account_id='a', brief_fingerprint=row.fingerprint, lang=lang)
                self.assertEqual(spy.call_count, 1)
                self.assertSaysTheBlocker(t.reply, lang)

    def test_the_plan_of_stage_two_that_cannot_run(self):
        """The spec passed gate 1; a task of the plan has nobody who can run it: the plan is not executable and says so."""
        from omni_prod.planning.router import AgentSkillRouter
        real = AgentSkillRouter.assign

        def nobody(self_, task):
            a = real(self_, task)
            return {**a, 'executable': False, 'problems': ['agent is NOT_IMPLEMENTED']} if task.task_id == 'T01' else a
        for lang in LANGS:
            with self.subTest(lang=lang):
                sup, row = ready_spec()
                with mock.patch.object(AgentSkillRouter, 'assign', nobody), self.spied() as spy:
                    t = sup.approve_spec(project_id='q', account_id='a', brief_fingerprint=row.fingerprint, lang=lang)
                self.assertEqual(spy.call_count, 1)
                self.assertFalse(t.plan['executable'])
                self.assertSaysTheBlocker(t.reply, lang, 'assignment: T01')
                sent = json.dumps(t.to_dict(lang)['plan'], ensure_ascii=False)          # what a customer's route returns
                for platform in ('assignment: T01', 'agent is NOT_IMPLEMENTED'):
                    self.assertNotIn(platform, sent)
                self.assertIn('assignment: T01', json.dumps(t.to_dict(lang, True)['plan']))   # the owner's account keeps it


class ACheckThatBlocksTheBuildDoesNotSayYouCanApprove(Says):
    """I2, with `capability_status('browser check')` forced to a status that is not executable."""

    def forced(self):
        real = F.R.capability_status
        return mock.patch.object(F.R, 'capability_status', side_effect=lambda n: 'NOT_IMPLEMENTED' if n == 'browser check' else real(n))

    def test_the_gate_marks_it_blocked_and_the_real_turn_says_it_is_on_our_side(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                sup, row = ready_spec()
                with self.forced():
                    finding = [f for f in sup._feasibility(row)['findings'] if f['item'] == 'browser check']
                    self.assertEqual([f['outcome'] for f in finding], [F.BLOCKED])
                    t = sup.approve_spec(project_id='q', account_id='a', brief_fingerprint=row.fingerprint, lang=lang)
                self.assertSaysTheBlocker(t.reply, lang, 'browser check')
                went_on = FW.words('browser check', lang)['next']                   # "you can go on and approve"
                self.assertNotIn(went_on, t.reply)
                self.assertIn(FW._INTRO_STOPPED[lang], t.reply)                    # not "something you asked for"
                self.assertNotIn(FW._INTRO[lang], t.reply)

    def test_the_words_say_whose_side_it_is_and_what_is_true_next(self):
        for lang in LANGS:
            w = FW.words('browser check', lang, 'BLOCKED')
            ours = FW._OURS[lang]
            self.assertEqual(w['next'], ours)
            self.assertNotEqual(w['next'], FW.words('browser check', lang, 'FEASIBLE_WITH_CONSTRAINTS')['next'])
        en = FW.words('browser check', 'en', 'BLOCKED')['next']
        self.assertIn('not yours', en)
        self.assertIn('do not need to change your request', en)
        self.assertNotIn('approve', en.lower())
        self.assertNotIn('few minutes', en)

    def test_a_constraint_that_does_not_block_still_says_you_can_go_on(self):
        for lang in LANGS:
            self.assertEqual(FW.words('browser check', lang, 'FEASIBLE_WITH_CONSTRAINTS'), FW.words('browser check', lang))
            self.assertEqual(FW.words('browser check', lang)['next'], getattr(FW._CHECK, lang)[2])

    def test_the_platforms_side_findings_have_their_own_intro_and_promise_no_recovery(self):
        for item in ('code-writing model', 'registries', 'assignment: T01'):
            for lang in LANGS:
                with self.subTest(item=item, lang=lang):
                    out = FW.reply([{'item': item, 'outcome': 'BLOCKED'}], lang)
                    self.assertTrue(out.startswith(FW._INTRO_STOPPED[lang]), out)
                    self.assertNotIn(FW._INTRO[lang], out)
        for lang, promise in (('en', 'few minutes'), ('he', 'בעוד כמה דקות'), ('ar', 'بعد بضع دقائق')):
            for item in ('code-writing model', 'registries', 'assignment: T01'):
                self.assertNotIn(promise, FW.sentence({'item': item, 'outcome': 'BLOCKED'}, lang))
        # a finding about the request keeps the intro about the request
        self.assertTrue(FW.reply([{'item': SIGN_IN, 'outcome': 'BLOCKED'}], 'en').startswith(FW._INTRO['en']))

    def test_one_sentence_for_the_seven_checks_when_they_all_block(self):
        findings = [{'item': c, 'outcome': 'BLOCKED'} for c in F.CORE_CHECKS]
        self.assertEqual(len(FW.unique(findings)), 1)

    def test_more_than_three_are_counted_without_saying_they_are_alike(self):
        many = [{'item': i, 'outcome': 'BLOCKED'} for i in ('publishing', 'registries', 'code-writing model', 'images')]
        self.assertNotIn('like these', FW.reply(many, 'en'))
        self.assertNotIn('כאלה', FW.reply(many, 'he'))
        self.assertNotIn('مثلها', FW.reply(many, 'ar'))


class ACustomerReceivesTheWordsAndTheOwnerTheRest(unittest.TestCase):
    """I3, on the real functions of the route: the conversation view, and the admission 409."""

    OWNER = 'usr_owner_for_the_test'

    def setUp(self):
        try:
            from omni_prod import investor_app
        except ModuleNotFoundError:
            self.skipTest('needs fastapi (CI)')
        self.app = investor_app
        p = mock.patch.dict(os.environ, {'OMNI_FOUNDER_ACCOUNT_IDS': self.OWNER})
        p.start()
        self.addCleanup(p.stop)

    def plan(self):
        import dataclasses
        from omni_prod import discovery as D
        from omni_prod.intake import contract as C
        from omni_prod.planning.architect import ChiefArchitect
        brief = D.start('אתר לעסק שלי, קוראים לו קפה נועה, בחיפה')
        contract = dataclasses.replace(C.from_brief(brief), authentication_requirements={'mode': 'roles', 'source': 'probe'},
                                       integrations=[{'kind': 'calendar', 'detected_from': 'q', 'status': 'probe'}])
        return brief, ChiefArchitect().plan(contract)

    def routes(self, account_id):
        """The conversation GET and the admission gate, for one account."""
        from omni_prod import discovery as D
        from omni_prod.brief_repository import BriefRow
        brief, plan = self.plan()
        row = BriefRow('brf_1', 'prj_1', 1, brief, D.complete(brief), brief.fingerprint())
        repo = mock.MagicMock()
        repo.latest.return_value = row
        store = mock.MagicMock()
        store.plan_for.return_value = {'plan': plan, 'id': 'pln_1'}
        app = self.app
        with mock.patch.object(app, '_brief_repo', return_value=repo), \
                mock.patch('omni_prod.conversation.store.schema_ready', return_value=True), \
                mock.patch.object(app, '_conversation_store', return_value=store), \
                mock.patch.object(app, '_discovery_account', return_value=SimpleNamespace(id=account_id)), \
                mock.patch.object(app, '_lang', return_value='he'), \
                mock.patch.object(app, '_discovery_view', return_value=None), \
                mock.patch.object(app, '_intake_mode', return_value=SimpleNamespace(mode='deterministic')), \
                mock.patch('omni_prod.conversation.store.history_page', return_value={'messages': [], 'has_older': False, 'before': None}):
            view = app.v28_conversation_get('prj_1', SimpleNamespace(query_params={}))
            with self.assertRaises(app.HTTPException) as caught:
                app._bind_execution_plan('prj_1', row.fingerprint, app._founder(account_id))
        return view, caught.exception

    PLATFORM_TEXT = ('sign-in (roles)', 'integration: calendar', 'managed identity', 'generated-app sign-in',
                     'integration_agent', 'NOT_IMPLEMENTED')

    def test_a_customers_json_carries_no_item_reason_or_platform_message(self):
        view, exc = self.routes('usr_a_customer')
        self.assertEqual(exc.status_code, 409)
        detail = exc.detail
        for where, findings in (('conversation plan', view['plan']['feasibility']['findings']), ('409', detail['findings'])):
            self.assertTrue(findings, where)
            for f in findings:
                self.assertEqual(sorted(f), ['outcome', 'words'], where)
        # the WHOLE plan view of the route (the gaps and the graph problems too), not only the findings
        self.assertTrue(view['plan']['capability_gaps'])
        for gap in view['plan']['capability_gaps']:
            self.assertEqual(sorted(gap), ['outcome', 'words'])
        self.assertEqual(view['plan']['graph_problems'], [])
        text = json.dumps({'view': view['plan'], 'detail': detail}, ensure_ascii=False)
        for platform in self.PLATFORM_TEXT:
            self.assertNotIn(platform, text)
        _, owner = self.routes(self.OWNER)
        source = owner.detail['findings']                      # the findings with their items: what the words are made from
        self.assertEqual(detail['message'], FW.reply(source, 'en'))                         # the customer's words, not the item list
        self.assertEqual(sorted(detail['messages']), sorted(LANGS))
        for lang in LANGS:
            self.assertEqual(detail['messages'][lang], FW.reply(source, lang))
        self.assertNotIn('The build did not start. ', detail['message'])

    def test_the_owners_account_keeps_the_item_the_reason_and_the_technical_message(self):
        view, exc = self.routes(self.OWNER)
        detail = exc.detail
        self.assertTrue(self.app._founder(self.OWNER))
        for findings in (view['plan']['feasibility']['findings'], detail['findings']):
            self.assertTrue(all({'item', 'reason', 'outcome', 'words'} <= set(f) for f in findings))
        self.assertTrue(all({'item', 'reason'} <= set(g) for g in view['plan']['capability_gaps']))
        self.assertIn('sign-in (roles): ', detail['message'])
        self.assertNotIn('messages', detail)

    def test_graph_problems_and_capability_gaps_of_the_plan_view_are_the_owners_alone(self):
        from omni_prod.conversation.supervisor import _plan_view
        _, plan = self.plan()
        plan = {**plan, 'graph_problems': ['task T01 needs skill x, which agent y may not use']}
        customer, owner = _plan_view(plan), _plan_view(plan, True)
        self.assertEqual(customer['graph_problems'], [])
        self.assertEqual(owner['graph_problems'], plan['graph_problems'])
        self.assertNotIn('skill x', json.dumps(customer, ensure_ascii=False))
        self.assertEqual({g['item'] for g in owner['capability_gaps']}, {g['item'] for g in plan['capability_gaps']})

    def test_the_words_are_the_same_for_the_customer_and_the_owner(self):
        mine, _ = self.routes('usr_a_customer')
        theirs, _ = self.routes(self.OWNER)
        words = lambda v: [f['words'] for f in v['plan']['feasibility']['findings']]      # noqa: E731
        self.assertEqual(words(mine), words(theirs))

    def test_every_route_that_returns_the_conversation_view_says_who_is_looking(self):
        """The default is the customer's view; each route passes `_founder(account.id)` -- a route that forgot would
        show the owner's technical lines to nobody, and one that passed True would show them to everybody."""
        src = (Path(__file__).resolve().parents[1] / 'omni_prod' / 'investor_app.py').read_text(encoding='utf-8')
        calls = re.findall(r'_conversation_view\([^\n]*\)', src)
        views = [c for c in calls if not c.startswith('_conversation_view(project_id: ')]
        self.assertGreaterEqual(len(views), 8)
        for c in views:
            self.assertIn('founder=_founder(account.id)', c, c)
        self.assertNotIn('founder=True', src)
        self.assertEqual(self.app._conversation_view.__defaults__[-1], False)               # the default is the customer


if __name__ == '__main__':
    unittest.main()
