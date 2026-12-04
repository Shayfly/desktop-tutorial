"""A test module that imports a sibling test module must put its own directory on sys.path first.

Root cause of main's red `test` check (#639): tests/test_continuation_stop.py did a bare `import test_output_continuation`.
Under pytest the rootdir insertion hides that; under the W acceptance (scripts/timed_unittest.py imports `tests.<name>`
with 4 workers from one queue) the import only worked when an earlier module in the same worker had already put tests/ on
sys.path, so it failed on whichever worker got the module first. Every sibling-importing test carries
`sys.path.insert(0, os.path.dirname(__file__))` before the import; this guard and a fresh-process import keep it so.
"""
import ast
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
TESTS = ROOT / 'tests'


def _file_names(tree):
    """Names bound at module level from an expression using __file__ (`HERE = Path(__file__).resolve().parent`)."""
    names = {'__file__'}
    for st in tree.body:
        if isinstance(st, ast.Assign) and any(isinstance(x, ast.Name) and x.id == '__file__' for x in ast.walk(st.value)):
            names |= {t.id for t in st.targets if isinstance(t, ast.Name)}
    return names


def _inserts_own_dir(stmt, names=frozenset({'__file__'})):
    """True when this top-level statement calls sys.path.insert(...) with __file__ (or a name derived from it) in its args."""
    for n in ast.walk(stmt):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'insert'
                and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == 'path'
                and isinstance(n.func.value.value, ast.Name) and n.func.value.value.id == 'sys'
                and any(isinstance(a, ast.Name) and a.id in names for arg in n.args for a in ast.walk(arg))):
            return True
    return False


def _sibling_names(stmt):
    """Module names this top-level statement imports as bare names (`import x`, `from x import y`)."""
    if isinstance(stmt, ast.Import):
        return [a.name.split('.')[0] for a in stmt.names]
    if isinstance(stmt, ast.ImportFrom) and stmt.level == 0 and stmt.module:
        return [stmt.module.split('.')[0]]
    return []


def unguarded_sibling_imports(path, source=None):
    """(line, name) of each top-level sibling import not preceded at module level by a sys.path.insert of __file__'s dir.
    Only statements directly in the module body count: an import under try/if is the file's own fallback (for example
    `try: from tests.x import Y / except ModuleNotFoundError: from x import Y`) and is outside this guard.
    A file that cannot be parsed raises: the guard fails closed."""
    source = path.read_text(encoding='utf-8') if source is None else source
    tree = ast.parse(source, filename=str(path))
    found, guarded, names = [], False, _file_names(tree)
    for stmt in tree.body:
        if _inserts_own_dir(stmt, names):
            guarded = True
            continue
        if not guarded:
            found += [(stmt.lineno, n) for n in _sibling_names(stmt) if (path.parent / f'{n}.py').is_file()]
    return found


def test_every_sibling_import_is_preceded_by_a_path_insert():
    files = sorted(TESTS.rglob('*.py'))
    assert files, 'no test files found: the guard would pass on nothing'
    bad = {}
    for f in files:
        hits = unguarded_sibling_imports(f)          # SyntaxError propagates: fail closed
        if hits:
            bad[str(f.relative_to(ROOT))] = hits
    assert not bad, f'bare sibling import without sys.path.insert(0, os.path.dirname(__file__)) first: {bad}'


def test_the_guard_sees_plain_and_from_imports_on_a_fixture(tmp_path):
    (tmp_path / 'test_a.py').write_text('X = 1\n')
    for body in ('import test_a\n', 'from test_a import X\n'):
        f = tmp_path / 'test_b.py'
        f.write_text(body)
        assert unguarded_sibling_imports(f), body
    f.write_text('import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\nfrom test_a import X\n')
    assert unguarded_sibling_imports(f) == []


def test_an_unparsable_file_fails_closed(tmp_path):
    f = tmp_path / 'test_c.py'
    f.write_text('def broken(:\n')
    try:
        unguarded_sibling_imports(f)
    except SyntaxError:
        return
    raise AssertionError('an unparsable file passed the guard')


def test_continuation_stop_imports_in_a_fresh_process_from_the_repo_root():
    """The W path: only the repo root on sys.path, module imported as tests.<name>, nothing else loaded before."""
    code = ('import sys, importlib; sys.path[:] = [p for p in sys.path if p and p != "tests"];'
            'importlib.import_module("tests.test_continuation_stop"); print("IMPORTED")')
    r = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=300,
                       env={**__import__('os').environ, 'PYTHONPATH': str(ROOT)})
    assert 'IMPORTED' in r.stdout, r.stderr[-800:]
