"""A customer continues a built game (OMNI_GAME_CONTINUE, game_free/continue_game.py and packs.py; the owner 2026-12-28). No browser, no paid call and no
network: the first build, the picture provider, its journal, the builder, the change road and the pack files are the real code; only the HTTP transport
(urlopen) and the model's answers are fakes, and the browser's stage check is replaced here (it runs for real in tests/test_game_free_packs_browser.py).
Mutations: tests/negative_controls/game_free_continue.json."""
from __future__ import annotations

import io
import json
from decimal import Decimal

import pytest

from omni_prod import game_studio_art as GA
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

    def plans(self, gateway):
        return CG.art_plans(gateway, account_id=OWNER, rows=lambda: self.journal, store=self.store, urlopen=self.transport)


def change(repo, followup, model, bought=None, probe=lambda page, files=None: OK_PROBE):
    e = engine(model, probe, owner=True, art_plan=None if bought is None else bought.plans(model))
    return e.propose(spec=SPEC, repository=repo, followup=followup)


def no_browser(monkeypatch, runs=None):
    def check(files, sandbox, *, trace, stages):
        if runs is not None:
            runs.append({'trace': trace, 'stages': stages})
        return {'trace': [{'v': [{'x': 1}], 'score': 0, 'lives': 3, 'status': 'playing'}], 'stages': [{'k': k, 'errors': [], 'loaded': True, 'used': True} for k in stages]}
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


def test_off_the_model_is_asked_exactly_as_before_and_the_mark_is_only_words(built, monkeypatch):
    model = Model(plan=addition(stages=3))
    out = change(built, 'make it faster', model)
    assert len(model.calls) == 1 and model.calls[0]['instruction'].startswith(GE.EDIT) and 'ADDITIONS' not in model.calls[0]['instruction']
    assert CG.FILE not in out.candidate_repository and 'game_addition' not in out.to_evidence_dict()
    mark = '[[148ai-game-add:' + 'a' * 64 + ']]'
    change(built, mark, model)
    assert model.calls[-1]['change_request'] == mark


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
    def check(files, sandbox, *, trace, stages):          # with its new stages the game no longer ends where the old one did
        later = any(p.startswith('packs/') for p in files)
        return {'trace': [{'v': [{'x': 2 if later else 1}], 'score': 0, 'lives': 3, 'status': 'playing'}] if trace else None,
                'stages': [{'k': k, 'errors': [], 'loaded': True, 'used': True} for k in stages]}
    monkeypatch.setattr(CG, 'stages_check', check)
    _, out = approve(built, Model(plan=addition(stages=3)), Bought())
    assert out.status == 'ready_for_review', out.to_evidence_dict()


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
    assert [r['trace'] for r in runs][:2] == [True, True] and runs[-1]['trace'] is False          # before, after the change of the code, then the sample of the new stages
    assert runs[-1]['stages'][0] == 0 and runs[-1]['stages'][-1] == 24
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
    assert 'Missing: owl' in str(said.value) and '1 pictures were bought (assets/148ai-sprite-bear.png)' in str(said.value)
    bears = lambda: sum('brown bear' in p for p in bought.transport.prompts())
    assert bears() == 1
    bought.transport.down = False
    out = change(first.candidate_repository, mark, model, bought)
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
    a = [{'v': [{'x': 1}], 'score': 0, 'lives': 3, 'status': 'playing'}]
    assert PP.differences(a, a) == []
    assert PP.differences(a, [{'v': [{'x': 2}], 'score': 0, 'lives': 3, 'status': 'playing'}])
    assert PP.differences(a, [{'v': [{'x': 1}], 'score': 5, 'lives': 3, 'status': 'playing'}])
    assert PP.differences(a, []) and PP.differences(None, a)


def test_the_workers_failure_code_and_the_server_flag():
    from omni_prod import worker_tasks
    from pathlib import Path
    assert worker_tasks.failure_code(CG.Refused('x')) == 'game_addition'
    text = (Path(__file__).resolve().parents[1] / 'infra/worker-host/write-env.sh').read_text()
    assert "grep -q '^OMNI_GAME_CONTINUE=.' .env || echo \"OMNI_GAME_CONTINUE=owner\" >> .env" in text
