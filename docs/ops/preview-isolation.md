# Preview isolation (72)

Signed by Michael 2026-11-11.

| Resource | Production | Preview |
|---|---|---|
| Database | 148ai-db-v2 `main` (`OMNI_DATABASE_URL`) | its own Neon branch `preview/<git branch>` (`DB2_DATABASE_URL`), created **schema-only** (no customer rows, warehouse 110, 2026-11-29) by `neon-preview-branches.yml`; no branch → no database, never Production (#313) |
| Build queue | Redis (`OMNI_REDIS_URL`) + the Oracle worker | the table `preview_build_queue` in the preview's own branch + `omni_prod.preview_queue_worker` when `OMNI_PREVIEW_TABLE_QUEUE=on` (warehouse 82, 2026-11-29); otherwise **none**: a build is closed at once as `preview_no_build_queue` — the customer reads "הבנייה לא רצה בגרסה הזאת — זו גרסת בדיקה בלי תור בנייה. הקרדיטים הוחזרו." — an environment outcome, not a product failure; credits released; `environment` recorded on the job |
| Branch hygiene | — | the daily run of `neon-preview-branches.yml` lists preview branches older than 24 h with no open PR, and deletes them (at most 50 per step) only when the repository variable `NEON_PRUNE_APPLY` is `true` (never main, backup* or protected branches; nothing if the open-PR list is empty or names none of the preview branches; red if a delete fails); alert over 50 (#314). Delete-on-close and schema-only creation run on `pull_request_target`, which GitHub blocks on this public repository since 2026-12-02 |

## What the Preview smoke covers — and what it does NOT

`deployment-verify` on a Preview checks identity (SHA), schema, register → project → conversation → persistence → memory, anonymous denial and cross-user isolation — against the preview's own database.

**The Preview smoke does NOT cover the builder.** No build runs on a Preview until warehouse item 82 exists. A builder regression (e.g. the stub-UI placeholder of 2026-11-10) is caught only by a build on Production / the founder runs, not by the Preview smoke.

## Released 2026-11-29 (the owner: "מאשר לפי ההמלצות שלך"; WAREHOUSE.md, section of 2026-11-29)

- **82** — built: migration 052 (`preview_build_queue`) + `omni_prod/preview_queue_worker.py`. Not applied to Production by the PR; the main session applies it after a backup. Needs a live Preview build to count as verified.
- **110** — built: preview branches are created `schema-only` and bootstrapped; any preview branch with `init_source` other than `schema-only` is a red daily run. Needs one live Preview deployment to see whether the Neon–Vercel integration reuses the branch the workflow created.
