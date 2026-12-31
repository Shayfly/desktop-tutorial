"""The website engine's estimate, and what each agent and skill did in a build (docs/design/site-engine.md, package P4).

ESTIMATE. One line on the owner's account before he approves a build of the engine: dollars and minutes, with their basis. Until
MEASURED_MIN builds are measured the only honest figures are the bounds that stop a build; after that, the median and the maximum of
the measured ones. An unknown price is never a 0: a trial with no full cost or no time is not a measurement.

The measured builds are the lines of LEDGER, written by scripts/site_engine_trial.py and read from the deployed main (CLAUDE.md
section 4: a global number comes from one global place).

EFFECTS (section 8; AGENTS laws 3 and 4). effects() derives, from the records the build itself wrote, two facts per agent and skill:
did it run, and did it change the result. `changed` is True only when the record shows an adopted change, False when it shows there
was none, and None when this record cannot show it either way.
"""
from __future__ import annotations

import json
import math
import statistics
from decimal import Decimal, InvalidOperation
from pathlib import Path

LEDGER = Path(__file__).with_name('engine_trials.jsonl')
MEASURED_MIN = 3


# ---- the estimate ------------------------------------------------------------------------------------------------------------
def _number(value) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = Decimal(str(value))
    except InvalidOperation:
        return None
    return out if out.is_finite() and out > 0 else None


def history(path: Path | None = None) -> list[dict]:
    """[{build_id, cost_usd, minutes}] of the measured builds: each build once, only with BOTH a full cost and a time."""
    path = path or LEDGER
    if not path.exists():
        return []
    found = {}
    for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            build_id = row['build_id']
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError(f'{path.name} line {n} cannot be read: {type(exc).__name__}') from exc
        cost, minutes = _number(row.get('cost_usd')), _number(row.get('minutes'))
        if cost is not None and minutes is not None and row.get('status') == 'succeeded':
            found[build_id] = {'build_id': build_id, 'cost_usd': cost, 'minutes': minutes}
    return list(found.values())


# one build of the engine as docs/design/site-engine.md section 10 estimates it; never measured, and said as an estimate
EXPECTED_USD, EXPECTED_MINUTES = (3, 9), (20, 45)


def bounds() -> dict:
    """The bounds that stop a build of the engine: what is known before anything was measured."""
    from .. import pricing, queueing, site_art
    return {'models_usd': pricing.FOUNDER_SAFETY_BUILD_USD, 'pictures_usd': site_art.MAX_BUILD_USD,
            'minutes': queueing.OWNER_BUILD_CEILING_SECONDS // 60}


def estimate(measured: list[dict] | None = None) -> dict:
    measured = history() if measured is None else measured
    if len(measured) < MEASURED_MIN:
        b = bounds()
        return {'basis': 'caps', 'builds': len(measured), 'usd': [None, b['models_usd'] + b['pictures_usd']],
                'minutes': [None, b['minutes']], 'parts': b}
    costs, minutes = [m['cost_usd'] for m in measured], [m['minutes'] for m in measured]
    return {'basis': 'measured', 'builds': len(measured), 'usd': [statistics.median(costs), max(costs)],
            'minutes': [math.ceil(statistics.median(minutes)), math.ceil(max(minutes))]}


def _usd(value: Decimal) -> str:
    return str(Decimal(value).quantize(Decimal('0.01'))).rstrip('0').rstrip('.')


def line(found: dict, lang: str) -> str:
    lg = lang if lang in ('he', 'ar') else 'en'
    (low, high), (m_low, m_high) = found['usd'], found['minutes']
    if found['basis'] == 'caps':
        p = found['parts']
        text = {'he': 'גבול עליון: עד {usd} דולר ועד {min} דקות. אלה התקרות שעוצרות בנייה (מודלים עד {models} דולר, תמונות עד {pics} '
                      'דולר), לא המחיר. טווח צפוי: {low} עד {high} דולר ו-{m_low} עד {m_high} דקות. זו הערכה מהתכנון ולא מדידה: עדיין לא '
                      'נמדדו {need} בניות כאלה.',
                'en': 'Upper limit: up to {usd} dollars and up to {min} minutes. These are the limits that stop a build (models up to '
                      '{models} dollars, pictures up to {pics}), not the price. Expected: {low} to {high} dollars and {m_low} to '
                      '{m_high} minutes. That is an estimate from the design, not a measurement: {need} such builds are not measured yet.',
                'ar': 'الحد الأعلى: حتى {usd} دولار وحتى {min} دقيقة. هذه هي الحدود التي توقف البناء (النماذج حتى {models}، الصور حتى '
                      '{pics})، وليست السعر. المتوقع: من {low} إلى {high} دولار ومن {m_low} إلى {m_high} دقيقة. هذا تقدير من التصميم '
                      'وليس قياسا: لم تُقَس بعد {need} عمليات بناء مماثلة.'}
        (low, high_), (m_low_, m_high_) = EXPECTED_USD, EXPECTED_MINUTES
        return text[lg].format(usd=_usd(high), min=m_high, models=_usd(p['models_usd']), pics=_usd(p['pictures_usd']),
                               need=MEASURED_MIN, low=low, high=high_, m_low=m_low_, m_high=m_high_)
    text = {'he': 'הערכה: בין {low} ל-{high} דולר ובין {m_low} ל-{m_high} דקות (החציון והמקסימום של {n} בניות שנמדדו).',
            'en': 'Estimate: between {low} and {high} dollars and {m_low} to {m_high} minutes (median and maximum of {n} measured '
                  'builds).',
            'ar': 'تقدير: بين {low} و{high} دولار وبين {m_low} و{m_high} دقيقة (الوسيط والحد الأقصى لـ {n} عمليات بناء مقاسة).'}
    return text[lg].format(low=_usd(low), high=_usd(high), m_low=m_low, m_high=m_high, n=found['builds'])


def line_for(brief, account_id, lang: str) -> str | None:
    """The estimate line of the budget step, for the owner's build of the engine (the free page); None for any other."""
    from . import reading
    if not reading.on(account_id):
        return None
    found = reading.plan_of_brief(brief)
    if found is None or found.mechanism != reading.FREE_PAGE:
        return None
    if found.free_pages:            # a site of several pages: its own list and figures, then the limits that stop a build
        from . import free_pages
        return free_pages.estimate_line(found.free_pages, lang) + ' ' + line(estimate(), lang)
    return line(estimate(), lang)


# ---- the effects -------------------------------------------------------------------------------------------------------------
def _row(who: str, ran: bool, changed, basis: str) -> dict:
    return {'who': who, 'ran': ran, 'changed': changed, 'basis': basis}


def _director(record: dict) -> dict:
    crew = record.get('crew') or {}
    if crew.get('status') != 'applied':
        return _row('art_director', False, False, f'crew status: {crew.get("status") or "no record"}')
    if not crew.get('gate_relocked'):
        return _row('art_director', True, False, 'the gate was not locked to the brief: nothing holds the page to it')
    if crew.get('contract') == record.get('contract'):
        return _row('art_director', True, False, "the brief's design contract equals the table's starting point")
    return _row('art_director', True, True, f'the gate holds the page to the brief\'s contract {crew.get("contract")}, '
                                            f'not the table\'s {record.get("contract")}')


def _pictures(art: dict | None, check: dict | None, planned: int | None) -> dict:
    """`check` is the last run of the engine's per-picture check (a4.EngineAssetExecutor); `planned` how many pictures it looked for."""
    asked = len((art or {}).get('images') or ())
    if not asked:
        return _row('picture_plan', False, False, 'no picture was made')
    if not check or not planned:
        return _row('picture_plan', True, None, f'{asked} pictures made; the per-picture check did not run, so whether the page shows '
                                                f'them at their places is not in this record')
    off = len({p['id'] for p in check.get('problems') or ()})
    return _row('picture_plan', True, planned > off, f'the last page checked shows {planned - off} of {planned} pictures at their '
                                                     f'planned places')


def _tools(tools_record: dict | None) -> dict:
    calls = [t for t in (tools_record or {}).get('tools') or () if t.get('tool') in ('run', 'look')]
    if not calls:
        return _row('writer_tools', False, False, 'no run or look call')
    runs = [t for t in calls if t.get('tool') == 'run' and isinstance(t.get('failure_count'), int)]
    for i, first in enumerate(runs):
        for later in runs[i + 1:]:
            if later.get('version') != first.get('version') and later['failure_count'] < first['failure_count']:
                return _row('writer_tools', True, True, f'an edit after a run: {first["failure_count"]} findings, then '
                                                        f'{later["failure_count"]}')
    return _row('writer_tools', True, False, f'{len(calls)} calls; no later version had fewer findings')


def _key(finding: dict) -> tuple:
    return finding.get('brief_point'), ' '.join(str(finding.get('visible_text') or '').split())


def _reviewer(review: dict | None) -> dict:
    review = review or {}
    looks = review.get('looks') or []
    if not looks:
        return _row('crew_reviewer', False, False, f'no verdict: {review.get("status") or "no record"}')
    for i, returned in enumerate(review.get('returns') or ()):
        if returned.get('gates_passed') is not True or len(looks) <= i + 1:
            continue
        gone = {_key(f) for f in looks[i].get('findings') or ()} - {_key(f) for f in looks[i + 1].get('findings') or ()}
        if gone:
            return _row('crew_reviewer', True, True, f'return {i + 1} passed every gate and {len(gone)} findings are gone at '
                                                     f'the next look')
    return _row('crew_reviewer', True, False, f'{len(looks)} looks; no adopted revision removed a finding')


def _skills(reviews) -> list[dict]:
    from .. import skill_effect as SE
    keys = sorted({r['key'] for review in reviews or () if isinstance(review, dict)
                   for r in review.get('skill_execution') or () if r.get('key')})
    found = SE.skill_effects(reviews, [{'key': k} for k in keys])
    return [_row(f'skill:{k}', status in SE.EXECUTED, status == SE.FINDING_CLEARED, status) for k, status in found.items()]


def effects(site_route: dict, *, art: dict | None, tools: dict | None, reviews, check: dict | None = None,
            planned: int | None = None) -> list[dict]:
    crew = site_route.get('crew') or {}
    return [_director(site_route), _pictures(art, check, planned), _tools(tools), _reviewer(crew.get('review')), *_skills(reviews)]


def effects_of(core, site_route: dict) -> list[dict]:
    """effects() from a running engine's own records (site_content.report)."""
    from ..behavior_acceptance import find_in_chain
    from ..product_review import ProductReviewExecutor
    own = getattr(core, '__dict__', {})
    review = find_in_chain(own.get('executor'), ProductReviewExecutor)
    # the pictures the check looks for: the generated ones with a marker (a4.check_assets)
    planned = sum(1 for r in own.get('site_assets') or () if r.get('source') == 'generated' and r.get('marker'))
    return effects(site_route, art=own.get('site_art'), tools=own.get('codegen_tools'),
                   reviews=list(getattr(review, 'reviews', None) or []),
                   check=getattr(own.get('asset_id_check'), 'last_check', None), planned=planned)
