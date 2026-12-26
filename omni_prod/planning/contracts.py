"""What each stage of an approved plan must be before it may drive a build (OMNI_PLAN_DRIVEN=owner).

The graph (planning/graph.py) already refuses a cycle, an unknown agent, a skill an agent may not use and an unknown
dependency. Its inputs, outputs and checks are prose, so a plan could name work nothing performs and still be "valid". This
table binds every stage of the web plan to the code: who performs it, which artifacts it needs, which one it produces, the
check that says it is done, and the agent that answers for that check -- never the author (IRON_LAWS 14).

`plan_problems` runs before anything is paid for. No planner and no runner live here: the plan is ChiefArchitect's, the runner
is AutonomousProductEngine, and agent_os.recorder.PlanBoundRecorder holds the two together.
"""
from __future__ import annotations

from dataclasses import dataclass

from .graph import ExecutionGraph, GraphInvalid


@dataclass(frozen=True)
class StageContract:
    agent: str                  # the agent whose code performs the stage; a plan that assigns another one is refused
    performer: str              # the engine attribute and method that does it, or 'platform'
    needs: tuple[str, ...]      # artifacts an earlier task (a dependency, direct or not) must produce
    produces: str
    check: str                  # what decides that the task is done
    verifier: str               # the agent that answers for the check (platform code decides it); linked only once it ran
    model_task: str | None = None
    optional: bool = False      # a member of the team only for the products that need it (planning/team.py)


CONTRACTS: dict[str, StageContract] = {
    'intake': StageContract('requirements_agent', 'platform', (), 'approved_plan',
                            'the graph is byte for byte the one that was approved', 'quality_gate_agent'),
    'planning': StageContract('product_planner', 'platform', ('approved_plan',), 'reservation',
                              'the build has a reserved budget', 'cost_economics_agent'),
    'architecture': StageContract('architecture_agent', 'architect.create_spec', ('reservation',), 'product_spec',
                                  'the spec holds every approved criterion', 'quality_gate_agent', 'architecture'),
    'codegen': StageContract('coding_agent', 'generator.generate', ('product_spec',), 'repository',
                             'consistency gate', 'quality_gate_agent', 'codegen'),
    'unit_tests': StageContract('qa_agent', 'executor.execute', ('repository',), 'verification_report',
                                'the verification chain passed', 'quality_gate_agent'),
    'repair': StageContract('repair_agent', 'repairer.repair', ('repository',), 'patched_repository',
                            'the verification chain passed on the patched version', 'quality_gate_agent', 'repair'),
    'preview': StageContract('deployment_agent', 'executor.execute', ('verification_report',), 'running_preview',
                             'preview_starts', 'release_agent'),
    'behavior': StageContract('behavioral_acceptance_agent', 'executor.execute', ('running_preview',), 'acceptance_results',
                              'behavioural_acceptance', 'quality_gate_agent'),
    'browser': StageContract('browser_rehearsal_agent', 'executor.execute', ('running_preview',), 'browser_result',
                             'browser_flow', 'quality_gate_agent'),
    'visual': StageContract('accessibility_agent', 'executor.execute', ('running_preview',), 'visual_result',
                            'visual_layout_desktop_mobile', 'quality_gate_agent'),
    'review': StageContract('code_review_agent', 'executor.execute', ('running_preview',), 'review_findings',
                            'qa_review_blocking_findings', 'quality_gate_agent', 'review'),
    'security': StageContract('security_agent', 'platform', ('repository',), 'security_findings',
                              'static_security_scan', 'quality_gate_agent'),
    'quality_gate': StageContract('quality_gate_agent', 'platform',
                                  ('acceptance_results', 'browser_result', 'visual_result', 'security_findings',
                                   'review_findings'),
                                  'quality_report', 'the release policy decided READY', 'release_agent'),
    'release': StageContract('release_agent', 'platform', ('quality_report',), 'version',
                             'the version was committed', 'quality_gate_agent'),
    'cost': StageContract('cost_economics_agent', 'platform', ('repository',), 'settlement',
                          'the settlement has a known cost basis', 'quality_gate_agent'),
    'rtl': StageContract('localization_rtl_agent', 'platform', ('running_preview',), 'rtl_result', 'rtl_verification',
                         'quality_gate_agent', optional=True),
    'app_states': StageContract('ux_ui_design_agent', 'platform', ('running_preview',), 'app_states_result',
                                'loading, empty and error states of every data screen (APP_STATES)', 'quality_gate_agent',
                                optional=True),
    'data': StageContract('database_agent', 'platform', ('acceptance_results',), 'data_result',
                          'the acceptance steps that create and read records passed', 'quality_gate_agent', optional=True),
}


def plan_problems(graph: ExecutionGraph) -> list[str]:
    """Every reason this plan cannot drive a build, or []. Deterministic and free."""
    from ..agent_os.agents import BY_KEY
    from ..agent_os.runtime import RuntimeViolation, VerificationEngine
    out = list(graph.problems(agents={k: set(a.allowed_skills) for k, a in BY_KEY.items()}))
    seen: dict[str, str] = {}
    producer: dict[str, str] = {}
    for t in graph.tasks:
        contract = CONTRACTS.get(t.stage)
        if contract is None:
            out.append(f'{t.task_id}: nothing performs stage {t.stage!r}')
            continue
        if t.stage in seen:
            out.append(f'{t.task_id}: stage {t.stage!r} is already the work of {seen[t.stage]}')
            continue
        seen[t.stage], producer[contract.produces] = t.task_id, t.task_id
        if not t.executable:
            out.append(f"{t.task_id}: cannot run ({t.gap or 'no execution engine'})")
        if t.responsible_agent != contract.agent:
            out.append(f'{t.task_id}: assigned to {t.responsible_agent}, but stage {t.stage!r} is performed by {contract.agent}')
        if t.model_task != contract.model_task:
            out.append(f'{t.task_id}: model task {t.model_task!r}, but stage {t.stage!r} calls {contract.model_task!r}')
        if not t.expected_outputs:
            out.append(f'{t.task_id}: names no expected output')
        if not t.acceptance_criteria:
            out.append(f'{t.task_id}: names no acceptance check')
        try:
            VerificationEngine.check(t.responsible_agent, contract.verifier)
        except RuntimeViolation as exc:
            out.append(f'{t.task_id}: {exc}')
    out += [f'the plan has no task for stage {s!r}' for s, c in CONTRACTS.items() if s not in seen and not c.optional]
    try:
        graph.layers()
    except GraphInvalid:
        return out                       # the cycle is already in the list; "earlier" means nothing in a cycle
    for t in graph.tasks:
        if t.stage not in CONTRACTS or seen.get(t.stage) != t.task_id:
            continue
        for artifact in CONTRACTS[t.stage].needs:
            source = producer.get(artifact)
            if source is None or t.task_id not in graph.descendants(source):
                out.append(f'{t.task_id}: needs {artifact!r}, which no task before it produces')
    return out


def criteria_problems(approved: list[dict]) -> list[str]:
    """An approved criterion without an id or words cannot be checked: said before the spec is paid for."""
    return [f'approved criterion {a!r} has no id or no text'[:200] for a in approved or []
            if not str(a.get('id') or '').strip() or not str(a.get('given_when_then') or '').strip()]


def performer_problems(engine) -> list[str]:
    """The stages of the plan this engine has no code for."""
    core = getattr(engine, 'core', engine)
    out = []
    for stage, contract in CONTRACTS.items():
        if contract.performer == 'platform':
            continue
        part, method = contract.performer.split('.')
        if not callable(getattr(getattr(core, part, None), method, None)):
            out.append(f'stage {stage!r}: this engine has no {contract.performer}')
    return out


# Approved criteria no HTTP step can prove, by the requirement they cover (intake/contract.build writes both): the release row
# that measures each one, or None when nothing does. Asking for an HTTP step on them buys a step that proves nothing.
NOT_OVER_HTTP = {'N1': 'language', 'N2': 'visual_layout_desktop_mobile'}


def judged_outside_http(criterion: dict) -> tuple[bool, str | None]:
    """(whether no HTTP step can prove this approved criterion, the release check that measures it or None)."""
    row = NOT_OVER_HTTP.get(str(criterion.get('covers') or '').strip())
    if row == 'language':                 # the platform measures direction only; no check reads which language the text is in
        return True, 'rtl_verification' if 'Hebrew, right-to-left' in str(criterion.get('given_when_then') or '') else None
    return row is not None, row


def spec_problems(spec, approved: list[dict]) -> list[str]:
    """T03's check: the spec is a valid ProductSpec and holds every criterion the customer approved."""
    from ..product_spec import ProductSpec
    try:
        ProductSpec.from_dict(spec.to_dict())
    except Exception as exc:
        return [f'the spec is not valid: {type(exc).__name__}: {exc}']
    texts = {a.id: a.text for a in spec.acceptance}
    held = {r.id: r.text for r in spec.requirements}
    out = []
    for a in approved or []:
        aid = 'APPROVED-' + str(a.get('id') or '').strip()
        if judged_outside_http(a)[0]:         # a requirement of the spec, not a step of the behaviour plan
            if str(a.get('given_when_then') or '').strip() not in held.get('APPROVED-' + str(a['covers']).strip(), ''):
                out.append(f'the approved criterion {aid} is not in the spec')
        elif aid not in texts:
            out.append(f'the approved criterion {aid} is not in the spec')
        elif texts[aid] != str(a.get('given_when_then') or '').strip()[:2000].strip():
            out.append(f'the spec changed the words of the approved criterion {aid}')
    return out


def owner_of(failure) -> dict:
    """Who answers for one failure: the stage whose check failed, and the task whose output it failed on. On this route one
    task (codegen) writes the whole repository, so every product failure is on its output and goes back as a patch by the
    plan's repair agent; a check that crashed is the platform's, and is said so."""
    from ..failure_taxonomy import layer_of
    acceptance_id = str(getattr(failure, 'acceptance_id', '') or '')
    stage = {'consistency': 'codegen', 'dependency': 'unit_tests', 'sandbox': 'unit_tests', 'preview': 'preview',
             'behaviour': 'behavior', 'browser': 'browser', 'visual': 'visual', 'quality': 'quality_gate',
             'review': 'review'}[layer_of(acceptance_id)]
    return {'check': acceptance_id, 'found_by_stage': stage,
            'output_of_stage': None if acceptance_id.endswith('_EXCEPTION') else 'codegen'}
