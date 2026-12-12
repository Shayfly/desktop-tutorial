"""Which deployment does deployment-verify-main verify? (warehouse #323, 2026-12-11)

Stage 1 (`.github/workflows/deployment-verify.yml`) runs at the deployed branch's commit, so everything it produces is
branch-controlled data. It holds no secret; it only writes the deployment id into its run name
("deployment-verify request <id>"). Stage 2 (`deployment-verify-main.yml`) runs from main with the secrets and must not
trust anything stage 1 says except that id, and the id only as a key to look the deployment up through the GitHub API:

  * the deployment's commit must be the commit stage 1 ran at (workflow_run.head_sha);
  * it must be created by the Vercel GitHub app (`vercel[bot]`);
  * it must not be Production (skipped, as before);
  * its latest status must be `success` and created by `vercel[bot]`, and the URL is that status's environment_url or
    target_url, https only.

A run name that names no deployment (an older stage 1, or anything else) is "nothing to verify", said in a notice.
A deployment that fails one of the checks above is an error: exit 1, nothing is verified with a secret.

  python tools/deployment_verify_target.py --repo OWNER/NAME --run-name "$RUN_NAME" --head-sha "$HEAD_SHA"

Writes `skip`, `url` and `sha` to $GITHUB_OUTPUT. Needs GH_TOKEN (deployments: read).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request

REQUEST = re.compile(r'deployment-verify request (\d{1,20})')
SHA = re.compile(r'[0-9a-f]{40}')
VERCEL_APP = 'vercel[bot]'


class Refused(Exception):
    """The named deployment must not be verified with the secrets."""


def _gh(path: str, token: str):
    req = urllib.request.Request('https://api.github.com' + path,
                                 headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def requested_id(run_name: str) -> int | None:
    m = REQUEST.fullmatch((run_name or '').strip())
    return int(m.group(1)) if m else None


def resolve(repo: str, deployment_id: int, head_sha: str, token: str, gh=_gh) -> dict:
    """{'skip': reason} or {'url': ..., 'sha': ...}; Refused when the deployment is not one stage 1 may request."""
    if not SHA.fullmatch(head_sha or ''):
        raise Refused(f'head sha {head_sha!r} is not a 40-hex commit')
    dep = gh(f'/repos/{repo}/deployments/{deployment_id}', token)
    if dep.get('sha') != head_sha:
        raise Refused(f'deployment {deployment_id} is at {dep.get("sha")}, the request ran at {head_sha}')
    creator = (dep.get('creator') or {}).get('login')
    if creator != VERCEL_APP:
        raise Refused(f'deployment {deployment_id} was created by {creator!r}, not {VERCEL_APP}')
    environment = dep.get('environment') or ''
    if environment.startswith('Production'):
        return {'skip': f'deployment {deployment_id} is {environment}; Production is not verified here'}
    statuses = gh(f'/repos/{repo}/deployments/{deployment_id}/statuses?per_page=1', token)
    if not statuses:
        return {'skip': f'deployment {deployment_id} has no status yet'}
    # review 2 of #722, F2: the URL comes from the status, so the status must be Vercel's too; anyone with
    # deployments: write could add a later status that points at a look-alike host. Review 3, N3: checked before the
    # state, so a later non-Vercel `inactive`/`failure` status is an error, not a quiet "nothing to verify".
    status_creator = (statuses[0].get('creator') or {}).get('login')
    if status_creator != VERCEL_APP:
        raise Refused(f'deployment {deployment_id} latest status was created by {status_creator!r}, not {VERCEL_APP}')
    if statuses[0].get('state') != 'success':
        return {'skip': f'deployment {deployment_id} latest status is {statuses[0].get("state")!r}, not success'}
    url = statuses[0].get('environment_url') or statuses[0].get('target_url') or ''
    if not url.startswith('https://'):
        raise Refused(f'deployment {deployment_id} has no https URL ({url!r})')
    return {'url': url, 'sha': head_sha}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='deployment_verify_target')
    ap.add_argument('--repo', required=True)
    ap.add_argument('--run-name', required=True)
    ap.add_argument('--head-sha', required=True)
    a = ap.parse_args(argv)
    token = os.environ.get('GH_TOKEN', '')
    if not token:
        print('::error title=deployment-verify target::GH_TOKEN is not set')
        return 1
    dep_id = requested_id(a.run_name)
    if dep_id is None:
        result = {'skip': f'run name {a.run_name[:80]!r} names no deployment'}
    else:
        try:
            result = resolve(a.repo, dep_id, a.head_sha, token)
        except Refused as exc:
            print(f'::error title=deployment-verify target refused::{exc}')
            return 1
    out = os.environ.get('GITHUB_OUTPUT')
    lines = [f"skip={'true' if 'skip' in result else 'false'}", f"url={result.get('url', '')}",
             f"sha={result.get('sha', '')}"]
    if out:
        with open(out, 'a') as f:
            f.write('\n'.join(lines) + '\n')
    if 'skip' in result:
        print(f"::notice title=deployment-verify target::nothing to verify: {result['skip']}")
    else:
        print(f"::notice title=deployment-verify target::{result['url']} at {result['sha']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
