#!/usr/bin/env bash
# CI (2026-12-25): one bounded, retried install of Playwright's Chromium and its apt packages, for every browser job.
#
# The loop this replaces ran `timeout N playwright install --with-deps`. On a stalled apt mirror `timeout` ended playwright, but not the
# apt-get it had started through sudo. That apt-get kept /var/lib/dpkg/lock-frontend, and each retry
# waited for the lock until its own bound (jobs 159881962422 and 159849229320, rtl-verify). Here an attempt that passes its bound is ended
# with everything it started, as root, and the next one starts only when all of it is gone. apt keeps the packages it already fetched.
#
# usage: ci_install_chromium.sh SECONDS CONSEQUENCE COMMAND...
#   SECONDS      the bound of one attempt; there are 3
#   CONSEQUENCE  what cannot run without a browser, for the ::error line
# The step's own limit must hold 3 * SECONDS + 50. Exit 0: COMMAND succeeded. Exit 1: it failed 3 times, or a process of a stalled
# attempt could not be ended. Exit 2: wrong arguments.
set -u
title='playwright install'
if [ "$#" -lt 3 ] || ! [[ "$1" =~ ^[1-9][0-9]*$ ]]; then
  echo "::error title=$title::usage: ci_install_chromium.sh SECONDS CONSEQUENCE COMMAND..."
  exit 2
fi
bound=$1; consequence=$2; shift 2

# Somebody else's lock (the image's own updates) is waited for INSIDE one attempt, so apt names it before the bound ends the attempt.
# A connection that sends nothing for 20 s is dropped and tried again by apt itself.
lock_wait=$((bound * 9 / 10))
printf 'DPkg::Lock::Timeout "%s";\nAcquire::http::Timeout "20";\nAcquire::https::Timeout "20";\nAcquire::Retries "3";\n' "$lock_wait" \
  | sudo tee /etc/apt/apt.conf.d/90-ci-install >/dev/null || { echo "::error title=$title::the apt settings could not be written"; exit 1; }

# The given pids and all their descendants that still run (a zombie does not), one line.
running() {
  ps -eo pid=,ppid=,stat= | awk -v roots="$*" '
    BEGIN { n = split(roots, r, " "); for (i = 1; i <= n; i++) want[r[i]] = 1 }
    { pid[NR] = $1; parent[NR] = $2; dead[NR] = ($3 ~ /^Z/) }
    END { do { more = 0; for (i = 1; i <= NR; i++) if (!(pid[i] in want) && (parent[i] in want)) { want[pid[i]] = 1; more = 1 } } while (more)
          for (i = 1; i <= NR; i++) if ((pid[i] in want) && !dead[i]) printf "%s ", pid[i] }'
}

# End the tree under $1: TERM, about 3 s, KILL, about 2 s. Every look keeps the pids seen before: a child whose parent ended first
# has another parent now.
end_tree() {
  local all="$1" now signal polls
  for signal in TERM KILL; do
    all="$all $(running $all)"
    sudo kill -s "$signal" $(running $all) 2>/dev/null
    [ "$signal" = TERM ] && polls=15 || polls=10
    while [ "$polls" -gt 0 ]; do
      now=$(running $all)
      [ -z "$now" ] && return 0
      all="$all $now"; polls=$((polls - 1)); sleep 0.2
    done
  done
  return 1
}

for attempt in 1 2 3; do
  "$@" &
  child=$!
  end=$((SECONDS + bound))
  while [ -n "$(running $child)" ] && [ "$SECONDS" -lt "$end" ]; do sleep 0.5; done
  if [ -n "$(running $child)" ]; then
    why="passed its ${bound} s bound"
    if ! end_tree "$child"; then
      echo "::error title=$title::attempt $attempt $why and could not be ended; $consequence"
      exit 1
    fi
    wait "$child" 2>/dev/null
    # a dpkg that was stopped half way must be finished before apt will install anything
    [ "$attempt" -lt 3 ] && { sudo timeout 10 dpkg --configure -a || echo "::warning title=$title::dpkg --configure -a failed after attempt $attempt"; }
  else
    wait "$child"
    rc=$?
    if [ "$rc" -eq 0 ]; then
      echo "$title: ok on attempt $attempt"
      exit 0
    fi
    why="exited $rc"
  fi
  echo "::warning title=$title::attempt $attempt $why"
  [ "$attempt" -lt 3 ] && sleep $((attempt * 3))
done
echo "::error title=$title::failed 3 times; $consequence"
exit 1
