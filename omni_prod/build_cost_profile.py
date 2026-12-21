"""Where ONE build spent its tokens, money and time -- a pure reading of rows the build already wrote (owner V10, 2026-12-20).

READ / MEASURE ONLY. Nothing here prices, charges, routes or writes. The input is what a finished build left behind:

  build_jobs             id, status, repair_rounds, started_at, finished_at, build_seconds, and these evidence_json keys:
                         repair_rounds, repair_stop_reason, economics_settlement.cost_record (llm_known_usd; worker_tasks.py ~1230/1240,
                         stored at ~2157 -- the same path owner_costs reads)
  task_attempts          one row per model call and per verification run (attempt_ledger.AttemptRecord): task_type, attempt_seq,
                         kind, model, selection_reason, input_tokens, output_tokens, cached_tokens, latency_ms,
                         metered_cost_usd, provider_reported_cost_usd, authorized_cost_usd, outcome
  provider_usage_events  one row per image (capability) call: provider, requirement_id, pricing_version, estimated_cost_usd,
                         actual_cost_usd, usage_json.computed_cost_usd

Rules that keep the numbers honest (CLAUDE.md section 3):
  * A value that is absent is `None` -> printed "not recorded". It is never 0 and never an estimate.
  * A stage where only some calls recorded a value reports the known part AND "k of n calls": a partial sum is labelled partial.
  * The cost of a call is `provider_reported_cost_usd`, else `metered_cost_usd` (the same order as omni_prod/owner_costs.py); the
    key used is part of the number's label. `authorized_cost_usd` is a budget, never a cost, and is not read here.
  * Stages are owner_costs.stage_of -- the one mapping; there is no second one.
  * A continuation of a cut answer (routed_gateway._ContinuationLedger) is its OWN task_attempts row with its own tokens.
    It is counted once, as a call, and also named in `continuation_calls`; its tokens are not added a second time.
  * Seconds of a stage = the sum of `latency_ms` of its calls: the time spent inside provider calls, not the wall time of the
    stage. A continuation row's latency_ms is NOT added: the parent call's latency already contains the continuations that
    ran inside model_gateway.complete (reviewer finding S1), so adding it would count that time twice.
  * A call refused before any service (no cost, nothing authorized, outcome 'error') is counted in `refused_calls`, not in
    `calls`, as owner_costs does not price it either. A stage's wall time (sandbox start, browser probes, waits between calls) is NOT recorded per stage; it is a named gap.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from .owner_costs import STAGES, stage_of

CONTINUATION_MARK = 'continuation #'          # routed_gateway._ContinuationLedger.begin writes it into selection_reason
UNPRICED_PREFIX = 'unpriced:'
NOT_RECORDED = 'not recorded'
TOP_N = 3

# the exact source of every number, printed next to it
SRC_IN, SRC_OUT = 'task_attempts.input_tokens', 'task_attempts.output_tokens'
SRC_REPORTED, SRC_METERED = 'task_attempts.provider_reported_cost_usd', 'task_attempts.metered_cost_usd'
SRC_LATENCY = 'task_attempts.latency_ms'
SRC_COST_RECORD = 'build_jobs.evidence_json.economics_settlement.cost_record.llm_known_usd'
SRC_ROUNDS_COLUMN, SRC_ROUNDS_EVIDENCE = 'build_jobs.repair_rounds', 'build_jobs.evidence_json.repair_rounds'

# what is not measurable per stage today, named so a reader never takes silence for zero
KNOWN_GAPS = (
    'continuation seconds: a continuation row\'s latency_ms is not added (the parent call already contains it)',
    'stage wall time: only the sum of provider-call latency_ms is recorded per stage; sandbox start, browser probes, queue '
    'waits and the time between calls have no per-stage timing (build_jobs.started_at/finished_at is the whole build only)',
    'intake_conversation and direction_sketch: their calls live in intake_reservations, before the build; this profile reads one '
    "build's own rows only",
    'images: provider_usage_events carries cost and a request but no token counts and no latency',
    'repair_rounds: build_jobs.repair_rounds defaults to 0, so 0 is "no repair round happened or none was recorded"; the two cannot be told apart',
    'reasoning/thinking tokens: no separate column; whatever the provider counts as output is inside output_tokens',
    'prompt-cache tokens: task_attempts.cached_tokens exists, but input_tokens is the whole prompt, so it is shown as a part of it',
)


def _dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return out if out.is_finite() else None


def _int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _when(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
        except ValueError:
            return None
    return None


def _val(total, known: int, of: int, source: str) -> dict:
    """One measured number: `value` None when NO call recorded it; `known` of `of` calls when only some did."""
    return {'value': total if known else None, 'known': known, 'of': of, 'source': source}


class _Acc:
    """Sums one quantity over calls, keeping how many calls actually recorded it."""

    def __init__(self, zero):
        self.total, self.known, self.of, self.sources = zero, 0, 0, set()

    def add(self, value, source: str | None = None) -> None:
        self.of += 1
        if value is not None:
            self.total += value
            self.known += 1
            if source:
                self.sources.add(source)

    def out(self, source_default: str) -> dict:
        return _val(self.total, self.known, self.of, ' + '.join(sorted(self.sources)) or source_default)


def _call_cost(row: dict) -> tuple[Decimal | None, str | None]:
    reported = _dec(row.get('provider_reported_cost_usd'))
    if reported is not None:
        return reported, SRC_REPORTED
    metered = _dec(row.get('metered_cost_usd'))
    if metered is not None:
        return metered, SRC_METERED
    return None, None


def _image_cost(row: dict) -> tuple[Decimal | None, str | None]:
    actual = _dec(row.get('actual_cost_usd'))
    if actual is None and str(row.get('pricing_version') or '').startswith(UNPRICED_PREFIX):
        return None, None                         # the provider has no price and no actual: unknown (owner_costs order)
    if actual is not None:
        return actual, 'provider_usage_events.actual_cost_usd'
    usage = row.get('usage_json')
    computed = _dec(usage.get('computed_cost_usd')) if isinstance(usage, dict) else _dec(row.get('computed_cost_usd'))
    if computed is not None:
        return computed, 'provider_usage_events.usage_json.computed_cost_usd'
    estimate = _dec(row.get('estimated_cost_usd'))
    if estimate is not None:
        return estimate, 'provider_usage_events.estimated_cost_usd (an estimate, not a bill)'
    return None, None


def build_profile(build: dict | None, attempts: Iterable[dict], usage: Iterable[dict] = ()) -> dict:
    """The profile of ONE build. `build` is the build_jobs row (+ the evidence_json keys named in the module docstring),
    `attempts` its task_attempts rows, `usage` its provider_usage_events rows. Pure: no clock, no I/O, no mutation."""
    build = dict(build or {})
    evidence = build.get('evidence_json') if isinstance(build.get('evidence_json'), dict) else {}
    rows = sorted((dict(a) for a in attempts), key=lambda a: (_int(a.get('attempt_seq')) is None, _int(a.get('attempt_seq')) or 0))

    acc: dict[str, dict] = {}

    def stage_acc(name: str) -> dict:
        return acc.setdefault(name, {'calls': 0, 'continuation_calls': 0, 'in': _Acc(0), 'out': _Acc(0), 'cached': _Acc(0),
                                     'cost': _Acc(Decimal('0')), 'ms': _Acc(0), 'models': {}, 'refused': 0})

    verification = {'runs': 0, 'ms': _Acc(0)}
    repair_rounds: dict[int, dict] = {}
    for row in rows:
        if row.get('kind') == 'verification':
            verification['runs'] += 1
            verification['ms'].add(_int(row.get('latency_ms')), SRC_LATENCY)
            continue
        stage = stage_of(row.get('task_type'), row.get('selection_reason'))
        s = stage_acc(stage)
        cost, source = _call_cost(row)
        authorized = _dec(row.get('authorized_cost_usd'))
        if cost is None and not (authorized is not None and authorized > 0) and row.get('outcome') == 'error':
            s['refused'] += 1                     # refused before any service: nothing was spent, nothing to measure
            continue
        s['calls'] += 1
        continuation = CONTINUATION_MARK in str(row.get('selection_reason') or '')
        if continuation:
            s['continuation_calls'] += 1          # a row of its own: already inside `calls` and the token sums
        s['in'].add(_int(row.get('input_tokens')), SRC_IN)
        s['out'].add(_int(row.get('output_tokens')), SRC_OUT)
        s['cached'].add(_int(row.get('cached_tokens')), 'task_attempts.cached_tokens')
        s['cost'].add(cost, source)
        if not continuation:                      # its time is already inside the parent call's latency_ms
            s['ms'].add(_int(row.get('latency_ms')), SRC_LATENCY)
        model = str(row.get('model') or row.get('provider') or '?')
        s['models'][model] = s['models'].get(model, 0) + 1
        if stage == 'repair':                     # a repair round = the verification runs before it (owner_costs rule)
            r = repair_rounds.setdefault(max(1, verification['runs']), {'calls': 0, 'cost': _Acc(Decimal('0')), 'ms': _Acc(0)})
            r['calls'] += 1
            r['cost'].add(cost, source)
            if not continuation:
                r['ms'].add(_int(row.get('latency_ms')), SRC_LATENCY)

    images = _Acc(Decimal('0'))
    image_calls = 0
    for row in usage:
        image_calls += 1
        cost, source = _image_cost(dict(row))
        images.add(cost, source)
    if image_calls:
        s = stage_acc('images')
        s['calls'] = image_calls
        s['cost'] = images

    stages: dict[str, dict] = {}
    for name in STAGES:
        if name not in acc:
            continue
        s = acc[name]
        calls = s['calls']
        stages[name] = {
            'calls': calls, 'continuation_calls': s['continuation_calls'], 'refused_calls': s['refused'],
            'input_tokens': s['in'].out(SRC_IN) if name != 'images' else _val(None, 0, calls, NOT_RECORDED),
            'output_tokens': s['out'].out(SRC_OUT) if name != 'images' else _val(None, 0, calls, NOT_RECORDED),
            'cached_tokens': s['cached'].out('task_attempts.cached_tokens') if name != 'images' else _val(None, 0, calls, NOT_RECORDED),
            'cost_usd': s['cost'].out(SRC_REPORTED + ' / ' + SRC_METERED if name != 'images' else 'provider_usage_events'),
            'seconds': _seconds(s['ms']) if name != 'images' else _val(None, 0, calls, NOT_RECORDED),
            'models': dict(sorted(s['models'].items())),
            'rounds': (len(repair_rounds) if name == 'repair' else None),
        }

    rounds_column, rounds_evidence = _int(build.get('repair_rounds')), _int(evidence.get('repair_rounds'))
    rounds_value, rounds_source = (rounds_column, SRC_ROUNDS_COLUMN) if rounds_column is not None else (
        (rounds_evidence, SRC_ROUNDS_EVIDENCE) if rounds_evidence is not None else (None, NOT_RECORDED))

    started, finished = _when(build.get('started_at')), _when(build.get('finished_at'))
    wall = None
    if started is not None and finished is not None and finished >= started:
        wall = {'value': Decimal(str((finished - started).total_seconds())), 'source': 'build_jobs.finished_at - build_jobs.started_at'}
    elif _dec(build.get('build_seconds')) is not None:
        wall = {'value': _dec(build.get('build_seconds')), 'source': 'build_jobs.build_seconds'}

    gaps = list(KNOWN_GAPS)
    if rounds_column is not None and rounds_evidence is not None and rounds_column != rounds_evidence:
        gaps.append(f'repair rounds disagree: {SRC_ROUNDS_COLUMN}={rounds_column} but {SRC_ROUNDS_EVIDENCE}={rounds_evidence}; the column is shown')
    for name, s in stages.items():
        for key, label in (('input_tokens', 'tokens'), ('cost_usd', 'cost'), ('seconds', 'seconds')):
            v = s[key]
            if name != 'images' and 0 < v['known'] < v['of']:
                gaps.append(f'stage {name}: {label} recorded for {v["known"]} of {v["of"]} calls; the figure is a partial sum')
            elif name != 'images' and v['known'] == 0 and v['of']:
                gaps.append(f'stage {name}: {label} not recorded for any of its {v["of"]} calls')
    if 'images' in stages and 0 <= stages['images']['cost_usd']['known'] < stages['images']['cost_usd']['of']:
        gaps.append(f'stage images: cost recorded for {stages["images"]["cost_usd"]["known"]} of {stages["images"]["cost_usd"]["of"]} calls')

    ledger_cost = _ledger_llm_cost(stages)
    settlement = evidence.get('economics_settlement') if isinstance(evidence.get('economics_settlement'), dict) else {}
    record = settlement.get('cost_record') if isinstance(settlement.get('cost_record'), dict) else {}
    recorded_llm = _dec(record.get('llm_known_usd'))
    reconciliation = {'ledger_llm_cost_usd': ledger_cost, 'cost_record_llm_known_usd': recorded_llm,
                      'source': SRC_COST_RECORD,
                      'differs': (ledger_cost['value'] is not None and recorded_llm is not None
                                  and abs(ledger_cost['value'] - recorded_llm) > Decimal('0.000001'))}

    return {
        'build_id': build.get('id'), 'status': build.get('status'),
        'repair_rounds': {'value': rounds_value, 'source': rounds_source, 'stop_reason': evidence.get('repair_stop_reason') or NOT_RECORDED},
        'wall_seconds': wall,
        'verification': {'runs': verification['runs'], 'seconds': _seconds(verification['ms'])},
        'stages': stages,
        'repair_round_detail': {str(k): {'calls': v['calls'], 'cost_usd': v['cost'].out(SRC_REPORTED + ' / ' + SRC_METERED),
                                         'seconds': _seconds(v['ms'])} for k, v in sorted(repair_rounds.items())},
        'top_spenders': _top(stages),
        'reconciliation': reconciliation,
        'gaps': gaps,
    }


def _seconds(ms: _Acc) -> dict:
    v = ms.out(SRC_LATENCY)
    if v['value'] is not None:
        v = dict(v, value=Decimal(v['value']) / Decimal(1000))
    return v


def _ledger_llm_cost(stages: dict) -> dict:
    total, known, of = Decimal('0'), 0, 0
    for name, s in stages.items():
        if name == 'images':
            continue
        c = s['cost_usd']
        of += c['of']
        known += c['known']
        total += c['value'] or Decimal('0')
    return _val(total, known, of, 'sum of the model-call stages above')


def _top(stages: dict) -> list[dict]:
    """The stages that spent the most KNOWN dollars. A stage with no recorded cost cannot be ranked and is not guessed into it."""
    ranked = [(name, s['cost_usd']) for name, s in stages.items() if s['cost_usd']['value'] is not None]
    ranked.sort(key=lambda item: (-item[1]['value'], item[0]))
    return [{'stage': name, 'cost_usd': c['value'], 'partial': c['known'] < c['of'], 'source': c['source']}
            for name, c in ranked[:TOP_N]]


# ---------------------------------------------------------------------------------------------------- rendering

def _fmt(v: dict, kind: str) -> str:
    if v is None or v.get('value') is None:
        return NOT_RECORDED
    value = v['value']
    text = (f'{value:,}' if kind == 'int' else (f'${Decimal(value):.6f}' if kind == 'usd' else f'{Decimal(value):.1f}s'))
    if 'known' in v and 0 < v['known'] < v['of']:
        text += f' (partial: {v["known"]} of {v["of"]} calls)'
    return text


def render_text(profile: dict) -> str:
    out = [f'build {profile["build_id"] or NOT_RECORDED}  status={profile["status"] or NOT_RECORDED}']
    r = profile['repair_rounds']
    out.append(f'repair rounds: {NOT_RECORDED if r["value"] is None else r["value"]} [{r["source"]}]  stop reason: {r["stop_reason"]}')
    w = profile['wall_seconds']
    out.append('whole-build wall time: ' + (NOT_RECORDED if not w else f'{Decimal(w["value"]):.1f}s [{w["source"]}]'))
    out.append(f'verification runs: {profile["verification"]["runs"]}, seconds: {_fmt(profile["verification"]["seconds"], "sec")} [{SRC_LATENCY}]')
    out.append('')
    out.append('per stage (calls | input tokens | output tokens | USD | provider-call seconds):')
    for name, s in profile['stages'].items():
        out.append(f'  {name}: calls={s["calls"]} (of which continuations={s["continuation_calls"]})')
        out.append(f'    input_tokens={_fmt(s["input_tokens"], "int")} [{s["input_tokens"]["source"]}]')
        out.append(f'    output_tokens={_fmt(s["output_tokens"], "int")} [{s["output_tokens"]["source"]}]')
        out.append(f'    usd={_fmt(s["cost_usd"], "usd")} [{s["cost_usd"]["source"]}]')
        out.append(f'    seconds={_fmt(s["seconds"], "sec")} [{s["seconds"]["source"]}]')
        if s['rounds'] is not None:
            out.append(f'    repair rounds with a repair call={s["rounds"]} [task_attempts order: verification runs before each repair call]')
    if profile['repair_round_detail']:
        out.append('')
        out.append('repair calls per round:')
        for rnd, d in profile['repair_round_detail'].items():
            out.append(f'  round {rnd}: calls={d["calls"]} usd={_fmt(d["cost_usd"], "usd")} seconds={_fmt(d["seconds"], "sec")}')
    out.append('')
    out.append(f'top {TOP_N} spenders (known USD only):')
    if not profile['top_spenders']:
        out.append(f'  {NOT_RECORDED}')
    for i, t in enumerate(profile['top_spenders'], 1):
        out.append(f'  {i}. {t["stage"]}: ${Decimal(t["cost_usd"]):.6f}{" (partial)" if t["partial"] else ""} [{t["source"]}]')
    rec = profile['reconciliation']
    out.append('')
    out.append(f'cross-check: ledger model-call cost {_fmt(rec["ledger_llm_cost_usd"], "usd")} vs {rec["source"]} '
               f'{NOT_RECORDED if rec["cost_record_llm_known_usd"] is None else "$" + format(Decimal(rec["cost_record_llm_known_usd"]), ".6f")}'
               + ('  ** DIFFERS **' if rec['differs'] else ''))
    out.append('')
    out.append('gaps (not measurable, or not recorded for this build):')
    out.extend(f'  - {g}' for g in profile['gaps'])
    return '\n'.join(out)
