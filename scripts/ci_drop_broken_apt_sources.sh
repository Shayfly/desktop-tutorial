#!/usr/bin/env bash
# CI (2026-12-21): drop the apt source of packages.microsoft.com before `playwright install --with-deps` runs apt-get update.
#
# Run ubuntu-26.04 (image 20261214.36) returned `403 Forbidden` for https://packages.microsoft.com/ubuntu/26.04/prod resolute
# InRelease ("is no longer signed"), and `apt-get update` fails on ANY broken source, so `playwright install --with-deps`
# died with exit 100 three times in 25 seconds (run 50795780648 job 156757220853; run 50797232798). The install does not
# need that source: Chromium and its libraries come from the Ubuntu archive and from Playwright's own download.
#
# usage: ci_drop_broken_apt_sources.sh [DIR]    (DIR defaults to /etc/apt/sources.list.d; a test passes a temporary one)
# Deletes only the files of DIR (*.list and *.sources) that name packages.microsoft.com; never /etc/apt/sources.list, never
# another file. Idempotent: no such file means nothing is done and the exit status is 0. A DIR that is not a directory is
# an error (a typo must not read as "nothing to drop").
set -eu
dir="${1:-/etc/apt/sources.list.d}"
if [ ! -d "$dir" ]; then
  echo "::error title=apt sources::$dir is not a directory" >&2
  exit 2
fi
shopt -s nullglob
dropped=0
for f in "$dir"/*.list "$dir"/*.sources; do
  [ -f "$f" ] || continue
  if grep -q 'packages\.microsoft\.com' "$f"; then
    rm -f -- "$f"
    echo "::notice title=apt source dropped::$f names packages.microsoft.com"
    dropped=$((dropped + 1))
  fi
done
echo "apt sources dropped: $dropped"
