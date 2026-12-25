# Model quality report: quality, time, attempts and cost per completed task

Track E04. **Read and measure only**: no routing, price, provider, schema or flag change. It answers, per model and per type of task: how often the work passed, how often the review sent it back, how many calls and how long it took, and what one task that really **completed** cost, the failed tries included.

| Where | How |
|---|---|
| Owner's page | `/owner/costs`, section "איכות לפי מודל וסוג משימה"; the same data under `model_quality` in `/api/v28/owner/costs`. Owner account only, as before |
| Offline, from stored evidence | `python scripts/model_quality_report.py exports/ bld_1.json [--json]` over files written by `omni_prod/evidence_export.py`. No database, network or model |

Both use `omni_prod/model_quality.py`. The export has a new field, `model_attempts`: one row per call or check. It never contains the failure text (it can quote the customer's product), only whether the first failure was the review's. A file exported before this field is reported as unusable, never as an empty build.

## How it counts

- **One task** (code, repair, change) = all calls of that stage between two verification runs of one worker run. A retry, a fallback, a continuation or the steps of one repair are one task.
- **Its result** is the verdict of the next verification: passed, failed a check, returned by review, check broke (infrastructure, not the model), not checked, no answer. Only the first three enter the pass rate.
- **Its model** is the one that gave the last answer. The cost and the time of another model's failed try stay in the task.
- **Cost per completed task** = known cost of all the row's tasks / tasks that passed. With no pass it is "none completed", not 0. If one call's cost is unknown the figure is marked "at least".
- **Cost of a call** = what the provider reported, else tokens x price. The authorized amount is never a cost.
- **Time** = seconds inside model calls, not wall time.
- **By the model that wrote the code**: products, how many passed (at the first check, or ever), repairs per product, and the cost of code, repairs and reviews per product that passed.
- Architecture, review, classification and general calls have no check of their own. They are listed apart, "completed" there means only that the model answered, and no pass rate is shown.
- Only finished builds count. Builds still running, and builds with no recorded call, are counted and named.

## Limits

- A repair that passes gets the credit even when earlier repairs did most of the work. The table "by the model that wrote the code" is the fairer comparison of writers.
- Models did not get the same tasks: a stronger model is sent the harder ones. The rows show what happened, not which model is better on equal work. Compare rows only with enough tasks (the count is always shown).
- Code and a pre-check repair with no verification between them share one verdict. So do two repair rounds when the first produced nothing to check.
- "Returned by review" means the review's finding was the check's first failure. A review that runs after a pass (the crew review) writes no such row, so its returns are not seen here.
- The conversation before a build is not in this ledger. Changes to an existing product appear only if their calls are stored under a build.
