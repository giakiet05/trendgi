#!/usr/bin/env bash
# Container entrypoint of the Threads scraper.
#
# Clears Chromium profile locks left by a killed container, then, unless THREADS_HEADLESS=true or a
# DISPLAY is already given, starts a virtual display (Xvfb) for the visible Chromium window and runs
# the given command with DISPLAY set.
# With THREADS_REMOTE_DISPLAY=true it also serves a noVNC viewer of that display on port 6080, so an
# operator can complete login or Meta /auth_platform/codeentry verification from a browser.
set -euo pipefail

# log LEVEL MESSAGE: one JSON line on stderr, matching the scraper's structured logs.
log() {
  printf '{"time":"%s","level":"%s","msg":"%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" >&2
}

# clear_stale_profile_locks: remove Chromium's Singleton* links from the persistent profile.
clear_stale_profile_locks() {
  local dir="${THREADS_SESSION_DIR:-/app/session}" fd
  [[ -d "$dir" ]] || return 0
  exec {fd}>>"$dir/.scraper.lock"
  if flock -n "$fd"; then
    rm -f -- "$dir/SingletonLock" "$dir/SingletonCookie" "$dir/SingletonSocket"
    flock -u "$fd"
  else
    log WARN "Threads session is in use, keeping Chromium profile locks"
  fi
  exec {fd}>&-
}

clear_stale_profile_locks

# Headless, or a display handed in by the host: no Xvfb.
if [[ "${THREADS_HEADLESS:-true}" == "true" || -n "${DISPLAY:-}" ]]; then
  exec "$@"
fi

display_number="${THREADS_DISPLAY_NUMBER:-99}"
socket="/tmp/.X11-unix/X${display_number}"
remote="${THREADS_REMOTE_DISPLAY:-false}"
if [[ "$remote" == "true" && -z "${THREADS_VNC_PASSWORD:-}" ]]; then
  log ERROR "THREADS_REMOTE_DISPLAY=true requires THREADS_VNC_PASSWORD"
  exit 1
fi

Xvfb ":${display_number}" -screen 0 "${THREADS_DISPLAY_SIZE:-1366x1080}x24" -nolisten tcp &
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
  password_file="$(mktemp)"
  printf '%s\n' "$THREADS_VNC_PASSWORD" >"$password_file"
  x11vnc -display "$DISPLAY" -localhost -rfbport 5900 -passwdfile "rm:$password_file" \
    -forever -shared -noxdamage -quiet &
  websockify --web /usr/share/novnc "0.0.0.0:${THREADS_VIEWER_PORT:-6080}" 127.0.0.1:5900 &
  log INFO "remote display ready on ${DISPLAY}, viewer on port ${THREADS_VIEWER_PORT:-6080}"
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
  ((status == 0)) && status=1
  log WARN "a display process exited with status ${status}, stopping the container"
fi
stop_all
wait || true
exit "$status"
