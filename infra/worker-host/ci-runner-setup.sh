#!/usr/bin/env bash
# Second GitHub Actions runner on the build host, for CI ONLY (the owner, 2026-11-30: "move the checks to you until we
# have our own server"). It never shares a runner process, a unix user or a work directory with the deploy runner
# (label omni-worker, user omni): an actions/checkout in the deploy runner's workspace runs `git clean -ffdx` and deletes
# the worker's gitignored .env (tests/test_worker_runner_checkout_safe.py).
#
#   RUNNER_TOKEN=<registration token>  bash infra/worker-host/ci-runner-setup.sh
#   RUNNER_TOKEN_FILE=<file>           bash infra/worker-host/ci-runner-setup.sh    (the workflow's way)
#
# The token comes from the environment or a file, never from an argument, and is never printed. A registration token
# lives one hour. Idempotent: a host that already has the runner is checked and left alone.
# CI_RUNNER_DRY_RUN=1 prints every step and changes nothing (tests/test_ci_runner_setup.py).
#
# Needs root. Order tried: already root, `sudo -n`, then (the deploy runner's user is in the docker group, which is root on
# this host anyway) a privileged container that enters the host's namespaces. The last route is said out loud.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/Shayfly/desktop-tutorial}"
CI_USER="${CI_USER:-omnici}"
CI_LABEL="${CI_LABEL:-omni-ci}"
CI_NAME="${CI_NAME:-omni-ci-1}"
CI_DIR="${CI_DIR:-/home/$CI_USER/actions-runner}"
DRY="${CI_RUNNER_DRY_RUN:-0}"
# CI must yield to customer builds: lowest CPU weight, nice, and a memory ceiling that leaves the worker 3 GB of 12.
CI_CPU_WEIGHT="${CI_CPU_WEIGHT:-50}"
CI_NICE="${CI_NICE:-10}"
CI_MEMORY_HIGH="${CI_MEMORY_HIGH:-8G}"
CI_MEMORY_MAX="${CI_MEMORY_MAX:-9G}"
CI_MIN_FREE_GB="${CI_MIN_FREE_GB:-10}"

say() { printf 'ci-runner-setup: %s\n' "$*"; }
die() { printf 'ci-runner-setup: ERROR: %s\n' "$*" >&2; exit 1; }
run() { if [ "$DRY" = 1 ]; then say "would run: $*"; else "$@"; fi; }

case "$CI_LABEL" in omni-worker) die "label omni-worker is the deploy runner; CI gets its own label";; esac
case "$CI_USER" in omni|root) die "user $CI_USER is the deploy runner's user or root; CI gets its own user";; esac
[ "$(uname -s)" = Linux ] || die "Linux only"
case "$(uname -m)" in x86_64) ARCH=x64;; aarch64|arm64) ARCH=arm64;; *) die "unsupported architecture $(uname -m)";; esac

# ---- the token: from a file or the environment, never an argument ----
TOKEN="${RUNNER_TOKEN:-}"
if [ -z "$TOKEN" ] && [ -n "${RUNNER_TOKEN_FILE:-}" ]; then
  [ -r "$RUNNER_TOKEN_FILE" ] || die "RUNNER_TOKEN_FILE is not readable"
  TOKEN="$(tr -d '\r\n' < "$RUNNER_TOKEN_FILE")"
fi
if [ -z "$TOKEN" ] && [ "$DRY" != 1 ]; then die "no RUNNER_TOKEN or RUNNER_TOKEN_FILE"; fi

# ---- become root (see the header) ----
if [ "$(id -u)" != 0 ] && [ "$DRY" != 1 ]; then
  if sudo -n true 2>/dev/null; then
    say "re-running under sudo"
    umask 077; tf="$(mktemp)"; printf '%s' "$TOKEN" > "$tf"
    exec sudo -n env RUNNER_TOKEN_FILE="$tf" CI_USER="$CI_USER" CI_LABEL="$CI_LABEL" CI_NAME="$CI_NAME" CI_DIR="$CI_DIR" \
      REPO_URL="$REPO_URL" CI_CPU_WEIGHT="$CI_CPU_WEIGHT" CI_NICE="$CI_NICE" CI_MEMORY_HIGH="$CI_MEMORY_HIGH" \
      CI_MEMORY_MAX="$CI_MEMORY_MAX" CI_MIN_FREE_GB="$CI_MIN_FREE_GB" bash "$(readlink -f "$0")"
  fi
  command -v docker >/dev/null || die "not root, no passwordless sudo and no docker: run this as root"
  say "NOTICE: no root and no passwordless sudo; entering the host through a privileged container (this user is in the docker group, which is root on this host)"
  umask 077; tf="$(mktemp)"; printf '%s' "$TOKEN" > "$tf"
  exec docker run --rm --privileged --pid=host --network host alpine:3.20 nsenter -t 1 -m -u -i -n -p -- \
    env RUNNER_TOKEN_FILE="$tf" CI_USER="$CI_USER" CI_LABEL="$CI_LABEL" CI_NAME="$CI_NAME" CI_DIR="$CI_DIR" \
    REPO_URL="$REPO_URL" CI_CPU_WEIGHT="$CI_CPU_WEIGHT" CI_NICE="$CI_NICE" CI_MEMORY_HIGH="$CI_MEMORY_HIGH" \
    CI_MEMORY_MAX="$CI_MEMORY_MAX" CI_MIN_FREE_GB="$CI_MIN_FREE_GB" bash "$(readlink -f "$0")"
fi
trap '[ -n "${RUNNER_TOKEN_FILE:-}" ] && [ -f "${RUNNER_TOKEN_FILE:-}" ] && rm -f -- "$RUNNER_TOKEN_FILE"' EXIT

# ---- already installed? check and stop ----
if [ -f "$CI_DIR/.runner" ] && [ "$DRY" != 1 ]; then
  unit="$(cat "$CI_DIR/.service" 2>/dev/null || true)"
  say "runner already configured in $CI_DIR (unit: ${unit:-none})"
  [ -n "$unit" ] && systemctl is-active "$unit"
  exit 0
fi

# ---- the unix user: own home, own work directory, docker (service containers) and sudo like a GitHub-hosted runner ----
id "$CI_USER" >/dev/null 2>&1 || run useradd --create-home --shell /bin/bash "$CI_USER"
run usermod -aG docker "$CI_USER"
if [ "$DRY" = 1 ]; then say "would write /etc/sudoers.d/$CI_USER (NOPASSWD, as on a GitHub-hosted runner: playwright --with-deps needs apt)"
else
  printf '%s ALL=(ALL) NOPASSWD:ALL\n' "$CI_USER" > "/etc/sudoers.d/90-$CI_USER"; chmod 440 "/etc/sudoers.d/90-$CI_USER"
  visudo -cf "/etc/sudoers.d/90-$CI_USER" >/dev/null || { rm -f "/etc/sudoers.d/90-$CI_USER"; die "sudoers entry invalid"; }
fi

# ---- what the hosted image has and the workflows assume ----
run env DEBIAN_FRONTEND=noninteractive apt-get update -q
run env DEBIAN_FRONTEND=noninteractive apt-get install -y -q ca-certificates curl git jq unzip zip build-essential \
  python3-venv python3-pip docker.io docker-compose-v2 postgresql-client

# ---- the runner (arm64 build on the A1 host) ----
VERSION="${RUNNER_VERSION:-}"
if [ -z "$VERSION" ] && [ "$DRY" != 1 ]; then
  VERSION="$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | sed 's/^v//')"
fi
[ -n "$VERSION" ] || VERSION="<latest>"
run install -d -o "$CI_USER" -g "$CI_USER" "$CI_DIR"
if [ "$DRY" = 1 ]; then
  say "would download actions-runner-linux-$ARCH-$VERSION.tar.gz into $CI_DIR as $CI_USER"
  say "would run: config.sh --unattended --url $REPO_URL --token <hidden> --name $CI_NAME --labels $CI_LABEL --work _work --replace"
else
  cd "$CI_DIR"
  sudo -u "$CI_USER" curl -fsSL -o runner.tgz \
    "https://github.com/actions/runner/releases/download/v${VERSION}/actions-runner-linux-${ARCH}-${VERSION}.tar.gz"
  sudo -u "$CI_USER" tar xzf runner.tgz && rm -f runner.tgz
  ./bin/installdependencies.sh >/dev/null
  # `--labels` replaces nothing about omni-worker: this runner carries self-hosted, Linux, ARM64 and omni-ci only.
  sudo -u "$CI_USER" ./config.sh --unattended --url "$REPO_URL" --token "$TOKEN" --name "$CI_NAME" \
    --labels "$CI_LABEL" --work _work --replace >/dev/null
fi

# ---- a guard before every job: CI never fills the disk the worker and its rollback images live on ----
guard="/home/$CI_USER/ci-job-guard.sh"
if [ "$DRY" = 1 ]; then say "would write $guard (fails a job started with under ${CI_MIN_FREE_GB} GB free) and set ACTIONS_RUNNER_HOOK_JOB_STARTED in $CI_DIR/.env"
else
  cat > "$guard" <<GUARD
#!/usr/bin/env bash
free_gb=\$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
if [ "\$free_gb" -lt $CI_MIN_FREE_GB ]; then
  echo "ci-job-guard: only \${free_gb} GB free on /, under the $CI_MIN_FREE_GB GB floor: the job is refused so the worker keeps its disk" >&2
  exit 1
fi
GUARD
  chown "$CI_USER":"$CI_USER" "$guard"; chmod 755 "$guard"
  printf 'ACTIONS_RUNNER_HOOK_JOB_STARTED=%s\n' "$guard" >> "$CI_DIR/.env"
  chown "$CI_USER":"$CI_USER" "$CI_DIR/.env"
  # Daily clean: the work directory's temp and docker leftovers that are NOT the worker's (no `image prune -a`: the
  # worker's rollback images must survive).
  cat > /etc/cron.daily/omni-ci-clean <<CLEAN
#!/bin/sh
rm -rf "$CI_DIR/_work/_temp"/* 2>/dev/null
find "$CI_DIR/_work/_tool" -maxdepth 2 -mtime +30 -exec rm -rf {} + 2>/dev/null
docker image prune -f --filter "until=168h" >/dev/null 2>&1
docker builder prune -f --filter "until=168h" >/dev/null 2>&1
exit 0
CLEAN
  chmod 755 /etc/cron.daily/omni-ci-clean
fi

# ---- the service, with CPU and memory limits so a CI run cannot starve a customer build ----
if [ "$DRY" = 1 ]; then
  say "would install the systemd service for $CI_USER and a drop-in: Nice=$CI_NICE CPUWeight=$CI_CPU_WEIGHT MemoryHigh=$CI_MEMORY_HIGH MemoryMax=$CI_MEMORY_MAX"
  say "done (dry run): nothing was changed"; exit 0
fi
./svc.sh install "$CI_USER"
unit="$(cat "$CI_DIR/.service")"
install -d "/etc/systemd/system/$unit.d"
cat > "/etc/systemd/system/$unit.d/limits.conf" <<LIMITS
[Service]
Nice=$CI_NICE
CPUWeight=$CI_CPU_WEIGHT
MemoryHigh=$CI_MEMORY_HIGH
MemoryMax=$CI_MEMORY_MAX
TasksMax=4096
LIMITS
systemctl daemon-reload
./svc.sh start
sleep 5
systemctl is-active "$unit"
say "runner $CI_NAME (label $CI_LABEL) installed as $unit; it must show as online under Settings > Actions > Runners"
