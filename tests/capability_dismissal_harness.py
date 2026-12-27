"""The REAL plan endpoints of the app on an in-memory brief repository (no database, no provider, no paid call).

Used by tests/test_capability_dismissal_plan.py and tests/capability_dismissal_fixture.py (the browser test's bodies). What is
real: discovery (the brief and its revisions), build_prompt, ProductArchitect.compile + CapabilityPlanner, build_plan_preview,
the cost quote (collect_build_cost_inputs: an unpriced capability is CostQuoteUnknown), _plan_admission and the two routes
v28_build_contract_preview and v28_capability_dismissal. What is replaced: the database (brief rows), the login, the
subscription lookup, and the execution-plan gate (its own tests: tests/test_feasibility_*; it reads the conversation store).
"""
from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from omni_prod import discovery as d
from omni_prod import investor_app
from omni_prod.brief_repository import BriefRow, StaleBrief
from omni_prod.pricing import PLAN_CATALOG, PlanCode

# a brief where "לובי" is a PLACE (a hotel lobby), and one in English where "lobby" is a place: neither asks for multiplayer
HE_BRIEF = 'משחק הרפתקאות בבית מלון: השחקן מסתובב בלובי של מלון, מוצא מפתחות ופותר חידות. שחקן יחיד.'
# the same false positive on a plain website: a hotel's lobby is a place, and "לובי" / "lobby" made it a multiplayer lobby
WEB_HE = 'אתר לבית מלון בוטיק בחיפה: לובי מעוצב, חדרים, מסעדה וטופס להזמנת חדר. שם המלון: מלון הנמל.'
WEB_EN = 'A website for a boutique hotel in Haifa: a designed lobby, rooms, a restaurant and a room booking form. The hotel is called Harbor Hotel.'
CHAT_ANSWERS = {'personal_data': 'no', 'content_only': 'yes', 'access_scope': 'no_personal'}
EN_BRIEF = 'An adventure game set in a hotel lobby: the player walks around the lobby, finds keys and solves puzzles. Single player.'
GAME_ANSWERS = {'game_play': 'השחקן מחפש מפתחות ופותח את הדלת כדי לנצח. אם נגמר הזמן הוא מפסיד.',
                'game_levels': 'שלושה שלבים, והקושי עולה עם הזמן.', 'game_controls': 'מקלדת ומגע בטלפון.'}


class MemRepo:
    def __init__(self):
        self.rows: list[BriefRow] = []

    def latest(self, project_id, cur=None):
        return self.rows[-1] if self.rows else None

    def save(self, *, project_id, account_id, brief, expected_revision, request_key=None):
        current = self.rows[-1].revision if self.rows else 0
        if current != expected_revision:
            raise StaleBrief('stale')
        row = BriefRow(f'brf_{current + 1}', project_id, current + 1, brief, d.complete(brief), brief.fingerprint())
        self.rows.append(row)
        return row


class Harness(ExitStack):
    """`with Harness() as h:` then h.start(text), h.plan(), h.dismiss(key), ... . `h.v28` is the login/subscription double."""

    def __init__(self):
        super().__init__()
        self.repo = MemRepo()
        self.v28 = MagicMock()
        self.v28.resolve_project_key.return_value = (SimpleNamespace(id='usr_1'), 'tenant')
        self.v28.subscriptions.plan_for.return_value = PLAN_CATALOG[PlanCode.PRO]
        self.v28.subscriptions.authorize.return_value = SimpleNamespace(allowed=True, reason='')
        self.req = MagicMock()
        self.req.query_params = {}
        # the memory contract repository the plan route saves each compiled contract in: a fresh one per harness
        from omni_prod.build_contract_repository import MemoryBuildContractRepository
        self.contracts = MemoryBuildContractRepository()

    def __enter__(self):
        super().__enter__()
        ia = investor_app
        for p in (patch.object(ia, '_v28', self.v28), patch.object(ia, '_v28_bearer', return_value='tok'),
                  patch.object(ia, '_brief_repo', return_value=self.repo),
                  patch.object(ia, '_require_durable_backend', lambda purpose: None),
                  patch.object(ia, '_async_build_mode', return_value=True),
                  patch.object(ia, '_internal_qa_funding', return_value=(None, False)),
                  patch.object(ia, '_bind_execution_plan', return_value=None),
                  patch.object(ia, '_memory_build_contracts', self.contracts)):
            self.enter_context(p)
        return self

    def start(self, prompt: str, project: str = 'prj_1'):
        view = investor_app.v28_discovery_start(project, investor_app.V28DiscoveryStart(prompt=prompt, mode='recommend'), self.req)
        pending = [q['id'] for q in view.get('questions') or []]
        answers = {k: v for k, v in GAME_ANSWERS.items()}
        if not view['complete']:
            view = investor_app.v28_discovery_answer(project, investor_app.V28DiscoveryAnswers(
                revision=view['brief']['revision'], answers=answers), self.req)
        assert view['complete'], ('the brief is not complete', pending, view.get('missing'))
        return view

    def chat_start(self, sup_factory, text: str, lang: str = 'he', project: str = 'prj_1'):
        """The customer's first message in the real chat, then the answers it asks for ("you decide" unless the table says), until the
        summary is ready: the brief is complete and the chat has offered the approval."""
        turn = sup_factory().turn(project_id=project, account_id='usr_1', message=text, lang=lang)
        for _ in range(10):
            row = self.repo.latest(project)
            if row is not None and (row.complete or [q.id for q in turn.questions] == ['unavailable']):      # or it asks what to do with what cannot be built yet (#753)
                return turn
            ids = [q.id for q in turn.questions] or [q['id'] for q in d.missing(row.brief)['pending']]
            turn = sup_factory().turn(project_id=project, account_id='usr_1', lang=lang,
                                      answers={i: CHAT_ANSWERS.get(i, d.DELEGATE) for i in ids})
        raise AssertionError('the chat never reached the summary')

    def complete(self, project: str = 'prj_1'):
        """A chat turn hands the brief to the conversation's detector, which may ask one more thing (style, ...): answer it as the
        customer would ("you decide"), until the brief is complete again, so the plan can be read."""
        for _ in range(8):
            row = self.repo.latest(project)
            if row.complete:
                return row
            missing = d.missing(row.brief)
            ids = [q['id'] for q in missing.get('pending') or []]
            assert ids, ('the brief is incomplete and names no question', missing)
            investor_app.v28_discovery_answer(project, investor_app.V28DiscoveryAnswers(
                revision=row.revision, answers={i: d.DELEGATE if i not in GAME_ANSWERS else GAME_ANSWERS[i] for i in ids}), self.req)
        raise AssertionError('the brief never became complete')

    def revision(self) -> int:
        return self.repo.latest('prj_1').revision

    def plan(self, project: str = 'prj_1', revision: int | None = None) -> dict:
        row = self.repo.latest(project)
        revision = row.revision if revision is None else revision
        return investor_app.v28_build_contract_preview(
            project, investor_app.V28PlanRequest(prompt=row.brief.prompt, brief_revision=revision), self.req)

    def dismiss(self, key: str, action: str = 'dismiss', project: str = 'prj_1', revision: int | None = None) -> dict:
        revision = self.revision() if revision is None else revision
        return investor_app.v28_capability_dismissal(
            project, investor_app.V28CapabilityDismissal(brief_revision=revision, key=key, action=action), self.req)

    def contract_keys(self, project: str = 'prj_1') -> list[str]:
        c = self.contracts.latest(project)
        return [r.key for r in c.capability_plan.requirements]


def capability_keys(plan: dict) -> list[str]:
    return [c['key'] for c in plan['capabilities']]


def blocker_codes(plan: dict) -> list[str]:
    return [b['code'] for b in plan['blockers']]
