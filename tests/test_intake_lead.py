"""V2 WIP-0 (PLAN_V2 section 4; the owner, 2026-12-14): the OMNI_INTAKE_LEAD flag and the meter.

Every test runs the REAL ConversationSupervisor.turn (real registries, feasibility, the creator plan and its price at
gate 2) through tests/intake_lead_cases.py; only the model is replaced (the deterministic reading, or the same reading
reported as a model's). No database, no network, no paid call.

  N7  an unknown value of the flag (an empty one included) raises on every turn, for every account, before anything is
      stored
  N5  the flag off ('0' or unset): the owner's own account gets main's conversation, byte for byte, and no meter
  N4  the flag on ('owner') for any other account: main's conversation, byte for byte, and no meter
  P0  the flag on for the owner's account: the same conversation plus the meter, and nothing else
The same three over the whole corpus (107 single messages, both agent modes): tests/test_intake_lead_corpus.py.

"Main's conversation" is this checkout's own run with the flag's one switch (lead.active) held False, and, for the
owner with the flag on, this checkout's run with the flag unset (the meter removed). No main's text is pinned here
(CLAUDE.md section 4; review of #756, S1): a digest recorded on one main, read from the branch, turns red for every later
pull request that changes an intake reply on purpose. That the flag-off conversation equals main 618c0b8c's is the
one-time proof of this merge, docs/evidence/v2_wip0/identity_main_618c0b8c.json, checked by
scripts/intake_lead_identity.py --against (PR body).
A digest covers every turn, every stored message without its clock, every brief revision with its fingerprint, and the
gate-2 plan with its price (the three rehearsal scenarios reach it).
"""
from __future__ import annotations

import datetime as dt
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

OTHER = H.OTHER
ROLE = {OWNER_ACCOUNT_ID: 'owner', OTHER: 'other'}
_env, _run = H.env, H.run


def _cases():
    """The briefs (5 turns) and the rehearsal scenarios (to the approval, then gate 2), the model scripted."""
    return [c for c in H.identity_cases() if not c[0].startswith('corpus/')]


WIP5_READS_THE_BRIEF = frozenset({'brief/restaurant', 'brief/pilates'})
_MAIN: dict = {}


def _held_off(key, lines, cls, typed, turns, account):
    """The branch's own run with the switch held False, once per test process."""
    if (key, account) not in _MAIN:
        _MAIN[(key, account)] = _run(lines, cls, account=account, flag=None, typed=typed, turns=turns, main=True)
    return _MAIN[(key, account)]


class TheFlag(unittest.TestCase):
    def setUp(self):
        self.agent = mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'})
        self.agent.start()
        self.addCleanup(self.agent.stop)

    def _same_when_unset(self, key, lines, cls, typed, turns, account, got):
        """The flag unset, nothing held: the stored conversation `got` must equal it once the meter is taken out."""
        unset = _run(lines, cls, account=account, flag=None, typed=typed, turns=turns)
        self.assertEqual(unset['lead_keys'], [], key)
        self.assertEqual(got['digest'], unset['digest'], ('flag on vs unset', key, ROLE[account]))

    def test_no_test_of_this_set_pins_a_main(self):
        # review of #756, S1 (CLAUDE.md section 4): a main's digest or sha read from the branch turns every later pull
        # request that changes an intake reply on purpose red; the one-time proof is evidence, not a test
        import re
        here = os.path.dirname(__file__)
        quoted_git_sha = re.compile('[\'"][0-9a-f]' + '{40}[\'"]')
        recorded = 'intake_lead_' + 'identity_main'
        for name in ('intake_lead_cases.py', 'test_intake_lead.py', 'test_intake_lead_corpus.py'):
            text = open(os.path.join(here, name), encoding='utf-8').read()
            self.assertIsNone(quoted_git_sha.search(text), name)
            self.assertNotIn('fixtures/' + recorded, text, name)
            self.assertNotIn('def ' + 'recorded(', text, name)

    def test_the_flag_takes_0_owner_or_unset(self):
        for raw, want in ((None, '0'), ('0', '0'), ('owner', 'owner'), (' owner ', 'owner')):
            with _env(raw):
                self.assertEqual(lead.mode(), want, raw)

    def test_n7_an_unknown_value_raises_on_every_turn_before_anything_is_stored(self):
        for raw in ('', ' ', '1', 'yes', 'Owner', 'accounts', 'on', 'true'):
            for account in (OWNER_ACCOUNT_ID, OTHER):
                with _env(raw):
                    sup = R._Supervisor(DeterministicInterpreter())
                    with self.assertRaises(ValueError, msg=(raw, account)) as caught:
                        sup.turn(project_id='prj_n7', account_id=account, message='אתר למספרה שלי', lang='he')
                    self.assertIn(lead.FLAG, str(caught.exception))
                    self.assertEqual(sup.store.messages_for('prj_n7'), [], (raw, account))
                    self.assertIsNone(sup.briefs.latest('prj_n7'), (raw, account))

    def test_n5_off_the_owner_gets_main_byte_for_byte(self):
        for key, lines, cls, typed, turns, _ in _cases():
            held = _held_off(key, lines, cls, typed, turns, OWNER_ACCOUNT_ID)
            for flag in (None, '0'):
                got = _run(lines, cls, account=OWNER_ACCOUNT_ID, flag=flag, typed=typed, turns=turns)
                self.assertEqual(got['lead_keys'], [], (key, flag))
                self.assertEqual(got['digest'], held['digest'], (key, flag))

    def test_n4_on_another_account_gets_main_byte_for_byte(self):
        for key, lines, cls, typed, turns, _ in _cases():
            got = _run(lines, cls, account=OTHER, flag='owner', typed=typed, turns=turns)
            self.assertEqual(got['lead_keys'], [], key)
            self.assertEqual(got['digest'], _held_off(key, lines, cls, typed, turns, OTHER)['digest'], key)

    def test_p0_on_the_owner_gets_the_same_conversation_and_the_meter(self):
        priced = 0
        for key, lines, cls, typed, turns, _ in _cases():
            got = _run(lines, cls, account=OWNER_ACCOUNT_ID, flag='owner', typed=typed, turns=turns)
            if key in WIP5_READS_THE_BRIEF:
                # V2 WIP-5 (D1): these two briefs state in words what main asks again, so the owner's flagged conversation is
                # NOT main's (tests/test_intake_explicit_brief.py says how); the flag unset / off / another account is
                # (test_n4, test_n5). Nothing else of the set may differ.
                unset = _run(lines, cls, account=OWNER_ACCOUNT_ID, flag=None, typed=typed, turns=turns)
                self.assertNotEqual(got['digest'], unset['digest'], key)
                continue
            self._same_when_unset(key, lines, cls, typed, turns, OWNER_ACCOUNT_ID, got)
            self.assertEqual(got['digest'], _held_off(key, lines, cls, typed, turns, OWNER_ACCOUNT_ID)['digest'], key)
            priced += got['approved']
            stored = got['state']['messages']
            # every reply of a conversation turn; the approval's own reply (gate 2, approve_spec) is not a turn
            replies = [i for i, m in enumerate(stored) if m['role'] == 'assistant'
                       and m['interpretation'].get('intent') != 'approve_spec']
            self.assertEqual(got['lead_keys'], [f'/messages/{i}/interpretation' for i in replies], key)
        self.assertEqual(priced, len(R.SCENARIOS))           # the gate-2 plan and price were compared

    def test_p0_the_meter_counts_every_showing_of_the_conversation(self):
        name = 'restaurant'
        with _env('owner'):
            run = R.converse([H.brief_text(name)], DeterministicInterpreter(), project_id='prj_meter',
                             account_id=OWNER_ACCOUNT_ID, typed=H.BRIEFS[name]['typed'], max_turns=H.BRIEF_TURNS)
        stored = run['supervisor'].store.messages_for('prj_meter', limit=500)
        replies = [m for m in stored if m['role'] == 'assistant']
        counted: dict = {}
        for m in replies:
            meta = m['interpretation']
            for key in lead.shown_keys(meta):
                counted[key] = counted.get(key, 0) + 1
            self.assertEqual(meta['lead']['shown'], counted, m['content'][:80])
            self.assertEqual(meta['lead']['over'], sorted(k for k, n in counted.items() if n > lead.SHOW_LIMIT))
            self.assertNotIn('partial', meta['lead'])
        # WIP-5: the restaurant brief says "ההזמנות נשמרות במסד", so the access question of the baseline loop (PLAN_V2 V13) is
        # not asked any more; the meter still counts every showing, and none is shown more than the limit
        self.assertLessEqual(replies[-1]['interpretation']['lead']['shown'].get('access_scope', 0), lead.SHOW_LIMIT)

    def test_p0_what_is_shown_again_is_counted_again(self):
        """A reply that answers nothing: the open question is shown once more (since #753 the restaurant's own conversation shows nothing twice)."""
        with _env('owner'):
            run = R.converse([H.brief_text('restaurant')], DeterministicInterpreter(), project_id='prj_again', account_id=OWNER_ACCOUNT_ID,
                             typed=H.BRIEFS['restaurant']['typed'], max_turns=1)
            for _ in range(2):
                run['supervisor'].turn(project_id='prj_again', account_id=OWNER_ACCOUNT_ID, message='רגע, לא הבנתי', lang='he')
        metas = [m['interpretation'] for m in run['supervisor'].store.messages_for('prj_again', limit=500) if m['role'] == 'assistant']
        self.assertEqual([m['lead']['shown'].get('unavailable') for m in metas], [1, 2, 3])

    def test_the_meter_says_when_its_read_was_cut(self):
        previous = [{'role': 'assistant', 'interpretation': {'asked': ['style']}}] * 3
        with self.assertLogs('omni_prod.intake.lead', 'WARNING'):
            cut = lead.record(previous, {'asked': ['style']}, read_limit=3)
        self.assertEqual(cut['partial'], {'read': 3, 'read_limit': 3})
        self.assertNotIn('partial', lead.record(previous, {'asked': ['style']}, read_limit=4))


def _pair(i, customer, reply, meta=None, revision=None, at=None):
    at = float(10 * i) if at is None else at
    return [{'role': 'customer', 'content': customer, 'created_at': at},
            {'role': 'assistant', 'content': reply, 'brief_revision': revision, 'created_at': at + 0.5,
             'interpretation': meta or {}}]


class TheMeter(unittest.TestCase):
    """The measures, on rows the test writes, so each is checked against a known answer."""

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

    def test_a_quoted_hint_is_not_a_question(self):
        # review of #756, finding 1: the stock replies end 'או שאלו "מה חסר?".' -- a hint, not a question
        from omni_prod.conversation.supervisor import _TXT
        for lang in ('he', 'en'):
            for key in ('nothing', 'rephrase'):
                self.assertIn('?', _TXT[lang][key])
                self.assertEqual(R.questions_in(_TXT[lang][key]), 0, (lang, key))
                out = R.measure(_pair(1, 'תחליטו אתם על השאר', _TXT[lang][key]), [], {})
                self.assertEqual(out['questions_asked'], 0, (lang, key))
        self.assertEqual(R.questions_in('רק לוודא: האתר אנונימי לגמרי. נכון? (כן / לא)'), 1)
        self.assertEqual(R.questions_in('1. האם יישמרו פרטים? (כי ...) 2. לאילו פריטים לשים תמונה? כתבו רשימה.'), 2)
        # an acronym's mark (ש"ח) is not a quotation: it neither hides a real question nor pairs with the hint's quote
        self.assertEqual(R.questions_in('כמה ש"ח לשיעור? או שאלו "מה חסר?".'), 1)
        self.assertEqual(R.questions_in('המחיר 50 ש"ח. לשלוח תזכורת? או שאלו "מה חסר?".'), 1)

    def test_a_question_asked_again_after_its_numbered_answer(self):
        # the pilates brief on main (review of #756, finding 4): "1 כן, ..." answered question 1, and it came back
        msgs = (_pair(1, 'בריף', '1. האם יישמרו פרטים? 2. לאילו פריטים תמונה?',
                      {'asked': ['personal_data', 'image_items']})
                + _pair(2, '1 כן, שם וטלפון', 'לא בטוח שהבנתי. 1. האם יישמרו פרטים? 2. לאילו פריטים תמונה?',
                        {'asked': ['personal_data', 'image_items']})
                + _pair(3, 'תחליטו אתם', 'עוד שאלה: איזה סגנון?', {'asked': ['style']}))
        out = R.measure(msgs, [], {})
        self.assertEqual(out['asked_after_answer'], [{'turn': 2, 'key': 'personal_data'}])
        self.assertEqual(out['re_asked_settled'], [])            # the product never settled it: the other measure is blind

    def test_a_blocker_past_the_limit_is_repeated(self):
        from omni_prod import discovery as d
        msgs = []
        for i in range(5):
            msgs += _pair(i, 'כן', 'אין חיבור למפות.', {'blocked': ['maps']})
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

    def test_the_clock_of_a_database_row_is_read(self):
        # review of #756, finding 2: intake_messages.created_at is a timestamptz
        t0 = dt.datetime(2026, 12, 14, 10, 0, 0, tzinfo=dt.timezone.utc)
        msgs = _pair(1, 'אתר', 'מה שם העסק?', at=0)
        msgs[0]['created_at'], msgs[1]['created_at'] = t0, t0 + dt.timedelta(milliseconds=1250)
        self.assertEqual(R.measure(msgs, [], {})['ms_per_turn'], [1250])

    def test_a_missing_or_unreadable_clock_is_an_error(self):
        for bad in (None, 'yesterday', dt.datetime(2026, 12, 14, 10, 0, 0)):
            for row in (0, 1):
                msgs = _pair(1, 'אתר', 'מה שם העסק?')
                if bad is None:
                    del msgs[row]['created_at']
                else:
                    msgs[row]['created_at'] = bad
                with self.assertRaises(R.MeasureError, msg=(bad, row)):
                    R.measure(msgs, [], {})
        with self.assertRaises(R.MeasureError):                 # a reply with no customer message before it
            R.measure(_pair(1, 'אתר', 'מה?')[1:], [], {})

    def test_run_scenario_reports_the_meter(self):
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_AGENT': '1'}):
            r = R.run_scenario('doors', H.ScriptedModel())
        for key in ('questions_asked', 're_asked_settled', 'asked_after_answer', 'repeated_block', 'excluded_in_spec',
                    'ms_per_turn'):
            self.assertIn(key, r)
        self.assertEqual(len(r['ms_per_turn']), r['turns'])


if __name__ == '__main__':
    unittest.main()
