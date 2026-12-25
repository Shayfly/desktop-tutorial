# Quality routing: refused work goes to a stronger model (OMNI_QUALITY_ROUTING)

Track E04. **Off by default; the owner decides whether to turn it on.** No provider, default model, price or schema changes. With the flag off, or unset, every call routes exactly as before.

## What it does when it is on

When a check fails, or the reviewer sends the work back, the build enters a repair round. That round's repair goes first to an approved model **stronger than the ones whose work was refused**:

1. measured catalog models of a higher quality than the refused writer, in the order the router already gives them (after Gemini Flash: Sonnet, then GPT Sol);
2. then Claude Opus 5.5, **only in the heavy and extreme cost classes**. The light, standard and advanced classes have a price ceiling per model that bars it, and the flag does not lift it: there, the ladder ends at the strongest model the class admits;
3. then the usual models, as the fallback.

Work of Opus itself stays with Opus: nothing approved is above it. The decision holds for the whole round, pre-check fixes included. The attempt record says why (`quality routing: repair round 1, the work of ... was refused; ...`), so the model quality report can compare before and after.

In heavy and extreme builds Sonnet usually writes the code, so there **most repairs go to Opus from round 1**. In the lower classes little changes.

**What `on` approves.** Opus is approved today for the architecture and for the code of `complex` builds, and `task_policy` keeps it out of repairs. Turning the flag on is a new approval by the owner: Opus for repairs in heavy and extreme builds.

## What it does not touch

- The owner's own builds while his stage plan is on: the plan decides them. So **turning the flag on affects customers' builds, not his**.
- Architecture, first code, review, conversation; a repair before the first check.
- Changes to a finished product: that engine names no round. Not covered in this version.
- Budgets and limits. The build's money ceiling, the call limit, provider health and the cost class still decide. Before Opus is asked, the price of the usual model's own repair is set aside, because a call that times out keeps its whole reservation. It stays set aside through Opus's retries and the continuations of a cut answer. Opus gets a shorter answer when the rest does not cover a full one (at least 6,000 tokens), and is skipped when it does not cover that.
- A model whose answer the build rejected (unusable code) is not counted as the writer.
- A new worker that continues a build does not know who wrote it: round 1 routes as before, from round 2 it goes up.

## Cost: an ESTIMATE

Source: production totals 2026-11-17 to 12-01 in `docs/ENTERPRISE_BASELINE_2026-12-01_HE.md` (30 builds, 8 ready, 611 calls, $15.39; repairs $9.89 in 419 calls). Assumption: the same number of tokens and rounds. Opus costs twice Sonnet per token.

| Case | Extra on the $15.39 | Per build (30) |
|---|---|---|
| Only the repairs Sonnet made ($7.09) move to Opus | +$7.09 (+46%) | +$0.24 |
| Every repair of every model moves to Opus | +$23.92 (+155%) | +$0.80 |

Both rows are upper bounds: they move the repairs of every class, and only heavy and extreme ones can move. The source does not split the repairs by class, so the real share is not known.

One Sonnet repair call cost $0.039 on average; the same tokens on Opus are $0.078.

**It pays for itself only if Opus needs half the repair calls Sonnet needs.** Nobody has measured that. What could make the estimate wrong:

- the window includes the owner's builds, which the flag does not touch;
- Opus may think longer and use more output tokens: one owner build ended with 128,000 output tokens and no code (bld_21b7922e). Here an Opus repair is authorized at what the call asked for (32,000 tokens, at most $0.64 of output; the content-site route asks for 64,000, at most $1.28);
- more builds that end ready would lower the cost per **finished** product even if each build costs more. That is the number to watch.

## How to decide

1. Read the baseline in the model quality report (its own pull request, `claude/e04-model-report`): repair pass rate, and cost per product that passed, by writer.
2. If the owner approves, set `OMNI_QUALITY_ROUTING=on` in `WORKER_ENV_OVERRIDES` and redeploy. A wrong value stops the worker at start.
3. Compare the same rows after enough customer builds. To undo: `off` and redeploy.

Two variants, not built: go up only from round 2, so Sonnet gets one more try (cheaper); or lift the class ceiling for repairs, so that the lower classes reach Opus too (dearer, and it changes the owner's price rule).
