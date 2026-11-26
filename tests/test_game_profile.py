"""Warehouse 134 (released by the owner 2026-11-23): a customer's game request is a game, end to end.

The real path, with a scripted model answer and no network:
  ConversationSupervisor.turn      the request is classified `game`, asked the game's questions (what the player does,
                                   how one wins, who it is for), and its brief carries no site field (acceptance 6)
  output_profile                   `game` is EXECUTABLE only with its profile, built by canvas_game_v1 -- never
                                   web_graph_v1 (acceptance 1)
  game_builder.build               the model's definition is checked by the kit's schema before anything runs; an
                                   invalid one is refused out loud, never repaired or defaulted (acceptance 5)
  worker_tasks._run_live_build_job the production worker job: a game request reaches the game builder, never the web
                                   engine; only a game game_probe passed becomes a version; a failure is said to the
                                   customer in plain words with the next action (acceptance 3, warehouse 132)

Here the probe is a scripted verdict (this file runs in v24-ci, which has no browser). tests/test_game_kit.py
(TheGamesPlay) plays the same worker builds in a real Chromium; the game-kit job runs it, where a skip fails.
The in-memory brief, conversation and job stores stand in for SQL only.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod.conversation.store import MemoryConversationStore
from omni_prod.conversation.supervisor import ConversationSupervisor
from tests.test_conversation_os import MemoryBriefs

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {k: json.loads((ROOT / 'omni_prod/game_kit/samples' / f'{k}.json').read_text(encoding='utf-8'))
           for k in ('platformer', 'shooter', 'match', 'runner')}
GAME = 'אני רוצה משחק פלטפורמות קטן לטלפון, עם שלבים וניקוד'
SITE = 'אתר לעסק שלי, אטליז הגבעה, עם שעות פתיחה וטלפון'
SITE_WORDS = ('אתר', 'עמוד', 'דף', 'טלפון של העסק', 'כתובת', 'שעות פתיחה', 'פרטים אישיים', 'התחברות', 'website', 'page')
JARGON = ('דפדפן', 'api', 'מנוע', 'פרופיל', 'runtime', 'engine', 'profile', 'backend', 'שרת', 'canvas', 'json', 'schema')


def says(text, word):
    """The word as a whole word (a Hebrew prefix letter allowed): "אישרתם" (you approved) does not say "שרת"."""
    return re.search(r'(?<![\wא-ת])[הבלוכמש]?' + re.escape(word) + r'(?![\wא-ת])', text.lower()) is not None


def supervisor():
    return ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore())


def game_brief(kind='platformer', lang='he', win='מגיעים לדגל', audience='kids', prompt=GAME):
    from omni_prod import discovery as d
    b = d.start_game(prompt, lang)
    for qid, value in (('game_play', kind), ('game_win', win), ('game_audience', audience)):
        b.fields[qid] = {'value': value, 'source': 'answer', 'question_id': qid, 'confidence': 'confirmed'}
    return b


class ScriptedModel:
    """The model's answers, in order; every request it was sent is kept (system + user)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.sent = []

    def complete_json(self, *, system, user, max_tokens, **kw):
        self.sent.append({'system': system, 'user': json.loads(user), 'max_tokens': max_tokens})
        if not self.answers:
            raise AssertionError('the model was asked more often than scripted')
        return copy.deepcopy(self.answers.pop(0))


def passing_probe(calls=None):
    def probe(html, defn):
        if calls is not None:
            calls.append((html, defn))
        return {'ok': True, 'findings': [], 'measures': {'computer': {'fps': 60, 'score': 10, 'end': 'won'},
                                                         'phone': {'fps': 60, 'score': 10, 'end': 'lost', 'buttons': 3}}}
    return probe


def failing_probe(*kinds):
    def probe(html, defn):
        return {'ok': False, 'measures': {},
                'findings': [{'kind': k, 'where': 'phone', 'message': f'planted {k}'} for k in kinds]}
    return probe


class TheProfile(unittest.TestCase):
    """Acceptance 1."""

    def test_the_game_has_its_own_profile_built_by_canvas_game_v1(self):
        from omni_prod.intake.families import EXECUTABLE
        from omni_prod.output_profile import BUILDER_GAME_V1, BUILDER_WEB_V1, PROFILES, route
        self.assertEqual(BUILDER_GAME_V1, 'canvas_game_v1')
        self.assertEqual(PROFILES['game'].builder, 'canvas_game_v1')
        self.assertNotEqual(PROFILES['game'].builder, BUILDER_WEB_V1)
        self.assertIn('game', EXECUTABLE)
        self.assertIs(route('game').profile, PROFILES['game'])
        for kind in ('web_app', 'website'):
            self.assertEqual(PROFILES[kind].builder, 'web_graph_v1')

    def test_a_game_profile_that_points_to_the_web_engine_stops_the_registry(self):
        from omni_prod.output_profile import BUILDER_WEB_V1, PROFILES, check_builders
        check_builders(PROFILES)
        with self.assertRaises(RuntimeError) as e:
            check_builders({**PROFILES, 'game': dataclasses.replace(PROFILES['game'], builder=BUILDER_WEB_V1)})
        self.assertIn("'game' is built only by 'canvas_game_v1'", str(e.exception))
        with self.assertRaises(RuntimeError):            # a profile with no declared builder
            check_builders({**PROFILES, 'media': PROFILES['website']})

    def test_the_game_is_executable_only_together_with_its_profile(self):
        from omni_prod.intake.families import EXECUTABLE, FAMILIES
        from omni_prod.output_profile import PROFILES, UNSUPPORTED, check_truth
        self.assertEqual(set(PROFILES), set(EXECUTABLE))
        self.assertNotIn('game', UNSUPPORTED)
        with self.assertRaises(RuntimeError):            # executable without its profile
            check_truth({k: v for k, v in PROFILES.items() if k != 'game'}, UNSUPPORTED, EXECUTABLE, FAMILIES)

    def test_the_game_brief_carries_none_of_a_sites_fields(self):
        from omni_prod import discovery as d
        from omni_prod.intake import artifact_fields as AF
        from omni_prod.output_profile import PROFILES
        p = PROFILES['game']
        site = {f.name for kind in ('website', 'web_app') for f in AF.fields_for(kind)} | {q.field for q in d.QUESTIONS}
        self.assertEqual(set(p.forbidden_brief_fields), site - set(d.GAME_FIELDS))
        self.assertEqual(p.required_brief_fields, d.GAME_FIELDS)
        self.assertFalse(set(p.required_brief_fields) & set(p.forbidden_brief_fields))
        self.assertEqual(p.gates, ('game_definition_schema', 'game_probe'))
        self.assertEqual(p.acceptance_checks, ('omni_prod.game_kit.schema', 'omni_prod.game_kit.probe'))
        from omni_prod.game_builder import GAME_CORRECTIONS
        self.assertEqual(p.repair_rounds_max, GAME_CORRECTIONS)

    def test_the_web_engines_plan_never_takes_a_game(self):
        from omni_prod.planning import architect, feasibility as F
        from omni_prod.intake.families import WEB_FAMILIES
        self.assertEqual(set(architect.EXECUTABLE), set(WEB_FAMILIES))
        contract = SimpleNamespace(unresolved_questions=(), product_family='game', integrations=[],
                                   authentication_requirements={'mode': 'none'}, data_requirements={})
        self.assertTrue(F.R.snapshot()['loaded'])
        verdict = F.assess(contract)
        self.assertEqual([f.outcome for f in verdict.findings if f.item == 'product family game'], [F.UNSUPPORTED])
        self.assertFalse(verdict.buildable)

    def test_each_request_names_its_builder(self):
        from omni_prod.game_builder import request_text
        from omni_prod.output_profile import builder_for_request
        self.assertEqual(builder_for_request(request_text(game_brief())), 'canvas_game_v1')
        self.assertEqual(builder_for_request('--- Approved project brief\nאתר לאטליז'), 'web_graph_v1')
        self.assertEqual(builder_for_request(GAME), 'web_graph_v1')    # words alone are no approved game brief


class TheConversation(unittest.TestCase):
    """Acceptance 6: game questions, a game brief, one approval."""

    def test_a_game_request_is_asked_game_questions_and_never_a_site_question(self):
        from omni_prod import discovery as d
        from omni_prod.output_profile import PROFILES
        sup = supervisor()
        with mock.patch.object(ConversationSupervisor, '_classify', side_effect=AssertionError('no web lane')), \
                mock.patch.object(ConversationSupervisor, '_interpreter', side_effect=AssertionError('no model')):
            t = sup.turn(project_id='p', account_id='a', message=GAME)
        self.assertIsNone(t.unsupported)
        self.assertEqual([q.id for q in t.questions], ['game_win'])         # the kind was said: platformer
        self.assertEqual(t.brief_row.brief.values()['game_play'], 'platformer')
        self.assertTrue(set(t.brief_row.brief.fields) <= set(d.GAME_FIELDS), t.brief_row.brief.fields)
        self.assertFalse(set(t.brief_row.brief.fields) & set(PROFILES['game'].forbidden_brief_fields))
        self.assertTrue(t.reply.endswith('איך מנצחים במשחק? כתבו במשפט אחד.'), t.reply)
        for word in SITE_WORDS + JARGON:
            self.assertFalse(says(t.reply, word), word)
        self.assertEqual(t.to_dict('he')['interpretation']['product'], 'game')
        stored = [m for m in sup.store.messages_for('p', limit=10) if m['role'] == 'assistant'][-1]
        self.assertEqual(stored['interpretation']['asked'], ['game_win'])

    def test_the_game_brief_never_reads_a_sites_fields_from_the_request(self):
        from omni_prod import discovery as d
        text = 'אני רוצה משחק פלטפורמות לילדים בצבעים כחול וירוק, בעברית, בלי התחברות'
        self.assertTrue({'color', 'languages', 'login'} <= set(d.start(text).fields))     # what a site's brief reads
        t = supervisor().turn(project_id='p', account_id='a', message=text)
        self.assertEqual(set(t.brief_row.brief.fields), {'product', 'game_lang', 'game_play', 'game_audience'})
        self.assertEqual(t.brief_row.brief.hints, {})

    def test_the_requirements_panel_and_the_summary_show_the_game_and_nothing_of_a_site(self):
        from omni_prod import discovery as d
        self.assertEqual(d.panel_group(d.start_game('אני רוצה משחק', 'he')), ('game', list(d.GAME_QUESTIONS)))
        s = d.summary(game_brief(win=d.GAME_WIN_USUAL))
        self.assertEqual(list(s['sections']), ['game'])
        self.assertEqual([x['field'] for x in s['sections']['game']], ['game_play', 'game_win', 'game_audience'])
        self.assertEqual(s['sections']['game'][1]['value'], 'כמו שמקובל במשחק כזה')
        self.assertTrue(s['complete'])
        shown = json.dumps(s, ensure_ascii=False)
        for word in ('התחברות', 'פרטים אישיים', 'אתר', 'מבקרים'):
            self.assertNotIn(word, shown, word)

    def test_what_how_to_win_and_for_whom_one_question_at_a_time_then_one_approval(self):
        from omni_prod import discovery as d
        sup = supervisor()
        t = sup.turn(project_id='p', account_id='a', message='אני רוצה משחק')
        asked = [q.id for q in t.questions]
        t = sup.turn(project_id='p', account_id='a', answers={'game_play': 'shooter'})
        asked += [q.id for q in t.questions]
        t = sup.turn(project_id='p', account_id='a', message='מנצחים כשכל החלליות נעלמות')
        asked += [q.id for q in t.questions]
        self.assertEqual(asked, ['game_play', 'game_win', 'game_audience'])
        self.assertEqual(t.actions, [])
        t = sup.turn(project_id='p', account_id='a', message='לכל המשפחה')
        self.assertEqual(t.questions, [])
        row = sup.briefs.latest('p')
        self.assertTrue(row.complete)
        self.assertEqual(row.brief.values(), {'product': 'game', 'game_lang': 'he', 'game_play': 'shooter',
                                              'game_win': 'מנצחים כשכל החלליות נעלמות', 'game_audience': 'family'})
        self.assertEqual(t.actions, [{'type': 'approve_game_build', 'brief_revision': row.revision,
                                      'brief_fingerprint': row.fingerprint}])
        self.assertIn('יורים באויבים שמגיעים מלמעלה', t.reply)
        self.assertIn('בטלפון משחקים בכפתורים על המסך', t.reply)
        self.assertEqual(d.pending(row.brief), [])

    def test_a_typed_answer_that_names_no_option_is_asked_again(self):
        sup = supervisor()
        sup.turn(project_id='p', account_id='a', message='אני רוצה משחק')
        t = sup.turn(project_id='p', account_id='a', message='משהו כיפי')
        self.assertEqual([q.id for q in t.questions], ['game_play'])
        self.assertTrue(t.reply.startswith('לא הבנתי את התשובה.'), t.reply)
        self.assertNotIn('game_play', sup.briefs.latest('p').brief.fields)
        t = sup.turn(project_id='p', account_id='a', message='ריצה אינסופית')
        self.assertEqual(sup.briefs.latest('p').brief.values()['game_play'], 'runner')

    def test_the_approval_without_an_admission_says_so_and_builds_nothing(self):
        sup = supervisor()
        for step in ({'message': GAME}, {'message': 'מגיעים לדגל'}, {'answers': {'game_audience': 'kids'}}):
            t = sup.turn(project_id='p', account_id='a', **step)
        fp = t.actions[0]['brief_fingerprint']
        a = sup.approve_game(project_id='p', account_id='a', brief_fingerprint=fp)
        self.assertEqual(a.interpretation['game_build'], 'not_admitted')
        self.assertIn('עוד אי אפשר', a.reply)
        self.assertIn('כן:', a.reply)
        self.assertEqual(a.actions, [])
        for word in JARGON:
            self.assertFalse(says(a.reply, word), word)

    def test_an_approval_admits_exactly_the_approved_game_once(self):
        from omni_prod.game_builder import parse_request
        sup, calls = supervisor(), []
        sup.game_admission = lambda **kw: calls.append(kw) or {'build_id': 'bld_game'}
        for step in ({'message': GAME}, {'message': 'מגיעים לדגל'}, {'answers': {'game_audience': 'kids'}}):
            t = sup.turn(project_id='p', account_id='a', **step)
        row = sup.briefs.latest('p')
        stale = sup.approve_spec(project_id='p', account_id='a', brief_fingerprint='0' * 64)  # the web button, stale
        self.assertEqual(calls, [])
        self.assertTrue(stale.reply.startswith('הבקשה השתנתה'), stale.reply)
        a = sup.approve_spec(project_id='p', account_id='a', brief_fingerprint=row.fingerprint)
        self.assertEqual(len(calls), 1)
        self.assertEqual(a.interpretation['game_build'], 'bld_game')
        self.assertEqual(parse_request(calls[0]['prompt']), {
            'kind': 'platformer', 'win': 'מגיעים לדגל', 'audience': 'kids', 'lang': 'he', 'request': GAME})
        self.assertEqual((calls[0]['brief_revision'], calls[0]['brief_fingerprint']), (row.revision, row.fingerprint))
        typed = sup.turn(project_id='p', account_id='a', message='מאשר')          # "approve" typed, same game
        self.assertEqual(typed.interpretation['game_build'], 'bld_game')
        self.assertEqual(len(calls), 2)

    def test_a_project_with_a_site_brief_is_never_turned_into_a_game(self):
        sup = supervisor()
        first = sup.turn(project_id='p', account_id='a', message=SITE)
        t = sup.turn(project_id='p', account_id='a', message='תבנה לי משחק פלטפורמות')
        self.assertIn('פרויקט חדש', t.reply)
        self.assertEqual(t.brief_row.revision, first.brief_row.revision)
        self.assertEqual(sup.briefs.latest('p').fingerprint, first.brief_row.fingerprint)
        self.assertEqual(t.questions, [])

    def test_a_language_the_kit_cannot_write_is_refused_in_words_and_nothing_is_saved(self):
        sup = supervisor()
        t = sup.turn(project_id='p', account_id='a', message='I want a platformer game for my phone', lang='fr')
        self.assertIn('not yet', t.reply)
        self.assertIsNone(sup.briefs.latest('p'))

    def test_a_site_request_still_takes_the_site_lane(self):
        t = supervisor().turn(project_id='p', account_id='a', message=SITE)
        self.assertNotEqual((t.interpretation or {}).get('product'), 'game')
        self.assertFalse(any(q.id.startswith('game_') for q in t.questions))


class TheBuilder(unittest.TestCase):
    """Acceptance 5: the definition is checked before anything runs; refused out loud, never repaired."""

    def build(self, model, probe=None):
        from omni_prod import game_builder
        from omni_prod.game_builder import request_text
        return game_builder.build(request_text(game_brief()), gateway=model, probe=probe or passing_probe())

    def test_a_valid_definition_is_assembled_from_the_tested_runtime_and_probed(self):
        from omni_prod.game_kit.assemble import RUNTIME
        calls = []
        model = ScriptedModel(SAMPLES['platformer'])
        r = self.build(model, passing_probe(calls))
        self.assertTrue(r.ready, r.evidence())
        self.assertEqual(len(calls), 1)
        self.assertIn(RUNTIME, r.repository['index.html'])
        self.assertEqual(json.loads(r.repository['game.json']), SAMPLES['platformer'])
        self.assertEqual(json.loads(r.repository['.omni/project.json'])['start'][:3], ['python', '-m', 'http.server'])
        sent = model.sent[0]['user']['brief']
        self.assertEqual((sent['kind'], sent['language'], sent['audience']), ('platformer', 'he', 'kids'))
        self.assertEqual(sent['how_to_win_in_the_customers_words'], 'מגיעים לדגל')

    def test_an_invalid_definition_never_becomes_a_page_or_reaches_the_probe(self):
        bad = dict(SAMPLES['platformer'], gravity=3)
        calls = []
        model = ScriptedModel(bad, bad)
        with mock.patch('omni_prod.game_builder.build_html', side_effect=AssertionError('assembled an invalid game')):
            r = self.build(model, passing_probe(calls))
        self.assertFalse(r.ready)
        self.assertEqual(r.error_code, 'game_definition_invalid')
        self.assertEqual(calls, [])
        self.assertEqual(r.repository, {})
        self.assertEqual([a['accepted'] for a in r.attempts], [False, False])
        self.assertIn("unknown key 'gravity'", r.error_message)
        # the correction is asked out loud: the model is shown its definition and every problem
        self.assertIn("game has an unknown key 'gravity'", model.sent[1]['user']['problems_a_program_found'])
        self.assertEqual(model.sent[1]['user']['your_previous_definition'], bad)

    def test_a_missing_key_is_refused_not_defaulted(self):
        bad = copy.deepcopy(SAMPLES['platformer'])
        del bad['player']['lives']
        r = self.build(ScriptedModel(bad, bad))
        self.assertEqual(r.error_code, 'game_definition_invalid')
        self.assertIn("player is missing 'lives'", r.error_message)

    def test_a_definition_of_another_game_is_refused(self):
        other = SAMPLES['runner']                       # valid, but not the platformer the customer approved
        english = dict(SAMPLES['platformer'], lang='en')
        r = self.build(ScriptedModel(other, english))
        self.assertEqual(r.error_code, 'game_definition_invalid')
        self.assertEqual(r.attempts[0]['problems'], ["kind must be 'platformer' (the approved game), got 'runner'"])
        self.assertEqual(r.attempts[1]['problems'], ["lang must be 'he' (the customer's language), got 'en'"])

    def test_one_correction_is_allowed_and_kept_in_the_evidence(self):
        model = ScriptedModel(dict(SAMPLES['platformer'], time_limit_s=5), SAMPLES['platformer'])
        r = self.build(model)
        self.assertTrue(r.ready)
        self.assertEqual([a['accepted'] for a in r.attempts], [False, True])
        self.assertEqual(r.evidence()['definition_attempts'][0]['problems'],
                         ['time_limit_s must be a whole number from 10 to 300, got 5'])

    def test_a_game_the_probe_could_not_play_is_a_failed_build(self):
        r = self.build(ScriptedModel(SAMPLES['platformer']), failing_probe('no_touch_controls', 'slow'))
        self.assertFalse(r.ready)
        self.assertEqual(r.error_code, 'game_probe_failed')
        self.assertEqual([f['acceptance_id'] for f in r.failures],
                         ['game-probe:no_touch_controls', 'game-probe:slow'])

    def test_a_probe_with_no_verdict_is_no_pass(self):
        r = self.build(ScriptedModel(SAMPLES['platformer']), lambda html, defn: {'ok': True, 'findings': [{
            'kind': 'slow', 'where': 'computer', 'message': '12 frames'}]})
        self.assertFalse(r.ready)
        r = self.build(ScriptedModel(SAMPLES['platformer']), lambda html, defn: {'ok': False, 'findings': []})
        self.assertFalse(r.ready)
        self.assertEqual([f['acceptance_id'] for f in r.failures], ['game-probe'])

    def test_a_probe_that_cannot_run_is_never_a_pass(self):
        from omni_prod.game_builder import ProbeNotRun

        def no_browser(html, defn):
            raise ProbeNotRun('no browser here')
        r = self.build(ScriptedModel(SAMPLES['platformer']), no_browser)
        self.assertFalse(r.ready)
        self.assertEqual(r.error_code, 'game_probe_not_run')
        self.assertEqual(r.repository, {})

    def test_only_a_whole_approved_game_brief_is_a_game_request(self):
        from omni_prod.game_builder import GAME_BRIEF_MARKER, parse_request, request_text
        from omni_prod import discovery as d
        good = json.loads(request_text(game_brief()).split(GAME_BRIEF_MARKER, 1)[1])
        for broken in ({**good, 'kind': 'rpg'}, {**good, 'audience': 'robots'}, {**good, 'lang': 'fr'},
                       {**good, 'win': ' '}, {k: v for k, v in good.items() if k != 'win'}, {**good, 'extra': 1}):
            with self.subTest(broken), self.assertRaises(ValueError):
                parse_request(GAME_BRIEF_MARKER + '\n' + json.dumps(broken))
        with self.assertRaises(ValueError):
            parse_request(GAME_BRIEF_MARKER + '\nnot json')
        with self.assertRaises(ValueError):
            request_text(d.start('אתר לאטליז'))           # a site's brief is no game request
        with self.assertRaises(ValueError):
            request_text(d.start_game('אני רוצה משחק', 'he'))   # an incomplete game brief cannot be built
        with self.assertRaises(ValueError):
            d.start_game('אני רוצה משחק', 'fr')


def harness(prompt=None):
    from omni_prod.game_builder import request_text
    from tests.test_m3_preview_logic import BuildHarness
    h = BuildHarness()
    h.jobs.request = {**h.jobs.request, 'prompt': prompt or request_text(game_brief()),
                      'public_project_id': 'prj_game', 'user_id': 'usr_customer'}
    return h


def run_and_announce(h):
    from omni_prod.build_announcement import FailureWitness, announce_if_failed
    witness, store = FailureWitness(h.jobs), MemoryConversationStore()
    real = h.jobs
    h.jobs = witness
    try:
        outcome = h.run()
    finally:
        h.jobs = real
        announce_if_failed(witness, conversation=store, request=real.get_request('bld_1'), build_id='bld_1')
    return outcome, store.messages_for('prj_game', limit=10)


class TheWorker(unittest.TestCase):
    """Acceptance 3 on the production worker job (worker_tasks._run_live_build_job, the BuildHarness platform)."""

    def test_a_game_request_is_built_by_the_game_builder_and_never_by_the_web_engine(self):
        from omni_prod.models import BuildStatus
        h = harness()
        model = ScriptedModel(SAMPLES['platformer'])
        h.gateway.complete_json = model.complete_json
        calls = []
        with mock.patch('omni_prod.game_builder.default_probe', passing_probe(calls)):
            outcome, said = run_and_announce(h)
        self.assertEqual(outcome, 'ready')
        h.engine.build.assert_not_called()
        h.platform.brain.decide.assert_not_called()
        self.assertEqual(len(model.sent), 1)
        self.assertEqual(len(calls), 1)
        committed = h.workspace.commit.call_args.kwargs
        self.assertEqual(set(committed['repository']), {'index.html', 'game.json', '.omni/project.json'})
        self.assertEqual(committed['project_id'], 'tenant_abc')
        self.assertEqual(h.final['target'], BuildStatus.READY)
        self.assertEqual(h.final['result_version_id'], 'ver_1')
        ev = h.final['evidence_json']
        self.assertEqual(ev['builder'], 'canvas_game_v1')
        self.assertTrue(ev['release_ready'])
        self.assertEqual(ev['gates']['verification'], {'passed': True, 'failures': []})
        self.assertIn('billing', ev)
        self.assertEqual(said, [])

    def test_a_game_that_fails_game_probe_is_never_shown_and_the_customer_is_told_in_words(self):
        from omni_prod.models import BuildStatus
        h = harness()
        h.gateway.complete_json = ScriptedModel(SAMPLES['platformer']).complete_json
        with mock.patch('omni_prod.game_builder.default_probe', failing_probe('no_touch_controls')):
            outcome, said = run_and_announce(h)
        self.assertEqual(outcome, 'failed')
        h.workspace.commit.assert_not_called()                   # no version: nothing can be shown
        self.assertEqual(h.final['target'], BuildStatus.FAILED)
        self.assertIsNone(h.final['result_version_id'])
        self.assertEqual(h.final['error_code'], 'game_probe_failed')
        self.assertFalse(h.final['evidence_json']['release_ready'])
        [m] = said
        self.assertEqual(h.final['evidence_json']['billing'], 'released')
        self.assertEqual(m['content'], 'לא הצלחנו לבנות את המשחק הפעם. בטלפון אין במשחק כפתורים על המסך שאפשר ללחוץ '
                                       'עליהם — בטלפון אי אפשר לשחק בו. לא חויבתם. זה אצלנו, לא אצלכם. אפשר לנסות '
                                       'שוב: לחצו על "לנסות לבנות שוב".')
        self.assertEqual(m['interpretation']['findings'], ['game-probe:no_touch_controls'])
        self.assertEqual([a['type'] for a in m['interpretation']['actions']], ['retry_build'])

    def test_an_invalid_definition_fails_the_build_before_anything_runs(self):
        h = harness()
        bad = dict(SAMPLES['platformer'], script='alert(1)')
        h.gateway.complete_json = ScriptedModel(bad, bad).complete_json
        calls = []
        with mock.patch('omni_prod.game_builder.default_probe', passing_probe(calls)):
            outcome, said = run_and_announce(h)
        self.assertEqual(outcome, 'failed')
        self.assertEqual(calls, [])
        h.workspace.commit.assert_not_called()
        self.assertEqual(h.final['error_code'], 'game_definition_invalid')
        self.assertEqual(h.final['evidence_json']['repair_rounds'], 1)
        self.assertTrue(said[0]['content'].startswith('לא הצלחנו לבנות את המשחק הפעם. לא הצלחנו להרכיב את המשחק'))

    def test_a_game_plans_no_picture_and_never_reaches_the_image_or_infrastructure_stage(self):
        """The image work (validate_plan refuses a picture with no subject; a required one becomes the question
        image_subject): a game plans no picture, so no picture question can ever stop a game."""
        from omni_prod import worker_tasks
        from omni_prod.output_profile import PROFILES
        self.assertEqual(PROFILES['game'].asset_kinds, ())
        h = harness()
        h.gateway.complete_json = ScriptedModel(SAMPLES['platformer']).complete_json
        images, infrastructure = mock.MagicMock(), mock.MagicMock()
        with mock.patch('omni_prod.game_builder.default_probe', passing_probe()):
            outcome = worker_tasks._run_live_build_job(
                'bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace, components_factory=h.factory,
                quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security,
                capability_stage=images, infrastructure_stage=infrastructure)
        self.assertEqual(outcome, 'ready')
        self.assertEqual(images.mock_calls, [])
        self.assertEqual(infrastructure.mock_calls, [])
        h.platform.brain.decide.assert_not_called()         # the capability plan (and its pictures) is never made

    def test_a_site_request_still_reaches_the_web_engine(self):
        h = harness(prompt='Build a todo app')
        self.assertEqual(h.run(), 'ready')
        h.engine.build.assert_called_once()


class TheWords(unittest.TestCase):
    """Warehouse 132 for games: every way a game build can fail has words, in every language."""

    def test_every_finding_game_probe_reports_has_words_in_every_language(self):
        from omni_prod import gate_words
        from omni_prod.game_kit import probe
        source = (ROOT / 'omni_prod/game_kit/probe.py').read_text(encoding='utf-8')
        self.assertEqual(set(re.findall(r"find\('([a-z_]+)'", source)), set(probe.FINDING_KINDS))
        keys = [f'game-probe:{k}' for k in probe.FINDING_KINDS] + ['game-probe', 'game-definition', 'game-probe-not-run']
        for key in keys:
            for lang in gate_words.LANGS:
                with self.subTest(key=key, lang=lang):
                    w = gate_words.words(key, lang)
                    self.assertEqual(w['action'], 'retry')
                    self.assertEqual(gate_words.key_of(key.split(':')[0] if key.count(':') == 0 else key, 'x'), key)

    def test_a_failed_game_names_the_game(self):
        from omni_prod.build_announcement import message_for
        for lang, word in (('he', 'המשחק'), ('en', 'the game'), ('ar', 'اللعبة')):
            self.assertIn(word, message_for(build_id='b', error_code='game_probe_failed', billing=None, lang=lang,
                                            product='game')['content'])
        self.assertIn('האתר', message_for(build_id='b', error_code='x', billing=None)['content'])
        with self.assertRaises(ValueError):
            message_for(build_id='b', error_code='x', billing=None, product='song')


if __name__ == '__main__':
    unittest.main()
