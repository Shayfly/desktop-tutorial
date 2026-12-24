# Agents and skills: one source of truth (V10 design, phase 1)

Status: **DESIGN, HOLD.** Docs only. No code, schema, provider, pricing or data is changed by this document.
Order executed: the unification of agents and skills, per the orchestrator's message of 2026-12-20, which relayed the
owner's words "תתחיל עם האיחוד של הסוכנים והכישורים". The order is not in an `inbox/` file; it is quoted here as relayed,
not as a recorded owner order.
First written on main `81bdea7`. Revision 4 re-counted every number and re-checked every line reference on main
`341c4b4` (commands in section 9). The audit's facts and the draft map #811 (head `d0585e8c`) were re-checked, with
corrections in section 1.3.
Revision 2 applies the coordinator's review of `89cf336d` (CHANGES-REQUIRED, 2026-12-20): the planner is kept off
runtime statuses (B1); production snapshots come from a workflow run and are resolved through the API (B2); ten
should-fix items and five nits are applied. Revision 3 applies the review of `b64a2b80` (CHANGES-REQUIRED, no
blockers; B1 confirmed by a mutation): SF-A to SF-F and nits. Revision 4 applies the review of `fdc22d2b` (FAIL, one
planning blocker): the runtime → Agent OS link does **not** already exist for most runtime skills, so step 3 links only
where no status moves and lists every other orphan with a reason (B1); MASTER aliases (S1); closure files per step
(S2); nits.

Target laws (AGENTS.md): 2 (no status without execution), 3 (no agent active for a prompt), 4 (no skill CONNECTED without
an effect on the result), 9 (extend, do not build a parallel system). The design adds **no new registry**. It picks one
existing module per concern and turns the others into views of it.

## 1. What exists today (measured)

### 1.1 Agent lists (3)

| List | Symbol | Count | Status source |
|---|---|---|---|
| Agent OS | `omni_prod/agent_os/agents.py:223` `AGENTS` (`AgentContract`) | 54 | computed: `agent_os/audit.py:46` `status_of` |
| Role catalog | `omni_prod/agent_catalog.py:36` `CATALOG` (`AgentRole`) | 61 | computed: `registry_audit.py:201` `audit_role` |
| MASTER | `omni_prod/agents_registry.py:156` `build_canonical_agents_registry` | 27 | **hand-written**: 11 `CapabilityStatus.PARTIAL` at `agents_registry.py:175,187,192,194,195,199,202,224,228,230,232`, the rest NOT_IMPLEMENTED |

Shared keys: Agent OS ∩ catalog = 2 (`release_agent`, `repair_agent`); Agent OS ∩ MASTER = 0. The only explicit link is
`AgentRole.registry_key` → MASTER (`agent_catalog.py:26`), set on 26 of 61 roles (re-counted on `341c4b4`); it reaches 18 of the 27 MASTER agents.
There is also a hidden agent namespace: `_EXTRA_VERIFIERS` (`agents.py:193`: `requirements_traceability`,
`privacy_reviewer`, `customer_success`). These are catalog roles used as verifiers and whitelisted at `audit.py:128`.
**25 skills** have a `verifier_agent` that is not in `AGENTS` (`privacy_reviewer`, `requirements_traceability`).

### 1.2 Skill lists (4 named by the audit, 6 in fact)

| List | Symbol | Count | Status source |
|---|---|---|---|
| Agent OS | `omni_prod/agent_os/skills.py:315` `SKILLS` (`SkillContract`) | 427 | computed: `audit.py:46` |
| §9 catalog | `omni_prod/skill_catalog.py:61` `CATALOG` (`SkillSpec`) | 137 | computed: `registry_audit.py:282` `catalog_skill_rows` |
| MASTER | `omni_prod/skills_registry.py:240` `build_canonical_skills_registry` | 104 | rule in code: 19 PARTIAL (#811), 14 of them from the rule at `skills_registry.py:117-131` (10 `software.*`, 4 `target.{web,saas,backend,database}`) |
| Runtime prompt skills | `omni_prod/skills_runtime.py:1079` `WEB_SKILLS` + `:1538` `CREW_SKILLS` | 20 + 5 | **`vstatus or CONNECTED`** at `registry_audit.py:314` |
| Gate units | `omni_prod/skill_units/` | 31 (#811) | derived from code by `scripts/skills_registry.py` |
| Gate targets | `skills/REGISTRY.md` | 49 targets (#811) | generated |

7 of the 25 runtime skills carry `static_checks`. 13 of `WEB_SKILLS` and all 5 `CREW_SKILLS` are guidance only. 15
Agent OS skills are implemented only by `omni_prod.skills_runtime:*`, and `audit.py:57-61` caps each of them at
IMPLEMENTED ("model instruction only"), **whether or not its runtime skill has static checks**. `xss_check` also names
`ProductReviewExecutor`, so it is not among the 15.

**The runtime → Agent OS link exists for 5 runtime skills only.** Agent OS `implementation_location` names
`DATA_INTEGRITY`, `FORM_VALIDATION`, `TEXT_LOCALE`, `UI_STATES` and `VISUAL_DESIGN`; `TEXT_LOCALE` backs 6 Agent OS
skills (the command in section 9 gives 6 on `341c4b4`; the reviewer of `fdc22d2b` counted 6 as well). The other **20 runtime
skills and all 31 gate units are named by no Agent OS skill** ("orphans"). Linking an orphan means editing an
`implementation_location`, and `status_of` (`audit.py:50-61`) turns that into a `status` change the planner reads. The
reviewer's example: `accessibility_design` and `game_loop_design` go from NOT_IMPLEMENTED to IMPLEMENTED, and the
planner's "executable" goes from False to True. Section 3 and step 3 handle this.

### 1.3 Corrections to the audit facts and to #811

1. **"skill_execution is recorded but no status reads it" is half true.** `omni_prod/skill_effect.py:26`
   `skill_effects()` already derives, per build, `NOT_RUN | GUIDANCE_ONLY | CHECKS_RAN_CLEAN | FINDING_CLEARED |
   FINDING_OPEN` from `product_review[].skill_execution`. `worker_tasks.py:1955` stores it in the build evidence through
   `_skills_evidence` (`:494-500`). What is true: **no registry status reads it.**
2. #811 line 63 says runtime skill status is "derived from skill_effect only". That is wrong: `registry_audit.py:314`
   is `vstatus or CONNECTED`, CONNECTED with no evidence.
3. `applied_skills()` (`skills_runtime.py:1589-1590`) returns every `WEB_SKILLS` ref unconditionally. It feeds two places:
   - the `skills` field of a review round (`product_review.py:252`);
   - the list that `split_applied` filters (`worker_tasks.py:513-517`).
   `static_findings` runs `WEB_SKILLS` only (`skills_runtime.py:1573`). `CREW_SKILLS` are never executed there.
4. Status vocabularies are **five**:
   - Agent OS: 7 words;
   - registry_audit: 8 words (`registry_audit.py:47`);
   - MASTER `CapabilityStatus` (`capabilities.py:8-13`): LIVE, PARTIAL, NOT_CONFIGURED, NOT_IMPLEMENTED, BLOCKED (no IMPLEMENTED);
   - intelligence (`PROVIDER_MATRIX`);
   - `skill_effect`: 5 words.
   `system_map.PLAN_STATE` (`system_map.py:59-80`) covers registry_audit, Agent OS and intelligence. It does **not**
   cover MASTER: `plan_state('PARTIAL')` and `plan_state('NOT_CONFIGURED')` raise (`system_map.py:120-121`). Nor does it
   cover `skill_effect`. LIVE also means different things: in Agent OS, fresh evidence from a production run; in MASTER,
   a hand-set word.
5. **Two skill→agent fields that do not describe the same thing.** For 321 of 427 skills, the skill's `primary_agent`
   does not list it in `allowed_skills`. 289 of those 321 are allowed to **no agent at all**. `allowed_skills` is the
   permission that the runtime enforces (`agent_os/runtime.py:46-52`). `primary_agent` is a taxonomy owner.
6. **MASTER is on a build path.** `product_architect.py:378-379` builds both MASTER registries and writes their
   `version` into the spec (`:576-577`, `:611-612`). `truth_lock.py:45-46` and `build_contract.py` read them, and
   `truth_lock.render_truth_files` (`:247-272`) writes `MASTER_AGENTS_REGISTRY.json`, `MASTER_SKILLS_REGISTRY.json` and
   `M4_95_MACHINE_TRUTH.json`.
7. **The planner reads the code-derived status.** Every one of these consumers reads the Agent OS `status`:
   - `planning/registry_view.py:29-30` loads `AGENT_OS_REGISTRY.json` (it reads each row's `status` only) and
     `TRUTH_MATRIX.json`;
   - `planning/router.py:27-29` gates on `EXECUTABLE`;
   - `planning/feasibility.py:76,86,93,101` gates on `VERIFIED` / `EXECUTABLE`;
   - `conversation/supervisor.py:4690` gates on `VERIFIED`;
   - `agent_os/truth_matrix.py:163-174` (via `status_of`).
   Any change to that `status` changes what the router and feasibility report.

## 2. The one source per concern

| Concern | The one module | Why this one |
|---|---|---|
| **Agent identity** | `omni_prod/agent_os/agents.py` (`AGENTS`, key `agent_key`) | Richest contract. It is the namespace the **runtime already writes**: `agent_tasks.agent_key` (`recorder.py:20-27`, `runtime.py:118-127`). `_EXTRA_VERIFIERS` is absorbed (step 2): each name is **mapped to an existing agent**; no agent is added, `AGENTS` stays at 54. |
| **Skill identity** | `omni_prod/agent_os/skills.py` (`SKILLS`, key `skill_key`) | Superset taxonomy (427), already the key space of `agent_tasks.skill_keys` and of `PermissionEngine`. Other lists point *to* it (aliases). #829 at `14d295da` (tool engine) follows the same direction: skill → tool id, one way. |
| **Skill-to-agent** | Two fields, **neither derived from the other**: `AgentContract.allowed_skills` = permission (enforced); `SkillContract.primary_agent` = taxonomy owner | Correction 5: they answer different questions. Step 2 reports the gaps and changes no permission. Role → agent: new `AgentRole.agent_keys`, which replaces `registry_key`. |
| **Status** | `omni_prod/agent_os/audit.py`, output through `system_map.PLAN_STATE` | Two fields, kept apart (B1): **`status`**, code-derived, unchanged, the only field the planner reads; and **`plan_state`**, a new reporting field derived from `status` plus runtime evidence (section 4), which no planner reads. |

Not touched: the provider/model matrix (`PROVIDER_MATRIX.json`, `omni_prod/intelligence`).

## 3. What happens to every other list

| List | Fate | Exact change (step) |
|---|---|---|
| `agent_catalog.py:36` `CATALOG` (61) | **Stays as product text** with derived `plan_state` | Step 2: `agent_keys: tuple[str, ...]` on `AgentRole` (`agent_catalog.py:19-26`). Every key must be in `AGENTS`, or `agent_keys=()` with a written reason. The four roles with a binding but no code match (`capability_resolver`, `repository_maintainer`, `registry_auditor`, `provider_evaluator`) are each mapped or given `()` with a reason (coordinator decision). Step 5: `audit_role` reports a role's `plan_state` as the weakest of its agents' `plan_state`. Its own lifecycle column stays. |
| `runtime_bindings.py` | **Stays** (evidence, not identity) | Unchanged. |
| `agents_registry.py` MASTER (27) | **Status by rule, then held delete** | Step 4 needs an alias for every MASTER agent. `AgentRole.registry_key` reaches only 18 of the 27; the other 9 have no path, and two of them carry a hand-written PARTIAL that the step must derive (`agent.plan_verifier`, `agent.cost_auditor`). So step 4 adds an alias table `MASTER_AGENT_ALIASES` (MASTER key → Agent OS `agent_keys`, all 27, each with the code symbol both sides name) in `agent_os/agents.py`, the one agent module (section 2). Then the 11 hand-written PARTIAL come from a rule on the aliased Agent OS `status`. `CapabilityStatus` has no IMPLEMENTED, so the rule is explicit: IMPLEMENTED/UNIT/INTEGRATION_TESTED → PARTIAL; REAL_SERVER_VERIFIED → PARTIAL (MASTER LIVE stays for production evidence only); NOT_IMPLEMENTED → NOT_IMPLEMENTED; BLOCKED → BLOCKED. Step 4 also regenerates `MASTER_AGENTS_REGISTRY.json` and `M4_95_MACHINE_TRUTH.json` and asserts `version` byte-identical. Step 6 (delete): **HELD for the owner**. |
| `skills_registry.py` MASTER (104) | Same | MASTER skills have no link field at all. Step 4 adds `MASTER_SKILL_ALIASES` (MASTER key → Agent OS `skill_keys`, all 104) in `agent_os/skills.py`. An entry with no honest alias keeps its current word and is listed with a reason. Then the prefix rule (`skills_registry.py:117-131`) is replaced by the same mapping through aliases. It covers `MASTER_SKILLS_REGISTRY.json`, and the rule's output is shown per entry in the PR. Step 6 held. |
| `skill_catalog.py:61` §9 (137) | **Derive from Agent OS** | Step 3: each `SkillSpec` gets the `skill_key` of an Agent OS skill, or "none" with a reason. Step 5: `catalog_skill_rows` (`registry_audit.py:282`) shows the derived `plan_state`. |
| `skills_runtime.py` `WEB_SKILLS`, `CREW_SKILLS` | **Stay as runtime form**; **no new key field** | The link runs one way, through Agent OS `implementation_location` (one to many), and exists today for 5 of the 25 (section 1.2). Step 3 adds no `skill_key` to `Skill`. It links an orphan only where the edit leaves every `status_of` result unchanged. Every other orphan goes into an allowlist `UNLINKED` (runtime key → reason) in `agent_os/skills.py`; the test fails only on a new orphan missing from it. Step 5: `skill_rows` (`registry_audit.py:301-317`) drops `vstatus or CONNECTED` for the derived `plan_state`. Step 7 changes the review round's `skills` field (section 5). |
| `skill_units/` + `skills/REGISTRY.md` | **Stay** (derived from code) | All 31 units are orphans today. Step 3 treats them as the runtime skills are treated: a link only where no status moves, the rest in `UNLINKED` with a reason. The `PROBES[*]['skill']` field of `probe_manifest.py` moves in a joint PR with #829, after step 3. |
| `system_map.py` `PLAN_STATE` | **Extended** | Step 1: add the MASTER words (`PARTIAL`, `NOT_CONFIGURED`) and the five `skill_effect` words, with reasons in `MAPPING_DECISIONS`. MASTER `LIVE` keeps the existing `LIVE → VERIFIED` mapping (coordinator decision: MASTER is slated for removal); the `plan_state` API is not changed. |

Nothing is renamed. Old keys keep working, so no stored row, evidence blob or fixture changes meaning.

## 4. How `plan_state` is derived (reporting only)

### 4.1 Inputs

1. **The code-derived `status`** from `audit.status_of`, unchanged (code, config, tests, fresh live evidence).
2. **Skill effect in real builds**: `build_jobs.evidence_json.skills_effect`, counted by
   `scripts/skill_effect_aggregate.py`.
3. **Agent work in real builds**: `agent_tasks` (`agent_key`, `skill_keys`, `state`, `verified_by_task`), aggregated the
   same way, as an `agents` section of the same script (one aggregate script, `scripts/skill_effect_aggregate.py`,
   with sections for skills, agents and tools; aligned with #829 review N7).

Provenance (B2):
- **Where the snapshot comes from.** Inputs 2-3 reach CI only as an **artifact of a workflow run** on main. CI then
  resolves that run id through the Actions API and requires the run to have succeeded on main, as
  `tools/drill_runs_from_github.py` does. That tool checks only status, conclusion and branch
  (`drill_runs_from_github.py:28-31`), which is not enough here: CI must also compare the snapshot's sha256 with the
  artifact digest the Actions API reports, or download the artifact itself and hash it. A counts file committed by hand
  is not read.
- **Expiry.** An Actions artifact is kept for the `retention-days` its workflow sets (v24-ci sets 30 at `v24-ci.yml:103`),
  and the snapshot workflow sets it explicitly. GitHub's default when none is set is 90 days; that figure is from
  GitHub's documentation and was not checked here (an estimate). An expired artifact is unresolvable: the snapshot then
  counts as absent and every `plan_state` falls back to its no-snapshot value. Nothing is lifted from a record that
  cannot be checked.
- **Daily freshness.** A daily check in the `critical-path-freshness.yml` pattern goes red when the snapshot's `as_of` is
  older than 30 days. The generators stay deterministic: they read `as_of`, never the clock. The snapshot holds:
  - counts only (no prompt, project or account);
  - the query's sha256 and the window;
  - a **pinned `as_of` date**;
  - the owner's approval text.
- **Which builds count.** Nightly self-test builds are excluded **explicitly in the query**, on
  `build_jobs.evidence_json -> 'economics_quote' -> 'components' ->> 'nightly_selftest'` only:
  - the flag is written at `investor_app.py:364-365`;
  - it is read strictly by `stage_routing.quote_nightly_selftest` (`stage_routing.py:121-130`);
  - it is put into the job's evidence at `investor_app.py:3903` and inserted by `job_repository.py:346-357`;
  - every final write of the worker replaces the evidence, because `evidence_json = COALESCE(%s::jsonb, evidence_json)`
    (`job_repository.py:143`) replaces and does not merge. Each final write therefore carries `economics_quote` again:
    `worker_tasks.py:1994`, `:2024`, `:2055`, `:2082` and `:2105`.
  The coordinator's trace cited other lines (`investor_app.py:3694/:3831`, `worker_tasks.py:2046`). The lines here are
  the ones on `341c4b4`. The query does **not** filter on `founder_test`: every owner build carries it
  (`investor_app.py:362-363`). Rehearsal builds (`rehearsal.py:141,330`, `project_id='rehearsal'`) are **not traced**
  into `build_jobs`; until they are, the query's exclusion of them is an open item (section 8).
- **Who may read production.** A workflow holding a read-only production DB credential is an **owner decision**
  (section 10). Until he decides, no snapshot exists and `plan_state` stays at or below IMPLEMENTED.

### 4.2 Rules (to the plan's six states)

`status` ≥ IMPLEMENTED is a **precondition**, not a ceiling (coordinator decision SF-A). A `min()` with the code ladder
would cap everything below REAL_SERVER_VERIFIED at IMPLEMENTED through `PLAN_STATE` (`system_map.py:61-73`), so only 19
skills and 1 agent could ever reach CONNECTED. Instead:
- `plan_state` up to IMPLEMENTED comes from `status` through `PLAN_STATE`. A `status` of BLOCKED, which `PLAN_STATE`
  maps to PARTIAL, or of NOT_IMPLEMENTED fails the precondition: `plan_state` stays PARTIAL or NOT_IMPLEMENTED whatever
  the builds show;
- the runtime ladder alone decides CONNECTED, given the precondition;
- VERIFIED needs both: runtime CONNECTED and `status` VERIFIED.
**`status` itself is never changed by runtime evidence.**

| plan_state | Agent | Skill |
|---|---|---|
| NOT_IMPLEMENTED / PARTIAL | from `status` | from `status` |
| IMPLEMENTED | `status` ≥ IMPLEMENTED (precondition), no qualifying runtime evidence | same; also `GUIDANCE_ONLY` or `CHECKS_RAN_CLEAN` only |
| CONNECTED | in ≥ N real builds of the window: tasks `SUCCEEDED` **and** verified by a task of a different agent, **excluding recorder self-writes** (below). **Empty today** (below) | its probe completed in ≥ N real builds **and** ≥ 1 `FINDING_CLEARED` |
| VERIFIED | runtime CONNECTED **and** `status` VERIFIED (fresh live evidence) | same |
| LIVE | never derived (`system_map.LIVE_RULE`) | same |

N = 3 builds within the 30 days before the snapshot's **pinned `as_of`** (coordinator decision; the owner may override).
Staleness is computed from `as_of`, never from today, so `tests/test_registry_audit.py:133-137` (generated doc is
current) gives the same answer on every branch on every day.

Excluded as self-written by the recorder. These rows say that a build finished, not that an agent did its work:
- `BuildAgentRecorder`: `release_agent` `SUCCEEDED` with `ok=True` on `status == 'ready'` (`recorder.py:160-161`), and
  the `quality_gate_agent` blanket verification of 8 agents (`recorder.py:178-182`);
- `PlanBoundRecorder`: the same blanket verification of 7 agents (`recorder.py:565-569`), and `release` closed as `True`
  (`:570-571`).

**Agent CONNECTED is empty by construction.** Once both blanket verifications are excluded, nothing else writes
`verified_by_task`: the only writer is `AgentRuntime.verify` (`runtime.py:237-244`), and its only callers are those two
blocks. So no agent can reach CONNECTED until a real cross-agent verification writer exists. That writer is a separate
later step (section 5, step 8, **design pending**), not designed here.

Hard limits that step 5's tests assert:
- **The cap stays on `status`.** `audit.py:56-61` keeps a skills_runtime-only Agent OS skill at IMPLEMENTED in `status`.
  That satisfies the precondition; it is not a ceiling on `plan_state`.
- **Only the probe's own record lifts `plan_state` to CONNECTED.** A skills_runtime-only skill can reach CONNECTED
  in `plan_state` only if its runtime skill has static checks and `skills_effect` shows `FINDING_CLEARED` for it. A
  guidance-only skill (`static_checks=()`) is never above IMPLEMENTED.
- **One runtime finding is reported once, on the runtime skill.** A runtime skill backs several Agent OS skills
  (`TEXT_LOCALE` → 6). Its finding is not copied to all of them. Each Agent OS skill shows the runtime skill's result
  with the label "shared probe: <runtime key>", and only the runtime row counts toward the totals.
- **Ran is not affected.** `CHECKS_RAN_CLEAN` alone stays IMPLEMENTED.
- **No self-verification.** A task verified by a task of the same `agent_key` does not count.

### 4.3 The probe per skill

| Skill form | Probe (existing code) | Record |
|---|---|---|
| Runtime skill with checks (7: `form_validation`, `data_integrity`, `visual_design`, `security_basics`, `accessibility`, `copy_quality`, `text_locale`) | each `Skill.static_checks` function, run by `static_findings` (`skills_runtime.py:1564-1586`, `WEB_SKILLS` only) | `skill_execution[].checks[].probe`; findings with `skill`, `source='static'` |
| Runtime guidance only (13 `WEB_SKILLS`: `request_fidelity`, `ui_states`, `spec_precision`, `acceptance_plan`, `test_design`, `repair_method`, `api_design`, `data_model`, `error_resilience`, `performance_basics`, `landing_conversion`, `game_2d`, `code_structure`; 5 `CREW_SKILLS`: `visual_hierarchy`, `hebrew_typography`, `micro_interactions`, `color_theory`, `visual_consistency`) | **none** | none: `plan_state` ≤ IMPLEMENTED. Giving them probes is product work (#811 §5 item 4). |
| Gate unit (31) | the unit's probe under `skill_units/` | gate findings by `failureCode`. **Not verified** whether they reach `skill_execution`; until shown, ≤ IMPLEMENTED. |
| Agent OS skill with code | its implementation, run inside an agent task | `agent_tasks.skill_keys` of a `SUCCEEDED` task verified by another agent. Effect needs a "finding cleared" key in `agent_tasks.evidence` (a JSONB key in an existing column, no schema change). Until written, ≤ IMPLEMENTED. Its own step, after 7. |

## 5. Migration: small reversible steps

One PR per step: docs, code, tests and negative controls, full CI green on its head SHA. The planner reads the `status`
of each row of `AGENT_OS_REGISTRY.json` (`registry_view.py:29`; it reads `status` and `allowed_skills` only) and the row
statuses of `TRUTH_MATRIX.json`. Steps 1 to 8 change no `status` and no truth-matrix row status. Step 3 holds that only
by the no-move rule, and a test checks it: `status_of` gives the same result for every record before and after.
The **files** still change:
- A link in step 3 rewrites `implementation_location` in `AGENT_OS_REGISTRY.json`, a byte-compared data input of the
  gate closure.
- It also rewrites the `implementation` field of `TRUTH_MATRIX.json`, the union of the locations, for the links whose
  target is in a truth-matrix row: 16 of the 82 possible targets. The reviewer's proof: linking `API_DESIGN` →
  `mobile_view_test` gives a different `TRUTH_MATRIX.json` with equal row statuses.
- Step 3 therefore regenerates both files with their generators (AGENTS.md rule 3), and it changes the source identity.
  The planner is not affected.
The **pipeline source identity does change** in these steps, and each row says so:
- steps 2 (`agent_os/agents.py`), 4 (`agents_registry.py`, `skills_registry.py`, `agent_os/agents.py`) and 7
  (`product_review.py`) edit files in the gate closure (`pipeline_identity.closure()`, `:211`);
- step 7's flag is not in `FLAG_NAMES` (`pipeline_identity.py:77`), so its code counts in the source identity;
- step 3 edits `skill_catalog.py` and `agent_os/skills.py`, which are not in the closure today, and regenerates
  `AGENT_OS_REGISTRY.json` (a data input) and `TRUTH_MATRIX.json`;
- if step 4 makes `skills_registry.py` (in the closure) import `MASTER_SKILL_ALIASES` from `agent_os/skills.py`, then
  `agent_os/skills.py` enters the closure from step 4 on;
- step 5 adds `plan_state` to `AGENT_OS_REGISTRY.json`, a byte-compared data input (`pipeline_identity.data_inputs()`,
  `:229`).
In every case only `digest()` (`pipeline_identity.py:295`, what the pipeline says) must stay equal. `docs/gate-freeze.json`
is `active: false`, so no freeze blocks these changes.
Revert = `git revert` of that PR; no step writes data.

| # | Change | Effect on builds and planner | Negative controls (mutation → failing test) |
|---|---|---|---|
| 1 | `PLAN_STATE` gains the MASTER words and the 5 `skill_effect` words, with reasons | none (report) | drop `FINDING_CLEARED` → unmapped-word test fails; map `GUIDANCE_ONLY` to `CONNECTED` → rule test fails; drop `NOT_CONFIGURED` → MASTER-coverage test fails |
| 2 | `AgentRole.agent_keys`; `_EXTRA_VERIFIERS` absorbed (the 3 names are mapped to existing agents; `AGENTS` stays 54; the 25 skills' verifiers resolve); report of the 32 skills whose `primary_agent` lacks them in `allowed_skills` and of the **289 skills allowed to no agent** (a finding list, not a failure; no permission changed) | none for builds; **closure files change** (`agents.py`), `digest()` equal | unknown key in `agent_keys` → fails; bound role with `()` and no reason → fails; verifier outside both namespaces → fails |
| 3 | `SkillSpec.skill_key`. Orphans are linked through `implementation_location` **only where every `status_of` result stays the same**. Every other runtime skill and gate unit goes into `UNLINKED` (key → reason) in `agent_os/skills.py`: today up to 20 runtime skills and 31 units. A generated cross-reference doc with a currency test (AGENTS.md rule 3 pattern). Files edited: `skill_catalog.py` and `agent_os/skills.py` (outside the closure today); regenerated: `AGENT_OS_REGISTRY.json` (`implementation_location`, a byte-compared data input) and `TRUTH_MATRIX.json` (`implementation`, for the up to 16 targets in its rows). | none for builds; `status` and truth-matrix row statuses identical for every record (asserted); prompts unchanged; **source identity changes** through the data input, `digest()` equal | a new orphan missing from `UNLINKED` → fails; a link that moves a status (e.g. `accessibility_design` NOT_IMPLEMENTED → IMPLEMENTED) → the status-equality test fails; alias to an unknown key → fails; hand-edited cross-reference → currency test fails |
| 4 | MASTER statuses by the explicit rule of section 3; `render_truth_files` output (`MASTER_*_REGISTRY.json`, `M4_95_MACHINE_TRUTH.json`) regenerated; `version` asserted byte-identical | spec `version` unchanged (asserted); **closure files change**, `digest()` equal; MASTER status words may change in the regenerated files, listed per entry in the PR | hard-code PARTIAL back → derived-status test fails; change `version` → identity test fails; map an Agent OS word to a non-`CapabilityStatus` value → fails |
| 5 | `plan_state` added to `AGENT_OS_REGISTRY.json` rows and to `registry_audit` output, from section 4. `vstatus or CONNECTED` removed: with no snapshot, the 14 CONNECTED runtime skills show IMPLEMENTED. `status` and `TRUTH_MATRIX.json` untouched. Also the snapshot sha256/digest check, the expiry fallback and the daily `as_of` freshness check | **none for the planner**; `AGENT_OS_REGISTRY.json` (a byte-compared gate data input) changes, `digest()` equal | set `plan_state` CONNECTED for `file_create` → router/feasibility output **identical** (B1 control); restore `vstatus or CONNECTED` → fails; `GUIDANCE_ONLY` reaches CONNECTED → fails; self-verified or recorder self-written task counted → fails; snapshot without a resolvable successful main run → refused; staleness from today instead of `as_of` → fails |
| 6 | **HELD for the owner**: delete MASTER modules and `registry_key`; `product_architect` reads Agent OS | changes the spec of new builds | designed after the decision |
| 7 | The review round's `skills` field (`product_review.py:252`) is built from **that round's own `skill_execution`**. `applied_skills()` is not changed: it still feeds `worker_tasks._skills_applied` (`:513-517`) and the evidence at `:1955`. Behind `OMNI_REVIEW_SKILLS_FROM_EXECUTION`, default off; an unknown value raises | off: byte-identical; on: the round lists the skills it ran. No prompt change; **closure file changes** (`product_review.py`; the flag is not in `FLAG_NAMES`), `digest()` equal with the flag off | flag on but field unfiltered → fails; unknown flag value accepted → fails; flag on changes `skills_applied` in build evidence → fails |
| 8 | A real cross-agent verification writer for `agent_tasks` (needed for any agent CONNECTED). **Design pending**: not designed here | — | — |
| 9 | Linking the orphans in `UNLINKED` whose link would move a `status` the planner reads. Each move gets the router's and feasibility's output before and after. **Owner decision**, not designed or built here | changes what the planner reports | — |

Order: 1-3 add links without moving any status (step 3 by the no-move rule, asserted); 4-5 move report-only words; 7 is the only step that touches build
evidence, and it is behind a flag.

**Step 4 as built (coordinator decision, 2026-12-23).** The MASTER words are **checked** against the rule, not computed
from it. `agents_registry.py` and `skills_registry.py` are on the build path (`product_architect.py:380-381`), so they
are not edited, and computing the words at build time would put the Agent OS audit on that path. Instead
`MASTER_AGENT_ALIASES` (`agent_os/agents.py`: 22 of 27 aliased, 5 with a reason) and `MASTER_SKILL_ALIASES`
(`agent_os/skills.py`: 47 of 104 aliased; the 2 PARTIAL with no honest alias keep their word with a reason; 55
NOT_IMPLEMENTED with no counterpart) feed `audit.master_findings`:
- a MASTER word **above** the rule is inflation. It fails `tests/test_v10_master_rule.py` and
  `python -m omni_prod.agent_os.audit`, which is the "Capability auditor" step of the required `test` job;
- a word **below** the rule is a held raise. It is listed, never applied without run evidence: 16 on 2026-12-23
  (8 agents, 8 skills). Those raises, with the permission table of step 2's 289 skills, go to the owner when the
  planner is ready to switch on.
The 11 hand-written PARTIAL agents and the 19 PARTIAL skills stay hand-written, and each passes the rule. `version`
stays `m4.95-v2` (asserted), and no generated MASTER file changes. Step 6 (delete MASTER) stays held for the owner.

## 6. What stays unchanged

- **No schema change.** Inputs read existing columns. Any later column or table is HELD for the owner.
- No provider, model, routing, pricing or budget change. No change to prompts or generated output. Steps 2, 3, 4, 5 and 7
  change the pipeline's source identity (closure files or a data input) but not `digest()`.
- **The planner sees the same inputs.** `status`, `allowed_skills`, the truth-matrix row statuses, and router,
  feasibility and supervisor decisions are unchanged (step 5 control). `AGENT_OS_REGISTRY.json` and `TRUTH_MATRIX.json`
  do change as files: steps 3 and 5 regenerate them with their generators.
- No production write. Production reads only through the snapshot workflow running the one aggregate script
  (`scripts/skill_effect_aggregate.py`), after the owner decides.
- The required checks (`test`, `validate`) and the frozen workflows are not touched.

## 7. Risks

1. **Report drop reads like a regression.** Step 5 shows 14 runtime skills as IMPLEMENTED instead of CONNECTED. That is
   honest (law 4). The PR must say so.
2. **Two status fields can be misread.** A reader may take `plan_state` for `status` or the reverse. Mitigation: the
   planner never imports `plan_state` (a test greps `omni_prod/planning/` and `conversation/supervisor.py`), and the
   docs name which field each consumer reads.
3. **Snapshot provenance and age.** It is resolved through the Actions API and dated by `as_of`. If no workflow is
   approved, CONNECTED stays empty: an honest, permanent IMPLEMENTED.
4. **Alias mapping is judgement.** Keys barely overlap (2 and 0). The aliases live in the one module of each concern:
   - `MASTER_AGENT_ALIASES` (all 27 MASTER agents, including the 9 that no `registry_key` reaches) is in
     `agent_os/agents.py`;
   - `MASTER_SKILL_ALIASES` (all 104 MASTER skills, which have no link field today) and `UNLINKED` are in
     `agent_os/skills.py`.
   Each alias row cites the code symbol both sides name. Rows without one are listed for review, not guessed.
5. **289 skills allowed to no agent.** This may mean dead taxonomy or a missing permission. Step 2 only reports it.
   Granting permissions changes runtime behaviour and is a separate PR with its own review.
6. **MASTER on the spec path.** Step 4 asserts `version`; step 6 is held.
7. **Negative-controls budget.** On `341c4b4` the slowest of 30 shards plans 283.92 s against the 284 s cap; each step
   adds controls and may need the next shard (#843 adds the 31st). A shard is never added by these steps on their own.
8. **Effect ≠ cause.** `FINDING_CLEARED` shows the repair loop cleared a probe's finding (`skill_effect.py:9-11`).
   CONNECTED means exactly that, nothing more.
9. **Seam with #829.** The tool engine reads the same snapshot and threshold. The `PROBES[*]['skill']` move is one joint
   PR after step 3, so neither design edits `probe_manifest.py` alone.

## 8. What I could not verify (honest list)

- No production data was read. Whether any skill has `FINDING_CLEARED`, or any agent a cross-verified task, is
  **unknown**. Step 5's effect on the report is predicted, not measured.
- Rehearsal builds (`project_id='rehearsal'`): whether they reach `build_jobs` at all, and how to exclude them: not traced.
- Whether gate-unit results reach `skill_execution`: not traced.
- Why 289 skills are allowed to no agent: not investigated.
- Counts from #811 used without re-counting: 19 PARTIAL MASTER skills, 31 gate units,
  49 gate targets, 14 CONNECTED runtime skills (also in AGENTS.md law 4).
- #810 and #812 were not read; #829 was read only for the seam (its diff lines on skills and probes).
- No test suite was run: a documents-only push (CLAUDE.md §2 rule 8).

## 9. Commands (re-runnable)

```bash
python3 -c "import sys; sys.path.insert(0,'.')
from omni_prod.agent_os.agents import AGENTS; from omni_prod.agent_os.skills import SKILLS
from omni_prod import agent_catalog as ac, skill_catalog as sc, skills_runtime as sr
print(len(AGENTS), len(ac.CATALOG), len(SKILLS), len(sc.CATALOG), len(sr.WEB_SKILLS), len(sr.CREW_SKILLS))
print(sum(1 for s in sr.WEB_SKILLS + sr.CREW_SKILLS if s.static_checks))
ak = {a.agent_key: a for a in AGENTS}; allowed = {x for a in AGENTS for x in a.allowed_skills}
mm = [s for s in SKILLS if s.primary_agent and s.skill_key not in ak[s.primary_agent].allowed_skills]
print(len(mm), sum(1 for s in mm if s.skill_key not in allowed))
print(sum(1 for s in SKILLS if s.verifier_agent and s.verifier_agent not in ak))
print(sum(1 for s in SKILLS if s.implementation_location and all(t.startswith('omni_prod.skills_runtime:') for t in s.implementation_location)))
import omni_prod.skills_runtime as R; named = {t.split(':')[1] for s in SKILLS for t in s.implementation_location if t.startswith('omni_prod.skills_runtime:')}
sym = {getattr(R, n).key: n for n in dir(R) if type(getattr(R, n)).__name__ == 'Skill'}
print(sorted(named), sum(1 for s in sr.WEB_SKILLS + sr.CREW_SKILLS if sym[s.key] not in named))
print(len({s.skill_key for s in SKILLS if 'omni_prod.skills_runtime:TEXT_LOCALE' in s.implementation_location}))
print(sum(1 for s in SKILLS for t in s.implementation_location if 'skill_units' in t))"
# -> 54 61 427 137 20 5 / 7 / 321 289 / 25 / 15 / [5 names] 20 / 6 / 0
grep -n "CapabilityStatus.PARTIAL" omni_prod/agents_registry.py | wc -l     # 11
grep -n "vstatus or CONNECTED" omni_prod/registry_audit.py                  # 314
python3 -c "import sys; sys.path.insert(0,'.'); from omni_prod.system_map import plan_state; plan_state('PARTIAL')"   # raises
```

## 10. Decisions

Decided by the coordinator (2026-12-20, in the review of `89cf336d`); the owner may override:
1. The one-module choices of section 2, with `status` and `plan_state` kept apart (B1).
2. Unmapped roles: each is mapped, or gets `agent_keys=()` with a reason.
3. N = 3 builds within 30 days of the snapshot's pinned `as_of`.

4. `status` ≥ IMPLEMENTED is a precondition, not a ceiling; VERIFIED needs both ladders (SF-A).
5. MASTER `LIVE` keeps `LIVE → VERIFIED`; the `plan_state` API is unchanged (SF-E).
6. The nightly filter is `economics_quote.components.nightly_selftest` only, never `founder_test` (SF-F).
7. Steps 1-3 link an orphan only where no `status` moves; every other orphan is listed in `UNLINKED` with a reason, and
   the test fails only on a new orphan missing from it (revision 4, B1).

**Owner decisions only:**
8. Read-only production aggregate reads of `build_jobs` and `agent_tasks` that feed `plan_state`.
9. A read-only production DB credential held by a GitHub workflow, the only way to give the snapshot provenance (B2).
10. Step 6: deleting MASTER (later, separately).
11. Step 9: any link that moves a `status` the planner reads.
