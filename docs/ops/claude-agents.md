# The Claude agents on the owner's API key

Owner, 2026-12-05: a repair agent and a builder agent run on the owner's Anthropic API key, not on Claude Code's weekly
limit. Both share a cap of **$100** ("תעשה תקציב של $100 לשניהם"). Claude Code approves before every merge ("תשאיר
את האישור שלך לפני כל מיזוג").

## What runs

| | Repair agent | Builder agent |
|---|---|---|
| Takes | a production build that failed with a code-repairable `error_code` (last 72 h) | an open issue labelled `agent-task` written by the owner's account (`Shayfly`) |
| Model | Claude Sonnet (`claude-sonnet-5-5`), at most 30 turns | same |
| May change | `omni_prod/` and `tests/` (not `tests/negative_controls/`) | same |
| Delivers | a draft pull request `claude-agent: bld_…`, or an issue "no code change" with the reason | a draft pull request `claude-agent: task-N` |

The repair agent comes first. The builder runs only when no build needs a repair. Each item is charged once and never
taken again.

- Workflow: `.github/workflows/auto-repair.yml` (name `claude-agents`). It runs hourly at :17, or by hand from
  Actions → claude-agents → Run workflow, with an optional build id.
- Code: `scripts/auto_repair.py`. Tests: `tests/test_auto_repair.py`. Controls: `tests/negative_controls/auto_repair.json`.

## Money

- **The ledger** is the issue titled `auto-repair ledger`, label `auto-repair-ledger`. It holds one line per run:
  `cost_usd=<x> build=<bld_…|task-N> run=<run id>`. Do not edit it.
- **Before a run** the agent sums the ledger. It starts only while at least $3 of the $100 is left.
- **After a run**, even a failed one, it records the cost that Claude Code reports. A cost it cannot read, NaN or negative
  is recorded as $3.
- **At the cap** the agent stops and comments once on the ledger with `@Shayfly`. To continue, change `TOTAL_CAP_USD` in
  `scripts/auto_repair.py` through a pull request.
- **Limit:** one run is bounded by turns, not dollars. A single run can cost more than $3 (estimate).

## Not repaired: report only, no spend

These failures need the owner, the customer or a provider, so no code repair is attempted:

- `rights_gate_not_clear`: the customer asked to copy a business;
- `infrastructure_not_configured`: an external connection is missing, for example email or SMS (warehouse 166);
- `model_unavailable`, `model_budget_exhausted`, `provider_liability_unknown`, `cancelled`, `customer_cancelled`.

An unknown code is reported as an error and skipped.

## Giving the builder a task

Open an issue from the owner's account with the label `agent-task`. The issue text is the task: what to build and how to
know it works. An issue from any other account is ignored, because its text would steer a paid agent.

## Merging

1. The agent's pull request is a draft.
2. A pull request opened by the workflow token starts no CI, so Claude Code merges `main` into its branch, which starts CI.
3. Claude Code reviews it with a separate reviewer agent.
4. Claude Code merges only on green CI for the exact SHA (CLAUDE.md §2).
5. Nothing merges by itself.

## Safety

- The checkout keeps no git token, and the agent runs no code: CI runs the tests on the pull request.
- The text of a failed build is passed to the model as data, not as instructions.
- A change outside `omni_prod/` and `tests/` stops the push (`auto_repair.py paths`).
