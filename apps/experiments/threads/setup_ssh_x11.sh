#!/usr/bin/env bash

# Configure the laptop SSH server for trusted X11 forwarding.
set -euo pipefail

readonly target="/etc/ssh/sshd_config.d/90-x11-forwarding.conf"

install -d -o root -g root -m 0755 /etc/ssh/sshd_config.d
cat >"${target}" <<'EOF'
X11Forwarding yes
X11DisplayOffset 10
X11UseLocalhost yes
EOF
chown root:root "${target}"
chmod 0644 "${target}"
sshd -t
systemctl restart sshd
systemctl is-active --quiet sshd
sshd -T | grep -E '^(x11forwarding|x11displayoffset|x11uselocalhost) '
