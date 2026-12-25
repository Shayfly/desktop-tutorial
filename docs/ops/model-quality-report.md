# Model quality report: quality, time, attempts and cost per completed task

Track E04. **Read and measure only**: no routing, price, provider, schema or flag change. It answers, per model and per type of task: how often the work passed, how often the review sent it back, how many calls and how long it took, and what one task that really **completed** cost, the failed tries included.

| Where | How |
|---|---|
| Owner's page | `/owner/costs`, section "איכות לפי מודל וסוג משימה"; the same data under `model_quality` in `/api/v28/owner/costs`. Owner account only, as before |
| Offline, from stored evidence | `python scripts/model_quality_report.py exports/ bld_1.json [--json]` over files written by `omni_prod/evidence_export.py`. No database, network or model |

Both use `omni_prod/model_quality.py`. The export has a new field, `model_attempts`: one row per call or check, with no failure text, prompt or account. A file exported before this field is reported as unusable, never as an empty build.

## How it counts

- **One task** (code, repair, change) = all calls of that stage between two verification runs of one worker run. A retry, a fallback, a continuation or the steps of one repair are one task.
- **Its result** comes from the build's round record (`evidence_json.round_snapshots`), not from the ledger's own check row. That row is written inside the skill, picture, window and site gates and says `PASS` for a round one of them refused.
  - passed; failed a check; returned by review (only the product or design review refused it, or it passed and the reviewer that runs after the checks, the site crew's or a game's picture review, asked for a repair); check broke (the check itself could not run); not judged; no answer.
  - Only the first three enter the pass rate.
- **Not judged:** when a build's checks and rounds do not match one to one, none of its tasks is judged. The same holds for work that was never checked, with one exception: when a build ended by itself and its last repair was not checked, that repair changed nothing the engine could check, and it counts as a failed check. (A reviewer's return the build had no time left to check looks the same and counts the same.) The report counts these builds.
- **Its model** is the one that gave the last answer. The cost and the time of another model's failed try stay in the task.
- **Cost per completed task** = known cost of the tasks whose result is known / tasks that passed. A task that was not judged, or whose check broke, is outside it; its cost still shows in the row's total and in the products table. With no pass it is "none completed", not 0. If one call's cost is unknown the figure is marked "at least".
- **Cost of a call** = what the provider reported, else tokens x price. The authorized amount is never a cost.
- **Time** = seconds inside model calls, not wall time.
- **By the model that wrote the code**: products, how many builds ended ready (and how many of those passed the first check), repairs per product, and the cost of code, repairs, reviews and a game's picture review per ready product.
- Architecture, review, classification and general calls have no check of their own. They are listed apart, "completed" there means only that the model answered, and no pass rate is shown.
- Only finished builds count. Builds still running, and builds with no recorded call, are counted and named.

## Limits

- A repair that passes gets the credit even when earlier repairs did most of the work. The table "by the model that wrote the code" is the fairer comparison of writers.
- Models did not get the same tasks: a stronger model is sent the harder ones. The rows show what happened, not which model is better on equal work. Compare rows only with enough tasks (the count is always shown).
- **Builds with tasks that are not judged:** a build stopped by time, money or the customer (it stores no round record), one whose round failed to be stored, one whose late check left no round (a reviewer's return that crashed, a game's rejected late videos), and one continued as a new build whose rounds do not match. Their ready or failed status still counts in the products table.
- "Returned by review" includes the code findings the product review raises under its own id. A round refused by the review **and** by another check counts as a failed check.
- Code and a pre-check repair with no verification between them share one verdict. So do two repair rounds when the first produced nothing to check.
- A task keeps the verdict of the round that judged it, also when newer code later passes the same version.
- A failed build the owner continues is a new build with repairs and no code of its own: it has no row in the products table.
- The conversation before a build is not in this ledger. Changes to an existing product appear only if their calls are stored under a build.
