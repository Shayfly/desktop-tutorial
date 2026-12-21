#!/usr/bin/env bash
# CI (2026-12-21): drop the apt source of packages.microsoft.com before `playwright install --with-deps` runs apt-get update.
#
# Run ubuntu-26.04 (image 20261214.36) returned `403 Forbidden` for https://packages.microsoft.com/ubuntu/26.04/prod resolute
# InRelease ("is no longer signed"), and `apt-get update` fails on ANY broken source, so `playwright install --with-deps`
# died with exit 100 three times in 25 seconds (run 50795780648 job 156757220853; run 50797232798). The install does not
# need that source: Chromium and its libraries come from the Ubuntu archive and from Playwright's own download.
#
# usage: ci_drop_broken_apt_sources.sh [DIR [APT_ROOT]]
#   DIR defaults to /etc/apt/sources.list.d, APT_ROOT to /etc/apt (a test passes temporary ones).
# Deletes only the files of DIR (*.list and *.sources) that name packages.microsoft.com. A file that names the host, EVEN
# ONLY IN A COMMENT, is deleted WHOLE, together with any other source it holds. Never /etc/apt/sources.list, never another
# file. Idempotent: no such file means nothing is done and the exit status is 0. A DIR that is not a directory, and a file
# grep cannot read (grep exit status above 1), are errors (exit 2): neither may read as "nothing to drop".
#
# A source that names the host somewhere this script does not delete (APT_ROOT, searched recursively, after the loop) is a
# ::warning, NOT a failure: the exit status stays 0. The failure it hints at is intermittent (about 1 run in 20), and an
# exit status of 1 here would turn it into a permanent one that fails every run. The warning makes the miss visible.
set -eu
dir="${1:-/etc/apt/sources.list.d}"
root="${2:-/etc/apt}"
if [ ! -d "$dir" ]; then
  echo "::error title=apt sources::$dir is not a directory" >&2
  exit 2
fi
shopt -s nullglob
dropped=0
for f in "$dir"/*.list "$dir"/*.sources; do
  [ -f "$f" ] || continue
  rc=0
  grep -q 'packages\.microsoft\.com' "$f" || rc=$?
  if [ "$rc" -gt 1 ]; then
    echo "::error title=apt sources::grep could not read $f (exit $rc)" >&2
    exit 2
  fi
  if [ "$rc" -eq 0 ]; then
    rm -f -- "$f"
    echo "::notice title=apt source dropped::$f"
    dropped=$((dropped + 1))
  fi
done
rc=0
left=$(grep -rl 'packages\.microsoft\.com' "$root" 2>/dev/null) || rc=$?
if [ "$rc" -gt 1 ]; then
  echo "::error title=apt sources::grep could not search $root (exit $rc)" >&2
  exit 2
fi
if [ -n "$left" ]; then
  echo "::warning title=apt source still present::$(echo "$left" | tr '\n' ' ')"
fi
echo "apt sources dropped: $dropped"
