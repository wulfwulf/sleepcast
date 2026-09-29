#!/usr/bin/env bash
# Bundles everything needed to troubleshoot a test run into one tarball.
# Run ON THE PI after a test (or after rebooting from a crash/battery death).
#
# Usage:
#   scripts/collect_logs.sh [since] [extra files...]
#
#   since        how far back to pull system logs, in journalctl --since
#                syntax (default: "12 hours ago"), e.g. "2026-09-29 21:00"
#   extra files  anything else to include, e.g. battery logger CSVs
#                (~/discharge_*.csv are picked up automatically)
#
# Then copy the tarball it prints off the Pi, e.g. from your computer:
#   scp rpz-wifi:sleepcast-debug-*.tar.gz .

set -uo pipefail  # no -e: one unavailable source shouldn't abort the rest

SINCE="${1:-12 hours ago}"
shift || true

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$SCRIPT_DIR/.."
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="$HOME/sleepcast-debug-$STAMP"
mkdir -p "$OUT"

run() {  # run <output file> <command...>, capturing stderr too
    local file="$1"; shift
    { echo "\$ $*"; "$@"; } >"$OUT/$file" 2>&1
}

# App logs (rotated sleepcast.log.N included) and native crash dumps
cp -r "$PROJECT_DIR/logs" "$OUT/app-logs" 2>/dev/null || echo "no logs/ dir found" >"$OUT/app-logs-missing.txt"

# systemd journal: the app service itself (catches anything printed before
# logging was set up, and systemd's own start/stop/restart records),
# PipeWire/WirePlumber (A2DP audio path), bluetoothd, and the kernel
# (under-voltage warnings, Bluetooth/WiFi chip resets, OOM kills).
run journal-sleepcast.txt  journalctl --user -u sleepcast.service --since "$SINCE" --no-pager -o short-precise
run journal-audio.txt      journalctl --user -u pipewire -u pipewire-pulse -u wireplumber --since "$SINCE" --no-pager -o short-precise
run journal-bluetooth.txt  journalctl -u bluetooth --since "$SINCE" --no-pager -o short-precise
run journal-kernel.txt     journalctl -k --since "$SINCE" --no-pager -o short-precise
run journal-boots.txt      journalctl --list-boots --no-pager

# Current system state
run throttled.txt  vcgencmd get_throttled
run system.txt     bash -c 'uname -a; cat /etc/os-release; uptime; free -m; df -h /; bluetoothctl --version; rfkill list'
run bt-devices.txt bash -c 'bluetoothctl devices Paired; for m in $(bluetoothctl devices Paired | cut -d" " -f2); do bluetoothctl info "$m"; done'
run git.txt        git -C "$PROJECT_DIR" log -3 --oneline

# Battery logger CSVs and anything passed on the command line
for f in "$HOME"/discharge_*.csv "$@"; do
    [ -e "$f" ] && cp "$f" "$OUT/"
done

if [ ! -d /var/log/journal ]; then
    echo "WARNING: journal is not persistent - system logs from before the last reboot are lost." \
         "Fix with: sudo mkdir -p /var/log/journal && sudo systemctl restart systemd-journald" \
         | tee "$OUT/WARNING-journal-not-persistent.txt"
fi

tar czf "$OUT.tar.gz" -C "$HOME" "$(basename "$OUT")" && rm -rf "$OUT"
echo "Wrote $OUT.tar.gz"
