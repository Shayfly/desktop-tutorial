"""What a skill really did in a build (law 4): derived from the build's own review rounds, never from the registry.

`skills_runtime.applied_skills()` lists every skill whose guidance exists. This module reads the stored evidence
(`product_review[].skill_execution` and `.findings`) and says, per skill, one of:

  NOT_RUN             no review round recorded the skill (the review never ran, or ran before the record existed)
  GUIDANCE_ONLY       the review recorded it, but it has no executable check: it is prompt text, nothing was run
  CHECKS_RAN_CLEAN    its static checks completed in every round and found nothing
  FINDING_CLEARED     a check found something in an earlier round and the LAST recorded round has no static finding of
                      that skill (the repair loop acted; the build shows the effect, not that the skill's text caused
                      it). A finding that moved to another file is not cleared: the skill still has a finding.
  FINDING_OPEN        the skill still has a static finding in the last recorded round

Only FINDING_CLEARED says the delivered result changed after a skill's finding. FINDING_OPEN says its check ran and
the finding is still in the result: the skill ran, but nothing shows it changed what was delivered. CHECKS_RAN_CLEAN
means "ran", not "ran and affected": all three are in `skills_applied` (the skill was executed), and only one is an
effect; read `skills_effect` for the difference.
"""
from __future__ import annotations

from typing import Iterable

NOT_RUN, GUIDANCE_ONLY, CHECKS_RAN_CLEAN, FINDING_CLEARED, FINDING_OPEN = (
    'NOT_RUN', 'GUIDANCE_ONLY', 'CHECKS_RAN_CLEAN', 'FINDING_CLEARED', 'FINDING_OPEN')
EXECUTED = (CHECKS_RAN_CLEAN, FINDING_CLEARED, FINDING_OPEN)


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
        per_round = [[f for f in (r.get('findings') or ())
                      if f.get('skill') == key and f.get('source') == 'static'] for r in rounds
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
