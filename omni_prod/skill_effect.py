"""What a skill really did in a build (law 4): derived from the build's own review rounds, never from the registry.

`skills_runtime.applied_skills()` lists every skill whose guidance exists. This module reads the stored evidence
(`product_review[].skill_execution` and `.findings`) and says, per skill, one of:

  NOT_RUN             no review round recorded the skill (the review never ran, or ran before the record existed)
  GUIDANCE_ONLY       the review recorded it, but it has no executable check: it is prompt text, nothing was run
  CHECKS_RAN_CLEAN    its static checks completed in every round and found nothing
  FINDING_CLEARED     a check found something in a round and the next recorded round no longer had it (the repair
                      loop acted; the build shows the effect, not that the skill's text caused it)
  FINDING_OPEN        a check's finding is still present in the last recorded round

Only the last two say a skill changed the delivered result. "Cleared" is measured by (skill, file) across rounds, the
same key product_review uses to converge findings.
"""
from __future__ import annotations

from typing import Iterable

NOT_RUN, GUIDANCE_ONLY, CHECKS_RAN_CLEAN, FINDING_CLEARED, FINDING_OPEN = (
    'NOT_RUN', 'GUIDANCE_ONLY', 'CHECKS_RAN_CLEAN', 'FINDING_CLEARED', 'FINDING_OPEN')
EXECUTED = (CHECKS_RAN_CLEAN, FINDING_CLEARED, FINDING_OPEN)


def _file(finding: dict) -> str:
    return str(finding.get('file', '')).split(':')[0]


def skill_effects(reviews: Iterable[dict], skills: Iterable[dict]) -> dict[str, str]:
    """{skill key: status} for every skill in `skills` (dicts with a 'key'), from the build's review rounds."""
    rounds = [r for r in (reviews or ()) if isinstance(r, dict)]
    out: dict[str, str] = {}
    for skill in skills:
        key = skill['key']
        records = [rec for r in rounds for rec in (r.get('skill_execution') or ()) if rec.get('key') == key]
        if not records:
            out[key] = NOT_RUN
            continue
        if not any(rec.get('status') == 'STATIC_CHECKS_COMPLETED' for rec in records):
            out[key] = GUIDANCE_ONLY
            continue
        per_round = [{_file(f) for f in (r.get('findings') or ())
                      if f.get('skill') == key and f.get('source') == 'static'} for r in rounds
                     if any(rec.get('key') == key for rec in (r.get('skill_execution') or ()))]
        if not any(per_round):
            out[key] = CHECKS_RAN_CLEAN
        elif per_round[-1]:
            out[key] = FINDING_OPEN
        else:
            out[key] = FINDING_CLEARED
    return out


def split_applied(reviews: Iterable[dict], skills: list[dict]) -> dict:
    """Evidence block: the skills that ran, the skills that are guidance only or not run, and each one's status."""
    effects = skill_effects(reviews, skills)
    return {'skills_applied': [s for s in skills if effects[s['key']] in EXECUTED],
            'skills_not_executed': [{**s, 'status': effects[s['key']]} for s in skills if effects[s['key']] not in EXECUTED],
            'skills_effect': effects}
