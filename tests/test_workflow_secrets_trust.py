"""No repository secret meets branch-controlled code (warehouse #323, released by the owner 2026-12-11).

GitHub runs some events AT THE BRANCH'S COMMIT: the workflow file and every script it calls are the branch's, not
main's. A job on such an event that references a repository secret hands that secret to whoever pushed the branch.
Until 2026-12-11 deployment-verify.yml did exactly that on `deployment_status` with NEON_API_KEY (line 56) and
VERCEL_AUTOMATION_BYPASS_SECRET (line 70); the secret part now runs from main in deployment-verify-main.yml.

Branch-controlled, for this check:
  * the events pull_request, deployment and deployment_status (GITHUB_SHA is the PR's merge commit / the deployed commit);
  * push to any branch other than main, or to tags (the pushed commit's own workflow runs);
  * a pull_request_target or workflow_run job that checks out the head of the PR / the triggering run.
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

BRANCH_EVENTS = {'pull_request', 'deployment', 'deployment_status'}
HEAD_REF = re.compile(r'github\.event\.(pull_request\.head\.|workflow_run\.head_(sha|branch))')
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
    for step in job.get('steps') or []:
        uses = str(step.get('uses') or '')
        if uses.startswith('actions/checkout') and HEAD_REF.search(str((step.get('with') or {}).get('ref') or '')):
            return True
        run = str(step.get('run') or '')
        if re.search(r'git\s+(checkout|switch|worktree\s+add)', run) and HEAD_REF.search(run):
            return True
    return False


def branch_controlled_secret_jobs(path: pathlib.Path) -> list[str]:
    """'<file>:<job> <why> -> <secrets>' for every job that hands a repository secret to branch-controlled code."""
    wf = _load(path)
    events = _events(wf)
    reasons = sorted(e for e in events if e in BRANCH_EVENTS)
    if 'push' in events and _push_is_branch_controlled(events['push']):
        reasons.append('push to a branch other than main')
    top = {k: v for k, v in wf.items() if k not in ('jobs', True, 'on')}
    out = []
    for name, job in (wf.get('jobs') or {}).items():
        why = list(reasons)
        if ({'pull_request_target', 'workflow_run'} & set(events)) and _checks_out_head(job):
            why.append('checks out the head of the PR / triggering run')
        secrets = secrets_in(job) | secrets_in(top)
        if why and secrets:
            out.append(f'{path.name}:{name} {"; ".join(why)} -> {sorted(secrets)}')
    return out


class NoSecretMeetsBranchCode(unittest.TestCase):
    def test_no_workflow_hands_a_secret_to_branch_controlled_code(self):
        files = sorted(WORKFLOWS.glob('*.y*ml'))
        self.assertGreater(len(files), 20, 'the workflows were not found')
        bad = [hit for f in files if f.name not in LEGACY_BRANCH_PUSH for hit in branch_controlled_secret_jobs(f)]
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


if __name__ == '__main__':
    unittest.main()
