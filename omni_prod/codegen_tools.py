"""Tools for the agent that writes the code (OMNI_CODEGEN_TOOLS = off | owner, default off; pricing.codegen_tools).

Without this module the code writer answers once and never sees what it wrote: the sandbox, the browser and the screenshots
are used only by the gates, and only the repairer works in steps (docs/design/tool-engine.md section 0). Here, after the
first write and before every gate, the writer works on it with the repairer's own loop (agentic_repair.AgenticRepairAgent:
read, search, edit, submit) and two more actions:

  run    the product goes through a FRESH copy of the production chain without the model review
         (investor_app._verification_executor(None): consistency, dependencies, sandbox build and tests, preview start,
         behavioural plan, browser click-through, visual QA). The writer reads every failure. The copy is separate, so
         nothing it finds is ever read as gate evidence;
  look   one vision call (task 'review': the routed gateway sends pictures only to a model of vision_models) on the desktop
         and mobile screenshots visual QA took in the last `run` of this very version; the writer gets what it saw as text.

It is a wrapper around engine.generator, so everything after it is unchanged: the engine applies the transform, the
pre-flight and then the WHOLE chain, from the start, to what comes back. No gate is skipped and no run here counts as one.
The guards of a repair round hold for every edit: test_edit_guard.TestEditLedger and plan_floor.

What is returned is the best version that was RUN (AutonomousProductEngine.judge, the repair loop's rule). An edit that was
never run is dropped, by name. When the first write stays the best, its own patch is returned unchanged.

Bounds, all in code; each stop is logged and kept in the evidence with its reason:
  MAX_STEPS model steps; MAX_RUNS runs (the first is the platform's, before the first step) and one final run; MAX_LOOKS;
  LOOP_SECONDS to start a step; MIN_SECONDS_LEFT of the build's own time, below which nothing here starts;
  KEEP_FOR_THE_BUILD_USD and KEEP_FOR_THE_BUILD_CALLS of the whole build's own budget, which no call here may touch, so the
  repair after this stage always has money (a build that starts with less gets no tools); MAX_COST_USD of
  measured model spend, checked BEFORE each call with a reserve for that call (CALL_RESERVE_USD, or the dearest call so
  far). A call that costs more than its reserve can end above the ceiling by the difference, and then nothing follows it.
A cancel, a deadline, a lost ledger or the build's own budget stop is never swallowed (verification_verdict).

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

from .agentic_repair import ACTION_SCHEMA, AgenticRepairAgent, _one
from .repository_patch import FilePatch, PatchValidationError, apply_patch, normalize_repo_path
from .skills_runtime import REQUEST_FIDELITY_GUIDANCE

_LOG = logging.getLogger(__name__)

MAX_STEPS = 12
MAX_RUNS = 4
MAX_LOOKS = 3
LOOP_SECONDS = 900
MIN_SECONDS_LEFT = 1500            # what the gates and at least one repair round need after this stage
MAX_COST_USD = Decimal('3.00')
CALL_RESERVE_USD = Decimal('0.40')     # 16,000 output tokens at 20 USD/M is 0.32, and the input
# What the loop leaves of the WHOLE build's budget and call limit for the repair and the reviews after it (an estimate: two
# repair rounds of up to 10 steps, one call held at its worst case, and the reviews; docs/design/codegen-tools.md)
KEEP_FOR_THE_BUILD_USD = Decimal('5.00')
KEEP_FOR_THE_BUILD_CALLS = 40
STEP_MAX_TOKENS = 16_000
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
    '{"action": "run"}  -- build, test and start the product in the sandbox and open it in a real browser; you get every '
    'failure and layout finding, and fresh screenshots are taken\n'
    '{"action": "look", "question": "<what you want to know>"}  -- a reviewer looks at the desktop and phone screenshots '
    'of the version you last ran and tells you what is visibly wrong\n'
    '{"action": "submit", "note": "<one line: what you improved>"}  -- finish\n'
    'Answer with the JSON object only: never text before or after it.\n'
    '"failures" holds what the first run of your version found. Method: fix the cause of each failure in the file that '
    'owns it, run again, look at the screenshots, improve what a customer would notice, and run again before you submit. '
    'Only a version that was run can be delivered: an edit you never ran is dropped. Keep every behaviour that already '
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


def _cost(usage: dict) -> Decimal:
    from .site_content.agents import attempt_cost
    return sum((attempt_cost(a) for a in usage.get('attempts') or ()), Decimal('0'))


class Metered:
    """A task's gateway that measures every call from the router's own attempt records, whether it answered or failed, and
    keeps the control exception the loop's `except Exception` would otherwise turn into a trace line."""

    def __init__(self, inner, role: str, calls: list, clock):
        self._inner, self._role, self._calls, self._clock = inner, role, calls, clock
        self.control_error: BaseException | None = None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def complete_json(self, **kwargs):
        from .site_content.agents import _measured
        from .verification_verdict import control_exceptions
        start, began = len(self._inner.recorder.records), self._clock()
        try:
            return self._inner.complete_json(**kwargs)
        except control_exceptions() as exc:
            self.control_error = exc
            raise
        finally:
            usage = _measured(self._inner, start, self._role, kwargs.get('max_tokens'))
            self._calls.append({'role': self._role, 'seconds': round(self._clock() - began, 1),
                                'cost_usd': str(_cost(usage)), 'attempts': usage['attempts']})


class ToolWriter(AgenticRepairAgent):
    """The repairer's loop with the writer's prompt, schema, limits, guards, and the two actions `run` and `look`."""

    def __init__(self, session: 'Session'):
        super().__init__(session.steps, fallback=SimpleNamespace(repair=lambda **_: ()))
        self.max_steps = MAX_STEPS         # the base clamps the repairer's rounds to 10
        self.session = session

    def _step_kwargs(self) -> dict:
        return {'system': TOOLS_SYSTEM, 'schema': TOOLS_SCHEMA, 'max_tokens': STEP_MAX_TOKENS, 'exact_cap': True}

    def _stop_before_step(self, step: int, work: dict) -> bool:
        self.session.step, self.session.work = step, work
        self.session.control.checkpoint()          # cancel, no progress and the hard stop, before a step is paid for
        return self.session.stop_if(self.session.cannot_start())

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

    def __init__(self, *, core, gateway, control, prompt: str, report: dict, chain_factory, clock):
        from .attempt_ledger import TaskTaggedGateway
        self.core, self.control, self.prompt, self.report, self._clock = core, control, prompt, report, clock
        self.chain_factory = chain_factory
        self.calls: list[dict] = []                 # every model call of this stage, measured
        self.gateway = gateway
        self.steps = Metered(TaskTaggedGateway(gateway, 'codegen'), 'step', self.calls, clock)
        self.eyes = Metered(TaskTaggedGateway(gateway, 'review'), 'look', self.calls, clock)
        self.started = clock()
        self.step, self.work = None, None
        self.runs = self.looks = 0
        self.tools: list[dict] = []                 # every run and look
        self.versions: dict[str, dict] = {}         # fingerprint -> a version that was run
        self.best: dict | None = None
        self.refused: list[str] = []
        self.ledger = self.floor = None
        self.base: dict = {}

    # ------------------------------------------------------------------ bounds
    def spent(self) -> Decimal:
        return sum((Decimal(c['cost_usd']) for c in self.calls), Decimal('0'))

    def no_time(self) -> str:
        """Why nothing may start for lack of the BUILD's time, or ''. A final run is bound by this one alone."""
        left = self.control.time_left()
        return '' if left >= MIN_SECONDS_LEFT else (f'build_time: {int(left)} s are left of the build, less than the '
                                                    f'{MIN_SECONDS_LEFT} s kept for the gates')

    def reserve(self) -> Decimal:
        """What the next call is taken to cost: CALL_RESERVE_USD, or the dearest call so far."""
        return max([CALL_RESERVE_USD, *(Decimal(c['cost_usd']) for c in self.calls)])

    def no_build_budget(self) -> str:
        """Why no further call may start for the sake of the BUILD's own budget and call limit, or ''."""
        policy, state = self.gateway.policy, self.gateway.state
        left = Decimal(str(policy.external_budget_usd)) - Decimal(str(state.external_spend_usd))
        if left - self.reserve() < KEEP_FOR_THE_BUILD_USD:
            return (f'build_budget: {left} USD are left of the build, and {KEEP_FOR_THE_BUILD_USD} USD are kept for the '
                    'repair and the reviews after this stage')
        calls = policy.max_external_calls_per_build - (state.external_calls - state.continuation_calls)
        if calls - 1 < KEEP_FOR_THE_BUILD_CALLS:
            return (f'build_calls: {calls} calls are left of the build, and {KEEP_FOR_THE_BUILD_CALLS} are kept for the '
                    'repair and the reviews after this stage')
        return ''

    def cannot_start(self) -> str:
        """Why no further step, run or look may start, or ''."""
        elapsed = self._clock() - self.started
        if elapsed >= LOOP_SECONDS:
            return f'loop_time: {int(elapsed)} s used, the limit is {LOOP_SECONDS} s'
        if self.no_time():
            return self.no_time()
        if self.no_build_budget():
            return self.no_build_budget()
        spent, reserve = self.spent(), self.reserve()
        if spent + reserve > MAX_COST_USD:
            return f'money: {spent} USD spent and {reserve} USD kept for the next call pass the limit of {MAX_COST_USD} USD'
        if self.ledger is not None and self.ledger.escalate:
            return f'test_value_fixed_twice: {self.ledger.escalate}'
        return ''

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
        """A fresh production chain without the model review. The approved scope of the build's own behavioural check is
        handed to it; the whole-site pictures (OMNI_REVIEW_FULL_PAGE) are the reviewers', not taken here."""
        from .behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
        from .visual_qa import VisualQAExecutor
        chain = self.chain_factory()
        scope = self.core._acceptance_scope()
        behaviour = find_in_chain(chain, BehaviorAcceptanceExecutor)
        if scope is not None and behaviour is not None:
            behaviour.scope = scope
        visual = find_in_chain(chain, VisualQAExecutor)
        visual.full_page_review = False
        return chain, visual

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
        row = {'tool': 'run', 'by': by, 'step': self.step, 'version': key[:12], 'cost_usd': '0',
               'cost_basis': 'the sandbox has no provider cost'}
        self.tools.append(row)
        began = self._clock()
        try:
            chain, visual = self._chain()
            report = chain.execute(repository=repo, spec=self.spec)
            failures = Engine._observed_failures(SimpleNamespace(executor=chain), report)
        except BaseException as exc:
            row.update(status='ERROR', detail=f'{type(exc).__name__}: {exc}'[:300])
            raise
        finally:
            row['seconds'] = round(self._clock() - began, 1)
            self.control.progress()
        shots = {k: v for k, v in (visual.last_shots or {}).items() if v}
        row.update(status='PASS' if report.passed else 'FAIL',
                   failures=[{'acceptance_id': f.acceptance_id, 'message': f.message[:200]} for f in failures[:_SHOWN_FAILURES]],
                   failure_count=len(failures), screenshots={k: hashlib.sha256(v).hexdigest() for k, v in shots.items()})
        version = {'version': key, 'repository': repo, 'failures': failures, 'shots': shots, 'looked': False,
                   'layout': self._layout(visual.last_visual)}
        self.versions[key] = version
        if self.best is None or Engine.judge(failures, self.best['failures'])[1]:
            self.best = version
        return version

    @staticmethod
    def _layout(visual: dict | None) -> list[str]:
        """Every layout finding of visual QA, the ones that do not block included."""
        return [f"{name}: {f.get('kind')} {f.get('at', '')} {f.get('detail', '')}".strip()[:240]
                for name, entry in ((visual or {}).get('viewports') or {}).items() for f in entry.get('findings') or ()][:12]

    def told(self, version: dict) -> list[dict]:
        """A version's failures as the writer reads them, redacted like the repairer's (AutonomousProductEngine)."""
        redact = getattr(getattr(self.core, 'repository_transform', None), 'redact_text', None) or (lambda t: t)
        return [{'acceptance_id': f.acceptance_id, 'message': redact(f.message or '')[:800],
                 'evidence': _both_ends(redact(f.evidence or ''))} for f in version['failures'][:_SHOWN_FAILURES]]

    def run_for_the_writer(self, work: dict) -> dict:
        if self.runs >= MAX_RUNS:
            return {'error': f'no runs left ({MAX_RUNS} used): submit, the platform runs your last edits once more'}
        why = self.cannot_start()
        if why:
            return {'error': f'the run did not start ({why}); submit now'}
        try:
            version = self.run(work, 'writer')
        except Exception as exc:
            from .verification_verdict import reraise_control
            reraise_control(exc)
            _LOG.error('CODEGEN_TOOLS_RUN_FAILED %s: %s', type(exc).__name__, exc)
            return {'error': f'the sandbox could not run this version ({type(exc).__name__}); nothing was checked',
                    'runs_left': MAX_RUNS - self.runs}
        return {'passed': not version['failures'], 'failures': self.told(version), 'layout_findings': version['layout'],
                'screenshots': sorted(version['shots']), 'is_best_so_far': version is self.best,
                'runs_left': MAX_RUNS - self.runs}

    # ------------------------------------------------------------------ look
    def look(self, work: dict, question: str) -> dict:
        from .autonomous_core import AutonomousProductEngine as Engine
        from .site_content.crew_review import WithImages, norm, product_text
        from .verification_verdict import reraise_control
        if self.looks >= MAX_LOOKS:
            return {'error': f'no looks left ({MAX_LOOKS} used)'}
        version = self.versions.get(Engine._fingerprint(self.product(work)))
        if version is None:
            return {'error': 'this version was not run yet: "run" takes its screenshots, then "look"'}
        if not version['shots']:
            return {'error': 'the last run took no screenshots (the product did not reach the browser): fix its failures first'}
        if version['looked']:
            return {'error': 'these screenshots were already looked at: edit and run first'}
        why = self.cannot_start()
        if why:
            return {'error': f'the look did not start ({why}); submit now'}
        self.looks += 1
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
            _LOG.error('CODEGEN_TOOLS_LOOK_FAILED %s: %s', type(exc).__name__, exc)
            return {'error': 'nobody could read the screenshots this time; do not assume anything about them',
                    'looks_left': MAX_LOOKS - self.looks}
        finally:
            made = self.calls[before:]
            row.update(cost_usd=str(sum((Decimal(c['cost_usd']) for c in made), Decimal('0'))),
                       seconds=round(sum(c['seconds'] for c in made), 1))
        row.update(status='OK', findings=result['findings'])
        return {**result, 'looks_left': MAX_LOOKS - self.looks}

    # ------------------------------------------------------------------ the stage
    def refine(self, spec, initial):
        """The patch to deliver: `initial` itself, or every file of the best version that was run."""
        self.spec = spec
        work = self.open(initial)
        first = self.run(work, 'platform')
        writer = ToolWriter(self)
        self.report['_writer'] = writer
        notes = self.told(first) + [{
            'acceptance_id': 'FIRST_RUN', 'evidence': '; '.join(first['layout']),
            'message': ('Your first version was run: ' + (f'{len(first["failures"])} failure(s), listed here.' if first['failures']
                                                           else 'every check of the run passed. Look at its screenshots.')
                        + (' Layout findings are in the evidence.' if first['layout'] else ''))}]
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
        why = self.no_time() or (self.ledger.escalate and f'test_value_fixed_twice: {self.ledger.escalate}')
        if not why:
            try:
                self.run(work, 'final')
                return
            except Exception as exc:
                reraise_control(exc)
                why = f'the final run failed: {type(exc).__name__}: {exc}'[:300]
        self.report['dropped_edits'] = {'files': sorted(p for p in work if work[p] != self.shown.get(p)), 'why': why}
        _LOG.error('CODEGEN_TOOLS_EDITS_DROPPED %s', why)

    def evidence(self) -> dict:
        """Every step with its action and cost, every tool call, and the totals."""
        writer = self.report.pop('_writer', None)
        said = {t['step']: t for t in (writer.trace if writer else ()) if 'step' in t}
        steps = [{'step': i, 'action': (said.get(i) or {}).get('action'),
                  **{k: said[i][k] for k in ('note', 'rejected', 'error') if i in said and k in said[i]}, **call}
                 for i, call in enumerate(c for c in self.calls if c['role'] == 'step')]
        if 'stop' not in self.report and writer is not None:
            submitted = any(s['action'] == 'submit' and 'note' in s for s in steps)
            failed = next((s['error'] for s in steps if 'error' in s), None)
            self.report['stop'] = 'submitted' if submitted else (f'model: {failed}' if failed else
                                                                 f'steps: {MAX_STEPS} used without a submit')
            if not submitted:
                _LOG.warning('CODEGEN_TOOLS_STOPPED %s; the best version that was run is kept', self.report['stop'])
        return {'steps': steps, 'tools': self.tools, 'runs': self.runs, 'looks': self.looks, 'put_back': self.refused[-20:],
                'test_edits': self.ledger.evidence() if self.ledger is not None else None,
                'model_cost_usd': str(self.spent()), 'seconds': round(self._clock() - self.started, 1),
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
        report = self._session['report']
        session = Session(**self._session)
        why = session.no_time() or session.no_build_budget()
        if why:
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


def _not_run(report: dict, why: str) -> None:
    report.update(status='NOT_RUN', reason=why)
    _LOG.warning('CODEGEN_TOOLS_NOT_RUN %s', why)


def _why_not(core, gateway, request: Mapping, plan_governed: bool) -> str:
    """Why this build does not get the tools, or ''."""
    from .site_content import on_route
    from .stage_routing import quote_nightly_selftest
    if on_route(core):
        return 'the section library: its writer answers with a content document, not code'
    if 'game_state' in vars(core):
        return 'a game: its writer answers with one game file that the platform assembles (a later route)'
    if plan_governed:
        return "a plan-governed build: a vision call before its review stage is outside the approved plan"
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


def install(engine, *, request, gateway, control, prompt: str, plan_governed: bool = False, chain_factory=_production_chain,
            clock=time.monotonic) -> bool:
    """Wrap the engine's generator when OMNI_CODEGEN_TOOLS is on for this account. Off: nothing is touched and nothing is
    recorded. On, for a build that cannot have the tools: NOT_RUN with the reason, in the log and the evidence."""
    from .pricing import codegen_tools
    request = request or {}
    if not codegen_tools(request.get('user_id')):
        return False
    core = getattr(engine, 'core', engine)
    report = {'flag': 'owner', 'status': 'NOT_STARTED', 'limits': {
        'steps': MAX_STEPS, 'runs': MAX_RUNS, 'final_run': 1, 'looks': MAX_LOOKS, 'loop_seconds': LOOP_SECONDS,
        'build_seconds_kept': MIN_SECONDS_LEFT, 'cost_usd': str(MAX_COST_USD)}}
    core.codegen_tools = report
    why = _why_not(core, gateway, request, plan_governed)
    if why:
        _not_run(report, why)
        return False
    core.generator = ToolUsingGenerator(core.generator, core=core, gateway=gateway, control=control, prompt=prompt,
                                        report=report, chain_factory=chain_factory, clock=clock)
    return True


def evidence_of(engine) -> dict:
    """{'codegen_tools': ...} for the build's evidence, on success and on every failure exit; {} when the flag is off."""
    report = getattr(getattr(engine, 'core', engine), '__dict__', {}).get('codegen_tools')
    return {'codegen_tools': {k: v for k, v in report.items() if not k.startswith('_')}} if report else {}
