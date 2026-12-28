"""The brief judge, stage 1: report only (omni_prod/brief_judge.py, OMNI_BRIEF_JUDGE, the owner 2026-12-28). No browser, no live call. EVERY model answer here is
SCRIPTED: these tests prove the plumbing (what is sent, what is refused, what is said, what is never touched) and NOT the quality of a model's judgement.
Mutations: tests/negative_controls/brief_judge.json.

REAL here: brief_judge, design_review.DesignCritic, the free game's engine, its probe executor and VerificationGroup, playtest_review's cap, slots and journal
protocol. DOUBLED: the model, the browser's play, the judge's run without a model and the journal's table."""
from __future__ import annotations

import json
import os
import subprocess
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import brief_judge as BJ
from omni_prod.design_review import _SYSTEM, DesignCritic
from omni_prod.game_free import builder as B, judge as J, playtest_review as R
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.verification_group import VerificationGroup
from omni_prod.visual_qa import VisualQAExecutor
from tests import test_game_free_picture_returns as PR
from tests.test_game_free_playtest_review import FakeJournal

ROOT = Path(__file__).resolve().parents[1]
ON = {'OMNI_BRIEF_JUDGE': 'owner'}
REQUEST = 'a football game with one ball and a referee, without foxes'
SHOTS = {'desktop': b'\xff\xd8desk', 'mobile': b'\xff\xd8mob'}


def ask(quote, seen='yes', picture=''):
    return {'quote': quote, 'seen': seen, 'picture': picture}


class Gw:
    """A gateway double: answers in order, records what it was sent."""
    accepts_task_tag = True

    def __init__(self, *answers):
        self.answers, self.calls, self.last_usage = list(answers), [], None

    def complete_json(self, **kw):
        self.calls.append(kw)
        self.last_usage = SimpleNamespace(model='gemini-3.8-flash', input_tokens=6000, output_tokens=800)
        out = self.answers.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


class TheFlag(unittest.TestCase):
    def test_off_by_default_owner_only_and_an_unknown_value_raises(self):
        self.assertEqual(BJ.mode({}), 'off')
        self.assertEqual(BJ.mode({'OMNI_BRIEF_JUDGE': ' Owner '}), 'owner')
        for bad in ('on', '1', 'all', 'true'):
            with self.assertRaises(ValueError, msg=bad):
                BJ.mode({'OMNI_BRIEF_JUDGE': bad})
        self.assertTrue(BJ.enabled(OWNER_ACCOUNT_ID, ON))
        self.assertFalse(BJ.enabled('usr_someone_else', ON))
        self.assertFalse(BJ.enabled(OWNER_ACCOUNT_ID, {}))

    def test_with_the_flag_off_or_on_another_account_nothing_is_attached_and_the_build_is_untouched(self):
        for env, user in (({}, OWNER_ACCOUNT_ID), ({'OMNI_BRIEF_JUDGE': 'off'}, OWNER_ACCOUNT_ID), (ON, 'usr_other')):
            engine, result = SimpleNamespace(executor=None), SimpleNamespace(repository={}, status='ready')
            with mock.patch.dict(os.environ, env):
                BJ.attach(engine, {'user_id': user}, REQUEST)
                self.assertIs(BJ.run(engine, result), result)
            self.assertEqual((BJ.evidence(engine), sorted(vars(engine))), ({}, ['executor']), env)

    def test_a_stand_in_engine_that_nothing_was_attached_to_is_not_judged(self):
        # found on the worker's own harnesses: an engine that answers every attribute read as attached, and the build died in run()
        engine, result = mock.MagicMock(), SimpleNamespace(repository={}, status='ready')
        BJ.attach(engine, {'user_id': 'usr_someone_else'}, REQUEST)
        self.assertIs(BJ.run(engine, result), result)
        self.assertEqual(BJ.evidence(engine), {})

    def test_the_design_critics_request_with_the_flag_off_is_the_one_main_sends(self):
        gw = Gw({'score': 80, 'findings': []})
        critic = DesignCritic(gw, request_text=REQUEST)
        spec = SimpleNamespace(title='t', summary='s', requirements=())
        out = critic.review(spec=spec, shots=SHOTS)
        self.assertEqual(gw.calls[0], {'system': _SYSTEM, 'max_tokens': 2500, 'task': 'review', 'images': (SHOTS['desktop'], SHOTS['mobile']),
                                       'user': json.dumps({'customer_request': REQUEST, 'product': {'title': 't', 'summary': 's', 'requirements': []},
                                                           'screenshots': ['desktop', 'mobile']}, ensure_ascii=False)})
        self.assertEqual(sorted(out), ['findings', 'model', 'round', 'score', 'status', 'summary'])
        self.assertEqual(critic.judged, {})


class TheAskedList(unittest.TestCase):
    def test_an_invented_quote_is_refused(self):
        items, refused = BJ.check_asked([ask('a referee', 'no'), ask('a red car', 'no')], REQUEST, ())
        self.assertEqual([i['quote'] for i in items], ['a referee'])
        self.assertEqual(len(refused), 1)

    def test_a_negated_request_is_never_judged_as_missing(self):
        for quote, request in (('foxes', REQUEST), ('שועלים', 'משחק כדורגל בלי שועלים')):
            items, refused = BJ.check_asked([ask(quote, 'no')], request, ())
            self.assertEqual((items, len(refused)), ([], 1), request)

    def test_an_answer_that_is_not_a_list_is_not_checked_and_an_unknown_verdict_is_refused(self):
        self.assertIsNone(BJ.check_asked(None, REQUEST, ()))
        items, refused = BJ.check_asked([ask('a referee', 'maybe')], REQUEST, ())
        self.assertEqual((items, len(refused)), ([], 1))

    def test_no_needs_two_looks_that_agree(self):
        def looks(second):
            items, _ = BJ.check_asked([ask('a referee', 'no')], REQUEST, ())
            return BJ.confirm(items, second)[0]
        self.assertEqual(looks([{'quote': 'a referee', 'seen': 'no'}])['seen'], 'no')
        for second in ([{'quote': 'a referee', 'seen': 'yes'}], [{'quote': 'a referee', 'seen': 'cannot_tell'}], [{'quote': 'one ball', 'seen': 'no'}], [], None):
            self.assertEqual(looks(second)['seen'], 'cannot_tell', second)

    def test_the_summary_is_in_the_builds_language_and_a_thing_not_checked_is_never_a_pass(self):
        record = {'asked': [{'quote': 'a referee', 'seen': 'no'}, {'quote': 'one ball', 'seen': 'cannot_tell'}]}
        self.assertEqual(BJ.lines(record, 'en'), ['You asked for this and we did not see it in the pictures: "a referee"',
                                                  'You asked for this and we could not judge it from pictures: "one ball"'])
        self.assertTrue(BJ.lines(record, 'he')[0].startswith('ביקשת ולא ראינו'))
        self.assertTrue(BJ.lines(record, 'ar')[0].startswith('طلبت ولم نره'))
        all_seen = {'asked': [{'quote': 'one ball', 'seen': 'yes'}]}
        self.assertEqual(BJ.lines(all_seen, 'en'), ['Everything of your request that we could check is seen in the pictures.'])
        for why in ('outage', 'invalid', 'budget', 'time'):
            record = {'asked': [{'quote': 'one ball', 'seen': 'yes'}]}
            BJ.not_checked(record, 'asked', why)
            out = BJ.lines(record, 'en')
            self.assertNotIn('Everything', ' '.join(out))
            self.assertTrue(out[0].startswith('Not checked: what you asked for ('), out)


class ASite(unittest.TestCase):
    """The design critic's one call, then the judge at the end."""

    def build(self, *answers, shipped=None, flow=None, left=1000, raise_first=None):
        gw = Gw(raise_first or {'score': 80, 'findings': [], 'asked': list(answers[0])}, *answers[1:])
        visual = VisualQAExecutor(None)
        visual.design_critic = critic = DesignCritic(gw, request_text=REQUEST)
        engine = SimpleNamespace(executor=visual, time_left=lambda: left)
        if flow is not None:
            engine.gate_modes, engine.click_flow_check = {'FLOW': 'warn'}, _flow(flow)
        with mock.patch.dict(os.environ, ON), mock.patch('omni_prod.game_kit.builder.is_game_build', lambda request: False):
            BJ.attach(engine, {'user_id': OWNER_ACCOUNT_ID}, REQUEST)
            review = critic.review(spec=SimpleNamespace(title='t', summary='s', requirements=()), shots=SHOTS)
            self.failures = critic.failures(review)
            visual.last_shots = dict(shipped or SHOTS)
            result = SimpleNamespace(repository={'index.html': '<p>x</p>'}, status='ready')
            self.assertIs(BJ.run(engine, result), result, 'the judge changes no build')
        self.gw = gw
        return BJ.evidence(engine)['brief_judge']

    def test_the_one_call_also_lists_what_was_asked_and_a_no_triggers_no_repair(self):
        record = self.build([ask('a referee', 'no'), ask('one ball', 'yes', 'desktop')], {'asked': [ask('a referee', 'no')]})
        self.assertIn('"asked"', self.gw.calls[0]['system'])
        self.assertEqual(self.gw.calls[0]['max_tokens'], 4000)
        self.assertEqual(self.failures, (), 'an asked item that is not seen never becomes a repair')
        self.assertEqual(len(self.gw.calls), 2)
        self.assertNotIn('a referee": "no', self.gw.calls[1]['user'])
        self.assertEqual(json.loads(self.gw.calls[1]['user']), {'requests': ['a referee']}, 'the second look is blind: the words only')
        self.assertEqual([(i['quote'], i['seen'], i['looks']) for i in record['asked']], [('a referee', 'no', ['no', 'no']), ('one ball', 'yes', ['yes'])])
        self.assertIn('did not see it in the pictures: "a referee"', record['lines'][0])
        self.assertEqual(record['picture_sha256'], [BJ.sha(v) for v in SHOTS.values()])
        self.assertTrue(record['repository_sha256'])

    def test_disagreement_is_cannot_tell(self):
        record = self.build([ask('a referee', 'no')], {'asked': [ask('a referee', 'yes')]})
        self.assertEqual(record['asked'][0]['seen'], 'cannot_tell')

    def test_no_second_call_when_nothing_is_no(self):
        record = self.build([ask('a referee', 'yes')])
        self.assertEqual(len(self.gw.calls), 1)
        self.assertEqual(record.get('not_checked', []), [{'what': 'clicks', 'why': 'off'}])

    def test_an_outage_an_invalid_answer_and_no_time_are_not_checked(self):
        cases = (dict(raise_first=RuntimeError('provider down'), answers=([],)), dict(answers=([ask('a referee', 'no')], RuntimeError('down'))),
                 dict(answers=([ask('a referee', 'no')], {'nonsense': 1})), dict(answers=([ask('a referee', 'no')],), left=10))
        for case, why in zip(cases, ('outage', 'outage', 'invalid', 'time')):
            record = self.build(*case.pop('answers'), **case)
            self.assertIn(why, [s['why'] for s in record['not_checked'] if s['what'] == 'asked'], why)
            self.assertNotIn('Everything', ' '.join(record['lines']))
            self.assertNotIn('did not see', ' '.join(record['lines']), 'one look alone reports no "no"')

    def test_pictures_of_another_version_are_not_judged(self):
        record = self.build([ask('a referee', 'no')], shipped={'desktop': b'\xff\xd8other', 'mobile': b'\xff\xd8mob'})
        self.assertNotIn('asked', record)
        self.assertEqual([s['why'] for s in record['not_checked'] if s['what'] == 'asked'], ['no_pictures'])
        self.assertEqual(len(self.gw.calls), 1)

    def test_a_dead_button_and_a_dead_menu_that_click_flow_found_are_told(self):
        flow = {'status': 'fail', 'findings': [{'code': 'FLOW_DEAD_BUTTON', 'where': 'button "Book now"', 'viewport': 'phone'},
                                               {'code': 'FLOW_MENU_DEAD', 'where': 'button "Menu"', 'viewport': 'phone'},
                                               {'code': 'FLOW_CONTACT_MISSING', 'where': 'x', 'viewport': 'page'}]}
        record = self.build([ask('a referee', 'yes')], flow=flow)
        self.assertEqual([(c['kind'], c['name']) for c in record['clicks']], [('dead_button', 'Book now'), ('dead_menu', 'Menu')])
        self.assertIn('A button that does nothing: "Book now"', record['lines'])
        self.assertIn('A menu that does not open: "Menu"', record['lines'])


def _flow(last):
    from omni_prod.click_flow import ClickFlowExecutor
    out = ClickFlowExecutor.__new__(ClickFlowExecutor)
    out.last_check = last
    return out


def measured(**more):
    return {'status': 'done', 'response': [{'control': 'kick', 'steps': 2, 'ms': 33}], 'pause': {'opens': True, 'returns': False},
            'buttons': [{'button': 'action', 'label': 'kick', 'aria': 'kick', 'changed': True}, {'button': 'action2', 'label': 'jump', 'aria': 'jump', 'changed': False}],
            'strips': {'action': b'\xff\xd8\xffstrip'}, **more}


LOOK = {'asked': [ask('a referee', 'no'), ask('one ball', 'yes', 'open'), ask('a dragon', 'no'), ask('foxes', 'no')],
        'style_not_as_asked': [{'quote': 'football game', 'picture': 'open'}, {'quote': 'pixel art', 'picture': 'open'}],
        'unreadable_text': [{'picture': 'sideways'}, {'picture': 'nowhere'}]}
BUTTONS = {'buttons': [{'button': 'action', 'does_label': 'no'}]}
AGREE = {'asked': [ask('a referee', 'no'), ask('football game', 'yes')]}


class AGame(unittest.TestCase):
    """The free game's real engine; the judge at the end."""

    def build(self, *answers, env=None, owner=True, nightly=False, left=5000, got=None, journal=None):
        model = PR.Model(looks=list(answers))
        play = PR.Play()
        threshold = PR.Threshold()
        env = {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'off', **(ON if env is None else env)}
        with mock.patch.dict(os.environ, env, clear=False):
            engine = B.free_game_engine(model, build_id='bld_j', probe=play, max_repair_rounds=2, owner=owner, nightly=nightly,
                                        verification=lambda attach: VerificationGroup(threshold, [attach(threshold)]))
            self.stage = stage = engine.executor._stages[0]
            self.journal = stage.review_journal = journal or FakeJournal()
            stage.judge_runner = lambda stored: dict(got or measured())
            engine.time_left, engine.out_of_time = (lambda: left), (lambda: False)
            with mock.patch('omni_prod.game_kit.builder.is_game_build', lambda request: True):
                BJ.attach(engine, {'user_id': OWNER_ACCOUNT_ID}, REQUEST)
            passed = engine.build(REQUEST)
            result = BJ.run(engine, passed)
        self.assertIs(result, passed, 'the judge changes no build')
        self.assertEqual(model.repair_calls, [], 'nothing the judge finds is repaired')
        self.model = model
        return BJ.evidence(engine).get('brief_judge')

    def test_asked_style_text_buttons_pause_and_response_are_told_and_nothing_is_repaired(self):
        record = self.build(LOOK, BUTTONS, AGREE)
        self.assertEqual([(i['quote'], i['seen']) for i in record['asked']], [('a referee', 'no'), ('one ball', 'yes')])
        self.assertEqual(len(record['refused']), 3, 'an invented quote, a negated one and a style with an invented quote')
        self.assertEqual([(s['quote'], s['seen']) for s in record['style_not_as_asked']], [('football game', 'cannot_tell')], 'the second look disagreed')
        self.assertEqual(record['unreadable_text'], [{'picture': 'sideways'}])
        self.assertEqual(record['buttons'][0]['does_label'], 'no')
        self.assertEqual(len(self.model.reviews), 3)
        self.assertEqual([c['task'] for c in self.model.reviews], ['game_playtest'] * 3)
        self.assertEqual(self.model.reviews[1]['images'], (b'\xff\xd8\xffstrip',))
        text = '\n'.join(record['lines'])
        for part in ('did not see it in the pictures: "a referee"', 'The button "kick" does not look', 'Pressing "jump"', 'did not return to the game',
                     'Response time', '"kick" 33 ms', 'the phone held sideways'):
            self.assertIn(part, text)
        self.assertNotIn('The style you asked for', text)
        self.assertEqual(record['calls'], 3)
        self.assertGreater(Decimal(record['spent_usd']), 0)
        self.assertLessEqual(Decimal(record['spent_usd']), R.REVIEW_CAP_USD)
        self.assertEqual(sorted(record['picture_sha256']), ['after_taps', 'button:action', 'open', 'sideways'])

    def test_the_whole_request_is_sent_up_to_6000_characters(self):
        self.build(LOOK, BUTTONS, AGREE)
        self.assertEqual(json.loads(self.model.reviews[0]['user'])['customer_request'], REQUEST)
        self.assertEqual((J.REQUEST_CHARS, R.REQUEST_CHARS), (6000, 1500))
        long = 'a referee ' + 'x' * 7000
        with mock.patch.object(B, '_req', lambda state, text: long):
            self.build(LOOK, BUTTONS, AGREE)
        self.assertEqual(len(json.loads(self.model.reviews[0]['user'])['customer_request']), 6000)

    def test_an_outage_and_an_invalid_answer_are_not_checked_never_a_pass(self):
        for first, why in ((RuntimeError('down'), 'outage'), ({'asked': 'no'}, 'invalid')):
            record = self.build(first, BUTTONS)
            self.assertEqual({s['why'] for s in record['not_checked'] if s['what'] in ('asked', 'style_what')}, {why})
            self.assertNotIn('Everything', ' '.join(record['lines']))
        record = self.build(LOOK, {'buttons': []}, AGREE)
        self.assertIn('buttons', [s['what'] for s in record['not_checked']])

    def test_the_cap_holds_by_the_slots_of_the_journal(self):
        journal = FakeJournal()
        for n in range(R.MAX_SLOTS):            # the slots of this build were all taken by looks before (an earlier attempt included)
            journal.rows[f'bld_j:{R.JOURNAL_PROVIDER}:{n + 1}'] = R.JOURNAL_PROVIDER
        record = self.build(LOOK, BUTTONS, AGREE, journal=journal)
        self.assertEqual(self.model.reviews, [], 'no call without a slot')
        self.assertEqual({s['why'] for s in record['not_checked'] if s['what'] == 'asked'}, {'budget'})

    def test_a_long_call_takes_as_many_slots_as_it_needs(self):
        gw, journal = Gw({'a': 1}), FakeJournal()
        judge = J.GameJudge(gw, journal=journal, build_id='b')
        system, user = 's' * 20_000, 'u' * 20_000
        worst = judge.worst_of(system, user, (b'1',), 2500)
        self.assertEqual(judge.call(system, user, (b'1',), 2500)[1], '')
        self.assertGreaterEqual(len(journal.rows) * R.CALL_ESTIMATE_USD, worst)
        judge.spent = R.REVIEW_CAP_USD - Decimal('0.01')
        self.assertEqual(judge.call(system, user, (b'1',), 2500)[1], 'budget')
        self.assertEqual(len(gw.calls), 1)

    def test_no_time_left_starts_nothing(self):
        record = self.build(left=100)
        self.assertEqual(self.model.reviews, [])
        self.assertEqual({s['why'] for s in record['not_checked']}, {'time'})

    def test_off_and_the_nightly_build_keep_nothing_and_call_nothing(self):
        record = self.build(env={'OMNI_BRIEF_JUDGE': 'off'})
        self.assertIsNone(record)
        self.assertEqual((self.stage.judging, self.stage.last_judge, self.model.reviews), (False, None, []))
        self.assertNotIn('last_judge', vars(self.stage))
        record = self.build(nightly=True)
        self.assertEqual((self.stage.judging, self.model.reviews), (False, []))
        self.assertEqual(record['not_checked'][0]['why'], 'off')

    def test_the_engine_refuses_an_unknown_value_before_anything_is_paid(self):
        with self.assertRaisesRegex(ValueError, 'OMNI_BRIEF_JUDGE'):
            self.build(env={'OMNI_BRIEF_JUDGE': 'yes'})


class TheWorkerAndTheScreen(unittest.TestCase):
    def test_the_worker_installs_runs_and_records_the_judge(self):
        source = (ROOT / 'omni_prod/worker_tasks.py').read_text(encoding='utf-8')
        order = [source.index(s) for s in ('design_review_on = install_design_critic', 'attach_brief_judge(engine, request, prompt)',
                                           'result = run_picture_returns(', 'result = run_brief_judge(', 'result = collect_paid_videos(',
                                           'evidence.update(brief_judge_report(engine))')]
        self.assertEqual(order, sorted(order))

    def test_the_screen_shows_the_lines_and_nothing_on_another_build(self):
        app = (ROOT / 'omni_prod/assets/app.js').read_text(encoding='utf-8')
        start = app.index('function judgeLines(ev) {')
        code = app[start:app.index('\n}\n', start) + 3]
        out = subprocess.run(['node', '-e', code + 'console.log(JSON.stringify([judgeLines({brief_judge: {lines: ["a", "", 3]}}), judgeLines({}), judgeLines(null)]))'],
                             capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout), [['a'], [], []])
        self.assertIn('for (const line of judgeLines(b.evidence)) msg.append', app)


if __name__ == '__main__':
    unittest.main()
