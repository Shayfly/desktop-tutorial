# E7 — scoped AI editing after build: planning only
Date: 2026-12-30. Owner scope: planning document, no code, no new engine, no schema/pricing/provider changes, no model calls or production. Base: 9313e88ad31dcd189c3743e3ce0a078395a937bc. This plan needs owner approval before execution.

## Current mechanism and gaps
The existing visual selection flows through visual_edit.py and the existing version-specific POST /api/v28/projects/{project_id}/versions/{version_id}/modifications (investor_app.py:4637–4724). CandidateModificationEngine (modification_engine.py:146–178,225–286) classifies the request, evolves spec and patch, checks the sandbox, repairs within the existing policy, and runs quality, security and rights gates. The separate accept operation promotes a candidate. Keep this path; no parallel editing engine.
E1 resolves exact components. E2 is the expected-current-version/owner guard draft #1073. E3 is the undo/redo server draft #1075. E4/E5 have protected full-page gate dependencies (#1076/#1077). No AI operation may bypass factual integrity, authorization, existing approval, or version conflicts.

Current quote and reservation are not equivalent:
- investor_app.py:4565: OMNI_MODIFICATION_CREDITS defaults to 30 (configuration, not verified production value).
- pricing.py:41–48: STANDARD authorize estimate $0.12.
- modification_admission.py:26–48 calls reserve for STANDARD without an explicit estimate for the usual customer plan. subscription_store.py:339–450 defaults to $0.25 for that reservation. Internal QA has its own approved maximum. These are not actual provider charges or a new customer price.
- investor_app.py:2224–2231 and v28_platform.py:94–97 allow a usage quote using caller-supplied class/credit/estimate, so that response alone is not a trusted authorization of a particular edit.
- investor_app.py:4675–4701 calls _rights_by_meaning before reservation; :5154–5172 says this explicitly and may use an interpreter when enabled. A future paid-edit approval must cover any paid rights/intake/classifier call BEFORE it is made, not only the worker. Do not activate a currently disabled route.
- Warehouse item 136 keeps customer pricing decisions deferred. This document does not set a price, raise/lower a cap, change credits or authorize spend.

## Scope UX
One editor with two paths: typed deterministic edits (E4/E5 when verified, no model) and explicit AI edits. User selects a component, section or page, writes what to change, sees the exact target and what must remain intact. If selection ambiguous, ask one question or refuse. Do not silently expand scope from component to whole page. Show a larger-scope alternative only as a separate proposal, no auto-enqueue.

**Before any paid call:** show an inline card next to the selected target in the current edit panel, also visible in the conversation: requested edit, target, unchanged scope, existing credit charge if applicable, estimated provider cost range and uncertainty, and an explicit confirmation button. Example (illustrative, not current UI): "שינוי כותרת בלבד · הערכת עלות ספקים 0.10–0.13$ · חיוב לפי המסלול הקיים: 30 קרדיטים (אם חל) · אישור והמשך / ביטול". Show actual configured credit terms, not a fixed hardcoded label. Show quote expiry and state; if unknown price, say unknown, not zero. Distinguish customer charge/credits from internal cost. No extra price or hidden markup in this plan.
After confirmation, show classification/patch, verifying, candidate preview, and before/after diff. Approve or reject separately using existing modification acceptance; a new candidate is not published automatically. Actual metered cost, credits consumed/refunded and duration go to existing settlement/evidence; display only verified amounts. If a paid scope/quote changes materially, show an updated estimate and obtain approval before expanding it, within existing authorized policy.

## Illustrative cost model (not measured)
Use prices from the repository's source-backed intelligence/prices.py:124–129 (Sonnet 5.5/5.6 $2 input and $10 output per million; Opus 5.5/5.6 $4 and $20). stage_routing.py:103–113 documents actual configured stage plan, but this table is not a proposed routing change or prediction that a specific modification uses those models. Token volumes below are explicit hypothetical aggregates. No paid runs or production measurements.

Formula: sum(input_tokens * input_rate + output_tokens * output_rate)/1,000,000. Token counts include classifier/rights, scoped patch and review examples; more calls or repairs may cost more.
| Scope | Classification + rights Sonnet in/out | Patch model in/out | Review Opus in/out | Base LLM cost | Illustrative +25% contingency |
|---|---:|---|---:|---:|---:|
| Component | 4k/1k | Sonnet 8k/1.5k | 8k/1k | $0.101 | $0.12625 |
| Section | 4k/0.8k | Opus 20k/5k | 20k/2k | $0.316 | $0.395 |
| Page | 6k/1k | Opus 50k/12k | 50k/4k | $0.742 | $0.9275 |

Arithmetic checked offline. These are examples, not customer prices, hard caps, guaranteed ranges, or estimates of total platform spend. Browser/sandbox, storage, image generation and other media are excluded; quote them using existing supported data if requested, otherwise identify unknown separately. The 25% example does not fund a whole additional repair in every case; it is not an authorized reserve or new budget policy. Real quote must derive server-side from actual context size, eligible routes, known prices and existing reserve rules; include unknown/fallback/repair cost and explicitly disclose when not bounded by the estimate.

## Future server contract (not implemented)
- Resolve authenticated account/project and exact current version before generating a quote; resolve E1 selection on the stored source. Scope identity binds target, expected version, request fingerprint, quote/version of pricing, estimate, credit rules and allowed provider class. Reuse existing quote/approval/reservation structures; if a signed quote receipt is needed, use existing server signing key with a distinct domain, no new database schema without owner approval. Do not trust amounts/targets received back from the client.
- The pre-confirmation step is deterministic and calls no model. If a model is needed to clarify scope, disclose/approve its estimate first. Keep paid rights interpretation behind approved reservation, preserving existing rights-question gate.
- Confirm once; validate ownership, unchanged version, scope fingerprint, expiry and quote integrity; reserve via existing transactional admission before any paid stage. Use one idempotent modification identifier for replay of the same approval. If plan is not authorized, refuse without enqueueing. Do not bypass existing plan/owner funding rules.
- Use existing candidate modification pipeline. Restrict writes to approved target/path(s); compare candidate against source, update canonical fact/spec/asset metadata through the existing guard, run actual browser, quality, security and rights checks. Reject failed or out-of-scope patch; no silent full rebuild.
- Candidate before/after preview and existing explicit accept; expected-version CAS on promotion. A different version requires new quote/approval. Reuse E2/E3 history for undo/redo.
- Preserve customer privacy, data and export independence. Display failure truth, actual provider usage when known, and credit settlement/release according to existing policy.

## Acceptance and negative control plan (no code or runtime tests in E7)
1. Paid call spy: quote/cancel/expired/tampered/unapproved request calls zero providers; mutate approval/reservation order and prove failure, including rights interpreter.
2. Ownership and version: another account/project/old version cannot quote-confirm-promote; mutate authorization and CAS guards.
3. Quote consistency: one server quote matches reservation amount/credit decision; mutate client amount/class, prompt or scope after quote and refuse. Unknown price never displayed as zero; no new pricing.
4. Idempotency: double confirmation and retry create one reservation/one outbox job; mutate idempotency binding to prove failure.
5. Component/section/page: a targeted operation cannot edit another component or facts without explicit scope; prove browser before/after and source diff, mutation broadens patch and fails. Reuse full-page claim checker; no false PASS.
6. Failed candidate: no promotion, actual cost truth and credit settlement follow existing policy; stale accept rejected. Mutation bypasses verification and fails.
7. Real human test: a nontechnical customer finds the estimate and understands credits vs provider cost before clicking. Test Hebrew RTL and mobile; no automatic pass from screenshot alone.

## Protected coordination
Future implementation requires owner-approved coordination with Claude on assets/visual-edit.js and assets/app.js (quote/confirm UI), conversation/ if rights/intake ordering needs it, site_content/ fact evidence when editing facts, and the existing admission/approval path. No action now. E7 is a planning-only PR; no code, no tests/negative controls executed as product tests, no deletion. Full implementation and acceptance remain open.
