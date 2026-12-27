#!/usr/bin/env bash
# CI (2026-12-25): one bounded, retried install of Playwright's Chromium and its apt packages, for every browser job.
#
# The loop this replaces ran `timeout N playwright install --with-deps`. On a stalled apt mirror `timeout` ended playwright, but not the
# apt-get it had started through sudo. That apt-get kept /var/lib/dpkg/lock-frontend, and each retry waited for the lock until its own
# bound (jobs 159881962422 and 159849229320, rtl-verify). Here the processes an attempt started are followed while it runs, and what is
# left of them is ended, as root, before the next attempt (they are looked up every 0.5 s: one that loses its parent sooner is missed). apt keeps the packages it already fetched.
#
# usage: ci_install_chromium.sh SECONDS CONSEQUENCE COMMAND...
#   SECONDS      the bound of one attempt; there are 3, and together with everything between them they end within 3 * SECONDS + 50
#   CONSEQUENCE  what cannot run without a browser, for the ::error line
# Exit 0: COMMAND succeeded and left no package broken. Exit 1: it failed 3 times, or a process it left could not be ended.
# Exit 2: wrong arguments.
set -u
title='playwright install'
if [ "$#" -lt 3 ] || ! [[ "$1" =~ ^[1-9][0-9]*$ ]]; then
  echo "::error title=$title::usage: ci_install_chromium.sh SECONDS CONSEQUENCE COMMAND..."
  exit 2
fi
bound=$1; consequence=$2; shift 2
last=$((SECONDS + 3 * bound + 20))    # no attempt runs past this; the 30 s after it hold the wait for dpkg and the ending of an attempt
pause=${CI_INSTALL_PAUSE:-5}           # seconds before the second attempt, and twice that before the third (the tests set 0)
dpkg_wait=20                          # a dpkg that is unpacking when the bound passes may finish: ended half way it leaves a broken package

# Somebody else's dpkg lock (the image's own updates) is waited for INSIDE one attempt, so apt names it before the bound ends the
# attempt. (apt-get update has a lock of its own, which this does not cover: it fails at once, and the next attempt tries again.)
# A connection that sends nothing for 20 s is dropped and tried again by apt itself.
printf 'DPkg::Lock::Timeout "%s";\nAcquire::http::Timeout "20";\nAcquire::https::Timeout "20";\nAcquire::Retries "3";\n' $((bound * 9 / 10)) \
  | sudo tee /etc/apt/apt.conf.d/90-ci-install >/dev/null || { echo "::error title=$title::the apt settings could not be written"; exit 1; }
broken_before=$(dpkg --audit)
# What dpkg calls broken now and did not before, or nothing. A package that was broken before and is repaired since is no complaint.
newly_broken() { dpkg --audit | grep -vxF -e "$broken_before" | grep .; }

# The given pids and all their descendants that still run (a zombie does not), one line.
running() {
  ps -eo pid=,ppid=,stat= | awk -v roots="$*" '
    BEGIN { n = split(roots, r, " "); for (i = 1; i <= n; i++) want[r[i]] = 1 }
    { pid[NR] = $1; parent[NR] = $2; dead[NR] = ($3 ~ /^Z/) }
    END { do { more = 0; for (i = 1; i <= NR; i++) if (!(pid[i] in want) && (parent[i] in want)) { want[pid[i]] = 1; more = 1 } } while (more)
          for (i = 1; i <= NR; i++) if ((pid[i] in want) && !dead[i]) printf "%s ", pid[i] }'
}

# End the given pids and their descendants: TERM, about 3 s, KILL, about 2 s.
end_all() {
  local left signal polls
  left=$(running "$@")
  for signal in TERM KILL; do
    [ -z "$left" ] && return 0
    sudo kill -s "$signal" $left 2>/dev/null
    [ "$signal" = TERM ] && polls=15 || polls=10
    while [ "$polls" -gt 0 ]; do
      left=$(running $left)
      [ -z "$left" ] && return 0
      polls=$((polls - 1)); sleep 0.2
    done
  done
  return 1
}

for attempt in 1 2 3; do
  "$@" &
  child=$!
  seen=$child
  end=$((SECONDS + bound)); [ "$end" -gt "$last" ] && end=$last
  why=''
  while :; do
    seen=$(running $child $seen)      # a process whose parent has ended stays in the list
    case " $seen" in *" $child "*) ;; *) break ;; esac
    if [ "$SECONDS" -ge "$end" ]; then
      if [ "$SECONDS" -ge $((end + dpkg_wait)) ] || ! ps -o comm= -p "$(echo $seen | tr ' ' ',')" | grep -qx dpkg; then
        why="passed its $bound s bound"
        break
      fi
    fi
    sleep 0.5
  done
  if [ -z "$why" ]; then
    wait "$child"
    rc=$?
    if [ "$rc" -ne 0 ]; then
      why="exited $rc"
    elif newly_broken; then
      why='left a broken package'
    else
      echo "$title: ok on attempt $attempt"
      exit 0
    fi
  fi
  if ! end_all $child $seen; then
    echo "::error title=$title::attempt $attempt $why and a process it left could not be ended; $consequence"
    exit 1
  fi
  wait "$child" 2>/dev/null
  echo "::warning title=$title::attempt $attempt $why"
  [ "$attempt" -eq 3 ] || [ "$SECONDS" -ge "$last" ] && break
  # apt refuses to work until a dpkg that was cut off is finished
  sudo timeout -k 2 20 dpkg --configure -a || echo "::warning title=$title::dpkg --configure -a failed after attempt $attempt"
  sleep $((attempt * pause))
done
echo "::error title=$title::failed $attempt times; $consequence"
exit 1
