#!/usr/bin/env bash
# Container entrypoint of the Facebook scraper.
#
# Clears Chrome profile locks left by a killed container, then, unless FACEBOOK_HEADLESS=true or a
# DISPLAY is already given, starts a virtual display (Xvfb) for the visible Chrome window and runs
# the given command with DISPLAY set. The one-time `--login` runs with the operator's own display.
set -euo pipefail

# log LEVEL MESSAGE: one JSON line on stderr, matching the scraper's structured logs.
log() {
  printf '{"time":"%s","level":"%s","msg":"%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" >&2
}

# clear_stale_profile_locks: remove Chrome's Singleton* links from the persistent profile.
#
# Chrome records the owning hostname in SingletonLock; a container killed mid-run leaves it behind and
# the next container (new hostname) refuses the profile. The links are removed only while the
# scraper's own .scraper.lock can be taken, so a profile in use is never touched.
clear_stale_profile_locks() {
  local dir="${FACEBOOK_SESSION_DIR:-/app/session}" fd
  [[ -d "$dir" ]] || return 0
  exec {fd}>>"$dir/.scraper.lock"
  if flock -n "$fd"; then
    rm -f -- "$dir/SingletonLock" "$dir/SingletonCookie" "$dir/SingletonSocket"
    flock -u "$fd"
  else
    log WARN "Facebook session is in use, keeping Chrome profile locks"
  fi
  exec {fd}>&-
}

clear_stale_profile_locks

# Headless, or a display handed in by the host (the --login window on an operator's desktop): no Xvfb.
if [[ "${FACEBOOK_HEADLESS:-false}" == "true" || -n "${DISPLAY:-}" ]]; then
  exec "$@"
fi

display_number="${FACEBOOK_DISPLAY_NUMBER:-99}"
socket="/tmp/.X11-unix/X${display_number}"
Xvfb ":${display_number}" -screen 0 "${FACEBOOK_DISPLAY_SIZE:-1366x1080}x24" -nolisten tcp &
xvfb_pid=$!
for _ in $(seq 1 50); do
  [[ -S "$socket" ]] && break
  sleep 0.2
done
if [[ ! -S "$socket" ]]; then
  log ERROR "virtual display did not start"
  exit 1
fi
export DISPLAY=":${display_number}"

"$@" &
app_pid=$!
trap 'kill -TERM "$app_pid" 2>/dev/null || true' TERM INT
status=0
wait "$app_pid" || status=$?
kill -TERM "$xvfb_pid" 2>/dev/null || true
wait "$xvfb_pid" 2>/dev/null || true
exit "$status"
