"""Agentic repair v1 (CEO order 2026-11-09, priority (b)): the repair model works INSIDE the repository.

The classic RepairAgent gets one prompt (a summary of the repository plus the failures) and must answer with full
files in one shot. Founder builds on 2026-11-08/09 showed what that costs: a 51K-char file it could not see, a fix
that broke indentation, rounds that changed nothing. Here the model works the way an engineer does -- in steps, on
a private working copy, with tools:

  read    {"action": "read",   "paths": ["api.py", ...]}             -> full text of those files
  search  {"action": "search", "pattern": "<regex>"}                 -> matching lines (path:line: text)
  edit    {"action": "edit",   "edits": [{"path", "old", "new"}],
                               "files": [{"path", "content"}]}       -> applied to the working copy, then CHECKED:
                                                                        syntax, imports, routes, static files and
                                                                        the project manifest (consistency scan)
  submit  {"action": "submit", "files": [...optional last edits...]} -> ends the round; every changed file is the patch

Bounded: at most `max_steps` model calls per round (default 6, OMNI_AGENTIC_REPAIR_STEPS, never above 10), tool
output capped, the build's model budget and hard cap unchanged (every step is an ordinary routed call). If the
working copy cannot be built (no repository given) or the agent fails before changing anything, the classic
RepairAgent answers instead, so turning this on can never make a round worse than before.

The tests run in the remote sandbox between rounds exactly as before; v1 checks edits with the in-process
consistency scan only (milliseconds, no sandbox cost). Running the sandbox inside the loop is v2.
"""
from __future__ import annotations

import json
import os
import re

from .build_control import BuildCancelled, BuildDeadline
from .model_gateway import ModelJSONRejected
from .repository_patch import parse_patch
from .skills_runtime import REQUEST_FIDELITY_GUIDANCE

_MAX_READ_CHARS = 60_000
_MAX_SEARCH_LINES = 80
_HISTORY_CHARS = 120_000
# wf_309a64e1-002 (2026-11-17): a whole app.py (~9.4-9.8K output tokens, estimate) was cut at 8,188 tokens 14 of 14
# times on the 8,192-token routes. An existing file larger than this is changed with edit blocks, never rewritten
# whole; 12,000 characters stays far below an 8K-token answer (production cuts came at ~24K characters).
WHOLE_FILE_MAX_CHARS = 12_000

_SYSTEM = (
    'You are the senior engineer repairing a generated product inside its repository. You work in steps; each '
    'answer is ONE JSON object choosing ONE action:\n'
    '{"action": "read", "paths": ["<file>", ...]}  -- read whole files (you see only their names and sizes until '
    'you read them)\n'
    '{"action": "search", "pattern": "<python regex>"}  -- find where something is defined or used\n'
    '{"action": "edit", "edits": [{"path": "<file>", "old": "<exact text now in the file>", "new": "<its '
    'replacement>"}]}  -- change existing files with exact edit blocks: "old" is copied exactly (every space and '
    'newline) and occurs exactly once in the file -- include a few surrounding lines to make it unique; all edits of '
    'one answer apply together or not at all. A NEW file is sent whole: "files": [{"path": "<file>", "content": '
    '"<the whole file>"}]; an existing file over 12000 characters is never sent whole. The answer tells you whether '
    'the code still compiles, imports resolve, routes and static files exist\n'
    '{"action": "submit", "note": "<one line: the cause you fixed>"}  -- finish; every file you edited becomes the '
    'repair\n'
    'Answer with the JSON object only: never a function call, never text before or after it.\n'
    'Method: read the failures, read the code they point at, find the root cause, edit the file that owns it, '
    'check that the edit is clean, then submit. Keep every behaviour that already passes. Never weaken a test or an '
    'acceptance step to make it pass unless it contradicts the approved acceptance text. In a test file you may only '
    'change the expected value of an assert whose assumption is wrong; a test of the customer\'s phone, price, '
    'address or hours is never edited (the code shows them as given), and any other test change is reverted and '
    'counted. File content keeps every '
    'newline and indentation. Submit before you run out of steps (steps_left).'
    + REQUEST_FIDELITY_GUIDANCE
)


# The free design page only (worker_tasks._install_agentic_repair): a repair is not a redesign (the owner, 2027-01-01).
_PRESERVE = (
    '\nThis page is a free design and a repair must not flatten it. Change only what a finding needs: the element or CSS '
    'rule it names (the finding carries the selector and the measured value when the check has them, and "css_rules" '
    'the page\'s own rules for it). Never delete or simplify a section, a picture, a drawing, an animation, a transition '
    'or the type scale to make a check pass: fix the cause (low contrast: change the colour; overflow: fix the width). '
    'If a finding can only be met by removing something, name it in the submit note. A long file is read in parts: '
    'add "offset": <characters to skip> to a read.'
)
_LOOK_SYSTEM = (
    'You are shown screenshots (desktop, then mobile) of a web page that failed some checks and will now be repaired. '
    'Answer ONE JSON object {"keep": ["<what in this design the repair must not lose>", ...]}: at most 10 short points '
    'about layout, colour, type, pictures and motion that you see. Nothing else.'
)
_LOOK_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['keep'],
                'properties': {'keep': {'type': 'array', 'items': {'type': 'string'}}}}

_STR = {'type': 'string'}
_EDITS = {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': ['path', 'old', 'new'],
                                     'properties': {'path': _STR, 'old': _STR, 'new': _STR}}}
_FILES = {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': ['path', 'content'],
                                     'properties': {'path': _STR, 'content': _STR}}}


def _one(action: str, required: list[str], **props) -> dict:
    return {'type': 'object', 'additionalProperties': False, 'required': ['action', *required],
            'properties': {'action': {'type': 'string', 'enum': [action]}, **props}}


# The four actions of _SYSTEM as one JSON Schema. Repair JSON (production, 14 days to 2026-11-22): 99 of 310 Sonnet
# repair answers were rejected for prose before the JSON, and every rejection ended the agentic round (the loop broke and
# the classic repair answered instead). The native Anthropic API decodes the answer against this schema.
ACTION_SCHEMA = {'anyOf': [
    _one('read', ['paths'], paths={'type': 'array', 'items': _STR}),
    _one('search', ['pattern'], pattern=_STR),
    _one('edit', [], edits=_EDITS, files=_FILES),
    _one('submit', [], note=_STR, edits=_EDITS, files=_FILES),
]}

# ... and on the free page a read may start in the middle of a file
_OFFSET_SCHEMA = {'anyOf': [
    _one('read', ['paths'], paths={'type': 'array', 'items': _STR}, offset={'type': 'integer'}),
    *ACTION_SCHEMA['anyOf'][1:],
]}

# A rejected answer is told back to the model, which then answers again; two in a row end the round (bounded, loud).
MAX_CONSECUTIVE_REJECTED = 2


class AgenticRepairAgent:
    """Drop-in for RepairAgent.repair(spec=, repo_summary=, failures=)."""

    preserve_design = False      # a free design page: keep the design, read long files in parts
    screenshots = None           # OMNI_SITE_DESIGN_SAFE_REPAIR: (repository) -> pictures of exactly that version, or ()

    def __init__(self, gateway, *, fallback, max_steps: int | None = None):
        self.gateway = gateway
        self.fallback = fallback
        env = int(os.getenv('OMNI_AGENTIC_REPAIR_STEPS', '6') or 6)
        self.max_steps = max(2, min(10, max_steps if max_steps is not None else env))
        self.trace: list[dict] = []

    # -------------------------------------------------------------- seams of codegen_tools.ToolWriter (the code writer's
    # tools use THIS loop, law 9). The repairer keeps the defaults below, which change nothing in its round.
    def _step_kwargs(self) -> dict:
        """What a subclass sends with every step in place of the repairer's prompt, schema and output cap."""
        return {}

    def _stop_before_step(self, step: int, work: dict) -> bool:
        """True ends the loop before a step is paid for; the subclass has already recorded why."""
        return False

    def _extra_action(self, action: str, work: dict, data: dict) -> dict | None:
        """The result of an action the repairer does not have; None = the action is unknown."""
        return None

    # -------------------------------------------------------------- tools
    @staticmethod
    def _read(work: dict, paths, offset=None) -> dict:
        """`offset` None: the read as it always was. A number (the free page): from there, and a cut text says where
        to read on."""
        out, used = {}, 0
        start = max(0, offset) if type(offset) is int else 0
        for p in [str(x) for x in (paths or [])][:8]:
            text = work.get(p)
            if text is None:
                out[p] = '<no such file>'
                continue
            room = _MAX_READ_CHARS - used
            if room <= 0:
                out[p] = '<not shown: read limit for this step reached; read it in the next step>'
                continue
            whole, text = len(text), text[start:]
            more = (f'\n<... truncated at {start + room} of {whole} characters: read again with "offset": {start + room} '
                    '...>' if offset is not None else '\n<... truncated ...>')
            out[p] = text if len(text) <= room else text[:room] + more
            used += len(out[p])
        return {'files': out}

    @staticmethod
    def _search(work: dict, pattern) -> dict:
        try:
            rx = re.compile(str(pattern or ''))
        except re.error as exc:
            return {'error': f'invalid regex: {exc}'}
        hits = []
        for path in sorted(work):
            for n, line in enumerate(work[path].splitlines(), 1):
                if rx.search(line):
                    hits.append(f'{path}:{n}: {line.strip()[:200]}')
                    if len(hits) >= _MAX_SEARCH_LINES:
                        return {'matches': hits, 'truncated': True}
        return {'matches': hits}

    @staticmethod
    def _proposed(work: dict, data: dict) -> tuple[dict, list[dict]]:
        """The new text of every file this answer changes ('files' first, then 'edits' on top), or ({}, misses).
        Both _apply and the result the model reads use it, so they cannot disagree."""
        from .repair_edits import resolve_edits
        texts, misses = {}, []
        for f in data.get('files') or []:
            if not (isinstance(f, dict) and isinstance(f.get('path'), str) and isinstance(f.get('content'), str)):
                continue
            current = work.get(f['path'])
            if current is not None and len(current) > WHOLE_FILE_MAX_CHARS:
                misses.append({'path': f['path'], 'code': 'WHOLE_FILE_TOO_LARGE',
                               'message': f'{f["path"]} has {len(current)} characters: change it with "edits", '
                                          'not a whole new file'})
                continue
            texts[f['path']] = f['content']
        edited, edit_misses = resolve_edits({**work, **texts}, data.get('edits'))
        misses += edit_misses
        if misses:
            return {}, misses
        return {**texts, **edited}, []

    @classmethod
    def _apply(cls, work: dict, data) -> dict:
        texts, misses = cls._proposed(work, data if isinstance(data, dict) else {})
        if misses:
            return {'applied': [], 'edit_misses': misses}          # nothing applied: all or nothing
        work.update(texts)
        return {'applied': sorted(texts)}

    @staticmethod
    def _check(work: dict) -> dict:
        from .consistency_gate import scan
        report = scan(work)
        return {'clean': not report.blocking,
                'problems': [f'{f.check}: {f.where()} {f.message} (fix: {f.fix})' for f in report.blocking[:12]]}

    def _look(self, base: dict, failures: list[dict]) -> list[dict]:
        """Once a build, one call with the screenshots of exactly this version: what the repair must keep, as one more
        entry the repairer is told. No screenshots or no answer: none, and the trace says so."""
        if self.screenshots is None:
            return []
        images = self.screenshots(base)
        if not images:
            self.trace.append({'look': 'no screenshot of this version'})
            return []
        seen_by, self.screenshots = self.screenshots, None
        try:
            data = self.gateway.complete_json(system=_LOOK_SYSTEM, user=json.dumps({'failures': failures[:20]},
                                              ensure_ascii=False), max_tokens=2000, images=tuple(images),
                                              schema=_LOOK_SCHEMA)
            keep = [str(x)[:200] for x in data['keep'][:10]]
        except (BuildCancelled, BuildDeadline):
            self.screenshots = seen_by
            raise
        except Exception as exc:
            self.trace.append({'look': 'failed', 'error': f'{type(exc).__name__}: {exc}'[:200]})
            return []
        self.trace.append({'look': 'seen', 'pictures': len(images), 'keep': len(keep)})
        return [{'acceptance_id': 'KEEP_DESIGN', 'message': 'Keep, as seen in the screenshots: ' + '; '.join(keep),
                 'evidence': ''}] if keep else []

    # -------------------------------------------------------------- loop
    def repair(self, *, spec, repo_summary: dict, failures: list[dict]):
        base = repo_summary.get('_repository') if isinstance(repo_summary, dict) else None
        if not isinstance(base, dict) or not base:
            return self.fallback.repair(spec=spec, repo_summary=repo_summary, failures=failures)
        if self.preserve_design:
            from .site_content.design_loss import rules_for
            failures = [{**f, 'css_rules': rules} if (rules := rules_for(base, f.get('message', ''))) else f
                        for f in failures]
            failures += self._look(base, failures)
        work = dict(base)
        history: list[dict] = []
        submitted = False
        rejected_in_a_row = 0
        for step in range(self.max_steps):
            if self._stop_before_step(step, work):
                break
            payload = {
                'spec': spec.to_dict() if hasattr(spec, 'to_dict') else {},
                'failures': failures[:20],
                'repository': [{'path': p, 'chars': len(t)} for p, t in sorted(work.items())],
                'candidate_files': repo_summary.get('candidate_files') or [],
                'edited': sorted(p for p in work if work[p] != base.get(p)),
                'steps_left': self.max_steps - step,
                'history': _trim(history),
            }
            try:
                user, cache_breaks = step_prompt(payload)
                kwargs = dict(system=_SYSTEM, user=user, max_tokens=32000,
                              schema=ACTION_SCHEMA)
                if self.preserve_design:
                    kwargs.update(system=_SYSTEM + _PRESERVE, schema=_OFFSET_SCHEMA)
                kwargs.update(self._step_kwargs())
                if getattr(self.gateway, 'accepts_cache_breaks', False):
                    kwargs['cache_breaks'] = cache_breaks
                if getattr(self.gateway, 'accepts_task_tag', False):
                    from .autonomous_agents import _code_shape_guard
                    kwargs['validate'] = lambda d: _code_shape_guard({'files': d.get('files')} if isinstance(d, dict) else {})
                data = self.gateway.complete_json(**kwargs)
            except (BuildCancelled, BuildDeadline):
                raise                       # the owner's stop and the build's time limit are never swallowed
            except ModelJSONRejected as exc:
                # Not the end of the round: the model is told why its answer was refused and answers again.
                rejected_in_a_row += 1
                why = str((getattr(exc, 'diagnostic', None) or {}).get('reason') or exc)[:200]
                self.trace.append({'step': step, 'rejected': why})
                if rejected_in_a_row >= MAX_CONSECUTIVE_REJECTED:
                    self.trace.append({'step': step, 'error': f'{rejected_in_a_row} answers in a row were not one JSON '
                                                              'action; the round stops here'})
                    break
                history.append({'step': step, 'request': None,
                                'result': {'error': f'your last answer was refused ({why}). Answer with ONE JSON '
                                                    'object choosing one action, and nothing before or after it.'}})
                continue
            except Exception as exc:
                self.trace.append({'step': step, 'error': f'{type(exc).__name__}: {exc}'[:200]})
                break
            rejected_in_a_row = 0
            action = str((data or {}).get('action', '')).lower() if isinstance(data, dict) else ''
            if action == 'read':
                result = self._read(work, data.get('paths'),
                                    (data.get('offset') or 0) if self.preserve_design else None)
            elif action == 'search':
                result = self._search(work, data.get('pattern'))
            elif action == 'edit':
                result = {**self._apply(work, data), **self._check(work)}
            elif action == 'submit':
                result = self._apply(work, data)
                if not result.get('edit_misses'):
                    self.trace.append({'step': step, 'action': 'submit', 'note': str(data.get('note', ''))[:300]})
                    submitted = True
                    break
                # the last edits did not apply: the model reads why and may fix them (still bounded by max_steps)
            elif (extra := self._extra_action(action, work, data)) is not None:
                result = extra
            else:
                result = {'error': 'unknown action; use read, search, edit or submit'}
            self.trace.append({'step': step, 'action': action or '?'})
            history.append({'step': step, 'request': _short(data), 'result': result})
        changed = [{'path': p, 'content': work[p]} for p in sorted(work) if work[p] != base.get(p)]
        if not changed and submitted:
            # The repairer submitted and changed nothing (production: "no change needed ... the failures stem from the
            # check's heuristics"). Recorded by name with its own stated reason, so a no-progress round can be read
            # from the evidence; the classic repair still answers the round, as before.
            self.trace.append({'result': 'no_change', 'reason': str(data.get('note', '') if isinstance(data, dict)
                                                                   else '')[:600], 'then': 'fallback'})
        if not changed:
            # Nothing usable from the agent: the classic one-shot repair answers this round.
            if self.preserve_design:
                failures = failures + [{'acceptance_id': 'KEEP_DESIGN', 'message': _PRESERVE.strip(), 'evidence': ''}]
            return self.fallback.repair(spec=spec, repo_summary=repo_summary, failures=failures)
        self.trace.append({'result': 'submitted' if submitted else 'steps_exhausted', 'files': [c['path'] for c in changed]})
        return parse_patch({'files': changed})


# What a step's prompt says, in the order it is written: what stays the same for the whole build, then for the whole
# round, then the steps so far (each step only adds one), and last what changes at every step.
_STABLE_FOR_THE_BUILD = ('spec',)
_STABLE_FOR_THE_ROUND = ('failures', 'candidate_files')
_CHANGES_EVERY_STEP = ('repository', 'edited', 'steps_left')


def step_prompt(payload: dict) -> tuple[str, tuple[int, ...]]:
    """(user text, cache breaks) of one repair step. The text is ONE JSON object with exactly the keys and values of
    `payload`; only the order of the keys is chosen, so that each step's prompt starts with the previous step's
    (production, 14 days to 2026-12-01: the old order put `repository` and `steps_left` before `history`, so two steps
    of a round shared only the spec and the failures, and a provider that caches a repeated start of a prompt --
    Gemini and OpenAI by themselves, Anthropic at the breaks -- could reuse no step). The breaks are the offsets where
    the build's part, the round's part and every earlier step end (model_gateway.cache_blocks)."""
    dumps = lambda value: json.dumps(value, ensure_ascii=False)       # noqa: E731
    known = set(_STABLE_FOR_THE_BUILD + _STABLE_FOR_THE_ROUND + _CHANGES_EVERY_STEP) | {'history'}
    if set(payload) != known:
        raise ValueError(f'a repair step prompt has exactly the keys {sorted(known)}, not {sorted(payload)}')
    pair = lambda key: dumps(key) + ': ' + dumps(payload[key])       # noqa: E731
    parts = ['{' + ', '.join(pair(k) for k in _STABLE_FOR_THE_BUILD),
             ''.join(', ' + pair(k) for k in _STABLE_FOR_THE_ROUND) + ', "history": [']
    parts += [(', ' if i else '') + dumps(item) for i, item in enumerate(payload['history'])]
    tail = ']' + ''.join(', ' + pair(k) for k in _CHANGES_EVERY_STEP) + '}'
    breaks, at = [], 0
    for part in parts:
        at += len(part)
        breaks.append(at)
    return ''.join(parts) + tail, tuple(breaks)


def _short(data: dict) -> dict:
    out = {k: v for k, v in data.items() if k not in ('files', 'edits')}
    if isinstance(data.get('files'), list):
        out['files'] = [str(f.get('path')) for f in data['files'] if isinstance(f, dict)]
    if isinstance(data.get('edits'), list):
        out['edits'] = [str(e.get('path')) for e in data['edits'] if isinstance(e, dict)]
    return out


def _trim(history: list[dict]) -> list[dict]:
    """Newest steps whole, oldest dropped first, so the prompt stays bounded."""
    out, used = [], 0
    for item in reversed(history):
        size = len(json.dumps(item, ensure_ascii=False))
        if used + size > _HISTORY_CHARS and out:
            break
        out.append(item)
        used += size
    return list(reversed(out))
