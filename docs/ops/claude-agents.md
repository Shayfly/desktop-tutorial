# The Claude agents on the owner's API key

Owner, 2026-12-05: a repair agent and a builder agent run on the owner's Anthropic API key, not on Claude Code's weekly
limit. The cap is **$100 for both agents together** (owner, 2026-12-06: "2 הסוכנים עד מאה דולר תקציב"; it was $70 for
repairs only on 2026-12-05). **The builder agent is ON** (`BUILDER_ENABLED = True` in `scripts/auto_repair.py`, owner 2026-12-06), under the
same shared $100 and the same ledger issue (#685). A build whose every attempt cost $0 (the agent stopped before the model)
may be taken again, up to `FREE_RETRIES` attempts in all; any attempt that cost money, or a reservation without a cost,
keeps the build attempted for good. Claude Code approves before every merge ("תשאיר
את האישור שלך לפני כל מיזוג").

## What runs

| | Repair agent | Builder agent |
|---|---|---|
| Takes | a production build that failed with a code-repairable `error_code` (last 72 h) | an open issue labelled `agent-task` written by the account `Shayfly` |
| Model | Claude Sonnet (`claude-sonnet-5-5`), at most 30 turns | same |
| May change | `omni_prod/` and `tests/` (not `tests/negative_controls/`, `tests/test_auto_repair.py`, `tests/test_auto_repair_e2e.py`, `tests/test_evidence_export.py`, nor any `.git*` name), plain files only | same |
| Delivers | an issue `claude-agent: patch for bld_...` with a patch artifact, or an issue "no code change" with the reason | an issue `claude-agent: patch for task-N` with a patch artifact |

Repair has priority: the builder runs only when no failed build needs a repair, and one item runs per workflow run. Both
agents draw on the one $100 cap, and a run is reserved in the ledger before any agent starts. A build or task with any ledger line
is not taken again, unless every attempt stopped before the model at $0 (` model=none`), up to `FREE_RETRIES` in all. A build named by hand (workflow input) is repaired or refused; it never turns into a builder task.

- Workflow: `.github/workflows/auto-repair.yml` (name `claude-agents`). It runs every 3 hours at :17, or by hand from
  Actions -> claude-agents -> Run workflow, with an optional build id.
- Code: `scripts/auto_repair.py`. Tests: `tests/test_auto_repair.py`. Controls: `tests/negative_controls/auto_repair.json`.

## The three jobs

The model reads text that anyone can influence (a failed build's error message, an issue body). So the job that runs the
model holds nothing worth stealing, and the job that holds the write token never runs a byte the model wrote.

1. **`pick`** (`contents: read`, `issues: write`). Checks out the default branch, so the cap and the script come from
   main and not from a dispatched branch (CLAUDE.md section 4). Reads the failed builds with a read-only database
   connection (the only job that has `OMNI_DATABASE_URL`), chooses one item, **writes a reservation line in the ledger
   before any agent runs**, and writes `AGENT_TASK.md` (the data sits in a code fence longer than any backtick run in it),
   which goes to the next job as an artifact. If the reservation cannot be posted, `pick` fails and nothing runs. It
   outputs the `run_attempt`: the agent and publish jobs run only when `github.run_attempt` equals it, so re-running
   only the later jobs cannot spend without a new reservation.
2. **`agent`** (`contents: read`, nothing else; step timeout 30 min, job 40 min). Runs `anthropics/claude-code-action@v1`
   with `--permission-mode default`, so `--allowedTools` is a strict list: `Read(/**)` (the project), `Edit`/`Write` on
   `omni_prod/**` and `tests/**`, and `Write(REPAIR_NOTE.md)`. **No Bash.** `--disallowedTools` adds `Bash`, `WebFetch`,
   `WebSearch` and `Read` of `//proc/**`, `//etc/**`, `//home/**/.*`, `.git/**` (the action writes the job's read-only
   token into `.git/config`, `git-config.ts:149`). `--max-budget-usd 3` passes through the action as an unknown flag.
   The action's default mode is auto, where a safety review can pass other calls (`src/modes/agent/index.ts:147` and
   `:157`, `src/modes/permission-mode.ts`, `docs/usage.md` "Opting out", `docs/security.md` "Auto mode is a review, not
   a boundary", checked at tag v1, `d305b0f`). Afterwards a plain shell step packs only `omni_prod/`, `tests/` and
   `REPAIR_NOTE.md` into a tar, leaving out `.git*` names, `tests/negative_controls/`, `tests/test_auto_repair.py` and
   `tests/test_evidence_export.py` (the same paths are excluded from `rsync --delete` in `publish`, so they stay as they are
   in the checkout; without this every run was refused), lists anything the agent changed there as `::warning` lines and in
   `dropped.txt`, which the issue body names (the changes are dropped, not applied), and only the cost from the action's execution file.
3. **`publish`** (`contents: read`, `issues: write`). **It pushes no branch and opens no pull request**: a push would
   make Vercel build a preview and run `deployment-verify` on the agent's `omni_prod` code with deploy secrets before any
   review (warehouse #323). It copies `scripts/auto_repair.py` and `omni_prod/secret_scan.py` to `$RUNNER_TEMP` before
   it touches anything of the agent's and runs the script only as `python -I "$RUNNER_TEMP/auto_repair.py"`. Order
   (each step after the artifact download runs with `if: always()`, so a missing artifact fails that step while the
   cost and the issue still go through): `record` (cost to the ledger, skipped when this run id is already there) ->
   `tarcheck` (any entry that is not a regular file or directory, lies outside `omni_prod/`, `tests/`,
   `REPAIR_NOTE.md`, has a `.git*` name, or is a protected test, rejects the whole result) -> unpack into a temp dir and
   `rsync -rp --delete` over the checkout, without copying symlinks -> `git add -A` -> `paths` on
   `git diff --cached --raw -z --no-renames` (rejects any path outside `omni_prod/` and `tests/`,
   `tests/negative_controls/`, any `.git*` path component, `tests/test_auto_repair.py`, `tests/test_evidence_export.py`,
   and any mode that is not 100644/100755 or a type change) -> a local commit with hooks off -> `git format-patch`
   -> `secretscan` of the added lines with the clean copy of `secret_scan.py` (a hit refuses the patch) -> the patch
   uploaded as artifact `auto-repair-patch-<id>` -> an issue (label `auto-repair`) with the note, the run link and the
   artifact name. The note is truncated to 60000 characters, `@` and closing keywords are broken with a zero-width
   joiner, and it sits in a code fence it cannot close.

## Money

- **The ledger** is the issue titled `auto-repair ledger` that `github-actions[bot]` wrote, in any state and with any
  labels, with the marker `<!-- auto-repair-ledger -->` in its body. Two such issues, or more than 5000 issues to search, is an error and nothing runs. If there is none, `pick`
  creates it. Only comments by `github-actions[bot]` count; a comment from any other account is ignored.
- A `github-actions[bot]` issue with the ledger title but no marker is an error (nothing runs), not a second ledger to ignore.
- **Lines:** `reserve_usd=3.0000 build=<bld_...|task-N> run=<run>-<attempt>` before a run, and
  `cost_usd=<x> build=... run=...` after it.
- **Spent** is the sum of the `cost_usd` lines plus the `reserve_usd` lines of runs that have no `cost_usd` line. A run
  that dies before `record` therefore still costs $3. The ledger is also the only record of attempts.
- **Before a run** the agent starts only while at least $3 of the $100 is left.
- **After a run**, even a failed one, `record` (skipped if a cost line of this exact run id exists) appends the cost that Claude Code reports. A missing or unreadable
  execution file, NaN or a negative cost is recorded as $3. `record` runs before anything else in `publish`.
- **At the cap** the agent stops (the run ends green, with an `::error` line) and comments once on the ledger with `@Shayfly`. To continue, change `TOTAL_CAP_USD` in
  `scripts/auto_repair.py` through a pull request.
- **Limit:** one run is bounded by turns, time and `--max-budget-usd 3`, whose enforcement in this mode was not
  observed. A single run can cost more than $3 (estimate).
- **A killed run costs more than the ledger says.** If the runner is killed, the job cancelled or `publish` dies before
  `record`, the ledger holds only the $3 reservation, and the real spend can be higher. The cap is therefore a
  bookkeeping cap, not a guarantee; the Anthropic console's own limit on the key is the hard one.
- **The cap notice** is posted once per cap value: raising `TOTAL_CAP_USD` and reaching the new cap posts a new one.

## Failure codes

`REPAIRABLE` and `NOT_REPAIRABLE` in `scripts/auto_repair.py` list every code with the place in `omni_prod/` that sets it.
Not repaired, no spend: `rights_gate_not_clear`, `model_unavailable`, `model_budget_exhausted`,
`provider_liability_unknown`, `infrastructure_not_configured` (warehouse 166), `cancelled_by_user`, `gate_escalation`
(a gate handed the decision to a person), `needs_customer_input`. An unknown code is reported as an error and skipped.

## A run that stops before the model (2026-12-11)

When the agent stops before any model call (`is_error`, `modelUsage` `{}`, cost 0), the cause is the account, the key, the
model name or the action, never the build. 2026-12-11: the CLI said `Credit balance is too low` and every failed build, up to
three attempts each, opened its own issue (#702-#715). Now `record` writes one more ledger line, `agent_blocked=<reason> run=<run>`
(no `build=`: it is not an attempt, it costs nothing and it is not read as spend), and `pick` starts nothing while the newest one stands:

- `credit_balance`, `api_key` (the text of the error names them): blocked until the owner writes a comment `unblock` on the ledger issue
  (after topping up the credit or replacing the key). The workflow opens ONE issue `claude-agent: blocked, <reason>` and no second
  one while it is open; no per-build "the agent failed" issue is opened for such a run.
- any other stop before the model: blocked for 6 hours (`SOFT_BACKOFF_HOURS`), then one run is tried again.
The cap and the reservation logic are unchanged: a blocked `pick` reserves nothing, and the cap notice still comes first.

## Giving the builder a task

Open an issue with the label `agent-task` from the account `Shayfly`. The issue text is the task. An issue from any
other account is ignored. This is a weak identity: anyone with write access to the repository can edit an issue the
account wrote, or act as that account, so treat the task text as input from everyone who can write here. Each task is
taken once (its ledger line `build=task-N`).

## Granting a retry (owner only)

Two builds burnt at $0 before the ` model=none` mark existed are never retried by themselves. To grant one more try, the
owner's account (`Shayfly`) posts a comment on the ledger issue with the line `retry build=<id>`. It is honoured only if
the line is the owner's (any other account is ignored), the build's recorded cost is exactly $0 with every run costed, it
has not been used already (one line buys one run), and the runs so far are fewer than `FREE_RETRIES`. The run it buys is
reserved and capped like any other.

## The ledger is read line by line

Every reader splits a ledger comment on `\n` only and drops one trailing `\r` (a comment edited in the web UI is stored
with CRLF). A line that names a build (`build=`) but is not a well-formed entry makes every free and owner retry
unavailable (fail closed), and `pick` prints a `::warning` saying so.

## Merging

1. The automation opens an issue with a patch artifact. It pushes nothing and opens no pull request.
2. Claude Code downloads the patch, reads it and applies it on a branch of its own (`git am`), then pushes that branch
   itself; CI starts on that push.
3. Claude Code reviews it with a separate reviewer agent.
4. Claude Code merges only on green CI for the exact SHA (CLAUDE.md section 2).
5. Nothing merges by itself.

## What this does not protect against (residual risks)

- `ANTHROPIC_API_KEY` is necessarily in the agent job's environment (the action needs it). The agent has no shell and no
  network tool, but the key is not out of its reach by construction, only by the tool list. The cap bounds the damage
  of a leak to what the key can spend elsewhere, not to $100: use a key with its own spend limit in the Anthropic console.
- The error message of a build is customer-influenced text in the prompt. It cannot run anything (no Bash) and its
  result passes the path and mode guard, but it can steer what code the agent writes into a patch. Claude Code's
  review before merge is the control for that, and it is the author's own check, not an independent one.
- The task identity (`Shayfly` as issue author) is not strong, see above.
- Whether the auto-mode classifier would have cost extra with the previous default was not measured; with
  `--permission-mode default` it is not used.
- The deny rules for `Read` (and their best-effort effect on Grep and Glob) and the `--max-budget-usd` limit follow the
  Claude Code permission syntax as the action's tests use it; neither was observed in a live run. Grep and Glob are not
  allowed by name (they need no rule inside the working directory).
- The secret scan is the repository's `secret_scan.py` patterns over the added lines of the patch and over the whole
  note (a hit refuses the note); it is not a guarantee. Only the cost leaves the agent job (the execution transcript is
  reduced to `total_cost_usd` by `jq`); the result tar is an internal artifact kept for 1 day, and only the patch is
  published (14 days).
- The ledger is found by title, body marker and the bot as author. Anyone who could post as `github-actions[bot]`
  could forge one, and such a person can already do anything the workflow token can.
- `github.event.repository.default_branch` on a `schedule` trigger was not observed in a live run yet.
- The first live run is unverified: nothing here has run on GitHub Actions.
