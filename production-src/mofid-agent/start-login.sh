#!/bin/bash

set -Eeuo pipefail
umask 077

export DISPLAY=:99

mkdir -p "$HOME/snap/chromium/common"

export XAUTHORITY="$HOME/snap/chromium/common/.Xauthority"

touch "$XAUTHORITY"

xauth add "$DISPLAY" MIT-MAGIC-COOKIE-1 "$(mcookie)"

echo "========== START VIRTUAL DISPLAY =========="

Xvfb :99 -screen 0 1600x900x24 \
    -nolisten tcp \
    -auth "$XAUTHORITY" &

XVFB_PID=$!
VNC_PID=""

cleanup() {
    if [ -n "$VNC_PID" ]; then
        kill "$VNC_PID" 2>/dev/null || true
    fi
    kill "$XVFB_PID" 2>/dev/null || true
}

trap cleanup EXIT

for i in $(seq 1 15); do
    if xdpyinfo -display :99 >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

xdpyinfo -display :99 >/dev/null

echo "PASS: Virtual display"

echo "========== START PRIVATE VNC =========="

x11vnc \
    -display :99 \
    -auth "$XAUTHORITY" \
    -localhost \
    -rfbport 5909 \
    -rfbauth "$HOME/.vnc/passwd" \
    -forever \
    -o "$HOME/.vnc/login.log" &

VNC_PID=$!

sleep 2

if ! kill -0 "$VNC_PID" 2>/dev/null; then
    tail -30 "$HOME/.vnc/login.log"
    exit 1
fi

echo "PASS: VNC running"

ss -lnt | grep ':5909'

echo "========== START EASYTRADER =========="

/opt/mofid-agent/venv/bin/python \
    /opt/mofid-agent/login_browser.py
