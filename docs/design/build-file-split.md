# Splitting the main build file (`omni_prod/worker_tasks.py`)

Track E05, 2026-12-25. A plan only: apart from steps 0 and 1, nothing here is built. Every step below is one pull request that can be
merged alone, in any order the "waits for" column allows, and reverted alone.

## What is there today

Measured on main 6a6a0e8 with #951. The controls of step 0 are not counted.

| Fact | Number |
|---|---|
| Lines in the file; top-level functions and classes | 3,637; 104 |
| Lines in `_run_live_build_job`; names it assigns | 778; over 90 |
| Negative controls that change this file; specs that hold them | 261; 92 |
| Test files that read the file's source text | about 40 |
| Commits that touched it since 2026-11-25 | at least 18 |

The size is not the hard part. **The controls and the source-reading tests are tied to the text and to the path**, so a move
that changes the text of a function breaks them, and a move that keeps the text only changes a path. That gives the rule of every step.

## Rules of every step

1. **Move only.** A function goes to its new module byte for byte. No renaming, no cleaning, no new behaviour in the same PR.
2. **The old name still works.** `worker_tasks` imports the moved names, so other modules and tests keep their imports.
3. **A patched name follows the function.** `mock.patch.object(worker_tasks, 'spend_snapshot')` no longer reaches a function that
   moved and looks the name up in its new module. Those tests are changed in the same PR, and each is named in it: a patch that
   stops reaching its target can leave a test green that checks nothing.
4. **Controls change their `file`, nothing else.** The same mutation must fail the same tests. The count of controls before
   and after is equal.
5. **Proof in the PR:** the moved text equals the old text (a script compares the two), no undefined name in either file (`tests/test_preview_jobs.py`
   checks it, and each step adds its module there: in step 1 an import taken out too early passed the nearby tests and would have failed every live build), the suite, the controls of the moved
   functions, and the deletion declarations, unsigned.
6. **The registry follows the function.** The capability registry names functions by module (`omni_prod.worker_tasks:resolve_m5_billing`,
   `:metered_llm_cost`, `:evaluate_release_gates` in `agent_os/`), and an evidence is stale when that module's file changes. After a move the
   old name still imports, but a later change in the new file would make nothing stale. So the target names, `registry_evidence_lock.json` and
   `LAYER_RULES` (`agent_os/meta.py`, which asks for the queue, real-server and golden layers) change in the same PR.
7. **The queue's names stay.** Jobs are enqueued by the text `omni_prod.worker_tasks.<function>`; that path must keep working, also for jobs
   already waiting during a deploy.
8. **No open PR touches the moved lines.** Checked on the day, because a move turns every other edit of those lines into a conflict.
9. **What reads the file by path is told.** A rollback image is accepted by the hash of four files, `preview_jobs.py` among them (`VERIFY_FILES` in
   `infra/worker-host/drain.sh` and `snapshot-rollback.sh`; the frozen `148ai-rebuild-safe-rollback-images.yml` lists three, without `preview_jobs.py`, against an old
   pinned commit). The new module is added one release
   later: the container that runs during the first deploy does not have the file, and the check would refuse it. The logger name of moved lines changes with them.

## The steps

Lines and controls are of what moves. "Patches" is the number of test files that patch one of the moved names.

| Step | What moves | Lines | Controls | Patches | Waits for |
|---|---|---|---|---|---|
| 0 | Nothing. The stages get names and times (`build_stages.py`) | - | 12 new | - | #951 |
| 1 | Preview launch and stop, to `preview_jobs.py` | 266 | 0 | 2 | #977 |
| 2 | Changes to an existing product, to `modification_job.py` | 385 | 37 | 4 | - |
| 3 | Money: budget binding, metering, settlement, to `build_billing.py` | 504 | 17 | 3 | - |
| 4 | Readers of evidence, to `build_evidence.py` | 455 | 15 | 1 | #949 |
| 5 | The engine and its gates (`game_engine_for`, `BuildGates`), to `build_engine.py` | 233 | 59 | 0 | #911, #856 |
| 6 | The four failure exits of the build become one function | 123 | 9 | - | 3, 4 |
| 7 | The build's own stages, one PR each | about 650 | 75 | - | 6, #938, #942 |

Steps 1 to 5 move about 1,840 lines, half of the file, and do not touch `_run_live_build_job`. Step 1 goes first: it has no
controls and nothing to do with a build, so it tests the method at the lowest risk. Step 3 is money: moved alone, never with another step.

**Step 6** is the first that changes code. The four `except` branches repeat the same settlement and nearly the same evidence, but not
quite. Seen so far: only the cancelled one may carry `escalation`, leaves out the version and returns where the others raise; only the infrastructure
one has `infrastructure`; the picture stage merges its own evidence; that one and the general one carry the plan's; only the general one has
`site_route`, `site_art` and `request_cut`; two of the four leave out the budget binding. Before the change, a test records the exact final write of each branch; after it, the writes must be equal key by key.

**Step 7** turns each stage into a function. The names it assigns are the obstacle: a stage reads what earlier stages assigned, and the failure
exits read whatever was assigned until then. So first one PR introduces a `BuildRun` object that holds the names the exits read, with the code
still in place. Then the stages leave one at a time, from the last to the first, because a late stage is read by the fewest others:

| Order | Stage | Lines today | Controls |
|---|---|---|---|
| 1 | SETTLING | 56 | 8 |
| 2 | SAVING | 130 | 13 |
| 3 | VERIFYING | 69 | 0 |
| 4 | REVIEWING | 14 | 7 |
| 5 | GENERATING (what is installed and restored before the engine runs) | 54 | 13 |
| 6 | PREPARING | 87 | 11 |
| 7 | ASSETS and ASSEMBLING | 136 | 16 |
| 8 | STARTING, PLANNING and INFRASTRUCTURE | 108 | 7 |

VERIFYING has no control on its own lines, so its PR adds some before it moves anything.

## How a step is known to have changed nothing

- **Before the deploy:** `tests/test_build_stages.py` runs the real worker with the real engine and the gates it installs. Its names
  and their order are pinned to the source, so a stage that is lost, doubled or moved fails there. A step that moves a stage has to
  carry that check to the new place.
- **After the deploy:** `scripts/build_timing_report.py` shows each stage's time. A step that moved code should leave the median of its
  stage where it was. Builds are compared only with builds of the same `stage_timing.version`: 2 is step 0, and 1 is #951 alone,
  where PLANNING, ASSETS, GENERATING and VERIFYING also hold the stages that now have a name of their own. The report (E13's) does not separate the two yet. This needs enough builds: with fewer than 20 there is no P95, and a handful of builds shows only a gross change.

## Not in this plan

- The repair loop (`autonomous_core.py`) and the web file (`investor_app.py`, 5,515 lines). Each needs a plan of its own.
- Running stages in parallel, or skipping one. That is a change of behaviour and comes after the split, with measurements.
- Changes to an existing product have no stage times yet (#951 says so). Step 2 only moves that code.
