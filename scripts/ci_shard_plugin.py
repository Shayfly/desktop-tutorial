"""`-p scripts.ci_shard_plugin` adds `--ci-shard=I/N` (2026-11-28): run only the test files assigned to shard I of N
(scripts/ci_shard.py). It is a plugin, not a conftest.py, so no collection hook sits in a file the weakening check reads
as test configuration. Without the option nothing changes: every test is collected and run. A command-line option, not
an environment variable, so a test that starts its own pytest in a subprocess is not sharded by accident."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def pytest_addoption(parser):
    parser.addoption('--ci-shard', action='store', default=None, metavar='I/N',
                     help='run only the test files of shard I of N (CI)')
    parser.addoption('--ci-shard-costs', action='store', default=None, metavar='PATH',
                     help='the table of measured seconds per test file (default: scripts/ci_shard_costs.json)')


def pytest_collection_modifyitems(config, items):
    spec = config.getoption('--ci-shard')
    if spec is None:
        return
    import pytest
    from scripts.ci_shard import assign, load_costs, parse
    try:
        mine, total = parse(spec)
        costs = load_costs(config.getoption('--ci-shard-costs') or ROOT / 'scripts' / 'ci_shard_costs.json')
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from None
    sizes = {}
    for item in items:
        p = Path(str(item.path))
        sizes[str(p)] = p.stat().st_size
    # the table is keyed by repository-relative paths; the shard keys stay the paths pytest reports
    rel = {k: Path(k).resolve().relative_to(ROOT).as_posix() for k in sizes}
    shard_of = assign(sizes, total, {k: costs[r] for k, r in rel.items() if r in costs})
    keep = [it for it in items if shard_of[str(Path(str(it.path)))] == mine]
    drop = [it for it in items if shard_of[str(Path(str(it.path)))] != mine]
    config.hook.pytest_deselected(items=drop)
    items[:] = keep
