"""What a skill really did in a build (law 4): derived from the build's own review rounds, never from the registry.

`skills_runtime.registered_skills()` lists every skill whose guidance exists. This module reads the stored evidence
(`product_review[].skill_execution` and `.findings`) and says, per skill, one of:

  NOT_RUN             no review round recorded the skill (the review never ran, or ran before the record existed)
  GUIDANCE_ONLY       the review recorded it, but no check of it ran: it has none (it is prompt text), or its checks had
                      nothing to judge (NOT_JUDGED, e.g. a page check on a product with no page)
  CHECKS_RAN_CLEAN    its static checks completed in every round and found nothing
  FINDING_CLEARED     a check found something in an earlier round, and in the LAST round that completed the skill's
                      checks the same check ran again and the skill has no static finding (the repair loop acted; the
                      build shows the effect, not that the skill's text caused it). A finding that moved to another
                      file is not cleared: the skill still has a finding.
  FINDING_OPEN        the skill has a static finding in the last round that completed its checks, or the check that found
                      it did not run again: a check that did not run clears nothing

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
# A registry may call a skill CONNECTED only from stored builds: its checks completed in this many, and at least one of
# them cleared a finding (docs/design/agents-skills-single-source.md, section 4.2; the owner may change the number).
CONNECTED_MIN_BUILDS = 3


def completed(record: dict) -> bool:
    """Did this round really run the skill's checks? The one definition of "ran" for the review, the build and the registry."""
    return record.get('status') == 'STATIC_CHECKS_COMPLETED'


def _judged(record: dict) -> set:
    return {c.get('probe') for c in record.get('checks') or () if c.get('status') in ('FINDINGS', 'NO_FINDINGS')}


def connected_skills(builds: Iterable[tuple]) -> set[str]:
    """The skills that stored builds show running and changing a result. `builds` are the rows of
    scripts/skill_effect_aggregate.py: (kind, skill, status, number of builds), which leaves out the nightly self-test
    and internal QA builds and keeps the owner's own builds."""
    ran: dict[str, int] = {}
    cleared = set()
    for _kind, skill, status, count in builds:
        if status in EXECUTED and count > 0:
            ran[skill] = ran.get(skill, 0) + count
            if status == FINDING_CLEARED:
                cleared.add(skill)
    return {skill for skill in cleared if ran[skill] >= CONNECTED_MIN_BUILDS}


def skill_effects(reviews: Iterable[dict], skills: Iterable[dict]) -> dict[str, str]:
    """{skill key: status} for every skill in `skills` (dicts with a 'key'), from the build's review rounds."""
    rounds = [r for r in (reviews or ()) if isinstance(r, dict)]
    out: dict[str, str] = {}
    for skill in skills:
        key = skill['key']
        records = [(rec, r) for r in rounds for rec in (r.get('skill_execution') or ()) if rec.get('key') == key]
        if not records:
            out[key] = NOT_RUN
            continue
        ran = [(rec, r) for rec, r in records if completed(rec)]
        if not ran:
            out[key] = GUIDANCE_ONLY
            continue
        per_round = [[f for f in (r.get('findings') or ()) if f.get('skill') == key and f.get('source') == 'static']
                     for _rec, r in ran]
        found_by = {f['probe'] for found in per_round for f in found if f.get('probe')}
        if not any(per_round):
            out[key] = CHECKS_RAN_CLEAN
        elif per_round[-1] or not found_by <= _judged(ran[-1][0]):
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
