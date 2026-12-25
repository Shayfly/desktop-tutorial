"""M4 MASTER CONTRACT acceptance matrix (letters A-W + the concurrency
requirement), verbatim from the directive's "REQUIRED ACCEPTANCE TESTS" and
"CONCURRENCY REQUIREMENT" sections.

Each test method below is named for its letter and states, in one line, what
it proves. Where deep coverage of a letter already exists elsewhere in this
suite (test_modification_repository.py, test_m4_modification_engine.py,
test_m4_worker.py, test_modification_diff.py, test_spec_repository.py,
test_product_evolution.py), this file adds one minimal, self-contained proof
rather than re-deriving hundreds of lines, and the docstring names exactly
where the fuller coverage lives. A letter that can only be proven with
fastapi/live Postgres/Redis (not installable in this sandbox -- see
PATCH_APPLICATION_REPORT.md) is `@unittest.skip(...)` with a reason naming
the exact route/function that implements it, so `-v` output still lists it
as STATICALLY VERIFIED rather than silently absent.

Run with: python3 -m unittest tests.test_m4_acceptance -v
"""
from __future__ import annotations

import ast
import inspect
import json
import os
import subprocess
import sys
import unittest
from decimal import Decimal
from importlib.util import find_spec

from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
from omni_prod.change_policy import ChangeAssessment
from omni_prod.modification_diff import diff_repositories, diff_specs
from omni_prod.modification_engine import CandidateModificationEngine
from omni_prod.modification_repository import PostgresModificationRepository, resolve_accept
from omni_prod.product_spec import ProductSpec
from omni_prod.repository_patch import parse_patch
from omni_prod.spec_repository import PostgresSpecRepository, SpecNotFound
from omni_prod.workspace import MemoryProjectWorkspace
from scripts import browser_job_modules
from scripts import acceptance_w_parts

SPEC = {
    'title': 'Todo', 'summary': 'Todo app', 'stack': ['python'],
    'requirements': [{'id': 'R1', 'text': 'show todos', 'kind': 'functional', 'mandatory': True}],
    'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'home shows todo list'}],
}


def _spec():
    return ProductSpec.from_dict(SPEC)


# ---- small local fakes (same shapes as test_m4_modification_engine.py) ---

class Classifier:
    def __init__(self, category, reason='because', acceptance_ids=()):
        self.category, self.reason, self.acceptance_ids = category, reason, acceptance_ids

    def classify(self, *, spec, followup):
        return ChangeAssessment.from_dict(
            {'category': self.category, 'reason': self.reason, 'acceptance_ids': list(self.acceptance_ids)},
            spec=spec,
        )


class FixingRepairer:
    def __init__(self):
        self.calls = 0

    def repair(self, **kwargs):
        self.calls += 1
        return parse_patch({'files': [{'path': 'app.py', 'content': 'WORKING'}]})


class Executor:
    def execute(self, *, repository, spec):
        if repository.get('app.py') == 'WORKING':
            return ExecutionReport(True)
        return ExecutionReport(False, (AcceptanceFailure('A1', 'not working', 'app.py'),), 'log')


class Evolver:
    def __init__(self):
        self.calls = 0

    def evolve(self, *, spec, repo_summary, followup):
        self.calls += 1
        new_spec = ProductSpec.from_dict({**SPEC, 'title': 'Todo Plus'})
        return new_spec, parse_patch({'files': [{'path': 'app.py', 'content': 'WORKING'}]})


class Unreachable:
    def repair(self, **kwargs):
        raise AssertionError('repairer must not run for this category')

    def evolve(self, **kwargs):
        raise AssertionError('evolver must not run for this category')


def _ok_gate(passed=True):
    return type('G', (), {'passed': passed, 'score': 90, 'minimum_score': 80, 'blockers': (),
                          'findings': (), 'to_dict': lambda self: {'passed': passed}})()


class RightsEngine:
    def assess(self, prompt, *, target_markets, evidence):
        return type('R', (), {'publish_allowed': True, 'status': 'CLEAR',
                              'to_dict': lambda self: {'publish_allowed': True}})()


def _engine(classifier, *, repairer=None, evolver=None, executor=None):
    return CandidateModificationEngine(
        classifier=classifier, repairer=repairer or Unreachable(), executor=executor or Executor(),
        evolver=evolver or Unreachable(), quality_fn=lambda **kw: _ok_gate(),
        security_fn=lambda repo: _ok_gate(), rights_engine=RightsEngine(),
    )


class FakeSpecRepo:
    def __init__(self):
        self._store = {}

    def save(self, *, version_id, project_id, spec, cur=None):
        # `cur` accepted-and-ignored for interface parity with
        # PostgresSpecRepository (M4D.1: accept()/rollback() pass the same
        # cursor they gave workspace.commit(), merging everything into one
        # transaction) -- this is a pure in-memory double, nothing to share.
        self._store.setdefault(version_id, spec)

    def get(self, version_id, project_id):
        try:
            return self._store[version_id]
        except KeyError:
            raise SpecNotFound(version_id)


class ScriptedCursor:
    def __init__(self, fetch=(), rowcounts=()):
        self.executed = []
        self._fetch = list(fetch)
        self._rowcounts = list(rowcounts)
        self.rowcount = 0

    def execute(self, sql, params=None):
        self.executed.append((' '.join(sql.split()), params))
        self.rowcount = self._rowcounts.pop(0) if self._rowcounts else 1

    def fetchone(self):
        return self._fetch.pop(0) if self._fetch else None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Ctx:
    def __init__(self, value=None):
        self.value = value

    def __enter__(self):
        return self.value if self.value is not None else self

    def __exit__(self, *a):
        return False


class FakeConn:
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur

    def transaction(self):
        return _Ctx()


class FakePool:
    def __init__(self, cur):
        self.conn = FakeConn(cur)

    def connection(self):
        return _Ctx(self.conn)


# ===========================================================================
# A -- modification POST returns 202 and durable id
# ===========================================================================

class AcceptanceA(unittest.TestCase):
    @unittest.skip('needs fastapi (not installable here) to exercise the HTTP layer; '
                   'STATICALLY VERIFIED by code review -- '
                   'investor_app.py:v28_propose_modification returns '
                   'JSONResponse(status_code=202, content={"modification_id": ...}). '
                   'The durability it depends on (create()+create_outbox() committing '
                   'before the response is built) is EXECUTED: see '
                   'test_modification_repository.py CreateAndOutboxTests.')
    def test_A_post_returns_202_and_durable_id(self):
        pass


# ===========================================================================
# B -- API process never performs the modification synchronously
# ===========================================================================

class AcceptanceB(unittest.TestCase):
    def test_B_the_propose_route_never_calls_the_candidate_engine_itself(self):
        """Static source inspection: read investor_app.py as TEXT and parse
        it with ast, without importing the module -- the module itself
        imports fastapi at the top (not installable in this sandbox), but
        its AST can still be inspected directly off disk. The route
        function's own AST must not reference CandidateModificationEngine,
        propose(), or any agent class -- only create()/create_outbox()/
        enqueue_build(). Execution is worker_tasks.execute_modification_job's
        job alone."""
        import pathlib
        path = pathlib.Path(__file__).resolve().parent.parent / 'omni_prod' / 'investor_app.py'
        source = path.read_text()
        tree = ast.parse(source, filename=str(path))
        route_fn = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name == 'v28_propose_modification'
        )
        names_used = {n.id for n in ast.walk(route_fn) if isinstance(n, ast.Name)}
        attrs_used = {n.attr for n in ast.walk(route_fn) if isinstance(n, ast.Attribute)}
        forbidden = {'CandidateModificationEngine', 'propose', 'ChangeClassifierAgent', 'ProductEvolutionAgent'}
        self.assertFalse(forbidden & names_used, f'route directly touches: {forbidden & names_used}')
        self.assertFalse(forbidden & attrs_used, f'route directly touches: {forbidden & attrs_used}')
        self.assertIn('enqueue_build', names_used)


# ===========================================================================
# C -- queue payload can reload modification from DB
# ===========================================================================

class AcceptanceC(unittest.TestCase):
    def test_C_worker_entrypoint_takes_only_the_id_and_reloads_everything_else(self):
        """execute_modification_job(modification_id: str) -- one argument.
        _run_modification_job reloads project/source_version/followup/
        target_markets/rights_evidence entirely from jobs.get_request(id)."""
        from omni_prod import worker_tasks
        sig = inspect.signature(worker_tasks.execute_modification_job)
        self.assertEqual(list(sig.parameters), ['modification_id'])

        cur = ScriptedCursor(fetch=[('proj_1', 'user_1', 'v10', 'add dark mode',
                                     json.dumps(['US']), json.dumps([]))])
        reloaded = PostgresModificationRepository(FakePool(cur)).get_request('mod_1')
        self.assertEqual(reloaded, {'project_id': 'proj_1', 'user_id': 'user_1', 'source_version_id': 'v10',
                                    'followup': 'add dark mode', 'target_markets': ('US',), 'rights_evidence': []})


# ===========================================================================
# D -- Redis enqueue failure remains recoverable through outbox
# ===========================================================================

class AcceptanceD(unittest.TestCase):
    def test_D_enqueue_failure_leaves_the_row_pending_for_relay_to_retry(self):
        """See test_modification_repository.py OutboxDispatchTests for the
        full relay contract (FOR UPDATE SKIP LOCKED, one row per
        transaction). Proven here directly: an enqueue() that raises leaves
        the outbox row's enqueued_at untouched, so a later relay pass will
        pick it up again."""
        cur = ScriptedCursor(fetch=[('mod_1',)])

        def down(modification_id):
            raise ConnectionError('redis down')

        with self.assertRaises(ConnectionError):
            PostgresModificationRepository(FakePool(cur)).dispatch_pending_outbox(down)
        self.assertFalse(any(sql.startswith('UPDATE') for sql, _ in cur.executed))


# ===========================================================================
# E / F -- exact source version / exact ProductSpec for that version loaded
# ===========================================================================

class AcceptanceEF(unittest.TestCase):
    def test_E_and_F_worker_loads_the_exact_source_version_and_its_own_spec(self):
        """See test_m4_worker.py's ModHarness for the full worker wiring.
        Proven here directly against the real repositories: get() is scoped
        to the exact version_id given, never "the project's latest"."""
        workspace = MemoryProjectWorkspace()
        v1 = workspace.commit(project_id='p1', repository={'a.py': 'old'}, message='v1')
        workspace.commit(project_id='p1', repository={'a.py': 'newer'}, message='v2')  # current moves on

        loaded = workspace.get(project_id='p1', version_id=v1.id)  # exact id, not current()
        self.assertEqual(loaded.repository(), {'a.py': 'old'})  # E: the OLD content, not "newer"

        spec_repo = PostgresSpecRepository(FakePool(ScriptedCursor(fetch=[(json.dumps(SPEC),)])))
        spec = spec_repo.get(v1.id, 'p1')
        self.assertEqual(spec.title, 'Todo')  # F: the spec tied to v1, never "latest"


# ===========================================================================
# G / H -- system_bug / missing_requirement execute the real repair path
# ===========================================================================

class AcceptanceGH(unittest.TestCase):
    def test_G_system_bug_executes_the_real_repair_loop(self):
        repairer = FixingRepairer()
        engine = _engine(Classifier('system_bug', acceptance_ids=('A1',)), repairer=repairer)
        outcome = engine.propose(spec=_spec(), repository={'app.py': 'BROKEN'}, followup='crashes on load')
        self.assertEqual(outcome.status, 'ready_for_review')
        self.assertGreater(repairer.calls, 0)  # the real RepairAgent-shaped loop actually ran
        self.assertEqual(outcome.candidate_repository, {'app.py': 'WORKING'})

    def test_H_missing_requirement_executes_the_real_repair_loop(self):
        repairer = FixingRepairer()
        engine = _engine(Classifier('missing_requirement', acceptance_ids=('A1',)), repairer=repairer)
        outcome = engine.propose(spec=_spec(), repository={'app.py': 'BROKEN'}, followup='todos never render')
        self.assertEqual(outcome.status, 'ready_for_review')
        self.assertGreater(repairer.calls, 0)
        self.assertIs(outcome.candidate_spec, outcome.source_spec)  # free repair never changes the spec


# ===========================================================================
# I -- ambiguous executes nothing
# ===========================================================================

class AcceptanceI(unittest.TestCase):
    def test_I_ambiguous_builds_and_repairs_nothing(self):
        engine = _engine(Classifier('ambiguous'))  # repairer/evolver default to Unreachable()
        original = {'app.py': 'BROKEN'}
        outcome = engine.propose(spec=_spec(), repository=original, followup='make it better')
        self.assertEqual(outcome.status, 'needs_clarification')
        self.assertEqual(outcome.repair_rounds, 0)
        self.assertIsNone(outcome.report)


# ===========================================================================
# J -- change_request executes the dedicated feature-generation path
# ===========================================================================

class AcceptanceJ(unittest.TestCase):
    def test_J_change_request_runs_the_evolver_not_the_repairer(self):
        evolver = Evolver()
        engine = _engine(Classifier('change_request'), evolver=evolver)  # repairer defaults to Unreachable()
        outcome = engine.propose(spec=_spec(), repository={'app.py': 'BROKEN'}, followup='add a calendar view')
        self.assertEqual(outcome.status, 'ready_for_review')
        self.assertEqual(evolver.calls, 1)
        self.assertEqual(outcome.candidate_spec.title, 'Todo Plus')  # a real, new spec


# ===========================================================================
# K -- source accepted version is unchanged while candidate is built
# ===========================================================================

class AcceptanceK(unittest.TestCase):
    def test_K_propose_never_mutates_its_input_repository_or_spec(self):
        """The full worker-level proof (workspace.commit never called while
        building) is test_m4_worker.py's `workspace.commit.assert_not_called()`
        assertions. Proven here at the engine level: propose() must not
        mutate the caller's dicts/objects in place."""
        source_repo = {'app.py': 'BROKEN'}
        source_repo_copy = dict(source_repo)
        source_spec = _spec()
        engine = _engine(Classifier('missing_requirement', acceptance_ids=('A1',)), repairer=FixingRepairer())
        engine.propose(spec=source_spec, repository=source_repo, followup='fix it')
        self.assertEqual(source_repo, source_repo_copy)  # untouched
        self.assertEqual(source_spec, _spec())  # untouched (frozen dataclass anyway)


# ===========================================================================
# L -- failed candidate cannot replace accepted version
# ===========================================================================

class AcceptanceL(unittest.TestCase):
    def test_L_a_failed_modification_is_never_acceptable(self):
        cur = ScriptedCursor(fetch=[('v10', 'FAILED')])

        class PoisonWorkspace:
            def current(self, project_id):
                raise AssertionError('a FAILED modification must never reach the workspace at all')

        out = PostgresModificationRepository(FakePool(cur)).accept(
            'mod_1', 'p1', workspace=PoisonWorkspace(), spec_repo=FakeSpecRepo())
        self.assertEqual(out, {'accepted': False, 'reason': 'invalid_status', 'status': 'FAILED'})


# ===========================================================================
# M -- candidate cannot be accepted unless canonical gates pass
# ===========================================================================

class AcceptanceM(unittest.TestCase):
    def test_M_a_gate_failure_never_reaches_ready_for_review(self):
        engine = CandidateModificationEngine(
            classifier=Classifier('missing_requirement', acceptance_ids=('A1',)),
            repairer=FixingRepairer(), executor=Executor(), evolver=Unreachable(),
            quality_fn=lambda **kw: _ok_gate(passed=False),  # quality gate fails
            security_fn=lambda repo: _ok_gate(),
            rights_engine=RightsEngine(),
        )
        outcome = engine.propose(spec=_spec(), repository={'app.py': 'BROKEN'}, followup='fix it')
        self.assertEqual(outcome.status, 'failed')
        self.assertFalse(outcome.gates.passed)
        # A 'failed' outcome's evidence is recorded, but modification_repository
        # never accepts anything but READY_FOR_REVIEW (see AcceptanceL above).


# ===========================================================================
# N -- accept promotes candidate atomically
# ===========================================================================

class AcceptanceN(unittest.TestCase):
    def test_N_accept_promotes_the_candidate_to_a_brand_new_current_version(self):
        """Full coverage (atomic expected-version check, true concurrent
        race, force): test_modification_repository.py AcceptTests and
        tests/test_m4d1_atomic_accept.py (M4D.1's dedicated remediation
        suite -- the real-threaded true-race test, staged-failure tests,
        and mutation tests for the atomic compare live there).

        M4D.1 (supersedes the earlier disclosed-but-flawed design this
        docstring used to describe): the version insert, the spec insert,
        and the final modification_requests ACCEPTED update all now share
        ONE Postgres transaction/cursor -- see
        modification_repository.accept()'s own docstring and
        workspace.py's VersionConflict. The expected-source-version compare
        happens under the SAME lock that would perform the insert, so a
        conflict is refused strictly before any row is written, never
        audited after the fact. See test_modification_repository.py's
        `test_happy_path_promotes_the_candidate_and_saves_its_spec`
        (asserts exactly one `conn.transaction()`) for the executed proof.
        """
        workspace = MemoryProjectWorkspace()
        v10 = workspace.commit(project_id='p1', repository={'a.py': '1'}, message='init')
        cur = ScriptedCursor(fetch=[(v10.id, 'READY_FOR_REVIEW'), (json.dumps({'a.py': '2'}), json.dumps(SPEC))])
        spec_repo = FakeSpecRepo()

        out = PostgresModificationRepository(FakePool(cur)).accept('mod_1', 'p1', workspace=workspace, spec_repo=spec_repo)

        self.assertTrue(out['accepted'])
        current = workspace.current('p1')
        self.assertEqual(current.id, out['new_version_id'])
        self.assertEqual(current.repository(), {'a.py': '2'})
        self.assertNotEqual(current.id, v10.id)  # a brand-new version, not v10 edited in place


# ===========================================================================
# O -- reject leaves original current version intact
# ===========================================================================

class AcceptanceO(unittest.TestCase):
    def test_O_reject_never_touches_project_versions(self):
        cur = ScriptedCursor(fetch=[('READY_FOR_REVIEW',)])
        out = PostgresModificationRepository(FakePool(cur)).reject('mod_1', 'p1', reason='not what I wanted')
        self.assertEqual(out, {'rejected': True})
        self.assertTrue(all('project_versions' not in sql for sql, _ in cur.executed))


# ===========================================================================
# P -- rollback restores an existing historical version
# ===========================================================================

class AcceptanceP(unittest.TestCase):
    def test_P_rollback_recommits_the_exact_historical_repository(self):
        workspace = MemoryProjectWorkspace()
        v1 = workspace.commit(project_id='p1', repository={'a.py': 'v1-content'}, message='v1')
        workspace.commit(project_id='p1', repository={'a.py': 'v2-content'}, message='v2')
        spec_repo = FakeSpecRepo()
        spec_repo.save(version_id=v1.id, project_id='p1', spec=_spec())

        result = PostgresModificationRepository(FakePool(ScriptedCursor())).rollback(
            'p1', target_version_id=v1.id, workspace=workspace, spec_repo=spec_repo)

        restored = workspace.get(project_id='p1', version_id=result['version_id'])
        self.assertEqual(restored.repository(), {'a.py': 'v1-content'})  # exact historical content
        self.assertNotEqual(result['version_id'], v1.id)  # a new version, not a pointer rewind

        with self.assertRaises(KeyError):
            PostgresModificationRepository(FakePool(ScriptedCursor())).rollback(
                'p1', target_version_id='v_never_existed', workspace=workspace, spec_repo=spec_repo)


# ===========================================================================
# Q / R -- repository diff / ProductSpec diff are deterministic
# ===========================================================================

class AcceptanceQR(unittest.TestCase):
    def test_Q_repository_diff_is_order_independent(self):
        new = {'a.py': '1', 'b.py': 'X', 'c.py': '3'}
        d1 = diff_repositories({'a.py': '1', 'b.py': '2'}, new)
        d2 = diff_repositories({'b.py': '2', 'a.py': '1'}, new)  # same content, different dict order
        self.assertEqual(d1, d2)

    def test_R_spec_diff_is_order_independent(self):
        base = {
            'title': 'Todo', 'summary': 'x', 'stack': ['python'],
            'requirements': [
                {'id': 'R1', 'text': 'a', 'kind': 'functional', 'mandatory': True},
                {'id': 'R2', 'text': 'b', 'kind': 'functional', 'mandatory': True},
            ],
            'acceptance': [
                {'id': 'A1', 'requirement_id': 'R1', 'text': 'a works'},
                {'id': 'A2', 'requirement_id': 'R2', 'text': 'b works'},
            ],
        }
        reordered = {**base, 'requirements': list(reversed(base['requirements'])),
                    'acceptance': list(reversed(base['acceptance']))}
        new_dict = {**base, 'requirements': base['requirements'] + [
            {'id': 'R3', 'text': 'c', 'kind': 'functional', 'mandatory': True}]}
        new_dict['acceptance'] = new_dict['acceptance'] + [{'id': 'A3', 'requirement_id': 'R3', 'text': 'c works'}]

        d1 = diff_specs(ProductSpec.from_dict(base), ProductSpec.from_dict(new_dict))
        d2 = diff_specs(ProductSpec.from_dict(reordered), ProductSpec.from_dict(new_dict))
        self.assertEqual(d1, d2)
        self.assertEqual(d1.requirements_added, ('R3',))


# ===========================================================================
# S -- ProductSpec and ProjectVersion cannot become mismatched
# ===========================================================================

class AcceptanceS(unittest.TestCase):
    def test_S_spec_lookup_is_exact_version_scoped_with_no_update_path(self):
        """The invariant lives in the schema (project_version_specs.version_id
        is the PRIMARY KEY, migration 016) and in spec_repository.py having
        no update() method at all -- a spec "changing" always means a new
        version getting its own new row. Proven here: get() never falls
        back to "latest", and never silently returns another version's spec."""
        self.assertFalse(hasattr(PostgresSpecRepository, 'update'))
        cur = ScriptedCursor(fetch=[None])
        with self.assertRaises(SpecNotFound):
            PostgresSpecRepository(FakePool(cur)).get('v_other_version', 'p1')  # never substitutes a different one


# ===========================================================================
# T -- modification retry is idempotent
# ===========================================================================

class AcceptanceT(unittest.TestCase):
    def test_T_duplicate_delivery_of_queued_and_of_a_completion_are_both_noops(self):
        r, cur1 = PostgresModificationRepository(FakePool(ScriptedCursor(rowcounts=[0]))), None
        self.assertFalse(r.transition_running('mod_1'))  # already RUNNING/terminal -> no-op

        cur2 = ScriptedCursor(rowcounts=[0])
        applied = PostgresModificationRepository(FakePool(cur2)).complete(
            'mod_1', project_id='p1', status='READY_FOR_REVIEW',
            candidate_repository={'a.py': '1'}, candidate_spec=_spec())
        self.assertFalse(applied)
        self.assertEqual(len(cur2.executed), 1)  # candidate insert skipped on the no-op path too


# ===========================================================================
# U -- concurrent modifications from the same source version: explicit
# conflict semantics (the directive's own Version 10/11 scenario, verbatim)
# ===========================================================================

class AcceptanceU(unittest.TestCase):
    def test_U_version_10_11_scenario_from_the_directive(self):
        """"Version 10 is current. User starts Modification A from Version 10.
        User also starts Modification B from Version 10. A is accepted and
        creates Version 11. Then B finishes. Do NOT silently overwrite
        Version 11." This is the sequential form (A fully lands before B's
        accept() even starts). Full mechanics, including a REAL two-thread
        concurrent race where both accepts are dispatched simultaneously:
        test_modification_repository.py AcceptTests and
        tests/test_m4d1_atomic_accept.py (M4D.1)."""
        workspace = MemoryProjectWorkspace()
        v10 = workspace.commit(project_id='p1', repository={'a.py': 'orig'}, message='v10')

        # A is accepted, producing Version 11.
        cur_a = ScriptedCursor(fetch=[(v10.id, 'READY_FOR_REVIEW'), (json.dumps({'a.py': 'from-A'}), json.dumps(SPEC))])
        out_a = PostgresModificationRepository(FakePool(cur_a)).accept(
            'mod_A', 'p1', workspace=workspace, spec_repo=FakeSpecRepo())
        self.assertTrue(out_a['accepted'])
        v11_id = out_a['new_version_id']
        self.assertEqual(workspace.current('p1').id, v11_id)

        # B, also proposed from v10, now tries to accept.
        cur_b = ScriptedCursor(fetch=[(v10.id, 'READY_FOR_REVIEW'), (json.dumps({'a.py': 'from-B'}), json.dumps(SPEC))])
        out_b = PostgresModificationRepository(FakePool(cur_b)).accept(
            'mod_B', 'p1', workspace=workspace, spec_repo=FakeSpecRepo())

        self.assertFalse(out_b['accepted'])
        self.assertEqual(out_b['reason'], 'conflict')  # explicit, not silent
        self.assertEqual(workspace.current('p1').id, v11_id)  # Version 11 is NOT overwritten

        # B may still be force-accepted as an explicit, controlled decision --
        # the directive's third option ("explicitly accepted with a
        # controlled conflict decision").
        cur_b_forced = ScriptedCursor(fetch=[(v10.id, 'READY_FOR_REVIEW'), (json.dumps({'a.py': 'from-B'}), json.dumps(SPEC))])
        out_b_forced = PostgresModificationRepository(FakePool(cur_b_forced)).accept(
            'mod_B', 'p1', workspace=workspace, spec_repo=FakeSpecRepo(), force=True)
        self.assertTrue(out_b_forced['accepted'])
        self.assertTrue(out_b_forced['forced'])
        self.assertEqual(workspace.current('p1').repository(), {'a.py': 'from-B'})

    def test_U_resolve_accept_pure_decision_table(self):
        self.assertEqual(resolve_accept(status='READY_FOR_REVIEW', expected_source_version_id='v10',
                                        current_version_id='v10', force=False), 'accept')
        self.assertEqual(resolve_accept(status='READY_FOR_REVIEW', expected_source_version_id='v10',
                                        current_version_id='v11', force=False), 'conflict')
        self.assertEqual(resolve_accept(status='READY_FOR_REVIEW', expected_source_version_id='v10',
                                        current_version_id='v11', force=True), 'accept_forced')


# ===========================================================================
# V -- billing reservation is not double-charged on retries
# ===========================================================================

class AcceptanceV(unittest.TestCase):
    def test_V_reserve_called_twice_with_the_same_modification_id_charges_once(self):
        """A repeated modification_id reuses its reserved row without a second
        credit debit; mismatched reservation identity is rejected."""
        from omni_prod.subscription_store import PostgresSubscriptionService
        subs = PostgresSubscriptionService(pool=None)  # never used directly; cur is passed explicitly

        # reserve() resets the usage row when the stored cycle isn't the
        # current one, which would shift the executed-statement indices
        # below -- use the real current cycle so that branch never fires.
        from datetime import datetime, timezone
        current_cycle = datetime.now(timezone.utc).strftime('%Y-%m')

        # First reserve(): no reservation exists; insert it and update usage.
        cur1 = ScriptedCursor(
            fetch=[('pro', current_cycle, 0, Decimal('0'), current_cycle), None],
            rowcounts=[1, 1, 1, 1],
        )
        d1 = subs.reserve(cur1, build_id='mod_1', user_id='u1', project_id='p1',
                          cost_class='standard', credits=30, category='product_modification')
        self.assertTrue(d1.allowed)
        insert_sql, update_sql = cur1.executed[2][0], cur1.executed[3][0]
        self.assertIn('ON CONFLICT (build_id) DO NOTHING', insert_sql)
        self.assertIn('UPDATE creator_subscriptions', update_sql)  # credits really applied

        # Retry with the SAME id and parameters returns the existing reservation.
        cur2 = ScriptedCursor(
            fetch=[
                ('pro', current_cycle, 30, Decimal('0'), current_cycle),
                ('u1', 'p1', 30, Decimal('0.25'), 'RESERVED'),
            ],
            rowcounts=[1, 1],
        )
        d2 = subs.reserve(cur2, build_id='mod_1', user_id='u1', project_id='p1',
                          cost_class='standard', credits=30, category='product_modification')
        self.assertTrue(d2.allowed)
        self.assertEqual(d2.reason, 'reservation already exists')
        self.assertEqual(len(cur2.executed), 2)  # subscription + reservation reads only


# ===========================================================================
# W -- all existing regression tests remain green
# ===========================================================================

_W_ALL_NON_FASTAPI_MODULES = [
    f'tests.{p.stem}' for p in __import__('pathlib').Path(__file__).parent.glob('test_*.py')
    if p.stem not in {
        'test_v23_investor_grade', 'test_v24_auth', 'test_v24_international', 'test_v24_native_remote',
        'test_v25_unified_v10_parity', 'test_v26_universal_pro', 'test_v27_rights_company_os',
        'test_v28_148ai_launch',  # these 8 need fastapi (ModuleNotFoundError at import), unrelated to M4
    }
]

# 2026-11-29 (AGENTS.md law 9: no duplicate work). The browser modules (test_rtl_verify alone 281-296 s) already run in
# .github/workflows/browser-python.yml, whole and with a skipped test failing the job, so W ran them twice and timed out on a
# loaded runner (main f9a47d5, shard 1). W leaves out exactly the modules scripts/browser_job_modules.py PROVES a browser job
# runs from that workflow (never a hand list); total coverage is unchanged. tests/test_w_browser_dedupe.py fails if W leaves out
# a module that no browser job runs, and a derivation that cannot be read raises here instead of silently running less.
_W_LEFT_TO_BROWSER_JOBS = set(browser_job_modules.proven_modules())
_NON_FASTAPI_TEST_MODULES = [m for m in _W_ALL_NON_FASTAPI_MODULES if m not in _W_LEFT_TO_BROWSER_JOBS]


_W_WORKERS = max(1, min(4, os.cpu_count() or 1))   # modules are taken from one queue by this many processes (the CI runner has 4 CPUs)
_W_DEADLINE = 570   # seconds the nested run gives itself, so it can name its module; the subprocess backstop stays at the owner's 600


_W_DEADLINE = 570   # seconds the nested run gives itself, so it can name its module; the subprocess backstop stays at the owner's 600


_W_COSTS = 'scripts/ci_shard_costs.json'   # measured seconds per test file: the start order of the modules and the cut below depend on it
# 2026-12-25: W runs in two parts, in two CI jobs, each with the deadline above. These modules are the second part, run by
# tests/test_m4_acceptance_w2.py; every other module of _NON_FASTAPI_TEST_MODULES is in the first, so no module can fall between
# the two (tests/test_acceptance_w_parts.py). The same table decides the cut.
_W_ROOT = __import__('pathlib').Path(__file__).resolve().parent.parent
_W_NO_UNITTEST_TESTS = acceptance_w_parts.without_unittest_tests(_NON_FASTAPI_TEST_MODULES)
_W_SECOND_PART = set(acceptance_w_parts.split(_NON_FASTAPI_TEST_MODULES, 2, _W_ROOT / _W_COSTS, _W_NO_UNITTEST_TESTS | {
    'tests.test_m4_acceptance', 'tests.test_m4_acceptance_w2'})[1])       # these two run in W as well, but skip W itself there


def _w_modules_of_part(part: int) -> list[str]:
    return [m for m in _NON_FASTAPI_TEST_MODULES if (m in _W_SECOND_PART) == bool(part)]


def _w_modules_without_tests(stderr: str) -> list[str]:
    """The modules in which unittest found nothing to run (pytest-style functions only), as the runner reported them."""
    return sorted(line.split('MODULE_NO_TESTS ', 1)[1].strip() for line in stderr.splitlines() if 'MODULE_NO_TESTS ' in line)


def _w_record_module_seconds(stderr: str, planned: int) -> None:
    """Writes what the nested run reported as one evidence notice (a passing test's output is captured by pytest and never
    reaches the job log; the notice file is printed by a workflow step). Until now only a failure showed them, and the
    MODULE_ORDER line of the runner (its first line) was cut off by the failure message. The line starts with `acceptance-W`
    because GitHub stores the notice as `##[notice]text` without its title. With one worker unittest's progress dots precede
    a line on the same row, so the lines are found, not matched from their start. No line at all is written as 0 modules,
    never silently skipped (CLAUDE.md section 3). At most 10 notices become check-run annotations: where this one lands in
    the file is the order the tests ran in, which is not controlled here."""
    done = []
    order = ''
    for line in stderr.splitlines():
        if 'MODULE_ORDER ' in line:
            order = line.split('MODULE_ORDER ', 1)[1].strip().replace(', ', ' | ')
        if 'MODULE_SECONDS ' in line:
            parts = line.split('MODULE_SECONDS ', 1)[1].split()
            if len(parts) == 2:
                try:
                    done.append((parts[0], float(parts[1])))
                except ValueError:
                    pass
    from tests.evidence_notice import notice
    slowest = sorted(done, key=lambda kv: (-kv[1], kv[0]))[:8]
    notice('acceptance W module seconds',
           f'acceptance-W {len(done)} of {planned} modules reported; sum {sum(s for _, s in done):.0f} s; '
           f'order {order or "not reported"}; slowest ' + (' | '.join(f'{n} {s:.0f}s' for n, s in slowest) or 'none'))
    # the notice writer drops ':' and ','
    empty, path = _w_modules_without_tests(stderr), os.getenv('OMNI_EVIDENCE_NOTICES', '').strip()
    if empty and path:      # a plain line of the same file: a notice is cut at 900 characters, and a job keeps ten of them
        with open(path, 'a', encoding='utf-8') as f:
            f.write(f'acceptance-W found no unittest test in {len(empty)} of these modules, and ran nothing in them: ' + ' '.join(empty) + '\n')


class AcceptanceW(unittest.TestCase):
    PART = 0        # the class of tests/test_m4_acceptance_w2.py runs part 1

    def test_W_every_non_fastapi_test_module_passes(self):
        """Runs the real, full non-fastapi suite as a subprocess (guarded
        against recursing into itself) and requires zero failures/errors.
        The 8 fastapi-dependent modules excluded above fail only at import
        (ModuleNotFoundError: fastapi, a pre-existing sandbox constraint
        predating M4, not a regression) -- see PATCH_APPLICATION_REPORT.md
        for their status."""
        if os.environ.get('OMNI_M4_ACCEPTANCE_W_NESTED') == '1':
            self.skipTest('nested self-check guard: this run IS the regression check being verified')
        if os.environ.get('OMNI_M4_ACCEPTANCE_W_DISCOVERY') == '1':
            self.skipTest('this invocation already runs the full unittest discovery suite')
        env = dict(os.environ, OMNI_M4_ACCEPTANCE_W_NESTED='1')
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if any(find_spec(module) is None for module in ('fastapi', 'psycopg', 'boto3')):
            if self.PART:
                self.assertFalse(os.environ.get('CI'), 'a CI job without fastapi, psycopg or boto3: half of W would run nothing there')
                self.skipTest('without the server packages the first part runs the whole suite by pytest, not a part of it')
            # Reuse the repository's measured dependency exclusions. unittest
            # cannot apply the manifest's per-test selection.
            try:
                offline = subprocess.run(
                    [sys.executable, '-m', 'pytest', '-q', 'tests', '-m', 'not needs_env'],
                    cwd=repo_root, env=env, capture_output=True, text=True, timeout=600,
                )
            except subprocess.TimeoutExpired as exc:   # warehouse 166: say where it was, not only "timed out"
                partial = exc.stdout.decode('utf-8', 'replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
                self.fail('offline regression suite passed 600 s; the last output (pytest -q prints one line per file, '
                          'so the file it was in is the last one named):\n' + partial[-3000:])
            self.assertEqual(offline.returncode, 0,
                             f'offline regression suite failed:\n{offline.stdout[-4000:]}\n{offline.stderr[-3000:]}')
            return
        _NON_FASTAPI_TEST_MODULES = _w_modules_of_part(self.PART)       # from here on: the modules of this part
        # Warehouse 166 (2026-11-29). This re-runs EVERY module, so it costs what the whole suite costs. Measured on main
        # 6b21021, 4 cores at load 5-15 (other agents): the non-browser pytest suite alone took 758 s for 6405 tests, with no
        # module dominating (largest test_site_auth_v2 112 s; the five largest 42 %); this unittest run adds the browser
        # modules (test_rtl_verify 296 s, test_domain_legal_chain_127 88 s, test_hero_overlay_stacking 62 s, test_game_kit
        # 59 s in one measured run). The ceiling stays 600 s (CI's own job limit still holds): it was not raised. What
        # changed is that an overrun is no longer anonymous: scripts/timed_unittest.py prints each module's seconds and,
        # at the deadline, names the module it was in and the five slowest finished. One process, as before: splitting
        # the modules over three processes was tried the same day and exposed order-dependence between modules (a
        # Playwright "Event loop is closed" error and a legal-page parity failure that a single process does not meet),
        # so the split is NOT made here (warehouse 166, "what is not done").
        proc = subprocess.run(
            [sys.executable, 'scripts/timed_unittest.py', '--workers', str(_W_WORKERS), '--deadline', str(_W_DEADLINE),
             '--costs', _W_COSTS, *_NON_FASTAPI_TEST_MODULES],
            cwd=repo_root, env=env, capture_output=True, text=True, timeout=600,
        )
        _w_record_module_seconds(proc.stderr, len(_NON_FASTAPI_TEST_MODULES))     # on success too, not only when it fails
        if proc.returncode == 124:
            named = [l for l in proc.stderr.splitlines() if 'DEADLINE_EXCEEDED' in l or l.startswith('SLOWEST_FINISHED')]
            self.fail('the regression suite passed its ' + str(_W_DEADLINE) + ' s deadline; the module it was running is named:\n'
                      + '\n'.join(named))
        self.assertEqual(proc.returncode, 0,
                         f'regression suite failed:\nSTDOUT:\n{proc.stdout[-3000:]}\nSTDERR:\n{proc.stderr[-3000:]}')
        unknown = sorted(set(_w_modules_without_tests(proc.stderr)) - _W_NO_UNITTEST_TESTS)
        self.assertEqual(unknown, [], 'unittest found no test in these modules, and nothing says that another job runs them')
        tail = proc.stderr[-200:] + proc.stdout[-200:]
        self.assertTrue(tail.rstrip().endswith(')') or 'OK' in tail,
                        f'expected a unittest OK summary, got:\n{tail}')


if __name__ == '__main__':
    unittest.main()
