#!/usr/bin/env bash
# Container entrypoint of the TikTok scraper.
#
# With TIKTOK_REMOTE_DISPLAY=true it starts a virtual display (Xvfb), a VNC server bound to localhost
# (x11vnc) and a noVNC web client (websockify, port 6080) before the API, so an operator can complete
# a CAPTCHA in the scraper's own visible Chromium from a browser. Verification stays manual; nothing
# here interacts with the page. Otherwise it runs the API exactly as before.
#
# Arguments are passed to uvicorn. If any of the processes exits, the others are stopped and the
# container exits with that status, so the restart policy recovers a lost display instead of leaving
# a scraper that cannot show its challenges.
set -euo pipefail

# log LEVEL MESSAGE: one JSON line on stderr, matching the scraper's structured logs.
log() {
  printf '{"time":"%s","level":"%s","msg":"%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" >&2
}

# clear_stale_profile_locks: remove Chromium's Singleton* links from the persistent profile.
#
# Chromium records the owning hostname in SingletonLock. A container killed while Chromium runs (a
# redeploy) leaves the link behind, and the next container, with a new hostname, sees the profile as
# used by another computer and refuses to start. Cross-process exclusion is the scraper's own
# .scraper.lock, so the links are removed only while that lock can be taken (no other scraper owns the
# profile); a busy lock leaves everything in place and the scraper reports SESSION_IN_USE itself.
clear_stale_profile_locks() {
  local dir="${TIKTOK_SESSION_DIR:-/app/session}" fd
  [[ -d "$dir" ]] || return 0
  exec {fd}>>"$dir/.scraper.lock"
  if flock -n "$fd"; then
    rm -f -- "$dir/SingletonLock" "$dir/SingletonCookie" "$dir/SingletonSocket"
    flock -u "$fd"
  else
    log WARN "TikTok session is in use, keeping Chromium profile locks"
  fi
  exec {fd}>&-
}

clear_stale_profile_locks

if [[ "${TIKTOK_REMOTE_DISPLAY:-false}" != "true" ]]; then
  exec uvicorn tiktok_scraper.api.app:app "$@"
fi

if [[ -z "${TIKTOK_VNC_PASSWORD:-}" ]]; then
  echo '{"level":"ERROR","msg":"TIKTOK_REMOTE_DISPLAY=true requires TIKTOK_VNC_PASSWORD"}' >&2
  exit 1
fi

display_number="${TIKTOK_DISPLAY_NUMBER:-99}"
display=":${display_number}"
socket="/tmp/.X11-unix/X${display_number}"

# Leave room around Chromium's 1280x900 viewport for the window frame and toolbar.
Xvfb "$display" -screen 0 "${TIKTOK_DISPLAY_SIZE:-1440x1080}x24" -nolisten tcp &

for _ in $(seq 1 50); do
  [[ -S "$socket" ]] && break
  sleep 0.2
done
if [[ ! -S "$socket" ]]; then
  log ERROR "virtual display did not start"
  exit 1
fi

# The password reaches x11vnc through a file (printf is a builtin, so it never appears in the process
# list); the rm: prefix makes x11vnc delete the file once read. VNC authentication only uses the first
# 8 characters, so the public endpoint must also sit behind an access proxy.
password_file="$(mktemp)"
printf '%s\n' "$TIKTOK_VNC_PASSWORD" >"$password_file"
x11vnc -display "$display" -localhost -rfbport 5900 -passwdfile "rm:$password_file" \
  -forever -shared -noxdamage -quiet &

websockify --web /usr/share/novnc "0.0.0.0:${TIKTOK_VIEWER_PORT:-6080}" 127.0.0.1:5900 &
log INFO "remote display ready on ${display}, viewer on port ${TIKTOK_VIEWER_PORT:-6080}"

export DISPLAY="$display"
uvicorn tiktok_scraper.api.app:app "$@" &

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
wait -n || status=$?
if [[ "$stopping" == false ]]; then
  # A process ending on its own is a failure even when it exits 0 (websockify does on SIGTERM).
  ((status == 0)) && status=1
  log WARN "a remote display process exited with status ${status}, stopping the container"
fi
stop_all
wait || true
exit "$status"
