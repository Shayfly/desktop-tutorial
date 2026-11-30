# CI on the build host (temporary bridge, owner 2026-11-30)

GitHub-hosted runners do not start ("recent account payments have failed or your spending limit needs to be increased").
Until the team has its own server, every job that runs on a pull request or a push runs on a self-hosted runner on the
Oracle A1 build host (arm64, Ubuntu 24.04, 2 OCPU, 12 GB). No test, control or gate was removed or loosened.

## Where jobs run

| Jobs | Runner |
|---|---|
| every job of a workflow with `push`, `pull_request`, `pull_request_target` or `workflow_call` that was on `ubuntu-latest` (48 jobs in 26 workflows: `v24-ci`, `v11-overlay-ci` = `validate`, `browser-python`, `identity`, ...) | the central choice, default label **`omni-ci`** (a second runner process, own user `omnici`, own work directory) |
| jobs that were already on `[self-hosted, omni-worker]` (`deploy-worker` `deploy`, post-merge evidence, rehearsals) | unchanged: the deploy runner |
| `deploy-worker` `release-gate` | unchanged: `ubuntu-latest` (owner: keep the deploy-worker jobs as they are) |
| schedule and dispatch only workflows (drills, `good-builds`, `vision-probe`, ...) | unchanged: `ubuntu-latest`. They do not run until minutes return. |

## The one switch

Every such job carries the same line, produced by `scripts/ci_runner.py` and pinned by `tests/test_ci_runner_central.py`:

```yaml
runs-on: ${{ fromJSON(<fork guard> || vars.CI_RUNS_ON || '["self-hosted","omni-ci"]') }}
```

- **Flip back to GitHub-hosted, no commit:** set the repository variable `CI_RUNS_ON` to `"ubuntu-latest"` (with the quotes).
  `gh variable set CI_RUNS_ON --body '"ubuntu-latest"'`. Delete the variable to return to the default.
- **Use the deploy runner instead** (only if `omni-ci` cannot be set up): `gh variable set CI_RUNS_ON --body '["self-hosted","omni-worker"]'`.
  See the hazard below first.
- **Flip back in the files:** change `DEFAULT_RUNS_ON` in `scripts/ci_runner.py` to `"ubuntu-latest"` (a JSON string) and run
  `python scripts/ci_runner.py --apply`. `--check` and the test fail on any job that names its runner itself.
- A pull request from another repository gets `ubuntu-latest` whatever the variable says (the repository is private, so
  this is a guard, not a path in use). It is chosen in `runs-on`, not with `if:`, because a skipped required check reads as passing.

## Setting up `omni-ci` (the main session, once)

The registration token cannot be created from the agent's session (the proxy answers 403 on `actions/runners`).
From a session that can:

1. Put a fresh token in a secret, never on screen:
   `gh api -X POST repos/Shayfly/desktop-tutorial/actions/runners/registration-token --jq .token | gh secret set CI_RUNNER_TOKEN --repo Shayfly/desktop-tutorial`
2. Run the setup on the existing runner. Either push to the branch `claude/ci-self-hosted-bridge` (the workflow
   `.github/workflows/ci-runner-setup.yml` has a push trigger for that branch and for its own paths, so it runs from the
   branch before anything is on main), or, once it is on main, `gh workflow run ci-runner-setup.yml`.
3. Check: the run is green, `Settings > Actions > Runners` shows `omni-ci-1` online with labels `self-hosted, Linux, ARM64, omni-ci`.
4. Delete the secret: `gh secret delete CI_RUNNER_TOKEN --repo Shayfly/desktop-tutorial`. Re-run steps 1-2 only to replace the runner.

What `infra/worker-host/ci-runner-setup.sh` does: a separate unix user `omnici` (docker group, passwordless sudo, like a
GitHub-hosted runner: `playwright install --with-deps` needs apt); the packages the workflows assume; the arm64 runner in
`/home/omnici/actions-runner`; a systemd service with `Nice=10`, `CPUWeight=50` (the worker keeps the default 100),
`MemoryHigh=8G`, `MemoryMax=9G`; a job-start hook that refuses a job when `/` has under 10 GB free; a daily clean of the
work directory's temp files and of dangling docker images (never `image prune -a`: the worker's rollback images stay).
It tries root, then `sudo -n`, then a privileged container that enters the host (the deploy runner's user is in the docker group, which is root on this host).

## Target layout (owner decision 2026-11-30) and how each runner is registered

- Build worker: a new Hetzner CAX31 (arm64, 8 vCPU, 16 GB), `HOST_ROLE=worker`, label `omni-worker`.
- CI: the current Oracle A1 host once the worker has left it, plus a second free Oracle A1 (2 OCPU, 12 GB), both
  `HOST_ROLE=ci`, label `omni-ci`, runner names = host names. Two runners with one label share the queue. Nothing else changes:
  the central choice already says `omni-ci`, and no CI job ever names `omni-worker`.
- The owner creates each registration token himself (Settings > Actions > Runners > New self-hosted runner; one token per
  host, valid one hour) and never pastes it in chat.
  1. Hetzner CAX31: cloud-init `export RUNNER_TOKEN=<token>` (and `HOST_ROLE=worker`, the default), then `bootstrap.sh`.
  2. New Oracle A1: cloud-init `export HOST_ROLE=ci` and `export RUNNER_TOKEN=<token>`, then `bootstrap.sh`.
  3. Current Oracle A1, before the move: the section above (`CI_RUNNER_TOKEN` secret and `ci-runner-setup.yml`). After the
     move: remove its `omni-worker` runner in GitHub, rebuild it with step 2 (or leave `omni-ci` from the bridge running).
  Check each: `Settings > Actions > Runners` shows it online with the right label.
- Until the worker moves, the bridge keeps CI on its own `omni-ci` process on the same host, limited as described below.

## arm64

- Every package in `requirements-production.txt` and `requirements-test.txt`, and `playwright==1.63.0`, has a
  `manylinux aarch64` wheel for Python 3.12 (checked with `pip download --only-binary=:all: --platform manylinux2014_aarch64`).
- `postgres:16` (service containers) is multi-arch. Playwright ships chromium for Ubuntu 24.04 arm64.
- `actions/setup-python` and `actions/setup-node` have arm64 builds for 24.04.
- Not run on arm64 yet: the first PR on `omni-ci` is the proof. Any x86-only step shows there as a red job, not silently.

## Capacity and time (estimates, not measurements)

One runner process runs one job at a time, so jobs queue instead of competing for the two cores, the browser tests run
one at a time (CLAUDE.md 8a), and the deploy runner never waits behind CI (different label).
The work in one full PR run, from the repository's own numbers: 14 negative-control shards 6,524 s measured on 2 vCPU
(`scripts/nc_spec_costs.json`), 4 test shards about 40 min, 12 `browser-python` jobs about 60 min, `browser-tests`,
`customer-ui`, `validate`, `light` and the small jobs about 60 min, plus about 1 to 2 minutes of checkout and `pip install`
in each of about 45 jobs. **Estimate: 3.5 to 5 hours for a full PR run; a documentation-only PR (`changes` says light) minutes.**
Two OCPU are two full cores, so a hosted 2-vCPU runner is the floor, not the ceiling, but nothing here is measured.
A job is bounded by its own `timeout-minutes`; under `CPUWeight=50` a busy customer build slows CI, never the reverse.
The shard fan-out (14 and 4) is kept: shards only add checkout and install overhead when serial, and fewer shards would
change `tests/test_negative_controls_parallel.py` budgets. If the queue is too long, the first lever is a second runner
process (`CI_NAME`/`CI_DIR` differ), not fewer tests.
New pushes to a PR cancel its running CI (`cancel-in-progress` on pull requests, already in the workflows), so a stale
run does not hold the runner.

## Risks

1. **Shared host.** CI shares CPU, RAM, disk and the docker daemon with the worker and customer builds. Limits above
   bound CPU and memory; the daily clean and the 10 GB guard bound disk. Docker itself is shared (`docker` group = root):
   CI code can see the worker's containers and images.
2. **Secrets on the host.** CI jobs get repository secrets (`secrets.*`) as they did on hosted runners, now in the
   memory of a process on the worker's machine; `/home/omni` and `/etc/omni` are not readable by `omnici` without sudo,
   but `omnici` has passwordless sudo and docker. Treat CI code as trusted as the worker. Only branches of this
   private repository trigger CI.
3. **The deploy runner's `.env`.** `actions/checkout` in the deploy runner's workspace runs `git clean -ffdx` and deletes the
   worker's gitignored `.env`. This is why CI has its own runner. If `CI_RUNS_ON` is ever pointed at `omni-worker`,
   every CI job does that to the worker; run `deploy-worker` afterwards to restore the file.
4. **Host kernel setting.** `v11-overlay-ci` runs `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0` (C34, the
   no-network unit tests). On this host that relaxes Ubuntu's userns restriction for everything until reboot.
5. **Fixed ports.** Service containers publish `5432` and `55487`, and `repo-control-docker-smoke` `18080`. One runner
   process makes a clash between CI jobs impossible; it fails if the worker host ever uses the same port.
6. **Disk.** playwright browsers, pip caches, docker layers and `_work` grow. The guard refuses jobs under 10 GB free;
   check `df -h /` after the first full run.
7. **Single point.** If the host is down, CI and deploy are both down. The owner's own server is the real fix.
