# Tool engine: inventory and one registry (design, phase 1)

Status: DESIGN ONLY. No code changes in this PR. V10 owner directive, stage "tool engine". Base: main `81bdea7e`.
Written by Claude Code on 2026-12-20. Every `file:line` refers to main `81bdea7e`.

Scope: every tool that a build calls today, the one registry that should hold them, how a tool's status is derived
from real runs, and the migration. Agent and skill registries are out of scope. They belong to the parallel design
`docs/design/agents-skills-single-source.md`. Section 5 defines the seam between the two designs.

## 0. The main finding

**The models of the build path do not call tools.**
- Outside A2, no model request in `omni_prod/` declares `tools`, `tool_choice` or `input_schema`.
- The one request that does is A2 live search: `a2/search.py:158` sends `tools: [{google_search: {}}]`. It has no
  production caller (section 1.4).
- `supports_tool_calls: bool` (`intelligence/inventory.py:86`) is set to False.

The orchestrator code calls every tool on the build path. The one exception is the agentic repair loop
(`agentic_repair.py:175`). There the model picks one action per step from `ACTION_SCHEMA` (`:84-89`): `read`,
`search`, `edit` or `submit`. The code runs it through `_read` (`:107`), `_search` (`:123`) and
`_proposed`/`_apply` (`:138`/`:160`). `_check`, the consistency scan (`:168`), is **not** a model action: the code
runs it after every edit (`:228`).

In this document a "tool" is any step that the build runs to make or judge an output and that is not an agent's own
prompt. Examples: a sandbox command, a browser pass, a provider call, a validator, a repair helper, or a file write.

## 1. Inventory

Columns:
- **Cost:** where the money or time of the tool is recorded.
- **Failure:** where a failed run is recorded.
- **Seam:** the test that crosses the real boundary (law 2). "fake" means the only tests use a double, and the
  double is named.

Short names:
- **TA**: table `task_attempts` (`infra/postgres/027`). Rows are written by `attempt_ledger.persist_attempts`
  (`attempt_ledger.py:292`).
- **PUE**: table `provider_usage_events` (`017`).
- **PEA**: table `provider_execution_attempts` (`017`).
- **BSR**: table `build_stage_results` (`035`). It has one row per release-policy check, with status
  PASS, FAIL, NOT_RUN, UNKNOWN or NOT_APPLICABLE.
- **EJ**: `build_jobs.evidence_json`.

### 1.1 Sandbox execution

There is no npm, lint or typecheck step. The sandbox runs only the argv lists that the generated repository writes
into `.omni/project.json` under the keys `build` and `verify` (`project_manifest.py:36`). Installer commands are refused
before the sandbox starts (`dependency_policy.py:102`, `:427`).

| Tool | Entry | Caller | In → out | Cost | Failure | Seam |
|---|---|---|---|---|---|---|
| `sandbox.run` (docker) | `sandbox.py:147` | `sandbox_executor.py:300` (build), `:343` (verify); `sandbox_service.py:86` | source dir + argv → `SandboxResult(rc, out, err)` | none per command. TA keeps one `verification` row per **whole chain** run (`attempt_ledger.py:220-238`), with `latency_ms` only | rc 124 and "sandbox timed out" (`sandbox.py:173-180`), no exception | real docker: `test_m49_sandbox_security.py`, `test_m49_clean_room.py` (skipped without docker) |
| Local repo executor | `sandbox_executor.py:252` | chain, when no runner URL (`investor_app.py:893`) | repo + spec → `ExecutionReport` | as above | `AcceptanceFailure(<A-id>)` (`:317`); fake-command check (`:224`); zero-tests check (`:356`) | real: `test_m49_clean_room.py`. Fake `Runner`: `test_v22_sandbox_executor.py:13` |
| Remote sandbox client | `remote_sandbox.py:71` `_run`, `:97` `execute` | chain (`investor_app.py:890`) and every browser stage's `_run` | repo + argv + profile → HMAC POST /run | as above | `RemoteSandboxError` → TA `outcome='error'`; `SandboxRequestRejected` → `refused_report` (`:40`) | real policy, fake transport: `test_sandbox_callers_real_policy.py`. Fake `_OkSandbox`: `test_acceptance_coverage.py:29` |
| Sandbox service | `sandbox_service.py:51` | HTTP from the remote client | signed body → JSON | none | HTTP 401/400/413/503 (`:62-78`) | real endpoint, docker doubled: `test_images_as_files.py:322` |
| Request policy | `sandbox_request_policy.py:38`, `:108` | `remote_sandbox.py:72`; `sandbox_service.py:72` | repo/argv → None or raise | n/a | `SandboxRequestRejected`. The strict allowlist applies only with `OMNI_SANDBOX_STRICT_REQUEST_V1=1` | real: `test_sandbox_callers_real_policy.py` |
| Staged script | `sandbox_script.py:21` | preview, behaviour, visual, RTL, auth-form | repo + script → argv | n/a | `ValueError` | covered by the callers' tests |

### 1.2 Validators and gates (the production chain, `investor_app._verification_executor`, `investor_app.py:879`)

The chain is built in this order:
- `QualityAware(VerificationGroup(...))`
- threshold: `Dependency(Consistency(sandbox))`
- stages: Preview, Behavior, BrowserFlow, VisualQA, AuthForm (only with `OMNI_SITE_AUTH_V2`), ProductReview (only
  when a gateway exists)
- `RtlVerifyExecutor` is wrapped around the chain later (`worker_tasks.py:1766`).

| Tool | Entry | In → out | Cost | Failure | Seam |
|---|---|---|---|---|---|
| Consistency gate | `consistency_gate.py:474` | repo → in-process syntax, import and route checks | none | `CONSISTENCY` failure (`:453`); EJ `consistency_gate` | pure (no boundary) |
| Dependency gate | `dependency_policy.py:427` | repo → refuses installers | none | `UNSUPPORTED_DEPENDENCY`; no stage report of its own, only BSR `dependency_allowlist` | `test_dependency_policy.py` (not read) |
| Verification group | `verification_group.py:107` | threshold, then every stage | none | `<LAYER>_EXCEPTION` / `_unspecified` (`:79-90`) | real chain: `test_verification_group.py` |
| Preview smoke | `preview_smoke.py:261` | app start + GET / | chain TA row | `PREVIEW`; EJ `preview_smoke` | sandbox double `_LocalSandbox` (`test_preview_smoke.py:45`), one of the five law-2 fakes |
| Behaviour acceptance | `behavior_acceptance.py:202` | HTTP plan in sandbox | chain TA row | `BEHAVIOR`; EJ `behavior_acceptance` | fake `LocalSandbox` (`test_behavior_acceptance_in_build.py:67`), law-2 fake |
| Browser probe (forms/JS) | `browser_probe.py:446` | repo → `last_probe` | chain TA row | `BROWSER`; EJ `browser_check` | real Chromium: `test_browser_probe.py:84`, `test_browser_probe_crash_real.py:38`. Fake `_Inner` |
| Customer-view pass | `browser_probe.py:536` | probe view → verdict | as above | `GATE_WARN`/`GATE_NOT_RUN` log | as above |
| Visual QA (+full page `:621`, motion `:1093`) | `visual_qa.py:1207` | repo → findings + JPEG | chain TA row; screenshots go to object storage (`worker_tasks.py:380`) | `VISUAL` only for enforced rules; EJ `visual_qa` | real Chromium: `test_visual_qa.py:100`. Fake `_Inner`, law-2 fake |
| Click flow | `click_flow.py:1064` | two viewports → walk | not checked (section 6) | EJ `click_flow`; `AcceptanceFailure` in block mode (`:1114`) | real Chromium: `test_click_flow.py:290` |
| RTL verify | `rtl_verify.py:589` | browser measurement | chain TA row | `gate-RTL-verify` in block mode; EJ `rtl_verify` (`worker_tasks.py:2172`) | sandbox double `LocalSandbox` (`test_rtl_verify.py:93`): the real script and Chromium run, but the sandbox is replaced, as for preview smoke |
| Auth form | `auth_form_check.py:127` | sign-in at 320px/140% | chain TA row | `AUTH_FORM`; **`last_auth_form` reaches no evidence key** (grep) | no executor test |
| Quality gate | `quality_gate.py:203` | static score < 80 → `QUALITY` | none | EJ `gates.quality`; `quality_gate_failed` | fake inner `_Pass` (`test_quality_repairable.py:33`) |
| Security scan | `security_testing.py:22` | repo regex | none | EJ `gates.security`; `security_gate_failed` | real: `test_m49_clean_room.py` |
| Skill-unit gates (all 11 `WORKER_GATES`, section 1.6) | `skill_units/gate.py` | each unit's probe on every page | none | `gate-<G>-<unit>`; EJ `skill_gates` (`worker_tasks.py:2166`) | unit tests per unit |
| Markup/code probes | declared in `probe_manifest.py:14` and run by `skills_runtime` and `product_review` | page/source → findings | none | `product_review[].findings` | `test_frozen_run_conditions_20261110.py` |
| Round preflight | `round_preflight.py:43`, `:66`, `:129`, `:167`, `:255` | repo → findings and a narrow repair | the repair call is a TA `provider_call` | `_preflight_events` → EJ `failure_taxonomy` | `StaticChain` fake; the real chain only with fastapi (`test_round_preflight.py:196`) |
| Release policy | `release_policy.py:133` `build_report`, `:342` `persist` | the build's result → 18 `check_key`s across 12 stages (for example stage `visual`, check_key `browser_flow`, `:236`) | none | **BSR** rows, best effort (`worker_tasks.py:415-425`) | not mapped |

### 1.3 Model-backed tools (all routed through the gateway; cost lands in TA)

| Tool | Entry | Caller | Cost | Failure | Seam |
|---|---|---|---|---|---|
| Model channel | `routed_gateway.py:1123`/`:1133` → `model_gateway.py:587` | every agent via `TaskTaggedGateway` (`attempt_ledger.py:241`) | write-ahead TA row with tokens, provider-reported cost and latency; EJ `provider_usage`, `provider_spend_usd`; `build_jobs.actual_provider_cost_usd` | TA `outcome`/`failure_reason`; EJ `model_route_events` | real gateway, real PG, HTTP faked: `test_owner_costs_pg.py`. Live: `model-probe.yml` |
| Agentic repair actions | `agentic_repair.py:175` | `autonomous_core.py:780` | one TA `provider_call` per step (task `repair`); the actions themselves are not costed | EJ `agentic_repair.trace` (`worker_tasks.py:2000`) | fake `_Gw` (`test_agentic_repair.py:23`) |
| Output continuation | `output_continuation.py:54`, `:76` | `routed_gateway.py:79` | one TA row per continuation | `ContinuationRefused` | fake `Wire` |
| Design critic (vision) | `design_review.py:59` | `visual_qa.py:1297` | TA (task `review`) | `NOT_RUN` + reason; EJ `design_review` | fake `_Gw`; real gateway with fake urlopen (`test_design_review.py:57`) |
| Image-prompt translation | `image_prompt.py:145` | `worker_tasks.py:1644` | TA (task `general`) | `ImagePromptError`; `IMAGE_PROMPT_DROPPED` log | fake |
| Vision image match | `image_match.py:176` | `generated_images.py:1087` | TA (task `review`) | EJ `capabilities.image_match` | fake `Vision` |
| Shot fix | `shot_fix.py:636` | `investor_app.py:4735` (modifications) | `measured()` (`:115`) → evidence line; `apply_measured` | `ShotReadFailed`/`ShotError` | real PG: `test_shot_fix_pg.py` (transport double) |

### 1.4 Paid media and search tools

| Tool | Entry | Cost | Failure | Seam |
|---|---|---|---|---|
| Image generation stage | `capability_worker.py:66` → `capability_executor.py:438` | **PUE** (estimated, maximum, actual; `capability_executor.py:406-419`) | **PEA** status FAILED/CANCELLED; EJ `capabilities` | fake `FakeProvider` + `MemoryCapabilityRepository` |
| Prediction (Replicate-style) provider | `providers/image_provider.py:344` | PUE `actual_cost_usd` from the provider's `cost_usd` | `ProviderRateLimited`, `AmbiguousSubmission` | fake urlopen |
| Google image provider | `providers/google_image.py:370` | **PUE `actual_cost_usd` is always NULL** (`cost_basis: provider_cost_not_reported`, `:472`) | `GoogleImageRefused` | fake transport. Live: `google-image-smoke.yml` (manual, paid) |
| Image retry | `image_retry.py:129` | through the image stage (PUE) | EJ `capabilities.image_retry` | fakes |
| Logo sketches | `logo_picker.py:258` → `brand_logo/sketcher.py` | **log line + `brief.assets[logo].spent_usd` only, no table** (`brand_logo/spend_log.py`) | `LogoError` → HTTP | fakes `FakeReplicate`, `Ledger` |
| Unsplash search | `providers/unsplash.py:224` | request count in rate_limits `unsplash_api_hour` | `UnsplashError` → HTTP | fake `FakeUnsplash` |
| Image reading (intake) | `image_reading.py:229` | `intake_reservations` | record `status:'failed'` + code | real PG: `test_image_reading_pg.py` |
| A2 live search | `a2/search.py:623` | `intake_reservations` (reserve → settle) | `LiveSearchFailed`; `COST_UNKNOWN` | real PG, fake transport. **No production caller**, off by default |
| Safe fetch | `safe_fetch.py:198` | none | `UnsafeURL` | not mapped |
| HTTPMediaGateway | `media_gateway.py:32` | none | `MediaGatewayError` | **no production caller** (`inventory.py:247`: NOT_CONNECTED) |

### 1.5 File operations

| Tool | Entry | Cost | Failure | Seam |
|---|---|---|---|---|
| Patch apply | `repository_patch.py:41` (`parse_patch` `:22`, path normaliser `:13`) | none | `PatchValidationError`, not caught at `autonomous_core.py:818` | pure |
| Edit resolution | `repair_edits.py:30` | none | miss codes returned to the model, kept only in the trace | pure |
| Workspace commit | `workspace.py:157` | none | `VersionConflict` | real PG: `test_golden_mod_path_live_postgres.py` |
| Offscreen rewrite | `offscreen.py:172` | none | EJ `offscreen_rewrites` | pure |
| Screenshot sink | `worker_tasks.py:380` | none | `screenshot_error` (does not change the outcome) | none found |

### 1.6 Gates the worker installs (`worker_tasks.py:1716-1800`)

These are installed on the engine by the worker, inline in `_run_live_build_job` (`worker_tasks.py:1469`), not by
`investor_app._verification_executor`. Chosen photos (`:1782-1783`) are left out: they only set
`approved_hotlinks` (`photo_picker.py:245`) and judge nothing. The rehearsal installs
the same ones (`skill_units/gate.py:225-227`).

| Tool | Installed at | Evidence key | Note |
|---|---|---|---|
| Skill-unit gates `WORKER_GATES` = G3, G4, G6, HE, G10, G11, G1, BRAND, SHARE, G5, PRO (`skill_units/gate.py:227`) | `worker_tasks.py:1742-1752` | `skill_gates` (`:2166`) | each unit's probe on every page; the units are skill forms (section 5) |
| Window catalog | `:1740-1741` | **none**: `last_windows` (`window_catalog.py:288`, `:298`) reaches no key | evidence gap |
| Runtime load (G8) | `:1762-1763` | `runtime_load` (`:2170`) | |
| RTL verify | `:1765-1766` | `rtl_verify` (`:2172`) | also in section 1.2 |
| App states | `:1770-1771` | `app_states` (`:2174`) | |
| App design | `:1775-1777` | `app_design` (`:2176-2178`), only with `OMNI_WEBAPP_QUALITY` | |
| A4 asset plan | `:1780-1781` | `asset_plan` (`:2182`) | |
| Asset markers | `:1785-1786` | **none**: `last_found` (`asset_markers.py:287`, `:294`) reaches no key | evidence gap |
| Click flow | `:1793-1794` | `click_flow` (`:2180`) | also in section 1.2 |
| G-APPLE design contract | `:1797-1800` | `g_apple` (`:2168`) | **makes a model call** through `TaskTaggedGateway` (`:1798`), so its cost lands in TA |
| Badge icons, platform icons | `:1716-1717`, `:1732-1733` | under `capabilities.*` | prompt rows and an acceptance install |

Code that is not on the build path today: `acceptance_pipeline.py:25` (called only from `staging_simulation`),
`repair_loop.py:11` with `error_taxonomy.classify_error` (used only by `orchestrator`), `build_budget.py`/`usage.py`
(legacy and in-memory), and `vision_probe.py` (a manual ops script).

## 2. One registry: extend `omni_prod/probe_manifest.py`

**Proposal:** `probe_manifest.py` becomes the tool manifest. `PROBES` stays, as the subset whose `kind` is `probe`, so
its three importers keep working: `product_review.py:27` (`is_critical`), `tests/test_frozen_run_conditions_20261110.py`
and `tests/test_rtl_time_ranges.py:13`. Every other tool
in section 1 gets one entry in a new `TOOLS` dict in the same file.

Why this module:
- It is already a declared, hand-reviewed list of "every probe the build is judged by". Its declared properties
  (`critical`, `reads_source`, `flag`) are enforced by a test that fails on a missing or undeclared probe
  (`test_frozen_run_conditions_20261110.py`).
- A tool manifest is the same thing with more kinds.
- It holds declarations only, never a status. That is the property law 2 needs.

Alternatives rejected under law 9:
- **`capability_registry.py`**: a taxonomy of what the **customer's product** needs (`media.image.generate`,
  `target.web`, …). The planner reads it (`capability_planner.py`, `product_architect.py`). Adding pipeline checks
  would make the planner see "browser probe" as a product capability. Tools *reference* a capability key where one
  applies (the image stage references `media.image.generate`). Nothing is copied.
- **`provider_registry.py`**: a runtime map of live provider objects, with no static declarations. A paid tool's entry
  names its provider; the registry stays as it is.
- **`intelligence/` (`PROVIDER_MATRIX`)**: models and provider routes. The model channel stays there. A model-backed
  tool's entry names its task tag (`review`, `repair`, …) and never repeats the route.
- **`agent_os/skills.py` `IMPL`** and `skill_units/*/manifest`: skill registries. They belong to the other design
  (section 5).

Entry shape (all fields declared, none inferred):

```
'browser.flow': {'kind': 'browser', 'entry': 'omni_prod.browser_probe:BrowserFlowExecutor.check',
                 'layer': 'BROWSER', 'release_check': 'browser_flow', 'cost_channel': None,
                 'run_evidence': 'evidence_json.browser_check', 'status_path': 'status', 'seam_test': 'tests/test_browser_probe.py::RealBrowserTests',
                 'capability': None, 'provider': None, 'critical': False, 'flag': None}
```

`kind` is one of: `sandbox`, `gate`, `browser`, `probe`, `model`, `provider`, `file_op`, `repair_action`.
An unknown value raises (CLAUDE.md §3). Each entry must name a `seam_test` that crosses the real boundary, or
`'seam_test': None` with a `seam_gap` reason. Today that reason is required for the five law-2 fakes and for
auth-form.

`status_path` says where the tool's own report keeps its outcome inside its evidence key: top-level `status`,
`last.status`, `passed` for the consistency gate, `reviews[].status` for the design critic, and so on. It is declared
per entry, so no new shared report shape is added (coordinator's decision, law 9). The sandbox tools have no report of
their own. Their `run_evidence` is BSR `sandbox_build_and_tests` (`release_policy.py:195`).

## 3. Status derived from real runs (no "available" without a run)

The manifest never stores a status. A tool's status is computed by one read-only function, `tool_status()`, from
what real builds already stored. It uses #827's ladder and the one mapping, `system_map.PLAN_STATE`, so no new status
word is added (law 9; #827 §1 counts five vocabularies already):
- **IMPLEMENTED:** the tool is declared and its entry imports, but it has fewer than N counted runs.
- **CONNECTED:** at least N counted runs in the snapshot window.
- **VERIFIED:** CONNECTED, plus fresh live evidence on the existing ladder (`registry_evidence_lock.json`), as in #827
  §4.2.
- **LIVE:** never derived.

How production is read follows #827 §4.1 input 4:
- CI has no database. `tool_status()` reads a **committed aggregate snapshot**: counts only, with the date, the
  window and the sha256 of the query.
- The snapshot is written by **one** script, #827's `scripts/skill_effect_aggregate.py`. It has three sections:
  skills, agent tasks (#827's "agent_tasks twin" becomes a section of this script, not a second script) and tools.
- Every production read needs the owner's explicit words (`--owner-approved`, CLAUDE.md §5).
- With no snapshot, no tool rises above IMPLEMENTED. The snapshot is evidence, not a status file (law 3).

| Kind | Evidence that counts as a run | Source |
|---|---|---|
| gate, browser | the value at the entry's `status_path` inside its EJ key (`browser_check`, `preview_smoke`, `behavior_acceptance`, `visual_qa`, `click_flow`, `rtl_verify`, `skill_gates`, `runtime_load`, `app_states`, `app_design`, `asset_plan`, `g_apple`, `consistency_gate`, `design_review`), normalised by `release_policy._status_from` (`release_policy.py:92-102`) | EJ |
| sandbox | BSR `sandbox_build_and_tests` | BSR |
| release-policy checks | a BSR row for `check_key`, with status PASS or FAIL. NOT_RUN and UNKNOWN do not count | BSR |
| model | a TA `provider_call` row with the tool's task tag and `outcome='ok'` | TA |
| provider | a PEA row in SUCCEEDED and a PUE row for the same requirement | PEA, PUE |
| intake tools | a settled `intake_reservations` row | `intake/budget.py` |
| probe | `product_review[].skill_execution[].checks[].probe` equal to the tool id, completed | EJ |
| file_op, repair_action | the parent tool's run (agentic repair: `agentic_repair.trace`) | EJ |

Rules:
- **Only PASS or FAIL counts as a run**, after `_status_from`. Everything else does not count:
  - `unavailable` (`browser_probe.py:454`, `:475`, `:479`, `:484`) normalises to NOT_RUN;
  - `NO_CHECKS` (`visual_qa.py:1277`, `behavior_acceptance.py:218`) and NOT_APPLICABLE normalise to UNKNOWN;
  - a missing key or `last` = None normalises to NOT_RUN.
  - Lowercase `pass`/`fail` (`runtime_load.py:185`) is matched case-insensitively by `_status_from`.
- Cancelled builds and builds that fail on infrastructure write no stage reports (the error path at
  `worker_tasks.py:2046+` stores billing, taxonomy and usage only). They are neither runs nor failures of a tool.
- CONNECTED needs at least N counted runs in the snapshot window.
  - N and the window are the same parameters as #827 §4.2 (estimate: 3 builds in 30 days). The owner sets them once,
    for skills and tools together.
  - A snapshot older than its window does not count.
- Otherwise the status is IMPLEMENTED, with the reason `no run since <date>` or `only NOT_RUN`. A tool whose runs are
  all NOT_RUN or NOT_APPLICABLE is reported that way, never hidden.

**No per-stage `task_attempts` rows** (coordinator's decision on review findings S2, S3 and S5). Three facts rule
them out:
- Wrapping a stage records nothing. `VerificationGroup` calls stages through `.check` (`verification_group.py:70-73`),
  while `RecordingExecutor` intercepts only `.execute` (`attempt_ledger.py:219-220`). Wrapping would also rename the
  layer, because `layer_id` reads `type(stage).__name__` (`verification_group.py:59-61`).
- `verification_class` has no NOT_RUN value (`027_task_attempts.sql:48-49`). A disabled stage would be recorded as
  PASS (`browser_probe.py:449-450`, `auth_form_check.py:129-131`).
- Extra verification rows would change the repair-round numbers of `owner_costs.py:176-217`, which counts
  verification rows to number the rounds. That reader must stay unchanged.

The existing whole-chain row stays as it is.

## 4. Migration: small reversible PRs, each with negative controls

Each PR reverts with `git revert`. None touches the schema, pricing or a provider. Only PR 1 touches the build path,
and it moves code without changing it.

1. **Extract the worker's gate install (a build-path refactor, its own PR).** Today it is inline in
   `_run_live_build_job` (`worker_tasks.py:1716-1800`), so no test can call it.
   - Move it, unchanged, into one function, `install_build_gates(engine, *, request, prompt, …)`, called from the
     same place.
   - Seam test: a build through `_run_live_build_job` with the real install. It asserts that the installed gates,
     their order and the build prompt are byte-identical to main for a fixed request, and that
     `pipeline_identity.py`'s baseline is unchanged.
   - Negative controls: drop one install from the function; reorder two installs. The seam test must fail.
   - Revert: `git revert`, which puts the code back inline.
2. **Manifest.** Add `TOOLS` to `probe_manifest.py` and keep `PROBES` as a view.
   - Add `tests/test_tool_manifest.py`. It walks two things and fails when a stage class or gate has no entry:
     - the worker's gate installation: `WORKER_GATES` and each install, by calling `install_build_gates` from PR 1
       on a stub engine;
     - the `_verification_executor()` chain. It raises without docker or a runner URL (`investor_app.py:892`), so the
       test builds it with a placeholder runner URL and never calls it.
   - It also fails on an entry with a `status` field and on an unknown `kind`.
   - Negative controls (`tests/negative_controls/tool_manifest.json`): delete the `browser.flow` entry; add
     `'status': 'LIVE'`; set `kind` to `'x'`; empty the `seam_gap` of a fake. Each mutation must make the test fail.
3. **Stage reports reach the evidence.** Every stage in section 1.2 and 1.6 must leave its report, NOT_RUN and
   NOT_APPLICABLE included, in EJ.
   - Known gaps: `AuthFormExecutor.last_auth_form`, `window_catalog.last_windows` and `asset_markers.last_found`
     reach no key.
   - The fix is a stage-level recorder that wraps `check()`. It keeps `type(stage)`, so `layer_id` and the failure ids
     do not change, and it writes the report into EJ. It writes no `task_attempts` row.
   - Tests:
     - go through the real `VerificationGroup` and assert one EJ entry per stage, NOT_RUN included;
     - assert that the `owner_costs.py:176-217` round numbers of a fixed build are unchanged.
   - Negative controls:
     - drop the recorder on one stage;
     - let it change `type(stage)` (the layer id test fails);
     - let it write a `task_attempts` row (the round-count test fails).
4. **Status deriver.** `tool_status()` in the same module, read-only, with the rules of section 3.
   - It reads the snapshot. The aggregate script's tools section is tested with real PG in `intake-budget-pg`
     (`"envs": ["pg"]`).
   - Negative controls:
     - count `unavailable`, `NO_CHECKS`, NOT_APPLICABLE or a missing `last` (None) as a run;
     - read the status from a path other than the entry's `status_path`;
     - accept a snapshot older than its window;
     - accept an `error` outcome;
     - give a tool a status when no snapshot exists.
   - This PR comes after #827 step 5, which adds the snapshot reader, so the reader is extended rather than
     duplicated.
5. **Surface.** Add a "tools" section to the existing system map (`system_map.py`, `docs/SYSTEM_MAP.md`) rather than a
   new report file.
   - It shows the declarations from the manifest and the derived status in the six plan states.
   - Negative control: let a tool with no snapshot show CONNECTED; the test must fail.
6. **Gap fixes**, one PR each:
   - give auth-form an executor test;
   - replace the law-2 fakes one at a time with the real validator path (`test_sandbox_callers_real_policy.py`
     shows the pattern).

**HELD for the owner (money, schema or provider):**
- Logo sketch spend has no table today (`brand_logo/spend_log.py`). Recording it in PUE or a new table touches money,
  and possibly the schema.
- Google image `actual_cost_usd` is always NULL. Deriving a cost needs a price basis, which is a pricing decision.
- A new `task_attempts.kind` value such as `tool` (`027_task_attempts.sql:22`), or a NOT_RUN value for
  `verification_class` (`:48-49`). Both are schema changes, and this design needs neither.
- Wiring `HTTPMediaGateway`, A2 live search or `ProviderQuotaCircuitManager.record_http_result` into production
  (spend and provider choice).
- Media providers: `intelligence/media_providers.py` `PRODUCTION_PROVIDERS` is empty on purpose, and choosing a
  provider is an owner decision.

## 5. Seam with the agents/skills single-source design

Today the reference between tools and skills points both ways:
- `probe_manifest.PROBES[*]['skill']` points from a probe to a skill;
- `agent_os/skills.py` `IMPL` points from a skill to tool code paths, for example
  `browser_launch → browser_probe:BrowserFlowExecutor` (`:155`);
- `skill_units/*/manifest` binds a skill unit to its probe and its gate.

Contract, aligned with #827 (`docs/design/agents-skills-single-source.md`, head `89cf336d`):

- **Who owns what.**
  - The tool manifest owns **tool ids, entry points and run evidence**.
  - #827 §2 owns **skill identity**: `agent_os/skills.py` `SKILLS`, keyed by `skill_key`.
- **References go one way, from skill to tool id.**
  - The tool manifest never lists skills.
  - The probe a skill uses is the one #827 §4.3 names. For a runtime skill with checks, that is each function in
    `Skill.static_checks`, recorded as `skill_execution[].checks[].probe`. For a gate unit, it is the unit's probe
    under `skill_units/`.
- **Tool ids for probes keep their names.** A probe's tool id is its existing `PROBES` key (the function name, e.g.
  `_rtl_for_hebrew`). That is the name a build already writes into `checks[].probe`, so no stored evidence changes
  meaning. This matches #827's "nothing is renamed".
- **Gate units.** Each of the 11 `WORKER_GATES` (`skill_units/gate.py:227`) is one tool (`gate.G3` … `gate.PRO`). Its units stay in `skill_units/` as skill
  forms, and #827 step 3 maps each gate id to one Agent OS skill.
- **The `'skill'` field in `PROBES`** (`probe_manifest.py:16-37`, and the flag-only `_auth_source_rules` at `:43`)
  points the wrong way (tool → skill).
  - It is removed in **one joint PR**, after #827 step 3 (aliases) has given each runtime `Skill` its `skill_key`.
  - That PR adds the skill → probe reference on the skills side and deletes the field on the tools side, together.
    Neither design removes the field alone.
  - The deleted lines are declared (law 5).
  - Negative control: restore the field, or drop one skill → probe reference; a test must fail.
  - Until then, tool PR 2 (manifest) keeps the field as it is.
- **Status.**
  - `skill_effect.py` and #827's CONNECTED rule ("its probe completed in ≥ N real builds") keep the skill status.
  - "The probe completed" is read from `tool_status()` of that probe's tool id, not re-derived.
  - Both read the same snapshot, with the same N and window.
- **`agent_os/skills.py` `IMPL`** (skill → code path, for example `browser_launch → browser_probe:BrowserFlowExecutor`,
  `:155`) is #827's to keep or migrate. When it names a tool's entry, the two must agree. Tool PR 2 (manifest) adds a check that
  every `IMPL` path naming a `TOOLS` entry point resolves to a declared tool. This is a read of #827's data, not a
  second copy.
  - A class-level `IMPL` path (`module:Class`) matches every tool whose entry is `module:Class.<method>`.
  - A method-level path (`module:Class.method` or `module:function`) must equal one entry exactly.
  - An `IMPL` path that names a tool module but matches no entry is a test failure.
- Agent status (law 3, `agent_tasks`) is not touched here.

## 6. Not verified (honest list)

- Line numbers in section 1 come from two read-only inventory passes. I re-read only these spot checks:
  - `attempt_ledger.py:218-238`
  - `google_image.py:470-473`
  - `agent_os/skills.py:150-161`
  - `investor_app.py:879-945`
  - `sandbox.py:173-180`
  - `agentic_repair.py:107-200`
  - `027_task_attempts.sql:22`
  - `035_build_stage_results.sql`
  - `release_policy.py:336-342`
- Whether click-flow time falls inside the chain's TA verification row: the wrapping order at
  `worker_tasks.py:2269`/`:2298` versus `click_flow.py:1150` was not traced.
- Whether `RemoteSandboxError` ends in a particular `build_jobs.error_code`.
- Whether the worker's install step and `_verification_executor()` can be built in a test without network, docker or
  a database, as PR 1 (extraction) and PR 2 (manifest) need.
- Whether CI hosts have docker and Chromium, which decides whether the "real" seam tests above actually run or
  are skipped. No test was run for this document.
- Whether BSR rows are written in production today: the write is best effort (`worker_tasks.py:415-425`). No database
  was queried.
- The internals of `DependencyGateExecutor`, `ProductReviewExecutor`, the game probe, and the G8, A4 and G-APPLE
  reports.
- Reviews at `14d295da` and `3549dba9` (both CHANGES-REQUIRED) addressed in commits 3 and 4. Its nit that the `LocalSandbox` names are swapped
  was checked and does not hold: `_LocalSandbox` is at `test_preview_smoke.py:45` and `LocalSandbox` at
  `test_behavior_acceptance_in_build.py:67`, as written.
- Section 5 is aligned with #827 at head `89cf336d`. If #827 changes, this section must be re-read against it.
- #827 itself does not know whether gate-unit results land in `skill_execution` (its §8), so the gate → probe link
  above is not traced end to end.
- Alignment is not agreement. Neither the owner nor #827's author has accepted the seam yet.
