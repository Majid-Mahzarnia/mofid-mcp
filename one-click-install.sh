#!/usr/bin/env bash

clear
set -Eeuo pipefail
umask 077

REPO="https://github.com/Majid-Mahzarnia/mofid-mcp.git"
TAG="v2.0.0-rc.2"
DEST="/usr/local/src/mofid-mcp"

die() {
    echo "ERROR: $*" >&2
    exit 1
}

if [ "$EUID" -ne 0 ]; then
    exec sudo bash "$0" "$@"
fi

source /etc/os-release

[[ "$ID" == "ubuntu" ]] || die "Ubuntu required."
[[ "$(ps -p 1 -o comm=)" == "systemd" ]] || die "systemd required."
[[ -t 0 ]] || die "Interactive terminal required."

for component in \
    mofid-agent \
    mofid-auth-web \
    portfolio-mcp \
    portfolio-cli \
    portfolio-research \
    portfolio-status
do
    [[ ! -e "/opt/$component" ]] || \
        die "Existing installation detected."
done

[[ ! -e "$DEST" ]] || die "Destination already exists."

echo "========== PORTFOLIO MONITOR =========="
echo "VERSION: $TAG"
echo "MODE: FRESH INSTALLATION"
echo "TARGET: $DEST"

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    git curl ca-certificates

install -d -m 755 /usr/local/src

git clone \
    --depth 1 \
    --branch "$TAG" \
    --single-branch \
    "$REPO" "$DEST"

cd "$DEST"

[[ "$(cat VERSION)" == "${TAG#v}" ]] || \
    die "Release version mismatch."

bash -n install.sh

echo "SOURCE_COMMIT: $(git rev-parse HEAD)"

exec bash install.sh
