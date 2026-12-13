"""No repository secret meets branch-controlled code (warehouse #323, released by the owner 2026-12-11).

GitHub runs some events AT THE BRANCH'S COMMIT: the workflow file and every script it calls are the branch's, not
main's. A job on such an event that references a repository secret hands that secret to whoever pushed the branch.
Until 2026-12-11 deployment-verify.yml did exactly that on `deployment_status` with NEON_API_KEY (line 56) and
VERCEL_AUTOMATION_BYPASS_SECRET (line 70); the secret part now runs from main in deployment-verify-main.yml.

Classification of a job (review of #722, F1-F2; review 3, S1). It is fail closed for events and for `actions/checkout`
steps read one job at a time; for everything else it catches THESE PATTERNS, not every possible way (a script can always
fetch code in a way no pattern names; review 5 of #722, S1: see the residual below):
  * an event is safe only if GitHub runs it from the default branch (DEFAULT_BRANCH_EVENTS, from GitHub's table of
    GITHUB_SHA/GITHUB_REF per event), or push limited to main, or it is in ALLOWED_EVENTS with its reason. Every other
    event -- pull_request, pull_request_review(_comment), merge_group, create, deployment, deployment_status, release,
    registry_package, push to another branch or a tag, and any event this list does not know -- is branch-controlled;
  * on any event, a job that may put code other than main's on disk (review 2 of #722: fail closed): an
    actions/checkout of any ref that is not main by name (SAFE_REFS) or of another repository, unless REF_EXCEPTIONS
    names that file, job and ref with a reason; a git checkout/switch/reset/worktree add/read-tree/restore/archive/
    merge/pull/rebase/cherry-pick whose target is not main by name; any git am/apply; a fetch of a pull/ refspec;
    FETCH_HEAD or gh pr checkout; a tarball/zipball/codeload download, pip install git+, npm install github:, docker
    build of a GitHub URL; a reusable-workflow job given a non-literal input; an artifact of another run.
Declared residual (review 4 of #722, F2 and F3; a design decision, not an oversight): for commands in `run:` this is a
list of patterns, and every review round found new indirect shapes. Known shapes it does NOT read: re-pointing the name
main inside the job (`git fetch origin "$H:refs/remotes/origin/main" --force`, `git branch -f main "$H"`,
`git update-ref refs/heads/main "$H"`, `git remote set-url origin <fork>`); `pipx run --spec git+...`, `npx github:...`;
an option value after a space that is not a ref (`-b "$B"` of another verb); python or github-script calls of git,
`| xargs git`, `git show | bash`, `| patch`, docker:// actions. The real protection is a GitHub Environment restricted to
main that holds the secrets (owner action, issue #323); this guard only catches the common mistakes.
Review 5 of #722 (S1, S2), also NOT read: a checkout through a differently spelled or third-party action, a local composite
action given the head ref, `gh co` (a default alias of `gh pr checkout`), `gh api .../contents/...?ref=$H | bash`, a
`container:` image tagged by the head, `svn export`; shapes across jobs (a secretless job checks out the head and uploads
an artifact, a job with a secret downloads it; an `actions/cache` written by such a job). The two exception lists
(LEGACY_BRANCH_PUSH, REF_EXCEPTIONS) are read from the branch under test: changing an entry needs a signed deletion
declaration, ADDING an entry needs none, so the lists are bound to the owner's approval by review, not by code.
Not covered, said openly: workflow_dispatch runs the YAML of whatever ref the dispatcher picks, and any pusher can add a
new workflow on a branch. Only a GitHub Environment restricted to main holding the secrets closes those (owner action,
issue #323); no file on main can.
"""
from __future__ import annotations

import pathlib
import re
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github' / 'workflows'

# GitHub's table (events-that-trigger-workflows): GITHUB_REF is the default branch (pull_request_target: the base branch)
DEFAULT_BRANCH_EVENTS = {'branch_protection_rule', 'check_run', 'check_suite', 'delete', 'discussion', 'discussion_comment',
                         'fork', 'gollum', 'issue_comment', 'issues', 'label', 'milestone', 'page_build', 'public',
                         'pull_request_target', 'repository_dispatch', 'schedule', 'status', 'watch', 'workflow_run'}
# Allowed with a reason, not because they are safe: what the reason says is the residual of #323.
ALLOWED_EVENTS = {
    'workflow_dispatch': 'needs write access and runs the chosen ref; closed only by a main-only environment (#323)',
    'workflow_call': 'the secrets are what the calling workflow passes; the caller is classified on its own events',
}
EXPR = re.compile(r'\$\{\{(.*?)\}\}', re.S)
SECRET = re.compile(r'\bsecrets\s*(\.\s*([A-Za-z_][A-Za-z0-9_]*)|\[)|toJSON\(\s*secrets\s*\)', re.I)

# Known, named exceptions. Each is a push trigger on a legacy branch; for a push GitHub runs the PUSHED branch's own copy
# of the file, so main's copy neither opens nor closes it. Listed so a new one fails, and so this one is not forgotten:
# the owner decides whether the branch is deleted or the secrets move to an environment (issue #323).
# The exemption is bound to the file AND its exact branch list (review 4 of #722, F1): the same file pushing on '**' or
# on every branch is a new exposure and fails.
LEGACY_BRANCH_PUSH = {
    'internal-entitlement.yml': (['milestone/pre-staging-2026-10-05'],
                                 'push on milestone/pre-staging-2026-10-05 (October pre-staging milestone)'),
}


def _load(path: pathlib.Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


def _events(wf: dict) -> dict:
    on = wf.get(True, wf.get('on'))          # PyYAML reads the bare key `on` as True
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {e: None for e in on}
    return dict(on or {})


def secrets_in(node) -> set[str]:
    """Repository secrets a YAML node references, GITHUB_TOKEN excluded; '*' for all of them."""
    found: set[str] = set()
    text = yaml.safe_dump(node, sort_keys=False)
    if re.search(r'^\s*secrets:\s*inherit\s*$', text, re.M):
        found.add('*')
    for expr in EXPR.findall(text):
        for m in SECRET.finditer(expr):
            name = m.group(2)
            if name is None:
                found.add('*')
            elif name.upper() != 'GITHUB_TOKEN':
                found.add(name)
    return found


def _push_is_branch_controlled(push) -> bool:
    if not isinstance(push, dict):
        return True                                   # bare `push`: every branch and tag
    if push.get('tags') or push.get('tags-ignore') or push.get('branches-ignore'):
        return True
    branches = push.get('branches')
    return branches is None or any(b != 'main' for b in branches)


# Refs a checkout may name in a job that holds a secret (review 2 of #722, F1: fail closed). Anything else -- a step
# output, an env value, an input, a head expression -- is the head unless the exception below names it.
SAFE_REFS = {'', 'main', 'refs/heads/main', '${{ github.event.repository.default_branch }}', '${{ github.sha }}',
             '${{ github.ref }}'}
SAFE_GIT_TARGETS = {'main', 'origin/main', 'refs/heads/main'}
# Named exceptions: a non-literal ref in a secret-holding job of a workflow whose events are all default-branch or
# allow-listed; each must still exist (tested), and a new one fails.
# The owner approved these three on 2026-12-12 (evening, relayed by the main session for PR #722): "3 לאשר".
REF_EXCEPTIONS = {
    ('auto-repair.yml', 'agent', '${{ needs.pick.outputs.sha }}'):
        'pick resolves the sha of main on schedule/dispatch (CLAUDE.md section 4); the agent job never pushes',
    ('deploy-worker.yml', 'deploy', '${{ github.event.inputs.deploy_ref || github.ref_name }}'):
        'push to main gives main; dispatch takes a ref typed by a writer (the workflow_dispatch residual, #323)',
    ('migrate-target.yml', 'migrate', '${{ inputs.ref }}'):
        'workflow_dispatch only, a ref typed by a writer (the workflow_dispatch residual, #323)',
}
GIT_TREE = re.compile(r'\bgit\s+((?:-c\s+\S+\s+|-C\s+\S+\s+|--?[\w-]+(?:=\S+)?\s+)*)'
                      r'(checkout|switch|reset|worktree\s+add|read-tree|restore|archive|merge|pull|rebase|cherry-pick'
                      r'|am|apply)\b([^\n;&|)]*)')
# Code that arrives other than by git checkout (review 3 of #722, S1): always counted in a secret-holding job.
REMOTE_CODE = re.compile(r'\bgit\s+(?:-\S+\s+)*fetch\b[^\n;&|]*\bpull/|\b(tarball|zipball)\b|codeload\.github\.com'
                         r'|\bpip3?\s+install\b[^\n;&|]*git\+|\bnpm\s+(?:install|i|add)\b[^\n;&|]*github:'
                         r'|\bdocker\s+(?:buildx\s+)?build\b[^\n;&|]*https://github\.com'
                         r'|\bgit\s+(?:-\S+\s+)*clone\b|\bgh\s+repo\s+clone\b'      # review 4 of #722, F3 (the two cheap ones)
                         r'|github\.com/\S*/archive/|raw\.githubusercontent\.com')


def _git_targets_are_main(args: str, verb: str = '') -> bool:
    """The words of one git command before a bare `--` that are not options; True only if every one is main by name.
    An option's value (`--source X`) is a word too, so it must be main as well. `git pull origin main` names the remote
    first; am and apply take a patch, never main, so they never pass."""
    if verb in ('am', 'apply'):
        return False
    words = []
    for token in args.split():
        if token == '--':
            break                                      # after it: paths, not a ref
        if not token.startswith('-'):
            words.append(token.strip('"\''))
        elif '=' in token:
            words.append(token.split('=', 1)[1].strip('"\''))
    if verb == 'pull' and words[:1] == ['origin']:
        words = words[1:]
    return all(w in SAFE_GIT_TARGETS for w in words)


def _checks_out_head(job: dict, file: str = '', name: str = '') -> str | None:
    """Why the job may put code other than main's on disk, or None. Fail closed: a checkout of any ref that is not
    main by name, any git command that switches or extracts a tree to a target that is not main by name, a reusable
    workflow given a non-literal input, and an artifact of another run all count."""
    if 'uses' in job:                                  # a reusable-workflow job: its inputs choose what it runs
        for k, v in (job.get('with') or {}).items():
            if '${{' in str(v) and str(v).strip() not in SAFE_REFS:
                return f'reusable workflow given {k}={v}'
    for step in job.get('steps') or []:
        uses = str(step.get('uses') or '')
        w = step.get('with') or {}
        if uses.startswith('actions/checkout'):
            ref = str(w.get('ref') or '').strip()
            repo = str(w.get('repository') or '${{ github.repository }}').strip()
            if repo != '${{ github.repository }}':
                return f'checks out repository {repo}'
            if ref not in SAFE_REFS and (file, name, ref) not in REF_EXCEPTIONS:
                return f'checks out ref {ref}'
        if '${{' in uses:
            return f'runs an action chosen at run time: {uses[:60]}'
        if uses.startswith('actions/download-artifact') and {'run-id', 'run_id', 'github-token'} & set(w):
            return 'downloads an artifact of another run'
        run = re.sub(r'\\\n\s*', ' ', str(step.get('run') or ''))       # a shell line continuation joins its line
        if re.search(r'gh\s+run\s+download', run):
            return 'downloads an artifact of another run'
        if re.search(r'gh\s+pr\s+checkout', run) or 'FETCH_HEAD' in run:
            return 'checks out a fetched head'
        remote = REMOTE_CODE.search(run)
        if remote:
            return f'fetches code from outside main: {remote.group(0)[:60]}'
        for m in GIT_TREE.finditer(run):
            if not _git_targets_are_main(m.group(3), m.group(2)):
                return f'git {m.group(2)}{m.group(3)[:60]}'
    return None


def _event_reason(event: str, config) -> str | None:
    """None when GitHub runs this event from main; otherwise why it is branch-controlled (unknown events included)."""
    if event in DEFAULT_BRANCH_EVENTS or event in ALLOWED_EVENTS:
        return None
    if event == 'push':
        return 'push to a branch other than main' if _push_is_branch_controlled(config) else None
    return f'{event} runs at a commit the branch controls (or is not a known default-branch event)'


def branch_controlled_secret_jobs(path: pathlib.Path) -> list[str]:
    """'<file>:<job> <why> -> <secrets>' for every job that hands a repository secret to branch-controlled code."""
    wf = _load(path)
    events = _events(wf)
    reasons = sorted(r for r in (_event_reason(str(e), c) for e, c in events.items()) if r)
    top = {k: v for k, v in wf.items() if k not in ('jobs', True, 'on')}
    out = []
    for name, job in (wf.get('jobs') or {}).items():
        why = list(reasons)
        head = _checks_out_head(job, path.name, name)
        if head:
            why.append(f'runs code other than main: {head}')
        secrets = secrets_in(job) | secrets_in(top)
        if why and secrets:
            out.append(f'{path.name}:{name} {"; ".join(why)} -> {sorted(secrets)}')
    return out


def scan_dir(directory: pathlib.Path) -> tuple[set[str], list[str]]:
    """(names of the workflow files read, every hit in them). Every .yml/.yaml file is read; none is skipped here."""
    files = sorted(p for p in directory.iterdir() if p.suffix in ('.yml', '.yaml'))
    names, hits = set(), []
    for f in files:
        names.add(f.name)
        hits += branch_controlled_secret_jobs(f)
    return names, hits


def _legacy_push_only(hit: str, directory: pathlib.Path = WORKFLOWS) -> bool:
    """A hit is exempt only if its file is a named legacy file, its only reason is the legacy push (review 3 of #722,
    S2), AND its push trigger names exactly the recorded branches, with no tag or ignore filter (review 4, F1): a
    legacy file that gains pull_request, a head checkout, `branches: ['**']` or a bare push fails like any other."""
    file, rest = hit.split(':', 1)
    reasons = rest.split(' ', 1)[1].rsplit(' -> ', 1)[0]
    if file not in LEGACY_BRANCH_PUSH or reasons != 'push to a branch other than main':
        return False
    push = _events(_load(directory / file)).get('push')
    return (isinstance(push, dict) and push.get('branches') == LEGACY_BRANCH_PUSH[file][0]
            and not ({'tags', 'tags-ignore', 'branches-ignore'} & set(push)))


class NoSecretMeetsBranchCode(unittest.TestCase):
    def test_no_workflow_hands_a_secret_to_branch_controlled_code(self):
        names, hits = scan_dir(WORKFLOWS)
        self.assertGreater(len(names), 20, 'the workflows were not found')
        bad = [h for h in hits if not _legacy_push_only(h)]
        self.assertEqual(bad, [], 'a repository secret reaches code from the branch that triggered the run')

    def test_the_legacy_exceptions_are_still_exactly_what_they_say(self):
        for name, (_, why) in LEGACY_BRANCH_PUSH.items():
            hits = branch_controlled_secret_jobs(WORKFLOWS / name)
            self.assertTrue(hits, f'{name} no longer needs its exception ({why}); remove it from LEGACY_BRANCH_PUSH')
            self.assertTrue(all(_legacy_push_only(h) for h in hits), hits)

    def test_the_deleted_intake_enable_trigger_stays_deleted(self):
        # owner order 2026-12-13 ("תמחק את הטריגר הישן"): 148ai-prototype-intake-enable.yml ran on a push to
        # codex/148ai-verified-intake-2026-10-12, a branch that no longer exists, on the self-hosted worker with the
        # production secrets. The file is deleted from main, so a branch of that name created from main or a descendant
        # of main no longer carries it. NOT closed: copies on old branches (tip e7c1a0e6 of the deleted branch,
        # origin/Shayfly-patch-1, origin/agent-upgrade/a1-gemini-haiku-20261124 and the branches that contain it), which
        # GitHub would run if a branch of that name were recreated from them; the closure is a ruleset that blocks
        # creating codex/148ai-verified-intake-* (owner action in GitHub settings).
        self.assertFalse((WORKFLOWS / '148ai-prototype-intake-enable.yml').exists())
        self.assertNotIn('148ai-prototype-intake-enable.yml', LEGACY_BRANCH_PUSH)
        # the same job under another file name: nothing may run the scoped override compose file it recreated with
        users = [f.name for f in WORKFLOWS.glob('*.y*ml') if 'docker-compose.prototype-intake.yml' in f.read_text()]
        self.assertEqual(users, [])

    def test_a_legacy_file_that_widens_its_push_is_not_exempt(self):
        # review 4 of #722, F1: the exemption compared only the reason string; '**' or a bare push passed green
        import shutil
        import tempfile
        name = 'internal-entitlement.yml'
        for label, push in (("branches: ['**']", {'branches': ['**']}), ('bare push', None),
                            ('push with paths only', {'paths': ['x']}),
                            ('an extra branch', {'branches': ['milestone/pre-staging-2026-10-05', 'other']}),
                            ('plus tags', {'branches': ['milestone/pre-staging-2026-10-05'], 'tags': ['v*']})):
            with self.subTest(label), tempfile.TemporaryDirectory() as d:
                wf = _load(WORKFLOWS / name)
                key = True if True in wf else 'on'
                wf[key]['push'] = push
                (pathlib.Path(d) / name).write_text(yaml.safe_dump(wf, sort_keys=False))
                hits = branch_controlled_secret_jobs(pathlib.Path(d) / name)
                self.assertTrue(hits)
                self.assertFalse(any(_legacy_push_only(h, pathlib.Path(d)) for h in hits), hits)
        with tempfile.TemporaryDirectory() as d:                 # the unchanged file stays exempt
            shutil.copy(WORKFLOWS / name, d)
            hits = branch_controlled_secret_jobs(pathlib.Path(d) / name)
            self.assertTrue(hits and all(_legacy_push_only(h, pathlib.Path(d)) for h in hits))

    def test_the_detector_catches_the_old_deployment_verify_shape(self):
        # The shape main had until 2026-12-11 (deployment-verify.yml lines 17-75), reduced to what matters.
        old = {'on': {'deployment_status': None}, 'jobs': {'verify': {'steps': [
            {'uses': 'actions/checkout@v5'},
            {'run': 'python tools/preview_db_prepare.py', 'env': {'NEON_API_KEY': '${{ secrets.NEON_API_KEY }}'}},
            {'run': 'python tools/deployment_verify.py',
             'env': {'VERCEL_AUTOMATION_BYPASS_SECRET': '${{ secrets.VERCEL_AUTOMATION_BYPASS_SECRET }}'}}]}}}
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 'old.yml'
            p.write_text(yaml.safe_dump(old))
            hits = branch_controlled_secret_jobs(p)
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("['NEON_API_KEY', 'VERCEL_AUTOMATION_BYPASS_SECRET']", hits[0])

    def _hits(self, wf: dict, name: str = 'probe.yml') -> list[str]:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / name
            p.write_text(yaml.safe_dump(wf))
            return branch_controlled_secret_jobs(p)

    def _job(self, on, steps, secret=True) -> dict:
        env = {'K': '${{ secrets.NEON_API_KEY }}'} if secret else {}
        return {'on': on, 'jobs': {'j': {'env': env, 'steps': steps}}}

    def test_these_patterns_of_running_the_head_are_caught(self):
        # review of #722, F1: each of these puts the PR's or the triggering run's code on disk in a privileged event
        checkout = lambda ref: [{'uses': 'actions/checkout@v5', 'with': {'ref': ref}}, {'run': 'make'}]
        cases = {
            'head_ref': checkout('${{ github.head_ref }}'),
            'merge_commit_sha': checkout('${{ github.event.pull_request.merge_commit_sha }}'),
            'refs/pull merge': checkout('refs/pull/${{ github.event.pull_request.number }}/merge'),
            'head.sha': checkout('${{ github.event.pull_request.head.sha }}'),
            'head repository': [{'uses': 'actions/checkout@v5',
                                 'with': {'repository': '${{ github.event.pull_request.head.repo.full_name }}'}}],
            'workflow_run head_commit': checkout('${{ github.event.workflow_run.head_commit.id }}'),
            'fetch then FETCH_HEAD': [{'run': 'git fetch origin pull/1/head && git checkout FETCH_HEAD'}],
            'fetch of a variable then FETCH_HEAD': [{'run': 'git fetch origin "$REF" && git checkout FETCH_HEAD'}],
            'env indirection': [{'run': 'git checkout "$H"', 'env': {'H': '${{ github.event.workflow_run.head_sha }}'}}],
            'gh pr checkout': [{'run': 'gh pr checkout 1'}],
            'artifact of the triggering run': [
                {'uses': 'actions/download-artifact@v7', 'with': {'run-id': '${{ github.event.workflow_run.id }}'}},
                {'run': 'bash ./out/run.sh'}],
            'gh run download': [{'run': 'gh run download "$ID" && ./run.sh'}],
            # review 3 of #722, S1 (the reviewer's E3, E4, E8-E13, E16, E19 shapes)
            'gh api tarball': [{'run': 'gh api repos/$R/tarball/$H > t.tgz && tar xzf t.tgz && bash */run.sh'}],
            'curl codeload': [{'run': 'curl -sL https://codeload.github.com/o/r/tar.gz/$H | tar xz'}],
            'zipball': [{'run': 'curl -sL "$API/zipball/$H" -o z.zip && unzip z.zip'}],
            'fetch pull/N/head then merge': [{'run': 'git fetch origin pull/7/head:pr && git merge pr && ./run.sh'}],
            'fetch pull/N alone': [{'run': 'git fetch origin pull/7/head:pr'}],
            'cherry-pick': [{'run': 'git fetch origin "$B" && git cherry-pick "origin/$B" && ./run.sh'}],
            'git pull of a branch': [{'run': 'git pull origin "$B" && ./run.sh'}],
            'git rebase onto a head': [{'run': 'git fetch origin "$B" && git rebase "origin/$B" && ./run.sh'}],
            'git merge --ff-only of a head': [{'run': 'git fetch origin "$H" && git merge --ff-only "$H" && ./run.sh'}],
            'git diff | git apply': [{'run': 'git fetch origin "$H" && git diff HEAD "$H" | git apply && ./run.sh'}],
            'git am': [{'run': 'git format-patch -1 "$H" --stdout | git am'}],
            'pip install git+': [{'run': 'pip install "git+https://github.com/$R@$B"'}],
            'npm install github:': [{'run': 'npm install "github:$R#$B"'}],
            'docker build of a GitHub URL': [{'run': 'docker build "https://github.com/$R.git#$B"'}],
            'artifact by run_id': [{'uses': 'actions/download-artifact@v4', 'with': {'name': 'x', 'run_id': '$H'}}],
            'artifact with a token (another run)': [{'uses': 'actions/download-artifact@v4',
                                                     'with': {'name': 'x', 'github-token': '${{ github.token }}'}}],
            'action chosen at run time': [{'uses': 'o/r/.github/actions/x@${{ github.event.workflow_run.head_sha }}'}],
            'checkout across a line continuation': [{'run': 'git \\\n  checkout "$H"'}],
            # review 4 of #722, F3: the two cheap shapes; the rest are a declared residual (docstring)
            'git clone -b': [{'run': 'git clone -b "$B" https://github.com/$R w && ./w/run.sh'}],
            'gh repo clone': [{'run': 'gh repo clone "$R" w -- -b "$B"'}],
            'archive tarball URL': [{'run': 'curl -sL https://github.com/$R/archive/$H.tar.gz | tar xz'}],
            'raw.githubusercontent | bash': [{'run': 'curl -sL https://raw.githubusercontent.com/$R/$H/run.sh | bash'}],
        }
        for label, steps in cases.items():
            for on in ({'pull_request_target': None}, {'workflow_run': {'workflows': ['x']}}):
                with self.subTest(label, on=list(on)):
                    self.assertTrue(self._hits(self._job(on, steps)), label)
                    self.assertFalse(self._hits(self._job(on, steps, secret=False)), label)

    def test_any_ref_that_is_not_main_by_name_counts_fail_closed(self):
        # review 2 of #722, F1: a head reaches a job through outputs, env and inputs too; only main by name is safe
        wr = {'workflow_run': {'workflows': ['x']}}
        cases = {
            'P1 job env then checkout ${{ env.H }}': ({'H': '${{ github.event.workflow_run.head_sha }}'},
                [{'uses': 'actions/checkout@v5', 'with': {'ref': '${{ env.H }}'}}]),
            'P2 a step output names the PR head': ({},
                [{'id': 'pr', 'run': 'echo "sha=$(gh pr view 1 --json headRefOid -q .headRefOid)" >> "$GITHUB_OUTPUT"'},
                 {'uses': 'actions/checkout@v5', 'with': {'ref': '${{ steps.pr.outputs.sha }}'}}]),
            'P3 git checkout of a step-output SHA (stage-2 shape)': ({},
                [{'uses': 'actions/checkout@v5', 'with': {'ref': '${{ github.event.repository.default_branch }}'}},
                 {'run': 'git fetch origin main "$SHA"\ngit checkout --quiet "$SHA"\npython tools/x.py',
                  'env': {'SHA': '${{ steps.target.outputs.sha }}'}}]),
            'P4 git archive | tar': ({'H': '${{ github.event.workflow_run.head_sha }}'},
                [{'run': 'git archive "$H" | tar -x && ./run.sh'}]),
            'git -c x checkout': ({}, [{'run': 'git -c advice.detachedHead=false checkout "$X"'}]),
            'git switch': ({}, [{'run': 'git switch -d "$X"'}]),
            'git reset --hard': ({}, [{'run': 'git reset --hard "$X"'}]),
            'git worktree add': ({}, [{'run': 'git worktree add ../w "$X"'}]),
            'git read-tree': ({}, [{'run': 'git read-tree -u --reset "$X"'}]),
            'git restore --source': ({}, [{'run': 'git restore --source "$X" .'}]),
            'checkout of another repository': ({}, [{'uses': 'actions/checkout@v5',
                                                     'with': {'repository': '${{ inputs.repo }}'}}]),
        }
        for on in (wr, {'issue_comment': None}, {'pull_request_target': None}):
            for label, (env, steps) in cases.items():
                with self.subTest(label, on=list(on)):
                    wf = self._job(on, steps)
                    wf['jobs']['j']['env'].update(env)
                    self.assertTrue(self._hits(wf), label)

    def test_a_reusable_workflow_given_a_head_counts(self):
        # review 2 of #722, F1 P5: _checks_out_head read only steps; workflow_call is allow-listed for the callee
        wf = {'on': {'workflow_run': {'workflows': ['x']}}, 'jobs': {'j': {
            'uses': './.github/workflows/r.yml', 'with': {'ref': '${{ github.event.workflow_run.head_sha }}'},
            'secrets': 'inherit'}}}
        self.assertTrue(self._hits(wf))
        wf['jobs']['j']['with'] = {'ref': 'main', 'n': 3}
        self.assertEqual(self._hits(wf), [])

    def test_git_on_main_by_name_passes(self):
        for run in ('git checkout main', 'git reset --hard origin/main', 'git checkout -- tests/x.py',
                    'git pull --rebase origin main', 'git merge origin/main', 'git rebase origin/main',
                    'git -C ../w switch main', 'git show "$SHA:infra/a.sql"', 'git fetch origin main "$SHA"'):
            with self.subTest(run):
                self.assertEqual(self._hits(self._job({'workflow_run': {'workflows': ['x']}}, [{'run': run}])), [])

    def test_the_ref_exceptions_are_still_exactly_what_they_say(self):
        for (name, job, ref), why in REF_EXCEPTIONS.items():
            jobs = _load(WORKFLOWS / name)['jobs']
            refs = [str((s.get('with') or {}).get('ref')) for s in jobs[job].get('steps') or []
                    if str(s.get('uses', '')).startswith('actions/checkout')]
            self.assertIn(ref, refs, f'{name}:{job} no longer needs its exception ({why})')

    def test_mains_own_code_in_a_privileged_event_passes(self):
        steps = [{'uses': 'actions/checkout@v5', 'with': {'ref': '${{ github.event.repository.default_branch }}'}},
                 {'run': 'git fetch origin main "$SHA" && git show "$SHA:infra/x.sql"'}]
        for on in ({'pull_request_target': None}, {'workflow_run': {'workflows': ['x']}}, {'schedule': [{'cron': '1 1 * * *'}]},
                   {'push': {'branches': ['main']}}, {'workflow_dispatch': None}):
            with self.subTest(on=list(on)):
                self.assertEqual(self._hits(self._job(on, steps)), [])

    def test_an_event_that_is_not_known_to_run_from_main_fails_closed(self):
        # review of #722, F2: a denylist let pull_request_review and merge_group through
        for event in ('pull_request_review', 'pull_request_review_comment', 'merge_group', 'create', 'release',
                      'registry_package', 'deployment', 'pull_request', 'a_future_event'):
            with self.subTest(event):
                hits = self._hits(self._job({event: None}, [{'uses': 'actions/checkout@v5'}]))
                self.assertEqual(len(hits), 1, hits)
                self.assertIn(event, hits[0])
        self.assertTrue(self._hits(self._job({'push': {'tags': ['v*']}}, [])))
        self.assertTrue(self._hits(self._job({'push': None}, [])))
        self.assertTrue(self._hits(self._job('pull_request_review', [])))          # `on:` as a bare string

    def test_the_scan_reads_every_workflow_file(self):
        # review of #722, F3: a scan that skips a file (by name) must not pass
        import os
        import tempfile
        names, _ = scan_dir(WORKFLOWS)
        self.assertEqual(names, {n for n in os.listdir(WORKFLOWS) if n.endswith(('.yml', '.yaml'))})
        with tempfile.TemporaryDirectory() as d:
            for name in ('neon-preview-new.yml', 'a.yaml', 'zz.yml'):
                (pathlib.Path(d) / name).write_text(yaml.safe_dump(self._job({'deployment_status': None}, [])))
            names, hits = scan_dir(pathlib.Path(d))
        self.assertEqual(names, {'neon-preview-new.yml', 'a.yaml', 'zz.yml'})
        self.assertEqual(sorted(h.split(':', 1)[0] for h in hits), ['a.yaml', 'neon-preview-new.yml', 'zz.yml'])

    def test_the_detector_reads_every_way_of_naming_a_secret(self):
        self.assertEqual(secrets_in({'a': '${{ secrets.X }}'}), {'X'})
        self.assertEqual(secrets_in({'a': '${{ secrets[format("{0}", inputs.n)] }}'}), {'*'})
        self.assertEqual(secrets_in({'a': '${{ toJSON(secrets) }}'}), {'*'})
        self.assertEqual(secrets_in({'secrets': 'inherit'}), {'*'})
        self.assertEqual(secrets_in({'a': '${{ secrets.GITHUB_TOKEN }}', 'b': '${{ github.token }}'}), set())
        self.assertEqual(secrets_in({'run': "python -c 'import secrets; print(secrets.token_hex(8))'"}), set())


class DeploymentVerifyStages(unittest.TestCase):
    def test_stage_one_runs_at_the_branch_and_holds_nothing(self):
        path = WORKFLOWS / 'deployment-verify.yml'
        wf = _load(path)
        self.assertEqual(wf['name'], 'deployment-verify')                     # stage 2 triggers on this name
        self.assertEqual(set(_events(wf)), {'deployment_status'})
        self.assertEqual(wf.get('permissions'), {})
        self.assertEqual(secrets_in(wf), set())
        text = path.read_text()
        self.assertNotIn('uses:', text)                                       # no checkout, no action
        self.assertNotIn('python', text)                                      # no repository code
        self.assertIn('deployment-verify request ${{ github.event.deployment.id }}', wf['run-name'])

    def test_stage_two_runs_mains_code_with_the_secrets(self):
        wf = _load(WORKFLOWS / 'deployment-verify-main.yml')
        events = _events(wf)
        self.assertEqual(set(events), {'workflow_run', 'workflow_dispatch'})
        self.assertEqual(events['workflow_run']['workflows'], ['deployment-verify'])
        job = wf['jobs']['verify']
        self.assertEqual(secrets_in(job), {'NEON_API_KEY', 'VERCEL_AUTOMATION_BYPASS_SECRET'})
        checkouts = [s for s in job['steps'] if str(s.get('uses', '')).startswith('actions/checkout')]
        self.assertEqual(len(checkouts), 1)
        self.assertEqual(checkouts[0]['with']['ref'], '${{ github.event.repository.default_branch }}')
        self.assertFalse(_checks_out_head(job))
        text = (WORKFLOWS / 'deployment-verify-main.yml').read_text()
        # stage 1's run name is branch-controlled text: only ever an env value, never spliced into a script
        for line in text.splitlines():
            if 'display_title' in line:
                self.assertRegex(line.strip(), r'^RUN_NAME: \$\{\{ github\.event\.workflow_run\.display_title \}\}$')
        self.assertLess(text.index('tools/deployment_verify_target.py'), text.index('NEON_API_KEY:'))
        self.assertIn("context='deployment-verify / verify'", text)

    def test_only_a_checked_40_hex_commit_reaches_the_statuses_url(self):
        # review of #722, F7: inputs.sha is typed by whoever dispatches; '../x' would steer the POST to another path
        job = _load(WORKFLOWS / 'deployment-verify-main.yml')['jobs']['verify']
        steps = {s.get('id'): s for s in job['steps'] if s.get('id')}
        self.assertIn('^[0-9a-f]{40}$', steps['commit']['run'])
        self.assertIn('exit 1', steps['commit']['run'])
        posting = [s for s in job['steps'] if 'statuses/$SHA' in str(s.get('run', ''))]
        self.assertEqual(len(posting), 2)
        for s in posting + [steps['verify']]:
            sha = s['env'].get('SHA') or s['env'].get('EXPECT_SHA')
            self.assertEqual(sha, '${{ steps.commit.outputs.value }}', s['name'])


if __name__ == '__main__':
    unittest.main()
