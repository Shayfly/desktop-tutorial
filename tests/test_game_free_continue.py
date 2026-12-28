"""A customer continues a built game (OMNI_GAME_CONTINUE, game_free/continue_game.py and packs.py; the owner 2026-12-28). No browser, no paid call and no
network: the first build, the picture provider, its journal, the builder, the change road and the pack files are the real code; only the HTTP transport
(urlopen) and the model's answers are fakes, and the browser's stage check is replaced here (it runs for real in tests/test_game_free_packs_browser.py).
Mutations: tests/negative_controls/game_free_continue.json."""
from __future__ import annotations

import io
import itertools
import json
from decimal import Decimal

import pytest
from types import SimpleNamespace

from omni_prod.build_control import BuildCancelled

from omni_prod import game_studio_art as GA
from omni_prod.rights_ip import RightsEngine
from omni_prod.game_free import builder as B
from omni_prod.game_free import continue_game as CG
from omni_prod.game_free import edit as GE
from omni_prod.game_free import packs as PK
from omni_prod.game_free import packs_probe as PP
from omni_prod.game_free.flag import continue_enabled
from omni_prod.memory_adapters import MemoryArtifactStore
from tests.test_game_free_edit import OK_PROBE, SPEC, engine
from tests.test_game_free_sprites import ENV, OWNER, Durable, Transport, provider

HEAD = """Studio.game({ title: 'Road', lang: 'en', seed: 5, lives: 3,
  texts: { start: 'Walk right to the door of every stage', win: 'You crossed every stage', lose: 'You fell' },
  controls: { move: 'lr' },
"""
BODY = """  update: function (g, dt, input) { var s = g.state, stage = stageOf(g, s.level); if (!stage) return; g.play = { x: 0, y: 0, w: g.W, h: g.H };
    s.p.x = g.clamp(s.p.x + input.x * 900 * dt, 20, g.W - 20);
    if (s.p.x >= g.W * stage.door) { g.addScore(10); s.level += 1; s.p.x = 40; g.save('save', { level: s.level }); if (s.level >= total()) g.win(); } },
  draw: function (g, c) { var stage = stageOf(g, g.state.level); c.clearRect(0, 0, g.W, g.H); if (!stage) return; var im = g.stage(stage.background); if (im) c.drawImage(im, 0, 0, g.W, g.H);
    g.drawSprite(c, 'bat', g.W * stage.enemy, g.H * 0.8, 80, {}, null); g.drawSprite(c, 'pilot', g.state.p.x, g.H * 0.8, 90, {}, null); }
});
"""
BUILTIN = "var BUILT = [{ background: 0, door: 0.8, enemy: 0.5 }, { background: 0, door: 0.85, enemy: 0.6 }, { background: 0, door: 0.9, enemy: 0.4 }];\n"
INIT = "  init: function (g) { var s = g.state; s.level = g.load('save', { level: 0 }).level; %ss.p = { x: 40 }; g.track(s.p, ['x']); },\n"
OLD_GAME = (BUILTIN + "function total() { return 3; }\nfunction stageOf(g, i) { return BUILT[Math.min(i, 2)]; }\n" + HEAD + INIT % '' + BODY)
NEW_GAME = (BUILTIN + "function total() { return 3 + Packs.count(); }\nfunction stageOf(g, i) { return i < 3 ? BUILT[i] : Packs.get(i - 3); }\n" + HEAD
            + INIT % "if (Packs.start() !== null) s.level = 3 + Packs.start(); " + BODY)
SPRITES = [{'role': 'pilot', 'kind': 'hero', 'look': 'a girl pilot in an orange suit'}, {'role': 'bat', 'kind': 'enemy', 'look': 'a purple bat'}]
EXAMPLE = {'background': 0, 'door': 0.8, 'enemy': 0.5}
FORMAT = 'background: picture index; door: 0.5-0.95 of the width; enemy: 0.1-0.9 of the width'


def stage_data(n, background=0):
    return [{'background': background, 'door': 0.8 + (i % 3) * 0.05, 'enemy': 0.2 + (i % 5) * 0.1} for i in range(n)]


class Model:
    """The model: answers by what it is asked. `plan` is its addition, `code` the game it returns when asked to change the code."""

    def __init__(self, plan=None, code=NEW_GAME, answer_extra=True, fail_stages_after=None):
        self.plan, self.code, self.answer_extra, self.calls, self.fail_after, self.portions = plan, code, answer_extra, [], fail_stages_after, 0

    def complete(self, **kw):
        return kw.get('user', '')

    def complete_json(self, **kw):
        user = json.loads(kw['user'])
        self.calls.append(user)
        if 'stage_format' in user:
            if self.fail_after is not None and self.portions >= self.fail_after:
                raise RuntimeError('the model is busy')
            self.portions += 1
            return {'stages': stage_data(user['count'], user['backgrounds'] - 1)}
        if 'ADDITIONS.' in user['instruction'] and self.plan is not None and 'approved' not in user['instruction']:
            said = user['change_request']          # a model that quotes: whatever the plan does not quote itself is the whole message
            plan = json.loads(json.dumps(self.plan))
            for key in ('backgrounds', 'roles', 'motions'):
                for item in plan.get(key) or []:
                    if isinstance(item, dict):
                        item.setdefault('quote', said)
            if plan.get('new_stages'):
                plan.setdefault('stages_quote', said)
            return {'addition': plan}
        extra = {'builtin_stages': 3, 'stage_format': FORMAT, 'stage_example': EXAMPLE} if self.answer_extra else {}
        return {'title': 't', 'lang': 'en', 'design_notes': 'n', 'code': self.code, 'sprites': SPRITES, **extra}


def addition(stages=0, backgrounds=(), roles=(), motions=(), now=3):
    return {'summary': 'more of the road', 'new_stages': stages, 'stages_now': now, 'backgrounds': list(backgrounds), 'roles': list(roles), 'motions': list(motions)}


BEAR = {'role': 'bear', 'kind': 'enemy', 'look': 'a brown bear', 'human': False}


def first_build(transport=None) -> dict:
    """A version exactly as the builder writes it: game.js, the page, the design notes and the pictures the (fake-transport) provider drew."""
    class G:
        def complete_json(self, **kw):
            return {'title': 't', 'lang': 'en', 'design_notes': 'n', 'code': OLD_GAME, 'sprites': SPRITES}
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(transport or Transport()), lambda x: x))
    s.request, s.owner = 'a road game', True
    return {f.path: f.content for f in B.FreeGenerator(G(), s).generate(None)}


@pytest.fixture(scope='module')
def built():
    return first_build()


@pytest.fixture
def flags(monkeypatch):
    for k, v in {**ENV, 'OMNI_GAME_CONTINUE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}.items():
        monkeypatch.setenv(k, v)


class Bought:
    """The addition's art road: the real art_plans, the real provider and one durable journal across attempts; only urlopen is a fake."""

    def __init__(self, fail_on=()):
        self.transport, self.journal, self.store = Transport(fail_on=fail_on), Durable(), MemoryArtifactStore()
        self.standing = {}          # {journal: statuses of the changes that built it}; the real query runs in tests/test_game_free_continue_pg.py

    def plans(self, gateway):
        return CG.art_plans(gateway, account_id=OWNER, rows=lambda: self.journal, store=self.store, urlopen=self.transport,
                            standing=lambda build_id: set(self.standing.get(build_id, ())))


CHANGES = itertools.count(1)
ROWS: dict = {}          # {change id: its row}, as modification_requests keeps them


def row_of(modification_id):
    return ROWS[modification_id]          # KeyError for a change that is not there, as PostgresModificationRepository.get_request


def taken(e, repo, followup):
    """What the worker does with a row before the engine sees it: it is kept, and the words behind a mark are read from the change that asked (the real the_request)."""
    ROWS[e.modification_id] = row = {'project_id': 'p', 'user_id': OWNER, 'followup': followup, 'rights_evidence': []}
    e.gates.rights = RightsEngine()          # the real one: a permissive double hid that it judged after the pictures were bought
    if CG.enabled(e.owner):
        e.words = CG.the_request(row, repo, row_of, owner=e.owner)['words']
    return e


def change(repo, followup, model, bought=None, probe=lambda page, files=None: OK_PROBE):
    e = engine(model, probe, owner=True, art_plan=None if bought is None else bought.plans(model))
    e.modification_id = f'mod_change_{next(CHANGES)}'          # every change has its own id, as on the server
    return taken(e, repo, followup).propose(spec=SPEC, repository=repo, followup=followup)


def ran(x=1, score=0, **more):
    """What the trace run of a game records (packs_probe.TRACE_JS)."""
    return {'rows': [{'v': [{'x': x}], 'score': score, 'lives': 3, 'status': 'playing'}], 'controls': {'move': 'lr'}, 'save': '{"save":"{\\"level\\":1}"}', 'won': True, 'resume': None, **more}


def no_browser(monkeypatch, runs=None):
    def check(files, sandbox, *, trace, stages, bot=(), script=(), save=None):
        if runs is not None:
            runs.append({'trace': trace, 'stages': stages, 'bot': list(bot)})
        return {'trace': ran(), 'stages': [{'k': k, 'errors': [], 'loaded': True, 'used': True} for k in stages],
                'bot': [{'k': k, 'finished': k % 2 == 0} for k in bot]}
    monkeypatch.setattr(CG, 'stages_check', check)


def approve(repo, model, bought):
    """Both steps: ask, accept the proposal (its repository becomes the version), and send the mark of its plan."""
    first = change(repo, 'add to the game', model, bought)
    assert first.status == 'ready_for_review', first.to_evidence_dict()
    digest = first.to_evidence_dict()['game_addition']['proposal']
    return first, change(first.candidate_repository, f'[[148ai-game-add:{digest}]]', model, bought)


def assets(repo):
    return {p: c for p, c in repo.items() if p.startswith('assets/')}


# ---- the flag -------------------------------------------------------------------------------------------------------------------------------------------
def test_off_by_default_owner_only_and_an_unknown_value_raises():
    assert continue_enabled(True, {}) is False
    assert continue_enabled(True, {'OMNI_GAME_CONTINUE': 'owner'}) is True and continue_enabled(False, {'OMNI_GAME_CONTINUE': 'owner'}) is False
    with pytest.raises(ValueError):
        continue_enabled(True, {'OMNI_GAME_CONTINUE': 'all'})


def test_off_the_model_is_asked_exactly_as_before_and_a_mark_reaches_no_model(built, monkeypatch):
    model = Model(plan=addition(stages=3))
    out = change(built, 'make it faster', model)
    assert len(model.calls) == 1 and model.calls[0]['instruction'].startswith(GE.EDIT) and 'ADDITIONS' not in model.calls[0]['instruction']
    assert CG.FILE not in out.candidate_repository and 'game_addition' not in out.to_evidence_dict()
    for mark in (CG.mark('a' * 64), CG.again_mark('a' * 64)):
        with pytest.raises(CG.Refused):
            change(built, mark, model)
    assert len(model.calls) == 1


def test_a_plain_fix_is_the_road_of_before_one_call_and_nothing_bought(built, flags):
    model, bought = Model(code=OLD_GAME.replace('You fell', 'Try again')), Bought()
    out = change(built, 'say Try again when I lose', model, bought)
    assert out.status == 'ready_for_review' and len(model.calls) == 1 and bought.transport.calls == []
    assert CG.FILE not in out.candidate_repository and assets(out.candidate_repository) == assets(built)


# ---- step 1: the proposal ----------------------------------------------------------------------------------------------------------------------------------
def test_the_proposal_buys_nothing_says_the_estimate_and_changes_nothing_of_the_game(built, flags):
    model, bought = Model(plan=addition(stages=3, backgrounds=[{'about': 'a night forest', 'moving': None}], roles=[BEAR])), Bought()
    out = change(built, 'add three stages in a night forest with a bear', model, bought)
    assert out.status == 'ready_for_review' and out.billable is False and bought.transport.calls == [] and len(model.calls) == 1
    assert {p: c for p, c in out.candidate_repository.items() if p != CG.FILE} == built
    lines = ' '.join(out.to_evidence_dict()['game_addition']['lines'])
    assert 'הערכה' in lines and '0.0672 USD' in lines          # one background and one enemy at 0.0336
    from omni_prod.customer_views import strip_internal_economics
    assert strip_internal_economics(out.to_evidence_dict())['game_addition'] == out.to_evidence_dict()['game_addition']


def test_more_stages_than_a_game_holds_is_said_and_nothing_is_bought(built, flags):
    bought = Bought()
    with pytest.raises(CG.Refused) as said:
        change(built, 'add 298 stages', Model(plan=addition(stages=298)), bought)
    assert '297 more can be added' in str(said.value) and bought.transport.calls == []
    assert change(built, 'add 297 stages', Model(plan=addition(stages=297)), bought).status == 'ready_for_review'


def test_an_addition_that_does_not_fit_the_files_is_refused_before_anything_is_bought(built, flags, monkeypatch):
    monkeypatch.setenv('OMNI_GAME_REPO_CHARS', 'off')
    bought = Bought()
    forests = [{'about': f'forest {i}', 'moving': None} for i in range(20)]
    with pytest.raises(CG.Refused) as said:
        change(built, 'twenty new places', Model(plan=addition(stages=20, backgrounds=forests)), bought)
    assert 'nearly full' in str(said.value) and bought.transport.calls == []


def test_a_role_that_exists_is_not_bought_again(built, flags):
    bought = Bought()
    with pytest.raises(CG.Refused) as said:
        change(built, 'add a bat', Model(plan=addition(roles=[{'role': 'bat', 'kind': 'enemy', 'look': 'a bat'}])), bought)
    assert 'already exists' in str(said.value) and bought.transport.calls == []


def test_the_comparison_with_the_old_game_is_not_repeated_after_the_stages_are_written(built, flags, monkeypatch):
    def check(files, sandbox, *, trace, stages, bot=(), script=(), save=None):          # with its new stages the game no longer ends where the old one did
        later = any(p.startswith('packs/') for p in files)
        return {'trace': ran(x=2 if later else 1) if trace else None,
                'stages': [{'k': k, 'errors': [], 'loaded': True, 'used': True} for k in stages]}
    monkeypatch.setattr(CG, 'stages_check', check)
    _, out = approve(built, Model(plan=addition(stages=3)), Bought())
    assert out.status == 'ready_for_review', out.to_evidence_dict()


# ---- a stage that is data is changed by its pack alone --------------------------------------------------------------------------------------------------
class Editing(Model):
    """A model that also rewrites stages of a pack: harder, another background, or nothing at all (`same`)."""

    def __init__(self, *, edits, same=False, **kw):
        super().__init__(**kw)
        self.edits, self.same, self.asked_edits = edits, same, []

    def complete_json(self, **kw):
        user = json.loads(kw['user'])
        if 'stages_now' in user and isinstance(user['stages_now'], list):
            self.calls.append(user)
            self.asked_edits.append(user)
            new = [dict(e['data']) if self.same else {**e['data'], 'door': 0.95, 'background': user['backgrounds'] - 1} for e in user['stages_now']]
            return {'stages': new}
        return super().complete_json(**kw)


def changes(*stages, **more):
    return {**addition(), 'stage_changes': [{'stage': n, 'change': f'make stage {n} harder', 'quote': f'stage {n}'} for n in stages], **more}


def grown(built, stages=25):
    _, out = approve(built, Model(plan=addition(stages=stages)), Bought())
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    return out.candidate_repository


def test_a_change_of_a_stage_in_a_pack_rewrites_that_pack_alone(built, flags, monkeypatch):
    no_browser(monkeypatch)
    v2 = grown(built)
    model, bought = Editing(edits=[5, 16], plan=changes(5, 16), code='NOT USED'), Bought()
    first = change(v2, 'make stage 5 harder and also stage 16', model, bought)
    lines = ' '.join(first.to_evidence_dict()['game_addition']['lines'])
    assert first.status == 'ready_for_review' and 'Stages that will change: 5: make stage 5 harder' in lines and len(model.calls) == 1
    out = change(first.candidate_repository, f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]", model, bought)
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    v3 = out.candidate_repository
    assert {p for p in v3 if v3[p] != v2.get(p)} == {'packs/pack-00001.js', 'packs/pack-00002.js', CG.FILE} and bought.transport.calls == []
    index = PK.read(v3)
    for path in ('packs/pack-00001.js', 'packs/pack-00002.js'):
        before, after = PK.data_of(v2, path), PK.data_of(v3, path)
        differ = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        assert differ == [PK.at(index, 5)[1]] if path.endswith('1.js') else differ == [PK.at(index, 16)[1]], (path, differ)
    assert 'Stages changed: [5, 16]' in ' '.join(out.to_evidence_dict()['game_addition']['lines'])


def test_a_new_background_for_one_stage_is_bought_and_only_that_stage_uses_it(built, flags, monkeypatch):
    no_browser(monkeypatch)
    v2 = grown(built)
    plan = changes(7, backgrounds=[{'about': 'snow', 'moving': None}])
    plan['backgrounds'][0]['quote'] = 'stage 7'
    model, bought = Editing(edits=[7], plan=plan), Bought()
    first = change(v2, 'put snow behind stage 7', model, bought)
    out = change(first.candidate_repository, f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]", model, bought)
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    v3 = out.candidate_repository
    assert len(bought.transport.calls) == 1 and set(assets(v2).items()) <= set(assets(v3).items()) and len(assets(v3)) == len(assets(v2)) + 1
    index = PK.read(v3)
    pack, i = PK.at(index, 7)
    assert PK.data_of(v3, index['packs'][pack]['path'])[i]['background'] == len(B.art_paths(v3)['stages']) - 1
    assert v3['packs/pack-00002.js'] == v2['packs/pack-00002.js']


def test_a_stage_that_stays_as_it_was_is_not_delivered_as_changed(built, flags, monkeypatch):
    no_browser(monkeypatch)
    v2 = grown(built, stages=5)
    model = Editing(edits=[5], same=True, plan=changes(5))
    first = change(v2, 'make stage 5 harder', model, Bought())
    with pytest.raises(CG.Refused) as said:
        change(first.candidate_repository, f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]", model, Bought())
    assert 'could not be changed' in str(said.value) and len(model.asked_edits) == 2


def test_a_stage_that_the_code_holds_is_changed_as_code_and_a_stage_that_is_not_there_is_asked_about(built, flags, monkeypatch):
    no_browser(monkeypatch)
    v2 = grown(built, stages=5)
    model = Editing(edits=[2], plan=changes(2), code=NEW_GAME.replace('You fell', 'Harder'))
    out = change(v2, 'make stage 2 harder', model, Bought())
    assert CG.FILE not in {p for p in out.candidate_repository if out.candidate_repository[p] != v2.get(p)} and model.asked_edits == []
    assert out.candidate_repository[B.CODE_FILE] != v2[B.CODE_FILE]
    with pytest.raises(CG.Question) as asked:
        change(v2, 'change stage 99', Model(plan=changes(99)), Bought())
    assert 'no stage 99' in str(asked.value)


# ---- the money and the stop -----------------------------------------------------------------------------------------------------------------------------
class Stopper:
    """A change's control: says stop from the `at`-th purchase check on."""

    def __init__(self, at=10 ** 9):
        self.at, self.asked, self.lines = at, 0, []

    def checkpoint(self):
        self.asked += 1
        if self.asked >= self.at:
            raise BuildCancelled('stopped by its owner')

    def log(self, kind, message):
        self.lines.append(message)

    def time_left(self):
        return 10 ** 6


def approved(built, model, bought, control=None, followup='add to the game'):
    first = change(built, followup, model, bought)
    e = engine(model, lambda page, files=None: OK_PROBE, owner=True, art_plan=bought.plans(model), control=control)
    mark = f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]"
    return first, lambda: taken(e, first.candidate_repository, mark).propose(spec=SPEC, repository=first.candidate_repository, followup=mark)


THREE = addition(backgrounds=[{'about': f'forest {i}', 'moving': None} for i in range(3)])


def test_the_stop_is_asked_before_every_purchase(built, flags, monkeypatch):
    no_browser(monkeypatch)
    whole, control = Bought(), Stopper()
    _, build = approved(built, Model(plan=THREE), whole, control)
    assert build().status == 'ready_for_review'
    pictures = len(whole.transport.calls)
    assert pictures >= 3 and control.asked > pictures
    bought = Bought()
    control = Stopper()
    _, build = approved(built, Model(plan=THREE), bought, control)
    real = bought.transport
    def after_first(req, **kw):
        control.at = control.asked + 1          # the owner presses stop while the first picture is made
        return real(req, **kw)
    plans = CG.art_plans(Model(plan=THREE), account_id=OWNER, rows=lambda: bought.journal, store=bought.store, urlopen=after_first, standing=lambda build_id: set())
    e = engine(Model(plan=THREE), lambda page, files=None: OK_PROBE, owner=True, art_plan=plans, control=control)
    first = change(built, 'add to the game', Model(plan=THREE), bought)
    with pytest.raises(BuildCancelled):
        mark = f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]"
        taken(e, first.candidate_repository, mark).propose(spec=SPEC, repository=first.candidate_repository, followup=mark)
    assert len(real.calls) == 1, 'not one request after the stop'


def test_the_accepted_total_is_the_most_that_is_spent(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    model = Model(plan=THREE)
    first = change(built, 'add three places', model, bought)
    record = json.loads(first.candidate_repository[CG.FILE])
    total = Decimal(record['plan']['limit_usd'])
    record['plan']['limit_usd'] = str(total / 3)          # as if he had accepted a third of it
    record['digest'] = CG.digest_of(record['plan'])
    repo = {**first.candidate_repository, CG.FILE: json.dumps(record)}
    with pytest.raises(CG.Refused) as said:
        change(repo, f"[[148ai-game-add:{record['digest']}]]", model, bought)
    assert len(bought.transport.calls) == 1 and 'pictures are missing' in str(said.value)


def test_progress_is_said_stage_by_stage(built, flags, monkeypatch):
    no_browser(monkeypatch)
    control = Stopper()
    _, build = approved(built, Model(plan=addition(stages=25)), Bought(), control)
    assert build().status == 'ready_for_review'
    assert [x for x in control.lines if 'written' in x] == ['Stage 10 of 25 written', 'Stage 20 of 25 written', 'Stage 25 of 25 written']


def test_a_clip_is_gated_like_a_picture_and_the_workers_change_is_given_its_control(built, flags, monkeypatch):
    from omni_prod import game_video as GV, worker_tasks
    journal = GV.budget_journal(Durable(), build_id='gadd-x', env=ENV, picture_cap=40, cap_usd=Decimal('1'), kind=CG.AdditionJournal)
    control = Stopper(at=1)
    journal.stop = control.checkpoint
    with pytest.raises(BuildCancelled):
        journal.begin_priced(GV.video_prefix('gadd-x') + 'bear:walk', provider='venice_video', usd=Decimal('0.15'))
    assert journal.keys_with_prefix('gadd-x:') == set()
    monkeypatch.setenv('OMNI_GAME_FREE_EDIT', 'owner')
    control = Stopper()
    got = worker_tasks.game_edit_engine_for(repository=built, request={'followup': 'add a bear', 'user_id': OWNER}, gateway=Model(), modification_id='m', control=control,
                                            quality_fn=None, security_fn=None, rights_engine=None, min_quality=80)
    assert got.control is control and got.art_plan is not None


def test_two_additions_that_leave_the_code_alone_are_two_journals_and_a_second_attempt_is_one(built, flags):
    packed = {**built, PK.INDEX: PK.index_text(PK.new_index(3, FORMAT, EXAMPLE))}
    grown_ = PK.add(packed, PK.read(packed), [stage_data(1)])[0]
    none = {'asked_by': 'mod_a', 'backgrounds': [], 'roles': [], 'motions': []}
    assert CG.addition_id(packed, none) == CG.addition_id(dict(packed), none) and CG.addition_id(grown_, none) != CG.addition_id(packed, none)
    assert CG.addition_id(packed, {**none, 'asked_by': 'mod_b'}) != CG.addition_id(packed, none), 'the same words asked again are another purchase'


def test_an_addition_keeps_the_action_buttons_of_the_game(built, flags, monkeypatch):
    """Release games 1: the buttons the customer asked for stay, also on a version that adds to the game (the change road)."""
    no_browser(monkeypatch)
    monkeypatch.setenv('OMNI_GAME_BUTTONS', 'owner')
    notes = {**json.loads(built[B.NOTES_FILE]), 'action_buttons': {'actions': [{'action': 'jump', 'quote': 'jump'}]}}
    repo = {**built, B.NOTES_FILE: json.dumps(notes), B.PAGE_FILE: built[B.PAGE_FILE] + B.BUTTONS_MARK}
    _, out = approve(repo, Model(plan=addition(stages=3)), Bought())
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    assert json.loads(out.candidate_repository[B.NOTES_FILE])['action_buttons'] == notes['action_buttons']
    assert B.BUTTONS_MARK in out.candidate_repository[B.PAGE_FILE]


def test_the_screen_shows_a_question_as_a_question_and_not_as_a_failed_change():
    from tests.test_modification_failure_words import LANGS, run_js
    for lang in LANGS:
        m = {'status': 'FAILED', 'error_code': 'game_question', 'error_message': 'Question: How many stages?', 'evidence': {}}
        view, errors = run_js(f'modOutcomeView({json.dumps(m)})', lang=lang)
        assert view['question'] is True and view['text'] == 'How many stages?' and not errors
        other, _ = run_js(f'modOutcomeView({json.dumps({**m, "error_code": "game_addition", "error_message": "Refused: no room"})})', lang=lang)
        assert 'question' not in other and 'no room' in other['text']
        words, _ = run_js("[t('modAsks'), t('modAskedAbout'), t('modAnswerHint')(t('modifySend'))]", lang=lang)
        assert all(w and 'undefined' not in w for w in words)


# ---- a question ------------------------------------------------------------------------------------------------------------------------------------------
def test_a_question_is_answered_by_the_next_message_and_nothing_he_wrote_is_lost(built, flags):
    both = CG.answered('add stages and a bear', 'Question: How many stages?', 'three')
    assert CG.own_words(both) == 'add stages and a bear\nthree'
    plan = says(3, quote='three', roles=[('bear', 'a bear')])
    out = change(built, both, Model(plan=plan), Bought())
    assert out.status == 'ready_for_review' and json.loads(out.candidate_repository[CG.FILE])['plan']['new_stages'] == 3
    with pytest.raises(CG.Question):          # the question's own words are ours, not his: no quote may be taken from them
        change(built, both, Model(plan=says(3, quote='How many stages?')), Bought())


def test_the_next_change_after_a_question_is_joined_with_it_on_the_server(flags, monkeypatch):
    from omni_prod import investor_app, worker_tasks
    from omni_prod.pricing import OWNER_ACCOUNT_ID
    monkeypatch.setenv('OMNI_GAME_CONTINUE', 'owner')
    assert worker_tasks.failure_code(CG.Question('How many?')) == 'game_question' and worker_tasks.failure_code(CG.Refused('no')) == 'game_addition'

    class Mods:
        row = SimpleNamespace(id='mod_q', status='FAILED', error_code='game_question', error_message='Question: How many?', source_version_id='v1')

        def latest_for_project(self, key):
            return self.row

        def get_request(self, mid):
            return {'followup': 'add stages'}
    mods = Mods()
    joined = investor_app._answering(mods, 'k', OWNER_ACCOUNT_ID, 'v1', 'three')
    assert joined == CG.answered('add stages', 'How many?', 'three') and 'add stages' in joined
    assert investor_app._answering(mods, 'k', OWNER_ACCOUNT_ID, 'v2', 'three') == 'three'          # another version: nothing joined
    assert investor_app._answering(mods, 'k', 'usr_other', 'v1', 'three') == 'three'
    monkeypatch.setenv('OMNI_GAME_CONTINUE', 'off')
    assert investor_app._answering(mods, 'k', OWNER_ACCOUNT_ID, 'v1', 'three') == 'three'


# ---- what he means is the model's answer, held to his own words ------------------------------------------------------------------------------------------
def says(stages=0, roles=(), backgrounds=(), other=(), quote=None, question=None):
    """One scripted answer of the model: (kind of thing, the words it quotes)."""
    if question:
        return {'question': question}
    plan = addition(stages=stages, roles=[{**BEAR, 'role': r, 'quote': q} for r, q in roles], backgrounds=[{'about': 'x', 'moving': None, 'quote': q} for q in backgrounds])
    return {**plan, 'other_changes': list(other), **({'stages_quote': quote} if quote else {})}


PLAIN = None          # the model returns the changed game: not an addition
SENTENCES = [
    ('תוסיף עוד שלושה שלבים', says(3, quote='עוד שלושה שלבים'), 'proposal'),
    ('אני רוצה להמשיך את המשחק עם שלבים 4, 5 ו-6', says(3, quote='שלבים 4, 5 ו-6'), 'proposal'),
    ('תוסיף דוב כאויב', says(roles=[('bear', 'דוב כאויב')]), 'proposal'),
    ('add two more levels', says(2, quote='two more levels'), 'proposal'),
    ('can you add a bear enemy?', says(roles=[('bear', 'a bear enemy')]), 'proposal'),
    ('תוסיף רקע של יער בלילה', says(backgrounds=['רקע של יער בלילה']), 'proposal'),
    ('תעשה את שלב 2 יותר קשה', PLAIN, 'plain'),
    ('make stage 2 harder', PLAIN, 'plain'),
    ('אל תוסיף שלבים, רק תתקן את הקפיצה', PLAIN, 'plain'),
    ("don't add any more enemies, just slow them down", PLAIN, 'plain'),
    ('כמה שלבים אפשר להוסיף?', PLAIN, 'plain'),
    ('how much would three more stages cost?', says(question='Do you want me to add the three stages now?'), 'question'),
    ('תוריד את האויב בשלב 3 ותוסיף אחד בשלב 4', PLAIN, 'plain'),
    ('remove the enemy in stage 3 and add one in 4', PLAIN, 'plain'),
    ('תוסיף עוד שלבים', says(question='כמה שלבים להוסיף?'), 'question'),
    ('more stuff please', says(question='What should be added, and how many?'), 'question'),
    ('תוסיף שני שלבים וגם תעשה את שלב 1 יותר מהיר', says(2, quote='שני שלבים', other=['תעשה את שלב 1 יותר מהיר']), 'proposal+also'),
    ('add a bear, fix the jump and change the title color', says(roles=[('bear', 'add a bear')], other=['fix the jump', 'change the title color']), 'proposal+also'),
    ('תוסיף דוב, ינשוף ושלושה שלבים, ותקטין את הניקוד', says(3, roles=[('bear', 'דוב'), ('owl', 'ינשוף')], quote='ושלושה שלבים', other=['ותקטין את הניקוד']), 'proposal+also'),
    ('add 3 stages. also make the hero faster. also no sound', says(3, quote='add 3 stages', other=['make the hero faster', 'no sound']), 'proposal+also'),
    ('the music is too loud', PLAIN, 'plain'),
    ('למה אין שלב 4?', PLAIN, 'plain'),
    ('I liked stage 3, keep it as it is', PLAIN, 'plain'),
    ('אני לא רוצה עוד דמויות', PLAIN, 'plain'),
    ('תוסיף   שלב\nאחד', says(1, quote='שלב אחד'), 'proposal'),
    ('add one level with a boss', says(1, quote='one level', roles=[('giant', 'a boss')]), 'proposal'),
    # the model quotes words he never wrote: nothing is offered, he is asked once
    ('תעשה את שלב 2 יותר קשה', says(1, quote='תוסיף שלב'), 'question'),
    ('make it prettier', says(roles=[('bear', 'add a bear')]), 'question'),
    ('add a bear', says(roles=[('bear', 'add a bear')], other=['and ten stages']), 'question'),
    ('תוסיף שלבים', says(2, quote='add stages'), 'question'),          # a translated quote is not his words
    # "addition" with nothing new in it is a change
    ('put one more of the bats in stage 2', says(other=['one more of the bats in stage 2']), 'plain'),
]


@pytest.mark.parametrize('sentence,reply,expected', SENTENCES, ids=[f'{i:02d}-{e}' for i, (_s, _r, e) in enumerate(SENTENCES)])
def test_what_is_offered_follows_the_models_answer_held_to_his_own_words(built, flags, sentence, reply, expected):
    """A scripted model: this proves what the CODE does with each answer, not that a real model understands the sentence."""
    model, bought = Model(plan=reply, code=OLD_GAME.replace('You fell', 'Changed')), Bought()
    if expected == 'question':
        with pytest.raises(CG.Refused) as asked:
            change(built, sentence, model, bought)
        assert '?' in str(asked.value) and len(model.calls) == 1
    elif expected == 'plain':
        out = change(built, sentence, model, bought)
        assert out.status == 'ready_for_review' and CG.FILE not in out.candidate_repository
    else:
        out = change(built, sentence, model, bought)
        plan = json.loads(out.candidate_repository[CG.FILE])['plan']
        assert plan['new_stages'] == reply['new_stages'] and [r['role'] for r in plan['roles']] == [r['role'] for r in reply['roles']]
        assert plan['also'] == reply['other_changes'] and bool(plan['also']) == (expected == 'proposal+also')
        lines = ' '.join(out.to_evidence_dict()['game_addition']['lines'])
        assert all(q in lines for q in plan['also'])
    assert bought.transport.calls == []


def test_the_other_things_of_his_message_are_made_after_the_approval(built, flags, monkeypatch):
    no_browser(monkeypatch)
    plan = {**addition(stages=2), 'other_changes': ['make the hero faster']}
    model = Model(plan=plan)
    bought = Bought()
    first = change(built, 'add 2 stages and make the hero faster', model, bought)
    out = change(first.candidate_repository, f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]", model, bought)
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    also = [c for c in model.calls if c.get('change_request') == 'make the hero faster']
    assert also and 'His words' in also[0]['instruction']


# ---- step 2: only the new art, then the stages --------------------------------------------------------------------------------------------------------------
def test_an_approved_enemy_buys_one_picture_and_every_file_of_before_stays_byte_for_byte(built, flags, monkeypatch):
    no_browser(monkeypatch)
    model, bought = Model(plan=addition(roles=[BEAR]), code=NEW_GAME.replace("g.drawSprite(c, 'bat'", "g.drawSprite(c, 'bear', 5, 5, 5, {}, null); g.drawSprite(c, 'bat'"),
                          answer_extra=False), Bought()
    _, out = approve(built, model, bought)
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    after = out.candidate_repository
    assert len(bought.transport.calls) == 1
    assert {p: c for p, c in assets(after).items() if p in assets(built)} == assets(built)
    assert set(assets(after)) - set(assets(built)) == {'assets/148ai-sprite-bear.png'}
    rows = {r['role']: r for r in json.loads(after[B.ART_FILE])['roles']}
    assert rows['bat'] == {r['role']: r for r in json.loads(built[B.ART_FILE])['roles']}['bat'] and rows['bear']['path']
    assert not PK.read(after)


def test_the_first_stages_change_the_code_once_and_every_later_addition_writes_only_its_pack(built, flags, monkeypatch):
    runs = []
    no_browser(monkeypatch, runs)
    model, bought = Model(plan=addition(stages=25, backgrounds=[{'about': 'a night forest', 'moving': None}])), Bought()
    _, out = approve(built, model, bought)
    assert out.status == 'ready_for_review', out.to_evidence_dict()
    v2 = out.candidate_repository
    assert PK.total(v2) == 28 and [p['count'] for p in PK.read(v2)['packs']] == [10, 10, 5] and len(bought.transport.calls) == 1
    assert v2[B.CODE_FILE] == NEW_GAME and '"packs/pack-00001.js", 10' in v2[B.PAGE_FILE] and "'unsafe-inline' 'self'" in v2[B.PAGE_FILE]
    assert [r['trace'] for r in runs][:2] == [True, True] and runs[-1]['bot'] == list(range(25)), 'the bot is asked about every new stage'
    sample = [r for r in runs if not r['bot']][-1]          # before, after the change of the code, then the sample of the new stages
    assert sample['trace'] is False and sample['stages'][0] == 0 and sample['stages'][-1] == 24
    lines = ' '.join(out.to_evidence_dict()['game_addition']['lines'])
    assert 'finished stages: [4, 6,' in lines and 'Not decided' in lines and 'does not mean they cannot be finished' in lines
    assert '25 of 25 stages were written; the game has 28' in ' '.join(out.to_evidence_dict()['game_addition']['lines'])

    model2, bought2 = Model(plan=addition(stages=12), code='NOT USED'), Bought()
    _, out2 = approve(v2, model2, bought2)
    assert out2.status == 'ready_for_review', out2.to_evidence_dict()
    v3 = out2.candidate_repository
    assert PK.total(v3) == 40 and bought2.transport.calls == []
    for path, content in v2.items():
        if path.startswith(('packs/', 'assets/')) or path == B.CODE_FILE:
            assert v3[path] == content, path
    assert not any('current_code' in c for c in model2.calls[1:]), 'the second addition sends no code and no stage of before beyond the last two'
    assert [len(c['previous']) for c in model2.calls[1:]] == [2, 2]


def test_a_portion_that_fails_keeps_the_stages_made_and_says_how_many(built, flags, monkeypatch):
    no_browser(monkeypatch)
    _, out = approve(built, Model(plan=addition(stages=25), fail_stages_after=1), Bought())
    assert out.status == 'ready_for_review' and PK.total(out.candidate_repository) == 13
    assert '10 of 25 stages were written' in ' '.join(out.to_evidence_dict()['game_addition']['lines'])


class NoOwl(Transport):
    """Google answers a request for the owl without a picture while `down`."""
    down = True

    def __call__(self, req, **kw):
        if self.down and 'grey owl' in json.loads(req.data)['contents'][0]['parts'][0]['text']:
            self.calls.append({'url': req.full_url, 'body': json.loads(req.data)})
            return io.BytesIO(b'{"candidates": []}')
        return super().__call__(req, **kw)


def test_a_picture_that_failed_is_named_the_game_is_untouched_and_what_was_bought_is_not_bought_again(built, flags, monkeypatch):
    no_browser(monkeypatch)
    plan = addition(roles=[BEAR, {'role': 'owl', 'kind': 'enemy', 'look': 'a grey owl', 'human': False}])
    bought = Bought()
    bought.transport = NoOwl()
    model = Model(plan=plan, code=NEW_GAME.replace('c.clearRect', "g.drawSprite(c, 'bear', 1, 1, 1, {}, null); g.drawSprite(c, 'owl', 2, 2, 2, {}, null); c.clearRect"), answer_extra=False)
    first = change(built, 'add a bear and an owl', model, bought)
    mark = f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]"
    with pytest.raises(CG.Refused) as said:
        change(first.candidate_repository, mark, model, bought)
    got = said.value.addition_ending['receipt']
    assert 'pictures are missing: owl' in str(said.value) and got['items'] == ['bear'] and got['unanswered'] == [] and 'bear' in got['text']
    bears = lambda: sum('brown bear' in p for p in bought.transport.prompts())
    assert bears() == 1
    bought.transport.down = False
    again = change(first.candidate_repository, CG.again_mark(said.value.addition_ending['again']), model, bought)
    assert bears() == 1 and again.status == 'ready_for_review'
    out = change(again.candidate_repository, CG.mark(again.to_evidence_dict()['game_addition']['proposal']), model, bought)
    assert bears() == 1, 'the bear of the first attempt is reused, not paid again'
    assert out.status == 'ready_for_review' and 'assets/148ai-sprite-owl.png' in out.candidate_repository


def test_the_mark_of_another_plan_or_of_a_built_one_buys_nothing(built, flags, monkeypatch):
    no_browser(monkeypatch)
    bought = Bought()
    with pytest.raises(CG.Refused):
        change(built, '[[148ai-game-add:' + 'a' * 64 + ']]', Model(), bought)
    model = Model(plan=addition(stages=2))
    first, out = approve(built, model, bought)
    with pytest.raises(CG.Refused):
        change(out.candidate_repository, f"[[148ai-game-add:{first.to_evidence_dict()['game_addition']['proposal']}]]", model, bought)
    # a second addition to a game that already reads packs leaves game.js as it was: only the record says it was built
    again, out2 = approve(out.candidate_repository, Model(plan=addition(stages=2)), bought)
    with pytest.raises(CG.Refused):
        change(out2.candidate_repository, f"[[148ai-game-add:{again.to_evidence_dict()['game_addition']['proposal']}]]", model, bought)
    assert bought.transport.calls == []


def test_a_code_that_does_not_read_added_stages_is_not_delivered(built, flags, monkeypatch):
    no_browser(monkeypatch)
    _, out = approve(built, Model(plan=addition(stages=3), code=OLD_GAME.replace('You fell', 'x fell')), Bought())
    assert out.status == 'failed' and out.billable is False


# ---- the pack files and the comparison of the first run -----------------------------------------------------------------------------------------------------
def test_a_stage_answer_is_held_to_its_count_and_backgrounds_and_a_script_cannot_be_smuggled():
    assert PK.check_stages(stage_data(3), 3, 1) == []
    assert PK.check_stages(stage_data(2), 3, 1) and PK.check_stages(stage_data(3, background=4), 3, 1)
    repo, index = PK.add({}, PK.new_index(3, FORMAT, EXAMPLE), [{'background': 0, 'name': '</script><script>alert(1)</script>'}])
    assert '<' not in repo['packs/pack-00001.js']
    assert PK.data_of(repo, 'packs/pack-00001.js')[0]['name'] == '</script><script>alert(1)</script>'


def test_a_converted_game_whose_first_run_differs_is_named():
    a = ran()
    assert PP.differences(a, a) == []
    assert PP.differences(a, ran(x=2))
    assert PP.differences(a, ran(score=5))
    assert PP.differences(a, {**a, 'rows': []}) and PP.differences(None, a)


def test_the_workers_failure_code_and_the_server_flag():
    from omni_prod import worker_tasks
    from pathlib import Path
    assert worker_tasks.failure_code(CG.Refused('x')) == 'game_addition'
    text = (Path(__file__).resolve().parents[1] / 'infra/worker-host/write-env.sh').read_text()
    assert "grep -q '^OMNI_GAME_CONTINUE=.' .env || echo \"OMNI_GAME_CONTINUE=owner\" >> .env" in text
