"""Phone play (OMNI_GAME_PHONE_PLAY, the owner 2026-12-23): the flag, what the page and the model's input carry with it, and the size of the hero: a warning, sent back once after the game passed.
What a phone shows is in tests/test_game_phone_play_browser.py. Mutations: tests/negative_controls/game_phone_play.json."""
from __future__ import annotations

import json
import os
import types
import unittest
from unittest import mock

from omni_prod import game_lines as L
from omni_prod.game_free import assemble as A
from omni_prod.game_free import builder as B
from omni_prod.game_free import probe as P
from omni_prod.game_free import size_return as Z
from omni_prod.game_free.flag import phone_play_enabled, phone_play_mode
from omni_prod.model_gateway import ModelGatewayError

CODE = ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'lr' }, init(g) { g.state.p = { x: 1, y: 1 }; g.track(g.state.p); }, "
        "update(g, dt, input) {}, draw(g, c) {} });")
FLAG = 'OMNI_GAME_PHONE_PLAY'


class Gateway:
    def __init__(self):
        self.asked = []

    def complete_json(self, *, system, user, max_tokens):
        self.asked.append((system, json.loads(user)))
        return {'title': 'Game', 'lang': 'en', 'design_notes': 'n', 'code': CODE}


def environ(value):
    return mock.patch.dict(os.environ, {FLAG: value} if value is not None else {}, clear=False)


def state(owner=True):
    s = B.FreeState(build_id='b1', owner=owner)
    s.request = 'a fighting game'
    return s


class TheFlag(unittest.TestCase):
    def test_off_is_the_default_and_only_the_owner_gets_it(self):
        self.assertEqual(phone_play_mode({}), 'off')
        self.assertEqual([phone_play_enabled(o, {FLAG: v}) for v in ('off', 'owner') for o in (True, False)], [False, False, True, False])

    def test_an_unknown_value_raises_before_anything_is_paid_for(self):
        with self.assertRaises(ValueError):
            phone_play_mode({FLAG: 'yes'})
        with environ('yes'), self.assertRaises(ValueError):
            B.free_game_engine(None, build_id='b1', owner=True)


class ThePageAndTheModel(unittest.TestCase):
    def test_the_page_says_so_only_with_the_flag_and_only_for_the_owner(self):
        for value, owner, want in ((None, True, False), ('off', True, False), ('owner', False, False), ('owner', True, True)):
            with environ(value):
                if value is None:
                    os.environ.pop(FLAG, None)
                s = state(owner)
                s.code, s.title = CODE, 'Game'
                page = B._files(s)[B.PAGE_FILE]
            self.assertEqual(A.PHONE_BLOCK in page, want, (value, owner))
            self.assertEqual('window.__phone = true' in page.replace(A.STUDIO, ''), want)
            self.assertEqual(page.replace(A.PHONE_BLOCK, ''), A.build_page(CODE, title='Game', lang='he'), 'nothing else of the page differs')

    def test_the_model_reads_the_rules_only_with_the_flag(self):
        for value, want in (('off', False), ('owner', True)):
            gateway = Gateway()
            with environ(value):
                B._model(gateway, state(), {'x': 1})
            system, user = gateway.asked[0]
            self.assertEqual('phone_play' in user, want)
            self.assertEqual(system, B.SYSTEM, 'the system prompt is the same for every build')
            self.assertEqual({k: v for k, v in user.items() if k != 'phone_play'}, {'x': 1})

    def test_a_page_of_the_other_flag_value_is_not_the_page_that_is_played(self):
        s = state()
        s.code, s.title, s.lang = CODE, 'Game', 'en'
        with environ('off'):
            files = B._files(s)
        executor = B.FreeProbeExecutor(lambda page, **k: self.fail('it must not be played'), None)
        executor.state = s
        with environ('owner'):
            report = executor.execute(repository=files, spec=None)
        self.assertFalse(report.passed)
        self.assertIn(FLAG, report.failures[0].message)


class AChangeAfterTheBuild(unittest.TestCase):
    """A change keeps the page the version was built as: the checks of phone play are not asked of a game that was built without it (review of #942, S3)."""

    def change(self, built, today, css=None):
        from tests.test_game_free_edit import Gateway as Asked, answer, propose, version

        def probe(page, files=None):
            dead = A.PHONE_BLOCK in page          # what a phone page is refused for and another page is not asked
            return {'ok': not dead, 'findings': [finding('direction_dead')] if dead else [], 'measures': {}}
        repo = version(owner=True)
        if built:
            block = A.PHONE_BLOCK if css is None else f'<style>{css}</style>\n{A.PHONE_MARK}'
            repo[B.PAGE_FILE] = repo[B.PAGE_FILE].replace('<script>', block + '<script>', 1)
        gateway = Asked(answer(repo[B.CODE_FILE].replace("title: 't'", "title: 'u'")))
        with environ(today):
            _engine, outcome = propose(gateway, probe=probe, repo=repo, owner=True)
        return outcome, gateway

    def test_a_game_built_without_phone_play_is_changed_without_it(self):
        outcome, gateway = self.change(built=False, today='owner')
        self.assertEqual((outcome.status, len(gateway.calls)), ('ready_for_review', 1))
        self.assertNotIn(A.PHONE_BLOCK, outcome.candidate_repository[B.PAGE_FILE])
        self.assertNotIn('phone_play', json.loads(gateway.calls[0]['user']))

    def test_a_game_built_with_phone_play_keeps_its_checks(self):
        outcome, gateway = self.change(built=True, today='owner')
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('phone_play', json.loads(gateway.calls[0]['user']))

    def test_a_game_built_with_an_older_style_is_still_a_phone_game(self):
        older = A.PHONE_CSS.replace('72px', '71px')
        self.assertNotEqual(older, A.PHONE_CSS)
        _outcome, gateway = self.change(built=True, today='owner', css=older)
        self.assertIn('phone_play', json.loads(gateway.calls[0]['user']))

    def test_a_continued_build_keeps_the_phone_play_of_its_stored_page(self):
        for built in (False, True):
            with self.subTest(built=built):
                s = state()
                s.code, s.title, s.lang = CODE, 'Game', 'en'
                with environ('owner' if built else 'off'):
                    stored = B._files(s)
                stored[B.PAGE_FILE] = stored[B.PAGE_FILE].replace('</title>', ' </title>')          # the kit of yesterday
                again = state()
                again.code = CODE
                with environ('owner'):
                    page = B.FreeRepairer(None, again).reassemble(stored)[B.PAGE_FILE]
                    self.assertEqual(B._phone_play(again), built)
                self.assertEqual(A.PHONE_MARK in page, built)


def finding(kind, where='phone_sideways'):
    return {'kind': kind, 'where': where, 'message': 'm'}


class TheSizeOfTheHero(unittest.TestCase):
    """The size alone never refuses a version (review of #942, S1 and S2): the game that passed is in hand before the developer is asked, once, to change it."""

    def build(self, plays, *, answers=None, left=5000, over=False, rounds=3, recovered=False):
        """A build on the real engine and the worker's call after it. plays: the kinds the probe finds in each play; answers: what the developer's repairs do ('same', 'none', 'refused' or a new code)."""
        plays, answers, numbers, self.asked = iter(plays), iter(answers or ()), iter(range(2, 99)), []

        def probe(page, **k):
            kinds = next(plays)
            return {'ok': not kinds, 'findings': [finding(x) for x in kinds], 'measures': {'phone_sideways': {}}}

        def answer(*, system, user, max_tokens):
            self.asked.append(json.loads(user))
            gateway.recorder.records.append(types.SimpleNamespace(kind='provider_call', metered_cost_usd='0.07', model='m'))
            how = next(answers, 'new') if len(self.asked) > 1 else 'new'
            if how == 'none':
                raise ModelGatewayError('all model routes failed')
            code = CODE if how == 'same' or len(self.asked) == 1 else CODE.replace('x: 1', f'x: {next(numbers)}')
            return {'title': 'Game', 'lang': 'en', 'design_notes': 'n', 'code': code.replace('update(g', 'bad(g) { return eval("1"); }, update(g') if how == 'refused' else code}
        gateway = Gateway()
        gateway.complete_json = answer
        gateway.recorder = types.SimpleNamespace(records=[])          # the ledger a return reads what it spent from
        with environ('owner'):
            engine = B.free_game_engine(gateway, build_id='b1', owner=True, probe=probe, max_repair_rounds=rounds)
            self.built = engine
            engine.time_left, engine.out_of_time = (lambda: left), (lambda: over)
            result = Z.run(engine, engine.build('a platformer game'), recovered=recovered)
        self.engine, self.record = engine, Z.evidence(engine)['game_size_return']
        return result

    def kept(self, result):
        """The first version is delivered, with its warning, whatever the repair did."""
        self.assertEqual((result.status, result.report.passed), ('ready', True), result.stop_reason)
        self.assertIn('x: 1,', result.repository[B.CODE_FILE])
        self.assertIn('x: 1,', self.engine.game_state.code)
        self.assertIn('hero_too_small', self.engine.executor.last_probe['measures']['phone_sideways']['layout_warnings'][0])

    def test_the_size_goes_back_once_and_the_better_version_is_delivered(self):
        result = self.build([['hero_too_small'], []])
        self.assertEqual((result.status, self.record['status'], len(self.asked), result.repair_rounds), ('ready', 'repaired', 2, 1))
        self.assertIn('hero_too_small', self.asked[1]['findings'][0]['message'])
        self.assertIn('x: 2,', result.repository[B.CODE_FILE])
        self.kept(self.build([['hero_too_small'], ['hero_too_small']]))
        self.assertEqual((self.record['status'], len(self.asked)), ('revision_rejected', 2), 'once and not again')

    def test_a_locked_stick_and_a_hidden_fighter_go_back_once_and_never_fail_the_delivery(self):
        for kind in ('input_locked', 'fighter_under_controls'):
            with self.subTest(kind):
                result = self.build([[kind], [kind]])
                self.assertEqual((result.status, result.report.passed, self.record['status'], len(self.asked)), ('ready', True, 'revision_rejected', 2), result.stop_reason)
                measures = self.engine.executor.last_probe['measures']
                self.assertEqual(len(L.size_lines(measures, lang='he')), 1)

    def test_the_time_for_repairs_is_over(self):
        for k in ({'over': True}, {'left': 1000}, {'left': None}, {'recovered': True}, {'rounds': 0}):
            with self.subTest(k):
                self.kept(self.build([['hero_too_small']], **k))
                self.assertEqual(len(self.asked), 1, 'no repair is asked for')

    def test_the_developer_returns_the_same_code(self):
        self.kept(self.build([['hero_too_small']], answers=['same']))

    def test_no_model_answers_the_repair(self):
        self.kept(self.build([['hero_too_small']], answers=['none']))
        self.assertEqual(self.record['status'], 'failed')

    def test_the_repair_breaks_the_game(self):
        for broken in (['page_error'], ['hero_too_small', 'direction_dead'], ['hero_too_big']):
            with self.subTest(broken):
                self.kept(self.build([['hero_too_small'], broken]))

    def test_the_checker_refuses_the_repair(self):
        self.kept(self.build([['hero_too_small']], answers=['refused'] * 6))

    def test_a_round_for_something_else_tells_the_size_too_and_is_judged_without_it(self):
        result = self.build([['page_error'], ['page_error', 'hero_too_small'], []], rounds=3)
        self.assertEqual(result.status, 'ready')
        self.assertEqual([['hero_too_small' in f['message'] for f in a['findings'] if f['id'] == 'GAME-SIZE'] for a in self.asked[1:]], [[], [True]])
        result = self.build([['direction_dead', 'hero_too_small']] * 4)
        self.assertEqual(result.status, 'failed', 'a dead direction is refused')
        self.assertTrue(all('hero_too_small' not in f.message for f in result.report.failures))

    def test_the_owner_reads_one_line_about_it(self):
        measures = {'phone_sideways': {'layout_warnings': ['hero_too_small: m', 'play_under_controls: x']}}
        self.assertEqual([len(L.size_lines(measures, lang=x)) for x in L.LINES], [1, 1, 1])
        self.assertEqual((L.size_lines({'phone_sideways': {}}, lang='he'), L.size_lines(None, lang='he')), ([], []))
        executor = B.FreeProbeExecutor(None, None)
        executor.state = state()
        executor.last_behavior, executor.last_probe = {'status': 'PASS'}, {'measures': measures}
        with mock.patch.object(B.GameProbeExecutor, 'check', lambda self, **k: None):
            executor.check(repository={}, spec=None, report=None)
        self.assertEqual(executor.last_behavior['customer_lines'], L.size_lines(measures, lang='he'))

    def test_a_delivered_game_is_replayed_by_the_rule_that_delivered_it(self):
        from omni_prod import gate_replay
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        for built, today in (('owner', 'owner'), ('owner', 'off'), ('off', 'owner')):          # the page keeps the value it was built with
            with self.subTest(built=built, today=today):
                s = state()
                s.code, s.title, s.lang = CODE, 'Game', 'en'
                with environ(built):
                    files = B._files(s)
                with environ(today), mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', lambda: None):
                    stage = gate_replay.game_stage_for(files, user_id=OWNER_ACCOUNT_ID, request='a game').__self__
                    stage._probe = lambda page, **k: {'ok': False, 'findings': [finding('hero_too_small')], 'measures': {'phone_sideways': {}}}
                    report = stage.execute(repository=files, spec=None)
                self.assertTrue(report.passed, report.failures)

    def test_the_evidence_of_a_stopped_build_keeps_what_the_return_spent(self):
        from omni_prod import worker_tasks
        self.kept(self.build([['hero_too_small'], ['hero_too_small']]))
        returned = self.record['returns']
        self.assertIn('spent', returned[0])
        self.assertEqual(worker_tasks._aborted_review_evidence(self.engine)['game_size_return']['returns'], returned)

    def test_a_stop_in_the_checks_after_a_paid_repair_keeps_its_spend(self):
        from omni_prod import worker_tasks
        from omni_prod.build_control import BuildCancelled
        play, plays = B.FreeProbeExecutor.execute, []

        def stopped_on_the_second(executor, **k):
            plays.append(1)
            if len(plays) > 1:
                raise BuildCancelled('stop')
            return play(executor, **k)
        with mock.patch.object(B.FreeProbeExecutor, 'execute', stopped_on_the_second), self.assertRaises(BuildCancelled):
            self.build([['hero_too_small']])
        kept = worker_tasks._aborted_review_evidence(self.built)['game_size_return']['returns']
        self.assertEqual([r['spent']['metered_usd'] for r in kept], ['0.07'])

    def test_every_new_finding_has_words_for_the_customer(self):
        for kind in ('direction_dead', *P.SIZE_KINDS):
            self.assertRegex(P.CUSTOMER[kind], '[א-ת]')


if __name__ == '__main__':
    unittest.main()
