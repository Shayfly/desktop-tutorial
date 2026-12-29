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
from omni_prod.rights_ip import RightKind, RightsEngine, RightsEvidence
from tests.test_game_free_continue import (BEAR, FORMAT, EXAMPLE, NEW_GAME, Bought, Model, Stopper, addition, approve, built, change, engine,  # noqa: F401
                                           flags, no_browser, ran, row_of, stage_data, taken)
from tests.test_game_free_edit import OK_PROBE, SPEC
from tests.sandbox_double import RealPolicySandbox
from tests.test_game_free_sprites import Transport
from tests.test_modification_failure_words import LANGS, _const, _fn, run_js

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
FOREST = [{'about': 'a night forest', 'moving': None}]


REAL_CHECK = CG.stages_check


def quiet(page, files=None):
    return OK_PROBE


def mark_of(first):
    return f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]"


def run(repo, followup, model, bought, *, asker='mod_1', control=None):
    e = engine(model, quiet, owner=True, art_plan=bought.plans(model), control=control)
    e.modification_id = asker
    return taken(e, repo, followup).propose(spec=SPEC, repository=repo, followup=followup)


def again(repo, digest, model, bought):
    """What the server sends when he presses "try again with the same plan": a new estimate of the plan, with nothing bought and no model asked."""
    asked, called = len(bought.transport.calls), len(model.calls)
    out = change(repo, CG.again_mark(digest), model, bought)
    assert len(bought.transport.calls) == asked and len(model.calls) == called and out.billable is False
    return out


def digest(first):
    return first.to_evidence_dict()['game_addition']['proposal']


def lines(out):
    return out.to_evidence_dict()['game_addition']['lines']


def plan_in(repo):
    return json.loads(repo[CG.FILE])['plan']


# ---- 1: ONE rule for what was bought ---------------------------------------------------------------------------------------------------------------------
def journal_in(repo):
    return CG.addition_id(repo, plan_in(repo))


def test_a_rejected_candidates_pictures_are_never_used_again_not_even_for_the_same_words(built, flags):
    bought = Bought()
    brown = Model(plan=addition(roles=[BEAR]))
    first, made = approve(built, brown, bought)
    asked = len(bought.transport.calls)
    assert made.status == 'ready_for_review' and asked == 1
    kept = made.to_evidence_dict()['game_addition']
    assert kept['journal'] == journal_in(first.candidate_repository) and 'again' not in kept and 'If you reject this version they are not used again' in kept['receipt']['text']
    bought.standing[kept['journal']] = {'REJECTED'}
    version = first.candidate_repository          # what he has after the reject: the version that holds the accepted plan
    second = change(version, 'add to the game', brown, bought)          # the same words
    said = ' '.join(lines(second))
    assert 'The pictures of the version you rejected are not used here (bear)' in said and '0.0336 USD' in said and 'again' not in second.to_evidence_dict()['game_addition']
    done = run(second.candidate_repository, mark_of(second), brown, bought, asker='mod_new')
    assert done.status == 'ready_for_review' and len(bought.transport.calls) == asked + 1, 'a new picture was bought'
    for mark in (CG.again_mark(digest(first)), mark_of(first)):          # and the rejected plan itself is over, whichever way it is asked for
        with pytest.raises(CG.Refused) as over:
            change(version, mark, brown, bought)
        assert 'You rejected a version of this plan' in str(over.value)
    assert len(bought.transport.calls) == asked + 1


def test_a_plan_whose_version_waits_for_an_answer_is_not_offered_again(built, flags):
    bought = Bought()
    model = Model(plan=addition(roles=[BEAR]))
    first, made = approve(built, model, bought)
    bought.standing[made.to_evidence_dict()['game_addition']['journal']] = {'READY_FOR_REVIEW'}
    with pytest.raises(CG.Refused) as said:
        change(first.candidate_repository, CG.again_mark(digest(first)), model, bought)
    assert 'waits for your answer' in str(said.value)
    assert 'again' not in change(first.candidate_repository, 'add a bear', model, bought).to_evidence_dict()['game_addition']


def test_a_stopped_addition_is_tried_again_with_what_it_bought_and_a_new_request_is_told_it_may_buy_again(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    model = Model(plan=addition(backgrounds=[{'about': f'forest {i}', 'moving': None} for i in range(3)]))
    first = change(built, 'three places', model, bought)
    repo = first.candidate_repository
    with pytest.raises(BuildCancelled) as stopped:
        run(repo, mark_of(first), model, bought, control=Stopper(at=4))
    had = len(bought.transport.calls)
    ending = stopped.value.addition_ending
    assert 0 < had < 3 and ending['again'] == digest(first) and 'only by "Try again with the same plan"' in ending['receipt']['text']
    fresh = change(repo, 'three places', model, bought)          # he writes a new request instead
    told = ' '.join(lines(fresh))
    assert 'it may buy again' in told and 'press "Try again with the same plan" instead' in told and fresh.to_evidence_dict()['game_addition']['again'] == digest(first)
    assert Decimal(plan_in(fresh.candidate_repository)['limit_usd']) == Decimal(plan_in(repo)['limit_usd']) and plan_in(fresh.candidate_repository)['spent_before'] == '0'
    offer = again(repo, ending['again'], model, bought)
    said, unit = ' '.join(lines(offer)), Decimal(plan_in(repo)['limit_usd']) / 3
    assert 'Already bought and arrived, not paid again: stage-6' in said and 'What is left to pay' in said and offer.to_evidence_dict()['game_addition']['kept'] is True
    assert Decimal(plan_in(offer.candidate_repository)['limit_usd']) == unit * (3 - had) and f'{unit * (3 - had)} USD' in said
    done = run(offer.candidate_repository, mark_of(offer), model, bought, asker='mod_2')
    assert done.status == 'ready_for_review' and len(bought.transport.calls) == 3, 'only what was missing was bought'
    assert Decimal(done.to_evidence_dict()['game_addition']['receipt']['usd']) == unit * (3 - had), 'the receipt holds what THIS approval cost'


def test_an_offer_that_was_not_approved_buys_nothing(built, flags, monkeypatch):
    """The new estimate is a new plan record: the mark of the first approval no longer opens it, and the new one opens only its own version."""
    no_browser(monkeypatch)
    bought = Bought(fail_on=(1,))
    model = Model(plan=addition(roles=[BEAR]))
    first = change(built, 'add a bear', model, bought)
    with pytest.raises(CG.Refused):
        run(first.candidate_repository, mark_of(first), model, bought)
    offer = again(first.candidate_repository, digest(first), model, bought)
    asked = len(bought.transport.calls)
    for repo, mark in ((first.candidate_repository, mark_of(offer)), (offer.candidate_repository, mark_of(first))):
        with pytest.raises(CG.Refused) as said:
            run(repo, mark, model, bought, asker='mod_x')
        assert 'no longer holds' in str(said.value)
    assert len(bought.transport.calls) == asked


def test_a_plan_with_no_picture_requests_left_for_what_is_missing_is_not_offered_again(built, flags):
    bought = Bought(fail_on=(1,))
    model = Model(plan=addition(roles=[BEAR]))
    first = change(built, 'add a bear', model, bought)
    with pytest.raises(CG.Refused):
        run(first.candidate_repository, mark_of(first), model, bought)
    from omni_prod import game_studio_art as GA
    prefix = GA.art_prefix(journal_in(first.candidate_repository))
    for i in range(GA.MAX_IMAGES - 1):
        bought.journal.begin(f'{prefix}layer-{i}-mid:0', provider='google_image')
    with pytest.raises(CG.Refused) as said:
        change(first.candidate_repository, CG.again_mark(digest(first)), model, bought)
    assert f'{GA.MAX_IMAGES} of its {GA.MAX_IMAGES}' in str(said.value) and len(bought.transport.calls) == 1


# ---- 5: more pictures than one addition holds ----------------------------------------------------------------------------------------------------------
def test_more_pictures_than_the_slots_are_refused_before_any_money_with_how_many_fit(built, flags, monkeypatch):
    from omni_prod import game_studio_art as GA
    bought = Bought()
    crowd = lambda n: Model(plan=addition(roles=[{**BEAR, 'role': f'beast-{i}'} for i in range(n)]))
    for lang, words in (('en', 'holds up to 40 new pictures and you asked for 41'), ('he', 'נכנסות עד 40 תמונות חדשות, וביקשתם 41'), ('ar', 'يصل إلى 40 صورة جديدة، وقد طلبتم 41')):
        repo = {**built, B.NOTES_FILE: json.dumps({**json.loads(built[B.NOTES_FILE]), 'lang': lang})}
        with pytest.raises(CG.Refused) as said:
            change(repo, 'a crowd', crowd(41), bought)
        assert words in str(said.value) and bought.transport.calls == [] and bought.journal.keys_with_prefix('') == set()
    assert change(built, 'a crowd', crowd(40), bought).status == 'ready_for_review'
    monkeypatch.setattr(CG, '_has_layers', lambda repository, owner: True)          # a game with depth: a background is three pictures, and draw_layers leaves five
    places = lambda n: Model(plan=addition(backgrounds=[{'about': f'forest {i}', 'moving': None} for i in range(n)]))
    with pytest.raises(CG.Refused) as said:
        change(built, 'places', places(12), bought)
    assert 'up to 35 new pictures and you asked for 36 (each background of this game is 3 pictures' in str(said.value)
    assert change(built, 'places', places(11), bought).status == 'ready_for_review' and bought.transport.calls == [] and GA.MAX_IMAGES == 40


# ---- 2: a request with no answer is sent again only under a new approval --------------------------------------------------------------------------------
def test_a_request_that_ended_with_no_answer_is_sent_once_more_only_under_a_new_approval(built, flags):
    bought = Bought(fail_on=(1,))          # the request ends with no answer; the accepted total holds one picture, so the run cannot ask it a second time
    model = Model(plan=addition(roles=[BEAR]))
    first = change(built, 'add a bear', model, bought)
    with pytest.raises(CG.Refused) as said:
        run(first.candidate_repository, mark_of(first), model, bought, asker='mod_build_1')
    got = said.value.addition_ending['receipt']
    assert len(bought.transport.calls) == 1 and got['items'] == [] and got['unanswered'] == ['bear'] and 'may have been charged: bear' in got['text'] and 'arrived' not in got['text']
    with pytest.raises(CG.Refused):          # the same change again (a redelivered job): never sent twice
        run(first.candidate_repository, mark_of(first), model, bought, asker='mod_build_1')
    assert len(bought.transport.calls) == 1
    offer = again(first.candidate_repository, digest(first), model, bought)
    told = ' '.join(lines(offer))
    assert '1 picture requests of an earlier attempt ended without an answer' in told and 'charged twice' in told and 'not paid again: none' in told
    done = run(offer.candidate_repository, mark_of(offer), model, bought, asker='mod_build_2')
    assert done.status == 'ready_for_review' and len(bought.transport.calls) == 2, done.to_evidence_dict()


def test_what_an_earlier_attempt_spent_comes_on_top_of_the_accepted_total(built, flags, monkeypatch):
    no_browser(monkeypatch)
    plan = addition(backgrounds=[{'about': 'forest a', 'moving': None}, {'about': 'forest b', 'moving': None}])
    bought = Bought(fail_on=(2,))          # one picture is bought, the other ends with no answer; the new estimate holds only that one
    model = Model(plan=plan)
    first = change(built, 'two places', model, bought)
    with pytest.raises(CG.Refused):
        run(first.candidate_repository, mark_of(first), model, bought, asker='mod_a')
    offer = again(first.candidate_repository, digest(first), model, bought)
    assert Decimal(plan_in(offer.candidate_repository)['spent_before']) > 0
    done = run(offer.candidate_repository, mark_of(offer), model, bought, asker='mod_b')
    assert done.status == 'ready_for_review' and len(bought.transport.calls) == 3, done.to_evidence_dict()


# ---- 3: every ending says what was bought ---------------------------------------------------------------------------------------------------------------
def test_a_stop_after_a_purchase_says_what_was_bought_and_what_it_cost(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    model = Model(plan=addition(backgrounds=[{'about': f'forest {i}', 'moving': None} for i in range(3)]))
    first = change(built, 'three places', model, bought)
    with pytest.raises(BuildCancelled) as stopped:
        run(first.candidate_repository, mark_of(first), model, bought, control=Stopper(at=4))
    got = stopped.value.addition_ending['receipt']
    assert got['items'] and Decimal(got['usd']) > 0 and got['usd'] in got['text'] and got['items'][0] in got['text']
    assert worker_tasks._addition_evidence(stopped.value) == {'game_addition': {'receipt': got, 'lines': [got['text']], 'again': digest(first)}}
    assert worker_tasks._addition_evidence(RuntimeError('x')) == {}


def test_a_failure_after_the_pictures_says_no_raw_words_and_lists_the_pictures(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    model = Model(plan=addition(stages=3, backgrounds=FOREST), fail_stages_after=0)
    with pytest.raises(CG.Refused) as said:
        approve(built, model, bought)
    assert 'busy' not in str(said.value) and 'RuntimeError' not in str(said.value)
    assert said.value.addition_ending['receipt']['items'] == ['stage-6'], said.value.addition_ending


def test_a_candidate_lists_what_was_bought_too(built, flags, monkeypatch):
    no_browser(monkeypatch)
    _, out = approve(built, Model(plan=addition(stages=3, backgrounds=FOREST)), Bought())
    got = out.to_evidence_dict()['game_addition']['receipt']
    assert got['items'] and got['text'] in lines(out)


def test_a_change_whose_worker_was_lost_says_what_was_bought_and_offers_the_same_plan(built, flags, monkeypatch):
    from omni_prod.workspace import MemoryProjectWorkspace
    bought = Bought()
    model = Model(plan=addition(roles=[BEAR]))
    first, _ = approve(built, model, bought)
    workspace = MemoryProjectWorkspace()          # the real workspace and its real version object: .repository is a method
    workspace.storage = bought.store
    version = workspace.commit(project_id='key', repository=first.candidate_repository, message='the plan')
    followup = [mark_of(first)]

    class Mods:
        def __init__(self, pool):
            pass

        def get_request(self, modification_id):
            return {'followup': followup[0]}
    monkeypatch.setattr(investor_app, 'PostgresModificationRepository', Mods)
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=workspace)))
    monkeypatch.setattr('omni_prod.providers.image_provider.PostgresSubmissionJournal', lambda pool: bought.journal)
    d = SimpleNamespace(id='mod_x', status='FAILED', evidence={}, source_version_id=version.id, error_code='worker_lost')
    got = investor_app._addition_ending(d, 'key')['game_addition']
    assert got['receipt']['items'] == ['bear'] and Decimal(got['receipt']['usd']) > 0 and got['again'] == digest(first)
    followup[0] = CG.again_mark(digest(first))          # the worker was lost while it only made the new estimate
    assert investor_app._addition_ending(d, 'key')['game_addition'] == {'again': digest(first)}
    d.error_code = 'game_addition'          # it ended with its own words: nothing is added to them
    assert investor_app._addition_ending(d, 'key') == {}
    d.status, d.error_code = 'QUEUED', None
    assert investor_app._addition_ending(d, 'key') == {}
    followup[0], d.status = mark_of(first), 'CONFLICT'          # it was finished, and the game changed before he accepted it
    d.evidence = {'game_addition': {'journal': 'gadd-x', 'receipt': {'text': 'what the candidate said'}}}
    got = investor_app._addition_ending(d, 'key')['game_addition']
    assert got['again'] == digest(first) and got['receipt']['items'] == ['bear']          # the version of now still holds the plan
    workspace.commit(project_id='key', repository=built, message='another version')
    assert investor_app._addition_ending(d, 'key') == d.evidence          # it does not: what was bought is still said, and nothing is offered


def test_a_receipt_keeps_what_arrived_apart_from_what_got_no_answer_and_never_calls_one_picture_both(built, flags):
    """The rows are the ones the real journal writes: an arrived picture has its task id, a request without an answer has none, a clip arrived when its file is stored."""
    import hashlib
    from omni_prod import game_studio_art as GA, game_video as GV
    bought = Bought()
    build_id = 'gadd-' + 'a' * 32
    journal = CG.journal_of(bought.journal, build_id, Decimal('10'), store=bought.store, asker='mod_1')
    art = GA.art_prefix(build_id)
    for role in ('sprite-bear', 'sprite-owl', 'stage-6'):
        journal.begin(f'{art}{role}:0', provider='google_image')
    for role in ('sprite-bear', 'stage-6'):
        journal.record_task(f'{art}{role}:0', 'stored')
    video = GV.video_prefix(build_id)
    for name in ('bear-walk', 'bear-jump', 'bear-hit'):
        journal.begin_priced(video + name, provider='google_video', usd=Decimal('0.15'))
    for name in ('bear-walk', 'bear-jump'):
        journal.record_task(video + name, 'operation-1')
    from omni_prod.providers.google_video import GoogleVideoProvider as P
    bought.store.put_bytes(f'provider-results/{P.folder}/' + hashlib.sha256((P.name + '\0' + video + 'bear-walk').encode()).hexdigest() + '/manifest.json', b'{}')
    got = CG.receipt(journal, build_id, 0, 'en', missing=['stage-6', 'owl'])
    assert got['items'] == ['bear', 'bear-walk'] and got['unanswered'] == ['bear-hit', 'bear-jump', 'owl'], got
    text = got['text']
    assert 'that arrived: bear, bear-walk.' in text and 'may have been charged: bear-hit, bear-jump, owl.' in text and 'could not be used: stage-6.' in text
    assert set(got['items']).isdisjoint({'owl', 'stage-6'} | set(got['unanswered']))
    assert Decimal(got['usd']) == journal.spent_usd() > Decimal('0.45')


def _screen(m, lang):
    """renderMod as shipped, on a stand-in for the page: every text it puts in the change panel."""
    source = APP
    tables = source[source.index('const T ='):source.index('const S =')]
    assigns = '\n'.join(re.findall(r'^Object\.assign\(T\.(?:he|en), \{.*?\}\);$', source, re.S | re.M))
    parts = [tables, f"const S = {{lang: {json.dumps(lang)}, me: null, signedIn: true, mod: {json.dumps(m)}}};", assigns,
             'function t(k) { return T[S.lang][k]; }', 'console.error = () => {};',
             'const out = []; const h = (tag, attrs, ...kids) => ({ tag, kids });',
             'const box = { replaceChildren: (...k) => { const walk = (n) => { if (typeof n === "string") out.push(n); else if (n) (n.kids || []).forEach(walk); }; k.forEach((n) => walk(n === null ? "null" : n)); } };',
             'const $ = (id) => id === "modifyState" ? box : id === "followup" ? { value: "" } : {}; const currentVersionId = () => "v1"; const modActive = () => false; const decideMod = () => {}; const cancelMod = () => {};',
             *(_const(source, c) for c in ('NOT_CHARGED_BILLING', 'NOT_CHARGED_CODES', 'CHARGE_UNKNOWN_CODES', 'MOD_GATE_CODES', 'MOD_WORDS_AS', 'MOD_FAIL_ACTION', 'LOGGED_NO_WORDS')),
             *(_fn(source, f) for f in ('noWordsFor', 'notChargedFor', 'ownerView', 'modFailureView', 'modOutcomeView', 'reviewWords', 'againOf', 'retryAddition', 'againRow', 'renderMod')),
             'renderMod(); console.log(JSON.stringify(out));']
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-1500:]
    return ' '.join(json.loads(done.stdout))


def _editor(m, lang):
    """The visual editor's own result box (visual-edit.js renderResult), with the words and the helpers of app.js."""
    edit = (ROOT / 'omni_prod' / 'assets' / 'visual-edit.js').read_text(encoding='utf-8')
    start = edit.index('  function renderResult()')
    source, tables = APP, APP[APP.index('const T ='):APP.index('const S =')]
    assigns = '\n'.join(re.findall(r'^Object\.assign\(T\.(?:he|en), \{.*?\}\);$', source, re.S | re.M))
    parts = [tables, f"const S = {{lang: {json.dumps(lang)}, me: null, signedIn: true, mod: {json.dumps(m)}}};", assigns,
             'const t = (k) => T[S.lang][k] === undefined ? k : T[S.lang][k]; console.error = () => {}; const st = {}; const decideMod = () => {}; const toggleCompare = () => {}; const undo = () => {};',
             'const out = []; const h = (tag, attrs, ...kids) => ({ tag, kids }); const walk = (n) => { if (typeof n === "string") out.push(n); else if (n) (n.kids || []).flat().forEach(walk); };',
             'const box = { replaceChildren: (...k) => k.forEach(walk) }; const $ = () => box;',
             *(_const(source, c) for c in ('NOT_CHARGED_BILLING', 'NOT_CHARGED_CODES', 'CHARGE_UNKNOWN_CODES', 'MOD_GATE_CODES', 'MOD_WORDS_AS', 'MOD_FAIL_ACTION', 'LOGGED_NO_WORDS')),
             *(_fn(source, f) for f in ('noWordsFor', 'notChargedFor', 'ownerView', 'modFailureView', 'modOutcomeView', 'reviewWords', 'questionWords', 'againOf', 'retryAddition', 'againRow')),
             edit[start:edit.index('\n  }\n', start) + 5], 'renderResult(); console.log(JSON.stringify(out));']
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout)


@pytest.mark.parametrize('lang', LANGS)
def test_the_visual_editor_shows_the_plan_and_the_estimate_beside_the_button_that_buys(lang):
    plan_words, again, ask, hint = run_js("[t('modPlanReview'), t('modAgain'), t('modAsks'), t('modAnswerHint')(t('modifySend'))]", lang=lang)[0]
    offered = _editor({'id': 'm', 'status': 'READY_FOR_REVIEW', 'evidence': {'game_addition': {'proposal': 'a' * 64, 'lines': ['Total 9.40 USD']}}}, lang)
    assert offered[:2] == ['Total 9.40 USD', plan_words] and 'edReview' not in offered
    assert 'edReview' in _editor({'id': 'm', 'status': 'READY_FOR_REVIEW', 'evidence': {}}, lang)          # every other change: as before
    failed = _editor({'id': 'm', 'status': 'FAILED', 'error_code': 'game_addition', 'error_message': 'Refused: no', 'evidence': {'game_addition': {'again': 'a' * 64, 'receipt': RECEIPT}}}, lang)
    assert again in failed and RECEIPT['text'] in ' '.join(failed)
    question = _editor({'id': 'm', 'status': 'FAILED', 'error_code': 'game_question', 'error_message': 'Question: how many?', 'evidence': {}}, lang)
    assert question == [f'{ask}how many? {hint}']


@pytest.mark.parametrize('lang', LANGS)
def test_a_stopped_change_and_a_question_never_show_the_word_null(lang):
    for m in ({'status': 'CANCELLED', 'evidence': {}}, {'status': 'FAILED', 'error_code': 'game_question', 'error_message': 'Question: how many?', 'evidence': {}}, {'status': 'READY_FOR_REVIEW', 'evidence': {}}):
        assert 'null' not in _screen(m, lang)


def test_a_change_that_forgets_the_added_stages_is_sent_back_and_never_delivered(built, flags, monkeypatch):
    runs = []
    no_browser(monkeypatch, runs)
    repo = grown(built, 3)
    lost, kept, bought = Model(code=NEW_GAME.replace('Packs.count()', '0').replace('Packs.get(i - 3)', 'BUILT[2]')), Model(code=NEW_GAME.replace('You fell', 'Try again')), Bought()
    out = change(repo, 'say Try again when I lose', lost, bought)          # any change of his
    assert out.status == 'failed' and 'no longer reads its added stages' in str(out.report.failures) and len(lost.calls) > 1
    model = Model(plan=addition(roles=[BEAR], now=6), code=lost.code)
    first = change(repo, 'add a bear', model, bought)
    out = run(first.candidate_repository, mark_of(first), model, bought)          # an addition with no new stage
    assert out.status == 'failed' and 'no longer reads its added stages' in str(out.report.failures)
    runs.clear()
    assert change(repo, 'say Try again when I lose', kept, bought).status == 'ready_for_review' and runs[-1]['stages'] == PP.sample_of(3)          # and they are played again
    runs.clear()
    assert change(built, 'say Try again when I lose', Model(code=kept.code), bought).status == 'ready_for_review' and runs == []          # a game with none: nothing more runs


def test_a_new_motion_the_kit_plays_itself_is_a_change_even_when_the_code_is_the_same(flags, monkeypatch):
    repo, _fake = video_game(monkeypatch, 'jump')
    bought = with_a_studio(Bought())
    model = Model(plan=addition(motions=[{'role': 'pilot', 'motion': 'jump'}]), code=repo[B.CODE_FILE], answer_extra=False)
    first = change(repo, 'a jump', model, bought)
    out = run(first.candidate_repository, mark_of(first), model, bought)
    assert out.status == 'ready_for_review' and 'jump' in B.art_paths(out.candidate_repository)['motions']['pilot'] and out.candidate_repository[B.CODE_FILE] == repo[B.CODE_FILE]
    model = Model(plan=addition(roles=[BEAR]), code=repo[B.CODE_FILE], answer_extra=False)
    first = change(repo, 'a bear', model, bought)
    assert run(first.candidate_repository, mark_of(first), model, bought, asker='mod_bear').status == 'failed'          # a new character the code never draws is still no change


RECEIPT = {'usd': '0.31', 'items': ['bear'], 'text': 'BOUGHT bear 0.31 USD'}


@pytest.mark.parametrize('lang', LANGS)
def test_the_screen_shows_what_was_bought_on_a_failed_and_on_a_stopped_change_and_never_says_nothing_was_saved_over_it(lang):
    words = run_js("[t('failNotCharged'), t('modStayed'), t('modStayedBought')]", lang=lang)[0]
    failed = _screen({'status': 'FAILED', 'error_code': 'build_timeout', 'error_message': 'BuildDeadline: raw', 'evidence': {'game_addition': {'receipt': RECEIPT}}}, lang)
    assert RECEIPT['text'] in failed and words[2] in failed and words[0] not in failed and words[1] not in failed and 'raw' not in failed
    stopped = _screen({'status': 'CANCELLED', 'evidence': {'game_addition': {'receipt': RECEIPT}}}, lang)
    assert RECEIPT['text'] in stopped
    unanswered = _screen({'status': 'FAILED', 'error_code': 'verification_failed', 'evidence': {'billing': 'RELEASED', 'game_addition': {'receipt': {**RECEIPT, 'items': [], 'unanswered': ['bear']}}}}, lang)
    assert RECEIPT['text'] in unanswered and words[0] not in unanswered and words[1] not in unanswered, 'a request that may have been charged is never "not charged"'
    plain = _screen({'status': 'FAILED', 'error_code': 'build_timeout', 'evidence': {'billing': {}}}, lang)
    assert RECEIPT['text'] not in plain and words[1] in plain


@pytest.mark.parametrize('lang', LANGS)
def test_a_proposal_is_never_said_to_have_passed_checks(lang):
    passed, plan_words = run_js("[t('modReview'), t('modPlanReview')]", lang=lang)[0]
    proposal = _screen({'status': 'READY_FOR_REVIEW', 'evidence': {'game_addition': {'proposal': 'a' * 64, 'lines': ['the plan']}}}, lang)
    assert plan_words in proposal and passed not in proposal
    change_ = _screen({'status': 'READY_FOR_REVIEW', 'evidence': {}}, lang)
    assert passed in change_ and plan_words not in change_


@pytest.mark.parametrize('lang', LANGS)
def test_an_ended_addition_offers_the_same_plan_again_and_a_plain_change_does_not(lang):
    button, hint, words, plan_again, plan_words = run_js("[t('modAgain'), t('modAgainHint'), t('modFailNext').retry(t('modifySend')), t('modPlanAgain'), t('modPlanReview')]", lang=lang)[0]
    added = {'receipt': {**RECEIPT, 'unanswered': []}, 'again': 'a' * 64}
    for m in ({'status': 'FAILED', 'error_code': 'worker_lost', 'evidence': {'game_addition': added}}, {'status': 'CANCELLED', 'evidence': {'game_addition': added}},
              {'status': 'READY_FOR_REVIEW', 'evidence': {'game_addition': {'proposal': 'b' * 64, 'lines': ['x'], 'again': 'a' * 64}}}):
        said = _screen(m, lang)
        assert button in said and hint in said and words not in said, m['status']
    for m in ({'status': 'FAILED', 'error_code': 'worker_lost', 'evidence': {}}, {'status': 'CANCELLED', 'evidence': {'game_addition': {'receipt': RECEIPT}}}):
        assert button not in _screen(m, lang)
    offer = _screen({'status': 'READY_FOR_REVIEW', 'evidence': {'game_addition': {'proposal': 'b' * 64, 'lines': ['x'], 'kept': True}}}, lang)
    assert plan_again in offer and plan_words not in offer


def _page(functions, state, script):
    parts = [f'const calls = []; const S = {json.dumps(state)}; S.timers = {{}};', "const pid = () => 'p'; const currentVersionId = () => 'v1'; const renderMod = () => {}; const pollMod = () => calls.push('poll'); const explain = (e) => String(e);",
             *(_fn(APP, f) for f in functions), script]
    done = subprocess.run(['node', '-'], input='\n'.join(parts), capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


@pytest.mark.parametrize('status, refused', [('FAILED', False), ('CANCELLED', False), ('READY_FOR_REVIEW', True)])
def test_the_button_sends_the_mark_of_the_plan_and_refuses_a_new_request_that_waits(status, refused):
    state = {'mod': {'id': 'mod_old', 'status': status, 'evidence': {'game_addition': {'again': 'a' * 64}}}}
    calls, mod = _page(('againOf', 'retryAddition'), state, "const api = async (url, o) => { calls.push([url, o.body.followup || '']); return { modification_id: 'mod_new' }; };"
                       "retryAddition().then(() => console.log(JSON.stringify([calls, S.mod])));")
    sent = [['/api/v28/projects/p/modifications/mod_old/reject', '']] if refused else []
    assert calls == [*sent, ['/api/v28/projects/p/versions/v1/modifications', '[[148ai-game-add:' + 'a' * 64 + ']]'], 'poll'] and mod['id'] == 'mod_new' and mod['status'] == 'QUEUED'


def test_a_reloaded_page_shows_an_addition_that_ended_and_no_other_ended_change():
    """What was bought and "try again" are in the status of an ended addition: after a reload the page must ask for it (mutant M15)."""
    def reloaded(**latest):
        row = {'modification_id': 'mod_x', 'source_version_id': 'v1', 'status': 'FAILED', 'error_code': 'worker_lost', **latest}
        return _page(('restoreMod',), {'mod': None}, f"const api = async () => ({json.dumps(row)}); restoreMod().then(() => console.log(JSON.stringify([calls, S.mod])));")
    calls, mod = reloaded(addition_ended=True)
    assert calls == ['poll'] and mod['id'] == 'mod_x'
    assert reloaded(addition_ended=True, status='CANCELLED')[0] == ['poll']
    assert reloaded() == [[], None] and reloaded(addition_ended=True, source_version_id='v0') == [[], None]
    assert reloaded(addition_ended=True, source_version_id='v0', status='CONFLICT')[0] == ['poll'] and reloaded(source_version_id='v0', status='CONFLICT') == [[], None]
    calls, mod = reloaded(status='READY_FOR_REVIEW')
    assert calls == ['poll'] and mod['status'] == 'RUNNING', 'no accept button before the plan and its estimate were read'


def test_accepting_a_built_addition_the_game_moved_away_from_asks_the_server_what_was_bought():
    def refused(status, addition):
        state = {'mod': {'id': 'm', 'status': 'READY_FOR_REVIEW', 'evidence': {'game_addition': addition}}}
        return _page(('decideMod',), state, f"const api = async () => {{ throw Object.assign(new Error('no'), {{ status: {status} }}); }}; decideMod(true).then(() => console.log(JSON.stringify([calls, S.mod.status])));")
    assert refused(409, {'journal': 'gadd-x'}) == [['poll'], 'ERROR']
    assert refused(409, {'proposal': 'a'}) == refused(503, {'journal': 'gadd-x'}) == [[], 'ERROR']


@pytest.mark.parametrize('lang', LANGS)
def test_a_finished_addition_in_conflict_says_what_was_bought(lang):
    m = {'id': 'm', 'status': 'CONFLICT', 'evidence': {'game_addition': {'receipt': RECEIPT, 'again': 'a' * 64}}}
    again_words = run_js("[t('modAgain')]", lang=lang)[0][0]
    assert RECEIPT['text'] in _screen(m, lang) and again_words in _screen(m, lang) and RECEIPT['text'] in ' '.join(_editor(m, lang))


def test_a_retry_that_was_refused_keeps_its_button():
    state = {'mod': {'id': 'm', 'status': 'READY_FOR_REVIEW', 'evidence': {'game_addition': {'proposal': 'b', 'again': 'a' * 64}}}}
    calls, mod = _page(('againOf', 'retryAddition'), state, "let n = 0; const api = async () => { if (n++) throw new Error('503'); return {}; }; retryAddition().then(() => console.log(JSON.stringify([calls, S.mod])));")
    assert mod['status'] == 'ERROR' and mod['sending'] is False and mod['evidence']['game_addition']['again'] == 'a' * 64          # the failed state draws againRow from it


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


# ---- many stages at once: what is played, and the sandbox's own limits ----------------------------------------------------------------------------------
def played_all(payload):
    """The sandbox's answer for a game whose every stage plays: it reads what to play where the script reads it."""
    asked = json.loads(payload['repository'][PP.ASK_FILE])
    got = {'trace': ran() if asked['trace'] else None, 'stages': [{'k': k, 'errors': [], 'loaded': True, 'used': True} for k in asked['stages']],
           'bot': [{'k': k, 'finished': True} for k in asked['bot']]}
    return {'returncode': 0, 'stdout': PP.PREFIX + json.dumps(got), 'stderr': ''}


def asked_of(box):
    return [json.loads(r['repository'][PP.ASK_FILE]) for r in box.requests]


def test_three_hundred_stages_are_asked_within_the_sandboxs_own_request_policy():
    """The real executor and its real policy (64 arguments): the list of stages is a file, and a run holds PER_RUN stages."""
    box = RealPolicySandbox(played_all)
    got = CG.stages_check({'index.html': 'x'}, box, trace=True, stages=list(range(297)), bot=list(range(297)), script=[[0, 'right', True]], save='{"a":"1"}')
    assert [r['k'] for r in got['stages']] == list(range(297)) and len(got['bot']) == 297 and got['trace'] is not None
    asked = asked_of(box)
    assert max(len(a['stages']) for a in asked) == PP.PER_RUN and sum(a['trace'] for a in asked) == 1 and [bool(a['bot']) for a in asked] == [True] + [False] * (len(asked) - 1)
    assert asked[0]['save'] == '{"a":"1"}' and all(r['profile'] == 'browser' for r in box.requests)


class Rewrites(Model):
    def complete_json(self, **kw):
        user = json.loads(kw['user'])
        if isinstance(user.get('stages_now'), list):
            return {'stages': [{**e['data'], 'door': 0.95} for e in user['stages_now']]}
        return super().complete_json(**kw)


def edits(*stages):
    return {**addition(), 'stage_changes': [{'stage': n, 'change': 'harder', 'quote': 'harder'} for n in stages]}


def grown(built, stages):
    _, out = approve(built, Model(plan=addition(stages=stages)), Bought())
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    return out.candidate_repository


def edited(repo, stages, monkeypatch, control=None):
    first = change(repo, 'harder', Rewrites(plan=edits(*stages)), Bought())
    box = RealPolicySandbox(played_all)
    monkeypatch.setattr(CG, 'stages_check', REAL_CHECK)
    model = Rewrites(plan=edits(*stages))
    e = engine(model, quiet, owner=True, art_plan=Bought().plans(model), control=control, sandbox=box)
    return taken(e, first.candidate_repository, mark_of(first)).propose(spec=SPEC, repository=first.candidate_repository, followup=mark_of(first)), box


def test_every_changed_stage_is_played_also_outside_the_sample_and_seventy_of_them_do_not_fail_after_the_work(built, flags, monkeypatch):
    no_browser(monkeypatch)
    repo = grown(built, 80)
    stages = list(range(5, 75))          # seventy stages: as arguments of a command they were refused after the model had written them all
    out, box = edited(repo, stages, monkeypatch)
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    played = {k for a in asked_of(box) for k in a['stages']}
    assert {n - 4 for n in stages} <= played, 'the game has three stages of its own: stage n is added stage n - 4 (from zero)'
    assert 8 in played and 8 not in PP.sample_of(80, 0)


def test_changed_stages_that_do_not_fit_the_time_are_named_and_the_others_are_delivered(built, flags, monkeypatch):
    no_browser(monkeypatch)
    repo = grown(built, 30)
    control = Clock(left=CG.PACK_RESERVE_S + CG.PACK_S + 30, portion=0)
    real = Clock.progress

    def slower(self):          # each written pack takes the time of a portion
        self.left -= CG.PACK_S
        real(self)
    monkeypatch.setattr(Clock, 'progress', slower)
    first = change(repo, 'harder', Rewrites(plan=edits(5, 15, 25)), Bought())
    model = Rewrites(plan=edits(5, 15, 25))
    out = run(first.candidate_repository, mark_of(first), model, Bought(), control=control)
    said = ' '.join(lines(out))
    assert out.status == 'ready_for_review' and 'Stages changed: [5]. Not changed: [15, 25]. The time of this run ended' in said, said


# ---- the moving backgrounds he already has --------------------------------------------------------------------------------------------------------------
def test_only_the_new_background_is_asked_as_video_never_the_loops_of_before(flags, monkeypatch):
    from omni_prod import game_motion as GM
    from tests.test_game_free_motion import build as with_video
    from tests.test_game_free_sprites import GAME
    _, _, before, fake = with_video(monkeypatch, bg=('a flag waves', None, 'smoke rises'))
    had = len(fake.calls)
    bought = Bought()
    real = bought.plans

    def plans(gateway):
        make = real(gateway)

        def with_studio(build_id, **kw):
            plan, journal = make(build_id, **kw)
            plan.video = 'studio'
            return plan, journal
        with_studio.purchases, with_studio.standing = make.purchases, make.standing
        return with_studio
    bought.plans = plans
    model = Model(plan=addition(backgrounds=[{'about': 'a harbour', 'moving': 'the sea moves'}]), code=GAME + '\n// a harbour', answer_extra=False)
    monkeypatch.setattr(CG, 'estimate', lambda *a, **k: {'total': Decimal('1'), 'lines': []})
    first = change(before, 'a harbour', model, bought)
    try:
        run(first.candidate_repository, mark_of(first), model, bought)
    except CG.Refused:
        pass          # the end of this build is not what is proved here
    new = [c['role'] if isinstance(c, dict) else c for c in fake.calls[had:]]
    stages = len(B.art_paths(before)['stages'])
    assert new == [GM._role_name('stage', stages, 'loop')], new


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
        self.rows, self.outbox, self.sent, self.marked, self.accepted = [], [], [], [], []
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
                route.accepted.append(mod)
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


@pytest.mark.parametrize('value', ['off', None])
def test_accepting_an_addition_where_the_flag_is_off_says_loudly_that_nothing_was_started(flags, monkeypatch, value):
    """The worker that wrote the proposal has the flag on, this web host does not (mutant M13): never accepted:true with nothing queued."""
    from fastapi import HTTPException
    monkeypatch.delenv('OMNI_GAME_CONTINUE') if value is None else monkeypatch.setenv('OMNI_GAME_CONTINUE', value)
    route = Route(monkeypatch, {'game_addition': {'proposal': 'b' * 64}})
    with pytest.raises(HTTPException) as said:
        route.accept()
    detail = said.value.detail
    assert said.value.status_code == 503 and detail['error'] == 'addition_not_started' and 'was not started' in detail['messages']['en'] and set(detail['messages']) == {'he', 'en', 'ar'}
    assert route.accepted == [] and route.rows == [] and route.outbox == [] and route.sent == [], 'the proposal stays as it was'
    other = Route(monkeypatch, {})          # an ordinary change is accepted as before
    assert other.accept()['accepted'] is True and other.accepted == ['mod_p'] and other.rows == []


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


# ---- the third review: the rights gate is before the money, and judges his own words with the real engine ----------------------------------------------
MARIO = 'add an enemy like Mario from Nintendo'
PLUMBER = {'role': 'plumber', 'kind': 'enemy', 'look': 'a plumber in a red cap', 'human': False}


class Judge(RightsEngine):
    """The real engine; it keeps what it was asked. `proof(n)`: the evidence that holds at the n-th question."""

    def __init__(self, proof=lambda n: False):
        self.asked, self.proof = [], proof

    def assess(self, prompt, **kw):
        self.asked.append(prompt)
        if self.proof(len(self.asked)):
            kw['evidence'] = [RightsEvidence(f'e-{k.value}', k, '*', 'license', 'all', verified=True) for k in RightKind]
        return super().assess(prompt, **kw)


def judged(repo, followup, model, bought, judge, asker='mod_judged'):
    e = engine(model, quiet, owner=True, art_plan=bought.plans(model))
    e.modification_id = asker
    taken(e, repo, followup).gates.rights = judge
    return e.propose(spec=SPEC, repository=repo, followup=followup)


@pytest.mark.parametrize('lang,words', [('he', 'לא נקנה דבר, כי הבקשה מזכירה'), ('en', 'nothing was bought, because the request mentions'), ('ar', 'لأن الطلب يذكر')])
def test_a_request_that_names_what_is_someone_elses_is_refused_before_the_estimate_in_plain_words(built, flags, monkeypatch, lang, words):
    monkeypatch.setattr(CG, 'estimate', lambda *a, **k: pytest.fail('an estimate was made'))
    repo, bought = {**built, B.NOTES_FILE: json.dumps({**json.loads(built[B.NOTES_FILE]), 'lang': lang})}, Bought()
    with pytest.raises(CG.Refused) as said:          # the plan itself is neutral: only his words say it
        change(repo, MARIO, Model(plan=addition(roles=[PLUMBER])), bought)
    assert words in str(said.value) and '"Mario from Nintendo"' in str(said.value) and bought.transport.calls == [] and not hasattr(said.value, 'addition_ending')
    assert worker_tasks.failure_code(said.value) == 'game_addition'


def test_a_look_the_plan_wrote_is_judged_too_and_a_comparison_in_it_is_not_a_name(built, flags):
    bought = Bought()
    for more in ({'roles': [{**PLUMBER, 'look': 'Mario, a plumber in a red cap'}]}, {'backgrounds': [{'about': 'the castle of Super Mario', 'moving': None}]}):
        with pytest.raises(CG.Refused) as said:
            change(built, 'add something new', Model(plan=addition(**more)), bought)
        assert 'in the plan we made the description of' in str(said.value) and '"mario"' in str(said.value) and 'in your own words' in str(said.value), str(said.value)
    assert bought.transport.calls == []
    assert change(built, 'add a ghost', Model(plan=addition(roles=[{**BEAR, 'role': 'ghost', 'look': 'a pale ghost with eyes like lanterns'}])), bought).status == 'ready_for_review'


def test_the_words_are_judged_again_before_the_first_purchase_and_the_same_plan_is_not_offered(built, flags):
    bought, model = Bought(), Model(plan=addition(roles=[PLUMBER]))
    first = judged(built, MARIO, model, bought, Judge(lambda n: True), asker='mod_licensed')          # a licence was there when he asked
    assert first.status == 'ready_for_review'
    for mark in (mark_of(first), CG.again_mark(digest(first))):          # and is gone when it is built, or asked for again
        with pytest.raises(CG.Refused) as said:
            judged(first.candidate_repository, mark, model, bought, Judge())
        assert 'Take it out' in str(said.value) and bought.transport.calls == [] and bought.journal.keys_with_prefix('') == set()
        assert 'again' not in getattr(said.value, 'addition_ending', {})


def test_the_gate_at_the_end_judges_his_words_and_a_rights_failure_offers_no_retry(built, flags):
    bought, model = Bought(), Model(plan=addition(roles=[PLUMBER]))
    first = judged(built, MARIO, model, bought, Judge(lambda n: True), asker='mod_licensed')
    judge = Judge(lambda n: not bought.transport.calls)          # the licence is withdrawn while it is built
    out = judged(first.candidate_repository, mark_of(first), model, bought, judge)
    assert judge.asked[0] == judge.asked[-1] == MARIO and 'more of the road' not in judge.asked
    got = out.to_evidence_dict()['game_addition']
    assert out.status == 'failed' and out.gates.blocking_gate == 'rights' and got['receipt']['items'] == ['plumber'] and 'again' not in got and 'Try again' not in got['receipt']['text']


# ---- a mark is never a request: its words are the ones of the change that asked ------------------------------------------------------------------------
def test_the_words_behind_a_mark_come_with_their_evidence_from_the_row_that_asked_and_from_no_other(built, flags):
    model, bought = Model(plan=addition(roles=[{**BEAR, 'quote': 'add an animal'}])), Bought()
    asked = CG.answered('add an animal', 'Question: which one?', 'a bear')          # a request that followed an answered question: the whole text of its row
    first = run(built, asked, model, bought, asker='mod_asked')
    repo = first.candidate_repository
    assert plan_in(repo)['asked_by'] == 'mod_asked' and plan_in(repo)['asked_text'] == CG.text_digest(asked) and digest(first) == CG.digest_of(plan_in(repo))
    item, other = {'id': 'recorded-for-these-words'}, {'id': 'a licence added later'}
    row = {'project_id': 'p', 'user_id': 'u', 'followup': asked, 'rights_evidence': [item]}
    for mark in (mark_of(first), CG.again_mark(digest(first))):
        request = {'project_id': 'p', 'user_id': 'u', 'followup': mark, 'rights_evidence': [other]}
        got = CG.the_request(request, repo, {'mod_asked': row}.__getitem__, owner=True)
        assert got == {**request, 'words': asked, 'rights_evidence': [item, other]}
        for wrong in ({**row, 'project_id': 'another'}, {**row, 'user_id': 'another'}, {**row, 'followup': asked + '!'}, {**row, 'followup': mark}, None):
            with pytest.raises(CG.Refused) as said:
                CG.the_request(request, repo, {} .__getitem__ if wrong is None else {'mod_asked': wrong}.__getitem__, owner=True)
            assert 'was not found' in str(said.value)
    plain = {'project_id': 'p', 'user_id': 'u', 'followup': 'make it faster', 'rights_evidence': [item]}
    assert CG.the_request(plain, repo, None, owner=False) == {**plain, 'words': 'make it faster'}
    offer = again(repo, digest(first), model, bought)          # the plan offered again still names the change that wrote the words
    assert {k: plan_in(offer.candidate_repository)[k] for k in ('asked_by', 'asked_text')} == {k: plan_in(repo)[k] for k in ('asked_by', 'asked_text')}
    with pytest.raises(CG.Refused):          # an engine that was given other words builds nothing
        e = engine(model, quiet, owner=True, art_plan=bought.plans(model), words='something else')
        e.propose(spec=SPEC, repository=repo, followup=mark_of(first))
    assert bought.transport.calls == []


def test_the_models_of_the_build_read_his_words_and_no_model_reads_a_mark(built, flags):
    bought, model = Bought(), Model(plan=addition(roles=[BEAR]))
    first = change(built, 'please add a brown bear that growls', model, bought)
    run(first.candidate_repository, mark_of(first), model, bought)
    last = model.calls[-1]
    assert last['change_request'].startswith('please add a brown bear that growls\n') and 'please add a brown bear that growls' in last['customer_request'] and len(model.calls) == 2
    assert '148ai-game-add' not in json.dumps(model.calls)


def test_the_model_that_writes_the_new_stages_reads_his_words(built, flags, monkeypatch):
    no_browser(monkeypatch)
    model, bought = Model(plan=addition(stages=3)), Bought()
    first = change(built, 'add three stages with the moon falling', model, bought)
    run(first.candidate_repository, mark_of(first), model, bought)
    packs = [c for c in model.calls if 'first_stage_number' in json.dumps(c, default=str)]
    assert packs and all('add three stages with the moon falling' in json.dumps(c, default=str) for c in packs)


def test_who_judges_the_descriptions_gets_the_state_of_the_addition_before_the_first_purchase(built, flags):
    bought, model, seen = Bought(), Model(plan=addition(roles=[BEAR])), []
    first = change(built, 'add a bear', model, bought)
    e = taken(engine(model, quiet, owner=True, art_plan=bought.plans(model)), first.candidate_repository, mark_of(first))

    class Watched:
        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def submit(self, req, *, idempotency_key):
            seen.append(req.constraints['prompt'])
            return self.inner.submit(req, idempotency_key=idempotency_key)

    def watch(state):
        assert bought.transport.calls == []
        state.art_plan.provider = Watched(state.art_plan.provider)
    e.watch_pictures = watch
    assert e.propose(spec=SPEC, repository=first.candidate_repository, followup=mark_of(first)).status == 'ready_for_review'
    assert len(seen) == len(bought.transport.calls) == 1 and 'bear' in seen[0]


@pytest.mark.parametrize('value', [None, 'off'])
def test_a_worker_with_the_flag_off_refuses_a_mark_and_reads_nothing(built, flags, monkeypatch, value):
    first = change(built, 'add a bear', Model(plan=addition(roles=[BEAR])), Bought())
    monkeypatch.delenv('OMNI_GAME_CONTINUE') if value is None else monkeypatch.setenv('OMNI_GAME_CONTINUE', value)
    for mark in (mark_of(first), CG.again_mark(digest(first))):
        with pytest.raises(CG.Refused) as said:
            CG.the_request({'project_id': 'p', 'user_id': 'u', 'followup': mark, 'rights_evidence': []}, first.candidate_repository, lambda _id: pytest.fail('a row was read'), owner=True)
        assert 'was not started' in str(said.value) and worker_tasks._addition_evidence(said.value)['game_addition']['again'] == digest(first)


# ---- a motion that would never be made -----------------------------------------------------------------------------------------------------------------
def with_a_studio(bought):
    real = bought.plans

    def plans(gateway):
        make = real(gateway)

        def with_studio(build_id, **kw):
            plan, journal = make(build_id, **kw)
            plan.video = 'studio'
            return plan, journal
        with_studio.purchases, with_studio.standing = make.purchases, make.standing
        return with_studio
    bought.plans = plans
    return bought


def video_game(monkeypatch, *leave_out):
    """A game built with video (the real builder), then without the clips named: they can be asked for."""
    from tests.test_game_free_motion import build as with_video
    _, _, repo, fake = with_video(monkeypatch)
    art, notes = json.loads(repo[B.ART_FILE]), json.loads(repo[B.NOTES_FILE])
    art['motions'] = [m for m in art['motions'] if m['motion'] not in leave_out]
    notes['generated_art']['motions'] = [m for m in notes['generated_art'].get('motions', []) if m['motion'] not in leave_out]
    monkeypatch.setattr(CG, 'estimate', lambda *a, **k: {'total': Decimal('1'), 'lines': []})
    return {**{p: c for p, c in repo.items() if not any(f'motion-pilot-{m}.' in p for m in leave_out)}, B.ART_FILE: json.dumps(art), B.NOTES_FILE: json.dumps(notes)}, fake


def test_a_motion_that_would_never_be_made_is_refused_or_named_before_he_approves(flags, monkeypatch):
    repo, _fake = video_game(monkeypatch, 'jump')
    for role, motion in (('pilot', 'special'), ('pilot', 'fall'), ('rock', 'walk'), ('rock', 'idle')):
        with pytest.raises(CG.Refused) as said:
            change(repo, 'a new motion', Model(plan=addition(motions=[{'role': role, 'motion': motion}])), Bought())
        assert f'not made for this kind of character or item: {role}/{motion}.' in str(said.value)
    out = change(repo, 'a jump and a fall', Model(plan=addition(motions=[{'role': 'pilot', 'motion': 'jump'}, {'role': 'pilot', 'motion': 'fall'}])), Bought())
    plan = plan_in(out.candidate_repository)
    assert plan['motions'] == [['pilot', 'jump']] and plan['never'] == [['pilot', 'fall']]
    assert 'the motions pilot/fall. They will not be made or paid for.' in ' '.join(lines(out))


def test_the_end_report_names_every_planned_motion_that_was_not_made(flags, monkeypatch):
    from tests.test_game_free_sprites import GAME
    repo, fake = video_game(monkeypatch, 'jump', 'win')
    fake.bad = {'jump': 'error', 'loop': 'error'}
    bought = with_a_studio(Bought())
    model = Model(plan=addition(motions=[{'role': 'pilot', 'motion': m} for m in ('jump', 'win')], backgrounds=[{'about': 'a harbour', 'moving': 'the sea moves'}]), code=GAME + '\n// more', answer_extra=False)
    first = change(repo, 'a jump, a cheer and a harbour', model, bought)
    said = ' '.join(lines(run(first.candidate_repository, mark_of(first), model, bought)))
    stage = len(B.art_paths(repo)['stages']) + 1
    assert f'were not made (the picture stands still instead): pilot/jump, stage-{stage}/moving.' in said, said
    monkeypatch.setattr('omni_prod.game_motion.draw_videos', lambda *a, **k: None)          # a video step that ends and reports nothing (no video tool on the machine)
    said = ' '.join(lines(run(first.candidate_repository, mark_of(first), model, with_a_studio(Bought()), asker='mod_2')))
    assert f'pilot/jump, pilot/win, stage-{stage}/moving.' in said, said


@pytest.mark.parametrize('lang', LANGS)
def test_an_addition_with_missing_pictures_shows_its_own_words(lang):
    m = {'status': 'FAILED', 'error_code': 'game_addition', 'error_message': 'Missing: The pictures owl are missing.', 'evidence': {}}
    assert 'The pictures owl are missing.' in _screen(m, lang) and 'Missing:' not in _screen(m, lang)
