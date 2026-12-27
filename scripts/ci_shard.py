"""CI test sharding (2026-11-28). The required `test` job of v24-ci ran the whole suite in one step: 15-17.6 minutes on
main, and at 20:00 (the CI-cost policy maximum) five PRs had `test` cancelled with every step green (#558 #565 #567
#568 #570; job 141058263936, 19 min 42 s of it in pytest). The suite now runs as N parallel `tests-shard` jobs
(`pytest --ci-shard=I/N`, see scripts/ci_shard_plugin.py); `test` collects their reports and runs the gates on the merged report.

`assign(sizes, n, costs)` puts every test FILE in exactly one of n shards (greedy by measured seconds, or by size without a table, then name: deterministic, so every
shard process computes the same partition from the same collected set). A file is never split, so module fixtures
stay together. `parse(spec)` raises on anything but "I/N" with 1 <= I <= N (no silent default).
"""
from __future__ import annotations


def parse(spec: str) -> tuple[int, int]:
    try:
        i_s, n_s = str(spec).split('/')
        i, n = int(i_s), int(n_s)
    except ValueError:
        raise ValueError(f'--ci-shard must look like "2/4", got {spec!r}') from None
    if not (1 <= i <= n):
        raise ValueError(f'--ci-shard {spec!r}: need 1 <= I <= N')
    return i, n


def assign(sizes: dict[str, int], n: int, costs: dict[str, float] | None = None) -> dict[str, int]:
    """file -> shard number (1..n). Heaviest first onto the lightest shard; ties by lower shard number.

    Without `costs` the weight of a file is its size in bytes (the first version). With `costs` (seconds measured per
    file, scripts/ci_shard_costs.json) it is the measured seconds; a file the table does not know is weighed by its
    size at the table's median seconds per byte, so a new test file is placed, never dropped or double counted."""
    weight = weights(sizes, costs)
    load = [0.0] * n
    out: dict[str, int] = {}
    for name, w in sorted(weight.items(), key=lambda kv: (-kv[1], kv[0])):
        k = min(range(n), key=lambda j: (load[j], j))
        load[k] += w
        out[name] = k + 1
    return out


def weights(sizes: dict[str, int], costs: dict[str, float] | None) -> dict[str, float]:
    if costs is None:
        return {name: float(max(size, 1)) for name, size in sizes.items()}
    rates = sorted(costs[f] / max(sizes[f], 1) for f in sizes if f in costs and costs[f] > 0)
    rate = rates[len(rates) // 2] if rates else 1.0
    return {name: max(float(costs[name]), 0.01) if name in costs else max(sizes[name], 1) * rate
            for name in sizes}


def load_costs(path) -> dict[str, float]:
    """The committed table: {"costs": {"tests/test_x.py": seconds}}. A missing, unreadable or malformed table raises:
    there is no silent fall-back to byte sizes in CI."""
    import json
    import math

    def no_duplicate_keys(pairs):
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError('a key appears twice: ' + ', '.join(sorted({k for k in keys if keys.count(k) > 1})))
        return dict(pairs)

    try:
        with open(path, encoding='utf-8') as fh:
            raw = json.loads(fh.read(), object_pairs_hook=no_duplicate_keys)['costs']
        if not isinstance(raw, dict) or not raw:
            raise ValueError('costs is empty or not an object')
        bad = [k for k, v in raw.items() if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)]
        if bad:
            raise ValueError('a cost is not a finite number: ' + ', '.join(sorted(bad)[:3]))
        out = {str(k): float(v) for k, v in raw.items()}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f'ci shard cost table {path}: {exc}') from None
    if any(v < 0 for v in out.values()):
        raise ValueError(f'ci shard cost table {path}: a negative cost')
    return out
