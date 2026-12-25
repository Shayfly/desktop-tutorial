# Benchmark briefs

Fixed briefs for measuring whether 148AI improves from version to version (wave 1, track E17).
A brief here is an input. **Nothing in this folder says that a build of it succeeded.**

## Two layers

| Layer | What it answers | Cost | State |
|---|---|---|---|
| **Planning check** | What does the platform understand and plan from the brief? | free: no build, no model | `python scripts/run_planning_benchmark.py` |
| **Build check** | Does the finished product do what the brief asked? | real builds, paid | designed in each case under `build`, **never run**; only the owner runs it |

The planning check takes the product's own path without a model: discovery in "you decide" mode, the brief completed
as the product requires before a paid build (`planning.answers` answers the questions that may never be defaulted), the
prompt a build starts from, and `ProductArchitect().compile`. The recorded answers were written by the pack's author for
these invented or given briefs; they are not a real customer's, and the owner did not give the arena answer.

`raw.*` facts are the compiler alone on the brief's text, without the approved decisions. **No paid build takes that
path**: a paid build requires an approval. They show what the compiler reads in the customer's words.

The check does not cover the model's reading of the brief, the conversation with the customer, the price of the build or
the product itself.

The pack measures. It is not a gate: no workflow runs it, and CI tests only the instrument
(`tests/test_benchmark_pack.py`), never the score. Making it a gate is the owner's decision.

## A case

`briefs/<id>.he.md` is the customer's text. `cases/<id>.json` holds what is expected of it:

- `brief_sha256`: the exact text the case was written for. A changed brief is refused.
- `mandatory`: what the customer must get. `planning` names the checks that cover each item; an empty list means that
  no planning check covers it.
- `expected_outcome`: one sentence.
- `planning.answers`: `{question id: answer}`. A missing answer is an error, never a guess.
- `planning.checks`: `fact`, `op` (`equals`, `includes`, `excludes`) and `value`. `must: true` fails the case alone.
- `planning.pass_score`: the share of checks that must pass.
- `planning.counter_briefs`: a request on which the named checks must fail: the brief with words replaced or appended
  (`replace`, `append`), or a different short request (`text`), with its own `answers` where it asks other questions.
  It goes through the same path. A check that does not fail on it is reported as `dead`; a check that no counter-brief
  names is refused.
- `planning.pro_briefs`: the same shape, with `passes`: a request on which those checks must pass. Every known failure
  needs one, so that a misspelt value cannot read as the known fault for ever (`cannot pass`).
- `build`: the checks of the paid layer and the evidence each one needs.

## Known failures

A check that fails today for a known reason carries `known_failure`: the exact wrong values, the main they were seen on,
and the cause. It counts as a failure in the score, and the case is `known_failure`, never `pass`. Any other wrong value
is a new failure. `until` says how the fixed product behaves (a call, its arguments, what it returns): once it
behaves so, the excuse ends, and a call that is not there is an error. A symptom with several causes asks
`compiles_to`, which runs the whole compile on a small text.

A record whose failure no longer happens is stale: the script lists it and exits 1 until it is removed. It exits 1 also
on a new failure, an error, a `dead` check and a check that `cannot pass`.

`briefs/arena-of-champions.he.md` is the owner's own brief of 2026-12-24, word for word: never edited.
