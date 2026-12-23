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

    def work(self, build_id: str, env: dict | None = None, capability_stage=None) -> str:
        args = SimpleNamespace(database_url=self.db.url, build_id=build_id, model_url=self.model.url, store=self.store,
                               kill_on_version=None, marker=None, capability_stage=capability_stage)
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
            self.assertEqual((run['error_code'], run['calls'], paid), ('plan_violation', {}, []))

    def test_a_bad_value_of_the_flag_ends_the_build_by_name(self):
        for value in ('1', 'all', 'yes'):
            with self.subTest(value):
                run = self.build(flag=value)
                self.assertEqual((run['status'], run['error_code'], run['calls']), ('failed', 'plan_violation', {}))
                self.assertIn(f"OMNI_PLAN_DRIVEN must be 'off' or 'owner', not {value!r}", run['error'])

    def test_a_bad_value_is_an_error_on_a_route_the_plan_does_not_drive_too(self):
        from omni_prod import site_content
        with mock.patch.object(site_content, 'on_route', return_value=True):
            for account in (OWNER_ACCOUNT_ID, f'usr_{uuid.uuid4().hex[:12]}'):
                run = self.build(flag='ownr', account=account)
                self.assertEqual((run['status'], run['error_code'], run['calls']), ('failed', 'plan_violation', {}))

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

    def test_nothing_more_is_kept_when_no_plan_drives(self):
        kept, run = self.written_with_tools('off')
        self.assertEqual((run['status'], [k for k in kept if k[0] == 'code']), ('ready', []), run['error'])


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
        self.assertEqual(janitor(self.db.pool)[0]['resumed'], [build_id])

        def patch(role, user):
            return {'files': [{'path': 'app.py', 'content': 'VERSION = 3\n'}]} if role == 'repair' else real(role, user)
        self.model.reset()
        with mock.patch.object(H, 'answer', patch):
            self.work(build_id)
        run = self.read(build_id)
        self.assertEqual((run['status'], run['calls']), ('ready', {'repair': 1}), run['error'])
        code = run['tasks']['T04']
        self.assertEqual((code['state'], code['evidence']['verification']['result']), ('SUCCEEDED', 'PASS'))
        self.assertIn('carried_from', code['evidence'])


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

    def test_one_lost_connection_does_not_end_the_build_and_a_dead_one_is_named(self):
        from omni_prod.agent_os.recorder import PlanViolation
        rec = self.recorder()
        write_code(rec)
        real, left = rec.rt.get, [1]

        def get(tid):
            if left[0]:
                left[0] -= 1
                raise OSError('connection reset')
            return real(tid)
        with mock.patch.object(rec.rt, 'get', get):
            self.assertIs(rec.on_check_start(CODE), True)
            left[0] = 99
            with self.assertRaisesRegex(PlanViolation, 'could not be read: OSError'):
                rec.on_check_start(CODE)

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
