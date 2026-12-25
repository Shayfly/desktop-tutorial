"""AGENTS.md rule 2, the seam rule: no NEW test double that answers for the sandbox without the real request policy.

A test that replaces `_run` of the remote sandbox executor accepts a request the sandbox refuses. Until 2026-10-19 four
in-sandbox scripts were sent as `python -c <many lines>`: every unit test was green on a permissive `_run`, and every real
build failed with "invalid command arguments". tests/sandbox_double.py replaces the HTTP transport only.

What is read: every tests/**/*.py of HEAD and of the merge base with ANCHOR (main), with ast. A bypass is
  - a function named `_run` with a parameter named argv or cmd and at least one more besides self, whose body does not go through the policy:
    it neither calls both validate_snapshot and validate_command (itself, or in a function of the same file it calls by
    name), nor hands the request on to a real `_run` (super()._run, X._run) or to such a function;
  - `X._run = <...>` and patch.object(X, '_run', <...>) where the replacement holds a sandbox answer (the text
    'returncode') or a lambda with such a parameter: a `_run` replaced from outside. Other classes have a `_run` too, and
    replacing theirs is not one; nor is assigning another object's `._run`.
Each is named by its file, its place (Class.function) and its form. The doubles that main already holds are not failed:
they are read from the merge base, not from a list in the branch, so a branch cannot add itself to it. More of one name
than main has fails. A file that is moved carries its doubles as new ones: replace them then.

What it does not see (said, not hidden): a double under another method name, a `_run` whose parameters carry no argv, a
fake `execute`, and a double that calls the validators and ignores what they say.

    python3 scripts/sandbox_doubles.py ANCHOR       # the light job (v24-ci.yml)

Exit 0: no new one (one ::notice with the count that is left). Exit 1: one ::error per new one. Exit 2: nothing was
measured (git failed, or a test file that names `_run` does not parse). Never a pass.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from collections import Counter

VALIDATORS = {'validate_snapshot', 'validate_command'}
ARGV = {'argv', 'cmd'}
_NAMED = re.compile(rb'def _run\b|\._run\s*=|[\'"]_run[\'"]')   # the three forms; a file with none is not parsed
FIX = ('use tests/sandbox_double.py (PassedInner or RealPolicySandbox, with an answer for a canned result): it replaces the '
       'HTTP transport only, and the real validate_snapshot and validate_command run')


class Unreadable(Exception):
    """git failed or a file does not parse: nothing was measured, which is never a pass."""


def _git(*args: str, cwd: str | None = None) -> bytes:
    proc = subprocess.run(['git', *args], capture_output=True, cwd=cwd)
    if proc.returncode != 0:
        raise Unreadable(f'git {" ".join(args[:3])} exited {proc.returncode}: '
                         f'{proc.stderr.decode("utf-8", "replace").strip()[:300]}')
    return proc.stdout


def _called(node: ast.AST) -> set[str]:
    """Names called anywhere under node: f(...) and x.f(...) both give f."""
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            out.add(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, 'id', ''))
    return out


def _hands_on(node: ast.AST) -> bool:
    """A call of another object's `_run` (super()._run, inner._run): the request goes on to it."""
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == '_run'
               for n in ast.walk(node))


def _answers(node: ast.AST) -> bool:
    """The replacement holds a sandbox answer, or takes the request's argv."""
    return any((isinstance(n, ast.Constant) and n.value == 'returncode') or (isinstance(n, ast.arg) and n.arg in ARGV)
               or (isinstance(n, ast.keyword) and n.arg == 'returncode') for n in ast.walk(node))


def bypasses(source: str, path: str) -> list[tuple[str, int]]:
    """[(name of the double, line)] of every bypass in one file."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        raise Unreadable(f'{path} does not parse: {exc}') from exc
    functions = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name != '_run'}
    out = []

    def through_the_policy(node) -> bool:
        called = _called(node)
        for name in sorted(called & set(functions)):              # one level: a helper of the same file
            called |= _called(functions[name])
        return VALIDATORS <= called or _hands_on(node)

    def walk(node, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            place = where
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                place = f'{where}.{child.name}' if where else child.name
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == '_run':
                a = child.args
                names = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs if x.arg != 'self']
                if ARGV & set(names) and len(names) > 1 and not through_the_policy(child):
                    out.append((place, child.lineno))
            elif isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Attribute) and target.attr == '_run' \
                            and _answers(child.value) and not through_the_policy(child.value):
                        out.append((f'{place}: {ast.unparse(target)} =', child.lineno))
            elif isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and child.func.attr == 'object' \
                    and len(child.args) > 1 and isinstance(child.args[1], ast.Constant) and child.args[1].value == '_run' \
                    and _answers(child) and not through_the_policy(child):
                out.append((f'{place}: patch.object({ast.unparse(child.args[0])}, _run)', child.lineno))
            walk(child, place)
    walk(tree, '')
    return out


def at(rev: str, cwd: str | None = None) -> dict[tuple[str, str], list[int]]:
    """(path, name) -> lines, of every bypass in tests/**/*.py at rev."""
    found: dict[tuple[str, str], list[int]] = {}
    names = [n for n in _git('ls-tree', '-r', '-z', '--name-only', rev, '--', 'tests', cwd=cwd).decode().split('\0')
             if n.endswith('.py')]
    if not names:
        raise Unreadable(f'no tests/**/*.py at {rev[:12]}')
    proc = subprocess.run(['git', 'cat-file', '--batch'], input=''.join(f'{rev}:{n}\n' for n in names).encode(),
                          capture_output=True, cwd=cwd)
    data, pos = proc.stdout, 0
    for name in names:
        end = data.find(b'\n', pos)
        head = data[pos:end].split(b' ')
        if proc.returncode != 0 or end < 0 or len(head) != 3 or head[1] != b'blob':
            raise Unreadable(f'git cat-file gave no blob for {name} at {rev[:12]}')
        size = int(head[2])
        text = data[end + 1:end + 1 + size]
        pos = end + 1 + size + 1
        if not _NAMED.search(text):
            continue
        for place, line in bypasses(text.decode('utf-8', 'replace'), name):
            found.setdefault((name, place), []).append(line)
    return found


def main(argv: list[str], cwd: str | None = None) -> int:
    title = 'seam rule (AGENTS.md rule 2)'
    if len(argv) != 1 or argv[0].startswith('-'):
        print(f'::error title={title}::usage: scripts/sandbox_doubles.py ANCHOR')
        return 2
    try:
        base = _git('merge-base', argv[0], 'HEAD', cwd=cwd).decode().strip()
        before = Counter({key: len(lines) for key, lines in at(base, cwd).items()})
        now = at('HEAD', cwd)
    except (Unreadable, OSError) as exc:
        print(f'::error title={title}::nothing measured, which is never a pass: {exc}')
        return 2
    failed = 0
    for (path, place), lines in sorted(now.items()):
        if len(lines) > before[(path, place)]:
            failed += 1
            print(f'::error file={path},line={lines[-1]},title={title}::{place} answers for the sandbox without the real '
                  f'request policy, and main {base[:7]} has {before[(path, place)]} of it: {FIX}')
    if failed:
        return 1
    print(f'::notice title={title}::no new double bypasses the sandbox request policy; {sum(map(len, now.values()))} '
          f'older ones are left (main {base[:7]} has {sum(before.values())})')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
