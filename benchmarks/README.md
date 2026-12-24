# Benchmark briefs

Fixed briefs for measuring whether 148AI improves from version to version (wave 1, track E17).
A brief here is an input. **Nothing in this folder says that a build of it succeeded.**

## Two layers

| Layer | What it answers | Cost | State |
|---|---|---|---|
| **Planning check** | What does the platform understand and plan from the brief? | free: no build, no model | `python scripts/run_planning_benchmark.py` |
| **Build check** | Does the finished product do what the brief asked? | real builds, paid | designed in each case under `build`, **never run**; only the owner runs it |

The planning check takes the product's own path without a model: discovery in "you decide" mode, the prompt a build
starts from, and `ProductArchitect().compile`. The brief is also compiled as it was pasted, without discovery's
decisions; those facts are named `raw.*`. It does not cover the model's reading of the brief, the conversation
with the customer, the price of the build or the product itself.

The pack measures. It is not a gate: no workflow runs it, and CI tests only the instrument
(`tests/test_benchmark_pack.py`), never the score. Making it a gate is the owner's decision.

## A case

`briefs/<id>.he.md` is the customer's text. `cases/<id>.json` holds what is expected of it:

- `brief_sha256`: the exact text the case was written for. A changed brief is refused.
- `mandatory`: what the customer must get. `planning` names the checks that cover each item; an empty list means that
  only a build can show it.
- `expected_outcome`: one sentence.
- `planning.checks`: `fact`, `op` (`equals`, `includes`, `excludes`) and `value`. `must: true` fails the case alone.
- `planning.pass_score`: the share of checks that must pass.
- `planning.counter_briefs`: the brief with something changed. It goes through the same path, and every check it names
  must fail on it. A check that does not is reported as `dead`; a check that no counter-brief names is refused.
- `build`: the checks of the paid layer and the evidence each one needs.

## Known failures

A check that fails today for a known reason carries `known_failure`: the exact wrong values, the main they were seen on,
and the cause. It counts as a failure in the score, and the case is `known_failure`, never `pass`. Any other wrong value
is a new failure. `until` says how the fixed product behaves (a call, its arguments, what it returns): once it
behaves so, the excuse ends.

`briefs/arena-of-champions.he.md` is the owner's own brief of 2026-12-24, word for word: never edited.
