# Tools for the agent that writes the code

Status: written. The code default of `OMNI_CODEGEN_TOOLS` is off; `infra/worker-host/write-env.sh` turns it on for the owner's
account (the owner, 2026-12-23) from the next deploy of the worker. No live build has used it yet. Written by Claude Code on
2026-12-23.

## The problem

The code writer answers once and never sees what it wrote. The sandbox, the browser and the screenshots are used only by
the gates. Only the repairer works in steps (`docs/design/tool-engine.md`, section 0).

## What changes

After the first write and before every gate, the writer works on its own product in steps:

| Action | What it does | Existing code it uses |
|---|---|---|
| `read`, `search`, `edit`, `submit` | as in a repair round | `agentic_repair.AgenticRepairAgent` (three empty hooks added) |
| `run` | the product goes through a fresh production chain without the model review (build and tests, start, behaviour, browser click-through, layout), through copies of the gates this build installed that cost no money, and through the security scan that the worker runs after the engine | `investor_app._verification_executor(None)`; the gates of `BuildGates.install`; the job's own `security_fn` |
| `look` | one vision call on the phone and desktop screenshots of the version that was just run | the screenshots of `visual_qa`; the task `review` of the routed gateway, which sends pictures only to vision models |

The engine then runs the whole chain from the start on what comes back. A run made here never counts as a gate.

**What a run does not check.** The model reviews (product review, design critic, the two reviewers of the design gate) cost
money and stay after the submit. The gates that open the browser again (load, right-to-left, click-through, design) run
here only in `block` mode: in `warn` mode they cannot fail the build. The writer and the evidence get the name of each
check that did not run and why (`not_checked_here`). A gate class that this code does not know is named the same way.

**What a run says besides the failures.** The gates that only warn run too. Their findings do not fail the version, and the
writer reads them as `warnings`, with the layout findings that do not block and the full number of each.

The guards of a repair round hold for each edit: a weakened test and a removed acceptance step are put back.

What is delivered is the best version that was run, by the repair loop's own rules (`AutonomousProductEngine.judge` and
`rank`), with one difference: among versions that failed, an equal rank keeps the earlier one. A version that passed
everything may be replaced by a later one that also passed everything, when neither the number of layout findings nor the
number of warnings grew; otherwise nothing the writer improves after a look could ever be delivered. The numbers are
compared, not the kinds: trading one warning for another is allowed.

The security scan comes before all of that: fewer findings of it are always better. No repair round sees this scan, so a
version it refuses is a lost build, while a version that fails another gate may still be repaired. An
edit that was never run is dropped, by name. If the first write stays the best, it is delivered unchanged.

## Which builds

The owner's account only (`pricing.codegen_tools`), and only builds with enough time left: in practice his staged build.

1. Web apps, and sites on the code builder. They share one path (`engine.generator`). This is what is written.
2. Free games. Later, in a pull request of its own: the writer answers with one file that the platform assembles.

Not included: sites on the section library (the writer gives content, not code), nightly self-tests,
and a build whose spend cannot be measured. Each of these is recorded as `NOT_RUN` with its reason.

## Limits

| Limit | Value |
|---|---|
| Model steps | 12 |
| Runs | 4 (the first is the platform's), and one final run for edits that were not run |
| Looks at the screenshots | 3 |
| Time of the whole loop | 900 s, the next action's expected time included (120 s a call and 300 s a run, or the longest so far; 700 s for a run when none was measured yet) |
| Build time that must be left | 1500 s, or 900 s and the longest run so far when that is more, after the action that starts now |
| Model spend | 3.00 USD, checked before each call with a reserve |
| Left of the whole build's budget | 5.00 USD and 40 calls, checked before each call with a reserve that counts the retries too |

The owner approved turning the tools on on 2026-12-23, knowing the limit of 3 USD a build. The other numbers are the author's
estimates, to be checked against his first real builds.

**When the whole build's budget runs low in the middle of the loop,** the loop stops before the next call and keeps the best
version, so that 5.00 USD and 40 calls stay for the repair and the reviews. A build that starts this stage with less gets
no tools and goes on to the gates as today. The 5.00 is an estimate: two repair rounds of up to 10 steps at about 0.13 USD
each, one call held at its worst case (about 0.80), and the reviews (about 1.00).

A product that is already past the size limit of an edit (8,000,000 characters or 2,000 files, the platform's own files
included) gets no tools: every edit would be refused.

Each stop is logged and written to the evidence, and the best version is kept.

**The reserve covers every model the router may try for one call.** Today that is three models for a step: 0.40 + 0.40 +
0.80 = 1.60 USD, each at its own price for the 16,000-token cap and a 20,000-token prompt, or at the dearest attempt so far
when that is more. So the loop stops at the latest when about 1.40 USD were spent. 

**Retries.** The router asks a model again after a transient error (2 more times by default), and an answer that broke off is
billed. What is kept for the build counts that, in calls and in money: 9 calls and 4.80 USD for a step. So the tools start
only when about 9.80 USD of the build's budget are left, and the same check stands before every later step: below about
9.80 USD the loop stops. The stage's own 3.00 USD does not count it: 4.80 is more than the
whole limit, and no step could ever start. With scripted errors in the middle of
answers (a test in the review of #916, not a real build) one step had reached 3.88 USD and the stage 4.66 USD.

**So the limit is held for every request, not only for every step.** Before each request of a call, a retry, another model
or a continuation included, the router adds what was spent to that request's own worst case (its real prompt, counted in
bytes, and its output cap) and does not send it when the sum could pass the stage's 3.00 USD or touch the 5.00 USD kept for
the build (`Session.ceiling`, `RoutedModelGateway.stage_ceiling_usd`). The stage then ends and the build goes on
with the best version. Its record says `money:` when the limit alone refused the request. When one model broke first and the
limit refused the others, it says `model: ModelGatewayError`, with "does not fit the remaining budget" beside each refused
model. The whole of a step with all its retries on every model is not reserved in advance: that is 4.80
USD, more than the limit, and no step could ever start.

**The limits belong to the build, not to a worker.** Before every action the stage writes what it used with the build's
checkpoint. A worker that continues the build, or starts it over, goes on from there, and the lost worker's record stays in
the evidence (`earlier_workers`). The call in which a worker died counts at its full reserve, 1.60 USD. The next step needs
1.60 USD as well, so after a crash inside a step the next worker gets no step at all. It does not run the sandbox either:
the stage begins only when a run and a step after it fit in the money and in the 900 s. A crash inside a run costs no money.

When the object storage fails, no new checkpoint is written, but the stage's use is still written into the checkpoint the
build already has (`build_checkpoint.write_used`, one row in the database, the same owner fence). The next worker goes on
from the older version with the limits that are left. A build that continues another one and has no checkpoint of its own keeps
the use beside the checkpoint it was given (`resume_from`). The record never says that a version was delivered when the draft
the build goes on from is an older one (`INTERRUPTED`, `lost_version`). When the database cannot be written either, the use is lost: the
error is in the log, and in the evidence when the build gets to write it.

**The first run.** Before any run of the build was measured, it is expected to take 700 s. This is a cautious
estimate: no real run was timed. The one real figure found is a whole build, bld_590d9bc2: 2,610 s for the first round and
six repair rounds, model calls included (`STATUS.md`). So the tools start only when 2300 s of the build are left. If a first run does take
700 s, only about one step and the final run follow it inside the 900 s: the loop would be too short for such a
product. Real run times are needed before the 900 s are decided.

A cancel, the build's deadline and the build's own budget stop end the build as they do today.

## A build of 3 USD or less (compact mode)

`OMNI_CODEGEN_TOOLS_COMPACT` = `off` | `owner`, default off, any other value raises (`pricing.codegen_tools_compact`; the
deploy check `plan_flag_check` reads it too). Nothing writes it into the worker's `.env`: turning it on is the owner's step.

**Why.** The loop above keeps 5.00 USD of the build. A build whose whole budget is 3 USD or less never has that, so no tool
starts: `NOT_RUN`, `build_budget:`.

**When it applies.** Both flags are `owner`, the account is the owner's, and the model budget of the WHOLE build
(`codegen_tools.build_budget_usd`) is 3.00 USD or less. For a build that continues, the spend of the earlier workers is added
back, so a large build that is nearly spent is not taken for a small one. Above 3.00 USD, or with the flag off, nothing
changes.

| Limit (B = the build's budget) | Full | Compact | At B = 3.00 |
|---|---|---|---|
| Model steps | 12 | 4 | 4 |
| Runs (the platform's first one included; the final run is extra) | 4 | 2 | 2 |
| Looks | 3 | 1 | 1 |
| Output a step asks for | 16,000 | 8,000 | 12,000 sent, see below |
| The stage's own limit | 3.00 USD | 0.20 x B | 0.60 USD |
| Kept of the build for the repair and the reviews | 5.00 USD | min(5.00, 0.45 x B) | 1.35 USD |
| Reserved before a call | every route; the build's remainder also counts the retries | one try of the first ranked route | 0.32 USD a step |

Time limits, the 40 calls kept and the guards are the same.

**The 8,000 is raised for the first model.** `infra/worker-host/model-catalog.json` gives `claude-opus-5-6`, the first model of
the code stage, a floor of 12,000 output tokens (`min_output_tokens`: thinking is billed inside `max_tokens`), and the one
floor rule applies to a stated cap too. So a step on it asks for 12,000. Its reserve, with the 20,000-byte prompt
(20,064 tokens), is 20,064 x 4 + 12,000 x 20 per million = 0.320 USD (0.240 without the floor). The fallbacks Opus 5.5 and
Fable have no floor and get 8,000. So the mode starts no step below a budget of about 1.65 USD (0.20 x B must hold 0.320).

**Only one try is reserved.** Three models with their retries do not fit 0.60 USD, or what is left above 1.35 USD. The
per-request ceiling is unchanged: before EVERY request (a retry, another model, a continuation) the router adds what was
spent to that request's own worst case and does not send it when the sum could pass 0.20 x B or touch the 0.45 x B kept.

**How many steps really happen (an estimate, not measured).** The ceiling counts the prompt in bytes and the whole output
cap. With a real prompt of about 40,000 bytes a step on Opus 5.6 is held at about 0.40 USD while it costs about 0.10 to
0.20. So a stage of 0.60 USD gives about 2 or 3 steps, not always 4.

**Cost.** At most 0.60 USD of model spend a build of 3 USD (the ceiling); estimated 0.30 to 0.50 USD. Basis: the prices
below, a prompt of about 14,000 tokens growing, 2,000 to 4,000 output tokens a step, 2 or 3 steps and one look of about
0.05 USD.

**What is kept, against the repair after it.** 1.35 USD: the first repair round's model (Sonnet 5.6, 2/10 USD per million)
asked for 32,000 tokens is held at about 0.32 USD and fits. Whether 1.35 USD also covers the later rounds and the model
reviews of a real build is not measured. The full mode's estimate for them is larger (two repair rounds, one call held at
about 0.80 and reviews of about 1.00).

The evidence says `mode: compact`, with the limits and `build_budget_usd`. A record without `mode` is the full loop.

## Cost (an estimate, not a measurement)

Prices of the code writer, checked against the catalog and `intelligence/prices.py` after #906 (USD per million tokens):
input 4, output 20, cache write 5 (1.25 x input), cache read 0.20. The build's ledger counts a cache read at 0.40
(`attempt_ledger.CACHE_READ_RATE`), so what it records is never below the bill.

Assumed: 8 steps, a prompt that grows from 14,000 to 56,000 tokens (280,000 in all), each part of it written to the cache once.

| Output a step | No cache | With cache, as billed | With cache, as the ledger counts |
|---|---|---|---|
| 2,000 tokens | 1.44 | 0.64 | 0.69 |
| 4,000 tokens (the writer thinks at effort `medium` since #906) | 1.76 | 0.96 | 1.01 |

Two looks add about 0.05 USD. So about 0.70 to 1.80 USD and about 8 minutes a build. A repair round that is no longer
needed is a saving that is not counted here.

## Evidence

`build_jobs.evidence_json.codegen_tools`: every step, tool call and cost, the reason of the stop, the number of failures
of the first and of the best version, and the edits that were put back or dropped. It is written on success and on every
failure exit. With the flag off the key does not exist.

## A gap that exists without the tools

The tests that `.omni/project.json` runs are the product's own (`verify`). A first write whose command runs trivial tests
passes that step, with the tools and without them, on main too. The guards here only keep later edits from weakening what
the first write had. Closing it is a separate change to the gate that reads the manifest.

## With a plan that drives the build (#919)

With both flags on, the tools are part of the plan's code task (T04). Its agent runs, looks and edits; the task keeps the
number of looks (`writer_look_calls`) and the cost of the writer's steps. The cost of a look is charged to the plan's review
task (T15), because its call is a review call. So T15 can end `CANCELLED`, not reached, and still show an amount. None of the writer's runs is a verification: the task is done when
the consistency check passes on what was handed over, and the whole chain then runs from the start under the plan's
verification task (T05).

At every save of this stage the build's checkpoint holds the code too: the best version that was run, or the first write
before any run. A worker that continues after a lost one goes on from that version. It writes nothing again and does not
start the tools again; their record says `INTERRUPTED`. On a build that no plan drives, only the spec is kept, as before.

## Not verified

- No live model, sandbox server or browser ran this. The tests use the real job, engine, gateway and checks with a scripted model.
- The compact mode: how much of a real 3 USD build is spent before this stage. It starts only while at least 1.67 USD are
  left (1.35 kept and 0.32 reserved), so the architect and the first write must cost 1.33 USD or less.
- Whether the tools improve real products, and what they cost, is known only after builds with the flag on.
- Whether the vision model reads the screenshots well enough. An answer that quotes text the product does not have is refused.
