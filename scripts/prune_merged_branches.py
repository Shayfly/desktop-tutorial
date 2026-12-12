"""Delete branches whose pull request is already merged (owner's request, 2026-12-12). Manual workflow only:
.github/workflows/prune-merged-branches.yml, docs/ops/prune-merged-branches.md.

A branch is selected ONLY IF every one of these holds (select()):
  * it is not the default branch, not main/master, and not protected;
  * a merged pull request INTO THE DEFAULT BRANCH, from THIS repository (not a fork), has it as head;
  * its tip holds nothing that main lacks: the tip SHA is the head SHA of such a merged pull request, or the tip is
    contained in the default branch (compare default...tip is identical or behind). Otherwise it is reported as
    "has commits not in main" and kept;
  * no open pull request has it as head (a fork's too) or as base;
  * its tip commit is older than MIN_AGE_DAYS.
A branch with a closed-unmerged pull request only, a pull request merged into another branch only, or no pull request is
never selected: it needs the owner's eyes. This is stricter than branch-cleanup.yml (contained in main, or merged at this
exact tip) in one way: a merged pull request is also required.
Calls are spent lazily: tip dates and compares are fetched only until `limit` branches are confirmed (name order).

Mode (parse_inputs): confirm '' = dry run (nothing is deleted, the list is printed); confirm 'delete' = delete at most
`limit` branches. Any other confirm, or a limit outside 1..MAX_LIMIT, raises: no silent default.
Deleting (run): one branch at a time; the tip SHA is read again right before the delete and a branch that moved since the
selection is skipped and reported; an open pull request that appeared meanwhile skips it too; the first unexpected
answer stops the run with a non-zero exit. Every selected branch is written with its SHA first, so any deleted branch
can be recreated:  git push origin <sha>:refs/heads/<branch>

  python scripts/prune_merged_branches.py --out DIR     # env: GITHUB_REPOSITORY, GH_TOKEN, INPUT_CONFIRM, INPUT_LIMIT
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

MIN_AGE_DAYS = 7
MAX_LIMIT = 200
DEFAULT_LIMIT = 100
MAX_PAGES = 100                       # bounded: 10,000 items of one list, more is an error, never a silent cut
NEVER = frozenset({'main', 'master'})
CONFIRM_WORD = 'delete'


def parse_inputs(confirm: str | None, limit: str | int | None) -> tuple[bool, int]:
    """(delete?, limit). '' / None = dry run; exactly 'delete' = delete; anything else raises."""
    confirm = '' if confirm is None else confirm
    if confirm not in ('', CONFIRM_WORD):
        raise ValueError(f'confirm must be empty (dry run) or exactly {CONFIRM_WORD!r}, got {confirm!r}')
    text = str(DEFAULT_LIMIT if limit in (None, '') else limit)
    if not text.isdigit() or not 1 <= int(text) <= MAX_LIMIT:
        raise ValueError(f'limit must be an integer from 1 to {MAX_LIMIT}, got {limit!r}')
    return confirm == CONFIRM_WORD, int(text)


def _head_repo(pr: dict) -> str:
    return ((pr.get('head') or {}).get('repo') or {}).get('full_name', '').lower()


def _parse_date(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))


def select(branches: list[dict], prs: list[dict], default: str, repo: str, now: datetime.datetime, commit_date,
           in_default, limit: int | None = None) -> tuple[list[dict], list[dict]]:
    """(selected, skipped). selected: the branches that may be deleted, in name order, at most `limit` (None = all).
    skipped: merged branches kept because their tip has commits main lacks, with the SHA. `commit_date(sha)` gives the
    tip's ISO date, `in_default(sha)` says whether the tip is contained in the default branch; each is called only for
    a branch that passed every cheaper test, and the walk stops once `limit` branches are selected."""
    repo = repo.lower()
    open_heads = {p['head']['ref'] for p in prs if p.get('state') == 'open'}
    open_bases = {p['base']['ref'] for p in prs if p.get('state') == 'open'}
    merged: dict[str, dict[str, int]] = collections.defaultdict(dict)       # ref -> {head sha: PR number}
    for p in prs:
        if (p.get('state') == 'closed' and p.get('merged_at') and p['base']['ref'] == default
                and _head_repo(p) == repo):
            merged[p['head']['ref']][p['head']['sha']] = p['number']
    cutoff = now - datetime.timedelta(days=MIN_AGE_DAYS)
    out, skipped = [], []
    for b in sorted(branches, key=lambda x: x['name']):
        if limit is not None and len(out) >= limit:
            break
        name, sha = b['name'], b['commit']['sha']
        if name == default or name in NEVER or b.get('protected'):
            continue
        if name not in merged or name in open_heads or name in open_bases:
            continue
        if sha not in merged[name] and not in_default(sha):
            skipped.append({'branch': name, 'sha': sha, 'pr_numbers': sorted(merged[name].values()),
                            'result': 'skipped: has commits not in main'})
            continue
        date = commit_date(sha)
        if _parse_date(date) > cutoff:
            continue
        out.append({'branch': name, 'sha': sha, 'pr_numbers': sorted(merged[name].values()), 'last_commit_date': date})
    return out, skipped


def count_by_prefix(selected: list[dict]) -> dict[str, int]:
    counts = collections.Counter(r['branch'].split('/', 1)[0] if '/' in r['branch'] else '(no prefix)' for r in selected)
    return dict(sorted(counts.items()))


def _ref_path(branch: str) -> str:
    return urllib.parse.quote(branch, safe='/')


class PruneError(RuntimeError):
    """An answer the run did not expect: the run stops here."""


def _open_prs(api, repo: str, query: str, what: str) -> list:
    status, opened = api('GET', f'/repos/{repo}/pulls?state=open&per_page=1&{query}')
    if status != 200:
        raise PruneError(f'GET open PRs {what}: HTTP {status}')
    return opened


def run(selected: list[dict], delete: bool, limit: int, repo: str, api, on_result=None) -> list[dict]:
    """Dry run: []. Delete: one result per branch tried, in order, each handed to on_result(row) the moment it is known
    (so a crash leaves a record); raises PruneError on the first unexpected answer (the results so far are on the
    exception as .results). api(method, path) -> (status, data). The SHA re-read and the DELETE are two calls: GitHub's
    REST API has no conditional delete, so a push between them is not caught (the artifact keeps the selected SHA)."""
    if not delete:
        return []
    results: list[dict] = []

    def record(row, text):
        results.append({**row, 'result': text})
        if on_result:
            on_result(results[-1])

    owner = repo.split('/')[0]
    try:
        for row in selected[:limit]:
            name = row['branch']
            status, ref = api('GET', f'/repos/{repo}/git/ref/heads/{_ref_path(name)}')
            if status == 404:
                record(row, 'skipped: branch already gone')
                continue
            if status != 200:
                raise PruneError(f'GET ref {name}: HTTP {status}')
            now_sha = (ref.get('object') or {}).get('sha')
            if now_sha != row['sha']:
                record(row, f'skipped: tip moved {row["sha"]} -> {now_sha}')
                continue
            if (_open_prs(api, repo, 'head=' + urllib.parse.quote(f'{owner}:{name}'), f'of {name}')
                    or _open_prs(api, repo, 'base=' + urllib.parse.quote(name, safe=''), f'based on {name}')):
                record(row, 'skipped: an open pull request appeared')
                continue
            status, _ = api('DELETE', f'/repos/{repo}/git/refs/heads/{_ref_path(name)}')
            if status != 204:
                raise PruneError(f'DELETE {name}: HTTP {status}')
            record(row, 'deleted')
    except PruneError as e:
        e.results = results
        raise
    return results


def _api_factory(token: str):
    def api(method: str, path: str):
        req = urllib.request.Request('https://api.github.com' + path, method=method,
                                     headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                                              'X-GitHub-Api-Version': '2022-11-28'})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            return e.code, None
        except (urllib.error.URLError, OSError, ValueError) as e:          # a dropped connection or a bad body: stop loudly
            raise PruneError(f'{method} {path}: {type(e).__name__}: {e}') from e
    return api


def all_pages(api, path: str) -> list[dict]:
    out, sep = [], '&' if '?' in path else '?'
    for page in range(1, MAX_PAGES + 1):
        status, batch = api('GET', f'{path}{sep}per_page=100&page={page}')
        if status != 200 or not isinstance(batch, list):
            raise PruneError(f'GET {path} page {page}: HTTP {status}')
        out += batch
        if len(batch) < 100:
            return out
    raise PruneError(f'{path}: more than {MAX_PAGES * 100} items')


def tip_date(api, repo: str):
    def get(sha: str) -> str:
        status, data = api('GET', f'/repos/{repo}/commits/{sha}')
        if status != 200:
            raise PruneError(f'GET commit {sha}: HTTP {status}')
        c = data['commit']
        return max(c['committer']['date'], c['author']['date'], key=_parse_date)   # a rebase moves only the committer date
    return get


def contained_in_default(api, repo: str, default: str):
    def get(sha: str) -> bool:
        status, data = api('GET', f'/repos/{repo}/compare/{urllib.parse.quote(default, safe="")}...{sha}')
        if status != 200:
            raise PruneError(f'GET compare {default}...{sha}: HTTP {status}')
        return data.get('status') in ('identical', 'behind')
    return get


def table(rows, kind: str) -> list[str]:
    head = ['| branch | sha | PRs | ' + ('last commit |' if kind == 'selected' else 'result |'), '|---|---|---|---|']
    return head + [f'| `{r["branch"]}` | `{r["sha"]}` | {", ".join("#%d" % n for n in r["pr_numbers"])} | '
                   f'{r["last_commit_date"] if kind == "selected" else r["result"]} |' for r in rows]


def selected_summary(selected, skipped, delete, limit, default) -> str:
    lines = [f'## prune merged branches - {"DELETE" if delete else "DRY RUN"}', '',
             f'- selected: {len(selected)} (default branch {default}; limit {limit}; the walk stops at the limit)']
    lines += [f'  - {prefix}: {n}' for prefix, n in count_by_prefix(selected).items()]
    lines += [f'- kept, has commits not in {default}: {len(skipped)}', ''] + table(selected, 'selected')
    if skipped:
        lines += ['', f'### kept: has commits not in {default}', ''] + table(skipped, 'skipped')
    lines += ['', 'Recreate a deleted branch: `git push origin <sha>:refs/heads/<branch>` (full SHAs in the artifact).']
    return '\n'.join(lines) + '\n'


def results_summary(results) -> str:
    done = collections.Counter(r['result'].split(':')[0] for r in results)
    return ('\n## results\n\n- tried ' + str(len(results)) + ': ' + ', '.join(f'{k} {v}' for k, v in sorted(done.items()))
            + '\n\n' + '\n'.join(table(results, 'results')) + '\n')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True, help='directory for selected.json, results.jsonl and results.json')
    args = ap.parse_args(argv)
    delete, limit = parse_inputs(os.environ.get('INPUT_CONFIRM'), os.environ.get('INPUT_LIMIT'))
    repo = os.environ['GITHUB_REPOSITORY']
    api = _api_factory(os.environ['GH_TOKEN'])
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    summary_path = os.environ.get('GITHUB_STEP_SUMMARY')

    def to_summary(text):
        if summary_path:
            with open(summary_path, 'a', encoding='utf-8') as f:
                f.write(text)

    results, error = [], None
    try:
        status, info = api('GET', f'/repos/{repo}')
        if status != 200:
            raise PruneError(f'GET repo: HTTP {status}')
        default = info['default_branch']
        branches = all_pages(api, f'/repos/{repo}/branches')
        prs = all_pages(api, f'/repos/{repo}/pulls?state=all')
        selected, skipped = select(branches, prs, default, repo, datetime.datetime.now(datetime.timezone.utc),
                                   tip_date(api, repo), contained_in_default(api, repo, default), limit)
        (out / 'selected.json').write_text(json.dumps(selected, indent=1) + '\n', encoding='utf-8')   # before any delete
        (out / 'skipped.json').write_text(json.dumps(skipped, indent=1) + '\n', encoding='utf-8')
        to_summary(selected_summary(selected, skipped, delete, limit, default))      # before any delete
        print(f'::notice title=prune {"delete" if delete else "dry run"}::{len(branches)} branches, {len(prs)} PRs, '
              f'{len(selected)} selected {count_by_prefix(selected)}, {len(skipped)} kept (commits not in {default})')
        with open(out / 'results.jsonl', 'a', encoding='utf-8') as log:
            def on_result(row):
                log.write(json.dumps(row) + '\n')
                log.flush()
                os.fsync(log.fileno())
                print(f'::notice title=prune {row["result"].split(":")[0]}::{row["branch"]} {row["sha"]} {row["result"]}', flush=True)
            results = run(selected, delete, limit, repo, api, on_result)
    except PruneError as e:
        results, error = getattr(e, 'results', results), e
    (out / 'results.json').write_text(json.dumps(results, indent=1) + '\n', encoding='utf-8')
    if delete:
        to_summary(results_summary(results))
    if error:
        print(f'::error title=prune stopped::{error}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
