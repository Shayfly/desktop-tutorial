# Project memory: design (phase 1, documents only)

Author: Claude Code, 2026-12-20. Base: main `81bdea7`. Stage: V10 owner directive, "project memory" (relayed by the
orchestrating session). The owner's hold applies: no schema change, no change to money, pricing or providers.
This file changes no code. Line numbers are at `81bdea7`.

Goal, in the directive's words: a customer's project should remember decisions, brief, brand, fixes and what failed,
across builds and modifications.

## 1. What is stored today, per project

Two keys name a project. The public id (`creator_projects.id`) keys the conversation and the brief. The internal key
(what `_v28.resolve_project_key` returns) keys builds, versions and modifications. Section 5 relies on that split.

| What | Where it is written | Key |
|---|---|---|
| Conversation, every turn, with the interpreter's reading | `intake_messages` (`infra/postgres/036_intelligence_plane.sql:26-38`) | public |
| Brief: every field with its source (`message`, `answer`, `delegated`, `default`), immutable revisions | `project_briefs` (`030_project_briefs_and_approvals.sql:13-25`; the update trigger at `:31-40`) | public |
| Brand inside the brief: `style`, `color`, `font`, `logo`, `references` | the brief's questions (`omni_prod/discovery.py:251-286`) | public |
| Approval of a brief revision for a build | `build_approvals` (`030_...sql:42-58`) | public |
| Chosen logo kit and uploaded photos | object storage plus `conversation_attachments` (`038_...sql:12`), bound by markers in the brief prompt | public |
| Direction sketches (copy and direction, per brief revision) | `direction_sketches` (`049_direction_sketches.sql:12-30`) | public |
| Account profile (`business_name`, language) | `creator_profiles` (`054_creator_profiles.sql:8-18`) | account |
| Build row and its evidence | `build_jobs` (`001_control_plane.sql:1`) and `build_jobs.evidence_json` (`013_durable_async_builds.sql:41`) | internal |
| Keys of `evidence_json` on a finished build | `billing`, `economics_*`, `cost_data_missing`, `skill_gates`, `g_apple`, `runtime_load`, `rtl_verify`, `app_states`, `app_design`, `click_flow`, `asset_plan`, `generated_icons_dropped`, `repair_strategy`, `build_rescue`, `image_weight`, `execution_plan`, `gate_waste`, `checkpoint`, `recovery` (`omni_prod/worker_tasks.py:2155-2199`, `:1531-1534`, `:2371`) | internal |
| Failure record of a FAILED build (only when `OMNI_BUILD_INCIDENTS` is `record` or `issue`) | `evidence_json['build_incident']` (`omni_prod/build_incidents.py:1-30`, `:49`) | internal |
| Per-check results | `build_stage_results` (`035_...sql:13`) | internal |
| Versions (each repository, with its parent) | `project_versions` (`010_international_product.sql:13-20`) | internal |
| The ProductSpec a version was built against | `project_version_specs` (`016_durable_modifications.sql:17-22`), written at `worker_tasks.py:1946` | internal |
| Modifications: the customer's followup, classification, reason, status (ACCEPTED, REJECTED, FAILED...), error, evidence | `modification_requests` (`016_...sql:46-83`); a rejection reason goes into `error_message` (`omni_prod/modification_repository.py:454-474`) | internal (`investor_app.py:4324-4327`) |
| Candidate of a modification not yet accepted | `modification_candidates` (`016_...sql:102`) | internal |
| Previews | `project_previews` (`014_real_running_preview.sql:7-17`) | internal |
| Agent runs and tasks | `agent_runs`, `agent_tasks` (`034_agent_runtime.sql`) | internal |
| **Unused memory store 1:** `project_memory(id, project_id, kind, content, source_version)` | `010_international_product.sql:21-29`. No code writes or reads it (grep of `omni_prod/` at `81bdea7`) | - |
| **Unused memory store 2:** `agent_memory(project_id, agent_key, key, value)` | `034_agent_runtime.sql:53-60`. The writer and reader are `AgentRuntime.remember/recall` (`omni_prod/agent_os/runtime.py:265-277`), and neither has a caller | - |
| **In-process memory (legacy):** `ProjectMemory` | `omni_prod/project_memory.py`; filled only by `/api/demo/build` and `/api/live/build` (`investor_app.py:842-843`, `:1025-1041`); lost on restart | - |

## 2. What a later build or modification actually reads back

**A new build** (`_run_live_build_job`, `worker_tasks.py:1469`):
- It reads the prompt of the build contract (`:1516`). The contract is compiled from the latest approved brief
  (`omni_prod/intake/contract.py:269`), so the brief and the brand carry across builds.
- It reads the logo kit and the uploaded photos through the markers in that prompt (`uploaded_assets.install`,
  `uploaded_assets.py:70`; `logo_picker.install`, `logo_picker.py:428`).
- Across builds it reads only one thing: whether an EARLIER build of any project quarantined the same probe
  (`_install_quarantine_history`, `worker_tasks.py:329-345`). That query is global, not per project.
- It does not read the project's earlier versions, its accepted or rejected modifications, or the reason its last
  build failed. It generates the repository from scratch and commits it as a child of the current version
  (`:1944-1949`).

**A modification** (`_run_modification_job`, `worker_tasks.py:2573`):
- It reads the source version's repository, that version's spec (`spec_repo.get`) and the followup text (`:2586-2641`).
- The evolver sees only `{spec, repository summary, change_request}` (`omni_prod/product_evolution.py:79-82`).
- It does not read the brief, the conversation, earlier modifications of the project (accepted, rejected or failed) or
  build failures.

**The conversation** (`ConversationSupervisor`):
- It reads up to 500 earlier turns (`conversation/supervisor.py:1024`, `:1271`) and the latest brief.
- It reads one line of build state: the latest build's id, status, phase and task counts (`investor_app.py:2768-2788`,
  used at `supervisor.py:4622-4628`).
- It does not read why that build failed or what modifications the customer made.

**The read model** `GET /api/v28/projects/{id}/memory` (`investor_app.py:3236-3244` → `conversation/memory.py:35-84`):
- It shows ten sections: conversation, approved requirements, assumptions, architecture, plan, agent execution, builds,
  versions, verification and cost.
- No build, modification or conversation turn reads it; only the deployment check does (`tools/deployment_verify.py:425`).
- It has no section for modifications, failures or brand.

## 3. Gaps

Each item is inferred from reading the code at `81bdea7` (section 7 says what that leaves unverified).

1. **Accepted fixes are lost on the next full build.** A modification the customer accepted becomes a version
   (`modification_repository.py:342`). The next build regenerates from the brief and never reads that version or the
   followup (section 2). So the fix silently disappears unless the customer also wrote it into the brief. This is the
   largest gap.
2. **Rejected and failed changes are not remembered.** `modification_requests` keeps the followup, the status and the
   rejection reason, but no later modification or build reads them. The same unwanted change can be proposed again.
3. **Why a build failed is not fed forward.** `error_code`, `error_message` and `evidence_json['build_incident']` stay
   on the failed row. The retry, the next build and the conversation never read them (the conversation sees only the
   status).
4. **A modification is blind to the brief and the brand.** The evolver gets the spec and a repository summary, not the
   brief's style, colour, font, logo or references, nor the customer's wording from the conversation.
5. **Three memory stores exist and nothing uses them** (`project_memory`, `agent_memory`, the in-process
   `ProjectMemory`). Law 9: reuse or retire them, and add no fourth.
6. **The read model has the data but no consumer.** `conversation/memory.py` already joins most tables for one project
   and is authorized per project. It is the natural single place to extend (law 9).
7. **Quality findings of the last READY build** (`skill_gates`, `g_apple`, `click_flow` in `evidence_json`) are not
   offered to a later modification. A modification can re-break what a gate had already flagged.

## 4. Recommended design, with no schema change

**One read model, derived and never hand-written (working rule 3).** Extend `omni_prod/conversation/memory.py`; do not
add a new module or table.

- `snapshot()` gains three read-only sections:
  - `modifications`: per row of `modification_requests` for the project's internal key, newest first, at most 20:
    `{followup (first 500 chars), classification, status, reason (error_message for REJECTED or FAILED), promoted_version_id, at}`.
  - `failures`: per FAILED `build_jobs` row, at most 5: `{build_id, error_code, error_message (redacted, 300 chars),
    incident signature if present}`.
  - `brand`: the latest brief's `style`, `color`, `font`, `logo`, `references` with their source, the bound logo kit
    sha256 and the attachment ids from the brief prompt markers.
- A new pure function `digest(snapshot, *, max_chars=4000) -> {text, sha256, sections}` builds a deterministic, bounded
  text block. Its priority order is: accepted fixes (they must survive), then rejected and failed changes ("do not
  repeat"), then brand, then the last failure reason. A section that does not fit is cut, and the cut is counted in
  `sections`, never dropped silently. It is the same idea as `ProjectMemory.context`, applied to durable data.
- It writes nothing. Memory is derived on read from the tables that already hold the truth, so there is no second copy
  that can drift. The unused `project_memory` table stays unused, as do `agent_memory` and the legacy in-process store.
  Retiring them is a separate change (it touches the demo and live paths), and one that `deletions_declared` will ask
  to have declared.

**One flag, closed values:** `OMNI_PROJECT_MEMORY = off | record | inject`. When it is unset it means `off`; any other
value raises. Section 3 of CLAUDE.md forbids a silent default.

| Mode | Build and modification behaviour |
|---|---|
| `off` | Byte-for-byte today's behaviour. No read happens. |
| `record` | The worker computes the digest at the start of a build or modification and stores `{sha256, chars, sections}` (not the text) in `evidence_json['project_memory']`. Generation is unchanged. This mode is used to measure. |
| `inject` | As `record`, and the digest text is also given to generation, as described below. |

**Where `inject` puts it:**
- **Modification:** the digest is added to the evolver's and the classifier's payload as `project_memory`
  (`product_evolution.py:82`, `modification_engine.py:244`).
- **New build:** the digest goes in as engine context, beside `install_facts` (`worker_tasks.py:~1600`). It is NOT put
  into the contract prompt, so the approved contract's fingerprint (`:1511`) stays the customer's approved text and
  gate 1 is unchanged.
  The build's acceptance gets a check that each accepted fix in the digest is still present. Each fix is a followup
  plus its promoted version, and the check is an LLM-free diff of the files that fix touched. If the check fails it
  fails loudly with `memory_fix_lost`. It is never a warning.
- **Conversation:** the `status` answer adds the failed build's code in plain words. This is read only.

**Privacy:**
- The digest is customer text. It is built only after `resolve_project_key` succeeds, from one project's rows.
- It never goes into `build_incident`, logs or GitHub. Its sha256 and counts may go there; its text may not.
- `error_message` passes through `secret_redaction.redact` first.

**Cost:**
- `inject` adds up to about 4,000 characters, roughly 1,000 input tokens (an estimate, not measured), to each
  generation call that receives it.
- That is a spend change, not a price change. `record` exists so that the size can be measured on real builds before
  `inject` is switched on, and switching it on is the owner's decision.

## 5. Option held for the owner (it needs a schema change; not proposed for now)

**H1: a structured memory table.** It would extend the existing `project_memory` (010) and not add a new table:
- add columns `build_id`, `modification_id` and `kind CHECK (kind IN ('decision','brand','fix','rejected','failure'))`;
- add a unique index on `(project_id, kind, source_id)`;
- write one row at each terminal event: brief approved, modification accepted or rejected, build failed;
- add a down migration and its test (law 11).

What it would add: memory that survives retention cleanup of `build_jobs` or `modification_requests`; customer-visible
"remember this / forget this" edits; and one query in place of five joins.

Its cost:
- a migration on production Neon (backup branch, dry count, transaction, verification: CLAUDE.md section 5);
- a writer on four terminal paths, each needing its own negative control;
- a second copy of facts that are already stored, which breaks "derived, never hand-written" unless a check compares
  the two copies.

Recommendation: do not do it now. The no-schema option covers every gap in section 3. Revisit if retention starts
deleting rows that memory needs, or if the owner wants the customer to edit the memory.

**H2, a product decision with no schema change:** should a new build start from the current version's repository
instead of from scratch? That would close gap 1 at its root, but it changes what "rebuild" means to the customer.
Until the owner decides, the digest plus the `memory_fix_lost` check is the safe form.

## 6. Migration plan: small, reversible PRs

Every PR has tests on the real path (no permissive double, working rule 2). Each one has negative controls in
`tests/negative_controls/project_memory_*.json`, and the PR is reverted with one `git revert`. Builds stay unchanged
until the flag is switched on.

| PR | Content | Behaviour change | Negative controls (each mutation must turn a test red) |
|---|---|---|---|
| M1 | `snapshot()` gains `modifications`, `failures` and `brand`, plus the pure `digest()` with nothing wired to it | The memory API response gets three more keys. Builds are untouched. | drop the REJECTED filter; read the public id in place of the internal key for `modification_requests` (cross-key leak); drop the `max_chars` bound; put brand before accepted fixes; skip redaction of `error_message` |
| M2 | The `OMNI_PROJECT_MEMORY` parser, and `record` in the build and modification jobs (`evidence_json['project_memory']` = sha, chars, sections) | Only with `record`, and generation is unchanged | an unknown value is accepted; `off` performs a read; the text (not the sha) is stored in evidence; the digest is computed before the project key is resolved |
| M3 | `inject` for modifications (evolver and classifier payload) | Only with `inject` | `inject` does not reach the payload; another project's rows reach the digest; `record` injects |
| M4 | `inject` for new builds, as engine context, plus the `memory_fix_lost` check | Only with `inject` | the digest enters the contract prompt (the fingerprint changes); a lost fix passes; the check runs with `off` |
| M5 | Conversation `status` names the failure code | Read only; behind `inject` or a separate switch the owner picks | the reply leaks `error_message` text without redaction |
| M6 (later) | Retire the unused stores (`project_memory` writer path, `AgentRuntime.remember/recall`, the legacy `ProjectMemory`), with declared deletions | Removes dead code only | the counter of declarations goes down |

Order: M1 → M2 → measure `record` on real builds → owner decides on `inject` → M3 → M4. M5 and M6 are independent.

## 7. What I could not verify

- **Production schema:** I did not check that migrations 010 and 034 are applied on Neon, or that `project_memory` and
  `agent_memory` are empty there. No query was run, not even read-only, in this phase.
- **Gap 1 in production:** I read the code; I did not reproduce it on a real project (an accepted modification
  followed by a full build). It needs one owner build to show it.
- **The modification followup and the conversation:** I inferred that a modification's followup is not written to
  `intake_messages` (the route at `investor_app.py:4271-4330` writes only `modification_requests`). I did not run it.
- **Direction sketches:** I found no reader of `direction_sketches.copy` in the worker (grep). I did not confirm
  whether the chosen copy reaches the build some other way, through the brief.
- **Token size:** the token cost of the digest is an estimate. `record` (M2) is there to measure it.
- **Whether `inject` improves the result:** this is not measured. The quality bar (inbox/016) requires a measurement
  before any claim. A before/after on the owner's briefs is the acceptance test of M3 and M4.
- **Retention:** I did not check whether retention (`019_project_lifecycle.sql`) or maintenance deletes
  `modification_requests` or `build_jobs` rows that the digest would need.
