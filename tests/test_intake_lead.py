"""V2 WIP-0 (PLAN_V2 section 4; the owner, 2026-12-14): the OMNI_INTAKE_LEAD flag and the meter.

Every test runs the REAL ConversationSupervisor.turn (real registries, feasibility, the creator plan and its price at
gate 2) through tests/intake_lead_cases.py; only the model is replaced (the deterministic reading, or the same reading
reported as a model's). No database, no network, no paid call.

  N7  an unknown value of the flag raises on every turn, for every account, before anything is stored
  N5  the flag off ('0' or unset): the owner's own account gets main's conversation, byte for byte, and no meter
  N4  the flag on ('owner') for any other account: main's conversation, byte for byte, and no meter
  P0  the flag on for the owner's account: the same conversation plus the meter, and nothing else
The same three over the whole corpus (107 single messages, both agent modes): tests/test_intake_lead_corpus.py.

"Main's conversation" is the digest of the run with the flag's one switch (lead.active) held False: every turn, every
stored message without its clock, every brief revision with its fingerprint, and the gate-2 plan with its price. That
the switch held False is main itself was measured once against main 618c0b8c (the pull request's evidence).
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import intake_lead_cases as H  # noqa: E402

from omni_prod import conversation_rehearsal as R  # noqa: E402
from omni_prod.intake import lead  # noqa: E402
from omni_prod.intake.interpreter import DeterministicInterpreter  # noqa: E402
from omni_prod.pricing import OWNER_ACCOUNT_ID  # noqa: E402

OTHER = 'usr_not_the_owner'
TURNS = 5                   # enough for the briefs' loops to show (the restaurant's access question, the pilates list)


_env, _run = H.env, H.run


def _brief_cases():
    # the model scripted (the reading reported as a model's): the briefs take the model branches here; the deterministic
    # interpreter runs the whole corpus in tests/test_intake_lead_corpus.py
    for name in H.BRIEFS:
        yield name, [H.brief_text(name)], H.ScriptedModel, H.BRIEFS[name]['typed'], TURNS
    # the rehearsal's own scenarios reach the spec approval: there the approval is pressed and the gate-2 plan and its
    # price are compared too
    for name, spec in R.SCENARIOS.items():
        yield f'scenario:{name}', list(spec['lines']), H.ScriptedModel, None, R.MAX_TURNS


_MAIN: dict = {}


def _main(case, lines, cls, typed, turns, account):
    """Main's conversation for this case and account, computed once per test process."""
    key = (case, cls.__name__, account)
    if key not in _MAIN:
        _MAIN[key] = _run(lines, cls, account=account, flag=None, typed=typed, turns=turns, main=True)
    return _MAIN[key]


class TheFlag(unittest.TestCase):
    def setUp(self):
        self.agent = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        self.agent.start()
        self.addCleanup(self.agent.stop)

    def test_the_flag_takes_0_owner_or_nothing(self):
        for raw, want in ((None, '0'), ('', '0'), ('0', '0'), ('owner', 'owner'), (' owner ', 'owner')):
            with _env(raw):
                self.assertEqual(lead.mode(), want, raw)

    def test_n7_an_unknown_value_raises_on_every_turn_before_anything_is_stored(self):
        for raw in ('1', 'yes', 'Owner', 'accounts', 'on', 'true'):
            for account in (OWNER_ACCOUNT_ID, OTHER):
                with _env(raw):
                    sup = R._Supervisor(DeterministicInterpreter())
                    with self.assertRaises(ValueError, msg=(raw, account)) as caught:
                        sup.turn(project_id='prj_n7', account_id=account, message='אתר למספרה שלי', lang='he')
                    self.assertIn(lead.FLAG, str(caught.exception))
                    self.assertEqual(sup.store.messages_for('prj_n7'), [], (raw, account))
                    self.assertIsNone(sup.briefs.latest('prj_n7'), (raw, account))

    def test_n5_off_the_owner_gets_main_byte_for_byte(self):
        for case, lines, cls, typed, turns in _brief_cases():
            want = _main(case, lines, cls, typed, turns, OWNER_ACCOUNT_ID)
            for flag in (None, '0'):
                got = _run(lines, cls, account=OWNER_ACCOUNT_ID, flag=flag, typed=typed, turns=turns)
                self.assertEqual(got['lead_keys'], [], (case, flag))
                self.assertEqual(got['digest'], want['digest'], (case, flag))

    def test_n4_on_another_account_gets_main_byte_for_byte(self):
        for case, lines, cls, typed, turns in _brief_cases():
            want = _main(case, lines, cls, typed, turns, OTHER)
            got = _run(lines, cls, account=OTHER, flag='owner', typed=typed, turns=turns)
            self.assertEqual(got['lead_keys'], [], case)
            self.assertEqual(got['digest'], want['digest'], case)

    def test_p0_on_the_owner_gets_the_same_conversation_and_the_meter(self):
        priced = 0
        for case, lines, cls, typed, turns in _brief_cases():
            want = _main(case, lines, cls, typed, turns, OWNER_ACCOUNT_ID)
            got = _run(lines, cls, account=OWNER_ACCOUNT_ID, flag='owner', typed=typed, turns=turns)
            self.assertEqual(got['digest'], want['digest'], case)
            priced += got['approved'] and bool((got['state']['approved'] or {}).get('plan'))
            stored = got['state']['messages']
            # every reply of a conversation turn; the approval's own reply (gate 2, approve_spec) is not a turn
            replies = [i for i, m in enumerate(stored) if m['role'] == 'assistant'
                       and m['interpretation'].get('intent') != 'approve_spec']
            self.assertEqual(got['lead_keys'], [f'/messages/{i}/interpretation' for i in replies], case)
        self.assertEqual(priced, len(R.SCENARIOS))           # the price was compared in each scenario, not by chance

    def test_p0_the_meter_counts_every_showing_of_the_conversation(self):
        name = 'restaurant'
        with _env('owner'):
            run = R.converse([H.brief_text(name)], DeterministicInterpreter(), project_id='prj_meter',
                             account_id=OWNER_ACCOUNT_ID, typed=H.BRIEFS[name]['typed'], max_turns=TURNS)
        stored = run['supervisor'].store.messages_for('prj_meter', limit=500)
        replies = [m for m in stored if m['role'] == 'assistant']
        counted: dict = {}
        for m in replies:
            meta = m['interpretation']
            for key in lead.shown_keys(meta):
                counted[key] = counted.get(key, 0) + 1
            self.assertEqual(meta['lead']['shown'], counted, m['content'][:80])
            self.assertEqual(meta['lead']['over'], sorted(k for k, n in counted.items() if n > lead.SHOW_LIMIT))
        # the baseline's loop is what the meter sees: the access question again and again (PLAN_V2 V13)
        self.assertGreater(replies[-1]['interpretation']['lead']['shown'].get('access_scope', 0), lead.SHOW_LIMIT)

class TheMeter(unittest.TestCase):
    """The five measures, on rows the test writes, so each is checked against a known answer."""

    @staticmethod
    def _rows(*briefs):
        from types import SimpleNamespace
        return [SimpleNamespace(revision=i, brief=b) for i, b in enumerate(briefs, 1)]

    def test_a_question_about_a_settled_field_is_re_asked(self):
        from omni_prod import discovery as d
        settled = d.Brief('אתר למספרה')
        settled.fields['login'] = {'value': 'none', 'source': 'message'}
        msgs = [{'role': 'customer', 'content': 'אתר למספרה, בלי התחברות', 'created_at': 10.0},
                {'role': 'assistant', 'content': 'מה שם העסק?', 'brief_revision': 1, 'created_at': 10.25,
                 'interpretation': {'asked': ['name']}},
                {'role': 'customer', 'content': 'תספורת טובה', 'created_at': 20.0},
                {'role': 'assistant', 'content': 'איזו כניסה? ומי יראה?', 'brief_revision': 1, 'created_at': 21.0,
                 'interpretation': {'asked': ['login'], 'gap_field': 'audience'}}]
        out = R.measure(msgs, self._rows(settled), {})
        self.assertEqual(out['re_asked_settled'], [{'turn': 2, 'key': 'login'}])
        self.assertEqual(out['questions_asked'], 3)
        self.assertEqual(out['ms_per_turn'], [250, 1000])

    def test_a_blocker_past_the_limit_is_repeated(self):
        from omni_prod import discovery as d
        msgs = []
        for i in range(5):
            msgs += [{'role': 'customer', 'content': 'כן'},
                     {'role': 'assistant', 'content': 'אין חיבור למפות.', 'interpretation': {'blocked': ['maps']}}]
        out = R.measure(msgs, self._rows(d.Brief('אתר')), {})
        self.assertEqual(out['block_shows'], {'maps': 5})
        self.assertEqual(out['repeated_block'], 5 - lead.SHOW_LIMIT)
        self.assertEqual(out['re_asked_settled'], [])

    def test_an_exclusion_the_contract_still_carries_is_in_the_spec(self):
        # PLAN_V2 V1 on main: "אל תבנו תשלומים" is not read as a negation, so the contract keeps payments
        from omni_prod import discovery as d
        said = d.Brief('אתר לחנות פרחים. אל תבנו תשלומים וסליקה.')
        out = R.measure([], self._rows(said), {'payments': 'אל תבנו תשלומים וסליקה'})
        self.assertEqual(out['excluded_in_spec'], ['payments'])
        clean = d.Brief('אתר לחנות פרחים, בלי תשלום באתר.')
        self.assertEqual(R.measure([], self._rows(clean), {'payments': 'בלי תשלום באתר'})['excluded_in_spec'], [])

    def test_run_scenario_reports_the_meter(self):
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            r = R.run_scenario('doors', H.ScriptedModel())
        for key in ('questions_asked', 're_asked_settled', 'repeated_block', 'excluded_in_spec', 'ms_per_turn'):
            self.assertIn(key, r)
        self.assertEqual(len(r['ms_per_turn']), r['turns'])


if __name__ == '__main__':
    unittest.main()
