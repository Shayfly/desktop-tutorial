# Technical handoff — Claude Code → Codex/ChatGPT (2026-12-01)

Product/vision handoff: `docs/HANDOFF_2026-12-01_HE.md` (same branch). This file answers the 10 technical questions.

## 1. Unsaved code
All local work is pushed. Every worktree that had uncommitted or unpushed changes was snapshotted (WIP commit, **unreviewed**) to `handoff/<original-branch>` on origin, no merge:
handoff/claude/practical-hopper-oi3qj2-{wh125,game-profile,visual-s0,a7-port,social-login,wh100,sidebar,golden-producer,wh124,wh70,pwa,catalog,drop-legacy-site,wh156,inbox007}, handoff/nc608-local, handoff/claude/brand-logo (merged via #628), handoff/claude/contrast-fix (merged #630), handoff/fix/no-token-limit-continuation (PR #609).
Treat these as raw material: most predate main 86027613 and will conflict.

## 2. turn-on-upgrades
Branch `claude/turn-on-upgrades`, head `6131088e1ad5be097196dcf06c6d1dbd0eb00cc6`, base main 86027613, **no PR**.
Done (local evidence: turn_on_upgrades.json 25/25 NCs; non-browser suite = same 5 load-only failures as main):
- `OMNI_SITE_PAGES` multi-page only when the request asks for catalog/several pages (`site_plan.kind_for_request`, `multi_page_words` in site_plans.json).
- write-env.sh defaults: OMNI_SITE_PAGES=on, OMNI_REVIEW_FULL_PAGE=on, OMNI_APPLE_COMPLETION=on, OMNI_PROMPT_CACHE=on, OMNI_STAGE_ROUTING=owner.
- merged claude/agents-upgrade (prompt cache, c0e90f7) and claude/model-routing-measure (fa08c7b); Opus/Fable as `"stage_only": true` catalog rows, reachable only by the owner's stage plan.
- logo card on; sketch spend logged (`omni_prod/brand_logo/spend_log.py`, log line `logo_sketch_spend` + brief record), no table.
- credit alert `omni_prod/credit_alert.py`: CREDIT_EXHAUSTED → `credit_alert` log + `CREDIT_ALERT` in model_route_events; `GET /api/v28/owner/alerts` (founder only) + banner; early warning vs `OMNI_ANTHROPIC_BALANCE_USD`.
Not done: browser half of the suite (stopped at ~26%), node `*_browser.cjs` tests (app.js/index.html changed), NC spec site_structure.json, PR, CI, live build proving cached_tokens>0 / stage routing, GitHub-issue alert (needs token), Opus/Fable max output still capped 16384 (unverified).
Env still needed after merge (Vercel): REPLICATE_API_TOKEN in Production (logo sketches), OMNI_ANTHROPIC_BALANCE_USD + OMNI_ANTHROPIC_BALANCE_AS_OF (+ optional _WARN_USD). Worker: none, unless WORKER_ENV sets its own OMNI_MODEL_CATALOG_JSON (then the stage_only rows must be added there — not readable from here).

## 3. Warehouse
`WAREHOUSE.md` (repo root, main). Owner-managed list of open/parked items and items removed with reasons; issues carrying label `warehouse`. Owner orders: highest-numbered file in `inbox/` (currently inbox/007). Roadmap: `docs/ROADMAP_LEVELS_HE.md`. Task log: `TASKS.md`, `STATUS.md`.

## 4. The 30-build data
Source: Neon project `aged-tree-68103298` (148ai-db-v2, production), read-only SQL, window 2026-11-17..2026-12-01. Tables: build_jobs (status, timing, evidence_json), task_attempts (model, tokens, cost per call), provider_usage_events, model_route_events, agent_runs/agent_tasks.
Reported figures (agent audit, branch claude/agents-upgrade STATUS.md 2026-12-01 entry): 30 builds — 8 READY, 21 failed, 1 cancelled; 1/30 passed round 0; duration with repairs 258–822 s; recorded model cost ≈ $15.4; largest line 182 repair calls to claude-sonnet-5-5 ≈ $7.09 (avg 17,919 input tokens, 0 cached); 57 CREDIT_EXHAUSTED skips of claude-sonnet-5-5, 8 of gpt-6.1-sol; 173 remote_verification_failed in 7 builds (bld_c64120ec cost $1.28); 4/30 image_mismatch; new route ran twice (bld_a02d9a6e READY 145 s $0.11). The individual build-id list and exact SQL were not saved to the repo — re-derive with e.g.
`select id,status,created_at,updated_at from build_jobs where created_at>now()-interval '14 days' order by created_at;`
`select build_id,model,count(*),sum(cost_usd) from task_attempts where created_at>now()-interval '14 days' group by 1,2;`
(check column names with describe first).

## 5. Infrastructure (no secrets)
- GitHub: Shayfly/desktop-tutorial (private). Actions budget $30/month, stop at cap. Required checks on main: `test`, `validate`.
- Vercel: team `team_Pn9PlO0ZnjFR8xipXt6h2C0t`, project `148aiv28` (`prj_I1ur58ZVxYXQpu1c6W6p5rVZ3q0G`), production https://148aiv28.vercel.app; deploys main on `[release]` at the END of the PR title.
- Neon: `aged-tree-68103298` (148ai-db-v2, production), `twilight-dawn-12756391` (148ai-generated-apps), `quiet-hat-61884615` (148ai-db, old).
- Build worker: Oracle Cloud, Israel Central (Jerusalem), instance `148ai-worker-01`, public IP 151.145.89.132, VM.Standard.A1.Flex 2 OCPU/12 GB; deployed by `.github/workflows/deploy-worker.yml`; env written by `infra/worker-host/write-env.sh` from GitHub secrets (WORKER_ENV, WORKER_ENV_OVERRIDES, ANTHROPIC_API_KEY, UNSPLASH_ACCESS_KEY, …).
- Anthropic API: Console org with $12.40 credit (current key); owner's Ultra org has $200/month API credit — owner will swap ANTHROPIC_API_KEY later.
- Self-hosted CI (`scripts/ci_runner.py`, branch claude/ci-self-hosted-bridge, CI_RUNS_ON) — never activated (second Oracle VM failed to create).
- Access you need: GitHub repo write; Vercel + Neon via the owner's MCP connectors; Oracle console only via the owner.

## 6. Flags in production (main 86027613)
On: OMNI_OUTPUT_GAME=owner (worker + Vercel), OMNI_BUILD_INCIDENTS=record, OMNI_IMAGE_RETRY default on (image_retry), Flux 1.1 Pro tier, Unsplash picker, platform icons, open-resources motion/placements, contrast fix, founder cap exemptions (OMNI_FOUNDER_CAP_EXEMPT=1, founder_no_build_limit).
Off: OMNI_SITE_PAGES, OMNI_REVIEW_FULL_PAGE, OMNI_APPLE_COMPLETION, OMNI_PROMPT_CACHE, stage routing (Opus/Fable), logo card (routes 503 logo_ledger_not_wired), credit alert — all switched on by the unmerged turn-on-upgrades branch.
Verify live values in Vercel env and on the worker `.env` before relying on this list.

## 7. Tests before a push (CLAUDE.md §2 rule 8)
- Code change: `python -m pytest -q -p no:cacheprovider tests -k "not browser" -n 3` on main and on the branch, diff the FAILED lists (no failure on branch that passes on main); then the browser part alone (one browser run per machine). Known load-only failures on main: test_failed_build_releases_credits, test_approval_lifetime, test_m5_project_lifecycle, test_m3_preview_logic, test_qstash_scheduler, test_m4_acceptance W (570 s deadline).
- Always: `python scripts/deletions_declared.py origin/main` and `python scripts/weakening_declared.py origin/main` **on the committed tree**; `python -m omni_prod.system_map --check`; `python scripts/ci_test_coverage.py`; `python -m pytest tests/test_negative_controls_apply.py`; NC specs touched: `python scripts/run_negative_controls.py <spec>` (browser ones with NC_ENV=browser NC_COSTS=scripts/nc_browser_costs.json).
- Declarations: `scripts/declare.py origin/main deletion --path … --reviewer shai --signature-note "<standing approval note + why it upgrades>"`.
- Docs-only push: only the two declaration guards.

## 8. Technical debt / not connected
- Intake classification is keyword-based (families.py); #629 is a patch. Proposed: LLM structured understanding + per-type questions + 300–500-request corpus (awaiting owner approval).
- W acceptance test near its 570 s deadline; pipeline_identity got a per-text cache (#628) — suite growth will hit it again.
- Negative-control specs must be updated whenever new tests are caught by old mutations (section_library, nc_shards, design_minimum, game_request happened today).
- Map: no geocoding → map never in real builds. LinkedIn: no official glyph. English badge binding ("Vegan icon for mint") unresolved.
- Logo vector fallback (recraft-v3-svg) unverified; Hebrew name has no kerning/niqqud.
- Multi-page inner pages get PRO-gate findings (warn only); modals, gallery on content route, catalog pages (#586 conflicts) not done.
- Games: no real audio/sprites; game art cost not counted in build budget.
- Logo/Unsplash UI live checks never done against real providers; Unsplash search translation spend not metered by gateway (unverified).
- Nightly self-test (#594) spends up to $12/day.
- 18 old PRs (#569–#611) red or conflicting with main.
- Disk on the dev container fills quickly (worktrees); clean pushed worktrees.

## 9. If I had 100 more hours (priority order)
1. Merge turn-on-upgrades (finish browser part, PR, CI) and run one live build per flag; prove cache/stage routing in build evidence.
2. Intake "understanding" rewrite + evaluation corpus, gate every release on it.
3. Raise first-round pass rate (1/30): deterministic pre-fixes, structured JSON for non-Anthropic routes, parallel reviewers, fail-fast on provider credit.
4. Sites 7: per-vertical skeletons, modals, catalog pages, real gallery images, Lighthouse/axe gate, full-page critic with Opus/Fable.
5. Games 6: game-specific intake, Kenney/Freesound audio + sprite animation, quality probe beyond game_probe.
6. Video/music via Vertex (Veo, Lyria) on the existing media layer (#603), with spend caps.
7. Apps: move to the section library; edit-existing-project capability.
8. SaaS foundations (auth, per-product DB, payments) — after owner unfreezes pricing.
9. Cost/ops: Batch API for nightly + reviews, credit dashboards, self-hosted CI.
10. Clean up the 18 stale PRs and three parallel registries (AGENTS.md law 9).

## 10. Responsibility transfer
After this commit I make no further changes. The only agent that was writing (turn-on-upgrades) has pushed 6131088e and stopped. No other Claude agent is writing to any branch you receive. Open subscriptions on PRs: none.
