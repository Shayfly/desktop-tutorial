#!/usr/bin/env bash
# The one place that frees disk on the worker host (owner order 2026-12-20: "צריך שתמיד יהיה ניקוי אוטומטי אחרי פריסה
# כדי שהמצב הזה לא יחזור"; law 9: both workflows call this file, neither carries its own copy of the commands).
#
#   bash scripts/worker_disk_cleanup.sh          # safe set, runs after every deploy and before its image build
#   bash scripts/worker_disk_cleanup.sh --deep   # safe set, then also the deep set (manual dispatch with deep=true)
#
# Safe set: dangling images; stopped containers older than 48 hours that are NOT docker-compose containers; build
# cache older than 48 hours; runner _diag logs older than 3 days.
# Deep set: all build cache (no root needed); then, only when root or passwordless sudo is available, journal older
# than 3 days; the apt cache; ROTATED files (*.gz, *.N, *.old) under /var/log
# older than 7 days, on the root filesystem only (never wtmp, btmp, lastlog or a live log).
#
# Why compose containers are exempt: `container prune --filter until=` filters by CREATION time, not by the time of
# the stop. After a failed or cancelled deploy the drain has just stopped consumers that were created more than 48
# hours ago; pruning them would delete them with their logs before recover.sh can start them again.
#
# Never: `image prune -a`, a volume prune, a system prune, a running container, a tagged image (the rollback images
# omni-rollback/<svc>:prev are tagged) or the previews' /data. Every command either succeeds or fails the step; none
# is allowed to fail silently. A directory that may be absent is tested before find reads it.
set -eu

deep=0
case "${1:-}" in
  "") ;;
  --deep) deep=1 ;;
  *) echo "usage: worker_disk_cleanup.sh [--deep]" >&2; exit 2 ;;
esac

# Run as root where the runner user is not root (journalctl, apt and /var/log need it); never prompt.
as_root() {
  if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo -n "$@"; fi
}

# True when this user is root or has passwordless sudo. One probe, `sudo -n true`, never a prompt (2026-12-20, deep run
# 50661846808: journalctl failed with "sudo: a password is required" because the runner user has no sudo).
have_root() {
  if [ "$(id -u)" -eq 0 ]; then return 0; fi
  sudo -n true 2>/dev/null
}

report() {
  echo "::group::disk $1"
  df -h /
  docker system df
  du -xh --max-depth=1 /var/lib/docker /home /var/log 2>/dev/null | sort -h | tail -15
  echo "::endgroup::"
}

report before

docker image prune -f
docker container prune -f --filter "until=48h" --filter "label!=com.docker.compose.project"
docker builder prune -f --filter "until=48h"
for d in "$HOME/actions-runner/_diag" /home/omni/actions-runner/_diag; do
  if [ -d "$d" ]; then
    find "$d" -type f -mtime +3 -print -delete
  fi
done

if [ "$deep" -eq 1 ]; then
  docker builder prune -f --all
  if have_root; then
    as_root journalctl --vacuum-time=3d
    as_root apt-get clean
    if [ -d /var/log ]; then
      as_root find /var/log -xdev -type f \( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \) -mtime +7 -print -delete
    fi
  else
    # Not silent, not a failure: the three root-only steps are skipped and each is named in a warning annotation.
    reason="the runner user is not root and has no passwordless sudo (sudo -n true failed)"
    echo "::warning title=worker-disk-cleanup::skipped root-only step 'journalctl vacuum of the journal older than 3 days': $reason"
    echo "::warning title=worker-disk-cleanup::skipped root-only step 'apt-get cache clean': $reason"
    echo "::warning title=worker-disk-cleanup::skipped root-only step 'find /var/log rotated files older than 7 days': $reason"
  fi
fi

report after
