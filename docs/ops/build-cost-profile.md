# Build cost profile: where one build spends tokens, money and time

Owner directive V10 (2026-12-19/20): measure tokens, time and cost per build, and no weakening of gates to raise success. This is **read and measure only**: no pricing, money, schema, provider or payment change, no migration, no new table or column. It reads rows a build already wrote.

```
python scripts/build_cost_profile.py --print-sql                      # the three SELECTs, connects to nothing
python scripts/build_cost_profile.py --input build.json [--json]       # one build's rows from a file, no database
OMNI_DATABASE_URL=... python scripts/build_cost_profile.py --build-id <id> --owner-approved "<his words, date>" [--json]
```

The database mode refuses without `--owner-approved` and without `OMNI_DATABASE_URL`, opens a read-only connection with a 30 s statement timeout, and is not run by CI or by any agent on its own. Pure maths: `omni_prod/build_cost_profile.py`. Stages are `owner_costs.stage_of`, the one mapping.

## What a build already records (read from the code, 2026-12-20)

| Fact | Where it is written | Key |
|---|---|---|
| every model call | `omni_prod/attempt_ledger.py` (`AttemptRecord`, `persist_attempts`) via `routed_gateway.py` | `task_attempts`: `task_type` (stage), `attempt_seq`, `model`, `selection_reason`, `input_tokens`, `output_tokens`, `cached_tokens`, `latency_ms`, `metered_cost_usd`, `provider_reported_cost_usd`, `authorized_cost_usd`, `outcome` |
| every verification run | `attempt_ledger.py` (the verification executor) | `task_attempts` rows with `kind='verification'`, `latency_ms`, `verification_class` |
| a continuation of a cut answer | `routed_gateway._ContinuationLedger.begin` | its own `task_attempts` row, `selection_reason` contains `continuation #n` |
| the effort sent | `routed_gateway._effort_note` | inside `selection_reason` (`; effort=…`), no column |
| a vision call | `routed_gateway.py` (`; vision call (n image(s))`) | inside `selection_reason` |
| a model with no price | `attempt_ledger.price_unknown` | `selection_reason` mark; cost NULL (migration 048) |
| every image call | `capability_repository.py` | `provider_usage_events`: `actual_cost_usd`, `estimated_cost_usd`, `pricing_version` (`unpriced:` mark), `usage_json.computed_cost_usd` |
| repair rounds and why the loop stopped | `worker_tasks.py` (~1984) | `build_jobs.repair_rounds`, `evidence_json.repair_rounds`, `evidence_json.repair_stop_reason` |
| the build's own cost record | `worker_tasks.py` (~1203) | `evidence_json.economics_settlement.cost_record` (`llm_known_usd`, `stand_in_usd`, `complete`; the same path `owner_costs` reads) |
| whole-build time | `build_jobs` | `started_at`, `finished_at`, `build_seconds` (NULL for a build that never started) |

The database mode selects **named columns and three `evidence_json` keys only** (`repair_rounds`, `repair_stop_reason`, `economics_settlement.cost_record`). It never reads a prompt, a generated file, `model_route_events`, an account id or an e-mail.

## What the profile prints, and how it stays honest

Per stage: calls (of which continuations), input tokens, output tokens, USD, provider-call seconds, and for the repair stage the rounds. Then the verification runs, the whole-build wall time, the repair calls per round, the **top 3 spenders by known USD**, a cross-check of the ledger's model-call cost against `evidence_json.economics_settlement.cost_record.llm_known_usd`, and the gaps.

- Every number carries its source key in brackets.
- A value that is absent prints `not recorded`. It is never 0 and never an estimate. A stage where only some calls recorded a value prints the known part with `(partial: k of n calls)`, and a stage with no recorded cost is not ranked among the top spenders.
- Cost of a call = `provider_reported_cost_usd`, else `metered_cost_usd` (the order of `owner_costs`). `authorized_cost_usd` is a budget and is never summed as a cost.
- A continuation is its own row: counted once, named in `continuation_calls`, never added again.
- Seconds of a stage = the sum of `latency_ms` of its calls (time inside provider calls), **not** the stage's wall time. A continuation row's `latency_ms` is not added: the parent call's latency already contains it.
- A call refused before any service (no cost, nothing authorized, outcome `error`) is shown as `refused_calls`, not as a call. An image whose `pricing_version` is `unpriced:` and has no actual cost is unknown, in the same order as `owner_costs`.

## What is NOT measurable today (named gaps, not zeros)

1. **Stage wall time.** Only provider-call and verification latency is recorded per stage. Sandbox start, browser probes, waits in the queue and the time between calls have no per-stage timing; `build_jobs.started_at/finished_at` covers the whole build only.
2. **Intake and direction sketch.** Their calls are in `intake_reservations`, before the build, and are not in one build's rows (`owner_costs.cost_report` joins them by project).
3. **Images** have cost and a request, but no token counts and no latency.
4. **Reasoning / thinking tokens** have no column; they are inside `output_tokens` as far as the provider counts them.
5. **Cache tokens.** `cached_tokens` is stored, but `input_tokens` is the whole prompt, so cached tokens are a part of it, not an addition.
6. **Probe results and review rounds** (`product_review`, browser probes) are in `evidence_json` but carry no per-round tokens or seconds; this profile does not read them. A per-round view would need new recording, which is out of scope here.
7. **A recovered build** (another worker took over) can have rows from earlier workers; the profile sums every row of the build and does not separate workers.
8. `build_jobs.repair_rounds` defaults to 0, so 0 cannot tell "no repair round" from "not recorded".
9. A call whose provider reported no usage (timeout, `outcome='unknown'`) has NULL tokens and cost and shows as a gap.

## Evidence

`tests/test_build_cost_profile.py` (fixture in the real column shape, no database) and `tests/negative_controls/build_cost_profile.json` (7 mutations: wrong key summed, missing treated as zero, repair rounds dropped (two ways), continuation double-counted, metered preferred over reported, owner guard removed). No production query was run for this change.
