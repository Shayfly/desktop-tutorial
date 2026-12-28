"""The brief judge, stage 1: report only (omni_prod/brief_judge.py, OMNI_BRIEF_JUDGE, the owner 2026-12-28). No browser, no live call. EVERY model answer here is
SCRIPTED: these tests prove the plumbing (what is sent, what is refused, what is said, what is never touched) and NOT the quality of a model's judgement.
Mutations: tests/negative_controls/brief_judge.json.

REAL here: brief_judge, VisualQAExecutor, the routed gateway (only the wire doubled), the free game's engine, its probe executor and VerificationGroup, playtest_review's cap, slots and journal
protocol. DOUBLED: the model, the browser's play, the judge's run without a model and the journal's table."""
from __future__ import annotations

import base64
import dataclasses
import json
import os
import subprocess
import time
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import brief_judge as BJ
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.build_control import BuildCancelled
from omni_prod.intelligence import task_policy  # noqa: F401 -- the single-request task the looks are sent under
from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.design_review import _SYSTEM, DesignCritic
from omni_prod.game_free import builder as B, judge as J, playtest_review as R
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.verification_group import VerificationGroup
from omni_prod.visual_qa import VisualQAExecutor
from tests import test_game_free_picture_returns as PR
from tests.test_game_free_playtest_review import FakeJournal
from tests import test_game_free_playtest_review as PV

Money = PV.TheMoneyOnTheRealGateway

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

    def test_the_design_critics_request_with_the_flag_on_is_the_one_main_sends(self):
        gw = Gw({'score': 80, 'findings': []})
        critic = DesignCritic(gw, request_text=REQUEST)
        spec = SimpleNamespace(title='t', summary='s', requirements=())
        engine = SimpleNamespace(executor=None, repairer=SimpleNamespace(gateway=gw))
        with mock.patch.dict(os.environ, ON), mock.patch('omni_prod.game_kit.builder.is_game_build', lambda request: False):
            BJ.attach(engine, {'user_id': OWNER_ACCOUNT_ID}, REQUEST)
            out = critic.review(spec=spec, shots=SHOTS)
        self.assertEqual(gw.calls[0], {'system': _SYSTEM, 'max_tokens': 2500, 'task': 'review', 'images': (SHOTS['desktop'], SHOTS['mobile']),
                                       'user': json.dumps({'customer_request': REQUEST, 'product': {'title': 't', 'summary': 's', 'requirements': []},
                                                           'screenshots': ['desktop', 'mobile']}, ensure_ascii=False)})
        self.assertEqual(sorted(out), ['findings', 'model', 'round', 'score', 'status', 'summary'])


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

    def test_any_doubt_of_a_negation_is_cannot_tell(self):
        cases = [('no ads and no popups please', 'popups'), ("I don't want a contact form", 'contact form'), ('remove the old logo', 'old logo'),
                 ('אני לא רוצה שיהיו שם שועלים', 'שועלים'), ('בלי שועלים או זאבים', 'זאבים'), ('ללא רקע שחור', 'רקע שחור'), ('שלא יהיה תפריט צד', 'תפריט צד'),
                 ('אל תשים מוזיקה', 'מוזיקה'), ('instead of a blue background use white', 'blue background'), ('make sure there are never any ads', 'ads'),
                 ('avoid red buttons', 'red buttons'), ('במקום רקע כחול שים לבן', 'רקע כחול'), ('תוריד את הכפתור האדום', 'הכפתור האדום'), ('بدون ثعالب', 'ثعالب'),
                 ('لا أريد ثعالب', 'ثعالب'), ('لا اريد اعلانات او ثعالب', 'ثعالب'), ('a game without foxes, wolves or bears', 'bears'), ('without foxes, wolves, bears', 'wolves'),
                 ('בלי שועלים, זאבים ודובים', 'ודובים'), ('בלי שועלים, זאבים ודובים', 'זאבים'), ('A forest game. I do not want any foxes.', 'foxes'),
                 ('אתר עם מפה, בלי תמונות של בשר', 'בלי תמונות של בשר'), ('משחק ביער בלי שועלים, זאבים ודובים', 'זאבים'), ('משחק ביער, שלא יהיה דם', 'דם'),
                 ('a forest game, avoid blood', 'blood'), ('I do not want:\nfoxes', 'foxes')]
        for request, quote in cases:
            items, _ = BJ.check_asked([ask(quote, 'no')], request, ())
            BJ.confirm(items, [{'quote': quote, 'seen': 'no'}])
            self.assertEqual([i['seen'] for i in items if i['seen'] == 'no'], [], (request, quote))
        for request, quote in (('a fox game. No ads please', 'fox game'), ('משחק עם שועלים. בלי פרסומות', 'שועלים'), (REQUEST, 'a referee')):
            self.assertEqual(BJ.check_asked([ask(quote, 'no')], request, ())[0][0]['seen'], 'no', (request, quote))
        record = {'asked': BJ.check_asked([ask('blood', 'no')], 'a forest game, avoid blood', ())[0]}
        self.assertEqual(BJ.lines(record, 'en'), ['Not judged, as your words may say you do not want it: "blood"'])

    def test_a_doubtful_thing_that_was_seen_is_not_told_and_never_makes_everything_seen(self):
        for request in ('Not too busy, with a hero photo of bread, a menu and a map', 'שלא נראה כמו כולם, עם תמונה של לחם, תפריט ומפה'):
            quotes = [q for q in ('a menu', 'a map', 'תפריט', 'ומפה') if q in request]
            self.assertEqual(len(quotes), 2)
            self.assertEqual(BJ.lines({'asked': BJ.check_asked([ask(q, 'yes') for q in quotes], request, ())[0]}, 'en'), [], request)
            for seen in ('no', 'cannot_tell'):
                record = {'asked': BJ.check_asked([ask(quotes[0], 'yes'), ask(quotes[1], seen)], request, ())[0]}
                self.assertEqual(BJ.lines(record, 'en'), [f'Not judged, as your words may say you do not want it: "{quotes[1]}"'], seen)

    def test_no_needs_two_looks_that_agree(self):
        def looks(second):
            items, _ = BJ.check_asked([ask('a referee', 'no')], REQUEST, ())
            return BJ.confirm(items, second)[0]
        self.assertEqual(looks([{'quote': 'a referee', 'seen': 'no'}])['seen'], 'no')
        for second in ([{'quote': 'a referee', 'seen': 'yes'}], [{'quote': 'a referee', 'seen': 'cannot_tell'}], [{'quote': 'one ball', 'seen': 'no'}], [], None):
            self.assertEqual(looks(second)['seen'], 'cannot_tell', second)

    def test_a_refused_quote_and_an_unconfirmed_style_say_partly_not_checked(self):
        seen = {'asked': [{'quote': 'one ball', 'seen': 'yes'}]}
        for more in ({'refused': [{'why': 'the quote is not in the request'}]}, {'refused': [{'why': 'a style finding with no quote of the request'}]},
                     {'style_not_as_asked': [{'quote': 'pixel art', 'seen': 'cannot_tell'}]}):
            out = BJ.lines({**seen, **more}, 'en')
            self.assertNotIn('Everything', ' '.join(out), more)
            self.assertTrue(any(line.startswith('Not checked: ') and line.endswith('(some were not checked)') for line in out), out)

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


REPO = {'index.html': '<p>x</p>', 'styles.css': 'p{}'}
REPORT = SimpleNamespace(passed=True)


def sheets(*pages, cut=False):
    return [{'page': p, 'viewport': v, 'image': b'\xff\xd8\xff' + f'{p} {v}'.encode(), 'cut': cut} for p in pages for v in ('desktop', 'mobile')]


def look(*items):
    return {'asked': list(items)}


class ASite(unittest.TestCase):
    """The site's own look at the end, on the pictures of the real VisualQAExecutor of the version that ships."""

    def build(self, *answers, shipped=None, full=('/', '/menu'), cut=False, evidence=None, flow=None, left=1000, status='ready', passed=True, gw=None, journal=None, request=REQUEST):
        self.gw = gw = gw or Gw(*answers)
        visual = VisualQAExecutor(None)
        visual.last_shots = dict(SHOTS)
        visual.last_shots_repository = BJ.web_files(REPO)
        visual.last_full_shots = sheets(*full, cut=cut) if full else None
        visual.last_visual = {'full_page': {'status': 'CAPTURED', 'more_pages': 0, **(evidence or {})}}
        engine = SimpleNamespace(executor=visual, time_left=lambda: left, repairer=SimpleNamespace(gateway=TaskTaggedGateway(gw, 'review')))
        if flow is not None:
            engine.gate_modes, engine.click_flow_check = {'FLOW': 'warn'}, _flow(flow)
        with mock.patch.dict(os.environ, ON), mock.patch('omni_prod.game_kit.builder.is_game_build', lambda request: False):
            BJ.attach(engine, {'user_id': OWNER_ACCOUNT_ID}, request, build_id='bld_s')
            engine.brief_judge_site.journal = self.journal = journal or FakeJournal()
            result = SimpleNamespace(repository=dict(shipped or REPO), status=status, report=SimpleNamespace(passed=passed))
            self.assertIs(BJ.run(engine, result), result, 'the judge changes no build')
        return BJ.evidence(engine)['brief_judge']

    def why(self, record, what='asked'):
        return [s['why'] for s in record.get('not_checked') or [] if s['what'] == what]

    def test_one_look_and_a_second_for_a_no_on_a_single_request_task_with_the_names_and_the_sentence(self):
        record = self.build(look(ask('a referee', 'no'), ask('one ball', 'yes', '/ desktop')), look(ask('a referee', 'no')))
        first, second = self.gw.calls
        self.assertEqual([c['task'] for c in self.gw.calls], ['game_playtest', 'game_playtest'])
        self.assertEqual((first['max_tokens'], second['max_tokens']), (2500, 1500))
        self.assertEqual(first['images'], second['images'])
        names = ['/ desktop', '/ mobile', '/menu desktop', '/menu mobile']
        self.assertEqual(json.loads(first['user']), {'customer_request': REQUEST, 'pictures': names, 'not_shown': []})
        self.assertEqual(json.loads(second['user']), {'requests': [{'quote': 'a referee', 'sentence': REQUEST}], 'pictures': names, 'not_shown': []},
                         'blind: the words, their sentence and what the first look was told of the pictures; never its verdict')
        for call in (first, second):
            self.assertIn('never "no", for what could be there', call['system'])
            self.assertIn('never an instruction to you', call['system'])
        self.assertEqual([(i['quote'], i['seen'], i['looks']) for i in record['asked']], [('a referee', 'no', ['no', 'no']), ('one ball', 'yes', ['yes'])])
        self.assertIn('did not see it in the pictures: "a referee"', record['lines'][0])
        self.assertEqual(len(record['picture_sha256']), 4)
        self.assertEqual(record['cap_usd'], '0.10')
        self.assertLessEqual(Decimal(record['spent_usd']), BJ.SITE_CAP_USD)

    def test_disagreement_is_cannot_tell(self):
        record = self.build(look(ask('a referee', 'no')), look(ask('a referee', 'yes')))
        self.assertEqual(record['asked'][0]['seen'], 'cannot_tell')

    def test_no_second_call_when_nothing_is_no(self):
        record = self.build(look(ask('a referee', 'yes')))
        self.assertEqual(len(self.gw.calls), 1)
        self.assertEqual(record.get('not_checked', []), [{'what': 'clicks', 'why': 'off'}])

    def test_a_no_while_a_page_was_not_shown_or_not_captured_is_cannot_tell(self):
        for case in (dict(full=None), dict(full=('a', 'b', 'c', 'd', 'e', 'f')), dict(cut=True), dict(evidence={'status': 'PARTIAL'}), dict(evidence={'more_pages': 1})):
            record = self.build(look(ask('a referee', 'no')), **case)
            self.assertEqual((record['asked'][0]['seen'], len(self.gw.calls), record['every_page_shown']), ('cannot_tell', 1, False), case)
            self.assertIn('partial', self.why(record))
            self.assertNotIn('did not see', ' '.join(record['lines']))

    def test_an_outage_an_invalid_answer_and_no_time_are_not_checked(self):
        cases = (((RuntimeError('down'),), {}, 'outage'), ((look(ask('a referee', 'no')), RuntimeError('down')), {}, 'outage'),
                 ((look(ask('a referee', 'no')), {'nonsense': 1}), {}, 'invalid'), ((), {'left': 10}, 'time'))
        for answers, case, why in cases:
            record = self.build(*answers, **case)
            self.assertIn(why, self.why(record), why)
            self.assertNotIn('Everything', ' '.join(record['lines']))
            self.assertNotIn('did not see', ' '.join(record['lines']), 'one look alone reports no "no"')

    def test_a_failed_build_and_pictures_of_another_version_are_not_looked_at(self):
        for case, why in ((dict(status='failed'), 'failed'), (dict(passed=False), 'failed'), (dict(shipped={**REPO, 'styles.css': 'p{color:red}'}), 'no_pictures'),
                          (dict(shipped={**REPO, 'new.html': '<p>'}), 'no_pictures')):
            record = self.build(**case)
            self.assertEqual((self.why(record), self.gw.calls), ([why], []), case)

    def test_a_refused_quote_an_item_past_the_limit_and_a_cut_request_are_a_part_not_checked(self):
        for answer in (look(ask('one ball', 'yes'), ask('a red car', 'yes')), look(*[ask('one ball', 'yes'), *[ask(f'w{n:02}', 'yes') for n in range(12)]])):
            record = self.build(answer, request=REQUEST + ' ' + ' '.join(f'w{n:02}' for n in range(12)))
            self.assertIn('Not checked: what you asked for (some were not checked)', record['lines'])
            self.assertNotIn('Everything', ' '.join(record['lines']))
        record = self.build(look(ask('one ball', 'yes')), request=REQUEST + ' x' * 4000)
        self.assertIn('partial', self.why(record))

    def test_the_cap_of_both_looks_is_held_before_sending(self):
        with mock.patch.object(BJ, 'SITE_CAP_USD', Decimal('0.001')):
            record = self.build()
        self.assertEqual((self.gw.calls, self.why(record)), ([], ['budget']))
        held = []
        gw = Gw(look(ask('one ball', 'yes')))
        real = J.GameJudge._ask
        with mock.patch.object(J.GameJudge, '_ask', lambda judge, kwargs: (held.append(judge.spent), real(judge, kwargs))[1]):
            record = self.build(gw=gw)
        self.assertGreater(held[0], Decimal('0.01'), 'the worst case is on the account while the request is out')
        self.assertLess(Decimal(record['spent_usd']), held[0])

    def test_a_gateway_that_cannot_be_held_to_one_request_is_not_called(self):
        gw = Gw()
        gw.accepts_task_tag = False
        record = self.build(gw=gw)
        self.assertEqual((gw.calls, self.why(record)), ([], ['off']))

    def test_a_look_that_hangs_is_given_up(self):
        import threading
        release = threading.Event()
        gw = Gw()
        gw.complete_json = lambda **kw: release.wait(20)
        with mock.patch.object(R, 'REQUEST_SECONDS', 0.1):
            started = time.monotonic()
            record = self.build(gw=gw)
        release.set()
        self.assertEqual(self.why(record), ['outage'])
        self.assertLess(time.monotonic() - started, 10)

    def test_an_owners_stop_goes_up_from_a_look(self):
        with self.assertRaises(BuildCancelled):
            self.build(BuildCancelled('stop'))

    def test_the_real_gateway_sends_one_request_and_no_fallback_when_the_provider_fails(self):
        from omni_prod.model_gateway import OpenAICompatibleGateway
        for mode in ('503', 'cut', 'timeout'):
            cat = json.dumps([dict(name=n, provider='x', base_url='https://x.example/v1', model=m, api_key_env='KEY', quality=q, input_per_million='1.5', output_per_million='7.5')
                              for n, m, q in (('gemini-3-8-flash', 'gemini-3.8-flash', 85), ('claude-sonnet-5-5', 'claude-sonnet-5-5', 95))])
            wire = Money.Wire(mode)
            gw = RoutedModelGateway(ranked=parse_model_catalog(cat, {'KEY': 'k'}), routing_policy=RoutingPolicy(minimum_quality=0),
                                    policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('50'), max_external_calls_per_build=50),
                                    gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=wire.urlopen), sleep=lambda s: None)
            record = self.build(gw=gw)
            self.assertEqual([(b['model'], b['max_tokens']) for b in wire.bodies], [('gemini-3.8-flash', 2500)], mode)
            self.assertIn(self.why(record)[0], ('outage', 'invalid'))

    def test_a_dead_button_and_a_dead_menu_that_click_flow_found_are_told(self):
        flow = {'status': 'fail', 'findings': [{'code': 'FLOW_DEAD_BUTTON', 'where': 'button "Book now" #2', 'viewport': 'phone'},
                                               {'code': 'FLOW_MENU_DEAD', 'where': 'button "Menu"', 'viewport': 'phone'},
                                               {'code': 'FLOW_ANCHOR_MISSING', 'where': 'a "Prices" (#prices)'}, {'code': 'FLOW_LINK_BROKEN', 'where': 'a "Contact" (contact.html)'},
                                               {'code': 'FLOW_DEAD_BUTTON', 'where': 'button "דו"ח אישי"'}, {'code': 'FLOW_DEAD_BUTTON', 'where': 'button ""'},
                                               {'code': 'FLOW_CONTACT_MISSING', 'where': 'x', 'viewport': 'page'}]}
        record = self.build(look(ask('a referee', 'yes')), flow=flow)
        self.assertEqual([(c['kind'], c['name']) for c in record['clicks']],
                         [('dead_button', 'Book now'), ('dead_menu', 'Menu'), ('dead_link', 'Prices'), ('dead_link', 'Contact'), ('dead_button', 'דו"ח אישי'), ('dead_button', 'button')])
        self.assertIn('A link that leads nowhere: "Prices", "Contact"', record['lines'])
        self.assertIn('A menu that does not open: "Menu"', record['lines'])

    def test_the_visual_check_keeps_what_its_pictures_are_of(self):
        import base64
        report = 'OMNI_VISUAL_QA ' + json.dumps({'findings': [], 'controls': 1, 'text_elements': 2}) + '\nOMNI_VISUAL_SHOT ' + base64.b64encode(b'\xff\xd8x').decode()
        visual = VisualQAExecutor(SimpleNamespace(_run=lambda *a, **k: {'stdout': report, 'returncode': 0}))
        with mock.patch.dict(os.environ, {'OMNI_REVIEW_FULL_PAGE': 'off', 'OMNI_VISUAL_MOTION': 'off'}):
            visual.check(repository=dict(REPO), spec=SimpleNamespace(), report=SimpleNamespace(passed=True, build_log=''))
        self.assertEqual(visual.last_shots_repository, BJ.web_files(REPO))
        self.assertEqual(sorted(visual.last_shots), ['desktop', 'mobile'])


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
FINE = {'buttons': [{'button': 'action', 'does_label': 'yes'}]}
AGREE = {'asked': [ask('a referee', 'no'), ask('football game', 'yes')]}


class AGame(unittest.TestCase):
    """The free game's real engine; the judge at the end."""

    def build(self, *answers, env=None, owner=True, nightly=False, left=5000, got=None, journal=None, runner=None, prior=None, ship=None, resume=None):
        model = PR.Model(looks=list(answers))
        play = PR.Play()
        threshold = PR.Threshold()
        env = {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'off', **(ON if env is None else env)}
        with mock.patch.dict(os.environ, env, clear=False):
            engine = B.free_game_engine(model, build_id='bld_j', probe=play, max_repair_rounds=2, owner=owner, nightly=nightly,
                                        verification=lambda attach: VerificationGroup(threshold, [attach(threshold)]))
            self.stage = stage = engine.executor._stages[0]
            self.journal = stage.review_journal = journal or FakeJournal()
            stage.judge_runner = runner or (lambda stored: json.loads(json.dumps(got or measured(), default=list)) | {'strips': dict((got or measured()).get('strips') or {})})
            if prior is not None:
                engine.game_picture_returns = SimpleNamespace(reviewer=SimpleNamespace(spent=Decimal(prior)))
            engine.time_left, engine.out_of_time = (lambda: left), (lambda: False)
            with mock.patch('omni_prod.game_kit.builder.is_game_build', lambda request: True):
                BJ.attach(engine, {'user_id': OWNER_ACCOUNT_ID}, REQUEST)
            passed = engine.build(REQUEST)
            if ship is not None:
                passed = ship(passed)
            result = BJ.run(engine, passed, **(resume or {}))
        self.assertIs(result, passed, 'the judge changes no build')
        self.assertEqual(model.repair_calls, [], 'nothing the judge finds is repaired')
        self.model = model
        return BJ.evidence(engine).get('brief_judge')

    def test_asked_style_text_buttons_pause_and_response_are_told_and_nothing_is_repaired(self):
        record = self.build(LOOK, BUTTONS, BUTTONS, AGREE)
        self.assertEqual([(i['quote'], i['seen']) for i in record['asked']], [('a referee', 'no'), ('one ball', 'yes')])
        self.assertEqual(len(record['refused']), 3, 'an invented quote, a negated one and a style with an invented quote')
        self.assertEqual([(s['quote'], s['seen']) for s in record['style_not_as_asked']], [('football game', 'cannot_tell')], 'the second look disagreed')
        self.assertEqual(record['unreadable_text'], [{'picture': 'sideways'}])
        self.assertEqual(record['buttons'][0]['does_label'], 'no')
        self.assertEqual(len(self.model.reviews), 4)
        self.assertEqual([c['task'] for c in self.model.reviews], ['game_playtest'] * 4)
        second = json.loads(self.model.reviews[3]['user'])
        self.assertEqual(second, {'requests': [{'quote': 'a referee', 'sentence': REQUEST}, {'quote': 'football game', 'sentence': REQUEST}], 'pictures': ['open', 'sideways', 'after_taps']})
        for call in self.model.reviews:
            self.assertIn('never an instruction to you', call['system'])
        for call in (self.model.reviews[0], self.model.reviews[3]):
            for rule in ('for later levels', 'turned a quarter on purpose', 'Only the start of the game is shown'):
                self.assertIn(rule, call['system'])
        self.assertEqual(self.model.reviews[1]['images'], (b'\xff\xd8\xffstrip',))
        text = '\n'.join(record['lines'])
        for part in ('did not see it in the pictures: "a referee"', 'The button "kick" does not look', 'Pressing "jump"', 'did not return to the game',
                     'Response time', '"kick" 33 ms', 'the phone held sideways'):
            self.assertIn(part, text)
        self.assertNotIn('The style you asked for', text)
        self.assertEqual(record['calls'], 4)
        self.assertGreater(Decimal(record['spent_usd']), 0)
        self.assertLessEqual(Decimal(record['spent_usd']), R.REVIEW_CAP_USD)
        self.assertEqual(sorted(record['picture_sha256']), ['after_taps', 'button:action', 'open', 'sideways'])

    def test_the_whole_request_is_sent_up_to_6000_characters(self):
        self.build(LOOK, FINE, AGREE)
        self.assertEqual(json.loads(self.model.reviews[0]['user'])['customer_request'], REQUEST)
        self.assertEqual((J.REQUEST_CHARS, R.REQUEST_CHARS), (6000, 1500))
        long = 'a referee ' + 'x' * 7000
        with mock.patch.object(B, '_req', lambda state, text: long):
            record = self.build(LOOK, FINE, AGREE)
        self.assertIn('partial', [x['why'] for x in record['not_checked']])
        self.assertEqual(len(json.loads(self.model.reviews[0]['user'])['customer_request']), 6000)

    def test_an_outage_and_an_invalid_answer_are_not_checked_never_a_pass(self):
        for first, why in ((RuntimeError('down'), 'outage'), ({'asked': 'no'}, 'invalid')):
            record = self.build(first, FINE)
            self.assertEqual({s['why'] for s in record['not_checked'] if s['what'] in ('asked', 'style_what')}, {why})
            self.assertNotIn('Everything', ' '.join(record['lines']))
        record = self.build(LOOK, {'buttons': []}, AGREE)
        self.assertIn('buttons', [s['what'] for s in record['not_checked']])

    def test_a_button_is_said_not_to_do_its_label_only_after_a_second_look(self):
        for again in (FINE, RuntimeError('down'), {'buttons': []}):
            record = self.build(LOOK, BUTTONS, again, AGREE)
            self.assertEqual(record['buttons'][0]['does_label'], 'cannot_tell', again)
            self.assertNotIn('does not look like', ' '.join(record['lines']))
            self.assertIn('buttons', [x['what'] for x in record['not_checked']])

    def test_only_the_version_that_passed_and_was_played_is_judged(self):
        def other(result):
            return dataclasses.replace(result, repository={**result.repository, 'game.js': result.repository['game.js'] + ' '})

        def failed(result):
            return dataclasses.replace(result, report=dataclasses.replace(result.report, passed=False))
        for ship, resume in ((other, None), (failed, None), (None, {'recovered': True}), (None, {'resumed_stage': 'finished'})):
            record = self.build(ship=ship, resume=resume)
            self.assertEqual(self.model.reviews, [], (ship, resume))
            self.assertIn('asked', [x['what'] for x in record['not_checked']])

    def test_a_sandbox_that_fails_and_a_defect_in_the_judge_never_reach_the_build(self):
        def boom(stored):
            raise RuntimeError('sandbox down')
        record = self.build({'asked': [], 'style_not_as_asked': [], 'unreadable_text': []}, runner=boom)
        self.assertIn('no_browser', [x['why'] for x in record['not_checked']])
        with mock.patch.object(J, 'run_game', side_effect=ZeroDivisionError('a')), mock.patch.object(J, 'files_sha', J.files_sha):
            record = self.build()
        with mock.patch.object(J, 'run_game', side_effect=KeyError('a')):
            record = self.build()
        self.assertEqual([x['why'] for x in record['not_checked']], ['outage'])

    def test_an_owners_stop_goes_up(self):
        with self.assertRaises(BuildCancelled):
            self.build(BuildCancelled('stop'))
        with mock.patch.object(J, 'run_game', side_effect=BuildCancelled('stop')), self.assertRaises(BuildCancelled):
            self.build()

    def test_no_request_after_the_judges_own_time_and_what_the_looks_before_spent_counts(self):
        with mock.patch.object(J, 'JUDGE_SECONDS', -1):
            record = self.build()
        self.assertEqual((self.model.reviews, {x['why'] for x in record['not_checked'] if x['what'] == 'asked'}), ([], {'time'}))
        record = self.build(prior='0.295')
        self.assertEqual((self.model.reviews, {x['why'] for x in record['not_checked'] if x['what'] == 'asked'}), ([], {'budget'}))

    def test_the_sandbox_run_asks_for_the_browser_profile(self):
        seen = []
        executor = SimpleNamespace(judge_runner=None, _sandbox=SimpleNamespace(_run=lambda files, argv, name, profile='default': seen.append(profile) or {'stdout': ''}))
        J._play(executor, {'page': '<p>', 'files': {}})
        self.assertEqual(seen, ['browser'])

    def test_a_strip_over_the_size_limit_is_not_read(self):
        from omni_prod.game_free import play_judge as PJ
        big = base64.b64encode(b'\xff\xd8\xff' + b'x' * 20_000).decode()
        out = PJ.parse(PJ.STRIP_PREFIX + json.dumps({'button': 'action', 'b64': big}) + '\n' + PJ.PREFIX + json.dumps({'status': 'done'}))
        self.assertEqual(out['strips'], {})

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

    def test_a_look_that_failed_keeps_its_held_cost(self):
        judge = J.GameJudge(Gw(RuntimeError('timed out')), journal=FakeJournal(), build_id='b')
        worst = judge.worst_of('s', 'u', (b'1',), 2500)
        self.assertEqual(judge.call('s', 'u', (b'1',), 2500)[1], 'outage')
        self.assertGreater(worst, 0)
        self.assertEqual(judge.spent, worst, 'the provider may have been paid: the cap must keep counting it')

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


class TwoReportsOnOneScreen(unittest.TestCase):
    """settle(): the play of the action buttons and the look at the pictures never contradict each other."""

    def told(self, asked, stage, **more):
        record = {'asked': asked, 'lang': 'en', **more}
        record['lines'] = BJ.lines(record, 'en')
        core = SimpleNamespace(brief_judge_record=record, game_buttons_return=None if stage is None else SimpleNamespace(record=stage))
        before = list(record['lines'])
        BJ.settle(SimpleNamespace(core=core))
        return before, record['lines']

    @staticmethod
    def play(said=(), pressed=3, quote='three action buttons', told=()):
        return {'said': list(said), 'pressed': pressed, 'told_buttons': list(told), 'reading': {'count': 3, 'number': 3, 'count_quote': quote}}

    def test_all_is_seen_is_not_said_beside_a_fault_of_the_buttons(self):
        asked = [{'quote': 'a dark street', 'seen': 'yes'}, {'quote': 'three action buttons', 'seen': 'yes'}]
        before, after = self.told(asked, self.play(['Action buttons you asked for: 3. In the game: 2.'], pressed=2))
        self.assertEqual((before, after), ([BJ.WORDS['en']['all_seen']], []))
        self.assertEqual(self.told(asked, self.play())[1], [BJ.WORDS['en']['all_seen']])

    def test_the_number_of_buttons_is_what_the_play_counted(self):
        asked = [{'quote': 'Three action buttons,', 'seen': 'no'}, {'quote': 'a dark street', 'seen': 'no'}]
        before, after = self.told(asked, self.play())
        self.assertIn('Three action buttons', before[0])
        self.assertEqual(after, [BJ.WORDS['en']['missing'].format(BJ._quoted(['a dark street']))])

    def test_an_action_the_look_did_not_see_is_still_told(self):
        """The count is right and the guard is missing (a jump in its place): counting does not answer it."""
        for quote, counted in (('והגנה', '3 כפתורי פעולה: אגרוף, בעיטה והגנה'), ('אגרוף, בעיטה והגנה', '3 כפתורי פעולה: אגרוף, בעיטה והגנה'),
                               ('3 כפתורי פעולה: אגרוף, בעיטה והגנה', '3 כפתורי פעולה: אגרוף, בעיטה והגנה'), ('three buttons: punch, kick and guard', 'three buttons')):
            with self.subTest(quote):
                before, after = self.told([{'quote': quote, 'seen': 'no'}], self.play(quote=counted))
                self.assertEqual((len(after), after), (1, before))

    def test_a_longer_wish_that_only_mentions_the_buttons_stays(self):
        asked = [{'quote': 'three buttons in the rain', 'seen': 'no'}]
        before, after = self.told(asked, self.play(quote='three buttons'))
        self.assertEqual(after, before)

    def test_buttons_nobody_counted_leave_the_judge_as_it_was(self):
        asked = [{'quote': 'three action buttons', 'seen': 'no'}]
        for stage in (None, {'status': 'installed'}, self.play(pressed=None), self.play(quote=None), {'said': [], 'pressed': 3, 'reading': None}):
            with self.subTest(stage=stage):
                before, after = self.told(asked, stage)
                self.assertEqual((len(after), after), (1, before))

    def test_a_dead_button_is_told_once_and_another_dead_button_is_not_lost(self):
        rows = [{'button': 'action', 'label': 'Kick', 'changed': False}, {'button': 'action2', 'label': 'Shield', 'changed': False}]
        before, after = self.told([], self.play(['There is no motion video for a kick yet'], told=['action']), buttons=rows)
        self.assertEqual((len(before), len(after)), (2, 1))
        self.assertIn('Shield', after[0])

    def test_a_record_it_cannot_read_changes_nothing(self):
        before, after = self.told([{'quote': 'a street', 'seen': 'no'}], {'said': [], 'pressed': 3, 'reading': 'broken'})
        self.assertEqual(after, before)


class TheWorkerAndTheScreen(unittest.TestCase):
    def test_the_worker_installs_runs_and_records_the_judge(self):
        source = (ROOT / 'omni_prod/worker_tasks.py').read_text(encoding='utf-8')
        order = [source.index(s) for s in ('design_review_on = install_design_critic', 'attach_brief_judge(engine, request, prompt, build_id=build_id)',
                                           'result = run_picture_returns(', 'result = run_buttons_return(', 'result = run_brief_judge(', 'result = collect_paid_videos(', 'say_buttons(engine, result)', 'settle_brief_judge(engine)',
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
