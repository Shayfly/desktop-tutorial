# The Claude agents on the owner's API key

Owner, 2026-12-05: a repair agent and a builder agent run on the owner's Anthropic API key, not on Claude Code's weekly
limit. Both share a cap of **$100** ("תעשה תקציב של $100 לשניהם"). Claude Code approves before every merge ("תשאיר
את האישור שלך לפני כל מיזוג").

## What runs

| | Repair agent | Builder agent |
|---|---|---|
| Takes | a production build that failed with a code-repairable `error_code` (last 72 h) | an open issue labelled `agent-task` written by the account `Shayfly` |
| Model | Claude Sonnet (`claude-sonnet-5-5`), at most 30 turns | same |
| May change | `omni_prod/` and `tests/` (not `tests/negative_controls/`), plain files only | same |
| Delivers | a draft pull request `claude-agent: bld_...`, or an issue "no code change" with the reason | a draft pull request `claude-agent: task-N` |

The repair agent comes first. The builder runs only when no build needs a repair. A build or task with any ledger line
is never taken again. A build named by hand (workflow input) is repaired or refused; it never turns into a builder task.

- Workflow: `.github/workflows/auto-repair.yml` (name `claude-agents`). It runs hourly at :17, or by hand from
  Actions -> claude-agents -> Run workflow, with an optional build id.
- Code: `scripts/auto_repair.py`. Tests: `tests/test_auto_repair.py`. Controls: `tests/negative_controls/auto_repair.json`.

## The three jobs

The model reads text that anyone can influence (a failed build's error message, an issue body). So the job that runs the
model holds nothing worth stealing, and the job that holds the write token never runs a byte the model wrote.

1. **`pick`** (`contents: read`, `issues: write`). Checks out the default branch, so the cap and the script come from
   main and not from a dispatched branch (CLAUDE.md section 4). Reads the failed builds with a read-only database
   connection (the only job that has `OMNI_DATABASE_URL`), chooses one item, **writes a reservation line in the ledger
   before any agent runs**, and writes `AGENT_TASK.md`, which goes to the next job as an artifact. If the reservation
   cannot be posted, `pick` fails and nothing runs.
2. **`agent`** (`contents: read`, nothing else; step timeout 30 min, job 40 min). Runs `anthropics/claude-code-action@v1`
   with `--permission-mode default`, so `--allowedTools` is a strict list: `Read`, `Grep`, `Glob`, `Edit`/`Write` on
   `omni_prod/**` and `tests/**`, and `Write(REPAIR_NOTE.md)`. **No Bash.** The action's default mode is auto, where a
   safety review can pass other calls (`src/modes/agent/index.ts:146-147`, `src/modes/permission-mode.ts`, `docs/usage.md`
   "Opting out", `docs/security.md` "Auto mode is a review, not a boundary", checked at tag v1, `d305b0f`). Afterwards a
   plain shell step packs only `omni_prod/`, `tests/` and `REPAIR_NOTE.md` into a tar, with the action's execution file.
3. **`publish`** (`contents`, `pull-requests`, `issues`: write). Copies `scripts/auto_repair.py` to `$RUNNER_TEMP` before
   it touches anything of the agent's and runs it only as `python -I "$RUNNER_TEMP/auto_repair.py"`. Order:
   `record` (cost to the ledger) -> `tarcheck` (any entry that is not a regular file or directory, or lies outside
   `omni_prod/`, `tests/`, `REPAIR_NOTE.md`, rejects the whole result) -> unpack into a temp dir and `rsync -rp --delete`
   over the checkout, without following or copying symlinks -> `git add -A` -> `paths` on
   `git diff --cached --raw -z --no-renames` (rejects any path outside `omni_prod/` and `tests/`, anything in
   `tests/negative_controls/`, and any mode that is not 100644/100755, so symlinks 120000 and submodules 160000 stop
   here) -> commit to `auto-repair/<id>` with hooks off -> push with the token in an explicit URL -> draft PR.

## Money

- **The ledger** is the issue titled `auto-repair ledger` that `github-actions[bot]` wrote, in any state and with any
  labels. Two such issues, or more than 5000 issues to search, is an error and nothing runs. If there is none, `pick`
  creates it. Only comments by `github-actions[bot]` count; a comment from any other account is ignored.
- **Lines:** `reserve_usd=3.0000 build=<bld_...|task-N> run=<run>-<attempt>` before a run, and
  `cost_usd=<x> build=... run=...` after it.
- **Spent** is the sum of the `cost_usd` lines plus the `reserve_usd` lines of runs that have no `cost_usd` line. A run
  that dies before `record` therefore still costs $3. The ledger is also the only record of attempts.
- **Before a run** the agent starts only while at least $3 of the $100 is left.
- **After a run**, even a failed one, `record` appends the cost that Claude Code reports. A missing or unreadable
  execution file, NaN or a negative cost is recorded as $3. `record` runs before anything else in `publish`.
- **At the cap** the agent stops and comments once on the ledger with `@Shayfly`. To continue, change `TOTAL_CAP_USD` in
  `scripts/auto_repair.py` through a pull request.
- **Limit:** one run is bounded by turns and time, not dollars. A single run can cost more than $3 (estimate).

## Failure codes

`REPAIRABLE` and `NOT_REPAIRABLE` in `scripts/auto_repair.py` list every code with the place in `omni_prod/` that sets it.
Not repaired, no spend: `rights_gate_not_clear`, `model_unavailable`, `model_budget_exhausted`,
`provider_liability_unknown`, `infrastructure_not_configured` (warehouse 166), `cancelled_by_user`, `gate_escalation`
(a gate handed the decision to a person), `needs_customer_input`. An unknown code is reported as an error and skipped.

## Giving the builder a task

Open an issue with the label `agent-task` from the account `Shayfly`. The issue text is the task. An issue from any
other account is ignored. This is a weak identity: anyone with write access to the repository can edit an issue the
account wrote, or act as that account, so treat the task text as input from everyone who can write here.

## Merging

1. The agent's pull request is a draft.
2. A pull request opened by the workflow token starts no CI, so Claude Code merges `main` into its branch, which starts CI.
3. Claude Code reviews it with a separate reviewer agent.
4. Claude Code merges only on green CI for the exact SHA (CLAUDE.md section 2).
5. Nothing merges by itself.

## What this does not protect against (residual risks)

- `ANTHROPIC_API_KEY` is necessarily in the agent job's environment (the action needs it). The agent has no shell and no
  network tool, but the key is not out of its reach by construction, only by the tool list. The cap bounds the damage
  of a leak to what the key can spend elsewhere, not to $100: use a key with its own spend limit in the Anthropic console.
- The error message of a build is customer-influenced text in the prompt. It cannot run anything (no Bash) and its
  result passes the path and mode guard, but it can steer what code the agent writes into a draft PR. Claude Code's
  review before merge is the control for that, and it is the author's own check, not an independent one.
- The task identity (`Shayfly` as issue author) is not strong, see above.
- Whether the auto-mode classifier would have cost extra with the previous default was not measured; with
  `--permission-mode default` it is not used.
- `github.event.repository.default_branch` on a `schedule` trigger was not observed in a live run yet.
- The first live run is unverified: nothing here has run on GitHub Actions.
