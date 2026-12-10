#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]] || { echo "Run using sudo bash"; exit 1; }
source /etc/os-release
[[ $ID == ubuntu && $(ps -p 1 -o comm=) == systemd ]] || { echo "Dedicated Ubuntu systemd host required"; exit 1; }
if ! command -v curl >/dev/null || [[ ! -s /etc/ssl/certs/ca-certificates.crt ]]; then
 apt-get update
 DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y curl ca-certificates
fi
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
curl -fL --retry 3 "https://raw.githubusercontent.com/Majid-Mahzarnia/mofid-mcp/384b12d2e160d27d13bae83f22a5ca0df8d55d79/control-center/one-click-install.sh" -o "$stage/atlas.sh"
echo "501e70f1a7a33bd7187b2049369345bc91d7bdbad705609e221287296ac2b667  $stage/atlas.sh" | sha256sum -c -
bash -n "$stage/atlas.sh"
bash "$stage/atlas.sh" "$@"
)
