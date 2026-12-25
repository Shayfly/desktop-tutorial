# V2 stage A - build chain and mechanisms

> **Note, 2026-12-23:** `OMNI_PLAN_DRIVEN=1` is written below as it was on the day of the document. The value is now `owner` (the owner's
> account only); `1` and every other value stop the deploy and fail the build by name.

**Audited SHA:** origin/main `618c0b8cedefc079a2cd8c0d089f249b394621c4` (the build worker runs this SHA: deploy-worker run 49337679256). **Vercel production:** `bd0b12bc` (#737). **Audit date:** 2026-12-14. **Scope:** 148AI Enterprise Agent OS V2, stage A, session A3 - the 29 steps of directive section 10 on four routes, and the mechanisms of sections 11, 15, 16, 18, 20, 32, 36, 38, 39.

**Method.** Read-only. Inventory agents wrote each part; a separate verifier agent then tried to refute a sample of claims and marked the rows it checked `[verified]` or `[corrected: reason]`. **A row without a mark was not re-checked by the verifier: it is the author's claim, unverified.** No test was run ("T yes" = a test file exists in the suite CI collects), no production query was made, no workflow was dispatched. The `WORKER_ENV` / `WORKER_ENV_OVERRIDES` secrets and the Vercel env are not readable, so every "E" that rests on a code default assumes they do not override it. "V" beyond the main-session facts about `bld_590d9bc287be47a8914332945edc0924` is "unknown - needs a read-only production query". The audit was wound down early on the coordinating session's budget notice: no second verification pass was run.

States: D defined only, P partial, F full, C connected to the build engine, T tested, Dep deployed, E enabled, V verified in a real build. Levels 0-10 per directive section 17. Routes: L legacy code builder, B library builder (`site_content.decide()`), G game builder (`game_kit`), I intake conversation.

Parts: A build chain (29 steps x 4 routes) | B mechanisms | C verifier log | D closing summary.

---

## A3 - Build chain (directive section 10, 29 steps)

Covered: the real control flow of a build job on main `618c0b8c` (API -> queue -> worker -> engine -> verification -> release gates) for the four routes L / B / G / I, and one 29-row table with presence per route, skip paths, states and a maturity level. Read-only; no test was run; no production query was made.

Conventions
- Paths are under `omni_prod/` unless they start with `infra/`, `tests/`, `.github/` or a root file. Line numbers are main `618c0b8c`.
- Vercel runs `bd0b12bc`. `git diff --stat bd0b12bc origin/main` for `investor_app.py`, `conversation/`, `intake/`, `planning/`, `site_publish/`, `preview_runtime.py`, `modification_engine.py`, `discovery.py`, `product_architect.py` shows only `investor_app.py` (+77 net, hunks at 958, 2473, 2490, 2546, 2623: `_routed_gateway` and the logo routes) and `conversation/supervisor.py` (+15 at 2505). Every API route cited below exists at `bd0b12bc`; its line there is up to 77 lower than the main line shown.
- T: "CI" = the file is under `tests/`, which `.github/workflows/v24-ci.yml:122` runs whole in four shards (`python -m pytest -q -p scripts.ci_shard_plugin --ci-shard=I/4`). I did not run anything.
- V rule used here: V = yes only when the step ran in a real production build AND its own output was accepted by its own check. "ran, failed" keeps the level at 5. No step reaches level 7: the three owner builds of 2026-12-13/14 all failed (main-session fact).
- Level = highest rung with evidence for it and every rung below.

### 1. Control flow

#### 1.0 Shared spine (routes L, B, G)

| Hop | Where | What |
|---|---|---|
| API admission | `investor_app.py:3604-3605` `POST /api/v28/projects/{id}/builds` (`v28_build_async`) | one active build per project `:3621-3625`; contract resolved `:3628-3631` (`_m5_resolve_build_contract`, def `:450`); cost quote `:3652-3656` |
| Approval is mandatory | `investor_app.py:3742-3763` | `approval_id` consumed `:3745-3751`; without one: 409 `approval_required` `:3762-3763`; plan bound `:3756-3757` (`_bind_execution_plan`, def `:3257`) |
| Reservation + rows | `investor_app.py:3780-3785` reserve; `:3798-3804` `create_request`; `:3814-3818` job row with `execution_plan` `:3812-3813`; outbox `:3819` | one transaction |
| Enqueue | `investor_app.py:3850-3854` -> `_enqueue_build` `:2186-2189` -> RQ `omni_prod.worker_tasks.execute_live_build_job` | failure to enqueue = `dispatch: deferred`, the outbox relay re-dispatches `:3855-3860` |
| Worker process | `worker.py:33` queue `omni-builds`; `worker.py:90-108` `main()`; container `infra/worker-host/docker-compose.yml:53-66` (`python -m omni_prod.worker`, `OMNI_ENABLE_LIVE_BUILD=1`, `OMNI_SANDBOX_RUNNER_URL`) | |
| Job entry | `worker_tasks.py:2155` `execute_live_build_job` -> `:2194` `_run_live_build_job_with_components` (def `:2266`) -> `:2283` `_run_live_build_job` (def `:1407`) | recorder `:2185-2190` (`enforce` only when `OMNI_PLAN_DRIVEN=1`) |
| Engine + chain | `worker_tasks.py:2178-2182` `components_factory` -> `investor_app.py:981-994` `_live_components` (`AutonomousProductEngine` with `ArchitectAgent`, `GeneratorAgent`, `RepairAgent`, `:988`) -> `investor_app.py:879-944` `_verification_executor` | chain order: sandbox `:887-893` -> consistency `:898-899` -> dependency `:900-901` -> [group: preview `:906-907`, behaviour `:910-911`, browser `:914-915`, visual `:918-919`, review `:935-937`] `:938-939` -> quality `:942-943` **[verified]** chain order re-read at `investor_app.py:887-943`; engine constructor `:988`. |
| Claim + contract check | `worker_tasks.py:1423` QUEUED->RUNNING; `:1446-1454` contract READY + fingerprint | |
| Route decision | `worker_tasks.py:1512-1514` `site_content.install(...)` | see 1.1-1.3 |
| Installs (gates, assets) | `worker_tasks.py:1515-1729` | images `:1571-1587`, `:1618-1630`; skill gates `:1677-1687`; asset plan `:1708-1709`; marker gate `:1713-1714`; click flow `:1721-1722`; G-APPLE `:1725-1729` |
| Build | `worker_tasks.py:1758-1761` `engine.build` -> `autonomous_core.py:410` -> `_build` `:442`: spec `:458`, generate `:465`, transform `:467-468`, preflight `:469`, execute `:470`, repair loop `:584-769`, result `:778-786` | |
| Release gates | `worker_tasks.py:1765-1766` quality + security; `:1768-1769` `evaluate_release_gates` (def `:1302`); release policy `:1772-1782`; capability gate `:1816-1820` | |
| Version + terminal state | commit only when ready / rights-blocked / founder draft `:1852-1873`; evidence `:1889-1949`; READY or FAILED `:2104-2112` | failure announcement `:2317-2319`; incident `:2214-2216` |

Not on the production build path (name suggests otherwise): `unified_engine.py` (template planner, legacy v25-v27 routes; imported at `investor_app.py:54`), `orchestrator.py` (45 lines), `acceptance_pipeline.py` (63 lines, imported only by `staging_simulation.py:5`), `repair_loop.py` (18 lines, imported only by `orchestrator.py:5`), `game_pipeline.py` (27 lines: a Godot/Unity/Unreal `engine_plan`, imported at `investor_app.py:31` for the `/api/targets/game/{engine}` route `:805`). The legacy synchronous build routes are refused on the durable deployment (`investor_app.py:508-512`). **[verified]** importers re-grepped: `repair_loop` <- `orchestrator.py:5` and `tests/test_v14_core.py:7` only; legacy sync refusal `investor_app.py:508-512` (410).

#### 1.1 Route L - legacy code builder
- Chosen when `site_content.decide()` returns `Route(LEGACY, reason)`: `site_content/__init__.py:351-402` (reasons: `flag_off :355-356`, `account_not_listed :357-358`, `not_content_only :359-361`, `not_hebrew :362-365`, `plan_governed :366-367`, `approved_windows :373-379`, `image_place_* :382-385`, `several_pictures :386-388`, `beyond_one_page :392-399`, a direction reason `:400-402`).
- `install()` keeps the engine as built and records the route: `site_content/__init__.py:435-445`. For the owner's account with `OMNI_SITE_CREW_CODE=owner` the art director is wrapped around the architect: `:440-444` -> `site_content/crew_stage.py:211` (`CrewSpecArchitect :108`). **[verified]** `site_content/__init__.py:438-444`; `crew_code_on` needs both flags and the owner account `:162-169`.
- Agents: `autonomous_agents.py:158` `ArchitectAgent`, `:217` `GeneratorAgent`, `:248` `RepairAgent`; the founder's repairer is replaced by `AgenticRepairAgent` (`worker_tasks.py:757-783`, `OMNI_AGENTIC_REPAIR` default `founder` `:761`).
- Real build: `bld_590d9bc2` took this route (`site_route = not_content_only`, main-session fact).

#### 1.2 Route B - library builder (content document + section library)
- Chosen at `site_content/__init__.py:408-415` (`Route(ROUTE, 'all preconditions hold', ...)`, `ROUTE = 'section_library'` `:75`).
- `install()` replaces architect, generator and repairer: `site_content/__init__.py:456-470`, `:485`; adds `AdvisoryFilterExecutor` and `SiteParityExecutor` around the chain `:490-498`; crew (art director, page developer, page reviewer) only when `crew_on(account)` `:459-466`.
- Flag: code default `off` (`site_content/__init__.py:110-115`); worker default `on` (`infra/worker-host/docker-compose.yml:78`). **[verified]** the flag is `OMNI_SITE_LIBRARY` (`mode()` `site_content/__init__.py:110-115`, compose `:78` `${OMNI_SITE_LIBRARY:-on}`).
- Agentic repair is switched off on this route: `worker_tasks.py:762-766`.

#### 1.3 Route G - game builder (`game_kit`)
- Intake side: the output family is decided before the brief, `conversation/supervisor.py:1662-1692` (`_route_output`); admission checks the contract's family, `investor_app.py:3222` (`_require_output_family`).
- Worker side: `worker_tasks.py:2180` -> `game_engine_for` `:2116-2152`: `is_game_build(request)` `:2123` (`game_kit/builder.py:472-480`, reads `build_contract.output_family == 'game'`); rollout check `:2125-2127` (raises `PermissionError` when `OMNI_OUTPUT_GAME` does not allow the account); engine `:2146-2152` -> `game_kit/builder.py:446-469` (`GameArchitect :196`, `GameGenerator :220`, `GameRepairer :229`, `GameProbeExecutor :311`). **[verified]** `game_engine_for` `:2116-2152`; `OMNI_OUTPUT_GAME=owner` is written by `write-env.sh:123` (compose `:82` alone would give `off`).
- Chain: the production chain with `game_probe` in place of behaviour and browser: `investor_app.py:926-932`; `gateway=None`, so no model review: `worker_tasks.py:2150`, `investor_app.py:935`.
- `site_content.install` returns `Route(LEGACY, 'game')` and installs nothing: `site_content/__init__.py:431-432`. Not installed on a game: design critic (`design_review.py:129-134`), agentic repair (`worker_tasks.py:767-770`), click flow (`worker_tasks.py:1719-1720`), G-APPLE (`worker_tasks.py:1728`).
- Art: `OMNI_GAME_ART` default `procedural` (`infra/worker-host/docker-compose.yml:83`); `provider` mode `worker_tasks.py:2129-2141`.
- `game_pipeline.py` is NOT this route (see 1.0).

#### 1.4 Route I - intake conversation
- `investor_app.py:2873-2874` `POST /api/v28/projects/{id}/conversation` -> `_supervisor` `:2772-2809` -> `ConversationSupervisor.turn` (`conversation/supervisor.py:1066`), requirements turn `:1693`.
- Interpreter: `conversation/supervisor.py:810-843`. Model mode only through a durable reservation and the worker's `omni-intake` queue (`ReservedWorkerInterpreter :840-843`; worker entry `worker_tasks.py:3066-3071`; service `infra/worker-host/docker-compose.yml:97-110`); otherwise `DeterministicInterpreter` `:815-817`, `:823-824`. The API builds the route only when `OMNI_INTAKE_MODEL=1` and `OMNI_INTAKE_VIA_WORKER=1` (`investor_app.py:2779-2783`): unknown (Vercel env). Worker side: `OMNI_INTAKE_MODEL=1` (`infra/worker-host/write-env.sh:78-79`, asserted at `.github/workflows/deploy-worker.yml:108`). **[corrected: the worker-side `OMNI_INTAKE_MODEL=1` is conditional - `write-env.sh:78-79` writes it only when `.env` has `OMNI_ENV=staging` and no operator value; the compose default is `0` (`docker-compose.yml:110`); the deploy refuses otherwise at `deploy-worker.yml:108-109` (not `:108`). The worker therefore runs `OMNI_ENV=staging` (`deploy-worker.yml:106`).]**
- Gate 1 (spec approval): `investor_app.py:3109-3110` -> `conversation/supervisor.py:1298` (`approve_spec`); gate text `:979` (`_gate1`).
- Feasibility: `conversation/supervisor.py:845-850` -> `planning/feasibility.py:61`. Plan: `conversation/supervisor.py:1053-1063` -> `planning/architect.py:162` (`ChiefArchitect.plan`).
- Gate 2 (approve and build): `investor_app.py:3467-3475` (`v28_build_approval`), then 1.0.

### 2. The 29 steps

Cell = present / absent / skipped / flag-gated(FLAG=default) + evidence. "worker default" = value in `infra/worker-host/` files; the `WORKER_ENV` secret can override it and is not readable.

| # | Step | L legacy code builder | B library builder | G game builder | I intake conversation | Can it be skipped while the build is still reported successful? | D P F C T Dep E V | Level (best route) |
|---|---|---|---|---|---|---|---|---|
| 1 | Understand the client | absent in the worker: it receives the approved prompt (`worker_tasks.py:1454-1456`); `platform.brain.decide` `:1499` is a rule planner | same as L | same as L | present: `conversation/supervisor.py:1066`, `:1693`; interpreter `:810-843`; family `:1662-1692` | Yes for the model part: without the worker route or budget the reply is rule-based (`supervisor.py:815-817`, `:823-824`); the view says which (`investor_app.py:2857` `interpreter`). | D yes; P yes; F unknown; C yes (`investor_app.py:2873`); T CI `tests/test_conversation_*.py`, 74 files name `ConversationSupervisor` (not opened one by one; doubles unknown); Dep yes (Vercel `bd0b12bc`; intake-worker on main); E route unconditional, model mode unknown (Vercel env); V unknown - needs a read-only production query | 5 (I) |
| 2 | Extract requirements | present: `ArchitectAgent.create_spec` `autonomous_agents.py:161`, called `autonomous_core.py:458` | present: `ContentSpecArchitect` `site_content/__init__.py:458` | present: `GameArchitect.create_spec` `game_kit/builder.py:200` | present: `intake/contract.py:153` (`from_brief`), `intake/gaps.py:106` (`Spec`), `supervisor.py:2864` (`_gaps`) | No on the worker (an architect error fails the build, `worker_tasks.py:2038-2051`). In I, a brief that does not compile gives no contract (`supervisor.py:1054-1057`). | P; C yes; T CI `tests/test_intake_*.py`; Dep yes; E yes; V unknown for I - needs a read-only production query | 5 (I) |
| 3 | Verify requirements and exclusions | absent in the worker except the contract fingerprint check `worker_tasks.py:1446-1453` | same + route preconditions `site_content/__init__.py:359-402` | family check at admission `investor_app.py:3222` | present: gate 1 `supervisor.py:979`, `:1298`; `intake/approval_flow.py:46`, `:50`; negations `intake/contract.py:147` | Partly: a project that never saw gate 1 keeps "the earlier path" with no spec approval (`investor_app.py:3285-3289`); on the two-gate flow it cannot (`:3291-3294`). | P; C yes (`investor_app.py:3109`, `:3282-3297`); T CI `tests/test_discovery_and_approval.py`, `tests/test_approval_lifetime.py`; Dep yes (Vercel); E yes; V unknown - needs a read-only production query | 5 (I) |
| 4 | Dynamic spec | present: build contract `investor_app.py:3628-3631`; `ProductSpec` `autonomous_core.py:458`; crew wraps it for the owner `site_content/crew_stage.py:108` | present: content spec `site_content/__init__.py:458`, `:485` | present: game definition `game_kit/builder.py:171`, `:200` | present: brief -> contract `intake/contract.py:240`; spec card `conversation/spec_card.py` | A request without a contract is built from the raw prompt as `LEGACY_UNBOUND` (`worker_tasks.py:1444`, `:1455-1456`); the async admission always binds one (`investor_app.py:3805`). | F for L; C yes; T CI `tests/test_m5_build_contract_binding.py`, `tests/test_site_crew_code.py` (drives the real `_run_live_build_job`, `:227`, with doubles `Provider :95`, `Store :157`); Dep yes; E yes; V yes for L: `bld_590d9bc2` built from its spec, crew applied with 1 correction round (main-session fact). B, G: V unknown | 6 (L) **[corrected: T - `tests/test_site_crew_code.py` has more doubles than listed: `SpecEngine.build` overrides the engine build (`:136-153`: spec + generate, then a canned passed report, no sandbox, no chain, no repair), `quality_fn`/`security_fn` are lambdas (`:229`), jobs/platform/workspace come from `BuildHarness` (`:49`). The crew install and the gateway are real; the verification seam is not crossed. Level unchanged (V rests on the main-session fact).]** |
| 5 | Feasibility | absent as a step; infrastructure and capability preconditions only (`worker_tasks.py:1493-1498`, `:1501-1502`) | same | rollout refusal `worker_tasks.py:2125-2127` | present: `planning/feasibility.py:61`; `supervisor.py:845-850`, `:3213`; at admission inside `_bind_execution_plan` `investor_app.py:3257` | Yes: `_feasibility` returns `{}` when the contract is invalid (`supervisor.py:849-850`); `_bind_execution_plan` returns `None` for an earlier project (`investor_app.py:3289`). | P; C yes; T CI `tests/test_feasibility_words.py`, `tests/test_feasibility_blocked_turns.py`; Dep yes (Vercel); E yes; V unknown - needs a read-only production query | 5 (I) |
| 6 | Build plan | recorded, not executed: plan read `worker_tasks.py:2232-2238`, recorder `:2185-2190`; flag-gated(`OMNI_PLAN_DRIVEN`=off) for enforcement `:2190`, `:1596-1599` | forced off the route when plan-governed `site_content/__init__.py:366-367` | recorded like L | present: `planning/architect.py:162`, `planning/graph.py:86`; `supervisor.py:1053-1063`; plan verifier `intake/approval_flow.py:144-149` | Yes: a failed plan lookup returns `None` and the build runs with no plan (`worker_tasks.py:2234-2238`); enforcement is off by default, so the plan's tasks do not drive the engine. | P (a plan exists; the engine does not follow it); C partial; T CI (`ChiefArchitect` named in `tests/test_architect_website_no_crud.py`, `tests/test_hard_build_strong_codegen.py`); Dep yes; E plan yes, enforcement no (not in `infra/worker-host/` files); V unknown - needs a read-only production query (`agent_runs`/`agent_tasks`) | 5 (I) **[verified]** `OMNI_PLAN_DRIVEN` appears nowhere under `infra/` or in `deploy-worker.yml` (grep, 0 hits); `worker_tasks.py:2189-2190`. T exists: `tests/test_plan_driven_execution.py`. |
| 7 | Choose the professional team | fixed three agents `investor_app.py:988`; crew flag-gated(`OMNI_SITE_CREW_CODE`=off; worker default `owner`, `infra/worker-host/write-env.sh:160`) `site_content/__init__.py:440-444` | fixed content agents `site_content/__init__.py:456-470`; crew flag-gated(`OMNI_SITE_CREW`=off; worker default `owner`, `write-env.sh:157`) `:459-466` | fixed game agents `game_kit/builder.py:462-466` | plan names an agent per task: `planning/router.py:17-18`; not enforced (row 6) | n/a as a skip: there is no team choice to skip. The "team" is one of three fixed crews picked by rule (`site_content/__init__.py:351`, `worker_tasks.py:2123`); the art director crew runs for the owner's account only (`site_content/__init__.py:134-141`). | P; C yes; T CI `tests/test_site_content_route.py` (`:86 test_every_legacy_reason`), `tests/test_site_crew_code.py`; Dep yes; E route choice yes, crew owner only; V yes for L: `bld_590d9bc2` `site_route = not_content_only`, `crew.status = applied` (main-session fact) | 6 (L) **[verified]** `write-env.sh:157`, `:160`; `site_content/__init__.py:438-444`, `:459-466`. |
| 8 | Choose models / skills / tools | present: routed gateway `investor_app.py:965-979`; task tags `:988`; stage routing flag-gated(`OMNI_STAGE_ROUTING`=off; worker default `owner`, `write-env.sh:151`); gate rules to the generator `worker_tasks.py:1690-1691`; repair tools founder only `:757-783` | present: tagged gateways `site_content/__init__.py:456-466` | present: `game_kit/builder.py:462-464` | model list for the conversation agent `supervisor.py:826-834` | Skills: `skills_applied` lists only executed skills (`worker_tasks.py:1928-1930`), the rest is guidance; a skill not run does not fail a build. Model fallback is the router's. | P; C yes; T CI `tests/test_stage_routing.py`, `tests/test_agentic_repair.py`; Dep yes; E yes (owner for stage routing); V yes for L: art director ran on `claude-fable-5-2`, metered 0.30 + 0.16 USD (main-session fact) | 6 (L) **[verified]** `write-env.sh:151` (`OMNI_STAGE_ROUTING=owner`); `worker_tasks.py:757-783` (default `founder` `:761`). |
| 9 | Approval by platform policy | present at admission: `investor_app.py:3742-3763`, reservation `:3780-3796`; rights assessed in the worker `worker_tasks.py:1503-1507` | same | same + rollout `worker_tasks.py:2125-2127` | present: `investor_app.py:3467-3475` | No: no approval = 409 (`investor_app.py:3762-3763`); reservation refusal = 402 (`:3786-3796`). | F; C yes; T CI `tests/test_discovery_and_approval.py`, `tests/test_approval_lifetime.py`; Dep yes (Vercel); E yes; V unknown - needs a read-only production query (inferred only: `bld_590d9bc2` could not be admitted without a consumed approval) | 5 (I) **[verified]** `investor_app.py:3742-3763` re-read: the `else` branch always raises 409. |
| 10 | Architecture | present: `autonomous_agents.py:158-161` | replaced by the fixed library structure `site_content/__init__.py:458` | fixed runtime, `game_kit/assemble.py:85` | n/a | No: the spec is the engine's first step (`autonomous_core.py:457-459`); an error ends the build FAILED. | F for L; C yes; T CI `tests/test_v22_autonomous_core.py`, `tests/test_architect_website_no_crud.py`; Dep yes; E yes; V yes for L: `bld_590d9bc2` reached generation and six repair rounds from its spec (main-session fact) | 6 (L) |
| 11 | UX design | flag-gated: art director brief (owner) `site_content/crew_stage.py:211`; design critic flag-gated(`OMNI_DESIGN_REVIEW`=founder) `design_review.py:136-141`, installed `worker_tasks.py:1610-1611`; G-APPLE warn `worker_tasks.py:1725-1729` | present: section order and layout from the library `site_content/__init__.py:400-415`; crew adds brief + developer + reviewer `:459-466` | skipped by design (no web design contract): `worker_tasks.py:1728` | sketches `investor_app.py:2962` (direction sketch card) | Yes. G-APPLE is `warn` (`skill_units/gate.py:72`, `:84-85`). A design critic crash is `NOT_RUN` and the round passes (`visual_qa.py:1300-1302`). On B the reviewer's leftover findings ship (`site_content/__init__.py:33-37`). Non-owner accounts get no crew. In flight: #750 (design reviewer with screenshots) would change this row. | P; C yes; T CI `tests/test_site_crew_brief.py`, `tests/test_site_crew_design.py`, `tests/test_design_review.py`, `tests/test_g_apple.py` (model doubles: `tests/site_crew_stub.py`); Dep yes; E owner only; V yes for L: crew applied, 1 correction round (main-session fact). B: V unknown | 6 (L, owner only) |
| 12 | Design language | brief compiled to a contract `site_content/design_brief.py:302`; gate re-locked `site_content/crew_stage.py:193` | palette, direction, font pair chosen in `decide()` `site_content/__init__.py:408-415` | theme in the definition `game_kit/builder.py:190` | n/a | Yes: same as row 11 (the contract is checked by a `warn` gate). | P; C yes; T CI `tests/test_g_apple_contract_carried.py`, `tests/test_site_crew_brief.py`; Dep yes; E owner only for the crew; V yes for L (crew applied, same build). B: V unknown | 6 (L, owner only) |
| 13 | Graphic assets | present: capability stage `worker_tasks.py:1571-1587` (built at `:2295-2300`); into the page `:1618-1630`; image match flag-gated(`OMNI_IMAGE_MATCH`=founder; worker default `all`, `docker-compose.yml:73`); asset plan `:1708-1709` | present (same stage); hero and story places only `site_content/__init__.py:382-385` | present: procedural art `game_kit/art.py:162`; provider art flag-gated(`OMNI_GAME_ART`=procedural) `worker_tasks.py:2129-2141` | photo and logo choice `investor_app.py:2393`, `:2651` | Partly. A required capability that is not VERIFIED fails the build (`worker_tasks.py:1816-1820`). Image match not run by rollout is recorded `NOT_RUN`, not blocking (`:1632-1636`). The A4 placement check is `warn` (`skill_units/gate.py:69`). In flight: #751 (Google transparent game art) would change G. | F for L; C yes; T CI `tests/test_generated_images_in_page.py` (`:309` drives `_run_live_build_job`), `tests/test_a4_asset_plan.py`, `tests/test_lens11_image_match.py`; Dep yes; E yes; V yes for L: 17 images generated and verified, `asset_plan.check` pass (main-session fact) | 6 (L) **[verified]** `docker-compose.yml:73`. Note on T: `tests/test_generated_images_in_page.py:303-309` runs the real `_run_live_build_job` with a `MagicMock` workspace and a `SimpleNamespace` gateway. |
| 14 | Code | present: `GeneratorAgent.generate` `autonomous_agents.py:220`, called `autonomous_core.py:465` | replaced: the model writes content, the platform renders `site_content/__init__.py:463-468` | replaced: the model writes a definition, `game_kit/builder.py:224`, page assembled `game_kit/assemble.py:85` | n/a | No. | F; C yes; T CI `tests/test_v22_autonomous_core.py`; Dep yes; E yes; V ran, failed: `bld_590d9bc2` round 0 failed 6 checks and the build ended `verification_failed` (main-session fact) | 5 (L) |
| 15 | Integration | present: repository transform `autonomous_core.py:467-468`, `:656-657`; marker gate `worker_tasks.py:1713-1714`; consistency gate flag-gated(`OMNI_CONSISTENCY_GATE`=1) `investor_app.py:898-899`; platform files added `worker_tasks.py:1827-1841`; infrastructure stage `:1493-1498` | parity executor `site_content/__init__.py:495-498` (`SITE_PARITY` warn, `skill_units/gate.py:75`) | definition/page parity `game_kit/builder.py:367-368` | n/a | Partly: `OMNI_CONSISTENCY_GATE=0` removes the cross-file gate (`investor_app.py:899`); the marker gate itself blocked in the real build. In flight: #755 (image markers) would change this row. | P; C yes; T CI `tests/test_consistency_gate.py`; Dep yes; E yes; V ran, failed: the builder wrote markers through a Python helper, the literal-marker transform (`repository_assets.py` ~`:200`, not opened by me) did not replace them, `asset-marker` failed and the browser got `GET /148ai-asset://image/1` 404 (main-session fact) | 5 (L) |
| 16 | Run in an isolated environment | present: `RemoteSandboxRepositoryExecutor` `investor_app.py:887-890`; runner service `infra/worker-host/docker-compose.yml:64` | same chain | same sandbox, browser profile `game_kit/builder.py:400-420` | n/a | No: without a runner or docker the chain raises (`investor_app.py:892`). | F; C yes; T CI `tests/test_sandbox_callers_real_policy.py` (real `_run` and `validate_command`, per AGENTS.md seam rule); Dep yes; E yes; V yes for L: `bld_590d9bc2` has `build_log_tail` and verified rounds (main-session fact). G: `bld_9f402362` cited at `STATUS.md:844` (a production game build that failed with stages NOT_RUN) | 6 (L) **[verified]** `investor_app.py:887-892`; `tests/test_sandbox_callers_real_policy.py:7`, `:26`, `:48` (real `_run`, `validate_command`; only the HTTP runner is a stub); `STATUS.md:844`. |
| 17 | Functional tests | present: sandbox build + verify (threshold) `investor_app.py:902-904`; behaviour plan flag-gated(`OMNI_BEHAVIOR_ACCEPTANCE`=1) `:910-911`; preflight `autonomous_core.py:260-319`; test-edit guard `:516`, `:658` | present (threshold recorder `site_content/__init__.py:474`, `:490-491`) | replaced: `game_probe` plays the game `game_kit/builder.py:339-345`; builder's own tests `:69-93` | n/a | Yes when `OMNI_BEHAVIOR_ACCEPTANCE=0` (`behavior_acceptance.py:205-206`); NOT_RUN is a failure (`:227`). The unit tests are written by the model in the same build, so their strength is not guaranteed. In flight: #755 (A26 phone guard). | P; C yes; T CI `tests/test_behavior_acceptance_in_build.py` - permissive double `LocalSandbox :67` (seam rule: listed as missing in AGENTS.md); Dep yes; E yes; V ran, false failure: model-written `tests/test_app.py::test_a26_copy_quality` read the ISO date as a phone in all 6 rounds (main-session fact) | 5 (L) **[verified]** `tests/test_behavior_acceptance_in_build.py:67`. |
| 18 | Browser tests | present: `BrowserFlowExecutor` flag-gated(`OMNI_BROWSER_CHECK`=1) `investor_app.py:914-915`; click flow `worker_tasks.py:1721-1722` in `warn` | present (same chain) | replaced by `game_probe` in the sandbox browser `investor_app.py:926-932` | n/a | Yes when `OMNI_BROWSER_CHECK=0` (`browser_probe.py:277-278`); unavailable is a failure (`:282-283`, `:304`). Click flow is `warn` (`skill_units/gate.py:76`). | F; C yes; T CI `tests/test_browser_probe.py` (AGENTS.md lists it as a fake at the seam), `tests/test_browser_probe_crash_real.py`, `tests/test_click_flow.py`; Dep yes; E yes; V unknown for `bld_590d9bc2`: `browser_check` is not among the evidence keys the main session listed - needs a read-only production query | 5 (L) |
| 19 | Visual review | present: `VisualQAExecutor` flag-gated(`OMNI_VISUAL_QA`=1) `investor_app.py:918-919`; 5 enforced rules `visual_qa.py:1133`; design critic founder only | present; whole-page review flag-gated(`OMNI_REVIEW_FULL_PAGE`=off; worker default `on`, `write-env.sh:151`) | present, no full-page review `investor_app.py:930-931` | n/a | Yes when `OMNI_VISUAL_QA=0` (`visual_qa.py:1210-1211`). Contrast and labels are advisory (`visual_qa.py:1129-1133`). Motion pass is evidence only (`visual_qa.py:1202-1205`). | F; C yes; T CI `tests/test_visual_qa.py` (AGENTS.md lists it as a fake at the seam); Dep yes; E yes; V yes for L: visual QA ran and found the 404 image (main-session fact) | 6 (L) **[verified]** `visual_qa.py:1133` `DEFAULT_ENFORCED` (5 rules) is used when `OMNI_VISUAL_QA_ENFORCE` is unset (`:1136-1140`); the flag is in no `infra/` file. mech.md said "shadow" here and was corrected. |
| 20 | Security tests | present: `hostile_repository_scan` `security_testing.py:22-41` (path escape, private key, two secret names, manifest commands), called `worker_tasks.py:1766`, gate `:1351-1352`; G6 secrets block `worker_tasks.py:1680`; review keeps security findings blocking `product_review.py:201` | same | same, without the model review | n/a | Not skippable, but narrow: a static scan with three content patterns; no dynamic test (auth, injection, headers) exists in the chain. | P; C yes; T CI (`hostile_repository_scan` named in `tests/test_m5_web_saas_acceptance.py`, `tests/test_site_content_engine.py`); Dep yes; E yes; V unknown: `gates.security` of `bld_590d9bc2` was not in the listed keys - needs a read-only production query | 5 (L) **[verified]** `security_testing.py:22-41` re-read (path escape, private key, 2 secret names, manifest argv). |
| 21 | Accessibility and performance tests | present: G3 block `worker_tasks.py:1678`; G4 warn `:1679` (`skill_units/gate.py:84`); G8 load warn `:1696-1697`; RTL warn `:1699-1700` | present (same gates) | visual check only | n/a | Performance: yes, G4, G8 and RTL are `warn` (`skill_units/gate.py:70`, `:78`, `:84-85`). Accessibility: G3 blocks; contrast is advisory (`visual_qa.py:1129-1133`). | P (a11y blocks, performance warns); C yes; T CI `tests/test_skill_gates.py`, `tests/test_rtl_verify.py`; Dep yes; E yes; V yes for a11y on L: `gate-G3-a11y_heading_order` failed round 0 of `bld_590d9bc2`, and a 2026-12-13 owner build failed on the same rule (main-session facts). Performance: V unknown | 6 (L, a11y only) **[verified]** `skill_units/gate.py:84-85` (`G3` block, `G4` warn). |
| 22 | Failure diagnosis | present: taxonomy `autonomous_core.py:431-440`; trace `:685-691`; evidence `worker_tasks.py:1908-1916`; error code `:525`; announcement `:2317-2319`; incident `:2214-2216` (`OMNI_BUILD_INCIDENTS=record`, `write-env.sh:119`) | present + route trace `site_content/__init__.py:553-554` | present | failed build said in the chat `worker_tasks.py:2280-2281` | n/a (evidence only; it never decides a build). | F as recording, P as diagnosis; C yes; T CI `tests/test_build_reliability_20261108.py`; Dep yes; E yes; V yes for L: `repair_trace`, `round_snapshots`, `repair_stop_reason`, `kept_round` present in `bld_590d9bc2` (main-session fact). The root cause (a false-positive test) was found by a human reading it, not by the chain | 6 (L) **[verified]** `write-env.sh:119`. |
| 23 | Autonomous repair | present: loop `autonomous_core.py:584-769`; up to 6 rounds `investor_app.py:991`; second chance `:993`; agentic repair founder only `worker_tasks.py:1544` | present: content repairer `site_content/__init__.py:470`; declines platform-owned failures `autonomous_core.py:622-629` | present: definition repairer `game_kit/builder.py:229-233` | n/a | It is skipped when round 0 passes (`autonomous_core.py:584`). A failed repair cannot end READY. In flight: #755 (repair strategy rotation). | F; C yes; T CI `tests/test_v22_autonomous_core.py`, `tests/test_agentic_repair.py`; Dep yes; E yes; V ran, failed: 6 rounds, same first failure each time, 5 discarded (round 4 `no_progress_repository_cycle`), stop `max_repair_rounds` (main-session fact) | 5 (L) **[verified]** `investor_app.py:991`, `:993`; `autonomous_core.py:584`, `:712-719`, `:750-755`, `:770-773`. |
| 24 | Regression tests | present inside the loop only: the full chain re-runs each round `autonomous_core.py:727`; worse candidates discarded `:730-756`; plan floor `:684`; test-edit guard `:658` | same | same | n/a | Yes for the model review: after `OMNI_MAX_REVIEW_ROUNDS` (2, `investor_app.py:937`) enforced rounds, blocking findings no longer block (`product_review.py:247`, `:257-258`); a reviewer outage gives no findings (`:182-183`); new findings in a re-review are downgraded (`:214-222`). On B, advisory-owned failures turn a round into a pass (`site_content/agents.py:1431-1434`). No regression suite across versions exists for builds. | P; C yes; T CI `tests/test_verification_group.py`, `tests/test_round_preflight.py` (real `_verification_executor` chain per AGENTS.md); Dep yes; E yes; V yes for L: 5 of 6 candidates discarded and `kept_round` recorded (main-session fact) | 6 (L) **[corrected: T - `tests/test_verification_group.py` drives the real `_verification_executor` composition but replaces the sandbox with `FakeRemote` (`:41-58`, patched at `:98`), whose `_run` returns canned stage output and skips `validate_command`: a permissive double at the sandbox seam. Also `product_review.py:247`: the review stays enforced in any round where another stage failed (`others_failed`), the 2-round limit applies only when it fails alone. Level unchanged.]** |
| 25 | Final independent verification | present, not independent: quality + security `worker_tasks.py:1765-1766`; `evaluate_release_gates` `:1302-1358`; release policy `:1772-1782`, forced `enforce` when `OMNI_ENV` is staging or production `release_policy.py:325-326`; capability gate `:1816-1820` | same | same | n/a | No: a missing quality report fails closed (`worker_tasks.py:1777-1780`). But the verifier is the same worker process and the same gateway as the builder; nothing outside the build approves it. | P; C yes; T CI `tests/test_release_policy.py`, `tests/policy_fixtures.py` (fake engine); Dep yes; E yes; V yes for L: `bld_590d9bc2` ended `verification_failed` and was not released (main-session fact) | 6 (L) **[verified]** `release_policy.py:321-327`; `worker_tasks.py:1765-1782`. |
| 26 | Live preview | in-build start check `investor_app.py:906-907`; live preview after the build: route `investor_app.py:4032`, enqueue `:4081`, worker `worker_tasks.py:2723`, `:2978` | same | same | n/a | The in-build preview start cannot be skipped (PREVIEW failure -> `preview_not_ready`, `worker_tasks.py:1307-1318`). The live preview is a separate job: a build is READY without one. A failed build has no version unless it is a founder draft (`worker_tasks.py:1852-1859`). | F; C yes; T CI `tests/test_preview_smoke.py` - permissive double `_LocalSandbox :45` (seam rule), `tests/integration/test_live_preview_runtime.py`; Dep yes; E yes; V partial: `STATUS.md:4491` cites preview `prv_c242ef7e` (2026-10, older code); current V unknown - needs a read-only production query | 5 (L) **[verified]** `tests/test_preview_smoke.py:45`; `STATUS.md:4491`. |
| 27 | Delivery / download / share | ZIP export `investor_app.py:2115-2123`; preview sharing `:4133-4134`; version commit `worker_tasks.py:1863-1873` | same | same | n/a | n/a to the build result (after the build). | P; C yes; T CI (not opened: no test file named for export of builds found by my search; `tests/test_evidence_export.py` is a different export); Dep yes (Vercel); E yes; V unknown - needs a read-only production query | 5 (L) **[corrected: a test of the export exists - `tests/test_images_as_files.py:432-435` runs the real `UnifiedOmniEngine.export_zip`; the v28 route calls `_v28.export` (`investor_app.py:2118`), whose own test I did not identify, and `/export` is only listed in `tests/test_m5_creator_workspace.py:169`. T stays partial; level unchanged.]** |
| 28 | Publishing | flag-gated(`OMNI_SITE_PUBLISH`=off) `site_publish/config.py:98-104`; routes `investor_app.py:3083-3094`; needs acceptance PASS `:3066-3068`; legacy promote refused 501 `investor_app.py:498-506` | same (slice 1 is content sites, `STATUS.md:1317`) | same | n/a | n/a (not part of a build). | P; C yes (route); T CI `tests/test_site_publish.py`, `tests/test_site_publish_pg.py` (pg tests run only in the non-required pg workflow, AGENTS.md law 11); Dep yes (code in the Vercel app); E no per `STATUS.md:1317` ("OFF, NOT live", 2026-11-28), current value unknown (Vercel env); V no | 4 **[verified]** `site_publish/` is unchanged `bd0b12bc`->main; no `/site` call in `assets/app.js` (grep, 0 hits; the button calls `publishNotConfigured`, `app.js:2803`, `:4100`); `STATUS.md:1317`. Level 4 stands; mech.md said 3 and was corrected to 4. |
| 29 | Continued editing in chat | modification route `investor_app.py:4245-4246`, enqueue `:4307`, worker `worker_tasks.py:2426`, `:2654`; chat intent `conversation/supervisor.py:129` | same | not checked | present as the offer in the conversation `investor_app.py:2876-2877` | n/a to the first build. A modification has its own gates (not audited here). | F unknown; C yes; T CI `tests/test_m4_modification_engine.py`, `tests/test_m4d2b_parity_and_worker.py`; Dep yes; E yes; V stale: `STATUS.md:4380` "last real run 2026-10-08 (`mod_c14435dc`); not re-run on this code" | 5 (L) **[verified]** `STATUS.md:4380`. |

### 3. Findings that cut across rows

1. The chain exists end to end for L, B and G, and for the owner's account every one of the three latest real builds failed. Rows 14, 15, 17 and 23 ran in `bld_590d9bc2` and their output was not accepted: that single build cost 8.09 USD and 2610 s for no version (main-session fact).
2. Steps 1-9 live in the conversation and the admission route, not in the worker. The worker's own steps 1, 3 and 5 are absent: it trusts the approved prompt and contract (`worker_tasks.py:1446-1456`).
3. The plan (row 6) and the plan's agent assignment (row 7) are recorded, not executed: `enforce` needs `OMNI_PLAN_DRIVEN=1` (`worker_tasks.py:2190`), which no file under `infra/worker-host/` sets.
4. "Independent" verification (row 25) is the builder's own process. The model review stops blocking after two enforced rounds (`product_review.py:247`), and on route B advisory-owned failures are removed from the round (`site_content/agents.py:1413-1434`).
5. Warn-only today (a finding never fails a build): G4 performance, G8 load, RTL, click flow, G-APPLE design, A4 placement, PRO, HE, G11, BRAND, SHARE, SITE_PARITY, SITE_CLAIMS, APP_STATES (`skill_units/gate.py:64-79`, `:84-85`). Blocking: G1, G3, G5, G6, G10 (`:83-85`).
6. Security (row 20) is a static scan of three content patterns plus the manifest; no dynamic security test is in the chain.
7. Design crew, stage routing, design critic and agentic repair run for the owner or founder account only (`site_content/__init__.py:134-141`, `design_review.py:136-141`, `worker_tasks.py:761-774`). Another account's build has none of them.
8. Publishing (row 28) is the lowest row: level 4, off.
9. Seam rule: `tests/test_behavior_acceptance_in_build.py:67` and `tests/test_preview_smoke.py:45` use a local sandbox double (seen); AGENTS.md also lists `tests/test_browser_probe.py`, `tests/test_visual_qa.py` and `tests/test_acceptance_coverage.py`. The worker-job tests drive the real `_run_live_build_job` with injected doubles for jobs, platform, workspace and model (`tests/test_site_crew_code.py:227`, `tests/test_generated_images_in_page.py:309`). **[corrected: `tests/test_site_crew_code.py` also overrides the engine's `build` (`SpecEngine`, `:136-153`), so that worker-job test never reaches the sandbox or the chain; and `tests/test_verification_group.py` (listed by AGENTS.md as crossing the real chain) uses `FakeRemote` for the sandbox (`:41-98`).]**

Count by level: level 6 = 13 rows (4, 7, 8, 10, 11, 12, 13, 16, 19, 21, 22, 24, 25); level 5 = 15 rows (1, 2, 3, 5, 6, 9, 14, 15, 17, 18, 20, 23, 26, 27, 29); level 4 = 1 row (28). None at 7 or above; none below 4.

### Not checked, with the reason

- No test was run (audit rule); "T" means the file exists under `tests/`, which CI runs. Whether each of the 74 conversation tests uses a real or a fake interpreter was not opened.
- Vercel environment values (`OMNI_INTAKE_MODEL`, `OMNI_INTAKE_VIA_WORKER`, `OMNI_SITE_PUBLISH`, `OMNI_REDIS_URL`): unknown (Vercel env).
- The `WORKER_ENV` / `WORKER_ENV_OVERRIDES` secrets: not readable; any flag marked "worker default" may be overridden there (for example `OMNI_PLAN_DRIVEN`, `OMNI_GATE_*`, `OMNI_BROWSER_CHECK`, `OMNI_VISUAL_QA`).
- Production rows (build_jobs, agent_runs, intake_reservations, previews, modifications): no query was made, so V for routes B, G and I, and for rows 18, 20, 26, 27, 29, is unknown beyond the committed citations.
- `repository_assets.py` (the marker transform near `:200`): cited from the main-session fact, not opened.
- The modification pipeline's own gates (`worker_tasks.py:2426-2636`) and the preview acceptance runner (`worker_tasks.py:2792-2831`): located, not read in full.
- `site_content/agents.py` beyond `AdvisoryFilterExecutor` (`:1375-1435`), `game_kit/probe.py`, `intake/conversation_agent.py`, `g_apple/`, `click_flow.py`, `rtl_verify.py`, `runtime_load.py`: only their install points and default modes were read.
- Route G and route B real builds: only `STATUS.md:844` (`bld_9f402362`, game, failed) and `STATUS.md:1772`, `:1831` (`bld_3938e570`, library route, failed) were found; I did not search for a READY build of either route beyond a grep of STATUS.md, docs/evidence and smoke.
- In-flight PRs #749-#752, #755, #756 were not read; rows 11, 13, 15, 17 and 23 name the ones that would change them.

---

## A3 — Mechanisms against the directive (main 618c0b8c, audit 2026-12-14)

Covered: nine mechanisms (team selection, repair engine + bld_590d9bc2 root-cause from code, gates/verifier, checkpoint/resume, evidence record, score engine, owner control UI, learning, delivery), read-only from `omni_prod/`, `infra/worker-host/`, `.github/workflows/`, `tests/` (names only; no test was run).

Legend: D defined only · P partial · F full · C connected to the build engine · T tested · Dep deployed · E enabled · V verified in a real build. "T yes (file)" = a test file exists; CI runs every test file per AGENTS.md law 11 (`scripts/ci_test_coverage.py`) — I did not run it. "main-session fact" = given by the orchestrator. "(inferred)" = deduced from code, not observed.

---

### 1. Team selection — static or dynamic per brief?

**Answer: static.** The build engine is a fixed trio (architect, generator, repairer) built in one line; "selection" is only (a) a route switch (`site_content.decide`, game profile) and (b) account-scoped flags that add a fixed crew. No code picks agents from the brief.

| Component | Evidence | D/P/F | C | T | Dep | E | V | Level |
|---|---|---|---|---|---|---|---|---|
| Engine trio `ArchitectAgent / GeneratorAgent / RepairAgent` | `investor_app.py:989-993` (`_live_components`), one constructor for every build on route L | F | yes — worker → `components_factory` → `engine.build` (`worker_tasks.py:1758-1761`) | yes (`tests/test_repair_*.py`, `test_agentic_repair.py`) | yes (worker 618c0b8c, main-session fact) | yes | yes (bld_590d9bc2 ran it; failed) | 6 **[verified]** constructor at `investor_app.py:988`, arguments to `:993`. |
| `agent_team.plan_team` (12 roles, `DEFAULT_TEAM = tuple(AgentRole)`) | `agent_team.py:19`, `:35-53`; branches only on `has_ui/has_mobile/has_game` | P (a plan dict, no agent is instantiated from it) | **no** — only returned as JSON by demo routes `investor_app.py:825`, `:850`, and `universal_brain.py:54` | unknown | Vercel side | n/a | no | 1 **[verified]** callers re-grepped: `investor_app.py:825`, `:850`, `universal_brain.py:54` only. T is yes, not unknown: `tests/test_v24_international.py:9`. |
| `teams.py` | `teams.py:4-11` — human RBAC roles (owner/admin/developer…), **not** agent teams; no importer in `omni_prod`, `scripts`, `tools` | F for what it is | no | unknown | — | — | — | 1 (0 as "team selection") **[corrected: T is yes - `tests/test_v24_international.py:25` imports it; "no importer in omni_prod, scripts, tools" verified]** |
| `specialist_agents.MultiAgentReviewTeam` (qa, security, ux, architecture — fixed tuple) | `specialist_agents.py:29-30`; one call site `investor_app.py:1030` (legacy `/api/live/build` path, not the v28 worker job) | P | no for the v28 build job (not in `worker_tasks`) | unknown | Vercel side | unknown | no | 1 **[verified]** single call `investor_app.py:1030`, inside the legacy sync route that the durable deployment refuses with 410 (`:508-512`). |
| `agents_registry.py` / `agent_catalog.py` | read by `product_architect._required_agents` `product_architect.py:861-867`: agent **keys** chosen by skill intersection and written into the contract; no agent object is created from them. Importers: `product_architect`, `registry_audit`, `truth_lock` only | P (names only) | names reach the contract; not the engine | yes (`tests/test_registry_audit.py`, AGENTS.md rule 3) | yes | yes | no | 2 **[corrected: the importer list is longer - also `build_contract.py`, `runtime_bindings.py`, `skill_catalog.py`, `skills_registry.py`, `brand_logo/__init__.py`; the conclusion (names only, no agent object) stands; `product_architect.py:861-867` verified]** |
| `agent_os/` recorder (`BuildAgentRecorder` / `PlanBoundRecorder`) | `worker_tasks.py:2184-2190` (`OMNI_AGENT_RECORDER` default on; `OMNI_PLAN_DRIVEN=1` makes the plan govern); `agent_os/recorder.py:592-603` | F as a **recorder** of what ran; it does not choose agents | yes | yes | yes | recorder on; plan-driven: unknown (WORKER_ENV secret) | V unknown — needs a read-only production query (`agent_runs`, `agent_tasks`) | 5 (was 3) **[corrected: level 3 -> 5. C `worker_tasks.py:2184-2190`; T `tests/test_agent_os.py`, `tests/test_plan_driven_execution.py`; Dep worker on main; E: `OMNI_AGENT_RECORDER` defaults to on (`:2185`) and no `infra/` file sets it. V unknown keeps it below 6. `OMNI_PLAN_DRIVEN` is in no `infra/` file or `deploy-worker.yml` (0 hits), so plan-driven is off unless the unreadable secret sets it.]** |
| `agent_os/resolver.required_skills` | `agent_os/resolver.py:27-40` — fixed skill tuples per family + Hebrew/sign-in keyword tests | P | not on the worker build path (inferred from importer list) | unknown | — | — | — | 1 |
| `capability_planner.py` | imported by `worker_tasks`, `product_architect`, `conversation/supervisor` — plans **asset capabilities** (images, logo), not agents; `worker_tasks.py:749-754` | F | yes | yes | yes | yes | yes (bld_590d9bc2: 17 images, `asset_capabilities` key present — main-session fact) | 6 (as asset planning; not team selection) **[verified]** importer list re-grepped (`worker_tasks`, `product_architect`, `conversation/supervisor`, `discovery`, `generated_images`, `media_pipeline`, `badge_icons`, `universal_brain`). |
| **Design crew on the code builder (#748, commit 618c0b8)** | `site_content/crew_stage.py:1-33` (one art-director call + ≤1 correction on the `architecture` stage, brief → locked contract → spec requirement `DESIGN-BRIEF-CODE`); installed `site_content/__init__.py:438-444`; called `worker_tasks.py:1513` | F for "art director before the architect"; the developer/reviewer of the content crew are **not** on route L | yes (route L) | yes — `tests/test_site_crew_code.py` (commit message: real worker job + real `RoutedModelGateway`, provider is the only double) | yes | **owner account only**: `OMNI_SITE_CREW=owner` and `OMNI_SITE_CREW_CODE=owner` (`write-env.sh:157`, `:160`; code default off `site_content/__init__.py:155-169`) | yes — bld_590d9bc2 `crew.status=applied`, 1 correction (main-session fact). Evidence key is `site_route.crew` (`site_content/__init__.py:537-540`) | 6 (one real build; build failed) **[corrected: T - the provider is NOT the only double. `tests/test_site_crew_code.py:136-153` `SpecEngine.build` replaces the engine build (spec + generate, then a canned passed report: no sandbox, no verification chain, no repair); `quality_fn`/`security_fn` are lambdas (`:229`); jobs, platform and workspace are `BuildHarness` doubles (`:49`). The gateway (`RoutedModelGateway`, `:128-133`) and `_run_live_build_job` are real. Flags verified: `write-env.sh:157`, `:160`; install `site_content/__init__.py:438-444`. Level unchanged.]** |
| Content-route crew (director, page developer, reviewer) | `site_content/agents.py:755`, `:990`, `:1066`; flag `OMNI_SITE_CREW` `site_content/__init__.py:126-141` | F | yes (route B) | yes (`tests/test_site_crew_*.py`, 6 files) | yes | owner only | V unknown — needs a read-only production query | 5 |
| Per-stage **model** plan (not team) | `stage_routing.py:71-78` — a reviewed constant; owner account only (`write-env.sh:151` `OMNI_STAGE_ROUTING=owner`) | F | yes (`worker_tasks.py:874-879`) | yes | yes | owner only | yes (art director on claude-fable-5-2 in bld_590d9bc2 — main-session fact) | 6 **[verified]** plan constant is `stage_routing.py:73-80` (not `:71-78`); repair escalation `:79`; `write-env.sh:151`. |

**Gap vs directive:** no component reads a brief and composes a team. `plan_team` is the only "team planner" and it is display-only. In-flight #750/#752 add more fixed crew members; they would not make selection dynamic. **[corrected: one component does name agents per brief - `planning/architect.ChiefArchitect.plan` (`planning/architect.py:162-200`, `agent_requirements` `:200`) builds a task graph with a `responsible_agent` per task (`:37`), checked by `AgentSkillRouter.assign` (`planning/router.py:17-18`), called from the conversation (`conversation/supervisor.py:1053-1063`) and bound to the build at admission (`investor_app.py:3756-3757`). It is recorded, not executed: enforcement needs `OMNI_PLAN_DRIVEN=1` (`worker_tasks.py:2190`), set in no `infra/` file. So dynamic selection is "defined and recorded, not driving the engine"; the mechanism level 2 stands.]**

**Mechanism level: 2** (static composition connected; dynamic selection = level 1, code exists but is not connected).

---

### 2. Repair engine against directive §11

The live loop is `AutonomousProductEngine._build` (`autonomous_core.py:442-786`). `repair_loop.py` (18 lines, `decide_after_failure`) and `error_taxonomy.py` are **not** on the build path: only `orchestrator.py` imports `repair_loop`, and only `staging_simulation.py`/`acceptance_pipeline.py` import `orchestrator`. `gate_regression.py` has no importer (run by `gate-regression.yml`, dispatch only).

#### 2.1 Checklist

| §11 item | State | Evidence | Gap |
|---|---|---|---|
| Failure classification | **P** | `failure_taxonomy.py:17-36`: layer from the acceptance id, `failure_type` = first words of the message. Recorded per round (`autonomous_core.py:431-434`, evidence `failure_taxonomy`). `stage_rank` `autonomous_core.py:338-363` | It is a **label for the record**. No branch of the loop reads it; every failure gets the same repair call. `error_taxonomy.classify_error` (transient/user_code/policy…) is unreachable. No class "the check itself is wrong" |
| Root-cause analysis | **P** | Only inside the model: agentic `_SYSTEM` "find the root cause" (`agentic_repair.py:58-59`); tools read/search/edit/submit (`:104-166`) | No platform-side analysis; no separate diagnosis step or artefact; nothing verifies the stated cause (`note` on submit is only traced `:228`) |
| Locating the file | **P** | `repair_contracts.attributed_files` `:236-257` — exact path / unique basename found in the failure text → `candidate_files` (`autonomous_core.py:196`) | Pure string match on the diagnostic. For a failing pytest test it names the **test file** (the traceback path), i.e. the file the repairer may not really edit (inferred) |
| Choosing the agent | **no** | One `engine.repairer` for all failures (`autonomous_core.py:617`); swapped once per build by route/account: agentic (`worker_tasks.py:757-783`), content repairer, game repairer | No per-failure agent choice |
| Focused fix | **P** | "smallest safe patch" (`autonomous_agents.py:102-106`); exact edit blocks, whole-file rewrite refused over 12 000 chars (`agentic_repair.py:41`, `:146-150`); pre-flight confines a patch to the flagged files (`autonomous_core.py:296-299`); plan floor (`:684`) | In the main loop any file may change; `OMNI_REPAIR_STRUCTURED_V1` path that enforces "only candidate files" is off by default (`autonomous_agents.py:252`, `:277-279`) **[verified]** `autonomous_agents.py:252`, `:277-279`. |
| Re-test | **F** | Every candidate goes through the full chain: `autonomous_core.py:727` | Full chain every round (cost/time: 2610 s in bld_590d9bc2) |
| Regression test | **P** | Whole chain re-run, so earlier checks re-run; a candidate that fails a new check and ranks lower is discarded (`judge` `:394-408`, `:736-756`) | No regression test is **added** for the fixed defect; no cross-build regression suite |
| Change of model or strategy | **P** | Model: owner only — repair call 1 Sonnet, from call 2 Opus (`stage_routing.py:77`). Strategy: one fixed "NO_PROGRESS" sentence after a no-progress round (`autonomous_core.py:566-577`, `no_progress_retries` = 1 `investor_app.py:993`); agentic → classic fallback when the agent changed nothing (`agentic_repair.py:238-249`) | One escalation step, then the same model for rounds 2-6. No strategy rotation (e.g. "question the test", "rewrite the module", "ask the verifier"). **#755 in flight would change this row** **[verified]** `stage_routing.py:79` (cited `:77`); `autonomous_core.py:566-577`; `investor_app.py:993`. |
| Not repeating a failed fix | **P** | Repository fingerprints `seen` (`:476`, `:712-719`); `discarded_signatures` — two discards with the identical failure set stop the loop (`:750-755`); `REPAIR_REGRESSION` note with the introduced failures' evidence to the **next** round only (`:744-748`, `_regression_evidence` `:147-158`) | Memory is one round deep: notes are cleared after one use (`:600-611`); the agentic `history` is per round (`agentic_repair.py:180`). The model is never shown the diff it tried, nor a list of all earlier attempts. A fingerprint hit costs a paid model call first |
| Keeping assets and code that already passed | **P** | Best version kept and restored (`:484`, `:749`, `:774-775`); every round snapshotted (`worker_tasks.py:205-229`); plan floor; test-edit guard; generated images come from the capability stage before the loop and are re-inserted by the transform | Granularity is the whole repository. A candidate that fixed 3 of 4 failures but is "worse" by rank is dropped whole; no per-file/per-check merge |
| Resuming from the last good stage | **F (L, G) / P (B)** | Checkpoints `spec` / `round` / `finished` (`autonomous_core.py:459`, `:563`, `:588`, `:777`; `build_checkpoint.py:1-31`) | Route B: only the spec checkpoint is resumable (`build_checkpoint.py:113-119`). See §4 |

| Repair engine | D/P/F | C | T | Dep | E | V | Level |
|---|---|---|---|---|---|---|---|
| Loop + guards + agentic repairer | P against §11 | yes (`worker_tasks.py:1758-1761`) | yes — 15+ files `tests/test_repair_*.py`, `test_agentic_repair.py`, `test_round_preflight.py`; seam: `test_round_preflight.py`/`test_verification_group.py` cross the real chain (AGENTS.md rule 2); others not inspected | yes | yes (agentic: founder accounts only, default `founder` `worker_tasks.py:761`) | ran in bld_590d9bc2 and **did not converge** (6 rounds, 5 discarded) | **5** — enabled and exercised; "verified in a real build" (6) is not met: the one cited real build shows it failing **[verified]** `worker_tasks.py:757-783`; loop lines `autonomous_core.py:584`, `:598`, `:712-719`, `:727`, `:744-756`, `:770-773` re-read. |

#### 2.2 Why the six rounds of bld_590d9bc2 repeated the same failure — from the code

1. **Who writes the test.** `tests/test_app.py::test_a26_copy_quality` is written by the code generator model, not the platform: the generator is told to "Generate automated tests" and to map verification commands to acceptance ids (`autonomous_agents.py:69`, `:83`, `:95`). `A26` is a spec acceptance id (no `A26` literal exists in `omni_prod/`); the phone regex is the model's own. The sandbox runs those commands, so **the builder's own test decides the verdict** at the threshold (`investor_app.py:888-903`).
2. **May repair edit the test?** Barely. `TestEditLedger.review` (`test_edit_guard.py:301-323`) reverts any test edit that `judge` refuses. `judge` (`:192-230`) allows only: same line count (`:200`), the changed line is an `assert` (`:222`), and only its literals differ (`:224`); or a `for X in (literals)` tuple. A regex on a non-assert line (`re.compile(...)`, `re.findall(...)`) → "a non-assert line changed" → reverted. If the regex literal sits inside the assert line itself, replacing it passes `judge` (skeleton unchanged) — I cannot see the generated test, so which case applied is **unknown**; `evidence.test_edits.refused` and `repair_trace[].test_edit_refused` of the build would say. Both prompts also tell the model not to touch tests (`agentic_repair.py:59-63`).
3. **What the repair prompt gets.** The spec, the failing report's failures (id, message, evidence = log tail), `candidate_files`, and — agentic — the file list with read/search tools (`agentic_repair.py:182-190`). There is **no instruction or channel for "the check is wrong"**: a repairer that concludes so and submits no change is recorded as `no_change` and the classic one-shot repair is called instead (`agentic_repair.py:238-249`). The only compliant fix is to change the product so no ISO date is on the page (inferred), which risks breaking other checks.
4. **Why "the same first failure" six times.** `trace[].first_failure` is `failures[0]` of the report the round **starts from** (`autonomous_core.py:599`, `:688`). After a discard the loop restores the best version and **its** report (`:749`). With every candidate discarded, the best version stayed round 0, so every round started from round 0's report and its head failure. The repetition is structural, not six independent re-occurrences.
5. **Why 5 of 6 were discarded.** A candidate is "worse" when it fails a check the best version did not fail **and** ranks below it (`judge` `:405-407`; rank = lowest failing stage, then count `:384-391`). Each candidate therefore introduced a new failing check at an earlier/equal stage with more failures. The stop "two discards with an identical failure set" (`:750-755`) did not fire, so the five discards had **different** failure sets — the repairer broke something different each time (inferred from the stop not firing; `repair_trace[].discarded` in the build's evidence lists what).
6. **What `no_progress_repository_cycle` detects (round 4).** The candidate's sha256 fingerprint equals a repository state already verified in this build, and is not the current one (`:712-716`; unchanged current repo is `no_progress_repository_unchanged`). The sandbox is deterministic, so re-verifying is skipped. Production has one second chance (`OMNI_NO_PROGRESS_RETRIES` default 1, `investor_app.py:993`): `second_chance` (`:566-577`) appends the fixed NO_PROGRESS note and `continue`s — the round is counted (`rounds += 1` at `:598`) but nothing is verified. So: rounds 1-3 discarded, round 4 = a repeat of an earlier candidate (paid, not verified), rounds 5-6 discarded, loop exhausted → `max_repair_rounds` (`:770-773`). Matches the main-session facts.
7. **Model/strategy rotation and memory.** Owner plan: Sonnet for repair call 1, Opus from call 2 (`stage_routing.py:77`) — one step. No rotation after that; no memory beyond the one-round `REPAIR_REGRESSION` note. Nothing escalates "same root failure survived N rounds" to a different actor (the art director, the verifier, a test-fixing role, or the owner).
8. **No platform guard on the test's quality.** Pre-flight checks syntax, stdlib shadows, plan coverage and image-marker tests only (`autonomous_core.py:270-279`); nothing lints a model-written regex against platform-inserted content (dates).

**Root cause in one line:** a model-written test with a false-positive regex is treated as ground truth, the repairer is (mostly) forbidden to correct it and has no way to report it, and the loop's only responses are "discard and retry from round 0" — so six paid rounds re-attacked the same unfixable-by-rule failure. **#755 (A26 phone guard, strategy rotation, image markers) is in flight, not on main.**

---

### 3. Verification gates and the independent verifier (§39)

Chain built in `investor_app._verification_executor` (`investor_app.py:879-944`); post-loop release gates in `worker_tasks.py:1764-1783`.

| Gate | Where | Blocking? | Evidence |
|---|---|---|---|
| Consistency (syntax, imports, routes, assets, manifest) | `consistency_gate.ConsistencyGateExecutor` | blocking (threshold); `OMNI_CONSISTENCY_GATE=0` turns it off | `investor_app.py:898-899` |
| Dependency allowlist | `dependency_policy.DependencyGateExecutor` | blocking | `:900-901` |
| Sandbox build + **the builder's own tests** (acceptance A-codes) | `RemoteSandboxRepositoryExecutor` | blocking (threshold; later stages do not run if it fails) | `:888-893`, `:902-904` **[verified]** `verification_group.py:118-120`: a threshold failure returns before any post-build stage. |
| Preview starts | `preview_smoke.PreviewReadyExecutor` | blocking | `:906-907` |
| Behavioural acceptance (HTTP plan in `.omni/project.json`, model-written) | `behavior_acceptance` | blocking; env switch | `:910-911` |
| Browser click-through | `browser_probe.BrowserFlowExecutor` | blocking; env switch | `:914-915` |
| Visual QA (DOM audit + screenshots) | `visual_qa.VisualQAExecutor` | **shadow** unless a finding kind is in `OMNI_VISUAL_QA_ENFORCE` (`visual_qa.py:1147`, `:1268-1288`); value on the worker: unknown (WORKER_ENV) | `:918-919` **[corrected: NOT shadow by default. When `OMNI_VISUAL_QA_ENFORCE` is unset, five rules block: `no_mobile_viewport`, `h_overflow`, `offscreen_control`, `overlap`, `broken_image` (`visual_qa.py:1133`, `enforced_rules` `:1136-1140`; blocking list `:1268`). Shadow happens only if the variable is set to an empty or unknown list. The variable is in no `infra/` file; the comment at `investor_app.py:916-917` ("shadow mode") and the class docstring are stale.]** |
| Product review (model QA + static probes) | `product_review.ProductReviewExecutor` | blocking for at most `OMNI_MAX_REVIEW_ROUNDS`=2 enforced rounds, then advisory (`product_review.py:13-15`, `:247`); new findings in a re-review are downgraded (`:215-222`) | `:935-937` **[verified]** `product_review.py:247` - with the nuance that the review stays enforced in any round where another stage failed (`others_failed`). |
| Quality score ≥ 80 (6 weighted dimensions + blockers) | `quality_gate.assess_repository` `:39-117`, `QualityAwareExecutor` | blocking, repairable | `investor_app.py:943`; again post-loop `worker_tasks.py:1765` |
| Skill gates G3, G6, G1, G10, G5 | `skill_units/gate.py:84` | **block** | installed `worker_tasks.py:1680-1689` **[verified]** `skill_units/gate.py:83-85`; installs at `worker_tasks.py:1677-1686`. |
| Skill gates G4, HE, G11, BRAND, SHARE, PRO, A4, G8, GAME, APPLE, SITE_*, FLOW, APP_STATES, RTL | `skill_units/gate.py:64-79`, `:84-85` | **warn** (calibrating) unless `OMNI_GATE_<X>` overrides | same |
| Design critic (vision score 0-100) | `design_review.py:127-143` | `must_fix` blocks once per build; founder accounts only | `worker_tasks.py:1610-1611` |
| G-APPLE design gate, click-flow, RTL, runtime-load, app-states | installed `worker_tasks.py:1695-1731` | warn | `skill_units/gate.py:64-79` |
| Security scan, rights/IP | `security_fn`, `rights` | blocking for READY | `worker_tasks.py:1766-1769` |
| Release policy (a check that did not run is not a pass) | `release_policy.enforcement_mode` `:321-327` — always `enforce` on staging/production | blocking | `worker_tasks.py:1773-1782` **[verified]** `release_policy.py:321-327`. |
| Capability evidence (required assets VERIFIED) | `capability_stage.finalize_native` | blocking | `worker_tasks.py:1783-1817` |
| `verification_verdict` (PASS / FAIL / NO_CHECKS) | `verification_verdict.py:1-16` | rule for every stage: "could not verify" is FAIL | used by 14 modules |
| `verification_group` | `investor_app.py:939` | runs the post-build stages together, reports all failures | |
| `verification_contract.py` | only importer: `tools/deployment_verify.py` | not on the build path | — |
| `capability_verification.py` | importer: `capability_executor` | on the asset path | — |
| `attestation.py` | `attestation.py:11-16` — unsigned in-toto statement (`'signed': False`); **no importer** | **not connected** | level 1 **[verified]** no importer in `omni_prod/`, `scripts/`, `tools/`, workflows; only `tests/test_v18_supplychain_security.py:2`. |

**Is the final verifier independent of the builder?**

| Question | Answer | Evidence |
|---|---|---|
| Separate process? | Partly. Tests, preview and browser run in the remote sandbox (`investor_app.py:888-891`); gates and the model review run inside the worker process that built | same |
| Different model? | **No, for the owner's builds**: codegen = Opus, text review = Opus; the plan records `independence_waived: True` (`stage_routing.py:25-27`, `:75-76`, `:105`). Other accounts: the same routed gateway with task tag `review`; the model chosen is not guaranteed to differ (unknown per build; `model_route_events` in evidence would show) | **[verified]** `stage_routing.py:25-26`, evidence `:106-107`. |
| Can the builder's own tests decide the verdict? | **Yes.** Acceptance A-codes are the generator's tests and the generator's manifest commands; they are the threshold of the chain. bld_590d9bc2 failed on exactly such a test (main-session fact). The `quality_gate` "functional_traceability" dimension also reads the builder's own `.omni/project.json` (`quality_gate.py:52-57`) | |
| Platform-owned checks exist? | Yes: skill gates, visual QA, click-flow, consistency, asset markers, fact canon (`skills_runtime.py:399-460`) are platform code the model cannot edit | |
| A final verifier distinct from the repair loop? | **No.** The post-loop step re-computes quality/security/rights on the kept repository (`worker_tasks.py:1765-1769`); it does not re-run tests with an independent agent, and no "verifier identity" is recorded | |

| Mechanism | D/P/F | C | T | Dep | E | V | Level |
|---|---|---|---|---|---|---|---|
| Gate chain | F | yes | yes — real chain crossed in `tests/test_verification_group.py`, `test_round_preflight.py`; **permissive doubles** remain in `test_preview_smoke.py`, `test_browser_probe.py`, `test_visual_qa.py`, `test_behavior_acceptance_in_build.py`, `test_acceptance_coverage.py` (AGENTS.md rule 2) | yes | yes; ~14 gates warn-only | yes — bld_590d9bc2: visual QA found the 404 image, product review found the reversed RTL ranges, G10/G3/G5 failed it (main-session fact) | **6** **[corrected: T - `tests/test_verification_group.py` crosses the real chain composition but its sandbox is `FakeRemote` (`:41-58`, patched `:98`): `_run` returns canned output and skips `validate_command`, a permissive double at the sandbox seam that AGENTS.md rule 2 does not list. Level 6 unchanged (V is the main-session fact).]** |
| Independent product verifier (§39) | D/P — independence explicitly waived for the owner | n/a | — | — | — | — | **1** |

---

### 4. Checkpoint / resume (§32)

| Component | What it is | C | Evidence | Level |
|---|---|---|---|---|
| `build_checkpoint.py` (S4.2) | Last checkpoint in `build_jobs.evidence_json->'checkpoint'`; bytes in object storage (`spec-*.json`, `repo-e<epoch>-*.zip`, `state-<round>-*.json`), each sha256-checked on read (`:15-31`, `:492-570`) | yes — `worker_tasks.py:1732-1761` | Writer fenced on `status='running' AND recovery_attempts = epoch` (`:218-230`) | 3-4 (see below) |
| Engine resume | Stages `spec` / `round` / `finished` (`autonomous_core.py:66-72`); loop state v2 carries rounds, seen fingerprints, best version, discarded signatures, test-edit ledger, notes (`:527-547`) | yes | `:457-517`, `:555-560` | |
| Janitor | `maintenance.recover_lost_running` `:218-290`: heartbeat older than 15 min (`:48`) → resume if checkpoint usable, else fail `provider_liability_unknown` if provider exposure, else restart; `MAX_RECOVERY = 1` (`:49`) | yes (maintenance pass) | | **[verified]** `maintenance.py:48-49`, `:273-277`. |
| Budget carry | Earlier workers' metered cost + the in-flight call's authorized amount come off the budget in one ledger snapshot (`build_checkpoint.py:250-316`) | yes | `worker_tasks.py:1567-1569` | |
| Billing fence | `FencedBilling` (`build_checkpoint.py:572-584`) + `subscription_store.fence_build` `:102-114` — settle/release only in the claiming epoch; stale worker raises `StaleWorker` (`worker_tasks.py:2191-2199`) | yes | | |
| Verification history | Review rounds, quarantine, design-critic polish, visual rounds, behaviour history, consistency rounds restored (`build_checkpoint.py:319-330`) | yes | `worker_tasks.py:1749` | |
| Vision verdict replay | Image-match verdicts replayed for the same image bytes (`build_checkpoint.py:122-185`) | yes | `worker_tasks.py:1626-1627` | |
| `attempt_ledger.py` | Write-ahead row per provider call (`task_attempts`), outcome `unknown` before the request; source for spend and resume | yes (16 importers) | `build_checkpoint.py:233-271` | 5 (was 6: "ledger rows exist for every real build" was inferred, not shown) **[corrected: level 6 -> 5. The cost figure does not prove ledger rows: `ai_cost_usd` is `recorded_ai_cost(settlement_evidence)` = `cost_record.llm_usd` (`worker_tasks.py:1239-1256`, `:2111`), computed from the gateway's in-process spend ledger (`:722` `gateway_spend_ledger`, `:1141-1143` `ProviderUsageLedger`), not read from `task_attempts`. V unknown - needs a read-only production query of `task_attempts` for a real build.]** |
| `reservation_reconciler.py` | Releases reservations of terminal builds; unknown attempt older than 24 h charged at the authorized worst case (`:1-40`); run by the janitor | yes (`maintenance`) | | 5 |
| `idempotency.py` | `PostgresIdempotencyRepository.claim` (account, key, fingerprint) for API requests (`:22-30`) | yes — `investor_app`, `job_repository` (API side) | | 5; V unknown |
| Image submissions | `media_provider_submissions` journal (`providers/image_provider.py:247-269`); capability attempt key derived from build id + requirement + assignment (`capability_executor.py:113`, `:275-300`) | yes | | 5 |
| `build_state.py` | Transition table + forward-only phases (`:7-45`) | yes (`job_repository`) | | 5 |
| `worker_lease.py` | 23-line pure lease helper; only importer `recovery_simulation.py` | **no** | | 1 **[verified]** importers: `recovery_simulation.py:5`, `tests/test_v19_reliability.py:7`. |
| `outbox.py` | Outbox event + dedupe key; only importer `recovery_simulation.py` (`build_outbox_relay.py` not checked) | **no** (inferred) | | 1 **[verified]** importers: `recovery_simulation.py:4`, `tests/test_v19_reliability.py:6`; `build_outbox_relay.py:34` uses `PostgresBuildRepository.dispatch_pending_outbox`, not this module. |
| `part_ledger.py` | **Not a resume ledger**: per-part provenance of a finished repository (`:1-20`); importer `branding` | yes (provenance) | | n/a here |

**What is saved:** spec; verified repository per round; loop state; best version; executor histories; paid-call list; prompt/contract fingerprints. **What can resume:** routes L and G from any of the three stages with no repeated architect/generator call and the same budgets; route B only from `spec` (`build_checkpoint.py:113-119`). **Not saved:** work inside a round (a crash mid-repair or mid-verification repeats that round's model call and sandbox run); the content route's document; the code crew's brief is restored from the spec (`crew_stage.resume`), the content crew's is **not** (`site_content/__init__.py:560-567`). **[verified]** route B limit `build_checkpoint.py:113-119`.

| Risk after a worker restart | Assessment | Evidence |
|---|---|---|
| Double charge to the customer | Low: settlement fenced by epoch; one settle per build | `subscription_store.py:102-114` |
| Double provider spend | **Present by design**: the call in flight at the crash is paid and its answer lost; the round repeats. Owner accepted this ("cost aside", `build_checkpoint.py:3-4`). Exposure is subtracted from the budget | `build_checkpoint.py:250-262` |
| Duplicate assets | Low: same idempotency key → the stored attempt is reused (inferred from key derivation; not traced through every branch). `image_retry` path not checked | `capability_executor.py:275-300` |
| Double task run | Possible while the lost worker is merely slow (>15 min heartbeat gap): it keeps making paid calls until its next fenced write raises `StaleWorker`; nothing interrupts an in-flight call | `maintenance.py:228-229`, `worker_tasks.py:2191-2199` |
| Duplicate version | Not verified: a crash between `workspace.commit` (`worker_tasks.py:1862-1872`) and the terminal transition, then a resume from `finished`, would call commit again (inferred; no dedupe seen in the lines read) | |
| Second crash | Build fails `worker_lost` (`MAX_RECOVERY = 1`) | `maintenance.py:273-277` |

T: `tests/test_crash_resume.py`, `test_crash_resume_pg.py` (in `intake-budget-pg.yml:124`, not a required check), `test_resumed_build_reaper_pg.py`, `test_postdeploy_crash_resume*.py`. Dep: yes. E: yes (no flag; needs object storage + claim, `worker_tasks.py:1736-1744`). V: **no real evidence** — STATUS.md:928-930 says the production crash drill was "never run since S4.2 landed"; V unknown — needs a read-only production query for `evidence_json->'recovery'`. **Level 5** (cannot claim 6). **[verified]** `STATUS.md:928-930`.

---

### 5. Per-build evidence record

Assembled in `worker_tasks._run_live_build_job_with_components`: the dict at `worker_tasks.py:1889-1949`, additions `:2075-2103`, written by `jobs.transition(evidence_json=...)` `:2105-2112` (replaces the column, `job_repository.py:143`; `CarryEvidence` re-adds `recovery`/`checkpoint`, `build_checkpoint.py:591-614`). Encoder `evidence_json.py:25-50` (falls back to a marker instead of blocking a terminal state). `evidence_export.py` builds a redacted export (`:168-169` reads `repair_*`/`round_snapshots`).

| Key | Line (`worker_tasks.py`) | Holds |
|---|---|---|
| `gates` {verification, quality, security, rights} | 1890-1901 | kept version's failures (id, message, evidence), report as the loop saw it, quality dimensions, security, rights |
| `release_ready`, `founder_draft_version` | 1902-1903 | final flags |
| `build_contract` | 1904 | approved contract evidence |
| `capabilities` | 1905 | asset stage: images, `image_match`, `image_retry`, badges, icons |
| `infrastructure` | 1906 | infra stage |
| `repair_rounds`, `repair_stop_reason` | 1907-1908 | count, why the loop stopped |
| `repair_trace` | 1911 | per round: failing ids, first failure, files changed, discarded/refused notes (last 40) |
| `test_edits` | 1913-1914 | allowed/refused test edits, escalation |
| `failure_taxonomy`, `first_pass` | 1915 (`taxonomy_evidence` 649-657) | one row per failure per round; first-pass flag |
| `build_log_tail` | 1916 | last 4000 chars of the build log |
| `model_route_events` (+ rejected JSON) | 1917 | every routing event of the gateway |
| `provider_usage` | 1918 | tokens/cost per provider |
| `provider_spend_usd`, `external_model_calls`, `provider_spend_basis` | 1919-1920 | spend and call count |
| `model_budget_binding` | 1921 | budget, call limit, `stage_routing` plan incl. `independence_waived` (`:874-879`) |
| `design_review` | 1922 | enabled + reviews (score, findings) |
| `agentic_repair` | 1923-1924 | enabled + step trace (last 60) |
| `llm_cap_overage` | 1925 | |
| `asset_capabilities` | 1926 | REQUIRED/OPTIONAL per asset capability |
| `skills_applied`, `skills_not_executed`, `skills_effect` | 1930 (`_skills_evidence` 494-500) | skills a review round really executed, with status |
| `product_review` | 1931 | every review round with findings and `skill_execution` |
| `gate_waste` | 1934 | gates that judged the wrong artefact, and cost |
| `browser_check`, `behavior_acceptance`, `consistency_gate`, `preview_smoke`, `visual_qa` | 1936-1941 | last result / per-round history of each stage |
| `site_route` (incl. `crew`) | 1942 | route decision, reason, crew report |
| `request_cut` | 1943 | whether the request was truncated |
| `quality_report` | 1944 | release-policy report |
| `round_snapshots`, `kept_round` | 1945-1946 | per round: decision, progress, sha256, failing ids (`:219-229`); which round was kept |
| `offscreen_rewrites` | 1948 | platform rewrites of hiding rules |
| `billing`, `economics_quote`, `economics_settlement`, `cost_data_missing` | 2075-2078 | settlement |
| `skill_gates`, `g_apple`, `runtime_load`, `rtl_verify`, `app_states`, `click_flow`, `asset_plan`, `image_weight`, `generated_icons_dropped` | 2086-2103 | each gate's mode and result; image placement and weights |
| `checkpoint`, `recovery`, `resume_from` | `build_checkpoint.py:187-230`, `maintenance.py:171` | last checkpoint, recovery decision |
| `build_incident` | `build_incidents.py` (mode `record`, `write-env.sh:119`; hook `worker_tasks.py:2215`) | one structured incident per FAILED build |

Outside `evidence_json`: `task_attempts` (per call: model, task type, outcome, metered/authorized cost — `build_checkpoint.py:237-241`), `build_events`, `agent_runs`/`agent_tasks` (AGENTS.md law 3), screenshots in object storage (`install_visual_sink` `worker_tasks.py:380`).

| Generic field | Status | Where |
|---|---|---|
| Request / brief | **partial** | not in `evidence_json` (only `request_cut`, `build_contract`); the prompt lives in the build request / contract rows |
| Spec | **partial** | stored with the version (`spec_repo.save` `worker_tasks.py:1869-1870`) and in the checkpoint; **only when a version is committed** — a failed non-founder build keeps the spec only in checkpoint storage |
| Plan | partial | execution plan binding (`:2188-2189`), `asset_plan`, `site_route`; no single plan object |
| Team / agents | **partial** | `site_route.crew`, `agentic_repair.enabled`; the agent task graph is in `agent_tasks`, not in the evidence |
| Models per call | **recorded** | `model_route_events`, `provider_usage`, `task_attempts` |
| Tools used | **partial** | agentic trace has the action name per step (`agentic_repair.py:233`); sandbox/browser runs implied by stage keys; no tool list |
| Skills used | **recorded** | `skills_applied` / `skills_not_executed` / `skills_effect`, `skill_gates` |
| Cost | **recorded** | spend keys, settlement, `ai_cost_usd` column (`:2111`) |
| Time per stage | **not recorded** in the evidence (only timestamps in `build_events`/`task_attempts`; no per-stage duration key was found) **[verified]** no duration/elapsed key in `worker_tasks.py` (grep: only two `time.monotonic` clock parameters, `:885`, `:2726`). |
| Tests run and results | **partial** | failures + `build_log_tail` (4000 chars); `tests_executed` exists on the report (`autonomous_core.py:33-35`) but I found no evidence key carrying it **[corrected: `tests_executed` does reach the evidence, indirectly - `release_policy.py:151` reads `result.report.tests_executed` for the tests row of the quality report, stored under `quality_report` (`worker_tasks.py:1944`). There is still no key with the list of tests and their individual results.]** |
| Screenshots | **partial** | stored by the visual sink; `visual_qa` holds findings; exact reference format not checked |
| Failures | **recorded** | `gates.verification.failures`, `failure_taxonomy`, `repair_trace` |
| Repairs | **recorded** | `repair_trace`, `round_snapshots`, `agentic_repair`, `test_edits` — but **not the diff** of each attempt (only changed paths, ≤12) |
| Final verdict | **recorded** | `release_ready`, job status, `error_code` |
| Verifier identity | **not recorded** | no key; only `independence_waived` inside the stage plan **[corrected: partial, not absent. Each review round stores `reviewer` and `model` (`product_review.py:185`, merged into `product_review[]` at `:248`); `agent_tasks.verified_by_task` links a task to the task that verified it (`agent_os/runtime.py:244`). No key names an independent final verifier.]** |
| Artifacts / versions | **recorded** | `result_version_id`, `artifact_key` columns (`:2108`), `kept_round.sha256`, `image_weight` digests |

Level **6**: C yes, T yes (`tests/test_evidence_export.py` and many), Dep/E yes, V yes — bld_590d9bc2 carries 13 of these keys (main-session fact). **[verified]** the 13th key (`crew`) is nested under `site_route` (`worker_tasks.py:1942`), as the author says.

---

### 6. Benchmark / score engine (§18)

| Component | What it computes | Connected to builds? | Gating? | Level |
|---|---|---|---|---|
| `quality_gate.assess_repository` | 0-100 score, six static dimensions | **yes, every build** (`investor_app.py:943`, `worker_tasks.py:1765`) | yes (≥ 80) | 6 — but a static heuristic over the builder's own files, not a professional benchmark **[verified]** but the V evidence is `STATUS.md:844` (production build `bld_9f402362`, "quality 72/80"), not `bld_590d9bc2`: inside the loop the score is computed only after the chain passed (`quality_gate.py:171-173`), and `gates.quality` of that build is not among the main-session keys. |
| `design_review.DesignCritic` | vision score 0-100 + findings | per build, founder accounts only (`design_review.py:136-141`) | only `must_fix`, once | 5; V unknown — needs a production query (`evidence.design_review`) **[verified]** `design_review.py:136-141` (default `founder`). |
| `skill_effect.split_applied` | per-skill status (NOT_RUN … FINDING_CLEARED) from review rounds | yes (`worker_tasks.py:494-497`) | no | 5 |
| `failure_taxonomy.first_pass_yield` | first-pass rate | per-build `first_pass` recorded; the yield is computed in `owner_costs`/rehearsals | no | 5 |
| `benchmark_suite.py` | a **catalogue of prompts** (`CASES`) + offline runner | only `investor_app.py:779`, `:798` (lists cases) and scripts (`run_v28_offline_benchmark.py`, `run_live_benchmark.py`; neither named in `v24-ci.yml`) | no | 1 **[corrected: `CASES` is also read in CI - `scripts/run_international_gate.py:7`, `:35` (a count check, >= 200 cases) run by `v24-ci.yml:195`, and `international_readiness.py:6`. Still only a catalogue: no runner executes a case in CI. Level 1 stands. Missed by this table: `omni_prod/intake/benchmark.py` (requirement-extraction scorer for the intake interpreter, CLI, paid mode refused without `OMNI_INTAKE_BENCH_BUDGET_USD`; `tests/test_conversation_os.py:23`) - a tool, not a gate, level 3.]** |
| `human_evaluation.py` | 16-line dataclass; **no importer** | no | no | 0-1 **[verified]** no production importer; a test imports it (`tests/test_v24_international.py:174`). |
| `image_bakeoff.py` | manual model comparison (`image-bakeoff.yml`, dispatch) | no | no | 1 (tool) |
| `distinctness.py` | page-to-page similarity | only `scripts/distinctness_report.py` | no | 1-2 (measurement tool, tested) |
| `rehearsal.py` | full pipeline rehearsal (`golden-rehearsal.yml`, `conversation-rehearsal.yml`, dispatch) | separate runs, not per customer build | no | 3; `smoke/rehearsal-builds.jsonl` has 1 line (stopped 2026-10-19, AGENTS.md rule 4) |
| `nightly_selftest.py` | one real platform build a night, kinds rotate (`golden-rehearsal.yml:13-14`, `:59`) | its own builds | opens issues; does not gate | 4-5; V unknown (run history not queried) |

**No score is compared with a professional benchmark, and none of these gates on a benchmark.** #749 (blind design test harness) is in flight. **Mechanism level: 1** for a benchmark/score engine as the directive means it (the per-build quality score itself is level 6).

---

### 7. Owner control center UI (§16)

| Surface | Evidence | Exists at bd0b12bc? | UI? | Level |
|---|---|---|---|---|
| `GET /owner/costs` (HTML) + `/api/v28/owner/costs` | `investor_app.py:1894-1905`, `owner_costs.render_html`; founder-only guard `:1872` | `owner_costs.py` unchanged bd0b12bc→main (`git diff --stat` empty); `investor_app.py` differs by 89 lines, none adding/removing a route (only `_routed_gateway`) | server-rendered page; **not linked from `assets/app.js`** (0 matches) | 5; V unknown (Vercel) **[verified]** HTML route at `investor_app.py:1901`, JSON at `:1894`; 0 `@app` lines differ `bd0b12bc`->main; `owner/costs` has 0 hits in `app.js`. Only owner/admin routes in the file: `:1880`, `:1894`, `:1901`, `:1915`, `:4766`. |
| `GET /api/v28/owner/usage` | `investor_app.py:1880-1891` | yes | JSON only | 4-5 |
| `GET /api/v28/owner/alerts` | `investor_app.py:4766-4780` | yes | banner in `assets/app.js:1389` | 5 |
| `POST /api/v28/admin/subscription` | `:1915-1924`, header key `OMNI_BILLING_ADMIN_KEY` | yes | none | 4; E unknown (Vercel env) |
| `/r2-diagnostics` | `:4814`; Preview only (`:4801`) | yes | diagnostic page | 3 |
| `diagnostics_app.py` | 34 lines; no importer, no test file | — | — | 1, not connected |
| `economics_report.py` | CLI, run by `postdeploy-checks.yml` | — | none | 3 (report, no UI) |
| `system_map.py` | CLI, CI artifact (`v24-ci.yml:95`) | — | none | 3 |
| Build evidence panel for the customer/owner | `assets/app.js` `renderEvidence` (`:1228`) | `assets/app.js` differs by 26 lines | yes | 5 **[corrected: `renderEvidence` is at `assets/app.js:2772`, not `:1228`]** |

**No control center**: no page that lists builds across accounts, agents, queue, flags, gate modes, or lets the owner stop/retry/override. What exists is a cost report page, a usage JSON, an alert banner. **Mechanism level: 2** (pieces connected and deployed; the centre itself is not defined in code).

---

### 8. Learning engine (§20, §36)

| Component | What it does | Feeds a later build automatically? | Level |
|---|---|---|---|
| `project_memory.ProjectMemory` | in-memory list (`investor_app.py:220`), used by the offline demo route (`:843-844`) and `/api/projects/{id}/memory` (`:874`) | no | 1 **[corrected: it IS fed into a later build on one path - the legacy sync route reads the project's memory into the prompt (`investor_app.py:1021-1022`) and writes the result back (`:1036-1037`). That route is refused with 410 on the durable deployment (`:508-512`) and the store is in-process, so nothing reaches a v28 worker build. Level 1 stands.]** |
| `conversation.memory.snapshot` (`/api/v28/projects/{id}/memory`, `investor_app.py:3210-3219`) | read-only view of durable tables for one project | within the same project's conversation only; not cross-build learning | 4-5 (as memory view) |
| `training_data.py` | 24 lines; **no importer** | no | 0-1 **[verified]** no production importer (test only: `tests/test_v24_international.py:170`). |
| `product_analytics.py` | 38 lines; **no importer** | no | 0-1 **[verified]** no production importer (test only: `tests/test_v24_international.py:21`). |
| `failure_replay.py` | offline CLI classifying a stored evidence export; no importer | no (manual) | 1 |
| `failure_taxonomy` | per-build rows in evidence; `smoke/failure-taxonomy.jsonl` has 7 lines | no — read by `owner_costs` reports and by people | 5 as a record |
| `build_incidents.py` | one incident per FAILED build in `evidence_json.build_incident`; mode `record` on the worker (`write-env.sh:119`); `issue` mode opens a GitHub issue | **no** — "the fixing agent … is slice 2 and is not here" (`build_incidents.py:4-6`) | 5 (sending half) **[verified]** `write-env.sh:119`. |
| `skill_effect.py` | per-build status of each skill | no | 5 as a record |
| `nightly_selftest.py` | finds failures nightly | no — a person/agent then writes a PR | 4-5 |
| Calibration of gates | manual: CALIBRATING → CALIBRATED edited in code with three builds as evidence (`skill_units/gate.py:57-62`, `:80-83`) | manual | — |

**No build outcome changes a later build automatically.** Every "learning" visible in the code is a human/agent commit that cites a build id in a comment (e.g. `autonomous_core.py:513-515`). **Mechanism level: 0-1** (records exist; the loop is not built). **[verified]** for the v28 worker path: grep for lesson/learn/playbook/known_failures/prior_builds/feedback_loop (English and Hebrew) found only content words, no store that a build reads.

---

### 9. Delivery engine (§38)

All API code below is Vercel-side; route decorators are identical at bd0b12bc (diff touches no `@app` line). UI = `omni_prod/assets/app.js` (336 KB; 26 lines differ bd0b12bc→main).

| Capability | Endpoint | UI call | Test file | Verdict | Level |
|---|---|---|---|---|---|
| Live preview | `POST …/versions/{v}/previews` `investor_app.py:4032`, `GET …/previews/{id}` `:4089`, `…/access` `:4119`; `preview_runtime.py` (12 importers incl. `worker_tasks`) | `app.js:2290`, `:2302`, `:2366` | `test_preview_*.py` (12 files) | works end to end in code; needs a committed version — a failed non-founder build has none (`worker_tasks.py:1852-1860`) | 5; V unknown — needs a production query (`previews` rows) |
| Source code view | none found (no file-tree/viewer call in `app.js`) | — | — | **not built**; only the ZIP | 0 **[verified]** no file/tree/source route for a v28 version in `investor_app.py` and no viewer call in `app.js` (the hits for "קוד המקור"/"קבצים" are the ZIP label, `app.js:31`, `:956`). |
| Download | `GET …/export` `:2115-2123` | `app.js:2797`, labels `:31`, `:219` | `test_evidence_export.py` is a different export; route test not identified | endpoint + UI | 5; V unknown |
| Versions / history | `GET …/history` `:2072` | `app.js:2543` | — | endpoint + UI | 5 |
| Rollback / restore | `POST …/rollback` `:4725`; `…/restore` `:2101` | rollback `app.js:2589`; **restore has no UI call** | `rollback.py` is a 30-line dataclass for deployments, not this route | rollback: endpoint + UI | 4-5 **[verified]** `/rollback` `app.js:2589`; `/restore` has 0 hits in `app.js`. |
| Assets | inside the version ZIP ("images as files", `investor_app.py:866`); attachments `:4455-4493` | attachments in UI | — | no asset manager UI | 4 |
| Share link | `POST …/previews/{id}/sharing` `:4133` | `app.js:2381` | `test_preview_access.py` | endpoint + UI | 5; V unknown |
| (`share_preview.py`) | **not a share link**: writes og:title/og:description into the page (`share_preview.py:1-8`); on the build path (`worker_tasks`) | — | `test_share_preview_by_construction.py` | 5 |
| Publishing | `GET/POST …/site`, `/site/publish`, `/site/unpublish` `:3072-3106`; `site_publish/` (10 files) | **none** — `app.js` has no `/site` call; it shows "Publishing is not configured" unconditionally (`app.js:1226`, text `:32`, `:220`) | `test_site_publish*.py` (4 files) | **built, not connected to the UI, and flag-gated** (`OMNI_SITE_PUBLISH`, default off `site_publish/config.py:3-6`; value: unknown (Vercel env)) | 4 (was 3) **[corrected: level 3 -> 4. By the ladder the code is deployed (Vercel `bd0b12bc`; `site_publish/` identical to main), with tests in CI; it is not enabled (default off, `STATUS.md:1317`) and has no UI call. chain.md row 28 gives 4 for the same component. "No `/site` call in `app.js`" and the unconditional note (`app.js:1226`, `:2803`, `:4100`) verified.]** |
| `deployments.py` / `promote` | `POST …/promote` `:2159`; `deployments.py` imported by `acceptance_pipeline`, `production_adapters` | no UI call | 5 test files mention it | legacy/unverified | 2 |
| Backup / restore (platform) | `backup.py` CLI, `backup-restore.yml` nightly cron `17 2 * * *` | none (operator) | `test_backup_restore.py` | platform backup, **not a customer feature**; last-run status not queried (AGENTS.md rule 4 lists it as a critical path) | 4; V unknown |
| Continue editing | `POST …/versions/{v}/modifications` `:4245`, accept/reject `:4397`, `:4417`; `modification_engine.py` → `worker_tasks`; `modifier_engine.run_free_repair` | `app.js:2608` (6 calls) | `test_m4_modification_engine.py`, `test_modifier_engine.py`, `test_modification_*.py` | endpoint + UI + worker job | 5; V unknown — needs a production query (`modification_requests`) |
| Visual edit | `POST …/visual-edit/locate` `:4685`; `visual_edit.py`; `assets/visual-edit.js` | `app.js:3219` | `test_visual_edit.py`, `docs/evidence/visual_edit/` (not opened) | endpoint + UI | 5 |
| Screenshot fixes | `…/builds/{b}/shots` `:4583`, `:4622`; `shot_fix.py` | `app.js:3235` | — | endpoint + UI | 4-5 |

For bld_590d9bc2 (failed, owner): delivery = at most a founder draft version (`worker_tasks.py:1857-1859`); whether one was committed is not in the facts given. **Mechanism level: 5** for preview/download/versions/modify; **publishing 4 [corrected from 3]**; **source view 0**.

---

### Built but not connected (to the build engine or to the product)

| Item | Evidence |
|---|---|
| `agent_team.plan_team` — the only team planner | called only by demo/JSON routes `investor_app.py:825`, `:850` |
| `teams.py` | no importer |
| `repair_loop.decide_after_failure` + `error_taxonomy.classify_error` | reachable only via `orchestrator` ← `staging_simulation` / `acceptance_pipeline` |
| `gate_regression.py` | no importer; dispatch-only workflow |
| `attestation.py` | no importer; statement is unsigned (`:16`) |
| `verification_contract.py` | only `tools/deployment_verify.py` |
| `worker_lease.py`, `outbox.py` | only `recovery_simulation.py` |
| `human_evaluation.py`, `training_data.py`, `product_analytics.py`, `failure_replay.py` | no importer |
| `benchmark_suite.py` | case list served by an info route; runner only in scripts not in CI |
| `image_bakeoff.py`, `distinctness.py` | manual tools |
| `diagnostics_app.py`, `economics_report.py`, `system_map.py` | no owner UI consumes them |
| `project_memory.ProjectMemory` | in-memory, demo routes |
| `specialist_agents.MultiAgentReviewTeam` | legacy live-build route only (`investor_app.py:1030`) |
| Site publishing (`site_publish/`, three routes) | no UI call; UI states "not configured" |
| `POST …/restore`, `POST …/promote`, `/owner/costs` | no call from `app.js` |
| `build_incidents` fixing half | "slice 2 … is not here" (`build_incidents.py:4-6`) |
| `ExecutionReport.tests_executed` | computed, no evidence key found |

### Connected but switched off (or narrowed)

| Item | State | Evidence |
|---|---|---|
| Design crew on the code builder (#748) | owner account only | `write-env.sh:157`, `:160`; code default off |
| Content-route crew | owner account only | `site_content/__init__.py:134-141` |
| Per-stage model plan (incl. the only repair model escalation) | owner account only | `stage_routing.py:5-8`; `write-env.sh:151` |
| Agentic repair | founder accounts only (default `founder`); never on route B or G | `worker_tasks.py:757-778` **[verified]** `worker_tasks.py:757-778`. |
| Design critic | founder accounts only | `design_review.py:136-141` |
| Structured repair contract (`OMNI_REPAIR_STRUCTURED_V1`) | off by default | `autonomous_agents.py:252` |
| Visual QA | shadow unless `OMNI_VISUAL_QA_ENFORCE` names a finding kind (worker value unknown) | `visual_qa.py:1147`, `:1268-1288` **[corrected: wrong row - with the variable unset five rules are enforced (`visual_qa.py:1133-1140`); only contrast and labels are advisory. This is not "switched off".]** |
| 14 gates in `CALIBRATING` (HE, G11, BRAND, SHARE, A4, G8, GAME, APPLE, PRO, SITE_CLAIMS, SITE_PARITY, FLOW, APP_STATES, RTL) + G4 | warn only | `skill_units/gate.py:64-79`, `:84-85` |
| Product review | blocks ≤ 2 rounds, then advisory | `product_review.py:13-15`, `:247` |
| Plan-driven builds (`OMNI_PLAN_DRIVEN`) | off unless set (worker value unknown) | `worker_tasks.py:2190` **[verified]** no `infra/` file or `deploy-worker.yml` sets it. |
| Strict durable round evidence (`OMNI_STRICT_ROUND_EVIDENCE`) | opt-in | `worker_tasks.py:1602-1607` |
| Build incidents | `record` (no issue opened) | `write-env.sh:119` |
| Game builder | owner account only | `write-env.sh:123` **[verified]** `write-env.sh:123`. |
| Site publishing | `OMNI_SITE_PUBLISH` default off; Vercel value unknown | `site_publish/config.py:3-6` |
| Resume on route B beyond the spec | not resumable by design | `build_checkpoint.py:113-119` |

### Level summary

| # | Mechanism | Level |
|---|---|---|
| 1 | Team selection (dynamic per brief) | 2 (static trio 6; #748 crew 6 owner-only; dynamic selection 1) |
| 2 | Repair engine | 5 |
| 3a | Gate chain | 6 |
| 3b | Independent product verifier | 1 |
| 4 | Checkpoint / resume | 5 |
| 5 | Evidence record | 6 |
| 6 | Benchmark / score engine | 1 (per-build quality score 6) |
| 7 | Owner control center | 2 |
| 8 | Learning engine | 1 |
| 9 | Delivery engine | 5 (publishing 4 **[corrected from 3]**, source view 0) |

### Not checked, with the reason

- No test was run (forbidden); "T yes" means a test file exists. Which tests use permissive doubles was taken from AGENTS.md rule 2, not re-derived per file.
- The generated `tests/test_app.py` of bld_590d9bc2 and the build's `repair_trace`, `test_edits`, `round_snapshots`: not readable here (production DB/object storage forbidden). Points 2 and 5 of §2.2 are marked unknown/inferred accordingly.
- Worker `WORKER_ENV` / `WORKER_ENV_OVERRIDES` secrets and every Vercel env value: unreadable; flags not written by `write-env.sh`/`docker-compose.yml` are "unknown".
- Routes B and G repairers (`site_content/agents.py`, `game_kit/builder.GameRepairer`): only their install points and resume limits were read, not their repair logic.
- `round_preflight.py`, `repair_edits.py`, `consistency_gate.py`, `verification_group.py`, `part_ledger.py` (beyond the header), `modification_engine.py`, `modifier_engine.py`, `preview_runtime.py`, `preview_router.py`, `visual_edit.py`, `site_publish/*` internals, `build_outbox_relay.py`, `agent_os/audit.py`: used through their call sites and headers only.
- `docs/evidence/visual_edit/`, `docs/evidence/verification/`, `smoke/last-run.md`: not opened; no V claim rests on them.
- Run history of `backup-restore`, `golden-rehearsal` (nightly self-test), `postdeploy-checks`, `critical-path-freshness`: not queried (no workflow/API access in scope).
- Duplicate-version and duplicate-asset risks after a restart are reasoned from the lines cited, not proven by a trace of every branch (`image_retry`, `workspace.commit` on a `finished` resume).
- In-flight PRs #749-#756 were not read; rows they would change are marked.

---

## A3 - Verifier log for chain.md and mech.md (main 618c0b8c, 2026-12-14)

Covered: an adversarial re-derivation of 43 level >= 2 / flag claims and 22 "absent / not recorded / no" claims from `chain.md` and `mech.md`, read-only (grep, `sed -n`, `git diff --stat`); no test was run and no production query was made. The marks `[verified]` / `[corrected: ...]` were appended in place to the checked rows of both files; unchecked rows were not touched.

### Verifier log

| # | file | claim | what I checked | verdict |
|---|---|---|---|---|
| 1 | chain 1.0 | engine trio + chain order | `sed -n 879,944p;981,994p omni_prod/investor_app.py` | [verified] |
| 2 | chain 1.0 | `unified_engine`, `orchestrator`, `repair_loop`, `acceptance_pipeline` not on the build path | importer grep over `omni_prod scripts tools tests .github`; `investor_app.py:508-512` | [verified] |
| 3 | chain 1.1 / row 7 | crew on route L, owner only, worker default `owner` | `write-env.sh:157`, `:160`; `site_content/__init__.py:162-169`, `:438-444` | [verified] |
| 4 | chain 1.2 | library route flag: code off, worker on | `site_content/__init__.py:110-115`; `docker-compose.yml:78` (`OMNI_SITE_LIBRARY`) | [verified] |
| 5 | chain 1.3 | game builder reachable, owner only | `worker_tasks.py:2116-2152`, `:2178-2182`; `write-env.sh:123`; compose `:82-83` | [verified] |
| 6 | chain 1.4 | worker `OMNI_INTAKE_MODEL=1` (`write-env.sh:78-79`, asserted `deploy-worker.yml:108`) | `write-env.sh:78-79`, compose `:110`, `deploy-worker.yml:106-109` | [corrected: conditional on `OMNI_ENV=staging` and no operator value; compose default `0`; the assert is `:108-109`] |
| 7 | chain row 4 (L6) | T: real worker job with doubles Provider, Store | `tests/test_site_crew_code.py:128-153`, `:196-229` | [corrected: `SpecEngine.build` overrides the engine build, canned passed report; `quality_fn`/`security_fn` lambdas; no sandbox or chain crossed] |
| 8 | chain row 6 | `OMNI_PLAN_DRIVEN` set in no worker file | `grep -rn OMNI_PLAN_DRIVEN infra/ .github/workflows/deploy-worker.yml` = 0 hits; `worker_tasks.py:2189-2190` | [verified] |
| 9 | chain row 8 (L6) | stage routing owner; agentic repair default founder | `write-env.sh:151`; `worker_tasks.py:757-783` | [verified] |
| 10 | chain row 9 | no approval = 409, not skippable | `investor_app.py:3742-3763`, `:3276-3297` | [verified] |
| 11 | chain row 13 (L6) | image match worker default `all`; T drives the worker job | `docker-compose.yml:73`; `tests/test_generated_images_in_page.py:300-312` | [verified] (MagicMock workspace, fake gateway noted) |
| 12 | chain row 16 (L6) | remote sandbox; T crosses the real policy; G build cited | `investor_app.py:887-892`; `tests/test_sandbox_callers_real_policy.py:7,26,38,48`; `STATUS.md:844` | [verified] |
| 13 | chain row 17 | permissive double `LocalSandbox :67` | `tests/test_behavior_acceptance_in_build.py:60-72` | [verified] |
| 14 | chain row 19 (L6) | 5 visual rules enforced by default | `visual_qa.py:1125-1150`, `:1262-1288`; flag in no `infra/` file | [verified] |
| 15 | chain row 20 | static scan only, 3 patterns + manifest | `security_testing.py:1-45` | [verified] |
| 16 | chain row 21 (L6) | G3 block, G4/G8/RTL warn | `skill_units/gate.py:55-90`; `worker_tasks.py:1676-1700` | [verified] |
| 17 | chain row 22 (L6) | incidents `record` on the worker | `write-env.sh:119` | [verified] |
| 18 | chain row 23 | 6 rounds, 1 second chance, stop reasons | `investor_app.py:991-993`; `autonomous_core.py:566-577`, `:584`, `:712-719`, `:744-756`, `:770-773` | [verified] |
| 19 | chain row 24 (L6) | T crosses the real chain; review advisory after 2 rounds | `tests/test_verification_group.py:36-62`, `:97-99`; `product_review.py:244-260` | [corrected: sandbox is `FakeRemote` (`:41-58`, `:98`), `_run` skips `validate_command`; review stays enforced whenever another stage failed] |
| 20 | chain row 25 (L6) | release policy forced `enforce` on staging/production | `release_policy.py:321-327`; `worker_tasks.py:1764-1782` | [verified] |
| 21 | chain row 26 | permissive double `_LocalSandbox :45`; preview citation | `tests/test_preview_smoke.py:40-50`; `STATUS.md:4491` | [verified] |
| 22 | chain row 27 | "no test file named for export of builds found" | grep `export` in `tests/`; `investor_app.py:2115-2123` | [corrected: `tests/test_images_as_files.py:432-435` tests the real `export_zip`; the v28 `_v28.export` test not identified] |
| 23 | chain row 28 (L4) | publishing deployed, off, routes exist | `git diff --stat bd0b12bc origin/main` (3 files, not `site_publish/`); `investor_app.py:3072-3097`; `app.js:1226,2803,4100`; `STATUS.md:1317` | [verified] |
| 24 | chain row 29 | modification V stale | `STATUS.md:4380` | [verified] |
| 25 | chain finding 9 | seam summary | as #7 and #19 | [corrected: two more doubles at the seam] |
| 26 | mech 1 | engine trio L6 | `investor_app.py:988-993` | [verified] |
| 27 | mech 1 | `plan_team` not connected (absent) | `grep -rn "plan_team(" omni_prod` | [verified] |
| 28 | mech 1 | `teams.py` no importer, T unknown | importer grep | [corrected: T yes, `tests/test_v24_international.py:25`] |
| 29 | mech 1 | `MultiAgentReviewTeam` not on the v28 job (absent) | `investor_app.py:1020-1032`, `:508-512` | [verified] |
| 30 | mech 1 | registry importers "product_architect, registry_audit, truth_lock only" | `grep -lE "agents_registry|agent_catalog" omni_prod` | [corrected: five more importers; conclusion stands] |
| 31 | mech 1 | agent_os recorder level 3 | `worker_tasks.py:2176-2192`; `agent_os/recorder.py:588-606`; tests grep; infra grep | [corrected: level 5 by the ladder (enabled by default); V unknown] |
| 32 | mech 1 | #748 crew L6, "provider is the only double" | as #7 | [corrected: engine build, quality, security, jobs, platform, workspace are doubles too] |
| 33 | mech 1 | stage plan L6, owner only | `stage_routing.py:1-30`, `:66-80`, `:100-108`; `write-env.sh:151` | [verified] (lines are `:73-80`) |
| 34 | mech 1 | "no component reads a brief and composes a team" (absent) | `planning/architect.py:37,162-200`; `planning/router.py:1-40`; `conversation/supervisor.py:1053-1063`; `investor_app.py:3756-3757` | [corrected: the plan names an agent per task per contract; recorded, not executed] |
| 35 | mech 2 | repair engine L5; agentic default founder | as #9, #18 | [verified] |
| 36 | mech 2 | structured repair off by default | `autonomous_agents.py:250-253`, `:276-280` | [verified] |
| 37 | mech 3 | threshold failure stops later stages | `verification_group.py:116-120` | [verified] |
| 38 | mech 3 | Visual QA "shadow unless OMNI_VISUAL_QA_ENFORCE" (also in "switched off") | `visual_qa.py:1133-1140`, `:1268` | [corrected: 5 rules block when the variable is unset] |
| 39 | mech 3 | product review blocks <= 2 rounds | `product_review.py:212-224`, `:244-260` | [verified] |
| 40 | mech 3 | blocking / warn gate lists | `skill_units/gate.py:64-85` | [verified] |
| 41 | mech 3 | gate chain L6, T crosses the real chain | as #19 | [corrected: `FakeRemote` at the sandbox seam] |
| 42 | mech 3 | `attestation.py` no importer (absent) | importer grep | [verified] (test only) |
| 43 | mech 3 | independence waived for the owner | `stage_routing.py:25-26`, `:106-107` | [verified] |
| 44 | mech 4 | `attempt_ledger` L6, cost "comes from it, inferred" | `worker_tasks.py:1239-1256`, `:722`, `:1141-1143`, `:2111` | [corrected: level 5; cost comes from the gateway's in-process ledger; V unknown] |
| 45 | mech 4 | `worker_lease.py`, `outbox.py` not connected (absent) | importer grep; `build_outbox_relay.py:34` | [verified] |
| 46 | mech 4 | `MAX_RECOVERY = 1`; route B resumes from spec only; drill never run | `maintenance.py:46-50`, `:270-278`; `build_checkpoint.py:108-120`; `STATUS.md:928-930` | [verified] |
| 47 | mech 5 | evidence record L6 | `worker_tasks.py:1926-1949` | [verified] |
| 48 | mech 5 | `tests_executed`: no evidence key (absent) | `grep -rn tests_executed omni_prod`; `release_policy.py:146-160` | [corrected: reaches `quality_report` through the tests row] |
| 49 | mech 5 | verifier identity not recorded (absent) | grep `reviewer`, `verified_by`; `product_review.py:185`, `:248`; `agent_os/runtime.py:244` | [corrected: partial] |
| 50 | mech 5 | time per stage not recorded (absent) | grep duration/elapsed/monotonic in `worker_tasks.py` | [verified] |
| 51 | mech 6 | quality gate L6 | `quality_gate.py:158-178`; `worker_tasks.py:1765`; `STATUS.md:844` | [verified] (V rests on `bld_9f402362`, not `bld_590d9bc2`) |
| 52 | mech 6 | design critic founder only | `design_review.py:125-143` | [verified] |
| 53 | mech 6 | `benchmark_suite` not in CI (absent) | importer grep; `v24-ci.yml:195`; `scripts/run_international_gate.py:7,35`; `intake/benchmark.py:1-22` | [corrected: a count check runs in CI; `intake/benchmark.py` was missed; level 1 stands] |
| 54 | mech 6/8 | `human_evaluation`, `training_data`, `product_analytics` no importer (absent, 3 claims) | importer grep | [verified] (tests only) |
| 55 | mech 7 | owner routes; `/owner/costs` not linked; `renderEvidence :1228` | `investor_app.py:1872-1915`, `:4766`; route grep; `app.js` grep | [verified] routes; [corrected: `renderEvidence` is `app.js:2772`] |
| 56 | mech 8 | `ProjectMemory` feeds no later build (absent) | `investor_app.py:1020-1037`, `:508-512` | [corrected: it does on the legacy sync route, refused on the durable deployment] |
| 57 | mech 8 | no build outcome changes a later build (absent) | grep lesson/learn/playbook/known_failures/prior_builds, Hebrew לקח/למידה | [verified] for the v28 path |
| 58 | mech 9 | source view none; restore no UI; publish no UI call (absent, 3 claims) | `app.js` greps (`/site`, `/restore`, file tree, "קוד המקור"); route grep | [verified] |
| 59 | mech 9 | publishing level 3 | as #23 | [corrected: level 4, same as chain row 28] |
| 60 | mech 2.2 | no `A26` literal in `omni_prod/` (absent) | `grep -rn A26 omni_prod` (one hex colour) | [verified] |
| 61 | mech tables | game builder owner only; build incidents record; plan-driven unset | `write-env.sh:119`, `:123`; infra grep | [verified] |

### Totals

- Level >= 2 / flag claims checked: 43 (chain 22, mech 21).
- "Absent / not recorded / no" claims checked: 22 (chain 3, mech 19).
- Corrected: 19 marks (chain 5, mech 14). Level changes: 3 - agent_os recorder 3 -> 5, `attempt_ledger` 6 -> 5, publishing in mech 3 -> 4. No chain.md level changed.
- Line numbers: every cited line I opened said what was claimed, except `stage_routing.py:71-78` (is `:73-80`), `app.js:1228` (is `:2772`), `deploy-worker.yml:108` (is `:108-109`).

### Not checked, with the reason

- No test was run and no production row was read (audit rules); every V above rests on a main-session fact or a `STATUS.md` line.
- `WORKER_ENV` / `WORKER_ENV_OVERRIDES` secrets and Vercel env values: unreadable, so every "worker default" is the value of the files only.
- chain rows 1, 2, 3, 5, 10, 11, 12, 14, 15, 18 and mech rows not listed above: not re-derived (time); they carry no mark.
- `_v28.export`, the modification pipeline, the preview runner, `site_content/agents.py`, `game_kit/probe.py`: not opened.
- Whether `G3 a11y_heading_order` in `bld_590d9bc2` was a true finding: not decidable without the build's files.
- In-flight PRs #749-#756: not read.

---

## Closing summary (build_chain.md)

### Counts by level

- **29 steps (best route):** level 6 = 13 (steps 4, 7, 8, 10, 11, 12, 13, 16, 19, 21, 22, 24, 25); level 5 = 15 (1, 2, 3, 5, 6, 9, 14, 15, 17, 18, 20, 23, 26, 27, 29); level 4 = 1 (28 publishing). None at 7 or above. A step that ran in `bld_590d9bc2` and whose output was not accepted stays at 5 (14, 15, 17, 23).
- **Mechanisms (after correction):** gate chain 6; evidence record 6; repair engine 5; checkpoint/resume 5; delivery engine 5 (publishing 4, source-code view 0); team selection 2 (static trio 6, #748 crew 6 owner-only, dynamic selection 1); owner control center 2; independent product verifier 1; benchmark/score engine 1; learning engine 1.
- The level of a step is its best route, almost always L on the owner's account. Routes B and G have no passing production build cited in the repository (`STATUS.md:844` cites one failed game build, `bld_9f402362`).

### Can a step be skipped while the build is reported successful? (short)

Yes for: performance, load, RTL, click flow, G-APPLE design and nine more warn-only gates; the model product review after two enforced rounds, and on reviewer outage; advisory-owned failures on route B; the plan and its agent assignment (recorded, not executed); design crew, design critic, stage plan and agentic repair on any non-owner account; model review, design critic and click flow on games. Blocking today: sandbox build and tests, G1, G3, G5, G6, G10, five visual QA rules, the quality score floor, the security scan.

### Built but not connected

See the table "Built but not connected" in part B. In short: `agent_team.plan_team`, `teams.py`, `repair_loop.py` + `error_taxonomy.py`, `unified_engine.py`, `orchestrator.py`, `acceptance_pipeline.py`, `game_pipeline.py`, `gate_regression.py`, `attestation.py`, `worker_lease.py`, `outbox.py`, `human_evaluation.py`, `training_data.py`, `product_analytics.py`, `failure_replay.py`, `benchmark_suite.py` runner, site publishing UI, restore/promote/owner-costs UI calls, the fixing half of build incidents.

### Connected but switched off

See the table "Connected but switched off" in part B (with the verifier's correction: visual QA is not shadow by default, five rules block). In short: plan-driven builds, structured repair contract, strict round evidence, site publishing, 14 calibrating gates + G4 (warn only), and the owner-only features listed above.

### Not checked, with the reason

- Chain rows 1, 2, 3, 5, 10, 11, 12, 14, 15, 18 and the mechanism rows not listed in the verifier log carry no mark.
- The generated test and the `repair_trace` of `bld_590d9bc2` were not readable: the explanation of the six repeated rounds is derived from the code and the main-session facts, and the step "discards had different failure sets" is an inference.
- Route B and route G repairer internals; route G for step 29; `repository_assets.py` beyond the cited lines.
- Resume after a worker restart was never proven in production (`STATUS.md:928-930`); the duplicate-version risk on a `finished` resume is an inference.
- The directive's section-15 field list is not in the repository; the evidence record was mapped to generic fields instead.
- `WORKER_ENV` / Vercel env values; workflow run histories; no test was run; no production query.
- In-flight #749-#756 are not counted; #755 would change the repair rows and step 13, #750 step 19, #752 step 7 on route G.
