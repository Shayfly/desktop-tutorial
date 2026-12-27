from __future__ import annotations
from dataclasses import dataclass, field
import math
import re
import statistics

_NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")

@dataclass
class MetricsRegistry:
    counters: dict[str, float] = field(default_factory=dict)
    observations: dict[str, list[float]] = field(default_factory=dict)

    def inc(self, name: str, amount: float = 1.0) -> None:
        self._validate(name)
        if amount < 0:
            raise ValueError("counter increment cannot be negative")
        self.counters[name] = self.counters.get(name, 0.0) + amount

    def observe(self, name: str, value: float) -> None:
        self._validate(name)
        if not math.isfinite(value) or value < 0:
            raise ValueError("observation must be finite and non-negative")
        self.observations.setdefault(name, []).append(value)

    def render_prometheus(self) -> str:
        lines = []
        for name in sorted(self.counters):
            lines.append(f"{name} {self.counters[name]}")
        for name in sorted(self.observations):
            values = self.observations[name]
            if not values:
                continue
            lines.append(f"{name}_count {len(values)}")
            lines.append(f"{name}_sum {sum(values)}")
        return "\n".join(lines) + ("\n" if lines else "")

    @staticmethod
    def _validate(name: str) -> None:
        if not _NAME.fullmatch(name):
            raise ValueError(f"invalid metric name: {name}")


# ---- E13: how long builds take, from exported evidence (evidence_export `stage_timing`) ----------------------------
# The smallest sample in which at least one build lies above the percentile. Below it P95 or P99 is only the slowest build
# under another name, so it is not given.
PERCENTILE_MIN_SAMPLE = {95: 20, 99: 100}


def percentile(values, q: int):
    """The nearest-rank percentile (always a value that was really measured), or None when the sample is too small."""
    minimum = PERCENTILE_MIN_SAMPLE[q]
    if len(values) < minimum:
        return None
    return sorted(values)[-(-q * len(values) // 100) - 1]


def summarise(values) -> dict:
    values = list(values)
    return {'n': len(values), 'median': statistics.median(values) if values else None,
            'p95': percentile(values, 95), 'p99': percentile(values, 99)}


def _ms(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def _stages(timing) -> dict | None:
    """{stage: ms} of one build's timing with the whole run under RUN, or None when it is not a valid measurement."""
    rows = timing.get('stages')
    if not isinstance(rows, list) or not rows or not _ms(timing.get('run_ms')):
        return None
    out = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('stage'), str) or not _ms(row.get('ms')):
            return None
        out[row['stage']] = out.get(row['stage'], 0) + row['ms']
    return {**out, 'RUN': timing['run_ms']}


def timing_report(exports) -> dict:
    """Median, P95 and P99 (milliseconds) per stage over exported builds (evidence_export.export). Ready builds and the
    ones that failed or were stopped are apart: a failed build's last stage was cut short. A queued or running build is in
    neither (`unfinished`). `did_not_run` counts, per stage, the builds of its group that never reported that stage. What is
    not in a percentile is
    counted by its reason, never dropped: `not_recorded` (built before the timing existed, or never finished by a worker),
    `partial` (a recovered or continued run), `invalid` (a timing that is not a measurement, with the build ids)."""
    builds, duplicates = {}, 0
    for export in exports:
        build_id = export['build']['id']
        if build_id in builds:
            duplicates += 1
            if isinstance(builds[build_id].get('stage_timing'), dict):
                continue
        builds[build_id] = export
    status, waits = {}, []
    groups = {'ready': {}, 'not_ready': {}}
    counts = {'unfinished': 0, 'not_recorded': 0, 'partial': 0, 'queue_wait_not_recorded': 0}
    measured = {'ready': 0, 'not_ready': 0}
    invalid = []
    left_out = {'ready': 0, 'not_ready': 0}        # shown beside every n, so the sample never looks like every build
    for build_id, export in builds.items():
        state = str(export['build'].get('status')).lower()
        status[state] = status.get(state, 0) + 1
        group = {'ready': 'ready', 'failed': 'not_ready', 'cancelled': 'not_ready'}.get(state)
        timing = export.get('stage_timing')
        if group is None:                          # queued or running: not a failed or stopped build
            counts['unfinished'] += 1
            if isinstance(timing, dict) and _ms(timing.get('queue_wait_ms')):
                waits.append(timing['queue_wait_ms'])
            continue
        if not isinstance(timing, dict):
            left_out[group] += 1
            counts['not_recorded'] += 1
            continue
        if _ms(timing.get('queue_wait_ms')):
            waits.append(timing['queue_wait_ms'])
        else:
            counts['queue_wait_not_recorded'] += 1
        if timing.get('partial') is not False:
            counts['partial'] += 1
            left_out[group] += 1
            continue
        stages = _stages(timing)
        if stages is None:
            invalid.append(build_id)
            left_out[group] += 1
            continue
        measured[group] += 1
        for stage, ms in stages.items():
            groups[group].setdefault(stage, []).append(ms)
    return {'builds': len(builds), 'duplicates': duplicates, 'status': status, **counts, 'invalid': invalid, 'left_out': left_out,
            'queue_wait': {**summarise(waits), 'left_out': len(builds) - len(waits)},
            'stages': {name: {s: summarise(v) for s, v in group.items()} for name, group in groups.items()},
            'did_not_run': {name: {s: measured[name] - len(v) for s, v in group.items()} for name, group in groups.items()}}
