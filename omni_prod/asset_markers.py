"""No raw 148ai-asset:// address reaches the browser (production 2026-11-16, "148 דלתות", bld_426addd3).

A `148ai-asset://` address is a placeholder the platform writes into the build prompt: the uploaded logo
(`148ai-asset://logo`), the customer's own photos (`148ai-asset://upload/N`) and the generated images
(`148ai-asset://image/N`). After generation and after every repair, the engine's repository transform replaces each
placeholder it was given with the verified bytes (a data URI), before the sandbox runs (autonomous_core.build).

In production the transform for the customer's photo was never installed (the binding line was not read from the
contract prompt), so the page carried src="148ai-asset://upload/1": the browser does not know the scheme, and the hero
was a broken image. Two repair rounds made it worse -- one tried to swap the address for an http URL ("Unexpected
identifier 'http'"), one left the image invisible -- and both were discarded.

This gate reads the repository exactly as the sandbox receives it. Any placeholder still there was given no bytes:
- one the approved request placed is stopped earlier and louder (uploaded_assets.install_main_image raises
  UPLOAD_MARKER_UNBOUND before generation), so a repair is never asked to fix the platform;
- one the model invented (an image number the prompt never gave) fails the round with the file, the address and the
  rule, and the repair removes it.
A page with a real URL or a data URI passes.

A test file of the generated app is not read: the browser never loads it (production 2026-11-25, the owner's
"148 דלתות": bld_4de8e7e4 and bld_d3222f81 failed after 3 and 4 repair rounds because tests/test_site.py and
tests/test_app.py asserted that no 148ai-asset:// address is left, and the gate read the assertion as a broken image;
the customer was told a picture on the site was broken, and no picture was).
"""
from __future__ import annotations

import re

from .autonomous_core import AcceptanceFailure, ExecutionReport

SCHEME = '148ai-asset://'
CODE = 'ASSET_MARKER_UNRESOLVED'
ACCEPTANCE_ID = 'asset-marker'
# what the browser loads: pages, scripts, styles, data files, a page served from app.py
SERVED = ('.html', '.htm', '.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.vue', '.svelte', '.py', '.css', '.json',
          '.svg', '.webmanifest')
_MARKER = re.compile(r'148ai-asset://[A-Za-z0-9_./-]*')
MAX_LISTED = 10
# the generated app's own tests: a directory the browser is never served from, or a test file's name
_TEST_DIRS = ('tests', 'test', '__tests__', 'spec')
_TEST_NAME = re.compile(r'^(?:test_.*\.py|.*_test\.py|conftest\.py|.*\.(?:test|spec)\.[cm]?[jt]sx?)$', re.I)


def _code(path: str, source: str) -> str:
    """The source without comments; when a file cannot be read that way, the whole file (never a silent pass)."""
    from .generated_images import _strip_comments
    stripped = _strip_comments(path, source)
    return stripped if stripped or not source.strip() else source


def is_test_file(path: str) -> bool:
    """A file of the generated app's own tests: under a tests/ (test/, __tests__/, spec/) directory or named like one
    (test_x.py, x_test.py, conftest.py, x.test.js, x.spec.ts). The browser never loads it."""
    parts = path.replace('\\', '/').split('/')
    return any(p.lower() in _TEST_DIRS for p in parts[:-1]) or bool(_TEST_NAME.match(parts[-1]))


def unresolved(repository: dict) -> list[tuple[str, str]]:
    """(path, address) of every 148ai-asset:// address left in a file the browser loads, in path order."""
    found: list[tuple[str, str]] = []
    for path in sorted(repository or {}):
        source = repository[path]
        if is_test_file(path):
            continue
        if not isinstance(source, str) or not path.lower().endswith(SERVED) or SCHEME not in source:
            continue
        for address in dict.fromkeys(_MARKER.findall(_code(path, source))):
            found.append((path, address))
    return found


# bld_85c75f5d (2026-12-13, the owner's brief): the generated test A24 counted `<img src="148ai-asset://image/N">` in the
# page. The platform replaces every such address with the image's path (repository_assets.CarriedImage.place) BEFORE the
# tests run, so a test that expects the address can never pass, and the repair that fixed it (the real path) was refused
# by the test-edit guard twice. The guard stays; the test is rejected in round 0, with the form that is true.
# A python test is read as a syntax tree: a test that asserts the address is GONE is correct, and only an assertion that
# is provably such a statement is left alone; everything else that expects the address is listed.
MARKER_FORM = 'assets/148ai-image-<N>.<webp|jpg|png> (the same path the page uses)'
_EMPTY_CALLS = frozenset({'set', 'list', 'tuple', 'dict', 'frozenset'})
_SEARCH_ATTRS = frozenset({'update', 'append', 'add', 'extend'})
_ABSENT_ASSERTS = frozenset({'assertNotIn', 'assertNotRegex', 'assertNotRegexpMatches', 'assertFalse', 'assertIsNone'})
_EQUAL_ASSERTS = frozenset({'assertEqual', 'assertListEqual', 'assertSequenceEqual', 'assertCountEqual', 'assertSetEqual',
                            'assertTupleEqual', 'assertEquals', 'assertIs'})
_JS_ABSENT = re.compile(r'\.not\.|\bnot\b|toEqual\(\s*(?:\[\s*\]|0|null|undefined)\s*\)|toStrictEqual\(\s*(?:\[\s*\]|0|null)\s*\)|'
                        r'toHaveLength\(\s*0\s*\)|toBe\(\s*(?:0|null|undefined|false)\s*\)|toBeNull|toBeFalsy|toBeUndefined|'
                        r'===?\s*(?:0|null|undefined|\[\s*\])\b|\.length\s*<\s*1\b|!==?\s*-?1\b|toBe\(\s*-1\s*\)')
_JS_PRESENCE = re.compile(r'\bexpect\(|\bassert\w*\(')


def _marker_constant(node) -> bool:
    import ast
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and SCHEME in node.value


def _walk_expr(node):
    """Every node under `node` except an assert's message and a `msg=` argument (a sentence is not an expectation)."""
    import ast
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        for field, value in ast.iter_fields(n):
            if isinstance(n, ast.Assert) and field == 'msg':
                continue
            for child in (value if isinstance(value, list) else [value]):
                if isinstance(child, ast.keyword) and child.arg == 'msg':
                    continue
                if isinstance(child, ast.AST):
                    stack.append(child)


def _emptyish(node) -> bool:
    import ast
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        return node.operand.value == 1                   # -1: str.find found nothing
    if isinstance(node, ast.Constant):
        return node.value in (0, None, '', False, b'')
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _EMPTY_CALLS
            and not node.args and not node.keywords)


def _is_len(node) -> bool:
    import ast
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'len' and len(node.args) == 1


def _absent_pair(a, b, mentions) -> bool:
    """`a` compared with `b` for equality says "nothing of the address is there": one side is an empty value and the other
    side (or the length of it) is what searches for the address."""
    for x, y in ((a, b), (b, a)):
        if _emptyish(y) and (mentions(x) or (_is_len(x) and mentions(x.args[0]))):
            return True
    return False


def _absent_expr(e, mentions) -> bool:
    import ast
    if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
        return mentions(e.operand)
    if (isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == 'all' and len(e.args) == 1
            and isinstance(e.args[0], (ast.GeneratorExp, ast.ListComp))):
        return _absent_expr(e.args[0].elt, mentions)          # all('148ai-asset://' not in page for page in pages)
    if isinstance(e, ast.BoolOp):
        return all(_absent_expr(v, mentions) for v in e.values if mentions(v)) and any(mentions(v) for v in e.values)
    if isinstance(e, ast.Compare) and len(e.ops) == 1:
        op, left, right = e.ops[0], e.left, e.comparators[0]
        if isinstance(op, ast.NotIn):
            return mentions(left) or mentions(right)
        if isinstance(op, (ast.Eq, ast.Is)):
            return _absent_pair(left, right, mentions)
        counted = (left.args[0] if _is_len(left) else left)
        if isinstance(op, ast.Lt) and mentions(counted):
            return isinstance(right, ast.Constant) and right.value == 1
        if isinstance(op, ast.LtE) and mentions(counted):
            return isinstance(right, ast.Constant) and right.value == 0
    return False


def _absent_call(call, mentions) -> bool:
    import ast
    name = call.func.attr if isinstance(call.func, ast.Attribute) else ''
    if name in _ABSENT_ASSERTS:
        return any(mentions(a) for a in call.args)
    if name in _EQUAL_ASSERTS and len(call.args) >= 2:
        return _absent_pair(call.args[0], call.args[1], mentions)
    if name in ('assertLess',) and len(call.args) >= 2 and _is_len(call.args[0]):
        return mentions(call.args[0].args[0]) and isinstance(call.args[1], ast.Constant) and call.args[1].value == 1
    return False


def _python_findings(path: str, source: str) -> list[dict]:
    import ast
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []                                  # the syntax pre-flight owns this file
    out: list[dict] = []
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] + [tree]
    lines = source.splitlines()
    for scope in scopes:
        body = scope.body if scope is not tree else [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        simple = []
        for top in body:
            for n in ast.walk(top):
                if isinstance(n, ast.stmt) and not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                                                   ast.If, ast.For, ast.While, ast.With, ast.Try)):
                    simple.append(n)
                elif isinstance(n, ast.If):
                    simple.append(n)
        # an if is read by its test only; its body statements are listed on their own
        tracked: set[str] = set()
        marker_stmts = []
        for st in simple:
            test_only = [st.test] if isinstance(st, ast.If) else None
            nodes = [m for t in test_only for m in _walk_expr(t)] if test_only else list(_walk_expr(st))
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
                continue                            # a docstring or a bare string
            if any(_marker_constant(n) for n in nodes):
                marker_stmts.append(st)
        if not marker_stmts:
            continue
        for st in marker_stmts:
            if isinstance(st, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                tracked |= {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
            elif isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) and isinstance(st.value.func, ast.Attribute) \
                    and st.value.func.attr in _SEARCH_ATTRS and isinstance(st.value.func.value, ast.Name):
                tracked.add(st.value.func.value.id)

        def mentions(node, _tracked=tracked) -> bool:
            return any(_marker_constant(n) or (isinstance(n, ast.Name) and n.id in _tracked) for n in _walk_expr(node))

        def verdict(st):
            """'absent' | 'present' | None (not an assertion)."""
            if isinstance(st, ast.Assert):
                return 'absent' if _absent_expr(st.test, mentions) else 'present'
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) and isinstance(st.value.func, ast.Attribute) \
                    and st.value.func.attr.startswith('assert'):
                return 'absent' if _absent_call(st.value, mentions) else 'present'
            if isinstance(st, ast.If):
                fails = any(isinstance(n, ast.Raise) or (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                                                         and n.func.attr in ('fail', 'skip')) for b in st.body for n in ast.walk(b))
                return 'absent' if fails else None
            return None
        asserts = [(st, verdict(st)) for st in simple if mentions(st if not isinstance(st, ast.If) else st.test)]
        asserts = [(st, v) for st, v in asserts if v]
        present_elsewhere = any(v == 'present' and st not in marker_stmts for st, v in asserts)
        for st in marker_stmts:
            own = verdict(st)
            if own == 'absent':
                continue
            if own is None:
                reads_tracked = any(v == 'present' for st2, v in asserts if st2 is not st) and present_elsewhere
                if not reads_tracked:
                    continue                        # nothing asserts on it: it cannot fail a test
            out.append({'file': path, 'line': st.lineno, 'end_line': getattr(st, 'end_lineno', st.lineno),
                        'text': lines[st.lineno - 1].strip()[:160]})
    return sorted({(e['line'], e['end_line']): e for e in out}.values(), key=lambda e: e['line'])


def _js_findings(path: str, source: str) -> list[dict]:
    out = []
    for number, line in enumerate(source.splitlines(), 1):
        body = line.strip()
        if SCHEME not in body.replace('\\', '') or body.startswith(('//', '*', '/*')):
            continue
        if _JS_PRESENCE.search(body) and not _JS_ABSENT.search(body):
            out.append({'file': path, 'line': number, 'end_line': number, 'text': body[:160]})
    return out


def marker_expecting_tests(repository: dict) -> list[dict]:
    """(file, line, end_line, text) of every statement of a generated test that EXPECTS a `148ai-asset://` address to be in
    the page. The platform has replaced every address by the time a test runs, so such an expectation can never hold. A
    test that asserts the address is GONE (`not in`, `assert not ...`, `== []`, `len(...) == 0`, `assertIsNone`, an
    `if found: fail`) is correct and is not listed; a search that no assertion reads is not listed either."""
    out: list[dict] = []
    for path in sorted(repository or {}):
        source = repository[path]
        if not isinstance(source, str) or SCHEME not in source.replace('\\', '') or not is_test_file(path):
            continue
        if path.lower().endswith('.py'):
            out.extend(_python_findings(path, source))
        elif path.lower().endswith(('.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx')):
            out.extend(_js_findings(path, source))
    return out


def failure(found: list[tuple[str, str]]) -> AcceptanceFailure:
    listed = '; '.join(f'{path}: src "{address}"' for path, address in found[:MAX_LISTED])
    more = f' (and {len(found) - MAX_LISTED} more)' if len(found) > MAX_LISTED else ''
    return AcceptanceFailure(ACCEPTANCE_ID, (
        f'{CODE}: {listed}{more}. A 148ai-asset:// address is not a real file: the browser cannot load it and shows a '
        'broken image. Use only the image src values the prompt gives, exactly as given; never invent a '
        '148ai-asset:// address, and never replace a given one with an http URL.'))


class AssetMarkerExecutor:
    """Wraps the engine's executor: the round fails while any 148ai-asset:// address is left in a served file."""

    def __init__(self, inner):
        self._inner = inner
        self.last_found: list[tuple[str, str]] = []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        self.last_found = unresolved(repository)
        if not self.last_found:
            return report
        return ExecutionReport(False, tuple(report.failures) + (failure(self.last_found),), report.build_log,
                               getattr(report, 'tests_executed', None))


def install(engine) -> AssetMarkerExecutor:
    """Wrap the engine's executor once (a second install returns the gate already there)."""
    core = getattr(engine, 'core', engine)
    ex = getattr(core, 'executor', None)
    from .behavior_acceptance import MAX_CHAIN
    for _ in range(MAX_CHAIN):   # bounded walk; `_inner` from the instance's own __dict__ only
        if isinstance(ex, AssetMarkerExecutor):
            return ex
        ex = getattr(ex, '__dict__', {}).get('_inner') if ex is not None else None
    core.executor = AssetMarkerExecutor(core.executor)
    return core.executor
