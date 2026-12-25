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


# A gate that ran is no effect (law 4). What a gate found and the delivered version no longer has, is. One finding belongs to
# one skill, by the gate's own name for it: (where RoundEvidence keeps the gate's result, the screen, the kinds of finding).
# Not here, because nothing stored would show it: `browser_acceptance_test` (the whole of the browser rows below, so the same
# finding twice), `touch_target_test` (advisory: no repair is asked for), `table_generation` (APP_DESIGN keeps its last result
# only, and it warns) and `repair_verification` (it is the comparison itself and has no finding of its own).
GATE_SKILLS: dict[str, tuple] = {
    'page_load_test': ('preview_smoke', None, None),
    'click_test': ('browser_check', None, ('dead_form',)),
    'form_test': ('browser_check', None, ('feedback_disappears',)),
    'javascript_error_detection': ('browser_check', None, ('page_error',)),
    'network_error_detection': ('browser_check', None, ('server_error',)),
    'mobile_view_test': ('visual_qa', 'mobile', None),
    'desktop_view_test': ('visual_qa', 'desktop', None),
}


def _gate_found(source: str, screen: str | None, kinds: tuple | None, result) -> set | None:
    """The kinds of finding of this skill that failed the round, or None: the gate reached no verdict in it."""
    if not isinstance(result, dict):
        return None
    status = result.get('status')
    if source == 'preview_smoke':
        if status == 'PASS':
            return set()
        # 'could not run' is the sandbox's failure, not the product's
        return {'not_previewable'} if status == 'FAIL' and not str(result.get('reason') or '').startswith('could not run') else None
    if source == 'browser_check':
        found = {f.get('kind') for f in result.get('findings') or ()} & set(kinds)
        return found if status in ('passed', 'failed') else None
    shown = (result.get('viewports') or {}).get(screen) or {}
    if status not in ('PASS', 'FINDINGS', 'FAIL') or shown.get('status') not in ('PASS', 'FINDINGS'):
        return None
    return {f.get('kind') for f in shown.get('findings') or ()} & set(result.get('enforced_rules') or ())


def _built_on(rounds: list[dict], kept: int) -> list[dict]:
    """The rounds the delivered version was certainly built on. A discarded candidate is thrown away, and a discard also sends
    the loop back to its best version: an adopted candidate before one may have been left behind, so it does not count."""
    back = [r['round'] for r in rounds if r.get('decision') == 'discarded' and r['round'] < kept]
    return [r for r in rounds if r['round'] < kept and (
        r.get('decision') == 'initial' or (r.get('decision') == 'adopted' and not any(b > r['round'] for b in back)))]


def gate_effects(rounds: Iterable[dict], kept: int | None) -> tuple[dict[str, str], list[dict]]:
    """({skill: status}, the cleared findings) from the rounds of worker_tasks.RoundEvidence ({'round', 'decision', 'evidence'})
    and the number of the round whose version was delivered (None: no round recorded it)."""
    rounds = sorted((r for r in rounds if isinstance(r, dict) and isinstance(r.get('round'), int)), key=lambda r: r['round'])
    last = next((r for r in rounds if r['round'] == kept), None)
    out, cleared = {}, []
    for skill, gate in GATE_SKILLS.items():
        verdict = lambda r: _gate_found(*gate, (r.get('evidence') or {}).get(gate[0]))
        now = verdict(last) if last else None
        before = [(r['round'], kind) for r in (_built_on(rounds, kept) if last else rounds) for kind in sorted(verdict(r) or ())]
        if now or (now is None and before):
            out[skill] = FINDING_OPEN                  # still there, or the gate did not judge the delivered version
        elif before:
            out[skill] = FINDING_CLEARED
            cleared += [{'skill': skill, 'finding': kind, 'found_in_round': n, 'gone_in_round': kept} for n, kind in before]
        elif now is not None or any(verdict(r) is not None for r in rounds):
            out[skill] = CHECKS_RAN_CLEAN
        else:
            out[skill] = NOT_RUN
    return out, cleared


def split_applied(reviews: Iterable[dict], skills: list[dict]) -> dict:
    """Evidence block: the skills that ran, the skills that are guidance only or not run, and each one's status."""
    effects = skill_effects(reviews, skills)
    return {'skills_applied': [s for s in skills if effects[s['key']] in EXECUTED],
            'skills_not_executed': [{**s, 'status': effects[s['key']]} for s in skills if effects[s['key']] not in EXECUTED],
            'skills_effect': effects}
