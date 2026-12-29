"""An approved addition to a game under OMNI_RIGHTS_BY_MEANING (rights_product.for_original): the worker takes the decision that was recorded for the words of the change that asked,
never one of the mark. Real: the reading's checks and the kept decision, the worker's change job, the_request, the game's change engine, the picture provider and its journal, the
gate. Scripted: the models and the picture transport. Mutations: tests/negative_controls/game_free_continue_rights.json."""
from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from omni_prod import rights_meaning as RM
from omni_prod import rights_product as RP
from omni_prod import worker_tasks
from omni_prod.game_free import continue_game as CG
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.rights_ip import RightsEngine
from tests import test_m4_worker as M
from tests.test_game_free_continue import OLD_GAME, Bought, Model, addition, built, flags  # noqa: F401
from tests.test_game_free_edit import OK_PROBE, SPEC, engine
from tests.test_rights_by_meaning import KEY, P, Rail, ref

ASKED = 'תוסיף אויב כמו מריו'          # the plan is written in English: the name in it is not in his words
LIKE_MARIO = [ref('כמו מריו', 'inspiration', ['מריו'], 'שרברב עליז', ['Mario'])]
NAMED = {'role': 'plumber', 'kind': 'enemy', 'look': 'Mario, a plumber in a red cap', 'human': False}


class Models(Model):
    """The scripted models of one worker; `systems` keeps what each was told. `again`: the answer to a description that goes back."""

    def __init__(self, *, again='A cheerful plumber with a round green hat and big boots, seen from the side, an original look.', **kw):
        super().__init__(code=OLD_GAME + '\n// more', answer_extra=False, **kw)
        self.systems, self.sent_back, self.again = [], [], again
        self.state = SimpleNamespace(external_spend_usd=Decimal('0'), external_calls=0)

    def bind_budget(self, ceiling):
        return {'effective_budget_usd': str(ceiling)}

    def complete(self, **kw):
        if kw.get('system', '').startswith(RP.PICTURE_AGAIN):
            self.sent_back.append(json.loads(kw['user']))
            return self.again
        return super().complete(**kw)

    def complete_json(self, **kw):
        self.systems.append(kw.get('system', ''))
        return super().complete_json(**kw)


class World:
    """One project of the owner: the rows of its changes, the store of the decisions and the pictures."""

    def __init__(self, repo):
        self.repo, self.store, self.bought, self.rows = repo, MemoryArtifactStore(), Bought(), {}

    def ask(self, change_id, text, reading):
        rail = Rail(reading)
        item = RM.admit(self.store, rail.interpreter(), text=text, account_id=OWNER_ACCOUNT_ID, project_id=P, project_key=KEY)
        return self.run(change_id, text, [item])

    def run(self, change_id, followup, evidence=(), **models):
        self.rows[change_id] = row = {'project_id': KEY, 'user_id': OWNER_ACCOUNT_ID, 'source_version_id': 'v1', 'followup': followup, 'target_markets': ('US',),
                                      'rights_evidence': list(evidence)}
        h = M.ModHarness(repo=self.repo, request=row)
        h.jobs.get_request = self.rows.__getitem__
        h.workspace.storage = self.store
        h.gateway = self.models = Models(plan=addition(roles=[NAMED]), **models)

        def factory(*, request, gateway, modification_id, rights_engine, **kw):
            e = engine(gateway, lambda page, files=None: OK_PROBE, owner=True, art_plan=self.bought.plans(gateway), words=request['words'])
            e.modification_id, e.gates.rights = modification_id, rights_engine
            return e
        h.spec_repo.get = lambda *a: SPEC
        try:
            worker_tasks._run_modification_job(change_id, jobs=h.jobs, spec_repo=h.spec_repo, workspace=h.workspace, subscriptions=h.subs, components_factory=h.factory,
                                               quality_fn=lambda **kw: h.quality, security_fn=lambda repo: h.security, rights_engine=RightsEngine(), game_edit_factory=factory)
        finally:
            self.final = h.jobs.final
        return self.final

    def accept(self):
        self.repo = self.final['candidate_repository']
        return CG.mark(self.final['evidence_json']['game_addition']['proposal'])

    def prompts(self):
        return [json.dumps(c, ensure_ascii=False, default=str) for c in self.bought.transport.calls]


@pytest.fixture
def world(built, flags, monkeypatch):  # noqa: F811
    monkeypatch.setenv(RM.FLAG, 'owner')
    return World(built)


def test_an_addition_in_the_spirit_of_a_name_is_offered_and_built_and_its_picture_is_described_without_the_name(world):
    first = world.ask('mod_asked', ASKED, LIKE_MARIO)
    assert (first['status'], first.get('error_code')) == ('READY_FOR_REVIEW', None) and world.bought.transport.calls == []
    assert world.models.systems[0].endswith(RP.RULE)          # who writes the plan is told already
    done = world.run('mod_build', world.accept())
    assert (done['status'], done.get('error_code'), done.get('error_message')) == ('READY_FOR_REVIEW', None, None)
    assert all(s.endswith(RP.RULE) and 'כמו מריו' in s for s in world.models.systems)          # the decision of his words, not of the mark
    assert len(world.bought.transport.calls) == 1 and 'mario' not in world.prompts()[0].lower() and 'round green hat' in world.prompts()[0]
    said = done['evidence_json']['rights_meaning']
    assert said['digest'] == RM.digest(ASKED) and [p['names'] for p in said['pictures_sent_back']] == [['Mario']] and said['product_check']['status'] == 'clean'


def test_the_same_plan_once_more_is_judged_by_the_same_decision_and_a_description_is_written_again_once(world):
    world.ask('mod_asked', ASKED, LIKE_MARIO)
    mark = world.accept()
    offered = world.run('mod_again', CG.again_mark(CG.digest_in(mark)))
    assert (offered['status'], offered.get('error_message')) == ('READY_FOR_REVIEW', None) and world.models.systems == [] and world.bought.transport.calls == []
    world.run('mod_build', world.accept())
    assert len(world.models.sent_back) == 1
    first = world.prompts()
    world.bought = Bought()          # the picture is asked once more: the description that was written again is kept and asked word for word
    world.run('mod_build_2', world.rows['mod_build']['followup'], again='another text that would make another picture of the plumber')
    assert world.models.sent_back == [] and world.prompts() == first


def test_a_right_the_customer_confirmed_holds_for_what_is_planned_and_its_picture_keeps_the_name(world):
    exact = [ref('את מריו', 'exact_use', ['מריו'], 'שרברב עליז', ['Mario'])]
    text = 'תוסיף את מריו בתור אויב'
    with pytest.raises(RM.RightsQuestion) as card:
        RM.admit(world.store, Rail(exact).interpreter(), text=text, account_id=OWNER_ACCOUNT_ID, project_id=P, project_key=KEY)
    c = card.value.card
    RM.answer(world.store, account_id=OWNER_ACCOUNT_ID, project_id=P, project_key=KEY, text_digest=c['digest'], basis=c['basis'], answers={str(c['items'][0]['i']): 'holds_right'}, version=c['version'], lang='en')
    assert world.ask('mod_asked', text, exact)['status'] == 'READY_FOR_REVIEW'
    done = world.run('mod_build', world.accept())
    assert (done['status'], done.get('error_message')) == ('READY_FOR_REVIEW', None) and world.models.sent_back == [] and 'Mario, a plumber' in world.prompts()[0]


def test_a_name_nobody_decided_on_is_still_refused_before_any_money(world):
    with pytest.raises(CG.Refused):
        world.ask('mod_asked', 'add an enemy', [])          # his words name nothing; the plan's own look does
    assert world.final['error_code'] == 'game_addition' and '"mario"' in world.final['error_message'].lower() and world.bought.transport.calls == []


def test_a_decision_of_other_words_or_none_never_opens_the_gate(world):
    world.ask('mod_asked', ASKED, LIKE_MARIO)
    mark = world.accept()
    other = RM.admit(world.store, Rail([ref('like Zelda', 'inspiration', ['Zelda'])]).interpreter(), text='a hero like Zelda', account_id=OWNER_ACCOUNT_ID, project_id=P, project_key=KEY)
    for evidence, why in (([other], RM.RightsMeaningError), ([], CG.Refused)):          # the row that asked carries a decision of another text, or none: then the old gate judges
        world.rows['mod_asked']['rights_evidence'] = evidence
        with pytest.raises(why):
            world.run('mod_build', mark)
        assert world.final['status'] == 'FAILED' and world.bought.transport.calls == []


def test_with_the_rights_flag_off_the_worker_judges_as_before(world, monkeypatch):
    world.ask('mod_asked', ASKED, LIKE_MARIO)
    mark = world.accept()
    monkeypatch.setenv(RM.FLAG, 'off')
    with pytest.raises(CG.Refused):
        world.run('mod_build', mark)
    assert world.final['error_code'] == 'game_addition' and world.bought.transport.calls == [] and 'rights_meaning' not in world.final['evidence_json']
