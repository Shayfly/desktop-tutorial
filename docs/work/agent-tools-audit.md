# Agent skills and tools audit (law 3 and law 4), 2026-12-12

Author: Claude Code (separate session `claude/agent-tools-skill-effect`). Base: `origin/main` c188539.
Order executed: owner 2026-12-12, "no generic results ... agents need skills and tools to produce everything at the highest level".
Method: code read (file:line, checked out at the base) and read-only SELECTs on `build_jobs`, `agent_runs`, `agent_tasks`
(Neon project aged-tree-68103298, database `neondb`; nothing written). Row ids are quoted so each number can be re-run.

## 1. Which skills and tools can a build agent really use?

The roles in code are architect, generator (developer), repair, evolution, reviewer (`skills_runtime.py:25-29`). There is no
"designer" role: design is the G-APPLE gate and the design critic below.

| Thing | Kind | Where | Runs on |
|---|---|---|---|
| 20 web skills (21 with `OMNI_SITE_AUTH_V2`) | prompt text injected per role by `guidance_for` | `skills_runtime.py:1075-1080` | every role that lists it |
| 7 of those 20 have executable checks (13 python probes) | static, on repository text | `skills_runtime.py:140-519`; run once per review by `static_findings` (`:1087`) from `product_review.py:240-242` | review stage only, not per role |
| 13 skills with no check: request_fidelity, ui_states, spec_precision, acceptance_plan, test_design, repair_method, api_design, data_model, error_resilience, performance_basics, landing_conversion, game_2d, code_structure | **prompt only** | `skills_runtime.py:535,573,713,739,756,793,813,830,849,886,926,948,970` | - |
| `VisualQAExecutor`: renders desktop 1440x900 and mobile 390x844; 15 rules incl. contrast (WCAG AA), `small_touch` (<24px), `tiny_text`, overflow, RTL mismatch, console errors | **real browser tool, checkable artifact (findings + screenshots)** | `visual_qa.py:48-52, 103, 139` | every build (`OMNI_VISUAL_QA` default 1, `investor_app.py:919`) |
| ...of which only 5 rules block (and so reach the repairer) | | `visual_qa.py:826` `DEFAULT_ENFORCED = no_mobile_viewport, h_overflow, offscreen_control, overlap, broken_image` | contrast, touch size, tiny text, clipped text, labels are **advisory** |
| `BrowserFlowExecutor` (submits every form twice, page errors, 5xx) | real browser | `browser_probe.py` | every build, repairable |
| `design_review.DesignCritic` (vision model on screenshots) | model judgement, not a measurement | `design_review.py:127-151` | owner account only by default |
| Click flow (FLOW) and RTL verify (RTL) gates | real browser | `worker_tasks.py:1669-1692`, `skill_units/gate.py:64-80` | **warn only** (CALIBRATING); findings do not reach repair |
| Preview smoke, behaviour acceptance | real run of the product | `investor_app.py:906-912` | repairable |
| `AgenticRepairAgent` (edits files with tools) | tools | `agentic_repair.py:95`; its check is `consistency_gate.scan` only (`:168-172`) | owner builds only (`worker_tasks.py:739-764`) |
| Lint, type check, HTML validity, performance budget, axe/Lighthouse | **not found** | grep over `omni_prod/` finds no build-path call | - |

Sandbox: `RemoteSandboxRepositoryExecutor._run` calls `validate_command` without `strict=True` (`remote_sandbox.py:51`), so the
executable allowlist of `sandbox_request_policy.py:77-78` is not enforced in the live path. Not judged here; flagged for a security review.

## 2. What do stored builds show? (read-only, `build_jobs.evidence_json`)

- 97 builds in 45 days; 63 carry `skills_applied`; 47 have review rounds; 14 carry per-skill `skill_execution` (the first on 2026-10-28).
- `skills_applied` always lists **20 of 20** skills. READY build `bld_f9bebb5294184e1a995566f67d5ee49c` (2026-12-08):
  `product_review[0].skill_execution` shows **13 skills `NO_STATIC_CHECKS`** and 7 `STATIC_CHECKS_COMPLETED`, all 7 with 0 findings.
  So 20 "applied", 7 ran, 0 changed anything in that round.
- Law 4 asks whether a skill ran **and changed the result**. For the same build the result was changed by other tools: the design critic
  (`design_review`, score 44, three `must_fix`) and visual QA, not by a skill probe.
- `agent_runs` 88 rows, `agent_tasks` 1320 rows exist. Nothing reads them to set a skill or agent status
  (readers: `investor_app.py:2689,3301`, `postdeploy_checks.py:307-312`, `conversation/memory.py:71`: counts only).
- Visual QA measured defects that shipped. Over the READY builds of the last 45 days with `visual_qa.viewports` (22 builds):
  `low_contrast` in 2 builds (56 findings, worst 1.17:1), `clipped_text` in 1, `small_touch` in 1. In `bld_f9be...` 12 of 67 text
  elements per viewport were flagged, down to 1.17:1, and the build was delivered because the rule is advisory.
  **Not verified:** whether 1.17:1 is real or a false positive of the checker (`bgOf`, `visual_qa.py:128-131`, treats an overlay on a
  photo as white). The screenshot object exists (`build-visual/bld_f9be.../desktop-2803dbacaac1.jpg`) but was not opened. This is why
  enforcing contrast was not done in this change: it needs a measured false-positive rate first.

## 3. Verdicts

1. **Broken (law 4):** `applied_skills()` reports all 20 unconditionally (`skills_runtime.py:1112`); `registry_audit.py:314`
   gives 14 of 20 CONNECTED with no run behind it; the effect of a skill is recorded nowhere.
2. **Prompt only, 13 of 20 skills.** They have no probe and no tool; their only effect is words in a prompt.
3. **Real tools exist and are good, but their findings do not reach repair** for contrast, touch size, tiny text, RTL, click flow.
4. **No tool at all** for lint/type/HTML validity/performance budget in the generated product.

## 4. What this change does (one PR) and what it does not

Done: `omni_prod/skill_effect.py` derives, from a build's own review rounds, `GUIDANCE_ONLY | NOT_RUN | CHECKS_RAN_CLEAN |
FINDING_CLEARED | FINDING_OPEN` per skill. Build evidence now has `skills_applied` (executed only), `skills_not_executed` (with why)
and `skills_effect`. Tests run the real `ProductReviewExecutor` over two rounds and use the production status shape of `bld_f9be...`
(7 of 20). Three negative controls (`tests/negative_controls/skill_effect_law4.json`) pass 3/3.

Not done, with reason:
- `registry_audit.py` CONNECTED is still derived from code, not from stored builds (it must stay deterministic in CI; deriving from
  the database needs a committed, hash-checked snapshot: proposal for the next PR).
- Enforcing contrast / touch size for the owner account (behind an owner-only flag): needs the false-positive measurement above.
- A real lint / HTML validity / performance-budget tool: not started.
- `FINDING_CLEARED` means "gone in a later round", not that the skill's text caused it (stated in the module docstring).
- "Better than a professional" is **not measured**; this audit measures only which checks ran.
