"""OMNI_GAME_CONTINUE: what the review of 2026-12-28 found, each on the real path of continue_game.py (the model, the picture transport and the browser are the
only doubles): a plan's own journal, a request sent once more only under a new approval, every ending saying what was bought, the owner's time limits, the
comparison with the old game, malformed answers, and accept queueing the build."""
from __future__ import annotations

import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from omni_prod import investor_app, maintenance, queueing, worker_tasks
from omni_prod.build_control import BuildCancelled, BuildControl
from omni_prod.game_free import builder as B
from omni_prod.game_free import continue_game as CG
from omni_prod.game_free import packs as PK
from omni_prod.game_free import packs_probe as PP
from omni_prod.game_free.assemble import STUDIO
from omni_prod.modification_repository import PostgresModificationRepository
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests.test_game_free_continue import (BEAR, FORMAT, EXAMPLE, NEW_GAME, Bought, Model, Stopper, addition, approve, built, change, engine,  # noqa: F401
                                           flags, no_browser, ran, stage_data)
from tests.test_game_free_edit import OK_PROBE, SPEC
from tests.test_game_free_sprites import Transport
from tests.test_modification_failure_words import LANGS, _const, _fn, run_js

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
FOREST = [{'about': 'a night forest', 'moving': None}]


def quiet(page, files=None):
    return OK_PROBE


def mark_of(first):
    return f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]"


def run(repo, followup, model, bought, *, asker='mod_1', control=None):
    e = engine(model, quiet, owner=True, art_plan=bought.plans(model), control=control)
    e.modification_id = asker
    return e.propose(spec=SPEC, repository=repo, followup=followup)


def lines(out):
    return out.to_evidence_dict()['game_addition']['lines']


def plan_in(repo):
    return json.loads(repo[CG.FILE])['plan']


# ---- 1: a new request never gets the picture he rejected ------------------------------------------------------------------------------------------------
def test_a_plan_that_asks_for_other_art_has_its_own_journal_and_the_same_plan_keeps_it(built, flags):
    bought = Bought()
    brown = Model(plan=addition(roles=[BEAR]))
    first, _ = approve(built, brown, bought)          # its candidate is rejected: the version stays `built`
    asked = len(bought.transport.calls)
    white = Model(plan=addition(roles=[{**BEAR, 'look': 'a white polar bear'}]))
    second, _ = approve(built, white, bought)
    assert len(bought.transport.calls) == asked + 1 and 'white polar bear' in bought.transport.prompts()[-1]
    assert CG.addition_id(built, plan_in(first.candidate_repository)) != CG.addition_id(built, plan_in(second.candidate_repository))
    approve(built, brown, bought)          # the plan he had before: what it bought is used, nothing is asked again
    assert len(bought.transport.calls) == asked + 1


# ---- 2: a request with no answer is sent again only under a new approval --------------------------------------------------------------------------------
def test_a_request_that_ended_with_no_answer_is_sent_once_more_only_under_a_new_approval(built, flags):
    bought = Bought(fail_on=(1,))          # the request ends with no answer; the accepted total holds one picture, so the run cannot ask it a second time
    model = Model(plan=addition(roles=[BEAR]))
    first = change(built, 'add a bear', model, bought)
    with pytest.raises(CG.Refused):
        run(first.candidate_repository, mark_of(first), model, bought, asker='mod_build_1')
    assert len(bought.transport.calls) == 1
    with pytest.raises(CG.Refused):          # the same change again (a redelivered job): never sent twice
        run(first.candidate_repository, mark_of(first), model, bought, asker='mod_build_1')
    assert len(bought.transport.calls) == 1
    again = change(built, 'add a bear', model, bought)
    said = ' '.join(lines(again))
    assert '1 picture requests of an earlier attempt ended without an answer' in said and 'charged twice' in said
    done = run(again.candidate_repository, mark_of(again), model, bought, asker='mod_build_2')
    assert done.status == 'ready_for_review' and len(bought.transport.calls) == 2, done.to_evidence_dict()


def test_what_an_earlier_attempt_spent_comes_on_top_of_the_accepted_total(built, flags, monkeypatch):
    no_browser(monkeypatch)
    plan = addition(backgrounds=[{'about': 'forest a', 'moving': None}, {'about': 'forest b', 'moving': None}])
    bought = Bought(fail_on=(2, 3))          # one picture is bought, the other ends with no answer twice
    model = Model(plan=plan)
    first = change(built, 'two places', model, bought)
    with pytest.raises(CG.Refused):
        run(first.candidate_repository, mark_of(first), model, bought, asker='mod_a')
    again = change(built, 'two places', model, bought)
    assert Decimal(plan_in(again.candidate_repository)['spent_before']) > 0
    done = run(again.candidate_repository, mark_of(again), model, bought, asker='mod_b')
    assert done.status == 'ready_for_review' and len(bought.transport.calls) == 4, done.to_evidence_dict()


# ---- 3: every ending says what was bought ---------------------------------------------------------------------------------------------------------------
def test_a_stop_after_a_purchase_says_what_was_bought_and_what_it_cost(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    model = Model(plan=addition(backgrounds=[{'about': f'forest {i}', 'moving': None} for i in range(3)]))
    first = change(built, 'three places', model, bought)
    with pytest.raises(BuildCancelled) as stopped:
        run(first.candidate_repository, mark_of(first), model, bought, control=Stopper(at=4))
    got = stopped.value.addition_receipt
    assert got['items'] and Decimal(got['usd']) > 0 and got['usd'] in got['text'] and got['items'][0] in got['text']
    assert worker_tasks._addition_evidence(stopped.value) == {'game_addition': {'receipt': got, 'lines': [got['text']]}}
    assert worker_tasks._addition_evidence(RuntimeError('x')) == {}


def test_a_failure_after_the_pictures_says_no_raw_words_and_lists_the_pictures(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    model = Model(plan=addition(stages=3, backgrounds=FOREST), fail_stages_after=0)
    with pytest.raises(CG.Refused) as said:
        approve(built, model, bought)
    assert 'busy' not in str(said.value) and 'RuntimeError' not in str(said.value)
    assert said.value.addition_receipt['items'] == ['stage-6'], said.value.addition_receipt


def test_a_candidate_lists_what_was_bought_too(built, flags, monkeypatch):
    no_browser(monkeypatch)
    _, out = approve(built, Model(plan=addition(stages=3, backgrounds=FOREST)), Bought())
    got = out.to_evidence_dict()['game_addition']['receipt']
    assert got['items'] and got['text'] in lines(out)


def test_a_change_whose_worker_was_lost_still_says_what_was_bought(built, flags, monkeypatch):
    bought = Bought()
    model = Model(plan=addition(roles=[BEAR]))
    first, _ = approve(built, model, bought)
    repo = first.candidate_repository

    class Mods:
        def __init__(self, pool):
            pass

        def get_request(self, modification_id):
            return {'followup': mark_of(first)}
    monkeypatch.setattr(investor_app, 'PostgresModificationRepository', Mods)
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(get=lambda **k: SimpleNamespace(repository=repo)))))
    monkeypatch.setattr('omni_prod.providers.image_provider.PostgresSubmissionJournal', lambda pool: bought.journal)
    d = SimpleNamespace(id='mod_x', status='FAILED', evidence={}, source_version_id='v1')
    got = investor_app._addition_ending(d, 'key')['game_addition']['receipt']
    assert got['items'] == ['bear'] and Decimal(got['usd']) > 0
    d.status = 'QUEUED'
    assert investor_app._addition_ending(d, 'key') == {}


def _screen(m, lang):
    """renderMod as shipped, on a stand-in for the page: every text it puts in the change panel."""
    source = APP
    tables = source[source.index('const T ='):source.index('const S =')]
    assigns = '\n'.join(re.findall(r'^Object\.assign\(T\.(?:he|en), \{.*?\}\);$', source, re.S | re.M))
    parts = [tables, f"const S = {{lang: {json.dumps(lang)}, me: null, signedIn: true, mod: {json.dumps(m)}}};", assigns,
             'function t(k) { return T[S.lang][k]; }', 'console.error = () => {};',
             'const out = []; const h = (tag, attrs, ...kids) => ({ tag, kids });',
             'const box = { replaceChildren: (...k) => { const walk = (n) => { if (typeof n === "string") out.push(n); else if (n) (n.kids || []).forEach(walk); }; k.forEach(walk); } };',
             'const $ = (id) => id === "modifyState" ? box : id === "followup" ? { value: "" } : {}; const currentVersionId = () => "v1"; const modActive = () => false; const decideMod = () => {}; const cancelMod = () => {};',
             *(_const(source, c) for c in ('NOT_CHARGED_BILLING', 'NOT_CHARGED_CODES', 'CHARGE_UNKNOWN_CODES', 'MOD_GATE_CODES', 'MOD_WORDS_AS', 'MOD_FAIL_ACTION', 'LOGGED_NO_WORDS')),
             *(_fn(source, f) for f in ('noWordsFor', 'notChargedFor', 'ownerView', 'modFailureView', 'modOutcomeView', 'reviewWords', 'renderMod')),
             'renderMod(); console.log(JSON.stringify(out));']
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-1500:]
    return ' '.join(json.loads(done.stdout))


RECEIPT = {'usd': '0.31', 'items': ['bear'], 'text': 'BOUGHT bear 0.31 USD'}


@pytest.mark.parametrize('lang', LANGS)
def test_the_screen_shows_what_was_bought_on_a_failed_and_on_a_stopped_change_and_never_says_nothing_was_saved_over_it(lang):
    words = run_js("[t('failNotCharged'), t('modStayed'), t('modStayedBought')]", lang=lang)[0]
    failed = _screen({'status': 'FAILED', 'error_code': 'build_timeout', 'error_message': 'BuildDeadline: raw', 'evidence': {'game_addition': {'receipt': RECEIPT}}}, lang)
    assert RECEIPT['text'] in failed and words[2] in failed and words[0] not in failed and words[1] not in failed and 'raw' not in failed
    stopped = _screen({'status': 'CANCELLED', 'evidence': {'game_addition': {'receipt': RECEIPT}}}, lang)
    assert RECEIPT['text'] in stopped
    plain = _screen({'status': 'FAILED', 'error_code': 'build_timeout', 'evidence': {'billing': {}}}, lang)
    assert RECEIPT['text'] not in plain and words[1] in plain


@pytest.mark.parametrize('lang', LANGS)
def test_a_proposal_is_never_said_to_have_passed_checks(lang):
    passed, plan_words = run_js("[t('modReview'), t('modPlanReview')]", lang=lang)[0]
    proposal = _screen({'status': 'READY_FOR_REVIEW', 'evidence': {'game_addition': {'proposal': 'a' * 64, 'lines': ['the plan']}}}, lang)
    assert plan_words in proposal and passed not in proposal
    change_ = _screen({'status': 'READY_FOR_REVIEW', 'evidence': {}}, lang)
    assert passed in change_ and plan_words not in change_


# ---- 4: the owner's limits, and what was written is delivered -------------------------------------------------------------------------------------------
class Jobs:
    def checkpoint(self, build_id):
        return False

    def add_event(self, *a):
        pass


def test_an_addition_of_the_owner_gets_his_build_limits_in_all_three_places(flags, monkeypatch):
    mark = '[[148ai-game-add:' + 'a' * 64 + ']]'
    long = worker_tasks.change_control_for(Jobs(), 'mod_1', {'followup': mark, 'user_id': OWNER_ACCOUNT_ID})
    assert long.stop_at_seconds == queueing.OWNER_BUILD_CEILING_SECONDS == 90 * 60
    for followup, user in ((mark, 'usr_other'), ('make it faster', OWNER_ACCOUNT_ID)):
        assert worker_tasks.change_control_for(Jobs(), 'mod_1', {'followup': followup, 'user_id': user}).stop_at_seconds == queueing.BUILD_STOP_AT_SECONDS
    assert investor_app._change_limits(mark, OWNER_ACCOUNT_ID) == {'timeout': queueing.OWNER_BUILD_JOB_TIMEOUT_SECONDS}
    assert investor_app._change_limits(mark, 'usr_other') == {} and investor_app._change_limits('make it faster', OWNER_ACCOUNT_ID) == {}
    sent = []
    monkeypatch.setattr(queueing, 'enqueue_build', lambda *a, **k: sent.append(k.get('timeout')))

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params):
            self.item = params[0]

        def fetchone(self):
            return (OWNER_ACCOUNT_ID, mark if self.item == 'mod_add' else 'make it faster')

    class Conn(Cur):
        def cursor(self):
            return Cur()
    pool = SimpleNamespace(connection=lambda: Conn())
    maintenance.enqueue_job(pool, 'redis://x', maintenance.MODIFICATION_JOB, 'mod_add')
    maintenance.enqueue_job(pool, 'redis://x', maintenance.MODIFICATION_JOB, 'mod_other')
    assert sent == [queueing.OWNER_BUILD_JOB_TIMEOUT_SECONDS, None]


class Clock:
    """A change's control with its own time: each portion of stages takes `portion` seconds."""

    def __init__(self, left, portion):
        self.left, self.portion, self.moved = left, portion, 0

    def checkpoint(self):
        pass

    def log(self, kind, message):
        pass

    def progress(self):
        self.moved += 1

    def time_left(self):
        return self.left


class Timed(Model):
    def __init__(self, control, **kw):
        super().__init__(**kw)
        self.control = control

    def complete_json(self, **kw):
        got = super().complete_json(**kw)
        if 'stage_format' in json.loads(kw['user']):
            self.control.left -= self.control.portion
        return got


def test_stages_that_do_not_fit_the_time_are_delivered_and_the_next_request_continues(built, flags, monkeypatch):
    no_browser(monkeypatch)
    control = Clock(left=CG.PACK_RESERVE_S + CG.PACK_S + 30, portion=CG.PACK_S)
    model = Timed(control, plan=addition(stages=30))
    bought = Bought()
    first = change(built, 'thirty stages', model, bought)
    out = run(first.candidate_repository, mark_of(first), model, bought, control=control)
    assert out.status == 'ready_for_review' and PK.total(out.candidate_repository) == 13, out.to_evidence_dict()
    assert '10 of 30' in ' '.join(lines(out)) and 'add 20 more' in ' '.join(lines(out)) and control.moved >= 1
    more = Model(plan=addition(stages=20, now=13))
    _, rest = approve(out.candidate_repository, more, bought)
    assert PK.total(rest.candidate_repository) == 33, 'it continues from the thirteenth stage, never from zero'
    assert {p: c for p, c in rest.candidate_repository.items() if p == 'packs/pack-00001.js'} == {'packs/pack-00001.js': out.candidate_repository['packs/pack-00001.js']}


def test_no_time_at_all_writes_nothing_and_says_so(built, flags, monkeypatch):
    no_browser(monkeypatch)
    control = Clock(left=CG.PACK_RESERVE_S, portion=1)
    model = Model(plan=addition(stages=10))
    bought = Bought()
    first = change(built, 'ten stages', model, bought)
    with pytest.raises(CG.Refused) as said:
        run(first.candidate_repository, mark_of(first), model, bought, control=control)
    assert 'No time was left' in str(said.value) and model.portions == 0


def test_the_proposal_says_how_many_stages_fit_this_time(built, flags, monkeypatch):
    monkeypatch.setattr(CG, 'PACK_S', 2000)
    out = change(built, 'thirty stages', Model(plan=addition(stages=30)), Bought())
    assert 'about 20 of 30 stages' in ' '.join(lines(out))
    monkeypatch.setattr(CG, 'PACK_S', 100)
    assert 'fits the time' not in ' '.join(lines(change(built, 'thirty stages', Model(plan=addition(stages=30)), Bought())))


# ---- 5, 6: the comparison with the old game -------------------------------------------------------------------------------------------------------------
def test_the_old_game_is_recorded_on_the_kit_of_today_before_anything_is_bought(built, flags, monkeypatch):
    seen = []
    bought = Bought()

    def check(files, sandbox, *, trace, stages, bot=(), script=(), save=None):
        seen.append((STUDIO in files[B.PAGE_FILE], len(bought.transport.calls)))
        raise RuntimeError('the old game cannot be run')
    monkeypatch.setattr(CG, 'stages_check', check)
    old = {**built, B.PAGE_FILE: built[B.PAGE_FILE].replace(STUDIO, '/* an older kit */')}
    assert old[B.PAGE_FILE] != built[B.PAGE_FILE]
    with pytest.raises(CG.Refused) as said:
        approve(old, Model(plan=addition(stages=3, backgrounds=FOREST)), bought)
    assert seen == [(True, 0)] and bought.transport.calls == [] and 'Nothing was bought' in str(said.value)


def test_each_change_of_saving_controls_and_winning_is_a_difference():
    before = ran(resume={'v': [{'x': 9}], 'score': 0, 'lives': 3, 'status': 'playing', 'hits': 1, 'mismatched': 0})
    assert PP.differences(before, dict(before)) == []
    for after, named in (({**before, 'save': '{"prog":"{\\"level\\":1}"}'}, 'save keys'), ({**before, 'save': '{"save":"{\\"stage\\":1}"}'}, 'save keys'),
                         ({**before, 'controls': {'move': 'all'}}, 'controls'), ({**before, 'won': False}, 'won before'),
                         ({**before, 'resume': {**before['resume'], 'v': [{'x': 1}]}}, 'saved by the old version')):
        assert any(named in d for d in PP.differences(before, after)), (named, PP.differences(before, after))


def test_what_was_not_checked_is_said(built, flags, monkeypatch):
    def check(files, sandbox, *, trace, stages, bot=(), script=(), save=None):
        return {'trace': ran(won=False, save=''), 'stages': [{'k': k, 'errors': [], 'loaded': True, 'used': True} for k in stages], 'bot': []}
    monkeypatch.setattr(CG, 'stages_check', check)
    _, out = approve(built, Model(plan=addition(stages=3)), Bought())
    said = ' '.join(lines(out))
    assert 'Winning was not checked' in said and 'the game saved nothing' in said


# ---- 7, 8, 9: nothing he asked for is dropped or called done --------------------------------------------------------------------------------------------
class Both(Model):
    def complete_json(self, **kw):
        got = super().complete_json(**kw)
        if 'addition' in got:
            got = {**got, 'title': 't', 'lang': 'en', 'design_notes': 'n', 'code': NEW_GAME}
        return got


def test_code_and_an_addition_together_is_a_proposal_that_drops_nothing(built, flags):
    bought = Bought()
    out = change(built, 'add a bear and make it faster', Both(plan={**addition(roles=[{**BEAR, 'quote': 'add a bear'}])}), bought)
    assert out.status == 'ready_for_review' and out.candidate_repository[B.CODE_FILE] == built[B.CODE_FILE] and bought.transport.calls == []
    assert plan_in(out.candidate_repository)['also'] == ['add a bear and make it faster']


def test_a_motion_on_a_game_without_video_is_never_called_already_there(built, flags):
    with pytest.raises(CG.Refused) as said:
        change(built, 'make the bat jump', Model(plan=addition(motions=[{'role': 'bat', 'motion': 'jump'}])), Bought())
    assert 'without video' in str(said.value) and 'already' not in str(said.value)
    out = change(built, 'a bear, and make the bat jump', Model(plan=addition(roles=[BEAR], motions=[{'role': 'bat', 'motion': 'jump'}])), Bought())
    assert 'Not possible (the game was made without video): the motions bat/jump' in ' '.join(lines(out))


def test_the_other_change_is_made_with_his_whole_message(built, flags, monkeypatch):
    no_browser(monkeypatch)
    message = 'add 3 stages and only in the forest make it faster'
    model = Model(plan={**addition(stages=3), 'stages_quote': 'add 3 stages', 'other_changes': ['make it faster']}, code=NEW_GAME + '// faster')
    first = change(built, message, model, Bought())
    run(first.candidate_repository, mark_of(first), model, Bought())
    said = next(c['instruction'] for c in model.calls if c.get('instruction', '').startswith(CG.ALSO[:40]) or CG.ALSO[:40] in c.get('instruction', ''))
    assert message in said and '"make_these": ["make it faster"]' in said


def test_the_parts_of_his_message_that_no_item_covers_are_named(built, flags):
    message = 'add 2 stages. the boss must die after 3 hits. also turn the music down'
    out = change(built, message, Model(plan={**addition(stages=2), 'stages_quote': 'add 2 stages', 'other_changes': ['turn the music down']}), Bought())
    named = next(line for line in lines(out) if line.startswith('Parts of your message that no item covers'))
    assert 'the boss must die after 3 hits' in named and 'turn the music down' not in named and 'add 2 stages' not in named
    whole = change(built, message, Model(plan={**addition(stages=2), 'stages_quote': message}), Bought())
    assert not any('no item covers' in line for line in lines(whole))


@pytest.mark.parametrize('said, quote', [('add 3 stages - at night', 'stages \u2013 at night'), ('add the "Night" level', 'the \u201cnight\u201d level'),
                                         ('\u05ea\u05d5\u05b9\u05e1\u05b4\u05d9\u05e3 \u05d3\u05d5\u05b9\u05d1', '\u05ea\u05d5\u05e1\u05d9\u05e3 \u05d3\u05d5\u05d1'),
                                         ('\u0623\u064e\u0636\u0650\u0641 \u062f\u0628\u0627', '\u0623\u0636\u0641 \u062f\u0628\u0627')])
def test_a_quote_may_differ_only_in_dashes_quote_marks_case_and_vowel_points(said, quote):
    assert CG._quotes({'other_changes': [quote]}, said, 'en') == [quote]
    with pytest.raises(CG.Question):
        CG._quotes({'other_changes': [quote + ' two']}, said, 'en')


# ---- 11: an answer of the wrong shape -------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('answer', [{**addition(), 'new_stages': 2.5, 'stages_quote': 'x'}, {**addition(), 'new_stages': '3', 'stages_quote': 'x'},
                                    {**addition(), 'other_changes': 'x'}, {**addition(), 'backgrounds': 'forest'}, {**addition(), 'roles': [{'role': ['a'], 'quote': 'x'}]},
                                    {**addition(), 'motions': 'jump'}, {**addition(), 'stage_changes': [1]}, {}])
def test_a_malformed_answer_is_a_question_and_never_a_crash(built, flags, answer):
    bought = Bought()
    with pytest.raises(CG.Question):
        change(built, 'x', Model(plan=answer), bought)
    assert bought.transport.calls == []


def test_a_shape_nothing_checks_for_is_still_a_question(flags):
    from tests.prompt_gate_pairs import addition_answer, addition_problems
    got = addition_problems(addition_answer(motions=[{'role': ['bat'], 'motion': 'hit', 'quote': 'add a bear'}]))
    assert got and 'TypeError' not in got[0]


def test_an_addition_that_is_not_an_object_is_a_question(built, flags):
    class Words(Model):
        def complete_json(self, **kw):
            return {'addition': 'three stages'}
    with pytest.raises(CG.Question):
        change(built, 'x', Words(), Bought())


# ---- 12: accept is one server action --------------------------------------------------------------------------------------------------------------------
def test_accept_runs_the_hook_inside_its_transaction_and_a_failing_hook_fails_the_accept():
    from omni_prod.workspace import MemoryProjectWorkspace
    from tests.test_m4_acceptance import SPEC as ROW_SPEC, FakePool, FakeSpecRepo, ScriptedCursor
    for fails in (False, True):
        workspace = MemoryProjectWorkspace()
        workspace.commit(project_id='p1', repository={'a.py': '1'}, message='init')
        source = workspace.current('p1').id
        cur = ScriptedCursor(fetch=[(source, 'READY_FOR_REVIEW'), (json.dumps({'a.py': '2'}), json.dumps(ROW_SPEC))])
        ran_at = []

        def then(c, version_id):
            ran_at.append((c is cur, any("status='ACCEPTED'" in str(q[0]) for q in cur.executed)))
            if fails:
                raise LookupError('no credits')
        repo = PostgresModificationRepository(FakePool(cur))
        if fails:
            with pytest.raises(LookupError):
                repo.accept('mod_1', 'p1', workspace=workspace, spec_repo=FakeSpecRepo(), then=then)
        else:
            assert repo.accept('mod_1', 'p1', workspace=workspace, spec_repo=FakeSpecRepo(), then=then)['accepted']
        assert ran_at == [(True, True)]


class Route:
    """v28_modification_accept and the propose route's queue guard, over one stand-in table of changes."""

    def __init__(self, monkeypatch, evidence, status='READY_FOR_REVIEW'):
        self.rows, self.outbox, self.sent, self.marked = [], [], [], []
        route = self

        class Cur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params):
                self.sql, self.params = sql, params

            def fetchone(self):
                if 'starts_with' in self.sql:
                    return next(((r['modification_id'], r['followup']) for r in route.rows if r['followup'].startswith(self.params[1])), None)
                return None

        class Mods:
            def __init__(self, pool):
                pass

            def get_details(self, mod, key):
                return SimpleNamespace(evidence=evidence, status=status)

            def get_request(self, mod):
                return {'target_markets': ('IL',), 'rights_evidence': []}

            def accept(self, mod, key, *, then=None, **kw):
                if then is not None:
                    then(Cur(), 'v2')
                return {'accepted': True, 'new_version_id': 'v2', 'forced': False}

            def create(self, cur, **row):
                route.rows.append(row)

            def create_outbox(self, cur, *, modification_id):
                route.outbox.append(modification_id)

            def mark_outbox_enqueued(self, modification_id):
                route.marked.append(modification_id)
        monkeypatch.setattr(investor_app, 'PostgresModificationRepository', Mods)
        monkeypatch.setattr(investor_app, 'PostgresSpecRepository', lambda pool: None)
        monkeypatch.setattr(investor_app, '_require_durable_backend', lambda what: None)
        monkeypatch.setattr(investor_app, '_v28_bearer', lambda request: 'token')
        monkeypatch.setattr(investor_app, '_hold_project', lambda *a: None)
        monkeypatch.setattr(investor_app, '_internal_qa_funding', lambda account: (None, False))
        monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(resolve_project_key=lambda **k: (SimpleNamespace(id=OWNER_ACCOUNT_ID), 'key'),
                                                                  engine=SimpleNamespace(workspace=None), subscriptions=None))
        monkeypatch.setattr(investor_app, 'enqueue_build', lambda *a, **k: self.sent.append((a[2], k.get('timeout'))))
        monkeypatch.setattr('omni_prod.modification_admission.admit_modification', lambda cur, **k: SimpleNamespace(allowed=True, reason=None))
        self.cur = Cur

    def accept(self):
        req = SimpleNamespace(message='ok', force=False)
        return investor_app.v28_modification_accept('p', 'mod_p', req, SimpleNamespace(query_params={}))


def test_accepting_a_proposal_queues_its_build_on_the_server(flags, monkeypatch):
    route = Route(monkeypatch, {'game_addition': {'proposal': 'b' * 64}})
    got = route.accept()
    row = route.rows[0]
    assert row['followup'] == '[[148ai-game-add:' + 'b' * 64 + ']]' and row['source_version_id'] == 'v2' and got['build_modification_id'] == row['modification_id']
    assert route.outbox == route.marked == [row['modification_id']] and route.sent == [(row['modification_id'], queueing.OWNER_BUILD_JOB_TIMEOUT_SECONDS)]
    assert investor_app._pending_addition(route.cur(), 'key', row['followup'], 'en') == row['modification_id'], 'an old page that sends the mark gets this same change'
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as other:
        investor_app._pending_addition(route.cur(), 'key', '[[148ai-game-add:' + 'c' * 64 + ']]', 'en')
    assert other.value.status_code == 409 and len(route.rows) == 1


def test_accepting_any_other_change_queues_nothing(flags, monkeypatch):
    for evidence in ({}, {'game_addition': {'lines': ['built']}}):
        route = Route(monkeypatch, evidence)
        assert 'build_modification_id' not in route.accept() and route.rows == [] and route.sent == []


def test_the_page_follows_the_queued_build_and_sends_nothing_itself():
    source = _fn(APP, 'decideMod')
    parts = ["const calls = []; const S = { mod: { id: 'mod_p', source_version_id: 'v1', evidence: { game_addition: { proposal: 'x' } } } }; const window = {};",
             "const api = async (url) => { calls.push(url); return { accepted: true, build_modification_id: 'mod_b' }; };",
             "const pid = () => 'p'; const currentVersionId = () => 'v2'; const renderMod = () => {}; const loadVersions = async () => {}; const startPreview = () => {}; const pollMod = () => calls.push('poll');",
             "const explain = (e) => { throw e; };", source, "decideMod(true).then(() => console.log(JSON.stringify([calls, S.mod])));"]
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-800:]
    calls, mod = json.loads(done.stdout)
    assert calls == ['/api/v28/projects/p/modifications/mod_p/accept', 'poll'] and mod['id'] == 'mod_b' and mod['status'] == 'QUEUED'


# ---- 10: a stage file that is missing or damaged --------------------------------------------------------------------------------------------------------
def _loader(files: dict, script: str):
    parts = [f'const FILES = {json.dumps(files)};',
             'const asked = [], shown = []; const window = globalThis; window.__packs = [["packs/pack-00001.js", 2]];',
             'const document = { documentElement: { lang: "en" }, getElementById: () => shown.length ? shown[0] : null, body: { appendChild: (d) => shown.push(d) },',
             '  createElement: (tag) => ({ tag, style: {}, setAttribute() {}, remove() {} }),',
             '  head: { appendChild: (s) => { asked.push(s.src); setImmediate(() => { if (!(s.src in FILES)) return s.onerror(); try { eval(FILES[s.src]); } catch (e) {} s.onload(); }); } } };',
             'const real = setTimeout; globalThis.setTimeout = (f) => real(f, 1);', PK.LOADER, script]
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


@pytest.mark.parametrize('files', [{}, {'packs/pack-00001.js': 'window.__studio_pack(0, [{"a":1'}, {'packs/pack-00001.js': 'window.__studio_pack(0, [{"a":1}]);'}])
def test_a_missing_damaged_or_short_stage_file_is_tried_a_few_times_and_told_to_the_player(files):
    got = _loader(files, """(async () => { const ok = await Packs.ready(0); const told = shown.length; for (let i = 0; i < 50; i++) Packs.get(0); await new Promise((r) => real(r, 30));
        console.log(JSON.stringify([ok, told, asked.length, shown.length, shown.length ? shown[0].textContent : '', Packs.get(1)])); })();""")
    assert got == [False, 1, 3, 1, 'This stage could not be loaded. Reload the page.', None]


def test_the_game_gets_a_copy_of_a_stage():
    files = {'packs/pack-00001.js': 'window.__studio_pack(0, [{"enemies":[1]},{"enemies":[2]}]);'}
    got = _loader(files, """(async () => { await Packs.ready(0); Packs.get(0).enemies.push(9); console.log(JSON.stringify([Packs.get(0), asked.length])); })();""")
    assert got == [{'enemies': [1]}, 1]


# ---- the whole proposal in Arabic ----------------------------------------------------------------------------------------------------------------------
def test_an_arabic_game_reads_its_whole_proposal_in_arabic(built, flags, monkeypatch):
    monkeypatch.setattr(CG, 'PACK_S', 2000)
    notes = json.loads(built[B.NOTES_FILE])
    arabic = {**built, B.NOTES_FILE: json.dumps({**notes, 'lang': 'ar'})}
    message = '\u0623\u0636\u0641 \u062b\u0644\u0627\u062b\u064a\u0646 \u0645\u0631\u062d\u0644\u0629 \u0648\u062f\u0628\u0627. \u062b\u0645 \u0634\u064a\u0621 \u0622\u062e\u0631 \u062a\u0645\u0627\u0645\u0627'
    plan = {**addition(stages=30, backgrounds=[{'about': '\u063a\u0627\u0628\u0629', 'moving': None, 'quote': message.split('.')[0]}], roles=[{**BEAR, 'quote': message.split('.')[0]}],
                       motions=[{'role': 'bat', 'motion': 'jump', 'quote': message.split('.')[0]}]), 'summary': '\u062b\u0644\u0627\u062b\u0648\u0646 \u0645\u0631\u062d\u0644\u0629',
            'stages_quote': message.split('.')[0], 'other_changes': [message.split('.')[0]]}
    said = lines(change(arabic, message, Model(plan=plan), Bought()))
    assert len(said) >= 12
    for line in said:
        assert re.search('[\u0600-\u06ff]', line), line
        english = re.sub(r'"[^"]*"|bear|bat/jump|jump|USD|pack', '', line)
        assert not re.search('[A-Za-z]{3,}', english), line
        assert not re.search('[\u0590-\u05ff]', line), line


# ---- what the version keeps and what stops a build ------------------------------------------------------------------------------------------------------
def test_a_build_that_touches_an_existing_picture_is_refused(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    model = Model(plan=addition(stages=3))
    first = change(built, 'three stages', model, bought)
    real = CG.write_packs

    def touched(*a, **k):
        repo, made, why = real(*a, **k)
        path = next(p for p in repo if p.startswith('assets/'))
        return {**repo, path: repo[path] + 'x'}, made, why
    monkeypatch.setattr(CG, 'write_packs', touched)
    with pytest.raises(CG.Refused) as said:
        run(first.candidate_repository, mark_of(first), model, bought)
    assert 'may not change what the game already holds' in str(said.value)


def test_a_converted_game_that_would_pass_the_stage_limit_is_refused(built, flags, monkeypatch):
    no_browser(monkeypatch)

    class Long(Model):
        def complete_json(self, **kw):
            got = super().complete_json(**kw)
            return {**got, 'builtin_stages': PK.MAX_STAGES - 1} if 'builtin_stages' in got else got
    with pytest.raises(CG.Refused) as said:
        approve(built, Long(plan=addition(stages=3)), Bought())
    assert f'up to {PK.MAX_STAGES} stages' in str(said.value)


def test_a_stage_that_does_not_play_fails_the_candidate(built, flags, monkeypatch):
    def check(files, sandbox, *, trace, stages, bot=(), script=(), save=None):
        return {'trace': ran(), 'stages': [{'k': k, 'errors': ['TypeError: x'], 'loaded': True, 'used': True} for k in stages], 'bot': []}
    monkeypatch.setattr(CG, 'stages_check', check)
    _, out = approve(built, Model(plan=addition(stages=3)), Bought())
    assert out.status == 'failed'


def test_a_mark_of_another_plan_or_a_changed_game_buys_nothing(built, flags):
    bought = Bought()
    model = Model(plan=addition(roles=[BEAR]))
    first = change(built, 'a bear', model, bought)
    changed = {**first.candidate_repository, B.CODE_FILE: first.candidate_repository[B.CODE_FILE] + '\n// changed'}
    for repo, mark in ((first.candidate_repository, '[[148ai-game-add:' + 'd' * 64 + ']]'), (changed, mark_of(first))):
        with pytest.raises(CG.Refused) as said:
            change(repo, mark, model, bought)
        assert 'no longer holds' in str(said.value)
    assert bought.transport.calls == []


def test_a_pack_keeps_its_count_and_a_listed_pack_must_be_there():
    repo, index = PK.add({}, PK.new_index(3, FORMAT, EXAMPLE), stage_data(2))
    with pytest.raises(ValueError):
        PK.replace(repo, index, 0, stage_data(3))
    with pytest.raises(ValueError):
        PK.page_list({p: c for p, c in repo.items() if not p.startswith('packs/')})
