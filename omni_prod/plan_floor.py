"""The behavioural acceptance plan verified in round 0 is a floor for every repair round (founder 2026-11-02 01:18,
direction b).

bld_96ab03c880f24b3a98065bf29eed11c3 and bld_99ea49dfc6c843aabc90bb8cccbcc1d7: in round 1 the repairer returned a
.omni/project.json without the "web_saas_acceptance" block (1063 B -> 341 B), and it stayed that way to the end. The
plan is what the behaviour check runs; a repair that removes a step (for example "POST a score of 2.9 -> 400") makes
the product easier to pass instead of fixing it.

A repair round may ADD steps, kinds or ids. When it removes or changes any step that was in the round-0 plan, drops a
required kind, or deletes the block, the round-0 block is put back -- the rest of the round's changes (code, tests,
the rest of the manifest) are kept -- and the repairer is told so on the next round (REPAIR_PLAN_WEAKENED).

One change is not a weakening (2026-12-17, the repairer's own instruction in autonomous_agents says to make it): a step
of the round-0 plan that wrote a fixed calendar date (it goes stale, and the app rightly refuses a past date) may be
rewritten with a placeholder in that place -- on the SAME SIDE of today: a past date becomes ${today} or ${date_minus_N}, a
future date ${date_plus_N}, today ${today}. Everything else in the step must be the same text: method, path, expect_status,
every other value, and every placeholder the round-0 step already had (it stays that exact placeholder). A fixed date for
another fixed date, a placeholder pinned to a date, a date moved across today (a past-date check turned into a future one)
and a run of digits that merely looks like a date (ref-12345-67-89012) are restored like any other change.
"""
from __future__ import annotations

import datetime
import json
import re

PLAN_PATH = '.omni/project.json'
PLAN_KEY = 'web_saas_acceptance'
PLAN_WEAKENED_ID = 'REPAIR_PLAN_WEAKENED'


def _manifest(repository: dict[str, str]) -> dict | None:
    try:
        data = json.loads(repository.get(PLAN_PATH) or '')
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def plan_block(repository: dict[str, str]):
    """The plan block of a repository, or None (no manifest, unparseable, or no plan)."""
    data = _manifest(repository)
    block = data.get(PLAN_KEY) if data else None
    return block if isinstance(block, dict) else None


def _steps(block) -> list:
    out = []
    for persona in (block or {}).get('personas') or []:
        if isinstance(persona, dict):
            out.extend(s for s in persona.get('steps') or [] if isinstance(s, dict))
    return out


def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


_DATE_TOKEN = re.compile(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)|\$\{(?:today|date_plus_\d{1,4}|date_minus_\d{1,4})\}')
_PLACEHOLDER = re.compile(r'\$\{(today|date_plus_\d{1,4}|date_minus_\d{1,4})\}$')


def _today() -> datetime.date:
    return datetime.date.today()


def _same_side(fixed: str, placeholder: str) -> bool:
    """May the fixed date `fixed` be written as `placeholder`: a past date as today / date_minus_N, a future date as
    date_plus_N, today as today (or the zero offsets)? An unreadable date (2026-13-45) is never rewritten."""
    m = _PLACEHOLDER.match(placeholder)
    try:
        delta = (datetime.date.fromisoformat(fixed) - _today()).days
    except ValueError:
        return False
    if not m:
        return False
    kind = m.group(1)
    if delta < 0:
        return kind == 'today' or kind.startswith('date_minus_')
    if delta > 0:
        return kind.startswith('date_plus_')
    return kind == 'today' or kind in ('date_plus_0', 'date_minus_0')


def _dated_equal(floor: str, candidate: str) -> bool:
    """The same step text, except that fixed dates of the floor may be placeholders of the candidate (see _same_side)."""
    fixed, new = _DATE_TOKEN.split(floor), _DATE_TOKEN.split(candidate)
    ft, nt = _DATE_TOKEN.findall(floor), _DATE_TOKEN.findall(candidate)
    if fixed != new or len(ft) != len(nt):
        return False
    return all(f == n or (not f.startswith('$') and n.startswith('$') and _same_side(f, n)) for f, n in zip(ft, nt))


def weakened(floor, candidate_block) -> list[str]:
    """What the candidate lost against the floor, as short labels ([] = nothing lost)."""
    if not floor:
        return []
    if not isinstance(candidate_block, dict):
        return ['the whole web_saas_acceptance block']
    lost = []
    mine = [_canon(s) for s in _steps(candidate_block)]
    have = set(mine)
    for step in _steps(floor):
        canon = _canon(step)
        if canon not in have and not any(_dated_equal(canon, c) for c in mine):
            lost.append(f"step {step.get('id', '?')} ({step.get('method', '')} {step.get('path', '')} -> "
                        f"{step.get('expect_status', '')})".replace('  ', ' '))
    kinds = set(candidate_block.get('required_kinds') or [])
    lost += [f'required kind {k}' for k in floor.get('required_kinds') or [] if k not in kinds]
    if floor.get('product_family') != candidate_block.get('product_family'):
        lost.append('product_family')
    return lost


def enforce(candidate: dict[str, str], floor, reference: dict[str, str] | None = None) -> tuple[dict[str, str], list[str]]:
    """Put the floor back if the candidate weakened it; returns (repository to verify, what was lost).
    `reference` is the repository the repair started from: when the restored manifest is the same document as its
    manifest, its exact text is used, so a repair that only cut the plan leaves the repository byte-identical (and
    the loop's fingerprint check stops it instead of paying for the same state again)."""
    lost = weakened(floor, plan_block(candidate))
    if not lost:
        return candidate, []
    data = _manifest(candidate)
    if data is None:
        return candidate, []      # no parseable manifest: the manifest checks fail the round on their own
    data[PLAN_KEY] = floor
    restored = dict(candidate)
    restored[PLAN_PATH] = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    if reference is not None and _manifest(reference) == data:
        restored[PLAN_PATH] = reference[PLAN_PATH]
    return restored, lost


def note(lost: list[str]) -> dict:
    return {'acceptance_id': PLAN_WEAKENED_ID,
            'message': 'your previous change removed or weakened the behavioural acceptance plan '
                       f'({PLAN_PATH}, {PLAN_KEY}); the original plan was put back and the product is checked '
                       'against it. Do not remove or change its steps (the one change that stays: a fixed calendar date written as '
                       '${today} or ${date_plus_N}) -- fix the application so it passes them',
            'evidence': 'removed or changed: ' + '; '.join(lost)[:600]}


PLAN_EDIT_REFUSED_ID = 'REPAIR_PLAN_EDIT_REFUSED'


def refused_note(lost: list[str]) -> dict:
    """The repair's ONLY change was to the plan, and all of it was put back (9 production builds, 2026-11-08..17: the
    repairer cut "data_delete" from a content site's required kinds, the guard restored it, the repository was
    unchanged, and the loop stopped as "no progress" without ever telling the repairer why)."""
    return {'acceptance_id': PLAN_EDIT_REFUSED_ID,
            'message': 'Your whole answer was one change to the behavioural acceptance plan '
                       f'({PLAN_PATH}, {PLAN_KEY}), and it was refused: the plan is the floor this product is checked '
                       'against, so the original plan was put back. Nothing else changed, so nothing was checked. Do '
                       'not edit the plan again -- change the application code so that it passes every step and kind '
                       'listed below. A second plan-only answer stops the repair.',
            'evidence': 'refused (put back): ' + '; '.join(lost)[:600]}
