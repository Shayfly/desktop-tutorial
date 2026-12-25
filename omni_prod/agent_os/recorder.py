"""Records a real build as a durable agent task graph (autonomous completion §12).

Wired into BuildControl: every model call and every sandbox run of the real
pipeline becomes a task of the agent that does that work; the end of the build
adds the browser, acceptance, security, cost, release and quality-gate tasks
from the build's own evidence, with independent verification links. These
rows are what the capability auditor reads as runtime truth ("this agent ran
and another agent verified it"). Recording is best effort: it never changes a
build's outcome.
"""
from __future__ import annotations

import logging
import time
import uuid
from decimal import Decimal

from .runtime import ALLOWED, AgentRuntime, RuntimeViolation

_log = logging.getLogger(__name__)

MODEL_TASK_AGENT = {
    'architecture': ('architecture_agent', ('data_model_design', 'api_contract_design')),
    'codegen': ('coding_agent', ('file_create',)),
    'repair': ('repair_agent', ('minimal_patch_generation', 'repair_execution')),
    'review': ('code_review_agent', ('xss_check',)),
    'modification': ('product_evolution_agent', ('file_modify',)),
    'classification': ('product_evolution_agent', ()),
}

# S4.2: the work a checkpoint holds, by its stage (autonomous_core.RESUME_STAGES): the spec, and from round 0 on the
# generated code too. A build that continues carries those tasks into its run instead of running them again.
COVERED_STAGES = {'spec': ('architecture',), 'code': ('architecture', 'codegen'), 'round': ('architecture', 'codegen'),
                  'finished': ('architecture', 'codegen')}
COVERED_AGENTS = {stage: tuple(MODEL_TASK_AGENT[s][0] for s in stages) for stage, stages in COVERED_STAGES.items()}
_LOST = 'worker lost'     # how supersede_open_runs marks a task the lost worker had not finished


class BuildAgentRecorder:
    def __init__(self, pool, subject_id: str, *, subject_kind: str = 'build', budget_usd=None):
        self.rt = AgentRuntime(pool)
        self.subject_id = subject_id
        self.subject_kind = subject_kind
        self.budget = budget_usd
        self.run_id = None
        self.current = None        # (task_id, agent_key)
        self.done: dict[str, str] = {}  # agent_key -> last SUCCEEDED task id
        self.failed_qa = False
        self.carried: list[dict] = []   # S4.2: the lost worker's tasks this run carries (old id -> new id)

    def _safe(self, fn, *a, **k):
        try:
            return fn(*a, **k)
        except Exception as exc:  # recording must never fail the build
            _log.warning('agent recorder: %s', exc)
            return None

    def _carry_task(self, old_run: str, task: dict, state: str, resume: dict, note: str = '') -> str | None:
        """One task of the lost worker's run, recorded in this run with its state and cost and where it came from."""
        evidence = {'carried_from': {'run': old_run, 'task': task['id']}, 'checkpoint': resume.get('checkpoint')}
        if note:
            evidence['note'] = note
        tid = self.rt.add_task(self.run_id, task['agent_key'], skills=list(task.get('skill_keys') or ()),
                               evidence=evidence)
        self.rt.transition(tid, 'RUNNING')
        cost = Decimal(str(task['cost_usd'])) if task.get('cost_usd') else None
        self.rt.transition(tid, state, evidence=evidence, cost_usd=cost if cost else None)
        if state == 'SUCCEEDED':
            self.done[task['agent_key']] = tid
        self.carried.append({'from': task['id'], 'to': tid, 'agent': task['agent_key'], 'state': state})
        return tid

    def _carry(self, resume: dict) -> None:
        """S4.2: the lost worker's run (superseded) ends where its checkpoint was written. Every task it had finished by
        then is carried into this run as it ended; a task still open at the checkpoint whose work the checkpoint holds
        (the architect's spec at a 'spec' checkpoint) is carried SUCCEEDED, closed by the checkpoint. Everything else of
        the lost run is work this run does again."""
        old = self.rt.last_superseded_run(self.subject_kind, self.subject_id)
        if old is None:
            _log.warning('agent recorder: %s continues from %s but no superseded run exists', self.subject_id,
                         resume.get('checkpoint'))
            return
        covered = COVERED_AGENTS.get(resume.get('stage'), ())
        for task in self.rt.tasks_until(old, resume.get('written_at')):
            lost = task['state'] == 'FAILED' and str((task.get('evidence') or {}).get('failed', '')).startswith(_LOST)
            if task['state'] not in ('SUCCEEDED', 'FAILED') or (lost and task['agent_key'] not in covered):
                continue
            self._carry_task(old, task, 'SUCCEEDED' if lost else task['state'], resume,
                             'its work is in the checkpoint' if lost else '')

    def start(self, *, from_brief: bool, resume: dict | None = None) -> None:
        """`resume` (S4.2): the checkpoint a recovered build continues from ({checkpoint, stage, round, written_at,
        report_passed}); its finished tasks are carried from the lost worker's run instead of being run again."""
        def go():
            self.rt.supersede_open_runs(self.subject_kind, self.subject_id)
            self.run_id = self.rt.create_run(self.subject_kind, self.subject_id, budget_usd=self.budget)
            if resume is not None:
                self._carry(resume)
                return
            if self.subject_kind == 'build':
                for agent, skills in (('discovery_agent', ('safe_default_selection',)) if from_brief else (None, ()),
                                      ('requirements_agent', ('requirement_extraction',)),
                                      ('product_planner', ('build_plan_generation',))):
                    if agent:
                        tid = self.rt.add_task(self.run_id, agent, skills=skills)
                        self.rt.transition(tid, 'RUNNING')
                        self.rt.transition(tid, 'SUCCEEDED', evidence={'source': 'approved brief/contract'})
                        self.done[agent] = tid
        self._safe(go)

    def _close_current(self, state: str = 'SUCCEEDED', evidence: dict | None = None) -> None:
        if self.current is None:
            return
        tid, agent = self.current
        self._safe(self.rt.transition, tid, state, evidence=evidence or {})
        if state == 'SUCCEEDED':
            self.done[agent] = tid
        self.current = None

    def _open(self, agent: str, skills=(), cost: Decimal | None = None) -> None:
        if self.run_id is None:
            return
        tid = self._safe(self.rt.add_task, self.run_id, agent, skills=skills)
        if tid:
            self._safe(self.rt.transition, tid, 'RUNNING')
            self.current = (tid, agent)

    def on_model(self, task: str) -> None:
        agent, skills = MODEL_TASK_AGENT.get(task, (None, ()))
        if agent is None or (self.current and self.current[1] == agent):
            return
        self._close_current()
        self._open(agent, skills)

    def on_check(self, passed: bool, summary: str) -> None:
        self._close_current()
        self._open('qa_agent', ('unit_test_execution',))
        # Not a verification of the coding agent: the tests that ran were
        # written by the coding agent (audit 2026-10-10, self-certification).
        self._close_current('SUCCEEDED' if passed else 'FAILED', {'summary': summary[:300],
                                                                  'tests_written_by': 'coding_agent'})

    def finish(self, *, status: str, evidence: dict | None) -> None:
        if self.run_id is None:
            return
        self._close_current('SUCCEEDED' if status == 'ready' else ('CANCELLED' if status == 'cancelled' else 'FAILED'))
        ev = evidence or {}
        final = []
        bc = ev.get('browser_check') or {}
        if bc:
            final.append(('browser_rehearsal_agent', ('browser_launch', 'form_test'), bc.get('status') == 'passed', bc.get('status')))
        ba = (ev.get('behavior_acceptance') or {}).get('last') or {}
        if ba:
            final.append(('behavioral_acceptance_agent', ('behavioral_acceptance_test',), ba.get('status') == 'PASS', ba.get('summary')))
        gates = ev.get('gates') or {}
        if 'security' in gates:
            final.append(('security_agent', ('secret_detection', 'security_release_gate'), bool(gates['security'].get('passed')), 'static scan'))
        settlement = ev.get('economics_settlement') or {}
        if settlement:
            basis = (settlement.get('cost_basis') or {}).get('llm') or ''
            # Succeeds only when the cost is actually known (metered/reported), not on any settlement.
            final.append(('cost_economics_agent', ('credit_settlement',), not str(basis).startswith('UNKNOWN'), basis))
        if status == 'ready':
            final.append(('release_agent', ('version_create', 'release_gate'), True, 'version committed'))
        for agent, skills, ok, note in final:
            tid = self._safe(self.rt.add_task, self.run_id, agent, skills=skills)
            if tid:
                self._safe(self.rt.transition, tid, 'RUNNING')
                self._safe(self.rt.transition, tid, 'SUCCEEDED' if ok else 'FAILED', evidence={'note': str(note)[:200]})
                if ok:
                    self.done[agent] = tid
        qr = ev.get('quality_report') or {}
        gate = self._safe(self.rt.add_task, self.run_id, 'quality_gate_agent')
        if gate:
            self._safe(self.rt.transition, gate, 'RUNNING')
            # The release policy is the independent decision (platform-owned checks).
            ok = status == 'ready' and qr.get('decision') == 'READY'
            self._safe(self.rt.transition, gate, 'SUCCEEDED' if ok else 'FAILED',
                       evidence={'status': status, 'policy': qr.get('policy_version'), 'decision': qr.get('decision'),
                                 'artifact_sha256': qr.get('artifact_sha256'), 'blocking': qr.get('blocking')})
            if ok:
                for agent in ('coding_agent', 'repair_agent', 'release_agent', 'behavioral_acceptance_agent',
                              'browser_rehearsal_agent', 'security_agent', 'cost_economics_agent', 'qa_agent'):
                    if agent in self.done:
                        self._safe(self.rt.verify, self.done[agent], gate)
        self._safe(self.rt.finish_run, self.run_id, status)


__all__ = ['BuildAgentRecorder', 'PlanAdmittedExecutor', 'PlanBoundRecorder', 'PlanViolation', 'RuntimeViolation', 'recorder_for']


# ---------------------------------------------------------------------------
# Wave A: the approved execution plan drives the task graph.
# ---------------------------------------------------------------------------
MODEL_TASK_STAGE = {'architecture': 'architecture', 'codegen': 'codegen', 'repair': 'repair', 'review': 'review', 'game_playtest': 'unit_tests'}   # the picture review runs INSIDE the verification run (unit_tests, RUNNING): not 'review', which opens a QA-review task nobody closes in a free game (review of #900, F4)
# Platform calls made while the materials are prepared (an image prompt translated, a picture's type read): no plan task makes
# them, so a plan-governed build records their cost beside the plan instead of refusing them. Any other unknown type is refused.
OUTSIDE_PLAN = frozenset({'general'})
# Release-policy check that decides each verification stage (platform-owned).
STAGE_CHECK = {'preview': 'preview_starts', 'behavior': 'behavioural_acceptance', 'browser': 'browser_flow',
               'visual': 'visual_layout_desktop_mobile', 'security': 'static_security_scan',
               'review': 'qa_review_blocking_findings'}


class PlanViolation(RuntimeError):
    """A plan-governed build tried a step the approved execution plan does not
    admit now (out of order, repeated, over its iteration limit or budget, or
    without durable plan state when it starts). The build fails closed: error plan_violation.

    A database that is lost later, after the plan was written down (at the start, also the start of a build that continues), does
    not end the build (until 2026-12-23 it did): the same order and dependency rules are applied to the state this process knows, and what the durable
    record misses is named in the evidence (`unrecorded`), or in the worker's log when it was lost after the evidence was written. What such a build may rely on is this process alone, not a second reader."""


class PlanUnavailable(PlanViolation):
    """The flag has an unknown value, or the approved plan could not be read or written down: a fault of the platform, not a step outside the
    plan the customer approved. The build stops before it pays; the customer is told it is on our side (worker_exception)."""


# A write of the plan's record that is lost (a dropped connection) is sent again, after these waits; one that is lost for good
# never ends a build that was paid for: it waits, in order, for the next write, and the evidence says what is missing.
WRITE_WAITS = (0.2, 1.0)
MAX_LOST_IN_A_ROW = 5          # then the database is taken as gone and not asked again until the build ends (10 s a question)


class PlanAdmittedExecutor:
    """Outermost executor wrapper of a plan-governed build: no verification run
    starts unless the plan admits it (on_check_start). Keeps `_inner` so the
    worker's find_in_chain still reaches every executor of the chain."""

    def __init__(self, inner, recorder: 'PlanBoundRecorder'):
        self._inner = inner
        self._recorder = recorder

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        from ..autonomous_core import ExecutionReport
        admitted = self._recorder.on_check_start(repository)
        if admitted is False and not self._gate_in_chain():
            # the code task's own check failed and this chain has no consistency gate to say it: no sandbox runs on it
            report = ExecutionReport(False, self._recorder.code_failures, '')
        else:
            try:
                report = self._inner.execute(repository=repository, spec=spec)
            except Exception as exc:
                self._recorder.on_run_ended(exc)
                raise
        self._recorder.on_report(report)               # the whole chain's answer decides, every gate included
        return report

    def _gate_in_chain(self) -> bool:
        """The chain's consistency gate stops this very version itself (the same scan), so its evidence and logs stay as
        they are on every build."""
        from ..behavior_acceptance import find_in_chain
        from ..consistency_gate import ConsistencyGateExecutor
        gate = find_in_chain(self._inner, ConsistencyGateExecutor)
        return gate is not None and gate.enabled


def _how_checks_ran(layers) -> dict:
    """Which checks of this run ran together, with their times. {} when none ran (the threshold failed)."""
    ran = getattr(layers, 'last', None)
    if not ran:
        return {}
    from ..planning.parallel import at_once
    layers.last = None
    checks = [dict(c) for c in list(ran['checks'])]            # a check the build left behind may still write its own line
    return {'post_build': {**ran, 'checks': checks, 'most_at_once': at_once(checks)}}


class PlanBoundRecorder(BuildAgentRecorder):
    """Materializes the Chief Architect's validated DAG as durable agent tasks
    BEFORE the engine runs (PENDING with real depends_on), then moves each
    task through its states as the existing engine performs the bound stage.

    Truth rules: a task is SUCCEEDED only when its stage actually happened and
    passed (stage results come from the platform-owned release policy, not the
    author); a failure BLOCKS its downstream tasks (runtime cascade); tasks the
    build never reached end CANCELLED with 'not reached'; non-executable tasks
    are BLOCKED with their gap. Recording never changes the build outcome.

    With `enforce` (OMNI_PLAN_DRIVEN=owner, the owner's account) the plan drives the build:
      * prepare() refuses a plan that cannot run before anything is paid for (planning/contracts.py);
      * the engine reports each output to on_output(), and the task is done only when its own check passed: the spec holds
        every approved criterion, the code passes the consistency gate, a patch passes the chain;
      * every failed check is handed, with the task whose output it failed on, to the plan's repair agent (on_return);
      * each task keeps its inputs, output, check and verifier in its evidence (task_report).
    `owner_limits`: the owner's builds have no money or round limit of the plan's own (CLAUDE.md section 6); the plan's
    figures are recorded when passed, and the engine's rounds, the safety bounds and the time limit stand as they are.
    """

    def __init__(self, pool, subject_id: str, *, plan: dict, plan_id: str | None = None, enforce: bool = False,
                 acceptance_criteria: list | None = None, graph_fingerprint: str | None = None,
                 owner_limits: bool = False, plan_error: str | None = None, **kw):
        super().__init__(pool, subject_id, **kw)
        self.graph_fingerprint, self.owner_limits, self.plan_error = graph_fingerprint, owner_limits, plan_error
        self.not_driven: str | None = None       # why the flag is on for this account and the plan does not drive the build
        self.reservation: dict | None = None     # the worker's model_budget_binding: what T02's check reads
        self.prepared = False
        self.artifacts: dict[str, str] = {}      # artifact name -> its sha256, fingerprint or id, as produced
        self.code_failures: tuple = ()           # what the code task's own check last failed on
        self.guarded = False                     # the whole chain is wrapped: its report is the verdict, not a link's
        self.accepted_version: str | None = None  # the last version the whole chain passed
        self.preflight_calls = 0
        self.writer_looks = 0
        self.engine_started = False              # materials (pictures and their check) are prepared before it
        self.takes_turns = lambda: False         # bind(): is the turn still asked for before the gateway pays
        self.layers = None                       # planning.parallel.PlanLayers: independent checks of one layer run together
        self.rounds: list[dict] = []
        self.returns: list[dict] = []
        self.outside_plan: dict[str, str] = {}
        self.after: dict | None = None           # a return after the product passed: {'repair': task id, 'check': task id}
        self.after_tasks: list[tuple[str, str]] = []     # their (stage, task id) rows
        self.needs: dict[str, tuple] = {}        # task id -> the task ids it depends on: the state is known without the database
        self.unwritten: list[dict] = []          # writes the database did not take yet, in order
        self.writes = 0
        self.lost_in_a_row = 0
        self.lost: list[dict] = []               # what will stay missing from the durable record
        self.stored_spec = None
        # what decided the code of a stored version this build has no record of; a version that is scanned here says so instead
        self.stored_code = "the stored version's own report, not checked again here"
        self.check_again = False                  # the next verification run is a second one, of a stored version that had passed
        self.plan = plan
        self.plan_id = plan_id
        self.acceptance_criteria = list(acceptance_criteria or [])   # approved intake criteria (G3)
        self.by_stage: dict[str, str] = {}
        self.agent_of: dict[str, str] = {}
        self.plan_task_of: dict[str, str] = {}   # task id -> the plan's task id (S4.2: matched in the lost run)
        self.state: dict[str, str] = {}
        # Plan-governed execution (OMNI_PLAN_DRIVEN=owner): the durable task graph
        # admits every engine step; recording-only otherwise (legacy behaviour).
        self.enforce = enforce
        self.violation: str | None = None
        self.violation_kind = PlanViolation
        self.in_verification = False
        self.repair_rounds = 0
        self.verification_rounds = 0
        self.cost_source = None          # () -> {model task type: Decimal spent so far}
        self.charged: dict[str, Decimal] = {}
        tasks = {t.get('stage'): t for t in (plan or {}).get('tasks', []) if isinstance(t, dict)}
        self.max_repair_rounds = int((tasks.get('repair') or {}).get('max_iterations') or 0)
        self.model_task_stage = {t['model_task']: t['stage'] for t in tasks.values() if t.get('model_task')}

    # -------------------------------------------------- plan-governed execution
    def bind(self, engine, gateway, *, guard: bool = True) -> None:
        """Make the approved plan the source of the engine's limits and charge
        every model call to the plan task that made it."""
        if not self.enforce:
            return
        if guard:
            self.guard(engine)
        getattr(engine, 'core', engine).task_hook = self
        if self.owner_limits:
            self.max_repair_rounds = int(getattr(getattr(engine, 'core', engine), 'max_repair_rounds', 0) or 0)
        elif hasattr(engine, 'max_repair_rounds'):
            # The plan may only tighten the engine's own limit, never widen it.
            engine.max_repair_rounds = min(int(engine.max_repair_rounds), self.max_repair_rounds)
            self.max_repair_rounds = engine.max_repair_rounds
        recorder = getattr(gateway, 'recorder', None)
        before = getattr(gateway, 'before_call', None)
        if hasattr(gateway, 'before_call') and getattr(before, 'one_at_a_time', None) is not self:
            # checks of one layer run together and the build has one budget: the turn is taken before the call is authorized
            def in_turn(task):
                if self.layers is not None:
                    self.layers.turn.take()
                if before is not None:
                    before(task)
            in_turn.one_at_a_time = self
            gateway.before_call = in_turn
        self.takes_turns = lambda: getattr(getattr(gateway, 'before_call', None), 'one_at_a_time', None) is self

        def spent_by_task():
            out: dict[str, Decimal] = {}
            for r in getattr(recorder, 'records', None) or []:
                if getattr(r, 'kind', 'provider_call') != 'provider_call':
                    continue
                cost = r.metered_cost_usd if r.metered_cost_usd is not None else r.authorized_cost_usd
                out[r.task_type] = out.get(r.task_type, Decimal('0')) + Decimal(str(cost or 0))
            return out
        self.cost_source = spent_by_task

    def _violation(self, why: str, kind=PlanViolation):
        _log.warning('plan violation on %s: %s', self.subject_id, why)
        if self.violation is None:
            self.violation, self.violation_kind = why, kind
        raise kind(why)

    # ------------------------------------------------- the durable record, when a write of it is lost
    def _tried(self, fn, *a, **k):
        """`fn`, again after each wait while the database does not answer. An answer of the runtime (a refusal) is final."""
        for wait in (*WRITE_WAITS, None):
            try:
                return fn(*a, **k)
            except RuntimeViolation:
                raise
            except Exception as exc:
                if wait is None:
                    raise
                _log.warning('agent recorder: %s, again in %s s', exc, wait)
                time.sleep(wait)

    def _record(self, tid: str, target: str | None = None, *, cost: Decimal = Decimal('0'), evidence: dict | None = None,
                add: dict | None = None) -> None:
        """One write of a plan-driven build: a new task (`add`), a new state, or cost and evidence. Raises RuntimeViolation for
        what the runtime refuses, never for a lost connection. Each write has a number, so one sent twice is written once."""
        self.writes += 1
        w = {'tid': tid, 'target': target, 'cost': cost, 'add': add, 'number': self.writes,
             'evidence': {**(evidence or {}), 'write': self.writes}}
        self.unwritten.append(w)
        if not self._flush():
            state = self.state.get(tid)                    # the database did not say; the same two rules, from what is known
            if target is not None and (target not in ALLOWED.get(state, ()) or (target == 'RUNNING' and any(
                    self.state.get(d) != 'SUCCEEDED' for d in self.needs.get(tid, ())))):
                self.unwritten.remove(w)
                raise RuntimeViolation(f'{state} -> {target} is not possible now')
        if target is not None:
            self._moved(tid, target)

    def _moved(self, tid: str, target: str) -> None:
        """What the runtime does to the tasks after this one, known here too."""
        self.state[tid] = target
        for t, needs in self.needs.items():
            if tid not in needs or self.state.get(t) not in ('PENDING', 'READY'):
                continue
            if target == 'FAILED':
                self._moved_down(t)
            elif target == 'SUCCEEDED' and all(self.state.get(d) == 'SUCCEEDED' for d in needs):
                self.state[t] = 'READY'

    def _moved_down(self, tid: str) -> None:
        self.state[tid] = 'BLOCKED'
        for t, needs in self.needs.items():
            if tid in needs and self.state.get(t) in ('PENDING', 'READY'):
                self._moved_down(t)

    def _flush(self) -> bool:
        """Everything waiting is written, oldest first. False: the database still does not take it."""
        while self.unwritten:
            if self.lost_in_a_row >= MAX_LOST_IN_A_ROW:
                return False
            w = self.unwritten[0]
            try:
                (self._send if self.lost_in_a_row else lambda w: self._tried(self._send, w))(w)
            except RuntimeViolation:
                self.unwritten.pop(0)
                raise
            except Exception as exc:
                self.lost_in_a_row += 1
                w['error'] = type(exc).__name__
                _log.warning('PLAN_RECORD_NOT_WRITTEN %s: %s', self.subject_id, exc)
                return False
            self.unwritten.pop(0)
            self.lost_in_a_row = 0
        return True

    def _send(self, w: dict) -> None:
        if w['add'] is not None:
            self.rt.add_task(self.run_id, task_id=w['tid'], **w['add'])
            return
        # `once`: the runtime looks for the number with the row locked, so a write whose answer was lost is written once
        if w['target'] is None:
            self.rt.charge(w['tid'], w['cost'], evidence=w['evidence'], once=w['number'])
        else:
            self.rt.transition(w['tid'], w['target'], evidence=w['evidence'], once=w['number'])

    def _add(self, agent: str, *, depends_on=(), **task) -> str:
        tid = f'tsk_{uuid.uuid4().hex[:20]}'
        self.needs[tid], self.state[tid] = tuple(depends_on), 'PENDING' if depends_on else 'READY'
        self._record(tid, add={'agent_key': agent, 'depends_on': depends_on, **task})
        return tid

    def unrecorded(self) -> list[dict]:
        """What the durable record of this build misses, or []."""
        return self.lost + [{'task': self.plan_task_of.get(w['tid']), 'missing': 'task' if w['add'] else w['target'] or 'cost or evidence',
                             'cost_usd': str(w['cost']), 'error': w.get('error', 'waits for an earlier write')} for w in self.unwritten]

    def _told(self, tid: str | None, missing: str, fn, *a) -> None:
        """A write that is not one of the numbered ones and may be sent twice (a link to the verifier, the end of the run): tried
        again like them in a plan-driven build, and one that is lost for good is named with them."""
        if not self.enforce:
            self._safe(fn, *a)
            return
        try:
            if self.lost_in_a_row >= MAX_LOST_IN_A_ROW:
                raise ConnectionError('the database is taken as gone')
            fn(*a) if self.lost_in_a_row else self._tried(fn, *a)
        except RuntimeViolation as exc:
            _log.warning('agent recorder: %s', exc)
        except Exception as exc:
            self.lost_in_a_row += 1
            self.lost.append({'task': self.plan_task_of.get(tid), 'missing': missing, 'error': type(exc).__name__})

    def raise_if_violated(self) -> None:
        """Sticky: a violation swallowed by a caller (e.g. the QA reviewer turns
        any exception into 'reviewer unavailable') still fails the build."""
        if self.enforce and self.violation is not None:
            raise self.violation_kind(self.violation)

    def guard(self, engine) -> None:
        """Admission and verdict around the engine's WHOLE verification chain. The worker calls this after its last gate is
        installed: a gate added later would sit outside, and a version it refuses would be recorded as passed."""
        core = getattr(engine, 'core', engine)
        if self.enforce and getattr(core, 'executor', None) is not None and not isinstance(core.executor, PlanAdmittedExecutor):
            self._run_layers(core.executor)
            core.executor = PlanAdmittedExecutor(core.executor, self)
            self.guarded = True

    def _run_layers(self, chain) -> None:
        """The post-build checks of this chain follow the plan's layers. A chain without the group (a game's, a test's) runs as
        it is."""
        from ..behavior_acceptance import find_in_chain
        from ..planning.graph import ExecutionGraph
        from ..planning.parallel import PlanLayers
        from ..verification_group import VerificationGroup
        group = find_in_chain(chain, VerificationGroup)
        if group is not None:
            self.layers = group.stage_runner = PlanLayers(ExecutionGraph.from_dict(self.plan), group._threshold)
            self.layers.turn_in_place = lambda: self.takes_turns()

    def _charge(self) -> None:
        """Charge new spend (metered, or the authorized worst case while unknown) to its plan task."""
        if self.cost_source is None:
            return
        for task_type, spent in self.cost_source().items():
            if task_type in OUTSIDE_PLAN:
                self.outside_plan[task_type] = str(spent)
                continue
            stage = self.model_task_stage.get(task_type) or MODEL_TASK_STAGE.get(task_type)
            tid = self.by_stage.get(stage)
            if tid is None:
                self._violation(f'model spend for {task_type!r}, which the plan does not contain')
            delta = spent - self.charged.get(tid, Decimal('0'))
            if delta > 0:
                over = self._over_plan_cap(stage, spent) if self.owner_limits else {}
                try:
                    self._record(tid, cost=delta, evidence={'charged_task_type': task_type, **over})
                except RuntimeViolation as exc:
                    self._violation(f'{stage}: {exc}')
                self.charged[tid] = spent

    def _over_plan_cap(self, stage: str, spent: Decimal) -> dict:
        task = next(t for t in self.plan['tasks'] if t['stage'] == stage)
        cap = Decimal(str(task['maximum_authorized_cost_usd'])) * int(task.get('max_iterations') or 1)
        return {'over_plan_cap': {'cap_usd': str(cap), 'spent_usd': str(spent), 'stopped': False}} if spent > cap else {}

    # ------------------------------------------------- what drives a build (enforce)
    def prepare(self, engine=None) -> None:
        """Before anything is paid for: every reason this plan cannot drive the build, in one PlanViolation."""
        from ..planning.contracts import criteria_problems, performer_problems, plan_problems
        from ..planning.graph import ExecutionGraph
        if self.plan_error:
            self._violation(self.plan_error, PlanUnavailable)
        try:
            graph = ExecutionGraph.from_dict(self.plan)
        except Exception as exc:
            self._violation(f'the approved plan does not load: {type(exc).__name__}: {exc}')
        problems = plan_problems(graph) + criteria_problems(self.acceptance_criteria)
        if engine is not None:
            problems += performer_problems(engine)
        if graph.fingerprint() != self.graph_fingerprint:
            problems.append('the plan is not the one that was approved (its fingerprint does not match)')
        if (self.reservation or {}).get('binding') != 'bound':
            problems.append('the build has no reserved budget')
        if problems:
            self._violation('the plan cannot run: ' + '; '.join(problems))
        self.artifacts.update(approved_plan=graph.fingerprint())
        self.prepared = True

    def continue_from(self, spec) -> None:
        """A build that continues from a stored spec. One written without the plan (the flag was off then) lacks the approved
        criteria: that build is finished the way it began, recorded only, and says so. Decided before anything is paid for."""
        from ..planning.contracts import spec_problems
        self.stored_spec = spec
        if self.enforce and spec_problems(spec, self.acceptance_criteria):
            self.stand_down('the build continues from a checkpoint written without the plan')

    def stand_down(self, reason: str) -> None:
        """This build's route is not driven by the plan: it is recorded as on every build, and the evidence says why."""
        if self.plan_error:                 # a bad flag value or an unreadable plan is an error on every route
            self._violation(self.plan_error, PlanUnavailable)
        _log.warning('plan does not drive %s: %s', self.subject_id, reason)
        self.enforce, self.not_driven = False, reason

    def _checked(self, stage: str, passed: bool, detail: str = '', *, output: str | None = None, **extra) -> dict:
        """The evidence of one task: what it was given, what it made, which check decided and who answers for it."""
        from ..planning.contracts import CONTRACTS
        from ..secret_redaction import redact
        c = CONTRACTS[stage]
        if output is not None:
            self.artifacts[c.produces] = output
        return {'inputs': {a: self.artifacts.get(a) for a in c.needs},
                'output': {'artifact': c.produces, 'ref': self.artifacts.get(c.produces), **extra},
                'verification': {'check': c.check, 'decided_by': 'platform code, not the agent that did the work',
                                 'answers_for_it': c.verifier, 'result': 'PASS' if passed else 'FAIL',
                                 'detail': redact(str(detail))[:300]}}

    def _note(self, tid: str | None, evidence: dict) -> None:
        if tid is not None:
            self._safe(self._record, tid, evidence=evidence)

    def _step(self, tid: str, target: str, evidence: dict) -> None:
        try:
            self._record(tid, target, evidence=evidence)
        except RuntimeViolation as exc:
            self._violation(f'{self.plan_task_of.get(tid)} could not become {target}: {exc}')

    def on_output(self, stage: str, *, spec=None, repository=None) -> None:
        """The engine produced `stage`'s output: its own check runs now, and only a pass makes the task SUCCEEDED."""
        self.raise_if_violated()
        self._charge()
        if stage == 'architecture':
            from ..build_checkpoint import spec_fingerprint
            from ..planning.contracts import spec_problems
            tid = self._admit('architecture')          # RUNNING already, or a spec made without a model call
            problems = spec_problems(spec, self.acceptance_criteria)
            digest = None if problems else spec_fingerprint(spec)
            self._step(tid, 'VERIFYING', {})
            self._step(tid, 'FAILED' if problems else 'SUCCEEDED',
                       self._checked('architecture', not problems, '; '.join(problems), output=digest,
                                     criteria=len(getattr(spec, 'acceptance', ()) or ())))
            if problems:
                self._violation('the architecture task failed its check, no code was paid for: ' + '; '.join(problems))
            self.done[self.agent_of[tid]] = tid
            return
        if stage == 'repair':
            from ..workspace import _checksum
            self.artifacts['patched_repository'] = _checksum(repository)
        if self._last_state(self.by_stage['codegen']) != 'SUCCEEDED':
            self._check_code(repository)

    def _check_code(self, repository: dict) -> None:
        from ..consistency_gate import failures, scan
        from ..workspace import _checksum
        tid = self.by_stage['codegen']
        if self._last_state(tid) != 'RUNNING':
            self._violation(f'code was produced while its task is {self.state.get(tid)}')
        self.code_failures = failures(scan(repository))
        ok = not self.code_failures
        self._step(tid, 'VERIFYING', {})
        self._step(tid, 'SUCCEEDED' if ok else 'REPAIRING',
                   self._checked('codegen', ok, '; '.join(f.message for f in self.code_failures), output=_checksum(repository),
                                 files=len(repository)))
        if ok:
            self.done[self.agent_of[tid]] = tid

    def on_return(self, round_index: int, failures) -> None:
        """A failed check goes back: each failure with the task that found it and the task whose output it is on, handed to
        the plan's repair agent as a patch of that output. Nothing is generated again."""
        from ..planning.contracts import owner_of
        from ..autonomous_core import SUMMARY_FAILURE_ID
        from ..secret_redaction import redact
        rows = []
        for f in [f for f in failures if getattr(f, 'acceptance_id', '') != SUMMARY_FAILURE_ID][:40]:
            o = owner_of(f)
            owner = self.by_stage.get(o['output_of_stage']) if o['output_of_stage'] else None
            rows.append({'check': o['check'], 'message': redact(str(getattr(f, 'message', '')))[:200],
                         'found_by': self.plan_task_of.get(self.by_stage[o['found_by_stage']]),
                         'output_of': self.plan_task_of.get(owner), 'responsible_agent': self.agent_of.get(owner) or 'platform'})
        entry = {'round': round_index, 'returned_to': 'repair_agent', 'as': 'patch', 'failures': rows}
        self.returns.append(entry)
        self._note(self.by_stage['repair'], {'returns': self.returns})
        source = self.by_stage['unit_tests' if self._last_state(self.by_stage['codegen']) == 'SUCCEEDED' else 'codegen']
        try:
            self._tried(self.rt.handoff, source, 'repair_agent', entry, once=True)
        except Exception as exc:                 # the same return is on the repair task's evidence
            self.lost.append({'task': self.plan_task_of.get(source), 'missing': f'handoff of round {round_index}',
                              'error': type(exc).__name__})

    def on_report(self, report) -> None:
        """One verification run, kept on T05: which version, what failed and on which layer."""
        if not self.enforce:
            return
        from ..failure_taxonomy import layer_of
        found = list(getattr(report, 'failures', None) or ())
        failures = [str(getattr(f, 'acceptance_id', '') or '') for f in found]
        passed = bool(getattr(report, 'passed', False))
        self.rounds.append({'run': len(self.rounds), 'repository': self.artifacts.get('verified_repository'),
                            'code_accepted': self._last_state(self.by_stage['codegen']) == 'SUCCEEDED',
                            'passed': passed, 'failed_checks': sorted(set(failures))[:20],
                            'layers': sorted({layer_of(a) for a in failures}),
                            **_how_checks_ran(getattr(self, 'layers', None)),
                            **({'checked_again': True} if self.check_again else {})})
        self.check_again = False
        self._note(self.by_stage['unit_tests'], {'rounds': self.rounds})
        self._verdict(passed, (getattr(found[0], 'message', '') if found else '') or
                      ('all checks passed' if passed else 'the chain failed and named no failure'))

    def on_run_ended(self, exc: Exception) -> None:
        """A verification run that ended without an answer (the sandbox failed, the build was stopped): written down on T05,
        and no round, no verdict and no return comes of it. The exception goes on unchanged."""
        if not self.enforce or not self.in_verification:
            return
        from ..secret_redaction import redact
        self.rounds.append({'run': len(self.rounds), 'repository': self.artifacts.get('verified_repository'),
                            'code_accepted': self._last_state(self.by_stage['codegen']) == 'SUCCEEDED',
                            'passed': None, 'ended_by': redact(f'{type(exc).__name__}: {exc}')[:300],
                            **_how_checks_ran(getattr(self, 'layers', None)),
                            **({'checked_again': True} if self.check_again else {})})
        self._note(self.by_stage['unit_tests'], {'rounds': self.rounds})

    def on_kept(self, repository: dict) -> None:
        """The version the engine kept: what the release checks of this build were about (a failed build keeps its best)."""
        from ..workspace import _checksum
        self.artifacts['verified_repository'] = _checksum(repository)

    # A return after the product passed (the crew's design review): the plan's repair and verification tasks are already done,
    # so the work is two more durable tasks of the same agents, linked to them. The caller bounds how many there are.
    def _open_after(self, stage: str) -> str:
        base = self.by_stage[stage]
        task = next(t for t in self.plan['tasks'] if t['stage'] == stage)
        depends = [self.by_stage['unit_tests']] if stage == 'repair' else [self.by_stage['codegen']]
        tid = self._add(self.agent_of[base], skills=task.get('required_skills') or (), depends_on=depends,
                               evidence={'plan_task': self.plan_task_of[base], 'plan_id': self.plan_id, 'stage': stage,
                                         'again_after': base, 'returned_by': self.plan_task_of[self.by_stage['review']]})
        self.agent_of[tid], self.plan_task_of[tid] = self.agent_of[base], self.plan_task_of[base]
        self.after_tasks.append((stage, tid))
        if self._last_state(tid) == 'PENDING':          # its dependency had succeeded before it was added
            self._step(tid, 'READY', {})
        self._step(tid, 'RUNNING', {})
        return tid

    def _close_after(self, passed: bool, note: str) -> None:
        for stage in ('check', 'repair'):
            tid = (self.after or {}).get(stage)
            if tid is not None and self._last_state(tid) == 'RUNNING':
                contract = 'unit_tests' if stage == 'check' else 'repair'
                self._step(tid, 'SUCCEEDED' if passed else 'FAILED', self._checked(contract, passed, note))
        self.after = None
        if passed:
            self.accepted_version = self.artifacts.get('verified_repository')
        elif self.accepted_version:
            self.artifacts['verified_repository'] = self.accepted_version       # the refused revision is not what ships

    def _admit(self, stage: str) -> str:
        """The task of `stage` must be RUNNING, or move to RUNNING now (the runtime
        checks every dependency SUCCEEDED under a row lock)."""
        tid = self.by_stage.get(stage)
        if tid is None:
            self._violation(f'stage {stage!r} is not in the approved plan')
        st = self._last_state(tid)
        if st == 'RUNNING':
            return tid
        if st in ('PENDING', 'READY', 'REPAIRING'):
            try:
                self._record(tid, 'RUNNING')
            except RuntimeViolation as exc:
                self._violation(f'{stage} not admitted: {exc}')
            return tid
        self._violation(f'{stage} not admitted: task is {st}')

    def _finish_stage(self, stage: str, evidence: dict) -> None:
        tid = self.by_stage.get(stage)
        st = self._last_state(tid) if tid else None
        if st == 'RUNNING':
            try:
                self._record(tid, 'SUCCEEDED', evidence=evidence)
            except RuntimeViolation as exc:
                self._violation(f'{stage} could not complete: {exc}')
            self.done[self.agent_of[tid]] = tid

    def on_check_start(self, repository: dict | None = None) -> bool | None:
        """True: the plan admits this verification run. False: the code task's own check failed, so nothing after it may run
        and the version goes back. None: the plan does not drive this build. Anything else is a violation."""
        if not self.enforce:
            return None
        self.raise_if_violated()
        self._charge()
        self.engine_started = True
        if repository is not None:
            from ..workspace import _checksum
            self.artifacts['verified_repository'] = _checksum(repository)
        if self._last_state(self.by_stage['codegen']) == 'REPAIRING':
            return False
        if self.after is not None and self.after.get('check') is None:
            self.artifacts['patched_repository'] = self.artifacts.get('verified_repository')
            self.after['check'] = self._open_after('unit_tests')
        else:
            self._admit('unit_tests')
        self.verification_rounds += 1
        self.in_verification = True
        return True

    def _move(self, tid, target, evidence=None):
        if tid is None:
            return False
        if self.enforce:
            try:
                self._record(tid, target, evidence=evidence)
            except RuntimeViolation as exc:
                _log.warning('agent recorder: %s', exc)
                return self._last_ok(tid, target)
            return True
        ok = self._safe(self.rt.transition, tid, target, evidence=evidence or {}) is None and self._last_ok(tid, target)
        return ok

    def _last_ok(self, tid, target):
        try:
            st = self.rt.get(tid)['state']
        except Exception:
            return False
        self.state[tid] = st
        return st == target

    def start(self, *, from_brief: bool, resume: dict | None = None) -> None:
        if self.enforce and not self.prepared:
            self.prepare()

        def go():
            if self.enforce:
                self._tried(self.rt.supersede_open_runs, self.subject_kind, self.subject_id)
                self.run_id = self._tried(self.rt.create_run, self.subject_kind, self.subject_id, budget_usd=self.budget,
                                          run_id=f'run_{uuid.uuid4().hex[:20]}')
            else:
                self.rt.supersede_open_runs(self.subject_kind, self.subject_id)
                self.run_id = self.rt.create_run(self.subject_kind, self.subject_id, budget_usd=self.budget)
            add = self._add if self.enforce else lambda *a, **k: self.rt.add_task(self.run_id, *a, **k)
            ids: dict[str, str] = {}
            from ..planning.graph import ExecutionGraph
            graph = ExecutionGraph.from_dict(self.plan)
            for plan_task_id in graph.order():
                t = graph.by_id[plan_task_id]
                tid = add(t.responsible_agent, skills=t.required_skills,
                                       depends_on=[ids[x] for x in t.dependencies],
                                       budget_usd=t.maximum_authorized_cost_usd * t.max_iterations
                                       if t.maximum_authorized_cost_usd and t.model_task and not self.owner_limits else None,
                                       evidence={'plan_task': t.task_id, 'plan_id': self.plan_id, 'stage': t.stage,
                                                 'department': t.department, 'task_type': t.task_type,
                                                 'conditional': t.conditional})
                ids[plan_task_id] = tid
                self.by_stage.setdefault(t.stage, tid)
                self.agent_of[tid] = t.responsible_agent
                self.plan_task_of[tid] = t.task_id
                if not t.executable:
                    self.rt.transition(tid, 'BLOCKED', evidence={'gap': t.gap or 'no execution engine'})
        refused = []

        def kept_refusal():
            try:
                go()
            except RuntimeViolation as exc:                # the plan's own fault; anything else is the platform's
                refused.append(exc)
                raise
        self._safe(kept_refusal)
        if self.enforce and (self.run_id is None or not self.by_stage or self.unwritten or refused):
            self._violation('the approved plan could not be materialized as durable tasks' + ''.join(f': {e}' for e in refused),
                            PlanViolation if refused else PlanUnavailable)
        for stage, note in (('intake', 'approved brief bound to the approval'), ('planning', 'build contract + reserved quote')):
            tid = self.by_stage.get(stage)
            if tid and self._move(tid, 'RUNNING'):
                self._move(tid, 'SUCCEEDED', {'source': note, **(self._checked(
                    stage, True, output=self.artifacts['approved_plan'] if stage == 'intake' else self.subject_id)
                    if self.enforce else {})})
                self.done[self.agent_of[tid]] = tid
        if resume is not None:
            self._carry_plan(resume)

    def _carry_plan(self, resume: dict) -> None:
        """S4.2 on the plan's task graph: the stages the checkpoint holds end SUCCEEDED, carried from the lost worker's
        run with their cost (the same plan budgets); the verification and repair tasks stand where the checkpoint's
        round left them -- REPAIRING after a failed round, SUCCEEDED after a passed one -- with the plan's repair count,
        so the plan admits the next repair round exactly as it would have."""
        ask = (lambda fn, *a: self._tried(fn, *a)) if self.enforce else (lambda fn, *a: fn(*a))
        old = self._safe(ask, self.rt.last_superseded_run, self.subject_kind, self.subject_id)
        old_tasks, again = {}, {}
        for t in (self._safe(ask, self.rt.tasks_until, old) or []) if old else []:
            name = (t.get('evidence') or {}).get('plan_task')
            if 'again_after' in (t.get('evidence') or {}):       # a return after the product passed: its cost, not its state
                again[name] = again.get(name, Decimal('0')) + Decimal(str(t.get('cost_usd') or 0))
            else:
                old_tasks[name] = t
        code_accepted = self._until_checkpoint(old_tasks, resume) if self.enforce else True

        def carried_from(tid):
            task = old_tasks.get(self.plan_task_of.get(tid))
            kept = {k: v for k, v in ((task or {}).get('evidence') or {}).items()
                    if self.enforce and k in ('inputs', 'output', 'verification', 'preflight_repair_calls')}
            if (kept.get('output') or {}).get('ref'):
                self.artifacts[kept['output']['artifact']] = kept['output']['ref']
            for k, held in (('rounds', self.rounds), ('returns', self.returns)):
                if held and self.plan_task_of.get(tid) == self.plan_task_of.get(self.by_stage['unit_tests' if k == 'rounds' else 'repair']):
                    kept[k] = held
            if self.enforce and 'verification' not in kept:
                kept.update(self._checked_again(tid, resume, code_accepted))
            return task, {'carried_from': {'run': old, 'task': task['id'] if task else None},
                          'checkpoint': resume.get('checkpoint'), **kept}

        def carry_cost(tid, task):
            cost = Decimal(str((task or {}).get('cost_usd') or 0)) + again.get(self.plan_task_of.get(tid), Decimal('0'))
            if task and cost:
                said = {'carried_cost_from_task': task['id']}
                if self.enforce:
                    self._safe(self._record, tid, cost=cost, evidence=said)
                else:
                    self._safe(self.rt.charge, tid, cost, evidence=said)

        for stage in COVERED_STAGES.get(resume.get('stage'), ()):
            tid = self.by_stage.get(stage)
            if tid is None:
                continue
            task, evidence = carried_from(tid)
            if self._move(tid, 'RUNNING'):
                carry_cost(tid, task)
                if self.enforce and resume.get('stage') == 'code' and stage == 'codegen':
                    self._note(tid, evidence)        # paid for and kept; its free check runs again on the stored bytes
                    continue
                if stage == 'codegen' and not code_accepted:
                    # the checkpoint holds a version the code task's own check refused: the task is still open
                    self._move(tid, 'REPAIRING', {**evidence, 'last_failure': 'the stored version failed the consistency gate'})
                    continue
                if self._move(tid, 'SUCCEEDED', evidence):
                    self.done[self.agent_of[tid]] = tid
                    self.carried.append({'from': task['id'] if task else None, 'to': tid, 'stage': stage})
        if resume.get('stage') not in ('round', 'finished'):
            return
        rounds, passed = int(resume.get('round') or 0), bool(resume.get('report_passed'))
        self.verification_rounds, self.repair_rounds = rounds + 1, rounds
        for stage in ('repair', 'review'):            # their spend so far counts against the same plan budgets
            tid = self.by_stage.get(stage)
            if tid is not None:
                carry_cost(tid, carried_from(tid)[0])
        for stage, reached in (('unit_tests', True), ('repair', rounds >= 1)):
            tid = self.by_stage.get(stage)
            if tid is None or not reached or not code_accepted or not self._move(tid, 'RUNNING'):
                continue
            task, evidence = carried_from(tid)
            if passed and self.enforce and resume.get('verify_again'):
                # other code wrote the checkpoint: the engine runs the whole chain on this version before anything ships, so
                # both tasks stay open and that run decides them
                self.check_again = True
                self._note(tid, {**{k: v for k, v in evidence.items() if k not in ('verification', 'output')}, 'round': rounds})
            elif passed:
                if self._move(tid, 'SUCCEEDED', {**evidence, 'round': rounds}):
                    self.done[self.agent_of[tid]] = tid
            else:
                self._move(tid, 'REPAIRING', {**evidence, 'round': rounds,
                                              'last_failure': f"round {rounds} failed ({resume.get('checkpoint')})"})

    def _until_checkpoint(self, old_tasks: dict, resume: dict) -> bool:
        """The lost worker may have gone past its last checkpoint. Its verification runs and returns are kept up to the
        checkpoint's version only; answers whether the code task had passed its own check by then."""
        def evidence(stage):
            return (old_tasks.get(self.plan_task_of.get(self.by_stage[stage])) or {}).get('evidence') or {}
        rounds, returns = evidence('unit_tests').get('rounds') or [], evidence('repair').get('returns') or []
        at = max((i for i, r in enumerate(rounds) if r.get('repository') == resume.get('repository_sha256')), default=None)
        self.returns = [r for r in returns if r.get('round', 0) <= int(resume.get('round') or 0)]
        # one run a round at most: what is past that is the lost worker's, after the checkpoint, and runs again
        # (a second run on a stored version belongs to the round that made it: 'checked_again')
        kept, room = [], int(resume.get('round') or 0) + 1 if resume.get('stage') in ('round', 'finished') else 0
        for r in rounds:
            room -= not (r.get('checked_again') or r.get('ended_by'))      # a run without an answer made no round
            if room < 0:
                break
            kept.append(r)
        self.rounds = kept if resume.get('stage') in ('round', 'finished') else []
        if resume.get('stage') in ('round', 'finished') and resume.get('repository_sha256'):
            self.artifacts['verified_repository'] = resume['repository_sha256']
            if resume.get('report_passed'):
                self.accepted_version = resume['repository_sha256']
        if at is not None:
            return bool(rounds[at].get('code_accepted'))
        said = (evidence('codegen').get('verification') or {}).get('result')
        if said or resume.get('stage') not in ('round', 'finished') or resume.get('report_passed'):
            return said != 'FAIL'
        # no record of the build that wrote this version (one continued by hand is a new build): its free check runs again
        if not isinstance(resume.get('repository'), dict):
            self._violation('the checkpoint gives no stored version to check')
        from ..consistency_gate import failures, scan
        self.stored_code = 'the stored version, checked again'
        return not failures(scan(resume['repository']))

    def _checked_again(self, tid: str, resume: dict, code_accepted: bool) -> dict:
        """The evidence of a finished task this build continues from and has no record of: what decided it here."""
        stage, sha = next((s for s, t in self.by_stage.items() if t == tid), None), resume.get('repository_sha256')
        if stage == 'architecture' and self.stored_spec is not None:
            from ..build_checkpoint import spec_fingerprint
            return self._checked(stage, True, 'the stored spec, checked again', output=spec_fingerprint(self.stored_spec))
        if resume.get('stage') in ('round', 'finished') and sha:
            if stage == 'codegen':
                return self._checked(stage, code_accepted, self.stored_code, output=sha)
            if stage == 'unit_tests' and resume.get('report_passed'):
                return self._checked(stage, True, "the stored version's own report", output=sha)
        return {}

    def _stage_state(self, stage):
        tid = self.by_stage.get(stage)
        return tid, (self.state.get(tid) if tid else None)

    def _open(self, stage):
        tid, st = self._stage_state(stage)
        if tid is None:
            return None
        if st in (None, 'PENDING', 'READY'):
            self._move(tid, 'RUNNING')
        elif st == 'REPAIRING':
            self._move(tid, 'RUNNING')
        return tid

    def _close(self, stage, ok: bool, evidence=None):
        tid, st = self._stage_state(stage)
        if tid is None or st in ('SUCCEEDED', 'FAILED', 'CANCELLED', 'BLOCKED'):
            return
        if st != 'RUNNING' and not self._move(tid, 'RUNNING'):
            return
        if self._move(tid, 'SUCCEEDED' if ok else 'FAILED', evidence or {}) and ok:
            self.done[self.agent_of[tid]] = tid

    def on_model(self, task: str) -> None:
        if self.enforce:
            self._on_model_enforced(task)
            return
        stage = MODEL_TASK_STAGE.get(task)
        if stage is None:
            return
        if stage == 'codegen':
            self._close('architecture', True, {'note': 'spec produced; code generation started'})
        if stage in ('codegen', 'repair', 'review', 'architecture'):
            self._open(stage)

    def _on_model_enforced(self, task: str) -> None:
        self.raise_if_violated()
        self._charge()
        if task in OUTSIDE_PLAN:
            return
        stage = self.model_task_stage.get(task) or MODEL_TASK_STAGE.get(task)
        if stage is None:
            self._violation(f'model call for {task!r}, which the plan does not contain')
        if stage == 'review':
            # The QA review runs inside an admitted verification run (its outcome
            # is decided later by the release policy). Outside one it may look at the pictures before the engine starts,
            # and at the product that passed; never at code nobody has verified.
            code = self.by_stage.get('codegen')
            if self.engine_started and self._last_state(code) == 'RUNNING':     # no verification run is open then
                # the writer looks at its own product while it writes: part of the code task, written down on it. It verifies
                # nothing: the code task's check and the verification run after it decide
                self.writer_looks += 1
                self._note(code, {'writer_look_calls': self.writer_looks})
                return
            passed = self._last_state(self.by_stage.get('unit_tests')) == 'SUCCEEDED'
            if passed and self.after is not None:      # looking again: a return whose patch changed nothing was not verified
                self._close_after(False, 'the return changed nothing that was verified')
            if not (self.in_verification or passed or not self.engine_started):
                self._violation('review outside an admitted verification run')
            return
        self.engine_started = True
        if stage == 'repair':
            tid_u, tid_c = self.by_stage.get('unit_tests'), self.by_stage.get('codegen')
            code = self._last_state(tid_c)
            if code == 'RUNNING':
                # the engine's preflight mends what it can see in the new code (syntax, the plan file) before the code is
                # handed over: still the code task, bounded by round_preflight.MAX_FIXES_PER_ISSUE; written down, not a round
                self.preflight_calls += 1
                self._note(tid_c, {'preflight_repair_calls': self.preflight_calls})
                return
            if code == 'REPAIRING':
                # the code task failed its own check: the patch is its next version, and nothing after it has started
                self.repair_rounds += 1
                if self.repair_rounds > self.max_repair_rounds:
                    self._violation(f'repair round {self.repair_rounds} exceeds the plan limit {self.max_repair_rounds}')
                self._admit('codegen')
                return
            if self._last_state(tid_u) == 'SUCCEEDED':
                if self.after is None:
                    self.after = {'repair': self._open_after('repair'), 'check': None}
                return
            if tid_u is None or self._last_state(tid_u) != 'REPAIRING':
                self._violation('repair without a failed verification run')
            tid_r = self.by_stage.get('repair')
            if self._last_state(tid_r) != 'RUNNING':
                self.repair_rounds += 1
            if self.repair_rounds > self.max_repair_rounds:
                self._violation(f'repair round {self.repair_rounds} exceeds the plan limit {self.max_repair_rounds}')
        self._admit(stage)

    def _verdict(self, passed: bool, summary: str) -> None:
        self.raise_if_violated()
        self._charge()
        if not self.in_verification:           # the code task's own check failed: no verification run was admitted
            if passed:
                self._violation('the chain passed a version its own code check refused')
            return
        self.in_verification = False
        if self.after is not None:
            self._close_after(passed, summary)
            return
        tid = self.by_stage.get('unit_tests')
        if passed:
            self.accepted_version = version = self.artifacts.get('verified_repository')
            self._finish_stage('unit_tests', {'summary': summary[:300], 'tests_written_by': 'coding_agent',
                                              **self._checked('unit_tests', True, summary, output=version)})
            if self.repair_rounds and self._last_state(self.by_stage['repair']) == 'READY':
                self._admit('repair')           # its patch made the code task pass its check
            self._finish_stage('repair', {'note': 'checks pass after repair',
                                          **self._checked('repair', True, summary, output=version)})
        else:
            self._move(tid, 'REPAIRING', {'last_failure': summary[:300]})
            tid_r = self.by_stage.get('repair')
            if self._last_state(tid_r) == 'RUNNING':     # next repair round re-admits explicitly
                self._move(tid_r, 'REPAIRING', {'round': self.repair_rounds, 'last_failure': summary[:300]})

    def on_check(self, passed: bool, summary: str) -> None:
        if self.enforce:
            if self.guarded:                   # one link of the chain; gates installed after it have not answered yet
                self.raise_if_violated()
                self._charge()
            else:
                self._verdict(passed, summary)
            return
        self._close('codegen', True, {'note': 'files produced and handed to verification'})
        tid = self._open('unit_tests')
        if tid is None:
            return
        if passed:
            self._close('unit_tests', True, {'summary': summary[:300], 'tests_written_by': 'coding_agent'})
            tid_r, st_r = self._stage_state('repair')
            if st_r == 'RUNNING':
                self._close('repair', True, {'note': 'checks pass after repair'})
        else:
            self._move(tid, 'REPAIRING', {'last_failure': summary[:300]})

    def finish(self, *, status: str, evidence: dict | None) -> None:
        if self.run_id is None:
            return
        ev = evidence or {}
        qr = ev.get('quality_report') or {}
        checks = {c.get('check'): c.get('status') for c in qr.get('checks') or []}
        ready = status == 'ready'
        self.lost_in_a_row = 0                      # the last chance for what was not written
        if self.enforce:
            self._safe(self._charge)
            self._safe(self._close_after, False, 'the return changed nothing that was verified')
            if self.outside_plan:
                self._note(self.by_stage.get('cost'), {'outside_plan_usd': self.outside_plan})
        tid, st = self._stage_state('unit_tests')
        if st in ('RUNNING', 'REPAIRING'):
            if st == 'REPAIRING':
                self._move(tid, 'FAILED', {'note': 'checks still failing at the end of the build'})
            else:
                self._close('unit_tests', ready)
        tid, st = self._stage_state('repair')
        if st == 'RUNNING':
            self._close('repair', ready, {'note': 'build ' + status})
        for stage, check in STAGE_CHECK.items():
            res = checks.get(check)
            if res in ('PASS', 'FAIL'):
                self._close(stage, res == 'PASS', {'release_check': check, 'status': res, **self._decided(stage, res == 'PASS')})
        for stage in ('rtl', 'app_states', 'data'):   # members of the team (planning/team.py): their check's own result
            if stage in self.by_stage:
                from ..planning.team import checked
                ok, said = checked(stage, ev)
                if ok is not None:
                    self._close(stage, ok, {'said': said[:300], **self._decided(stage, ok, said)})
        settlement = ev.get('economics_settlement') or {}
        if settlement:
            basis = (settlement.get('cost_basis') or {}).get('llm') or ''
            known = not str(basis).startswith('UNKNOWN')
            self._close('cost', known, {'basis': str(basis)[:200], **self._decided('cost', known, str(basis))})
        if qr:
            gate_ok = ready and qr.get('decision') == 'READY'
            self._close('quality_gate', gate_ok, {'policy': qr.get('policy_version'), 'decision': qr.get('decision'),
                                                  'blocking': qr.get('blocking'),
                                                  **self._decided('quality_gate', gate_ok, str(qr.get('decision')))})
            gtid, gst = self._stage_state('quality_gate')
            if gate_ok and gst == 'SUCCEEDED':
                for agent in ('coding_agent', 'repair_agent', 'behavioral_acceptance_agent', 'browser_rehearsal_agent',
                              'security_agent', 'cost_economics_agent', 'qa_agent'):
                    if agent in self.done:
                        self._told(self.done[agent], 'verified_by', self.rt.verify, self.done[agent], gtid)
        if ready:
            self._close('release', True, {'note': 'version committed', **self._decided('release', True)})
        if self.enforce:
            self._link_verifiers()
        # Everything not reached ends CANCELLED (never silently SUCCEEDED).
        for stage, tid in self.by_stage.items():
            st = self._last_state(tid)
            if st in ('PENDING', 'READY'):
                note = 'not needed' if stage == 'repair' else f'not reached (build {status})'
                if ready and stage in ('rtl', 'app_states', 'data'):      # a member of the team: nothing waits for its check
                    note = 'its check did not judge this version'
                self._move(tid, 'CANCELLED', {'note': note})
            elif st == 'BLOCKED':
                self._move(tid, 'CANCELLED', {'note': f'blocked; build {status}'})
            elif st in ('RUNNING', 'REPAIRING', 'VERIFYING'):
                self._move(tid, 'FAILED', {'note': f'interrupted: build {status}'})
        self._told(None, 'the end of the run', self.rt.finish_run, self.run_id, status)
        if self.enforce and self.unrecorded():      # the build's evidence is closed by now, so the log is the place that says it
            _log.error('PLAN_RECORD_INCOMPLETE %s: %s', self.subject_id, self.unrecorded())

    def _decided(self, stage: str, passed: bool, detail: str = '') -> dict:
        """The evidence of a stage the release policy, the settlement or the commit decided (enforce only)."""
        return self._checked(stage, passed, detail, output=self.artifacts.get('verified_repository')) if self.enforce else {}

    def _link_verifiers(self) -> None:
        """Each task that succeeded is linked to the succeeded task of the agent that answers for its check."""
        from ..planning.contracts import CONTRACTS
        for stage, tid in [*self.by_stage.items(), *self.after_tasks]:
            verifier = self.done.get(CONTRACTS[stage].verifier)
            if verifier is not None and self._last_state(tid) == 'SUCCEEDED':
                self._told(tid, 'verified_by', self.rt.verify, tid, verifier)

    def _last_state(self, tid):
        if self.enforce and self.unwritten:         # the database is behind: what this build did is known here
            return self.state.get(tid)
        try:
            st = self.rt.get(tid)['state']
        except Exception:
            return self.state.get(tid) if self.enforce else None
        self.state[tid] = st
        return st


def task_report(rows) -> list[dict]:
    """Per task, from the durable rows: who ran, what it was given and made, what verified it and at what cost."""
    agent = {r['id']: r['agent_key'] for r in rows}
    out = []
    for r in rows:
        ev = r.get('evidence') or {}
        out.append({'task': ev.get('plan_task'), 'stage': ev.get('stage'), 'agent': r['agent_key'], 'state': r['state'],
                    **{k: ev[k] for k in ('inputs', 'output', 'verification', 'rounds', 'returns', 'over_plan_cap', 'again_after',
                                          'preflight_repair_calls',
                                          'returned_by', 'carried_from', 'outside_plan_usd') if k in ev},
                    'verified_by_agent': agent.get(r.get('verified_by_task')), 'cost_usd': str(r.get('cost_usd') or 0)})
    return out


NO_TEAM = ('the driven plan has no team member: the product needs none, or the plan was made where OMNI_PLAN_DRIVEN was not '
           'on for this account (the API reads its own environment, not the worker\'s)')


def plan_evidence(recorder) -> dict:
    """{'plan_execution': ...} for a build of an account the flag is on for; {} on every other build."""
    if getattr(recorder, 'not_driven', None):
        return {'plan_execution': {'driven': False, 'reason': recorder.not_driven}}
    if not getattr(recorder, 'enforce', False):
        return {}
    recorder._safe(recorder._flush)
    rows = recorder._safe(recorder.rt.tasks, recorder.run_id) if recorder.run_id else None
    missing = recorder.unrecorded()
    from ..planning.contracts import CONTRACTS
    # the API chose the team where IT reads the flag, this worker drives where it reads its own: a mismatch is not silent
    alone = recorder.by_stage and not any(CONTRACTS[s].optional for s in recorder.by_stage if s in CONTRACTS)
    return {'plan_execution': {'driven': True, 'plan_id': recorder.plan_id, 'run_id': recorder.run_id,
                               **({'team': NO_TEAM} if alone else {}),
                               'violation': recorder.violation,
                               **({'unrecorded': missing} if missing else {}), 'outside_plan_usd': recorder.outside_plan,
                               'note': 'as of the end of the engine; the release tasks close after it, in agent_tasks',
                               'tasks': task_report(rows) if rows is not None else 'not read'}}


def recorder_for(pool, build_id: str, plan_binding: dict | None, *, enforce: bool = False, owner_limits: bool = False,
                 plan_error: str | None = None, not_driven: str | None = None):
    """The plan-bound recorder when the build carries an approved plan; the
    reactive recorder otherwise (legacy builds keep their behaviour).

    enforce=True (OMNI_PLAN_DRIVEN=owner) makes the approved plan drive the build (PlanBoundRecorder). A build without a
    plan is recorded as before, and says so (`not_driven`); a plan that could not be read (`plan_error`) fails the build
    before it pays for anything. Unsetting the flag is the rollback."""
    if plan_error is not None or (plan_binding and isinstance(plan_binding.get('graph'), dict)):
        binding = plan_binding or {}
        recorder = PlanBoundRecorder(pool, build_id, plan=binding.get('graph') or {}, plan_id=binding.get('plan_id'),
                                     enforce=enforce, acceptance_criteria=binding.get('acceptance_criteria'),
                                     graph_fingerprint=binding.get('graph_fingerprint'), owner_limits=owner_limits,
                                     plan_error=plan_error)
        if not_driven:
            recorder.stand_down(not_driven)
        return recorder
    recorder = BuildAgentRecorder(pool, build_id)
    if enforce:
        recorder.not_driven = not_driven or 'the build carries no approved plan'
        _log.warning('plan does not drive %s: %s', build_id, recorder.not_driven)
    return recorder
