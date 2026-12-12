# Prune merged branches (2026-12-12)

The repository had 721 remote branches; 517 have a merged pull request (their work is in main). GitHub's web page deletes
one branch at a time, so a manual workflow does it on GitHub's side: `.github/workflows/prune-merged-branches.yml`,
logic in `scripts/prune_merged_branches.py`, tests in `tests/test_prune_merged_branches.py`.

## What it deletes

A branch, and only if all of these hold:

- it is not the default branch, not `main` or `master`, and not protected;
- a pull request from this repository (not a fork) has it as head and is merged;
- no open pull request has it as head or as base;
- its tip commit is older than 7 days.

It never touches a branch with only a closed-unmerged pull request, or with no pull request: those need a person's eyes.
Another existing workflow, `branch-cleanup.yml`, selects by a different rule (contained in main); the two do not share code.

## Dry run first

Actions, "prune merged branches", Run workflow, leave `confirm` empty, Run. Nothing is deleted. The run summary shows the
count by prefix and the table (branch, SHA, PR numbers, last commit); the artifact `prune-merged-branches-<run id>` holds
`selected.json`, the same list as JSON `[{branch, sha, pr_numbers, last_commit_date}]`.

## Deleting

Run again with `confirm` = `delete` (exactly; any other text is an error) and `limit` (1 to 200, default 100). It deletes
at most `limit` branches, one at a time, in name order. Just before each delete it re-reads the branch's SHA and checks for
a new open pull request; a branch that moved or got a pull request is skipped and reported. The first unexpected answer
from GitHub stops the run with a failure. Run again until the dry run lists nothing.

## Restoring a branch

Find the branch in `selected.json` (or `results.json`, which says what happened to each one) and run:

```
git push origin <sha>:refs/heads/<branch>
```

The artifact is kept 90 days. Commits of a deleted branch stay reachable by SHA on GitHub for a while, but the artifact is
the record to rely on.
