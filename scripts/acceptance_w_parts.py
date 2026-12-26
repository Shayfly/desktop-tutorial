"""The module list of acceptance test W cut into parts that run in different CI jobs (2026-12-25).

W (tests/test_m4_acceptance.py) runs every module once more, by unittest, with 4 workers and a deadline of 570 s: at most
2,280 s of modules. Twelve finished runs of 2026-12-25 summed to 1,213 to 2,261 s, and on 935d5508 a slow runner met the
deadline with 531 of 895 modules done and no defect. The deadline is not raised and no module leaves the list: the list is
cut in two, and tests/test_m4_acceptance_w2.py runs the second part (the shards place whole files, so a part is a file).

`split` uses the partition of the shards themselves (scripts/ci_shard.py assign) and their table of measured seconds. That
table is measured with pytest. A module that has only pytest-style functions runs nothing under unittest, so it weighs
nothing here: `without_unittest_tests` finds those by reading the files, without importing them."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from scripts.ci_shard import assign, load_costs

ROOT = Path(__file__).resolve().parents[1]
_CLASS = re.compile(r'^[ \t]*class\s+\w+\s*\([^)]*TestCase\b', re.M)


def path_of(module: str) -> str:
    return '/'.join(module.split('.')) + '.py'


def without_unittest_tests(modules, root: Path = ROOT) -> set[str]:
    """The modules with no class whose bases name a TestCase. A module whose TestCase base has another name is counted here
    too: that costs balance, never a run. W itself fails when the runner finds an empty module that is not in this set."""
    out = set()
    for module in modules:
        text = (root / path_of(module)).read_text(encoding='utf-8')
        if _CLASS.search(text) and any(isinstance(node, ast.ClassDef) and any('TestCase' in ast.unparse(b) for b in node.bases)
                                       for node in ast.walk(ast.parse(text))):
            continue
        out.add(module)
    return out


def split(modules, n: int, costs_path, weightless, root: Path = ROOT) -> list[list[str]]:
    """n lists; every module in exactly one of them, heaviest first onto the lightest part. `weightless`
    modules run in W too, but take no time there: they are placed, and do not count for the balance."""
    if n < 1:
        raise ValueError(f'W needs at least one part, not {n}')
    table = load_costs(costs_path)
    sizes = {m: (root / path_of(m)).stat().st_size for m in modules}
    known = {m: table[path_of(m)] for m in modules if path_of(m) in table}
    part_of = assign(sizes, n, {**known, **{m: 0.0 for m in modules if m in weightless}})
    return [sorted(m for m in modules if part_of[m] == k) for k in range(1, n + 1)]
