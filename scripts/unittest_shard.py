"""Run one shard of the unittest suite of the required `validate` check (V11 Overlay CI), 2026-12-20.

`python -m unittest discover -s tests -v` took 17-24 minutes and `validate` was cancelled at its 25-minute limit with every
test green: #827 twice (jobs 156329500380, 156358133068; the second log ends "Ran 10404 tests in 1456.626s" six seconds
before the cut) and main run 50601839339. The owner's rule in the workflow forbids answering that by raising the limit,
so the discovery runs as N parallel shards (the coordinator, 2026-12-20, option b), like v24-ci's pytest shards.

    python -m scripts.unittest_shard 2/4            # run shard 2 of 4, verbose, exit 1 unless every test passed
    python -m scripts.unittest_shard --list 4       # print the partition as JSON: shard -> [keys]

Run with `-m` from the repository root, exactly as `python -m unittest` was: the root is then on sys.path and `tests` is
the top-level directory, so every module imports as it did before.

The discovery is the same call as before (`TestLoader().discover('tests')`). Every discovered test belongs to the FILE of
its module, and every file goes to exactly one shard (scripts/ci_shard.py `assign`, greedy by size, deterministic), so
module and class fixtures stay together. A test whose module did not import (unittest's `_FailedTest`) has no file of
its own: it is keyed by its test id, so it still lands in exactly one shard and fails there. An empty shard is an error.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START = 'tests'

from scripts.ci_shard import assign, parse  # noqa: E402


def flatten(suite) -> list:
    out = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            out.extend(flatten(item))
        else:
            out.append(item)
    return out


def key_of(test) -> str:
    """The test FILE (relative to the repository root), or 'id:<test id>' for a test that has no file of its own."""
    module = sys.modules.get(type(test).__module__)
    path = getattr(module, '__file__', None)
    if path:
        p = Path(path).resolve()
        try:
            rel = p.relative_to(ROOT)
        except ValueError:
            rel = None
        if rel is not None and rel.parts and rel.parts[0] == START:
            return rel.as_posix()
    return 'id:' + test.id()


def size_of(key: str) -> int:
    return (ROOT / key).stat().st_size


def files() -> list[str]:
    """The test files discovery can load, read from the file system without importing anything: `test*.py` directly
    in tests/, and in every sub-directory reached through packages (a directory with __init__.py), as unittest does."""
    out: list[str] = []

    def walk(d: Path) -> None:
        for p in sorted(d.iterdir()):
            if p.is_file() and p.name.startswith('test') and p.suffix == '.py':
                out.append(p.relative_to(ROOT).as_posix())
            elif p.is_dir() and (p / '__init__.py').is_file():
                walk(p)
    walk(ROOT / START)
    return out


def discover() -> list:
    return flatten(unittest.TestLoader().discover(str(ROOT / START)))


def partition(n: int) -> dict[str, int]:
    """file -> shard number (1..n), over the file list alone: every shard process computes the same split."""
    return assign({k: size_of(k) for k in files()}, n)


def shard_of_test(test, shard_of: dict[str, int]) -> int:
    """The shard of one test. A test without a file of its own (a module that failed to import) runs in shard 1."""
    key = key_of(test)
    if key.startswith('id:'):
        return 1
    if key not in shard_of:   # discovery loaded a file the file list does not name: the split would miss it
        raise LookupError(f'{key} was discovered but is not in unittest_shard.files(); fix files()')
    return shard_of[key]


def import_failures(tests: list) -> list[str]:
    """Ids of the modules that did not import in THIS process's discovery (unittest's _FailedTest). Every shard checks
    its own discovery: a failure that happens only in shard 4's run must fail shard 4 (the review of c2b528be)."""
    return [t.id() for t in tests if isinstance(t, unittest.loader._FailedTest)]


def unimported_files(tests: list) -> list[str]:
    """Files of files() that this discovery did not import (the review of 4f4fb0a9: a discovery that loads fewer files,
    e.g. a narrower pattern, must not pass). A file whose name is not a valid module name cannot be imported and is left
    out; a module that raised SkipTest on import is reported as skipped, not missing."""
    loaded = {Path(m.__file__).resolve() for m in list(sys.modules.values()) if getattr(m, '__file__', None)}
    skipped = {i.rsplit('.', 1)[-1] for i in skipped_modules(tests)}
    return [f for f in files() if Path(f).stem.isidentifier() and Path(f).stem not in skipped
            and (ROOT / f).resolve() not in loaded]


def skipped_modules(tests: list) -> list[str]:
    """Ids of the modules that raised SkipTest on import (unittest's ModuleSkipped): reported, not failed."""
    return [t.id() for t in tests if type(t).__name__ == 'ModuleSkipped']


def select(tests: list, i: int, n: int) -> list:
    """The tests of shard i, in discovery order (so fixtures of one file stay contiguous)."""
    shard_of = partition(n)
    return [t for t in tests if shard_of_test(t, shard_of) == i]


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == '--list':
        n = int(argv[1])
        shard_of = partition(n)
        out = {str(i): sorted(k for k, s in shard_of.items() if s == i) for i in range(1, n + 1)}
        print(json.dumps(out, indent=1))
        return 0
    if len(argv) != 1:
        print('usage: python -m scripts.unittest_shard I/N | --list N', file=sys.stderr)
        return 2
    i, n = parse(argv[0])
    tests = discover()
    failed = [t for t in tests if isinstance(t, unittest.loader._FailedTest)]
    for t in failed:
        print(f'::error title=validate shard {i}/{n}::module did not import in this shard: {t.id()}', flush=True)
        print(str(getattr(t, '_exception', '')), flush=True)   # the cause: the original import error and traceback
    if failed:
        return 1
    missing = unimported_files(tests)
    for f in missing:
        print(f'::error title=validate shard {i}/{n}::{f} is in the file list but this discovery did not import it',
              flush=True)
    if missing:
        return 1
    for test_id in skipped_modules(tests):
        print(f'::notice title=validate shard {i}/{n}::module skipped on import: {test_id}', flush=True)
    try:
        mine = select(tests, i, n)
    except LookupError as exc:
        print(f'::error title=validate shard {i}/{n}::{exc}', flush=True)
        return 1
    names = sorted({key_of(t) for t in mine})
    print(f'::notice title=validate shard {i}/{n}::{len(names)} files, {len(mine)} of {len(tests)} tests', flush=True)
    if not mine:
        print(f'::error title=validate shard {i}/{n}::this shard has no test; the partition is wrong', flush=True)
        return 1
    result = unittest.TextTestRunner(verbosity=2, warnings=None if sys.warnoptions else 'default').run(unittest.TestSuite(mine))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
