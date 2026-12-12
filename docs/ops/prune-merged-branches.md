# Prune merged branches (2026-12-12)

The repository has about 720 remote branches; about 505 of them have a pull request merged into main whose head is the
branch's tip, or a tip that main already contains. GitHub's web page deletes one branch at a time, so a manual workflow does
it on GitHub's side: `.github/workflows/prune-merged-branches.yml`, logic in `scripts/prune_merged_branches.py`, tests in
`tests/test_prune_merged_branches.py`, mutants in `tests/negative_controls/prune_merged_branches.json`.

## What it deletes

A branch, and only if all of these hold:

- it is not the default branch, not `main` or `master`, and not protected;
- a pull request from this repository (not a fork), merged INTO THE DEFAULT BRANCH, has it as head;
- its tip holds nothing main lacks: the tip SHA is the head SHA of such a merged pull request, or the tip is contained in main
  (`compare main...tip` says identical or behind). Otherwise it is kept and listed as "has commits not in main" with its SHA
  (today two branches: `docs/company-operating-map-20261024`, `ci/v24-report`);
- no open pull request has it as head (a fork's too) or as base;
- its tip commit (the later of author and committer date) is older than 7 days.

It never touches a branch with only a closed-unmerged pull request, only a pull request merged into another branch (for
example `milestone/pre-staging-2026-10-05`), or no pull request: those need a person's eyes.

## Difference from `branch-cleanup.yml`

`branch-cleanup.yml` (owner-initiated, 2026-10-27) selects a branch that is contained in main, OR whose merged pull request
(into main) has exactly this tip; it has no age rule, no limit, no SHA re-check and does not stop at the first error. This
workflow takes the same two tests for the tip (and additionally requires a merged pull request into main, an age of 7 days, a
limit, a re-check and a stop on error). It is therefore not looser than the old one on what may be deleted. Two deletion
workflows is more than one; retiring `branch-cleanup.yml` is an open item for the owner and is not done here.

## Dry run first

Actions, "prune merged branches", Run workflow, leave `confirm` empty, Run. Nothing is deleted. The run summary shows the
count by prefix, the selected table (branch, SHA, PR numbers, last commit) and the kept table. The artifact
`prune-merged-branches-<run id>` holds `selected.json` (`[{branch, sha, pr_numbers, last_commit_date}]`), `skipped.json`
and, in a delete run, `results.jsonl` (one line per branch, written as it happens) and `results.json`.

The walk goes in name order and stops once `limit` branches are selected, so a dry run with `limit` 100 lists the first 100
that a delete run with `limit` 100 would take.

## Deleting

Run again with `confirm` = `delete` (exactly; any other text is an error) and `limit` (1 to 200, default 100). It deletes
at most `limit` branches, one at a time. Just before each delete it re-reads the branch's SHA and checks for an open pull
request with the branch as head or as base; a branch that moved or got a pull request is skipped and reported. The re-read
and the DELETE are two calls (GitHub's REST API has no conditional delete), so a push in between is not caught; the
selected SHA is in the artifact. The first unexpected answer from GitHub, or a dropped connection, stops the run with a
failure; the selected table is already in the summary and every finished branch is already in `results.jsonl`.
Run again until the dry run lists nothing.

## API budget

`GITHUB_TOKEN` allows about 1000 REST calls per hour per repository, shared with all workflows. Counts (measured on the
live lists of 2026-12-12: 724 branches, 661 pull requests):

- reading the lists: about 16 calls (1 + 8 pages of branches + 7 of pull requests);
- per selected branch: 1 call for the tip date, plus 1 compare call only when the tip is not a merged PR's head (3 of 505 today);
- dry run with limit 100: about 120 calls; with limit 200: about 220;
- delete, per branch: 4 more calls (re-read, open PR as head, open PR as base, DELETE): limit 100 is about 520 calls, limit 200
  about 1020, which can exhaust the hour. Use limit 100 and wait before the next run.

## Restoring a branch

Find the branch in `selected.json` (or `results.jsonl`, which says what happened to each one) and run:

```
git push origin <sha>:refs/heads/<branch>
```

The artifact is kept 90 days. Commits of a deleted branch stay reachable by SHA on GitHub for a while, but the artifact is
the record to rely on.
