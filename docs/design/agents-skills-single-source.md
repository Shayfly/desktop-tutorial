# Agents and skills: one source of truth (V10 design, phase 1)

Status: **DESIGN, HOLD.** Docs only. No code, schema, provider, pricing or data is changed by this document.
Owner order executed: 2026-12-20, "תתחיל עם האיחוד של הסוכנים והכישורים" (relayed by the orchestrator).
Written on main `81bdea7`. Every count below was run against that tree (commands in section 9); the facts from the
audit and from the draft map #811 (head `d0585e8c`, written on `ea93f598`) were re-checked, and the corrections are
in section 1.3.

Target laws (AGENTS.md): 2 (no status without execution), 3 (no agent active for a prompt), 4 (no skill CONNECTED without
an effect on the result), 9 (extend, do not build a parallel system). The design adds **no new registry**: it picks one
existing module per concern and turns the others into views of it.

## 1. What exists today (measured)

### 1.1 Agent lists (3)

| List | Symbol | Count | Status source |
|---|---|---|---|
| Agent OS | `omni_prod/agent_os/agents.py:223` `AGENTS` (`AgentContract`) | 54 | computed: `agent_os/audit.py:46` `status_of` |
| Role catalog | `omni_prod/agent_catalog.py:36` `CATALOG` (`AgentRole`) | 61 | computed: `registry_audit.py:201` `audit_role` |
| MASTER | `omni_prod/agents_registry.py:156` `build_canonical_agents_registry` | 27 | **hand-written**: 11 `CapabilityStatus.PARTIAL` at `agents_registry.py:175,187,192,194,195,199,202,224,228,230,232`, the rest NOT_IMPLEMENTED |

Shared keys: Agent OS ∩ catalog = 2 (`release_agent`, `repair_agent`); Agent OS ∩ MASTER = 0. The only explicit link is
`AgentRole.registry_key` → MASTER (`agent_catalog.py:26`), set on 26 of 61 roles (#811 count, not re-counted here).

### 1.2 Skill lists (4 named by the audit, 6 in fact)

| List | Symbol | Count | Status source |
|---|---|---|---|
| Agent OS | `omni_prod/agent_os/skills.py:315` `SKILLS` (`SkillContract`) | 427 | computed: `audit.py:46` |
| §9 catalog | `omni_prod/skill_catalog.py:61` `CATALOG` (`SkillSpec`) | 137 | computed: `registry_audit.py:280` `catalog_skill_rows` |
| MASTER | `omni_prod/skills_registry.py:240` `build_canonical_skills_registry` | 104 | hand-written (19 PARTIAL per #811) |
| Runtime prompt skills | `omni_prod/skills_runtime.py:1079` `WEB_SKILLS` + `:1221` `CREW_SKILLS` | 20 + 2 | **`vstatus or CONNECTED`** at `registry_audit.py:314` |
| Gate units | `omni_prod/skill_units/` | 31 (#811) | derived from code by `scripts/skills_registry.py` |
| Gate targets | `skills/REGISTRY.md` | 49 targets (#811) | generated |

Of the 22 runtime skills, 7 carry `static_checks`; 13 of `WEB_SKILLS` and both `CREW_SKILLS` are guidance only (0 checks).
16 Agent OS skills are implemented only by `omni_prod.skills_runtime:*` and are capped at IMPLEMENTED
("model instruction only", `audit.py:56-61`).

### 1.3 Corrections to the audit facts given in the task

1. **"skill_execution is recorded but no status reads it" is half true.** `omni_prod/skill_effect.py:26`
   `skill_effects()` already derives, per build, `NOT_RUN | GUIDANCE_ONLY | CHECKS_RAN_CLEAN | FINDING_CLEARED |
   FINDING_OPEN` from `product_review[].skill_execution`, and `worker_tasks.py:494-500` stores it as
   `evidence_json.skills_effect` with `skills_applied` limited to executed skills. What is true: **no registry status
   reads it** (`registry_audit.py` and `agent_os/audit.py` never import `skill_effect`), and `scripts/skill_effect_aggregate.py`
   (read-only aggregate over `build_jobs`) needs the owner's words for each production read.
2. `applied_skills()` (`skills_runtime.py:1269-1270`) still returns every `WEB_SKILLS` ref unconditionally. Its two
   callers: `product_review.py:252` (the `skills` field of a review round) and `worker_tasks.py:513-517` (the input list
   that `split_applied` filters). So the unconditional list survives only in the review round record, not in
   `skills_applied`. It also omits `CREW_SKILLS`.
3. Status vocabularies are **five**, not two: Agent OS (7 words), registry_audit (7), MASTER (`CapabilityStatus`),
   intelligence (`PROVIDER_MATRIX`), and `skill_effect` (5). `system_map.PLAN_STATE` (`system_map.py:59-80`) maps the
   first four onto the six plan states; it does **not** map the `skill_effect` words.
4. The skill-to-agent binding exists **twice inside Agent OS** and the two disagree: `SkillContract.primary_agent`
   (also `secondary_agent`, `verifier_agent`) and `AgentContract.allowed_skills`. Measured: for **321 of 427** skills, the
   primary agent's `allowed_skills` does not contain the skill. `allowed_skills` is the one enforced at run time
   (`agent_os/runtime.py:46-52`, `PermissionEngine.check` raises `RuntimeViolation`). Every key on both sides resolves
   (0 unknown agents, 0 unknown skills). Why they diverge was not investigated.
5. MASTER is on a **build path**: `product_architect.py:378-379` builds both MASTER registries and writes their
   `version` into the spec (`:576-577`, `:611-612`); `truth_lock.py:45-46` and `build_contract.py` read them. Deleting or
   renaming MASTER entries changes stored build specs, so MASTER cannot be dropped in a small step (section 5, step 6).

## 2. The one source per concern

| Concern | The one module | Why this one |
|---|---|---|
| **Agent identity** | `omni_prod/agent_os/agents.py` (`AGENTS`, key `agent_key`) | Richest contract (36 fields: verifier, permissions, evidence). It is the namespace the **runtime already writes**: `agent_tasks.agent_key` rows come from `agent_os/recorder.py:20-27` and `runtime.py:118-127`, so runtime truth and identity share keys with no mapping. |
| **Skill identity** | `omni_prod/agent_os/skills.py` (`SKILLS`, key `skill_key`) | Superset taxonomy (427), same contract style, already the key space of `agent_tasks.skill_keys` and of `PermissionEngine`. The other five lists keep their keys as **aliases** of an Agent OS skill (section 3), not as identities. |
| **Skill-to-agent binding** | `AgentContract.allowed_skills` (`agent_os/agents.py`) | It is the binding the runtime enforces. `SkillContract.primary/secondary/verifier_agent` become a checked view of it (correction 4). Role → agent: a new `agent_keys` field on `AgentRole` (catalog), which replaces `registry_key`. |
| **Status** | `omni_prod/agent_os/audit.py` (`status_of`), output through `system_map.PLAN_STATE` | Already the computed ladder with freshness digests (`registry_evidence_lock.json`) and CI currency (`tests/test_agent_os.py`). It is extended with runtime inputs (section 4); `registry_audit.py` keeps its report but reads the status from here. The six-state vocabulary stays in `system_map.py` (one mapping, extended with the `skill_effect` words). |

Not touched: the provider/model matrix (`PROVIDER_MATRIX.json`, `omni_prod/intelligence`); skills keep pointing at it by
key (`SkillContract.providers`).

## 3. What happens to every other list

| List | Fate | Exact change (in the step named) |
|---|---|---|
| `agent_catalog.py:36` `CATALOG` (61 roles) | **Stays as product text**, derived status | Step 2: add `agent_keys: tuple[str, ...]` to `AgentRole` (`agent_catalog.py:19-26`); every key must exist in `AGENTS`. Step 5: `audit_role` (`registry_audit.py:201`) takes the role's status as the weakest of its agents' derived status; `registry_key` is kept read-only until step 6. Four roles with a binding but no code match (`capability_resolver`, `repository_maintainer`, `registry_auditor`, `provider_evaluator`, #811) need an owner of record before step 2 (open question). |
| `runtime_bindings.py` (`Binding`, evidence per role/skill) | **Stays**, it is evidence, not identity | Step 5: `Binding.evidence` is read through `audit.py`; no new evidence type. |
| `agents_registry.py` MASTER (27) | **Re-export, then held delete** | Step 4: the 11 hand-written `CapabilityStatus.PARTIAL` (lines above) are replaced by the derived status of the mapped Agent OS agents, through a `MASTER_AGENT_ALIASES` table in `agent_os/agents.py`. The `version` string written into specs (`product_architect.py:576`) is kept byte-identical. Step 6 (deleting MASTER): **HELD for the owner** (it changes the spec of new builds). |
| `skills_registry.py` MASTER (104) | Same as MASTER agents | Step 4: statuses derived, aliases in `agent_os/skills.py`. Step 6 held. |
| `skill_catalog.py:61` §9 `CATALOG` (137) | **Derive from Agent OS** | Step 3: each `SkillSpec` gets `skill_key` of an Agent OS skill (or is listed as "no Agent OS skill" with a reason). Step 5: `catalog_skill_rows` (`registry_audit.py:280`) reads the derived status. The `SkillSpec.kind` (EXECUTABLE/VALIDATOR/…) moves to a `runtime_form` field on `SkillContract`, then the catalog is a generated view. |
| `skills_runtime.py` `WEB_SKILLS`, `CREW_SKILLS` (22) | **Stay as the runtime form** (guidance text and static checks are code, not registry) | Step 3: each `Skill` (`skills_runtime.py:67`) carries the `skill_key` of its Agent OS skill. Step 5: `skill_rows` (`registry_audit.py:301-317`) stops defaulting to CONNECTED: `vstatus or CONNECTED` becomes the derived status. Step 7: `applied_skills()` (`:1269`) returns only skills recorded as executed, behind a flag. |
| `skill_units/` + `skills/REGISTRY.md` | **Stay**, already derived from code | Step 3: each unit's gate id maps to one Agent OS skill (`runtime_form = gate_unit`). |
| `system_map.py` `PLAN_STATE` | **Extended**, not duplicated | Step 1: add the five `skill_effect` words with reasons in `MAPPING_DECISIONS`. |

Nothing is renamed: old keys keep working as aliases, so no stored row, evidence blob or test fixture changes meaning.

## 4. How status is derived

### 4.1 Inputs (all existing)

1. **Code**: implementation imports (`audit.py:50-53`), config observed (`OBSERVED_CONFIG`), blockers.
2. **Tests**: `Evidence(kind='unit' | 'integration')` in contracts and `runtime_bindings`.
3. **Live evidence**: `Evidence(kind='live')` with freshness digests (`registry_evidence_lock.json`).
4. **Skill effect in real builds**: `build_jobs.evidence_json.skills_effect` (per build, `skill_effect.py`), counted by
   `scripts/skill_effect_aggregate.py`. CI has no database, so the auditor reads a **committed aggregate snapshot**
   (counts only, no prompt, project or account): written by that script, with the owner's approval text, the date, the
   query's sha256 and the window. The snapshot is evidence, like a run id; it is not a status file (law 3 keeps
   status derived).
5. **Agent work in real builds**: `agent_tasks` (`agent_key`, `skill_keys`, `state`, `verified_by_task`), aggregated the
   same way: per agent, tasks `SUCCEEDED` whose `verified_by_task` points at a task of **another** agent.

Inputs 4 and 5 need a read of production. Each read needs the owner's explicit words (CLAUDE.md §5; the script's
`--owner-approved`). Without a snapshot the derivation still runs, and nothing can rise above IMPLEMENTED.

### 4.2 Rules (to the plan's six states)

| Plan state | Agent | Skill |
|---|---|---|
| NOT_IMPLEMENTED | no implementation, or it does not import | same |
| PARTIAL | code exists and a named blocker or gap stops it (existing `system_map` rule) | same |
| IMPLEMENTED | imports; or unit/integration tests only; or guidance only | imports; or tests only; or `GUIDANCE_ONLY` / `CHECKS_RAN_CLEAN` in builds |
| CONNECTED | ≥ N real-build tasks `SUCCEEDED` **and** verified by a task of a different agent, in the snapshot window | its probe completed in ≥ N real builds **and** ≥ 1 `FINDING_CLEARED` (the effect, law 4) |
| VERIFIED | CONNECTED + fresh live evidence (existing ladder) | same |
| LIVE | never derived (`system_map.LIVE_RULE`) | same |

N starts at 3 builds in the last 30 days (an **estimate**, to be set by the owner before step 5). A rule never lifts a
status: the result is the minimum of the code ladder and the runtime ladder.

Hard limits that the tests of step 5 assert:
- A skill with `static_checks=()` (guidance only) is **never** above IMPLEMENTED, whatever the builds say. A prompt's
  effect cannot be attributed by the platform (`skill_effect.py:9-11` says so for FINDING_CLEARED too).
- `CHECKS_RAN_CLEAN` alone is "ran", not "affected": IMPLEMENTED.
- An agent whose only implementation is `skills_runtime` guidance stays at IMPLEMENTED (`audit.py:56-61`, law 3).
- An agent verified only by itself (`verified_by_task` of the same `agent_key`) does not count (law 7 in miniature).

### 4.3 The probe per skill

The probe is what writes the execution record; without one, a skill cannot reach CONNECTED.

| Skill form | Probe (existing code) | Record it writes |
|---|---|---|
| Runtime skill with checks (7: `form_validation`, `data_integrity`, `visual_design`, `security_basics`, `accessibility`, `copy_quality`, `text_locale`) | each function in `Skill.static_checks`, run by `static_findings` (`skills_runtime.py:1244-1266`) | `skill_execution[]` with `checks[].probe`, findings with `skill` and `source='static'` |
| Runtime guidance only (13 `WEB_SKILLS`: `request_fidelity`, `ui_states`, `spec_precision`, `acceptance_plan`, `test_design`, `repair_method`, `api_design`, `data_model`, `error_resilience`, `performance_basics`, `landing_conversion`, `game_2d`, `code_structure`; 2 `CREW_SKILLS`: `visual_hierarchy`, `hebrew_typography`) | **none** | `NO_STATIC_CHECKS` → capped at IMPLEMENTED. Giving each a probe is product work (#811 §5 item 4), not part of this unification. |
| Gate unit (31) | the unit's probe under `skill_units/` via the gate | gate findings by `failureCode`. **Not verified** whether they land in `skill_execution`; step 3 maps them, and until a gate result is shown in `skills_effect` they stay at IMPLEMENTED. |
| Agent OS skill with code (≈155, #811) | the implementation symbol, run inside an agent task | `agent_tasks.skill_keys` of a `SUCCEEDED` task, verified by another agent. Effect = a verifier task that found and a later task that cleared; today `agent_tasks.evidence` holds no "finding cleared" field, so these skills can reach at most "ran" → IMPLEMENTED until that field is written (a JSONB key inside the existing column: no schema change, but it is a new evidence shape and gets its own step after 7). |

## 5. Migration: small reversible steps

Every step is one PR, docs + code + tests + negative controls, full CI green on its head SHA. Builds behave the same
until step 7's flag is on. "Revert" = `git revert` of that PR; no step writes data.

| # | Change | Build behaviour | Negative controls (mutation → test that must fail) |
|---|---|---|---|
| 1 | `system_map.PLAN_STATE` gains the 5 `skill_effect` words + reasons; doc regenerated | unchanged (report only) | drop `FINDING_CLEARED` from the map → `tests/test_system_map.py` fails on an unmapped word; map `GUIDANCE_ONLY` to `CONNECTED` → a new rule test fails |
| 2 | `AgentRole.agent_keys`; check that every key is in `AGENTS`, every role with a `Binding` has ≥ 1 key; check `allowed_skills` ⊇ {skills whose `primary_agent` is that agent} reported as a **finding list** (321 today), not a failure | unchanged | add a non-existent key → test fails; empty `agent_keys` on a bound role → test fails |
| 3 | Aliases: `skill_key` on `SkillSpec` and on runtime `Skill`; gate ids and MASTER keys in alias tables inside `agent_os/skills.py` / `agents.py`; a generated cross-reference in `docs/` with a currency test (same pattern as the four generators of AGENTS.md rule 3). Orphan key = test failure | unchanged (no prompt text changes; `pipeline_identity.py` baseline must stay equal) | delete one alias → orphan test fails; point an alias at an unknown key → test fails; edit the generated doc by hand → currency test fails |
| 4 | MASTER statuses derived: the 11 + 19 hand-written PARTIAL removed, `status` computed from the aliased Agent OS entries; `version` strings asserted byte-identical | spec version unchanged (asserted) | hard-code PARTIAL back on one agent → derived-status test fails; change the `version` → `tests/test_m495_skills_agents_registry.py` / new identity test fails |
| 5 | `audit.status_of` reads the snapshot (inputs 4-5) with the rules of 4.2; `registry_audit` reads status from it; `vstatus or CONNECTED` removed. With **no snapshot committed**, every runtime skill drops from CONNECTED to IMPLEMENTED in `docs/AGENT_SKILL_STATUS.md` (14 today, AGENTS.md law 4) | unchanged (status is report only) | restore `vstatus or CONNECTED` → test fails; let `GUIDANCE_ONLY` reach CONNECTED → fails; count a self-verified task → fails; snapshot older than its window still counted → fails |
| 6 | **HELD for the owner**: delete MASTER modules and `AgentRole.registry_key`; `product_architect` reads Agent OS | changes the spec of new builds | — (designed after the owner's decision) |
| 7 | `applied_skills()` returns executed skills only (and includes `CREW_SKILLS`), behind `OMNI_APPLIED_SKILLS_EXECUTED_ONLY`, default **off**; unknown value raises (CLAUDE.md §3) | off: byte-identical evidence; on: `product_review` round's `skills` field lists only executed skills. No prompt changes in either | flag on but list unfiltered → test fails; unknown flag value accepted → test fails |

The order matters: 1-3 add links without moving any status; 4-5 move statuses only in reports; 7 is the only step that
touches build evidence, and it is behind a flag.

## 6. What stays unchanged

- **No schema change.** Inputs 4-5 read existing columns (`build_jobs.evidence_json`, `agent_tasks.*`). Any later need for
  a column or table is HELD for the owner.
- No provider, model, routing, pricing or budget change. No change to prompts or to what a build generates (steps 1-5
  are report-only; step 7 is flagged and touches evidence only).
- No production write. Production reads only through `scripts/skill_effect_aggregate.py` (and its agent_tasks twin,
  added in step 5), each read with the owner's words.
- Required checks (`test`, `validate`) and the frozen workflows are not touched.

## 7. Risks

1. **Status drop reads like a regression.** Step 5 turns 14 "CONNECTED" runtime skills into IMPLEMENTED in
   `docs/AGENT_SKILL_STATUS.md`, and the system map follows. That is the honest state (law 4), but anyone reading the
   report before and after must be told in the PR.
2. **Snapshot staleness.** A committed aggregate ages; the window rule (4.2) must cut it off, or law 2 is broken by
   an old snapshot. Every production read also needs the owner, so CONNECTED may stay rare in practice.
3. **Alias mapping is judgement.** Keys share almost nothing (2 and 0 overlaps), so steps 2-3 map by meaning. A wrong
   alias lends one skill another's evidence. Mitigation: each alias row cites the code symbol both sides name; rows
   without a shared symbol are listed for review, not guessed.
4. **The 321 binding disagreements** may hide real permission bugs (`PermissionEngine` would refuse a primary agent its
   own skill). Step 2 only reports them; fixing them changes runtime permissions and is its own PR.
5. **MASTER on the spec path.** Any edit to MASTER's version or entries changes new build specs; step 4 asserts the
   version byte-for-byte, step 6 is held.
6. **Negative-controls budget.** Each step adds controls to a 30-shard job already close to its cap (AGENTS.md law 5).
7. **Effect ≠ cause.** `FINDING_CLEARED` shows the repair loop cleared a finding, not that the skill's text caused it
   (`skill_effect.py:9-11`). CONNECTED therefore means "its probe found something that got fixed", nothing more.

## 8. What I could not verify (honest list)

- No production data was read: whether any skill has a `FINDING_CLEARED` in a real build, and whether any agent has a
  cross-verified `agent_tasks` row, is **not known**. Step 5's effect on the report is therefore predicted, not measured.
- Whether gate-unit results (`skill_units/`) appear in `skill_execution`: not traced.
- Why `allowed_skills` and `primary_agent` disagree for 321 skills: not investigated.
- Counts from #811 used without re-counting here: 26 roles with `registry_key`, 19 PARTIAL in MASTER skills, 31 gate
  units, 49 gate targets, ≈155 Agent OS skills with code, 14 runtime skills CONNECTED (the last from AGENTS.md law 4).
- The draft PRs #810 and #812 were not read for this design (only #811).
- N = 3 builds / 30 days is an estimate, not derived from data.
- No test suite was run (docs-only change: CLAUDE.md §2 rule 8, documents update).

## 9. Commands (re-runnable)

```bash
python3 -c "import sys; sys.path.insert(0,'.')
from omni_prod.agent_os.agents import AGENTS; from omni_prod.agent_os.skills import SKILLS
from omni_prod import agent_catalog as ac, skill_catalog as sc, skills_runtime as sr
print(len(AGENTS), len(ac.CATALOG), len(SKILLS), len(sc.CATALOG), len(sr.WEB_SKILLS), len(sr.CREW_SKILLS))
print(sum(1 for s in sr.WEB_SKILLS + sr.CREW_SKILLS if s.static_checks))
ak = {a.agent_key: a for a in AGENTS}
print(sum(1 for s in SKILLS if s.primary_agent and s.skill_key not in ak[s.primary_agent].allowed_skills))"
# -> 54 61 427 137 20 2 / 7 / 321
grep -n "CapabilityStatus.PARTIAL" omni_prod/agents_registry.py | wc -l     # 11
grep -n "vstatus or CONNECTED" omni_prod/registry_audit.py                  # 314
grep -n "def applied_skills" -A1 omni_prod/skills_runtime.py                # 1269-1270
```

## 10. Open decisions for the owner (before phase 2)

1. Approve the four "one module" choices of section 2.
2. Who owns the four roles with no Agent OS match (`capability_resolver`, `repository_maintainer`, `registry_auditor`,
   `provider_evaluator`).
3. The CONNECTED threshold N and window (estimate: 3 builds / 30 days).
4. Standing approval (or not) for the read-only aggregate reads of `build_jobs` and `agent_tasks` that feed step 5.
5. Step 6 (deleting MASTER) — later, separately.
