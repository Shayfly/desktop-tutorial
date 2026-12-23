"""Platform Capability Auditor (agent 47): computes every agent's and skill's
status from code, configuration and evidence -- never from a contract.

  BLOCKED               a named external blocker, or required configuration not observed
  NOT_IMPLEMENTED       no implementation, or it does not import
  IMPLEMENTED           implementation, no test evidence
  UNIT_TESTED           implementation + unit tests (+ stale real-server evidence, if any)
  INTEGRATION_TESTED    implementation + tests against real dependencies
  REAL_SERVER_VERIFIED  implementation + FRESH real-server evidence (a real run on
                        the deployed pre-staging system whose implementation files
                        are unchanged since the commit that ran -- digests in the lock)
  LIVE                  the same, but the run was in PRODUCTION (none exists yet)

A code change that touches an implementation file makes its evidence stale
immediately: the status drops until a new real run.

`python -m omni_prod.agent_os.audit --write` refreshes the evidence lock and
writes AGENT_OS_REGISTRY.json, docs/AGENT_OS_REGISTRY.md and the platform
matrices; CI checks they are current (no registry inflation can be committed).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from ..registry_audit import _importable, freshness, implementation_files, load_lock, refresh_lock
from .agents import AGENTS, GAPS
from .contracts import (BLOCKED, IMPLEMENTED, INTEGRATION_TESTED, LIVE, NOT_IMPLEMENTED, PRODUCTION_ENVS,
                        REAL_SERVER_VERIFIED, STATUSES, UNIT_TESTED, VERIFIED_STATUSES)
from .evidence import AT
from .skills import SKILLS

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_JSON = ROOT / 'AGENT_OS_REGISTRY.json'
REGISTRY_MD = ROOT / 'docs' / 'AGENT_OS_REGISTRY.md'
CROSSREF_MD = ROOT / 'docs' / 'SKILL_CROSSREF.md'
GUIDANCE_PREFIX = 'omni_prod.skills_runtime:'
OBSERVED_CONFIG = {
    # names observed on the build worker (deploy-worker notices); values never read
    'GEMINI_API_KEY', 'OMNI_MODEL_CATALOG_JSON', 'OMNI_SANDBOX_RUNNER_URL', 'OMNI_DATABASE_URL', 'OMNI_REDIS_URL',
    'OMNI_S3_ENDPOINT', 'OMNI_S3_BUCKET', 'OMNI_PREVIEW_DATA_ROOT',
}


def status_of(record, lock) -> dict:
    impl = tuple(record.implementation_location)
    if record.blocked_by:
        return {'status': BLOCKED, 'why': record.blocked_by, 'last_verified_at': None, 'last_verified_commit': None}
    if not impl or not all(_importable(t) for t in impl):
        missing = [t for t in impl if not _importable(t)]
        return {'status': NOT_IMPLEMENTED, 'why': ('does not import: ' + ', '.join(missing)) if missing else 'no implementation',
                'last_verified_at': None, 'last_verified_commit': None}
    if record.config and not all(c in OBSERVED_CONFIG for c in record.config):
        return {'status': BLOCKED, 'why': 'not configured on the worker: ' + ', '.join(c for c in record.config if c not in OBSERVED_CONFIG),
                'last_verified_at': None, 'last_verified_commit': None}
    if all(t.startswith(GUIDANCE_PREFIX) for t in impl):
        # Only an instruction to the generating model: nothing on the platform
        # checks that the product does it (G0 audit 2026-10-10).
        return {'status': IMPLEMENTED, 'why': 'model instruction only; no platform check verifies the result',
                'evidence': [], 'last_verified_at': None, 'last_verified_commit': None}
    files = implementation_files(impl)
    fresh, stale = [], []
    for ev in record.evidence:
        if ev.kind != 'live':
            continue
        state, changed = freshness(ev, files, lock)
        (fresh if state == 'fresh' else stale).append((ev, changed))
    if fresh:
        ev = fresh[0][0]
        level = LIVE if any(e.env in PRODUCTION_ENVS for e, _ in fresh) else REAL_SERVER_VERIFIED
        return {'status': level, 'why': 'verified for: ' + '; '.join(dict.fromkeys(a for e, _ in fresh for a in e.asserts))[:400],
                'evidence': [e.ref for e, _ in fresh], 'last_verified_at': AT.get(ev.ref), 'last_verified_commit': ev.commit}
    integration = [e.ref for e in record.evidence if e.kind == 'integration']
    units = [e.ref for e in record.evidence if e.kind == 'unit']
    level = INTEGRATION_TESTED if integration else (UNIT_TESTED if units else IMPLEMENTED)
    if stale:
        changed = sorted({c for _, ch in stale for c in ch})
        return {'status': level, 'why': 'real-server evidence is stale; code changed since: ' + (', '.join(changed) or 'unknown'),
                'evidence': integration + units, 'stale_evidence': [e.ref for e, _ in stale],
                'last_verified_at': AT.get(stale[-1][0].ref), 'last_verified_commit': stale[-1][0].commit}
    why = {INTEGRATION_TESTED: 'integration tests', UNIT_TESTED: 'unit tests only', IMPLEMENTED: 'code exists; no evidence'}[level]
    return {'status': level, 'why': why, 'evidence': integration + units, 'last_verified_at': None, 'last_verified_commit': None}


def evidence_pairs() -> set[tuple[str, str]]:
    from .truth_matrix import PLATFORM
    pairs = set()
    for rec in (*AGENTS, *SKILLS, *PLATFORM.values()):
        for ev in rec.evidence:
            if ev.kind == 'live' and ev.commit and rec.implementation_location:
                pairs |= {(ev.commit, f) for f in implementation_files(rec.implementation_location)}
    return pairs


def audit(lock=None) -> dict:
    lock = load_lock() if lock is None else lock
    agents = []
    for a in AGENTS:
        st = status_of(a, lock)
        agents.append({'agent_key': a.agent_key, 'name': a.name, 'category': a.category, 'verifier': a.verifier,
                       'allowed_skills': list(a.allowed_skills), 'implementation_location': list(a.implementation_location),
                       'gap': GAPS.get(a.agent_key, ''), 'missing_contract_fields': a.missing_fields(), **st})
    skills = []
    for s in SKILLS:
        st = status_of(s, lock)
        skills.append({'skill_key': s.skill_key, 'category': s.category, 'primary_agent': s.primary_agent,
                       'verifier_agent': s.verifier_agent, 'implementation_location': list(s.implementation_location),
                       'gap': s.gap, 'missing_contract_fields': s.missing_fields(), **st})

    def counts(rows):
        out = {k: 0 for k in STATUSES}
        for r in rows:
            out[r['status']] += 1
        return out
    return {'agents': agents, 'skills': skills,
            'summary': {'agents_total': len(agents), 'agents': counts(agents),
                        'skills_total': len(skills), 'skills': counts(skills)}}


def skill_statuses() -> dict:
    return {r['skill_key']: r['status'] for r in audit()['skills']}


def inflation_findings(result: dict) -> list[str]:
    """Claims the auditor refuses: LIVE without live evidence, contracts with
    empty required fields, verifiers that do not exist, an agent verifying itself."""
    # One namespace: a verifier is an agent_key (V10 step 2 absorbed the three catalog names, agents.ABSORBED_VERIFIERS).
    keys = {a['agent_key'] for a in result['agents']}
    out = []
    for r in result['agents'] + result['skills']:
        name = r.get('agent_key') or r.get('skill_key')
        if r['status'] in VERIFIED_STATUSES and not r.get('evidence'):
            out.append(f"{name}: {r['status']} without evidence")
        if r['missing_contract_fields']:
            out.append(f"{name}: contract fields empty: {', '.join(r['missing_contract_fields'])}")
    for a in result['agents']:
        if a['verifier'] and a['verifier'] not in keys:
            out.append(f"{a['agent_key']}: unknown verifier {a['verifier']}")
        if a['verifier'] == a['agent_key']:
            out.append(f"{a['agent_key']}: verifies itself")
    for r in result['skills']:
        for field in ('primary_agent', 'verifier_agent'):
            if r[field] and r[field] not in keys:
                out.append(f"{r['skill_key']}: unknown {field} {r[field]}")
        if r['primary_agent'] and r['primary_agent'] == r['verifier_agent']:
            out.append(f"{r['skill_key']}: verified by its own primary agent {r['primary_agent']}")
    return out


def skill_permission_report(result: dict) -> dict:
    """Findings, not failures (V10 step 2): skills that no agent may use, and skills whose taxonomy owner
    (`primary_agent`) does not list them in `allowed_skills`. `allowed_skills` is the permission the runtime
    enforces; `primary_agent` is taxonomy. Neither is derived from the other, and this report changes neither."""
    allowed = {a['agent_key']: set(a['allowed_skills']) for a in result['agents']}
    anyone = set().union(*allowed.values())
    lacks = sorted(r['skill_key'] for r in result['skills'] if r['skill_key'] not in allowed.get(r['primary_agent'], ()))
    return {'primary_agent_lacks_permission': lacks,
            'allowed_to_no_agent': sorted(k for k in lacks if k not in anyone),
            'allowed_only_to_another_agent': sorted(k for k in lacks if k in anyone)}


def markdown(result: dict) -> str:
    s = result['summary']
    lines = ['# Agent OS / Skills OS registry (computed)', '',
             '> Generated by `python -m omni_prod.agent_os.audit --write`. Status = code + configuration + fresh evidence;',
             '> REAL_SERVER_VERIFIED only with a real run on the deployed pre-staging system whose code is unchanged since;',
             '> LIVE only with such a run in production (none exists yet). Do not edit by hand.', '',
             f"Agents: {s['agents_total']} — " + ', '.join(f'{k} {v}' for k, v in s['agents'].items()),
             f"Skills: {s['skills_total']} — " + ', '.join(f'{k} {v}' for k, v in s['skills'].items()), '',
             '## Agents', '', '| Agent | Category | Status | Verifier | Why / evidence | Gap |', '|---|---|---|---|---|---|']
    for a in result['agents']:
        lines.append(f"| {a['name']} (`{a['agent_key']}`) | {a['category']} | **{a['status']}** | {a['verifier'] or 'founder'} | "
                     f"{a['why'][:180]}{(' — ' + ', '.join(a.get('evidence') or [])[:120]) if a.get('evidence') else ''} | {a['gap']} |")
    lines += ['', '## Skills', '', '| Skill | Category | Status | Primary agent | Why | Gap |', '|---|---|---|---|---|---|']
    for k in result['skills']:
        lines.append(f"| `{k['skill_key']}` | {k['category']} | **{k['status']}** | {k['primary_agent']} | {k['why'][:140]} | {k['gap']} |")
    return '\n'.join(lines) + '\n'


def runtime_skill_symbols() -> list[str]:
    """Every runtime prompt skill (a `Skill` of skills_runtime) and every gate unit (omni_prod/skill_units/*), as the
    implementation symbol an Agent OS skill would cite."""
    from .. import skills_runtime
    root = Path(__file__).resolve().parent.parent / 'skill_units'
    runtime = [f'omni_prod.skills_runtime:{n}' for n, v in vars(skills_runtime).items() if type(v).__name__ == 'Skill']
    units = [f'omni_prod.skill_units.{p.name}.probe:probe' for p in root.iterdir() if (p / 'manifest.json').is_file()]
    return sorted(runtime) + sorted(units)


def crossref_markdown(result: dict) -> str:
    """docs/SKILL_CROSSREF.md (V10 step 3): which Agent OS skill each other skill list's entry is. Generated."""
    from ..skill_catalog import CATALOG
    from .skills import UNLINKED
    status = {r['skill_key']: r['status'] for r in result['skills']}
    cited: dict[str, list[str]] = {}
    for r in result['skills']:
        for sym in r['implementation_location']:
            cited.setdefault(sym, []).append(r['skill_key'])
    lines = ['# Skill cross-reference (computed)', '',
             '> Generated by `python -m omni_prod.agent_os.audit --write` (V10 step 3, '
             'docs/design/agents-skills-single-source.md). Do not edit by hand. Agent OS (`agent_os/skills.py`, 427 '
             'skills) is the one skill list; this says which of its skills every entry of the other lists is.', '',
             f'## §9 catalog (`skill_catalog.py`, {len(CATALOG)} specs)', '',
             f"{sum(1 for c in CATALOG if c.skill_key)} name an Agent OS skill that cites the same code (or neither "
             f"cites any); {sum(1 for c in CATALOG if not c.skill_key)} name none, with the reason.", '',
             '| Spec | Agent OS skill | Agent OS status | Reason for none |', '|---|---|---|---|']
    lines += [f"| `{c.key}` | {('`' + c.skill_key + '`') if c.skill_key else '—'} | "
              f"{status.get(c.skill_key, '—')} | {c.skill_key_reason or ''} |" for c in CATALOG]
    syms = runtime_skill_symbols()
    lines += ['', f'## Runtime prompt skills and gate units ({len(syms)})', '',
              'Linked through an Agent OS `implementation_location` only where the link moves no status; the rest are '
              '`UNLINKED` in `agent_os/skills.py`, with the reason (step 9 of the design is the owner\'s).', '',
              '| Symbol | Agent OS skills | Reason unlinked |', '|---|---|---|']
    lines += [f"| `{sym}` | {', '.join('`' + k + '`' for k in cited.get(sym, ())) or '—'} | {UNLINKED.get(sym, '')} |"
              for sym in syms]
    return '\n'.join(lines) + '\n'


def write(result: dict, lock=None) -> None:
    REGISTRY_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str) + '\n', encoding='utf-8')
    REGISTRY_MD.write_text(markdown(result), encoding='utf-8')
    CROSSREF_MD.write_text(crossref_markdown(result), encoding='utf-8')
    from .meta import write_matrices
    write_matrices(result)
    from .truth_matrix import write as write_truth
    write_truth(result, load_lock() if lock is None else lock)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if '--write' in argv:
        lock = refresh_lock(evidence_pairs())
        result = audit(lock)
        write(result, lock)
    else:
        result = audit()
    problems = inflation_findings(result)
    print(json.dumps(result['summary']))
    if '--skill-permissions' in argv:
        print(json.dumps(skill_permission_report(result), indent=1))
    for p in problems:
        print('INFLATION', p)
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
