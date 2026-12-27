"""OMNI_PLAN_DRIVEN=owner: the approved plan drives the owner's build, on the real worker path.

Real: worker_tasks._run_live_build_job, plan_recorder_arguments, AutonomousProductEngine with the real agents and gateway,
PostgreSQL, the checkpoints and, for the restart, a worker process killed with SIGKILL (tests/crash_resume_harness.py says what
stands in: the model over loopback HTTP and the sandbox). No provider is called. Skipped, not faked, without PostgreSQL.
"""
import contextlib
import copy
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from tests import crash_resume_harness as H
from tests.test_crash_resume_pg import DATABASE_URL, ROOT, Database, janitor
from tests.test_plan_driven_execution import APPROVED, BOUND, CODE, binding, model_spec, plan_graph, write_code
from tests.test_conversation_os import complete_brief
from omni_prod.repository_patch import FilePatch
from omni_prod.pricing import OWNER_ACCOUNT_ID

SYNTAX = 'VERSION = 0\ndef broken(:\n'                      # the engine's preflight sees it
MISSING = 'from helpers import nothing\nVERSION = 0\n'     # only the consistency gate sees it


def altered(change) -> dict:
    """The approved plan with one thing wrong in it, approved that way (its fingerprint matches): only the check of the plan
    itself can refuse it."""
    graph = plan_graph()
    tasks = {t['stage']: t for t in graph['tasks']}
    change(graph, tasks)
    return graph


BAD_PLANS = {
    'cycle': (lambda g, t: t['architecture'].update(dependencies=['T02', 'T05']), 'dependency cycle'),
    'unknown agent': (lambda g, t: t['codegen'].update(responsible_agent='nobody'), 'unknown agent nobody'),
    'an agent that does not do this work': (lambda g, t: t['codegen'].update(
        responsible_agent='repair_agent', required_skills=[]), "performed by coding_agent"),
    'no expected output': (lambda g, t: t['codegen'].update(expected_outputs=[]), 'names no expected output'),
    'no acceptance check': (lambda g, t: t['behavior'].update(acceptance_criteria=[]), 'names no acceptance check'),
    'an input nothing before it produces': (lambda g, t: t['codegen'].update(dependencies=['T02']), "needs 'product_spec'"),
    'a stage without a task': (lambda g, t: g['tasks'].remove(t['repair']), "no task for stage 'repair'"),
    'a stage nothing performs': (lambda g, t: t['cost'].update(stage='juggling'), "nothing performs stage 'juggling'"),
    'a task that cannot run': (lambda g, t: t['visual'].update(executable=False, gap='no browser'), 'cannot run (no browser)'),
}


@unittest.skipUnless(DATABASE_URL, 'BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Database('plandrive')
        cls.model = H.ScriptedModel()
        cls.store = tempfile.mkdtemp(prefix='plan-store-')

    @classmethod
    def tearDownClass(cls):
        cls.model.close()
        cls.db.close()
        shutil.rmtree(cls.store, ignore_errors=True)

    def build(self, *, flag='owner', account=OWNER_ACCOUNT_ID, plan='approved', capability_stage=None, **env) -> dict:
        """One build through the real worker function, in this process."""
        if plan == 'approved':
            plan = {**binding(), 'acceptance_criteria': APPROVED}
        build_id = H.create_build(self.db.pool, account=account, execution_plan=plan)
        self.model.reset()
        worker_env = {**H.worker_env(), **env, **({'OMNI_PLAN_DRIVEN': flag} if flag is not None else {})}
        return self.read(build_id, self.work(build_id, worker_env, capability_stage))

    def work(self, build_id: str, env: dict | None = None, capability_stage=None, rounds: int = 6) -> str:
        args = SimpleNamespace(database_url=self.db.url, build_id=build_id, model_url=self.model.url, store=self.store,
                               kill_on_version=None, marker=None, capability_stage=capability_stage, rounds=rounds)
        said = io.StringIO()
        with mock.patch.dict(os.environ, env or {**H.worker_env(), 'OMNI_PLAN_DRIVEN': 'owner'}, clear=True), \
                contextlib.redirect_stdout(said):
            H.worker(args)
        return said.getvalue()

    def read(self, build_id: str, said: str = '') -> dict:
        row = self.db.one('SELECT status, error_code, error_message, repair_rounds, evidence_json FROM build_jobs WHERE id=%s',
                          build_id)
        rows = self.db.all("SELECT t.evidence->>'plan_task', t.agent_key, t.state, t.evidence, v.agent_key, t.started_at, "
                           "t.finished_at, t.cost_usd FROM agent_tasks t JOIN agent_runs r ON r.id=t.run_id LEFT JOIN agent_tasks v "
                           "ON v.id=t.verified_by_task WHERE r.subject_id=%s AND r.outcome IS DISTINCT FROM 'superseded' "
                           "ORDER BY t.created_at", build_id)
        keys = ('task', 'agent', 'state', 'evidence', 'verified_by', 'started', 'finished', 'cost')
        return {'id': build_id, 'status': row[0], 'error_code': row[1], 'error': row[2], 'rounds': row[3], 'evidence': row[4],
                'calls': self.model.count(), 'tasks': {r[0]: dict(zip(keys, r)) for r in rows if r[0]}, 'said': said}


class ThePlanDrives(Live):
    def test_tasks_run_in_order_each_done_by_its_own_check_and_failures_go_back_as_patches(self):
        run = self.build()
        self.assertEqual((run['status'], run['rounds']), ('ready', 3), run['error'] or run['said'])
        # the same paid work as on main: one spec, one generation, three patches; nothing was built again
        self.assertEqual(run['calls'], {'architect': 1, 'generator': 1, 'repair': 3})
        t = run['tasks']
        self.assertEqual({k: t[k]['state'] for k in ('T01', 'T02', 'T03', 'T04', 'T05', 'T06')},
                         dict.fromkeys(('T01', 'T02', 'T03', 'T04', 'T05', 'T06'), 'SUCCEEDED'))
        for before, after in (('T02', 'T03'), ('T03', 'T04'), ('T04', 'T05'), ('T04', 'T06')):
            self.assertLessEqual(t[before]['finished'], t[after]['started'], (before, after))
        for name in ('T01', 'T02', 'T03', 'T04', 'T05', 'T06'):
            check = t[name]['evidence']['verification']
            self.assertEqual(check['result'], 'PASS', name)
            self.assertNotEqual(check['answers_for_it'], t[name]['agent'], name)     # the author is never the verifier
            self.assertTrue(t[name]['evidence']['output']['ref'], name)
        # an input is the very output of the task before it
        self.assertEqual(t['T04']['evidence']['inputs']['product_spec'], t['T03']['evidence']['output']['ref'])
        self.assertEqual(t['T04']['evidence']['verification']['check'], 'consistency gate')
        returns = t['T06']['evidence']['returns']
        self.assertEqual([r['round'] for r in returns], [1, 2, 3])
        self.assertEqual({(r['returned_to'], r['as']) for r in returns}, {('repair_agent', 'patch')})
        self.assertEqual({(f['found_by'], f['output_of'], f['responsible_agent']) for r in returns for f in r['failures']},
                         {('T05', 'T04', 'coding_agent')})
        self.assertEqual([r['passed'] for r in t['T05']['evidence']['rounds']], [False, False, False, True])
        self.assertEqual(self.db.one("SELECT count(*) FROM agent_handoffs h JOIN agent_runs r ON r.id=h.run_id WHERE "
                                     "r.subject_id=%s AND h.to_agent='repair_agent'", run['id'])[0], 3)
        shown = run['evidence']['plan_execution']
        self.assertEqual((shown['driven'], shown['violation'], len(shown['tasks'])), (True, None, 15))

    def build_from(self, first: str) -> tuple[dict, list]:
        """A build whose generator writes `first` and whose repairer then writes the version that passes."""
        real = H.answer

        def answer(role, user):
            if role in ('generator', 'repair'):
                return {'files': [{'path': 'app.py', 'content': first if role == 'generator' else 'VERSION = 3\n'},
                                  *([{'path': 'helpers.py', 'content': 'other = 1\n'}] if role == 'generator' else [])]}
            return real(role, user)
        ran = []
        execute = H.ProductChecks.execute

        def spy(checks, *, repository, spec):
            ran.append(repository['app.py'])
            return execute(checks, repository=repository, spec=spec)
        with mock.patch.object(H, 'answer', answer), mock.patch.object(H.ProductChecks, 'execute', spy):
            return self.build(), ran

    def test_code_that_fails_its_own_check_goes_back_before_any_verification_run(self):
        run, ran = self.build_from(MISSING)
        self.assertEqual(run['status'], 'ready', run['error'] or run['said'])
        self.assertEqual(run['calls'], {'architect': 1, 'generator': 1, 'repair': 1})
        self.assertEqual(ran, ['VERSION = 3\n'])                   # the broken version never reached the sandbox
        t = run['tasks']
        self.assertEqual((t['T04']['state'], t['T05']['state'], t['T06']['state']), ('SUCCEEDED',) * 3)
        self.assertEqual(t['T06']['evidence']['returns'][0]['failures'][0]['found_by'], 'T04')

    def test_the_preflight_repair_of_new_code_is_part_of_the_code_task(self):
        run, ran = self.build_from(SYNTAX)
        self.assertEqual((run['status'], run['rounds']), ('ready', 0), run['error'] or run['said'])
        self.assertEqual(run['calls'], {'architect': 1, 'generator': 1, 'repair': 1})
        self.assertEqual(run['tasks']['T04']['evidence']['preflight_repair_calls'], 1)
        self.assertNotIn('returns', run['tasks']['T06']['evidence'])

    def with_a_marker(self, refused: int):
        """The sandbox passes every version; the asset-marker gate, installed outside it, refuses the first `refused`."""
        real, written = H.answer, []

        def answer(role, user):
            if role not in ('generator', 'repair'):
                return real(role, user)
            written.append(role)
            n = len(written)
            mark = '<img src="148ai-asset://generated-image-9" alt="x">' if n <= refused else ''
            return {'files': [{'path': 'app.py', 'content': f'VERSION = 3\n# {n}\n'},
                              {'path': 'static/index.html', 'content': f'<html><body><h1>Shop</h1>{mark}{n}</body></html>'}]}
        with mock.patch.object(H, 'answer', answer):
            return self.build()

    def test_a_version_an_outer_gate_refuses_is_not_a_passed_verification(self):
        run = self.with_a_marker(1)
        self.assertEqual((run['status'], run['rounds']), ('ready', 1), run['error'] or run['said'])
        t = run['tasks']
        self.assertEqual([r['passed'] for r in t['T05']['evidence']['rounds']], [False, True])
        self.assertEqual((t['T05']['state'], t['T06']['state']), ('SUCCEEDED', 'SUCCEEDED'))
        self.assertGreater(t['T06']['cost'], 0)
        self.assertNotIn('returned_by', t['T06']['evidence'])
        never = self.with_a_marker(99)
        self.assertEqual(never['status'], 'failed')
        t = never['tasks']
        self.assertEqual((t['T05']['state'], t['T06']['state']), ('FAILED', 'FAILED'))
        self.assertNotIn('verification', t['T05']['evidence'])
        self.assertEqual([t[k]['verified_by'] for k in ('T03', 'T04', 'T05', 'T06')], [None] * 4)    # the gate never decided

    def test_a_spec_that_loses_an_approved_criterion_stops_before_code_is_paid_for(self):
        from omni_prod import worker_tasks as W
        with mock.patch.object(W, 'merge_approved_criteria', lambda spec, criteria: spec):
            run = self.build()
        self.assertEqual((run['status'], run['error_code']), ('failed', 'plan_violation'), run['said'])
        self.assertIn('APPROVED-AC1 is not in the spec', run['error'])
        self.assertEqual(run['calls'], {'architect': 1})
        self.assertEqual((run['tasks']['T03']['state'], run['tasks']['T04']['state']), ('FAILED', 'CANCELLED'))
        self.assertEqual(run['evidence']['plan_execution']['violation'][:35], 'the architecture task failed its ch')

    def test_a_plan_that_cannot_run_fails_by_name_before_anything_is_paid_for(self):
        paid = []
        stage = SimpleNamespace(prepare=lambda **k: paid.append('pictures'), finalize_native=lambda **k: {})
        for name, (change, words) in BAD_PLANS.items():
            with self.subTest(name):
                run = self.build(plan=binding(altered(change)), capability_stage=stage)
                self.assertEqual((run['status'], run['error_code']), ('failed', 'plan_violation'), run['said'])
                self.assertIn(words, run['error'])
                self.assertEqual((run['calls'], paid, run['tasks']), ({}, [], {}))
        with self.subTest('not the plan that was approved'):
            run = self.build(plan={**binding(), 'graph_fingerprint': '0' * 64}, capability_stage=stage)
            self.assertIn('not the one that was approved', run['error'])
            self.assertEqual((run['error_code'], run['calls'], paid), ('plan_violation', {}, []))
        with self.subTest('the plan could not be read'):
            from omni_prod import worker_tasks as W
            with mock.patch.object(W, '_read_execution_plan', side_effect=OSError('connection reset')):
                run = self.build(capability_stage=stage)
            self.assertIn('could not be read: OSError', run['error'])
            self.assertEqual((run['error_code'], run['calls'], paid), ('worker_exception', {}, []))    # ours, and told so

    def test_the_owners_limits_reach_the_build(self):
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        bound, bind = [], PlanBoundRecorder.bind

        def spy(rec, *a, **k):
            bind(rec, *a, **k)
            bound.append((rec.owner_limits, rec.max_repair_rounds))
        with mock.patch.object(PlanBoundRecorder, 'bind', spy):
            self.build()
        self.assertEqual(bound, [(True, 6)])                       # the engine's six, not the plan's five

    def test_a_failed_build_keeps_its_best_version_as_the_one_the_evidence_is_about(self):
        from omni_prod.workspace import _checksum
        real, n = H.answer, []

        def answer(role, user):
            if role == 'repair':
                n.append(1)
                return {'files': [{'path': 'app.py', 'content': f'VERSION = 0\n# {len(n)}\n'}]}
            return {'files': [{'path': 'app.py', 'content': 'VERSION = 1\n'}]} if role == 'generator' else real(role, user)
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        kept, on_kept, execute = [], PlanBoundRecorder.on_kept, H.ProductChecks.execute

        def worse(checks, *, repository, spec):
            report = execute(checks, repository=repository, spec=spec)
            if 'VERSION = 0' in repository['app.py']:           # the repair broke one more thing
                report = type(report)(False, (*report.failures, type(report.failures[0])('A2', 'the list is gone', '')), report.build_log, 1)
            return report
        with mock.patch.object(H, 'answer', answer), mock.patch.object(H.ProductChecks, 'execute', worse), mock.patch.object(
                PlanBoundRecorder, 'on_kept', lambda rec, repo: (kept.append((rec.artifacts['verified_repository'], _checksum(repo))),
                                                                 on_kept(rec, repo))[1]):
            run = self.build()
        self.assertEqual(run['status'], 'failed')
        self.assertNotEqual(*kept[0])                              # the last version that ran is not the one that was kept
        done = [t for t in run['tasks'].values() if (t['evidence'].get('output') or {}).get('artifact') == 'security_findings']
        self.assertEqual([t['evidence']['output']['ref'] for t in done], [kept[0][1]])

    def test_a_picture_gate_that_stops_the_build_still_says_what_the_plan_did(self):
        from omni_prod.capability_worker import CapabilityStageBlocked
        stage = SimpleNamespace(prepare=mock.Mock(side_effect=CapabilityStageBlocked('no picture', evidence={})),
                                finalize_native=lambda **k: {})
        run = self.build(capability_stage=stage)
        self.assertEqual((run['status'], run['calls']), ('failed', {}), run['said'])
        self.assertEqual(run['evidence']['plan_execution']['driven'], True)

    def test_the_recorders_switch_does_not_take_the_plan_off_the_owners_build(self):
        from omni_prod import investor_app, worker_tasks as W
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan={**binding(), 'acceptance_criteria': APPROVED})
        given = []
        for flag in ('owner', 'off'):
            with mock.patch.dict(os.environ, {**H.worker_env(), 'OMNI_PLAN_DRIVEN': flag, 'OMNI_AGENT_RECORDER': '0'}, clear=True), \
                    mock.patch.object(investor_app, '_v28_pool', self.db.pool), \
                    mock.patch.object(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=None))), \
                    mock.patch.object(W, '_run_live_build_job_with_components',
                                      lambda b, **k: given.append(getattr(k['agent_recorder'], 'enforce', None))):
                W.execute_live_build_job(build_id)
        self.assertEqual(given, [True, None])

    def test_a_bad_value_of_the_flag_ends_the_build_by_name(self):
        for value in ('1', 'all', 'yes'):
            with self.subTest(value):
                run = self.build(flag=value)
                self.assertEqual((run['status'], run['error_code'], run['calls']), ('failed', 'worker_exception', {}))
                self.assertIn(f"OMNI_PLAN_DRIVEN must be 'off' or 'owner', not {value!r}", run['error'])

    def test_a_bad_value_is_an_error_on_a_route_the_plan_does_not_drive_too(self):
        from omni_prod import site_content
        with mock.patch.object(site_content, 'on_route', return_value=True):
            for account in (OWNER_ACCOUNT_ID, f'usr_{uuid.uuid4().hex[:12]}'):
                run = self.build(flag='ownr', account=account)
                self.assertEqual((run['status'], run['error_code'], run['calls']), ('failed', 'worker_exception', {}))

    def test_a_route_the_plan_does_not_drive_is_built_as_before_and_says_so(self):
        from omni_prod import site_content
        with mock.patch.object(site_content, 'on_route', return_value=True):
            run = self.build()
        self.assertEqual(run['status'], 'ready', run['error'] or run['said'])
        self.assertEqual(run['evidence']['plan_execution']['driven'], False)
        self.assertIn('section library', run['evidence']['plan_execution']['reason'])
        run = self.build(plan=None)
        self.assertEqual((run['status'], run['evidence']['plan_execution']),
                         ('ready', {'driven': False, 'reason': 'the build carries no approved plan'}))


class AWriterThatWorksOnItsDraft(Live):
    def written_with_tools(self, flag) -> tuple[list, dict]:
        """A build whose writer keeps its first draft and then changes it, before the code is handed over (#916's place)."""
        from omni_prod.autonomous_core import AutonomousProductEngine
        from omni_prod.build_checkpoint import CheckpointWriter
        kept, build, write = [], AutonomousProductEngine.build, CheckpointWriter.__call__

        class Tools:
            def __init__(self, core):
                self.core, self.inner = core, core.generator

            def __getattr__(self, name):
                return getattr(self.inner, name)

            def generate(self, spec):
                initial = self.inner.generate(spec)
                self.core.keep_draft(spec, initial)
                return (*initial, FilePatch('worked_on.py', 'DONE = True\n'))

        def engine_build(engine, *a, **k):
            engine.generator = Tools(engine)
            return build(engine, *a, **k)

        def writer(self_, stage, payload):
            kept.append((stage, 'worked_on.py' in (payload.get('repository') or {})))
            return write(self_, stage, payload)
        with mock.patch.object(AutonomousProductEngine, 'build', engine_build), mock.patch.object(CheckpointWriter, '__call__', writer):
            return kept, self.build(flag=flag)

    def test_the_draft_is_kept_before_the_work_and_the_result_after_it(self):
        kept, run = self.written_with_tools('owner')
        self.assertEqual(run['status'], 'ready', run['error'] or run['said'])
        self.assertEqual(kept[:4], [('spec', False), ('code', False), ('code', True), ('round', True)])
        self.assertEqual(run['tasks']['T04']['evidence']['verification']['result'], 'PASS')

    def test_a_draft_is_kept_as_the_engine_would_keep_it_and_is_marked(self):
        from omni_prod.autonomous_core import AutonomousProductEngine
        engine, kept = AutonomousProductEngine(architect=None, generator=None, repairer=None, executor=None), []
        engine.task_hook, engine.checkpoint_hook = object(), lambda stage, payload: kept.append((stage, payload))
        engine.repository_transform = lambda repo: {**repo, 'added.txt': 'by the platform'}
        engine.keep_draft(model_spec(), (FilePatch('app.py', 'VERSION = 0\n'),))
        self.assertEqual(kept[0][0], 'code')
        self.assertEqual((kept[0][1]['repository'], kept[0][1]['draft']),
                         ({'app.py': 'VERSION = 0\n', 'added.txt': 'by the platform'}, True))

    def test_a_draft_is_held_to_the_builds_own_size_and_not_to_the_default(self):
        from omni_prod.autonomous_core import AutonomousProductEngine
        engine = AutonomousProductEngine(architect=None, generator=None, repairer=None, executor=None)
        engine.task_hook, engine.max_repo_chars = object(), 5
        self.assertTrue(engine.keep_draft(model_spec(), (FilePatch('app.py', 'a = 1'),)))
        with self.assertRaises(ValueError):
            engine.keep_draft(model_spec(), (FilePatch('app.py', 'a = 12'),))

    def test_a_draft_that_is_continued_goes_through_the_preflight_first(self):
        """Lost while the writer worked on a draft with a syntax error: the cheap mend, as in a build that was not lost."""
        from omni_prod.autonomous_core import AutonomousProductEngine
        from omni_prod.agent_os.recorder import PlanBoundRecorder

        class Lost(BaseException):
            pass
        build = AutonomousProductEngine.build

        def lost_on_the_draft(engine, *a, **k):
            inner = engine.generator

            class Tools:
                def generate(self, spec):
                    engine.keep_draft(spec, (FilePatch('app.py', SYNTAX),))
                    raise Lost()

                def __getattr__(self, name):
                    return getattr(inner, name)
            engine.generator = Tools()
            return build(engine, *a, **k)
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID,
                                  execution_plan={**binding(), 'acceptance_criteria': APPROVED})
        with mock.patch.object(AutonomousProductEngine, 'build', lost_on_the_draft), \
                mock.patch.object(PlanBoundRecorder, 'finish', lambda *a, **k: None), self.assertRaises(Lost):
            self.work(build_id)
        self.assertEqual(janitor(self.db.pool)[0]['resumed'], [build_id])
        self.model.reset()
        real = H.answer
        with mock.patch.object(H, 'answer', lambda role, user: {'files': [{'path': 'app.py', 'content': 'VERSION = 3\n'}]}
                               if role == 'repair' else real(role, user)):
            self.work(build_id)
        run = self.read(build_id)
        self.assertEqual((run['status'], run['rounds'], run['calls']), ('ready', 0, {'repair': 1}), run['error'])
        self.assertEqual(run['tasks']['T04']['evidence']['preflight_repair_calls'], 1)

    def test_nothing_more_is_kept_when_no_plan_drives(self):
        kept, run = self.written_with_tools('off')
        self.assertEqual((run['status'], [k for k in kept if k[0] == 'code']), ('ready', []), run['error'])


def writes(version: int, old: int) -> dict:
    return {'action': 'edit', 'edits': [{'path': 'app.py', 'old': f'VERSION = {old}', 'new': f'VERSION = {version}'}]}


RUN, LOOK, SUBMIT = {'action': 'run'}, {'action': 'look', 'question': 'is it readable?'}, {'action': 'submit', 'note': 'better'}


class ThePlanAndTheWritersTools(Live):
    """Both flags on, through the real worker: the writer of the plan's code task runs, looks and edits before the gates."""

    @contextlib.contextmanager
    def tools(self, *steps, lost_at=None):
        from omni_prod import codegen_tools as CT, vision_models
        left, real, run = list(steps), H.answer, CT.Session.run
        self.ran, self.kept = [], []

        class Lost(BaseException):
            pass
        self.Lost = Lost

        def answer(role, user):
            if role == 'step':
                return left.pop(0)
            if role == 'look':
                return {'seen': {'desktop': ['VERSION'], 'mobile': ['VERSION']}, 'findings': [], 'answer': 'yes'}
            return real(role, user)

        def chain(session):                      # the sandbox's place, as for the build itself
            shots = {'desktop': b'\x89PNG\r\n\x1a\nd', 'mobile': b'\x89PNG\r\n\x1a\nm'}
            return H.ProductChecks(), SimpleNamespace(last_shots=shots, last_visual=None), None, [], []

        def spy(session, work, by):
            self.ran.append(by)
            if lost_at == len(self.ran):
                session.save()
                raise Lost()
            return run(session, work, by)
        roles = {**self.model._roles, CT.TOOLS_SYSTEM: 'step', CT.LOOK_SYSTEM: 'look'}
        with mock.patch.object(H, 'answer', answer), mock.patch.object(CT.Session, '_chain', chain), \
                mock.patch.object(CT.Session, 'run', spy), mock.patch.object(self.model, '_roles', roles), \
                mock.patch.object(CT.Session, 'no_time', lambda s, action: ''), \
                mock.patch.object(CT.Session, 'no_build_budget', lambda s, action: ''), \
                mock.patch.object(CT.Session, 'ceiling', lambda s: s.gateway.policy.external_budget_usd), \
                mock.patch.object(CT, 'MAX_COST_USD', Decimal('100')), \
                mock.patch.object(vision_models, 'accepts_images', lambda model: True):
            yield

    def test_the_writer_works_inside_the_code_task_and_others_verify_it(self):
        with self.tools(writes(1, 0), RUN, LOOK, writes(3, 1), RUN, SUBMIT):
            run = self.build(OMNI_CODEGEN_TOOLS='owner')
        self.assertEqual((run['status'], run['rounds']), ('ready', 0), run['error'] or run['said'])
        self.assertEqual(run['calls'], {'architect': 1, 'generator': 1, 'step': 6, 'look': 1})
        tools, t = run['evidence']['codegen_tools'], run['tasks']
        self.assertEqual((tools['status'], tools['best_failures']), ('IMPROVED', 0))
        self.assertEqual([x['status'] for x in tools['tools']], ['FAIL', 'FAIL', 'OK', 'PASS'])
        self.assertIsNone(run['evidence']['plan_execution']['violation'])
        self.assertEqual((t['T04']['state'], t['T04']['evidence']['writer_look_calls']), ('SUCCEEDED', 1))
        for name in ('T04', 'T05'):
            self.assertEqual(t[name]['evidence']['verification']['result'], 'PASS', name)
            self.assertNotEqual(t[name]['evidence']['verification']['answers_for_it'], t[name]['agent'], name)
        # the writer's own runs are no verification: the plan's check ran once, on what was handed over
        self.assertEqual([r['passed'] for r in t['T05']['evidence']['rounds']], [True])

    def test_a_worker_lost_in_the_tools_goes_on_from_the_best_version_that_was_run(self):
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        env = {**H.worker_env(), 'OMNI_PLAN_DRIVEN': 'owner', 'OMNI_CODEGEN_TOOLS': 'owner'}
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan={**binding(), 'acceptance_criteria': APPROVED})
        self.model.reset()
        with self.tools(writes(3, 0), RUN, writes(1, 3), RUN, lost_at=3), \
                mock.patch.object(PlanBoundRecorder, 'finish', lambda *a, **k: None), self.assertRaises(self.Lost):
            self.work(build_id, env)
        stored = self.db.one("SELECT evidence_json->'checkpoint' FROM build_jobs WHERE id=%s", build_id)[0]
        self.assertEqual((stored['stage'], stored['draft'], stored['codegen_tools']['status']), ('code', True, 'RUNNING'))
        self.assertEqual(janitor(self.db.pool)[0]['resumed'], [build_id])
        self.model.reset()
        with self.tools():
            said = self.work(build_id, env)
        run = self.read(build_id, said)
        # VERSION = 3, which the lost worker had run and passed, and not VERSION = 0, its first write
        self.assertEqual((run['status'], run['rounds'], run['calls'], self.ran), ('ready', 0, {}, []), run['error'] or said)
        tools = run['evidence']['codegen_tools']
        self.assertEqual(tools['status'], 'INTERRUPTED')
        self.assertIn('best version', tools['stop'])
        self.assertEqual((run['tasks']['T04']['state'], run['tasks']['T05']['state']), ('SUCCEEDED', 'SUCCEEDED'))

    def lost(self, *steps, lost_at=None, storage=99) -> tuple[str, dict]:
        """A build whose worker is lost in the tools (at its `lost_at`-th run, or right after them) and that will continue.
        `storage`: how many versions of the code are stored before the object storage goes down."""
        from omni_prod import codegen_tools as CT
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        from omni_prod.build_checkpoint import CheckpointWriter
        put, generate = CheckpointWriter._put, CT.ToolUsingGenerator.generate

        versions = set()

        def broken(writer, key, data):
            if '/repo-' in key and key not in versions and len(versions) == storage:
                raise OSError('the object storage is down')
            if '/repo-' in key:
                versions.add(key)
            return put(writer, key, data)

        def then_lost(generator, spec):
            generate(generator, spec)
            raise self.Lost
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan={**binding(), 'acceptance_criteria': APPROVED})
        self.model.reset()
        with self.tools(*steps, lost_at=lost_at), mock.patch.object(CheckpointWriter, '_put', broken), \
                mock.patch.object(CT.ToolUsingGenerator, 'generate', then_lost), \
                mock.patch.object(PlanBoundRecorder, 'finish', lambda *a, **k: None), self.assertRaises(self.Lost):
            self.work(build_id, self.BOTH)
        stored = self.db.one("SELECT evidence_json->'checkpoint' FROM build_jobs WHERE id=%s", build_id)[0]
        self.assertEqual(janitor(self.db.pool)[0]['resumed'], [build_id])
        self.model.reset()
        return build_id, stored

    BOTH = {**H.worker_env(), 'OMNI_PLAN_DRIVEN': 'owner', 'OMNI_CODEGEN_TOOLS': 'owner'}

    def test_a_storage_that_fails_does_not_renew_the_limits(self):
        """The code could not be stored, so the build continues from its spec. What the tools used is known all the same."""
        build_id, stored = self.lost(writes(3, 0), RUN, writes(1, 3), RUN, lost_at=3, storage=0)
        used = stored['codegen_tools']['used']
        self.assertEqual((stored['stage'], stored['codegen_tools']['status'], used['steps']), ('spec', 'RUNNING', 4))
        self.assertGreater(Decimal(used['cost_usd']), 0)
        with self.tools(writes(3, 0), RUN, SUBMIT):
            run = self.read(build_id, self.work(build_id, self.BOTH))
        tools = run['evidence']['codegen_tools']
        self.assertEqual((run['status'], run['calls']), ('ready', {'generator': 1, 'step': 3}), run['error'] or run['said'])
        self.assertEqual((tools['used']['steps'], [w['status'] for w in tools['earlier_workers']]), (4 + 3, ['RUNNING']))
        self.assertGreater(Decimal(tools['used']['cost_usd']), Decimal(used['cost_usd']))

    def test_a_worker_lost_after_the_tools_leaves_their_result_as_it_was(self):
        build_id, stored = self.lost(writes(3, 0), RUN, SUBMIT)
        self.assertEqual((stored['stage'], stored['codegen_tools']['status']), ('code', 'IMPROVED'))
        with self.tools():
            run = self.read(build_id, self.work(build_id, self.BOTH))
        self.assertEqual((run['status'], run['calls']), ('ready', {}), run['error'] or run['said'])
        self.assertEqual(run['evidence']['codegen_tools']['status'], 'IMPROVED')

    def test_a_version_that_was_not_stored_is_not_said_to_be_delivered(self):
        """The tools ended, the storage went down before their version was stored, and the worker was lost: the build goes on from the first write."""
        build_id, stored = self.lost(writes(3, 0), RUN, SUBMIT, storage=1)
        self.assertEqual((stored['stage'], stored['draft'], stored['codegen_tools']['status']), ('code', True, 'IMPROVED'))
        with self.tools():
            tools = self.read(build_id, self.work(build_id, self.BOTH))['evidence']['codegen_tools']
        self.assertEqual((tools['status'], 'delivered' in tools, tools['lost_version']), ('INTERRUPTED', False, stored['codegen_tools']['delivered']))
        self.assertIn('was not stored', tools['stop'])

    def test_a_continued_build_that_never_kept_a_save_point_does_not_renew_the_limits(self):
        """The owner continued a failed build, the storage was down for the whole life of the new one, and its worker was lost in the tools. The
        next worker goes on from the save point that was given, with what THIS build used and nothing of the other build's."""
        from omni_prod.agent_os.recorder import BuildAgentRecorder
        from omni_prod.build_checkpoint import CheckpointWriter
        env = {**H.worker_env(), 'OMNI_CODEGEN_TOOLS': 'owner'}
        source, given = self.lost_at_the_spec(env, writes(1, 0), RUN, lost_at=2)
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, resume_from={'build_id': source, 'checkpoint': given})
        with self.tools(writes(1, 0), RUN, writes(2, 1), RUN, lost_at=3), \
                mock.patch.object(CheckpointWriter, '_put', side_effect=OSError('the object storage is down')), \
                mock.patch.object(BuildAgentRecorder, 'finish', lambda *a, **k: None), self.assertRaises(self.Lost):
            self.work(build_id, env)
        own, beside, inside = self.db.one("SELECT evidence_json->'checkpoint', evidence_json#>'{resume_from,codegen_tools}', "
                                          "evidence_json#>'{resume_from,checkpoint}' FROM build_jobs WHERE id=%s", build_id)
        self.assertEqual((own, beside['status'], beside['used']['steps'], inside), (None, 'RUNNING', 4, given))
        self.assertEqual(janitor(self.db.pool)[0]['resumed'], [build_id])
        self.model.reset()
        with self.tools(writes(3, 0), RUN, SUBMIT):
            run = self.read(build_id, self.work(build_id, env))
        tools = run['evidence']['codegen_tools']
        self.assertEqual((run['status'], run['calls']), ('ready', {'generator': 1, 'step': 3}), run['error'] or run['said'])
        self.assertEqual((tools['used']['steps'], [w['used']['steps'] for w in tools['earlier_workers']]), (4 + 3, [4]))
        self.assertGreater(Decimal(tools['used']['cost_usd']), Decimal(beside['used']['cost_usd']))

    def lost_at_the_spec(self, env, *steps, lost_at) -> tuple[str, dict]:
        """A failed build without a plan: (its id, its save point, which is its spec)."""
        from omni_prod.agent_os.recorder import BuildAgentRecorder
        source = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID)
        with self.tools(*steps, lost_at=lost_at), mock.patch.object(BuildAgentRecorder, 'finish', lambda *a, **k: None), \
                self.assertRaises(self.Lost):
            self.work(source, env)
        self.finish_build(source)
        given = self.db.one("SELECT evidence_json->'checkpoint' FROM build_jobs WHERE id=%s", source)[0]
        self.assertEqual((given['stage'], given['codegen_tools']['used']['steps']), ('spec', 2))
        return source, given

    def test_what_the_tools_used_is_written_only_by_the_worker_that_owns_the_build(self):
        from omni_prod.build_checkpoint import write_used
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan=binding())

        def row(checkpoint):
            with self.db.pool.connection() as conn:
                conn.execute("UPDATE build_jobs SET status='running', evidence_json=%s::jsonb WHERE id=%s",
                             (json.dumps({'checkpoint': checkpoint} if checkpoint else {}), build_id))

        def kept():
            return self.db.one("SELECT evidence_json->'checkpoint' FROM build_jobs WHERE id=%s", build_id)[0]
        self.addCleanup(self.finish_build, build_id)
        row(None)
        self.assertFalse(write_used(self.db.pool, build_id, 0, {'steps': 1}))
        self.assertIsNone(kept())
        row({'stage': 'spec'})
        self.assertFalse(write_used(self.db.pool, build_id, 1, {'steps': 1}))            # another worker's epoch
        self.assertEqual(kept(), {'stage': 'spec'})
        self.assertTrue(write_used(self.db.pool, build_id, 0, {'steps': 1}))
        self.assertEqual(kept(), {'stage': 'spec', 'codegen_tools': {'steps': 1}})

    def finish_build(self, build_id: str) -> None:
        with self.db.pool.connection() as conn:
            conn.execute("UPDATE build_jobs SET status='failed' WHERE id=%s", (build_id,))

    def lost_in_the_tools_and_continued_by_hand(self, env, plan, *steps, lost_at, **again) -> tuple[dict, dict, str]:
        """(the save point of the build that was lost in the tools and failed, the build that continues it, what its worker said)."""
        from omni_prod.agent_os.recorder import BuildAgentRecorder, PlanBoundRecorder
        source = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan=plan)
        with self.tools(*steps, lost_at=lost_at), mock.patch.object(PlanBoundRecorder, 'finish', lambda *a, **k: None), \
                mock.patch.object(BuildAgentRecorder, 'finish', lambda *a, **k: None), self.assertRaises(self.Lost):
            self.work(source, env)
        stored = self.db.one("SELECT evidence_json->'checkpoint' FROM build_jobs WHERE id=%s", source)[0]
        with self.db.pool.connection() as conn, conn.transaction():
            conn.execute("UPDATE build_jobs SET status='failed' WHERE id=%s", (source,))
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan=plan, resume_from={'build_id': source, 'checkpoint': stored})
        self.model.reset()
        with self.tools(*again.get('steps', ())):
            said = self.work(build_id, env)
        self.assertEqual(self.db.one("SELECT evidence_json->'checkpoint'->'codegen_tools' FROM build_jobs WHERE id=%s", source)[0], stored['codegen_tools'])
        return stored, self.read(build_id, said), said

    def test_the_draft_of_another_build_goes_on_and_its_tools_are_not_this_builds(self):
        """The other build paid for its tools and settled it. This build runs none: it checks the best version that was run, and its record counts nothing of theirs."""
        env = {**H.worker_env(), 'OMNI_PLAN_DRIVEN': 'owner', 'OMNI_CODEGEN_TOOLS': 'owner'}
        stored, run, said = self.lost_in_the_tools_and_continued_by_hand(
            env, {**binding(), 'acceptance_criteria': APPROVED}, writes(3, 0), RUN, writes(1, 3), RUN, lost_at=3)
        self.assertEqual((stored['stage'], stored['draft'], stored['codegen_tools']['status']), ('code', True, 'RUNNING'))
        self.assertGreater(stored['codegen_tools']['used']['steps'], 0)
        self.assertEqual((run['status'], run['rounds'], run['calls'], self.ran), ('ready', 0, {}, []), run['error'] or said)
        tools = run['evidence']['codegen_tools']
        self.assertEqual((tools['status'], 'used' in tools, 'earlier_workers' in tools), ('NOT_STARTED', False, False), tools)

    def test_the_plan_of_another_build_goes_on_with_the_tools_own_limits(self):
        """Nothing of the code was kept (no plan drives): this build writes it with its own reservation, so what the other build's tools used does not come off its limits."""
        env = {**H.worker_env(), 'OMNI_CODEGEN_TOOLS': 'owner'}
        stored, run, said = self.lost_in_the_tools_and_continued_by_hand(
            env, None, writes(1, 0), RUN, writes(2, 1), RUN, lost_at=3, steps=(writes(3, 0), RUN, SUBMIT))
        self.assertEqual((stored['stage'], stored['codegen_tools']['status']), ('spec', 'RUNNING'))
        self.assertGreater(stored['codegen_tools']['used']['steps'], 0)
        self.assertEqual((run['status'], run['calls']), ('ready', {'generator': 1, 'step': 3}), run['error'] or said)
        tools = run['evidence']['codegen_tools']
        self.assertEqual((tools['status'], tools['used']['steps'], 'earlier_workers' in tools), ('IMPROVED', 3, False), tools)
        self.assertEqual(tools['used']['cost_usd'], tools['model_cost_usd'])

    def test_without_a_plan_the_tools_keep_no_code(self):
        from omni_prod.build_checkpoint import CheckpointWriter
        kept, write = [], CheckpointWriter.__call__

        def writer(self_, stage, payload):
            kept.append(stage)
            return write(self_, stage, payload)
        with self.tools(writes(3, 0), RUN, SUBMIT), mock.patch.object(CheckpointWriter, '__call__', writer):
            run = self.build(flag='off', OMNI_CODEGEN_TOOLS='owner')
        self.assertEqual((run['status'], run['evidence']['codegen_tools']['status']), ('ready', 'IMPROVED'), run['error'])
        self.assertNotIn('code', kept)


class ALostWriteEndsNoPaidBuild(Live):
    def losing(self, lost) -> tuple[dict, int]:
        """A build in which `lost(n, attempt)` says what happens to the n-th write of the plan's record: None, 'before' (it
        never arrived) or 'after' (it was written and only the answer was lost)."""
        from omni_prod.agent_os import recorder as R
        seen, count = {}, [0]

        def wrap(real):
            def write(rt, tid, *a, **k):
                number = (k.get('evidence') or {}).get('write')
                seen[number] = seen.get(number, 0) + 1
                count[0] = max(count[0], number or 0)
                what = lost(number, seen[number])
                if what == 'before':
                    raise OSError('connection reset')
                out = real(rt, tid, *a, **k)
                if what == 'after':
                    raise OSError('connection reset')
                return out
            return write
        with mock.patch.object(R.AgentRuntime, 'transition', wrap(R.AgentRuntime.transition)), \
                mock.patch.object(R.AgentRuntime, 'charge', wrap(R.AgentRuntime.charge)), mock.patch.object(R, 'WRITE_WAITS', (0, 0)):
            return self.build(), count[0]

    def shape(self, run) -> dict:
        return {k: (t['state'], t['cost'], t['verified_by']) for k, t in run['tasks'].items()}

    def test_every_write_lost_once_is_written_once(self):
        clean, writes = self.losing(lambda n, attempt: None)
        self.assertEqual(clean['status'], 'ready', clean['error'])
        self.assertGreater(writes, 40)
        for what in ('before', 'after'):
            with self.subTest(what):
                run, _ = self.losing(lambda n, attempt: what if attempt == 1 else None)
                self.assertEqual((run['status'], run['calls']), ('ready', clean['calls']), run['error'] or run['said'])
                self.assertEqual(self.shape(run), self.shape(clean))       # the same states, and no cost twice
                self.assertNotIn('unrecorded', run['evidence']['plan_execution'])

    def test_a_write_lost_for_good_waits_and_the_record_catches_up(self):
        clean, _ = self.losing(lambda n, attempt: None)
        run, _ = self.losing(lambda n, attempt: 'before' if n and n % 7 == 0 and attempt <= 3 else None)
        self.assertEqual((run['status'], run['calls']), ('ready', clean['calls']), run['error'] or run['said'])
        self.assertEqual(self.shape(run), self.shape(clean))

    def test_a_record_that_stays_away_is_named_and_the_build_is_delivered(self):
        run, _ = self.losing(lambda n, attempt: 'before' if n and n > 25 else None)
        self.assertEqual((run['status'], run['calls']), ('ready', {'architect': 1, 'generator': 1, 'repair': 3}), run['error'] or run['said'])
        missing = run['evidence']['plan_execution']['unrecorded']
        self.assertEqual(missing[0]['error'], 'OSError')
        self.assertIn('T05', {m['task'] for m in missing})
        self.assertGreater(sum(Decimal(m['cost_usd']) for m in missing), 0)


class TheReleasePolicyIsEnforced(Live):
    """Production's setting (OMNI_RELEASE_POLICY=enforce): the real consistency gate, preview smoke and behaviour runner, on an
    app that really runs. A browser stands in for the browser flow and the layout check (`visual` is what it says)."""
    CONTRACT = 'מערכת פנימית לצוות שלי למעקב אחרי השאלת ציוד, בעברית, עם התחברות. בלי מידע אישי. תחליט אתה על השאר'

    def built(self, steps_for, visual='PASS') -> dict:
        from omni_prod import attempt_ledger
        from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor
        from omni_prod.consistency_gate import ConsistencyGateExecutor
        from omni_prod.preview_smoke import PreviewReadyExecutor
        from omni_prod.visual_qa import VisualQAExecutor
        from omni_prod.intake import contract as C
        from tests.sandbox_double import PassedInner
        from tests.test_behavior_acceptance_in_build import NO_LOGIN_SCOPE, repository
        criteria = C.build(complete_brief(self.CONTRACT)).acceptance_criteria
        self.assertEqual({'N1', 'N2'} & {a['covers'] for a in criteria}, {'N1', 'N2'})
        recording, real = attempt_ledger.RecordingExecutor, H.answer

        class Browser(VisualQAExecutor):
            def execute(self, *, repository, spec):
                report = self._inner.execute(repository=repository, spec=spec)
                if report.passed:
                    self.last_visual, self.last_probe = {'status': visual, 'viewports': {}}, {'status': 'pass'}
                return report

        def chain(checks, recorder):
            checks._run = PassedInner()._run
            behaviour = BehaviorAcceptanceExecutor(PreviewReadyExecutor(ConsistencyGateExecutor(recording(checks, recorder))))
            behaviour.scope = NO_LOGIN_SCOPE
            return Browser(behaviour)

        def answer(role, user):
            if role == 'architect':
                return real(role, user)
            steps = json.loads(repository(False)['.omni/project.json'])['web_saas_acceptance']['personas'][0]['steps']
            ids = ['A1'] + [f"APPROVED-{a['id']}" for a in criteria if steps_for(a)]
            page = ('<!doctype html><html lang=\\"he\\" dir=\\"rtl\\"><head><title>Equipment loans</title><style>body{font-family:sans-serif;'
                    'margin:2rem;color:#222}form{display:grid;gap:1rem;max-width:30rem}input{padding:.7rem}</style></head><body><main>'
                    '<h1>Equipment loans</h1><p>Every loan of the team, who has it and until when.</p><form method=\\"post\\" '
                    'action=\\"/api/items\\"><label for=\\"n\\">Item</label><input id=\\"n\\" name=\\"n\\"><button>Add</button></form>'
                    '</main></body></html>')
            files = repository(False, [{**s, 'acceptance_ids': ids} for s in steps])
            return {'files': [{'path': 'app.py', 'content': 'VERSION = 3\n' + re.sub(
                r'<!doctype html>.*?</html>', lambda m: page, files['app.py'])},
                              {'path': '.omni/project.json', 'content': files['.omni/project.json']}]}
        with mock.patch.object(attempt_ledger, 'RecordingExecutor', chain), mock.patch.object(H, 'answer', answer):
            return self.build(plan={**binding(), 'acceptance_criteria': criteria}, OMNI_RELEASE_POLICY='enforce')

    def rows(self, run) -> dict:
        return {c['check']: c for c in run['evidence']['quality_report']['checks']}

    def test_criteria_no_http_step_can_prove_do_not_stop_the_release_and_are_said(self):
        run = self.built(lambda a: a['covers'] not in ('N1', 'N2'))
        self.assertEqual((run['status'], run['rounds']), ('ready', 0), run['error'] or run['said'])
        rows = self.rows(run)
        self.assertEqual(rows['approved_criteria_covered']['status'], 'PASS')
        outside = rows['approved_criteria_outside_http']
        self.assertEqual((outside['status'], outside['required']), ('NOT_RUN', False))       # the direction check is off here
        self.assertIn('APPROVED-AC4: visual_layout_desktop_mobile PASS', outside['detail'])
        self.assertIn('APPROVED-AC3: rtl_verification NOT_RUN', outside['detail'])
        self.assertIn('approved_criteria_outside_http', {n['check'] for n in run['evidence']['quality_report']['not_run']})

    def test_a_layout_finding_is_said_on_the_criterion_it_is_about(self):
        run = self.built(lambda a: a['covers'] not in ('N1', 'N2'), visual='FINDINGS')
        self.assertEqual(run['status'], 'ready', run['error'])                                # as on every build: the row advises
        self.assertEqual(self.rows(run)['approved_criteria_outside_http']['status'], 'FAIL')

    def test_a_criterion_an_http_step_can_prove_still_needs_one(self):
        run = self.built(lambda a: a['covers'] not in ('N1', 'N2', 'F2'))
        self.assertEqual(run['status'], 'failed')
        self.assertEqual(self.rows(run)['approved_criteria_covered']['status'], 'FAIL')
        self.assertIn('without a passing step: APPROVED-AC2', self.rows(run)['approved_criteria_covered']['detail'])

    def test_the_language_and_the_layout_are_the_only_ones(self):
        from omni_prod.planning.contracts import judged_outside_http as judged
        self.assertEqual(judged({'covers': 'N1', 'given_when_then': 'Verified: Hebrew, right-to-left'}), (True, 'rtl_verification'))
        self.assertEqual(judged({'covers': 'N1', 'given_when_then': 'Verified: Hebrew (RTL) with English'}), (True, None))
        self.assertEqual(judged({'covers': 'N2'}), (True, 'visual_layout_desktop_mobile'))
        for covers in ('F1', 'F2', 'F3', 'N3', 'N4', 'S1', '', None):
            self.assertEqual(judged({'covers': covers}), (False, None), covers)

    def test_a_criterion_whose_words_were_changed_is_not_the_approved_one(self):
        from omni_prod.planning.contracts import spec_problems
        from omni_prod.product_spec import ProductSpec
        from omni_prod.worker_tasks import merge_approved_criteria
        asked = [*APPROVED, {'id': 'AC3', 'covers': 'N2', 'given_when_then': 'Verified: Responsive on desktop and mobile'}]
        spec = merge_approved_criteria(model_spec(), asked)
        self.assertEqual(spec_problems(spec, asked), [])
        self.assertNotIn('APPROVED-AC3', {a.id for a in spec.acceptance})
        for part, key, words in (('acceptance', 'APPROVED-AC2', 'changed the words of the approved criterion APPROVED-AC2'),
                                 ('requirements', 'APPROVED-N2', 'APPROVED-AC3 is not in the spec')):
            d = copy.deepcopy(spec.to_dict())
            next(x for x in d[part] if x['id'] == key)['text'] = 'something easier'
            self.assertIn(words, '; '.join(spec_problems(ProductSpec.from_dict(d), asked)))


class TheTeamOfTheProduct(Live):
    """The production chain (investor_app._verification_executor: the real group and its real checks) on the worker's path. What
    stands in is the sandbox's runner: its answers are written here, and every request passes the real policy. The
    first version fails its behaviour check. The model is the scripted one, so this is a mocked build and not a product."""

    seen = runs_at_once = None      # who counts the runs that are open together, and how many the sandbox says it can run

    def built(self, flag, *, languages=('he',), complexity='standard', api_flag=None, reads='') -> tuple[dict, dict]:
        from omni_prod import attempt_ledger, investor_app
        from omni_prod.intake import contract as C
        from omni_prod.planning.architect import ChiefArchitect
        from tests import test_verification_group as V
        from tests.sandbox_double import RealPolicySandbox
        from tests.test_behavior_acceptance_in_build import repository
        seen, runs_at_once = self.seen, self.runs_at_once
        contract = C.build(complete_brief())
        contract.languages, contract.complexity = list(languages), complexity
        with mock.patch.dict(os.environ, {'OMNI_PLAN_DRIVEN': api_flag or flag or 'off'}):
            plan = ChiefArchitect().plan(contract, account_id=OWNER_ACCOUNT_ID)
        held = {}
        recording, real_answer, real_gateway = attempt_ledger.RecordingExecutor, H.answer, H.scripted_gateway
        passed = {'status': 'PASS', 'summary': 'ok', 'covered_kinds': ['data_create', 'data_read'], 'missing_kinds': [],
                  'checks': [{'id': 's1', 'passed': True, 'kind': 'data_create', 'detail': 'POST returned 201'}]}
        wrong_dir = {'pages': [{'path': '/', 'applicable': True, 'findings': [{'kind': 'RTL_DOC_DIR', 'at': 'html', 'detail': 'no dir'}]}]}
        said = {'behavior-acceptance': 'BEHAVIOR-ACCEPTANCE ' + json.dumps(passed), 'browser-probe': V.BROWSER_OK, 'preview-smoke': '',
                'rtl-verify': 'OMNI_RTL ' + json.dumps(wrong_dir)}

        def runner(request):
            if seen is not None:
                seen.inside(request['build_id'], 0.15)
            if request['build_id'] == 'behavior-acceptance' and 'VERSION = 3' in request['repository']['app.py']:
                return {'returncode': 0, 'stdout': V.BEHAVIOUR_FAIL, 'stderr': ''}
            shot = '\nOMNI_VISUAL_SHOT aGk=' if request['build_id'].startswith('visual') else ''
            return {'returncode': 0, 'stdout': said.get(request['build_id'], V.VISUAL_OK) + shot, 'stderr': ''}

        class Sandbox(RealPolicySandbox):                    # the real request policy; only the runner's answers are written here
            def __init__(self, config, **_):
                super().__init__(runner)
                if runs_at_once is not None:
                    self.parallel_runs = runs_at_once

            def execute(self, *, repository, spec):
                return held['checks'].execute(repository=repository, spec=spec)

        def gateway(url):
            held['gateway'] = real_gateway(url)
            return held['gateway']

        def chain(checks, recorder):
            held['checks'] = recording(checks, recorder)
            env = {'OMNI_SANDBOX_RUNNER_URL': 'http://sandbox.invalid', 'OMNI_SANDBOX_SHARED_SECRET': 'x' * 40}
            with mock.patch.dict(os.environ, env), mock.patch.object(investor_app, 'RemoteSandboxRepositoryExecutor', Sandbox):
                return investor_app._verification_executor(held['gateway'])._inner    # the quality score passes in this harness

        def answer(role, user):
            if role == 'architect':
                return real_answer(role, user)
            if role == 'other':                                # the design critic and the review
                if seen is not None:
                    seen.inside('a model call', 0.05)
                return {'score': 90, 'summary': 'fine', 'findings': []}
            files = repository(False)
            page = ("<!doctype html><html lang='he' dir='rtl'><head><title>Loans</title><style>body{font-family:sans-serif;margin:2rem;"
                    "color:#222}input{padding:.7rem}</style></head><body><main><h1>Equipment loans</h1><p>Every loan of the team, who "
                    "has it and until when.</p><form method='post' action='/api/items'><label for='n'>Item</label><input id='n' "
                    "name='n'><button>Add</button></form></main>" + reads + "</body></html>")
            app = re.sub(r'<!doctype html>.*?</html>', lambda m: page, files['app.py'])
            return {'files': [{'path': 'app.py', 'content': f"VERSION = {3 if role == 'generator' else 4}\n" + app},
                              {'path': '.omni/project.json', 'content': files['.omni/project.json']}]}
        bound = binding(plan['execution_graph'])
        with mock.patch.object(attempt_ledger, 'RecordingExecutor', chain), mock.patch.object(H, 'answer', answer), \
                mock.patch.object(H, 'scripted_gateway', gateway):
            run = self.build(flag=flag, plan={**bound, 'acceptance_criteria': []})
        return run, plan

    def test_the_worker_closes_the_products_team_and_another_agent_verifies_it(self):
        run, plan = self.built('owner')
        self.assertEqual((run['status'], run['rounds']), ('ready', 1), run['error'] or run['said'][-3000:])
        shown = run['evidence']['plan_execution']
        self.assertEqual((shown['driven'], shown['violation'], len(shown['tasks'])), (True, None, 18))
        t = run['tasks']
        self.assertEqual({t[k]['agent'] for k in ('T16', 'T17', 'T18')}, {m['agent'] for m in plan['team']['members']})
        self.assertEqual((t['T18']['agent'], t['T18']['state'], t['T18']['verified_by']),
                         ('database_agent', 'SUCCEEDED', 'quality_gate_agent'), t['T18'])
        # this page reads no data: the screen-state check passes over nothing, and its task does not claim a success
        self.assertEqual((run['evidence']['app_states']['last']['status'], run['evidence']['app_states']['last']['data_screens']),
                         ('pass', 0))
        self.assertEqual((t['T17']['state'], t['T17']['verified_by'], t['T17']['evidence']['note']),
                         ('CANCELLED', None, 'its check did not judge this version'), t['T17'])
        # the right-to-left run (the worker's own gate, warning) found a fault: its task says so, and the build is still delivered
        self.assertEqual((t['T16']['state'], t['T16']['evidence']['said']), ('FAILED', 'RTL_DOC_DIR'), t['T16'])
        self.assertNotIn('team', shown)

    def test_a_data_screen_without_its_states_is_said_on_its_task(self):
        run, _ = self.built('owner', reads="<script>fetch('/api/items').then(r=>r.json()).then(x=>document.body.append(x.length))</script>")
        task = run['tasks']['T17']
        self.assertEqual((run['status'], task['state']), ('ready', 'FAILED'), (run['error'], task))

    def test_a_driven_plan_made_where_the_flag_was_off_says_that_it_has_no_team(self):
        run, plan = self.built('owner', api_flag='off')
        shown = run['evidence']['plan_execution']
        self.assertEqual((run['status'], len(run['tasks']), 'team' in plan), ('ready', 15, False), run['error'])
        self.assertIn('the API reads its own environment', shown.get('team', ''))

    def test_the_same_build_with_the_flag_off_has_mains_tasks_and_calls(self):
        driven, _ = self.built('owner')
        run, plan = self.built('off')
        self.assertEqual((run['status'], run['rounds'], run['calls']), ('ready', 1, driven['calls']), run['error'])
        self.assertEqual((len(run['tasks']), 'team' in plan, 'plan_execution' in run['evidence']), (15, False, False))

    def test_independent_checks_run_together_and_the_build_is_that_of_one_at_a_time(self):
        from tests.test_plan_layers import Together
        seen, one = Together(), Together()
        self.seen, self.runs_at_once = seen, 3
        run, _ = self.built('owner')
        self.seen, self.runs_at_once = one, None
        alone, _ = self.built('owner')                          # a sandbox that does not say how many it can run
        self.assertEqual((run['status'], run['rounds']), ('ready', 1), run['error'] or run['said'][-3000:])
        rounds, single = [r['tasks']['T05']['evidence']['rounds'] for r in (run, alone)]
        for ran in (r['post_build'] for r in rounds):
            self.assertEqual({c['task'] for c in ran['checks'] if c['batch'] == 1}, {'T08', 'T09', 'T10'})
            self.assertEqual((ran['width'], ran['most_at_once'], ran['checks'][-1]['task']), (3, 3, 'T15'))
        self.assertEqual((seen.most, one.most, single[0]['post_build']['width']), (3, 1, 1))
        # the behaviour check failed, the two beside it still answered, and only that failure went back
        self.assertEqual([r['failed_checks'] for r in rounds], [['BEHAVIOR'], []])
        self.assertEqual([r['failed_checks'] for r in single], [['BEHAVIOR'], []])
        # as many model calls and sandbox runs, and the same states of the tasks
        self.assertEqual((run['calls'], sorted(seen.order)), (alone['calls'], sorted(one.order)))
        self.assertEqual({k: t['state'] for k, t in run['tasks'].items()}, {k: t['state'] for k, t in alone['tasks'].items()})

    def test_a_stop_inside_a_layer_ends_the_build_and_what_ran_is_written_down(self):
        from omni_prod.build_control import BuildCancelled
        from tests.test_plan_layers import Together

        class Stopped(Together):
            def inside(self, name, seconds=0.05):
                super().inside(name, seconds)
                if name == 'browser-probe':
                    raise BuildCancelled('stopped by its owner')
        self.seen, self.runs_at_once = Stopped(), 3
        run, _ = self.built('owner')
        self.assertNotEqual(run['status'], 'ready')
        row = run['tasks']['T05']['evidence']['rounds'][-1]
        self.assertEqual((row['passed'], row['post_build']['width']), (None, 3), row)
        self.assertEqual([c['check'] for c in row['post_build']['checks'] if 'stopped by its owner' in c.get('ended_by', '')], ['BROWSER'])
        self.assertNotIn('REVIEW', [c['check'] for c in row['post_build']['checks']])

    def test_with_the_flag_off_nobody_asks_a_wide_sandbox_for_more_than_one(self):
        from tests.test_plan_layers import Together
        seen, one = Together(), Together()
        self.seen, self.runs_at_once = seen, 3
        run, _ = self.built('off')
        self.seen, self.runs_at_once = one, None
        self.built('owner')
        self.assertEqual((run['status'], seen.most, seen.order), ('ready', 1, one.order), run['error'])
        self.assertNotIn('rounds', run['tasks']['T05']['evidence'])


class OffIsMain(Live):
    def test_off_unset_and_another_account_leave_the_build_as_it_was(self):
        """Nothing of the plan runs: no hook on the engine, no code checkpoint, no new evidence, as many model calls."""
        from omni_prod.autonomous_core import AutonomousProductEngine
        from omni_prod.build_checkpoint import CheckpointWriter
        hooks, stages = [], []
        build, write = AutonomousProductEngine.build, CheckpointWriter.__call__

        def engine_build(engine, *a, **k):
            hooks.append(engine.task_hook)
            return build(engine, *a, **k)

        def writer(self_, stage, payload):
            stages.append(stage)
            return write(self_, stage, payload)
        with mock.patch.object(AutonomousProductEngine, 'build', engine_build), \
                mock.patch.object(CheckpointWriter, '__call__', writer):
            runs = {'unset': self.build(flag=None), 'off': self.build(flag='off'), 'empty': self.build(flag=''),
                    'another account': self.build(account=f'usr_{uuid.uuid4().hex[:12]}'),
                    'another account, unset': self.build(flag=None, account=f'usr_{uuid.uuid4().hex[:12]}')}
        self.assertEqual(hooks, [None] * 5)
        self.assertEqual(stages, ['spec', 'round', 'round', 'round', 'finished'] * 5)
        for name, run in runs.items():
            with self.subTest(name):
                self.assertEqual((run['status'], run['rounds']), ('ready', 3), run['error'] or run['said'])
                self.assertEqual(run['calls'], {'architect': 1, 'generator': 1, 'repair': 3})
                self.assertNotIn('plan_execution', run['evidence'])
                self.assertEqual(sorted(run['evidence']), sorted(
                    runs['another account, unset' if name.startswith('another') else 'unset']['evidence']))
                self.assertFalse([k for t in run['tasks'].values() for k in t['evidence']
                                  if k in ('verification', 'inputs', 'output', 'rounds', 'returns')])
        # a plan that could not drive a build does not disturb one it only records
        bad = self.build(flag='off', plan=binding(altered(BAD_PLANS['no expected output'][0])))
        self.assertEqual(bad['status'], 'ready', bad['error'])


class ARestartRepeatsNoFinishedPaidWork(Live):
    def killed_then_continued(self, *, flag, version, then=None) -> tuple[dict, dict]:
        """The worker process is killed while `version` is being verified; the janitor requeues; a second process continues."""
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID,
                                  execution_plan={**binding(), 'acceptance_criteria': APPROVED})
        marker = os.path.join(self.store, f'marker-{uuid.uuid4().hex[:8]}')
        env = {**H.worker_env(), 'OMNI_PLAN_DRIVEN': flag, 'PYTHONPATH': str(ROOT)}
        cmd = [sys.executable, '-m', 'tests.crash_resume_harness', '--worker', '--database-url', self.db.url, '--build-id',
               build_id, '--model-url', self.model.url, '--store', self.store]
        self.model.reset()
        first = subprocess.Popen([*cmd, '--kill-on-version', str(version), '--marker', marker], cwd=ROOT, env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.monotonic() + 60
        while not os.path.exists(marker) and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        first.kill()
        said, _ = first.communicate(timeout=30)
        self.assertEqual(first.returncode, -signal.SIGKILL, said[-1500:])
        lost = self.model.count()
        at_kill = self.db.one("SELECT evidence_json->'checkpoint'->>'stage' FROM build_jobs WHERE id=%s", build_id)[0]
        out, _ = janitor(self.db.pool)
        self.assertEqual(out['resumed'], [build_id])
        self.model.reset()
        done = subprocess.run(cmd, cwd=ROOT, env={**env, 'OMNI_PLAN_DRIVEN': then or flag}, capture_output=True, text=True, timeout=90)
        return {'calls': lost, 'checkpoint': at_kill}, self.read(build_id, done.stdout + done.stderr)

    def test_code_that_was_paid_for_is_verified_and_never_written_again(self):
        lost, run = self.killed_then_continued(flag='owner', version=0)
        self.assertEqual(lost, {'calls': {'architect': 1, 'generator': 1}, 'checkpoint': 'code'})
        self.assertEqual((run['status'], run['rounds']), ('ready', 3), run['error'] or run['said'][-1500:])
        self.assertEqual(run['calls'], {'repair': 3})                      # no architect, no generator
        t = run['tasks']
        self.assertTrue(all('carried_from' in t[k]['evidence'] for k in ('T03', 'T04')))
        self.assertEqual(t['T04']['evidence']['verification']['result'], 'PASS')     # its free check ran on the stored bytes
        self.assertEqual(t['T04']['evidence']['inputs']['product_spec'], t['T03']['evidence']['output']['ref'])

    def test_a_restart_in_a_repair_round_keeps_the_tasks_and_their_evidence(self):
        lost, run = self.killed_then_continued(flag='owner', version=2)
        self.assertEqual(lost, {'calls': {'architect': 1, 'generator': 1, 'repair': 2}, 'checkpoint': 'round'})
        self.assertEqual((run['status'], run['rounds']), ('ready', 3), run['error'] or run['said'][-1500:])
        self.assertEqual(run['calls'], {'repair': 2})
        self.assertEqual(run['tasks']['T04']['evidence']['verification']['result'], 'PASS')
        self.assertEqual([r['passed'] for r in run['tasks']['T05']['evidence']['rounds']][-1], True)


    def test_a_build_begun_with_the_flag_off_is_finished_the_way_it_began(self):
        lost, run = self.killed_then_continued(flag='off', then='owner', version=1)
        self.assertEqual(lost['checkpoint'], 'round')
        self.assertEqual((run['status'], run['calls']), ('ready', {'repair': 3}), run['error'] or run['said'][-1500:])
        shown = run['evidence']['plan_execution']
        self.assertEqual(shown, {'driven': False, 'reason': 'the build continues from a checkpoint written without the plan'})

    def test_a_worker_lost_while_refused_code_was_being_repaired_leaves_the_code_task_open(self):
        """The checkpoint holds code its own check refused. The task stays open, and what passes at the end is the patch."""
        self.assertIn('carried_from', self.refused_code_continued(by_hand=False)['evidence'])

    def test_a_failed_build_continued_by_hand_does_not_call_refused_code_done(self):
        """That is a new build: it has no record of the one that wrote the code, so the stored version is checked again."""
        self.refused_code_continued(by_hand=True)

    def refused_code_continued(self, *, by_hand: bool) -> dict:
        real = H.answer

        class Lost(BaseException):
            pass

        def first(role, user):
            if role == 'generator':
                return {'files': [{'path': 'app.py', 'content': MISSING}, {'path': 'helpers.py', 'content': 'other = 1\n'}]}
            return real(role, user)
        from omni_prod.autonomous_core import AutonomousProductEngine

        def die(engine, repo, failures):
            raise Lost()
        plan = {**binding(), 'acceptance_criteria': APPROVED}
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan=plan)
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        with mock.patch.object(H, 'answer', first), mock.patch.object(AutonomousProductEngine, '_repair_summary', die), \
                mock.patch.object(PlanBoundRecorder, 'finish', lambda *a, **k: None), self.assertRaises(Lost):
            self.work(build_id)
        self.assertEqual(self.db.one("SELECT evidence_json->'checkpoint'->>'stage' FROM build_jobs WHERE id=%s", build_id)[0], 'round')
        if by_hand:
            stored = self.db.one("SELECT evidence_json->'checkpoint' FROM build_jobs WHERE id=%s", build_id)[0]
            first_build, build_id = build_id, H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan=plan)
            with self.db.pool.connection() as conn, conn.transaction():
                conn.execute("UPDATE build_jobs SET status='failed' WHERE id=%s", (first_build,))
                conn.execute("UPDATE build_jobs SET evidence_json = evidence_json || jsonb_build_object('resume_from', %s::jsonb) "
                             "WHERE id=%s", (json.dumps({'build_id': first_build, 'checkpoint': stored}), build_id))
        else:
            self.assertEqual(janitor(self.db.pool)[0]['resumed'], [build_id])
        states, record = [], PlanBoundRecorder._carry_plan

        def carried(rec, resume):
            record(rec, resume)
            states.append(rec.rt.get(rec.by_stage['codegen'])['state'])

        def patch(role, user):
            return {'files': [{'path': 'app.py', 'content': 'VERSION = 3\n'}]} if role == 'repair' else real(role, user)
        self.model.reset()
        with mock.patch.object(H, 'answer', patch), mock.patch.object(PlanBoundRecorder, '_carry_plan', carried):
            self.work(build_id)
        run = self.read(build_id)
        self.assertEqual((run['status'], run['calls']), ('ready', {'repair': 1}), run['error'])
        self.assertEqual(states, ['REPAIRING'])
        code = run['tasks']['T04']
        self.assertEqual((code['state'], code['evidence']['verification']['result']), ('SUCCEEDED', 'PASS'))
        for stage in ('T03', 'T05'):
            self.assertEqual(run['tasks'][stage]['evidence']['verification']['result'], 'PASS', stage)
        return code

    def test_a_build_that_used_its_repair_rounds_continues_with_new_ones(self):
        """The continuing build is a new one: the limit counts its own rounds, not those of the build it continues."""
        plan = {**binding(), 'acceptance_criteria': APPROVED}
        for commit in (None, 'c' * 40):          # the stored report is checked again, and it is believed
            with self.subTest(commit=commit):
                env = {**H.worker_env(), 'OMNI_PLAN_DRIVEN': 'owner', **({'OMNI_SOURCE_COMMIT': commit} if commit else {})}
                source = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan=plan)
                self.work(source, env, rounds=2)
                failed = self.read(source)
                self.assertEqual((failed['status'], failed['error_code'], failed['rounds'], failed['evidence']['checkpoint']['stage']),
                                 ('failed', 'verification_failed', 2, 'finished'), failed['error'])
                build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan=plan,
                                          resume_from={'build_id': source, 'checkpoint': failed['evidence']['checkpoint']})
                self.model.reset()
                run = self.read(build_id, self.work(build_id, env, rounds=2))
                self.assertEqual((run['status'], run['rounds'], run['calls']), ('ready', 1, {'repair': 1}), run['error'] or run['said'][-1500:])
                self.assertEqual([(k, run['tasks'][k]['state']) for k in ('T04', 'T05', 'T06')], [(k, 'SUCCEEDED') for k in ('T04', 'T05', 'T06')])

    def test_only_a_build_that_continues_another_one_is_asked_for_the_clips_that_build_paid_for(self):
        """The worker's own call (game_free/collect_videos.py): after the engine, with what the claim says, and what it gives back is what is delivered."""
        from omni_prod.game_free import collect_videos as C
        real, asked = C.run, []

        def run(engine, result, **kw):
            asked.append((result.status, kw))
            engine.paid_videos = {'status': 'seen'}
            return real(engine, result, **kw)
        env = {**H.worker_env(), 'OMNI_SOURCE_COMMIT': 'c' * 40}
        source = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID)
        with mock.patch.object(C, 'run', run):
            self.work(source, env)
            stored = self.read(source)['evidence']['checkpoint']
            self.assertEqual((stored['stage'], stored['report_passed']), ('finished', True))
            build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, resume_from={'build_id': source, 'checkpoint': stored})
            said = self.work(build_id, env)
        self.assertEqual(asked, [('ready', {'resumed_stage': None, 'continues': False, 'recovered': False}),
                                 ('ready', {'resumed_stage': 'finished', 'continues': True, 'recovered': False})], said[-1500:])
        self.assertEqual(self.read(build_id)['evidence']['game_paid_videos'], {'status': 'seen'})

    def lost_after_it_passed(self, *, commit=None, refuse=False) -> dict:
        """The worker is lost when the loop has ended on a version that passed; a second one continues. `commit`: what both run
        (None: not known, so the stored report is not believed). `refuse`: the checks no longer pass the stored version once."""
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport

        class Lost(BaseException):
            pass
        env = {**H.worker_env(), 'OMNI_PLAN_DRIVEN': 'owner', **({'OMNI_SOURCE_COMMIT': commit} if commit else {})}
        build_id = H.create_build(self.db.pool, account=OWNER_ACCOUNT_ID, execution_plan={**binding(), 'acceptance_criteria': APPROVED})
        with mock.patch('omni_prod.game_free.picture_returns.run', side_effect=Lost()), \
                mock.patch.object(PlanBoundRecorder, 'finish', lambda *a, **k: None), self.assertRaises(Lost):
            self.work(build_id, env)
        stored = self.db.one("SELECT evidence_json->'checkpoint' FROM build_jobs WHERE id=%s", build_id)[0]
        self.assertEqual((stored['stage'], stored['report_passed']), ('finished', True))
        self.assertEqual(janitor(self.db.pool)[0]['resumed'], [build_id])
        real, seen = H.ProductChecks.execute, []

        def checks(chain, *, repository, spec):
            seen.append(1)
            if refuse and len(seen) == 1:
                return ExecutionReport(False, (AcceptanceFailure('A1', 'VERSION is 3; the new check refuses it', ''),), '')
            return real(chain, repository=repository, spec=spec)
        self.model.reset()
        with mock.patch.object(H.ProductChecks, 'execute', checks):
            said = self.work(build_id, env)
        return {**self.read(build_id, said), 'checked': len(seen)}

    def test_a_passed_version_that_other_code_checks_again_is_a_run_of_the_plan(self):
        run = self.lost_after_it_passed()
        self.assertEqual((run['status'], run['calls'], run['checked']), ('ready', {}, 1), run['error'])
        t = run['tasks']
        self.assertEqual([(k, t[k]['state']) for k in ('T04', 'T05', 'T06')], [(k, 'SUCCEEDED') for k in ('T04', 'T05', 'T06')])
        rows = t['T05']['evidence']['rounds']
        self.assertEqual([(r['passed'], r.get('checked_again')) for r in rows[-2:]], [(True, None), (True, True)])
        self.assertEqual(rows[-1]['repository'], rows[-2]['repository'])
        self.assertNotIn('own report', t['T05']['evidence']['verification']['detail'])

    def test_a_passed_version_that_other_code_refuses_goes_back_to_the_repairer(self):
        run = self.lost_after_it_passed(refuse=True)
        self.assertEqual((run['status'], run['calls'], run['checked']), ('ready', {'repair': 1}, 2), run['error'])
        self.assertEqual([r['passed'] for r in run['tasks']['T05']['evidence']['rounds'][-3:]], [True, False, True])
        self.assertEqual(run['tasks']['T06']['evidence']['returns'][-1]['failures'][0]['message'], 'VERSION is 3; the new check refuses it')
        self.assertEqual(run['tasks']['T06']['state'], 'SUCCEEDED')

    def test_a_second_check_that_ends_without_an_answer_is_written_down(self):
        real, seen = H.ProductChecks.execute, []

        def broken(chain, *, repository, spec):
            seen.append(1)
            if len(seen) > 4:                       # the build's own four runs, then the second check
                raise RuntimeError('sandbox down, token=sk-ant-api03-' + 'a' * 40)
            return real(chain, repository=repository, spec=spec)
        with mock.patch.object(H.ProductChecks, 'execute', broken):
            run = self.lost_after_it_passed()
        self.assertNotEqual(run['status'], 'ready')
        row = run['tasks']['T05']['evidence']['rounds'][-1]
        self.assertEqual((row['passed'], row['checked_again']), (None, True))
        self.assertTrue(row['ended_by'].startswith('RuntimeError: sandbox down'), row)
        self.assertNotIn('a' * 40, json.dumps(run['tasks'], default=str))
        self.assertEqual(run['tasks']['T06']['evidence']['returns'][-1]['round'], 3)      # nothing was returned for it

    def test_a_run_without_an_answer_is_not_a_round_of_the_next_worker(self):
        rec = SimpleNamespace(by_stage={'unit_tests': 'u', 'repair': 'r', 'codegen': 'c'}, plan_task_of={'u': 'T05', 'r': 'T06', 'c': 'T04'},
                              artifacts={})
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        rows = [{'repository': 'a', 'code_accepted': True, 'passed': None, 'ended_by': 'X: y'},
                {'repository': 'a', 'code_accepted': True, 'passed': False}, {'repository': 'b', 'code_accepted': True, 'passed': True}]
        PlanBoundRecorder._until_checkpoint(rec, {'T05': {'evidence': {'rounds': rows}}},
                                            {'stage': 'round', 'round': 1, 'repository_sha256': 'b'})
        self.assertEqual(rec.rounds, rows)

    def test_an_error_outside_a_verification_run_is_no_round(self):
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        noted = []
        for inside in (False, True):
            rec = SimpleNamespace(enforce=True, in_verification=inside, rounds=[], artifacts={}, check_again=False,
                                  by_stage={'codegen': 'c', 'unit_tests': 'u'}, _last_state=lambda tid: 'RUNNING',
                                  _note=lambda tid, evidence: noted.append(tid))
            PlanBoundRecorder.on_run_ended(rec, RuntimeError('the code writer broke'))
            self.assertEqual((len(rec.rounds), noted), ((1, ['u']) if inside else (0, [])))

    def test_a_passed_version_of_the_same_code_is_not_checked_again(self):
        run = self.lost_after_it_passed(commit='c' * 40)
        self.assertEqual((run['status'], run['calls'], run['checked']), ('ready', {}, 0), run['error'])
        self.assertEqual((run['tasks']['T05']['state'], run['tasks']['T05']['evidence']['verification']['result']), ('SUCCEEDED', 'PASS'))

    def test_a_code_checkpoint_without_the_sum_of_its_version_is_not_used(self):
        from omni_prod.build_checkpoint import CHECKPOINT_VERSION, usable
        h = 'a' * 64
        record = {'version': CHECKPOINT_VERSION, 'resumable': True, 'stage': 'code', 'spec': {'key': 's', 'sha256': h, 'fingerprint': h},
                  'snapshot': {'key': 'r', 'sha256': h, 'zip_sha256': h}}
        self.assertEqual(usable(record), (True, ''))
        for field in ('sha256', 'zip_sha256', 'key'):
            snapshot = {k: v for k, v in record['snapshot'].items() if k != field}
            self.assertEqual(usable({**record, 'snapshot': snapshot})[0], False, field)


@unittest.skipUnless(DATABASE_URL, 'BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
class TheRecorder(unittest.TestCase):
    def setUp(self):
        from omni_prod.db import DatabasePool
        self.pool = DatabasePool(DATABASE_URL)
        self.addCleanup(self.pool.close)

    def recorder(self, **kw):
        from omni_prod.agent_os.recorder import recorder_for
        rec = recorder_for(self.pool, f'bld_{uuid.uuid4().hex}', binding(), enforce=True, **kw)
        rec.reservation = BOUND
        rec.start(from_brief=True)
        return rec

    def passed(self, **kw):
        rec = self.recorder(**kw)
        write_code(rec)
        rec.on_check_start(CODE)
        rec.on_check(True, 'all checks passed')
        return rec

    def finished(self, rec, status='ready') -> dict:
        from omni_prod.agent_os.recorder import STAGE_CHECK, task_report
        rec.finish(status=status, evidence={
            'quality_report': {'decision': 'READY', 'checks': [{'check': c, 'status': 'PASS'} for c in STAGE_CHECK.values()]},
            'economics_settlement': {'cost_basis': {'llm': 'metered'}}})
        return task_report(rec.rt.tasks(rec.run_id))

    def test_every_finished_task_names_a_verifier_that_is_not_its_author(self):
        rows = self.finished(self.passed())
        done = [r for r in rows if r['state'] == 'SUCCEEDED']
        self.assertEqual(len(done), 14)                                # all but the repair nobody needed
        for r in done:
            with self.subTest(r['task']):
                self.assertEqual(r['verified_by_agent'], r['verification']['answers_for_it'])
                self.assertNotEqual(r['verified_by_agent'], r['agent'])

    def test_the_design_review_after_the_product_passed_may_return_it_and_both_returns_are_tasks(self):
        rec = self.passed()
        for passed in (True, False):
            rec.on_model('review')
            rec.on_model('repair')
            rec.on_check_start({'app.py': f'VERSION = {int(passed)}\n'})
            rec.on_check(passed, 'the revision')
        rows = self.finished(rec)
        again = [(r['stage'], r['agent'], r['state'], r['returned_by']) for r in rows if 'again_after' in r]
        self.assertEqual(again, [('repair', 'repair_agent', 'SUCCEEDED', 'T15'), ('unit_tests', 'qa_agent', 'SUCCEEDED', 'T15'),
                                 ('repair', 'repair_agent', 'FAILED', 'T15'), ('unit_tests', 'qa_agent', 'FAILED', 'T15')])
        self.assertIsNone(rec.violation)

    def test_a_refused_revision_is_not_the_version_the_evidence_is_about(self):
        from omni_prod.workspace import _checksum
        rec = self.passed()
        rec.on_model('review')
        rec.on_model('repair')
        rec.on_check_start({'app.py': 'VERSION = 99\n'})
        rec.on_check(False, 'the revision failed')
        refs = {r['stage']: r['output']['ref'] for r in self.finished(rec) if r['state'] == 'SUCCEEDED' and 'again_after' not in r}
        self.assertEqual({refs[s] for s in ('unit_tests', 'preview', 'behavior', 'browser', 'quality_gate', 'release')},
                         {_checksum(CODE)})

    def test_a_restart_keeps_the_cost_of_a_return_after_the_product_passed(self):
        rec = self.passed()
        rec.on_model('review')
        rec.on_model('repair')
        rec.rt.charge(rec.after['repair'], Decimal('0.004'))
        rec.on_check_start(CODE)
        rec.on_check(True, 'ok')
        from omni_prod.agent_os.recorder import recorder_for
        from omni_prod.workspace import _checksum
        again = recorder_for(self.pool, rec.subject_id, binding(), enforce=True)
        again.reservation = BOUND
        again.start(from_brief=True, resume={'stage': 'finished', 'round': 0, 'report_passed': True, 'checkpoint': 'x',
                                             'repository_sha256': _checksum(CODE)})
        rows = {(r['evidence'] or {}).get('plan_task'): r for r in again.rt.tasks(again.run_id)}
        self.assertEqual(Decimal(str(rows['T05']['cost_usd'])) + Decimal(str(rows['T06']['cost_usd'])), Decimal('0.004'))
        self.assertEqual((rows['T04']['state'], rows['T05']['state']), ('SUCCEEDED', 'SUCCEEDED'))

    def test_a_lost_read_does_not_end_the_build(self):
        rec = self.recorder()
        write_code(rec)
        with mock.patch.object(rec.rt, 'get', side_effect=OSError('connection reset')):
            self.assertIs(rec.on_check_start(CODE), True)
            rec.on_check(True, 'ok')
        self.assertEqual({r['task']: r['state'] for r in self.finished(rec)}['T05'], 'SUCCEEDED')

    def slow_commit(self, name: str, change):
        """The first try of one write reaches the database, its COMMIT is slow and the connection falls meanwhile: the caller
        sees an error and tries again while the first try is still being committed."""
        import contextlib
        import threading
        from omni_prod.agent_os.runtime import AgentRuntime
        pool, written, tried = self.pool, threading.Event(), []

        class Conn:
            def __init__(self, conn):
                self.conn = conn

            def execute(self, *a):
                return self.conn.execute(*a)

            @contextlib.contextmanager
            def transaction(self):
                with self.conn.transaction():
                    yield
                    written.set()
                    time.sleep(0.5)

        class Pool:
            @contextlib.contextmanager
            def connection(self):
                with pool.connection() as conn:
                    yield Conn(conn)
        real = getattr(AgentRuntime, name)

        def write(rt, *a, **k):
            if tried:
                return real(rt, *a, **k)
            tried.append(threading.Thread(target=lambda: real(AgentRuntime(Pool()), *a, **k)))
            tried[0].start()
            self.assertTrue(written.wait(5))
            raise OSError('connection reset')
        from omni_prod.agent_os import recorder as R
        with mock.patch.object(AgentRuntime, name, write), mock.patch.object(R, 'WRITE_WAITS', (0, 0)):
            try:
                change()
            finally:
                tried[0].join()

    def test_a_charge_whose_commit_was_slow_is_counted_once(self):
        rec = self.recorder()
        tid = rec.by_stage['cost']
        self.slow_commit('charge', lambda: rec._record(tid, cost=Decimal('0.01')))
        self.assertEqual(Decimal(str(rec.rt.get(tid)['cost_usd'])), Decimal('0.01'))
        self.assertEqual(rec.unrecorded(), [])

    def test_a_move_whose_commit_was_slow_does_not_end_the_build(self):
        rec = self.recorder()
        tid = rec._admit('architecture')
        self.slow_commit('transition', lambda: rec._step(tid, 'VERIFYING', {}))
        self.assertEqual((rec.rt.get(tid)['state'], rec.violation, rec.unrecorded()), ('VERIFYING', None, []))

    def test_a_refused_budget_whose_answer_was_lost_is_still_refused(self):
        from omni_prod.agent_os.runtime import AgentRuntime, RuntimeViolation
        rt = AgentRuntime(self.pool)
        tid = rt.add_task(rt.create_run('build', f'bld_{uuid.uuid4().hex}'), 'coding_agent', budget_usd=Decimal('0.01'))
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeViolation, 'budget 0.01.* exceeded'):
                rt.charge(tid, Decimal('0.02'), evidence={'write': 1}, once=1)
        self.assertEqual(Decimal(str(rt.get(tid)['cost_usd'])), Decimal('0.02'))

    def test_a_handoff_whose_answer_was_lost_is_one_row_and_not_missing(self):
        from omni_prod.agent_os import recorder as R
        rec, real, lost = self.recorder(), R.AgentRuntime.handoff, []
        write_code(rec)

        def handoff(rt, *a, **k):
            real(rt, *a, **k)
            if not lost:
                lost.append(1)
                raise OSError('connection reset')
        with mock.patch.object(R.AgentRuntime, 'handoff', handoff), mock.patch.object(R, 'WRITE_WAITS', (0, 0)):
            rec.on_return(1, [])
        with self.pool.connection() as conn:
            rows = conn.execute('SELECT count(*) FROM agent_handoffs WHERE run_id = %s', (rec.run_id,)).fetchone()[0]
        self.assertEqual((lost, rows, rec.unrecorded()), ([1], 1, []))

    def handoffs(self, rec) -> int:
        with self.pool.connection() as conn:
            return conn.execute('SELECT count(*) FROM agent_handoffs WHERE run_id = %s', (rec.run_id,)).fetchone()[0]

    def test_a_handoff_whose_commit_was_slow_is_one_row(self):
        rec = self.recorder()
        tid = rec.by_stage['codegen']
        self.slow_commit('handoff', lambda: rec._tried(lambda: rec.rt.handoff(tid, 'repair_agent', {'round': 1}, once=True)))
        self.assertEqual(self.handoffs(rec), 1)

    def test_a_handoff_and_a_recovery_that_closes_the_run_do_not_lock_each_other(self):
        import threading
        rec, errors = self.recorder(), []
        tid = rec.by_stage['codegen']

        def handoff():
            try:
                rec.rt.handoff(tid, 'repair_agent', {'round': 1}, once=True)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=handoff)
        with self.pool.connection() as conn, conn.transaction():        # the order of supersede_open_runs: the run, then its tasks
            conn.execute('SELECT 1 FROM agent_runs WHERE id = %s FOR UPDATE', (rec.run_id,))
            thread.start()
            time.sleep(0.4)
            conn.execute("UPDATE agent_tasks SET evidence = evidence || '{}'::jsonb WHERE id = %s", (tid,))
        thread.join()
        self.assertEqual((errors, self.handoffs(rec)), ([], 1))

    def test_a_link_to_the_verifier_and_the_end_of_the_run_that_are_lost_are_named(self):
        from omni_prod.agent_os import recorder as R
        for name, missing in (('verify', 'verified_by'), ('finish_run', 'the end of the run')):
            rec = self.passed()
            with mock.patch.object(rec.rt, name, side_effect=OSError('gone')), mock.patch.object(R, 'WRITE_WAITS', (0, 0)), \
                    self.assertLogs('omni_prod.agent_os.recorder', 'ERROR') as said:
                self.finished(rec)
            self.assertIn('PLAN_RECORD_INCOMPLETE', ' '.join(said.output), name)
            self.assertIn(f"'missing': '{missing}'", ' '.join(said.output))

    def test_a_database_that_came_back_is_asked_again_before_the_evidence_and_at_the_end(self):
        from omni_prod.agent_os import recorder as R
        for losses, ask in ((1, lambda rec: R.plan_evidence(rec)), (30, lambda rec: rec.finish(status='failed', evidence=None))):
            rec = self.recorder()
            with mock.patch.object(rec.rt, 'charge', side_effect=OSError('gone')), mock.patch.object(R, 'WRITE_WAITS', (0, 0)):
                for n in range(losses):
                    rec._note(rec.by_stage['cost'], {'n': n})
            self.assertEqual(len(rec.unrecorded()), losses)
            ask(rec)
            self.assertEqual(rec.unrecorded(), [], losses)

    def test_a_database_that_is_gone_is_asked_a_bounded_number_of_times(self):
        from omni_prod.agent_os import recorder as R
        rec = self.recorder()
        tid, real, asked, gone = rec.by_stage['cost'], rec.rt.charge, [], [True]

        def charge(*a, **k):
            asked.append(1)
            if gone[0]:
                raise OSError('gone')
            return real(*a, **k)
        with mock.patch.object(rec.rt, 'charge', charge), mock.patch.object(R, 'WRITE_WAITS', (0, 0)):
            rec._note(tid, {'n': 0})
            self.assertEqual(len(asked), 3)                    # the first loss is tried three times, the next ones once
            for n in range(1, 20):
                rec._note(tid, {'n': n})
            self.assertEqual(len(asked), 3 + 4)
            self.assertEqual(len(rec.unrecorded()), 20)
            gone[0], rec.lost_in_a_row = False, 1
            self.assertIs(rec._flush(), True)
            gone[0], asked[:] = True, []
            rec._note(tid, {'n': 20})                          # it answered in between: a new loss is a first loss again
            self.assertEqual(len(asked), 3)

    def test_what_is_lost_after_the_evidence_was_written_is_said_in_the_log(self):
        rec = self.recorder()
        with mock.patch.object(rec.rt, 'transition', side_effect=OSError('gone')), mock.patch('time.sleep'), \
                self.assertLogs('omni_prod.agent_os.recorder', 'ERROR') as said:
            rec.finish(status='failed', evidence=None)
        self.assertIn('PLAN_RECORD_INCOMPLETE', ' '.join(said.output))
        self.assertIn("'missing': 'CANCELLED'", ' '.join(said.output))

    def test_a_plan_that_cannot_be_written_down_is_the_platforms_fault_and_one_that_is_refused_is_not(self):
        from omni_prod.agent_os.recorder import PlanUnavailable, PlanViolation, recorder_for
        from omni_prod.agent_os.runtime import RuntimeViolation
        for error, kind in ((OSError('gone'), PlanUnavailable), (RuntimeViolation('not allowed'), PlanViolation)):
            rec = recorder_for(self.pool, f'bld_{uuid.uuid4().hex}', binding(), enforce=True)
            rec.reservation = BOUND
            with mock.patch.object(rec.rt, 'add_task', side_effect=error), mock.patch('time.sleep'):
                with self.assertRaisesRegex(PlanViolation, 'could not be materialized') as said:
                    rec.start(from_brief=True)
            self.assertIs(type(said.exception), kind)
            with self.assertRaises(PlanViolation) as again:
                rec.raise_if_violated()                        # swallowed by a caller, it is raised again as what it was
            self.assertIs(type(again.exception), kind)

    def test_a_stored_version_is_said_to_be_checked_again_only_when_it_was(self):
        from omni_prod import consistency_gate
        from omni_prod.agent_os.recorder import recorder_for
        from omni_prod.workspace import _checksum
        for passed, scans, words in ((True, 0, "the stored version's own report, not checked again here"),
                                     (False, 1, 'the stored version, checked again')):
            rec = recorder_for(self.pool, f'bld_{uuid.uuid4().hex}', binding(), enforce=True)
            rec.reservation = BOUND
            with mock.patch.object(consistency_gate, 'scan', wraps=consistency_gate.scan) as scan:
                rec.start(from_brief=True, resume={'stage': 'round', 'round': 0, 'report_passed': passed, 'checkpoint': 'x',
                                                   'repository_sha256': _checksum(CODE), 'repository': CODE})
            code = rec.rt.get(rec.by_stage['codegen'])
            self.assertEqual((code['state'], code['evidence']['verification']['detail'], scan.call_count),
                             ('SUCCEEDED', words, scans))

    def continued_by_other_code(self, subject_id, *, enforce=True, verify_again=True):
        from omni_prod.agent_os.recorder import recorder_for
        from omni_prod.workspace import _checksum
        rec = recorder_for(self.pool, subject_id, binding(), enforce=enforce)
        rec.reservation = BOUND
        rec.start(from_brief=True, resume={'stage': 'finished', 'round': 0, 'report_passed': True, 'checkpoint': 'x',
                                           'repository_sha256': _checksum(CODE), 'verify_again': verify_again})
        return rec, rec.rt.get(rec.by_stage['unit_tests'])

    def test_a_second_run_of_a_stored_version_is_open_until_it_answers_and_is_kept_by_the_next_restart(self):
        from omni_prod.autonomous_core import ExecutionReport
        first = self.recorder()
        write_code(first)
        first.on_check_start(CODE)
        first.on_report(ExecutionReport(True, (), 'ok'))
        rec, checks = self.continued_by_other_code(first.subject_id)
        self.assertEqual((checks['state'], 'verification' in checks['evidence']), ('RUNNING', False))
        rec.on_check_start(CODE)
        rec.on_report(ExecutionReport(True, (), 'ok'))
        third, checks = self.continued_by_other_code(first.subject_id, verify_again=False)
        self.assertEqual((checks['state'], [r.get('checked_again') for r in checks['evidence']['rounds']]), ('SUCCEEDED', [None, True]))

    def test_a_plan_that_is_only_recorded_carries_a_passed_version_as_before(self):
        self.assertEqual(self.continued_by_other_code(f'bld_{uuid.uuid4().hex}', enforce=False)[1]['state'], 'SUCCEEDED')

    def test_what_the_database_refused_while_it_was_away_is_still_refused(self):
        from omni_prod.agent_os.recorder import PlanViolation
        rec = self.recorder()
        with mock.patch.object(rec.rt, 'transition', side_effect=OSError('gone')), mock.patch('time.sleep'):
            with self.assertRaisesRegex(PlanViolation, 'codegen not admitted'):
                rec._admit('codegen')                       # its spec was never made, whoever is asked
        self.assertEqual(rec.unwritten, [])

    def test_a_version_the_code_check_refused_may_not_pass_the_chain(self):
        from omni_prod.agent_os.recorder import PlanViolation
        rec = self.recorder()
        rec.on_model('architecture')
        rec.on_output('architecture', spec=model_spec())
        rec.on_model('codegen')
        rec.on_output('codegen', repository={'app.py': MISSING, 'helpers.py': 'other = 1\n'})
        self.assertIs(rec.on_check_start(CODE), False)
        with self.assertRaisesRegex(PlanViolation, 'passed a version its own code check refused'):
            rec.on_check(True, 'ok')

    def test_an_account_that_cannot_be_read_is_not_driven_and_the_reason_is_kept(self):
        from omni_prod import worker_tasks as W
        from omni_prod.agent_os.recorder import plan_evidence, recorder_for
        jobs = SimpleNamespace(get_request=mock.Mock(side_effect=OSError('reset')))
        with mock.patch.dict(os.environ, {'OMNI_PLAN_DRIVEN': 'owner'}), \
                mock.patch.object(W, 'execution_plan_binding', return_value=binding()):
            rec = recorder_for(self.pool, 'bld_none', **W.plan_recorder_arguments(self.pool, jobs, 'bld_none'))
        self.assertEqual(plan_evidence(rec)['plan_execution'],
                         {'driven': False, 'reason': 'the account of the build could not be read: OSError'})

    def test_pictures_may_be_looked_at_before_the_engine_starts_and_code_nobody_verified_may_not(self):
        from omni_prod.agent_os.recorder import PlanViolation
        rec = self.recorder()
        rec.on_model('general')
        rec.on_model('review')
        write_code(rec)
        with self.assertRaises(PlanViolation):
            rec.on_model('review')

    def test_the_owners_build_passes_the_plans_money_figure_and_says_so(self):
        records = [SimpleNamespace(kind='provider_call', task_type='codegen', metered_cost_usd=Decimal('1.50'),
                                   authorized_cost_usd=None),
                   SimpleNamespace(kind='provider_call', task_type='general', metered_cost_usd=Decimal('0.002'),
                                   authorized_cost_usd=None)]
        gateway = SimpleNamespace(recorder=SimpleNamespace(records=[]))
        engine = SimpleNamespace(executor=None, max_repair_rounds=6)
        rec = self.recorder(owner_limits=True)
        rec.bind(engine, gateway)
        self.assertEqual((engine.max_repair_rounds, rec.max_repair_rounds), (6, 6))     # the plan says 5; his rounds stand
        rec.on_model('architecture')
        gateway.recorder.records += records
        write_code_after_spec(rec)
        rec.on_check_start(CODE)
        rec.on_check(True, 'ok')
        rows = {r['task']: r for r in self.finished(rec)}
        self.assertEqual(rows['T04']['over_plan_cap'], {'cap_usd': '0.20', 'spent_usd': '1.50', 'stopped': False})
        self.assertEqual(rows['T04']['state'], 'SUCCEEDED')
        self.assertEqual(rows['T14']['outside_plan_usd'], {'general': '0.002'})

    def test_a_key_in_a_failure_message_is_not_kept_in_the_evidence(self):
        from omni_prod.autonomous_core import AcceptanceFailure
        key = 'sk-ant-' + 'api03-' + 'a1B2c3D4' * 6
        rec = self.recorder()
        write_code(rec)
        rec.on_check_start(CODE)
        rec.on_return(1, [AcceptanceFailure('A1', f'the call failed with {key}')])
        kept = str(rec.rt.tasks(rec.run_id))
        self.assertIn('the call failed with', kept)
        self.assertNotIn(key, kept)

    def test_the_writers_look_at_its_own_product_is_part_of_the_code_task(self):
        from omni_prod.agent_os.recorder import PlanViolation
        rec = self.recorder()
        rec.on_model('architecture')
        rec.on_output('architecture', spec=model_spec())
        rec.on_model('codegen')
        rec.on_model('review')
        rec.on_model('codegen')
        rec.on_model('review')
        code = rec.by_stage['codegen']
        self.assertEqual(rec.state[code], 'RUNNING')                       # a look finishes nothing
        rec.on_output('codegen', repository=CODE)
        evidence = next(t for t in rec.rt.tasks(rec.run_id) if t['id'] == code)['evidence']
        self.assertEqual((evidence['writer_look_calls'], evidence['verification']['result']), (2, 'PASS'))
        with self.assertRaisesRegex(PlanViolation, 'review outside an admitted verification run'):
            rec.on_model('review')                                         # handed over and not verified yet

    def test_every_web_plan_uses_only_skills_its_agents_may_use(self):
        """agent_os.resolver asks for skills no agent may use (rtl_implementation, auth_test, touch_controls ...). It names what
        a product needs; the plan's skills are the architect's, so a request of that kind is no PlanViolation."""
        from omni_prod.agent_os.agents import BY_KEY
        from omni_prod.agent_os.recorder import recorder_for
        from omni_prod.agent_os.resolver import required_skills
        from omni_prod.intake import contract as C
        from omni_prod.planning.architect import ChiefArchitect
        from omni_prod.planning.contracts import plan_problems
        from omni_prod.planning.graph import ExecutionGraph
        allowed = {s for a in BY_KEY.values() for s in a.allowed_skills}
        for words in ('מערכת פנימית לצוות שלי למעקב אחרי השאלת ציוד, בעברית, עם התחברות. בלי מידע אישי. תחליט אתה על השאר',
                      'I need an internal tool for my team to track touch screen orders, in English, with login. No personal data. You decide the rest'):
            with self.subTest(words[:20]):
                asked = required_skills({'prompt': words, 'user_roles': ['admin', 'member']})
                self.assertIn('auth_test', asked)
                contract = C.build(complete_brief(words))
                graph = ChiefArchitect().plan(contract)['execution_graph']
                self.assertEqual({t['stage'] for t in graph['tasks']}, {t['stage'] for t in plan_graph()['tasks']})
                self.assertEqual(plan_problems(ExecutionGraph.from_dict(graph)), [])
                self.assertLessEqual({s for t in graph['tasks'] for s in t['required_skills']}, allowed)
                rec = recorder_for(self.pool, f'bld_{uuid.uuid4().hex}', binding(graph), enforce=True)
                rec.reservation = BOUND
                rec.start(from_brief=True)                                  # each task is written with its skills, or this raises
                self.assertEqual(len(rec.rt.tasks(rec.run_id)), len(graph['tasks']))

    def test_a_game_keeps_its_own_builder(self):
        from omni_prod import worker_tasks as W
        from omni_prod.game_kit import builder
        jobs = SimpleNamespace(get_request=lambda b: {'user_id': OWNER_ACCOUNT_ID})
        with mock.patch.dict(os.environ, {'OMNI_PLAN_DRIVEN': 'owner'}), mock.patch.object(builder, 'is_game_build', return_value=True):
            args = W.plan_recorder_arguments(self.pool, jobs, 'bld_none')
        from omni_prod.agent_os.recorder import plan_evidence, recorder_for
        self.assertIn('game builder', plan_evidence(recorder_for(self.pool, 'bld_none', **args))['plan_execution']['reason'])


def write_code_after_spec(rec) -> None:
    from tests.test_plan_driven_execution import model_spec
    rec.on_output('architecture', spec=model_spec())
    rec.on_model('codegen')
    rec.on_output('codegen', repository=CODE)


class TheFlag(unittest.TestCase):
    def test_off_owner_and_nothing_else(self):
        from omni_prod.feature_flags import plan_driven
        for value, owner in ((None, False), ('', False), ('off', False), ('owner', True)):
            with self.subTest(value), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop('OMNI_PLAN_DRIVEN', None)
                if value is not None:
                    os.environ['OMNI_PLAN_DRIVEN'] = value
                self.assertEqual((plan_driven(OWNER_ACCOUNT_ID), plan_driven('usr_other'), plan_driven(None)), (owner, False, False))
        for value in ('1', '0', 'all', 'on'):
            with self.subTest(value), mock.patch.dict(os.environ, {'OMNI_PLAN_DRIVEN': value}):
                with self.assertRaises(ValueError):
                    plan_driven('usr_other')


if __name__ == '__main__':
    unittest.main()
