#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 VPS as the 148AI build worker host.
#
#   sudo bash bootstrap.sh <GITHUB_RUNNER_REGISTRATION_TOKEN>
#   or, as Hetzner "Cloud config / user data": set RUNNER_TOKEN=... above this script.
#
# HOST_ROLE (default worker) picks what the host is, so the same cloud-init sets up either:
#   HOST_ROLE=worker  the build worker: user omni, runner label omni-worker, sandbox secret and dirs (as before).
#   HOST_ROLE=ci      a CI-only host: user omnici, runner label omni-ci, no worker secrets, passwordless sudo like a
#                     GitHub-hosted runner (the workflows run apt and docker). Any other value stops the script.
# The two roles never share a label, a user or a work directory. On a host that already runs the worker use
# infra/worker-host/ci-runner-setup.sh for the second runner instead of this script.
#
# Installs Docker, a firewall that only allows SSH in, a self-hosted GitHub
# Actions runner (label: omni-worker) that deploys this repository, and a
# host-generated sandbox secret. No inbound port other than SSH is opened:
# the runner and the worker only make outbound connections.
set -euo pipefail

REPO_URL="https://github.com/Shayfly/desktop-tutorial"
TOKEN="${1:-${RUNNER_TOKEN:-}}"
[ -n "$TOKEN" ] || { echo "usage: bootstrap.sh <runner registration token>"; exit 1; }
ROLE="${HOST_ROLE:-worker}"
case "$ROLE" in
  worker) RUNNER_USER=omni;   RUNNER_LABEL=omni-worker ;;
  ci)     RUNNER_USER=omnici; RUNNER_LABEL=omni-ci ;;
  *) echo "HOST_ROLE must be worker or ci, not '$ROLE'"; exit 1 ;;
esac

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q ca-certificates curl jq ufw unattended-upgrades docker.io docker-compose-v2
if [ "$ROLE" = ci ]; then
  apt-get install -y -q git unzip zip build-essential python3-venv python3-pip postgresql-client
fi
systemctl enable --now docker

ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw --force enable

id "$RUNNER_USER" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$RUNNER_USER"
usermod -aG docker "$RUNNER_USER"

if [ "$ROLE" = worker ]; then
  install -d -m 700 -o "$RUNNER_USER" /etc/omni
  if [ ! -s /etc/omni/sandbox_secret ]; then
    head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > /etc/omni/sandbox_secret
    chown "$RUNNER_USER" /etc/omni/sandbox_secret
    chmod 600 /etc/omni/sandbox_secret
  fi
  install -d -m 755 /var/lib/omni-sandbox /var/lib/omni-sandbox/tmp
  chmod 1777 /var/lib/omni-sandbox/tmp
else
  printf '%s ALL=(ALL) NOPASSWD:ALL\n' "$RUNNER_USER" > "/etc/sudoers.d/90-$RUNNER_USER"
  chmod 440 "/etc/sudoers.d/90-$RUNNER_USER"
fi

RUNNER_DIR=/home/$RUNNER_USER/actions-runner
if [ ! -f "$RUNNER_DIR/.runner" ]; then
  VERSION=$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | sed 's/^v//')
  ARCH=$(uname -m); case "$ARCH" in x86_64) A=x64;; aarch64) A=arm64;; *) echo "unsupported arch $ARCH"; exit 1;; esac
  install -d -o "$RUNNER_USER" "$RUNNER_DIR"
  cd "$RUNNER_DIR"
  sudo -u "$RUNNER_USER" curl -fsSL -o runner.tgz \
    "https://github.com/actions/runner/releases/download/v${VERSION}/actions-runner-linux-${A}-${VERSION}.tar.gz"
  sudo -u "$RUNNER_USER" tar xzf runner.tgz && rm runner.tgz
  sudo -u "$RUNNER_USER" ./config.sh --unattended --url "$REPO_URL" --token "$TOKEN" \
    --name "$(hostname)" --labels "$RUNNER_LABEL" --replace
  ./svc.sh install "$RUNNER_USER"
  ./svc.sh start
fi

if [ "$ROLE" = worker ]; then
  echo "OK: worker host ready. Push to the build branch or run the 'Deploy build worker' workflow."
else
  echo "OK: CI host ready (runner label $RUNNER_LABEL). It must show as online under Settings > Actions > Runners."
fi
