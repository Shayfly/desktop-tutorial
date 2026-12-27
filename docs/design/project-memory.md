# Project memory: design (phase 1, documents only)

Author: Claude Code, 2026-12-20. Base: main `81bdea7`. Stage: V10 owner directive, "project memory" (relayed by the
orchestrating session). The owner's hold applies: no schema change, no change to money, pricing or providers.
This file changes no code. Line numbers are at `81bdea7`.

Revision 2 (same day) follows the coordinator's review of `ddd3a4d`, which came back CHANGES-REQUIRED:
- `memory_fix_lost` is now advisory;
- an unavailable section fails closed;
- the worker's key binding is stated;
- brand comes from the approved brief;
- three false claims are corrected (section 2);
- `record` gets a step to turn it on on the worker host (M2b);
- `inject` also covers the free-repair path;
- retention is settled.

Revision 3 follows the re-review of `6f7c250`:
- `memory_fix_lost` now has a stored, model-free input (`fix_marks`);
- an unavailable section makes it report "not checked";
- nits fixed.

Goal, in the directive's words: a customer's project should remember decisions, brief, brand, fixes and what failed,
across builds and modifications.

## 1. What is stored today, per project

Two keys name a project:
- **The public id** (`creator_projects.id`) keys the conversation, the brief and the approvals.
- **The internal key** keys builds, versions and modifications. It is a one-way hash,
  `'tenant_' + sha256(owner_id + '\0' + project_id)[:24]` (`omni_prod/account_tenant.py:100-103`).

`build_requests` holds both keys (`public_project_id`, added in `015_...sql:28` and required for a bound build by
`020_...sql:51-52`), so the worker can join one to the other.

| What | Where it is written | Key |
|---|---|---|
| Conversation, every turn, with the interpreter's reading | `intake_messages` (`036_intelligence_plane.sql:26-38`) | public |
| Brief: every field with its source (`message`, `answer`, `delegated`, `default`), immutable revisions | `project_briefs` (`030_project_briefs_and_approvals.sql:13-25`; the trigger at `:31-40`) | public |
| Brand inside the brief: `style`, `color`, `font`, `logo`, `references` | the brief's questions (`omni_prod/discovery.py:251-286`) | public |
| Approval binding one brief revision to one build contract | `build_approvals` (`030_...sql:42-58`; `brief_id`, `brief_revision`, `brief_fingerprint`, `build_contract_id` at `:46-50`) | public |
| Chosen logo kit and uploaded photos | object storage plus `conversation_attachments` (`038_...sql:12`), bound by markers in the build prompt | public |
| Direction sketches (copy and direction, per brief revision) | `direction_sketches` (`049_direction_sketches.sql:12-38`) | public |
| Account profile (`business_name`, language) | `creator_profiles` (`054_creator_profiles.sql:8-18`) | account |
| Build request, both keys, contract id | `build_requests` (`015_...sql:28`, `020_...sql`) | both |
| Build row and its evidence | `build_jobs` (`001_control_plane.sql:1`), `build_jobs.evidence_json` (`013_durable_async_builds.sql:41`) | internal |
| Keys of `evidence_json` on a finished build | `billing`, `economics_*`, `cost_data_missing`, `skill_gates`, `g_apple`, `runtime_load`, `rtl_verify`, `app_states`, `app_design`, `click_flow`, `asset_plan`, `generated_icons_dropped`, `repair_strategy`, `build_rescue`, `image_weight` (`worker_tasks.py:2155-2199`); `gate_waste`, `product_review`, `browser_check` (`:2010-2016`); `checkpoint`, `recovery`, `checkpoint_build_id` (`:1531-1536`); `execution_plan` (`:2371`); `resume_from` (`investor_app.py:3834`) | internal |
| Failure record of a FAILED build, when `OMNI_BUILD_INCIDENTS` is `record` or `issue` | `evidence_json['build_incident']` (`omni_prod/build_incidents.py:1-30`, `:49`) | internal |
| Per-check results | `build_stage_results` (`035_...sql:13`) | internal |
| Versions (each repository, with its parent) | `project_versions` (`010_international_product.sql:13-20`) | internal |
| The ProductSpec a version was built against | `project_version_specs` (`016_durable_modifications.sql:17-22`), written at `worker_tasks.py:1946` | internal |
| Modifications: followup, classification, reason, status (ACCEPTED, REJECTED, FAILED...), error, evidence | `modification_requests` (`016_...sql:46-83`, `project_id` at `:48` is the internal key, `investor_app.py:4324-4327`); a rejection reason goes into `error_message` (`modification_repository.py:454-474`) | internal |
| Candidate of a modification not yet accepted | `modification_candidates` (`016_...sql:102`) | internal |
| Previews | `project_previews` (`014_real_running_preview.sql:7-17`) | internal |
| Agent runs and tasks | `agent_runs`, `agent_tasks` (`034_agent_runtime.sql`) | internal |
| **Unused table:** `project_memory(id, project_id, kind, content, source_version)` | `010_international_product.sql:21-29`. No code in `omni_prod/` writes or reads it | - |
| **Unused table:** `agent_memory(project_id, agent_key, key, value)` | `034_agent_runtime.sql:53-60`. Its writer and reader `AgentRuntime.remember/recall` (`agent_os/runtime.py:265-277`) have no caller | - |
| **In-process memory:** `ProjectMemory` | `omni_prod/project_memory.py`. It is filled by `/api/demo/build` and `/api/live/build` (`investor_app.py:842-843`, `:1025-1041`). It is live in local development and tested (`tests/test_v24_international.py:22`, `:55`), and lost on restart | - |

**Retention.** There is no row deletion of these tables in `omni_prod/` or `infra/`:
- The only `DELETE FROM` statements touch `media_provider_submissions`, `category_adjacency` and `rate_limit_counters`
  (grep at `81bdea7`).
- `019_project_lifecycle.sql:5-8` only adds `archived_at`, `deleted_at`, `retention_until` and `tombstone_reason` to
  `creator_projects`.

So every row the digest needs survives, and the derived design below loses nothing to retention today.

## 2. What a later build or modification actually reads back

**A new build** (`_run_live_build_job`, `worker_tasks.py:1469`):
- **Prompt.** It reads the prompt of its bound build contract (`:1516`). That prompt is made at admission:
  `_brief_prompt` → `discovery.build_prompt` on the brief revision the customer approved (`investor_app.py:3422-3437`,
  called at `:3598`). So the brief and the brand carry across builds.
- **Logo and photos.** It reads them through markers in that prompt (`uploaded_assets.install`,
  `uploaded_assets.py:70`; `logo_picker.install`, `logo_picker.py:428`).
- **Another build's checkpoint, only when the customer resumes.** `resume_from_build_id` binds the source build's
  checkpoint at admission (`investor_app.py:3756-3760`, `:3834`). The worker reads it through
  `build_checkpoint.read_claim` (`build_checkpoint.py:187-199`). This is a resume of the same contract, not memory of
  the project's history.
- **Quarantine history.** It asks whether an EARLIER build of any project quarantined the same probe
  (`_install_quarantine_history`, `worker_tasks.py:329-345`). The query is global, not per project.
- **What it does not read:** the current version, accepted or rejected modifications, or why the last build failed.
  It generates the repository from scratch and commits it as a child of the current version (`:1944-1949`).

**A modification** (`_run_modification_job`, `worker_tasks.py:2573`):
- It reads the source version's repository, its spec and the followup text (`:2586-2641`).
- Acceptance already reads the approved contract and the modification lineage. `contract_scope_for_version`
  (`:3101-3122`) walks `modification_requests.promoted_version_id` back to the contracted build (`:3065-3090`). It
  returns the approved roles, defaults and contract prompt, and is installed on the behaviour acceptance (`:2615-2621`;
  `behavior_acceptance.py:189`, `:229`).
- What is blind is the generators:
  - the evolver sees only `{spec, repository summary, change_request}` (`product_evolution.py:79-82`);
  - the free-repair path (`run_free_repair`, `modification_engine.py:253-256`) sees the spec, the repository and the
    failures.
  Neither sees the approved brief or brand, earlier rejected or failed changes, or build failures.

**The conversation** (`ConversationSupervisor`):
- It reads up to 500 earlier turns (`conversation/supervisor.py:1024`, `:1271`) and the latest brief.
- It reads one line of build state: id, status, phase and task counts, plus `latest_version_id`
  (`investor_app.py:2768-2788`, the version at `:2776-2785`; used at `supervisor.py:4622-4628`).
- It does not read why a build failed or what modifications were made.

**The read model** `GET /api/v28/projects/{id}/memory` (`investor_app.py:3236-3244` → `conversation/memory.py:35-84`):
- It shows ten sections and is authorized through the caller's bearer token.
- Nothing in a build, a modification or the conversation reads it. The deployment check asserts its
  `schema == 'project-memory/1'` (`tools/deployment_verify.py:425`; the stub in
  `tests/test_deployment_verification.py:410` hard-codes the same id).
- It has no section for modifications, failures or brand. A database error in a section becomes the string
  `'unavailable'` (`memory.py:28-33`).

## 3. Gaps

Each gap is inferred from code at `81bdea7`; section 7 says what that leaves unverified.

1. **Accepted fixes are lost on the next full build.** An accepted modification becomes a version
   (`modification_repository.py:342`). The next build regenerates from the approved brief and never reads that version
   or its followup. The fix disappears unless the customer also wrote it into the brief. This is the largest gap.
2. **Rejected and failed changes are not remembered.** `modification_requests` keeps the followup, the status and the
   reason. No generator reads them, so the same unwanted change can come back.
3. **Why a build failed is not fed forward.** `error_code`, `error_message` and `evidence_json['build_incident']` stay
   on the failed row.
4. **The modification generators are blind to the brief and the brand.** Acceptance already receives the approved
   contract; the evolver and free repair do not.
5. **Three memory stores and no consumer** (`project_memory`, `agent_memory`, the in-process `ProjectMemory`). Law 9:
   do not add a fourth.
6. **The read model has the data and no reader in the build path.** It is the natural single place to extend.
7. **Quality findings of the last READY build** (`skill_gates`, `g_apple`, `click_flow`) are not offered to a later
   modification.

## 4. Recommended design, with no schema change

**One read model, derived and never hand-written (working rule 3).** Extend `omni_prod/conversation/memory.py`; do not
add a module or a table.

**Keys, bound without a bearer token.** The worker has no bearer token, so it never calls `resolve_project_key`:
- A build holds the internal key in its request (`worker_tasks.py:1499`). `public_project_id` is optional there
  (`:1514`, `request.get`). Only a bound request is sure to have it: the column is nullable (`015_...sql:25-28`), and
  the trigger requires it only for a contract-bound request (`020_...sql:51-52`). Memory is built only for a bound
  request; an unbound (legacy) one reports `missing: ['public_project_id']` and nothing is injected.
- A modification holds the internal key. Its public id is the `public_project_id` of the contracted
  `build_requests` row that `contract_scope_for_version`'s lineage reaches (`:3084-3090`). That lookup is one more
  column in the same query, not a new one.

The pair (public id, internal key) used for the digest must be the pair on that request row. A digest is never built
from a key that the row does not carry.

**New sections in `snapshot()`, all read-only:**
- `modifications`: rows of `modification_requests` for the internal key, newest first, at most 20. Each has
  `followup` (first 500 chars), `classification`, `status`, `reason` (`error_message` for REJECTED or FAILED),
  `promoted_version_id` and `at`.
- `failures`: FAILED `build_jobs` rows, at most 5. Each has `build_id`, `error_code`, `error_message` (redacted,
  300 chars) and the incident signature if there is one.
- `brand`: `style`, `color`, `font`, `logo` and `references`, with their source, taken from **the brief revision bound
  to the approved contract**. Builds and modifications reach it the same way: version lineage → contract id
  (`contract_scope_for_version`'s `contracted` CTE, `worker_tasks.py:3084-3090`) → `build_approvals.brief_id`
  (`030_...sql:46-50`) → `project_briefs`. A build enters that chain at its own contract id. It never reads the latest
  draft brief, which may hold unapproved edits. The section also gives the logo kit sha256 and the attachment ids from
  that brief's prompt markers.

**The digest.** A new pure function, `digest(snapshot, *, max_chars=4000)`, returns
`{text, sha256, sections, missing}`. Its priority order:
1. accepted fixes, which must survive;
2. rejected and failed changes ("do not repeat");
3. brand;
4. the last failure reason.

A section cut for size is counted in `sections`; nothing is dropped silently.

**Fail closed.** For the build path, `snapshot()` keeps its `'unavailable'` string for the page, but `digest()`
raises nothing and returns the missing sections in `missing`. The worker then acts on it:
- `record` stores `missing` in the evidence.
- `inject` with any of `modifications`, `failures` or `brand` missing injects **nothing**. It logs one ERROR line and
  stores `{'injected': False, 'missing': [...]}`. A digest that silently has no fixes is never given to a model.

**Schema version.** The page gains keys, so `SCHEMA` becomes `'project-memory/2'`. `tools/deployment_verify.py:425`
and the stub in `tests/test_deployment_verification.py:410` move with it in the same PR.

**One flag, closed values:** `OMNI_PROJECT_MEMORY = off | record | inject`. Unset means `off`; any other value raises
(CLAUDE.md section 3).

| Mode | Behaviour |
|---|---|
| `off` | Byte-for-byte today's behaviour. No read happens. |
| `record` | At the start of a build or modification the worker computes the digest and stores only `{sha256, chars, sections, missing}` in `evidence_json['project_memory']`, never the text. Generation is unchanged. |
| `inject` | As `record`, and the text also reaches the generators below. |

**Where `inject` puts it:**
- **Modification, both generators.** The evolver payload gains `project_memory` (`product_evolution.py:82`), and so
  does the repairer of `run_free_repair` (`modification_engine.py:253-256`). This reuses the channel that already
  carries the approved contract to acceptance (law 9), with no second lookup.
- **New build.** The digest goes in as engine context, beside `install_facts`. It does NOT go into the contract
  prompt, so the approved contract (`worker_tasks.py:1512-1513`) and gate 1 stay unchanged.
- **`memory_fix_lost`, advisory only (coordinator's decision), model-free.**
  - **What exists today is not enough.** `ChangeAssessment.acceptance_ids` (`change_policy.py:8-12`) is never stored:
    `CandidateOutcome.to_evidence_dict` (`modification_engine.py:66-86`) omits it. The stored diff holds only paths
    (`modification_diff.py:31-41`). Acceptance ids are also per spec, so they cannot be matched against a from-scratch
    rebuild.
  - **What is stored (M2).** When a modification completes, the worker computes `fix_marks` from the source and
    candidate repositories it already holds, and writes it into the change's own
    `modification_requests.evidence_json` (an existing JSONB column, no schema change). `fix_marks` is at most 8 text
    fragments that the change ADDED. Each fragment is a line present in the candidate and absent from the source,
    whitespace-collapsed and lower-cased, at least 16 characters long, taken from text files only (`.html`, `.css`,
    `.js`, `.ts`, `.tsx`, `.jsx`, `.json`, `.md`), and not a pure import, bracket or comment line. The fragments are
    chosen deterministically: the longest first, then by path. The same record holds the acceptance criterion texts
    (not ids) that the assessment referenced, for the digest only.
  - **What is compared (M4).** For each ACCEPTED change in the digest, the check counts how many of its `fix_marks`
    occur, after the same normalisation, anywhere in the rebuilt repository's text files. The result is
    `{modification_id, found, total}`. A change with `found == 0` is listed in
    `evidence_json['project_memory']['fix_lost']`. The check is substring search only: no model call, no file-by-file
    diff, no score.
  - **Older changes.** An accepted change without `fix_marks` (completed before M2), or with an empty list (it only
    deleted, or only touched binary files), is listed as `not_checkable`, never as lost or found.
  - **Missing data.** When the `modifications` section is unavailable, `fix_lost` is the string
    `'not checked: modifications unavailable'`, never `[]`.
  - The build's status never changes. A failed build releases credits and books the provider cost as company loss
    (`resolve_billing`, `worker_tasks.py:682-693`), so a blocking check would be a money change.
  - A blocking version is held for the owner (section 5).

**Privacy:**
- The digest is customer text of one project, read only through the key pair bound on the request row.
- It never goes into `build_incident`, logs or GitHub; its sha256 and counts may.
- The same rule covers `fix_marks`: they are fragments of the customer's code. They live only in the change's own
  `evidence_json`, never in `build_incident`, a log line or GitHub. A log line may name their count, never their text.
- `error_message` passes through `secret_redaction.redact` first.

**Cost.** `inject` adds up to about 4,000 characters, roughly 1,000 input tokens (an estimate, not measured), to each
generation call that receives it. That is a spend change, not a price change. `record` measures it on real builds
first. Switching `inject` on is the owner's decision.

## 5. Held for the owner

**H1, schema: a structured memory table.** It would extend the existing `project_memory` (010), not add a new table:
- add columns `build_id`, `modification_id` and `kind CHECK (kind IN ('decision','brand','fix','rejected','failure'))`;
- add a unique `(project_id, kind, source_id)`;
- write one row at each terminal event;
- add a down migration and its test (law 11).

What it would add: customer-visible "remember / forget this" edits, and one query in place of five joins. Retention
is not a reason today (section 1).

Its cost:
- a production Neon migration (backup branch, dry count, transaction, verification: CLAUDE.md section 5);
- four writers, each with its own negative control;
- a second copy of facts that are already stored.

Recommendation: not now.

**H2, product: should a rebuild start from the current version's repository instead of from scratch?** That closes
gap 1 at its root, but it changes what "rebuild" means to the customer.

**H3, money: a blocking `memory_fix_lost`.** Failing a build on a lost fix releases credits and books company loss
(`worker_tasks.py:682-693`). It is held together with H2.

**H4, spend: switching `inject` on**, after `record` has measured the token cost.

## 6. Migration plan: small, reversible PRs

Every PR:
- has tests on the real path (working rule 2);
- has negative controls in `tests/negative_controls/project_memory_*.json`, each of which mutates the change itself,
  not a guard around it;
- is undone with one `git revert`.

Builds are unchanged until the flag moves.

| PR | Content | Behaviour change | Negative controls (each mutation must turn a test red) |
|---|---|---|---|
| M1 | `snapshot()` gains `modifications`, `failures` and `brand` (from the approved revision); `digest()` is pure and wired to nothing; `SCHEMA` becomes `project-memory/2` together with `deployment_verify.py:425` and `tests/test_deployment_verification.py:410` | The memory page gains three keys and a new schema id | the `modifications` query filters on the public id instead of the internal key, so its rows vanish; the REJECTED filter is dropped; `brand` reads `briefs.latest()` instead of following lineage → contract → `build_approvals.brief_id`; the `max_chars` bound is dropped; brand is ordered before accepted fixes; redaction of `error_message` is skipped; an `'unavailable'` section is reported as present instead of in `missing` |
| M2 | The `OMNI_PROJECT_MEMORY` parser; `record` in the build and modification jobs (sha, chars, sections and missing go into evidence); keys bound from the request row; `fix_marks` written into each completed change's `evidence_json` | Only with `record`; generation unchanged | an unknown value parses; `off` performs a read; the text (not the sha) is stored; the modification job takes its public id from somewhere other than the contracted request row; an unbound request without `public_project_id` gets a digest; `fix_marks` takes lines the source already had; `fix_marks` order depends on dict order (it is not deterministic); a `fix_marks` fragment appears in a captured log line (`caplog`) of the modification job |
| M2b | `infra/worker-host/write-env.sh` writes `OMNI_PROJECT_MEMORY=record` when it is absent (the pattern at `:119`), with `tests/test_write_env_project_memory.py` modelled on `test_write_env_build_incidents.py`. Recorded as a coordinator decision under the owner's V10 order to build project memory, corrected on #836's review: `record` runs for the owner's account only; it writes the digest's sha256, size, sections and missing into each build's and change's `evidence_json['project_memory']`, and, for a change that reaches READY_FOR_REVIEW, `evidence_json['fix_marks']` (up to 8 added code lines and 8 criterion texts, through `secret_redaction.redact`), which the change's status API returns to the project's owner. No model call and no spend. `inject` stays H4. | `record` turns on at the next worker deploy | the line writes `inject`; the line overwrites an existing value |
| M3 | `inject` for modifications: the evolver payload and `run_free_repair`'s repairer; fail closed on `missing` | Only with `inject` | the free-repair path is left without the digest; a digest with a missing section is injected; another project's rows reach the digest |
| M4 | `inject` for new builds, as engine context, plus the advisory, model-free `memory_fix_lost` over `fix_marks` | Only with `inject` | the digest enters the contract prompt (the fingerprint changes); a change with `found == 0` does not appear in `fix_lost`; a lost fix changes the build status; with `modifications` unavailable, `fix_lost` is `[]` instead of `'not checked: modifications unavailable'`; a change without `fix_marks` is reported as lost instead of `not_checkable`; the check makes a model call (the gateway's call counter rises); a digest with a missing section reaches the build's engine context |
| M5 | Conversation `status` names the failed build's error code in plain words | Read only, behind `inject` | the reply carries the raw, unredacted `error_message`; the reply omits the code for a FAILED build |
| M6 (later) | Remove the unused `AgentRuntime.remember/recall` and point `ProjectMemory`'s callers at the derived model, or keep it local-only with a stated reason; declared deletions | Not dead code only: it changes what `/api/projects/{id}/memory` answers in local development (today the in-process store). `AgentRuntime.remember/recall` removal is dead code. | a caller of the removed methods still imports; `/api/projects/{id}/memory` still answers from the in-process store after the switch |

Order: M1 → M2 → M2b → measure `record` → the owner decides H4 → M3 → M4. M5 and M6 are independent.

## 7. What I could not verify

- **Production schema:** I did not check that migrations 010 and 034 are applied on Neon, or that `project_memory` and
  `agent_memory` are empty there. No query was run.
- **Gap 1 in production:** I read the code; I did not reproduce it with a real accepted modification followed by a
  full build.
- **The modification followup and the conversation:** I inferred that a followup is not written to `intake_messages`
  (`investor_app.py:4271-4330` writes `modification_requests` only). I did not run it.
- **Direction sketches:** I found no reader of `direction_sketches.copy` in the worker (grep). I did not confirm
  whether the chosen copy reaches the build some other way.
- **The `fix_marks` signal:** I have not measured how often a correct rebuild keeps a fix while rewording all of its
  added lines. That would read as a false "lost", which is acceptable only because the check is advisory. `record`
  data can measure the rate before anyone proposes a blocking check (H3).
- **Token size and effect:** the token size is an estimate, measured by `record` (M2, M2b). Whether `inject` improves
  results is not measured (inbox/016 quality bar).
