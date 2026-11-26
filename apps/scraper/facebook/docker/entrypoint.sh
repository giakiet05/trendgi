#!/usr/bin/env bash
# Container entrypoint of the Facebook scraper.
#
# Clears Chrome profile locks left by a killed container, then, unless FACEBOOK_HEADLESS=true or a
# DISPLAY is already given, starts a virtual display (Xvfb) for the visible Chrome window and runs
# the given command with DISPLAY set. The one-time `--login` runs with the operator's own display.
# With FACEBOOK_REMOTE_DISPLAY=true it also serves a noVNC viewer of that display on port 6080, so an
# operator can sign a headless server's Chrome in (POST /internal/session/login opens the login page).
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
remote="${FACEBOOK_REMOTE_DISPLAY:-false}"
if [[ "$remote" == "true" && -z "${FACEBOOK_VNC_PASSWORD:-}" ]]; then
  log ERROR "FACEBOOK_REMOTE_DISPLAY=true requires FACEBOOK_VNC_PASSWORD"
  exit 1
fi

Xvfb ":${display_number}" -screen 0 "${FACEBOOK_DISPLAY_SIZE:-1366x1080}x24" -nolisten tcp &
for _ in $(seq 1 50); do
  [[ -S "$socket" ]] && break
  sleep 0.2
done
if [[ ! -S "$socket" ]]; then
  log ERROR "virtual display did not start"
  exit 1
fi
export DISPLAY=":${display_number}"

if [[ "$remote" == "true" ]]; then
  # Same viewer as TikTok's: the password reaches x11vnc through a file (printf is a builtin, so it never
  # appears in the process list) that x11vnc deletes once read. VNC only uses the first 8 characters and
  # the window holds a signed-in account, so turn the viewer off once the operator has signed in.
  password_file="$(mktemp)"
  printf '%s\n' "$FACEBOOK_VNC_PASSWORD" >"$password_file"
  x11vnc -display "$DISPLAY" -localhost -rfbport 5900 -passwdfile "rm:$password_file" \
    -forever -shared -noxdamage -quiet &
  websockify --web /usr/share/novnc "0.0.0.0:${FACEBOOK_VIEWER_PORT:-6080}" 127.0.0.1:5900 &
  log INFO "remote display ready on ${DISPLAY}, viewer on port ${FACEBOOK_VIEWER_PORT:-6080}"
fi

"$@" &
app_pid=$!

# stop_all: send SIGTERM to every background process of this script.
stop_all() {
  local pids
  mapfile -t pids < <(jobs -p)
  if ((${#pids[@]})); then
    kill -TERM "${pids[@]}" 2>/dev/null || true
  fi
}

stopping=false
trap 'stopping=true; stop_all' TERM INT
status=0
ended=""
wait -n -p ended || status=$?
if [[ "$stopping" == false && "$ended" != "$app_pid" ]]; then
  # Xvfb or the viewer ending on its own leaves Chrome without a display: stop the container so the
  # restart policy brings back a complete set (websockify exits 0 on SIGTERM, so 0 is still a failure).
  # The command itself ending (the API, or a one-shot CLI poll) keeps its own exit status.
  ((status == 0)) && status=1
  log WARN "a display process exited with status ${status}, stopping the container"
fi
stop_all
wait || true
exit "$status"
