from __future__ import annotations
from dataclasses import dataclass, field
import math
import re
import statistics

from . import media_timing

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
    version = timing.get('version')
    if type(version) is not int or version < 1:    # which stages its names mean is unknown
        return None
    if not isinstance(rows, list) or not rows or not _ms(timing.get('run_ms')):
        return None
    out = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('stage'), str) or not _ms(row.get('ms')):
            return None
        out[row['stage']] = out.get(row['stage'], 0) + row['ms']
    return {**out, 'RUN': timing['run_ms']}


def _runs(timed, left_out, newest) -> dict:
    """The whole run per group over every version; `left_out` is what remains out once the older versions are counted in."""
    out = {}
    for group in left_out:
        older = sum(g == group and version != newest for version, g, _ in timed)
        out[group] = {**summarise(stages['RUN'] for _, g, stages in timed if g == group), 'left_out': left_out[group] - older}
    return out


def timing_report(exports) -> dict:
    """Median, P95 and P99 (milliseconds) per stage over exported builds (evidence_export.export). Ready builds and the
    ones that failed or were stopped are apart: a failed build's last stage was cut short. A queued or running build is in
    neither (`unfinished`). `did_not_run` counts, per stage, the builds of its group that never reported that stage. What is
    not in a percentile is
    counted by its reason, never dropped: `not_recorded` (built before the timing existed, or never finished by a worker),
    `partial` (a recovered or continued run), `invalid` (a timing that is not a measurement, with the build ids)."""
    # The same stage name covers other work in each `version` of the timing (build_control.StageTimer.evidence), so the stage
    # figures are of one version only, `stage_version`: the newest that any build here was measured with. The others are
    # counted in `older_stages`. The queue wait and the whole run mean the same in every version: they are given for all
    # (`queue_wait`, `run_all_versions`).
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
    timed = []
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
        timed.append((timing['version'], group, stages))
    newest = max((version for version, _, _ in timed), default=None)
    for version, group, stages in timed:
        if version != newest:
            left_out[group] += 1
            continue
        measured[group] += 1
        for stage, ms in stages.items():
            groups[group].setdefault(stage, []).append(ms)
    return {'builds': len(builds), 'duplicates': duplicates, 'status': status, **counts, 'invalid': invalid, 'left_out': left_out,
            'stage_version': newest, 'older_stages': sum(version != newest for version, _, _ in timed),
            'run_all_versions': _runs(timed, left_out, newest),
            'queue_wait': {**summarise(waits), 'left_out': len(builds) - len(waits)},
            **model_report(builds.values()),
            **({'media': media_timing.report(builds.values())} if any('media_calls' in b for b in builds.values()) else {}),       # a caller that did not read it gets no figure of it
            'stages': {name: {s: summarise(v) for s, v in group.items()} for name, group in groups.items()},
            'did_not_run': {name: {s: measured[name] - len(v) for s, v in group.items()} for name, group in groups.items()}}


# ---- E13 part 2: the model calls of a build (evidence `model_calls`) and what the owner reads from them ------------
def _is_continuation(record) -> bool:
    from .build_cost_profile import CONTINUATION_MARK
    return CONTINUATION_MARK in str(getattr(record, 'selection_reason', None) or '')


def model_call_evidence(gateway) -> dict:
    """What one worker run asked of its text and vision models and of its checks, from the attempts its gateway already
    recorded in memory (attempt_ledger.AttemptRecorder). No database, no provider. It never raises: what could not be read
    is said. Image and video generation does not go through that gateway, so it is NOT in these figures.

    `answered` is a call whose provider gave a readable answer; the build may still have rejected what it said. A call
    stopped before it was sent (its ledger row could not be written) is only in `not_sent`.
    `model_ms` adds up the time inside each call, the ledger write before it included. Calls made side by side each count in full, so it can be longer than the
    build. A continuation is an attempt with its own tokens, but its time is already inside the call it continues. A call
    with no recorded time (one still open when the build ended) is in `untimed`, never 0 ms. The cache figures cover only
    the attempts whose provider reported cached tokens (`reported`); silence is not a miss. `checks` are the rounds of the
    sandbox chain only: the gates installed around it (RTL, click flow, runtime load and others) may still fail a round that
    passed here, so its pass rate is not the build's."""
    try:
        records = getattr(getattr(gateway, 'recorder', None), 'records', None)
        if records is None:
            return {'version': 1, 'not_measured': 'the run ended before its model gateway existed' if gateway is None
                    else 'the gateway records no attempts'}
        records = list(records)
        asked = [r for r in records if r.kind == 'provider_call']
        # the gateway times every call it sent; an error without a time never left (RoutedModelGateway._attempt)
        calls = [r for r in asked if not (r.outcome == 'error' and r.latency_ms is None)]
        whole = [r for r in calls if not _is_continuation(r)]
        checks = [r for r in records if r.kind == 'verification']
        cache = [r for r in calls if r.cached_tokens is not None and r.input_tokens is not None]
        return {'version': 1,
                'model_ms': sum(r.latency_ms for r in whole if r.latency_ms is not None),
                'untimed': sum(r.latency_ms is None for r in whole),
                'attempts': len(calls), 'continuations': len(calls) - len(whole),
                'fallbacks': sum((r.fallback_rank or 0) > 0 for r in whole),
                'answered': sum(r.outcome == 'ok' for r in calls), 'error': sum(r.outcome == 'error' for r in calls),
                'unknown': sum(r.outcome == 'unknown' for r in calls), 'not_sent': len(asked) - len(calls),
                'cache': {'reported': len(cache), 'hits': sum(r.cached_tokens > 0 for r in cache),
                          'input_tokens': sum(r.input_tokens for r in cache), 'read_tokens': sum(r.cached_tokens for r in cache)},
                'checks': {'runs': len(checks), 'passed': sum(r.verification_class == 'PASS' for r in checks),
                           'ms': sum(r.latency_ms or 0 for r in checks)}}
    except Exception as exc:               # a measurement never fails a build
        return {'version': 1, 'not_measured': type(exc).__name__}


_CALL_COUNTS = ('attempts', 'continuations', 'fallbacks', 'answered', 'error', 'unknown', 'untimed', 'not_sent')
_CACHE_COUNTS = ('reported', 'hits', 'input_tokens', 'read_tokens')
_CHECK_COUNTS = ('runs', 'passed', 'ms')


def _model_calls(said) -> dict | None:
    """One build's `model_calls` when every figure in it is a real count, else None."""
    if not isinstance(said, dict) or not isinstance(said.get('cache'), dict) or not isinstance(said.get('checks'), dict):
        return None
    figures = [said.get('model_ms')] + [said.get(k) for k in _CALL_COUNTS] \
        + [said['cache'].get(k) for k in _CACHE_COUNTS] + [said['checks'].get(k) for k in _CHECK_COUNTS]
    return said if all(_ms(f) for f in figures) else None


def _share(part, whole) -> float | None:
    return part / whole if whole else None


def model_report(builds) -> dict:
    """The model calls and the success rate of exported builds (one export per build).

    `success`: ready / (ready + failed). A build its owner stopped, and one not finished, is in neither and is counted.
    `model`: per group, as in timing_report, the median, P95 and P99 over builds of the model time (`model_ms`, only builds
    in which every call was timed), of the attempts, and of the share of prompt tokens read from the cache (`cache_share`,
    only builds whose provider reported it). `left_out` beside each says how many builds of the group are not in it.
    `totals`: all measured calls of the group added up, with the share that was answered. A recovered or continued run saw only
    its own calls, so it is left out of all of these."""
    state_of = lambda export: str(export['build'].get('status')).lower()                                     # noqa: E731
    builds = list(builds)
    states = [state_of(b) for b in builds]
    ready, failed = states.count('ready'), states.count('failed')
    out = {'success': {'ready': ready, 'failed': failed, 'cancelled': states.count('cancelled'),
                       'unfinished': sum(s not in ('ready', 'failed', 'cancelled') for s in states),
                       'rate': _share(ready, ready + failed)}, 'model': {}}
    for group, members in (('ready', ('ready',)), ('not_ready', ('failed', 'cancelled'))):
        mine = [b for b, state in zip(builds, states) if state in members]
        rows = []
        for build in mine:
            timing = build.get('stage_timing')
            said = _model_calls(build.get('model_calls'))
            if said is not None and isinstance(timing, dict) and timing.get('partial') is False:
                rows.append(said)
        figures = {'model_ms': [r['model_ms'] for r in rows if not r['untimed']], 'attempts': [r['attempts'] for r in rows],
                   'cache_share': [r['cache']['read_tokens'] / r['cache']['input_tokens'] for r in rows if r['cache']['input_tokens']]}
        calls = {k: sum(r[k] for r in rows) for k in _CALL_COUNTS}
        cache = {k: sum(r['cache'][k] for r in rows) for k in _CACHE_COUNTS}
        checks = {k: sum(r['checks'][k] for r in rows) for k in _CHECK_COUNTS}
        out['model'][group] = {
            **{name: {**summarise(values), 'left_out': len(mine) - len(values)} for name, values in figures.items()},
            'totals': {'builds': len(rows), 'left_out': len(mine) - len(rows), **calls, 'answered_rate': _share(calls['answered'], calls['attempts']),
                       'cache': {**cache, 'hit_rate': _share(cache['hits'], cache['reported']),
                                 'read_share': _share(cache['read_tokens'], cache['input_tokens'])},
                       'checks': {**checks, 'pass_rate': _share(checks['passed'], checks['runs'])}}}
    return out
