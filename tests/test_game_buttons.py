"""The action buttons of a free-form game (OMNI_GAME_BUTTONS; omni_prod/game_free/buttons.py). The owner, 2026-12-28: "I asked a game for 3 action buttons, got 2, and both were only a punch".

The request's reading, the flag, what the code writer is told, the order the clips are bought in, the findings of the play and the one return, on the real engine and the real worker job.
What a phone shows is in tests/test_game_buttons_browser.py. Mutations: tests/negative_controls/game_buttons.json."""
from __future__ import annotations

import json
import os
import types
import unittest
from pathlib import Path
from decimal import Decimal
from unittest import mock

import pytest

from omni_prod import game_moves as MV
from omni_prod import game_motion as GM
from omni_prod.game_free import assemble as A
from omni_prod.game_free import builder as B
from omni_prod.game_free import buttons as BT
from omni_prod.game_free.flag import buttons_enabled
from omni_prod.providers import venice_video as VV
from omni_prod.verification_group import VerificationGroup
from tests.test_game_free_limits import _FilesTestThreshold

FLAG = 'OMNI_GAME_BUTTONS'
ASKED = 'a fighting game with three action buttons: punch, kick and jump'
CODE = ("Studio.game({ title: 't', lang: 'en', texts: { start: 's', win: 'w', lose: 'l' }, controls: { move: 'lr', buttons: [{ name: 'action' }, { name: 'action2' }] }, "
        "init(g) { g.state.p = { x: 1, y: 1 }; g.track(g.state.p); }, update(g, dt, input) { if (input.pressed('action') || input.pressed('action2')) g.state.p.x += 1; }, draw(g, c) {} });")
THREE = CODE.replace("{ name: 'action2' }]", "{ name: 'action2' }, { name: 'action3' }]").replace("input.pressed('action2'))", "input.pressed('action2') || input.pressed('action3'))")


def environ(value):
    return mock.patch.dict(os.environ, {FLAG: value} if value is not None else {}, clear=False)


def state(owner=True, request=ASKED):
    s = B.FreeState(build_id='b1', owner=owner)
    s.request = request
    return s


def press(button, *words, by='actor', own=True):
    return {'button': button, 'asked': [{'by': by, 'w': w, 'own': own} for w in words]}


def measures(*presses, idle=()):
    return {'phone_sideways': {'button_actions': {'idle': [{'by': 'actor', 'w': w, 'own': True} for w in idle], 'buttons': list(presses)}}}


GOOD = measures(press('action', 'punch'), press('action2', 'kick'), press('action3', 'jump'))
TWO_PUNCHES = measures(press('action', 'punch'), press('action2', 'punch'))


def button(name, quote, motion=None):
    return {'name': name, 'does': name, 'motion': motion, 'quote': quote}


def said(number, quote):
    return {'action_button_count': {'number': number, 'quote': quote}}


def reading(count, *kinds, asked=None):
    return {'count': count, 'asked': asked or count, 'words': list(kinds), 'kinds': list(kinds)}


THE_THREE = [button('punch', 'punch', 'punch'), button('kick', 'kick', 'kick'), button('jump', 'jump', 'jump')]


class TheReading(unittest.TestCase):
    """The model reads the request (scripted answers here); code only verifies. The sentences are the ones word patterns read wrongly (release review, 2026-12-28)."""

    def test_the_count_is_what_the_model_read_and_quoted(self):
        four = [button('a', '3 כפתורי פעולה'), button('b', '3 כפתורי פעולה'), button('c', '3 כפתורי פעולה'), button('jump', 'כפתור קפיצה', 'jump')]
        for request, answer, count in (
                ('בפעם הקודמת קיבלתי 2 כפתורי פעולה. אני רוצה 3 כפתורים', said(3, 'אני רוצה 3 כפתורים'), 3),
                ('3 כפתורי פעולה. צריך גם כפתור קפיצה', {'action_buttons': four}, 4),
                ('instead of 2 action buttons make it 3', said(3, 'make it 3'), 3),
                ('level 2 action buttons light up', {}, None),
                ('a home screen with two big action buttons: Play and Shop', {'action_buttons': []}, None),
                ('2 on the left and 2 on the right', said(4, '2 on the left and 2 on the right'), 4),
                (ASKED, {'action_buttons': THE_THREE}, 3)):
            with self.subTest(request):
                got = BT.read(answer, request)
                self.assertEqual((got or {}).get('count'), count, got)

    def test_an_answer_that_does_not_hold_gives_no_count(self):
        ok = button('punch', 'punch', 'punch')
        for why, answer in (('a quote that is not in the request', {'action_buttons': [ok, button('fly', 'a flying kick')]}), ('a number whose quote is not there', said(3, '3 buttons')),
                            ('five buttons', {'action_buttons': [button(n, 'punch') for n in 'abcde']}), ('a name twice', {'action_buttons': [ok, ok]}), ('no name', {'action_buttons': [button(' ', 'punch')]}),
                            ('an empty quote', {'action_buttons': [button('x', ' ')]}), ('not a list', {'action_buttons': 'punch'}), ('a number as text', said('3', 'three')), ('a number that is true', said(True, 'three')),
                            ('a number out of range', said(50, 'three')), ('not an answer', None), ('nothing said', {})):
            with self.subTest(why):
                self.assertIsNone(BT.read(answer, ASKED))

    def test_more_than_four_is_four_and_the_number_asked_is_kept(self):
        got = BT.read(said(6, '6 כפתורי פעולה'), 'משחק עם 6 כפתורי פעולה')
        self.assertEqual((got['count'], got['asked'], got['number'], got['count_quote']), (4, 6, 6, '6 כפתורי פעולה'))

    def test_a_number_its_own_quote_contradicts_is_not_used(self):
        request = '3 כפתורי פעולה, אגרוף ובעיטה'
        self.assertIsNone(BT.read(said(2, '3 כפתורי פעולה'), request))
        self.assertIsNone(BT.read(said(4, 'two big action buttons'), 'a home screen with two big action buttons'))
        listed = [button('punch', 'אגרוף', 'punch'), button('kick', 'בעיטה', 'kick')]
        got = BT.read({**said(4, '3 כפתורי פעולה'), 'action_buttons': listed}, request)
        self.assertEqual((got['count'], got['number'], got['count_quote']), (2, None, None))
        self.assertEqual(BT.read(said(4, '2 on the left and 2 on the right'), '2 on the left and 2 on the right')['count'], 4)


class TheFlag(unittest.TestCase):
    def test_off_is_the_default_the_owner_alone_and_an_unknown_value_raises_before_anything_is_paid(self):
        self.assertFalse(buttons_enabled(True, {}))
        self.assertEqual([buttons_enabled(o, {FLAG: v}) for v in ('off', 'owner') for o in (True, False)], [False, False, True, False])
        with self.assertRaises(ValueError):
            buttons_enabled(True, {FLAG: 'on'})
        with environ('on'), self.assertRaises(ValueError):
            B.free_game_engine(None, build_id='b1', owner=True)

    def test_with_the_flag_off_the_model_and_the_page_are_the_ones_of_before(self):
        for value, owner in (('off', True), ('owner', False), (None, True)):
            with self.subTest(value=value, owner=owner), environ(value):
                if value is None:
                    os.environ.pop(FLAG, None)
                s = state(owner)
                s.code, s.title = THREE, 'Game'
                self.assertEqual(B._system(s), B.SYSTEM)
                self.assertEqual(B._user(s, {'x': 1}), {'x': 1})
                self.assertEqual(B._files(s)[B.PAGE_FILE], A.build_page(THREE, title='Game', lang='he'))
                self.assertNotIn(A.BUTTONS_MARK, B._files(s)[B.PAGE_FILE])

    def test_with_the_flag_the_code_writer_is_asked_for_the_list_beside_its_code(self):
        with environ('owner'):
            s = state()
            s.code, s.title = THREE, 'Game'
            self.assertEqual(B._system(s), B.SYSTEM + BT.SYSTEM_BUTTONS)
            self.assertIn('action_buttons', BT.SYSTEM_BUTTONS)
            self.assertEqual(B._user(s, {'x': 1}), {'x': 1}, 'the request itself is read by the model: nothing is read from it by code')
            self.assertIn(A.BUTTONS_MARK, B._files(s)[B.PAGE_FILE])

    def test_the_reading_is_kept_with_the_game_and_read_back_by_a_continued_build(self):
        s = state()
        s.code, s.title, s.lang = THREE, 'Game', 'en'
        with environ('owner'):
            B._take_buttons(s, {'action_buttons': THE_THREE})
            B._take_buttons(s, {'action_buttons': THE_THREE[:1]})          # a later answer does not replace it
            stored = B._files(s)
            again = state()
            B.restore_state(again, stored)
        self.assertEqual((s.buttons_asked['count'], again.buttons_asked), (3, s.buttons_asked))
        with environ('off'):
            off = state()
            B._take_buttons(off, {'action_buttons': THE_THREE})
        self.assertIsNone(off.buttons_asked)

    def test_a_continued_build_keeps_the_buttons_of_its_stored_page(self):
        for built in (False, True):
            with self.subTest(built=built):
                s = state()
                s.code, s.title, s.lang = THREE, 'Game', 'en'
                with environ('owner' if built else 'off'):
                    stored = B._files(s)
                again = state()
                again.code = THREE
                with environ('owner'):
                    page = B.FreeRepairer(None, again).reassemble(stored)[B.PAGE_FILE]
                self.assertEqual(A.BUTTONS_MARK in page, built)

    def test_a_page_of_the_other_flag_value_is_not_the_page_that_is_played(self):
        s = state()
        s.code, s.title, s.lang = THREE, 'Game', 'en'
        with environ('off'):
            files = B._files(s)
        executor = B.FreeProbeExecutor(lambda page, **k: self.fail('it must not be played'), None)
        executor.state = s
        with environ('owner'):
            report = executor.execute(repository=files, spec=None)
        self.assertFalse(report.passed)
        self.assertIn(FLAG, report.failures[0].message)


class TheClips(unittest.TestCase):
    def test_the_sports_kick_is_the_clip_asked_as_a_strike_a(self):
        reading_ = reading(2, 'kick', 'throw')
        self.assertEqual((BT.needed(reading_, 'sport'), BT.needed(reading_, 'fight')), (['strike-a', 'strike-b'], ['strike-b']))

    def test_the_video_step_is_told_the_motions_of_the_buttons(self):
        for value, want in (('owner', ['strike-a', 'strike-b', 'jump']), ('off', None)):
            with self.subTest(value), environ(value):
                s = state()
                s.buttons_asked = reading(3, 'punch', 'kick', 'jump')
                s.art_plan = types.SimpleNamespace(video=object(), photo=None, consent=None)
                s.art, s.sprites, s.backgrounds = types.SimpleNamespace(roster=False, report={}), [], []
                with mock.patch.object(GM, 'draw_videos', lambda *a, **kw: None), mock.patch.object(B, '_fight', lambda x: None), mock.patch.object(B, '_photo_chars', lambda x: 0), mock.patch.object(B, '_repo_chars', lambda x: 20_000_000):
                    B._ensure_videos(s)
                self.assertEqual(s.art.report.get('button_motions'), want)

    def test_a_motion_a_button_needs_is_wanted_also_in_a_kind_of_game_that_would_not_ask_it(self):
        people = {'hero': {'human': True, 'moves': []}, 'e1': {'human': True, 'moves': []}}
        report = {'video': {'motion_set': 'football'}, 'button_motions': ['block', 'special'], 'characters': people}
        plain = {'video': {'motion_set': 'football'}, 'characters': people}
        self.assertTrue({'block', 'special'} <= set(MV.wanted(report, 'hero', 'hero', 'action')))
        self.assertFalse({'block', 'special'} & set(MV.wanted(plain, 'hero', 'hero', 'action')))
        self.assertEqual(MV.wanted(report, 'e1', 'enemy', 'action'), MV.wanted(plain, 'e1', 'enemy', 'action'), 'the hero alone has buttons')


def _bought(monkeypatch, motions):
    """The real video step on the capped route, five rivals and a hero: the clips in the order they were asked, under one cap of money and clips."""
    from omni_prod.memory_adapters import MemoryArtifactStore
    from tests.test_game_free_art import Durable
    from tests.test_venice_video import GV, Venice, crowd, desk, step
    v, art, inner, store, asked = Venice(), crowd(), Durable(), MemoryArtifactStore(), []
    art.report['characters'] = {'hero': {'human': True, 'moves': []}}
    if motions is not None:
        art.report['button_motions'] = motions
    monkeypatch.setattr(GM, 'make_clip', lambda studio, *, role, **kw: (asked.append(role), GV.make_clip(studio, role=role, **kw))[1])
    monkeypatch.setattr(VV.VeniceVideoProvider, 'trial_limits', (20, Decimal('3.00')))          # a scarce budget: the ORDER is what is checked
    rep = step(v, art, monkeypatch, studio=desk(v, inner=inner, store=store), parallel=1)
    return asked, rep


def test_the_clips_of_the_buttons_are_bought_before_the_others_under_the_same_cap(monkeypatch):
    asked, rep = _bought(monkeypatch, ['jump', 'block'])
    trial = [f'hero-{m}' for m in VV.TRIAL_MOTIONS]
    assert asked[:len(trial) + 3] == trial + ['hero-jump', 'hero-block', 'hero-hit']
    assert rep['build_spent_usd'] == '3.00' and len(asked) == 20 and rep['trial']['max_clips'] == 20


def test_without_buttons_the_order_is_the_one_of_before(monkeypatch):
    asked, _rep = _bought(monkeypatch, None)
    assert asked[:11] == [f'hero-{m}' for m in ('walk', 'run', 'strike-a', 'strike-b', 'idle', 'hit', 'fall', 'jump', 'win', 'crouch', 'get-up')] and 'hero-block' not in asked


def test_a_route_without_a_trial_buys_the_buttons_motions_before_the_stage_loops(monkeypatch):
    from tests.test_game_motion import FULL, LOOKS, FakeVideo, art_of, use
    for motions, early in ((['jump'], True), (None, False)):
        fake = use(monkeypatch, FakeVideo())
        art = art_of(*FULL)
        for sprite in art.report['roles']:
            sprite['human'] = sprite['role'] == 'pilot'
        art.report['characters'] = {'pilot': {'human': True, 'moves': []}}
        if motions:
            art.report['button_motions'] = motions
        art.sprites['hero'] = art.sprites.pop('pilot')
        art.report['roles'][0]['role'] = 'hero'
        art.report['characters'] = {'hero': {'human': True, 'moves': []}}
        GM.draw_videos('studio', art, looks=LOOKS, backgrounds=['a flag waves'])
        order = [c['role'] for c in fake.calls]
        loop = next(i for i, r in enumerate(order) if 'stage' in r)
        assert (order.index('hero-jump') < loop) is early, order


class TheFindings(unittest.TestCase):
    def kinds(self, m, code=THREE, count=3, ball=False):
        return [f['kind'] for f in BT.findings(m, code, reading(count) if count else None, ball=ball)]

    def test_three_buttons_three_motions_is_clean(self):
        self.assertEqual(self.kinds(GOOD), [])

    def test_two_buttons_that_only_punch_when_three_were_asked(self):
        self.assertEqual(self.kinds(TWO_PUNCHES, CODE), ['button_count', 'buttons_same_motion'])
        self.assertEqual(self.kinds(measures(press('action', 'punch'), press('action2', 'strike-a')), CODE, None), ['buttons_same_motion'])

    def test_a_game_is_never_returned_for_having_more_buttons_than_asked(self):
        self.assertEqual(self.kinds(GOOD, count=2), [])
        self.assertEqual(self.kinds(GOOD, count=None), [])
        self.assertEqual(self.kinds(GOOD, count=4), ['button_count'])

    def test_two_words_that_play_one_clip_are_one_motion(self):
        """What the player sees is the clip the kit chose, not the word the game said."""
        def chose(name, word, clip):
            row = press(name, word)
            row['asked'][0]['m'] = clip
            return row
        for a, b, clip in (('punch', 'attack', 'strike-a'), ('kick', 'throw', 'strike-b'), ('punch', 'kick', 'strike-a')):
            with self.subTest((a, b)):
                self.assertEqual(self.kinds(measures(chose('action', a, clip), chose('action2', b, clip)), CODE, None), ['buttons_same_motion'])
        self.assertEqual(self.kinds(measures(chose('action', 'punch', 'strike-a'), chose('action2', 'kick', 'strike-b')), CODE, None), [])

    def test_in_a_ball_game_a_shared_motion_is_no_fault(self):
        both = measures(press('action', 'kick'), press('action2', 'kick'))
        actor = "Studio.actor(g, 'hero', { sport: true }); input.pressed('action'); input.pressed('action2')"
        self.assertEqual(self.kinds(both, actor, None), [])
        self.assertEqual(self.kinds(both, CODE, None, ball=True), [])
        self.assertEqual(self.kinds(both, CODE, None), ['buttons_same_motion'], 'not a ball game')

    def test_a_button_that_needs_a_ball_or_a_pickup_is_no_fault_when_the_code_reads_it(self):
        silent = measures(press('action'), press('action2'), press('action3'))
        self.assertEqual(self.kinds(silent), [])
        self.assertEqual(self.kinds(silent, CODE), ['button_dead'], 'the code never reads the third one')

    def test_what_the_actor_does_by_itself_is_no_answer_to_a_press(self):
        self.assertEqual(self.kinds(measures(press('action', 'punch'), press('action2', 'punch'), press('action3', 'punch', 'jump'), idle=['punch']), THREE), [])

    def test_the_customer_line(self):
        got = BT.lines(measures(press('action', 'punch'), press('action2', 'kick', own=False)), CODE, reading(4, asked=6), lang='he', video=True)
        self.assertEqual(len(got), 3, got)          # more than four, two of the four on the phone, the kick has no video
        self.assertIn('בעיטה', got[-1])
        self.assertNotIn('אגרוף', got[-1])
        self.assertEqual(len(BT.lines(measures(press('action', 'punch', own=False)), CODE, None, lang='en', video=False)), 0)


class Gateway:
    def __init__(self, *codes, buttons=THE_THREE):
        self.codes, self.asked, self.buttons = list(codes), [], buttons
        self.recorder = types.SimpleNamespace(records=[])

    def complete_json(self, *, system, user, max_tokens):
        self.asked.append(json.loads(user))
        self.recorder.records.append(types.SimpleNamespace(kind='provider_call', metered_cost_usd='0.07', model='m'))
        return {'title': 'Game', 'lang': 'en', 'design_notes': 'n', 'action_buttons': self.buttons, 'code': self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]}


class TheOneReturn(unittest.TestCase):
    def build(self, *codes, plays, env='owner', request=ASKED, rounds=3, left=5000, recovered=False):
        plays = iter(plays)
        gateway = Gateway(*codes)

        def probe(page, **k):
            return {'ok': True, 'findings': [], 'measures': next(plays)}
        threshold = _FilesTestThreshold()
        with environ(env):
            engine = B.free_game_engine(gateway, build_id='b1', owner=True, nightly=False, probe=probe, max_repair_rounds=rounds,
                                        verification=lambda attach: VerificationGroup(threshold, [attach(threshold)]))
            engine.time_left, engine.out_of_time = (lambda: left), (lambda: False)
            result = engine.build(request)
            result = BT.run(engine, result, recovered=recovered)
            BT.say(engine, result)
        self.gateway, self.engine = gateway, engine
        stage = getattr(engine, 'game_buttons_return', None)
        self.record = BT.evidence(engine).get('game_buttons')
        self.said = ((stage.stage.last_behavior if stage else None) or {}).get('customer_lines', [])
        return result

    def test_the_finding_goes_back_once_and_the_repaired_game_is_delivered(self):
        result = self.build(CODE, THREE, plays=[TWO_PUNCHES, GOOD])
        self.assertEqual((result.status, self.record['status'], len(self.gateway.asked), result.repair_rounds), ('ready', 'repaired', 2, 1))
        self.assertEqual([f['id'] for f in self.gateway.asked[1]['findings']], ['GAME-BUTTONS', 'GAME-BUTTONS'])
        self.assertIn('action3', result.repository[B.CODE_FILE])
        self.assertEqual(self.said, [])

    def test_a_fault_that_stays_is_delivered_and_said_and_not_sent_again(self):
        result = self.build(CODE, THREE, plays=[TWO_PUNCHES, TWO_PUNCHES])
        self.assertEqual((result.status, result.report.passed, self.record['status'], len(self.gateway.asked)), ('ready', True, 'revision_rejected', 2))
        self.assertNotIn('action3', result.repository[B.CODE_FILE])
        self.assertEqual(len(self.said), 2, self.said)
        from omni_prod import brief_judge as BJ          # the other report on the same screen, about the same game: not "everything is seen" beside a told fault; the action that is missing is still told
        core = getattr(self.engine, 'core', self.engine)
        core.brief_judge_record = record = {'asked': [{'quote': 'a dark street', 'seen': 'yes'}], 'lang': 'en'}
        record['lines'] = BJ.lines(record, 'en')
        self.assertEqual(record['lines'], [BJ.WORDS['en']['all_seen']])
        BJ.settle(self.engine)
        self.assertEqual(record['lines'], [])
        self.assertEqual((self.record['pressed'], self.record['told_buttons']), (2, []))

    def test_a_good_game_costs_no_call(self):
        result = self.build(THREE, plays=[GOOD])
        self.assertEqual((result.status, self.record['status'], len(self.gateway.asked), self.said), ('ready', 'nothing_to_return', 1, []))

    def test_no_time_or_no_round_left_delivers_and_says(self):
        for k in ({'left': 100}, {'rounds': 0}, {'recovered': True}):
            with self.subTest(k):
                result = self.build(CODE, plays=[TWO_PUNCHES], **k)
                self.assertEqual((result.status, len(self.gateway.asked)), ('ready', 1))
                self.assertEqual(len(self.said), 2, self.said)

    def test_a_ball_game_is_not_returned_for_a_shared_kick(self):
        result = self.build(CODE, plays=[measures(press('action', 'kick'), press('action2', 'kick'))], request='משחק כדורגל')
        self.assertEqual((result.status, self.record['status'], len(self.gateway.asked)), ('ready', 'nothing_to_return', 1))

    def test_one_line_for_one_button_that_has_no_video(self):
        from omni_prod import game_lines as GL
        stage = BT.ButtonsReturn(None, types.SimpleNamespace(state=state(), last_behavior={'customer_lines': [GL.LINES['en']['dead_button'], 'other']}))
        stage.stage.state.lang, stage.stage.state.art = 'en', types.SimpleNamespace(motions={'hero': {'walk': {}}})
        with mock.patch.object(stage, '_measures', lambda: measures(press('action', 'punch', own=False))):
            stage.say({B.CODE_FILE: CODE})
        lines = stage.stage.last_behavior['customer_lines']
        self.assertEqual((len(lines), lines[0]), (2, 'other'), lines)
        self.assertIn('a punch', lines[1])

    def test_a_crash_while_the_play_is_read_never_stops_the_game(self):
        with mock.patch.object(BT, 'findings', side_effect=RuntimeError('boom')):
            result = self.build(THREE, plays=[GOOD])
        self.assertEqual((result.status, self.record['status'], len(self.gateway.asked)), ('ready', 'failed', 1))

    def test_the_customer_line_is_written_after_the_collected_clips_were_checked(self):
        """A check of collected clips writes the behaviour row anew: a line said before it is lost (worker_tasks, a continued build)."""
        source = (Path(B.__file__).parent.parent / 'worker_tasks.py').read_text(encoding='utf-8')
        self.assertLess(source.index('result = collect_paid_videos('), source.index('say_buttons(engine, result)'))

    def test_a_move_of_the_role_is_not_named_in_english_inside_a_hebrew_line(self):
        got = BT.lines(measures(press('action', 'roundhouse', own=False)), CODE, None, lang='he', video=True)
        self.assertNotIn('roundhouse', ' '.join(got))

    def test_a_crash_of_the_step_never_stops_the_game(self):
        with mock.patch.object(BT, 'lines', side_effect=RuntimeError('boom')):
            result = self.build(THREE, plays=[GOOD])
        self.assertEqual(result.status, 'ready')

    def test_with_the_flag_off_there_is_no_stage(self):
        result = self.build(CODE, plays=[TWO_PUNCHES], env='off')
        self.assertEqual((result.status, self.record, len(self.gateway.asked), self.said), ('ready', None, 1, []))


class TheWorkersJob(unittest.TestCase):
    """The real worker job (worker_tasks._run_live_build_job): the return runs after engine.build, the revision is committed and the evidence says so."""

    def test_the_repaired_buttons_are_committed_and_the_evidence_tells_it(self):
        from omni_prod import worker_tasks as W
        from omni_prod.build_control import BuildControl
        from tests.test_m3_preview_logic import BuildHarness
        plays = iter([TWO_PUNCHES, GOOD])
        h, threshold = BuildHarness(), _FilesTestThreshold()
        h.jobs.request['prompt'] = ASKED
        with mock.patch.dict(os.environ, {FLAG: 'owner', 'OMNI_RELEASE_POLICY': 'shadow'}), mock.patch.object(W, 'build_control_for', lambda jobs, build_id, binding, **kw: BuildControl.owner_staged(jobs, build_id)):
            h.engine = B.free_game_engine(Gateway(CODE, THREE), build_id='bld_1', probe=lambda page, **k: {'ok': True, 'findings': [], 'measures': next(plays)}, max_repair_rounds=1, owner=True, nightly=False,
                                          verification=lambda attach: VerificationGroup(threshold, [attach(threshold)]))
            outcome = h.run()
        self.assertEqual(outcome, 'ready', h.final)
        self.assertIn('action3', h.workspace.commit.call_args.kwargs['repository']['game.js'])
        self.assertEqual(h.final['evidence_json']['game_buttons']['status'], 'repaired')


if __name__ == '__main__':
    pytest.main([__file__])
