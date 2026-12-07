#!/bin/sh
# Validate public runtime settings before serving the immutable SPA build.
set -eu
case "${APP_DATA_MODE:-hybrid}" in
  hybrid|demo) ;;
  *) printf '%s\n' 'APP_DATA_MODE must be hybrid or demo' >&2; exit 1 ;;
esac
case "${API_UPSTREAM:-http://server:8080}" in
  http://*|https://*) ;;
  *) printf '%s\n' 'API_UPSTREAM must be an HTTP service URL' >&2; exit 1 ;;
esac
if printf '%s' "$API_UPSTREAM" | LC_ALL=C grep -q '[^A-Za-z0-9:/._-]'; then
  printf '%s\n' 'API_UPSTREAM contains unsupported URL characters' >&2
  exit 1
fi
APP_VERSION="${APP_VERSION:-dev}"
# The version is written into JavaScript, so only tag-like characters are allowed.
if printf '%s' "$APP_VERSION" | LC_ALL=C grep -q '[^A-Za-z0-9._+-]'; then
  printf '%s\n' 'APP_VERSION contains unsupported characters' >&2
  exit 1
fi
PUBLIC_SITE_URL="${PUBLIC_SITE_URL:-https://trendgi.io.vn}"
PUBLIC_SITE_URL="${PUBLIC_SITE_URL%/}"
case "$PUBLIC_SITE_URL" in
  http://*|https://*) ;;
  *) printf '%s\n' 'PUBLIC_SITE_URL must be an HTTP(S) URL' >&2; exit 1 ;;
esac
if printf '%s' "$PUBLIC_SITE_URL" | LC_ALL=C grep -q '[^A-Za-z0-9:/._-]'; then
  printf '%s\n' 'PUBLIC_SITE_URL contains unsupported URL characters' >&2
  exit 1
fi
printf 'window.__DASHBOARD_CONFIG__ = { dataMode: "%s", version: "%s", publicSiteUrl: "%s" };\n' "${APP_DATA_MODE:-hybrid}" "$APP_VERSION" "$PUBLIC_SITE_URL" > /tmp/dashboard-config.js
envsubst '${API_UPSTREAM}' < /app/nginx.conf.template > /tmp/dashboard-nginx.conf
exec nginx -c /tmp/dashboard-nginx.conf -g 'daemon off;'
