# Tools for the agent that writes the code

Status: written, flag `OMNI_CODEGEN_TOOLS` off. No live build has used it. Written by Claude Code on 2026-12-23.

## The problem

The code writer answers once and never sees what it wrote. The sandbox, the browser and the screenshots are used only by
the gates. Only the repairer works in steps (`docs/design/tool-engine.md`, section 0).

## What changes

After the first write and before every gate, the writer works on its own product in steps:

| Action | What it does | Existing code it uses |
|---|---|---|
| `read`, `search`, `edit`, `submit` | as in a repair round | `agentic_repair.AgenticRepairAgent` (three empty hooks added) |
| `run` | the product goes through a fresh copy of the production checks, without the model review: build and tests, start, behaviour, browser click-through, layout | `investor_app._verification_executor(None)` |
| `look` | one vision call on the phone and desktop screenshots of the version that was just run | the screenshots of `visual_qa`; the task `review` of the routed gateway, which sends pictures only to vision models |

The engine then runs the whole chain from the start on what comes back. A run made here never counts as a gate.
The guards of a repair round hold for each edit: a weakened test and a removed acceptance step are put back.

What is delivered is the best version that was run, by the repair loop's own rule (`AutonomousProductEngine.judge`). An
edit that was never run is dropped, by name. If the first write stays the best, it is delivered unchanged.

## Which builds

The owner's account only (`pricing.codegen_tools`), and only builds with enough time left: in practice his staged build.

1. Web apps, and sites on the code builder. They share one path (`engine.generator`). This is what is written.
2. Free games. Later, in a pull request of its own: the writer answers with one file that the platform assembles.

Not included: sites on the section library (the writer gives content, not code), plan-governed builds, nightly self-tests,
and a build whose spend cannot be measured. Each of these is recorded as `NOT_RUN` with its reason.

## Limits

| Limit | Value |
|---|---|
| Model steps | 12 |
| Runs | 4 (the first is the platform's), and one final run for edits that were not run |
| Looks at the screenshots | 3 |
| Time to start a step | 900 s |
| Build time that must be left | 1500 s |
| Model spend | 3.00 USD, checked before each call with a reserve |
| Left of the whole build's budget | 5.00 USD and 40 calls, never touched by this stage |

These numbers are a proposal. The owner decides on them before the flag is turned on.

**When the whole build's budget runs low in the middle of the loop,** the loop stops before the next call and keeps the best
version. At least 5.00 USD and 40 calls stay for the repair and the reviews. A build that starts this stage with less gets
no tools and goes on to the gates as today. The 5.00 is an estimate: two repair rounds of up to 10 steps at about 0.13 USD
each, one call held at its worst case (about 0.80), and the reviews (about 1.00).

Each stop is logged and written to the evidence, and the best version is kept. The reserve is the larger of 0.40 USD and
the dearest call so far, so one unusually dear call can end above 3.00 USD by the difference. Nothing follows it.
A cancel, the build's deadline and the build's own budget stop end the build as they do today.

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

## Not verified

- No live model, sandbox server or browser ran this. The tests use the real job, engine, gateway and checks with a scripted model.
- Whether the tools improve real products, and what they cost, is known only after builds with the flag on.
- Whether the vision model reads the screenshots well enough. An answer that quotes text the product does not have is refused.
