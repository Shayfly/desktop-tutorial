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
    return (ROOT / key).stat().st_size if not key.startswith('id:') else 1


def discover() -> list:
    return flatten(unittest.TestLoader().discover(str(ROOT / START)))


def partition(tests: list, n: int) -> dict[str, int]:
    """key -> shard number (1..n) over every key the tests belong to."""
    keys = sorted({key_of(t) for t in tests})
    return assign({k: size_of(k) for k in keys}, n)


def select(tests: list, i: int, n: int) -> list:
    """The tests of shard i, in discovery order (so fixtures of one file stay contiguous)."""
    shard_of = partition(tests, n)
    return [t for t in tests if shard_of[key_of(t)] == i]


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == '--list':
        n = int(argv[1])
        tests = discover()
        shard_of = partition(tests, n)
        out = {str(i): sorted(k for k, s in shard_of.items() if s == i) for i in range(1, n + 1)}
        print(json.dumps(out, indent=1))
        return 0
    if len(argv) != 1:
        print('usage: python -m scripts.unittest_shard I/N | --list N', file=sys.stderr)
        return 2
    i, n = parse(argv[0])
    tests = discover()
    mine = select(tests, i, n)
    files = sorted({key_of(t) for t in mine})
    print(f'::notice title=validate shard {i}/{n}::{len(files)} files, {len(mine)} of {len(tests)} tests', flush=True)
    if not mine:
        print(f'::error title=validate shard {i}/{n}::this shard has no test; the partition is wrong', flush=True)
        return 1
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(mine))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
