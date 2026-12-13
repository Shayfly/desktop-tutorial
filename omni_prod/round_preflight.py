"""Pre-flight before a verification round (founder decision 2026-10-19).

Three rehearsals in a row spent repair round 1 on a syntax error in a generated test file, and two spent a round on a
behaviour plan that did not cover every acceptance id. Both are visible by reading the files, without running anything.
Pre-flight finds them BEFORE the chain runs and asks the repairer for a narrow fix that may touch only the affected
files. That fix is not a repair round: the round counter does not move. If the cheap fix does not resolve it, the
repository goes to the chain unchanged-for-that-issue and the chain reports the failure as before (a real round): pre-flight
never hides a failure, it only tries to remove it first.

Every pre-flight action is a taxonomy record (layer 'preflight', failure_type 'preflight_syntax' |
'preflight_plan_coverage', was_repaired), so the budget it gives back is measurable.
"""
from __future__ import annotations

import json
import sys

PLAN_PATH = '.omni/project.json'
MAX_FIXES_PER_ISSUE = 1          # one narrow repairer call per issue per round; then the real round decides


MAX_SOURCE_LINE = 200            # characters of the failing line that go into the message


def source_line(text: str, lineno) -> str:
    """' -> `<the line as written>`' for a syntax message, or '' when there is no such line.

    Rehearsal 44042316516 (2026-11-17, the butcher): "tests/test_site.py:96 ... closing parenthesis ']' does not match
    opening parenthesis '('" came back word for word after one pre-flight fix and one repair round, the build stopped
    as no_progress_same_failure, and nothing in the evidence said what line 96 was. A message with only a line number
    makes the repairer find the line again in a file it is rewriting, and leaves a person reading the log with
    nothing. The line itself is the evidence."""
    lines = (text or '').splitlines()
    if not isinstance(lineno, int) or not 1 <= lineno <= len(lines):
        return ''
    line = lines[lineno - 1].strip()
    if not line:
        return ''
    return ' -> `' + (line if len(line) <= MAX_SOURCE_LINE else line[:MAX_SOURCE_LINE] + '...') + '`'


def syntax_errors(repository: dict[str, str]) -> list[dict]:
    """Python files that do not compile and JSON files that do not parse (file, line, message)."""
    out = []
    for path in sorted(repository):
        text = repository[path]
        if not isinstance(text, str):
            continue
        if path.endswith('.py'):
            try:
                compile(text, path, 'exec', dont_inherit=True)
            except SyntaxError as exc:
                out.append({'file': path, 'line': exc.lineno or 0,
                            'message': f'Python syntax error: {exc.msg}' + source_line(text, exc.lineno)})
            except ValueError as exc:                       # e.g. a NUL byte
                out.append({'file': path, 'line': 0, 'message': f'Python source error: {exc}'})
        elif path.endswith('.json'):
            try:
                json.loads(text)
            except ValueError as exc:
                out.append({'file': path, 'line': getattr(exc, 'lineno', 0), 'message': f'JSON error: {exc}'[:200]})
    return out


def plan_coverage_gaps(repository: dict[str, str], spec, scope=None) -> dict | None:
    """What the behaviour plan in .omni/project.json fails to cover, read statically (None = nothing to fix here).

    Only gaps that are a property of the PLAN: an acceptance id no step exercises, a required kind no step has, or a
    plan block that does not parse. Whether the app then passes those steps is the chain's job."""
    from .preview_runtime import NotPreviewable, parse_web_saas_acceptance_plan
    wanted = [a.id for a in getattr(spec, 'acceptance', ()) or ()]
    if PLAN_PATH not in repository or not wanted:
        return None
    try:
        plan = parse_web_saas_acceptance_plan(repository)
    except NotPreviewable as exc:
        return {'invalid': str(exc)[:300], 'missing_acceptance_ids': wanted, 'missing_kinds': []}
    except ValueError:
        return None                                         # the manifest itself is broken: syntax pre-flight's job
    if plan is None:
        return None                                         # no plan at all: the behaviour check explains what to add
    steps = [s for p in plan.personas for s in (p.get('steps') or []) if isinstance(s, dict)]
    covered = {a for s in steps for a in (s.get('acceptance_ids') or [])}
    from .web_saas_acceptance import expects_missing
    kinds = {s.get('kind') for s in steps if not expects_missing(s)}      # a step that expects 404 covers no kind
    missing_ids = [a for a in wanted if a not in covered]
    required = tuple(plan.required_kinds)
    if scope:
        # The runner's own minimum (WebSaaSAcceptanceRunner.__init__): the contract's floor plus what the plan lists, less
        # what the contract waives. bld_85c75f5d (2026-12-13): data_update was in that floor, no step had it, and the gap
        # showed only after the sandbox tests passed, as a paid repair round.
        from .web_saas_acceptance import acceptance_scope
        floor, waived = acceptance_scope(scope)
        required = tuple(k for k in dict.fromkeys((*floor, *required)) if k not in waived)
    missing_kinds = [k for k in required if k not in kinds]
    # The runner's OWN per-step validation (web_saas_acceptance._validate_plan), with the same acceptance ids the
    # behaviour check passes it (spec.acceptance). Paid run 39377332673: round 0 was rejected with "step S5 must
    # reference contract acceptance_ids" -- every id was covered by OTHER steps, so the coverage check above passed
    # and a defect visible by reading the file cost a full repair round, with no behaviour step run at all.
    from .web_saas_acceptance import _validate_plan
    invalid = _validate_plan(plan.personas, set(wanted))
    if not invalid and not missing_ids and not missing_kinds:
        return None
    return {'invalid': invalid, 'missing_acceptance_ids': missing_ids, 'missing_kinds': missing_kinds}


def syntax_failure(errors: list[dict]) -> dict:
    where = '; '.join(f"{e['file']}:{e['line']} {e['message']}" for e in errors[:6])
    return {'acceptance_id': 'CONSISTENCY', 'message': f'consistency (syntax): {where}',
            'evidence': 'Pre-flight (before any check runs): fix ONLY the syntax of the files named here so they '
                        'compile / parse. Do not change anything else.'}


def plan_failure(gaps: dict) -> dict:
    parts = []
    if gaps.get('invalid'):
        parts.append(f"the plan is invalid: {gaps['invalid']}")
    if gaps.get('missing_acceptance_ids'):
        parts.append('no step covers acceptance ids ' + ', '.join(gaps['missing_acceptance_ids']))
    if gaps.get('missing_kinds'):
        parts.append('no step of required kinds ' + ', '.join(gaps['missing_kinds']))
    return {'acceptance_id': 'BEHAVIOR', 'message': 'behavioural acceptance plan incomplete: ' + '; '.join(parts),
            'evidence': f'Pre-flight: fix ONLY the plan in {PLAN_PATH} (web_saas_acceptance.personas[].steps) so every '
                        'acceptance id and every required kind has at least one step that exercises it over HTTP. '
                        'Do not change the application.'}


def marker_tests(repository: dict[str, str]) -> list[dict]:
    """Generated tests that expect a 148ai-asset:// address in the page (asset_markers.marker_expecting_tests): the
    platform replaces every address with the image's path before any test runs, so they can never pass."""
    from .asset_markers import marker_expecting_tests
    return marker_expecting_tests(repository)


def marker_fix_refusal(before: dict[str, str], after: dict[str, str], found: list[dict]) -> str:
    """'' when the narrow patch only replaced the address on the flagged statements, else why it is refused (the existing
    guard's own rule, test_edit_guard.judge_marker_fix: a pre-flight fix is not a way round it)."""
    from .test_edit_guard import judge_marker_fix
    for path in sorted({e['file'] for e in found}):
        new = after.get(path)
        if not isinstance(new, str):
            return f'{path}: the test file was deleted'
        verdict = judge_marker_fix(before.get(path, ''), new, [e for e in found if e['file'] == path])
        if not verdict.allowed:
            return f'{path}: {verdict.reason}'
    return ''


def marker_test_failure(found: list[dict]) -> dict:
    from .asset_markers import MARKER_FORM
    where = '; '.join(f"{e['file']}:{e['line']} `{e['text']}`" for e in found[:4])
    return {'acceptance_id': 'CONSISTENCY',
            'message': 'consistency (test of the platform placeholder): a generated test expects a 148ai-asset:// address '
                       f'in the page: {where}. The platform replaces every such address with the image file path before '
                       'any test runs, so this test can never pass.',
            'evidence': 'Pre-flight (before any check runs): in the test files named here, match the path the page really '
                        f'has, {MARKER_FORM}, instead of the 148ai-asset:// address, in the lines named. Change nothing else: no assert, no number, no line.'}


# bld_c64120ec (2026-11-30, round 1): the generated `site.py` was shadowed by the standard library's own `site`, so
# `from site import render_page` in app.py failed before any test could say anything useful. Visible by reading the names.
_STDLIB = frozenset(sys.stdlib_module_names)
_PRODUCT_DIRS = ('', 'tests/')


def stdlib_shadows(repository: dict[str, str]) -> list[dict]:
    """Product modules (`name.py` or `name/__init__.py` at the root or in tests/) named like a standard-library module."""
    out = []
    # with tests/__init__.py pytest imports tests/x.py as tests.x (it puts the ROOT on sys.path, not tests/), so a
    # tests/ module named like a standard module shadows nothing; without it, tests/ itself is put first on sys.path
    dirs = ('',) if 'tests/__init__.py' in repository else _PRODUCT_DIRS
    for path in sorted(repository):
        for prefix in dirs:
            if not path.startswith(prefix) or (prefix == '' and path.startswith('tests/')):
                continue
            rest = path[len(prefix):]
            if rest.endswith('/__init__.py') and rest.count('/') == 1:
                name = rest.split('/', 1)[0]
            elif rest.endswith('.py') and '/' not in rest:
                name = rest[:-3]
            else:
                continue
            if name in _STDLIB and not name.startswith('test'):
                out.append({'file': path, 'module': name})
    return out


class ShadowFixScope:
    """Which files the narrow fix may touch: any product .py file outside tests/ whose own name is not a standard
    module (the renamed module is a new path, and its importers change)."""

    def __init__(self, found):
        self._files = {e['file'] for e in found}

    def __contains__(self, path) -> bool:
        path = str(path)
        if path in self._files:
            return True
        stem = path.rsplit('/', 1)[-1][:-3]
        return path.endswith('.py') and not path.startswith('tests/') and stem not in _STDLIB


def shadow_failure(found: list[dict]) -> dict:
    names = ', '.join(f"{e['file']} (the standard module `{e['module']}`)" for e in found[:4])
    return {'acceptance_id': 'CONSISTENCY',
            'message': f'consistency (name clash): a file of the product has the name of a Python standard module: {names}. '
                       'Every import of that name loads the wrong module, so the product cannot start.',
            'evidence': 'Pre-flight (before any check runs): rename that file to a name that is not a standard module '
                        '(for example site.py -> site_page.py), change every import of it, and delete the old file. '
                        'Do not change anything else.'}
