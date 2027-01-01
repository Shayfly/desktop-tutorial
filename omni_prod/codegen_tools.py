"""Tools for the agent that writes the code (OMNI_CODEGEN_TOOLS = off | owner, default off; pricing.codegen_tools).

Without this module the code writer answers once and never sees what it wrote: the sandbox, the browser and the screenshots
are used only by the gates, and only the repairer works in steps (docs/design/tool-engine.md section 0). Here, after the
first write and before every gate, the writer works on it with the repairer's own loop (agentic_repair.AgenticRepairAgent:
read, search, edit, submit) and two more actions:

  run    the product goes through a FRESH production chain without the model review (investor_app._verification_executor(None):
         consistency, dependencies, sandbox build and tests, preview start, behavioural plan, browser click-through, visual
         QA) and, on top of it, copies of the gates THIS build installed (BuildGates.install and the installs before it)
         that cost no money, and through the build's security scan, which the worker runs after the engine. A gate that asks a model, and a browser gate that only warns, is not run here: the writer and
         the evidence get its name and why. The copies are separate, so nothing a run finds is ever read as gate evidence;
  look   one vision call (task 'review': the routed gateway sends pictures only to a model of vision_models) on the desktop
         and mobile screenshots visual QA took in the last `run` of this very version; the writer gets what it saw as text.

It is a wrapper around engine.generator, so everything after it is unchanged: the engine applies the transform, the
pre-flight and then the WHOLE chain, from the start, to what comes back. No gate is skipped and no run here counts as one.
The guards of a repair round hold for every edit: test_edit_guard.TestEditLedger and plan_floor.

What is returned is the best version that was RUN: a later version replaces an earlier one only when it ranks strictly
higher (AutonomousProductEngine.judge and rank, the repair loop's rules), or when both passed everything and the later one
has no more layout findings and no more warnings of the gates that only warn. Before all that, fewer findings of the
security scan are better: no repair round sees that scan, so a version it refuses is a lost build. An edit that was never run is dropped, by name. When the first write stays the best, its own
patch is returned unchanged.

Bounds, all in code; each stop is logged and kept in the evidence with its reason:
  MAX_STEPS model steps; MAX_RUNS runs (the first is the platform's, before the first step) and one final run; MAX_LOOKS;
  LOOP_SECONDS to start a step; MIN_SECONDS_LEFT of the build's own time, below which nothing here starts;
  KEEP_FOR_THE_BUILD_USD and KEEP_FOR_THE_BUILD_CALLS of the whole build's own budget, which no call here may touch, so the
  repair after this stage always has money (a build that starts with less gets no tools); MAX_COST_USD of
  measured model spend. Both are checked BEFORE each call with a reserve for that call on EVERY route the router may try
  for it (Session.reserve, reserve_calls); the build's own remainder counts the transient retries too. And the router asks
  both again before EVERY request of the call (a retry, another model, a continuation), at that request's own worst case:
  its real prompt and its output cap (Session.ceiling, RoutedModelGateway.stage_ceiling_usd). A request that could pass
  either is not sent, so a call that keeps failing cannot pass them. Time is checked with what the next action is expected to take, and leaves the gates' own run and
  the start of one repair round.
The limits are the BUILD's, not a worker's: what was used is written with the build's checkpoint before every action, and a
worker that continues the build goes on from there (Session.save, install's `earlier`).
A cancel, a deadline, a lost ledger or the build's own budget stop is never swallowed (verification_verdict).

COMPACT (OMNI_CODEGEN_TOOLS_COMPACT=owner, default off, and only on a build whose whole budget is COMPACT_BUDGET_USD or less):
under such a budget the 5 USD kept above is more than the build has, so no tool ever started. The loop is shorter (COMPACT_*),
its limit and what it keeps are shares of the build's budget, and only the first ranked route is reserved, for one try.
The per-request ceiling is the same and still refuses what does not fit. The record says mode 'compact'.

With OMNI_SKILL_CHECKS on (the owner's account) every run is also judged by the skills' checks (skill_checks.for_version)
and the evidence records per skill what was found, cleared and stayed. Only `repair` tells the writer (file, line, fix).

Evidence: build_jobs.evidence_json.codegen_tools (every step, tool call and cost); absent when the flag is off.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Mapping
from decimal import Decimal
from types import SimpleNamespace
from typing import NamedTuple

from . import skill_checks
from .agentic_repair import ACTION_SCHEMA, AgenticRepairAgent, _one
from .repository_patch import FilePatch, PatchValidationError, apply_patch, normalize_repo_path
from .security_testing import hostile_repository_scan
from .skills_runtime import REQUEST_FIDELITY_GUIDANCE

_LOG = logging.getLogger(__name__)

MAX_STEPS = 12
MAX_RUNS = 4
MAX_LOOKS = 3
LOOP_SECONDS = 900
MIN_SECONDS_LEFT = 1500            # what the gates and at least one repair round need after this stage
RUN_SECONDS = 300                  # what a run is expected to take, unless a longer one was measured (an estimate)
FIRST_RUN_SECONDS = 700            # the same before any run of this build was measured: a cautious estimate, no real run was timed
CALL_SECONDS = 120                 # the same for a model call
MAX_COST_USD = Decimal('3.00')
RESERVE_INPUT_BYTES = 20_000       # the prompt a call is priced with before it is written: 16,000 output tokens and this cost 0.40 USD
# What the loop leaves of the WHOLE build's budget and call limit for the repair and the reviews after it (an estimate: two
# repair rounds of up to 10 steps, one call held at its worst case, and the reviews; docs/design/codegen-tools.md)
KEEP_FOR_THE_BUILD_USD = Decimal('5.00')
KEEP_FOR_THE_BUILD_CALLS = 40
STEP_MAX_TOKENS = 16_000
# The compact mode (docs/design/codegen-tools.md, "A build of 3 USD or less"). The numbers are the author's estimates.
COMPACT_BUDGET_USD = Decimal('3.00')   # a build whose whole budget is this or less takes the compact mode, when it is on
COMPACT_COST_SHARE = Decimal('0.20')   # of the build's budget: the stage's own limit
COMPACT_KEEP_SHARE = Decimal('0.45')   # of the build's budget: kept for the repair and the reviews, never above the 5.00
COMPACT_MAX_STEPS = 4
COMPACT_MAX_RUNS = 2
COMPACT_MAX_LOOKS = 1
COMPACT_STEP_MAX_TOKENS = 8_000       # what a step asks for; a model's own catalogue floor still raises it
LOOK_MAX_TOKENS = 3_000
MAX_LOOK_FINDINGS = 6
MAX_QUESTION_CHARS = 400
_SHOWN_FAILURES = 12

TOOLS_SYSTEM = (
    'You are the senior engineer who has just written the first version of a product. Before it is handed over for '
    'verification you run it, look at it and improve it inside its repository. You work in steps; each answer is ONE '
    'JSON object choosing ONE action:\n'
    '{"action": "read", "paths": ["<file>", ...]}  -- read whole files (you see only their names and sizes until you '
    'read them)\n'
    '{"action": "search", "pattern": "<python regex>"}  -- find where something is defined or used\n'
    '{"action": "edit", "edits": [{"path": "<file>", "old": "<exact text now in the file>", "new": "<its '
    'replacement>"}]}  -- change existing files with exact edit blocks: "old" is copied exactly and occurs exactly once '
    'in the file; all edits of one answer apply together or not at all. A NEW file is sent whole: "files": [{"path": '
    '"<file>", "content": "<the whole file>"}]; an existing file over 12000 characters is never sent whole\n'
    '{"action": "run"}  -- build, test and start the product in the sandbox and open it in a real browser, with the build\'s '
    'own checks that cost no money; you get the failures, the layout findings, "warnings" (checks that do not fail the build '
    'but found something), "not_checked_here" (the checks this run did not make: passing here says nothing about them), and '
    'fresh screenshots are taken\n'
    '{"action": "look", "question": "<what you want to know>"}  -- a reviewer looks at the desktop and phone screenshots '
    'of the version you last ran and tells you what is visibly wrong\n'
    '{"action": "submit", "note": "<one line: what you improved>"}  -- finish\n'
    'Answer with the JSON object only: never text before or after it.\n'
    '"failures" holds what the first run of your version found. Method: fix the cause of each failure in the file that '
    'owns it, run again, look at the screenshots, improve what a customer would notice, and run again before you submit. '
    'Only a version that was run can be delivered: an edit you never ran is dropped. A passing version replaces an earlier '
    'passing one only when it has no more layout findings and no more warnings. Keep every behaviour that already '
    'passes. Never weaken a test or an acceptance step; an edit that does is put back. File content keeps every newline '
    'and indentation. Runs, looks and steps are limited (each result says what is left); if nothing needs '
    'changing, submit.'
    + REQUEST_FIDELITY_GUIDANCE
)

TOOLS_SCHEMA = {'anyOf': [*ACTION_SCHEMA['anyOf'], _one('run', []), _one('look', [], question={'type': 'string'})]}

LOOK_SYSTEM = (
    'You look at screenshots of a website or web app for the engineer who built it, and say only what you can see. You are '
    'given one picture per name in "pictures", in that order, the product\'s goal, and the engineer\'s question. Answer with ONE '
    'JSON object: {"seen": {"<picture>": ["<text copied from that picture>", ...]}, "findings": [{"picture": '
    '"<picture>", "visible_text": "<text next to the problem, copied from the picture>", "problem": "<what is visibly '
    'wrong>", "change": "<the concrete change>"}], "answer": "<your answer to the question>"}.\n'
    '"seen" has every picture you were given, with 1 to 6 short texts read in it. At most 6 findings, the most harmful to a '
    'customer first: text cut or overlapping, unreadable contrast, a broken or empty area, a control off the screen, a '
    'wrong reading direction. No finding is a valid result: write an empty list. Never report what is not in the picture.'
)


class LookRefused(ValueError):
    """The look's answer did not come from the pictures."""


def look_verdict(data, *, pictures: list[str], source: str, sent: str) -> dict:
    """The answer of a look, from its accepted fields only; LookRefused when it is not a reading of these pictures (the
    same rule as the crew's reviewer: every copied text is on the product, and one of them was not in the request)."""
    from .site_content.crew_review import MAX_SEEN, MAX_SEEN_CHARS, _on_page, _quoted, norm
    seen = data.get('seen') if isinstance(data, dict) else None
    if not isinstance(seen, dict) or set(seen) != set(pictures):
        raise LookRefused(f'"seen" must have exactly the pictures {pictures}')
    read_in_picture = False
    for name in pictures:
        texts = seen[name]
        if not isinstance(texts, list) or not 1 <= len(texts) <= MAX_SEEN:
            raise LookRefused(f'"seen" needs 1 to {MAX_SEEN} texts for {name}')
        for text in texts:
            quoted = _quoted(text, MAX_SEEN_CHARS)
            if quoted is None or not _on_page(quoted, source):
                raise LookRefused(f'{str(text)[:80]!r} is not text of this product ({name})')
            read_in_picture = read_in_picture or f' {norm(quoted)} ' not in sent
    if not read_in_picture:
        raise LookRefused('every text it says it read was in the request')
    raw = data.get('findings')
    if not isinstance(raw, list) or len(raw) > MAX_LOOK_FINDINGS:
        raise LookRefused(f'"findings" must be a list of at most {MAX_LOOK_FINDINGS}')
    findings = []
    for item in raw:
        if not isinstance(item, dict) or item.get('picture') not in pictures:
            raise LookRefused('a finding names a picture it was not given')
        clean = {k: _quoted(item.get(k), 400) for k in ('visible_text', 'problem', 'change')}
        if None in clean.values() or not _on_page(clean['visible_text'], source):
            raise LookRefused('a finding is not tied to text of the product')
        findings.append({'picture': item['picture'], **clean})
    return {'findings': findings, 'answer': str(data.get('answer') or '')[:600]}


def _both_ends(text: str, head: int = 2500, tail: int = 1500) -> str:
    """The start of a failure's evidence names the step or the assert that failed, the end holds the log: both are kept."""
    return text if len(text) <= head + tail else text[:head] + '\n<... cut ...>\n' + text[-tail:]


# The gates a build installs around its chain, by class. _FREE read the files and the pages the chain already served; _BROWSER
# open the product in the sandbox again (no money, minutes), so they run here only when they can fail the build. A class
# that is in none of these is named as not run, never skipped in silence.
_FREE = frozenset({'WindowGateExecutor', 'SkillGateExecutor', 'MainImageExecutor', 'LogoExecutor', 'GeneratedImagesExecutor',
                   'BadgeTableExecutor', 'PlatformIconsExecutor', 'AppStatesExecutor', 'AppDesignExecutor', 'AssetPlanExecutor',
                   'AssetMarkerExecutor'})
_BROWSER = frozenset({'RtlVerifyExecutor', 'RuntimeLoadExecutor', 'ClickFlowExecutor', 'AppleGateExecutor', 'FullPageGate'})
_NO_CHECK = frozenset({'ControlledExecutor', 'PlanAdmittedExecutor'})      # the build's bookkeeping, no check of the product
_LAST = ('last_gate', 'last_check', 'last_load', 'last_rtl', 'last_apple')
MODEL_REVIEWS = 'the model reviews of the build (product review, design critic): they cost money and run after you submit'


def _gate_name(wrapper) -> str:
    gate = vars(wrapper).get('gate')
    return type(wrapper).__name__.removesuffix('Executor') + (f' {gate}' if isinstance(gate, str) else '')


def _on_top(build_chain, chain) -> tuple[object, list, list[str]]:
    """`chain` (fresh) with copies of the gates the build wrapped around its own chain of the same type, inner first, as the
    build has them. Returns (chain, the copies, what is not run and why)."""
    from .behavior_acceptance import MAX_CHAIN, ChainTooLong
    wrappers, at = [], build_chain
    while at is not None and type(at) is not type(chain):
        wrappers.append(at)
        if len(wrappers) > MAX_CHAIN:
            raise ChainTooLong(f'executor chain longer than {MAX_CHAIN} wrappers')
        at = getattr(at, '__dict__', {}).get('_inner')
    copies, not_run = [], [MODEL_REVIEWS]
    for wrapper in reversed(wrappers):
        kind, mode = type(wrapper).__name__, vars(wrapper).get('mode')
        if kind in _NO_CHECK:
            continue
        if kind not in _FREE | _BROWSER:
            not_run.append(f'{_gate_name(wrapper)}: not known to the tools')
            _LOG.error('CODEGEN_TOOLS_GATE_UNKNOWN %s: not run in the tools', kind)
            continue
        if kind in _BROWSER and mode != 'block':
            not_run.append(f'{_gate_name(wrapper)}: it only warns in this build and needs its own browser runs')
            continue
        copy = object.__new__(type(wrapper))               # not copy.copy: a wrapper's __getattr__ asks its _inner
        vars(copy).update({**vars(wrapper), '_inner': chain})
        vars(copy).pop('execute', None)                    # build_stages.time_checks: the build's own timed run, never the copy's
        if kind == 'PlatformIconsExecutor':                # its rows are the build's evidence
            copy._state = type(wrapper._state)(wrapper._state.platforms)
        if kind == 'FullPageGate':                         # its rounds, findings and advice are the build's evidence
            copy.record = dict(wrapper.record)
            copy.claims = None                              # read by the product review, a paid call (not run here)
        if kind == 'AppleGateExecutor':                    # its static and render checks; the reviewers are paid calls
            copy.gateway = None
            not_run.append(f'{_gate_name(wrapper)}: its two model reviewers')
        copies.append(copy)
        chain = copy
    return chain, copies, not_run


def _said_not_run(copies) -> list[str]:
    """The copies that ran and answered NOT_RUN, or that a failure before them kept from starting."""
    out = []
    for gate in copies:
        said = [vars(gate)[k] for k in _LAST if k in vars(gate)]
        if any(isinstance(v, dict) and v.get('status') == 'NOT_RUN' for v in said):
            why = next(v.get('reason') or v.get('not_run') for v in said if isinstance(v, dict))
            out.append(f'{_gate_name(gate)}: {why}'[:240])
        elif type(gate).__name__ in _BROWSER and said and said[-1] is None:
            out.append(f'{_gate_name(gate)}: it starts only on a version with no failure before it')
    return out


def _warnings(copies, probe: dict | None) -> tuple[list[str], int]:
    """What the gates that only warn found, as text, and how many findings there are before any gate cut its list. `probe` is the
    browser click-through's last result: its findings that do not block (the VIEW gate's among them) are warnings too."""
    from .browser_probe import BLOCKING
    out, total = [], 0

    def add(name: str, items: list, found: int) -> None:
        nonlocal total
        total += max(found, len(items), 1)
        out.extend(f'{name}: {item}'[:400] for item in items or ['it found something and gave no detail'])
    for gate in copies:
        own = vars(gate)
        if type(gate).__name__ == 'PlatformIconsExecutor':
            missing = [f"the page has no link to {r['platform']}" for r in gate._state.rows if r['status'] == 'NO_LINK']
            if missing:
                add(_gate_name(gate), missing, len(missing))
            continue
        said = next((own[k] for k in _LAST if isinstance(own.get(k), dict)), None)
        if own.get('mode') == 'block' or said is None or said.get('status') != 'fail':
            continue
        if 'failures' in said:                             # a gate of skill units
            for f in said['failures']:
                add(_gate_name(gate), [f"{f['code']} on {f['page']}: " + '; '.join(
                    f"{x.get('where')}: {x.get('why')}" if isinstance(x, dict) else str(x) for x in f['findings'])], f['found'])
            continue
        found = said.get('findings') or said.get('problems') or []
        add(_gate_name(gate), [f"{f.get('code') or f.get('state')} {f.get('where') or f.get('marker') or ''}: {f.get('why')}" for f in found],
            max(said.get('findings_total', 0), len(found) + said.get('findings_omitted', 0)))
    seen = [f for f in (probe or {}).get('findings') or () if f.get('kind') not in BLOCKING]
    if seen:
        add('browser', [f"{f.get('kind')}: {f.get('message', '')}" for f in seen], len(seen))
    return out, total


SECURITY_FAILURE_ID = 'TOOLS_SECURITY_SCAN'          # told to the code writer only: the build's own scan reports by itself
_SECURITY_WHY = {
    'SECRET_LITERAL': "this file has a payment or cloud secret's name followed by '=' or ':'; no file of the product may set or list one",
    'PRIVATE_KEY': 'this file holds a private key', 'PATH_ESCAPE': 'a path outside the repository',
    'SHELL_COMMAND': 'the manifest runs a shell', 'PRIVILEGE_ESCAPE': 'the manifest asks for a dangerous privilege',
    'INVALID_MANIFEST': '.omni/project.json cannot be read'}


def _security_failures(report) -> list:
    """The findings the release refuses, as failures the writer reads. The scan names a file or a command, never a value."""
    from .autonomous_core import AcceptanceFailure
    if report.passed:
        return []
    return [AcceptanceFailure(SECURITY_FAILURE_ID, f'the security scan refuses this version ({f.code}): {f.detail}. '
                              + _SECURITY_WHY.get(f.code, ''))
            for f in report.findings if f.severity in ('blocker', 'high')] or [
        AcceptanceFailure(SECURITY_FAILURE_ID, 'the security scan refuses this version and names no finding')]


def _cost(usage: dict) -> Decimal:
    from .site_content.agents import attempt_cost
    return sum((attempt_cost(a) for a in usage.get('attempts') or ()), Decimal('0'))


class StageMoney(Exception):
    """The next request could pass this stage's own money limit: it was not sent. The stage ends; the build goes on."""


class Limits(NamedTuple):
    """The limits of one build's stage: the constants above, or the compact mode's for a build of little money."""
    steps: int
    runs: int
    looks: int
    step_tokens: int
    cost_usd: Decimal          # the stage's own money limit
    keep_usd: Decimal          # of the build's budget, which no call here may touch
    compact: bool


def build_budget_usd(gateway) -> Decimal:
    """The model budget of the WHOLE build. A build that continues had its earlier workers' spend taken off the gateway's
    budget (build_checkpoint.carry_budget); it is added back, so a large build that is nearly spent stays a large build."""
    prior = getattr(gateway, 'prior_metered', None) or {}
    return Decimal(str(gateway.policy.external_budget_usd)) + sum(
        (Decimal(str(prior.get(k) or 0)) for k in ('metered_usd', 'unknown_exposure_usd')), Decimal('0'))


def limits_for(gateway, compact: bool) -> Limits:
    """`compact`: the flag is on for this account; the build takes the mode only when its budget is small too."""
    budget = build_budget_usd(gateway) if compact else None
    if budget is None or budget > COMPACT_BUDGET_USD:
        return Limits(MAX_STEPS, MAX_RUNS, MAX_LOOKS, STEP_MAX_TOKENS, MAX_COST_USD, KEEP_FOR_THE_BUILD_USD, False)
    cent = Decimal('0.01')
    return Limits(COMPACT_MAX_STEPS, COMPACT_MAX_RUNS, COMPACT_MAX_LOOKS, COMPACT_STEP_MAX_TOKENS,
                  (budget * COMPACT_COST_SHARE).quantize(cent),
                  min(KEEP_FOR_THE_BUILD_USD, (budget * COMPACT_KEEP_SHARE).quantize(cent)), True)


class Metered:
    """A task's gateway that measures every call from the router's own attempt records, whether it answered or failed, and
    keeps the control exception the loop's `except Exception` would otherwise turn into a trace line."""

    def __init__(self, inner, role: str, calls: list, clock, *, gateway, ceiling, limits: Limits):
        self._inner, self._role, self._calls, self._clock = inner, role, calls, clock
        self._gateway, self._ceiling, self._limits = gateway, ceiling, limits
        self.control_error: BaseException | None = None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def complete_json(self, **kwargs):
        from .site_content.agents import _measured
        from .verification_verdict import control_exceptions
        from .model_policy import ModelPolicyViolation
        start, began = len(self._inner.recorder.records), self._clock()
        self._gateway.stage_ceiling_usd = self._ceiling()
        try:
            return self._inner.complete_json(**kwargs)
        except control_exceptions() as exc:
            # the ceiling is always below the build's own budget, so a refused budget is this stage's, not the build's
            if isinstance(exc, ModelPolicyViolation) and 'budget exceeded' in str(exc):
                raise StageMoney(f'money: the next request of a {self._role} could pass the limit of {self._limits.cost_usd} USD or the '
                                 f'{self._limits.keep_usd} USD kept for the build: it was not sent') from exc
            self.control_error = exc
            raise
        finally:
            self._gateway.stage_ceiling_usd = None
            usage = _measured(self._inner, start, self._role, kwargs.get('max_tokens'))
            self._calls.append({'role': self._role, 'seconds': round(self._clock() - began, 1),
                                'cost_usd': str(_cost(usage)), 'attempts': usage['attempts']})


class ToolWriter(AgenticRepairAgent):
    """The repairer's loop with the writer's prompt, schema, limits, guards, and the two actions `run` and `look`."""

    def __init__(self, session: 'Session'):
        super().__init__(session.steps, fallback=SimpleNamespace(repair=lambda **_: ()))
        self.max_steps = session.limits.steps - session.earlier['steps']      # the base clamps the repairer's rounds to 10
        self.session = session

    def _step_kwargs(self) -> dict:
        return {'system': TOOLS_SYSTEM, 'schema': TOOLS_SCHEMA, 'max_tokens': self.session.limits.step_tokens, 'exact_cap': True}

    def _stop_before_step(self, step: int, work: dict) -> bool:
        self.session.step, self.session.work = step, work
        self.session.control.checkpoint()          # cancel, no progress and the hard stop, before a step is paid for
        if self.session.stop_if(self.session.cannot_start('step')):
            return True
        self.session.steps_paid += 1
        self.session.save(self.session.reserve('step'))
        return False

    def _apply(self, work: dict, data) -> dict:
        before = dict(work)
        result = super()._apply(work, data)
        if result.get('edit_misses'):
            return result
        try:
            for path in result['applied']:
                if normalize_repo_path(path) != path:
                    raise PatchValidationError(f'not a normal repository path: {path!r}')
        except PatchValidationError as exc:
            work.clear()
            work.update(before)
            return {'applied': [], 'edit_misses': [{'path': path, 'code': 'UNSAFE_PATH', 'message': str(exc)}]}
        refused = self.session.guard(before, work)
        result['applied'] = sorted(p for p in work if work[p] != before.get(p))
        return {**result, **({'put_back': refused} if refused else {})}

    def _extra_action(self, action: str, work: dict, data: dict) -> dict | None:
        if action == 'run':
            return self.session.run_for_the_writer(work)
        if action == 'look':
            return self.session.look(work, str(data.get('question') or '')[:MAX_QUESTION_CHARS])
        return None


class Session:
    """One build's tool stage: the working copy, the versions that were run, the money, the time and the evidence."""

    def __init__(self, *, core, gateway, control, prompt: str, report: dict, chain_factory, clock,
                 security_scan, earlier: dict | None = None, compact: bool = False):
        from .attempt_ledger import TaskTaggedGateway
        self.security_scan = security_scan
        self.core, self.control, self.prompt, self.report, self._clock = core, control, prompt, report, clock
        self.chain_factory = chain_factory
        self.calls: list[dict] = []                 # every model call of this stage, measured
        self.gateway = gateway
        limits = self.limits = limits_for(gateway, compact)
        if limits.compact:
            report.update(mode='compact', limits={
                **report.get('limits', {}), 'steps': limits.steps, 'runs': limits.runs, 'looks': limits.looks,
                'cost_usd': str(limits.cost_usd), 'kept_usd': str(limits.keep_usd), 'step_max_tokens': limits.step_tokens,
                'build_budget_usd': str(build_budget_usd(gateway))})
        self.steps = Metered(TaskTaggedGateway(gateway, 'codegen'), 'step', self.calls, clock, gateway=gateway, ceiling=self.ceiling,
                             limits=limits)
        self.eyes = Metered(TaskTaggedGateway(gateway, 'review'), 'look', self.calls, clock, gateway=gateway, ceiling=self.ceiling,
                            limits=limits)
        used = (earlier or {}).get('used') or {}     # what the build's earlier workers used of these limits
        self.earlier = {'cost_usd': Decimal(str(used.get('cost_usd', '0'))) + Decimal(str(used.get('in_flight_usd', '0'))),
                        'seconds': float(used.get('seconds', 0)), 'steps': int(used.get('steps', 0))}
        self.started = clock()
        self.step, self.work = None, None
        self.runs, self.looks, self.steps_paid = int(used.get('runs', 0)), int(used.get('looks', 0)), 0
        self.longest_run = float(used.get('longest_run', 0))
        self.tools: list[dict] = []                 # every run and look
        self.versions: dict[str, dict] = {}         # fingerprint -> a version that was run
        self.best: dict | None = None
        self.refused: list[str] = []
        self.ledger = self.floor = None
        self.base: dict = {}

    # ------------------------------------------------------------------ bounds
    def spent(self) -> Decimal:
        """The build's model spend in this stage, an earlier worker's included."""
        return self.earlier['cost_usd'] + sum((Decimal(c['cost_usd']) for c in self.calls), Decimal('0'))

    def elapsed(self) -> float:
        return self.earlier['seconds'] + self._clock() - self.started

    def expected(self, action: str) -> float:
        """How long the next action is taken to last: the longest of its kind so far, never less than the estimate."""
        if action == 'run':
            return max(RUN_SECONDS, self.longest_run or FIRST_RUN_SECONDS)
        return max([CALL_SECONDS, *(c['seconds'] for c in self.calls)])

    def no_time(self, action: str) -> str:
        """Why `action` may not start for lack of the BUILD's time, or ''. A final run is bound by this one alone. What is
        kept is the gates' own run after this stage and, after it, the start of a repair round (BuildControl.out_of_repair_time)."""
        left, needs = self.control.time_left(), self.expected(action)
        after_repair_stop = self.control.stop_at_seconds - self.control.repair_until_seconds
        kept = max(MIN_SECONDS_LEFT, after_repair_stop + self.expected('run'))
        return '' if left - needs > kept else (f'build_time: {int(left)} s are left of the build; a {action} is expected to take '
                                               f'{int(needs)} s and {int(kept)} s are kept for the gates and a repair round')

    def routes(self, action: str) -> list:
        """Every route the router may try for one such call (the ranked ones; a staged task has no others)."""
        from .vision_models import accepts_images
        task, cap, images = ('review', LOOK_MAX_TOKENS, {'images': (b'', b'')}) if action == 'look' else ('codegen', self.limits.step_tokens, {})
        ranked = self.gateway.ranked_routes({'system': '', 'user': 'x' * RESERVE_INPUT_BYTES, 'max_tokens': cap,
                                             'exact_cap': True, **images}, task)
        routes = [route for route, _, _ in ranked if not images or accepts_images(route.endpoint.model)]
        if not self.gateway._staged(task):
            routes += [r for r in (self.gateway.primary, *self.gateway.fallback) if r is not None]
        return routes[:1] if self.limits.compact else routes      # compact: the ceiling alone holds the other routes

    def reserve(self, action: str) -> Decimal:
        """What the next call is taken to cost when every route is tried and only the last one answers: each route at its
        own price for its cap, never below the dearest attempt of its kind so far."""
        role = 'look' if action == 'look' else 'step'
        dearest = max([Decimal('0'), *(_cost({'attempts': [a]}) for c in self.calls if c['role'] == role for a in c['attempts'])])
        return sum((max(Decimal(str(r.max_estimated_cost_usd)), dearest) for r in self.routes(action)), Decimal('0'))

    def reserve_calls(self, action: str) -> int:
        """The provider calls one such call may make: every route, with its transient retries."""
        return len(self.routes(action)) * (1 + self.gateway.transient_retries)

    def reserve_with_retries(self, action: str) -> Decimal:
        """The same for money: an answer that breaks off is billed, and the router asks the same route again. This is what the
        build's own remainder is held to; the stage's MAX_COST_USD is held to one try a route (`reserve`). Compact: one try
        here too, and the ceiling holds each retry, so what is kept is never touched."""
        return self.reserve(action) * (1 if self.limits.compact else 1 + self.gateway.transient_retries)

    def ceiling(self) -> Decimal:
        """What the build's authorized spend may reach during the next call: this stage's own limit, and what is kept for
        the rest of the build. The router holds every request to it, retries and continuations included."""
        spent = Decimal(str(self.gateway.state.external_spend_usd))
        return min(spent + self.limits.cost_usd - self.spent(),
                   Decimal(str(self.gateway.policy.external_budget_usd)) - self.limits.keep_usd)

    def no_build_budget(self, action: str) -> str:
        """Why no further call may start for the sake of the BUILD's own budget and call limit, or ''."""
        policy, state = self.gateway.policy, self.gateway.state
        left = Decimal(str(policy.external_budget_usd)) - Decimal(str(state.external_spend_usd))
        if left - self.reserve_with_retries(action) < self.limits.keep_usd:
            return (f'build_budget: {left} USD are left of the build, and {self.limits.keep_usd} USD are kept for the '
                    'repair and the reviews after this stage')
        calls = policy.max_external_calls_per_build - (state.external_calls - state.continuation_calls)
        if calls - self.reserve_calls(action) < KEEP_FOR_THE_BUILD_CALLS:
            return (f'build_calls: {calls} calls are left of the build, and {KEEP_FOR_THE_BUILD_CALLS} are kept for the '
                    'repair and the reviews after this stage')
        return ''

    def cannot_start(self, action: str) -> str:
        """Why no further step, run or look may start, or ''. A run has no provider cost, and it is only worth its time when
        a step can follow it: it is held to a step's money."""
        elapsed, needs = self.elapsed(), self.expected(action)
        if elapsed + needs > LOOP_SECONDS:
            return f'loop_time: {int(elapsed)} s used and {int(needs)} s expected for a {action}, the limit is {LOOP_SECONDS} s'
        if self.no_time(action):
            return self.no_time(action)
        if self.no_build_budget(action):
            return self.no_build_budget(action)
        spent, reserve = self.spent(), self.reserve(action)
        if spent + reserve > self.limits.cost_usd:
            return f'money: {spent} USD spent and {reserve} USD kept for the next call pass the limit of {self.limits.cost_usd} USD'
        if self.ledger is not None and self.ledger.escalate:
            return f'test_value_fixed_twice: {self.ledger.escalate}'
        return ''

    def cannot_begin(self) -> str:
        """Why the stage may not begin, or go on after an earlier worker, or ''. Its first run takes minutes of the sandbox and
        only a step after it makes it worth them: both must fit."""
        if self.earlier['steps'] >= self.limits.steps:
            return f'steps: the earlier worker used all {self.limits.steps}'
        if self.runs >= self.limits.runs:
            return f'runs: the earlier worker used all {self.limits.runs}'
        both = self.elapsed() + self.expected('run') + self.expected('step')
        if both > LOOP_SECONDS:
            return f'loop_time: a run and a step after it would end at {int(both)} s, the limit is {LOOP_SECONDS} s'
        return self.cannot_start('run')

    def too_large(self) -> str:
        """Why no edit of this product could be applied (repository_patch.apply_patch holds each one to its limits), or ''. The
        platform's own files count too, so a first write that fits may pass them; steps would then be paid for nothing."""
        try:
            apply_patch(self.base, ())
        except PatchValidationError as exc:
            return f'size: {exc} before any edit, so every edit would be refused'
        return ''

    def save(self, in_flight=Decimal('0')) -> None:
        """Write what the stage used so far with the build's checkpoint, before the next action starts: a worker that continues
        the build goes on with the same limits. `in_flight` is the reserve of the call that starts now; a worker that dies in
        it is taken to have spent it. The writer logs and lists a checkpoint it cannot write; the build goes on."""
        self.report.update(self.evidence(in_flight=in_flight))
        self._keep()

    def _keep(self) -> None:
        """The build's checkpoint during this stage. A build that a plan drives keeps the code too: the best version that was
        run, or the first write before any run. The worker after a lost one goes on from it and writes nothing again."""
        repository = self.best['repository'] if self.best is not None else self.base
        if not (repository and self.core.keep_draft(self.spec, repository=repository)):
            self.core._checkpoint('spec', {'spec': self.spec})

    def stop_if(self, why: str) -> bool:
        if why:
            self.report['stop'] = why
            _LOG.warning('CODEGEN_TOOLS_STOPPED %s; the best version that was run is kept', why)
        return bool(why)

    # ------------------------------------------------------------------ versions
    def open(self, initial) -> dict:
        """The working copy the writer reads and edits: the first write after the platform's transform, redacted exactly
        as the repairer's copy is (AutonomousProductEngine._repair_summary)."""
        from .plan_floor import plan_block
        from .repair_contracts import _TEST_FILE
        from .test_edit_guard import TestEditLedger, customer_facts
        self.base = self._transformed(apply_patch({}, initial))
        redact = getattr(getattr(self.core, 'repository_transform', None), 'redact', None)
        self.shown = dict(redact(self.base) if redact else self.base)
        self.floor = plan_block(self.base)
        self.ledger = TestEditLedger(frozenset(p for p in self.shown if _TEST_FILE.search(p)), customer_facts(self.prompt))
        return dict(self.shown)

    def _transformed(self, repo: dict) -> dict:
        transform = getattr(self.core, 'repository_transform', None)
        return transform(repo) if transform else repo

    def product(self, work: dict) -> dict:
        """The repository the engine would verify if this working copy were delivered."""
        changed = tuple(FilePatch(p, t) for p, t in sorted(work.items()) if t != self.shown.get(p))
        return self._transformed(apply_patch(self.base, changed)) if changed else self.base

    def guard(self, before: dict, work: dict) -> list[str]:
        """The repair round's two guards on one edit; what they refuse is put back in `work` and said."""
        from . import plan_floor
        from .repair_contracts import _TEST_FILE
        kept, notes = self.ledger.review(before, work)
        kept, lost = plan_floor.enforce(kept, self.floor, before)
        if lost:
            notes = notes + [plan_floor.note(lost)['message'] + ' (' + '; '.join(lost)[:300] + ')']
        work.clear()
        work.update(kept)
        # a test the writer adds here is a test it wrote in this build: the same rule holds for its next edit
        self.ledger.builder_tests = self.ledger.builder_tests | {p for p in work if p not in before and _TEST_FILE.search(p)}
        self.refused += notes
        return notes

    # ------------------------------------------------------------------ run
    def _chain(self):
        """A fresh production chain without the model review, under copies of this build's free gates. The approved scope of the build's own behavioural check is
        handed to it; the whole-site pictures (OMNI_REVIEW_FULL_PAGE) are the reviewers', not taken here."""
        from .behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
        from .browser_probe import BrowserFlowExecutor
        from .visual_qa import VisualQAExecutor
        chain = self.chain_factory()
        scope = self.core._acceptance_scope()
        behaviour = find_in_chain(chain, BehaviorAcceptanceExecutor)
        if scope is not None and behaviour is not None:
            behaviour.scope = scope
        own = find_in_chain(getattr(self.core, 'executor', None), BehaviorAcceptanceExecutor)
        if own is not None and behaviour is not None:
            behaviour.account_id = own.account_id
        visual = find_in_chain(chain, VisualQAExecutor)
        visual.full_page_review = False
        own_visual = find_in_chain(getattr(self.core, 'executor', None), VisualQAExecutor)
        if own_visual is not None and getattr(own_visual, 'extra_enforce', None):    # the rules this route blocks on
            visual.extra_enforce = own_visual.extra_enforce
            visual.swipe_strips = getattr(own_visual, 'swipe_strips', False)
        browser = find_in_chain(chain, BrowserFlowExecutor)
        chain, copies, not_run = _on_top(self.core.executor, chain)
        return chain, visual, browser, copies, not_run

    def run(self, work: dict, by: str) -> dict:
        """Run one version (never the same one twice) and keep it as the best when it is. Raises what the sandbox raises."""
        from .autonomous_core import AutonomousProductEngine as Engine
        repo = self.product(work)
        key = Engine._fingerprint(repo)
        if key in self.versions:
            return self.versions[key]
        self.control.checkpoint()
        self.control.log('info', 'הסוכן שכתב את הקוד מריץ את המוצר ובודק אותו לפני ההגשה')
        self.runs += 1
        self.save()
        row = {'tool': 'run', 'by': by, 'step': self.step, 'version': key[:12], 'cost_usd': '0',
               'cost_basis': 'the sandbox has no provider cost'}
        self.tools.append(row)
        began = self._clock()
        try:
            chain, visual, browser, copies, not_run = self._chain()
            report = chain.execute(repository=repo, spec=self.spec)
            refused = _security_failures(self.security_scan(repo))      # the worker runs it after the engine; no repair sees it
            failures = refused + Engine._observed_failures(SimpleNamespace(executor=chain), report)
            warnings, warning_count = _warnings(copies, getattr(browser, 'last_probe', None))
            # OMNI_SKILL_CHECKS (None when off): what the skills' checks find on this version, for the writer and the evidence
            checked = skill_checks.for_version(self.core.executor, repo, self.spec, chain,
                                               getattr(getattr(self.core, 'repository_transform', None), 'redact_text', None) or (lambda t: t),
                                               next((v['skills'] for v in reversed(list(self.versions.values())) if v.get('skills')), None))
        except BaseException as exc:
            row.update(status='ERROR', detail=f'{type(exc).__name__}: {exc}'[:300])
            raise
        finally:
            row['seconds'] = round(self._clock() - began, 1)
            self.longest_run = max(self.longest_run, row['seconds'])
            self.control.progress()
        shots = {k: v for k, v in (visual.last_shots or {}).items() if v}
        row.update(status='FAIL' if failures else 'PASS', warning_count=warning_count,
                   warnings=[w.split(' on ')[0][:80] for w in warnings[:_SHOWN_FAILURES]], layout_count=self._layout_count(visual.last_visual),
                   failures=[{'acceptance_id': f.acceptance_id, 'message': f.message[:200]} for f in failures[:_SHOWN_FAILURES]],
                   failure_count=len(failures), not_run=(not_run := not_run + _said_not_run(copies)), screenshots={k: hashlib.sha256(v).hexdigest() for k, v in shots.items()})
        if checked is not None:
            row['skill_findings'] = skill_checks.found_count(checked)
        version = {'version': key, 'repository': repo, 'failures': failures, 'shots': shots, 'looked': False, 'not_run': not_run,
                   **({'skills': checked} if checked is not None else {}),
                   'layout': self._layout(visual.last_visual), 'layout_count': row['layout_count'], 'security': len(refused),
                   'warnings': warnings, 'warning_count': warning_count}
        self.versions[key] = version
        if self.best is None or self._better(version, self.best):
            self.best = version
        return version

    @staticmethod
    def _better(version: dict, best: dict) -> bool:
        """Fewer security findings first: the engine's repair never sees that scan. Then strictly better, or both clean and
        neither the layout findings nor the warnings grew: an equal rank among FAILED versions keeps the earlier one, so an edit that trades
        one failure for another never replaces the first write."""
        from .autonomous_core import AutonomousProductEngine as Engine
        if version['security'] != best['security']:
            return version['security'] < best['security']
        new, old = ([f for f in v['failures'] if f.acceptance_id != SECURITY_FAILURE_ID] for v in (version, best))
        if not new and not old:
            return version['layout_count'] <= best['layout_count'] and version['warning_count'] <= best['warning_count']
        return (Engine.judge(new, old)[1]
                and Engine.rank(new) > Engine.rank(old))

    @staticmethod
    def _layout(visual: dict | None) -> list[str]:
        """Every layout finding of visual QA, the ones that do not block included."""
        return [f"{name}: {f.get('kind')} {f.get('at', '')} {f.get('detail', '')}".strip()[:240]
                for name, entry in ((visual or {}).get('viewports') or {}).items() for f in entry.get('findings') or ()][:12]

    @staticmethod
    def _layout_count(visual: dict | None) -> int:
        """How many there are, before visual QA and the list above cut them."""
        return sum(sum((entry.get('counts') or {}).values()) for entry in ((visual or {}).get('viewports') or {}).values())

    def warned(self, version: dict) -> list[str]:
        redact = getattr(getattr(self.core, 'repository_transform', None), 'redact_text', None) or (lambda t: t)
        return [redact(w) for w in version['warnings'][:_SHOWN_FAILURES]]

    def told(self, version: dict) -> list[dict]:
        """A version's failures as the writer reads them, redacted like the repairer's (AutonomousProductEngine)."""
        redact = getattr(getattr(self.core, 'repository_transform', None), 'redact_text', None) or (lambda t: t)
        return [{'acceptance_id': f.acceptance_id, 'message': redact(f.message or '')[:800],
                 'evidence': _both_ends(redact(f.evidence or ''))} for f in version['failures'][:_SHOWN_FAILURES]]

    def run_for_the_writer(self, work: dict) -> dict:
        if self.runs >= self.limits.runs:
            return {'error': f'no runs left ({self.limits.runs} used): submit, the platform runs your last edits once more'}
        why = self.cannot_start('run')
        if why:
            return {'error': f'the run did not start ({why}); submit now'}
        try:
            version = self.run(work, 'writer')
        except Exception as exc:
            from .verification_verdict import reraise_control
            reraise_control(exc)
            _LOG.error('CODEGEN_TOOLS_RUN_FAILED %s: %s', type(exc).__name__, exc)
            return {'error': f'the sandbox could not run this version ({type(exc).__name__}); nothing was checked',
                    'runs_left': self.limits.runs - self.runs}
        return {'passed': not version['failures'], 'failures': self.told(version), 'layout_findings': version['layout'],
                'layout_count': version['layout_count'], 'warnings': self.warned(version), 'warning_count': version['warning_count'],
                'not_checked_here': version['not_run'],
                'screenshots': sorted(version['shots']), 'is_best_so_far': version is self.best,
                **skill_checks.for_writer(version.get('skills')),
                'runs_left': self.limits.runs - self.runs}

    # ------------------------------------------------------------------ look
    def look(self, work: dict, question: str) -> dict:
        from .autonomous_core import AutonomousProductEngine as Engine
        from .site_content.crew_review import WithImages, norm, product_text
        from .verification_verdict import reraise_control
        if self.looks >= self.limits.looks:
            return {'error': f'no looks left ({self.limits.looks} used)'}
        version = self.versions.get(Engine._fingerprint(self.product(work)))
        if version is None:
            return {'error': 'this version was not run yet: "run" takes its screenshots, then "look"'}
        if not version['shots']:
            return {'error': 'the last run took no screenshots (the product did not reach the browser): fix its failures first'}
        if version['looked']:
            return {'error': 'these screenshots were already looked at: edit and run first'}
        why = self.cannot_start('look')
        if why:
            return {'error': f'the look did not start ({why}); submit now'}
        self.looks += 1
        self.save(self.reserve('look'))
        version['looked'] = True
        pictures = sorted(version['shots'])
        user = json.dumps({'pictures': pictures, 'goal': str(getattr(self.spec, 'summary', '') or
                                                             getattr(self.spec, 'title', ''))[:600],
                           'question': question}, ensure_ascii=False)
        row = {'tool': 'look', 'by': 'writer', 'step': self.step, 'version': version['version'][:12], 'pictures': pictures}
        self.tools.append(row)
        before = len(self.calls)
        try:
            data = WithImages(self.eyes, tuple(version['shots'][p] for p in pictures)).complete_json(
                system=LOOK_SYSTEM, user=user, max_tokens=LOOK_MAX_TOKENS, exact_cap=True)
            result = look_verdict(data, pictures=pictures, source=product_text(version['repository']),
                                  sent=' ' + norm(user) + ' ')
        except Exception as exc:
            reraise_control(exc)
            row.update(status='REFUSED' if isinstance(exc, LookRefused) else 'ERROR', detail=f'{type(exc).__name__}: {exc}'[:300])
            if isinstance(exc, StageMoney):
                _LOG.warning('CODEGEN_TOOLS_LOOK_NOT_SENT %s', exc)
                return {'error': f'the look did not start ({exc}); submit now'}
            _LOG.error('CODEGEN_TOOLS_LOOK_FAILED %s: %s', type(exc).__name__, exc)
            return {'error': 'nobody could read the screenshots this time; do not assume anything about them',
                    'looks_left': self.limits.looks - self.looks}
        finally:
            made = self.calls[before:]
            row.update(cost_usd=str(sum((Decimal(c['cost_usd']) for c in made), Decimal('0'))),
                       seconds=round(sum(c['seconds'] for c in made), 1))
        row.update(status='OK', findings=result['findings'])
        return {**result, 'looks_left': self.limits.looks - self.looks}

    # ------------------------------------------------------------------ the stage
    def refine(self, spec, initial):
        """The patch to deliver: `initial` itself, or every file of the best version that was run."""
        work = self.open(initial)
        why = self.too_large()
        if why:
            _not_run(self.report, why)
            return initial
        first = self.run(work, 'platform')
        writer = ToolWriter(self)
        self.report['_writer'] = writer
        skills = skill_checks.for_writer(first.get('skills'))     # the platform's run is a run too: the writer reads them here
        notes = self.told(first) + [{
            **skills,
            'acceptance_id': 'FIRST_RUN', 'evidence': '; '.join(first['layout'] + self.warned(first)),
            'message': ('Your first version was run: ' + (f'{len(first["failures"])} failure(s), listed here.' if first['failures']
                                                           else 'no check failed. Look at its screenshots.')
                        + (f" {first['layout_count']} layout finding(s) are in the evidence." if first['layout'] else '')
                        + (f" {first['warning_count']} warning(s) of checks that do not fail the build are in the evidence."
                           if first['warnings'] else '')
                        + (f" {len(skills['skill_findings'])} finding(s) of the skill checks are listed in \"skill_findings\"."
                           if skills else '')
                        + ' Not checked by a run: ' + '; '.join(first['not_run']) + '.')}]
        writer.repair(spec=spec, repo_summary={'_repository': work}, failures=notes)
        for metered in (self.steps, self.eyes):
            if metered.control_error is not None:
                raise metered.control_error
        self._last_run()
        return self.deliver(initial)

    def deliver(self, initial):
        if self.best is None or self.best['repository'] == self.base:
            self.report['status'] = 'KEPT_FIRST'
            return initial
        self.report.update(status='IMPROVED', delivered=self.best['version'][:12])
        return tuple(FilePatch(p, t) for p, t in sorted(self.best['repository'].items()))

    def _last_run(self) -> None:
        """The writer's last edits are run once when they were not; what is still not run is dropped, by name."""
        from .autonomous_core import AutonomousProductEngine as Engine
        from .verification_verdict import reraise_control
        work = self.work
        if work is None or Engine._fingerprint(self.product(work)) in self.versions:
            return
        why = self.no_time('run') or (self.ledger.escalate and f'test_value_fixed_twice: {self.ledger.escalate}')
        if not why:
            try:
                self.run(work, 'final')
                return
            except Exception as exc:
                reraise_control(exc)
                why = f'the final run failed: {type(exc).__name__}: {exc}'[:300]
        self.report['dropped_edits'] = {'files': sorted(p for p in work if work[p] != self.shown.get(p)), 'why': why}
        _LOG.error('CODEGEN_TOOLS_EDITS_DROPPED %s', why)

    def used(self, in_flight=None) -> dict:
        """What the build used of the limits, for the worker after this one."""
        return {'cost_usd': str(self.spent()), 'in_flight_usd': str(in_flight or Decimal('0')),
                'seconds': round(self.elapsed(), 1), 'steps': self.earlier['steps'] + self.steps_paid,
                'runs': self.runs, 'looks': self.looks, 'longest_run': self.longest_run}

    def evidence(self, *, in_flight=None) -> dict:
        """Every step with its action and cost, every tool call, and the totals. `in_flight` is given while the stage runs."""
        running = in_flight is not None
        writer = self.report.get('_writer') if running else self.report.pop('_writer', None)
        said = {t['step']: t for t in (writer.trace if writer else ()) if 'step' in t}
        steps = [{'step': i, 'action': (said.get(i) or {}).get('action'),
                  **{k: said[i][k] for k in ('note', 'rejected', 'error') if i in said and k in said[i]}, **call}
                 for i, call in enumerate(c for c in self.calls if c['role'] == 'step')]
        if not running and 'stop' not in self.report and writer is not None:
            submitted = any(s['action'] == 'submit' and 'note' in s for s in steps)
            failed = next((s['error'] for s in steps if 'error' in s), None)
            money = (failed or '').removeprefix('StageMoney: ')
            self.report['stop'] = 'submitted' if submitted else money if money != (failed or '') else (f'model: {failed}' if failed else
                                                                 f'steps: {self.limits.steps} used without a submit')
            if not submitted:
                _LOG.warning('CODEGEN_TOOLS_STOPPED %s; the best version that was run is kept', self.report['stop'])
        return {**({'status': 'RUNNING'} if running else {}), 'used': self.used(in_flight),
                **skill_checks.writer_evidence(list(self.versions.values()), self.best),
                'steps': steps, 'tools': self.tools, 'runs': self.runs, 'looks': self.looks, 'put_back': self.refused[-20:],
                'test_edits': self.ledger.evidence() if self.ledger is not None else None,
                'model_cost_usd': str(self.spent() - self.earlier['cost_usd']), 'seconds': round(self._clock() - self.started, 1),
                'first_failures': None if not self.versions else len(next(iter(self.versions.values()))['failures']),
                'best_failures': None if self.best is None else len(self.best['failures'])}


class ToolUsingGenerator:
    """engine.generator with the tool stage after its answer. Everything else is the generator's own."""

    def __init__(self, inner, **session):
        self._inner, self._session = inner, session

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def generate(self, spec):
        initial = self._inner.generate(spec)
        from .verification_verdict import control_exceptions
        report, earlier = self._session['report'], self._session.get('earlier')
        if earlier:                          # until here the report was the earlier worker's own (install)
            report.clear()
            report.update(_new_report(), earlier_workers=_earlier_workers(earlier))
        session = Session(**self._session)
        session.spec = spec
        why = session.cannot_begin()
        if why:
            report['used'] = session.used()  # a third worker does not start afresh
            _not_run(report, why)
            return initial
        try:
            return session.refine(spec, initial)
        except control_exceptions() as exc:
            report.update(status='STOPPED', stop=f'{type(exc).__name__}: {exc}'[:300])
            raise
        except Exception as exc:
            # the tools are an addition: when they break, the build goes on with the best version that was run (the first
            # write when none is better) and the evidence says so
            kept = session.deliver(initial)
            report.update(status='FAILED', kept=report['status'], stop=f'{type(exc).__name__}: {exc}'[:300])
            _LOG.error('CODEGEN_TOOLS_FAILED %s: %s; %s goes on to the gates', type(exc).__name__, exc, report['kept'],
                       exc_info=True)
            return kept
        finally:
            report.update(session.evidence())
            session._keep()                                      # what was used, with no call in flight


def _new_report() -> dict:
    return {'flag': 'owner', 'status': 'NOT_STARTED', 'limits': {
        'steps': MAX_STEPS, 'runs': MAX_RUNS, 'final_run': 1, 'looks': MAX_LOOKS, 'loop_seconds': LOOP_SECONDS,
        'build_seconds_kept': MIN_SECONDS_LEFT, 'cost_usd': str(MAX_COST_USD)}}


def _earlier_workers(earlier: dict) -> list[dict]:
    """The records of the workers before this one, oldest first."""
    return [*(earlier.get('earlier_workers') or ()), {k: v for k, v in earlier.items() if k != 'earlier_workers'}]


def _not_run(report: dict, why: str) -> None:
    report.update(status='NOT_RUN', reason=why)
    _LOG.warning('CODEGEN_TOOLS_NOT_RUN %s', why)


def _why_not(core, gateway, request: Mapping) -> str:
    """Why this build does not get the tools, or ''."""
    from .site_content import on_route
    from .stage_routing import quote_nightly_selftest
    if on_route(core):
        return 'the section library: its writer answers with a content document, not code'
    if 'game_state' in vars(core):
        return 'a game: its writer answers with one game file that the platform assembles (a later route)'
    components = (request.get('economics_quote') or {}).get('components')
    if not isinstance(components, Mapping):
        return 'the build has no admission quote, so a nightly self-test cannot be ruled out'
    if quote_nightly_selftest(components):
        return 'the nightly self-test measures the customer path inside its own cap'
    if not isinstance(getattr(getattr(gateway, 'recorder', None), 'records', None), list) or \
            not getattr(gateway, 'accepts_task_tag', False):
        return 'the gateway keeps no attempt records: the spend could not be measured'
    return ''


def _production_chain():
    from .investor_app import _verification_executor
    return _verification_executor(None)


def install(engine, *, request, gateway, control, prompt: str, chain_factory=_production_chain,
            clock=time.monotonic, earlier: dict | None = None, security_scan=hostile_repository_scan) -> bool:
    """Wrap the engine's generator when OMNI_CODEGEN_TOOLS is on for this account. Off: nothing is touched and nothing is
    recorded. On, for a build that cannot have the tools: NOT_RUN with the reason, in the log and the evidence.
    `earlier` is this stage's record in the checkpoint of a worker that died: its use counts against the same limits. A
    build that continues after the stage never generates again, and its record stays the earlier worker's."""
    from .pricing import codegen_tools, codegen_tools_compact
    request = request or {}
    compact = codegen_tools_compact(request.get('user_id'))      # read first: an unknown value fails before a paid call
    if not codegen_tools(request.get('user_id')):
        return False
    core = getattr(engine, 'core', engine)
    report = dict(earlier) if earlier else _new_report()
    core.codegen_tools = report
    why = _why_not(core, gateway, request)
    if why:
        _not_run(report, why)
        return False
    core.generator = ToolUsingGenerator(core.generator, core=core, gateway=gateway, control=control, prompt=prompt,
                                        report=report, chain_factory=chain_factory, clock=clock, earlier=earlier,
                                        security_scan=security_scan, compact=compact)
    return True


def interrupted(engine, repository: dict) -> None:
    """The build continues from `repository`, the draft of a worker that was lost in this stage: the stage is over, and its record
    says so. A stage that had ended and whose version could not be stored is said too: the draft is an older version."""
    from .autonomous_core import AutonomousProductEngine as Engine
    report = getattr(getattr(engine, 'core', engine), '__dict__', {}).get('codegen_tools')
    if report and report.get('delivered') and not Engine._fingerprint(repository).startswith(report['delivered']):
        report.pop('kept', None)
        report.update(status='INTERRUPTED', lost_version=report.pop('delivered'),
                      stop='the version the tools made was not stored before the worker was lost; the build goes on from an older one')
        _LOG.warning('CODEGEN_TOOLS_VERSION_LOST %s', report['lost_version'])
    elif report and report.get('status') == 'RUNNING':
        report.update(status='INTERRUPTED', stop='the worker was lost in this stage; the build goes on from the best version '
                                                 'that was run (the first write when none was)')
        _LOG.warning('CODEGEN_TOOLS_INTERRUPTED %s', report['stop'])


def evidence_of(engine) -> dict:
    """{'codegen_tools': ...} for the build's evidence, on success and on every failure exit; {} when the flag is off."""
    report = getattr(getattr(engine, 'core', engine), '__dict__', {}).get('codegen_tools')
    return {'codegen_tools': {k: v for k, v in report.items() if not k.startswith('_')}} if report else {}
