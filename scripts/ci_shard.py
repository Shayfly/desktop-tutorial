"""CI test sharding (2026-11-28). The required `test` job of v24-ci ran the whole suite in one step: 15-17.6 minutes on
main, and at 20:00 (the CI-cost policy maximum) five PRs had `test` cancelled with every step green (#558 #565 #567
#568 #570; job 141058263936, 19 min 42 s of it in pytest). The suite now runs as N parallel `tests-shard` jobs
(`pytest --ci-shard=I/N`, see scripts/ci_shard_plugin.py); `test` collects their reports and runs the gates on the merged report.

`assign(sizes, n)` puts every test FILE in exactly one of n shards (greedy by size, then name: deterministic, so every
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


def assign(sizes: dict[str, int], n: int) -> dict[str, int]:
    """file -> shard number (1..n). Heaviest first onto the lightest shard; ties by lower shard number."""
    load = [0] * n
    out: dict[str, int] = {}
    for name, size in sorted(sizes.items(), key=lambda kv: (-kv[1], kv[0])):
        k = min(range(n), key=lambda j: (load[j], j))
        load[k] += max(size, 1)
        out[name] = k + 1
    return out
