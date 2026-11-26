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


def use_probe(probe):
    """The worker's probe for one test: production plays the game in the browser sandbox (game_builder.worker_probe);
    a test hands the job a scripted verdict or this machine's Chromium instead."""
    return mock.patch('omni_prod.game_builder.worker_probe', lambda build_id, env=None: probe)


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
        # the screen's existing approve button (app.js: approve_spec -> POST .../spec-approval), no new control
        self.assertEqual(t.actions, [{'type': 'approve_spec', 'brief_revision': row.revision,
                                      'brief_fingerprint': row.fingerprint}])
        self.assertIn('לחצו על "כן, זה נכון"', t.reply)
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

    def test_no_admission_is_a_configuration_error_never_a_quiet_answer(self):
        sup = supervisor()                                   # a supervisor built without investor_app's wiring
        for step in ({'message': GAME}, {'message': 'מגיעים לדגל'}, {'answers': {'game_audience': 'kids'}}):
            t = sup.turn(project_id='p', account_id='a', **step)
        fp = t.actions[0]['brief_fingerprint']
        before = len(sup.store.messages_for('p', limit=50))
        with self.assertRaises(RuntimeError):
            sup.approve_game(project_id='p', account_id='a', brief_fingerprint=fp)
        self.assertEqual(len(sup.store.messages_for('p', limit=50)), before)      # nothing stored, nothing said

    def test_the_production_supervisor_admits_through_the_sites_admission(self):
        """investor_app._supervisor wires game_admission to _admit_game_build for the account that owns the project."""
        from omni_prod import investor_app
        calls = []
        with mock.patch.object(investor_app, '_admit_game_build', lambda **kw: calls.append(kw) or {'build_id': 'b'}), \
                mock.patch.object(investor_app, '_brief_repo', return_value=MemoryBriefs()), \
                mock.patch.object(investor_app, '_conversation_store', return_value=MemoryConversationStore()), \
                mock.patch.object(investor_app, '_v28') as v28:
            from omni_prod.pricing import PLAN_CATALOG, PlanCode
            v28.subscriptions.plan_for.return_value = PLAN_CATALOG[PlanCode.BASIC]
            sup = investor_app._supervisor('tenant_key', 'usr_owner')
            self.assertTrue(callable(sup.game_admission))
            sup.game_admission(project_id='prj', account_id='usr_owner', prompt='x', brief_revision=1,
                               brief_fingerprint='f')
        self.assertEqual(calls, [{'key': 'tenant_key', 'project_id': 'prj', 'account_id': 'usr_owner', 'prompt': 'x',
                                  'brief_revision': 1, 'brief_fingerprint': 'f'}])

    def test_a_refused_admission_is_said_in_words_and_offers_the_button_again(self):
        from omni_prod.game_builder import AdmissionRefused
        sup = supervisor()

        def refuse(**kw):
            raise AdmissionRefused('build_allowance_exhausted', 'credits')
        sup.game_admission = refuse
        for step in ({'message': GAME}, {'message': 'מגיעים לדגל'}, {'answers': {'game_audience': 'kids'}}):
            t = sup.turn(project_id='p', account_id='a', **step)
        row = sup.briefs.latest('p')
        a = sup.approve_game(project_id='p', account_id='a', brief_fingerprint=row.fingerprint)
        self.assertEqual(a.interpretation, {'product': 'game', 'game_build_refused': 'build_allowance_exhausted'})
        self.assertIn('נגמרו הקרדיטים', a.reply)
        self.assertEqual([x['type'] for x in a.actions], ['approve_spec'])
        for word in JARGON:
            self.assertFalse(says(a.reply, word), word)

    def test_an_approval_admits_exactly_the_approved_game_once(self):
        from omni_prod.game_builder import parse_request
        sup, calls = supervisor(), []
        sup.game_admission = lambda **kw: calls.append(kw) or {'build_id': 'bld_game', 'status': 'queued'}
        for step in ({'message': GAME}, {'message': 'מגיעים לדגל'}, {'answers': {'game_audience': 'kids'}}):
            t = sup.turn(project_id='p', account_id='a', **step)
        row = sup.briefs.latest('p')
        stale = sup.approve_spec(project_id='p', account_id='a', brief_fingerprint='0' * 64)  # the web button, stale
        self.assertEqual(calls, [])
        self.assertTrue(stale.reply.startswith('הבקשה השתנתה'), stale.reply)
        a = sup.approve_spec(project_id='p', account_id='a', brief_fingerprint=row.fingerprint)
        self.assertEqual(len(calls), 1)
        self.assertEqual(a.interpretation, {'product': 'game', 'game_build_id': 'bld_game',
                                            'game_build_status': 'queued'})
        self.assertIn('אנחנו בונים את המשחק עכשיו', a.reply)
        self.assertEqual(parse_request(calls[0]['prompt']), {
            'kind': 'platformer', 'win': 'מגיעים לדגל', 'audience': 'kids', 'lang': 'he', 'request': GAME})
        self.assertEqual((calls[0]['brief_revision'], calls[0]['brief_fingerprint']), (row.revision, row.fingerprint))
        # a typed "yes" never starts a paid build: it points at the button (the conversation route's own promise)
        typed = sup.turn(project_id='p', account_id='a', message='מאשר')
        self.assertEqual(len(calls), 1)
        self.assertTrue(typed.reply.startswith('כדי להתחיל לבנות, לחצו על "כן, זה נכון"'), typed.reply)
        self.assertEqual([x['type'] for x in typed.actions], ['approve_spec'])

    def test_an_approval_while_the_game_builds_follows_that_build(self):
        sup = supervisor()
        sup.game_admission = lambda **kw: {'build_id': 'bld_running', 'status': 'running', 'already_active': True}
        for step in ({'message': GAME}, {'message': 'מגיעים לדגל'}, {'answers': {'game_audience': 'kids'}}):
            sup.turn(project_id='p', account_id='a', **step)
        a = sup.approve_game(project_id='p', account_id='a', brief_fingerprint=sup.briefs.latest('p').fingerprint)
        self.assertEqual(a.interpretation['game_build_id'], 'bld_running')
        self.assertIn('כבר נבנה עכשיו', a.reply)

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
        with use_probe(passing_probe(calls)):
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
        with use_probe(failing_probe('no_touch_controls')):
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
        with use_probe(passing_probe(calls)):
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
        with use_probe(passing_probe()):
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


# ---------------------------------------------------------------- the admission, end to end (the coordinator, 2026-11-26)
ENV = {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_EXTERNAL_BUDGET_USD': '0.20',
       'OMNI_EXTERNAL_CALLS_PER_BUILD': '3', 'OMNI_BUILD_INFRA_ESTIMATED_USD': '0', 'OMNI_BUILD_INFRA_MAX_USD': '0',
       'OMNI_BUILD_RETRY_RESERVE_USD': '0.05', 'OMNI_MIN_BUILD_VARIABLE_MARGIN': '0.60'}


class Backend:
    """The admission's SQL boundary, recorded: the pool's transaction, the subscription store and the build
    repository are doubles; everything above them is investor_app's own code."""

    def __init__(self, *, allowed=True, active=None, accounts=None):
        from omni_prod.pricing import PLAN_CATALOG, PlanCode
        self.accounts = accounts or {'tok_owner': ('usr_owner', 'tenant_owner', 'prj_owner')}
        self.reserve = mock.MagicMock(return_value=SimpleNamespace(allowed=allowed, reason='paid-provider budget exhausted',
                                                                   credits=45))
        self.v28 = mock.MagicMock()
        self.v28.subscriptions.plan_for.return_value = PLAN_CATALOG[PlanCode.BASIC]
        self.v28.subscriptions.reserve = self.reserve
        self.v28._project_brand_visible, self.v28._project_white_label = {}, {}

        def resolve(token, project_id):
            account, key, project = self.accounts.get(token, (None, None, None))
            if project != project_id:
                raise PermissionError('project not found for this account')
            return SimpleNamespace(id=account), key
        self.v28.resolve_project_key.side_effect = lambda token, project_id: resolve(token, project_id)
        self.jobs = mock.MagicMock()
        self.jobs.claim_game_build.return_value = active
        self.jobs.claim_build_request_idempotency.return_value = (True, None)
        cursor = mock.MagicMock()
        cursor.__enter__ = lambda s: s
        cursor.__exit__ = lambda *a: False
        conn = mock.MagicMock()
        conn.__enter__ = lambda s: s
        conn.__exit__ = lambda *a: False
        conn.cursor.return_value = cursor
        conn.transaction.return_value = mock.MagicMock(__enter__=lambda s: s, __exit__=lambda *a: False)
        self.pool = mock.MagicMock()
        self.pool.connection.return_value = conn
        self.enqueue = mock.MagicMock()

    def patches(self):
        from omni_prod import investor_app
        return [mock.patch.dict('os.environ', ENV, clear=False),
                mock.patch.object(investor_app, '_v28', self.v28),
                mock.patch.object(investor_app, '_v28_pool', self.pool),
                mock.patch.object(investor_app, 'PostgresBuildRepository', return_value=self.jobs),
                mock.patch.object(investor_app, 'enqueue_build', self.enqueue),
                mock.patch.object(investor_app, '_internal_qa_funding', return_value=(None, False)),
                mock.patch.object(investor_app, '_founder', return_value=False),
                mock.patch.object(investor_app, '_preview_without_build_queue', return_value=False)]

    def __enter__(self):
        import contextlib
        self._stack = contextlib.ExitStack()
        for p in self.patches():
            self._stack.enter_context(p)
        return self

    def __exit__(self, *exc):
        return self._stack.__exit__(*exc)


def admit(backend, brief=None, *, key='tenant_owner', project='prj_owner', account='usr_owner'):
    from omni_prod import investor_app
    from omni_prod.game_builder import request_text
    with backend:
        return investor_app._admit_game_build(key=key, project_id=project, account_id=account,
                                              prompt=request_text(brief or game_brief()), brief_revision=3,
                                              brief_fingerprint='f' * 64)


class TheAdmission(unittest.TestCase):
    """An approved game is admitted the way POST .../builds admits a site: one reservation by the account's own
    class, the same build request, job and outbox rows, the same queue and the same worker job."""

    def test_a_game_is_reserved_by_the_accounts_class_and_queued_once(self):
        from omni_prod import investor_app
        from omni_prod.game_builder import is_game_request, parse_request
        from omni_prod.pricing import PLAN_CATALOG, PlanCode, m5_build_terms
        b = Backend()
        out = admit(b)
        self.assertEqual((out['status'], out['dispatch']), ('queued', 'enqueued'))
        plan = PLAN_CATALOG[PlanCode.BASIC]
        cost_class, credits = m5_build_terms(plan.code)                  # the class a site of this account gets
        with mock.patch.dict('os.environ', ENV, clear=False):
            site_quote = investor_app._m5_build_economics_quote(plan, credits=credits, cost_inputs=None,
                                                                cost_class=cost_class, founder=False)
        reserve = b.reserve.call_args.kwargs
        self.assertEqual((reserve['user_id'], reserve['project_id'], reserve['cost_class'], reserve['credits']),
                         ('usr_owner', 'tenant_owner', cost_class.value, credits))
        self.assertEqual(reserve['estimated_provider_cost_usd'], site_quote.total_authorized_variable_usd)
        req = b.jobs.create_request.call_args.kwargs
        self.assertTrue(is_game_request(req['prompt']))
        self.assertEqual(parse_request(req['prompt'])['kind'], 'platformer')
        self.assertEqual((req['build_id'], req['user_id'], req['internal_project_id'], req['public_project_id'],
                          req['build_contract_id']), (reserve['build_id'], 'usr_owner', 'tenant_owner', 'prj_owner', None))
        job = b.jobs.create_with_cursor.call_args.kwargs
        ev = job['evidence_json']
        self.assertEqual((ev['builder'], ev['build_contract']['binding']), ('canvas_game_v1', 'GAME_BRIEF'))
        self.assertEqual(ev['economics_quote']['approval'], {'kind': 'game_brief', 'brief_revision': 3,
                                                             'brief_fingerprint': 'f' * 64})
        self.assertEqual(ev['economics_quote']['components']['cost_class'], cost_class.value)
        self.assertEqual(job['estimated_provider_cost_usd'], site_quote.total_authorized_variable_usd)
        b.jobs.create_outbox.assert_called_once_with(mock.ANY, build_id=reserve['build_id'])
        b.enqueue.assert_called_once()
        self.assertEqual(b.enqueue.call_args.args[1:], ('omni_prod.worker_tasks.execute_live_build_job', reserve['build_id']))
        b.jobs.mark_outbox_enqueued.assert_called_once_with(reserve['build_id'])

    def test_no_credits_left_reserves_nothing_and_queues_nothing(self):
        from omni_prod.game_builder import AdmissionRefused
        b = Backend(allowed=False)
        with self.assertRaises(AdmissionRefused) as e:
            admit(b)
        self.assertEqual(e.exception.code, 'build_allowance_exhausted')
        b.jobs.create_request.assert_not_called()
        b.jobs.create_outbox.assert_not_called()
        b.enqueue.assert_not_called()

    def test_a_running_build_of_the_project_is_followed_not_doubled(self):
        b = Backend(active=('bld_old', 'running'))
        out = admit(b)
        self.assertEqual((out['build_id'], out['already_active']), ('bld_old', True))
        b.reserve.assert_not_called()
        b.enqueue.assert_not_called()

    def test_a_preview_without_a_queue_closes_the_build_and_returns_the_credits(self):
        from omni_prod import investor_app
        b = Backend()
        with mock.patch.object(investor_app, '_close_preview_build') as close:
            with b:
                with mock.patch.object(investor_app, '_preview_without_build_queue', return_value=True):
                    from omni_prod.game_builder import request_text
                    out = investor_app._admit_game_build(key='tenant_owner', project_id='prj_owner',
                                                         account_id='usr_owner', prompt=request_text(game_brief()),
                                                         brief_revision=3, brief_fingerprint='f' * 64)
        self.assertEqual(out['dispatch'], 'preview_no_build_queue')
        close.assert_called_once()
        b.enqueue.assert_not_called()

    def test_only_a_game_request_is_admitted_here(self):
        from omni_prod import investor_app
        with self.assertRaises(ValueError):
            investor_app._admit_game_build(key='k', project_id='p', account_id='a', prompt='Build a todo app',
                                           brief_revision=1, brief_fingerprint='f' * 64)


class RowBriefs:
    """In-process stand-in for PostgresBriefRepository that returns its own BriefRow (the HTTP views read to_dict)."""

    def __init__(self):
        self.rows = {}

    def latest(self, project_id):
        return (self.rows.get(project_id) or [None])[-1]

    def save(self, *, project_id, account_id, brief, expected_revision, request_key=None):
        from omni_prod import discovery as d
        from omni_prod.brief_repository import BriefRow, StaleBrief
        current = self.latest(project_id)
        if (current.revision if current else 0) != expected_revision:
            raise StaleBrief('stale')
        b = d.Brief.from_dict(json.loads(json.dumps(brief.to_dict())))
        row = BriefRow(f'brf_{project_id}_{expected_revision + 1}', project_id, expected_revision + 1, b, d.complete(b),
                       b.fingerprint())
        self.rows.setdefault(project_id, []).append(row)
        return row


class TheTwoAccounts(unittest.TestCase):
    """The approval button's own route (POST .../spec-approval) on the production supervisor: the owner's approval
    builds the owner's game on the owner's credits; another account's token is refused before anything is reserved;
    and each account's game is reserved and requested under its own account and project."""

    def setUp(self):
        from omni_prod import investor_app
        self.app = investor_app
        self.briefs, self.store = RowBriefs(), MemoryConversationStore()
        self.backend = Backend(accounts={'tok_owner': ('usr_owner', 'tenant_owner', 'prj_owner'),
                                         'tok_other': ('usr_other', 'tenant_other', 'prj_other')})

    def chat(self, token, project, **kw):
        with self.backend, mock.patch.object(self.app, '_v28_bearer', return_value=token), \
                mock.patch.object(self.app, '_brief_repo', return_value=self.briefs), \
                mock.patch.object(self.app, '_conversation_store', return_value=self.store), \
                mock.patch.object(self.app, '_project_context', return_value=lambda p: {}):
            return self.app.v28_conversation_turn(project, self.app.V28ConversationMessage(**kw),
                                                  SimpleNamespace(query_params={}))

    def approve(self, token, project, fingerprint):
        with self.backend, mock.patch.object(self.app, '_v28_bearer', return_value=token), \
                mock.patch.object(self.app, '_brief_repo', return_value=self.briefs), \
                mock.patch.object(self.app, '_conversation_store', return_value=self.store), \
                mock.patch.object(self.app, '_project_context', return_value=lambda p: {}):
            return self.app.v28_spec_approval(project, self.app.V28SpecApproval(brief_fingerprint=fingerprint),
                                              SimpleNamespace(query_params={}))

    def a_game(self, token, project):
        self.chat(token, project, message=GAME)
        self.chat(token, project, message='מגיעים לדגל')
        view = self.chat(token, project, answers={'game_audience': 'kids'})
        [act] = view['turn']['actions']
        self.assertEqual(act['type'], 'approve_spec')
        return act['brief_fingerprint']

    def test_the_owner_builds_and_another_account_cannot(self):
        fp = self.a_game('tok_owner', 'prj_owner')
        with self.assertRaises(self.app.HTTPException) as e:
            self.approve('tok_other', 'prj_owner', fp)              # not their project
        self.assertEqual(e.exception.status_code, 403)
        self.backend.reserve.assert_not_called()
        view = self.approve('tok_owner', 'prj_owner', fp)
        it = view['turn']['interpretation']
        self.assertEqual(it['game_build_status'], 'queued')
        reserve = self.backend.reserve.call_args.kwargs
        self.assertEqual((reserve['user_id'], reserve['project_id'], reserve['build_id']),
                         ('usr_owner', 'tenant_owner', it['game_build_id']))
        self.backend.enqueue.assert_called_once()

    def test_each_account_builds_its_own_game_on_its_own_credits(self):
        fp_owner, fp_other = self.a_game('tok_owner', 'prj_owner'), self.a_game('tok_other', 'prj_other')
        first = self.approve('tok_owner', 'prj_owner', fp_owner)['turn']['interpretation']['game_build_id']
        second = self.approve('tok_other', 'prj_other', fp_other)['turn']['interpretation']['game_build_id']
        self.assertNotEqual(first, second)
        reserved = [(c.kwargs['user_id'], c.kwargs['project_id'], c.kwargs['build_id'])
                    for c in self.backend.reserve.call_args_list]
        requested = [(c.kwargs['user_id'], c.kwargs['internal_project_id'], c.kwargs['public_project_id'])
                     for c in self.backend.jobs.create_request.call_args_list]
        self.assertEqual(reserved, [('usr_owner', 'tenant_owner', first), ('usr_other', 'tenant_other', second)])
        self.assertEqual(requested, [('usr_owner', 'tenant_owner', 'prj_owner'), ('usr_other', 'tenant_other', 'prj_other')])


class TheSitesRoutesNeverTakeAGame(unittest.TestCase):
    """A game brief never becomes a web build contract or a web build: the plan route and the approval route refuse
    it (409) before any contract is compiled; the approval route is the only way to a paid site build."""

    def game_row(self):
        briefs = MemoryBriefs()
        return briefs.save(project_id='p', account_id='a', brief=game_brief(), expected_revision=0)

    def test_the_approval_route_refuses_a_game_brief_before_any_contract(self):
        from omni_prod import investor_app
        row = self.game_row()
        with mock.patch.object(investor_app, '_discovery_account', return_value=SimpleNamespace(id='a')), \
                mock.patch.object(investor_app, '_brief_prompt', return_value=('x', row)), \
                mock.patch.object(investor_app, '_bind_execution_plan') as bind, \
                mock.patch.object(investor_app, 'PostgresBuildContractRepository') as contracts:
            with self.assertRaises(investor_app.HTTPException) as e:
                investor_app.v28_build_approval('p', investor_app.V28ApprovalRequest(build_contract_id='bc_1',
                                                                                    brief_revision=1),
                                                SimpleNamespace(query_params={}))
        self.assertEqual((e.exception.status_code, e.exception.detail['error']),
                         (409, 'game_brief_approved_in_conversation'))
        bind.assert_not_called()
        contracts.assert_not_called()

    def test_the_plan_route_refuses_a_game_brief_before_any_contract(self):
        from omni_prod import investor_app
        row = self.game_row()
        with mock.patch.object(investor_app, '_require_durable_backend'), \
                mock.patch.object(investor_app, '_v28_bearer', return_value='tok'), \
                mock.patch.object(investor_app, '_v28') as v28, \
                mock.patch.object(investor_app, '_brief_prompt', return_value=('x', row)), \
                mock.patch.object(investor_app, '_plan_admission') as plan:
            v28.resolve_project_key.return_value = (SimpleNamespace(id='a'), 'k')
            with self.assertRaises(investor_app.HTTPException) as e:
                investor_app.v28_build_contract_preview('p', investor_app.V28PlanRequest(prompt='a game', brief_revision=1),
                                                        SimpleNamespace(query_params={'lang': 'he'}))
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn('כן, זה נכון', e.exception.detail['message'])
        plan.assert_not_called()

    def test_a_site_brief_still_passes(self):
        from omni_prod import discovery as d
        from omni_prod import investor_app
        row = MemoryBriefs().save(project_id='p', account_id='a', brief=d.start('אתר לאטליז'), expected_revision=0)
        investor_app._refuse_a_game_brief(row, SimpleNamespace(query_params={'lang': 'he'}))     # no exception


class TheBilling(unittest.TestCase):
    """The worker settles a READY game and releases a FAILED one exactly as it does a site (the same
    resolve_m5_billing on the same economics quote)."""

    def billing(self, prompt, *, ok):
        from omni_prod.models import BuildStatus
        if prompt == 'site':
            from tests.test_m3_preview_logic import BuildHarness
            h = BuildHarness(verified=ok)
        else:
            h = harness(prompt=prompt)
            h.gateway.complete_json = ScriptedModel(SAMPLES['platformer']).complete_json
        with use_probe(passing_probe() if ok else failing_probe('slow')):
            outcome = h.run()
        self.assertEqual(outcome, 'ready' if ok else 'failed')
        self.assertEqual(h.final['target'], BuildStatus.READY if ok else BuildStatus.FAILED)
        calls = [c for c in h.subs.mock_calls if not c[0].startswith('plan_for')]
        return [(name, kw.get('build_id')) for name, _, kw in calls], h.final['evidence_json']['billing']

    def test_ready_settles_and_failed_releases_as_for_a_site(self):
        from omni_prod.game_builder import request_text
        game = request_text(game_brief())
        for ok in (True, False):
            with self.subTest(ready=ok):
                site_calls, site_billing = self.billing('site', ok=ok)
                game_calls, game_billing = self.billing(game, ok=ok)
                self.assertEqual(game_calls, site_calls)
                self.assertEqual(game_billing, site_billing)
                self.assertIn('settle' if ok else 'release', ' '.join(name for name, _ in game_calls))


class TheSandboxProbe(unittest.TestCase):
    """Production plays the game in the existing browser sandbox (infra/browser-sandbox through the sandbox runner,
    profile 'browser'); the snapshot passes the runner's own request policy; a run that cannot give a verdict is
    never a pass."""

    def test_the_snapshot_passes_the_sandbox_request_policy(self):
        from omni_prod.game_builder import sandbox_repository
        from omni_prod.game_kit import build_html
        from omni_prod.sandbox_request_policy import validate_command, validate_snapshot
        staged, argv = sandbox_repository(build_html(SAMPLES['platformer']), SAMPLES['platformer'])
        validate_snapshot(staged)
        validate_command(argv, build_id='bld_1-game', profile='browser', repository=staged)
        self.assertEqual(argv, ('python', '.omni/_sandbox/game_probe.py'))
        self.assertEqual(staged['.omni/_sandbox/omni_game_probe.py'],
                         (ROOT / 'omni_prod/game_kit/probe.py').read_text(encoding='utf-8'))

    def test_production_uses_the_sandbox_runner_every_site_build_uses(self):
        from omni_prod import game_builder
        seen = []

        def fake_run(self, repository, argv, build_id, profile='default'):
            seen.append((build_id, profile, tuple(argv)))
            return {'returncode': 0, 'stderr': '',
                    'stdout': 'GAME-PROBE ' + json.dumps({'ok': True, 'findings': [], 'measures': {}})}
        env = {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox-runner:8010', 'OMNI_SANDBOX_SHARED_SECRET': 's' * 40}
        with mock.patch('omni_prod.remote_sandbox.RemoteSandboxRepositoryExecutor._run', fake_run):
            probe = game_builder.worker_probe('bld_1', env)
            report = probe('<html></html>', SAMPLES['platformer'])
        self.assertTrue(report['ok'])
        self.assertEqual(seen, [('bld_1-game', 'browser', ('python', '.omni/_sandbox/game_probe.py'))])
        # no runner configured fails closed: never a browser in the worker's own process (review should-fix 5)
        with self.assertRaises(game_builder.ProbeNotRun):
            game_builder.worker_probe('bld_1', {})('<html></html>', SAMPLES['platformer'])

    def no_verdict_build(self, run):
        from omni_prod import worker_tasks
        h = harness()
        h.gateway.complete_json = ScriptedModel(SAMPLES['platformer']).complete_json
        env = {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox-runner:8010', 'OMNI_SANDBOX_SHARED_SECRET': 's' * 40}
        with mock.patch.dict('os.environ', env, clear=False), \
                mock.patch('omni_prod.remote_sandbox.RemoteSandboxRepositoryExecutor._run', run):
            outcome = worker_tasks._run_live_build_job(
                'bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace, components_factory=h.factory,
                quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security)
        return h, outcome

    def test_a_sandbox_run_with_no_verdict_is_never_a_pass(self):
        for name, run in (
                ('crashed', lambda self, r, a, b, profile='default': {'returncode': 1, 'stdout': '', 'stderr': 'boom'}),
                ('garbled', lambda self, r, a, b, profile='default': {'returncode': 0, 'stdout': 'GAME-PROBE {', 'stderr': ''}),
                ('unreachable', mock.MagicMock(side_effect=OSError('connection refused')))):
            with self.subTest(name):
                h, outcome = self.no_verdict_build(run)
                self.assertEqual(outcome, 'failed')
                self.assertEqual(h.final['error_code'], 'game_probe_not_run')
                h.workspace.commit.assert_not_called()
                self.assertEqual(h.final['evidence_json']['gates']['verification']['failures'][0]['acceptance_id'],
                                 'game-probe-not-run')

    def test_a_misconfigured_sandbox_is_never_a_pass(self):
        from omni_prod.game_builder import ProbeNotRun, worker_probe
        probe = worker_probe('bld_1', {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox-runner:8010',
                                       'OMNI_SANDBOX_SHARED_SECRET': 'short'})
        with self.assertRaises(ProbeNotRun):
            probe('<html></html>', SAMPLES['platformer'])


class TheRetry(unittest.TestCase):
    """A failed game's "try again" approves the same game brief again (a new build through the game's admission),
    never the site's plan screen."""

    def test_a_failed_game_carries_its_brief_for_try_again(self):
        h = harness()
        h.jobs.request['economics_quote'] = {**h.jobs.request['economics_quote'],
                                             'approval': {'kind': 'game_brief', 'brief_revision': 3,
                                                          'brief_fingerprint': 'f' * 64}}
        h.gateway.complete_json = ScriptedModel(SAMPLES['platformer']).complete_json
        with use_probe(failing_probe('blank_canvas')):
            outcome, said = run_and_announce(h)
        self.assertEqual(outcome, 'failed')
        [m] = said
        self.assertEqual(m['interpretation']['actions'], [{'type': 'retry_build', 'build_id': 'bld_1',
                                                           'brief_fingerprint': 'f' * 64}])

    def test_a_failed_site_keeps_its_plan_screen_retry(self):
        from tests.test_build_failed_announced import run as run_site
        from tests.test_m3_preview_logic import BuildHarness
        _, _, msgs = run_site(BuildHarness(verified=False))
        self.assertEqual(msgs[0]['interpretation']['actions'], [{'type': 'retry_build', 'build_id': 'bld_1'}])

    def test_the_screen_sends_a_games_retry_to_the_approval_route(self):
        """app.js actionButtons: retry_build with brief_fingerprint re-approves through specApprovalPath, and the
        approve button follows the build the server started (followGameBuild)."""
        src = (ROOT / 'omni_prod/assets/app.js').read_text(encoding='utf-8')
        line = next(l for l in src.splitlines() if "if (a.type === 'retry_build')" in l)
        self.assertIn('if (a.brief_fingerprint) { if (await sendChat({ brief_fingerprint: a.brief_fingerprint }, '
                      "t('actRetryBuild'), specApprovalPath)) followGameBuild(); return; }", line)
        self.assertIn("t('actApproveSpec'), specApprovalPath)) followGameBuild(); } }, t('actApproveSpec'));", src)
        self.assertIn('if (!it || !it.game_build_id) return;\n  S.build = null; restoreBuild();', src)


class ThePreview(unittest.TestCase):
    """A READY game version opens in the existing preview path: its contract parses, the container command serves the
    materialized files from /workspace, and the real launch task brings it to RUNNING with GET / answering the game."""

    def repository(self):
        from omni_prod import game_builder
        from omni_prod.game_builder import request_text
        return game_builder.build(request_text(game_brief()), gateway=ScriptedModel(SAMPLES['platformer']),
                                  probe=passing_probe()).repository

    def test_the_contract_and_the_container_command(self):
        from omni_prod import preview_runtime as P
        repo = self.repository()
        contract = P.parse_preview_contract(repo)
        self.assertEqual((contract.runtime, contract.start, contract.port, contract.health_path),
                         ('python:3.11-slim', ('python', '-m', 'http.server', '8000'), 8000, '/'))
        self.assertIsNone(P.parse_web_saas_acceptance_plan(repo))
        argv = P.build_run_argv(preview_id='prv_1', contract=contract, workdir='/tmp/omni-preview-prv_1-x')
        self.assertEqual(argv[-5:], ['python:3.11-slim', 'python', '-m', 'http.server', '8000'])
        self.assertIn('type=bind,src=/tmp/omni-preview-prv_1-x,dst=/workspace,readonly', argv)
        self.assertEqual(argv[argv.index('--workdir') + 1], '/workspace')

    def test_the_real_launch_task_serves_the_game(self):
        """worker_tasks._run_preview_launch with the real health probe; the provider runs the contract's own start
        command in the materialized directory (the container's /workspace) instead of Docker."""
        import socket
        import subprocess
        import sys
        import tempfile
        import urllib.request
        from omni_prod import preview_runtime as P
        from omni_prod import worker_tasks
        repo = self.repository()

        class LocalProvider:
            persistent_data = False

            def start(self, *, preview_id, project_id, version_id, repository=None, persistent=True):
                contract = P.parse_preview_contract(repo)
                root = Path(tempfile.mkdtemp(prefix=P.PREVIEW_WORKDIR_PREFIX))
                P._materialize_repository(root, repo)
                with socket.socket() as s:
                    s.bind(('127.0.0.1', 0))
                    port = s.getsockname()[1]
                argv = [sys.executable if a == 'python' else a for a in contract.start]
                argv[argv.index(str(contract.port))] = str(port)              # Docker maps 8000 to a host port
                self.proc = subprocess.Popen(argv + ['--bind', '127.0.0.1'], cwd=root, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                return P.StartedPreview(container_id='local', host_port=port, workdir=str(root), contract=contract)

            def is_running(self, container_id):
                return self.proc.poll() is None, self.proc.returncode

            def stop(self, container_id):
                self.proc.terminate()
                self.proc.wait(timeout=10)

            def logs(self, container_id, tail=50):
                return ''

            def remove_workdir(self, path):
                return True

        repo_rows = mock.MagicMock()
        repo_rows.record_runtime.return_value = True
        repo_rows.mark_running.return_value = True
        provider = LocalProvider()
        try:
            status = worker_tasks._run_preview_launch(
                'prv_1', 'tenant', 'ver_1', repo=repo_rows, provider=provider, runtime_host='local',
                url_template='https://{preview_id}.preview.example', probe_host='127.0.0.1', probe_timeout=20)
            self.assertEqual(status, 'RUNNING')
            port = repo_rows.record_runtime.call_args.kwargs['host_port']
            body = urllib.request.urlopen(f'http://127.0.0.1:{port}/?omni_preview_token=x', timeout=5).read().decode()
            self.assertEqual(body, repo['index.html'])
            self.assertIn('<canvas id="game"', body)
        finally:
            provider.stop('local')


# ---------------------------------------------------------------- the review of 1585fd1 (blocker 1, should-fix 2-5, nits)
class ScriptedSQL:
    """A cursor that records each statement (whitespace folded) and answers fetchone from a list."""

    def __init__(self, rows=()):
        self.rows, self.calls, self.rowcount = list(rows), [], 1

    def execute(self, sql, params=None):
        self.calls.append((' '.join(sql.split()), params))

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None


class TheOneBuildPerGame(unittest.TestCase):
    """Blocker 1: two approvals at once give one reservation and one build -- the claims are taken inside the
    reservation transaction, before reserve(), with the same advisory lock the site takes."""

    def test_the_game_claim_takes_the_sites_advisory_lock_first(self):
        from omni_prod.job_repository import PostgresBuildRepository
        repo = PostgresBuildRepository.__new__(PostgresBuildRepository)
        site, game = ScriptedSQL(), ScriptedSQL()
        repo.claim_contract_build(site, internal_project_id='tenant', build_contract_id='bc_1')
        self.assertIsNone(repo.claim_game_build(game, internal_project_id='tenant', brief_fingerprint='f' * 64))
        self.assertEqual(game.calls[0][0], site.calls[0][0])           # SELECT pg_advisory_xact_lock(hashtextextended(%s, 148))
        self.assertEqual(game.calls[0][1], ('build-approval:tenant:game',))
        query, params = game.calls[1]
        self.assertIn("bj.status IN ('queued', 'running')", query)
        self.assertIn("bj.status = 'ready' AND bj.evidence_json->'economics_quote'->'approval'->>'brief_fingerprint' = %s",
                      query)
        self.assertEqual(params, ('tenant', 'f' * 64))
        ready = ScriptedSQL(rows=[('bld_done', 'ready')])
        self.assertEqual(repo.claim_game_build(ready, internal_project_id='tenant', brief_fingerprint='f' * 64),
                         ('bld_done', 'ready'))

    def test_the_claims_come_before_the_reservation_in_the_same_transaction(self):
        b = Backend()
        order = []
        b.jobs.claim_build_request_idempotency.side_effect = lambda cur, **kw: order.append(('idempotency', cur)) or (True, None)
        b.jobs.claim_game_build.side_effect = lambda cur, **kw: order.append(('game lock', cur)) or None
        b.reserve.side_effect = lambda cur, **kw: order.append(('reserve', cur)) or SimpleNamespace(allowed=True, reason='', credits=45)
        from omni_prod import investor_app
        from omni_prod.game_builder import request_text
        with b:
            investor_app._admit_game_build(key='tenant_owner', project_id='prj_owner', account_id='usr_owner',
                                           prompt=request_text(game_brief()), brief_revision=3,
                                           brief_fingerprint='f' * 64, request_key='approve-key-1')
        self.assertEqual([name for name, _ in order], ['idempotency', 'game lock', 'reserve'])
        cursor = b.pool.connection.return_value.cursor.return_value
        self.assertTrue(all(cur is cursor for _, cur in order))       # one transaction's cursor

    def test_two_approvals_that_both_saw_no_build_reserve_once_and_build_once(self):
        """Both requests passed every read made before the transaction; the lock serializes the claims, and the second
        sees the build the first committed."""
        b = Backend()
        committed = {}
        b.jobs.claim_game_build.side_effect = lambda cur, **kw: (committed['build'], 'queued') if committed else None
        b.jobs.create_outbox.side_effect = lambda cur, build_id: committed.setdefault('build', build_id)
        first, second = admit(b), admit(b)
        self.assertEqual(b.reserve.call_count, 1)
        self.assertEqual(b.jobs.create_request.call_count, 1)
        self.assertEqual(b.enqueue.call_count, 1)
        self.assertEqual((second['build_id'], second['already_active']), (first['build_id'], True))

    def test_a_retried_click_replays_its_build(self):
        b = Backend()
        b.jobs.claim_build_request_idempotency.return_value = (False, ('bld_first', 'running'))
        from omni_prod import investor_app
        from omni_prod.game_builder import request_text
        with b:
            out = investor_app._admit_game_build(key='tenant_owner', project_id='prj_owner', account_id='usr_owner',
                                                 prompt=request_text(game_brief()), brief_revision=3,
                                                 brief_fingerprint='f' * 64, request_key='approve-key-1')
        self.assertEqual((out['build_id'], out['duplicate']), ('bld_first', True))
        b.reserve.assert_not_called()
        b.jobs.claim_game_build.assert_not_called()


class TheBuiltGame(unittest.TestCase):
    """Should-fix 2: a game brief whose build is READY is not built, and charged, again; the conversation offers a
    change instead of the approval."""

    def test_the_admission_does_not_rebuild_a_ready_brief(self):
        b = Backend(active=('bld_done', 'ready'))
        out = admit(b)
        self.assertEqual((out['build_id'], out['already_built'], out['already_active']), ('bld_done', True, False))
        b.reserve.assert_not_called()
        b.enqueue.assert_not_called()

    def game(self, sup):
        for step in ({'message': GAME}, {'message': 'מגיעים לדגל'}, {'answers': {'game_audience': 'kids'}}):
            sup.turn(project_id='p', account_id='a', **step)
        return sup.briefs.latest('p')

    def test_an_approval_of_a_built_brief_offers_a_change(self):
        sup = supervisor()
        sup.game_admission = lambda **kw: {'build_id': 'bld_done', 'status': 'ready', 'duplicate': True,
                                           'already_active': False, 'already_built': True}
        row = self.game(sup)
        a = sup.approve_game(project_id='p', account_id='a', brief_fingerprint=row.fingerprint)
        self.assertEqual(a.actions, [])
        self.assertIn('כבר נבנה', a.reply)
        self.assertIn('כדי לשנות אותו', a.reply)
        self.assertFalse(a.interpretation.get('game_build_id'))

    def test_after_a_ready_build_a_message_offers_a_change_not_the_button(self):
        ctx = {}
        sup = ConversationSupervisor(briefs=MemoryBriefs(), store=MemoryConversationStore(), context=lambda p: ctx)
        sup.game_admission = lambda **kw: {'build_id': 'bld_1', 'status': 'queued'}
        row = self.game(sup)
        sup.approve_game(project_id='p', account_id='a', brief_fingerprint=row.fingerprint)
        ctx['latest_build'] = {'build_id': 'bld_1', 'status': 'ready'}
        t = sup.turn(project_id='p', account_id='a', message='מאשר')
        self.assertEqual(t.actions, [])
        self.assertIn('כבר נבנה', t.reply)
        changed = sup.turn(project_id='p', account_id='a', message='בעצם למבוגרים')     # a change: a new brief
        self.assertEqual([x['type'] for x in changed.actions], ['approve_spec'])


class TheGameJobSafety(unittest.TestCase):
    """Should-fix 3 and 4: the game job's write-ahead ledger, stop button and release on the exception path."""

    def job(self, h, attempt_pool=None):
        from omni_prod import worker_tasks
        return worker_tasks._run_live_build_job(
            'bld_1', jobs=h.jobs, platform=h.platform, workspace=h.workspace, components_factory=h.factory,
            quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security, attempt_pool=attempt_pool)

    def test_a_recorded_attempt_survives_a_crash_before_finally(self):
        from omni_prod.models import BuildStatus

        class Killed(BaseException):
            """The worker process dies: no except branch and no finally of the job runs."""
        h = harness()
        h.jobs.get_status = lambda build_id: BuildStatus.RUNNING
        h.gateway.recorder = SimpleNamespace(records=[{'attempt_id': 'att_1', 'task_type': 'codegen'}])
        h.gateway.on_attempt_start = None
        model = ScriptedModel(SAMPLES['platformer'])

        def complete_json(**kw):
            h.gateway.on_attempt_start()            # RoutedModelGateway: before the provider is called
            return model.complete_json(**kw)
        h.gateway.complete_json = complete_json
        persisted = []

        def killed(html, defn):
            raise Killed()
        with mock.patch('omni_prod.attempt_ledger.persist_attempts',
                        lambda pool, records, **kw: persisted.append((list(records), kw))), \
                mock.patch('omni_prod.worker_tasks.prior_worker_metered_cost', return_value={'calls': 2}), \
                use_probe(killed):
            with self.assertRaises(Killed):
                self.job(h, attempt_pool=mock.MagicMock())
        self.assertTrue(persisted, 'the attempt was not written before the crash')
        self.assertEqual(persisted[0][0], [{'attempt_id': 'att_1', 'task_type': 'codegen'}])
        self.assertTrue(persisted[0][1]['require_active_reservation'])
        self.assertEqual(h.gateway.prior_metered, {'calls': 2})       # a lost worker's calls are still owed

    def test_the_stop_button_stops_a_game_before_any_model_call(self):
        from omni_prod.models import BuildStatus
        h = harness()
        h.jobs.checkpoint = lambda build_id: True                      # the owner pressed stop
        model = ScriptedModel(SAMPLES['platformer'])
        h.gateway.complete_json = model.complete_json
        with use_probe(passing_probe()):
            outcome = h.run()
        self.assertEqual(outcome, 'cancelled')
        self.assertEqual(model.sent, [])
        self.assertEqual((h.final['target'], h.final['error_code']), (BuildStatus.CANCELLED, 'cancelled_by_user'))
        h.workspace.commit.assert_not_called()

    def test_an_exception_releases_the_credits_exactly_as_for_a_site(self):
        from omni_prod.models import BuildStatus
        from tests.test_m3_preview_logic import BuildHarness
        site = BuildHarness(engine_exc=RuntimeError('the engine died'))
        with self.assertRaises(RuntimeError):
            site.run()
        game = harness()

        def died(**kw):
            raise RuntimeError('the model route died')
        game.gateway.complete_json = died
        with use_probe(passing_probe()), self.assertRaises(RuntimeError):
            game.run()
        for h in (site, game):
            self.assertEqual(h.final['target'], BuildStatus.FAILED)
            self.assertEqual(h.final['evidence_json']['billing'], 'released')
        calls = lambda h: [(c[0], c[2].get('build_id')) for c in h.subs.mock_calls if not c[0].startswith('plan_for')]
        self.assertEqual(calls(game), calls(site))
        self.assertIn(('release', 'bld_1'), calls(game))
        game.subs.settle.assert_not_called()


class TheReviewNits(unittest.TestCase):
    def test_an_incomplete_brief_is_answered_not_ready_never_a_500(self):
        sup, calls = supervisor(), []
        sup.game_admission = lambda **kw: calls.append(kw)
        sup.turn(project_id='p', account_id='a', message='אני רוצה משחק')
        row = sup.briefs.latest('p')
        a = sup.approve_game(project_id='p', account_id='a', brief_fingerprint=row.fingerprint)
        self.assertTrue(a.reply.startswith('לפני שבונים, חסרה עוד תשובה אחת.'), a.reply)
        self.assertEqual(calls, [])
        self.assertEqual([q.id for q in a.questions], ['game_play'])

    def test_a_bare_yes_is_not_the_win_sentence(self):
        sup = supervisor()
        sup.turn(project_id='p', account_id='a', message=GAME)          # the win question is open
        t = sup.turn(project_id='p', account_id='a', message='כן')
        self.assertNotIn('game_win', sup.briefs.latest('p').brief.fields)
        self.assertEqual([q.id for q in t.questions], ['game_win'])
        self.assertTrue(t.reply.startswith('לא הבנתי את התשובה.'), t.reply)

    def test_a_game_request_starts_with_its_marker(self):
        from omni_prod.game_builder import is_game_request, request_text
        self.assertTrue(is_game_request(request_text(game_brief())))
        self.assertFalse(is_game_request('Approved brief.\\n' + request_text(game_brief())))


if __name__ == '__main__':
    unittest.main()
