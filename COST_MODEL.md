# 148AI Cost Model — M4.95 Truth Contract

M4.95 treats cost as release-critical evidence, not a cosmetic estimate.

## Profit Protection v1 — safety stage (2026-10-14)

Customer-funded durable build admission now enforces a conservative variable-cost
margin floor of at least 60%. `OMNI_MIN_BUILD_VARIABLE_MARGIN` may tighten the
floor but cannot lower it. Internal QA remains separately budgeted. This is an
authorization guard, **not verified realized gross margin**: the legacy revenue
basis still allocates the configured monthly plan price over included credits.
Net recognized revenue, annual discounts, payment fees, infrastructure/support
allocations and invoice reconciliation remain required before a gross-margin
claim. No flat $3 project price was added, and no provider price was changed.

A failed/recovered build with a prior UNKNOWN call now retains conservative
coverage instead of releasing its reservation. A plan entitlement change no
longer resets credit usage or provider spend. Paid Checkout evidence is required
to grant a paid entitlement; lifecycle metadata is not payment evidence.

The subsequent wallet stage must replace calendar-cycle counters and fixed
build credits with period-aware funding lots and versioned quotes. Until then,
there is no claim of complete credit economy, accurate completion-credit
estimates, or checkpoint resume. See
`docs/evidence/profit-protection-v1-safety-2026-10-14.md` for the staged audit.

## Required fields

Every paid provider action has a versioned price source and records `estimated_cost_usd`, `maximum_cost_usd`, a durable reservation ceiling, and `actual_cost_usd` when the provider exposes measured billing/usage. `pricing_version` and effective dates make historical builds auditable.

**UNKNOWN is never zero.** A provider price with status `UNKNOWN_NOT_APPROVED` cannot be used for an approved paid execution. `CUSTOMER_PAYS_DIRECTLY` is tracked separately and must never be interpreted as a free platform service.

**An estimate is never actual.** `actual_cost_usd=NULL` remains unknown; the ledger must not replace it with `estimated_cost_usd` or the reserved maximum. Contribution analysis may use a conservative cost basis, but it must label that basis `CONSERVATIVE`, not `ACTUAL`.

**Computed is not actual** (Michael 2026-11-13). A provider that reports no per-request cost (Replicate) leaves `actual_cost_usd=NULL`. For a model billed **per output only** (declared `OMNI_IMAGE_PROVIDER_BILLING_UNIT=output`; FLUX 1.1 [pro], $0.04 per image since the owner's decision of 2026-11-30), the usage row also carries `cost_basis=computed_from_usage`. Its `computed_cost_usd` is the outputs the provider reported multiplied by the versioned per-output price. Each row keeps its `pricing_version` and `price_source`, so a later price change never rewrites history. Computed is a third basis, next to ACTUAL and CONSERVATIVE, and is never written into `actual_cost_usd`. A model billed by time or tokens gets no computed cost.

**Settlement basis** (Michael 2026-11-14 b1). A build is settled against the plan at, in order: the provider's actual; else `COMPUTED_FROM_USAGE` = the model spend (metered when every call reported usage, otherwise the gateway's spend ledger, where a call without reported usage stays at its authorized worst case) plus each capability event's actual, else its catalog estimate, else its maximum, plus the infrastructure maximum; else, only when a component has no number at all, the reservation (`CONSERVATIVE_RESERVATION`), logged as `SETTLEMENT_WITHOUT_MEASUREMENT` with the missing component in the evidence. `actual_provider_cost_usd` stays NULL for the computed basis. Before this, an image without a reported price settled the whole ~$2 reservation; four builds of 2026-11 were over-charged $3.66 against the plan and were corrected on 2026-11-14 (backup branch `backup-before-settle-fix-2026-11-14`).

**Monthly reconciliation** of computed against the provider's billing page: the procedure has a named owner and date, recorded in the repository issue. A gap above 10% means the price catalog is wrong. That gap is an item to fix, not a note.

## Authorization lifecycle

`local versioned price catalog -> conservative maximum quote -> durable reserve -> optional live quote validation -> provider execution -> measured usage -> actual settlement/release`

A paid external provider is not called before a durable authorization ceiling exists. A live quote that exceeds the reserved maximum blocks execution or requires an explicit reservation expansion.

## Cost dimensions still required before public production

Provider/model tokens or credits, image/3D/video/audio units, retries and paid failures, sandbox CPU/GPU, build time, object storage, egress, database/queue/monitoring, payment fees, non-recoverable tax, refunds/chargebacks where applicable, and support allocation. M4.95 establishes the accounting contracts; production telemetry and commercial provider price catalogs remain `NOT_CONFIGURED` until live credentials/contracts and measured usage exist.

## The owner's word of 2026-11-26 (newer than the rules above, which it overrides where they differ)

- A missing price no longer stops an execution or a build, for any account. A model or capability without a price runs;
  its usage (tokens, units) is recorded and its cost is UNKNOWN -- never zero, never the reservation -- and every build's
  evidence names it in `cost_data_missing`. An unpriced capability event keeps the storage's 0 placeholders with
  `pricing_version` starting `unpriced:`; every reader skips them as a cost.
- Settlement: a component whose price is missing is left out of COMPUTED_FROM_USAGE and named; CONSERVATIVE_RESERVATION
  remains only for liability that cannot be bounded (an earlier worker's call without exposure).
- The founder account builds without money limits (safety bounds $25 and 400 calls per build); see pricing.py.
- Money review of 2026-11-26 (B1): a model call whose price is missing is charged its authorized stand-in worst case
  (the highest price of the schedule x its token bound), capped at the reservation, in settlement, the plan meter and
  the reconciler; the cost itself stays UNKNOWN (`cost_record.llm_known_usd`, `stand_in_usd`), and the report labels
  the stand-in as such. A configured fallback route keeps its flat per-call authorization as before.
- Migration 048 (the owner, 2026-11-26): an unknown cost is stored as NULL -- `build_jobs.ai_cost` of a build with an
  unpriced call, `build_jobs.build_seconds` of a build that never started, `provider_usage_events.estimated_cost_usd` of
  an unpriced image. Readers never add NULL as 0.
