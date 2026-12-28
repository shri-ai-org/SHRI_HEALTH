#!/usr/bin/env bash
# shellcheck disable=SC2034  # the settings are read by the function eval'd from deploy.sh
# deploy.sh's public_mapping_ok: which published ports may be open beyond 127.0.0.1.
# Run: bash infra/deploy/tests/public_ports_test.sh   (no Docker needed)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
eval "$(sed -n '/^behind_host() /p; /^public_mapping_ok() {/,/^}/p' "$here/../deploy.sh")"
fails=0
expect() {  # expect ok|refused "<mapping>" (with the settings in the environment)
    local got=refused
    if public_mapping_ok "$2"; then got=ok; fi
    if [ "$got" != "$1" ]; then echo "FAIL: $2 -> $got (expected $1)"; fails=$((fails + 1)); fi
}
SHRI_HTTPS_PORT=443 SHRI_VIDEO_PORT=8443 SHRI_VIDEO_MEDIA_PORT=10000

# Video off, a host of our own: only the edge's 443.
SHRI_SITE_URL="" SHRI_VIDEO=false SHRI_VIDEO_TURN=false
expect ok "127.0.0.1:9444->8443/tcp"
expect ok "0.0.0.0:443->443/tcp"
expect ok "[::]:443->443/tcp"
expect refused "0.0.0.0:10000->10000/udp"
expect refused "0.0.0.0:8443->8443/tcp"
expect refused "0.0.0.0:5432->5432/tcp"

# Video on, a host of our own: media and Jitsi's web port; TURN still closed.
SHRI_VIDEO=true
expect ok "0.0.0.0:10000->10000/udp"
expect ok "[::]:10000->10000/udp"
expect ok "0.0.0.0:8443->8443/tcp"
expect refused "0.0.0.0:10000->10000/tcp"
expect refused "0.0.0.0:3478->3478/udp"
expect refused "0.0.0.0:49160-49200->49160-49200/udp"

# Video on behind a host's Nginx (dep): media only; the edge and Jitsi's web stay on 127.0.0.1.
SHRI_SITE_URL="https://dep.example.org"
expect ok "0.0.0.0:10000->10000/udp"
expect ok "[::]:10000->10000/udp"
expect refused "0.0.0.0:443->443/tcp"
expect refused "0.0.0.0:8443->8443/tcp"
expect refused "0.0.0.0:3478->3478/tcp"

# TURN on: coturn's 3478 and relay range too.
SHRI_VIDEO_TURN=true
expect ok "0.0.0.0:3478->3478/udp"
expect ok "0.0.0.0:3478->3478/tcp"
expect ok "[::]:49160-49200->49160-49200/udp"
expect refused "0.0.0.0:49150-49200->49150-49200/udp"

# A different media port.
SHRI_VIDEO_MEDIA_PORT=10001
expect ok "0.0.0.0:10001->10001/udp"
expect refused "0.0.0.0:10000->10000/udp"

# TURN without video: nothing of video opens.
SHRI_VIDEO=false
expect refused "0.0.0.0:3478->3478/udp"
expect refused "0.0.0.0:10001->10001/udp"

if [ "$fails" -ne 0 ]; then echo "public_ports_test: $fails failed"; exit 1; fi
echo "public_ports_test: all passed"
