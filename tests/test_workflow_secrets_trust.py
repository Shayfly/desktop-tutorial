"""No repository secret meets branch-controlled code (warehouse #323, released by the owner 2026-12-11).

GitHub runs some events AT THE BRANCH'S COMMIT: the workflow file and every script it calls are the branch's, not
main's. A job on such an event that references a repository secret hands that secret to whoever pushed the branch.
Until 2026-12-11 deployment-verify.yml did exactly that on `deployment_status` with NEON_API_KEY (line 56) and
VERCEL_AUTOMATION_BYPASS_SECRET (line 70); the secret part now runs from main in deployment-verify-main.yml.

Classification of a job, fail closed (review of #722, F1-F2):
  * an event is safe only if GitHub runs it from the default branch (DEFAULT_BRANCH_EVENTS, from GitHub's table of
    GITHUB_SHA/GITHUB_REF per event), or push limited to main, or it is in ALLOWED_EVENTS with its reason. Every other
    event -- pull_request, pull_request_review(_comment), merge_group, create, deployment, deployment_status, release,
    registry_package, push to another branch or a tag, and any event this list does not know -- is branch-controlled;
  * on any event, a job that checks out or fetches-and-checks-out a head (github.head_ref, pull_request.head.*,
    merge_commit_sha, refs/pull/N/..., workflow_run.head_sha/head_branch/head_commit, FETCH_HEAD, gh pr checkout), or
    downloads an artifact of another run, runs branch-controlled code.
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
HEAD_REF = re.compile(r'github\.head_ref|github\.event\.pull_request\.(head\.|merge_commit_sha)'
                      r'|github\.event\.workflow_run\.head_(sha|branch|commit)|refs/pull/|\bpull/(\$\{\{|[0-9]+/)')
SWITCH = re.compile(r'git\s+(-\S+\s+)*(checkout|switch|reset|worktree\s+add|read-tree|restore)\b|gh\s+pr\s+checkout')
EXPR = re.compile(r'\$\{\{(.*?)\}\}', re.S)
SECRET = re.compile(r'\bsecrets\s*(\.\s*([A-Za-z_][A-Za-z0-9_]*)|\[)|toJSON\(\s*secrets\s*\)', re.I)

# Known, named exceptions. Each is a push trigger on a legacy branch; for a push GitHub runs the PUSHED branch's own copy
# of the file, so main's copy neither opens nor closes it. Listed so a new one fails, and so this one is not forgotten:
# the owner decides whether the branch is deleted or the secrets move to an environment (issue #323).
LEGACY_BRANCH_PUSH = {
    '148ai-prototype-intake-enable.yml': 'push on codex/148ai-verified-intake-2026-10-12 (October intake prototype)',
    'internal-entitlement.yml': 'push on milestone/pre-staging-2026-10-05 (October pre-staging milestone)',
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


def _checks_out_head(job: dict) -> bool:
    """Does the job put a head's (or another run's) files on disk? Step and job env count, so an indirection through
    an environment variable is still seen."""
    job_env = yaml.safe_dump(job.get('env') or {})
    for step in job.get('steps') or []:
        uses = str(step.get('uses') or '')
        if uses.startswith('actions/checkout') and HEAD_REF.search(yaml.safe_dump(step.get('with') or {})):
            return True
        if uses.startswith('actions/download-artifact') and 'run-id' in (step.get('with') or {}):
            return True                                # an artifact of another run: data the branch produced
        run = str(step.get('run') or '')
        if re.search(r'gh\s+run\s+download', run):
            return True
        if SWITCH.search(run) and ('FETCH_HEAD' in run or 'gh pr checkout' in run or
                                    HEAD_REF.search(run + yaml.safe_dump(step.get('env') or {}) + job_env)):
            return True
    return False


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
        if _checks_out_head(job):
            why.append('checks out the head of the PR / triggering run')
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


class NoSecretMeetsBranchCode(unittest.TestCase):
    def test_no_workflow_hands_a_secret_to_branch_controlled_code(self):
        names, hits = scan_dir(WORKFLOWS)
        self.assertGreater(len(names), 20, 'the workflows were not found')
        bad = [h for h in hits if h.split(':', 1)[0] not in LEGACY_BRANCH_PUSH]
        self.assertEqual(bad, [], 'a repository secret reaches code from the branch that triggered the run')

    def test_the_legacy_exceptions_are_still_exactly_what_they_say(self):
        for name, why in LEGACY_BRANCH_PUSH.items():
            hits = branch_controlled_secret_jobs(WORKFLOWS / name)
            self.assertTrue(hits, f'{name} no longer needs its exception ({why}); remove it from LEGACY_BRANCH_PUSH')
            self.assertTrue(all('push to a branch other than main' in h for h in hits), hits)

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

    def test_every_way_of_running_the_head_is_caught(self):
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
        }
        for label, steps in cases.items():
            for on in ({'pull_request_target': None}, {'workflow_run': {'workflows': ['x']}}):
                with self.subTest(label, on=list(on)):
                    self.assertTrue(self._hits(self._job(on, steps)), label)
                    self.assertFalse(self._hits(self._job(on, steps, secret=False)), label)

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
